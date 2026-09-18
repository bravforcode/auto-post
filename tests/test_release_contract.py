"""Static release-safety checks for the documented production boundary."""

from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _read(*parts: str) -> str:
    return (ROOT.joinpath(*parts)).read_text(encoding="utf-8")


def test_ci_is_callable_by_release_workflows() -> None:
    assert "workflow_call:" in _read(".github", "workflows", "ci.yml")


def test_fly_deploy_requires_manual_production_gate() -> None:
    text = _read(".github", "workflows", "deploy.yml")
    assert "\n  push:\n" not in text
    assert "  workflow_dispatch:" in text
    assert "environment: production" in text
    assert "pass-through:" not in text


def test_legacy_fly_route_cannot_use_a_hardcoded_host() -> None:
    text = _read(".github", "workflows", "deploy.yml")
    assert "legacy_confirm" in text
    assert "fly_app" in text
    assert "smoke_url" in text
    assert "auto-post-th.fly.dev" not in text
    assert "/readyz" in text


def test_scheduled_live_pipelines_are_manual_until_route_is_verified() -> None:
    for name in ("daily-pipeline.yml", "multi-batch.yml"):
        assert "  schedule:" not in _read(".github", "workflows", name)


def test_compose_private_pilot_is_canonical_in_operator_docs() -> None:
    text = _read("docs", "DEPLOY.md").lower()
    assert "canonical" in text
    assert "docker-compose.prod.yml" in text
    assert "caddy" in text
    assert "private youtube pilot" in text


def test_pilot_runbook_uses_current_migration_head() -> None:
    text = _read("docs", "RUNBOOK_YOUTUBE_PRIVATE_PILOT.md")
    assert "0018_video_analysis_tenant_idempotency" in text
    assert "verifies the 0009 pilot schema head" not in text
