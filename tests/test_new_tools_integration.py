"""Cross-cutting integration tests for the new tool suite:

    automation/trend_history.py
    automation/competitor_watch.py
    automation/hook_suggest.py (+ config/hook_templates.json)
    automation/weekly_digest.py

Safety net for features landing in parallel: every check is guarded by
importlib.util.find_spec / path-exists so CI stays green while siblings
arrive incrementally. When a target IS present we assert hard:

  * module imports cleanly
  * exposes a callable main() CLI entry (repo convention)
  * ``python automation/<name>.py --help`` exits 0 offline (argparse)

Plus data contracts for config/hook_templates.json and
docs/trend_history/dataset.jsonl when those artifacts exist.

All checks are offline ($0): --help exits inside argparse before any
network call; dataset/template validation is pure json parsing.
"""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

EXPECTED_MODULES = [
    "trend_history",
    "competitor_watch",
    "hook_suggest",
    "weekly_digest",
]

HOOK_TEMPLATE_KEYS = {"id", "name", "formula_en", "niches"}
DATASET_KEYS = {"date", "region", "title", "views", "vph", "outlier", "url"}


def _module_present(name: str) -> bool:
    """True iff automation/<name>.py exists and is discoverable."""
    try:
        return importlib.util.find_spec(f"automation.{name}") is not None
    except (ImportError, ValueError):
        return False


# ---------------------------------------------------------------------------
# Per-module integration checks (skip-if-missing)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", EXPECTED_MODULES)
def test_module_imports_with_main_entry(name):
    """Module imports and exposes a callable main() CLI entry."""
    if not _module_present(name):
        pytest.skip(f"automation.{name} not present yet (sibling in flight)")
    import importlib

    mod = importlib.import_module(f"automation.{name}")
    assert hasattr(mod, "main"), f"automation.{name} must define main()"
    assert callable(mod.main), f"automation.{name}.main must be callable"


@pytest.mark.parametrize("name", EXPECTED_MODULES)
def test_module_help_exits_zero_offline(name):
    """`python automation/<name>.py --help` exits 0 without network."""
    if not _module_present(name):
        pytest.skip(f"automation.{name} not present yet (sibling in flight)")
    script = ROOT / "automation" / f"{name}.py"
    proc = subprocess.run(
        [sys.executable, str(script), "--help"],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(ROOT),
    )
    combined = (proc.stdout or "") + (proc.stderr or "")
    assert proc.returncode == 0, (
        f"--help exited {proc.returncode}\nstdout:\n{proc.stdout}\n"
        f"stderr:\n{proc.stderr}"
    )
    # stdlib argparse convention: help text starts with "usage:"
    assert "usage:" in combined.lower(), (
        f"expected argparse usage text from automation/{name}.py --help\n"
        f"output:\n{combined[:2000]}"
    )


# ---------------------------------------------------------------------------
# Data contracts (skip-if-missing)
# ---------------------------------------------------------------------------


def _load_template_items(path: Path):
    """Accept either a top-level list or {"<key>": [...]} wrapper."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        lists = [v for v in data.values() if isinstance(v, list)]
        if len(lists) == 1:
            return lists[0]
    pytest.fail(
        f"{path}: expected a JSON list or a dict wrapping exactly one list, "
        f"got {type(data).__name__}"
    )


def test_hook_templates_contract():
    """config/hook_templates.json: >=8 items, each with required keys."""
    path = ROOT / "config" / "hook_templates.json"
    if not path.exists():
        pytest.skip("config/hook_templates.json not present yet")
    items = _load_template_items(path)
    assert isinstance(items, list), "hook templates must be a list"
    assert len(items) >= 8, f"expected >=8 hook templates, got {len(items)}"
    for i, item in enumerate(items):
        assert isinstance(item, dict), f"template[{i}] is not an object"
        missing = HOOK_TEMPLATE_KEYS - set(item)
        assert not missing, f"template[{i}] missing keys: {sorted(missing)}"


def test_trend_dataset_jsonl_contract():
    """docs/trend_history/dataset.jsonl: every line parses as JSON with
    required keys {date,region,title,views,vph,outlier,url}."""
    path = ROOT / "docs" / "trend_history" / "dataset.jsonl"
    if not path.exists():
        pytest.skip("docs/trend_history/dataset.jsonl not present yet")
    raw_lines = [
        ln
        for ln in path.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    assert raw_lines, f"{path} exists but contains no records"
    for lineno, line in enumerate(raw_lines, start=1):
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            pytest.fail(f"{path}:{lineno} is not valid JSON: {exc}")
        assert isinstance(record, dict), f"{path}:{lineno} is not a JSON object"
        missing = DATASET_KEYS - set(record)
        assert not missing, f"{path}:{lineno} missing keys: {sorted(missing)}"


# ---------------------------------------------------------------------------
# Suite-level visibility: always-runs summary of what landed (never fails)
# ---------------------------------------------------------------------------


def test_new_tools_presence_report():
    """Always passes; prints which siblings are present so a verbose pytest
    run shows integration status even when everything skips."""
    present = [n for n in EXPECTED_MODULES if _module_present(n)]
    missing = [n for n in EXPECTED_MODULES if n not in present]
    hooks_ok = (ROOT / "config" / "hook_templates.json").exists()
    dataset_ok = (ROOT / "docs" / "trend_history" / "dataset.jsonl").exists()
    print(
        f"\n[new-tools] modules present: {present or 'none'} | "
        f"missing: {missing or 'none'} | "
        f"hook_templates.json: {hooks_ok} | dataset.jsonl: {dataset_ok}"
    )
