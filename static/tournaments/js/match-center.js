/* Match Center card behaviour (page, Hub sheet, Arena): plays highlights and opens images in one native dialog. */
(function () {
  'use strict';
  if (window.__mccBound) return;
  window.__mccBound = true;

  let dialog = null;
  function ensureDialog() {
    if (dialog) return dialog;
    dialog = document.createElement('dialog');
    dialog.className = 'mcc-dialog';
    dialog.setAttribute('aria-label', 'Highlight player');
    dialog.innerHTML = '<div class="mcc-dialog__frame"></div><button type="button" class="mcc-dialog__close" aria-label="Close">&times;</button>';
    dialog.querySelector('.mcc-dialog__close').addEventListener('click', () => dialog.close());
    dialog.addEventListener('click', (e) => { if (e.target === dialog) dialog.close(); });
    dialog.addEventListener('close', () => { dialog.querySelector('.mcc-dialog__frame').innerHTML = ''; });
    document.body.appendChild(dialog);
    return dialog;
  }

  function safeUrl(raw) {
    try {
      const u = new URL(raw, window.location.origin);
      return (u.protocol === 'https:' || u.origin === window.location.origin) ? u.href : '';
    } catch (e) { return ''; }
  }

  function open(kind, raw) {
    const url = safeUrl(raw);
    if (!url) return;
    const d = ensureDialog();
    const frame = d.querySelector('.mcc-dialog__frame');
    const el = document.createElement(kind === 'image' ? 'img' : 'iframe');
    el.src = url;
    if (kind === 'image') { el.alt = ''; } else {
      el.title = 'Highlight';
      el.allow = 'autoplay; encrypted-media; picture-in-picture; fullscreen';
      el.allowFullscreen = true;
      el.referrerPolicy = 'strict-origin-when-cross-origin';
    }
    frame.replaceChildren(el);
    if (typeof d.showModal === 'function') d.showModal(); else window.open(url, '_blank', 'noopener');
  }

  document.addEventListener('click', (e) => {
    const play = e.target.closest('[data-mcc-play]');
    if (play) { e.preventDefault(); open('video', play.getAttribute('data-mcc-play')); return; }
    const img = e.target.closest('[data-mcc-image]');
    if (img) { e.preventDefault(); open('image', img.getAttribute('data-mcc-image')); }
  });
})();

/* Valorant / CS2 / MLBB: tap a map to see that map's scoreboard; "All maps" returns to the match total. */
(function () {
  const tabs = document.querySelectorAll('[data-map-tab]');
  if (!tabs.length) return;
  const all = document.querySelector('[data-map-all]');
  const panels = document.querySelectorAll('[data-map-panel]');
  function show(n) {
    panels.forEach(function (p) { p.hidden = p.getAttribute('data-map-panel') !== String(n); });
    if (all) all.hidden = !!n && !!document.querySelector('[data-map-panel="' + n + '"]');
    tabs.forEach(function (t) { t.setAttribute('aria-pressed', t.getAttribute('data-map-tab') === String(n) ? 'true' : 'false'); });
  }
  tabs.forEach(function (t) {
    const n = t.getAttribute('data-map-tab');
    if (!document.querySelector('[data-map-panel="' + n + '"]')) return;
    t.classList.add('is-tab');
    t.addEventListener('click', function () { show(t.getAttribute('aria-pressed') === 'true' ? 0 : n); });
    t.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); t.click(); } });
  });
  document.addEventListener('click', function (e) { if (e.target.closest('[data-map-clear]')) show(0); });
})();
