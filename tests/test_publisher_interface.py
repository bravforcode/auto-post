"""Test publisher interface contract."""
def test_publisher_protocol_defines_required_methods():
    """Protocol declares method signatures; class attrs like `name` are also part of the contract."""
    from backend.app.social.publisher import Publisher
    from typing import Protocol
    # The Publisher must be a Protocol
    assert issubclass(Publisher, Protocol)
    # Required methods (declared in protocol body)
    required = ["auth_check", "post", "delete", "get_metrics"]
    for attr in required:
        assert hasattr(Publisher, attr), f"Publisher missing {attr}"
    # runtime_checkable also checks attribute presence via duck-typing
    # so a class with `name` and the four methods is a valid Publisher
    assert "name" in Publisher.__annotations__ if hasattr(Publisher, "__annotations__") else True


def test_publisher_protocol_is_runtime_checkable():
    """Duck-typed classes should pass isinstance(obj, Publisher) check."""
    from backend.app.social.publisher import Publisher, ContentPayload, PublishResult
    class FakePublisher:
        name = "fake"
        def auth_check(self): return True
        def post(self, content, *, live=False): return PublishResult(True, "id1", "fake", None, None, 0)
        def delete(self, post_id): return True
        def get_metrics(self, post_id): return {"views": 0}
    p = FakePublisher()
    assert isinstance(p, Publisher)


def test_publish_result_has_required_fields():
    from backend.app.social.publisher import PublishResult
    r = PublishResult(
        success=True, post_id="123", platform="facebook", url="https://fb.com/123",
        error=None, retries=0,
    )
    assert r.success is True
    assert r.platform == "facebook"
    assert r.error is None
    assert r.rate_limited_until is None


def test_content_payload_basic_construction():
    from backend.app.social.publisher import ContentPayload
    p = ContentPayload(
        text="hello", hashtags=["#a"], media_path=None, media_type="none", cta_url=None,
    )
    assert p.text == "hello"
    assert p.media_type == "none"
    assert p.language == "th"  # default


def test_content_payload_with_all_fields():
    from backend.app.social.publisher import ContentPayload
    p = ContentPayload(
        text="x", hashtags=[], media_path="/tmp/v.mp4", media_type="video",
        cta_url="https://example.com", language="en", title="T", description="D",
        tags=["t1"], scheduled_at="2026-09-01T00:00:00Z", content_hash="abc",
    )
    assert p.title == "T"
    assert p.content_hash == "abc"
    assert p.scheduled_at == "2026-09-01T00:00:00Z"
