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
    os.environ["JWT_SECRET"] = "m" * 32
    from backend.app import config as cfg
    cfg.settings = cfg.Settings(jwt_secret="m" * 32, _env_file=None)
    import backend.app.auth as auth_mod
    auth_mod.settings = cfg.settings
    token = create_access_token("u@x", "approver", tenant_id="acme")
    claims = decode_token(token)
    assert claims["tenant_id"] == "acme"


def test_create_access_token_omits_tenant_id_when_none():
    from backend.app.auth import create_access_token, decode_token
    os.environ["JWT_SECRET"] = "m" * 32
    from backend.app import config as cfg
    cfg.settings = cfg.Settings(jwt_secret="m" * 32, _env_file=None)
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
    """An explicit tenant_id from another tenant must be rejected."""
    from fastapi import HTTPException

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
    with pytest.raises(HTTPException, match="tenant"):
        scope_insert(user, article)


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
        jwt_secret="e" * 32,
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
        jwt_secret="x" * 32,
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
        jwt_secret="x" * 32,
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


def test_multi_tenant_scoped_query_rejects_missing_context():
    from sqlalchemy import select
    from fastapi import HTTPException

    from backend.app import config as cfg
    from backend.app.auth import Principal
    from backend.app.tenant import scoped_query
    from backend.models.content_engine import ContentArticle

    cfg.reset_settings(tenant_mode="multi", jwt_secret="x" * 32)
    with pytest.raises(HTTPException, match="tenant"):
        scoped_query(None, Principal(email="u@x", role="viewer"), select(ContentArticle))


def test_multi_tenant_scoped_query_rejects_untyped_select():
    from sqlalchemy import select, text
    from fastapi import HTTPException

    from backend.app import config as cfg
    from backend.app.auth import Principal
    from backend.app.tenant import scoped_query
    from backend.models.content_engine import ContentArticle

    cfg.reset_settings(tenant_mode="multi", jwt_secret="x" * 32)
    user = Principal(email="u@x", role="viewer", tenant_id="acme")
    with pytest.raises(HTTPException, match="tenant"):
        scoped_query(None, user, select(text("1")))


def test_multi_tenant_scoped_query_scopes_every_orm_entity():
    from sqlalchemy import select
    from fastapi import HTTPException

    from backend.app import config as cfg
    from backend.app.auth import Principal
    from backend.app.tenant import scoped_query
    from backend.models.content_engine import ContentArticle, ContentKeyword

    cfg.reset_settings(tenant_mode="multi", jwt_secret="x" * 32)
    user = Principal(email="u@x", role="viewer", tenant_id="acme")
    statement = select(ContentArticle, ContentKeyword)
    try:
        scoped = scoped_query(None, user, statement)
    except HTTPException as exc:
        assert exc.status_code == 500
        return

    sql = str(scoped.compile(compile_kwargs={"literal_binds": True}))
    assert "content_articles.tenant_id = 'acme'" in sql, sql
    assert "content_keywords.tenant_id = 'acme'" in sql, sql


def test_multi_tenant_scoped_query_rejects_partial_orm_join():
    from sqlalchemy import select
    from fastapi import HTTPException

    from backend.app import config as cfg
    from backend.app.auth import Principal
    from backend.app.tenant import scoped_query
    from backend.models.content_engine import ContentArticle, ContentKeyword

    cfg.reset_settings(tenant_mode="multi", jwt_secret="x" * 32)
    user = Principal(email="u@x", role="viewer", tenant_id="acme")
    statement = select(ContentArticle).join(
        ContentKeyword,
        ContentArticle.id == ContentKeyword.article_id,
    )
    with pytest.raises(HTTPException, match="tenant"):
        scoped_query(None, user, statement)


def test_multi_tenant_scoped_query_rejects_ambiguous_tenant_subquery():
    from sqlalchemy import select, text
    from fastapi import HTTPException

    from backend.app import config as cfg
    from backend.app.auth import Principal
    from backend.app.tenant import scoped_query
    from backend.models.content_engine import ContentArticle, ContentKeyword

    cfg.reset_settings(tenant_mode="multi", jwt_secret="x" * 32)
    user = Principal(email="u@x", role="viewer", tenant_id="acme")
    source = select(ContentArticle, ContentKeyword).subquery()
    statement = select(text("1")).select_from(source)
    with pytest.raises(HTTPException, match="tenant"):
        scoped_query(None, user, statement)


def test_multi_tenant_scoped_query_rejects_cartesian_extra_table():
    from sqlalchemy import select
    from fastapi import HTTPException

    from backend.app import config as cfg
    from backend.app.auth import Principal
    from backend.app.tenant import scoped_query
    from backend.models.content_engine import ContentArticle, ContentKeyword

    cfg.reset_settings(tenant_mode="multi", jwt_secret="x" * 32)
    user = Principal(email="u@x", role="viewer", tenant_id="acme")
    statement = select(ContentArticle).select_from(ContentArticle, ContentKeyword)
    with pytest.raises(HTTPException, match="tenant"):
        scoped_query(None, user, statement)


def test_multi_tenant_scoped_query_rejects_nested_unscoped_select():
    from sqlalchemy import select
    from fastapi import HTTPException

    from backend.app import config as cfg
    from backend.app.auth import Principal
    from backend.app.tenant import scoped_query
    from backend.models.content_engine import ContentArticle, ContentKeyword

    cfg.reset_settings(tenant_mode="multi", jwt_secret="x" * 32)
    user = Principal(email="u@x", role="viewer", tenant_id="acme")
    nested = select(ContentKeyword.id)
    statement = select(ContentArticle).where(ContentArticle.id.in_(nested))
    with pytest.raises(HTTPException, match="tenant"):
        scoped_query(None, user, statement)


def test_multi_tenant_scoped_query_rejects_aliased_orm_source():
    from sqlalchemy import select
    from sqlalchemy.orm import aliased
    from fastapi import HTTPException

    from backend.app import config as cfg
    from backend.app.auth import Principal
    from backend.app.tenant import scoped_query
    from backend.models.content_engine import ContentArticle

    cfg.reset_settings(tenant_mode="multi", jwt_secret="x" * 32)
    user = Principal(email="u@x", role="viewer", tenant_id="acme")
    statement = select(aliased(ContentArticle))
    with pytest.raises(HTTPException, match="tenant"):
        scoped_query(None, user, statement)


def test_multi_tenant_scope_insert_rejects_mismatched_tenant():
    from fastapi import HTTPException

    from backend.app import config as cfg
    from backend.app.auth import Principal
    from backend.app.tenant import scope_insert
    from backend.models.content_engine import ContentArticle

    cfg.reset_settings(tenant_mode="multi", jwt_secret="x" * 32)
    user = Principal(email="u@x", role="editor", tenant_id="acme")
    article = ContentArticle(
        site="site_a",
        slug="mismatch",
        title="T",
        body="x",
        language="en",
        content_type="article",
        tenant_id="other-corp",
    )
    with pytest.raises(HTTPException, match="tenant"):
        scope_insert(user, article)


def test_multi_tenant_jwt_requires_tenant_claim():
    import asyncio
    from datetime import UTC, datetime, timedelta

    import jwt
    from fastapi import HTTPException

    from backend.app import config as cfg
    from backend.app.auth import get_current_user_from_token

    cfg.reset_settings(tenant_mode="multi", jwt_secret="x" * 32)
    token = jwt.encode(
        {
            "sub": "u@x",
            "role": "viewer",
            "jti": uuid.uuid4().hex,
            "exp": datetime.now(UTC) + timedelta(minutes=5),
        },
        "x" * 32,
        algorithm="HS256",
    )
    with pytest.raises(HTTPException, match="tenant"):
        asyncio.run(get_current_user_from_token(f"Bearer {token}"))


def test_video_analysis_task_fails_closed_without_tenant_context():
    import asyncio
    from unittest.mock import patch

    from backend.app import config as cfg
    from backend.tasks import video_analysis_tasks

    cfg.reset_settings(tenant_mode="multi", jwt_secret="x" * 32, default_tenant_id="")
    with patch.object(
        video_analysis_tasks,
        "claim_analysis_job",
        side_effect=AssertionError("tenant context was not checked"),
    ) as claim:
        with pytest.raises(RuntimeError, match="tenant context"):
            asyncio.run(video_analysis_tasks._run_analysis("known-job"))
        claim.assert_not_called()


def test_video_analysis_task_does_not_substitute_default_for_missing_queued_tenant():
    import asyncio

    from backend.app import config as cfg
    from backend.tasks import video_analysis_tasks

    cfg.reset_settings(
        tenant_mode="multi",
        jwt_secret="x" * 32,
        default_tenant_id="configured-system-tenant",
    )
    with patch.object(
        video_analysis_tasks,
        "claim_analysis_job",
        side_effect=AssertionError("tenant context was not checked"),
    ) as claim:
        with pytest.raises(RuntimeError, match="tenant context"):
            asyncio.run(video_analysis_tasks._run_analysis("known-job"))
        claim.assert_not_called()


def test_video_analysis_enqueue_carries_authenticated_tenant_to_create_and_retry(
    monkeypatch,
):
    """Both API enqueue paths must preserve the caller's non-default tenant."""
    import asyncio

    from httpx import ASGITransport, AsyncClient

    from backend.app import config as cfg
    from backend.app.auth import create_access_token
    from backend.app.database import AsyncSessionLocal, Base, engine
    from backend.models.video_analysis import VideoAnalysisJob
    from backend.tasks import video_analysis_tasks

    cfg.reset_settings(
        tenant_mode="multi",
        jwt_secret="v" * 32,
        default_tenant_id="default-system-tenant",
    )
    calls: list[dict] = []
    resolved_tenants: list[str | None] = []

    def capture_delay(**kwargs):
        calls.append(dict(kwargs))
        if "tenant_id" in kwargs:
            resolved_tenants.append(
                video_analysis_tasks.resolve_task_tenant_id(kwargs["tenant_id"])
            )

    monkeypatch.setattr(video_analysis_tasks.analyze_video_job, "delay", capture_delay)

    from backend.main import app

    async def run():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)

        token = create_access_token(
            "operator@tenant-b.example",
            "editor",
            tenant_id="tenant-b",
        )
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            created = await ac.post(
                "/api/v1/video-analysis/jobs",
                json={"url": "https://example.com/tenant-b-video"},
                headers={"Authorization": f"Bearer {token}"},
            )
            job_id = created.json()["id"]

            async with AsyncSessionLocal() as db:
                job = await db.get(VideoAnalysisJob, job_id)
                assert job is not None
                job.status = "failed"
                await db.commit()

            retried = await ac.post(
                f"/api/v1/video-analysis/jobs/{job_id}/retry",
                headers={"Authorization": f"Bearer {token}"},
            )

        await engine.dispose()
        return created, retried

    created, retried = asyncio.run(run())
    assert created.status_code == 202, created.text
    assert retried.status_code == 202, retried.text
    assert len(calls) == 2
    assert [call["tenant_id"] for call in calls] == ["tenant-b", "tenant-b"]
    assert resolved_tenants == ["tenant-b", "tenant-b"]
    assert all(call["tenant_id"] != "default-system-tenant" for call in calls)


def test_keyword_single_row_endpoints_require_auth_and_tenant_scope():
    """Keyword reads and mutations must not cross tenant or role boundaries."""
    import asyncio

    from httpx import ASGITransport, AsyncClient

    from backend.app import config as cfg
    from backend.app.auth import create_access_token
    from backend.app.database import AsyncSessionLocal, Base, engine
    from backend.models.content_engine import ContentKeyword

    cfg.reset_settings(tenant_mode="multi", jwt_secret="k" * 32)

    from backend.main import app

    async def run():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)

        other_id = str(uuid.uuid4())
        async with AsyncSessionLocal() as db:
            db.add_all(
                [
                    ContentKeyword(
                        id=str(uuid.uuid4()),
                        tenant_id="tenant-a",
                        keyword="tenant-a-keyword",
                        site="site_a",
                        language="en",
                        content_type="article",
                        status="pending",
                        priority=5,
                    ),
                    ContentKeyword(
                        id=other_id,
                        tenant_id="tenant-b",
                        keyword="tenant-b-keyword",
                        site="site_a",
                        language="en",
                        content_type="article",
                        status="pending",
                        priority=5,
                    ),
                ]
            )
            await db.commit()

        tenant_a_viewer = create_access_token(
            "viewer@tenant-a.example", "viewer", tenant_id="tenant-a"
        )
        tenant_a_editor = create_access_token(
            "editor@tenant-a.example", "editor", tenant_id="tenant-a"
        )
        tenant_a_approver = create_access_token(
            "approver@tenant-a.example", "approver", tenant_id="tenant-a"
        )
        tenant_b_viewer = create_access_token(
            "viewer@tenant-b.example", "viewer", tenant_id="tenant-b"
        )
        tenant_b_editor = create_access_token(
            "editor@tenant-b.example", "editor", tenant_id="tenant-b"
        )
        tenant_b_approver = create_access_token(
            "approver@tenant-b.example", "approver", tenant_id="tenant-b"
        )

        def auth(token: str) -> dict[str, str]:
            return {"Authorization": f"Bearer {token}"}

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            unauthenticated = await ac.get(
                f"/api/v1/content/keywords/{other_id}"
            )
            cross_tenant_get = await ac.get(
                f"/api/v1/content/keywords/{other_id}",
                headers=auth(tenant_a_viewer),
            )
            owner_get = await ac.get(
                f"/api/v1/content/keywords/{other_id}",
                headers=auth(tenant_b_viewer),
            )
            cross_tenant_patch = await ac.patch(
                f"/api/v1/content/keywords/{other_id}",
                json={"priority": 9},
                headers=auth(tenant_a_editor),
            )
            cross_tenant_delete = await ac.delete(
                f"/api/v1/content/keywords/{other_id}",
                headers=auth(tenant_a_approver),
            )
            viewer_patch = await ac.patch(
                f"/api/v1/content/keywords/{other_id}",
                json={"priority": 9},
                headers=auth(tenant_b_viewer),
            )
            editor_delete = await ac.delete(
                f"/api/v1/content/keywords/{other_id}",
                headers=auth(tenant_b_editor),
            )

            async with AsyncSessionLocal() as db:
                untouched = await db.get(ContentKeyword, other_id)
                untouched_priority = untouched.priority if untouched else None

            owner_patch = await ac.patch(
                f"/api/v1/content/keywords/{other_id}",
                json={"priority": 8},
                headers=auth(tenant_b_editor),
            )
            owner_delete = await ac.delete(
                f"/api/v1/content/keywords/{other_id}",
                headers=auth(tenant_b_approver),
            )

        async with AsyncSessionLocal() as db:
            deleted = await db.get(ContentKeyword, other_id)
        await engine.dispose()
        return (
            unauthenticated.status_code,
            cross_tenant_get.status_code,
            owner_get.status_code,
            cross_tenant_patch.status_code,
            cross_tenant_delete.status_code,
            viewer_patch.status_code,
            editor_delete.status_code,
            untouched_priority,
            owner_patch.status_code,
            owner_delete.status_code,
            deleted,
        )

    (
        unauthenticated_status,
        cross_tenant_get_status,
        owner_get_status,
        cross_tenant_patch_status,
        cross_tenant_delete_status,
        viewer_patch_status,
        editor_delete_status,
        untouched_priority,
        owner_patch_status,
        owner_delete_status,
        deleted,
    ) = asyncio.run(run())
    assert unauthenticated_status == 401
    assert cross_tenant_get_status == 404
    assert owner_get_status == 200
    assert cross_tenant_patch_status == 404
    assert cross_tenant_delete_status == 404
    assert viewer_patch_status == 403
    assert editor_delete_status == 403
    assert untouched_priority == 5
    assert owner_patch_status == 200
    assert owner_delete_status == 204
    assert deleted is None


def test_content_tasks_honor_explicit_multi_tenant_mode():
    """Explicit TENANT_MODE=multi must not rely on the legacy boolean flag."""
    from types import SimpleNamespace

    from backend.app import config as cfg
    from backend.app.tenant import TenantContextError
    from backend.tasks import content_engine_tasks

    cfg.reset_settings(
        tenant_mode="multi",
        enable_tenant_scoping=False,
        default_tenant_id="tenant-a",
        jwt_secret="t" * 32,
    )
    with pytest.raises(TenantContextError, match="tenant context"):
        content_engine_tasks._enforce_tenant_access(
            SimpleNamespace(tenant_id="tenant-b"),
            "generate",
        )
    with pytest.raises(PermissionError, match="tenant isolation"):
        content_engine_tasks._enforce_tenant_access(
            SimpleNamespace(tenant_id="tenant-b"),
            "generate",
            tenant_id="tenant-a",
        )


def test_content_user_mutations_are_scoped_and_propagate_task_tenant(monkeypatch):
    """Content trigger paths must not read foreign rows or drop tenant context."""
    import asyncio
    from datetime import UTC, datetime, timedelta

    from httpx import ASGITransport, AsyncClient

    from backend.app import config as cfg
    from backend.app.auth import create_access_token
    from backend.app.database import AsyncSessionLocal, Base, engine
    from backend.models.content_engine import ContentArticle, ContentKeyword
    from backend.tasks import content_engine_tasks

    cfg.reset_settings(
        tenant_mode="multi",
        enable_tenant_scoping=False,
        jwt_secret="c" * 32,
    )
    article_id = str(uuid.uuid4())
    keyword_id = str(uuid.uuid4())
    calls = {"generate": [], "publish": [], "schedule": []}

    def capture_generate(**kwargs):
        calls["generate"].append(dict(kwargs))

    def capture_publish(**kwargs):
        calls["publish"].append(dict(kwargs))

    def capture_schedule(*, kwargs=None, **rest):
        calls["schedule"].append(dict(kwargs or {}))

    monkeypatch.setattr(content_engine_tasks.generate_article_task, "delay", capture_generate)
    monkeypatch.setattr(content_engine_tasks.publish_article_task, "delay", capture_publish)
    monkeypatch.setattr(content_engine_tasks.publish_article_task, "apply_async", capture_schedule)

    from backend.main import app

    async def run():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as db:
            db.add(
                ContentArticle(
                    id=article_id,
                    tenant_id="tenant-b",
                    site="site_a",
                    slug="foreign-article",
                    title="Foreign article",
                    language="en",
                    content_type="article",
                    body="body",
                    status="approved",
                    target_keyword="foreign keyword",
                )
            )
            db.add(
                ContentKeyword(
                    id=keyword_id,
                    tenant_id="tenant-b",
                    keyword="foreign keyword",
                    site="site_a",
                    language="en",
                    content_type="article",
                    status="draft",
                )
            )
            await db.commit()

        token = create_access_token(
            "operator@tenant-a.example", "approver", tenant_id="tenant-a"
        )
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            schedule = await ac.post(
                "/api/v1/content/schedule",
                json={
                    "article_id": article_id,
                    "scheduled_at": (datetime.now(UTC) + timedelta(minutes=5)).isoformat(),
                },
                headers={"Authorization": f"Bearer {token}"},
            )
            generate = await ac.post(
                "/api/v1/content/generate",
                json={"keyword_id": keyword_id},
                headers={"Authorization": f"Bearer {token}"},
            )
            publish = await ac.post(
                "/api/v1/content/publish",
                json={"article_id": article_id},
                headers={"Authorization": f"Bearer {token}"},
            )
            ad_hoc = await ac.post(
                "/api/v1/content/generate",
                json={"keyword": "tenant-a ad hoc", "site": "site_a", "language": "en"},
                headers={"Authorization": f"Bearer {token}"},
            )

        async with AsyncSessionLocal() as db:
            foreign_article = await db.get(ContentArticle, article_id)
            foreign_keyword = await db.get(ContentKeyword, keyword_id)
            ad_hoc_row = await db.get(ContentKeyword, ad_hoc.json()["keyword_id"])
            snapshot = (
                foreign_article.scheduled_at if foreign_article else None,
                foreign_keyword.status if foreign_keyword else None,
                ad_hoc_row.tenant_id if ad_hoc_row else None,
            )
        await engine.dispose()
        return schedule, generate, publish, ad_hoc, snapshot

    schedule, generate, publish, ad_hoc, snapshot = asyncio.run(run())
    assert schedule.status_code == 404, schedule.text
    assert generate.status_code == 404, generate.text
    assert publish.status_code == 404, publish.text
    assert ad_hoc.status_code == 202, ad_hoc.text
    assert snapshot[0] is None
    assert snapshot[1] == "draft"
    assert snapshot[2] == "tenant-a"
    assert calls["schedule"] == []
    assert calls["publish"] == []
    assert calls["generate"] == [
        {"keyword_id": ad_hoc.json()["keyword_id"], "tenant_id": "tenant-a"}
    ]


def test_content_tasks_require_explicit_caller_tenant_in_multi_mode(monkeypatch):
    """Caller tasks cannot replace missing tenant context with the system tenant."""
    import asyncio

    from backend.app import config as cfg
    from backend.app.tenant import TenantContextError
    from backend.tasks import content_engine_tasks

    cfg.reset_settings(
        tenant_mode="multi",
        enable_tenant_scoping=False,
        default_tenant_id="configured-system-tenant",
        jwt_secret="t" * 32,
    )
    with pytest.raises(TenantContextError, match="tenant context"):
        asyncio.run(content_engine_tasks._generate_article("missing-keyword"))
    with pytest.raises(TenantContextError, match="tenant context"):
        asyncio.run(content_engine_tasks._publish_article("missing-article"))

    seen: list[tuple[str, str | None]] = []

    async def fake_generate(keyword_id, tenant_id=None):
        seen.append((keyword_id, tenant_id))
        return {"status": "ok"}

    monkeypatch.setattr(content_engine_tasks, "_generate_article", fake_generate)
    monkeypatch.setattr(
        content_engine_tasks,
        "execute_managed_async_task",
        lambda *, coroutine_factory, **kwargs: asyncio.run(coroutine_factory()),
    )
    result = content_engine_tasks.generate_article_task.apply(
        args=("caller-keyword",), kwargs={"tenant_id": "tenant-b"}
    ).get()
    assert result == {"status": "ok"}
    assert seen == [("caller-keyword", "tenant-b")]
    with pytest.raises(TenantContextError, match="tenant context"):
        content_engine_tasks.generate_article_task.apply(
            args=("caller-keyword",), kwargs={}
        ).get()


def test_content_generation_uses_explicit_tenant_and_stamps_article(monkeypatch):
    """Generated articles inherit the caller tenant, not DEFAULT_TENANT_ID."""
    import asyncio

    from backend.app import config as cfg
    from backend.app.database import AsyncSessionLocal, Base, engine
    from backend.models.content_engine import ContentArticle, ContentKeyword
    from backend.tasks import content_engine_tasks

    cfg.reset_settings(
        tenant_mode="multi",
        enable_tenant_scoping=False,
        default_tenant_id="configured-system-tenant",
        jwt_secret="g" * 32,
    )
    keyword_id = str(uuid.uuid4())

    async def fake_ai(**kwargs):
        return {
            "slug": "generated-tenant-a",
            "title": "Generated tenant A",
            "title_th": None,
            "meta_title": None,
            "meta_description": None,
            "lsi_keywords": [],
            "schema_type": "Article",
            "content": "generated content",
            "word_count": 2,
            "affiliate_programs_used": [],
            "generation_tokens": 1,
        }

    async def no_duplicate(*args, **kwargs):
        return False

    monkeypatch.setattr(content_engine_tasks, "generate_full_article", fake_ai)
    from backend.app.services import vector_search
    monkeypatch.setattr(vector_search, "is_duplicate_article", no_duplicate)

    async def run():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as db:
            db.add(
                ContentKeyword(
                    id=keyword_id,
                    tenant_id="tenant-a",
                    keyword="tenant-a keyword",
                    site="site_a",
                    language="en",
                    content_type="article",
                    status="pending",
                )
            )
            await db.commit()
        result = await content_engine_tasks._generate_article(
            keyword_id, tenant_id="tenant-a"
        )
        async with AsyncSessionLocal() as db:
            article = await db.get(ContentArticle, result["article_id"])
            tenant_id = article.tenant_id if article else None
        await engine.dispose()
        return result, tenant_id

    result, tenant_id = asyncio.run(run())
    assert result["status"] == "draft_created"
    assert tenant_id == "tenant-a"


def test_content_seed_scopes_dedup_and_fails_without_system_tenant(monkeypatch):
    """System seeding is tenant-scoped and cannot run without its bound tenant."""
    import asyncio

    from backend.app import config as cfg
    from backend.app.database import AsyncSessionLocal, Base, engine
    from backend.app.tenant import TenantContextError
    from backend.models.content_engine import ContentKeyword
    from backend.tasks import content_engine_tasks

    cfg.reset_settings(
        tenant_mode="multi",
        enable_tenant_scoping=False,
        default_tenant_id="configured-system-tenant",
        jwt_secret="s" * 32,
    )
    monkeypatch.setattr(
        content_engine_tasks,
        "generate_keyword_batch",
        lambda site: [
            {
                "keyword": "shared seed",
                "site": site,
                "language": "en",
                "content_type": "article",
                "priority": 5,
            }
        ],
    )

    async def run_seed():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as db:
            db.add(
                ContentKeyword(
                    tenant_id="tenant-b",
                    keyword="shared seed",
                    site="site_a",
                    language="en",
                    content_type="article",
                    status="pending",
                )
            )
            await db.commit()
        result = await content_engine_tasks._seed_keywords(
            "site_a", tenant_id="tenant-a"
        )
        async with AsyncSessionLocal() as db:
            rows = (
                await db.execute(
                    __import__("sqlalchemy").select(ContentKeyword).order_by(ContentKeyword.tenant_id)
                )
            ).scalars().all()
        await engine.dispose()
        return result, [(row.tenant_id, row.keyword) for row in rows]

    result, rows = asyncio.run(run_seed())
    assert result["count"] == 1
    assert rows == [("tenant-a", "shared seed"), ("tenant-b", "shared seed")]

    cfg.reset_settings(
        tenant_mode="multi",
        enable_tenant_scoping=False,
        default_tenant_id="",
        jwt_secret="s" * 32,
    )
    with pytest.raises(TenantContextError, match="tenant context"):
        asyncio.run(content_engine_tasks._seed_keywords("site_a"))


def test_content_publish_scopes_linked_keyword_to_article_tenant():
    """Publishing must not update a same-name keyword owned by another tenant."""
    import asyncio

    from backend.app import config as cfg
    from backend.app.database import AsyncSessionLocal, Base, engine
    from backend.models.content_engine import ContentArticle, ContentKeyword
    from backend.tasks import content_engine_tasks

    cfg.reset_settings(
        tenant_mode="multi",
        enable_tenant_scoping=False,
        default_tenant_id="configured-system-tenant",
        jwt_secret="p" * 32,
    )
    article_id = str(uuid.uuid4())

    async def run():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as db:
            db.add(
                ContentArticle(
                    id=article_id,
                    tenant_id="tenant-a",
                    site="site_a",
                    slug="tenant-a-article",
                    title="Tenant A article",
                    language="en",
                    content_type="article",
                    body="body",
                    status="approved",
                    target_keyword="shared keyword",
                )
            )
            db.add_all(
                [
                    ContentKeyword(
                        tenant_id="tenant-a",
                        keyword="shared keyword",
                        site="site_a",
                        language="en",
                        content_type="article",
                        status="pending",
                    ),
                    ContentKeyword(
                        tenant_id="tenant-b",
                        keyword="shared keyword",
                        site="site_a",
                        language="en",
                        content_type="article",
                        status="pending",
                    ),
                ]
            )
            await db.commit()
        await content_engine_tasks._publish_article(article_id, tenant_id="tenant-a")
        async with AsyncSessionLocal() as db:
            article = await db.get(ContentArticle, article_id)
            keywords = (
                await db.execute(
                    __import__("sqlalchemy").select(ContentKeyword).order_by(ContentKeyword.tenant_id)
                )
            ).scalars().all()
        await engine.dispose()
        return article.status if article else None, [
            (row.tenant_id, row.status) for row in keywords
        ]

    article_status, keyword_statuses = asyncio.run(run())
    assert article_status == "published"
    assert keyword_statuses == [("tenant-a", "published"), ("tenant-b", "pending")]
