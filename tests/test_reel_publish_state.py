"""Regression test for reels publish error_message clearing.

Bug: when YouTube upload succeeded (yt_result truthy) but IG/FB/TikTok were
skipped (no creds), _publish_reel set status='published' but the stale
error_message from a prior failed attempt remained, falsely showing the
reel as published-with-error. Fix: clear error_message in the success branch.
"""
import asyncio
import os
import uuid

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("ENV", "development")

from backend.app.database import AsyncSessionLocal, engine, Base
from backend.models.social import ApprovalAuditLog, ReelQueueItem  # noqa: F401 — ensure table registered


async def test_publish_reel_clears_stale_error_on_success():
    # Build a minimal reel that already has youtube_video_id (simulates the
    # historical case: YouTube succeeded once, but error_message was leftover
    # from an earlier no-creds attempt). On re-run with no IG/FB/TT, status
    # stays 'published' and error_message must be cleared.
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    reel_id = str(uuid.uuid4())
    async with AsyncSessionLocal() as s:
        s.add(ReelQueueItem(
            id=reel_id,
            clip_path="clips/big-buck-bunny-test.mp4",
            caption="test",
            status="ready",
            youtube_video_id="jHw9-Bc1Ps8",   # already published on YouTube
            error_message="no IG/FB/TikTok/YouTube credentials set",  # stale
        ))
        await s.commit()

    # Run the publish coroutine directly (no broker needed).
    from backend.tasks.content_engine_tasks import _publish_reel
    result = await _publish_reel(reel_id)

    assert result["status"] == "published", f"expected 'published', got {result['status']!r}"
    assert result.get("youtube") == {}, "yt_result should be empty (idempotent skip-if-done)"

    async with AsyncSessionLocal() as s:
        from sqlalchemy import select
        r = await s.execute(select(ReelQueueItem).where(ReelQueueItem.id == reel_id))
        row = r.scalar_one()
        assert row.status == "published"
        assert row.error_message is None, (
            f"stale error_message not cleared: {row.error_message!r}"
        )
        assert row.youtube_video_id == "jHw9-Bc1Ps8"

    await engine.dispose()
