"""Tests for /api/v1/funnel/events endpoint.

Added in Task 4 of monetization v1 plan.
The funnel SPA at graxia-os-funnel.vercel.app POSTs to this endpoint.
"""
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport

from backend.main import app


# Mirror the `db_session` pattern from tests/test_funnel_models.py so we don't
# touch the shared conftest for a single new test file. ASGITransport in
# httpx 0.28 does not trigger FastAPI's lifespan by default, so we manually
# create_all the metadata for the (single, shared per-session) sqlite test DB.
@pytest_asyncio.fixture
async def ac():
    from backend.app.database import AsyncSessionLocal, Base, engine

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.mark.asyncio
async def test_funnel_events_accepts_known_type(ac):
    r = await ac.post("/api/v1/funnel/events", json={
        "organization_id": "00000000-0000-0000-0000-000000000001",
        "event_type": "lead_capture",
        "metadata_json": {"source": "exit_intent_popup", "email": "x@y.z"},
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok"
    # lead_capture is not a monetization event
    assert body.get("monetization") is False


@pytest.mark.asyncio
async def test_funnel_events_unknown_type_is_200_skip(ac):
    """Forward-compat: funnel may add new event types we don't know yet."""
    r = await ac.post("/api/v1/funnel/events", json={
        "organization_id": "00000000-0000-0000-0000-000000000001",
        "event_type": "future_event_type_we_dont_know",
        "metadata_json": {"foo": "bar"},
    })
    assert r.status_code == 200
    body = r.json()
    assert body["status"] in ("ok", "skipped")
    assert body.get("monetization") is False


@pytest.mark.asyncio
async def test_funnel_events_purchase_type_marks_monetization(ac):
    """purchase event_type should return monetization=true (forward-compat)."""
    r = await ac.post("/api/v1/funnel/events", json={
        "organization_id": "00000000-0000-0000-0000-000000000001",
        "event_type": "purchase",
        "metadata_json": {"amount_thb": 149, "product_slug": "ai-prompt-pack"},
    })
    assert r.status_code == 200
    assert r.json().get("monetization") is True


@pytest.mark.asyncio
async def test_funnel_events_persists_row(ac):
    """Verify the FunnelEvent row actually lands in the DB."""
    from sqlalchemy import select
    from backend.models.content_engine import FunnelEvent
    from backend.app.database import AsyncSessionLocal

    r = await ac.post("/api/v1/funnel/events", json={
        "organization_id": "00000000-0000-0000-0000-000000000001",
        "event_type": "view_product",
        "metadata_json": {"product_slug": "ai-prompt-pack"},
    })
    assert r.status_code == 200

    async with AsyncSessionLocal() as s:
        result = await s.execute(
            select(FunnelEvent).where(FunnelEvent.event_type == "view_product")
        )
        rows = result.scalars().all()
    assert len(rows) >= 1
    # The most recent one should have the metadata we sent
    assert rows[-1].organization_id == "00000000-0000-0000-0000-000000000001"
    assert rows[-1].metadata_json == {"product_slug": "ai-prompt-pack"}