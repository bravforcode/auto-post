# Auto-Post API Reference

> Generated from `docs/openapi.json` (FastAPI `app.openapi()`) on 2026-08-29 by `scripts/export_openapi.py`. Do not edit by hand — regenerate instead.

- **Title:** Auto-Post API  
- **Version:** 1.0.0-standalone  
- **Paths:** 30

## Authentication

JWT Bearer tokens use `Authorization: Bearer <token>` and carry an approved
`viewer`, `editor`, or `approver` role. The token must also contain non-empty
`sub` and `jti` identity/lifecycle claims plus a valid future `exp` claim.

| Mode | Condition | Behavior |
|---|---|---|
| **Open (dev only)** | `ENV=development`, `TENANT_MODE=single`, and `JWT_SECRET` empty | Every request acts as `approver` (`dev@local`). Loud warning at boot. |
| **Strict** | A valid raw `JWT_SECRET` or `JWT_SECRET_FILE` is configured | Bearer JWT required; role and tenant come from verified claims. |
| **Refused** | Non-development, multi-tenant, or invalid non-empty secret configuration | Startup and token decoding fail closed. |

JWT secret input is raw: at least 32 UTF-8 bytes, printable ASCII only. Any
ASCII/Unicode whitespace, control/format character, comma, separator, or
ambiguous material is rejected. File-backed secrets must not be trimmed or
given a trailing newline.

## Tenant isolation

`TENANT_MODE` is authoritative and must be explicitly set to `single` or
`multi` outside local development. In single mode, legacy rows may keep a NULL
`tenant_id`. In multi mode, every authenticated user and business row must have
the matching tenant claim; scoped ORM reads, inserts, queued tasks, and AI cost
guards fail closed when context is missing or mismatched.

`ENABLE_TENANT_SCOPING` is deprecated compatibility input for old development
callers only. It must not replace an explicit mode in staging or production.
Multi-tenant system maintenance additionally requires an explicit
`DEFAULT_TENANT_ID`; ordinary user jobs may never inherit it.

## Conventions

- Base URL: `/api/v1` (except `/healthz`).
- Status flow: `pending → processing → draft → review → approved → published`; `archived` / `failed` terminal.
- Publish/schedule reject anything not `approved` (409).
- Uniform errors across guarded routes: `401` missing/invalid Bearer, `403` wrong role, `404` unknown id, `409` invalid status transition, `422` validation failure.
- Broker-down dispatch degrades gracefully: async triggers return `202` with `{"status": "queued_stored", "dispatched": false}` instead of failing.
- Naive ISO datetimes (no timezone) are interpreted as UTC.
- A `public` route is one with no authentication dependency; keyword reads are not public.

## System

| Method | Path | Auth | Request body | Success codes | Response schema |
|---|---|---|---|---|---|
| `POST` | `/api/v1/auth/logout` | any authenticated role | `—` | 200 | `—` |
| `POST` | `/api/v1/auth/revoke` | any authenticated role | `—` | 200 | `—` |
| `POST` | `/api/v1/auth/rotate` | role: approver | `RotateRequest` | 200, 422 | `HTTPValidationError` |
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
| `GET` | `/api/v1/content/keywords` | role: approver|editor|viewer | `—` | 200, 422 | `ContentKeywordList` |
| `POST` | `/api/v1/content/keywords` | role: approver|editor | `ContentKeywordCreate` | 201, 422 | `ContentKeywordOut` |
| `POST` | `/api/v1/content/keywords/batch` | role: approver|editor | `—` | 201, 422 | `HTTPValidationError` |
| `GET` | `/api/v1/content/keywords/{keyword_id}` | role: approver|editor|viewer | `—` | 200, 422 | `ContentKeywordOut` |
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
