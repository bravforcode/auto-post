# Free host and credential setup

This project needs a long-running Linux host because production Compose runs
PostgreSQL, Redis, API, Celery worker/beat, backups, monitor, frontend, and
Caddy together. The recommended low-cost route is an Oracle Cloud Always Free
VM, with the deployment workflow kept provider-neutral so the same runbook can
move to another Linux VPS.

## Why this choice

- Oracle documents Always Free compute and storage with no time limit, but
  signup can require a mobile number and payment card, and a requested shape
  may be out of capacity in a region.
- Render's free services sleep after inactivity, which is unsuitable for this
  worker/beat/backup stack.
- Cloud Run has a free monthly allowance but is pay-per-use beyond it and is
  not a drop-in host for this stateful multi-container Compose graph.

If a payment card is impossible, use the local pilot or a provider account you
already control for staging; do not represent a sleeping web service as a
production replacement for this stack.

## Provision the VM

1. Create an account at [Oracle Cloud Free Tier](https://www.oracle.com/cloud/free/)
   and select a nearby home region with available capacity. Do not upgrade the
   tenancy to paid use for this project.
2. Create an Ubuntu or Oracle Linux VM in the Always Free allowance. Add a new
   Ed25519 SSH public key during creation. Record the public IP and verify the
   fingerprint before trusting it in CI.
3. In the VCN security list, allow TCP 22 only from the operator/CI source as
   practical, and TCP 80/443 from the Internet. Do not expose PostgreSQL,
   Redis, API, worker, or scheduler ports.
4. Install Docker Engine and the Compose plugin, clone this repository into
   `/srv/auto-post`, and follow [DEPLOY.md](DEPLOY.md) for `.env.production`,
   Docker secret files, DNS, and the first migration.
   Configure `origin` with a read-only GitHub deploy key so the workflow can
   fetch reviewed tags without putting repository credentials in the image or
   command line.
5. Point an A/AAAA record at the VM. Caddy obtains HTTPS only after DNS and
   inbound 80/443 are correct.

## GitHub `production` environment values

Create these in **Settings → Environments → production**. Keep private values
as GitHub environment secrets; keep the deploy path as an environment variable.
The workflow fails closed if any of these are absent.

| Name | How to obtain it |
| --- | --- |
| `PRODUCTION_HOST` | VM public IP or DNS hostname; validate it against the VM console. |
| `PRODUCTION_USER` | The non-root Linux user that owns `/srv/auto-post`. |
| `PRODUCTION_SSH_PORT` | Usually `22`; change only if the VM firewall and sshd agree. |
| `PRODUCTION_SSH_PRIVATE_KEY` | Run `ssh-keygen -t ed25519 -f auto-post-production`; put the public key in the VM user's `~/.ssh/authorized_keys`; store only the private key here. |
| `PRODUCTION_KNOWN_HOSTS` | After verifying the VM fingerprint out-of-band, run `ssh-keyscan -H <host>` and store the complete output. Never use `StrictHostKeyChecking=no`. |
| `GHCR_READ_USERNAME` | GitHub username or dedicated package bot username. |
| `GHCR_READ_TOKEN` | Fine-grained token/package credential with the minimum `read:packages` access needed for these private images; never use an owner token with write/admin scopes. |
| `PRODUCTION_DEPLOY_PATH` | Environment variable, normally `/srv/auto-post`. |

The workflow does not store application credentials in GitHub. They stay in
0600 files under `/srv/auto-post/secrets/` and are mounted only into the
Compose services that need them.

The host also needs a separate read-only GitHub deploy key for `git fetch`.
Create an Ed25519 key on the host, add its public half under the repository's
**Settings → Deploy keys** with read-only access, and configure the host's
`origin` URL as the SSH clone URL. This key is not the GitHub Actions SSH key:
the former reads reviewed source tags, while the latter administers the VM.

## Application keys and where to get them

Create only the integrations you actually intend to enable. Start with the
private YouTube pilot; Meta, TikTok, ads, AI, and R2 are optional.

| Secret/file | Source and minimum scope |
| --- | --- |
| `JWT_SECRET` → `secrets/jwt_secret.txt` | Generate locally with `openssl rand -hex 32`; do not copy it into chat or git. |
| PostgreSQL password/DSN | Generate a random database password locally; construct the internal Compose DSN and save it as `secrets/postgres_password.txt` and `secrets/database_url.txt`. |
| `YOUTUBE_CLIENT_ID` | Google Cloud Console → create/select project → enable YouTube Data API v3 → OAuth client. Put the client ID in `.env.production`, not a secret file. |
| `YOUTUBE_CLIENT_SECRET` and `YOUTUBE_REFRESH_TOKEN` | Authorize the channel with the narrow `youtube.upload` scope using the repository's OAuth helper; store the client secret and refresh token only in the scheduler's secret files. An API key cannot upload. |
| `SMTP_*` | Create an app password/API credential with the chosen SMTP relay; use a sender and recipient you control. |
| `VIDEO_ANALYSIS_WORKER_TOKEN` | Generate locally with `openssl rand -hex 32`; configure the same value in the separately hosted HTTPS worker. |
| `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET` | Cloudflare Dashboard → R2 → bucket → Manage API Tokens → Object Read & Write scoped to only this bucket. Copy the secret once; Cloudflare does not show it again. |
| `TIKTOK_ACCESS_TOKEN` | Register a TikTok developer app, add Content Posting API, obtain user authorization for `video.publish`, and keep unaudited publishing private (`SELF_ONLY`). A verified domain is required for URL-based media. |
| `META_PAGE_TOKEN`, `META_PAGE_ID`, `IG_USER_ID` | Meta for Developers app + Graph API Explorer/Page authorization for the specific Page/Business account. Request only the permissions required by the code; do not enable ads until separately approved. |
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | Create a project-scoped key in the provider console only if AI generation is needed; set spend limits and rotate it. |

For offsite backups, use a separate bucket and least-privilege write/read
credential. Oracle Object Storage supports an S3-compatible Customer Secret
Key; Cloudflare R2 supports bucket-scoped S3 credentials. Keep this credential
separate from the application media bucket so a media compromise cannot erase
backup history.

## Safe key-handling rules

- Never send any secret, refresh token, private key, or full DSN in chat.
- Store GitHub deployment credentials in the protected `production`
  environment, not repository-wide unless unavoidable.
- Use separate credentials for staging, production, and offsite backup.
- Record the creation date, owner, scope, and rotation/revocation procedure in
  the operator's password manager.
- Before enabling a provider, run a private/self-only canary and attach its
  receipt to the release. No key proves a provider path works until a real
  bounded request succeeds.

## Official references

- [Oracle Free Tier](https://www.oracle.com/cloud/free/)
- [Oracle Free Tier getting started](https://docs.oracle.com/en/learn/cloud_free_tier/)
- [GitHub Actions secrets](https://docs.github.com/en/actions/reference/security/secrets)
- [YouTube OAuth](https://developers.google.com/youtube/v3/guides/authentication)
- [YouTube upload](https://developers.google.com/youtube/v3/guides/uploading_a_video)
- [TikTok Content Posting API](https://developers.tiktok.com/docs/en/content-posting-api-get-started)
- [Cloudflare R2 authentication](https://developers.cloudflare.com/r2/api/tokens/)
- [Oracle Customer Secret Keys](https://docs.oracle.com/en-us/iaas/Content/Identity/access/working-with-customer-secret-keys.htm)
