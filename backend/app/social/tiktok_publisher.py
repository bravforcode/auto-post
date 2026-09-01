"""TikTok publisher via Content Posting API v2 (open.tiktokapis.com).

Flow:
1. POST /post/publish/video/init/ -> publish_id
2. POST /post/publish/status/fetch/ (poll until PUBLISH_COMPLETE)
   poll every 10s, hard stop at 5 min.

2026 unaudited apps: privacy_level MUST be SELF_ONLY; rate limit is
5 posts / 24h / app. Polling handles server-side processing latency.

Endpoints:
- Init:     POST /post/publish/video/init/
- Status:   POST /post/publish/status/fetch/
- Metrics:  POST /video/query/  (view_count, like_count, comment_count, share_count)
- Delete:   returns False — TikTok does not expose public delete.
"""
from __future__ import annotations
import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from backend.app.social.publisher import ContentPayload, PublishResult

logger = logging.getLogger(__name__)

API_BASE = "https://open.tiktokapis.com/v2"
POLL_INTERVAL_SEC = 10
POLL_TIMEOUT_SEC = 300  # 5 minutes
STATUS_DONE = "PUBLISH_COMPLETE"
STATUS_FAILED = ("FAILED", "PUBLISH_FAILED")


class TikTokPublisher:
    name = "tiktok"

    def auth_check(self) -> bool:
        return bool(os.getenv("TIKTOK_ACCESS_TOKEN")) and bool(os.getenv("TIKTOK_OPEN_ID"))

    def post(self, content: ContentPayload, *, live: bool = False) -> PublishResult:
        if not live:
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="dry run: not actually posting", retries=0,
            )
        if not self.auth_check():
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="missing TIKTOK_ACCESS_TOKEN or TIKTOK_OPEN_ID", retries=0,
            )
        if content.media_type != "video" or not content.media_path:
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="TikTok requires video media", retries=0,
            )
        title = (content.title or content.text).strip()[:150]
        try:
            init_payload = {
                "post_info": {
                    "privacy_level": "SELF_ONLY",  # 2026 unaudited: forced
                    "title": title,
                },
                "source_info": {
                    "source": "PULL_FROM_URL",
                    "video_url": content.media_path,
                },
            }
            data = json.dumps(init_payload).encode("utf-8")
            req = urllib.request.Request(
                f"{API_BASE}/post/publish/video/init/",
                data=data, method="POST",
                headers={
                    "Authorization": f"Bearer {os.environ['TIKTOK_ACCESS_TOKEN']}",
                    "Content-Type": "application/json",
                },
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            if body.get("error", {}).get("code") not in ("ok", None, "0"):
                return PublishResult(
                    success=False, post_id=None, platform=self.name, url=None,
                    error=f"init failed: {body.get('error')}", retries=0,
                )
            publish_id = (body.get("data") or {}).get("publish_id")
            if not publish_id:
                return PublishResult(
                    success=False, post_id=None, platform=self.name, url=None,
                    error="no publish_id in init response", retries=0,
                )
            # Poll status
            final = self._poll_status(publish_id)
            if not final["done"]:
                return PublishResult(
                    success=False, post_id=None, platform=self.name, url=None,
                    error=f"poll timed out: status={final['status']}", retries=0,
                )
            if final["status"] in STATUS_FAILED:
                return PublishResult(
                    success=False, post_id=None, platform=self.name, url=None,
                    error=f"publish failed: {final['status']}", retries=0,
                )
            return PublishResult(
                success=True, post_id=publish_id, platform=self.name,
                url=None,  # TikTok does not return a public URL
                error=None, retries=0,
            )
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="ignore")[:500]
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error=f"http {exc.code}: {raw}", retries=0,
            )
        except Exception as exc:
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error=str(exc)[:500], retries=0,
            )

    def delete(self, post_id: str) -> bool:
        """TikTok Content Posting API does not expose public delete."""
        return False

    def get_metrics(self, post_id: str) -> dict:
        if not self.auth_check():
            return {}
        try:
            payload = {
                "filters": {"video_id": [post_id]},
                "fields": ["view_count", "like_count", "comment_count", "share_count"],
            }
            req = urllib.request.Request(
                f"{API_BASE}/video/query/",
                data=json.dumps(payload).encode("utf-8"),
                method="POST",
                headers={
                    "Authorization": f"Bearer {os.environ['TIKTOK_ACCESS_TOKEN']}",
                    "Content-Type": "application/json",
                },
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            videos = (body.get("data") or {}).get("videos") or []
            if not videos:
                return {}
            stats = videos[0]
            return {
                "views": int(stats.get("view_count", 0)),
                "likes": int(stats.get("like_count", 0)),
                "comments": int(stats.get("comment_count", 0)),
                "shares": int(stats.get("share_count", 0)),
            }
        except Exception:
            return {}

    def _poll_status(self, publish_id: str) -> dict:
        """Poll /post/publish/status/fetch/ until done or timeout."""
        deadline = time.monotonic() + POLL_TIMEOUT_SEC
        while time.monotonic() < deadline:
            time.sleep(POLL_INTERVAL_SEC)
            try:
                data = json.dumps({"publish_id": publish_id}).encode("utf-8")
                req = urllib.request.Request(
                    f"{API_BASE}/post/publish/status/fetch/",
                    data=data, method="POST",
                    headers={
                        "Authorization": f"Bearer {os.environ['TIKTOK_ACCESS_TOKEN']}",
                        "Content-Type": "application/json",
                    },
                )
                with urllib.request.urlopen(req, timeout=30) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                status = (body.get("data") or {}).get("status", "")
                if status == STATUS_DONE:
                    return {"done": True, "status": status}
                if status in STATUS_FAILED:
                    return {"done": True, "status": status}
            except Exception as exc:
                logger.warning("tiktok_poll_error publish_id=%s err=%s", publish_id, exc)
        return {"done": False, "status": "TIMEOUT"}