"""Seed 30 default Thai-market content prompts.

Idempotent: re-running with the same DB has no effect (uses ON CONFLICT).
"""
from __future__ import annotations
import sys
from pathlib import Path

# Bootstrap path so this script can be run from anywhere
_REPO = Path(__file__).resolve().parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from sqlalchemy import create_engine, text

# 30 Thai-market topics (hand-picked for engagement + ad relevance)
THAI_PROMPTS = [
    "AI tools สำหรับคนไทย", "Side hustle ออนไลน์ 2026", "เคล็ดลับออมเงิน",
    "รีวิว PromptPay", "เทรนด์ TikTok ไทย", "สอนใช้ ChatGPT ภาษาไทย",
    "อาชีพเสริมออนไลน์", "เทคนิค productivity", "ร้านอาหารออนไลน์",
    "เริ่มต้น dropship", "LINE OA สำหรับธุรกิจ", "การตลาด Facebook 2026",
    "สอนแต่งภาพ AI", "ทำ content ให้ viral", "รีวิว แอป การเงิน",
    "Work from home ไทย", "ลงทุนหุ้นสำหรับมือใหม่", "อสังหาฯ ออนไลน์",
    "ทำเว็บไซต์ง่ายๆ", "เรียนภาษาอังกฤษ", "สอนทำ YouTube Shorts",
    "AI เปลี่ยนโลก", "รีวิว ครีม บำรุงผิว", "สอนทำอาหาร",
    "ท่องเที่ยวไทย 2026", "สอนเล่นกีฬา", "รีวิว หนังสือ การลงทุน",
    "แต่งบ้าน minimal", "สอนทำสวน", "สุขภาพดี ด้วยวิธีง่ายๆ",
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS content_prompts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic TEXT NOT NULL UNIQUE,
    language TEXT NOT NULL DEFAULT 'th',
    category TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
"""


def seed(db_url: str) -> int:
    """Create table (if missing) and insert prompts. Returns row count."""
    eng = create_engine(db_url)
    with eng.begin() as conn:
        conn.execute(text(SCHEMA))
        for topic in THAI_PROMPTS:
            conn.execute(
                text("INSERT OR IGNORE INTO content_prompts (topic, language) VALUES (:t, 'th')"),
                {"t": topic},
            )
        result = conn.execute(
            text("SELECT COUNT(*) FROM content_prompts WHERE language='th'")
        ).scalar()
    return int(result or 0)


if __name__ == "__main__":
    import os
    url = os.environ.get("DATABASE_URL", "sqlite:///./auto_post.db")
    # Strip the aiosqlite prefix for sync DDL
    url = url.replace("sqlite+aiosqlite", "sqlite", 1)
    n = seed(db_url=url)
    print(f"Seeded {n} Thai content prompts into {url}")
