# Operations handoff — Auto-Post

> สถานะเอกสาร: engineering handoff สำหรับ controlled validation
>
> เอกสารนี้ไม่ใช่หลักฐานว่า deploy สำเร็จ, provider ทำงานสำเร็จ, มีรายได้,
> หรือมีการตรวจ billing แล้ว การยิงโพสต์, โฆษณา, payment, upload และการ
> migrate production ต้องมีผู้ปฏิบัติงานอนุมัติแยกต่างหาก

## Source of truth

- [DEPLOY.md](DEPLOY.md) — PostgreSQL/Redis/Caddy deployment ที่ควบคุมขอบเขต
- [RUNBOOK.md](RUNBOOK.md) — incident และ local development runbook
- [RUNBOOK_social_publish.md](RUNBOOK_social_publish.md) — provider dispatch และ replay
- [RUNBOOK_YOUTUBE_PRIVATE_PILOT.md](RUNBOOK_YOUTUBE_PRIVATE_PILOT.md) — YouTube private pilot
- [VIDEO_ANALYSIS.md](VIDEO_ANALYSIS.md) — public-only worker, consent, coverage, readiness
- [MIGRATIONS.md](MIGRATIONS.md) — Alembic chain และ migration verification
- [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md) — consolidated external-gate evidence

## 1. ตรวจสถานะโดยไม่ยิง provider

รันจาก `C:\auto-post`:

```powershell
.\venv\Scripts\python.exe scripts\doctor.py --safe --json
.\venv\Scripts\python.exe scripts\validate_contract.py
.\venv\Scripts\python.exe -m alembic heads
.\venv\Scripts\python.exe scripts\production_readiness.py --json
```

ถ้า API ทำงานอยู่ ให้ตรวจเพิ่ม:

```powershell
Invoke-WebRequest http://127.0.0.1:8000/healthz
Invoke-WebRequest http://127.0.0.1:8000/readyz
Invoke-WebRequest http://127.0.0.1:8000/metrics
```

`doctor.py`, `/readyz` และ `/metrics` แสดงเฉพาะสถานะ/หมวดหมู่ที่ปลอดภัย ไม่
แสดง token, password, DSN, provider response หรือเนื้อหาวิดีโอ ถ้าไม่มี worker
ใน development ให้ถือว่าเป็น `skipped`; ใน staging/production จะเป็น readiness
failure จนกว่าจะตั้ง URL HTTPS และ token ครบ

`--safe` เป็น alias ที่อ่านง่ายสำหรับโหมดไม่ยิง network และเป็นค่าเริ่มต้นอยู่แล้ว
หากต้องการ probe worker จริงต้องใช้ `--probe-worker` แยกต่างหาก; ห้ามใช้สอง flag
พร้อมกัน

## 2. Video analysis: กติกาที่ห้ามข้าม

ระบบอ่านเฉพาะ public source และ worker แยกจาก API/Celery:

- `allow_cloud_media=false` เป็นค่าเริ่มต้น และ raw media cloud upload ต้อง
  opt-in ต่อ job
- `allow_transcript_egress` เป็น consent แยกจาก raw media และต้องใช้ร่วมกับ
  `redact_pii=true`
- ทุก field/claim ที่อ้าง evidence ต้องชี้ไปยัง evidence ID ที่มีอยู่จริง
- frame decode, OCR, transcript และ vision มี coverage แยกกัน; partial หรือ
  unknown status ห้ามถูกเลื่อนเป็น completed
- viewer จะเห็น summary/detail ที่ redact แล้ว; การ review ต้องใช้ role ที่
  เหมาะสมและยังต้องกด analysis approval แยกจาก editorial approval

การสร้าง draft จากผลวิเคราะห์ไม่เท่ากับอนุมัติให้ publish ระบบตรวจซ้ำทั้ง API
และ task layer ว่า result hash, evidence readiness, cleanup, analysis review
และ editorial approval ยังตรงกันก่อน dispatch ถ้าได้ `409` ให้แก้ blocker หรือ
review ตามขั้นตอน ห้ามเรียก task ตรงเพื่อหลบ gate

## 3. Publish outbox และ replay

ทุก entity/provider มี `PublishAttempt` เดียวตาม stable idempotency key และมี
สถานะ:

```text
dispatching → running → succeeded | partial | failed | manual_required
```

attempt ที่ `running` มี lease 15 นาที และ Celery beat เรียก stale-attempt
reconciler ทุก 5 นาที เมื่อ provider คืน external ID แล้วเกิด error ภายหลังให้
เก็บเป็น `partial`; replay ต้องข้าม provider ที่มี ID แล้ว การไม่มี provider
receipt ให้เป็น `manual_required` ไม่ใช่ความสำเร็จปลอม

เมื่อ publish ค้าง ให้ตรวจตามลำดับ:

```powershell
.\venv\Scripts\python.exe scripts\doctor.py --safe --json
Invoke-WebRequest http://127.0.0.1:8000/readyz
Invoke-WebRequest http://127.0.0.1:8000/metrics
```

อย่าประกาศว่า provider ไม่มี side effect เพียงเพราะ process ของเราตาย หากไม่มี
external ID ให้ operator ตรวจใน provider ก่อน replay

## 4. Automation และ live confirmation

คำสั่ง live-capable ต้องเริ่มจาก preview:

```powershell
python automation\meta_poster.py --post "preview" --dry-run
python automation\meta_poster.py --ads --dry-run
python automation\clip_poster.py
python automation\youtube_pipeline.py --enqueue
python automation\run_daily.py
```

การยิงจริงต้องระบุ flag และ confirmation ของคำสั่งนั้นเอง เช่น `--live --yes`
หรือ environment confirmation ที่ตรงกัน คำสั่ง daily ไม่ส่ง ad/post จริงโดย
ปริยาย และ Meta daily budget ต้องไม่เกิน `META_DAILY_BUDGET_MAX` ก่อน request
แรก ค่า `PILOT_MODE` และ YouTube private/allowlist policy ยังคงเป็น fail-closed

ชุด test ทั้งหมดไม่ทำ live post, ad spend, payment, public upload หรือ cloud raw
media upload

## 5. Migration และ deployment

Alembic revision chain ใช้ PostgreSQL/pgvector สำหรับ deployment; SQLite ใช้ได้
เฉพาะ test fixture และ local private-pilot bootstrap (`scripts/init_schema_sqlite.py`)
อย่าใช้ SQLite เป็นหลักฐานว่า PostgreSQL DDL ผ่าน

Production/staging procedure:

1. ใช้ CI-passing tag และ backup ที่ตรวจ restore ได้
2. ตั้ง secret ผ่าน secret file/secret manager; ห้ามใส่ค่าใน `.env.production`
3. ให้ migrate service รัน `alembic upgrade head` บน PostgreSQL
4. ตรวจ `/readyz`, worker HTTPS/token, backup และ cleanup ก่อนเปิด scheduler
5. เปิด live pilot ทีละรอบโดยผู้เฝ้าดู และหยุด scheduler ได้ทันทีเมื่อพบความผิดปกติ

ดูขั้นตอนเต็มใน [DEPLOY.md](DEPLOY.md) และอย่ารัน deployment จาก dirty working
tree นี้โดยอัตโนมัติ

## 6. Secret/privacy hygiene

- ไม่อ่านหรือพิมพ์ค่าจาก `.env`, secret files, OAuth refresh tokens หรือ webhook
  secrets เพื่อทำ diagnostics
- child process ได้รับ environment แบบ allowlist; browser/yt-dlp/FFmpeg/agy ไม่
  ควร inherit credential ที่ไม่เกี่ยวข้อง
- transcript egress เป็น text-only และต้องมี explicit consent; raw media consent
  ไม่ได้แปลว่าอนุญาต transcript egress
- cleanup ที่ไม่ยืนยันต้องเป็น blocker/alert และห้ามเรียกผลว่า deleted
- ผล benchmark เป็น local accuracy/latency evidence ไม่ใช่ข้ออ้างเรื่อง provider
  billing หรือ subscription

## 7. Known unverified paths

สิ่งต่อไปนี้ต้องตรวจแยกด้วย credential และสภาพแวดล้อมที่ผู้ใช้ควบคุมก่อน claim:

- live Meta, Instagram, TikTok, YouTube, R2, payment และ webhook delivery
- PostgreSQL migration บน database จริงที่ได้รับอนุมัติ
- worker production readiness และ model/provider quota ภายนอก
- ความแม่นยำ production ของ ASR/OCR/VLM/diarization และ billing attribution
- รายได้, conversion, reach, quota หรือ cost savings ใด ๆ

หลักฐานที่มีใน repository คือ contract/unit/integration tests และ bounded local
worker checks เท่านั้น จึงควรรายงานผลตามคำสั่งและ exit code ที่รันจริงทุกครั้ง
