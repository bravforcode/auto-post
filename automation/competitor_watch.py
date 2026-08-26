r"""Competitor watch — track Thai gaming/entertainment channels via YouTube RSS.

Zero API quota for discovery: channel uploads RSS
(https://www.youtube.com/feeds/videos.xml?channel_id=UC...) gives the ~15 most
recent uploads per channel. Views-per-hour velocity is then computed with ONE
batched YouTube Data API videos.list call per 50 unique video ids
(part=statistics,contentDetails), reusing the same OAuth token as upload/trend_scout.

Per-channel output: docs/competitors/<slug>.md — table (published, title, views,
VPH, url) sorted VPH desc + channel summary where median VPH = baseline and any
video >3x median is flagged OUTLIER.

Usage:
    .\venv\Scripts\python.exe automation\competitor_watch.py --all
    .\venv\Scripts\python.exe automation\competitor_watch.py --channel "zbing z."

Unknown failures are logged and skipped — one dead channel never kills the run.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import statistics
import sys
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, UTC
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CONFIG_PATH = ROOT / "config" / "competitors.json"
OUT_DIR = ROOT / "docs" / "competitors"

RSS_URL = "https://www.youtube.com/feeds/videos.xml?channel_id={cid}"
API = "https://www.googleapis.com/youtube/v3"

ATOM = "{http://www.w3.org/2005/Atom}"
YT_NS = "{http://www.youtube.com/xml/schemas/2015}"

OUTLIER_MULTIPLIER = 3.0


# ---------------------------------------------------------------- pure helpers


def slugify(name: str) -> str:
    """Filesystem-safe slug. Keeps letters/marks/numbers (Thai vowels are
    combining marks, category Mn — plain \\w would strip them)."""
    s = name.strip().lower()
    s = re.sub(r"\s+", "-", s)
    s = "".join(c for c in s if c == "-" or unicodedata.category(c)[0] in "LMN")
    s = re.sub(r"-{2,}", "-", s).strip("-")
    return s or "unnamed"


def median(values: list[float]) -> float:
    """Median of non-empty list; 0.0 for empty (no baseline possible)."""
    if not values:
        return 0.0
    return float(statistics.median(values))


def classify_outlier(vph: float, baseline_vph: float, multiplier: float = OUTLIER_MULTIPLIER) -> bool:
    """True when vph exceeds baseline*multiplier. Baseline <=0 → never outlier."""
    if baseline_vph <= 0:
        return False
    return vph > baseline_vph * multiplier


def parse_rss(xml_text: str) -> list[dict]:
    """Parse a YouTube channel uploads feed into [{video_id,title,published,url}]."""
    root = ET.fromstring(xml_text)
    entries = []
    for e in root.findall(f"{ATOM}entry"):
        vid_el = e.find(f"{YT_NS}videoId")
        title_el = e.find(f"{ATOM}title")
        pub_el = e.find(f"{ATOM}published")
        link_el = e.find(f'{ATOM}link[@rel="alternate"]')
        video_id = (vid_el.text or "").strip() if vid_el is not None else ""
        if not video_id and link_el is not None:
            m = re.search(r"[?&]v=([\w-]+)", link_el.get("href", ""))
            video_id = m.group(1) if m else ""
        if not video_id:
            continue
        entries.append({
            "video_id": video_id,
            "title": (title_el.text or "").strip() if title_el is not None else "",
            "published": (pub_el.text or "").strip() if pub_el is not None else "",
            "url": f"https://youtu.be/{video_id}",
        })
    return entries


def views_per_hour(views: int, published_iso: str, now: datetime | None = None) -> float:
    """Views/hour since publish; age floored at 0.5h to avoid divide-by-tiny."""
    now = now or datetime.now(UTC)
    try:
        pub = datetime.fromisoformat(published_iso.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    if pub.tzinfo is None:
        pub = pub.replace(tzinfo=UTC)
    hours = max((now - pub).total_seconds() / 3600, 0.5)
    return views / hours


# ------------------------------------------------------------------- network


def load_env_if_needed() -> None:
    """Same .env bootstrap as trend_scout.py."""
    for k in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"):
        if not os.getenv(k):
            for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
                if "=" in line and not line.startswith("#"):
                    kk, _, vv = line.partition("=")
                    os.environ.setdefault(kk.strip(), vv.strip())


def get_oauth_headers() -> dict[str, str]:
    from backend.app.integrations.youtube import YouTubeClient

    token = YouTubeClient()._access_token()
    return {"Authorization": f"Bearer {token}"}


async def fetch_rss(client: httpx.AsyncClient, channel_id: str) -> list[dict]:
    r = await client.get(RSS_URL.format(cid=channel_id), follow_redirects=True)
    r.raise_for_status()
    return parse_rss(r.text)


async def fetch_video_stats(
    client: httpx.AsyncClient, headers: dict[str, str], video_ids: list[str]
) -> dict[str, dict]:
    """Batched videos.list — 50 ids per call, part=statistics,contentDetails."""
    stats: dict[str, dict] = {}
    unique = list(dict.fromkeys(video_ids))
    for i in range(0, len(unique), 50):
        r = await client.get(f"{API}/videos", params={
            "part": "statistics,contentDetails",
            "id": ",".join(unique[i:i + 50]),
        }, headers=headers)
        r.raise_for_status()
        for item in r.json().get("items", []):
            st = item.get("statistics", {})
            stats[item["id"]] = {
                "views": int(st.get("viewCount", 0)),
                "duration": item.get("contentDetails", {}).get("duration", ""),
            }
    return stats


# ------------------------------------------------------------------ reporting


def render_channel_md(comp: dict, rows: list[dict], now: datetime) -> str:
    """rows already sorted VPH desc; each row has flag set."""
    vphs = [r["vph"] for r in rows]
    base = median(vphs)
    outliers = [r for r in rows if classify_outlier(r["vph"], base)]
    lines = [
        f"# Competitor: {comp['name']}",
        "",
        f"- Channel ID: `{comp['channel_id']}`",
        f"- Note: {comp.get('note', '')}",
        f"- Generated: {now:%Y-%m-%d %H:%M} UTC",
        f"- Videos analyzed: {len(rows)} (recent uploads via RSS)",
        "",
        "## Channel summary",
        "",
        f"- Median VPH (baseline): {base:,.0f}",
        f"- Outliers (> {OUTLIER_MULTIPLIER:.0f}x median): {len(outliers)}",
        "",
        "| Published | Title | Views | VPH | Flag | URL |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['published'][:10]} | {r['title']} | {r['views']:,} | "
            f"{r['vph']:,.0f} | {'**OUTLIER**' if r['outlier'] else ''} | {r['url']} |"
        )
    return "\n".join(lines) + "\n"


async def run(targets: list[dict]) -> int:
    """Returns number of channel docs written."""
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Thai titles on win console
    except Exception:
        pass
    now = datetime.now(UTC)

    # phase 1: fetch all feeds (failures logged, not fatal)
    feeds: dict[str, list[dict]] = {}
    async with httpx.AsyncClient(timeout=30) as client:
        for comp in targets:
            try:
                feeds[comp["name"]] = await fetch_rss(client, comp["channel_id"])
                print(f"[rss] {comp['name']}: {len(feeds[comp['name']])} entries")
            except Exception as exc:
                print(f"[warn] {comp['name']} ({comp['channel_id']}): RSS failed — {exc}")

        # phase 2: one batched stats pull across ALL channels (quota-cheap)
        all_ids = [e["video_id"] for entries in feeds.values() for e in entries]
        headers = get_oauth_headers()
        try:
            stats = await fetch_video_stats(client, headers, all_ids)
        except Exception as exc:
            print(f"[warn] videos.list failed — no VPH this run: {exc}")
            stats = {}

    # phase 3: build rows + write docs
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    written = 0
    for comp in targets:
        entries = feeds.get(comp["name"])
        if not entries:
            continue
        rows = []
        for e in entries:
            views = stats.get(e["video_id"], {}).get("views", 0)
            vph = views_per_hour(views, e["published"], now)
            rows.append({**e, "views": views, "vph": vph, "outlier": False})
        rows.sort(key=lambda x: x["vph"], reverse=True)
        base = median([r["vph"] for r in rows])
        for r in rows:
            r["outlier"] = classify_outlier(r["vph"], base)
        out = OUT_DIR / f"{slugify(comp['name'])}.md"
        out.write_text(render_channel_md(comp, rows, now), encoding="utf-8")
        n_out = sum(1 for r in rows if r["outlier"])
        print(f"[doc] {out.relative_to(ROOT)}  videos={len(rows)} outliers={n_out}")
        written += 1
    return written


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--all", action="store_true", help="run every configured channel")
    ap.add_argument("--channel", default=None, help="run a single channel by exact name")
    args = ap.parse_args()

    competitors = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    if args.all:
        targets = competitors
    elif args.channel:
        targets = [c for c in competitors if c["name"] == args.channel]
        if not targets:
            sys.exit(f"unknown channel: {args.channel!r} (config: {[c['name'] for c in competitors]})")
    else:
        ap.error("use --all or --channel NAME")

    written = asyncio.run(run(targets))
    print(f"\n[done] {written}/{len(targets)} channel docs written to docs/competitors/")


if __name__ == "__main__":
    main()
