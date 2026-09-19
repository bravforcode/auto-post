# Auto-Post Production Readiness Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the Auto-Post control plane and the on-demand Social Video Reader into a bounded, evidence-gated, privacy-aware, restartable publishing system without bypassing public-access rules or exposing credentials.

**Architecture:** Keep `C:/auto-post` as the durable API/Celery control plane and `C:/social-video-reader-on-demand` as the public-only media worker. Introduce explicit policy modules at the control-plane/worker boundary: runtime readiness, evidence coverage, publish readiness, consent, and idempotent state transitions. Preserve the active/original plugin at `C:/Users/menum/plugins/social-video-reader`; synchronize only through the versioned contract and staging tests.

**Tech Stack:** FastAPI, Pydantic v2, SQLAlchemy/Alembic, Celery/Redis, PostgreSQL/SQLite test fixtures, React 18/TypeScript/Vite, Node.js ESM, FFmpeg, Faster-Whisper, PaddleOCR, existing test runners.

## Global Constraints

- Public-only retrieval: no login, cookies, CAPTCHA bypass, private API, or stealth access.
- Raw video/audio cloud upload remains opt-in and defaults to false.
- Transcript/caption egress remains a separate explicit consent and is text-only.
- Never read, print, edit, commit, or persist secret values; use presence/configuration booleans only.
- Preserve unrelated dirty worktree changes; do not reset, stash, checkout, merge, commit, push, deploy, or run production migrations.
- Additive migrations only; production schema changes are applied by Alembic, never startup `create_all`/ALTER.
- Production behavior changes require a failing regression test before implementation and a fresh verification run after implementation.
- `configured`, `reachable`, `authenticated`, `verified`, and `used` are separate provider states.
- A decoded frame is not automatically an OCR or VLM observation; coverage fields must remain stage-specific.

---

### Task 1: Freeze the runtime and consent policy at the API boundary

**Files:**
- Create: `backend/video_analysis/policy.py`
- Modify: `backend/video_analysis/schemas.py:165-216`
- Modify: `backend/api/video_analysis.py:42-181`
- Modify: `backend/video_analysis/worker_client.py:22-102`
- Test: `tests/test_video_analysis_policy.py`
- Test: `tests/test_video_analysis_contract.py`

**Interfaces:**
- Produces `AnalysisConsent`, `RuntimeProviderState`, `validate_analysis_options()`, and `publish_blockers()` for later tasks.
- `AnalysisConsent` stores `allow_cloud_media`, `allow_transcript_egress`, `save_media`, and `redact_pii` as immutable job inputs.
- `RuntimeProviderState` reports booleans and safe status strings; it never returns credential values.

- [x] **Step 1: Write failing tests** for transcript egress requiring explicit consent, production worker token/TLS requirements, safe provider-state serialization, and rejection of an unsafe `save_media_dir`.
- [x] **Step 2: Run `.\venv\Scripts\python.exe -m pytest -q tests/test_video_analysis_policy.py` and confirm the new tests fail for missing policy symbols/fields.
- [x] **Step 3: Implement the policy module and add `allow_transcript_egress` plus bounded option validation; strip internal idempotency metadata from public responses.
- [x] **Step 4: Wire API job creation and worker request construction to persist and forward the consent snapshot; redact worker HTTP error details before persistence.
- [x] **Step 5: Run the focused tests, then `.\venv\Scripts\python.exe -m pytest -q tests/test_video_analysis_policy.py tests/test_video_analysis_contract.py`.

### Task 2: Make evidence coverage and result status truthful

**Files:**
- Modify: `contracts/social_video_analysis.schema.json:1-266`
- Modify: `backend/video_analysis/schemas.py:31-162,257-423`
- Modify: `C:/social-video-reader-on-demand/scripts/social_video_reader.mjs:5390-5635`
- Modify: `C:/social-video-reader-on-demand/scripts/modules/evidence.mjs` when the existing evidence boundary owns normalization
- Test: `tests/test_video_analysis_contract.py`
- Test: `C:/social-video-reader-on-demand/tests/social_video_reader.test.mjs`

**Interfaces:**
- Adds `coverage` objects for frame, OCR, transcript, and vision stages.
- Adds `analysis_result_hash`, `input_sha256`, `complete_ocr_scan`, and `retrieval_status` without removing v1 fields.
- Every field-evidence reference must resolve to an evidence item before a result can be publish-ready.

- [x] **Step 1: Add failing contract tests for unresolved evidence refs, missing coverage on a partial result, and source 30 FPS/requested 60 FPS reporting.
- [x] **Step 2: Run the focused Python and Node tests and record the expected failures.
- [x] **Step 3: Add stage-specific coverage normalization and preserve `partial`/`blocked_public_access` instead of defaulting unknown worker status to `completed`.
- [x] **Step 4: Emit source/effective/requested FPS, decoded/extracted/OCR/VLM requested/completed/skipped counts, interval coverage, and completion booleans from the worker.
- [x] **Step 5: Validate evidence IDs, timestamps, hashes, and field evidence in the control-plane contract.
- [x] **Step 6: Run Python contract tests, Node regression tests, `node --check`, and the deterministic benchmark checks.

### Task 3: Add immutable run metadata and durable stage lifecycle

**Files:**
- Create: `backend/models/video_analysis_run.py`
- Modify: `backend/models/video_analysis.py:21-68`
- Create: `alembic/versions/0013_video_analysis_runs.py`
- Modify: `backend/tasks/video_analysis_tasks.py:64-155`
- Modify: `backend/api/video_analysis.py:129-243`
- Test: `tests/test_video_analysis_runs.py`
- Test: `tests/test_video_analysis_contract.py`

**Interfaces:**
- `VideoAnalysisRun` stores `job_id`, `run_id`, `attempt`, `lease_token`, `claimed_by`, `lease_expires_at`, `stage`, `stage_status`, `input_sha256`, `result_sha256`, and safe usage/telemetry JSON.
- `claim_analysis_job(job_id, worker_id)` atomically changes `queued` to `running` and returns a lease.
- `complete_analysis_run(run_id, result)` verifies the lease and writes the final immutable manifest.

- [x] **Step 1: Write failing tests for two concurrent claims, expired-lease recovery, idempotency-key insert races, and result hash persistence.
- [x] **Step 2: Run the focused tests to confirm race-safe behavior is absent.
- [x] **Step 3: Add the additive migration/model and implement atomic claim/lease helpers using the existing SQLAlchemy session patterns.
- [x] **Step 4: Replace the non-atomic `status == running` check with the claim helper and checkpoint stage transitions around the worker call.
- [x] **Step 5: Catch duplicate idempotency inserts, re-read the existing job, and scope the key fingerprint to the authenticated tenant/principal.
- [x] **Step 6: Run migration-shape tests and the complete video-analysis Python suite; do not run `alembic upgrade` against production.

### Task 4: Enforce analysis and publishing gates

**Files:**
- Create: `backend/video_analysis/readiness.py`
- Modify: `backend/api/video_analysis.py:245-292`
- Modify: `backend/api/social.py:142-198,292-314`
- Modify: `backend/tasks/content_engine_tasks.py:442-485,506-737`
- Modify: `backend/models/social.py:19-119`
- Test: `tests/test_video_analysis_publish_gate.py`
- Test: `tests/test_video_analysis_contract.py`
- Test: `tests/test_new_endpoints.py`

**Interfaces:**
- `evaluate_analysis_readiness(result, requested_options)` returns deterministic blockers and a readiness score.
- `analysis_result_hash` is required when creating a draft from an analysis.
- Publish checks the immutable analysis snapshot, evidence readiness, cleanup state, consent, and human review independently of frontend state.

- [x] **Step 1: Write failing tests proving metadata-only/partial results can be drafted but cannot publish, and that post approval does not automatically approve analysis evidence.
- [x] **Step 2: Run the tests and confirm the existing implementation permits the unsafe path.
- [x] **Step 3: Implement readiness evaluation and separate `analysis_review_status` from editorial `human_review_status`; preserve current approval audit records.
- [x] **Step 4: Add atomic `dispatching`/`publishing` transitions and external publish attempt records; make TikTok text posts explicitly `manual_required`.
- [x] **Step 5: Add result-hash checks so a retried analysis cannot silently change the evidence behind an existing draft.
- [x] **Step 6: Run all social/video analysis tests and verify the task layer rejects unsafe direct invocation as well as API invocation.

### Task 5: Harden worker process lifecycle and retrieval taxonomy

**Files:**
- Modify: `C:/social-video-reader-on-demand/scripts/social_video_reader.mjs:946-1140,1500-1558,1811-1935,3000-3044,3312-3382`
- Modify: `C:/social-video-reader-on-demand/scripts/modules/ocr_client.mjs`
- Modify: `C:/social-video-reader-on-demand/scripts/modules/public_environment.mjs:1-31`
- Create: `C:/social-video-reader-on-demand/scripts/modules/process_lifecycle.mjs`
- Test: `C:/social-video-reader-on-demand/tests/social_video_reader.test.mjs`

**Interfaces:**
- `runProcessTreeBounded(command, args, options)` returns exit/timeout/cleanup state and guarantees descendant cleanup before resolving.
- `classifyRetrievalFailure(error, context)` returns stable public retrieval status and retryability.
- Provider child environments use explicit allowlists; unrelated credentials never reach browser/yt-dlp/FFmpeg/agy children.

- [x] **Step 1: Write failing Node tests for descendant cleanup, OCR timeout cleanup, no secret inheritance, and distinct 403/timeout/private/placeholder statuses.
- [x] **Step 2: Run the tests and confirm the current direct `child.kill()`/status behavior fails them.
- [x] **Step 3: Implement process-group/Job Object cleanup with close-event confirmation and idempotent worker shutdown.
- [x] **Step 4: Route OCR, browser, yt-dlp, FFmpeg, and VLM bounded calls through the lifecycle helper with per-stage deadlines.
- [x] **Step 5: Add retrieval status/error-code mapping without retrying permanent 401/403/404/private failures.
- [x] **Step 6: Run the full staging Node suite, syntax check, and a short local-media smoke test; stop if a process remains after timeout.

### Task 6: Add runtime health, quotas, and observability

**Files:**
- Create: `backend/video_analysis/runtime_probe.py`
- Modify: `backend/api/video_analysis.py:295-304`
- Modify: `backend/app/metrics.py`
- Modify: `backend/tasks/video_analysis_tasks.py:130-154`
- Modify: `backend/app/config.py:189-211`
- Modify: `docs/VIDEO_ANALYSIS.md`
- Modify: `docs/OPERATIONS.md`
- Test: `tests/test_video_analysis_runtime.py`
- Test: `tests/test_observability.py`

**Interfaces:**
- `get_runtime_probe()` returns safe worker/provider readiness and config drift details.
- `reserve_analysis_budget(options)` and `record_analysis_usage(usage)` enforce frame/character/seconds/concurrency ceilings.
- Metrics use low-cardinality labels: stage, provider, outcome, error code.

- [x] **Step 1: Write failing tests for runtime drift, unmetered provider usage, per-stage budget rejection, and stale-job alerts.
- [x] **Step 2: Run focused tests and verify they fail before implementation.
- [x] **Step 3: Implement safe probe and hard budget reservation; keep unknown provider cost as unmetered rather than zero-cost.
- [x] **Step 4: Add stage latency, queue, timeout, coverage, cleanup, and blocked-publish metrics plus `/readyz` worker dependency reporting.
- [x] **Step 5: Make configured webhooks require a secret in production and document the no-secret development behavior.
- [x] **Step 6: Run observability/runtime tests and inspect `/metrics` output for secret/content/high-cardinality leakage.

### Task 7: Add role-aware UI and explicit user actions

**Files:**
- Modify: `frontend/src/tabs/VideoAnalysisTab.tsx:102-279`
- Modify: `frontend/src/tabs/SocialTab.tsx`
- Create: `frontend/src/components/AnalysisReadiness.tsx`
- Create: `frontend/src/components/CoverageBadge.tsx`
- Test: `frontend/tests/VideoAnalysisTab.test.tsx`

**Interfaces:**
- UI submits explicit consent fields and displays safe provider status.
- UI renders stage-specific coverage and blockers; publish controls stay disabled until server readiness confirms.
- Transcript/evidence views are role-aware and paginated.

- [x] **Step 1: Write failing frontend tests for transcript-egress consent, partial-result publish disablement, coverage badges, and viewer redaction.
- [x] **Step 2: Run `bun test frontend/tests/VideoAnalysisTab.test.tsx` and confirm the new expectations fail.
- [x] **Step 3: Add consent controls, readiness panel, coverage badges, and action-oriented retrieval errors.
- [x] **Step 4: Replace full-result polling with list-summary plus selected-job detail polling and add cancel/retry state.
- [x] **Step 5: Run all frontend tests and `bun run build`.

### Task 8: Make platform publishing durable and safe

**Files:**
- Create: `backend/models/publish_attempt.py`
- Create: `alembic/versions/0014_publish_attempts.py`
- Modify: `backend/api/social.py`
- Modify: `backend/tasks/content_engine_tasks.py`
- Modify: `automation/run_daily.py`
- Modify: `automation/meta_poster.py`
- Modify: `automation/clip_poster.py`
- Modify: `automation/youtube_pipeline.py`
- Test: `tests/test_publish_attempts.py`
- Test: `tests/test_run_daily_error_paths.py`
- Test: `tests/test_clip_poster_error_paths.py`

**Interfaces:**
- `PublishAttempt` records provider request/receipt/idempotency state without raw credentials.
- All live-capable commands default to dry-run and require explicit per-run confirmation.
- Scheduler and publish tasks are replay-safe after network/DB failure.

- [x] **Step 1: Write failing tests for duplicate-click dispatch, provider partial success, failed webhook retry, and live-command confirmation.
- [x] **Step 2: Run focused tests and confirm duplicate/partial paths are currently possible.
- [x] **Step 3: Add additive publish-attempt model and outbox/reconciliation path.
- [x] **Step 4: Add provider-specific preflight validation, external-ID uniqueness, and permanent/transient error classification.
- [x] **Step 5: Add spend caps, dry-run receipts, and explicit confirmation to daily automation and Ads paths.
- [x] **Step 6: Run all publisher/automation tests; do not send any live post, ad, payment, or upload.

### Task 9: Security, retention, deployment, and benchmark completion

**Files:**
- Modify: `backend/main.py`
- Modify: `backend/app/auth.py`
- Modify: `backend/app/tenant.py`
- Modify: `backend/app/rate_limit.py`
- Modify: `docker-compose.prod.yml`
- Modify: `docs/DEPLOY.md`
- Modify: `docs/MIGRATIONS.md`
- Modify: `evaluation/video_analysis_benchmark.py`
- Create: `scripts/doctor.py`
- Test: `tests/test_security_boundaries.py`
- Test: `tests/test_video_analysis_benchmark.py`

- [x] **Step 1: Write failing tests for staging open-mode rejection, missing worker token, tenant-scoped transcript access, webhook signature requirement, and migration drift.
- [x] **Step 2: Run focused security/deployment tests and confirm baseline behavior.
- [x] **Step 3: Require JWT/tenant configuration on every non-local environment, require authenticated worker transport, and add retention/delete maintenance.
- [x] **Step 4: Add URL/path/redirect/pixel/decoder fuzz coverage and benchmark acceptance gates for CER/OCR/evidence/latency.
- [x] **Step 5: Add `scripts/doctor.py` and deployment runbook checks for backup, restore, migration head, worker readiness, and cleanup.
- [x] **Step 6: Run the complete backend suite, frontend tests/build, staging Node suite, syntax/schema checks, and benchmark checks.

### Task 10: Final integration and release evidence

**Files:**
- Modify: `README.md`
- Modify: `docs/VIDEO_ANALYSIS.md`
- Modify: `docs/RUNBOOK.md`
- Modify: `docs/RUNBOOK_social_publish.md`
- Modify: `.github/workflows/ci.yml`
- Modify: `.wolf/memory.md`

- [x] **Step 1: Add CI checks for contract compatibility, backend tests, frontend tests/build, dependency/security scans, and document the external worker syntax check as a staging release gate.
- [x] **Step 2: Run the full local verification matrix and capture exact counts/exit codes.
- [x] **Step 3: Inspect `git diff` and `git status` to ensure only intended files changed; preserve all unrelated user edits.
- [x] **Step 4: Run `scripts/doctor.py` in safe mode and record provider/worker readiness without exposing secrets.
- [x] **Step 5: Update the operator handoff with verified capabilities, known limits, and explicit unverified provider paths.
- [x] **Step 6: Do not merge, commit, push, deploy, or migrate production; present the branch/worktree state for user direction.

## Verification Matrix

- Backend: `C:\auto-post\venv\Scripts\python.exe -m pytest -q`
- Frontend: `cd C:\auto-post\frontend; bun test; bun run build`
- Worker: `node --test C:\social-video-reader-on-demand\tests\social_video_reader.test.mjs`
- Worker syntax: `node --check C:\social-video-reader-on-demand\scripts\social_video_reader.mjs`
- Contract: JSON Schema/Pydantic fixture validation and benchmark evaluator
- Safety: no live posting, ad spend, payment, public upload, private access, or production migration

## Known Gaps to Report, Not Hide

- Live provider success is never claimed unless a fresh, bounded, authorized probe returns evidence.
- A long-running visual call that exceeds its deadline is reported as timeout/partial, not completion.
- Provider billing is reported only from verified receipts; unmetered usage remains visibly unmetered.
- Existing dirty worktree files are user-owned until proven otherwise and are not reverted.
