"""Celery application — standalone build (spec §1 Queue: Redis shared)."""
from celery import Celery
from celery.schedules import crontab

from backend.app.auth import validate_security_startup
from backend.app.config import get_settings, settings
from backend.app.tasks.queues import DEFAULT_QUEUE, VIDEO_ANALYSIS_QUEUE


def validate_celery_startup() -> None:
    """Fail before worker/beat/scheduler work on unsafe runtime settings."""
    validate_security_startup(get_settings())


# ``celery -A ... worker`` and ``celery -A ... beat`` both import this module
# before accepting work, so one guard covers every Celery entrypoint.
validate_celery_startup()

celery_app = Celery(
    "auto_post",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=[
        "backend.tasks.content_engine_tasks",
        "backend.app.tasks.audit_retention",
        "backend.app.tasks.pilot_cleanup",
        "backend.tasks.video_analysis_tasks",
        "backend.tasks.publish_reconciliation",
    ],
)

celery_app.conf.update(
    task_default_queue=DEFAULT_QUEUE,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="Asia/Bangkok",
    enable_utc=True,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    task_routes={
        "backend.tasks.video_analysis_tasks.*": {"queue": VIDEO_ANALYSIS_QUEUE},
    },
)

# --- Beat schedule (only honoured by a beat-enabled worker) -----------------
# Audit log retention runs once a day at 03:00 Bangkok time. Tweak
# AUDIT_RETENTION_DAYS in settings to extend or shorten the window.
celery_app.conf.beat_schedule = {
    "audit-retention-daily": {
        "task": "backend.app.tasks.audit_retention.purge_audit_log",
        "schedule": crontab(hour=3, minute=0),
        "kwargs": {"retention_days": 90},  # overridden by env if set
    },
    "pilot-retention-cleanup-daily": {
        "task": "backend.app.tasks.pilot_cleanup.cleanup_expired_pilot_uploads",
        "schedule": crontab(hour=3, minute=20),
        "kwargs": {"system_maintenance": True},
    },
    "video-analysis-cleanup-alert-hourly": {
        "task": "backend.tasks.video_analysis_tasks.alert_stale_cleanup",
        "schedule": crontab(minute=15),
    },
    "publish-attempt-reconciliation-every-five-minutes": {
        "task": "backend.tasks.publish_reconciliation.reconcile_stale_publish_attempts",
        "schedule": crontab(minute="*/5"),
        "kwargs": {"system_maintenance": True},
    },
}
