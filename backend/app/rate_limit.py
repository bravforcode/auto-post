"""Rate limiter instance — shared between backend.main (registration) and
backend.api.content_engine / backend.api.social (route decoration).

Why a module: slowapi.Limiter reads the key from the request via
``request.client.host`` by default. The limiter object must be the same
instance across the app — creating one per router means three independent
counters that an attacker can round-robin through.
"""
import ipaddress
import logging
import os
from collections.abc import Callable, Iterable
from typing import Any

from fastapi import APIRouter, Request
from slowapi import Limiter
from slowapi.middleware import SlowAPIMiddleware, _should_exempt, sync_check_limits
from starlette.routing import Match

logger = logging.getLogger(__name__)


def _trusted_proxy_networks() -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    values = [item.strip() for item in os.getenv("TRUSTED_PROXY_NETWORKS", "").split(",") if item.strip()]
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for value in values:
        try:
            networks.append(ipaddress.ip_network(value, strict=False))
        except ValueError:
            logger.error("rate_limit: ignoring invalid TRUSTED_PROXY_NETWORKS entry")
    return tuple(networks)


def _client_address(request: Request) -> str:
    """Use Caddy's overwritten client header only across a trusted subnet."""
    peer = getattr(getattr(request, "client", None), "host", None) or "unknown"
    try:
        peer_ip = ipaddress.ip_address(peer)
    except ValueError:
        return str(peer)
    if any(peer_ip in network for network in _trusted_proxy_networks()):
        forwarded = request.headers.get("x-auto-post-client-ip", "").strip()
        try:
            return str(ipaddress.ip_address(forwarded))
        except ValueError:
            pass
    return str(peer_ip)

# In-memory storage is the default and is per-process. For multi-worker
# production (gunicorn -w N) swap to ``storage_uri="redis://..."``.
# Celery broker URL is redis://localhost:6380/1, so we use /2 to avoid
# collision with the app's task queue.
#
# Resolution order:
#   1. RATE_LIMIT_STORAGE_URI (explicit, operator can force memory://)
#   2. REDIS_URL / CELERY_BROKER_URL (derived, uses DB 2)
#   3. memory:// in development/test
#
# A Settings default of redis://localhost is deliberately not treated as an
# opt-in outside production. Otherwise a clean test/dev checkout spends every
# write request trying a Redis daemon that may not exist. Production Compose
# passes REDIS_URL explicitly and therefore never takes the memory path.
def _warn_memory_storage() -> None:
    """Emit the degraded-storage warning whenever memory:// is selected."""
    logger.warning(
        "rate_limit: storage_uri=memory:// — counter is per-process. "
        "An attacker (or a misconfigured multi-worker deploy) can round-"
        "robin requests across workers to bypass the cap. Set "
        "RATE_LIMIT_STORAGE_URI=redis://... to enforce the cap cluster-wide."
    )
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


def _resolve_storage_uri() -> str:
    from backend.app.config import get_settings, normalize_environment

    environment = normalize_environment(get_settings().env)
    explicit = os.getenv("RATE_LIMIT_STORAGE_URI")
    if explicit:
        if explicit == "memory://":
            if environment in {"staging", "production"}:
                raise RuntimeError(
                    f"ENV={environment} requires an explicit Redis-backed rate limiter"
                )
            _warn_memory_storage()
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
    if environment in {"staging", "production"}:
        raise RuntimeError(
            f"ENV={environment} requires an explicit Redis-backed rate limiter; "
            "set REDIS_URL, CELERY_BROKER_URL, or RATE_LIMIT_STORAGE_URI"
        )
    _warn_memory_storage()
    return "memory://"


_storage = _resolve_storage_uri()

limiter = Limiter(
    key_func=_client_address,
    # Application limits use the "global" scope in SlowAPI, so callers cannot
    # bypass the API-wide burst ceiling by alternating endpoint paths.
    application_limits=["200/minute"],
    storage_uri=_storage,
    # headers_enabled requires every wrapped endpoint to take a
    # `response: Response` parameter (slowapi mutates it in-place to add
    # X-RateLimit-*). Our existing FastAPI endpoints return pydantic
    # models / dicts and FastAPI converts them to JSONResponse, so adding
    # the response parameter to 15 routes is intrusive. We skip the
    # response-header injection and rely on the 429 status code alone.
    headers_enabled=False,
)

def _find_fastapi_route_handler(
    routes: Iterable[Any], scope: dict[str, Any]
) -> Callable[..., Any] | None:
    """Find a handler through FastAPI's included-router route contexts.

    FastAPI's newer included-router implementation keeps mounted routes behind
    effective_route_contexts. SlowAPI's stock resolver only checks the
    top-level route list, so it treats every included API route as exempt.
    Duck typing keeps this compatible with older FastAPI route objects too.
    """
    handler: Callable[..., Any] | None = None
    for route in routes:
        contexts = getattr(route, "effective_route_contexts", None)
        if callable(contexts):
            for context in contexts():
                match, _ = context.matches(scope)
                if match == Match.FULL:
                    endpoint = getattr(
                        getattr(context, "original_route", None), "endpoint", None
                    )
                    if callable(endpoint):
                        handler = endpoint
        match, _ = route.matches(scope)
        if match == Match.FULL:
            endpoint = getattr(route, "endpoint", None)
            if callable(endpoint):
                handler = endpoint
    return handler


class FastAPICompatibleSlowAPIMiddleware(SlowAPIMiddleware):
    """SlowAPI middleware with included-router support for current FastAPI."""

    async def dispatch(self, request: Request, call_next):  # type: ignore[no-untyped-def]
        app = request.app
        active_limiter = app.state.limiter
        if not active_limiter.enabled:
            return await call_next(request)

        handler = _find_fastapi_route_handler(app.routes, request.scope)
        if _should_exempt(active_limiter, handler):
            return await call_next(request)

        error_response, should_inject_headers = sync_check_limits(
            active_limiter, request, handler, app
        )
        if error_response is not None:
            return error_response

        response = await call_next(request)
        if should_inject_headers:
            response = active_limiter._inject_headers(
                response, request.state.view_rate_limit
            )
        return response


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

    Only POST/PUT/PATCH/DELETE methods receive the stricter per-route
    decorator. GET routes remain under the shared application limiter bucket.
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
