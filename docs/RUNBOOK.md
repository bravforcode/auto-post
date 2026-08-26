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
