"""Test seed_content_prompts script."""
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))


def test_seed_creates_30_thai_prompts(tmp_path):
    from scripts.seed_content_prompts import seed
    db_path = tmp_path / "test.db"
    db_url = f"sqlite:///{db_path}"
    n = seed(db_url=db_url)
    assert n >= 30


def test_seed_is_idempotent(tmp_path):
    from scripts.seed_content_prompts import seed
    db_path = tmp_path / "test.db"
    db_url = f"sqlite:///{db_path}"
    n1 = seed(db_url=db_url)
    n2 = seed(db_url=db_url)  # re-run
    assert n1 == n2


def test_seed_includes_expected_topics(tmp_path):
    from scripts.seed_content_prompts import seed, THAI_PROMPTS
    from sqlalchemy import create_engine, text
    db_path = tmp_path / "test.db"
    db_url = f"sqlite:///{db_path}"
    seed(db_url=db_url)
    eng = create_engine(db_url)
    with eng.connect() as c:
        rows = c.execute(text("SELECT topic FROM content_prompts WHERE language='th'")).fetchall()
    topics = {r[0] for r in rows}
    # Spot-check a few
    assert "AI tools สำหรับคนไทย" in topics
    assert "เคล็ดลับออมเงิน" in topics
    assert len(topics) == len(THAI_PROMPTS)
