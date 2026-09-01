"""YouTube publisher. Wraps automation/youtube_pipeline.py into the
new Publisher interface.

v1 (current): Shorts only. 2026 cap is 3 minutes, not 60s.
v1 (current): No scheduling (immediate publish). For scheduled, use
content.scheduled_at and queue via the existing reels_queue table.
"""
from __future__ import annotations
import os
import logging
import subprocess
import sys
from pathlib import Path
from backend.app.social.publisher import ContentPayload, PublishResult

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent  # backend/app/social -> repo root
PIPELINE_SCRIPT = REPO_ROOT / "automation" / "youtube_pipeline.py"
CLIPS_DIR = REPO_ROOT / "clips"


class YouTubePublisher:
    name = "youtube"

    def auth_check(self) -> bool:
        return bool(
            os.getenv("YOUTUBE_CLIENT_ID")
            and os.getenv("YOUTUBE_CLIENT_SECRET")
            and os.getenv("YOUTUBE_REFRESH_TOKEN")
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
                error="missing YOUTUBE_CLIENT_ID/SECRET/REFRESH_TOKEN", retries=0,
            )
        if not content.media_path or not Path(content.media_path).exists():
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="media_path required and must exist", retries=0,
            )
        if content.media_type != "video":
            return PublishResult(
                success=False, post_id=None, platform=self.name, url=None,
                error="YouTube requires video media", retries=0,
            )
        try:
            # Copy the file into clips/ (existing pipeline expects this)
            CLIPS_DIR.mkdir(exist_ok=True)
            target = CLIPS_DIR / Path(content.media_path).name
            if Path(content.media_path).resolve() != target.resolve():
                import shutil
                shutil.copy(content.media_path, target)
            # Run the pipeline CLI
            env = os.environ.copy()
            env.setdefault(
                "DATABASE_URL", "sqlite+aiosqlite:///" + str(REPO_ROOT / "auto_post.db")
            )
            result = subprocess.run(
                [sys.executable, str(PIPELINE_SCRIPT),
                 "--enqueue", "--auto-approve", "--publish", "--yes"],
                capture_output=True, text=True, env=env, timeout=600,
            )
            if result.returncode != 0:
                return PublishResult(
                    success=False, post_id=None, platform=self.name, url=None,
                    error=f"pipeline failed: {result.stderr[:500]}", retries=0,
                )
            # Parse the last "video=https://youtu.be/..." line
            video_id = None
            for line in result.stdout.splitlines():
                if "video=https://youtu.be/" in line:
                    video_id = line.split("video=https://youtu.be/")[1].strip()
                    break
            return PublishResult(
                success=video_id is not None,
                post_id=video_id,
                platform=self.name,
                url=f"https://youtu.be/{video_id}" if video_id else None,
                error=None, retries=0,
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
            token = self._get_access_token()
            import httpx
            r = httpx.delete(
                f"https://www.googleapis.com/youtube/v3/videos?id={post_id}",
                headers={"Authorization": f"Bearer {token}"},
                timeout=30,
            )
            return r.status_code in (200, 204)
        except Exception as exc:
            logger.warning("youtube_delete_failed post_id=%s err=%s", post_id, exc)
            return False

    def get_metrics(self, post_id: str) -> dict:
        if not self.auth_check():
            return {}
        try:
            token = self._get_access_token()
            import httpx
            r = httpx.get(
                "https://www.googleapis.com/youtube/v3/videos",
                params={"part": "statistics", "id": post_id},
                headers={"Authorization": f"Bearer {token}"},
                timeout=30,
            )
            data = r.json()
            stats = data.get("items", [{}])[0].get("statistics", {})
            return {
                "views": int(stats.get("viewCount", 0)),
                "likes": int(stats.get("likeCount", 0)),
                "comments": int(stats.get("commentCount", 0)),
            }
        except Exception:
            return {}

    def _get_access_token(self) -> str:
        import httpx
        r = httpx.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": os.environ["YOUTUBE_CLIENT_ID"],
                "client_secret": os.environ["YOUTUBE_CLIENT_SECRET"],
                "refresh_token": os.environ["YOUTUBE_REFRESH_TOKEN"],
                "grant_type": "refresh_token",
            },
            timeout=30,
        )
        r.raise_for_status()
        return r.json()["access_token"]
