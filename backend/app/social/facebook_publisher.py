"""Facebook Page publisher via Meta Graph API v23.0.

Endpoints:
- Text:    POST   /{page_id}/feed          (param: message)
- Photo:   POST   /{page_id}/photos        (caption + url)
- Video:   POST   /{page_id}/videos        (description + file_url; 9:16 = Reels)
- Delete:  DELETE /{post_id}
- Metrics: GET    /{post_id}/insights?metric=post_impressions,post_reactions_by_type_total

v1 (current): stdlib only (urllib). No media upload from local files in v1 —
media_path must be a public URL. Local-file upload is a v2 follow-up.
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


class FacebookPublisher:
    name = "facebook"

    def auth_check(self) -> bool:
        return bool(os.getenv("META_PAGE_TOKEN")) and bool(os.getenv("META_PAGE_ID"))

    def post(self, content: ContentPayload, *, live: bool = False) -> PublishResult:
        if not live:
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="dry run: not actually posting", retries=0,
            )
        if not self.auth_check():
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="missing META_PAGE_TOKEN or META_PAGE_ID", retries=0,
            )
        message = _compose_message(content)
        page_id = os.environ["META_PAGE_ID"]
        token = os.environ["META_PAGE_TOKEN"]
        try:
            if content.media_type == "image" and content.media_path:
                endpoint = f"{GRAPH_API}/{page_id}/photos"
                data = urllib.parse.urlencode({
                    "caption": message,
                    "url": content.media_path,
                    "access_token": token,
                }).encode("utf-8")
            elif content.media_type == "video" and content.media_path:
                endpoint = f"{GRAPH_API}/{page_id}/videos"
                data = urllib.parse.urlencode({
                    "description": message,
                    "file_url": content.media_path,
                    "access_token": token,
                }).encode("utf-8")
            else:
                endpoint = f"{GRAPH_API}/{page_id}/feed"
                data = urllib.parse.urlencode({
                    "message": message,
                    "access_token": token,
                }).encode("utf-8")
            req = urllib.request.Request(endpoint, data=data, method="POST")
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            post_id = payload.get("id") or payload.get("post_id")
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
            logger.warning("facebook_delete_failed post_id=%s err=%s", post_id, exc)
            return False

    def get_metrics(self, post_id: str) -> dict:
        if not self.auth_check():
            return {}
        try:
            token = os.environ["META_PAGE_TOKEN"]
            endpoint = f"{GRAPH_API}/{post_id}/insights"
            params = urllib.parse.urlencode({
                "metric": "post_impressions,post_reactions_by_type_total",
                "access_token": token,
            })
            req = urllib.request.Request(f"{endpoint}?{params}")
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            out: dict = {"views": 0, "likes": 0, "comments": 0, "shares": 0}
            for entry in payload.get("data", []):
                name = entry.get("name")
                value = (entry.get("values") or [{}])[0].get("value", 0)
                if name == "post_impressions":
                    out["views"] = int(value)
                elif name == "post_reactions_by_type_total":
                    if isinstance(value, dict):
                        out["likes"] = int(sum(value.values()))
                    else:
                        out["likes"] = int(value)
            return out
        except Exception:
            return {}


def _compose_message(content: ContentPayload) -> str:
    """Build the post body: text + cta + hashtags."""
    parts: list[str] = [content.text.strip()]
    if content.cta_url:
        parts.append(content.cta_url)
    if content.hashtags:
        parts.append(" ".join(content.hashtags))
    return "\n".join(p for p in parts if p)


def _permalink(post_id: str | None) -> str | None:
    if not post_id:
        return None
    return f"https://facebook.com/{post_id}"