"""Managed async task runner — contract (audit: content_engine_tasks.py:255-259,275-279,291-294):
    execute_managed_async_task(task_name=str, queue=str, coroutine_factory=lambda) -> dict
Called from SYNC celery task bodies; must run the coroutine to completion and
return its result as the task result.
"""
import asyncio
import logging
import time

from backend.content_engine_service import safe_exception_summary, sanitized_task_exception

logger = logging.getLogger(__name__)


def execute_managed_async_task(
    task_name: str,
    queue: str = "",  # noqa: ARG001 - kept for call-site compatibility
    coroutine_factory=None,
) -> dict:
    if coroutine_factory is None:
        raise ValueError("coroutine_factory is required")
    started = time.monotonic()
    try:
        result = asyncio.run(coroutine_factory())
        logger.info(
            "managed_task %s ok in %.2fs", task_name, time.monotonic() - started
        )
        return result
    except Exception as exc:
        logger.error(
            "managed_task %s failed category=%s",
            task_name,
            safe_exception_summary(exc),
            exc_info=False,
        )
        raise sanitized_task_exception(exc) from None
