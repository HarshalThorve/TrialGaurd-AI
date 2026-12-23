from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from .. import models
from ..database import get_db
from ..schemas import CriteriaSave
from ..services import core, extraction, workflows
from ..services.workflows import criteria_payload, get_trial
from ..services.workflows import trial_as_dict as as_dict

VALID_STATUSES = workflows.VALID_STATUSES

router = APIRouter(prefix="/api/trials", tags=["trials"])


@router.get("")
def list_trials(db: Session = Depends(get_db)):
    out = []
    for t in db.query(models.ClinicalTrial).order_by(models.ClinicalTrial.discovered_at.desc()):
        c = core.latest_criteria(db, t.id)
        out.append({**as_dict(t), "criteria_version": c.version if c else None,
                    "verified_count": sum(x["status"] == "VERIFIED" for x in c.criteria) if c else 0})
    return out


@router.get("/search")
def search(condition: str = Query("", max_length=200), keyword: str = Query("", max_length=200),
           status: str = Query("", pattern="^[A-Z_]*$"), phase: str = Query("", pattern="^(|EARLY_PHASE1|PHASE[1-4])$"),
           db: Session = Depends(get_db)):
    return workflows.discover_trials(db, condition=condition, keyword=keyword, status=status, phase=phase)


@router.get("/{trial_id}")
def detail(trial_id: str, db: Session = Depends(get_db)):
    t = get_trial(db, trial_id)
    sections = {"inclusion": [], "exclusion": []}
    for kind, line in extraction.split_sections(t.eligibility_text):
        sections[kind].append(line)
    return {**as_dict(t), **sections}


@router.get("/{trial_id}/criteria")
def get_criteria(trial_id: str, db: Session = Depends(get_db)):
    return criteria_payload(db, get_trial(db, trial_id))


@router.post("/{trial_id}/extract")
def extract(trial_id: str, method: str = Query("auto", pattern="^(auto|gemini|rules)$"),
            db: Session = Depends(get_db)):
    return workflows.extract_trial_criteria(db, trial_id=trial_id, method=method)


@router.put("/{trial_id}/criteria")
def save_criteria(trial_id: str, body: CriteriaSave, db: Session = Depends(get_db)):
    return workflows.save_verified_criteria(
        db,
        trial_id=trial_id,
        criteria=body.criteria,
        reviewer_id=body.reviewer_id,
    )
