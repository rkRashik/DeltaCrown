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

  /* A highlight plays in the page, above its strip; only images use the popup. */
  function closeHere() {
    document.querySelectorAll('.mcc-inl').forEach((n) => n.remove());
    document.querySelectorAll('.mcc-hl__item.is-playing').forEach((n) => n.classList.remove('is-playing'));
  }
  function playHere(item) {
    const url = safeUrl(item.getAttribute('data-mcc-play'));
    if (!url) return;
    closeHere();
    const box = document.createElement('div');
    box.className = 'mcc-inl';
    const frame = document.createElement('iframe');
    frame.src = url; frame.title = 'Highlight';
    frame.allow = 'autoplay; encrypted-media; picture-in-picture; fullscreen';
    frame.allowFullscreen = true; frame.referrerPolicy = 'strict-origin-when-cross-origin';
    const x = document.createElement('button');
    x.type = 'button'; x.setAttribute('data-mcc-inl-close', ''); x.setAttribute('aria-label', 'Close the video'); x.innerHTML = '&times;';
    box.append(frame, x);
    const strip = item.closest('.mcc-hl');
    strip.parentNode.insertBefore(box, strip);
    item.classList.add('is-playing');
    box.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }

  document.addEventListener('click', (e) => {
    const play = e.target.closest('[data-mcc-play]');
    if (play) { e.preventDefault(); playHere(play); return; }
    const shut = e.target.closest('[data-mcc-inl-close]');
    if (shut) { closeHere(); return; }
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

/* Scores count up once when the page opens, so a result lands with a little drama. */
(function () {
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  document.querySelectorAll('#mc-score1, #mc-score2').forEach(function (el) {
    const end = parseInt(el.textContent, 10);
    if (!(end > 0) || end > 99) return;
    const t0 = performance.now();
    (function tick(now) {
      const k = Math.min(1, (now - t0) / 700);
      el.textContent = Math.round(end * (1 - Math.pow(1 - k, 3)));
      if (k < 1) requestAnimationFrame(tick); else el.textContent = end;
    })(t0);
  });
})();
