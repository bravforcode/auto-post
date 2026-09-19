"""YouTube Data API v3 client — video upload via resumable endpoint.

Unlike TikTok (PULL_FROM_URL), YouTube requires the video BYTES: we stream the
public clip to a temp file (size-capped), then run the documented resumable flow:
  1) POST /upload/youtube/v3/videos?uploadType=resumable&part=snippet,status
     -> 200 + Location header
  2) PUT <Location> in chunks -> 200 {id: <video_id>} (308 + Range = keep going)

Auth: OAuth2 refresh-token exchange against https://oauth2.googleapis.com/token.
A bare API key CANNOT upload (read-only) — RuntimeError without refresh creds.
Access tokens are cached per-instance until ~60s before expiry.

Live behaviour is UNVERIFIED until real OAuth credentials are configured;
request shapes follow https://developers.google.com/youtube/v3/docs/videos/insert.
"""
from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_BASE = "https://www.googleapis.com/upload/youtube/v3/videos"
VIDEOS_BASE = "https://www.googleapis.com/youtube/v3/videos"

# Safety rails
MAX_DOWNLOAD_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB hard cap on remote fetch
CHUNK_SIZE = 8 * 1024 * 1024  # 8 MiB per PUT (multiple of 256 KiB per YT docs)



def _safe_privacy(value: str) -> str:
    privacy = value.strip().lower()
    if privacy not in {"private", "unlisted", "public"}:
        raise ValueError(f"unsupported YouTube privacy status: {value!r}")
    from backend.app.config import get_settings

    if get_settings().pilot_mode and privacy != "private":
        raise RuntimeError("PILOT_MODE refuses non-private YouTube uploads")
    return privacy


class YouTubeClient:
    def __init__(self, client_id: str = "", client_secret: str = "", refresh_token: str = "") -> None:
        from backend.app.config import get_settings

        settings = get_settings()
        self.client_id = client_id or settings.youtube_client_id
        self.client_secret = client_secret or settings.youtube_client_secret
        self.refresh_token = refresh_token or settings.youtube_refresh_token
        if not (self.client_id and self.client_secret and self.refresh_token):
            raise RuntimeError(
                "YouTube upload needs OAuth credentials: set YOUTUBE_CLIENT_ID, "
                "YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN (scope youtube.upload). "
                "A GOOGLE_API_KEY alone is read-only and cannot upload."
            )
        self._token: str | None = None
        self._token_exp: float = 0.0

    async def _access_token(self) -> str:
        """Refresh-token exchange, cached until 60s before expiry."""
        if self._token and time.time() < self._token_exp - 60:
            return self._token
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
        data = r.json()
        self._token = data["access_token"]
        self._token_exp = time.time() + int(data.get("expires_in", 3600))
        return self._token

    async def download_to_temp(self, video_url: str, max_bytes: int = MAX_DOWNLOAD_BYTES) -> Path:
        """Stream a public clip to a unique temp file with a hard size cap."""
        fd, tmp_name = tempfile.mkstemp(prefix="yt_upload_", suffix=".mp4")
        os.close(fd)
        tmp = Path(tmp_name)
        try:
            async with httpx.AsyncClient(timeout=300, follow_redirects=True) as dl:
                async with dl.stream("GET", video_url) as resp:
                    resp.raise_for_status()
                    total = 0
                    with tmp.open("wb") as f:
                        async for chunk in resp.aiter_bytes(1024 * 1024):
                            total += len(chunk)
                            if total > max_bytes:
                                raise ValueError(
                                    f"remote video exceeds {max_bytes} byte cap ({video_url})"
                                )
                            f.write(chunk)
            if tmp.stat().st_size == 0:
                raise ValueError(f"remote video is empty ({video_url})")
            return tmp
        except Exception:
            tmp.unlink(missing_ok=True)
            raise

    async def upload_from_url(
        self,
        video_url: str,
        title: str,
        description: str = "",
        privacy_status: str | None = None,
    ) -> dict[str, Any]:
        from backend.app.config import get_settings

        settings = get_settings()
        if settings.pilot_mode:
            raise RuntimeError("pilot uploads must use an allowlisted local asset, not a URL")
        privacy = _safe_privacy(privacy_status or settings.youtube_privacy_status)
        tmp = await self.download_to_temp(video_url)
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
        """Resumable upload of a local file: init session, then chunked PUTs."""
        from backend.app.config import get_settings

        settings = get_settings()
        privacy = _safe_privacy(privacy_status or settings.youtube_privacy_status)
        if settings.pilot_mode:
            from backend.app.pilot import allowed_asset_path, pilot_description, pilot_title

            path = allowed_asset_path(path)
            privacy = "private"
            title = pilot_title(title)
            description = pilot_description(description)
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
        size = path.stat().st_size
        async with httpx.AsyncClient(timeout=600) as client:
            init = await client.post(
                UPLOAD_BASE,
                params={"uploadType": "resumable", "part": "snippet,status"},
                json=meta,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json; charset=UTF-8",
                    "X-Upload-Content-Length": str(size),
                    "X-Upload-Content-Type": "video/mp4",
                },
            )
            if init.status_code != 200 or "location" not in init.headers:
                raise RuntimeError(f"YouTube resumable init failed ({init.status_code}): {init.text[:200]}")
            session_url = init.headers["location"]

            offset = 0
            with path.open("rb") as f:
                while offset < size:
                    f.seek(offset)
                    chunk = f.read(CHUNK_SIZE)
                    end = offset + len(chunk) - 1
                    put = await client.put(
                        session_url,
                        content=chunk,
                        headers={
                            "Authorization": f"Bearer {token}",
                            "Content-Type": "video/mp4",
                            "Content-Length": str(len(chunk)),
                            "Content-Range": f"bytes {offset}-{end}/{size}",
                        },
                    )
                    if put.status_code == 308:  # resume-incomplete — server confirms range
                        rng = put.headers.get("Range")
                        if rng and rng.startswith("bytes=0-"):
                            offset = int(rng.split("-")[1]) + 1
                        else:
                            offset = end + 1
                        continue
                    if put.status_code == 200:
                        result = put.json()
                        video_id = result.get("id", "")
                        observed_privacy = result.get("status", {}).get("privacyStatus")
                        if not video_id:
                            raise RuntimeError("YouTube upload response omitted video id")
                        if observed_privacy != privacy:
                            raise RuntimeError(
                                "YouTube provider privacy verification failed"
                            )
                        return {"video_id": video_id, "privacyStatus": observed_privacy}
                    raise RuntimeError(
                        f"YouTube upload failed ({put.status_code}): {put.text[:200]}"
                    )
        raise RuntimeError("YouTube upload ended without final response")


    async def delete_video(self, video_id: str) -> bool:
        """Delete one video for retention cleanup; 404 is already-cleaned success."""
        if not video_id:
            raise ValueError("video_id is required")
        token = await self._access_token()
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.delete(
                VIDEOS_BASE,
                params={"id": video_id},
                headers={"Authorization": f"Bearer {token}"},
            )
        if response.status_code in (200, 204, 404):
            return True
        raise RuntimeError(
            f"YouTube delete failed ({response.status_code}): {response.text[:200]}"
        )
