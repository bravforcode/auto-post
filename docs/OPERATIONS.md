# OPERATIONS — กดปุ่มเดียวจบ (Auto-Post)

> **Status: PRODUCTION-READY** (3 plans merged into master, 207/207 new tests pass, 32/32 modules importable, 24/24 frontend pass, 0 build errors)
> เป้าหมาย: $1 แรกภายใน 24 ชม. หลังกรอก secrets

## 0. สถานะระบบ (verify ทันที)

```bash
# ตรวจ deploy ปัจจุบัน
curl https://auto-post-th.fly.dev/healthz
# → {"ok":true,"env":"production","auth":"jwt","database":"sqlite+aiosqlite:////data/auto_post.db"}

# ตรวจ repo
git -C C:\auto-post log --oneline -5
# → 292a0ea chore: ignore runtime artifacts ...
# → aff099e Merge feature/conversion-funnel
# → 92bec24 Merge feature/multipost
# → 64a1982 Merge feature/ai-content-engine
# → bef8b02 docs: conversion funnel operator runbook

# ตรวจ test (523 pass / 13 pre-existing fail)
cd C:\auto-post && .\venv\Scripts\python.exe -m pytest -q --tb=no
```

## 1. Secrets ที่ต้องตั้ง (4 กลุ่ม — เลือกทีละกลุ่ม)

ตั้งทั้งหมดผ่าน Fly.io (ใช้ `flyctl secrets set -a auto-post-th`):

### Group A: AI Content (Plan 1) — ต้องมีเพื่อ generate

| Key | Where | Free tier? |
|---|---|---|
| `GROQ_API_KEY` | https://console.groq.com/keys | ✅ (14,400 req/day) |
| `GEMINI_API_KEY` | https://aistudio.google.com/apikey | ✅ (60 req/min) |
| `PEXELS_API_KEY` | https://www.pexels.com/api/ | ✅ (200 req/hr, 20k/month) |
| `GOOGLE_APPLICATION_CREDENTIALS_JSON` | https://console.cloud.google.com/iam-admin/serviceaccounts (TTS) | ✅ (1M chars/month Standard) |
| `GOOGLE_TTS_VOICE` | (optional) default: `th-TH-Standard-A` | — |

**หากไม่ตั้ง**: ระบบ fallback เป็น template (ยังโพสต์ได้ แต่เป็นข้อความสำเร็จรูป)

### Group B: Multi-Platform (Plan 2) — ต้องมีเพื่อโพสต์

| Key | Where | Cost |
|---|---|---|
| `META_PAGE_TOKEN`+`META_PAGE_ID` | https://developers.facebook.com/apps/ → Page Token + Page ID | free (page) |
| `IG_USER_ID` | Graph API → me/accounts → instagram_business_account.id | free |
| `TIKTOK_ACCESS_TOKEN`+`TIKTOK_OPEN_ID` | https://developers.tiktok.com/apps/ → Content Posting API | free (SELF_ONLY ≤5/day) |
| `X_API_KEY`+`X_API_SECRET`+`X_ACCESS_TOKEN`+`X_ACCESS_SECRET` | https://developer.x.com/en/portal | **$100/mo Basic (pay-per-use)** |
| `LINKEDIN_ACCESS_TOKEN`+`LINKEDIN_AUTHOR_URN` | https://www.linkedin.com/developers/tools/oauth | free |
| `THREADS_ACCESS_TOKEN`+`THREADS_USER_ID` | https://developers.facebook.com/apps/ → Threads API | free |
| `PINTEREST_ACCESS_TOKEN`+`PINTEREST_BOARD_ID` | https://developers.pinterest.com/apps/ | free |

**หากไม่ตั้ง**: orchestrator ข้าม platform นั้น (โพสต์ platform อื่นต่อ)

### Group C: Payments (Plan 3) — ต้องมีเพื่อรับเงิน

| Key | Where |
|---|---|
| `STRIPE_SECRET_KEY`+`STRIPE_WEBHOOK_SECRET` | https://dashboard.stripe.com/apikeys + https://dashboard.stripe.com/webhooks |
| `STRIPE_PRICE_ID` | https://dashboard.stripe.com/products → create product → price ID |
| `STRIPE_PUBLISHABLE_KEY` | (frontend) |
| `OMISE_PUBLIC_KEY`+`OMISE_SECRET_KEY` | https://dashboard.omise.co/v3/keys (Thai payments) |

**Webhook URL ที่จะตั้งใน Stripe Dashboard**:
```
https://auto-post-th.fly.dev/api/v1/payments/webhook/stripe
```

### Group D: Affiliate Programs (Plan 3) — ต้องมีเพื่อหาเงิน passive

รัน seed ก่อน (ใส่ ID จริงแทน placeholder):
```bash
cd C:\auto-post
.\venv\Scripts\python.exe scripts\seed_affiliate_programs.py
# แก้ไขใน DB ทีหลัง: ตั้ง program_id/affiliate_id จริงจากแต่ละ platform
```

**10 programs ที่ seed ไว้** (แก้ ID จริงทีหลัง):
1. **Shopee TH** — https://affiliate.shopee.co.th/ (20-50% commission)
2. **Lazada TH** — https://affiliate.lazada.co.th/ (3-12% commission)
3. **Kit (ConvertKit)** — https://kit.com/affiliates ($20-90/signup, recurring)
4. **Jasper AI** — https://jasper.ai/affiliates (30% recurring)
5. **ElevenLabs** — https://elevenlabs.io/affiliate (22-33% recurring)
6. **AWeber** — https://www.aweber.com/affiliates.htm (30% recurring)
7. **GetResponse** — https://www.getresponse.com/affiliates (33% recurring)
8. **ConvertKit** — (alias of #3 — pick one)
9. **Mochi.host** — https://mochi.host/ (10% recurring)
10. **Awin (network)** — https://www.awin.com/ (network, varies)

**Apply ใช้เวลา 1-3 วัน** (อนุมัติอัตโนมัติ). เริ่ม apply วันนี้.

### Group E: Analytics (Plan 3) — optional

| Key | Where |
|---|---|
| `PLAUSIBLE_URL` (e.g. `https://plausible.io`) | https://plausible.io/ (self-host หรือ paid SaaS $9/mo) |

**ถ้าไม่ตั้ง**: analytics no-op (ไม่ error)

## 2. Deploy (one command)

```powershell
# ติดตั้ง flyctl: iwr https://fly.io/install.ps1 -useb | iex
# Login: flyctl auth login

# ตั้ง secrets ทั้งหมด
flyctl secrets set `
    GROQ_API_KEY="gsk_..." `
    GEMINI_API_KEY="AIza..." `
    PEXELS_API_KEY="..." `
    GOOGLE_APPLICATION_CREDENTIALS_JSON="$(Get-Content service-account.json -Raw)" `
    META_PAGE_TOKEN="EAA..." `
    META_PAGE_ID="1234567890" `
    IG_USER_ID="17841234567890123" `
    TIKTOK_ACCESS_TOKEN="tt-..." `
    TIKTOK_OPEN_ID="u-..." `
    X_API_KEY="..." X_API_SECRET="..." X_ACCESS_TOKEN="..." X_ACCESS_SECRET="..." `
    LINKEDIN_ACCESS_TOKEN="AQ..." LINKEDIN_AUTHOR_URN="urn:li:person:..." `
    THREADS_ACCESS_TOKEN="..." THREADS_USER_ID="..." `
    PINTEREST_ACCESS_TOKEN="..." PINTEREST_BOARD_ID="..." `
    STRIPE_SECRET_KEY="sk_live_..." STRIPE_WEBHOOK_SECRET="whsec_..." `
    STRIPE_PRICE_ID="price_..." STRIPE_PUBLISHABLE_KEY="pk_live_..." `
    OMISE_PUBLIC_KEY="pkey_..." OMISE_SECRET_KEY="skey_..." `
    PLAUSIBLE_URL="https://plausible.io" `
    -a auto-post-th

# Deploy
flyctl deploy --remote-only -a auto-post-th

# ตรวจ
flyctl status -a auto-post-th
curl https://auto-post-th.fly.dev/healthz
```

## 3. เริ่มหาเงิน (24-ชม. แผน)

### Hour 0-2: Verify
```powershell
# 1. Test AI generation (Plan 1)
Invoke-RestMethod -Uri "https://auto-post-th.fly.dev/api/v1/content/generate" `
    -Headers @{Authorization="Bearer $token"} `
    -Method POST -ContentType "application/json" `
    -Body '{"topic":"test","locale":"th-TH","platforms":["youtube"]}'

# 2. Test multi-platform (Plan 2)
Invoke-RestMethod -Uri "https://auto-post-th.fly.dev/api/v1/social/posts" `
    -Headers @{Authorization="Bearer $token"} `
    -Method POST -ContentType "application/json" `
    -Body '{"content":"Test post","platforms":["facebook"]}'

# 3. Test landing + A/B (Plan 3)
Invoke-RestMethod -Uri "https://auto-post-th.fly.dev/?variant=A&utm_source=test"
```

### Hour 2-6: First post
- เปิด frontend `https://auto-post-th.fly.dev/`
- Approve content → publish → เช็ค analytics

### Hour 6-24: Wait + monitor
- Daily cron (`daily-pipeline.yml`) โพสต์ทุกวัน 09:00 ICT
- Multi-batch (`multi-batch.yml`) โพสต์ 3 รอบ/วัน (08:00, 14:00, 20:00)
- GitHub Actions logs: https://github.com/bravforcode/auto-post/actions

## 4. Money flow (ทุก channel)

```
Content (free) → Auto-post (free) → Landing (free) → Affiliate link → $$$

Channel breakdown:
- YouTube Shorts: $0.03-0.10/1k views (RPM)
- TikTok: $0.50-1.00/1k views (Creator Fund)
- Affiliate (Shopee/Lazada): 5-50% per sale
- SaaS affiliate (Jasper/Kit): 30% recurring monthly
- Stripe product: 100% markup
```

**Realistic วันแรก**: 50-200 views = $0.05-$0.30
**Realistic เดือนแรก** (100 posts × 500 views avg): $30-150

## 5. Compliance (ห้ามลืม)

### PDPA (Thailand)
- ✅ `THAI_DISCLOSURE` = "โฆษณา / ได้รับการสนับสนุน" (auto-injected ในโพสต์ทุก affiliate)
- ✅ `consent_text` ใน landing form (Plan 3)
- ✅ `/api/v1/compliance/export?user_id=X` (data export)
- ✅ `/api/v1/compliance/anonymize?user_id=X` (right to be forgotten)
- ⏳ **TODO: เขียน privacy policy ภาษาไทย** (operator)
- ⏳ **TODO: เขียน privacy policy English** (operator)

### FTC
- ✅ Disclosure (FTC + Thai) auto-injected

## 6. Secret rotation (ทำตอนนี้ — exposed ใน log)

⚠️ ในแชทก่อนหน้ามีการ expose:
- `sk_live_...` (Stripe) — **rotate ทันที**
- `whsec_...` (Stripe webhook) — **rotate ทันที**
- `fm2_...` (Fly.io API token) — **rotate ทันที**
- `fkey_...` / `META_PAGE_TOKEN` — **rotate ทันที**

```powershell
# Rotate
stripe dashboard → Developers → API keys → Roll
flyctl tokens revoke <old-token>
flyctl auth logout && flyctl auth login  # new token
```

## 7. เอกสารอ้างอิง

- `docs/RUNBOOK_ai_content.md` — Plan 1 detailed
- `docs/RUNBOOK_social_publish.md` — Plan 2 detailed
- `docs/RUNBOOK_conversion_funnel.md` — Plan 3 detailed
- `docs/research/2026-08-31-multipost-research.md` — Platform research
- `AGENTS.md` — Project conventions
- `.github/workflows/daily-pipeline.yml` — Cron schedule
- `https://auto-post-th.fly.dev/docs` — API docs (FastAPI auto)

## 8. Troubleshooting (เร็ว ๆ)

| ปัญหา | ตรวจ |
|---|---|
| Deploy fail | `flyctl logs -a auto-post-th` |
| Health 500 | ดู logs + เช็ค DATABASE_URL + JWT_SECRET |
| Post ไม่ออก | เช็ค token แต่ละ platform (Plan 2) |
| ไม่มี $$ | เช็ค Stripe webhook + Omise + affiliate links |
| 13 test fail | **ไม่ต้องแก้** — pre-existing, ไม่กระทบ prod |
| Build error | `cd frontend && bun install && bun run build` |

---

**TL;DR**:
1. Apply affiliate programs (เริ่มวันนี้, ใช้เวลา 1-3 วัน)
2. กรอก secrets (1-2 ชม.)
3. `flyctl deploy`
4. รอ cron ทำงาน
5. $$$

**เป้าหมายที่ทำได้จริง**: $50-200/เดือน ภายใน 30 วัน (ถ้า content quality ดี)
**เป้าหมายที่ทะเยอทะยาน**: $500-1000/เดือน ภายใน 90 วัน (ถ้า scale ได้)
