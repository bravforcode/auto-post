"""Validate the checked-in worker contract without contacting any provider."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "contracts" / "social_video_analysis.schema.json"
FIXTURE_PATH = ROOT / "tests" / "fixtures" / "video_analysis" / "public_partial.json"
sys.path.insert(0, str(ROOT))

from backend.video_analysis.schemas import validate_video_analysis_contract


def validate_json_schema(schema: dict, fixture: dict) -> None:
    """Validate a payload against the checked-in Draft 2020-12 schema."""
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    errors = sorted(validator.iter_errors(fixture), key=lambda error: list(error.absolute_path))
    if not errors:
        return
    error = errors[0]
    location = ".".join(str(part) for part in error.absolute_path) or "<root>"
    raise ValueError(f"schema validation failed at {location}: {error.message}")


def main() -> int:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

    try:
        validate_json_schema(schema, fixture)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    missing = sorted(set(schema.get("required", ())) - set(fixture))
    if missing:
        raise SystemExit("contract fixture is missing required fields")
    for field, definition in (schema.get("properties") or {}).items():
        if field in fixture and "const" in definition and fixture[field] != definition["const"]:
            raise SystemExit(f"contract constant mismatch: {field}")
    validate_video_analysis_contract(fixture)
    print("CONTRACT_OK schema=1.0.0 fixture=public_partial")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
