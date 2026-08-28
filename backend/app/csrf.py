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

    The token carries the origin in its first segment and an HMAC
    over (origin | nonce | expires_at) in the second segment, so
    verify_csrf can reject any token that wasn't minted for the
    same origin. Layout: "<nonce>|<exp>|<orig>|<sig>" — the
    nonce comes first (random bytes, no '|' in base64url form), the
    origin is escaped ('.' is replaced with '_' to keep the segment
    boundary unambiguous), and the HMAC is last.
    """
    secret = settings.csrf_secret or settings.jwt_secret
    if not secret:
        # Caller should not enable csrf without a secret; raise to surface
        # misconfiguration loudly.
        raise RuntimeError(
            "CSRF_SECRET (or JWT_SECRET) must be set when CSRF_ENABLED=true"
        )
    if not origin:
        raise ValueError("mint_csrf_token requires a non-empty origin")
    nonce = token_urlsafe(32)
    expires_at = int(time.time()) + CSRF_TTL_SECONDS
    # Pipe is the segment delimiter. token_urlsafe output never
    # contains '|' (only URL-safe alphanumerics + '-' + '_'). Replace
    # any '|' in the origin with '_' defensively in case a caller
    # passes an exotic value; '/' and '?' and ':' could appear in
    # an Origin header but we only need it as an equality check, so
    # the round-trip via the same encoder keeps it consistent.
    safe_origin = origin.replace("|", "_")
    payload = f"{safe_origin}|{nonce}|{expires_at}"
    sig = _sign(secret, payload)
    return f"{nonce}|{expires_at}|{safe_origin}|{sig}", expires_at


def verify_csrf(token: str, origin: str) -> bool:
    """Constant-time verify that the token was minted for *origin*.

    Token layout (from mint_csrf_token): "<nonce>|<exp>|<orig>|<sig>".
    Verification:
      1. Token must have all four pipe-separated segments.
      2. The origin segment must equal the request's Origin (else
         the token wasn't issued for this site and the browser
         shouldn't have it).
      3. The expiry must still be in the future.
      4. The HMAC must validate over (origin | nonce | exp).
    """
    secret = settings.csrf_secret or settings.jwt_secret
    if not secret or not token or not origin:
        return False
    parts = token.split("|")
    if len(parts) != 4:
        return False
    nonce, exp_str, tok_origin, sig = parts
    if not hmac.compare_digest(tok_origin, origin):
        return False
    try:
        exp = int(exp_str)
    except ValueError:
        return False
    if exp < int(time.time()):
        return False
    expected = _sign(secret, f"{tok_origin}|{nonce}|{exp_str}")
    return hmac.compare_digest(expected, sig)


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
