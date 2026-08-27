"""Audit log retention regression tests.

- Insert rows with backdated created_at
- Call purge_audit_log_older_than(N)
- Assert only rows older than the cutoff are deleted
- Assert the metric increments correctly
"""
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import insert

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("ENV", "development")


@pytest.fixture
async def seeded_db():
    from backend.app.database import Base, AsyncSessionLocal, engine

    # Import models explicitly so Base.metadata.create_all sees the
    # approval_audit_log table. (Backend tables are wired in main.py
    # lifespan; tests need the import side-effect here.)
    from backend.models.social import ApprovalAuditLog  # noqa: F401

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    from backend.models.social import ApprovalAuditLog

    now = datetime.now(UTC)
    rows = [
        # 100 days old — should be purged at retention=90
        {"id": str(uuid.uuid4()), "entity_type": "article", "entity_id": "x",
         "action": "approve", "created_at": now - timedelta(days=100)},
        # 60 days old — should survive
        {"id": str(uuid.uuid4()), "entity_type": "article", "entity_id": "x",
         "action": "approve", "created_at": now - timedelta(days=60)},
        # 1 day old — should survive
        {"id": str(uuid.uuid4()), "entity_type": "article", "entity_id": "x",
         "action": "approve", "created_at": now - timedelta(days=1)},
        # 200 days old — should be purged
        {"id": str(uuid.uuid4()), "entity_type": "reel", "entity_id": "x",
         "action": "publish", "created_at": now - timedelta(days=200)},
    ]
    async with AsyncSessionLocal() as s:
        # SQLite doesn't bind Python datetime with tz in raw INSERT, so we
        # use the ORM insert helper which handles conversion.
        from backend.models.social import ApprovalAuditLog
        for r in rows:
            s.add(ApprovalAuditLog(**r))
        await s.commit()

    yield engine

    await engine.dispose()


async def test_purge_deletes_only_old_rows(seeded_db):
    from backend.app.database import AsyncSessionLocal
    from backend.app.tasks.audit_retention import purge_audit_log_older_than
    from sqlalchemy import select, func
    from backend.models.social import ApprovalAuditLog

    deleted = await purge_audit_log_older_than(retention_days=90)
    # 2 rows are >=90 days old
    assert deleted == 2, f"expected 2 deletions, got {deleted}"

    # Confirm the survivors are the right ones
    async with AsyncSessionLocal() as s:
        survivors = (await s.execute(
            select(ApprovalAuditLog.id, ApprovalAuditLog.created_at)
        )).all()
    assert len(survivors) == 2
    ages = sorted(
        [
            (datetime.now(UTC).replace(tzinfo=None) - r.created_at).days
            if r.created_at.tzinfo is None
            else (datetime.now(UTC) - r.created_at).days
            for r in survivors
        ]
    )
    assert max(ages) < 90, f"survivor older than 90 days: {ages}"


async def test_purge_with_zero_retention_deletes_all(seeded_db):
    from backend.app.database import AsyncSessionLocal
    from backend.app.tasks.audit_retention import purge_audit_log_older_than
    from sqlalchemy import select, func
    from backend.models.social import ApprovalAuditLog

    deleted = await purge_audit_log_older_than(retention_days=0)
    # retention_days=0 means cutoff=now, so every row is "older than now"
    assert deleted == 4, f"expected 4 deletions with retention=0, got {deleted}"

    async with AsyncSessionLocal() as s:
        remaining = (await s.execute(
            select(func.count(ApprovalAuditLog.id))
        )).scalar()
    assert remaining == 0


async def test_purge_idempotent_on_empty(seeded_db):
    """Purging twice in a row is a no-op the second time (no rows left)."""
    from backend.app.database import AsyncSessionLocal
    from backend.app.tasks.audit_retention import purge_audit_log_older_than
    from sqlalchemy import select, func
    from backend.models.social import ApprovalAuditLog

    first = await purge_audit_log_older_than(retention_days=90)
    second = await purge_audit_log_older_than(retention_days=90)
    assert first == 2
    assert second == 0, f"second purge should be no-op, got {second}"


async def test_purge_metric_increments(seeded_db):
    """publish_tasks_total{task=audit_retention_purge} should bump."""
    from backend.app.metrics import metrics
    from backend.app.tasks.audit_retention import purge_audit_log_older_than

    before = metrics.publish_tasks_total._values.get(
        (("outcome", "ok"), ("task", "audit_retention_purge")), 0
    )
    await purge_audit_log_older_than(retention_days=90)
    after = metrics.publish_tasks_total._values.get(
        (("outcome", "ok"), ("task", "audit_retention_purge")), 0
    )
    assert after > before, f"metric did not increment: {before} -> {after}"


async def test_get_default_retention_days_reads_settings():
    """get_default_retention_days() falls back to 90 when setting missing,
    honours the value when set."""
    from backend.app import config as cfg
    from backend.app.tasks import audit_retention

    # Save and restore
    original = getattr(cfg.settings, "audit_retention_days", None)
    try:
        cfg.settings = cfg.Settings(audit_retention_days=30, _env_file=None)
        # The module captured a reference to the *previous* settings at
        # import time; rebind the module's `settings` to the new one.
        audit_retention.settings = cfg.settings
        assert audit_retention.get_default_retention_days() == 30
    finally:
        if original is not None:
            cfg.settings = cfg.Settings(audit_retention_days=original, _env_file=None)
        else:
            cfg.settings = cfg.Settings(_env_file=None)
        audit_retention.settings = cfg.settings


def test_celery_beat_schedule_registered():
    """The Celery app declares the daily beat schedule."""
    from backend.app.tasks.celery_app import celery_app

    schedule = celery_app.conf.beat_schedule
    assert "audit-retention-daily" in schedule, (
        f"beat_schedule missing 'audit-retention-daily': {list(schedule)}"
    )
    entry = schedule["audit-retention-daily"]
    assert entry["task"] == "backend.app.tasks.audit_retention.purge_audit_log"
    assert entry["kwargs"]["retention_days"] == 90
