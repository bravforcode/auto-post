r"""Highlight cutter — source video -> top-energy vertical Shorts for YouTube.

Method (deterministic, no black-box AI claims):
  1) Decode audio to mono 8 kHz PCM through ffmpeg, compute RMS energy per second.
  2) Smooth, then pick the TOP-N non-overlapping windows of --dur seconds
     (highest mean energy, respecting --min-gap between picks).
  3) Cut each window and re-frame to 1080x1920 (centre crop), H.264 + AAC,
     +faststart — safe dimensions/duration for the Shorts feed.

Output: clips/shot__<stem>__from_<start>s.mp4  (picked up by youtube_pipeline.py)

Usage:
    .\venv\Scripts\python.exe automation\highlight_cutter.py <video.mp4> [--top 3] [--dur 30]
    .\venv\Scripts\python.exe automation\highlight_cutter.py <video.mp4> --publish-after

Requires tools\ffmpeg.exe (or FFMPEG env var). Publishing requires YOUTUBE_* creds in .env.
"""
from __future__ import annotations

import argparse
import audioop  # stdlib; deprecated in 3.13 but fine on 3.12
import math
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CLIPS_DIR = ROOT / "clips"
FFMPEG = Path(os.getenv("FFMPEG", ROOT / "tools" / "ffmpeg.exe"))
FFPROBE = Path(os.getenv("FFPROBE", ROOT / "tools" / "ffprobe.exe"))
SAMPLE_RATE = 8000


def has_audio(video: Path) -> bool:
    r = subprocess.run(
        [str(FFPROBE), "-v", "error", "-select_streams", "a",
         "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(video)],
        capture_output=True,
    )
    return bool(r.stdout.strip())


def duration_s(video: Path) -> int:
    r = subprocess.run(
        [str(FFPROBE), "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(video)],
        capture_output=True,
    )
    return int(float(r.stdout.decode().strip()))


def rms_per_second(video: Path) -> list[float]:
    """One ffmpeg pass -> per-second RMS list (audio loudness proxy)."""
    cmd = [
        str(FFMPEG), "-hide_banner", "-loglevel", "error", "-i", str(video),
        "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "pipe:1",
    ]
    raw = subprocess.run(cmd, capture_output=True)
    if raw.returncode != 0:
        raise SystemExit(f"ffmpeg decode failed: {raw.stderr.decode(errors='replace')[:300]}")
    pcm = raw.stdout
    bytes_per_sec = SAMPLE_RATE * 2  # s16 mono
    total_secs = len(pcm) // bytes_per_sec
    out: list[float] = []
    for s in range(total_secs):
        chunk = pcm[s * bytes_per_sec:(s + 1) * bytes_per_sec]
        rms = audioop.rms(chunk, 2)  # type: ignore[attr-defined]
        out.append(20 * math.log10(rms / 32768) if rms else -120.0)
    return out


def smooth(vals: list[float], k: int = 3) -> list[float]:
    if len(vals) < k:
        return vals[:]
    out = []
    for i in range(len(vals)):
        lo, hi = max(0, i - k // 2), min(len(vals), i + k // 2 + 1)
        out.append(sum(vals[lo:hi]) / (hi - lo))
    return out


def pick_windows(energy: list[float], dur: int, top: int, min_gap: int) -> list[int]:
    """Greedy: highest mean-energy window first, then block +-min_gap around it."""
    n = len(energy)
    if n <= dur:
        return [0] if n > 5 else []
    means = [(sum(energy[i:i + dur]) / dur, i) for i in range(n - dur)]
    means.sort(reverse=True)
    chosen: list[int] = []
    for score, start in means:
        if all(abs(start - c) >= min_gap for c in chosen):
            chosen.append(start)
            if len(chosen) >= top:
                break
    return sorted(chosen)


def cut(video: Path, start_s: int, dur: int, out_path: Path) -> None:
    cmd = [
        str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
        "-ss", str(start_s), "-t", str(dur), "-i", str(video),
        "-vf", "crop='min(iw,ih*9/16)':'min(ih,iw*16/9)',scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,fps=30",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
        str(out_path),
    ]
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0 or not out_path.exists() or out_path.stat().st_size == 0:
        raise SystemExit(f"cut failed @{start_s}s: {r.stderr.decode(errors='replace')[:300]}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("video", help="source video inside clips/")
    ap.add_argument("--top", type=int, default=3, help="how many highlights")
    ap.add_argument("--dur", type=int, default=30, help="seconds per Short")
    ap.add_argument("--min-gap", type=int, default=45, help="min seconds between highlights")
    args = ap.parse_args()

    if not FFMPEG.exists():
        raise SystemExit(f"ffmpeg not found at {FFMPEG} (set FFMPEG env or drop into tools/)")
    video = (CLIPS_DIR / args.video) if not Path(args.video).is_absolute() else Path(args.video)
    if not video.exists():
        raise SystemExit(f"not found: {video}")

    print(f"[analyze] {video.name} ...")
    if has_audio(video):
        energy = smooth(rms_per_second(video))
        starts = pick_windows(energy, args.dur, args.top, args.min_gap)
        method = "audio-energy peaks"
    else:
        # No audio track — fall back to evenly spaced windows (honest fallback,
        # no fake "AI highlight" claims). Visual scene detection = roadmap.
        total = duration_s(video)
        step = max(args.dur + args.min_gap, total // (args.top + 1))
        starts = [s for s in range(0, max(total - args.dur, 1), step)][: args.top]
        method = "even spacing (source has NO audio track)"
    if not starts:
        raise SystemExit("video too short to cut")
    print(f"[plan] {len(starts)} highlight(s) via {method}: {starts}")

    stem = video.stem
    made: list[Path] = []
    for i, s in enumerate(starts, 1):
        out = CLIPS_DIR / f"shot__{stem}__from_{s}s.mp4"
        cut(video, s, args.dur, out)
        made.append(out)
        print(f"[cut] {out.name} ({out.stat().st_size:,} bytes)")

    print("\nnext: .\\venv\\Scripts\\python.exe automation\\youtube_pipeline.py --enqueue --auto-approve --publish")


if __name__ == "__main__":
    main()
