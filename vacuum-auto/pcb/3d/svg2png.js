const { chromium } = require('playwright'); const fs = require('fs');
const D = process.env.RENDER_DIR || __dirname;
(async () => {
  const b = await chromium.launch(); const vb = fs.readFileSync(`${D}/${process.argv[2]}.svg`, 'utf8').match(/viewBox="[\d.]+ [\d.]+ ([\d.]+) ([\d.]+)"/);
  const W = 2002, H = Math.round(2002 * vb[2] / vb[1]);
  for (const n of process.argv.slice(2)) {
    const p = await b.newPage({ viewport: { width: W, height: H } });
    fs.writeFileSync(`${D}/${n}.html`, `<html><body style="margin:0;background:#fff"><img src="file://${D}/${n}.svg" style="width:${W}px;height:${H}px;display:block"></body></html>`);
    await p.goto(`file://${D}/${n}.html`); await p.waitForTimeout(300);
    await p.screenshot({ path: `${D}/${n}.png` }); await p.close();
  }
  await b.close();
})();
