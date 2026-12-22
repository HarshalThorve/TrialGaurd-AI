"""Shared operations used by both the API and the demo seeder."""
import hashlib
from fastapi import HTTPException
from sqlalchemy.orm import Session
from .. import audit, models
from ..engine.matching import evaluate


def text_hash(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode()).hexdigest()


def latest_criteria(db: Session, trial_id: str):
    return (db.query(models.TrialCriteria).filter_by(trial_id=trial_id)
            .order_by(models.TrialCriteria.version.desc()).first())


def save_criteria(db: Session, trial: models.ClinicalTrial, criteria: list[dict], origin: str):
    prev = latest_criteria(db, trial.id)
    row = models.TrialCriteria(trial_id=trial.id, version=(prev.version + 1 if prev else 1), origin=origin,
                               criteria=criteria, text_hash=text_hash(trial.eligibility_text))
    db.add(row)
    db.flush()
    return row


def run_matching(db: Session, trial_id: str, patient_ids=None, reviewer_id="R001"):
    trial = db.get(models.ClinicalTrial, trial_id)
    if not trial:
        raise HTTPException(404, "Trial not found")
    crit = latest_criteria(db, trial_id)
    if not crit or not any(c["status"] == "VERIFIED" for c in crit.criteria):
        raise HTTPException(409, "Verify at least one criterion for this trial before matching.")
    if crit.text_hash != text_hash(trial.eligibility_text):
        raise HTTPException(409, "The trial's eligibility text changed since these criteria were created. "
                                 "Extract and verify them again.")
    q = db.query(models.PatientProfile).filter_by(is_deleted=False)
    if patient_ids is not None:
        q = q.filter(models.PatientProfile.id.in_(patient_ids))
    results = []
    for p in q.order_by(models.PatientProfile.id):
        outcome = evaluate(crit.criteria, p.data)
        res = models.MatchingResult(trial_id=trial_id, patient_id=p.id, criteria_id=crit.id,
                                    classification=outcome["classification"], reasons=outcome["reasons"],
                                    patient_snapshot={**p.data, "_updated_at": p.updated_at})
        res.evaluations = [models.CriterionEvaluation(criterion_id=e["criterion_id"], detail=e)
                           for e in outcome["evaluations"]]
        db.add(res)
        db.flush()
        results.append(res)
        audit.log(db, f"Evaluated: {res.classification} (criteria v{crit.version})", "Matching Agent",
                  trial_id, p.id, reviewer_id)
    return results


def latest_results(db: Session):
    """Most recent result per (trial, patient), excluding deleted patients."""
    out = {}
    q = (db.query(models.MatchingResult).join(models.PatientProfile,
         models.PatientProfile.id == models.MatchingResult.patient_id)
         .filter(models.PatientProfile.is_deleted.is_(False)).order_by(models.MatchingResult.id))
    for r in q:
        out[(r.trial_id, r.patient_id)] = r
    return sorted(out.values(), key=lambda r: (r.trial_id, r.patient_id))
