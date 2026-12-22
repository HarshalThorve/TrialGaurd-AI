import hashlib
import json
import logging
import threading
from sqlalchemy.orm import Session
from .models import AuditLog, now

logger = logging.getLogger(__name__)
GENESIS = "0" * 64
# NOTE: Single-process lock only. Phase 3 (PostgreSQL) will replace this with DB advisory locks & append-only triggers.
_lock = threading.Lock()
FIELDS = ("timestamp", "action", "module", "trial_id", "patient_id", "reviewer_id", "details", "prev_hash")


def compute_hash(entry: AuditLog) -> str:
    blob = json.dumps({f: getattr(entry, f) for f in FIELDS}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


def log(db: Session, action: str, module: str, trial_id=None, patient_id=None, reviewer_id=None, details=""):
    """Append a hash-linked event and commit it together with the pending changes."""
    with _lock:
        try:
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
