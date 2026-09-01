"""Test seed_affiliate_programs script."""
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))


def test_seed_idempotent(tmp_path):
    from scripts.seed_affiliate_programs import seed
    db_path = tmp_path / "test.db"
    db_url = f"sqlite:///{db_path}"
    n1 = seed(db_url=db_url)
    n2 = seed(db_url=db_url)
    assert n1 == n2
    assert n1 >= 4


def test_seed_includes_shopee_and_kit(tmp_path):
    from scripts.seed_affiliate_programs import seed
    from sqlalchemy import create_engine, text
    db_path = tmp_path / "test.db"
    db_url = f"sqlite:///{db_path}"
    seed(db_url=db_url)
    eng = create_engine(db_url)
    with eng.connect() as c:
        rows = c.execute(text("SELECT slug, network FROM affiliate_programs")).fetchall()
    slugs = {r[0] for r in rows}
    assert "shopee-th" in slugs
    assert "kit" in slugs
    assert len(slugs) == 10
