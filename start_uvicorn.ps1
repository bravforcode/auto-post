$env:DATABASE_URL = "postgresql+asyncpg://auto_post:auto_post@localhost:5433/auto_post"
$env:CELERY_BROKER_URL = "redis://localhost:6380/1"
$env:REDIS_URL = "redis://localhost:6380/0"
$env:JWT_SECRET = "dev-secret-pilot-32chars-long-okay-x"
$env:Path = "C:\auto-post\venv\Scripts;$env:Path"
Set-Location C:\auto-post
& "C:\auto-post\venv\Scripts\python.exe" -m uvicorn backend.main:app --host 0.0.0.0 --port 8001
