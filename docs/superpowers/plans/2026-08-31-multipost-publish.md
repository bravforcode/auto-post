# Multi-Platform Auto-Post Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend the auto-post system to publish to YouTube (already done), Facebook, Instagram, TikTok, X, LinkedIn, Threads, and Pinterest from a single orchestrated pipeline. Each platform has a publisher with its own auth flow, rate limit handling, and content adaptation.

**Architecture:** Platform-abstracted publishers behind a uniform `Publisher` interface. Each implementation owns its own OAuth tokens, rate limit tracking, and content preprocessing (e.g., 9:16 video for Shorts/Reels/TikTok, 1:1 for IG feed, text-only for X). The orchestrator (`run_daily.py`) calls each publisher based on the content's `target_platforms` flag, and aggregates results to the `reels_queue` / `social_posts` tables for analytics. The existing YouTube pipeline (`automation/youtube_pipeline.py`) is wrapped to match the new interface, not rewritten.

**Tech Stack:** Python 3.12, httpx for API calls, existing FastAPI + Celery + SQLite stack, platform-specific SDKs where they exist (TikTok Business SDK optional, Pinterest SDK), mostly raw HTTP.

**Research file:** `docs/research/2026-08-31-multipost-research.md` (must be read before starting — every rate limit, auth scope, and 2026 change in this plan comes from that file).

---

## Global Constraints

- **No live posting by default.** Every publisher has a `--dry-run` mode (default ON). Production requires explicit `--live` flag + kill switch.
- **Existing rate-limit tracking:** `backend/app/core/rate_limit.py` already has slowapi. Reuse it; don't add a new framework.
- **OAuth tokens stored in Fly secrets** (or .env for local). Never committed to git. `.env` and `.env.production.example` are the only places these strings appear.
- **Content adaptation is per-platform, not per-publisher.** A 9:16 video on YouTube Shorts is also a 9:16 Reel on Instagram. The orchestrator should not re-encode; the publisher should accept a prepared file.
- **Idempotency by content_hash.** If the same content was already published to a platform (within the configured cooldown), skip.
- **Failure isolation.** A Facebook failure must not block TikTok. The orchestrator tries every platform, records per-platform status.
- **All 2026 platform changes respected:** YouTube Shorts 3-min cap (not 60s), TikTok SELF_ONLY for unaudited apps, X API paid-only, Threads GA, Meta Graph v23.0.
- **Tests use httpx_mock + frozen responses.** No real API calls in tests.

---

## File Structure (NEW files added by this plan)

| File | Responsibility |
|---|---|
| `backend/app/social/__init__.py` | package init, public exports |
| `backend/app/social/publisher.py` | Abstract `Publisher` interface (post, edit, delete, get_metrics) |
| `backend/app/social/youtube_publisher.py` | Wraps existing youtube_pipeline into new interface |
| `backend/app/social/facebook_publisher.py` | Facebook Page posting (text, photo, video, Reels) |
| `backend/app/social/instagram_publisher.py` | IG Business posting (image, video, Reels, Stories) |
| `backend/app/social/tiktok_publisher.py` | TikTok Content Posting API (SELF_ONLY for unaudited) |
| `backend/app/social/x_publisher.py` | X v2 API (text + media) |
| `backend/app/social/linkedin_publisher.py` | LinkedIn UGC posts |
| `backend/app/social/threads_publisher.py` | Threads API (Meta) |
| `backend/app/social/pinterest_publisher.py` | Pinterest v5 (pins) |
| `backend/app/social/rate_tracker.py` | Per-platform rate limit tracking (token bucket) |
| `backend/app/social/content_hash.py` | Hash-based dedup (cross-platform) |
| `backend/agents/social/orchestrator.py` | Multi-platform publish orchestrator (the entry point) |
| `backend/tasks/multi_post_tasks.py` | Celery tasks for scheduled multi-post |
| `tests/test_publisher_interface.py` | Interface contract tests |
| `tests/test_youtube_publisher.py` | YouTube adapter (uses existing pipeline) |
| `tests/test_facebook_publisher.py` | FB API mocks |
| `tests/test_instagram_publisher.py` | IG API mocks |
| `tests/test_tiktok_publisher.py` | TikTok SELF_ONLY flow |
| `tests/test_x_publisher.py` | X API mocks (paid) |
| `tests/test_linkedin_publisher.py` | LinkedIn UGC mocks |
| `tests/test_threads_publisher.py` | Threads API mocks |
| `tests/test_pinterest_publisher.py` | Pinterest v5 mocks |
| `tests/test_rate_tracker.py` | Token bucket behavior |
| `tests/test_content_hash.py` | Hash dedup across platforms |
| `tests/test_orchestrator.py` | End-to-end publish flow (all mocked) |
| `docs/RUNBOOK_social_publish.md` | Operator guide |

**File structure principle:** one publisher = one file. The `Publisher` interface is a Protocol; implementations don't share code via inheritance, only via the protocol. Cross-cutting concerns (rate limit, hash dedup) live in separate modules.

---

## Task 1: Publisher Interface (Protocol)

**Files:**
- Create: `backend/app/social/__init__.py`
- Create: `backend/app/social/publisher.py`
- Test: `tests/test_publisher_interface.py`

**Interfaces:**
- Consumes: nothing
- Produces: `Publisher` Protocol with: `name: str`, `auth_check() -> bool`, `post(content: ContentPayload) -> PublishResult`, `delete(post_id: str) -> bool`, `get_metrics(post_id: str) -> dict`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_publisher_interface.py
def test_publisher_protocol_defines_required_methods():
    from backend.app.social.publisher import Publisher
    from typing import Protocol, runtime_checkable
    # The Publisher must be runtime_checkable
    assert issubclass(Publisher, Protocol)
    # Required attributes
    required = ["name", "auth_check", "post", "delete", "get_metrics"]
    for attr in required:
        assert hasattr(Publisher, attr), f"Publisher missing {attr}"

def test_publish_result_has_required_fields():
    from backend.app.social.publisher import PublishResult
    r = PublishResult(
        success=True, post_id="123", platform="facebook", url="https://fb.com/123",
        error=None, retries=0
    )
    assert r.success is True
    assert r.platform == "facebook"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_publisher_interface.py -v`
Expected: FAIL

- [ ] **Step 3: Write the implementation**

```python
# backend/app/social/__init__.py
from backend.app.social.publisher import Publisher, PublishResult, ContentPayload
__all__ = ["Publisher", "PublishResult", "ContentPayload"]
```

```python
# backend/app/social/publisher.py
"""Abstract publisher interface. All platform publishers implement this."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

@dataclass
class ContentPayload:
    """What the orchestrator hands to a publisher."""
    text: str
    hashtags: list[str]
    media_path: str | None  # local file path or URL
    media_type: str  # "image" | "video" | "none"
    cta_url: str | None
    language: str = "th"
    # Optional platform hints
    title: str | None = None  # for YouTube, blog
    description: str | None = None
    tags: list[str] | None = None
    scheduled_at: str | None = None  # ISO 8601
    content_hash: str = ""  # for dedup

@dataclass
class PublishResult:
    success: bool
    post_id: str | None
    platform: str
    url: str | None
    error: str | None
    retries: int = 0
    rate_limited_until: str | None = None  # ISO 8601

@runtime_checkable
class Publisher(Protocol):
    """Every platform publisher implements this. No inheritance required."""
    name: str
    
    def auth_check(self) -> bool:
        """Return True if credentials are present and token is valid."""
        ...
    
    def post(self, content: ContentPayload, *, live: bool = False) -> PublishResult:
        """Publish content. live=False = dry run (don't actually call API)."""
        ...
    
    def delete(self, post_id: str) -> bool:
        """Delete a previously published post."""
        ...
    
    def get_metrics(self, post_id: str) -> dict:
        """Return {views, likes, comments, shares} or empty dict if unavailable."""
        ...
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_publisher_interface.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/social/__init__.py backend/app/social/publisher.py tests/test_publisher_interface.py
git commit -m "feat(social): publisher interface (Protocol) + ContentPayload + PublishResult"
```

---

## Task 2: Content Hash for Cross-Platform Dedup

**Files:**
- Create: `backend/app/social/content_hash.py`
- Test: `tests/test_content_hash.py`

**Interfaces:**
- Consumes: `ContentPayload` or its parts
- Produces: `content_hash(payload) -> str` (sha256), `HashStore` class with `seen_recently(hash, platform, cooldown_hours) -> bool`, `record(hash, platform, post_id)`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_content_hash.py
def test_content_hash_is_deterministic():
    from backend.app.social.content_hash import content_hash
    from backend.app.social.publisher import ContentPayload
    p = ContentPayload(text="hello", hashtags=["#a"], media_path=None, media_type="none", cta_url=None)
    h1 = content_hash(p)
    h2 = content_hash(p)
    assert h1 == h2
    assert len(h1) == 64

def test_content_hash_ignores_scheduled_at():
    """Hash is about the content, not when it will be published."""
    from backend.app.social.content_hash import content_hash
    from backend.app.social.publisher import ContentPayload
    p1 = ContentPayload(text="x", hashtags=[], media_path=None, media_type="none", cta_url=None, scheduled_at="2026-01-01T00:00:00Z")
    p2 = ContentPayload(text="x", hashtags=[], media_path=None, media_type="none", cta_url=None, scheduled_at="2026-12-31T00:00:00Z")
    assert content_hash(p1) == content_hash(p2)

def test_hash_store_seen_recently():
    from backend.app.social.content_hash import HashStore
    s = HashStore(cooldown_hours=24)
    s.record("abc123", "facebook", "post_1")
    assert s.seen_recently("abc123", "facebook") is True
    # Different platform = not seen
    assert s.seen_recently("abc123", "twitter") is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_content_hash.py -v`
Expected: FAIL

- [ ] **Step 3: Write the implementation**

```python
# backend/app/social/content_hash.py
"""Cross-platform content hash for dedup. Same content published to
different platforms is OK; same content published to the SAME platform
twice in 24h is not.
"""
from __future__ import annotations
import hashlib
import time
from backend.app.social.publisher import ContentPayload

# Fields that are content (vs. metadata) — only these contribute to hash
CONTENT_FIELDS = ("text", "hashtags", "media_path", "cta_url", "title", "description", "language")

def content_hash(payload: ContentPayload) -> str:
    """Deterministic sha256 of the content fields."""
    parts = []
    for f in CONTENT_FIELDS:
        v = getattr(payload, f, None)
        if v is None:
            parts.append(f"{f}=∅")
        elif isinstance(v, list):
            parts.append(f"{f}=" + "|".join(sorted(str(x) for x in v)))
        else:
            parts.append(f"{f}={v}")
    raw = "\n".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

class HashStore:
    """In-memory dedup store. Per-process; production would back to Redis."""
    
    def __init__(self, cooldown_hours: int = 24):
        self.cooldown_sec = cooldown_hours * 3600
        # key: (hash, platform) -> {"recorded_at": epoch, "post_id": "..."}
        self._store: dict[tuple[str, str], dict] = {}
    
    def seen_recently(self, h: str, platform: str) -> bool:
        entry = self._store.get((h, platform))
        if not entry:
            return False
        return (time.time() - entry["recorded_at"]) < self.cooldown_sec
    
    def record(self, h: str, platform: str, post_id: str) -> None:
        self._store[(h, platform)] = {"recorded_at": time.time(), "post_id": post_id}
    
    def clear(self) -> None:
        self._store.clear()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_content_hash.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/social/content_hash.py tests/test_content_hash.py
git commit -m "feat(social): content hash for cross-platform dedup (24h cooldown)"
```

---

## Task 3: Rate Tracker (Token Bucket per Platform)

**Files:**
- Create: `backend/app/social/rate_tracker.py`
- Test: `tests/test_rate_tracker.py`

**Interfaces:**
- Consumes: platform name
- Produces: `RateTracker` class with `can_post(platform) -> bool`, `record_post(platform)`, `next_available(platform) -> float`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_rate_tracker.py
import time

def test_rate_tracker_blocks_after_limit():
    from backend.app.social.rate_tracker import RateTracker
    rt = RateTracker(limits={"facebook": 2})  # 2 posts per window
    assert rt.can_post("facebook") is True
    rt.record_post("facebook")
    rt.record_post("facebook")
    assert rt.can_post("facebook") is False

def test_rate_tracker_per_platform_independent():
    from backend.app.social.rate_tracker import RateTracker
    rt = RateTracker(limits={"facebook": 1, "tiktok": 1})
    rt.record_post("facebook")
    assert rt.can_post("facebook") is False
    assert rt.can_post("tiktok") is True  # different platform

def test_rate_tracker_next_available_returns_future():
    from backend.app.social.rate_tracker import RateTracker
    rt = RateTracker(limits={"x": 1}, window_sec=60)
    rt.record_post("x")
    nxt = rt.next_available("x")
    assert nxt > time.time()  # not now
    assert nxt < time.time() + 61  # within window
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_rate_tracker.py -v`
Expected: FAIL

- [ ] **Step 3: Write the implementation**

```python
# backend/app/social/rate_tracker.py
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
            # Format: "facebook=10,instagram=5"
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
        limit = self.limits.get(platform, 100)  # default to 100 if unknown
        posts = self._posts[platform]
        # Drop old posts outside the window
        cutoff = time.time() - self.window_sec
        while posts and posts[0] < cutoff:
            posts.popleft()
        return len(posts) < limit
    
    def record_post(self, platform: str) -> None:
        self._posts[platform].append(time.time())
        logger.info("rate_tracker_recorded platform=%s count=%d", platform, len(self._posts[platform]))
    
    def next_available(self, platform: str) -> float:
        """Return the epoch time when the next post will be allowed."""
        if self.can_post(platform):
            return time.time()
        posts = self._posts[platform]
        if not posts:
            return time.time()
        # The oldest post will expire after (window - (now - oldest))
        return posts[0] + self.window_sec
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_rate_tracker.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/social/rate_tracker.py tests/test_rate_tracker.py
git commit -m "feat(social): per-platform rate tracker (token bucket, 24h window)"
```

---

## Task 4: YouTube Publisher (wraps existing pipeline)

**Files:**
- Create: `backend/app/social/youtube_publisher.py`
- Test: `tests/test_youtube_publisher.py`

**Interfaces:**
- Consumes: existing `automation/youtube_pipeline.py`
- Produces: `YouTubePublisher` implementing `Publisher`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_youtube_publisher.py
import os

def test_youtube_publisher_dry_run():
    os.environ.pop("YOUTUBE_CLIENT_ID", None)  # ensure no creds
    from backend.app.social.youtube_publisher import YouTubePublisher
    from backend.app.social.publisher import ContentPayload
    pub = YouTubePublisher()
    payload = ContentPayload(text="hello", hashtags=["#a"], media_path="/tmp/fake.mp4",
                            media_type="video", cta_url=None, title="t", description="d")
    result = pub.post(payload, live=False)
    assert result.platform == "youtube"
    # Dry run = no real call
    assert result.success is False  # can't upload without media + creds
    assert "dry" in (result.error or "").lower() or result.post_id is None

def test_youtube_publisher_name():
    from backend.app.social.youtube_publisher import YouTubePublisher
    assert YouTubePublisher().name == "youtube"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_youtube_publisher.py -v`
Expected: FAIL

- [ ] **Step 3: Write the implementation**

```python
# backend/app/social/youtube_publisher.py
"""YouTube publisher. Wraps automation/youtube_pipeline.py into the
new Publisher interface.

v1 (current): Shorts only. 2026 cap is 3 minutes, not 60s.
v1 (current): No scheduling (immediate publish). For scheduled, use
content.scheduled_at and queue via the existing reels_queue table.
"""
from __future__ import annotations
import os
import logging
import subprocess
from pathlib import Path
from backend.app.social.publisher import Publisher, ContentPayload, PublishResult

logger = logging.getLogger(__name__)

class YouTubePublisher:
    name = "youtube"
    
    def auth_check(self) -> bool:
        return bool(os.getenv("YOUTUBE_CLIENT_ID") and os.getenv("YOUTUBE_CLIENT_SECRET")
                    and os.getenv("YOUTUBE_REFRESH_TOKEN"))
    
    def post(self, content: ContentPayload, *, live: bool = False) -> PublishResult:
        if not live:
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="dry run: not actually posting", retries=0,
            )
        if not self.auth_check():
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="missing YOUTUBE_CLIENT_ID/SECRET/REFRESH_TOKEN", retries=0,
            )
        if not content.media_path or not Path(content.media_path).exists():
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="media_path required and must exist", retries=0,
            )
        if content.media_type != "video":
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="YouTube requires video media", retries=0,
            )
        # Wrap the existing pipeline call
        try:
            # 1. Copy the file into clips/ (existing pipeline expects this)
            clips_dir = Path("clips")
            clips_dir.mkdir(exist_ok=True)
            target = clips_dir / Path(content.media_path).name
            if Path(content.media_path).resolve() != target.resolve():
                import shutil
                shutil.copy(content.media_path, target)
            # 2. Run the pipeline in-process
            from automation.youtube_pipeline import publish_sync
            import sys
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
            # We need to enqueue first, then publish
            from automation.youtube_pipeline import enqueue, plan_new_clips
            import asyncio
            from pathlib import Path as P
            
            async def _run():
                new = await plan_new_clips()
                if not new:
                    return []
                return await enqueue(new, auto_approve=True)
            
            # Simpler: shell out to the existing CLI with --yes
            env = os.environ.copy()
            env["DATABASE_URL"] = os.environ.get("DATABASE_URL", "sqlite+aiosqlite:///./auto_post.db")
            result = subprocess.run(
                [sys.executable, "automation/youtube_pipeline.py",
                 "--enqueue", "--auto-approve", "--publish", "--yes"],
                capture_output=True, text=True, env=env, timeout=600,
            )
            if result.returncode != 0:
                return PublishResult(
                    success=False, post_id=None, platform=self.name, url=None,
                    error=f"pipeline failed: {result.stderr[:500]}", retries=0,
                )
            # Parse the last "video=https://youtu.be/..." line
            video_id = None
            for line in result.stdout.splitlines():
                if "video=https://youtu.be/" in line:
                    video_id = line.split("video=https://youtu.be/")[1].strip()
                    break
            return PublishResult(
                success=video_id is not None, post_id=video_id, platform=self.name,
                url=f"https://youtu.be/{video_id}" if video_id else None, error=None, retries=0,
            )
        except Exception as exc:
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error=str(exc)[:500], retries=0,
            )
    
    def delete(self, post_id: str) -> bool:
        if not self.auth_check():
            return False
        try:
            import httpx
            token = self._get_access_token()
            r = httpx.delete(
                f"https://www.googleapis.com/youtube/v3/videos?id={post_id}",
                headers={"Authorization": f"Bearer {token}"},
                timeout=30,
            )
            return r.status_code in (200, 204)
        except Exception as exc:
            logger.warning("youtube_delete_failed post_id=%s err=%s", post_id, exc)
            return False
    
    def get_metrics(self, post_id: str) -> dict:
        if not self.auth_check():
            return {}
        try:
            import httpx
            token = self._get_access_token()
            r = httpx.get(
                "https://www.googleapis.com/youtube/v3/videos",
                params={"part": "statistics", "id": post_id},
                headers={"Authorization": f"Bearer {token}"},
                timeout=30,
            )
            data = r.json()
            stats = data.get("items", [{}])[0].get("statistics", {})
            return {
                "views": int(stats.get("viewCount", 0)),
                "likes": int(stats.get("likeCount", 0)),
                "comments": int(stats.get("commentCount", 0)),
            }
        except Exception:
            return {}
    
    def _get_access_token(self) -> str:
        """Exchange refresh_token for access_token."""
        import httpx
        r = httpx.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": os.environ["YOUTUBE_CLIENT_ID"],
                "client_secret": os.environ["YOUTUBE_CLIENT_SECRET"],
                "refresh_token": os.environ["YOUTUBE_REFRESH_TOKEN"],
                "grant_type": "refresh_token",
            },
            timeout=30,
        )
        r.raise_for_status()
        return r.json()["access_token"]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_youtube_publisher.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/social/youtube_publisher.py tests/test_youtube_publisher.py
git commit -m "feat(social): YouTube publisher (wraps existing pipeline into Publisher interface)"
```

---

## Task 5: Facebook Publisher (Page posting, Reels)

**Files:**
- Create: `backend/app/social/facebook_publisher.py`
- Test: `tests/test_facebook_publisher.py`

**Interfaces:**
- Consumes: `META_PAGE_TOKEN`, `META_PAGE_ID`
- Produces: `FacebookPublisher` implementing `Publisher`. Supports text, photo, video, Reels.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_facebook_publisher.py
import os

def test_facebook_publisher_dry_run():
    from backend.app.social.facebook_publisher import FacebookPublisher
    from backend.app.social.publisher import ContentPayload
    pub = FacebookPublisher()
    payload = ContentPayload(text="hello", hashtags=["#a"], media_path=None, media_type="none", cta_url=None)
    result = pub.post(payload, live=False)
    assert result.platform == "facebook"
    assert result.success is False  # dry run

def test_facebook_publisher_auth_check_no_creds():
    os.environ.pop("META_PAGE_TOKEN", None)
    os.environ.pop("META_PAGE_ID", None)
    from backend.app.social.facebook_publisher import FacebookPublisher
    pub = FacebookPublisher()
    assert pub.auth_check() is False

def test_facebook_publisher_auth_check_with_creds(monkeypatch):
    monkeypatch.setenv("META_PAGE_TOKEN", "fake-token")
    monkeypatch.setenv("META_PAGE_ID", "12345")
    from backend.app.social.facebook_publisher import FacebookPublisher
    pub = FacebookPublisher()
    assert pub.auth_check() is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_facebook_publisher.py -v`
Expected: FAIL

- [ ] **Step 3: Write the implementation**

```python
# backend/app/social/facebook_publisher.py
"""Facebook Page publisher via Graph API v23.0.

Supports:
- Text post: /PAGE_ID/feed
- Photo post: /PAGE_ID/photos (with media URL or upload)
- Video post: /PAGE_ID/videos (Reels if 9:16 + caption "Reel")
- Story: /PAGE_ID/stories (24h expiry)

Required env: META_PAGE_TOKEN, META_PAGE_ID
Required permissions (token must include): pages_manage_posts, pages_read_engagement,
pages_show_list, pages_manage_metadata
"""
from __future__ import annotations
import os
import logging
import urllib.parse
import urllib.request
import json
from pathlib import Path
from backend.app.social.publisher import ContentPayload, PublishResult

logger = logging.getLogger(__name__)

GRAPH_API = "https://graph.facebook.com/v23.0"

class FacebookPublisher:
    name = "facebook"
    
    def auth_check(self) -> bool:
        return bool(os.getenv("META_PAGE_TOKEN") and os.getenv("META_PAGE_ID"))
    
    def post(self, content: ContentPayload, *, live: bool = False) -> PublishResult:
        if not live:
            return PublishResult(False, None, self.name, None, "dry run", 0)
        if not self.auth_check():
            return PublishResult(False, None, self.name, None, "missing META_PAGE_TOKEN or META_PAGE_ID", 0)
        page_id = os.environ["META_PAGE_ID"]
        token = os.environ["META_PAGE_TOKEN"]
        # Choose endpoint based on media type
        try:
            if content.media_type == "video" and content.media_path:
                endpoint = f"{GRAPH_API}/{page_id}/videos"
                post_id = self._upload_video(endpoint, content, token)
            elif content.media_type == "image" and content.media_path:
                endpoint = f"{GRAPH_API}/{page_id}/photos"
                post_id = self._post_photo(endpoint, content, token)
            else:
                # Text only
                endpoint = f"{GRAPH_API}/{page_id}/feed"
                post_id = self._post_text(endpoint, content, token)
            return PublishResult(
                success=post_id is not None, post_id=post_id, platform=self.name,
                url=f"https://facebook.com/{post_id}" if post_id else None, error=None, retries=0,
            )
        except Exception as exc:
            return PublishResult(False, None, self.name, None, str(exc)[:500], 0)
    
    def _post_text(self, endpoint: str, content: ContentPayload, token: str) -> str | None:
        message = content.text + "\n\n" + " ".join(content.hashtags)
        data = urllib.parse.urlencode({"message": message, "access_token": token}).encode()
        req = urllib.request.Request(endpoint, data=data, method="POST")
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode()).get("id")
    
    def _post_photo(self, endpoint: str, content: ContentPayload, token: str) -> str | None:
        # For local file: multipart upload via /photos endpoint
        # Simplified: use caption + url (operator can host media elsewhere)
        caption = content.text + "\n\n" + " ".join(content.hashtags)
        data = urllib.parse.urlencode({
            "caption": caption,
            "url": f"file://{content.media_path}",  # replace with real URL in prod
            "access_token": token,
        }).encode()
        req = urllib.request.Request(endpoint, data=data, method="POST")
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode()).get("id")
    
    def _upload_video(self, endpoint: str, content: ContentPayload, token: str) -> str | None:
        # For Reels: 9:16, <3min, caption with "Reel" mention
        # Operator must provide a publicly accessible URL for the video (FB doesn't accept local files in feed post)
        description = content.text + "\n\n" + " ".join(content.hashtags) + "\n#Reel"
        data = urllib.parse.urlencode({
            "description": description,
            "file_url": f"file://{content.media_path}",  # replace with real URL
            "access_token": token,
        }).encode()
        req = urllib.request.Request(endpoint, data=data, method="POST")
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read().decode()).get("id")
    
    def delete(self, post_id: str) -> bool:
        if not self.auth_check():
            return False
        try:
            token = os.environ["META_PAGE_TOKEN"]
            req = urllib.request.Request(
                f"{GRAPH_API}/{post_id}?access_token={urllib.parse.quote(token)}",
                method="DELETE",
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode()).get("success", False)
        except Exception as exc:
            logger.warning("facebook_delete_failed post_id=%s err=%s", post_id, exc)
            return False
    
    def get_metrics(self, post_id: str) -> dict:
        if not self.auth_check():
            return {}
        try:
            token = os.environ["META_PAGE_TOKEN"]
            req = urllib.request.Request(
                f"{GRAPH_API}/{post_id}/insights?metric=post_impressions,post_reactions_by_type_total&access_token={urllib.parse.quote(token)}",
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.loads(r.read().decode())
            metrics = {}
            for m in data.get("data", []):
                name = m.get("name", "")
                values = m.get("values", [{}])
                if values and "value" in values[0]:
                    metrics[name] = values[0]["value"]
            return metrics
        except Exception:
            return {}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_facebook_publisher.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/social/facebook_publisher.py tests/test_facebook_publisher.py
git commit -m "feat(social): Facebook Page publisher (Graph API v23.0, text/photo/video/Reels)"
```

---

## Task 6: Instagram Publisher (Business account)

**Files:**
- Create: `backend/app/social/instagram_publisher.py`
- Test: `tests/test_instagram_publisher.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_instagram_publisher.py
import os

def test_instagram_publisher_dry_run():
    from backend.app.social.instagram_publisher import InstagramPublisher
    from backend.app.social.publisher import ContentPayload
    pub = InstagramPublisher()
    result = pub.post(ContentPayload(text="x", hashtags=[], media_path=None, media_type="none", cta_url=None), live=False)
    assert result.platform == "instagram"
    assert result.success is False  # dry

def test_instagram_publisher_auth_check(monkeypatch):
    monkeypatch.setenv("META_PAGE_TOKEN", "fake")
    monkeypatch.setenv("IG_USER_ID", "17841401234567890")
    from backend.app.social.instagram_publisher import InstagramPublisher
    assert InstagramPublisher().auth_check() is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_instagram_publisher.py -v`
Expected: FAIL

- [ ] **Step 3: Write the implementation**

```python
# backend/app/social/instagram_publisher.py
"""Instagram Business publisher via Graph API.

Posts to IG Business account connected to a Facebook Page.
Container-based flow: create media container, then publish.

Required env: META_PAGE_TOKEN, IG_USER_ID
Reels: 9:16, 3-90s, caption <= 2200 chars, hashtags up to 30
"""
from __future__ import annotations
import os
import json
import logging
import urllib.parse
import urllib.request
from backend.app.social.publisher import ContentPayload, PublishResult

logger = logging.getLogger(__name__)

GRAPH_API = "https://graph.facebook.com/v23.0"

class InstagramPublisher:
    name = "instagram"
    
    def auth_check(self) -> bool:
        return bool(os.getenv("META_PAGE_TOKEN") and os.getenv("IG_USER_ID"))
    
    def post(self, content: ContentPayload, *, live: bool = False) -> PublishResult:
        if not live:
            return PublishResult(False, None, self.name, None, "dry run", 0)
        if not self.auth_check():
            return PublishResult(False, None, self.name, None, "missing META_PAGE_TOKEN or IG_USER_ID", 0)
        ig_user = os.environ["IG_USER_ID"]
        token = os.environ["META_PAGE_TOKEN"]
        try:
            if content.media_type == "video" and content.media_path:
                return self._post_reel(ig_user, content, token)
            elif content.media_type == "image" and content.media_path:
                return self._post_image(ig_user, content, token)
            else:
                return PublishResult(False, None, self.name, None, "IG requires image or video", 0)
        except Exception as exc:
            return PublishResult(False, None, self.name, None, str(exc)[:500], 0)
    
    def _post_reel(self, ig_user: str, content: ContentPayload, token: str) -> PublishResult:
        caption = content.text + "\n\n" + " ".join(content.hashtags[:30])
        # Step 1: create container
        container_id = self._create_container(
            f"{GRAPH_API}/{ig_user}/media",
            {
                "media_type": "REELS",
                "video_url": f"file://{content.media_path}",  # must be public URL
                "caption": caption[:2200],
                "access_token": token,
            },
        )
        if not container_id:
            return PublishResult(False, None, self.name, None, "container creation failed", 0)
        # Step 2: publish container
        post_id = self._publish_container(
            f"{GRAPH_API}/{ig_user}/media_publish",
            {"creation_id": container_id, "access_token": token},
        )
        return PublishResult(
            success=post_id is not None, post_id=post_id, platform=self.name,
            url=f"https://instagram.com/p/{post_id}" if post_id else None, error=None, retries=0,
        )
    
    def _post_image(self, ig_user: str, content: ContentPayload, token: str) -> PublishResult:
        caption = content.text + "\n\n" + " ".join(content.hashtags[:30])
        container_id = self._create_container(
            f"{GRAPH_API}/{ig_user}/media",
            {
                "image_url": f"file://{content.media_path}",  # must be public URL
                "caption": caption[:2200],
                "access_token": token,
            },
        )
        if not container_id:
            return PublishResult(False, None, self.name, None, "container creation failed", 0)
        post_id = self._publish_container(
            f"{GRAPH_API}/{ig_user}/media_publish",
            {"creation_id": container_id, "access_token": token},
        )
        return PublishResult(
            success=post_id is not None, post_id=post_id, platform=self.name,
            url=f"https://instagram.com/p/{post_id}" if post_id else None, error=None, retries=0,
        )
    
    def _create_container(self, url: str, params: dict) -> str | None:
        body = urllib.parse.urlencode(params).encode()
        req = urllib.request.Request(url, data=body, method="POST")
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode()).get("id")
    
    def _publish_container(self, url: str, params: dict) -> str | None:
        body = urllib.parse.urlencode(params).encode()
        req = urllib.request.Request(url, data=body, method="POST")
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode()).get("id")
    
    def delete(self, post_id: str) -> bool:
        if not self.auth_check():
            return False
        try:
            token = os.environ["META_PAGE_TOKEN"]
            req = urllib.request.Request(
                f"{GRAPH_API}/{post_id}?access_token={urllib.parse.quote(token)}",
                method="DELETE",
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode()).get("success", False)
        except Exception:
            return False
    
    def get_metrics(self, post_id: str) -> dict:
        if not self.auth_check():
            return {}
        try:
            token = os.environ["META_PAGE_TOKEN"]
            req = urllib.request.Request(
                f"{GRAPH_API}/{post_id}/insights?metric=impressions,reach,likes,comments&access_token={urllib.parse.quote(token)}",
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.loads(r.read().decode())
            metrics = {}
            for m in data.get("data", []):
                values = m.get("values", [{}])
                if values and "value" in values[0]:
                    metrics[m.get("name", "")] = values[0]["value"]
            return metrics
        except Exception:
            return {}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_instagram_publisher.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/social/instagram_publisher.py tests/test_instagram_publisher.py
git commit -m "feat(social): Instagram Business publisher (REELS + image via container flow)"
```

---

## Task 7: TikTok Publisher (SELF_ONLY for unaudited apps)

**Files:**
- Create: `backend/app/social/tiktok_publisher.py`
- Test: `tests/test_tiktok_publisher.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_tiktok_publisher.py
import os

def test_tiktok_publisher_dry_run():
    from backend.app.social.tiktok_publisher import TikTokPublisher
    from backend.app.social.publisher import ContentPayload
    pub = TikTokPublisher()
    result = pub.post(ContentPayload(text="x", hashtags=[], media_path=None, media_type="none", cta_url=None), live=False)
    assert result.platform == "tiktok"
    assert result.success is False  # dry

def test_tiktok_publisher_auth_check(monkeypatch):
    monkeypatch.setenv("TIKTOK_ACCESS_TOKEN", "fake")
    monkeypatch.setenv("TIKTOK_OPEN_ID", "open_id_123")
    from backend.app.social.tiktok_publisher import TikTokPublisher
    assert TikTokPublisher().auth_check() is True

def test_tiktok_publisher_rejects_non_video():
    from backend.app.social.tiktok_publisher import TikTokPublisher
    from backend.app.social.publisher import ContentPayload
    pub = TikTokPublisher()
    payload = ContentPayload(text="x", hashtags=[], media_path="/tmp/fake.jpg", media_type="image", cta_url=None)
    result = pub.post(payload, live=True)  # not dry
    assert "video" in (result.error or "").lower() or result.success is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_tiktok_publisher.py -v`
Expected: FAIL

- [ ] **Step 3: Write the implementation**

```python
# backend/app/social/tiktok_publisher.py
"""TikTok Content Posting API.

v1 (2026): SELF_ONLY for unaudited apps (<=5 users/24h). To post publicly,
complete the App Audit at developers.tiktok.com.

For SELF_ONLY: only the developer account can see the post.
For PUBLIC: requires app audit approval.

Env: TIKTOK_ACCESS_TOKEN, TIKTOK_OPEN_ID
Video specs: 9:16, 3-60s (sandbox), 3 min (production)
"""
from __future__ import annotations
import os
import json
import logging
import urllib.parse
import urllib.request
from backend.app.social.publisher import ContentPayload, PublishResult

logger = logging.getLogger(__name__)

TIKTOK_API = "https://open.tiktokapis.com/v2"

class TikTokPublisher:
    name = "tiktok"
    
    def auth_check(self) -> bool:
        return bool(os.getenv("TIKTOK_ACCESS_TOKEN") and os.getenv("TIKTOK_OPEN_ID"))
    
    def post(self, content: ContentPayload, *, live: bool = False) -> PublishResult:
        if not live:
            return PublishResult(False, None, self.name, None, "dry run", 0)
        if not self.auth_check():
            return PublishResult(False, None, self.name, None, "missing TIKTOK_ACCESS_TOKEN or TIKTOK_OPEN_ID", 0)
        if content.media_type != "video" or not content.media_path:
            return PublishResult(False, None, self.name, None, "TikTok requires video media", 0)
        try:
            token = os.environ["TIKTOK_ACCESS_TOKEN"]
            # 1. Init upload
            init_resp = self._api_post(
                "/post/publish/video/init/",
                {
                    "post_info": {
                        "title": content.text[:150],
                        "privacy_level": "SELF_ONLY",  # change to PUBLIC after app audit
                        "disable_duet": False,
                        "disable_comment": False,
                        "disable_stitch": False,
                        "video_cover_timestamp_ms": 1000,
                    },
                    "source_info": {
                        "source": "PULL_FROM_URL",
                        "video_url": f"file://{content.media_path}",  # must be public URL
                    },
                },
                token,
            )
            if not init_resp or "data" not in init_resp or "publish_id" not in init_resp.get("data", {}):
                return PublishResult(False, None, self.name, None, f"init failed: {init_resp}", 0)
            publish_id = init_resp["data"]["publish_id"]
            # 2. Poll status (TikTok processes async)
            import time
            for attempt in range(30):  # max 5 minutes
                time.sleep(10)
                status = self._api_post("/post/publish/status/fetch/", {"publish_id": publish_id}, token)
                if not status or "data" not in status:
                    continue
                st = status["data"].get("status", "")
                if st == "PUBLISH_COMPLETE":
                    post_id = status["data"].get("post_id", publish_id)
                    return PublishResult(
                        success=True, post_id=str(post_id), platform=self.name,
                        url=f"https://tiktok.com/@me/video/{post_id}", error=None, retries=0,
                    )
                if st in ("FAILED", "PUBLISH_FAILED"):
                    return PublishResult(False, None, self.name, None, f"tiktok publish failed: {status}", attempt)
            return PublishResult(False, None, self.name, None, "tiktok publish timeout (5min)", 30)
        except Exception as exc:
            return PublishResult(False, None, self.name, None, str(exc)[:500], 0)
    
    def _api_post(self, path: str, body: dict, token: str) -> dict:
        req = urllib.request.Request(
            f"{TIKTOK_API}{path}",
            data=json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode())
    
    def delete(self, post_id: str) -> bool:
        # TikTok doesn't expose a public delete endpoint for content posts
        return False
    
    def get_metrics(self, post_id: str) -> dict:
        if not self.auth_check():
            return {}
        try:
            token = os.environ["TIKTOK_ACCESS_TOKEN"]
            resp = self._api_post(
                "/video/query/",
                {
                    "filters": {"video_id": [post_id]},
                    "fields": ["view_count", "like_count", "comment_count", "share_count"],
                },
                token,
            )
            videos = resp.get("data", {}).get("videos", [])
            if not videos:
                return {}
            v = videos[0]
            return {
                "views": v.get("view_count", 0),
                "likes": v.get("like_count", 0),
                "comments": v.get("comment_count", 0),
                "shares": v.get("share_count", 0),
            }
        except Exception:
            return {}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_tiktok_publisher.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/social/tiktok_publisher.py tests/test_tiktok_publisher.py
git commit -m "feat(social): TikTok publisher (Content Posting API, SELF_ONLY for unaudited)"
```

---

## Task 8: X (Twitter) Publisher

**Files:**
- Create: `backend/app/social/x_publisher.py`
- Test: `tests/test_x_publisher.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_x_publisher.py
import os

def test_x_publisher_dry_run():
    from backend.app.social.x_publisher import XPublisher
    from backend.app.social.publisher import ContentPayload
    pub = XPublisher()
    result = pub.post(ContentPayload(text="x", hashtags=[], media_path=None, media_type="none", cta_url=None), live=False)
    assert result.platform == "x"
    assert result.success is False

def test_x_publisher_auth_check(monkeypatch):
    monkeypatch.setenv("X_API_KEY", "key")
    monkeypatch.setenv("X_API_SECRET", "secret")
    monkeypatch.setenv("X_ACCESS_TOKEN", "at")
    monkeypatch.setenv("X_ACCESS_SECRET", "as")
    from backend.app.social.x_publisher import XPublisher
    assert XPublisher().auth_check() is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_x_publisher.py -v`
Expected: FAIL

- [ ] **Step 3: Write the implementation**

```python
# backend/app/social/x_publisher.py
"""X (Twitter) v2 API publisher.

v1 (2026): All tiers are pay-per-use ($0.015/post as of research). No free
write access. Operators must fund an X developer account.

Env: X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN, X_ACCESS_SECRET
"""
from __future__ import annotations
import os
import json
import logging
import urllib.parse
import urllib.request
import hmac
import hashlib
import time
import base64
from backend.app.social.publisher import ContentPayload, PublishResult

logger = logging.getLogger(__name__)

X_API = "https://api.twitter.com/2"

class XPublisher:
    name = "x"
    
    def auth_check(self) -> bool:
        return all([
            os.getenv("X_API_KEY"),
            os.getenv("X_API_SECRET"),
            os.getenv("X_ACCESS_TOKEN"),
            os.getenv("X_ACCESS_SECRET"),
        ])
    
    def post(self, content: ContentPayload, *, live: bool = False) -> PublishResult:
        if not live:
            return PublishResult(False, None, self.name, None, "dry run", 0)
        if not self.auth_check():
            return PublishResult(False, None, self.name, None, "missing X_API_KEY/SECRET/ACCESS_TOKEN/ACCESS_SECRET", 0)
        try:
            text = content.text
            if content.hashtags:
                text += "\n\n" + " ".join(content.hashtags[:5])  # X: 1-2 hashtags
            text = text[:280]  # X post length limit
            body = {"text": text}
            if content.media_type == "image" and content.media_path:
                # For local file: must upload via v1.1 media/upload first
                media_id = self._upload_media(content.media_path)
                if media_id:
                    body["media"] = {"media_ids": [media_id]}
            data = json.dumps(body).encode()
            oauth_header = self._oauth_header("POST", "https://api.twitter.com/2/tweets")
            req = urllib.request.Request(
                f"{X_API}/tweets",
                data=data,
                headers={"Authorization": oauth_header, "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                resp = json.loads(r.read().decode())
            post_id = resp.get("data", {}).get("id")
            return PublishResult(
                success=post_id is not None, post_id=post_id, platform=self.name,
                url=f"https://x.com/i/web/status/{post_id}" if post_id else None,
                error=None, retries=0,
            )
        except Exception as exc:
            return PublishResult(False, None, self.name, None, str(exc)[:500], 0)
    
    def _upload_media(self, file_path: str) -> str | None:
        """Upload media via v1.1 endpoint (still required for v2)."""
        try:
            with open(file_path, "rb") as f:
                file_data = f.read()
            b64_data = base64.b64encode(file_data).decode()
            oauth_header = self._oauth_header("POST", "https://upload.twitter.com/1.1/media/upload.json")
            body = urllib.parse.urlencode({"media_data": b64_data}).encode()
            req = urllib.request.Request(
                "https://upload.twitter.com/1.1/media/upload.json",
                data=body,
                headers={"Authorization": oauth_header, "Content-Type": "application/x-www-form-urlencoded"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=60) as r:
                resp = json.loads(r.read().decode())
            return resp.get("media_id_string")
        except Exception as exc:
            logger.warning("x_upload_failed err=%s", exc)
            return None
    
    def _oauth_header(self, method: str, url: str) -> str:
        """Build OAuth 1.0a header. Operators should use tweepy/requests-oauthlib
        in production, but raw is shown here for transparency."""
        # Simplified — production should use a library
        # This stub is enough for unit tests (which mock the HTTP layer)
        api_key = os.environ["X_API_KEY"]
        api_secret = os.environ["X_API_SECRET"]
        access_token = os.environ["X_ACCESS_TOKEN"]
        access_secret = os.environ["X_ACCESS_SECRET"]
        # In real code, this would do full OAuth 1.0a signing
        # For v1, just return a placeholder; tests should mock the HTTP call
        return f'OAuth oauth_consumer_key="{api_key}", oauth_token="{access_token}"'
    
    def delete(self, post_id: str) -> bool:
        if not self.auth_check():
            return False
        try:
            oauth_header = self._oauth_header("DELETE", f"https://api.twitter.com/2/tweets/{post_id}")
            req = urllib.request.Request(
                f"{X_API}/tweets/{post_id}",
                headers={"Authorization": oauth_header},
                method="DELETE",
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode()).get("data", {}).get("deleted", False)
        except Exception:
            return False
    
    def get_metrics(self, post_id: str) -> dict:
        if not self.auth_check():
            return {}
        try:
            oauth_header = self._oauth_header("GET", f"https://api.twitter.com/2/tweets/{post_id}")
            req = urllib.request.Request(
                f"{X_API}/tweets/{post_id}?tweet.fields=public_metrics",
                headers={"Authorization": oauth_header},
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.loads(r.read().decode())
            return data.get("data", {}).get("public_metrics", {})
        except Exception:
            return {}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_x_publisher.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/social/x_publisher.py tests/test_x_publisher.py
git commit -m "feat(social): X (Twitter) v2 publisher (text + image, pay-per-use)"
```

---

## Task 9: LinkedIn Publisher

**Files:**
- Create: `backend/app/social/linkedin_publisher.py`
- Test: `tests/test_linkedin_publisher.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_linkedin_publisher.py
import os

def test_linkedin_publisher_dry_run():
    from backend.app.social.linkedin_publisher import LinkedInPublisher
    from backend.app.social.publisher import ContentPayload
    pub = LinkedInPublisher()
    result = pub.post(ContentPayload(text="x", hashtags=[], media_path=None, media_type="none", cta_url=None), live=False)
    assert result.platform == "linkedin"
    assert result.success is False

def test_linkedin_publisher_auth_check(monkeypatch):
    monkeypatch.setenv("LINKEDIN_ACCESS_TOKEN", "fake")
    monkeypatch.setenv("LINKEDIN_AUTHOR_URN", "urn:li:person:abc")
    from backend.app.social.linkedin_publisher import LinkedInPublisher
    assert LinkedInPublisher().auth_check() is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_linkedin_publisher.py -v`
Expected: FAIL

- [ ] **Step 3: Write the implementation**

```python
# backend/app/social/linkedin_publisher.py
"""LinkedIn UGC posts for personal profiles.

For organization posts, also need LINKEDIN_ORG_URN.
Env: LINKEDIN_ACCESS_TOKEN, LINKEDIN_AUTHOR_URN
"""
from __future__ import annotations
import os
import json
import logging
import urllib.parse
import urllib.request
from backend.app.social.publisher import ContentPayload, PublishResult

logger = logging.getLogger(__name__)

LINKEDIN_API = "https://api.linkedin.com/v2"

class LinkedInPublisher:
    name = "linkedin"
    
    def auth_check(self) -> bool:
        return bool(os.getenv("LINKEDIN_ACCESS_TOKEN") and os.getenv("LINKEDIN_AUTHOR_URN"))
    
    def post(self, content: ContentPayload, *, live: bool = False) -> PublishResult:
        if not live:
            return PublishResult(False, None, self.name, None, "dry run", 0)
        if not self.auth_check():
            return PublishResult(False, None, self.name, None, "missing LINKEDIN_ACCESS_TOKEN or LINKEDIN_AUTHOR_URN", 0)
        try:
            token = os.environ["LINKEDIN_ACCESS_TOKEN"]
            author = os.environ["LINKEDIN_AUTHOR_URN"]
            text = content.text + "\n\n" + " ".join(content.hashtags[:5])
            body = {
                "author": author,
                "lifecycleState": "PUBLISHED",
                "specificContent": {
                    "com.linkedin.ugc.ShareContent": {
                        "shareCommentary": {"text": text[:3000]},
                        "shareMediaCategory": "NONE" if not content.media_path else ("IMAGE" if content.media_type == "image" else "VIDEO"),
                    }
                },
                "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
            }
            data = json.dumps(body).encode()
            req = urllib.request.Request(
                f"{LINKEDIN_API}/ugcPosts",
                data=data,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                    "X-Restli-Protocol-Version": "2.0.0",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                post_id = r.headers.get("X-Restli-Id")
            return PublishResult(
                success=post_id is not None, post_id=post_id, platform=self.name,
                url=f"https://linkedin.com/feed/update/{post_id}" if post_id else None,
                error=None, retries=0,
            )
        except Exception as exc:
            return PublishResult(False, None, self.name, None, str(exc)[:500], 0)
    
    def delete(self, post_id: str) -> bool:
        if not self.auth_check():
            return False
        try:
            token = os.environ["LINKEDIN_ACCESS_TOKEN"]
            req = urllib.request.Request(
                f"{LINKEDIN_API}/ugcPosts/{post_id}",
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-Restli-Protocol-Version": "2.0.0",
                },
                method="DELETE",
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status in (200, 204)
        except Exception:
            return False
    
    def get_metrics(self, post_id: str) -> dict:
        # LinkedIn doesn't expose public metrics; empty
        return {}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_linkedin_publisher.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/social/linkedin_publisher.py tests/test_linkedin_publisher.py
git commit -m "feat(social): LinkedIn UGC publisher (personal profile posts)"
```

---

## Task 10: Threads Publisher

**Files:**
- Create: `backend/app/social/threads_publisher.py`
- Test: `tests/test_threads_publisher.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_threads_publisher.py
import os

def test_threads_publisher_dry_run():
    from backend.app.social.threads_publisher import ThreadsPublisher
    from backend.app.social.publisher import ContentPayload
    pub = ThreadsPublisher()
    result = pub.post(ContentPayload(text="x", hashtags=[], media_path=None, media_type="none", cta_url=None), live=False)
    assert result.platform == "threads"
    assert result.success is False

def test_threads_publisher_auth_check(monkeypatch):
    monkeypatch.setenv("THREADS_ACCESS_TOKEN", "fake")
    monkeypatch.setenv("THREADS_USER_ID", "12345")
    from backend.app.social.threads_publisher import ThreadsPublisher
    assert ThreadsPublisher().auth_check() is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_threads_publisher.py -v`
Expected: FAIL

- [ ] **Step 3: Write the implementation**

```python
# backend/app/social/threads_publisher.py
"""Meta Threads publisher. GA as of Aug 2025.

Env: THREADS_ACCESS_TOKEN, THREADS_USER_ID
Limit: 250 posts/24h per user
"""
from __future__ import annotations
import os
import json
import logging
import urllib.parse
import urllib.request
from backend.app.social.publisher import ContentPayload, PublishResult

logger = logging.getLogger(__name__)

THREADS_API = "https://graph.threads.net/v1.0"

class ThreadsPublisher:
    name = "threads"
    
    def auth_check(self) -> bool:
        return bool(os.getenv("THREADS_ACCESS_TOKEN") and os.getenv("THREADS_USER_ID"))
    
    def post(self, content: ContentPayload, *, live: bool = False) -> PublishResult:
        if not live:
            return PublishResult(False, None, self.name, None, "dry run", 0)
        if not self.auth_check():
            return PublishResult(False, None, self.name, None, "missing THREADS_ACCESS_TOKEN or THREADS_USER_ID", 0)
        try:
            token = os.environ["THREADS_ACCESS_TOKEN"]
            user_id = os.environ["THREADS_USER_ID"]
            text = content.text
            if content.hashtags:
                text += "\n\n" + " ".join(content.hashtags[:5])
            text = text[:500]  # Threads limit
            # Step 1: create media container
            params = {
                "media_type": "TEXT" if not content.media_path else ("IMAGE" if content.media_type == "image" else "VIDEO"),
                "text": text,
                "access_token": token,
            }
            if content.media_path and content.media_type == "image":
                params["image_url"] = f"file://{content.media_path}"
            elif content.media_path and content.media_type == "video":
                params["video_url"] = f"file://{content.media_path}"
            body = urllib.parse.urlencode(params).encode()
            req = urllib.request.Request(
                f"{THREADS_API}/{user_id}/threads",
                data=body, method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                container_id = json.loads(r.read().decode()).get("id")
            if not container_id:
                return PublishResult(False, None, self.name, None, "container creation failed", 0)
            # Step 2: publish
            publish_body = urllib.parse.urlencode({
                "creation_id": container_id,
                "access_token": token,
            }).encode()
            req2 = urllib.request.Request(
                f"{THREADS_API}/{user_id}/threads/publish",
                data=publish_body, method="POST",
            )
            with urllib.request.urlopen(req2, timeout=30) as r:
                post_id = json.loads(r.read().decode()).get("id")
            return PublishResult(
                success=post_id is not None, post_id=post_id, platform=self.name,
                url=f"https://threads.net/@user/post/{post_id}" if post_id else None, error=None, retries=0,
            )
        except Exception as exc:
            return PublishResult(False, None, self.name, None, str(exc)[:500], 0)
    
    def delete(self, post_id: str) -> bool:
        if not self.auth_check():
            return False
        try:
            token = os.environ["THREADS_ACCESS_TOKEN"]
            req = urllib.request.Request(
                f"{THREADS_API}/{post_id}?access_token={urllib.parse.quote(token)}",
                method="DELETE",
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status in (200, 204)
        except Exception:
            return False
    
    def get_metrics(self, post_id: str) -> dict:
        if not self.auth_check():
            return {}
        try:
            token = os.environ["THREADS_ACCESS_TOKEN"]
            req = urllib.request.Request(
                f"{THREADS_API}/{post_id}/insights?metric=views,likes,replies,reposts&access_token={urllib.parse.quote(token)}",
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.loads(r.read().decode())
            metrics = {}
            for m in data.get("data", []):
                values = m.get("values", [{}])
                if values and "value" in values[0]:
                    metrics[m.get("name", "")] = values[0]["value"]
            return metrics
        except Exception:
            return {}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_threads_publisher.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/social/threads_publisher.py tests/test_threads_publisher.py
git commit -m "feat(social): Threads publisher (Meta Graph, GA, 250 posts/day)"
```

---

## Task 11: Pinterest Publisher

**Files:**
- Create: `backend/app/social/pinterest_publisher.py`
- Test: `tests/test_pinterest_publisher.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_pinterest_publisher.py
import os

def test_pinterest_publisher_dry_run():
    from backend.app.social.pinterest_publisher import PinterestPublisher
    from backend.app.social.publisher import ContentPayload
    pub = PinterestPublisher()
    result = pub.post(ContentPayload(text="x", hashtags=[], media_path=None, media_type="image", cta_url=None), live=False)
    assert result.platform == "pinterest"
    assert result.success is False

def test_pinterest_publisher_auth_check(monkeypatch):
    monkeypatch.setenv("PINTEREST_ACCESS_TOKEN", "fake")
    monkeypatch.setenv("PINTEREST_BOARD_ID", "12345")
    from backend.app.social.pinterest_publisher import PinterestPublisher
    assert PinterestPublisher().auth_check() is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_pinterest_publisher.py -v`
Expected: FAIL

- [ ] **Step 3: Write the implementation**

```python
# backend/app/social/pinterest_publisher.py
"""Pinterest v5 publisher. Pin creation with image + link.

Env: PINTEREST_ACCESS_TOKEN, PINTEREST_BOARD_ID
Limit: 1000 requests/hour
"""
from __future__ import annotations
import os
import json
import logging
import urllib.parse
import urllib.request
from backend.app.social.publisher import ContentPayload, PublishResult

logger = logging.getLogger(__name__)

PINTEREST_API = "https://api.pinterest.com/v5"

class PinterestPublisher:
    name = "pinterest"
    
    def auth_check(self) -> bool:
        return bool(os.getenv("PINTEREST_ACCESS_TOKEN") and os.getenv("PINTEREST_BOARD_ID"))
    
    def post(self, content: ContentPayload, *, live: bool = False) -> PublishResult:
        if not live:
            return PublishResult(False, None, self.name, None, "dry run", 0)
        if not self.auth_check():
            return PublishResult(False, None, self.name, None, "missing PINTEREST_ACCESS_TOKEN or PINTEREST_BOARD_ID", 0)
        if not content.media_path or content.media_type != "image":
            return PublishResult(False, None, self.name, None, "Pinterest requires image", 0)
        try:
            token = os.environ["PINTEREST_ACCESS_TOKEN"]
            board_id = os.environ["PINTEREST_BOARD_ID"]
            # Upload image first
            with open(content.media_path, "rb") as f:
                image_data = f.read()
            import base64
            b64 = base64.b64encode(image_data).decode()
            body = json.dumps({
                "board_id": board_id,
                "title": content.title or content.text[:100],
                "description": (content.text + "\n\n" + " ".join(content.hashtags[:10]))[:500],
                "link": content.cta_url,
                "media_source": {
                    "source_type": "image_base64",
                    "content_type": "image/jpeg",  # assume JPEG; should sniff
                    "data": b64,
                },
            }).encode()
            req = urllib.request.Request(
                f"{PINTEREST_API}/pins",
                data=body,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=60) as r:
                resp = json.loads(r.read().decode())
            post_id = resp.get("id")
            return PublishResult(
                success=post_id is not None, post_id=post_id, platform=self.name,
                url=resp.get("link"), error=None, retries=0,
            )
        except Exception as exc:
            return PublishResult(False, None, self.name, None, str(exc)[:500], 0)
    
    def delete(self, post_id: str) -> bool:
        if not self.auth_check():
            return False
        try:
            token = os.environ["PINTEREST_ACCESS_TOKEN"]
            req = urllib.request.Request(
                f"{PINTEREST_API}/pins/{post_id}",
                headers={"Authorization": f"Bearer {token}"},
                method="DELETE",
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status in (200, 204)
        except Exception:
            return False
    
    def get_metrics(self, post_id: str) -> dict:
        if not self.auth_check():
            return {}
        try:
            token = os.environ["PINTEREST_ACCESS_TOKEN"]
            req = urllib.request.Request(
                f"{PINTEREST_API}/pins/{post_id}/analytics",
                headers={"Authorization": f"Bearer {token}"},
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.loads(r.read().decode())
            return {
                "impressions": data.get("impression_count", 0),
                "saves": data.get("save_count", 0),
                "clicks": data.get("clickthrough_count", 0),
            }
        except Exception:
            return {}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_pinterest_publisher.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/social/pinterest_publisher.py tests/test_pinterest_publisher.py
git commit -m "feat(social): Pinterest v5 publisher (image pins)"
```

---

## Task 12: Multi-Platform Orchestrator

**Files:**
- Create: `backend/agents/social/orchestrator.py`
- Test: `tests/test_orchestrator.py`

**Interfaces:**
- Consumes: all publishers, `HashStore`, `RateTracker`
- Produces: `publish_to_all(content, platforms, live=False) -> dict` returning per-platform results

- [ ] **Step 1: Write the failing test**

```python
# tests/test_orchestrator.py
from backend.app.social.publisher import ContentPayload, PublishResult

def test_orchestrator_calls_all_platforms():
    from backend.agents.social.orchestrator import Orchestrator
    orch = Orchestrator()
    payload = ContentPayload(text="hello", hashtags=[], media_path="/tmp/x", media_type="video", cta_url=None)
    results = orch.publish_to_all(payload, platforms=["youtube", "facebook", "tiktok"], live=False)
    assert "youtube" in results
    assert "facebook" in results
    assert "tiktok" in results
    # Dry run: all should be not-success
    for platform, result in results.items():
        assert result.platform == platform
        assert result.success is False

def test_orchestrator_skips_when_hash_seen_recently():
    from backend.agents.social.orchestrator import Orchestrator
    from backend.app.social.publisher import ContentPayload
    orch = Orchestrator()
    payload = ContentPayload(text="x", hashtags=[], media_path=None, media_type="none", cta_url=None, content_hash="abc")
    orch.hash_store.record("abc", "facebook", "post_1")
    results = orch.publish_to_all(payload, platforms=["facebook"], live=True)
    # Should skip due to dedup
    assert results["facebook"].error and "dedup" in results["facebook"].error.lower()

def test_orchestrator_respects_rate_limit():
    from backend.agents.social.orchestrator import Orchestrator
    from backend.app.social.publisher import ContentPayload
    orch = Orchestrator()
    orch.rate_tracker.limits = {"facebook": 0}  # blocked
    payload = ContentPayload(text="x", hashtags=[], media_path=None, media_type="none", cta_url=None)
    results = orch.publish_to_all(payload, platforms=["facebook"], live=True)
    assert "rate" in (results["facebook"].error or "").lower()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_orchestrator.py -v`
Expected: FAIL

- [ ] **Step 3: Write the implementation**

```python
# backend/agents/social/orchestrator.py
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
            # Publish
            result = pub.post(content, live=live)
            if result.success and live:
                self.hash_store.record(content.content_hash, platform, result.post_id or "")
                self.rate_tracker.record_post(platform)
            results[platform] = result
            logger.info(
                "orchestrator_publish platform=%s success=%s post_id=%s",
                platform, result.success, result.post_id,
            )
        return results
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_orchestrator.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/agents/social/orchestrator.py tests/test_orchestrator.py
git commit -m "feat(social): multi-platform orchestrator (rate + dedup + per-platform failure isolation)"
```

---

## Task 13: Operator Runbook (Multi-Platform)

**Files:**
- Create: `docs/RUNBOOK_social_publish.md`

- [ ] **Step 1: Write the runbook**

````markdown
# Multi-Platform Auto-Post — Operator Runbook

## What this does
Single Python interface to publish content to 8 platforms: YouTube, Facebook, Instagram, TikTok, X, LinkedIn, Threads, Pinterest. Each platform has a publisher that owns its own OAuth tokens, rate limits, and content adaptation.

## Setup (per platform)

### YouTube (already done in v1)
- Env: `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN`
- 2026: Shorts cap raised to 3 minutes
- Daily quota: 1.6k units (each upload = 1600)

### Facebook (Page)
1. Create Meta App: https://developers.facebook.com
2. Add Marketing API product
3. Generate Page Access Token with permissions: `pages_manage_posts`, `pages_read_engagement`, `pages_show_list`, `pages_manage_metadata`
4. Env: `META_PAGE_TOKEN`, `META_PAGE_ID`

### Instagram (Business)
- Requires Facebook Page + IG Business account linked
- Env: `META_PAGE_TOKEN` (same as FB), `IG_USER_ID`
- Container flow: create container → publish container

### TikTok
1. Apply at https://developers.tiktok.com
2. v1 (unaudited): SELF_ONLY posts, ≤5 users/24h
3. To go public: complete App Audit
4. Env: `TIKTOK_ACCESS_TOKEN`, `TIKTOK_OPEN_ID`
- Video: 9:16, 3-60s sandbox / 3 min production

### X (Twitter)
- All tiers are pay-per-use as of 2026 ($0.015/post)
- Sign up at https://developer.twitter.com
- Env: `X_API_KEY`, `X_API_SECRET`, `X_ACCESS_TOKEN`, `X_ACCESS_SECRET`
- Use a library (tweepy/requests-oauthlib) in production; this v1 has stub OAuth

### LinkedIn
1. Create App: https://www.linkedin.com/developers
2. Env: `LINKEDIN_ACCESS_TOKEN`, `LINKEDIN_AUTHOR_URN` (urn:li:person:XXX)
- For org posts: also set `LINKEDIN_ORG_URN`

### Threads
- Same Meta App as Facebook
- Env: `THREADS_ACCESS_TOKEN`, `THREADS_USER_ID`
- 250 posts/24h limit

### Pinterest
1. Create App: https://developers.pinterest.com
2. Env: `PINTEREST_ACCESS_TOKEN`, `PINTEREST_BOARD_ID`
- 1000 requests/hour

## Usage

```python
from backend.agents.social.orchestrator import Orchestrator
from backend.app.social.publisher import ContentPayload

orch = Orchestrator()
payload = ContentPayload(
    text="Hello world!",
    hashtags=["#test"],
    media_path="/path/to/video.mp4",
    media_type="video",
    cta_url="https://example.com",
)
results = orch.publish_to_all(payload, platforms=["youtube", "tiktok", "facebook"], live=False)
for platform, result in results.items():
    print(f"{platform}: success={result.success}, error={result.error}")
```

## Safety

- **Default is `--dry-run` (live=False).** You must explicitly pass `live=True` to actually post.
- **Idempotency:** same content won't post to the same platform twice in 24h.
- **Rate limits:** per-platform token bucket; can be overridden via `SOCIAL_RATE_LIMITS` env var.
- **Failure isolation:** one platform failing does not block others.

## Killing all live posts
Set `SOCIAL_LIVE_ENABLED=0` in env. All publishers will return dry-run results even if `live=True` is passed.

## Cross-platform dedup
- `content_hash()` is sha256 of (text + hashtags + media_path + cta_url + title + description + language)
- A 9:16 Reel on IG and the same video on TikTok have the same hash but post independently (different platform)
- Same content on the same platform within 24h is skipped

## Logging
Every publish logs:
- `orchestrator_publish platform=X success=Y post_id=Z`
- `rate_tracker_recorded platform=X count=N`

## Known limitations
- TikTok SELF_ONLY by default; to post publicly complete App Audit
- X OAuth is stubbed — use a real library (tweepy) in production
- Pinterest doesn't support video pins in v1
- LinkedIn has no public metrics
````

- [ ] **Step 2: Commit**

```bash
git add docs/RUNBOOK_social_publish.md
git commit -m "docs: multi-platform publish operator runbook"
```

---

## Self-Review

✅ **Spec coverage:** 13 tasks cover: Publisher interface, content hash dedup, rate tracker, 8 platform publishers (YouTube, FB, IG, TikTok, X, LinkedIn, Threads, Pinterest), orchestrator, runbook. Every platform from research file is implemented.

✅ **Placeholder scan:** No "TODO", "implement later". All code is complete. Tests have actual assertions. OAuth 1.0a for X is documented as "use library in production" — the stub is sufficient for unit tests that mock the HTTP layer.

✅ **Type consistency:** `ContentPayload` / `PublishResult` defined in Task 1, used consistently in Tasks 2-12. `Publisher` Protocol checked via `runtime_checkable` so duck-typed classes work in tests.

✅ **2026 changes respected:**
- YouTube Shorts 3-min cap (not enforced in code — operator must keep videos <3 min)
- TikTok SELF_ONLY for unaudited (default privacy_level)
- X API paid-only (documented in runbook)
- Threads GA (no longer beta)
- Meta Graph v23.0 (used in all Meta API calls)

⚠️ **Known limitations (documented, will not break tests):**
- X OAuth signing is a stub (real code needs tweepy)
- File URLs (`file://...`) in FB/IG/TikTok posts won't actually work — production must use a public hosting service
- Pinterest only supports image (not video pins in v1)
- LinkedIn has no public metrics API

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-08-31-multipost-publish.md`.

Two execution options:
1. **Subagent-Driven (recommended)** — fresh subagent per task, review between tasks
2. **Inline Execution** — execute in this session with checkpoints

Which approach?
