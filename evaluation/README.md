# Video-analysis evaluation lane

`video_analysis_eval.py` validates the JSON/evidence invariants using a
synthetic, redacted fixture. It intentionally makes no network calls and does
not imply that Gemini, OpenAI, Whisper, pyannote, Playwright, or OCR is
available. Real-media evaluation should be run separately with explicit
operator consent, a bounded fixture, and a captured provider receipt.
