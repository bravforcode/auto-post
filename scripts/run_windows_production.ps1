<#
Start the production API under Windows Task Scheduler.

Only secret-file paths are passed on the command line. Secret values are read
at process start and are never embedded in the scheduled-task XML.

This runner starts the API only. It does not start Celery workers, beat, or a
publisher; those processes require a separate operational decision.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$DatabaseUrlFile,
    [Parameter(Mandatory = $true)]
    [string]$JwtSecretFile,
    [Parameter(Mandatory = $true)]
    [string]$CorsOrigins,
    [string]$RedisUrl = "redis://127.0.0.1:6379/0",
    [string]$BrokerUrl = "redis://127.0.0.1:6379/1",
    [string]$ResultBackend = "redis://127.0.0.1:6379/2",
    [ValidateSet("single", "multi")]
    [string]$TenantMode = "single",
    [string]$DefaultTenantId = "",
    [ValidateRange(1, 65535)]
    [int]$Port = 8000,
    [string]$ListenAddress = "127.0.0.1",
    [switch]$ValidateOnly
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$Repo = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Repo "venv\Scripts\python.exe"

$TenantMode = $TenantMode.Trim().ToLowerInvariant()
if ($null -eq $DefaultTenantId) {
    $DefaultTenantId = ""
}
$DefaultTenantId = $DefaultTenantId.Trim()
if ($TenantMode -notin @("single", "multi")) {
    throw "TenantMode must be 'single' or 'multi'"
}
if ($TenantMode -eq "multi" -and [string]::IsNullOrWhiteSpace($DefaultTenantId)) {
    throw "DefaultTenantId is required when TenantMode=multi"
}

function Resolve-RequiredFile {
    param(
        [string]$PathValue,
        [string]$Label
    )

    if ([string]::IsNullOrWhiteSpace($PathValue)) {
        throw "$Label is required"
    }
    $resolved = Resolve-Path -LiteralPath $PathValue -ErrorAction Stop
    if (-not (Test-Path -LiteralPath $resolved.Path -PathType Leaf)) {
        throw "$Label must be a file"
    }
    return $resolved.Path
}

function Assert-ProductionConfiguration {
    $databaseFile = Resolve-RequiredFile $DatabaseUrlFile "DatabaseUrlFile"
    $jwtFile = Resolve-RequiredFile $JwtSecretFile "JwtSecretFile"

    $databaseUrl = [IO.File]::ReadAllText($databaseFile).Trim()
    if ($databaseUrl -notmatch '^(postgres|postgresql)(\+[a-z0-9_-]+)?://') {
        throw "DatabaseUrlFile must contain a PostgreSQL DSN"
    }

    $jwtValue = [IO.File]::ReadAllText($jwtFile)
    $jwtSecrets = @($jwtValue.Split([char[]]@(','), [System.StringSplitOptions]::None))
    if ($jwtSecrets.Count -eq 0 -or ($jwtSecrets | Where-Object { $_.Length -eq 0 })) {
        throw "JwtSecretFile must contain a non-empty secret"
    }
    foreach ($secret in $jwtSecrets) {
        if (
            [Text.Encoding]::UTF8.GetByteCount($secret) -lt 32 -or
            $secret -notmatch '^[!-~]+$'
        ) {
            throw "Every JWT secret must be at least 32 UTF-8 bytes"
        }
    }

    foreach ($redisValue in @($RedisUrl, $BrokerUrl, $ResultBackend)) {
        if ($redisValue -notmatch '^rediss?://') {
            throw "Redis URLs must use redis:// or rediss://"
        }
    }

    $origins = @(
        $CorsOrigins -split ',' |
            ForEach-Object { $_.Trim() } |
            Where-Object { $_ }
    )
    if ($origins.Count -eq 0) {
        throw "CorsOrigins must contain at least one exact HTTPS origin"
    }
    foreach ($origin in $origins) {
        if ($origin -eq '*' -or $origin -notmatch '^https://[^\s,]+$') {
            throw "CorsOrigins must contain exact HTTPS origins; wildcard is not allowed"
        }
    }

    return @{
        DatabaseUrlFile = $databaseFile
        JwtSecretFile = $jwtFile
    }
}

$paths = Assert-ProductionConfiguration
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Python virtual environment missing: $Python"
}

# Direct values must not override the file-backed production secrets. This
# also prevents a developer shell's DATABASE_URL/JWT_SECRET from winning.
$env:DATABASE_URL = $null
$env:JWT_SECRET = $null
$env:DATABASE_URL_FILE = $paths.DatabaseUrlFile
$env:JWT_SECRET_FILE = $paths.JwtSecretFile
$env:ENV = "production"
$env:TENANT_MODE = $TenantMode
$env:DEFAULT_TENANT_ID = $DefaultTenantId
$env:PORT = $Port.ToString()
$env:REDIS_URL = $RedisUrl
$env:CELERY_BROKER_URL = $BrokerUrl
$env:CELERY_RESULT_BACKEND = $ResultBackend
$env:CORS_ORIGINS = $CorsOrigins
$env:PYTHONUNBUFFERED = "1"

# Run the same application guard used by the API and every Celery role before
# validation-only returns, migration runs, or uvicorn can accept work.
Set-Location $Repo
$securityValidation = "from backend.app.auth import validate_security_startup; from backend.app.config import get_settings; validate_security_startup(get_settings())"
& $Python -c $securityValidation
if ($LASTEXITCODE -ne 0) {
    throw "Shared security startup validation failed with exit code $LASTEXITCODE"
}

if ($ValidateOnly) {
    Write-Host "Production configuration valid (secret values not displayed)."
    exit 0
}

Set-Location $Repo
& $Python -m uvicorn backend.main:app --host $ListenAddress --port $Port
exit $LASTEXITCODE
