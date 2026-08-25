"""content engine core tables (fresh installs).

For databases that ALREADY have these tables (graxia os / Supabase),
skip this revision instead:  alembic stamp 0001_content_engine_core

Revision ID: 0001_content_engine_core
Revises:
Create Date: 2026-08-25
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0001_content_engine_core"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLES = (
    "users",
    "opportunities",
    "content_keywords",
    "content_articles",
    "affiliate_programs",
    "affiliate_clicks",
    "revenue_snapshots",
)


def upgrade() -> None:
    from backend.app.database import Base

    bind = op.get_bind()
    Base.metadata.create_all(
        bind, tables=[Base.metadata.tables[t] for t in _TABLES], checkfirst=True
    )


def downgrade() -> None:
    from backend.app.database import Base

    bind = op.get_bind()
    Base.metadata.drop_all(
        bind, tables=[Base.metadata.tables[t] for t in reversed(_TABLES)]
    )
