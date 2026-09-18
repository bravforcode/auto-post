"""Async-safe daily AI cost guard.

The production path uses one Redis Lua script to check and reserve a cost in a
single operation.  It never drives an event loop from synchronous code.  When
Redis is unavailable, development can use the small in-process fallback while
production and the controlled pilot fail closed before an upstream paid call.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime

from backend.app.ai.cost_table import DEFAULT_DAILY_CAP_USD, compute_cost_usd
from backend.app.metrics import metrics

logger = logging.getLogger(__name__)


class AICostCapExceeded(RuntimeError):
    """Daily cap exceeded before a billable provider request was issued."""


class AICostGuardUnavailable(RuntimeError):
    """Redis-backed enforcement is unavailable in a fail-closed environment."""


# Redis returns strings safely from Lua (rather than truncating a Lua number).
_RESERVE_SCRIPT = """
local current = tonumber(redis.call('GET', KEYS[1]) or '0')
local amount = tonumber(ARGV[1])
local cap = tonumber(ARGV[2])
if current + amount > cap then
  return {0, tostring(current)}
end
local updated = redis.call('INCRBYFLOAT', KEYS[1], amount)
if current == 0 then
  redis.call('EXPIRE', KEYS[1], tonumber(ARGV[3]))
end
return {1, tostring(updated)}
"""

# Development/test fallback only. Kept public for existing lightweight tests.
counter: dict[str, float] = {}


def _tenant_label(tenant: str) -> str:
    return tenant or "default"


def _key(tenant: str) -> str:
    return f"ai_cost:{datetime.now(UTC).strftime('%Y-%m-%d')}:{_tenant_label(tenant)}"


def _strict_mode() -> bool:
    from backend.app.config import get_settings

    settings = get_settings()
    return settings.env == "production" or bool(settings.pilot_mode)


def _degraded(reason: str, tenant: str) -> None:
    logger.warning(
        "ai_cost_guard_degraded reason=%s tenant=%s strict=%s",
        reason,
        _tenant_label(tenant),
        _strict_mode(),
    )
    metrics.ai_cost_guard_degraded.inc(reason=reason, tenant=_tenant_label(tenant))


def _redis_bump(cost_usd: float, *, tenant: str = "") -> float:
    """Synchronous compatibility path that never nests/runs an event loop.

    Production callers must use :meth:`AICostGuard.charge_async`; a synchronous
    call there fails closed. Development tests retain an in-process counter.
    """
    if _strict_mode():
        _degraded("sync_context", tenant)
        raise AICostGuardUnavailable(
            "Redis cost enforcement requires await guard.charge_async() in production/pilot"
        )
    _degraded("sync_context", tenant)
    key = _tenant_label(tenant)
    counter[key] = counter.get(key, 0.0) + cost_usd
    return counter[key]


async def _redis_reserve(cost_usd: float, *, tenant: str, cap: float) -> tuple[bool, float]:
    """Atomically reserve a cost in Redis and report (accepted, total)."""
    from backend.app.core.redis import redis_client

    client = await redis_client.get_client()
    result = await client.eval(
        _RESERVE_SCRIPT,
        1,
        _key(tenant),
        str(cost_usd),
        str(cap),
        "86400",
    )
    if not isinstance(result, (list, tuple)) or len(result) != 2:
        raise RuntimeError("unexpected Redis cost reservation response")
    return bool(int(result[0])), float(result[1])


def _cap_error(*, cap: float, tenant: str, model: str, cost: float, total: float) -> AICostCapExceeded:
    return AICostCapExceeded(
        f"AI daily cap ${cap:.2f} exceeded (tenant={tenant!r}, model={model}, "
        f"this_call=${cost:.4f}, would_total=${total:.4f})"
    )


class AICostGuard:
    """Per-tenant cap enforcer with sync compatibility and async production API."""

    def __init__(self, tenant_id: str | None = None) -> None:
        from backend.app.config import get_settings
        from backend.app.tenant import TenantContextError, is_enabled

        self.tenant_id = tenant_id.strip() if isinstance(tenant_id, str) else ""
        if is_enabled() and not self.tenant_id:
            raise TenantContextError("tenant context required for AI cost guard")
        configured_cap = get_settings().ai_daily_cap_usd
        self.daily_cap = float(
            DEFAULT_DAILY_CAP_USD if configured_cap is None else configured_cap
        )

    def _record_success(self, *, model: str, cost: float) -> None:
        metrics.ai_cost_usd_total.inc(
            amount=cost,
            model=model,
            tenant=_tenant_label(self.tenant_id),
        )

    def charge(
        self,
        *,
        model: str,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
    ) -> float:
        """Sync/dev compatibility method; it deliberately does no loop bridging."""
        cost = compute_cost_usd(model, prompt_tokens, completion_tokens)
        current = _redis_bump(cost, tenant=self.tenant_id) or 0.0
        if current > self.daily_cap:
            # The development fallback added the amount optimistically; restore
            # it before surfacing the rejection. Existing test fakes may have
            # already rejected without incrementing, so rollback is best-effort.
            try:
                _redis_bump(-cost, tenant=self.tenant_id)
            except AICostGuardUnavailable:
                pass
            raise _cap_error(
                cap=self.daily_cap,
                tenant=self.tenant_id,
                model=model,
                cost=cost,
                total=current,
            )
        self._record_success(model=model, cost=cost)
        return current

    async def charge_async(
        self,
        *,
        model: str,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
    ) -> float:
        """Use the atomic Redis reservation path without leaking a coroutine."""
        cost = compute_cost_usd(model, prompt_tokens, completion_tokens)
        try:
            accepted, total = await _redis_reserve(
                cost, tenant=self.tenant_id, cap=self.daily_cap
            )
        except Exception as exc:
            _degraded(type(exc).__name__, self.tenant_id)
            if _strict_mode():
                raise AICostGuardUnavailable(
                    "Redis cost enforcement is unavailable; refusing paid AI call"
                ) from exc
            # Development's process-local reserve is deterministic and still
            # honors the cap, but is not a multi-worker enforcement mechanism.
            key = _tenant_label(self.tenant_id)
            total = counter.get(key, 0.0) + cost
            if total > self.daily_cap:
                raise _cap_error(
                    cap=self.daily_cap,
                    tenant=self.tenant_id,
                    model=model,
                    cost=cost,
                    total=total,
                )
            counter[key] = total
            accepted = True
        if not accepted:
            raise _cap_error(
                cap=self.daily_cap,
                tenant=self.tenant_id,
                model=model,
                cost=cost,
                total=total,
            )
        self._record_success(model=model, cost=cost)
        return total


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
