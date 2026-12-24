"""Shared domain workflow operations and server-side reviewer validation.

Extracted from route handlers so standalone endpoints and future coordination
layers share the exact same validation, persistence, fallback, and audit logic.
"""
import re

from fastapi import HTTPException
from sqlalchemy.orm import Session

from .. import audit, config, models
from ..schemas import Criterion, ReviewIn
from . import core, ctgov, extraction, gemini, pubmed
from .http import ApiUnavailable, cached

VALID_STATUSES = {
    "", "RECRUITING", "NOT_YET_RECRUITING", "ACTIVE_NOT_RECRUITING",
    "ENROLLING_BY_INVITATION", "COMPLETED", "SUSPENDED", "TERMINATED",
    "WITHDRAWN", "UNKNOWN", "AVAILABLE", "NO_LONGER_AVAILABLE",
    "TEMPORARILY_NOT_AVAILABLE", "APPROVED_FOR_MARKETING", "WITHHELD",
}

_PMID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")

SAMPLE_ARTICLE = {
    "pmid": "SAMPLE-1",
    "title": "SAMPLE (not a real publication): placeholder article for offline demonstration",
    "abstract": "This fictional text shows the layout of an abstract. It reports no study and no findings.",
    "journal": "No journal",
    "published": "",
    "authors": [],
    "url": "",
    "is_sample": True,
}

# Server-side capability allowlists evaluated against persisted User.role values.
# Note: Local demo reviewer selection is attribution metadata only and NOT authentication.
AUTHORIZED_REVIEWER_ROLES: dict[str, frozenset[str]] = {
    "discover": frozenset({"Clinical Research Coordinator", "Principal Investigator"}),
    "research": frozenset({"Clinical Research Coordinator", "Principal Investigator"}),
    "criteria": frozenset({"Clinical Research Coordinator", "Principal Investigator"}),
    "match": frozenset({"Clinical Research Coordinator", "Principal Investigator"}),
    "review": frozenset({"Clinical Research Coordinator", "Principal Investigator"}),
}


def validate_authorized_reviewer(db: Session, reviewer_id: str, capability: str = "review") -> models.User:
    """Validate reviewer existence and capability role against User records.

    This enforces role-based permissions over existing local User rows and must
    not be treated as proof of authentication (demo mode has no login/Auth).
    """
    clean_id = (reviewer_id or "").strip()
    user = db.get(models.User, clean_id) if clean_id else None
    if not user:
        raise HTTPException(422, "Unknown reviewer")
    allowed_roles = AUTHORIZED_REVIEWER_ROLES.get(capability, frozenset())
    if (user.role or "").strip() not in allowed_roles:
        raise HTTPException(403, f"Reviewer role '{user.role}' is not permitted for {capability}.")
    return user


def trial_as_dict(row: models.ClinicalTrial) -> dict:
    return {c.name: getattr(row, c.name) for c in row.__table__.columns}


def review_dict(h: models.HumanReview) -> dict:
    return {c.name: getattr(h, c.name) for c in h.__table__.columns}


def get_trial(db: Session, trial_id: str) -> models.ClinicalTrial:
    trial = db.get(models.ClinicalTrial, trial_id)
    if not trial:
        raise HTTPException(404, "Trial not found")
    return trial


def criteria_payload(db: Session, trial: models.ClinicalTrial) -> dict:
    c = core.latest_criteria(db, trial.id)
    if not c:
        return {"version": None, "criteria": [], "origin": None, "stale": False}
    return {
        "version": c.version,
        "origin": c.origin,
        "criteria": c.criteria,
        "created_at": c.created_at,
        "stale": c.text_hash != core.text_hash(trial.eligibility_text),
    }


def discover_trials(
    db: Session,
    condition: str = "",
    keyword: str = "",
    status: str = "",
    phase: str = "",
    audit_module: str = "Trial Scout",
) -> dict:
    """Search ClinicalTrials.gov with cache/sample fallback, upserting ClinicalTrial rows."""
    cond_clean, key_clean = condition.strip(), keyword.strip()
    if not (cond_clean or key_clean):
        raise HTTPException(422, "Enter a condition or a keyword.")
    if status not in VALID_STATUSES:
        raise HTTPException(422, f"Unsupported recruitment status '{status}'.")
    warning = None
    changed_eligibility: list[str] = []
    try:
        payload, source, fetched = cached(
            db,
            ["ctgov_v3", cond_clean.lower(), key_clean.lower(), status, phase],
            lambda: ctgov.search(cond_clean, key_clean, status, phase),
        )
        seen_ids: set[str] = set()
        raw_studies = []
        for s in payload["studies"]:
            sid = s.get("id")
            if not sid or sid in seen_ids:
                continue
            seen_ids.add(sid)
            raw_studies.append(s)
        studies = ctgov.filter_and_rank_studies(raw_studies, condition=cond_clean, keyword=key_clean)
        valid_cols = {c.name for c in models.ClinicalTrial.__table__.columns}
        for s in studies:
            row_data = {k: v for k, v in s.items() if k in valid_cols}
            existing = db.get(models.ClinicalTrial, s["id"])
            if existing:
                if source == "live":
                    if existing.eligibility_text != row_data.get("eligibility_text", ""):
                        changed_eligibility.append(s["id"])
                    for k, v in row_data.items():
                        setattr(existing, k, v)
            else:
                db.add(models.ClinicalTrial(**row_data))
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
                studies.append(trial_as_dict(t))
        studies = ctgov.filter_and_rank_studies(studies, condition=cond_clean, keyword=key_clean)
    extra = f" (eligibility text updated: {', '.join(changed_eligibility)})" if changed_eligibility else ""
    audit.log(db, f"Trial search ({source}): {cond_clean} {key_clean}".strip() + extra, audit_module)
    return {"source": source, "warning": warning, "studies": studies}


def extract_trial_criteria(
    db: Session,
    trial_id: str,
    method: str = "auto",
    audit_module: str = "Criteria Translator",
) -> dict:
    """Extract draft eligibility criteria using Gemini or local deterministic fallback."""
    trial = get_trial(db, trial_id)
    text = trial.eligibility_text.strip()
    if not text:
        raise HTTPException(422, "This trial has no eligibility text.")
    warning, items, origin = None, None, "rules"
    if method == "gemini" or (method == "auto" and config.gemini_key()):
        try:
            items, origin = extraction.parse_ai_json(
                gemini.extract_criteria(text),
                text,
                eligibility_metadata=getattr(trial, "eligibility_metadata", None),
            ), "gemini"
        except gemini.GeminiUnavailable as exc:
            warning = str(exc)
        except ValueError as exc:  # includes JSON and schema validation errors
            warning = f"Gemini output was rejected by validation: {str(exc)[:200]}"
            audit.log(db, "Rejected invalid AI output", audit_module, trial_id)
    if items is None:
        if method == "gemini":
            raise HTTPException(503, warning)
        items = extraction.rule_extract(text, eligibility_metadata=getattr(trial, "eligibility_metadata", None))
        warning = (warning or "No Gemini API key is configured.") + " Used the local rule-based extractor (not AI)."
    core.save_criteria(db, trial, items, origin)
    audit.log(db, f"Extracted {len(items)} draft criteria ({origin})", audit_module, trial_id)
    return {**criteria_payload(db, trial), "warning": warning}


def save_verified_criteria(
    db: Session,
    trial_id: str,
    criteria: list[Criterion],
    reviewer_id: str = "R001",
    audit_module: str = "Criteria Translator",
) -> dict:
    """Persist a human-saved TrialCriteria version after verifying source quotes and reviewer role."""
    trial = get_trial(db, trial_id)
    user = validate_authorized_reviewer(db, reviewer_id, "criteria")
    source = extraction._clean(trial.eligibility_text)
    items = []
    for i, c in enumerate(criteria):
        if c.status == "VERIFIED" and extraction._clean(c.source_text) not in source:
            raise HTTPException(422, f"Criterion {i + 1}: source text must be quoted from the trial.")
        items.append({**c.model_dump(), "id": f"C{i + 1}"})
    prev = core.latest_criteria(db, trial_id)
    removed = max(0, len(prev.criteria) - len(items)) if prev else 0
    row = core.save_criteria(db, trial, items, "human")
    verified = sum(c["status"] == "VERIFIED" for c in items)
    audit.log(
        db,
        f"Saved criteria v{row.version}: {verified}/{len(items)} verified, {removed} removed",
        audit_module,
        trial_id,
        reviewer_id=user.id,
    )
    return criteria_payload(db, trial)


def search_articles(db: Session, query: str, audit_module: str = "Research Assistant") -> dict:
    """Search PubMed via cache/fallback and persist retrieved ResearchArticle rows."""
    norm_q = query.strip()
    if len(norm_q) < 2:
        raise HTTPException(422, "Enter at least 2 characters to search.")
    warning = None
    try:
        payload, source, fetched = cached(db, ["pubmed", norm_q.lower()], lambda: pubmed.search(norm_q))
        articles = payload["articles"]
        if source == "cache":
            warning = f"PubMed is unreachable. Showing results cached at {fetched}."
    except ApiUnavailable as exc:
        source, articles = "sample", [SAMPLE_ARTICLE]
        warning = f"PubMed is unreachable ({exc}). The entry below is a placeholder, not a search result."
    out = []
    for a in articles:
        row = db.get(models.ResearchArticle, a["pmid"])
        if not row:
            row = models.ResearchArticle(pmid=a["pmid"], data=a)
            db.add(row)
        elif row.data.get("abstract") != a["abstract"]:
            row.data, row.summary = a, None
        out.append({**a, "summary": row.summary})
    audit.log(db, f"Literature search ({source}): {norm_q}", audit_module)
    return {"source": source, "warning": warning, "articles": out}


def summarize_article(db: Session, pmid: str, audit_module: str = "Research Assistant") -> dict:
    """Generate and persist a source-bound Gemini summary for a retrieved PubMed article."""
    if not _PMID_RE.match(pmid):
        raise HTTPException(422, "Invalid article identifier.")
    row = db.get(models.ResearchArticle, pmid)
    if not row:
        raise HTTPException(404, "Search for the article first.")
    if row.data.get("is_sample") or not row.data.get("abstract"):
        raise HTTPException(422, "There is no retrieved abstract to summarize.")
    try:
        row.summary = gemini.summarize(row.data["title"], row.data["abstract"])
    except gemini.GeminiUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except ValueError as exc:
        audit.log(db, f"Rejected invalid AI summary for PMID {pmid}", audit_module)
        raise HTTPException(502, "Gemini returned an invalid summary, so it was rejected.") from exc
    audit.log(db, f"AI summary created for PMID {pmid}", audit_module)
    return row.summary


def create_review(db: Session, body: ReviewIn, audit_module: str = "Human Review") -> dict:
    """Persist a HumanReview decision alongside an immutable MatchingResult."""
    r = db.get(models.MatchingResult, body.result_id)
    if not r:
        raise HTTPException(404, "Result not found")
    user = validate_authorized_reviewer(db, body.reviewer_id, "review")
    # A review is recorded beside the engine result; it never edits patient, trial or classification.
    payload = {**body.model_dump(), "reviewer_id": user.id}
    row = models.HumanReview(**payload)
    db.add(row)
    audit.log(
        db,
        f"Review decision: {body.decision}",
        audit_module,
        r.trial_id,
        r.patient_id,
        user.id,
        details=f"result={r.id}; marks={body.criterion_marks}; comment={body.comment}",
    )
    return review_dict(row)
