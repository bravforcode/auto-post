"""Test content cache — hash dedup + 7-day TTL."""
def test_cache_key_is_deterministic():
    from backend.app.ai.content_cache import cache_key
    k1 = cache_key(topic="ai tools", platform="tiktok", language="th")
    k2 = cache_key(topic="ai tools", platform="tiktok", language="th")
    assert k1 == k2
    assert len(k1) == 64

def test_cache_key_different_for_different_topic():
    from backend.app.ai.content_cache import cache_key
    assert cache_key("ai", "tiktok", "th") != cache_key("coding", "tiktok", "th")

def test_cache_key_different_for_different_platform():
    from backend.app.ai.content_cache import cache_key
    assert cache_key("ai", "tiktok", "th") != cache_key("ai", "facebook", "th")

def test_cache_key_different_for_different_language():
    from backend.app.ai.content_cache import cache_key
    assert cache_key("ai", "tiktok", "th") != cache_key("ai", "tiktok", "en")

def test_cache_key_normalizes_whitespace_and_case():
    from backend.app.ai.content_cache import cache_key
    assert cache_key("  AI  ", "TikTok", "th") == cache_key("ai", "tiktok", "th")

def test_cache_set_and_get_in_memory():
    from backend.app.ai.content_cache import ContentCache
    c = ContentCache(ttl_days=7)
    c.set("k1", {"text": "hello"})
    assert c.get("k1") == {"text": "hello"}
    assert c.get("missing") is None

def test_cache_ttl_expiry():
    from datetime import datetime, timedelta
    from backend.app.ai.content_cache import ContentCache
    c = ContentCache(ttl_days=7)
    c.set("k1", {"text": "hello"})
    c._store["k1"]["stored_at"] = datetime.utcnow() - timedelta(days=8)
    assert c.get("k1") is None

def test_cache_clear_removes_all():
    from backend.app.ai.content_cache import ContentCache
    c = ContentCache()
    c.set("k1", {"text": "a"})
    c.set("k2", {"text": "b"})
    c.clear()
    assert c.get("k1") is None
    assert c.get("k2") is None

def test_cache_overwrite_existing_key():
    from backend.app.ai.content_cache import ContentCache
    c = ContentCache()
    c.set("k1", {"text": "v1"})
    c.set("k1", {"text": "v2"})
    assert c.get("k1") == {"text": "v2"}
