"""Pinterest publisher via v5 API.

Endpoints:
- Pin:     POST   /pins
              board_id, title, description (<=500 chars), link,
              media_source (image_base64 or url)
- Delete:  DELETE /pins/{id}
- Metrics: GET    /pins/{id}/analytics (impression_count, save_count, clickthrough_count)

v1 (current): media_path must be a public URL. Base64 upload deferred to v2.
Limit: 1000 requests/hour (handled by rate_tracker, not here).
"""
from __future__ import annotations
import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request
from backend.app.social.publisher import ContentPayload, PublishResult

logger = logging.getLogger(__name__)

API_BASE = "https://api.pinterest.com/v5"
DESC_MAX = 500


class PinterestPublisher:
    name = "pinterest"

    def auth_check(self) -> bool:
        return bool(os.getenv("PINTEREST_ACCESS_TOKEN")) and bool(os.getenv("PINTEREST_BOARD_ID"))

    def post(self, content: ContentPayload, *, live: bool = False) -> PublishResult:
        if not live:
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="dry run: not actually posting", retries=0,
            )
        if not self.auth_check():
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="missing PINTEREST_ACCESS_TOKEN or PINTEREST_BOARD_ID", retries=0,
            )
        if content.media_type != "image" or not content.media_path:
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="Pinterest requires image media", retries=0,
            )
        title = (content.title or content.text).strip()[:100]
        description = _compose_description(content)
        if len(description) > DESC_MAX:
            description = description[: DESC_MAX - 1] + "…"
        try:
            payload = {
                "board_id": os.environ["PINTEREST_BOARD_ID"],
                "title": title,
                "description": description,
                "media_source": {"source_type": "image_url", "url": content.media_path},
            }
            if content.cta_url:
                payload["link"] = content.cta_url
            req = urllib.request.Request(
                f"{API_BASE}/pins",
                data=json.dumps(payload).encode("utf-8"),
                method="POST",
                headers={
                    "Authorization": f"Bearer {os.environ['PINTEREST_ACCESS_TOKEN']}",
                    "Content-Type": "application/json",
                },
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            post_id = body.get("id")
            return PublishResult(
                success=bool(post_id), post_id=post_id, platform=self.name,
                url=_permalink(post_id), error=None, retries=0,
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
        if not self.auth_check():
            return False
        try:
            req = urllib.request.Request(
                f"{API_BASE}/pins/{post_id}",
                method="DELETE",
                headers={
                    "Authorization": f"Bearer {os.environ['PINTEREST_ACCESS_TOKEN']}",
                },
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.status in (200, 204)
        except Exception as exc:
            logger.warning("pinterest_delete_failed post_id=%s err=%s", post_id, exc)
            return False

    def get_metrics(self, post_id: str) -> dict:
        if not self.auth_check():
            return {}
        try:
            req = urllib.request.Request(
                f"{API_BASE}/pins/{post_id}/analytics",
                headers={
                    "Authorization": f"Bearer {os.environ['PINTEREST_ACCESS_TOKEN']}",
                },
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            out: dict = {"views": 0, "likes": 0, "comments": 0, "shares": 0}
            for key, dest in (
                ("impression_count", "views"),
                ("save_count", "likes"),
                ("clickthrough_count", "shares"),
            ):
                if key in payload:
                    out[dest] = int(payload[key])
            return out
        except Exception:
            return {}


def _compose_description(content: ContentPayload) -> str:
    parts: list[str] = [content.text.strip()]
    if content.hashtags:
        parts.append(" ".join(content.hashtags))
    return "\n\n".join(p for p in parts if p)


def _permalink(post_id: str | None) -> str | None:
    if not post_id:
        return None
    return f"https://www.pinterest.com/pin/{post_id}/"