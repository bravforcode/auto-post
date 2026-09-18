<#
Keep the native Redis listener attached to its Task Scheduler action.

The Chocolatey Windows Redis package can spawn a child server and let the
invoked executable return. This local supervisor keeps the scheduled task
alive while the exact runtime-directory Redis process exists, and exits with
failure if that listener disappears so Task Scheduler can restart it.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$RedisExecutable,
    [Parameter(Mandatory = $true)]
    [string]$DataDirectory,
    [Parameter(Mandatory = $true)]
    [string]$LogFile,
    [string]$BindHost = "127.0.0.1",
    [ValidateRange(1, 65535)]
    [int]$Port = 6379
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

if (-not (Test-Path -LiteralPath $RedisExecutable -PathType Leaf)) {
    throw "Redis executable not found."
}
New-Item -ItemType Directory -Path $DataDirectory,(Split-Path -Parent $LogFile) -Force | Out-Null

$arguments = @(
    "--bind", $BindHost,
    "--port", $Port,
    "--protected-mode", "yes",
    "--appendonly", "yes",
    "--dir", $DataDirectory,
    "--logfile", $LogFile
)
$child = Start-Process -FilePath $RedisExecutable -ArgumentList $arguments -WorkingDirectory $DataDirectory -WindowStyle Hidden -PassThru

$listener = @()
for ($attempt = 0; $attempt -lt 20; $attempt++) {
    Start-Sleep -Milliseconds 500
    $listener = @(Get-CimInstance Win32_Process -Filter "Name = 'redis-server.exe'" -ErrorAction SilentlyContinue | Where-Object {
        $_.CommandLine -and $_.CommandLine -like "*$DataDirectory*"
    })
    if ($listener.Count -gt 0) { break }
    $child.Refresh()
    if ($child.HasExited -and $attempt -ge 3) {
        throw "Redis process exited before its runtime listener became visible."
    }
}
if ($listener.Count -eq 0) {
    throw "Redis runtime listener did not become visible."
}

while ($true) {
    Start-Sleep -Seconds 5
    $listener = @(Get-CimInstance Win32_Process -Filter "Name = 'redis-server.exe'" -ErrorAction SilentlyContinue | Where-Object {
        $_.CommandLine -and $_.CommandLine -like "*$DataDirectory*"
    })
    if ($listener.Count -eq 0) {
        exit 1
    }
}
