import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

_DEFAULT_SQLITE_URL = f"sqlite:///{(BASE_DIR / 'trialguard.db').as_posix()}"
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def normalize_database_url(url: str) -> str:
    """Normalize postgres:// or bare postgresql:// URLs to use psycopg v3."""
    raw = (url or "").strip()
    if not raw:
        return _DEFAULT_SQLITE_URL
    if raw.startswith("postgres://"):
        return "postgresql+psycopg://" + raw[len("postgres://"):]
    if raw.startswith("postgresql://"):
        return "postgresql+psycopg://" + raw[len("postgresql://"):]
    return raw


def database_url() -> str:
    return normalize_database_url(os.getenv("DATABASE_URL", ""))


def is_sqlite_url(url: str | None = None) -> bool:
    target = normalize_database_url(url) if url is not None else database_url()
    return target.startswith("sqlite")


def is_postgres_url(url: str | None = None) -> bool:
    target = normalize_database_url(url) if url is not None else database_url()
    return target.startswith("postgresql")


DATABASE_URL = database_url()
FRONTEND_DIST = BASE_DIR.parent / "frontend" / "dist"
DEFAULT_CORS_ORIGINS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://127.0.0.1:8000",
    "http://localhost:8000",
)
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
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


def _parse_int(name: str, default: int, low: int, high: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return max(low, min(high, int(raw)))
    except ValueError:
        return default


def _parse_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    return default


def db_pool_size() -> int:
    return _parse_int("DB_POOL_SIZE", 5, 1, 20)


def db_max_overflow() -> int:
    return _parse_int("DB_MAX_OVERFLOW", 5, 0, 20)


def db_pool_timeout() -> int:
    return _parse_int("DB_POOL_TIMEOUT", 30, 5, 120)


def db_pool_recycle() -> int:
    return _parse_int("DB_POOL_RECYCLE", 1800, 60, 7200)


def db_use_null_pool() -> bool:
    return _parse_bool("DB_NULL_POOL", False)


def db_disable_prepared_statements() -> bool:
    return _parse_bool("DB_DISABLE_PREPARED_STATEMENTS", False)


def db_sslmode() -> str:
    return os.getenv("DB_SSLMODE", "require").strip() or "require"


def is_local_db_host(url: str) -> bool:
    host = (urlsplit(normalize_database_url(url)).hostname or "").lower()
    return host in _LOCAL_HOSTS


def db_auto_create_tables(url: str | None = None) -> bool:
    return _parse_bool("DB_AUTO_CREATE_TABLES", is_sqlite_url(url))


def db_auto_seed(url: str | None = None) -> bool:
    return _parse_bool("DB_AUTO_SEED", is_sqlite_url(url))


def test_database_url() -> str:
    raw = os.getenv("TEST_DATABASE_URL", "").strip()
    return normalize_database_url(raw) if raw else ""


def is_safe_test_postgres_url(url: str) -> bool:
    """Reject production Supabase hosts so tests never target primary Supabase."""
    normalized = normalize_database_url(url)
    parsed = urlsplit(normalized)
    if not parsed.scheme.startswith("postgresql"):
        return False
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    if host in ("supabase.co", "supabase.com") or host.endswith((".supabase.co", ".supabase.com")):
        return False
    return True
