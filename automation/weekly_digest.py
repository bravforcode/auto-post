r"""Weekly outlier digest — turn daily trend snapshots into a ranked weekly brief.

Reads docs/trend_history/dataset.jsonl (JSON lines appended daily by
automation/trend_history.py; schema: {date, region, title, channel, subs,
views, vph, outlier, like_pct, url}) and produces a ranked markdown brief for
one ISO week: per-video max observed VPH, view growth between first/last
sighting within the week, and outlier rank (in-house definition inherited from
automation/trend_scout.py: views / channel-baseline + VPH velocity).

Pattern notes are auto-generated from overlapping title keywords of the
top-ranked videos (simple token frequency, minimal th/en stopwords inline) to
feed the hook library.

Usage:
    .\venv\Scripts\python.exe automation\weekly_digest.py [--week 2026-W34]
        [--region TH] [--dataset docs\trend_history\dataset.jsonl]
        [--out docs\outliers]

--week format is ISO ``YYYY-Www``. Default = last week relative to today.
--out default is docs/outliers; output file is <out>/<YYYY-Www>.md.

Scheduling (scheduler owner wires this up; CLI only):
    Run once per week (e.g. Monday morning) with no --week to digest the
    previous week:
        python automation\weekly_digest.py
    Chain after the daily snapshot job so the dataset has full-week data.
    Exit code is always 0 on graceful no-data paths; non-zero on real errors.
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta, UTC
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Minimal stopword list (en + th) for pattern notes. Thai has no spaces, so a
# whitespace/punctuation run is kept as one token; exact-run repeats still count.
STOPWORDS = {
    # en
    "the", "a", "an", "and", "or", "of", "in", "on", "to", "for", "with",
    "is", "are", "this", "that", "at", "by", "from", "it", "its", "be",
    "new", "official", "video", "full", "live", "ep", "episode",
    # th (minimal)
    "และ", "ของ", "ใน", "ที่", "วัน", "นี้", "ล่าสุด", "ตัวอย่าง",
}

TOKEN_RE = re.compile(r"[a-z0-9\u0e00-\u0e7f]+")


def parse_week(week_str: str | None) -> tuple[int, int]:
    """Parse 'YYYY-Www' or return last week's (iso_year, iso_week)."""
    if not week_str:
        last_week = (datetime.now(UTC) - timedelta(weeks=1)).date()
        iso = last_week.isocalendar()
        return iso[0], iso[1]
    m = re.fullmatch(r"(\d{4})-W(\d{2})", week_str)
    if not m:
        raise ValueError(f"bad --week {week_str!r}: expected YYYY-Www e.g. 2026-W34")
    return int(m.group(1)), int(m.group(2))


def load_rows(path: Path) -> list[dict]:
    """Load JSONL rows, skipping blank/malformed lines."""
    rows: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json_loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def json_loads(s: str):  # tiny indirection keeps stdlib-only surface obvious
    import json
    return json.loads(s)


def filter_rows(rows: list[dict], year: int, week: int, region: str | None) -> list[dict]:
    """Keep rows whose date falls in the ISO week (+ optional region match)."""
    out = []
    for r in rows:
        try:
            d = datetime.strptime(str(r.get("date", ""))[:10], "%Y-%m-%d").date()
        except ValueError:
            continue
        iso = d.isocalendar()
        if (iso[0], iso[1]) != (year, week):
            continue
        if region and str(r.get("region", "")) != region:
            continue
        out.append(r)
    return out


def aggregate(rows: list[dict]) -> list[dict]:
    """Per-video stats across sightings within the week, ranked by outlier."""
    groups: dict[str, list[dict]] = {}
    for r in rows:
        key = str(r.get("url") or f"{r.get('channel')}|{r.get('title')}")
        groups.setdefault(key, []).append(r)

    videos = []
    for key, sightings in groups.items():
        try:
            sightings.sort(key=lambda s: datetime.strptime(str(s.get("date", ""))[:10], "%Y-%m-%d").date())
        except ValueError:
            pass  # keep file order if dates unparseable (filter already dropped those)
        first, last = sightings[0], sightings[-1]
        v_first = _num(first.get("views"))
        v_last = _num(last.get("views"))
        growth_abs = v_last - v_first
        growth_pct = round(100 * growth_abs / v_first, 1) if v_first else 0.0
        videos.append({
            "url": key,
            "title": str(first.get("title", "")),
            "channel": str(first.get("channel", "")),
            "subs": _num(first.get("subs")),
            "views_first": v_first,
            "views_last": v_last,
            "growth_abs": growth_abs,
            "growth_pct": growth_pct,
            "max_vph": max(_num(s.get("vph")) for s in sightings),
            "outlier": max(_num(s.get("outlier")) for s in sightings),
            "sightings": len(sightings),
        })
    videos.sort(key=lambda v: (-v["outlier"], -v["max_vph"]))
    return videos


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def top_keywords(titles: list[str], n: int = 8) -> list[tuple[str, int]]:
    """Token frequency over titles, stopwords removed, tokens seen >=2."""
    counts: Counter[str] = Counter()
    for t in titles:
        for tok in TOKEN_RE.findall(t.lower()):
            if tok not in STOPWORDS and len(tok) > 1:
                counts[tok] += 1
    return [(tok, c) for tok, c in counts.most_common(n) if c >= 2]


def render_digest(year: int, week: int, region: str | None, videos: list[dict],
                  row_count: int) -> str:
    lines = [
        f"# Weekly outlier digest — {year}-W{week:02d}"
        + (f" ({region})" if region else ""),
        f"snapshots={row_count} · unique_videos={len(videos)} · "
        f"generated={datetime.now(UTC):%Y-%m-%d %H:%M} UTC",
        "",
        "| # | Outlier | MaxVPH | Views first→last | Growth | Ch | Title | URL |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for i, v in enumerate(videos[:10], 1):
        lines.append(
            f"| {i} | {v['outlier']:.2f}x | {int(v['max_vph']):,} "
            f"| {int(v['views_first']):,}→{int(v['views_last']):,} "
            f"| {v['growth_pct']:+.1f}% ({int(v['growth_abs']):+,}) "
            f"| {v['channel']} | {v['title']} | {v['url']} |"
        )
    lines += ["", "## Pattern notes", ""]
    kws = top_keywords([v["title"] for v in videos[:10]])
    if kws:
        lines.append("Overlapping title keywords in top 10 (count):")
        lines += [f"- `{tok}` ×{c}" for tok, c in kws]
    else:
        lines.append("No repeated title keywords among top 10 this week.")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Weekly outlier digest")
    ap.add_argument("--week", help="ISO week YYYY-Www (default: last week)")
    ap.add_argument("--region", help="filter by region code e.g. TH")
    ap.add_argument("--dataset", default=str(ROOT / "docs" / "trend_history" / "dataset.jsonl"))
    ap.add_argument("--out", default=str(ROOT / "docs" / "outliers"),
                    help="output dir for <week>.md (default docs/outliers)")
    args = ap.parse_args(argv)

    try:
        year, week = parse_week(args.week)
    except ValueError as e:
        print(f"[weekly-digest] {e}")
        return 2

    ds = Path(args.dataset)
    if not ds.exists():
        print(f"[weekly-digest] dataset not found: {ds} — run trend_history snapshots first.")
        return 0

    rows = load_rows(ds)
    filtered = filter_rows(rows, year, week, args.region)
    label = f"{year}-W{week:02d}"
    if len(filtered) < 5:
        print(f"[weekly-digest] insufficient data for {label}: {len(filtered)} rows (<5). Skipping.")
        return 0

    videos = aggregate(filtered)
    md = render_digest(year, week, args.region, videos, len(filtered))

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{label}.md"
    out_path.write_text(md, encoding="utf-8")
    print(f"[weekly-digest] wrote {out_path} ({len(filtered)} snapshots, {len(videos)} videos)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
