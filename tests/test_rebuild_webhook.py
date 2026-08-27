"""Regression tests for the rebuild webhook signing.

Bug class: the publish_article_task used to fire SITE_REBUILD_WEBHOOKS
URLs with no authentication. Anyone who learned the URL (it's often a
publicly reachable endpoint) could trigger unlimited rebuilds.

Fix: when SITE_REBUILD_WEBHOOK_SECRET is set, include an
X-Rebuild-Signature: sha256=<hex> header (HMAC-SHA256 over the JSON
body). When unset, fire the request unsigned but log it as such so the
operator can notice in prod logs.
"""
import hashlib
import hmac
import json
import os
import uuid

import pytest


# Imported lazily so monkeypatching the env happens first.
def _load_signing():
    from backend.tasks.content_engine_tasks import _sign_rebuild_body
    return _sign_rebuild_body


def test_sign_body_deterministic():
    sign = _load_signing()
    secret = "super-secret-token-123"
    body = b'{"event":"rebuild","site":"site_a","article_id":"abc"}'
    sig1 = sign(secret, body)
    sig2 = sign(secret, body)
    assert sig1 == sig2
    # sha256 hex = 64 chars
    assert len(sig1) == 64
    # matches stdlib reference
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    assert sig1 == expected


def test_sign_body_changes_with_secret():
    sign = _load_signing()
    body = b'{"event":"rebuild"}'
    assert sign("secret-a", body) != sign("secret-b", body)


def test_sign_body_changes_with_payload():
    sign = _load_signing()
    secret = "k"
    assert sign(secret, b"a") != sign(secret, b"b")


@pytest.mark.asyncio
async def test_publish_article_signs_webhook_when_secret_set(monkeypatch):
    """Full path: publish_article_task fires a signed webhook when the
    secret is configured. We patch AsyncClient at the import site used
    by the task so the helper sees our fake transport."""
    from backend.app import config as cfg

    captured: dict = {}

    class _FakeResp:
        status_code = 200
        text = "ok"

    class _FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, content=None, headers=None, timeout=None, **kw):
            captured["url"] = url
            captured["content"] = content
            captured["headers"] = headers
            return _FakeResp()

    monkeypatch.setenv("SITE_REBUILD_WEBHOOK_SECRET", "rotate-me-quarterly")
    monkeypatch.setenv("SITE_REBUILD_WEBHOOKS", "site_a=https://example.com/rebuild")
    cfg.settings = cfg.Settings(_env_file=None)

    # Patch the httpx symbol the task already imported.
    from backend.tasks import content_engine_tasks as tasks_mod
    monkeypatch.setattr(tasks_mod.httpx, "AsyncClient", _FakeClient)

    aid = "test-article-id-" + uuid.uuid4().hex[:8]
    await tasks_mod._fire_rebuild_webhook(article_id=aid, site="site_a")

    assert captured["url"] == "https://example.com/rebuild"
    body = captured["content"]
    # Body is compact JSON (no whitespace) for deterministic HMAC.
    assert body == json.dumps(
        {"event": "rebuild", "site": "site_a", "article_id": aid},
        separators=(",", ":"),
    ).encode("utf-8")
    sig_header = captured["headers"].get("X-Rebuild-Signature", "")
    assert sig_header.startswith("sha256=")
    expected = hmac.new(
        b"rotate-me-quarterly", body, hashlib.sha256
    ).hexdigest()
    assert sig_header == f"sha256={expected}"


@pytest.mark.asyncio
async def test_publish_article_omits_signature_when_secret_unset(monkeypatch):
    """When no secret is configured the webhook still fires but without
    a signature header. Operator-visible in logs as a warning."""
    from backend.app import config as cfg

    captured: dict = {}

    class _FakeResp:
        status_code = 200
        text = "ok"

    class _FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, content=None, headers=None, timeout=None, **kw):
            captured["headers"] = headers or {}
            return _FakeResp()

    # Ensure secret is empty even if .env sets it.
    monkeypatch.delenv("SITE_REBUILD_WEBHOOK_SECRET", raising=False)
    monkeypatch.setenv("SITE_REBUILD_WEBHOOKS", "site_a=https://example.com/rebuild")
    cfg.settings = cfg.Settings(_env_file=None)

    from backend.tasks import content_engine_tasks as tasks_mod
    monkeypatch.setattr(tasks_mod.httpx, "AsyncClient", _FakeClient)

    await tasks_mod._fire_rebuild_webhook(article_id="x", site="site_a")

    assert "X-Rebuild-Signature" not in captured["headers"]
