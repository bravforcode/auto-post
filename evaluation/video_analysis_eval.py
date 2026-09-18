"""Deterministic contract/evidence evaluation; no network or provider calls."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from backend.video_analysis.schemas import validate_video_analysis_contract

ALLOWED_STATUSES = {
    "queued",
    "running",
    "completed",
    "partial",
    "failed",
    "blocked_public_access",
    "requires_user_action",
}


def evaluate(path: Path) -> list[str]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    errors: list[str] = []
    try:
        validate_video_analysis_contract(payload)
    except Exception as exc:
        errors.append(f"contract: {exc}")
    required = ["schema_version", "contract_type", "source", "evidence", "timeline", "provenance", "limitations"]
    errors.extend(f"missing:{key}" for key in required if key not in payload)
    if payload.get("schema_version") != "1.0.0": errors.append("schema_version mismatch")
    if payload.get("contract_type") != "social_video_analysis": errors.append("contract_type mismatch")
    if (payload.get("job") or {}).get("mode") not in {"fast", "deep", "forensic"}: errors.append("invalid job.mode")
    if (payload.get("job") or {}).get("allow_cloud_media") is not False: errors.append("fixture cloud consent must be false")
    if payload.get("status") not in ALLOWED_STATUSES: errors.append("invalid status")
    if (payload.get("source") or {}).get("access_mode") != "public_only": errors.append("source is not public_only")
    if (payload.get("provenance") or {}).get("public_only") is not True: errors.append("provenance.public_only is not true")
    evidence_ids = {item.get("id") for item in payload.get("evidence", []) if isinstance(item, dict)}
    for item in payload.get("evidence", []):
        if not isinstance(item, dict):
            errors.append("evidence item is not an object")
            continue
        if not {"id", "kind", "source", "verification", "confidence"}.issubset(item):
            errors.append(f"incomplete evidence:{item.get('id', '<missing>')}")
        confidence = item.get("confidence")
        if not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
            errors.append(f"invalid evidence confidence:{item.get('id', '<missing>')}")
    for event in payload.get("timeline", []):
        if not {"id", "start_sec", "evidence_ids"}.issubset(event): errors.append("incomplete timeline event")
        if not isinstance(event.get("start_sec"), (int, float)) or event.get("start_sec") < 0: errors.append("invalid timeline timestamp")
        for evidence_id in event.get("evidence_ids", []):
            if evidence_id not in evidence_ids: errors.append(f"unlinked evidence:{evidence_id}")
    return errors


def main() -> int:
    fixture = Path(__file__).parents[1] / "tests" / "fixtures" / "video_analysis" / "public_partial.json"
    errors = evaluate(fixture)
    print(json.dumps({"fixture": str(fixture), "ok": not errors, "errors": errors}, ensure_ascii=False))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
