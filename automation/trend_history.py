r"""Trend history — run trend_scout per region and archive daily snapshots.

For each --regions entry: fetch mostPopular via trend_scout.scout(), then:
  1. overwrite docs/trend_history/YYYY-MM-DD.md with this run's section(s)
     (one markdown section per region, `---` separated);
  2. refresh docs/trend_report.md with each region's report (the same live
     file trend_scout.py's CLI has always written — last region wins);
  3. append structured rows to docs/trend_history/dataset.jsonl — one JSON
     object per video: date, region, title, channel, subs, views, vph,
     outlier, like_pct, url.
Dedupe (spec: "track seen urls per date"): URLs already recorded for TODAY
are skipped, so same-day re-runs are idempotent while genuinely new trending
entries still get appended. A video trending in multiple regions on its first
appearance is stored once under the first region processed.

No DB required. Reads YOUTUBE_* creds from .env exactly like trend_scout.

Usage:
    .\venv\Scripts\python.exe automation\trend_history.py [--regions TH,US,JP] [--max 25] [--shorts-only]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, UTC
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

HISTORY_DIR = ROOT / "docs" / "trend_history"
DATASET_PATH = HISTORY_DIR / "dataset.jsonl"
REPORT_PATH = ROOT / "docs" / "trend_report.md"


def date_slug(now: datetime | None = None) -> str:
    """UTC YYYY-MM-DD slug used for archive filenames + jsonl date field."""
    return (now or datetime.now(UTC)).strftime("%Y-%m-%d")


def md_path_for(slug: str) -> Path:
    """Archive markdown path for a date slug."""
    return HISTORY_DIR / f"{slug}.md"


def row_from_trend(trend_row: dict, date_str: str, region: str) -> dict:
    """Map a trend_scout row (note 'like%' key) → dataset schema."""
    return {
        "date": date_str,
        "region": region,
        "title": trend_row["title"],
        "channel": trend_row["channel"],
        "subs": trend_row["subs"],
        "views": trend_row["views"],
        "vph": trend_row["vph"],
        "outlier": trend_row["outlier"],
        "like_pct": trend_row["like%"],
        "url": trend_row["url"],
    }


def read_jsonl(path: Path) -> list[dict]:
    """Read JSONL tolerantly: blank/malformed/non-dict lines are skipped."""
    if not path.exists():
        return []
    rows: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def seen_urls_for_date(rows: list[dict], date_str: str) -> set[str]:
    """URLs already archived for this specific date."""
    return {
        r["url"] for r in rows
        if isinstance(r, dict) and r.get("date") == date_str and r.get("url")
    }


def filter_new_rows(new_rows: list[dict], seen_urls: set[str]) -> list[dict]:
    """Drop rows whose url was seen before this run OR earlier in this batch."""
    out: list[dict] = []
    seen = set(seen_urls)
    for r in new_rows:
        if r["url"] not in seen:
            seen.add(r["url"])
            out.append(r)
    return out


def append_rows(path: Path, rows: list[dict]) -> None:
    """Append rows as JSONL (ensure_ascii=False so Thai titles stay readable)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


async def run(regions: list[str], max_results: int, shorts_only: bool) -> dict:
    """Scout every region, archive today's .md + append new urls to jsonl."""
    from automation.trend_scout import scout

    date_str = date_slug()
    sections: list[str] = []
    dataset_rows: list[dict] = []
    for region in regions:
        trend_rows, report = await scout(region=region, max_results=max_results,
                                         shorts_only=shorts_only)
        sections.append(report)
        REPORT_PATH.write_text(report + "\n", encoding="utf-8")
        dataset_rows.extend(row_from_trend(t, date_str, region) for t in trend_rows)

    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    md_path_for(date_str).write_text("\n\n---\n\n".join(sections) + "\n", encoding="utf-8")

    existing = read_jsonl(DATASET_PATH)
    seen = seen_urls_for_date(existing, date_str)
    new_rows = filter_new_rows(dataset_rows, seen)
    append_rows(DATASET_PATH, new_rows)
    return {
        "date": date_str,
        "regions": regions,
        "fetched": len(dataset_rows),
        "appended": len(new_rows),
        "md": str(md_path_for(date_str)),
        "jsonl": str(DATASET_PATH),
    }


async def main() -> None:
    ap = argparse.ArgumentParser(description="Archive daily YouTube trend snapshots.")
    ap.add_argument("--regions", default="TH",
                    help="comma-separated region codes, e.g. TH,US,JP")
    ap.add_argument("--max", type=int, default=25)
    ap.add_argument("--shorts-only", action="store_true", help="keep items <= 60s")
    args = ap.parse_args()
    regions = [r.strip().upper() for r in args.regions.split(",") if r.strip()]
    summary = await run(regions, args.max, args.shorts_only)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
