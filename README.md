# Auto-Post

[![CI](https://github.com/bravforcode/auto-post/actions/workflows/ci.yml/badge.svg)](https://github.com/bravforcode/auto-post/actions/workflows/ci.yml)

Standalone YouTube content ops pipeline: generate clips, cut highlights, scout
trends, watch competitors, and publish to YouTube — with a FastAPI + Celery
backend, a React approval UI, and optional Meta/TikTok publishing behind the
same content engine.

## Features

- **Content engine** — articles + social posts with a full status flow
  (`pending → processing → draft → review → approved → published`), JWT RBAC
  (viewer/editor/approver), and an audit log for every approval decision.
- **Reels queue** — batch-upload `clips/*.mp4` to YouTube with skip-if-done
  dedupe (`reels_queue.youtube_video_id` marks what already shipped).
- **Highlight cutter** — ffmpeg-based top-moment extraction from long videos.
- **Trend stack** — daily trend scouting per region with JSONL history,
  competitor watching, hook suggestions, and a weekly digest.
- **Vector dedup** — pgvector cosine-distance duplicate detection on articles.
- **Approval UI** — Vite + React 18 frontend for reviewing/approving content.

## Quickstart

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
python automation\youtube_pipeline.py --enqueue --auto-approve --publish
```

Enqueues `clips/*.mp4`, auto-approves, uploads to YouTube. Requires the
`YOUTUBE_*` OAuth trio. Already-uploaded items are skipped (skip-if-done).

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
| `DATABASE_URL` | Postgres (asyncpg) connection string |
| `CELERY_BROKER_URL` | Redis broker URL for Celery |
| `CELERY_RESULT_BACKEND` | Celery result backend URL |
| `REDIS_URL` | Redis URL for locks/cache |
| `JWT_SECRET` | Auth signing key (empty = open mode, dev only) |
| `ENV` | Environment name (`production` requires `JWT_SECRET`) |
| `PORT` | API port override |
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

**Verified live:** YouTube upload pipeline, highlight cutter, trend scout +
history, competitor watch, hook suggester, weekly digest, CI green, 114 tests
passing.

**Needs credentials:** TikTok publishing, Meta (Facebook Page / Instagram /
Ads), R2 clip hosting. All code paths exist and degrade gracefully without
tokens.

## Docs

- [docs/API.md](docs/API.md) — REST endpoints (OpenAPI snapshot:
  [docs/openapi.json](docs/openapi.json))
- [docs/RUNBOOK.md](docs/RUNBOOK.md) — incident runbook
- [docs/MIGRATIONS.md](docs/MIGRATIONS.md) — alembic revision chain
- [docs/CONTENT_PLAYBOOK.md](docs/CONTENT_PLAYBOOK.md) — content strategy
- [docs/HOOK_TEMPLATES.md](docs/HOOK_TEMPLATES.md) — hook patterns
- [docs/trend_report.md](docs/trend_report.md) — latest trend report
- [CONTRIBUTING.md](CONTRIBUTING.md) — how to contribute
