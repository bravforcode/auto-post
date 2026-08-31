"""Test Stripe client (Checkout, subscriptions, webhook verify)."""
import os


def test_stripe_client_uses_test_key(monkeypatch):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_fake")
    from backend.app.payments.stripe_client import StripeClient
    client = StripeClient()
    assert client.api_key == "sk_test_fake"


def test_create_checkout_session_returns_url_when_no_key():
    """No key -> returns error dict, doesn't call stripe API."""
    from backend.app.payments.stripe_client import StripeClient
    client = StripeClient()
    client.api_key = ""
    result = client.create_checkout_session(
        amount_satang=10000, currency="thb",
        success_url="https://example.com/success",
        cancel_url="https://example.com/cancel",
        metadata={"product": "test"},
    )
    assert result["id"] is None
    assert "STRIPE_SECRET_KEY" in (result["error"] or "")


def test_create_subscription_no_key():
    from backend.app.payments.stripe_client import StripeClient
    client = StripeClient()
    client.api_key = ""
    result = client.create_subscription(customer_id="cus_123", price_id="price_123")
    assert result["id"] is None


def test_verify_webhook_no_secret_returns_none(monkeypatch):
    monkeypatch.delenv("STRIPE_WEBHOOK_SECRET", raising=False)
    from backend.app.payments.stripe_client import StripeClient
    client = StripeClient()
    client.webhook_secret = ""
    result = client.verify_webhook(b"{}", "t=123,v1=abc")
    assert result is None


def test_stripe_api_version_constant():
    """2026 latest version per research file."""
    from backend.app.payments.stripe_client import STRIPE_API_VERSION
    assert STRIPE_API_VERSION == "2026-08-26.dahlia"
