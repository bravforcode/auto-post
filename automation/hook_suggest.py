"""
Hook Suggester — ranks hook templates from config/hook_templates.json for a topic.

Offline, no AI calls. Heuristic: case-insensitive substring matching of each
template's niches[] + keywords[] against the raw topic string (works for Thai
without word segmentation). Scoring:
  +3 per niche term found as substring in topic
  +2 per keyword found as substring in topic
  Tiebreak: template order in JSON (stable).
Prints top-3 suggestions with formulas + example titles.

Usage:
  python automation/hook_suggest.py --topic "สอนทำกาแฟ รีวิวเครื่อง"
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "hook_templates.json"

NICHE_WEIGHT = 3
KEYWORD_WEIGHT = 2


def load_templates(path: Path = CONFIG_PATH) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def score_template(template: dict, topic_lower: str) -> int:
    """Substring-overlap score; documented heuristic (see module docstring)."""
    topic_lower = topic_lower.lower()  # defensive — direct callers may pass mixed case
    score = 0
    for niche in template.get("niches", []):
        if niche.lower() in topic_lower:
            score += NICHE_WEIGHT
    for kw in template.get("keywords", []):
        if kw.lower() in topic_lower:
            score += KEYWORD_WEIGHT
    return score


def rank_templates(templates: list[dict], topic: str) -> list[tuple[dict, int]]:
    """Return [(template, score)] sorted by score desc, then original order."""
    topic_lower = topic.lower()
    scored = [(t, score_template(t, topic_lower)) for t in templates]
    scored.sort(key=lambda pair: -pair[1])  # stable sort keeps JSON order on ties
    return scored


def suggest(topic: str, top_n: int = 3, templates: list[dict] | None = None) -> list[tuple[dict, int]]:
    templates = templates if templates is not None else load_templates()
    ranked = rank_templates(templates, topic)
    top = [pair for pair in ranked if pair[1] > 0][:top_n]
    if not top:  # no signal at all → fall back to first N by declared order
        top = ranked[:top_n]
    return top


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Thai output on Windows cp1252 consoles
    parser = argparse.ArgumentParser(description="Rank hook templates for a Shorts topic.")
    parser.add_argument("--topic", required=True, help="Topic string (TH or EN)")
    parser.add_argument("--top", type=int, default=3, help="How many suggestions (default 3)")
    args = parser.parse_args()

    results = suggest(args.topic, top_n=args.top)
    print(f"Top {len(results)} hook templates for: {args.topic!r}\n")
    for i, (tpl, score) in enumerate(results, 1):
        print(f"{i}. [{score}] {tpl['name']} ({tpl['id']})")
        print(f"   TH formula : {tpl['formula_th']}")
        print(f"   EN formula : {tpl['formula_en']}")
        print(f"   Evidence   : {tpl['evidence_url']}")
        print("   Examples:")
        for ex in tpl["example_titles"]:
            print(f"     - {ex}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
