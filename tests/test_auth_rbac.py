"""Auth + RBAC (spec §2.1) and status-flow (spec §2.3) tests against sqlite."""
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.auth import create_access_token
from backend.app.config import settings
from backend.app.database import AsyncSessionLocal
from backend.models.content_engine import ContentArticle
from backend.models.social import ApprovalAuditLog


@pytest.fixture()
def client():
    from backend.main import app

    with TestClient(app) as c:
        yield c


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


# ---------------------------------------------------------------- open mode
def test_open_mode_flag(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json()["auth"] == "open-dev"


async def test_approve_flow_and_audit_row(client):
    aid = await _make_article("draft")
    r = client.patch(f"/api/v1/content/articles/{aid}/approve", json={"review_notes": "ok"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved"
    audits = await _audits_for(aid)
    assert len(audits) == 1
    assert audits[0].action == "approve"
    assert audits[0].from_status == "draft" and audits[0].to_status == "approved"


async def test_approve_rejects_wrong_status(client):
    aid = await _make_article("published")
    r = client.patch(f"/api/v1/content/articles/{aid}/approve", json={})
    assert r.status_code == 409


async def test_publish_requires_approved(client):
    aid = await _make_article("draft")
    r = client.post(f"/api/v1/content/articles/{aid}/publish")
    assert r.status_code == 409


async def test_full_flow_draft_to_published(client):
    aid = await _make_article("draft")
    assert client.patch(f"/api/v1/content/articles/{aid}/approve", json={}).status_code == 200
    r = client.post(f"/api/v1/content/articles/{aid}/publish")
    assert r.status_code == 200
    assert r.json()["status"] == "published"
    actions = [a.action for a in await _audits_for(aid)]
    assert actions == ["approve", "publish"]


async def test_reject_requires_review_notes(client):
    aid = await _make_article("draft")
    r = client.patch(f"/api/v1/content/articles/{aid}/reject", json={})
    assert r.status_code == 400
    r2 = client.patch(f"/api/v1/content/articles/{aid}/reject", json={"review_notes": "bad"})
    assert r2.status_code == 200
    assert r2.json()["status"] == "archived"


# -------------------------------------------------------------- strict mode
def test_strict_mode_rejects_anonymous(client, monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "t" * 32, raising=False)
    r = client.get("/api/v1/content/stats")
    assert r.status_code == 200  # stats has no auth dep — anonymous OK
    # approve without token -> 401 (dependency runs before handler);
    # fake id is fine: auth failure precedes the 404 lookup
    r2 = client.patch("/api/v1/content/articles/00000000-0000-0000-0000-000000000000/approve", json={})
    assert r2.status_code == 401


def test_viewer_token_cannot_approve(client, monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "t" * 32, raising=False)
    token = create_access_token("viewer@x", "viewer")
    r = client.patch(
        "/api/v1/content/articles/00000000-0000-0000-0000-000000000000/approve",
        json={},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 403


def test_generate_viewer_403(client, monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "t" * 32, raising=False)
    bad = create_access_token("v@x", "viewer")
    r = client.post(
        "/api/v1/content/generate",
        json={"keyword": "k", "site": "site_a"},
        headers={"Authorization": f"Bearer {bad}"},
    )
    assert r.status_code == 403


def test_production_without_jwt_secret_refuses_boot(monkeypatch):
    """Fail-closed guard: open mode must never boot when ENV=production."""
    from backend.main import app

    monkeypatch.setattr(settings, "env", "production", raising=False)
    monkeypatch.setattr(settings, "jwt_secret", "", raising=False)
    with pytest.raises(RuntimeError, match="empty JWT_SECRET"):
        with TestClient(app):
            pass


def test_production_short_jwt_secret_refuses_boot(monkeypatch):
    """Production requires cryptographically sized HMAC secrets."""
    from backend.main import app

    monkeypatch.setattr(settings, "env", "production", raising=False)
    monkeypatch.setattr(settings, "jwt_secret", "too-short", raising=False)
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        with TestClient(app):
            pass


def test_production_empty_jwt_rotation_list_refuses_boot(monkeypatch):
    """Comma-only rotation input must not count as configured auth."""
    from backend.main import app

    monkeypatch.setattr(settings, "env", "production", raising=False)
    monkeypatch.setattr(settings, "jwt_secret", ",,,", raising=False)
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        with TestClient(app):
            pass
