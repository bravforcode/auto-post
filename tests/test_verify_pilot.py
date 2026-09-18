"""Regression tests for the deployment smoke-test contract."""

from __future__ import annotations


class _Response:
    def __init__(self, status_code: int, body: dict | None = None, *, cors: str = ""):
        self.status_code = status_code
        self._body = body or {}
        self.headers = {
            "content-type": "application/json",
            "access-control-allow-origin": cors,
        }
        self.text = str(self._body)

    def json(self) -> dict:
        return self._body


class _Client:
    calls: list[tuple[str, str]] = []

    def __init__(self, *args, **kwargs):
        self.calls = []
        type(self).calls = self.calls

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def get(self, path: str) -> _Response:
        self.calls.append(("GET", path))
        if path == "/healthz":
            return _Response(200, {"ok": True})
        return _Response(200, {"total_keywords": 1, "total_articles": 1})

    def post(self, path: str, **kwargs) -> _Response:
        self.calls.append(("POST", path))
        if path == "/api/v1/auth/token":
            return _Response(403, {"detail": "strict mode"})
        return _Response(201, {"id": "smoke"})

    def options(self, path: str, **kwargs) -> _Response:
        self.calls.append(("OPTIONS", path))
        return _Response(200, {}, cors="https://app.example.com")


def test_strict_smoke_requires_operator_token(monkeypatch):
    from scripts import verify_pilot

    monkeypatch.delenv("VERIFY_PILOT_TOKEN", raising=False)
    monkeypatch.setattr(verify_pilot.httpx, "Client", _Client)

    assert verify_pilot.main() == 1


def test_strict_smoke_uses_operator_token_and_real_affiliate_route(monkeypatch):
    from scripts import verify_pilot

    monkeypatch.setenv("VERIFY_PILOT_TOKEN", "disposable-test-token")
    monkeypatch.setattr(verify_pilot.httpx, "Client", _Client)

    assert verify_pilot.main() == 0
    assert ("POST", "/api/v1/content/affiliate-programs") in _Client.calls
