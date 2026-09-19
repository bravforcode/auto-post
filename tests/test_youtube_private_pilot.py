"""Regression coverage for the controlled private-YouTube pilot contract."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


@pytest.fixture
def pilot_settings(tmp_path):
    """Temporarily install a fully valid, isolated pilot configuration."""
    from backend.app import config as cfg

    previous = cfg.settings

    def configure(**overrides):
        values = {
            "pilot_mode": True,
            "pilot_test_asset_dir": str(tmp_path),
            "youtube_privacy_status": "private",
            "youtube_daily_upload_cap": 4,
            "pilot_retention_days": 14,
            "pilot_metadata_marker": "TEST PILOT",
            "youtube_client_id": "client-id",
            "youtube_client_secret": "client-secret",
            "youtube_refresh_token": "refresh-token",
        }
        values.update(overrides)
        cfg.settings = cfg.Settings(_env_file=None, **values)
        return cfg.settings

    yield configure
    cfg.settings = previous


def test_pilot_rejects_non_private_configuration(tmp_path):
    from backend.app.config import Settings

    with pytest.raises(ValidationError, match="YOUTUBE_PRIVACY_STATUS=private"):
        Settings(
            _env_file=None,
            pilot_mode=True,
            pilot_test_asset_dir=str(tmp_path),
            youtube_privacy_status="public",
        )


def test_secret_file_is_used_only_when_plain_value_is_absent(monkeypatch, tmp_path):
    from backend.app.config import Settings

    secret = tmp_path / "smtp-password"
    secret.write_text("from-file\n", encoding="utf-8")
    monkeypatch.setenv("SMTP_PASSWORD_FILE", str(secret))
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)
    assert Settings(_env_file=None).smtp_password == "from-file"

    monkeypatch.setenv("SMTP_PASSWORD", "plain-env-wins")
    assert Settings(_env_file=None).smtp_password == "plain-env-wins"


def test_imported_settings_reference_sees_a_test_replacement():
    from backend.app import config as cfg
    from backend.app.config import settings as imported_settings

    previous = cfg.settings
    try:
        cfg.settings = cfg.Settings(_env_file=None, env="production", tenant_mode="single", jwt_secret="test-secret-0123456789abcdef0123456789")
        assert imported_settings.env == "production"
        assert len(imported_settings.jwt_secret.encode("utf-8")) >= 32
    finally:
        cfg.settings = previous


def test_only_regular_assets_below_pilot_root_are_accepted(pilot_settings, tmp_path):
    from backend.app.pilot import PilotSafetyError, allowed_asset_path

    pilot_settings()
    asset = tmp_path / "owned-clip.mp4"
    asset.write_bytes(b"pilot-video")
    assert allowed_asset_path(asset) == asset.resolve()

    outside = tmp_path.parent / "not-allowlisted.mp4"
    outside.write_bytes(b"not-pilot")
    with pytest.raises(PilotSafetyError, match="outside|escapes"):
        allowed_asset_path(outside)
    with pytest.raises(PilotSafetyError, match="traversal"):
        allowed_asset_path("../not-allowlisted.mp4")


def test_pilot_rejects_a_symlink_even_when_its_target_is_in_root(pilot_settings, tmp_path):
    from backend.app.pilot import PilotSafetyError, allowed_asset_path

    pilot_settings()
    target = tmp_path / "owned-clip.mp4"
    target.write_bytes(b"pilot-video")
    link = tmp_path / "clip-link.mp4"
    try:
        link.symlink_to(target)
    except OSError as exc:
        pytest.skip(f"symlink creation unavailable: {exc}")

    with pytest.raises(PilotSafetyError, match="symlink"):
        allowed_asset_path(link)


@pytest.mark.anyio
async def test_pilot_refuses_url_uploads_and_non_private_metadata(pilot_settings, tmp_path):
    from backend.app.integrations.youtube import YouTubeClient, _safe_privacy

    pilot_settings()
    with pytest.raises(RuntimeError, match="non-private"):
        _safe_privacy("unlisted")
    with pytest.raises(RuntimeError, match="allowlisted local asset"):
        await YouTubeClient().upload_from_url("https://example.test/clip.mp4", title="test")


@pytest.mark.anyio
async def test_enqueue_cap_is_enforced_before_a_fifth_pilot_record(pilot_settings, tmp_path):
    from backend.app.pilot import PilotSafetyError, create_pilot_record
    from backend.models.social import PilotUpload

    pilot_settings(youtube_daily_upload_cap=1)
    first = tmp_path / "first.mp4"
    second = tmp_path / "second.mp4"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    engine = create_async_engine("sqlite+aiosqlite://")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(PilotUpload.__table__.create)
        async with sessions() as session:
            await create_pilot_record(
                session, reel_id="reel-one", source_asset=first, caption="First"
            )
            await session.commit()
        async with sessions() as session:
            with pytest.raises(PilotSafetyError, match="daily cap"):
                await create_pilot_record(
                    session, reel_id="reel-two", source_asset=second, caption="Second"
                )
    finally:
        await engine.dispose()


@pytest.mark.anyio
async def test_late_pilot_publish_reserves_the_actual_publish_day(pilot_settings, tmp_path):
    """Approved assets from yesterday cannot bypass today's four-per-day cap."""
    from backend.app.pilot import PilotSafetyError, asset_sha256, ensure_publish_allowed
    from backend.models.social import PilotUpload

    pilot_settings(youtube_daily_upload_cap=1)
    late = tmp_path / "late.mp4"
    today_reserved = tmp_path / "today.mp4"
    late.write_bytes(b"late")
    today_reserved.write_bytes(b"today")
    now = datetime.now(UTC)
    engine = create_async_engine("sqlite+aiosqlite://")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(PilotUpload.__table__.create)
        async with sessions() as session:
            session.add_all(
                [
                    PilotUpload(
                        id="late-record",
                        reel_id="late-reel",
                        source_asset=str(late.resolve()),
                        asset_sha256=asset_sha256(late),
                        upload_day=(now - timedelta(days=1)).date(),
                        title="[TEST PILOT] Late",
                        metadata_marker="TEST PILOT",
                        status="approved",
                        expires_at=now + timedelta(days=14),
                    ),
                    PilotUpload(
                        id="today-record",
                        reel_id="today-reel",
                        source_asset=str(today_reserved.resolve()),
                        asset_sha256=asset_sha256(today_reserved),
                        upload_day=now.date(),
                        title="[TEST PILOT] Today",
                        metadata_marker="TEST PILOT",
                        status="created",
                        expires_at=now + timedelta(days=14),
                    ),
                ]
            )
            await session.commit()
        async with sessions() as session:
            with pytest.raises(PilotSafetyError, match="daily cap"):
                await ensure_publish_allowed(session, "late-reel", str(late))
    finally:
        await engine.dispose()


@pytest.mark.anyio
async def test_expired_unpublished_pilot_asset_is_cleaned_too(pilot_settings, monkeypatch, tmp_path):
    """Retention applies to a record even if it never reached YouTube."""
    from backend.app.tasks import pilot_cleanup
    from backend.models.social import ApprovalAuditLog, PilotUpload

    pilot_settings()
    asset = tmp_path / "expired.mp4"
    asset.write_bytes(b"pilot-video")
    engine = create_async_engine("sqlite+aiosqlite://")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(PilotUpload.__table__.create)
            await connection.run_sync(ApprovalAuditLog.__table__.create)
        async with sessions() as session:
            session.add(
                PilotUpload(
                    id="expired-record",
                    reel_id="expired-reel",
                    source_asset=str(asset.resolve()),
                    asset_sha256="0" * 64,
                    upload_day=datetime.now(UTC).date(),
                    title="[TEST PILOT] Expired",
                    metadata_marker="TEST PILOT",
                    status="created",
                    expires_at=datetime.now(UTC) - timedelta(seconds=1),
                )
            )
            await session.commit()

        monkeypatch.setattr(pilot_cleanup, "AsyncSessionLocal", sessions)
        assert await pilot_cleanup.cleanup_expired_pilot_uploads() == 1
        assert not asset.exists()
        async with sessions() as session:
            assert await session.get(PilotUpload, "expired-record") is None
            audits = (await session.execute(select(ApprovalAuditLog))).scalars().all()
            assert len(audits) == 1
            assert audits[0].action == "cleanup_delete"
    finally:
        await engine.dispose()
