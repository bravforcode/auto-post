from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.database import AsyncSessionLocal, Base, engine
from backend.models.social import SocialPost
from backend.models.video_analysis import VideoAnalysisJob
from backend.video_analysis.policy import result_hash


async def _ensure_tables() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


def test_metadata_only_analysis_cannot_publish_after_editorial_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import backend.tasks.content_engine_tasks as content_tasks
    import backend.tasks.video_analysis_tasks as analysis_tasks
    from backend.main import app

    monkeypatch.setattr(analysis_tasks.analyze_video_job, "delay", lambda **kwargs: None)
    monkeypatch.setattr(content_tasks.publish_social_task, "delay", lambda **kwargs: None)

    with TestClient(app) as client:
        created = client.post(
            "/api/v1/video-analysis/jobs",
            json={"url": "https://example.com/metadata-only"},
        )
        assert created.status_code == 202
        job_id = created.json()["id"]

        async def mark_metadata_only() -> None:
            async with AsyncSessionLocal() as db:
                job = (await db.execute(select(VideoAnalysisJob).where(VideoAnalysisJob.id == job_id))).scalar_one()
                job.status = "completed"
                job.result = {
                    "schema_version": "1.0.0",
                    "contract_type": "social_video_analysis",
                    "job": {"id": job_id, "mode": "deep", "allow_cloud_media": False, "save_media": False},
                    "source": {
                        "url": "https://example.com/metadata-only",
                        "access_mode": "public_only",
                        "retrieval_status": "metadata_only",
                    },
                    "status": "completed",
                    "analysis": {"hook": "Hook", "summary": "Summary", "call_to_action": "CTA"},
                    "evidence": [],
                    "timeline": [],
                    "transcript": {"status": "not_found", "segments": [], "coverage": {"complete": False}},
                    "visual_analysis": {
                        "status": "not_found",
                        "frames": [],
                        "coverage": {
                            "frames": {"complete": False},
                            "ocr": {"complete": False},
                            "vision": {"complete": False},
                        },
                    },
                    "provenance": {
                        "public_only": True,
                        "retrieved_at": "2026-09-16T00:00:00+00:00",
                        "provider_calls": [],
                    },
                    "limitations": ["Metadata-only synthetic result."],
                }
                await db.commit()

        asyncio.run(mark_metadata_only())
        draft = client.post(f"/api/v1/video-analysis/jobs/{job_id}/draft", json={})
        assert draft.status_code == 201
        post_id = draft.json()["social_post_id"]
        analysis_review = client.patch(
            f"/api/v1/video-analysis/jobs/{job_id}/review",
            json={"decision": "approved", "notes": "Review gate test."},
        )
        assert analysis_review.status_code == 200
        approved = client.patch(f"/api/v1/social/posts/{post_id}/approve")
        assert approved.status_code == 200
        blocked = client.post(f"/api/v1/social/posts/{post_id}/publish")

    assert blocked.status_code == 409
    assert "readiness" in blocked.json()["detail"].lower()


def test_editorial_approval_does_not_approve_analysis_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import backend.tasks.video_analysis_tasks as analysis_tasks
    from backend.main import app

    monkeypatch.setattr(analysis_tasks.analyze_video_job, "delay", lambda **kwargs: None)
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/video-analysis/jobs",
            json={"url": "https://example.com/separate-review"},
        )
        assert created.status_code == 202
        job_id = created.json()["id"]
        # A durable but incomplete result is enough to create an editorial draft.
        async def mark_result() -> None:
            async with AsyncSessionLocal() as db:
                job = (await db.execute(select(VideoAnalysisJob).where(VideoAnalysisJob.id == job_id))).scalar_one()
                job.status = "completed"
                job.result = {
                    "schema_version": "1.0.0",
                    "contract_type": "social_video_analysis",
                    "job": {"id": job_id, "mode": "deep", "allow_cloud_media": False, "save_media": False},
                    "source": {"url": "https://example.com/separate-review", "access_mode": "public_only"},
                    "status": "completed",
                    "analysis": {"summary": "Summary"},
                    "evidence": [],
                    "timeline": [],
                    "transcript": {"status": "not_found", "segments": []},
                    "visual_analysis": {"status": "not_found", "frames": []},
                    "provenance": {"public_only": True, "retrieved_at": "2026-09-16T00:00:00+00:00", "provider_calls": []},
                    "limitations": ["Synthetic result."],
                }
                await db.commit()

        asyncio.run(mark_result())
        draft = client.post(f"/api/v1/video-analysis/jobs/{job_id}/draft", json={})
        assert draft.status_code == 201
        post_id = draft.json()["social_post_id"]
        assert client.patch(f"/api/v1/social/posts/{post_id}/approve").status_code == 200

        async def read_review_status() -> str:
            async with AsyncSessionLocal() as db:
                job = (await db.execute(select(VideoAnalysisJob).where(VideoAnalysisJob.id == job_id))).scalar_one()
                return job.analysis_review_status

        assert asyncio.run(read_review_status()) == "pending"


def test_publish_task_rechecks_analysis_gate_before_provider_call() -> None:
    async def scenario() -> None:
        from backend.tasks.content_engine_tasks import _publish_social

        job_id = "task-gate-job"
        post_id = "task-gate-post"
        result = {
            "schema_version": "1.0.0",
            "contract_type": "social_video_analysis",
            "job": {"id": job_id, "mode": "deep", "allow_cloud_media": False, "save_media": False},
            "source": {"url": "https://example.com/task-gate", "access_mode": "public_only", "retrieval_status": "metadata_only"},
            "status": "completed",
            "analysis": {"summary": "Summary"},
            "evidence": [],
            "timeline": [],
            "transcript": {"status": "not_found", "segments": []},
            "visual_analysis": {"status": "not_found", "frames": []},
            "provenance": {"public_only": True, "retrieved_at": "2026-09-16T00:00:00+00:00", "provider_calls": []},
            "limitations": ["Synthetic result."],
        }
        await _ensure_tables()
        async with AsyncSessionLocal() as db:
            db.add(VideoAnalysisJob(
                id=job_id,
                source_url="https://example.com/task-gate",
                mode="deep",
                status="completed",
                result=result,
                analysis_review_status="approved",
            ))
            db.add(SocialPost(
                id=post_id,
                site="site_a",
                channel="facebook",
                body="body",
                status="approved",
                analysis_job_id=job_id,
                analysis_result_hash=result_hash(result),
            ))
            await db.commit()
        with pytest.raises(ValueError, match="readiness"):
            await _publish_social(post_id)

    asyncio.run(scenario())
