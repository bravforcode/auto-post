"""Seed default affiliate programs into the DB. Idempotent."""
from __future__ import annotations
import sys
import os
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from sqlalchemy import create_engine, text
from backend.app.affiliates.catalog import seed_default_programs

SCHEMA = """
CREATE TABLE IF NOT EXISTS affiliate_programs (
    id VARCHAR(36) PRIMARY KEY,
    slug VARCHAR(100) UNIQUE NOT NULL,
    name VARCHAR(255) NOT NULL,
    network VARCHAR(100) NOT NULL,
    category VARCHAR(100),
    destination_url VARCHAR(2048) NOT NULL,
    commission_type VARCHAR(50),
    commission_value NUMERIC(8, 2) DEFAULT 0,
    cookie_days INTEGER DEFAULT 30,
    site VARCHAR(20) DEFAULT 'site_a',
    status VARCHAR(20) DEFAULT 'active',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
"""

import uuid

def seed(db_url: str) -> int:
    eng = create_engine(db_url)
    with eng.begin() as conn:
        conn.execute(text(SCHEMA))
        for p in seed_default_programs():
            conn.execute(
                text("""INSERT OR IGNORE INTO affiliate_programs
                    (id, slug, name, network, category, destination_url,
                     commission_type, commission_value, cookie_days, site, status)
                    VALUES (:id, :slug, :name, :network, :category, :url,
                            :ctype, :cval, :cookie, :site, 'active')"""),
                {
                    "id": str(uuid.uuid4()),
                    "slug": p["slug"],
                    "name": p["name"],
                    "network": p["network"],
                    "category": p.get("category"),
                    "url": p["destination_url"],
                    "ctype": p["commission_type"],
                    "cval": p["commission_value"],
                    "cookie": p["cookie_days"],
                    "site": p.get("site", "site_a"),
                },
            )
        count = conn.execute(
            text("SELECT COUNT(*) FROM affiliate_programs WHERE status='active'")
        ).scalar()
    return int(count or 0)


if __name__ == "__main__":
    url = os.environ.get("DATABASE_URL", "sqlite:///./auto_post.db")
    # Strip the aiosqlite prefix for sync DDL
    url = url.replace("sqlite+aiosqlite", "sqlite", 1)
    n = seed(db_url=url)
    print(f"Seeded {n} affiliate programs into {url}")
