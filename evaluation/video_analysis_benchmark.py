"""Deterministic benchmark and model-selection utility for social-video analysis.

The runner deliberately does not download media or call hosted providers. A
separate local runner writes predictions keyed by ``entry_id`` and ``model``;
this utility scores those predictions against the checked-in manifest and
chooses a model only from measured results.
"""
from __future__ import annotations

import argparse
import json
import platform
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _text(value: Any) -> str:
    return unicodedata.normalize("NFKC", str(value or "")).lower().strip()


def _compact(value: Any) -> str:
    return re.sub(r"\s+", " ", _text(value))


def _distance(left: str, right: str) -> int:
    previous = list(range(len(right) + 1))
    for i, char in enumerate(left, 1):
        current = [i]
        for j, other in enumerate(right, 1):
            current.append(min(
                current[-1] + 1,
                previous[j] + 1,
                previous[j - 1] + (char != other),
            ))
        previous = current
    return previous[-1]


def cer(reference: Any, hypothesis: Any) -> float:
    expected = _compact(reference)
    actual = _compact(hypothesis)
    if not expected:
        return 0.0 if not actual else 1.0
    return min(1.0, _distance(expected, actual) / len(expected))


def critical_token_recall(expected: list[Any], actual: Any) -> float:
    tokens = [_compact(item) for item in expected if _compact(item)]
    if not tokens:
        return 1.0
    haystack = _compact(actual)
    return sum(token in haystack for token in tokens) / len(tokens)


def _prediction_ocr(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " ".join(_prediction_ocr(item) for item in value)
    if isinstance(value, dict):
        if value.get("ocr_text"):
            return str(value["ocr_text"])
        if value.get("text"):
            return str(value["text"])
        return " ".join(_prediction_ocr(item) for item in value.values())
    return ""


# These are quality floors for model selection, not a claim that a model is
# production-accurate. The corpus must be representative and human-checked
# before a selected model is promoted.
DEFAULT_ACCEPTANCE_POLICY: dict[str, float] = {
    "min_transcript_accuracy": 0.85,
    "min_ocr_recall": 0.80,
    "min_critical_token_recall": 0.90,
    "min_provenance_completeness": 1.0,
}

# This proves exact match only against the human-annotated corpus; it does not
# prove production OCR is 100%.
EXACT_MATCH_ACCEPTANCE_POLICY_NAME = "exact_human_annotated_corpus_match"
EXACT_MATCH_ACCEPTANCE_POLICY_SCOPE = (
    "Exact match only against the human-annotated corpus; this does not prove "
    "production OCR is 100%."
)
EXACT_MATCH_ACCEPTANCE_POLICY: dict[str, float] = {
    "min_transcript_accuracy": 1.0,
    "min_ocr_recall": 1.0,
    "min_ocr_exact_match": 1.0,
    "min_critical_token_recall": 1.0,
    "min_provenance_completeness": 1.0,
}
EXACT_MATCH_SELECTION_POLICY = (
    "EXACT_MATCH_ACCEPTANCE_POLICY requires complete_corpus plus "
    "transcript_accuracy >= 1.0, mean_ocr_recall >= 1.0, "
    "mean_ocr_exact_match >= 1.0, "
    "mean_critical_token_recall >= 1.0, and "
    "mean_provenance_completeness >= 1.0; latency is a tie-breaker only; "
    "exact match is bounded to the human-annotated corpus and does not prove "
    "production OCR is 100%"
)


def ocr_recall(expected: Any, actual: Any) -> float:
    expected_text = _compact(expected)
    if not expected_text:
        return 1.0
    actual_text = _compact(_prediction_ocr(actual))
    if not actual_text:
        return 0.0
    expected_tokens = [token for token in re.split(r"\s+", expected_text) if token]
    return sum(token in actual_text for token in expected_tokens) / len(expected_tokens)


def ocr_exact_match(expected: Any, actual: Any) -> bool:
    """Compare normalized OCR strings without allowing extra or wrong text."""
    return _compact(expected) == _compact(_prediction_ocr(actual))


def provenance_completeness(prediction: dict[str, Any]) -> float:
    checks = [
        bool(prediction.get("media_sha256") or prediction.get("media", {}).get("sha256")),
        bool(prediction.get("audio_sha256") or prediction.get("transcript", {}).get("audio_sha256")),
        bool(prediction.get("frames") or prediction.get("visual_analysis", {}).get("frames")),
        bool(prediction.get("evidence_ledger") or prediction.get("visual_analysis", {}).get("evidence_ledger")),
    ]
    return sum(checks) / len(checks)


def score_entry(gold: dict[str, Any], prediction: dict[str, Any]) -> dict[str, Any]:
    truth = gold.get("ground_truth") or {}
    transcript = prediction.get("transcript", prediction.get("text", ""))
    if isinstance(transcript, dict):
        transcript = transcript.get("text", "")
    ocr = prediction.get("ocr", prediction.get("visual_analysis", {}).get("detected_text", ""))
    critical = truth.get("critical_tokens") or []
    return {
        "entry_id": gold.get("id"),
        "model": prediction.get("model") or "unknown",
        "transcript_cer": cer(truth.get("transcript", ""), transcript),
        "ocr_recall": ocr_recall(truth.get("ocr", ""), ocr),
        "ocr_exact_match": float(ocr_exact_match(truth.get("ocr", ""), ocr)),
        "critical_token_recall": critical_token_recall(critical, transcript) if critical else 1.0,
        "provenance_completeness": provenance_completeness(prediction),
        "latency_ms": float(prediction.get("latency_ms", 0) or 0),
        "status": prediction.get("status", "unknown"),
    }


def aggregate(scores: list[dict[str, Any]], expected_entries: int | None = None) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for score in scores:
        groups[score["model"]].append(score)
    rows = []
    for model, values in sorted(groups.items()):
        def mean(key: str) -> float:
            return sum(float(item.get(key, 0.0)) for item in values) / len(values)
        transcript_accuracy = 1.0 - mean("transcript_cer")
        measured_score = (
            0.40 * transcript_accuracy
            + 0.25 * mean("ocr_recall")
            + 0.20 * mean("critical_token_recall")
            + 0.15 * mean("provenance_completeness")
        )
        rows.append({
            "model": model,
            "entries": len(values),
            "coverage": round(len({item["entry_id"] for item in values}) / expected_entries, 6)
            if expected_entries
            else 1.0,
            "complete_corpus": not expected_entries or len({item["entry_id"] for item in values}) >= expected_entries,
            "transcript_accuracy": round(transcript_accuracy, 6),
            "mean_transcript_cer": round(mean("transcript_cer"), 6),
            "mean_ocr_recall": round(mean("ocr_recall"), 6),
            "mean_ocr_exact_match": round(mean("ocr_exact_match"), 6),
            "mean_critical_token_recall": round(mean("critical_token_recall"), 6),
            "mean_provenance_completeness": round(mean("provenance_completeness"), 6),
            "mean_latency_ms": round(mean("latency_ms"), 3),
            "measured_score": round(measured_score, 6),
        })
    return sorted(rows, key=lambda row: (-row["measured_score"], row["mean_latency_ms"], row["model"]))


def acceptance_reasons(
    row: dict[str, Any],
    policy: dict[str, float] | None = None,
) -> list[str]:
    """Return deterministic reasons a benchmark row cannot be promoted."""
    thresholds = {**DEFAULT_ACCEPTANCE_POLICY, **(policy or {})}
    reasons: list[str] = []
    if not row.get("complete_corpus", False):
        reasons.append("incomplete_corpus")
    if float(row.get("transcript_accuracy", 0.0) or 0.0) < thresholds["min_transcript_accuracy"]:
        reasons.append("transcript_accuracy_below_floor")
    if float(row.get("mean_ocr_recall", 0.0) or 0.0) < thresholds["min_ocr_recall"]:
        reasons.append("ocr_recall_below_floor")
    if "min_ocr_exact_match" in thresholds and float(
        row.get("mean_ocr_exact_match", 0.0) or 0.0
    ) < thresholds["min_ocr_exact_match"]:
        reasons.append("ocr_exact_match_below_floor")
    if float(row.get("mean_critical_token_recall", 0.0) or 0.0) < thresholds["min_critical_token_recall"]:
        reasons.append("critical_token_recall_below_floor")
    if float(row.get("mean_provenance_completeness", 0.0) or 0.0) < thresholds["min_provenance_completeness"]:
        reasons.append("provenance_completeness_below_floor")
    return reasons


def select_model(
    ranking: list[dict[str, Any]],
    policy: dict[str, float] | None = None,
) -> str | None:
    """Select only a complete model that passes every quality floor."""
    for row in ranking:
        if not acceptance_reasons(row, policy):
            return row.get("model")
    return None


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def manifest_is_human_annotated(manifest: Any) -> bool:
    if not isinstance(manifest, dict):
        return False
    metadata = manifest.get("metadata")
    return (
        manifest.get("human_annotated") is True
        or isinstance(metadata, dict)
        and metadata.get("human_annotated") is True
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--predictions", type=Path, help="JSON list or {predictions: [...]} from a local runner")
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--require-exact",
        action="store_true",
        help="Require exact match against the human-annotated corpus for model selection",
    )
    args = parser.parse_args()
    manifest = load_json(args.manifest)
    entries = manifest.get("entries", []) if isinstance(manifest, dict) else []
    by_id = {str(entry.get("id")): entry for entry in entries if isinstance(entry, dict) and entry.get("id")}
    predictions = []
    if args.predictions:
        raw_predictions = load_json(args.predictions)
        predictions = raw_predictions.get("predictions", []) if isinstance(raw_predictions, dict) else raw_predictions
    scores = [
        score_entry(by_id[str(item.get("entry_id"))], item)
        for item in predictions
        if isinstance(item, dict) and str(item.get("entry_id")) in by_id
    ]
    ranking = aggregate(scores, expected_entries=len(entries))
    acceptance_policy = (
        EXACT_MATCH_ACCEPTANCE_POLICY
        if args.require_exact
        else DEFAULT_ACCEPTANCE_POLICY
    )
    manifest_human_annotated = manifest_is_human_annotated(manifest)
    selected_model = (
        select_model(ranking, acceptance_policy)
        if not args.require_exact or manifest_human_annotated
        else None
    )
    selection_rejections = {
        row["model"]: acceptance_reasons(row, acceptance_policy)
        for row in ranking
        if acceptance_reasons(row, acceptance_policy)
    }
    if args.require_exact and not manifest_human_annotated:
        selection_rejections["__manifest__"] = ["manifest_not_human_annotated"]
    result = {
        "schema_version": "1",
        "generated_at": datetime.now(UTC).isoformat(),
        "environment": {"python": sys.version.split()[0], "platform": platform.platform()},
        "manifest_entries": len(entries),
        "prediction_count": len(predictions),
        "scored_count": len(scores),
        "status": "completed" if scores else "not_run",
        "scores": scores,
        "model_ranking": ranking,
        "selected_model": selected_model,
        "acceptance_policy": acceptance_policy,
        "selection_rejections": selection_rejections,
        "selection_policy": (
            EXACT_MATCH_SELECTION_POLICY
            if args.require_exact
            else "highest measured composite score among complete models that pass transcript/OCR/critical-token/provenance floors; latency is a tie-breaker only; no model is selected without a complete measured corpus"
        ),
    }
    if args.require_exact:
        result.update({
            "require_exact": True,
            "acceptance_policy_name": EXACT_MATCH_ACCEPTANCE_POLICY_NAME,
            "acceptance_policy_scope": EXACT_MATCH_ACCEPTANCE_POLICY_SCOPE,
            "manifest_validation": {
                "human_annotated": manifest_human_annotated,
                "accepted": manifest_human_annotated,
                "rejection_reason": None
                if manifest_human_annotated
                else "manifest_not_human_annotated",
            },
        })
    serialized = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized, encoding="utf-8")
    else:
        print(serialized, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
