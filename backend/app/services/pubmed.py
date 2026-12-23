import json
import re
import xml.etree.ElementTree as ET

from .. import config
from .http import ApiUnavailable, fetch

BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"


def _text(el) -> str:
    return "".join(el.itertext()).strip() if el is not None else ""


def parse_articles(xml: str) -> list[dict]:
    if re.search(r"<!ENTITY\b", xml, re.IGNORECASE):
        raise ApiUnavailable("Unreadable PubMed response: XML entity declarations are not permitted.")
    try:
        root = ET.fromstring(xml)  # noqa: S314 - custom <!ENTITY declarations rejected above
    except ET.ParseError as exc:
        raise ApiUnavailable(f"Unreadable PubMed response: {exc}") from exc
    out = []
    for art in root.findall(".//PubmedArticle"):
        pmid = _text(art.find(".//MedlineCitation/PMID"))
        if not pmid:
            continue
        abstract = "\n".join((f"{a.get('Label')}: " if a.get("Label") else "") + _text(a)
                             for a in art.findall(".//Abstract/AbstractText"))
        authors = [f"{_text(a.find('LastName'))} {_text(a.find('Initials'))}".strip()
                   for a in art.findall(".//AuthorList/Author")]
        date = art.find(".//JournalIssue/PubDate")
        out.append({"pmid": pmid, "title": _text(art.find(".//ArticleTitle")), "abstract": abstract,
                    "journal": _text(art.find(".//Journal/Title")),
                    "published": " ".join(_text(c) for c in date) if date is not None else "",
                    "authors": [a for a in authors if a][:8],
                    "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/", "is_sample": False})
    return out


def search(query: str, limit: int = 8) -> dict:
    common = {"tool": "trialguard-ai"}
    if config.ncbi_key():
        common["api_key"] = config.ncbi_key()
    raw = fetch(f"{BASE}/esearch.fcgi", {**common, "db": "pubmed", "term": query, "retmax": limit,
                                        "retmode": "json", "sort": "relevance"})
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ApiUnavailable(f"Unreadable PubMed search response: {exc}") from exc
    ids = parsed.get("esearchresult", {}).get("idlist", []) if isinstance(parsed, dict) else []
    if not ids:
        return {"articles": []}
    xml = fetch(f"{BASE}/efetch.fcgi", {**common, "db": "pubmed", "id": ",".join(ids), "retmode": "xml"})
    return {"articles": parse_articles(xml)}
