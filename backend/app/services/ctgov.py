import json

from .http import ApiUnavailable, fetch

BASE = "https://clinicaltrials.gov/api/v2/studies"


def parse_study(s: dict) -> dict:
    p = s.get("protocolSection") or {}
    ident, status = p.get("identificationModule") or {}, p.get("statusModule") or {}
    design, desc = p.get("designModule") or {}, p.get("descriptionModule") or {}
    sponsor = (p.get("sponsorCollaboratorsModule") or {}).get("leadSponsor") or {}
    locations = (p.get("contactsLocationsModule") or {}).get("locations") or []
    nct = ident.get("nctId") or ""
    phases = design.get("phases") or []
    conditions = (p.get("conditionsModule") or {}).get("conditions") or []
    return {"id": nct, "title": ident.get("briefTitle") or "", "description": desc.get("briefSummary") or "",
            "phase": ",".join(phases) or "NA", "status": status.get("overallStatus") or "UNKNOWN",
            "sponsor": sponsor.get("name") or "", "conditions": conditions,
            "locations": [", ".join(x for x in (loc.get("facility"), loc.get("city"), loc.get("country")) if x)
                          for loc in locations[:25]],
            "eligibility_text": (p.get("eligibilityModule") or {}).get("eligibilityCriteria") or "",
            "source_url": f"https://clinicaltrials.gov/study/{nct}" if nct else "", "is_sample": False}


def search(condition: str, keyword: str, status: str, phase: str, page_size: int = 15) -> dict:
    params = {"format": "json", "pageSize": page_size}
    if condition:
        params["query.cond"] = condition
    if keyword:
        params["query.term"] = keyword
    if status:
        params["filter.overallStatus"] = status
    if phase:
        params["filter.advanced"] = f"AREA[Phase]{phase}"
    try:
        data = json.loads(fetch(BASE, params))
    except json.JSONDecodeError as exc:
        raise ApiUnavailable(f"Unreadable ClinicalTrials.gov response: {exc}") from exc
    if not isinstance(data, dict):
        raise ApiUnavailable("Unexpected ClinicalTrials.gov response format.")
    return {"studies": [parse_study(s) for s in (data.get("studies") or [])]}
