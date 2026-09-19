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
| Staging HTTPS | `STAGING_BASE_URL` | HTTPS URL is not the known production host; optional `/readyz` probe passes |
| Offsite restore | `OFFSITE_BACKUP_URI`, `RESTORE_DRILL_ARCHIVE` | archive sidecar checksum; remote targets additionally need `OFFSITE_RESTORE_RECEIPT` with `{"status":"passed"}` |
| Rollback | `ROLLBACK_TARGET`, three `ROLLBACK_*_IMAGE` values | every image uses `@sha256:<64 hex>` and `ROLLBACK_RECEIPT` says `passed` |
| Provider canary | `CANARY_PROVIDER`, `CANARY_ASSET`, `CANARY_PRIVACY` | rights-cleared asset, `private`/`unlisted` visibility, and `CANARY_RECEIPT` says `passed` |

The three rollback image variables are:

```text
ROLLBACK_BACKEND_IMAGE
ROLLBACK_FRONTEND_IMAGE
ROLLBACK_BACKUP_IMAGE
```

Receipt files are deliberately minimal. A redacted receipt only needs a JSON
object whose `status` is exactly `passed`; keep detailed logs in the operator's
incident system, not in the repository or gate output.

## Evidence sequence

1. Deploy a disposable staging target with HTTPS and run `verify_pilot.py` with
   an isolated site/tenant and a short-lived verification credential.
2. Create a fresh PostgreSQL archive, copy it to immutable/offsite storage,
   verify its checksum, and run `restore_drill.py --apply` against the named
   disposable database. Write a redacted restore receipt only after the row
   count and Alembic head match.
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
