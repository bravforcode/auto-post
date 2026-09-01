"""Text-to-speech. Google Cloud TTS Neural2 Thai is the primary (high quality);
gTTS is the free fallback (no key, but robotic).

Env:
    GOOGLE_APPLICATION_CREDENTIALS — path to GCP service account JSON
    (or any other way google.auth.default() can find credentials)

If GCP creds are missing, falls to gTTS (always works, requires internet).
"""
from __future__ import annotations
import os
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# Google Cloud TTS Thai voice options
THAI_VOICES = {
    "neural2_a": "th-TH-Neural2-A",  # most natural female
    "neural2_b": "th-TH-Neural2-B",  # male
    "standard_a": "th-TH-Standard-A",  # older, less natural
}


def _has_google_creds() -> bool:
    """Check if Google Cloud TTS credentials are available."""
    if os.getenv("GOOGLE_APPLICATION_CREDENTIALS"):
        return True
    # Default ADC location
    if os.path.exists(os.path.expanduser("~/.config/gcloud/application_default_credentials.json")):
        return True
    return False


def _google_synthesize(text: str, output_path: Path, language: str, voice: str) -> Path | None:
    """Use Google Cloud TTS. Requires GOOGLE_APPLICATION_CREDENTIALS."""
    try:
        from google.cloud import texttospeech  # type: ignore
        client = texttospeech.TextToSpeechClient()
        voice_name = THAI_VOICES.get(voice, THAI_VOICES["neural2_a"])
        lang_code = "th-TH" if language == "th" else "en-US"
        response = client.synthesize_speech(
            input=texttospeech.SynthesisInput(text=text),
            voice=texttospeech.VoiceSelectionParams(language_code=lang_code, name=voice_name),
            audio_config=texttospeech.AudioConfig(
                audio_encoding=texttospeech.AudioEncoding.MP3,
                speaking_rate=1.0,
            ),
        )
        output_path.write_bytes(response.audio_content)
        return output_path
    except Exception as exc:
        logger.warning("google_tts_failed err=%s", exc)
        return None


def _gtts_synthesize(text: str, output_path: Path, language: str) -> Path | None:
    """gTTS fallback. No key needed, but robotic and limited voice control."""
    try:
        from gtts import gTTS  # type: ignore
        lang_code = "th" if language == "th" else "en"
        tts = gTTS(text=text, lang=lang_code)
        tts.save(str(output_path))
        return output_path
    except Exception as exc:
        logger.warning("gtts_failed err=%s", exc)
        return None


def synthesize(
    text: str,
    output_path: str | Path,
    language: str = "th",
    voice: str = "neural2_a",
) -> Path | None:
    """Synthesize text to MP3. Tries Google first, falls back to gTTS."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if _has_google_creds():
        result = _google_synthesize(text, output_path, language, voice)
        if result:
            logger.info("tts_google output=%s", output_path)
            return result
        logger.info("tts_google_failed_falling_back_to_gtts")
    result = _gtts_synthesize(text, output_path, language)
    if result:
        logger.info("tts_gtts output=%s", output_path)
    return result
