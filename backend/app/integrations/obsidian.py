"""Obsidian integration stub — contract: get_obsidian() -> store with
`await write_note(filename=, content=, folder=, frontmatter=)`
(facebook_agent.py:325,339-351; line_agent.py:435,449-461).
Standalone build writes plain markdown under docs/obsidian/.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BASE_DIR = ROOT / "docs" / "obsidian"


class ObsidianStore:
    async def write_note(
        self,
        filename: str,
        content: str,
        folder: str = "inbox",
        frontmatter: dict | None = None,
    ) -> Path:
        target_dir = BASE_DIR / folder
        target_dir.mkdir(parents=True, exist_ok=True)
        name = filename if filename.endswith(".md") else f"{filename}.md"
        parts = []
        if frontmatter:
            parts.append("---")
            for k, v in frontmatter.items():
                parts.append(f"{k}: {v}")
            parts.append("---")
            parts.append("")
        parts.append(content)
        path = target_dir / name
        path.write_text("\n".join(parts), encoding="utf-8")
        return path


_store: ObsidianStore | None = None


def get_obsidian() -> ObsidianStore:
    global _store
    if _store is None:
        _store = ObsidianStore()
    return _store
