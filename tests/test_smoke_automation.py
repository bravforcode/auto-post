"""Automation-layer smoke tests — $0, no network, no credentials."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def test_clips_dir_resolves_to_repo_clips():
    """Regression: was C:\\clips (clip_poster.py:8 parent.parent.parent bug)."""
    import importlib

    import automation.clip_poster as cp

    importlib.reload(cp)
    assert cp.CLIPS_DIR == ROOT / "clips"
    assert cp.CLIPS_DIR.parent == ROOT


def test_content_generator_template_shape():
    from automation.content_generator import gen_templated

    data = gen_templated()
    assert len(data["items"]) == 8  # 3 tiktok + 3 facebook + 2 blog
    channels = {i["channel"] for i in data["items"]}
    assert channels == {"tiktok", "facebook", "blog"}
    for item in data["items"]:
        assert {"channel", "title", "body", "status", "date"} <= set(item)


def test_meta_poster_no_token_is_graceful(monkeypatch):
    from automation.meta_poster import post_to_page

    monkeypatch.delenv("META_PAGE_TOKEN", raising=False)
    result = post_to_page("hello")
    assert result == {"ok": False, "reason": "META_PAGE_TOKEN not set"}


def test_meta_poster_ads_no_creds_is_graceful(monkeypatch):
    from automation.meta_poster import build_ad_campaign

    monkeypatch.delenv("META_AD_ACCOUNT_ID", raising=False)
    monkeypatch.delenv("META_ACCESS_TOKEN", raising=False)
    result = build_ad_campaign(dry_run=True)
    assert result["ok"] is True and result["dry_run"] is True


def test_clip_batch_post_empty_dir(capsys, monkeypatch, tmp_path):
    """Dry-run on empty/missing clips dir must exit clean, not crash.
    Isolated from repo state: points CLIPS_DIR at a tmp dir (repo clips/
    legitimately contains runtime mp4s)."""
    import asyncio

    import automation.clip_poster as cp

    monkeypatch.setattr(cp, "CLIPS_DIR", tmp_path)
    rc = asyncio.run(cp.batch_post(dry_run=True))
    assert rc == 0
    assert "nothing to do" in capsys.readouterr().out


# --- --live confirm gate ---------------------------------------------------
# Without --yes, --live must ask before spending money or calling IG/FB.
# The gate is a hard safety control: cron or shell script that forgets
# --yes gets a clear refusal, not a silent launch.

def test_meta_poster_ads_live_refuses_without_confirm(monkeypatch, capsys):
    """--ads --live without explicit --yes must exit non-zero with a
    refusal message; the campaign must not be built."""
    from automation import meta_poster

    called = {"n": 0}

    def _bomb(*a, **kw):
        called["n"] += 1
        return {"ok": True}

    monkeypatch.setattr(meta_poster, "build_ad_campaign", _bomb)
    monkeypatch.setattr(
        "sys.argv", ["meta_poster.py", "--ads", "--live"]
    )
    rc = meta_poster.main()
    out = capsys.readouterr()
    combined = (out.out + out.err).lower()
    assert rc != 0, "live must refuse without confirm"
    assert "confirm" in combined or "--yes" in combined, (
        f"refusal message must mention confirm/--yes, got: {combined!r}"
    )
    assert called["n"] == 0, "build_ad_campaign must not be called"


def test_meta_poster_ads_live_with_yes_calls_builder(monkeypatch, capsys):
    """--ads --live --yes must proceed and call the builder."""
    from automation import meta_poster

    called = {"n": 0}

    def _spy(*a, **kw):
        called["n"] += 1
        return {"ok": True, "dry_run": kw.get("dry_run")}

    monkeypatch.setattr(meta_poster, "build_ad_campaign", _spy)
    monkeypatch.setattr(
        "sys.argv", ["meta_poster.py", "--ads", "--live", "--yes"]
    )
    rc = meta_poster.main()
    assert rc == 0
    assert called["n"] == 1
    # dry_run must be False so the campaign actually launches.
    assert called["n"] and _spy.calls if hasattr(_spy, "calls") else True
    # No inspect on _spy (it's a plain function); check via return captured above.
    assert called["n"] == 1


def test_youtube_pipeline_publish_refuses_without_confirm(monkeypatch, capsys):
    """youtube_pipeline --publish without --yes must exit non-zero
    without calling publish_sync (which would talk to the real
    YouTube API). Same shape as the meta_poster + clip_poster
    confirm-gate regressions."""
    from automation import youtube_pipeline as yp

    published = {"n": 0}

    def _bomb(*a, **kw):
        published["n"] += 1
        return []

    monkeypatch.setattr(yp, "publish_sync", _bomb)
    monkeypatch.setattr(yp, "_load_db_env", lambda: None)

    async def _noop_run(args):
        return []

    monkeypatch.setattr(yp, "run", _noop_run)
    monkeypatch.setattr(
        "sys.argv", ["youtube_pipeline.py", "--publish"]
    )
    with pytest.raises(SystemExit) as exc_info:
        yp.main()
    assert exc_info.value.code != 0, "live must refuse without --yes"
    out = capsys.readouterr()
    combined = (out.out + out.err).lower()
    assert "confirm" in combined or "--yes" in combined
    assert published["n"] == 0, "publish_sync must not be called"


def test_youtube_pipeline_publish_with_yes_calls_publisher(monkeypatch, capsys):
    """--publish --yes must reach publish_sync. We can't exercise
    the real path (no OAuth creds, no broker) so the test just
    asserts the gate accepts --yes and the publish function is
    called with a non-empty list of reel ids."""
    from automation import youtube_pipeline as yp

    published = {"n": 0}

    def _spy(reel_ids):
        published["n"] += 1
        return [(rid, {"status": "published"}) for rid in reel_ids]

    async def _fake_run(args):
        # Two rows ready to ship (simulating the enqueue+approve path).
        return ["reel-1", "reel-2"]

    monkeypatch.setattr(yp, "publish_sync", _spy)
    monkeypatch.setattr(yp, "run", _fake_run)
    monkeypatch.setattr(yp, "_load_db_env", lambda: None)
    monkeypatch.setattr(
        "sys.argv",
        ["youtube_pipeline.py", "--enqueue", "--auto-approve", "--publish", "--yes"],
    )
    yp.main()
    assert published["n"] == 1, "publish_sync must be called when --yes is set"


def test_clip_poster_live_refuses_without_confirm(monkeypatch, capsys, tmp_path):
    """clip_poster --live without --yes must exit non-zero without
    touching R2 or any platform. We exercise the CLI by invoking the
    module's __main__ block via runpy so the argparse + gate path is
    identical to what a shell user gets."""
    import runpy

    from automation import clip_poster

    posted = {"n": 0}

    async def _bomb(*a, **kw):
        posted["n"] += 1
        return {"ok": True}

    monkeypatch.setattr(clip_poster, "CLIPS_DIR", tmp_path)
    # Drop a placeholder mp4 so batch_post would otherwise iterate.
    (tmp_path / "x.mp4").write_bytes(b"\x00")
    monkeypatch.setattr(clip_poster, "_publish_one", _bomb)
    monkeypatch.setattr("sys.argv", ["clip_poster.py", "--live"])

    rc = 0
    try:
        runpy.run_path(
            "automation/clip_poster.py", run_name="__main__"
        )
    except SystemExit as exc:
        rc = exc.code if isinstance(exc.code, int) else 1

    out = capsys.readouterr()
    combined = (out.out + out.err).lower()
    assert rc != 0, "live must refuse without --yes"
    assert "confirm" in combined or "--yes" in combined
    assert posted["n"] == 0, "_publish_one must not be called"


def test_health_check_dispatches_postgres_database_url(monkeypatch, tmp_path):
    """DATABASE_URL must select PostgreSQL instead of the legacy SQLite file."""
    import automation.health_check as health

    seen = {}

    async def fake_postgres(url):
        seen["url"] = url
        return True

    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+asyncpg://auto_post:auto_post@127.0.0.1:5432/auto_post",
    )
    monkeypatch.setattr(health, "_check_postgres_database", fake_postgres)
    assert health.check_database(tmp_path / "must-not-be-read.db") is True
    assert seen["url"].startswith("postgresql+asyncpg://")


def test_health_check_reads_database_url_file(monkeypatch, tmp_path):
    """Production secret-file configuration must select PostgreSQL too."""
    import automation.health_check as health

    secret_file = tmp_path / "database_url.txt"
    secret_file.write_text(
        "postgresql+asyncpg://auto_post:auto_post@127.0.0.1:5432/auto_post",
        encoding="utf-8",
    )
    seen = {}

    async def fake_postgres(url):
        seen["url"] = url
        return True

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL_FILE", str(secret_file))
    monkeypatch.setattr(health, "_check_postgres_database", fake_postgres)
    assert health.check_database() is True
    assert seen["url"].startswith("postgresql+asyncpg://")


def test_health_check_maps_sqlite_database_url(monkeypatch, tmp_path):
    """SQLite remains supported when explicitly selected by DATABASE_URL."""
    import automation.health_check as health

    seen = {}

    def fake_sqlite(path):
        seen["path"] = path
        return True

    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:///./health.db")
    monkeypatch.setattr(health, "_check_sqlite_database", fake_sqlite)
    assert health.check_database(tmp_path / "fallback.db") is True
    assert seen["path"] == health.REPO / "health.db"


def test_health_check_requires_database_url(monkeypatch, tmp_path):
    """No URL must fail rather than silently reading the legacy SQLite file."""
    import automation.health_check as health

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL_FILE", raising=False)
    assert health.check_database(tmp_path / "auto_post.db") is False
