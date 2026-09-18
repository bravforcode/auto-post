# AGENTS.md — Auto-Post (C:\auto-post)

Standalone extraction from `C:\Users\menum\graxia os` (2026-08-25). **Now fully standalone** — the `backend/app/` shim package makes everything run without the parent repo. This repo is its own git repo with CI.

## Structure

- `automation/` — runnable scripts:
  - `content_generator.py` — FB(6)+TikTok(3)+Blog(2) JSON → `docs/content/generated/daily-*.json` (`--ai` falls back to template on any failure)
  - `meta_poster.py` — FB Page post + Ads (Graph **v23.0**)
  - `clip_poster.py` — batch `clips/*.mp4` + `clips/captions.json` → IG/FB Reels via R2 upload (live path works; needs R2_* env)
  - `youtube_pipeline.py` — clips/*.mp4 → reels_queue → YouTube upload (`--enqueue --auto-approve --publish`; publish leg needs YOUTUBE_* OAuth trio; runs task in-process, no broker)
  - `run_daily.py` — orchestrator: generate → auto-post first FB item → build AD campaign (PAUSED) → summary
- `backend/` — FastAPI + Celery + SQLAlchemy, standalone:
  - `app/` — shim package (config/database/auth JWT+RBAC/core services) ported from graxia os contracts
  - `main.py` — app entrypoint; mounts content+social+reels routers under `/api/v1`; lifespan create_all + additive-column ALTERs; **refuses boot when ENV=production without JWT_SECRET**
  - `api/content_engine.py` (`/content`: stats/articles CRUD/approve/reject/publish/schedule/generate), `api/social.py` (`/social/posts*`, `/reels*`) — all mutators RBAC-guarded (viewer/editor/approver)
  - `models/social.py` — SocialPost / ReelQueueItem (+`youtube_video_id`) / ApprovalAuditLog
  - `tasks/content_engine_tasks.py` — generate/publish_article/publish_social/publish_reel tasks; Redis lock w/ ownership token; graceful no-creds degradation
  - `agents/social/` — facebook_agent (v23.0), instagram_agent (v23.0), line_agent
  - `app/integrations/` — tiktok.py (Content Posting API, PULL_FROM_URL), youtube.py (Data API v3 resumable upload)
  - `services/vector_search.py` — real pgvector `<=>` dedup (dialect-guarded; `exclude_id` self-exclusion)
- `frontend/` — Vite+React18 TS approval UI (`src/tabs/`: Articles/Social/Reels); bun test suite; `bun run build`
- `alembic/` — migrations 0001 core → 0002 social/reels → 0003 youtube column (see `docs/MIGRATIONS.md`)
- `.github/workflows/ci.yml` — pytest + bun test + build
- `scripts/` — verification tooling (`import_probe.py`, `verify_migrations.py`, `proof_vector_dedup.py`, `probe_youtube_live.py`, `run_uvicorn_pg.cmd`)

## Setup & Commands (PowerShell)

```powershell
cd C:\auto-post
copy .env.example .env   # fill tokens before any live call
uv venv venv; .\venv\Scripts\Activate.ps1; pip install -r requirements.txt

# Tests (44 backend / 11 frontend)
.\venv\Scripts\python.exe -m pytest -q
cd frontend; bun install; bun test; bun run build

# Infra (host ports overridable — coexists with other projects on 5432/6379)
$env:POSTGRES_HOST_PORT="5433"; $env:REDIS_HOST_PORT="6380"; docker compose up -d

# API + worker
$env:DATABASE_URL="postgresql+asyncpg://auto_post:auto_post@localhost:5433/auto_post"
$env:CELERY_BROKER_URL="redis://localhost:6380/1"
.\venv\Scripts\python.exe -m uvicorn backend.main:app --port 8000
.\venv\Scripts\python.exe -m celery -A backend.tasks.content_engine_tasks worker --pool=solo --loglevel=info

# Migrations
.\venv\Scripts\python.exe -m alembic upgrade head   # DATABASE_URL inline per command

# Automation
python automation\content_generator.py [--ai]
python automation\meta_poster.py --post "สวัสดี"     # dry print if no token
python automation\meta_poster.py --ads --live        # spends money
python automation\clip_poster.py [--live]
python automation\run_daily.py
```

## Env (see `.env.example`)

Live paths need: `META_PAGE_TOKEN`, `META_PAGE_ID`, `IG_USER_ID`, `META_AD_ACCOUNT_ID`, `TIKTOK_ACCESS_TOKEN`, YouTube OAuth trio (`YOUTUBE_CLIENT_ID/SECRET/REFRESH_TOKEN` — scope `youtube.upload`; a bare `GOOGLE_API_KEY` is read-only AND must have YouTube Data API enabled in its Cloud project), `OPENAI_API_KEY`/`ANTHROPIC_API_KEY`, `DATABASE_URL`, `CELERY_BROKER_URL`, `R2_*`, `JWT_SECRET` (empty = open mode, dev only).

## Flow

```
content_generator → docs/content/generated/*.json → frontend review → Approve → publish (FB/TikTok/YouTube/IG)
run_daily.py automates: generate --ai → post first FB item → build ads PAUSED → summary
```

Status flow: `pending → processing → draft → review → approved → published` (`archived`/`failed` terminal). Publish rejects non-`approved`. Broker-down dispatch degrades to `queued_stored/dispatched:false`.

## Gotchas — Read Before Editing

- **Docker ports:** this machine runs other stacks on 5432/6379 — use `POSTGRES_HOST_PORT=5433 REDIS_HOST_PORT=6380 docker compose up -d`. Docker Desktop here is unstable (daemon pipe dies; containers exit 255 after restarts) — re-check `docker compose ps` before any PG-dependent work.
- **DATABASE_URL/CELERY_BROKER_URL don't persist between pwsh invocations** — set inline in every command.
- **Env var naming:** unified on `META_*`; legacy agents bridge uppercase properties off `settings`.
- **Open-mode auth:** empty `JWT_SECRET` + ENV≠production ⇒ every request acts as approver (loud warning at boot; hard refusal in production).
- **`scheduled_at` naive ISO** from clients is interpreted as UTC (naive-vs-aware used to 500).
- **TikTok unaudited apps:** SELF_ONLY only, ≤5 users/24h; PULL_FROM_URL requires domain ownership verified in TikTok for Developers.
- **Meta Graph v23.0** valid until Oct 2027 (v21 removed Jan 2027 — already bumped).
- **No lint/typecheck config** beyond tsc in frontend build; don't assume biome/ruff.
- **`start.ps1` reinstalls every run** (`pip install -r requirements.txt` unconditionally).

# OpenWolf

Read `.wolf/OPENWOLF.md` for the project protocol. Before reading files consult
`.wolf/anatomy.md`; before code read `.wolf/cerebrum.md`.
