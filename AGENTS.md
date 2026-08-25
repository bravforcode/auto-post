# AGENTS.md — Auto-Post (C:\auto-post)

Standalone extraction from `C:\Users\menum\graxia os` (2026-08-25). Not a full monorepo — source at graxia os is still canonical.

## Structure

- `automation/` — runnable scripts (no `app.*` dependency except `clip_poster.py` → `backend/agents/social/instagram_agent.py`):
  - `content_generator.py` — FB(6)+TikTok(3)+Blog(2) JSON → `docs/content/generated/daily-*.json`
  - `meta_poster.py` — FB Page post + Ads (Graph v21)
  - `clip_poster.py` — batch `clips/*.mp4` + `clips/captions.json` → IG/FB Reels
  - `run_daily.py` — orchestrator: generate → auto-post first FB item → build AD campaign (PAUSED) → summary
- `backend/` — FastAPI + Celery + SQLAlchemy copy-pasted from graxia os; **imports `app.*` (`app.database`, `app.config`, `app.middleware.auth`, `app.tasks.celery_app`, etc.) which does NOT exist in this repo** — will not import/run without the parent codebase or shimming
  - `api/content_engine.py` → router `prefix="/content"` (`/api/v1/content` when mounted)
  - `content_engine_service.py` — AI outline/section/article pipeline + affiliate injection
  - `models/content_engine.py` — `content_keywords`, `content_articles`, `affiliate_programs`, `affiliate_clicks`, `revenue_snapshots` (pgvector `vector(1536)`)
  - `tasks/content_engine_tasks.py` — `generate_article_task` / `publish_article_task` / `seed_keywords_task` with Redis lock + duplicate check
  - `agents/social/` — `base_social_agent.py`, `facebook_agent.py` (v18), `instagram_agent.py`, `line_agent.py`
- `frontend/ContentEngine.tsx` — approval queue UI; expects `GET /api/v1/content/stats` + `articles?status=draft|published`
- `clips/` — drop `.mp4` here; keys in `captions.json` must match filenames exactly
- `requirements.txt`, `start.ps1`, `.env.example` — only config; no `opencode.json`, no linter/formatter/test config, no CI

## Setup & Commands (PowerShell, Windows paths)

```powershell
cd C:\auto-post
copy .env.example .env   # fill tokens before any live call
python -m venv venv; .\venv\Scripts\Activate.ps1; pip install -r requirements.txt

# Content (deterministic, $0)
python automation\content_generator.py
# Content via OpenAI (falls back to template on any failure)
python automation\content_generator.py --ai
dir docs\content\generated\

# FB post — dry print if no token
python automation\meta_poster.py --post "สวัสดีจาก auto-post"
python automation\meta_poster.py --ads          # DRY-RUN, PAUSED — safe
python automation\meta_poster.py --ads --live   # spends money

# IG Reels (needs IG_USER_ID + META_PAGE_TOKEN)
python backend\agents\social\instagram_agent.py --video https://cdn.example.com/clip.mp4 --caption "แคปชัน #reels" --reel

# Clip batch
python automation\clip_poster.py          # dry-run
python automation\clip_poster.py --live   # live (currently stub — prints "would publish")

# Daily orchestrator
python automation\run_daily.py

# API + worker (only works with full graxia os `app` package wired up)
uvicorn backend.api.content_engine:app --reload --port 8000
celery -A backend.tasks.content_engine_tasks worker --loglevel=info
```

No `uv`/`bun`/`biome`/`ruff` in this repo despite global instruction — this repo uses `venv`+`pip` via `start.ps1`. No tests to run (`pytest` in requirements but no test files).

## Env (see `.env.example`)

Required for live paths: `META_PAGE_TOKEN`, `META_PAGE_ID`, `IG_USER_ID`, `META_AD_ACCOUNT_ID` (`act_…`), `META_ACCESS_TOKEN`, `OPENAI_API_KEY`/`ANTHROPIC_API_KEY`, `DATABASE_URL` (or `SUPABASE_*`), `REDIS_URL`/`CELERY_BROKER_URL`. Loader is `python-dotenv`/`pydantic-settings` — copy `.env.example` → `.env` in repo root.

## Flow

```
content_generator → docs/content/generated/*.json → human review in ContentEngine.tsx → Approve → meta_poster / clip_poster → publish
run_daily.py automates: content_generator --ai → post first queue FB item (if token) → build ads PAUSED → summary
```

Status flow: `pending → processing → draft → review → approved → published` (`archived`/`failed` terminal). Publish rejects non-`approved`. Celery tasks manage `pending→processing→draft/failed` with 10-min Redis lock.

## Gotchas — Read Before Editing

- **Backend won't run standalone:** every file under `backend/` imports `app.*` from graxia os — don't try to `uvicorn backend.api...` without porting or vendoring the missing package. Automation scripts are the only standalone entrypoints.
- **`clip_poster.py:8` path bug:** `CLIPS_DIR = Path(__file__).parent.parent.parent / "clips"` resolves to `C:\clips`, not `C:\auto-post\clips`. Fix to `parent.parent` before live use.
- **`clip_poster.py --live` is a stub** — prints `would publish (implement upload_to_cdn first)`. Needs public URL upload before IG/FB APIs.
- **Graph API version drift:** `meta_poster.py`+`instagram_agent.py` use `v21.0`, `facebook_agent.py` uses `v18.0` — unify when updating.
- **Env var naming mismatch:** `automation/*` uses `META_*`, `backend/agents/social/facebook_agent.py` reads `FACEBOOK_*` via `settings` — set both or align.
- **No git repo** here (`git status` fails). No CI/workflows; `run_daily.py` docstring references `.github/workflows/free-pipeline.yml` which doesn't exist in this folder.
- **No opencode.json / lint / typecheck config** — don't assume `biome check` or `ruff` is configured.
- **`start.ps1` reinstalls every run** (`pip install -r requirements.txt` unconditionally).

<!-- lean-ctx -->
## lean-ctx

Prefer lean-ctx MCP tools over native equivalents for token savings.
Full rules: @LEAN-CTX.md
<!-- /lean-ctx -->
