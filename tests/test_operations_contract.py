from __future__ import annotations

import importlib.util
import hashlib
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _health_monitor_module():
    spec = importlib.util.spec_from_file_location(
        "auto_post_health_monitor_contract", ROOT / "scripts" / "health_monitor.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_public_caddy_route_does_not_expose_metrics() -> None:
    text = (ROOT / "Caddyfile").read_text(encoding="utf-8")
    api_matcher = next(line for line in text.splitlines() if "@api path" in line)
    assert "/metrics" not in api_matcher


def test_uvicorn_does_not_trust_all_forwarded_ips() -> None:
    for name in ("Dockerfile", "backend/Dockerfile"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "--forwarded-allow-ips=*" not in text


def test_caddy_overwrites_the_rate_limit_client_header() -> None:
    text = (ROOT / "Caddyfile").read_text(encoding="utf-8")
    assert "header_up X-Auto-Post-Client-IP {http.request.remote.host}" in text


def test_compose_uses_a_deterministic_private_proxy_network() -> None:
    text = (ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")
    assert "TRUSTED_PROXY_NETWORKS: 172.30.0.0/24" in text
    assert "subnet: 172.30.0.0/24" in text


def test_monitor_api_check_uses_configured_readiness_url(monkeypatch) -> None:
    health_monitor = _health_monitor_module()

    calls: list[str] = []

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    def fake_urlopen(url: str, *, timeout: int):
        calls.append(url)
        return Response()

    monkeypatch.setenv("API_READY_URL", "http://api:8000/readyz")
    monkeypatch.delenv("API_HEALTH_URL", raising=False)
    monkeypatch.setattr(health_monitor.urllib.request, "urlopen", fake_urlopen)

    health_monitor._api_check()

    assert calls == ["http://api:8000/readyz"]


def test_backup_check_requires_recent_archive(monkeypatch, tmp_path: Path) -> None:
    health_monitor = _health_monitor_module()

    monkeypatch.setenv("BACKUP_DIR", str(tmp_path))
    monkeypatch.setenv("BACKUP_MAX_AGE_SECONDS", "100")
    monkeypatch.setenv("BACKUP_CHECK_ENABLED", "true")
    monkeypatch.setattr(health_monitor.time, "time", lambda: 1_000.0)
    archive = tmp_path / "auto-post-current.dump"
    archive.write_bytes(b"backup")
    archive.with_name(archive.name + ".sha256").write_text(
        f"{hashlib.sha256(b'backup').hexdigest()}  {archive.name}\n",
        encoding="ascii",
    )
    os.utime(archive, (950.0, 950.0))

    health_monitor._backup_check()

    os.utime(archive, (800.0, 800.0))
    with pytest.raises(RuntimeError, match="stale"):
        health_monitor._backup_check()


def test_backup_check_requires_checksum_sidecar(monkeypatch, tmp_path: Path) -> None:
    health_monitor = _health_monitor_module()

    monkeypatch.setenv("BACKUP_DIR", str(tmp_path))
    monkeypatch.setenv("BACKUP_CHECK_ENABLED", "true")
    archive = tmp_path / "auto-post-missing-checksum.dump"
    archive.write_bytes(b"backup")

    with pytest.raises(RuntimeError, match="checksum sidecar"):
        health_monitor._backup_check()


def test_backup_check_rejects_checksum_mismatch(monkeypatch, tmp_path: Path) -> None:
    health_monitor = _health_monitor_module()

    monkeypatch.setenv("BACKUP_DIR", str(tmp_path))
    monkeypatch.setenv("BACKUP_CHECK_ENABLED", "true")
    archive = tmp_path / "auto-post-bad-checksum.dump"
    archive.write_bytes(b"backup")
    archive.with_name(archive.name + ".sha256").write_text(
        f"{'0' * 64}  {archive.name}\n",
        encoding="ascii",
    )

    with pytest.raises(RuntimeError, match="checksum mismatch"):
        health_monitor._backup_check()


def test_backup_check_rejects_empty_backup_directory(monkeypatch, tmp_path: Path) -> None:
    health_monitor = _health_monitor_module()

    monkeypatch.setenv("BACKUP_DIR", str(tmp_path))
    monkeypatch.setenv("BACKUP_CHECK_ENABLED", "true")

    with pytest.raises(RuntimeError, match="no backup archive"):
        health_monitor._backup_check()
