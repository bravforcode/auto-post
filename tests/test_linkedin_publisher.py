"""Tests for LinkedInPublisher."""
import pytest


@pytest.fixture(autouse=True)
def _clear_linkedin_env(monkeypatch):
    for k in ("LINKEDIN_ACCESS_TOKEN", "LINKEDIN_AUTHOR_URN"):
        monkeypatch.delenv(k, raising=False)


def test_linkedin_publisher_dry_run():
    from backend.app.social.linkedin_publisher import LinkedInPublisher
    from backend.app.social.publisher import ContentPayload
    pub = LinkedInPublisher()
    payload = ContentPayload(
        text="hi", hashtags=["#li"], media_path=None,
        media_type="none", cta_url=None,
    )
    result = pub.post(payload, live=False)
    assert result.platform == "linkedin"
    assert result.success is False
    assert "dry" in (result.error or "").lower()


def test_linkedin_publisher_no_creds_when_live():
    from backend.app.social.linkedin_publisher import LinkedInPublisher
    from backend.app.social.publisher import ContentPayload
    pub = LinkedInPublisher()
    payload = ContentPayload(
        text="x", hashtags=[], media_path=None,
        media_type="none", cta_url=None,
    )
    result = pub.post(payload, live=True)
    assert result.success is False
    assert "missing" in (result.error or "").lower()


def test_linkedin_publisher_name():
    from backend.app.social.linkedin_publisher import LinkedInPublisher
    assert LinkedInPublisher().name == "linkedin"


def test_linkedin_publisher_get_metrics_returns_empty_dict():
    """LinkedIn does not expose public insights; even with creds, return {}."""
    from backend.app.social.linkedin_publisher import LinkedInPublisher
    assert LinkedInPublisher().get_metrics("any") == {}


def test_linkedin_publisher_delete_no_creds():
    from backend.app.social.linkedin_publisher import LinkedInPublisher
    assert LinkedInPublisher().delete("any") is False