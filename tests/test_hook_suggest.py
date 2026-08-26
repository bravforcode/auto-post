"""Hook template library tests — offline, no network, no AI."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from automation.hook_suggest import (  # noqa: E402
    CONFIG_PATH,
    load_templates,
    rank_templates,
    score_template,
    suggest,
)

REQUIRED_KEYS = {"id", "name", "formula_th", "formula_en", "niches", "evidence_url", "example_titles"}


def test_json_schema_validity():
    templates = load_templates()
    assert len(templates) >= 8, f"need >=8 templates, got {len(templates)}"
    ids = set()
    for tpl in templates:
        assert REQUIRED_KEYS <= set(tpl), f"missing keys in {tpl.get('id')}: {REQUIRED_KEYS - set(tpl)}"
        assert isinstance(tpl["id"], str) and tpl["id"]
        assert isinstance(tpl["formula_th"], str) and tpl["formula_th"]
        assert isinstance(tpl["formula_en"], str) and tpl["formula_en"]
        assert isinstance(tpl["niches"], list) and len(tpl["niches"]) >= 2
        assert isinstance(tpl["example_titles"], list) and len(tpl["example_titles"]) >= 1
        assert tpl["evidence_url"].startswith("http")
        ids.add(tpl["id"])
    assert len(ids) == len(templates), "duplicate template ids"


def test_ranking_gaming_challenge_topic():
    """Synthetic gaming/challenge topic should rank challenge_rule first."""
    ranked = rank_templates(load_templates(), "ท้าทายถ้าวิ่ง 1000 รอบ challenge")
    top_id = ranked[0][0]["id"]
    assert top_id == "challenge_rule"
    assert ranked[0][1] > 0


def test_ranking_story_secret_topic():
    ranked = rank_templates(load_templates(), "เปิดความลับ storytime แฉ drama")
    assert ranked[0][0]["id"] == "secret_reveal"


def test_ranking_list_education_topic():
    ranked = rank_templates(load_templates(), "5 tips เทคนิคการเงิน productivity")
    assert ranked[0][0]["id"] == "countdown_list"


def test_suggest_returns_max_three_with_scores():
    results = suggest("gaming minecraft build base")
    assert 1 <= len(results) <= 3
    scores = [s for _, s in results]
    assert scores == sorted(scores, reverse=True), "results must be score-descending"


def test_no_match_falls_back_to_declared_order():
    results = suggest("zzzz qqqq")
    assert len(results) == 3
    templates = load_templates()
    assert [t["id"] for t, _ in results] == [t["id"] for t in templates[:3]]


def test_score_template_weights():
    tpl = {"niches": ["gaming"], "keywords": ["minecraft"]}
    assert score_template(tpl, "MINECRAFT gaming video") == 5  # 3 niche + 2 keyword
    assert score_template(tpl, "cooking show") == 0


def test_cli_smoke_subprocess():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "automation" / "hook_suggest.py"), "--topic", "challenge 1000 รอบ"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert "Challenge Rule / Wager" in proc.stdout
    assert "formula" in proc.stdout.lower() or "TH formula" in proc.stdout


def test_config_path_exists_and_parses():
    assert CONFIG_PATH.exists()
    data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, list)
