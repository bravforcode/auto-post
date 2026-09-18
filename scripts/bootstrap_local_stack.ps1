<#
Idempotent local runtime bootstrap for Auto-Post.

The preferred deployment is Docker Compose. When Docker Desktop is not
healthy, this script falls back to the installed PostgreSQL Windows service
and the local Redis binary. It creates only Git-ignored .local state, runs the
Alembic head migration, seeds the health-check placeholder, registers
restartable current-user tasks, and starts API/Celery/beat/monitor plus the
separate Social Video Reader worker.

No secret value is printed or placed in a scheduled-task argument.
#>
[CmdletBinding()]
param(
    [string]$Repo = "",
    [ValidateRange(1, 65535)]
    [int]$PostgresPort = 5434,
    [ValidateRange(1, 65535)]
    [int]$RedisPort = 6379,
    [ValidateRange(1, 65535)]
    [int]$ApiPort = 8000,
    [ValidateRange(1, 65535)]
    [int]$AnalysisWorkerPort = 8765,
    [switch]$PlanOnly,
    [switch]$SkipTaskRegistration,
    [switch]$ProviderProbe,
    [switch]$ConfirmLiveProvider,
    [switch]$SkipProviderProbe
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$scriptPath = $MyInvocation.MyCommand.Path
if (-not $Repo) {
    $Repo = Split-Path -Parent (Split-Path -Parent $scriptPath)
}
$Repo = [IO.Path]::GetFullPath($Repo)
$RuntimeDir = Join-Path $Repo ".local\runtime"
$SecretDir = Join-Path $RuntimeDir "secrets"
$LogDir = Join-Path $RuntimeDir "logs"
$ControlPlaneRunner = Join-Path $Repo "scripts\run_local_control_plane.ps1"
$RedisRunner = Join-Path $Repo "scripts\run_local_redis.ps1"
$Python = Join-Path $Repo "venv\Scripts\python.exe"
$Psql = "C:\Program Files\PostgreSQL\18\bin\psql.exe"
$Createdb = "C:\Program Files\PostgreSQL\18\bin\createdb.exe"
$PgIsReady = "C:\Program Files\PostgreSQL\18\bin\pg_isready.exe"
$RedisBinary = "C:\ProgramData\chocolatey\lib\redis\tools\redis-server.exe"
$RedisServer = if (Test-Path -LiteralPath $RedisBinary -PathType Leaf) {
    $RedisBinary
} else {
    (Get-Command redis-server.exe -ErrorAction SilentlyContinue).Source
}
$RedisCli = (Get-Command redis-cli.exe -ErrorAction SilentlyContinue).Source
$Encoding = New-Object Text.UTF8Encoding($false)

function Write-TextFile {
    param([string]$PathValue, [string]$Value)
    $parent = Split-Path -Parent $PathValue
    New-Item -ItemType Directory -Path $parent -Force | Out-Null
    [IO.File]::WriteAllText($PathValue, $Value, $Encoding)
}

function New-RandomHex {
    param([int]$ByteCount = 48)
    $bytes = New-Object byte[] $ByteCount
    [Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
    return ([BitConverter]::ToString($bytes) -replace "-", "").ToLowerInvariant()
}

function Ensure-SecretFile {
    param(
        [string]$PathValue,
        [int]$MinimumBytes = 64,
        [switch]$PreserveRaw
    )
    if (Test-Path -LiteralPath $PathValue -PathType Leaf) {
        $rawValue = [IO.File]::ReadAllText($PathValue)
        $existing = if ($PreserveRaw) { $rawValue } else { $rawValue.Trim() }
        if ([Text.Encoding]::UTF8.GetByteCount($existing) -ge $MinimumBytes) {
            return $existing
        }
    }
    $value = New-RandomHex -ByteCount ([math]::Ceiling($MinimumBytes / 2))
    Write-TextFile $PathValue $value
    return $value
}

function Test-TcpPort {
    param([string]$Address, [int]$PortValue)
    $client = New-Object Net.Sockets.TcpClient
    try {
        $pending = $client.BeginConnect($Address, $PortValue, $null, $null)
        if (-not $pending.AsyncWaitHandle.WaitOne(1000)) {
            return $false
        }
        $client.EndConnect($pending)
        return $true
    } catch {
        return $false
    } finally {
        $client.Dispose()
    }
}

function Invoke-ExternalChecked {
    param(
        [string]$FilePath,
        [string[]]$Arguments,
        [string]$FailureLabel
    )
    & $FilePath @Arguments | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "$FailureLabel failed with exit code $LASTEXITCODE"
    }
}

function Import-RuntimeEnvironment {
    param([string]$PathValue)
    foreach ($line in Get-Content -LiteralPath $PathValue) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith("#")) { continue }
        $parts = $trimmed -split "=", 2
        [Environment]::SetEnvironmentVariable($parts[0], $parts[1], "Process")
    }
}

function Get-DescendantProcessIds {
    param(
        [int[]]$RootIds,
        [object[]]$Snapshot
    )

    $seen = New-Object 'System.Collections.Generic.HashSet[int]'
    $queue = New-Object 'System.Collections.Generic.Queue[int]'
    foreach ($rootId in $RootIds) {
        if ($seen.Add($rootId)) {
            $queue.Enqueue($rootId)
        }
    }
    $ordered = New-Object 'System.Collections.Generic.List[int]'
    while ($queue.Count -gt 0) {
        $parentId = $queue.Dequeue()
        foreach ($process in $Snapshot) {
            if ([int]$process.ParentProcessId -eq $parentId -and $seen.Add([int]$process.ProcessId)) {
                $ordered.Add([int]$process.ProcessId)
                $queue.Enqueue([int]$process.ProcessId)
            }
        }
    }
    return @($ordered)
}

function Stop-LocalRole {
    param([string]$RoleName)

    # Task Scheduler stops the launcher, but Windows does not reliably
    # terminate the venv shim and its real Python child. Match only this
    # repository's exact role command and walk the full process tree so a
    # repeated bootstrap cannot accumulate duplicate API/worker processes.
    $snapshot = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)
    $launcherRoots = @($snapshot | Where-Object {
        $_.CommandLine -and
        $_.CommandLine -like '*run_local_control_plane.ps1*' -and
        $_.CommandLine -like "*-Role $RoleName*"
    })
    $venvPattern = switch ($RoleName) {
        "api" { '*C:\auto-post\venv\Scripts\python.exe* -m uvicorn backend.main:app*' }
        "celery" { '*C:\auto-post\venv\Scripts\python.exe* -m celery -A backend.app.tasks.celery_app worker*' }
        "beat" { '*C:\auto-post\venv\Scripts\python.exe* -m celery -A backend.app.tasks.celery_app beat*' }
        "monitor" { '*C:\auto-post\venv\Scripts\python.exe* scripts/health_monitor.py*' }
        default { '' }
    }
    $venvRoots = @($snapshot | Where-Object {
        $venvPattern -and $_.CommandLine -and $_.CommandLine -like $venvPattern
    })
    $roots = @($launcherRoots + $venvRoots)
    $rootIds = @($roots | ForEach-Object { [int]$_.ProcessId })
    if ($rootIds.Count -eq 0) { return }
    $descendantIds = Get-DescendantProcessIds -RootIds $rootIds -Snapshot $snapshot
    $targetIds = @($rootIds + $descendantIds | Sort-Object -Unique)
    foreach ($processId in ($targetIds | Sort-Object -Descending)) {
        Stop-Process -Id $processId -ErrorAction SilentlyContinue
    }
    Start-Sleep -Milliseconds 500
}

function Stop-AnalysisWorker {
    Stop-ScheduledTask -TaskName "SocialVideoReaderAnalysisWorker" -ErrorAction SilentlyContinue
    for ($attempt = 0; $attempt -lt 10; $attempt++) {
        $running = @(Get-CimInstance Win32_Process -Filter "Name = 'node.exe'" -ErrorAction SilentlyContinue | Where-Object {
            $_.CommandLine -and $_.CommandLine -like '*social-video-reader*analysis_worker.mjs*'
        })
        if ($running.Count -eq 0) { return }
        Start-Sleep -Seconds 1
    }
    $remaining = @(Get-CimInstance Win32_Process -Filter "Name = 'node.exe'" -ErrorAction SilentlyContinue | Where-Object {
        $_.CommandLine -and $_.CommandLine -like '*social-video-reader*analysis_worker.mjs*'
    })
    foreach ($process in $remaining) {
        Stop-Process -Id $process.ProcessId -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 1
}

function Stop-LocalRedis {
    param([string]$DirectoryPath)

    Stop-ScheduledTask -TaskName "AutoPostLocalRedis" -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 500
    $snapshot = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)
    $roots = @($snapshot | Where-Object {
        $_.CommandLine -and (
            ($_.Name -eq 'redis-server.exe' -and $_.CommandLine -like "*$DirectoryPath*") -or
            ($_.CommandLine -like "*run_local_redis.ps1*" -and $_.CommandLine -like "*$DirectoryPath*")
        )
    })
    $rootIds = @($roots | ForEach-Object { [int]$_.ProcessId })
    if ($rootIds.Count -eq 0) { return }
    $descendantIds = Get-DescendantProcessIds -RootIds $rootIds -Snapshot $snapshot
    $targetIds = @($rootIds + $descendantIds | Sort-Object -Unique)
    foreach ($processId in ($targetIds | Sort-Object -Descending)) {
        Stop-Process -Id $processId -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 1
}

function Register-LocalTask {
    param(
        [string]$TaskName,
        [string]$Executable,
        [string]$Arguments,
        [string]$WorkingDirectory
    )
    $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
    $action = New-ScheduledTaskAction -Execute $Executable -Argument $Arguments -WorkingDirectory $WorkingDirectory
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit (New-TimeSpan -Days 3650) -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
}

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Python virtual environment missing: $Python"
}
if (-not (Test-Path -LiteralPath $ControlPlaneRunner -PathType Leaf)) {
    throw "Control-plane runner missing: $ControlPlaneRunner"
}
if (-not (Test-Path -LiteralPath $RedisRunner -PathType Leaf)) {
    throw "Redis supervisor missing: $RedisRunner"
}
if (-not (Test-Path -LiteralPath $Psql -PathType Leaf) -or -not (Test-Path -LiteralPath $PgIsReady -PathType Leaf)) {
    throw "PostgreSQL 18 client tools are required for local bootstrap."
}
if (-not $RedisServer -or -not $RedisCli) {
    throw "redis-server.exe and redis-cli.exe are required for local bootstrap."
}

Write-Host "Auto-Post local bootstrap: $Repo"
$dockerVersion = $null
try {
    $dockerOutput = @(docker version --format '{{.Server.Version}}' 2>&1)
    if ($LASTEXITCODE -eq 0) {
        $dockerVersion = ($dockerOutput | Out-String).Trim()
    }
} catch {
    $dockerVersion = $null
}
if ($dockerVersion) {
    Write-Host "Docker Engine detected ($dockerVersion); native PostgreSQL/Redis fallback remains selected for deterministic local ports."
} else {
    Write-Host "Docker Engine unavailable; using PostgreSQL Windows service + Redis binary."
}

New-Item -ItemType Directory -Path $RuntimeDir,$SecretDir,$LogDir,(Join-Path $RuntimeDir "redis") -Force | Out-Null
$databasePasswordPath = Join-Path $SecretDir "database_password.txt"
$databaseUrlPath = Join-Path $SecretDir "database_url.txt"
$jwtPath = Join-Path $SecretDir "jwt_secret.txt"
$workerTokenPath = Join-Path $SecretDir "video_analysis_worker_token.txt"

$databasePassword = Ensure-SecretFile $databasePasswordPath 64
$databaseUrl = "postgresql+asyncpg://auto_post:$databasePassword@127.0.0.1:$PostgresPort/auto_post"
Write-TextFile $databaseUrlPath $databaseUrl
[void](Ensure-SecretFile $jwtPath 64 -PreserveRaw)
[void](Ensure-SecretFile $workerTokenPath 64)

$runtimeEnvPath = Join-Path $RuntimeDir "runtime.env"
$runtimeEnv = @(
    "ENV=production",
    "TENANT_MODE=single",
    "DATABASE_URL_FILE=$($databaseUrlPath.Replace('\', '/'))",
    "JWT_SECRET_FILE=$($jwtPath.Replace('\', '/'))",
    "VIDEO_ANALYSIS_WORKER_TOKEN_FILE=$($workerTokenPath.Replace('\', '/'))",
    "VIDEO_ANALYSIS_WORKER_URL=http://127.0.0.1:$AnalysisWorkerPort",
    "REDIS_URL=redis://127.0.0.1:$RedisPort/0",
    "CELERY_BROKER_URL=redis://127.0.0.1:$RedisPort/1",
    "CELERY_RESULT_BACKEND=redis://127.0.0.1:$RedisPort/2",
    "CORS_ORIGINS=https://localhost",
    "DASHBOARD_URL=https://localhost",
    "AUTO_POST_BASE_URL=http://127.0.0.1:$ApiPort",
    "API_HEALTH_URL=http://127.0.0.1:$ApiPort/healthz",
    "VIDEO_ANALYSIS_TIMEOUT_SEC=900",
    "VIDEO_ANALYSIS_CLEANUP_ALERT_HOURS=2",
    "HEALTH_MONITOR_INTERVAL_SECONDS=60",
    "AI_DAILY_CAP_USD=5"
) -join [Environment]::NewLine
Write-TextFile $runtimeEnvPath ($runtimeEnv + [Environment]::NewLine)

if ($PlanOnly) {
    Write-Host "Plan only: runtime files would be created under .local/runtime; no services or tasks changed."
    exit 0
}

$postgresService = Get-Service -Name "postgresql-x64-18" -ErrorAction SilentlyContinue
if (-not $postgresService) { throw "PostgreSQL service postgresql-x64-18 was not found." }
if ($postgresService.Status -ne "Running") {
    Start-Service -Name "postgresql-x64-18"
}
& $PgIsReady -h 127.0.0.1 -p $PostgresPort | Out-Null
if ($LASTEXITCODE -ne 0) { throw "PostgreSQL is not accepting connections on port $PostgresPort." }

# PostgreSQL 18 was installed locally with the standard local admin password.
# An operator-supplied AUTPOST_LOCAL_PG_ADMIN_PASSWORD overrides it without
# ever being persisted by this script.
$adminPassword = if ($env:AUTPOST_LOCAL_PG_ADMIN_PASSWORD) { $env:AUTPOST_LOCAL_PG_ADMIN_PASSWORD } else { "postgres" }
$env:PGPASSWORD = $adminPassword
$roleSql = 'DO $do$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = ''auto_post'') THEN CREATE ROLE auto_post LOGIN; END IF; ALTER ROLE auto_post WITH LOGIN PASSWORD ''{0}''; END $do$;' -f $databasePassword
Invoke-ExternalChecked $Psql @("-h", "127.0.0.1", "-p", $PostgresPort, "-U", "postgres", "-d", "postgres", "-w", "-v", "ON_ERROR_STOP=1", "-c", $roleSql) "PostgreSQL role provisioning"
$dbExists = ((& $Psql -h 127.0.0.1 -p $PostgresPort -U postgres -d postgres -w -At -c "SELECT 1 FROM pg_database WHERE datname='auto_post';" 2>$null) | Out-String).Trim()
if ($dbExists -ne "1") {
    Invoke-ExternalChecked $Createdb @("-h", "127.0.0.1", "-p", $PostgresPort, "-U", "postgres", "-w", "-O", "auto_post", "auto_post") "PostgreSQL database creation"
}
Invoke-ExternalChecked $Psql @("-h", "127.0.0.1", "-p", $PostgresPort, "-U", "postgres", "-d", "auto_post", "-w", "-v", "ON_ERROR_STOP=1", "-c", "CREATE EXTENSION IF NOT EXISTS vector;") "pgvector extension setup"
$env:PGPASSWORD = $databasePassword
Import-RuntimeEnvironment $runtimeEnvPath
$env:DATABASE_URL = $databaseUrl
# Keep JWT_SECRET unset so Settings consumes JWT_SECRET_FILE byte-for-byte.
# Newlines/whitespace are intentionally left for the application validator to
# reject rather than being normalized into a usable secret.
$env:JWT_SECRET = $null
$env:VIDEO_ANALYSIS_WORKER_TOKEN = [IO.File]::ReadAllText($workerTokenPath).Trim()
Invoke-ExternalChecked $Python @("-m", "alembic", "upgrade", "head") "Alembic upgrade head"

$placeholderSql = @"
DO `$do$
BEGIN
    IF EXISTS (SELECT 1 FROM affiliate_programs WHERE slug = 'test-slug') THEN
        UPDATE affiliate_programs SET status = 'active' WHERE slug = 'test-slug';
    ELSE
        INSERT INTO affiliate_programs
            (id, slug, name, network, base_url, site, status, clicks_30d, conversions_30d, revenue_30d)
        VALUES
            ('local-health-placeholder', 'test-slug', 'Local health placeholder', 'local', 'https://example.invalid/test-slug', 'site_a', 'active', 0, 0, 0);
    END IF;
END `$do$;
"@
Invoke-ExternalChecked $Psql @("-h", "127.0.0.1", "-p", $PostgresPort, "-U", "auto_post", "-d", "auto_post", "-w", "-v", "ON_ERROR_STOP=1", "-c", $placeholderSql) "Health placeholder seed"
$env:PGPASSWORD = $null

$redisDir = Join-Path $RuntimeDir "redis"
$redisLog = Join-Path $LogDir "redis.log"
$redisWasReady = Test-TcpPort "127.0.0.1" $RedisPort
if (-not $redisWasReady) {
    Start-Process -FilePath $RedisServer -ArgumentList @("--bind", "127.0.0.1", "--port", $RedisPort, "--protected-mode", "yes", "--appendonly", "yes", "--dir", $redisDir, "--logfile", $redisLog) -WorkingDirectory $redisDir -WindowStyle Hidden | Out-Null
}
$redisReady = $false
for ($attempt = 0; $attempt -lt 15; $attempt++) {
    Start-Sleep -Seconds 1
    $pingExit = 1
    $ping = @()
    try {
        $ping = @(& $RedisCli -h 127.0.0.1 -p $RedisPort ping 2>&1)
        $pingExit = $LASTEXITCODE
    } catch { }
    if ($pingExit -eq 0 -and ($ping | Out-String).Trim() -eq "PONG") { $redisReady = $true; break }
}
if (-not $redisReady) { throw "Redis did not become ready on port $RedisPort." }

$workerInstaller = "C:\Users\menum\plugins\social-video-reader\scripts\install_analysis_worker_task.ps1"
if (-not $SkipTaskRegistration) {
    Stop-AnalysisWorker
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $workerInstaller -PluginRoot "C:\Users\menum\plugins\social-video-reader" -Port $AnalysisWorkerPort -BindHost "127.0.0.1" -WorkerTokenFile $workerTokenPath -Register -Start
    if ($LASTEXITCODE -ne 0) { throw "Social Video Reader worker task registration failed." }
}

$roles = @("api", "celery", "beat", "monitor")
foreach ($taskName in @("AutoPostLocalApi", "AutoPostLocalCelery", "AutoPostLocalBeat", "AutoPostLocalMonitor")) {
    Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
}
foreach ($role in $roles) { Stop-LocalRole $role }
if (-not $SkipTaskRegistration) {
    # Make the registered Redis task the owner of the listener. This keeps a
    # repeated bootstrap deterministic and makes the next logon self-starting.
    Stop-LocalRedis -DirectoryPath $redisDir
    $powershell = (Get-Command powershell.exe).Source
    $roleTasks = @{
        "api" = "AutoPostLocalApi"
        "celery" = "AutoPostLocalCelery"
        "beat" = "AutoPostLocalBeat"
        "monitor" = "AutoPostLocalMonitor"
    }
    foreach ($role in $roles) {
        $args = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$ControlPlaneRunner`" -Role $role -RuntimeDir `"$RuntimeDir`""
        Register-LocalTask $roleTasks[$role] $powershell $args $Repo
    }
    $redisArgs = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$RedisRunner`" -RedisExecutable `"$RedisServer`" -BindHost 127.0.0.1 -Port $RedisPort -DataDirectory `"$redisDir`" -LogFile `"$redisLog`""
    Register-LocalTask "AutoPostLocalRedis" $powershell $redisArgs $redisDir
    Start-ScheduledTask -TaskName "AutoPostLocalRedis"
    $redisTaskReady = $false
    for ($attempt = 0; $attempt -lt 15; $attempt++) {
        Start-Sleep -Seconds 1
        $pingExit = 1
        $ping = @()
        try {
            $ping = @(& $RedisCli -h 127.0.0.1 -p $RedisPort ping 2>&1)
            $pingExit = $LASTEXITCODE
        } catch { }
        if ($pingExit -eq 0 -and ($ping | Out-String).Trim() -eq "PONG") {
            $redisTaskReady = $true
            break
        }
    }
    if (-not $redisTaskReady) { throw "Redis Task Scheduler service did not become ready on port $RedisPort." }
    $tasksToStart = @("AutoPostLocalApi", "AutoPostLocalCelery", "AutoPostLocalBeat", "AutoPostLocalMonitor")
    foreach ($taskName in $tasksToStart) {
        Start-ScheduledTask -TaskName $taskName
    }
} else {
    $powershell = (Get-Command powershell.exe).Source
    foreach ($role in $roles) {
        Start-Process -FilePath $powershell -ArgumentList @("-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", $ControlPlaneRunner, "-Role", $role, "-RuntimeDir", $RuntimeDir) -WorkingDirectory $Repo -RedirectStandardOutput (Join-Path $LogDir "$role.stdout.log") -RedirectStandardError (Join-Path $LogDir "$role.stderr.log") -WindowStyle Hidden | Out-Null
    }
}

$apiReady = $false
for ($attempt = 0; $attempt -lt 90; $attempt++) {
    Start-Sleep -Seconds 1
    try {
        $health = Invoke-RestMethod -Uri "http://127.0.0.1:$ApiPort/healthz" -TimeoutSec 2
        if ($health.ok -eq $true) { $apiReady = $true; break }
    } catch { }
}
if (-not $apiReady) { throw "API did not become healthy on port $ApiPort." }

$workerReady = $false
for ($attempt = 0; $attempt -lt 15; $attempt++) {
    Start-Sleep -Seconds 1
    try {
        $workerHealth = Invoke-RestMethod -Uri "http://127.0.0.1:$AnalysisWorkerPort/healthz" -Headers @{ "x-worker-token" = [IO.File]::ReadAllText($workerTokenPath).Trim() } -TimeoutSec 2
        if ($workerHealth.ok -eq $true) { $workerReady = $true; break }
    } catch { }
}
if (-not $workerReady) { throw "Social Video Reader worker did not become healthy." }

if ($ProviderProbe) {
    if (-not $SkipProviderProbe) {
        $probeBody = @{
            provider = "auto"
            confirm_live = [bool]$ConfirmLiveProvider
            include_media = $false
        } | ConvertTo-Json -Compress
        $probe = Invoke-RestMethod -Uri "http://127.0.0.1:$AnalysisWorkerPort/v1/probe" -Method Post -Headers @{ "x-worker-token" = [IO.File]::ReadAllText($workerTokenPath).Trim() } -ContentType "application/json" -Body $probeBody -TimeoutSec 60
        Write-Host ("Provider probe: " + ($probe | ConvertTo-Json -Compress))
    }
}

$healthEnv = @{
    DATABASE_URL_FILE = (Join-Path $SecretDir "database_url.txt")
    JWT_SECRET_FILE = $jwtPath
    VIDEO_ANALYSIS_WORKER_TOKEN_FILE = $workerTokenPath
    DATABASE_URL = $databaseUrl
    ENV = "production"
    TENANT_MODE = "single"
    REDIS_URL = "redis://127.0.0.1:$RedisPort/0"
    CELERY_BROKER_URL = "redis://127.0.0.1:$RedisPort/1"
    CELERY_RESULT_BACKEND = "redis://127.0.0.1:$RedisPort/2"
    CORS_ORIGINS = "https://localhost"
    AUTO_POST_BASE_URL = "http://127.0.0.1:$ApiPort"
}
foreach ($key in $healthEnv.Keys) { [Environment]::SetEnvironmentVariable($key, $healthEnv[$key], "Process") }
& $Python "automation/health_check.py"
if ($LASTEXITCODE -ne 0) { throw "automation/health_check.py failed." }
Write-Host "LOCAL_STACK_READY=1"
