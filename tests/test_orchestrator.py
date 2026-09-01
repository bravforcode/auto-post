"""Test multi-platform orchestrator."""
from backend.app.social.publisher import ContentPayload, PublishResult


def test_orchestrator_calls_all_platforms_dry_run():
    from backend.agents.social.orchestrator import Orchestrator
    orch = Orchestrator()
    payload = ContentPayload(
        text="hello", hashtags=[], media_path="/tmp/x.mp4",
        media_type="video", cta_url=None,
    )
    results = orch.publish_to_all(payload, platforms=["youtube", "facebook", "tiktok"], live=False)
    assert set(results.keys()) == {"youtube", "facebook", "tiktok"}
    # Dry run: all should be not-success
    for platform, result in results.items():
        assert result.platform == platform
        assert result.success is False


def test_orchestrator_skips_when_hash_seen_recently():
    from backend.agents.social.orchestrator import Orchestrator
    orch = Orchestrator()
    payload = ContentPayload(
        text="unique_for_dedup_test", hashtags=[],
        media_path=None, media_type="none", cta_url=None,
    )
    # Manually set the hash so we know what to record
    from backend.app.social.content_hash import content_hash
    payload.content_hash = content_hash(payload)
    orch.hash_store.record(payload.content_hash, "facebook", "post_1")
    results = orch.publish_to_all(payload, platforms=["facebook"], live=True)
    assert "skipped" in (results["facebook"].error or "").lower()


def test_orchestrator_respects_rate_limit():
    from backend.agents.social.orchestrator import Orchestrator
    orch = Orchestrator()
    orch.rate_tracker.limits = {"facebook": 0}  # blocked
    payload = ContentPayload(
        text="x", hashtags=[], media_path=None, media_type="none", cta_url=None,
    )
    results = orch.publish_to_all(payload, platforms=["facebook"], live=True)
    assert "rate" in (results["facebook"].error or "").lower()


def test_orchestrator_skips_unknown_platform():
    from backend.agents.social.orchestrator import Orchestrator
    orch = Orchestrator()
    payload = ContentPayload(
        text="x", hashtags=[], media_path=None, media_type="none", cta_url=None,
    )
    results = orch.publish_to_all(payload, platforms=["unknown_platform"], live=False)
    assert "unknown platform" in (results["unknown_platform"].error or "").lower()


def test_orchestrator_failure_isolation():
    """One platform failing does not block others."""
    from backend.agents.social.orchestrator import Orchestrator
    orch = Orchestrator()
    payload = ContentPayload(
        text="x", hashtags=[], media_path=None, media_type="none", cta_url=None,
    )
    # Force auth to pass so we hit post() — then make it raise
    def _raise_boom(*a, **k):
        raise RuntimeError("boom")
    orch.publishers["facebook"].auth_check = lambda: True
    orch.publishers["facebook"].post = _raise_boom
    results = orch.publish_to_all(payload, platforms=["facebook", "tiktok"], live=True)
    # Facebook failed with exception (caught by orchestrator)
    assert results["facebook"].success is False
    assert "boom" in (results["facebook"].error or "").lower()
    # TikTok should have run (and failed gracefully since no creds)
    assert results["tiktok"].platform == "tiktok"
    assert results["tiktok"].success is False
    assert "tiktok" in (results["tiktok"].error or "").lower()


def test_orchestrator_records_hash_on_success():
    """When post() returns success=True AND live=True, hash is recorded."""
    from backend.agents.social.orchestrator import Orchestrator
    from backend.app.social.publisher import PublishResult
    orch = Orchestrator()
    payload = ContentPayload(
        text="unique_rec_test", hashtags=[], media_path=None, media_type="none", cta_url=None,
    )
    # Stub a publisher to return success without needing real creds
    orch.publishers["facebook"].auth_check = lambda: True
    orch.publishers["facebook"].post = lambda c, *, live=False: PublishResult(
        True, "fake_post_1", "facebook", "https://fb.com/fake", None, 0,
    )
    # Pre-clear rate limit
    orch.rate_tracker.limits = {"facebook": 1000}
    results = orch.publish_to_all(payload, platforms=["facebook"], live=True)
    assert results["facebook"].success is True
    # Hash should now be in store
    from backend.app.social.content_hash import content_hash
    h = content_hash(payload)
    assert orch.hash_store.seen_recently(h, "facebook") is True
