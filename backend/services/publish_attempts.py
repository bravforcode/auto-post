"""Atomic outbox-style claims for social provider dispatches."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database import AsyncSessionLocal
from backend.content_engine_service import (
    sanitize_persisted_error_text,
    sanitize_persisted_payload,
    sanitize_receipt_id,
)
from backend.models.publish_attempt import PublishAttempt


PUBLISH_ATTEMPT_LEASE_SECONDS = 15 * 60
PUBLISH_DISPATCH_LEASE_SECONDS = 5 * 60
_RESPONSE_METADATA_KEYS = frozenset(
    {
        "ok",
        "status",
        "category",
        "http_status",
        "external_id",
        "id",
        "publish_id",
        "video_id",
        "provider",
        "ig",
        "fb",
        "tiktok",
        "youtube",
        "idempotent",
    }
)


def _safe_response_metadata(value: Any) -> dict[str, Any]:
    """Persist only known receipt fields, after bounded recursive redaction."""
    if not isinstance(value, dict):
        return {}
    safe_values: dict[str, Any] = {}
    bool_keys = {"ok", "ig", "fb", "tiktok", "youtube", "idempotent"}
    status_values = {
        "dispatching",
        "running",
        "succeeded",
        "partial",
        "failed",
        "manual_required",
    }
    category_values = {"ok", "auth", "rate", "retry", "input", "unknown"}
    provider_values = {"facebook", "instagram", "tiktok", "youtube"}
    id_keys = {"external_id", "id", "publish_id", "video_id"}
    for key, item in value.items():
        if not isinstance(key, str) or key not in _RESPONSE_METADATA_KEYS:
            continue
        if key in bool_keys and isinstance(item, bool):
            safe_values[key] = item
        elif key == "http_status" and isinstance(item, int) and not isinstance(item, bool) and 100 <= item <= 599:
            safe_values[key] = item
        elif key == "category" and isinstance(item, str) and item.lower() in category_values:
            safe_values[key] = item.lower()
        elif key == "status" and isinstance(item, str) and item in status_values:
            safe_values[key] = item
        elif key == "provider" and isinstance(item, str) and item.lower() in provider_values:
            safe_values[key] = item.lower()
        elif key in id_keys:
            candidate = sanitize_receipt_id(item)
            if candidate is not None:
                safe_values[key] = candidate
    safe = sanitize_persisted_payload(safe_values)
    if not isinstance(safe, dict):
        return {}
    # The generic payload sanitizer intentionally redacts long material.  ID
    # fields have already passed the stricter receipt-ID validator above, so
    # retain their canonical value rather than persisting a redaction marker.
    for key in id_keys:
        if key in safe_values:
            safe[key] = safe_values[key]
    return safe


def _publish_error_category(error_code: str | None, status: str) -> str:
    """Map an internal attempt code to the only safe persisted message set."""
    code = str(error_code or "").upper()
    if "PROVIDER" in code or "PARTIAL" in code:
        return "provider_rejected"
    if "BROKER" in code or "DISPATCH" in code:
        return "dispatch_failed"
    if "LEASE" in code or "TIMEOUT" in code:
        return "operation_timeout"
    if status == "manual_required":
        return "operation_failed"
    return "operation_failed"


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _running_attempt_is_stale(row: PublishAttempt, now: datetime) -> bool:
    expires = _as_utc(row.lease_expires_at)
    if row.status != "running":
        return False
    if expires is not None:
        return expires <= now
    # Rows created before lease metadata was introduced are recoverable once
    # their start time is outside the same bounded window. A missing start time
    # is legacy state too, so it is safe to surface it for explicit replay.
    started = _as_utc(row.started_at)
    return started is None or started + timedelta(seconds=PUBLISH_ATTEMPT_LEASE_SECONDS) <= now


def _dispatch_attempt_is_stale(row: PublishAttempt, now: datetime) -> bool:
    if row.status != "dispatching":
        return False
    expires = _as_utc(row.lease_expires_at)
    if expires is not None:
        return expires <= now
    created = _as_utc(row.created_at)
    return created is None or created + timedelta(seconds=PUBLISH_DISPATCH_LEASE_SECONDS) <= now


def _attempt_is_stale(row: PublishAttempt, now: datetime) -> bool:
    return _dispatch_attempt_is_stale(row, now) or _running_attempt_is_stale(row, now)


@dataclass(frozen=True)
class PublishDispatchClaim:
    attempt_id: str
    idempotency_key: str
    dispatch: bool
    status: str
    attempt_count: int


@dataclass(frozen=True)
class PublishAttemptStart:
    attempt_id: str
    started: bool
    status: str


def classify_provider_outcome(
    *,
    external_ids: list[str | None] | tuple[str | None, ...],
    provider_error: bool,
) -> str:
    """Classify a multi-provider publish without erasing a partial receipt.

    A provider receipt is durable evidence that at least one side effect
    happened.  A later exception must therefore become ``partial`` rather
    than ``failed`` so a replay can skip providers that already returned an
    external id.  A clean run with no configured provider is actionable but
    not a provider failure, so it is represented as ``manual_required``.
    """
    has_receipt = any(bool(value) for value in external_ids)
    if provider_error:
        return "partial" if has_receipt else "failed"
    return "succeeded" if has_receipt else "manual_required"


def _key(entity_type: str, entity_id: str, provider: str) -> str:
    return f"{entity_type}:{entity_id}:{provider}"


def _claim_result(row: PublishAttempt, dispatch: bool) -> PublishDispatchClaim:
    return PublishDispatchClaim(
        attempt_id=row.id,
        idempotency_key=row.idempotency_key,
        dispatch=dispatch,
        status=row.status,
        attempt_count=int(row.attempt_count or 1),
    )


async def _claim(
    db: AsyncSession,
    entity_type: str,
    entity_id: str,
    provider: str,
    *,
    request_fingerprint: str | None = None,
) -> PublishDispatchClaim:
    key = _key(entity_type, entity_id, provider)
    row = (await db.execute(
        select(PublishAttempt).where(PublishAttempt.idempotency_key == key)
    )).scalar_one_or_none()
    now = datetime.now(UTC)
    if row is not None:
        if row.status in {"dispatching", "running", "succeeded", "partial", "manual_required"} and not _attempt_is_stale(row, now):
            # This branch did not mutate the caller's session.  Rolling back
            # here expires ``row`` under SQLAlchemy's async session and makes
            # the result accessor attempt implicit IO outside a greenlet.
            # Leave the transaction untouched; the caller owns its session.
            return _claim_result(row, False)
        row.status = "dispatching"
        row.attempt_count = int(row.attempt_count or 0) + 1
        row.request_fingerprint = request_fingerprint
        row.error_code = None
        row.error_message = None
        row.completed_at = None
        row.lease_expires_at = now + timedelta(seconds=PUBLISH_DISPATCH_LEASE_SECONDS)
        row.updated_at = now
        await db.commit()
        return _claim_result(row, True)
    row = PublishAttempt(
        id=str(uuid.uuid4()),
        entity_type=entity_type,
        entity_id=entity_id,
        provider=provider,
        idempotency_key=key,
        status="dispatching",
        attempt_count=1,
        request_fingerprint=request_fingerprint,
        lease_expires_at=now + timedelta(seconds=PUBLISH_DISPATCH_LEASE_SECONDS),
    )
    db.add(row)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        row = (await db.execute(
            select(PublishAttempt).where(PublishAttempt.idempotency_key == key)
        )).scalar_one()
        return _claim_result(row, False)
    return _claim_result(row, True)


async def claim_publish_dispatch(
    entity_type: str,
    entity_id: str,
    provider: str,
    *,
    request_fingerprint: str | None = None,
    db: AsyncSession | None = None,
) -> PublishDispatchClaim:
    if db is not None:
        return await _claim(
            db,
            entity_type,
            entity_id,
            provider,
            request_fingerprint=request_fingerprint,
        )
    async with AsyncSessionLocal() as session:
        return await _claim(
            session,
            entity_type,
            entity_id,
            provider,
            request_fingerprint=request_fingerprint,
        )


async def start_publish_attempt(
    attempt_id: str,
    *,
    db: AsyncSession,
) -> bool:
    row = (await db.execute(
        select(PublishAttempt).where(PublishAttempt.id == attempt_id)
    )).scalar_one_or_none()
    if row is None:
        return False
    now = datetime.now(UTC)
    if _attempt_is_stale(row, now):
        claimed = await _claim(
            db,
            row.entity_type,
            row.entity_id,
            row.provider,
        )
        if claimed.dispatch:
            row = (await db.execute(
                select(PublishAttempt).where(PublishAttempt.id == attempt_id)
            )).scalar_one()
    if row.status == "dispatching":
        row.status = "running"
        row.started_at = now
        row.lease_expires_at = now + timedelta(seconds=PUBLISH_ATTEMPT_LEASE_SECONDS)
        await db.commit()
        return True
    return row.status == "running"


async def begin_publish_attempt(
    entity_type: str,
    entity_id: str,
    provider: str,
    *,
    db: AsyncSession,
    request_fingerprint: str | None = None,
) -> PublishAttemptStart:
    """Return the single provider attempt a task is allowed to execute."""
    key = _key(entity_type, entity_id, provider)
    row = (await db.execute(
        select(PublishAttempt).where(PublishAttempt.idempotency_key == key)
    )).scalar_one_or_none()
    if row is None:
        await _claim(
            db,
            entity_type,
            entity_id,
            provider,
            request_fingerprint=request_fingerprint,
        )
        row = (await db.execute(
            select(PublishAttempt).where(PublishAttempt.idempotency_key == key)
        )).scalar_one()
    now = datetime.now(UTC)
    if row.status == "failed" or _attempt_is_stale(row, now):
        claimed = await _claim(
            db,
            entity_type,
            entity_id,
            provider,
            request_fingerprint=request_fingerprint,
        )
        if claimed.dispatch:
            row = (await db.execute(
                select(PublishAttempt).where(PublishAttempt.id == claimed.attempt_id)
            )).scalar_one()
    if row.status == "dispatching":
        row.status = "running"
        row.started_at = now
        row.lease_expires_at = now + timedelta(seconds=PUBLISH_ATTEMPT_LEASE_SECONDS)
        await db.commit()
        return PublishAttemptStart(row.id, True, row.status)
    return PublishAttemptStart(row.id, False, row.status)


async def finish_publish_attempt(
    attempt_id: str,
    *,
    status: str,
    db: AsyncSession,
    external_id: str | None = None,
    response_metadata: dict[str, Any] | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
) -> None:
    if status not in {"succeeded", "partial", "failed", "manual_required"}:
        raise ValueError(f"invalid publish attempt status: {status}")
    row = (await db.execute(
        select(PublishAttempt).where(PublishAttempt.id == attempt_id)
    )).scalar_one_or_none()
    if row is None:
        return
    safe_external_id = (
        sanitize_receipt_id(external_id)
        if external_id is not None
        else sanitize_receipt_id(row.external_id)
    )
    invalid_external_id = external_id is not None and safe_external_id is None
    if invalid_external_id and status in {"succeeded", "partial"}:
        status = "manual_required"
        error_code = error_code or "INVALID_EXTERNAL_ID"
        error_message = error_message or "provider receipt rejected"
    row.status = status
    row.external_id = safe_external_id
    row.response_metadata = _safe_response_metadata(response_metadata)
    row.error_code = error_code
    row.error_message = (
        sanitize_persisted_error_text(
            error_message,
            default_code=_publish_error_category(error_code, status),
        )
        if error_message
        else None
    )
    row.completed_at = datetime.now(UTC)
    row.lease_expires_at = None
    row.updated_at = datetime.now(UTC)
    await db.commit()
