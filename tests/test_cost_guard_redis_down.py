"""Error path tests for backend/app/ai/cost_guard.py.

Per pilot spec section 4, three tests pin the contract for the
daily AI spend cap:

  1. test_charge_from_sync_context_does_not_crash
     - Today's _redis_bump() calls asyncio.get_event_loop()
     and run_until_complete(). In a sync context (e.g. metrics
     scrape handler) this raises RuntimeError: "There is no
     current event loop". The fix: detect sync context, fall back
     to a thread-based bridge or a per-process counter, OR raise
     a typed AIError that callers can handle. Pin: charge() in
     sync context must NOT raise RuntimeError.

  2. test_unknown_model_raises_value_error
     - Today's compute_cost_usd raises raw KeyError on unknown
     models (leaking dict-lookup semantics). Pin: must raise a
     typed ValueError so callers can handle it cleanly.

  3. test_degraded_metric_increments_when_redis_unavailable
     - When Redis is down, the cost guard must not block the
     call, but must increment a metrics.ai_cost_guard_degraded
     counter so an operator can alert on it. Today: log a warning,
     no metric.
"""
import asyncio
import threading

import pytest


def test_charge_from_sync_context_does_not_crash(monkeypatch):
    """The cost_guard's _redis_bump uses asyncio.get_event_loop()
    which raises RuntimeError when called from a sync context
    (e.g. metrics scrape handler). The fix: detect sync context
    and either use a thread-based bridge or skip the Redis
    increment + increment a degraded counter. Pin: charge()
    in a sync context must not raise RuntimeError.
    """
    from backend.app import config as cfg
    from backend.app.config import Settings
    cfg.settings = Settings(
        _env_file=None,
        jwt_secret="x",
        ai_daily_cap_usd=10,
        env="development",
    )

    from backend.app.ai.cost_guard import AICostGuard

    def _call_in_sync_context():
        # No running event loop here (we're in a sync pytest test
        # without asyncio.run). charge() must not raise RuntimeError.
        g = AICostGuard(tenant_id="t")
        try:
            g.charge(model="gpt-4o-mini", prompt_tokens=10, completion_tokens=5)
        except RuntimeError as exc:
            if "no current event loop" in str(exc) or "no running event loop" in str(exc):
                pytest.fail(
                    f"charge() must not raise RuntimeError in sync context; got: {exc}"
                )
            raise
        return True

    assert _call_in_sync_context() is True


def test_unknown_model_raises_value_error():
    """compute_cost_usd must raise ValueError (typed) on unknown
    models, not raw KeyError (dict-lookup leak). Pin: a
    ValueError so callers can catch it cleanly without catching
    KeyError.
    """
    from backend.app.ai.cost_table import compute_cost_usd

    with pytest.raises(ValueError):
        compute_cost_usd(model="gpt-9999-not-real", prompt_tokens=10, completion_tokens=5)


def test_degraded_metric_increments_when_redis_unavailable(monkeypatch):
    """When Redis is unavailable, the cost guard must increment
    a metrics.ai_cost_guard_degraded counter so an operator can
    alert on it. Today: log a warning, no metric.
    """
    from backend.app import config as cfg
    from backend.app.config import Settings
    cfg.settings = Settings(
        _env_file=None,
        jwt_secret="x",
        ai_daily_cap_usd=10,
        env="development",
    )

    # Patch the inner redis factory so _redis_bump's except branch
    # is actually taken. The metric is bumped inside that branch.
    from backend.app.ai import cost_guard as cg_mod
    from backend.app import metrics as metrics_mod
    from backend.app.core import redis as redis_mod

    class _FakeFactory:
        def get_client(self):
            raise ConnectionError("simulated redis down")

    monkeypatch.setattr(redis_mod, "redis_client", _FakeFactory())

    # Snapshot the counter
    initial = dict(metrics_mod.metrics.ai_cost_guard_degraded._values)
    metrics_mod.metrics.ai_cost_guard_degraded._values.clear()

    g = cg_mod.AICostGuard(tenant_id="t")
    try:
        g.charge(model="gpt-4o-mini", prompt_tokens=10, completion_tokens=5)
    except Exception:
        pass  # we don't care about the charge's outcome here

    after = dict(metrics_mod.metrics.ai_cost_guard_degraded._values)
    assert sum(after.values()) > sum(initial.values()), (
        f"ai_cost_guard_degraded must increment on redis-down; "
        f"before={initial} after={after}"
    )

    # Restore
    metrics_mod.metrics.ai_cost_guard_degraded._values.clear()
    metrics_mod.metrics.ai_cost_guard_degraded._values.update(initial)
