# Auto-Post

[![CI](https://github.com/bravforcode/auto-post/actions/workflows/ci.yml/badge.svg)](https://github.com/bravforcode/auto-post/actions/workflows/ci.yml)

Standalone YouTube content ops pipeline: generate clips, cut highlights, scout
trends, watch competitors, and publish to YouTube — with a FastAPI + Celery
backend, a React approval UI, and optional Meta/TikTok publishing behind the
same content engine.

## Controlled private YouTube pilot

The production deployment path is a deliberately bounded YouTube-only pilot:
private visibility only, allowlisted rights-cleared assets, a maximum of four
uploads per UTC day, pilot-only auto-approval, 14-day remote/local/record
cleanup, SMTP alerts, PostgreSQL backups, and Caddy HTTPS. It does not enable
Meta, Instagram, TikTok, or advertising.

The canonical production boundary is `docker-compose.prod.yml` plus Caddy on an
Oracle Always Free VM or equivalent Linux VPS. The manual GitHub deployment
workflow uses pinned SSH and immutable GHCR image digests; scheduled GitHub
content workflows remain disabled for unattended publishing until real staging
and rollback evidence exists. See [the free-host deployment guide](docs/OCI_ALWAYS_FREE.md).

For a single workstation, use the local-first launcher instead of Docker/VPS:
[the local private-pilot guide](docs/LOCAL_PILOT.md). It provisions an isolated
SQLite state directory, binds the API to loopback only, requires an observed
publish confirmation, and includes a 14-day local backup/cleanup maintenance
path. It does not create a tunnel or an unattended upload service.

Read [the Linux VPS deployment guide](docs/DEPLOY.md) and
[the private-pilot runbook](docs/RUNBOOK_YOUTUBE_PRIVATE_PILOT.md) before
setting a live OAuth credential or running the scheduler.

## Local quickstart

The local route is the default for a workstation. It does not require Docker,
Postgres, Redis, a domain, or a public tunnel.

~~~powershell
cd C:\auto-post
uv venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt

.\venv\Scripts\python.exe scripts\local_pilot.py init
.\venv\Scripts\python.exe scripts\local_pilot.py serve
~~~

Start the optional approval UI in a second terminal after Bun is installed:

~~~powershell
cd C:\auto-post\frontend
bun install --frozen-lockfile
cd ..
.\venv\Scripts\python.exe scripts\local_pilot.py ui
~~~

See [docs/LOCAL_PILOT.md](docs/LOCAL_PILOT.md) for the observed private-upload,
SQLite backup/restore, and local retention workflow. The sole command that can
reach YouTube is explicitly confirmed with "publish --yes".

## Security modes and tenant policy

`TENANT_MODE` is the authoritative deployment switch and must be explicitly
`single` or `multi` in staging and production. `single` preserves the local
compatibility behavior where legacy rows may have a NULL `tenant_id`. `multi`
requires a verified non-empty tenant claim on every scoped ORM read/insert,
queued user task, video-analysis parent lookup, and AI cost guard; missing or
mismatched context fails closed. Multi-tenant system maintenance also requires
an explicit `DEFAULT_TENANT_ID`.

`ENABLE_TENANT_SCOPING` is deprecated compatibility input for old development
callers only. It cannot replace `TENANT_MODE` in a non-local environment and
ordinary user/content work never inherits `DEFAULT_TENANT_ID`.

JWT secrets are raw values: `JWT_SECRET` or `JWT_SECRET_FILE` must contain at
least 32 UTF-8 bytes and printable ASCII only. ASCII/Unicode whitespace,
control/format characters, commas, separator/confusable material, and
ambiguous comma-separated segments are rejected. File-backed content is not
trimmed and must not have a trailing newline. Empty `JWT_SECRET` is allowed
only in the documented development + single-tenant open mode.

## Features

- **Content engine** — articles + social posts with a full status flow
  (`pending → processing → draft → review → approved → published`), JWT RBAC
  (viewer/editor/approver), and an audit log for every approval decision.
- **Reels queue** — batch-upload clips to YouTube with skip-if-done dedupe
  (`reels_queue.youtube_video_id` marks what already shipped). The production
  pilot accepts only allowlisted local assets and private visibility.
- **Highlight cutter** — ffmpeg-based top-moment extraction from long videos.
- **Trend stack** — daily trend scouting per region with JSONL history,
  competitor watching, hook suggestions, and a weekly digest.
- **Vector dedup** — pgvector cosine-distance duplicate detection on articles.
- **Approval UI** — Vite + React 18 frontend for reviewing/approving content.
- **Public-only video analysis** — durable jobs, explicit media/transcript
  consent, stage-specific coverage, evidence references, viewer redaction, and
  an independent analysis-review gate before a derived post can publish. The
  heavy worker is separate from the API and is never treated as reachable just
  because it is configured.

## Public-only video analysis

Submit a job through `/api/v1/video-analysis/jobs` and review the result before
creating a social draft. Raw media cloud upload is opt-in and transcript-text
egress is a separate opt-in. Partial, unverified, stale, or cleanup-failed
results remain blocked from publishing; editorial approval does not approve
the analysis evidence. The API exposes `/readyz` for dependency readiness and
`/metrics` for low-cardinality queue, timeout, coverage, cleanup, and publish-
block metrics.

The safe operator checks are:

```powershell
.\venv\Scripts\python.exe scripts\doctor.py --json
.\venv\Scripts\python.exe scripts\validate_contract.py
```

Use [the video-analysis operations guide](docs/VIDEO_ANALYSIS.md) for worker
transport, coverage semantics, runtime budgets, publish-attempt leases, and
benchmark acceptance floors. A local worker path is verified separately from
the control-plane test suite.

## Docker/PostgreSQL quickstart (optional)

```powershell
cd C:\auto-post

# 1. Python env
uv venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Config
copy .env.example .env    # fill tokens before any live call

# 3. Infra (this machine runs other stacks on 5432/6379 — override ports)
$env:POSTGRES_HOST_PORT = "5433"; $env:REDIS_HOST_PORT = "6380"
docker compose up -d

# 4. Schema
$env:DATABASE_URL = "postgresql+asyncpg://auto_post:auto_post@localhost:5433/auto_post"
.\venv\Scripts\python.exe -m alembic upgrade head

# 5. API
.\venv\Scripts\python.exe -m uvicorn backend.main:app --port 8000

# 6. Worker
$env:CELERY_BROKER_URL = "redis://localhost:6380/1"
.\venv\Scripts\python.exe -m celery -A backend.tasks.content_engine_tasks worker --pool=solo --loglevel=info

# 7. Frontend
cd frontend; bun install; bun test; bun run build
```

## Automation workflows

### YouTube reel pipeline

```powershell
$env:DATABASE_URL = "postgresql+asyncpg://auto_post:auto_post@localhost:5433/auto_post"
python automation\youtube_pipeline.py --enqueue
```

This creates ordinary queue rows for review. Generic use never auto-approves:
`--auto-approve` is accepted only in `PILOT_MODE=true`, where the asset must
be below the dedicated allowlist and private upload controls apply. See the
private-pilot runbook for a live scheduler cycle. Requires the `YOUTUBE_*`
OAuth trio; already-uploaded items are skipped.

### Highlight cutter

```powershell
python automation\highlight_cutter.py clips\long-video.mp4 --top 5 --dur 45 --min-gap 30
```

Cuts top moments from a long video. Needs `ffmpeg` under `tools/` (gitignored —
bring your own binary).

### Trend stack

```powershell
python automation\trend_scout.py --region TH          # one-shot scout
python automation\trend_history.py --regions TH       # append history snapshot
```

`schtasks` job `auto-post-trend-scout` runs the scout daily at 07:00.

### Growth ops

```powershell
python automation\weekly_digest.py --week             # weekly performance digest
python automation\competitor_watch.py --all           # competitor snapshots
python automation\hook_suggest.py --topic "X"         # hook ideas per topic
```

## Environment variables

| Name | Purpose |
|---|---|
| `DATABASE_URL` | Postgres (asyncpg) connection string; local launcher overrides it to isolated SQLite |
| `CELERY_BROKER_URL` | Redis broker URL for Celery |
| `CELERY_RESULT_BACKEND` | Celery result backend URL |
| `REDIS_URL` | Redis URL for locks/cache |
| `JWT_SECRET` / `JWT_SECRET_FILE` | Raw auth signing key or file path; 32+ printable ASCII bytes, no whitespace/control/separator material |
| `ENV` | Normalized environment name; `production`/`staging` require explicit tenant mode, valid JWT, and authenticated worker transport |
| `TENANT_MODE` | Authoritative tenant mode: `single` (NULL-tenant compatibility) or `multi` (claim required everywhere) |
| `DEFAULT_TENANT_ID` | Required only for explicit multi-tenant system seed/maintenance work in non-local environments |
| `ENABLE_TENANT_SCOPING` | Deprecated development compatibility flag; never a substitute for `TENANT_MODE` in staging/production |
| `PORT` | API port override |
| `VIDEO_ANALYSIS_WORKER_URL` | Separate public-only worker URL; HTTPS is required outside development |
| `VIDEO_ANALYSIS_WORKER_TOKEN` / `_FILE` | Worker authentication token or secret-file path |
| `VIDEO_ANALYSIS_TIMEOUT_SEC` | Control-plane worker request deadline |
| `VIDEO_ANALYSIS_MAX_CONCURRENT_JOBS` | Per-process analysis concurrency ceiling |
| `VIDEO_ANALYSIS_MAX_FRAMES` | Per-job frame budget ceiling |
| `VIDEO_ANALYSIS_MAX_CHARS` | Per-job text budget ceiling |
| `VIDEO_ANALYSIS_MAX_SECONDS` | Per-job duration budget ceiling |
| `VIDEO_ANALYSIS_CLEANUP_ALERT_HOURS` | Age before cleanup alerting |
| `META_PAGE_TOKEN` | Facebook Page access token |
| `META_PAGE_ID` | Facebook Page id |
| `META_ACCESS_TOKEN` | Meta Graph access token |
| `META_AD_ACCOUNT_ID` | Meta ads account id |
| `IG_USER_ID` | Instagram business user id |
| `TIKTOK_ACCESS_TOKEN` | TikTok Content Posting API token |
| `TIKTOK_PRIVACY_LEVEL` | TikTok privacy level (unaudited apps: `SELF_ONLY`) |
| `YOUTUBE_CLIENT_ID` | YouTube OAuth client id |
| `YOUTUBE_CLIENT_SECRET` | YouTube OAuth client secret |
| `YOUTUBE_REFRESH_TOKEN` | YouTube OAuth refresh token |
| `YOUTUBE_PRIVACY_STATUS` | Upload privacy (`public`/`unlisted`/`private`) |
| `YOUTUBE_CATEGORY_ID` | YouTube video category id |
| `PILOT_MODE` | Enables the fail-closed private YouTube pilot |
| `PILOT_TEST_ASSET_DIR` | Dedicated allowlisted local asset directory |
| `YOUTUBE_DAILY_UPLOAD_CAP` | Pilot uploads per UTC day (default `4`) |
| `PILOT_RETENTION_DAYS` | Days before pilot video/asset/record cleanup (default `14`) |
| `SMTP_HOST`, `SMTP_TO` | SMTP relay and alert recipients |
| `R2_ACCOUNT_ID` | Cloudflare R2 account id |
| `R2_ACCESS_KEY_ID` | R2 access key |
| `R2_SECRET_ACCESS_KEY` | R2 secret key |
| `R2_BUCKET` | R2 bucket name |
| `R2_PUBLIC_BASE_URL` | R2 public base URL |
| `OPENAI_API_KEY` | OpenAI generation key |
| `ANTHROPIC_API_KEY` | Anthropic generation key |
| `SITE_REBUILD_WEBHOOKS` | Webhook URLs triggered on site rebuild |
| `DUPLICATE_COSINE_DISTANCE` | pgvector dedup threshold |

## Architecture

```
+-----------+     +----------------+     +----------------+
|  Browser  | --> | FastAPI        | --> | Celery worker  |
| (React UI)|     | backend.main   |     | (solo pool)    |
+-----------+     +----------------+     +-------+--------+
                                                 |
                              +------------------+------------------+
                              |                                     |
                       +------v------+                      +-------v-------+
                       | PostgreSQL  |                      | Redis         |
                       | (+ pgvector)|                      | broker/locks  |
                       +-------------+                      +---------------+
                              |
            +-----------------+------------------+
            |                 |                  |
     +------v------+   +------v------+    +------v------+
     | YouTube API |   | Meta Graph  |    | TikTok API  |
     | (Data v3)   |   | (v23.0)     |    | (Posting)   |
     +-------------+   +-------------+    +-------------+
```

## Status

**Pilot-ready:** a local-only private-pilot route now provides SQLite schema
bootstrap, loopback API/UI startup, observed upload confirmation, 14-day
backup/cleanup maintenance, and a restore-read drill without Docker. The
separate VPS path remains available for PostgreSQL/Caddy deployments. A real
OAuth upload and optional SMTP delivery still require the operator's controlled
channel and relay.

**Needs credentials:** TikTok publishing, Meta (Facebook Page / Instagram /
Ads), R2 clip hosting. All code paths exist and degrade gracefully without
tokens.

## Docs

- [docs/API.md](docs/API.md) — REST endpoints (OpenAPI snapshot:
  [docs/openapi.json](docs/openapi.json))
- [docs/RUNBOOK.md](docs/RUNBOOK.md) — incident runbook
- [docs/LOCAL_PILOT.md](docs/LOCAL_PILOT.md) — local-only private-pilot operations
- [docs/RUNBOOK_YOUTUBE_PRIVATE_PILOT.md](docs/RUNBOOK_YOUTUBE_PRIVATE_PILOT.md) — controlled pilot operations
- [docs/DEPLOY.md](docs/DEPLOY.md) — Linux VPS + Caddy deployment
- [docs/MIGRATIONS.md](docs/MIGRATIONS.md) — alembic revision chain
- [docs/VIDEO_ANALYSIS.md](docs/VIDEO_ANALYSIS.md) — video-analysis contract and operations
- [docs/OPERATIONS.md](docs/OPERATIONS.md) — verified operator handoff and safety boundaries
- [docs/CONTENT_PLAYBOOK.md](docs/CONTENT_PLAYBOOK.md) — content strategy
- [docs/HOOK_TEMPLATES.md](docs/HOOK_TEMPLATES.md) — hook patterns
- [docs/trend_report.md](docs/trend_report.md) — latest trend report
- [CONTRIBUTING.md](CONTRIBUTING.md) — how to contribute
