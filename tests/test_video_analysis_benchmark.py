import json
import sys

import pytest

from evaluation.video_analysis_benchmark import (
    aggregate,
    acceptance_reasons,
    DEFAULT_ACCEPTANCE_POLICY,
    EXACT_MATCH_ACCEPTANCE_POLICY,
    EXACT_MATCH_ACCEPTANCE_POLICY_NAME,
    EXACT_MATCH_ACCEPTANCE_POLICY_SCOPE,
    manifest_is_human_annotated,
    ocr_exact_match,
    main,
    score_entry,
    select_model,
)


def test_benchmark_scores_hash_backed_prediction() -> None:
    gold = {
        "id": "clip-1",
        "ground_truth": {
            "transcript": "สวัสดี ราคา 50%",
            "ocr": "ราคา 50%",
            "critical_tokens": ["50%"],
        },
    }
    prediction = {
        "entry_id": "clip-1",
        "model": "candidate-a",
        "transcript": "สวัสดี ราคา 50%",
        "ocr": [{"ocr_text": "ราคา 50%"}],
        "media_sha256": "a" * 64,
        "audio_sha256": "b" * 64,
        "frames": [{"artifact_sha256": "c" * 64}],
        "evidence_ledger": [{"id": "frame.1"}],
        "latency_ms": 10,
    }
    score = score_entry(gold, prediction)
    assert score["transcript_cer"] == 0
    assert score["ocr_recall"] == 1
    assert score["critical_token_recall"] == 1
    assert score["provenance_completeness"] == 1
    assert aggregate([score])[0]["model"] == "candidate-a"


def test_empty_predictions_do_not_select_model() -> None:
    assert aggregate([]) == []


def test_model_selection_requires_complete_corpus() -> None:
    scores = [
        {
            "entry_id": "clip-1",
            "model": "fast-but-incomplete",
            "transcript_cer": 0,
            "ocr_recall": 1,
            "critical_token_recall": 1,
            "provenance_completeness": 1,
            "latency_ms": 1,
        },
        {
            "entry_id": "clip-1",
            "model": "complete-model",
            "transcript_cer": 0.1,
            "ocr_recall": 1,
            "critical_token_recall": 1,
            "provenance_completeness": 1,
            "latency_ms": 2,
        },
        {
            "entry_id": "clip-2",
            "model": "complete-model",
            "transcript_cer": 0.1,
            "ocr_recall": 1,
            "critical_token_recall": 1,
            "provenance_completeness": 1,
            "latency_ms": 2,
        },
    ]
    rows = aggregate(scores, expected_entries=2)
    by_model = {row["model"]: row for row in rows}
    assert by_model["complete-model"]["complete_corpus"] is True
    assert by_model["fast-but-incomplete"]["complete_corpus"] is False


def test_benchmark_acceptance_gate_rejects_low_quality_complete_model() -> None:
    row = {
        "model": "fast-low-quality",
        "complete_corpus": True,
        "transcript_accuracy": 0.70,
        "mean_ocr_recall": 0.60,
        "mean_critical_token_recall": 0.90,
        "mean_provenance_completeness": 1.0,
        "mean_latency_ms": 10,
    }
    reasons = acceptance_reasons(row)
    assert "transcript_accuracy_below_floor" in reasons
    assert "ocr_recall_below_floor" in reasons
    assert select_model([row]) is None


@pytest.mark.parametrize(
    ("metric", "reason"),
    [
        ("transcript_accuracy", "transcript_accuracy_below_floor"),
        ("mean_ocr_recall", "ocr_recall_below_floor"),
        ("mean_critical_token_recall", "critical_token_recall_below_floor"),
        ("mean_provenance_completeness", "provenance_completeness_below_floor"),
    ],
)
def test_exact_policy_rejects_complete_row_with_metric_below_one(
    metric: str,
    reason: str,
) -> None:
    row = {
        "model": "almost-exact",
        "complete_corpus": True,
        "transcript_accuracy": 1.0,
        "mean_ocr_recall": 1.0,
        "mean_ocr_exact_match": 1.0,
        "mean_critical_token_recall": 1.0,
        "mean_provenance_completeness": 1.0,
        "mean_latency_ms": 10,
    }
    row[metric] = 0.999999

    assert reason in acceptance_reasons(row, EXACT_MATCH_ACCEPTANCE_POLICY)
    assert select_model([row], EXACT_MATCH_ACCEPTANCE_POLICY) is None


def test_exact_policy_accepts_complete_all_one_row() -> None:
    row = {
        "model": "exact-model",
        "complete_corpus": True,
        "transcript_accuracy": 1.0,
        "mean_ocr_recall": 1.0,
        "mean_ocr_exact_match": 1.0,
        "mean_critical_token_recall": 1.0,
        "mean_provenance_completeness": 1.0,
        "mean_latency_ms": 10,
    }

    assert acceptance_reasons(row, EXACT_MATCH_ACCEPTANCE_POLICY) == []
    assert select_model([row], EXACT_MATCH_ACCEPTANCE_POLICY) == "exact-model"


def test_cli_require_exact_reports_policy_and_accepts_human_exact_model(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    manifest_path = tmp_path / "manifest.json"
    predictions_path = tmp_path / "predictions.json"
    manifest_path.write_text(
        json.dumps({
            "human_annotated": True,
            "entries": [{
                "id": "clip-1",
                "ground_truth": {
                    "transcript": "hello",
                    "ocr": "price",
                    "critical_tokens": ["hello"],
                },
            }],
        }),
        encoding="utf-8",
    )
    predictions_path.write_text(
        json.dumps({
            "predictions": [{
                "entry_id": "clip-1",
                "model": "exact-model",
                "transcript": "hello",
                "ocr": "price",
                "media_sha256": "a" * 64,
                "audio_sha256": "b" * 64,
                "frames": [{"artifact_sha256": "c" * 64}],
                "evidence_ledger": [{"id": "frame.1"}],
            }],
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "video_analysis_benchmark.py",
            "--manifest",
            str(manifest_path),
            "--predictions",
            str(predictions_path),
            "--require-exact",
        ],
    )

    assert main() == 0
    result = json.loads(capsys.readouterr().out)
    assert result["require_exact"] is True
    assert result["acceptance_policy_name"] == EXACT_MATCH_ACCEPTANCE_POLICY_NAME
    assert result["acceptance_policy_scope"] == EXACT_MATCH_ACCEPTANCE_POLICY_SCOPE
    assert result["selected_model"] == "exact-model"
    assert result["manifest_validation"] == {
        "human_annotated": True,
        "accepted": True,
        "rejection_reason": None,
    }


def test_manifest_metadata_human_annotated_true_is_accepted() -> None:
    assert manifest_is_human_annotated({"metadata": {"human_annotated": True}}) is True


def test_manifest_top_level_true_is_not_overridden_by_metadata_false() -> None:
    assert manifest_is_human_annotated({
        "human_annotated": True,
        "metadata": {"human_annotated": False},
    }) is True


@pytest.mark.parametrize(
    "manifest",
    [
        {},
        {"human_annotated": False},
        {"human_annotated": 1},
        {"metadata": {"human_annotated": False}},
        {"metadata": {"human_annotated": "true"}},
    ],
)
def test_manifest_human_annotation_is_fail_closed_without_boolean_true(
    manifest: dict,
) -> None:
    assert manifest_is_human_annotated(manifest) is False


def test_exact_ocr_rejects_extra_text() -> None:
    gold = {"id": "clip-1", "ground_truth": {"ocr": "abc"}}
    prediction = {"entry_id": "clip-1", "model": "extra-text", "ocr": "abcd"}
    score = score_entry(gold, prediction)
    ranking = aggregate([score], expected_entries=1)

    assert ocr_exact_match("abc", "abcd") is False
    assert score["ocr_recall"] == 1
    assert score["ocr_exact_match"] == 0
    assert select_model(ranking, EXACT_MATCH_ACCEPTANCE_POLICY) is None
    assert "ocr_exact_match_below_floor" in acceptance_reasons(
        ranking[0], EXACT_MATCH_ACCEPTANCE_POLICY
    )


def test_exact_ocr_rejects_incorrect_character() -> None:
    gold = {"id": "clip-1", "ground_truth": {"ocr": "abc"}}
    prediction = {"entry_id": "clip-1", "model": "wrong-character", "ocr": "axc"}
    score = score_entry(gold, prediction)

    assert ocr_exact_match("abc", "axc") is False
    assert score["ocr_exact_match"] == 0


def test_exact_ocr_accepts_normalized_case_and_whitespace() -> None:
    assert ocr_exact_match("  AbC\n\tDeF  ", "abc def") is True


def test_cli_require_exact_rejects_non_human_manifest(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    manifest_path = tmp_path / "manifest.json"
    predictions_path = tmp_path / "predictions.json"
    manifest_path.write_text(
        json.dumps({
            "human_annotated": False,
            "entries": [{
                "id": "clip-1",
                "ground_truth": {"transcript": "hello", "ocr": "abc"},
            }],
        }),
        encoding="utf-8",
    )
    predictions_path.write_text(
        json.dumps({
            "predictions": [{
                "entry_id": "clip-1",
                "model": "candidate",
                "transcript": "hello",
                "ocr": "abc",
                "media_sha256": "a" * 64,
                "audio_sha256": "b" * 64,
                "frames": [{"artifact_sha256": "c" * 64}],
                "evidence_ledger": [{"id": "frame.1"}],
            }],
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", [
        "video_analysis_benchmark.py", "--manifest", str(manifest_path),
        "--predictions", str(predictions_path), "--require-exact",
    ])

    assert main() == 0
    result = json.loads(capsys.readouterr().out)
    assert result["selected_model"] is None
    assert result["manifest_validation"] == {
        "human_annotated": False,
        "accepted": False,
        "rejection_reason": "manifest_not_human_annotated",
    }
    assert result["selection_rejections"]["__manifest__"] == [
        "manifest_not_human_annotated",
    ]


def test_cli_default_policy_still_selects_substring_ocr_match(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    manifest_path = tmp_path / "manifest.json"
    predictions_path = tmp_path / "predictions.json"
    manifest_path.write_text(
        json.dumps({
            "entries": [{
                "id": "clip-1",
                "ground_truth": {"transcript": "hello", "ocr": "abc"},
            }],
        }),
        encoding="utf-8",
    )
    predictions_path.write_text(
        json.dumps({
            "predictions": [{
                "entry_id": "clip-1",
                "model": "default-model",
                "transcript": "hello",
                "ocr": "abcd",
                "media_sha256": "a" * 64,
                "audio_sha256": "b" * 64,
                "frames": [{"artifact_sha256": "c" * 64}],
                "evidence_ledger": [{"id": "frame.1"}],
            }],
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", [
        "video_analysis_benchmark.py", "--manifest", str(manifest_path),
        "--predictions", str(predictions_path),
    ])

    assert main() == 0
    result = json.loads(capsys.readouterr().out)
    assert result["selected_model"] == "default-model"
    assert "require_exact" not in result


def test_benchmark_selection_requires_quality_and_complete_corpus() -> None:
    rows = [
        {
            "model": "incomplete-perfect",
            "complete_corpus": False,
            "transcript_accuracy": 1.0,
            "mean_ocr_recall": 1.0,
            "mean_critical_token_recall": 1.0,
            "mean_provenance_completeness": 1.0,
            "mean_latency_ms": 1,
            "measured_score": 1.0,
        },
        {
            "model": "complete-acceptable",
            "complete_corpus": True,
            "transcript_accuracy": 0.90,
            "mean_ocr_recall": 0.90,
            "mean_critical_token_recall": 0.95,
            "mean_provenance_completeness": 1.0,
            "mean_latency_ms": 20,
            "measured_score": 0.85,
        },
    ]
    assert select_model(rows) == "complete-acceptable"
