r"""Trend scout — pull YouTube mostPopular (TH) and rank by real velocity.

Uses the SAME OAuth credentials as upload (project must have YouTube Data API
enabled — verified live). Outlier math follows the public methodology used by
vidIQ/1of10: performance relative to the channel's own baseline + views-per-hour
velocity. Our baseline proxy = channel lifetime avg views/video from
channels.list statistics (documented limitation: coarser than their per-video
medians, but zero extra quota and fully reproducible).

Usage:
    .\venv\Scripts\python.exe automation\trend_scout.py [--region TH] [--max 25] [--shorts-only]

Output: ranked table printed + docs\trend_report.md (overwritten each run).

2026-08-26 refactor: pure helpers (parse_duration_seconds / build_rows /
render_report) + reusable `scout()` coroutine so automation/trend_history.py
can archive snapshots by direct import (no subprocess, no markdown parsing).
CLI behavior unchanged.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys
from datetime import datetime, UTC
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

API = "https://www.googleapis.com/youtube/v3"


def parse_duration_seconds(duration: str) -> int:
    """Parse ISO-8601 duration (PT#H#M#S) → total seconds; 0 if empty/malformed."""
    m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", duration or "")
    if not m:
        return 0
    h, mi, s = (int(g) if g else 0 for g in m.groups())
    return h * 3600 + mi * 60 + s


def load_env() -> None:
    """Load YOUTUBE_* creds from ROOT/.env into os.environ unless already set."""
    for k in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"):
        if not os.getenv(k):
            for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
                if "=" in line and not line.startswith("#"):
                    kk, _, vv = line.partition("=")
                    os.environ.setdefault(kk.strip(), vv.strip())


def build_rows(vids: list[dict], chans: dict[str, dict], now: datetime) -> list[dict]:
    """Pure: raw videos.list items + channels.list statistics → ranked rows."""
    rows = []
    for v in vids:
        st = v.get("statistics", {})
        views = int(st.get("viewCount", 0))
        likes = int(st.get("likeCount", 0))
        pub = datetime.fromisoformat(v["snippet"]["publishedAt"].replace("Z", "+00:00"))
        hours = max((now - pub).total_seconds() / 3600, 0.5)
        vph = views / hours
        cs = chans.get(v["snippet"]["channelId"], {})
        base = int(cs.get("viewCount", 0)) / max(int(cs.get("videoCount", 1)), 1)
        outlier = views / base if base else 0
        rows.append({
            "title": v["snippet"]["title"][:60],
            "channel": v["snippet"]["channelTitle"][:24],
            "subs": int(cs.get("subscriberCount", 0)),
            "views": views, "vph": int(vph), "like%": round(100 * likes / views, 1) if views else 0,
            "outlier": round(outlier, 2),
            "url": f"https://youtu.be/{v['id']}",
        })
    rows.sort(key=lambda x: x["vph"], reverse=True)
    return rows


def render_report(rows: list[dict], region: str, now: datetime, shorts_only: bool = False) -> str:
    """Pure: ranked rows → the markdown report body."""
    lines = [
        f"# Trend report — mostPopular {region} @ {now:%Y-%m-%d %H:%M} UTC",
        f"items={len(rows)} (shorts_only={shorts_only})",
        "",
        "| VPH | Views | Outlier | Like% | Subs | Channel | Title | URL |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['vph']:,} | {r['views']:,} | {r['outlier']}x | {r['like%']} | "
            f"{r['subs']:,} | {r['channel']} | {r['title']} | {r['url']} |"
        )
    return "\n".join(lines)


async def scout(region: str = "TH", max_results: int = 25, shorts_only: bool = False):
    """Fetch mostPopular for one region → (ranked rows, markdown report)."""
    load_env()

    from backend.app.integrations.youtube import YouTubeClient

    yt = YouTubeClient()
    token = await yt._access_token()
    headers = {"Authorization": f"Bearer {token}"}
    now = datetime.now(UTC)

    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{API}/videos", params={
            "part": "snippet,statistics,contentDetails",
            "chart": "mostPopular", "regionCode": region,
            "maxResults": min(max_results, 50),
        }, headers=headers)
        vids = r.json().get("items", [])
        if shorts_only:
            vids = [
                v for v in vids
                if parse_duration_seconds(v.get("contentDetails", {}).get("duration", "")) <= 61
            ]

        chan_ids = list({v["snippet"]["channelId"] for v in vids})
        chans = {}
        for i in range(0, len(chan_ids), 50):
            rc = await c.get(f"{API}/channels", params={
                "part": "statistics", "id": ",".join(chan_ids[i:i + 50]),
            }, headers=headers)
            for ch in rc.json().get("items", []):
                chans[ch["id"]] = ch["statistics"]

    rows = build_rows(vids, chans, now)
    return rows, render_report(rows, region, now, shorts_only)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default="TH")
    ap.add_argument("--max", type=int, default=25)
    ap.add_argument("--shorts-only", action="store_true", help="keep items <= 60s")
    args = ap.parse_args()

    rows, report = await scout(region=args.region, max_results=args.max,
                               shorts_only=args.shorts_only)
    print(report[:2400])
    out = ROOT / "docs" / "trend_report.md"
    out.write_text(report + "\n", encoding="utf-8")
    print(f"\n[saved] {out}")


if __name__ == "__main__":
    asyncio.run(main())
