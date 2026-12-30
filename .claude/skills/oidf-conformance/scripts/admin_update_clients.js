// Log in to the AuthGlow SPA as demo admin and patch conformance clients:
// require_pkce=false (needed for OIDF Basic OP profile non-PKCE tests).
const fs = require('fs');
const path = require('path');
let chromium;
for (const candidate of [
  'playwright',
  path.resolve(__dirname, '../../../../frontend/node_modules/playwright'),
]) {
  try { ({ chromium } = require(candidate)); break; } catch (e) { /* try next */ }
}
if (!chromium) throw new Error('playwright not found: run `npm ci` in frontend/');

(async () => {
  const [, , base, email, password, clientsFile] = process.argv;
  const clients = JSON.parse(fs.readFileSync(clientsFile, 'utf8'));
  const browser = await chromium.launch({
    headless: true,
    channel: 'chromium',
    args: ['--host-resolver-rules=MAP authglow 127.0.0.1, MAP localhost.emobix.co.uk 127.0.0.1', '--unsafely-treat-insecure-origin-as-secure=http://authglow:8080', '--no-sandbox'],
  });
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  const page = await context.newPage();
  page.on('console', (m) => { if (m.type() === 'error') console.log('PAGE ERR', m.text().slice(0, 200)); });

  await page.goto(base + '/auth/login', { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(800);
  // Click "Sign in with AuthGlow" to start the first-party authorize flow
  await page.click('[data-testid="login-submit"]');
  await page.waitForSelector('#oauth-email', { timeout: 15000 });
  await page.fill('#oauth-email', email);
  await page.fill('#oauth-password', password);
  await page.click('button.login-btn');
  // wait until we are back on the app (dashboard or auth callback)
  await page.waitForFunction(() => !location.pathname.startsWith('/oauth2/authorize'), null, { timeout: 20000 }).catch(() => {});
  await page.waitForTimeout(1500);
  console.log('after login url:', page.url());

  const result = await page.evaluate(async (ids) => {
    const out = [];
    let csrf = null;
    async function getCsrf() {
      if (csrf) return csrf;
      const r = await fetch('/api/oauth2/csrf-token', { credentials: 'include' });
      const j = await r.json();
      csrf = j.csrf_token;
      return csrf;
    }
    for (const id of ids) {
      const token = await getCsrf();
      const r = await fetch('/api/oauth-clients/' + id, {
        method: 'PUT',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': token },
        body: JSON.stringify({ require_pkce: false }),
      });
      const text = await r.text();
      out.push({ id, status: r.status, body: text.slice(0, 200) });
    }
    return out;
  }, clients.map((c) => c.client_id));
  console.log(JSON.stringify(result, null, 1));
  await browser.close();
})().catch((e) => { console.error('FATAL', e); process.exit(1); });


