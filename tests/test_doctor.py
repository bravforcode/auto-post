"""Safe, non-mutating operator doctor checks."""
from __future__ import annotations

import json


def _production_env(monkeypatch):
    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("JWT_SECRET", "doctor-test-secret-0123456789abcdef0123456789")
    monkeypatch.setenv("TENANT_MODE", "single")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://user:password@db:5432/auto_post")
    monkeypatch.setenv("CORS_ORIGINS", "https://app.example.test")
    monkeypatch.setenv("VIDEO_ANALYSIS_WORKER_URL", "https://worker.example.test")
    monkeypatch.setenv("VIDEO_ANALYSIS_WORKER_TOKEN", "worker-token-that-must-not-print")
    monkeypatch.delenv("SITE_REBUILD_WEBHOOKS", raising=False)
    monkeypatch.delenv("SITE_REBUILD_WEBHOOK_SECRET", raising=False)


def test_doctor_report_is_safe_and_has_one_migration_head(monkeypatch):
    _production_env(monkeypatch)
    from scripts import doctor

    report = doctor.collect_report()
    serialized = json.dumps(report, ensure_ascii=False)
    assert report["ready"] is True
    assert report["checks"]["migrations"]["head_count"] == 1
    assert report["checks"]["auth"]["jwt_configured"] is True
    assert report["checks"]["worker"]["token_configured"] is True
    assert "doctor-test-secret-0123456789abcdef0123456789" not in serialized
    assert "worker-token-that-must-not-print" not in serialized
    assert "password@db" not in serialized


def test_doctor_fails_closed_for_production_without_worker(monkeypatch):
    _production_env(monkeypatch)
    monkeypatch.delenv("VIDEO_ANALYSIS_WORKER_URL", raising=False)
    monkeypatch.delenv("VIDEO_ANALYSIS_WORKER_TOKEN", raising=False)
    from scripts import doctor

    report = doctor.collect_report()
    assert report["ready"] is False
    assert report["checks"]["worker"]["ok"] is False
    assert "worker_not_configured" in report["checks"]["worker"]["issues"]


def test_doctor_json_cli_does_not_probe_or_print_secret(monkeypatch, capsys):
    _production_env(monkeypatch)
    from scripts import doctor

    monkeypatch.setattr(doctor, "check_worker_readiness", lambda: (_ for _ in ()).throw(AssertionError("no probe")))
    assert doctor.main(["--json"]) == 0
    output = capsys.readouterr().out
    assert "doctor-test-secret-that-must-not-print" not in output
    parsed = json.loads(output)
    assert parsed["checks"]["migrations"]["head_count"] == 1


def test_doctor_safe_alias_does_not_probe(monkeypatch, capsys):
    _production_env(monkeypatch)
    from scripts import doctor

    monkeypatch.setattr(doctor, "check_worker_readiness", lambda: (_ for _ in ()).throw(AssertionError("no probe")))
    assert doctor.main(["--safe"]) == 0
    output = capsys.readouterr().out
    assert "doctor ready=true" in output
