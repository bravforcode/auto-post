"""Celery application — standalone build (spec §1 Queue: Redis shared)."""
from celery import Celery

from backend.app.config import settings
from backend.app.tasks.queues import DEFAULT_QUEUE

celery_app = Celery(
    "auto_post",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["backend.tasks.content_engine_tasks"],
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
)
