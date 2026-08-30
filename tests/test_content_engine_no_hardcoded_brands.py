"""Tests for inject_affiliate_links — Task 7 of monetization v1 plan.

Verifies:
- No FALLBACK_CTA literal in source code (regression-proof)
- No hardcoded brand URLs in source
- DB-query path uses active AffiliateProgram rows
- No active programs → returns content unchanged (no fake URLs)
- Inactive programs are skipped
"""
import ast
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


def test_no_fallback_cta_literal_in_source():
    """The hardcoded brand dict must be GONE from production code."""
    src = (REPO / "backend" / "content_engine_service.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "FALLBACK_CTA":
                    pytest.fail(f"FALLBACK_CTA still defined at line {node.lineno}")
        if isinstance(node, ast.FunctionDef):
            for sub in ast.walk(node):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    if "semrush.com" in sub.value or "jasper.ai" in sub.value:
                        pytest.fail(f"hardcoded brand URL at line {sub.lineno}: {sub.value}")


def test_no_hardcoded_brand_urls_in_source():
    """The 5 hardcoded brand URLs must not appear anywhere in the file."""
    src = (REPO / "backend" / "content_engine_service.py").read_text(encoding="utf-8")
    for url in ["semrush.com", "jasper.ai", "hostinger.com", "binance.com", "ledger.com"]:
        assert url not in src, f"hardcoded URL {url!r} still in source"


@pytest.fixture
async def db_session():
    """Fresh sqlite schema per test; yields AsyncSession bound to it.

    Mirrors tests/test_funnel_models.py so we don't touch shared conftest.
    Import model BEFORE create_all so the table is in metadata.
    """
    from backend.app.database import AsyncSessionLocal, Base, engine
    from backend.models.content_engine import AffiliateProgram  # noqa: F401 — register table

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as session:
        yield session


@pytest.mark.asyncio
async def test_inject_affiliate_links_uses_db_programs(db_session):
    """If an active program exists, inject its CTA into matching content."""
    from backend.models.content_engine import AffiliateProgram
    from backend.content_engine_service import inject_affiliate_links
    import uuid
    p = AffiliateProgram(
        id=str(uuid.uuid4()), slug="semrush", name="Semrush",
        base_url="https://semrush.example.com/?aff=1", status="active",
        site="site_a",
    )
    db_session.add(p)
    await db_session.commit()

    content = "Line 1: A great writing tool to consider is semrush. " * 5
    out = await inject_affiliate_links(content, "site_a")
    # Should contain DB-program URL
    assert "semrush.example.com" in out


@pytest.mark.asyncio
async def test_inject_affiliate_links_no_active_programs_returns_unchanged(db_session):
    """If no active programs exist, return content unchanged (no fake URLs)."""
    from backend.content_engine_service import inject_affiliate_links
    content = "Original content here, semrush mentioned in passing."
    out = await inject_affiliate_links(content, "site_a")
    assert out == content


@pytest.mark.asyncio
async def test_inject_affiliate_links_inactive_program_skipped(db_session):
    """Inactive programs (status != 'active') are NOT used for injection."""
    from backend.models.content_engine import AffiliateProgram
    from backend.content_engine_service import inject_affiliate_links
    import uuid
    p = AffiliateProgram(
        id=str(uuid.uuid4()), slug="semrush", name="Semrush",
        base_url="https://semrush.example.com/?aff=1", status="paused",
        site="site_a",
    )
    db_session.add(p)
    await db_session.commit()

    content = "Line 1: semrush is great. " * 5
    out = await inject_affiliate_links(content, "site_a")
    # No active programs → content unchanged
    assert out == content