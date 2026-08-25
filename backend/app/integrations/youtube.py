"""YouTube Data API v3 client — video upload via resumable endpoint.

Unlike TikTok (PULL_FROM_URL), YouTube requires the video BYTES: we download
the public clip to a temp file, then run the documented 2-step resumable flow:
  1) POST /upload/youtube/v3/videos?uploadType=resumable&part=snippet,status
     -> 200 + Location header
  2) PUT <Location> with the bytes -> 200 {id: <video_id>}

Auth: OAuth2 refresh-token exchange against https://oauth2.googleapis.com/token.
A bare API key CANNOT upload (read-only) — RuntimeError without refresh creds.

Live behaviour is UNVERIFIED until real OAuth credentials are configured;
request shapes below follow the official docs
(https://developers.google.com/youtube/v3/docs/videos/insert).
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

import httpx

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_BASE = "https://www.googleapis.com/upload/youtube/v3/videos"


class YouTubeClient:
    def __init__(self, client_id: str = "", client_secret: str = "", refresh_token: str = "") -> None:
        from backend.app.config import settings

        self.client_id = client_id or settings.youtube_client_id
        self.client_secret = client_secret or settings.youtube_client_secret
        self.refresh_token = refresh_token or settings.youtube_refresh_token
        if not (self.client_id and self.client_secret and self.refresh_token):
            raise RuntimeError(
                "YouTube upload needs OAuth credentials: set YOUTUBE_CLIENT_ID, "
                "YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN (scope youtube.upload). "
                "A GOOGLE_API_KEY alone is read-only and cannot upload."
            )

    async def _access_token(self) -> str:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                TOKEN_URL,
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "refresh_token": self.refresh_token,
                    "grant_type": "refresh_token",
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        if r.status_code != 200:
            raise RuntimeError(f"YouTube token exchange failed ({r.status_code}): {r.text[:200]}")
        return r.json()["access_token"]

    async def upload_from_url(
        self,
        video_url: str,
        title: str,
        description: str = "",
        privacy_status: str | None = None,
    ) -> dict[str, Any]:
        """Download the public clip, then resumable-upload it. Returns {"video_id": ...}."""
        from backend.app.config import settings

        privacy = privacy_status or settings.youtube_privacy_status
        tmp = Path(tempfile.gettempdir()) / f"yt_upload_{abs(hash(video_url))}.mp4"
        async with httpx.AsyncClient(timeout=300, follow_redirects=True) as dl:
            r = await dl.get(video_url)
            r.raise_for_status()
            tmp.write_bytes(r.content)
        try:
            return await self.upload_file(tmp, title=title, description=description, privacy_status=privacy)
        finally:
            tmp.unlink(missing_ok=True)

    async def upload_file(
        self,
        path: Path,
        title: str,
        description: str = "",
        privacy_status: str | None = None,
    ) -> dict[str, Any]:
        from backend.app.config import settings

        privacy = privacy_status or settings.youtube_privacy_status
        token = await self._access_token()
        meta = {
            "snippet": {
                "title": title[:100],
                "description": description[:5000],
                "categoryId": settings.youtube_category_id,
            },
            "status": {
                "privacyStatus": privacy,
                "selfDeclaredMadeForKids": False,
            },
        }
        async with httpx.AsyncClient(timeout=600) as client:
            init = await client.post(
                UPLOAD_BASE,
                params={"uploadType": "resumable", "part": "snippet,status"},
                json=meta,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json; charset=UTF-8",
                    "X-Upload-Content-Length": str(path.stat().st_size),
                    "X-Upload-Content-Type": "video/mp4",
                },
            )
            if init.status_code != 200 or "location" not in init.headers:
                raise RuntimeError(f"YouTube resumable init failed ({init.status_code}): {init.text[:200]}")
            session_url = init.headers["location"]
            put = await client.put(
                session_url,
                content=path.read_bytes(),
                headers={"Content-Type": "video/mp4", "Content-Length": str(path.stat().st_size)},
            )
        if put.status_code != 200:
            raise RuntimeError(f"YouTube upload failed ({put.status_code}): {put.text[:200]}")
        video_id = put.json().get("id", "")
        return {"video_id": video_id, "privacyStatus": privacy}
