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


pytestmark = pytest.mark.skipif(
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
    """Smoke: /healthz is up. Skipped if no backend is running."""
    import httpx
    base = os.getenv("AUTOPOST_API_BASE", "http://127.0.0.1:8000").rstrip("/")
    try:
        r = httpx.get(f"{base}/healthz", timeout=2)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout):
        pytest.skip("backend not running on :8000 (set AUTOPOST_API_BASE)")
    assert r.status_code == 200
    body = r.json()
    assert body.get("ok") is True


def test_readyz_endpoint_probes_db_and_redis():
    """/readyz tries SELECT 1 + Redis PING. Skipped if not running."""
    import httpx
    base = os.getenv("AUTOPOST_API_BASE", "http://127.0.0.1:8000").rstrip("/")
    try:
        r = httpx.get(f"{base}/readyz", timeout=3)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout):
        pytest.skip("backend not running on :8000 (set AUTOPOST_API_BASE)")
    assert r.status_code in (200, 503), f"unexpected status: {r.status_code}"
    body = r.json()
    # Always include ok flag + per-check status; operator sees the
    # reason in the body when 503.
    assert "ok" in body
    assert "checks" in body
