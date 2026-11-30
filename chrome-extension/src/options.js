import { PROVIDERS } from './providers.js';
import { getSettings, saveSettings, normalizeSite, clearCache } from './storage.js';

const $ = (id) => document.getElementById(id);
let settings;

function flash(text) {
    const s = $('status');
    s.textContent = text;
    clearTimeout(flash.timer);
    flash.timer = setTimeout(() => { s.textContent = ''; }, 3000);
}

function renderSites() {
    const ul = $('sites');
    ul.replaceChildren();
    if (!settings.sites.length) {
        const li = document.createElement('li');
        li.className = 'empty';
        li.textContent = 'هنوز سایتی ثبت نشده.';
        ul.append(li);
        return;
    }
    for (const site of settings.sites) {
        const li = document.createElement('li');
        const label = document.createElement('span');
        label.className = 'ltr';
        label.textContent = site.url;
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'danger';
        remove.textContent = 'حذف';
        remove.addEventListener('click', async () => {
            settings = await saveSettings({ sites: settings.sites.filter((s) => s.host !== site.host) });
            renderSites();
        });
        li.append(label, remove);
        ul.append(li);
    }
}

function fillForm() {
    $('key-bing').value = settings.keys.bing;
    $('key-moz-id').value = settings.keys.mozId;
    $('key-moz-secret').value = settings.keys.mozSecret;
    $('key-ahrefs').value = settings.keys.ahrefs;
    $('max-results').value = settings.maxResults;
    $('cache-hours').value = settings.cacheHours;

    const select = $('provider');
    for (const [id, p] of Object.entries(PROVIDERS)) {
        const o = document.createElement('option');
        o.value = id;
        o.textContent = `${p.label} — ${p.note}`;
        select.append(o);
    }
    select.value = settings.provider;
}

function clamp(value, min, max, fallback) {
    const n = Math.round(Number(value));
    return Number.isFinite(n) ? Math.min(max, Math.max(min, n)) : fallback;
}

async function save() {
    settings = await saveSettings({
        keys: {
            bing: $('key-bing').value.trim(),
            mozId: $('key-moz-id').value.trim(),
            mozSecret: $('key-moz-secret').value.trim(),
            ahrefs: $('key-ahrefs').value.trim(),
        },
        provider: $('provider').value,
        maxResults: clamp($('max-results').value, 10, 1000, 200),
        cacheHours: clamp($('cache-hours').value, 0, 720, 12),
    });
    $('max-results').value = settings.maxResults;
    $('cache-hours').value = settings.cacheHours;
    flash('ذخیره شد ✓');
}

async function addSite(event) {
    event.preventDefault();
    const err = $('site-error');
    err.classList.add('hidden');
    try {
        const site = normalizeSite($('site-input').value);
        const others = settings.sites.filter((s) => s.host !== site.host);
        settings = await saveSettings({ sites: [...others, site], activeHost: site.host });
        $('site-input').value = '';
        renderSites();
        flash(`${site.host} ثبت شد ✓`);
    } catch (e) {
        err.textContent = e.message;
        err.classList.remove('hidden');
    }
}

async function init() {
    settings = await getSettings();
    fillForm();
    renderSites();

    $('site-form').addEventListener('submit', addSite);
    $('save').addEventListener('click', save);
    $('clear-cache').addEventListener('click', async () => {
        const n = await clearCache();
        flash(n ? 'نتایج ذخیره‌شده پاک شد ✓' : 'نتیجه‌ی ذخیره‌شده‌ای وجود نداشت.');
    });
    $('show-keys').addEventListener('change', (e) => {
        for (const id of ['key-bing', 'key-moz-secret', 'key-ahrefs']) {
            $(id).type = e.target.checked ? 'text' : 'password';
        }
    });
}

init();
