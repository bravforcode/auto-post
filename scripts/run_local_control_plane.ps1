<#
Run one local Auto-Post control-plane role with file-backed secrets.

The runtime.env file contains paths and non-secret settings only. Secret
values are loaded into this process just before the selected API/Celery role
starts, so they are not stored in Task Scheduler arguments.
#>
[CmdletBinding()]
param(
    [ValidateSet("api", "celery", "beat", "monitor")]
    [string]$Role = "api",
    [string]$RuntimeDir = ""
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$Repo = Split-Path -Parent $PSScriptRoot
if (-not $RuntimeDir) {
    $RuntimeDir = Join-Path $Repo ".local\runtime"
}
$RuntimeFile = Join-Path $RuntimeDir "runtime.env"
$Python = Join-Path $Repo "venv\Scripts\python.exe"

function Import-RuntimeEnvironment {
    param([string]$PathValue)

    if (-not (Test-Path -LiteralPath $PathValue -PathType Leaf)) {
        throw "Runtime environment file not found: $PathValue"
    }
    foreach ($line in Get-Content -LiteralPath $PathValue) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith("#")) {
            continue
        }
        $parts = $trimmed -split "=", 2
        if ($parts.Count -ne 2 -or $parts[0] -notmatch '^[A-Za-z_][A-Za-z0-9_]*$') {
            throw "Invalid runtime.env line."
        }
        [Environment]::SetEnvironmentVariable($parts[0], $parts[1], "Process")
    }
}

function Read-RequiredSecret {
    param(
        [string]$PathValue,
        [string]$Label,
        [int]$MinimumBytes = 1,
        [switch]$PreserveRaw
    )

    if (-not $PathValue -or -not (Test-Path -LiteralPath $PathValue -PathType Leaf)) {
        throw "$Label file is missing."
    }
    $rawValue = [IO.File]::ReadAllText($PathValue)
    $value = if ($PreserveRaw) { $rawValue } else { $rawValue.Trim() }
    if ([Text.Encoding]::UTF8.GetByteCount($value) -lt $MinimumBytes) {
        throw "$Label is shorter than the required $MinimumBytes UTF-8 bytes."
    }
    return $value
}

Import-RuntimeEnvironment $RuntimeFile
if ($env:TENANT_MODE -notin @("single", "multi")) {
    throw "TENANT_MODE must be explicitly set to single or multi."
}
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Python virtual environment missing: $Python"
}

$databaseUrl = Read-RequiredSecret $env:DATABASE_URL_FILE "DATABASE_URL" 1
$jwtSecret = Read-RequiredSecret $env:JWT_SECRET_FILE "JWT_SECRET" 32 -PreserveRaw
$workerToken = Read-RequiredSecret $env:VIDEO_ANALYSIS_WORKER_TOKEN_FILE "VIDEO_ANALYSIS_WORKER_TOKEN" 32
if ($databaseUrl -notmatch '^(postgres|postgresql)(\+[a-z0-9_-]+)?://') {
    throw "DATABASE_URL must be a PostgreSQL DSN."
}
if (-not $env:CORS_ORIGINS -or $env:CORS_ORIGINS -match '(^|,)\s*\*\s*(,|$)') {
    throw "CORS_ORIGINS must contain exact origins and no wildcard."
}
foreach ($origin in ($env:CORS_ORIGINS -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ })) {
    if ($origin -notmatch '^https://[^\s,]+$') {
        throw "CORS_ORIGINS must contain HTTPS origins only."
    }
}

# Explicit values win over a stale developer .env file. The secret files are
# still the source of truth for persistence and rotation.
$env:DATABASE_URL = $databaseUrl
$env:JWT_SECRET = $jwtSecret
$env:VIDEO_ANALYSIS_WORKER_TOKEN = $workerToken
$env:ENV = "production"
$env:PYTHONUNBUFFERED = "1"

Set-Location $Repo
switch ($Role) {
    "api" {
        & $Python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
    }
    "celery" {
        & $Python -m celery -A backend.app.tasks.celery_app worker --pool=solo --loglevel=info
    }
    "beat" {
        & $Python -m celery -A backend.app.tasks.celery_app beat --loglevel=info
    }
    "monitor" {
        if (-not $env:API_HEALTH_URL) {
            $env:API_HEALTH_URL = "http://127.0.0.1:8000/healthz"
        }
        & $Python scripts/health_monitor.py --interval-seconds 60
    }
}
exit $LASTEXITCODE
