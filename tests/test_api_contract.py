"""API contract tests — shapes ContentEngine.tsx depends on."""
import pytest
from fastapi.testclient import TestClient


def _token(c: TestClient, role: str) -> dict:
    r = c.post("/api/v1/auth/token", json={"email": "dev@local", "role": role})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture()
def strict(monkeypatch):
    """Strict JWT mode so 401/403 are actually enforced (open mode short-circuits to approver)."""
    from backend.app.config import settings

    monkeypatch.setattr(settings, "jwt_secret", "test-api-contract-jwt-secret-0123456789abcdef0123456789", raising=False)


def test_stats_flat_shape():
    with TestClient(__import__("backend.main", fromlist=["app"]).app) as c:
        r = c.get("/api/v1/content/stats")
        assert r.status_code == 200
        body = r.json()
        for key in ("published_articles", "pending_review", "traffic_30d", "clicks_30d", "revenue_30d"):
            assert key in body, f"missing {key} — ContentEngine.tsx expects it"


def test_articles_list_shape():
    from backend.main import app

    with TestClient(app) as c:
        r = c.get("/api/v1/content/articles", params={"status": "draft"})
        assert r.status_code == 200
        body = r.json()
        assert {"total", "items"} <= set(body)
        assert isinstance(body["items"], list)


def test_keywords_crud_roundtrip():
    from backend.main import app

    with TestClient(app) as c:
        editor = _token(c, "editor")
        approver = _token(c, "approver")
        r = c.post(
            "/api/v1/content/keywords",
            json={"keyword": "ai tools", "site": "site_a", "language": "en"},
            headers=editor,
        )
        assert r.status_code == 201, r.text
        kid = r.json()["id"]
        assert c.get(f"/api/v1/content/keywords/{kid}", headers=editor).status_code == 200
        assert (
            c.patch(f"/api/v1/content/keywords/{kid}", json={"priority": 9}, headers=editor).status_code == 200
        )
        assert c.delete(f"/api/v1/content/keywords/{kid}", headers=approver).status_code == 204


def _hdr(role: str) -> dict:
    """Mint a token directly — /auth/token refuses in strict mode by design."""
    from backend.app.auth import create_access_token

    return {"Authorization": f"Bearer {create_access_token(f'{role}@test.local', role)}"}


def test_keyword_mutations_reject_anonymous_and_viewer(strict):
    """RBAC guard (audit finding #1): content mutators must not be anonymous."""
    from backend.main import app

    with TestClient(app) as c:
        assert c.post("/api/v1/content/keywords", json={"keyword": "x", "site": "site_a"}).status_code == 401
        assert (
            c.post(
                "/api/v1/content/keywords",
                json={"keyword": "x", "site": "site_a"},
                headers=_hdr("viewer"),
            ).status_code
            == 403
        )
        assert (
            c.post(
                "/api/v1/content/keywords",
                json={"keyword": "x", "site": "site_a"},
                headers=_hdr("editor"),
            ).status_code
            == 201
        )


def test_article_patch_cannot_bypass_approval_anonymously(strict):
    """Audit finding #1 exploit chain: anon PATCH status->published must be 401."""
    from backend.main import app

    with TestClient(app) as c:
        r = c.post(
            "/api/v1/content/articles",
            json={"title": "t", "slug": "t-slug", "body": "b", "site": "site_a", "language": "en"},
            headers=_hdr("editor"),
        )
        assert r.status_code == 201, r.text
        aid = r.json()["id"]
        anon = c.patch(f"/api/v1/content/articles/{aid}", json={"status": "published"})
        assert anon.status_code == 401
        # editor may edit fields but approval still requires the approve endpoint
        ok = c.patch(f"/api/v1/content/articles/{aid}", json={"title": "t2"}, headers=_hdr("editor"))
        assert ok.status_code == 200 and ok.json()["status"] != "published"
