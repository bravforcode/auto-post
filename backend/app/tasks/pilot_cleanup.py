"""Retention cleanup for private YouTube pilot uploads.

There is intentionally no public API that invokes this task.  Celery beat is
the sole automated caller, and every delete is re-checked against the mounted
pilot asset allowlist immediately before unlinking a file.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy import select

from backend.app.audit import write_audit_log
from backend.app.config import get_settings
from backend.app.database import AsyncSessionLocal
from backend.app.notifications import send_alert_async
from backend.app.tasks.base import execute_managed_async_task
from backend.app.tasks.celery_app import celery_app
from backend.content_engine_service import (
    redact_exception_detail,
    sanitized_task_exception,
    sanitize_persisted_error,
)
from backend.app.tenant import resolve_maintenance_tenant_id
from backend.models.social import PilotUpload

logger = logging.getLogger(__name__)


async def cleanup_expired_pilot_uploads(
    now: datetime | None = None,
    *,
    tenant_id: str | None = None,
    system_maintenance: bool = False,
) -> int:
    """Delete expired remote private videos, local assets, and pilot rows.

    A remote/API failure leaves a ``cleanup_failed`` record behind for the next
    daily pass.  A 404 returned by :class:`YouTubeClient` counts as success,
    because the desired remote state (no video) has already been reached.
    """
    settings = get_settings()
    task_tenant_id = resolve_maintenance_tenant_id(
        tenant_id,
        system_maintenance=system_maintenance,
        default_tenant_id=settings.default_tenant_id,
    )
    if not settings.pilot_mode:
        logger.info("pilot_cleanup_skipped reason=pilot_mode_disabled")
        return 0

    from backend.app.pilot import allowed_asset_path, validate_pilot_configuration

    validate_pilot_configuration()
    cutoff = now or datetime.now(UTC)
    cleaned = 0
    async with AsyncSessionLocal() as session:
        query = select(PilotUpload).where(
            PilotUpload.expires_at <= cutoff,
            PilotUpload.status != "deleted",
            (
                PilotUpload.tenant_id.is_(None)
                if task_tenant_id is None
                else PilotUpload.tenant_id == task_tenant_id
            ),
        ).order_by(PilotUpload.expires_at)
        records = (await session.execute(query)).scalars().all()

        for record in records:
            record.status = "cleanup_pending"
            record.cleanup_started_at = cutoff
            await session.commit()
            try:
                if record.youtube_video_id:
                    from backend.app.integrations.youtube import YouTubeClient

                    await YouTubeClient().delete_video(record.youtube_video_id)
                asset = allowed_asset_path(record.source_asset, require_file=False)
                if asset.exists():
                    if not asset.is_file():
                        raise RuntimeError(f"pilot cleanup target is not a regular file: {asset}")
                    asset.unlink()

                record.status = "deleted"
                write_audit_log(
                    session,
                    tenant_id=record.tenant_id,
                    entity_type="pilot_upload",
                    entity_id=record.id,
                    action="cleanup_delete",
                    from_status="cleanup_pending",
                    to_status="deleted",
                    actor_email="celery:pilot_cleanup",
                    review_notes="retention cleanup completed",
                    entity=record,
                )
                # Keep only the non-content audit row after the 14-day window.
                await session.delete(record)
                await session.commit()
                cleaned += 1
                logger.info("pilot_cleanup_deleted record_id=%s", record.id)
            except Exception as exc:
                record.status = "cleanup_failed"
                record.error_message = sanitize_persisted_error(
                    exc,
                    default_code="cleanup_failed",
                )
                await session.commit()
                logger.error(
                    "pilot_cleanup_failed record_id=%s detail=%s",
                    record.id,
                    redact_exception_detail(exc),
                )
                await send_alert_async(
                    "pilot cleanup failed",
                    f"pilot_record_id={record.id} error={record.error_message}",
                )
    return cleaned


@celery_app.task(name="backend.app.tasks.pilot_cleanup.cleanup_expired_pilot_uploads")
def cleanup_expired_pilot_uploads_task(
    tenant_id: str | None = None,
    system_maintenance: bool = False,
) -> int:
    settings = get_settings()
    task_tenant_id = resolve_maintenance_tenant_id(
        tenant_id,
        system_maintenance=system_maintenance,
        default_tenant_id=settings.default_tenant_id,
    )
    try:
        return execute_managed_async_task(
            task_name="pilot_cleanup.cleanup_expired_pilot_uploads",
            queue="content",
            coroutine_factory=lambda: cleanup_expired_pilot_uploads(
                tenant_id=task_tenant_id,
            ),
        )
    except Exception as exc:
        logger.error(
            "pilot cleanup task failed category=%s",
            sanitize_persisted_error(exc, default_code="cleanup_failed"),
            exc_info=False,
        )
        raise sanitized_task_exception(exc, default_code="cleanup_failed") from None
