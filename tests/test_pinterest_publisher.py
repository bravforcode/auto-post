"""Tests for PinterestPublisher."""
import pytest


@pytest.fixture(autouse=True)
def _clear_pinterest_env(monkeypatch):
    for k in ("PINTEREST_ACCESS_TOKEN", "PINTEREST_BOARD_ID"):
        monkeypatch.delenv(k, raising=False)


def test_pinterest_publisher_dry_run():
    from backend.app.social.pinterest_publisher import PinterestPublisher
    from backend.app.social.publisher import ContentPayload
    pub = PinterestPublisher()
    payload = ContentPayload(
        text="hi", hashtags=["#pin"], media_path="https://example.com/p.jpg",
        media_type="image", cta_url=None, title="board",
    )
    result = pub.post(payload, live=False)
    assert result.platform == "pinterest"
    assert result.success is False
    assert "dry" in (result.error or "").lower()


def test_pinterest_publisher_no_creds_when_live():
    from backend.app.social.pinterest_publisher import PinterestPublisher
    from backend.app.social.publisher import ContentPayload
    pub = PinterestPublisher()
    payload = ContentPayload(
        text="x", hashtags=[], media_path="https://example.com/p.jpg",
        media_type="image", cta_url=None,
    )
    result = pub.post(payload, live=True)
    assert result.success is False
    assert "missing" in (result.error or "").lower()


def test_pinterest_publisher_name():
    from backend.app.social.pinterest_publisher import PinterestPublisher
    assert PinterestPublisher().name == "pinterest"


def test_pinterest_publisher_requires_image_media(monkeypatch):
    """Pinterest is image-only. Video/no-media must be rejected before hitting the API."""
    from backend.app.social.pinterest_publisher import PinterestPublisher
    from backend.app.social.publisher import ContentPayload
    monkeypatch.setenv("PINTEREST_ACCESS_TOKEN", "fake")
    monkeypatch.setenv("PINTEREST_BOARD_ID", "fake-board")
    pub = PinterestPublisher()
    payload = ContentPayload(
        text="x", hashtags=[], media_path="https://example.com/v.mp4",
        media_type="video", cta_url=None,
    )
    result = pub.post(payload, live=True)
    assert result.success is False
    assert "image" in (result.error or "").lower()


def test_pinterest_publisher_get_metrics_no_creds():
    from backend.app.social.pinterest_publisher import PinterestPublisher
    assert PinterestPublisher().get_metrics("any") == {}