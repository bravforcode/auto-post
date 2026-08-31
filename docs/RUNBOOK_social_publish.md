# Multi-Platform Auto-Post — Operator Runbook

## What this does
Single Python interface to publish content to 8 platforms: YouTube, Facebook, Instagram, TikTok, X, LinkedIn, Threads, Pinterest. Each platform has a publisher that owns its own OAuth tokens, rate limits, and content adaptation.

## Setup (per platform)

### YouTube (already done in v1)
- Env: `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN`
- 2026: Shorts cap raised to 3 minutes
- Daily quota: 1.6k units (each upload = 1600)

### Facebook (Page)
1. Create Meta App: https://developers.facebook.com
2. Add Marketing API product
3. Generate Page Access Token with permissions: `pages_manage_posts`, `pages_read_engagement`, `pages_show_list`, `pages_manage_metadata`
4. Env: `META_PAGE_TOKEN`, `META_PAGE_ID`

### Instagram (Business)
- Requires Facebook Page + IG Business account linked
- Env: `META_PAGE_TOKEN` (same as FB), `IG_USER_ID`
- Container flow: create container → publish container

### TikTok
1. Apply at https://developers.tiktok.com
2. v1 (unaudited): SELF_ONLY posts, ≤5 users/24h
3. To go public: complete App Audit
4. Env: `TIKTOK_ACCESS_TOKEN`, `TIKTOK_OPEN_ID`
- Video: 9:16, 3-60s sandbox / 3 min production

### X (Twitter)
- All tiers are pay-per-use as of 2026 ($0.015/post)
- Sign up at https://developer.twitter.com
- Env: `X_API_KEY`, `X_API_SECRET`, `X_ACCESS_TOKEN`, `X_ACCESS_SECRET`
- Use a library (tweepy/requests-oauthlib) in production; this v1 has stub OAuth

### LinkedIn
1. Create App: https://www.linkedin.com/developers
2. Env: `LINKEDIN_ACCESS_TOKEN`, `LINKEDIN_AUTHOR_URN` (urn:li:person:XXX)
- For org posts: also set `LINKEDIN_ORG_URN`

### Threads
- Same Meta App as Facebook
- Env: `THREADS_ACCESS_TOKEN`, `THREADS_USER_ID`
- 250 posts/24h limit

### Pinterest
1. Create App: https://developers.pinterest.com
2. Env: `PINTEREST_ACCESS_TOKEN`, `PINTEREST_BOARD_ID`
- 1000 requests/hour

## Usage

```python
from backend.agents.social.orchestrator import Orchestrator
from backend.app.social.publisher import ContentPayload

orch = Orchestrator()
payload = ContentPayload(
    text="Hello world!",
    hashtags=["#test"],
    media_path="/path/to/video.mp4",
    media_type="video",
    cta_url="https://example.com",
)
results = orch.publish_to_all(payload, platforms=["youtube", "tiktok", "facebook"], live=False)
for platform, result in results.items():
    print(f"{platform}: success={result.success}, error={result.error}")
```

## Safety

- **Default is `--dry-run` (live=False).** You must explicitly pass `live=True` to actually post.
- **Idempotency:** same content won't post to the same platform twice in 24h.
- **Rate limits:** per-platform token bucket; can be overridden via `SOCIAL_RATE_LIMITS` env var.
- **Failure isolation:** one platform failing does not block others.

## Killing all live posts
Set `SOCIAL_LIVE_ENABLED=0` in env. All publishers will return dry-run results even if `live=True` is passed.

## Cross-platform dedup
- `content_hash()` is sha256 of (text + hashtags + media_path + cta_url + title + description + language)
- A 9:16 Reel on IG and the same video on TikTok have the same hash but post independently (different platform)
- Same content on the same platform within 24h is skipped

## Logging
Every publish logs:
- `orchestrator_publish platform=X success=Y post_id=Z`
- `rate_tracker_recorded platform=X count=N`

## Known limitations
- TikTok SELF_ONLY by default; to post publicly complete App Audit
- X OAuth is stubbed — use a real library (tweepy) in production
- Pinterest doesn't support video pins in v1
- LinkedIn has no public metrics
