"""Fail-closed SQLite rollback rehearsal (--drill) and confirmation-gated restore (--restore)."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from backup_sqlite import (  # noqa: E402
    BACKEND_DIR,
    create_backup,
    inspect_snapshot,
    read_sha256_sidecar,
    sha256_file,
    verify_manifest_assertions,
    write_sha256_sidecar,
)

DEFAULT_SAFETY_BACKUP_DIR = BACKEND_DIR / "backups" / "pre-restore"
_CHUNK_BYTES = 65536


def _verify_source_backup(backup: Path, sha256_path: Path, manifest_path: Path) -> tuple[str, dict]:
    """Validate existence and SHA-256 consistency of backup, sidecar, and manifest."""
    for label, path in (("backup", backup), ("sha256 sidecar", sha256_path), ("manifest", manifest_path)):
        if not path.is_file():
            raise FileNotFoundError(f"Missing {label} file: {path}")

    expected_digest, sidecar_name = read_sha256_sidecar(sha256_path)
    if sidecar_name != backup.name:
        raise ValueError(
            f"Checksum sidecar filename mismatch: expected {backup.name!r}, found {sidecar_name!r}"
        )

    actual_digest = sha256_file(backup)
    if actual_digest != expected_digest:
        raise ValueError(
            f"Backup SHA-256 mismatch for {backup.name}: expected {expected_digest}, got {actual_digest}"
        )

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("backup_sha256") != expected_digest:
        raise ValueError(
            f"Manifest backup_sha256 ({manifest.get('backup_sha256')}) does not match {expected_digest}"
        )
    return expected_digest, manifest


def _compare_manifests(expected: dict, restored: dict) -> list[str]:
    """Compare all 11 tables, PK checksums, max_id values, and audit chain across manifests."""
    mismatches: list[str] = []
    exp_tables = expected.get("tables") or {}
    res_tables = restored.get("tables") or {}
    if set(exp_tables.keys()) != set(res_tables.keys()):
        mismatches.append(
            f"Table set mismatch: expected {sorted(exp_tables.keys())}, got {sorted(res_tables.keys())}"
        )
        return mismatches

    for table in sorted(exp_tables.keys()):
        e_info = exp_tables[table]
        r_info = res_tables[table]
        for field in ("row_count", "pk_column", "max_id", "pk_sha256"):
            if e_info.get(field) != r_info.get(field):
                mismatches.append(
                    f"{table}.{field} mismatch: expected {e_info.get(field)!r}, got {r_info.get(field)!r}"
                )

    if restored.get("audit_chain") != expected.get("audit_chain"):
        mismatches.append(
            f"audit_chain mismatch: expected {expected.get('audit_chain')!r}, got {restored.get('audit_chain')!r}"
        )
    if restored.get("audit_head") != expected.get("audit_head"):
        mismatches.append(
            f"audit_head mismatch: expected {expected.get('audit_head')!r}, got {restored.get('audit_head')!r}"
        )
    return mismatches


def _verify_backup_in_temp(
    backup: Path,
    expected_digest: str,
    expected_manifest: dict,
    expect_baseline: bool,
) -> tuple[dict, list[str], list[str]]:
    """Copy backup to a clean temp directory and verify checksum, integrity, parity, and chain."""
    with tempfile.TemporaryDirectory(prefix="trialguard_rollback_drill_") as tmpdir:
        restored_path = Path(tmpdir) / "restored.db"
        shutil.copy2(backup, restored_path)
        restored_digest = sha256_file(restored_path)
        if restored_digest != expected_digest:
            raise ValueError(
                f"Restored temp copy SHA-256 mismatch: expected {expected_digest}, got {restored_digest}"
            )
        restored_manifest = inspect_snapshot(restored_path)
        assertion_errors = verify_manifest_assertions(restored_manifest, expect_baseline=expect_baseline)
        mismatches = _compare_manifests(expected_manifest, restored_manifest)
    return restored_manifest, assertion_errors, mismatches


def run_drill(
    backup: Path,
    sha256_path: Path,
    manifest_path: Path,
    live_db: Path | None,
    expect_baseline: bool,
) -> tuple[int, dict]:
    """Perform a non-destructive temp-directory restore rehearsal."""
    live_before = sha256_file(live_db) if (live_db is not None and live_db.is_file()) else None
    started = time.perf_counter()
    errors: list[str] = []
    mismatches: list[str] = []
    restored_manifest: dict | None = None
    sha256_verified = False

    try:
        expected_digest, expected_manifest = _verify_source_backup(backup, sha256_path, manifest_path)
        sha256_verified = True
        restored_manifest, assertion_errors, mismatches = _verify_backup_in_temp(
            backup=backup,
            expected_digest=expected_digest,
            expected_manifest=expected_manifest,
            expect_baseline=expect_baseline,
        )
        errors.extend(assertion_errors)
    except Exception as exc:
        errors.append(str(exc))

    elapsed = round(time.perf_counter() - started, 4)
    live_unchanged: bool | None = None
    if live_db is not None:
        if live_before is None or not live_db.is_file():
            live_unchanged = False
            errors.append(f"Live database missing during drill verification: {live_db}")
        else:
            live_after = sha256_file(live_db)
            live_unchanged = live_before == live_after
            if not live_unchanged:
                errors.append("Live database SHA-256 changed during drill")

    ok = not errors and not mismatches and (live_unchanged is not False)
    report = {
        "mode": "drill",
        "status": "pass" if ok else "fail",
        "elapsed_seconds": elapsed,
        "backup_filename": backup.name,
        "sha256_verified": sha256_verified,
        "integrity_check": restored_manifest.get("integrity_check") if restored_manifest else None,
        "foreign_key_violations": restored_manifest.get("foreign_key_violations") if restored_manifest else None,
        "table_counts": restored_manifest.get("table_counts") if restored_manifest else None,
        "manifest_mismatches": mismatches,
        "audit_chain": restored_manifest.get("audit_chain") if restored_manifest else None,
        "live_db_unchanged": live_unchanged,
        "errors": errors,
    }
    return (0 if ok else 1), report


def _check_no_sqlite_sidecars(target: Path) -> None:
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(f"{target}{suffix}")
        if sidecar.exists():
            raise RuntimeError(
                f"Active SQLite sidecar {sidecar.name} detected; stop the application before restoring"
            )


def _atomic_copy_db(source: Path, target: Path) -> None:
    """Atomically replace target SQLite file via fsync'd staging copy."""
    target.parent.mkdir(parents=True, exist_ok=True)
    staged: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=target.parent,
            prefix=f".restore-{target.name}-",
            suffix=".db",
            delete=False,
        ) as dst:
            staged = Path(dst.name)
            with source.open("rb") as src:
                while chunk := src.read(_CHUNK_BYTES):
                    dst.write(chunk)
            dst.flush()
            os.fsync(dst.fileno())
        os.chmod(staged, 0o600)
        os.replace(staged, target)
        staged = None
    except Exception:
        if staged is not None and staged.exists():
            staged.unlink(missing_ok=True)
        raise


def _preserve_pre_restore_target(target: Path, safety_backup_dir: Path) -> tuple[str | None, str | None]:
    """Best-effort safety copy of the stopped target before replacement (never blocks recovery)."""
    try:
        info = create_backup(
            source=target,
            output_dir=safety_backup_dir,
            label="pre-restore",
            expect_baseline=False,
            verify_invariants=False,
        )
        return info["backup_path"], None
    except Exception as backup_exc:
        try:
            safety_backup_dir.mkdir(parents=True, exist_ok=True)
            os.chmod(safety_backup_dir, 0o700)
            stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
            raw_copy = safety_backup_dir / f"trialguard-pre-restore-raw-{stamp}.db"
            _atomic_copy_db(target, raw_copy)
            write_sha256_sidecar(raw_copy, sha256_file(raw_copy))
            return str(raw_copy), f"Fallback raw safety copy saved after snapshot warning: {backup_exc}"
        except Exception as fallback_exc:
            return None, f"Pre-restore safety copy skipped ({backup_exc}; raw fallback failed: {fallback_exc})"


def run_restore(
    backup: Path,
    sha256_path: Path,
    manifest_path: Path,
    target: Path | None,
    confirm_restore: bool,
    safety_backup_dir: Path,
    expect_baseline: bool,
) -> tuple[int, dict]:
    """Fail-closed restore gated on --confirm-restore, sidecar checks, and pre-restore safety backup."""
    if not confirm_restore:
        return 1, {
            "mode": "restore",
            "status": "fail",
            "error": "Refusing destructive restore without --confirm-restore flag",
        }
    if target is None:
        return 1, {
            "mode": "restore",
            "status": "fail",
            "error": "--target is required when running --restore",
        }

    backup_resolved = backup.resolve()
    target_resolved = target.resolve()
    if target_resolved == backup_resolved:
        return 1, {
            "mode": "restore",
            "status": "fail",
            "error": "Refusing restore when --target matches --backup",
        }

    try:
        _check_no_sqlite_sidecars(target_resolved)
        expected_digest, expected_manifest = _verify_source_backup(backup_resolved, sha256_path, manifest_path)
        _, assertion_errors, mismatches = _verify_backup_in_temp(
            backup=backup_resolved,
            expected_digest=expected_digest,
            expected_manifest=expected_manifest,
            expect_baseline=expect_baseline,
        )
        if assertion_errors or mismatches:
            raise RuntimeError("; ".join(assertion_errors + mismatches))

        safety_backup_path: str | None = None
        safety_backup_warning: str | None = None
        if target_resolved.exists():
            safety_backup_path, safety_backup_warning = _preserve_pre_restore_target(
                target_resolved,
                safety_backup_dir,
            )

        _atomic_copy_db(backup_resolved, target_resolved)

        post_digest = sha256_file(target_resolved)
        if post_digest != expected_digest:
            raise RuntimeError(
                f"Post-restore SHA-256 mismatch on {target_resolved.name}: expected {expected_digest}, got {post_digest}"
            )
        post_manifest = inspect_snapshot(target_resolved)
        post_errors = verify_manifest_assertions(post_manifest, expect_baseline=expect_baseline)
        post_mismatches = _compare_manifests(expected_manifest, post_manifest)
        if post_errors or post_mismatches:
            raise RuntimeError("; ".join(post_errors + post_mismatches))

        return 0, {
            "mode": "restore",
            "status": "pass",
            "target": str(target_resolved),
            "restored_sha256": post_digest,
            "safety_backup_path": safety_backup_path,
            "safety_backup_warning": safety_backup_warning,
            "integrity_check": post_manifest["integrity_check"],
            "foreign_key_violations": post_manifest["foreign_key_violations"],
            "table_counts": post_manifest["table_counts"],
            "audit_chain": post_manifest["audit_chain"],
        }
    except Exception as exc:
        return 1, {"mode": "restore", "status": "fail", "error": str(exc)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fail-closed SQLite backup verification drill and restore utility.",
    )
    mode_group = parser.add_mutually_exclusive_group(required=True)
    mode_group.add_argument("--drill", action="store_true", help="Non-destructive temp-directory restore drill")
    mode_group.add_argument("--restore", action="store_true", help="Replace --target (requires --confirm-restore)")

    parser.add_argument("--backup", type=Path, required=True, help="Path to backup .db file")
    parser.add_argument("--sha256", type=Path, default=None, help="Path to .sha256 sidecar")
    parser.add_argument("--manifest", type=Path, default=None, help="Path to .manifest.json file")
    parser.add_argument("--live-db", type=Path, default=None, help="Optional live DB to verify remains untouched")
    parser.add_argument("--target", type=Path, default=None, help="Target SQLite path for --restore")
    parser.add_argument("--confirm-restore", action="store_true", help="Required acknowledgment for --restore")
    parser.add_argument(
        "--safety-backup-dir",
        type=Path,
        default=DEFAULT_SAFETY_BACKUP_DIR,
        help="Directory for pre-restore safety backups",
    )
    parser.add_argument(
        "--expect-baseline",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Assert baseline counts (22/33/44/264/47) and 47 audit records",
    )
    args = parser.parse_args(argv)

    sha256_path = args.sha256 or Path(f"{args.backup}.sha256")
    manifest_path = args.manifest or args.backup.with_suffix(".manifest.json")

    if args.drill:
        code, report = run_drill(
            backup=args.backup,
            sha256_path=sha256_path,
            manifest_path=manifest_path,
            live_db=args.live_db,
            expect_baseline=args.expect_baseline,
        )
    else:
        code, report = run_restore(
            backup=args.backup,
            sha256_path=sha256_path,
            manifest_path=manifest_path,
            target=args.target,
            confirm_restore=args.confirm_restore,
            safety_backup_dir=args.safety_backup_dir,
            expect_baseline=args.expect_baseline,
        )

    print(json.dumps(report, indent=2), file=(sys.stdout if code == 0 else sys.stderr))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
