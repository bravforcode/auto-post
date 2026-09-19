# YouTube private-pilot runbook

Use this runbook only for the controlled pilot deployed with
docker-compose.prod.yml. It is deliberately restrictive:

| Control | Enforced behavior |
|---|---|
| Visibility | PILOT_MODE requires YouTube privacy private. Public and unlisted values fail before upload. |
| Asset scope | Only a regular file below PILOT_TEST_ASSET_DIR is accepted. Traversal and symlink paths are rejected. |
| Approval | Automatic approval is available only to a persisted pilot record created from an allowlisted asset. Ordinary reels remain manual. |
| Volume | At most YOUTUBE_DAILY_UPLOAD_CAP records can be created and at most that many private videos can publish per UTC day. Default: 4. |
| Retention | After 14 days, the scheduler deletes the remote private video, the local asset, and the pilot record; a non-content audit event remains. |
| Credentials | Only the scheduler receives the YouTube OAuth secret files and writable asset mount. |

## Local workstation route

When the pilot should stay on one workstation, do not adapt the Docker
scheduler or set its non-interactive confirmation flag. Use
[LOCAL_PILOT.md](LOCAL_PILOT.md) instead. The local launcher pins SQLite,
loopback binding, private visibility, a four-per-day cap, a dedicated asset
directory, observed "publish --yes", and backup/cleanup-only scheduled
maintenance. It never starts a public tunnel or unattended upload loop.

## Daily operator checklist

1. Confirm the service state:

   ~~~bash
   docker compose --env-file .env.production -f docker-compose.prod.yml ps
   curl --fail https://$DOMAIN/healthz
   curl --fail https://$DOMAIN/readyz
   ~~~

2. Confirm the only file in PILOT_ASSET_HOST_DIR is a new, rights-cleared pilot
   asset. It must not be a symlink and must not be reused from a previous run.

3. Confirm the intended settings without printing credentials:

   ~~~bash
   docker compose --env-file .env.production -f docker-compose.prod.yml exec scheduler python -c "from backend.app.config import get_settings; s=get_settings(); print(s.pilot_mode, s.youtube_privacy_status, s.youtube_daily_upload_cap, s.pilot_retention_days)"
   ~~~

   The expected output is True private 4 14 (or the explicitly approved cap
   and retention values).

4. Review scheduler logs after a cycle:

   ~~~bash
   docker compose --env-file .env.production -f docker-compose.prod.yml logs --tail=150 scheduler
   ~~~

5. Verify that any newly published video is private in YouTube Studio. Do not
   rely only on the application log.

## Controlled first upload

The scheduler runs daily, but a first upload should be an observed one-shot
run. This is a live action and may create a real private video.

~~~bash
docker compose --env-file .env.production -f docker-compose.prod.yml run --rm scheduler python scripts/pilot_scheduler.py --once
~~~

Then query the persisted pilot data without exposing a video URL publicly:

~~~bash
docker compose --env-file .env.production -f docker-compose.prod.yml exec postgres psql -U auto_post -d auto_post -c "SELECT id, status, youtube_video_id, upload_day, expires_at FROM pilot_uploads ORDER BY created_at DESC"
~~~

A rerun must reuse an existing published record rather than create another
YouTube video. If a different video ID appears for the same asset, stop the
scheduler and investigate before another cycle.

## Refusals are expected safety behavior

These outcomes are correct and must not be bypassed:

- A clip outside PILOT_TEST_ASSET_DIR, a symlink, or a changed asset fingerprint
  is rejected.
- Public or unlisted privacy is rejected when PILOT_MODE is enabled.
- A fifth asset for the same UTC day is rejected at enqueue time. A cap reached
  at publish time is also rejected.
- --auto-fetch is unavailable in pilot mode.
- --auto-approve outside pilot mode is rejected.
- A generic ready reel cannot piggyback on the pilot scheduler.

Do not edit the database to work around a refusal. Correct the asset,
configuration, or schedule and start a new controlled run.

## OAuth, quota, and upload failures

The scheduler sends SMTP alerts for upload failures. The task treats invalid
grant, quota, daily-limit, pilot, and privacy failures as non-retryable, so it
will not spin or accidentally retry into a new day.

| Symptom | Response |
|---|---|
| invalid_grant or token exchange failure | Stop scheduler, replace only secrets/youtube_refresh_token.txt after rerunning the OAuth setup with youtube.upload scope, then start scheduler and observe one run. |
| quotaExceeded or dailyLimitExceeded | Leave the record approved; do not force it. Resume the next UTC day after confirming the cap and YouTube quota. |
| Upload returns no video ID or a network error | Stop scheduler, inspect the record and YouTube Studio for a private copy before retrying. If an ID is present, the record is idempotent. |
| SMTP alert missing | Check monitor and scheduler logs and SMTP_HOST/FROM/TO plus the smtp_password secret. Do not assume the absence of email means success. |

## Health and alert test

The monitor probes the API readiness endpoint, asks Celery for a worker ping,
and checks that a non-empty backup archive is newer than the configured
freshness window. Production Compose mounts the backup volume read-only for
this check; it does not replace an offsite backup or restore drill.
It sends one alert on failure and a recovery alert when the state changes.
The control plane sends `x-worker-token` to the external analysis worker
`/healthz` endpoint, matching analysis requests; a missing token or non-HTTPS
worker fails readiness in staging and production.

~~~bash
docker compose --env-file .env.production -f docker-compose.prod.yml logs --tail=100 monitor
docker compose --env-file .env.production -f docker-compose.prod.yml exec monitor python scripts/health_monitor.py --once
~~~

`/metrics` is an internal API endpoint and is not routed through public Caddy.
Scrape it only from a private monitoring network; do not publish it as a
browser-facing route.

To test SMTP deliberately, use a non-sensitive subject through the configured
container:

~~~bash
docker compose --env-file .env.production -f docker-compose.prod.yml exec scheduler python -c "from backend.app.notifications import send_alert; raise SystemExit(0 if send_alert('pilot SMTP test', 'operator-initiated test') else 1)"
~~~

## Staging verification gate

Run `scripts/verify_pilot.py` only against a disposable staging tenant or
database. It intentionally creates keyword, affiliate-program, and article
rows. Strict staging/production verification requires all of these short-lived
inputs: `BACKEND_URL`, `ENV=staging` or `production`, `VERIFY_PILOT_TOKEN`,
`VERIFY_PILOT_CORS_ORIGIN`, and `VERIFY_PILOT_SITE`. The CORS check compares the
returned `Access-Control-Allow-Origin` to the exact configured origin; a bare
200/204 response is not sufficient. Remove or expire the verification token
after the run and clean the namespace before promoting a release.

## Backup and restore drill

The backup container creates a compressed pg_dump archive and a SHA-256
sidecar daily, then removes archives older than BACKUP_RETENTION_DAYS. The
archive is published atomically. A backup failure sends an SMTP alert and
exits the loop so Compose restart/monitoring can surface the failure; it is not
silently swallowed. Local-volume backup is not offsite or immutable, so an
external encrypted object-storage copy remains a release gate.

~~~bash
docker compose --env-file .env.production -f docker-compose.prod.yml exec backup python3 /app/backup_postgres.py
docker compose --env-file .env.production -f docker-compose.prod.yml exec backup ls -lh /backups
~~~

Keep the matching `.dump.sha256` sidecar with each archive. The restore tool
checks it before calling `pg_restore` when present.

Validate an archive without altering a database:

~~~bash
docker compose --env-file .env.production -f docker-compose.prod.yml exec backup pg_restore --list /backups/<archive>.dump >/dev/null
~~~

Perform a full restore drill only into a disposable database. The restore tool
requires --apply and an explicit database name, verifies the
0018_video_analysis_tenant_idempotency schema head, and reads pilot_uploads:

~~~bash
docker compose --env-file .env.production -f docker-compose.prod.yml exec backup sh -lc 'export PGPASSWORD="$(cat /run/secrets/postgres_password)"; dropdb --if-exists auto_post_restore; createdb auto_post_restore; python3 /app/restore_drill.py /backups/<archive>.dump --apply --database auto_post_restore'
~~~

Never run a restore against auto_post. Record the archive name, restore target,
schema result, and operator in launch evidence.

## Retention cleanup

The scheduler runs cleanup after each daily publish cycle. On expiry it:

1. Deletes the private remote YouTube video; HTTP 404 counts as already clean.
2. Revalidates the local allowlisted path and removes the asset.
3. Deletes the pilot_uploads row.
4. Keeps an ApprovalAuditLog event without content payload.

Cleanup failures become cleanup_failed, remain eligible for the next cleanup
cycle, and send SMTP alert. Inspect them with:

~~~bash
docker compose --env-file .env.production -f docker-compose.prod.yml exec postgres psql -U auto_post -d auto_post -c "SELECT id, status, youtube_video_id, error_message, expires_at FROM pilot_uploads WHERE status = 'cleanup_failed'"
~~~

Test the accelerated 14-day path only in a disposable database and asset
directory by running the regression test:

~~~bash
python -m pytest -q tests/test_youtube_private_pilot.py
~~~

Do not shorten production retention or edit expires_at simply to demonstrate
cleanup.

## Emergency stop and rollback

Stop uploads immediately:

~~~bash
docker compose --env-file .env.production -f docker-compose.prod.yml stop scheduler
~~~

This does not delete a video already uploaded. If needed, make its visibility
private in YouTube Studio, record the video ID, then resolve the cause before
starting the scheduler again. For an application rollback, keep the scheduler
stopped, restore a tested release tag, apply only compatible migrations, and
verify API, worker, monitor, backup, and Caddy health before re-enabling it.

## Launch evidence to retain

Store only operational evidence, never credentials or media content:

- release tag and image digest;
- CI run URL/status;
- migration revision output;
- Caddy HTTPS and API health checks;
- scheduler log excerpt showing privacy private and one video ID;
- YouTube Studio private-visibility confirmation;
- SMTP test result;
- backup archive and restore-drill result;
- cleanup test result and, after the retention window, deletion confirmation.
