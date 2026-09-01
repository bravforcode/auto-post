"""Multi-platform publish orchestrator.

Strategy:
1. For each requested platform:
   a. Check rate limit (skip if exhausted, mark in result)
   b. Check content hash dedup (skip if same content posted <24h ago)
   c. Check publisher auth (skip if no creds)
   d. Call publisher.post(content, live=live)
   e. On success, record hash + rate
   f. On failure, record error but continue with other platforms
2. Return dict of {platform: PublishResult}
"""
from __future__ import annotations
import logging
from backend.app.social.publisher import ContentPayload, PublishResult
from backend.app.social.content_hash import content_hash, HashStore
from backend.app.social.rate_tracker import RateTracker
from backend.app.social.youtube_publisher import YouTubePublisher
from backend.app.social.facebook_publisher import FacebookPublisher
from backend.app.social.instagram_publisher import InstagramPublisher
from backend.app.social.tiktok_publisher import TikTokPublisher
from backend.app.social.x_publisher import XPublisher
from backend.app.social.linkedin_publisher import LinkedInPublisher
from backend.app.social.threads_publisher import ThreadsPublisher
from backend.app.social.pinterest_publisher import PinterestPublisher

logger = logging.getLogger(__name__)

PLATFORM_PUBLISHERS = {
    "youtube": YouTubePublisher,
    "facebook": FacebookPublisher,
    "instagram": InstagramPublisher,
    "tiktok": TikTokPublisher,
    "x": XPublisher,
    "linkedin": LinkedInPublisher,
    "threads": ThreadsPublisher,
    "pinterest": PinterestPublisher,
}


class Orchestrator:
    def __init__(self, hash_store: HashStore | None = None, rate_tracker: RateTracker | None = None):
        self.hash_store = hash_store or HashStore(cooldown_hours=24)
        self.rate_tracker = rate_tracker or RateTracker()
        self.publishers = {name: cls() for name, cls in PLATFORM_PUBLISHERS.items()}

    def publish_to_all(
        self, content: ContentPayload, platforms: list[str] | None = None, *, live: bool = False,
    ) -> dict[str, PublishResult]:
        """Publish to all requested platforms. Failure on one doesn't block others."""
        if not platforms:
            platforms = list(PLATFORM_PUBLISHERS.keys())
        # Compute hash if not set
        if not content.content_hash:
            content.content_hash = content_hash(content)
        results: dict[str, PublishResult] = {}
        for platform in platforms:
            pub = self.publishers.get(platform)
            if not pub:
                results[platform] = PublishResult(False, None, platform, None, f"unknown platform", 0)
                continue
            # Rate check
            if not self.rate_tracker.can_post(platform):
                results[platform] = PublishResult(
                    False, None, platform, None,
                    f"rate limit exhausted, next available at {self.rate_tracker.next_available(platform):.0f}",
                    0,
                )
                continue
            # Dedup check
            if self.hash_store.seen_recently(content.content_hash, platform):
                results[platform] = PublishResult(
                    False, None, platform, None, "skipped: same content posted <24h ago", 0,
                )
                continue
            # Auth check
            if not pub.auth_check():
                results[platform] = PublishResult(
                    False, None, platform, None, f"missing {platform} credentials", 0,
                )
                continue
            # Publish (catch exceptions to isolate failures across platforms)
            try:
                result = pub.post(content, live=live)
            except Exception as exc:
                result = PublishResult(
                    success=False, post_id=None, platform=platform, url=None,
                    error=f"exception: {type(exc).__name__}: {exc}"[:500], retries=0,
                )
            if result.success and live:
                self.hash_store.record(content.content_hash, platform, result.post_id or "")
                self.rate_tracker.record_post(platform)
            results[platform] = result
            logger.info(
                "orchestrator_publish platform=%s success=%s post_id=%s",
                platform, result.success, result.post_id,
            )
        return results
