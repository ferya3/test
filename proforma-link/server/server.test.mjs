import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { loadConfig, createApp, normalizeMobile, sendSms, endOfTehranDay, newToken } from './server.mjs';

const KEY = 'k'.repeat(40);
const PDF = Buffer.from('%PDF-1.4\n% test\n');

async function start(env = {}, opts = {}) {
  const dataDir = await mkdtemp(path.join(tmpdir(), 'pf-'));
  const cfg = loadConfig({ UPLOAD_KEY: KEY, DATA_DIR: dataDir, SMS_MODE: 'dry-run', PUBLIC_URL: 'https://invoice.example.com', ...env });
  const app = await createApp(cfg, opts);
  await new Promise((r) => app.server.listen(0, r));
  const base = `http://127.0.0.1:${app.server.address().port}`;
  return {
    base, app, cfg,
    async close() { app.server.close(); await rm(dataDir, { recursive: true, force: true }); },
  };
}

function upload(base, { key = KEY, name = 'شاکر', mobile = '09121234567', body = PDF } = {}) {
  return fetch(`${base}/api/upload`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${key}`, 'X-Customer-Name': encodeURIComponent(name), 'X-Mobile': mobile, 'Content-Type': 'application/pdf' },
    body,
  });
}

test('normalizeMobile', () => {
  assert.equal(normalizeMobile('۰۹۱۲۱۲۳۴۵۶۷'), '09121234567');
  assert.equal(normalizeMobile('+989121234567'), '09121234567');
  assert.equal(normalizeMobile('00989121234567'), '09121234567');
  assert.equal(normalizeMobile('9121234567'), '09121234567');
  assert.equal(normalizeMobile('0912 123 4567'), '09121234567');
  assert.equal(normalizeMobile('02112345678'), null);
  assert.equal(normalizeMobile(''), null);
});

test('config rejects a short key', () => {
  assert.throws(() => loadConfig({ UPLOAD_KEY: 'short', SMS_MODE: 'dry-run' }));
});

test('upload → view → file, then expiry', async () => {
  let t = Date.now();
  const s = await start({}, { now: () => t });
  try {
    const r = await upload(s.base);
    assert.equal(r.status, 200);
    const j = await r.json();
    assert.ok(j.ok);
    assert.match(j.url, /^https:\/\/invoice\.example\.com\/p\/[A-Za-z0-9]{22}\.pdf$/);

    const direct = await fetch(`${s.base}/p/${j.token}.pdf`);
    assert.equal(direct.status, 200);
    assert.equal(direct.headers.get('content-type'), 'application/pdf');
    assert.deepEqual(Buffer.from(await direct.arrayBuffer()), PDF);

    const v = await fetch(`${s.base}/p/${j.token}`);
    assert.equal(v.status, 200);
    assert.equal(v.headers.get('x-robots-tag'), 'noindex, nofollow');
    assert.match(await v.text(), /پیش‌فاکتور شاکر/);

    const f = await fetch(`${s.base}/p/${j.token}/file`);
    assert.equal(f.status, 200);
    assert.equal(f.headers.get('content-type'), 'application/pdf');
    assert.deepEqual(Buffer.from(await f.arrayBuffer()), PDF);

    t += 4 * 86400000; // بعد از ۳ روز
    assert.equal((await fetch(`${s.base}/p/${j.token}`)).status, 410);
    assert.equal(await s.app.cleanup(), 1);
    assert.equal((await fetch(`${s.base}/p/${j.token}`)).status, 404);
  } finally { await s.close(); }
});

test('upload rejects a wrong key, a non-PDF and a bad mobile', async () => {
  const s = await start();
  try {
    assert.equal((await upload(s.base, { key: 'x'.repeat(40) })).status, 401);
    assert.equal((await upload(s.base, { body: Buffer.from('hello') })).status, 400);
    assert.equal((await upload(s.base, { mobile: '123' })).status, 400);
  } finally { await s.close(); }
});

test('unknown and malformed tokens are 404', async () => {
  const s = await start();
  try {
    assert.equal((await fetch(`${s.base}/p/abc`)).status, 404);
    assert.equal((await fetch(`${s.base}/p/${'A'.repeat(43)}`)).status, 404);
    assert.equal((await fetch(`${s.base}/p/..%2F..%2Fetc`)).status, 404);
  } finally { await s.close(); }
});

test('revoke removes the link', async () => {
  const s = await start();
  try {
    const j = await (await upload(s.base)).json();
    const bad = await fetch(`${s.base}/api/revoke/${j.token}`, { method: 'POST', headers: { Authorization: 'Bearer nope' } });
    assert.equal(bad.status, 401);
    const ok = await fetch(`${s.base}/api/revoke/${j.token}`, { method: 'POST', headers: { Authorization: `Bearer ${KEY}` } });
    assert.equal(ok.status, 200);
    assert.equal((await fetch(`${s.base}/p/${j.token}`)).status, 404);
  } finally { await s.close(); }
});

test('a failed SMS drops the link and reports 502', async () => {
  const fakeFetch = async () => new Response('Invalid username', { status: 200 });
  const s = await start({ SMS_MODE: 'afe', SMS_USERNAME: 'u', SMS_PASSWORD: 'p', SMS_SENDER: '1000' }, { fetchImpl: fakeFetch });
  try {
    const r = await upload(s.base);
    assert.equal(r.status, 502);
    assert.equal((await s.app.cleanup()), 0); // چیزی ذخیره نمانده
  } finally { await s.close(); }
});

test('sendSms sends the wide.ir query and accepts a numeric id', async () => {
  let called;
  const cfg = loadConfig({ UPLOAD_KEY: KEY, SMS_USERNAME: 'u', SMS_PASSWORD: 'p', SMS_SENDER: '3000', DATA_DIR: tmpdir() });
  const r = await sendSms(cfg, '09121234567', 'سلام', async (url) => { called = new URL(url); return new Response('123456789'); });
  assert.ok(r.ok);
  assert.equal(called.host, 'www.wide.ir');
  assert.equal(called.searchParams.get('Mobile'), '09121234567');
  assert.equal(called.searchParams.get('SMS'), 'سلام');
});

test('endOfTehranDay', () => {
  // 2026-12-19 10:00 UTC = 13:30 Tehran → ends 2026-12-19 23:59:59 Tehran = 20:29:59 UTC
  assert.equal(new Date(endOfTehranDay(Date.UTC(2026, 11, 19, 10, 0))).toISOString(), '2026-12-19T20:29:59.000Z');
  // 21:00 UTC = 00:30 next day in Tehran → ends 2026-12-20 20:29:59 UTC
  assert.equal(new Date(endOfTehranDay(Date.UTC(2026, 11, 19, 21, 0))).toISOString(), '2026-12-20T20:29:59.000Z');
});

test('LINK_UNTIL=day-end expires the link and file at the end of the Tehran day', async () => {
  let t = Date.UTC(2026, 11, 19, 10, 0);
  const s = await start({ LINK_UNTIL: 'day-end' }, { now: () => t });
  try {
    const j = await (await upload(s.base)).json();
    assert.equal(new Date(j.expiresAt).toISOString(), '2026-12-19T20:29:59.000Z');
    t = Date.UTC(2026, 11, 19, 20, 0);
    assert.equal((await fetch(`${s.base}/p/${j.token}`)).status, 200);
    t = Date.UTC(2026, 11, 19, 20, 31);
    assert.equal((await fetch(`${s.base}/p/${j.token}`)).status, 410);
    assert.equal(await s.app.cleanup(), 1);
  } finally { await s.close(); }
});

test('SMS text puts the link on its own line and ends with the opt-out', async () => {
  let sent;
  const fakeFetch = async (url) => { sent = new URL(url).searchParams.get('SMS'); return new Response('Send Successfully'); };
  const s = await start({ SMS_MODE: 'afe', SMS_USERNAME: 'u', SMS_PASSWORD: 'p', SMS_SENDER: '1000' }, { fetchImpl: fakeFetch });
  try {
    const j = await (await upload(s.base)).json();
    const lines = sent.split('\n');
    assert.ok(lines.includes(j.url));
    assert.ok(j.url.endsWith('.pdf'));
    const i = lines.indexOf(j.url);
    assert.equal(lines[i - 1], '');
    assert.equal(lines[i + 1], '');
    assert.equal(lines.at(-1), 'لغو 11');
  } finally { await s.close(); }
});

test('SMS_TEMPLATE from an env file turns \\n into new lines', () => {
  const cfg = loadConfig({ UPLOAD_KEY: KEY, SMS_MODE: 'dry-run', SMS_TEMPLATE: 'a\\n{url}\\nلغو 11' });
  assert.equal(cfg.smsTemplate, 'a\n{url}\nلغو 11');
});

test('tokens are 22 letters and digits, all different', () => {
  const seen = new Set();
  for (let i = 0; i < 2000; i++) { const k = newToken(); assert.match(k, /^[A-Za-z0-9]{22}$/); seen.add(k); }
  assert.equal(seen.size, 2000);
});

test('default link lifetime is 3 days', async () => {
  let t = Date.now();
  const s = await start({}, { now: () => t });
  try {
    const j = await (await upload(s.base)).json();
    assert.equal(j.expiresAt - t, 3 * 86400000);
  } finally { await s.close(); }
});

test('LINK_BASE puts the SMS link on another host and path', async () => {
  const s = await start({ LINK_BASE: 'https://kiyanbehsaz.com/pf/' });
  try {
    const j = await (await upload(s.base)).json();
    assert.match(j.url, /^https:\/\/kiyanbehsaz\.com\/pf\/[A-Za-z0-9]{22}\.pdf$/);
  } finally { await s.close(); }
});
