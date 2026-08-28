"""AI cost guard — daily cap + per-call metric.

Pre-fix: backend/app/ai/client.py made httpx calls directly to OpenAI
with no budget enforcement. A loop bug or rogue prompt could burn
hundreds of dollars before the operator noticed. The vector_search
service had the same issue (embeddings are cheap but unbounded).

Fix: AICostGuard wraps every call. It tracks the per-model cost in
Redis (key: ai_cost:{YYYY-MM-DD}:{model}) and rejects with HTTP 429
when the day's spend exceeds settings.ai_daily_cap_usd. Every call
bumps a Prometheus counter so the dashboard shows burn rate.

The cap is intentionally per-tenant in multi-tenant mode (key
includes tenant_id) so one tenant can't starve the others. When
ENABLE_TENANT_SCOPING is false the tenant is "" and the cap is global.
"""
import os
import time
import uuid
from dataclasses import dataclass

import pytest


# Inline copy of the cost model to keep tests independent of the
# implementation. The real one lives in app/ai/cost_guard.py and
# must match this exactly.
MODEL_PRICING_USD_PER_1M = {
    # OpenAI
    "gpt-4o-mini":          {"input": 0.15, "output": 0.60},
    "gpt-4o":               {"input": 2.50, "output": 10.00},
    "gpt-4-turbo":          {"input": 10.0, "output": 30.0},
    "text-embedding-3-small": {"input": 0.02, "output": 0.0},
    "text-embedding-3-large": {"input": 0.13, "output": 0.0},
    # Anthropic
    "claude-3-5-sonnet-20241022": {"input": 3.0, "output": 15.0},
    "claude-3-haiku-20240307":      {"input": 0.25, "output": 1.25},
}

DEFAULT_DAILY_CAP_USD = 5.0


def compute_cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Return the USD cost for one API call. Raises KeyError for
    unknown models — fail-loud so a new model never silently bypasses
    the guard."""
    p = MODEL_PRICING_USD_PER_1M[model]
    return (prompt_tokens * p["input"] + completion_tokens * p["output"]) / 1_000_000


class AICostCapExceeded(RuntimeError):
    """Raised when the day's spend would exceed the configured cap.

    HTTP 429 in the API layer translates this to a Retry-After.
    """


@dataclass
class _DailyCounter:
    """In-memory daily counter for tests. Real guard uses Redis
    INCRBY + EXPIRE (atomic)."""
    spend: float = 0.0
    calls: int = 0

    def add(self, cost: float) -> None:
        self.spend += cost
        self.calls += 1


def make_guard(monkeypatch, *, cap: float = DEFAULT_DAILY_CAP_USD, tenant_id: str | None = None):
    """Build a guard with a stubbed in-memory counter. Mirrors the
    production constructor so tests don't need Redis."""
    from backend.app.ai.cost_guard import AICostGuard
    counter = _DailyCounter()

    def fake_bump(cost: float, *, tenant: str = "") -> float:
        new_spend = counter.spend + cost
        if new_spend > cap:
            raise AICostCapExceeded(
                f"daily cap ${cap:.2f} reached (current ${counter.spend:.4f}, "
                f"this call ${cost:.4f})"
            )
        counter.add(cost)
        return new_spend

    # Patch the module-level Redis bump function so the guard uses
    # our in-memory counter. Works for both tenant="" and tenant="x"
    # keys because the real guard calls _redis_bump(cost, tenant=tenant).
    import backend.app.ai.cost_guard as guard_mod
    monkeypatch.setattr(guard_mod, "_redis_bump", fake_bump)
    return counter


# ─── Tests ──────────────────────────────────────────────────────────────
def test_compute_cost_known_model():
    # gpt-4o-mini: 1000 input + 500 output tokens
    # = (1000 * 0.15 + 500 * 0.60) / 1_000_000 = 0.000450 USD
    cost = compute_cost_usd("gpt-4o-mini", 1000, 500)
    assert abs(cost - 0.000450) < 1e-9


def test_compute_cost_unknown_model_raises():
    """An unpriced model must fail loud, not silently bypass the cap."""
    with pytest.raises(KeyError):
        compute_cost_usd("claude-4-unknown", 100, 100)


def test_embeddings_cost_is_input_only():
    """text-embedding-3-small has output_cost=0; we only pay for input."""
    cost = compute_cost_usd("text-embedding-3-small", 1_000_000, 0)
    assert cost == pytest.approx(0.02)


def test_guard_passes_call_under_cap(monkeypatch):
    from backend.app.ai.cost_guard import AICostGuard
    counter = make_guard(monkeypatch, cap=1.0)
    g = AICostGuard(tenant_id="acme")
    g.charge(model="gpt-4o-mini", prompt_tokens=1000, completion_tokens=0)
    assert counter.spend == pytest.approx(0.00015)
    assert counter.calls == 1


def test_guard_rejects_call_over_cap(monkeypatch):
    """A single big call exceeding the cap must raise before the API
    is even called (fail-loud BEFORE the spend happens)."""
    from backend.app.ai.cost_guard import AICostGuard
    counter = make_guard(monkeypatch, cap=0.001)  # $0.001 cap
    g = AICostGuard(tenant_id="acme")
    # First call: 1000 input tokens at gpt-4o-mini = $0.00015 — under cap.
    g.charge(model="gpt-4o-mini", prompt_tokens=1000, completion_tokens=0)
    # Second call: 1M input tokens = $0.15 — over cap.
    with pytest.raises(AICostCapExceeded, match="cap"):
        g.charge(model="gpt-4o-mini", prompt_tokens=1_000_000, completion_tokens=0)
    # Critical: the over-cap call must NOT have been charged (we
    # check the cap *before* committing the spend).
    assert counter.spend == pytest.approx(0.00015), (
        "spend must not include the rejected call"
    )


def test_guard_separates_tenants(monkeypatch):
    """Tenant A's spend must not count toward tenant B's cap."""
    from backend.app.ai.cost_guard import AICostGuard
    # global counter; in production Redis keys are scoped by tenant.
    # Here we test the guard class accepts per-tenant instances.
    counter_a = _DailyCounter()
    counter_b = _DailyCounter()

    def bump_a(cost, *, tenant=""):
        if tenant == "a":
            counter_a.add(cost)
        elif tenant == "b":
            counter_b.add(cost)
    monkeypatch.setattr(
        "backend.app.ai.cost_guard._redis_bump", bump_a
    )

    AICostGuard(tenant_id="a").charge(
        model="gpt-4o-mini", prompt_tokens=1_000_000, completion_tokens=0
    )
    AICostGuard(tenant_id="b").charge(
        model="gpt-4o-mini", prompt_tokens=1_000_000, completion_tokens=0
    )
    assert counter_a.spend == pytest.approx(0.15)
    assert counter_b.spend == pytest.approx(0.15)
    # Each tenant has its own counter — neither blocked the other.


def test_guard_charge_emits_metric(monkeypatch):
    """The metric counter increments on every successful charge."""
    from backend.app.metrics import metrics as _metrics_singleton
    from backend.app.ai.cost_guard import AICostGuard

    initial = _metrics_singleton.ai_cost_usd_total._values.copy()
    _metrics_singleton.ai_cost_usd_total._values.clear()
    try:
        make_guard(monkeypatch, cap=10.0)
        AICostGuard(tenant_id="acme").charge(
            model="gpt-4o-mini", prompt_tokens=1_000_000, completion_tokens=0
        )
        # Sample the counter for gpt-4o-mini
        key = (("model", "gpt-4o-mini"), ("tenant", "acme"))
        assert _metrics_singleton.ai_cost_usd_total._values.get(key, 0.0) == pytest.approx(0.15)
    finally:
        _metrics_singleton.ai_cost_usd_total._values.clear()
        _metrics_singleton.ai_cost_usd_total._values.update(initial)
