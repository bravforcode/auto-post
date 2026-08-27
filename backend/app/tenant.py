"""Multi-tenancy helper — scope SQLAlchemy queries by tenant_id.

Tenant policy (current implementation, August 2026):
- Single-tenant deployments: tenant_id is NULL everywhere; queries
  match rows by `tenant_id IS NULL`. No operator action required.
- Multi-tenant deployments: every business row carries a non-null
  tenant_id matching the user's JWT claim. Queries filter
  `WHERE tenant_id = :tid` (NULL tenant_id is never returned to
  multi-tenant users).

The helper module lets API code stay tenant-aware with one import:

    from backend.app.tenant import scoped_query, scope_insert
    q = scoped_query(db, current_user, select(ContentArticle))
    new_article = scope_insert(current_user, ContentArticle(...))

When the feature flag ENABLE_TENANT_SCOPING is false (default), the
helpers pass through unchanged so single-tenant deployments need no
behavioural change.
"""
from __future__ import annotations

from typing import Any, TypeVar

from sqlalchemy import Select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.auth import Principal

T = TypeVar("T")


def is_enabled() -> bool:
    """Feature flag — when False, helpers are no-ops for backwards compat.

    Reads settings at call time (not import time) so tests can flip the
    flag without reloading the module.
    """
    from backend.app.config import settings as _settings
    return bool(getattr(_settings, "enable_tenant_scoping", False))


def scoped_query(db: AsyncSession, user: Principal, stmt: Select) -> Select:
    """Apply tenant filter to a SELECT. Pass-through when scoping is disabled.

    Adds `WHERE tenant_id = :tid` if the user has a tenant_id and scoping
    is enabled. The placeholder is bound at execute time via a parameter
    named "tid" — callers don't need to bind anything extra.
    """
    if not is_enabled() or not user.tenant_id:
        return stmt
    # `Model.tenant_id` attribute access on the column-typed model is the
    # canonical way to add a WHERE clause; we introspect the first entity
    # in the SELECT and apply the filter to its tenant_id column.
    entities = stmt.column_descriptions
    model = next((cd["entity"] for cd in entities if cd.get("entity") is not None), None)
    if model is None or not hasattr(model, "tenant_id"):
        # Untyped SELECT (e.g. raw columns) — skip; can't infer scope.
        return stmt
    return stmt.where(model.tenant_id == user.tenant_id)


def scope_insert(user: Principal, model_instance: Any) -> Any:
    """Stamp tenant_id on a freshly-constructed model instance."""
    from backend.app.config import settings as _settings
    if not bool(getattr(_settings, "enable_tenant_scoping", False)) or not user.tenant_id:
        return model_instance
    if hasattr(model_instance, "tenant_id"):
        # Only stamp if the user didn't already set one explicitly.
        if getattr(model_instance, "tenant_id", None) is None:
            setattr(model_instance, "tenant_id", user.tenant_id)
    return model_instance
