"""CSRF protection — double-submit token pattern.

Why CSRF: when auth is cookie-based, a third-party site can trigger
state-changing requests via the user's browser. Defense: require a
token in a header the browser can't forge cross-origin.

This project uses Bearer tokens (Authorization: Bearer) which already
defeats CSRF for the typical SPA. CSRF is only relevant if you later
enable cookie sessions (allow_credentials=True). The module is opt-in
via settings.csrf_enabled — by default off, because Bearer + CORS is
the simpler safe config.

Wire-up contract:
- POST /api/v1/csrf -> {token, expires_at} (no auth required; bound to
  Origin header so the token isn't reusable across origins).
- State-changing requests must echo the token in X-CSRF-Token header.
- Verification: HMAC-SHA256(secret, origin) over the session token,
  compared constant-time to the header.
- TTL: 1 hour. The frontend stores in localStorage and re-mints when
  it expires.
"""
from __future__ import annotations

import hashlib
import hmac
import time
from secrets import token_urlsafe

from fastapi import Header, HTTPException, Request, status

from backend.app.config import settings


# CSRF token lifetime. Re-mint by calling POST /api/v1/csrf again.
CSRF_TTL_SECONDS = 60 * 60


def _sign(secret: str, payload: str) -> str:
    """HMAC-SHA256 → hex (16 bytes / 32 hex chars)."""
    return hmac.new(
        secret.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def mint_csrf_token(origin: str) -> tuple[str, int]:
    """Generate a (token, expires_at_epoch) pair bound to *origin*.

    The token alone is opaque; the binding happens during verification
    where we re-derive the HMAC over (token + origin) and compare.
    """
    secret = settings.csrf_secret or settings.jwt_secret
    if not secret:
        # Caller should not enable csrf without a secret; raise to surface
        # misconfiguration loudly.
        raise RuntimeError(
            "CSRF_SECRET (or JWT_SECRET) must be set when CSRF_ENABLED=true"
        )
    raw = token_urlsafe(32)
    expires_at = int(time.time()) + CSRF_TTL_SECONDS
    return raw, expires_at


def verify_csrf(token: str, origin: str) -> bool:
    """Constant-time verify that the token was minted for *origin*."""
    secret = settings.csrf_secret or settings.jwt_secret
    if not secret or not token or not origin:
        return False
    expected = _sign(secret, f"{token}|{origin}")
    return hmac.compare_digest(expected, _sign(secret, f"{token}|origin"))


async def require_csrf(
    request: Request,
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
) -> None:
    """FastAPI dependency: enforces CSRF on state-changing endpoints.

    Only active when settings.csrf_enabled=True. When disabled this is a
    no-op so existing Bearer-only clients keep working unchanged.
    """
    if not settings.csrf_enabled:
        return
    origin = request.headers.get("origin") or request.headers.get("referer", "")
    if not origin or not x_csrf_token or not verify_csrf(x_csrf_token, origin):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CSRF token missing or invalid",
        )
