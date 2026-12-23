"""Offline migration, parity, idempotency, rollback, and guarded Postgres tests for Phase 4."""

from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import backup_sqlite  # noqa: E402
import migrate_sqlite_to_pg  # noqa: E402
from app import audit, config, models, seed  # noqa: E402


def _create_populated_sqlite_fixture(db_path: Path) -> None:
    """Create a disposable 11-table SQLite DB with seed data + nullable/JSON/audit cases."""
    eng = create_engine(f"sqlite:///{db_path.as_posix()}")
    models.Base.metadata.create_all(eng)
    LocalSession = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
    try:
        with LocalSession() as db:
            seed.seed(db)
            # Add optional nullable summary & protocol/review/audit rows exercising all 11 tables
            res = db.query(models.MatchingResult).order_by(models.MatchingResult.id).first()
            db.add(
                models.HumanReview(
                    result_id=res.id,
                    reviewer_id="R001",
                    decision="CONFIRMED_FOR_FOLLOW_UP",
                    criterion_marks={"C1": "VERIFIED"},
                    comment="Offline parity probe",
                )
            )
            db.add(
                models.ResearchArticle(
                    pmid="PMID-TEST-1",
                    data={"title": "Synthetic Trial Note", "authors": ["A. Researcher"]},
                    summary=None,
                )
            )
            db.add(
                models.ProtocolVersion(
                    name="Proto v1 vs v2",
                    text_a="Age >= 18",
                    text_b="Age >= 21",
                    comparison={"changes": [{"category": "Age", "change": "modified"}]},
                )
            )
            audit.log(
                db,
                "Added review and protocol fixtures",
                "Phase4Test",
                trial_id=None,
                patient_id=None,
                reviewer_id="R001",
                details="",
            )
    finally:
        eng.dispose()


def _create_empty_sqlite_target(db_path: Path, with_audit_triggers: bool = False) -> None:
    eng = create_engine(f"sqlite:///{db_path.as_posix()}")
    models.Base.metadata.create_all(eng)
    if with_audit_triggers:
        with eng.begin() as conn:
            conn.execute(
                text(
                    "CREATE TRIGGER trg_sqlite_audit_no_update BEFORE UPDATE ON audit_logs "
                    "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END;"
                )
            )
            conn.execute(
                text(
                    "CREATE TRIGGER trg_sqlite_audit_no_delete BEFORE DELETE ON audit_logs "
                    "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END;"
                )
            )
    eng.dispose()


def test_migration_table_order_matches_all_11_orm_tables():
    assert len(migrate_sqlite_to_pg.MIGRATION_TABLE_ORDER) == 11
    assert set(migrate_sqlite_to_pg.MIGRATION_TABLE_ORDER) == set(models.Base.metadata.tables.keys())
    idx = {name: i for i, name in enumerate(migrate_sqlite_to_pg.MIGRATION_TABLE_ORDER)}
    assert idx["clinical_trials"] < idx["trial_criteria"] < idx["matching_results"]
    assert idx["patient_profiles"] < idx["matching_results"] < idx["criterion_evaluations"]
    assert idx["users"] < idx["human_reviews"]
    assert idx["matching_results"] < idx["human_reviews"]


@pytest.mark.skipif(
    os.getenv("RUN_BASELINE_DB_CHECK") != "1",
    reason=(
        "Live trialguard.db mutates during demo usage; set RUN_BASELINE_DB_CHECK=1 "
        "to assert byte-for-byte parity with the Dec 22 baseline backup."
    ),
)
def test_baseline_backup_checksum_and_live_db_match():
    backup_db = migrate_sqlite_to_pg._default_backup_source()
    assert backup_db.is_file(), f"Missing baseline backup: {backup_db}"
    snapshot, digest = migrate_sqlite_to_pg._verify_source_integrity(
        source_db=backup_db,
        sha256_path=None,
        manifest_path=None,
        live_db=migrate_sqlite_to_pg.DEFAULT_LIVE_DB,
        expect_baseline=True,
        check_live_db=True,
    )
    assert len(digest) == 64
    assert snapshot["audit_chain"] == {"valid": True, "broken_at": None, "checked": 47}
    assert snapshot["table_counts"]["patient_profiles"] == 22
    assert snapshot["table_counts"]["clinical_trials"] == 33
    assert snapshot["table_counts"]["matching_results"] == 44
    assert snapshot["table_counts"]["criterion_evaluations"] == 264
    assert snapshot["table_counts"]["audit_logs"] == 47


def test_dry_run_migration_idempotent_retry_and_append_only_triggers(tmp_path):
    src_raw = tmp_path / "src_raw.db"
    _create_populated_sqlite_fixture(src_raw)
    backup_info = backup_sqlite.create_backup(
        source=src_raw,
        output_dir=tmp_path / "backups",
        label="phase4",
        expect_baseline=False,
    )
    src_backup = Path(backup_info["backup_path"])
    src_sha_before = backup_sqlite.sha256_file(src_backup)

    target_db = tmp_path / "target.db"
    _create_empty_sqlite_target(target_db, with_audit_triggers=True)
    target_url = f"sqlite:///{target_db.as_posix()}"

    # 1. Dry-run makes zero writes to target
    dry = migrate_sqlite_to_pg.run_migration(
        mode="dry-run",
        source_db=src_backup,
        target_url=target_url,
        expect_baseline=False,
        check_live_db=False,
        allow_unversioned_test=True,
    )
    assert dry["status"] == "ok"
    assert dry["total_would_insert"] > 0
    conn = sqlite3.connect(target_db)
    assert conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] == 0
    conn.close()

    # 2. First execution copies all 11 tables, JSON, nullable summary, and audit chain
    first = migrate_sqlite_to_pg.run_migration(
        mode="execute",
        source_db=src_backup,
        target_url=target_url,
        expect_baseline=False,
        check_live_db=False,
        allow_unversioned_test=True,
    )
    assert first["status"] == "ok"
    assert first["total_inserted"] == dry["total_would_insert"]
    assert first["total_skipped"] == 0
    assert first["mismatches"] == []
    assert first["audit_chain"]["valid"] is True

    # Verify nullable vs empty string + JSON summary=None preserved verbatim
    tgt_eng = create_engine(target_url)
    with sessionmaker(bind=tgt_eng)() as db:
        art = db.get(models.ResearchArticle, "PMID-TEST-1")
        assert art is not None and art.summary is None
        last_audit = db.query(models.AuditLog).order_by(models.AuditLog.id.desc()).first()
        assert last_audit.trial_id is None and last_audit.details == ""
        assert audit.verify_chain(db) == first["audit_chain"]
    tgt_eng.dispose()

    # 3. Idempotent retry succeeds with audit_logs append-only triggers active and 0 duplicates
    retry = migrate_sqlite_to_pg.run_migration(
        mode="execute",
        source_db=src_backup,
        target_url=target_url,
        expect_baseline=False,
        check_live_db=False,
        allow_unversioned_test=True,
    )
    assert retry["total_inserted"] == 0
    assert retry["total_skipped"] == first["total_inserted"]
    assert retry["table_counts"] == first["table_counts"]

    # 4. --verify-only confirms zero drift
    verified = migrate_sqlite_to_pg.run_migration(
        mode="verify-only",
        source_db=src_backup,
        target_url=target_url,
        expect_baseline=False,
        check_live_db=False,
        allow_unversioned_test=True,
    )
    assert verified["mismatches"] == []
    assert backup_sqlite.sha256_file(src_backup) == src_sha_before


def test_conflict_detection_and_full_transaction_rollback(tmp_path):
    src_raw = tmp_path / "src.db"
    _create_populated_sqlite_fixture(src_raw)
    target_db = tmp_path / "target_conflict.db"
    _create_empty_sqlite_target(target_db)
    target_url = f"sqlite:///{target_db.as_posix()}"

    # Pre-seed conflicting row in human_reviews or clinical_trials AFTER parents exist,
    # or pre-insert conflicting clinical_trial after migrating only users -> simulate partial failure!
    # Put a conflicting patient_profiles row in target before running migration so users (table 1)
    # inserts inside the transaction and patient_profiles (table 3) triggers conflict + full rollback.
    conn = sqlite3.connect(target_db)
    conn.execute(
        "INSERT INTO patient_profiles (id, data, is_deleted, created_at, updated_at) "
        "VALUES ('P001', '{\"age\": 999}', 0, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')"
    )
    conn.commit()
    conn.close()

    with pytest.raises(RuntimeError, match="Conflict detected in patient_profiles"):
        migrate_sqlite_to_pg.run_migration(
            mode="execute",
            source_db=src_raw,
            target_url=target_url,
            expect_baseline=False,
            check_live_db=False,
            allow_unversioned_test=True,
        )

    # Confirm users and clinical_trials (tables inserted earlier in same tx) rolled back to 0 rows
    conn = sqlite3.connect(target_db)
    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM clinical_trials").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM patient_profiles").fetchone()[0] == 1
    conn.close()


def test_simulated_failure_rolls_back_all_tables(tmp_path, monkeypatch):
    src_raw = tmp_path / "src_fail.db"
    _create_populated_sqlite_fixture(src_raw)
    target_db = tmp_path / "target_fail.db"
    _create_empty_sqlite_target(target_db)
    target_url = f"sqlite:///{target_db.as_posix()}"

    real_sync = migrate_sqlite_to_pg._sync_pg_sequences

    def boom(conn, orm_tables):
        real_sync(conn, orm_tables)
        raise RuntimeError("simulated mid-transaction failure")

    monkeypatch.setattr(migrate_sqlite_to_pg, "_sync_pg_sequences", boom)
    with pytest.raises(RuntimeError, match="simulated mid-transaction failure"):
        migrate_sqlite_to_pg.run_migration(
            mode="execute",
            source_db=src_raw,
            target_url=target_url,
            expect_baseline=False,
            check_live_db=False,
            allow_unversioned_test=True,
        )

    conn = sqlite3.connect(target_db)
    for table_name in migrate_sqlite_to_pg.MIGRATION_TABLE_ORDER:
        assert conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0] == 0
    conn.close()


def test_sequence_sync_sql_for_populated_and_empty_tables():
    executed: list[tuple[str, dict | None]] = []

    class _FakeScalar:
        def __init__(self, value):
            self._v = value

        def scalar(self):
            return self._v

    class _FakePgConn:
        dialect = type("D", (), {"name": "postgresql"})()

        def execute(self, stmt, params=None):
            sql = str(stmt)
            executed.append((sql, params))
            if "max(" in sql.lower():
                if "audit_logs" in sql:
                    return _FakeScalar(47)
                if "matching_results" in sql:
                    return _FakeScalar(44)
                return _FakeScalar(None)
            return _FakeScalar(params["val"] if params and "val" in params else 1)

    seq_states = migrate_sqlite_to_pg._sync_pg_sequences(_FakePgConn(), models.Base.metadata.tables)
    assert set(seq_states.keys()) == set(migrate_sqlite_to_pg.INTEGER_PK_TABLES)
    assert seq_states["audit_logs"] == {"max_id": 47, "sequence_value": 47, "is_called": True}
    assert seq_states["matching_results"] == {"max_id": 44, "sequence_value": 44, "is_called": True}
    assert seq_states["human_reviews"] == {"max_id": None, "sequence_value": 1, "is_called": False}
    setval_calls = [(sql, p) for sql, p in executed if "setval(" in sql]
    assert len(setval_calls) == 6
    assert any(p == {"qtable": "public.audit_logs", "val": 47} and ", true)" in sql for sql, p in setval_calls)
    assert any(p == {"qtable": "public.human_reviews"} and ", 1, false)" in sql for sql, p in setval_calls)


def test_credential_redaction():
    secret_url = "postgresql+psycopg://postgres.projref:S3cr3t!Pass@aws-0-eu-west-1.pooler.supabase.com:5432/postgres"
    raw_err = f"Failed connecting to {secret_url} with user postgres.projref and password S3cr3t!Pass"
    cleaned = migrate_sqlite_to_pg.redact_secrets(raw_err, secret_url)
    assert "S3cr3t!Pass" not in cleaned
    assert "postgres.projref" not in cleaned
    assert "aws-0-eu-west-1.pooler.supabase.com" not in cleaned
    assert "<REDACTED>" in cleaned


def test_isolated_postgres_migration_retry_and_sequence_sync(tmp_path):
    raw_url = os.getenv("TEST_DATABASE_URL", "").strip()
    if not raw_url:
        pytest.skip("TEST_DATABASE_URL not set; PostgreSQL migration integration test NOT TESTED")
    if not config.is_safe_test_postgres_url(raw_url):
        pytest.fail("Refusing to run PostgreSQL migration test against blocked or primary Supabase URL")

    src_raw = tmp_path / "src_pg.db"
    _create_populated_sqlite_fixture(src_raw)
    schema = f"tg_phase4_test_{uuid.uuid4().hex[:12]}"
    base_eng = create_engine(config.normalize_database_url(raw_url))
    with base_eng.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))

    alembic_bin = str((Path(__file__).resolve().parent.parent / ".venv" / "bin" / "alembic").resolve())
    scoped_url = config.normalize_database_url(raw_url)
    sep = "&" if "?" in scoped_url else "?"
    scoped_url_opt = f"{scoped_url}{sep}options=-csearch_path%3D{schema}"

    try:
        subprocess.run(
            [alembic_bin, "-c", "backend/alembic.ini", "upgrade", "head"],
            env={**os.environ, "DATABASE_URL": scoped_url_opt},
            check=True,
            capture_output=True,
            text=True,
        )
        res1 = migrate_sqlite_to_pg.run_migration(
            mode="execute",
            source_db=src_raw,
            target_url=scoped_url_opt,
            expect_baseline=False,
            check_live_db=False,
        )
        assert res1["mismatches"] == [] and res1["audit_chain"]["valid"] is True

        res2 = migrate_sqlite_to_pg.run_migration(
            mode="execute",
            source_db=src_raw,
            target_url=scoped_url_opt,
            expect_baseline=False,
            check_live_db=False,
        )
        assert res2["total_inserted"] == 0 and res2["total_skipped"] == res1["total_inserted"]

        pg_eng = create_engine(scoped_url_opt)
        with sessionmaker(bind=pg_eng)() as db:
            prev_max = res1["sequences"]["audit_logs"]["max_id"]
            audit.log(db, "Post-migration write", "Phase4PgTest")
            newest = db.query(models.AuditLog).order_by(models.AuditLog.id.desc()).first()
            assert newest.id == prev_max + 1
            assert audit.verify_chain(db)["valid"] is True
        pg_eng.dispose()
    finally:
        with base_eng.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        base_eng.dispose()
