"""Tests for /go/<slug> affiliate redirect endpoint.

Added in Task 6 of monetization v1 plan.
- Validates slug with ^[a-z0-9-]{1,64}$ (prevents open-redirect)
- Looks up AffiliateProgram with status='active'
- Returns 302 + logs AffiliateClick on hit
- Returns 404 on bad slug or inactive/missing program
"""
import uuid
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import async_sessionmaker

from backend.main import app


@pytest_asyncio.fixture
async def db_session():
    """Fresh sqlite schema per test, yields AsyncSession."""
    from backend.app.database import Base, engine

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session


@pytest_asyncio.fixture
async def client():
    """ASGI client (no follow_redirects) for /go/<slug> redirect tests."""
    from backend.app.database import Base, engine

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", follow_redirects=False) as ac:
        yield ac


@pytest.mark.asyncio
async def test_go_redirect_with_active_program_returns_302(client, db_session):
    """Active program + valid slug -> 302 + click row."""
    from backend.models.content_engine import AffiliateProgram

    p = AffiliateProgram(
        id=str(uuid.uuid4()),
        slug="test-slug",
        name="Test Program",
        base_url="https://example.com",
        status="active",
    )
    db_session.add(p)
    await db_session.commit()

    r = await client.get("/go/test-slug")
    assert r.status_code == 302, r.text
    assert r.headers["location"] == "https://example.com"

    # Click row written
    from sqlalchemy import select
    from backend.models.content_engine import AffiliateClick
    from backend.app.database import engine

    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as s:
        result = await s.execute(
            select(AffiliateClick).where(AffiliateClick.program_slug == "test-slug")
        )
        rows = result.scalars().all()
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_go_redirect_unknown_slug_returns_404(client):
    r = await client.get("/go/does-not-exist")
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_go_redirect_path_traversal_rejected(client):
    """Slug with `..` or `/` must NOT match the regex -> 404."""
    # URL-encoded `..` — FastAPI may or may not decode; either way must 404
    r = await client.get("/go/..%2Fetc%2Fpasswd")
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_go_redirect_special_chars_rejected(client):
    """Slug with uppercase, dots, or other non-allowed chars must 404."""
    for bad_slug in ["Test-Slug", "test_slug", "test.slug", "test%20slug", "x" * 65]:
        r = await client.get(f"/go/{bad_slug}")
        assert r.status_code == 404, f"slug {bad_slug!r} should 404, got {r.status_code}"


@pytest.mark.asyncio
async def test_go_redirect_inactive_program_returns_404(client, db_session):
    """Inactive program (status != 'active') must NOT redirect."""
    from backend.models.content_engine import AffiliateProgram

    p = AffiliateProgram(
        id=str(uuid.uuid4()),
        slug="paused-slug",
        name="Paused",
        base_url="https://example.com",
        status="paused",  # not "active" -> must not redirect
    )
    db_session.add(p)
    await db_session.commit()

    r = await client.get("/go/paused-slug")
    assert r.status_code == 404
