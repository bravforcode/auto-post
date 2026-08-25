"""TikTok Content Posting API client (spec gap: TikTok publish).

API: POST /v2/post/publish/video/init/  (source=PULL_FROM_URL)
     GET  /v2/post/publish/status/fetch/
Docs: https://developers.facebook.com/... no — https://developers.tiktok.com/doc/content-posting-api-get-started

Safety defaults:
- privacy_level defaults to SELF_ONLY (draft-like; nothing goes public by accident).
- Requires TIKTOK_ACCESS_TOKEN (OAuth user token with video.publish scope).
- PULL_FROM_URL requires the domain to be allow-listed in the TikTok app
  (sandbox: declared URLs only) — R2 public base URL must be registered there.

NOTE: verified against live API is impossible without real credentials —
unit tests mock httpx and assert request shape; treat live behaviour as
unverified until a token is configured.
"""
import logging

import httpx

from backend.app.config import settings

logger = logging.getLogger(__name__)

BASE = "https://open.tiktokapis.com/v2/post/publish"


class TikTokClient:
    def __init__(self, access_token: str | None = None) -> None:
        self.token = access_token or settings.tiktok_access_token
        if not self.token:
            raise RuntimeError("TikTok publishing requires TIKTOK_ACCESS_TOKEN")

    async def publish_from_url(self, video_url: str, title: str) -> dict:
        """Init a PULL_FROM_URL upload. Returns {"publish_id": ...} on success."""
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(
                f"{BASE}/video/init/",
                headers={
                    "Authorization": f"Bearer {self.token}",
                    "Content-Type": "application/json; charset=utf-8",
                },
                json={
                    "post_info": {
                        "title": title[:2200],
                        "privacy_level": settings.tiktok_privacy_level,
                    },
                    "source_info": {"source": "PULL_FROM_URL", "video_url": video_url},
                },
            )
            data = r.json()
        if r.status_code != 200 or "publish_id" not in (data.get("data") or {}):
            err = data.get("error") or {}
            raise RuntimeError(f"TikTok init failed ({r.status_code}): {err}")
        return {"publish_id": data["data"]["publish_id"]}

    async def fetch_status(self, publish_id: str) -> dict:
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(
                f"{BASE}/status/fetch/",
                headers={
                    "Authorization": f"Bearer {self.token}",
                    "Content-Type": "application/json; charset=utf-8",
                },
                json={"publish_id": publish_id},
            )
            return r.json()
