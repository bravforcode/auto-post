"""Centralized bounded, tenant-attributed audit-row construction."""

from __future__ import annotations

from typing import Any

from backend.app.config import is_multi_tenant_mode
from backend.content_engine_service import sanitize_audit_note
from backend.models.social import ApprovalAuditLog


_ENTITY_TABLES = {
    "keyword": "content_keywords",
    "article": "content_articles",
    "affiliate_program": "affiliate_programs",
    "social_post": "social_posts",
    "reel": "reels_queue",
    "pilot_upload": "pilot_uploads",
    "video_analysis": "video_analysis_jobs",
    "video_analysis_run": "video_analysis_runs",
}


def build_audit_log(
    *,
    tenant_id: str | None,
    entity_type: str,
    entity_id: str,
    action: str,
    from_status: str | None,
    to_status: str | None,
    actor_email: str | None,
    review_notes: Any = None,
) -> ApprovalAuditLog:
    """Build every audit row through one tenant and redaction boundary."""
    normalized_tenant = tenant_id.strip() if isinstance(tenant_id, str) else None
    if is_multi_tenant_mode() and not normalized_tenant:
        raise RuntimeError("tenant context required for audit write")
    return ApprovalAuditLog(
        tenant_id=normalized_tenant,
        entity_type=str(entity_type)[:30],
        entity_id=str(entity_id)[:36],
        action=str(action)[:30],
        from_status=str(from_status)[:20] if from_status is not None else None,
        to_status=str(to_status)[:20] if to_status is not None else None,
        actor_email=str(actor_email)[:255] if actor_email is not None else None,
        review_notes=sanitize_audit_note(review_notes),
    )


def write_audit_log(
    db: Any,
    *,
    tenant_id: str | None,
    entity_type: str,
    entity_id: str,
    action: str,
    from_status: str | None,
    to_status: str | None,
    actor_email: str | None,
    review_notes: Any = None,
    entity: Any | None = None,
) -> ApprovalAuditLog:
    """Validate attribution, build a bounded row, and add it to ``db``."""
    normalized_tenant = tenant_id.strip() if isinstance(tenant_id, str) else None
    if entity is not None:
        entity_tenant = getattr(entity, "tenant_id", None)
        entity_tenant = (
            entity_tenant.strip() if isinstance(entity_tenant, str) else None
        )
        if entity_tenant != normalized_tenant:
            raise RuntimeError("audit entity tenant does not match audit tenant")
        if str(getattr(entity, "id", "")) != str(entity_id):
            raise RuntimeError("audit entity id does not match audit entity")
        expected_table = _ENTITY_TABLES.get(entity_type)
        if expected_table and getattr(entity, "__tablename__", None) != expected_table:
            raise RuntimeError("audit entity type does not match audit entity")
    row = build_audit_log(
        tenant_id=normalized_tenant,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        from_status=from_status,
        to_status=to_status,
        actor_email=actor_email,
        review_notes=review_notes,
    )
    db.add(row)
    return row
