@echo off
REM Daily pipeline wrapper for auto-post monetization v1.
REM Runs: generate content -> enqueue YouTube Shorts -> publish.
REM Used by Windows Task Scheduler (tools/install_daily_task.ps1).

setlocal

set ROOT=C:\auto-post
set VENV_PY=%ROOT%\venv\Scripts\python.exe
set DATABASE_URL=sqlite+aiosqlite:///%ROOT%\auto_post.db
set LOG_DIR=%ROOT%\logs

REM Load .env into shell env (so if defined YOUTUBE_CLIENT_ID works for step 3)
for /f "usebackq tokens=1,2 delims==" %%A in ("%ROOT%\.env") do (
    if not "%%A"=="" set %%A=%%B
)

if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

REM Timestamp for log file (PowerShell — wmic deprecated on Win11)
for /f "delims=" %%I in ('powershell -NoProfile -Command "Get-Date -Format 'yyyyMMdd_HHmmss'"') do set TS=%%I

set LOG_FILE=%LOG_DIR%\daily_%TS%.log

echo === auto-post daily run at %date% %time% === > "%LOG_FILE%"

REM Step 1: Generate content (template-based, no OpenAI)
echo [step 1] generate content... >> "%LOG_FILE%"
"%VENV_PY%" "%ROOT%\automation\content_generator.py" >> "%LOG_FILE%" 2>&1
if errorlevel 1 goto :err

REM Step 2: Enqueue any new clips (--auto-fetch downloads stock footage if clips/ empty)
echo [step 2] enqueue youtube... >> "%LOG_FILE%"
"%VENV_PY%" "%ROOT%\automation\youtube_pipeline.py" --enqueue --auto-approve --auto-fetch >> "%LOG_FILE%" 2>&1
if errorlevel 1 goto :err

REM Step 3: Publish if YOUTUBE tokens present (best effort)
if defined YOUTUBE_CLIENT_ID (
    echo [step 3] publish youtube... >> "%LOG_FILE%"
    REM Always run publish + enqueue + approve; the pipeline skips clips already on YT
    "%VENV_PY%" "%ROOT%\automation\youtube_pipeline.py" --enqueue --auto-approve --publish --yes >> "%LOG_FILE%" 2>&1
    if errorlevel 1 (
        echo [warn] publish failed, will retry tomorrow >> "%LOG_FILE%"
    )
) else (
    echo [skip step 3] YOUTUBE_CLIENT_ID not set >> "%LOG_FILE%"
)

REM Step 4: Health check
echo [step 4] health check... >> "%LOG_FILE%"
"%VENV_PY%" "%ROOT%\automation\health_check.py" >> "%LOG_FILE%" 2>&1

echo === done at %date% %time% === >> "%LOG_FILE%"
exit /b 0

:err
echo === FAILED at %date% %time% === >> "%LOG_FILE%"
exit /b 1
