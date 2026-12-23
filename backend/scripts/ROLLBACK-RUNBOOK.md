# TrialGuard AI — SQLite Rollback Runbook

> **Safety Notice:** **DO NOT** run `--restore` against `backend/trialguard.db` during Phase 1 planning/backup readiness. Phase 1 exercises `--drill` only (or disposable temporary targets). Use `--restore` strictly for emergency recovery or an approved Phase 7 rollback.

---

## 1. Rollback Trigger Conditions

Trigger immediate rollback to the verified Phase 1 SQLite baseline if any of the following occur during migration or Phase 7 cutover:

- Backup or restored database SHA-256 checksum mismatch.
- Row count or field parity drift across any of the 11 ORM tables (`patient_profiles=22`, `clinical_trials=33`, `matching_results=44`, `criterion_evaluations=264`, `audit_logs=47`, etc.).
- `audit.verify_chain()` returns `valid: false` or `checked != 47` (or broken link after subsequent writes).
- PostgreSQL identity sequence collision (`UniqueViolation`) on new writes.
- HTTP `500`, connection/TLS/pooler error, or unexpected `/api/health`, `/api/dashboard`, or `/api/audit/verify` failure during live cutover smoke checks.

---

## 2. Preconditions

Before running `--restore` on a live runtime database:

1. **Stop the FastAPI / Uvicorn server** so no writers remain attached.
2. **Verify no active SQLite sidecars exist** next to the target (`backend/trialguard.db-wal`, `backend/trialguard.db-shm`, `backend/trialguard.db-journal`). `rollback_sqlite.py --restore` automatically aborts if any sidecar exists.
3. **Confirm all three Phase 1 baseline artifacts exist** in `backend/backups/`:
   - `trialguard-baseline-<UTC>.db`
   - `trialguard-baseline-<UTC>.db.sha256`
   - `trialguard-baseline-<UTC>.manifest.json`

---

## 3. Non-Destructive Rollback Drill (`--drill`, Safe Anytime)

Rehearses full SHA-256 verification, temp-directory restoration, `PRAGMA integrity_check`, `PRAGMA foreign_key_check`, 11-table manifest parity, and `audit.verify_chain()` without touching `backend/trialguard.db`:

```bash
backend/.venv/bin/python backend/scripts/rollback_sqlite.py \
  --drill \
  --backup backend/backups/<baseline>.db \
  --sha256 backend/backups/<baseline>.db.sha256 \
  --manifest backend/backups/<baseline>.manifest.json \
  --live-db backend/trialguard.db \
  --expect-baseline
```

Expected exit code: `0` with `"status": "pass"`, `"manifest_mismatches": []`, `"audit_chain": {"valid": true, "broken_at": null, "checked": 47}`, and `"live_db_unchanged": true`.

---

## 4. Emergency Restore (`--restore`, Emergency / Phase 7 Rollback Only)

> **Warning:** **DO NOT** run this command on `backend/trialguard.db` during Phase 1.

Only after stopping the server and confirming zero sidecars:

```bash
backend/.venv/bin/python backend/scripts/rollback_sqlite.py \
  --restore \
  --confirm-restore \
  --backup backend/backups/<baseline>.db \
  --sha256 backend/backups/<baseline>.db.sha256 \
  --manifest backend/backups/<baseline>.manifest.json \
  --target backend/trialguard.db \
  --expect-baseline
```

This verifies the source backup in a temp directory first, saves a timestamped `pre-restore` safety copy under `backend/backups/pre-restore/`, atomically replaces `backend/trialguard.db`, and re-verifies post-restore SHA-256, integrity, parity, and audit chain.

---

## 5. Phase 7 Runtime `.env` Revert Checklist

If reverting from Supabase PostgreSQL back to SQLite after cutover:

1. Stop `uvicorn` cleanly.
2. Restore `backend/trialguard.db` if needed via Section 4 (or verify existing untouched `backend/trialguard.db` matches the Phase 1 SHA-256 digest).
3. In `backend/.env` (never commit, print, or log `.env` secrets), restore `DATABASE_URL` to SQLite (e.g., `sqlite:///./trialguard.db` or remove PostgreSQL override so `config.py` defaults to `backend/trialguard.db`).
4. Restart the backend from the repository root (`--app-dir backend` required so `app.main` resolves):

   ```bash
   backend/.venv/bin/python -m uvicorn app.main:app --app-dir backend --port 8000
   ```
5. Verify live endpoints:
   - `GET /api/health` → `200`, `gemini_model: "gemini-3.5-flash-lite"`
   - `GET /api/dashboard` → baseline trial/evaluation counts match
   - `GET /api/audit/verify` → `{"valid": true, "broken_at": null, "checked": 47}`

---

## 6. Backup Preservation Rule

Keep the original Phase 1 baseline artifacts (`backend/backups/trialguard-baseline-<UTC>.*`) and any `backend/backups/pre-restore/` safety backups **untouched and out of Git** until full milestone sign-off.
