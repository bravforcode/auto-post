"""Test cross-platform content hash for dedup."""
import time


def test_content_hash_is_deterministic():
    from backend.app.social.content_hash import content_hash
    from backend.app.social.publisher import ContentPayload
    p = ContentPayload(text="hello", hashtags=["#a"], media_path=None, media_type="none", cta_url=None)
    assert content_hash(p) == content_hash(p)
    assert len(content_hash(p)) == 64


def test_content_hash_ignores_scheduled_at():
    """Hash is about the content, not when it will be published."""
    from backend.app.social.content_hash import content_hash
    from backend.app.social.publisher import ContentPayload
    p1 = ContentPayload(text="x", hashtags=[], media_path=None, media_type="none", cta_url=None, scheduled_at="2026-01-01T00:00:00Z")
    p2 = ContentPayload(text="x", hashtags=[], media_path=None, media_type="none", cta_url=None, scheduled_at="2026-12-31T00:00:00Z")
    assert content_hash(p1) == content_hash(p2)


def test_content_hash_different_text_yields_different_hash():
    from backend.app.social.content_hash import content_hash
    from backend.app.social.publisher import ContentPayload
    a = ContentPayload(text="a", hashtags=[], media_path=None, media_type="none", cta_url=None)
    b = ContentPayload(text="b", hashtags=[], media_path=None, media_type="none", cta_url=None)
    assert content_hash(a) != content_hash(b)


def test_content_hash_hashtags_order_independent():
    """Hashtag order doesn't matter for dedup."""
    from backend.app.social.content_hash import content_hash
    from backend.app.social.publisher import ContentPayload
    p1 = ContentPayload(text="x", hashtags=["#a", "#b"], media_path=None, media_type="none", cta_url=None)
    p2 = ContentPayload(text="x", hashtags=["#b", "#a"], media_path=None, media_type="none", cta_url=None)
    assert content_hash(p1) == content_hash(p2)


def test_hash_store_seen_recently():
    from backend.app.social.content_hash import HashStore
    s = HashStore(cooldown_hours=24)
    s.record("abc123", "facebook", "post_1")
    assert s.seen_recently("abc123", "facebook") is True
    # Different platform = not seen
    assert s.seen_recently("abc123", "twitter") is False
    # Never seen
    assert s.seen_recently("xyz", "facebook") is False


def test_hash_store_clear():
    from backend.app.social.content_hash import HashStore
    s = HashStore()
    s.record("a", "facebook", "p1")
    s.clear()
    assert s.seen_recently("a", "facebook") is False
