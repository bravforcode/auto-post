from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend.app.database import AsyncSessionLocal, Base, engine
from backend.models.publish_attempt import PublishAttempt
from backend.services.publish_attempts import (
    claim_publish_dispatch,
    classify_provider_outcome,
    finish_publish_attempt,
)


async def _ensure_tables() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


def test_duplicate_dispatch_claim_creates_one_attempt() -> None:
    async def scenario() -> None:
        await _ensure_tables()
        first, second = await asyncio.gather(
            claim_publish_dispatch("social_post", "post-once", "facebook"),
            claim_publish_dispatch("social_post", "post-once", "facebook"),
        )
        claims = [item for item in (first, second) if item.dispatch]
        assert len(claims) == 1
        async with AsyncSessionLocal() as db:
            rows = (await db.execute(
                select(PublishAttempt).where(
                    PublishAttempt.entity_type == "social_post",
                    PublishAttempt.entity_id == "post-once",
                )
            )).scalars().all()
        assert len(rows) == 1
        assert rows[0].status == "dispatching"

    asyncio.run(scenario())


def test_failed_attempt_can_be_reclaimed_with_incremented_count() -> None:
    async def scenario() -> None:
        await _ensure_tables()
        first = await claim_publish_dispatch("reel", "reel-retry", "youtube")
        assert first.dispatch is True
        async with AsyncSessionLocal() as db:
            row = (await db.execute(select(PublishAttempt).where(PublishAttempt.id == first.attempt_id))).scalar_one()
            row.status = "failed"
            await db.commit()
        second = await claim_publish_dispatch("reel", "reel-retry", "youtube")
        assert second.dispatch is True
        assert second.attempt_id == first.attempt_id
        async with AsyncSessionLocal() as db:
            row = (await db.execute(select(PublishAttempt).where(PublishAttempt.id == first.attempt_id))).scalar_one()
        assert row.status == "dispatching"
        assert row.attempt_count == 2

    asyncio.run(scenario())


def test_stale_running_attempt_can_be_reclaimed_after_worker_loss() -> None:
    async def scenario() -> None:
        await _ensure_tables()
        first = await claim_publish_dispatch("reel", "reel-stale", "youtube")
        assert first.dispatch is True
        async with AsyncSessionLocal() as db:
            row = (await db.execute(select(PublishAttempt).where(PublishAttempt.id == first.attempt_id))).scalar_one()
            row.status = "running"
            row.started_at = datetime.now(UTC) - timedelta(minutes=10)
            row.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
            await db.commit()
        second = await claim_publish_dispatch("reel", "reel-stale", "youtube")
        assert second.dispatch is True
        assert second.attempt_id == first.attempt_id
        assert second.attempt_count == 2

    asyncio.run(scenario())


def test_stale_dispatching_attempt_can_be_reclaimed_after_queue_loss() -> None:
    async def scenario() -> None:
        await _ensure_tables()
        first = await claim_publish_dispatch("reel", "reel-dispatch-loss", "youtube")
        assert first.dispatch is True
        async with AsyncSessionLocal() as db:
            row = (await db.execute(select(PublishAttempt).where(PublishAttempt.id == first.attempt_id))).scalar_one()
            row.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
            await db.commit()

        second = await claim_publish_dispatch("reel", "reel-dispatch-loss", "youtube")
        assert second.dispatch is True
        assert second.attempt_id == first.attempt_id
        assert second.attempt_count == 2
        async with AsyncSessionLocal() as db:
            row = (await db.execute(select(PublishAttempt).where(PublishAttempt.id == first.attempt_id))).scalar_one()
        assert row.status == "dispatching"
        assert row.lease_expires_at is not None
        assert row.lease_expires_at.replace(tzinfo=UTC) > datetime.now(UTC)

    asyncio.run(scenario())


def test_reconciler_closes_expired_running_attempts() -> None:
    async def scenario() -> None:
        from backend.models.social import SocialPost  # noqa: F401 - register related table for fixture bootstrap

        await _ensure_tables()
        first = await claim_publish_dispatch("social_post", "post-reconcile", "facebook")
        assert first.dispatch is True
        async with AsyncSessionLocal() as db:
            row = (await db.execute(select(PublishAttempt).where(PublishAttempt.id == first.attempt_id))).scalar_one()
            row.status = "running"
            row.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
            await db.commit()

        from backend.tasks.publish_reconciliation import reconcile_stale_publish_attempts

        assert await reconcile_stale_publish_attempts() == 1
        async with AsyncSessionLocal() as db:
            row = (await db.execute(select(PublishAttempt).where(PublishAttempt.id == first.attempt_id))).scalar_one()
        assert row.status == "failed"
        assert row.error_code == "LEASE_EXPIRED"
        assert row.lease_expires_at is None

    asyncio.run(scenario())


def test_reconciler_closes_expired_dispatching_attempts() -> None:
    async def scenario() -> None:
        await _ensure_tables()
        first = await claim_publish_dispatch("social_post", "post-dispatch-loss", "facebook")
        assert first.dispatch is True
        async with AsyncSessionLocal() as db:
            row = (await db.execute(select(PublishAttempt).where(PublishAttempt.id == first.attempt_id))).scalar_one()
            row.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
            await db.commit()

        from backend.tasks.publish_reconciliation import reconcile_stale_publish_attempts

        assert await reconcile_stale_publish_attempts() == 1
        async with AsyncSessionLocal() as db:
            row = (await db.execute(select(PublishAttempt).where(PublishAttempt.id == first.attempt_id))).scalar_one()
        assert row.status == "failed"
        assert row.error_code == "DISPATCH_LEASE_EXPIRED"
        assert row.lease_expires_at is None

    asyncio.run(scenario())


def test_provider_outcome_preserves_partial_external_success() -> None:
    assert classify_provider_outcome(
        external_ids=["ig-123", None, None, None],
        provider_error=True,
    ) == "partial"
    assert classify_provider_outcome(
        external_ids=[None, None, None, None],
        provider_error=True,
    ) == "failed"
    assert classify_provider_outcome(
        external_ids=[None, None, None, None],
        provider_error=False,
    ) == "manual_required"


def test_publish_error_summary_does_not_persist_provider_response_body() -> None:
    from backend.tasks.content_engine_tasks import _safe_publish_error

    summary = _safe_publish_error({
        "ok": False,
        "http_status": 401,
        "response": {"error": {"message": "token=super-secret"}},
        "raw_text": "Authorization: Bearer super-secret",
    })
    assert summary == "provider rejected (auth, HTTP 401)"
    assert "super-secret" not in summary


def test_publish_task_result_is_safe_to_store_in_celery_backend() -> None:
    from backend.tasks.content_engine_tasks import _safe_publish_result

    safe = _safe_publish_result({
        "ok": False,
        "http_status": 401,
        "category": "auth",
        "response": {"error": {"message": "token=super-secret"}},
        "raw_text": "Authorization: Bearer super-secret",
    })
    assert safe == {"ok": False, "http_status": 401, "category": "auth"}
    assert "super-secret" not in str(safe)

    receipt = _safe_publish_result({"id": "ig-123", "error": {"token": "super-secret"}})
    assert receipt == {"ok": True, "category": "unknown", "external_id": "ig-123"}
    assert "super-secret" not in str(receipt)


def test_publish_task_result_rejects_untrusted_external_receipt() -> None:
    from backend.tasks.content_engine_tasks import _safe_publish_result

    untrusted_id = "provider-secret-material-123456789012345678901234"
    safe = _safe_publish_result({
        "ok": True,
        "response": {"id": untrusted_id},
    })

    assert safe["ok"] is False
    assert "external_id" not in safe
    assert untrusted_id not in str(safe)


def test_finish_publish_attempt_rejects_untrusted_external_id() -> None:
    async def scenario() -> None:
        await _ensure_tables()
        key = f"publish-attempt-untrusted-{uuid.uuid4().hex}"
        claimed = await claim_publish_dispatch(
            "social_post",
            key,
            "facebook",
        )
        assert claimed.dispatch is True
        untrusted_id = "https://provider.example/receipt?token=synthetic-secret"
        async with AsyncSessionLocal() as db:
            await finish_publish_attempt(
                claimed.attempt_id,
                status="succeeded",
                db=db,
                external_id=untrusted_id,
                response_metadata={"external_id": untrusted_id},
            )
            row = (await db.execute(
                select(PublishAttempt).where(PublishAttempt.id == claimed.attempt_id)
            )).scalar_one()

        assert row.external_id is None
        assert row.status in {"failed", "manual_required"}
        assert untrusted_id not in str(row.response_metadata)

    asyncio.run(scenario())


def test_social_task_does_not_persist_invalid_provider_id(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.app import config as cfg
    from backend.models.social import SocialPost
    from backend.tasks.content_engine_tasks import _publish_social

    cfg.reset_settings(
        env="development",
        jwt_secret="publish-attempt-test-secret-" + "x" * 32,
        tenant_mode="single",
    )
    post_id = str(uuid.uuid4())
    untrusted_id = "https://provider.example/receipt?token=synthetic-secret"

    async def scenario() -> None:
        await _ensure_tables()
        async with AsyncSessionLocal() as db:
            db.add(
                SocialPost(
                    id=post_id,
                    site="site_a",
                    channel="facebook",
                    body="body",
                    status="approved",
                )
            )
            await db.commit()

        monkeypatch.setattr(
            "automation.meta_poster.post_to_page",
            lambda _body: {"ok": True, "response": {"id": untrusted_id}},
        )
        result = await _publish_social(post_id)

        async with AsyncSessionLocal() as db:
            post = (await db.execute(
                select(SocialPost).where(SocialPost.id == post_id)
            )).scalar_one()
            attempt = (await db.execute(
                select(PublishAttempt).where(PublishAttempt.entity_id == post_id)
            )).scalar_one()

        assert result["status"] == "manual_required"
        assert post.meta_post_id is None
        assert attempt.external_id is None
        assert attempt.status == "manual_required"
        assert untrusted_id not in str(result)

    asyncio.run(scenario())


def test_reel_task_rejects_invalid_receipt_even_with_valid_provider_receipt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.app import config as cfg
    from backend.app.integrations.tiktok import TikTokClient
    from backend.agents.social.instagram_agent import InstagramAgent
    from backend.models.social import ReelQueueItem
    from backend.tasks.content_engine_tasks import _publish_reel

    cfg.reset_settings(
        env="development",
        jwt_secret="reel-receipt-test-secret-" + "x" * 32,
        tenant_mode="single",
        pilot_mode=False,
        tiktok_access_token="test-tiktok-token",
    )
    monkeypatch.setenv("IG_USER_ID", "test-instagram-user")
    monkeypatch.delenv("META_PAGE_TOKEN", raising=False)
    monkeypatch.delenv("META_PAGE_ID", raising=False)
    reel_id = str(uuid.uuid4())
    untrusted_id = "https://provider.example/receipt?token=synthetic-secret"

    async def fake_instagram_publish(*_args, **_kwargs):
        return {"id": "ig-valid"}

    async def fake_tiktok_publish(*_args, **_kwargs):
        return {"publish_id": untrusted_id}

    monkeypatch.setattr(InstagramAgent, "post_reel", fake_instagram_publish)
    monkeypatch.setattr(TikTokClient, "publish_from_url", fake_tiktok_publish)

    async def scenario() -> None:
        await _ensure_tables()
        async with AsyncSessionLocal() as db:
            db.add(
                ReelQueueItem(
                    id=reel_id,
                    tenant_id=None,
                    clip_path="reel.mp4",
                    public_url="https://example.test/reel.mp4",
                    caption="caption",
                    status="ready",
                )
            )
            await db.commit()

        result = await _publish_reel(reel_id)

        async with AsyncSessionLocal() as db:
            reel = (await db.execute(
                select(ReelQueueItem).where(ReelQueueItem.id == reel_id)
            )).scalar_one()
            attempt = (await db.execute(
                select(PublishAttempt).where(PublishAttempt.entity_id == reel_id)
            )).scalar_one()

        assert result["status"] in {"failed", "manual_required"}
        assert reel.status in {"failed", "manual_required"}
        assert reel.ig_media_id == "ig-valid"
        assert reel.tiktok_publish_id is None
        assert attempt.external_id == "ig-valid"
        assert untrusted_id not in str(attempt.response_metadata)
        assert untrusted_id not in str(result)
        assert "external_id" not in str(result["tiktok"])

        async with AsyncSessionLocal() as db:
            stored_attempt = await db.get(PublishAttempt, attempt.id)
            stored_reel = await db.get(ReelQueueItem, reel.id)
            if stored_attempt is not None:
                await db.delete(stored_attempt)
            if stored_reel is not None:
                await db.delete(stored_reel)
            await db.commit()

    asyncio.run(scenario())


def test_pilot_reel_invalid_receipt_never_requeues_or_persists(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    from backend.app import config as cfg
    from backend.app.integrations.youtube import YouTubeClient
    from backend.app.pilot import asset_sha256
    from backend.models.social import PilotUpload, ReelQueueItem
    from backend.tasks.content_engine_tasks import _publish_reel

    cfg.reset_settings(
        env="development",
        jwt_secret="pilot-receipt-test-secret-" + "x" * 32,
        tenant_mode="single",
        pilot_mode=True,
        pilot_test_asset_dir=str(tmp_path),
        youtube_privacy_status="private",
        youtube_daily_upload_cap=4,
        pilot_retention_days=14,
        pilot_metadata_marker="TEST PILOT",
        youtube_client_id="test-client-id",
        youtube_client_secret="test-client-secret",
        youtube_refresh_token="test-refresh-token",
    )
    asset = tmp_path / "pilot-reel.mp4"
    asset.write_bytes(b"pilot-reel")
    reel_id = str(uuid.uuid4())
    untrusted_id = "https://provider.example/receipt?token=synthetic-secret"

    async def fake_upload(*_args, **_kwargs):
        return {"video_id": untrusted_id}

    async def fake_alert(*_args, **_kwargs):
        return None

    monkeypatch.setattr(YouTubeClient, "upload_file", fake_upload)
    monkeypatch.setattr("backend.app.notifications.send_alert_async", fake_alert)

    async def scenario() -> None:
        await _ensure_tables()
        now = datetime.now(UTC)
        async with AsyncSessionLocal() as db:
            db.add(
                ReelQueueItem(
                    id=reel_id,
                    tenant_id=None,
                    clip_path=str(asset),
                    caption="pilot caption",
                    status="ready",
                )
            )
            db.add(
                PilotUpload(
                    id=str(uuid.uuid4()),
                    reel_id=reel_id,
                    tenant_id=None,
                    source_asset=str(asset.resolve()),
                    asset_sha256=asset_sha256(asset),
                    upload_day=now.date(),
                    title="[TEST PILOT] pilot caption",
                    metadata_marker="TEST PILOT",
                    status="approved",
                    expires_at=now,
                )
            )
            await db.commit()

        with pytest.raises(ValueError, match="provider receipt rejected") as error:
            await _publish_reel(reel_id)

        async with AsyncSessionLocal() as db:
            reel = (await db.execute(
                select(ReelQueueItem).where(ReelQueueItem.id == reel_id)
            )).scalar_one()
            pilot = (await db.execute(
                select(PilotUpload).where(PilotUpload.reel_id == reel_id)
            )).scalar_one()
            attempt = (await db.execute(
                select(PublishAttempt).where(PublishAttempt.entity_id == reel_id)
            )).scalar_one()

        assert untrusted_id not in str(error.value)
        assert reel.status == "failed"
        assert reel.youtube_video_id is None
        assert pilot.youtube_video_id is None
        assert pilot.publish_result is None
        assert attempt.external_id is None
        assert untrusted_id not in str(attempt.response_metadata)

        async with AsyncSessionLocal() as db:
            stored_attempt = await db.get(PublishAttempt, attempt.id)
            stored_pilot = await db.get(PilotUpload, pilot.id)
            stored_reel = await db.get(ReelQueueItem, reel.id)
            if stored_attempt is not None:
                await db.delete(stored_attempt)
            if stored_pilot is not None:
                await db.delete(stored_pilot)
            if stored_reel is not None:
                await db.delete(stored_reel)
            await db.commit()

    asyncio.run(scenario())


def test_provider_external_ids_are_unique_per_provider() -> None:
    async def scenario() -> None:
        await _ensure_tables()
        async with AsyncSessionLocal() as db:
            db.add_all([
                PublishAttempt(
                    entity_type="social_post",
                    entity_id="post-external-1",
                    provider="facebook",
                    idempotency_key="social_post:post-external-1:facebook",
                    external_id="fb-duplicate",
                ),
                PublishAttempt(
                    entity_type="social_post",
                    entity_id="post-external-2",
                    provider="facebook",
                    idempotency_key="social_post:post-external-2:facebook",
                    external_id="fb-duplicate",
                ),
            ])
            with pytest.raises(IntegrityError):
                await db.commit()
            await db.rollback()

    asyncio.run(scenario())
