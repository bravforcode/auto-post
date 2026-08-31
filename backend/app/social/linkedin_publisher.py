"""LinkedIn publisher via v2 API (ugcPosts).

Endpoints:
- Text:   POST   /ugcPosts
            author=urn:li:person:{urn}, lifecycleState=PUBLISHED,
            shareCommentary.text, visibility=PUBLIC
- Delete: DELETE /ugcPosts/{id}
- Metrics: LinkedIn doesn't expose public insights; always returns {}.

v1 (current): text-only posts. Asset uploads (images/video) require a
separate /assets endpoint + 2-step UGC flow; deferred to v2.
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

API_BASE = "https://api.linkedin.com/v2"


class LinkedInPublisher:
    name = "linkedin"

    def auth_check(self) -> bool:
        return bool(os.getenv("LINKEDIN_ACCESS_TOKEN")) and bool(os.getenv("LINKEDIN_AUTHOR_URN"))

    def post(self, content: ContentPayload, *, live: bool = False) -> PublishResult:
        if not live:
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="dry run: not actually posting", retries=0,
            )
        if not self.auth_check():
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="missing LINKEDIN_ACCESS_TOKEN or LINKEDIN_AUTHOR_URN", retries=0,
            )
        commentary = _compose_commentary(content)
        urn = os.environ["LINKEDIN_AUTHOR_URN"]
        author = urn if urn.startswith("urn:li:") else f"urn:li:person:{urn}"
        try:
            payload = {
                "author": author,
                "lifecycleState": "PUBLISHED",
                "specificContent": {
                    "com.linkedin.ugc.ShareContent": {
                        "shareCommentary": {"text": commentary},
                        "shareMediaCategory": "NONE",
                    },
                },
                "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
            }
            req = urllib.request.Request(
                f"{API_BASE}/ugcPosts",
                data=json.dumps(payload).encode("utf-8"),
                method="POST",
                headers={
                    "Authorization": f"Bearer {os.environ['LINKEDIN_ACCESS_TOKEN']}",
                    "Content-Type": "application/json",
                    "X-Restli-Protocol-Version": "2.0.0",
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
                f"{API_BASE}/ugcPosts/{post_id}",
                method="DELETE",
                headers={
                    "Authorization": f"Bearer {os.environ['LINKEDIN_ACCESS_TOKEN']}",
                    "X-Restli-Protocol-Version": "2.0.0",
                },
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.status in (200, 204)
        except Exception as exc:
            logger.warning("linkedin_delete_failed post_id=%s err=%s", post_id, exc)
            return False

    def get_metrics(self, post_id: str) -> dict:
        """LinkedIn doesn't expose public insights for organic posts."""
        if not self.auth_check():
            return {}
        return {}


def _compose_commentary(content: ContentPayload) -> str:
    parts: list[str] = [content.text.strip()]
    if content.cta_url:
        parts.append(content.cta_url)
    if content.hashtags:
        parts.append(" ".join(content.hashtags))
    return "\n\n".join(p for p in parts if p)


def _permalink(post_id: str | None) -> str | None:
    if not post_id:
        return None
    # post_id is urn:li:ugcPost:{id} or just {id}
    clean = post_id.split(":")[-1] if post_id else None
    if not clean:
        return None
    return f"https://www.linkedin.com/feed/update/urn:li:ugcPost:{clean}/"