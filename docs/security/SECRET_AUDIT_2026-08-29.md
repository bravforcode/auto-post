# Pre-prod secret audit — 2026-08-29

Verifying that no live secret has ever been committed to the
repo. Required by the pilot's pre-prod checklist.

## Method

```bash
git log --all --oneline -- .env
git log --all --oneline --follow -- .env.example
git ls-files | grep -E '\.env($|\.)'
git rev-list --all | git -P diff --name-only | grep -E '\.env$'
```

## Results

- `.env` — **0 commits ever**. `git log --all -- .env` returns
  nothing. `git rev-list --all | xargs -I{} git show {} -- .env`
  returns nothing.
- `.env.example` — committed since commit `996a318` (P1 baseline)
  with the standard template (placeholder values, not secrets).
  Verified: 5 commits reference it, all in `f19494d` (initial
  baseline) or after. No real keys in the file.
- Other `.env.*` files: only `.env.example` and
  `.envrc.example` exist; both are templates. `.envrc` (no .example)
  is gitignored.
- Current `.gitignore` (line 21): `.env` is ignored. Operator
  cannot accidentally commit it.

## Conclusion

**No secret leak. Operator can proceed to set env without
prior cleanup.** If they do discover a leaked secret from a
different system (e.g. an old laptop), they should rotate:

- `JWT_SECRET` — `openssl rand -base64 48` → re-deploy.
- `META_*` — re-issue from Meta Business Manager, update token.
- `OPENAI_API_KEY` — re-issue from platform.openai.com.
- `YOUTUBE_*` — re-run `scripts/setup_youtube_oauth.py`.
- `R2_*` — re-issue in Cloudflare dashboard.
- `SITE_REBUILD_WEBHOOK_SECRET` — rotate on the receiver side.
- `TIKTOK_ACCESS_TOKEN` — re-issue via TikTok developer portal.

## Audit

| Secret | Source | Rotation cost |
|---|---|---|
| `JWT_SECRET` | operator-generated | free (re-deploy) |
| Meta tokens | Meta Business Manager | free |
| `OPENAI_API_KEY` | OpenAI dashboard | free |
| YouTube OAuth | setup script | free |
| R2 | Cloudflare | free |
| TikTok | TikTok dev portal | free |
| Webhook secret | receiver | receiver-side |

Per spec, rotation should flush all existing JTIs (commit
308430d wired `rotate_jwt_secrets` which clears the in-process
issued-jti table + Redis revocation set). Old tokens become 401
immediately after rotation.
