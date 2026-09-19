"""Regression: pg_dump + restore roundtrip preserves row counts.

We use the live PG container (POSTGRES_HOST_PORT=5433) and the
'autopost' database. The fixture:
  1. Snapshots the current row count of every business table.
  2. Runs scripts/backup_pg.cmd (via subprocess).
  3. Creates a fresh database, restores from the dump.
  4. Asserts the new database has the same row counts.

The test is skipped if PG is not reachable (CI without a container)
or if pg_dump isn't on PATH.
"""
import asyncio
import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import asyncpg
import pytest

PG_ADMIN = "postgresql://auto_post:auto_post@localhost:5433/postgres"
PG_DSN = "postgresql://auto_post:auto_post@localhost:5433/auto_post"

BACKUP_SCRIPT = Path(__file__).parent.parent / "scripts" / "backup_pg.cmd"


def _pg_reachable() -> bool:
    try:
        # short timeout so a missing container fails fast
        import socket
        s = socket.create_connection(("localhost", 5433), timeout=0.5)
        s.close()
        return True
    except OSError:
        return False


PG_ONLY = pytest.mark.skipif(
    not _pg_reachable(),
    reason="PostgreSQL on localhost:5433 not reachable; skipping DR backup test",
)


async def _count_rows(tables: list[str]) -> dict[str, int]:
    """Return {table: rowcount} for every business table in the source DB."""
    conn = await asyncpg.connect(PG_DSN)
    try:
        out = {}
        for t in tables:
            row = await conn.fetchrow(f'SELECT count(*) AS n FROM public."{t}"')
            out[t] = row["n"]
        return out
    finally:
        await conn.close()


async def _drop_test_db(name: str):
    admin = await asyncpg.connect(PG_ADMIN)
    try:
        await admin.execute(
            f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            f"WHERE datname = '{name}' AND pid <> pg_backend_pid()"
        )
        await admin.execute(f'DROP DATABASE IF EXISTS "{name}"')
    finally:
        await admin.close()


@PG_ONLY
def test_backup_roundtrip_preserves_row_counts():
    """pg_dump the autopost DB, restore into a fresh DB, compare counts.

    Skipped if pg_dump is not on PATH (the typical Windows dev box
    has only the psqlODBC driver; pg_dump ships with the full
    PostgreSQL server install). On Linux CI runners pg_dump is
    always available via apt postgresql-client.
    """
    if not BACKUP_SCRIPT.exists():
        pytest.skip(f"backup script not found: {BACKUP_SCRIPT}")
    if shutil.which("pg_dump") is None:
        pytest.skip("pg_dump not on PATH; install postgresql-client to enable")

    asyncio.run(_check_roundtrip())


def test_restore_drill_defaults_to_current_migration_head(monkeypatch, tmp_path, capsys):
    """The default restore expectation tracks the current Alembic head."""
    from scripts import restore_drill

    backup = tmp_path / "backup.dump"
    backup.touch()
    counts = tmp_path / "counts.json"
    counts.write_text(json.dumps({"pilot_uploads": 0}), encoding="utf-8")
    calls = []

    def fake_run(command, *, env):
        calls.append(command)
        if "SELECT version_num FROM alembic_version" in command:
            return "0018_video_analysis_tenant_idempotency"
        if "SELECT count(*) FROM public.\"pilot_uploads\"" in command:
            return "0"
        return ""

    monkeypatch.setattr(restore_drill, "_run", fake_run)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "restore_drill.py",
            str(backup),
            "--apply",
            "--database",
            "dr_test_disposable",
            "--expected-counts",
            str(counts),
        ],
    )

    restore_drill.main()

    assert "schema=0018_video_analysis_tenant_idempotency" in capsys.readouterr().out


async def _check_roundtrip():
    # Sanity: source DB exists and has data (or empty — we compare counts)
    tables = [
        "content_articles", "social_posts", "reels_queue",
        "approval_audit_log", "content_keywords",
        "affiliate_programs", "affiliate_clicks", "revenue_snapshots",
        "embedding_cache", "prompt_versions", "opportunities", "users",
    ]
    before = await _count_rows(tables)

    # Backup into a temp dir
    backup_dir = Path(os.environ.get("TEMP", "/tmp")) / "autopost-dr-test"
    backup_dir.mkdir(parents=True, exist_ok=True)
    # The .cmd script needs bash to run on Windows. Use cmd.exe with /c.
    if sys.platform == "win32":
        # run via cmd /c to invoke .cmd from pwsh
        r = subprocess.run(
            ["cmd", "/c", str(BACKUP_SCRIPT)],
            capture_output=True, text=True,
            env={**os.environ, "POSTGRES_HOST_PORT": "5433",
                 "BACKUP_OUT_DIR": str(backup_dir), "BACKUP_DBNAME": "auto_post"},
        )
    else:
        r = subprocess.run(
            ["bash", str(BACKUP_SCRIPT)],
            capture_output=True, text=True,
            env={**os.environ, "BACKUP_OUT_DIR": str(backup_dir), "BACKUP_DBNAME": "auto_post"},
        )
    if r.returncode != 0:
        pytest.fail(f"backup script failed: rc={r.returncode}\nSTDOUT: {r.stdout}\nSTDERR: {r.stderr}")

    # Find the most recent .sql.gz file the script produced
    dumps = sorted(backup_dir.glob("auto_post_*.sql*"), reverse=True)
    if not dumps:
        pytest.fail(f"no dump file in {backup_dir}; stdout={r.stdout}")
    dump_path = dumps[0]

    # Create a fresh DB
    test_db = f"dr_test_{uuid.uuid4().hex[:8]}"
    admin = await asyncpg.connect(PG_ADMIN)
    try:
        await admin.execute(f'CREATE DATABASE "{test_db}"')
    finally:
        await admin.close()

    try:
        # Restore
        if sys.platform == "win32":
            r2 = subprocess.run(
                ["cmd", "/c",
                 f"psql -h localhost -U auto_post -d {test_db} -f \"{dump_path}\""],
                capture_output=True, text=True,
                env={**os.environ, "PGPASSWORD": "auto_post"},
            )
        else:
            r2 = subprocess.run(
                ["bash", "-c",
                 f"psql -h localhost -U auto_post -d {test_db} -f {dump_path}"],
                capture_output=True, text=True,
                env={**os.environ, "PGPASSWORD": "auto_post"},
            )
        if r2.returncode != 0:
            pytest.fail(
                f"psql restore failed: rc={r2.returncode}\n"
                f"STDOUT: {r2.stdout[-500:]}\nSTDERR: {r2.stderr[-500:]}"
            )

        # Compare row counts in the restored DB
        dsn = f"postgresql://auto_post:auto_post@localhost:5433/{test_db}"
        conn = await asyncpg.connect(dsn)
        try:
            after = {}
            for t in tables:
                row = await conn.fetchrow(f'SELECT count(*) AS n FROM public."{t}"')
                after[t] = row["n"]
        finally:
            await conn.close()
    finally:
        await _drop_test_db(test_db)

    # Each table must have the same count. Skip tables that were empty
    # AND empty after restore (no rows to lose in a roundtrip).
    diffs = [
        (t, before[t], after[t])
        for t in tables
        if before[t] != after[t] and (before[t] > 0 or after[t] > 0)
    ]
    assert not diffs, f"row count mismatch after restore: {diffs}"


def test_healthz_endpoint_returns_200():
    """Smoke: /healthz is up. Skipped if no backend is running.

    Port 8000 on this dev machine is shared (teachops also binds there).
    If the service on 8000 isn't auto-post (e.g. returns 404 or a body
    without ``ok:true``), we skip instead of failing — the failure is
    environmental, not a code regression. CI sets AUTOPOST_API_BASE to
    the correct auto-post port.
    """
    import httpx
    base = os.getenv("AUTOPOST_API_BASE", "http://127.0.0.1:8000").rstrip("/")
    try:
        r = httpx.get(f"{base}/healthz", timeout=2)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout, httpx.RemoteProtocolError):
        pytest.skip(f"backend not running on {base} (set AUTOPOST_API_BASE)")
    if r.status_code == 404:
        pytest.skip(f"{base}/healthz returned 404 — port likely occupied by another service (teachops). Set AUTOPOST_API_BASE to auto-post's port.")
    assert r.status_code == 200, f"{base}/healthz returned {r.status_code} (expected 200 from auto-post): {r.text[:200]}"
    try:
        body = r.json()
    except Exception:
        pytest.skip(f"{base}/healthz returned non-JSON (not auto-post): {r.text[:200]}")
    assert body.get("ok") is True, f"healthz body missing ok:true: {body}"


def test_docker_image_built_locally():
    """If the auto-post-backend-test image exists locally, spin it up
    on a random port and verify /healthz returns 200. Skipped if the
    image isn't built (CI builds it in the workflow step above; local
    devs run `docker build -t auto-post-backend-test -f backend/Dockerfile .`).

    This is the smoke test for B5 (Dockerfile build test). It catches
    "image built but app crashes on boot" regressions.
    """
    import os
    import socket
    import subprocess as sp

    try:
        out = sp.run(["docker", "images", "-q", "auto-post-backend-test"],
                     capture_output=True, text=True, check=False,
                     env={**os.environ, "PATH": os.environ.get("PATH", "") + ":/usr/bin"})
    except FileNotFoundError:
        pytest.skip("docker not installed")
    if not out.stdout.strip():
        pytest.skip("auto-post-backend-test image not built locally; run "
                    "`docker build -t auto-post-backend-test -f backend/Dockerfile .`")

    # Pick a free port
    with socket.socket() as s:
        s.bind(("", 0))
        port = s.getsockname()[1]

    # Use a tmpfs mount at /tmp inside the container with a file-backed
    # sqlite so the lifespan's Base.metadata.create_all sees the same
    # schema across all connections (an in-memory sqlite is per-conn
    # and would show as empty tables to the request handler).
    container_id = sp.run(
        ["docker", "run", "-d", "--rm",
         "-e", "DATABASE_URL=sqlite+aiosqlite:////tmp/autopost_test.sqlite",
         "-e", "JWT_SECRET=docker-build-test",
         "--tmpfs", "/tmp:rw,size=10m",
         "-p", f"127.0.0.1:{port}:8000",
         "auto-post-backend-test"],
        capture_output=True, text=True, check=False,
    ).stdout.strip()
    if not container_id:
        pytest.skip(f"docker run failed: {container_id[:200]}")

    try:
        # Wait for the app to come up. The image runs uvicorn which needs
        # ~2-3s for lifespan (create_all) on first boot with tmpfs sqlite.
        import httpx
        import time as _time
        last_err = None
        for _ in range(30):  # 30 * 0.5s = 15s timeout
            _time.sleep(0.5)
            try:
                r = httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=1)
                if r.status_code == 200:
                    body = r.json()
                    assert body.get("ok") is True
                    return  # success
                last_err = f"status={r.status_code} body={r.text[:200]}"
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.ConnectTimeout, httpx.RemoteProtocolError) as e:
                last_err = f"{type(e).__name__}: {e}"
                continue
        # Dump docker logs for diagnosis before failing
        try:
            logs = sp.run(["docker", "logs", container_id], capture_output=True, text=True, timeout=5).stdout[-2000:]
        except Exception:
            logs = "<no logs>"
        pytest.fail(f"Docker container didn't become ready on :{port} within 15s (last_err={last_err})\n--- docker logs tail ---\n{logs}")
    finally:
        sp.run(["docker", "kill", container_id], capture_output=True, check=False)
