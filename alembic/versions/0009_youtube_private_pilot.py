"""Create the bounded private-YouTube pilot lifecycle table.

The early standalone migrations use ``Base.metadata.create_all`` for a few
tables.  Therefore this revision reflects first and is safe both for a clean
Alembic upgrade (where the table may already exist) and for an established
database advancing from revision 0008.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "0009_youtube_private_pilot"
down_revision = "0008_tenant_id_indexes"
branch_labels = None
depends_on = None


TABLE = "pilot_uploads"
INDEXES = {
    "ix_pilot_uploads_reel_id": ["reel_id"],
    "ix_pilot_uploads_tenant_id": ["tenant_id"],
    "ix_pilot_uploads_upload_day": ["upload_day"],
    "ix_pilot_uploads_status": ["status"],
    "ix_pilot_uploads_youtube_video_id": ["youtube_video_id"],
    "ix_pilot_uploads_expires_at": ["expires_at"],
}


def _index_names(bind) -> set[str]:
    inspector = sa.inspect(bind)
    if TABLE not in inspector.get_table_names():
        return set()
    return {item["name"] for item in inspector.get_indexes(TABLE)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if TABLE not in inspector.get_table_names():
        op.create_table(
            TABLE,
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("reel_id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=64), nullable=True),
            sa.Column("source_asset", sa.String(length=1024), nullable=False),
            sa.Column("asset_sha256", sa.String(length=64), nullable=False),
            sa.Column("upload_day", sa.Date(), nullable=False),
            sa.Column("title", sa.String(length=100), nullable=False),
            sa.Column("metadata_marker", sa.String(length=100), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("youtube_video_id", sa.String(length=100), nullable=True),
            sa.Column("publish_result", sa.Text(), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("cleanup_started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(
                "status IN ('created','approved','publishing','published_private',"
                "'cleanup_pending','deleted','cleanup_failed')",
                name="ck_pilot_upload_status",
            ),
            sa.UniqueConstraint("reel_id", name="uq_pilot_upload_reel_id"),
            sa.UniqueConstraint("source_asset", name="uq_pilot_upload_source_asset"),
        )

    existing = _index_names(bind)
    for name, columns in INDEXES.items():
        if name not in existing:
            op.create_index(name, TABLE, columns, unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if TABLE not in inspector.get_table_names():
        return
    for name in _index_names(bind):
        if name in INDEXES:
            op.drop_index(name, table_name=TABLE)
    op.drop_table(TABLE)
