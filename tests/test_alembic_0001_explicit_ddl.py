"""Regression: alembic 0001 must create its tables (PG syntax).

Pre-fix: 0001 used `Base.metadata.create_all(bind=op.get_bind(),
checkfirst=True)`. Under the async alembic env (run_migrations_online
uses async engine.run_sync) `op.get_bind()` returns an
AsyncConnection, not a sync one. SQLAlchemy's create_all on an async
connection silently fails (DDL doesn't run) and alembic reports
"success" because the python-level call returned. We discovered this
when fresh `alembic upgrade head` produced an empty schema and
required a parallel `scripts/init_schema.py` to bootstrap the DB.

This test (against live PostgreSQL on localhost:5433) verifies:
  1. alembic upgrade 0001_content_engine_core creates all 7 tables.
  2. The alembic_version row records '0001_content_engine_core'.
  3. The downgrade path drops the 7 tables cleanly (reversibility).
  4. The full chain 0001 -> 0007_tenant_id produces the expected
     schema (11 business tables, no need for scripts/init_schema.py).

The test isolates its state by using a per-test database (with a
default `t` schema baked into search_path via the DSN options) so it
never clobbers the project's main schema. Docker postgres on
port 5433 is the only infrastructure dependency. Uses asyncpg for
verification (no psycopg2 dep needed).
"""
import asyncio
import os
from pathlib import Path
import subprocess
import sys
import uuid

import asyncpg
import pytest

ALEMBIC = [sys.executable, "-m", "alembic"]
REPO_ROOT = Path(__file__).resolve().parents[1]
# PGPORT defaults to 5433 (the project's dev docker-compose port).
# CI service containers expose 5432; set PGPORT=5432 in the workflow
# to switch.
_PG_PORT = os.environ.get("PGPORT", "5433")
PG_ADMIN_DSN = os.environ.get(
    "PG_ADMIN_DSN", f"postgresql://auto_post:auto_post@localhost:{_PG_PORT}/postgres"
)


async def _admin_exec(dsn: str, sql: str) -> None:
    """Run a single autocommit statement as the postgres admin user."""
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(sql)
    finally:
        await conn.close()


async def _fetch_tables(dsn: str, schema: str) -> set[str]:
    """List tables in a schema (sync via asyncpg)."""
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = $1 ORDER BY table_name",
            schema,
        )
    finally:
        await conn.close()
    return {r["table_name"] for r in rows}


async def _fetch_tables_anywhere(dsn: str) -> dict[str, set[str]]:
    """List (schema, tables) across all non-system schemas."""
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "SELECT table_schema, table_name FROM information_schema.tables "
            "WHERE table_schema NOT IN ('pg_catalog', 'information_schema') "
            "ORDER BY table_schema, table_name"
        )
    finally:
        await conn.close()
    out: dict[str, set[str]] = {}
    for r in rows:
        out.setdefault(r["table_schema"], set()).add(r["table_name"])
    return out


async def _fetch_value(dsn: str, sql: str) -> str | None:
    conn = await asyncpg.connect(dsn)
    try:
        return await conn.fetchval(sql)
    finally:
        await conn.close()


async def _create_test_db_and_schema(db_name: str, schema: str) -> tuple[str, str]:
    """Create a fresh DB + schema; return (sync_dsn, async_dsn).

    Sets search_path at the DB level so asyncpg / psycopg2 / libpq all
    see it (we don't need to pass it per-connection). The schema is
    also added to `db_name`'s default search_path so DDL like
    `alembic_version` lands in the right place.
    """
    await _admin_exec(
        PG_ADMIN_DSN, f'CREATE DATABASE "{db_name}"'
    )
    sync_dsn = f"postgresql://auto_post:auto_post@localhost:{_PG_PORT}/{db_name}"
    # pgvector extension: required by content_articles.embedding
    # (VECTOR(1536)) and embedding_cache.embedding. alembic doesn't
    # add CREATE EXTENSION automatically; without it the migration
    # fails with "type 'vector' does not exist".
    await _admin_exec(sync_dsn, 'CREATE EXTENSION IF NOT EXISTS vector')
    await _admin_exec(sync_dsn, f'CREATE SCHEMA "{schema}"')
    await _admin_exec(
        sync_dsn,
        f'ALTER ROLE auto_post IN DATABASE "{db_name}" '
        f'SET search_path TO "{schema}", public',
    )
    async_dsn = (
        f"postgresql+asyncpg://auto_post:auto_post@localhost:{_PG_PORT}/{db_name}"
    )
    return sync_dsn, async_dsn


async def _drop_test_db(db_name: str) -> None:
    await _admin_exec(
        PG_ADMIN_DSN,
        f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
        f"WHERE datname = '{db_name}' AND pid <> pg_backend_pid()",
    )
    await _admin_exec(
        PG_ADMIN_DSN, f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)'
    )


@pytest.fixture
def pg_schema():
    """Spin up an isolated PG database+schema and yield env dict.

    The schema's tables all live under the same search_path so
    multiple tests can run in parallel without colliding.

    Skips if no live Postgres with the expected credentials is
    reachable — the project keeps this test opt-in (it needs CREATE
    DATABASE privileges the in-memory sqlite path can't provide).
    """
    import socket

    host = PG_ADMIN_DSN.split("@")[1].split("/")[0].split(":")[0]
    port = int(PG_ADMIN_DSN.split(":")[-1].split("/")[0])
    try:
        with socket.create_connection((host, port), timeout=1):
            pass
    except OSError as exc:
        pytest.skip(f"no live postgres at {host}:{port}: {exc}")

    # Probe auth too — TCP open isn't enough. The CI service
    # container creates `auto_post` with password `auto_post`; local
    # docker-compose does the same. If auth fails we skip so the
    # rest of the suite still runs in environments that lack a
    # matching PG role.
    async def _probe():
        try:
            conn = await asyncpg.connect(PG_ADMIN_DSN)
            await conn.close()
        except Exception as exc:
            return exc
        return None

    auth_err = asyncio.run(_probe())
    if auth_err is not None:
        pytest.skip(f"postgres auth failed at {PG_ADMIN_DSN}: {auth_err}")

    db_name = f"alembic_e2e_{uuid.uuid4().hex[:8]}"
    schema = "t"
    sync_dsn, async_dsn = asyncio.run(_create_test_db_and_schema(db_name, schema))
    env = os.environ.copy()
    env["DATABASE_URL"] = async_dsn
    yield {
        "db_name": db_name,
        "schema": schema,
        "sync_dsn": sync_dsn,
        "async_dsn": async_dsn,
        "env": env,
    }
    asyncio.run(_drop_test_db(db_name))


def _alembic(env: dict, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [*ALEMBIC, *args],
        capture_output=True, text=True, env=env, cwd=str(REPO_ROOT),
    )


def test_alembic_0001_creates_all_tables(pg_schema):
    """alembic upgrade 0001_content_engine_core must create all 7
    business tables declared in _TABLES. Pre-fix: 0 tables because
    Base.metadata.create_all silently failed on the async connection."""
    r = _alembic(pg_schema["env"], "upgrade", "0001_content_engine_core")
    assert r.returncode == 0, (
        f"alembic upgrade 0001 failed:\nSTDOUT: {r.stdout}\n"
        f"STDERR: {r.stderr}"
    )

    present_by_schema = asyncio.run(
        _fetch_tables_anywhere(pg_schema["sync_dsn"])
    )
    # The DSN's DDL lands in `public` (default search_path). The test
    # schema `t` is only used to scope the test DB itself.
    present = present_by_schema.get("public", set())
    expected = {
        "alembic_version", "users", "opportunities", "content_keywords",
        "content_articles", "affiliate_programs", "affiliate_clicks",
        "revenue_snapshots",
    }
    missing = expected - present
    assert not missing, (
        f"alembic 0001 did not create: {missing}; "
        f"present={sorted(present)}; all_schemas={present_by_schema}"
    )

    v = asyncio.run(_fetch_value(
        pg_schema["sync_dsn"],
        "SELECT version_num FROM alembic_version",
    ))
    assert v == "0001_content_engine_core", (
        f"alembic_version row = {v!r}, expected '0001_content_engine_core'"
    )


def test_alembic_0001_downgrade_drops_all_tables(pg_schema):
    """Reversibility: downgrade to base must drop the 7 tables cleanly.

    Note: `alembic downgrade 0001` is a no-op when head is already 0001
    (alembic interprets the arg as "down TO this revision"). To drop
    the tables we run `alembic downgrade base` — the same intent, but
    with the actual target of the migration chain's root.
    """
    # upgrade to 0001 first
    r = _alembic(pg_schema["env"], "upgrade", "0001_content_engine_core")
    assert r.returncode == 0, (
        f"alembic upgrade 0001 failed:\nSTDOUT: {r.stdout}\n"
        f"STDERR: {r.stderr}"
    )
    # then downgrade to base (one level past 0001, which has no
    # down_revision of its own).
    r = _alembic(pg_schema["env"], "downgrade", "base")
    assert r.returncode == 0, (
        f"alembic downgrade base failed:\nSTDOUT: {r.stdout}\n"
        f"STDERR: {r.stderr}"
    )

    present_by_schema = asyncio.run(
        _fetch_tables_anywhere(pg_schema["sync_dsn"])
    )
    for t in (
        "users", "opportunities", "content_keywords", "content_articles",
        "affiliate_programs", "affiliate_clicks", "revenue_snapshots",
    ):
        for s, tbls in present_by_schema.items():
            assert t not in tbls, (
                f"downgrade left {s}.{t} behind; all_schemas={present_by_schema}"
            )


def test_alembic_full_chain_0001_to_0007(pg_schema):
    """User-facing smoke: fresh `alembic upgrade head` reaches
    0007_tenant_id and all 11 business tables exist, without needing
    scripts/init_schema.py as a sidecar.
    """
    r = _alembic(pg_schema["env"], "upgrade", "head")
    assert r.returncode == 0, (
        f"alembic upgrade head failed:\nSTDOUT: {r.stdout}\n"
        f"STDERR: {r.stderr}"
    )

    v = asyncio.run(_fetch_value(
        pg_schema["sync_dsn"],
        "SELECT version_num FROM alembic_version",
    ))
    # Head changes as new migrations land. We assert the version is
    # at or past 0007 (the migration we're verifying), so the test
    # stays valid as 0008/0009/... are added.
    assert v, "alembic_version is empty — head never stamped"
    head_num = int(v.split("_")[0])
    assert head_num >= 7, f"head = {v!r}, expected >= 0007"

    present_by_schema = asyncio.run(
        _fetch_tables_anywhere(pg_schema["sync_dsn"])
    )
    present = present_by_schema.get("public", set())
    expected = {
        "alembic_version", "users", "opportunities", "content_keywords",
        "content_articles", "affiliate_programs", "affiliate_clicks",
        "revenue_snapshots", "social_posts", "reels_queue",
        "approval_audit_log", "embedding_cache",
    }
    missing = expected - present
    assert not missing, f"alembic upgrade head missing tables: {missing}"
