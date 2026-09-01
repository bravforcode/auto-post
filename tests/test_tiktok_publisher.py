"""Tests for TikTokPublisher."""
import pytest


@pytest.fixture(autouse=True)
def _clear_tiktok_env(monkeypatch):
    for k in ("TIKTOK_ACCESS_TOKEN", "TIKTOK_OPEN_ID"):
        monkeypatch.delenv(k, raising=False)


def test_tiktok_publisher_dry_run():
    from backend.app.social.tiktok_publisher import TikTokPublisher
    from backend.app.social.publisher import ContentPayload
    pub = TikTokPublisher()
    payload = ContentPayload(
        text="hi", hashtags=["#tt"], media_path="https://example.com/v.mp4",
        media_type="video", cta_url=None, title="hello",
    )
    result = pub.post(payload, live=False)
    assert result.platform == "tiktok"
    assert result.success is False
    assert "dry" in (result.error or "").lower()


def test_tiktok_publisher_no_creds_when_live():
    from backend.app.social.tiktok_publisher import TikTokPublisher
    from backend.app.social.publisher import ContentPayload
    pub = TikTokPublisher()
    payload = ContentPayload(
        text="x", hashtags=[], media_path="https://example.com/v.mp4",
        media_type="video", cta_url=None,
    )
    result = pub.post(payload, live=True)
    assert result.success is False
    assert "missing" in (result.error or "").lower()


def test_tiktok_publisher_name():
    from backend.app.social.tiktok_publisher import TikTokPublisher
    assert TikTokPublisher().name == "tiktok"


def test_tiktok_publisher_requires_video_media(monkeypatch):
    """Even with creds, an image-only payload must be rejected before hitting the API."""
    from backend.app.social.tiktok_publisher import TikTokPublisher
    from backend.app.social.publisher import ContentPayload
    monkeypatch.setenv("TIKTOK_ACCESS_TOKEN", "fake")
    monkeypatch.setenv("TIKTOK_OPEN_ID", "fake-open-id")
    pub = TikTokPublisher()
    payload = ContentPayload(
        text="x", hashtags=[], media_path="https://example.com/i.jpg",
        media_type="image", cta_url=None,
    )
    result = pub.post(payload, live=True)
    assert result.success is False
    assert "video" in (result.error or "").lower()


def test_tiktok_publisher_get_metrics_no_creds():
    from backend.app.social.tiktok_publisher import TikTokPublisher
    assert TikTokPublisher().get_metrics("any") == {}