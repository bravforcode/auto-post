"""Celery tasks for durable social-video analysis and operational alerts."""
from __future__ import annotations

import logging
import os
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from backend.app.database import AsyncSessionLocal
from backend.app.config import get_settings
from backend.content_engine_service import (
    redact_exception_detail,
    sanitized_retry_exception,
    sanitized_task_exception,
    sanitize_persisted_error,
)
from backend.app.metrics import metrics
from backend.app.notifications import send_alert_async
from backend.app.tasks.base import execute_managed_async_task
from backend.app.tasks.celery_app import celery_app
from backend.app.tasks.queues import VIDEO_ANALYSIS_QUEUE
from backend.app.tenant import resolve_task_tenant_id
from backend.models.video_analysis import VideoAnalysisJob
from backend.video_analysis.runs import (
    LeaseLost,
    checkpoint_analysis_run,
    claim_analysis_job,
    complete_analysis_run,
    fail_analysis_run,
)
from backend.video_analysis.runtime_probe import (
    AnalysisBudgetExceeded,
    record_analysis_usage,
    release_analysis_budget,
    reserve_analysis_budget,
)
from backend.video_analysis.worker_client import WorkerUnavailable, run_analysis

logger = logging.getLogger(__name__)

MAX_AUTO_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 15


class RetryableAnalysisError(RuntimeError):
    """Transient worker failure that should be re-enqueued by Celery."""


def _retryable_worker_error(value: str) -> bool:
    text = value.lower()
    if any(marker in text for marker in ("authentication failed", "not configured", "http 400", "http 401", "http 403", "http 404")):
        return False
    return any(marker in text for marker in (
        "timed out",
        "timeout",
        "heartbeat",
        "connection",
        "request failed",
        "non-json",
        "http 408",
        "http 425",
        "http 429",
        "http 5",
    ))


def _is_timeout_error(value: str) -> bool:
    text = str(value).lower()
    return any(marker in text for marker in ("timed out", "timeout", "deadline exceeded"))


def _record_timeout_metric(value: str) -> None:
    if _is_timeout_error(value):
        metrics.video_analysis_timeouts_total.inc(
            stage="worker_request",
            provider="worker",
        )


def _error_text(exc: Exception, *, default_code: str = "analysis_failed") -> str:
    """Return only a stable persisted/task-result error category."""
    return sanitize_persisted_error(exc, default_code=default_code)


def _cleanup_status(result: dict[str, Any], save_media: bool) -> str:
    media = (result.get("provenance") or {}).get("media") or {}
    if save_media or media.get("retained"):
        return "not_applicable"
    if media.get("temporary") and media.get("cleanup_verified"):
        return "confirmed"
    if media.get("temporary"):
        return "failed"
    return "not_applicable"


async def _run_analysis(job_id: str, tenant_id: str | None = None) -> dict[str, Any]:
    """Run one job only with tenant context carried by the queue message.

    API caller paths serialize tenant_id with the job ID. This task still
    fails closed for older or manually-created queue messages that omit caller
    context. DEFAULT_TENANT_ID is reserved for explicit system maintenance
    tasks, never caller work.
    """
    task_tenant_id = resolve_task_tenant_id(tenant_id)
    claimed_by = f"control-plane:{os.getpid()}"
    lease = await claim_analysis_job(
        job_id,
        claimed_by,
        tenant_id=task_tenant_id,
    )
    if lease is None:
        async with AsyncSessionLocal() as db:
            job_query = select(VideoAnalysisJob).where(VideoAnalysisJob.id == job_id)
            if task_tenant_id is not None:
                job_query = job_query.where(VideoAnalysisJob.tenant_id == task_tenant_id)
            job = (await db.execute(job_query)).scalar_one_or_none()
            if job is None:
                raise ValueError(f"video analysis job {job_id} not found")
        return {"job_id": job_id, "status": "already_running"}

    async with AsyncSessionLocal() as db:
        job_query = select(VideoAnalysisJob).where(VideoAnalysisJob.id == job_id)
        if task_tenant_id is not None:
            job_query = job_query.where(VideoAnalysisJob.tenant_id == task_tenant_id)
        job = (await db.execute(job_query)).scalar_one()
        queued_query = select(func.count()).select_from(VideoAnalysisJob).where(
            VideoAnalysisJob.status == "queued"
        )
        if task_tenant_id is not None:
            queued_query = queued_query.where(VideoAnalysisJob.tenant_id == task_tenant_id)
        queued_depth = await db.scalar(queued_query)
        metrics.video_analysis_queue_depth.set(float(queued_depth or 0))

    async def close_failed(error_text: str, *, requeue: bool = False) -> str:
        try:
            return await fail_analysis_run(
                lease.run_id,
                error_text,
                lease_token=lease.lease_token,
                requeue=requeue,
                tenant_id=task_tenant_id,
            )
        except LeaseLost:
            logger.warning("video_analysis lease lost while closing job_id=%s", job_id)
            return "lease_lost"

    try:
        reserve_analysis_budget(job.options or {}, reservation_id=lease.run_id)
    except AnalysisBudgetExceeded as exc:
        error_text = sanitize_persisted_error(exc, default_code="ai_budget_exceeded")
        status = await close_failed(error_text)
        metrics.video_analysis_worker_errors_total.inc(reason="budget_exceeded")
        return {"job_id": job_id, "status": "requires_user_action" if status != "lease_lost" else status, "error": error_text}

    worker_started = time.perf_counter()
    worker_outcome = "error"
    try:
        await checkpoint_analysis_run(
            lease.run_id,
            "worker_request",
            lease_token=lease.lease_token,
            tenant_id=task_tenant_id,
        )
        result, worker_id = await run_analysis(job)
        if not isinstance(result, dict):
            raise WorkerUnavailable("video analysis worker returned invalid result")
        safe_usage = record_analysis_usage(result.get("usage"))
        result["usage"] = safe_usage
        if safe_usage["budget_status"] == "exceeded":
            limitations = result.setdefault("limitations", [])
            if isinstance(limitations, list):
                limitations.append("analysis usage exceeded a configured hard budget")
            result["status"] = "partial"
        worker_outcome = "ok"
    except WorkerUnavailable as exc:
        diagnostic = redact_exception_detail(exc)
        _record_timeout_metric(diagnostic)
        retryable = _retryable_worker_error(diagnostic) and lease.attempt < MAX_AUTO_ATTEMPTS
        error_text = _error_text(exc)
        status = await close_failed(
            error_text,
            requeue=retryable,
        )
        if retryable and status == "queued":
            metrics.video_analysis_worker_errors_total.inc(reason="retry_scheduled")
            metrics.video_analysis_retries_total.inc(reason="transient_worker_failure")
            raise RetryableAnalysisError(error_text) from None
        terminal = "requires_user_action" if "not configured" in diagnostic.lower() else "failed"
        metrics.video_analysis_worker_errors_total.inc(reason=terminal)
        await send_alert_async(
            "video analysis worker unavailable",
            f"job_id={job_id}\nstatus={terminal}\nerror={error_text}",
        )
        return {"job_id": job_id, "status": terminal, "error": error_text}
    except Exception as exc:
        diagnostic = redact_exception_detail(exc)
        error_text = _error_text(exc)
        _record_timeout_metric(diagnostic)
        status = await close_failed(error_text)
        if status == "lease_lost":
            return {"job_id": job_id, "status": status}
        metrics.video_analysis_worker_errors_total.inc(reason="unexpected")
        logger.error(
            "video_analysis job failed job_id=%s detail=%s",
            job_id,
            diagnostic,
        )
        return {"job_id": job_id, "status": "failed", "error": error_text}
    finally:
        release_analysis_budget(lease.run_id)
        metrics.video_analysis_stage_duration_seconds.observe(
            time.perf_counter() - worker_started,
            stage="worker_request",
            outcome=worker_outcome,
        )

    try:
        await complete_analysis_run(
            lease.run_id,
            result,
            lease_token=lease.lease_token,
            tenant_id=task_tenant_id,
        )
    except LeaseLost:
        logger.warning("video_analysis lease lost before completion job_id=%s", job_id)
        return {"job_id": job_id, "status": "lease_lost"}
    except Exception as exc:
        diagnostic = redact_exception_detail(exc)
        error_text = _error_text(exc, default_code="invalid_analysis_result")
        status = await close_failed(error_text)
        if status == "lease_lost":
            return {"job_id": job_id, "status": status}
        metrics.video_analysis_worker_errors_total.inc(reason="result_validation")
        logger.error(
            "video_analysis result failed validation job_id=%s detail=%s",
            job_id,
            diagnostic,
        )
        return {"job_id": job_id, "status": "failed", "error": error_text}

    async with AsyncSessionLocal() as db:
        job_query = select(VideoAnalysisJob).where(VideoAnalysisJob.id == job_id)
        if task_tenant_id is not None:
            job_query = job_query.where(VideoAnalysisJob.tenant_id == task_tenant_id)
        job = (await db.execute(job_query)).scalar_one()
        job.worker_id = worker_id
        # Provider usage is intentionally not estimated here. A zero value
        # means no verified billing receipt was returned by the worker.
        usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
        if usage.get("billing_status") == "unmetered":
            metrics.video_analysis_unmetered_total.inc(provider=str(usage.get("provider") or "unknown")[:32])
        for stage in ("frames", "ocr", "transcript", "vision"):
            coverage = (result.get("coverage") or {}).get(stage)
            if not isinstance(coverage, dict):
                nested = result.get("visual_analysis") if stage in {"frames", "ocr", "vision"} else result.get("transcript")
                coverage = nested.get("coverage") if isinstance(nested, dict) else None
            outcome = "missing"
            if isinstance(coverage, dict):
                outcome = "complete" if coverage.get("complete") is True else "incomplete"
            metrics.video_analysis_coverage_total.inc(stage=stage, outcome=outcome)
        verified_cost = usage.get("cost_usd")
        if (
            isinstance(verified_cost, (int, float))
            and verified_cost >= 0
            and usage.get("cost_usd_verified") is True
        ):
            job.cost_usd = Decimal(str(verified_cost))
        metrics.video_analysis_jobs_total.inc(status=job.status)
        cap = float(getattr(get_settings(), "ai_daily_cap_usd", 5.0))
        if float(job.cost_usd or 0) >= cap * 0.8 and cap > 0:
            metrics.video_analysis_cost_alerts_total.inc(reason="threshold")
            await send_alert_async(
                "video analysis cost threshold reached",
                f"job_id={job.id}\ncost_usd={job.cost_usd}\ncap_usd={cap}",
            )
        if job.cleanup_status == "failed":
            metrics.video_analysis_cleanup_alerts_total.inc(reason="job_completion")
            await send_alert_async(
                "video analysis cleanup not confirmed",
                f"job_id={job.id}\ncleanup_status={job.cleanup_status}",
            )
        await db.commit()
        return {"job_id": job.id, "status": job.status, "worker_id": worker_id}


@celery_app.task(
    bind=True,
    name="backend.tasks.video_analysis_tasks.analyze_video_job",
    queue=VIDEO_ANALYSIS_QUEUE,
    acks_late=True,
    reject_on_worker_lost=True,
    max_retries=MAX_AUTO_ATTEMPTS - 1,
)
def analyze_video_job(self, job_id: str, tenant_id: str | None = None) -> dict[str, Any]:
    try:
        return execute_managed_async_task(
            task_name="video_analysis.analyze_video_job",
            queue=VIDEO_ANALYSIS_QUEUE,
            coroutine_factory=lambda: _run_analysis(job_id, tenant_id=tenant_id),
        )
    except RetryableAnalysisError as exc:
        retry_number = int(getattr(self.request, "retries", 0) or 0)
        countdown = min(120, RETRY_BACKOFF_SECONDS * (2 ** retry_number))
        raise self.retry(
            exc=sanitized_retry_exception(exc, default_code="analysis_failed"),
            countdown=countdown,
        ) from None
    except Exception as exc:
        raise sanitized_task_exception(exc, default_code="analysis_failed") from None


async def _alert_stale_cleanup() -> int:
    from backend.app.config import get_settings

    hours = int(getattr(get_settings(), "video_analysis_cleanup_alert_hours", 2) or 2)
    # This is an explicit system task, so its configured default tenant is
    # intentional; caller-queued analysis never uses this fallback.
    tenant_id = resolve_task_tenant_id(
        default_tenant_id=getattr(get_settings(), "default_tenant_id", ""),
    )
    cutoff = datetime.now(UTC) - timedelta(hours=max(1, hours))
    async with AsyncSessionLocal() as db:
        cleanup_query = select(VideoAnalysisJob).where(
            VideoAnalysisJob.cleanup_status.in_(["pending", "failed"]),
            VideoAnalysisJob.updated_at < cutoff,
        )
        if tenant_id is not None:
            cleanup_query = cleanup_query.where(VideoAnalysisJob.tenant_id == tenant_id)
        rows = (await db.execute(cleanup_query.limit(100))).scalars().all()
        for job in rows:
            metrics.video_analysis_cleanup_alerts_total.inc(reason="stale")
            await send_alert_async(
                "stale video analysis cleanup",
                f"job_id={job.id}\nstatus={job.status}\ncleanup_status={job.cleanup_status}",
            )
        return len(rows)


@celery_app.task(name="backend.tasks.video_analysis_tasks.alert_stale_cleanup")
def alert_stale_cleanup() -> int:
    try:
        return execute_managed_async_task(
            task_name="video_analysis.alert_stale_cleanup",
            queue=VIDEO_ANALYSIS_QUEUE,
            coroutine_factory=_alert_stale_cleanup,
        )
    except Exception as exc:
        logger.error(
            "video_analysis stale-cleanup task failed category=%s",
            _error_text(exc, default_code="analysis_failed"),
            exc_info=False,
        )
        raise sanitized_task_exception(exc, default_code="analysis_failed") from None
