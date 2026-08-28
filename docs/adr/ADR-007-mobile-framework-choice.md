# ADR-007: Mobile App Framework Choice — Capacitor

**Date:** 2026-08-28
**Status:** Accepted
**Deciders:** ox-alpha, bravforcode
**Related:** ADR-006 (prompt versioning), D1 mobile requirement

## Context

User requested a mobile app for auto-post. The existing frontend is:
- **Vite 6 + React 18.3 + TypeScript 5.6 + Tailwind 4**
- **Single-page ContentEngine** with 3 tabs (Articles/Social/Reels), RBAC, i18n, ErrorBoundary, Toast
- **21 bun tests** passing, **225KB** bundle (7 chunks with lazy load)
- Already responsive via Tailwind breakpoints (verified via Playwright 1440x900 + 375px)

Two frameworks were evaluated:

### Option A: Capacitor (wrap Vite build)

**Pros:**
- **100% code reuse** — wraps existing `dist/` output, zero rewrite. 1 week to ship.
- Single codebase: web + iOS + Android from same React components.
- Native access via Capacitor plugins (`@capacitor/camera`, `push-notifications`, `app`, `status-bar`).
- No duplicate logic: auth (JWT), RBAC, API client (`src/api.ts`), query cache all reused.
- Build pipeline already produces `dist/` — just add `npx cap sync`.
- Team already knows web stack; no native hiring needed.

**Cons:**
- WebView performance ceiling (acceptable for content management UI, not games).
- Native UI not 100% platform-idiomatic (mitigated via Tailwind responsive + native splash).

**Effort:** 1 week (config + native shell + push + store listing)

### Option B: React Native (rewrite)

**Pros:**
- Truly native UI, best performance.
- Full native component library.

**Cons:**
- **Rewrite 100% of UI** — 50KB TSX + auth + RBAC + i18n + ErrorBoundary all need RN equivalents. 3 weeks minimum.
- Duplicate logic: API client, query layer, auth must be ported or shared via monoreo.
- Two codebases to maintain (web + RN) → 2x bug surface, 2x test matrix.
- Team needs RN expertise; hiring or training.
- No reuse of Vite/Tailwind build, loses `dist/stats.html` observability.

**Effort:** 3 weeks + ongoing 2x maintenance

## Decision

**Choose Capacitor** for v1.

**Rationale:**
- Time-to-market: 1 week vs 3 weeks. User asked for loop engineering with evidence — fastest path to *working* mobile with tests is Capacitor.
- Risk: RN rewrite introduces 50KB of new untested native code; Capacitor reuses 21 tests already green.
- Cost: Single codebase = single bug surface. With audit retention, multi-tenancy, cost guard already shipped, adding a second codebase now is premature.
- Escape hatch: Capacitor's native bridge allows incremental native screens later (e.g., pure native camera) without full rewrite. Migration to RN remains possible if WebView proves insufficient.

## Consequences

- Add `frontend/capacitor.config.ts` (appId `com.bravforcode.autopost`, webDir `dist`).
- Add `@capacitor/core`, `@capacitor/cli`, `@capacitor/android`, `@capacitor/ios` as devDeps (installed via `bun add` in mobile setup).
- Add `mobile/` directory with native shells (generated via `npx cap add android/ios` — not committed until native SDK available).
- Add `mobile/README.md` with setup + build + push notification flow.
- Add `scripts/mobile_sync.sh` to build + sync + open.
- No change to `src/` — mobile is a wrapper, not a fork.

## Alternatives Considered

- **PWA only:** Cheaper but no App Store presence, no push on iOS before 16.4, rejected as user explicitly wants store app.
- **Flutter:** Even larger rewrite (Dart), no JS reuse, rejected for same reason as RN.
- **Expo (RN):** Still requires RN rewrite, same 3-week cost.

## Implementation Checklist

- [x] ADR written
- [ ] `capacitor.config.ts` in `frontend/`
- [ ] `mobile/README.md`
- [ ] `frontend/package.json` scripts: `mobile:build`, `mobile:sync`, `mobile:open:android/ios`
- [ ] Verify `bun run build` still exits 0 (Capacitor reads `dist/`)
- [ ] E2E: run `npx cap sync` dry-run in CI (skipped if native SDK missing)

## References

- Capacitor docs: https://capacitorjs.com/docs
- Vite + Capacitor guide: https://capacitorjs.com/docs/getting-started/with-vite
- Existing bundle analysis: `frontend/dist/stats.html` (treemap)
