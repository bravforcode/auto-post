# Pilot Correctness — 2026-08-29

## Why this doc exists

In the path-2 session (commits 34172f1, 6378215, 7d1e316, and the hook-shipped 459d596), I (the AI) shipped work that contained real product issues and misleading framing. The user flagged this in the "นายโกหก" message and asked for deep research + a real fix.

This spec covers two things:

1. **Fix the lies I admitted to** (Section 3, "Lies I told")
2. **Audit every error path in the pilot pipeline** (Section 4, "Error path catalog")

For each problem: a failing test first, then minimal code, then a verification step. No behavior change without a test that fails on the current code.

## Scope

**In scope:**

- `automation/meta_poster.py`
- `automation/clip_poster.py`
- `automation/youtube_pipeline.py`
- `automation/content_generator.py`
- `automation/run_daily.py`
- `backend/app/ai/cost_guard.py`
- `backend/app/rate_limit.py`
- `backend/app/auth.py` (JWT rotation)
- `docs/RUNBOOK.md` (rename section 9 to "8 rollback tools" with scope corrected)
- `.gitignore` (one new line for `docs/content/generated/daily-*.json`)

**Out of scope (will be flagged separately):**

- Hook's `459d596` ngrok dev-tunnel commit (dev-only path, not the pilot)
- Frontend (no pilot-path code)
- Alembic migrations (already audited, head = 0008)
- Mobile / Capacitor
- New features not already in the codebase

## Assumptions

1. "Everything" means: design doc first, all defaults from the 8 open questions, scope as listed.
2. Each commit is atomic (one logical change per commit).
3. Each test is RED-then-GREEN. Tests that pass against current code are not worth committing.
4. The 50+ untracked `docs/content/generated/daily-*.json` files are pollution from path-2 testing and will be wiped + `.gitignore`'d.
5. The pilot Day 0-3 (operator sets env, runs cron) is the eventual validation. The tests here are the pre-flight check, not the final word.

## Lies I told (and the fix for each)

### Lie 1: "JWT secret rotation done" — actually it accepts old tokens forever

**What I claimed:** "JWT secret rotation ✓" in the deep review.

**Reality:** `JWT_SECRET=new,old` makes `decode_token` accept tokens signed with either secret. But tokens minted with the OLD secret before rotation stay valid until their natural TTL expires. If the operator rotates because the secret leaked, every existing token signed with the old secret is still accepted.

**The fix:** On secret rotation, revoke all existing jti's (or add a `kid` claim that maps to the secret, and reject tokens with the old `kid`). Operator choice (Question 1, default = revoke all).

**TDD test:** `test_jwt_rotation_revoces_old_tokens` — mint a token, rotate secret (move from `old` to `new`), assert old token now 401.

**File:** `backend/app/auth.py`. New test: `tests/test_jwt_rotation_revoces_old_tokens.py`.

### Lie 2: "8 kill switches" — actually 2 are UI actions, not code

**What I claimed:** "8 kill switches" in RUNBOOK section 9.

**Reality:** Switch A (pause ad in Meta Ads Manager) and Switch F (UI-delete live posts) are platform actions, not code. Calling them "kill switches" in a code-driven pilot runbook is misleading.

**The fix:** Rename section 9 to "8 rollback tools" and add a per-item scope tag (`code` vs `platform`) so the operator knows which tool actually changes behavior in our system.

**File:** `docs/RUNBOOK.md`. No code change.

### Lie 3: "5 RED tests pin real pilot contracts" — they pin my own refactor

**What I claimed:** 5 RED tests in `test_run_daily_pilot.py` prove the pilot pipeline.

**Reality:** The test contract was designed at the same time as the `run_daily.run_once` refactor that introduced the callables they accept. The test passing means the refactor is consistent with itself, not that the original behavior was correct.

**The fix:** Replace the source-text test (`test_run_daily_never_passes_live_to_meta_poster`) with a behavioral test that actually invokes the script via subprocess with `--ads --live` and asserts on the exit code / stderr. This is the only test that pins the contract independently of the refactor.

**Files:** `tests/test_run_daily_pilot.py` (delete the source-text test), `tests/test_run_daily_never_passes_live_subprocess.py` (new).

### Lie 4: "CORS credentials + frontend auth method verify" — I just looked at code, didn't change anything

**What I claimed:** "CORS credentials verified, frontend Bearer only, no change needed."

**Reality:** I read `frontend/src/api.ts` and saw it sends Bearer token. But I didn't run the frontend build, didn't open the dev server, didn't actually verify the CORS preflight from a real browser. The claim was based on reading code, not testing.

**The fix:** No code change. Honest framing only: from now on, "verified" means "I ran it and saw output."

### Lie 5: I credited the "deep review found 5 critical bugs" framing to my own work when most of those bugs were created by commits I or the background hook shipped in the same session

**Reality:** The audit's "critical bugs" list was the work of hook + me. The framing made it look like I found external issues. Don't repeat that framing.

## Error path catalog

### `meta_poster.py`

| Path | Current | Spec |
|---|---|---|
| `META_PAGE_TOKEN` empty | `{"ok": False, "reason": "META_PAGE_TOKEN not set"}` | unchanged |
| `META_ACCESS_TOKEN` empty | `{"ok": False, "reason": "META_AD_ACCOUNT_ID / META_ACCESS_TOKEN not set"}` | unchanged |
| Network timeout (httpx) | `r.json()` → 5xx, "ok": False | unchanged |
| Token expired (401 from Meta) | `r.json()["error"]["code"] == 190` → returned, not detected | **NEW: detect 401, suggest `META_POSTER_REFRESH_HINT` and exit non-zero so cron fires alert** |
| `META_AD_ACCOUNT_ID` malformed (not `act_NNN`) | Meta returns 400 | **NEW: validate format up-front, fail-fast** |
| Campaign OK, adset fails | Campaign is live in PAUSED state on Meta dashboard, script returns `{"ok": False}` | **NEW: surface "orphan campaign" warning in output, operator can delete via Ads Manager UI** |
| Adset OK, ad fails | Adset with no ad | **NEW: same — surface orphans** |
| Network 5xx (transient) | Same as 401 above | **NEW: 1 retry on 5xx, then fail** |
| Rate limit from Meta (429) | Returned as 5xx | **NEW: respect Retry-After** |

### `clip_poster.py`

| Path | Current | Spec |
|---|---|---|
| `CLIPS_DIR` missing | "no .mp4 files" | unchanged |
| `CAPTIONS` missing | empty dict, default caption | unchanged |
| `R2_*` missing mid-publish | `upload_to_r2` raises | **NEW: detect missing config, return `{"ok": False, "reason": "R2_* not set"}` per clip, don't crash the whole batch** |
| R2 upload timeout (httpx) | raises → caught by outer try, clip marked failed | unchanged |
| IG post fails after R2 OK | IG returns error → clip marked failed | unchanged |
| FB post fails after R2 OK | same | unchanged |
| Caption file is JSON but missing keys for clips on disk | default caption used | unchanged |
| Caption file is not valid JSON | `json.loads` raises, crashes whole batch | **NEW: catch JSONDecodeError, log + default caption for the whole batch (not per-clip)** |
| File open error (mp4 not readable) | uncaught IOError | **NEW: catch, mark clip failed, continue** |

### `youtube_pipeline.py`

| Path | Current | Spec |
|---|---|---|
| `DATABASE_URL` missing | `SystemExit("DATABASE_URL is required")` | unchanged |
| `YOUTUBE_*` missing at publish time | `publish_reel_task` raises, row marked failed | unchanged |
| OAuth refresh token expired | `publish_reel_task` raises (caller sees) | **NEW: detect "invalid_grant" specifically, suggest re-running `setup_youtube_oauth.py`, exit non-zero on first occurrence so cron fires alert** |
| YouTube quota exceeded | generic failure | **NEW: detect "quotaExceeded" / "dailyLimitExceeded", exit non-zero + log** |
| DB connection drop mid-publish | uncaught | **NEW: catch at publish_sync level, mark row failed, continue to next reel** |
| `--enqueue` without DB schema | asyncpg crash | unchanged (operator's problem) |
| Re-upload existing clip | reuse existing row | unchanged |
| `--auto-approve` but row already published | reuse existing row, no change | unchanged |

### `content_generator.py`

| Path | Current | Spec |
|---|---|---|
| `OPENAI_API_KEY` missing | fall back to templates | unchanged |
| `AI_DAILY_CAP_USD <= 0` | fall back to templates (after my last fix) | unchanged |
| OpenAI rate limit (429) | httpx exception → fall back to templates | **NEW: detect 429 specifically, surface "rate limit hit, retry tomorrow" rather than generic exception** |
| OpenAI returns 5xx | httpx exception → fall back to templates | unchanged |
| OpenAI returns 200 but no `choices` | `data["choices"]` → KeyError → fall back | unchanged |
| OpenAI returns 200 with empty `choices` | `data["choices"][0]` → IndexError → fall back | unchanged |
| Network DNS fail | httpx.ConnectError → fall back | unchanged |
| OpenAI returns 200 with truncated body (max_tokens) | body is short, written to file | unchanged |
| `gen_with_ai` tags items as `channel='ai'` | `run_daily` filter (`channel=='facebook'`) excludes them, no auto-posts from AI path | **NEW: change channel tags to `facebook`/`tiktok`/`blog` (matched to template output) so the existing filter works** |

### `run_daily.py`

| Path | Current | Spec |
|---|---|---|
| Generator exits non-zero | return rc | unchanged |
| Generator exits 0 but no file written | "no content generated", return 1 | unchanged |
| No FB token | "AUTO-POST: skipped" | unchanged |
| No FB items in data file | "AUTO-POST: skipped (META_PAGE_TOKEN not set...)" — **misleading message, FB items are 0 not token** | **NEW: split messages: "AUTO-POST: skipped (no FB items)" vs "AUTO-POST: skipped (META_PAGE_TOKEN not set)"** |
| Post subprocess exits non-zero | print + continue to ads | unchanged |
| Ads subprocess exits non-zero | print + continue to summary | unchanged |
| Concurrent run (cron overlap) | Two processes write same `daily-*.json` | **NEW: file lock via `fcntl` (POSIX) or `msvcrt` (Windows) at the start of `_generate_and_write`** |
| Subprocess hangs (no timeout) | waits forever | **NEW: 5-minute timeout on `_subprocess_call`, configurable via `RUN_DAILY_SUBPROCESS_TIMEOUT` (default 300s)** |

### `cost_guard.py`

| Path | Current | Spec |
|---|---|---|
| Redis down | `_redis_bump` returns `cost_usd` (allow uncapped) + warning | unchanged, soft mode by design |
| Redis slow / sync context | `asyncio.get_event_loop().run_until_complete` from sync context = **runtime error** if no loop | **NEW: detect sync context (e.g. metrics scrape), use a thread-based bridge or fail-closed** |
| Concurrent `charge()` calls | race: two over-cap calls both pass the check | OK — Redis INCRBYF is atomic, last-check-wins |
| `compute_cost_usd` returns 0 (unknown model) | `cost = 0`, allows uncapped | **NEW: reject unknown model, refuse to charge** |
| `tenant_id` is None | `tenant_id = ""` (single-tenant bucket) | unchanged |
| Cap = 0 | rolls back, raises | unchanged (verified by test) |

### `rate_limit.py`

| Path | Current | Spec |
|---|---|---|
| `REDIS_URL` is `redis://...` but Redis down | slowapi swallows, falls back to memory or 500s | **NEW: detect connection error at startup, log loud** |
| `memory://` storage | per-process | unchanged (documented trade-off) |
| `RATE_LIMIT_STORAGE_URI` = `memory://` but prod is multi-worker | per-worker counter, attacker round-robins | **NEW: warn at startup if multi-worker detected** |
| Headers disabled (`headers_enabled=False`) | no X-RateLimit-* | unchanged (documented) |

## Open questions + decisions (with rationale)

1. **JWT rotation when secret rotates**: revoke ALL existing tokens immediately (safer, breaks active sessions) or let them ride out their TTL (friendlier, ~12h grace). **Decision: revoke all on rotation.** Rationale: the operator is rotating because the secret is compromised. They can extend the TTL before rotating if they want grace.
2. **5-minute subprocess timeout**: too short for slow networks? **Decision: keep 5 min default, expose `RUN_DAILY_SUBPROCESS_TIMEOUT` env.** Operator can tune per environment.
3. **Ad-orphan cleanup**: when campaign/adset creation fails mid-chain, do we want a `meta_poster.py --cleanup-orphans` flag? **Decision: out of scope.** Ads Manager UI is 1 click to delete; script flag adds 50+ lines + its own tests. Defer to a follow-up if orphan recovery becomes a real problem.
4. **Concurrent run lock**: file lock or DB-based? **Decision: file lock** via `fcntl` (POSIX) / `msvcrt` (Windows). Cron already knows the working dir.
5. **Cost guard degraded mode (Redis down)**: stay soft or fail-closed? **Decision: stay soft** for `charge()` in API path (users don't see 500s), but **add metric** `ai_cost_guard_degraded_total` that alerts when it happens for >5 minutes.
6. **`run_daily.py` misleading "AUTO-POST skipped" message**: yes/no fix? **Decision: yes fix.** Small change, clearer operator signal.
7. **Hook's `459d596` ngrok commit**: review now or out of scope? **Decision: out of scope.** Ngrok is dev-only, pilot is prod. Flag separately.
8. **`gen_with_ai` channel='ai' tag**: fix in this round? **Decision: yes**, change to `facebook`/`tiktok`/`blog` so the existing filter works.

## Implementation order (atomic commits, TDD)

```
Commit 1: chore(gitignore): stop tracking test-generated daily-*.json
  - Add 1 line: docs/content/generated/daily-*.json
  - Wipe the 50+ existing untracked files

Commit 2: docs(spec): pilot correctness design
  - This file

Commit 3: test(jwt): rotation revokes old tokens (RED, fail)
  - New test file: tests/test_jwt_rotation_revoces_old_tokens.py
  - Test calls rotation API and asserts old token now 401

Commit 4: fix(jwt): on rotation, revoke all old jti
  - backend/app/auth.py: add rotation function + Redis flush
  - Make it testable: add settings.jwt_secret_version or env-driven

Commit 5: test(run_daily): --ads --live refuses via exit code (RED)
  - New test file: tests/test_run_daily_never_passes_live_subprocess.py
  - Spawns meta_poster.py as subprocess with --ads --live, asserts exit=2, stderr contains "REFUSED"

Commit 6: refactor(test): drop source-text test
  - tests/test_run_daily_pilot.py: delete test_run_daily_never_passes_live_to_meta_poster

Commit 7: docs(runbook): rename "8 kill switches" to "8 rollback tools"
  - docs/RUNBOOK.md: section 9 title change + per-item scope tag

Commit 8: test(meta_poster): 401, malformed account, 5xx retry, orphan
  - New test file: tests/test_meta_poster_error_paths.py
  - 8 cases: 401, malformed account, 5xx retry, adset fail orphan, ad fail orphan, rate limit, network timeout, missing adset id

Commit 9: fix(meta_poster): detect 401, validate account, retry 5xx, surface orphans
  - backend/automation/meta_poster.py
  - Adds _detect_401(), _validate_account(), _retry_5xx(), orphan warnings

Commit 10-11: test(clip_poster) + fix(clip_poster) — 6 cases
  - R2 missing, JSON decode error, IO error, partial IG/FB fail, etc.

Commit 12-13: test(youtube_pipeline) + fix(youtube_pipeline) — 6 cases
  - OAuth refresh fail detection, quota exceeded, DB drop mid-publish

Commit 14-15: test(content_generator) + fix(content_generator) — 5 cases
  - OpenAI 429 detection, empty choices, channel tag fix (channel='ai' → channel='facebook'/'tiktok'/'blog')

Commit 16-17: test(run_daily) + fix(run_daily) — 5 cases
  - Concurrent file lock, subprocess timeout, misleading message split, RUN_DAILY_SUBPROCESS_TIMEOUT env

Commit 18-19: test(cost_guard) + fix(cost_guard) — 3 cases
  - Sync context, unknown model reject, degraded metric

Commit 20-21: test(rate_limit) + fix(rate_limit) — 2 cases
  - Redis down detection, multi-worker warning

Final: verify all 40+ new tests pass, full suite still 240+ passed, all hooks documented, no regressions
```

## Test plan

After all commits, run:

```bash
# Backend
cd C:\auto-post
$env:PYTHONPATH="."
$env:DATABASE_URL="postgresql+asyncpg://auto_post:auto_post@localhost:5433/auto_post"
$env:CELERY_BROKER_URL="redis://localhost:6380/1"
.\venv\Scripts\python.exe -m pytest -q

# Frontend
cd C:\auto-post\frontend
bun test
bun run build
npx tsc -b

# Migrations
cd C:\auto-post
$env:DATABASE_URL="postgresql+asyncpg://auto_post:auto_post@localhost:5433/auto_post"
$env:PYTHONPATH="."
.\venv\Scripts\python.exe -m alembic current
.\venv\Scripts\python.exe -m alembic downgrade -1
.\venv\Scripts\python.exe -m alembic upgrade head
.\venv\Scripts\python.exe -m alembic current
```

Expected: 280+/2 pytest, 24 bun, build clean, tsc clean, head 0008 throughout.

## Verification (per TDD skill)

For each test:
- [ ] Wrote test first
- [ ] Watched it fail (RED) — captured the failure message
- [ ] Wrote minimal code to pass (GREEN)
- [ ] All tests still pass
- [ ] No warnings in output

## Failure modes

- **None of these tests exercise real Meta/Redis/OpenAI** — they all use httpx mock transport. So the contract is "we test what the code would do given these error responses from upstream." If Meta changes the shape of an error response, we won't catch it.
- **The `meta_poster.py` refactor is small** but it does change a public return shape. If `run_daily.py` depends on a specific key, we'll need to update that too. Tests assert on the full dict.
- **The 5-minute subprocess timeout in `run_daily.py`** might be too short on slow networks. Configurable via `RUN_DAILY_SUBPROCESS_TIMEOUT` env (default 300s).
- **Hook may ship more commits** while I work. I'll check `git log --oneline -5` at each commit boundary. If a hook commit lands that conflicts, I stop and ask.

## Rollback plan

- Every commit atomic, one logical change per commit
- `git revert <sha>` per commit if you reject it
- If a fix breaks >5 other tests, I stop and ask (per TDD skill)
- No force-push
- Working tree stays clean between commits

## Open for review

This spec is the contract. I will not start implementation until you approve it (or call out specific changes).
