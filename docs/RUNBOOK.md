# Runbook — Auto-Post

Six incidents you will actually hit, with symptom → cause → fix.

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

- **New deployment (empty DB):** `alembic upgrade head` is enough.
  Migrations 0001..0008 ship explicit DDL that runs in both sync
  and async env (commit `4ccd85b` made 0001 async-safe). You do not
  need `init_schema.py` for a clean install.
- **Tests / dev bootstrap on a non-prod DSN (e.g. sqlite file or
  ephemeral postgres):** `init_schema.py` is still useful because
  it bypasses alembic's transactional DDL quirks and applies the
  model definitions directly. It is idempotent (re-runs are
  no-ops).
- **Reconciling a half-migrated DB** (alembic stamped head but
  indexes missing, e.g. the 0007/0008 split): run `alembic upgrade
  head` again. 0008 is idempotent and creates only the missing
  indexes.

**Don't** mix the two paths for the same DSN — alembic tracks
applied revisions in `alembic_version`, so the second
`init_schema.py` run on a previously-alembic-managed DB will see a
"current revision" stamp but a schema created by the wrong path.
The result is usually a clean schema but a confused operator.

If you do need to bootstrap a fresh dev DB, the recommended
sequence is:

```bash
# 1. Create the database (manually or via the docker-compose service).
# 2. Apply the migrations.
DATABASE_URL=... alembic upgrade head
# 3. (Optional) re-run init_schema.py to confirm idempotency.
DATABASE_URL=... python scripts/init_schema.py
```

If `init_schema.py` errors after a successful `alembic upgrade`,
the schema is correct — the error is reporting that CREATE TABLE
can't run because the table already exists. That is the intended
behaviour.

---

## 8. ENABLE_TENANT_SCOPING silently leaking rows

**Symptom:** With `ENABLE_TENANT_SCOPING=true` in `.env`, the
`/api/v1/content/*` and `/api/v1/social/*` endpoints return rows that
should not be visible to the caller's tenant. Or the app starts
logging: `[tenant] WARNING: ENABLE_TENANT_SCOPING=true but JWT_SECRET
is empty (open-dev mode)…`

**Cause:** The tenant filter only applies when the principal has a
non-null `tenant_id`. In open-dev auth (`JWT_SECRET=""`), the implicit
principal has `tenant_id=None` and `scoped_query` short-circuits to
"no filter". Locally that's the intended single-tenant dev experience;
in any other environment it is a data-leak footgun.

**Fix:**

- **Local dev single-tenant:** leave `ENABLE_TENANT_SCOPING` unset /
  false. Default is `false`; the helpers are no-ops.
- **Local dev multi-tenant:** set both `JWT_SECRET` (anything) and
  `ENABLE_TENANT_SCOPING=true`. Open-dev only happens with the
  explicit `JWT_SECRET=""` combination, which the warning pins.
- **Prod:** set `JWT_SECRET` from a secret manager, mint real tokens
  with a `tenant_id` claim via `create_access_token(email, role,
  tenant_id=...)`, and set `ENABLE_TENANT_SCOPING=true`. Every
  request goes through `get_current_user_from_token` which extracts
  the claim; the helpers apply the filter; cross-tenant reads return
  404 (see test cases in `tests/test_multi_tenancy.py`).

If the warning appears in prod logs, the deployment is misconfigured
and the operator should treat it as a P0 incident — the flag is on
but isolation is silently disabled.
