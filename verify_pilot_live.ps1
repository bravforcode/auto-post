# Run this from a Windows shell that you can leave open (start it,
# close, and come back to see results in the log).
#
# Single PowerShell process. Starts uvicorn, waits for it, runs
# verify_pilot.py against the live backend, prints the report, leaves
# the server running. The script does NOT terminate the server at
# the end. To stop: Get-Process python | Where-Object Path -like
# "*venv*" | Stop-Process.

$ErrorActionPreference = "Continue"
$env:Path = "C:\auto-post\venv\Scripts;$env:Path"
$env:DATABASE_URL = "postgresql+asyncpg://auto_post:auto_post@localhost:5433/auto_post"
$env:CELERY_BROKER_URL = "redis://localhost:6380/1"
$env:REDIS_URL = "redis://localhost:6380/0"
$env:JWT_SECRET = "dev-secret-pilot-32chars-long-okay-x"
$env:ENV = "development"

Set-Location C:\auto-post

# Start uvicorn detached
$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = "C:\auto-post\venv\Scripts\python.exe"
$psi.Arguments = "-m uvicorn backend.main:app --host 0.0.0.0 --port 8001"
$psi.UseShellExecute = $false
$psi.CreateNoWindow = $false
$psi.RedirectStandardOutput = $true
$psi.RedirectStandardError = $true
$p = [System.Diagnostics.Process]::Start($psi)
Write-Host "uvicorn PID=$($p.Id)"

# Wait for /healthz
$ok = $false
for ($i=0; $i -lt 30; $i++) {
    Start-Sleep 1
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:8001/healthz" -UseBasicParsing -TimeoutSec 2
        if ($r.StatusCode -eq 200) { $ok = $true; break }
    } catch {}
}
if (-not $ok) {
    Write-Host "Backend did not come up in 30s" -ForegroundColor Red
    $p.Kill()
    exit 1
}
Write-Host "Backend UP after ${i}s" -ForegroundColor Green

# Run verify_pilot.py
Write-Host "`n=== verify_pilot.py ===" -ForegroundColor Cyan
& "C:\auto-post\venv\Scripts\python.exe" "C:\auto-post\scripts\verify_pilot.py"
$rc = $LASTEXITCODE
Write-Host "`nverify_pilot.py exit code: $rc"

# Run the existing pilot tests too
Write-Host "`n=== tests/test_run_daily_pilot.py ===" -ForegroundColor Cyan
& "C:\auto-post\venv\Scripts\python.exe" -m pytest "C:\auto-post\tests\test_run_daily_pilot.py" -v
$rc2 = $LASTEXITCODE
Write-Host "`npilot tests exit code: $rc2"

# Run all tests
Write-Host "`n=== full suite ===" -ForegroundColor Cyan
& "C:\auto-post\venv\Scripts\python.exe" -m pytest -q
$rc3 = $LASTEXITCODE
Write-Host "`nfull suite exit code: $rc3"

Write-Host "`n=== server still running on :8001 ===" -ForegroundColor Yellow
Write-Host "Press Ctrl+C to stop uvicorn"

# Keep this script alive while the user reads the report
try {
    while ($true) {
        Start-Sleep 60
    }
} finally {
    $p.Kill()
}
