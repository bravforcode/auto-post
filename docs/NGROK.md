# Public tunnels are refused for the local control plane

Do not expose this application through ngrok or another public tunnel when it
uses a data-bearing PostgreSQL/Redis instance. A public URL turns a developer
database into an internet-facing service and is outside the Auto-Post security
contract. The project launchers therefore bind the API to `127.0.0.1` and do
not start a tunnel.

## Safe local workflow

Use a disposable local database and keep the API on loopback:

```powershell
$env:ENV = "development"
$env:TENANT_MODE = "single"
$env:DATABASE_URL = "sqlite+aiosqlite:///./.local/disposable-api.db"
$env:JWT_SECRET_FILE = "$env:TEMP\auto-post-local-jwt-secret.txt"
$bytes = New-Object byte[] 48
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
[IO.File]::WriteAllText(
    $env:JWT_SECRET_FILE,
    ([BitConverter]::ToString($bytes) -replace "-", "").ToLowerInvariant(),
    (New-Object Text.UTF8Encoding($false))
)
$env:JWT_SECRET = $null
.\venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8001
```

The generated file contains raw secret bytes with no trailing newline. Do not
print it, check it into source control, or place it in a scheduled-task
argument. The startup validator requires a non-empty secret to contain at least
32 UTF-8 bytes and only safe printable ASCII; whitespace, controls, separators,
and ambiguous material are rejected.

For an integration test that needs a browser on another machine, use an
isolated disposable environment with an authenticated, access-controlled
private network path approved by the operator. This document intentionally
does not provide a public-tunnel recipe for a data-bearing database.
