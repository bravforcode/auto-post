"""Tests for FacebookPublisher."""
import pytest


@pytest.fixture(autouse=True)
def _clear_facebook_env(monkeypatch):
    for k in ("META_PAGE_TOKEN", "META_PAGE_ID"):
        monkeypatch.delenv(k, raising=False)


def test_facebook_publisher_dry_run():
    from backend.app.social.facebook_publisher import FacebookPublisher
    from backend.app.social.publisher import ContentPayload
    pub = FacebookPublisher()
    payload = ContentPayload(
        text="hello world", hashtags=["#foo"], media_path=None,
        media_type="none", cta_url=None,
    )
    result = pub.post(payload, live=False)
    assert result.platform == "facebook"
    assert result.success is False
    assert "dry" in (result.error or "").lower()


def test_facebook_publisher_no_creds_when_live():
    from backend.app.social.facebook_publisher import FacebookPublisher
    from backend.app.social.publisher import ContentPayload
    pub = FacebookPublisher()
    payload = ContentPayload(
        text="x", hashtags=[], media_path=None, media_type="none", cta_url=None,
    )
    result = pub.post(payload, live=True)
    assert result.success is False
    assert "missing" in (result.error or "").lower()


def test_facebook_publisher_name():
    from backend.app.social.facebook_publisher import FacebookPublisher
    assert FacebookPublisher().name == "facebook"


def test_facebook_publisher_get_metrics_no_creds():
    from backend.app.social.facebook_publisher import FacebookPublisher
    assert FacebookPublisher().get_metrics("any") == {}


def test_facebook_publisher_delete_no_creds():
    from backend.app.social.facebook_publisher import FacebookPublisher
    assert FacebookPublisher().delete("any") is False