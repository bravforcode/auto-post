"""R2 media-service scaffold verification.

Covers:
- upload_to_r2 raises RuntimeError with explicit message when R2_* env
  is missing (caller cannot silently skip publishing)
- upload_to_r2 happy path is wired to boto3.client("s3", ...) and
  uploads to the configured bucket with the right ContentType
- Only the documented video/image extensions are accepted; everything
  else raises ValueError
- Key construction uses the configured key_prefix and the file's name
  (no path traversal — confined by `_confine_clip_path` in tasks, but
  this is the second line of defence)
"""
import os
from pathlib import Path
from unittest.mock import patch

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("ENV", "development")


@pytest.fixture
def fake_r2_settings():
    """Force settings to a known-good R2 config for happy-path tests."""
    from backend.app import config as cfg
    from backend.services import media_service

    new_settings = cfg.Settings(
        r2_account_id="fake-account",
        r2_access_key_id="AKIAFAKE",
        r2_secret_access_key="FAKE-SECRET",
        r2_bucket="test-bucket",
        r2_public_base_url="https://cdn.example.com",
        _env_file=None,
    )
    # media_service captured a module-level `settings` reference at import
    # time. Rebind both so the function under test sees the new instance.
    cfg.settings = new_settings
    media_service.settings = new_settings
    yield new_settings
    cfg.settings = cfg.Settings(_env_file=None)
    media_service.settings = cfg.settings


def test_upload_raises_when_r2_unconfigured(monkeypatch, tmp_path):
    """Without R2_* env, upload_to_r2 raises RuntimeError naming the
    missing variables — caller must NOT silently skip the upload."""
    from backend.app import config as cfg
    from backend.services import media_service
    from backend.services.media_service import upload_to_r2

    empty = cfg.Settings(
        r2_account_id="",
        r2_access_key_id="",
        r2_secret_access_key="",
        r2_bucket="",
        r2_public_base_url="",
        _env_file=None,
    )
    cfg.settings = empty
    media_service.settings = empty
    fake = tmp_path / "demo.mp4"
    fake.write_bytes(b"\x00" * 8)
    with pytest.raises(RuntimeError) as exc_info:
        upload_to_r2(fake)
    msg = str(exc_info.value)
    # All five env vars must be named
    for var in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY",
                "R2_BUCKET", "R2_PUBLIC_BASE_URL"):
        assert var in msg, f"missing env-var hint in error message: {msg}"


def test_upload_calls_boto3_with_configured_endpoint(fake_r2_settings, tmp_path):
    """Happy path: boto3.client('s3', endpoint_url=...) is called with
    the R2-shaped URL, and upload_file is invoked with the right bucket
    + key + ContentType."""
    from backend.services.media_service import upload_to_r2

    fake = tmp_path / "demo.mp4"
    fake.write_bytes(b"\x00" * 8)

    with patch("backend.services.media_service.boto3.client") as mock_client:
        client_instance = mock_client.return_value
        url = upload_to_r2(fake, key_prefix="clips")
        # Endpoint URL is the R2 account-specific shape
        called_endpoint = mock_client.call_args.kwargs["endpoint_url"]
        assert called_endpoint == "https://fake-account.r2.cloudflarestorage.com"
        # upload_file called with the bucket + key + ContentType
        upload_args = client_instance.upload_file.call_args
        assert upload_args.args[1] == "test-bucket"  # bucket
        assert upload_args.args[2] == "clips/demo.mp4"  # key
        assert upload_args.kwargs["ExtraArgs"]["ContentType"] == "video/mp4"
        # Returned URL is R2_PUBLIC_BASE_URL + key
        assert url == "https://cdn.example.com/clips/demo.mp4"


def test_upload_rejects_unsupported_extension(fake_r2_settings, tmp_path):
    """Only the allowlisted video/image extensions are accepted."""
    from backend.services.media_service import upload_to_r2

    fake = tmp_path / "malware.exe"
    fake.write_bytes(b"MZ")
    with pytest.raises(ValueError) as exc_info:
        upload_to_r2(fake)
    assert "unsupported media type" in str(exc_info.value).lower()


def test_upload_rejects_missing_file(fake_r2_settings, tmp_path):
    """FileNotFoundError if the local clip doesn't exist."""
    from backend.services.media_service import upload_to_r2

    ghost = tmp_path / "does-not-exist.mp4"
    with pytest.raises(FileNotFoundError):
        upload_to_r2(ghost)


def test_upload_strips_trailing_slash_from_public_base(fake_r2_settings, tmp_path):
    """R2_PUBLIC_BASE_URL with a trailing slash still produces a clean URL."""
    from backend.app import config as cfg
    from backend.services import media_service
    from backend.services.media_service import upload_to_r2

    cfg.settings.r2_public_base_url = "https://cdn.example.com/"  # trailing /
    media_service.settings = cfg.settings
    fake = tmp_path / "x.png"
    fake.write_bytes(b"\x89PNG")
    with patch("backend.services.media_service.boto3.client") as mock_client:
        url = upload_to_r2(fake, key_prefix="img")
        assert url == "https://cdn.example.com/img/x.png", (
            f"trailing slash should be stripped: got {url}"
        )


def test_video_extensions_all_accepted(fake_r2_settings, tmp_path):
    """Both .mp4 and .mov are in the allowlist."""
    from backend.services.media_service import upload_to_r2

    for ext, content_type in ((".mp4", "video/mp4"), (".mov", "video/quicktime")):
        fake = tmp_path / f"clip{ext}"
        fake.write_bytes(b"\x00" * 4)
        with patch("backend.services.media_service.boto3.client") as mock_client:
            client = mock_client.return_value
            upload_to_r2(fake)
            assert client.upload_file.call_args.kwargs["ExtraArgs"]["ContentType"] == content_type
