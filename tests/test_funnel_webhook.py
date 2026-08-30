"""Tests for /api/v1/funnel/stripe-webhook endpoint.

Added in Task 5 of monetization v1 plan.
- Verifies HMAC-SHA256 signature
- Idempotency via ProcessedStripeEvent dedup
- On checkout.session.completed: upserts RevenueSnapshot
- On metadata.program_slug: logs AffiliateClick
"""
import hashlib
import hmac
import json
import time

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport

from backend.main import app
from backend.app.config import settings


def _stripe_signature(body: bytes, secret: str, ts: int | None = None) -> str:
    """Build a real Stripe-Signature header for testing.

    Stripe 15.x removed `stripe.Webhook.generate_test_header`, so we compute
    the v1 HMAC ourselves (matches `WebhookSignature.verify_header` in
    stripe.Webhook).
    """
    if ts is None:
        ts = int(time.time())
    signed_payload = f"{ts}.".encode() + body
    digest = hmac.new(secret.encode(), signed_payload, hashlib.sha256).hexdigest()
    return f"t={ts},v1={digest}"


@pytest_asyncio.fixture
async def ac():
    """ASGI client + create_all metadata. Mirrors test_funnel_events_endpoint."""
    from backend.app.database import AsyncSessionLocal, Base, engine

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
def stripe_secret(monkeypatch):
    """Configure STRIPE_WEBHOOK_SECRET for the test."""
    secret = "whsec_test_secret_for_unit_testing"
    monkeypatch.setattr(settings, "stripe_webhook_secret", secret)
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", secret)
    return secret


@pytest.mark.asyncio
async def test_webhook_valid_signature_inserts_revenue(ac, stripe_secret):
    payload = {
        "id": "evt_test_001",
        "type": "checkout.session.completed",
        "data": {"object": {
            "id": "cs_test_001",
            "amount_total": 14900,  # 149 THB in satang
            "currency": "thb",
            "metadata": {},
        }},
    }
    body = json.dumps(payload).encode()
    sig = _stripe_signature(body, stripe_secret)

    r = await ac.post(
        "/api/v1/funnel/stripe-webhook",
        content=body,
        headers={"Stripe-Signature": sig, "Content-Type": "application/json"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ok"

    from sqlalchemy import select
    from backend.models.content_engine import RevenueSnapshot
    from backend.app.database import AsyncSessionLocal
    async with AsyncSessionLocal() as s:
        result = await s.execute(select(RevenueSnapshot))
        rows = result.scalars().all()
    assert len(rows) == 1
    assert float(rows[0].total_revenue) == 149.0  # 14900 satang / 100 = 149 THB


@pytest.mark.asyncio
async def test_webhook_bad_signature_returns_400(ac, stripe_secret):
    body = b'{"id":"evt_x","type":"checkout.session.completed"}'
    r = await ac.post(
        "/api/v1/funnel/stripe-webhook",
        content=body,
        headers={"Stripe-Signature": "t=1,v1=deadbeef00000000"},
    )
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_webhook_duplicate_event_id_is_idempotent(ac, stripe_secret):
    """Stripe retries on 5xx — same event.id twice should result in 1 row."""
    payload = {
        "id": "evt_dup_001",
        "type": "checkout.session.completed",
        "data": {"object": {"id": "cs_dup_001", "amount_total": 29900, "currency": "thb", "metadata": {}}},
    }
    body = json.dumps(payload).encode()
    sig = _stripe_signature(body, stripe_secret)

    r1 = await ac.post("/api/v1/funnel/stripe-webhook", content=body,
                        headers={"Stripe-Signature": sig, "Content-Type": "application/json"})
    r2 = await ac.post("/api/v1/funnel/stripe-webhook", content=body,
                        headers={"Stripe-Signature": sig, "Content-Type": "application/json"})
    assert r1.status_code == 200
    assert r2.status_code == 200
    # Second response should mark idempotent
    assert r2.json().get("idempotent") is True

    from sqlalchemy import select, func
    from backend.models.content_engine import RevenueSnapshot
    from backend.app.database import AsyncSessionLocal
    async with AsyncSessionLocal() as s:
        count = await s.scalar(select(func.count()).select_from(RevenueSnapshot))
    assert count == 1


@pytest.mark.asyncio
async def test_webhook_with_program_slug_logs_affiliate_click(ac, stripe_secret):
    """If metadata.program_slug is set, log an AffiliateClick."""
    payload = {
        "id": "evt_affiliate_001",
        "type": "checkout.session.completed",
        "data": {"object": {
            "id": "cs_affiliate_001",
            "amount_total": 49900,  # 499 THB
            "currency": "thb",
            "metadata": {"program_slug": "test-slug"},
        }},
    }
    body = json.dumps(payload).encode()
    sig = _stripe_signature(body, stripe_secret)

    r = await ac.post(
        "/api/v1/funnel/stripe-webhook",
        content=body,
        headers={"Stripe-Signature": sig, "Content-Type": "application/json"},
    )
    assert r.status_code == 200, r.text

    from sqlalchemy import select
    from backend.models.content_engine import AffiliateClick
    from backend.app.database import AsyncSessionLocal
    async with AsyncSessionLocal() as s:
        result = await s.execute(
            select(AffiliateClick).where(AffiliateClick.program_slug == "test-slug")
        )
        rows = result.scalars().all()
    assert len(rows) == 1
    # session_id should be the checkout session id (cs_*)
    assert rows[0].session_id == "cs_affiliate_001"


@pytest.mark.asyncio
async def test_webhook_missing_secret_returns_error(monkeypatch):
    """No STRIPE_WEBHOOK_SECRET configured should return error, not crash."""
    monkeypatch.setattr(settings, "stripe_webhook_secret", "")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "")

    # Use a fresh transport (no need for create_all here — endpoint should short-circuit)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        body = b'{"id":"evt_no_secret","type":"checkout.session.completed"}'
        sig = "t=1,v1=deadbeef"
        r = await client.post(
            "/api/v1/funnel/stripe-webhook",
            content=body,
            headers={"Stripe-Signature": sig},
        )
    # Spec allows either 500 or 200 with status="error"
    assert r.status_code in (200, 500)
    if r.status_code == 200:
        assert r.json().get("status") == "error"
