"""Instagram publisher via Meta Graph API (shared token with Facebook Page).

Two-step container flow:
1. POST /{ig_user_id}/media         -> creation_id
2. POST /{ig_user_id}/media_publish -> publish creation_id

Endpoints:
- Image:  media_type omitted, image_url + caption (caption <=2200 chars)
- Reels:   media_type=REELS,        video_url + caption
- Story:   media_type=STORIES,      image_url / video_url (not in v1)
- Delete:  DELETE /{post_id}
- Metrics: GET    /{post_id}/insights?metric=impressions,reach,likes,comments

v1 (current): media_path must be a public URL. Local upload is v2.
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

GRAPH_API = "https://graph.facebook.com/v23.0"
CAPTION_MAX = 2200


class InstagramPublisher:
    name = "instagram"

    def auth_check(self) -> bool:
        return bool(os.getenv("META_PAGE_TOKEN")) and bool(os.getenv("IG_USER_ID"))

    def post(self, content: ContentPayload, *, live: bool = False) -> PublishResult:
        if not live:
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="dry run: not actually posting", retries=0,
            )
        if not self.auth_check():
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="missing META_PAGE_TOKEN or IG_USER_ID", retries=0,
            )
        if content.media_type not in ("image", "video"):
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="Instagram requires image or video media", retries=0,
            )
        if not content.media_path:
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="media_path required for Instagram", retries=0,
            )
        caption = _compose_caption(content)
        if len(caption) > CAPTION_MAX:
            caption = caption[: CAPTION_MAX - 1] + "…"
        ig_user_id = os.environ["IG_USER_ID"]
        token = os.environ["META_PAGE_TOKEN"]
        try:
            # Step 1: create container
            container_params: dict = {
                "caption": caption,
                "access_token": token,
            }
            if content.media_type == "image":
                container_params["image_url"] = content.media_path
            else:
                container_params["media_type"] = "REELS"
                container_params["video_url"] = content.media_path
            creation_id = self._create_container(ig_user_id, container_params)
            if not creation_id:
                return PublishResult(
                    success=False, post_id=None, platform=self.name, url=None,
                    error="container creation failed", retries=0,
                )
            # Step 2: publish
            data = urllib.parse.urlencode({
                "creation_id": creation_id,
                "access_token": token,
            }).encode("utf-8")
            req = urllib.request.Request(
                f"{GRAPH_API}/{ig_user_id}/media_publish",
                data=data, method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            post_id = payload.get("id")
            return PublishResult(
                success=bool(post_id), post_id=post_id, platform=self.name,
                url=_permalink(post_id), error=None, retries=0,
            )
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="ignore")[:500]
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error=f"http {exc.code}: {body}", retries=0,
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
            token = os.environ["META_PAGE_TOKEN"]
            endpoint = f"{GRAPH_API}/{post_id}"
            data = urllib.parse.urlencode({"access_token": token}).encode("utf-8")
            req = urllib.request.Request(endpoint, data=data, method="DELETE")
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            return bool(payload.get("success"))
        except Exception as exc:
            logger.warning("instagram_delete_failed post_id=%s err=%s", post_id, exc)
            return False

    def get_metrics(self, post_id: str) -> dict:
        if not self.auth_check():
            return {}
        try:
            token = os.environ["META_PAGE_TOKEN"]
            endpoint = f"{GRAPH_API}/{post_id}/insights"
            params = urllib.parse.urlencode({
                "metric": "impressions,reach,likes,comments",
                "access_token": token,
            })
            req = urllib.request.Request(f"{endpoint}?{params}")
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            out: dict = {"views": 0, "likes": 0, "comments": 0, "shares": 0, "reach": 0}
            for entry in payload.get("data", []):
                name = entry.get("name")
                value = (entry.get("values") or [{}])[0].get("value", 0)
                if name in out:
                    out[name if name != "impressions" else "views"] = int(value)
            return out
        except Exception:
            return {}

    def _create_container(self, ig_user_id: str, params: dict) -> str | None:
        data = urllib.parse.urlencode(params).encode("utf-8")
        endpoint = f"{GRAPH_API}/{ig_user_id}/media"
        req = urllib.request.Request(endpoint, data=data, method="POST")
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return payload.get("id")


def _compose_caption(content: ContentPayload) -> str:
    parts: list[str] = [content.text.strip()]
    if content.cta_url:
        parts.append(content.cta_url)
    if content.hashtags:
        parts.append(" ".join(content.hashtags))
    return "\n\n".join(p for p in parts if p)


def _permalink(post_id: str | None) -> str | None:
    if not post_id:
        return None
    return f"https://instagram.com/p/{post_id}/"