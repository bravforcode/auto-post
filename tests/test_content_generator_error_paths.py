"""Error path tests for automation/content_generator.py.

Per pilot spec §content_generator (lines 134-146), the script needs:
  1. OpenAI 429 -> surface "rate limit hit, retry tomorrow" not
     a generic exception.
  2. OpenAI returns 200 but no `choices` -> fallback to templates.
  3. OpenAI returns 200 with empty `choices` -> fallback.
  4. Network DNS fail -> fallback.
  5. `gen_with_ai` tags items with the right channel so run_daily's
     filter `if i['channel'] == 'facebook'` matches (this is the
     channel-tag fix already shipped but worth pinning).

All tests mock httpx so they work without OPENAI_API_KEY.
"""
import asyncio
import os
import sys
from unittest.mock import patch

import pytest


class _FakeResponse:
    """Mimics httpx.Response for content_generator.gen_with_ai."""
    def __init__(self, *, status_code: int = 200, body: dict | None = None,
                 text: str = ""):
        self.status_code = status_code
        self._body = body
        self.text = text

    def json(self):
        if self._body is None:
            raise ValueError("not json")
        return self._body

    def raise_for_status(self):
        if 400 <= self.status_code < 600:
            raise RuntimeError(f"HTTP {self.status_code}")


def test_openai_429_rate_limit_message(monkeypatch):
    """When OpenAI returns 429, gen_with_ai must surface a clear
    'rate limit hit, retry tomorrow' message — not a generic
    'APIError' or empty body. The spec contract is the operator can
    grep for 'rate limit' or '429' in the log to know it's a quota
    issue, not a token issue."""
    from automation import content_generator as cg

    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("AI_DAILY_CAP_USD", "5")

    import httpx as _httpx

    def _fake_post(url, **kw):
        return _FakeResponse(
            status_code=429,
            body={"error": {"message": "Rate limit reached for gpt-4o-mini", "type": "rate_limit_error"}},
        )

    monkeypatch.setattr(_httpx, "post", _fake_post)

    # 429 should not raise; it must log a clear rate-limit message and
    # fall back to templates (which the operator can still publish).
    import io
    import contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        result = cg.gen_with_ai()
    out = buf.getvalue()
    # 1. The function returned template content (fallback), not raised.
    assert isinstance(result, dict)
    assert "items" in result
    # 2. The log line mentions the rate limit so the operator can
    # grep for it.
    assert "rate limit" in out.lower() or "429" in out.lower(), (
        f"429 must surface 'rate limit' in log; got: {out[:200]}"
    )


def test_openai_200_no_choices_falls_back(monkeypatch):
    """OpenAI returns 200 but the body has no 'choices' key. gen_with_ai
    must catch KeyError and fall back to templates — never crash."""
    from automation import content_generator as cg

    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("AI_DAILY_CAP_USD", "5")

    import httpx as _httpx

    def _fake_post(url, **kw):
        return _FakeResponse(
            status_code=200,
            body={"created": 12345, "model": "gpt-4o-mini", "usage": {}},
        )

    monkeypatch.setattr(_httpx, "post", _fake_post)

    result = cg.gen_with_ai()
    assert "items" in result
    # Template fallback — items have a known channel.
    assert all(item["channel"] in ("tiktok", "facebook", "blog") for item in result["items"])


def test_openai_200_empty_choices_falls_back(monkeypatch):
    """OpenAI returns 200 with `choices: []` (empty). gen_with_ai must
    catch IndexError and fall back."""
    from automation import content_generator as cg

    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("AI_DAILY_CAP_USD", "5")

    import httpx as _httpx

    def _fake_post(url, **kw):
        return _FakeResponse(
            status_code=200,
            body={"choices": []},
        )

    monkeypatch.setattr(_httpx, "post", _fake_post)

    result = cg.gen_with_ai()
    assert "items" in result
    assert all(item["channel"] in ("tiktok", "facebook", "blog") for item in result["items"])


def test_openai_network_dns_fail_falls_back(monkeypatch):
    """DNS resolution failure or any httpx exception -> fall back to
    templates. Pre-fix this path crashed the whole generator."""
    from automation import content_generator as cg

    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("AI_DAILY_CAP_USD", "5")

    import httpx as _httpx

    def _fake_post(url, **kw):
        raise _httpx.ConnectError("DNS lookup failed for api.openai.com")

    monkeypatch.setattr(_httpx, "post", _fake_post)

    result = cg.gen_with_ai()
    assert "items" in result
    assert all(item["channel"] in ("tiktok", "facebook", "blog") for item in result["items"])


def test_gen_with_ai_tags_items_as_facebook_tiktok_blog(monkeypatch):
    """Pin the channel-tag fix. run_daily filters `if i['channel']
    == 'facebook'` to auto-post to Facebook. If gen_with_ai tags
    everything as 'ai' (the pre-fix bug), the filter matches zero
    items and the daily pipeline produces no auto-posts. This test
    pins the contract: every item in gen_with_ai's output has a
    channel in the {tiktok, facebook, blog} set, matching the
    template output."""
    from automation import content_generator as cg

    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("AI_DAILY_CAP_USD", "5")

    import httpx as _httpx

    def _fake_post(url, **kw):
        return _FakeResponse(
            status_code=200,
            body={"choices": [{"message": {"content": "AI generated text"}}]},
        )

    monkeypatch.setattr(_httpx, "post", _fake_post)

    result = cg.gen_with_ai()
    assert "items" in result
    # 3 items, one per channel. Order: tiktok, facebook, blog.
    channels = [item["channel"] for item in result["items"]]
    assert channels == ["tiktok", "facebook", "blog"], (
        f"gen_with_ai must tag items as ['tiktok','facebook','blog'] so "
        f"run_daily's filter matches; got {channels}"
    )
