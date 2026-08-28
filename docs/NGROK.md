# ngrok — public tunnel for the local backend

`vibescity.live` (Vercel-hosted) calls `/api/...` which needs to hit
the FastAPI backend. The backend runs locally on `127.0.0.1:8001`
(uvicorn). ngrok gives that local port a public URL so the Vercel
SPA can reach it without a permanent cloud deploy.

This is a development-only path. Production uses Render/Fly
(`backend/Dockerfile` is production-ready); ngrok is the
zero-deploy local-dev alternative.

## Architecture

```
Browser -> vibescity.live (Vercel SPA)
        -> fetch('/api/v1/...')
        -> resolved by VITE_API_BASE = https://<ngrok-id>.ngrok-free.dev
        -> ngrok TCP tunnel -> 127.0.0.1:8001 (uvicorn) -> Postgres
```

The Vercel env `VITE_API_BASE` is set via `vercel env add`. Vite
inlines it at build time, so `apiFetch` in `src/api.ts` rewrites
`/api/...` to the absolute ngrok URL.

## Setup (one-time)

1. **Download ngrok**: <https://ngrok.com/download> (we use
   `C:\Users\menum\Downloads\ngrok-v3-stable-windows-amd64\ngrok.exe`).
2. **Get an authtoken** from <https://dashboard.ngrok.com/get-started/your-authtoken>
   (free, no card required for HTTP tunnels).
3. **Configure**:
   ```bash
   "C:\Users\menum\Downloads\ngrok-v3-stable-windows-amd64\ngrok.exe" config add-authtoken <TOKEN>
   ```
   Writes `C:\Users\menum\AppData\Local\ngrok\ngrok.yml`.

## Daily run (one command per session)

```powershell
# 1. Start the backend (separate shell, leave running)
$env:DATABASE_URL="postgresql+asyncpg://auto_post:auto_post@localhost:5433/auto_post"
$env:JWT_SECRET="dev-secret-change-me-32-chars-long-okay"
$env:CORS_ORIGINS="https://vibescity.live,http://localhost:5173,http://localhost:4173"
.\venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8001

# 2. Start the tunnel
Start-Process -FilePath "C:\Users\menum\Downloads\ngrok-v3-stable-windows-amd64\ngrok.exe" -ArgumentList "http","8001","--host-header=rewrite" -RedirectStandardError "$env:TEMP\ngrok.log"

# 3. Read the public URL
$json = Invoke-RestMethod http://127.0.0.1:4040/api/tunnels
$json.tunnels[0].public_url
# e.g. https://overrighteous-major-heavenwardly.ngrok-free.dev
```

## Wire to Vercel

```powershell
cd C:\auto-post\frontend
vercel env add VITE_API_BASE production --value "<ngrok-public-url>" --yes
vercel --prod --yes
```

Redeploy triggers Vite to inline the new `VITE_API_BASE` into
`dist/assets/index-*.js`. Visit `vibescity.live` — Approve / Publish
now hit the local FastAPI through ngrok.

## Healthz on the tunnel

```bash
curl https://<ngrok-id>.ngrok-free.dev/healthz
# {"ok":true,"env":"development","auth":"jwt","database":"localhost:5433/auto_post"}

curl https://<ngrok-id>.ngrok-free.dev/api/v1/content/stats
# {"published_articles":0,"pending_review":0,...}
```

## Caveats

- **ngrok-free URLs change every restart.** Each session gets a new
  subdomain (e.g. `overrighteous-major-heavenwardly.ngrok-free.dev`).
  Set `VITE_API_BASE` + redeploy each session, or run with a paid
  ngrok account for a fixed domain.
- **Free tier has rate limits** (~20 req/s, 1 GB/month). Plenty for
  single-user approval UI; not enough for public traffic.
- **TCP tunnels need a card** (verification only, not charged).
  HTTP tunnels are free.
- **ngrok has no auth on the tunnel** — anyone with the URL can hit
  your backend. The backend still requires `Authorization: Bearer`
  for write endpoints, but the healthz/stats/keywords list are open.
  Don't use this path for production.
- **Restart cycle**: close ngrok when done; the URL becomes
  unreachable. The next session gets a different URL.
- **If `VITE_API_BASE` is stale**: SPA shows `Failed to fetch` in
  Approve. Re-run `vercel env add` + `vercel --prod`.

## Troubleshooting

- **`ERR_NGROK_8013` (TCP card required)**: Use `ngrok http 8001`
  (HTTP tunnel, free) instead of `ngrok tcp 8001`.
- **Vercel "Log in to Vercel" on the public URL**: Vercel
  Password Protection is enabled on the project. Disable in
  Dashboard → Settings → Security → Password Protection → Off. We
  cannot do that from the CLI; do it once in the browser.
- **ngrok api tunnels list 400**: The yml file has the authtoken
  as `api_key`. Use the `ngrok` authtoken (not the api key) — they
  are different credentials. `ngrok config add-authtoken` is the
  safe path.
- **Tunnel shows "ERR_NGROK_8012"**: Backend on 8001 is dead. Restart
  the uvicorn command above and retry.
