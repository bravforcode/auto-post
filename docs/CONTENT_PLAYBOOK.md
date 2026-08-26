# Content Playbook — evidence-based (compiled 2026-08-26)

ทุกข้ออ้างอิงแหล่งจริง แยก [OFFICIAL] = จาก Google/YouTube โดยตรง vs [COMMUNITY] = ผู้ปฏิบัติที่เชื่อถือได้

## 1. Algorithm: สิ่งที่ YouTube ยืนยันเอง
- Shorts จัดอันดับด้วย **performance + personalization**: "% ที่เลือกดู, avg view duration, avg % viewed" แล้วตามด้วย satisfaction (likes + post-watch survey) — [OFFICIAL] support.google.com/youtube/answer/11914225
- **View vs Swiped-away** เป็น metric ใน Analytics สำหรับเทียบ hook ระหว่างคลิป; seed-audience probe → กระจายหรือตายตาม performance — [OFFICIAL] Creator Insider "YouTube Shorts Algorithm Explained"
- **24 Aug 2026: view นับจาก first frame ทุกฟอร์แมต**; "engaged view" (ดูต่อหลัง first frame) คือตัวที่นับเข้า monetization/CTR/AVD — [OFFICIAL] blog.youtube/inside-youtube/engaged-views-youtube-explained
- Qualified Shorts views = public + engaged + **ไม่นับ loop** + ไม่นับ ad views — [OFFICIAL] blog.youtube (qualified watch hours, 12 Aug 2026)
- "Don't think algorithm, think audience" — ระบบไม่มีอคติต่อฟอร์แมตใด — [OFFICIAL] Creator Insider

## 2. Monetization reality (อัปเดตล่าสุด!)
| Tier | เงื่อนไข | ได้อะไร |
|---|---|---|
| Fan funding | 500 subs + 3 uploads/90d + (3k hrs หรือ 3M Shorts views/90d) | memberships/Super/Thanks |
| Ads+Premium (เดิม) | 1,000 subs + (4k hrs หรือ 10M Shorts views) | ad share |
| **Ads+Premium (ผู้สมัครใหม่ ตั้งแต่ 1 Feb 2027)** | **8,000 hrs หรือ 20M Shorts views/90d** | ad share |
- Shorts rev-share = 45% ของ subscription pool; long-form 55% — [OFFICIAL] blog.youtube YPP updates 2026 (10 Aug 2026)
- ⚠️ กลยุทธ์ที่ถูก: **long-form เป็นแกนรายได้**, Shorts เป็น funnel ดึง audience

## 3. Outlier methodology (สิ่งที่ pro ใช้หาไอเดีย)
- Outlier score = **views ÷ channel's typical views** (10x = ทำได้ 10 เท่าของ baseline ตัวเอง) — normalize ข้ามขนาดช่อง — [COMMUNITY] support.vidiq.com/articles/9660010-outliers, 1of10.com/blog/youtube-analytics-other-channels
- **Velocity (VPH) สำคัญกว่ายอดรวม**: 100K ใน 3 วัน ≠ 100K ใน 3 ปี — [COMMUNITY] 1of10 (2026-08-17)
- CTR/retention ของชาวบ้านมองไม่เห็น — outlier+VPH คือ proxy สาธารณะที่ดีที่สุด
- เครื่องมือของเรา: `automation/trend_scout.py` (LIVE — mostPopular TH + VPH + outlier proxy) → `docs/trend_report.md`

## 4. Content patterns ที่ข้อมูลชี้ (TH market 26 Aug 2026 snapshot)
- TH trending วันนี้: gaming Roblox/Brookhaven RP (NJChicky, TOR Torpedo), challenge-format (กิต งายย "วิ่ง 1000 รอบ"), ซีรีส์เนื้อหาต่อเนื่อง (#3, แฉ...) — series retention hook
- Trailer/gacha มี like% สูงผิดปกติ (8–9.6%) = engagement niche
- กฎการผลิตจาก pipeline: hook ≤2s (first frame มี motion/text), duration 25–40s, จบแบบ loop, series numbering ใน title

## 5. Workflow มาตรฐาน (สั่งได้เลย)
```powershell
.\venv\Scripts\python.exe automation\trend_scout.py --region TH --max 25   # หา what's hot
# เปิด docs\trend_report.md → เลือก format/angle ที่ outlier สูงแต่ทำตามได้ด้วยทรัพยากรตัวเอง
# ผลิตคอนเทนต์ต้นฉบับ (ห้าม reupload — YPP reused-content policy)
.\venv\Scripts\python.exe automation\highlight_cutter.py <file> --top 4 --dur 35
.\venv\Scripts\python.exe automation\youtube_pipeline.py --enqueue --auto-approve --publish
```

## 6. ข้อห้าม (กันตาย)
- ❌ Reupload คลิปคนอื่น/ไฮไลต์กีฬา/หนัง — reused content ตก YPP review
- ❌ ซื้อ view/ads ยิงตัวเอง — paid views ไม่นับ + ผิด policy
- ❌ คลิป <8s หรือ static — engaged-view threshold จะไม่ผ่าน
