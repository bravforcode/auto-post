# Local private YouTube pilot

Use this route when the pilot should run on one workstation instead of a VPS.
It uses an isolated SQLite database and asset directory below
".local/youtube-private-pilot", binds the API to "127.0.0.1", and does not
start Docker, Redis, Caddy, ngrok, or an unattended upload scheduler.

The local launcher deliberately preserves the production safety controls:

| Control | Local behavior |
|---|---|
| Visibility | Always private; local configuration cannot override it. |
| Asset scope | Only regular files below .local/youtube-private-pilot/assets can enter the pilot. |
| Approval | queue --approve is explicit and affects pilot assets only. |
| Volume | Exactly four uploads per UTC day maximum. |
| Live action | publish --yes is required and must be observed by the operator. |
| Retention | maintenance --yes backs up SQLite and deletes expired videos/assets/records after 14 days. |
| Network | API and Vite bind to loopback only; the launcher never creates a public tunnel. |

## First-time setup

From the repository root:

~~~powershell
uv venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt

.\venv\Scripts\python.exe scripts\local_pilot.py init
.\venv\Scripts\python.exe scripts\local_pilot.py status
~~~

init creates:

- .local/youtube-private-pilot/auto_post.db — local queue and pilot records;
- .local/youtube-private-pilot/assets/ — the only accepted pilot assets;
- .local/youtube-private-pilot/backups/ — retained SQLite backups;
- .local/youtube-private-pilot/pilot.env — local-only OAuth and optional SMTP
  configuration template.

All of .local/ is Git-ignored. Do not put credentials in a tracked file.

Before a real upload, add the OAuth trio to pilot.env. They must belong to a
channel you control and the refresh token must have the youtube.upload scope.
If the existing refresh token is expired or revoked, use the local destination
instead of placing a replacement token in the project .env:

```powershell
.\venv\Scripts\python.exe scripts\setup_youtube_oauth.py --env-file .local\youtube-private-pilot\pilot.env
```

The helper reuses the configured OAuth client ID/secret without printing them,
opens a one-time Google consent page, and writes only the refreshed OAuth trio
to local pilot state:

~~~text
YOUTUBE_CLIENT_ID=...
YOUTUBE_CLIENT_SECRET=...
YOUTUBE_REFRESH_TOKEN=...
~~~

Do not change PILOT_MODE, visibility, cap, retention, database, or asset root
in this file. The launcher sets those values itself and refuses a copied
production environment.

## Local UI

Start the API in one terminal:

~~~powershell
.\venv\Scripts\python.exe scripts\local_pilot.py serve
~~~

It listens only at http://127.0.0.1:8000. In a second terminal, install Bun
dependencies once and start the UI:

~~~powershell
cd frontend
bun install --frozen-lockfile
cd ..
.\venv\Scripts\python.exe scripts\local_pilot.py ui
~~~

The UI is at http://127.0.0.1:5173; its existing development proxy reaches the
loopback API. The launcher refuses a busy 5173 port rather than silently using
another origin. If Bun is unavailable, the API/queue workflow remains usable
without it. The launcher deliberately uses development open-mode auth so the
local UI can issue its own dev token; never expose this API or reverse-proxy it
to another machine.

## Observed upload workflow

1. Copy exactly one new rights-cleared .mp4 into the local assets folder. Do
   not use symlinks or assets from clips/.
2. Inspect the plan; this changes nothing:

   ~~~powershell
   .\venv\Scripts\python.exe scripts\local_pilot.py plan
   ~~~

3. Create a pilot record and explicitly approve only those allowlisted assets:

   ~~~powershell
   .\venv\Scripts\python.exe scripts\local_pilot.py queue --approve
   ~~~

4. Confirm the local status and OAuth readiness:

   ~~~powershell
   .\venv\Scripts\python.exe scripts\local_pilot.py status
   ~~~

5. While watching the terminal, publish already approved records:

   ~~~powershell
   .\venv\Scripts\python.exe scripts\local_pilot.py publish --yes
   ~~~

publish never enqueues or approves a new asset itself. It refuses if OAuth is
incomplete, and the underlying guard re-checks the allowlist, asset hash,
private visibility, pilot record, and daily cap immediately before the YouTube
request. Check YouTube Studio and confirm that the resulting video is private.

## Maintenance, backup, and restore drill

Run this manually at least daily:

~~~powershell
.\venv\Scripts\python.exe scripts\local_pilot.py maintenance --yes
~~~

It creates an online SQLite backup, retains 14 days, then runs the retention
cleanup. It never publishes a clip. Cleanup deletes an expired remote private
video (or accepts a YouTube 404), its local asset, and the pilot record. A
cleanup failure remains as cleanup_failed, exits nonzero, and sends SMTP alert
if the optional SMTP settings are configured.

Verify a backup without touching the active database:

~~~powershell
.\venv\Scripts\python.exe scripts\local_pilot.py backup
.\venv\Scripts\python.exe scripts\local_pilot.py restore-check .local\youtube-private-pilot\backups\auto-post-YYYYMMDDTHHMMSSZ.sqlite3
~~~

The restore drill uses a disposable copy and confirms that pilot_uploads is
readable.

To install a Windows Task Scheduler job for maintenance only (not publishing),
first verify the command above interactively, then run:

~~~powershell
powershell -ExecutionPolicy Bypass -File scripts\install_local_pilot_schedule.ps1
~~~

On Linux or macOS, schedule the equivalent explicit command with the absolute
path to the virtualenv Python. For example:

~~~text
15 3 * * * /srv/auto-post/venv/bin/python /srv/auto-post/scripts/local_pilot.py maintenance --yes
~~~

## Stop / recover

Ctrl+C stops the local API or UI. Because there is no upload daemon, stopping
those processes cannot create a later upload. Do not delete a failed
cleanup_failed row to hide it: repair OAuth or the local asset path, run
maintenance --yes again, and retain the terminal evidence.

The Linux VPS/Caddy deployment remains documented separately in
[DEPLOY.md](DEPLOY.md). Do not mix the local SQLite state directory with the
PostgreSQL production stack.

## Windows root launchers

`start_pilot.cmd`, `start_uvicorn.ps1`, and `verify_pilot_live.ps1` use the
same isolated SQLite state and loopback-only binding. They do not select or
inherit a shared PostgreSQL DSN. The legacy `scripts/run_uvicorn_pg.cmd`
refuses to start rather than silently selecting the data-bearing `auto_post`
database; use an explicitly reviewed disposable DSN when PostgreSQL testing is
required.
