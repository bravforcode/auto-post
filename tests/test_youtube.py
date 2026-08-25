"""YouTube client unit tests — request shapes with mocked httpx (no network)."""
import pytest

from backend.app.config import settings


def _client():
    from backend.app.integrations.youtube import YouTubeClient

    return YouTubeClient(
        client_id="cid", client_secret="csec", refresh_token="rtok"
    )


def test_requires_oauth_credentials(monkeypatch):
    from backend.app.integrations.youtube import YouTubeClient

    monkeypatch.setattr(settings, "youtube_client_id", "", raising=False)
    monkeypatch.setattr(settings, "youtube_client_secret", "", raising=False)
    monkeypatch.setattr(settings, "youtube_refresh_token", "", raising=False)
    with pytest.raises(RuntimeError, match="YOUTUBE_CLIENT_ID"):
        YouTubeClient()


@pytest.mark.anyio
async def test_token_exchange_request_shape(monkeypatch):
    import backend.app.integrations.youtube as yt_mod

    captured: dict = {}

    class _Resp:
        status_code = 200

        def json(self):
            return {"access_token": "atok-123"}

    class _AsyncClient:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, data=None, headers=None):
            captured["url"] = url
            captured["data"] = data
            captured["headers"] = headers
            return _Resp()

    monkeypatch.setattr(yt_mod.httpx, "AsyncClient", _AsyncClient)
    token = await _client()._access_token()
    assert token == "atok-123"
    assert captured["url"] == yt_mod.TOKEN_URL
    assert captured["data"]["grant_type"] == "refresh_token"
    assert captured["data"]["refresh_token"] == "rtok"
    assert captured["data"]["client_id"] == "cid"


@pytest.mark.anyio
async def test_resumable_upload_request_shape(monkeypatch, tmp_path):
    """Full upload_file flow: init POST -> Location -> PUT bytes -> video id."""
    import backend.app.integrations.youtube as yt_mod

    calls: list[dict] = []

    class _TokenResp:
        status_code = 200

        def json(self):
            return {"access_token": "atok"}

    class _InitResp:
        status_code = 200
        text = ""
        headers = {"location": "https://upload.example/session-1"}

    class _PutResp:
        status_code = 200
        text = ""

        def json(self):
            return {"id": "vid_abc123"}

    class _AsyncClient:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, **kw):
            calls.append({"op": "init", "url": url, **kw})
            return _InitResp()

        async def put(self, url, **kw):
            calls.append({"op": "put", "url": url, **kw})
            return _PutResp()

    async def _fake_token(self):
        return "atok"

    monkeypatch.setattr(yt_mod.httpx, "AsyncClient", _AsyncClient)
    monkeypatch.setattr(yt_mod.YouTubeClient, "_access_token", _fake_token)

    f = tmp_path / "clip.mp4"
    f.write_bytes(b"\x00\x01fakevideo")
    out = await _client().upload_file(f, title="My Reel", description="d")

    assert out == {"video_id": "vid_abc123", "privacyStatus": settings.youtube_privacy_status}
    init, put = calls[0], calls[1]
    assert init["url"] == yt_mod.UPLOAD_BASE
    assert init["params"] == {"uploadType": "resumable", "part": "snippet,status"}
    assert init["json"]["snippet"]["title"] == "My Reel"
    assert init["json"]["status"]["privacyStatus"] == settings.youtube_privacy_status
    assert init["headers"]["Authorization"] == "Bearer atok"
    assert put["url"] == "https://upload.example/session-1"
    assert put["content"] == b"\x00\x01fakevideo"


@pytest.mark.anyio
async def test_init_failure_raises_with_status(monkeypatch, tmp_path):
    import backend.app.integrations.youtube as yt_mod

    class _BadResp:
        status_code = 403
        text = "quotaExceeded"
        headers: dict = {}

    class _AsyncClient:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, **kw):
            return _BadResp()

    async def _fake_token(self):
        return "atok"

    monkeypatch.setattr(yt_mod.httpx, "AsyncClient", _AsyncClient)
    monkeypatch.setattr(yt_mod.YouTubeClient, "_access_token", _fake_token)

    f = tmp_path / "clip.mp4"
    f.write_bytes(b"x")
    with pytest.raises(RuntimeError, match="403"):
        await _client().upload_file(f, title="t")
