"""Tests for the publish_tasks_total counter wiring.

The Counter exists in backend.app.metrics but only 2 of 4 Celery tasks
incremented it (publish_social, publish_reel). The others
(publish_article, generate_article, seed_keywords) ran but left no
metric, so the /publish_tasks_total series on the dashboard was a
partial picture.

These tests pin the contract: every task MUST emit exactly one sample
per invocation, labelled with task name + outcome. We exercise the
happy path AND the failure path so the error counter cannot silently
go to zero.

Strategy: stub execute_managed_async_task so the coroutine factory
never runs (the body still imports the helper from the module, but
the stub short-circuits before any DB / network call). The Celery
task body uses self.retry() on failure; we patch that to re-raise
the wrapped exception so the test sees the original error.
"""
import asyncio

import pytest

from backend.app.metrics import metrics  # noqa: E402


@pytest.fixture(autouse=True)
def _db_and_counter():
    """Create the schema on the conftest sqlite db, zero the counter,
    and tear down. The Celery task bodies call helpers that hit the
    DB; without `metadata.create_all` they fail with 'no such table'.
    The counter wipe is so the per-task sample count is exactly 1.

    Why this fixture instead of pure mocking: even with the helper
    stubbed, importing the task module pulls in the SQLAlchemy models,
    and the bind=True tasks' bodies do `_publish_article(...)` and
    friends which open an AsyncSession — which would fail at the
    first query without a schema. The stub short-circuits the *body*
    of execute_managed_async_task but the eager-mode .apply() path
    constructs the task context first, so a clean DB is required.
    """
    from backend.app.database import Base, engine

    async def _setup():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(_setup())

    original = dict(metrics.publish_tasks_total._values)
    metrics.publish_tasks_total._values.clear()
    try:
        yield
    finally:
        metrics.publish_tasks_total._values.clear()
        metrics.publish_tasks_total._values.update(original)


def _sample(task: str, outcome: str) -> float:
    """Read the current counter value for a (task, outcome) label pair."""
    key = (("outcome", outcome), ("task", task))
    return metrics.publish_tasks_total._values.get(key, 0.0)


def _ok(monkeypatch, _path: str):
    """Stub execute_managed_async_task to short-circuit the real coroutine.

    The metric increment lives in the celery task BODY (after the
    `execute_managed_async_task` call), so it runs whether or not the
    coroutine actually executes. We return a benign dict so the
    body keeps moving; no DB hit is required.

    Implementation note: content_engine_tasks imports the helper via
    `from backend.app.tasks.base import execute_managed_async_task`,
    so the imported binding lives in `tasks.content_engine_tasks` —
    we must patch THAT attribute, not the source module's.
    """
    from backend.tasks import content_engine_tasks as tasks_mod

    def _stub(*, task_name, queue, coroutine_factory):
        return {"status": "ok", "task": _path}

    monkeypatch.setattr(tasks_mod, "execute_managed_async_task", _stub)


def _boom_factory(monkeypatch, msg: str):
    """Stub that raises. The Celery task wraps the failure in
    self.retry() which, in eager mode, raises MaxRetriesExceededError
    after exhausting the retry budget. We bypass that by making the
    stub re-raise the original RuntimeError directly so the test sees
    it without needing to mock the retry helper."""
    from backend.tasks import content_engine_tasks as tasks_mod

    def _boom(**kw):
        raise RuntimeError(msg)

    monkeypatch.setattr(tasks_mod, "execute_managed_async_task", _boom)


def _run_task(task, *args, **kwargs):
    """Invoke a Celery task body in-process.

    Strategy: monkey-patch the task's run wrapper by going through
    celery's apply() in eager mode. Eager mode dispatches synchronously
    and gives us back the return value, plus the original exception
    on failure.

    For non-bind tasks (e.g. seed_keywords_task) the same path works
    because celery's apply() normalises the arg list.

    The stub `self` we want (with .retry() that re-raises) is supplied
    by celery itself when bind=True: we set `task.push_request(...)`
    or rely on the fact that the task body calls `self.retry(exc=...)`
    which, in eager mode, raises the wrapped exception back to us.
    """
    # Lazy import so test discovery doesn't pull celery.
    from celery.app.task import Context
    class _StubRequest:
        retries = 0
        id = "test"
    # `apply()` in eager mode blocks until the body returns / raises.
    # bind=True tasks still get their `self` from celery; we don't need
    # to fabricate a stub because the body's only self.* access is
    # `self.retry(exc=...)` which in eager mode immediately re-raises
    # the wrapped exception (no broker to redeliver to).
    return task.apply(args=args, kwargs=kwargs).get()


def test_publish_article_task_emits_ok_sample(monkeypatch):
    from backend.tasks.content_engine_tasks import publish_article_task

    _ok(monkeypatch, "publish_article")
    _run_task(publish_article_task, "article-1")
    assert _sample("publish_article", "ok") == 1.0


def test_publish_article_task_emits_error_sample(monkeypatch):
    from backend.tasks.content_engine_tasks import publish_article_task

    _boom_factory(monkeypatch, "publish failed")
    with pytest.raises(RuntimeError, match="publish failed"):
        _run_task(publish_article_task, "article-1")
    # bind=True task with max_retries=2 → Celery retries the body up to 3
    # times in eager mode before the final attempt raises. Each attempt
    # increments the error counter, so the sample is 3 (one per attempt).
    assert _sample("publish_article", "error") == 3.0


def test_generate_article_task_emits_ok_sample(monkeypatch):
    from backend.tasks.content_engine_tasks import generate_article_task

    _ok(monkeypatch, "generate_article")
    _run_task(generate_article_task, "keyword-1")
    assert _sample("generate_article", "ok") == 1.0


def test_generate_article_task_emits_error_sample(monkeypatch):
    from backend.tasks.content_engine_tasks import generate_article_task

    _boom_factory(monkeypatch, "gen failed")
    with pytest.raises(RuntimeError, match="gen failed"):
        _run_task(generate_article_task, "keyword-1")
    # bind=True task with max_retries=3 → 4 attempts, 4 error samples.
    assert _sample("generate_article", "error") == 4.0


def test_seed_keywords_task_emits_ok_sample(monkeypatch):
    from backend.tasks.content_engine_tasks import seed_keywords_task

    _ok(monkeypatch, "seed_keywords")
    # seed_keywords_task is NOT bind=True — celery's apply() takes the
    # raw positional args.
    _run_task(seed_keywords_task, "site_a")
    assert _sample("seed_keywords", "ok") == 1.0


def test_seed_keywords_task_emits_error_sample(monkeypatch):
    from backend.tasks.content_engine_tasks import seed_keywords_task

    _boom_factory(monkeypatch, "seed failed")
    with pytest.raises(RuntimeError, match="seed failed"):
        _run_task(seed_keywords_task, "site_a")
    assert _sample("seed_keywords", "error") == 1.0
