# AI Content Engine — Operator Runbook

## What this engine does
- Generates text content (scripts, blog posts, captions) using free-tier LLMs (Groq, Gemini)
- Generates images (Pollinations free) with Thai text overlay (Pillow)
- Synthesizes Thai voiceover (Google TTS Neural2) with gTTS fallback
- Composes short videos (Pexels + FFmpeg)

## Free-tier setup (zero cost)

### 1. Groq (recommended, 30 RPM, generous free tier)
1. Sign up at https://console.groq.com
2. Create an API key
3. Set: `export GROQ_API_KEY=gsk_...`

### 2. Google Gemini (15 RPM, 1M TPM/day free)
1. Sign up at https://aistudio.google.com
2. Create an API key
3. Set: `export GEMINI_API_KEY=...`

### 3. Pexels (200 req/hr, 20K/month free)
1. Sign up at https://www.pexels.com/api/
2. Get API key
3. Set: `export PEXELS_API_KEY=...`

### 4. Google Cloud TTS (Thai Neural2, free tier 1M chars/month)
1. Create GCP project: https://console.cloud.google.com
2. Enable Text-to-Speech API
3. Create service account + download JSON key
4. Set: `export GOOGLE_APPLICATION_CREDENTIALS=/path/to/key.json`

## Cost controls
- Daily cap: `export AI_DAILY_CAP_USD=5` (default $5; set 0 to kill all AI)
- Per-call: visible in logs as `llm_cost provider=X in=N out=N cost_usd=...`
- Reset: at midnight UTC (no automatic reset; call `cost_guard.reset_daily()` if needed)

## Adding a new platform

1. Add a case to `backend/app/ai/prompt_lib.py:_user_prompt_for_platform()`
2. Add a Platform enum/string to the SocialCaption dataclass
3. Add a publisher in the multi-platform posting plan (Layer 2)
4. Update `content_generation_tasks.generate_daily_content` to include it

## Debugging

### Test is failing on LLM call
- Check `GROQ_API_KEY` / `GEMINI_API_KEY` are set: `echo $GROQ_API_KEY`
- Run: `pytest tests/test_llm_client.py -v`
- Look for cooldown: `llm_cooldown` in logs (60s backoff after a failure)

### Cost guard blocking all calls
- Check: `echo $AI_DAILY_CAP_USD` (default 5)
- To reset: call `python -c "from backend.app.ai.cost_guard import CostGuard; g = CostGuard(); g.reset_daily()"`

### Video assembly fails
- Verify ffmpeg is in PATH: `ffmpeg -version`
- Check PEXELS_API_KEY; without it, placeholders are used

### Thai text not rendering in image
- Verify NotoSansThai-Bold.ttf exists on system
- Windows: `C:\Windows\Fonts\tahoma.ttf` (fallback) or install Noto Sans Thai
- Linux: `apt install fonts-noto-core`

## Logging

Every LLM call logs:
- `llm_cache_hit key=...` — served from cache
- `llm_budget_exhausted` — daily cap reached
- `llm_provider_error provider=X err=...` — provider failed, falling through
- `llm_cooldown provider=X sec=N` — backing off after failure
- `llm_cost provider=X in=N out=N cost_usd=... spent_today=...`

## Scheduled jobs

The existing GitHub Actions workflow (`.github/workflows/daily-pipeline.yml`) calls
`/api/v1/content/generate` once per day. For multi-batch, see
`.github/workflows/multi-batch.yml` (1am, 9am, 5pm UTC).
