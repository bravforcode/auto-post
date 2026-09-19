# Project anatomy

## Application

- backend/app/config.py — refreshable settings and Docker-secret file loading.
- backend/app/pilot.py — private-pilot allowlist, metadata, fingerprint, and
  daily-cap guardrails.
- backend/app/notifications.py — SMTP alert boundary.
- backend/app/integrations/youtube.py — OAuth upload and retention-delete client.
- backend/app/tasks/pilot_cleanup.py — scheduled pilot retention cleanup.
- backend/models/social.py — social/reel queue plus PilotUpload lifecycle model.
- backend/tasks/content_engine_tasks.py — publish implementation used by Celery
  and the in-process scheduler.
- automation/youtube_pipeline.py — CLI planning/enqueue/publish workflow.

## Deployment and operations

- docker-compose.prod.yml — Linux VPS stack: Postgres, Redis, migration, API,
  worker, beat, monitor, dedicated pilot scheduler, backup, frontend, Caddy.
- Caddyfile — same-origin HTTPS frontend/API proxy.
- backend/Dockerfile — non-root application image.
- frontend/Dockerfile — Bun build served by Nginx.
- docker/backup.Dockerfile — pg_dump/restore-drill support image.
- .github/workflows/release-evidence.yml — pinned CI workflow for image builds,
  SBOM/vulnerability evidence, and gated signed release publication.
- scripts/migrate_with_alert.py — one-shot Alembic wrapper with SMTP failure
  notification.
- scripts/health_monitor.py — API/worker state-transition alerts.
- scripts/pilot_scheduler.py — asset-mounted daily pilot cycle.
- scripts/backup_postgres.py and scripts/restore_drill.py — 14-day backup and
  explicit restore verification.
- scripts/local_pilot.py — local-only SQLite launcher, observed upload gate,
  backup/restore drill, and retention maintenance.
- scripts/install_local_pilot_schedule.ps1 — opt-in Windows maintenance-only
  Task Scheduler registration; it never schedules publishing.
- scripts/run_windows_production.ps1 — file-backed production API runner with
  PostgreSQL, Redis, HTTPS CORS, and 32-byte JWT checks.
- scripts/install_windows_production_task.ps1 — Alembic-gated, restartable
  Windows Task Scheduler registration for the API only.
- scripts/bootstrap_local_stack.ps1 — idempotent native PostgreSQL/Redis
  fallback bootstrap, Alembic head migration, secret-file setup, and
  restartable API/Celery/beat/monitor/analysis-worker tasks.
- scripts/run_local_control_plane.ps1 — file-backed local API/Celery/beat/
  monitor role runner with PostgreSQL, Redis, HTTPS CORS, and secret-length
  validation.
- scripts/run_local_redis.ps1 — local Redis supervisor that keeps the
  scheduled task alive while the package-spawned Redis listener is present.

## Schema, tests, and guidance

- alembic/versions/0009_youtube_private_pilot.py — PilotUpload table/indexes.
- tests/test_youtube_private_pilot.py — safety, retention, setting, and asset
  regression coverage.
- tests/test_redis_cost_guard_integration.py — opt-in real-Redis Lua smoke.
- docs/DEPLOY.md — Linux VPS/Caddy provisioning and rollback.
- automation/health_check.py — DATABASE_URL-backed PostgreSQL/SQLite health
  checks plus Alembic-head verification.
- docs/LOCAL_PILOT.md — workstation-only setup, loopback UI/API, observed
  upload, SQLite backup/restore, and maintenance schedule.
- docs/RUNBOOK_YOUTUBE_PRIVATE_PILOT.md — controlled daily operations,
  alerting, backup/restore, and retention response.
- tests/test_local_pilot.py — no-Docker local launcher safety and SQLite
  operational coverage.
- tests/test_setup_youtube_oauth.py — WSL-to-Windows browser handoff
  regression coverage for local OAuth consent.
- .local/ — ignored workstation runtime state for local PostgreSQL, Redis/API
  logs, and dependency build sources; never production data or source.

## Social video analysis

- contracts/social_video_analysis.schema.json — versioned evidence-first JSON
  contract shared by the control plane and Social Video Reader worker.
- backend/video_analysis/ — Pydantic job/options contract, worker client, and
  normalized result envelope.
- backend/models/video_analysis.py — durable job, cleanup, cost, and human
  review state.
- backend/api/video_analysis.py — queued jobs, timeline/evidence retrieval,
  draft creation, retry, and opt-in text-only provider probe.
- backend/tasks/video_analysis_tasks.py — isolated Celery control-plane task,
  worker dispatch, cost/cleanup alerts.
- alembic/versions/0010_video_analysis_jobs.py — durable analysis-job schema
  and SocialPost/ReelQueue source links.
- alembic/versions/0011_funnel_and_stripe_events.py — completes the fresh
  install chain for funnel analytics and Stripe idempotency tables.
- frontend/src/tabs/VideoAnalysisTab.tsx — job controls and evidence timeline.
- evaluation/ and tests/fixtures/video_analysis/ — deterministic contract
  fixture and no-network evaluation checks.
- C:/Users/menum/plugins/social-video-reader/scripts/modules/ — ingestion,
  media, transcription, vision, provider, contract/evidence, and worker
  protocol boundaries.
- C:/Users/menum/plugins/social-video-reader/scripts/analysis_worker.mjs —
  authenticated loopback-first heavy-media worker HTTP boundary.
- evaluation/video_analysis_benchmark.py — deterministic CER/OCR/provenance/
  latency scorer that selects a model only with complete corpus coverage.
- evaluation/benchmark_corpus/ — redacted smoke manifest and protocol for a
  local human-annotated Thai/Chinese/English media corpus.
- alembic/versions/0012_video_analysis_idempotency.py — additive idempotency
  key/index migration for durable analysis submissions.
