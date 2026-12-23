"""Dual-dialect database tests (offline SQLite/unit checks + guarded TEST_DATABASE_URL Postgres suite)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
from types import SimpleNamespace
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from app import audit, config, database, models, seed


def test_normalize_database_url_and_dialect_flags(monkeypatch):
    assert config.normalize_database_url("postgres://u:p@host:5432/db") == "postgresql+psycopg://u:p@host:5432/db"
    assert config.normalize_database_url("postgresql://u:p@host:5432/db") == "postgresql+psycopg://u:p@host:5432/db"
    assert config.normalize_database_url("postgresql+psycopg://u:p@host/db") == "postgresql+psycopg://u:p@host/db"
    assert config.normalize_database_url("sqlite:///./local.db") == "sqlite:///./local.db"

    assert config.is_sqlite_url("sqlite:///./local.db") is True
    assert config.is_postgres_url("sqlite:///./local.db") is False
    assert config.is_postgres_url("postgres://u:p@host/db") is True
    assert config.is_sqlite_url("postgres://u:p@host/db") is False

    monkeypatch.delenv("DB_AUTO_CREATE_TABLES", raising=False)
    monkeypatch.delenv("DB_AUTO_SEED", raising=False)
    assert config.db_auto_create_tables("sqlite:///./local.db") is True
    assert config.db_auto_seed("sqlite:///./local.db") is True
    assert config.db_auto_create_tables("postgresql://u:p@host/db") is False
    assert config.db_auto_seed("postgresql://u:p@host/db") is False

    monkeypatch.setenv("DB_AUTO_CREATE_TABLES", "true")
    monkeypatch.setenv("DB_AUTO_SEED", "false")
    assert config.db_auto_create_tables("postgresql://u:p@host/db") is True
    assert config.db_auto_seed("sqlite:///./local.db") is False


def test_supabase_production_hosts_blocked_from_test_database_url():
    assert config.is_safe_test_postgres_url("postgresql://u:p@db.abcdef.supabase.co:5432/postgres") is False
    assert config.is_safe_test_postgres_url("postgresql://u:p@aws-0-ap-south-1.pooler.supabase.com:6543/postgres") is False
    assert config.is_safe_test_postgres_url("postgresql://u:p@supabase.co:5432/postgres") is False
    assert config.is_safe_test_postgres_url("sqlite:///./test.db") is False
    assert config.is_safe_test_postgres_url("postgresql://postgres:pw@127.0.0.1:5432/trialguard_test") is True
    assert config.is_safe_test_postgres_url("postgres://postgres:pw@localhost:5432/trialguard_test") is True


def test_build_engine_isolates_sqlite_and_configures_postgres(monkeypatch):
    sqlite_eng = database.build_engine("sqlite:///:memory:")
    try:
        assert any(getattr(fn, "__name__", "") == "_enable_fk" for fn in sqlite_eng.pool.dispatch.connect)
        with sqlite_eng.connect() as conn:
            assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1
    finally:
        sqlite_eng.dispose()

    captured: list[tuple[str, dict]] = []
    real_create_engine = database.create_engine

    def spy_create_engine(url, **kwargs):
        captured.append((url, kwargs))
        return real_create_engine(url, **kwargs)

    monkeypatch.setattr(database, "create_engine", spy_create_engine)
    monkeypatch.delenv("DB_NULL_POOL", raising=False)
    monkeypatch.delenv("DB_DISABLE_PREPARED_STATEMENTS", raising=False)

    pg_remote = database.build_engine("postgresql://u:p@db.example.org:5432/appdb")
    try:
        url, kwargs = captured[-1]
        assert url == "postgresql+psycopg://u:p@db.example.org:5432/appdb"
        assert kwargs["pool_pre_ping"] is True
        assert kwargs["connect_args"]["sslmode"] == "require"
        assert "check_same_thread" not in kwargs["connect_args"]
        assert not any(getattr(fn, "__name__", "") == "_enable_fk" for fn in pg_remote.pool.dispatch.connect)
    finally:
        pg_remote.dispose()

    monkeypatch.setenv("DB_NULL_POOL", "true")
    monkeypatch.setenv("DB_DISABLE_PREPARED_STATEMENTS", "true")
    pg_local = database.build_engine("postgresql://u:p@127.0.0.1:5432/testdb?sslmode=disable")
    try:
        _, kwargs = captured[-1]
        assert kwargs["poolclass"] is NullPool
        assert "sslmode" not in kwargs["connect_args"]
        assert kwargs["connect_args"]["prepare_threshold"] is None
    finally:
        pg_local.dispose()


def test_audit_log_acquires_advisory_lock_only_for_postgresql():
    eng = database.build_engine("sqlite:///:memory:")
    models.Base.metadata.create_all(eng)
    LocalSession = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)

    try:
        with LocalSession() as db:
            audit.log(db, "Init", "System")
            assert audit.verify_chain(db) == {"valid": True, "broken_at": None, "checked": 1}

        executed_statements: list[tuple[str, object]] = []

        class _PostgresBindProxySession:
            def __init__(self, inner):
                self._inner = inner

            def get_bind(self):
                return SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))

            def execute(self, stmt, params=None):
                executed_statements.append((str(stmt), params))
                return None

            def query(self, *args, **kwargs):
                executed_statements.append(("QUERY_AUDIT_LAST", None))
                return self._inner.query(*args, **kwargs)

            def add(self, obj):
                return self._inner.add(obj)

            def commit(self):
                return self._inner.commit()

            def rollback(self):
                return self._inner.rollback()

        with LocalSession() as db:
            proxy = _PostgresBindProxySession(db)
            audit.log(proxy, "PG event", "System")
            assert executed_statements[0][0] == "SELECT pg_advisory_xact_lock(:key)"
            assert executed_statements[0][1] == {"key": audit._AUDIT_ADVISORY_LOCK_KEY}
            assert executed_statements[1][0] == "QUERY_AUDIT_LAST"
            assert audit.verify_chain(db) == {"valid": True, "broken_at": None, "checked": 2}
    finally:
        eng.dispose()


def test_audit_compute_hash_is_deterministic_for_iso_strings_and_nulls():
    entry = models.AuditLog(
        id=1,
        timestamp="2026-12-22T14:31:46+00:00",
        action="Evaluated: POTENTIAL MATCH (criteria v1)",
        module="Matching Agent",
        trial_id="SAMPLE-T2D-001",
        patient_id="P001",
        reviewer_id=None,
        details="",
        prev_hash=audit.GENESIS,
    )
    first = audit.compute_hash(entry)
    second = audit.compute_hash(entry)
    assert first == second
    assert len(first) == 64

    entry_with_empty_reviewer = models.AuditLog(
        id=1,
        timestamp=entry.timestamp,
        action=entry.action,
        module=entry.module,
        trial_id=entry.trial_id,
        patient_id=entry.patient_id,
        reviewer_id="",
        details="",
        prev_hash=audit.GENESIS,
    )
    assert audit.compute_hash(entry_with_empty_reviewer) != first


@pytest.fixture()
def pg_test_session_factory():
    raw_url = os.getenv("TEST_DATABASE_URL", "").strip()
    if not raw_url:
        pytest.skip("TEST_DATABASE_URL not configured; PostgreSQL integration tests not run")
    if not config.is_safe_test_postgres_url(raw_url):
        pytest.fail("TEST_DATABASE_URL points to a blocked or Supabase production host")

    schema_name = f"tg_phase2_test_{uuid.uuid4().hex[:12]}"
    eng = database.build_engine(raw_url)
    with eng.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))

    scoped_eng = create_engine(
        config.normalize_database_url(raw_url),
        pool_pre_ping=True,
        connect_args={"options": f"-csearch_path={schema_name}"},
    )
    models.Base.metadata.create_all(scoped_eng)
    PgSession = sessionmaker(bind=scoped_eng, autoflush=False, expire_on_commit=False)
    try:
        yield PgSession
    finally:
        scoped_eng.dispose()
        with eng.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        eng.dispose()


def test_postgres_seed_json_and_hash_parity(pg_test_session_factory):
    with pg_test_session_factory() as db:
        seed.seed(db)
        assert db.query(models.PatientProfile).count() == 22
        assert db.query(models.ClinicalTrial).count() == 3
        chain = audit.verify_chain(db)
        assert chain["valid"] is True and chain["checked"] >= 20
        first_log = db.query(models.AuditLog).order_by(models.AuditLog.id).first()
        assert isinstance(first_log.timestamp, str)
        assert audit.compute_hash(first_log) == first_log.hash


def test_postgres_concurrent_audit_log_advisory_lock(pg_test_session_factory):
    def worker(idx: int) -> None:
        with pg_test_session_factory() as db:
            audit.log(db, f"Concurrent event {idx}", "Phase2Test", details=f"worker={idx}")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(worker, range(8)))

    with pg_test_session_factory() as db:
        chain = audit.verify_chain(db)
        assert chain == {"valid": True, "broken_at": None, "checked": 8}
        ids = [r[0] for r in db.query(models.AuditLog.id).order_by(models.AuditLog.id)]
        assert ids == list(range(1, 9))
