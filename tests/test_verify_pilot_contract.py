"""Strict verification-gate regression tests."""

from __future__ import annotations

import pytest


def test_cors_gate_requires_exact_allow_origin() -> None:
    from scripts.verify_pilot import _cors_preflight_ok

    assert _cors_preflight_ok(204, "https://pilot.example.com", "https://pilot.example.com")
    assert not _cors_preflight_ok(200, "", "https://pilot.example.com")
    assert not _cors_preflight_ok(204, "https://other.example.com", "https://pilot.example.com")


def test_production_verification_requires_isolated_origin_and_site(monkeypatch) -> None:
    from scripts import verify_pilot

    monkeypatch.setenv("ENV", "production")
    monkeypatch.delenv("VERIFY_PILOT_CORS_ORIGIN", raising=False)
    monkeypatch.delenv("VERIFY_PILOT_SITE", raising=False)

    with pytest.raises(RuntimeError, match="VERIFY_PILOT_CORS_ORIGIN"):
        verify_pilot._verification_settings()


def test_verification_settings_use_explicit_staging_namespace(monkeypatch) -> None:
    from scripts import verify_pilot

    monkeypatch.setenv("ENV", "staging")
    monkeypatch.setenv("VERIFY_PILOT_CORS_ORIGIN", "https://pilot.example.com")
    monkeypatch.setenv("VERIFY_PILOT_SITE", "disposable-pilot")

    assert verify_pilot._verification_settings() == (
        "https://pilot.example.com",
        "disposable-pilot",
    )
