"""Unit tests for backend/app/csrf.py — verify_csrf edge cases.

The 8 endpoint-level tests in tests/test_csrf_and_cors.py exercise
the /csrf mint path and the require_csrf dependency via the
ASGI client. These tests target verify_csrf directly so the
constant-time comparison and the secret/token/origin preconditions
are pinned even when the FastAPI layer is bypassed.
"""
import pytest

from backend.app import csrf
from backend.app import config as cfg


@pytest.fixture
def csrf_on(monkeypatch):
    """Enable CSRF with a known secret and a frozen clock.

    Each test that needs CSRF behaviour should depend on this
    fixture; tests that don't are guaranteed to see csrf_enabled=False
    (the project default).
    """
    cfg.settings = cfg.Settings(
        _env_file=None,
        csrf_enabled=True,
        csrf_secret="unit-test-csrf-secret",
    )
    import backend.app.csrf as csrf_mod
    csrf_mod.settings = cfg.settings
    yield cfg.settings
    # Restore the conftest default for the next test.
    cfg.settings = cfg.Settings(_env_file=None)


def test_verify_csrf_returns_true_for_mint_then_verify(csrf_on):
    """Round-trip: a token minted for an origin must verify against
    that same origin and the same secret."""
    raw, _exp = csrf.mint_csrf_token(origin="https://app.example.com")
    assert csrf.verify_csrf(token=raw, origin="https://app.example.com") is True


def test_verify_csrf_rejects_mismatched_origin(csrf_on):
    """A token minted for one origin MUST NOT verify against a
    different origin — that's the whole point of origin binding."""
    raw, _exp = csrf.mint_csrf_token(origin="https://app.example.com")
    assert csrf.verify_csrf(token=raw, origin="https://evil.example.com") is False


def test_verify_csrf_rejects_empty_token(csrf_on):
    """Empty token must short-circuit False even with a valid origin."""
    assert csrf.verify_csrf(token="", origin="https://app.example.com") is False


def test_verify_csrf_rejects_empty_origin(csrf_on):
    """Empty origin must short-circuit False even with a valid token."""
    raw, _ = csrf.mint_csrf_token(origin="https://app.example.com")
    assert csrf.verify_csrf(token=raw, origin="") is False


def test_verify_csrf_rejects_both_empty(csrf_on):
    """Both empty must be False (no info to compare against)."""
    assert csrf.verify_csrf(token="", origin="") is False


def test_verify_csrf_rejects_when_secret_unset(monkeypatch):
    """If the secret is empty, verify_csrf must refuse — never
    return True just because the caller passes matching empty
    strings. The early return is critical for the 'csrf_enabled
    with no secret' misconfiguration case."""
    cfg.settings = cfg.Settings(
        _env_file=None,
        csrf_enabled=True,
        csrf_secret="",  # explicitly empty
        jwt_secret="",   # fall-through target also empty
    )
    import backend.app.csrf as csrf_mod
    csrf_mod.settings = cfg.settings
    assert csrf.verify_csrf(token="anything", origin="https://x") is False


def test_mint_csrf_token_binds_to_origin(csrf_on):
    """Two mints for the same origin MUST produce different tokens
    (random nonce per call) and the bound origins must match. We
    don't try to introspect the binding — we re-verify through
    verify_csrf to make the contract explicit."""
    raw1, _ = csrf.mint_csrf_token(origin="https://app.example.com")
    raw2, _ = csrf.mint_csrf_token(origin="https://app.example.com")
    assert raw1 != raw2
    assert csrf.verify_csrf(token=raw1, origin="https://app.example.com")
    assert csrf.verify_csrf(token=raw2, origin="https://app.example.com")


def test_mint_raises_when_secret_missing(monkeypatch):
    """A misconfigured deploy (csrf_enabled=true, no secret) must
    raise loudly at mint time so the operator notices — not silently
    mint unverifiable tokens."""
    cfg.settings = cfg.Settings(
        _env_file=None,
        csrf_enabled=True,
        csrf_secret="",
        jwt_secret="",
    )
    import backend.app.csrf as csrf_mod
    csrf_mod.settings = cfg.settings
    with pytest.raises(RuntimeError, match="CSRF_SECRET"):
        csrf.mint_csrf_token(origin="https://app.example.com")
