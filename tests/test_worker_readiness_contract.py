from __future__ import annotations

import asyncio


def test_worker_readiness_sends_configured_auth_header(monkeypatch) -> None:
    from backend.app import config as cfg
    from backend.video_analysis import runtime_probe

    cfg.reset_settings(
        env="staging",
        jwt_secret="x" * 32,
        video_analysis_worker_url="https://worker.example.test",
        video_analysis_worker_token="worker-token-for-test",
    )

    class FakeResponse:
        status_code = 200

        @staticmethod
        def json() -> dict[str, object]:
            return {"ok": True}

    class FakeClient:
        headers: dict[str, str] | None = None

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url: str, *, headers: dict[str, str] | None = None):
            self.headers = headers
            assert url == "https://worker.example.test/healthz"
            return FakeResponse()

    client = FakeClient()
    monkeypatch.setattr(runtime_probe.httpx, "AsyncClient", lambda **_: client)

    result = asyncio.run(runtime_probe.check_worker_readiness())

    assert result["status"] == "ok"
    assert client.headers == {"x-worker-token": "worker-token-for-test"}


def test_worker_readiness_fails_closed_without_token(monkeypatch) -> None:
    from backend.app import config as cfg
    from backend.video_analysis import runtime_probe

    cfg.reset_settings(
        env="staging",
        jwt_secret="x" * 32,
        video_analysis_worker_url="https://worker.example.test",
        video_analysis_worker_token="",
    )
    called = False

    class UnexpectedClient:
        def __init__(self, **_):
            nonlocal called
            called = True

    monkeypatch.setattr(runtime_probe.httpx, "AsyncClient", UnexpectedClient)

    result = asyncio.run(runtime_probe.check_worker_readiness())

    assert result["status"] == "fail"
    assert result["code"] == "worker_token_missing"
    assert called is False
