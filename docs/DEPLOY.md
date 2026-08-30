# DEPLOY.md — auto-post production deployment

## Target: Fly.io (single-machine, SQLite)

**Why Fly.io:**
- Free tier: 1 shared-cpu-1x 256MB machine, 1GB persistent volume
- Docker-native (we have a Dockerfile)
- GitHub Actions deploy via `superfly/flyctl-actions` (no local fly CLI needed)
- Persistent volume mount for SQLite DB
- Health checks via HTTP

**Why not Postgres on Fly:**
- Free tier doesn't include managed Postgres
- SQLite + 1 machine is sufficient for V1 traffic (estimate < 10 req/s)
- Migration to Postgres is a 1-line config swap (see "Migrating to Postgres" below)

---

## One-time setup

### 1. Create Fly.io account
- Sign up at https://fly.io (free tier — credit card NOT required for free apps)
- Install flyctl locally OR use the GitHub Actions deploy workflow (preferred — no local install)

### 2. Create the app
```bash
# OPTION A: local flyctl
flyctl apps create auto-post
flyctl volumes create auto_post_data --size 1 --region sin

# OPTION B: through fly.io dashboard
# 1. Go to https://fly.io/dashboard
# 2. Click "New App" -> name: auto-post -> region: Singapore
# 3. After creation, go to "Volumes" -> "Create Volume" -> name: auto_post_data -> size: 1GB -> region: sin
```

### 3. Set secrets (DO NOT commit these)
```bash
flyctl secrets set \
  JWT_SECRET="$(openssl rand -hex 32)" \
  CORS_ORIGINS="https://graxia-os-funnel.vercel.app" \
  STRIPE_SECRET_KEY="sk_live_..." \
  STRIPE_WEBHOOK_SECRET="whsec_..." \
  YOUTUBE_CLIENT_ID="..." \
  YOUTUBE_CLIENT_SECRET="..." \
  YOUTUBE_REFRESH_TOKEN="..."
```

### 4. Add FLY_API_TOKEN to GitHub repo secrets
- Get your token: `flyctl auth token` (or via dashboard)
- Repo → Settings → Secrets and variables → Actions → New repository secret
- Name: `FLY_API_TOKEN` | Value: `<paste>`

### 5. Push to main
```bash
git push origin main
```
- Triggers `.github/workflows/ci.yml` (tests)
- If green, triggers `.github/workflows/deploy.yml` (build + deploy to Fly.io)
- Deploy takes ~2 minutes
- Smoke test: `curl https://auto-post.fly.dev/healthz`

---

## Operations

### Check health
```bash
curl https://auto-post.fly.dev/healthz
# {"ok":true,"env":"production","auth":"jwt","database":"sqlite+aiosqlite:////data/auto_post.db"}
```

### View logs
```bash
flyctl logs --app auto-post
```

### SSH into container
```bash
flyctl ssh console --app auto-post
# Inside: cd /app && ls -la /data
```

### Restart
```bash
flyctl apps restart auto-post
```

### Scale (when revenue justifies)
```bash
# Add 1GB RAM
flyctl scale memory 1024 --app auto-post

# Multi-region (requires Postgres — see below)
flyctl regions add sin hkg nrt --app auto-post
```

---

## Database operations

### Initialize schema (first deploy)
The Dockerfile's `CMD` runs `python scripts/init_schema_sqlite.py` automatically on every container start (idempotent). The DB file lives at `/data/auto_post.db` on the persistent volume.

To verify:
```bash
flyctl ssh console --app auto-post
ls -la /data
python -c "import sqlite3; print(sqlite3.connect('/data/auto_post.db').execute('SELECT COUNT(*) FROM affiliate_programs').fetchone())"
```

### Backup
```bash
flyctl ssh console --app auto-post
cp /data/auto_post.db /data/backup-$(date +%F).db
# Then: flyctl ssh sftp get /data/backup-YYYY-MM-DD.db ./local-backup.db
```

### Migrating to Postgres (when traffic > 10 req/s)

1. Create managed Postgres:
   - Fly.io: `flyctl postgres create --name auto-post-pg --region sin`
   - OR use Neon / Supabase / RDS (cheaper at small scale)
2. Set DATABASE_URL to asyncpg DSN:
   ```bash
   flyctl secrets set DATABASE_URL="postgresql+asyncpg://user:pass@host:5432/auto_post"
   ```
3. Run migrations:
   ```bash
   flyctl ssh console --app auto-post
   cd /app && alembic upgrade head
   ```
4. Remove `python scripts/init_schema_sqlite.py` from Dockerfile CMD (it can't init Postgres)

---

## Stripe webhook configuration

### Production: Stripe Dashboard → Webhooks → Add endpoint
- URL: `https://auto-post.fly.dev/api/v1/funnel/stripe-webhook`
- Events to send: `checkout.session.completed`
- After creation, copy the **signing secret** (`whsec_...`) into `STRIPE_WEBHOOK_SECRET` fly secret:
  ```bash
  flyctl secrets set STRIPE_WEBHOOK_SECRET="whsec_..."
  ```

### Local dev: `stripe listen`
```bash
stripe listen --forward-to localhost:8000/api/v1/funnel/stripe-webhook
# Copy the whsec_... it prints into .env as STRIPE_WEBHOOK_SECRET
```

---

## CI/CD

### Workflow: `.github/workflows/ci.yml` (existing)
- Trigger: every push to main, every PR
- Runs: pytest (44 backend + 11 frontend)
- Required: green for merge

### Workflow: `.github/workflows/deploy.yml` (new)
- Trigger: push to main (with path filter on backend/automation/scripts/tools/requirements.txt/Dockerfile/fly.toml)
- Steps:
  1. Re-run tests (gate)
  2. Build Docker image (multi-stage, BuildKit cache)
  3. Push to `ghcr.io/<repo>:<sha>`
  4. Install flyctl
  5. `flyctl deploy --strategy immediate`
  6. Smoke test `/healthz`
  7. On failure: dump flyctl status JSON

### Required GitHub secrets
- `FLY_API_TOKEN` (only one — Fly API token, see step 4 above)
- `GITHUB_TOKEN` (auto-provided)

### Manual deploy (no CI)
```bash
flyctl deploy --remote-only
```

---

## Monitoring

### Health endpoints
- `GET /healthz` — liveness (no I/O)
- `GET /readyz` — readiness (checks DB + broker)
- `GET /metrics` — Prometheus metrics (db_rows, request counts, durations)

### Wire to your monitoring
- Fly.io has built-in metrics at https://fly.io/apps/auto-post/monitoring
- For external: scrape `/metrics` with Prometheus or Datadog Agent

### Alerts (suggested)
- `/healthz` non-200 for >2 min
- `/readyz` 503 for >1 min
- DB row count of `revenue_snapshots` not changing (revenue stale)

---

## Cost estimate (V1, < 100 req/s)
- Fly.io shared-cpu-1x 256MB: **$0/month** (free tier includes 3 shared machines)
- 1GB persistent volume: **$0.15/month**
- Stripe: per-transaction only (2.65% + ฿10 for PromptPay)
- YouTube API: free (quota: 10,000 units/day)
- Meta API: free (organic posting)

**Total fixed cost: ~$0.15/month** until traffic justifies upgrading.

---

## What I did NOT do (out of scope for V1)
- Multi-region replication (need Postgres first)
- Auto-scaling rules (single machine handles V1 traffic)
- Backup automation (manual `flyctl ssh` + cp)
- Monitoring/alerting (Fly.io built-in is enough for V1)
- CI for frontend (only backend tests in CI; frontend builds manually)

---

## Security checklist
- [x] `.env` not in git (.gitignore)
- [x] `.env.production.example` has only fake values
- [x] JWT_SECRET required in production (boot fails if empty)
- [x] CORS_ORIGINS strict (no wildcard in prod)
- [x] Stripe webhook signature verified (HMAC-SHA256)
- [x] Webhook idempotency (ProcessedStripeEvent dedup)
- [x] Open-redirect prevented (`/go/<slug>` slug regex)
- [x] No real secrets in chat log (operator should rotate after any leak)

---

**Added 2026-08-30 as part of monetization v1 production-hardening.**
