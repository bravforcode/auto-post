# Auto-Post Production Readiness Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Harden and document the controlled Compose/Caddy YouTube private-pilot path so every safe local release gate is deterministic, testable, and honest about the remaining external approval gates.

**Architecture:** Keep the existing FastAPI/Celery/PostgreSQL/Redis design. Make the controlled Linux Compose deployment the documented pilot path, tighten the HTTP smoke gate and worker readiness contract, protect operational endpoints, make backups atomic and observable, and add CI/static checks that prevent accidental deployment drift. Live provider calls, real-host deployment, spending, commit, and push remain explicit human approval gates.

**Tech Stack:** Python 3.12, FastAPI, httpx, pytest, Celery, PostgreSQL/Alembic, Docker Compose/Caddy, GitHub Actions, Bun/Vite frontend.

## Global Constraints

- Preserve all user-owned changes copied from the dirty source snapshot; do not edit the original `C:\auto-post` worktree.
- Never read, copy, print, or modify `.env` or secret files.
- No live provider call, paid action, deployment, commit, push, or merge without explicit approval.
- Production/staging behavior must fail closed when required auth, transport, tenant, or backup configuration is absent.
- Every behavior change follows RED → GREEN → REFACTOR with a focused regression test.
- Use existing dependencies; do not add a package for YAML parsing, hashing, cleanup, or HTTP behavior already covered by the standard library.
- No public smoke check may pass on status code alone when the required response header/body is absent.

---

### Task 1: Establish the release and deployment contract

**Files:**
- Create: `tests/test_release_contract.py`
- Modify: `.github/workflows/ci.yml`
- Modify: `.github/workflows/deploy.yml`
- Modify: `.github/workflows/daily-pipeline.yml`
- Modify: `.github/workflows/multi-batch.yml`
- Modify: `docs/DEPLOY.md`
- Modify: `docs/RUNBOOK_YOUTUBE_PRIVATE_PILOT.md`
- Modify: `README.md`

**Interfaces:**
- CI remains runnable on push and pull request and becomes callable by deployment workflows through `workflow_call`.
- Deployment is manually/environment-approved and never triggered by an unreviewed push to `master`.
- Pilot automation targets the documented Compose/Caddy route or is explicitly marked disabled/legacy; it must not silently target the stale Fly hostname.

- [x] **Step 1: Write failing static contract tests.**

  Add tests that read workflow/document text and assert:

  ```python
  def test_ci_is_a_reusable_workflow():
      text = Path(".github/workflows/ci.yml").read_text()
      assert "workflow_call:" in text

  def test_deploy_requires_manual_production_gate():
      text = Path(".github/workflows/deploy.yml").read_text()
      assert "workflow_dispatch:" in text
      assert "environment: production" in text
      assert "uses: ./.github/workflows/ci.yml" in text
      assert "pass-through:" not in text

  def test_pilot_docs_identify_compose_as_canonical():
      text = Path("docs/DEPLOY.md").read_text()
      assert "docker-compose.prod.yml" in text
      assert "private" in text.lower()
  ```

- [x] **Step 2: Run the focused tests and verify the expected RED failures.**

  Run:

  ```powershell
  C:\auto-post\venv\Scripts\python.exe -m pytest -q tests/test_release_contract.py
  ```

  Expected: failure because CI lacks `workflow_call`, the deploy contract is not manual-gated, and the docs do not state the complete canonical boundary.

- [x] **Step 3: Implement the smallest workflow/document correction.**

  Add `workflow_call` to CI without removing push/PR triggers. Remove unsupported reusable-workflow inputs. Make deploy manual and protected by the `production` environment. Add a clear note that the controlled Compose/Caddy YouTube private pilot is canonical; keep any Fly files explicitly legacy/manual until separately verified. Align pilot workflow host/configuration references with the chosen route rather than minting an approver token for an unverified hostname.

- [x] **Step 4: Run the focused tests and workflow text checks.**

  Run:

  ```powershell
  C:\auto-post\venv\Scripts\python.exe -m pytest -q tests/test_release_contract.py
  git diff --check
  ```

  Expected: all focused tests pass and diff check exits 0. Since `actionlint` is not installed locally, record GitHub’s workflow validator as a later external gate.

- [ ] **Step 5: Commit.**

  Do not commit in this session without explicit approval. Leave the isolated task diff reviewable for the controller.

### Task 2: Make `verify_pilot.py` a strict, non-false-positive gate

**Files:**
- Create: `tests/test_verify_pilot_contract.py`
- Modify: `scripts/verify_pilot.py`
- Modify: `tests/test_verify_pilot.py`
- Modify: `docs/DEPLOY.md`
- Modify: `docs/RUNBOOK_YOUTUBE_PRIVATE_PILOT.md`

**Interfaces:**
- `VERIFY_PILOT_CORS_ORIGIN` supplies the configured origin; default remains the local documented origin only for development.
- `VERIFY_PILOT_SITE` supplies a dedicated disposable verification site/tenant namespace and is used by all write payloads.
- P7 passes only when the response status is an accepted preflight status and `Access-Control-Allow-Origin` exactly matches the requested configured origin.
- P4–P6 require their expected response status and a non-empty identifier/body field where the API contract returns one.

- [x] **Step 1: Write failing tests for exact CORS and namespace behavior.**

  Add tests covering: `200` without ACAO fails; `204` without ACAO fails; exact configured ACAO passes; a different ACAO fails; write payloads use `VERIFY_PILOT_SITE`.

- [x] **Step 2: Run the focused tests and verify RED.**

  Run:

  ```powershell
  C:\auto-post\venv\Scripts\python.exe -m pytest -q tests/test_verify_pilot.py tests/test_verify_pilot_contract.py
  ```

  Expected: the current status-only CORS behavior fails at least one test.

- [x] **Step 3: Implement exact preflight validation and isolated write namespace.**

  Read origin/site settings once at startup, use them in the OPTIONS request and payloads, and include the expected/received origin in the failure detail without printing tokens. Keep strict mode requiring `VERIFY_PILOT_TOKEN`; do not add an auth bypass.

- [x] **Step 4: Run focused tests and a no-network import check.**

  Run:

  ```powershell
  C:\auto-post\venv\Scripts\python.exe -m pytest -q tests/test_verify_pilot.py tests/test_verify_pilot_contract.py
  C:\auto-post\venv\Scripts\python.exe -m py_compile scripts/verify_pilot.py
  ```

- [x] **Step 5: Document operational cleanup.**

  State that the verification token must be short-lived and the target must be a disposable staging tenant/database; the script must not be pointed at production data because its write pillars intentionally create records.

- [ ] **Step 6: Commit.**

  Do not commit without explicit approval.

### Task 3: Align analysis-worker readiness authentication

**Files:**
- Create: `tests/test_worker_readiness_contract.py`
- Modify: `backend/video_analysis/runtime_probe.py`
- Modify: `docs/DEPLOY.md`
- Modify: `docs/RUNBOOK_YOUTUBE_PRIVATE_PILOT.md`

**Interfaces:**
- `check_worker_readiness()` sends `x-worker-token` when the configured worker token exists, matching `worker_client.py` and `health_monitor.py`.
- No token value is returned in readiness snapshots or error messages.
- Development without a worker remains skipped; staging/production still fails closed through existing transport/token validation.

- [x] **Step 1: Write failing async tests.**

  Add a test that patches the settings and `httpx.AsyncClient`, captures the request headers, and asserts the token is present for a configured HTTPS staging worker. Add a second test asserting a missing token remains a failed configuration state rather than making an unauthenticated request.

- [x] **Step 2: Run the focused tests and verify RED.**

  Run:

  ```powershell
  C:\auto-post\venv\Scripts\python.exe -m pytest -q tests/test_worker_readiness_contract.py
  ```

  Expected: the header assertion fails against the current `client.get()` call without headers.

- [x] **Step 3: Implement the header-only correction.**

  Build a local headers mapping from the already-loaded settings token and pass it to the health request. Keep response-body handling bounded and secret-free.

- [x] **Step 4: Run focused and relevant video-analysis tests.**

  Run:

  ```powershell
  C:\auto-post\venv\Scripts\python.exe -m pytest -q tests/test_worker_readiness_contract.py tests/test_video_analysis*.py
  ```

- [x] **Step 5: Document whether worker `/healthz` is authenticated.**

  Make the control-plane and external-worker contract explicit, including invalid-token and timeout behavior.

- [ ] **Step 6: Commit.**

  Do not commit without explicit approval.

### Task 4: Reduce public operational exposure and improve monitor coverage

**Files:**
- Create: `tests/test_operations_contract.py`
- Modify: `Caddyfile`
- Modify: `backend/Dockerfile`
- Modify: `Dockerfile`
- Modify: `scripts/health_monitor.py`
- Modify: `docker-compose.prod.yml`
- Modify: `docs/DEPLOY.md`
- Modify: `docs/RUNBOOK_YOUTUBE_PRIVATE_PILOT.md`

**Interfaces:**
- Public Caddy routing exposes frontend/API health only; `/metrics` is internal-only unless an explicit protected route is configured.
- Uvicorn does not trust arbitrary forwarded headers from every network source.
- Health monitor checks readiness rather than only process liveness and keeps transition alerts bounded.

- [x] **Step 1: Write failing static/runtime tests.**

  Assert Caddy no longer routes `/metrics` through its public API matcher. Assert both Dockerfiles do not contain `--forwarded-allow-ips=*`. Patch monitor URL opening and assert its API check calls the configured readiness endpoint and rejects a non-200 response.

- [x] **Step 2: Run tests and verify RED.**

  Run:

  ```powershell
  C:\auto-post\venv\Scripts\python.exe -m pytest -q tests/test_operations_contract.py
  ```

- [x] **Step 3: Implement minimal hardening.**

  Remove public metrics routing, use the least-trust proxy setting compatible with the current Compose topology, and change monitor API target to `/readyz` through an explicit `API_READY_URL` default. Add conservative Caddy security headers without introducing a CSP that can break the existing frontend.

- [x] **Step 4: Run focused tests and static checks.**

  Run:

  ```powershell
  C:\auto-post\venv\Scripts\python.exe -m pytest -q tests/test_operations_contract.py
  C:\auto-post\venv\Scripts\python.exe -m compileall -q scripts backend
  git diff --check
  ```

- [x] **Step 5: Document internal metrics scraping and trusted proxy boundary.**

  Include the network location required for Prometheus/internal checks and state that public Caddy clients must not reach `/metrics`.

- [ ] **Step 6: Commit.**

  Do not commit without explicit approval.

### Task 5: Make backups atomic, checksummed, and failure-visible

**Files:**
- Create: `tests/test_backup_restore_contract.py`
- Modify: `scripts/backup_postgres.py`
- Modify: `scripts/backup_loop.sh`
- Modify: `scripts/restore_drill.py`
- Modify: `docker-compose.prod.yml`
- Modify: `docs/RUNBOOK_YOUTUBE_PRIVATE_PILOT.md`
- Modify: `docs/DEPLOY.md`

**Interfaces:**
- `backup()` writes to a temporary archive, atomically publishes the final `.dump`, and writes a sidecar SHA-256 file.
- A failed dump leaves no final archive and exits non-zero.
- The loop does not swallow backup failures; Compose restart/alert behavior is documented.
- Restore validation verifies the sidecar checksum when present before listing/applying the archive.

- [x] **Step 1: Write failing unit tests.**

  Test with a fake `pg_dump` executable: successful backup creates a non-empty final archive and checksum; a failing dump leaves no final archive; checksum mismatch causes restore validation to fail before `pg_restore`.

- [x] **Step 2: Run tests and verify RED.**

  Run:

  ```powershell
  C:\auto-post\venv\Scripts\python.exe -m pytest -q tests/test_backup_restore_contract.py
  ```

- [x] **Step 3: Implement atomic publication and checksum.**

  Use `tempfile` in the backup directory, `os.replace`, and `hashlib.sha256`; never include database passwords or command environment values in output. Preserve existing retention semantics.

- [x] **Step 4: Remove swallowed failure and add restore verification.**

  Remove `|| true` from `backup_loop.sh`. Add checksum verification to `restore_drill.py` while retaining the explicit `--database` requirement and current Alembic `0018` default.

- [x] **Step 5: Run focused tests and compile checks.**

  Run:

  ```powershell
  C:\auto-post\venv\Scripts\python.exe -m pytest -q tests/test_backup_restore_contract.py
  C:\auto-post\venv\Scripts\python.exe -m py_compile scripts/backup_postgres.py scripts/restore_drill.py
  ```

- [x] **Step 6: Update runbook from `0009` to `0018` and document offsite/encryption as external gates.**

- [ ] **Step 7: Commit.**

  Do not commit without explicit approval.

### Task 6: Add release reproducibility and CI safety checks

**Files:**
- Create: `tests/test_release_reproducibility_contract.py`
- Create: `scripts/verify_release_compose.py`
- Modify: `requirements.txt` or add `requirements.lock` only if an existing project convention supports it
- Modify: `frontend/package.json` only if a missing script is proven
- Modify: `backend/Dockerfile`
- Modify: `docker-compose.prod.yml`
- Modify: `.github/workflows/ci.yml`
- Modify: `docs/DEPLOY.md`

**Interfaces:**
- Do not silently introduce a second dependency manager. Use existing Bun lockfile and Python requirements conventions.
- CI records the migration head and runs a production-like configuration validation without secrets.
- Mutable base-image `latest` references are removed where a safe version/digest is already known; unknown digests remain an explicit release gate rather than an invented hash.

- [x] **Step 1: Inspect current lock/config conventions and write only applicable failing tests.**

  Tests must detect `ghcr.io/astral-sh/uv:latest`, missing Compose config validation, and missing production workflow contract. Do not add a test for a dependency lock format that the repository does not use.

- [x] **Step 2: Run focused tests and verify RED.**

  Run:

  ```powershell
  C:\auto-post\venv\Scripts\python.exe -m pytest -q tests/test_release_reproducibility_contract.py
  ```

- [x] **Step 3: Implement minimal reproducibility changes.**

  Pin the uv image to the repository’s supported version or digest, add CI checks for Compose config rendering with placeholder non-secret environment values, and record that Trivy/Syft/Cosign/actionlint must run in CI or an approved runner because they are unavailable locally.

- [x] **Step 4: Run focused checks.**

  Run:

  ```powershell
  C:\auto-post\venv\Scripts\python.exe -m pytest -q tests/test_release_reproducibility_contract.py
  docker compose -f docker-compose.prod.yml config --quiet
  ```

  If Docker daemon is unavailable, record the exact failure and do not claim Compose validation passed.

- [x] **Step 5: Document image digest, SBOM, scanner, and signing as release evidence.**

- [ ] **Step 6: Commit.**

  Do not commit without explicit approval.

### Task 7: Integrate, review, and verify the isolated implementation

**Files:**
- Modify: only files changed by Tasks 1–6
- Modify: `.wolf/memory.md` with one action line and final session summary

- [x] **Step 1: Run spec-compliance review per task.**

  Review each task against its exact interfaces, tests, and scope. Any missed requirement returns to the same implementer before the next task.

- [x] **Step 2: Run code-quality/security review per task.**

  Check correctness, auth/authz, secret leakage, tenant boundaries, failure handling, performance, maintainability, and documentation. Fix P0/P1 findings before proceeding.

- [x] **Step 3: Run the complete local verification set from the isolated worktree.**

  ```powershell
  C:\auto-post\venv\Scripts\python.exe -m pytest -q
  C:\auto-post\venv\Scripts\python.exe -m compileall -q scripts backend automation evaluation
  bun test
  bun run build
  git diff --check
  git status --short
  ```

- [x] **Step 4: Run final release review.**

  Confirm no `.env`/secret files entered the worktree, no live provider or deployment command ran, and every remaining external gate is listed with an owner and required evidence.

- [x] **Step 5: Save evidence and hand off.**

  Store exact commands, exit codes, test counts, worktree path, unresolved external gates, and the fact that no commit/push/deploy occurred. Use the finishing-branch workflow only after fresh verification and explicit user choice among keep, merge, PR, or discard.

## Self-Review Checklist

- [x] Every behavior-changing production edit has a test that was observed failing first.
- [x] Every task has a focused test command and an independent review checkpoint.
- [x] No task assumes a real provider, real staging host, secret, payment, or deployment exists locally.
- [x] `0018_video_analysis_tenant_idempotency` is the documented migration head everywhere.
- [x] `verify_pilot.py` cannot pass CORS on status code alone.
- [x] Worker readiness uses the same authentication contract as worker calls.
- [x] Public Caddy routing does not expose metrics.
- [x] Backup failures remain visible and archive integrity is verifiable.
- [x] CI/deploy topology cannot silently publish from an unreviewed branch.
- [x] Final claims will use only fresh command output from the isolated worktree.

## Execution ledger (2026-09-18)

Tasks 1–6 were implemented in the isolated worktree with focused RED/GREEN
tests, then reviewed with the full backend/frontend and static verification
commands. Task 7 local verification is complete: backend `836 passed, 6
skipped, 1 warning`, frontend `27 passed`, production build, sanitized
Compose graph, Caddy config, CI-scoped mypy, compileall, `pip check`, Bun
audit, immutable-pin verification, and content-level diff-check all passed.
The repository-wide Ruff command remains an existing 201-error baseline and is
not a CI gate; the changed policy file passes targeted Ruff. The checkboxes for
commit steps remain intentionally open because commit, merge, push, deployment,
live provider calls, and paid actions were not authorized. The external release
gates and their owners are recorded in `docs/DEPLOY.md`.

The release-evidence workflow was added and validated locally: release contract
tests, immutable pin verification, and pinned actionlint passed; backend,
frontend, and backup images built; a staging-like migration reached head
`0018_video_analysis_tenant_idempotency`; and the backup checksum/restore drill
passed. An earlier Docker Desktop proxy/engine failure interrupted the first
attempt, but the later retry produced zero HIGH/CRITICAL Trivy findings and
completed disposable Compose cleanup. The CI workflow remains the required
external scanner/SBOM/signing gate because it has not yet run on GitHub.

The later Docker retry closed that local gap: rebuilt backend, frontend, and
backup images all passed the pinned Trivy HIGH/CRITICAL gate with zero findings;
the rebuilt backend passed container health, exact HTTPS CORS preflight, and
protected-route 401 smoke; and the disposable Compose project, database, named
Trivy cache, and generated evidence were removed successfully. The remaining
release gates are external by design: an actual GitHub run, real staging
worker/HTTPS, offsite immutable backup, host rollback, and approved provider
canary.

The publish path was then tightened so approved semver runs archive and push the
exact image bytes that passed the scan; it no longer rebuilds mutable package
layers between scan and signing. The focused release tests and pinned
actionlint pass after this change.

The final publish-provenance review found one additional safety gap and closed
it: semver/manual publish mode now requires a source commit contained in
`master`, a release tag resolving to that exact commit, and the protected
GitHub `release` environment. The RED regression was observed first; the
release contract suite is green at `12 passed`, and pinned actionlint remains
green after the guard.

The canonical Compose path now consumes the exact immutable backend, frontend,
and backup image refs emitted by CI; it has no production `build:` path. A
dependency-free checker rejects tag-only refs, CI renders the graph with
placeholder digests, and the backup image runs as non-root with a writable
volume without `gosu`. This removes host rebuild drift while preserving the
release artifact as the deployment unit.

Read-only GitHub audit on 2026-09-18 confirms the external gate is not yet
executed: origin has only `master` at `8c1dfa7d4bba3c14ff3fb61260c84621f8884886`,
no remote `codex/production-readiness` branch, and no registered
`release-evidence.yml` workflow. The latest visible master CI runs are failures;
GitHub reports their logs unavailable. No push or workflow trigger was made.

The read-only repository-settings audit also found no configured GitHub
environments, Actions SHA-pinning enforcement is disabled, and private-repo
branch-protection/ruleset APIs return the GitHub Free-plan 403. The workflow
still pins its own action refs and fails closed on source/tag provenance, but
the `release` environment reviewers and repository governance must be set by
an operator/account with the required GitHub plan before publish is enabled.
