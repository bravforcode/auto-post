# Contributing

## Commits

Conventional commits, matching the existing log style:

```
feat: add reels youtube_video_id column
fix: handle naive scheduled_at as UTC
docs: update migrations table for 0003/0004
chore: bump meta graph to v23.0
test: cover vector dedup exclude_id
```

Scope prefix optional when obvious (`frontend:`/`backend:` seen in history).

## Pull requests

1. Branch off `main`.
2. CI must pass — PRs are merged only with green CI
   ([workflow](https://github.com/bravforcode/auto-post/actions/workflows/ci.yml)).
3. Keep diffs surgical; every changed line should trace to the PR's purpose.

## Tests are mandatory

Both suites must pass before any PR:

```powershell
.\venv\Scripts\python.exe -m pytest -q        # backend (114 tests)
cd frontend; bun test                          # frontend suite
cd frontend; bun run build                     # tsc via build
```

Write micro-tests for behavior changes. Evidence before assertions: paste the
passing output, don't claim it.

## House rule: no fabricated evidence

Never report a test/build/verification result you did not run in this session.
If a command fails, say so and show the failure. A green claim without output
is treated as a bug.

## Windows notes

- **Env vars don't persist between pwsh invocations.** Set `DATABASE_URL`,
  `CELERY_BROKER_URL`, etc. inline in every command (or in `.env` where the
  tooling reads it).
- **Thai output:** set `$env:PYTHONIOENCODING = "utf-8"` before running
  automation scripts that print Thai content, or console output will mojibake.
- Ports 5432/6379 belong to other stacks here — always use
  `POSTGRES_HOST_PORT=5433 REDIS_HOST_PORT=6380` for docker compose.
