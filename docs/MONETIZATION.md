# MONETIZATION.md — Operator TODO Pin

**Status:** Live — kept in sync with `docs/superpowers/specs/2026-08-30-monetization-design.md`
**Last updated:** 2026-08-30

This file tracks monetization TODOs that **block v1 close** or **block v2 start**. Review this file before declaring v1 done.

---

## v1 BLOCKERS (must close before "v1 success")

- [ ] **DEFERRED: Funnel-side Stripe Checkout Session function** — Audit could not enumerate Vercel `/api/*` (returns 403 for all paths). Funnel **likely** has its own server-side function (no client-side Stripe.js call observed in bundle), but unverified.
  - **How to verify:** Open `https://graxia-os-funnel.vercel.app/p/ai-prompt-pack` in browser → DevTools Network tab → click "Buy" → check what endpoint receives the POST. Should hit a Vercel serverless function like `/api/create-checkout-session` or `/api/stripe/checkout`.
  - **If absent:** Add `POST /api/v1/funnel/checkout-session` in `backend/api/content_engine.py` (was marked DEFERRED in spec §Path 2). Funnel must call auto-post's backend (CORS config needed).
  - **If present:** Nothing to do; document the endpoint URL in this file.

## v1 NICE-TO-HAVE (does not block close)

- [ ] **Operator edits** `seed_affiliate_programs.py` PLACEHOLDER (`https://example.com`) → real affiliate base_url before production traffic
- [ ] Operator edits `automation/content_generator.py` to use operator-specific UTM tags for funnel attribution
- [ ] Configure Stripe Dashboard webhook endpoint (currently only `stripe listen` is for local dev; prod needs the dashboard endpoint + same secret)

## v2 START GATERS (must close before v2)

- [ ] v1 money-success proven: `revenue_30d >= ฿100` real (non-test) Stripe charge
- [ ] Operator signed up for at least 1 affiliate network (Lazada/Shopee/ClickBank/Digistore24 — see `docs/research/archive/2026-08-30-thai-affiliate-networks.md`)
- [ ] Operator has real affiliate IDs to insert into `affiliate_programs` table
- [ ] Decide v2 DB path: stay on SQLite or migrate to Postgres (spec §2.0)
- [ ] If migrating to Postgres: run `alembic upgrade head` (migrations 0001-0008 are async-safe per RUNBOOK §7a)

## Operator credentials needed for v1 (no credential committed)

| Key | Where to get | Used by |
|---|---|---|
| `STRIPE_SECRET_KEY` | Stripe Dashboard → Developers → API keys (test mode for v1) | Step 2 webhook |
| `STRIPE_PUBLISHABLE_KEY` | Same | (Funnel-side, not auto-post) |
| `STRIPE_WEBHOOK_SECRET` | `stripe listen --forward-to localhost:8000/api/v1/funnel/stripe-webhook` (dev) / Stripe Dashboard (prod) | Step 2 webhook |
| `JWT_SECRET` | `openssl rand -hex 32` (any 32+ char secret) | All mutator endpoints |

## Operator decisions deferred (ask before v1 close)

- [ ] Confirm Step 6 uses Stripe TEST-mode only (recommended) or LIVE-mode with $1
- [ ] Confirm Step 7 ($5 Meta ad) is acceptable cost; or skip and rely on organic only
- [ ] Confirm whether to keep v1 on SQLite or migrate to Postgres for cleaner ops
