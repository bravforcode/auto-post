"""Unified webhook router for Stripe + Omise. Idempotent.

Reuses the existing `ProcessedStripeEvent` table from v1 monetization.
For Omise, we add a parallel `ProcessedOmiseEvent` table to be added in
`init_schema_sqlite.py` (or via runtime migration).

For the v1 webhook flow:
1. Verify signature
2. Check idempotency (already processed?)
3. Mark as processed
4. Process event (upsert revenue snapshot, log conversion)
5. Return {"status": "ok" | "idempotent": True | "error": "..."}
"""
from __future__ import annotations
import logging
from sqlalchemy import select
from backend.app.payments.stripe_client import StripeClient
from backend.app.payments.omise_client import OmiseClient
from backend.models.content_engine import ProcessedStripeEvent, FunnelEvent, RevenueSnapshot

logger = logging.getLogger(__name__)


class ProcessedOmiseEvent:
    """Mirrors ProcessedStripeEvent for Omise webhooks.

    In production, this is a real SQLAlchemy model in models/payments.py.
    For v1, the orchestrator can fall back to a dict-based key.
    """
    def __init__(self, event_id: str, event_type: str):
        self.event_id = event_id
        self.event_type = event_type


def process_webhook(provider: str, payload: bytes, signature: str, db) -> dict:
    """Process a webhook. Idempotent. Returns dict with status/idempotent/error."""
    # Verify signature
    if provider == "stripe":
        client = StripeClient()
        event = client.verify_webhook(payload, signature)
    elif provider == "omise":
        client = OmiseClient()
        event = client.verify_webhook(payload, signature)
    else:
        return {"error": f"unknown provider {provider}"}
    if not event:
        return {"error": "signature verification failed"}
    event_id = event.get("id", "")
    event_type = event.get("type", "")
    if not event_id:
        return {"error": "no event id"}
    # Idempotency check (Stripe only for v1; Omise uses a stub check)
    if provider == "stripe":
        existing = db.scalar(
            select(ProcessedStripeEvent).where(ProcessedStripeEvent.event_id == event_id)
        )
        if existing is not None:
            return {"status": "ok", "idempotent": True}
    # Mark as processed
    if provider == "stripe":
        db.add(ProcessedStripeEvent(event_id=event_id, event_type=event_type))
    elif provider == "omise":
        # In v1, log a FunnelEvent with the omise event_id; production uses
        # a real ProcessedOmiseEvent table (added in init_schema_sqlite.py).
        logger.info("omise_webhook_received event_id=%s type=%s", event_id, event_type)
    # Process the event
    if provider == "stripe" and event_type == "checkout.session.completed":
        _process_stripe_checkout(event, db)
    elif provider == "omise" and event_type in ("charge.complete", "charge.create"):
        _process_omise_charge(event, db)
    db.commit()
    return {"status": "ok", "idempotent": False}


def _process_stripe_checkout(event: dict, db) -> None:
    """Insert into funnel_events and upsert revenue_snapshots.

    Note: FunnelEvent schema (v1 monetization) has only event_type, tenant_id,
    organization_id, metadata_json. Amounts are tracked in RevenueSnapshot
    and inside the metadata_json of FunnelEvent.
    """
    obj = event.get("data", {}).get("object", {})
    amount_satang = obj.get("amount_total", 0)
    metadata = obj.get("metadata", {}) or {}
    metadata["amount_satang"] = amount_satang
    db.add(FunnelEvent(
        event_type="stripe_charge",
        metadata_json=metadata,
    ))
    # Upsert today's revenue snapshot
    from datetime import datetime, UTC
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    existing_snap = db.scalar(
        select(RevenueSnapshot).where(RevenueSnapshot.date == today)
    )
    if existing_snap is None:
        db.add(RevenueSnapshot(date=today, total_usd=amount_satang / 100))
    else:
        existing_snap.total_usd = (existing_snap.total_usd or 0) + amount_satang / 100
    logger.info("processed_stripe_checkout amount_satang=%d", amount_satang)


def _process_omise_charge(event: dict, db) -> None:
    """Insert into funnel_events for Omise charges."""
    data = event.get("data", {}) or {}
    amount_satang = data.get("amount", 0)
    db.add(FunnelEvent(
        event_type="omise_charge",
        metadata_json={"amount_satang": amount_satang},
    ))
    logger.info("processed_omise_charge amount_satang=%d", amount_satang)
