import {
  pinIdFromUrl,
  isShortLink,
  extractFromJson,
  extractFromHtml,
  titleFromJson,
  safeFileName,
} from './extractor.js';

const DEFAULT_ORIGIN = 'https://www.pinterest.com';
const cache = new Map(); // pinId -> { videos, title, time }
const CACHE_MS = 10 * 60 * 1000;

// ---------------------------------------------------------------------------
// Resolving links and pin data
// ---------------------------------------------------------------------------

function originOf(url) {
  try {
    const u = new URL(url);
    if (/(^|\.)pinterest\.[a-z.]+$/i.test(u.hostname)) return u.origin;
  } catch {
    /* ignore */
  }
  return DEFAULT_ORIGIN;
}

/** Accepts a pin URL, a pin.it short link or a bare pin ID; returns the pin ID. */
async function resolvePinId(input) {
  const text = String(input || '').trim();
  if (/^\d{5,}$/.test(text)) return text;

  const direct = pinIdFromUrl(text);
  if (direct) return direct;

  let url = text;
  if (!/^https?:\/\//i.test(url) && /^pin\.it\//i.test(url)) url = 'https://' + url;

  if (isShortLink(url)) {
    const res = await fetch(url, { redirect: 'follow', credentials: 'include' });
    const fromUrl = pinIdFromUrl(res.url);
    if (fromUrl) return fromUrl;
    const html = await res.text();
    const fromHtml = pinIdFromUrl(html.match(/\/pin\/\d{5,}/)?.[0]);
    if (fromHtml) return fromHtml;
  }
  throw new Error('لینک معتبر پین پیدا نشد.');
}

async function fetchFromApi(pinId, origin) {
  const data = {
    options: { id: pinId, field_set_key: 'detailed' },
    context: {},
  };
  const url =
    `${origin}/resource/PinResource/get/` +
    `?source_url=${encodeURIComponent(`/pin/${pinId}/`)}` +
    `&data=${encodeURIComponent(JSON.stringify(data))}`;
  const res = await fetch(url, {
    credentials: 'include',
    headers: {
      Accept: 'application/json, text/javascript, */*; q=0.01',
      'X-Requested-With': 'XMLHttpRequest',
      'X-Pinterest-PWS-Handler': 'www/pin/[id].js',
    },
  });
  if (!res.ok) throw new Error(`API ${res.status}`);
  const json = await res.json();
  const pin = json?.resource_response?.data;
  if (!pin) throw new Error('API returned no data');
  return { videos: extractFromJson(pin, pinId), title: titleFromJson(pin, pinId) };
}

async function fetchFromPage(pinId, origin) {
  const res = await fetch(`${origin}/pin/${pinId}/`, { credentials: 'include' });
  if (!res.ok) throw new Error(`Page ${res.status}`);
  const html = await res.text();
  const title = (html.match(/<meta[^>]+property="og:title"[^>]+content="([^"]*)"/)?.[1] || '')
    .replace(/&amp;/g, '&')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'");
  return { videos: extractFromHtml(html, pinId), title };
}

/** Returns { pinId, title, videos } for a pin; throws if nothing is found. */
async function getPinVideos(input, pageUrl) {
  const pinId = await resolvePinId(input);
  const hit = cache.get(pinId);
  if (hit && Date.now() - hit.time < CACHE_MS) return { pinId, ...hit };

  const origin = originOf(pageUrl || input);
  let result = { videos: [], title: '' };
  const errors = [];

  for (const source of [fetchFromApi, fetchFromPage]) {
    try {
      const r = await source(pinId, origin);
      if (!result.title && r.title) result.title = r.title;
      if (r.videos.length) {
        result.videos = r.videos;
        break;
      }
    } catch (e) {
      errors.push(e.message);
    }
  }

  if (!result.videos.length) {
    console.warn('[PVD] no video for pin', pinId, errors);
    throw new Error('این پین ویدیو ندارد یا ویدیوی آن قابل دسترسی نیست.');
  }

  // Make sure guessed MP4 URLs (built from HLS paths) really exist.
  for (const video of result.videos) {
    const checked = [];
    for (const v of video.variants) {
      if (!v.needsCheck || (await urlExists(v.url))) checked.push({ ...v, needsCheck: false });
    }
    video.variants = checked;
  }
  result.videos = result.videos.filter((v) => v.variants.length);
  if (!result.videos.length) {
    throw new Error('ویدیوی این پین فقط به صورت استریم (HLS) موجود است و فایل MP4 آن پیدا نشد.');
  }

  cache.set(pinId, { ...result, time: Date.now() });
  return { pinId, ...result };
}

async function urlExists(url) {
  try {
    const res = await fetch(url, { method: 'HEAD' });
    if (res.ok) return true;
    if (res.status === 405) {
      const r2 = await fetch(url, { headers: { Range: 'bytes=0-0' } });
      return r2.ok || r2.status === 206;
    }
  } catch {
    /* ignore */
  }
  return false;
}

// ---------------------------------------------------------------------------
// Downloading
// ---------------------------------------------------------------------------

function buildFileName(pinId, title, index, count, label = '') {
  const name = safeFileName(title);
  const base = name ? `${name} (${pinId})` : `pinterest-${pinId}`;
  const suffix = (count > 1 ? `-${index + 1}` : '') + (label ? ` [${safeFileName(label, 20)}]` : '');
  return `Pinterest/${base}${suffix}.mp4`;
}

function startDownload(url, filename) {
  return new Promise((resolve, reject) => {
    chrome.downloads.download({ url, filename, conflictAction: 'uniquify' }, (id) => {
      if (chrome.runtime.lastError || id === undefined) {
        reject(new Error(chrome.runtime.lastError?.message || 'دانلود شروع نشد.'));
      } else {
        resolve(id);
      }
    });
  });
}

/**
 * Starts a download. Some systems reject names with non-Latin letters
 * (e.g. Persian pin titles), so on "Invalid filename" it retries with an
 * ASCII-only name built from the pin ID.
 */
async function download(url, filename, fallbackName) {
  try {
    return await startDownload(url, filename);
  } catch (e) {
    if (!/filename/i.test(e.message) || !fallbackName || fallbackName === filename) throw e;
    return startDownload(url, fallbackName);
  }
}

/** Downloads the best quality of every video in the pin. */
async function downloadPin(input, pageUrl) {
  const { pinId, title, videos } = await getPinVideos(input, pageUrl);
  for (let i = 0; i < videos.length; i++) {
    await download(
      videos[i].variants[0].url,
      buildFileName(pinId, title, i, videos.length),
      buildFileName(pinId, '', i, videos.length)
    );
  }
  return { pinId, count: videos.length };
}

// ---------------------------------------------------------------------------
// Messages from the popup and content script
// ---------------------------------------------------------------------------

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  const pageUrl = msg.pageUrl || sender.tab?.url;
  const run = async () => {
    switch (msg.type) {
      case 'getVideos':
        return getPinVideos(msg.input, pageUrl);
      case 'downloadPin':
        return downloadPin(msg.input, pageUrl);
      case 'downloadUrl': {
        const { pinId, title, url, index = 0, count = 1, label = '' } = msg;
        await download(
          url,
          buildFileName(pinId, title, index, count, label),
          buildFileName(pinId, '', index, count, label)
        );
        return { ok: true };
      }
      default:
        throw new Error('Unknown message: ' + msg.type);
    }
  };
  run()
    .then((data) => sendResponse({ ok: true, data }))
    .catch((e) => sendResponse({ ok: false, error: e.message || String(e) }));
  return true; // keep the channel open for the async answer
});

// ---------------------------------------------------------------------------
// Right-click menu
// ---------------------------------------------------------------------------

const PINTEREST_PATTERNS = chrome.runtime.getManifest().content_scripts[0].matches;

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: 'pvd-download',
    title: 'دانلود ویدیوی پینترست',
    contexts: ['link', 'page', 'video', 'image'],
    documentUrlPatterns: PINTEREST_PATTERNS,
  });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId !== 'pvd-download') return;
  const candidates = [info.linkUrl, info.pageUrl].filter(Boolean);
  const input = candidates.find((u) => pinIdFromUrl(u) || isShortLink(u));
  const notify = (text, isError = false) => {
    if (tab?.id) chrome.tabs.sendMessage(tab.id, { type: 'toast', text, isError }).catch(() => {});
  };
  if (!input) {
    notify('روی لینک یک پین یا صفحه‌ی پین کلیک راست کنید.', true);
    return;
  }
  notify('در حال یافتن ویدیو…');
  try {
    const { count } = await downloadPin(input, info.pageUrl);
    notify(count > 1 ? `دانلود ${count} ویدیو شروع شد.` : 'دانلود شروع شد.');
  } catch (e) {
    notify(e.message, true);
  }
});
