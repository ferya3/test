// Settings and result cache, both in chrome.storage.local.
//
// API keys are deliberately kept in `local`, not `sync`: they stay on this
// machine and are never copied to the user's other Chrome profiles.

export const DEFAULTS = Object.freeze({
    sites: [],          // [{ url: "https://example.com/", host: "example.com" }]
    activeHost: null,   // host of the site last viewed in the popup
    provider: 'bing',
    keys: { bing: '', mozId: '', mozSecret: '', ahrefs: '' },
    maxResults: 200,
    cacheHours: 12,
});

export async function getSettings() {
    const { settings } = await chrome.storage.local.get('settings');
    return {
        ...DEFAULTS,
        ...settings,
        keys: { ...DEFAULTS.keys, ...(settings?.keys ?? {}) },
        sites: Array.isArray(settings?.sites) ? settings.sites : [],
    };
}

export async function saveSettings(patch) {
    const current = await getSettings();
    const next = { ...current, ...patch };
    await chrome.storage.local.set({ settings: next });
    return next;
}

/**
 * Turn whatever the user typed ("example.com", "https://www.example.com/blog")
 * into { url, host }.
 *
 * `url` keeps the scheme and the www exactly as typed, because Bing Webmaster
 * only answers for the site URL as it was verified there. `host` drops the www
 * so Moz and Ahrefs count the whole domain.
 */
export function normalizeSite(input) {
    let raw = String(input ?? '').trim();
    if (!raw) throw new Error('آدرس سایت خالی است.');
    if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(raw)) raw = 'https://' + raw;

    let u;
    try {
        u = new URL(raw);
    } catch {
        throw new Error('آدرس سایت معتبر نیست.');
    }
    if (u.protocol !== 'http:' && u.protocol !== 'https:') {
        throw new Error('فقط آدرس‌های http و https پشتیبانی می‌شوند.');
    }
    if (!u.hostname.includes('.')) throw new Error('آدرس سایت معتبر نیست.');

    return {
        url: `${u.protocol}//${u.host.toLowerCase()}/`,
        host: u.hostname.toLowerCase().replace(/^www\./, ''),
    };
}

const cacheKey = (provider, host) => `cache:${provider}:${host}`;

export async function readCache(provider, host, maxAgeHours) {
    const key = cacheKey(provider, host);
    const { [key]: entry } = await chrome.storage.local.get(key);
    if (!entry) return null;
    if (Date.now() - entry.at > maxAgeHours * 3600 * 1000) return null;
    return entry;
}

export async function writeCache(provider, host, result) {
    const entry = { at: Date.now(), ...result };
    await chrome.storage.local.set({ [cacheKey(provider, host)]: entry });
    return entry;
}

export async function clearCache() {
    const all = await chrome.storage.local.get(null);
    const keys = Object.keys(all).filter((k) => k.startsWith('cache:'));
    if (keys.length) await chrome.storage.local.remove(keys);
    return keys.length;
}
