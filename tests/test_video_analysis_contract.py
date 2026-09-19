from __future__ import annotations

import asyncio
import json
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.video_analysis.schemas import VideoAnalysisJobCreate, normalize_worker_result


def test_job_defaults_to_local_media_only_and_validates_public_url() -> None:
    job = VideoAnalysisJobCreate(url="https://www.tiktok.com/@example/video/1")
    assert job.options.allow_cloud_media is False
    assert job.options.save_media is False
    assert job.options.frame_rate == 60
    assert job.options.visual_scan == "adaptive"
    with pytest.raises(ValueError):
        VideoAnalysisJobCreate(url="http://127.0.0.1/private")


def test_worker_result_is_normalized_without_claiming_verification() -> None:
    result = normalize_worker_result(
        {
            "source": {"url": "https://example.com/video", "access_mode": "public_only"},
            "metadata": {"title": "Observed title"},
            "evidence": ["public page metadata"],
            "transcript": {"status": "available", "text": "hello", "segments": [{"start": 0.0, "end": 1.2, "text": "hello", "evidence_ref": "transcript.1"}]},
            "visual_analysis": {"status": "partial", "frames": [{"index": 1, "start": 0.5, "ocr_text": "SALE", "evidence_ref": "visual.frame.1"}]},
            "analysis": {"summary": "Observed summary", "evidence_refs": ["transcript.1"]},
            "limitations": ["Frame sampling is bounded."],
        },
        job_id="job-1",
        source_url="https://example.com/video",
        mode="deep",
        allow_cloud_media=False,
        save_media=False,
        worker_id="worker-1",
    )
    assert result["schema_version"] == "1.0.0"
    assert result["provenance"]["public_only"] is True
    assert result["provenance"]["consent"]["allow_cloud_media"] is False
    assert result["evidence"][0]["verification"] == "not_verified"
    assert result["timeline"] == [] or isinstance(result["timeline"], list)
    assert result["transcript"]["segments"][0]["evidence_ids"] == ["transcript.1"]


def test_normalization_persists_control_plane_consent_snapshot() -> None:
    result = normalize_worker_result(
        {
            "source": {"url": "https://example.com/video", "access_mode": "public_only"},
            "status": "completed",
            "evidence": [],
            "transcript": {"status": "not_found", "segments": []},
            "visual_analysis": {"status": "not_found", "frames": []},
            "analysis": {},
            "provenance": {
                "public_only": False,
                "retrieved_at": "2026-09-16T00:00:00+00:00",
                "provider_calls": [],
                "consent": {"allow_cloud_media": False},
            },
            "limitations": [],
        },
        job_id="job-consent",
        source_url="https://example.com/video",
        mode="deep",
        allow_cloud_media=True,
        save_media=True,
        allow_transcript_egress=True,
        worker_id="worker-1",
    )
    assert result["provenance"]["public_only"] is True
    assert result["provenance"]["consent"] == {
        "allow_cloud_media": True,
        "allow_transcript_egress": True,
        "save_media": True,
    }


def test_contract_rejects_malformed_sha256_snapshots() -> None:
    with pytest.raises(ValueError, match="64"):
        normalize_worker_result(
            {
                "status": "partial",
                "source": {"url": "https://example.com/video"},
                "analysis_result_hash": "not-a-sha256",
                "input_sha256": "also-not-a-sha256",
                "transcript": {"status": "not_found", "segments": []},
                "visual_analysis": {"status": "not_found", "frames": []},
                "analysis": {},
            },
            job_id="job-hash",
            source_url="https://example.com/video",
            mode="deep",
            allow_cloud_media=False,
            save_media=False,
        )


def test_contract_rejects_evidence_artifact_ref_without_sha256() -> None:
    with pytest.raises(ValueError, match="artifact_sha256"):
        normalize_worker_result(
            {
                "status": "partial",
                "source": {"url": "https://example.com/video"},
                "evidence": [
                    {
                        "id": "evidence.1",
                        "text": "frame text",
                        "artifact_ref": "artifacts/frame-1.jpg",
                    }
                ],
                "transcript": {"status": "not_found", "segments": []},
                "visual_analysis": {"status": "not_found", "frames": []},
                "analysis": {},
            },
            job_id="job-evidence-hash",
            source_url="https://example.com/video",
            mode="deep",
            allow_cloud_media=False,
            save_media=False,
        )


def test_contract_rejects_verified_claim_with_empty_verified_by() -> None:
    with pytest.raises(ValueError, match="verified_by"):
        normalize_worker_result(
            {
                "status": "partial",
                "source": {"url": "https://example.com/video"},
                "transcript": {"status": "not_found", "segments": []},
                "visual_analysis": {"status": "not_found", "frames": []},
                "analysis": {},
                "claims": [
                    {
                        "id": "claim.1",
                        "claim": "The product costs $10",
                        "verified": True,
                        "verified_by": [],
                    }
                ],
            },
            job_id="job-claim",
            source_url="https://example.com/video",
            mode="deep",
            allow_cloud_media=False,
            save_media=False,
        )


def test_contract_rejects_field_evidence_entry_without_refs() -> None:
    with pytest.raises(ValueError, match="field_evidence"):
        normalize_worker_result(
            {
                "status": "partial",
                "source": {"url": "https://example.com/video"},
                "transcript": {"status": "not_found", "segments": []},
                "visual_analysis": {"status": "not_found", "frames": []},
                "analysis": {"summary": "Observed", "field_evidence": {"summary": []}},
            },
            job_id="job-field-evidence",
            source_url="https://example.com/video",
            mode="deep",
            allow_cloud_media=False,
            save_media=False,
        )


def test_contract_rejects_presidio_used_claim_without_invocation() -> None:
    with pytest.raises(ValueError, match="presidio_invoked"):
        normalize_worker_result(
            {
                "status": "partial",
                "source": {"url": "https://example.com/video"},
                "transcript": {"status": "not_found", "segments": []},
                "visual_analysis": {"status": "not_found", "frames": []},
                "analysis": {},
                "privacy": {"presidio_used": True, "presidio_invoked": False},
            },
            job_id="job-presidio",
            source_url="https://example.com/video",
            mode="deep",
            allow_cloud_media=False,
            save_media=False,
        )


def test_contract_rejects_raw_pii_email_after_presidio_invoked() -> None:
    with pytest.raises(ValueError, match="raw PII"):
        normalize_worker_result(
            {
                "status": "partial",
                "source": {"url": "https://example.com/video"},
                "transcript": {
                    "status": "available",
                    "text": "contact leaked@example.com for details",
                    "segments": [],
                },
                "visual_analysis": {"status": "not_found", "frames": []},
                "analysis": {},
                "privacy": {"presidio_invoked": True},
            },
            job_id="job-pii-rescan",
            source_url="https://example.com/video",
            mode="deep",
            allow_cloud_media=False,
            save_media=False,
        )


def test_contract_endpoint_and_job_creation_are_durable(monkeypatch: pytest.MonkeyPatch) -> None:
    import backend.tasks.video_analysis_tasks as tasks
    from backend.main import app

    monkeypatch.setattr(tasks.analyze_video_job, "delay", lambda **kwargs: None)
    with TestClient(app) as client:
        contract = client.get("/api/v1/video-analysis/contract")
        assert contract.status_code == 200
        assert contract.json()["schema_version"] == "1.0.0"
        response = client.post(
            "/api/v1/video-analysis/jobs",
            json={
                "url": "https://www.tiktok.com/@example/video/1",
                "mode": "forensic",
                "options": {"allow_cloud_media": False, "save_media": False},
            },
        )
        assert response.status_code == 202
        body = response.json()
        assert body["status"] == "queued"
        assert body["allow_cloud_media"] is False
        assert body["save_media"] is False


def test_analysis_submission_is_idempotent(monkeypatch: pytest.MonkeyPatch) -> None:
    import backend.tasks.video_analysis_tasks as tasks
    from backend.main import app

    monkeypatch.setattr(tasks.analyze_video_job, "delay", lambda **kwargs: None)
    key = f"benchmark-{uuid4().hex}"
    headers = {"Idempotency-Key": key}
    with TestClient(app) as client:
        first = client.post(
            "/api/v1/video-analysis/jobs",
            headers=headers,
            json={"url": "https://www.tiktok.com/@example/video/idempotent-1"},
        )
        second = client.post(
            "/api/v1/video-analysis/jobs",
            headers=headers,
            json={"url": "https://www.tiktok.com/@example/video/idempotent-1"},
        )
        conflict = client.post(
            "/api/v1/video-analysis/jobs",
            headers=headers,
            json={"url": "https://www.tiktok.com/@example/video/idempotent-2"},
        )
    assert first.status_code == 202
    assert second.status_code == 202
    assert first.json()["id"] == second.json()["id"]
    assert second.json()["idempotency_key"] == key
    assert conflict.status_code == 409


def test_analysis_dispatch_failure_does_not_echo_broker_details(monkeypatch: pytest.MonkeyPatch) -> None:
    import backend.tasks.video_analysis_tasks as tasks
    from backend.main import app

    def fail_dispatch(**kwargs):
        raise RuntimeError("redis://user:super-secret@broker.internal:6379/1")

    monkeypatch.setattr(tasks.analyze_video_job, "delay", fail_dispatch)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/video-analysis/jobs",
            json={"url": "https://www.tiktok.com/@example/video/dispatch-failure"},
        )
    assert response.status_code == 202
    body = response.json()
    assert body["dispatch"] == {"dispatched": False, "error": "broker_unavailable"}
    assert "super-secret" not in response.text
    assert "broker.internal" not in response.text


def test_analysis_draft_cannot_publish_before_human_approval(monkeypatch: pytest.MonkeyPatch) -> None:
    import backend.tasks.video_analysis_tasks as analysis_tasks
    import backend.tasks.content_engine_tasks as content_tasks
    from backend.app.database import AsyncSessionLocal
    from backend.main import app
    from backend.models.social import SocialPost
    from backend.models.video_analysis import VideoAnalysisJob
    from sqlalchemy import select

    monkeypatch.setattr(analysis_tasks.analyze_video_job, "delay", lambda **kwargs: None)
    monkeypatch.setattr(content_tasks.publish_social_task, "delay", lambda **kwargs: None)

    with TestClient(app) as client:
        created = client.post(
            "/api/v1/video-analysis/jobs",
            json={"url": "https://www.tiktok.com/@example/video/2"},
        )
        assert created.status_code == 202
        job_id = created.json()["id"]

        async def mark_completed() -> None:
            async with AsyncSessionLocal() as db:
                job = (await db.execute(select(VideoAnalysisJob).where(VideoAnalysisJob.id == job_id))).scalar_one()
                job.status = "completed"
                job.result = {
                    "schema_version": "1.0.0",
                    "contract_type": "social_video_analysis",
                    "job": {"id": job_id, "mode": "deep", "allow_cloud_media": False, "save_media": False},
                    "source": {
                        "url": "https://www.tiktok.com/@example/video/2",
                        "access_mode": "public_only",
                        "retrieval_status": "retrieved",
                    },
                    "status": "completed",
                    "analysis": {
                        "hook": "Hook",
                        "summary": "Summary",
                        "call_to_action": "CTA",
                        "evidence_refs": ["e-source"],
                    },
                    "evidence": [
                        {
                            "id": "e-source",
                            "kind": "source_metadata",
                            "source": "public_page",
                            "verification": "observed",
                            "confidence": 1.0,
                            "text": "Observed public source metadata.",
                        },
                        {
                            "id": "e-transcript",
                            "kind": "transcript",
                            "source": "local_asr",
                            "verification": "observed",
                            "confidence": 1.0,
                            "text": "Transcript evidence.",
                        },
                        {
                            "id": "e-visual",
                            "kind": "visual_frame",
                            "source": "local_frame",
                            "verification": "observed",
                            "confidence": 1.0,
                            "text": "Visual evidence.",
                        },
                    ],
                    "timeline": [],
                    "transcript": {
                        "status": "available",
                        "segments": [
                            {
                                "start_sec": 0.0,
                                "end_sec": 1.0,
                                "text": "Observed speech.",
                                "evidence_ids": ["e-transcript"],
                            }
                        ],
                        "coverage": {"covered_sec": 1.0, "requested_sec": 1.0, "ratio": 1.0, "complete": True},
                    },
                    "visual_analysis": {
                        "status": "available",
                        "frames": [
                            {
                                "timestamp_sec": 0.0,
                                "frame_index": 1,
                                "ocr_text": "OBSERVED",
                                "evidence_ids": ["e-visual"],
                            }
                        ],
                        "coverage": {
                            "frames": {"requested": 1, "completed": 1, "complete": True},
                            "ocr": {"requested": 1, "completed": 1, "complete": True},
                            "vision": {"requested": 1, "completed": 1, "complete": True},
                        },
                    },
                    "provenance": {"public_only": True, "retrieved_at": "2026-09-14T00:00:00+00:00", "provider_calls": []},
                    "limitations": ["Synthetic test result."],
                }
                await db.commit()

        asyncio.run(mark_completed())
        draft = client.post(f"/api/v1/video-analysis/jobs/{job_id}/draft", json={})
        assert draft.status_code == 201
        post_id = draft.json()["social_post_id"]

        async def set_post_approved_without_analysis_review() -> None:
            async with AsyncSessionLocal() as db:
                post = (await db.execute(select(SocialPost).where(SocialPost.id == post_id))).scalar_one()
                post.status = "approved"
                await db.commit()

        asyncio.run(set_post_approved_without_analysis_review())
        blocked = client.post(f"/api/v1/social/posts/{post_id}/publish")
        assert blocked.status_code == 409
        assert "video analysis" in blocked.json()["detail"].lower()

        async def return_post_to_review() -> None:
            async with AsyncSessionLocal() as db:
                post = (await db.execute(select(SocialPost).where(SocialPost.id == post_id))).scalar_one()
                post.status = "review"
                await db.commit()

        asyncio.run(return_post_to_review())
        approved = client.patch(f"/api/v1/social/posts/{post_id}/approve")
        assert approved.status_code == 200
        analysis_approved = client.patch(
            f"/api/v1/video-analysis/jobs/{job_id}/review",
            json={"decision": "approved", "notes": "Evidence reviewed."},
        )
        assert analysis_approved.status_code == 200
        published = client.post(f"/api/v1/social/posts/{post_id}/publish")
        assert published.status_code == 202


def test_contract_fixture_is_json_and_has_required_evidence_envelope() -> None:
    fixture = Path(__file__).parent / "fixtures" / "video_analysis" / "public_partial.json"
    data = json.loads(fixture.read_text(encoding="utf-8"))
    assert data["schema_version"] == "1.0.0"
    assert data["contract_type"] == "social_video_analysis"
    assert data["source"]["access_mode"] == "public_only"
    assert data["provenance"]["public_only"] is True
    assert all("verification" in item for item in data["evidence"])


def test_contract_fixture_matches_schema_constants_and_pydantic_boundary() -> None:
    root = Path(__file__).resolve().parents[1]
    schema = json.loads((root / "contracts" / "social_video_analysis.schema.json").read_text(encoding="utf-8"))
    fixture = json.loads((root / "tests" / "fixtures" / "video_analysis" / "public_partial.json").read_text(encoding="utf-8"))

    assert set(schema["required"]).issubset(fixture)
    for field, definition in schema["properties"].items():
        if "const" in definition and field in fixture:
            assert fixture[field] == definition["const"]

    from backend.video_analysis.schemas import validate_video_analysis_contract

    validate_video_analysis_contract(fixture)


def test_contract_fixture_passes_formal_json_schema_and_rejects_invalid_constant() -> None:
    root = Path(__file__).resolve().parents[1]
    schema = json.loads((root / "contracts" / "social_video_analysis.schema.json").read_text(encoding="utf-8"))
    fixture = json.loads((root / "tests" / "fixtures" / "video_analysis" / "public_partial.json").read_text(encoding="utf-8"))

    from scripts.validate_contract import validate_json_schema

    validate_json_schema(schema, fixture)
    invalid = {**fixture, "schema_version": "0.0.0"}
    with pytest.raises(ValueError, match="schema_version"):
        validate_json_schema(schema, invalid)
