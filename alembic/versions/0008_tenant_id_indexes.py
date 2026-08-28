"""Backfill indexes for 0007_tenant_id.

0007 added tenant_id columns + indexes in one migration, but the deploy
that shipped 0007 also ran scripts/init_schema.py to create the
columns (because the alembic async env path was known to leave DDL
uncommitted, see init_schema.py docstring). That path created the
columns but skipped the indexes. alembic stamped 0007 as head, so a
plain `alembic upgrade head` on this DB is a no-op and the indexes
are never created.

This migration creates only the indexes, gated by a sync reflection
of the catalog so it's safe to re-run on a half-migrated DB. The
reflection runs against the Alembic connection (`op.get_bind()`) —
even on the async env, alembic exposes a sync facade for the
migration body via the connection's run_sync path.

Downgrade: drop the indexes. No column changes — those are 0007's
responsibility.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


# Revision identifiers, used by Alembic.
revision = "0008_tenant_id_indexes"
down_revision = "0007_tenant_id"
branch_labels = None
depends_on = None


# Same table list as 0007.
TABLES_WITH_TENANT = [
    "content_keywords",
    "content_articles",
    "affiliate_programs",
    "affiliate_clicks",
    "revenue_snapshots",
    "social_posts",
    "reels_queue",
    "approval_audit_log",
    "embedding_cache",
    "opportunities",
    "users",
]


def _reflect_index_names(connection) -> set[str]:
    """Return the set of index names across the tables we care about.

    On the async alembic env, the connection handed to a migration is
    the asyncpg connection under the hood; alembic wraps it for sync
    DDL via `run_sync`. Calling Inspector.get_indexes(...) here works
    because alembic does that wrapping for us.
    """
    inspector = sa.inspect(connection)
    names: set[str] = set()
    for tbl in TABLES_WITH_TENANT:
        try:
            for idx in inspector.get_indexes(table_name=tbl):
                names.add(idx["name"])
        except Exception:
            # Table doesn't exist yet — fine, we'll skip.
            pass
    return names


def _has_column(connection, table: str, column: str) -> bool:
    inspector = sa.inspect(connection)
    try:
        cols = {c["name"] for c in inspector.get_columns(table)}
    except Exception:
        return False
    return column in cols


def upgrade() -> None:
    conn = op.get_bind()
    existing_indexes = _reflect_index_names(conn)

    for tbl in TABLES_WITH_TENANT:
        if not _has_column(conn, tbl, "tenant_id"):
            continue
        idx_name = f"ix_{tbl}_tenant_id"
        if idx_name in existing_indexes:
            continue
        op.create_index(idx_name, tbl, ["tenant_id"], unique=False)

    if (
        _has_column(conn, "approval_audit_log", "tenant_id")
        and "ix_approval_audit_log_tenant_created" not in existing_indexes
    ):
        op.create_index(
            "ix_approval_audit_log_tenant_created",
            "approval_audit_log",
            ["tenant_id", "created_at"],
            unique=False,
        )


def downgrade() -> None:
    conn = op.get_bind()
    existing_indexes = _reflect_index_names(conn)
    if "ix_approval_audit_log_tenant_created" in existing_indexes:
        op.drop_index("ix_approval_audit_log_tenant_created", table_name="approval_audit_log")
    for tbl in TABLES_WITH_TENANT:
        idx_name = f"ix_{tbl}_tenant_id"
        if idx_name in existing_indexes:
            op.drop_index(idx_name, table_name=tbl)
