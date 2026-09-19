from __future__ import annotations

import asyncio
import json

import pytest


def test_analysis_budget_rejects_stage_limits_and_releases_concurrency() -> None:
    from backend.app import config as cfg
    from backend.video_analysis.runtime_probe import (
        AnalysisBudgetExceeded,
        release_analysis_budget,
        reserve_analysis_budget,
    )

    cfg.reset_settings(
        env="development",
        jwt_secret="",
        video_analysis_max_concurrent_jobs=1,
        video_analysis_max_frames=100,
        video_analysis_max_chars=2_000,
        video_analysis_max_seconds=30,
    )
    with pytest.raises(AnalysisBudgetExceeded, match="frames"):
        reserve_analysis_budget({"max_scan_frames": 101}, reservation_id="budget-too-many-frames")

    reservation = reserve_analysis_budget(
        {"max_scan_frames": 50, "max_chars": 1_000, "max_duration_sec": 20},
        reservation_id="budget-first",
    )
    assert reservation.reservation_id == "budget-first"
    with pytest.raises(AnalysisBudgetExceeded, match="concurrent"):
        reserve_analysis_budget(
            {"max_scan_frames": 50, "max_chars": 1_000, "max_duration_sec": 20},
            reservation_id="budget-second",
        )
    release_analysis_budget(reservation.reservation_id)
    assert reserve_analysis_budget(
        {"max_scan_frames": 50, "max_chars": 1_000, "max_duration_sec": 20},
        reservation_id="budget-after-release",
    ).reservation_id == "budget-after-release"
    release_analysis_budget("budget-after-release")


def test_unknown_provider_cost_is_explicitly_unmetered() -> None:
    from backend.video_analysis.runtime_probe import record_analysis_usage

    result = record_analysis_usage({"provider": "new-provider", "prompt_tokens": 20})
    assert result["billing_status"] == "unmetered"
    assert result["cost_usd"] is None
    assert result["cost_usd_verified"] is False


def test_runtime_probe_reports_safe_config_drift_without_secret_values() -> None:
    from backend.app import config as cfg
    from backend.video_analysis.runtime_probe import get_runtime_probe

    cfg.reset_settings(
        env="production",
        jwt_secret="jwt-value-that-must-not-escape-0123456789",
        video_analysis_worker_url="http://worker.internal:8765",
        video_analysis_worker_token="worker-token-that-must-not-escape",
        site_rebuild_webhooks="site_a=https://hooks.internal/rebuild",
        site_rebuild_webhook_secret="webhook-secret-that-must-not-escape",
    )
    probe = get_runtime_probe()
    encoded = json.dumps(probe, sort_keys=True)
    assert probe["ready"] is False
    assert "worker_requires_https" in probe["config_drift"]
    assert "jwt-value" not in encoded
    assert "worker-token" not in encoded
    assert "webhook-secret" not in encoded


def test_production_webhook_without_secret_is_rejected() -> None:
    from backend.app.config import Settings

    with pytest.raises(ValueError, match="webhook secret"):
        Settings(
            _env_file=None,
            env="production",
            jwt_secret="x" * 32,
            site_rebuild_webhooks="site_a=https://hooks.internal/rebuild",
            site_rebuild_webhook_secret="",
        )


def test_readyz_reports_invalid_analysis_worker_transport_safely(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.app import config as cfg
    from backend.main import readyz

    cfg.reset_settings(
        env="production",
        jwt_secret="x" * 32,
        video_analysis_worker_url="http://worker.internal:8765",
        video_analysis_worker_token="worker-token-0123456789abcdef",
    )
    response = asyncio.run(readyz())
    payload = json.loads(response.body)
    assert response.status_code == 503
    assert payload["checks"]["analysis_worker"] == "fail: worker_requires_https"
    assert "worker-token" not in response.body.decode()


def test_worker_timeout_classifier_is_bounded_and_case_insensitive() -> None:
    from backend.tasks.video_analysis_tasks import _is_timeout_error

    assert _is_timeout_error("Persistent worker TIMED OUT") is True
    assert _is_timeout_error("deadline exceeded") is True
    assert _is_timeout_error("authentication failed") is False
