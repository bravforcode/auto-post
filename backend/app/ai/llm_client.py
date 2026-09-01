"""Multi-provider LLM client with cost guard, cooldown, and content cache.

Providers (cheapest first): Gemini 2.5 Flash → Groq Llama 3.3 70B → OpenAI gpt-4o-mini.
Each call uses stdlib urllib.request (no new HTTP client deps). On any
exception, the failing provider is placed in a 60-second cooldown so we don't
keep hammering a dead endpoint. Anthropic is out of scope for v1.

This module is deliberately small — it does NOT do retry-with-backoff
(Task 7's concern), prompt templating (prompt_lib's concern), or content
shaping (caller's concern).
"""
from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request

from backend.app.ai.content_cache import ContentCache, cache_key
from backend.app.ai.cost_guard import CostGuard

logger = logging.getLogger(__name__)

# Cheapest-first provider order
DEFAULT_PROVIDER_ORDER = ("gemini", "groq", "openai")

# Endpoint constants — one place to bump if a provider changes URL
GEMINI_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    "gemini-2.5-flash:generateContent"
)
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
OPENAI_URL = "https://api.openai.com/v1/chat/completions"

GROQ_MODEL = "llama-3.3-70b-versatile"
OPENAI_MODEL = "gpt-4o-mini"

DEFAULT_COOLDOWN_SEC = 60
DEFAULT_ESTIMATED_COST_USD = 0.01  # pre-flight budget check; rough lower bound


class LLMClient:
    """Multi-provider LLM client. One instance per process is fine."""

    def __init__(
        self,
        daily_limit_usd: float | None = None,
        use_cache: bool = True,
    ):
        if daily_limit_usd is None:
            daily_limit_usd = float(os.getenv("AI_DAILY_CAP_USD", "5"))
        self.cost_guard = CostGuard(daily_limit_usd=daily_limit_usd)
        self._cache: ContentCache | None = ContentCache() if use_cache else None

        # Strip whitespace — env vars frequently have trailing \r or spaces
        self._keys = {
            name: (os.getenv(name) or "").strip()
            for name in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY")
        }
        # Cooldown map: provider -> epoch seconds when the cooldown ends.
        # Default 0.0 means "not in cooldown".
        self._cooldown: dict[str, float] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        max_tokens: int = 500,
        temperature: float = 0.7,
        topic: str | None = None,
        platform: str | None = None,
        language: str = "th",
        provider: str | None = None,
    ) -> str | None:
        """Return generated text, or None on any failure path."""
        # 1. Cache check (best path — free)
        if (
            self._cache is not None
            and topic is not None
            and platform is not None
        ):
            hit = self._cache.get(cache_key(topic, platform, language))
            if hit and isinstance(hit, dict) and hit.get("text"):
                logger.info("llm_cache_hit topic=%s platform=%s", topic, platform)
                return hit["text"]

        # 2. Budget check (kill switch lives here — short-circuits everything)
        if not self.cost_guard.check_budget(DEFAULT_ESTIMATED_COST_USD):
            logger.warning(
                "llm_budget_exceeded limit=%.4f spent=%.4f",
                self.cost_guard.limit,
                self.cost_guard.spent_today,
            )
            return None

        # 3. Provider chain
        order = (provider,) if provider else DEFAULT_PROVIDER_ORDER
        for prov in order:
            if prov not in ("gemini", "groq", "openai"):
                logger.warning("llm_unknown_provider provider=%s", prov)
                continue
            if not self._has_key(prov):
                continue
            if self._in_cooldown(prov):
                logger.debug("llm_provider_cooldown provider=%s", prov)
                continue

            text = self._call_provider(
                prov, prompt, system, max_tokens, temperature
            )
            if text:
                # Record cost. Use len(prompt)//4 as a rough input-token
                # estimate (matches English rule of thumb; Thai is ~1 tok/char
                # but this is an upper-bound estimate so safe).
                input_tokens = len(prompt) // 4
                cost = self.cost_guard.estimate_cost(prov, input_tokens, max_tokens)
                self.cost_guard._spent += cost
                logger.info(
                    "llm_ok provider=%s cost_usd=%.6f spent_today=%.4f",
                    prov, cost, self.cost_guard.spent_today,
                )

                # Cache the result if topic+platform were provided
                if (
                    self._cache is not None
                    and topic is not None
                    and platform is not None
                ):
                    self._cache.set(
                        cache_key(topic, platform, language),
                        {"text": text, "provider": prov},
                    )
                return text

            # Call returned None (network/parse error inside the private
            # method already set cooldown). Move to next provider.
            logger.info("llm_provider_failed provider=%s — trying next", prov)

        return None

    # ------------------------------------------------------------------
    # Cooldown helpers
    # ------------------------------------------------------------------
    def _in_cooldown(self, provider: str) -> bool:
        until = self._cooldown.get(provider, 0.0)
        return time.time() < until

    def _cooldown_provider(self, provider: str, sec: int = DEFAULT_COOLDOWN_SEC) -> None:
        self._cooldown[provider] = time.time() + sec

    # ------------------------------------------------------------------
    # Provider dispatch
    # ------------------------------------------------------------------
    def _call_provider(
        self,
        provider: str,
        prompt: str,
        system: str | None,
        max_tokens: int,
        temperature: float,
    ) -> str | None:
        try:
            if provider == "gemini":
                return self._call_gemini(prompt, system, max_tokens, temperature)
            if provider == "groq":
                return self._call_groq(prompt, system, max_tokens, temperature)
            if provider == "openai":
                return self._call_openai(prompt, system, max_tokens, temperature)
        except Exception as exc:  # noqa: BLE001 — boundary; any error trips cooldown
            logger.warning(
                "llm_provider_exception provider=%s err=%s",
                provider, exc,
            )
            self._cooldown_provider(provider)
            return None
        return None

    # ------------------------------------------------------------------
    # Provider implementations — each MUST swallow its own exceptions
    # and return None on any failure (the outer wrapper also trips
    # cooldown, but we trip it here too in case the test mocks raise).
    # ------------------------------------------------------------------
    def _call_gemini(
        self, prompt: str, system: str | None, max_tokens: int, temperature: float,
    ) -> str | None:
        url = f"{GEMINI_URL}?key={self._keys['GEMINI_API_KEY']}"
        body = {
            "contents": [
                {
                    "parts": [
                        {"text": f"System: {system}" if system else ""},
                        {"text": prompt},
                    ]
                }
            ],
            "generationConfig": {
                "maxOutputTokens": max_tokens,
                "temperature": temperature,
            },
        }
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return data["candidates"][0]["content"]["parts"][0]["text"]
        except Exception as exc:  # noqa: BLE001
            logger.warning("gemini_call_failed err=%s", exc)
            self._cooldown_provider("gemini")
            return None

    def _call_groq(
        self, prompt: str, system: str | None, max_tokens: int, temperature: float,
    ) -> str | None:
        messages: list[dict] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        body = {
            "model": GROQ_MODEL,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        try:
            req = urllib.request.Request(
                GROQ_URL,
                data=json.dumps(body).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self._keys['GROQ_API_KEY']}",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return data["choices"][0]["message"]["content"]
        except Exception as exc:  # noqa: BLE001
            logger.warning("groq_call_failed err=%s", exc)
            self._cooldown_provider("groq")
            return None

    def _call_openai(
        self, prompt: str, system: str | None, max_tokens: int, temperature: float,
    ) -> str | None:
        messages: list[dict] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        body = {
            "model": OPENAI_MODEL,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        try:
            req = urllib.request.Request(
                OPENAI_URL,
                data=json.dumps(body).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self._keys['OPENAI_API_KEY']}",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return data["choices"][0]["message"]["content"]
        except Exception as exc:  # noqa: BLE001
            logger.warning("openai_call_failed err=%s", exc)
            self._cooldown_provider("openai")
            return None

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _has_key(self, provider: str) -> bool:
        env_name = {
            "gemini": "GEMINI_API_KEY",
            "groq": "GROQ_API_KEY",
            "openai": "OPENAI_API_KEY",
        }[provider]
        return bool(self._keys.get(env_name))