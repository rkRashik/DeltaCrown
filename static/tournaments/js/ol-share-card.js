/* Shareable leaderboard image (TCR-19).
 *
 * OLShareCard.open({ event, game, url, title, unit, note, rows: [{rank, name, value, sub, img}] })
 * draws a branded PNG on a canvas in the page's own font: portrait 1080x1350 (Facebook, Instagram) or
 * landscape 1200x675 (Discord, X). The dialog offers Download, Share (phones: the system share sheet)
 * and Copy image. Avatars that cannot be read cross-origin fall back to initials, so the canvas never taints.
 */
;(function () {
  'use strict';

  var GOLD = '#CFA75A';
  var INK = '#F4F1EA';
  var MUTED = '#9C968B';
  var LINE = 'rgba(255,255,255,0.08)';
  var BG = '#0B0C0E';
  var PANEL = '#141518';
  var FORMATS = {
    portrait: { w: 1080, h: 1350, label: 'Portrait', hint: 'Facebook, Instagram' },
    landscape: { w: 1200, h: 675, label: 'Landscape', hint: 'Discord, X' },
  };

  var state = { data: null, format: 'portrait', blob: null, dialog: null, images: {} };

  function font() {
    var f = getComputedStyle(document.body).fontFamily || '';
    return f || 'system-ui, -apple-system, "Segoe UI", sans-serif';
  }

  function loadImage(src) {
    if (!src) return Promise.resolve(null);
    if (state.images[src] !== undefined) return Promise.resolve(state.images[src]);
    return new Promise(function (resolve) {
      var img = new Image();
      img.crossOrigin = 'anonymous';
      img.onload = function () { state.images[src] = img; resolve(img); };
      img.onerror = function () { state.images[src] = null; resolve(null); };
      img.src = src;
    });
  }

  function fit(ctx, text, max) {
    text = String(text || '');
    if (ctx.measureText(text).width <= max) return text;
    while (text.length > 1 && ctx.measureText(text + '…').width > max) text = text.slice(0, -1);
    return text + '…';
  }

  var d_lower = false;  // "fewer is better" boards (fouls, goals conceded) fill the bar toward the best
  function num(v) { return parseFloat(String(v).replace(/[^0-9.\-]/g, '')) || 0; }

  function roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  function avatar(ctx, row, cx, cy, r, ring) {
    ctx.save();
    if (ring) {
      ctx.beginPath(); ctx.arc(cx, cy, r + 10, 0, Math.PI * 2); ctx.strokeStyle = GOLD; ctx.lineWidth = 4; ctx.stroke();
    }
    ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.closePath();
    ctx.fillStyle = '#23252A'; ctx.fill();
    ctx.clip();
    var img = state.images[row.img];
    if (img) {
      var s = Math.max((r * 2) / img.width, (r * 2) / img.height);
      ctx.drawImage(img, cx - (img.width * s) / 2, cy - (img.height * s) / 2, img.width * s, img.height * s);
    } else {
      ctx.fillStyle = '#C9C3B8';
      ctx.font = '700 ' + Math.round(r * 0.9) + 'px ' + font();
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillText(String(row.name || '?').trim().charAt(0).toUpperCase(), cx, cy + 2);
    }
    ctx.restore();
  }

  function background(ctx, w, h) {
    ctx.fillStyle = BG; ctx.fillRect(0, 0, w, h);
    var g = ctx.createRadialGradient(w * 0.92, -h * 0.05, 0, w * 0.92, -h * 0.05, w * 0.85);
    g.addColorStop(0, 'rgba(207,167,90,0.20)'); g.addColorStop(1, 'rgba(207,167,90,0)');
    ctx.fillStyle = g; ctx.fillRect(0, 0, w, h);
    ctx.strokeStyle = 'rgba(255,255,255,0.035)'; ctx.lineWidth = 1;  // quiet pitch-line grid
    for (var x = 0; x < w; x += 90) { ctx.beginPath(); ctx.moveTo(x + 0.5, 0); ctx.lineTo(x + 0.5, h); ctx.stroke(); }
  }

  function header(ctx, d, pad, w, top) {
    ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
    ctx.fillStyle = GOLD; ctx.fillRect(pad, top, 56, 6);
    ctx.font = '600 28px ' + font(); ctx.fillStyle = MUTED;
    ctx.fillText(fit(ctx, [d.game, d.event].filter(Boolean).join('  ·  '), w - pad * 2), pad, top + 52);
  }

  function footer(ctx, d, pad, w, h) {
    ctx.strokeStyle = LINE; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(pad, h - 96); ctx.lineTo(w - pad, h - 96); ctx.stroke();
    ctx.font = '800 30px ' + font(); ctx.fillStyle = INK; ctx.textAlign = 'left';
    ctx.fillText('OwnLobby', pad, h - 46);
    var host = '';
    try { host = d.url ? new URL(d.url).host + new URL(d.url).pathname.replace(/\/$/, '') : ''; } catch (e) { host = ''; }
    ctx.font = '500 24px ' + font(); ctx.fillStyle = MUTED; ctx.textAlign = 'right';
    ctx.fillText(fit(ctx, host, w * 0.62), w - pad, h - 48);
    ctx.textAlign = 'left';
  }

  function leader(ctx, d, x, y, w, h) {
    var lead = d.rows[0];
    roundRect(ctx, x, y, w, h, 32); ctx.fillStyle = PANEL; ctx.fill();
    ctx.strokeStyle = 'rgba(207,167,90,0.38)'; ctx.lineWidth = 2; ctx.stroke();
    ctx.save(); roundRect(ctx, x, y, w, h, 32); ctx.clip();
    ctx.font = '900 ' + Math.round(h * 1.05) + 'px ' + font(); ctx.textAlign = 'right'; ctx.textBaseline = 'alphabetic';
    ctx.strokeStyle = 'rgba(207,167,90,0.10)'; ctx.lineWidth = 3;  // ghost of the number behind the leader
    ctx.strokeText(String(lead.value), x + w + h * 0.08, y + h * 0.98);
    ctx.restore();
    var r = Math.min(h * 0.27, 84);
    avatar(ctx, lead, x + 40 + r + 10, y + h / 2, r, true);
    var tx = x + 40 + (r + 10) * 2 + 34;
    var valW = Math.min(w * 0.34, 300);
    ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
    ctx.font = '700 24px ' + font(); ctx.fillStyle = GOLD;
    ctx.fillText('No. 1', tx, y + h / 2 - 46);
    ctx.font = '800 ' + Math.round(Math.min(56, h * 0.2)) + 'px ' + font(); ctx.fillStyle = INK;
    ctx.fillText(fit(ctx, lead.name, x + w - valW - tx - 24), tx, y + h / 2 + 14);
    ctx.font = '500 24px ' + font(); ctx.fillStyle = MUTED;
    ctx.fillText(fit(ctx, lead.sub || '', x + w - valW - tx - 24), tx, y + h / 2 + 54);
    ctx.textAlign = 'right';
    ctx.font = '900 ' + Math.round(Math.min(132, h * 0.5)) + 'px ' + font(); ctx.fillStyle = GOLD;
    ctx.fillText(String(lead.value), x + w - 40, y + h / 2 + 30);
    ctx.font = '600 24px ' + font(); ctx.fillStyle = MUTED;
    ctx.fillText(d.unit || '', x + w - 44, y + h / 2 + 70);
    ctx.textAlign = 'left';
  }

  function list(ctx, rows, x, y, w, rowH, best) {
    rows.forEach(function (row, i) {
      var cy = y + i * rowH;
      if (i) { ctx.strokeStyle = LINE; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(x, cy); ctx.lineTo(x + w, cy); ctx.stroke(); }
      var mid = cy + rowH / 2;
      ctx.textBaseline = 'middle'; ctx.textAlign = 'center';
      ctx.font = '700 28px ' + font(); ctx.fillStyle = MUTED;
      ctx.fillText(String(row.rank), x + 22, mid);
      avatar(ctx, row, x + 86, mid, Math.min(26, rowH * 0.3), false);
      ctx.textAlign = 'right'; ctx.font = '800 36px ' + font(); ctx.fillStyle = INK;
      ctx.fillText(String(row.value), x + w, mid);
      var vw = ctx.measureText(String(row.value)).width;
      ctx.textAlign = 'left'; ctx.font = '650 32px ' + font(); ctx.fillStyle = INK;
      ctx.fillText(fit(ctx, row.name, w - 140 - vw - 24), x + 130, mid - 4);
      var v = num(row.value);
      var share = best ? Math.max(0.04, Math.min(1, d_lower ? best / (v || best) : v / best)) : 0;
      ctx.fillStyle = 'rgba(255,255,255,0.08)'; roundRect(ctx, x + 130, mid + 24, w - 130, 5, 3); ctx.fill();
      ctx.fillStyle = GOLD; roundRect(ctx, x + 130, mid + 24, (w - 130) * share, 5, 3); ctx.fill();
    });
    ctx.textBaseline = 'alphabetic';
  }

  function draw(d, format) {
    d_lower = !!d.lower;
    var f = FORMATS[format];
    var canvas = document.createElement('canvas');
    canvas.width = f.w; canvas.height = f.h;
    var ctx = canvas.getContext('2d');
    background(ctx, f.w, f.h);
    if (format === 'portrait') {
      var pad = 72;
      header(ctx, d, pad, f.w, 72);
      ctx.font = '850 92px ' + font(); ctx.fillStyle = INK; ctx.textAlign = 'left';
      ctx.fillText(fit(ctx, d.title, f.w - pad * 2), pad, 250);
      if (d.note) { ctx.font = '500 26px ' + font(); ctx.fillStyle = MUTED; ctx.fillText(d.note, pad, 296); }
      leader(ctx, d, pad, 330, f.w - pad * 2, 290);
      list(ctx, d.rows.slice(1, 8), pad, 660, f.w - pad * 2, 82, num(d.rows[0].value));
      footer(ctx, d, pad, f.w, f.h);
    } else {
      var p = 56;
      header(ctx, d, p, f.w, 48);
      ctx.font = '850 64px ' + font(); ctx.fillStyle = INK; ctx.textAlign = 'left';
      ctx.fillText(fit(ctx, d.title, f.w * 0.5 - p), p, 190);
      if (d.note) { ctx.font = '500 22px ' + font(); ctx.fillStyle = MUTED; ctx.fillText(fit(ctx, d.note, f.w * 0.5 - p), p, 226); }
      leader(ctx, d, p, 256, f.w * 0.5 - p - 12, 260);
      list(ctx, d.rows.slice(1, 6), f.w * 0.5 + 28, 150, f.w * 0.5 - p - 28, 74, num(d.rows[0].value));
      footer(ctx, d, p, f.w, f.h);
    }
    return canvas;
  }

  function el(tag, attrs, html) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
    if (html != null) n.innerHTML = html;
    return n;
  }

  function filename() {
    var base = (state.data.title + ' ' + state.data.event).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
    return (base || 'leaderboard').slice(0, 60) + '-' + state.format + '.png';
  }

  function render() {
    var dlg = state.dialog;
    var canvas = draw(state.data, state.format);
    var img = dlg.querySelector('.olsc-preview img');
    img.src = canvas.toDataURL('image/png');
    img.alt = state.data.title + ' leaderboard image, ' + FORMATS[state.format].label.toLowerCase();
    state.blob = null;
    canvas.toBlob(function (blob) { state.blob = blob; }, 'image/png');
    dlg.querySelectorAll('[data-olsc-format]').forEach(function (b) {
      b.setAttribute('aria-pressed', String(b.getAttribute('data-olsc-format') === state.format));
    });
  }

  function status(msg) {
    var s = state.dialog.querySelector('.olsc-status');
    s.textContent = msg;
  }

  function download() {
    var a = document.createElement('a');
    a.href = state.dialog.querySelector('.olsc-preview img').src;
    a.download = filename();
    document.body.appendChild(a); a.click(); a.remove();
    status('Image saved.');
  }

  function shareFile() {
    if (!state.blob) { status('Still preparing the image. Try again in a moment.'); return; }
    var file = new File([state.blob], filename(), { type: 'image/png' });
    var text = state.data.title + ' · ' + state.data.event + (state.data.url ? '\n' + state.data.url : '');
    navigator.share({ files: [file], title: state.data.title, text: text }).catch(function (e) {
      if (e && e.name !== 'AbortError') status('Sharing did not work here. Use Download instead.');
    });
  }

  function copyImage() {
    if (!state.blob) { status('Still preparing the image. Try again in a moment.'); return; }
    navigator.clipboard.write([new ClipboardItem({ 'image/png': state.blob })]).then(function () {
      status('Image copied. Paste it into Discord or Facebook.');
    }).catch(function () { status('Copy is blocked in this browser. Use Download instead.'); });
  }

  function build() {
    var canShare = !!(navigator.canShare && window.File && navigator.canShare({ files: [new File([''], 'x.png', { type: 'image/png' })] }));
    var canCopy = !!(navigator.clipboard && window.ClipboardItem);
    var dlg = el('dialog', { class: 'olsc', 'aria-labelledby': 'olsc-title' });
    dlg.innerHTML =
      '<form method="dialog" class="olsc-box">' +
        '<header class="olsc-head"><h2 id="olsc-title">Share image</h2>' +
        '<button class="olsc-x" value="close" aria-label="Close">×</button></header>' +
        '<div class="olsc-seg" role="group" aria-label="Image size">' +
          Object.keys(FORMATS).map(function (k) {
            return '<button type="button" data-olsc-format="' + k + '" aria-pressed="false"><b>' + FORMATS[k].label + '</b><small>' + FORMATS[k].hint + '</small></button>';
          }).join('') +
        '</div>' +
        '<div class="olsc-preview"><img alt=""></div>' +
        '<div class="olsc-actions">' +
          '<button type="button" class="olsc-btn is-primary" data-olsc="download">Download PNG</button>' +
          (canShare ? '<button type="button" class="olsc-btn" data-olsc="share">Share…</button>' : '') +
          (canCopy ? '<button type="button" class="olsc-btn" data-olsc="copy">Copy image</button>' : '') +
        '</div>' +
        '<p class="olsc-status" role="status" aria-live="polite"></p>' +
      '</form>';
    dlg.addEventListener('click', function (e) {
      var f = e.target.closest('[data-olsc-format]');
      if (f) { state.format = f.getAttribute('data-olsc-format'); render(); return; }
      var a = e.target.closest('[data-olsc]');
      if (!a) { if (e.target === dlg) dlg.close(); return; }
      var act = a.getAttribute('data-olsc');
      if (act === 'download') download();
      else if (act === 'share') shareFile();
      else if (act === 'copy') copyImage();
    });
    document.body.appendChild(dlg);
    return dlg;
  }

  function open(data) {
    if (!data || !data.rows || !data.rows.length) return;
    state.data = data;
    state.dialog = state.dialog || build();
    state.dialog.querySelector('#olsc-title').textContent = 'Share ' + data.title;
    status('');
    var ready = (document.fonts && document.fonts.ready) ? document.fonts.ready : Promise.resolve();
    Promise.all([ready].concat(data.rows.slice(0, 8).map(function (r) { return loadImage(r.img); }))).then(render);
    if (typeof state.dialog.showModal === 'function') state.dialog.showModal();
    else state.dialog.setAttribute('open', '');
  }

  window.OLShareCard = { open: open, draw: draw };
})();
