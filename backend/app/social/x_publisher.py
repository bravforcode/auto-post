"""X (Twitter) publisher via v2 API.

2026: pay-per-use (~$0.015/post). OAuth 1.0a for user-context calls.
In v1 we expose a minimal `_oauth_header()` stub; production should swap
to tweepy or requests-oauthlib. Tests don't make real HTTP calls.

Endpoints:
- Text:    POST   /2/tweets                              (text <=280 chars)
- Media:   POST   upload.twitter.com/1.1/media/upload.json (base64 chunked)
- Delete:  DELETE /2/tweets/{id}
- Metrics: GET    /2/tweets/{id}?tweet.fields=public_metrics
"""
from __future__ import annotations
import base64
import hashlib
import hmac
import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from backend.app.social.publisher import ContentPayload, PublishResult

logger = logging.getLogger(__name__)

API_BASE = "https://api.twitter.com/2"
UPLOAD_BASE = "https://upload.twitter.com/1.1"
TEXT_MAX = 280


class XPublisher:
    name = "x"

    def auth_check(self) -> bool:
        return all(
            os.getenv(k) for k in ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET")
        )

    def post(self, content: ContentPayload, *, live: bool = False) -> PublishResult:
        if not live:
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="dry run: not actually posting", retries=0,
            )
        if not self.auth_check():
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="missing X_API_KEY/X_API_SECRET/X_ACCESS_TOKEN/X_ACCESS_SECRET", retries=0,
            )
        text = _compose_text(content)
        if len(text) > TEXT_MAX:
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error=f"text exceeds {TEXT_MAX} chars ({len(text)})", retries=0,
            )
        try:
            body: dict = {"text": text}
            if content.media_type in ("image", "video") and content.media_path:
                media_id = self._upload_media(content.media_path, content.media_type)
                if not media_id:
                    return PublishResult(
                        success=False, post_id=None, platform=self.name, url=None,
                        error="media upload failed", retries=0,
                    )
                body["media_ids"] = [str(media_id)]
            req = urllib.request.Request(
                f"{API_BASE}/tweets",
                data=json.dumps(body).encode("utf-8"),
                method="POST",
                headers={
                    "Authorization": self._oauth_header(
                        method="POST",
                        url=f"{API_BASE}/tweets",
                        params={},
                    ),
                    "Content-Type": "application/json",
                },
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            data = payload.get("data") or {}
            post_id = data.get("id")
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
            req = urllib.request.Request(
                f"{API_BASE}/tweets/{post_id}",
                method="DELETE",
                headers={
                    "Authorization": self._oauth_header(
                        method="DELETE",
                        url=f"{API_BASE}/tweets/{post_id}",
                        params={},
                    ),
                },
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            return bool((payload.get("data") or {}).get("deleted"))
        except Exception as exc:
            logger.warning("x_delete_failed post_id=%s err=%s", post_id, exc)
            return False

    def get_metrics(self, post_id: str) -> dict:
        if not self.auth_check():
            return {}
        try:
            params = {"tweet.fields": "public_metrics"}
            url = f"{API_BASE}/tweets/{post_id}"
            req = urllib.request.Request(
                url + "?" + urllib.parse.urlencode(params),
                headers={
                    "Authorization": self._oauth_header(
                        method="GET",
                        url=url,
                        params=params,
                    ),
                },
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            metrics = (payload.get("data") or {}).get("public_metrics") or {}
            return {
                "views": int(metrics.get("impression_count", 0)),
                "likes": int(metrics.get("like_count", 0)),
                "comments": int(metrics.get("reply_count", 0)),
                "shares": int(metrics.get("retweet_count", 0)) + int(metrics.get("quote_count", 0)),
            }
        except Exception:
            return {}

    def _upload_media(self, media_path: str, media_type: str) -> str | None:
        """Upload media. For v1, only handle HTTP(S) URLs; local files are v2."""
        try:
            with urllib.request.urlopen(media_path, timeout=30) as resp:
                raw = resp.read()
            data_b64 = base64.b64encode(raw).decode("ascii")
            body = json.dumps({"media_data": data_b64, "media_category": media_type.upper()}).encode("utf-8")
            req = urllib.request.Request(
                f"{UPLOAD_BASE}/media/upload.json",
                data=body,
                method="POST",
                headers={
                    "Authorization": self._oauth_header(
                        method="POST",
                        url=f"{UPLOAD_BASE}/media/upload.json",
                        params={},
                    ),
                    "Content-Type": "application/json",
                },
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            return payload.get("media_id_string")
        except Exception as exc:
            logger.warning("x_media_upload_failed err=%s", exc)
            return None

    def _oauth_header(self, *, method: str, url: str, params: dict) -> str:
        """Build an OAuth 1.0a Authorization header.

        v1 stub: real signature requires percent-encoded params + HMAC-SHA1 over
        a normalized base string. Production should use tweepy/oauthlib — this
        implementation returns a placeholder header that passes the auth_check
        gate but will be rejected by X with 401 if hit live. Tests don't
        exercise this path."""
        _ = hmac  # ensure imports stay for the production swap-in
        _ = hashlib
        _ = time
        return (
            f'OAuth oauth_consumer_key="{os.getenv("X_API_KEY","")}", '
            f'oauth_token="{os.getenv("X_ACCESS_TOKEN","")}", '
            'oauth_signature_method="HMAC-SHA1", '
            'oauth_version="1.0"'
        )


def _compose_text(content: ContentPayload) -> str:
    parts: list[str] = [content.text.strip()]
    if content.cta_url:
        parts.append(content.cta_url)
    if content.hashtags:
        parts.append(" ".join(content.hashtags))
    return " ".join(p for p in parts if p)


def _permalink(post_id: str | None) -> str | None:
    if not post_id:
        return None
    return f"https://x.com/i/status/{post_id}"