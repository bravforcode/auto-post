"""Create funnel event and Stripe idempotency tables.

These models existed before the Alembic chain but were only created by the
development ``create_all`` path.  A clean PostgreSQL deployment therefore
passed the previous head while the health check still reported missing
tables.  This revision makes the production chain complete and remains
idempotent for databases that already contain either table.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "0011_funnel_and_stripe_events"
down_revision = "0010_video_analysis_jobs"
branch_labels = None
depends_on = None


def _index_names(bind, table: str) -> set[str]:
    inspector = sa.inspect(bind)
    if table not in inspector.get_table_names():
        return set()
    return {item["name"] for item in inspector.get_indexes(table)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "funnel_events" not in tables:
        op.create_table(
            "funnel_events",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("tenant_id", sa.String(length=64), nullable=True),
            sa.Column("event_type", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=True),
            sa.Column("metadata_json", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        )
    funnel_indexes = _index_names(bind, "funnel_events")
    for name, column in (
        ("ix_funnel_events_tenant_id", "tenant_id"),
        ("ix_funnel_events_event_type", "event_type"),
        ("ix_funnel_events_organization_id", "organization_id"),
    ):
        if name not in funnel_indexes:
            op.create_index(name, "funnel_events", [column], unique=False)

    if "processed_stripe_events" not in tables:
        op.create_table(
            "processed_stripe_events",
            sa.Column("event_id", sa.String(length=128), primary_key=True),
            sa.Column("event_type", sa.String(length=64), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "funnel_events" in inspector.get_table_names():
        for name in _index_names(bind, "funnel_events"):
            if name in {
                "ix_funnel_events_tenant_id",
                "ix_funnel_events_event_type",
                "ix_funnel_events_organization_id",
            }:
                op.drop_index(name, table_name="funnel_events")
        op.drop_table("funnel_events")
    if "processed_stripe_events" in inspector.get_table_names():
        op.drop_table("processed_stripe_events")
