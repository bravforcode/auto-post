# Design: เว็บระบบอนุมัติคอนเทนต์ครบวงจร (Hybrid Standalone) — Ruflo

**Date:** 2026-08-25
**Status:** Approved (Brainstorming 5/5)
**Scope:** C:\auto-post + shared DB/Redis กับ `graxia os`
**Decisions:** 3 roles (Viewer/Editor/Approver), ครบวงจร (Article+Social+Reels), Auto 100%, Hybrid (API แยก)

---

## 1. Architecture

### Goal
`C:\auto-post` รันเองได้ (`python -m uvicorn`, `celery worker`) โดยไม่ต้อง clone `graxia os` แต่แชร์ `DATABASE_URL` + `REDIS_URL` เดียวกัน เพื่อให้ `graxia os` เห็นข้อมูลเดียวกัน

### Stack
- **Backend:** FastAPI (Python) — reuse `backend/api/content_engine.py` + สร้าง `backend/app/` shim
  - `backend/app/database.py` — `AsyncSessionLocal`, `get_db` (จาก `app.database` เดิม)
  - `backend/app/config.py` — `pydantic-settings` รวม `META_*` + `FACEBOOK_*` ให้เป็น `META_*` เดียว, รวม `SITE_REBUILD_WEBHOOKS`
  - `backend/app/auth.py` — JWT + `get_current_user` (ทดแทน `app.middleware.auth`)
  - Unify Graph API → `v21.0` ทั้งหมด
- **DB:** Supabase Postgres + pgvector (reuse 5 tables เดิม) — add 3 tables ใหม่ (ดู §2)
- **Queue:** Redis (shared) — lock `lock:content:generate:{keyword_id}` TTL 600s แบบเดิม
- **Worker:** Celery — `generate_article_task`, `publish_article_task`, `seed_keywords_task` + `publish_social_task`, `publish_reel_task` ใหม่
- **Frontend:** Vite + React + TanStack Query + shadcn/ui — ขยาย `ContentEngine.tsx` เดิม
- **Media:** `CLIPS_DIR` fix → `Path(__file__).parent.parent / "clips"` + `MediaService.upload_to_r2()` คืน public URL ก่อนยิง IG
- **Infra:** `docker-compose.yml` (postgres+pgvector, redis) สำหรับ dev standalone; prod ใช้ Supabase/Railway เดิม

### Diagram
```
[ content_generator.py / Celery generate ] → content_articles/social_posts/reels_queue (status=draft)
        ↓
[ Frontend Queue ] — Viewer (read), Editor (edit), Approver (approve/reject/schedule)
        ↓ approve
[ Celery Auto-Publish ] — Redis lock → publish_article/social/reel → webhook / Graph API → status=published
        ↓
[ Stats Dashboard ] ← affiliate_clicks, revenue_snapshots, views
Shared DB ─── graxia os (read same tables)
```

---

## 2. Components (Bounded Contexts)

### 2.1 Auth & RBAC
- **Roles:** `viewer` (GET only), `editor` (GET+PATCH draft, create keyword), `approver` (approve/reject/publish/schedule)
- **Implementation:** JWT (`python-jose`), `role` in token, decorator `require_role(["approver"])` บน `PATCH /articles/{id}/approve`, `/reject`, `/publish`, `POST /generate`
- **Audit:** ทุก mutate เขียน `approval_audit_log` (who, when, from_status, to_status, review_notes)
- **Frontend:** hide/disable ปุ่มตาม role (Viewer ไม่เห็น Approve/Reject)

### 2.2 Unified Queue (Data Model)
Reuse 5 tables เดิม (`content_keywords`, `content_articles`, `affiliate_programs`, `affiliate_clicks`, `revenue_snapshots`) — แก้ import เป็น `from backend.app.database import Base`

Add 3 tables + 1 column:
```sql
social_posts (id, site, channel enum['facebook','tiktok'], body, status, scheduled_at, published_at, meta_post_id, error_message, created_by)
reels_queue (id, clip_path, caption, status enum['pending','uploading','ready','published','failed'], public_url, ig_media_id, fb_reel_id, scheduled_at)
approval_audit_log (id, entity_type, entity_id, action, from_status, to_status, actor_email, review_notes, created_at)
-- alter content_articles add column scheduled_at timestamptz (for Schedule flow)
```
Migration via `alembic` (reuse จาก `requirements.txt`)

### 2.3 Approval Workflow
- **Statuses:** `pending → processing → draft → review → approved → published` + `archived/failed`
- **Endpoints:**
  - `PATCH /articles/{id}/approve` — only `draft|review` → `approved` (existing, เพิ่ม role check)
  - `PATCH /articles/{id}/reject` — → `archived` + `review_notes` required
  - `POST /publish` — only `approved` → `published` (existing, เพิ่ม schedule)
  - `POST /social/posts/{id}/approve` + `/reels/{id}/approve` — ใหม่, reuse logic เดียวกัน
  - `POST /schedule` — `scheduled_at` + Celery `eta` (auto 100% แบบตั้งเวลา)
- **Validation:** `publish` ปฏิเสธถ้า `status != approved` (existing security fix คงไว้)

### 2.4 Auto-Publish Engine
- **Existing:** `generate_article_task` (Redis lock + pgvector duplicate + status flow), `publish_article_task` (webhook rebuild)
- **New:** `publish_social_task` → `meta_poster.post_to_page()`, `publish_reel_task` → `upload_to_r2() → InstagramAgent.post_reel()` (poll `FINISHED` ก่อน `publish`)
- **Scheduling:** `celery_app.send_task(..., eta=scheduled_at)` + `scheduled_at` column
- **Idempotency:** Redis lock `lock:publish:{entity_id}` + DB status checkก่อนยิง

### 2.5 Media Service
- **Fix:** `clip_poster.py:8` → `CLIPS_DIR = Path(__file__).resolve().parent.parent / "clips"`
- **Implement:** `backend/services/media_service.py::upload_to_r2(file_path) -> public_url` (boto3 + R2/S3)
- **Batch:** `clip_poster.py --live` เรียก `media_service` ทีละไฟล์ → `InstagramAgent` + `post_to_fb_reel`
- **Captions:** `captions.json` key = filename exact match (คงเดิม) + validate ก่อน publish

### 2.6 Stats Dashboard
- **Reuse:** `GET /stats` (asyncio.gather 9 queries) + เพิ่ม `social_30d`, `reels_30d`, `scheduled_count`
- **Frontend:** 4 stat cards เดิม + 2 cards ใหม่ (Social/Reels) + table `Recently Published` รวม 3 type

---

## 3. Data Flow (Auto 100%)

1. **Generate:** `content_generator.py --ai` หรือ `POST /generate` (Editor) → Celery `generate_article_task` → Redis lock → `pending→processing` → pgvector duplicate check → `generate_full_article()` (outline → parallel sections) → `draft` + `content_hash`
2. **Review:** Frontend polls `GET /articles?status=draft` (30s) → Editor แก้ `PATCH /articles/{id}` → Approver เปิด Preview Modal
3. **Approve:** Approver กด `Approve` (เลือก `Now` หรือ `Schedule`) → `PATCH /approve` → `approved` + `approval_audit_log` + ถ้า `Now` → dispatch `publish_*_task` ทันที, ถ้า `Schedule` → dispatch ด้วย `eta`
4. **Publish:**
   - Article → `publish_article_task` → `approved→published` + `published_at` + update `content_keywords.published_at` + webhook `SITE_REBUILD_WEBHOOK_MAP[site]`
   - Social → `publish_social_task` → `httpx POST https://graph.facebook.com/v21.0/{page_id}/feed`
   - Reel → `publish_reel_task` → `upload_to_r2` → `InstagramAgent.create_container` (REELS) → poll status → `publish`
5. **Result:** Frontend invalidates `content_drafts`, `content_published`, `content_stats` → แสดง Published table + Stats อัพเดต — Failed → `archived/failed` + `error_message`

---

## 4. Error Handling & Safety

- **Money Safety:** `meta_poster.build_ad_campaign(dry_run=True)` default `PAUSED`; `ENV != LIVE` ห้าม `--live` แม้ Approver กด publish; แยก `META_AD_ACCOUNT_ID` ชัดเจน
- **API Errors:** Graph API 429/5xx → Celery `max_retries=3`, `countdown=60*(retries+1)`, เก็บ `error_message` ลง row
- **Duplicate:** `is_duplicate_article()` via `embedding <=> query` (pgvector cosine) + `content_hash` SHA256
- **Lock Safety:** Redis `SET nx ex 600` + `finally: delete` แบบเดิม; ถ้า Redis down → degraded mode (log warning, continue) แบบเดิม
- **Auth Errors:** 401 → redirect login, 403 (Viewer กด approve) → toast `Forbidden: Approver only`
- **Media Errors:** `upload_to_r2` fail → `reels_queue.status=failed` + retry manual; `captions.json` missing key → fallback `Clip {stem} #autopost`
- **Validation:** `status` transition ผิด → 409, `review_notes` required on reject, `scheduled_at` must be future

---

## 5. Testing

- **Backend (pytest + pytest-asyncio):**
  - `test_rbac.py` — Viewer GET ok, POST/PATCH 403; Editor PATCH draft ok, approve 403; Approver approve ok
  - `test_status_flow.py` — pending→processing→draft→approved→published success, draft→published 409, approve non-draft 409
  - `test_redis_lock.py` — second `generate_article_task` with same keyword_id → skipped `already_processing`
  - `test_duplicate.py` — mock `is_duplicate_article` true → `archived` + `Semantic duplicate`
  - `test_publish_webhook.py` — mock `httpx.AsyncClient` → webhook fired with correct site
- **Media:**
  - `test_media_service.py` — mock R2 upload → public_url, fix CLIPS_DIR resolves to `C:\auto-post\clips`
- **Frontend (bun test + Testing Library):**
  - `ContentEngine.test.tsx` — Viewer hides Approve/Reject buttons, Editor shows Edit but not Approve, Approver shows all
  - Queue renders `status=draft` only, `approve` invalidates queries
- **E2E (manual script):** `seed_keywords → generate → draft → approve (schedule+now) → mock publish → assert published + audit_log`

---

## 6. File Map (Changes)

- **New:** `backend/app/database.py`, `backend/app/config.py`, `backend/app/auth.py`, `backend/services/media_service.py`, `backend/api/social.py`, `backend/api/reels.py`, `backend/models/social.py`, `alembic/versions/*_social_reels.py`, `docker-compose.yml`
- **Modify:** `backend/api/content_engine.py` (import `backend.app.*`, add role guards), `backend/tasks/content_engine_tasks.py` (add 2 tasks), `automation/clip_poster.py` (fix path + implement upload), `automation/meta_poster.py` (pin v21), `frontend/ContentEngine.tsx` (3 tabs + role guards + schedule UI), `requirements.txt` (+ `boto3`, `python-jose`), `.env.example` (unify `META_*`, add `R2_*`, `JWT_SECRET`)
- **No Change:** `content_generator.py`, `content_engine_service.py`, `models/content_engine.py` (except import path)

---

## 7. Open Decisions (Resolved)

- Roles = 3 (Viewer/Editor/Approver) ✓
- Content = ครบวงจร Article+Social+Reels ✓
- Publish = Auto 100% (Now + Schedule) ✓
- Deploy = Hybrid (standalone code, shared DB/Redis) ✓
- Approach = B (สร้างใหม่ Hybrid, สะอาด) ✓
