"""Shared operations used by both the API and the demo seeder."""
import hashlib

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from .. import audit, models
from ..engine.matching import build_structured_criteria, evaluate
from .extraction import _clean_medication_value, deduplicate_criteria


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


def run_matching(
    db: Session,
    trial_id: str,
    patient_ids=None,
    reviewer_id="R001",
    *,
    allow_preliminary: bool = False,
):
    trial = db.get(models.ClinicalTrial, trial_id)
    if not trial:
        raise HTTPException(404, "Trial not found")
    crit = latest_criteria(db, trial_id)
    has_verified = bool(crit and any(c["status"] == "VERIFIED" for c in crit.criteria))
    if not crit or (not has_verified and not allow_preliminary):
        raise HTTPException(409, "Verify at least one criterion for this trial before matching.")
    if crit.text_hash != text_hash(trial.eligibility_text):
        raise HTTPException(409, "The trial's eligibility text changed since these criteria were created. "
                                 "Extract and verify them again.")
    preliminary_mode = not has_verified and allow_preliminary
    if preliminary_mode:
        # Evaluate grounded DRAFT rules in memory without mutating persisted TrialCriteria statuses.
        eval_criteria = [
            {**c, "status": "VERIFIED"} if c.get("status") == "DRAFT" else dict(c)
            for c in crit.criteria
        ]
        unverified_ids = {
            c.get("id") or f"C{i + 1}"
            for i, c in enumerate(crit.criteria)
            if c.get("status") != "VERIFIED"
        }
    else:
        eval_criteria = [dict(c) for c in crit.criteria]
        unverified_ids = set()

    # Always enforce ClinicalTrials.gov structured eligibility bounds as verified hard rules.
    trial_meta = getattr(trial, "eligibility_metadata", None)
    # Clean legacy stray time-window units on categorical medication rules and deduplicate at eval time.
    cleaned_eval = []
    for c in eval_criteria:
        cc = dict(c)
        if str(cc.get("field") or "").strip().lower() == "medication":
            if cc.get("value") is not None:
                cc["value"] = _clean_medication_value(cc["value"])
            if cc.get("target") is not None:
                cc["target"] = _clean_medication_value(cc["target"])
            if str(cc.get("operator") or "").upper() not in ("WITHIN", "NOT_WITHIN") and str(cc.get("unit") or "").strip().lower() in ("day", "days", "week", "weeks", "month", "months", "year", "years"):
                cc["unit"] = None
        cleaned_eval.append(cc)
    eval_criteria = deduplicate_criteria(cleaned_eval, eligibility_metadata=trial_meta)
    struct_rules = build_structured_criteria(trial_meta, eval_criteria)
    if struct_rules:
        eval_criteria = [*struct_rules, *eval_criteria]

    q = db.query(models.PatientProfile).filter_by(is_deleted=False)
    if patient_ids is not None:
        q = q.filter(models.PatientProfile.id.in_(patient_ids))
    results = []
    for p in q.order_by(models.PatientProfile.id):
        outcome = evaluate(eval_criteria, p.data)
        reasons = list(outcome["reasons"])
        if preliminary_mode:
            for e in outcome["evaluations"]:
                if e["criterion_id"] in unverified_ids:
                    e["verified"] = False
                    e["preliminary"] = True
            flag_note = (
                f"Preliminary screening: {len(unverified_ids)} rule(s) are not yet human-verified."
            )
            if flag_note not in reasons:
                reasons.append(flag_note)
        res = models.MatchingResult(trial_id=trial_id, patient_id=p.id, criteria_id=crit.id,
                                    classification=outcome["classification"], reasons=reasons,
                                    patient_snapshot={**p.data, "_updated_at": p.updated_at})
        res.evaluations = [models.CriterionEvaluation(criterion_id=e["criterion_id"], detail=e)
                           for e in outcome["evaluations"]]
        db.add(res)
        db.flush()
        results.append(res)
        action = (
            f"Evaluated (preliminary): {res.classification} (criteria v{crit.version}, unverified rules flagged)"
            if preliminary_mode
            else f"Evaluated: {res.classification} (criteria v{crit.version})"
        )
        audit.log(db, action, "Matching Agent", trial_id, p.id, reviewer_id)
    return results


def latest_results(db: Session, trial_id: str | None = None):
    """Most recent result per (trial, patient), excluding deleted patients."""
    subq = (
        db.query(func.max(models.MatchingResult.id).label("max_id"))
        .join(
            models.PatientProfile,
            models.PatientProfile.id == models.MatchingResult.patient_id,
        )
        .filter(models.PatientProfile.is_deleted.is_(False))
    )
    if trial_id:
        subq = subq.filter(models.MatchingResult.trial_id == trial_id)
    latest_ids = subq.group_by(
        models.MatchingResult.trial_id,
        models.MatchingResult.patient_id,
    ).subquery()
    return (
        db.query(models.MatchingResult)
        .join(latest_ids, models.MatchingResult.id == latest_ids.c.max_id)
        .options(
            selectinload(models.MatchingResult.reviews),
            selectinload(models.MatchingResult.criteria),
        )
        .order_by(models.MatchingResult.trial_id, models.MatchingResult.patient_id)
        .all()
    )
