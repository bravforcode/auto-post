"""content engine core tables (fresh installs).

For databases that ALREADY have these tables (graxia os / Supabase),
skip this revision instead:  alembic stamp 0001_content_engine_core

Revision ID: 0001_content_engine_core
Revises:
Create Date: 2026-08-25

DDL via explicit SQL emitted by SQLAlchemy's CreateTable compiler.
The earlier version used `Base.metadata.create_all(bind=op.get_bind(),
checkfirst=True)` which silently failed under the async alembic
env (DDL ran but the transaction rolled back because the asyncpg
connection wasn't synchronised with sync DDL). The explicit-SQL
path goes through op.execute() and works in both sync and async
modes. See scripts/init_schema.py for the parallel bootstrap helper.
"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy import create_engine
from sqlalchemy.schema import CreateTable, DropTable

revision: str = "0001_content_engine_core"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Tables created by this revision. ORDER MATTERS: parents before
# children, because the explicit-DDL path (this file) emits
# statements serially and PostgreSQL doesn't reorder for us. The
# ordering below is FK-safe: opportunities/keywords/articles/...
# depend on users; content_keywords FKs content_articles so articles
# must precede keywords; affiliate_clicks FKs affiliate_programs;
# revenue_snapshots has no FKs.
_TABLES = (
    "users",
    "opportunities",
    "content_articles",   # parent of content_keywords.article_id
    "content_keywords",
    "affiliate_programs",  # parent of affiliate_clicks.program_slug
    "affiliate_clicks",
    "revenue_snapshots",
)


def _render_create_ddl() -> str:
    """Emit CREATE TABLE statements (in FK-dependency order) for the
    tables this revision owns. Uses SQLAlchemy's CreateTable compiler
    so the DDL stays in lock-step with the model definitions.
    """
    from backend.app.database import Base

    engine = create_engine("postgresql://placeholder", strategy="mock", executor=None)
    tables = [Base.metadata.tables[t] for t in _TABLES if t in Base.metadata.tables]
    return "\n".join(str(CreateTable(t, if_not_exists=True).compile(engine)) + ";" for t in tables)


def _render_drop_ddl() -> str:
    """Emit DROP TABLE statements in REVERSE-FK order: children first,
    then parents, so PostgreSQL doesn't reject the drop with
    'foreign key constraint' errors.
    """
    from backend.app.database import Base

    engine = create_engine("postgresql://placeholder", strategy="mock", executor=None)
    # Order matters: drop children before parents so FKs from
    # content_keywords->content_articles and
    # affiliate_clicks->affiliate_programs don't block the parent drop.
    drop_order = (
        "content_keywords",   # FK to content_articles
        "affiliate_clicks",    # FK to affiliate_programs
        "content_articles",
        "affiliate_programs",
        "revenue_snapshots",
        "opportunities",
        "users",
    )
    tables = [Base.metadata.tables[t] for t in drop_order if t in Base.metadata.tables]
    return "\n".join(str(DropTable(t, if_exists=True).compile(engine)) + ";" for t in tables)


def upgrade() -> None:
    # content_articles.embedding is VECTOR(1536), so the server extension
    # must exist before the first table DDL on PostgreSQL.
    if op.get_bind().dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    for stmt in _render_create_ddl().split(";"):
        if stmt.strip():
            op.execute(stmt.strip())


def downgrade() -> None:
    for stmt in _render_drop_ddl().split(";"):
        if stmt.strip():
            op.execute(stmt.strip())
