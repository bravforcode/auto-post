"""Test TTS client (Google Neural2 + gTTS fallback)."""
import os


def test_has_google_creds_false_when_unset(monkeypatch):
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    # Also clear default ADC path if it exists
    monkeypatch.setattr("os.path.exists", lambda p: False if "gcloud" in str(p) else os.path.exists(p))
    from backend.app.ai.tts_client import _has_google_creds
    assert _has_google_creds() is False


def test_has_google_creds_true_when_env_set(monkeypatch):
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "/tmp/fake-creds.json")
    from backend.app.ai.tts_client import _has_google_creds
    assert _has_google_creds() is True


def test_google_synthesize_handles_missing_client(monkeypatch, tmp_path):
    """If google-cloud-texttospeech import fails, _google_synthesize returns None."""
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "/tmp/fake.json")
    from backend.app.ai import tts_client
    import sys
    monkeypatch.setitem(sys.modules, "google.cloud", None)
    out = tts_client._google_synthesize("test", tmp_path / "out.mp3", "th", "neural2_a")
    assert out is None


def test_gtts_synthesize_handles_missing_module(monkeypatch, tmp_path):
    """If gtts import fails, _gtts_synthesize returns None."""
    from backend.app.ai import tts_client
    import sys
    monkeypatch.setitem(sys.modules, "gtts", None)
    out = tts_client._gtts_synthesize("test", tmp_path / "out.mp3", "en")
    assert out is None
