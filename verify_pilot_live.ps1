# Loopback-only local pilot verification.
#
# The script creates a file-backed ephemeral JWT secret without printing it,
# starts the API on 127.0.0.1, and never exposes a data-bearing database through
# a public tunnel. Keep this process local and disposable.

$ErrorActionPreference = "Continue"
$env:Path = "C:\auto-post\venv\Scripts;$env:Path"
$stateDir = "C:\auto-post\.local\youtube-private-pilot"
$env:DATABASE_URL = "sqlite+aiosqlite:///C:/auto-post/.local/youtube-private-pilot/auto_post.db"
$env:CELERY_BROKER_URL = "memory://"
$env:REDIS_URL = "memory://"
$env:ENV = "development"
$env:TENANT_MODE = "single"
$generatedSecretFile = Join-Path $env:TEMP "auto-post-verify-pilot-jwt-secret.txt"
$bytes = New-Object byte[] 48
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
[IO.File]::WriteAllText(
    $generatedSecretFile,
    ([BitConverter]::ToString($bytes) -replace "-", "").ToLowerInvariant(),
    (New-Object Text.UTF8Encoding($false))
)
$env:JWT_SECRET_FILE = $generatedSecretFile
$env:JWT_SECRET = $null

Set-Location C:\auto-post
& "C:\auto-post\venv\Scripts\python.exe" "C:\auto-post\scripts\local_pilot.py" --state-dir $stateDir init | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Could not initialize isolated local-pilot SQLite state" -ForegroundColor Red
    exit 1
}

# Start uvicorn detached
$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = "C:\auto-post\venv\Scripts\python.exe"
$psi.Arguments = "-m uvicorn backend.main:app --host 127.0.0.1 --port 8001"
$psi.UseShellExecute = $false
$psi.CreateNoWindow = $false
$psi.RedirectStandardOutput = $true
$psi.RedirectStandardError = $true
$p = [System.Diagnostics.Process]::Start($psi)
Write-Host "uvicorn PID=$($p.Id)"

# Wait for /healthz
$ok = $false
for ($i = 0; $i -lt 30; $i++) {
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

Write-Host "`n=== verify_pilot.py (loopback) ===" -ForegroundColor Cyan
& "C:\auto-post\venv\Scripts\python.exe" "C:\auto-post\scripts\verify_pilot.py"
$rc = $LASTEXITCODE
Write-Host "`nverify_pilot.py exit code: $rc"

Write-Host "`n=== tests/test_run_daily_pilot.py ===" -ForegroundColor Cyan
& "C:\auto-post\venv\Scripts\python.exe" -m pytest "C:\auto-post\tests\test_run_daily_pilot.py" -v
$rc2 = $LASTEXITCODE
Write-Host "`npilot tests exit code: $rc2"

Write-Host "`n=== full suite ===" -ForegroundColor Cyan
& "C:\auto-post\venv\Scripts\python.exe" -m pytest -q
$rc3 = $LASTEXITCODE
Write-Host "`nfull suite exit code: $rc3"

Write-Host "`n=== server still running on loopback :8001 ===" -ForegroundColor Yellow
Write-Host "Press Ctrl+C to stop uvicorn"
try {
    while ($true) { Start-Sleep 60 }
} finally {
    $p.Kill()
}
