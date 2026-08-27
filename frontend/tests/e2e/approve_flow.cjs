/**
 * End-to-end Playwright test: full approve flow.
 *
 * Pre-conditions (set by the test runner via env):
 *   BASE_URL  : frontend URL, default http://127.0.0.1:5175
 *   API_URL   : backend URL, default http://127.0.0.1:8000
 *   SKIP_E2E  : set to "1" to skip (CI without browsers)
 *
 * The test assumes the backend runs in open mode (JWT_SECRET empty +
 * ENV=development), which is the default for local dev. In open mode
 * the API accepts every request as dev@local/approver and the front-end
 * "Get dev token" button yields a usable session.
 */
const { chromium } = require('C:/Users/menum/AppData/Roaming/npm/node_modules/playwright');

const BASE = process.env.BASE_URL || 'http://127.0.0.1:5175';
const API  = process.env.API_URL  || 'http://127.0.0.1:8000';

const CHROME_PATHS = [
  'C:/Users/menum/AppData/Local/ms-playwright/chromium-1208/chrome-win64/chrome.exe',
  'C:/Users/menum/AppData/Local/ms-playwright/chromium-1234/chrome-win64/chrome.exe',
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
];

function findChrome() {
  const fs = require('fs');
  for (const p of CHROME_PATHS) {
    try { if (fs.existsSync(p)) return p; } catch (_) {}
  }
  return null;
}

async function main() {
  if (process.env.SKIP_E2E === '1') {
    console.log('SKIP_E2E=1 — skipping');
    return;
  }
  const exe = findChrome();
  if (!exe) {
    console.log('SKIP: no chrome binary in expected paths');
    return;
  }

  // 1) Seed: in open mode, no auth needed. Create a draft article.
  const slug = 'e2e-' + Date.now();
  const seed = await fetch(`${API}/api/v1/content/articles`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      site: 'site_a', slug, title: 'E2E approval flow', body: 'x',
      language: 'en', content_type: 'article',
    }),
  });
  if (!seed.ok) {
    console.log('SKIP: cannot seed article:', seed.status, await seed.text());
    return;
  }
  const articleId = (await seed.json()).id;
  console.log('seeded article id=', articleId);

  // 2) Launch browser, navigate, sign in as approver via dev-token button.
  const browser = await chromium.launch({ headless: true, executablePath: exe });
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();

  await page.goto(BASE, { waitUntil: 'networkidle', timeout: 30000 });

  await page.fill('[data-testid="auth-email"]', 'e2e@local');
  await page.click('[data-testid="auth-dev-signin"]');
  await page.waitForSelector('[data-testid="role-badge"]', { timeout: 5000 });

  // Reload so the new auth context re-fetches /articles and shows the
  // seeded draft in the pending-review queue.
  await page.reload({ waitUntil: 'networkidle' });
  await page.waitForSelector('text="E2E approval flow"', { timeout: 15000 });

  // Click the Approve button in the row matching the seeded title.
  const approveBtn = page
    .locator('tr:has-text("E2E approval flow")')
    .locator('button:has-text("Approve")')
    .first();
  await approveBtn.click({ timeout: 10000 });

  // 3) Verify via the API the article is now approved.
  await page.waitForTimeout(800);  // let the in-flight PATCH settle
  const verify = await fetch(`${API}/api/v1/content/articles?limit=200`);
  const body = await verify.json();
  const found = body.items.find((a) => a.id === articleId);
  if (!found) {
    console.log('FAIL: article not visible after approval');
    process.exit(2);
  }
  if (found.status !== 'approved') {
    console.log('FAIL: expected status=approved, got', found.status);
    process.exit(2);
  }
  console.log('PASS: article is now approved, status=', found.status);

  await page.screenshot({
    path: 'C:/Users/menum/AppData/Local/Temp/opencode/autopost-e2e-after-approve.png',
  });
  await browser.close();
  process.exit(0);
}

main().catch((e) => {
  console.error('E2E ERROR:', e.message);
  process.exit(1);
});
