# Conversion Funnel — Operator Runbook

## What this layer does
Captures the money side of the content pipeline: payment processing, affiliate tracking, landing pages, analytics, and compliance.

## Setup

### Payments — Stripe (international cards + PromptPay)
1. Sign up at https://dashboard.stripe.com
2. Get test keys at https://dashboard.stripe.com/test/apikeys
3. Get webhook secret at https://dashboard.stripe.com/test/webhooks
4. Env: `STRIPE_SECRET_KEY=sk_test_...`, `STRIPE_WEBHOOK_SECRET=whsec_...`
5. Webhook URL: `https://auto-post-th.fly.dev/api/v1/payments/webhook/stripe`

### Payments — Omise (Thai PromptPay/cards/TrueMoney/LINE Pay, recurring)
1. Sign up at https://dashboard.omise.co
2. Get test keys
3. Env: `OMISE_PUBLIC_KEY=pkey_test_...`, `OMISE_SECRET_KEY=skey_test_...`
4. For subscriptions, set up direct debit (Thai only)
5. Webhook URL: `https://auto-post-th.fly.dev/api/v1/payments/webhook/omise`
6. **Note:** `omise` Python SDK is optional — `pip install omise` if you want the full SDK

### Affiliate programs
Run: `python scripts/seed_affiliate_programs.py` to seed 10 default programs (Shopee TH, Lazada TH, Kit, Jasper, ElevenLabs, AWeber, Awin, PartnerStack, Hostinger, DigitalOcean).

To add more: insert into `affiliate_programs` table directly, or use the admin UI (out of scope for v1).

### Analytics — Plausible (self-hosted, PDPA-friendly)
1. Self-host: `docker run -p 8000:8000 plausible/analytics` (or use https://plausible.io paid)
2. Env: `PLAUSIBLE_URL=https://plausible.yourdomain.com`, `PLAUSIBLE_DOMAIN=auto-post-th.fly.dev`
3. No cookie banner needed (Plausible is cookieless by default)

### Compliance
- **PDPA:** already wired. User can request data export or deletion via `/api/v1/compliance/export` and `/api/v1/compliance/delete` (endpoints in v2).
- **FTC disclosure:** auto-appended when `has_affiliate=True` in content payload.

## Endpoints (added in this plan)

- `POST /api/v1/payments/checkout` — create Stripe Checkout session
- `POST /api/v1/payments/webhook/stripe` — Stripe webhook
- `POST /api/v1/payments/webhook/omise` — Omise webhook
- `GET /p/<slug>` — product landing page
- `GET /l/<slug>` — lead magnet landing page
- `GET /success` — post-checkout success page
- `GET /api/v1/compliance/export?user_id=X` — PDPA data export
- `POST /api/v1/compliance/delete` — PDPA data deletion

## Fees (verified from research)

| Provider | Fee | Recurring |
|----------|-----|-----------|
| Stripe cards | 2.9% + 1.30 THB | Yes (Subscriptions) |
| Stripe PromptPay | 1.65% | No (no auto-charge for subs) |
| Omise PromptPay | 1.65% | Yes (Direct Debit 10 THB flat) |
| Omise cards | 3.65% + VAT | Yes |
| Omise TrueMoney | 2.65% + VAT | Yes |
| Omise LINE Pay | 3.65% + VAT | Yes |
| Omise Atome | 6% + VAT | Yes |

For TH-market recurring subscriptions: use Omise Direct Debit (Stripe PromptPay cannot auto-charge).

## Affiliate commissions (verified from research)

| Program | Commission | Recurring | Cookie |
|---------|-----------|-----------|--------|
| Kit (ConvertKit) | 50% Y1, 10-20% lifetime | Yes | 90d |
| Jasper | 30% | 12mo | 14d |
| ElevenLabs | up to 22% | 12mo | 60d |
| AWeber | 30-50% lifetime | Yes | 365d |
| Hostinger | 40%+ one-time | No | 30d |
| DigitalOcean | 10% | 12mo | 30d |
| Shopee TH | 1-8% | No | 7d |
| Lazada TH | 2-10% | No | 7d |

## A/B testing
v1 uses hash-based assignment (deterministic per user). For production scale (10K+ users), upgrade to GrowthBook (open source, warehouse-native, free).

## Tax
Thai VAT 7% if revenue > 1.8M THB/year. Register for VAT and use Stripe Tax or manual calculation.

## Known limitations
- v1 has 10 affiliate programs seeded. Add more via SQL or admin UI.
- No real-time affiliate network API integration. Conversions are recorded from network postbacks (webhooks from Shopee/Lazada affiliate dashboards, or Stripe subscription events for Kit).
- A/B test is hash-based, not GrowthBook (which requires feature flag service).
- Plausible requires self-hosting (plausible.io is paid SaaS).
- 1:1 currency conversion assumed (production needs exchange rate API).
- FunnelEvent schema (v1) doesn't have a `value_usd` column — amounts stored in `metadata_json`.
