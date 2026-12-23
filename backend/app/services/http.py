"""GET with timeout, retry and a database-backed cache for fallback."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime

import httpx
from sqlalchemy.orm import Session

from .. import config
from ..models import ApiCache, now

AGENT = "TrialGuardAI/1.0 (research prototype)"


class ApiUnavailable(Exception):
    pass


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    if response.status_code == 429:
        raw = response.headers.get("Retry-After", "").strip()
        try:
            return min(3.0, max(0.5, float(raw)))
        except ValueError:
            pass
    return 0.5 * (attempt + 1)


def _is_fresh(fetched_at: str, ttl_seconds: int) -> bool:
    try:
        ts = datetime.fromisoformat(fetched_at)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)
        return (datetime.now(UTC) - ts).total_seconds() <= ttl_seconds
    except ValueError:
        return False


class _HttpsOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise urllib.error.URLError("Refused redirect to non-HTTPS URL")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_HTTPS_OPENER = urllib.request.build_opener(_HttpsOnlyRedirectHandler)


def fetch(url: str, params: dict) -> str:
    error = "unknown error"
    for attempt in range(2):
        delay = 0.5 * (attempt + 1)
        try:
            r = httpx.get(url, params=params, timeout=10, headers={"User-Agent": AGENT}, follow_redirects=True)
            if r.status_code == 200:
                return r.text
            error = f"HTTP {r.status_code}"
            delay = _retry_delay(r, attempt)
            if r.status_code == 403:  # some services reject particular HTTP client libraries
                if not url.startswith("https://"):
                    raise ApiUnavailable("Refused non-HTTPS fallback URL")
                req = urllib.request.Request(  # noqa: S310 - scheme validated above and on every redirect
                    f"{url}?{urllib.parse.urlencode(params)}",
                    headers={"User-Agent": AGENT},
                )
                with _HTTPS_OPENER.open(req, timeout=10) as resp:
                    return resp.read().decode("utf-8", errors="replace")
        except (httpx.HTTPError, urllib.error.URLError, TimeoutError, OSError) as exc:
            error = type(exc).__name__
        time.sleep(delay)
    raise ApiUnavailable(error)


def cached(db: Session, key_parts, loader):
    """Returns (payload, source, fetched_at). source is 'live' or 'cache'."""
    key = json.dumps(key_parts, sort_keys=True)
    ttl = config.cache_ttl_seconds()
    try:
        payload = loader()
    except (ApiUnavailable, ValueError) as exc:
        row = db.get(ApiCache, key)
        if row and _is_fresh(row.fetched_at, ttl):
            return row.payload, "cache", row.fetched_at
        raise ApiUnavailable(str(exc)) from exc
    fetched = now()
    db.merge(ApiCache(key=key, payload=payload, fetched_at=fetched))
    db.commit()
    return payload, "live", fetched
