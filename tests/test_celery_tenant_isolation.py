"""Regression tests: Celery task multi-tenant isolation.

These tests guard against the silent multi-tenancy bypass that
existed when 6f72918 added tenant_id columns + Principal claim but
forgot to actually filter reads inside the task bodies
(_publish_article, _generate_article, _seed_keywords). A malicious
caller in tenant A could pass any keyword_id / article_id to a
Celery task and read/mutate tenant B's data because the body used
db.get() / select() without a tenant filter.

We enable ENABLE_TENANT_SCOPING for the duration of these tests, then
assert that:

- A task looking up a row in another tenant raises PermissionError
  (instead of returning the foreign row, as it did pre-fix).
- The `tenant_id` column on freshly-created rows is stamped from the
  configured "system" tenant (settings.default_tenant_id).
- When scoping is disabled (default), the existing behaviour is
  preserved — no regressions on single-tenant deployments.
"""
import asyncio
import os
import uuid
from unittest.mock import patch

import pytest
from sqlalchemy import insert


def test_celery_tasks_refuse_cross_tenant_lookup_when_scoping_enabled():
    """_generate_article must raise PermissionError when a job is
    submitted for a keyword in another tenant. Pre-fix: it returned
    the foreign row and generated an article that the caller could
    read via /api/v1/content/articles/{id}."""
    from backend.app import config as cfg
    from backend.app.database import Base, AsyncSessionLocal, engine
    from backend.app.tenant import scope_insert
    from backend.models.content_engine import ContentKeyword
    from backend.models.user import User

    # Two tenants, one keyword per tenant.
    a_id = str(uuid.uuid4())
    b_id = str(uuid.uuid4())
    a_kw = str(uuid.uuid4())

    async def seed():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as s:
            s.add_all([
                User(id=a_id, email="a@x", role="approver", tenant_id="acme"),
                User(id=b_id, email="b@x", role="approver", tenant_id="umbrella"),
            ])
            s.add(ContentKeyword(
                id=a_kw, keyword="kw", site="site_a", language="en",
                content_type="article", priority=5, status="pending",
                tenant_id="umbrella",  # lives in umbrella, not acme
            ))
            await s.commit()

    asyncio.run(seed())

    # Enable multi-tenant scoping AND tell the worker it acts for "acme".
    saved_sc = cfg.settings.enable_tenant_scoping
    saved_mode = cfg.settings.tenant_mode
    saved_tid = cfg.settings.default_tenant_id
    saved_secret = cfg.settings.jwt_secret
    cfg.settings.enable_tenant_scoping = True
    cfg.settings.tenant_mode = None
    cfg.settings.default_tenant_id = "acme"
    cfg.settings.jwt_secret = "c" * 32
    try:
        # Pretend the system is acting on behalf of tenant "acme".
        from backend.tasks import content_engine_tasks as t

        with pytest.raises(PermissionError, match="tenant"):
            asyncio.run(t._generate_article(a_kw, tenant_id="acme"))
    finally:
        cfg.settings.enable_tenant_scoping = saved_sc
        cfg.settings.tenant_mode = saved_mode
        cfg.settings.default_tenant_id = saved_tid
        cfg.settings.jwt_secret = saved_secret
        async def cleanup():
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.drop_all)
        asyncio.run(cleanup())


def test_celery_tasks_allow_same_tenant_lookup():
    """When the row's tenant_id matches the configured tenant, the
    task proceeds normally (until it hits AI generation which returns
    a no-key error in tests)."""
    from backend.app import config as cfg
    from backend.app.database import Base, AsyncSessionLocal, engine
    from backend.models.content_engine import ContentKeyword
    from backend.models.user import User

    a_id = str(uuid.uuid4())
    a_kw = str(uuid.uuid4())

    async def seed():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as s:
            s.add(User(id=a_id, email="a@x", role="approver", tenant_id="acme"))
            s.add(ContentKeyword(
                id=a_kw, keyword="kw", site="site_a", language="en",
                content_type="article", priority=5, status="pending",
                tenant_id="acme",
            ))
            await s.commit()

    asyncio.run(seed())

    saved_tenant = cfg.settings.default_tenant_id
    saved_secret = cfg.settings.jwt_secret
    saved_mode = cfg.settings.tenant_mode
    cfg.settings.default_tenant_id = "acme"  # bind worker to "acme"
    saved = cfg.settings.enable_tenant_scoping
    cfg.settings.enable_tenant_scoping = True
    cfg.settings.tenant_mode = None
    cfg.settings.jwt_secret = "c" * 32
    try:
        from backend.tasks import content_engine_tasks as t
        # Patch AI to no-op so we don't need a real OpenAI key.
        from backend.tasks import content_engine_tasks as t_mod
        async def _noop_ai(*a, **kw):
            return {
                "slug": "x", "title": "T", "title_th": None,
                "meta_title": None, "meta_description": None,
                "lsi_keywords": [], "schema_type": "Article",
                "content": "x" * 200, "word_count": 200,
                "affiliate_programs_used": [], "generation_tokens": 10,
            }
        with patch.object(t_mod, "generate_full_article", _noop_ai):
            with patch("backend.content_engine_service.generate_full_article", _noop_ai):
                result = asyncio.run(t._generate_article(a_kw, tenant_id="acme"))
                assert result["status"] == "draft_created"
                assert result["tenant_id"] == "acme"
    finally:
        cfg.settings.enable_tenant_scoping = saved
        cfg.settings.tenant_mode = saved_mode
        cfg.settings.default_tenant_id = saved_tenant
        cfg.settings.jwt_secret = saved_secret
        async def cleanup():
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.drop_all)
        asyncio.run(cleanup())


def test_publish_article_refuses_cross_tenant():
    """_publish_article must reject articles owned by another tenant."""
    from backend.app import config as cfg
    from backend.app.database import Base, AsyncSessionLocal, engine
    from backend.models.content_engine import ContentArticle
    from backend.models.user import User

    a_id = str(uuid.uuid4())
    art_id = str(uuid.uuid4())

    async def seed():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as s:
            s.add(User(id=a_id, email="a@x", role="approver", tenant_id="acme"))
            s.add(ContentArticle(
                id=art_id, site="site_a", slug="x", title="T",
                language="en", content_type="article", body="x", status="approved",
                tenant_id="umbrella",
            ))
            await s.commit()

    asyncio.run(seed())

    saved_sc = cfg.settings.enable_tenant_scoping
    saved_mode = cfg.settings.tenant_mode
    saved_tid = cfg.settings.default_tenant_id
    saved_secret = cfg.settings.jwt_secret
    cfg.settings.enable_tenant_scoping = True
    cfg.settings.tenant_mode = None
    cfg.settings.default_tenant_id = "acme"
    cfg.settings.jwt_secret = "c" * 32
    try:
        from backend.tasks import content_engine_tasks as t
        with pytest.raises(PermissionError, match="tenant"):
            asyncio.run(t._publish_article(art_id, tenant_id="acme"))
    finally:
        cfg.settings.enable_tenant_scoping = saved_sc
        cfg.settings.tenant_mode = saved_mode
        cfg.settings.default_tenant_id = saved_tid
        cfg.settings.jwt_secret = saved_secret
        async def cleanup():
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.drop_all)
        asyncio.run(cleanup())


def test_scope_disabled_passes_through_unchanged():
    """When ENABLE_TENANT_SCOPING is false (default), Celery tasks do
    NOT raise PermissionError — backwards compatibility for single-tenant
    deployments."""
    from backend.app import config as cfg
    from backend.app.database import Base, AsyncSessionLocal, engine
    from backend.models.content_engine import ContentArticle
    from backend.models.user import User

    a_id = str(uuid.uuid4())
    art_id = str(uuid.uuid4())

    async def seed():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as s:
            s.add(User(id=a_id, email="a@x", role="approver", tenant_id=None))
            s.add(ContentArticle(
                id=art_id, site="site_a", slug="x", title="T",
                language="en", content_type="article", body="x", status="approved",
                tenant_id=None,
            ))
            await s.commit()

    asyncio.run(seed())

    saved_sc = cfg.settings.enable_tenant_scoping
    saved_tid = cfg.settings.default_tenant_id
    cfg.settings.enable_tenant_scoping = False
    cfg.settings.default_tenant_id = ""
    try:
        from backend.tasks import content_engine_tasks as t
        # _publish_article updates article.status = published.
        # Should not raise PermissionError when scoping is off.
        asyncio.run(t._publish_article(art_id))

        async def _verify():
            async with AsyncSessionLocal() as s:
                from sqlalchemy import select
                row = (await s.execute(
                    select(ContentArticle).where(ContentArticle.id == art_id)
                )).scalar_one()
                assert row.status == "published"
        asyncio.run(_verify())
    finally:
        cfg.settings.enable_tenant_scoping = saved_sc
        cfg.settings.default_tenant_id = saved_tid
        async def cleanup():
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.drop_all)
        asyncio.run(cleanup())


def test_legacy_scoping_requires_serialized_tenant_for_ordinary_tasks():
    """ENABLE_TENANT_SCOPING cannot silently turn a caller task into system work."""
    from backend.app import config as cfg
    from backend.app.tenant import TenantContextError
    from backend.tasks import content_engine_tasks as tasks

    cfg.reset_settings(
        env="development",
        jwt_secret="l" * 32,
        tenant_mode=None,
        enable_tenant_scoping=True,
        default_tenant_id="legacy-system",
    )
    with pytest.raises(TenantContextError, match="tenant context"):
        tasks._resolve_content_task_tenant(None)
    assert tasks._resolve_content_task_tenant(
        None,
        allow_system_tenant=True,
    ) == "legacy-system"
