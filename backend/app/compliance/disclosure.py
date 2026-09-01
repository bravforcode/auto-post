"""FTC (US) and Thai consumer protection: affiliate disclosure auto-append.

Rules (FTC Endorsement Guides):
- Disclosure must be clear and conspicuous
- "Ad" or "Sponsored" or "Affiliate" at the start (not buried)
- Cannot be in hashtags only (must be plain text)

Thai consumer protection (Office of the Consumer Protection):
- Must disclose paid promotion
- "#โฆษณา" or "โฆษณา" at the start
"""
from __future__ import annotations
import hashlib

THAI_DISCLOSURE = "โฆษณา / ได้รับการสนับสนุน"
EN_DISCLOSURE = "#ad #sponsored (affiliate)"


def add_disclosure(*, text: str, hashtags: list[str], language: str, has_affiliate: bool) -> str:
    """Add disclosure at the start of the caption if has_affiliate is True."""
    if not has_affiliate:
        return text
    if language == "th":
        prefix = THAI_DISCLOSURE + "\n\n"
    else:
        prefix = EN_DISCLOSURE + "\n\n"
    return prefix + text


def anonymize_id(user_id: str) -> str:
    """One-way hash for anonymization on PDPA delete."""
    return "anon_" + hashlib.sha256(user_id.encode("utf-8")).hexdigest()[:16]
