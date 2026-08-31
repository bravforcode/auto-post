"""Test Omise client (PromptPay + cards + Thai direct debit)."""
import os


def test_omise_client_reads_keys(monkeypatch):
    monkeypatch.setenv("OMISE_PUBLIC_KEY", "pkey_test_fake")
    monkeypatch.setenv("OMISE_SECRET_KEY", "skey_test_fake")
    from backend.app.payments.omise_client import OmiseClient
    client = OmiseClient()
    assert client.public_key == "pkey_test_fake"
    assert client.secret_key == "skey_test_fake"


def test_create_promptpay_no_key_returns_error():
    from backend.app.payments.omise_client import OmiseClient
    client = OmiseClient()
    client.secret_key = ""
    result = client.create_promptpay_charge(amount_satang=10000)
    assert result["id"] is None
    assert "OMISE_SECRET_KEY" in (result["error"] or "")


def test_create_card_no_key():
    from backend.app.payments.omise_client import OmiseClient
    client = OmiseClient()
    client.secret_key = ""
    result = client.create_card_charge(amount_satang=5000, card_token="tok_test")
    assert result["id"] is None


def test_create_customer_no_key():
    from backend.app.payments.omise_client import OmiseClient
    client = OmiseClient()
    client.secret_key = ""
    result = client.create_customer(email="test@example.com")
    assert result["id"] is None


def test_create_recurring_charge_no_key():
    from backend.app.payments.omise_client import OmiseClient
    client = OmiseClient()
    client.secret_key = ""
    result = client.create_recurring_charge(customer_id="cus_test", amount_satang=10000)
    assert result["id"] is None


def test_verify_webhook_no_key():
    from backend.app.payments.omise_client import OmiseClient
    client = OmiseClient()
    client.secret_key = ""
    assert client.verify_webhook(b"{}", "abc") is None


def test_verify_webhook_valid_signature(monkeypatch):
    """HMAC-SHA256 of body with secret key as the key."""
    import hmac
    import hashlib
    monkeypatch.setenv("OMISE_SECRET_KEY", "test_secret")
    from backend.app.payments.omise_client import OmiseClient
    client = OmiseClient()
    payload = b'{"id":"evt_test","data":{}}'
    expected_sig = hmac.new(b"test_secret", payload, hashlib.sha256).hexdigest()
    result = client.verify_webhook(payload, expected_sig)
    assert result is not None
    assert result["id"] == "evt_test"


def test_verify_webhook_bad_signature(monkeypatch):
    monkeypatch.setenv("OMISE_SECRET_KEY", "test_secret")
    from backend.app.payments.omise_client import OmiseClient
    client = OmiseClient()
    result = client.verify_webhook(b"{}", "wrong_signature")
    assert result is None
