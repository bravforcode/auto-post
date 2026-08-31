"""Tests for InstagramPublisher."""
import pytest


@pytest.fixture(autouse=True)
def _clear_instagram_env(monkeypatch):
    for k in ("META_PAGE_TOKEN", "IG_USER_ID"):
        monkeypatch.delenv(k, raising=False)


def test_instagram_publisher_dry_run():
    from backend.app.social.instagram_publisher import InstagramPublisher
    from backend.app.social.publisher import ContentPayload
    pub = InstagramPublisher()
    payload = ContentPayload(
        text="hi", hashtags=["#ig"], media_path="https://example.com/i.jpg",
        media_type="image", cta_url=None,
    )
    result = pub.post(payload, live=False)
    assert result.platform == "instagram"
    assert result.success is False
    assert "dry" in (result.error or "").lower()


def test_instagram_publisher_no_creds_when_live():
    from backend.app.social.instagram_publisher import InstagramPublisher
    from backend.app.social.publisher import ContentPayload
    pub = InstagramPublisher()
    payload = ContentPayload(
        text="x", hashtags=[], media_path="https://example.com/i.jpg",
        media_type="image", cta_url=None,
    )
    result = pub.post(payload, live=True)
    assert result.success is False
    assert "missing" in (result.error or "").lower()


def test_instagram_publisher_name():
    from backend.app.social.instagram_publisher import InstagramPublisher
    assert InstagramPublisher().name == "instagram"


def test_instagram_publisher_get_metrics_no_creds():
    from backend.app.social.instagram_publisher import InstagramPublisher
    assert InstagramPublisher().get_metrics("any") == {}


def test_instagram_publisher_delete_no_creds():
    from backend.app.social.instagram_publisher import InstagramPublisher
    assert InstagramPublisher().delete("any") is False