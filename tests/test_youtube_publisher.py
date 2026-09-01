"""Test YouTube publisher (wraps existing pipeline)."""
import os


def test_youtube_publisher_dry_run():
    from backend.app.social.youtube_publisher import YouTubePublisher
    from backend.app.social.publisher import ContentPayload
    pub = YouTubePublisher()
    payload = ContentPayload(
        text="hello", hashtags=["#a"], media_path="/tmp/fake.mp4",
        media_type="video", cta_url=None, title="t", description="d",
    )
    result = pub.post(payload, live=False)
    assert result.platform == "youtube"
    assert result.success is False
    assert "dry" in (result.error or "").lower()


def test_youtube_publisher_no_creds_when_live():
    """No YOUTUBE_* env vars -> error message mentions missing creds."""
    from backend.app.social.youtube_publisher import YouTubePublisher
    from backend.app.social.publisher import ContentPayload
    pub = YouTubePublisher()
    payload = ContentPayload(
        text="x", hashtags=[], media_path="/tmp/fake.mp4", media_type="video", cta_url=None,
    )
    # Ensure no YOUTUBE_CLIENT_ID (test runner may not have it)
    os.environ.pop("YOUTUBE_CLIENT_ID", None)
    result = pub.post(payload, live=True)
    assert result.success is False
    assert "missing" in (result.error or "").lower()


def test_youtube_publisher_name():
    from backend.app.social.youtube_publisher import YouTubePublisher
    assert YouTubePublisher().name == "youtube"


def test_youtube_publisher_get_metrics_no_creds():
    from backend.app.social.youtube_publisher import YouTubePublisher
    os.environ.pop("YOUTUBE_CLIENT_ID", None)
    assert YouTubePublisher().get_metrics("any") == {}


def test_youtube_publisher_delete_no_creds():
    from backend.app.social.youtube_publisher import YouTubePublisher
    os.environ.pop("YOUTUBE_CLIENT_ID", None)
    assert YouTubePublisher().delete("any") is False
