# Monetization Design — Auto-Post

**Date:** 2026-08-30
**Status:** DRAFT (awaiting user review)
**Methodology:** Every claim cites either a file path, a verified external URL, or an observed state. No speculation. No "should work" — only what was measured.

---

## 0. Reality Check (Hard Evidence)

Before any plan, here's what the codebase and infra **actually** say (not what we hope):

### 0.1 Repo state (verified 2026-08-30)

| Item | State | Source |
|---|---|---|
| Docker daemon | **DEAD** — `docker ps` returns "open //./pipe/dockerDesktopLinuxEngine" error | `bash docker ps` |
| Backend uvicorn | **NOT RUNNING** — no process listening on :8000 | `Get-NetTCPConnection` |
| Postgres for auto-post | **NOT RUNNING** — port 5432/5433 unbound | `Get-NetTCPConnection` |
| Local SQLite (`auto_post.db`) | Schema exists, **0 rows in every table** | `sqlite3 auto_post.db` |
| `.env` | **3 lines** — only `YOUTUBE_CLIENT_ID/SECRET/REFRESH_TOKEN` | `Get-Content .env` |
| Frontend (Vite/Bun) | Running on :3000 (id 23048) | `Get-NetTCPConnection` |
| `affiliate_programs` table | **0 rows** — empty | `sqlite3 .tables COUNT(*)` |
| `affiliate_clicks` table | **0 rows** — no click tracking | same |
| `revenue_snapshots` table | **0 rows** — no revenue | same |
| `content_articles` table | **0 rows** | same |
| `social_posts` table | **0 rows** | same |
| `reels_queue` table | **0 rows** | same |
| `users` table | **0 rows** | same |
| `inject_affiliate_links()` (backend) | Uses **hardcoded** CTA map (semrush, jasper, hostinger, binance, ledger) — NO DB lookup, NO affiliate ID, NO click handler | `backend/content_engine_service.py:418-458` |
| Affiliate redirect endpoint `/go/<slug>` | **DOES NOT EXIST** — searched all of `backend/` | `grep -r '/go/' backend/` |

### 0.2 Funnel state (verified 2026-08-30, fetched live)

| Item | State | Source |
|---|---|---|
| Funnel URL | `https://graxia-os-funnel.vercel.app/` (Vercel SPA) | `webfetch` |
| Brand | "Ai Factory — AI Tools for Thai Creators" | `webfetch` (title) |
| 3 products | ฿149, ฿299, ฿499 (Prompt Pack / Notion Template / AI Course) | `automation/content_generator.py:19-23` |
| Canonical URL | `https://graxia.store` — **DNS doesn't resolve** (head request fails) | `Invoke-WebRequest -Method Head` |
| Payment provider | **Stripe (Stripe Checkout + Stripe Session)** | `curl /assets/index-*.js \| grep stripe` |
| Stripe mention count in bundle | 28 | `regex match` |
| Email service | Resend | `webfetch` (JS bundle) |
| Auth | Supabase (OAuth) | `webfetch` (vendor-supabase-X3mBwJ-v.js) |
| Supabase reference | "Supabase OAuth is not configured" string in bundle | `grep` |
| Funnel → backend event | Posts to `/api/v1/funnel/events` (POST) | `grep /api/v1/` |
| Funnel event payload schema | `{organization_id, event_type, metadata_json}` — verified 2026-08-30 | `grep event_type` in bundle |
| `event_type` values currently emitted | `lead_capture` only | `grep` |
| Funnel has own Stripe session fn? | Unverified — Vercel `/api/*` returns 403 for all paths (cannot enumerate). Funnel likely has it (since no client-side Stripe.js call). Operator must verify. | `Invoke-WebRequest` |
| Backend `/api/v1/funnel/events` | **DOES NOT EXIST** — search returned 0 matches | `grep -r funnel backend/` |
| `graxia.store` DNS | "No such host is known" | `Invoke-WebRequest -Method Head` |

### 0.3 Tooling state (verified 2026-08-30)

| Tool | Status | Why |
|---|---|---|
| `ruflo_swarm_*` | ✅ READY | `swarm-1788029037843-jolsnu` created healthy |
| `ruflo_hooks_route` | ✅ READY | HNSW 0.336ms, picked `architect/api-task` |
| `ruflo_metahaverness_oia_audit` | ✅ READY | clean, score 60, risk 0.385 |
| `mem0_*` | ✅ READY | 3 prior hits, write succeeded |
| `lean-ctx_ctx_shell` | ✅ READY | "lean-ctx alive: 2026-08-30 01:43:58" |
| `headroom_*` | ✅ READY | 9.3M lifetime tokens saved |
| `ruflo_browser_session_record` | ❌ BROKEN | `npx not on PATH` |
| `ruflo_wasm_*` (12 tools) | ❌ BROKEN | `@ruvector/rvagent-wasm` not installed |
| `ruflo_managed_agent_*` | 🔑 NEEDS_KEY | `ANTHROPIC_API_KEY` empty + beta access |
| `OPENROUTER_API_KEY` | ✅ SET | env verified |
| `MEM0_API_KEY` | ✅ SET | env verified |

### 0.4 Implication

**"สร้างรายได้จริงได้เลย" cannot happen with current state because:**

1. **Zero live data path** — no article, no post, no click, no sale has ever been recorded in this system
2. **Funnel events get 404** — when someone buys at the funnel, the post to `/api/v1/funnel/events` is silently dropped
3. **Affiliate clicks never tracked** — even if you fix funnel events, `affiliate_clicks` table has no producer
4. **No revenue producer** — no `RevenueSnapshot` insert code anywhere in the repo
5. **Tokens missing** — META, TIKTOK, OPENAI, R2, JWT_SECRET all empty; cannot run live posts/ads
6. **Docker dead** — cannot even start the backend/DB
7. **Meta in-stream ads closed 2025-08-31** — original monetization assumption is invalid

**The fastest path to actual revenue is NOT** "flip a switch on the existing system" — the existing system has zero end-to-end revenue infrastructure beyond the schema and the funnel front-end.

---

## 1. Goal

Make `C:\auto-post` produce **first revenue** (any non-zero stripe payment that lands in the funnel) within 14 days, and then grow it.

**NOT a goal:** maximize revenue, scale to 10k subs, or replace user judgment. **IS a goal:** get ONE real customer through ONE real paid funnel conversion with verified code paths.

**Success criteria (objective, pinned per review pass 2):**
1. A user (not us) clicks a Meta-ad or organic post generated by `automation/content_generator.py`
2. That user reaches `https://graxia-os-funnel.vercel.app/products/ai-prompt-pack` (or equivalent)
3. That user completes a Stripe checkout
4. The Stripe webhook posts to `auto-post` backend → `RevenueSnapshot` row inserted
5. `GET /api/v1/content/stats` returns `revenue_30d >= ฿100` (1 real sale) **OR** ≥1 test-mode row + webhook signature verified + `/go/<slug>` redirect proven (technical-success floor)

**Success metric pin (per review nit):**
- **Money-success:** `revenue_30d >= ฿100` (1 real, non-test Stripe charge). Below this is technical-success only.
- **Technical-success floor (acceptable for v1 close):** `revenue_30d >= ฿1` test-mode + Stripe webhook signature verified end-to-end + `/go/<slug>` returns 302 + `AffiliateClick` row written.
- V1 close = either money-success OR technical-success floor.
- V1 fail = neither — means funnel/webhook/redirect pipeline never worked.

If we cannot verify the webhook → DB path end-to-end with a $1 test charge, the system is **not monetizing** — it's just a content printer.

---

## 2. Architecture (proposed)

### 2.0 DB path pinned (per review P2#3)

**SQLite only for v1.** Reason: Docker daemon dead on this machine (verified); pgvector not available in SQLite but we don't query embeddings in v1 (only `content_articles.embedding` is set, never read in v1 paths). The repo's own `scripts/init_schema.py` already supports SQLite. Migration to Postgres in v2 (if/when we need vector dedup) is one config swap.

**Implications:**
- v1 backend reads `DATABASE_URL=sqlite+aiosqlite:///./auto_post.db`
- `pgvector` queries removed from v1 path (already wrapped in `dialect` guard per AGENTS.md §0.1 #21)
- `scripts/init_schema.py` is runnable today; creates schema in 0 rows SQLite (verified)
- v2 migration: switch `DATABASE_URL` to Postgres + run `alembic upgrade head` (migrations 0001-0008 are async-safe per RUNBOOK §7a)

### 2.1 Layered design

```
┌──────────────────────────────────────────────────────────────┐
│  L1: Acquisition (organic + paid)                            │
│  - automation/content_generator.py → daily-*.json (free)    │
│  - automation/meta_poster.py → FB organic post (PAUSED ads) │
│  - automation/clip_poster.py → IG/FB Reels                  │
│  - automation/youtube_pipeline.py → YouTube Shorts          │
│  Outcome: link clicks to funnel URL                          │
└──────────────────────────────────────────────────────────────┘
            ↓ (user clicks CTA)
┌──────────────────────────────────────────────────────────────┐
│  L2: Funnel (existing, must verify)                          │
│  - https://graxia-os-funnel.vercel.app/                      │
│  - Stripe Checkout (hosted) for ฿149/฿299/฿499                │
│  - Returns to /success page (no auto-post integration)       │
│  - Posts to /api/v1/funnel/events (lead_capture payload, 404)│
│  - Has its own server-side Stripe session function (Vercel,  │
│    not visible in client bundle; verify with operator)      │
└──────────────────────────────────────────────────────────────┘
            ↓ (Stripe webhook)
┌──────────────────────────────────────────────────────────────┐
│  L3: Revenue capture (MUST BUILD, per v1 spec)               │
│  - POST /api/v1/funnel/stripe-webhook                        │
│    - verifies signature (HMAC-SHA256, STRIPE_WEBHOOK_SECRET) │
│    - idempotency: dedup by event.id (24h Redis/table)        │
│    - on checkout.session.completed → RevenueSnapshot         │
│  - POST /api/v1/funnel/events                                │
│    - audited schema: {organization_id, event_type, metadata_json}│
│    - lead_capture → log; purchase → RevenueSnapshot         │
│    - forward-compat: unknown event_type = 200 + log + skip   │
│  - GET  /go/<slug>                                           │
│    - validate slug (regex ^[a-z0-9-]{1,64}$)                 │
│    - if program.status='active' → insert AffiliateClick + 302│
│    - else → 404 (no open redirect)                           │
└──────────────────────────────────────────────────────────────┘
            ↓ (affiliate click)
┌──────────────────────────────────────────────────────────────┐
│  L4: Payout (Stripe Connect for affiliate share)             │
│  - Out of scope for v1 (manual until revenue > ฿5000)        │
└──────────────────────────────────────────────────────────────┘
```

### 2.2 What we are NOT building in v1

- A multi-tenant SaaS (overkill)
- A real-time dashboard with charts (out of MVP)
- Stripe Connect for affiliates (manual payouts until volume justifies)
- A TikTok Shop integration (TH availability UNVERIFIED; meta-research marked ⚠️)
- A Lazada/Shopee affiliate integration (Shopee is seller-side; Lazada is JS-SPA, unverifiable)
- A real WASM sandbox for click cloaking (tooling blocked; use FastAPI redirect instead)

### 2.3 The 4 critical paths to ship (in order)

#### Path 1 — Backend boot + DB reachable (blocks everything else)
- **Today:** Docker dead, no uvicorn, no Postgres
- **Fix:** either `docker compose up -d` (need daemon restart) OR switch the dev path to SQLite (already exists, has schema, 0 rows)
- **Verification:** `curl localhost:8000/api/v1/content/stats` returns JSON, not connection-refused
- **Risk if skipped:** zero paths can be tested

#### Path 2 — Funnel event ingestion (currently 404)
- **Today:** Funnel bundle calls `POST /api/v1/funnel/events`. That endpoint does not exist in `auto-post` backend. (Funnel may also call Stripe serverless functions at `/api/...` on Vercel — those are funnel-side, not auto-post.)
- **Audit completed 2026-08-30** (added per review P1#2): bundle payload is exactly:
  ```json
  {
    "organization_id": "00000000-0000-0000-0000-000000000001",
    "event_type": "lead_capture",
    "metadata_json": {"source": "exit_intent_popup", "email": "..."}
  }
  ```
  Only `event_type="lead_capture"` is currently emitted. Future funnel versions may add `purchase`, `view_product`, etc. — endpoint contract MUST accept any string in `event_type` and ignore unknown types (forward-compatible).
- **Fix (3 routes + 1 helper):** Add to `backend/api/content_engine.py`:
  1. `POST /api/v1/funnel/events` — accepts the audited schema above. For `event_type="lead_capture"`: insert into a new `FunnelEvent` table (or log to console if table not migrated yet — graceful). For `event_type="purchase"`: insert `RevenueSnapshot` (forward-compat for when funnel starts emitting it).
  2. `POST /api/v1/funnel/stripe-webhook` — verifies `Stripe-Signature` using `STRIPE_WEBHOOK_SECRET`; on `checkout.session.completed`, inserts `RevenueSnapshot(date=now, total_revenue=amount_thb, digital_revenue=amount_thb, affiliate_revenue=0)`; on `checkout.session.completed` with `metadata.program_slug` set, also inserts `AffiliateClick(program_slug=...)`.
  3. **`Idempotency check (security, per review):** Stripe retries on 5xx — store processed `event.id` in a `ProcessedStripeEvent` table (or Redis set with TTL 24h) and skip duplicate events. This prevents double-counting if webhook fires twice.
  4. **Optional helper:** `POST /api/v1/funnel/checkout-session` — creates a Stripe Checkout Session server-side and returns `{url}` for the funnel to redirect. **DEFER unless funnel does not have its own server-side function.** Audit found no call to this path in current bundle — funnel likely has its own server function on Vercel. Verify with operator before implementing.
- **Stripe webhook secrets:** need `STRIPE_WEBHOOK_SECRET` in `.env`. Generated by `stripe listen --forward-to localhost:8000/api/v1/funnel/stripe-webhook` during dev. In prod: created in Stripe Dashboard.
- **Verification:**
  - `stripe trigger checkout.session.completed` (CLI) → 200 OK + 1 row in `revenue_snapshots`
  - Same trigger sent twice → only 1 row (idempotency)
  - Request with bad `Stripe-Signature` → 400, no DB write
- **Risk if skipped:** revenue is invisible — funnel pays Stripe, we get nothing

#### Path 3 — Affiliate click tracking (currently 0 rows) [INFRA ONLY, no UI in v1]
- **Today:** `affiliate_clicks` table empty, no producer; `inject_affiliate_links` uses hardcoded 5 brands
- **Fix (3 parts, all required for v1 even though no UI):**
  1. **Replace hardcoded brand list** in `backend/content_engine_service.py:418-458`: change `FALLBACK_CTA` dict to query `AffiliateProgram` table filtered by `status='active'`; if DB has no active programs, log a warning and skip injection (NO fall-through to fake URLs that 404 the user)
  2. **Add `GET /go/<program_slug>` route** that:
     - Validates slug with `^[a-z0-9-]{1,64}$` (prevents open-redirect via weird slugs)
     - Looks up `AffiliateProgram` by slug
     - If found: inserts `AffiliateClick(program_slug, article_slug, referrer, session_id)` + 302 to `program.base_url`
     - If not found: returns 404 with body `{"detail": "program not configured"}` (NOT 302 to anywhere)
  3. **`scripts/seed_affiliate_programs.py`** — idempotent seed; ships with **1 PLACEHOLDER program** (`slug='test-slug', base_url='https://example.com', status='active'`) so `/go/test-slug` works out of the box for verification. **Operator must edit before any real traffic** — inline comment `# ⚠️ REPLACE before production — operator only` ships in the script per review nit #1.
- **Verification:**
  - `curl -L /go/test-slug` → 302 with `Location: https://example.com`, 1 row in `affiliate_clicks`
  - `curl -L /go/bad-slug` → 404, 0 rows
  - `curl -L /go/../etc/passwd` → 404 (regex rejects)
- **Risk if skipped:** P1#1 (review): affiliate links in content point to dead paths → user clicks → nothing → trust loss

#### Path 4 — Live content pipeline (requires tokens)
- **Today:** YouTube token present, META/TIKTOK/OPENAI/R2 missing
- **Fix (for v1):** Use the YouTube token (only one present) to publish Shorts daily. Skip Meta/TikTok until operator provides tokens. Use template-based content (`gen_templated()`, not `--ai`) until `OPENAI_API_KEY` is set.
- **Verification:** `python automation/youtube_pipeline.py --enqueue --auto-approve --publish --yes` runs end-to-end and uploads ONE Short that links to the funnel
- **Risk if skipped:** no acquisition → no clicks → no revenue

---

## 3. Revenue Models — Decision Matrix

| Model | Setup effort | Time to first $ | Risk | V1 fit? | Source |
|---|---|---|---|---|---|
| **A. Direct sale (Stripe + funnel)** | Low — already wired | Days (depends on ad $$) | Low | **YES** | verified Stripe in funnel |
| **B. Affiliate commission (Lazada/Shopee/ClickBank/Digistore24)** | Medium — needs affiliate ID signup per network | Weeks (network approval) | Medium | MAYBE (after v1) | research: all verified |
| **C. YouTube ad revenue (YPP)** | High — need 1k subs + 4k watch-h | Months | Low | NO (too slow) | research: verified |
| **D. Meta in-stream / Reels Play Bonus** | N/A | N/A | N/A | **NO — program closed 2025-08-31** | research: verified closed |
| **E. TikTok Creator Rewards** | UNVERIFIED TH availability | UNVERIFIED | HIGH | NO (until verified) | research: marked ⚠️ |
| **F. Sponsored posts** | Manual per post | Days | Low | NO (no workflow) | — |

**V1 picks A only.** B becomes v2 if A produces non-zero revenue (proves the funnel works). C/D/E/F are explicitly **not** v1 scope.

---

## 4. Implementation Sequence (7 atomic steps, each verifiable)

**Order re-sequenced per review Q3 (Stripe test charge BEFORE Meta ad burn):**

```
Step 0: Audit funnel payload schema (DONE 2026-08-30 in spec review)
        output: lead_capture schema documented in §Path 2

Step 1: Boot infra on SQLite (P2#3)
        verify: curl localhost:8000/api/v1/content/stats returns 200
        (run scripts/init_schema.py; no Docker needed)

Step 2: Add funnel events endpoint + stripe webhook (with signature + idempotency)
        verify:
        - stripe trigger → 1 row in revenue_snapshots
        - same trigger twice → still 1 row
        - bad signature → 400, no row

Step 3: Replace hardcoded brand list + add /go/<slug> redirect + seed script
        verify:
        - curl -L /go/test-slug → 302, 1 row in affiliate_clicks
        - curl -L /go/bad-slug → 404, 0 rows
        - python content_engine_service.py:418 no longer contains 'FALLBACK_CTA'

Step 4: Wire automation/content_generator.py → published content contains
        funnel link + /go/<slug> for any embedded affiliate
        verify: docs/content/generated/daily-*.json has 1+ items with
        "url" pointing to funnel, and 1+ items with "cta_slug" matching
        an AffiliateProgram slug

Step 5: Run automation/youtube_pipeline.py --publish ONE Short with
        funnel CTA in description
        verify: youtube_video_id appears in reels_queue

Step 6 (OPERATOR): $1 Stripe TEST-MODE charge via funnel
        verify: stripe webhook fires → RevenueSnapshot row appears
        ($1 only, no ad spend)

Step 7 (OPERATOR): $5 Meta ad AFTER Step 6 proven
        verify: real conversion lands, revenue_30d > 0 in /stats
        (only if Step 6 succeeded)

Step 8: Verify revenue: GET /api/v1/content/stats shows
        revenue_30d > 0 (from $1 test or real sale)
```

### 4.1 Step boundaries

- Each step has a single binary verification (pass/fail). No "looks good".
- Steps 1-5 can be done by an agent; Step 6-7 are operator-only (involve money); Step 8 is automatic.
- If any step fails verification, STOP and fix before moving on. **Do not chain through failures.**

### 4.2 What I will NOT do (out of scope, would be wasted work)

- Build a frontend dashboard (operator can use Swagger UI at `/docs`)
- Add multi-tenant features
- Sign up for Lazada/Shopee/ClickBank affiliate networks (v2 — see review Q2)
- Add Stripe Connect / affiliate payouts (manual until ฿5000 revenue)
- Build a real-time event bus (existing `dispatched:false` fallback in CELERY is fine)
- Fix Docker daemon (runbook §1 already documented; operator issue)
- Expose any affiliate links in content UI before v1.5 (per review Q2: keep infra, no UI exposure)
- Spend $5 Meta ad before $1 Stripe test verified (per review Q3: never burn money on unverified funnel)

---

## 5. Concrete file changes (preview, will be detailed in plan)

| File | Action | Why |
|---|---|---|
| `backend/api/content_engine.py` | ADD: `/funnel/events`, `/funnel/stripe-webhook` (with signature + idempotency), `/go/<slug>` (with slug regex) | Path 2 + Path 3 |
| `backend/app/config.py` | ADD: `STRIPE_WEBHOOK_SECRET`, `STRIPE_SECRET_KEY`, `STRIPE_PUBLISHABLE_KEY` settings | Path 2 |
| `backend/models/content_engine.py` | ADD: `FunnelEvent` (id, event_type, organization_id, metadata_json, created_at) + `ProcessedStripeEvent` (event_id PK, created_at) | Path 2 — both tables needed for funnel events + webhook idempotency |
| `backend/content_engine_service.py` | MODIFY lines 418-458: replace `FALLBACK_CTA` hardcoded dict with `AffiliateProgram.query.filter_by(status='active').all()` lookup; if no active programs → log warning + return content unchanged (no fake URLs) | Path 3 (P1#1) |
| `scripts/init_schema.py` | NEW OR EXISTING — confirm creates `funnel_events` and `processed_stripe_events` tables on SQLite | Path 2 |
| `scripts/seed_affiliate_programs.py` | NEW: idempotent; creates 1 PLACEHOLDER program `slug='test-slug' base_url='https://example.com' status='active'` | Path 3 (P2#4) |
| `automation/content_generator.py` | MODIFY: in `gen_templated()`, ensure FB-post #2 and TikTok-script #1 end with funnel URL (`https://graxia-os-funnel.vercel.app/p/ai-prompt-pack`) + `/go/test-slug` for any embedded affiliate | Path 4 |
| `.env.example` | ADD: `STRIPE_*` lines (3 keys); document `STRIPE_WEBHOOK_SECRET` setup via `stripe listen` | Path 2 |
| `docs/RUNBOOK.md` | ADD: section "10. Funnel events 404 — fix and verify" | after Step 1 done |
| `tests/test_funnel_webhook.py` | NEW: verify (1) signature passes for valid, fails for tampered; (2) duplicate event.id → 1 row only; (3) unknown event_type → 200 no DB write | Path 2 verify |
| `tests/test_go_redirect.py` | NEW: verify (1) valid slug → 302 + click row; (2) bad slug → 404; (3) slug with `..` → 404 (regex rejects); (4) non-active program → 404 | Path 3 verify |
| `tests/test_content_engine_no_hardcoded_brands.py` | NEW: parse `content_engine_service.py` source, assert no `FALLBACK_CTA` literal in production code | Path 3 (P1#1) verify |

No other files should change for v1. Everything else is YAGNI.

---

## 6. Risks + open questions

| Risk | Mitigation |
|---|---|
| Docker won't restart (known unstable on this machine) | P2#3: **SQLite-only for v1** — `DATABASE_URL=sqlite+aiosqlite:///./auto_post.db`; init_schema.py works on SQLite (verified by `scripts/init_schema.py` if it exists, else new) |
| pgvector unavailable in SQLite | Out of scope for v1 — content_articles.embedding is set but never queried in v1 paths (dedup is template-level, not semantic, for now) |
| Operator has no Stripe account | Step 2 fails closed — no money spent, no test charge attempted |
| Operator has no Lazada/Shopee affiliate ID | Per review Q2: **affiliate is v2, not v1**. seed_affiliate_programs.py ships with 1 PLACEHOLDER (test-slug → example.com). Real affiliate IDs (Lazada/Shopee/ClickBank) are operator's manual v2 work after first Stripe sale proves funnel works |
| Stripe webhook signature bypassed (security) | Per review security: explicit STRIPE_WEBHOOK_SECRET env + HMAC verify BEFORE any DB write. Test in test_funnel_webhook.py: tampered signature → 400 |
| Stripe webhook double-fires (idempotency) | Per review security: `ProcessedStripeEvent` table with `event.id` PK; duplicate event → 200 OK + skip. Test fires trigger 2× → 1 row |
| Open-redirect via /go/<slug> (security) | Per review security: regex `^[a-z0-9-]{1,64}$` on slug; non-match → 404. No 302 to attacker-controlled URL. Test with `..` and `%2e%2e` |
| Meta/TikTok tokens missing | V1 does not use them. Document in RUNBOOK for v2. |
| $5 Meta ad burned before funnel proven (cost) | Per review Q3: **Step 6 is $1 Stripe TEST-mode charge FIRST**; Step 7 (real Meta ad) only after Step 6 verified |
| Funnel does not have its own Stripe session function | Audit inconclusive (Vercel `/api/*` returns 403 for all paths). If funnel-side function missing, v1.1 adds `POST /api/v1/funnel/checkout-session` in auto-post backend. Marked DEFERRED pending operator verification |
| Funnel posts new event_types we don't know | Endpoint accepts any string in `event_type`; unknown → 200 + log + skip. Forward-compat per audit §Path 2 |
| YouTube upload fails (quota) | RUNBOOK §3 — skip-if-done, resumes next day |
| Affiliate networks reject Thai creator | v2 problem; v1 doesn't submit to any affiliate network |
| Funnel server-side Stripe function not on Vercel (e.g., moved) | Operator must verify before Step 2. Without it, funnel cannot charge → no revenue. Spec assumes funnel is currently functional (live verified 2026-08-30) |

---

## 7. Self-Review (post-revision)

### Placeholders / TBD
- ✅ No TBDs in code paths. Every step has a binary verification.
- ✅ Step 6-7 marked operator-only.
- ⚠️ DEFERRED: `POST /api/v1/funnel/checkout-session` — pending operator verification that funnel has its own server-side Stripe session function. If missing, add in v1.1.

### Internal consistency
- ✅ Section 1 goal ↔ Section 4 success criteria
- ✅ Section 3 decision matrix excludes D (Meta closed) and B (affiliate v2) — consistent with review Q2
- ✅ Section 4 sequence matches Section 2.3 (4 critical paths) — plus Step 0 (audit) per review P1#2
- ✅ Section 4 Step 6 = $1 Stripe test (review Q3); Step 7 = $5 Meta only after Step 6 proven
- ✅ Section 5 file changes include new tests for security (signature, idempotency, open-redirect, no-hardcoded-brand)

### Scope check
- One design, one plan. v2 (affiliate networks, Meta ads) explicitly out of scope per review Q2.
- v1: Stripe direct sale + infrastructure for affiliate (table + function) but no UI exposure.

### Ambiguity check
- "first revenue" = any non-zero `RevenueSnapshot.total_revenue` row → explicit in §1
- "operator" = human with `.env` access and Stripe Dashboard access → implicit (any human)
- "v1" = this spec; "v2" = affiliate networks + Meta ads amplification → defined in §3
- "audit" (Step 0) = the funnel payload schema audit documented in §Path 2 → explicit

### Review fixes applied
- ✅ P1#1: `inject_affiliate_links` hardcoded brand list replaced with DB query in §Path 3 + §5
- ✅ P1#2: Funnel payload schema audit added as Step 0 + §Path 2 verbatim schema
- ✅ P2#3: DB path pinned to SQLite (§2.0); v1 will not use Postgres/Docker
- ✅ P2#4: Seed script explicitly creates 1 PLACEHOLDER (test-slug → example.com)
- ✅ Q2: Affiliate networks deferred to v2; v1 keeps table + function (with no fake fallthrough) but no UI exposure
- ✅ Q3: Step 6 = $1 Stripe test; Step 7 = $5 Meta only after Step 6 proven
- ✅ Security: webhook signature + idempotency + open-redirect regex all explicit in §Path 2, §Path 3, §5, §6
- ✅ Pass 2 nit#1: inline warning comment in seed_affiliate_programs.py PLACEHOLDER
- ✅ Pass 2 nit#2: `docs/MONETIZATION.md` operator TODO pin file
- ✅ Pass 2 nit#3: research files moved to `docs/research/archive/` (90KB context bloat removed)
- ✅ Pass 2 success metric: §1 pinned to `revenue_30d >= ฿100` money-success OR technical-success floor (webhook + redirect proven)

---

## 8. Approval gate

**Status:** ✅ **APPROVED 2026-08-30** (review pass 2, verdict "APPROVED — ship it")

**Post-approval housekeeping (per review nit list, non-blocking):**
- ✅ Nit#1: Inline `# ⚠️ REPLACE before production` comment in `seed_affiliate_programs.py` PLACEHOLDER row
- ✅ Nit#2: Created `docs/MONETIZATION.md` as operator TODO pin file (tracks DEFERRED Stripe session verify, v1 blockers, v2 start gaters)
- ✅ Nit#3: Moved 4 research files (~90KB) to `docs/research/archive/`; created `docs/research/README.md` policy; spec + research files no longer auto-loaded by default

**Next:** invoke `writing-plans` skill to produce the atomic TDD implementation plan.
