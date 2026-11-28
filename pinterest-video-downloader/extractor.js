// Pure helpers that find video URLs inside Pinterest data.
// No browser APIs here, so the file can be unit-tested with Node.

const PIN_PATH_RE = /\/pin\/(?:[^/?#]*--)?(\d{5,})/;

/** Returns the numeric pin ID from a Pinterest URL, or null. */
export function pinIdFromUrl(url) {
  if (!url) return null;
  const m = String(url).match(PIN_PATH_RE);
  return m ? m[1] : null;
}

/** True for pin.it short links, which must be resolved by a request. */
export function isShortLink(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, '') === 'pin.it';
  } catch {
    return false;
  }
}

/**
 * Pinterest serves many videos as HLS (.m3u8). The same file usually also
 * exists as an MP4 at a predictable path:
 *   .../videos/<x>/hls/aa/bb/cc/hash.m3u8  ->  .../videos/<x>/720p/aa/bb/cc/hash.mp4
 */
export function hlsToMp4(url) {
  if (!url || !/\/hls\//.test(url)) return null;
  return url.replace('/hls/', '/720p/').replace(/\.m3u8(\?.*)?$/, '.mp4');
}

function isMp4(url) {
  return /\.mp4(\?|$)/i.test(url || '');
}

function isHls(url) {
  return /\.m3u8(\?|$)/i.test(url || '');
}

/** Turns one Pinterest `video_list` object into a sorted list of variants. */
export function variantsFromVideoList(videoList) {
  const variants = [];
  let hlsUrl = null;
  let meta = {};

  for (const [key, entry] of Object.entries(videoList || {})) {
    if (!entry || typeof entry !== 'object' || !entry.url) continue;
    if (!meta.thumbnail && entry.thumbnail) meta.thumbnail = entry.thumbnail;
    if (!meta.duration && entry.duration) meta.duration = entry.duration;

    if (isMp4(entry.url)) {
      variants.push({
        url: entry.url,
        width: entry.width || 0,
        height: entry.height || 0,
        label: labelFor(key, entry),
        needsCheck: false,
      });
    } else if (isHls(entry.url) && !hlsUrl) {
      hlsUrl = entry.url;
      meta.hlsWidth = entry.width || 0;
      meta.hlsHeight = entry.height || 0;
    }
  }

  // No MP4 in the list: fall back to the guessed MP4 of the HLS stream.
  if (!variants.length && hlsUrl) {
    const guess = hlsToMp4(hlsUrl);
    if (guess) {
      variants.push({
        url: guess,
        width: meta.hlsWidth || 720,
        height: meta.hlsHeight || 0,
        label: '720p',
        needsCheck: true,
      });
    }
  }

  variants.sort((a, b) => b.width * (b.height || 1) - a.width * (a.height || 1));
  return { variants, thumbnail: meta.thumbnail || null, duration: meta.duration || null, hlsUrl };
}

function labelFor(key, entry) {
  const h = entry.height || 0;
  const w = entry.width || 0;
  const p = Math.min(w || Infinity, h || Infinity);
  if (Number.isFinite(p) && p > 0) return `${p}p`;
  const m = key.match(/(\d{3,4})P/i);
  return m ? `${m[1]}p` : key.replace(/^V_/, '');
}

/** Depth-first search for every `video_list` object under `root`. */
function collectVideoLists(root) {
  const found = [];
  const seen = new Set();
  const stack = [root];
  while (stack.length) {
    const node = stack.pop();
    if (!node || typeof node !== 'object' || seen.has(node)) continue;
    seen.add(node);
    if (node.video_list && typeof node.video_list === 'object') {
      found.push(node.video_list);
    }
    const values = Array.isArray(node) ? node : Object.values(node);
    // Push in reverse so the original order is kept when popping.
    for (let i = values.length - 1; i >= 0; i--) {
      const v = values[i];
      if (v && typeof v === 'object') stack.push(v);
    }
  }
  return found;
}

/** Finds the object that represents pin `pinId` (an object whose id matches). */
function findPinObject(root, pinId) {
  if (!pinId) return null;
  const seen = new Set();
  const stack = [root];
  while (stack.length) {
    const node = stack.pop();
    if (!node || typeof node !== 'object' || seen.has(node)) continue;
    seen.add(node);
    if (!Array.isArray(node) && String(node.id) === String(pinId) &&
        ('videos' in node || 'story_pin_data' in node || 'images' in node || 'title' in node)) {
      return node;
    }
    for (const v of Array.isArray(node) ? node : Object.values(node)) {
      if (v && typeof v === 'object') stack.push(v);
    }
  }
  return null;
}

/**
 * Extracts videos for a pin from any Pinterest JSON payload
 * (resource API response or the page's embedded state).
 * Returns [{ variants, thumbnail, duration, hlsUrl }] — one item per video.
 */
export function extractFromJson(json, pinId) {
  const scope = findPinObject(json, pinId) || json;
  const lists = collectVideoLists(scope);
  const videos = [];
  const seenUrls = new Set();
  for (const list of lists) {
    const video = variantsFromVideoList(list);
    if (!video.variants.length) continue;
    const key = video.variants[0].url;
    if (seenUrls.has(key)) continue;
    seenUrls.add(key);
    videos.push(video);
  }
  return videos;
}

function decodeJsString(s) {
  return s
    .replace(/\\u002[Ff]/g, '/')
    .replace(/\\\//g, '/')
    .replace(/\\u0026/g, '&')
    .replace(/&amp;/g, '&');
}

/** Extracts videos from the HTML of a pin page. */
export function extractFromHtml(html, pinId) {
  if (!html) return [];

  // 1) Structured data embedded by Pinterest.
  const scriptRe = /<script[^>]*id="(?:__PWS_INITIAL_PROPS__|__PWS_DATA__|__PWS_RELAY_REGISTER_COMPLETED_REQUEST__)"[^>]*>([\s\S]*?)<\/script>/g;
  let m;
  while ((m = scriptRe.exec(html))) {
    try {
      const videos = extractFromJson(JSON.parse(m[1]), pinId);
      if (videos.length) return videos;
    } catch {
      /* not JSON, ignore */
    }
  }

  // 2) Any JSON <script> block that mentions video_list.
  const anyJsonRe = /<script[^>]*type="application\/json"[^>]*>([\s\S]*?)<\/script>/g;
  while ((m = anyJsonRe.exec(html))) {
    if (!m[1].includes('video_list')) continue;
    try {
      const videos = extractFromJson(JSON.parse(m[1]), pinId);
      if (videos.length) return videos;
    } catch {
      /* ignore */
    }
  }

  // 3) Last resort: raw URLs in the page source.
  const text = decodeJsString(html);
  const urlRe = /https?:\/\/v\d*\.pinimg\.com\/videos\/[^"'\s<>\\]+?\.(?:mp4|m3u8)/g;
  const urls = [...new Set(text.match(urlRe) || [])];
  const mp4 = urls.find(isMp4);
  if (mp4) {
    return [{ variants: [{ url: mp4, width: 0, height: 0, label: 'MP4', needsCheck: false }], thumbnail: null, duration: null, hlsUrl: null }];
  }
  const hls = urls.find(isHls);
  const guess = hlsToMp4(hls);
  if (guess) {
    return [{ variants: [{ url: guess, width: 720, height: 0, label: '720p', needsCheck: true }], thumbnail: null, duration: null, hlsUrl: hls }];
  }
  return [];
}

/** Reads the pin title from JSON, for nicer file names. */
export function titleFromJson(json, pinId) {
  const pin = findPinObject(json, pinId);
  if (!pin) return '';
  return pin.title || pin.grid_title || pin.seo_title || '';
}

/** Makes a string safe to use as a file name. */
export function safeFileName(name, maxLen = 60) {
  return String(name || '')
    .replace(/[\\/:*?"<>|\u0000-\u001f]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/^\.+|\.+$/g, '')
    .slice(0, maxLen)
    .trim();
}
