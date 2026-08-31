"""Stripe payment client. Test mode by default.

Env:
    STRIPE_SECRET_KEY — sk_test_... or sk_live_...
    STRIPE_WEBHOOK_SECRET — whsec_... (for webhook signature verification)

2026 API version: 2026-08-26.dahlia (current as of research).
"""
from __future__ import annotations
import os
import logging
import stripe
from typing import Any

logger = logging.getLogger(__name__)

# 2026 Stripe API version
STRIPE_API_VERSION = "2026-08-26.dahlia"


class StripeClient:
    def __init__(self):
        self.api_key = os.getenv("STRIPE_SECRET_KEY", "")
        if self.api_key:
            stripe.api_key = self.api_key
            stripe.api_version = STRIPE_API_VERSION
        self.webhook_secret = os.getenv("STRIPE_WEBHOOK_SECRET", "")

    def create_checkout_session(
        self, *, amount_satang: int, currency: str = "thb",
        success_url: str, cancel_url: str, metadata: dict | None = None,
        product_name: str = "Auto-post product",
    ) -> dict:
        """Create a Stripe Checkout Session. Returns {id, url}."""
        if not self.api_key:
            return {"id": None, "url": None, "error": "STRIPE_SECRET_KEY not set"}
        try:
            session = stripe.checkout.Session.create(
                payment_method_types=["card", "promptpay"],
                line_items=[{
                    "price_data": {
                        "currency": currency,
                        "unit_amount": amount_satang,
                        "product_data": {"name": product_name},
                    },
                    "quantity": 1,
                }],
                mode="payment",
                success_url=success_url,
                cancel_url=cancel_url,
                metadata=metadata or {},
            )
            return {"id": session.id, "url": session.url, "error": None}
        except Exception as exc:
            logger.error("stripe_checkout_failed err=%s", exc)
            return {"id": None, "url": None, "error": str(exc)[:500]}

    def create_subscription(
        self, *, customer_id: str, price_id: str, metadata: dict | None = None,
    ) -> dict:
        """Create a recurring subscription."""
        if not self.api_key:
            return {"id": None, "error": "STRIPE_SECRET_KEY not set"}
        try:
            sub = stripe.Subscription.create(
                customer=customer_id, items=[{"price": price_id}], metadata=metadata or {},
            )
            return {"id": sub.id, "status": sub.status, "error": None}
        except Exception as exc:
            return {"id": None, "error": str(exc)[:500]}

    def verify_webhook(self, payload: bytes, signature_header: str) -> dict | None:
        """Verify Stripe webhook signature. Returns event dict or None on invalid sig."""
        if not self.webhook_secret:
            logger.warning("stripe_webhook_secret_not_set")
            return None
        try:
            event = stripe.Webhook.construct_event(payload, signature_header, self.webhook_secret)
            return dict(event)
        except stripe.error.SignatureVerificationError:
            return None
        except Exception as exc:
            logger.warning("stripe_webhook_verify_failed err=%s", exc)
            return None
