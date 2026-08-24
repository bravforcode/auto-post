"""API contract tests — shapes ContentEngine.tsx depends on."""
from fastapi.testclient import TestClient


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
        r = c.post(
            "/api/v1/content/keywords",
            json={"keyword": "ai tools", "site": "site_a", "language": "en"},
        )
        assert r.status_code == 201, r.text
        kid = r.json()["id"]
        assert c.get(f"/api/v1/content/keywords/{kid}").status_code == 200
        assert (
            c.patch(f"/api/v1/content/keywords/{kid}", json={"priority": 9}).status_code == 200
        )
        assert c.delete(f"/api/v1/content/keywords/{kid}").status_code == 204
