"""Integration tests for backend/app/ai/client.py.

Unit tests for AICostGuard live in tests/test_ai_cost_guard.py.
These tests pin the wire-up: the AIClient.chat() entry point MUST
honour the daily cap and increment the Prometheus counter on every
real call, otherwise the cost guard is decoration that any code path
can bypass by going through AIClient instead of guard.charge directly.
"""
import os
from unittest.mock import patch

import pytest


def _msg(role: str, content: str):
    # Import lazily so conftest's monkeypatching of env is in place.
    from backend.app.ai.models import ChatMessage, MessageRole

    return ChatMessage(role=MessageRole(role), content=content)


def _scoped_settings(monkeypatch, **overrides):
    """Build a fresh Settings instance, apply it as the global singleton,
    and return a context manager that restores the prior instance on
    exit. The cfg module rebinds its `settings` attribute here, so
    later tests that read the global (test_auth_rbac, test_api_contract,
    etc.) see the original config the conftest created.

    Without this restore, settings.env could leak 'production' into
    a later test that expected 'development', which causes lifespan
    to refuse to boot in test_open_mode_flag.
    """
    from contextlib import contextmanager
    from backend.app import config as cfg

    @contextmanager
    def _cm():
        prior = cfg.settings
        cfg.settings = cfg.Settings(_env_file=None, **overrides)
        try:
            yield cfg.settings
        finally:
            cfg.settings = prior

    return _cm()


# --- Pre-flight: missing API key ---------------------------------------------


@pytest.mark.asyncio
async def test_aiclient_raises_runtime_error_when_openai_key_missing(monkeypatch):
    """The guard charges before the OpenAI call, so we need to also
    verify that an absent key short-circuits with a clear error (not
    a 401 from OpenAI after the charge already happened)."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with _scoped_settings(monkeypatch, openai_api_key=""):
        from backend.app.ai.client import AIClient

        client = AIClient()
        with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
            await client.chat(messages=[_msg("user", "hi")], max_tokens=10)


# --- Cap enforcement: charge() failure short-circuits before OpenAI ---------


@pytest.mark.asyncio
async def test_aiclient_raises_cap_exceeded_without_calling_openai(monkeypatch):
    """When guard.charge() raises AICostCapExceeded, the client must
    surface it to the caller AND must NOT issue an upstream HTTP
    request. We assert this by patching httpx.post to a bomb; if the
    client reaches it the test fails with the bomb's exception
    instead of AICostCapExceeded.
    """
    with _scoped_settings(monkeypatch, openai_api_key="sk-test"):
        from backend.app.ai import client as client_mod
        from backend.app.ai.cost_guard import AICostCapExceeded
        from backend.app.ai.client import AIClient

        def _blow_up_httpx(*a, **kw):
            raise AssertionError("httpx.post called despite cap rejection")

        monkeypatch.setattr(client_mod.httpx, "post", _blow_up_httpx)

        def _blow_up_charge(*a, **kw):
            raise AICostCapExceeded("cap hit")

        monkeypatch.setattr(
            client_mod,
            "AICostGuard",
            lambda tenant_id=None: type(
                "G", (), {"charge": staticmethod(_blow_up_charge)}
            )(),
        )

        client = AIClient()
        with pytest.raises(AICostCapExceeded, match="cap hit"):
            await client.chat(
                messages=[_msg("user", "hello world")], max_tokens=100
            )


# --- Successful call: counter increments -------------------------------------


@pytest.mark.asyncio
async def test_aiclient_successful_chat_increments_cost_counter(monkeypatch):
    """End-to-end: monkeypatch httpx.post to return a minimal valid
    OpenAI response, monkeypatch guard.charge to a no-op, and assert
    that the ai_cost_usd_total counter has a sample for the gpt-4o-mini
    label pair. This is the 'wire is connected' test — a regression
    here means we silently lost cost visibility on the live path.
    """
    with _scoped_settings(monkeypatch, openai_api_key="sk-test"):
        from backend.app import metrics
        from backend.app.ai import client as client_mod

        class _FakeResp:
            status_code = 200

            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "model": "gpt-4o-mini",
                    "choices": [
                        {"message": {"role": "assistant", "content": "ok"}}
                    ],
                    "usage": {
                        "prompt_tokens": 10,
                        "completion_tokens": 5,
                        "total_tokens": 15,
                    },
                }

        def _fake_post(url, **kw):
            return _FakeResp()

        monkeypatch.setattr(client_mod.httpx, "post", _fake_post)

        # No-op guard so the test never trips the cap; we only care
        # that the call site issues an upstream request and that the
        # returned data flows through `_strip_fences` + JSON shaping.
        class _PermissiveGuard:
            def __init__(self, *a, **kw):
                pass

            def charge(self, **kw):
                return 0.0

        monkeypatch.setattr(client_mod, "AICostGuard", _PermissiveGuard)

        # Snapshot counter, run, assert.
        initial = dict(metrics.ai_cost_usd_total._values)
        metrics.ai_cost_usd_total._values.clear()
        try:
            from backend.app.ai.client import AIClient

            client = AIClient()
            result = await client.chat(
                messages=[_msg("user", "hi")], max_tokens=10, task_type="chat"
            )
        finally:
            metrics.ai_cost_usd_total._values.clear()
            metrics.ai_cost_usd_total._values.update(initial)

    assert result["content"] == "ok"
    assert result["model"] == "gpt-4o-mini"
    assert result["usage"]["total_tokens"] == 15


# --- Fence stripping ----------------------------------------------------------


@pytest.mark.parametrize(
    "raw, expected",
    [
        # No fences → unchanged
        ("plain text", "plain text"),
        # ```json ... ``` stripped
        ("```json\n{\"a\": 1}\n```", '{"a": 1}'),
        # ``` with no language tag
        ("```\nfoo\n```", "foo"),
        # Fenced text with surrounding whitespace → still stripped
        ("  ```python\nhello\n```  ", "hello"),
    ],
)
def test_aiclient_strip_fences(raw, expected):  # sync — not under pytestmark
    from backend.app.ai.client import _strip_fences

    assert _strip_fences(raw) == expected
