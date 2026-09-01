"""Test content generation Celery tasks (sync body — worker wiring tested separately)."""
def test_generate_daily_creates_three_items_per_topic():
    from backend.tasks.content_generation_tasks import _generate_daily_sync
    result = _generate_daily_sync(topics=["AI tools"], platforms=["tiktok", "facebook", "blog"], language="th")
    assert result["count"] == 3
    platforms = [item["platform"] for item in result["items"]]
    assert "tiktok" in platforms
    assert "facebook" in platforms
    assert "blog" in platforms

def test_generate_daily_uses_default_topics_when_none():
    from backend.tasks.content_generation_tasks import _generate_daily_sync, DEFAULT_TOPICS
    # Only 1 platform to keep test fast
    result = _generate_daily_sync(topics=None, platforms=["facebook"], language="en")
    assert result["count"] == len(DEFAULT_TOPICS)
    for item in result["items"]:
        assert item["language"] == "en"

def test_generate_daily_handles_unknown_platform_gracefully():
    from backend.tasks.content_generation_tasks import _generate_daily_sync
    # Unknown platform should not crash — falls into the "else" branch (caption)
    result = _generate_daily_sync(topics=["X"], platforms=["unknown_platform"], language="en")
    assert result["count"] == 1
    assert result["items"][0]["platform"] == "unknown_platform"
    assert result["items"][0]["type"] == "caption"

def test_generate_video_for_script_stub():
    from backend.tasks.content_generation_tasks import generate_video_for_script_stub
    result = generate_video_for_script_stub("script_123", {"hook": "h"})
    assert result["status"] == "stub"
    assert result["script_id"] == "script_123"

def test_publish_generated_content_stub():
    from backend.tasks.content_generation_tasks import publish_generated_content_stub
    result = publish_generated_content_stub("content_456")
    assert result["status"] == "stub"
    assert result["content_id"] == "content_456"

def test_default_topics_minimum_5():
    from backend.tasks.content_generation_tasks import DEFAULT_TOPICS, DEFAULT_PLATFORMS
    assert len(DEFAULT_TOPICS) >= 5
    assert len(DEFAULT_PLATFORMS) >= 3
