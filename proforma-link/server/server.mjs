// سرویس لینک پیش‌فاکتور (invoice.kiyanbehsaz.com)
//
// کار این سرویس:
//   ۱) دریافت PDF پیش‌فاکتور از کامپیوتر حسابداری (فقط با کلید UPLOAD_KEY)
//   ۲) ساخت لینک تصادفی و زمان‌دار و ارسال آن با پیامک واید (wide.ir / afe.ir)
//   ۳) نمایش PDF به مشتری تا زمان انقضا و پاک کردن خودکار آن بعد از انقضا
//
// بدون هیچ وابستگی خارجی؛ فقط Node.js 22.

import http from 'node:http';
import { randomBytes, timingSafeEqual, createHash } from 'node:crypto';
import { mkdir, readFile, writeFile, readdir, rm, rename, appendFile } from 'node:fs/promises';
import path from 'node:path';

export const VERSION = '2026-12-19.5';

// ---------------------------------------------------------------------------
// تنظیمات (از متغیرهای محیطی)
// ---------------------------------------------------------------------------
export function loadConfig(env = process.env) {
  const cfg = {
    port: Number(env.PORT || 3100),
    dataDir: env.DATA_DIR || path.resolve('data'),
    publicUrl: (env.PUBLIC_URL || 'https://invoice.kiyanbehsaz.com').replace(/\/+$/, ''),
    // آدرس پایه‌ی لینک پیامک؛ مثلاً https://kiyanbehsaz.com/pf (nginx سایت اصلی /pf/ را به /p/ همین سرویس می‌فرستد)
    linkBase: (env.LINK_BASE || '').replace(/\/+$/, ''),
    uploadKey: env.UPLOAD_KEY || '',
    linkDays: Number(env.LINK_DAYS || 3),
    // day-end: هر لینک در پایان همان روز (به وقت تهران) منقضی و پاک می‌شود؛ days: بعد از LINK_DAYS روز
    linkUntil: env.LINK_UNTIL === 'day-end' ? 'day-end' : 'days',
    maxPdfBytes: Number(env.MAX_PDF_MB || 10) * 1024 * 1024,
    companyName: env.COMPANY_NAME || 'کیان بهساز',
    smsMode: env.SMS_MODE || 'afe', // afe | dry-run
    smsUrls: (env.SMS_URLS || 'https://www.wide.ir/Url/SendSMS.aspx,https://www.afe.ir/Url/SendSMS.aspx')
      .split(',').map((s) => s.trim()).filter(Boolean),
    smsUsername: env.SMS_USERNAME || '',
    smsPassword: env.SMS_PASSWORD || '',
    smsSender: env.SMS_SENDER || '',
    // لینک در خط جدا و با خط خالی قبل و بعد، تا گوشی آن را قابل کلیک تشخیص دهد.
    // در فایل env می‌شود \n نوشت تا خط جدید شود.
    smsTemplate: (env.SMS_TEMPLATE ||
      '{name} عزیز\nپیش‌فاکتور شما از {company} آماده است:\n\n{url}\n\nاعتبار لینک تا {expires}\nلغو 11')
      .replaceAll('\\n', '\n'),
    viewsPerMinute: Number(env.VIEWS_PER_MINUTE || 30),
  };
  if (cfg.uploadKey.length < 32) {
    throw new Error('UPLOAD_KEY باید دست‌کم ۳۲ نویسه باشد (مثلاً: openssl rand -hex 32)');
  }
  if (cfg.smsMode === 'afe' && (!cfg.smsUsername || !cfg.smsPassword || !cfg.smsSender)) {
    throw new Error('SMS_USERNAME، SMS_PASSWORD و SMS_SENDER برای ارسال پیامک لازم است (یا SMS_MODE=dry-run)');
  }
  return cfg;
}

// ---------------------------------------------------------------------------
// ابزارها
// ---------------------------------------------------------------------------
const FA_DIGITS = '۰۱۲۳۴۵۶۷۸۹';
const AR_DIGITS = '٠١٢٣٤٥٦٧٨٩';

/** شماره موبایل را به شکل 09xxxxxxxxx برمی‌گرداند یا null. */
export function normalizeMobile(raw) {
  let s = String(raw ?? '')
    .replace(/[۰-۹]/g, (d) => String(FA_DIGITS.indexOf(d)))
    .replace(/[٠-٩]/g, (d) => String(AR_DIGITS.indexOf(d)))
    .replace(/[\s\-()]/g, '');
  if (s.startsWith('+98')) s = '0' + s.slice(3);
  else if (s.startsWith('0098')) s = '0' + s.slice(4);
  else if (/^98\d{10}$/.test(s)) s = '0' + s.slice(2);
  else if (/^9\d{9}$/.test(s)) s = '0' + s;
  return /^09\d{9}$/.test(s) ? s : null;
}

// توکن فقط حروف و عدد انگلیسی (۲۲ نویسه، حدود ۱۳۰ بیت) تا گوشی‌ها لینک را کامل تشخیص دهند.
// توکن‌های قدیمی ۴۳ نویسه‌ای base64url هم تا انقضایشان پذیرفته می‌شوند.
const TOKEN_RE = /^(?:[A-Za-z0-9]{22}|[A-Za-z0-9_-]{43})$/;
const B62 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789';

export function newToken() {
  let out = '';
  while (out.length < 22) {
    for (const b of randomBytes(32)) {
      if (b < 248 && out.length < 22) out += B62[b % 62]; // 248 = 4×62: بدون سوگیری
    }
  }
  return out;
}

function keyMatches(given, expected) {
  const a = createHash('sha256').update(String(given)).digest();
  const b = createHash('sha256').update(String(expected)).digest();
  return timingSafeEqual(a, b);
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function faDate(ms) {
  return new Intl.DateTimeFormat('fa-IR-u-ca-persian', {
    timeZone: 'Asia/Tehran', year: 'numeric', month: '2-digit', day: '2-digit',
  }).format(new Date(ms));
}

function faDateTime(ms) {
  return new Intl.DateTimeFormat('fa-IR-u-ca-persian', {
    timeZone: 'Asia/Tehran', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
  }).format(new Date(ms));
}

/** پایان روزِ جاری به وقت تهران (UTC+3:30، ایران از ۱۴۰۱ ساعت تابستانی ندارد). */
export function endOfTehranDay(ms) {
  const offset = 3.5 * 3600000;
  const dayStart = Math.floor((ms + offset) / 86400000) * 86400000 - offset;
  return dayStart + 86400000 - 1000; // ۲۳:۵۹:۵۹
}

function readBody(req, limit) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on('data', (c) => {
      size += c.length;
      if (size > limit) {
        reject(Object.assign(new Error('فایل بزرگ‌تر از حد مجاز است'), { status: 413 }));
        req.destroy();
        return;
      }
      chunks.push(c);
    });
    req.on('end', () => resolve(Buffer.concat(chunks)));
    req.on('error', reject);
  });
}

// ---------------------------------------------------------------------------
// ذخیره‌سازی: هر پیش‌فاکتور = <token>.pdf + <token>.json در DATA_DIR/files
// ---------------------------------------------------------------------------
function store(cfg) {
  const dir = path.join(cfg.dataDir, 'files');
  const pdfPath = (t) => path.join(dir, `${t}.pdf`);
  const metaPath = (t) => path.join(dir, `${t}.json`);
  return {
    dir,
    async init() { await mkdir(dir, { recursive: true }); },
    async save(token, pdf, meta) {
      await writeFile(pdfPath(token) + '.tmp', pdf);
      await rename(pdfPath(token) + '.tmp', pdfPath(token));
      await writeFile(metaPath(token), JSON.stringify(meta, null, 2));
    },
    async meta(token) {
      try { return JSON.parse(await readFile(metaPath(token), 'utf8')); } catch { return null; }
    },
    async updateMeta(token, meta) { await writeFile(metaPath(token), JSON.stringify(meta, null, 2)); },
    pdf(token) { return readFile(pdfPath(token)); },
    async remove(token) {
      await rm(pdfPath(token), { force: true });
      await rm(metaPath(token), { force: true });
    },
    async tokens() {
      const names = await readdir(dir).catch(() => []);
      return names.filter((n) => n.endsWith('.json')).map((n) => n.slice(0, -5));
    },
  };
}

async function appendLog(cfg, line) {
  await appendFile(path.join(cfg.dataDir, 'events.log'), `${new Date().toISOString()} ${line}\n`).catch(() => {});
}

// ---------------------------------------------------------------------------
// پیامک واید / عصر فرا ارتباط (همان API که در سامانه فیش حقوقی کار می‌کند)
// ---------------------------------------------------------------------------
export async function sendSms(cfg, mobile, text, fetchImpl = fetch) {
  if (cfg.smsMode === 'dry-run') {
    await appendLog(cfg, `SMS(dry-run) to=${mobile} text=${JSON.stringify(text)}`);
    return { ok: true, detail: 'dry-run' };
  }
  let lastDetail = '';
  for (const base of cfg.smsUrls) {
    const url = `${base}?${new URLSearchParams({
      Username: cfg.smsUsername, Password: cfg.smsPassword, Number: cfg.smsSender, Mobile: mobile, SMS: text,
    })}`;
    try {
      const res = await fetchImpl(url, { signal: AbortSignal.timeout(15000) });
      const body = (await res.text()).trim();
      const status = body.split('<')[0].trim();
      // پنل در صورت موفقیت «send successfully» یا یک شناسه‌ی عددی برمی‌گرداند
      if (/send successfully/i.test(body) || (status !== '' && /^[\d,\s]+$/.test(status))) {
        return { ok: true, detail: status.slice(0, 80) };
      }
      lastDetail = `${new URL(base).host}: HTTP ${res.status} ${status.slice(0, 120)}`;
    } catch (e) {
      lastDetail = `${new URL(base).host}: ${e.message}`;
    }
  }
  return { ok: false, detail: lastDetail };
}

// ---------------------------------------------------------------------------
// صفحه‌ی مشتری
// ---------------------------------------------------------------------------
function page(title, bodyHtml) {
  return `<!DOCTYPE html>
<html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>${escapeHtml(title)}</title>
<style>
  body{margin:0;font-family:Vazirmatn,Tahoma,sans-serif;background:#f4f5f7;color:#1f2328}
  main{max-width:720px;margin:0 auto;padding:24px 16px}
  .card{background:#fff;border-radius:12px;padding:20px;box-shadow:0 1px 3px rgba(0,0,0,.08)}
  h1{font-size:1.25rem;margin:0 0 8px} p{line-height:1.8;margin:6px 0}
  .muted{color:#656d76;font-size:.9rem}
  .btn{display:inline-block;background:#0b5cad;color:#fff;text-decoration:none;padding:12px 20px;border-radius:8px;margin-top:12px}
  iframe{width:100%;height:75vh;border:1px solid #d0d7de;border-radius:8px;margin-top:16px;background:#fff}
</style></head><body><main>${bodyHtml}</main></body></html>`;
}

// ---------------------------------------------------------------------------
// سرور
// ---------------------------------------------------------------------------
export async function createApp(cfg, { fetchImpl = fetch, now = () => Date.now() } = {}) {
  const db = store(cfg);
  await db.init();
  const hits = new Map(); // محدودیت ساده‌ی نرخ مشاهده برای هر IP

  function tooMany(ip) {
    const minute = Math.floor(now() / 60000);
    const k = `${ip}|${minute}`;
    const n = (hits.get(k) || 0) + 1;
    hits.set(k, n);
    if (hits.size > 10000) hits.clear();
    return n > cfg.viewsPerMinute;
  }

  function send(res, status, body, headers = {}) {
    res.writeHead(status, {
      'X-Robots-Tag': 'noindex, nofollow',
      'Referrer-Policy': 'no-referrer',
      'X-Content-Type-Options': 'nosniff',
      'Cache-Control': 'no-store',
      ...headers,
    });
    res.end(body);
  }
  const json = (res, status, obj) => send(res, status, JSON.stringify(obj), { 'Content-Type': 'application/json; charset=utf-8' });
  const html = (res, status, body) => send(res, status, body, {
    'Content-Type': 'text/html; charset=utf-8',
    'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; frame-src 'self'; frame-ancestors 'none'",
  });

  const notFound = (res) => html(res, 404, page('یافت نشد', `<div class="card"><h1>این لینک معتبر نیست</h1>
    <p>لطفاً با ${escapeHtml(cfg.companyName)} تماس بگیرید.</p></div>`));
  const expired = (res) => html(res, 410, page('لینک منقضی شده', `<div class="card"><h1>مهلت این لینک تمام شده است</h1>
    <p>برای دریافت دوباره‌ی پیش‌فاکتور با ${escapeHtml(cfg.companyName)} تماس بگیرید.</p></div>`));

  async function loadValid(token) {
    if (!TOKEN_RE.test(token)) return { state: 'missing' };
    const meta = await db.meta(token);
    if (!meta || meta.revoked) return { state: 'missing' };
    if (meta.expiresAt <= now()) return { state: 'expired', meta };
    return { state: 'ok', meta };
  }

  async function handleUpload(req, res) {
    const auth = req.headers.authorization || '';
    if (!auth.startsWith('Bearer ') || !keyMatches(auth.slice(7), cfg.uploadKey)) {
      await appendLog(cfg, `UPLOAD rejected: bad key from ${req.socket.remoteAddress}`);
      return json(res, 401, { ok: false, error: 'کلید نامعتبر است' });
    }
    let name;
    try { name = decodeURIComponent(String(req.headers['x-customer-name'] || '')).trim(); } catch { name = ''; }
    const mobile = normalizeMobile(req.headers['x-mobile']);
    if (!name || name.length > 120) return json(res, 400, { ok: false, error: 'نام مشتری نامعتبر است' });
    if (!mobile) return json(res, 400, { ok: false, error: 'شماره موبایل نامعتبر است' });

    const pdf = await readBody(req, cfg.maxPdfBytes);
    if (pdf.length < 5 || pdf.subarray(0, 5).toString('latin1') !== '%PDF-') {
      return json(res, 400, { ok: false, error: 'فایل PDF نیست' });
    }

    const token = newToken();
    const createdAt = now();
    const expiresAt = cfg.linkUntil === 'day-end' ? endOfTehranDay(createdAt) : createdAt + cfg.linkDays * 86400000;
    const meta = { name, mobile, createdAt, expiresAt, views: 0, firstViewAt: null, sms: null, revoked: false };
    await db.save(token, pdf, meta);

    // لینک مستقیم به فایل با پسوند .pdf تا گوشی آن را مستقیم باز کند
    const url = `${cfg.linkBase || cfg.publicUrl + '/p'}/${token}.pdf`;
    const text = cfg.smsTemplate
      .replaceAll('{name}', name).replaceAll('{company}', cfg.companyName)
      .replaceAll('{url}', url).replaceAll('{expires}', faDate(expiresAt));
    const sms = await sendSms(cfg, mobile, text, fetchImpl);
    meta.sms = { ok: sms.ok, detail: sms.detail, at: now() };
    await db.updateMeta(token, meta);
    await appendLog(cfg, `UPLOAD token=${token.slice(0, 6)}… name=${JSON.stringify(name)} mobile=${mobile} sms=${sms.ok ? 'ok' : 'FAILED ' + sms.detail}`);

    if (!sms.ok) {
      // پیامک نرفت: لینک را نگه نمی‌داریم تا اسکریپت دوباره تلاش کند و دو لینک نسازد
      await db.remove(token);
      return json(res, 502, { ok: false, error: 'ارسال پیامک ناموفق بود', detail: sms.detail });
    }
    return json(res, 200, { ok: true, token, url, expiresAt, sms: sms.detail });
  }

  async function handleRevoke(req, res, token) {
    const auth = req.headers.authorization || '';
    if (!auth.startsWith('Bearer ') || !keyMatches(auth.slice(7), cfg.uploadKey)) {
      return json(res, 401, { ok: false, error: 'کلید نامعتبر است' });
    }
    if (!TOKEN_RE.test(token) || !(await db.meta(token))) return json(res, 404, { ok: false });
    await db.remove(token);
    await appendLog(cfg, `REVOKE token=${token.slice(0, 6)}…`);
    return json(res, 200, { ok: true });
  }

  async function handleView(req, res, token, ip) {
    if (tooMany(ip)) return send(res, 429, 'Too many requests', { 'Content-Type': 'text/plain' });
    const { state, meta } = await loadValid(token);
    if (state === 'missing') return notFound(res);
    if (state === 'expired') return expired(res);
    meta.views += 1;
    meta.firstViewAt ??= now();
    await db.updateMeta(token, meta);
    const fileUrl = `/p/${token}/file`;
    return html(res, 200, page(`پیش‌فاکتور ${meta.name}`, `<div class="card">
      <h1>پیش‌فاکتور ${escapeHtml(meta.name)}</h1>
      <p>صادرکننده: ${escapeHtml(cfg.companyName)}</p>
      <p class="muted">این لینک تا ${escapeHtml(faDateTime(meta.expiresAt))} معتبر است.</p>
      <a class="btn" href="${fileUrl}?download=1">دانلود PDF</a>
      <iframe src="${fileUrl}" title="پیش‌فاکتور"></iframe></div>`));
  }

  async function handleFile(req, res, token, ip, download) {
    if (tooMany(ip)) return send(res, 429, 'Too many requests', { 'Content-Type': 'text/plain' });
    const { state, meta } = await loadValid(token);
    if (state === 'missing') return notFound(res);
    if (state === 'expired') return expired(res);
    meta.views += 1;
    meta.firstViewAt ??= now();
    await db.updateMeta(token, meta);
    const pdf = await db.pdf(token);
    const fname = `proforma-${meta.name}.pdf`;
    return send(res, 200, pdf, {
      'Content-Type': 'application/pdf',
      'Content-Length': pdf.length,
      'Content-Disposition': `${download ? 'attachment' : 'inline'}; filename="proforma.pdf"; filename*=UTF-8''${encodeURIComponent(fname)}`,
      'X-Frame-Options': 'SAMEORIGIN',
    });
  }

  async function cleanup() {
    let removed = 0;
    for (const t of await db.tokens()) {
      const m = await db.meta(t);
      if (!m || m.expiresAt <= now()) { await db.remove(t); removed++; }
    }
    if (removed) await appendLog(cfg, `CLEANUP removed=${removed}`);
    return removed;
  }

  const server = http.createServer(async (req, res) => {
    const ip = String(req.headers['x-real-ip'] || req.socket.remoteAddress || '');
    try {
      const u = new URL(req.url, 'http://x');
      const p = u.pathname;
      let m;
      if (req.method === 'POST' && p === '/api/upload') return await handleUpload(req, res);
      if (req.method === 'POST' && (m = p.match(/^\/api\/revoke\/([^/]+)$/))) return await handleRevoke(req, res, m[1]);
      if (req.method === 'GET' && p === '/health') return json(res, 200, { ok: true, version: VERSION, linkDays: cfg.linkDays, linkUntil: cfg.linkUntil });
      if (req.method === 'GET' && (m = p.match(/^\/p\/([^/]+)\.pdf$/))) return await handleFile(req, res, m[1], ip, u.searchParams.has('download'));
      if (req.method === 'GET' && (m = p.match(/^\/p\/([^/]+)$/))) return await handleView(req, res, m[1], ip);
      if (req.method === 'GET' && (m = p.match(/^\/p\/([^/]+)\/file$/))) return await handleFile(req, res, m[1], ip, u.searchParams.has('download'));
      if (req.method === 'GET' && p === '/robots.txt') return send(res, 200, 'User-agent: *\nDisallow: /\n', { 'Content-Type': 'text/plain' });
      return notFound(res);
    } catch (e) {
      if (!res.headersSent) json(res, e.status || 500, { ok: false, error: e.status ? e.message : 'خطای داخلی' });
      if (!e.status) console.error(e);
    }
  });

  return { server, cleanup };
}

// اجرای مستقیم: node server.mjs
if (import.meta.url === `file://${process.argv[1]}`) {
  const cfg = loadConfig();
  const { server, cleanup } = await createApp(cfg);
  await cleanup();
  setInterval(() => cleanup().catch(console.error), 5 * 60 * 1000).unref();
  server.listen(cfg.port, () => console.log(`proforma-link on :${cfg.port} (${cfg.publicUrl}, sms=${cfg.smsMode})`));
}
