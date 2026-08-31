"""Test video client (Pexels stock + FFmpeg assembly)."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from unittest import mock

import pytest

from backend.app.ai.content_types import VideoScene


# ---------------------------------------------------------------------------
# assemble_video (high-level entrypoint)
# ---------------------------------------------------------------------------


def test_assemble_video_empty_scenes_returns_none(tmp_path: Path) -> None:
    from backend.app.ai.video_client import assemble_video

    out = tmp_path / "out.mp4"
    result = assemble_video([], str(out))
    assert result is None
    assert not out.exists()


def test_assemble_video_no_ffmpeg_returns_none(tmp_path: Path) -> None:
    from backend.app.ai.video_client import assemble_video

    scenes = [VideoScene(visual_query="mountain", duration_sec=2)]
    out = tmp_path / "out.mp4"

    with mock.patch("backend.app.ai.video_client.shutil.which", return_value=None):
        result = assemble_video(scenes, str(out))

    assert result is None
    assert not out.exists()


# ---------------------------------------------------------------------------
# _fetch_pexels_clip
# ---------------------------------------------------------------------------


def test_fetch_pexels_clip_no_key_returns_none(tmp_path: Path, monkeypatch) -> None:
    from backend.app.ai import video_client

    monkeypatch.delenv("PEXELS_API_KEY", raising=False)

    out = tmp_path / "clip.mp4"
    result = video_client._fetch_pexels_clip("mountain", str(out))
    assert result is None


# ---------------------------------------------------------------------------
# _generate_placeholder_clip
# ---------------------------------------------------------------------------


def test_generate_placeholder_clip_calls_ffmpeg(tmp_path: Path) -> None:
    from backend.app.ai import video_client

    out = tmp_path / "placeholder.mp4"

    with mock.patch.object(video_client.subprocess, "run") as mock_run:
        result = video_client._generate_placeholder_clip(str(out), 5, color="blue")

    assert result == out
    mock_run.assert_called_once()
    args = mock_run.call_args[0][0]
    # args[0] is the ffmpeg binary
    assert "lavfi" in args
    assert any("color=c=blue:size=720x1280:duration=5:rate=24" in a for a in args)


# ---------------------------------------------------------------------------
# _cut_clip
# ---------------------------------------------------------------------------


def test_cut_clip_calls_ffmpeg_with_scale_filter(tmp_path: Path) -> None:
    from backend.app.ai import video_client

    src = tmp_path / "src.mp4"
    dst = tmp_path / "dst.mp4"
    src.write_bytes(b"\x00")  # exists; ffmpeg mocked

    with mock.patch.object(video_client.subprocess, "run") as mock_run:
        result = video_client._cut_clip(str(src), str(dst), 4)

    assert result == dst
    mock_run.assert_called_once()
    args = mock_run.call_args[0][0]
    # Filter arg should contain scale+crop
    vf_arg = next(a for a in args if "scale=" in a)
    assert "scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280" in vf_arg
    # duration flag
    assert "-t" in args
    assert "4" in args
    # no audio
    assert "-an" in args


# ---------------------------------------------------------------------------
# _concat_clips
# ---------------------------------------------------------------------------


def test_concat_clips_creates_concat_file(tmp_path: Path) -> None:
    from backend.app.ai import video_client

    clips = [tmp_path / f"clip_{i}.mp4" for i in range(3)]
    for c in clips:
        c.write_bytes(b"\x00")
    out = tmp_path / "concat.mp4"

    captured_content: list[str] = []

    real_tempfile_named = __import__("tempfile").NamedTemporaryFile

    def fake_named(*args, **kwargs):
        kwargs.setdefault("mode", "w")
        kwargs.setdefault("delete", False)
        kwargs.setdefault("suffix", ".txt")
        f = real_tempfile_named(*args, **kwargs)
        # Wrap close() to capture the contents before the file is potentially
        # unlinked by the production code's `finally` block.
        original_close = f.close

        def close_and_capture():
            try:
                f.flush()
                with open(f.name, "r", encoding="utf-8") as r:
                    captured_content.append(r.read())
            except Exception:
                pass
            original_close()

        f.close = close_and_capture  # type: ignore[assignment]
        return f

    with mock.patch.object(video_client.subprocess, "run") as mock_run, \
         mock.patch.object(video_client.tempfile, "NamedTemporaryFile", side_effect=fake_named):
        result = video_client._concat_clips([str(c) for c in clips], str(out))

    assert result == out
    mock_run.assert_called_once()
    assert len(captured_content) == 1, "expected one concat list capture"
    contents = captured_content[0]
    # Production code normalizes paths to forward slashes; check basename presence
    for c in clips:
        basename = Path(c).name
        assert basename in contents, f"missing entry for {basename}: {contents!r}"


# ---------------------------------------------------------------------------
# _add_audio_and_finalize
# ---------------------------------------------------------------------------


def test_add_audio_and_finalize_no_audio(tmp_path: Path) -> None:
    from backend.app.ai import video_client

    video = tmp_path / "video.mp4"
    video.write_bytes(b"\x00")
    out = tmp_path / "final.mp4"

    with mock.patch.object(video_client.subprocess, "run") as mock_run:
        result = video_client._add_audio_and_finalize(str(video), None, str(out))

    assert result == out
    mock_run.assert_called_once()
    args = mock_run.call_args[0][0]
    # Re-encodes video even without audio
    assert "libx264" in args
    assert "ultrafast" in args
    assert "yuv420p" in args
    # faststart flag for streaming
    assert "+faststart" in " ".join(args)