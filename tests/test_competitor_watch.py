"""Competitor watch unit tests — fixture XML only, no network, no credentials."""
import sys
from datetime import datetime, UTC, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from automation.competitor_watch import (  # noqa: E402
    classify_outlier,
    median,
    parse_rss,
    render_channel_md,
    slugify,
    views_per_hour,
)

FIXTURE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015"
      xmlns:media="http://search.yahoo.com/mrss/"
      xmlns="http://www.w3.org/2005/Atom">
 <link rel="self" href="https://www.youtube.com/feeds/videos.xml?channel_id=UCtest123"/>
 <id>yt:channel:UCtest123</id>
 <title>Test Channel</title>
 <author><name>Test Channel</name></author>
 <entry>
  <id>yt:video:vidAAA</id>
  <yt:videoId>vidAAA</yt:videoId>
  <yt:channelId>UCtest123</yt:channelId>
  <title>First video สวัสดี</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=vidAAA"/>
  <author><name>Test Channel</name></author>
  <published>2026-08-25T10:00:00+00:00</published>
  <updated>2026-08-25T11:00:00+00:00</updated>
  <media:group><media:title>First video</media:title></media:group>
 </entry>
 <entry>
  <id>yt:video:vidBBB</id>
  <yt:videoId>vidBBB</yt:videoId>
  <yt:channelId>UCtest123</yt:channelId>
  <title>Second video</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=vidBBB"/>
  <author><name>Test Channel</name></author>
  <published>2026-08-24T08:30:00+00:00</published>
  <updated>2026-08-24T09:00:00+00:00</updated>
  <media:group><media:title>Second video</media:title></media:group>
 </entry>
 <entry>
  <!-- no yt:videoId — must fall back to link href -->
  <id>yt:video:vidCCC</id>
  <yt:channelId>UCtest123</yt:channelId>
  <title>Third video</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=vidCCC"/>
  <author><name>Test Channel</name></author>
  <published>2026-08-23T06:00:00+00:00</published>
  <updated>2026-08-23T07:00:00+00:00</updated>
 </entry>
 <entry>
  <!-- no id and no link — must be skipped entirely -->
  <id>yt:video:</id>
  <title>Broken entry</title>
  <published>2026-08-22T00:00:00+00:00</published>
 </entry>
</feed>
"""


# ------------------------------------------------------------------ parse_rss


def test_parse_rss_extracts_entries_from_fixture():
    entries = parse_rss(FIXTURE_RSS)
    assert len(entries) == 3  # broken 4th entry skipped
    assert entries[0]["video_id"] == "vidAAA"
    assert entries[0]["title"] == "First video สวัสดี"
    assert entries[0]["published"] == "2026-08-25T10:00:00+00:00"
    assert entries[0]["url"] == "https://youtu.be/vidAAA"


def test_parse_rss_falls_back_to_link_href_for_video_id():
    entries = parse_rss(FIXTURE_RSS)
    third = entries[2]
    assert third["video_id"] == "vidCCC"
    assert third["url"] == "https://youtu.be/vidCCC"


def test_parse_rss_empty_feed_returns_empty_list():
    feed = '<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"></feed>'
    assert parse_rss(feed) == []


# -------------------------------------------------------------------- median


def test_median_odd_and_even_counts():
    assert median([1.0, 3.0, 100.0]) == 3.0
    assert median([1.0, 2.0, 3.0, 4.0]) == 2.5


def test_median_empty_is_zero():
    assert median([]) == 0.0


# ----------------------------------------------------------- outlier / VPH


def test_classify_outlier_threshold():
    assert classify_outlier(300.0, 100.0) is False  # exactly 3x is NOT > 3x
    assert classify_outlier(301.0, 100.0) is True
    assert classify_outlier(299.9, 100.0) is False


def test_classify_outlier_no_baseline_never_flags():
    assert classify_outlier(99999.0, 0.0) is False


def test_views_per_hour_simple_math():
    now = datetime(2026, 8, 26, 12, 0, tzinfo=UTC)
    pub = "2026-08-26T10:00:00+00:00"  # exactly 2h old
    assert views_per_hour(500, pub, now=now) == 250.0


def test_views_per_hour_floors_age_at_half_hour():
    now = datetime(2026, 8, 26, 12, 0, tzinfo=UTC)
    pub = "2026-08-26T11:57:00+00:00"  # 3 minutes old
    assert views_per_hour(100, pub, now=now) == 200.0  # 100 / 0.5


def test_views_per_hour_handles_z_suffix_and_naive():
    now = datetime(2026, 8, 26, 12, 0, tzinfo=UTC)
    assert views_per_hour(3600, "2026-08-26T11:00:00Z", now=now) == 3600.0
    assert views_per_hour(7200, "2026-08-26T11:00:00", now=now) == 7200.0


def test_views_per_hour_bad_timestamp_is_zero():
    assert views_per_hour(100, "not-a-date") == 0.0


# ------------------------------------------------------------------- slugify


def test_slugify_ascii_names():
    assert slugify("zbing z.") == "zbing-z"
    assert slugify("TOR Torpedo") == "tor-torpedo"
    assert slugify("PRIMKUNG") == "primkung"


def test_slugify_keeps_thai_characters():
    assert slugify("กิต งายย") == "กิต-งายย"


def test_slugify_degenerate_input_has_safe_fallback():
    assert slugify("!!!") == "unnamed"
    assert slugify("  ") == "unnamed"


# ------------------------------------------------------------ render_channel_md


def _row(title, vph, views=1000, outlier=False):
    return {
        "video_id": "v1", "title": title, "published": "2026-08-25T10:00:00+00:00",
        "url": "https://youtu.be/v1", "views": views, "vph": vph, "outlier": outlier,
    }


def test_render_marks_outliers_and_includes_baseline():
    comp = {"name": "Test", "channel_id": "UCtest123", "note": "n"}
    rows = [_row("hot", 400.0), _row("warm", 100.0)]  # median 250 → none >750; force flag:
    rows[0]["outlier"] = True
    md = render_channel_md(comp, rows, datetime(2026, 8, 26, tzinfo=UTC))
    assert "# Competitor: Test" in md
    assert "`UCtest123`" in md
    assert "Median VPH (baseline): 250" in md
    assert "**OUTLIER**" in md
    assert "| Published | Title | Views | VPH | Flag | URL |" in md


def test_render_rows_sorted_vph_desc_by_caller_contract():
    """run() sorts before rendering; renderer preserves given order."""
    comp = {"name": "T", "channel_id": "UCt", "note": ""}
    rows = [_row("bbb", 10.0), _row("aaa", 5.0)]
    md = render_channel_md(comp, rows, datetime.now(UTC))
    assert md.index("bbb") < md.index("aaa")
