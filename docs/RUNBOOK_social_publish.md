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

## Derived posts from video analysis

The server re-checks every linked analysis at publish time. A post derived from
video analysis is publishable only when all of these are true:

- the persisted result has a valid evidence contract and a matching
  `analysis_result_hash`;
- retrieval and the requested transcript/visual stages meet their declared
  coverage requirements;
- the analysis has independent human review approval;
- media cleanup is confirmed or not applicable; and
- the social post itself has editorial approval.

Draft creation and editorial approval do not approve the analysis evidence.
Viewer responses redact transcript/evidence text; use an approver/editor role
for the review surface. Transcript-text egress and raw-media cloud upload are
separate consent decisions, both defaulting to off.

If the server returns `409`, inspect the returned blocker categories and fix or
review the analysis before retrying. Do not bypass the gate by calling the
Celery task directly: the task repeats the same checks.

## Durable publish attempts and replay

Each entity/provider dispatch has one durable `PublishAttempt` keyed by
`entity_type:entity_id:provider`. The lifecycle is `dispatching → running →
succeeded|partial|failed|manual_required`. A worker lease expires after 15
minutes; Celery beat runs the stale-attempt reconciler every five minutes.

`partial` means at least one provider returned a durable external ID before a
later failure. A replay skips providers whose IDs are already stored. A clean
run with no provider receipt is `manual_required`, not a false `published`
success. A stuck `running` row is made retryable by the reconciler; it is never
silently declared absent on the provider.

For an incident, first run the non-mutating diagnostic and inspect the safe
metrics output:

```powershell
.\venv\Scripts\python.exe scripts\doctor.py --json
Invoke-WebRequest http://127.0.0.1:8000/readyz
Invoke-WebRequest http://127.0.0.1:8000/metrics
```

Do not place provider response bodies, access tokens, or full media paths in
operator notes. Any real post, ad, upload, or payment remains an explicit,
watched operation outside the regression suite.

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
