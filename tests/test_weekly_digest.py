"""Offline tests for automation/weekly_digest.py (fixture JSONL in tmp_path)."""
from __future__ import annotations

import json
from datetime import date

import pytest

from automation.weekly_digest import (
    aggregate,
    filter_rows,
    main,
    parse_week,
    top_keywords,
)

W34_MON = date.fromisocalendar(2026, 34, 1)  # Monday of ISO week 2026-W34
W35_MON = date.fromisocalendar(2026, 35, 1)


def _row(d: date, url: str, views: int, vph: int, outlier: float,
         region: str = "TH", title: str = "Roblox Brookhaven โจทย์แปลก",
         channel: str = "ChanA") -> dict:
    return {
        "date": d.isoformat(), "region": region, "title": title,
        "channel": channel, "subs": 1000, "views": views, "vph": vph,
        "outlier": outlier, "like_pct": 5.0, "url": url,
    }


def _write_jsonl(path, rows: list[dict]) -> None:
    path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
        encoding="utf-8",
    )


def test_parse_week_explicit_and_default():
    assert parse_week("2026-W34") == (2026, 34)
    y, w = parse_week(None)
    assert isinstance(y, int) and 1 <= w <= 53


def test_filter_rows_week_and_region():
    rows = [
        _row(W34_MON, "u1", 100, 10, 1.0),
        _row(W34_MON.fromordinal(W34_MON.toordinal() + 2), "u2", 200, 20, 2.0),
        _row(W35_MON, "u3", 300, 30, 3.0),                      # other week
        _row(W34_MON, "u4", 400, 40, 4.0, region="US"),          # other region
        {"date": "not-a-date"},                                  # bad row dropped
    ]
    kept = filter_rows(rows, 2026, 34, None)
    assert [r["url"] for r in kept] == ["u1", "u2", "u4"]
    assert [r["url"] for r in filter_rows(rows, 2026, 34, "TH")] == ["u1", "u2"]
    assert filter_rows(rows, 2026, 35, None)[0]["url"] == "u3"


def test_aggregate_growth_max_vph_outlier_rank():
    d1 = W34_MON
    d3 = date.fromisocalendar(2026, 34, 3)
    rows = [
        _row(d3, "https://youtu.be/x", 1500, 900, 8.0, title="Marvel trailer"),
        _row(d1, "https://youtu.be/x", 1000, 500, 5.0, title="Marvel trailer"),
        _row(d1, "https://youtu.be/y", 9999, 100, 99.0, title="Other"),
    ]
    vids = aggregate(rows)
    x = next(v for v in vids if v["url"].endswith("x"))
    assert x["views_first"] == 1000 and x["views_last"] == 1500
    assert x["growth_abs"] == 500 and x["growth_pct"] == 50.0
    assert x["max_vph"] == 900 and x["outlier"] == 8.0 and x["sightings"] == 2
    assert vids[0]["url"].endswith("y")  # ranked by outlier desc


def test_top_keywords_excludes_stopwords():
    titles = [
        "The Official Roblox Brookhaven update",
        "Roblox Brookhaven secret door",
        "Roblox new map reveal",
        "Brookhaven funny moments",
    ]
    kws = dict(top_keywords(titles))
    assert kws.get("roblox") == 3 and kws.get("brookhaven") == 3
    assert "the" not in kws and "official" not in kws and "new" not in kws


def test_main_writes_digest_md(tmp_path, capsys):
    ds = tmp_path / "dataset.jsonl"
    rows = [_row(date.fromisocalendar(2026, 34, (i % 7) + 1), f"https://youtu.be/v{i}",
                 1000 * i, 100 * i, float(i)) for i in range(1, 7)]
    _write_jsonl(ds, rows)
    out_dir = tmp_path / "out"
    rc = main(["--week", "2026-W34", "--dataset", str(ds), "--out", str(out_dir)])
    assert rc == 0
    md = (out_dir / "2026-W34.md").read_text(encoding="utf-8")
    assert md.startswith("# Weekly outlier digest — 2026-W34")
    assert "| # | Outlier | MaxVPH |" in md
    assert "## Pattern notes" in md
    assert "[weekly-digest] wrote" in capsys.readouterr().out


def test_main_insufficient_data_is_graceful(tmp_path, capsys):
    ds = tmp_path / "dataset.jsonl"
    _write_jsonl(ds, [_row(W34_MON, f"u{i}", 100, 10, 1.0) for i in range(2)])
    rc = main(["--week", "2026-W34", "--dataset", str(ds), "--out", str(tmp_path / "o")])
    assert rc == 0
    assert "insufficient data" in capsys.readouterr().out
    assert not (tmp_path / "o" / "2026-W34.md").exists()


def test_main_missing_dataset_is_graceful(tmp_path, capsys):
    rc = main(["--week", "2026-W34",
               "--dataset", str(tmp_path / "nope.jsonl"),
               "--out", str(tmp_path / "o")])
    assert rc == 0
    assert "dataset not found" in capsys.readouterr().out


def test_main_bad_week_format_returns_error(capsys):
    rc = main(["--week", "garbage"])
    assert rc == 2
    assert "bad --week" in capsys.readouterr().out
