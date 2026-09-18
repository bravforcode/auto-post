"""Fail-closed guardrails for the controlled YouTube private pilot.

This module deliberately has no HTTP routes.  It is used by the CLI pipeline,
the Celery publish task, and cleanup task so one caller cannot opt out of a
safety check that another caller performs.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select

from backend.app.config import get_settings, is_multi_tenant_mode
from backend.app.tenant import require_task_tenant
from backend.models.social import PilotUpload

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


class PilotSafetyError(RuntimeError):
    """A requested action violates the pilot's non-negotiable controls."""


def pilot_enabled() -> bool:
    return bool(get_settings().pilot_mode)


def _resolve_pilot_tenant(tenant_id: str | None) -> str | None:
    """Require the caller/system tenant before any pilot DB work."""
    if is_multi_tenant_mode():
        return require_task_tenant(tenant_id)
    return None


def _tenant_clause(column: Any, tenant_id: str | None) -> Any:
    return column.is_(None) if tenant_id is None else column == tenant_id


def _asset_root() -> Path:
    settings = get_settings()
    raw = settings.pilot_test_asset_dir.strip()
    if not raw:
        raise PilotSafetyError("PILOT_TEST_ASSET_DIR is required when PILOT_MODE=true")
    root = Path(raw).expanduser().resolve(strict=False)
    if not root.is_dir():
        raise PilotSafetyError(f"PILOT_TEST_ASSET_DIR is not a mounted directory: {root}")
    return root


def validate_pilot_configuration() -> Path:
    """Return the allowlisted root after checking all launch-time invariants."""
    settings = get_settings()
    if not settings.pilot_mode:
        raise PilotSafetyError("pilot-only action requested while PILOT_MODE is disabled")
    if settings.youtube_privacy_status != "private":
        raise PilotSafetyError("pilot uploads require YOUTUBE_PRIVACY_STATUS=private")
    if settings.youtube_daily_upload_cap < 1:
        raise PilotSafetyError("YOUTUBE_DAILY_UPLOAD_CAP must be at least 1")
    if settings.pilot_retention_days < 1:
        raise PilotSafetyError("PILOT_RETENTION_DAYS must be at least 1")
    if not settings.pilot_metadata_marker.strip():
        raise PilotSafetyError("PILOT_METADATA_MARKER must not be empty")
    return _asset_root()


def allowed_asset_path(raw_path: str | Path, *, require_file: bool = True) -> Path:
    """Resolve *raw_path* and prove it cannot escape the pilot asset mount."""
    root = validate_pilot_configuration()
    path = Path(raw_path).expanduser()
    if ".." in path.parts:
        raise PilotSafetyError(f"pilot asset path traversal is not allowed: {raw_path!r}")
    unresolved = path if path.is_absolute() else root / path
    # Do not accept an absolute path that only reaches the mount through an
    # external symlink.  The caller must name an asset below the mounted root.
    if path.is_absolute() and not unresolved.is_relative_to(root):
        raise PilotSafetyError(f"pilot asset is outside PILOT_TEST_ASSET_DIR: {raw_path!r}")
    candidate = unresolved.resolve(strict=False)
    if not candidate.is_relative_to(root):
        raise PilotSafetyError(f"pilot asset escapes PILOT_TEST_ASSET_DIR: {raw_path!r}")
    try:
        relative = unresolved.relative_to(root)
    except ValueError as exc:
        raise PilotSafetyError(f"pilot asset is outside PILOT_TEST_ASSET_DIR: {raw_path!r}") from exc
    cursor = root
    for component in relative.parts:
        cursor /= component
        if cursor.is_symlink():
            raise PilotSafetyError(f"pilot asset contains a symlink: {raw_path!r}")
    if require_file and not candidate.is_file():
        raise PilotSafetyError(f"pilot asset is not a regular file: {candidate}")
    return candidate


def asset_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as asset:
        for block in iter(lambda: asset.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def pilot_title(title: str) -> str:
    marker = get_settings().pilot_metadata_marker.strip()
    prefix = f"[{marker}]"
    clean = " ".join(title.split()) or "Private test asset"
    if clean.startswith(prefix):
        return clean[:100]
    return f"{prefix} {clean}"[:100]


def pilot_description(description: str) -> str:
    marker = get_settings().pilot_metadata_marker.strip()
    token = f"[{marker}]"
    clean = description.strip()
    return clean if token in clean else f"{clean}\n\n{token}".strip()


async def _enqueue_count(
    session: "AsyncSession",
    upload_day: date,
    tenant_id: str | None,
) -> int:
    result = await session.scalar(
        select(func.count(PilotUpload.id)).where(
            PilotUpload.upload_day == upload_day,
            PilotUpload.status != "deleted",
            _tenant_clause(PilotUpload.tenant_id, tenant_id),
        )
    )
    return int(result or 0)


async def _lock_upload_day(
    session: "AsyncSession",
    upload_day: date,
    tenant_id: str | None,
) -> None:
    """Serialize cap decisions for one UTC day on PostgreSQL.

    Row locks alone do not protect an empty result set under READ COMMITTED.
    PostgreSQL advisory transaction locks do; SQLite keeps the lightweight row
    lock for development/test fixtures where only one scheduler is supported.
    """
    bind = session.get_bind()
    if bind.dialect.name == "postgresql":
        await session.execute(
            select(func.pg_advisory_xact_lock(731_227, upload_day.toordinal()))
        )
        return
    await session.execute(
        select(PilotUpload.id)
        .where(
            PilotUpload.upload_day == upload_day,
            _tenant_clause(PilotUpload.tenant_id, tenant_id),
        )
        .with_for_update()
    )


async def assert_enqueue_capacity(
    session: "AsyncSession",
    upload_day: date | None = None,
    *,
    tenant_id: str | None = None,
) -> None:
    """Reject a fifth pilot asset before it receives an approval-ready row."""
    settings = get_settings()
    task_tenant_id = _resolve_pilot_tenant(tenant_id)
    day = upload_day or datetime.now(UTC).date()
    await _lock_upload_day(session, day, task_tenant_id)
    if await _enqueue_count(session, day, task_tenant_id) >= settings.youtube_daily_upload_cap:
        raise PilotSafetyError(
            f"YouTube pilot daily cap ({settings.youtube_daily_upload_cap}) reached for {day.isoformat()}"
        )


async def create_pilot_record(
    session: "AsyncSession",
    *,
    reel_id: str,
    source_asset: str | Path,
    caption: str,
    tenant_id: str | None = None,
) -> PilotUpload:
    """Create (or return) an allowlisted pilot record and reserve its daily slot."""
    task_tenant_id = _resolve_pilot_tenant(tenant_id)
    asset = allowed_asset_path(source_asset)
    existing = await session.scalar(
        select(PilotUpload).where(
            PilotUpload.source_asset == str(asset),
            _tenant_clause(PilotUpload.tenant_id, task_tenant_id),
        )
    )
    if existing is not None:
        return existing
    today = datetime.now(UTC).date()
    await assert_enqueue_capacity(session, today, tenant_id=task_tenant_id)
    settings = get_settings()
    record = PilotUpload(
        reel_id=reel_id,
        tenant_id=task_tenant_id,
        source_asset=str(asset),
        asset_sha256=asset_sha256(asset),
        upload_day=today,
        title=pilot_title(caption),
        metadata_marker=settings.pilot_metadata_marker.strip(),
        status="created",
        expires_at=datetime.now(UTC) + timedelta(days=settings.pilot_retention_days),
    )
    session.add(record)
    await session.flush()
    return record


async def get_pilot_record(
    session: "AsyncSession",
    reel_id: str,
    *,
    tenant_id: str | None = None,
) -> PilotUpload | None:
    task_tenant_id = _resolve_pilot_tenant(tenant_id)
    return await session.scalar(
        select(PilotUpload).where(
            PilotUpload.reel_id == reel_id,
            _tenant_clause(PilotUpload.tenant_id, task_tenant_id),
        )
    )


async def ensure_publish_allowed(
    session: "AsyncSession",
    reel_id: str,
    clip_path: str,
    *,
    tenant_id: str | None = None,
) -> PilotUpload:
    """Re-check allowlist, approval, content fingerprint, and cap at publish time."""
    task_tenant_id = _resolve_pilot_tenant(tenant_id)
    validate_pilot_configuration()
    record = await get_pilot_record(session, reel_id, tenant_id=task_tenant_id)
    if record is None:
        raise PilotSafetyError("pilot publish requires a pilot_uploads record")
    if record.status == "published_private" and record.youtube_video_id:
        return record
    if record.status != "approved":
        raise PilotSafetyError(f"pilot record is not approved (current: {record.status!r})")
    asset = allowed_asset_path(clip_path)
    if str(asset) != record.source_asset or asset_sha256(asset) != record.asset_sha256:
        raise PilotSafetyError("pilot asset changed after approval; create a new pilot record")

    today = datetime.now(UTC).date()
    await _lock_upload_day(session, today, task_tenant_id)
    cap = get_settings().youtube_daily_upload_cap
    if record.upload_day != today:
        # A review can carry past midnight. Move its reservation to the actual
        # publish day while holding that day's advisory lock, otherwise four
        # stale approved records plus four new ones could publish on one day.
        if await _enqueue_count(session, today, task_tenant_id) >= cap:
            raise PilotSafetyError(
                f"YouTube pilot daily cap ({cap}) reached for {today.isoformat()}"
            )
        record.upload_day = today
        await session.flush()
    elif await _enqueue_count(session, today, task_tenant_id) > cap:
        # This should be unreachable through create_pilot_record(), but refuse
        # publication rather than normalize an externally-created overflow.
        raise PilotSafetyError(
            f"YouTube pilot daily cap ({cap}) reached for {today.isoformat()}"
        )
    return record
