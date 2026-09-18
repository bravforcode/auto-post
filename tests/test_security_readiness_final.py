from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select


ROOT = Path(__file__).resolve().parents[1]
VALID_SECRET = "security-readiness-jwt-secret-0123456789"


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _patch_runtime_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts import doctor

    monkeypatch.setattr(
        doctor,
        "_migration_check",
        lambda: {"ok": True, "head_count": 1, "heads": ["test"], "issues": []},
    )
    from backend.video_analysis import runtime_probe

    monkeypatch.setattr(
        runtime_probe,
        "get_runtime_probe",
        lambda: {"ready": True, "config_drift": [], "budget_scope": "tenant", "budgets": {}},
    )


def _doctor_report(monkeypatch: pytest.MonkeyPatch, **overrides):
    from backend.app import config as cfg
    from scripts import doctor

    values = {
        "env": "production",
        "jwt_secret": VALID_SECRET,
        "tenant_mode": "single",
        "cors_origins": "https://app.example.test",
        "database_url": "postgresql+asyncpg://redacted",
    }
    values.update(overrides)
    cfg.reset_settings(**values)
    monkeypatch.setattr(doctor, "_settings", lambda: cfg.get_settings())
    _patch_runtime_checks(monkeypatch)
    return doctor.collect_report()


def test_windows_preflight_propagates_authoritative_tenant_settings() -> None:
    installer = _read("scripts/install_windows_production_task.ps1")
    runner = _read("scripts/run_windows_production.ps1")

    assert "$TenantMode" in installer
    assert "$DefaultTenantId" in installer
    assert "-TenantMode" in installer
    assert "-DefaultTenantId" in installer
    assert "-ValidateOnly" in installer
    assert "validate_security_startup" in runner
    assert "$DefaultTenantId" in runner
    assert "DEFAULT_TENANT_ID" in runner
    assert "if ($ValidateOnly)" in runner


def test_doctor_reports_invalid_raw_jwt_without_echoing_it(monkeypatch: pytest.MonkeyPatch) -> None:
    raw_secret = VALID_SECRET + " "
    report = _doctor_report(monkeypatch, jwt_secret=raw_secret)
    auth = report["checks"]["auth"]

    assert report["ready"] is False
    assert "jwt_secret_invalid" in auth["issues"]
    assert raw_secret not in json.dumps(report, ensure_ascii=False)


def test_doctor_reports_missing_nonlocal_tenant_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    report = _doctor_report(monkeypatch, tenant_mode=None)
    assert report["ready"] is False
    assert "tenant_mode_required" in report["checks"]["auth"]["issues"]


def test_doctor_reports_missing_multi_tenant_system_default(monkeypatch: pytest.MonkeyPatch) -> None:
    report = _doctor_report(monkeypatch, tenant_mode="multi", default_tenant_id="")
    assert report["ready"] is False
    assert "default_tenant_id_missing" in report["checks"]["auth"]["issues"]


def test_scheduler_validates_before_provider_import_and_work(monkeypatch: pytest.MonkeyPatch) -> None:
    source = _read("scripts/pilot_scheduler.py")
    guard_at = source.index("validate_security_startup")
    provider_at = source.index("from automation import youtube_pipeline")
    assert guard_at < provider_at

    from backend.app import config as cfg
    from scripts import pilot_scheduler

    cfg.reset_settings(
        env="production",
        jwt_secret="",
        tenant_mode="single",
        database_url="sqlite+aiosqlite:///./scheduler-guard.db",
    )
    with pytest.raises(RuntimeError, match="empty JWT_SECRET"):
        pilot_scheduler.run_once()


def test_scheduler_subprocess_refuses_invalid_production_before_work(tmp_path) -> None:
    env = os.environ.copy()
    env.update(
        {
            "PYTHONPATH": str(ROOT),
            "ENV": "production",
            "JWT_SECRET": " ",
            "TENANT_MODE": "single",
            "DATABASE_URL": f"sqlite+aiosqlite:///{tmp_path / 'scheduler.db'}",
            "PILOT_MODE": "true",
            "YOUTUBE_PIPELINE_CONFIRM_LIVE": "1",
        }
    )
    result = subprocess.run(
        [sys.executable, "-c", "from scripts.pilot_scheduler import run_once; run_once()"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    combined = f"{result.stdout}\n{result.stderr}".lower()
    assert result.returncode != 0
    assert "empty jwt_secret" in combined or "validate_jwt_secret" in combined
    assert not (tmp_path / "scheduler.db").exists()


def test_scoped_query_rejects_unverified_cartesian_and_alias_sources() -> None:
    from sqlalchemy.orm import aliased

    from backend.app import config as cfg
    from backend.app.auth import Principal
    from backend.app.tenant import scoped_query
    from backend.models.content_engine import ContentArticle, ContentKeyword

    cfg.reset_settings(env="development", jwt_secret=VALID_SECRET, tenant_mode="multi")
    user = Principal("a@example.test", "viewer", tenant_id="tenant-a")

    cartesian = select(ContentArticle).select_from(ContentArticle, ContentKeyword)
    with pytest.raises(HTTPException, match="unverified FROM sources"):
        scoped_query(None, user, cartesian)

    article_alias = aliased(ContentArticle)
    with pytest.raises(HTTPException, match="unverified FROM clause"):
        scoped_query(None, user, select(article_alias))


def test_content_task_legacy_scoping_flag_never_uses_default_for_callers() -> None:
    from backend.app import config as cfg
    from backend.app.tenant import TenantContextError
    from backend.tasks.content_engine_tasks import _resolve_content_task_tenant

    cfg.reset_settings(
        env="development",
        jwt_secret=VALID_SECRET,
        tenant_mode=None,
        enable_tenant_scoping=True,
        default_tenant_id="system-tenant",
    )
    with pytest.raises(TenantContextError, match="caller content task"):
        _resolve_content_task_tenant(None)


def test_video_analysis_run_read_path_enforces_parent_tenant() -> None:
    from backend.app import config as cfg
    from backend.app.database import AsyncSessionLocal, Base, engine
    from backend.models.video_analysis import VideoAnalysisJob
    from backend.video_analysis import runs

    cfg.reset_settings(env="development", jwt_secret=VALID_SECRET, tenant_mode="multi")
    read_run = getattr(runs, "get_analysis_run", None)
    assert callable(read_run)

    async def scenario() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        job_id = "read-tenant-b-job"
        async with AsyncSessionLocal() as db:
            db.add(
                VideoAnalysisJob(
                    id=job_id,
                    source_url="https://example.test/video",
                    mode="deep",
                    tenant_id="tenant-b",
                )
            )
            await db.commit()

        lease = await runs.claim_analysis_job(job_id, "worker-b", tenant_id="tenant-b")
        assert lease is not None
        assert await read_run(lease.run_id, tenant_id="tenant-a") is None
        owned = await read_run(lease.run_id, tenant_id="tenant-b")
        assert owned is not None
        assert owned.job_id == job_id

    asyncio.run(scenario())


def test_video_analysis_idempotency_key_is_tenant_scoped(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from backend.app import config as cfg
    from backend.app.auth import create_access_token
    from backend.main import app

    cfg.reset_settings(
        env="development",
        jwt_secret=VALID_SECRET,
        tenant_mode="multi",
        enable_tenant_scoping=False,
        default_tenant_id="system-tenant",
    )
    import backend.tasks.video_analysis_tasks as tasks

    monkeypatch.setattr(tasks.analyze_video_job, "delay", lambda **kwargs: None)
    token_a = create_access_token("a@example.test", "editor", tenant_id="tenant-a")
    token_b = create_access_token("b@example.test", "editor", tenant_id="tenant-b")
    key = "same-key-" + os.urandom(8).hex()
    payload = {"url": "https://www.tiktok.com/@example/video/same-key"}

    with TestClient(app, raise_server_exceptions=False) as client:
        first = client.post(
            "/api/v1/video-analysis/jobs",
            headers={"Authorization": f"Bearer {token_a}", "Idempotency-Key": key},
            json=payload,
        )
        second = client.post(
            "/api/v1/video-analysis/jobs",
            headers={"Authorization": f"Bearer {token_b}", "Idempotency-Key": key},
            json=payload,
        )

    assert first.status_code == 202, first.text
    assert second.status_code == 202, second.text
    assert first.json()["id"] != second.json()["id"]


def test_video_analysis_job_and_timeline_reads_bind_parent_tenant() -> None:
    from fastapi.testclient import TestClient

    from backend.app import config as cfg
    from backend.app.auth import create_access_token
    from backend.app.database import AsyncSessionLocal, Base, engine
    from backend.main import app
    from backend.models.video_analysis import VideoAnalysisJob

    cfg.reset_settings(
        env="development",
        jwt_secret=VALID_SECRET,
        tenant_mode="multi",
        enable_tenant_scoping=False,
    )
    job_id = str(uuid4())

    async def seed() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as db:
            db.add(
                VideoAnalysisJob(
                    id=job_id,
                    source_url="https://example.test/tenant-b",
                    mode="deep",
                    status="completed",
                    tenant_id="tenant-b",
                    result={"timeline": [{"event": "tenant-b"}], "evidence": []},
                )
            )
            await db.commit()

    asyncio.run(seed())
    token_a = create_access_token("a@example.test", "viewer", tenant_id="tenant-a")
    token_b = create_access_token("b@example.test", "viewer", tenant_id="tenant-b")
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.get(f"/api/v1/video-analysis/jobs/{job_id}", headers=headers_a).status_code == 404
        assert client.get(f"/api/v1/video-analysis/jobs/{job_id}/timeline", headers=headers_a).status_code == 404
        assert client.get(f"/api/v1/video-analysis/jobs/{job_id}", headers=headers_b).status_code == 200
        timeline = client.get(f"/api/v1/video-analysis/jobs/{job_id}/timeline", headers=headers_b)

    assert timeline.status_code == 200
    assert timeline.json()["timeline"][0]["event"] == "tenant-b"


def test_ai_client_and_content_service_keep_tenant_budget_context(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.app import config as cfg
    from backend.app.ai import client as client_module
    from backend.app.ai.models import ChatMessage, MessageRole
    from backend import content_engine_service as service

    cfg.reset_settings(
        env="development",
        jwt_secret=VALID_SECRET,
        tenant_mode="multi",
        ai_daily_cap_usd=5.0,
        openai_api_key="test-openai-key",
    )
    guard_tenants: list[str | None] = []

    class FakeGuard:
        def __init__(self, tenant_id=None):
            guard_tenants.append(tenant_id)

        async def charge_async(self, **kwargs):
            return 0.01

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": "{}"}}], "usage": {}}

    monkeypatch.setattr(client_module, "AICostGuard", FakeGuard)
    monkeypatch.setattr(client_module.httpx, "post", lambda *args, **kwargs: FakeResponse())

    async def scenario() -> None:
        messages = [ChatMessage(role=MessageRole.USER, content="hello")]
        await client_module.AIClient().chat(messages, tenant_id="tenant-a")
        await client_module.AIClient().chat(messages, tenant_id="tenant-b")

    asyncio.run(scenario())
    assert guard_tenants == ["tenant-a", "tenant-b"]

    service_tenants: list[str | None] = []

    class FakeServiceClient:
        async def chat(self, **kwargs):
            service_tenants.append(kwargs.get("tenant_id"))
            return {
                "content": json.dumps(
                    {
                        "title": "title",
                        "meta_description": "description",
                        "slug": "title",
                        "sections": [],
                    }
                ),
                "usage": {},
            }

    monkeypatch.setattr(service, "AIClient", FakeServiceClient)
    monkeypatch.setattr(
        service,
        "get_active_prompt",
        lambda name, fallback: asyncio.sleep(0, result=fallback),
    )
    asyncio.run(
        service.generate_article_outline(
            "tenant keyword",
            "site_a",
            "en",
            tenant_id="tenant-a",
        )
    )
    assert service_tenants == ["tenant-a"]


def test_ai_cost_guard_requires_tenant_and_keeps_budget_keys_isolated() -> None:
    from backend.app import config as cfg
    from backend.app.ai.cost_guard import AICostGuard, _key
    from backend.app.tenant import TenantContextError

    cfg.reset_settings(
        env="development",
        jwt_secret=VALID_SECRET,
        tenant_mode="multi",
        ai_daily_cap_usd=5.0,
    )

    with pytest.raises(TenantContextError):
        AICostGuard()
    assert _key("tenant-a") != _key("tenant-b")


def test_content_api_persisted_error_is_stable_and_redacted() -> None:
    from backend.api.content_engine import sanitize_persisted_error

    raw = RuntimeError("redis://user:password@broker.example.test:6379/1 token=abc123")
    safe = sanitize_persisted_error(raw)
    assert safe == "dispatch_failed"
    assert len(safe) <= 64
    assert "password" not in safe
    assert "broker.example" not in safe
    assert "abc123" not in safe
    source = _read("backend/api/content_engine.py")
    assert "dispatch_failed={exc}" not in source


def test_launchers_are_loopback_file_secret_only_and_tunnel_docs_refuse_public_db() -> None:
    for relative in ("start_pilot.cmd", "start_uvicorn.ps1", "verify_pilot_live.ps1"):
        source = _read(relative)
        assert "0.0.0.0" not in source
        assert "JWT_SECRET_FILE" in source
    ngrok_docs = _read("docs/NGROK.md").lower()
    assert "data-bearing" in ngrok_docs
    assert "refus" in ngrok_docs
    assert "dev-secret-change-me" not in ngrok_docs

    bootstrap = _read("scripts/bootstrap_local_stack.ps1")
    assert "ProviderProbe" in bootstrap
    assert "if ($ProviderProbe)" in bootstrap
    assert "ConfirmLiveProvider" in bootstrap
    assert "confirm_live = $true" not in bootstrap.lower()


def test_docs_and_openapi_exporter_match_authenticated_keyword_policy() -> None:
    api_doc = _read("docs/API.md")
    for line in api_doc.splitlines():
        if "/content/keywords" in line:
            assert "| public |" not in line
    assert "TENANT_MODE" in api_doc
    assert "ENABLE_TENANT_SCOPING" in api_doc
    exporter = _read("scripts/export_openapi.py")
    assert "marked **public**" not in exporter
    assert "authenticated" in exporter.lower()
    readme = _read("README.md")
    assert "TENANT_MODE" in readme
    assert "ENABLE_TENANT_SCOPING" in readme


def test_idempotency_migration_replaces_global_unique_key() -> None:
    migrations = sorted((ROOT / "alembic/versions").glob("0018_*video_analysis*"))
    assert migrations
    source = migrations[0].read_text(encoding="utf-8")
    assert "tenant_id" in source
    assert "idempotency_key" in source
    assert "ix_video_analysis_jobs_idempotency_key" in source
    assert "drop_index" in source
    assert "create_index" in source


def test_celery_and_scheduler_entrypoints_use_startup_security_guard() -> None:
    celery = _read("backend/app/tasks/celery_app.py")
    scheduler = _read("scripts/pilot_scheduler.py")
    assert "validate_security_startup" in celery
    assert "validate_security_startup" in scheduler
