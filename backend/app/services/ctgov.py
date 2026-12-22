import json
from .http import fetch

BASE = "https://clinicaltrials.gov/api/v2/studies"


def parse_study(s: dict) -> dict:
    p = s.get("protocolSection", {})
    ident, status = p.get("identificationModule", {}), p.get("statusModule", {})
    design, desc = p.get("designModule", {}), p.get("descriptionModule", {})
    sponsor = p.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {})
    locations = p.get("contactsLocationsModule", {}).get("locations", [])
    nct = ident.get("nctId", "")
    return {"id": nct, "title": ident.get("briefTitle", ""), "description": desc.get("briefSummary", ""),
            "phase": ",".join(design.get("phases", [])) or "NA", "status": status.get("overallStatus", "UNKNOWN"),
            "sponsor": sponsor.get("name", ""), "conditions": p.get("conditionsModule", {}).get("conditions", []),
            "locations": [", ".join(x for x in (l.get("facility"), l.get("city"), l.get("country")) if x)
                          for l in locations[:25]],
            "eligibility_text": p.get("eligibilityModule", {}).get("eligibilityCriteria", ""),
            "source_url": f"https://clinicaltrials.gov/study/{nct}", "is_sample": False}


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
    data = json.loads(fetch(BASE, params))
    return {"studies": [parse_study(s) for s in data.get("studies", [])]}
