"""Tests for FunnelEvent and ProcessedStripeEvent models.

Added in Task 2 of monetization v1 plan:
- FunnelEvent: analytics events from the Vercel-hosted funnel SPA
  (lead_capture, view_product, etc.).
- ProcessedStripeEvent: Stripe webhook event-id dedup table (idempotency).
"""
import pytest


def test_funnel_event_table_in_metadata():
    from backend.models.content_engine import FunnelEvent
    from backend.app.database import Base
    assert "funnel_events" in Base.metadata.tables
    cols = {c.name for c in Base.metadata.tables["funnel_events"].columns}
    expected = {"id", "tenant_id", "event_type", "organization_id", "metadata_json", "created_at"}
    assert expected <= cols, f"missing columns: {expected - cols}"


def test_processed_stripe_event_table_in_metadata():
    from backend.models.content_engine import ProcessedStripeEvent
    from backend.app.database import Base
    assert "processed_stripe_events" in Base.metadata.tables
    cols = {c.name for c in Base.metadata.tables["processed_stripe_events"].columns}
    expected = {"event_id", "event_type", "created_at"}
    assert expected <= cols, f"missing columns: {expected - cols}"


def test_processed_stripe_event_id_is_pk():
    from backend.models.content_engine import ProcessedStripeEvent
    from backend.app.database import Base
    table = Base.metadata.tables["processed_stripe_events"]
    pk_cols = [c.name for c in table.primary_key.columns]
    assert pk_cols == ["event_id"]


@pytest.fixture
async def db_session():
    """Fresh sqlite schema per test; yields AsyncSession bound to it.

    Mirrors the `seeded_db` pattern from tests/test_audit_retention.py so
    we don't have to touch the shared conftest for a single new test.
    """
    from backend.app.database import AsyncSessionLocal, Base, engine

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as session:
        yield session


async def test_funnel_event_round_trip(db_session):
    from backend.models.content_engine import FunnelEvent
    from datetime import UTC, datetime
    import uuid

    ev = FunnelEvent(
        id=str(uuid.uuid4()),
        event_type="lead_capture",
        organization_id="00000000-0000-0000-0000-000000000001",
        metadata_json={"source": "test", "email": "x@y.z"},
        created_at=datetime.now(UTC),
    )
    db_session.add(ev)
    await db_session.commit()
    found = await db_session.get(FunnelEvent, ev.id)
    assert found is not None
    assert found.event_type == "lead_capture"
    assert found.metadata_json == {"source": "test", "email": "x@y.z"}