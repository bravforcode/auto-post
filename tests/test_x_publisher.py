"""Tests for XPublisher."""
import pytest


@pytest.fixture(autouse=True)
def _clear_x_env(monkeypatch):
    for k in ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET"):
        monkeypatch.delenv(k, raising=False)


def test_x_publisher_dry_run():
    from backend.app.social.x_publisher import XPublisher
    from backend.app.social.publisher import ContentPayload
    pub = XPublisher()
    payload = ContentPayload(
        text="hi", hashtags=["#x"], media_path=None,
        media_type="none", cta_url=None,
    )
    result = pub.post(payload, live=False)
    assert result.platform == "x"
    assert result.success is False
    assert "dry" in (result.error or "").lower()


def test_x_publisher_no_creds_when_live():
    from backend.app.social.x_publisher import XPublisher
    from backend.app.social.publisher import ContentPayload
    pub = XPublisher()
    payload = ContentPayload(
        text="x", hashtags=[], media_path=None,
        media_type="none", cta_url=None,
    )
    result = pub.post(payload, live=True)
    assert result.success is False
    assert "missing" in (result.error or "").lower()


def test_x_publisher_name():
    from backend.app.social.x_publisher import XPublisher
    assert XPublisher().name == "x"


def test_x_publisher_get_metrics_no_creds():
    from backend.app.social.x_publisher import XPublisher
    assert XPublisher().get_metrics("any") == {}


def test_x_publisher_delete_no_creds():
    from backend.app.social.x_publisher import XPublisher
    assert XPublisher().delete("any") is False