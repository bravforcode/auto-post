"""Tests for ThreadsPublisher."""
import pytest


@pytest.fixture(autouse=True)
def _clear_threads_env(monkeypatch):
    for k in ("THREADS_ACCESS_TOKEN", "THREADS_USER_ID"):
        monkeypatch.delenv(k, raising=False)


def test_threads_publisher_dry_run():
    from backend.app.social.threads_publisher import ThreadsPublisher
    from backend.app.social.publisher import ContentPayload
    pub = ThreadsPublisher()
    payload = ContentPayload(
        text="hi", hashtags=["#th"], media_path=None,
        media_type="none", cta_url=None,
    )
    result = pub.post(payload, live=False)
    assert result.platform == "threads"
    assert result.success is False
    assert "dry" in (result.error or "").lower()


def test_threads_publisher_no_creds_when_live():
    from backend.app.social.threads_publisher import ThreadsPublisher
    from backend.app.social.publisher import ContentPayload
    pub = ThreadsPublisher()
    payload = ContentPayload(
        text="x", hashtags=[], media_path=None,
        media_type="none", cta_url=None,
    )
    result = pub.post(payload, live=True)
    assert result.success is False
    assert "missing" in (result.error or "").lower()


def test_threads_publisher_name():
    from backend.app.social.threads_publisher import ThreadsPublisher
    assert ThreadsPublisher().name == "threads"


def test_threads_publisher_get_metrics_no_creds():
    from backend.app.social.threads_publisher import ThreadsPublisher
    assert ThreadsPublisher().get_metrics("any") == {}


def test_threads_publisher_delete_no_creds():
    from backend.app.social.threads_publisher import ThreadsPublisher
    assert ThreadsPublisher().delete("any") is False