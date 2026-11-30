import { PROVIDERS, ProviderError } from './providers.js';
import { getSettings, saveSettings, normalizeSite, readCache, writeCache } from './storage.js';

const $ = (id) => document.getElementById(id);
const fa = (n) => Number(n).toLocaleString('fa-IR');

const state = {
    settings: null,
    current: null,      // site of the active tab, if it is a web page
    result: null,       // { at, links, total, provider }
};

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function el(tag, props = {}, ...children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
        if (k === 'class') node.className = v;
        else if (k === 'text') node.textContent = v;
        else node.setAttribute(k, v);
    }
    for (const c of children) if (c) node.append(c);
    return node;
}

/** Moz returns URLs without a scheme; only http(s) links are ever rendered. */
function toHref(url) {
    if (!url) return null;
    const withScheme = /^[a-z][a-z0-9+.-]*:\/\//i.test(url) ? url : `http://${url}`;
    try {
        const u = new URL(withScheme);
        return u.protocol === 'http:' || u.protocol === 'https:' ? u.href : null;
    } catch {
        return null;
    }
}

function hostOf(url) {
    const href = toHref(url);
    return href ? new URL(href).hostname.replace(/^www\./, '') : (url || '—');
}

function pathOf(url) {
    const href = toHref(url);
    if (!href) return url || '';
    const u = new URL(href);
    return decodeURI(u.pathname + u.search);
}

function safeDecode(url) {
    try { return decodeURI(url); } catch { return url; }
}

function showMessage(text, kind = '') {
    const m = $('message');
    m.textContent = text;
    m.className = `notice ${kind}`;
    m.classList.toggle('hidden', !text);
}

function selectedSite() {
    const host = $('site').value;
    if (state.current && state.current.host === host) return state.current;
    return state.settings.sites.find((s) => s.host === host) ?? null;
}

// ---------------------------------------------------------------------------
// Controls
// ---------------------------------------------------------------------------

function renderSites() {
    const select = $('site');
    select.replaceChildren();
    const { sites, activeHost } = state.settings;

    for (const s of sites) select.append(el('option', { value: s.host, text: s.host }));

    const cur = state.current;
    const curRegistered = cur && sites.some((s) => s.host === cur.host);
    if (cur && !curRegistered) {
        select.append(el('option', { value: cur.host, text: `${cur.host} (تب فعلی)` }));
    }

    if (!select.options.length) {
        select.append(el('option', { value: '', text: 'هنوز سایتی ثبت نشده' }));
        select.disabled = true;
    } else {
        select.disabled = false;
        const preferred = [activeHost, cur?.host].find((h) => h && [...select.options].some((o) => o.value === h));
        if (preferred) select.value = preferred;
    }
    updateRegisterButton();
}

function updateRegisterButton() {
    const cur = state.current;
    const show = cur && $('site').value === cur.host && !state.settings.sites.some((s) => s.host === cur.host);
    $('register-current').classList.toggle('hidden', !show);
}

function renderProviders() {
    const select = $('provider');
    select.replaceChildren();
    for (const [id, p] of Object.entries(PROVIDERS)) {
        const ready = p.isConfigured(state.settings.keys);
        select.append(el('option', { value: id, text: ready ? p.label : `${p.label} (کلید ندارد)` }));
    }
    select.value = state.settings.provider in PROVIDERS ? state.settings.provider : 'bing';
}

function updateToolLinks() {
    const site = selectedSite();
    const google = $('tool-google');
    const bing = $('tool-bing');
    if (site) {
        const q = `"${site.host}" -site:${site.host}`;
        google.href = `https://www.google.com/search?q=${encodeURIComponent(q)}`;
        bing.href = `https://www.bing.com/webmasters/backlinks?siteUrl=${encodeURIComponent(site.url)}`;
    } else {
        google.href = 'https://www.google.com/';
        bing.href = 'https://www.bing.com/webmasters/';
    }
}

// ---------------------------------------------------------------------------
// Results
// ---------------------------------------------------------------------------

function filteredLinks() {
    const q = $('filter').value.trim().toLowerCase();
    const links = state.result?.links ?? [];
    if (!q) return links;
    return links.filter((l) =>
        `${l.source} ${l.target} ${l.anchor}`.toLowerCase().includes(q) ||
        safeDecode(`${l.source} ${l.target}`).toLowerCase().includes(q));
}

function linkNode(url, cls) {
    const href = toHref(url);
    const text = safeDecode(url || '');
    return href
        ? el('a', { class: `${cls} ltr`, href, target: '_blank', rel: 'noopener noreferrer', title: text, text })
        : el('span', { class: `${cls} ltr`, text });
}

function renderList() {
    const list = $('list');
    list.replaceChildren();
    const links = filteredLinks();
    const metricLabel = PROVIDERS[state.result.provider]?.metricLabel;

    if (!links.length) {
        list.append(el('li', { class: 'empty', text: state.result.links.length ? 'موردی با این فیلتر پیدا نشد.' : 'بک‌لینکی پیدا نشد.' }));
        return;
    }

    if ($('view').value === 'domains') {
        const groups = new Map();
        for (const l of links) {
            const d = hostOf(l.source);
            const g = groups.get(d) ?? { domain: d, count: 0, metric: l.metric, sample: l.source, follow: 0 };
            g.count++;
            if (l.nofollow === false) g.follow++;
            groups.set(d, g);
        }
        const sorted = [...groups.values()].sort((a, b) => (b.metric ?? -1) - (a.metric ?? -1) || b.count - a.count);
        for (const g of sorted) {
            list.append(el('li', {},
                el('div', { class: 'head' },
                    el('span', { class: 'domain ltr', text: g.domain }),
                    el('span', { class: 'badge', text: `${fa(g.count)} لینک` }),
                    metricLabel && g.metric != null ? el('span', { class: 'badge ltr', text: `${metricLabel} ${g.metric}` }) : null,
                ),
                linkNode(g.sample, 'url'),
            ));
        }
        return;
    }

    for (const l of links) {
        list.append(el('li', {},
            el('div', { class: 'head' },
                el('span', { class: 'domain ltr', text: hostOf(l.source) }),
                metricLabel && l.metric != null ? el('span', { class: 'badge ltr', text: `${metricLabel} ${l.metric}` }) : null,
                l.nofollow === true ? el('span', { class: 'badge nofollow', text: 'nofollow' }) : null,
                l.nofollow === false ? el('span', { class: 'badge', text: 'dofollow' }) : null,
            ),
            linkNode(l.source, 'url'),
            l.anchor ? el('span', { class: 'anchor' }, el('bdi', { text: l.anchor })) : null,
            l.target ? el('span', { class: 'target', title: safeDecode(l.target) }, el('bdi', { class: 'ltr', text: pathOf(l.target) })) : null,
        ));
    }
}

function renderResult() {
    const r = state.result;
    $('results').classList.toggle('hidden', !r);
    if (!r) return;

    const domains = new Set(r.links.map((l) => hostOf(l.source)));
    const known = r.links.filter((l) => l.nofollow !== null);
    $('stat-links').textContent = fa(r.total && r.total > r.links.length ? r.total : r.links.length);
    $('stat-domains').textContent = fa(domains.size);
    $('stat-nofollow').textContent = known.length ? fa(known.filter((l) => l.nofollow).length) : '–';

    const when = new Date(r.at).toLocaleString('fa-IR', { dateStyle: 'short', timeStyle: 'short' });
    let meta = `منبع: ${PROVIDERS[r.provider]?.label ?? r.provider} · به‌روزرسانی: ${when}`;
    if (r.total && r.total > r.links.length) meta += ` · ${fa(r.links.length)} مورد از ${fa(r.total)} نمایش داده شده`;
    $('meta').textContent = meta;

    renderList();
}

// ---------------------------------------------------------------------------
// Actions
// ---------------------------------------------------------------------------

async function loadCached() {
    const site = selectedSite();
    const provider = $('provider').value;
    state.result = null;
    if (site) {
        const cached = await readCache(provider, site.host, state.settings.cacheHours);
        if (cached) state.result = { ...cached, provider };
    }
    renderResult();
}

async function fetchBacklinks() {
    const site = selectedSite();
    const providerId = $('provider').value;
    const provider = PROVIDERS[providerId];

    if (!site) {
        showMessage('اول یک سایت ثبت کنید.', 'error');
        return;
    }
    if (!provider.isConfigured(state.settings.keys)) {
        showMessage(`برای ${provider.label} کلید API وارد نشده. از «تنظیمات» آن را اضافه کنید.`, 'error');
        return;
    }

    const button = $('fetch');
    button.disabled = true;
    showMessage('در حال دریافت بک‌لینک‌ها…');

    try {
        const result = await provider.fetch(site, state.settings.keys, {
            max: state.settings.maxResults,
            onProgress: (text) => showMessage(text),
        });
        const entry = await writeCache(providerId, site.host, result);
        state.result = { ...entry, provider: providerId };
        renderResult();
        showMessage(result.links.length ? '' : 'این منبع بک‌لینکی برای این سایت گزارش نکرد.');
    } catch (e) {
        console.error(e);
        let msg = e instanceof ProviderError ? e.message : `خطای غیرمنتظره: ${e.message}`;
        if (providerId === 'bing' && e instanceof ProviderError) {
            msg += ` — آدرس سایت باید دقیقاً همان آدرس تأییدشده در Bing Webmaster باشد (${site.url}).`;
        }
        showMessage(msg, 'error');
    } finally {
        button.disabled = false;
    }
}

function exportCsv() {
    const links = filteredLinks();
    const cell = (v) => {
        let s = String(v ?? '');
        if (/^[=+\-@]/.test(s)) s = `'${s}`; // keep spreadsheets from running it as a formula
        return `"${s.replace(/"/g, '""')}"`;
    };
    const metricLabel = PROVIDERS[state.result.provider]?.metricLabel ?? 'metric';
    const rows = [['source_url', 'source_domain', 'target_url', 'anchor', 'nofollow', metricLabel]];
    for (const l of links) {
        rows.push([l.source, hostOf(l.source), l.target, l.anchor, l.nofollow ?? '', l.metric ?? '']);
    }
    // The BOM makes Excel read the Persian anchor text as UTF-8.
    const csv = '﻿' + rows.map((r) => r.map(cell).join(',')).join('\r\n');
    const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
    const site = selectedSite();
    const a = el('a', { href: url, download: `backlinks-${site?.host ?? 'site'}-${new Date().toISOString().slice(0, 10)}.csv` });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function registerCurrent() {
    const cur = state.current;
    if (!cur) return;
    const sites = [...state.settings.sites, cur];
    state.settings = await saveSettings({ sites, activeHost: cur.host });
    renderSites();
    showMessage(`${cur.host} ثبت شد.`, 'ok');
}

// ---------------------------------------------------------------------------
// Boot
// ---------------------------------------------------------------------------

async function init() {
    state.settings = await getSettings();

    try {
        const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
        if (tab?.url && /^https?:/.test(tab.url)) state.current = normalizeSite(tab.url);
    } catch {
        // No tab URL (e.g. chrome:// pages); the registered sites still work.
    }

    renderSites();
    renderProviders();
    updateToolLinks();

    if (!state.settings.sites.length && !state.current) {
        showMessage('هنوز سایتی ثبت نکرده‌اید. از «تنظیمات» سایت و کلید API را اضافه کنید.');
    } else if (!Object.values(PROVIDERS).some((p) => p.isConfigured(state.settings.keys))) {
        showMessage('هیچ کلید API وارد نشده. Bing Webmaster رایگان است؛ از «تنظیمات» کلیدش را اضافه کنید.');
    }

    await loadCached();

    $('open-options').addEventListener('click', () => chrome.runtime.openOptionsPage());
    $('fetch').addEventListener('click', fetchBacklinks);
    $('register-current').addEventListener('click', registerCurrent);
    $('export').addEventListener('click', exportCsv);
    $('filter').addEventListener('input', renderList);
    $('view').addEventListener('change', renderList);
    $('site').addEventListener('change', async () => {
        updateRegisterButton();
        updateToolLinks();
        showMessage('');
        state.settings = await saveSettings({ activeHost: $('site').value });
        await loadCached();
    });
    $('provider').addEventListener('change', async () => {
        showMessage('');
        state.settings = await saveSettings({ provider: $('provider').value });
        await loadCached();
    });
}

init();
