# Runbook — Auto-Post

Six incidents you will actually hit, with symptom → cause → fix.

> This document retains local-development and legacy operational incidents.
> For the Linux VPS controlled private-YouTube deployment, use
> [RUNBOOK_YOUTUBE_PRIVATE_PILOT.md](RUNBOOK_YOUTUBE_PRIVATE_PILOT.md) as the
> authoritative procedure.

---

## 1. Docker daemon dead

**Symptom:** `docker compose up -d` hangs or errors; containers exit 255 after
machine restarts; `docker compose ps` shows nothing.

**Cause:** Docker Desktop's daemon pipe dies on this machine (known instability
after restarts/sleep).

**Fix:**

```powershell
docker compose ps          # confirm state first
# restart Docker Desktop, then:
$env:POSTGRES_HOST_PORT = "5433"; $env:REDIS_HOST_PORT = "6380"
docker compose up -d
```

Always re-check `docker compose ps` before any PG/Redis-dependent work. This
machine runs other stacks on 5432/6379 — the port overrides are mandatory.

---

## 2. Celery broker down

**Symptom:** API accepts work but nothing executes; publish endpoints return
`dispatched: false` and items land in `queued_stored` status.

**Cause:** Redis broker unreachable — the task was persisted to the DB but the
Celery dispatch failed.

**Semantics:** `queued_stored` / `dispatched: false` means "saved, not sent".
Nothing is lost; it just needs a worker that can reach the broker.

**Fix:**

```powershell
docker compose restart redis   # or start Docker per incident 1
$env:CELERY_BROKER_URL = "redis://localhost:6380/1"
.\venv\Scripts\python.exe -m celery -A backend.tasks.content_engine_tasks worker --pool=solo --loglevel=info
```

Reels auto-resume is skip-if-done: re-running the YouTube pipeline picks up
stuck queue items and skips anything already uploaded
(`reels_queue.youtube_video_id` set). No manual dedupe needed.

---

## 3. YouTube quota exhausted

**Symptom:** Uploads fail mid-day with `quotaExceeded` from the Data API.

**Cause:** Default quota is 10,000 units/day; a resumable upload costs ~1,600
units → roughly **6 uploads per day**.

**Fix:** Stop after ~5 uploads and resume tomorrow (skip-if-done makes this
safe — rerun the pipeline the next day and it continues where it left off).
For more headroom, request a quota increase in Google Cloud Console or split
uploads across two OAuth projects.

---

## 4. YouTube token revoked / expired

**Symptom:** Pipeline fails with `invalid_grant` or 401 from Google.

**Cause:** Refresh token revoked (password change, app unverified >7 days,
manual revoke in account settings).

**Fix:** Rerun the OAuth setup script and replace the refresh token in `.env`:

```powershell
python scripts\setup_youtube_oauth.py
# then update YOUTUBE_REFRESH_TOKEN in .env
```

---

## 5. Migration mismatch

**Symptom:** Alembic errors like "Can't locate revision" or a table/column
exists but alembic thinks head isn't applied.

**Cause:** `alembic_version` in the DB points to a revision that doesn't match
the files in `alembic/versions/` (e.g., DB stamped by another checkout, or a
partial upgrade).

**Fix:** Compare and reconcile:

```powershell
$env:DATABASE_URL = "postgresql+asyncpg://auto_post:auto_post@localhost:5433/auto_post"
.\venv\Scripts\python.exe -m alembic current    # what the DB thinks
.\venv\Scripts\python.exe -m alembic heads      # what the code has
.\venv\Scripts\python.exe -m alembic history    # full chain
```

If the DB schema actually matches a revision, `alembic stamp <rev>` to realign;
if it's behind, `alembic upgrade head`. Verify with a roundtrip: downgrade one
revision, upgrade back, confirm no errors. See [MIGRATIONS.md](MIGRATIONS.md).

---

## 6. Scheduled task silently failing

**Symptom:** No new trend history entries; nobody noticed for days.

**Cause:** The Windows scheduled task `auto-post-trend-scout` (daily 07:00)
failed without visible error.

**Fix:** Query the task and read its last result code:

```powershell
schtasks /Query /TN "auto-post-trend-scout" /V /FO LIST
```

Check **Last Task Result**: `0` = success; `267009` = still running;
`267011` = task terminated (timeout); anything else is an OS/app exit code.
Common root causes: venv path moved, `.env` missing, or the machine was asleep
at 07:00. Rerun manually to see the actual error:

```powershell
python automation\trend_scout.py --region TH
```

---

## 7. `--live` automation script refused

**Symptom:** `python automation/meta_poster.py --ads --live` exits 2 with
`REFUSED: --live requires --yes or META_POSTER_CONFIRM_LIVE=1.`
Same shape for:

- `clip_poster.py --live` (env: `CLIP_POSTER_CONFIRM_LIVE=1`)
- `youtube_pipeline.py --publish` (env: `YOUTUBE_PIPELINE_CONFIRM_LIVE=1`)

**Cause:** The confirm gates added in commits `1c27972` and `2d4e4c2`
require either `--yes` on the CLI or the matching env var. This is
intentional: `--live` / `--publish` spend real money (Meta ads), call
IG/FB (clip_poster), or upload a public YouTube video
(youtube_pipeline). A typo on a cron job should fail closed, not
launch an unintended campaign or ship a half-edited clip.

**Fix (one-time human confirmation):**

```powershell
# In a watched terminal — the user must type --yes themselves
python automation\meta_poster.py --ads --live --yes
python automation\clip_poster.py --live --yes
python automation\youtube_pipeline.py --enqueue --auto-approve --publish --yes
```

**Fix (CI / scheduled task — env var is fine):**

```powershell
# In the CI secret or the scheduled task's env block:
$env:META_POSTER_CONFIRM_LIVE = "1"
$env:CLIP_POSTER_CONFIRM_LIVE = "1"
$env:YOUTUBE_PIPELINE_CONFIRM_LIVE = "1"
```

If you do NOT set the env var and DO pass `--yes`, the script still
runs (the flag wins over absence of the env). This is by design so a
human running the script by hand can confirm ad-hoc without changing
the env. The env is for non-interactive (CI / cron) automation only.

---

## 7a. When to use `scripts/init_schema.py` vs `alembic upgrade head`

**Symptom:** Confusion about whether to run `init_schema.py` for a
fresh DB or just `alembic upgrade head`.

**Rule of thumb:**

- **Production or PostgreSQL staging:** use `alembic upgrade head` with an
  explicit `postgresql+asyncpg://` DSN. The revision chain includes pgvector
  DDL and is not a SQLite migration path. Verify the result with
  `scripts/verify_migrations.py` against a disposable or approved PostgreSQL
  database.
- **Local private pilot:** use `scripts/init_schema_sqlite.py` through
  `scripts/local_pilot.py`. This is a separate SQLite bootstrap path and is not
  an Alembic substitute for production.
- **Tests:** use the fixture setup from `tests/conftest.py`; do not infer that
  a passing SQLite unit suite proves PostgreSQL migration compatibility.
- **Reconciling a half-migrated PostgreSQL DB:** inspect `alembic current`,
  `alembic heads`, and the migration log first. Take/validate a backup and use
  a tested forward migration. Never stamp or downgrade merely to silence a
  version mismatch.

**Don't** mix SQLite bootstrap and Alembic for the same local-pilot DSN, and do
not run the destructive `--drop` mode outside a throwaway development database.
The deployment gate is the PostgreSQL migrate service; startup `create_all` and
additive ALTER fallbacks are development/test compatibility only.

Safe shape check (does not mutate a database):

```powershell
.\venv\Scripts\python.exe scripts\doctor.py --json
.\venv\Scripts\python.exe -m alembic heads
```

---

## 8. Tenant mode and JWT startup policy

`TENANT_MODE` is the authoritative deployment setting. Set it explicitly in
staging and production; the value is normalized with `strip().lower()` and
then validated, so padding cannot bypass the strict startup checks.

- `TENANT_MODE=single` preserves the documented single-tenant mode. Tenant
  claims are not required, legacy rows may keep `tenant_id=NULL`, and empty
  `JWT_SECRET` is permitted only for local development open mode.
- `TENANT_MODE=multi` requires a verified JWT with a non-empty `tenant_id`
  claim. User-originated Celery payloads must carry that tenant explicitly.
  `DEFAULT_TENANT_ID` is reserved for explicitly system-owned seed or
  maintenance tasks and is required when those tasks run without a tenant
  argument; it is never a fallback for a caller task with missing context.
- `ENABLE_TENANT_SCOPING` is deprecated compatibility support for older
  development configurations. If `TENANT_MODE` is set, it cannot override
  that mode; in particular, `TENANT_MODE=multi` remains scoped when the
  legacy flag is false. Do not use the flag as the deployment contract.

Every non-empty raw `JWT_SECRET` segment is validated at application startup.
Rotation-list segments are separated only by a literal comma; each segment
must contain at least 32 UTF-8 bytes and printable ASCII only. Whitespace,
control/format characters, Unicode/confusable separator material, commas,
empty segments, and whitespace-only values are rejected. The raw value is
never stripped into open mode. Empty `JWT_SECRET` is allowed only in
`ENV=development` with single-tenant open mode; staging and production always
require a valid secret.

### VideoAnalysisRun parent-job invariant

`VideoAnalysisRun` intentionally has no independent `tenant_id` column in the
current schema. A run is tenant-owned through its parent `VideoAnalysisJob`.
Every run lookup, lease, cleanup, and result operation must first verify the
parent job under the caller/worker tenant scope. Do not add an ID-only run
lookup or treat a run ID as sufficient tenant context. If a future workflow
cannot prove the parent job, it must fail closed until the schema and tests
provide an explicit tenant boundary.

---

## 9. Pilot rollback (8 rollback tools)

Pilot Day 0 already verified integration tests in
`tests/test_run_daily_pilot.py`. The eight tools below give the
operator a way to stop the pipeline at any layer, in order from
**least disruptive to most disruptive**. Use the first one that
matches the situation; only escalate if the leak continues.

**Scope tag** (per tool):
- `[code]` — changes behavior in our system, takes effect on the
  next cron tick or restart.
- `[platform]` — UI action in a third-party platform (Meta Ads
  Manager, Facebook Page, etc.). Not under our control; takes
  effect on the platform's processing time.

This avoids implying that everything here is a "kill switch" in
our code when two of the eight are platform actions.

### Switch A `[platform]` — stop ad spend only (lowest blast radius)

The daily pipeline builds the ad campaign in `PAUSED` state by
default, so the platform is already safe. If a campaign is ever
launched (`run_daily.py` never does this on its own; the operator
must pass `--live --yes` to `meta_poster.py`):

1. Open Meta Ads Manager.
2. Find the campaign — its name is `Ai Factory - Prompt Pack
   Conversions (auto)`.
3. Toggle status to **Paused**. (The campaign ID is in
   `/metrics` output as `adset_id`/`campaign_id` if you have it
   from the run output.)

This stops spend within ~1 minute. No code change, no env change.

### Switch B `[code]` — stop AI spend

Set `AI_DAILY_CAP_USD=0` in the env (or `0.01` for an effective
shutoff), then restart the API + worker processes. The
`AIClient.chat()` call will raise `AICostCapExceeded` on the next
OpenAI call. The `gen_with_ai()` path catches that exception and
falls back to `gen_templated()` — see
`tests/test_run_daily_pilot.py::test_run_daily_with_zero_ai_cap_falls_back_to_templated_no_post`.
The cron keeps running and writes a templated `daily-*.json` so the
operator has a paper trail.

```powershell
# In the .env or Docker secret:
AI_DAILY_CAP_USD=0
# Then:
docker compose restart api worker
# or
Get-Process python | Stop-Process; uvicorn ... ; celery ...
```

### Switch C `[code]` — stop the scheduled run

Disable the cron / scheduled task so `run_daily.py` stops running
entirely. The next scheduled run will not fire, and the existing
daily-*.json files remain on disk for the operator's audit trail.

```powershell
# Windows (Task Scheduler):
Disable-ScheduledTask -TaskName "run_daily"
# Linux:
crontab -e  # comment out the run_daily line
```

### Switch D `[code]` — fail-closed confirm gates

If you suspect the next cron run will try to spend money, unset the
env vars that allow `--live`:

```powershell
# In the .env or scheduled task's env block:
$env:META_POSTER_CONFIRM_LIVE = ""        # was "1"
$env:CLIP_POSTER_CONFIRM_LIVE = ""        # was "1"
$env:YOUTUBE_PIPELINE_CONFIRM_LIVE = ""   # was "1"
```

Without these, `meta_poster.py --ads --live`, `clip_poster.py
--live`, and `youtube_pipeline.py --publish` all refuse to run
(exit 2, refusal to stderr). The cron keeps running in dry-run
mode only.

### Switch E `[code]` — revoke a leaked token

If a token was leaked, hit the revoke endpoint with that token in
the Authorization header:

```bash
curl -X POST -H "Authorization: Bearer <leaked-token>" \
  https://api.yourdomain.com/api/v1/auth/revoke
```

The `jti` is added to Redis with TTL = remaining token lifetime.
Subsequent requests with the same token get 401 `token revoked`.
The endpoint is idempotent — calling it twice is fine. See
`tests/test_jwt_revocation_rotation.py::test_revoked_token_is_rejected`
and the implementation in `backend/main.py:338`.

### Switch F `[platform]` — remove live FB / IG / TikTok posts that already went out

`meta_poster.py` has no `--delete` flag yet. Use the platform's
admin UI for fast removal:

- FB Page: Page Settings → Posts → delete the offending post.
- Instagram: profile → post → ⋯ → Delete.
- TikTok: profile → post → ⋯ → Delete.

If you want automation, open a follow-up issue; the rollback test
contract is: "after `--delete <post_id>`, the post is gone and the
post-id 404s on subsequent fetch."

### Switch G `[code]` — wipe generated content (optional audit cleanup)

The pipeline writes a `daily-*.json` to `docs/content/generated/`
on every run. The files are safe to delete; they are regenerated
on the next run.

```powershell
# nuke today's batch only
Remove-Item "C:\auto-post\docs\content\generated\daily-$(Get-Date -Format yyyy-MM-dd)-*.json"
# nuke all generated content (regenerates on next run)
Remove-Item "C:\auto-post\docs\content\generated\daily-*.json"
```

### Switch H `[code]` — full nuclear option (last resort)

If you suspect the deploy itself is compromised (stolen creds, a
bad push that bypasses the gates):

1. Rotate every secret in `.env`: `JWT_SECRET`, `OPENAI_API_KEY`,
   `META_PAGE_TOKEN`, `META_ACCESS_TOKEN`, `TIKTOK_ACCESS_TOKEN`,
   `YOUTUBE_*`, `R2_*`, `SITE_REBUILD_WEBHOOK_SECRET`. Use the
   `JWT_SECRET=new,old` rotation list so the API can verify the
   old secret during the rotation window (see section 2
   "JWT secret rotation" if you add it).
2. Revoke every active token via `POST /api/v1/auth/revoke` (loop
   over the audit log if you need to mass-revoke).
3. Pull the latest commit and redeploy with the new secrets.
4. Pause every Meta Ads campaign in Ads Manager.
5. Disable the run_daily scheduled task.
6. `pg_dump` the audit log for forensic review:
   `pg_dump $DATABASE_URL --table=approval_audit_log --table=publish_tasks > backup-$(date +%F).sql`

The `tests/test_run_daily_pilot.py` suite gives you a free
verification: it pins no-creds → no-op, kill switch → template
fallback, and the dry-run → PAUSED contract. If a future change
breaks any of those, the test fails before the operator sees the
regression in production.

---

## 9a. Backup (`pg_dump`)

The pilot database contains the audit log (`approval_audit_log`),
published posts (`social_posts`, `reels_queue`), and generated
content. None of it is auto-backed-up. Add a daily `pg_dump` to
the cron before pilot launch.

**One-liner (Linux cron, runs at 03:00 ICT):**

```bash
0 3 * * * pg_dump "$DATABASE_URL" \
  --table=approval_audit_log --table=publish_tasks --table=social_posts \
  --table=reels_queue --table=content_articles \
  -Fc -f /var/backups/autopost-$(date +\%F).pgdump
# retention: keep 14 days
0 4 * * * find /var/backups -name "autopost-*.pgdump" -mtime +14 -delete
```

**Windows Task Scheduler (one-time setup):**

```powershell
$action = New-ScheduledTaskAction `
  -Execute "C:\Program Files\PostgreSQL\16\bin\pg_dump.exe" `
  -Argument 'postgresql://auto_post:auto_post@localhost:5432/auto_post -Fc -f C:\backups\autopost-%date:~0,10%.pgdump'
$trigger = New-ScheduledTaskTrigger -Daily -At 3am
Register-ScheduledTask -TaskName "autopost_pgdump" -Action $action -Trigger $trigger
```

**Restore (operator-only, do not automate):**

```bash
pg_restore -d auto_post --clean --if-exists /var/backups/autopost-2026-08-29.pgdump
```

RPO = 24 hours with daily dump. RTO ≈ 5-10 minutes for a small DB
(<1GB). For a multi-tenant prod deploy, switch to PITR via
WAL-E / pgBackRest and set RPO to 5 minutes.

The dump script in `scripts/pg_dump.sh` is not yet checked in;
the one-liners above are sufficient for the 3-day pilot.

---

## 10. Funnel events not landing in DB

**Symptom:** `funnel_events` table is empty even though users visit the funnel; or `revenue_snapshots` is empty after a Stripe checkout.

**Cause:** As of 2026-08-30, the funnel SPA at `https://graxia-os-funnel.vercel.app/` posts to `POST /api/v1/funnel/events` and Stripe posts to `POST /api/v1/funnel/stripe-webhook`. If auto-post is not running, or those routes are missing, every event is silently dropped.

**Fix:**

1. Confirm auto-post is up: `curl http://localhost:8000/api/v1/content/stats` returns 200
2. Confirm routes exist:
   - `curl -X POST http://localhost:8000/api/v1/funnel/events -H "Content-Type: application/json" -d '{"organization_id":"00000000-0000-0000-0000-000000000001","event_type":"test","metadata_json":{}}'`
     - Expected: `{"status":"ok"}`
   - `curl -I http://localhost:8000/api/v1/funnel/stripe-webhook` (any POST without signature will 400 — confirms route exists)
3. If 404: routes are not mounted. Check `backend/main.py` includes `funnel_router` (for `/funnel/*`).
4. Confirm `STRIPE_WEBHOOK_SECRET` is set: `grep STRIPE_WEBHOOK_SECRET .env`
5. Confirm Stripe Dashboard webhook points to `https://<your-domain>/api/v1/funnel/stripe-webhook` (production), or `stripe listen` is running (dev).
6. Confirm `_STARTUP_TABLES` in `backend/main.py` includes both `FunnelEvent` and `ProcessedStripeEvent` — without these, the tables won't be created at boot, and the webhook will 500 on `no such table`.

**Related section:** /go/<slug> redirect (added in Task 6) — if `affiliate_clicks` table is empty after content goes live, check `go_router` is mounted in `main.py` (no prefix).

**DEFERRED (operator action):** Confirm funnel-side Stripe Checkout Session function exists. The funnel bundle does NOT call Stripe directly (no client-side Stripe.js observed in 2026-08-30 audit). The funnel likely has a Vercel serverless function at `/api/checkout-session` or similar. If you cannot find it in the funnel repo, add `POST /api/v1/funnel/checkout-session` in `backend/api/content_engine.py` and point the funnel to it. Track in `docs/MONETIZATION.md`.

## 11. Simulate Stripe webhook without real charge (verification only)

**Use case:** Verify the webhook code path (HMAC signature, idempotency, RevenueSnapshot upsert) without spending money or installing the Stripe CLI.

**Tool:** `C:\auto-post\tools\simulate_stripe_webhook.py` — generates a valid `checkout.session.completed` event with real HMAC-SHA256 signature, posts to the local webhook endpoint. **No real money charged** — this is code-path verification only.

**Prereqs:**
1. `STRIPE_WEBHOOK_SECRET` set in `.env` (any value, even `whsec_test_anything`)
2. uvicorn running on port 8000: `Start-Process tools\start_uvicorn.cmd`
3. `tools\init_schema_sqlite.py` has been run (so `revenue_snapshots`, `processed_stripe_events` tables exist)

**Usage:**

```powershell
# Default: $1.00 USD, random event_id
.\venv\Scripts\python.exe tools\simulate_stripe_webhook.py

# Specific amount + currency
.\venv\Scripts\python.exe tools\simulate_stripe_webhook.py --amount 14900 --currency thb

# Re-send same event (tests idempotency — should mark `idempotent: true`)
.\venv\Scripts\python.exe tools\simulate_stripe_webhook.py --event-id evt_test_001

# With program_slug (also logs AffiliateClick for /go/test-slug)
.\venv\Scripts\python.exe tools\simulate_stripe_webhook.py --program-slug test-slug
```

**What it verifies:**
- HMAC-SHA256 signature verification (production-grade, cross-validated against `stripe.WebhookSignature.verify_header`)
- Idempotency: same `event.id` twice → 200 + `{"idempotent": true}`, no double-charge
- `RevenueSnapshot` upsert: same-day events accumulate (`total_revenue` adds)
- `AffiliateClick` logged when `metadata.program_slug` is set
- `/api/v1/content/stats` reflects DB state correctly

**What it does NOT verify:**
- That Stripe API actually sends events in this exact format (no live integration)
- Stripe SDK parsing of real webhook deliveries
- The funnel frontend → `/api/v1/funnel/events` path (that's a different endpoint)

**Cleanup after simulation:**
```powershell
# Wipe test data, keep PLACEHOLDER affiliate program
.\venv\Scripts\python.exe -c "import sqlite3; con=sqlite3.connect('auto_post.db'); c=con.cursor(); c.execute('DELETE FROM revenue_snapshots'); c.execute('DELETE FROM processed_stripe_events'); c.execute('DELETE FROM funnel_events'); c.execute('DELETE FROM affiliate_clicks'); con.commit(); con.close()"
```

**Added 2026-08-30 as part of monetization v1 verification.**
