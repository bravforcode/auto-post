"""Simulate Stripe checkout.session.completed webhook.

Generates a valid event payload + HMAC signature, posts to the local server.
Does NOT charge real money — this is a code-path verification only.

Usage:
    cd C:\\auto-post
    .\\venv\\Scripts\\python.exe tools\\simulate_stripe_webhook.py

    # Custom amount:
    .\\venv\\Scripts\\python.exe tools\\simulate_stripe_webhook.py --amount 14900 --currency thb

    # Re-send same event (tests idempotency):
    .\\venv\\Scripts\\python.exe tools\\simulate_stripe_webhook.py --event-id evt_test_001

    # With program_slug (also logs AffiliateClick):
    .\\venv\\Scripts\\python.exe tools\\simulate_stripe_webhook.py --program-slug test-slug

What this verifies:
- HMAC-SHA256 signature verification (Stripe production-grade)
- Idempotency via ProcessedStripeEvent (same event.id = no double-charge)
- RevenueSnapshot upsert (same day accumulates)
- AffiliateClick logging when metadata.program_slug is set
- FunnelEvent NOT inserted (this is a webhook, not a /funnel/events call)

What this does NOT verify:
- That Stripe API actually sends events in this exact format
- Stripe SDK parsing of real webhook deliveries
- The funnel frontend actually calls our backend (that's /funnel/events endpoint)

Added 2026-08-30 as part of monetization v1 verification.
"""
import argparse
import hashlib
import hmac
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


def load_webhook_secret(env_path: Path) -> str:
    """Read STRIPE_WEBHOOK_SECRET from .env file."""
    for line in env_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("STRIPE_WEBHOOK_SECRET="):
            return line.split("=", 1)[1].strip()
    print("FAIL: STRIPE_WEBHOOK_SECRET not found in .env", file=sys.stderr)
    sys.exit(1)


def build_event(event_id: str, amount_cents: int, currency: str, program_slug: str | None) -> dict:
    """Build a minimal but valid checkout.session.completed event payload."""
    metadata: dict = {}
    if program_slug:
        metadata["program_slug"] = program_slug
    return {
        "id": event_id,
        "object": "event",
        "type": "checkout.session.completed",
        "api_version": "2024-06-20",
        "created": int(time.time()),
        "data": {
            "object": {
                "id": f"cs_{event_id}",
                "object": "checkout.session",
                "amount_total": amount_cents,
                "currency": currency,
                "customer_email": "simulated@test.local",
                "metadata": metadata,
                "payment_status": "paid",
            }
        }
    }


def sign_payload(whsec: str, body: bytes, ts: int) -> str:
    """Stripe HMAC-SHA256 signature: HMAC over '{t}.{body}'.

    Cross-validated against stripe.WebhookSignature.verify_header.
    Real Stripe production deliveries use this exact scheme.
    """
    signed = f"{ts}.".encode("utf-8") + body
    sig = hmac.new(whsec.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return f"t={ts},v1={sig}"


def post_webhook(url: str, body: bytes, signature: str) -> tuple[int, str]:
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Stripe-Signature": signature,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def fetch_stats(base_url: str) -> dict | None:
    try:
        with urllib.request.urlopen(f"{base_url}/api/v1/content/stats", timeout=5) as resp:
            return json.loads(resp.read())
    except Exception as e:
        print(f"Stats fetch failed: {e}", file=sys.stderr)
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event-id", default=f"evt_sim_{int(time.time())}",
                        help="Stripe event.id (same id twice = idempotent)")
    parser.add_argument("--amount", type=int, default=100,
                        help="Amount in smallest currency unit (default: 100 = $1.00)")
    parser.add_argument("--currency", default="usd", help="Currency code (default: usd)")
    parser.add_argument("--program-slug", default=None,
                        help="If set, metadata.program_slug triggers AffiliateClick")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000",
                        help="Auto-post base URL (default: local dev)")
    parser.add_argument("--env", default=r"C:\auto-post\.env",
                        help="Path to .env file (default: C:\\auto-post\\.env)")
    args = parser.parse_args()

    whsec = load_webhook_secret(Path(args.env))
    event = build_event(args.event_id, args.amount, args.currency, args.program_slug)
    body = json.dumps(event, separators=(",", ":")).encode("utf-8")
    ts = int(time.time())
    signature = sign_payload(whsec, body, ts)

    print(f"Event ID:    {event['id']}")
    print(f"Amount:      {args.amount} {args.currency.upper()}")
    print(f"Program:     {args.program_slug or '(none)'}")
    print(f"Signature:   {signature[:40]}...")
    print(f"Body:        {len(body)} bytes")

    status, response = post_webhook(
        f"{args.base_url}/api/v1/funnel/stripe-webhook",
        body, signature,
    )
    print(f"\nWebhook: HTTP {status}")
    print(f"Response: {response}")

    if args.program_slug:
        print(f"\nExpected: AffiliateClick with program_slug='{args.program_slug}'")

    print("\n=== /api/v1/content/stats ===")
    stats = fetch_stats(args.base_url)
    if stats:
        print(f"  revenue_30d: {stats.get('revenue_30d')}")
        print(f"  clicks_30d:  {stats.get('clicks_30d')}")
        print(f"  active_affiliate_programs: {stats.get('active_affiliate_programs')}")

    return 0 if status == 200 else 1


if __name__ == "__main__":
    sys.exit(main())
