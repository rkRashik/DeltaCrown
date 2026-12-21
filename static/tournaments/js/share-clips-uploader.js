/**
 * OwnLobby Share Clips Uploader
 *
 * Reusable, CSP-safe, mobile-first multi-video resumable uploader.
 * - Direct browser-to-Google Drive chunked resumable upload (default)
 * - Automatic adaptive chunk sizing & retries with server-side resume offset sync
 * - Seamless fallback to OwnLobby streaming chunk endpoint when CORS/WebView blocks direct PUT
 * - Zero Drive OAuth credentials ever sent to browser
 */
;(function () {
  'use strict';

  const GRANULAR_BYTES = 256 * 1024; // 256 KiB (Google Drive resumable chunk requirement)
  const MIN_CHUNK_BYTES = 2 * GRANULAR_BYTES; // 512 KiB
  const MAX_DIRECT_CHUNK_BYTES = 32 * GRANULAR_BYTES; // 8 MiB
  const MAX_CONCURRENT_UPLOADS = 2;
  const MAX_CHUNK_RETRIES = 3;

  function esc(str) {
    const d = document.createElement('div');
    d.textContent = str == null ? '' : String(str);
    return d.innerHTML;
  }

  function formatBytes(bytes) {
    const n = Number(bytes || 0);
    if (n <= 0) return '0 B';
    const units = ['B', 'KB', 'MB', 'GB'];
    const idx = Math.min(units.length - 1, Math.floor(Math.log(n) / Math.log(1024)));
    return `${(n / Math.pow(1024, idx)).toFixed(idx === 0 ? 0 : 1)} ${units[idx]}`;
  }

  function formatEta(seconds) {
    if (!Number.isFinite(seconds) || seconds <= 0) return '';
    const s = Math.ceil(seconds);
    if (s < 60) return `${s}s left`;
    const m = Math.floor(s / 60);
    const rem = s % 60;
    if (m < 60) return `${m}m ${rem}s left`;
    const h = Math.floor(m / 60);
    return `${h}h ${m % 60}m left`;
  }

  function resolveCsrfToken(rootEl, config) {
    if (config && config.csrfToken) return String(config.csrfToken);
    const fromRoot = rootEl && rootEl.querySelector('input[name="csrfmiddlewaretoken"]');
    if (fromRoot && fromRoot.value) return fromRoot.value;
    const fromDoc = document.querySelector('input[name="csrfmiddlewaretoken"]');
    if (fromDoc && fromDoc.value) return fromDoc.value;
    const meta = document.querySelector('meta[name="csrf-token"], meta[name="csrfmiddlewaretoken"]');
    if (meta && meta.getAttribute('content')) return meta.getAttribute('content');
    const cookieMatch = String(document.cookie || '').match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return cookieMatch ? decodeURIComponent(cookieMatch[1]) : '';
  }

  function randomIdempotencyKey() {
    if (window.crypto && typeof window.crypto.randomUUID === 'function') {
      return window.crypto.randomUUID();
    }
    return `clip-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
  }

  const ICON = {
    video: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="6" width="13" height="12" rx="3"/><path d="M16 10.5l5-3v9l-5-3"/></svg>',
    check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>',
    warn: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M12 7v6M12 17h.01"/></svg>',
    close: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg>',
    retry: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4v7h-7"/></svg>',
  };

  const MIME_EXT = {
    'video/mp4': 'mp4', 'video/quicktime': 'mov', 'video/webm': 'webm', 'video/x-matroska': 'mkv',
    'video/x-msvideo': 'avi', 'video/x-m4v': 'm4v', 'video/3gpp': '3gp', 'video/mpeg': 'mp4',
  };

  /** Phones sometimes hand over a video with no file extension; derive one from its type. */
  function uploadNameFor(file) {
    const name = String(file.name || 'clip');
    if (/\.[A-Za-z0-9]{2,5}$/.test(name)) return name;
    const ext = MIME_EXT[String(file.type || '').toLowerCase()];
    return ext ? `${name}.${ext}` : name;
  }

  const FRIENDLY = {
    rate_limited: 'Too many uploads right now. Please wait a few minutes and try again.',
    quota_exceeded: 'The upload space is full. Please tell the organizer.',
    drive_storage_full: 'The organizer storage is full. Please tell the organizer.',
    file_too_large: 'This video is too large to upload.',
    unsupported_extension: 'This video format is not supported.',
    unsupported_mime: 'Please choose a video file.',
    invalid_video_header: 'This file does not look like a video.',
    session_expired: 'This upload timed out. Tap retry to start again.',
  };
  const CLOSED_CODES = ['clips_disabled', 'guest_link_revoked', 'invalid_guest_token', 'members_only_auth_required', 'not_participant', 'drive_not_connected', 'folder_not_configured', 'access_changed'];

  function friendlyMessage(err) {
    if (err && err.code && FRIENDLY[err.code]) return FRIENDLY[err.code];
    if (err && /^(drive|folder|file|size|duplicate|invalid_drive|missing_)/.test(err.code || '')) return 'We could not confirm this upload. Tap retry.';
    const msg = (err && err.message) ? String(err.message) : '';
    if (!msg || /^Request failed|HTTP \d+|Network or CORS/i.test(msg)) return 'Upload stopped. Check your internet and tap retry.';
    return msg;
  }

  /** First-frame preview from the local file. Cheap, no upload, falls back to an icon. */
  function makeThumb(file, imgEl) {
    let url = '';
    try { url = URL.createObjectURL(file); } catch (e) { return; }
    const v = document.createElement('video');
    v.muted = true; v.playsInline = true; v.preload = 'metadata';
    const done = () => { try { URL.revokeObjectURL(url); } catch (e) { /* noop */ } v.removeAttribute('src'); v.load(); };
    const timer = setTimeout(done, 6000);
    v.addEventListener('loadeddata', () => { try { v.currentTime = Math.min(0.5, (v.duration || 1) / 2); } catch (e) { /* noop */ } }, { once: true });
    v.addEventListener('seeked', () => {
      try {
        const c = document.createElement('canvas');
        const size = 112;
        c.width = size; c.height = size;
        const ctx = c.getContext('2d');
        const r = Math.max(size / v.videoWidth, size / v.videoHeight);
        const w = v.videoWidth * r; const h = v.videoHeight * r;
        ctx.drawImage(v, (size - w) / 2, (size - h) / 2, w, h);
        imgEl.src = c.toDataURL('image/jpeg', 0.72);
      } catch (e) { /* tainted or unsupported codec: keep the icon */ }
      clearTimeout(timer); done();
    }, { once: true });
    v.addEventListener('error', () => { clearTimeout(timer); done(); }, { once: true });
    v.src = url;
  }

  function waitForOnline(maxMs) {
    if (navigator.onLine !== false) return Promise.resolve();
    return new Promise((resolve) => {
      const t = setTimeout(finish, maxMs);
      function finish() { clearTimeout(t); window.removeEventListener('online', finish); resolve(); }
      window.addEventListener('online', finish, { once: true });
    });
  }

  function mount(rootEl, initialConfig) {
    if (!rootEl) return null;
    if (rootEl._ocClipController) {
      if (initialConfig) rootEl._ocClipController.updateConfig(initialConfig);
      return rootEl._ocClipController;
    }

    let config = Object.assign({}, initialConfig || {});
    if (!config.sessionInitUrl && rootEl.dataset.clipsConfig) {
      try {
        config = Object.assign(JSON.parse(rootEl.dataset.clipsConfig), config);
      } catch (e) { /* ignore */ }
    }

    const fileInput = rootEl.querySelector('[data-clips-input]');
    const dropzone = rootEl.querySelector('[data-clips-dropzone]');
    const queueEl = rootEl.querySelector('[data-clips-queue]');
    const alertEl = rootEl.querySelector('[data-clips-alert]');
    const summaryEl = rootEl.querySelector('[data-clips-summary]');
    const doneEl = rootEl.querySelector('[data-clips-done]');
    const doneTitleEl = rootEl.querySelector('[data-clips-done-title]');
    const moreBtn = rootEl.querySelector('[data-clips-more]');
    const hintEl = rootEl.querySelector('[data-clips-hint]');
    const pickLabel = rootEl.querySelector('[data-clips-pick-label]');
    const matchSelect = rootEl.querySelector('[data-clips-match]');
    const noteInput = rootEl.querySelector('[data-clips-note]');
    const nameInput = rootEl.querySelector('[data-clips-name]'); // guest page only; signed-in uploads are named by the server

    if (hintEl && config.maxFileSizeMb) {
      const mb = Number(config.maxFileSizeMb);
      const size = mb >= 1024 ? `${+(mb / 1024).toFixed(1)} GB` : `${mb} MB`;
      hintEl.textContent = `Original quality. Up to ${config.maxFilesPerSession || 10} videos at a time, ${size} each.`;
    }

    const items = new Map(); // localId -> item state
    let activeUploads = 0;
    let wakeLock = null;
    let forceProxyMode = false; // Flipped automatically if browser/WebView blocks direct Drive CORS

    function showAlert(msg, kind) {
      if (!alertEl) return;
      if (!msg) {
        alertEl.className = 'oc-alert hidden';
        alertEl.textContent = '';
        return;
      }
      alertEl.className = `oc-alert${kind === 'ok' ? ' is-ok' : ''}`;
      alertEl.textContent = msg;
    }

    /** Link revoked, uploads switched off or access tightened while the page was open. */
    function closeUploads(message) {
      config.enabled = false;
      if (dropzone) dropzone.classList.add('hidden');
      showAlert(message || 'Uploads are closed. Ask the organizer for a new link.', 'error');
    }

    async function manageWakeLock() {
      if (!('wakeLock' in navigator)) return;
      try {
        if (activeUploads > 0 && !wakeLock) {
          wakeLock = await navigator.wakeLock.request('screen');
          wakeLock.addEventListener('release', () => { wakeLock = null; });
        } else if (activeUploads === 0 && wakeLock) {
          await wakeLock.release();
          wakeLock = null;
        }
      } catch { /* unsupported or battery saver */ }
    }

    function updateBeforeUnload() {
      if (activeUploads > 0) {
        window.onbeforeunload = () => 'Clips are still uploading. Leaving now will pause them.';
      } else if (window.onbeforeunload) {
        window.onbeforeunload = null;
      }
    }

    const ACTIVE = ['queued', 'preparing', 'uploading', 'verifying'];

    function renderSummary() {
      const all = Array.from(items.values());
      const done = all.filter((i) => i.status === 'completed').length;
      const active = all.filter((i) => ACTIVE.includes(i.status)).length;
      const problem = all.filter((i) => ['failed', 'cancelled'].includes(i.status)).length;

      if (summaryEl) {
        if (!all.length || (!active && !problem)) {
          summaryEl.classList.add('hidden');
        } else {
          summaryEl.classList.remove('hidden');
          summaryEl.innerHTML = active
            ? `<b>${done} of ${all.length}</b> uploaded. Keep this page open.`
            : `<b>${done} of ${all.length}</b> uploaded. Tap retry on the rest.`;
        }
      }
      if (doneEl) {
        const finished = all.length > 0 && !active && !problem && done === all.length;
        doneEl.classList.toggle('hidden', !finished);
        if (finished && doneTitleEl) doneTitleEl.textContent = done === 1 ? 'Video uploaded' : `${done} videos uploaded`;
        if (dropzone) dropzone.classList.toggle('hidden', finished || !config.enabled);
      }
      if (pickLabel) pickLabel.textContent = all.length ? 'Add more videos' : 'Choose videos';
      const stage = !all.length ? 'idle' : (!active && !problem && done === all.length ? 'done' : 'busy');
      const stageEl = rootEl.querySelector('[data-clips-stage]');
      if (stageEl) stageEl.setAttribute('data-clips-stage', stage);
    }

    function buildRow(item) {
      const li = document.createElement('li');
      li.dataset.clipId = item.localId;
      li.innerHTML = `
        <div class="oc-thumb">${ICON.video}<img alt="" hidden><span class="oc-thumb-badge"></span></div>
        <div class="oc-main">
          <div class="oc-name"></div>
          <div class="oc-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100"><i></i></div>
          <div class="oc-meta"></div>
        </div>
        <div class="oc-row-act"></div>`;
      item.el = {
        li,
        img: li.querySelector('img'),
        badge: li.querySelector('.oc-thumb-badge'),
        name: li.querySelector('.oc-name'),
        bar: li.querySelector('.oc-bar'),
        fill: li.querySelector('.oc-bar i'),
        meta: li.querySelector('.oc-meta'),
        act: li.querySelector('.oc-row-act'),
        actKey: '',
      };
      item.el.name.textContent = item.file.name || 'Video';
      item.el.img.addEventListener('load', () => { item.el.img.hidden = false; });
      makeThumb(item.file, item.el.img);
      queueEl.appendChild(li);
      return item.el;
    }

    function renderItem(item) {
      if (!queueEl) return;
      const el = item.el || buildRow(item);
      const total = item.file.size;
      const pct = total > 0 ? Math.min(100, Math.round((item.bytesUploaded / total) * 100)) : 0;
      const st = item.status;

      el.li.className = `oc-row is-${st}`;
      el.fill.style.width = `${st === 'completed' ? 100 : (st === 'cancelled' ? 0 : pct)}%`;
      el.bar.setAttribute('aria-valuenow', String(pct));
      el.bar.setAttribute('aria-label', `${item.file.name} ${pct}%`);

      let meta = '';
      if (st === 'queued') meta = 'Waiting';
      else if (st === 'preparing') meta = 'Getting ready';
      else if (st === 'uploading') {
        const parts = [item.retryNote || `${pct}%`];
        if (!item.retryNote && item.speedBps > 0) parts.push(`${formatBytes(item.speedBps)}/s`);
        if (!item.retryNote && item.etaSeconds > 0) parts.push(formatEta(item.etaSeconds));
        meta = parts.join(' · ');
      } else if (st === 'verifying') meta = 'Finishing';
      else if (st === 'completed') meta = `Uploaded · ${formatBytes(total)}`;
      else if (st === 'cancelled') meta = 'Cancelled';
      else if (st === 'failed') meta = item.error || 'Upload stopped. Tap retry.';
      if (el.meta.textContent !== meta) el.meta.textContent = meta;

      el.badge.innerHTML = st === 'completed' ? ICON.check : (st === 'failed' ? ICON.warn : '');

      const key = (['failed', 'cancelled'].includes(st) && config.enabled !== false) ? 'retry' : (['queued', 'preparing', 'uploading'].includes(st) ? 'cancel' : '');
      if (el.actKey !== key) {
        el.actKey = key;
        el.act.innerHTML = key === 'retry'
          ? `<button type="button" class="oc-icon-btn is-gold" data-clip-action="retry" aria-label="Retry ${esc(item.file.name)}">${ICON.retry}</button>`
          : key === 'cancel'
          ? `<button type="button" class="oc-icon-btn" data-clip-action="cancel" aria-label="Cancel ${esc(item.file.name)}">${ICON.close}</button>`
          : '';
      }
      renderSummary();
    }

    function validateFile(file) {
      if (!file || file.size <= 0) return 'This video is empty.';
      const maxMb = Number(config.maxFileSizeMb || 500);
      if (file.size > maxMb * 1024 * 1024) {
        const size = maxMb >= 1024 ? `${+(maxMb / 1024).toFixed(1)} GB` : `${maxMb} MB`;
        return `"${file.name}" is bigger than ${size}.`;
      }
      const looksVideo = /^video\//i.test(file.type || '') || !file.type;
      if (!looksVideo) return `"${file.name}" is not a video.`;
      const allowed = Array.isArray(config.allowedExtensions) ? config.allowedExtensions : [];
      if (allowed.length) {
        const ext = (uploadNameFor(file).split('.').pop() || '').toLowerCase();
        if (!allowed.includes(ext)) return `"${file.name}" is not a supported video format.`;
      }
      return '';
    }

    async function apiJson(url, options) {
      const headers = Object.assign({}, (options && options.headers) || {});
      headers['X-CSRFToken'] = resolveCsrfToken(rootEl, config);
      const resp = await fetch(url, Object.assign({}, options, { headers, credentials: 'same-origin' }));
      let data = {};
      try { data = await resp.json(); } catch { data = {}; }
      if (!resp.ok) {
        const err = new Error(data.error || `Request failed (${resp.status})`);
        err.code = data.code || 'http_error';
        err.status = resp.status;
        throw err;
      }
      return data;
    }

    function sendChunkXhr(item, { url, blob, start, end, total, useSessionHeaders }) {
      return new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        item.activeXhr = xhr;
        let lastLoaded = 0;
        let lastTick = performance.now();

        xhr.open('PUT', url, true);
        xhr.setRequestHeader('Content-Range', `bytes ${start}-${end}/${total}`);
        if (useSessionHeaders) {
          xhr.setRequestHeader('Content-Type', 'application/octet-stream');
          xhr.setRequestHeader('X-CSRFToken', resolveCsrfToken(rootEl, config));
          if (item.sessionToken) xhr.setRequestHeader('X-Clip-Session-Token', item.sessionToken);
        }

        xhr.upload.onprogress = (ev) => {
          if (!ev.lengthComputable) return;
          const now = performance.now();
          const dt = Math.max(0.05, (now - lastTick) / 1000);
          const delta = Math.max(0, ev.loaded - lastLoaded);
          lastLoaded = ev.loaded;
          lastTick = now;

          const instantBps = delta / dt;
          item.speedBps = item.speedBps ? (item.speedBps * 0.7 + instantBps * 0.3) : instantBps;
          item.bytesUploaded = Math.min(total, start + ev.loaded);
          const remaining = Math.max(0, total - item.bytesUploaded);
          item.etaSeconds = item.speedBps > 0 ? remaining / item.speedBps : 0;
          renderItem(item);
        };

        xhr.onload = () => {
          item.activeXhr = null;
          if (xhr.status === 308) {
            const range = xhr.getResponseHeader('Range') || '';
            const m = range.match(/bytes=\d+-(\d+)/i);
            const acked = m ? (Number(m[1]) + 1) : (end + 1);
            resolve({ completed: false, bytesUploaded: acked });
            return;
          }
          if (xhr.status >= 200 && xhr.status < 300) {
            let payload = {};
            try { payload = JSON.parse(xhr.responseText || '{}'); } catch { payload = {}; }
            resolve({
              completed: Boolean(payload.completed !== undefined ? payload.completed : true),
              bytesUploaded: Number(payload.bytes_uploaded || total),
              driveFileId: payload.drive_file_id || payload.id || '',
            });
            return;
          }
          const err = new Error(`Upload error (HTTP ${xhr.status})`);
          err.status = xhr.status;
          reject(err);
        };

        xhr.onerror = () => {
          item.activeXhr = null;
          const err = new Error('Network or CORS error during upload.');
          err.status = 0;
          err.isNetwork = true;
          reject(err);
        };

        xhr.onabort = () => {
          item.activeXhr = null;
          const err = new Error('Upload cancelled.');
          err.isAborted = true;
          reject(err);
        };

        xhr.send(blob);
      });
    }

    async function syncResumeOffset(item) {
      if (!item.statusUrl || !item.sessionToken) return item.bytesUploaded;
      try {
        const data = await apiJson(item.statusUrl, {
          method: 'GET',
          headers: { 'X-Clip-Session-Token': item.sessionToken },
        });
        if (['expired', 'cancelled', 'failed'].includes(data.status)) {
          // The old upload is closed: start a clean one (new idempotency key) instead of resuming it.
          item.sessionUuid = null;
          item.directUploadUrl = '';
          item.bytesUploaded = 0;
          item.idempotencyKey = randomIdempotencyKey();
          return 0;
        }
        item.bytesUploaded = Math.max(0, Number(data.bytes_uploaded || 0));
        return item.bytesUploaded;
      } catch {
        return item.bytesUploaded;
      }
    }

    async function runUpload(item) {
      if (item.cancelled) return;
      activeUploads += 1;
      updateBeforeUnload();
      manageWakeLock();

      try {
        item.status = 'preparing';
        item.error = '';
        item.retryNote = '';
        renderItem(item);

        // Reuse existing active session on retry when available, else initialize a new one
        if (item.sessionUuid && item.statusUrl) {
          await syncResumeOffset(item);
        }

        if (!item.sessionUuid) {
          const matchId = matchSelect ? (matchSelect.value || null) : (config.matchId || null);
          const note = noteInput ? noteInput.value.trim() : '';
          const initBody = {
            tournament_slug: config.tournamentSlug || '',
            guest_token: config.guestToken || '',
            source: config.source || 'hub',
            match_id: matchId,
            filename: uploadNameFor(item.file),
            mime_type: item.file.type || '',
            file_size_bytes: item.file.size,
            note,
            guest_name: nameInput ? nameInput.value.trim() : '',
            idempotency_key: item.idempotencyKey,
            preferred_mode: forceProxyMode ? 'proxy' : 'direct',
          };

          const session = await apiJson(config.sessionInitUrl, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(initBody),
          });
          item.sessionUuid = session.session_uuid;
          item.sessionToken = session.session_token;
          item.uploadMode = session.upload_mode || 'direct';
          item.directUploadUrl = session.direct_upload_url || '';
          item.proxyChunkUrl = session.proxy_chunk_url;
          item.completeUrl = session.complete_url;
          item.statusUrl = session.status_url;
          item.cancelUrl = session.cancel_url;
          item.proxyChunkBytes = Number(session.proxy_chunk_bytes || (2 * 1024 * 1024));
          item.chunkBytes = item.uploadMode === 'direct'
            ? Number(session.direct_chunk_bytes || (4 * 1024 * 1024))
            : item.proxyChunkBytes;
          item.bytesUploaded = Number(session.bytes_uploaded || 0);
        }

        item.status = 'uploading';
        renderItem(item);

        let offset = item.bytesUploaded || 0;
        let driveFileId = '';
        const total = item.file.size;

        while (offset < total) {
          if (item.cancelled) return;
          const useProxy = forceProxyMode || item.uploadMode === 'proxy' || !item.directUploadUrl;
          item.uploadMode = useProxy ? 'proxy' : 'direct';

          let chunkResult = null;
          let attempt = 0;
          let end = offset;
          while (attempt <= MAX_CHUNK_RETRIES) {
            if (item.cancelled) return;
            // Rebuilt on every attempt so a retry always starts at the byte Google confirmed.
            const maxChunk = useProxy ? item.proxyChunkBytes : MAX_DIRECT_CHUNK_BYTES;
            const chunkLen = Math.min(maxChunk, Math.max(MIN_CHUNK_BYTES, item.chunkBytes || (2 * 1024 * 1024)));
            end = Math.min(total - 1, offset + chunkLen - 1);
            // Align intermediate chunk end so (end - offset + 1) is an exact multiple of 256 KiB
            if (end < total - 1) {
              const alignedLen = Math.max(GRANULAR_BYTES, Math.floor((end - offset + 1) / GRANULAR_BYTES) * GRANULAR_BYTES);
              end = offset + alignedLen - 1;
            }
            const blob = item.file.slice(offset, end + 1);
            try {
              const t0 = performance.now();
              chunkResult = await sendChunkXhr(item, {
                url: useProxy ? item.proxyChunkUrl : item.directUploadUrl,
                blob,
                start: offset,
                end,
                total,
                useSessionHeaders: useProxy,
              });
              const elapsedSec = (performance.now() - t0) / 1000;
              // Adaptive chunk sizing
              if (!useProxy && elapsedSec < 0.8 && item.chunkBytes < MAX_DIRECT_CHUNK_BYTES) {
                item.chunkBytes = Math.min(MAX_DIRECT_CHUNK_BYTES, item.chunkBytes * 2);
              } else if (elapsedSec > 5 && item.chunkBytes > MIN_CHUNK_BYTES) {
                item.chunkBytes = Math.max(MIN_CHUNK_BYTES, Math.floor(item.chunkBytes / 2 / GRANULAR_BYTES) * GRANULAR_BYTES);
              }
              item.retryNote = '';
              break;
            } catch (err) {
              if (err.isAborted || item.cancelled) return;

              if (navigator.onLine === false) {
                // No signal (tunnel, lift, airplane mode): wait for it instead of burning retries.
                item.retryNote = 'Waiting for internet';
                item.speedBps = 0;
                renderItem(item);
                await waitForOnline(180000);
                offset = await syncResumeOffset(item);
                item.retryNote = '';
                if (offset >= total) { chunkResult = { completed: false, bytesUploaded: offset }; break; }
                continue;
              }

              // Direct browser CORS / WebView failure -> seamless secure streaming fallback
              if (!useProxy && (err.status === 0 || err.isNetwork) && offset === 0) {
                forceProxyMode = true;
                item.uploadMode = 'proxy';
                item.chunkBytes = item.proxyChunkBytes;
                item.retryNote = 'Trying another way';
                renderItem(item);
                break;
              }

              attempt += 1;
              if (attempt > MAX_CHUNK_RETRIES) throw err;

              if (err.status === 410) {
                // Resumable session expired — restart clean session
                item.sessionUuid = null;
                item.idempotencyKey = randomIdempotencyKey();
                throw new Error(FRIENDLY.session_expired);
              }

              // Downshift chunk size and backoff before retrying
              item.chunkBytes = Math.max(MIN_CHUNK_BYTES, Math.floor((item.chunkBytes || MIN_CHUNK_BYTES) / 2 / GRANULAR_BYTES) * GRANULAR_BYTES);
              item.retryNote = `Retrying ${attempt} of ${MAX_CHUNK_RETRIES}`;
              renderItem(item);
              await new Promise((r) => setTimeout(r, 1000 * Math.pow(2, attempt - 1)));
              offset = await syncResumeOffset(item);
            }
          }

          if (!chunkResult && forceProxyMode && item.uploadMode === 'proxy') {
            continue; // Re-run chunk 0 through proxy fallback
          }

          if (chunkResult) {
            offset = chunkResult.bytesUploaded || (end + 1);
            item.bytesUploaded = Math.min(total, offset);
            if (chunkResult.driveFileId) driveFileId = chunkResult.driveFileId;
            if (chunkResult.completed) break;
          }
        }

        if (item.cancelled) return;
        item.status = 'verifying';
        item.bytesUploaded = total;
        renderItem(item);

        await apiJson(item.completeUrl, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-Clip-Session-Token': item.sessionToken || '',
          },
          body: JSON.stringify({ drive_file_id: driveFileId }),
        });

        item.status = 'completed';
        item.speedBps = 0;
        item.etaSeconds = 0;
        renderItem(item);
      } catch (err) {
        if (!item.cancelled) {
          item.status = 'failed';
          item.error = friendlyMessage(err);
          if (err && CLOSED_CODES.includes(err.code)) closeUploads(err.message);
          item.speedBps = 0;
          item.etaSeconds = 0;
          renderItem(item);
        }
      } finally {
        activeUploads = Math.max(0, activeUploads - 1);
        updateBeforeUnload();
        manageWakeLock();
        pumpQueue();
      }
    }

    function pumpQueue() {
      if (activeUploads >= MAX_CONCURRENT_UPLOADS) return;
      for (const item of items.values()) {
        if (activeUploads >= MAX_CONCURRENT_UPLOADS) break;
        if (item.status === 'queued' && !item.cancelled) {
          runUpload(item);
        }
      }
    }

    function nameMissing() {
      if (!nameInput || nameInput.value.trim()) return false;
      showAlert('Please add your name first, so the organizer knows whose clip this is.', 'error');
      nameInput.focus();
      return true;
    }

    function enqueueFiles(fileList) {
      showAlert('');
      if (nameMissing()) return;
      if (!config.enabled) {
        showAlert('Uploads are closed right now.', 'error');
        return;
      }
      const files = Array.from(fileList || []);
      if (!files.length) return;

      const maxBatch = Number(config.maxFilesPerSession || 10);
      if (files.length > maxBatch) {
        showAlert(`Please pick up to ${maxBatch} videos at a time.`, 'error');
        return;
      }

      const errors = [];
      for (const file of files) {
        const errMsg = validateFile(file);
        if (errMsg) {
          errors.push(errMsg);
          continue;
        }
        const dupe = Array.from(items.values()).some((o) => !['cancelled', 'failed'].includes(o.status)
          && o.file.name === file.name && o.file.size === file.size && o.file.lastModified === file.lastModified);
        if (dupe) continue;
        const localId = `c_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
        const item = {
          localId,
          file,
          idempotencyKey: randomIdempotencyKey(),
          status: 'queued',
          bytesUploaded: 0,
          speedBps: 0,
          etaSeconds: 0,
          uploadMode: '',
          cancelled: false,
          error: '',
          retryNote: '',
          sessionUuid: null,
          sessionToken: '',
        };
        items.set(localId, item);
        renderItem(item);
      }

      if (errors.length) showAlert(errors[0], 'error');
      pumpQueue();
    }

    if (fileInput) {
      fileInput.addEventListener('click', (ev) => { if (nameMissing()) ev.preventDefault(); });
      fileInput.addEventListener('change', (ev) => {
        enqueueFiles(ev.target.files);
        fileInput.value = '';
      });
    }

    if (dropzone) {
      ['dragenter', 'dragover'].forEach((evt) => {
        dropzone.addEventListener(evt, (e) => {
          e.preventDefault();
          dropzone.classList.add('is-dragover');
        });
      });
      ['dragleave', 'drop'].forEach((evt) => {
        dropzone.addEventListener(evt, (e) => {
          e.preventDefault();
          dropzone.classList.remove('is-dragover');
        });
      });
      dropzone.addEventListener('drop', (e) => {
        if (e.dataTransfer && e.dataTransfer.files) {
          enqueueFiles(e.dataTransfer.files);
        }
      });
    }

    if (queueEl) {
      queueEl.addEventListener('click', async (ev) => {
        const btn = ev.target.closest('[data-clip-action]');
        if (!btn) return;
        const card = btn.closest('[data-clip-id]');
        const item = card ? items.get(card.dataset.clipId) : null;
        if (!item) return;

        const action = btn.dataset.clipAction;
        if (action === 'cancel') {
          item.cancelled = true;
          if (item.activeXhr) {
            try { item.activeXhr.abort(); } catch { /* ignore */ }
          }
          item.status = 'cancelled';
          item.error = '';
          renderItem(item);
          if (item.cancelUrl && item.sessionToken) {
            apiJson(item.cancelUrl, {
              method: 'POST',
              headers: { 'X-Clip-Session-Token': item.sessionToken },
            }).catch(() => {});
          }
        } else if (action === 'retry') {
          if (item.status === 'cancelled') {
            item.sessionUuid = null;
            item.directUploadUrl = '';
            item.bytesUploaded = 0;
            item.idempotencyKey = randomIdempotencyKey();
          }
          item.cancelled = false;
          item.error = '';
          item.status = 'queued';
          renderItem(item);
          pumpQueue();
        }
      });
    }

    if (moreBtn) {
      moreBtn.addEventListener('click', () => {
        for (const [key, item] of Array.from(items.entries())) {
          if (item.status === 'completed') {
            items.delete(key);
            if (item.el && item.el.li) item.el.li.remove();
          }
        }
        renderSummary();
        if (fileInput) fileInput.click();
      });
    }

    window.addEventListener('offline', () => showAlert('You are offline. Uploads will continue when the internet is back.', 'error'));
    window.addEventListener('online', () => showAlert(''));

    const controller = {
      updateConfig(next) {
        config = Object.assign({}, config, next || {});
        if (matchSelect && next && next.matchId != null) {
          matchSelect.value = String(next.matchId);
        }
      },
      setMatchId(matchId) {
        config.matchId = matchId || null;
        if (matchSelect) matchSelect.value = matchId ? String(matchId) : '';
      },
    };
    rootEl._ocClipController = controller;
    return controller;
  }

  function autoMountAll() {
    document.querySelectorAll('[data-clip-uploader-root]').forEach((el) => mount(el));
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', autoMountAll);
  } else {
    autoMountAll();
  }

  window.OwnLobbyClipUploader = {
    mount,
    autoMountAll,
  };
})();
