from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from backend.app.database import AsyncSessionLocal, Base, engine
from backend.models.video_analysis import VideoAnalysisJob
from backend.models.video_analysis_run import VideoAnalysisRun
from backend.video_analysis.runs import (
    LeaseLost,
    claim_analysis_job,
    checkpoint_analysis_run,
    complete_analysis_run,
    fail_analysis_run,
)
from backend.video_analysis.schemas import normalize_worker_result


async def _ensure_tables() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


async def _seed_job(job_id: str) -> None:
    await _ensure_tables()
    async with AsyncSessionLocal() as db:
        db.add(VideoAnalysisJob(id=job_id, source_url="https://example.com/video", mode="deep"))
        await db.commit()


def test_concurrent_claims_allow_only_one_active_lease() -> None:
    async def scenario() -> None:
        await _seed_job("run-concurrent")
        first, second = await asyncio.gather(
            claim_analysis_job("run-concurrent", "worker-a"),
            claim_analysis_job("run-concurrent", "worker-b"),
        )
        leases = [lease for lease in (first, second) if lease is not None]
        assert len(leases) == 1
        async with AsyncSessionLocal() as db:
            job = (await db.execute(select(VideoAnalysisJob).where(VideoAnalysisJob.id == "run-concurrent"))).scalar_one()
            runs = (await db.execute(select(VideoAnalysisRun).where(VideoAnalysisRun.job_id == job.id))).scalars().all()
        assert job.status == "running"
        assert job.attempt_count == 1
        assert len(runs) == 1

    asyncio.run(scenario())


def test_expired_lease_is_recovered_as_a_new_attempt() -> None:
    async def scenario() -> None:
        await _seed_job("run-expired")
        original = await claim_analysis_job("run-expired", "worker-a")
        assert original is not None
        async with AsyncSessionLocal() as db:
            job = (await db.execute(select(VideoAnalysisJob).where(VideoAnalysisJob.id == "run-expired"))).scalar_one()
            job.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
            await db.commit()
        recovered = await claim_analysis_job("run-expired", "worker-b")
        assert recovered is not None
        assert recovered.run_id != original.run_id
        async with AsyncSessionLocal() as db:
            old = (await db.execute(select(VideoAnalysisRun).where(VideoAnalysisRun.run_id == original.run_id))).scalar_one()
            job = (await db.execute(select(VideoAnalysisJob).where(VideoAnalysisJob.id == "run-expired"))).scalar_one()
        assert old.stage_status == "expired"
        assert job.attempt_count == 2

    asyncio.run(scenario())


def test_completion_requires_lease_and_persists_result_hash() -> None:
    async def scenario() -> None:
        await _seed_job("run-complete")
        lease = await claim_analysis_job("run-complete", "worker-a")
        assert lease is not None
        result = normalize_worker_result(
            {
                "status": "completed",
                "source": {"url": "https://example.com/video", "retrieval_status": "metadata_only"},
                "analysis": {},
                "transcript": {"status": "not_found", "segments": []},
                "visual_analysis": {"status": "not_found", "frames": []},
            },
            job_id="run-complete",
            source_url="https://example.com/video",
            mode="deep",
            allow_cloud_media=False,
            save_media=False,
        )
        with pytest.raises(LeaseLost):
            await complete_analysis_run(lease.run_id, result, lease_token="wrong-token")
        await complete_analysis_run(lease.run_id, result, lease_token=lease.lease_token)
        async with AsyncSessionLocal() as db:
            run = (await db.execute(select(VideoAnalysisRun).where(VideoAnalysisRun.run_id == lease.run_id))).scalar_one()
            job = (await db.execute(select(VideoAnalysisJob).where(VideoAnalysisJob.id == "run-complete"))).scalar_one()
        assert run.stage_status == "completed"
        assert run.result_sha256
        assert job.analysis_result_hash == run.result_sha256
        assert job.status == "completed"
        assert job.active_run_id is None

    asyncio.run(scenario())


def test_analysis_task_uses_run_lease_for_worker_execution(monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        await _seed_job("run-task")
        result = normalize_worker_result(
            {
                "status": "completed",
                "source": {"url": "https://example.com/video"},
                "analysis": {},
                "transcript": {"status": "not_found", "segments": []},
                "visual_analysis": {"status": "not_found", "frames": []},
            },
            job_id="run-task",
            source_url="https://example.com/video",
            mode="deep",
            allow_cloud_media=False,
            save_media=False,
        )

        async def fake_run_analysis(job: VideoAnalysisJob):
            return result, "worker-test"

        import backend.tasks.video_analysis_tasks as tasks

        monkeypatch.setattr(tasks, "run_analysis", fake_run_analysis)
        await tasks._run_analysis("run-task")
        async with AsyncSessionLocal() as db:
            run = (await db.execute(select(VideoAnalysisRun).where(VideoAnalysisRun.job_id == "run-task"))).scalar_one()
        assert run.stage_status == "completed"
        assert run.result_sha256

    asyncio.run(scenario())


def test_parent_job_tenant_invariant_blocks_cross_tenant_run_mutations() -> None:
    """A run ID alone cannot bypass the tenant on its parent job."""
    from backend.app import config as cfg

    cfg.reset_settings(
        env="development",
        jwt_secret="v" * 32,
        tenant_mode="multi",
    )

    async def scenario() -> None:
        await _ensure_tables()
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as db:
            db.add(
                VideoAnalysisJob(
                    id="tenant-b-job",
                    source_url="https://example.com/b",
                    mode="deep",
                    tenant_id="tenant-b",
                )
            )
            await db.commit()

        lease = await claim_analysis_job(
            "tenant-b-job",
            "worker-b",
            tenant_id="tenant-b",
        )
        assert lease is not None
        result = normalize_worker_result(
            {
                "status": "completed",
                "source": {"url": "https://example.com/b"},
                "analysis": {},
                "transcript": {"status": "not_found", "segments": []},
                "visual_analysis": {"status": "not_found", "frames": []},
            },
            job_id="tenant-b-job",
            source_url="https://example.com/b",
            mode="deep",
            allow_cloud_media=False,
            save_media=False,
        )

        # A tenant cannot even claim/read the B job by its known ID.
        assert await claim_analysis_job(
            "tenant-b-job",
            "worker-a",
            tenant_id="tenant-a",
        ) is None
        with pytest.raises(LeaseLost):
            await checkpoint_analysis_run(
                lease.run_id,
                "tenant-a-checkpoint",
                lease_token=lease.lease_token,
                tenant_id="tenant-a",
            )
        with pytest.raises(LeaseLost):
            await complete_analysis_run(
                lease.run_id,
                result,
                lease_token=lease.lease_token,
                tenant_id="tenant-a",
            )
        with pytest.raises(LeaseLost):
            await fail_analysis_run(
                lease.run_id,
                "tenant-a-failure",
                lease_token=lease.lease_token,
                tenant_id="tenant-a",
            )

        async with AsyncSessionLocal() as db:
            job = (
                await db.execute(
                    select(VideoAnalysisJob).where(VideoAnalysisJob.id == "tenant-b-job")
                )
            ).scalar_one()
            run = (
                await db.execute(
                    select(VideoAnalysisRun).where(VideoAnalysisRun.run_id == lease.run_id)
                )
            ).scalar_one()
        assert job.status == "running"
        assert job.active_run_id == lease.run_id
        assert run.stage_status == "running"
        assert run.stage == "worker"

    asyncio.run(scenario())
