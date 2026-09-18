param(
    [string]$JwtSecretFile = ""
)

$stateDir = "C:\auto-post\.local\youtube-private-pilot"
$env:DATABASE_URL = "sqlite+aiosqlite:///C:/auto-post/.local/youtube-private-pilot/auto_post.db"
$env:CELERY_BROKER_URL = "memory://"
$env:REDIS_URL = "memory://"
$env:ENV = "development"
$env:TENANT_MODE = "single"

if (-not $JwtSecretFile) {
    $JwtSecretFile = Join-Path $env:TEMP "auto-post-uvicorn-jwt-secret.txt"
    $bytes = New-Object byte[] 48
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    [IO.File]::WriteAllText(
        $JwtSecretFile,
        ([BitConverter]::ToString($bytes) -replace "-", "").ToLowerInvariant(),
        (New-Object Text.UTF8Encoding($false))
    )
}
$env:JWT_SECRET_FILE = $JwtSecretFile
$env:JWT_SECRET = $null
$env:Path = "C:\auto-post\venv\Scripts;$env:Path"
Set-Location C:\auto-post
& "C:\auto-post\venv\Scripts\python.exe" "C:\auto-post\scripts\local_pilot.py" --state-dir $stateDir init | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Could not initialize isolated local-pilot SQLite state" }
& "C:\auto-post\venv\Scripts\python.exe" -m uvicorn backend.main:app --host 127.0.0.1 --port 8001
