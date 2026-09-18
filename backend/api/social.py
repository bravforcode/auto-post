"""Social posts + Reels queue API (spec §2.3: approve endpoints "ใหม่",
§2.4: publish dispatch). Mounted at /api/v1/social and /api/v1/reels.

RBAC per spec §2.1: create = editor+, approve/publish = approver only.
Every mutation writes approval_audit_log (entity_type=social_post|reel).
"""
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.auth import Principal, get_optional_user, require_role
from backend.app.audit import write_audit_log
from backend.app.database import get_db
from backend.app.rate_limit import LIMIT_WRITE_HEAVY, apply_limits
from backend.app.tenant import scoped_query, scope_insert
from backend.content_engine_service import (
    sanitize_persisted_error,
    sanitize_persisted_error_text,
)
from backend.models.social import ReelQueueItem, SocialPost
from backend.models.video_analysis import VideoAnalysisJob
from backend.video_analysis.policy import publish_blockers
from backend.video_analysis.schemas import validate_video_analysis_contract
from backend.services.publish_attempts import claim_publish_dispatch, finish_publish_attempt

DbSession = Annotated[AsyncSession, Depends(get_db)]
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
    notes: str | None = None,
    entity: object | None = None,
) -> None:
    write_audit_log(
        db,
        tenant_id=tenant_id,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        from_status=from_status,
        to_status=to_status,
        actor_email=actor_email,
        review_notes=notes,
        entity=entity,
    )


# ─── Schemas ────────────────────────────────────────────────────────────────
class SocialPostCreate(BaseModel):
    site: str = Field(pattern="^(site_a|site_b)$")
    channel: str = Field(pattern="^(facebook|tiktok)$")
    body: str = Field(min_length=1)


class SocialPostOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    site: str
    channel: str
    body: str
    status: str
    scheduled_at: datetime | None
    published_at: datetime | None
    meta_post_id: str | None
    error_message: str | None
    analysis_job_id: str | None = None
    analysis_result_hash: str | None = None
    created_by: str | None
    created_at: datetime
    publish_ready: bool = False
    publish_blockers: list[str] = Field(default_factory=list)


class SocialPostList(BaseModel):
    total: int
    items: list[SocialPostOut]


class ReelCreate(BaseModel):
    clip_path: str = Field(min_length=1)
    caption: str = ""


class ReelOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    clip_path: str
    caption: str
    status: str
    public_url: str | None
    ig_media_id: str | None
    fb_reel_id: str | None
    tiktok_publish_id: str | None = None
    youtube_video_id: str | None = None
    analysis_job_id: str | None = None
    scheduled_at: datetime | None
    error_message: str | None
    created_at: datetime


class ReelList(BaseModel):
    total: int
    items: list[ReelOut]


async def _social_out(db: AsyncSession, row: SocialPost) -> SocialPostOut:
    """Add server-derived publish readiness without returning analysis data."""
    blockers: list[str] = []
    if row.status not in {"approved", "failed"}:
        blockers.append(f"post_status_{row.status}")
    if row.analysis_job_id:
        analysis_query = select(VideoAnalysisJob).where(VideoAnalysisJob.id == row.analysis_job_id)
        if row.tenant_id is not None:
            analysis_query = analysis_query.where(VideoAnalysisJob.tenant_id == row.tenant_id)
        analysis_job = (await db.execute(analysis_query)).scalar_one_or_none()
        if analysis_job is None or not analysis_job.result:
            blockers.append("analysis_result_unavailable")
        else:
            try:
                validate_video_analysis_contract(analysis_job.result)
            except Exception:
                blockers.append("analysis_contract_invalid")
            else:
                blockers.extend(publish_blockers(
                    analysis_job.result,
                    analysis_job.options or {},
                    analysis_review_status=analysis_job.analysis_review_status,
                    cleanup_status=analysis_job.cleanup_status,
                    expected_result_hash=row.analysis_result_hash,
                ))
                if not row.analysis_result_hash:
                    blockers.append("analysis_snapshot_missing")
    payload = SocialPostOut.model_validate(row).model_dump()
    if payload.get("error_message"):
        payload["error_message"] = sanitize_persisted_error_text(
            payload["error_message"],
        )
    payload["publish_blockers"] = list(dict.fromkeys(blockers))
    payload["publish_ready"] = not blockers
    return SocialPostOut.model_validate(payload)


def _reel_out(row: ReelQueueItem) -> ReelOut:
    payload = ReelOut.model_validate(row).model_dump()
    if payload.get("error_message"):
        payload["error_message"] = sanitize_persisted_error_text(
            payload["error_message"],
        )
    return ReelOut.model_validate(payload)


# ─── Social posts ───────────────────────────────────────────────────────────
social_router = APIRouter(prefix="/social", tags=["social"])


@social_router.get("/posts", response_model=SocialPostList)
async def list_social_posts(
    db: DbSession,
    current_user: Principal | None = Depends(get_optional_user),
    status: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> SocialPostList:
    q = scoped_query(db, current_user, select(SocialPost))
    if status:
        q = q.where(SocialPost.status == status)
    total = await db.scalar(select(func.count()).select_from(q.subquery()))
    rows = (await db.execute(q.order_by(SocialPost.created_at.desc()).limit(limit).offset(offset))).scalars().all()
    return SocialPostList(total=int(total or 0), items=[await _social_out(db, row) for row in rows])


@social_router.post("/posts", response_model=SocialPostOut, status_code=201)
async def create_social_post(request: Request, db: DbSession, payload: SocialPostCreate, user: EditorUser) -> SocialPostOut:
    row = SocialPost(site=payload.site, channel=payload.channel, body=payload.body, created_by=user.email)
    scope_insert(user, row)
    db.add(row)
    await db.flush()
    await _audit(db, entity_type="social_post", entity_id=row.id, action="create",
                 from_status=None, to_status="pending", actor_email=user.email,
                 tenant_id=user.tenant_id, entity=row)
    await db.commit()
    await db.refresh(row)
    return await _social_out(db, row)


@social_router.patch("/posts/{post_id}/approve", response_model=SocialPostOut)
async def approve_social_post(request: Request, post_id: UUID, db: DbSession, user: ApproverUser) -> SocialPostOut:
    from backend.app.tenant import is_enabled
    stmt = select(SocialPost).where(SocialPost.id == str(post_id))
    if is_enabled() and getattr(user, "tenant_id", None):
        stmt = stmt.where(SocialPost.tenant_id == user.tenant_id)
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Social post not found")
    if row.status not in ("pending", "draft", "review"):
        raise HTTPException(status_code=409, detail=f"Cannot approve from '{row.status}'")
    from_status = row.status
    row.status = "approved"
    await _audit(db, entity_type="social_post", entity_id=str(post_id), action="approve",
                 from_status=from_status, to_status="approved", actor_email=user.email,
                 tenant_id=user.tenant_id, entity=row)
    await db.commit()
    await db.refresh(row)
    return await _social_out(db, row)


@social_router.post("/posts/{post_id}/publish", status_code=202)
async def publish_social_post(request: Request, post_id: UUID, db: DbSession, user: ApproverUser) -> dict:
    from backend.app.tenant import is_enabled
    stmt = select(SocialPost).where(SocialPost.id == str(post_id))
    if is_enabled() and getattr(user, "tenant_id", None):
        stmt = stmt.where(SocialPost.tenant_id == user.tenant_id)
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Social post not found")
    if row.status not in {"approved", "failed"}:
        raise HTTPException(status_code=409, detail=f"Must be approved before publishing (current: '{row.status}')")
    if row.analysis_job_id:
        analysis_query = select(VideoAnalysisJob).where(VideoAnalysisJob.id == row.analysis_job_id)
        if row.tenant_id is not None:
            analysis_query = analysis_query.where(VideoAnalysisJob.tenant_id == row.tenant_id)
        analysis_job = (await db.execute(analysis_query)).scalar_one_or_none()
        if analysis_job is None or not analysis_job.result:
            raise HTTPException(status_code=409, detail="Linked video analysis result is unavailable")
        try:
            validate_video_analysis_contract(analysis_job.result)
        except Exception:
            raise HTTPException(status_code=409, detail="Video analysis readiness blocked: analysis_contract_invalid") from None
        expected_hash = row.analysis_result_hash
        blockers = publish_blockers(
            analysis_job.result,
            analysis_job.options or {},
            analysis_review_status=analysis_job.analysis_review_status,
            cleanup_status=analysis_job.cleanup_status,
            expected_result_hash=expected_hash,
        )
        if not expected_hash:
            blockers.append("analysis_snapshot_missing")
        if blockers:
            from backend.app.metrics import metrics

            for reason in dict.fromkeys(blockers):
                metrics.video_analysis_blocked_publishes_total.inc(reason=reason)
            raise HTTPException(
                status_code=409,
                detail="Video analysis readiness blocked: " + ", ".join(dict.fromkeys(blockers)),
            )
    from backend.tasks.content_engine_tasks import publish_social_task

    claim = await claim_publish_dispatch(
        "social_post",
        str(post_id),
        row.channel,
        db=db,
    )
    if not claim.dispatch:
        await _audit(
            db,
            entity_type="social_post",
            entity_id=str(post_id),
            action="publish_dispatch",
            from_status="approved",
            to_status=None,
            actor_email=user.email,
            notes="duplicate dispatch suppressed",
            tenant_id=user.tenant_id,
            entity=row,
        )
        await db.commit()
        return {
            "status": "queued",
            "dispatched": False,
            "already_queued": True,
            "post_id": str(post_id),
        }
    try:
        publish_social_task.delay(
            post_id=str(post_id),
            tenant_id=user.tenant_id,
        )
        dispatched = True
    except Exception:
        dispatched = False  # broker unreachable — approval stays; retry publish later
        await finish_publish_attempt(
            claim.attempt_id,
            status="failed",
            db=db,
            error_code="BROKER_UNAVAILABLE",
            error_message="broker dispatch failed",
        )
    await _audit(db, entity_type="social_post", entity_id=str(post_id), action="publish_dispatch",
                  from_status="approved", to_status=None, actor_email=user.email,
                  notes=None if dispatched else "broker unavailable — dispatch deferred",
                  tenant_id=user.tenant_id, entity=row)
    await db.commit()
    return {"status": "queued" if dispatched else "queued_stored", "dispatched": dispatched, "post_id": str(post_id)}


# ─── Reels ──────────────────────────────────────────────────────────────────
reels_router = APIRouter(prefix="/reels", tags=["reels"])


@reels_router.get("", response_model=ReelList)
async def list_reels(
    db: DbSession,
    current_user: Principal | None = Depends(get_optional_user),
    status: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> ReelList:
    q = scoped_query(db, current_user, select(ReelQueueItem))
    if status:
        q = q.where(ReelQueueItem.status == status)
    total = await db.scalar(select(func.count()).select_from(q.subquery()))
    rows = (await db.execute(q.order_by(ReelQueueItem.created_at.desc()).limit(limit).offset(offset))).scalars().all()
    return ReelList(total=int(total or 0), items=[_reel_out(r) for r in rows])


@reels_router.post("", response_model=ReelOut, status_code=201)
async def create_reel(request: Request, db: DbSession, payload: ReelCreate, user: EditorUser) -> ReelOut:
    from backend.app.config import get_settings

    clip_path = payload.clip_path
    if get_settings().pilot_mode:
        from backend.app.pilot import PilotSafetyError, allowed_asset_path

        try:
            clip_path = str(allowed_asset_path(clip_path))
        except PilotSafetyError as exc:
            raise HTTPException(
                status_code=400,
                detail=sanitize_persisted_error(exc, default_code="operation_failed"),
            ) from None
    row = ReelQueueItem(clip_path=clip_path, caption=payload.caption)
    scope_insert(user, row)
    db.add(row)
    await db.flush()
    if get_settings().pilot_mode:
        from backend.app.pilot import PilotSafetyError, create_pilot_record

        try:
            await create_pilot_record(
                db,
                reel_id=row.id,
                source_asset=clip_path,
                caption=row.caption,
                tenant_id=getattr(row, "tenant_id", None),
            )
        except PilotSafetyError as exc:
            raise HTTPException(
                status_code=409,
                detail=sanitize_persisted_error(exc, default_code="operation_failed"),
            ) from None
    await _audit(db, entity_type="reel", entity_id=row.id, action="create",
                 from_status=None, to_status="pending", actor_email=user.email,
                 tenant_id=user.tenant_id, entity=row)
    await db.commit()
    await db.refresh(row)
    return _reel_out(row)


@reels_router.patch("/{reel_id}/approve", response_model=ReelOut)
async def approve_reel(request: Request, reel_id: UUID, db: DbSession, user: ApproverUser) -> ReelOut:
    from backend.app.config import get_settings
    from backend.app.tenant import is_enabled

    stmt = select(ReelQueueItem).where(ReelQueueItem.id == str(reel_id))
    if is_enabled() and getattr(user, "tenant_id", None):
        stmt = stmt.where(ReelQueueItem.tenant_id == user.tenant_id)
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Reel not found")
    if row.status != "pending":
        raise HTTPException(status_code=409, detail=f"Cannot approve from '{row.status}'")
    if get_settings().pilot_mode:
        from backend.app.pilot import PilotSafetyError, allowed_asset_path, get_pilot_record

        try:
            allowed_asset_path(row.clip_path)
            record = await get_pilot_record(
                db,
                str(reel_id),
                tenant_id=user.tenant_id,
            )
            if record is None:
                raise PilotSafetyError("pilot approval requires a pilot_uploads record")
            if record.status not in ("created", "approved"):
                raise PilotSafetyError(f"pilot record cannot be approved from {record.status!r}")
            record.status = "approved"
            record.error_message = None
        except PilotSafetyError as exc:
            raise HTTPException(
                status_code=409,
                detail=sanitize_persisted_error(exc, default_code="operation_failed"),
            ) from None
    row.status = "ready"
    await _audit(db, entity_type="reel", entity_id=str(reel_id), action="approve",
                 from_status="pending", to_status="ready", actor_email=user.email,
                 tenant_id=user.tenant_id, entity=row)
    await db.commit()
    await db.refresh(row)
    return _reel_out(row)


@reels_router.post("/{reel_id}/publish", status_code=202)
async def publish_reel(request: Request, reel_id: UUID, db: DbSession, user: ApproverUser) -> dict:
    from backend.app.tenant import is_enabled
    stmt = select(ReelQueueItem).where(ReelQueueItem.id == str(reel_id))
    if is_enabled() and getattr(user, "tenant_id", None):
        stmt = stmt.where(ReelQueueItem.tenant_id == user.tenant_id)
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Reel not found")
    if row.status not in {"ready", "partial", "failed"}:
        raise HTTPException(status_code=409, detail=f"Reel must be approved ('ready') or retried from a failed/partial attempt (current: '{row.status}')")
    from backend.tasks.content_engine_tasks import publish_reel_task

    claim = await claim_publish_dispatch(
        "reel",
        str(reel_id),
        "multi",
        db=db,
    )
    if not claim.dispatch:
        await _audit(
            db,
            entity_type="reel",
            entity_id=str(reel_id),
            action="publish_dispatch",
            from_status=row.status,
            to_status=None,
            actor_email=user.email,
            notes="duplicate dispatch suppressed",
            tenant_id=user.tenant_id,
            entity=row,
        )
        await db.commit()
        return {
            "status": "queued",
            "dispatched": False,
            "already_queued": True,
            "reel_id": str(reel_id),
        }
    try:
        publish_reel_task.delay(
            reel_id=str(reel_id),
            tenant_id=user.tenant_id,
        )
        dispatched = True
    except Exception:
        dispatched = False  # broker unreachable — approval stays; retry publish later
        await finish_publish_attempt(
            claim.attempt_id,
            status="failed",
            db=db,
            error_code="BROKER_UNAVAILABLE",
            error_message="broker dispatch failed",
        )
    await _audit(db, entity_type="reel", entity_id=str(reel_id), action="publish_dispatch",
                  from_status=row.status, to_status=None, actor_email=user.email,
                  notes=None if dispatched else "broker unavailable — dispatch deferred",
                  tenant_id=user.tenant_id, entity=row)
    await db.commit()
    return {"status": "queued" if dispatched else "queued_stored", "dispatched": dispatched, "reel_id": str(reel_id)}


# --- Rate limiting -----------------------------------------------------------
# Same heavy/light split as content_engine: create is expensive (DB writes +
# downstream API calls), state transitions are cheap.
apply_limits(
    social_router,
    {
        "/posts": LIMIT_WRITE_HEAVY,
    },
)
apply_limits(
    reels_router,
    {
        "": LIMIT_WRITE_HEAVY,  # POST /reels/
    },
)
