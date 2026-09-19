"""Race-safe claim, checkpoint, and completion helpers for analysis runs."""
from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.audit import write_audit_log
from backend.app.database import AsyncSessionLocal
from backend.content_engine_service import (
    sanitize_persisted_error,
    sanitize_persisted_error_text,
    sanitize_persisted_payload,
)
from backend.models.video_analysis import VideoAnalysisJob
from backend.models.video_analysis_run import VideoAnalysisRun
from backend.app.tenant import require_task_tenant
from backend.video_analysis.schemas import validate_video_analysis_contract


class LeaseLost(RuntimeError):
    """The caller no longer owns the run lease."""


@dataclass(frozen=True)
class AnalysisLease:
    job_id: str
    run_id: str
    attempt: int
    lease_token: str
    claimed_by: str
    lease_expires_at: datetime
    input_sha256: str
    tenant_id: str | None


def _canonical_hash(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def analysis_input_hash(job: VideoAnalysisJob) -> str:
    options = {
        key: value
        for key, value in (job.options or {}).items()
        if not str(key).startswith("_")
    }
    return _canonical_hash({
        # The same input is intentionally distinct across tenants.  This keeps
        # telemetry/result identity from merging when tenant-scoped jobs reuse
        # an idempotency key or source URL.
        "tenant_id": getattr(job, "tenant_id", None),
        "source_url": job.source_url,
        "mode": job.mode,
        "options": options,
        "allow_cloud_media": bool(job.allow_cloud_media),
        "save_media": bool(job.save_media),
    })


async def get_analysis_run(
    run_id: str,
    *,
    tenant_id: str | None = None,
    db: AsyncSession | None = None,
) -> VideoAnalysisRun | None:
    """Read a run through its tenant-bearing parent job.

    ``VideoAnalysisRun`` deliberately has no duplicate tenant column.  Its
    parent ``VideoAnalysisJob`` is the ownership invariant, so every read
    binds the run ID to that parent's tenant before returning it.  In
    single-tenant mode ``tenant_id`` may remain ``None`` for legacy callers.
    """
    expected_tenant = require_task_tenant(tenant_id)

    async def operation(session: AsyncSession) -> VideoAnalysisRun | None:
        query = select(VideoAnalysisRun).where(VideoAnalysisRun.run_id == str(run_id))
        if expected_tenant is not None:
            query = query.where(
                VideoAnalysisRun.job_id.in_(
                    select(VideoAnalysisJob.id).where(
                        VideoAnalysisJob.tenant_id == expected_tenant
                    )
                )
            )
        return (await session.execute(query)).scalar_one_or_none()

    if db is not None:
        return await operation(db)
    async with AsyncSessionLocal() as session:
        return await operation(session)


def analysis_result_hash(result: dict[str, Any]) -> str:
    return _canonical_hash(result)


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


async def _claim(
    db: AsyncSession,
    job_id: str,
    worker_id: str,
    lease_seconds: int,
    tenant_id: str | None,
) -> AnalysisLease | None:
    tenant_id = require_task_tenant(tenant_id)
    now = datetime.now(UTC)
    expires = now + timedelta(seconds=max(30, min(3_600, int(lease_seconds))))
    claimable = or_(
        VideoAnalysisJob.status == "queued",
        and_(
            VideoAnalysisJob.status == "running",
            VideoAnalysisJob.lease_expires_at.is_not(None),
            VideoAnalysisJob.lease_expires_at < now,
        ),
    )
    claim_query = (
        update(VideoAnalysisJob)
        .where(VideoAnalysisJob.id == job_id, claimable)
        .values(
                status="running",
                started_at=now,
                completed_at=None,
                error_message=None,
                cleanup_status="pending",
                attempt_count=func.coalesce(VideoAnalysisJob.attempt_count, 0) + 1,
                worker_id=worker_id,
            )
    )
    if tenant_id is not None:
        claim_query = claim_query.where(VideoAnalysisJob.tenant_id == tenant_id)
    changed = await db.execute(claim_query)
    if changed.rowcount != 1:
        await db.rollback()
        return None
    job_query = select(VideoAnalysisJob).where(VideoAnalysisJob.id == job_id)
    if tenant_id is not None:
        job_query = job_query.where(VideoAnalysisJob.tenant_id == tenant_id)
    job = (await db.execute(job_query)).scalar_one()
    old_run_id = job.active_run_id
    if old_run_id:
        old_run_query = select(VideoAnalysisRun).where(
            VideoAnalysisRun.run_id == old_run_id,
            VideoAnalysisRun.job_id == job.id,
        )
        old_run = (await db.execute(old_run_query)).scalar_one_or_none()
        if old_run is not None and old_run.stage_status in {"pending", "running"}:
            old_run.stage_status = "expired"
            old_run.stage = "lease"
            old_run.updated_at = now
    attempt = int(job.attempt_count or 1)
    token = secrets.token_urlsafe(48)
    input_hash = analysis_input_hash(job)
    run_id = str(uuid.uuid4())
    run = VideoAnalysisRun(
        run_id=run_id,
        job_id=job.id,
        attempt=attempt,
        lease_token=token,
        claimed_by=worker_id,
        lease_expires_at=expires,
        stage="worker",
        stage_status="running",
        input_sha256=input_hash,
        started_at=now,
    )
    db.add(run)
    job.active_run_id = run.run_id
    job.lease_token = token
    job.lease_expires_at = expires
    job.input_sha256 = input_hash
    write_audit_log(
        db,
        tenant_id=tenant_id,
        entity_type="video_analysis",
        entity_id=str(job.id),
        action="claim",
        from_status=None,
        to_status=job.status,
        actor_email=f"worker:{worker_id}",
        review_notes="video analysis run claimed",
        entity=job,
    )
    await db.commit()
    return AnalysisLease(
        job_id=job.id,
        run_id=run.run_id,
        attempt=attempt,
        lease_token=token,
        claimed_by=worker_id,
        lease_expires_at=expires,
        input_sha256=input_hash,
        tenant_id=tenant_id,
    )


async def claim_analysis_job(
    job_id: str,
    worker_id: str,
    *,
    db: AsyncSession | None = None,
    lease_seconds: int = 900,
    tenant_id: str | None = None,
) -> AnalysisLease | None:
    if db is not None:
        return await _claim(db, job_id, worker_id, lease_seconds, tenant_id)
    async with AsyncSessionLocal() as session:
        return await _claim(session, job_id, worker_id, lease_seconds, tenant_id)


async def checkpoint_analysis_run(
    run_id: str,
    stage: str,
    *,
    lease_token: str,
    db: AsyncSession | None = None,
    tenant_id: str | None = None,
) -> None:
    tenant_id = require_task_tenant(tenant_id)

    async def operation(session: AsyncSession) -> None:
        now = datetime.now(UTC)
        checkpoint_query = (
            update(VideoAnalysisRun)
            .where(
                    VideoAnalysisRun.run_id == run_id,
                    VideoAnalysisRun.lease_token == lease_token,
                    VideoAnalysisRun.stage_status == "running",
                    VideoAnalysisRun.lease_expires_at >= now,
                )
            .values(stage=stage, updated_at=now)
        )
        if tenant_id is not None:
            checkpoint_query = checkpoint_query.where(
                VideoAnalysisRun.job_id.in_(
                    select(VideoAnalysisJob.id).where(
                        VideoAnalysisJob.tenant_id == tenant_id
                    )
                )
            )
        changed = await session.execute(checkpoint_query)
        if changed.rowcount != 1:
            await session.rollback()
            raise LeaseLost(f"analysis run lease lost: {run_id}")
        await session.commit()

    if db is not None:
        await operation(db)
    else:
        async with AsyncSessionLocal() as session:
            await operation(session)


def _cleanup_status(result: dict[str, Any], save_media: bool) -> str:
    media = (result.get("provenance") or {}).get("media") or {}
    if save_media or media.get("retained"):
        return "not_applicable"
    if media.get("temporary") and media.get("cleanup_verified"):
        return "confirmed"
    if media.get("temporary"):
        return "failed"
    return "not_applicable"


async def _complete(
    db: AsyncSession,
    run_id: str,
    result: dict[str, Any],
    lease_token: str,
    tenant_id: str | None,
) -> VideoAnalysisRun:
    tenant_id = require_task_tenant(tenant_id)
    try:
        validate_video_analysis_contract(result)
    except Exception as exc:
        raise ValueError(
            sanitize_persisted_error(exc, default_code="invalid_analysis_result")
        ) from None
    stored_result = dict(result)
    if "error" in stored_result:
        stored_result["error"] = sanitize_persisted_error_text(
            stored_result.get("error"),
            default_code="analysis_failed",
        )
    if isinstance(stored_result.get("telemetry"), dict):
        stored_result["telemetry"] = sanitize_persisted_payload(stored_result["telemetry"])
    result_hash = analysis_result_hash(stored_result)
    run_query = select(VideoAnalysisRun).where(VideoAnalysisRun.run_id == run_id)
    if tenant_id is not None:
        run_query = run_query.where(
            VideoAnalysisRun.job_id.in_(
                select(VideoAnalysisJob.id).where(VideoAnalysisJob.tenant_id == tenant_id)
            )
        )
    run = (await db.execute(run_query)).scalar_one_or_none()
    if run is None or run.lease_token != lease_token:
        raise LeaseLost(f"analysis run lease lost: {run_id}")
    if run.stage_status == "completed":
        if run.result_sha256 == result_hash:
            return run
        raise LeaseLost(f"analysis run already completed with a different result: {run_id}")
    now = datetime.now(UTC)
    if _as_utc(run.lease_expires_at) < now or run.stage_status != "running":
        raise LeaseLost(f"analysis run lease lost: {run_id}")
    job_query = select(VideoAnalysisJob).where(VideoAnalysisJob.id == run.job_id)
    if tenant_id is not None:
        job_query = job_query.where(VideoAnalysisJob.tenant_id == tenant_id)
    job = (await db.execute(job_query)).scalar_one()
    if job.active_run_id != run.run_id or job.lease_token != lease_token:
        raise LeaseLost(f"analysis job lease lost: {run.job_id}")
    previous_status = job.status
    worker_status = result.get("status")
    job.status = worker_status if worker_status in {
        "completed", "partial", "failed", "blocked_public_access", "requires_user_action",
    } else "partial"
    job.result = stored_result
    job.analysis_result_hash = result_hash
    job.error_message = (
        sanitize_persisted_error_text(
            result.get("error") or f"worker returned status={job.status}",
            default_code="analysis_failed",
        )
        if job.status in {"failed", "blocked_public_access", "requires_user_action"}
        else None
    )
    job.cleanup_status = _cleanup_status(result, bool(job.save_media))
    job.completed_at = now
    job.active_run_id = None
    job.lease_token = None
    job.lease_expires_at = None
    run.stage = "finalize"
    run.stage_status = "completed"
    run.result_sha256 = result_hash
    run.usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
    run.telemetry = (
        sanitize_persisted_payload(stored_result.get("telemetry"))
        if isinstance(stored_result.get("telemetry"), dict)
        else {}
    )
    run.completed_at = now
    run.updated_at = now
    write_audit_log(
        db,
        tenant_id=tenant_id,
        entity_type="video_analysis",
        entity_id=str(job.id),
        action="complete",
        from_status=previous_status,
        to_status=job.status,
        actor_email="worker:analysis",
        review_notes=job.error_message,
        entity=job,
    )
    await db.commit()
    return run


async def complete_analysis_run(
    run_id: str,
    result: dict[str, Any],
    *,
    lease_token: str,
    db: AsyncSession | None = None,
    tenant_id: str | None = None,
) -> VideoAnalysisRun:
    if db is not None:
        return await _complete(db, run_id, result, lease_token, tenant_id)
    async with AsyncSessionLocal() as session:
        return await _complete(session, run_id, result, lease_token, tenant_id)


async def fail_analysis_run(
    run_id: str,
    error: str,
    *,
    lease_token: str,
    requeue: bool = False,
    db: AsyncSession | None = None,
    tenant_id: str | None = None,
) -> str:
    """Close a leased attempt without allowing it to overwrite a newer run."""
    tenant_id = require_task_tenant(tenant_id)

    async def operation(session: AsyncSession) -> str:
        now = datetime.now(UTC)
        run_query = select(VideoAnalysisRun).where(VideoAnalysisRun.run_id == run_id)
        if tenant_id is not None:
            run_query = run_query.where(
                VideoAnalysisRun.job_id.in_(
                    select(VideoAnalysisJob.id).where(
                        VideoAnalysisJob.tenant_id == tenant_id
                    )
                )
            )
        run = (await session.execute(run_query)).scalar_one_or_none()
        if run is None or run.lease_token != lease_token:
            raise LeaseLost(f"analysis run lease lost: {run_id}")
        job_query = select(VideoAnalysisJob).where(VideoAnalysisJob.id == run.job_id)
        if tenant_id is not None:
            job_query = job_query.where(VideoAnalysisJob.tenant_id == tenant_id)
        job = (await session.execute(job_query)).scalar_one()
        if job.active_run_id != run_id or job.lease_token != lease_token:
            raise LeaseLost(f"analysis job lease lost: {job.id}")
        previous_status = job.status
        terminal_status = "queued" if requeue else "failed"
        run.stage = "error"
        run.stage_status = "failed" if not requeue else "expired"
        safe_error = sanitize_persisted_error_text(error, default_code="analysis_failed")
        run.telemetry = {"error": safe_error}
        run.completed_at = now
        run.updated_at = now
        job.status = terminal_status
        job.error_message = safe_error
        job.completed_at = None if requeue else now
        job.cleanup_status = "not_started" if requeue else "not_applicable"
        job.active_run_id = None
        job.lease_token = None
        job.lease_expires_at = None
        job.worker_id = None
        write_audit_log(
            session,
            tenant_id=tenant_id,
            entity_type="video_analysis",
            entity_id=str(job.id),
            action="fail",
            from_status=previous_status,
            to_status=terminal_status,
            actor_email="worker:analysis",
            review_notes=safe_error,
            entity=job,
        )
        await session.commit()
        return terminal_status

    if db is not None:
        return await operation(db)
    async with AsyncSessionLocal() as session:
        return await operation(session)
