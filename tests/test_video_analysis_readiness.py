from __future__ import annotations

import pytest

from backend.video_analysis.readiness import evaluate_analysis_readiness
from backend.video_analysis.schemas import (
    VideoAnalysisJobCreate,
    VideoAnalysisContract,
    normalize_worker_result,
)


def test_unknown_worker_status_is_not_promoted_to_completed() -> None:
    result = normalize_worker_result(
        {
            "status": "future_status",
            "source": {"url": "https://example.com/video"},
            "analysis": {},
            "transcript": {"status": "not_found", "segments": []},
            "visual_analysis": {"status": "not_found", "frames": []},
        },
        job_id="job-status",
        source_url="https://example.com/video",
        mode="deep",
        allow_cloud_media=False,
        save_media=False,
    )
    assert result["status"] == "partial"


def test_contract_rejects_an_analysis_reference_that_has_no_evidence() -> None:
    value = {
        "schema_version": "1.0.0",
        "contract_type": "social_video_analysis",
        "job": {"id": "job-evidence", "mode": "deep", "allow_cloud_media": False, "save_media": False},
        "source": {"url": "https://example.com/video", "access_mode": "public_only"},
        "status": "partial",
        "evidence": [],
        "timeline": [],
        "transcript": {"status": "not_found", "segments": []},
        "visual_analysis": {"status": "not_found", "frames": []},
        "analysis": {"summary": "unsupported", "evidence_refs": ["missing.1"]},
        "provenance": {"public_only": True, "retrieved_at": "2026-09-16T00:00:00+00:00", "provider_calls": []},
        "limitations": ["No media"],
    }
    with pytest.raises(ValueError, match="missing.1"):
        VideoAnalysisContract.model_validate(value)


def test_readiness_reports_stage_specific_blockers() -> None:
    result = {
        "status": "partial",
        "source": {"retrieval_status": "metadata_only"},
        "evidence": [],
        "analysis": {"summary": "metadata summary", "evidence_refs": []},
        "transcript": {"status": "partial", "coverage": {"complete": False}},
        "visual_analysis": {
            "status": "available",
            "coverage": {"ocr": {"complete": False}, "vision": {"complete": False}},
        },
    }
    readiness = evaluate_analysis_readiness(
        result,
        VideoAnalysisJobCreate(url="https://example.com/video").options,
    )
    assert readiness["ready"] is False
    assert "analysis_status_partial" in readiness["blocking_reasons"]
    assert "source_metadata_only" in readiness["blocking_reasons"]
    assert "transcript_coverage_incomplete" in readiness["blocking_reasons"]
    assert "ocr_coverage_incomplete" in readiness["blocking_reasons"]
    assert "vision_coverage_incomplete" in readiness["blocking_reasons"]


def test_readiness_rejects_analysis_refs_that_are_only_unverified_placeholders() -> None:
    result = {
        "status": "completed",
        "source": {"retrieval_status": "retrieved"},
        "evidence": [{
            "id": "derived-ref",
            "kind": "derived",
            "source": "worker_output_reference",
            "verification": "not_verified",
            "confidence": 0.0,
        }],
        "analysis": {"summary": "unverified", "evidence_refs": ["derived-ref"]},
        "transcript": {"status": "not_found", "segments": []},
        "visual_analysis": {"status": "not_found", "frames": []},
    }
    options = VideoAnalysisJobCreate(url="https://example.com/video").options.model_copy(
        update={"transcribe": False, "analyze_visuals": False},
    )
    readiness = evaluate_analysis_readiness(result, options)
    assert readiness["ready"] is False
    assert "analysis_evidence_unverified" in readiness["blocking_reasons"]
