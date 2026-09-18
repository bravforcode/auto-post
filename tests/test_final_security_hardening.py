"""RED-first regressions for the final F-11/F-12 review blockers."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select


ROOT = Path(__file__).resolve().parents[1]
VALID_SECRET = "final-hardening-secret-" + "x" * 32
RAW_CREDENTIAL_ERROR = (
    "https://user:password@broker.example.test:6379/1 "
    "token=synthetic-secret-material"
)


def _source(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_video_api_error_response_is_stable_and_redacted() -> None:
    from backend.api.video_analysis import _job_out
    from backend.models.video_analysis import VideoAnalysisJob

    now = datetime.now(UTC)
    job = VideoAnalysisJob(
        id=str(uuid4()),
        source_url="https://example.test/video",
        mode="deep",
        status="failed",
        allow_cloud_media=False,
        save_media=False,
        attempt_count=0,
        cleanup_status="not_started",
        human_review_status="not_required",
        analysis_review_status="not_required",
        error_message=RAW_CREDENTIAL_ERROR,
        created_at=now,
        updated_at=now,
    )
    payload = _job_out(job, role="viewer").model_dump()

    assert payload["error_message"] == "analysis_failed"
    encoded = json.dumps(payload, default=str)
    assert "password" not in encoded
    assert "synthetic-secret-material" not in encoded


def test_video_run_failure_persists_stable_redacted_values() -> None:
    from backend.app import config as cfg
    from backend.app.database import AsyncSessionLocal, Base, engine
    from backend.models.video_analysis import VideoAnalysisJob
    from backend.models.video_analysis_run import VideoAnalysisRun
    from backend.video_analysis.runs import claim_analysis_job, fail_analysis_run

    cfg.reset_settings(
        env="development",
        jwt_secret=VALID_SECRET,
        tenant_mode="multi",
    )
    job_id = f"hardening-job-{uuid4()}"

    async def scenario() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as db:
            db.add(
                VideoAnalysisJob(
                    id=job_id,
                    source_url="https://example.test/video",
                    mode="deep",
                    tenant_id="tenant-a",
                )
            )
            await db.commit()

        lease = await claim_analysis_job(job_id, "worker-a", tenant_id="tenant-a")
        assert lease is not None
        await fail_analysis_run(
            lease.run_id,
            RAW_CREDENTIAL_ERROR,
            lease_token=lease.lease_token,
            tenant_id="tenant-a",
        )

        async with AsyncSessionLocal() as db:
            job = (
                await db.execute(
                    select(VideoAnalysisJob).where(VideoAnalysisJob.id == job_id)
                )
            ).scalar_one()
            run = (
                await db.execute(
                    select(VideoAnalysisRun).where(VideoAnalysisRun.run_id == lease.run_id)
                )
            ).scalar_one()
        assert job.error_message == "analysis_failed"
        assert run.telemetry == {"error": "analysis_failed"}
        assert "password" not in json.dumps(run.telemetry)

    asyncio.run(scenario())


def test_pilot_cleanup_has_no_raw_exception_persistence_or_alert() -> None:
    source = _source("backend/app/tasks/pilot_cleanup.py")
    assert "record.error_message = str(exc)" not in source
    assert "sanitize_persisted_error" in source
    assert "redact_exception_detail" in source


def test_pilot_scheduler_redacts_alerts_and_passes_system_tenant() -> None:
    source = _source("scripts/pilot_scheduler.py")
    assert "redact_exception_detail" in source
    assert "f\"error={exc}\"" not in source
    assert "run(args, tenant_id)" in source
    assert "publish_sync(reel_ids, tenant_id)" in source


def test_local_pilot_cleanup_cli_redacts_exception_output() -> None:
    source = _source("scripts/local_pilot.py")
    assert "redact_exception_detail" in source
    assert "print(str(exc)" not in source


def test_youtube_pipeline_does_not_print_raw_provider_exceptions() -> None:
    source = _source("automation/youtube_pipeline.py")
    assert "_safe_cli_error" in source
    assert "error: {exc}" not in source
    assert "failed ({exc})" not in source


def test_youtube_pipeline_direct_queue_requires_tenant_and_isolates_same_clip(
    tmp_path: Path,
) -> None:
    from automation import youtube_pipeline
    from backend.app import config as cfg
    from backend.app.database import AsyncSessionLocal, Base, engine
    from backend.models.social import ReelQueueItem

    cfg.reset_settings(
        env="development",
        jwt_secret=VALID_SECRET,
        tenant_mode="multi",
        default_tenant_id="system-tenant",
    )
    clip = tmp_path / "same-clip.mp4"
    clip.write_bytes(b"clip")

    async def scenario() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        with pytest.raises((SystemExit, RuntimeError), match="tenant"):
            await youtube_pipeline.enqueue([clip], auto_approve=False)
        ids_a = await youtube_pipeline.enqueue(
            [clip], auto_approve=False, tenant_id="tenant-a"
        )
        ids_b = await youtube_pipeline.enqueue(
            [clip], auto_approve=False, tenant_id="tenant-b"
        )
        assert ids_a and ids_b and ids_a != ids_b
        async with AsyncSessionLocal() as db:
            rows = (
                await db.execute(
                    select(ReelQueueItem).where(ReelQueueItem.clip_path == str(clip))
                )
            ).scalars().all()
        assert {row.tenant_id for row in rows} >= {"tenant-a", "tenant-b"}

    asyncio.run(scenario())


def test_youtube_pipeline_requires_tenant_and_propagates_it_to_tasks() -> None:
    from automation import youtube_pipeline

    source = _source("automation/youtube_pipeline.py")
    assert "def _resolve_pipeline_tenant" in source
    assert "--tenant-id" in source
    assert "--system-maintenance" in source
    assert '"tenant_id": tenant_id' in source

    from backend.app import config as cfg

    cfg.reset_settings(
        env="development",
        jwt_secret=VALID_SECRET,
        tenant_mode="multi",
        default_tenant_id="",
    )
    with pytest.raises((SystemExit, RuntimeError), match="tenant"):
        youtube_pipeline._resolve_pipeline_tenant(None, False)


def test_local_launchers_never_select_shared_postgres() -> None:
    for relative in (
        "start_pilot.cmd",
        "start_uvicorn.ps1",
        "verify_pilot_live.ps1",
        "scripts/run_uvicorn_pg.cmd",
    ):
        source = _source(relative).lower()
        assert "postgresql+asyncpg://auto_post:auto_post@localhost" not in source
    legacy = _source("scripts/run_uvicorn_pg.cmd").lower()
    assert "refused" in legacy
    assert "local_pilot.py" in _source("start_pilot.cmd") or "sqlite+aiosqlite" in _source("start_pilot.cmd").lower()


@pytest.mark.parametrize(
    ("environment", "database_url", "should_start"),
    (("development", "", False), ("staging", "sqlite+aiosqlite:///unsafe.db", False), ("production", "", False)),
)
def test_database_startup_mode_is_fail_closed(
    environment: str,
    database_url: str,
    should_start: bool,
    tmp_path: Path,
) -> None:
    env = os.environ.copy()
    env.update(
        {
            "PYTHONPATH": str(ROOT),
            "ENV": environment,
            "DATABASE_URL": database_url,
            "DATABASE_URL_FILE": str(tmp_path / "missing-dsn"),
        }
    )
    result = subprocess.run(
        [sys.executable, "-c", "import backend.app.database"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode == 0) is should_start, result.stderr
    if not should_start:
        assert "database_url" in f"{result.stdout}\n{result.stderr}".lower()


def test_video_analysis_dependencies_have_safe_cryptography_floor() -> None:
    source = _source("requirements-video-analysis.txt")
    assert re.search(r"(?m)^cryptography\s*>=\s*49(?:\.\d+)?", source)
    assert "cryptography==48.0.1" not in source


def test_audit_builder_bounds_redacts_and_attributes_notes() -> None:
    from backend.app.audit import build_audit_log

    audit = build_audit_log(
        tenant_id="tenant-a",
        entity_type="article",
        entity_id="article-a",
        action="reject",
        from_status="review",
        to_status="failed",
        actor_email="a@example.test",
        review_notes=RAW_CREDENTIAL_ERROR + " " * 5000,
    )
    assert audit.tenant_id == "tenant-a"
    assert len(audit.review_notes or "") <= 400
    assert "password" not in (audit.review_notes or "")
    assert "synthetic-secret-material" not in (audit.review_notes or "")


def test_audit_redaction_handles_json_style_credentials() -> None:
    from backend.content_engine_service import sanitize_audit_note

    note = sanitize_audit_note(
        '{"password":"s3cr3t", "api_key":"tiny-key"}'
    )
    assert note is not None
    assert "s3cr3t" not in note
    assert "tiny-key" not in note


def test_audit_rows_keep_two_tenant_attribution() -> None:
    from backend.app.audit import build_audit_log
    from backend.app.database import AsyncSessionLocal, Base, engine
    from backend.models.social import ApprovalAuditLog

    async def scenario() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as db:
            db.add_all(
                [
                    build_audit_log(
                        tenant_id="tenant-a",
                        entity_type="article",
                        entity_id="article-a",
                        action="schedule",
                        from_status="approved",
                        to_status="scheduled",
                        actor_email="a@example.test",
                        review_notes="tenant-a",
                    ),
                    build_audit_log(
                        tenant_id="tenant-b",
                        entity_type="article",
                        entity_id="article-b",
                        action="schedule",
                        from_status="approved",
                        to_status="scheduled",
                        actor_email="b@example.test",
                        review_notes="tenant-b",
                    ),
                ]
            )
            await db.commit()
            rows = (
                await db.execute(
                    select(ApprovalAuditLog).where(
                        ApprovalAuditLog.tenant_id == "tenant-a",
                        ApprovalAuditLog.entity_id == "article-a",
                    )
                )
            ).scalars().all()
        assert len(rows) == 1
        assert rows[0].entity_id == "article-a"

    asyncio.run(scenario())


def test_audit_writers_use_the_central_boundary() -> None:
    for relative in (
        "backend/api/content_engine.py",
        "backend/api/social.py",
        "backend/api/video_analysis.py",
        "backend/tasks/content_engine_tasks.py",
        "backend/tasks/publish_reconciliation.py",
        "backend/app/tasks/pilot_cleanup.py",
    ):
        source = _source(relative)
        assert "write_audit_log" in source, relative
        assert "tenant_id" in source, relative


def test_invalid_jwt_http_detail_is_generic() -> None:
    from backend.app import config as cfg
    from backend.app.auth import decode_token

    cfg.reset_settings(env="development", jwt_secret=VALID_SECRET, tenant_mode="single")
    with pytest.raises(HTTPException) as caught:
        decode_token("not-a-jwt")
    assert caught.value.detail == "invalid token"


def test_revoke_invalid_jwt_does_not_echo_pyjwt_exception() -> None:
    source = _source("backend/main.py")
    assert "detail=f\"invalid token: {last_exc}\"" not in source
    assert 'detail="invalid token"' in source


def test_auth_redis_diagnostics_are_redacted() -> None:
    source = _source("backend/app/auth.py")
    assert 'logger.warning("revoke_jti redis unavailable, using memory: %s", exc)' not in source
    assert 'logger.warning("is_revoked redis unavailable: %s", exc)' not in source
    assert "redact_exception_detail" in source


def test_worker_and_publish_tasks_never_format_raw_exception_text() -> None:
    worker_source = _source("backend/video_analysis/worker_client.py")
    task_source = _source("backend/tasks/content_engine_tasks.py")
    assert "WorkerUnavailable(str(exc))" not in worker_source
    assert "message = str(exc)" not in task_source
    assert "keyword_id, redis_err)" not in task_source
    assert '"Duplicate check failed (non-fatal): %s", dup_err' not in task_source


def test_notification_alert_boundary_redacts_body_and_delivery_errors() -> None:
    source = _source("backend/app/notifications.py")
    assert "logger.exception" not in source
    assert "sanitize_audit_note" in source
    assert "redact_exception_detail" in source


def test_youtube_publish_sync_passes_tenant_to_task(monkeypatch: pytest.MonkeyPatch) -> None:
    from automation import youtube_pipeline
    from backend.app import config as cfg
    from backend.tasks import content_engine_tasks
    from unittest.mock import MagicMock

    cfg.reset_settings(
        env="development",
        jwt_secret=VALID_SECRET,
        tenant_mode="multi",
        default_tenant_id="system-tenant",
    )
    result = MagicMock()
    result.successful.return_value = True
    result.result = {"status": "failed", "error": "publish_failed"}
    task = MagicMock()
    task.apply.return_value = result
    monkeypatch.setattr(content_engine_tasks, "publish_reel_task", task)

    youtube_pipeline.publish_sync(["reel-a"], tenant_id="tenant-a")

    assert task.apply.call_args.kwargs["kwargs"]["tenant_id"] == "tenant-a"


def test_database_startup_rejects_empty_dsn_file(tmp_path: Path) -> None:
    from backend.app.database import validate_database_startup

    dsn_file = tmp_path / "database-url"
    dsn_file.write_text("", encoding="utf-8")
    with pytest.raises(RuntimeError, match="empty"):
        validate_database_startup(
            environment="production",
            database_url="",
            database_url_file=str(dsn_file),
        )


def test_docs_describe_safe_windows_launchers_and_explicit_production_mode() -> None:
    local_docs = _source("docs/LOCAL_PILOT.md")
    deploy_docs = _source("docs/DEPLOY.md")
    assert "start_pilot.cmd" in local_docs
    assert "run_uvicorn_pg.cmd" in local_docs
    assert "-TenantMode single" in deploy_docs


def test_managed_task_logs_safe_detail_without_traceback_or_secret(caplog: pytest.LogCaptureFixture) -> None:
    from backend.app.tasks.base import execute_managed_async_task

    secret = "task-boundary-secret-material-0123456789"

    async def fail() -> None:
        raise RuntimeError(f"password={secret}")

    with caplog.at_level(logging.ERROR, logger="backend.app.tasks.base"):
        with pytest.raises(RuntimeError):
            execute_managed_async_task("boundary-test", coroutine_factory=fail)
    assert secret not in caplog.text, "managed task log leaked exception material"
    assert "Traceback" not in caplog.text
    assert "operation_failed" in caplog.text


def test_managed_task_boundary_does_not_rethrow_secret_bearing_exception() -> None:
    from backend.app.tasks.base import execute_managed_async_task

    secret = "boundary-result-secret-material-0123456789"

    async def fail() -> None:
        raise RuntimeError(f"provider token={secret}")

    with pytest.raises(RuntimeError) as caught:
        execute_managed_async_task("boundary-result-test", coroutine_factory=fail)
    assert str(caught.value) == "operation_failed"
    assert secret not in str(caught.value)
    assert caught.value.__cause__ is None


@pytest.mark.parametrize(
    ("module_name", "task_name", "kwargs"),
    (
        (
            "backend.tasks.content_engine_tasks",
            "seed_keywords_task",
            {"site": "site_a", "tenant_id": "tenant-a"},
        ),
        (
            "backend.app.tasks.pilot_cleanup",
            "cleanup_expired_pilot_uploads_task",
            {"tenant_id": "tenant-a"},
        ),
        (
            "backend.tasks.publish_reconciliation",
            "reconcile_stale_publish_attempts_task",
            {"tenant_id": "tenant-a"},
        ),
        (
            "backend.tasks.video_analysis_tasks",
            "alert_stale_cleanup",
            {},
        ),
    ),
)
def test_unbound_celery_task_boundaries_raise_only_safe_categories(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    task_name: str,
    kwargs: dict[str, str],
) -> None:
    import importlib

    from backend.app import config as cfg

    cfg.reset_settings(
        env="development",
        jwt_secret=VALID_SECRET,
        tenant_mode="multi",
        default_tenant_id="system-tenant",
    )
    module = importlib.import_module(module_name)
    secret = "unbound-task-secret-material-0123456789"

    def fail_managed(**_kwargs):
        raise RuntimeError(f"password={secret}")

    monkeypatch.setattr(module, "execute_managed_async_task", fail_managed)
    with pytest.raises(RuntimeError) as caught:
        getattr(module, task_name).run(**kwargs)
    assert secret not in str(caught.value)
    assert str(caught.value) in {
        "operation_failed",
        "generation_failed",
        "cleanup_failed",
        "analysis_failed",
    }


def test_video_analysis_task_boundary_does_not_return_raw_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.app import config as cfg
    from backend.tasks import video_analysis_tasks

    cfg.reset_settings(
        env="development",
        jwt_secret=VALID_SECRET,
        tenant_mode="multi",
        default_tenant_id="system-tenant",
    )
    secret = "video-boundary-secret-material-0123456789"

    def fail_managed(**_kwargs):
        raise RuntimeError(f"authorization={secret}")

    monkeypatch.setattr(video_analysis_tasks, "execute_managed_async_task", fail_managed)
    with pytest.raises(RuntimeError) as caught:
        video_analysis_tasks.analyze_video_job.run("job-id", tenant_id="tenant-a")
    assert secret not in str(caught.value)
    assert str(caught.value) == "analysis_failed"


def test_audit_retention_task_boundary_does_not_return_raw_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.app import config as cfg
    from backend.app.tasks import audit_retention
    from backend.app.tasks import base as task_base

    cfg.reset_settings(env="development", jwt_secret=VALID_SECRET, tenant_mode="single")
    secret = "retention-boundary-secret-material-0123456789"

    def fail_managed(**_kwargs):
        raise RuntimeError(f"dsn={secret}")

    monkeypatch.setattr(task_base, "execute_managed_async_task", fail_managed)
    with pytest.raises(RuntimeError) as caught:
        audit_retention.purge_audit_log.run(90)
    assert secret not in str(caught.value)
    assert str(caught.value) == "operation_failed"


def test_publish_attempt_boundary_persists_only_stable_error_category() -> None:
    from backend.app.database import AsyncSessionLocal, Base, engine
    from backend.models.publish_attempt import PublishAttempt
    from backend.services.publish_attempts import finish_publish_attempt

    secret = "publish-boundary-secret-material-0123456789"
    attempt_id = str(uuid4())

    async def scenario() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as db:
            db.add(
                PublishAttempt(
                    id=attempt_id,
                    entity_type="reel",
                    entity_id=str(uuid4()),
                    provider="youtube",
                    idempotency_key=f"reel:{attempt_id}:youtube",
                    status="running",
                )
            )
            await db.commit()
            await finish_publish_attempt(
                attempt_id,
                status="failed",
                db=db,
                error_code="PROVIDER_EXCEPTION",
                error_message=secret,
            )
            row = (await db.get(PublishAttempt, attempt_id))
        assert row is not None
        assert row.error_message == "provider_rejected"
        assert secret not in (row.error_message or "")

    asyncio.run(scenario())


def test_publish_attempt_response_metadata_is_allowlisted_and_redacted() -> None:
    from backend.app.database import AsyncSessionLocal, Base, engine
    from backend.models.publish_attempt import PublishAttempt
    from backend.services.publish_attempts import finish_publish_attempt

    secret = "response-metadata-secret-material-0123456789"
    attempt_id = str(uuid4())

    async def scenario() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as db:
            db.add(
                PublishAttempt(
                    id=attempt_id,
                    entity_type="reel",
                    entity_id=str(uuid4()),
                    provider="youtube",
                    idempotency_key=f"reel:{attempt_id}:youtube",
                    status="running",
                )
            )
            await db.commit()
            await finish_publish_attempt(
                attempt_id,
                status="succeeded",
                db=db,
                response_metadata={
                    "ok": True,
                    "external_id": "safe-receipt",
                    "provider_response": {"access_token": secret},
                    "raw_body": secret,
                },
            )
            row = await db.get(PublishAttempt, attempt_id)
        assert row is not None
        assert row.response_metadata == {"ok": True, "external_id": "safe-receipt"}
        assert secret not in json.dumps(row.response_metadata, default=str)

    asyncio.run(scenario())


def test_publish_attempt_response_metadata_rejects_untrusted_allowlisted_values() -> None:
    from backend.app.database import AsyncSessionLocal, Base, engine
    from backend.models.publish_attempt import PublishAttempt
    from backend.services.publish_attempts import finish_publish_attempt

    secret = "metadata-value-secret-material-0123456789"
    attempt_id = str(uuid4())

    async def scenario() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as db:
            db.add(
                PublishAttempt(
                    id=attempt_id,
                    entity_type="reel",
                    entity_id=str(uuid4()),
                    provider="youtube",
                    idempotency_key=f"reel:{attempt_id}:youtube",
                    status="running",
                )
            )
            await db.commit()
            await finish_publish_attempt(
                attempt_id,
                status="failed",
                db=db,
                response_metadata={
                    "status": f"token={secret}",
                    "provider": secret,
                    "external_id": "safe-receipt",
                },
            )
            row = await db.get(PublishAttempt, attempt_id)
        assert row is not None
        assert row.response_metadata == {"external_id": "safe-receipt"}
        assert secret not in json.dumps(row.response_metadata, default=str)

    asyncio.run(scenario())


def test_social_api_error_serialization_is_stable_and_redacted() -> None:
    from backend.api.social import _social_out
    from backend.models.social import SocialPost

    secret = "social-api-secret-material-0123456789"
    row = SocialPost(
        id=str(uuid4()),
        site="site_a",
        channel="facebook",
        body="body",
        status="failed",
        error_message=secret,
        created_at=datetime.now(UTC),
    )
    output = asyncio.run(_social_out(None, row)).model_dump()

    assert output["error_message"] == "operation_failed"
    assert secret not in json.dumps(output, default=str)


def test_publish_retry_receives_sanitized_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.app import config as cfg
    from backend.tasks import content_engine_tasks

    cfg.reset_settings(
        env="development",
        jwt_secret=VALID_SECRET,
        tenant_mode="multi",
        default_tenant_id="system-tenant",
    )
    secret = "retry-boundary-secret-material-0123456789"
    captured: dict[str, object] = {}

    def fail_managed(**_kwargs):
        raise RuntimeError(f"authorization={secret}")

    def fake_retry(**kwargs):
        captured.update(kwargs)
        raise RuntimeError("retry sentinel")

    monkeypatch.setattr(content_engine_tasks, "execute_managed_async_task", fail_managed)
    monkeypatch.setattr(content_engine_tasks.publish_social_task, "retry", fake_retry)
    with pytest.raises(RuntimeError, match="retry sentinel"):
        content_engine_tasks.publish_social_task.run("post-id", tenant_id="tenant-a")

    retry_error = captured["exc"]
    assert isinstance(retry_error, RuntimeError)
    assert str(retry_error) == "publish_failed"
    assert secret not in str(retry_error)
    source = _source("backend/tasks/content_engine_tasks.py")
    assert "raise self.retry(\n            exc=exc," not in source


def test_youtube_publish_sync_missing_tenant_does_no_work(monkeypatch: pytest.MonkeyPatch) -> None:
    from automation import youtube_pipeline
    from backend.app import config as cfg
    from backend.tasks import content_engine_tasks

    cfg.reset_settings(
        env="development",
        jwt_secret=VALID_SECRET,
        tenant_mode="multi",
        default_tenant_id="system-tenant",
    )
    calls: list[dict] = []
    monkeypatch.setattr(
        content_engine_tasks.publish_reel_task,
        "apply",
        lambda **kwargs: calls.append(kwargs),
    )

    with pytest.raises((SystemExit, RuntimeError), match="tenant"):
        youtube_pipeline.publish_sync(["reel-id"], tenant_id=None)
    assert calls == []


def test_youtube_publish_sync_serializes_successful_provider_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import MagicMock

    from automation import youtube_pipeline
    from backend.app import config as cfg
    from backend.tasks import content_engine_tasks

    cfg.reset_settings(
        env="development",
        jwt_secret=VALID_SECRET,
        tenant_mode="multi",
        default_tenant_id="system-tenant",
    )
    secret = "youtube-provider-secret-material-0123456789"
    result = MagicMock()
    result.successful.return_value = True
    result.result = {
        "status": "published",
        "youtube": {"video_id": "video-safe", "raw": secret},
        "provider_response": {"access_token": secret},
    }
    task = MagicMock()
    task.apply.return_value = result
    monkeypatch.setattr(content_engine_tasks, "publish_reel_task", task)

    outcomes = youtube_pipeline.publish_sync(["reel-a"], tenant_id="tenant-a")
    output = outcomes[0][1]
    assert output["status"] == "published"
    assert output["youtube"] == {"video_id": "video-safe"}
    assert "provider_response" not in output
    assert secret not in json.dumps(output, default=str)


def test_pilot_scheduler_passes_resolved_tenant_to_cleanup(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from scripts import pilot_scheduler
    from backend.app import auth, config as cfg
    from backend.app import notifications
    from backend.app import pilot as pilot_module
    from backend.app.tasks import pilot_cleanup
    from automation import youtube_pipeline

    cfg.reset_settings(
        env="development",
        jwt_secret=VALID_SECRET,
        tenant_mode="multi",
        default_tenant_id="system-tenant",
        pilot_mode=True,
        pilot_test_asset_dir=str(tmp_path),
    )
    monkeypatch.setenv("YOUTUBE_PIPELINE_CONFIRM_LIVE", "1")
    monkeypatch.setattr(auth, "validate_security_startup", lambda _settings: None)
    monkeypatch.setattr(pilot_module, "validate_pilot_configuration", lambda: tmp_path)
    monkeypatch.setattr(youtube_pipeline, "_resolve_pipeline_tenant", lambda *_args: "system-tenant")
    async def fake_run(*_args):
        return []

    monkeypatch.setattr(youtube_pipeline, "run", fake_run)
    monkeypatch.setattr(youtube_pipeline, "publish_sync", lambda *_args: [])
    cleanup_calls: list[dict] = []

    async def fake_cleanup(**kwargs):
        cleanup_calls.append(kwargs)
        return 0

    monkeypatch.setattr(pilot_cleanup, "cleanup_expired_pilot_uploads", fake_cleanup)
    monkeypatch.setattr(notifications, "send_alert", lambda *_args, **_kwargs: None)

    assert pilot_scheduler.run_once() == 0
    assert cleanup_calls == [{"tenant_id": "system-tenant"}]


def test_youtube_pipeline_rejects_mismatched_pilot_tenant_join(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from automation import youtube_pipeline
    from backend.app import config as cfg
    from backend.app.database import AsyncSessionLocal, Base, engine
    from backend.models.social import PilotUpload, ReelQueueItem

    cfg.reset_settings(
        env="development",
        jwt_secret=VALID_SECRET,
        tenant_mode="multi",
        default_tenant_id="system-tenant",
        pilot_mode=True,
        pilot_test_asset_dir=str(tmp_path),
    )
    reel_a = str(uuid4())
    reel_b = str(uuid4())
    now = datetime.now(UTC)

    async def scenario() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as db:
            db.add_all(
                [
                    ReelQueueItem(
                        id=reel_a,
                        tenant_id="tenant-a",
                        clip_path=str(tmp_path / "a.mp4"),
                        caption="a",
                        status="ready",
                    ),
                    ReelQueueItem(
                        id=reel_b,
                        tenant_id="tenant-b",
                        clip_path=str(tmp_path / "b.mp4"),
                        caption="b",
                        status="ready",
                    ),
                    PilotUpload(
                        id=str(uuid4()),
                        reel_id=reel_a,
                        tenant_id="tenant-b",
                        source_asset=str(tmp_path / "pilot-a.mp4"),
                        asset_sha256="a" * 64,
                        upload_day=now.date(),
                        title="a",
                        metadata_marker="m",
                        status="approved",
                        expires_at=now,
                    ),
                    PilotUpload(
                        id=str(uuid4()),
                        reel_id=reel_b,
                        tenant_id="tenant-b",
                        source_asset=str(tmp_path / "pilot-b.mp4"),
                        asset_sha256="b" * 64,
                        upload_day=now.date(),
                        title="b",
                        metadata_marker="m",
                        status="approved",
                        expires_at=now,
                    ),
                ]
            )
            await db.commit()

        args = SimpleNamespace(
            auto_fetch=False,
            fetch_topics="",
            enqueue=False,
            auto_approve=False,
        )
        assert await youtube_pipeline.run(args, tenant_id="tenant-a") == []

    asyncio.run(scenario())


def test_database_url_file_is_validated_before_url_precedence(tmp_path: Path) -> None:
    from backend.app.database import validate_database_startup

    dsn_file = tmp_path / "database-url"
    dsn_file.write_text("not-a-dsn", encoding="utf-8")
    with pytest.raises(RuntimeError, match="PostgreSQL|DSN"):
        validate_database_startup(
            environment="production",
            database_url="postgresql+asyncpg://user:password@localhost/auto_post",
            database_url_file=str(dsn_file),
        )


def test_database_url_file_with_invalid_encoding_fails_closed(tmp_path: Path) -> None:
    from backend.app.database import validate_database_startup

    dsn_file = tmp_path / "database-url"
    dsn_file.write_bytes(b"\xff\xfe")
    with pytest.raises(RuntimeError, match="DATABASE_URL_FILE"):
        validate_database_startup(
            environment="production",
            database_url="postgresql+asyncpg://user:password@localhost/auto_post",
            database_url_file=str(dsn_file),
        )


def test_video_analysis_api_mutators_and_worker_use_central_audit_boundary() -> None:
    api_source = _source("backend/api/video_analysis.py")
    run_source = _source("backend/video_analysis/runs.py")
    assert api_source.count("write_audit_log(") >= 3
    assert 'action="create"' in api_source
    assert 'action="retry"' in api_source
    assert "write_audit_log(" in run_source


def test_start_pilot_does_not_kill_arbitrary_port_processes() -> None:
    source = _source("start_pilot.cmd").lower()
    assert "taskkill" not in source
    assert "findstr \":8001 \"" not in source
    assert "get-nettcpconnection" in source
    assert "127.0.0.1" in source


def test_pilot_cleanup_scopes_expired_records_to_requested_tenant(tmp_path: Path) -> None:
    from backend.app import config as cfg
    from backend.app.database import AsyncSessionLocal, Base, engine
    from backend.app.tasks.pilot_cleanup import cleanup_expired_pilot_uploads
    from backend.models.social import PilotUpload

    cfg.reset_settings(
        env="development",
        jwt_secret=VALID_SECRET,
        tenant_mode="multi",
        default_tenant_id="system-tenant",
        pilot_mode=True,
        pilot_test_asset_dir=str(tmp_path),
    )
    asset_a = tmp_path / "a.mp4"
    asset_b = tmp_path / "b.mp4"
    asset_a.write_bytes(b"a")
    asset_b.write_bytes(b"b")
    now = datetime.now(UTC)
    ids = {"a": str(uuid4()), "b": str(uuid4())}

    async def scenario() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as db:
            db.add_all(
                [
                    PilotUpload(
                        id=ids["a"], reel_id=str(uuid4()), tenant_id="tenant-a",
                        source_asset=str(asset_a), asset_sha256="a" * 64,
                        upload_day=now.date(), title="a", metadata_marker="m",
                        status="created", expires_at=now,
                    ),
                    PilotUpload(
                        id=ids["b"], reel_id=str(uuid4()), tenant_id="tenant-b",
                        source_asset=str(asset_b), asset_sha256="b" * 64,
                        upload_day=now.date(), title="b", metadata_marker="m",
                        status="created", expires_at=now,
                    ),
                ]
            )
            await db.commit()

        assert await cleanup_expired_pilot_uploads(now=now, tenant_id="tenant-a") == 1
        async with AsyncSessionLocal() as db:
            remaining = (await db.execute(select(PilotUpload))).scalars().all()
        assert {row.tenant_id for row in remaining} == {"tenant-b"}

    asyncio.run(scenario())


def test_publish_reconciliation_scopes_attempts_and_entities_to_tenant() -> None:
    from backend.app import config as cfg
    from backend.app.database import AsyncSessionLocal, Base, engine
    from backend.models.publish_attempt import PublishAttempt
    from backend.models.social import SocialPost
    from backend.tasks.publish_reconciliation import reconcile_stale_publish_attempts

    cfg.reset_settings(
        env="development",
        jwt_secret=VALID_SECRET,
        tenant_mode="multi",
        default_tenant_id="system-tenant",
    )
    now = datetime.now(UTC)
    post_ids = {tenant: str(uuid4()) for tenant in ("tenant-a", "tenant-b")}
    attempt_ids = {tenant: str(uuid4()) for tenant in ("tenant-a", "tenant-b")}

    async def scenario() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as db:
            for tenant in ("tenant-a", "tenant-b"):
                db.add(
                    SocialPost(
                        id=post_ids[tenant], site="site_a", channel="facebook",
                        body=tenant, status="publishing", tenant_id=tenant,
                    )
                )
                db.add(
                    PublishAttempt(
                        id=attempt_ids[tenant], entity_type="social_post",
                        entity_id=post_ids[tenant], provider="facebook",
                        idempotency_key=f"social_post:{post_ids[tenant]}:facebook",
                        status="running", lease_expires_at=now,
                    )
                )
            await db.commit()

        assert await reconcile_stale_publish_attempts(now=now, tenant_id="tenant-a") == 1
        async with AsyncSessionLocal() as db:
            attempts = (await db.execute(select(PublishAttempt))).scalars().all()
            posts = (await db.execute(select(SocialPost))).scalars().all()
        by_tenant = {row.tenant_id: row for row in posts}
        assert by_tenant["tenant-a"].status == "failed"
        assert by_tenant["tenant-b"].status == "publishing"
        assert {row.status for row in attempts if row.entity_id == post_ids["tenant-b"]} == {"running"}

    asyncio.run(scenario())


def test_pilot_record_lookup_requires_matching_tenant() -> None:
    from backend.app import config as cfg
    from backend.app.database import AsyncSessionLocal, Base, engine
    from backend.app.pilot import get_pilot_record
    from backend.models.social import PilotUpload

    cfg.reset_settings(
        env="development",
        jwt_secret=VALID_SECRET,
        tenant_mode="multi",
        default_tenant_id="system-tenant",
    )
    reel_id = str(uuid4())

    async def scenario() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as db:
            db.add(
                PilotUpload(
                    id=str(uuid4()), reel_id=reel_id, tenant_id="tenant-b",
                    source_asset=f"/tmp/{uuid4()}.mp4", asset_sha256="c" * 64,
                    upload_day=datetime.now(UTC).date(), title="b", metadata_marker="m",
                    status="approved", expires_at=datetime.now(UTC),
                )
            )
            await db.commit()
            assert await get_pilot_record(db, reel_id, tenant_id="tenant-a") is None
            assert (await get_pilot_record(db, reel_id, tenant_id="tenant-b")) is not None

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "dsn",
    (
        "postgresql+asyncpg://",
        "postgresql+asyncpg:///missing-host",
        "postgresql+asyncpg://host/",
        "postgresql://user:pass@host/db",
    ),
)
def test_database_startup_rejects_malformed_or_unsupported_dsn(dsn: str) -> None:
    from backend.app.database import validate_database_startup

    with pytest.raises(RuntimeError, match="PostgreSQL|DSN"):
        validate_database_startup(
            environment="production",
            database_url=dsn,
            database_url_file="",
        )


def test_auth_role_diagnostics_are_constant_generic_responses() -> None:
    from backend.app import config as cfg
    from backend.app.auth import Principal, require_role

    cfg.reset_settings(env="development", jwt_secret=VALID_SECRET, tenant_mode="single")

    async def scenario() -> None:
        guard = require_role("approver")
        with pytest.raises(HTTPException) as caught:
            await guard(Principal("viewer@example.test", "viewer"))
        assert caught.value.detail == "forbidden"

    asyncio.run(scenario())


def test_content_keyword_and_article_mutations_write_audits() -> None:
    source = _source("backend/api/content_engine.py")
    assert "write_audit_log" in _source("backend/app/audit.py")
    assert "action=\"create\"" in source
    assert "action=\"update\"" in source
    assert source.count("await _audit(") >= 10
