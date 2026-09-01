"""Threads publisher via Meta graph.threads.net v1.0.

Container flow (same shape as Instagram):
1. POST /{user_id}/threads          -> creation_id
2. POST /{user_id}/threads/publish  -> publish creation_id

Endpoints:
- Text:   media_type=TEXT,  text (<=500 chars)
- Image:  media_type=IMAGE, image_url
- Video:  media_type=VIDEO, video_url
- Delete: DELETE /{post_id}
- Metrics: GET /{post_id}/insights?metric=views,likes,replies,reposts

2026 GA: 250 posts/24h per user.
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

GRAPH_API = "https://graph.threads.net/v1.0"
TEXT_MAX = 500


class ThreadsPublisher:
    name = "threads"

    def auth_check(self) -> bool:
        return bool(os.getenv("THREADS_ACCESS_TOKEN")) and bool(os.getenv("THREADS_USER_ID"))

    def post(self, content: ContentPayload, *, live: bool = False) -> PublishResult:
        if not live:
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="dry run: not actually posting", retries=0,
            )
        if not self.auth_check():
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="missing THREADS_ACCESS_TOKEN or THREADS_USER_ID", retries=0,
            )
        text = _compose_text(content)
        if len(text) > TEXT_MAX:
            text = text[: TEXT_MAX - 1] + "…"
        user_id = os.environ["THREADS_USER_ID"]
        token = os.environ["THREADS_ACCESS_TOKEN"]
        try:
            container_params: dict = {
                "media_type": "TEXT" if content.media_type == "none" else content.media_type.upper(),
                "text": text,
                "access_token": token,
            }
            if content.media_type == "image" and content.media_path:
                container_params["image_url"] = content.media_path
            elif content.media_type == "video" and content.media_path:
                container_params["video_url"] = content.media_path
            creation_id = self._create_container(user_id, container_params)
            if not creation_id:
                return PublishResult(
                    success=False, post_id=None, platform=self.name, url=None,
                    error="container creation failed", retries=0,
                )
            data = urllib.parse.urlencode({
                "creation_id": creation_id,
                "access_token": token,
            }).encode("utf-8")
            req = urllib.request.Request(
                f"{GRAPH_API}/{user_id}/threads/publish",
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
            token = os.environ["THREADS_ACCESS_TOKEN"]
            endpoint = f"{GRAPH_API}/{post_id}"
            data = urllib.parse.urlencode({"access_token": token}).encode("utf-8")
            req = urllib.request.Request(endpoint, data=data, method="DELETE")
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            return bool(payload.get("success"))
        except Exception as exc:
            logger.warning("threads_delete_failed post_id=%s err=%s", post_id, exc)
            return False

    def get_metrics(self, post_id: str) -> dict:
        if not self.auth_check():
            return {}
        try:
            token = os.environ["THREADS_ACCESS_TOKEN"]
            endpoint = f"{GRAPH_API}/{post_id}/insights"
            params = urllib.parse.urlencode({
                "metric": "views,likes,replies,reposts",
                "access_token": token,
            })
            req = urllib.request.Request(f"{endpoint}?{params}")
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            out: dict = {"views": 0, "likes": 0, "comments": 0, "shares": 0}
            for entry in payload.get("data", []):
                name = entry.get("name")
                value = (entry.get("values") or [{}])[0].get("value", 0)
                if name == "views":
                    out["views"] = int(value)
                elif name == "likes":
                    out["likes"] = int(value)
                elif name == "replies":
                    out["comments"] = int(value)
                elif name == "reposts":
                    out["shares"] = int(value)
            return out
        except Exception:
            return {}

    def _create_container(self, user_id: str, params: dict) -> str | None:
        data = urllib.parse.urlencode(params).encode("utf-8")
        endpoint = f"{GRAPH_API}/{user_id}/threads"
        req = urllib.request.Request(endpoint, data=data, method="POST")
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return payload.get("id")


def _compose_text(content: ContentPayload) -> str:
    parts: list[str] = [content.text.strip()]
    if content.cta_url:
        parts.append(content.cta_url)
    if content.hashtags:
        parts.append(" ".join(content.hashtags))
    return "\n\n".join(p for p in parts if p)


def _permalink(post_id: str | None) -> str | None:
    if not post_id:
        return None
    return f"https://www.threads.net/t/{post_id}"