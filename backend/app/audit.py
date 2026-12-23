import hashlib
import json
import logging
import threading

from sqlalchemy import text
from sqlalchemy.orm import Session

from .models import AuditLog, now

logger = logging.getLogger(__name__)
GENESIS = "0" * 64
# In-process thread lock for SQLite + local serialization; PostgreSQL also acquires
# a transaction-scoped advisory lock (`pg_advisory_xact_lock`) inside `log()`.
_lock = threading.Lock()
_AUDIT_ADVISORY_LOCK_KEY = 6076500192843082068
FIELDS = ("timestamp", "action", "module", "trial_id", "patient_id", "reviewer_id", "details", "prev_hash")


def _acquire_audit_lock(db: Session) -> None:
    """Serialize concurrent PostgreSQL audit-chain appends within the current transaction."""
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _AUDIT_ADVISORY_LOCK_KEY})


def compute_hash(entry: AuditLog) -> str:
    blob = json.dumps({f: getattr(entry, f) for f in FIELDS}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


def log(db: Session, action: str, module: str, trial_id=None, patient_id=None, reviewer_id=None, details=""):
    """Append a hash-linked event and commit it together with the pending changes."""
    with _lock:
        try:
            _acquire_audit_lock(db)
            last = db.query(AuditLog).order_by(AuditLog.id.desc()).first()
            entry = AuditLog(timestamp=now(), action=action, module=module, trial_id=trial_id,
                             patient_id=patient_id, reviewer_id=reviewer_id, details=str(details or ""),
                             prev_hash=last.hash if last else GENESIS)
            entry.hash = compute_hash(entry)
            db.add(entry)
            db.commit()
        except Exception:
            db.rollback()
            logger.exception("Failed to append audit event: %s (%s)", action, module)
            raise


def verify_chain(db: Session) -> dict:
    prev, count = GENESIS, 0
    for e in db.query(AuditLog).order_by(AuditLog.id):
        count += 1
        if e.prev_hash != prev or e.hash != compute_hash(e):
            return {"valid": False, "broken_at": e.id, "checked": count}
        prev = e.hash
    return {"valid": True, "broken_at": None, "checked": count}
