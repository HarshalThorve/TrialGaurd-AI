from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from .. import audit, config, models
from ..database import get_db
from ..schemas import CriteriaSave
from ..services import core, ctgov, extraction, gemini
from ..services.http import ApiUnavailable, cached

router = APIRouter(prefix="/api/trials", tags=["trials"])

VALID_STATUSES = {
    "", "RECRUITING", "NOT_YET_RECRUITING", "ACTIVE_NOT_RECRUITING",
    "ENROLLING_BY_INVITATION", "COMPLETED", "SUSPENDED", "TERMINATED",
    "WITHDRAWN", "UNKNOWN", "AVAILABLE", "NO_LONGER_AVAILABLE",
    "TEMPORARILY_NOT_AVAILABLE", "APPROVED_FOR_MARKETING", "WITHHELD",
}


def as_dict(row):
    return {c.name: getattr(row, c.name) for c in row.__table__.columns}


def get_trial(db, trial_id):
    trial = db.get(models.ClinicalTrial, trial_id)
    if not trial:
        raise HTTPException(404, "Trial not found")
    return trial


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
    cond_clean, key_clean = condition.strip(), keyword.strip()
    if not (cond_clean or key_clean):
        raise HTTPException(422, "Enter a condition or a keyword.")
    if status not in VALID_STATUSES:
        raise HTTPException(422, f"Unsupported recruitment status '{status}'.")
    warning = None
    changed_eligibility: list[str] = []
    try:
        payload, source, fetched = cached(
            db, ["ctgov", cond_clean.lower(), key_clean.lower(), status, phase],
            lambda: ctgov.search(cond_clean, key_clean, status, phase),
        )
        seen_ids: set[str] = set()
        studies = []
        for s in payload["studies"]:
            sid = s.get("id")
            if not sid or sid in seen_ids:
                continue
            seen_ids.add(sid)
            studies.append(s)
        for s in studies:
            existing = db.get(models.ClinicalTrial, s["id"])
            if existing:
                if source == "live":
                    if existing.eligibility_text != s.get("eligibility_text", ""):
                        changed_eligibility.append(s["id"])
                    for k, v in s.items():
                        setattr(existing, k, v)
            else:
                db.add(models.ClinicalTrial(**s))
        if source == "cache":
            warning = f"ClinicalTrials.gov is unreachable. Showing results cached at {fetched}."
    except ApiUnavailable as exc:
        source = "sample"
        warning = f"ClinicalTrials.gov is unreachable ({exc}). Showing fictional SAMPLE trials, not live results."
        words = f"{cond_clean} {key_clean}".lower().split()
        studies = []
        for t in db.query(models.ClinicalTrial).filter_by(is_sample=True):
            hay = f"{t.title} {' '.join(t.conditions)} {t.description}".lower()
            if all(w in hay for w in words) and (not status or t.status == status) and (not phase or phase in t.phase):
                studies.append(as_dict(t))
    extra = f" (eligibility text updated: {', '.join(changed_eligibility)})" if changed_eligibility else ""
    audit.log(db, f"Trial search ({source}): {cond_clean} {key_clean}".strip() + extra, "Trial Scout")
    return {"source": source, "warning": warning, "studies": studies}


@router.get("/{trial_id}")
def detail(trial_id: str, db: Session = Depends(get_db)):
    t = get_trial(db, trial_id)
    sections = {"inclusion": [], "exclusion": []}
    for kind, line in extraction.split_sections(t.eligibility_text):
        sections[kind].append(line)
    return {**as_dict(t), **sections}


def criteria_payload(db, trial):
    c = core.latest_criteria(db, trial.id)
    if not c:
        return {"version": None, "criteria": [], "origin": None, "stale": False}
    return {"version": c.version, "origin": c.origin, "criteria": c.criteria, "created_at": c.created_at,
            "stale": c.text_hash != core.text_hash(trial.eligibility_text)}


@router.get("/{trial_id}/criteria")
def get_criteria(trial_id: str, db: Session = Depends(get_db)):
    return criteria_payload(db, get_trial(db, trial_id))


@router.post("/{trial_id}/extract")
def extract(trial_id: str, method: str = Query("auto", pattern="^(auto|gemini|rules)$"),
            db: Session = Depends(get_db)):
    trial = get_trial(db, trial_id)
    text = trial.eligibility_text.strip()
    if not text:
        raise HTTPException(422, "This trial has no eligibility text.")
    warning, items, origin = None, None, "rules"
    if method == "gemini" or (method == "auto" and config.gemini_key()):
        try:
            items, origin = extraction.parse_ai_json(gemini.extract_criteria(text), text), "gemini"
        except gemini.GeminiUnavailable as exc:
            warning = str(exc)
        except ValueError as exc:  # includes JSON and schema validation errors
            warning = f"Gemini output was rejected by validation: {str(exc)[:200]}"
            audit.log(db, "Rejected invalid AI output", "Criteria Translator", trial_id)
    if items is None:
        if method == "gemini":
            raise HTTPException(503, warning)
        items = extraction.rule_extract(text)
        warning = (warning or "No Gemini API key is configured.") + " Used the local rule-based extractor (not AI)."
    core.save_criteria(db, trial, items, origin)
    audit.log(db, f"Extracted {len(items)} draft criteria ({origin})", "Criteria Translator", trial_id)
    return {**criteria_payload(db, trial), "warning": warning}


@router.put("/{trial_id}/criteria")
def save_criteria(trial_id: str, body: CriteriaSave, db: Session = Depends(get_db)):
    trial = get_trial(db, trial_id)
    if not db.get(models.User, body.reviewer_id):
        raise HTTPException(422, "Unknown reviewer")
    source = extraction._clean(trial.eligibility_text)
    items = []
    for i, c in enumerate(body.criteria):
        if c.status == "VERIFIED" and extraction._clean(c.source_text) not in source:
            raise HTTPException(422, f"Criterion {i + 1}: source text must be quoted from the trial.")
        items.append({**c.model_dump(), "id": f"C{i + 1}"})
    prev = core.latest_criteria(db, trial_id)
    removed = max(0, len(prev.criteria) - len(items)) if prev else 0
    row = core.save_criteria(db, trial, items, "human")
    verified = sum(c["status"] == "VERIFIED" for c in items)
    audit.log(db, f"Saved criteria v{row.version}: {verified}/{len(items)} verified, {removed} removed",
              "Criteria Translator", trial_id, reviewer_id=body.reviewer_id)
    return criteria_payload(db, trial)
