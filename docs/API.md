# Auto-Post API Reference

> Generated from `docs/openapi.json` (FastAPI `app.openapi()`) on 2026-08-29 by `scripts/export_openapi.py`. Do not edit by hand — regenerate instead.

- **Title:** Auto-Post API  
- **Version:** 1.0.0-standalone  
- **Paths:** 30

## Authentication

JWT Bearer tokens (`Authorization: Bearer <token>`), roles `viewer` / `editor` / `approver`.

| Mode | Condition | Behavior |
|---|---|---|
| **Open (dev)** | `JWT_SECRET` empty **and** `ENV=development` | Every request acts as `approver` (`dev@local`). Loud warning at boot. |
| **Strict** | `JWT_SECRET` set | Bearer JWT required; role from token claim; `POST /api/v1/auth/token` returns 403 (identity lives upstream). |
| **Refused** | `ENV=production` without `JWT_SECRET` | App refuses to boot (fail-closed). |

Read-only endpoints below marked **public** carry no auth dependency at all — they work in every mode.

## Conventions

- Base URL: `/api/v1` (except `/healthz`).
- Status flow: `pending → processing → draft → review → approved → published`; `archived` / `failed` terminal.
- Publish/schedule reject anything not `approved` (409).
- Uniform errors across guarded routes: `401` missing/invalid Bearer, `403` wrong role, `404` unknown id, `409` invalid status transition, `422` validation failure.
- Broker-down dispatch degrades gracefully: async triggers return `202` with `{"status": "queued_stored", "dispatched": false}` instead of failing.
- Naive ISO datetimes (no timezone) are interpreted as UTC.

## System

| Method | Path | Auth | Request body | Success codes | Response schema |
|---|---|---|---|---|---|
| `POST` | `/api/v1/auth/logout` | public | `—` | 200 | `—` |
| `POST` | `/api/v1/auth/revoke` | public | `—` | 200 | `—` |
| `POST` | `/api/v1/auth/rotate` | public | `RotateRequest` | 200, 422 | `HTTPValidationError` |
| `POST` | `/api/v1/auth/token` | public | `TokenRequest` | 200, 422 | `HTTPValidationError` |
| `POST` | `/api/v1/csrf` | public | `—` | 200 | `—` |
| `GET` | `/healthz` | public | `—` | 200 | `—` |
| `GET` | `/metrics` | public | `—` | 200 | `—` |
| `GET` | `/readyz` | public | `—` | 200 | `—` |

## Content Engine

| Method | Path | Auth | Request body | Success codes | Response schema |
|---|---|---|---|---|---|
| `GET` | `/api/v1/content/affiliate-clicks` | public | `—` | 200, 422 | `AffiliateClickList` |
| `GET` | `/api/v1/content/affiliate-programs` | public | `—` | 200, 422 | `AffiliateProgramList` |
| `POST` | `/api/v1/content/affiliate-programs` | role: approver|editor | `AffiliateProgramCreate` | 201, 422 | `AffiliateProgramOut` |
| `GET` | `/api/v1/content/affiliate-programs/{program_id}` | any authenticated role | `—` | 200, 422 | `AffiliateProgramOut` |
| `PATCH` | `/api/v1/content/affiliate-programs/{program_id}` | role: approver|editor | `AffiliateProgramPatch` | 200, 422 | `AffiliateProgramOut` |
| `DELETE` | `/api/v1/content/affiliate-programs/{program_id}` | role: approver | `—` | 204, 422 | `HTTPValidationError` |
| `GET` | `/api/v1/content/articles` | public | `—` | 200, 422 | `ContentArticleList` |
| `POST` | `/api/v1/content/articles` | role: approver|editor | `ContentArticleCreate` | 201, 422 | `ContentArticleOut` |
| `GET` | `/api/v1/content/articles/{article_id}` | any authenticated role | `—` | 200, 422 | `ContentArticleOut` |
| `PATCH` | `/api/v1/content/articles/{article_id}` | role: approver|editor | `ContentArticlePatch` | 200, 422 | `ContentArticleOut` |
| `PATCH` | `/api/v1/content/articles/{article_id}/approve` | role: approver | `—` | 200, 422 | `ContentArticleOut` |
| `POST` | `/api/v1/content/articles/{article_id}/publish` | role: approver | `—` | 200, 422 | `ContentArticleOut` |
| `PATCH` | `/api/v1/content/articles/{article_id}/reject` | role: approver | `—` | 200, 422 | `ContentArticleOut` |
| `POST` | `/api/v1/content/generate` | role: approver | `GenerateRequest` | 202, 422 | `HTTPValidationError` |
| `GET` | `/api/v1/content/keywords` | public | `—` | 200, 422 | `ContentKeywordList` |
| `POST` | `/api/v1/content/keywords` | role: approver|editor | `ContentKeywordCreate` | 201, 422 | `ContentKeywordOut` |
| `POST` | `/api/v1/content/keywords/batch` | role: approver|editor | `—` | 201, 422 | `HTTPValidationError` |
| `GET` | `/api/v1/content/keywords/{keyword_id}` | public | `—` | 200, 422 | `ContentKeywordOut` |
| `PATCH` | `/api/v1/content/keywords/{keyword_id}` | role: approver|editor | `ContentKeywordPatch` | 200, 422 | `ContentKeywordOut` |
| `DELETE` | `/api/v1/content/keywords/{keyword_id}` | role: approver | `—` | 204, 422 | `HTTPValidationError` |
| `POST` | `/api/v1/content/publish` | role: approver | `PublishRequest` | 202, 422 | `HTTPValidationError` |
| `GET` | `/api/v1/content/revenue` | public | `—` | 200, 422 | `RevenueSnapshotList` |
| `POST` | `/api/v1/content/schedule` | role: approver | `ScheduleRequest` | 202, 422 | `HTTPValidationError` |
| `GET` | `/api/v1/content/stats` | public | `—` | 200, 422 | `HTTPValidationError` |

## Social Posts

| Method | Path | Auth | Request body | Success codes | Response schema |
|---|---|---|---|---|---|
| `GET` | `/api/v1/social/posts` | public | `—` | 200, 422 | `SocialPostList` |
| `POST` | `/api/v1/social/posts` | role: approver|editor | `SocialPostCreate` | 201, 422 | `SocialPostOut` |
| `PATCH` | `/api/v1/social/posts/{post_id}/approve` | role: approver | `—` | 200, 422 | `SocialPostOut` |
| `POST` | `/api/v1/social/posts/{post_id}/publish` | role: approver | `—` | 202, 422 | `HTTPValidationError` |

## Reels Queue

| Method | Path | Auth | Request body | Success codes | Response schema |
|---|---|---|---|---|---|
| `GET` | `/api/v1/reels` | public | `—` | 200, 422 | `ReelList` |
| `POST` | `/api/v1/reels` | role: approver|editor | `ReelCreate` | 201, 422 | `ReelOut` |
| `PATCH` | `/api/v1/reels/{reel_id}/approve` | role: approver | `—` | 200, 422 | `ReelOut` |
| `POST` | `/api/v1/reels/{reel_id}/publish` | role: approver | `—` | 202, 422 | `HTTPValidationError` |

## Component Schemas

`AffiliateClickList`, `AffiliateClickOut`, `AffiliateProgramCreate`, `AffiliateProgramList`, `AffiliateProgramOut`, `AffiliateProgramPatch`, `ApproveArticlePayload`, `ContentArticleCreate`, `ContentArticleList`, `ContentArticleOut`, `ContentArticlePatch`, `ContentKeywordCreate`, `ContentKeywordList`, `ContentKeywordOut`, `ContentKeywordPatch`, `GenerateRequest`, `HTTPValidationError`, `PublishRequest`, `ReelCreate`, `ReelList`, `ReelOut`, `RevenueSnapshotList`, `RevenueSnapshotOut`, `RotateRequest`, `ScheduleRequest`, `SocialPostCreate`, `SocialPostList`, `SocialPostOut`, `TokenRequest`, `ValidationError`
