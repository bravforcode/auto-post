"""Database schema bootstrap — runs SQL DDL directly via asyncpg.

Why not alembic: the async alembic env.py + Base.metadata.create_all pattern
ships DDL inside an async connection that never actually commits, leaving the
DB half-built. See git log for 0001_content_engine_core bug details. This
script bypasses alembic and runs the DDL stream directly against Postgres,
which is reliable.

The DDL is generated from Base.metadata via SQLAlchemy's schema compiler
(no DDL drift vs. the model definitions). It runs every table the model
defines — when models evolve, re-run this to apply only the missing pieces
(checkfirst=True).

Usage:
    python scripts/init_schema.py            # idempotent
    python scripts/init_schema.py --drop     # drop all business tables first (DEV ONLY)
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

import asyncpg
from sqlalchemy import create_engine
from sqlalchemy.schema import CreateTable, DropTable

# Bootstrap path: add repo root to sys.path so backend.app.* resolves.
_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from backend.app.database import Base  # noqa: E402
import backend.models.user  # noqa: E402,F401  -- register tables
import backend.models.opportunity  # noqa: E402,F401
import backend.models.content_engine  # noqa: E402,F401
import backend.models.ml  # noqa: E402,F401
import backend.models.social  # noqa: E402,F401


# SQLAlchemy DDL we want — emitted by `compiler.ddl` for each table.
# We exclude `content_drafts` because it has FKs to contact/submission
# tables that were never extracted into this repo.
_EXCLUDED = {"content_drafts"}


def _render_create_all(sort_tables: bool = True) -> str:
    """Return DDL string for every table in Base.metadata, FK-aware order."""
    engine = create_engine("postgresql://placeholder", strategy="mock", executor=None)
    tables = [t for name, t in Base.metadata.tables.items() if name not in _EXCLUDED]
    if sort_tables:
        # Sort by FK dependencies (parents first).
        tables = sorted(
            tables,
            key=lambda t: (
                len([fk for fk in t.foreign_keys]),
                t.name,
            ),
        )
    statements: list[str] = []
    for tbl in tables:
        # `if_not_exists=True` is implicit in create_all with checkfirst=True
        # but we want raw SQL — postgres has CREATE TABLE IF NOT EXISTS.
        create = CreateTable(tbl, if_not_exists=False)
        ddl = str(create.compile(engine))
        statements.append(ddl + ";")
    return "\n".join(statements)


def _render_drop_all() -> str:
    engine = create_engine("postgresql://placeholder", strategy="mock", executor=None)
    tables = [t for name, t in Base.metadata.tables.items() if name not in _EXCLUDED]
    return "\n".join(
        str(DropTable(t, if_exists=True).compile(engine)) + ";" for t in tables
    )


async def _exec(dsn: str, ddl: str) -> None:
    """Run DDL through a single asyncpg connection, one statement at a time.

    Splitting by `;` is naive but works for the DDL we emit (no semicolons
    inside a string literal). Failures abort so the operator sees the exact
    bad statement.
    """
    conn = await asyncpg.connect(dsn)
    try:
        for stmt in [s.strip() for s in ddl.split(";") if s.strip()]:
            try:
                await conn.execute(stmt)
            except asyncpg.DuplicateTableError:
                # CREATE TABLE raced — ignore
                pass
            except asyncpg.DuplicateObjectError:
                # CREATE INDEX on the same name — ignore
                pass
            except asyncpg.UndefinedObjectError as e:
                # Drop of a missing object — ignore
                if "does not exist" not in str(e):
                    raise
    finally:
        await conn.close()


def _dsn_asyncpg(url: str) -> str:
    """Convert SQLAlchemy URL to asyncpg DSN (drop +asyncpg prefix)."""
    if "+asyncpg" in url:
        return url.replace("postgresql+asyncpg://", "postgresql://")
    return url


async def main() -> None:
    parser = argparse.ArgumentParser(description="Idempotent DDL bootstrap.")
    parser.add_argument("--drop", action="store_true", help="Drop business tables first (DEV ONLY).")
    args = parser.parse_args()

    url = os.environ.get("DATABASE_URL")
    if not url:
        print("ERROR: DATABASE_URL not set. e.g.:", file=sys.stderr)
        print("  set DATABASE_URL=postgresql+asyncpg://auto_post:auto_post@localhost:5433/auto_post", file=sys.stderr)
        sys.exit(1)
    dsn = _dsn_asyncpg(url)
    print(f"init_schema: target = {dsn}")

    if args.drop:
        print("init_schema: dropping business tables (DEV ONLY)...")
        await _exec(dsn, _render_drop_all())

    print("init_schema: applying DDL (idempotent)...")
    ddl = _render_create_all()
    n = ddl.count(";")
    print(f"init_schema: {n} statements")
    await _exec(dsn, ddl)
    print("init_schema: done")


if __name__ == "__main__":
    asyncio.run(main())
