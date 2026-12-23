from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import audit, models, seed
from ..database import get_db
from ..schemas import PatientIn

router = APIRouter(prefix="/api/patients", tags=["patients"])


def as_dict(p):
    return {"id": p.id, "data": p.data, "updated_at": p.updated_at}


@router.get("")
def list_patients(q: str = "", db: Session = Depends(get_db)):
    rows = db.query(models.PatientProfile).filter_by(is_deleted=False).order_by(models.PatientProfile.id)
    needle = q.strip().lower()

    def haystack(p):
        d = p.data
        return " ".join([p.id, d.get("diagnosis") or "", d.get("gender") or "", d.get("scenario") or "",
                         *(d.get("conditions") or []), *(m.get("name") or "" for m in (d.get("medications") or []))]).lower()

    return [as_dict(p) for p in rows if needle in haystack(p)]


@router.post("", status_code=201)
def create(body: PatientIn, db: Session = Depends(get_db)):
    existing = db.get(models.PatientProfile, body.id)
    if existing:
        raise HTTPException(409, "That patient ID is already used (IDs of deleted profiles stay reserved).")
    p = models.PatientProfile(id=body.id, data=body.data.model_dump(mode="json"))
    db.add(p)
    audit.log(db, "Created synthetic profile", "Patient Profiles", patient_id=p.id)
    return as_dict(p)


@router.post("/import-samples")
def import_samples(db: Session = Depends(get_db)):
    stats: dict[str, int] = {}
    added = seed.import_patients(db, stats=stats)
    updated = stats.get("updated", 0)
    action = f"Imported {added} sample profiles"
    if updated:
        action += f" and backfilled labs for {updated} existing profile(s)"
    audit.log(db, action, "Patient Profiles")
    return {"added": added, "updated": updated}


def get_patient(db, pid):
    p = db.get(models.PatientProfile, pid)
    if not p or p.is_deleted:
        raise HTTPException(404, "Patient not found")
    return p


@router.put("/{pid}")
def update(pid: str, body: PatientIn, db: Session = Depends(get_db)):
    if body.id != pid:
        raise HTTPException(422, "Patient ID in request body must match the URL path.")
    p = get_patient(db, pid)
    p.data, p.updated_at = body.data.model_dump(mode="json"), models.now()
    audit.log(db, "Updated synthetic profile", "Patient Profiles", patient_id=pid)
    return as_dict(p)


@router.delete("/{pid}")
def delete(pid: str, db: Session = Depends(get_db)):
    p = get_patient(db, pid)
    p.is_deleted = True  # soft delete keeps past evaluations traceable
    audit.log(db, "Deleted synthetic profile", "Patient Profiles", patient_id=pid)
    return {"deleted": pid}
