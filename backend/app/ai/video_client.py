"""Video client (Task 10): Pexels stock + FFmpeg assembly.

Composes a vertical short-form video (720x1280, 9:16) from a list of
``VideoScene`` entries. Per-scene we try to fetch a Pexels clip matching the
``visual_query``; if no API key is configured or the fetch fails we fall back
to a solid-color placeholder so the pipeline still produces a valid MP4.

Pipeline (in a temp dir per call):
    1. For each scene:  raw = _fetch_pexels_clip(...) | _generate_placeholder_clip(...)
    2. For each scene:  cut  = _cut_clip(raw, duration_sec) -> 720x1280
    3.                  concat = _concat_clips([cuts])  (ffmpeg concat demuxer)
    4.                  _add_audio_and_finalize(concat, audio, output) -> H.264/AAC

All failures are best-effort: returns ``None`` rather than raising. Video is
considered a non-critical output, so callers should treat ``None`` as "skip the
post" rather than as a hard error.

Env:
    PEXELS_API_KEY — optional. Empty = placeholder clips only.
    ffmpeg binary must be on PATH (no fallback to imageio/av).
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Sequence

from backend.app.ai.content_types import VideoScene

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Module constants
# ---------------------------------------------------------------------------

PEXELS_VIDEOS_URL = "https://api.pexels.com/videos/search"
PEXELS_PER_PAGE = 5
PEXELS_MIN_DURATION = 10
PEXELS_TIMEOUT_SEC = 20
PEXELS_DOWNLOAD_TIMEOUT_SEC = 60

# 9:16 vertical, Reels / TikTok / Shorts standard
TARGET_WIDTH = 720
TARGET_HEIGHT = 1280
TARGET_FPS = 24

DEFAULT_PLACEHOLDER_COLOR = "blue"

# Re-encode preset: ultrafast = small CPU cost, large file; fine for staging.
FFMPEG_PRESET = "ultrafast"
FFMPEG_PIX_FMT = "yuv420p"

# Optional path overrides (mainly for tests / future systemd unit).
PEXELS_API_KEY: str = os.getenv("PEXELS_API_KEY", "")


# ---------------------------------------------------------------------------
# Top-level entry point
# ---------------------------------------------------------------------------


def assemble_video(
    scenes: Sequence[VideoScene],
    output_path: str | os.PathLike[str],
    audio_path: str | os.PathLike[str] | None = None,
) -> Path | None:
    """Assemble a vertical MP4 from a sequence of VideoScene.

    Returns the final ``output_path`` on success, or ``None`` on any failure
    (no ffmpeg, empty scenes, all scene fetches failed, etc).
    """
    if not scenes:
        logger.debug("assemble_video: empty scene list, skipping")
        return None

    if not shutil.which("ffmpeg"):
        logger.warning("assemble_video: ffmpeg not found on PATH")
        return None

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        with tempfile.TemporaryDirectory(prefix="video_client_") as tmpdir_str:
            tmpdir = Path(tmpdir_str)
            raw_dir = tmpdir / "raw"
            cut_dir = tmpdir / "cut"
            raw_dir.mkdir(parents=True, exist_ok=True)
            cut_dir.mkdir(parents=True, exist_ok=True)

            cut_clips: list[Path] = []

            for idx, scene in enumerate(scenes):
                raw = raw_dir / f"scene_{idx:03d}.mp4"
                cut = cut_dir / f"scene_{idx:03d}.mp4"

                # 1) source: Pexels or placeholder
                fetched = _fetch_pexels_clip(
                    scene.visual_query,
                    str(raw),
                    min_duration=PEXELS_MIN_DURATION,
                )
                if fetched is None:
                    _generate_placeholder_clip(
                        str(raw), scene.duration_sec, color=DEFAULT_PLACEHOLDER_COLOR
                    )

                # 2) cut: scale+crop to vertical, trim to scene duration
                _cut_clip(str(raw), str(cut), scene.duration_sec)
                cut_clips.append(cut)

            # 3) concat demuxer
            concatenated = tmpdir / "concatenated.mp4"
            _concat_clips([str(p) for p in cut_clips], str(concatenated))

            # 4) finalize: re-encode + optional audio + faststart
            _add_audio_and_finalize(
                str(concatenated), audio_path, str(output_path)
            )
    except (subprocess.CalledProcessError, OSError) as exc:
        logger.warning("assemble_video: pipeline failed: %s", exc)
        return None
    except Exception as exc:  # noqa: BLE001 — best-effort, never raise
        logger.warning("assemble_video: unexpected failure: %s", exc)
        return None

    if not output_path.exists() or output_path.stat().st_size == 0:
        logger.warning("assemble_video: output file missing/empty at %s", output_path)
        return None

    return output_path


# ---------------------------------------------------------------------------
# Pexels fetcher
# ---------------------------------------------------------------------------


def _fetch_pexels_clip(
    query: str,
    output_path: str | os.PathLike[str],
    min_duration: int = PEXELS_MIN_DURATION,
) -> Path | None:
    """Fetch a vertical Pexels clip matching ``query`` and save to ``output_path``.

    Pexels auth uses a raw key in the ``Authorization`` header (no
    ``Bearer`` prefix). Returns ``None`` on missing key, HTTP failure, or no
    suitable vertical file.
    """
    output_path = Path(output_path)
    if not PEXELS_API_KEY:
        logger.debug("_fetch_pexels_clip: PEXELS_API_KEY not set")
        return None

    params = {
        "query": query,
        "orientation": "portrait",
        "per_page": PEXELS_PER_PAGE,
        "min_duration": min_duration,
    }
    url = f"{PEXELS_VIDEOS_URL}?{urllib.parse.urlencode(params)}"

    try:
        req = urllib.request.Request(
            url,
            headers={"Authorization": PEXELS_API_KEY},
        )
        with urllib.request.urlopen(req, timeout=PEXELS_TIMEOUT_SEC) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        logger.warning("_fetch_pexels_clip: search failed for '%s': %s", query, exc)
        return None

    for video in payload.get("videos", []):
        files = video.get("video_files", []) or []
        # First video with a vertical file: height >= width and width <= 720
        vertical = [
            f for f in files
            if f.get("width", 0) <= TARGET_WIDTH
            and f.get("height", 0) >= f.get("width", 0)
        ]
        if not vertical:
            continue
        link = vertical[0].get("link")
        if not link:
            continue

        try:
            with urllib.request.urlopen(link, timeout=PEXELS_DOWNLOAD_TIMEOUT_SEC) as r:
                with open(output_path, "wb") as fh:
                    shutil.copyfileobj(r, fh)
        except Exception as exc:  # noqa: BLE001
            logger.warning("_fetch_pexels_clip: download failed: %s", exc)
            return None

        if output_path.exists() and output_path.stat().st_size > 0:
            logger.info("_fetch_pexels_clip: saved %s", output_path)
            return output_path
        return None

    logger.info("_fetch_pexels_clip: no vertical file for '%s'", query)
    return None


# ---------------------------------------------------------------------------
# Placeholder generator
# ---------------------------------------------------------------------------


def _generate_placeholder_clip(
    output_path: str | os.PathLike[str],
    duration_sec: int,
    color: str = DEFAULT_PLACEHOLDER_COLOR,
) -> Path:
    """Render a solid-color 720x1280 clip of ``duration_sec`` seconds.

    Uses ffmpeg's ``lavfi`` color source. Raises ``subprocess.CalledProcessError``
    on ffmpeg failure (caught by the caller).
    """
    output_path = Path(output_path)
    cmd = [
        "ffmpeg",
        "-y",
        "-f", "lavfi",
        "-i", f"color=c={color}:size={TARGET_WIDTH}x{TARGET_HEIGHT}:duration={duration_sec}:rate={TARGET_FPS}",
        "-c:v", "libx264",
        "-preset", FFMPEG_PRESET,
        "-pix_fmt", FFMPEG_PIX_FMT,
        str(output_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    return output_path


# ---------------------------------------------------------------------------
# Cut (scale + crop + trim)
# ---------------------------------------------------------------------------


def _cut_clip(
    src: str | os.PathLike[str],
    dst: str | os.PathLike[str],
    duration_sec: int,
) -> Path:
    """Scale+crop ``src`` to 720x1280, trim to ``duration_sec`` seconds, drop audio."""
    src = str(src)
    dst = str(dst)
    vf = f"scale={TARGET_WIDTH}:{TARGET_HEIGHT}:force_original_aspect_ratio=increase,crop={TARGET_WIDTH}:{TARGET_HEIGHT}"
    cmd = [
        "ffmpeg",
        "-y",
        "-i", src,
        "-t", str(duration_sec),
        "-vf", vf,
        "-pix_fmt", FFMPEG_PIX_FMT,
        "-c:v", "libx264",
        "-preset", FFMPEG_PRESET,
        "-an",
        dst,
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    return Path(dst)


# ---------------------------------------------------------------------------
# Concat
# ---------------------------------------------------------------------------


def _concat_clips(clip_paths: Sequence[str | os.PathLike[str]], output_path: str | os.PathLike[str]) -> Path:
    """Concatenate ``clip_paths`` using ffmpeg's concat demuxer (-c copy)."""
    output_path = Path(output_path)
    list_file = tempfile.NamedTemporaryFile(
        mode="w",
        suffix=".txt",
        delete=False,
        encoding="utf-8",
    )
    try:
        for clip in clip_paths:
            # Absolute paths are safer with -safe 0
            list_file.write(f"file '{Path(clip).resolve().as_posix()}'\n")
        list_file.flush()
        list_file.close()
        list_path = list_file.name
    except Exception:
        list_file.close()
        Path(list_file.name).unlink(missing_ok=True)
        raise

    try:
        cmd = [
            "ffmpeg",
            "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", list_path,
            "-c", "copy",
            str(output_path),
        ]
        subprocess.run(cmd, check=True, capture_output=True)
    finally:
        Path(list_path).unlink(missing_ok=True)

    return output_path


# ---------------------------------------------------------------------------
# Finalize (audio + re-encode for compatibility)
# ---------------------------------------------------------------------------


def _add_audio_and_finalize(
    video_path: str | os.PathLike[str],
    audio_path: str | os.PathLike[str] | None,
    output_path: str | os.PathLike[str],
) -> Path:
    """Re-encode video to H.264/AAC and optionally mux in an audio track.

    Always re-encodes (not ``-c copy``) so the output is portable across
    Instagram / TikTok / YouTube Shorts uploaders.
    """
    video_path = str(video_path)
    output_path = str(output_path)
    audio = Path(audio_path) if audio_path is not None else None
    has_audio = audio is not None and audio.exists()

    base = [
        "ffmpeg",
        "-y",
        "-i", video_path,
    ]
    if has_audio:
        base += ["-i", str(audio)]

    base += [
        "-c:v", "libx264",
        "-preset", FFMPEG_PRESET,
        "-pix_fmt", FFMPEG_PIX_FMT,
        "-c:a", "aac",
        "-shortest",
        "-movflags", "+faststart",
        output_path,
    ]

    subprocess.run(base, check=True, capture_output=True)
    return Path(output_path)