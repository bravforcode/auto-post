"""Facebook scraper stub — contract: FacebookScraper(target_groups=[...]).run() -> list[dict]
with keys source_hash/title/content/source_url/contact_info/extracted_at
(facebook_agent.py:95,380,395-411). Actual scraping lives in graxia os;
standalone build returns [] with a warning instead of crashing at import.
"""
import logging
import uuid
from datetime import UTC, datetime

logger = logging.getLogger(__name__)


class FacebookScraper:
    def __init__(self, target_groups: list[str] | None = None) -> None:
        self.target_groups = target_groups or []

    async def run(self) -> list[dict]:
        logger.warning(
            "FacebookScraper: scraping engine not available in standalone auto-post "
            "build (requires graxia os scraper infra); returning no results for %s",
            self.target_groups,
        )
        return [
            {
                "source_hash": "",
                "title": "",
                "content": "",
                "source_url": "",
                "contact_info": "",
                "extracted_at": datetime.now(UTC).isoformat(),
                "_stub": str(uuid.uuid4()),
            }
        ][:0]  # explicit empty list — honest no-op
