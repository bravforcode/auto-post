"""Omise payment client. Thai PromptPay, cards, TrueMoney, LINE Pay, Atome.

For recurring billing in Thailand: use Omise Direct Debit (10 THB flat per charge).
Stripe + PromptPay cannot auto-charge subscriptions.

Env:
    OMISE_PUBLIC_KEY — pkey_test_... or pkey_live_...
    OMISE_SECRET_KEY — skey_test_... or skey_live_...

Note: the `omise` Python SDK is optional. If not installed, the client
falls back to graceful "OMISE SDK not installed" errors. To install:
    pip install omise
"""
from __future__ import annotations
import os
import logging
from typing import Any

logger = logging.getLogger(__name__)

try:
    import omise  # type: ignore
    _OMISE_AVAILABLE = True
except ImportError:
    omise = None  # type: ignore
    _OMISE_AVAILABLE = False

# Fees (per research file, 2026):
# PromptPay: 1.65% (no VAT)
# Cards: 3.65% + 7% VAT = ~3.91% effective
# TrueMoney: 2.65% + 7% VAT
# LINE Pay: 3.65% + 7% VAT
# Atome: 6% + 7% VAT
# Bank transfer <= 2M THB: 20 THB flat + 7% VAT


class OmiseClient:
    def __init__(self):
        self.public_key = os.getenv("OMISE_PUBLIC_KEY", "")
        self.secret_key = os.getenv("OMISE_SECRET_KEY", "")
        if self.secret_key and _OMISE_AVAILABLE:
            omise.api_secret = self.secret_key

    def create_promptpay_charge(
        self, *, amount_satang: int, description: str = "Auto-post payment",
    ) -> dict:
        """Create a PromptPay charge. Returns QR code URL for customer to scan."""
        if not self.secret_key:
            return {"id": None, "qr_url": None, "error": "OMISE_SECRET_KEY not set"}
        if not _OMISE_AVAILABLE:
            return {"id": None, "qr_url": None, "error": "omise SDK not installed (pip install omise)"}
        try:
            charge = omise.Charge.create(
                amount=amount_satang,
                currency="THB",
                source={"type": "promptpay"},
                description=description,
            )
            qr_url = charge.source.scannable_code.image.download_uri if charge.source.scannable_code else None
            return {"id": charge.id, "qr_url": qr_url, "amount": amount_satang, "error": None}
        except Exception as exc:
            return {"id": None, "qr_url": None, "error": str(exc)[:500]}

    def create_card_charge(
        self, *, amount_satang: int, card_token: str, description: str = "Auto-post payment",
    ) -> dict:
        """Charge a pre-tokenized card (Omise.js handles PCI scope)."""
        if not self.secret_key:
            return {"id": None, "error": "OMISE_SECRET_KEY not set"}
        if not _OMISE_AVAILABLE:
            return {"id": None, "error": "omise SDK not installed (pip install omise)"}
        try:
            charge = omise.Charge.create(
                amount=amount_satang,
                currency="THB",
                source=card_token,  # token from Omise.js frontend
                description=description,
            )
            return {
                "id": charge.id, "status": charge.status,
                "amount": charge.amount, "error": None,
            }
        except Exception as exc:
            return {"id": None, "error": str(exc)[:500]}

    def create_customer(self, *, email: str, description: str = "") -> dict:
        """Create a customer record for recurring billing."""
        if not self.secret_key:
            return {"id": None, "error": "OMISE_SECRET_KEY not set"}
        if not _OMISE_AVAILABLE:
            return {"id": None, "error": "omise SDK not installed (pip install omise)"}
        try:
            customer = omise.Customer.create(email=email, description=description)
            return {"id": customer.id, "email": customer.email, "error": None}
        except Exception as exc:
            return {"id": None, "error": str(exc)[:500]}

    def create_recurring_charge(
        self, *, customer_id: str, amount_satang: int, description: str = "Subscription",
    ) -> dict:
        """Recurring charge via saved customer (Thai direct debit pattern)."""
        if not self.secret_key:
            return {"id": None, "error": "OMISE_SECRET_KEY not set"}
        if not _OMISE_AVAILABLE:
            return {"id": None, "error": "omise SDK not installed (pip install omise)"}
        try:
            charge = omise.Charge.create(
                amount=amount_satang,
                currency="THB",
                customer=customer_id,
                description=description,
            )
            return {"id": charge.id, "status": charge.status, "error": None}
        except Exception as exc:
            return {"id": None, "error": str(exc)[:500]}

    def verify_webhook(self, payload: bytes, signature_header: str) -> dict | None:
        """Verify Omise webhook signature. Returns event dict or None on invalid sig."""
        # Omise uses HMAC-SHA256 with the secret key
        if not self.secret_key:
            return None
        try:
            import hmac
            import hashlib
            import json
            expected = hmac.new(
                self.secret_key.encode(), payload, hashlib.sha256
            ).hexdigest()
            if not hmac.compare_digest(expected, signature_header):
                return None
            return json.loads(payload.decode())
        except Exception as exc:
            logger.warning("omise_webhook_verify_failed err=%s", exc)
            return None
