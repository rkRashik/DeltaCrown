/**
 * TOC Media Submissions (Share Clips) Module
 * Manages organizer Google Drive OAuth, destination folder, limits, Messenger guest links, and clip review queue.
 */
;(function () {
  'use strict';

  const API = window.TOC && window.TOC.api;
  const slug = window.TOC && window.TOC.slug;
  if (!API || !slug) return;

  const $ = (sel) => document.querySelector(sel);
  function toast(msg, type) { if (window.TOC && window.TOC.toast) window.TOC.toast(msg, type); }
  function esc(s) { const d = document.createElement('div'); d.textContent = s == null ? '' : String(s); return d.innerHTML.replace(/"/g, '&quot;').replace(/'/g, '&#39;'); }
  function refreshIcons() { if (typeof lucide !== 'undefined') lucide.createIcons(); }

  let dashData = null;
  let inflightPromise = null;
  let lastFetchedAt = 0;
  const CACHE_TTL_MS = 15000;

  function formatBytes(bytes) {
    const n = Number(bytes || 0);
    if (n <= 0) return '0 B';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    const i = Math.min(units.length - 1, Math.floor(Math.log(n) / Math.log(1024)));
    return `${(n / Math.pow(1024, i)).toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
  }

  function setErrorBanner(message) {
    const el = $('#clips-error-banner');
    if (!el) return;
    if (!message) {
      el.classList.add('hidden');
      el.innerHTML = '';
      return;
    }
    el.classList.remove('hidden');
    el.innerHTML = `<p class="text-xs font-bold text-dc-danger">${esc(message)}</p>`;
  }

  function setSyncStatus(note, isErr) {
    const el = $('#clips-sync-status');
    if (!el) return;
    el.className = `text-[10px] font-mono mt-1 ${isErr ? 'text-dc-danger' : 'text-dc-text'}`;
    el.textContent = note;
  }

  function renderSetup(drive, s, link, ready) {
    const el = $('#clips-setup');
    if (!el) return;
    const steps = [
      [drive.connected, 'Connect Drive'],
      [Boolean(s.drive_folder_id) && drive.connected, 'Make a folder'],
      [Boolean(s.enabled) && ready, 'Accept uploads'],
      [Boolean(link.active), 'Share the link'],
    ];
    const firstOpen = steps.findIndex((x) => !x[0]);
    el.innerHTML = steps.map(([ok, label], i) => {
      const cls = ok
        ? 'border-dc-success/30 text-dc-success'
        : (i === firstOpen ? 'border-theme/50 text-white' : 'border-dc-border text-dc-text');
      const mark = ok ? '✓' : String(i + 1);
      return `<li class="flex items-center gap-2 rounded-lg border ${cls} px-3 py-2 text-xs font-semibold">
        <span class="inline-flex w-5 h-5 items-center justify-center rounded-full border border-current text-[10px]">${mark}</span>${esc(label)}</li>`;
    }).join('');
  }

  const armed = new Map();
  /** Destructive buttons ask for a second tap instead of a browser dialog. */
  function confirmTap(key, button, armedLabel) {
    if (armed.has(key)) { clearTimeout(armed.get(key).t); const prev = armed.get(key); armed.delete(key); if (prev.restore) prev.restore(); return true; }
    const label = button && button.querySelector('span') ? button.querySelector('span') : button;
    const original = label ? label.textContent : '';
    if (label) label.textContent = armedLabel;
    const restore = () => { if (label) label.textContent = original; armed.delete(key); };
    armed.set(key, { t: setTimeout(restore, 4000), restore: () => { if (label) label.textContent = original; } });
    return false;
  }

  function renderDashboard(data) {
    dashData = data || {};
    const stats = dashData.stats || {};
    const quota = dashData.quota || {};
    const s = dashData.settings || {};
    const drive = dashData.drive_connection || {};
    const link = dashData.guest_link || {};

    const setTxt = (id, val) => { const el = $(id); if (el) el.textContent = val; };
    setTxt('#clips-stat-completed', String(stats.completed || 0));
    setTxt('#clips-stat-unassigned', String(stats.needs_review || 0));
    setTxt('#clips-stat-active', String(stats.active || 0));
    setTxt('#clips-stat-failed', String(stats.failed || 0));
    setTxt('#clips-stat-quota', `${formatBytes(quota.used_bytes || 0)} / ${s.tournament_quota_gb || 50} GB`);

    libraryPage = data.page || 1;
    $('#clips-page').textContent = `Page ${libraryPage} of ${data.pages || 1}`;
    $('#clips-back').disabled = libraryPage <= 1;
    $('#clips-forward').disabled = libraryPage >= (data.pages || 1);
    for (const button of document.querySelectorAll('[data-clip-queue]')) {
      button.querySelector('b').textContent = stats[button.dataset.clipQueue || 'total'] || 0;
    }
    const group = $('#clips-group');
    const previousGroup = group.value;
    group.innerHTML = opts((data.groups || []).map(({id, name}) => ({id, label: name})), 'All groups', Number(previousGroup));
    $('#clips-group-field').hidden = !data.groups?.length;
    prepareDrivePicker(data.picker);
    $('#clips-import-panel').hidden = !drive.can_authorize_oauth || !drive.connected || !s.drive_folder_id;
    renderSetup(drive, s, link, Boolean(dashData.ready));

    // Drive connection card
    const driveBadge = $('#clips-drive-badge');
    const driveBox = $('#clips-drive-account-box');
    const driveActions = $('#clips-drive-actions');
    if (driveBadge) {
      if (drive.connected) {
        driveBadge.className = 'px-2.5 py-1 rounded-full text-[10px] font-bold uppercase tracking-wider bg-dc-successBg text-dc-success border border-dc-success/30';
        driveBadge.textContent = 'Connected';
      } else {
        driveBadge.className = 'px-2.5 py-1 rounded-full text-[10px] font-bold uppercase tracking-wider bg-dc-warningBg text-dc-warning border border-dc-warning/30';
        driveBadge.textContent = 'Not Connected';
      }
    }
    if (driveBox) {
      if (drive.connected) {
        driveBox.innerHTML = `<div class="flex items-center justify-between gap-2 flex-wrap">
          <span>Authorized account: <strong class="text-white">${esc(drive.google_email || 'Google Account')}</strong></span>
          <span class="font-mono text-[10px] text-dc-success">Scope: drive.file</span>
        </div>`;
      } else {
        driveBox.innerHTML = `<p class="text-dc-text">${esc(drive.last_error || 'No organizer Google Drive connected yet. Authorize Google Drive to accept video uploads.')}</p>`;
      }
    }
    if (driveActions) {
      if (drive.can_authorize_oauth && drive.oauth_start_url) {
        driveActions.innerHTML = `
          <a href="${esc(drive.oauth_start_url)}"
             class="px-3.5 py-2 rounded-lg bg-theme text-black text-xs font-bold hover:opacity-90 transition-opacity inline-flex items-center gap-1.5">
            <i data-lucide="key-round" class="w-3.5 h-3.5"></i>
            <span>${drive.connected ? 'Reconnect Google Drive' : 'Authorize Google Drive'}</span>
          </a>
          ${drive.connected ? `<button type="button" data-click="TOC.clips.disconnectDrive" class="px-3 py-2 rounded-lg border border-dc-danger/40 text-dc-danger text-xs font-bold hover:bg-dc-danger/10 transition-colors">Disconnect</button>` : ''}`;
      } else {
        driveActions.innerHTML = '<span class="text-xs text-dc-text">Only the primary tournament organizer can authorize Google Drive OAuth.</span>';
      }
    }

    // Guest link card
    const linkBadge = $('#clips-link-badge');
    const urlInput = $('#clips-guest-url-input');
    const copyBtn = $('#clips-copy-link-btn');
    const genLabel = $('#clips-generate-link-label');
    const revokeBtn = $('#clips-revoke-link-btn');
    const openBtn = $('#clips-open-link-btn');

    if (linkBadge) {
      linkBadge.className = link.active
        ? 'px-2.5 py-1 rounded-full text-[10px] font-bold uppercase tracking-wider bg-dc-successBg text-dc-success border border-dc-success/30'
        : 'px-2.5 py-1 rounded-full text-[10px] font-bold uppercase tracking-wider bg-white/5 text-dc-text border border-dc-border';
      linkBadge.textContent = link.active ? 'Active' : 'Inactive';
    }
    if (urlInput) urlInput.value = link.url || '';
    if (copyBtn) copyBtn.disabled = !link.url;
    if (genLabel) genLabel.textContent = link.active ? 'Make a new link' : 'Create link';
    if (revokeBtn) revokeBtn.classList.toggle('hidden', !link.active);
    if (openBtn) {
      openBtn.classList.toggle('hidden', !link.url);
      if (link.url) openBtn.href = link.url;
    }

    // Settings form
    const enabledEl = $('#clips-enabled-toggle');
    if (enabledEl) {
      enabledEl.checked = Boolean(s.enabled);
      enabledEl.disabled = !dashData.ready && !s.enabled;
    }
    const readyHint = $('#clips-ready-hint');
    if (readyHint) {
      readyHint.classList.toggle('hidden', Boolean(dashData.ready));
      readyHint.textContent = dashData.ready ? '' : 'Connect Google Drive and make a folder before accepting uploads.';
    }
    const accessEl = $('#clips-access-policy');
    if (accessEl) accessEl.value = s.access_policy || 'anyone_with_link';
    const setVal = (id, v) => { const el = $(id); if (el) el.value = v == null ? '' : String(v); };
    setVal('#clips-folder-id', s.drive_folder_id || '');
    setVal('#clips-max-size-mb', s.max_file_size_mb || 500);
    setVal('#clips-quota-gb', s.tournament_quota_gb || 50);
    setVal('#clips-max-files', s.max_files_per_session || 10);
    setVal('#clips-rate-limit', s.max_submissions_per_hour || 20);
    setVal('#clips-extensions', Array.isArray(s.allowed_extensions) ? s.allowed_extensions.join(', ') : 'mp4, mov, webm, mkv');
    setVal('#clips-notice', s.publication_notice || '');

    const folderHint = $('#clips-folder-name-hint');
    if (folderHint) {
      folderHint.textContent = s.drive_folder_name
        ? `Saving to “${s.drive_folder_name}” in your Drive. It is private to you.`
        : (s.drive_folder_id ? 'Folder saved. Press Verify to check it.' : 'No folder yet.');
    }

    renderSubmissions(
      Array.isArray(dashData.submissions) ? dashData.submissions : [],
      Array.isArray(dashData.matches) ? dashData.matches : [],
      Array.isArray(dashData.participants) ? dashData.participants : []
    );
    setErrorBanner('');
    setSyncStatus(`Synced ${new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`);
    refreshIcons();
  }

  function statusPill(st) {
    const map = {
      completed: 'bg-dc-successBg text-dc-success border-dc-success/30',
      uploading: 'bg-theme-surface text-theme border-theme/30',
      verifying: 'bg-theme-surface text-theme border-theme/30',
      initiated: 'bg-white/5 text-dc-text border-dc-border',
      failed: 'bg-dc-dangerBg text-dc-danger border-dc-danger/30',
      expired: 'bg-dc-warningBg text-dc-warning border-dc-warning/30',
      cancelled: 'bg-white/5 text-dc-text border-dc-border',
    };
    const cls = map[st] || 'bg-white/5 text-dc-text border-dc-border';
    return `<span class="px-2 py-0.5 rounded-full text-[10px] font-bold uppercase border ${cls}">${esc(st)}</span>`;
  }

  const KIND = { clip: 'Short clip', highlight: 'Highlight', full_match: 'Full match' };
  let rows = [];
  let matchList = [];
  let playerList = [];
  let kindFilter = '';
  let cur = -1;

  const matchLabel = (id) => (matchList.find((m) => m.id === id) || {}).label || '';
  const opts = (list, none, sel) => [`<option value="">${none}</option>`]
    .concat(sel && !list.some((item) => item.id === sel) ? [`<option selected value="${Number(sel)}">Current selection #${Number(sel)}</option>`] : [])
    .concat(list.map((x) => `<option value="${x.id}"${x.id === sel ? ' selected' : ''}>${esc(x.label)}</option>`)).join('');

  function clipTitle(row) {
    return row.display_title || row.drive_filename || row.original_filename;
  }

  function renderSubmissions(list, matches, participants) {
    rows = list; matchList = matches; playerList = participants;
    const grid = $('#clips-grid');
    if (!grid) return;
    const k = (dashData && dashData.stats && dashData.stats.kinds) || {};
    const total = Object.values(k).reduce((n, v) => n + v, 0);
    const setN = (id, v) => { const el = $(id); if (el) el.textContent = v; };
    setN('#clips-kc-all', total);
    Object.keys(KIND).forEach((key) => setN(`#clips-kc-${key}`, k[key] || 0));
    const mf = $('#clips-filter-match');
    if (mf) {
      const keep = mf.value;
      mf.innerHTML = '<option value="all">All matches</option><option value="none">No match yet</option>'
        + matches.map((m) => `<option value="${m.id}">${esc(m.label)}</option>`).join('');
      mf.value = [...mf.options].some((o) => o.value === keep) ? keep : 'all';
    }
    if (!list.length) {
      grid.innerHTML = '<p class="text-xs text-dc-text py-10 col-span-full text-center">No videos here yet. Try another queue or filter.</p>';
      return;
    }
    grid.innerHTML = list.map((r, i) => {
      const done = r.status === 'completed';
      const assigned = r.match_id ? `<p class="text-[11px] font-semibold text-dc-success truncate" title="${esc(matchLabel(r.match_id) || r.match_label)}">${esc(matchLabel(r.match_id) || r.match_label)}</p>`
        : '<p class="text-[11px] font-bold text-dc-warning">Needs a match</p>';
      const sug = !r.match_id && done ? (r.suggested_match_ids || []).map((id) =>
        `<button type="button" class="mlib-sug" data-act="quick" data-i="${i}" data-m="${id}" title="Link to ${esc(matchLabel(id))}">&rarr; ${esc(matchLabel(id).split(':')[0])}</button>`).join('') : '';
      const thumb = done
        ? `<button type="button" class="mlib-thumb" data-kind="${esc(r.kind)}" data-act="open" data-i="${i}" aria-label="Play ${esc(clipTitle(r))}"><span class="mlib-tag">${esc(KIND[r.kind] || 'Clip')}${r.is_published ? ' · Published' : ''}</span><span class="mlib-play"><i data-lucide="play" class="w-5 h-5"></i></span><span class="mlib-size">${formatBytes(r.file_size_bytes)}</span></button>`
        : `<div class="mlib-thumb" data-kind="${esc(r.kind)}" style="cursor:default"><span class="mlib-tag">${esc(r.status)}</span><i data-lucide="${r.status === 'failed' || r.status === 'expired' ? 'alert-triangle' : 'upload-cloud'}" class="w-6 h-6 opacity-60"></i></div>`;
      return `<article class="mlib-card">${thumb}<div class="p-3 space-y-1.5">
        <p class="text-xs font-bold text-white truncate" title="${esc(r.original_filename)}">${esc(clipTitle(r))}</p>
        ${r.drive_filename ? `<p class="text-[11px] text-dc-text truncate" title="${esc(r.drive_filename)}">Drive: ${esc(r.drive_filename)}</p>` : ''}
        <p class="text-[11px] text-dc-text truncate">${r.submitted_by ? '@' + esc(r.submitted_by) : 'Guest'}${r.client_note ? ' · ' + esc(r.client_note) : ''}</p>
        ${done ? `<p class="text-[11px] text-dc-text">${r.reviewed_at ? 'Reviewed' : 'Needs Review'}</p>` : ''}
        ${done ? `<button type="button" class="mlib-sug" data-act="open" data-i="${i}">${r.reviewed_at ? 'Edit review' : 'Review video'}</button>` : ''}${done ? assigned : ''}${sug ? `<div class="flex flex-wrap gap-1.5">${sug}</div>` : ''}</div></article>`;
    }).join('');
  }

  function showDriveDetails(r) {
    const seconds = Math.floor(r.duration_ms / 1000);
    const duration = r.duration_ms == null ? 'Duration unavailable' : Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0');
    $('#clips-drive-name').textContent = 'Drive: ' + (r.drive_filename || 'Filename unavailable');
    $('#clips-drive-meta').textContent = [duration, ({hub: 'Tournament hub', match_room: 'Match room', guest_link: 'Guest link', organizer_import: 'Organizer import'})[r.source] || r.source, new Date(r.completed_at || r.created_at).toLocaleDateString()].join(' ? ');
  }

  function fillPlayer() {
    const r = rows[cur];
    if (!r) return;
    $('#clips-pl-frame').src = r.drive_file_id ? `https://drive.google.com/file/d/${encodeURIComponent(r.drive_file_id)}/preview` : 'about:blank';
    $('#clips-pl-name').textContent = 'Original: ' + r.original_filename;
    showDriveDetails(r);
    $('#clips-pl-meta').textContent = `${r.submitted_by ? '@' + r.submitted_by : 'Guest'} · ${formatBytes(r.file_size_bytes)} · ${cur + 1}/${rows.length}`;
    $('#clips-pl-note').textContent = r.client_note || '';
    $('#clips-pl-title').value = r.display_title || '';
    $('#clips-pl-match').innerHTML = opts(matchList, 'No match', r.match_id);
    syncPublic();
    $('#clips-pl-player').innerHTML = opts(playerList, 'No player', r.registration_id);
    $('#clips-pl-sug').innerHTML = (r.suggested_match_ids || []).map((id) =>
      `<button type="button" class="mlib-sug" data-act="pick" data-m="${id}">Suggested: ${esc(matchLabel(id).split(':')[0])}</button>`).join('');
    document.querySelectorAll('#clips-pl-kind button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.v === r.kind)));
    const d = $('#clips-pl-drive');
    d.href = r.drive_file_id ? `https://drive.google.com/file/d/${encodeURIComponent(r.drive_file_id)}/view` : '#';
    d.classList.toggle('hidden', !r.drive_file_id);
  }

  function syncPublic() {
    const button = $('#clips-pl-public');
    const row = rows[cur];
    button.textContent = row.is_published ? 'Unpublish video' : 'Publish on match page';
    button.disabled = !row.is_published && !row.match_id;
  }

  function openPlayer(i) {
    cur = i;
    const dlg = $('#clips-player');
    fillPlayer();
    if (!dlg.open) dlg.showModal();
  }

  function step(dir) {
    const n = rows.length;
    for (let k = 1; k <= n; k++) {
      const j = (cur + dir * k + n * k) % n;
      if (rows[j].status === 'completed') { cur = j; fillPlayer(); return; }
    }
  }

  async function post(uuid, body) {
    return API.post(`clips/submissions/${uuid}/assign/`, body);
  }

  async function savePlayer() {
    const r = rows[cur];
    if (!r) return;
    const kind = document.querySelector('#clips-pl-kind [aria-pressed="true"]')?.dataset.v || r.kind;
    const match = $('#clips-pl-match').value || null;
    const changing = r.match_id && String(r.match_id) !== String(match);
    if (changing && r.is_published) { toast('Unpublish the video before changing its match.', 'error'); return; }
    if (changing && !window.confirm('Change the existing match assignment?')) return;
    try {
      await post(r.session_uuid, {
        confirmed_previous_match: changing ? r.match_id : null,
        display_title: $('#clips-pl-title').value,
        confirm_review: true,
        match_id: $('#clips-pl-match').value || null,
        registration_id: $('#clips-pl-player').value || null,
        kind,

      });
      toast('Saved.', 'success');
      // go to the next video that still needs a match, else just the next one
      const after = rows.slice(cur + 1).concat(rows.slice(0, cur));
      const nxt = after.find((x) => x.status === 'completed' && !x.match_id) || after.find((x) => x.status === 'completed');
      await refresh({ force: true });
      const j = nxt ? rows.findIndex((x) => x.session_uuid === nxt.session_uuid) : -1;
      if (j >= 0) { cur = j; fillPlayer(); } else { $('#clips-player').close(); }
    } catch (e) {
      toast((e && e.message) || 'Could not save.', 'error');
    }
  }

  async function removePlayer() {
    const r = rows[cur];
    if (!r || !confirmTap('rm', document.querySelector('#clips-player [data-act="remove"]'), 'Tap again to remove')) return;
    await deleteSubmission(r.session_uuid);
    $('#clips-player').close();
  }

  document.addEventListener('click', async (ev) => {
    const kc = ev.target.closest('#clips-kind-chips .mlib-chip');
    if (kc) {
      libraryPage = 1;
      kindFilter = kc.dataset.kind;
      document.querySelectorAll('#clips-kind-chips .mlib-chip').forEach((b) => b.setAttribute('aria-pressed', String(b === kc)));
      refresh({ force: true });
      return;
    }
    const el = ev.target.closest('#clips-grid [data-act], #clips-player [data-act], #clips-pl-kind button');
    if (!el) return;
    if (el.parentElement && el.parentElement.id === 'clips-pl-kind') {
      el.parentElement.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b === el)));
      return;
    }
    const act = el.dataset.act;
    if (act === 'open') openPlayer(Number(el.dataset.i));
    else if (act === 'quick') {
      const r = rows[Number(el.dataset.i)];
      try { await post(r.session_uuid, { match_id: el.dataset.m }); toast('Linked to match.', 'success'); refresh({ force: true }); }
      catch (e) { toast((e && e.message) || 'Could not link.', 'error'); }
    } else if (act === 'pick') { $('#clips-pl-match').value = el.dataset.m; syncPublic(); }
    else if (act === 'publish') {
      const row = rows[cur];
      if (!row || el.disabled) return;
      if (!row.is_published && !row.match_id) { toast('Save the match assignment first.', 'error'); return; }
      if (!window.confirm(row.is_published ? 'Hide this video from the public match page?' : 'Publish this video on the public match page?')) return;
      el.disabled = true;
      try {
        const result = await post(row.session_uuid, {published: !row.is_published});
        row.is_published = result.submission.is_published;
        await refresh({ force: true });
        if ($('#clips-player').open) $('#clips-player').close();
        toast(row.is_published ? 'Video published.' : 'Video unpublished.', 'success');
      } catch (error) { toast(error.message || 'Publication change failed.', 'error'); }
      finally { if (rows[cur]) syncPublic(); }
    }
    else if (act === 'metadata') {
      const row = rows[cur];
      el.disabled = true;
      try {
        Object.assign(row, await API.post(`clips/submissions/${row.session_uuid}/metadata/`, {}));
        if (rows[cur] === row) showDriveDetails(row);
      } catch (error) { toast(error.message || 'Could not refresh metadata.', 'error'); }
      finally { el.disabled = false; }
    }
    else if (act === 'save') savePlayer();
    else if (act === 'prev') step(-1);
    else if (act === 'next') step(1);
    else if (act === 'remove') removePlayer();
    else if (act === 'close') $('#clips-player').close();
  });

  document.addEventListener('change', (ev) => { if (ev.target.id === 'clips-pl-match') syncPublic(); });

  document.addEventListener('keydown', (ev) => {
    const dlg = $('#clips-player');
    if (!dlg || !dlg.open || ev.target.closest('select,input,textarea')) return;
    if (ev.key === 'ArrowRight') step(1);
    else if (ev.key === 'ArrowLeft') step(-1);
  });

  // stop playback when closed
  document.addEventListener('close', (ev) => {
    if (ev.target && ev.target.id === 'clips-player') $('#clips-pl-frame').src = 'about:blank';
  }, true);

  let pickerReady;
  let pickerConfig;
  function loadPickerScript(url) {
    return new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = url;
      script.async = true;
      script.onload = resolve;
      script.onerror = reject;
      document.head.append(script);
    });
  }

  function prepareDrivePicker(config) {
    pickerConfig = config;
    const button = $('#clips-picker');
    button.hidden = !config;
    if (!config || pickerReady) return;
    pickerReady = Promise.all([
      loadPickerScript('https://apis.google.com/js/api.js'),
      loadPickerScript('https://accounts.google.com/gsi/client'),
    ]).then(() => new Promise((resolve, reject) => {
      window.gapi.load('picker', {callback: resolve, onerror: reject, timeout: 8000, ontimeout: reject});
    })).then(() => { button.disabled = false; }).catch(() => {
      button.hidden = true;
    });
  }

  async function importClip(fileId) {
    await API.post('clips/import/', {file_id: fileId});
    await selectQueue('needs_review');
    toast('Video added to Needs Review.', 'success');
  }

  document.addEventListener('click', (event) => {
    const button = event.target.closest('#clips-picker');
    const config = pickerConfig;
    if (!button || button.disabled || !config) return;
    const picker = window.google.picker;
    const driveScope = 'https://www.googleapis.com/auth/drive.file';
    const tokenClient = window.google.accounts.oauth2.initTokenClient({
      client_id: config.client_id,
      scope: driveScope,
      include_granted_scopes: false,
      login_hint: dashData.drive_connection.google_email || undefined,
      error_callback: () => toast('Google authorization was closed or unavailable.', 'error'),
      callback: (response) => {
        if (!response.access_token || !response.scope?.split(' ').includes(driveScope)) {
          toast('Google Drive access was not granted.', 'error');
          return;
        }
        const view = new picker.DocsView(picker.ViewId.DOCS_VIDEOS)
          .setParent(dashData.settings.drive_folder_id)
          .setIncludeFolders(false);
        new picker.PickerBuilder()
          .setAppId(config.app_id)
          .setDeveloperKey(config.developer_key)
          .setOAuthToken(response.access_token)
          .setOrigin(window.location.origin)
          .addView(view)
          .setCallback(async (selection) => {
            if (selection[picker.Response.ACTION] !== picker.Action.PICKED) return;
            const file = selection[picker.Response.DOCUMENTS]?.[0];
            if (!file?.[picker.Document.ID]) return;
            try { await importClip(file[picker.Document.ID]); }
            catch (error) { toast(error.message || 'Could not import the selected video.', 'error'); }
          })
          .build().setVisible(true);
      },
    });
    tokenClient.requestAccessToken({prompt: ''});
  });

  document.addEventListener('submit', async (event) => {
    if (event.target.id !== 'clips-import-form') return;
    event.preventDefault();
    const input = $('#clips-import-id');
    const raw = input.value.trim();
    const match = raw.match(/^https:\/\/drive\.google\.com\/file\/d\/([a-zA-Z0-9_-]+)(?:\/|$)/);
    const button = event.target.querySelector('button');
    button.disabled = true;
    try {
      await importClip(match ? match[1] : raw);
      input.value = '';
    } catch (error) { toast(error.message || 'Import failed.', 'error'); }
    finally { button.disabled = false; }
  });
  document.addEventListener('click', async (event) => {
    const button = event.target.closest('#clips-refresh-metadata');
    if (!button) return;
    const ids = rows.filter((item) => item.status === 'completed' && item.drive_file_id).map((item) => item.session_uuid);
    if (!ids.length) { toast('There are no Drive videos on this page.', 'error'); return; }
    button.disabled = true;
    try {
      const {refreshed, failed, more} = await API.post('clips/metadata/', {clips: ids});
      await refresh({force: true});
      const message = refreshed || failed ? `Drive details refreshed: ${refreshed}. Unavailable: ${failed}.` : 'Drive details were checked recently.';
      toast(message + (more ? ' More videos can be checked in one minute.' : ''), failed ? 'error' : 'success');
    } catch (error) { toast(error.message || 'Could not refresh Drive details.', 'error'); }
    finally { button.disabled = false; }
  });
  let libraryPage = 1;
  let libraryQueue = 'needs_review';
  let filterTimer;
  let requestVersion = 0;
  function selectQueue(value) {
    libraryQueue = value;
    libraryPage = 1;
    const panel = $('#clips-results');
    panel.hidden = value === null;
    for (const button of document.querySelectorAll('[data-clip-queue]')) {
      const active = button.dataset.clipQueue === value;
      button.setAttribute('aria-expanded', String(active));
      if (active) panel.setAttribute('aria-label', button.firstChild.textContent.trim());
    }
    if (value !== null) return refresh({ force: true });
  }
  function setLayout(value) {
    $('#clips-grid').classList.toggle('compact', value === 'list');
    $('#clips-layout').value = value;
  }
  try { setLayout(localStorage.getItem('toc.clipLayout') === 'list' ? 'list' : 'grid'); } catch (_) {}
  document.addEventListener('change', (event) => {
    if (event.target.id !== 'clips-layout') return;
    setLayout(event.target.value);
    try { localStorage.setItem('toc.clipLayout', event.target.value); } catch (_) {}
  });
  document.addEventListener('change', (event) => {
    if (event.target.id === 'clips-sort') {
      libraryPage = 1;
      refresh({ force: true });
    }
  });
  document.addEventListener('click', (event) => {
    const queue = event.target.closest('[data-clip-queue]');
    if (queue) {
      selectQueue(libraryQueue === queue.dataset.clipQueue ? null : queue.dataset.clipQueue);
      return;
    }
    const button = event.target.closest('[data-library-step]');
    if (!button) return;
    libraryPage += Number(button.dataset.libraryStep);
    refresh({ force: true });
  });
  function buildFilterQuery() {
    const params = new URLSearchParams({page: libraryPage, queue: libraryQueue || "", sort: $("#clips-sort").value});
    const st = $('#clips-filter-status')?.value || 'all';
    const asg = $('#clips-filter-assignment')?.value || 'all';
    const q = $('#clips-filter-search')?.value.trim() || '';
    if (st && st !== 'all') params.set('status', st);
    if (asg && asg !== 'all') params.set('assignment', asg);
    if (q) params.set('q', q);
    const mt = $('#clips-filter-match')?.value || 'all';
    if (mt !== 'all') params.set('match', mt);
    if ($('#clips-group').value) params.set('group', $('#clips-group').value);
    if ($('#clips-source').value) params.set('source', $('#clips-source').value);
    if (kindFilter) params.set('kind', kindFilter);
    const qs = params.toString();
    return qs ? `clips/?${qs}` : 'clips/';
  }

  async function refresh(options) {
    const opts = options || {};
    const force = opts.force === true;
    if (dashData && !force && (Date.now() - lastFetchedAt) < CACHE_TTL_MS) {
      renderDashboard(dashData);
      return dashData;
    }
    if (inflightPromise && !force) return inflightPromise;

    setSyncStatus('Syncing Media Submissions...', false);
    const version = ++requestVersion;
    inflightPromise = (async () => {
      try {
        const data = await API.get(buildFilterQuery());
        if (version !== requestVersion) return dashData;
        lastFetchedAt = Date.now();
        renderDashboard(data);
        return data;
      } catch (e) {
        if (version !== requestVersion) return dashData;
        const msg = (e && e.message) ? String(e.message) : 'Failed to load Media Submissions';
        setErrorBanner(msg);
        setSyncStatus('Sync failed', true);
        return dashData;
      } finally {
        if (version === requestVersion) inflightPromise = null;
      }
    })();
    return inflightPromise;
  }

  async function saveSettings() {
    try {
      const payload = {
        enabled: Boolean($('#clips-enabled-toggle')?.checked),
        access_policy: $('#clips-access-policy')?.value || 'anyone_with_link',
        drive_folder_id: $('#clips-folder-id')?.value.trim() || '',
        max_file_size_mb: Number($('#clips-max-size-mb')?.value || 500),
        tournament_quota_gb: Number($('#clips-quota-gb')?.value || 50),
        max_files_per_session: Number($('#clips-max-files')?.value || 10),
        max_submissions_per_hour: Number($('#clips-rate-limit')?.value || 20),
        allowed_extensions: $('#clips-extensions')?.value || '',
        publication_notice: $('#clips-notice')?.value || '',
      };
      await API.post('clips/settings/', payload);
      await refresh({ force: true });
      toast('Media Submissions settings saved.', 'success');
    } catch (e) {
      toast((e && e.message) || 'Failed to save Media Submissions settings.', 'error');
    }
  }

  async function verifyFolder() {
    try {
      const folderId = $('#clips-folder-id')?.value.trim() || '';
      const data = await API.post('clips/folder/', { action: 'verify', drive_folder_id: folderId });
      await refresh({ force: true });
      toast(`Folder verified: ${data.folder?.name || 'OK'}`, 'success');
    } catch (e) {
      toast((e && e.message) || 'Folder verification failed.', 'error');
    }
  }

  async function createFolder() {
    try {
      const parentId = $('#clips-folder-id')?.value.trim() || '';
      const data = await API.post('clips/folder/', { action: 'create', parent_folder_id: parentId });
      await refresh({ force: true });
      toast(`Created Drive folder: ${data.folder?.name || 'OwnLobby Clips'}`, 'success');
    } catch (e) {
      toast((e && e.message) || 'Could not create Drive folder.', 'error');
    }
  }

  async function generateGuestLink() {
    if (dashData && dashData.guest_link && dashData.guest_link.active
        && !confirmTap('regen', $('#clips-generate-link-btn'), 'Tap again: old link stops')) return;
    try {
      await API.post('clips/guest-link/', {});
      await refresh({ force: true });
      toast('New upload link ready. Copy it and share it.', 'success');
    } catch (e) {
      toast((e && e.message) || 'Failed to generate guest link.', 'error');
    }
  }

  async function revokeGuestLink() {
    if (!confirmTap('revoke', $('#clips-revoke-link-btn'), 'Tap again to confirm')) return;
    try {
      await API.delete('clips/guest-link/');
      await refresh({ force: true });
      toast('Upload link turned off.', 'info');
    } catch (e) {
      toast((e && e.message) || 'Failed to revoke guest link.', 'error');
    }
  }

  async function copyGuestLink() {
    const input = $('#clips-guest-url-input');
    const url = input ? input.value.trim() : '';
    if (!url) return;
    try {
      await navigator.clipboard.writeText(url);
      toast('Link copied.', 'success');
    } catch {
      if (input) {
        input.focus();
        input.select();
      }
      toast('Link selected — press Ctrl+C to copy.', 'info');
    }
  }

  async function disconnectDrive(ev) {
    const btn = document.querySelector('[data-click="TOC.clips.disconnectDrive"]');
    if (!confirmTap('disconnect', btn, 'Tap again to disconnect')) return;
    try {
      await API.post('clips/oauth/disconnect/', {});
      await refresh({ force: true });
      toast('Google Drive disconnected.', 'info');
    } catch (e) {
      toast((e && e.message) || 'Failed to disconnect Google Drive.', 'error');
    }
  }

  async function deleteSubmission(sessionUuid) {
    try {
      await API.delete(`clips/submissions/${sessionUuid}/`);
      toast('Clip submission removed.', 'info');
      refresh({ force: true });
    } catch (e) {
      toast((e && e.message) || 'Failed to remove clip.', 'error');
    }
  }

  function applyFilters() {
    libraryPage = 1;
    clearTimeout(filterTimer);
    filterTimer = setTimeout(() => refresh({ force: true }), 240);
  }

  document.addEventListener('toc:tab-changed', (e) => {
    if (e.detail && e.detail.tab === 'clips') {
      refresh();
    }
  });

  window.TOC = window.TOC || {};
  window.TOC.clips = {
    refresh,
    saveSettings,
    verifyFolder,
    createFolder,
    generateGuestLink,
    revokeGuestLink,
    copyGuestLink,
    disconnectDrive,
    deleteSubmission,
    applyFilters,
  };
})();
