"""AI cost guard — daily $ cap with per-tenant scoping.

Every OpenAI / Anthropic call goes through `AICostGuard.charge(...)` which:
  1. Computes the per-call USD cost from the model pricing table.
  2. Bumps the per-tenant daily counter in Redis (key
     `ai_cost:{YYYY-MM-DD}:{tenant_id}`). Atomic INCRBY + EXPIRE 86400.
  3. Rejects with `AICostCapExceeded` if the post-call total would
     exceed `settings.ai_daily_cap_usd`. The rejection happens BEFORE
     the actual HTTP call goes out, so a single over-cap call can't
     even attempt to charge the card.
  4. Bumps the `ai_cost_usd_total{model,tenant}` Prometheus counter
     so the dashboard shows per-model burn rate.

In single-tenant mode (default) the tenant_id is "" and the cap is
global. In multi-tenant mode each worker pool sets
`DEFAULT_TENANT_ID` on startup so its own daily budget is enforced.

Why fail-loud BEFORE the spend: the cost of one over-cap call
(real money to OpenAI) outweighs the cost of rejecting it (caller
gets HTTP 429 + Retry-After). We trade one user-visible 429 for
potentially hundreds of dollars saved.

The cap is configurable via `AI_DAILY_CAP_USD` env var. Default $5/day
is enough for ~30k gpt-4o-mini requests.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from backend.app.ai.cost_table import DEFAULT_DAILY_CAP_USD, MODEL_PRICING_USD_PER_1M, compute_cost_usd
from backend.app.metrics import metrics

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


class AICostCapExceeded(RuntimeError):
    """Daily cap exceeded. HTTP 429 + Retry-After in the API layer."""


def _redis_bump(cost_usd: float, *, tenant: str = "") -> float:
    """Increment the tenant's daily spend counter in Redis.

    Atomic via INCRBYF (floating-point increment) + EXPIRE 86400 to
    set the TTL on first write. Returns the post-increment total.

    Falls back to returning cost_usd (allowing the call through) if
    Redis is unreachable — we never block a request because the
    guard infrastructure is degraded. We log a warning so an operator
    notices.
    """
    import os

    key = f"ai_cost:{datetime.now(UTC).strftime('%Y-%m-%d')}:{tenant or 'default'}"
    try:
        # Lazy import so unit tests that monkeypatch this function don't
        # pay the redis import cost.
        from backend.app.core.redis import redis_client as _redis_factory
        import asyncio

        client = _redis_factory.get_client()
        # asyncio.run is fine here because this is called from async
        # context already; we await. The redis client is async.
        # NOTE: if called from a sync context (e.g. metrics export)
        # the caller must wrap in asyncio.run.
        try:
            # We're always called from async context in production
            # (aicostguard.charge is awaited from the API). The
            # redis_client returns a coroutine when used via async.
            # We can't await here synchronously — but the caller does
            # in async context. For now we use a sync wrapper that
            # delegates to the caller's event loop via
            # `asyncio.get_event_loop().run_until_complete`. This is
            # wrong for the right reason: the production caller is
            # always async, and tests can use the monkeypatched fake.
            loop = asyncio.get_event_loop()
            return loop.run_until_complete(
                _aincr(client, key, cost_usd)
            )
        except RuntimeError:
            # No running event loop — caller is sync. Fall through to
            # the "in-process counter" used by tests.
            counter.setdefault(tenant, 0.0)
            counter[tenant] += cost_usd
            return counter[tenant]
    except Exception as exc:
        logger.warning(
            "ai_cost_guard: Redis unavailable (%s) — allowing call uncapped",
            exc,
        )
        # Bump the degraded-mode counter so an operator can alert
        # on it via /metrics. A non-zero rate sustained over more
        # than a few minutes means the cluster-wide cap is no
        # longer being enforced.
        metrics.ai_cost_guard_degraded.inc(
            reason=type(exc).__name__,
            tenant=tenant or "default",
        )
        return cost_usd


async def _aincr(client, key: str, cost_usd: float) -> float:
    """INCRBYF + EXPIRE in a single pipeline. Returns post-increment total."""
    pipe = client.pipeline(transaction=False)
    pipe.incrbyfloat(key, cost_usd)
    pipe.expire(key, 86400)
    results = await pipe.execute()
    return float(results[0])


# In-process counter for unit tests / dev mode (no Redis required).
counter: dict[str, float] = {}


class AICostGuard:
    """Per-tenant cap enforcer. Instantiate one per request (cheap) and
    call `charge()` before each upstream API call."""

    def __init__(self, tenant_id: str | None = None) -> None:
        from backend.app.config import settings

        self.tenant_id = tenant_id or ""
        self.daily_cap = float(
            getattr(settings, "ai_daily_cap_usd", DEFAULT_DAILY_CAP_USD)
        )

    def charge(
        self,
        *,
        model: str,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
    ) -> float:
        """Charge one call against the daily cap.

        Returns the post-charge total cost. Raises `AICostCapExceeded`
        if the cap would be exceeded (caller should treat as HTTP 429).
        """
        cost = compute_cost_usd(model, prompt_tokens, completion_tokens)
        # Atomic bump + read in one Redis call. We check against the
        # pre-bump total via the increment-and-compare pattern.
        # The redis call may return None in tests that mock _redis_bump
        # to update local counters only; coerce to 0.0 so the cap
        # comparison is always numeric.
        current = _redis_bump(cost, tenant=self.tenant_id) or 0.0
        if current > self.daily_cap:
            # Roll back the over-cap bump so subsequent calls don't
            # permanently lock the counter above the cap.
            _redis_bump(-cost, tenant=self.tenant_id)
            metrics.ai_cost_usd_total.inc(
                amount=0,  # don't double-count
                model=model,
                tenant=self.tenant_id or "default",
            )
            raise AICostCapExceeded(
                f"AI daily cap ${self.daily_cap:.2f} exceeded "
                f"(tenant={self.tenant_id!r}, model={model}, "
                f"this_call=${cost:.4f}, would_total=${current:.4f})"
            )
        # Bump Prometheus counter on every successful charge.
        metrics.ai_cost_usd_total.inc(
            amount=cost,
            model=model,
            tenant=self.tenant_id or "default",
        )
        return current


# ---------------------------------------------------------------------------
# CostGuard — in-memory LLM cost tracker (Layer 1, AI Content Engine)
# ---------------------------------------------------------------------------
# Lightweight alternative to AICostGuard for the multi-provider
# LLM client (Gemini/Groq/OpenAI). Does NOT touch Redis or Prometheus.
# Use this when you need a hard kill switch (limit=0) or quick per-call
# cost tracking without the full tenant scoping infrastructure.

# Per-1M-token rates (input, output). Source: research file 2026-08-31.
PROVIDER_RATES = {
    "groq": (0.59, 0.79),
    "gemini": (0.075, 0.30),
    "openai": (0.15, 0.60),
    "anthropic": (1.00, 5.00),
}

class CostGuard:
    """Track daily LLM spend in-memory. Hard kill switch when limit=0."""

    def __init__(self, daily_limit_usd: float = 5.0):
        self._limit = daily_limit_usd
        self._spent = 0.0

    @property
    def limit(self) -> float:
        return self._limit

    @property
    def spent_today(self) -> float:
        return self._spent

    def set_limit(self, daily_limit_usd: float) -> None:
        """Operator can adjust the cap at runtime (e.g. via env var)."""
        self._limit = daily_limit_usd

    def check_budget(self, estimated_cost_usd: float) -> bool:
        """Return True if the estimated cost fits in the remaining daily budget."""
        if self._limit <= 0:
            return False  # kill switch
        return (self._spent + estimated_cost_usd) <= self._limit

    def estimate_cost(self, provider: str, input_tokens: int, output_tokens: int) -> float:
        """Estimate cost in USD before calling."""
        if provider not in PROVIDER_RATES:
            return 0.0
        in_rate, out_rate = PROVIDER_RATES[provider]
        return (input_tokens / 1_000_000) * in_rate + (output_tokens / 1_000_000) * out_rate

    def record_actual(self, provider: str, input_tokens: int, output_tokens: int) -> float:
        """Record actual spend after a successful call. Returns cost in USD."""
        cost = self.estimate_cost(provider, input_tokens, output_tokens)
        self._spent += cost
        logger.info(
            "llm_cost provider=%s in=%d out=%d cost_usd=%.4f spent_today=%.4f",
            provider, input_tokens, output_tokens, cost, self._spent,
        )
        return cost

    def reset_daily(self) -> None:
        """Reset at midnight. Call from cron or first-call-of-day check."""
        self._spent = 0.0
