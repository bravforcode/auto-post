<#
Install a local daily maintenance task for the private YouTube pilot.

The task runs backup + retention cleanup only. It never publishes a clip.
Run this script only after verifying "scripts/local_pilot.py maintenance --yes"
interactively. Credentials remain in .local\youtube-private-pilot\pilot.env.

Usage:
  powershell -ExecutionPolicy Bypass -File scripts\install_local_pilot_schedule.ps1
  powershell -ExecutionPolicy Bypass -File scripts\install_local_pilot_schedule.ps1 -Remove
#>
[CmdletBinding()]
param(
    [switch]$Remove,
    [string]$TaskName = "AutoPostLocalPilotMaintenance",
    [datetime]$At = (Get-Date "03:15")
)

$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Repo "venv\Scripts\python.exe"
$Script = Join-Path $Repo "scripts\local_pilot.py"

if ($Remove) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Removed scheduled task: $TaskName"
    exit 0
}

if (-not (Test-Path $Python)) {
    throw "Python virtual environment missing: $Python"
}
if (-not (Test-Path $Script)) {
    throw "Local pilot launcher missing: $Script"
}

$action = New-ScheduledTaskAction -Execute $Python -Argument ('"{0}" maintenance --yes' -f $Script)
$trigger = New-ScheduledTaskTrigger -Daily -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1)
$taskArgs = @{
    TaskName = $TaskName
    Action = $action
    Trigger = $trigger
    Settings = $settings
    Description = "Auto-Post local pilot: SQLite backup and 14-day retention cleanup; no uploads."
    Force = $true
}
Register-ScheduledTask @taskArgs | Out-Null

Write-Host "Installed $TaskName at $($At.ToString('HH:mm')). It only runs maintenance; publishing remains manual."
