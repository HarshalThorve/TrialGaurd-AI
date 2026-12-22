from collections import Counter
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from .. import audit, models
from ..database import get_db
from ..schemas import MatchRequest, ReviewIn
from ..services import core

router = APIRouter(prefix="/api", tags=["matching"])


def summary(db, r):
    patient = db.get(models.PatientProfile, r.patient_id)
    current = core.latest_criteria(db, r.trial_id)
    stale = (
        current is None
        or current.id != r.criteria_id
        or patient is None
        or patient.updated_at != r.patient_snapshot.get("_updated_at")
    )
    return {"id": r.id, "trial_id": r.trial_id, "patient_id": r.patient_id, "classification": r.classification,
            "reasons": r.reasons, "created_at": r.created_at, "criteria_version": r.criteria.version,
            "stale": stale,
            "review": review_dict(r.reviews[-1]) if r.reviews else None}


def review_dict(h):
    return {c.name: getattr(h, c.name) for c in h.__table__.columns}


@router.post("/match")
def match(body: MatchRequest, db: Session = Depends(get_db)):
    if not db.get(models.User, body.reviewer_id):
        raise HTTPException(422, "Unknown reviewer")
    return [summary(db, r) for r in core.run_matching(db, body.trial_id, body.patient_ids, body.reviewer_id)]


@router.get("/results")
def results(trial_id: str = "", db: Session = Depends(get_db)):
    return [summary(db, r) for r in core.latest_results(db) if not trial_id or r.trial_id == trial_id]


@router.get("/results/{result_id}")
def result_detail(result_id: int, db: Session = Depends(get_db)):
    r = db.get(models.MatchingResult, result_id)
    if not r:
        raise HTTPException(404, "Result not found")
    trial = db.get(models.ClinicalTrial, r.trial_id)
    return {**summary(db, r), "evaluations": [e.detail for e in r.evaluations], "patient": r.patient_snapshot,
            "trial_title": trial.title, "eligibility_text": trial.eligibility_text,
            "history": [review_dict(h) for h in r.reviews]}


@router.get("/reviews/queue")
def queue(db: Session = Depends(get_db)):
    # Every POTENTIAL MATCH and NEEDS REVIEW result requires qualified human review until resolved.
    return [summary(db, r) for r in core.latest_results(db)
            if r.classification in ("NEEDS REVIEW", "POTENTIAL MATCH")
            and (not r.reviews or r.reviews[-1].decision == "UNRESOLVED")]


@router.get("/reviews")
def history(db: Session = Depends(get_db)):
    out = []
    for h in db.query(models.HumanReview).order_by(models.HumanReview.id.desc()).limit(200):
        r = db.get(models.MatchingResult, h.result_id)
        if not r:
            continue
        out.append({**review_dict(h), "trial_id": r.trial_id, "patient_id": r.patient_id})
    return out


@router.post("/reviews", status_code=201)
def add_review(body: ReviewIn, db: Session = Depends(get_db)):
    r = db.get(models.MatchingResult, body.result_id)
    if not r:
        raise HTTPException(404, "Result not found")
    if not db.get(models.User, body.reviewer_id):
        raise HTTPException(422, "Unknown reviewer")
    # A review is recorded beside the engine result; it never edits patient, trial or classification.
    row = models.HumanReview(**body.model_dump())
    db.add(row)
    audit.log(db, f"Review decision: {body.decision}", "Human Review", r.trial_id, r.patient_id, body.reviewer_id,
              details=f"result={r.id}; marks={body.criterion_marks}; comment={body.comment}")
    return review_dict(row)


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db)):
    latest = core.latest_results(db)
    counts = Counter(r.classification for r in latest)
    review_queue = queue(db)
    q_counts = Counter(item["classification"] for item in review_queue)
    trials = db.query(models.ClinicalTrial).all()
    recent = sorted(trials, key=lambda t: t.discovered_at, reverse=True)[:5]
    activity = db.query(models.AuditLog).order_by(models.AuditLog.id.desc()).limit(8)
    return {"trials": len(trials), "live_trials": sum(not t.is_sample for t in trials),
            "profiles_screened": len({r.patient_id for r in latest}), "evaluations": len(latest),
            "matches": counts["POTENTIAL MATCH"], "mismatches": counts["POTENTIAL MISMATCH"],
            "needs_review": len(review_queue),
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
