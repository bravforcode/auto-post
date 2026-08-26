"""Automation-layer smoke tests — $0, no network, no credentials."""
import json
import sys
from pathlib import Path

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
    assert result["ok"] is False and "not set" in result["reason"]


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
