from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest


def _job_with_sensitive_result():
    from backend.video_analysis.schemas import normalize_worker_result

    result = normalize_worker_result(
        {
            "status": "partial",
            "source": {"url": "https://example.com/video", "retrieval_status": "retrieved"},
            "evidence": [{"id": "e1", "kind": "transcript", "text": "private speech", "verification": "observed"}],
            "transcript": {
                "status": "available",
                "text": "private speech",
                "segments": [{"start": 0, "end": 1, "text": "private speech", "speaker": "Alice", "evidence_ids": ["e1"]}],
                "coverage": {"complete": False},
            },
            "visual_analysis": {"status": "not_found", "frames": []},
            "analysis": {"summary": "safe summary", "evidence_refs": ["e1"]},
        },
        job_id="security-job",
        source_url="https://example.com/video",
        mode="deep",
        allow_cloud_media=False,
        save_media=False,
    )
    return SimpleNamespace(
        id="security-job",
        idempotency_key=None,
        source_url="https://example.com/video",
        mode="deep",
        status="partial",
        allow_cloud_media=False,
        save_media=False,
        options={"transcribe": True, "analyze_visuals": False},
        result=result,
        error_message=None,
        worker_id=None,
        attempt_count=1,
        cost_usd=0,
        cleanup_status="not_applicable",
        human_review_status="not_required",
        analysis_review_status="not_required",
        analysis_reviewed_by=None,
        analysis_reviewed_at=None,
        analysis_result_hash=None,
        created_by=None,
        created_at=datetime.now(UTC),
        started_at=None,
        completed_at=None,
        updated_at=datetime.now(UTC),
    )


def test_viewer_job_output_redacts_transcript_and_evidence_text() -> None:
    from backend.api.video_analysis import _job_out

    output = _job_out(_job_with_sensitive_result(), role="viewer")
    result = output.result or {}
    assert result["transcript"]["text"] == "[redacted for viewer]"
    assert result["transcript"]["segments"][0]["text"] == "[redacted for viewer]"
    assert result["transcript"]["segments"][0]["speaker"] is None
    assert result["evidence"][0]["text"] is None
    assert "private speech" not in repr(result)


def test_non_local_staging_environment_cannot_boot_in_open_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from backend.app import config as cfg
    from backend.main import app

    cfg.reset_settings(
        env="staging",
        jwt_secret="",
        database_url="sqlite+aiosqlite:///./staging-test.db",
    )
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        with TestClient(app):
            pass


def test_environment_guard_is_case_insensitive(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from backend.app import config as cfg
    from backend.main import app

    cfg.reset_settings(
        env="PRODUCTION",
        jwt_secret="",
        database_url="sqlite+aiosqlite:///./uppercase-production-test.db",
    )
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        with TestClient(app):
            pass


@pytest.mark.parametrize("cors_origins", ("*", "", "http://app.example.com", "https://"))
def test_staging_rejects_wildcard_empty_or_non_exact_https_cors(
    monkeypatch: pytest.MonkeyPatch,
    cors_origins: str,
) -> None:
    from fastapi.testclient import TestClient

    from backend.app import config as cfg
    from backend.main import app

    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    cfg.reset_settings(
        env="staging",
        jwt_secret="s" * 32,
        tenant_mode="single",
        cors_origins=cors_origins,
        database_url="sqlite+aiosqlite:///./staging-cors-test.db",
    )
    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        with TestClient(app):
            pass


def test_staging_requires_explicit_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from backend.app import config as cfg
    from backend.main import app

    monkeypatch.delenv("REDIS_URL", raising=False)
    cfg.reset_settings(
        env="staging",
        jwt_secret="s" * 32,
        tenant_mode="single",
        cors_origins="https://app.example.com",
        database_url="sqlite+aiosqlite:///./staging-redis-test.db",
    )
    with pytest.raises(RuntimeError, match="ENV=staging requires an explicit REDIS_URL"):
        with TestClient(app):
            pass


@pytest.mark.parametrize("environment", ("staging", "production"))
@pytest.mark.parametrize(
    "bad_segment",
    (" " * 32, "v" * 16 + "\t" + "v" * 16),
)
def test_non_local_startup_validates_every_jwt_secret_segment(
    monkeypatch: pytest.MonkeyPatch,
    environment: str,
    bad_segment: str,
) -> None:
    from fastapi.testclient import TestClient

    from backend.app import config as cfg
    from backend.main import app

    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    cfg.reset_settings(
        env=environment,
        jwt_secret=f"{'v' * 32},{bad_segment}",
        tenant_mode="single",
        cors_origins="https://app.example.com",
        database_url="sqlite+aiosqlite:///./jwt-segment-startup-test.db",
    )
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        with TestClient(app):
            pass


def test_jwt_secret_file_preserves_whitespace_for_validation(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.app.config import Settings

    monkeypatch.delenv("JWT_SECRET", raising=False)
    secret_file = tmp_path / "jwt-secret"
    secret_file.write_text(" " * 32, encoding="utf-8")
    loaded = Settings(
        _env_file=None,
        env="development",
        jwt_secret_file=str(secret_file),
    )
    assert loaded.jwt_secret == " " * 32


def test_whitespace_jwt_secret_never_enters_open_mode_decode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    from datetime import timedelta

    import jwt
    from fastapi import HTTPException

    from backend.app import config as cfg
    from backend.app.auth import get_current_user_from_token

    cfg.reset_settings(
        env="development",
        jwt_secret=" " * 32,
        tenant_mode="single",
    )
    monkeypatch.delenv("REDIS_URL", raising=False)
    token = jwt.encode(
        {
            "sub": "operator@example.com",
            "jti": "whitespace-secret-test",
            "exp": datetime.now(UTC) + timedelta(minutes=5),
            "role": "approver",
        },
        "attacker-key",
        algorithm="HS256",
    )
    with pytest.raises(HTTPException) as exc:
        asyncio.run(get_current_user_from_token(f"Bearer {token}"))
    assert exc.value.status_code == 401


def test_jwt_rotation_requires_verified_approver_and_valid_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rotation must use the normal strict JWT/RBAC boundary."""
    import asyncio

    from backend.app import config as cfg
    from backend.app.auth import create_access_token, revoke_jti
    from backend.main import app

    old_secret = "o" * 32
    new_secret = "n" * 32
    cfg.reset_settings(
        env="development",
        jwt_secret=old_secret,
        jwt_rotation_coordination="single_process",
        jwt_rotation_single_process_confirmed=True,
    )
    monkeypatch.delenv("REDIS_URL", raising=False)

    approver = create_access_token("operator@example.com", "approver")
    viewer = create_access_token("viewer@example.com", "viewer")
    revoked = create_access_token("revoked@example.com", "approver")
    revoked_jti_value = __import__("jwt").decode(revoked, options={"verify_signature": False})["jti"]
    asyncio.run(revoke_jti(revoked_jti_value, 300))

    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        assert client.post("/api/v1/auth/rotate", json={"new_secret": new_secret}).status_code == 401
        assert client.post(
            "/api/v1/auth/rotate",
            json={"new_secret": new_secret},
            headers={"Authorization": "Bearer malformed"},
        ).status_code == 401
        assert client.post(
            "/api/v1/auth/rotate",
            json={"new_secret": new_secret},
            headers={"Authorization": f"Bearer {viewer}"},
        ).status_code == 403
        assert client.post(
            "/api/v1/auth/rotate",
            json={"new_secret": new_secret},
            headers={"Authorization": f"Bearer {revoked}"},
        ).status_code == 401
        rotated = client.post(
            "/api/v1/auth/rotate",
            json={"new_secret": new_secret},
            headers={"Authorization": f"Bearer {approver}"},
        )
        assert rotated.status_code == 200, rotated.text


def test_keyword_reads_require_authenticated_read_role() -> None:
    """Both keyword read routes must reject anonymous and malformed bearer input."""
    import uuid

    from fastapi.testclient import TestClient

    from backend.app import config as cfg
    from backend.app.auth import create_access_token
    from backend.main import app

    cfg.reset_settings(
        env="development",
        jwt_secret="k" * 32,
        tenant_mode="single",
    )
    viewer = create_access_token("viewer@example.com", "viewer")
    paths = (
        "/api/v1/content/keywords",
        f"/api/v1/content/keywords/{uuid.uuid4()}",
    )
    with TestClient(app) as client:
        for path in paths:
            assert client.get(path).status_code == 401, path
            assert client.get(
                path,
                headers={"Authorization": "Bearer malformed"},
            ).status_code == 401, path
        assert client.get(
            paths[0],
            headers={"Authorization": f"Bearer {viewer}"},
        ).status_code == 200
        assert client.get(
            paths[1],
            headers={"Authorization": f"Bearer {viewer}"},
        ).status_code == 404


@pytest.mark.parametrize(
    ("environment", "tenant_mode"),
    (("staging", "single"), ("production", "single"), ("development", "multi")),
)
def test_decode_token_rejects_empty_secret_outside_development_single(
    environment: str,
    tenant_mode: str,
) -> None:
    """Direct decode callers must not get an unsigned-token open-mode bypass."""
    import time

    import jwt
    from fastapi import HTTPException

    from backend.app import config as cfg
    from backend.app.auth import decode_token

    cfg.reset_settings(
        env=environment,
        jwt_secret="",
        tenant_mode=tenant_mode,
    )
    unsigned = jwt.encode(
        {
            "sub": "attacker@example.com",
            "jti": "empty-secret-direct-decode",
            "exp": int(time.time()) + 600,
            "role": "approver",
        },
        "",
        algorithm="none",
    )
    with pytest.raises(HTTPException) as exc:
        decode_token(unsigned)
    assert exc.value.status_code == 401


def test_shared_startup_validation_is_used_by_celery_initialization() -> None:
    from backend.app import config as cfg
    from backend.app.auth import validate_security_startup
    from backend.app.tasks import celery_app as celery_module

    cfg.reset_settings(
        env="staging",
        jwt_secret="s" * 32,
        tenant_mode=None,
    )
    with pytest.raises(RuntimeError, match="TENANT_MODE"):
        validate_security_startup()
    with pytest.raises(RuntimeError, match="TENANT_MODE"):
        celery_module.validate_celery_startup()


@pytest.mark.parametrize(
    "script",
    (
        "scripts/run_local_control_plane.ps1",
        "scripts/bootstrap_local_stack.ps1",
        "scripts/run_windows_production.ps1",
    ),
)
def test_control_plane_scripts_do_not_trim_or_filter_jwt_secret_files(script: str) -> None:
    import re

    source = Path(script).read_text(encoding="utf-8")
    lowered = source.lower()
    assert not re.search(
        r"\$env?:?jwt_secret\s*=\s*\[io\.file\]::readalltext\([^\n]+\)\.trim\(\)",
        lowered,
    )
    assert not re.search(
        r"\$jwtvalue\s*=\s*\[io\.file\]::readalltext\(\$jwtfile\)\.trim\(\)",
        lowered,
    )
    assert not re.search(
        r"\$jwtvalue[\s\S]{0,240}foreach-object\s*\{\s*\$_\.trim\(\)",
        lowered,
    )
    if script.endswith("bootstrap_local_stack.ps1"):
        assert "ensure-secretfile $jwtpath 64 -preserveraw" in lowered
    assert "tenant_mode" in lowered


def test_jwt_rotation_rejects_signed_approver_without_required_claims(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rotation must not run for a signed token lacking lifecycle claims."""
    import jwt

    from backend.app import config as cfg
    from backend.main import app

    secret = "s" * 32
    cfg.reset_settings(
        env="development",
        jwt_secret=secret,
        tenant_mode="single",
        jwt_rotation_coordination="single_process",
    )
    monkeypatch.delenv("REDIS_URL", raising=False)
    claims = {
        "sub": "operator@example.com",
        "jti": "rotation-required-claim-test",
        "exp": datetime.now(UTC) + timedelta(minutes=5),
        "role": "approver",
    }

    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        for missing in ("sub", "jti", "exp"):
            token_claims = dict(claims)
            token_claims.pop(missing)
            token = jwt.encode(token_claims, secret, algorithm="HS256")
            response = client.post(
                "/api/v1/auth/rotate",
                json={"new_secret": "n" * 32},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 401, (missing, response.text)


def test_jwt_auth_rejects_empty_or_invalid_identity_claims(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    import jwt
    from fastapi import HTTPException

    from backend.app import config as cfg
    from backend.app.auth import get_current_user_from_token

    secret = "i" * 32
    cfg.reset_settings(
        env="development",
        jwt_secret=secret,
        tenant_mode="single",
    )
    monkeypatch.delenv("REDIS_URL", raising=False)
    base = {
        "sub": "operator@example.com",
        "jti": "identity-claim-test",
        "exp": datetime.now(UTC) + timedelta(minutes=5),
        "role": "approver",
    }
    invalid_claims = (
        {"sub": ""},
        {"sub": " \t"},
        {"sub": 123},
        {"jti": ""},
        {"jti": " \t"},
        {"jti": 123},
    )
    for replacement in invalid_claims:
        token_claims = dict(base)
        token_claims.update(replacement)
        token = jwt.encode(token_claims, secret, algorithm="HS256")
        with pytest.raises(HTTPException) as exc:
            asyncio.run(get_current_user_from_token(f"Bearer {token}"))
        assert exc.value.status_code == 401, replacement


def test_jwt_rotation_rejects_invalid_secret_at_api_and_helper_boundaries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    from backend.app import config as cfg
    from backend.app.auth import create_access_token, rotate_jwt_secrets
    from backend.main import app

    invalid_values = (
        "x" * 31,
        "x" * 32 + ",old",
        "x" * 31 + "\n",
        "x" * 32 + " ",
        "x" * 32 + "\t",
        "x" * 32 + "\u2003",
        "x" * 16 + "\u200b" + "x" * 16,
        "x" * 32 + "\x00",
    )

    from fastapi.testclient import TestClient

    for value in invalid_values:
        cfg.reset_settings(
            env="development",
            jwt_secret="o" * 32,
            tenant_mode="single",
            jwt_rotation_coordination="single_process",
        )
        operator = create_access_token("operator@example.com", "approver")
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/auth/rotate",
                json={"new_secret": value},
                headers={"Authorization": f"Bearer {operator}"},
            )
            assert response.status_code == 422, response.text

    for value in invalid_values:
        with pytest.raises(ValueError):
            asyncio.run(rotate_jwt_secrets(value))


@pytest.mark.parametrize("separator", ("\u060c", "\u3001", "\uff0c", "\ufe10", "\ufe50"))
def test_validate_jwt_secret_rejects_comma_confusables(separator: str) -> None:
    from backend.app.auth import validate_jwt_secret

    with pytest.raises(ValueError):
        validate_jwt_secret("x" * 32 + separator + "y" * 32)


def test_jwt_rotation_fails_closed_when_processes_cannot_converge() -> None:
    import asyncio

    from backend.app import config as cfg
    from backend.app.auth import rotate_jwt_secrets

    cfg.reset_settings(
        env="production",
        jwt_secret="o" * 32,
        tenant_mode="single",
        jwt_rotation_coordination="single_process",
    )
    with pytest.raises(RuntimeError, match="converge"):
        asyncio.run(rotate_jwt_secrets("n" * 32))


def test_non_local_tenant_mode_must_be_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from backend.app import config as cfg
    from backend.main import app

    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    cfg.reset_settings(
        env="production",
        jwt_secret="o" * 32,
        cors_origins="https://app.example.com",
        database_url="sqlite+aiosqlite:///./security-boundary-test.db",
    )
    with pytest.raises(RuntimeError, match="TENANT_MODE"):
        with TestClient(app):
            pass


def test_non_local_legacy_tenant_flag_cannot_replace_explicit_mode() -> None:
    """The deprecated flag must not make staging/production mode implicit."""
    from fastapi.testclient import TestClient

    from backend.app import config as cfg
    from backend.main import app

    cfg.reset_settings(
        env="production",
        jwt_secret="o" * 32,
        enable_tenant_scoping=True,
        cors_origins="https://app.example.com",
        database_url="sqlite+aiosqlite:///./security-boundary-test.db",
    )
    with pytest.raises(RuntimeError, match="TENANT_MODE"):
        with TestClient(app):
            pass


def test_jwt_rotation_requires_explicit_single_process_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    from backend.app import config as cfg
    from backend.app.auth import rotate_jwt_secrets

    for marker in (
        "WEB_CONCURRENCY",
        "UVICORN_WORKERS",
        "GUNICORN_WORKERS",
        "JWT_ROTATION_SINGLE_PROCESS_CONFIRMED",
    ):
        monkeypatch.delenv(marker, raising=False)
    cfg.reset_settings(
        env="development",
        jwt_secret="o" * 32,
        tenant_mode="single",
        jwt_rotation_coordination="single_process",
    )
    with pytest.raises(RuntimeError, match="single-process"):
        asyncio.run(rotate_jwt_secrets("n" * 32))


@pytest.mark.parametrize("env", ("production ", " staging"))
def test_padded_non_local_environment_cannot_bypass_startup(
    env: str,
) -> None:
    from fastapi.testclient import TestClient

    from backend.app import config as cfg
    from backend.main import app

    cfg.reset_settings(
        env=env,
        jwt_secret="",
        tenant_mode="single",
        database_url="sqlite+aiosqlite:///./padded-env-security-test.db",
    )
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        with TestClient(app):
            pass


def test_ambiguous_environment_value_is_rejected() -> None:
    from backend.app import config as cfg

    with pytest.raises(ValueError, match="ENV"):
        cfg.reset_settings(
            env="productionish",
            jwt_secret="e" * 32,
            tenant_mode="single",
        )


@pytest.mark.parametrize("env", ("development", "staging", "production"))
def test_startup_rejects_invalid_nonempty_jwt_secret_in_every_environment(env: str) -> None:
    """A non-empty invalid secret must never reach an open-mode startup path."""
    from fastapi.testclient import TestClient

    from backend.app import config as cfg
    from backend.main import app

    cfg.reset_settings(
        env=env,
        jwt_secret="j" * 32 + " ",
        tenant_mode="single",
        cors_origins="https://app.example.com",
    )
    with pytest.raises(RuntimeError, match="validate_jwt_secret"):
        with TestClient(app):
            pass


def test_decode_token_rejects_token_signed_with_invalid_nonempty_secret() -> None:
    import time

    import jwt
    from fastapi import HTTPException

    from backend.app import config as cfg
    from backend.app.auth import decode_token

    invalid_secret = "d" * 32 + "\t"
    cfg.reset_settings(
        env="development",
        jwt_secret=invalid_secret,
        tenant_mode="single",
    )
    token = jwt.encode(
        {
            "sub": "invalid-config@example.com",
            "jti": "invalid-config-jti",
            "exp": int(time.time()) + 600,
        },
        invalid_secret,
        algorithm="HS256",
    )
    with pytest.raises(HTTPException) as exc:
        decode_token(token)
    assert exc.value.status_code == 401
    assert "configuration" in str(exc.value.detail)


@pytest.mark.parametrize("missing", ("sub", "jti", "exp"))
def test_revoke_uses_common_required_claim_validation(missing: str) -> None:
    import time

    import jwt
    from fastapi.testclient import TestClient

    from backend.app import config as cfg
    from backend.main import app

    cfg.reset_settings(
        env="development",
        jwt_secret="r" * 32,
        tenant_mode="single",
    )
    claims = {
        "sub": "revoke@example.com",
        "jti": f"revoke-required-{missing}",
        "exp": int(time.time()) + 600,
    }
    claims.pop(missing)
    token = jwt.encode(claims, "r" * 32, algorithm="HS256")
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/auth/revoke",
            headers={"Authorization": f"Bearer {token}"},
        )
    assert response.status_code == 401, response.text


def test_revoke_rejects_empty_subject_with_common_identity_validation() -> None:
    import time

    import jwt
    from fastapi.testclient import TestClient

    from backend.app import config as cfg
    from backend.main import app

    cfg.reset_settings(
        env="development",
        jwt_secret="q" * 32,
        tenant_mode="single",
    )
    token = jwt.encode(
        {
            "sub": "",
            "jti": "revoke-empty-sub",
            "exp": int(time.time()) + 600,
        },
        "q" * 32,
        algorithm="HS256",
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/auth/revoke",
            headers={"Authorization": f"Bearer {token}"},
        )
    assert response.status_code == 401, response.text
