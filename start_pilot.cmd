@echo off
REM start_pilot.cmd - loopback-only local pilot audit.
REM
REM This launcher creates a file-backed ephemeral JWT secret when one is not
REM supplied through JWT_SECRET_FILE. It never prints that secret and never
REM starts a public tunnel for the data-bearing local database.

setlocal EnableExtensions EnableDelayedExpansion
set "REPO=C:\auto-post"
set "PYTHON=%REPO%\venv\Scripts\python.exe"
set "LOG_DIR=%TEMP%"
set "UVI_LOG=%LOG_DIR%\pilot_uvi.log"
set "UVI_ERR=%LOG_DIR%\pilot_uvi.err"
set "REPORT=%LOG_DIR%\pilot_report.txt"

set "LOCAL_STATE=%REPO%\.local\youtube-private-pilot"
set "DATABASE_URL=sqlite+aiosqlite:///C:/auto-post/.local/youtube-private-pilot/auto_post.db"
set "CELERY_BROKER_URL=memory://"
set "REDIS_URL=memory://"
set "ENV=development"
set "TENANT_MODE=single"
"%PYTHON%" "%REPO%\scripts\local_pilot.py" --state-dir "%LOCAL_STATE%" init >nul 2>&1
if errorlevel 1 (
  echo [FAIL] Could not initialize isolated local-pilot SQLite state.
  exit /b 1
)
if not defined JWT_SECRET_FILE (
  set "JWT_SECRET_FILE=%TEMP%\auto-post-pilot-jwt-secret.txt"
  "%PYTHON%" -c "import secrets; open(r'!JWT_SECRET_FILE!','wb').write(secrets.token_hex(48).encode('ascii'))"
  if errorlevel 1 (
    echo [FAIL] Could not create the file-backed JWT secret.
    exit /b 1
  )
)
set "JWT_SECRET="

echo === start_pilot.cmd === > "%REPORT%"
echo Started: %date% %time% >> "%REPORT%"
echo. >> "%REPORT%"

echo [1/4] Checking loopback :8001 is available
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$listeners = @(Get-NetTCPConnection -State Listen -LocalPort 8001 -ErrorAction SilentlyContinue | Where-Object { $_.LocalAddress -in @('127.0.0.1','::1') }); if ($listeners.Count -gt 0) { Write-Error 'loopback port 8001 is already in use; stop the verified local listener and retry'; exit 2 }"
if errorlevel 1 (
  echo [FAIL] Refusing to terminate an unverified process on port 8001.
  exit /b 1
)

echo [2/4] Starting uvicorn on 127.0.0.1:8001
start "uvicorn-pilot" /MIN cmd /c "set DATABASE_URL=%DATABASE_URL%&& set CELERY_BROKER_URL=%CELERY_BROKER_URL%&& set REDIS_URL=%REDIS_URL%&& set JWT_SECRET_FILE=%JWT_SECRET_FILE%&& set JWT_SECRET=&& set ENV=development&& set TENANT_MODE=single&& %PYTHON% -m uvicorn backend.main:app --host 127.0.0.1 --port 8001 > %UVI_LOG% 2> %UVI_ERR%"

echo [3/4] Waiting for backend healthz (max 30s)
set "ok=0"
for /l %%i in (1,1,30) do (
  curl -s -m 2 -o nul http://127.0.0.1:8001/healthz >nul 2>&1
  if !errorlevel! equ 0 (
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
echo.
echo [4/4] Running scripts/verify_pilot.py against 127.0.0.1:8001
echo --- against 127.0.0.1:8001 --- >> "%REPORT%"
%PYTHON% "%REPO%\scripts\verify_pilot.py" >> "%REPORT%" 2>&1
set "rc1=%errorlevel%"
echo verify_pilot.py (localhost) exit=%rc1%
echo.
echo === Summary ===
echo Report: %REPORT%
type "%REPORT%"
echo.
echo Backend still running on loopback :8001 (logs: %UVI_LOG%)
echo To stop: close the verified uvicorn-pilot window or terminate only its verified local PID.
echo.

endlocal & exit /b %rc1%
