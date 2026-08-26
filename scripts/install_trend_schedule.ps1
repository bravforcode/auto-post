<#
.SYNOPSIS
    Register/unregister the Windows Scheduled Task "auto-post-trend-scout"
    (daily 07:00 trend snapshot for the auto-post YouTube pipeline).

.DESCRIPTION
    Exact registration command executed by this script (schtasks has no native
    working-directory option, hence the `cmd /c cd /d` wrapper; paths contain
    no spaces so no nested quoting is required):

        schtasks /Create /F /TN "auto-post-trend-scout" /SC DAILY /ST 07:00 /TR "cmd /c cd /d C:\auto-post && C:\auto-post\venv\Scripts\python.exe C:\auto-post\automation\trend_history.py --regions TH"

    Working directory: C:\auto-post (via the cd /d wrapper above; the Python
    script is additionally cwd-independent — all paths derive from __file__,
    and YOUTUBE_* creds load from C:\auto-post\.env).

.USAGE
    .\scripts\install_trend_schedule.ps1              # register (idempotent; /F overwrites)
    .\scripts\install_trend_schedule.ps1 --uninstall  # remove the task
    schtasks /Query /TN "auto-post-trend-scout"       # verify registration
    schtasks /Run /TN "auto-post-trend-scout"         # manual trigger
#>

$ErrorActionPreference = 'Stop'
$taskName = 'auto-post-trend-scout'
$repo = 'C:\auto-post'

# Accept both POSIX '--uninstall' and PowerShell '-uninstall'.
$uninstall = ($args -contains '--uninstall') -or ($args -contains '-uninstall')

if ($uninstall) {
    schtasks /Delete /TN $taskName /F
    exit $LASTEXITCODE
}

$action = "cmd /c cd /d $repo && $repo\venv\Scripts\python.exe $repo\automation\trend_history.py --regions TH"
schtasks /Create /F /TN $taskName /SC DAILY /ST 07:00 /TR $action
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host ""
Write-Host "[ok] registered '$taskName' (daily 07:00)."
Write-Host "Verify : schtasks /Query /TN $taskName"
Write-Host "Trigger: schtasks /Run /TN $taskName"
