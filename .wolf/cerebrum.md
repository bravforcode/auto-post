# Cerebrum

> OpenWolf's learning memory. Updated automatically as the AI learns from interactions.
> Do not edit manually unless correcting an error.
> Last updated: —

## User Preferences

<!-- How the user likes things done. Code style, tools, patterns, communication. -->

## Key Learnings

<!-- Project-specific conventions discovered during development. -->

- [2026-09-14] On this WSL host, keep the active Ubuntu virtual environment
  under `/home/menumcedce/.venvs/auto-post`; a venv below `/mnt/c/auto-post`
  can stall on DrvFS I/O during imports and long test runs.

## Do-Not-Repeat

<!-- Mistakes made and corrected. Each entry prevents the same mistake recurring. -->
<!-- Format: [YYYY-MM-DD] Description of what went wrong and what to do instead. -->

## Decision Log

<!-- Significant technical decisions with rationale. Why X was chosen over Y. -->

- [2026-09-14] The Auto-Post YouTube pilot is local-first for the current
  operator: isolated SQLite, a loopback-only API/UI, and observed manual
  private publishing replace the VPS/Docker scheduler as the default route.
  PostgreSQL/Caddy deployment remains a separate optional path.

- [2026-09-13] Social Video Reader keeps local FFmpeg/Faster-Whisper/Tesseract as the default evidence path. Gemini 3.8 Flash supports joint audio/visual interpretation with bounded uploads, output PII redaction, and immediate provider-file deletion attempt. On the user's explicit request, the global plugin enables Gemini auto mode only after `GEMINI_API_KEY` is present; each request retains `gemini_mode: off` as a local-only override. A consumer Google AI Pro subscription is never treated as an API credential or billing authorization.

- [2026-09-15] Social Video Reader's `agy_cli` route uses the installed
  Antigravity CLI (`gemini-3.8-flash-high` by default) for final content
  reasoning. `auto` may select agy for PII-redacted requests, while explicit
  provider choices still win. The CLI receives only a temporary local
  evidence workspace with redacted text/keyframes; raw media/audio never go to
  agy. Google login is used by the CLI, but Pro subscription coverage or quota
  billing is not inferred without provider evidence.
