"""Per-platform rate limit tracker. Token bucket per (platform, window).

Limits from research file (2026):
- Facebook Graph: 200 calls/hour/user; batched video upload = 4 calls
- Instagram: 25 posts/24h, 50 comments/hour
- TikTok: 5 users/24h for SELF_ONLY (unaudited apps)
- X v2: paid per-post, no native rate limit beyond quota
- YouTube: 1.6k quota units/day (upload = 1600)
- Threads: 250 posts/24h
- LinkedIn: 100 posts/day
- Pinterest: 1000 requests/hour

Defaults are conservative. Override via env.
"""
from __future__ import annotations
import os
import time
import logging
from collections import defaultdict, deque

logger = logging.getLogger(__name__)

# Default per-platform limits (posts per window)
DEFAULT_LIMITS = {
    "youtube": 50,    # 50/day
    "facebook": 25,
    "instagram": 25,
    "tiktok": 5,      # SELF_ONLY limit
    "x": 50,
    "linkedin": 20,
    "threads": 25,
    "pinterest": 50,
}
DEFAULT_WINDOW_SEC = 86400  # 24 hours


class RateTracker:
    def __init__(self, limits: dict[str, int] | None = None, window_sec: int = DEFAULT_WINDOW_SEC):
        env_limits = os.getenv("SOCIAL_RATE_LIMITS", "")
        if env_limits:
            for chunk in env_limits.split(","):
                if "=" in chunk:
                    k, v = chunk.split("=", 1)
                    try:
                        DEFAULT_LIMITS[k.strip()] = int(v.strip())
                    except ValueError:
                        pass
        self.limits = limits or DEFAULT_LIMITS
        self.window_sec = window_sec
        # Platform -> deque of post timestamps
        self._posts: dict[str, deque] = defaultdict(deque)

    def can_post(self, platform: str) -> bool:
        limit = self.limits.get(platform, 100)
        posts = self._posts[platform]
        cutoff = time.time() - self.window_sec
        while posts and posts[0] < cutoff:
            posts.popleft()
        return len(posts) < limit

    def record_post(self, platform: str) -> None:
        self._posts[platform].append(time.time())
        logger.info("rate_tracker_recorded platform=%s count=%d", platform, len(self._posts[platform]))

    def next_available(self, platform: str) -> float:
        if self.can_post(platform):
            return time.time()
        posts = self._posts[platform]
        if not posts:
            return time.time()
        return posts[0] + self.window_sec
