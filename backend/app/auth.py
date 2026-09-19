"""
Auth + RBAC — spec §2.1: roles viewer/editor/approver, JWT via PyJWT.

Contract satisfied (was app.middleware.auth):
    get_current_user_from_token -> FastAPI dependency returning User (.email)

Modes:
    JWT_SECRET set            -> strict: Bearer JWT required, role from claim.
    JWT_SECRET empty + ENV=development -> OPEN MODE: dev@local/approver,
        prints a one-time warning. NEVER run exposed like this.
"""
import logging
import math
import os
import time
import unicodedata
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import Depends, Header, HTTPException, status
import jwt
from jwt import PyJWTError

from backend.app.config import (
    get_settings,
    is_multi_tenant_mode,
    normalize_environment,
    validate_tenant_startup,
)

logger = logging.getLogger(__name__)

ROLE_VIEWER = "viewer"
ROLE_EDITOR = "editor"
ROLE_APPROVER = "approver"
ALL_ROLES = (ROLE_VIEWER, ROLE_EDITOR, ROLE_APPROVER)


def _redact_auth_exception(exc: BaseException) -> str:
    """Use the shared bounded redactor without creating an import cycle."""
    from backend.content_engine_service import redact_exception_detail

    return redact_exception_detail(exc)


def validate_jwt_secret(value: str) -> str:
    """Validate one unambiguous JWT signing secret without exposing it.

    Only printable, non-whitespace ASCII is accepted, and comma is reserved
    for the legacy verification-list delimiter. Rejecting all non-ASCII
    material also rejects Unicode whitespace, format controls, and
    comma-like/confusable separators before they can become ambiguous.
    """
    if not isinstance(value, str):
        raise ValueError("JWT secret must be text")
    try:
        encoded = value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("JWT secret must be valid UTF-8") from exc
    if len(encoded) < 32:
        raise ValueError("JWT secret must be at least 32 UTF-8 bytes")
    if "," in value:
        raise ValueError("JWT secret must not contain comma-separated material")
    if any(not 0x21 <= ord(char) <= 0x7E for char in value):
        raise ValueError(
            "JWT secret must contain printable non-whitespace ASCII only"
        )
    return value


def validate_jwt_secret_segments(raw: str) -> tuple[str, ...]:
    """Validate the raw JWT verification list without normalizing it.

    ``JWT_SECRET`` may contain comma-separated rotation material, but every
    segment is independently subject to ``validate_jwt_secret``. Empty
    segments are rejected so a malformed list can never become open-mode
    configuration. The empty raw value is reserved for development open mode
    and is returned as an empty tuple for the caller to authorize explicitly.
    """
    if not isinstance(raw, str):
        raise ValueError("JWT secret configuration must be text")
    if raw == "":
        return ()
    segments = tuple(raw.split(","))
    if any(segment == "" for segment in segments):
        raise ValueError("JWT secret configuration contains an empty segment")
    return tuple(validate_jwt_secret(segment) for segment in segments)


def validate_security_startup(active=None) -> None:
    """Validate authentication and tenant mode before a process does work.

    The API lifespan and every Celery role call this same guard.  An empty
    JWT secret is an intentional exception only for development's documented
    single-tenant open mode.  Every other environment/mode either needs a
    raw, strictly valid secret list or fails closed; raw values are never
    stripped before validation.
    """
    current = active if active is not None else get_settings()
    environment = normalize_environment(getattr(current, "env", "development"))
    raw_secret = getattr(current, "jwt_secret", "") or ""
    if raw_secret:
        try:
            validate_jwt_secret_segments(raw_secret)
        except ValueError as exc:
            raise RuntimeError(
                "Refusing to start: every non-empty JWT_SECRET segment must "
                "pass validate_jwt_secret; raw secret material is not stripped."
            ) from exc
    elif environment != "development" or is_multi_tenant_mode(current):
        raise RuntimeError(
            "Refusing to start: empty JWT_SECRET is allowed only in "
            "development single-tenant open mode."
        )
    validate_tenant_startup(current)

# spec §2.1 permission matrix
ROLE_PERMISSIONS: dict[str, set[str]] = {
    ROLE_VIEWER: {"read"},
    ROLE_EDITOR: {"read", "edit_draft", "create_keyword"},
    ROLE_APPROVER: {"read", "edit_draft", "create_keyword", "approve", "reject", "publish", "schedule"},
}

_warned_open_mode = False
# PyJWT correctly refuses an empty HMAC key. Open development mode never
# verifies bearer signatures, but the local token-issue endpoint still needs a
# syntactically valid signed token for UI/test convenience.
_OPEN_MODE_SIGNING_SECRET = "auto-post-open-mode-development-only"

# ---------------------------------------------------------------- revoked JTIs
# In-memory fallback when Redis is unavailable. Key: jti -> expiry epoch.
_revoked_memory: dict[str, float] = {}

# ---------------------------------------------------------------- issued JTIs
# Tracks every jti ever minted by THIS process, with its original
# `exp` epoch. Used by rotate_jwt_secrets() to flush all tokens
# signed with the old secret: the rotated jti's all need to be added
# to the revoked set, and we want the per-jti TTL to match each
# token's remaining lifetime (not the full default).
#
# Note: this is per-process. In multi-worker production, each worker
# tracks only the jti's it minted. A token minted on worker A and
# rotated on worker B would not be in worker B's _issued_jtis and
# therefore not get flushed locally. Rotation therefore fails closed
# unless the running topology is the explicitly supported single-process
# development mode; Redis revocation does not provide rotation coordination.
_issued_jtis: dict[str, float] = {}


def _jwt_secrets() -> list[str]:
    """Return the ordered list of JWT secrets for verification.

    Operator rotation: set JWT_SECRET to a comma-separated list where
    the FIRST entry is the primary (used for signing) and the rest are
    previous secrets still accepted for verification. Example:
        JWT_SECRET=new-secret,old-secret

    Segments are kept exact. Whitespace is invalid material, not formatting;
    startup validation rejects it in non-local environments and authentication
    must never drop it into an open-mode empty-secret path.
    """
    raw = get_settings().jwt_secret or ""
    # Also honour JWT_SECRET_FILE-loaded value which lands in jwt_secret
    # via the Settings validator — no extra file handling here.
    if not raw:
        return []
    try:
        return list(validate_jwt_secret_segments(raw))
    except ValueError:
        # Invalid non-empty configuration must never be treated as open mode.
        return []


def _primary_secret() -> str:
    secrets = _jwt_secrets()
    return secrets[0] if secrets else ""


def _redis_revocation_enabled() -> bool:
    """Use Redis only when an operator explicitly configured it in non-prod.

    Settings.redis_url retains a localhost default for backwards
    compatibility, but that default must not make every unit-test token
    verification wait on an unavailable daemon. Production startup separately
    requires an explicit REDIS_URL.
    """
    current = get_settings()
    return normalize_environment(current.env) in {"staging", "production"} or bool(os.environ.get("REDIS_URL"))


async def _redis_set_revoked(jti: str, ttl_seconds: int) -> bool:
    """Try to store the revoked jti in Redis. Return True on success,
    False if Redis is unavailable (caller should fall back to memory)."""
    if not _redis_revocation_enabled():
        return False
    try:
        from backend.app.core.redis import redis_client

        client = await redis_client.get_client()
        # Use SET with NX+EX so a double-revoke doesn't extend the TTL
        # beyond the original token's natural expiry.
        await client.set(f"revoked_jti:{jti}", "1", ex=ttl_seconds, nx=True)
        # Ensure TTL even if NX prevented the write (already revoked)
        # — the existing key already has the correct TTL from the
        # first revoke, so we don't need to touch it.
        return True
    except Exception as exc:  # Redis down, wrong URL, etc.
        logger.warning(
            "revoke_jti redis unavailable, using memory: %s",
            _redact_auth_exception(exc),
        )
        return False


async def _redis_is_revoked(jti: str) -> bool | None:
    """Check Redis for a revoked jti.

    Return True/False if Redis answered, None if Redis is unavailable
    (caller should consult the in-memory fallback).
    """
    if not _redis_revocation_enabled():
        return None
    try:
        from backend.app.core.redis import redis_client

        client = await redis_client.get_client()
        val = await client.exists(f"revoked_jti:{jti}")
        return bool(val)
    except Exception as exc:
        logger.warning("is_revoked redis unavailable: %s", _redact_auth_exception(exc))
        return None


def _memory_is_revoked(jti: str) -> bool:
    exp = _revoked_memory.get(jti)
    if exp is None:
        return False
    if exp < time.time():
        # Expired — natural TTL reached, purge to keep the dict bounded.
        _revoked_memory.pop(jti, None)
        return False
    return True


async def revoke_jti(jti: str, ttl_seconds: int) -> None:
    """Mark a jti as revoked until ttl_seconds elapses.

    Tries Redis first; falls back to the in-memory dict when Redis is
    unavailable so single-process dev and test still enforce revocation.
    """
    if not jti:
        return
    if ttl_seconds <= 0:
        ttl_seconds = 1
    ok = await _redis_set_revoked(jti, ttl_seconds)
    if not ok:
        _revoked_memory[jti] = time.time() + ttl_seconds


async def is_jti_revoked(jti: str) -> bool:
    """Return True if the jti has been revoked and not yet expired."""
    if not jti:
        return False
    # Memory check first — covers the fallback path and also catches
    # revocations that were written to Redis but are still in the
    # local dict (no extra round-trip needed).
    if _memory_is_revoked(jti):
        return True
    redis_answer = await _redis_is_revoked(jti)
    if redis_answer is True:
        return True
    if redis_answer is False:
        return False
    # Redis unavailable — we already checked memory above.
    return False


def clear_revoked_memory_for_tests() -> None:
    """Test helper: wipe the in-memory revocation table."""
    _revoked_memory.clear()


def clear_issued_jtis_for_tests() -> None:
    """Test helper: wipe the in-memory _issued_jtis table.

    Necessary because the table is per-process and persists across
    tests in the same pytest session. Without this, the second test
    to call rotate_jwt_secrets() sees jti's from the first test and
    fails the "0 flushed" assertion.
    """
    _issued_jtis.clear()


def _warn_open_mode() -> None:
    global _warned_open_mode
    if not _warned_open_mode:
        _warned_open_mode = True
        print(
            "[auth] WARNING: JWT_SECRET empty + ENV=development -> auth DISABLED "
            "(all requests act as approver). Set JWT_SECRET before exposing this API.",
            flush=True,
        )


def create_access_token(
    email: str,
    role: str,
    expires_minutes: int | None = None,
    tenant_id: str | None = None,
) -> str:
    if role not in ALL_ROLES:
        raise ValueError(f"unknown role: {role}")
    current = get_settings()
    if is_multi_tenant_mode(current):
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise ValueError("tenant_id is required in multi-tenant mode")
    expire = datetime.now(UTC) + timedelta(
        minutes=expires_minutes or current.access_token_expire_minutes
    )
    new_jti = uuid.uuid4().hex
    payload = {
        "sub": email,
        "role": role,
        "jti": new_jti,
        "exp": expire,
    }
    if tenant_id:
        payload["tenant_id"] = tenant_id
    secret = _primary_secret() or current.jwt_secret or _OPEN_MODE_SIGNING_SECRET
    # Track the jti locally so rotate_jwt_secrets() can flush it.
    # If rotate runs on a different worker, the Redis path is the
    # source of truth (see rotate_jwt_secrets).
    _issued_jtis[new_jti] = expire.timestamp()
    return jwt.encode(payload, secret, algorithm=current.jwt_algorithm)


def _expire_old_issued_jtis() -> int:
    """Drop jti's whose exp has passed. Returns count dropped.

    Called by rotate_jwt_secrets() before flushing so the in-memory
    set doesn't grow unbounded across long-running processes.
    """
    now = time.time()
    stale = [jti for jti, exp in _issued_jtis.items() if exp <= now]
    for jti in stale:
        _issued_jtis.pop(jti, None)
    return len(stale)


def _ensure_rotation_topology() -> None:
    """Allow rotation only where this process-local implementation converges."""
    current = get_settings()
    environment = normalize_environment(current.env)
    coordination = str(
        getattr(current, "jwt_rotation_coordination", "single_process") or ""
    ).strip().lower()
    if environment != "development":
        raise RuntimeError(
            "JWT rotation refused: process-local rotation cannot converge "
            "outside single-process development"
        )
    if coordination != "single_process":
        raise RuntimeError(
            "JWT rotation refused: no tested shared coordination mechanism is configured"
        )
    if not bool(getattr(current, "jwt_rotation_single_process_confirmed", False)):
        raise RuntimeError(
            "JWT rotation refused: explicit single-process topology confirmation is required"
        )
    for variable in ("WEB_CONCURRENCY", "UVICORN_WORKERS", "GUNICORN_WORKERS"):
        raw_count = os.environ.get(variable)
        if raw_count is None:
            continue
        try:
            process_count = int(raw_count)
        except ValueError as exc:
            raise RuntimeError(
                "JWT rotation refused: process topology is ambiguous"
            ) from exc
        if process_count != 1:
            raise RuntimeError(
                "JWT rotation refused: process-local rotation cannot converge "
                "with multiple API processes"
            )


async def rotate_jwt_secrets(
    new_primary: str,
    old_secrets: list[str] | None = None,
    revoke_all_issued: bool = True,
) -> int:
    """Rotate the JWT signing secret and flush all jti's minted under
    the previous primary.

    Contract (per spec):
      1. The new primary becomes the signing secret for any future
         create_access_token() call.
      2. Every jti in this process's _issued_jtis is added to the
         revoked set (Redis + memory fallback) with TTL = remaining
         lifetime, so existing in-flight tokens become invalid.
      3. Returns the count of jti's flushed.

    Multi-worker note: this process-local implementation does not
    converge across API workers. `_ensure_rotation_topology()` refuses
    non-development or multi-process topologies, so no cluster-wide
    rotation result is claimed. Redis-backed revocation remains useful
    for ordinary single-token revocation but is not rotation coordination.

    Idempotency: if new_primary equals the current primary AND
    no jti's were minted since the last rotation, this is a no-op
    and returns 0. That matches the operator's mental model of
    "rotation flushed N tokens".
    """
    validate_jwt_secret(new_primary)
    _ensure_rotation_topology()

    # 1. Drain expired jti's first so we don't flush dead ones.
    _expire_old_issued_jtis()

    # 2. Flush locally-tracked jti's. Each one becomes "revoked"
    #    with TTL = remaining token lifetime.
    now = time.time()
    flushed = 0
    if revoke_all_issued:
        for jti, exp in list(_issued_jtis.items()):
            ttl = max(1, int(exp - now))
            await revoke_jti(jti, ttl_seconds=ttl)
            flushed += 1
        # Local tracking is no longer needed for the rotated set
        # — they are now in the revoked set instead.
        _issued_jtis.clear()

    # 3. Update the primary secret through the live configuration object.
    #    directly because pydantic Settings are immutable by default
    #    (we don't want a reload chain here). The next create_access_token
    #    call will see the new value via _primary_secret() which reads
    #    the current JWT value at call time.
    #    old_secrets is accepted for operator clarity (the caller
    #    already knew what the old secret was) but is not stored
    #    — once we flush, no old tokens should be valid.
    from backend.app import config as cfg
    cfg.get_settings().jwt_secret = new_primary
    _ = old_secrets  # accepted for API clarity; not stored

    return flushed


def decode_token(token: str) -> dict:
    current = get_settings()
    raw_secret = current.jwt_secret or ""
    secrets = _jwt_secrets()
    if not secrets:
        environment = normalize_environment(current.env)
        if raw_secret or environment != "development" or is_multi_tenant_mode(current):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="invalid JWT secret configuration",
            )
        # No secret configured → open mode; nothing to verify.
        # Caller (get_current_user_from_token) already short-circuits
        # this path, but direct callers like tests still hit it.
        try:
            return jwt.decode(
                token, "", algorithms=[current.jwt_algorithm], options={"verify_signature": False}
            )
        except PyJWTError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="invalid token",
            ) from exc
    last_exc: PyJWTError | None = None
    for sec in secrets:
        try:
            return jwt.decode(token, sec, algorithms=[current.jwt_algorithm])
        except PyJWTError as exc:
            last_exc = exc
            continue
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="invalid token",
    ) from last_exc


class Principal:
    """Minimal authenticated user (contract: only `.email` is read by the API;
    role drives RBAC)."""

    def __init__(self, email: str, role: str, tenant_id: str | None = None) -> None:
        self.email = email
        self.role = role
        # tenant_id is None for the implicit "default" tenant in
        # single-tenant deployments. Multi-tenant mode mints tokens
        # with a non-null claim; queries scope on this field.
        self.tenant_id = tenant_id

    def has(self, permission: str) -> bool:
        return permission in ROLE_PERMISSIONS.get(self.role, set())


def _require_verified_identity_claims(claims: object) -> tuple[str, str]:
    """Require the identity and lifecycle claims used by authenticated APIs."""
    if not isinstance(claims, dict) or any(
        name not in claims for name in ("sub", "jti", "exp")
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="token missing required identity or lifecycle claims",
        )

    subject = claims["sub"]
    jti = claims["jti"]
    def invalid_text(value: object) -> bool:
        return (
            not isinstance(value, str)
            or not value
            or any(
                char.isspace() or unicodedata.category(char) in {"Cc", "Cf"}
                for char in value
            )
        )
    if invalid_text(subject):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="token has an invalid subject claim",
        )
    if invalid_text(jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="token has an invalid jti claim",
        )

    expiration = claims["exp"]
    if isinstance(expiration, bool) or not isinstance(expiration, (int, float)):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="token has an invalid expiration claim",
        )
    if not math.isfinite(float(expiration)):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="token has an invalid expiration claim",
        )
    return subject, jti


async def get_current_user_from_token(
    authorization: str | None = Header(default=None),
) -> Principal:
    """FastAPI dependency replacing graxia os `app.middleware.auth`."""
    current = get_settings()
    environment = normalize_environment(current.env)
    if not current.jwt_secret:
        if environment == "development" and not is_multi_tenant_mode(current):
            _warn_open_mode()
            return Principal(email="dev@local", role=ROLE_APPROVER)
        if is_multi_tenant_mode(current):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="multi-tenant mode requires verified JWT authentication",
            )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="JWT_SECRET not configured",
        )
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="missing Bearer token",
        )
    claims = decode_token(authorization.split(" ", 1)[1].strip())
    subject, jti = _require_verified_identity_claims(claims)
    if await is_jti_revoked(jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="token revoked",
        )
    role = claims.get("role", ROLE_VIEWER)
    if role not in ALL_ROLES:
        raise HTTPException(status_code=403, detail="forbidden")
    tenant_id = claims.get("tenant_id")
    if is_multi_tenant_mode(current):
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="tenant claim required in multi-tenant mode",
            )
        tenant_id = tenant_id.strip()
    return Principal(
        email=subject,
        role=role,
        tenant_id=tenant_id,
    )


async def get_optional_user(
    authorization: str | None = Header(default=None),
) -> Principal | None:
    """Like get_current_user_from_token but returns None on missing/bad
    token instead of raising. Use for endpoints that work both with and
    without auth (e.g. the /stats dashboard in single-tenant dev mode).
    """
    if is_multi_tenant_mode():
        return await get_current_user_from_token(authorization)
    if not authorization:
        return None
    if not authorization.lower().startswith("bearer "):
        return None
    try:
        return await get_current_user_from_token(authorization)
    except HTTPException:
        return None


def require_role(*roles: str, require_verified: bool = False):
    """Dependency factory: allow only listed roles (spec §2.1 decorator)."""

    async def _guard(
        user: Principal = Depends(get_current_user_from_token),
    ) -> Principal:
        if require_verified and not get_settings().jwt_secret:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="verified JWT required",
            )
        if user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="forbidden",
            )
        return user

    return _guard
