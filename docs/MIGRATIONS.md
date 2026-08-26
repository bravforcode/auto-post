# Migrations (Alembic)

Four-revision chain, metadata-driven (schema comes straight from the SQLAlchemy
models — no hand-transcribed DDL):

| Revision | Contents |
|---|---|
| `0001_content_engine_core` | users, opportunities, content_keywords, content_articles, affiliate_programs, affiliate_clicks, revenue_snapshots |
| `0002_social_reels_audit` | social_posts, reels_queue, approval_audit_log + `content_articles.scheduled_at` + `reels_queue.tiktok_publish_id` |
| `0003_reels_youtube_video_id` | `reels_queue.youtube_video_id` (`String(100)`) — stores the YouTube video id after a successful upload |
| `0004_scheduled_at_timestamptz` | `content_articles.scheduled_at` → `TIMESTAMPTZ` on Postgres only (no-op on SQLite) |