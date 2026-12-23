"""Consistent SQLite backup, SHA-256 checksum, and read-only 11-table manifest utility."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SOURCE = BACKEND_DIR / "trialguard.db"
DEFAULT_OUTPUT_DIR = BACKEND_DIR / "backups"
BASELINE_EXPECTED_COUNTS = {
    "patient_profiles": 22,
    "clinical_trials": 33,
    "matching_results": 44,
    "criterion_evaluations": 264,
    "audit_logs": 47,
}
EXPECTED_AUDIT_CHECKED = 47
INTEGER_PK_TABLES = frozenset({
    "trial_criteria",
    "matching_results",
    "criterion_evaluations",
    "human_reviews",
    "protocol_versions",
    "audit_logs",
})
_LABEL_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_CHUNK_BYTES = 65536


def sha256_file(path: Path) -> str:
    """Compute hex SHA-256 digest using bounded streaming reads."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_write_text(path: Path, content: str, mode: int = 0o600) -> None:
    """Write text atomically to a sibling temp file and replace the target."""
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".tmp-{path.name}-",
            delete=False,
        ) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(content)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
        tmp_path = None
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def write_sha256_sidecar(file_path: Path, digest: str) -> Path:
    """Write standard `<sha256>  <filename>` checksum sidecar with 0600 permissions."""
    if not _HEX64_RE.match(digest):
        raise ValueError(f"Invalid SHA-256 digest: {digest!r}")
    sidecar_path = Path(f"{file_path}.sha256")
    _atomic_write_text(sidecar_path, f"{digest}  {file_path.name}\n", mode=0o600)
    return sidecar_path


def read_sha256_sidecar(sidecar_path: Path) -> tuple[str, str]:
    """Parse and validate a standard `.sha256` sidecar file."""
    lines = [line.strip() for line in sidecar_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(lines) != 1:
        raise ValueError(f"Expected single checksum line in {sidecar_path.name}, found {len(lines)}")
    parts = lines[0].split(maxsplit=1)
    if len(parts) != 2:
        raise ValueError(f"Malformed checksum line in {sidecar_path.name}")
    digest = parts[0].lower()
    filename = parts[1].lstrip("*").strip()
    if not _HEX64_RE.match(digest):
        raise ValueError(f"Invalid SHA-256 hex digest in {sidecar_path.name}")
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        raise ValueError(f"Unsafe filename in {sidecar_path.name}: {filename!r}")
    return digest, filename


def open_sqlite_readonly(db_path: Path) -> sqlite3.Connection:
    """Open an existing SQLite database strictly in read-only URI mode."""
    resolved = db_path.resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"SQLite file not found: {resolved}")
    return sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True)


def _load_backend_modules():
    """Lazily load ORM Base and audit.verify_chain without touching live DBs or .env URLs."""
    backend_str = str(BACKEND_DIR)
    if backend_str not in sys.path:
        sys.path.insert(0, backend_str)
    if "app.database" not in sys.modules:
        # Force an isolated in-memory URL before app.config/database imports so
        # load_dotenv (override=False) never binds an engine to trialguard.db or PostgreSQL.
        os.environ["DATABASE_URL"] = "sqlite:///:memory:"
    from app.audit import verify_chain
    from app.models import Base

    return Base, verify_chain


def verify_audit_chain_readonly(db_path: Path) -> dict:
    """Run app.audit.verify_chain() against an isolated read-only SQLite engine."""
    _, verify_chain = _load_backend_modules()
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    ro_engine = create_engine("sqlite://", creator=lambda: open_sqlite_readonly(db_path))
    try:
        with Session(bind=ro_engine) as session:
            return verify_chain(session)
    finally:
        ro_engine.dispose()


def _quote_allowlisted(ident: str, allowed: set[str] | frozenset[str]) -> str:
    """Quote an identifier only after strict membership verification."""
    if ident not in allowed or '"' in ident:
        raise ValueError(f"Identifier not allowlisted: {ident!r}")
    return f'"{ident}"'


def inspect_snapshot(db_path: Path) -> dict:
    """Inspect a SQLite snapshot read-only across all 11 ORM tables and verify the audit chain."""
    Base, _ = _load_backend_modules()
    orm_tables = Base.metadata.tables
    if len(orm_tables) != 11:
        raise RuntimeError(f"Expected 11 ORM tables in app.models, found {len(orm_tables)}")

    pk_by_table: dict[str, str] = {}
    for table_name, table_obj in orm_tables.items():
        pk_cols = list(table_obj.primary_key.columns)
        if len(pk_cols) != 1:
            raise RuntimeError(f"Expected single primary key on {table_name}, found {len(pk_cols)}")
        pk_by_table[table_name] = pk_cols[0].name

    allowed_tables = set(pk_by_table.keys())
    conn = open_sqlite_readonly(db_path)
    try:
        sqlite_version = conn.execute("SELECT sqlite_version()").fetchone()[0]
        integrity_rows = conn.execute("PRAGMA integrity_check").fetchall()
        integrity_ok = len(integrity_rows) == 1 and integrity_rows[0][0] == "ok"
        integrity_result = integrity_rows[0][0] if integrity_ok else "; ".join(r[0] for r in integrity_rows)

        fk_rows = conn.execute("PRAGMA foreign_key_check").fetchall()
        db_tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        }
        table_set_matches = db_tables == allowed_tables

        tables_info: dict[str, dict] = {}
        table_counts: dict[str, int] = {}
        for table_name in sorted(allowed_tables):
            pk_col = pk_by_table[table_name]
            q_table = _quote_allowlisted(table_name, allowed_tables)
            q_pk = _quote_allowlisted(pk_col, {pk_col})

            if table_name not in db_tables:
                tables_info[table_name] = {
                    "columns": [],
                    "pk_column": pk_col,
                    "row_count": None,
                    "max_id": None,
                    "pk_sha256": None,
                }
                continue

            col_rows = conn.execute(f"PRAGMA table_info({q_table})").fetchall()
            columns = [row[1] for row in col_rows]
            row_count = int(conn.execute(f"SELECT COUNT(*) FROM {q_table}").fetchone()[0])
            pk_values = [r[0] for r in conn.execute(f"SELECT {q_pk} FROM {q_table} ORDER BY {q_pk}").fetchall()]
            pk_sha256 = hashlib.sha256(
                json.dumps(pk_values, separators=(",", ":")).encode("utf-8")
            ).hexdigest()

            max_id: int | None = None
            if table_name in INTEGER_PK_TABLES:
                raw_max = conn.execute(f"SELECT MAX({q_pk}) FROM {q_table}").fetchone()[0]
                max_id = int(raw_max) if raw_max is not None else None

            tables_info[table_name] = {
                "columns": columns,
                "pk_column": pk_col,
                "row_count": row_count,
                "max_id": max_id,
                "pk_sha256": pk_sha256,
            }
            table_counts[table_name] = row_count

        audit_head = None
        if "audit_logs" in db_tables:
            head_row = conn.execute(
                "SELECT id, timestamp, hash FROM audit_logs ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if head_row is not None:
                audit_head = {"id": int(head_row[0]), "timestamp": head_row[1], "hash": head_row[2]}
    finally:
        conn.close()

    audit_chain = verify_audit_chain_readonly(db_path) if "audit_logs" in db_tables else {
        "valid": False,
        "broken_at": None,
        "checked": 0,
    }

    return {
        "schema_version": "1.0",
        "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_filename": None,
        "source_size_bytes": None,
        "source_sha256": None,
        "backup_filename": db_path.name,
        "backup_size_bytes": db_path.stat().st_size,
        "backup_sha256": sha256_file(db_path),
        "sqlite_version": sqlite_version,
        "integrity_check": integrity_result,
        "foreign_key_violations": len(fk_rows),
        "baseline_table_set_matches_models": table_set_matches,
        "tables": tables_info,
        "table_counts": table_counts,
        "audit_chain": audit_chain,
        "audit_head": audit_head,
    }


def verify_manifest_assertions(manifest: dict, expect_baseline: bool) -> list[str]:
    """Validate structural, integrity, audit-chain, and optional baseline-count invariants."""
    errors: list[str] = []
    if manifest.get("integrity_check") != "ok":
        errors.append(f"SQLite integrity_check failed: {manifest.get('integrity_check')!r}")
    if manifest.get("foreign_key_violations") != 0:
        errors.append(f"Foreign key violations detected: {manifest.get('foreign_key_violations')}")
    if manifest.get("baseline_table_set_matches_models") is not True:
        errors.append("SQLite table set does not match the 11 ORM models")

    audit_chain = manifest.get("audit_chain") or {}
    if audit_chain.get("valid") is not True or audit_chain.get("broken_at") is not None:
        errors.append(f"Audit hash chain invalid: {audit_chain!r}")

    if expect_baseline:
        counts = manifest.get("table_counts") or {}
        for table, expected in BASELINE_EXPECTED_COUNTS.items():
            actual = counts.get(table)
            if actual != expected:
                errors.append(f"Baseline count mismatch for {table}: expected {expected}, got {actual}")
        if audit_chain.get("checked") != EXPECTED_AUDIT_CHECKED:
            errors.append(
                f"Audit chain checked count mismatch: expected {EXPECTED_AUDIT_CHECKED}, got {audit_chain.get('checked')}"
            )
    return errors


def _wal_digest_if_present(db_path: Path) -> str | None:
    wal_path = Path(f"{db_path}-wal")
    return sha256_file(wal_path) if wal_path.is_file() else None


def create_backup(
    source: Path,
    output_dir: Path,
    label: str = "baseline",
    expect_baseline: bool = True,
    verify_invariants: bool = True,
) -> dict:
    """Create a consistent SQLite backup, SHA-256 sidecar, and verified 11-table manifest."""
    if not _LABEL_RE.match(label):
        raise ValueError(f"Invalid backup label {label!r}: use 1-32 alphanumeric, '_' or '-' chars")
    source_resolved = source.resolve()
    if not source_resolved.is_file():
        raise FileNotFoundError(f"Source SQLite database not found: {source_resolved}")

    output_resolved = output_dir.resolve()
    app_dir_resolved = (BACKEND_DIR / "app").resolve()
    if output_resolved == app_dir_resolved or app_dir_resolved in output_resolved.parents:
        raise ValueError(f"Refusing to write backups inside application package: {output_resolved}")

    output_resolved.mkdir(parents=True, exist_ok=True)
    os.chmod(output_resolved, 0o700)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_path = output_resolved / f"trialguard-{label}-{timestamp}.db"
    if backup_path.resolve() == source_resolved:
        raise ValueError("Backup path cannot equal source database path")
    if backup_path.exists():
        raise FileExistsError(f"Backup target already exists: {backup_path}")

    source_sha256_before = sha256_file(source_resolved)
    source_size_before = source_resolved.stat().st_size
    wal_sha256_before = _wal_digest_if_present(source_resolved)

    tmp_path: Path | None = None
    src_conn: sqlite3.Connection | None = None
    dst_conn: sqlite3.Connection | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=output_resolved,
            prefix=".tmp-",
            suffix=".db",
            delete=False,
        ) as tmp:
            tmp_path = Path(tmp.name)

        src_conn = open_sqlite_readonly(source_resolved)
        dst_conn = sqlite3.connect(tmp_path)
        src_conn.backup(dst_conn)
        dst_conn.commit()
        integrity_rows = dst_conn.execute("PRAGMA integrity_check").fetchall()
        if len(integrity_rows) != 1 or integrity_rows[0][0] != "ok":
            raise RuntimeError(f"Staged backup failed integrity_check: {integrity_rows}")
        dst_conn.close()
        dst_conn = None
        src_conn.close()
        src_conn = None

        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, backup_path)
        tmp_path = None
    except Exception:
        if dst_conn is not None:
            dst_conn.close()
        if src_conn is not None:
            src_conn.close()
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise

    source_sha256_after = sha256_file(source_resolved)
    wal_sha256_after = _wal_digest_if_present(source_resolved)
    if source_sha256_before != source_sha256_after or wal_sha256_before != wal_sha256_after:
        backup_path.unlink(missing_ok=True)
        raise RuntimeError("Source database changed during backup; aborted and discarded snapshot")

    backup_sha256 = sha256_file(backup_path)
    sidecar_path = write_sha256_sidecar(backup_path, backup_sha256)

    manifest = inspect_snapshot(backup_path)
    manifest["source_filename"] = source_resolved.name
    manifest["source_size_bytes"] = source_size_before
    manifest["source_sha256"] = source_sha256_before
    manifest["backup_filename"] = backup_path.name
    manifest["backup_size_bytes"] = backup_path.stat().st_size
    manifest["backup_sha256"] = backup_sha256

    manifest_path = backup_path.with_suffix(".manifest.json")
    _atomic_write_text(manifest_path, json.dumps(manifest, indent=2, sort_keys=True) + "\n", mode=0o600)

    errors = verify_manifest_assertions(manifest, expect_baseline=expect_baseline) if verify_invariants else []
    if errors:
        raise RuntimeError("Manifest verification failed: " + "; ".join(errors))

    return {
        "backup_path": str(backup_path),
        "sha256_path": str(sidecar_path),
        "manifest_path": str(manifest_path),
        "source_filename": source_resolved.name,
        "source_sha256": source_sha256_before,
        "backup_sha256": backup_sha256,
        "integrity_check": manifest["integrity_check"],
        "foreign_key_violations": manifest["foreign_key_violations"],
        "table_counts": manifest["table_counts"],
        "audit_chain": manifest["audit_chain"],
        "audit_head": manifest["audit_head"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create a consistent SQLite backup, SHA-256 sidecar, and verified 11-table manifest.",
    )
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE, help="Source SQLite database path")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Output directory for backups")
    parser.add_argument("--label", default="baseline", help="Backup label (alphanumeric, '_' or '-')")
    parser.add_argument(
        "--expect-baseline",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Assert baseline counts (22/33/44/264/47) and 47 audit records",
    )
    args = parser.parse_args(argv)

    try:
        summary = create_backup(
            source=args.source,
            output_dir=args.output_dir,
            label=args.label,
            expect_baseline=args.expect_baseline,
        )
    except Exception as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, indent=2), file=sys.stderr)
        return 1

    print(json.dumps({"status": "ok", **summary}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
