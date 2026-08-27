# Start Auto-Post
Set-Location -LiteralPath "C:\auto-post"

# Cleanup: remove stale runtime artifacts so a fresh start doesn't carry
# old logs/pids/state from previous sessions. Kept tiny (a few hundred KB
# at most) but they confuse git status and waste space in tarballs.
$clean = @(
    "scripts\*.log",
    "scripts\*.pid",
    "scripts\e2e_*.txt"
)
$dbClean = "scripts\_mig_test.db"
$removed = 0
foreach ($pattern in $clean) {
    Get-ChildItem -Path $pattern -ErrorAction SilentlyContinue | ForEach-Object {
        Remove-Item $_.FullName -Force
        $removed++
    }
}
if (Test-Path $dbClean) {
    Remove-Item $dbClean -Force
    $removed++
}
if ($removed -gt 0) {
    Write-Host "Cleaned $removed stale runtime artifact(s)" -ForegroundColor DarkGray
}

if (-not (Test-Path "venv")) { python -m venv venv }
.\venv\Scripts\Activate.ps1

# Skip pip install when venv already has everything requirements.txt declares.
# First run installs; subsequent boots skip 30-90s of redundant work.
$reqHash = (Get-FileHash "requirements.txt" -Algorithm SHA256).Hash
$stampFile = "venv\.requirements.sha256"
$needInstall = $true
if (Test-Path $stampFile) {
    $stampHash = (Get-Content $stampFile -Raw).Trim()
    if ($stampHash -eq $reqHash) {
        $needInstall = $false
    }
}
if ($needInstall) {
    Write-Host "Installing requirements (first run or requirements.txt changed)..." -ForegroundColor Yellow
    pip install -r requirements.txt | Out-Null
    $reqHash | Set-Content -NoNewline $stampFile
} else {
    Write-Host "venv up to date (skipping pip install)" -ForegroundColor DarkGray
}

Write-Host "Try: python automation\content_generator.py" -ForegroundColor Green
Write-Host "     python automation\meta_poster.py --post 'hello'" -ForegroundColor Green
Write-Host "     python automation\clip_poster.py --live" -ForegroundColor Green
