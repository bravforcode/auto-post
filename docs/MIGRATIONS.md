# Migrations (Alembic)

Two revision chain, metadata-driven (schema comes straight from the SQLAlchemy
models — no hand-transcribed DDL):

| Revision | Contents |
|---|---|
| `0001_content_engine_core` | users, opportunities, content_keywords, content_articles, affiliate_programs, affiliate_clicks, revenue_snapshots |
| `0002_social_reels_audit` | social_posts, reels_queue, approval_audit_log + `content_articles.scheduled_at` + `reels_queue.tiktok_publish_id` |

`content_drafts` is intentionally NEVER created here — it has FKs to
`contacts`/`submissions` whose models were not extracted from graxia os.

## Fresh install

```powershell
.\venv\Scripts\python.exe -m alembic upgrade head
```

## Existing Supabase / graxia os database (tables already exist)

Mark the legacy tables as present, then apply only what's new:

```powershell
$env:DATABASE_URL = "postgresql+asyncpg://user:pass@host:5432/db"
.\venv\Scripts\python.exe -m alembic stamp 0001_content_engine_core
.\venv\Scripts\python.exe -m alembic upgrade head     # applies 0002 only
```

## Notes

- The API also runs a defensive `create_all(checkfirst)` + missing-column
  ALTER at startup (`backend/main.py`) so zero-config sqlite dev works without
  alembic. Alembic remains the canonical path for managed databases.
- pgvector extension must exist before 0001 on Postgres:
  `CREATE EXTENSION IF NOT EXISTS vector;`
  (docker-compose uses the `pgvector/pgvector` image; extension still needs a
  one-time CREATE EXTENSION or an init script.)
