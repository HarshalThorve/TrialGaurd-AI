import os
import re
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{(BASE_DIR / 'trialguard.db').as_posix()}")
FRONTEND_DIST = BASE_DIR.parent / "frontend" / "dist"
DEFAULT_CORS_ORIGINS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://127.0.0.1:8000",
    "http://localhost:8000",
)
DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"
DEFAULT_GEMINI_API_VERSION = "v1beta"
DEFAULT_GEMINI_API_BASE = "https://generativelanguage.googleapis.com"
_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_API_VERSION_RE = re.compile(r"^[A-Za-z0-9._-]{1,16}$")


def gemini_key() -> str:
    return os.getenv("GEMINI_API_KEY", "").strip()


def gemini_model() -> str:
    model = os.getenv("GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL
    if not _MODEL_NAME_RE.match(model):
        return DEFAULT_GEMINI_MODEL
    return model


def gemini_api_version() -> str:
    version = os.getenv("GEMINI_API_VERSION", "").strip() or DEFAULT_GEMINI_API_VERSION
    if not _API_VERSION_RE.match(version):
        return DEFAULT_GEMINI_API_VERSION
    return version


def gemini_api_base() -> str:
    base = os.getenv("GEMINI_API_BASE", "").strip().rstrip("/")
    if base.startswith("https://"):
        return base
    return DEFAULT_GEMINI_API_BASE


def gemini_interactions_endpoint() -> str:
    return f"{gemini_api_base()}/{gemini_api_version()}/interactions"


def gemini_timeout_ms() -> int:
    raw = os.getenv("GEMINI_TIMEOUT_SECONDS", "60").strip()
    try:
        secs = int(raw)
    except ValueError:
        secs = 60
    return max(5, min(180, secs)) * 1000


def ncbi_key() -> str:
    return os.getenv("NCBI_API_KEY", "").strip()


def cors_origins() -> list[str]:
    raw = os.getenv("CORS_ORIGINS", "")
    if not raw.strip():
        return list(DEFAULT_CORS_ORIGINS)
    origins = [o.strip().rstrip("/") for o in raw.split(",") if o.strip() and o.strip() != "*"]
    return origins or list(DEFAULT_CORS_ORIGINS)


def cache_ttl_seconds() -> int:
    raw = os.getenv("API_CACHE_TTL_SECONDS", "3600").strip()
    try:
        return max(60, int(raw))
    except ValueError:
        return 3600
