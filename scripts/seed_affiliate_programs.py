"""Idempotent seed for AffiliateProgram rows.

Ships with 1 PLACEHOLDER program (test-slug \u2192 https://example.com) so
/go/test-slug works out of the box for verification.

\u26a0\ufe0f REPLACE before production \u2014 operator only
The example.com URL is a placeholder for /go/<slug> redirect smoke-testing.
Before sending real traffic, replace base_url with a real affiliate link
(operator must sign up for the network and paste their affiliate ID).

Usage:
    python scripts/seed_affiliate_programs.py            # idempotent
    python scripts/seed_affiliate_programs.py --force    # update existing rows

Added in Task 8 of monetization v1 plan.
"""
from __future__ import annotations

import argparse
import os
import sys

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

# Mirror init_schema_sqlite.py: rewrite bare sqlite:// -> sqlite+aiosqlite://
# so backend.app.database.create_async_engine can import. We then build our own
# sync engine below using the operator's URL.
_OPERATOR_URL: str = os.environ.get("DATABASE_URL", "")
if _OPERATOR_URL.startswith("sqlite:///") and "+aiosqlite" not in _OPERATOR_URL:
    os.environ["DATABASE_URL"] = "sqlite+aiosqlite" + _OPERATOR_URL[len("sqlite"):]

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.app.config import settings
import backend.models.content_engine  # noqa: F401  -- register tables
from backend.models.content_engine import AffiliateProgram


PLACEHOLDER_PROGRAMS = [
    {
        "id": "00000000-0000-0000-0000-000000000001",
        "slug": "test-slug",
        "name": "Test Program (PLACEHOLDER)",
        "base_url": "https://example.com",
        "status": "active",
        "network": "placeholder",
        "category": "test",
        "site": "site_a",
        "cta_text": "Try Test Program \u2192",
        "trigger_keywords": ["test", "example"],
    },
]


def _engine():
    """Sync engine for seeding. Uses the operator's DATABASE_URL verbatim."""
    url = _OPERATOR_URL or f"sqlite:///{_REPO_ROOT}/auto_post.db"
    return create_engine(url)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true",
                        help="update existing rows instead of skipping")
    args = parser.parse_args()

    engine = _engine()
    inserted = 0
    updated = 0
    skipped = 0
    with Session(engine) as session:
        for spec in PLACEHOLDER_PROGRAMS:
            existing = session.execute(
                select(AffiliateProgram).where(AffiliateProgram.slug == spec["slug"])
            ).scalar_one_or_none()
            if existing is None:
                session.add(AffiliateProgram(**spec))
                inserted += 1
            elif args.force:
                for k, v in spec.items():
                    setattr(existing, k, v)
                updated += 1
            else:
                skipped += 1
        session.commit()

    print(f"OK: inserted={inserted} updated={updated} skipped={skipped}")
    return 0


if __name__ == "__main__":
    sys.exit(main())