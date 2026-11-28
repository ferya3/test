const $ = (id) => document.getElementById(id);
const form = $('form');
const input = $('input');
const findBtn = $('find');
const statusEl = $('status');
const results = $('results');

let activeTab = null;

function setStatus(text, isError = false) {
  statusEl.textContent = text;
  statusEl.classList.toggle('error', isError);
}

function send(message) {
  return chrome.runtime.sendMessage({ ...message, pageUrl: activeTab?.url }).then((res) => {
    if (!res?.ok) throw new Error(res?.error || 'خطای ناشناخته');
    return res.data;
  });
}

function formatDuration(ms) {
  if (!ms) return '';
  const s = Math.round(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

function el(tag, props = {}, children = []) {
  const node = Object.assign(document.createElement(tag), props);
  for (const c of children) node.append(c);
  return node;
}

function renderVideos({ pinId, title, videos }) {
  results.replaceChildren();
  videos.forEach((video, index) => {
    const qualities = el('div', { className: 'qualities' });
    video.variants.forEach((v, i) => {
      const b = el('button', {
        type: 'button',
        className: i === 0 ? '' : 'secondary',
        textContent: v.label || 'MP4',
        title: v.width && v.height ? `${v.width}×${v.height}` : '',
      });
      b.addEventListener('click', async () => {
        b.disabled = true;
        try {
          await send({ type: 'downloadUrl', pinId, title, url: v.url, index, count: videos.length, label: i === 0 ? '' : v.label });
          setStatus('دانلود شروع شد.');
        } catch (e) {
          setStatus(e.message, true);
        } finally {
          b.disabled = false;
        }
      });
      qualities.append(b);
    });

    const thumb = el('img', { alt: '' });
    if (video.thumbnail) thumb.src = video.thumbnail;

    const meta = [videos.length > 1 ? `ویدیوی ${index + 1} از ${videos.length}` : '', formatDuration(video.duration)]
      .filter(Boolean)
      .join(' · ');

    results.append(
      el('div', { className: 'video' }, [
        thumb,
        el('div', { className: 'info' }, [
          el('div', { className: 'title', textContent: title || `پین ${pinId}` }),
          el('div', { className: 'meta', textContent: meta || 'انتخاب کیفیت:' }),
          qualities,
        ]),
      ])
    );
  });
}

async function lookup(value) {
  results.replaceChildren();
  if (!value.trim()) {
    setStatus('لینک یک پین را وارد کنید.', true);
    return;
  }
  findBtn.disabled = true;
  setStatus('در حال یافتن ویدیو…');
  try {
    const data = await send({ type: 'getVideos', input: value });
    renderVideos(data);
    setStatus(data.videos.length > 1 ? `${data.videos.length} ویدیو پیدا شد.` : 'ویدیو پیدا شد. کیفیت را انتخاب کنید.');
  } catch (e) {
    setStatus(e.message, true);
  } finally {
    findBtn.disabled = false;
  }
}

form.addEventListener('submit', (e) => {
  e.preventDefault();
  lookup(input.value);
});

async function listPagePins() {
  if (!activeTab?.id) return;
  let res;
  try {
    res = await chrome.tabs.sendMessage(activeTab.id, { type: 'listVideoPins' });
  } catch {
    return; // not a Pinterest tab, or the page was open before the extension was installed
  }
  const currentId = (activeTab.url.match(/\/pin\/(?:[^/?#]*--)?(\d{5,})/) || [])[1];
  const ids = (res?.pinIds || []).filter((id) => id !== currentId);
  if (!ids.length) return;

  const list = $('page-pins');
  for (const id of ids) {
    const b = el('button', { type: 'button', className: 'secondary', textContent: 'دانلود' });
    b.addEventListener('click', async () => {
      b.disabled = true;
      try {
        const data = await send({ type: 'downloadPin', input: id });
        b.textContent = data.count > 1 ? `✓ ${data.count}` : '✓';
      } catch (e) {
        setStatus(e.message, true);
        b.disabled = false;
      }
    });
    list.append(el('div', { className: 'pin-row' }, [el('code', { textContent: id }), b]));
  }
  $('page-section').hidden = false;
}

(async () => {
  [activeTab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const url = activeTab?.url || '';
  if (/\/pin\/(?:[^/?#]*--)?\d{5,}/.test(url)) {
    input.value = url;
    lookup(url);
  } else {
    input.focus();
  }
  listPagePins();
})();
