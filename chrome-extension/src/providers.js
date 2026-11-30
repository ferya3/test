// Backlink data sources.
//
// Every provider returns the same shape so the popup does not care where the
// data came from:
//
//   { links: [{ source, target, anchor, nofollow, metric }], total }
//
//   source    URL of the page that links to the site
//   target    URL on the site that is linked to
//   anchor    anchor text ('' when the provider does not give one)
//   nofollow  true / false, or null when the provider does not say
//   metric    authority of the linking domain (Moz DA, Ahrefs DR) or null
//   total     the provider's own total when it reports one, else null

export class ProviderError extends Error {}

async function readJson(res, label) {
    const text = await res.text();
    let data = null;
    try {
        data = text ? JSON.parse(text) : null;
    } catch {
        // Not JSON; fall through with the raw text for the error message.
    }

    if (!res.ok) {
        const detail =
            data?.Message || data?.message || data?.error?.message ||
            (typeof data?.error === 'string' ? data.error : '') ||
            (text && text.length < 300 ? text : '');
        if (res.status === 401 || res.status === 403) {
            throw new ProviderError(`${label}: کلید API نامعتبر است یا دسترسی ندارد. ${detail}`.trim());
        }
        if (res.status === 429) {
            throw new ProviderError(`${label}: سقف درخواست‌ها پر شده؛ کمی بعد دوباره امتحان کنید.`);
        }
        throw new ProviderError(`${label}: خطای ${res.status}. ${detail}`.trim());
    }
    if (data === null) throw new ProviderError(`${label}: پاسخ نامعتبر دریافت شد.`);
    return data;
}

async function request(url, init, label) {
    let res;
    try {
        res = await fetch(url, init);
    } catch (e) {
        if (e.name === 'AbortError') throw e;
        throw new ProviderError(`${label}: اتصال برقرار نشد. اینترنت یا فیلترشکن را بررسی کنید.`);
    }
    return readJson(res, label);
}

// ---------------------------------------------------------------------------
// Bing Webmaster Tools — free, but the site must be verified in your account.
// https://learn.microsoft.com/en-us/dotnet/api/microsoft.bing.webmaster.api.interfaces.iwebmasterapi
// ---------------------------------------------------------------------------

const BING_API = 'https://ssl.bing.com/webmaster/api.svc/json/';

async function bingCall(method, params, apiKey, signal) {
    const u = new URL(BING_API + method);
    for (const [k, v] of Object.entries(params)) u.searchParams.set(k, String(v));
    u.searchParams.set('apikey', apiKey);
    const data = await request(u, { signal }, 'Bing');
    return data?.d ?? data;
}

async function fetchBing(site, keys, { max, signal, onProgress }) {
    // 1. Pages on the site that have inbound links, with how many each has.
    const targets = [];
    for (let page = 0; page < 10; page++) {
        const d = await bingCall('GetLinkCounts', { siteUrl: site.url, page }, keys.bing, signal);
        for (const l of d?.Links ?? []) targets.push({ url: l.Url, count: Number(l.Count) || 0 });
        if (page + 1 >= (d?.TotalPages ?? 0)) break;
    }
    targets.sort((a, b) => b.count - a.count);
    const total = targets.reduce((n, t) => n + t.count, 0);

    // 2. The linking pages for each of those, busiest first, until `max`.
    const links = [];
    for (const [i, t] of targets.entries()) {
        if (links.length >= max) break;
        onProgress?.(`Bing: صفحه‌ی ${i + 1} از ${targets.length}`);
        for (let page = 0; page < 20 && links.length < max; page++) {
            const d = await bingCall(
                'GetUrlLinks', { siteUrl: site.url, link: t.url, page }, keys.bing, signal,
            );
            for (const x of d?.Details ?? []) {
                links.push({ source: x.Url, target: t.url, anchor: x.AnchorText ?? '', nofollow: null, metric: null });
            }
            if (page + 1 >= (d?.TotalPages ?? 0)) break;
        }
    }

    return { links: links.slice(0, max), total };
}

// ---------------------------------------------------------------------------
// Moz Links API v2 — Access ID + Secret Key; has a small free monthly quota.
// https://moz.com/api/docs/links/links
// ---------------------------------------------------------------------------

async function fetchMoz(site, keys, { max, signal, onProgress }) {
    const auth = 'Basic ' + btoa(`${keys.mozId}:${keys.mozSecret}`);
    const links = [];
    let next = null;

    do {
        const body = {
            target: site.host,
            target_scope: 'root_domain',
            filter: 'external+not_deleted',
            sort: 'source_domain_authority',
            limit: Math.min(50, max - links.length),
        };
        if (next) body.next_token = next;

        onProgress?.(`Moz: ${links.length} لینک دریافت شد…`);
        const data = await request('https://lsapi.seomoz.com/v2/links', {
            method: 'POST',
            headers: { Authorization: auth, 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
            signal,
        }, 'Moz');

        const results = data?.results ?? [];
        for (const r of results) {
            links.push({
                source: r.source?.page ?? '',
                target: r.target?.page ?? '',
                anchor: r.anchor_text ?? '',
                nofollow: typeof r.nofollow === 'boolean' ? r.nofollow : null,
                metric: r.source?.domain_authority ?? null,
            });
        }
        next = results.length ? data?.next_token : null;
    } while (next && links.length < max);

    return { links, total: null };
}

// ---------------------------------------------------------------------------
// Ahrefs API v3 — paid plan; each row costs API units, so `max` matters.
// https://docs.ahrefs.com/docs/api/site-explorer/operations/list-all-backlinks
// ---------------------------------------------------------------------------

async function fetchAhrefs(site, keys, { max, signal, onProgress }) {
    onProgress?.('Ahrefs: در حال دریافت…');
    const u = new URL('https://api.ahrefs.com/v3/site-explorer/all-backlinks');
    u.search = new URLSearchParams({
        target: site.host,
        mode: 'subdomains',
        history: 'live',
        aggregation: 'similar_links',
        select: 'url_from,url_to,anchor,domain_rating_source,is_dofollow',
        order_by: 'domain_rating_source:desc',
        limit: String(max),
        output: 'json',
    }).toString();

    const data = await request(u, {
        headers: { Authorization: `Bearer ${keys.ahrefs}`, Accept: 'application/json' },
        signal,
    }, 'Ahrefs');

    const links = (data?.backlinks ?? []).map((b) => ({
        source: b.url_from ?? '',
        target: b.url_to ?? '',
        anchor: b.anchor ?? '',
        nofollow: typeof b.is_dofollow === 'boolean' ? !b.is_dofollow : null,
        metric: b.domain_rating_source ?? null,
    }));
    return { links, total: null };
}

// ---------------------------------------------------------------------------

export const PROVIDERS = {
    bing: {
        label: 'Bing Webmaster Tools',
        note: 'رایگان — سایت باید در Bing Webmaster تأیید شده باشد',
        metricLabel: null,
        isConfigured: (k) => Boolean(k.bing),
        fetch: fetchBing,
    },
    moz: {
        label: 'Moz Links API',
        note: 'سهمیه‌ی رایگان محدود ماهانه',
        metricLabel: 'DA',
        isConfigured: (k) => Boolean(k.mozId && k.mozSecret),
        fetch: fetchMoz,
    },
    ahrefs: {
        label: 'Ahrefs API v3',
        note: 'پولی — هر ردیف واحد API مصرف می‌کند',
        metricLabel: 'DR',
        isConfigured: (k) => Boolean(k.ahrefs),
        fetch: fetchAhrefs,
    },
};
