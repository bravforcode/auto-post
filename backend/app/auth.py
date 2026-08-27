"""
Auth + RBAC — spec §2.1: roles viewer/editor/approver, JWT via python-jose.

Contract satisfied (was app.middleware.auth):
    get_current_user_from_token -> FastAPI dependency returning User (.email)

Modes:
    JWT_SECRET set            -> strict: Bearer JWT required, role from claim.
    JWT_SECRET empty + ENV=development -> OPEN MODE: dev@local/approver,
        prints a one-time warning. NEVER run exposed like this.
"""
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import Depends, Header, HTTPException, status
from jose import JWTError, jwt

from backend.app.config import settings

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
    payload = {
        "sub": email,
        "role": role,
        "jti": uuid.uuid4().hex,
        "exp": expire,
    }
    if tenant_id:
        payload["tenant_id"] = tenant_id
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"invalid token: {exc}",
        ) from exc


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
        return get_current_user_from_token(authorization)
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
