"""Celery tasks for content generation. Wired to existing celery_app.

The existing celery_app lives in backend.app.tasks.celery_app
(imported lazily to avoid circular deps). We register our tasks on it.
"""
from __future__ import annotations
import logging
from datetime import datetime
from backend.app.ai.generator import ContentGenerator
from backend.app.ai.content_types import Script, BlogPost, SocialCaption

logger = logging.getLogger(__name__)

# Lazy import to avoid circular dependency with celery_app
def _get_celery():
    from backend.app.tasks.celery_app import celery_app
    return celery_app

DEFAULT_TOPICS = [
    "AI tools for Thai creators",
    "Side hustle ideas 2026",
    "Productivity tips Thai",
    "Tech tutorial for beginners",
    "Online business Thailand",
]

DEFAULT_PLATFORMS = ["tiktok", "facebook", "blog"]


def _generate_daily_sync(
    topics: list[str] | None = None,
    platforms: list[str] | None = None,
    language: str = "th",
) -> dict:
    """Sync body for the daily content generation task.

    Generates one piece per (topic, platform) combo. Returns summary dict.
    """
    topics = topics or DEFAULT_TOPICS
    platforms = platforms or DEFAULT_PLATFORMS
    gen = ContentGenerator()
    items = []
    for topic in topics:
        for platform in platforms:
            try:
                if platform == "blog":
                    content = gen.generate_blog(topic, language=language)
                    items.append({
                        "platform": platform, "type": "blog",
                        "title": content.title, "body": content.body,
                        "language": language,
                    })
                elif platform == "tiktok":
                    content = gen.generate_script(topic, platform="tiktok", language=language, target_duration_sec=30)
                    items.append({
                        "platform": platform, "type": "script",
                        "hook": content.hook, "body": content.body,
                        "title": content.title, "hashtags": content.hashtags,
                        "language": language,
                    })
                else:
                    content = gen.generate_caption(topic, platform=platform, language=language)
                    items.append({
                        "platform": platform, "type": "caption",
                        "text": content.text, "hashtags": content.hashtags,
                        "language": language,
                    })
                logger.info("content_generated platform=%s topic=%r", platform, topic[:40])
            except Exception as exc:
                logger.error("content_generation_failed platform=%s topic=%r err=%s", platform, topic[:40], exc)
    return {"count": len(items), "items": items, "generated_at": datetime.utcnow().isoformat()}


def generate_video_for_script_stub(script_id: str, script_dict: dict) -> dict:
    """Generate a video for a script. Stub for v1 — full implementation in
    follow-up plan. Returns status dict."""
    logger.info("video_generation_stub script_id=%s", script_id)
    return {"status": "stub", "script_id": script_id, "note": "Video gen v1 = stub, full impl in next plan"}


def publish_generated_content_stub(content_id: str) -> dict:
    """Publish generated content to a platform. Stub for v1."""
    return {"status": "stub", "content_id": content_id}


# Celery task registrations (define-then-register pattern)
try:
    _celery = _get_celery()

    @_celery.task(name="content.generation.generate_daily")
    def generate_daily_content(
        topics: list[str] | None = None,
        platforms: list[str] | None = None,
        language: str = "th",
    ) -> dict:
        return _generate_daily_sync(topics, platforms, language)

    @_celery.task(name="content.generation.generate_video_for_script")
    def generate_video_for_script(script_id: str, script_dict: dict) -> dict:
        return generate_video_for_script_stub(script_id, script_dict)

    @_celery.task(name="content.generation.publish_generated_content")
    def publish_generated_content(content_id: str) -> dict:
        return publish_generated_content_stub(content_id)

    logger.info("content_generation_tasks_registered")
except Exception as exc:  # pragma: no cover
    # celery_app not importable outside the worker context (e.g. test runner)
    logger.debug("celery_tasks_not_registered err=%s", exc)
    # Fallback: re-export the sync function under the same name so tests can import
    generate_daily_content = _generate_daily_sync
    generate_video_for_script = generate_video_for_script_stub
    publish_generated_content = publish_generated_content_stub
