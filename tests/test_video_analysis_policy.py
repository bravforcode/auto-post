from __future__ import annotations

import pytest
from types import SimpleNamespace
from dataclasses import FrozenInstanceError

from backend.video_analysis.policy import (
    AnalysisConsent,
    ProviderRuntimeState,
    validate_analysis_options,
    validate_public_source_url,
    validate_worker_transport,
)
from backend.video_analysis.schemas import VideoAnalysisOptions


def test_transcript_egress_requires_its_own_explicit_consent() -> None:
    local = AnalysisConsent.from_options(VideoAnalysisOptions())
    assert local.allow_cloud_media is False
    assert local.allow_transcript_egress is False
    with pytest.raises(FrozenInstanceError):
        local.allow_cloud_media = True

    opted_in = AnalysisConsent.from_options(
        VideoAnalysisOptions(allow_transcript_egress=True)
    )
    assert opted_in.allow_transcript_egress is True
    assert opted_in.allow_cloud_media is False


def test_transcript_egress_requires_pii_redaction() -> None:
    with pytest.raises(ValueError, match="redact_pii"):
        VideoAnalysisOptions(
            allow_transcript_egress=True,
            redact_pii=False,
        )


def test_save_media_directory_cannot_escape_worker_root() -> None:
    with pytest.raises(ValueError, match="save_media_dir"):
        validate_analysis_options(
            VideoAnalysisOptions(save_media=True, save_media_dir="C:\\secrets")
        )

    with pytest.raises(ValueError, match="save_media_dir"):
        validate_analysis_options(
            VideoAnalysisOptions(save_media=True, save_media_dir="..\\outside")
        )


def test_production_worker_transport_requires_tls_and_token() -> None:
    with pytest.raises(ValueError, match="HTTPS"):
        validate_worker_transport(
            environment="production",
            worker_url="http://analysis.internal:8000",
            worker_token="worker-secret",
        )

    with pytest.raises(ValueError, match="token"):
        validate_worker_transport(
            environment="production",
            worker_url="https://analysis.internal:8000",
            worker_token="",
        )

    validate_worker_transport(
        environment="production",
        worker_url="https://analysis.internal:8000",
        worker_token="worker-secret",
    )


def test_staging_worker_uses_the_same_authenticated_transport_policy() -> None:
    with pytest.raises(ValueError, match="HTTPS"):
        validate_worker_transport(
            environment="staging",
            worker_url="http://analysis.internal:8000",
            worker_token="worker-secret",
        )
    with pytest.raises(ValueError, match="token"):
        validate_worker_transport(
            environment="staging",
            worker_url="https://analysis.internal:8000",
            worker_token="",
        )


def test_public_source_url_rejects_dns_resolved_private_address(monkeypatch) -> None:
    from backend.video_analysis import policy

    monkeypatch.setattr(
        policy.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (policy.socket.AF_INET, policy.socket.SOCK_STREAM, 6, "", ("10.0.0.8", 443))
        ],
    )
    with pytest.raises(ValueError, match="private-network"):
        validate_public_source_url("https://media.example.test/video", resolve=True)


def test_worker_client_rejects_private_dns_before_forwarding(monkeypatch) -> None:
    import asyncio

    from backend.app import config as cfg
    from backend.video_analysis import policy, worker_client
    from backend.video_analysis.worker_client import WorkerUnavailable

    cfg.reset_settings(
        env="development",
        jwt_secret="",
        video_analysis_worker_url="http://127.0.0.1:8765",
    )
    monkeypatch.setattr(
        policy.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (policy.socket.AF_INET, policy.socket.SOCK_STREAM, 6, "", ("192.168.1.10", 443))
        ],
    )

    async def scenario() -> None:
        with pytest.raises(WorkerUnavailable, match="source URL"):
            await worker_client.run_analysis(
                SimpleNamespace(
                    id="job-dns-private",
                    idempotency_key="key-dns-private",
                    source_url="https://media.example.test/video",
                    mode="deep",
                    options={},
                    allow_cloud_media=False,
                    save_media=False,
                )
            )

    asyncio.run(scenario())


def test_provider_runtime_state_serializes_without_secret_values() -> None:
    state = ProviderRuntimeState(
        provider="deepl",
        configured=True,
        reachable=False,
        authenticated=False,
        verified=False,
        detail="missing or stale process environment",
    )
    payload = state.safe_dict()
    assert payload == {
        "provider": "deepl",
        "configured": True,
        "reachable": False,
        "authenticated": False,
        "verified": False,
        "used": False,
        "detail": "missing or stale process environment",
    }
    assert "secret" not in repr(payload).lower()


def test_worker_http_error_does_not_copy_response_body_into_exception(monkeypatch) -> None:
    from backend.app import config as cfg
    from backend.video_analysis import worker_client
    from backend.video_analysis.worker_client import WorkerUnavailable

    cfg.reset_settings(
        env="development",
        jwt_secret="",
        video_analysis_worker_url="http://127.0.0.1:8765",
    )

    class FakeResponse:
        status_code = 500
        text = "authorization=super-secret api_key=private-value"

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, *args, **kwargs):
            return FakeResponse()

    monkeypatch.setattr(worker_client.httpx, "AsyncClient", lambda **kwargs: FakeClient())

    async def scenario() -> None:
        with pytest.raises(WorkerUnavailable) as error:
            await worker_client.run_analysis(
                SimpleNamespace(
                    id="job-1",
                    idempotency_key="key-1",
                    source_url="https://example.com/video",
                    mode="deep",
                    options={},
                    allow_cloud_media=False,
                    save_media=False,
                )
            )
        assert "super-secret" not in str(error.value)
        assert "private-value" not in str(error.value)
        assert "HTTP 500" in str(error.value)

    import asyncio

    asyncio.run(scenario())
