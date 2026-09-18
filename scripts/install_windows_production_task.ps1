<#
Install the production API as a restartable Windows Scheduled Task.

The installer runs `python -m alembic upgrade head` before registering the
task unless -SkipMigration is supplied. It validates PostgreSQL, Redis, exact
HTTPS CORS origins, and every comma-separated JWT rotation secret (>=32 UTF-8
bytes). Secret contents never become task arguments.

Examples:
  .\scripts\install_windows_production_task.ps1 `
    -DatabaseUrlFile C:\auto-post\secrets\database_url.txt `
    -JwtSecretFile C:\auto-post\secrets\jwt_secret.txt `
    -CorsOrigins https://pilot.example.com `
    -RunAsSystem

  .\scripts\install_windows_production_task.ps1 -Remove
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [switch]$Remove,
    [string]$TaskName = "AutoPostProductionApi",
    [string]$DatabaseUrlFile,
    [string]$JwtSecretFile,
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
    [switch]$RunAsSystem,
    [switch]$SkipMigration,
    [switch]$ValidateOnly
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$Repo = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Repo "venv\Scripts\python.exe"
$Runner = Join-Path $Repo "scripts\run_windows_production.ps1"
$PowerShell = (Get-Command powershell.exe -ErrorAction Stop).Source

if ($Remove) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Removed scheduled task: $TaskName"
    exit 0
}

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Python virtual environment missing: $Python"
}
if (-not (Test-Path -LiteralPath $Runner -PathType Leaf)) {
    throw "Production runner missing: $Runner"
}

# Let the same validator used by the scheduled process inspect the inputs.
$validationArgs = @(
    "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
    $Runner, "-DatabaseUrlFile", $DatabaseUrlFile, "-JwtSecretFile", $JwtSecretFile,
    "-CorsOrigins", $CorsOrigins, "-RedisUrl", $RedisUrl, "-BrokerUrl", $BrokerUrl,
    "-ResultBackend", $ResultBackend, "-TenantMode", $TenantMode,
    "-DefaultTenantId", $DefaultTenantId, "-Port", $Port, "-ListenAddress", $ListenAddress,
    "-ValidateOnly"
)
& $PowerShell @validationArgs
if ($LASTEXITCODE -ne 0) {
    throw "Production runner validation failed with exit code $LASTEXITCODE"
}
if ($ValidateOnly) {
    exit 0
}

$resolvedDatabaseFile = (Resolve-Path -LiteralPath $DatabaseUrlFile).Path
$resolvedJwtFile = (Resolve-Path -LiteralPath $JwtSecretFile).Path

# Set only file paths and non-secret runtime values for the one-shot migration.
# Clear direct secrets so a developer shell or .env cannot override *_FILE.
$env:DATABASE_URL = $null
$env:JWT_SECRET = $null
$env:DATABASE_URL_FILE = $resolvedDatabaseFile
$env:JWT_SECRET_FILE = $resolvedJwtFile
$env:ENV = "production"
$env:REDIS_URL = $RedisUrl
$env:CELERY_BROKER_URL = $BrokerUrl
$env:CELERY_RESULT_BACKEND = $ResultBackend
$env:CORS_ORIGINS = $CorsOrigins
$env:TENANT_MODE = $TenantMode
$env:DEFAULT_TENANT_ID = $DefaultTenantId
$env:PYTHONUNBUFFERED = "1"

if (-not $SkipMigration) {
    Write-Host "Running Alembic upgrade head..."
    Set-Location $Repo
    & $Python -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) {
        throw "Alembic upgrade head failed with exit code $LASTEXITCODE; task was not registered"
    }
}

function Quote-TaskArgument {
    param([string]$Value)
    return '"' + ($Value -replace '"', '\\"') + '"'
}

$runnerArguments = @(
    "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
    (Quote-TaskArgument $Runner),
    "-DatabaseUrlFile", (Quote-TaskArgument $resolvedDatabaseFile),
    "-JwtSecretFile", (Quote-TaskArgument $resolvedJwtFile),
    "-CorsOrigins", (Quote-TaskArgument $CorsOrigins),
    "-RedisUrl", (Quote-TaskArgument $RedisUrl),
    "-BrokerUrl", (Quote-TaskArgument $BrokerUrl),
    "-ResultBackend", (Quote-TaskArgument $ResultBackend),
    "-TenantMode", (Quote-TaskArgument $TenantMode),
    "-DefaultTenantId", (Quote-TaskArgument $DefaultTenantId),
    "-Port", $Port,
    "-ListenAddress", (Quote-TaskArgument $ListenAddress)
) -join " "

$action = New-ScheduledTaskAction `
    -Execute $PowerShell `
    -Argument $runnerArguments `
    -WorkingDirectory $Repo
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit (New-TimeSpan -Days 3650)

if ($RunAsSystem) {
    $principal = New-ScheduledTaskPrincipal `
        -UserId "SYSTEM" `
        -LogonType ServiceAccount `
        -RunLevel Highest
} else {
    $principal = New-ScheduledTaskPrincipal `
        -UserId $env:USERNAME `
        -LogonType Interactive `
        -RunLevel Highest
}

$task = New-ScheduledTask `
    -Action $action `
    -Trigger $trigger `
    -Principal $principal `
    -Settings $settings `
    -Description "Auto-Post production API; Alembic-managed schema; no publisher process"

if ($PSCmdlet.ShouldProcess($TaskName, "Register production API scheduled task")) {
    Register-ScheduledTask -TaskName $TaskName -InputObject $task -Force | Out-Null
    Write-Host "Installed scheduled task: $TaskName"
    Write-Host "Trigger: AtStartup; restart policy: 3 attempts / 1 minute"
    Write-Host "Listen: $ListenAddress`:$Port"
    if ($RunAsSystem) {
        Write-Host "RunAs: SYSTEM (ensure secret files grant SYSTEM read access)"
    } else {
        Write-Host "RunAs: $env:USERNAME (requires an interactive logon)"
    }
}
