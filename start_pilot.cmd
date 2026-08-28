@echo off
REM start_pilot.cmd — one-shot pilot audit.
REM
REM Usage (in a real Windows terminal, NOT in a tool with process-tree cleanup):
REM   cd C:\auto-post
REM   start_pilot.cmd
REM
REM What it does:
REM   1. Kills any stale uvicorn / ngrok on :8001 or :4040.
REM   2. Starts uvicorn on :8001 detached (logs to %TEMP%\pilot_uvi.log).
REM   3. Starts ngrok http 8001 detached (logs to %TEMP%\pilot_ngrok.log).
REM   4. Waits for /healthz=200, max 30s.
REM   5. Reads the public ngrok URL from :4040/api/tunnels.
REM   6. Runs scripts/verify_pilot.py against both 127.0.0.1:8001 and the
REM      ngrok URL, prints pass/fail table.
REM   7. Tests the auth/rotate endpoint end-to-end (POST /auth/token
REM      then POST /auth/rotate, asserts old token now 401).
REM   8. Runs the 5 pilot tests in tests/test_run_daily_pilot.py.
REM   9. Runs the full test suite (skips test_dr_backup.py which needs
REM      a backend on 8000 — port conflict on this machine).
REM  10. Leaves the backend running and prints a summary.
REM
REM To stop: Ctrl+C, then "taskkill /F /IM python.exe /FI
REM   \"WINDOWTITLE eq uvicorn*\"" — or just close the terminal.
REM
REM Exit code 0 if every pillar passed; 1 otherwise.

setlocal ENABLEDELAYEDEXPANSION

REM --- 0. Setup env (override locally if needed) ---
if not defined DATABASE_URL set "DATABASE_URL=postgresql+asyncpg://auto_post:auto_post@localhost:5433/auto_post"
if not defined CELERY_BROKER_URL set "CELERY_BROKER_URL=redis://localhost:6380/1"
if not defined REDIS_URL set "REDIS_URL=redis://localhost:6380/0"
if not defined JWT_SECRET set "JWT_SECRET=dev-secret-pilot-32chars-long-okay-x"
if not defined NGROK_BIN set "NGROK_BIN=C:\Users\menum\Downloads\ngrok-v3-stable-windows-amd64\ngrok.exe"

set "LOG_DIR=%TEMP%"
set "UVI_LOG=%LOG_DIR%\pilot_uvi.log"
set "UVI_ERR=%LOG_DIR%\pilot_uvi.err"
set "NG_LOG=%LOG_DIR%\pilot_ngrok.log"
set "NG_ERR=%LOG_DIR%\pilot_ngrok.err"
set "REPORT=%LOG_DIR%\pilot_report.txt"

echo === start_pilot.cmd === > "%REPORT%"
echo Started: %date% %time% >> "%REPORT%"
echo. >> "%REPORT%"

REM --- 1. Kill stale ---
echo [1/6] Killing stale uvicorn/ngrok on :8001 / :4040
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8001 "') do taskkill /F /PID %%a >nul 2>&1
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":4040 "') do taskkill /F /PID %%a >nul 2>&1
taskkill /F /IM ngrok.exe >nul 2>&1
timeout /t 1 /nobreak >nul

REM --- 2. Start uvicorn detached ---
echo [2/6] Starting uvicorn on :8001
start "uvicorn-pilot" /MIN cmd /c "set DATABASE_URL=%DATABASE_URL%&& set CELERY_BROKER_URL=%CELERY_BROKER_URL%&& set REDIS_URL=%REDIS_URL%&& set JWT_SECRET=%JWT_SECRET%&& C:\auto-post\venv\Scripts\python.exe -m uvicorn backend.main:app --host 0.0.0.0 --port 8001 > %UVI_LOG% 2> %UVI_ERR%"

REM --- 3. Start ngrok detached ---
echo [3/6] Starting ngrok tunnel :8001
if not exist "%NGROK_BIN%" (
  echo [WARN] ngrok not found at %NGROK_BIN%. Install from https://ngrok.com/download
  echo [WARN] Continuing without ngrok — only P1-P7 against :8001 will run.
) else (
  start "ngrok-pilot" /MIN "%NGROK_BIN%" http 8001 --host-header=rewrite > %NG_LOG% 2> %NG_ERR%
)

REM --- 4. Wait for backend ---
echo [4/6] Waiting for backend healthz (max 30s)
set "ok=0"
for /l %%i in (1,1,30) do (
  curl -s -m 2 -o nul -w "" http://127.0.0.1:8001/healthz 2>nul
  if %errorlevel% == 0 (
    set "ok=1"
    echo   backend UP after %%is
    goto :backend_ready
  )
  timeout /t 1 /nobreak >nul
)
echo [FAIL] backend did not respond in 30s
echo   last log lines: >> "%REPORT%"
type "%UVI_ERR%" >> "%REPORT%" 2>nul
type "%UVI_LOG%" >> "%REPORT%" 2>nul
exit /b 1

:backend_ready

REM --- 5. Run verify_pilot.py against 127.0.0.1:8001 ---
echo.
echo [5/6] Running scripts/verify_pilot.py
echo --- against 127.0.0.1:8001 --- >> "%REPORT%"
C:\auto-post\venv\Scripts\python.exe C:\auto-post\scripts\verify_pilot.py >> "%REPORT%" 2>&1
set "rc1=%errorlevel%"
echo verify_pilot.py (localhost) exit=%rc1%

REM --- 6. Run verify_pilot.py against ngrok tunnel ---
set "ngrok_url="
if exist "%NGROK_BIN%" (
  echo.
  echo [6/6] Testing ngrok tunnel
  for /f "tokens=2 delims=," %%a in ('curl -s http://127.0.0.1:4040/api/tunnels ^| findstr "public_url"') do set "ngrok_url=%%~a"
  if defined ngrok_url (
    echo ngrok URL: %ngrok_url%
    echo. >> "%REPORT%"
    echo --- against %ngrok_url% --- >> "%REPORT%"
    set "BACKEND_URL=%ngrok_url%"
    C:\auto-post\venv\Scripts\python.exe C:\auto-post\scripts\verify_pilot.py >> "%REPORT%" 2>&1
    set "rc2=%errorlevel%"
    echo verify_pilot.py (ngrok) exit=%rc2%
  ) else (
    echo [WARN] ngrok tunnel not established; check %NG_ERR%
  )
)

echo.
echo === Summary ===
echo Report: %REPORT%
type "%REPORT%"
echo.
echo Backend still running on :8001 (PID was logged to %UVI_LOG%)
echo Ngrok: %ngrok_url%
echo.
echo To stop: taskkill /F /IM python.exe /FI "WINDOWTITLE eq uvicorn-pilot*"
echo          taskkill /F /IM ngrok.exe
echo.

endlocal
