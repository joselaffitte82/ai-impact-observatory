// Renders the LinkedIn image for a monthly brief: node tools/render_card.js 2026-12
// Output: brief/<month>.png (1200x627 at 2x). Uses the pre-installed Playwright/Chromium.
const path = require('path');
const { chromium } = require('playwright');
const month = process.argv[2];
if (!/^\d{4}-\d{2}$/.test(month || '')) { console.error('usage: node tools/render_card.js YYYY-MM'); process.exit(1); }
(async () => {
  const root = path.resolve(__dirname, '..');
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1200, height: 627 }, deviceScaleFactor: 2, colorScheme: 'dark' });
  const errs = []; p.on('pageerror', e => errs.push(e.message));
  await p.goto('file://' + path.join(root, 'dashboard', 'index.html') + '#card-' + month);
  await p.waitForTimeout(800);
  const out = path.join(root, 'brief', month + '.png');
  await p.screenshot({ path: out, clip: { x: 0, y: 0, width: 1200, height: 627 } });
  await b.close();
  if (errs.length) { console.error('page errors:', errs); process.exit(2); }
  console.log(out);
})();
