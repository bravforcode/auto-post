# Secrets rotation policy

Auto-post depends on several third-party services whose credentials
must be rotated on a fixed cadence. The `scripts/check_secrets_rotation.py`
script reads a JSON manifest and reports `ok` / `WARN` / `OVERDUE` /
`BAD_DATE` for each secret. Wire it as a daily cron in production
(`/opt/auto-post/secret-manifest.json` is the path the script expects).

## Rotation windows

| Secret                  | Window (days) | Where to rotate                          |
|-------------------------|----------------|------------------------------------------|
| `OPENAI_API_KEY`        | 90             | platform.openai.com → API keys           |
| `ANTHROPIC_API_KEY`     | 90             | console.anthropic.com → Settings         |
| `JWT_SECRET`            | 90             | internal (any password manager)          |
| `META_PAGE_TOKEN`       | 60             | business.facebook.com → Settings         |
| `YOUTUBE_REFRESH_TOKEN` | 365            | console.cloud.google.com → OAuth          |
| `TIKTOK_ACCESS_TOKEN`   | 60             | business.tiktok.com → Manage apps        |
| `R2_ACCESS_KEY_ID`      | 90             | dash.cloudflare.com → R2 → Manage tokens|
| `R2_SECRET_ACCESS_KEY`  | 90             | dash.cloudflare.com → R2 → Manage tokens|
| `POSTGRES_PASSWORD`     | 180            | internal                                  |

## Manifest format

`/opt/auto-post/secret-manifest.json`:

```json
{
  "OPENAI_API_KEY":       "2026-08-01",
  "ANTHROPIC_API_KEY":    "2026-06-15",
  "JWT_SECRET":           "2026-07-20",
  "META_PAGE_TOKEN":      "2026-07-15",
  "YOUTUBE_REFRESH_TOKEN":"2025-10-01",
  "TIKTOK_ACCESS_TOKEN":  "2026-07-30",
  "R2_ACCESS_KEY_ID":     "2026-08-01",
  "R2_SECRET_ACCESS_KEY": "2026-08-01",
  "POSTGRES_PASSWORD":    "2026-05-01"
}
```

Update each value with the ISO date the new secret was committed.

## How to rotate

1. Provision the new credential at the provider (e.g. create a new
   OpenAI key in the OpenAI dashboard).
2. Update the relevant env var in your secret store (1Password,
   Vault, AWS Secrets Manager, etc.) and trigger a deploy.
3. Revoke the old credential at the provider.
4. Update `secret-manifest.json` with today's date.
5. Confirm `check_secrets_rotation.py --fail-on-overdue` exits 0.

## Daily cron

```cron
# /etc/cron.d/auto-post-secrets
0 8 * * *  deploy  python /opt/auto-post/scripts/check_secrets_rotation.py \
            --rotated /opt/auto-post/secret-manifest.json \
            --fail-on-overdue || /usr/local/bin/notify-ops.sh
```

`--fail-on-overdue` exits 1 if any secret is past its window. Wire
that exit code to your incident-response channel (PagerDuty, Slack
ops-bot, etc.).

## Local dev

You don't need a manifest. Run `scripts/init_schema.py` to bootstrap
an empty DB and rely on `.env.example` for placeholder secrets. The
rotation check is production-only.
