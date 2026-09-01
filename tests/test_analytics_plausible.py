"""Test Plausible analytics client."""
import os


def test_track_event_no_op_without_endpoint(monkeypatch):
    """Without PLAUSIBLE_URL set, track_event is a silent no-op."""
    monkeypatch.delenv("PLAUSIBLE_URL", raising=False)
    monkeypatch.delenv("PLAUSIBLE_DOMAIN", raising=False)
    from backend.app.analytics.plausible import track_event
    # Should not raise even though it's a no-op
    track_event(name="pageview", url="https://example.com/p/kit")


def test_track_event_sends_to_plausible(monkeypatch):
    monkeypatch.setenv("PLAUSIBLE_URL", "https://plausible.example.com")
    monkeypatch.setenv("PLAUSIBLE_DOMAIN", "auto-post-th.com")
    from backend.app.analytics.plausible import track_event
    sent = []
    class _R:
        status_code = 200
        text = "ok"
    def fake_post(url, data=None, headers=None, timeout=None):
        sent.append((url, data))
        return _R()
    import httpx
    monkeypatch.setattr(httpx, "post", fake_post)
    track_event(name="signup", url="https://example.com/l/free", props={"plan": "pro"})
    assert len(sent) == 1
    assert "plausible.example.com" in sent[0][0]
    assert sent[0][1]["name"] == "signup"
    assert sent[0][1]["domain"] == "auto-post-th.com"
    # props should be JSON-serialized
    assert "props" in sent[0][1]


def test_track_event_handles_network_error(monkeypatch):
    """If Plausible is unreachable, log debug + don't raise."""
    monkeypatch.setenv("PLAUSIBLE_URL", "https://plausible.example.com")
    monkeypatch.setenv("PLAUSIBLE_DOMAIN", "auto-post-th.com")
    from backend.app.analytics.plausible import track_event
    import httpx
    def fake_post(*a, **k): raise httpx.ConnectError("network down")
    monkeypatch.setattr(httpx, "post", fake_post)
    # Should not raise
    track_event(name="x", url="https://x.com")
