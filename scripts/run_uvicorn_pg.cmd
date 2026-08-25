@echo off
set DATABASE_URL=postgresql+asyncpg://auto_post:auto_post@localhost:5433/auto_post
set CELERY_BROKER_URL=redis://localhost:6380/1
cd /d C:\auto-post
C:\auto-post\venv\Scripts\python.exe -m uvicorn backend.main:app --port 8100 >> C:\auto-post\scripts\uvicorn_pg.log 2>&1
