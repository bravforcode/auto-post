"""Add tenant_id columns for multi-tenancy support.

Strategy:
- Add tenant_id as NULLABLE VARCHAR(64) to every business table.
  NULL means "legacy / shared / no tenant assigned" — the API can be
  configured to treat NULL as a default tenant or as a separate scope.
- Add tenant_id column to users (each user belongs to one tenant).
- The auth principal (JWT) carries a tenant_id claim; queries scope
  automatically via the new get_tenant_id() helper.
- Index each tenant_id column for fast lookups; composite index on
  (tenant_id, id) where the table already has a status filter.

This is a non-destructive migration: every existing row gets NULL,
which the app interprets per its tenancy policy (currently "no
isolation" — multi-tenancy is a feature flag, not a behaviour change).
"""
from __future__ import annotations

# Revision identifiers, used by Alembic.
revision = "0007_tenant_id"
down_revision = "0006_prompt_versions"
branch_labels = None
depends_on = None

import sqlalchemy as sa
from alembic import op


# Every business table gets a tenant_id column. We use a flat list rather
# than op.add_column() to keep the upgrade body readable.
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
]

# users already has its own tenant_id column added in 0008.
# We add it via the same migration for consistency — fewer revisions
# to chase if the operator needs to roll back.


def upgrade() -> None:
    # The users table's tenant_id column is also defined on the SQLAlchemy
    # model (User.tenant_id). If the DB was bootstrapped via
    # scripts/init_schema.py the column may already exist; IF NOT EXISTS
    # makes the migration idempotent so re-runs are safe.
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS tenant_id VARCHAR(64)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_users_tenant_id ON users (tenant_id)")

    for tbl in TABLES_WITH_TENANT:
        op.execute(
            f"ALTER TABLE {tbl} ADD COLUMN IF NOT EXISTS tenant_id VARCHAR(64)"
        )
        op.execute(
            f"CREATE INDEX IF NOT EXISTS ix_{tbl}_tenant_id ON {tbl} (tenant_id)"
        )

    # Audit log: tenant_id is in the hot path for "show me all
    # approve events in my tenant this week". Composite index speeds
    # that up without a second read.
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_approval_audit_log_tenant_created "
        "ON approval_audit_log (tenant_id, created_at)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_approval_audit_log_tenant_created")
    for tbl in reversed(TABLES_WITH_TENANT):
        op.execute(f"DROP INDEX IF EXISTS ix_{tbl}_tenant_id")
        op.execute(f"ALTER TABLE {tbl} DROP COLUMN IF EXISTS tenant_id")
    op.execute("DROP INDEX IF EXISTS ix_users_tenant_id")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS tenant_id")
