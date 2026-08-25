"""Verify alembic results: table inventory + stamp flow simulation."""
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///./scripts/_mig_test.db"

from sqlalchemy import inspect  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402


async def main() -> None:
    engine = create_async_engine(os.environ["DATABASE_URL"])

    def cols(conn, table):
        insp = inspect(conn)
        if table not in insp.get_table_names():
            return None
        return sorted(c["name"] for c in insp.get_columns(table))

    def tables(conn):
        return sorted(inspect(conn).get_table_names())

    # after the earlier `downgrade base`, DB should have NO app tables
    async with engine.connect() as conn:
        t = await conn.run_sync(tables)
    print("after-downgrade tables:", t)
    assert not any(x.startswith(("content_", "social_", "reels_", "users", "affiliate", "revenue", "opportunities")) for x in t), "downgrade left tables behind!"

    # re-upgrade via alembic API equivalent: run both revisions' upgrade()
    import subprocess

    r = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        capture_output=True, text=True,
    )
    assert r.returncode == 0, r.stderr[-500:]

    async with engine.connect() as conn:
        t = await conn.run_sync(tables)
        art = await conn.run_sync(cols, "content_articles")
        reels = await conn.run_sync(cols, "reels_queue")
    print("after-upgrade tables:", t)
    expected = {
        "users", "opportunities", "content_keywords", "content_articles",
        "affiliate_programs", "affiliate_clicks", "revenue_snapshots",
        "social_posts", "reels_queue", "approval_audit_log", "alembic_version",
    }
    missing = expected - set(t)
    assert not missing, f"missing tables: {missing}"
    assert "content_drafts" not in t, "content_drafts must never be created"
    assert "scheduled_at" in art, "scheduled_at column missing"
    assert "tiktok_publish_id" in reels, "tiktok_publish_id column missing"
    print("SCHEMA_OK: all 10 tables + additive columns present; content_drafts excluded")
    await engine.dispose()


asyncio.run(main())
