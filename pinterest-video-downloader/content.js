// Adds a download button over Pinterest videos while the mouse is on them.
(() => {
  if (window.__pvdLoaded) return;
  window.__pvdLoaded = true;

  const PIN_RE = /\/pin\/(?:[^/?#]*--)?(\d{5,})/;
  const pinIdFrom = (url) => (url ? (String(url).match(PIN_RE) || [])[1] || null : null);

  // ---- Toast ---------------------------------------------------------------
  let toastTimer;
  function toast(text, isError = false) {
    let el = document.getElementById('pvd-toast');
    if (!el) {
      el = document.createElement('div');
      el.id = 'pvd-toast';
      document.documentElement.appendChild(el);
    }
    el.textContent = text;
    el.classList.toggle('pvd-error', isError);
    el.classList.add('pvd-show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove('pvd-show'), isError ? 5000 : 3000);
  }

  // ---- Which pin does a <video> belong to? ---------------------------------
  function pinIdForVideo(video) {
    const link = video.closest('a[href*="/pin/"]');
    if (link) return pinIdFrom(link.getAttribute('href'));

    let el = video.parentElement;
    for (let i = 0; el && i < 15; i++, el = el.parentElement) {
      const own = el.getAttribute?.('data-test-pin-id');
      if (own && /^\d+$/.test(own)) return own;
      if (el.matches?.('[data-grid-item], [data-test-id="pin"], [data-test-id="pinWrapper"], [role="listitem"]')) {
        const a = el.querySelector('a[href*="/pin/"]');
        if (a) return pinIdFrom(a.getAttribute('href'));
      }
    }
    // The big video on a pin's own page.
    return pinIdFrom(location.pathname);
  }

  // ---- Floating button -----------------------------------------------------
  const btn = document.createElement('button');
  btn.id = 'pvd-btn';
  btn.type = 'button';
  btn.title = 'دانلود ویدیو';
  btn.innerHTML =
    '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="currentColor" d="M11 3h2v9.6l3.3-3.3 1.4 1.4L12 16.4l-5.7-5.7 1.4-1.4 3.3 3.3V3zM5 19h14v2H5z"/></svg><span>دانلود</span>';
  document.documentElement.appendChild(btn);

  let currentVideo = null;
  let busy = false;

  function place(video) {
    const r = video.getBoundingClientRect();
    if (r.width < 80 || r.height < 80 || r.bottom < 0 || r.top > innerHeight) return hide();
    currentVideo = video;
    btn.style.top = `${Math.max(r.top, 0) + 10}px`;
    btn.style.left = `${r.left + 10}px`;
    btn.classList.add('pvd-show');
  }

  function hide() {
    if (busy) return;
    currentVideo = null;
    btn.classList.remove('pvd-show');
  }

  function videoAt(x, y) {
    for (const el of document.elementsFromPoint(x, y)) {
      if (el === btn || btn.contains(el)) return currentVideo;
      if (el.tagName === 'VIDEO') return el;
    }
    // Pinterest often puts a transparent layer above the video.
    for (const v of document.querySelectorAll('video')) {
      const r = v.getBoundingClientRect();
      if (x >= r.left && x <= r.right && y >= r.top && y <= r.bottom) return v;
    }
    return null;
  }

  let raf = 0;
  let lastX = 0;
  let lastY = 0;
  document.addEventListener(
    'mousemove',
    (e) => {
      lastX = e.clientX;
      lastY = e.clientY;
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = 0;
        const v = videoAt(lastX, lastY);
        v ? place(v) : hide();
      });
    },
    { passive: true }
  );
  addEventListener('scroll', () => (currentVideo ? place(currentVideo) : null), { passive: true, capture: true });

  // Keep Pinterest from treating clicks on the button as clicks on the pin.
  for (const type of ['pointerdown', 'mousedown', 'mouseup', 'pointerup', 'touchstart']) {
    btn.addEventListener(type, (e) => e.stopPropagation(), true);
  }

  btn.addEventListener('click', async (e) => {
    e.preventDefault();
    e.stopPropagation();
    if (busy || !currentVideo) return;
    const pinId = pinIdForVideo(currentVideo);
    if (!pinId) {
      toast('شناسه‌ی پین پیدا نشد. پین را باز کنید و دوباره امتحان کنید.', true);
      return;
    }
    busy = true;
    btn.classList.add('pvd-busy');
    toast('در حال یافتن ویدیو…');
    try {
      const res = await chrome.runtime.sendMessage({ type: 'downloadPin', input: pinId, pageUrl: location.href });
      if (!res?.ok) throw new Error(res?.error || 'خطای ناشناخته');
      toast(res.data.count > 1 ? `دانلود ${res.data.count} ویدیو شروع شد.` : 'دانلود شروع شد.');
    } catch (err) {
      toast(err.message, true);
    } finally {
      busy = false;
      btn.classList.remove('pvd-busy');
    }
  });

  // ---- Messages from the extension ----------------------------------------
  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg.type === 'toast') {
      toast(msg.text, msg.isError);
    } else if (msg.type === 'listVideoPins') {
      const ids = new Set();
      for (const v of document.querySelectorAll('video')) {
        const id = pinIdForVideo(v);
        if (id) ids.add(id);
      }
      sendResponse({ pinIds: [...ids] });
    }
  });
})();
