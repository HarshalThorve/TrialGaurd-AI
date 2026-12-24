import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.orm import Session

from . import audit, config, models, seed
from .database import Base, SessionLocal, engine, get_db
from .routers import analytics, assistant, matching, orchestrator, patients, research, trials
from .services import gemini

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_):
    dialect_driver = engine.url.drivername
    if config.db_auto_create_tables(dialect_driver):
        Base.metadata.create_all(engine)
    if config.db_auto_seed(dialect_driver):
        with SessionLocal() as db:
            seed.seed(db)
    yield


app = FastAPI(title="TrialGuard AI", version="1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.cors_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response


@app.exception_handler(Exception)
async def unhandled_exception(_request: Request, exc: Exception):
    logger.exception("Unhandled server error: %s", type(exc).__name__)
    return JSONResponse(status_code=500, content={"detail": "Internal server error."})


for r in (trials, patients, matching, research, orchestrator, assistant, analytics):
    app.include_router(r.router)


@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    g = gemini.status()
    return {"status": "ok", "gemini_configured": g["configured"], "gemini_model": g["model"],
            "gemini_api_interface": g["api_interface"], "gemini_api_version": g["api_version"],
            "gemini_sdk": g["sdk"], "gemini_sdk_version": g["sdk_version"],
            "users": [{"id": u.id, "name": u.name, "role": u.role} for u in db.query(models.User)]}


@app.get("/api/gemini/status")
def gemini_status(verify: bool = False):
    return gemini.verify_configuration() if verify else gemini.status()


@app.get("/api/audit")
def audit_events(db: Session = Depends(get_db)):
    rows = db.query(models.AuditLog).order_by(models.AuditLog.id.desc()).limit(500)
    return [{c.name: getattr(a, c.name) for c in a.__table__.columns} for a in rows]


@app.get("/api/audit/verify")
def audit_verify(db: Session = Depends(get_db)):
    return audit.verify_chain(db)


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    """Serve the built React app from the same port."""
    if path.startswith("api/"):
        raise HTTPException(404, "Not found")
    root = config.FRONTEND_DIST.resolve()
    target = (root / path).resolve()
    if path and target.is_file() and target.is_relative_to(root):
        return FileResponse(target)
    if (root / "index.html").is_file():
        return FileResponse(root / "index.html")
    raise HTTPException(404, "Frontend not built. See README.")
