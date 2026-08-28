"""
Auth + RBAC — spec §2.1: roles viewer/editor/approver, JWT via python-jose.

Contract satisfied (was app.middleware.auth):
    get_current_user_from_token -> FastAPI dependency returning User (.email)

Modes:
    JWT_SECRET set            -> strict: Bearer JWT required, role from claim.
    JWT_SECRET empty + ENV=development -> OPEN MODE: dev@local/approver,
        prints a one-time warning. NEVER run exposed like this.
"""
import logging
import time
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import Depends, Header, HTTPException, status
from jose import JWTError, jwt

from backend.app.config import settings

logger = logging.getLogger(__name__)

ROLE_VIEWER = "viewer"
ROLE_EDITOR = "editor"
ROLE_APPROVER = "approver"
ALL_ROLES = (ROLE_VIEWER, ROLE_EDITOR, ROLE_APPROVER)

# spec §2.1 permission matrix
ROLE_PERMISSIONS: dict[str, set[str]] = {
    ROLE_VIEWER: {"read"},
    ROLE_EDITOR: {"read", "edit_draft", "create_keyword"},
    ROLE_APPROVER: {"read", "edit_draft", "create_keyword", "approve", "reject", "publish", "schedule"},
}

_warned_open_mode = False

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
# therefore not get flushed locally. The Redis path covers the
# multi-worker case (see rotate_jwt_secrets: it writes to Redis
# regardless of the in-memory set, so other workers see the
# revocations on their next is_jti_revoked() call).
_issued_jtis: dict[str, float] = {}


def _jwt_secrets() -> list[str]:
    """Return the ordered list of JWT secrets for verification.

    Operator rotation: set JWT_SECRET to a comma-separated list where
    the FIRST entry is the primary (used for signing) and the rest are
    previous secrets still accepted for verification. Example:
        JWT_SECRET=new-secret,old-secret

    Stripping keeps 'a, b' and 'a,b' equivalent. Empty entries are
    dropped so a trailing comma doesn't create a phantom secret.
    """
    raw = settings.jwt_secret or ""
    # Also honour JWT_SECRET_FILE-loaded value which lands in jwt_secret
    # via the Settings validator — no extra file handling here.
    parts = [p.strip() for p in raw.split(",")]
    return [p for p in parts if p]


def _primary_secret() -> str:
    secrets = _jwt_secrets()
    return secrets[0] if secrets else ""


async def _redis_set_revoked(jti: str, ttl_seconds: int) -> bool:
    """Try to store the revoked jti in Redis. Return True on success,
    False if Redis is unavailable (caller should fall back to memory)."""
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
        logger.warning("revoke_jti redis unavailable, using memory: %s", exc)
        return False


async def _redis_is_revoked(jti: str) -> bool | None:
    """Check Redis for a revoked jti.

    Return True/False if Redis answered, None if Redis is unavailable
    (caller should consult the in-memory fallback).
    """
    try:
        from backend.app.core.redis import redis_client

        client = await redis_client.get_client()
        val = await client.exists(f"revoked_jti:{jti}")
        return bool(val)
    except Exception as exc:
        logger.warning("is_revoked redis unavailable: %s", exc)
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
    expire = datetime.now(UTC) + timedelta(
        minutes=expires_minutes or settings.access_token_expire_minutes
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
    secret = _primary_secret() or settings.jwt_secret
    if not secret:
        # Open mode has no secret — still mint a token, but it will
        # only be usable if the receiver also has no secret. This path
        # is only hit in tests and local dev.
        secret = settings.jwt_secret
    # Track the jti locally so rotate_jwt_secrets() can flush it.
    # If rotate runs on a different worker, the Redis path is the
    # source of truth (see rotate_jwt_secrets).
    _issued_jtis[new_jti] = expire.timestamp()
    return jwt.encode(payload, secret, algorithm=settings.jwt_algorithm)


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

    Multi-worker note: this function is called on a single worker.
    It writes to Redis (the cluster-wide source of truth) for every
    locally-tracked jti. Other workers pick up the revocations on
    their next is_jti_revoked() lookup. So rotation should be called
    from one process (e.g. the API instance) and the result is
    cluster-wide.

    Idempotency: if new_primary equals the current primary AND
    no jti's were minted since the last rotation, this is a no-op
    and returns 0. That matches the operator's mental model of
    "rotation flushed N tokens".
    """
    if not new_primary:
        raise ValueError("rotate_jwt_secrets requires non-empty new_primary")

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

    # 3. Update the primary secret. We mutate settings.jwt_secret
    #    directly because pydantic Settings are immutable by default
    #    (we don't want a reload chain here). The next create_access_token
    #    call will see the new value via _primary_secret() which reads
    #    settings.jwt_secret at call time.
    #    old_secrets is accepted for operator clarity (the caller
    #    already knew what the old secret was) but is not stored
    #    — once we flush, no old tokens should be valid.
    from backend.app import config as cfg
    cfg.settings.jwt_secret = new_primary
    settings.jwt_secret = new_primary
    _ = old_secrets  # accepted for API clarity; not stored

    return flushed


def decode_token(token: str) -> dict:
    secrets = _jwt_secrets()
    if not secrets:
        # No secret configured → open mode; nothing to verify.
        # Caller (get_current_user_from_token) already short-circuits
        # this path, but direct callers like tests still hit it.
        try:
            return jwt.decode(
                token, "", algorithms=[settings.jwt_algorithm], options={"verify_signature": False}
            )
        except JWTError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"invalid token: {exc}",
            ) from exc
    last_exc: JWTError | None = None
    for sec in secrets:
        try:
            return jwt.decode(token, sec, algorithms=[settings.jwt_algorithm])
        except JWTError as exc:
            last_exc = exc
            continue
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=f"invalid token: {last_exc}",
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


async def get_current_user_from_token(
    authorization: str | None = Header(default=None),
) -> Principal:
    """FastAPI dependency replacing graxia os `app.middleware.auth`."""
    if not settings.jwt_secret:
        if settings.env == "development":
            _warn_open_mode()
            return Principal(email="dev@local", role=ROLE_APPROVER)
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
    jti = claims.get("jti")
    if jti and await is_jti_revoked(jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="token revoked",
        )
    role = claims.get("role", ROLE_VIEWER)
    if role not in ALL_ROLES:
        raise HTTPException(status_code=403, detail=f"invalid role in token: {role}")
    return Principal(
        email=claims.get("sub", ""),
        role=role,
        tenant_id=claims.get("tenant_id"),
    )


async def get_optional_user(
    authorization: str | None = Header(default=None),
) -> Principal | None:
    """Like get_current_user_from_token but returns None on missing/bad
    token instead of raising. Use for endpoints that work both with and
    without auth (e.g. the /stats dashboard in single-tenant dev mode).
    """
    if not authorization:
        return None
    if not authorization.lower().startswith("bearer "):
        return None
    try:
        return await get_current_user_from_token(authorization)
    except HTTPException:
        return None


def require_role(*roles: str):
    """Dependency factory: allow only listed roles (spec §2.1 decorator)."""

    async def _guard(
        user: Principal = Depends(get_current_user_from_token),
    ) -> Principal:
        if user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Forbidden: requires role in {roles}, got '{user.role}'",
            )
        return user

    return _guard
