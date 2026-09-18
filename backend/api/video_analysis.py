"""Durable, approval-gated public social-video analysis API."""
import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError

from backend.app.auth import Principal, require_role
from backend.app.audit import write_audit_log
from backend.app.database import get_db
from backend.app.rate_limit import LIMIT_WRITE_HEAVY, LIMIT_WRITE_LIGHT, apply_limits
from backend.app.tenant import scope_insert, scoped_query
from backend.models.social import SocialPost
from backend.content_engine_service import sanitize_persisted_error_text
from backend.models.video_analysis import VideoAnalysisJob
from backend.video_analysis.policy import result_hash
from backend.video_analysis.readiness import evaluate_analysis_readiness
from backend.video_analysis.schemas import (
    CONTRACT_TYPE,
    CONTRACT_VERSION,
    VideoAnalysisJobCreate,
    VideoAnalysisJobOut,
    validate_video_analysis_contract,
)

DbSession = Annotated[AsyncSession, Depends(get_db)]
EditorUser = Annotated[Principal, Depends(require_role("editor", "approver"))]
ViewerUser = Annotated[Principal, Depends(require_role("viewer", "editor", "approver"))]
ApproverUser = Annotated[Principal, Depends(require_role("approver"))]

video_analysis_router = APIRouter(prefix="/video-analysis", tags=["video-analysis"])


class DraftFromAnalysisRequest(BaseModel):
    site: str = Field(default="site_a", pattern="^(site_a|site_b)$")
    channel: str = Field(default="tiktok", pattern="^(facebook|tiktok)$")
    body: str | None = Field(default=None, max_length=20_000)


class ProviderProbeRequest(BaseModel):
    provider: str = Field(default="auto", pattern="^(auto|gemini|openai|local)$")
    confirm_live: bool = False
    include_media: bool = False

    @model_validator(mode="after")
    def require_explicit_confirmation(self) -> "ProviderProbeRequest":
        if not self.confirm_live:
            raise ValueError("confirm_live=true is required; probes are opt-in and may incur provider cost")
        if self.include_media:
            raise ValueError("provider probes never upload media; use an analysis job with explicit consent")
        return self


class DraftFromAnalysisOut(BaseModel):
    job_id: str
    social_post_id: str
    status: str
    body: str
    requires_human_approval: bool = True
    analysis_result_hash: str


class AnalysisReviewRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    notes: str | None = Field(default=None, max_length=2_000)


class ProbeOut(BaseModel):
    status: str
    provider: str
    configured: bool | None = None
    verified: bool = False
    detail: str | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


def _redact_result_for_viewer(result: dict[str, Any] | None) -> dict[str, Any] | None:
    """Remove transcript/evidence text while retaining safe status metadata."""
    if not isinstance(result, dict):
        return result
    import copy

    redacted = copy.deepcopy(result)
    transcript = redacted.get("transcript")
    if isinstance(transcript, dict):
        if "text" in transcript:
            transcript["text"] = "[redacted for viewer]"
        segments = transcript.get("segments")
        if isinstance(segments, list):
            for segment in segments:
                if isinstance(segment, dict):
                    segment["text"] = "[redacted for viewer]"
                    segment["speaker"] = None
    translated = redacted.get("translated_transcript")
    if isinstance(translated, dict) and "text" in translated:
        translated["text"] = "[redacted for viewer]"
    evidence = redacted.get("evidence")
    if isinstance(evidence, list):
        for item in evidence:
            if isinstance(item, dict):
                item["text"] = None
                item["artifact_ref"] = None
    for collection_name in ("evidence_sources", "evidence_ledger"):
        collection = redacted.get(collection_name)
        if isinstance(collection, list):
            for index, item in enumerate(collection):
                if isinstance(item, dict):
                    item["text"] = None
                    item["content"] = None
                    item["artifact_ref"] = None
                elif isinstance(item, str):
                    collection[index] = "[redacted for viewer]"
    timeline = redacted.get("timeline")
    if isinstance(timeline, list):
        for item in timeline:
            if isinstance(item, dict):
                item["text"] = None
    redacted["privacy"] = {**(redacted.get("privacy") or {}), "viewer_redacted": True}
    return redacted


def _job_out(job: VideoAnalysisJob, *, role: str | None = None) -> VideoAnalysisJobOut:
    readiness = evaluate_analysis_readiness(job.result, job.options or {}) if job.result else None
    return VideoAnalysisJobOut.model_validate({
        "id": job.id,
        "idempotency_key": job.idempotency_key,
        "source_url": job.source_url,
        "mode": job.mode,
        "status": job.status,
        "allow_cloud_media": job.allow_cloud_media,
        "allow_transcript_egress": bool((job.options or {}).get("allow_transcript_egress", False)),
        "save_media": job.save_media,
        "options": {key: value for key, value in (job.options or {}).items() if not str(key).startswith("_")},
        "result": _redact_result_for_viewer(job.result) if role == "viewer" else job.result,
        "error_message": (
            sanitize_persisted_error_text(job.error_message, default_code="analysis_failed")
            if job.error_message
            else None
        ),
        "worker_id": job.worker_id,
        "attempt_count": job.attempt_count,
        "cost_usd": float(job.cost_usd or 0),
        "cleanup_status": job.cleanup_status,
        "human_review_status": job.human_review_status,
        "analysis_review_status": job.analysis_review_status,
        "analysis_reviewed_by": job.analysis_reviewed_by,
        "analysis_reviewed_at": job.analysis_reviewed_at,
        "analysis_result_hash": job.analysis_result_hash,
        "readiness": readiness,
        "created_by": job.created_by,
        "created_at": job.created_at,
        "started_at": job.started_at,
        "completed_at": job.completed_at,
        "updated_at": job.updated_at,
    })


def _job_summary(job: VideoAnalysisJob, *, role: str | None = None) -> VideoAnalysisJobOut:
    """Keep list responses small; the selected-job endpoint owns the result."""
    payload = _job_out(job, role=role).model_dump()
    payload["result"] = None
    return VideoAnalysisJobOut.model_validate(payload)


def _request_fingerprint(payload: VideoAnalysisJobCreate, tenant_id: str | None) -> str:
    encoded = json.dumps(
        {"tenant_id": tenant_id, "payload": payload.model_dump(mode="json")},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _read_idempotency_key(request: Request) -> str | None:
    value = (request.headers.get("Idempotency-Key") or "").strip()
    if not value:
        return None
    if len(value) > 128 or not re.fullmatch(r"[A-Za-z0-9._:-]+", value):
        raise HTTPException(status_code=400, detail="Idempotency-Key must be 1-128 ASCII letters, numbers, '.', '_', ':' or '-'")
    return value


async def _get_job(db: AsyncSession, job_id: str, user: Principal) -> VideoAnalysisJob | None:
    query = scoped_query(db, user, select(VideoAnalysisJob))
    query = query.where(VideoAnalysisJob.id == job_id)
    return (await db.execute(query)).scalar_one_or_none()


@video_analysis_router.get("/contract")
async def contract() -> dict[str, Any]:
    return {
        "contract_type": CONTRACT_TYPE,
        "schema_version": CONTRACT_VERSION,
        "source_of_truth": "contracts/social_video_analysis.schema.json",
        "public_only": True,
        "human_approval_required_before_publish": True,
    }


@video_analysis_router.post("/jobs", response_model=VideoAnalysisJobOut, status_code=202)
async def create_analysis_job(request: Request, db: DbSession, payload: VideoAnalysisJobCreate, user: EditorUser) -> VideoAnalysisJobOut:
    idempotency_key = _read_idempotency_key(request)
    fingerprint = _request_fingerprint(payload, user.tenant_id)
    if idempotency_key:
        existing_query = scoped_query(db, user, select(VideoAnalysisJob)).where(
            VideoAnalysisJob.idempotency_key == idempotency_key,
        )
        existing = (await db.execute(existing_query)).scalar_one_or_none()
        if existing is not None:
            existing_fingerprint = (existing.options or {}).get("_idempotency_fingerprint")
            if existing_fingerprint and existing_fingerprint != fingerprint:
                raise HTTPException(status_code=409, detail="Idempotency-Key was already used for a different analysis request")
            return _job_out(existing, role=user.role)
    options = payload.options.model_dump()
    if idempotency_key:
        options["_idempotency_fingerprint"] = fingerprint
    job = VideoAnalysisJob(
        source_url=payload.url,
        mode=payload.mode,
        allow_cloud_media=bool(options.get("allow_cloud_media", False)),
        save_media=bool(options.get("save_media", False)),
        options=options,
        idempotency_key=idempotency_key,
        tenant_id=user.tenant_id,
        status="queued",
        created_by=user.email,
    )
    scope_insert(user, job)
    db.add(job)
    try:
        await db.flush()
    except IntegrityError:
        # Two processes can pass the initial read concurrently. Resolve only
        # through the caller's tenant-scoped query; never return an ID-only
        # winner from another tenant.
        await db.rollback()
        if not idempotency_key:
            raise
        existing_query = scoped_query(db, user, select(VideoAnalysisJob)).where(
            VideoAnalysisJob.idempotency_key == idempotency_key,
        )
        existing = (await db.execute(existing_query)).scalar_one_or_none()
        if existing is None:
            raise HTTPException(status_code=409, detail="Idempotency-Key could not be resolved safely")
        existing_fingerprint = (existing.options or {}).get("_idempotency_fingerprint")
        if existing_fingerprint and existing_fingerprint != fingerprint:
            raise HTTPException(status_code=409, detail="Idempotency-Key was already used for a different analysis request")
        return _job_out(existing, role=user.role)
    # Commit the durable queue record before publishing to Celery. A worker
    # may consume the task immediately; it must never observe a job that is
    # still hidden inside this transaction.
    write_audit_log(
        db,
        tenant_id=user.tenant_id,
        entity_type="video_analysis",
        entity_id=str(job.id),
        action="create",
        from_status=None,
        to_status=job.status,
        actor_email=user.email,
        review_notes="video analysis job queued",
        entity=job,
    )
    await db.commit()
    await db.refresh(job)
    dispatched = False
    dispatch_error: str | None = None
    try:
        from backend.tasks.video_analysis_tasks import analyze_video_job

        analyze_video_job.delay(job_id=job.id, tenant_id=user.tenant_id)
        dispatched = True
    except Exception:
        # Queue diagnostics can contain broker DSNs or credentials. Persist and
        # return only a stable operator-facing category.
        dispatch_error = "broker_unavailable"
        # Durable queue record remains retryable; API availability must not
        # erase the user's request when Redis/Celery is temporarily down.
        job.error_message = sanitize_persisted_error_text(
            "broker unavailable",
            default_code="dispatch_failed",
        )
        await db.commit()
    await db.refresh(job)
    result = _job_out(job, role=user.role)
    result_payload = result.model_dump()
    result_payload["dispatch"] = {"dispatched": dispatched, **({"error": dispatch_error} if dispatch_error else {})}
    return VideoAnalysisJobOut.model_validate(result_payload)


@video_analysis_router.get("/jobs", response_model=dict)
async def list_analysis_jobs(
    db: DbSession,
    current_user: ViewerUser,
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    scoped = scoped_query(db, current_user, select(VideoAnalysisJob))
    if status:
        scoped = scoped.where(VideoAnalysisJob.status == status)
    total = await db.scalar(select(func.count()).select_from(scoped.subquery()))
    rows = (await db.execute(scoped.order_by(VideoAnalysisJob.created_at.desc()).limit(limit).offset(offset))).scalars().all()
    return {"total": int(total or 0), "items": [_job_summary(row, role=current_user.role) for row in rows]}


@video_analysis_router.get("/jobs/{job_id}", response_model=VideoAnalysisJobOut)
async def get_analysis_job(job_id: UUID, db: DbSession, current_user: ViewerUser) -> VideoAnalysisJobOut:
    job = await _get_job(db, str(job_id), current_user)
    if job is None:
        raise HTTPException(status_code=404, detail="Video analysis job not found")
    return _job_out(job, role=current_user.role)


@video_analysis_router.get("/jobs/{job_id}/timeline")
async def get_analysis_timeline(job_id: UUID, db: DbSession, current_user: ViewerUser) -> dict[str, Any]:
    job = await _get_job(db, str(job_id), current_user)
    if job is None:
        raise HTTPException(status_code=404, detail="Video analysis job not found")
    result = _redact_result_for_viewer(job.result) if current_user.role == "viewer" else (job.result or {})
    return {
        "job_id": job.id,
        "status": job.status,
        "timeline": result.get("timeline", []),
        "evidence": result.get("evidence", []),
        "limitations": result.get("limitations", []),
    }


@video_analysis_router.post("/jobs/{job_id}/retry", response_model=VideoAnalysisJobOut, status_code=202)
async def retry_analysis_job(job_id: UUID, db: DbSession, user: EditorUser) -> VideoAnalysisJobOut:
    job = await _get_job(db, str(job_id), user)
    if job is None:
        raise HTTPException(status_code=404, detail="Video analysis job not found")
    if job.status not in {"failed", "partial", "requires_user_action", "blocked_public_access"}:
        raise HTTPException(status_code=409, detail=f"Cannot retry job from '{job.status}'")
    previous_status = job.status
    job.status = "queued"
    job.error_message = None
    job.completed_at = None
    write_audit_log(
        db,
        tenant_id=user.tenant_id,
        entity_type="video_analysis",
        entity_id=str(job.id),
        action="retry",
        from_status=previous_status,
        to_status=job.status,
        actor_email=user.email,
        review_notes="video analysis retry queued",
        entity=job,
    )
    await db.commit()
    try:
        from backend.tasks.video_analysis_tasks import analyze_video_job

        analyze_video_job.delay(job_id=job.id, tenant_id=user.tenant_id)
    except Exception:
        # Keep queued state durable for a later operator retry.
        pass
    await db.refresh(job)
    return _job_out(job, role=user.role)


@video_analysis_router.post("/jobs/{job_id}/draft", response_model=DraftFromAnalysisOut, status_code=201)
async def create_draft_from_analysis(
    job_id: UUID,
    db: DbSession,
    payload: DraftFromAnalysisRequest,
    user: EditorUser,
) -> DraftFromAnalysisOut:
    job = await _get_job(db, str(job_id), user)
    if job is None:
        raise HTTPException(status_code=404, detail="Video analysis job not found")
    if job.status not in {"completed", "partial"} or not job.result:
        raise HTTPException(status_code=409, detail="Analysis result is not ready for drafting")
    try:
        validate_video_analysis_contract(job.result)
    except Exception:
        raise HTTPException(status_code=409, detail="Analysis result does not satisfy the evidence contract") from None
    analysis = job.result.get("analysis") or {}
    generated = payload.body or "\n".join(
        part for part in [analysis.get("hook"), analysis.get("summary"), analysis.get("call_to_action")] if isinstance(part, str) and part.strip()
    )
    if not generated.strip():
        raise HTTPException(status_code=409, detail="Analysis contains no text suitable for a draft")
    row = SocialPost(
        site=payload.site,
        channel=payload.channel,
        body=generated[:20_000],
        status="review",
        analysis_job_id=job.id,
        analysis_result_hash=result_hash(job.result),
        created_by=user.email,
    )
    scope_insert(user, row)
    job.analysis_review_status = "pending"
    job.analysis_reviewed_by = None
    job.analysis_reviewed_at = None
    db.add(row)
    await db.flush()
    from backend.api.social import _audit

    await _audit(
        db,
        entity_type="social_post",
        entity_id=row.id,
        action="create_from_video_analysis",
        from_status=None,
        to_status="review",
        actor_email=user.email,
        notes=f"source_analysis_job={job.id}",
        tenant_id=user.tenant_id,
    )
    await db.commit()
    return DraftFromAnalysisOut(
        job_id=job.id,
        social_post_id=row.id,
        status=row.status,
        body=row.body,
        analysis_result_hash=row.analysis_result_hash or "",
    )


@video_analysis_router.patch("/jobs/{job_id}/review", response_model=VideoAnalysisJobOut)
async def review_analysis(
    job_id: UUID,
    db: DbSession,
    payload: AnalysisReviewRequest,
    user: ApproverUser,
) -> VideoAnalysisJobOut:
    job = await _get_job(db, str(job_id), user)
    if job is None:
        raise HTTPException(status_code=404, detail="Video analysis job not found")
    if job.status not in {"completed", "partial"} or not job.result:
        raise HTTPException(status_code=409, detail="Analysis result is not ready for review")
    try:
        validate_video_analysis_contract(job.result)
    except Exception:
        raise HTTPException(status_code=409, detail="Analysis result does not satisfy the evidence contract") from None
    previous = job.analysis_review_status
    job.analysis_review_status = payload.decision
    job.analysis_reviewed_by = user.email
    job.analysis_reviewed_at = datetime.now(UTC)
    write_audit_log(
        db,
        tenant_id=user.tenant_id,
        entity_type="video_analysis",
        entity_id=job.id,
        action="review",
        from_status=previous,
        to_status=payload.decision,
        actor_email=user.email,
        review_notes=payload.notes,
        entity=job,
    )
    await db.commit()
    await db.refresh(job)
    return _job_out(job, role=user.role)


@video_analysis_router.post("/provider-probe", response_model=ProbeOut)
async def provider_probe(request: Request, db: DbSession, payload: ProviderProbeRequest, user: ApproverUser) -> ProbeOut:
    del request, db, user
    try:
        from backend.video_analysis.worker_client import probe_provider

        result = await probe_provider(payload.provider)
    except Exception:
        return ProbeOut(
            status="unavailable",
            provider=payload.provider,
            verified=False,
            detail="provider probe unavailable",
        )
    return ProbeOut.model_validate(result)


apply_limits(
    video_analysis_router,
    {
        "/jobs": LIMIT_WRITE_HEAVY,
        "/provider-probe": LIMIT_WRITE_LIGHT,
    },
)
