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

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from backend.app.auth import ALL_ROLES, create_access_token
from backend.app.config import settings
from backend.app.database import Base, engine
from backend.app.rate_limit import LIMIT_AUTH_TOKEN, limiter
from backend.api.content_engine import router as content_router
from backend.api.social import reels_router, social_router
from backend.models.content_engine import (
    AffiliateClick,
    AffiliateProgram,
    ContentArticle,
    ContentKeyword,
    RevenueSnapshot,
)
from backend.models.ml import EmbeddingCache, PromptVersion
from backend.models.opportunity import Opportunity
from backend.models.social import ApprovalAuditLog, ReelQueueItem, SocialPost
from backend.models.user import User

logger = logging.getLogger(__name__)

# Explicit table list — deterministic, skips content_drafts (dangling FKs).
_STARTUP_TABLES = [
    User.__table__,
    Opportunity.__table__,
    ContentKeyword.__table__,
    ContentArticle.__table__,
    AffiliateProgram.__table__,
    AffiliateClick.__table__,
    RevenueSnapshot.__table__,
    SocialPost.__table__,
    ReelQueueItem.__table__,
    ApprovalAuditLog.__table__,
    EmbeddingCache.__table__,
    PromptVersion.__table__,
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    from sqlalchemy import inspect, text

    # Fail-closed: open mode (empty JWT_SECRET) must never boot in production.
    if settings.env == "production" and not settings.jwt_secret:
        raise RuntimeError(
            "Refusing to start: ENV=production requires JWT_SECRET. "
            "Open-mode auth (anonymous approver) is only allowed in development."
        )
    if not settings.jwt_secret:
        logger.warning(
            "JWT_SECRET empty + ENV=%s -> auth DISABLED (all requests act as "
            "approver). NEVER expose this API or set ENV=production without JWT_SECRET.",
            settings.env,
        )

    # (table, column, DDL type) — columns added post-extraction; create_all
    # never alters existing tables, so we ALTER when missing.
    _MISSING_COLUMNS = [
        ("content_articles", "scheduled_at", "DATETIME"),
        ("reels_queue", "tiktok_publish_id", "VARCHAR(100)"),
        ("reels_queue", "youtube_video_id", "VARCHAR(100)"),
    ]
    async with engine.begin() as conn:
        for table in _STARTUP_TABLES:
            await conn.run_sync(Base.metadata.create_all, tables=[table])

        def _add_missing(sync_conn):
            insp = inspect(sync_conn)
            for table, column, ddl in _MISSING_COLUMNS:
                existing = {c["name"] for c in insp.get_columns(table)}
                if column not in existing:
                    try:
                        sync_conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
                        logger.info("startup: added %s.%s", table, column)
                    except Exception as exc:  # DDL strings are sqlite-flavoured; never block boot
                        logger.warning("startup: could not add %s.%s (%s): %s", table, column, ddl, exc)
        await conn.run_sync(_add_missing)
    logger.info("startup: ensured %d tables", len(_STARTUP_TABLES))
    yield


app = FastAPI(
    title="Auto-Post API",
    version="1.0.0-standalone",
    lifespan=lifespan,
)

# Rate limiter wiring (slowapi). Must be on app.state so the @limiter.limit
# decorator in api routers can read it. Exception handler converts the
# RateLimitExceeded into a 429 with a JSON body.
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

_raw_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_raw_origins or ["*"],  # empty env var must not nuke CORS silently
    allow_credentials=False,  # Bearer-token auth — cookies not used, credentials+wildcard is a footgun
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(content_router, prefix="/api/v1")
app.include_router(social_router, prefix="/api/v1")
app.include_router(reels_router, prefix="/api/v1")


@app.get("/healthz")
async def healthz() -> dict:
    return {
        "ok": True,
        "env": settings.env,
        "auth": "open-dev" if not settings.jwt_secret else "jwt",
        "database": str(engine.url).split("@")[-1],  # never leak credentials
    }


# --- token issuance (spec §2.1) --------------------------------------------
from pydantic import BaseModel, EmailStr  # noqa: E402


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
        from fastapi import HTTPException

        raise HTTPException(status_code=422, detail=f"role must be one of {ALL_ROLES}")
    if settings.jwt_secret:
        # strict mode — self-service minting forbidden; identity lives upstream
        from fastapi import HTTPException

        raise HTTPException(
            status_code=403,
            detail="strict mode: tokens are issued by your identity provider "
            "(share JWT_SECRET with graxia os); this endpoint only works in open mode",
        )
    if settings.env != "development":
        from fastapi import HTTPException

        raise HTTPException(status_code=403, detail="token issuance disabled outside development")
    return {"access_token": create_access_token(payload.email, payload.role), "role": payload.role}
