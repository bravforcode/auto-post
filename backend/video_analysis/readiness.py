"""Deterministic readiness checks for analysis-to-publishing decisions."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def _get(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(name, default)
    return getattr(value, name, default)


def _coverage(result: Mapping[str, Any], stage: str, nested: Any) -> dict[str, Any] | None:
    top_level = result.get("coverage")
    if isinstance(top_level, Mapping):
        value = top_level.get(stage)
        if isinstance(value, Mapping):
            return dict(value)
    value = _get(nested, "coverage")
    return dict(value) if isinstance(value, Mapping) else None


def _stage_complete(coverage: Mapping[str, Any] | None, stage: str) -> bool | None:
    if not coverage:
        return None
    if isinstance(coverage.get("complete"), bool):
        return coverage["complete"]
    value = coverage.get(stage)
    if isinstance(value, Mapping):
        complete = value.get("complete")
    else:
        complete = value
    return complete if isinstance(complete, bool) else None


def _analysis_evidence_references(value: Any, *, collect_strings: bool = False) -> set[str]:
    if isinstance(value, Mapping):
        refs: set[str] = set()
        for key, nested in value.items():
            key_name = str(key).lower()
            if key_name in {"evidence_ref", "evidence_id", "evidence_refs", "evidence_ids"}:
                refs.update(_analysis_evidence_references(nested, collect_strings=True))
            elif isinstance(nested, (Mapping, list, tuple, set)):
                refs.update(_analysis_evidence_references(nested, collect_strings=False))
        return refs
    if isinstance(value, (list, tuple, set)):
        refs: set[str] = set()
        for nested in value:
            refs.update(_analysis_evidence_references(nested, collect_strings=collect_strings))
        return refs
    if collect_strings and isinstance(value, str) and value:
        return {value}
    return set()


def _analysis_evidence_is_publishable(result: Mapping[str, Any]) -> str:
    analysis = result.get("analysis")
    if not isinstance(analysis, Mapping):
        return "missing"
    refs = _analysis_evidence_references(analysis)
    if not refs:
        return "missing" if any(analysis.get(key) for key in ("summary", "hook", "call_to_action", "key_points")) else "none"
    evidence = result.get("evidence")
    by_id = {
        str(item.get("id")): item
        for item in evidence
        if isinstance(item, Mapping) and item.get("id")
    } if isinstance(evidence, list) else {}
    for reference in refs:
        item = by_id.get(reference)
        if not item:
            return "missing"
        verification = str(item.get("verification") or "").lower()
        try:
            confidence = float(item.get("confidence") or 0.0)
        except (TypeError, ValueError):
            confidence = 0.0
        if verification == "not_verified" or confidence <= 0.0:
            return "unverified"
    return "supported"


def evaluate_analysis_readiness(
    result: Mapping[str, Any],
    requested_options: Any | None = None,
) -> dict[str, Any]:
    """Return stable blockers for a result that may feed publishing.

    Missing coverage is deliberately blocking for requested stages. A decoder
    frame, OCR observation, and VLM observation are separate measurements.
    """
    options = requested_options or {}
    blockers: list[str] = []
    warnings: list[str] = []

    status = str(result.get("status") or "unknown")
    if status != "completed":
        blockers.append(f"analysis_status_{status}")

    source = result.get("source")
    retrieval_status = str(_get(source, "retrieval_status", "unknown"))
    if retrieval_status not in {"retrieved", "available", "complete"}:
        blockers.append(f"source_{retrieval_status}")

    transcript = result.get("transcript")
    if bool(_get(options, "transcribe", True)):
        transcript_status = str(_get(transcript, "status", "not_found"))
        if transcript_status not in {"available", "completed"}:
            blockers.append("transcript_unavailable")
        transcript_coverage = _coverage(result, "transcript", transcript)
        complete = _stage_complete(transcript_coverage, "transcript")
        if complete is False:
            blockers.append("transcript_coverage_incomplete")
        elif complete is None:
            blockers.append("transcript_coverage_missing")

    visual = result.get("visual_analysis")
    if bool(_get(options, "analyze_visuals", True)):
        visual_status = str(_get(visual, "status", "not_found"))
        if visual_status not in {"available", "completed"}:
            blockers.append("visual_unavailable")
        visual_coverage = _coverage(result, "visual", visual)
        ocr_complete = _stage_complete(visual_coverage, "ocr")
        vision_complete = _stage_complete(visual_coverage, "vision")
        if ocr_complete is False:
            blockers.append("ocr_coverage_incomplete")
        elif ocr_complete is None:
            blockers.append("ocr_coverage_missing")
        if vision_complete is False:
            blockers.append("vision_coverage_incomplete")
        elif vision_complete is None:
            blockers.append("vision_coverage_missing")

    analysis = result.get("analysis")
    has_analysis = isinstance(analysis, Mapping) and any(
        analysis.get(key)
        for key in ("summary", "hook", "call_to_action", "key_points")
    )
    if has_analysis:
        evidence_state = _analysis_evidence_is_publishable(result)
        if evidence_state == "missing":
            blockers.append("analysis_evidence_missing")
        elif evidence_state == "unverified":
            blockers.append("analysis_evidence_unverified")

    if status == "partial":
        warnings.append("result_is_partial")
    limitations = result.get("limitations")
    if isinstance(limitations, list):
        warnings.extend(str(item) for item in limitations if item)

    score = max(0.0, round(1.0 - (0.15 * len(blockers)), 3))
    return {
        "ready": not blockers,
        "blocking_reasons": blockers,
        "warnings": warnings,
        "score": score,
    }
