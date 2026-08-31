"""Test unified webhook router (Stripe + Omise, idempotent)."""
import os


def test_stripe_webhook_processed_idempotently(monkeypatch):
    """Same event_id twice -> second call returns idempotent=True."""
    from backend.app.payments import webhook_router
    from backend.app.payments.stripe_client import StripeClient

    fake_event = {"id": "evt_abc", "type": "checkout.session.completed", "data": {"object": {}}}

    # Stub StripeClient.verify_webhook to return our event
    def _fake_verify(self, payload, sig):
        return fake_event
    monkeypatch.setattr(StripeClient, "verify_webhook", _fake_verify)

    # Mock db with scalar() returning None first (not seen), then existing
    seen = {"called": 0}
    class _Row:
        event_id = "evt_abc"
        total_usd = 0.0
    class _DB:
        def scalar(self, q):
            seen["called"] += 1
            if seen["called"] == 1:
                return None  # first call: not seen
            return _Row()  # subsequent calls: seen
        def add(self, x): pass
        def commit(self): pass

    # First call: process
    r1 = webhook_router.process_webhook("stripe", b"{}", "sig", _DB())
    assert r1["status"] == "ok"
    assert r1["idempotent"] is False
    # Second call: idempotent
    r2 = webhook_router.process_webhook("stripe", b"{}", "sig", _DB())
    assert r2["idempotent"] is True


def test_unknown_provider_returns_error():
    from backend.app.payments.webhook_router import process_webhook
    db = type("DB", (), {})()
    r = process_webhook("unknown", b"{}", "sig", db)
    assert "unknown provider" in r.get("error", "")


def test_stripe_invalid_signature_returns_error(monkeypatch):
    from backend.app.payments import webhook_router
    from backend.app.payments.stripe_client import StripeClient
    def _bad(self, payload, sig): return None
    monkeypatch.setattr(StripeClient, "verify_webhook", _bad)
    db = type("DB", (), {})()
    r = webhook_router.process_webhook("stripe", b"{}", "bad_sig", db)
    assert "signature" in r.get("error", "").lower()


def test_omise_charge_complete_processed(monkeypatch):
    from backend.app.payments import webhook_router
    from backend.app.payments.omise_client import OmiseClient
    fake_event = {"id": "evt_omise_1", "type": "charge.complete", "data": {"amount": 10000}}
    def _fake(self, payload, sig): return fake_event
    monkeypatch.setattr(OmiseClient, "verify_webhook", _fake)

    added = []
    class _DB:
        def scalar(self, q): return None
        def add(self, x): added.append(x)
        def commit(self): pass
    r = webhook_router.process_webhook("omise", b"{}", "sig", _DB())
    assert r["status"] == "ok"
    # Should have added a FunnelEvent for the omise charge
    assert any(getattr(x, "event_type", "") == "omise_charge" for x in added)


def test_event_without_id_returns_error(monkeypatch):
    from backend.app.payments import webhook_router
    from backend.app.payments.stripe_client import StripeClient
    def _no_id(self, payload, sig): return {"type": "x", "data": {}}
    monkeypatch.setattr(StripeClient, "verify_webhook", _no_id)
    db = type("DB", (), {})()
    r = webhook_router.process_webhook("stripe", b"{}", "sig", db)
    assert "no event id" in r.get("error", "")
