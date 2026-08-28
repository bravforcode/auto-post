"""Multi-tenancy regression tests.

Coverage:
- Principal carries tenant_id (default None, override via init)
- create_access_token mints a JWT with the tenant_id claim when provided
- decoded claim round-trips through get_current_user_from_token
- scope_insert stamps tenant_id only when ENABLE_TENANT_SCOPING=true
- scoped_query adds WHERE clause only when enabled
- create_article endpoint stamps tenant_id from the JWT
- /stats endpoint filters by tenant when ENABLE_TENANT_SCOPING is on
"""
import os
import uuid
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("ENV", "development")


def test_principal_tenant_id_defaults_to_none():
    from backend.app.auth import Principal
    p = Principal(email="x@y.z", role="approver")
    assert p.tenant_id is None


def test_principal_tenant_id_constructor_kwarg():
    from backend.app.auth import Principal
    p = Principal(email="x@y.z", role="approver", tenant_id="acme")
    assert p.tenant_id == "acme"


def test_create_access_token_includes_tenant_id_claim():
    from backend.app.auth import create_access_token, decode_token
    os.environ["JWT_SECRET"] = "test-secret-multi-tenant"
    from backend.app import config as cfg
    cfg.settings = cfg.Settings(jwt_secret="test-secret-multi-tenant", _env_file=None)
    import backend.app.auth as auth_mod
    auth_mod.settings = cfg.settings
    token = create_access_token("u@x", "approver", tenant_id="acme")
    claims = decode_token(token)
    assert claims["tenant_id"] == "acme"


def test_create_access_token_omits_tenant_id_when_none():
    from backend.app.auth import create_access_token, decode_token
    os.environ["JWT_SECRET"] = "test-secret-multi-tenant"
    from backend.app import config as cfg
    cfg.settings = cfg.Settings(jwt_secret="test-secret-multi-tenant", _env_file=None)
    import backend.app.auth as auth_mod
    auth_mod.settings = cfg.settings
    token = create_access_token("u@x", "approver")  # no tenant_id
    claims = decode_token(token)
    assert "tenant_id" not in claims


def test_scope_insert_noop_when_disabled():
    """Default setting: ENABLE_TENANT_SCOPING=false, scope_insert is a no-op."""
    from backend.app import config as cfg
    cfg.settings = cfg.Settings(enable_tenant_scoping=False, _env_file=None)
    from backend.app.tenant import is_enabled, scope_insert
    from backend.models.content_engine import ContentArticle
    from backend.app.auth import Principal

    assert is_enabled() is False
    user = Principal(email="u@x", role="approver", tenant_id="acme")
    article = ContentArticle(
        site="site_a", slug="t", title="T", body="x", language="en", content_type="article"
    )
    scope_insert(user, article)
    assert article.tenant_id is None  # no stamp


def test_scope_insert_stamps_when_enabled():
    from backend.app import config as cfg
    cfg.settings = cfg.Settings(enable_tenant_scoping=True, _env_file=None)
    from backend.app.tenant import scope_insert
    from backend.models.content_engine import ContentArticle
    from backend.app.auth import Principal

    user = Principal(email="u@x", role="approver", tenant_id="acme")
    article = ContentArticle(
        site="site_a", slug="t", title="T", body="x", language="en", content_type="article"
    )
    scope_insert(user, article)
    assert article.tenant_id == "acme"


def test_scope_insert_does_not_overwrite_explicit_tenant_id():
    """If the caller already set tenant_id, scope_insert leaves it alone."""
    from backend.app import config as cfg
    cfg.settings = cfg.Settings(enable_tenant_scoping=True, _env_file=None)
    from backend.app.tenant import scope_insert
    from backend.models.content_engine import ContentArticle
    from backend.app.auth import Principal

    user = Principal(email="u@x", role="approver", tenant_id="acme")
    article = ContentArticle(
        site="site_a", slug="t", title="T", body="x", language="en",
        content_type="article", tenant_id="other-corp",
    )
    scope_insert(user, article)
    assert article.tenant_id == "other-corp", "explicit tenant_id must be preserved"


def test_scoped_query_adds_where_when_enabled():
    from sqlalchemy import select
    from backend.app import config as cfg
    cfg.settings = cfg.Settings(enable_tenant_scoping=True, _env_file=None)
    from backend.app.tenant import scoped_query
    from backend.models.content_engine import ContentArticle
    from backend.app.auth import Principal

    user = Principal(email="u@x", role="approver", tenant_id="acme")
    base = select(ContentArticle).where(ContentArticle.status == "draft")
    scoped = scoped_query(None, user, base)  # db unused when scoping only adds WHERE
    sql = str(scoped.compile(compile_kwargs={"literal_binds": True}))
    # tenant_id is always in the SELECT column list (it's a model column);
    # the scoping test must check for a WHERE clause, not just any mention.
    assert "WHERE content_articles.status = 'draft' AND content_articles.tenant_id = 'acme'" in sql, (
        f"expected tenant_id filter in WHERE, got: {sql}"
    )


def test_scoped_query_passthrough_when_disabled():
    from sqlalchemy import select
    from backend.app import config as cfg
    cfg.settings = cfg.Settings(enable_tenant_scoping=False, _env_file=None)
    from backend.app.tenant import scoped_query
    from backend.models.content_engine import ContentArticle
    from backend.app.auth import Principal

    user = Principal(email="u@x", role="approver", tenant_id="acme")
    base = select(ContentArticle).where(ContentArticle.status == "draft")
    scoped = scoped_query(None, user, base)
    sql = str(scoped.compile(compile_kwargs={"literal_binds": True}))
    # Passthrough means no extra tenant_id predicate. The column still
    # appears in the SELECT projection but the WHERE has no tenant clause.
    assert "tenant_id = " not in sql, f"expected passthrough, got: {sql}"


def test_create_article_endpoint_stamps_tenant_id(monkeypatch):
    """End-to-end: POST /articles with ENABLE_TENANT_SCOPING=true stamps
    the JWT's tenant_id on the new row."""
    from backend.app import config as cfg
    import backend.app.auth as auth_mod
    import backend.app.tenant as tenant_mod
    cfg.settings = cfg.Settings(
        jwt_secret="e2e-tenant-secret",
        enable_tenant_scoping=True,
        _env_file=None,
    )
    auth_mod.settings = cfg.settings
    tenant_mod.settings = cfg.settings

    from backend.main import app
    from backend.app.database import Base, engine, AsyncSessionLocal

    async def run():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        from backend.app.auth import create_access_token
        token = create_access_token("u@x", "approver", tenant_id="acme-corp")
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r = await ac.post(
                "/api/v1/content/articles",
                json={
                    "site": "site_a",
                    "slug": f"t-{uuid.uuid4().hex[:6]}",
                    "title": "Tenant test",
                    "body": "x",
                    "language": "en",
                    "content_type": "article",
                },
                headers={"Authorization": f"Bearer {token}"},
            )
            assert r.status_code == 201, f"expected 201, got {r.status_code} {r.text}"

        # Verify tenant_id was stamped
        from sqlalchemy import text
        async with AsyncSessionLocal() as s:
            row = (await s.execute(text("SELECT tenant_id FROM content_articles ORDER BY created_at DESC LIMIT 1"))).first()
            assert row.tenant_id == "acme-corp", (
                f"expected tenant_id='acme-corp', got {row.tenant_id}"
            )
        await engine.dispose()

    import asyncio
    asyncio.run(run())


def test_tenant_scoping_disabled_by_default():
    """Backwards-compat: ENABLE_TENANT_SCOPING defaults to False so
    single-tenant deployments are unaffected."""
    from backend.app import config as cfg
    cfg.settings = cfg.Settings(_env_file=None)
    from backend.app.tenant import is_enabled
    assert is_enabled() is False, "ENABLE_TENANT_SCOPING must default to false"


# --- Cross-tenant isolation regression ---------------------------------------
# The list/create endpoints scope by tenant_id. The single-row endpoints
# (GET/PATCH /articles/{id}, /reels/{id}, approve/reject/publish) used to
# use `db.get(...)` with no tenant filter — that let a tenant A caller
# read or mutate tenant B's rows if they knew the id. This suite pins
# the contract: every single-row endpoint MUST 404 when the row's
# tenant_id does not match the caller's tenant_id, with ENABLE_TENANT_SCOPING on.

def test_get_article_returns_404_for_other_tenant_row(monkeypatch):
    """GET /articles/{id} must not leak rows owned by another tenant."""
    from backend.app import config as cfg
    import backend.app.auth as auth_mod
    cfg.settings = cfg.Settings(
        jwt_secret="x-tenant-secret",
        enable_tenant_scoping=True,
        _env_file=None,
    )
    auth_mod.settings = cfg.settings

    from backend.main import app
    from backend.app.database import Base, engine, AsyncSessionLocal
    from backend.app.auth import create_access_token
    from backend.models.content_engine import ContentArticle

    async def run():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)

        # Seed an article that belongs to tenant "other-corp"
        other_id = str(uuid.uuid4())
        async with AsyncSessionLocal() as s:
            s.add(ContentArticle(
                id=other_id, site="site_a",
                slug="other", title="other", body="b",
                language="en", content_type="article",
                tenant_id="other-corp",
            ))
            await s.commit()

        # Caller from tenant "acme" asks for the other tenant's article by id
        token = create_access_token("u@acme", "approver", tenant_id="acme")
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r = await ac.get(
                f"/api/v1/content/articles/{other_id}",
                headers={"Authorization": f"Bearer {token}"},
            )
        await engine.dispose()
        return r.status_code, r.text

    import asyncio
    code, body = asyncio.run(run())
    assert code == 404, (
        f"cross-tenant read must 404, got {code}: {body}. "
        "Able to read other tenant's article = data leak."
    )


def test_patch_article_returns_404_for_other_tenant_row(monkeypatch):
    from backend.app import config as cfg
    import backend.app.auth as auth_mod
    cfg.settings = cfg.Settings(
        jwt_secret="x-tenant-secret",
        enable_tenant_scoping=True,
        _env_file=None,
    )
    auth_mod.settings = cfg.settings

    from backend.main import app
    from backend.app.database import Base, engine, AsyncSessionLocal
    from backend.app.auth import create_access_token
    from backend.models.content_engine import ContentArticle

    async def run():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)

        other_id = str(uuid.uuid4())
        async with AsyncSessionLocal() as s:
            s.add(ContentArticle(
                id=other_id, site="site_a",
                slug="other", title="other", body="b",
                language="en", content_type="article",
                tenant_id="other-corp", status="draft",
            ))
            await s.commit()

        token = create_access_token("u@acme", "editor", tenant_id="acme")
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r = await ac.patch(
                f"/api/v1/content/articles/{other_id}",
                json={"title": "hijacked"},
                headers={"Authorization": f"Bearer {token}"},
            )
        await engine.dispose()
        return r.status_code, r.text

    import asyncio
    code, body = asyncio.run(run())
    assert code == 404, (
        f"cross-tenant PATCH must 404, got {code}: {body}. "
        "Able to mutate other tenant's article = data tampering."
    )
