# Migrations (Alembic)

Production schema ownership belongs exclusively to Alembic. The API, worker,
and scheduler do not run create_all() or ad-hoc ALTER statements when
ENV=production; the one-shot Compose migrate service must finish successfully
before they start.

| Revision | Contents |
|---|---|
| 0001_content_engine_core | Core content, affiliate, revenue, user, and opportunity tables |
| 0002_social_reels_audit | Social posts, reel queue, approval audit log, scheduling fields |
| 0003_youtube_reels | reels_queue.youtube_video_id upload-idempotency marker |
| 0004_scheduled_at_tz | Postgres scheduled_at timezone correction |
| 0005_embedding_cache | Embedding cache |
| 0006_prompt_versions | Prompt version records |
| 0007_tenant_id | Nullable tenant scope columns |
| 0008_tenant_id_indexes | Tenant index backfill |
| 0009_youtube_private_pilot | pilot_uploads lifecycle, asset fingerprint, private video ID, expiry |
| 0010_video_analysis_jobs | durable public social-video analysis jobs, evidence results, and draft links |
| 0011_funnel_and_stripe_events | funnel analytics and Stripe webhook idempotency tables for fresh production installs |
| 0012_video_analysis_idempotency | Idempotency key for analysis submissions |
| 0013_video_analysis_runs | Lease-backed analysis attempts, stage checkpoints, and usage telemetry |
| 0014_publish_attempts | Independent publish outbox, provider receipts, and analysis review/hash columns |
| 0015_publish_state_constraints | Durable `publishing`, `manual_required`, and `partial` status constraints |
| 0016_publish_attempt_leases | Expiring publish-attempt leases for safe replay after worker loss |
| 0017_publish_external_id_uniqueness | Provider-scoped uniqueness for durable external receipts |
| 0018_video_analysis_tenant_idempotency | Tenant-scoped video-analysis idempotency plus the nullable single-tenant compatibility namespace |

## Clean PostgreSQL verification

~~~bash
docker compose --env-file .env.production -f docker-compose.prod.yml run --rm migrate
docker compose --env-file .env.production -f docker-compose.prod.yml exec postgres \
  psql -U auto_post -d auto_post -c 'SELECT version_num FROM alembic_version'
# expected: 0018_video_analysis_tenant_idempotency
~~~

Do not use alembic stamp as a repair shortcut unless the actual schema has
been independently inspected. Development/test SQLite retains a convenience
bootstrap path only because test fixtures are intentionally ephemeral.
