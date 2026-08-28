"""JWT revocation + rotation tests (P0).

These tests pin the contracts that --live deploys rely on:

1. A token that has been revoked (via logout) MUST be rejected with
   401 on subsequent requests, even before its natural expiry.

2. When JWT_SECRET contains a comma-separated rotation list
   (e.g. "new,old"), tokens signed with EITHER secret must verify.
   Tokens signed with an unknown secret must still 401.
   This lets an operator rotate secrets without a flag-day where
   every client is kicked at once.

Both contracts are P0 because without (1) a leaked token is valid
until it expires (default 12h), and without (2) rotation is a
hard cutover that breaks every in-flight session.
"""
import time

import pytest
from fastapi.testclient import TestClient

from backend.app import config as cfg


@pytest.fixture()
def _isolate_auth(monkeypatch):
    """Save/restore the global settings singleton around each test.

    Tests rebind cfg.settings to control jwt_secret / redis_url
    without leaking into the next test (the same pattern that
    test_auth_rbac uses for jwt_secret switching).
    """
    prior = cfg.settings
    yield
    cfg.settings = prior


def test_revoked_token_is_rejected(_isolate_auth, monkeypatch):
    """A token that has been revoked via POST /auth/revoke MUST
    401 on the next use, even though its signature is still valid
    and it has not expired."""
    from backend.app.config import Settings
    from backend.app.auth import create_access_token, clear_revoked_memory_for_tests
    from backend.main import app
    from backend.app.core.redis import redis_client

    # Strict mode with a known secret
    cfg.settings = Settings(
        _env_file=None,
        jwt_secret="revoke-test-secret",
        env="development",
    )
    # Ensure the main module sees the same settings instance
    import backend.main as main_mod

    main_mod.settings = cfg.settings
    import backend.app.auth as auth_mod

    auth_mod.settings = cfg.settings
    # Clear any stale revocations and redis client cache from previous tests
    clear_revoked_memory_for_tests()
    redis_client.clear_for_tests()

    token = create_access_token("alice@example.com", "approver")
    # Use single TestClient to keep in-memory revocation dict shared
    # and avoid event loop churn that breaks aioredis client
    with TestClient(app) as c:
        # Sanity: token works before revocation
        r2 = c.patch(
            "/api/v1/content/articles/00000000-0000-0000-0000-000000000000/approve",
            json={},
            headers={"Authorization": f"Bearer {token}"},
        )
        # 404 means auth passed (article not found); 401 would mean auth failed
        assert r2.status_code != 401, f"fresh token should not be 401, got {r2.status_code}"

        # Revoke the token via the new endpoint
        r = c.post(
            "/api/v1/auth/revoke",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r.status_code == 200, f"revoke should be 200, got {r.status_code}: {r.text}"
        assert r.json().get("revoked") is True

        # Now the same token must be rejected (same client, same loop)
        r = c.patch(
            "/api/v1/content/articles/00000000-0000-0000-0000-000000000000/approve",
            json={},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r.status_code == 401, f"revoked token should be 401, got {r.status_code}: {r.text}"
        assert "revoked" in r.json().get("detail", "").lower()


def test_rotation_accepts_both_old_and_new_signatures(_isolate_auth):
    """Operator sets JWT_SECRET='new,old'. Tokens signed with either
    secret must verify. Tokens signed with an unknown third secret
    must still 401."""
    from jose import jwt
    from datetime import UTC, datetime, timedelta
    import uuid

    from backend.app.config import Settings
    from backend.app.auth import decode_token
    from backend.app import config as cfg

    old = "old-secret-123"
    new = "new-secret-456"
    unknown = "unknown-secret-789"

    # Helper: mint a token directly with a given secret (bypass the
    # global settings so we control which secret signs what).
    def _mint(secret: str, email: str = "u@x") -> str:
        exp = datetime.now(UTC) + timedelta(minutes=30)
        payload = {
            "sub": email,
            "role": "approver",
            "jti": uuid.uuid4().hex,
            "exp": exp,
        }
        return jwt.encode(payload, secret, algorithm="HS256")

    # Put the rotation list into the global settings
    cfg.settings = Settings(
        _env_file=None,
        jwt_secret=f"{new},{old}",
        env="development",
    )
    import backend.app.auth as auth_mod

    auth_mod.settings = cfg.settings
    import backend.main as main_mod

    main_mod.settings = cfg.settings

    tok_old = _mint(old)
    tok_new = _mint(new)
    tok_unknown = _mint(unknown)

    # Both old and new must decode
    assert decode_token(tok_old)["sub"] == "u@x"
    assert decode_token(tok_new)["sub"] == "u@x"

    # Unknown must 401
    with pytest.raises(Exception) as exc_info:
        decode_token(tok_unknown)
    # decode_token raises HTTPException 401 on bad signature
    assert "401" in str(exc_info.value) or "invalid token" in str(exc_info.value).lower()


def test_rotation_new_tokens_use_primary_secret(_isolate_auth):
    """create_access_token must sign with the FIRST secret in the
    rotation list (the primary). That way new sessions are on the
    new key and the old key can eventually be retired."""
    from jose import jwt
    from backend.app.config import Settings
    from backend.app import config as cfg

    cfg.settings = Settings(
        _env_file=None,
        jwt_secret="primary,secondary",
        env="development",
    )
    import backend.app.auth as auth_mod

    auth_mod.settings = cfg.settings
    import backend.main as main_mod

    main_mod.settings = cfg.settings
    from backend.app.auth import create_access_token

    tok = create_access_token("u@x", "viewer")
    # Decode with each secret individually to see which one verifies
    ok_primary = False
    ok_secondary = False
    try:
        jwt.decode(tok, "primary", algorithms=["HS256"])
        ok_primary = True
    except Exception:
        pass
    try:
        jwt.decode(tok, "secondary", algorithms=["HS256"])
        ok_secondary = True
    except Exception:
        pass
    assert ok_primary is True, "new token should be signed with primary"
    assert ok_secondary is False, "new token must NOT be signed with secondary"
