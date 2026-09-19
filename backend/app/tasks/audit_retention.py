"""Audit log retention — auto-archive rows older than AUDIT_RETENTION_DAYS.

approval_audit_log grows monotonically. Without a TTL, a busy deployment
accumulates thousands of rows per day. After 90 days the legal/operational
value of an "approver X approved article Y" record is negligible for
most use cases, so we delete (or, in the future, archive to cold storage).

This task is scheduled by Celery beat (see celery_app.py / beat_schedule
registration). The schedule is a Celery feature — no external cron
required.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete

from backend.app.config import settings
from backend.content_engine_service import safe_exception_summary, sanitized_task_exception
from backend.app.database import AsyncSessionLocal
from backend.app.metrics import metrics
from backend.app.tasks.celery_app import celery_app
from backend.models.social import ApprovalAuditLog

logger = logging.getLogger(__name__)


async def purge_audit_log_older_than(retention_days: int) -> int:
    """Delete audit log rows older than *retention_days*. Returns rows deleted.

    Called by the Celery beat schedule (default 03:00 UTC daily). The
    function is async and idempotent — safe to invoke manually for one-off
    cleanups via `python -c "from backend.app.tasks.audit_retention import
    purge_audit_log_older_than; asyncio.run(purge_audit_log_older_than(90))"`.
    """
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    async with AsyncSessionLocal() as session:
        stmt = delete(ApprovalAuditLog).where(ApprovalAuditLog.created_at < cutoff)
        result = await session.execute(stmt)
        await session.commit()
    deleted = int(result.rowcount or 0)
    if deleted:
        logger.info(
            "audit_retention: deleted %d rows older than %d days (cutoff=%s)",
            deleted, retention_days, cutoff.isoformat(),
        )
    else:
        logger.debug("audit_retention: no rows to delete (cutoff=%s)", cutoff.isoformat())
    metrics.publish_tasks_total.inc(
        task="audit_retention_purge", outcome="ok" if deleted else "noop"
    )
    return deleted


def get_default_retention_days() -> int:
    """Resolve the retention window from settings.

    Exposed as a function (not a constant) so the Celery beat schedule
    can pick it up dynamically when AUDIT_RETENTION_DAYS is changed
    without restarting the worker.
    """
    try:
        return int(getattr(settings, "audit_retention_days", 90))
    except (TypeError, ValueError):
        return 90


# Celery task wrapper — lets the beat schedule call this as a regular
# Celery task while the underlying logic stays an async coroutine that's
# also reusable from tests and ad-hoc scripts.
@celery_app.task(name="backend.app.tasks.audit_retention.purge_audit_log")
def purge_audit_log(retention_days: int | None = None) -> int:
    """Celery entry point. retention_days defaults to settings.audit_retention_days."""
    days = retention_days if retention_days is not None else get_default_retention_days()
    # `execute_managed_async_task` is the standard pattern in this codebase
    # for running an async coroutine under a Celery worker.
    from backend.app.tasks.base import execute_managed_async_task

    try:
        return execute_managed_async_task(
            task_name="audit_retention.purge_audit_log",
            queue="default",
            coroutine_factory=lambda: purge_audit_log_older_than(days),
        )
    except Exception as exc:
        logger.error(
            "audit retention task failed category=%s",
            safe_exception_summary(exc),
            exc_info=False,
        )
        raise sanitized_task_exception(exc) from None
