"""Stats endpoint: real counts from PG (regression).

Before this fix, /api/v1/content/stats returned 0 for traffic_30d even
when ContentArticle.views_30d was populated, and used only revenue_snapshots
for revenue_30d — missing affiliate_revenue on published articles. pending_review
counted only `draft` status, not `draft` + `review`.
"""
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient

TEST_SECRET = "test-stats-secret-" + uuid.uuid4().hex
os.environ["JWT_SECRET"] = TEST_SECRET
os.environ.setdefault("ENV", "development")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")


@pytest.fixture
async def seeded_client():
    from backend.main import app
    from backend.app import config as cfg
    from backend.app.database import Base, AsyncSessionLocal, engine

    cfg.reset_settings(env="development", jwt_secret=TEST_SECRET)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    # Seed: 1 published article with views_30d=42 and affiliate_revenue=10.50,
    # 1 draft article (pending review), 1 review article (pending review),
    # 1 approved article (NOT pending review).
    now = datetime.now(UTC)
    from backend.models.content_engine import ContentArticle

    async with AsyncSessionLocal() as s:
        s.add_all([
            ContentArticle(
                site="site_a", slug="pub", title="Pub", body="x",
                language="en", content_type="article",
                status="published", published_at=now - timedelta(days=1),
                views_30d=42, affiliate_revenue=10.50,
            ),
            ContentArticle(
                site="site_a", slug="draft", title="Dr", body="x",
                language="en", content_type="article",
                status="draft",
            ),
            ContentArticle(
                site="site_a", slug="review", title="Rv", body="x",
                language="en", content_type="article",
                status="review",
            ),
            ContentArticle(
                site="site_a", slug="app", title="Ap", body="x",
                language="en", content_type="article",
                status="approved",
            ),
        ])
        await s.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    await engine.dispose()


async def test_stats_traffic_30d_uses_views_column(seeded_client):
    r = await seeded_client.get("/api/v1/content/stats")
    assert r.status_code == 200
    body = r.json()
    assert body["traffic_30d"] == 42, (
        f"traffic_30d should be sum of views_30d, got {body['traffic_30d']}"
    )


async def test_stats_revenue_30d_includes_affiliate(seeded_client):
    r = await seeded_client.get("/api/v1/content/stats")
    body = r.json()
    # No revenue_snapshots seeded, but published article has
    # affiliate_revenue=10.50 — should show up in revenue_30d.
    assert body["revenue_30d"] == 10.50, (
        f"revenue_30d should include affiliate_revenue from published articles, "
        f"got {body['revenue_30d']}"
    )


async def test_stats_pending_review_counts_draft_plus_review(seeded_client):
    r = await seeded_client.get("/api/v1/content/stats")
    body = r.json()
    # 1 draft + 1 review = 2 pending review (NOT the approved one).
    assert body["pending_review"] == 2, (
        f"pending_review should be draft+review, got {body['pending_review']}"
    )
    assert body["approved_articles"] == 1
    assert body["published_articles"] == 1


async def test_stats_articles_today_includes_recently_created(seeded_client):
    r = await seeded_client.get("/api/v1/content/stats")
    body = r.json()
    assert body["articles_today"] == 4, "all 4 seeded articles were just created"
