"""Rate limiting regression tests (TDD).

Hits the live ASGI app via httpx. In strict JWT mode the /auth/token
endpoint is disabled (only the IdP issues tokens), so we mint test
tokens via backend.app.auth.create_access_token and send them as
Authorization: Bearer.

Strategy: each test mints its own token (separate rate-limit bucket per
source IP) and verifies that slowapi's limit machinery actually fires.
Tests use unique emails per token so the JWT_SECRET signing doesn't
collide with other test suites.
"""
import os
import uuid

import pytest
from httpx import ASGITransport, AsyncClient

# Set JWT_SECRET BEFORE importing the app so require_role goes through real
# auth path (rather than open-mode dev@local/approver bypass).
TEST_SECRET = "test-rate-limit-secret-" + uuid.uuid4().hex
os.environ["JWT_SECRET"] = TEST_SECRET
os.environ["ENV"] = "development"
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")


def _mint_token(role: str = "approver") -> str:
    from backend.app.auth import create_access_token

    return create_access_token(f"rl-{uuid.uuid4().hex[:6]}@test.local", role)


@pytest.fixture
async def client():
    from backend.main import app
    from backend.app import config as cfg
    from backend.app.database import Base, engine

    cfg.reset_settings(env="development", jwt_secret=TEST_SECRET)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    await engine.dispose()


async def test_burst_triggers_429_on_write_route(client):
    """A small burst beyond 30/minute produces at least one 429."""
    headers = {"Authorization": f"Bearer {_mint_token('approver')}"}
    statuses: list[int] = []
    for i in range(35):
        r = await client.post(
            "/api/v1/content/articles",
            json={
                "site": "site_a",
                "slug": f"burst-{i}-{uuid.uuid4().hex[:6]}",
                "title": f"burst {i}",
                "body": "x",
                "language": "en",
                "content_type": "article",
            },
            headers=headers,
        )
        statuses.append(r.status_code)
    n_429 = sum(1 for s in statuses if s == 429)
    assert n_429 > 0, (
        f"expected at least one 429 in a 35-request burst, got statuses={statuses}"
    )


async def test_get_endpoints_not_rate_limited(client):
    """A small read-only burst remains below the shared application cap."""
    for _ in range(10):
        r = await client.get("/api/v1/content/stats")
        assert r.status_code != 429, "read-only endpoint got rate limited"


async def test_different_endpoints_share_global_bucket(client, monkeypatch):
    """The application limiter bucket is shared across endpoint paths."""
    from backend.app.rate_limit import limiter

    # Lower only the test's application group, avoiding 200 slow SQLite-backed
    # HTTP calls while preserving the production cap of 200/minute.
    limiter._limiter.storage.reset()
    group = limiter._application_limits[0]
    monkeypatch.setattr(group, "_LimitGroup__limit_provider", "5/minute")
    statuses: list[int] = []
    for i in range(8):
        endpoint = "/api/v1/content/stats" if i % 2 == 0 else "/api/v1/content/articles"
        r = await client.get(endpoint)
        statuses.append(r.status_code)
    n_429 = sum(1 for s in statuses if s == 429)
    assert n_429 > 0, (
        "expected one shared application-bucket 429 across two endpoints; "
        f"statuses={statuses}"
    )
