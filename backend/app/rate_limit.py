"""Rate limiter instance — shared between backend.main (registration) and
backend.api.content_engine / backend.api.social (route decoration).

Why a module: slowapi.Limiter reads the key from the request via
``request.client.host`` by default. The limiter object must be the same
instance across the app — creating one per router means three independent
counters that an attacker can round-robin through.
"""
import logging
import os

from fastapi import APIRouter
from slowapi import Limiter
from slowapi.util import get_remote_address

logger = logging.getLogger(__name__)

# In-memory storage is the default and is per-process. For multi-worker
# production (gunicorn -w N) swap to ``storage_uri="redis://..."``.
# Celery broker URL is redis://localhost:6380/1, so we use /2 to avoid
# collision with the app's task queue.
#
# Resolution order:
#   1. RATE_LIMIT_STORAGE_URI (explicit, operator can force memory://)
#   2. REDIS_URL / CELERY_BROKER_URL (derived, uses DB 2)
#   3. settings.redis_url (fallback, respects Settings)
#   4. memory://
def _resolve_storage_uri() -> str:
    explicit = os.getenv("RATE_LIMIT_STORAGE_URI")
    if explicit:
        return explicit
    # Try REDIS_URL first, then CELERY_BROKER_URL
    for env_key in ("REDIS_URL", "CELERY_BROKER_URL"):
        url = os.getenv(env_key)
        if url and url.startswith("redis"):
            # Use DB 2 for the limiter to avoid colliding with broker DB 1
            from urllib.parse import urlparse, urlunparse

            try:
                p = urlparse(url)
                # Keep scheme+netloc, force path /2
                return urlunparse((p.scheme, p.netloc, "/2", "", "", ""))
            except Exception:
                return url
    # Fall back to Settings.redis_url (may be the default 6379/0)
    try:
        from backend.app.config import settings as _s

        if _s.redis_url and _s.redis_url.startswith("redis"):
            from urllib.parse import urlparse, urlunparse

            p = urlparse(_s.redis_url)
            return urlunparse((p.scheme, p.netloc, "/2", "", "", ""))
    except Exception:
        pass
    return "memory://"


_storage = _resolve_storage_uri()

# Loud warnings when the resolved storage is sub-optimal for
# production. The operator grep target is "rate_limit" so a
# kubectl logs ... | grep rate_limit surfaces these immediately.
if _storage == "memory://":
    logger.warning(
        "rate_limit: storage_uri=memory:// — counter is per-process. "
        "An attacker (or a misconfigured multi-worker deploy) can round-"
        "robin requests across workers to bypass the cap. Set "
        "RATE_LIMIT_STORAGE_URI=redis://... to enforce the cap cluster-wide."
    )
    # Multi-worker detector. UVICORN_WORKERS is the conventional env
    # var for `gunicorn -w N` / `uvicorn --workers N`. We also peek
    # at WEB_CONCURRENCY (Heroku) and the operator-known gunicorn
    # flag.
    try:
        n_workers = int(
            os.getenv("UVICORN_WORKERS")
            or os.getenv("WEB_CONCURRENCY")
            or os.getenv("GUNICORN_WORKERS")
            or "0"
        )
    except ValueError:
        n_workers = 0
    if n_workers > 1:
        logger.warning(
            "rate_limit: detected %d workers with memory:// storage — "
            "each worker has its own counter, so the effective cap is "
            "N × the per-worker cap. Switch to redis:// storage.",
            n_workers,
        )

limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["200/minute"],
    storage_uri=_storage,
    # headers_enabled requires every wrapped endpoint to take a
    # `response: Response` parameter (slowapi mutates it in-place to add
    # X-RateLimit-*). Our existing FastAPI endpoints return pydantic
    # models / dicts and FastAPI converts them to JSONResponse, so adding
    # the response parameter to 15 routes is intrusive. We skip the
    # response-header injection and rely on the 429 status code alone.
    headers_enabled=False,
)

# Per-route limit constants — referenced from routers so a future change
# updates the policy in one place.
LIMIT_AUTH_TOKEN = "5/minute"
LIMIT_WRITE_HEAVY = "30/minute"   # article/social/reel create
LIMIT_WRITE_LIGHT = "60/minute"   # patch/approve/publish/schedule


def apply_limits(router: APIRouter, path_to_limit: dict[str, str]) -> None:
    """Apply ``@limiter.limit(...)`` to existing routes by path+method.

    ``path_to_limit`` maps the route's ``.path`` (e.g. ``/articles``,
    ``/content/keywords`` if registered under another prefix) to the limit
    string (e.g. ``LIMIT_WRITE_HEAVY``). Iterates ``router.routes`` so we
    can decorate routes already declared with ``@router.post(...)`` without
    changing the call site.

    Only POST/PUT/PATCH/DELETE methods are decorated — GET routes stay
    unlimited.
    """
    # Normalise keys: accept both "/foo" and "/content/foo" — match by suffix.
    norm_targets: list[tuple[str, str, str]] = []  # (suffix, method, limit)
    for path, lim in path_to_limit.items():
        for method in ("POST", "PATCH", "PUT", "DELETE"):
            norm_targets.append((path, method, lim))

    for route in router.routes:
        if not route.methods:
            continue
        method = route.methods.copy().pop()
        for suffix, target_method, lim in norm_targets:
            if method != target_method:
                continue
            # Match if route.path equals suffix OR endswith(suffix)
            if route.path == suffix or route.path.endswith(suffix):
                wrapped = limiter.limit(lim)(route.endpoint)
                route.endpoint = wrapped
                break

