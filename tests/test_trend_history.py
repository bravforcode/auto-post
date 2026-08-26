"""Pure-logic tests for automation/trend_history.py (+ trend_scout helpers).

No network, no credentials, no repo-state writes — tmp_path fixtures only.
"""
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from automation.trend_history import (
    append_rows,
    date_slug,
    filter_new_rows,
    md_path_for,
    read_jsonl,
    row_from_trend,
    seen_urls_for_date,
)
from automation.trend_scout import parse_duration_seconds


def _row(url: str, date: str = "2026-08-26", region: str = "TH") -> dict:
    return {"date": date, "region": region, "title": "t", "channel": "c",
            "subs": 1000, "views": 5000, "vph": 300, "outlier": 1.5,
            "like_pct": 4.2, "url": url}


# --- date filename generation -------------------------------------------------

def test_date_slug_formats_utc_date():
    assert date_slug(datetime(2026, 8, 26, 13, 45, tzinfo=UTC)) == "2026-08-26"


def test_md_path_for_uses_date_filename():
    p = md_path_for("2026-08-26")
    assert p.name == "2026-08-26.md"
    assert p.parent.name == "trend_history"


# --- duration parser ----------------------------------------------------------

def test_parse_duration_minutes_seconds():
    assert parse_duration_seconds("PT3M21S") == 201


def test_parse_duration_seconds_only():
    assert parse_duration_seconds("PT59S") == 59


def test_parse_duration_with_hours():
    assert parse_duration_seconds("PT1H2M3S") == 3723


def test_parse_duration_empty_or_malformed_is_zero():
    assert parse_duration_seconds("") == 0
    assert parse_duration_seconds("garbage") == 0
    # hour-long video must NOT pass a <=61s shorts filter (old regex bug)
    assert parse_duration_seconds("PT1H10M0S") > 61


# --- row mapping ---------------------------------------------------------------

def test_row_from_trend_maps_like_pct():
    trend = {"title": "T", "channel": "C", "subs": 10, "views": 20,
             "vph": 5, "like%": 8.1, "outlier": 2.5, "url": "https://youtu.be/x"}
    row = row_from_trend(trend, "2026-08-26", "US")
    assert set(row) == {"date", "region", "title", "channel", "subs", "views",
                        "vph", "outlier", "like_pct", "url"}
    assert row["like_pct"] == 8.1 and row["date"] == "2026-08-26" and row["region"] == "US"


# --- jsonl read / dedupe merge --------------------------------------------------

def test_read_jsonl_skips_blank_and_malformed_lines(tmp_path):
    p = tmp_path / "dataset.jsonl"
    p.write_text(
        json.dumps(_row("u1")) + "\n"
        + "\n"
        + "{not json}\n"
        + json.dumps(_row("u2")) + "\n",
        encoding="utf-8",
    )
    rows = read_jsonl(p)
    assert [r["url"] for r in rows] == ["u1", "u2"]


def test_read_jsonl_missing_file_is_empty(tmp_path):
    assert read_jsonl(tmp_path / "nope.jsonl") == []


def test_seen_urls_scoped_to_date_only():
    rows = [_row("a", date="2026-08-25"), _row("b", date="2026-08-26")]
    assert seen_urls_for_date(rows, "2026-08-26") == {"b"}


def test_filter_new_rows_dedupes_within_batch_and_against_seen():
    seen = {"a"}
    batch = [_row("a"), _row("b"), _row("b"), _row("c")]
    out = filter_new_rows(batch, seen)
    assert [r["url"] for r in out] == ["b", "c"]


def test_same_day_rerun_appends_only_new_urls(tmp_path):
    """Full merge cycle: run 1 appends 3 urls; rerun with 2 dups + 1 new
    appends only the new one."""
    ds = tmp_path / "dataset.jsonl"
    day = "2026-08-26"

    first = filter_new_rows([_row(f"u{i}") for i in range(3)], set())
    append_rows(ds, first)
    assert len(read_jsonl(ds)) == 3

    rerun_batch = [_row("u0"), _row("u1"), _row("fresh")]
    seen = seen_urls_for_date(read_jsonl(ds), day)
    appended = filter_new_rows(rerun_batch, seen)
    append_rows(ds, appended)

    rows = read_jsonl(ds)
    assert [r["url"] for r in rows] == ["u0", "u1", "u2", "fresh"]
    assert all(r["date"] == day for r in rows)


def test_append_rows_creates_parent_dirs_and_valid_jsonl(tmp_path):
    ds = tmp_path / "newdir" / "dataset.jsonl"
    append_rows(ds, [_row("x", region="JP")])
    lines = ds.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["region"] == "JP"
