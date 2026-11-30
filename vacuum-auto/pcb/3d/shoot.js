const http = require('http'), fs = require('fs'), path = require('path'); const { chromium } = require('playwright');
const root = process.env.RENDER_DIR || __dirname, types = { '.html': 'text/html', '.js': 'text/javascript', '.png': 'image/png', '.glb': 'model/gltf-binary' };
const srv = http.createServer((q, s) => { const f = path.join(root, decodeURIComponent(q.url.split('?')[0]));
  fs.readFile(f, (e, d) => { if (e) { s.writeHead(404); s.end(); return; } s.writeHead(200, { 'Content-Type': types[path.extname(f)] || 'application/octet-stream' }); s.end(d); }); });
srv.listen(8765, async () => {
  const b = await chromium.launch({ args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  for (const v of process.argv.slice(2)) {
    const p = await b.newPage({ viewport: { width: 1600, height: 1200 }, deviceScaleFactor: 2 });
    p.on('console', m => console.log(v, m.text())); p.on('pageerror', e => console.log('ERR', e.message));
    await p.goto(`http://localhost:8765/render.html?view=${v}`);
    await p.waitForFunction('window.done === true', null, { timeout: 180000 }); await p.waitForTimeout(500);
    await p.screenshot({ path: `${root}/3d-${v}.png` }); await p.close();
  }
  await b.close(); srv.close();
});
