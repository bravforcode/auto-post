"""Test rate tracker — token bucket per platform."""
import time


def test_rate_tracker_blocks_after_limit():
    from backend.app.social.rate_tracker import RateTracker
    rt = RateTracker(limits={"facebook": 2})
    assert rt.can_post("facebook") is True
    rt.record_post("facebook")
    rt.record_post("facebook")
    assert rt.can_post("facebook") is False


def test_rate_tracker_per_platform_independent():
    from backend.app.social.rate_tracker import RateTracker
    rt = RateTracker(limits={"facebook": 1, "tiktok": 1})
    rt.record_post("facebook")
    assert rt.can_post("facebook") is False
    assert rt.can_post("tiktok") is True  # different platform


def test_rate_tracker_next_available_returns_future():
    from backend.app.social.rate_tracker import RateTracker
    rt = RateTracker(limits={"x": 1}, window_sec=60)
    rt.record_post("x")
    nxt = rt.next_available("x")
    assert nxt > time.time()
    assert nxt < time.time() + 61


def test_rate_tracker_unknown_platform_default_limit():
    from backend.app.social.rate_tracker import RateTracker
    rt = RateTracker()
    # Unknown platform should default to 100
    for _ in range(100):
        rt.record_post("unknown")
    assert rt.can_post("unknown") is False
    # But can_post should still work for known platforms
    assert rt.can_post("facebook") is True


def test_rate_tracker_window_expiry():
    from backend.app.social.rate_tracker import RateTracker
    import time as _time
    rt = RateTracker(limits={"x": 1}, window_sec=1)
    rt.record_post("x")
    assert rt.can_post("x") is False
    # Wait > window
    _time.sleep(1.1)
    assert rt.can_post("x") is True
