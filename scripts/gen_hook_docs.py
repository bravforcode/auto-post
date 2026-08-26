"""Generate docs/HOOK_TEMPLATES.md from config/hook_templates.json (single source of truth)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
data = json.loads((ROOT / "config" / "hook_templates.json").read_text(encoding="utf-8"))
if isinstance(data, dict):
    tpl = data.get("items", [data])
else:
    tpl = data

out = [
    "# Hook Template Library",
    "",
    "> Generated from `config/hook_templates.json` (single source of truth). "
    "Evidence anchors reference real rows in `docs/trend_report.md` (TH snapshot 2026-08-26).",
    "",
]
for t in tpl:
    out += [
        f"## {t['name']} (`{t['id']}`)",
        "",
        f"**Formula (TH):** {t.get('formula_th', '-')}",
        "",
        f"**Formula (EN):** {t['formula_en']}",
        "",
        f"**Niches:** {', '.join(t.get('niches', []))}",
        "",
        f"**Evidence:** {t.get('evidence_url', '-')}",
        "",
        f"**Anchor (live TH data):** {t.get('evidence_anchor', '-')}",
        "",
        "**Example titles:**",
    ]
    out += [f"- {x}" for x in t.get("example_titles", [])]
    out.append("")

dst = ROOT / "docs" / "HOOK_TEMPLATES.md"
dst.write_text("\n".join(out), encoding="utf-8")
print(f"written {len(tpl)} templates -> {dst}")
