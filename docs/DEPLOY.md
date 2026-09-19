# Oracle Always Free / Linux VPS deployment — controlled YouTube private pilot

This deployment is intentionally narrow: one Linux VPS, Postgres, Redis,
FastAPI, Celery, a dedicated scheduler, daily backups, Caddy HTTPS, and a
single YouTube channel controlled by the operator. Meta, Instagram, TikTok,
and advertising are not enabled by this Compose stack.

## Canonical release boundary

`docker-compose.prod.yml` plus Caddy is the canonical production path for the
controlled private YouTube pilot. The checked-in deployment workflow targets a
Linux Docker host over pinned SSH; it is provider-neutral and works on an
Oracle Always Free VM or another Linux VPS. The old Fly configuration has been
removed. Do not treat a green GitHub workflow or a configured hostname as proof
that this Compose pilot has been deployed until the HTTPS and external gates
below have receipts.

Oracle setup, free-tier limitations, DNS, SSH, GHCR, and key creation are in
[OCI_ALWAYS_FREE.md](OCI_ALWAYS_FREE.md). “Always Free” still requires an
account that passes Oracle's signup checks and may have regional capacity
limits; it is not a promise of a no-card production host.

Every release should retain the exact source tag, container image digest,
SBOM, vulnerability-scan result, and (when enabled by the registry) image
signature/attestation. CI renders the Compose graph with non-secret
placeholders; it does not prove a host build, an offsite backup, or a provider
canary. Unknown image digests and missing scanner/signing evidence remain
release blockers, not values to guess locally.

The checked-in `.github/workflows/release-evidence.yml` is the guarded CI
entrypoint for this evidence. Pull requests build all release images and run
actionlint, immutable-pin verification, SBOM generation, and HIGH/CRITICAL
vulnerability scanning without publishing. A semver tag runs the same scan,
exports the exact scanned image bytes, and lets the separate publish job push
those bytes before signing/attesting their immutable registry digests with the
generated SBOM. Manual dispatch defaults to scan-only; publishing requires an
explicit approval input and a `vX.Y.Z` release tag. The publish path only
accepts a source commit contained in `master`, requires the release tag to
resolve to that exact commit, and targets the protected GitHub `release`
environment. Configure required reviewers and tag/branch rules there before
enabling registry writes.

The checked-in release images are pinned by digest and verified by
`scripts/verify_release_pins.py`. The current references were resolved on
2026-09-18 for Python 3.12 Alpine (backend), Python 3.12 slim-bookworm (legacy
root image), uv 0.11.8, Bun 1.3.14-alpine, Nginx 1.31.6-alpine3.24, Postgres
16-alpine, pgvector Postgres 16, Redis 7-alpine,
Caddy 2.8-alpine. Re-resolve and review every digest when deliberately
updating a base image; do not replace a digest with a version-only tag.

### External release gates

The local branch cannot prove these gates without the operator's infrastructure
and credentials. Record the evidence with the release rather than treating a
green local test run as a substitute:

| Gate | Owner | Required evidence |
| --- | --- | --- |
| Disposable staging API and worker | infrastructure operator | `verify_pilot.py` output showing strict JWT, exact CORS, tenant/site namespace, database, readiness, and authenticated HTTPS worker checks; cleanup confirmation |
| Private YouTube canary | channel owner | one allowlisted, rights-cleared asset; upload response/video ID; YouTube Studio confirmation that visibility is `private`; no public/provider publishing outside the approved channel |
| Offsite backup and restore | infrastructure operator | encrypted/immutable object-storage copy, checksum, disposable restore into `auto_post_restore`, migration head `0018_video_analysis_tenant_idempotency`, and row-count comparison |
| Supply-chain release evidence | release administrator | CI URL, immutable source tag, image digest, SBOM, vulnerability scan, signature/attestation, and workflow/actionlint validation |
| Host deployment and rollback | infrastructure operator | Caddy HTTPS checks, monitor recovery alert, scheduler stop/start evidence, and rollback to the prior tested tag |

Run the consolidated, non-mutating summary after collecting those receipts:

```bash
python3 scripts/production_readiness.py --json
```

It reports missing external evidence as `blocked`; it cannot turn a local CI
pass into proof of staging, offsite storage, rollback, or provider behavior.
See [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md) for the exact inputs and
receipt format.

`TENANT_MODE` is authoritative. Set `TENANT_MODE=single` for the documented
single-tenant compatibility mode (legacy rows may keep a NULL tenant); set
`TENANT_MODE=multi` only when every authenticated user and user-originated
task carries a tenant claim/payload. `ENABLE_TENANT_SCOPING` is deprecated
compatibility input and must not be used to leave staging or production mode
implicit. The production examples below explicitly select `single`; change
that value deliberately when operating a fully tenant-bound deployment.

The scheduler is the only service allowed to see YouTube OAuth secrets or the
writable pilot-asset mount. It can create only private videos.

The video-analysis worker is a separate, public-only service and is not
started by this Compose file. If the API uses it, `VIDEO_ANALYSIS_WORKER_URL`
must be HTTPS and the worker must require the same token stored in
`secrets/video_analysis_worker_token.txt`.

## Prerequisites

- An Oracle Always Free VM or equivalent Linux VPS with Docker Engine and the
  Docker Compose plugin. The VM must have enough memory for PostgreSQL,
  Redis, API, worker, beat, backup, monitor, frontend, and Caddy together.
- A domain with an A/AAAA record pointing to the VPS, and inbound TCP 80/443.
- A rights-cleared, newly created pilot clip placed in the designated asset
  directory. Do not mount a general media library.
- A Google OAuth refresh token for the operator-controlled channel with the
  youtube.upload scope. An API key cannot upload or delete videos.
- An SMTP relay for operator alerts.
- A CI-passing release tag. Deployment is a manual Compose action from that
  tag; do not deploy an unreviewed working tree.

## GitHub manual deployment

Create the production environment secrets listed in
[OCI_ALWAYS_FREE.md](OCI_ALWAYS_FREE.md), then run **Deploy Docker Compose host
(manual)** with the exact reviewed tag, the three scanned GHCR `@sha256` image
references from the release evidence workflow, and the HTTPS base URL. The
workflow rejects a dirty host checkout, fetches and checks out the exact tag,
updates only the three image variables in `.env.production`, runs the checked-in
Compose migration/restart, and polls `/readyz` over HTTPS. It never builds on
the host and never disables SSH host-key verification.

## Provision the host

Clone the release tag into a root-owned deployment directory:

~~~bash
sudo install -d -m 0750 /srv/auto-post
sudo chown "$USER":"$USER" /srv/auto-post
cd /srv/auto-post
git clone <your-repository-url> .
git checkout <release-tag>
mkdir -p secrets pilot-assets
chmod 0700 secrets pilot-assets
cp .env.production.example .env.production
~~~

Set DOMAIN, CADDY_EMAIL, CORS_ORIGINS, the non-secret YouTube client ID, SMTP
metadata, and PILOT_ASSET_HOST_DIR in .env.production. CORS_ORIGINS must be the
single exact HTTPS origin, for example https://pilot.example.com.

Create each secret as a one-line, mode-0600 file. Keep the shell history and
terminal capture free of secret values. `JWT_SECRET` is read byte-for-byte:
do not add a final newline and do not trim the file. The raw value may be a
comma-separated rotation list; every non-empty segment must be at least 32
UTF-8 bytes and consist only of printable ASCII characters (`0x21`-`0x7e`),
with no whitespace, control/format characters, comma material, or Unicode
confusable separators. Empty segments are invalid.

~~~bash
umask 077
printf %s '<postgres-password>' > secrets/postgres_password.txt
printf %s '<postgresql+asyncpg DSN for postgres:5432/auto_post>' > secrets/database_url.txt
# tr removes OpenSSL's output newline (and CR defensively); the resulting file
# has no trailing byte.
openssl rand -hex 32 | tr -d '\r\n' > secrets/jwt_secret.txt
printf %s '<youtube-oauth-client-secret>' > secrets/youtube_client_secret.txt
printf %s '<youtube-oauth-refresh-token>' > secrets/youtube_refresh_token.txt
printf %s '<smtp-password>' > secrets/smtp_password.txt
printf %s '<video-analysis-worker-token>' > secrets/video_analysis_worker_token.txt
chmod 0600 secrets/*.txt
~~~

The checked-in production example sets `ENV=production` and
`TENANT_MODE=single`. If switching it to `multi`, also set a non-empty
`DEFAULT_TENANT_ID` for explicitly system-owned seed/maintenance jobs and
ensure all API-issued/user-originated work is tenant-bound. Startup refuses
an invalid raw JWT secret, empty rotation segment, missing explicit
`TENANT_MODE`, or an empty secret outside development single-tenant open mode.

The database DSN is consumed only from the database_url secret. It must point
at the Compose postgres service, not localhost. If its password has reserved
URL characters, URL-encode that password.

Do not add secrets/, pilot-assets/, .env.production, or backup archives to git.

## DNS and HTTPS

Before starting Caddy, point DOMAIN at the VPS and confirm DNS propagation:

~~~bash
dig +short pilot.example.com A
curl -I http://pilot.example.com
~~~

Caddy obtains and renews TLS certificates automatically after it can receive
HTTP-01 traffic on ports 80 and 443. The Compose file exposes no database,
Redis, API, worker, or scheduler port to the Internet; Caddy is the sole
public listener.

## First deployment

Set `BACKEND_IMAGE`, `FRONTEND_IMAGE`, and `BACKUP_IMAGE` to the exact GHCR
references emitted by the release-evidence workflow, including each
`@sha256:` digest. Do not use tag-only refs and do not build production images
on the host. The migrate service completes Alembic before API, worker,
scheduler, and monitor services are allowed to start.

~~~bash
export BACKEND_IMAGE='ghcr.io/bravforcode/auto-post/backend:vX.Y.Z@sha256:REPLACE_WITH_BACKEND_DIGEST'
export FRONTEND_IMAGE='ghcr.io/bravforcode/auto-post/frontend:vX.Y.Z@sha256:REPLACE_WITH_FRONTEND_DIGEST'
export BACKUP_IMAGE='ghcr.io/bravforcode/auto-post/backup:vX.Y.Z@sha256:REPLACE_WITH_BACKUP_DIGEST'
python3 scripts/verify_release_compose.py
docker compose --env-file .env.production -f docker-compose.prod.yml pull
docker compose --env-file .env.production -f docker-compose.prod.yml up -d --no-build
docker compose --env-file .env.production -f docker-compose.prod.yml ps
docker compose --env-file .env.production -f docker-compose.prod.yml logs --tail=100 migrate
~~~

Verify the expected schema revision and HTTPS endpoint:

~~~bash
docker compose --env-file .env.production -f docker-compose.prod.yml exec postgres psql -U auto_post -d auto_post -c 'SELECT version_num FROM alembic_version'
curl --fail --show-error https://pilot.example.com/healthz
curl --fail --show-error https://pilot.example.com/readyz
~~~

The public Caddy route does not expose `/metrics`. If metrics are scraped,
connect from an internal monitoring network directly to the API service and
keep the endpoint out of browser-facing routes. The API image does not trust
arbitrary forwarded headers. Caddy overwrites `X-Auto-Post-Client-IP`, and the
rate limiter accepts it only from the pinned `172.30.0.0/24` Compose network;
keep the API service unexposed and do not widen that subnet without updating
the limiter contract and its tests.

The expected revision is 0018_video_analysis_tenant_idempotency. See
[MIGRATIONS.md](MIGRATIONS.md) for the complete chain.

## Windows host (Task Scheduler)

For a Windows-hosted API, use the native Task Scheduler installer. It runs
`python -m alembic upgrade head` first, refuses a missing PostgreSQL DSN,
requires every comma-separated JWT rotation secret to be at least 32 UTF-8
bytes of the same printable-ASCII/no-whitespace policy, and registers only
file paths in the task definition. Secret values are never placed in task
arguments. Keep the secret files outside git and grant read access only to the
account that runs the task. The Windows preflight defaults to
`TENANT_MODE=single`; pass `-TenantMode multi` to
`run_windows_production.ps1` only after configuring tenant-bound workers and
`DEFAULT_TENANT_ID`.

~~~powershell
New-Item -ItemType Directory -Force C:\auto-post\secrets | Out-Null
# Create these one-line files without printing their values:
#   C:\auto-post\secrets\database_url.txt
#   C:\auto-post\secrets\jwt_secret.txt
# Example secret generation with no trailing newline (requires OpenSSL):
openssl rand -hex 32 | Set-Content -NoNewline -Encoding ascii C:\auto-post\secrets\jwt_secret.txt

# The runner's explicit production mode; use single for compatibility or
# choose multi only after configuring tenant-bound workers.
$env:TENANT_MODE = "single"

.\scripts\install_windows_production_task.ps1 `
  -DatabaseUrlFile C:\auto-post\secrets\database_url.txt `
  -JwtSecretFile C:\auto-post\secrets\jwt_secret.txt `
  -TenantMode single `
  -DefaultTenantId "" `
  -CorsOrigins https://pilot.example.com `
  -RedisUrl redis://127.0.0.1:6379/0 `
  -BrokerUrl redis://127.0.0.1:6379/1 `
  -ResultBackend redis://127.0.0.1:6379/2 `
  -RunAsSystem

Get-ScheduledTask -TaskName AutoPostProductionApi
Start-ScheduledTask -TaskName AutoPostProductionApi
Invoke-WebRequest http://127.0.0.1:8000/readyz
~~~

The task binds to `127.0.0.1` by default; put a TLS-capable reverse proxy in
front of it before allowing external access. Rerun the installer for each
release so the migration gate executes again. The task intentionally starts
the API only: Celery worker/beat and any publisher remain separate, reviewed
operations and are not enabled by this setup.

## Pilot-specific launch checks

Before allowing the scheduler to run:

1. Put only the new, rights-cleared test clip in PILOT_ASSET_HOST_DIR.
2. Confirm the scheduler sees it at /pilot-assets and that the host directory
   is not a symlink to a broader library.
3. Confirm the compose scheduler environment forces PILOT_MODE=true,
   YOUTUBE_PRIVACY_STATUS=private, and YOUTUBE_PIPELINE_CONFIRM_LIVE=1.
4. Confirm the YouTube OAuth scope is youtube.upload and the browser account
   controls the destination channel.
5. Verify SMTP arrival with the alert test described in the pilot runbook.

Run one controlled cycle only after those checks:

~~~bash
docker compose --env-file .env.production -f docker-compose.prod.yml run --rm scheduler python scripts/pilot_scheduler.py --once
~~~

This may create a real private YouTube video. Do not use it as a generic smoke
command or point it at unreviewed footage.

## Upgrades and rollback

For every update, take and validate a fresh backup first, deploy a CI-passing
tag, and inspect the migration log before enabling the scheduler:

~~~bash
docker compose --env-file .env.production -f docker-compose.prod.yml exec backup python3 /app/backup_postgres.py
git fetch --tags
git checkout <new-release-tag>
# Export the three immutable image refs for the tested prior release.
docker compose --env-file .env.production -f docker-compose.prod.yml pull
docker compose --env-file .env.production -f docker-compose.prod.yml up -d --no-build
~~~

To immediately stop uploads without stopping review or API access:

~~~bash
docker compose --env-file .env.production -f docker-compose.prod.yml stop scheduler
~~~

To roll application code back, stop the scheduler, set all three Compose image
variables to the exact prior immutable digests, pull those refs, and restart
API/worker/monitor/Caddy with `--no-build`. Do not downgrade the database
blindly: restore the verified backup into a disposable database first, compare
the expected row-count manifest, and use a tested migration path. The detailed
safety, cleanup, backup, and incident procedure is in
[RUNBOOK_YOUTUBE_PRIVATE_PILOT.md](RUNBOOK_YOUTUBE_PRIVATE_PILOT.md).
