# Detach uvicorn from parent shell. Uses Win32 API to detach.
# Save as detach_uvi.ps1, run via Invoke-CimMethod Create, then close.
# We pass the path so the parent powershell does NOT own the process tree.

param([string]$Cmd = "C:\auto-post\start_uvicorn.cmd")

$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = "cmd.exe"
$psi.Arguments = "/c `"$Cmd`""
$psi.WorkingDirectory = "C:\auto-post"
$psi.UseShellExecute = $false
$psi.CreateNoWindow = $true

$p = [System.Diagnostics.Process]::Start($psi)
Write-Host "Started PID=$($p.Id)"

# Wait for backend to be up (or fail after 20s)
for ($i=0; $i -lt 20; $i++) {
    Start-Sleep 1
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:8001/healthz" -UseBasicParsing -TimeoutSec 2
        if ($r.StatusCode -eq 200) { Write-Host "Backend UP after ${i}s"; return }
    } catch {}
}
Write-Host "Backend did not come up in 20s"
