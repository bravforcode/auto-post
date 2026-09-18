"""Multi-tenancy helper — scope SQLAlchemy queries by tenant_id.

Tenant policy:
- Single-tenant deployments: tenant_id is NULL everywhere; queries
  match rows by `tenant_id IS NULL`. No operator action required.
- Multi-tenant deployments: every business row carries a non-null
  tenant_id matching the user's JWT claim. Missing context, ambiguous
  queries, and mismatched inserts fail closed.

The helper module lets API code stay tenant-aware with one import:

    from backend.app.tenant import scoped_query, scope_insert
    q = scoped_query(db, current_user, select(ContentArticle))
    new_article = scope_insert(current_user, ContentArticle(...))

``TENANT_MODE=single`` preserves the documented single-tenant NULL-tenant
behavior. ``TENANT_MODE=multi`` is authoritative and keeps the helpers
mandatory even when the deprecated ``ENABLE_TENANT_SCOPING`` flag is false.
When no explicit mode is set, the legacy boolean remains a development
compatibility inference. Staging/production must choose ``TENANT_MODE``.
"""
from __future__ import annotations

from fastapi import HTTPException, status
from typing import Any, TypeVar

from sqlalchemy import Select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.schema import Table
from sqlalchemy.sql import visitors
from sqlalchemy.sql.selectable import Join, SelectBase

from backend.app.auth import Principal
from backend.app.config import is_multi_tenant_mode

T = TypeVar("T")


class TenantContextError(RuntimeError):
    """A tenant-scoped operation lacks an unambiguous tenant context."""


def is_enabled() -> bool:
    """Return whether the current deployment is multi-tenant."""
    return is_multi_tenant_mode()


def _require_user_tenant(user: Principal | None) -> str:
    tenant_id = getattr(user, "tenant_id", None)
    if not isinstance(tenant_id, str) or not tenant_id.strip():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="tenant context required in multi-tenant mode",
        )
    return tenant_id.strip()


def require_task_tenant(tenant_id: str | None = None) -> str | None:
    """Require an explicit task tenant when tenant isolation is enabled."""
    if not is_enabled():
        return None
    if not isinstance(tenant_id, str) or not tenant_id.strip():
        raise TenantContextError(
            "tenant context required for multi-tenant task"
        )
    return tenant_id.strip()


def resolve_task_tenant_id(
    tenant_id: str | None = None,
    *,
    default_tenant_id: str | None = None,
) -> str | None:
    """Resolve an explicit queue value or the configured system tenant."""
    candidate = default_tenant_id if tenant_id is None else tenant_id
    return require_task_tenant(candidate)


def resolve_maintenance_tenant_id(
    tenant_id: str | None = None,
    *,
    system_maintenance: bool = False,
    default_tenant_id: str | None = None,
) -> str | None:
    """Require an explicit tenant or an explicitly authorized system tenant."""
    if not is_enabled():
        return None
    if system_maintenance:
        if tenant_id is not None:
            raise TenantContextError(
                "maintenance scope cannot combine tenant and system tenant"
            )
        return require_task_tenant(default_tenant_id)
    return require_task_tenant(tenant_id)


def scoped_query(db: AsyncSession, user: Principal | None, stmt: Select) -> Select:
    """Apply a mandatory tenant filter in multi-tenant mode."""
    if not is_enabled():
        return stmt
    tenant_id = _require_user_tenant(user)
    if not isinstance(stmt, Select):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="tenant-scoped query has an unverified statement source",
        )
    if any(
        node is not stmt and isinstance(node, SelectBase)
        for node in visitors.iterate(stmt)
    ):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="tenant-scoped query contains an unverified nested select",
        )
    final_froms = stmt.get_final_froms()
    if any(isinstance(from_clause, Join) for from_clause in final_froms):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="tenant-scoped query contains an unverified join",
        )
    if any(not isinstance(from_clause, Table) for from_clause in final_froms):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="tenant-scoped query contains an unverified FROM clause",
        )
    # Every ORM entity in a multi-select must be tenant-bearing and receive
    # its own predicate. Never scope only the first entity in the statement.
    tenant_columns = []
    for description in stmt.column_descriptions:
        model = description.get("entity")
        if model is None:
            continue
        tenant_column = getattr(model, "tenant_id", None)
        if tenant_column is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="tenant-scoped query contains an entity without tenant_id",
            )
        if not any(tenant_column is column for column in tenant_columns):
            tenant_columns.append(tenant_column)
    if tenant_columns:
        if len(final_froms) != len(tenant_columns):
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="tenant-scoped query contains unverified FROM sources",
            )
        return stmt.where(*(column == tenant_id for column in tenant_columns))

    # Aggregate selects may have no ORM entity but still have one unambiguous
    # direct tenant-bearing table. Aliases, subqueries, and other composite
    # FROM clauses are not provably single-tenant here, so fail closed.
    candidates = []
    for from_clause in final_froms:
        columns = getattr(from_clause, "c", None)
        column = getattr(columns, "tenant_id", None)
        if column is not None:
            candidates.append(column)
    if len(candidates) != 1:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="tenant-scoped query has no unambiguous tenant column",
        )
    return stmt.where(candidates[0] == tenant_id)


def scope_insert(user: Principal, model_instance: Any) -> Any:
    """Stamp a missing tenant or reject an explicit tenant mismatch."""
    if not is_enabled():
        return model_instance
    tenant_id = _require_user_tenant(user)
    if not hasattr(model_instance, "tenant_id"):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="tenant-scoped insert has no tenant_id column",
        )
    existing_tenant_id = getattr(model_instance, "tenant_id", None)
    if existing_tenant_id is None:
        setattr(model_instance, "tenant_id", tenant_id)
    elif existing_tenant_id != tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="tenant_id does not match authenticated tenant",
        )
    return model_instance
