from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from .. import audit, models
from ..database import get_db
from ..schemas import ProtocolIn
from ..services import protocol, workflows

SAMPLE_ARTICLE = workflows.SAMPLE_ARTICLE

router = APIRouter(prefix="/api", tags=["research"])


@router.get("/research/search")
def search(q: str = Query(min_length=2, max_length=300), db: Session = Depends(get_db)):
    return workflows.search_articles(db, query=q)


@router.post("/research/{pmid}/summarize")
def summarize(pmid: str, db: Session = Depends(get_db)):
    return workflows.summarize_article(db, pmid=pmid)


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
