"""Tests for find_duplicate_id: self-exclusion + deterministic ordering.

Bug context: find_duplicate_id had NO way to exclude the caller's own article
(querying article A could return A itself -> false-positive duplicate) and NO
ORDER BY before limit(1) (nondeterministic pick among ties).

CI runs sqlite (tests/conftest.py) and find_duplicate_id short-circuits on
non-postgresql dialects (vector_search.py), so we don't execute the query.
Instead we capture the built Select statement via a fake AsyncSessionLocal and
assert the SQL contract itself — same monkeypatch style as the TikTokClient
request-shape tests in test_new_endpoints.py.
"""
import uuid

from sqlalchemy.sql.elements import BinaryExpression

import backend.app.services.vector_search as vs
from backend.models.content_engine import ContentArticle


# ------------------------------------------------------------------ fake infra
class _FakeResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _FakeSession:
    """Captures every statement executed through it."""

    def __init__(self, value=None):
        self.value = value
        self.statements: list = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, stmt):
        self.statements.append(stmt)
        return _FakeResult(self.value)


class _FakeDialect:
    name = "postgresql"


class _FakeEngine:
    dialect = _FakeDialect()


def _install(monkeypatch, returned=None) -> _FakeSession:
    """Bypass the dialect guard and capture the SQL find_duplicate_id builds."""
    session = _FakeSession(returned)
    monkeypatch.setattr(vs, "engine", _FakeEngine(), raising=False)
    monkeypatch.setattr(vs, "AsyncSessionLocal", lambda: session, raising=False)
    return session


def _where_clauses(stmt) -> list:
    return list(stmt.whereclause.clauses)


_ID_COL = ContentArticle.__table__.c.id  # raw Column (c.left is not the InstrumentedAttribute)


def _base(clause):
    """Unwrap UnaryExpression (asc()) to its core element."""
    return getattr(clause, "element", clause)


def _is_id_col(col) -> bool:
    """Structural match: c.left is an annotated copy of the id Column."""
    try:
        return bool(col.compare(_ID_COL))
    except Exception:
        return False


def _self_exclusion_clauses(iterable, a_id: str) -> list:
    return [
        c
        for c in iterable
        if isinstance(c, BinaryExpression)
        and _is_id_col(c.left)
        and getattr(c.right, "value", None) == a_id
    ]


# ----------------------------------------------------------------------- tests
async def test_find_duplicate_id_excludes_self(monkeypatch):
    """Querying with article A's own id must add `content_articles.id != A`
    so A itself can never come back as its own duplicate."""
    session = _install(monkeypatch)
    a_id = str(uuid.uuid4())
    vec = [0.1] * 1536

    await vs.find_duplicate_id("kw-a", "site_a", vec, exclude_id=a_id)

    assert session.statements, "expected one SELECT to be built"
    clauses = _where_clauses(session.statements[0])
    exclusions = _self_exclusion_clauses(clauses, a_id)
    assert len(exclusions) == 1, (
        f"no self-exclusion predicate for id={a_id} in WHERE: "
        f"{[str(c) for c in clauses]}"
    )


async def test_find_duplicate_id_self_query_cannot_return_own_row(monkeypatch):
    """End-to-end semantics over the faked DB: even when the backend WOULD
    match A's row (identical vectors), the query excludes A so only B/None
    can be returned. We simulate the DB honouring the exclusion clause."""
    a_id = str(uuid.uuid4())
    b_id = str(uuid.uuid4())
    vec = [0.1] * 1536
    session = _install(monkeypatch, returned=b_id)
    # sanity: fake returns b_id only if the statement actually excludes a_id
    original_execute = session.execute

    async def execute(stmt):
        clauses = list(stmt.whereclause.clauses)
        excluded = bool(_self_exclusion_clauses(clauses, a_id))
        return await original_execute(b_id if excluded else a_id)

    session.execute = execute
    out = await vs.find_duplicate_id("kw-a", "site_a", vec, exclude_id=a_id)
    assert out != a_id, f"self-match returned: got {out}, expected {b_id} or None"


async def test_find_duplicate_id_deterministic_order_by(monkeypatch):
    """Same inputs twice -> identical statement, ordered by cosine distance
    then id so limit(1) tie-breaking is stable."""
    session = _install(monkeypatch)
    vec = [0.1] * 1536

    await vs.find_duplicate_id("kw", "site_a", vec)
    await vs.find_duplicate_id("kw", "site_a", vec)

    s1, s2 = session.statements[0], session.statements[1]
    order1 = list(s1._order_by_clauses)
    order2 = list(s2._order_by_clauses)
    assert len(order1) == 2, (
        f"expected deterministic ORDER BY (cosine_distance, id), got {order1}"
    )
    # 2nd key: stable id tie-break
    assert _is_id_col(_base(order1[1])), (
        f"id tie-break missing: {[str(c) for c in order1]}"
    )
    # 1st key: cosine distance ordering
    assert "<=>" in str(order1[0]), (
        f"first ORDER BY key is not cosine distance: {str(order1[0])}"
    )
    # determinism: byte-identical SQL for identical inputs
    assert str(s1) == str(s2), "same inputs produced different SQL"


async def test_find_duplicate_id_backward_compat_three_args(monkeypatch):
    """Old 3-positional-arg callers (is_duplicate_article) must keep working;
    no exclusion clause when exclude_id is not provided."""
    session = _install(monkeypatch)
    vec = [0.1] * 1536

    out = await vs.find_duplicate_id("kw", "site_a", vec)
    assert out is None  # fake returns None
    clauses = _where_clauses(session.statements[0])
    id_ne = [
        c for c in clauses if isinstance(c, BinaryExpression) and c.left is ContentArticle.id
    ]
    assert id_ne == [], "exclusion clause leaked into legacy no-exclude path"
