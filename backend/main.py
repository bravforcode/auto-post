r"""
Auto-Post standalone API entrypoint (spec §1 Goal: "รันเองได้ โดยไม่ต้อง clone graxia os").

Run (from repo root):
    .\venv\Scripts\python.exe -m uvicorn backend.main:app --reload --port 8000

Tables created at startup: the 6 content-engine tables + users + opportunities.
`content_drafts` is EXCLUDED — it has FKs to contacts/submissions whose models
were not extracted from graxia os (create_all would fail on unresolved FKs).
"""
import logging
import os
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from backend.app.auth import (
    ALL_ROLES,
    ROLE_APPROVER,
    Principal,
    create_access_token,
    require_role,
    validate_security_startup,
    validate_jwt_secret,
)
from backend.app.config import get_settings, normalize_environment
from backend.app.csrf import CSRF_TTL_SECONDS, mint_csrf_token
from backend.app.database import Base, engine
from backend.app.metrics import install_middleware, metrics
from backend.app.rate_limit import FastAPICompatibleSlowAPIMiddleware, LIMIT_AUTH_TOKEN, limiter
from backend.app.structlog_setup import configure_logging

# Configure structured JSON logging before anything else writes logs.
configure_logging(get_settings().env)
from backend.api.content_engine import funnel_router, go_router, router as content_router
from backend.api.social import reels_router, social_router
from backend.api.video_analysis import video_analysis_router
from backend.models.content_engine import (
    AffiliateClick,
    AffiliateProgram,
    ContentArticle,
    ContentKeyword,
    FunnelEvent,
    ProcessedStripeEvent,
    RevenueSnapshot,
)
from backend.models.ml import EmbeddingCache, PromptVersion
from backend.models.opportunity import Opportunity
from backend.models.social import ApprovalAuditLog, PilotUpload, ReelQueueItem, SocialPost
from backend.models.video_analysis import VideoAnalysisJob
from backend.models.video_analysis_run import VideoAnalysisRun
from backend.models.publish_attempt import PublishAttempt
from backend.models.user import User

logger = logging.getLogger(__name__)

# Explicit table list — deterministic, skips content_drafts (dangling FKs).
_STARTUP_TABLES = [
    User.__table__,
    Opportunity.__table__,
    ContentArticle.__table__,
    ContentKeyword.__table__,
    AffiliateProgram.__table__,
    AffiliateClick.__table__,
    RevenueSnapshot.__table__,
    FunnelEvent.__table__,
    ProcessedStripeEvent.__table__,
    SocialPost.__table__,
    ReelQueueItem.__table__,
    ApprovalAuditLog.__table__,
    PilotUpload.__table__,
    EmbeddingCache.__table__,
    PromptVersion.__table__,
    VideoAnalysisJob.__table__,
    VideoAnalysisRun.__table__,
    PublishAttempt.__table__,
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Bootstrap convenience schema only outside production.

    Production service containers are deliberately migration consumers, never
    schema authors.  The one-shot ``migrate`` Compose service must reach
    Alembic head before API/worker/scheduler startup.
    """
    from sqlalchemy import inspect, text

    active = get_settings()
    environment = normalize_environment(active.env)
    validate_security_startup(active)
    if environment in {"production", "staging"}:
        redis_url = os.environ.get("REDIS_URL", "")
        if not redis_url.startswith(("redis://", "rediss://")):
            raise RuntimeError(
                f"Refusing to start: ENV={environment} requires an explicit REDIS_URL "
                "for shared rate-limit and JWT-revocation storage."
            )
        _validate_strict_cors_origins(active.cors_origins, environment)
        logger.info("startup: %s mode; schema ownership is Alembic", environment)
        yield
        return

    if not active.jwt_secret:
        logger.warning(
            "JWT_SECRET empty + ENV=%s -> auth DISABLED (all requests act as "
            "approver). NEVER expose this API or set ENV=production without JWT_SECRET.",
            active.env,
        )
    # Development/test convenience only. Existing SQLite fixtures predate the
    # later additive migrations, so retain the narrow compatibility ALTERs.
    missing_columns = [
        ("content_articles", "scheduled_at", "DATETIME"),
        ("reels_queue", "tiktok_publish_id", "VARCHAR(100)"),
        ("reels_queue", "youtube_video_id", "VARCHAR(100)"),
        ("content_keywords", "tenant_id", "VARCHAR(64)"),
        ("content_articles", "tenant_id", "VARCHAR(64)"),
        ("affiliate_programs", "tenant_id", "VARCHAR(64)"),
        ("affiliate_clicks", "tenant_id", "VARCHAR(64)"),
        ("revenue_snapshots", "tenant_id", "VARCHAR(64)"),
        ("social_posts", "tenant_id", "VARCHAR(64)"),
        ("reels_queue", "tenant_id", "VARCHAR(64)"),
        ("approval_audit_log", "tenant_id", "VARCHAR(64)"),
        ("embedding_cache", "tenant_id", "VARCHAR(64)"),
        ("opportunities", "tenant_id", "VARCHAR(64)"),
        ("users", "tenant_id", "VARCHAR(64)"),
        ("users", "role", "VARCHAR(20)"),
        ("social_posts", "analysis_job_id", "VARCHAR(36)"),
        ("reels_queue", "analysis_job_id", "VARCHAR(36)"),
        ("video_analysis_jobs", "active_run_id", "VARCHAR(36)"),
        ("video_analysis_jobs", "lease_token", "VARCHAR(96)"),
        ("video_analysis_jobs", "lease_expires_at", "DATETIME"),
        ("video_analysis_jobs", "input_sha256", "VARCHAR(64)"),
        ("video_analysis_jobs", "analysis_result_hash", "VARCHAR(64)"),
        ("video_analysis_jobs", "analysis_review_status", "VARCHAR(16)"),
        ("video_analysis_jobs", "analysis_reviewed_by", "VARCHAR(255)"),
        ("video_analysis_jobs", "analysis_reviewed_at", "DATETIME"),
        ("social_posts", "analysis_result_hash", "VARCHAR(64)"),
    ]
    async with engine.begin() as conn:
        for table in _STARTUP_TABLES:
            await conn.run_sync(Base.metadata.create_all, tables=[table])

        def add_missing(sync_conn):
            inspector = inspect(sync_conn)
            for table, column, ddl in missing_columns:
                existing = {item["name"] for item in inspector.get_columns(table)}
                if column not in existing:
                    try:
                        sync_conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
                        logger.info("startup: added %s.%s", table, column)
                    except Exception as exc:
                        logger.warning("startup: could not add %s.%s (%s): %s", table, column, ddl, exc)
            # Existing development databases may receive the additive column
            # as nullable. Backfill the safe default so response models and
            # publish gates never interpret NULL as an approved review.
            if "video_analysis_jobs" in inspector.get_table_names():
                columns = {item["name"] for item in inspector.get_columns("video_analysis_jobs")}
                if "analysis_review_status" in columns:
                    try:
                        sync_conn.execute(text(
                            "UPDATE video_analysis_jobs SET analysis_review_status='not_required' "
                            "WHERE analysis_review_status IS NULL"
                        ))
                    except Exception as exc:
                        logger.warning("startup: could not backfill video analysis review status: %s", exc)
        await conn.run_sync(add_missing)
    logger.info("startup: ensured %d development/test tables", len(_STARTUP_TABLES))
    yield


app = FastAPI(
    title="Auto-Post API",
    version="1.0.0-standalone",
    lifespan=lifespan,
)

# OpenTelemetry: opt-in. When OTEL_ENABLED=true the SDK wires up the
# OTLP exporter + auto-instruments FastAPI, SQLAlchemy, httpx. When
# disabled (default) this is a no-op. The init is idempotent — safe
# to call from Celery worker boot too. We only call init_tracing()
# here; the test suite re-imports this module and the call would
# otherwise flip `_initialized=True` for the rest of the session.
from backend.app import tracing as _tracing
if not _tracing._initialized:
    _tracing.init_tracing()

from fastapi.responses import JSONResponse, PlainTextResponse

# Rate limiter wiring (slowapi). Must be on app.state so the @limiter.limit
# decorator in api routers can read it. Exception handler converts the
# RateLimitExceeded into a 429 with a JSON body.
app.state.limiter = limiter
app.add_middleware(FastAPICompatibleSlowAPIMiddleware)


@app.exception_handler(RateLimitExceeded)
async def _rate_limit_handler(request, exc):
    """Bump the rate_limited_total metric before delegating to slowapi."""
    try:
        route = request.scope.get("route")
        path = getattr(route, "path", request.url.path)
        metrics.rate_limited_total.inc(method=request.method, path=path)
    except Exception:
        pass
    return _rate_limit_exceeded_handler(request, exc)

# CORS: explicit origin list in staging/prod (no wildcard). Empty env var must
# not nuke CORS silently — falls back to ["*"] only when JWT_SECRET is
# also empty (i.e. dev open-mode). When JWT_SECRET is set we REQUIRE
# at least one origin, otherwise a misconfigured prod deployment could
# accidentally serve CORS=* to the world.
def _validate_strict_cors_origins(raw_value: str, environment: str) -> list[str]:
    origins = [origin.strip() for origin in raw_value.split(",") if origin.strip()]
    if not origins:
        raise RuntimeError(
            f"ENV={environment} requires exact HTTPS CORS_ORIGINS; empty origins are refused"
        )
    for origin in origins:
        parsed = urlsplit(origin)
        if (
            origin == "*"
            or parsed.scheme.lower() != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path
            or parsed.query
            or parsed.fragment
        ):
            raise RuntimeError(
                f"ENV={environment} requires exact HTTPS CORS_ORIGINS; "
                "wildcard, credentials, paths, and non-HTTPS origins are refused"
            )
    return origins


def _resolve_cors_origins() -> list[str]:
    # Read settings lazily (via cfg.settings) so tests that swap the
    # cached instance (e.g. test_csrf_and_cors) actually see their
    # monkeypatched values. The module-level `settings` import is a
    # one-shot name binding — tests that replace cfg.settings would
    # otherwise be silently ignored here.
    from backend.app.config import settings as _s
    raw = [o.strip() for o in _s.cors_origins.split(",") if o.strip()]
    if raw and raw != ["*"]:
        return raw
    if not _s.jwt_secret and normalize_environment(_s.env) == "development":
        return ["*"]  # dev convenience
    # strict mode without explicit origins = empty allow-list = browser
    # will block all cross-origin requests. Surface as a startup warning
    # so the operator notices.
    if raw == ["*"]:
        logger.warning(
            "CORS_ORIGINS is '*' but ENV=%s with JWT_SECRET set — "
            "this is a CSRF risk. Set CORS_ORIGINS to your front-end origin(s).",
            _s.env,
        )
    return raw


_raw_origins = _resolve_cors_origins()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_raw_origins,
    allow_credentials=False,  # Bearer-token auth — cookies not used, credentials+wildcard is a footgun
    allow_methods=["*"],
    allow_headers=["*"],
)
# Auto-record every request: count + duration histograms. Skip /metrics itself
# (the middleware short-circuits) to avoid recursive self-scrape loops.
install_middleware(app)

app.include_router(content_router, prefix="/api/v1")
app.include_router(funnel_router, prefix="/api/v1")
app.include_router(social_router, prefix="/api/v1")
app.include_router(reels_router, prefix="/api/v1")
app.include_router(video_analysis_router, prefix="/api/v1")
app.include_router(go_router)  # no prefix — exact path /go/<slug>


@app.get("/healthz")
async def healthz() -> dict:
    """Liveness probe — process is up and the event loop is responsive.

    Returns 200 unconditionally (no I/O). Use this for Kubernetes
    liveness; use /readyz for readiness (which checks DB + broker).
    """
    active = get_settings()
    return {
        "ok": True,
        "env": active.env,
        "auth": "open-dev" if not active.jwt_secret else "jwt",
        "database": str(engine.url).split("@")[-1],  # never leak credentials
    }


@app.get("/readyz")
async def readyz() -> Response:
    """Readiness probe — DB and (when configured) Celery broker reachable.

    Returns 200 with `{"ok": true, "checks": {"db": "ok", "broker": "ok"}}`
    on full health, 503 with one or more checks failed otherwise. Wire
    this to Kubernetes readinessProbe so a half-broken pod is removed
    from the service endpoints (and the load balancer stops sending
    traffic) until it recovers. /healthz covers the liveness side.
    """
    checks: dict[str, str] = {}

    # 1. Database: cheap SELECT 1.
    try:
        from sqlalchemy import text
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["db"] = "ok"
    except Exception:
        # Do not return DSNs, hostnames, driver diagnostics, or SQL text from
        # a public readiness endpoint. Operators can correlate the generic
        # code with structured server logs.
        checks["db"] = "fail: database_unavailable"

    # 2. Redis (Celery broker). Skipped if the env var isn't set.
    redis_url = os.getenv("CELERY_BROKER_URL", "").strip()
    if redis_url.startswith("redis://") or redis_url.startswith("rediss://"):
        try:
            import redis.asyncio as redis_aio
            r = redis_aio.from_url(redis_url, socket_timeout=2)
            pong = await r.ping()
            await r.aclose()
            checks["broker"] = "ok" if pong else "fail: broker_no_pong"
        except Exception:
            checks["broker"] = "fail: broker_unavailable"
    else:
        # No broker configured; treat as informational skip.
        checks["broker"] = "skipped"

    # 3. The heavy public-only worker is a separate dependency. In local dev
    # it is informational when not configured; production must have a valid,
    # authenticated transport and a responsive /healthz endpoint.
    try:
        from backend.video_analysis.runtime_probe import check_worker_readiness

        worker_check = await check_worker_readiness()
        if worker_check["status"] == "ok":
            checks["analysis_worker"] = "ok"
        elif worker_check["status"] == "skipped":
            checks["analysis_worker"] = "skipped"
        else:
            checks["analysis_worker"] = f"fail: {worker_check['code']}"
    except Exception:
        checks["analysis_worker"] = "fail: worker_probe_failed"

    all_ok = all(v == "ok" or v == "skipped" for v in checks.values())
    payload = {"ok": all_ok, "checks": checks}
    return JSONResponse(
        content=payload,
        status_code=200 if all_ok else 503,
    )


@app.get("/metrics")
async def metrics_endpoint() -> Response:
    """Prometheus-compatible metrics exposition.

    Auto-scraped by Prometheus / VictoriaMetrics / Datadog Agent. Output
    is OpenMetrics text format (compatible with all scrapers). Endpoint
    is intentionally unauthenticated — metrics are non-sensitive and
    Prometheus doesn't carry Bearer tokens. Restrict via network policy
    or add a CORS allow-list if exposed to the public internet.
    """
    from fastapi.responses import PlainTextResponse  # noqa: F811  (re-imported for clarity)

    # Cheap one-shot row count scrape so the dashboard reflects a real
    # table size, not a stale cache. Wrapped in try/except so a transient
    # DB hiccup doesn't take the whole endpoint down.
    try:
        from sqlalchemy import text

        from backend.models.content_engine import ContentArticle
        from backend.models.social import ReelQueueItem, SocialPost

        async with engine.begin() as conn:
            for model, name in (
                (ContentArticle, "content_articles"),
                (SocialPost, "social_posts"),
                (ReelQueueItem, "reels_queue"),
            ):
                row = await conn.execute(
                    text(f"SELECT count(*) FROM {model.__tablename__}")
                )
                metrics.db_rows.set(float(row.scalar() or 0), table=name)
    except Exception:
        # Don't fail the whole endpoint on a DB blip.
        pass

    return PlainTextResponse(
        content=metrics.render(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


# --- token issuance (spec §2.1) --------------------------------------------
from pydantic import BaseModel, EmailStr, field_validator  # noqa: E402


class TokenRequest(BaseModel):
    email: str
    role: str = "viewer"


@app.post("/api/v1/auth/token")
@limiter.limit(LIMIT_AUTH_TOKEN)
async def issue_token(request: Request, payload: TokenRequest) -> dict:
    """Issue a JWT with a role claim.

    Open mode (no JWT_SECRET + development): allowed — local dev convenience.
    Strict mode: requires the request itself to carry a valid approver token
    (only an existing approver can mint new identities).
    """
    if payload.role not in ALL_ROLES:
        raise HTTPException(status_code=422, detail=f"role must be one of {ALL_ROLES}")
    active = get_settings()
    if active.jwt_secret:
        # strict mode — self-service minting forbidden; identity lives upstream
        raise HTTPException(
            status_code=403,
            detail="strict mode: tokens are issued by your identity provider "
            "(share JWT_SECRET with graxia os); this endpoint only works in open mode",
        )
    if normalize_environment(active.env) != "development":
        raise HTTPException(status_code=403, detail="token issuance disabled outside development")
    return {"access_token": create_access_token(payload.email, payload.role), "role": payload.role}


@app.post("/api/v1/auth/revoke")
@app.post("/api/v1/auth/logout")
async def revoke_token(request: Request) -> dict:
    """Revoke the Bearer token that the caller is currently using.

    The revoked jti is stored in Redis with a TTL equal to the token's
    remaining lifetime, so a leaked token cannot be reused until it
    naturally expires. Falls back to an in-memory set when Redis is
    unavailable (single-process dev / test). The endpoint itself
    requires a valid (not yet revoked) Bearer token — anonymous
    callers cannot revoke arbitrary JTIs.

    Returns {"revoked": true, "jti": "..."} on success.
    Idempotent: revoking an already-revoked token is still 200.
    """
    auth = request.headers.get("authorization") or request.headers.get("Authorization")
    if not auth or not auth.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="missing Bearer token")
    raw = auth.split(" ", 1)[1].strip()
    # Decode without failing on revocation (we want to revoke even if
    # the revocation table already contains it) but verify signature.
    import jwt as _jwt
    from backend.app.auth import (
        _jwt_secrets,
        _require_verified_identity_claims,
        is_jti_revoked,
        revoke_jti,
    )

    active = get_settings()
    # Verify signature against the current rotation list
    claims = None
    secrets = _jwt_secrets()
    if not secrets:
        raise HTTPException(status_code=503, detail="auth disabled in open mode")
    for sec in secrets:
        try:
            claims = _jwt.decode(raw, sec, algorithms=[active.jwt_algorithm])
            break
        except _jwt.PyJWTError:
            continue
    if claims is None:
        raise HTTPException(status_code=401, detail="invalid token")
    _, jti = _require_verified_identity_claims(claims)
    # Check if already revoked — still return 200 (idempotent)
    if await is_jti_revoked(jti):
        return {"revoked": True, "jti": jti, "already_revoked": True}
    exp_ts = int(claims["exp"])
    ttl = max(1, exp_ts - int(__import__("time").time()))
    await revoke_jti(jti, ttl)
    return {"revoked": True, "jti": jti}


class RotateRequest(BaseModel):
    new_secret: str
    old_secrets: list[str] = []  # operator hint; not stored or used for verify after flush

    @field_validator("new_secret")
    @classmethod
    def validate_new_secret(cls, value: str) -> str:
        return validate_jwt_secret(value)


@app.post("/api/v1/auth/rotate")
async def rotate_token(
    payload: RotateRequest,
    _operator: Principal = Depends(
        require_role(ROLE_APPROVER, require_verified=True)
    ),
) -> dict:
    """Rotate the JWT signing secret. Flushing semantics:

    * All jti's minted by this process are revoked (in Redis +
      in-memory fallback) with TTL = each token's remaining lifetime.
    * The new secret becomes the primary for future
      create_access_token() calls.
    * Existing in-flight tokens signed with the old secret are
      rejected on the next request that consults is_jti_revoked().

    Requires a valid, un-revoked approver JWT. Rotation is deliberately
    fail-closed outside the tested single-process development topology;
    process-local settings cannot converge across API processes.
    """
    from backend.app.auth import rotate_jwt_secrets

    try:
        flushed = await rotate_jwt_secrets(
            new_primary=payload.new_secret,
            old_secrets=payload.old_secrets,
        )
    except RuntimeError:
        raise HTTPException(status_code=503, detail="rotation_unavailable") from None
    return {"rotated": True, "flushed": flushed}


# --- CSRF token issuance (only meaningful when settings.csrf_enabled=true) --
@app.post("/api/v1/csrf")
@limiter.limit("30/minute")
async def csrf_token(request: Request) -> dict:
    """Mint a CSRF token bound to the requesting origin.

    The token is opaque to the client; the binding happens during
    verification (HMAC of token+origin). The frontend stores this in
    localStorage and echoes it as X-CSRF-Token on every state-changing
    request when CSRF is enabled.
    """
    origin = request.headers.get("origin") or request.headers.get("referer", "")
    if not origin:
        raise HTTPException(
            status_code=400,
            detail="Origin or Referer header required to mint a CSRF token",
        )
    try:
        token, expires_at = mint_csrf_token(origin)
    except RuntimeError:
        # CSRF enabled but no secret — operator misconfiguration
        raise HTTPException(status_code=500, detail="csrf_unavailable") from None
    return {"token": token, "expires_at": expires_at, "ttl_seconds": CSRF_TTL_SECONDS}
