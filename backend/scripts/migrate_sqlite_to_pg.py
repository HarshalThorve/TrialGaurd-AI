"""Idempotent, atomic SQLite-to-PostgreSQL data migration and verification utility."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any
from urllib.parse import unquote, urlsplit

from dotenv import dotenv_values
from sqlalchemy import Boolean, Integer, JSON, create_engine, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from backup_sqlite import (  # noqa: E402
    BACKEND_DIR,
    INTEGER_PK_TABLES,
    _load_backend_modules,
    _quote_allowlisted,
    inspect_snapshot,
    open_sqlite_readonly,
    read_sha256_sidecar,
    sha256_file,
    verify_manifest_assertions,
)

DEFAULT_LIVE_DB = BACKEND_DIR / "trialguard.db"
DEFAULT_BACKUP_DIR = BACKEND_DIR / "backups"
EXPECTED_ALEMBIC_HEAD = "0002_pg_audit_rls"
MIGRATION_TABLE_ORDER: tuple[str, ...] = (
    "users",
    "clinical_trials",
    "patient_profiles",
    "research_articles",
    "protocol_versions",
    "api_cache",
    "trial_criteria",
    "matching_results",
    "criterion_evaluations",
    "human_reviews",
    "audit_logs",
)
_BATCH_SIZE = 200


def _default_backup_source() -> Path:
    candidates = sorted(DEFAULT_BACKUP_DIR.glob("trialguard-baseline-*.db"))
    if candidates:
        return candidates[-1]
    return DEFAULT_BACKUP_DIR / "trialguard-baseline.db"


def redact_secrets(message: str, url: str = "") -> str:
    """Strip raw URLs, usernames, passwords, and host identifiers from text."""
    redacted = str(message)
    if not url:
        return redacted
    parts = urlsplit(url)
    tokens = [url, parts.username, parts.password, parts.hostname]
    for token in list(tokens):
        if token:
            tokens.append(unquote(token))
    for token in sorted({t for t in tokens if t}, key=len, reverse=True):
        redacted = redacted.replace(token, "<REDACTED>")
    return redacted


def resolve_target_url(target_url: str | None = None, target_env_var: str = "SUPABASE_DATABASE_URL") -> str:
    """Resolve target database URL in memory without mutating application env or .env files."""
    if target_url and target_url.strip():
        raw = target_url.strip()
    else:
        raw = (os.getenv(target_env_var, "") or "").strip()
        if not raw:
            env_file = BACKEND_DIR / ".env"
            if env_file.is_file():
                raw = (dotenv_values(env_file).get(target_env_var) or "").strip()
    if not raw:
        raise ValueError(f"Target database URL not configured in {target_env_var}")

    _load_backend_modules()
    from app import config as app_config

    return app_config.normalize_database_url(raw)


def _build_target_engine(url: str) -> Engine:
    _load_backend_modules()
    from app import config as app_config
    from app import database as app_database

    if app_config.is_sqlite_url(url):
        return app_database.build_engine(url)
    if app_config.is_postgres_url(url):
        # Single-use NullPool engine avoids persistent pools during one-shot migration runs.
        prev = os.environ.get("DB_NULL_POOL")
        os.environ["DB_NULL_POOL"] = "true"
        try:
            return app_database.build_engine(url)
        finally:
            if prev is None:
                os.environ.pop("DB_NULL_POOL", None)
            else:
                os.environ["DB_NULL_POOL"] = prev
    return create_engine(url, poolclass=NullPool)


def _coerce_row_for_table(table, raw_row: dict[str, Any]) -> dict[str, Any]:
    """Convert raw SQLite column values into exact ORM-typed Python objects."""
    coerced: dict[str, Any] = {}
    for col in table.columns:
        val = raw_row[col.name]
        if val is None:
            coerced[col.name] = None
        elif isinstance(col.type, Boolean):
            coerced[col.name] = bool(val)
        elif isinstance(col.type, Integer):
            coerced[col.name] = int(val)
        elif isinstance(col.type, JSON):
            coerced[col.name] = json.loads(val) if isinstance(val, str) else val
        else:
            # Preserve String / Text verbatim (including empty string "" vs None).
            coerced[col.name] = str(val)
    return coerced


def _canonical_value(col, val: Any) -> Any:
    """Canonical representation for strict cross-dialect row parity comparison."""
    if val is None:
        return None
    if isinstance(col.type, JSON):
        decoded = json.loads(val) if isinstance(val, str) else val
        return ("json", json.dumps(decoded, sort_keys=True, separators=(",", ":"), ensure_ascii=False))
    if isinstance(col.type, Boolean):
        return ("bool", bool(val))
    if isinstance(col.type, Integer):
        return ("int", int(val))
    return ("str", str(val))


def _rows_equal(table, left: dict[str, Any], right: dict[str, Any]) -> bool:
    return all(_canonical_value(col, left.get(col.name)) == _canonical_value(col, right.get(col.name)) for col in table.columns)


def _load_source_rows(source_db: Path, base) -> dict[str, list[dict[str, Any]]]:
    """Read all 11 tables strictly read-only from SQLite ordered by primary key."""
    orm_tables = base.metadata.tables
    if set(MIGRATION_TABLE_ORDER) != set(orm_tables.keys()):
        raise RuntimeError(
            f"ORM table mismatch: expected {sorted(MIGRATION_TABLE_ORDER)}, got {sorted(orm_tables.keys())}"
        )

    conn = open_sqlite_readonly(source_db)
    conn.row_factory = lambda cursor, row: {col[0]: row[idx] for idx, col in enumerate(cursor.description)}
    allowed = set(MIGRATION_TABLE_ORDER)
    loaded: dict[str, list[dict[str, Any]]] = {}
    try:
        for table_name in MIGRATION_TABLE_ORDER:
            table = orm_tables[table_name]
            pk_col = next(iter(table.primary_key.columns)).name
            q_table = _quote_allowlisted(table_name, allowed)
            q_pk = _quote_allowlisted(pk_col, {pk_col})
            raw_rows = conn.execute(f"SELECT * FROM {q_table} ORDER BY {q_pk} ASC").fetchall()
            loaded[table_name] = [_coerce_row_for_table(table, r) for r in raw_rows]
    finally:
        conn.close()
    return loaded


def _verify_source_integrity(
    source_db: Path,
    sha256_path: Path | None,
    manifest_path: Path | None,
    live_db: Path | None,
    expect_baseline: bool,
    check_live_db: bool,
) -> tuple[dict, str]:
    """Validate source backup checksum, optional live DB parity, integrity, and audit chain."""
    source_resolved = source_db.resolve()
    if not source_resolved.is_file():
        raise FileNotFoundError(f"Source SQLite database not found: {source_resolved}")

    source_digest = sha256_file(source_resolved)
    if sha256_path is None:
        candidate_sha = Path(f"{source_resolved}.sha256")
        if candidate_sha.is_file():
            sha256_path = candidate_sha
    if sha256_path is not None:
        if not sha256_path.is_file():
            raise FileNotFoundError(f"Missing source .sha256 file: {sha256_path}")
        expected_digest, sidecar_name = read_sha256_sidecar(sha256_path)
        if sidecar_name != source_resolved.name:
            raise ValueError(f"Sidecar filename mismatch: expected {source_resolved.name!r}, got {sidecar_name!r}")
        if source_digest != expected_digest:
            raise ValueError(f"Source SHA-256 mismatch: expected {expected_digest}, got {source_digest}")

    if manifest_path is None:
        candidate_man = source_resolved.with_suffix(".manifest.json")
        if candidate_man.is_file():
            manifest_path = candidate_man
    if manifest_path is not None and manifest_path.is_file():
        recorded_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if recorded_manifest.get("backup_sha256") and recorded_manifest["backup_sha256"] != source_digest:
            raise ValueError("Source backup SHA-256 does not match manifest backup_sha256")
        if check_live_db and live_db is not None and live_db.is_file():
            live_digest = sha256_file(live_db)
            expected_live = recorded_manifest.get("source_sha256")
            if expected_live and live_digest != expected_live:
                raise RuntimeError(
                    f"Live database {live_db.name} SHA-256 ({live_digest}) differs from baseline ({expected_live})"
                )

    snapshot = inspect_snapshot(source_resolved)
    errors = verify_manifest_assertions(snapshot, expect_baseline=expect_baseline)
    if errors:
        raise RuntimeError("Source snapshot failed validation: " + "; ".join(errors))
    return snapshot, source_digest


def _check_target_alembic(conn, allow_unversioned_test: bool) -> list[str] | None:
    if allow_unversioned_test:
        return None
    if conn.dialect.name == "postgresql":
        exists = conn.execute(text("SELECT to_regclass('public.alembic_version') IS NOT NULL")).scalar()
    else:
        exists = bool(
            conn.execute(text("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alembic_version'")).fetchone()
        )
    if not exists:
        raise RuntimeError("Target database lacks alembic_version table; run Phase 3 Alembic migrations first")
    revs = [r[0] for r in conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()]
    if revs != [EXPECTED_ALEMBIC_HEAD]:
        raise RuntimeError(f"Expected target Alembic revision [{EXPECTED_ALEMBIC_HEAD}], got {revs}")
    return revs


def _fetch_target_rows_by_pk(conn, table) -> dict[Any, dict[str, Any]]:
    pk_col = next(iter(table.primary_key.columns)).name
    stmt = select(table).order_by(table.c[pk_col].asc())
    rows = conn.execute(stmt).mappings().all()
    out: dict[Any, dict[str, Any]] = {}
    for raw in rows:
        coerced = _coerce_row_for_table(table, dict(raw))
        out[coerced[pk_col]] = coerced
    return out


def _sync_pg_sequences(conn, orm_tables) -> dict[str, dict[str, Any]]:
    """Synchronize all 6 integer-PK PostgreSQL sequences using allowlisted table names."""
    if conn.dialect.name != "postgresql":
        return {}

    seq_states: dict[str, dict[str, Any]] = {}
    for table_name in sorted(INTEGER_PK_TABLES):
        table = orm_tables[table_name]
        pk_col = next(iter(table.primary_key.columns)).name
        max_id = conn.execute(select(func.max(table.c[pk_col]))).scalar()
        q_table = f"public.{table_name}"
        if max_id is not None:
            new_val = conn.execute(
                text("SELECT setval(pg_get_serial_sequence(:qtable, 'id'), :val, true)"),
                {"qtable": q_table, "val": int(max_id)},
            ).scalar()
            called = True
        else:
            new_val = conn.execute(
                text("SELECT setval(pg_get_serial_sequence(:qtable, 'id'), 1, false)"),
                {"qtable": q_table},
            ).scalar()
            called = False
        seq_states[table_name] = {
            "max_id": int(max_id) if max_id is not None else None,
            "sequence_value": int(new_val) if new_val is not None else None,
            "is_called": called,
        }
    return seq_states


def _verify_target_parity(
    target_engine: Engine,
    base,
    verify_chain_fn,
    source_rows: dict[str, list[dict[str, Any]]],
    source_snapshot: dict,
    allow_unversioned_test: bool,
) -> dict[str, Any]:
    """Verify exact row counts, field-level parity, and SHA-256 audit chain on target."""
    orm_tables = base.metadata.tables
    table_counts: dict[str, int] = {}
    mismatches: list[str] = []

    with target_engine.connect() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("SET TRANSACTION READ ONLY"))
        _check_target_alembic(conn, allow_unversioned_test=allow_unversioned_test)

        for table_name in MIGRATION_TABLE_ORDER:
            table = orm_tables[table_name]
            pk_col = next(iter(table.primary_key.columns)).name
            target_by_pk = _fetch_target_rows_by_pk(conn, table)
            src_list = source_rows[table_name]
            table_counts[table_name] = len(target_by_pk)

            if len(target_by_pk) != len(src_list):
                mismatches.append(f"{table_name}: count expected {len(src_list)}, got {len(target_by_pk)}")
            for src_row in src_list:
                pk_val = src_row[pk_col]
                tgt_row = target_by_pk.get(pk_val)
                if tgt_row is None:
                    mismatches.append(f"{table_name}: missing pk {pk_val!r}")
                elif not _rows_equal(table, src_row, tgt_row):
                    mismatches.append(f"{table_name}: field mismatch at pk {pk_val!r}")
        conn.rollback()

    with Session(bind=target_engine) as session:
        target_chain = verify_chain_fn(session)

    if target_chain != source_snapshot["audit_chain"]:
        mismatches.append(
            f"audit_chain mismatch: expected {source_snapshot['audit_chain']!r}, got {target_chain!r}"
        )

    if mismatches:
        raise RuntimeError("Target parity verification failed: " + "; ".join(mismatches[:10]))

    return {
        "table_counts": table_counts,
        "mismatches": mismatches,
        "audit_chain": target_chain,
    }


def run_migration(
    mode: str,
    source_db: Path,
    target_url: str | None = None,
    target_env_var: str = "SUPABASE_DATABASE_URL",
    sha256_path: Path | None = None,
    manifest_path: Path | None = None,
    live_db: Path | None = DEFAULT_LIVE_DB,
    expect_baseline: bool = True,
    check_live_db: bool = True,
    allow_unversioned_test: bool = False,
) -> dict[str, Any]:
    """Run --dry-run, --execute, or --verify-only safely without mutating SQLite source."""
    if mode not in ("dry-run", "execute", "verify-only"):
        raise ValueError(f"Unsupported mode: {mode!r}")

    base, verify_chain_fn = _load_backend_modules()
    source_snapshot, source_digest = _verify_source_integrity(
        source_db=source_db,
        sha256_path=sha256_path,
        manifest_path=manifest_path,
        live_db=live_db,
        expect_baseline=expect_baseline,
        check_live_db=check_live_db,
    )
    source_rows = _load_source_rows(source_db, base)

    resolved_target = resolve_target_url(target_url=target_url, target_env_var=target_env_var)
    target_engine = _build_target_engine(resolved_target)
    orm_tables = base.metadata.tables

    try:
        if mode == "verify-only":
            parity = _verify_target_parity(
                target_engine=target_engine,
                base=base,
                verify_chain_fn=verify_chain_fn,
                source_rows=source_rows,
                source_snapshot=source_snapshot,
                allow_unversioned_test=allow_unversioned_test,
            )
            return {
                "status": "ok",
                "mode": mode,
                "source_sha256": source_digest,
                "target_dialect": target_engine.dialect.name,
                **parity,
            }

        if mode == "dry-run":
            plan_summary: dict[str, dict[str, int]] = {}
            conflicts: list[str] = []
            with target_engine.connect() as conn:
                if conn.dialect.name == "postgresql":
                    conn.execute(text("SET TRANSACTION READ ONLY"))
                _check_target_alembic(conn, allow_unversioned_test=allow_unversioned_test)
                for table_name in MIGRATION_TABLE_ORDER:
                    table = orm_tables[table_name]
                    pk_col = next(iter(table.primary_key.columns)).name
                    existing = _fetch_target_rows_by_pk(conn, table)
                    to_insert, to_skip = 0, 0
                    for src_row in source_rows[table_name]:
                        pk_val = src_row[pk_col]
                        if pk_val in existing:
                            if _rows_equal(table, src_row, existing[pk_val]):
                                to_skip += 1
                            else:
                                conflicts.append(f"{table_name} pk={pk_val!r}")
                        else:
                            to_insert += 1
                    plan_summary[table_name] = {
                        "source_rows": len(source_rows[table_name]),
                        "existing_target_rows": len(existing),
                        "would_insert": to_insert,
                        "would_skip_identical": to_skip,
                    }
                conn.rollback()
            if conflicts:
                raise RuntimeError("Target conflicts detected during dry-run: " + ", ".join(conflicts[:10]))
            return {
                "status": "ok",
                "mode": mode,
                "source_sha256": source_digest,
                "target_dialect": target_engine.dialect.name,
                "planned_tables": plan_summary,
                "total_would_insert": sum(v["would_insert"] for v in plan_summary.values()),
                "total_would_skip": sum(v["would_skip_identical"] for v in plan_summary.values()),
                "source_audit_chain": source_snapshot["audit_chain"],
            }

        # mode == "execute": single atomic transaction across all 11 tables + sequence sync
        inserted_counts: dict[str, int] = {}
        skipped_counts: dict[str, int] = {}
        with target_engine.begin() as conn:
            _check_target_alembic(conn, allow_unversioned_test=allow_unversioned_test)
            for table_name in MIGRATION_TABLE_ORDER:
                table = orm_tables[table_name]
                pk_col = next(iter(table.primary_key.columns)).name
                existing = _fetch_target_rows_by_pk(conn, table)
                missing_rows: list[dict[str, Any]] = []
                skipped = 0
                for src_row in source_rows[table_name]:
                    pk_val = src_row[pk_col]
                    if pk_val in existing:
                        if _rows_equal(table, src_row, existing[pk_val]):
                            skipped += 1
                        else:
                            raise RuntimeError(
                                f"Conflict detected in {table_name} at pk={pk_val!r}; aborting and rolling back"
                            )
                    else:
                        missing_rows.append(src_row)

                for i in range(0, len(missing_rows), _BATCH_SIZE):
                    chunk = missing_rows[i : i + _BATCH_SIZE]
                    if conn.dialect.name == "postgresql":
                        stmt = pg_insert(table).values(chunk).on_conflict_do_nothing(index_elements=[pk_col])
                        conn.execute(stmt)
                    else:
                        conn.execute(table.insert(), chunk)

                inserted_counts[table_name] = len(missing_rows)
                skipped_counts[table_name] = skipped

            seq_states = _sync_pg_sequences(conn, orm_tables)

        parity = _verify_target_parity(
            target_engine=target_engine,
            base=base,
            verify_chain_fn=verify_chain_fn,
            source_rows=source_rows,
            source_snapshot=source_snapshot,
            allow_unversioned_test=allow_unversioned_test,
        )
        return {
            "status": "ok",
            "mode": mode,
            "source_sha256": source_digest,
            "target_dialect": target_engine.dialect.name,
            "inserted_counts": inserted_counts,
            "skipped_identical_counts": skipped_counts,
            "total_inserted": sum(inserted_counts.values()),
            "total_skipped": sum(skipped_counts.values()),
            "sequences": seq_states,
            **parity,
        }
    except Exception as exc:
        raise RuntimeError(redact_secrets(str(exc), resolved_target)) from None
    finally:
        target_engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Idempotent SQLite-to-PostgreSQL data migration and parity verifier.",
    )
    mode_group = parser.add_mutually_exclusive_group(required=True)
    mode_group.add_argument("--dry-run", action="store_true", help="Inspect and verify without writing to target")
    mode_group.add_argument("--execute", action="store_true", help="Run atomic migration and sequence sync")
    mode_group.add_argument("--verify-only", action="store_true", help="Verify parity and audit chain on target")

    parser.add_argument("--source", type=Path, default=_default_backup_source(), help="Source SQLite snapshot path")
    parser.add_argument("--sha256", type=Path, default=None, help="Optional source .sha256 sidecar path")
    parser.add_argument("--manifest", type=Path, default=None, help="Optional source .manifest.json path")
    parser.add_argument("--live-db", type=Path, default=DEFAULT_LIVE_DB, help="Live SQLite DB for baseline match check")
    parser.add_argument(
        "--target-env-var",
        default="SUPABASE_DATABASE_URL",
        help="Environment variable holding target DB URL (default: SUPABASE_DATABASE_URL)",
    )
    parser.add_argument(
        "--expect-baseline",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Require baseline counts (22/33/44/264/47) and 47 audit records",
    )
    parser.add_argument(
        "--check-live-db",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Verify live trialguard.db SHA-256 matches baseline manifest source_sha256",
    )
    parser.add_argument(
        "--allow-unversioned-test",
        action="store_true",
        help="Allow target databases without alembic_version (isolated tests only)",
    )
    args = parser.parse_args(argv)

    mode = "dry-run" if args.dry_run else ("execute" if args.execute else "verify-only")
    try:
        result = run_migration(
            mode=mode,
            source_db=args.source,
            target_env_var=args.target_env_var,
            sha256_path=args.sha256,
            manifest_path=args.manifest,
            live_db=args.live_db,
            expect_baseline=args.expect_baseline,
            check_live_db=args.check_live_db,
            allow_unversioned_test=args.allow_unversioned_test,
        )
    except Exception as exc:
        print(json.dumps({"status": "error", "mode": mode, "error": str(exc)}, indent=2), file=sys.stderr)
        return 1

    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
