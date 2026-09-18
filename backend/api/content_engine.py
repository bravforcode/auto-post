"""Content Engine API routes for the APEX funnel pipeline."""
import logging
import re as _re
import uuid as _uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header as _Header, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
import stripe as _stripe

from backend.app.database import get_db
from backend.app.auth import Principal, get_current_user_from_token, get_optional_user, require_role
from backend.app.audit import write_audit_log
from backend.app.config import settings
from backend.app.rate_limit import LIMIT_WRITE_HEAVY, LIMIT_WRITE_LIGHT, apply_limits
from backend.app.tenant import scoped_query, scope_insert
from backend.content_engine_service import (
    redact_exception_detail,
    sanitize_audit_note,
    sanitize_persisted_error,
)
from backend.models.content_engine import (
    AFFILIATE_STATUS_ACTIVE,
    AffiliateClick,
    AffiliateProgram,
    ContentArticle,
    ContentKeyword,
    FunnelEvent as _FunnelEvent,
    ProcessedStripeEvent,
    RevenueSnapshot,
)
from backend.models.schemas_content_engine import (
    AffiliateClickList,
    AffiliateClickOut,       # Fix: was missing → NameError in list_affiliate_clicks
    AffiliateProgramCreate,
    AffiliateProgramList,
    AffiliateProgramOut,
    AffiliateProgramPatch,
    ApproveArticlePayload,
    ContentArticleCreate,
    ContentArticleList,
    ContentArticleOut,
    ContentArticlePatch,
    ContentKeywordCreate,
    ContentKeywordList,
    ContentKeywordOut,
    ContentKeywordPatch,
    RevenueSnapshotList,
    RevenueSnapshotOut,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/content", tags=["content_engine"])
DbSession = Annotated[AsyncSession, Depends(get_db)]
CurrentUser = Annotated[Principal, Depends(get_current_user_from_token)]
ReaderUser = Annotated[
    Principal,
    Depends(require_role("viewer", "editor", "approver")),
]
EditorUser = Annotated[Principal, Depends(require_role("editor", "approver"))]
ApproverUser = Annotated[Principal, Depends(require_role("approver"))]


async def _audit(
    db: AsyncSession,
    *,
    entity_type: str,
    entity_id: str,
    action: str,
    from_status: str | None,
    to_status: str | None,
    actor_email: str | None,
    tenant_id: str | None,
    review_notes: str | None = None,
    entity: Any | None = None,
) -> None:
    """Spec §2.1: every mutation writes approval_audit_log."""
    write_audit_log(
        db,
        tenant_id=tenant_id,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        from_status=from_status,
        to_status=to_status,
        actor_email=actor_email,
        review_notes=review_notes,
        entity=entity,
    )


# =============================================================================
# Keywords
# =============================================================================
@router.get("/keywords", response_model=ContentKeywordList)
async def list_keywords(
    request: Request,
    db: DbSession,
    current_user: ReaderUser,
    site: str | None = Query(None, pattern="^(site_a|site_b)$"),
    status: str | None = Query(None, pattern="^(pending|processing|completed|failed)$"),
    language: str | None = Query(None, pattern="^(en|th)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> ContentKeywordList:
    query = scoped_query(db, current_user, select(ContentKeyword))
    if site:
        query = query.where(ContentKeyword.site == site)
    if status:
        query = query.where(ContentKeyword.status == status)
    if language:
        query = query.where(ContentKeyword.language == language)

    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    query = query.order_by(desc(ContentKeyword.priority), desc(ContentKeyword.created_at))
    result = await db.execute(query.limit(limit).offset(offset))
    items = [ContentKeywordOut.model_validate(row) for row in result.scalars().all()]
    return ContentKeywordList(total=int(total or 0), items=items)


@router.post("/keywords", response_model=ContentKeywordOut, status_code=201)
async def create_keyword(request: Request, db: DbSession, payload: ContentKeywordCreate, user: EditorUser) -> ContentKeywordOut:
    row = ContentKeyword(**payload.model_dump())
    scope_insert(user, row)
    db.add(row)
    await db.flush()
    await _audit(
        db,
        entity_type="keyword",
        entity_id=str(row.id),
        action="create",
        from_status=None,
        to_status=row.status,
        actor_email=user.email,
        tenant_id=user.tenant_id,
        entity=row,
    )
    await db.commit()
    await db.refresh(row)
    return ContentKeywordOut.model_validate(row)


@router.post("/keywords/batch", response_model=list[ContentKeywordOut], status_code=201)
async def batch_create_keywords(
    request: Request, db: DbSession, payloads: list[ContentKeywordCreate], user: EditorUser
) -> list[ContentKeywordOut]:
    rows = []
    for p in payloads:
        r = ContentKeyword(**p.model_dump())
        scope_insert(user, r)
        rows.append(r)
    db.add_all(rows)
    await db.flush()
    for row in rows:
        await _audit(
            db,
            entity_type="keyword",
            entity_id=str(row.id),
            action="create",
            from_status=None,
            to_status=row.status,
            actor_email=user.email,
            tenant_id=user.tenant_id,
            entity=row,
        )
    await db.commit()
    for r in rows:
        await db.refresh(r)
    return [ContentKeywordOut.model_validate(r) for r in rows]


@router.get("/keywords/{keyword_id}", response_model=ContentKeywordOut)
async def get_keyword(keyword_id: UUID, db: DbSession, current_user: ReaderUser) -> ContentKeywordOut:
    query = scoped_query(
        db,
        current_user,
        select(ContentKeyword).where(ContentKeyword.id == str(keyword_id)),
    )
    row = (await db.execute(query)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Keyword not found")
    return ContentKeywordOut.model_validate(row)


@router.patch("/keywords/{keyword_id}", response_model=ContentKeywordOut)
async def patch_keyword(request: Request, keyword_id: UUID, db: DbSession, payload: ContentKeywordPatch, user: EditorUser) -> ContentKeywordOut:
    query = scoped_query(
        db,
        user,
        select(ContentKeyword).where(ContentKeyword.id == str(keyword_id)),
    )
    row = (await db.execute(query)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Keyword not found")
    from_status = row.status
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(row, field, value)
    await _audit(
        db,
        entity_type="keyword",
        entity_id=str(row.id),
        action="update",
        from_status=from_status,
        to_status=row.status,
        actor_email=user.email,
        tenant_id=user.tenant_id,
        entity=row,
    )
    await db.commit()
    await db.refresh(row)
    return ContentKeywordOut.model_validate(row)


@router.delete("/keywords/{keyword_id}", status_code=204)
async def delete_keyword(request: Request, keyword_id: UUID, db: DbSession, user: ApproverUser) -> None:
    query = scoped_query(
        db,
        user,
        select(ContentKeyword).where(ContentKeyword.id == str(keyword_id)),
    )
    row = (await db.execute(query)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Keyword not found")
    await _audit(
        db,
        entity_type="keyword",
        entity_id=str(row.id),
        action="delete",
        from_status=row.status,
        to_status=None,
        actor_email=user.email,
        tenant_id=user.tenant_id,
        entity=row,
    )
    await db.delete(row)
    await db.commit()


# =============================================================================
# Articles
# =============================================================================
@router.get("/articles", response_model=ContentArticleList)
async def list_articles(
    db: DbSession,
    current_user: Principal | None = Depends(get_optional_user),
    site: str | None = Query(None, pattern="^(site_a|site_b)$"),
    # Fix: added 'processing' to match new STATUS_CHOICES in model
    status: str | None = Query(None, pattern="^(pending|processing|draft|review|approved|published|archived|failed)$"),
    language: str | None = Query(None, pattern="^(en|th)$"),
    # Fix: 'since' param for incremental sync (used by sync_articles.mjs)
    since: datetime | None = Query(None, description="ISO 8601 — return articles updated after this time"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> ContentArticleList:
    query = scoped_query(db, current_user, select(ContentArticle))
    if site:
        query = query.where(ContentArticle.site == site)
    if status:
        query = query.where(ContentArticle.status == status)
    if language:
        query = query.where(ContentArticle.language == language)
    if since:
        query = query.where(ContentArticle.last_updated >= since)

    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    query = query.order_by(desc(ContentArticle.created_at))
    result = await db.execute(query.limit(limit).offset(offset))
    items = [ContentArticleOut.model_validate(row) for row in result.scalars().all()]
    return ContentArticleList(total=int(total or 0), items=items)


@router.post("/articles", response_model=ContentArticleOut, status_code=201)
async def create_article(request: Request, db: DbSession, payload: ContentArticleCreate, user: EditorUser) -> ContentArticleOut:
    row = ContentArticle(**payload.model_dump())
    # Stamp tenant_id from the JWT so multi-tenant mode isolates data.
    from backend.app.tenant import scope_insert
    scope_insert(user, row)
    db.add(row)
    await db.flush()
    await _audit(
        db,
        entity_type="article",
        entity_id=str(row.id),
        action="create",
        from_status=None,
        to_status=row.status,
        actor_email=user.email,
        tenant_id=user.tenant_id,
        entity=row,
    )
    await db.commit()
    await db.refresh(row)
    return ContentArticleOut.model_validate(row)


@router.get("/articles/{article_id}", response_model=ContentArticleOut)
async def get_article(article_id: UUID, db: DbSession, user: Principal = Depends(get_current_user_from_token)) -> ContentArticleOut:
    # Tenant isolation: a caller from tenant A must not read tenant B's
    # article. We use scoped_query's tenant filter via from_statement on
    # the same model: filter the row by id AND tenant_id in one query.
    from backend.app.tenant import is_enabled
    stmt = select(ContentArticle).where(ContentArticle.id == str(article_id))
    if is_enabled() and getattr(user, "tenant_id", None):
        stmt = stmt.where(ContentArticle.tenant_id == user.tenant_id)
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    return ContentArticleOut.model_validate(row)


@router.patch("/articles/{article_id}", response_model=ContentArticleOut)
async def patch_article(request: Request, article_id: UUID, db: DbSession, payload: ContentArticlePatch, user: EditorUser) -> ContentArticleOut:
    from backend.app.tenant import is_enabled
    stmt = select(ContentArticle).where(ContentArticle.id == str(article_id))
    if is_enabled() and getattr(user, "tenant_id", None):
        stmt = stmt.where(ContentArticle.tenant_id == user.tenant_id)
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    from_status = row.status
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(row, field, value)
    row.last_updated = datetime.now(UTC)
    await _audit(
        db,
        entity_type="article",
        entity_id=str(row.id),
        action="update",
        from_status=from_status,
        to_status=row.status,
        actor_email=user.email,
        tenant_id=user.tenant_id,
        entity=row,
    )
    await db.commit()
    await db.refresh(row)
    return ContentArticleOut.model_validate(row)


@router.patch("/articles/{article_id}/approve", response_model=ContentArticleOut)
async def approve_article(
    request: Request,
    article_id: UUID,
    db: DbSession,
    current_user: ApproverUser,
    payload: ApproveArticlePayload | None = None,
) -> ContentArticleOut:
    from backend.app.tenant import is_enabled
    stmt = select(ContentArticle).where(ContentArticle.id == str(article_id))
    if is_enabled() and getattr(current_user, "tenant_id", None):
        stmt = stmt.where(ContentArticle.tenant_id == current_user.tenant_id)
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    # Spec §2.3: only draft|review -> approved
    if row.status not in ("draft", "review"):
        raise HTTPException(
            status_code=409,
            detail=f"Only draft|review articles can be approved (current: '{row.status}')",
        )
    from_status = row.status
    row.status = "approved"
    row.reviewed_by = current_user.email  # Fixed: was hardcoded "system"
    if payload and payload.review_notes:
        row.review_notes = sanitize_audit_note(payload.review_notes)
    await _audit(
        db, entity_type="article", entity_id=str(article_id), action="approve",
        from_status=from_status, to_status="approved",
        actor_email=current_user.email, review_notes=payload.review_notes if payload else None,
        tenant_id=current_user.tenant_id,
        entity=row,
    )
    await db.commit()
    await db.refresh(row)
    return ContentArticleOut.model_validate(row)


@router.patch("/articles/{article_id}/reject", response_model=ContentArticleOut)
async def reject_article(
    request: Request,
    article_id: UUID,
    db: DbSession,
    current_user: ApproverUser,
    payload: ApproveArticlePayload | None = None,
) -> ContentArticleOut:
    # Spec §4 validation: review_notes required on reject
    if not payload or not payload.review_notes:
        raise HTTPException(status_code=400, detail="review_notes is required on reject")
    from backend.app.tenant import is_enabled
    stmt = select(ContentArticle).where(ContentArticle.id == str(article_id))
    if is_enabled() and getattr(current_user, "tenant_id", None):
        stmt = stmt.where(ContentArticle.tenant_id == current_user.tenant_id)
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    from_status = row.status
    if from_status not in ("draft", "review", "approved"):
        raise HTTPException(
            status_code=409,
            detail=f"Only draft/review/approved articles can be rejected (current: '{from_status}')",
        )
    row.status = "archived"
    row.reviewed_by = current_user.email  # Fixed: was hardcoded "system"
    row.review_notes = sanitize_audit_note(f"Rejected: {payload.review_notes}")
    await _audit(
        db, entity_type="article", entity_id=str(article_id), action="reject",
        from_status=from_status, to_status="archived",
        actor_email=current_user.email, review_notes=payload.review_notes,
        tenant_id=current_user.tenant_id,
        entity=row,
    )
    await db.commit()
    await db.refresh(row)
    return ContentArticleOut.model_validate(row)


@router.post("/articles/{article_id}/publish", response_model=ContentArticleOut)
async def publish_article(request: Request, article_id: UUID, db: DbSession, current_user: ApproverUser) -> ContentArticleOut:
    from backend.app.tenant import is_enabled
    stmt = select(ContentArticle).where(ContentArticle.id == str(article_id))
    if is_enabled() and getattr(current_user, "tenant_id", None):
        stmt = stmt.where(ContentArticle.tenant_id == current_user.tenant_id)
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    # Security Fix: removed 'draft' — article MUST be approved first to prevent bypass
    if row.status != "approved":
        raise HTTPException(
            status_code=409,
            detail=f"Article must be approved before publishing (current: '{row.status}')",
        )
    row.status = "published"
    row.published_at = datetime.now(UTC)
    await _audit(
        db, entity_type="article", entity_id=str(article_id), action="publish",
        from_status="approved", to_status="published", actor_email=current_user.email,
        tenant_id=current_user.tenant_id,
        entity=row,
    )
    await db.commit()
    await db.refresh(row)
    return ContentArticleOut.model_validate(row)


# =============================================================================
# Affiliate Programs
# =============================================================================
@router.get("/affiliate-programs", response_model=AffiliateProgramList)
async def list_affiliate_programs(
    db: DbSession,
    current_user: Principal | None = Depends(get_optional_user),
    site: str | None = Query(None, pattern="^(site_a|site_b)$"),
    status: str | None = Query(None, pattern="^(active|paused|broken)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> AffiliateProgramList:
    query = scoped_query(db, current_user, select(AffiliateProgram))
    if site:
        query = query.where(AffiliateProgram.site == site)
    if status:
        query = query.where(AffiliateProgram.status == status)

    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    result = await db.execute(query.order_by(AffiliateProgram.name).limit(limit).offset(offset))
    items = [AffiliateProgramOut.model_validate(row) for row in result.scalars().all()]
    return AffiliateProgramList(total=int(total or 0), items=items)


@router.post("/affiliate-programs", response_model=AffiliateProgramOut, status_code=201)
async def create_affiliate_program(
    request: Request, db: DbSession, payload: AffiliateProgramCreate, user: EditorUser
) -> AffiliateProgramOut:
    row = AffiliateProgram(**payload.model_dump())
    scope_insert(user, row)
    db.add(row)
    await db.flush()
    await _audit(
        db,
        entity_type="affiliate_program",
        entity_id=str(row.id),
        action="create",
        from_status=None,
        to_status=row.status,
        actor_email=user.email,
        tenant_id=user.tenant_id,
        entity=row,
    )
    await db.commit()
    await db.refresh(row)
    return AffiliateProgramOut.model_validate(row)


@router.get("/affiliate-programs/{program_id}", response_model=AffiliateProgramOut)
async def get_affiliate_program(program_id: UUID, db: DbSession, user: Principal = Depends(get_current_user_from_token)) -> AffiliateProgramOut:
    from backend.app.tenant import is_enabled
    stmt = select(AffiliateProgram).where(AffiliateProgram.id == str(program_id))
    if is_enabled() and getattr(user, "tenant_id", None):
        stmt = stmt.where(AffiliateProgram.tenant_id == user.tenant_id)
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Affiliate program not found")
    return AffiliateProgramOut.model_validate(row)


@router.patch("/affiliate-programs/{program_id}", response_model=AffiliateProgramOut)
async def patch_affiliate_program(
    request: Request, program_id: UUID, db: DbSession, payload: AffiliateProgramPatch, user: EditorUser
) -> AffiliateProgramOut:
    from backend.app.tenant import is_enabled
    stmt = select(AffiliateProgram).where(AffiliateProgram.id == str(program_id))
    if is_enabled() and getattr(user, "tenant_id", None):
        stmt = stmt.where(AffiliateProgram.tenant_id == user.tenant_id)
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Affiliate program not found")
    from_status = row.status
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(row, field, value)
    await _audit(
        db,
        entity_type="affiliate_program",
        entity_id=str(row.id),
        action="update",
        from_status=from_status,
        to_status=row.status,
        actor_email=user.email,
        tenant_id=user.tenant_id,
        entity=row,
    )
    await db.commit()
    await db.refresh(row)
    return AffiliateProgramOut.model_validate(row)


@router.delete("/affiliate-programs/{program_id}", status_code=204)
async def delete_affiliate_program(request: Request, program_id: UUID, db: DbSession, user: ApproverUser) -> None:
    from backend.app.tenant import is_enabled
    stmt = select(AffiliateProgram).where(AffiliateProgram.id == str(program_id))
    if is_enabled() and getattr(user, "tenant_id", None):
        stmt = stmt.where(AffiliateProgram.tenant_id == user.tenant_id)
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Affiliate program not found")
    await _audit(
        db,
        entity_type="affiliate_program",
        entity_id=str(row.id),
        action="delete",
        from_status=row.status,
        to_status=None,
        actor_email=user.email,
        tenant_id=user.tenant_id,
        entity=row,
    )
    await db.delete(row)
    await db.commit()


# =============================================================================
# Affiliate Clicks
# =============================================================================
@router.get("/affiliate-clicks", response_model=AffiliateClickList)
async def list_affiliate_clicks(
    db: DbSession,
    current_user: Principal | None = Depends(get_optional_user),
    site: str | None = Query(None, pattern="^(site_a|site_b)$"),
    program_slug: str | None = None,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> AffiliateClickList:
    query = scoped_query(db, current_user, select(AffiliateClick))
    if site:
        query = query.where(AffiliateClick.site == site)
    if program_slug:
        query = query.where(AffiliateClick.program_slug == program_slug)

    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    result = await db.execute(query.order_by(desc(AffiliateClick.clicked_at)).limit(limit).offset(offset))
    items = [AffiliateClickOut.model_validate(row) for row in result.scalars().all()]
    return AffiliateClickList(total=int(total or 0), items=items)


# =============================================================================
# Revenue Snapshots
# =============================================================================
@router.get("/revenue", response_model=RevenueSnapshotList)
async def list_revenue_snapshots(
    db: DbSession,
    current_user: Principal | None = Depends(get_optional_user),
    days: int = Query(30, ge=1, le=365),
    limit: int = Query(50, ge=1, le=365),
    offset: int = Query(0, ge=0),
) -> RevenueSnapshotList:
    since = datetime.now(UTC) - timedelta(days=days)
    query = scoped_query(
        db, current_user,
        select(RevenueSnapshot).where(RevenueSnapshot.date >= since),
    )
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    result = await db.execute(query.order_by(desc(RevenueSnapshot.date)).limit(limit).offset(offset))
    items = [RevenueSnapshotOut.model_validate(row) for row in result.scalars().all()]
    return RevenueSnapshotList(total=int(total or 0), items=items)


# =============================================================================
# Unified Stats — serves both ContentEngine.tsx (flat dict) and internal callers
# Fix: merged duplicate @router.get("/stats") — FastAPI silently dropped the 2nd
# =============================================================================
@router.get("/stats")
async def get_stats(
    db: DbSession,
    current_user: Principal | None = Depends(get_optional_user),
) -> dict:
    """Unified stats endpoint.

    Tenant scoping only kicks in when the caller is authenticated AND
    ENABLE_TENANT_SCOPING is set. Anonymous callers in open-dev mode
    see the unfiltered aggregate (this is what the dashboard showed
    pre-multi-tenancy; the regression is intentional).

    NOTE: queries run SEQUENTIALLY on purpose — SQLAlchemy AsyncSession forbids
    concurrent operations; the previous asyncio.gather over 9 db.scalar() calls
    risks InvalidRequestError ("session is provisioning a new connection").
    """
    from backend.app.tenant import scoped_query

    now = datetime.now(UTC)
    thirty_days_ago = now - timedelta(days=30)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    # All-stat helper: build + scope in one place. Anonymous callers get
    # the unfiltered query (no scope filter applied).
    def _scoped(stmt):
        if current_user is None:
            return stmt
        return scoped_query(db, current_user, stmt)

    total_keywords = await db.scalar(_scoped(select(func.count(ContentKeyword.id))))
    pending_keywords = await db.scalar(
        _scoped(select(func.count(ContentKeyword.id)).where(ContentKeyword.status == "pending"))
    )
    pending_review = await db.scalar(
        _scoped(
            select(func.count(ContentArticle.id)).where(
                ContentArticle.status.in_(("draft", "review"))
            )
        )
    )
    approved_articles = await db.scalar(
        _scoped(
            select(func.count(ContentArticle.id)).where(ContentArticle.status == "approved")
        )
    )
    published_articles = await db.scalar(
        _scoped(
            select(func.count(ContentArticle.id)).where(ContentArticle.status == "published")
        )
    )
    articles_today = await db.scalar(
        _scoped(
            select(func.count(ContentArticle.id)).where(ContentArticle.created_at >= today_start)
        )
    )
    active_programs = await db.scalar(
        _scoped(
            select(func.count(AffiliateProgram.id)).where(AffiliateProgram.status == "active")
        )
    )
    clicks_30d = await db.scalar(
        _scoped(
            select(func.count(AffiliateClick.id)).where(AffiliateClick.clicked_at >= thirty_days_ago)
        )
    )
    # Revenue: sum of revenue_snapshots.total_revenue in last 30d, plus
    # affiliate revenue from ContentArticle (avoids 0 when only article
    # revenue is tracked but no revenue_snapshots are inserted yet).
    revenue_snap = await db.scalar(
        _scoped(
            select(func.coalesce(func.sum(RevenueSnapshot.total_revenue), 0)).where(
                RevenueSnapshot.date >= thirty_days_ago
            )
        )
    )
    revenue_articles = await db.scalar(
        _scoped(
            select(func.coalesce(func.sum(ContentArticle.affiliate_revenue), 0)).where(
                ContentArticle.published_at != None,  # noqa: E711
                ContentArticle.published_at >= thirty_days_ago,
            )
        )
    )
    # traffic_30d: 30d views summed from ContentArticle.views_30d. We don't
    # have a separate analytics table — this is a best-effort approximation
    # until PostHog/GA is wired in. Returning 0 was misleading; returning
    # the real summed number is honest.
    traffic_30d = await db.scalar(
        _scoped(select(func.coalesce(func.sum(ContentArticle.views_30d), 0)))
    )

    return {
        # Flat shape for ContentEngine.tsx
        "published_articles":      int(published_articles or 0),
        "pending_review":          int(pending_review or 0),
        "traffic_30d":             int(traffic_30d or 0),
        "clicks_30d":              int(clicks_30d or 0),
        "revenue_30d":             float((revenue_snap or 0) + (revenue_articles or 0)),
        # Extended fields for internal/admin callers
        "total_keywords":          int(total_keywords or 0),
        "pending_keywords":        int(pending_keywords or 0),
        "approved_articles":       int(approved_articles or 0),
        "articles_today":          int(articles_today or 0),
        "active_affiliate_programs": int(active_programs or 0),
    }


# =============================================================================
# Generation & Publish Triggers
# =============================================================================
class GenerateRequest(BaseModel):
    keyword_id: UUID | None = None
    keyword: str | None = None
    site: str = "site_a"
    language: str = "en"


class PublishRequest(BaseModel):
    article_id: UUID


class ScheduleRequest(BaseModel):
    article_id: UUID
    scheduled_at: datetime


@router.post("/schedule", status_code=202)
async def schedule_article(request: Request, db: DbSession, req: ScheduleRequest, current_user: ApproverUser) -> dict:
    """Schedule a published-flow for an approved article (spec §2.3).

    Validation per spec §4: scheduled_at must be in the future.
    Dispatches publish_article_task with Celery `eta` when a broker is
    reachable; otherwise the timestamp is stored and a beat/worker pass
    (or manual POST /publish) picks it up later — response says which.
    """
    query = scoped_query(
        db,
        current_user,
        select(ContentArticle).where(ContentArticle.id == str(req.article_id)),
    )
    row = (await db.execute(query)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    if row.status != "approved":
        raise HTTPException(status_code=409, detail=f"Only approved articles can be scheduled (current: '{row.status}')")
    scheduled = req.scheduled_at
    if scheduled.tzinfo is None:
        scheduled = scheduled.replace(tzinfo=UTC)  # naive ISO from clients — interpret as UTC
    if scheduled <= datetime.now(UTC):
        raise HTTPException(status_code=422, detail="scheduled_at must be in the future")

    row.scheduled_at = scheduled
    dispatched = False
    try:
        from backend.tasks.content_engine_tasks import publish_article_task

        publish_article_task.apply_async(
            kwargs={
                "article_id": str(req.article_id),
                "tenant_id": current_user.tenant_id,
            },
            eta=scheduled,
        )
        dispatched = True
    except Exception as exc:  # noqa: BLE001 — broker down must not lose the schedule
        error_code = sanitize_persisted_error(exc, default_code="dispatch_failed")
        logger.warning(
            "article schedule dispatch failed article_id=%s code=%s detail=%s",
            req.article_id,
            error_code,
            redact_exception_detail(exc),
        )
        await _audit(
            db, entity_type="article", entity_id=str(req.article_id), action="schedule",
            from_status="approved", to_status=None, actor_email=current_user.email,
            review_notes=f"eta={scheduled.isoformat()} dispatch_failed={error_code}",
            tenant_id=current_user.tenant_id,
            entity=row,
        )
        await db.commit()
        return {"status": "scheduled_stored", "dispatched": False,
                "article_id": str(req.article_id), "scheduled_at": scheduled.isoformat()}
    await _audit(
        db, entity_type="article", entity_id=str(req.article_id), action="schedule",
        from_status="approved", to_status=None, actor_email=current_user.email,
        review_notes=f"eta={scheduled.isoformat()}",
        tenant_id=current_user.tenant_id,
        entity=row,
    )
    await db.commit()
    return {"status": "scheduled", "dispatched": dispatched,
            "article_id": str(req.article_id), "scheduled_at": scheduled.isoformat()}


@router.post("/generate", status_code=202)
async def trigger_generation(request: Request, db: DbSession, req: GenerateRequest, current_user: ApproverUser) -> dict:
    """Queue an article generation job. Returns immediately (async Celery).

    Fix: status set to 'pending' (not 'draft') before dispatch so the Celery
    task's own status flow (pending → processing → draft/failed) is correct.
    Setting 'draft' here would make the Redis lock check in the task see an
    unexpected state and behave unpredictably.
    """
    from backend.tasks.content_engine_tasks import generate_article_task

    if req.keyword_id:
        query = scoped_query(
            db,
            current_user,
            select(ContentKeyword).where(ContentKeyword.id == str(req.keyword_id)),
        )
        kw = (await db.execute(query)).scalar_one_or_none()
        if kw is None:
            raise HTTPException(status_code=404, detail="Keyword not found")
        kw.status = "pending"  # Fix: was "draft" — let the task own the status transition
        await db.commit()
        try:
            generate_article_task.delay(
                keyword_id=str(req.keyword_id),
                tenant_id=current_user.tenant_id,
            )
        except Exception as exc:  # broker down — don't strand the keyword as pending
            error_code = sanitize_persisted_error(exc, default_code="dispatch_failed")
            logger.warning(
                "keyword generation dispatch failed keyword_id=%s code=%s detail=%s",
                req.keyword_id,
                error_code,
                redact_exception_detail(exc),
            )
            kw.status = "failed"
            await db.commit()
            await _audit(db, entity_type="keyword", entity_id=str(req.keyword_id), action="generate_dispatch",
                         from_status="pending", to_status="failed", actor_email=current_user.email,
                         review_notes=f"dispatch_failed={error_code}",
                         tenant_id=current_user.tenant_id, entity=kw)
            await db.commit()
            return {"status": "queued_stored", "dispatched": False, "keyword_id": str(req.keyword_id)}
        await _audit(
            db,
            entity_type="keyword",
            entity_id=str(kw.id),
            action="generate_dispatch",
            from_status="pending",
            to_status="pending",
            actor_email=current_user.email,
            review_notes="dispatch_queued",
            tenant_id=current_user.tenant_id,
            entity=kw,
        )
        await db.commit()
        return {"status": "queued", "dispatched": True, "keyword_id": str(req.keyword_id)}

    # Create ad-hoc keyword if no ID provided
    kw = ContentKeyword(
        keyword=req.keyword or "untitled",
        site=req.site,
        language=req.language,
        status="pending",  # Fix: was "draft"
    )
    scope_insert(current_user, kw)
    db.add(kw)
    await db.flush()
    await _audit(
        db,
        entity_type="keyword",
        entity_id=str(kw.id),
        action="generate_dispatch",
        from_status=None,
        to_status="pending",
        actor_email=current_user.email,
        review_notes="dispatch_pending",
        tenant_id=current_user.tenant_id,
        entity=kw,
    )
    await db.commit()
    await db.refresh(kw)
    try:
        generate_article_task.delay(
            keyword_id=str(kw.id),
            tenant_id=current_user.tenant_id,
        )
    except Exception as exc:
        error_code = sanitize_persisted_error(exc, default_code="dispatch_failed")
        logger.warning(
            "adhoc keyword generation dispatch failed keyword_id=%s code=%s detail=%s",
            kw.id,
            error_code,
            redact_exception_detail(exc),
        )
        kw.status = "failed"
        await db.commit()
        await _audit(db, entity_type="keyword", entity_id=str(kw.id), action="generate_dispatch",
                     from_status="pending", to_status="failed", actor_email=current_user.email,
                     review_notes=f"dispatch_failed={error_code}",
                     tenant_id=current_user.tenant_id, entity=kw)
        await db.commit()
        return {"status": "queued_stored", "dispatched": False, "keyword_id": str(kw.id)}
    return {"status": "queued", "dispatched": True, "keyword_id": str(kw.id)}


@router.post("/publish", status_code=202)
async def trigger_publish(request: Request, db: DbSession, req: PublishRequest, current_user: ApproverUser) -> dict:
    """Queue a publish job for an approved article."""
    from backend.tasks.content_engine_tasks import publish_article_task

    query = scoped_query(
        db,
        current_user,
        select(ContentArticle).where(ContentArticle.id == str(req.article_id)),
    )
    article = (await db.execute(query)).scalar_one_or_none()
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")
    if article.status not in ("approved", "published"):
        raise HTTPException(status_code=409, detail="Article must be approved or already published")

    try:
        publish_article_task.delay(
            article_id=str(req.article_id),
            tenant_id=current_user.tenant_id,
        )
    except Exception as exc:
        error_code = sanitize_persisted_error(exc, default_code="dispatch_failed")
        logger.warning(
            "article publish dispatch failed article_id=%s code=%s detail=%s",
            req.article_id,
            error_code,
            redact_exception_detail(exc),
        )
        await _audit(db, entity_type="article", entity_id=str(req.article_id), action="publish_dispatch",
                     from_status=article.status, to_status=None, actor_email=current_user.email,
                     review_notes=f"dispatch_failed={error_code}",
                     tenant_id=current_user.tenant_id, entity=article)
        await db.commit()
        return {"status": "queued_stored", "dispatched": False, "article_id": str(req.article_id)}
    await _audit(
        db,
        entity_type="article",
        entity_id=str(article.id),
        action="publish_dispatch",
        from_status=article.status,
        to_status=None,
        actor_email=current_user.email,
        review_notes="dispatch_queued",
        tenant_id=current_user.tenant_id,
        entity=article,
    )
    await db.commit()
    return {"status": "queued", "dispatched": True, "article_id": str(req.article_id)}


# --- Rate limiting -----------------------------------------------------------
# Apply slowapi limits to write routes in-place. Heavier limits on create
# (artificial content / expensive DB writes) and lighter on state-transition
# (approve / reject / publish / schedule) so an approver's normal workflow
# isn't blocked.
apply_limits(
    router,
    {
        "/keywords": LIMIT_WRITE_HEAVY,
        "/articles": LIMIT_WRITE_HEAVY,
        "/affiliate-programs": LIMIT_WRITE_HEAVY,
        "/schedule": LIMIT_WRITE_LIGHT,
        "/generate": LIMIT_WRITE_LIGHT,
        "/publish": LIMIT_WRITE_LIGHT,
    },
)


# =============================================================================
# Funnel ingestion (Task 4 of monetization v1 plan)
# =============================================================================
funnel_router = APIRouter(prefix="/funnel", tags=["funnel"])


class FunnelEventIn(BaseModel):
    """Schema matches the audited funnel bundle payload (2026-08-30).

    Accepts any event_type string for forward-compat with future funnel events.
    """
    organization_id: str
    event_type: str
    metadata_json: dict[str, Any] = Field(default_factory=dict)


_MONETIZATION_EVENT_TYPES = frozenset({"purchase", "checkout_completed"})


@funnel_router.post("/events")
async def post_funnel_event(
    payload: FunnelEventIn,
    db: DbSession,
) -> dict:
    """Persist funnel front-end analytics events.

    For unknown event_types: still return 200 so the funnel SPA does not
    surface a 404 to the user. The event is recorded for analytics.
    """
    ev = _FunnelEvent(
        id=str(_uuid.uuid4()),
        event_type=payload.event_type,
        organization_id=payload.organization_id,
        metadata_json=payload.metadata_json,
    )
    db.add(ev)
    await db.commit()
    is_monetization = payload.event_type in _MONETIZATION_EVENT_TYPES
    if is_monetization:
        logger.info("funnel monetization event: %s", payload.event_type)
    return {"status": "ok", "monetization": is_monetization}


# --- Stripe webhook (Task 5 of monetization v1 plan) -------------------------
@funnel_router.post("/stripe-webhook")
async def post_stripe_webhook(
    request: Request,
    stripe_signature: str = _Header(..., alias="Stripe-Signature"),
    db: DbSession = None,
) -> dict:
    """Stripe Checkout webhook receiver.

    - Verifies HMAC-SHA256 with STRIPE_WEBHOOK_SECRET
    - Idempotency: dedup by event.id via ProcessedStripeEvent
    - On checkout.session.completed: upsert RevenueSnapshot
    - On metadata.program_slug: log AffiliateClick
    - Bad signature: 400
    - Missing secret: returns {"status": "error"} (200, fail-soft)
    """
    body = await request.body()
    secret = settings.stripe_webhook_secret
    if not secret:
        return {"status": "error", "reason": "STRIPE_WEBHOOK_SECRET not set"}

    try:
        event = _stripe.Webhook.construct_event(body, stripe_signature, secret)
    except _stripe.error.SignatureVerificationError:
        raise HTTPException(status_code=400, detail="invalid signature")

    # Stripe 15.x returns a StripeObject (mapping but no .get() / not iterable).
    # Normalize to plain dict for bracket access and nested iteration.
    event = event.to_dict() if hasattr(event, "to_dict") else dict(event)
    event["data"] = event["data"].to_dict() if hasattr(event["data"], "to_dict") else dict(event["data"])

    # Idempotency check
    existing = await db.scalar(
        select(ProcessedStripeEvent).where(ProcessedStripeEvent.event_id == event["id"])
    )
    if existing is not None:
        return {"status": "ok", "idempotent": True}

    # Mark as processed
    db.add(ProcessedStripeEvent(event_id=event["id"], event_type=event["type"]))

    # Process event
    if event["type"] == "checkout.session.completed":
        session_obj = event["data"]["object"]
        session = session_obj.to_dict() if hasattr(session_obj, "to_dict") else dict(session_obj)
        amount_thb = (session.get("amount_total") or 0) / 100
        today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        # Upsert today's RevenueSnapshot
        existing_snap = await db.scalar(
            select(RevenueSnapshot).where(RevenueSnapshot.date == today)
        )
        if existing_snap is None:
            db.add(RevenueSnapshot(
                date=today,
                digital_revenue=amount_thb,
                total_revenue=amount_thb,
            ))
        else:
            existing_snap.digital_revenue = float(existing_snap.digital_revenue or 0) + amount_thb
            existing_snap.total_revenue = float(existing_snap.total_revenue or 0) + amount_thb

        # If metadata has program_slug, also log affiliate click
        program_slug = (session.get("metadata") or {}).get("program_slug")
        if program_slug:
            db.add(AffiliateClick(
                id=str(_uuid.uuid4()),
                program_slug=program_slug,
                session_id=session.get("id"),
            ))

    await db.commit()
    return {"status": "ok"}


# =============================================================================
# Affiliate link cloaker: GET /go/<slug> (Task 6 of monetization v1 plan)
# =============================================================================
go_router = APIRouter(tags=["affiliate"])

# Slug regex: prevents open-redirect via weird slugs.
# Allows: lowercase letters, digits, hyphens, 1-64 chars.
_SLUG_RE = _re.compile(r"^[a-z0-9-]{1,64}$")


@go_router.get("/go/{slug}")
async def go_redirect(
    slug: str,
    request: Request,
    db: DbSession,
) -> RedirectResponse:
    """Affiliate link cloaker: /go/<slug> -> 302 to program.base_url.

    - Slug validated against ^[a-z0-9-]{1,64}$ (prevents open-redirect).
    - Only ACTIVE programs redirect (paused/broken -> 404).
    - Every click writes an AffiliateClick row for analytics.
    """
    if not _SLUG_RE.match(slug):
        raise HTTPException(status_code=404, detail="not found")

    program = await db.scalar(
        select(AffiliateProgram).where(
            AffiliateProgram.slug == slug,
            AffiliateProgram.status == AFFILIATE_STATUS_ACTIVE,
        )
    )
    if program is None:
        raise HTTPException(status_code=404, detail="program not configured")

    db.add(AffiliateClick(
        id=str(_uuid.uuid4()),
        program_id=program.id,
        program_slug=slug,
        referrer=request.headers.get("referer"),
    ))
    await db.commit()

    return RedirectResponse(url=program.base_url, status_code=302)
