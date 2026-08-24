# Boot API, probe endpoints, kill — evidence collection
$ErrorActionPreference = "Continue"
$py = ".\venv\Scripts\python.exe"
$out = "C:\auto-post\scripts\uvicorn_out.log"
$err = "C:\auto-post\scripts\uvicorn_err.log"
$p = Start-Process -FilePath $py -ArgumentList "-m","uvicorn","backend.main:app","--port","8123" `
     -WorkingDirectory "C:\auto-post" -RedirectStandardOutput $out -RedirectStandardError $err `
     -PassThru -WindowStyle Hidden
$ok = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 500
    try {
        $h = Invoke-RestMethod "http://127.0.0.1:8123/healthz" -TimeoutSec 2
        $ok = $true; break
    } catch { }
}
if ($ok) {
    Write-Output ("HEALTHZ: " + ($h | ConvertTo-Json -Compress))
    try {
        $stats = Invoke-RestMethod "http://127.0.0.1:8123/api/v1/content/stats" -TimeoutSec 5
        Write-Output ("STATS: " + ($stats | ConvertTo-Json -Compress))
    } catch { Write-Output "STATS: FAILED $_" }
    try {
        $tok = Invoke-RestMethod -Method Post "http://127.0.0.1:8123/api/v1/auth/token" `
            -Body '{"email":"dev@local","role":"approver"}' -ContentType "application/json" -TimeoutSec 5
        Write-Output ("TOKEN role=" + $tok.role + " len=" + $tok.access_token.Length)
        $arts = Invoke-RestMethod "http://127.0.0.1:8123/api/v1/content/articles?status=draft" -TimeoutSec 5
        Write-Output ("ARTICLES draft total=" + $arts.total)
    } catch { Write-Output "TOKEN/ARTICLES: FAILED $_" }
} else {
    Write-Output "SERVER DID NOT COME UP"
}
Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
Write-Output "--- stderr tail ---"
Get-Content $err -Tail 15
