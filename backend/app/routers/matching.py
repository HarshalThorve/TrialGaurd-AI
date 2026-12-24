import re
from collections import Counter

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import models
from ..database import get_db
from ..engine.matching import build_structured_criteria, evaluate
from ..schemas import CustomMatchRequest, CustomParseRequest, MatchRequest, ReviewIn
from ..services import core, workflows
from ..services.extraction import _clean_medication_value, deduplicate_criteria
from ..services.workflows import review_dict

router = APIRouter(prefix="/api", tags=["matching"])

_KNOWN_CONDITIONS = (
    (r"\b(?:type\s*(?:2|ii)\s*diabetes(?:\s*mellitus)?|type\s*(?:2|ii)\s*dm|t2dm?|dm\s*2)\b", "Type 2 Diabetes"),
    (r"\b(?:type\s*(?:1|i)\s*diabetes(?:\s*mellitus)?|type\s*(?:1|i)\s*dm|t1dm?|dm\s*1)\b", "Type 1 Diabetes"),
    (r"\b(?:chronic\s+kidney\s+disease|chronic\s+renal\s+disease|ckd)\b", "Chronic Kidney Disease"),
    (r"\b(?:hypertension|high\s+blood\s+pressure|htn)\b", "Hypertension"),
    (r"\b(?:hfref|heart\s+failure\s+with\s+reduced\s+ejection\s+fraction)\b", "HFrEF"),
    (r"\b(?:hfpef|heart\s+failure\s+with\s+preserved\s+ejection\s+fraction)\b", "HFpEF"),
    (r"\b(?:heart\s+failure|congestive\s+heart\s+failure|chf)\b", "Heart Failure"),
    (r"\b(?:masld|nafld|mash|nash|fatty\s+liver|steatotic\s+liver\s+disease)\b", "MASLD"),
    (r"\b(?:obesity|obese)\b", "Obesity"),
    (r"\b(?:copd|chronic\s+obstructive\s+pulmonary\s+disease)\b", "COPD"),
    (r"\b(?:asthma)\b", "Asthma"),
    (r"\b(?:atrial\s+fibrillation|afib|a-fib)\b", "Atrial Fibrillation"),
    (r"\b(?:dyslipidemia|hyperlipidemia|hypercholesterolemia)\b", "Dyslipidemia"),
)


def _infer_drug_class(name: str) -> str:
    low = name.lower()
    if "insulin" in low:
        return "insulin"
    if "metformin" in low:
        return "biguanide"
    if any(k in low for k in ("empagliflozin", "dapagliflozin", "canagliflozin", "sglt2")):
        return "sglt2 inhibitor"
    if any(k in low for k in ("semaglutide", "liraglutide", "dulaglutide", "glp-1", "glp1")):
        return "glp-1 agonist"
    if any(k in low for k in ("sacubitril", "entresto", "arni")):
        return "arni"
    if any(k in low for k in ("carvedilol", "metoprolol", "bisoprolol", "beta blocker")):
        return "beta blocker"
    if any(k in low for k in ("furosemide", "torsemide", "bumetanide", "loop diuretic")):
        return "loop diuretic"
    if any(k in low for k in ("apixaban", "rivaroxaban", "warfarin", "edoxaban", "dabigatran", "anticoagulant")):
        return "anticoagulant"
    if any(k in low for k in ("budesonide/formoterol", "fluticasone/salmeterol", "ics/laba")):
        return "ics/laba"
    if any(k in low for k in ("tiotropium", "umeclidinium", "lama")):
        return "lama"
    if any(k in low for k in ("albuterol", "salbutamol", "saba")):
        return "saba"
    if any(k in low for k in ("prednisone", "prednisolone", "methylprednisolone", "corticosteroid")):
        return "corticosteroid"
    if any(k in low for k in ("lisinopril", "enalapril", "ramipril", "ace inhibitor")):
        return "ace inhibitor"
    if any(k in low for k in ("losartan", "valsartan", "olmesartan", "arb")):
        return "arb"
    if any(k in low for k in ("atorvastatin", "rosuvastatin", "simvastatin", "statin")):
        return "statin"
    return ""


def _summary_from_maps(r, patients_by_id, latest_criteria_by_trial):
    patient = patients_by_id.get(r.patient_id)
    current = latest_criteria_by_trial.get(r.trial_id)
    stale = (
        current is None
        or current.id != r.criteria_id
        or patient is None
        or patient.updated_at != r.patient_snapshot.get("_updated_at")
    )
    return {
        "id": r.id,
        "trial_id": r.trial_id,
        "patient_id": r.patient_id,
        "classification": r.classification,
        "reasons": r.reasons,
        "created_at": r.created_at,
        "criteria_version": r.criteria.version,
        "stale": stale,
        "review": review_dict(r.reviews[-1]) if r.reviews else None,
    }


def _summarize_rows(db: Session, rows):
    if not rows:
        return []
    patient_ids = {r.patient_id for r in rows}
    trial_ids = {r.trial_id for r in rows}
    patients_by_id = {
        p.id: p
        for p in db.query(models.PatientProfile)
        .filter(models.PatientProfile.id.in_(patient_ids))
        .all()
    }
    latest_crit_ids = (
        db.query(func.max(models.TrialCriteria.id).label("max_id"))
        .filter(models.TrialCriteria.trial_id.in_(trial_ids))
        .group_by(models.TrialCriteria.trial_id)
        .subquery()
    )
    latest_criteria_by_trial = {
        c.trial_id: c
        for c in db.query(models.TrialCriteria)
        .join(latest_crit_ids, models.TrialCriteria.id == latest_crit_ids.c.max_id)
        .all()
    }
    return [_summary_from_maps(r, patients_by_id, latest_criteria_by_trial) for r in rows]


def _pending_queue_rows(latest):
    return [
        r for r in latest
        if r.classification in ("NEEDS REVIEW", "POTENTIAL MATCH")
        and (not r.reviews or r.reviews[-1].decision == "UNRESOLVED")
    ]


def summary(db, r):
    patient = db.get(models.PatientProfile, r.patient_id)
    current = core.latest_criteria(db, r.trial_id)
    return _summary_from_maps(
        r,
        {r.patient_id: patient} if patient else {},
        {r.trial_id: current} if current else {},
    )


@router.post("/match")
def match(body: MatchRequest, db: Session = Depends(get_db)):
    user = workflows.validate_authorized_reviewer(db, body.reviewer_id, "match")
    return [summary(db, r) for r in core.run_matching(db, body.trial_id, body.patient_ids, user.id)]


@router.post("/matching/custom")
def match_custom(body: CustomMatchRequest, db: Session = Depends(get_db)):
    """Evaluate a transient custom patient strictly in memory without any DB writes."""
    trial = db.get(models.ClinicalTrial, body.trial_id)
    if not trial:
        raise HTTPException(404, "Trial not found")
    crit = core.latest_criteria(db, body.trial_id)
    if not crit or not crit.criteria:
        raise HTTPException(409, "Extract criteria for this trial before running a custom test.")

    has_verified = any(c.get("status") == "VERIFIED" for c in crit.criteria)
    preliminary_mode = not has_verified
    if preliminary_mode:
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

    trial_meta = getattr(trial, "eligibility_metadata", None)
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

    p = body.patient
    labs: dict[str, dict] = {}
    if p.bmi is not None:
        labs["bmi"] = {"value": p.bmi, "unit": "kg/m2"}
    if p.hba1c is not None:
        labs["hba1c"] = {"value": p.hba1c, "unit": p.hba1c_unit}
    for field_key, unit_label in (
        ("egfr", "mL/min/1.73m2"),
        ("systolic_bp", "mmHg"),
        ("diastolic_bp", "mmHg"),
        ("lvef", "%"),
        ("nt_probnp", "pg/mL"),
        ("nyha_class", ""),
        ("ldl", "mg/dL"),
        ("heart_rate", "bpm"),
        ("alt", "U/L"),
        ("ast", "U/L"),
        ("triglycerides", "mg/dL"),
        ("fev1_pct", "%"),
        ("eosinophils", "cells/uL"),
        ("smoking_pack_years", "pack-years"),
    ):
        val = getattr(p, field_key, None)
        if val is not None:
            labs[field_key] = {"value": val, "unit": unit_label}

    meds = [
        {"name": m.strip(), "drug_class": _infer_drug_class(m), "status": "current"}
        for m in p.medications
        if m and m.strip()
    ]
    history = [h.strip() for h in p.medical_history if h and h.strip()]

    patient_profile = {
        "name": (p.name or "").strip() or None,
        "scenario": "Custom live test profile (not saved)",
        "age": p.age,
        "gender": (p.gender or "").strip() or None,
        "diagnosis": p.condition.strip(),
        "diagnosis_duration_months": p.diagnosis_duration_months,
        "labs": labs,
        "medications": meds,
        "treatments": [],
        "conditions": history,
        "medical_history": history,
        "medications_complete": bool(meds),
        "conditions_complete": bool(history),
        "treatments_complete": False,
    }

    outcome = evaluate(eval_criteria, patient_profile)
    reasons = list(outcome["reasons"])
    if preliminary_mode:
        for ev in outcome["evaluations"]:
            if ev["criterion_id"] in unverified_ids:
                ev["verified"] = False
                ev["preliminary"] = True
        flag_note = f"Preliminary screening: {len(unverified_ids)} rule(s) are not yet human-verified."
        if flag_note not in reasons:
            reasons.append(flag_note)

    evals = outcome["evaluations"]
    passed_count = sum(1 for e in evals if e["result"] == "PASS")
    failed_count = sum(1 for e in evals if e["result"] == "FAIL")
    unknown_count = sum(1 for e in evals if e["result"] == "UNKNOWN")

    return {
        "id": None,
        "is_custom": True,
        "patient_id": "CUSTOM",
        "patient_label": (p.name or "").strip() or "Custom Test Patient",
        "trial_id": trial.id,
        "trial_title": trial.title,
        "criteria_version": crit.version,
        "classification": outcome["classification"],
        "reasons": reasons,
        "summary": reasons[0] if reasons else outcome["classification"],
        "evaluations": evals,
        "criteria_results": evals,
        "passed_count": passed_count,
        "failed_count": failed_count,
        "unknown_count": unknown_count,
        "patient": patient_profile,
        "patient_profile": patient_profile,
        "stale": False,
        "preliminary": preliminary_mode,
        "review": None,
    }


@router.post("/matching/parse-custom-text")
def parse_custom_text(body: CustomParseRequest):
    """Lightweight deterministic parser extracting structured fields from plain-English text."""
    text = body.text.strip()
    low = text.lower()
    out: dict = {
        "condition": body.default_condition.strip() or None,
        "age": None,
        "gender": None,
        "bmi": None,
        "hba1c": None,
        "hba1c_unit": "%",
        "diagnosis_duration_months": None,
    }

    age_m = (
        re.search(r"\b(\d{1,3})\s*(?:-?\s*years?\s*old|y/?o)\b", low)
        or re.search(r"\bage[d]?\s*[:=]?\s*(\d{1,3})\b", low)
    )
    if age_m:
        age_val = int(age_m.group(1))
        if 0 <= age_val <= 120:
            out["age"] = age_val

    if re.search(r"\b(female|woman|lady)\b", low):
        out["gender"] = "Female"
    elif re.search(r"\b(male|man|gentleman)\b", low):
        out["gender"] = "Male"

    bmi_m = re.search(r"\bbmi\s*(?:is|of|:|=)?\s*(\d{1,2}(?:\.\d{1,2})?)\b", low)
    if bmi_m:
        out["bmi"] = float(bmi_m.group(1))

    a1c_m = re.search(r"\b(?:hba1c|a1c)\s*(?:is|of|:|=)?\s*(\d{1,3}(?:\.\d{1,2})?)\s*(%|mmol/mol)?\b", low)
    if a1c_m:
        val = float(a1c_m.group(1))
        unit = a1c_m.group(2)
        if unit == "mmol/mol" or (unit is None and val > 20):
            out["hba1c_unit"] = "mmol/mol"
        else:
            out["hba1c_unit"] = "%"
        out["hba1c"] = val

    dur_m = re.search(
        r"\b(?:for|duration(?:\s+of)?|diagnosed(?:\s+about)?)\s*(\d+(?:\.\d+)?)\s*(years?|yrs?|months?|mos?|weeks?|wks?|days?)\b",
        low,
    )
    if not dur_m:
        dur_m = re.search(r"\b(\d+(?:\.\d+)?)\s*(years?|yrs?|months?|mos?)\s*(?:ago|history|duration)\b", low)
    if dur_m:
        num = float(dur_m.group(1))
        u = dur_m.group(2)
        if u.startswith("y"):
            out["diagnosis_duration_months"] = round(num * 12, 1)
        elif u.startswith("w"):
            out["diagnosis_duration_months"] = round(num / 4.345, 1)
        elif u.startswith("d"):
            out["diagnosis_duration_months"] = round(num / 30.4375, 1)
        else:
            out["diagnosis_duration_months"] = round(num, 1)

    for pattern, canonical in _KNOWN_CONDITIONS:
        if re.search(pattern, low):
            out["condition"] = canonical
            break

    return out


@router.get("/results")
def results(trial_id: str = "", db: Session = Depends(get_db)):
    return _summarize_rows(db, core.latest_results(db, trial_id=trial_id or None))


@router.get("/results/{result_id}")
def result_detail(result_id: int, db: Session = Depends(get_db)):
    r = db.get(models.MatchingResult, result_id)
    if not r:
        raise HTTPException(404, "Result not found")
    trial = db.get(models.ClinicalTrial, r.trial_id)
    return {**summary(db, r), "evaluations": [e.detail for e in r.evaluations], "patient": r.patient_snapshot,
            "trial_title": trial.title if trial else r.trial_id,
            "eligibility_text": trial.eligibility_text if trial else "",
            "history": [review_dict(h) for h in r.reviews]}


@router.get("/reviews/queue")
def queue(db: Session = Depends(get_db)):
    # Every POTENTIAL MATCH and NEEDS REVIEW result requires qualified human review until resolved.
    return _summarize_rows(db, _pending_queue_rows(core.latest_results(db)))


@router.get("/reviews")
def history(db: Session = Depends(get_db)):
    rows = (
        db.query(
            models.HumanReview,
            models.MatchingResult.trial_id,
            models.MatchingResult.patient_id,
        )
        .join(models.MatchingResult, models.MatchingResult.id == models.HumanReview.result_id)
        .order_by(models.HumanReview.id.desc())
        .limit(200)
        .all()
    )
    return [{**review_dict(h), "trial_id": trial_id, "patient_id": patient_id} for h, trial_id, patient_id in rows]


@router.post("/reviews", status_code=201)
def add_review(body: ReviewIn, db: Session = Depends(get_db)):
    return workflows.create_review(db, body)


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db)):
    latest = core.latest_results(db)
    counts = Counter(r.classification for r in latest)
    pending_rows = _pending_queue_rows(latest)
    q_counts = Counter(r.classification for r in pending_rows)
    trials = db.query(models.ClinicalTrial).all()
    recent = sorted(trials, key=lambda t: t.discovered_at, reverse=True)[:5]
    activity = db.query(models.AuditLog).order_by(models.AuditLog.id.desc()).limit(8)
    return {"trials": len(trials), "live_trials": sum(not t.is_sample for t in trials),
            "profiles_screened": len({r.patient_id for r in latest}), "evaluations": len(latest),
            "matches": counts["POTENTIAL MATCH"], "mismatches": counts["POTENTIAL MISMATCH"],
            "needs_review": len(pending_rows),
            "needs_review_only": q_counts["NEEDS REVIEW"],
            "potential_matches_unreviewed": q_counts["POTENTIAL MATCH"],
            "distribution": [{"name": k, "value": counts[k]} for k in
                             ("POTENTIAL MATCH", "POTENTIAL MISMATCH", "NEEDS REVIEW")],
            "statuses": [{"name": k.replace("_", " "), "value": v}
                         for k, v in Counter(t.status for t in trials).items()],
            "recent_trials": [{"id": t.id, "title": t.title, "is_sample": t.is_sample, "status": t.status}
                              for t in recent],
            "activity": [{"id": a.id, "timestamp": a.timestamp, "action": a.action, "module": a.module,
                          "patient_id": a.patient_id, "trial_id": a.trial_id} for a in activity]}
