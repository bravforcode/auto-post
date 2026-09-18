"""Recover publish attempts abandoned by a lost worker process."""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, exists, not_, or_, select

from backend.app.audit import write_audit_log
from backend.app.config import get_settings
from backend.app.database import AsyncSessionLocal
from backend.app.metrics import metrics
from backend.app.tasks.base import execute_managed_async_task
from backend.app.tasks.celery_app import celery_app
from backend.app.tenant import resolve_maintenance_tenant_id
from backend.content_engine_service import sanitized_task_exception, safe_exception_summary
from backend.models.publish_attempt import PublishAttempt
from backend.models.social import ReelQueueItem, SocialPost
from backend.services.publish_attempts import (
    PUBLISH_ATTEMPT_LEASE_SECONDS,
    PUBLISH_DISPATCH_LEASE_SECONDS,
)


PUBLISH_RECONCILE_LIMIT = 100
logger = logging.getLogger(__name__)


async def reconcile_stale_publish_attempts(
    *,
    now: datetime | None = None,
    limit: int = PUBLISH_RECONCILE_LIMIT,
    tenant_id: str | None = None,
    system_maintenance: bool = False,
) -> int:
    """Close expired dispatch/running attempts and make entities retryable.

    The reconciler never claims that a provider side effect did not happen.
    Any durable receipt remains attached to the attempt; reels with a receipt
    are marked ``partial`` so the next run skips already-known provider IDs.
    """
    current = now or datetime.now(UTC)
    cutoff = current - timedelta(seconds=PUBLISH_ATTEMPT_LEASE_SECONDS)
    dispatch_cutoff = current - timedelta(seconds=PUBLISH_DISPATCH_LEASE_SECONDS)
    task_tenant_id = resolve_maintenance_tenant_id(
        tenant_id,
        system_maintenance=system_maintenance,
        default_tenant_id=get_settings().default_tenant_id,
    )
    async with AsyncSessionLocal() as db:
        query = (
            select(PublishAttempt)
            .where(
                or_(
                    and_(
                        PublishAttempt.status == "running",
                        or_(
                            and_(
                                PublishAttempt.lease_expires_at.is_not(None),
                                PublishAttempt.lease_expires_at <= current,
                            ),
                            and_(
                                PublishAttempt.lease_expires_at.is_(None),
                                or_(
                                    PublishAttempt.started_at.is_(None),
                                    PublishAttempt.started_at <= cutoff,
                                ),
                            ),
                        ),
                    ),
                    and_(
                        PublishAttempt.status == "dispatching",
                        or_(
                            and_(
                                PublishAttempt.lease_expires_at.is_not(None),
                                PublishAttempt.lease_expires_at <= current,
                            ),
                            and_(
                                PublishAttempt.lease_expires_at.is_(None),
                                PublishAttempt.created_at <= dispatch_cutoff,
                            ),
                        ),
                    ),
                ),
            )
            .order_by(PublishAttempt.updated_at.asc())
            .limit(max(1, min(500, int(limit))))
            .with_for_update(skip_locked=True)
        )
        if task_tenant_id is not None:
            query = query.where(
                or_(
                    and_(
                        PublishAttempt.entity_type == "social_post",
                        exists(
                            select(SocialPost.id).where(
                                SocialPost.id == PublishAttempt.entity_id,
                                SocialPost.tenant_id == task_tenant_id,
                            )
                        ),
                    ),
                    and_(
                        PublishAttempt.entity_type == "reel",
                        exists(
                            select(ReelQueueItem.id).where(
                                ReelQueueItem.id == PublishAttempt.entity_id,
                                ReelQueueItem.tenant_id == task_tenant_id,
                            )
                        ),
                    ),
                )
            )
        else:
            # Single-tenant mode keeps legacy orphan attempts recoverable, but
            # must not adopt a row already attached to a tenant namespace.
            query = query.where(
                not_(
                    or_(
                        and_(
                            PublishAttempt.entity_type == "social_post",
                            exists(
                                select(SocialPost.id).where(
                                    SocialPost.id == PublishAttempt.entity_id,
                                    SocialPost.tenant_id.is_not(None),
                                )
                            ),
                        ),
                        and_(
                            PublishAttempt.entity_type == "reel",
                            exists(
                                select(ReelQueueItem.id).where(
                                    ReelQueueItem.id == PublishAttempt.entity_id,
                                    ReelQueueItem.tenant_id.is_not(None),
                                )
                            ),
                        ),
                    )
                )
            )
        rows = (await db.execute(query)).scalars().all()
        recovered = 0
        for attempt in rows:
            previous_status = attempt.status
            attempt.status = "failed"
            attempt.error_code = (
                "DISPATCH_LEASE_EXPIRED"
                if previous_status == "dispatching"
                else "LEASE_EXPIRED"
            )
            attempt.error_message = (
                "publish dispatch lease expired; replay is required"
                if previous_status == "dispatching"
                else "publish worker lease expired; replay is required"
            )
            attempt.completed_at = current
            attempt.lease_expires_at = None
            attempt.updated_at = current

            entity = None
            entity_status = None
            if attempt.entity_type == "social_post":
                entity = (
                    await db.execute(
                        select(SocialPost).where(
                            SocialPost.id == attempt.entity_id,
                            (
                                SocialPost.tenant_id.is_(None)
                                if task_tenant_id is None
                                else SocialPost.tenant_id == task_tenant_id
                            ),
                        )
                    )
                ).scalar_one_or_none()
                if entity is not None and entity.status == "publishing":
                    entity.status = "published" if attempt.external_id else "failed"
                    entity.error_message = None if attempt.external_id else attempt.error_message
                    entity_status = entity.status
            elif attempt.entity_type == "reel":
                entity = (
                    await db.execute(
                        select(ReelQueueItem).where(
                            ReelQueueItem.id == attempt.entity_id,
                            (
                                ReelQueueItem.tenant_id.is_(None)
                                if task_tenant_id is None
                                else ReelQueueItem.tenant_id == task_tenant_id
                            ),
                        )
                    )
                ).scalar_one_or_none()
                if entity is not None and entity.status == "uploading":
                    entity.status = "partial" if attempt.external_id else "failed"
                    entity.error_message = attempt.error_message
                    entity_status = entity.status

            if entity is not None and entity_status is not None:
                write_audit_log(
                    db,
                    tenant_id=getattr(entity, "tenant_id", None),
                    entity_type=attempt.entity_type,
                    entity_id=attempt.entity_id,
                    action="publish_reconcile",
                    from_status=previous_status,
                    to_status=entity_status,
                    actor_email="system:publish_reconciler",
                    review_notes=attempt.error_message,
                    entity=entity,
                )
            recovered += 1
        await db.commit()
    metrics.publish_tasks_total.inc(
        task="publish_reconciliation",
        outcome="recovered" if recovered else "noop",
    )
    return recovered


@celery_app.task(
    name="backend.tasks.publish_reconciliation.reconcile_stale_publish_attempts",
)
def reconcile_stale_publish_attempts_task(
    limit: int = PUBLISH_RECONCILE_LIMIT,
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
            task_name="publish_reconciliation.reconcile_stale_publish_attempts",
            queue="default",
            coroutine_factory=lambda: reconcile_stale_publish_attempts(
                limit=limit,
                tenant_id=task_tenant_id,
            ),
        )
    except Exception as exc:
        logger.error(
            "publish reconciliation task failed category=%s",
            safe_exception_summary(exc, default_code="operation_failed"),
            exc_info=False,
        )
        raise sanitized_task_exception(exc) from None
