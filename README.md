# Auto-Post — Standalone (C:\auto-post)

แยกระบบโพสต์อัตโนมัติจาก \graxia os\ มาเป็นโฟลเดอร์เดี่ยวที่ \C:\auto-post\

## มีอะไรบ้าง
| โฟลเดอร์ | มาจาก | ทำอะไร |
|---------|-------|--------|
| \utomation/content_generator.py\ | graxia os | สร้าง FB 6 โพสต์ + TikTok 3 สคริปต์ + Blog 2 บท/วัน |
| \utomation/meta_poster.py\ | graxia os | ยิง FB Page + สร้าง Ads (Graph v21) |
| \utomation/clip_poster.py\ | **ใหม่** | Batch โพสต์คลิป → IG Reels / FB Reels |
| \utomation/run_daily.py\ | graxia os | Orchestrator รายวัน |
| \ackend/agents/social/\ | graxia os | \acebook_agent.py\, \ase_social_agent.py\, \instagram_agent.py (ใหม่)\, \line_agent.py\ |
| \ackend/api/content_engine.py\ | graxia os | API Keywords/Articles/Approve/Publish |
| \ackend/tasks/content_engine_tasks.py\ | graxia os | Celery tasks generate/publish |
| \rontend/ContentEngine.tsx\ | graxia os | UI คิวอนุมัติ |
| \clips/\ | ใหม่ | วาง \.mp4\ + \captions.json\ แล้วรัน clip_poster |

## Quick Start
``powershell
cd C:\auto-post
copy .env.example .env  # ใส่ TOKEN ก่อน
python -m venv venv; .\venv\Scripts\Activate.ps1; pip install -r requirements.txt

# 1. สร้างคอนเทนต์ (ไม่ต้องใช้ AI ก็ได้)
python automation\content_generator.py
# หรือใช้ AI
python automation\content_generator.py --ai

# 2. ดูไฟล์ที่สร้าง
dir docs\content\generated\

# 3. โพสต์ FB (ต้องมี META_PAGE_TOKEN)
python automation\meta_poster.py --post "สวัสดีจาก auto-post"

# 4. โพสต์ IG Reels (ต้องมี IG_USER_ID + META_PAGE_TOKEN)
python backend\agents\social\instagram_agent.py --video https://cdn.example.com/clip.mp4 --caption "แคปชัน #reels" --reel

# 5. โพสต์คลิปเป็นชุด (วางไฟล์ใน clips\)
python automation\clip_poster.py          # dry-run
python automation\clip_poster.py --live   # ยิงจริง

# 6. รัน API + Celery (ถ้าต้องการคิวอนุมัติ)
uvicorn backend.api.content_engine:app --reload --port 8000
celery -A backend.tasks.content_engine_tasks worker --loglevel=info
``

## โฟลว์แนะนำ (Human-in-the-loop)
\\content_generator → docs/content/generated/*.json → คนตรวจใน ContentEngine.tsx → Approve → meta_poster / clip_poster → publish\\

## ที่มา
Source: \C:\Users\menum\graxia os\ — แยกเมื่อ 2026-08-25 01:58
ต้นฉบับยังคงอยู่ครบ ไม่ได้ลบ
