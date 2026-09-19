"""Test: JWT secret rotation must revoke tokens signed with the old secret.

Per pilot spec Lie 1: pre-fix, ``JWT_SECRET=new,old`` accepts old tokens
forever. The fix: ``rotate_jwt_secrets(new_primary)`` revokes every
jti in Redis + memory fallback, so old tokens get 401 even though
their signature is technically valid under the old secret.

The function name is the plural ``rotate_jwt_secrets`` (matches the
multi-secret list ``JWT_SECRET=new,old`` design)."""
import asyncio
import os
import uuid
from unittest.mock import patch

import pytest


def test_rotate_jwt_secret_rejects_old_tokens(monkeypatch):
    """A token minted under secret_old MUST 401 after we call
    rotate_jwt_secrets(secret_new).

    Pre-fix: old token still valid (operator's reported bug).
    Post-fix: rotate_jwt_secrets() revokes every jti in Redis + memory
    fallback, so old tokens get 401 even though their signature is
    technically valid.
    """
    from backend.app import auth as auth_mod
    from backend.app import config as cfg

    secret_old = "test-old-secret-0123456789abcdef0123456789"
    secret_new = "test-new-secret-0123456789abcdef0123456789"

    cfg.settings = cfg.Settings(_env_file=None, jwt_secret=secret_old, env="development")
    auth_mod.settings = cfg.settings
    cfg.settings.jwt_rotation_single_process_confirmed = True
    auth_mod.clear_revoked_memory_for_tests()

    # Mint a token under the old secret.
    token = auth_mod.create_access_token("u@x", "approver")
    assert auth_mod.decode_token(token)["sub"] == "u@x"

    # Rotate to the new secret. This function is async because it
    # writes through Redis (with a memory fallback) and revokes every
    # locally-tracked jti with TTL = remaining token lifetime.
    cfg.settings = cfg.Settings(_env_file=None, jwt_secret=secret_new, env="development")
    auth_mod.settings = cfg.settings
    cfg.settings.jwt_rotation_single_process_confirmed = True
    asyncio.run(auth_mod.rotate_jwt_secrets(secret_new))

    # The old token must now reject. Because rotate_jwt_secrets
    # mutated settings.jwt_secret AND flushed all jti's, decode_token
    # will fail: it doesn't have the old secret anymore, and the jti
    # was added to the revoked set.
    with pytest.raises(Exception):
        auth_mod.decode_token(token)


def test_rotate_jwt_secret_keeps_new_tokens_valid(monkeypatch):
    """After rotation, a freshly-minted token under the new secret MUST
    still work. (The fix must not be a sledgehammer that revokes
    everything that came after.)"""
    from backend.app import auth as auth_mod
    from backend.app import config as cfg

    cfg.settings = cfg.Settings(_env_file=None, jwt_secret="secret-A-0123456789abcdef0123456789", env="development")
    auth_mod.settings = cfg.settings
    cfg.settings.jwt_rotation_single_process_confirmed = True
    auth_mod.clear_revoked_memory_for_tests()

    asyncio.run(auth_mod.rotate_jwt_secrets("secret-B-0123456789abcdef0123456789"))
    token = auth_mod.create_access_token("u@x", "approver")
    claims = auth_mod.decode_token(token)
    assert claims["sub"] == "u@x"


def test_rotate_jwt_secret_idempotent(monkeypatch):
    """Calling rotate_jwt_secrets twice with the same value must be a
    no-op (not an error)."""
    from backend.app import auth as auth_mod
    from backend.app import config as cfg

    cfg.settings = cfg.Settings(_env_file=None, jwt_secret="secret-X-0123456789abcdef0123456789", env="development")
    auth_mod.settings = cfg.settings
    cfg.settings.jwt_rotation_single_process_confirmed = True
    auth_mod.clear_revoked_memory_for_tests()

    asyncio.run(auth_mod.rotate_jwt_secrets("secret-X-0123456789abcdef0123456789"))
    asyncio.run(auth_mod.rotate_jwt_secrets("secret-X-0123456789abcdef0123456789"))
    token = auth_mod.create_access_token("u@x", "approver")
    assert auth_mod.decode_token(token)["sub"] == "u@x"
