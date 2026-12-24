import json
import re

from .http import ApiUnavailable, fetch

BASE = "https://clinicaltrials.gov/api/v2/studies"

_CONDITION_SYNONYMS: dict[str, tuple[str, ...]] = {
    "heart failure": ("hfref", "hfpef", "congestive heart failure", "cardiac failure", "chronic heart failure", "heart failure"),
    "hfref": ("heart failure with reduced ejection fraction", "heart failure", "hfref"),
    "hfpef": ("heart failure with preserved ejection fraction", "heart failure", "hfpef"),
    "type 2 diabetes": ("type 2 diabetes mellitus", "t2d", "t2dm", "diabetes mellitus type 2", "type ii diabetes"),
    "chronic kidney disease": ("ckd", "chronic renal disease", "chronic kidney disease"),
    "masld": ("nafld", "mash", "nash", "fatty liver", "steatotic liver disease", "metabolic dysfunction-associated steatotic liver disease"),
    "obesity": ("obesity", "overweight", "obese"),
    "asthma": ("asthma", "bronchial asthma", "eosinophilic asthma"),
    "copd": ("chronic obstructive pulmonary disease", "copd", "emphysema", "chronic bronchitis"),
    "atrial fibrillation": ("atrial fibrillation", "afib", "a-fib"),
    "dyslipidemia": ("dyslipidemia", "hyperlipidemia", "hypercholesterolemia", "high cholesterol"),
    "hypertension": ("hypertension", "high blood pressure", "essential hypertension"),
}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", str(text or "").lower())).strip()


def _format_condition_query(condition: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(condition or "").strip())
    if not cleaned:
        return ""
    if cleaned.startswith('"') and cleaned.endswith('"'):
        return cleaned
    if " " in cleaned and not any(ch in cleaned for ch in ('"', "(", ")")):
        return f'"{cleaned}"'
    return cleaned


def _condition_variants(condition: str) -> list[str]:
    norm_q = _norm(condition)
    if not norm_q:
        return []
    variants: list[str] = [norm_q]
    for canon, aliases in _CONDITION_SYNONYMS.items():
        if norm_q == canon or norm_q in aliases or (len(norm_q) >= 4 and canon in norm_q):
            for v in (canon, *aliases):
                if v not in variants:
                    variants.append(v)
    return variants


def parse_study(s: dict) -> dict:
    p = s.get("protocolSection") or {}
    ident, status = p.get("identificationModule") or {}, p.get("statusModule") or {}
    design, desc = p.get("designModule") or {}, p.get("descriptionModule") or {}
    elig = p.get("eligibilityModule") or {}
    sponsor = (p.get("sponsorCollaboratorsModule") or {}).get("leadSponsor") or {}
    locations = (p.get("contactsLocationsModule") or {}).get("locations") or []
    nct = ident.get("nctId") or ""
    phases = design.get("phases") or []
    conditions = (p.get("conditionsModule") or {}).get("conditions") or []
    eligibility_metadata = {
        "minimum_age": (elig.get("minimumAge") or "").strip() or None,
        "maximum_age": (elig.get("maximumAge") or "").strip() or None,
        "std_ages": [str(a).strip().upper() for a in (elig.get("stdAges") or []) if str(a).strip()],
        "sex": (elig.get("sex") or "").strip().upper() or None,
        "healthy_volunteers": elig.get("healthyVolunteers"),
        "study_type": (design.get("studyType") or "").strip().upper() or None,
    }
    return {
        "id": nct,
        "title": ident.get("briefTitle") or "",
        "description": desc.get("briefSummary") or "",
        "phase": ",".join(phases) or "NA",
        "status": status.get("overallStatus") or "UNKNOWN",
        "sponsor": sponsor.get("name") or "",
        "conditions": conditions,
        "locations": [
            ", ".join(x for x in (loc.get("facility"), loc.get("city"), loc.get("country")) if x)
            for loc in locations[:25]
        ],
        "eligibility_text": elig.get("eligibilityCriteria") or "",
        "eligibility_metadata": eligibility_metadata,
        "source_url": f"https://clinicaltrials.gov/study/{nct}" if nct else "",
        "is_sample": False,
    }


def score_study(study: dict, condition: str = "", keyword: str = "") -> tuple[int, bool]:
    """Return (relevance_and_quality_score, is_strong_condition_match)."""
    norm_q = _norm(condition)
    q_tokens = [t for t in norm_q.split() if len(t) >= 2]
    variants = _condition_variants(condition)
    conds_norm = [_norm(c) for c in (study.get("conditions") or []) if str(c).strip()]
    conds_joined = " | ".join(conds_norm)
    title_norm = _norm(study.get("title") or "")
    meta = study.get("eligibility_metadata") or {}

    score = 0
    strong_match = False

    if norm_q:
        if any(c == norm_q for c in conds_norm):
            score += 120
            if conds_norm[0] == norm_q:
                score += 10
            strong_match = True
        elif any(v in c for v in variants for c in conds_norm):
            score += 90
            strong_match = True
        elif any(re.search(rf"\b{re.escape(v)}\b", title_norm) for v in variants):
            score += 45
            strong_match = True
        elif q_tokens and all(t in conds_joined for t in q_tokens):
            score += 25
            strong_match = True
        elif conds_norm and len(q_tokens) >= 2:
            # Split words matched only outside the conditions list (e.g., "Heart Rate" + "Respiratory Failure").
            score -= 100
        elif not conds_norm:
            # Sparse records with no conditions field (e.g. legacy fixtures) remain neutral.
            score += 0

    kw_norm = _norm(keyword)
    if kw_norm:
        desc_norm = _norm(study.get("description") or "")
        if kw_norm in title_norm:
            score += 20
        elif kw_norm in conds_joined or kw_norm in desc_norm:
            score += 10

    status = (study.get("status") or "").upper()
    if status == "RECRUITING":
        score += 40
    elif status in ("NOT_YET_RECRUITING", "ENROLLING_BY_INVITATION"):
        score += 10

    study_type = (meta.get("study_type") or "").upper()
    if study_type == "INTERVENTIONAL":
        score += 25

    elig_text = (study.get("eligibility_text") or "").strip()
    non_empty_lines = [ln for ln in elig_text.splitlines() if ln.strip()]
    if len(elig_text) >= 600 and len(non_empty_lines) >= 6:
        score += 35
    elif len(elig_text) >= 250 and len(non_empty_lines) >= 4:
        score += 20
    elif len(elig_text) >= 120 and len(non_empty_lines) >= 2:
        score += 10
    elif elig_text and (len(elig_text) < 80 or len(non_empty_lines) < 2):
        score -= 15

    # Reward parseable structured clinical thresholds (age, labs, biomarkers, comparators).
    elig_lower = elig_text.lower()
    marker_hits = sum(
        1
        for pat in (
            r"\bage[sd]?\b",
            r"(?:>=|<=|≥|≤|>|<)\s*\d",
            r"\b(?:hba1c|a1c|bmi|egfr|lvef|ejection fraction|nt-?probnp|nyha|fev1|eosinophils?|ldl|alt|ast|blood pressure|systolic)\b",
            r"\b(?:diagnosis|diagnosed|medication|therapy|pregnancy|pregnant)\b",
        )
        if re.search(pat, elig_lower)
    )
    score += marker_hits * 5

    if meta.get("minimum_age") or meta.get("maximum_age") or meta.get("sex"):
        score += 5

    return score, strong_match


def filter_and_rank_studies(studies: list[dict], condition: str = "", keyword: str = "") -> list[dict]:
    """Deterministically demote/reject split-word mismatches and rank best recruiting trials first."""
    if not studies:
        return []
    scored = [(score_study(s, condition=condition, keyword=keyword), idx, s) for idx, s in enumerate(studies)]
    has_strong = any(strong for (_, strong), _, _ in scored)
    if _norm(condition) and has_strong:
        # Reject unrelated split-word matches whenever at least one real condition match exists.
        kept = [item for item in scored if item[0][1] or not (item[2].get("conditions"))]
        if kept:
            scored = kept
    scored.sort(key=lambda item: (-item[0][0], item[1]))
    return [item[2] for item in scored]


def _fetch_studies(params: dict) -> dict:
    try:
        data = json.loads(fetch(BASE, params))
    except json.JSONDecodeError as exc:
        raise ApiUnavailable(f"Unreadable ClinicalTrials.gov response: {exc}") from exc
    if not isinstance(data, dict):
        raise ApiUnavailable("Unexpected ClinicalTrials.gov response format.")
    return data


def search(condition: str, keyword: str, status: str, phase: str, page_size: int = 20) -> dict:
    params = {"format": "json", "pageSize": page_size}
    quoted_cond = _format_condition_query(condition)
    if quoted_cond:
        params["query.cond"] = quoted_cond
    if keyword:
        params["query.term"] = keyword
    if status:
        params["filter.overallStatus"] = status
    elif condition:
        # Prefer actively recruiting studies by default for condition searches; fall back if none found.
        params["filter.overallStatus"] = "RECRUITING"
    if phase:
        params["filter.advanced"] = f"AREA[Phase]{phase}"
    data = _fetch_studies(params)
    raw_studies = data.get("studies") or []
    # Fallback to unfiltered status if RECRUITING default returned zero studies.
    if not raw_studies and not status and params.get("filter.overallStatus") == "RECRUITING":
        any_status_params = {k: v for k, v in params.items() if k != "filter.overallStatus"}
        raw_studies = _fetch_studies(any_status_params).get("studies") or []
    # Fallback to unquoted condition search only if exact phrase quoting yielded zero results.
    if not raw_studies and quoted_cond and quoted_cond != condition.strip():
        fallback_params = {k: v for k, v in params.items() if k != "filter.overallStatus"}
        if status:
            fallback_params["filter.overallStatus"] = status
        fallback_params["query.cond"] = condition.strip()
        raw_studies = _fetch_studies(fallback_params).get("studies") or []
    parsed = [parse_study(s) for s in raw_studies]
    ranked = filter_and_rank_studies(parsed, condition=condition, keyword=keyword)
    return {"studies": ranked}
