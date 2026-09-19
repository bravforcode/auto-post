"""Tests for NEW endpoints: /social, /reels, POST /content/schedule,
TikTokClient request shape, vector_search sqlite guard.

Contracts asserted here were read from backend/api/social.py,
backend/api/content_engine.py (schedule handler), backend/app/integrations/tiktok.py.
No network / no Redis: Celery .delay/.apply_async are monkeypatched.
"""
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.auth import create_access_token
from backend.app.config import settings
from backend.app.database import AsyncSessionLocal
from backend.models.content_engine import ContentArticle
from backend.models.publish_attempt import PublishAttempt
from backend.models.social import ApprovalAuditLog, SocialPost


# ------------------------------------------------------------------ fixtures
@pytest.fixture()
def client():
    from backend.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture()
def strict(monkeypatch):
    """Strict JWT mode so role tokens are actually honoured (open mode
    short-circuits every request to approver)."""
    monkeypatch.setattr(settings, "jwt_secret", "t" * 32, raising=False)


def _token(role: str, email: str | None = None) -> str:
    return create_access_token(email or f"{role}@test.local", role)


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _make_article(status: str = "draft") -> str:
    async with AsyncSessionLocal() as db:
        row = ContentArticle(
            site="site_a",
            slug=f"test-{uuid.uuid4().hex[:8]}",
            title="t",
            body="b",
            status=status,
        )
        db.add(row)
        await db.commit()
        await db.refresh(row)
        return row.id


async def _audits_for(entity_id: str) -> list[ApprovalAuditLog]:
    async with AsyncSessionLocal() as db:
        rows = (
            (await db.execute(select(ApprovalAuditLog).where(ApprovalAuditLog.entity_id == entity_id)))
            .scalars()
            .all()
        )
        return list(rows)


# --------------------------------------------------------------- social posts
def test_create_social_post_editor_201(client, strict):
    r = client.post(
        "/api/v1/social/posts",
        json={"site": "site_a", "channel": "facebook", "body": "hello"},
        headers=_auth(_token("editor")),
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["id"]
    assert body["status"] == "pending"
    assert body["site"] == "site_a"
    assert body["channel"] == "facebook"
    assert body["body"] == "hello"
    assert body["created_by"] == "editor@test.local"


def test_create_social_post_viewer_403(client, strict):
    r = client.post(
        "/api/v1/social/posts",
        json={"site": "site_a", "channel": "facebook", "body": "nope"},
        headers=_auth(_token("viewer")),
    )
    assert r.status_code == 403


async def test_approve_social_post_and_audit_row(client, strict):
    cr = client.post(
        "/api/v1/social/posts",
        json={"site": "site_b", "channel": "tiktok", "body": "approve me"},
        headers=_auth(_token("editor")),
    )
    pid = cr.json()["id"]
    r = client.patch(f"/api/v1/social/posts/{pid}/approve", headers=_auth(_token("approver")))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved"
    audits = await _audits_for(pid)
    assert len(audits) == 2  # create + approve
    approve = next(a for a in audits if a.action == "approve")
    assert approve.entity_type == "social_post"
    assert approve.from_status == "pending" and approve.to_status == "approved"
    assert approve.actor_email == "approver@test.local"


def test_approve_social_post_missing_404(client, strict):
    r = client.patch(
        f"/api/v1/social/posts/{uuid.uuid4()}/approve", headers=_auth(_token("approver"))
    )
    assert r.status_code == 404


def test_publish_social_pending_rejected_409(client, strict):
    """Status gate fires before any broker contact -> deterministic 409."""
    cr = client.post(
        "/api/v1/social/posts",
        json={"site": "site_a", "channel": "facebook", "body": "not approved"},
        headers=_auth(_token("editor")),
    )
    pid = cr.json()["id"]
    r = client.post(f"/api/v1/social/posts/{pid}/publish", headers=_auth(_token("approver")))
    assert r.status_code == 409
    assert "approved" in r.json()["detail"]


async def test_publish_social_approved_dispatches(client, strict, monkeypatch):
    from backend.tasks.content_engine_tasks import publish_social_task

    calls: list[dict] = []

    def _delay(**kwargs):
        calls.append(kwargs)
        return "sentinel-result"

    monkeypatch.setattr(publish_social_task, "delay", _delay)
    cr = client.post(
        "/api/v1/social/posts",
        json={"site": "site_a", "channel": "facebook", "body": "ship it"},
        headers=_auth(_token("editor")),
    )
    pid = cr.json()["id"]
    client.patch(f"/api/v1/social/posts/{pid}/approve", headers=_auth(_token("approver")))
    r = client.post(f"/api/v1/social/posts/{pid}/publish", headers=_auth(_token("approver")))
    assert r.status_code == 202, r.text
    body = r.json(); assert body["status"] == "queued" and body["dispatched"] is True and body["post_id"] == pid
    assert calls == [{"post_id": pid, "tenant_id": None}]
    actions = [a.action for a in await _audits_for(pid)]
    assert "publish_dispatch" in actions


async def test_multi_tenant_publish_dispatches_caller_tenant(client, strict, monkeypatch):
    from backend.app import config as cfg

    cfg.reset_settings(
        env="development",
        jwt_secret="t" * 32,
        tenant_mode="multi",
    )
    from backend.tasks.content_engine_tasks import publish_reel_task, publish_social_task

    social_calls: list[dict] = []
    reel_calls: list[dict] = []
    monkeypatch.setattr(publish_social_task, "delay", lambda **kw: social_calls.append(kw))
    monkeypatch.setattr(publish_reel_task, "delay", lambda **kw: reel_calls.append(kw))
    # Create endpoints use the same authenticated tenant, so the publish
    # dispatch can be checked without touching provider code.
    from backend.app.auth import create_access_token

    auth = _auth(create_access_token("operator@tenant-a", "approver", tenant_id="tenant-a"))
    social = client.post(
        "/api/v1/social/posts",
        json={"site": "site_a", "channel": "facebook", "body": "tenant dispatch"},
        headers=auth,
    )
    assert social.status_code == 201, social.text
    social_id = social.json()["id"]
    assert client.patch(f"/api/v1/social/posts/{social_id}/approve", headers=auth).status_code == 200
    assert client.post(f"/api/v1/social/posts/{social_id}/publish", headers=auth).status_code == 202

    reel = client.post(
        "/api/v1/reels",
        json={"clip_path": "clips/tenant-a.mp4"},
        headers=auth,
    )
    assert reel.status_code == 201, reel.text
    reel_id = reel.json()["id"]
    assert client.patch(f"/api/v1/reels/{reel_id}/approve", headers=auth).status_code == 200
    assert client.post(f"/api/v1/reels/{reel_id}/publish", headers=auth).status_code == 202

    assert social_calls == [{"post_id": social_id, "tenant_id": "tenant-a"}]
    assert reel_calls == [{"reel_id": reel_id, "tenant_id": "tenant-a"}]


def test_social_list_exposes_server_publish_readiness(client, strict):
    cr = client.post(
        "/api/v1/social/posts",
        json={"site": "site_a", "channel": "facebook", "body": "readiness response"},
        headers=_auth(_token("editor")),
    )
    pid = cr.json()["id"]
    client.patch(f"/api/v1/social/posts/{pid}/approve", headers=_auth(_token("approver")))
    listed = client.get("/api/v1/social/posts", headers=_auth(_token("viewer")))
    item = next(row for row in listed.json()["items"] if row["id"] == pid)
    assert item["publish_ready"] is True
    assert item["publish_blockers"] == []


async def test_duplicate_publish_click_is_suppressed(client, strict, monkeypatch):
    from backend.tasks.content_engine_tasks import publish_social_task

    calls: list[dict] = []
    monkeypatch.setattr(publish_social_task, "delay", lambda **kw: calls.append(kw))
    cr = client.post(
        "/api/v1/social/posts",
        json={"site": "site_a", "channel": "facebook", "body": "duplicate click guard"},
        headers=_auth(_token("editor")),
    )
    pid = cr.json()["id"]
    client.patch(f"/api/v1/social/posts/{pid}/approve", headers=_auth(_token("approver")))
    first = client.post(f"/api/v1/social/posts/{pid}/publish", headers=_auth(_token("approver")))
    second = client.post(f"/api/v1/social/posts/{pid}/publish", headers=_auth(_token("approver")))
    assert first.status_code == 202 and first.json()["dispatched"] is True
    assert second.status_code == 202 and second.json()["already_queued"] is True
    assert calls == [{"post_id": pid, "tenant_id": None}]
    async with AsyncSessionLocal() as db:
        attempts = (await db.execute(
            select(PublishAttempt).where(
                PublishAttempt.entity_type == "social_post",
                PublishAttempt.entity_id == pid,
            )
        )).scalars().all()
    assert len(attempts) == 1


async def test_failed_social_publish_can_be_explicitly_requeued(client, strict, monkeypatch):
    from backend.tasks.content_engine_tasks import publish_social_task

    calls: list[dict] = []
    monkeypatch.setattr(publish_social_task, "delay", lambda **kw: calls.append(kw))
    cr = client.post(
        "/api/v1/social/posts",
        json={"site": "site_a", "channel": "facebook", "body": "retryable publish"},
        headers=_auth(_token("editor")),
    )
    pid = cr.json()["id"]
    client.patch(f"/api/v1/social/posts/{pid}/approve", headers=_auth(_token("approver")))
    first = client.post(f"/api/v1/social/posts/{pid}/publish", headers=_auth(_token("approver")))
    assert first.status_code == 202
    async with AsyncSessionLocal() as db:
        post = (await db.execute(select(SocialPost).where(SocialPost.id == pid))).scalar_one()
        post.status = "failed"
        attempt = (await db.execute(
            select(PublishAttempt).where(PublishAttempt.entity_id == pid)
        )).scalar_one()
        attempt.status = "failed"
        await db.commit()
    second = client.post(f"/api/v1/social/posts/{pid}/publish", headers=_auth(_token("approver")))
    assert second.status_code == 202
    assert second.json()["dispatched"] is True
    assert calls == [
        {"post_id": pid, "tenant_id": None},
        {"post_id": pid, "tenant_id": None},
    ]


# --------------------------------------------------------------------- reels
def test_create_reel_editor_201(client, strict):
    r = client.post(
        "/api/v1/reels",
        json={"clip_path": "clips/demo.mp4", "caption": "hi #reels"},
        headers=_auth(_token("editor")),
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["id"]
    assert body["status"] == "pending"
    assert body["clip_path"] == "clips/demo.mp4"


async def test_approve_reel_pending_to_ready(client, strict):
    cr = client.post("/api/v1/reels", json={"clip_path": "clips/a.mp4"}, headers=_auth(_token("editor")))
    rid = cr.json()["id"]
    r = client.patch(f"/api/v1/reels/{rid}/approve", headers=_auth(_token("approver")))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ready"
    audits = await _audits_for(rid)
    approve = next(a for a in audits if a.action == "approve")
    assert approve.entity_type == "reel"
    assert approve.from_status == "pending" and approve.to_status == "ready"


def test_publish_reel_pending_rejected_409(client, strict):
    cr = client.post("/api/v1/reels", json={"clip_path": "clips/b.mp4"}, headers=_auth(_token("editor")))
    rid = cr.json()["id"]
    r = client.post(f"/api/v1/reels/{rid}/publish", headers=_auth(_token("approver")))
    assert r.status_code == 409


async def test_publish_reel_ready_dispatches(client, strict, monkeypatch):
    from backend.tasks.content_engine_tasks import publish_reel_task

    calls: list[dict] = []
    monkeypatch.setattr(publish_reel_task, "delay", lambda **kw: calls.append(kw))
    cr = client.post("/api/v1/reels", json={"clip_path": "clips/c.mp4"}, headers=_auth(_token("editor")))
    rid = cr.json()["id"]
    client.patch(f"/api/v1/reels/{rid}/approve", headers=_auth(_token("approver")))
    r = client.post(f"/api/v1/reels/{rid}/publish", headers=_auth(_token("approver")))
    assert r.status_code == 202, r.text
    body = r.json(); assert body["status"] == "queued" and body["dispatched"] is True and body["reel_id"] == rid
    assert calls == [{"reel_id": rid, "tenant_id": None}]


# ------------------------------------------------------------ content/schedule
async def test_schedule_viewer_403(client, strict):
    aid = await _make_article("approved")
    r = client.post(
        "/api/v1/content/schedule",
        json={
            "article_id": aid,
            "scheduled_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        },
        headers=_auth(_token("viewer")),
    )
    assert r.status_code == 403


async def test_schedule_draft_article_409(client, strict):
    aid = await _make_article("draft")
    r = client.post(
        "/api/v1/content/schedule",
        json={
            "article_id": aid,
            "scheduled_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        },
        headers=_auth(_token("approver")),
    )
    assert r.status_code == 409
    assert "Only approved" in r.json()["detail"]


async def test_schedule_past_timestamp_422(client, strict):
    aid = await _make_article("approved")
    r = client.post(
        "/api/v1/content/schedule",
        json={
            "article_id": aid,
            "scheduled_at": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
        },
        headers=_auth(_token("approver")),
    )
    assert r.status_code == 422
    assert "future" in r.json()["detail"]


async def test_schedule_future_dispatched(client, strict, monkeypatch):
    from backend.tasks.content_engine_tasks import publish_article_task

    calls: list[dict] = []

    class _StubResult:
        id = "task-1"

    def _apply_async(*, kwargs=None, eta=None, **kw):
        calls.append({"kwargs": kwargs, "eta": eta})
        return _StubResult()

    monkeypatch.setattr(publish_article_task, "apply_async", _apply_async)
    aid = await _make_article("approved")
    eta = datetime.now(UTC) + timedelta(days=1)
    r = client.post(
        "/api/v1/content/schedule",
        json={"article_id": aid, "scheduled_at": eta.isoformat()},
        headers=_auth(_token("approver")),
    )
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "scheduled"
    assert body["dispatched"] is True
    assert body["article_id"] == aid
    assert body["scheduled_at"] == eta.isoformat()
    assert calls and calls[0]["kwargs"] == {"article_id": aid, "tenant_id": None}
    # timestamp persisted on the article row
    async with AsyncSessionLocal() as db:
        row = await db.get(ContentArticle, aid)
        assert row.scheduled_at is not None
    actions = [a.action for a in await _audits_for(aid)]
    assert "schedule" in actions


async def test_schedule_naive_datetime_no_500(client, strict, monkeypatch):
    """Regression (live PG E2E): client sending ISO without timezone used to 500
    on naive-vs-aware comparison. Must be accepted as UTC."""
    from backend.tasks.content_engine_tasks import publish_article_task

    monkeypatch.setattr(
        publish_article_task, "apply_async", lambda **kw: type("R", (), {"id": "t"})()
    )
    aid = await _make_article("approved")
    naive = (datetime.now(UTC) + timedelta(days=1)).replace(tzinfo=None).isoformat()
    r = client.post(
        "/api/v1/content/schedule",
        json={"article_id": aid, "scheduled_at": naive},
        headers=_auth(_token("approver")),
    )
    assert r.status_code == 202, r.text
    assert r.json()["status"] == "scheduled"


async def test_schedule_broker_down_stores_only(client, strict, monkeypatch):
    """Broker failure branch: apply_async raises -> 202 dispatched=false."""
    from backend.tasks.content_engine_tasks import publish_article_task

    def _boom(*a, **kw):
        raise RuntimeError("broker down")

    monkeypatch.setattr(publish_article_task, "apply_async", _boom)
    aid = await _make_article("approved")
    r = client.post(
        "/api/v1/content/schedule",
        json={
            "article_id": aid,
            "scheduled_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        },
        headers=_auth(_token("approver")),
    )
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "scheduled_stored"
    assert body["dispatched"] is False
    assert body["article_id"] == aid
    audits = [a for a in await _audits_for(aid) if a.action == "schedule"]
    assert audits and "dispatch_failed" in (audits[0].review_notes or "")


# ------------------------------------------------------------- TikTokClient
class _FakeResp:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


async def test_tiktok_publish_from_url_request_shape(monkeypatch):
    from backend.app.integrations.tiktok import TikTokClient

    captured: dict = {}

    async def fake_post(self, url, *, headers=None, json=None, **kw):
        captured.update(url=url, headers=headers, json=json)
        return _FakeResp({"data": {"publish_id": "tiktok-123"}})

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    monkeypatch.setattr(settings, "tiktok_privacy_level", "SELF_ONLY", raising=False)
    out = await TikTokClient(access_token="tok-abc").publish_from_url(
        "https://cdn.example.com/clip.mp4", "my title"
    )
    assert out == {"publish_id": "tiktok-123"}
    assert (
        captured["url"]
        == "https://open.tiktokapis.com/v2/post/publish/video/init/"
    )
    assert captured["headers"]["Authorization"] == "Bearer tok-abc"
    assert captured["json"]["source_info"] == {
        "source": "PULL_FROM_URL",
        "video_url": "https://cdn.example.com/clip.mp4",
    }
    assert captured["json"]["post_info"]["privacy_level"] == settings.tiktok_privacy_level
    assert settings.tiktok_privacy_level == "SELF_ONLY"  # safe default intact


async def test_tiktok_publish_api_error_raises(monkeypatch):
    from backend.app.integrations.tiktok import TikTokClient

    async def fake_post(self, url, **kw):
        return _FakeResp({"error": {"code": "invalid_params"}}, status_code=400)

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    with pytest.raises(RuntimeError, match="TikTok init failed"):
        await TikTokClient(access_token="tok").publish_from_url("https://x/v.mp4", "t")


def test_tiktok_client_requires_token(monkeypatch):
    from backend.app.integrations.tiktok import TikTokClient

    monkeypatch.setattr(settings, "tiktok_access_token", "", raising=False)
    with pytest.raises(RuntimeError, match="TIKTOK_ACCESS_TOKEN"):
        TikTokClient()


async def test_tiktok_fetch_status_shape(monkeypatch):
    from backend.app.integrations.tiktok import BASE, TikTokClient

    captured: dict = {}

    async def fake_post(self, url, *, headers=None, json=None, **kw):
        captured.update(url=url, json=json)
        return _FakeResp({"data": {"status": "PUBLISH_COMPLETE"}})

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    out = await TikTokClient(access_token="tok").fetch_status("tiktok-123")
    assert out["data"]["status"] == "PUBLISH_COMPLETE"
    assert captured["url"] == f"{BASE}/status/fetch/"
    assert captured["json"] == {"publish_id": "tiktok-123"}


# ------------------------------------------------------- vector_search guard
async def test_find_duplicate_id_sqlite_guard_returns_none():
    """Non-postgresql dialect must short-circuit to None (never raise)."""
    from backend.app.services.vector_search import find_duplicate_id

    result = await find_duplicate_id("some keyword", "site_a", [0.1] * 1536)
    assert result is None


# ------------------------------------------------- broker-down + reject guard
async def test_generate_broker_down_reverts_keyword(client, strict, monkeypatch):
    """/generate with dead broker must NOT strand keyword as pending."""
    from backend.models.content_engine import ContentKeyword

    def _boom(**kw):
        raise RuntimeError("broker down")

    monkeypatch.setattr(
        "backend.tasks.content_engine_tasks.generate_article_task.delay", _boom
    )
    r = client.post(
        "/api/v1/content/generate",
        json={"keyword": "broker-down-kw", "site": "site_a", "language": "en"},
        headers=_auth(_token("approver")),
    )
    assert r.status_code == 202, r.text
    assert r.json()["dispatched"] is False
    async with AsyncSessionLocal() as db:
        kw = (
            await db.execute(
                select(ContentKeyword).where(ContentKeyword.keyword == "broker-down-kw")
            )
        ).scalars().first()
        assert kw is not None and kw.status == "failed"


def test_reject_published_article_conflicts(client, strict):
    """Rejecting an already-published article must 409, not silently archive."""
    import asyncio

    from backend.models.content_engine import ContentArticle

    async def _seed():
        async with AsyncSessionLocal() as db:
            row = ContentArticle(
                title="rej-guard", slug="rej-guard", body="b",
                site="site_a", language="en", status="published",
            )
            db.add(row)
            await db.commit()
            return row.id

    aid = asyncio.run(_seed())
    try:
        r = client.patch(
            f"/api/v1/content/articles/{aid}/reject",
            json={"review_notes": "should not work"},
            headers=_auth(_token("approver")),
        )
        assert r.status_code == 409
    finally:
        async def _cleanup():
            async with AsyncSessionLocal() as db:
                row = await db.get(ContentArticle, aid)
                if row:
                    await db.delete(row)
                    await db.commit()

        asyncio.run(_cleanup())


