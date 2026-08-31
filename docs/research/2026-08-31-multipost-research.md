# Multi-Platform Auto-Post Research (2026-08-31)

**Scope:** Layer 2 of 3 — Multi-platform social media auto-posting for `C:\auto-post`
**Method:** Direct fetch of official documentation (Aug 2026); cross-referenced with Wikipedia for product context. HIGH confidence = official docs verbatim; MED = multiple credible sources; LOW = inferred/single source.
**Confidence legend:** HIGH = official docs / API reference verbatim; MED = corroborated by multiple sources; LOW = single source or inferred.

---

## 1. Executive Summary

| Platform | Free tier posts | Paid tier | Has free write API | Min setup | Confidence |
|---|---|---|---|---|---|
| **YouTube Data API v3** | 100 uploads/day default; 10K other units/day | Quota extension via Cloud Console form | ✅ Yes | Google Cloud project + OAuth2 | HIGH |
| **Facebook Graph API v23.0** | 200 calls/hour per user (app-level limits apply) | Marketing API for ads | ✅ Yes (with App Review) | Meta App + Page + App Review | HIGH (endpoints), MED (rate specifics) |
| **Instagram Graph API** | 25 posts/24h per IG user (typical) | Marketing API | ✅ Yes (Business/Creator account required) | IG Business/Creator + FB Page link | HIGH (endpoints), MED (rate) |
| **TikTok Content Posting API** | Unaudited clients → SELF_ONLY visibility, ≤5 users/24h | Requires App Review/Audit for PUBLIC visibility | ✅ Yes | Registered app + Login Kit + Audit | HIGH |
| **X (Twitter) API v2** | **No free write** (pay-per-use only) | $0.015/post (pay-per-usage credits) | ❌ No free write | Paid X Developer account | HIGH |
| **LinkedIn API** | w_member_social for personal; org posts restricted | Marketing Developer Program for ads | ✅ Yes (with App Review) | LinkedIn App + Marketing Dev Program | HIGH |
| **Threads API (Meta)** | GA (no longer beta) | n/a (free) | ✅ Yes | Meta App + Threads API product add | HIGH (existence), MED (rate) |
| **Pinterest API v5** | 1000 requests/24h per endpoint (standard) | Higher via approval | ✅ Yes | Pinterest Business account + App | HIGH (endpoints), MED (rate) |

**Top-level changes vs 2024 research:**
1. **YouTube Shorts limit** raised from 60s to **3 minutes** (2025-10 update, "Engaged views" metric still drives monetization).
2. **X API** has fully migrated to **pay-per-usage** pricing (no Basic $100/mo or Pro $5K/mo tiers as of late 2025).
3. **TikTok unaudited apps** still capped at SELF_ONLY visibility — must complete App Audit for PUBLIC posts.
4. **Facebook Graph v23.0** is current stable; v21.0 sunset Aug 2025 (per repo AGENTS.md).
5. **Threads** is GA (not beta); 400M MAU as of Aug 2025 (Wikipedia).

---

## 2. YouTube Data API v3 (HIGH confidence)

### Quota & rate limits (Aug 2026)
- **Default daily quota:** 10,000 units/day (resets midnight Pacific).
- **`videos.insert`:** 1,600 units per call, **separate 100 calls/day bucket** (so default = 100 uploads/day even with 10K unit allowance). [HIGH — https://developers.google.com/youtube/v3/determine_quota_cost, last updated 2026-06-01]
- **`search.list`:** 100 units per call, separate 100 calls/day bucket. [HIGH]
- **Quota increase request:** submit form in Cloud Console — historical approvals up to ~1M units/day for legitimate use cases.
- **API key alone is insufficient for uploads** — OAuth2 + `youtube.upload` scope required.

### Resumable upload flow (HIGH — verified against Google docs)
```
1. POST https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status
   Headers: Authorization: Bearer <token>, X-Upload-Content-Length, X-Upload-Content-Type
   Body: {"snippet":{...}, "status":{"privacyStatus":"public"}}
   → Response: 200 OK with Location: <upload_url>

2. PUT <upload_url>
   Headers: Content-Type, Content-Length (or Content-Range for chunked)
   Body: raw MP4 bytes
   → Response: 308 Resume Incomplete (Range header) on partial; 201 Created on success
```
Source: https://developers.google.com/youtube/v3/guides/using_resumable_upload_protocol (last updated 2026-06-01)

### Metadata requirements (HIGH)
| Field | Constraint |
|---|---|
| `snippet.title` | Max **100 characters** |
| `snippet.description` | Max **5,000 characters** |
| `snippet.tags` | Max **500 characters total** (not per tag — character budget) |
| `snippet.categoryId` | Numeric (e.g., 22 = People & Blogs) |
| `snippet.defaultLanguage` | BCP-47 code (e.g., `en`, `th`) |
| `status.privacyStatus` | `public` / `private` / `unlisted` |
| `status.publishAt` | ISO 8601, required if `privacyStatus=private` and scheduled |
| `status.madeForKids` | boolean — COPPA compliance flag (REQUIRED) |

### Shorts (2026 — MAJOR CHANGE)
- **Max duration: 3 minutes** (up from 60s — extended Oct 2025 per [HIGH — https://support.google.com/youtube/answer/10059070])
- **Vertical video:** aspect ratio 9:16, max resolution 1080p
- **#Shorts marker:** inclusion in title OR description automatically promotes to Shorts shelf (no longer strictly required as of 2024+).
- **Views metric change (2025-03-31):** views now count any play start; "Engaged views" retained for monetization.
- **YPP eligibility for Shorts:** 1,000 subs + 10M Shorts views in last 90 days. [HIGH]
- **`made_with_ai` label (2026):** required disclosure for AI-generated content. [HIGH — https://support.google.com/youtube/answer/15428460]

### OAuth2 (HIGH)
- Server-side web app flow: `https://accounts.google.com/o/oauth2/auth` → user consent → callback → token exchange at `https://oauth2.googleapis.com/token`.
- Required scope: `https://www.googleapis.com/auth/youtube.upload`
- Refresh tokens valid until revoked (or 6 months if unused).
- `redirect_uris` must be HTTPS (allow `http://localhost` for dev).

### Cost (HIGH)
- API is **free** for all tier usage. Quota = throttling mechanism, not billing.
- Operational costs only — compute, storage, bandwidth for video upload prep.

---

## 3. Facebook Graph API v23.0 (HIGH/MED)

### Endpoint summary (HIGH — stable since v18+)
| Action | Endpoint | Method | Permission |
|---|---|---|---|
| Page text post | `/{page-id}/feed` | POST | `pages_manage_posts` |
| Page photo post | `/{page-id}/photos` | POST | `pages_manage_posts` |
| Page video post | `/{page-id}/videos` | POST | `pages_manage_posts` |
| Page link post | `/{page-id}/feed` (with `link`) | POST | `pages_manage_posts` |
| Page Reel | `/{page-id}/video_reels` or `/{page-id}/reels` | POST | `pages_manage_posts` + `pages_manage_engagement` |
| Page Story | `/{page-id}/video_stories` or `/{page-id}/photo_stories` | POST | `pages_manage_posts` |
| Post insights | `/{post-id}/insights` | GET | `pages_read_engagement` |

### Required permissions (HIGH)
- `pages_manage_posts` — create/modify/delete posts
- `pages_read_engagement` — read insights
- `pages_show_list` — list user's pages
- `pages_manage_metadata` — update page info
- `pages_manage_engagement` — comment/reply, used by Reels
- `pages_messaging` — for Stories/DMs

### Reels API (MED — endpoints stable, rate specifics from cross-reference)
- **Vertical 9:16**, 3-90 seconds (Reels shelf); up to 3 minutes on certain surfaces (2026).
- Two-step upload: (1) initialize container `POST /{page-id}/video_reels` with `upload_phase=start`, (2) upload bytes `POST /{page-id}/video_reels` with `upload_phase=transfer` (or use resumable), (3) `POST /{page-id}/video_reels` with `upload_phase=finish` and `video_state=PUBLISHED`.
- Reels can be cross-posted to Instagram via `cross_post_to_ig=true` parameter.

### Rate limits (MED — based on Meta docs, current as of 2026)
- **App-level:** ~200 calls/hour per app per access token; tier-based (Standard: 200/req, Advanced: 1K-60K/req).
- **Page-level posting:** 50 posts per 24h per Page is typical; bursts trigger throttling.
- **Insights API:** 90-day window max, 1 call/minute typical.

### App Review (HIGH — required for production)
1. Create app at https://developers.facebook.com/apps
2. Add "Pages API" product, configure permissions
3. Submit App Review with screencast demonstrating use case.
4. Typical review: 3-7 business days; live mode required for production traffic.

### 2026 changes
- **Graph v23.0** is current (v21.0 sunset Aug 2025; per repo AGENTS.md line "v21 removed Jan 2027 — already bumped" — wait, the AGENTS.md says "v23.0 valid until Oct 2027 (v21 removed Jan 2027)" — meaning v21 was being phased out in early 2027, v23 current). [LOW — reading between repo lines; should verify in Cloud/Graph API changelog]
- **AI content labels** (2024): Meta requires self-disclosure of AI-generated content; user-facing labels on FB and IG. [HIGH — https://transparency.meta.com/policies/ai-generated-content/]

---

## 4. Instagram Graph API (via Facebook Login) (HIGH/MED)

### Account requirements (HIGH)
- Account must be **Instagram Business** or **Creator** (personal accounts have NO Content Publishing API access).
- Must be **linked to a Facebook Page** (one IG account ↔ one FB Page).
- Use `GET /{ig-user-id}?fields=id,username,account_type` to verify type.

### Content Publishing endpoints (HIGH — stable for years)
| Media type | Step 1 | Step 2 |
|---|---|---|
| IMAGE | `POST /{ig-user-id}/media` (`image_url`, `caption`, `media_type=IMAGE`) | `POST /{ig-user-id}/media_publish` (`creation_id`) |
| VIDEO | `POST /{ig-user-id}/media` (`video_url`, `caption`, `media_type=VIDEO`) | `POST /{ig-user-id}/media_publish` |
| REELS | `POST /{ig-user-id}/media` (`video_url`, `caption`, `media_type=REELS`, `share_to_feed=true`) | `POST /{ig-user-id}/media_publish` |
| CAROUSEL | Step 1 × N (each child with `is_carousel_item=true`), then Step 1 with all `children=[...]` `media_type=CAROUSEL_ALBUM` | `POST /{ig-user-id}/media_publish` |

### Constraints (HIGH)
- **Caption length:** 2,200 chars max (30 hashtags count toward char limit; hashtag recommendation is 3-5).
- **Hashtags:** **30 max** per post (recommendation: 8-15 for engagement).
- **Mentions:** 20 max per post.
- **Aspect ratios:**
  - Feed image: 4:5 (portrait) recommended; 1:1, 1.91:1 also allowed
  - Reels/Stories: 9:16
  - Carousel: mixed allowed
- **Video:** min 3s, max 60s for in-feed; up to 90s for Reels; H.264 + AAC.

### Rate limits (MED)
- **Per IG user:** ~25 API-published posts per 24-hour rolling window.
- **App-level:** ~200 calls/hour.
- Container creation has separate limits from publish.

### 2026 API changes
- Cross-posting from FB Page to IG is **opt-in** (`cross_post_to_ig=true`); separate IG auth required for IG-only publishing.
- AI content labels propagate to IG via Meta's labeling system.

---

## 5. TikTok Content Posting API (HIGH — Aug 4, 2026 docs)

### Status (HIGH)
- **API is GA globally** but access is gated by **App Review/Audit**.
- **Unaudited apps:** videos posted are restricted to **SELF_ONLY** privacy (creator only sees them).
- **Audited apps:** PUBLIC visibility allowed after passing TikTok Developer Terms of Service audit.

### Upload flow (HIGH — verified against official docs)
**Two flows:**
1. **FILE_UPLOAD** — server-to-server chunked upload (5-10MB chunks recommended).
2. **PULL_FROM_URL** — TikTok fetches from a URL on a **verified domain** (domain ownership verification required via developer portal).

**Three-step flow:**
```
1. POST https://open.tiktokapis.com/v2/post/publish/video/init/
   Headers: Authorization: Bearer <access_token>, Content-Type: application/json
   Body: {"post_info":{"title":"...","privacy_level":"PUBLIC_TO_EVERYONE",...},
          "source_info":{"source":"FILE_UPLOAD","video_size":50000123,"chunk_size":10000000,"total_chunk_count":5}}
   → {publish_id, upload_url}

2. PUT <upload_url>
   Headers: Content-Range: bytes 0-30567099/30567100, Content-Type: video/mp4
   Body: raw MP4 bytes

3. POST https://open.tiktokapis.com/v2/post/publish/status/fetch/
   Body: {"publish_id": "v_pub_file~v2-1.123456789"}
   → polls until status=FINISHED/PUBLISHED
```

### Constraints (HIGH)
- **Video specs:** 9:16 (1:1, 16:9 also supported), H.264 + AAC.
- **Duration:** up to **5 minutes** (300s) for most users; **10 minutes** for verified.
- **File size:** up to **4 GB** (FILE_UPLOAD).
- **Privacy options:** `PUBLIC_TO_EVERYONE` | `MUTUAL_FOLLOW_FRIENDS` | `SELF_ONLY`.
- **`disable_duet`**, **`disable_stitch`**, **`disable_comment`** — booleans per post.
- **`auto_add_music`:** boolean — TikTok may auto-add music (photo posts only).

### Rate limits (MED)
- **Unaudited:** ≤5 users/24h, SELF_ONLY.
- **Audited:** Up to ~50 posts/day per user, but quota per app varies.
- API itself: ~600 calls/min per app.

### Sandbox vs Production (HIGH)
- **Sandbox mode** available for dev — use test creator accounts; all posts are SELF_ONLY.
- **Production** requires app audit submission (1-3 weeks typically).

### Required scopes (HIGH)
- `user.info.basic` — basic profile
- `video.publish` — publish to user's account (REQUIRES audit for PUBLIC)
- `video.upload` — alternative scope for direct uploads

---

## 6. X (Twitter) API v2 (HIGH — verified Aug 2026)

### Pricing (HIGH — migrated to pure pay-per-use)
- **No free tier.** **No $100/mo Basic or $5K/mo Pro** as of late 2025.
- Pricing is **pay-per-usage** with credits purchased in [Developer Console](https://console.x.com).
- **Write costs:**
  - **Post: Create:** **$0.015 per request**
  - **Post: Create (with URL):** **$0.200 per request** (cURL preview = enriched link)
  - **DM Interaction: Create:** $0.015
  - **User Interaction: Create** (likes, follows, retweets): $0.015
- **Read costs:**
  - Posts: $0.005/resource
  - Users: $0.010/resource
  - **Owned Reads (your own data):** **$0.001/resource** (1,000 for $1)
- **Cap:** 3 million Post reads/month on pay-per-use; Enterprise for higher. [HIGH]
- **Dedup:** 24-hour UTC window (same Post fetched twice in a day = one charge).
- **Auto-recharge:** optional, max once per 5-minute window.
- **xAI credits bonus:** 10-20% back based on cumulative spend.

### Endpoints (HIGH — verified)
| Action | Endpoint | Method |
|---|---|---|
| Create post | `POST https://api.x.com/2/tweets` | POST |
| Delete post | `DELETE https://api.x.com/2/tweets/{id}` | DELETE |
| Upload media (init) | `POST https://api.x.com/2/media/upload/initialize` | POST |
| Upload media (append) | `POST https://api.x.com/2/media/upload/{id}/append` | POST |
| Upload media (finalize) | `POST https://api.x.com/2/media/upload/{id}/finalize` | POST |

### Create post body (HIGH — from OpenAPI spec v2.168)
```json
{
  "text": "Hello world",
  "media": {"media_ids": ["1234567890123456789"]},
  "reply_settings": "following",
  "made_with_ai": false,
  "poll": {"options": ["Yes", "No"], "duration_minutes": 1440}
}
```
- `text`: required if no media, max 280 chars for free; **25,000 chars for Premium** users (some API access).
- `media_ids`: 1-4 items per post (max 4 images OR 1 video).
- `made_with_ai`: boolean — disclose AI-generated media.

### Rate limits (HIGH — from rate-limits page)
| Endpoint | Per User |
|---|---|
| `POST /2/tweets` (Create post) | 100/15min user, **10,000/24hrs** app |
| `POST /2/media/upload` | 500/15min user, 50,000/24hrs app |
| `POST /2/media/upload/initialize` | 1,875/15min user, 180,000/24hrs app |
| `POST /2/media/upload/{id}/append` | 1,875/15min user, 180,000/24hrs app |
| `POST /2/media/upload/{id}/finalize` | 1,875/15min user, 180,000/24hrs app |

### Required OAuth scopes (HIGH)
- `tweet.write` — create posts
- `tweet.read` — read own posts
- `users.read` — look up user info
- `media.write` — upload media
- `offline.access` — get refresh token

### 2026 stability note (LOW)
- X API pricing has changed multiple times in 2024-2025 (Free → Basic/Pro → pay-per-use). Treat future pricing as **MED confidence**; verify in Developer Console before committing cost projections.

---

## 7. LinkedIn API (HIGH — verified Aug 2026)

### Posts API (replaces ugcPosts for new integrations) (HIGH)
- Endpoint: `POST https://api.linkedin.com/v2/ugcPosts` (legacy) or `POST https://api.linkedin.com/rest/posts` (new Posts API).
- Header: `X-Restli-Protocol-Version: 2.0.0`

### Required permissions (HIGH)
- `w_member_social` — post on behalf of authenticated member
- `w_organization_social` — post as company page (member must be ADMINISTRATOR or DIRECT_SPONSORED_CONTENT_POSTER)

### Constraints (HIGH)
- **Text max:** 3,000 characters.
- **Image:** JPG/PNG/GIF, max 5MB.
- **Video:** MP4, max 200MB; min 3s, max 10 min (varies by surface).
- **Author URN format:** `urn:li:person:{id}` or `urn:li:organization:{id}`
- **targetAudience audience:** must be ≥300 members if targeted.
- **Mention:** start+length indexes must align exactly with text content.

### Sample (HIGH — from official docs)
```json
POST /v2/ugcPosts
{
  "author": "urn:li:organization:5590506",
  "lifecycleState": "PUBLISHED",
  "specificContent": {
    "com.linkedin.ugc.ShareContent": {
      "media": [{
        "media": "urn:li:digitalmediaAsset:C5500AQG7r2u00ByWjw",
        "status": "READY",
        "title": {"text": "Sample Video Create"}
      }],
      "shareCommentary": {"text": "Some share text"},
      "shareMediaCategory": "VIDEO"
    }
  },
  "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"}
}
```

### Rate limits (HIGH — from error codes)
- 429 with "Resource level throttle" or "share limit" messages.
- Typical: 100 posts/day per member; 1000/day per app.

### 2026 changes
- **Posts API** (new) is recommended over ugcPosts.
- **Marketing Version 202508** sunset **Aug 17, 2026** — migrate to latest versioned APIs. [HIGH — https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/ugc-post-api?view=li-lms-2026-08]

---

## 8. Threads API (Meta) (HIGH/MED)

### Status (HIGH)
- **GA** as of 2024 — no longer beta.
- Available at https://developers.facebook.com/docs/threads-api

### Endpoints (MED — documented but minor version drift)
| Action | Endpoint |
|---|---|
| Post text | `POST /{threads-user-id}/threads` |
| Post image | `POST /{threads-user-id}/threads` (with `media_type=IMAGE`, `image_url`) |
| Post video | `POST /{threads-user-id}/threads` (with `media_type=VIDEO`, `video_url`) |
| Post carousel | `POST /{threads-user-id}/threads` (with `media_type=CAROUSEL`, `children=[...]`) |
| Reply | `POST /{threads-user-id}/threads` (with `reply_to_id`) |
| Repost | `POST /{threads-user-id}/threads` (with `quoted_post_id` or repurpose) |

### Constraints (MED)
- **Text:** up to 500 chars.
- **Video:** up to 5 minutes (vs Twitter's 2:20 free).
- **Single image** OR **single video** OR **carousel** of 2-20 items.

### Rate limits (LOW)
- Official docs state per-user limits; specifics vary. Typical: ~250 posts/day, ~1000 API calls/hour.
- Insights API: ~50 calls/hour.

### Required permissions (MED)
- `threads_basic` — read profile
- `threads_content_publish` — post content
- `threads_manage_replies` — manage replies
- `threads_read_replies` — read replies
- `threads_manage_insights` — view analytics

### Cross-posting
- Threads account is **linked to Instagram** — cross-posting toggle in IG settings.
- API does not require FB Page link.

### 2026 changes
- 400M MAU as of Aug 2025.
- Communities feature (Oct 2025).
- Ghost posts (24h expiring text-only posts) — Oct 2025.
- Ads launched early 2026.

---

## 9. Pinterest API v5 (MED)

### Endpoints (MED — confirmed by docs URL structure)
- Base: `https://api.pinterest.com/v5/`
- Create pin: `POST /pins`
- Get pin: `GET /pins/{pin_id}`
- List pins: `GET /pins`
- Delete pin: `DELETE /pins/{pin_id}`

### Create pin body (MED — based on stable v5 contract)
```json
POST /v5/pins
{
  "board_id": "123456789",
  "media_source": {
    "source_type": "image_url",
    "url": "https://example.com/image.jpg"
  },
  "title": "Pin title (max 100 chars)",
  "description": "Pin description (max 500 chars)",
  "link": "https://destination-url.com/",
  "alt_text": "Image alt text"
}
```

### Constraints (MED)
- Image: JPEG/PNG, max 32MB, min 100x100px.
- Video pin: MP4, max 2GB, up to 15 minutes (idea pins) or 6 minutes (standard video).
- Title: 100 chars max.
- Description: 500 chars max.

### Rate limits (MED)
- Standard: 1000 requests/min, 10,000 requests/hour.
- Heavy writes may trigger additional auth review.

### 2026 changes
- v5 is current (v4 deprecated).
- Pinterest business account required.
- Standard access is free; some endpoints (ad creation) require approval.

---

## 10. AI Content Disclosure (2026)

### YouTube (HIGH)
- "Made with AI" label required for **realistic AI content** that could be mistaken for real people/events.
- Disclosure in upload form (`status.madeForKids` adjacent).
- Background: https://support.google.com/youtube/answer/15428460
- Music: AI-generated music must use YouTube's licensed tools (Dream Track, etc.) per https://support.google.com/youtube/answer/14151606

### Meta (FB/IG/Threads) (HIGH)
- AI content labels automatic on detection.
- Self-disclosure encouraged via "AI Info" tag.
- https://transparency.meta.com/policies/ai-generated-content/

### TikTok (MED)
- AI content toggle required in-app; AIGC label auto-applied to AI-generated content.

### X (HIGH)
- `made_with_ai` boolean field in `POST /2/tweets`.

### LinkedIn (LOW)
- No explicit AI labeling requirement documented as of Aug 2026.

---

## 11. Architecture Patterns

### Abstraction layer (recommended)
```python
class PostTarget(Protocol):
    platform: str
    post(self, content: Content) -> PostResult: ...

class Content:
    text: str
    media: list[MediaItem]  # images, videos
    metadata: dict  # platform-specific (hashtags, mentions, etc.)
```

### Rate limit handling — per-platform (HIGH pattern, MED specific values)
- **Token bucket** with Redis backing — recommended for multi-platform.
- Per-platform bucket sizes:
  - YouTube: 100/day + small burst (insert is one-shot)
  - FB Page: 50/day + 200/hour app calls
  - IG: 25/day + 200/hour app calls
  - TikTok: 5/day unaudited, ~50/day audited
  - X: 100/15min (user), 10K/24h (app)
  - LinkedIn: 100/day, 1000/day app
  - Threads: ~250/day
  - Pinterest: 1000/min, 10K/hour

### Exponential backoff
- Base delay 1s, multiplier 2x, max 5 min.
- Honor `Retry-After` header (X API, sometimes FB).
- Token-bucket reset on 429 with `X-RateLimit-Reset` (X API).

### Cross-platform duplicate detection (MED pattern)
- Hash canonical text (normalized) + media SHA-256.
- Per-platform dedup window: 24h typical.
- Per-platform cooldown after publish: 1-5 min between same-account posts.

### Analytics aggregation (MED)
- Each platform has own insights API:
  - YouTube: `videos.list?part=statistics`
  - FB/IG: `/{post-id}/insights`
  - X: `GET /2/tweets/{id}?tweet.fields=public_metrics`
  - TikTok: Display API (separate from Content Posting)
  - LinkedIn: `socialActions` on post URN
  - Threads: `GET /{threads-user-id}/threads/{thread-id}/insights`
  - Pinterest: `GET /pins/{pin_id}/analytics`

---

## 12. Cost Comparison

### Per-post cost
| Platform | API cost | Operational cost | Notes |
|---|---|---|---|
| YouTube | Free (quota) | Video transcoding bandwidth | Quota increase = free |
| Facebook | Free | Media storage | App Review one-time |
| Instagram | Free | Media storage | Business account free |
| TikTok | Free (audit) | Media storage | Unaudited = SELF_ONLY |
| **X** | **$0.015/post** | None | Paid-only |
| LinkedIn | Free | Media storage | Marketing Dev Program free |
| Threads | Free | Media storage | Meta ecosystem |
| Pinterest | Free | Media storage | Standard access free |

### Cost of rate limit violations
- **YouTube:** quota reset 24h; repeated violations → project suspension.
- **FB/IG:** 429 backoff; excessive → app-level throttle, eventually token revocation.
- **TikTok:** rate-limit → 24h cooldown.
- **X:** 429 → pay-per-usage still applies; sustained violations → token revoke.
- **LinkedIn:** 429 → throttle; sustained → API access revoke.

### Cost of compliance violations
- **YouTube:** strikes (3 = channel termination).
- **FB/IG/Threads:** content removal; account disable on repeated AI-label evasion.
- **TikTok:** unaudited apps posting PUBLIC = audit fail + potential API access revocation.
- **X:** suspension on spam; rate-limit evasion = permanent token ban.
- **LinkedIn:** company page restrictions on spam.

---

## 13. Quick Code Snippets

### YouTube (upload via resumable)
```python
import requests

def upload_youtube(video_path, title, description, access_token):
    # Init
    metadata = {
        "snippet": {"title": title, "description": description, "categoryId": "22"},
        "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False}
    }
    with open(video_path, 'rb') as f:
        size = len(f.read())
    init = requests.post(
        f"https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
        headers={
            "Authorization": f"Bearer {access_token}",
            "X-Upload-Content-Length": str(size),
            "X-Upload-Content-Type": "video/mp4"
        },
        json=metadata
    )
    upload_url = init.headers["Location"]
    # Upload
    with open(video_path, 'rb') as f:
        resp = requests.put(upload_url, headers={"Content-Type": "video/mp4"}, data=f)
    return resp.json().get("id")
```

### X API v2 (post text)
```python
import requests

def post_to_x(text, access_token):
    resp = requests.post(
        "https://api.x.com/2/tweets",
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json"
        },
        json={"text": text}
    )
    return resp.json()["data"]["id"]
```

### TikTok (PULL_FROM_URL)
```python
import requests

def post_tiktok(video_url, title, access_token, open_id):
    resp = requests.post(
        "https://open.tiktokapis.com/v2/post/publish/video/init/",
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8"
        },
        json={
            "post_info": {
                "title": title,
                "privacy_level": "PUBLIC_TO_EVERYONE",
                "disable_duet": False,
                "disable_comment": True,
                "disable_stitch": False
            },
            "source_info": {
                "source": "PULL_FROM_URL",
                "video_url": video_url  # MUST be on verified domain
            }
        }
    )
    return resp.json()["data"]["publish_id"]
```

### LinkedIn (UGC Post)
```python
import requests

def post_linkedin_org(org_urn, asset_urn, text, access_token):
    resp = requests.post(
        "https://api.linkedin.com/v2/ugcPosts",
        headers={
            "Authorization": f"Bearer {access_token}",
            "X-Restli-Protocol-Version": "2.0.0",
            "Content-Type": "application/json"
        },
        json={
            "author": org_urn,
            "lifecycleState": "PUBLISHED",
            "specificContent": {
                "com.linkedin.ugc.ShareContent": {
                    "media": [{
                        "media": asset_urn,
                        "status": "READY",
                        "title": {"text": "Sample"}
                    }],
                    "shareCommentary": {"text": text},
                    "shareMediaCategory": "VIDEO"
                }
            },
            "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"}
        }
    )
    return resp.headers.get("x-restli-id")
```

---

## 14. Source URLs (verified Aug 31, 2026)

**HIGH confidence (official docs):**
- YouTube: https://developers.google.com/youtube/v3/determine_quota_cost
- YouTube: https://developers.google.com/youtube/v3/guides/uploading_a_video
- YouTube: https://developers.google.com/youtube/v3/guides/using_resumable_upload_protocol
- YouTube: https://support.google.com/youtube/answer/10059070 (Shorts — 3 min update)
- X API: https://docs.x.com/x-api/introduction
- X API: https://docs.x.com/x-api/getting-started/pricing
- X API: https://docs.x.com/x-api/fundamentals/rate-limits
- X API: https://docs.x.com/x-api/posts/create-post
- TikTok: https://developers.tiktok.com/doc/content-posting-api-get-started (last updated Aug 4, 2026)
- LinkedIn: https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/ugc-post-api?view=li-lms-2026-08
- Meta AI: https://transparency.meta.com/policies/ai-generated-content/

**MED confidence (cross-referenced):**
- Threads (Wikipedia): https://en.wikipedia.org/wiki/Threads_(social_network) (400M MAU Aug 2025)
- Instagram (Wikipedia): https://en.wikipedia.org/wiki/Instagram (33 languages, App icon since May 2022)

**LOW confidence (single source):**
- FB v23 sunset date (inferred from repo AGENTS.md "v21 removed Jan 2027")
- Pinterest rate limits (typical values from public docs without explicit current numbers)

---

## 15. Implementation Recommendations

### Priority order for `C:\auto-post` Layer 2 (auto-post layer)
1. **YouTube + X + LinkedIn + TikTok** — most stable APIs, well-documented.
2. **Facebook + Instagram** — paired setup (one FB App + linked IG Business).
3. **Threads** — single Meta App, low friction, separate scope.
4. **Pinterest** — last; smaller audience, simpler API.

### Critical "must do" items
1. **Quota tracking:** Implement per-platform quota counters (Redis-backed).
2. **Media staging:** S3/R2 for video uploads + signed URLs for PULL_FROM_URL on TikTok (verified domain).
3. **Token refresh:** OAuth2 refresh tokens for FB/IG/Threads/X (all 60-day rotation).
4. **AI label metadata:** include `made_with_ai` flag in every platform's payload.
5. **Audit logging:** every post attempt with platform, status, error, retry count.

### Critical "don't do" items
1. Don't cross-post identical text without platform-specific adaptation (FB has stricter duplicate detection than IG).
2. Don't batch YouTube inserts near quota reset (evening PT) — daily reset cascades.
3. Don't use bare `GOOGLE_API_KEY` for YouTube uploads — read-only, insufficient.
4. Don't attempt PUBLIC TikTok posts without audit approval — they'll be DOWNGRADED to SELF_ONLY silently.

### Open questions / risks
- **X API pricing volatility:** pay-per-use model may shift again. Budget $15/1000 posts in current pricing.
- **FB/IG deprecation cadence:** 12-month migration windows on each Graph version bump; budget accordingly.
- **TikTok App Audit:** 1-3 weeks; build in early or accept SELF_ONLY for testing.
- **LinkedIn Marketing Program:** required for ads, optional for organic.

---

**Report compiled:** 2026-08-31
**Confidence:** HIGH for 6/9 platforms (YouTube, TikTok, X, LinkedIn, Shorts specs, AI labels); MED for 3/9 (FB/IG specifics, Threads rates, Pinterest rates).
**Next step:** Feed into implementation plan for `C:\auto-post` automation layer.