"""Daily cost guard for LLM calls. Hard kill switch when limit=0.

Rates as of 2026-08-31 (per 1M tokens). Source: research file.
- Groq Llama 3.3 70B: input $0.59, output $0.79
- Gemini 2.5 Flash: input $0.075, output $0.30
- OpenAI GPT-4o-mini: input $0.15, output $0.60
- Anthropic Claude Haiku 4.5: input $1.00, output $5.00
"""
from __future__ import annotations
import logging

logger = logging.getLogger(__name__)

# Per-1M-token rates (input, output)
PROVIDER_RATES = {
    "groq": (0.59, 0.79),
    "gemini": (0.075, 0.30),
    "openai": (0.15, 0.60),
    "anthropic": (1.00, 5.00),
}

class CostGuard:
    """Track daily LLM spend. Hard kill switch when limit=0."""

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
