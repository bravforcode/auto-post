# Install auto-post daily pipeline as a Windows Task Scheduler job.
#
# Run once as Administrator:
#   powershell -ExecutionPolicy Bypass -File tools\install_daily_task.ps1
#
# What this does:
# - Creates a scheduled task named "auto-post-daily"
# - Runs at 09:00 every day
# - Executes tools\run_daily.cmd
# - Runs as current user (or SYSTEM if -System)
# - Logs to logs\daily_<timestamp>.log

param(
    [string]$Time = "09:00",
    [switch]$System = $false,
    [switch]$Uninstall = $false
)

$TaskName = "auto-post-daily"
$TaskDescription = "auto-post daily pipeline: generate content + enqueue YouTube + health check"
$RootDir = Split-Path -Parent $PSScriptRoot
$ScriptPath = Join-Path $RootDir "tools\run_daily.cmd"
$WorkingDir = $RootDir

if ($Uninstall) {
    Write-Host "Uninstalling task '$TaskName'..."
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Done. (May need admin if it was registered as SYSTEM.)"
    exit 0
}

if (-not (Test-Path $ScriptPath)) {
    Write-Error "run_daily.cmd not found at $ScriptPath"
    exit 1
}

$Action = New-ScheduledTaskAction `
    -Execute "cmd.exe" `
    -Argument "/c `"$ScriptPath`"" `
    -WorkingDirectory $WorkingDir

$Trigger = New-ScheduledTaskTrigger `
    -Daily `
    -At $Time

$Settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -DontStopOnIdleEnd `
    -ExecutionTimeLimit (New-TimeSpan -Hours 1)

if ($System) {
    # Run as SYSTEM (needs admin)
    $Principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
} else {
    $Principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive
}

Write-Host "Creating scheduled task '$TaskName'..."
Write-Host "  Script:    $ScriptPath"
Write-Host "  Schedule:  Daily at $Time"
Write-Host "  Run as:    $($Principal.UserId)"
Write-Host "  Workdir:   $WorkingDir"

try {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Register-ScheduledTask `
        -TaskName $TaskName `
        -Action $Action `
        -Trigger $Trigger `
        -Settings $Settings `
        -Principal $Principal `
        -Description $TaskDescription
    Write-Host "OK: task created. View via: taskschd.msc"
} catch {
    Write-Error "Failed to register task. Try running as Administrator."
    exit 1
}
