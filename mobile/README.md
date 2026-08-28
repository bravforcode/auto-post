# Mobile — Capacitor Wrapper

**Framework:** Capacitor 6 (chosen via ADR-007). Wraps the existing Vite build (`frontend/dist`) in a native shell. No rewrite.

## Why Capacitor (1 week) over React Native (3 weeks)

- 100% reuse of `frontend/src` (React 18, TS, Tailwind, RBAC, i18n, 21 tests).
- Single codebase: `bun run build` produces `dist/` for both web and mobile.
- Native plugins via `@capacitor/*` for camera/push/status-bar without forking UI.

See `docs/adr/ADR-007-mobile-framework-choice.md` for full analysis.

## Prerequisites

- Node 20+ / Bun 1.3+
- **Android:** Android Studio + SDK 34, `ANDROID_HOME` set
- **iOS:** Xcode 15+ (macOS only), CocoaPods (`brew install cocoapods`)

## First-time Setup (one-time)

```bash
cd frontend
bun add @capacitor/core @capacitor/cli @capacitor/android @capacitor/ios

# Generate native shells (creates mobile/android and mobile/ios)
npx cap add android
npx cap add ios

# Build web + sync to native
bun run build
npx cap sync
```

`npx cap sync` copies `dist/` into `android/app/src/main/assets/public` and `ios/App/public`, and installs native plugins.

## Daily Dev Loop

```bash
# 1. Web dev (hot reload)
cd frontend && bun run dev
# Capacitor can point at Vite dev server for live reload:
# Uncomment `server.url` in capacitor.config.ts -> http://10.0.2.2:5173 (Android emulator)

# 2. Native dev
npx cap sync          # after any src/ change
npx cap open android  # opens Android Studio
npx cap open ios      # opens Xcode (macOS)

# 3. Build for store
bun run build
npx cap sync
# Android: Build -> Generate Signed Bundle / APK in Android Studio
# iOS: Product -> Archive in Xcode
```

## Scripts (added to frontend/package.json)

| Script | What |
|--------|------|
| `bun run mobile:build` | `vite build` + `cap sync` |
| `bun run mobile:sync` | `cap sync` only |
| `bun run mobile:open:android` | `cap open android` |
| `bun run mobile:open:ios` | `cap open ios` |

## Push Notifications (approved -> published flow)

1. **Backend:** When article status flips to `published`, enqueue FCM via `backend/app/push.py` (uses `FCM_SERVER_KEY` env, skips if empty).
2. **Mobile:** App registers FCM token on launch (`PushNotifications.requestPermissions()`), sends token to `POST /api/v1/push/token` (to be added).
3. **Flow:** `approve -> publish -> FCM -> device` (verified via `POST /api/v1/push/test` in dev).

Until FCM is wired, push is mocked: `POST /api/v1/push/test` logs to `structlog` and returns 200.

## Deep Links

- `autopost://article/{id}` -> opens ArticlesTab with that article focused
- `autopost://reels/{id}` -> opens ReelsTab
- Configured via `android/app/src/main/AndroidManifest.xml` intent-filter and `ios/App/App/Info.plist` CFBundleURLSchemes

## Testing

- **Web tests:** `bun test` (21 tests) — shared with mobile, no extra suite needed for v1.
- **Native smoke:** `npx cap sync && npx cap open android` -> launch emulator, verify splash + webDir loads + tabs switch.
- **E2E on device:** Playwright can't drive WebView; use Appium or manual QA for v1. Future: `frontend/tests/e2e/mobile_*.cjs` via WebDriver.

## Troubleshooting

- **`cap sync` says webDir missing:** Run `bun run build` first (creates `dist/`).
- **Android emulator can't reach Vite dev:** Use `10.0.2.2:5173` not `localhost` (emulator's host loopback).
- **iOS build fails on pod install:** `cd ios/App && pod install --repo-update`
- **Status bar overlaps content:** `index.css` already uses `env(safe-area-inset-top)`; verify `capacitor.config.ts` has `contentInset: 'always'`.

## Not Committed

`mobile/android` and `mobile/ios` are **not** committed until native SDK is available on CI. They are generated via `npx cap add` and contain platform-specific Gradle/Xcode files. The wrapper itself (`capacitor.config.ts`) is committed.
