"""SQLite-native schema bootstrap.

Use when running on the local SQLite file (auto_post.db) \u2014 no Docker/Postgres
required. Bypasses alembic (which is async-Postgres-only per init_schema.py
header comment). Idempotent: re-runs are no-ops for existing tables.

Usage:
    python scripts/init_schema_sqlite.py            # idempotent
    python scripts/init_schema_sqlite.py --drop     # drop all tables first (DEV ONLY)

Why this exists: the existing scripts/init_schema.py uses asyncpg and is
Postgres-only. v1 is pinned to SQLite (Docker daemon dead on this machine,
per docs/superpowers/specs/2026-08-30-monetization-design.md \u00a72.0).

Added in Task 3 of monetization v1 plan.
"""
from __future__ import annotations

import argparse
import os
import sys

# Bootstrap path: add repo root to sys.path so backend.app.* resolves.
_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from sqlalchemy import create_engine
from sqlalchemy.schema import CreateTable, DropTable


# Cache the operator-supplied URL *before* we rewrite the env var below.
# backend.app.database.create_async_engine needs ``sqlite+aiosqlite`` to even
# import, so we patch DATABASE_URL for the import side-effect; the cached value
# is what we actually use for our own sync DDL engine.
_OPERATOR_URL: str = os.environ.get("DATABASE_URL", "")


def _database_url() -> str:
    """Read operator's DATABASE_URL, or default to local sqlite file at repo root.

    DDL is emitted via the *sync* engine below, so we MUST strip ``+aiosqlite``
    (the async dialect marker) — otherwise ``create_engine()`` builds an
    aiosqlite-backed engine that tries to ``await_only()`` during
    ``engine.connect()`` and blows up with
    ``sqlalchemy.exc.MissingGreenlet: greenlet_spawn has not been called``.

    See fly.io deploy log 2026-08-30 (init_schema_sqlite.py:84) — the
    production DATABASE_URL is ``sqlite+aiosqlite:////data/auto_post.db``
    and the async marker must be stripped before DDL emit.
    """
    if _OPERATOR_URL.startswith("sqlite"):
        # Strip the async dialect marker so the sync engine can connect.
        return _OPERATOR_URL.replace("sqlite+aiosqlite", "sqlite", 1)
    # Default: local file at repo root
    db_path = os.path.join(_REPO_ROOT, "auto_post.db")
    return f"sqlite:///{db_path}"


if _OPERATOR_URL.startswith("sqlite:///") and "+aiosqlite" not in _OPERATOR_URL:
    os.environ["DATABASE_URL"] = "sqlite+aiosqlite" + _OPERATOR_URL[len("sqlite"):]

from backend.app.database import Base  # noqa: E402
import backend.models.user  # noqa: E402,F401  -- register tables
import backend.models.opportunity  # noqa: E402,F401
import backend.models.content_engine  # noqa: E402,F401
import backend.models.ml  # noqa: E402,F401
import backend.models.social  # noqa: E402,F401

_EXCLUDED = {"content_drafts"}  # FKs to tables not in this repo


def main() -> int:
    parser = argparse.ArgumentParser(description="SQLite-native schema bootstrap")
    parser.add_argument("--drop", action="store_true",
                        help="drop all business tables first (DEV ONLY)")
    args = parser.parse_args()

    url = _database_url()
    # Sync engine for DDL emit (sqlite is sync-friendly; DDL is one-shot)
    engine = create_engine(url)

    metadata = Base.metadata

    if args.drop:
        # Drop in reverse FK order
        with engine.begin() as conn:
            for table in reversed(metadata.sorted_tables):
                if table.name not in _EXCLUDED:
                    conn.execute(DropTable(table, if_exists=True))
        print(f"DROPPED all business tables in {url}")

    # Create \u2014 only tables that don't already exist (idempotent)
    created = 0
    already = 0
    with engine.connect() as conn:
        for table in metadata.sorted_tables:
            if table.name in _EXCLUDED:
                continue
            if engine.dialect.has_table(conn, table.name):
                already += 1
            else:
                conn.execute(CreateTable(table))
                conn.commit()
                created += 1

    # Count tables this script actually manages.
    managed = [t for t in metadata.sorted_tables if t.name not in _EXCLUDED]
    print(f"OK: {created} new tables created, {already} already existed ({len(managed)} total) in {url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())