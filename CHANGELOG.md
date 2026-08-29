# Changelog

All notable changes to **auto-post** are documented here. The format is
loosely based on [Keep a Changelog](https://keepachangelog.com/), and
this file is auto-generated from `git log --oneline` so every commit
shows up.

## [Unreleased]

### Security
- **HMAC-signed outbound webhooks** — SITE_REBUILD_WEBHOOKS secret + signature
  header so the receiving end can verify the request actually came
  from us. Unsigned sends log a warning, never silently drop.
- **Opt-in CSRF token endpoint** at `/api/v1/csrf` with Origin-bound
  HMAC. CSRF protection is dormant by default (Bearer tokens are not
  vulnerable); flip `CSRF_ENABLED=true` to require `X-CSRF-Token` on
  state-changing routes.
- **Explicit CORS origin list** — wildcard `*` now logs a warning in
  production with `JWT_SECRET` set. Set `CORS_ORIGINS=https://app.example.com,...`
  to lock down the API to your front-end.
- **Rate limiting** — slowapi on `/auth/token` (5/min) + every write
  route (30-60/min). Reads stay unthrottled so a dashboard refresh
  can't 429.
- **Automation --yes guard** — `--ads --live` and `clip_poster --live`
  now refuse to run without explicit `--yes`, so a typo in a cron job
  can't spend money on a Meta campaign or push clips to IG.
- **Dead-code purge** in `_fire_rebuild_webhook` — leftover branch
  that would have hit a non-existent function was deleted.

### Observability
- **`/metrics` endpoint** in Prometheus text format with these series:
  `http_requests_total{path,method,status}`,
  `http_request_duration_seconds{path,method}` (histogram),
  `publish_tasks_total{task,outcome}`,
  `rate_limited_total{path,method}`, `csrf_rejected_total`,
  `app_start_time_seconds`, `db_rows{table}`. `headers_enabled=false`
  to avoid forcing every endpoint to take a `Response` parameter.
- **structlog JSON logging** in production, console in dev. Uvicorn
  + SQLAlchemy logs flow through the same JSON formatter so all
  log lines have a single schema.
- **Alembic chain verified** — single head `0007_tenant_id`, clean
  round-trip upgrade/downgrade.

### Multi-tenancy
- **`tenant_id` columns** on 11 business tables + composite
  `(tenant_id, created_at)` index on `approval_audit_log`.
- **`tenant_id` claim in JWT**, propagated via `Principal.tenant_id`.
- **`scoped_query` / `scope_insert` helpers** applied to every list
  and create endpoint. Feature flag `ENABLE_TENANT_SCOPING=false` by
  default — single-tenant deployments see no behaviour change.
- **Optional auth on `/stats` and list endpoints** via
  `get_optional_user` so anonymous callers in open-dev mode see the
  full aggregate while authenticated users get scoped views.

### Audit
- **Celery beat task** `audit_retention.purge_audit_log` runs daily at
  03:00 Asia/Bangkok. Default window 90 days, configurable via
  `AUDIT_RETENTION_DAYS`.
- **EM algorithm wire-up** in `backend/app/tasks/audit_retention.py`
  with idempotent delete, metric increment, and a meaningful log
  payload so the cron is observable.

### Build & Deploy
- **`backend/Dockerfile`** — multi-stage build with `uv` for fast
  resolution, non-root runtime, in-memory healthcheck. Ready for
  k8s / fly.io / Cloud Run.
- **`scripts/init_schema.py`** — bootstrap DDL via asyncpg + SQLAlchemy
  compiler (alembic's metadata.create_all path is broken under async
  env). Idempotent, includes `IF NOT EXISTS` and `checkfirst=True`.

### Frontend
- **Thai/English i18n** with a locale switcher in the toolbar;
  27 keys covering the Content Engine UI.
- **ErrorBoundary copy-error button** with Clipboard API + legacy
  `execCommand('copy')` fallback for insecure contexts.
- **E2E test** (`tests/e2e/approve_flow.cjs`) — full Playwright happy
  path that signs in as approver and verifies the article status
  flips after clicking Approve.

### Tests
- 174 → 296 pytest pass (added: rate limit, CSRF/CORS, audit retention,
  multi-tenancy scoping (Celery cross-tenant), R2 scaffold, observability,
  real counts, i18n, metrics wiring, slowapi headers, AI cost guard,
  alembic 0001 explicit DDL, DR backup, check_secrets_rotation,
  meta_poster 401/5xx/malformed/orphan, clip_poster JSONDecodeError,
  youtube_pipeline invalid_grant/quota, content_generator 429/channel,
  run_daily lock/timeout, cost_guard sync-context/unknown-model,
  rate_limit startup detection)
- 24/24 bun test pass (added: i18n translate, code-split, act wrappers,
  rbac regression pin; pre-fix 10/24 failed cross-file due to RTL
  document-global — fixed via explicit --preload flag in package.json)
- 8/8 smoke-automation pass (added: --live refuses without --yes)

### Deploy
- **Vercel frontend** `https://vibescity.live` (Vite `bun run build` → `dist`, `vercel.json` framework vite)
- **Backend wiring** `VITE_API_BASE` env support in `src/api.ts` + `frontend/vercel.json` ready for `https://auto-post-api.onrender.com` rewrites
- **Mobile** Capacitor 6 scaffold (`capacitor.config.ts`, `mobile/README.md`, `mobile:build/sync` scripts)
- **Live probe** `scripts/live_probe.py --all --live --json` for R2/TikTok/Meta/OpenAI

### Security (follow-ups)
- **Tenant isolation in workers** — `_enforce_tenant_access` in `_publish_social`/`_publish_reel` (fail-closed when `ENABLE_TENANT_SCOPING=true`)
- **`/.well-known/security.txt`** — `Contact: security@bravforcode.com`, canonical `https://vibescity.live/.well-known/security.txt`
- **Loop fixes** — `get_optional_user` await, Redis loop-aware factory, healthz 404 skip, docker tmpfs sqlite

## [0.2.0] — 2026-08-25

Initial standalone extraction. The first commit on this repo is
`dccef96` (hybrid content approval implementation plan); the first
working baseline is `90405b9`.

- `backend/app/` shim package — `config`, `database`, `auth` (JWT +
  RBAC), `core` services. Lets the extracted `backend/` import as if
  it were still inside the parent graxia-os monorepo.
- FastAPI app with `/api/v1/content/*`, `/social/*`, `/reels/*`,
  `/metrics`, `/healthz`, `/readyz` (TBD).
- Alembic migrations 0001-0007.
- 12 SQLAlchemy models covering content engine, social posts, reels,
  approval audit, embeddings, prompt versions, opportunities.
- Celery tasks: `seed_keywords`, `generate_article`, `publish_article`,
  `publish_social`, `publish_reel`.
- Frontend (Vite + React 18 + TS): ContentEngine shell with
  Articles / Social / Reels tabs. RBAC-driven Approve/Reject buttons
  with toast feedback. Theme toggle (light/dark) persisted in
  localStorage. ErrorBoundary with Reload button.
- `automation/` scripts: `content_generator`, `meta_poster`,
  `clip_poster`, `run_daily`, plus the research stack
  (`trend_scout`, `competitor_watch`, `hook_suggest`,
  `weekly_digest`).
- Live E2E verified with screenshots: 1440x900 headless Chromium
  via Playwright.

[Unreleased]: https://github.com/bravforcode/auto-post/compare/HEAD
