r"""Deterministic content eval — score generated daily-*.json files.

Checks per item: body length 300-5000, keyword presence, >=2 segments (when
structured), placeholder-text regex fail. No AI involved.

Usage:
    .\venv\Scripts\python.exe automation\eval_content.py [--min-score 0.8]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GEN_DIR = ROOT / "docs" / "content" / "generated"
PLACEHOLDER = re.compile(r"lorem|todo|xxx|\{\{", re.IGNORECASE)

# Channel-aware length bands (chars): long-form needs depth; social/shorts don't.
LENGTH_BANDS = {
    "blog": (300, 5000),
    "article": (300, 5000),
    "tiktok": (60, 2200),   # TikTok caption/script limit ~2200
    "fb": (50, 5000),
}
DEFAULT_BAND = (80, 5000)


def _band(item: dict) -> tuple[int, int]:
    ch = (item.get("channel") or item.get("type") or "").lower()
    for key, band in LENGTH_BANDS.items():
        if key in ch:
            return band
    return DEFAULT_BAND


def score_item(item: dict) -> tuple[float, list[str]]:
    checks: list[tuple[bool, str]] = []
    body = item.get("body") or item.get("content") or ""
    title = item.get("title") or ""
    kw = item.get("keyword") or item.get("target_keyword") or ""

    applicable = 0
    passed = 0

    def record(cond: bool, name: str) -> None:
        nonlocal applicable, passed
        applicable += 1
        if cond:
            passed += 1
        checks.append(f"{'PASS' if cond else 'FAIL'} {name}")

    lo, hi = _band(item)
    record(lo <= len(body) <= hi, f"length({len(body)} band {lo}-{hi})")
    if kw:
        record(kw.lower() in (title + body).lower(), f"keyword:{kw[:24]}")
    segs = item.get("segments") or item.get("sections")
    if isinstance(segs, list):
        record(len(segs) >= 2, f"segments({len(segs)})")
    record(not PLACEHOLDER.search(body), "no-placeholder")

    return (passed / applicable) if applicable else 1.0, checks


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-score", type=float, default=None)
    args = ap.parse_args()

    files = sorted(GEN_DIR.glob("daily-*.json"))
    if not files:
        print(f"[eval] no generated files in {GEN_DIR} — nothing to evaluate")
        return 0

    total = 0.0
    n = 0
    for f in files:
        data = json.loads(f.read_text(encoding="utf-8"))
        items = data.get("items") or [data]
        print(f"\n== {f.name} ==")
        for it in items:
            s, checks = score_item(it)
            total += s
            n += 1
            flag = "OK  " if s >= 0.75 else "LOW "
            print(f" {flag} {s:.2f}  {it.get('title', '?')[:48]}")
            for c in checks:
                if c.startswith("FAIL"):
                    print(f"       {c}")

    avg = total / n if n else 1.0
    print(f"\n[eval] items={n} avg_score={avg:.2f}")
    if args.min_score is not None and avg < args.min_score:
        print(f"[eval] BELOW GATE {args.min_score}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
