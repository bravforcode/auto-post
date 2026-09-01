"""Test LLM client — multi-provider fallback, cost guard, cooldown, cache."""
import time
from unittest.mock import patch

import pytest


def _client_with_keys(daily_limit_usd=5.0, **env_overrides):
    """Build an LLMClient with explicit env keys (no os.environ leakage)."""
    from backend.app.ai.llm_client import LLMClient
    env = {
        "GEMINI_API_KEY": "",
        "GROQ_API_KEY": "",
        "OPENAI_API_KEY": "",
        "AI_DAILY_CAP_USD": str(daily_limit_usd),
    }
    env.update(env_overrides)
    with patch.dict("os.environ", env, clear=True):
        client = LLMClient(daily_limit_usd=daily_limit_usd)
    return client


# ---------------------------------------------------------------------------
# Test 1: no keys → no provider callable → None
# ---------------------------------------------------------------------------
def test_generate_returns_none_when_no_keys_configured():
    client = _client_with_keys()  # all env vars blank
    result = client.generate("hello world")
    assert result is None
    # No provider should have been marked in cooldown (no call attempted)
    assert client._cooldown == {}


# ---------------------------------------------------------------------------
# Test 2: kill switch (daily_limit_usd=0.0) returns None even with a key
# ---------------------------------------------------------------------------
def test_generate_returns_none_when_kill_switch_active():
    client = _client_with_keys(daily_limit_usd=0.0, GROQ_API_KEY="test-key")
    # Patch the cheapest provider so we know failure is from the budget guard,
    # not from a real HTTP error. Capture the mock via patch.object context.
    with patch.object(client, "_call_groq", return_value="should-not-be-used") as groq_mock:
        result = client.generate("hello")
    assert result is None
    # The provider must NOT have been called — kill switch short-circuits
    groq_mock.assert_not_called()


# ---------------------------------------------------------------------------
# Test 3: provider raising an exception → next provider tried, ultimately None
# ---------------------------------------------------------------------------
def test_generate_returns_none_when_called_provider_raises(monkeypatch):
    # Use the real env-var plumbing so the key is picked up
    monkeypatch.setenv("GROQ_API_KEY", "k")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("AI_DAILY_CAP_USD", "5")

    from backend.app.ai.llm_client import LLMClient
    client = LLMClient()

    # groq is the only configured provider; force it to raise
    with patch.object(client, "_call_groq", side_effect=RuntimeError("boom")):
        result = client.generate("hello")
    assert result is None
    # After a failure the provider is in cooldown (default 60s)
    assert client._in_cooldown("groq") is True


# ---------------------------------------------------------------------------
# Test 4: cooldown prevents repeated calls to a failing provider
# ---------------------------------------------------------------------------
def test_cooldown_blocks_subsequent_calls_within_window():
    client = _client_with_keys(GROQ_API_KEY="k")
    # Manually place groq into cooldown
    client._cooldown_provider("groq", sec=60)
    assert client._in_cooldown("groq") is True

    # generate() should skip groq entirely; no call method should fire
    with patch.object(client, "_call_groq", return_value="never") as groq_mock:
        result = client.generate("hi")
    assert result is None
    groq_mock.assert_not_called()


# ---------------------------------------------------------------------------
# Test 5: after cooldown expires, provider can be called again
# ---------------------------------------------------------------------------
def test_cooldown_expires_and_provider_called_again():
    client = _client_with_keys(GROQ_API_KEY="k")
    # Set cooldown to expire immediately (0 seconds → already past)
    client._cooldown_provider("groq", sec=0)
    # Force a tiny clock advance so _in_cooldown sees "expired"
    client._cooldown["groq"] = time.time() - 1

    assert client._in_cooldown("groq") is False

    with patch.object(client, "_call_groq", return_value="recovered") as groq_mock:
        result = client.generate("hi")
    assert result == "recovered"
    groq_mock.assert_called_once()


# ---------------------------------------------------------------------------
# Test 6: cache hit on (topic, platform) within TTL
# ---------------------------------------------------------------------------
def test_cache_hit_returns_cached_text_without_calling_provider():
    client = _client_with_keys(GEMINI_API_KEY="k")

    # Pre-populate the cache for the same key generate() will compute
    from backend.app.ai.content_cache import cache_key
    key = cache_key("ai tools", "tiktok", "th")
    client._cache.set(key, {"text": "cached answer", "provider": "gemini"})

    # Even if a provider WOULD succeed, cache must win
    with patch.object(client, "_call_gemini", return_value="fresh-from-api") as gemini_mock:
        result = client.generate(
            "anything", topic="ai tools", platform="tiktok", language="th"
        )
    assert result == "cached answer"
    gemini_mock.assert_not_called()
    # Cost guard should NOT have been touched on a cache hit
    assert client.cost_guard.spent_today == 0.0


# ---------------------------------------------------------------------------
# Test 7: cost guard — estimated cost added to spent_today after success
# ---------------------------------------------------------------------------
def test_successful_call_records_cost_in_guard():
    client = _client_with_keys(GEMINI_API_KEY="k")
    # 200-char prompt → ~50 input tokens; 500 max_tokens output
    long_prompt = "x" * 200
    expected = client.cost_guard.estimate_cost("gemini", 50, 500)

    with patch.object(client, "_call_gemini", return_value="ok"):
        result = client.generate(long_prompt, max_tokens=500)
    assert result == "ok"
    assert abs(client.cost_guard.spent_today - expected) < 1e-9


# ---------------------------------------------------------------------------
# Test 8: provider order respected — gemini first, then groq, then openai
# ---------------------------------------------------------------------------
def test_provider_order_respected_gemini_first(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    monkeypatch.setenv("GROQ_API_KEY", "q")
    monkeypatch.setenv("OPENAI_API_KEY", "o")
    monkeypatch.setenv("AI_DAILY_CAP_USD", "5")
    from backend.app.ai.llm_client import LLMClient
    client = LLMClient()

    call_log: list[str] = []

    def _gemini(*a, **kw):
        call_log.append("gemini")
        return None  # fail → next provider

    def _groq(*a, **kw):
        call_log.append("groq")
        return None  # fail → next provider

    def _openai(*a, **kw):
        call_log.append("openai")
        return "openai-output"

    with patch.object(client, "_call_gemini", side_effect=_gemini), \
         patch.object(client, "_call_groq", side_effect=_groq), \
         patch.object(client, "_call_openai", side_effect=_openai):
        result = client.generate("hi")

    assert result == "openai-output"
    assert call_log == ["gemini", "groq", "openai"]