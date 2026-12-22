import re
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from .. import audit, models
from ..database import get_db
from ..schemas import ProtocolIn
from ..services import gemini, protocol, pubmed
from ..services.http import ApiUnavailable, cached

router = APIRouter(prefix="/api", tags=["research"])
_PMID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")

SAMPLE_ARTICLE = {
    "pmid": "SAMPLE-1", "title": "SAMPLE (not a real publication): placeholder article for offline demonstration",
    "abstract": "This fictional text shows the layout of an abstract. It reports no study and no findings.",
    "journal": "No journal", "published": "", "authors": [], "url": "", "is_sample": True}


@router.get("/research/search")
def search(q: str = Query(min_length=2, max_length=300), db: Session = Depends(get_db)):
    norm_q = q.strip()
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
    audit.log(db, f"Literature search ({source}): {norm_q}", "Research Assistant")
    return {"source": source, "warning": warning, "articles": out}


@router.post("/research/{pmid}/summarize")
def summarize(pmid: str, db: Session = Depends(get_db)):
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
        audit.log(db, f"Rejected invalid AI summary for PMID {pmid}", "Research Assistant")
        raise HTTPException(502, "Gemini returned an invalid summary, so it was rejected.") from exc
    audit.log(db, f"AI summary created for PMID {pmid}", "Research Assistant")
    return row.summary


def proto(p, full=False):
    base = {"id": p.id, "name": p.name, "created_at": p.created_at}
    return {**base, "text_a": p.text_a, "text_b": p.text_b, "comparison": p.comparison} if full else base


@router.post("/protocols/compare", status_code=201)
def compare(body: ProtocolIn, db: Session = Depends(get_db)):
    row = models.ProtocolVersion(**body.model_dump(), comparison=protocol.compare(body.text_a, body.text_b))
    db.add(row)
    audit.log(db, f"Compared protocol versions: {body.name}", "Protocol Comparison")
    return proto(row, True)


@router.get("/protocols")
def protocols(db: Session = Depends(get_db)):
    return [proto(p) for p in db.query(models.ProtocolVersion).order_by(models.ProtocolVersion.id.desc())]


@router.get("/protocols/{pid}")
def protocol_detail(pid: int, db: Session = Depends(get_db)):
    p = db.get(models.ProtocolVersion, pid)
    if not p:
        raise HTTPException(404, "Comparison not found")
    return proto(p, True)
