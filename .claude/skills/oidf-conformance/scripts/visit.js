// Drive the AuthGlow authorize page in Chromium for an OIDF suite browser interaction.
// Usage: node visit.js <url> <email> <password> <stateFile> [--clear] [--no-login] [--no-consent-remember]
const path = require('path');
const fs = require('fs');
let chromium;
for (const candidate of [
  'playwright',
  path.resolve(__dirname, '../../../../frontend/node_modules/playwright'),
]) {
  try { ({ chromium } = require(candidate)); break; } catch (e) { /* try next */ }
}
if (!chromium) throw new Error('playwright not found: run `npm ci` in frontend/');

(async () => {
  const [, , url, email, password, stateFile, ...flags] = process.argv;
  const clear = flags.includes('--clear');
  const noLogin = flags.includes('--no-login');
  const noRemember = flags.includes('--no-consent-remember');

  const browser = await chromium.launch({
    headless: true,
    channel: 'chromium',
    args: [
      '--host-resolver-rules=MAP localhost.emobix.co.uk 127.0.0.1, MAP authglow 127.0.0.1',
      '--unsafely-treat-insecure-origin-as-secure=http://authglow:8080',
      '--no-sandbox',
    ],
  });
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  let hasSavedSession = false;

  if (stateFile && fs.existsSync(stateFile) && !clear) {
    try {
      const state = JSON.parse(fs.readFileSync(stateFile, 'utf8'));
      if (state.cookies && state.cookies.length) {
        await context.addCookies(state.cookies);
        hasSavedSession = true;
      }
    } catch (e) { /* ignore */ }
  } else if (stateFile) {
    try { fs.unlinkSync(stateFile); } catch (e) { /* ignore */ }
  }

  const page = await context.newPage();
  const consoleErrs = [];
  page.on('pageerror', (e) => consoleErrs.push(String(e)));
  page.on('requestfailed', (r) => consoleErrs.push('REQFAIL ' + r.url() + ' ' + (r.failure() && r.failure().errorText)));
  page.on('response', (r) => { if (r.status() >= 400) consoleErrs.push('HTTP ' + r.status() + ' ' + r.url()); });

  let lastUrl = '';

  // Intercept navigation to the suite callback so we can capture the callback URL reliably.
  let callbackUrl = null;
  page.on('request', (req) => {
    const u = req.url();
    if (u.startsWith('https://localhost.emobix.co.uk:8443/test/a/')) {
      callbackUrl = u;
    }
  });

  async function snapshot() {
    return await page.evaluate(() => ({
      url: location.href,
      title: document.title,
      text: (document.body && document.body.innerText || '').slice(0, 600),
      hasEmail: !!document.querySelector('#oauth-email'),
      hasConsent: !!document.querySelector('.consent-approve-btn'),
    })).catch(() => null);
  }

  try {
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 30000 });
  } catch (e) {
    // navigation may abort when jumping to callback; still inspect
  }

  const timeoutMs = parseInt(process.env.VISIT_TIMEOUT_MS || '25000', 10);
  const deadline = Date.now() + timeoutMs;
  let loggedIn = false;
  let consented = false;
  let lastAction = '';
  let emailSeenAt = 0;

  while (Date.now() < deadline) {
    if (callbackUrl || page.url().startsWith('https://localhost.emobix.co.uk:8443/test/a/')) {
      break;
    }
    let info = await snapshot();
    if (!info) { await page.waitForTimeout(300); continue; }
    if (info.url.startsWith('https://localhost.emobix.co.uk:8443/test/a/')) {
      callbackUrl = info.url;
      break;
    }
    if (info.hasEmail && !noLogin && !loggedIn) {
      if (!emailSeenAt) emailSeenAt = Date.now();
      // When a saved session exists the SPA auto-completes via its session
      // cookie; give it a moment before falling back to form login.
      if (hasSavedSession && Date.now() - emailSeenAt < 1500) {
        lastAction = 'wait-session';
        await page.waitForTimeout(300);
        continue;
      }
      try {
        await page.fill('#oauth-email', email);
        await page.fill('#oauth-password', password);
        await page.click('button.login-btn');
      } catch (e) { consoleErrs.push('login-click: ' + String(e).slice(0, 120)); }
      loggedIn = true;
      lastAction = 'login';
    } else if (info.hasConsent && !consented) {
      if (!noRemember) {
        try {
          const cb = await page.$('.consent-card input[type="checkbox"]');
          if (cb) await cb.check();
        } catch (e) { /* ignore */ }
      }
      try {
        await page.click('.consent-approve-btn');
      } catch (e) { consoleErrs.push('consent-click: ' + String(e).slice(0, 120)); }
      consented = true;
      lastAction = 'consent';
    } else {
      lastAction = 'wait';
    }
    await page.waitForTimeout(400);
  }

  const finalUrl = callbackUrl || page.url();
  const info = await snapshot();
  console.log(JSON.stringify({
    action: lastAction,
    loggedIn,
    consented,
    callbackUrl,
    finalUrl,
    pageInfo: info,
    errors: consoleErrs.slice(0, 15),
  }, null, 1));

  if (stateFile) {
    const state = await context.storageState();
    fs.writeFileSync(stateFile, JSON.stringify(state, null, 1));
  }
  await browser.close();
})().catch((e) => { console.error('FATAL', e); process.exit(1); });


