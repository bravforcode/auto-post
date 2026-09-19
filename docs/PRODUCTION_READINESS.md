# Production-readiness gate

`scripts/production_readiness.py` is the single fail-closed summary for the
four external gates that CI cannot prove. It is safe by default: it does not
deploy, call a provider, upload media, restore a database, or print secrets.

Run it from a release checkout:

```powershell
$env:PYTHONPATH = "."
python scripts/production_readiness.py --json
```

Use `--probe-staging` only when `STAGING_BASE_URL` is a disposable HTTPS
deployment. The probe performs one bounded `GET /readyz`; it never performs a
write.

## Inputs

Set these values in the operator environment or a secret manager. Do not put
credentials, database URLs, provider tokens, or OAuth refresh values in the
report or in git.

| Gate | Required non-secret inputs | Required evidence |
| --- | --- | --- |
| Staging HTTPS | `STAGING_BASE_URL`, `STAGING_RECEIPT` | strict staging receipt plus a successful `--probe-staging` `/readyz` check with database, broker, and authenticated worker all healthy |
| Offsite restore | `OFFSITE_BACKUP_URI`, `RESTORE_DRILL_ARCHIVE`, `OFFSITE_RESTORE_RECEIPT` | remote URI (never `file://`), archive SHA, encryption, future immutability expiry, restore target, migration head, and matched row-count manifest |
| Rollback | `ROLLBACK_TARGET`, three `ROLLBACK_*_IMAGE` values, `ROLLBACK_RECEIPT` | prior tag, exact image refs, scheduler stopped, API/worker/monitor/Caddy health, and verification timestamp |
| Provider canary | `CANARY_PROVIDER`, `CANARY_ASSET`, `CANARY_PRIVACY`, `CANARY_RECEIPT` | YouTube only, private visibility, asset SHA, provider video ID, channel ID, and provider-observed privacy |

The three rollback image variables are:

```text
ROLLBACK_BACKEND_IMAGE
ROLLBACK_FRONTEND_IMAGE
ROLLBACK_BACKUP_IMAGE
```

Receipt files are redacted but evidence-bound. Each must contain `status` set
to `passed` plus the fields listed above; a bare status flag is rejected. Keep
detailed logs in the operator's incident system, not in the repository or gate
output.

## Evidence sequence

1. Deploy a disposable staging target with HTTPS and run `verify_pilot.py` with
   an isolated site/tenant and a short-lived verification credential. Record
   strict `/readyz`, CORS, auth, and worker evidence in `STAGING_RECEIPT`, then
   rerun with `--probe-staging`.
2. Create a fresh PostgreSQL archive, copy it to immutable/offsite storage,
   verify its checksum, and run `restore_drill.py --apply --expected-counts`
   against the named disposable database. Write a redacted restore receipt
   only after the row counts and Alembic head match.
3. Stop the scheduler, switch all Compose services to the prior tested image
   digests, and verify `/readyz`. Write the rollback receipt only after the
   service recovery is observed.
4. Run exactly one provider canary using a rights-cleared asset and restricted
   visibility. Confirm the provider-side external ID and visibility before
   writing the canary receipt.
5. Run this gate again. A green result summarizes evidence; it does not replace
   the provider, database, host, or billing records.

Missing infrastructure remains `blocked`, never `ready`. No value should be
invented to make the report green.
