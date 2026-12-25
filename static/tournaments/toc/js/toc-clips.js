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
    el.style.color = isErr ? 'var(--ws-red)' : '';
    el.textContent = note;
  }

  const SOURCE = { hub: 'Tournament hub', match_room: 'Match room', guest_link: 'Upload link', organizer_import: 'Added by organizer' };
  const KIND = { clip: 'Short clip', highlight: 'Highlight', full_match: 'Full match' };
  const KIND_ICON = { clip: 'zap', highlight: 'sparkles', full_match: 'monitor-play' };

  function fmtWhen(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    const sameYear = d.getFullYear() === new Date().getFullYear();
    return d.toLocaleString([], { day: 'numeric', month: 'short', year: sameYear ? undefined : 'numeric', hour: 'numeric', minute: '2-digit' });
  }
  function fmtClock(total) {
    const s = Math.max(0, Math.floor(total));
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(sec).padStart(2, '0');
  }
  const fmtDur = (ms) => (ms == null ? '' : fmtClock(ms / 1000));
  /** "1:05", "65" or "1:02:03" → seconds; '' → null; anything else → NaN. */
  function parseClock(text) {
    const t = String(text || '').trim();
    if (!t) return null;
    if (!/^\d{1,5}(:\d{1,2}){0,2}$/.test(t)) return NaN;
    return t.split(':').reduce((n, part) => n * 60 + Number(part), 0);
  }

  function setTab(name) {
    document.querySelectorAll('[data-ms-tab]').forEach((b) => {
      const on = b.dataset.msTab === name;
      b.setAttribute('aria-selected', String(on));
      b.tabIndex = on ? 0 : -1;
      const pane = document.getElementById(b.getAttribute('aria-controls'));
      if (pane) pane.hidden = !on;
    });
    try { localStorage.setItem('toc.mediaTab', name); } catch (_) {}
  }

  function renderSetup(drive, s, link, ready) {
    const el = $('#clips-setup');
    if (!el) return;
    const steps = [
      [drive.connected, 'Connect Google Drive', 'setup'],
      [Boolean(s.drive_folder_id) && drive.connected, 'Make a folder', 'setup'],
      [Boolean(s.enabled) && ready, 'Turn on uploads', 'setup'],
      [Boolean(link.active), 'Share the upload link', 'link'],
    ];
    const firstOpen = steps.findIndex((x) => !x[0]);
    el.hidden = firstOpen === -1;
    $('#ms-setup-warn').hidden = steps.slice(0, 3).every((x) => x[0]);
    $('#ms-link-dot').hidden = !link.active;
    el.innerHTML = steps.map(([ok, label, tab], i) => {
      const state = ok ? 'done' : (i === firstOpen ? 'next' : 'todo');
      const go = i === firstOpen ? `<button type="button" class="ms-btn ms-btn--quiet" data-ms-go="${tab}">Open</button>` : '';
      return `<li data-state="${state}"><span>${ok ? '✓' : i + 1}</span>${esc(label)}${go}</li>`;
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

  async function busy(button, work) {
    if (!button || button.getAttribute('aria-busy') === 'true') return undefined;
    button.setAttribute('aria-busy', 'true');
    button.disabled = true;
    try { return await work(); } finally { button.removeAttribute('aria-busy'); button.disabled = false; }
  }

  function badge(el, text, tone) {
    if (!el) return;
    el.textContent = text;
    if (tone) el.dataset.tone = tone; else delete el.dataset.tone;
  }

  function renderDashboard(data) {
    dashData = data || {};
    const stats = dashData.stats || {};
    const quota = dashData.quota || {};
    const s = dashData.settings || {};
    const drive = dashData.drive_connection || {};
    const link = dashData.guest_link || {};

    const quotaBytes = (s.tournament_quota_gb || 50) * 1024 ** 3;
    $('#clips-stat-quota').textContent = `${formatBytes(quota.used_bytes || 0)} of ${s.tournament_quota_gb || 50} GB`;
    $('#clips-quota-bar').style.width = Math.min(100, ((quota.used_bytes || 0) / quotaBytes) * 100).toFixed(1) + '%';
    $('#clips-stat-active').textContent = String(stats.active || 0);
    const review = stats.needs_review || 0;
    const tabCount = $('#ms-tab-review-count');
    tabCount.hidden = !review;
    tabCount.textContent = review;

    libraryPage = data.page || 1;
    $('#clips-page').textContent = (data.pages || 1) > 1 ? `Page ${libraryPage} of ${data.pages}` : '';
    $('#clips-back').disabled = libraryPage <= 1;
    $('#clips-forward').disabled = libraryPage >= (data.pages || 1);
    $('#clips-back').hidden = $('#clips-forward').hidden = (data.pages || 1) <= 1;
    for (const button of document.querySelectorAll('[data-clip-queue]')) {
      const b = button.querySelector('b');
      const n = stats[button.dataset.clipQueue || 'total'] || 0;
      b.textContent = n;
      b.toggleAttribute('data-zero', !n);
    }
    const group = $('#clips-group');
    const previousGroup = group.value;
    group.innerHTML = opts((data.groups || []).map(({id, name}) => ({id, label: name})), 'All groups', Number(previousGroup));
    group.hidden = !data.groups?.length;
    renderSetup(drive, s, link, Boolean(dashData.ready));

    badge($('#clips-drive-badge'), drive.connected ? 'Connected' : 'Not connected', drive.connected ? 'ok' : 'warn');
    const driveBox = $('#clips-drive-account-box');
    if (driveBox) {
      driveBox.innerHTML = drive.connected
        ? `Connected as <strong>${esc(drive.google_email || 'your Google account')}</strong>. OwnLobby can only open files it saved.`
        : esc(drive.last_error || 'No Google Drive connected yet. Connect one to start accepting videos.');
    }
    const driveActions = $('#clips-drive-actions');
    if (driveActions) {
      driveActions.innerHTML = drive.can_authorize_oauth && drive.oauth_start_url
        ? `<a href="${esc(drive.oauth_start_url)}" class="ms-btn ms-btn--primary"><i data-lucide="key-round" class="w-3.5 h-3.5" aria-hidden="true"></i><span>${drive.connected ? 'Reconnect Google Drive' : 'Connect Google Drive'}</span></a>
           ${drive.connected ? '<button type="button" data-click="TOC.clips.disconnectDrive" class="ms-btn ms-btn--danger"><span>Disconnect</span></button>' : ''}`
        : '<p class="ms-hint">Only the event organizer can connect Google Drive.</p>';
    }

    badge($('#clips-link-badge'), link.active ? 'On' : 'Off', link.active ? 'ok' : null);
    const urlInput = $('#clips-guest-url-input');
    if (urlInput) urlInput.value = link.url || '';
    $('#clips-copy-link-btn').disabled = !link.url;
    $('#clips-generate-link-label').textContent = link.active ? 'Make a new link' : 'Create link';
    $('#clips-revoke-link-btn').classList.toggle('hidden', !link.active);
    const openBtn = $('#clips-open-link-btn');
    openBtn.classList.toggle('hidden', !link.url);
    if (link.url) openBtn.href = link.url;

    const enabledEl = $('#clips-enabled-toggle');
    if (enabledEl) {
      enabledEl.checked = Boolean(s.enabled);
      enabledEl.disabled = !dashData.ready && !s.enabled;
    }
    const readyHint = $('#clips-ready-hint');
    if (readyHint) {
      readyHint.classList.toggle('hidden', Boolean(dashData.ready));
      readyHint.textContent = dashData.ready ? '' : 'Connect Google Drive and make a folder before turning on uploads.';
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
        ? `Saving to “${s.drive_folder_name}” in your Drive. Only you can see it.`
        : (s.drive_folder_id ? 'Folder saved. Press Check to test it.' : 'No folder yet.');
    }

    renderSubmissions(
      Array.isArray(dashData.submissions) ? dashData.submissions : [],
      Array.isArray(dashData.matches) ? dashData.matches : [],
      Array.isArray(dashData.participants) ? dashData.participants : []
    );
    setErrorBanner('');
    setSyncStatus(`Updated ${new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}`);
    refreshIcons();
  }

  /** Where a video stands, in the organizer's words. */
  function stateOf(r) {
    if (r.status === 'completed') {
      if (r.is_published) return ['Published', 'live'];
      if (r.reviewed_at) return ['Ready to publish', 'ready'];
      return ['Needs review', 'review'];
    }
    if (['failed', 'expired', 'cancelled'].includes(r.status)) {
      return [{ failed: 'Upload failed', expired: 'Upload expired', cancelled: 'Cancelled' }[r.status], 'bad'];
    }
    return [r.status === 'verifying' ? 'Checking upload' : 'Uploading', null];
  }

  let rows = [];
  let matchList = [];
  let playerList = [];
  let kindFilter = '';
  let cur = -1;

  const matchLabel = (id) => (matchList.find((m) => m.id === id) || {}).label || '';
  const opts = (list, none, sel) => [`<option value="">${none}</option>`]
    .concat(sel && !list.some((item) => item.id === sel) ? [`<option selected value="${Number(sel)}">Current selection #${Number(sel)}</option>`] : [])
    .concat(list.map((x) => `<option value="${x.id}"${x.id === sel ? ' selected' : ''}>${esc(x.label)}</option>`)).join('');

  const fileName = (r) => r.original_filename || r.drive_filename || 'Untitled file';
  const clipTitle = (r) => r.display_title || fileName(r);

  const EMPTY = {
    needs_review: ['Nothing to review', 'New uploads from players appear here.'],
    ready: ['Nothing waiting', 'Videos you save without publishing wait here.'],
    published: ['Nothing published yet', 'Publish a reviewed video and it plays on its match page.'],
    problems: ['No problems', 'Failed or expired uploads would show here.'],
  };

  function renderSubmissions(list, matches, participants) {
    rows = list; matchList = matches; playerList = participants;
    const grid = $('#clips-grid');
    if (!grid) return;
    const k = (dashData && dashData.stats && dashData.stats.kinds) || {};
    $('#clips-kc-all').textContent = Object.values(k).reduce((n, v) => n + v, 0);
    Object.keys(KIND).forEach((key) => { $(`#clips-kc-${key}`).textContent = k[key] || 0; });
    const mf = $('#clips-filter-match');
    if (mf) {
      const keep = mf.value;
      mf.innerHTML = '<option value="all">All matches</option><option value="none">No match yet</option>'
        + matches.map((m) => `<option value="${m.id}">${esc(m.label)}</option>`).join('');
      mf.value = [...mf.options].some((o) => o.value === keep) ? keep : 'all';
    }
    if (!list.length) {
      const filtered = $('#clips-filter-search').value || kindFilter || mf.value !== 'all' || $('#clips-source').value;
      const [title, body] = filtered ? ['No videos match', 'Try a different search or filter.'] : (EMPTY[libraryQueue] || ['No videos yet', 'Share the upload link to start receiving videos.']);
      grid.innerHTML = `<p class="ms-empty"><strong>${esc(title)}</strong>${esc(body)}</p>`;
      return;
    }
    grid.innerHTML = list.map((r, i) => {
      const done = r.status === 'completed';
      const [label, tone] = stateOf(r);
      const dur = fmtDur(r.duration_ms);
      const icon = done ? 'play' : (tone === 'bad' ? 'triangle-alert' : 'upload-cloud');
      const thumb = done
        ? `<button type="button" class="ms-thumb" data-kind="${esc(r.kind)}" data-act="open" data-i="${i}" aria-label="Review ${esc(clipTitle(r))}"><i data-lucide="${icon}" aria-hidden="true"></i>${dur ? `<small>${dur}</small>` : ''}</button>`
        : `<div class="ms-thumb" data-kind="${esc(r.kind)}"><i data-lucide="${icon}" aria-hidden="true"></i></div>`;
      const ml = matchLabel(r.match_id) || r.match_label;
      const match = r.match_id
        ? `<p title="${esc(ml)}">${esc(ml)}</p>`
        : (done ? '<p class="is-missing">No match yet</p>' : '<p>—</p>');
      const sug = !r.match_id && done ? (r.suggested_match_ids || []).map((id) =>
        `<button type="button" class="ms-sug" data-act="quick" data-i="${i}" data-m="${id}" title="Link to ${esc(matchLabel(id))}">${esc(matchLabel(id).split(':')[0])}</button>`).join('') : '';
      const who = r.submitted_by ? '@' + r.submitted_by : 'Guest';
      const file = r.display_title ? fileName(r) : formatBytes(r.file_size_bytes);
      const action = done
        ? `<button type="button" class="ms-btn${tone === 'review' ? ' ms-btn--primary' : ''}" data-act="open" data-i="${i}">${tone === 'review' ? 'Review' : 'Open'}</button>`
        : `<button type="button" class="ms-btn ms-btn--danger-quiet" data-act="drop" data-i="${i}"><span>Remove</span></button>`;
      return `<article class="ms-row-item">
        <div class="ms-vid">${thumb}<div class="ms-vid__text">
          <p class="ms-vid__title" title="${esc(clipTitle(r))}">${esc(clipTitle(r))}</p>
          <p class="ms-vid__file" title="${esc(fileName(r))}">${esc(file)}</p>
          <p class="ms-vid__kind">${esc(KIND[r.kind] || 'Video')}${r.trim_start_s || r.trim_end_s ? ' · trimmed' : ''}${r.youtube_url ? ' · YouTube' : ''}</p>
        </div></div>
        <div class="ms-match">${match}${sug ? `<div class="ms-sugs" aria-label="Suggested matches">${sug}</div>` : ''}</div>
        <div class="ms-when"><p title="${esc(new Date(r.created_at).toLocaleString())}">${esc(fmtWhen(r.completed_at || r.created_at))}</p><p title="${esc(r.client_note || '')}">${esc(who)} · ${esc(SOURCE[r.source] || r.source)}</p></div>
        <div class="ms-status"><span class="ms-badge"${tone ? ` data-tone="${tone}"` : ''}>${esc(label)}</span></div>
        <div class="ms-act">${action}</div>
      </article>`;
    }).join('');
  }

  function showDriveDetails(r) {
    const parts = [r.duration_ms == null ? 'Length not known yet' : fmtDur(r.duration_ms), formatBytes(r.file_size_bytes)];
    $('#clips-drive-meta').textContent = parts.join(', ');
    $('#clips-drive-name').textContent = r.drive_filename || 'Not saved yet';
  }

  function fillPlayer() {
    const r = rows[cur];
    if (!r) return;
    const done = rows.filter((x) => x.status === 'completed');
    $('#clips-pl-frame').src = r.drive_file_id ? `https://drive.google.com/file/d/${encodeURIComponent(r.drive_file_id)}/preview` : 'about:blank';
    $('#clips-pl-heading').textContent = clipTitle(r);
    $('#clips-pl-meta').textContent = `${done.indexOf(r) + 1} of ${done.length} on this page · ${KIND[r.kind] || 'Video'}`;
    $('#clips-pl-name').textContent = fileName(r);
    $('#clips-pl-when').textContent = fmtWhen(r.completed_at || r.created_at);
    $('#clips-pl-from').textContent = `${r.submitted_by ? '@' + r.submitted_by : 'Guest'}, via ${SOURCE[r.source] || r.source}`;
    showDriveDetails(r);
    $('#clips-pl-note').textContent = r.client_note || '';
    $('#clips-pl-note-row').hidden = !r.client_note;
    $('#clips-pl-title').value = r.display_title || '';
    $('#clips-pl-youtube').value = r.youtube_url || '';
    $('#clips-pl-youtube').readOnly = r.is_published;
    $('#clips-pl-start').value = r.trim_start_s ? fmtClock(r.trim_start_s) : '';
    $('#clips-pl-end').value = r.trim_end_s ? fmtClock(r.trim_end_s) : '';
    $('#clips-pl-match').innerHTML = opts(matchList, 'Choose the match', r.match_id);
    $('#clips-pl-player').innerHTML = opts(playerList, 'Nobody in particular', r.registration_id);
    $('#clips-pl-sug').innerHTML = !r.match_id ? (r.suggested_match_ids || []).map((id) =>
      `<button type="button" class="ms-sug" data-act="pick" data-m="${id}" title="${esc(matchLabel(id))}">Suggested: ${esc(matchLabel(id).split(':')[0])}</button>`).join('') : '';
    document.querySelectorAll('#clips-pl-kind button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.v === r.kind)));
    const d = $('#clips-pl-drive');
    d.href = r.drive_file_id ? `https://drive.google.com/file/d/${encodeURIComponent(r.drive_file_id)}/view` : '#';
    syncActions();
  }

  function syncActions() {
    const r = rows[cur];
    if (!r) return;
    const [label, tone] = stateOf(r);
    const state = $('#clips-pl-state');
    state.dataset.tone = tone || '';
    state.textContent = r.is_published
      ? 'Published. It plays on the match page now. Unpublish before changing the match or YouTube link.'
      : (r.reviewed_at ? `${label}. Reviewed${r.reviewed_by ? ' by @' + r.reviewed_by : ''} ${fmtWhen(r.reviewed_at)}.` : '');
    const hasMatch = Boolean($('#clips-pl-match').value);
    const sp = $('#clips-pl-save-publish');
    sp.hidden = r.is_published;
    sp.disabled = !hasMatch;
    sp.title = hasMatch ? 'Save your changes and show it on the match page' : 'Choose the match first';
    $('#clips-pl-save').textContent = r.is_published ? 'Save changes' : 'Save';
    $('#clips-pl-public').hidden = !r.is_published;
  }

  function openPlayer(i) {
    cur = i;
    const dlg = $('#clips-player');
    fillPlayer();
    if (!dlg.open) dlg.showModal();
    refreshIcons();
  }

  function step(dir) {
    const n = rows.length;
    for (let k = 1; k <= n; k++) {
      const j = ((cur + dir * k) % n + n) % n;
      if (rows[j].status === 'completed') { cur = j; fillPlayer(); return; }
    }
  }

  async function post(uuid, body) {
    return API.post(`clips/submissions/${uuid}/assign/`, body);
  }

  /** Sends the form; returns the saved row, or null when nothing was sent. */
  async function saveCurrent(button) {
    const r = rows[cur];
    if (!r) return null;
    const kind = document.querySelector('#clips-pl-kind [aria-pressed="true"]')?.dataset.v || r.kind;
    const match = $('#clips-pl-match').value || null;
    const start = parseClock($('#clips-pl-start').value);
    const end = parseClock($('#clips-pl-end').value);
    if (Number.isNaN(start) || Number.isNaN(end)) { toast('Write times like 1:05 or 65.', 'error'); return null; }
    if (start != null && end != null && end <= start) { toast('The end must come after the start.', 'error'); return null; }
    const changing = r.match_id && String(r.match_id) !== String(match);
    if (changing && r.is_published) { toast('Unpublish the video before changing its match.', 'error'); return null; }
    if (changing && !confirmTap('match', button, 'Tap again to change the match')) return null;
    const body = {
      confirmed_previous_match: changing ? r.match_id : null,
      display_title: $('#clips-pl-title').value,
      confirm_review: true,
      match_id: match,
      registration_id: $('#clips-pl-player').value || null,
      kind,
      trim_start_s: start,
      trim_end_s: end,
    };
    if (!r.is_published) body.youtube_url = $('#clips-pl-youtube').value;
    const result = await post(r.session_uuid, body);
    Object.assign(r, result.submission);
    return r;
  }

  async function afterChange(message, moveOn) {
    toast(message, 'success');
    const keep = rows[cur] && rows[cur].session_uuid;
    const nextUp = moveOn ? rows.slice(cur + 1).concat(rows.slice(0, cur)).find((x) => x.status === 'completed' && !x.reviewed_at) : null;
    await refresh({ force: true });
    const target = nextUp ? nextUp.session_uuid : keep;
    const j = rows.findIndex((x) => x.session_uuid === target);
    const dlg = $('#clips-player');
    if (!dlg.open) return;
    if (j >= 0) { cur = j; fillPlayer(); } else if (moveOn) { dlg.close(); } else { syncActions(); }
  }

  async function removeCurrent(button) {
    const r = rows[cur];
    if (!r || !confirmTap('rm', button, 'Tap again to remove')) return;
    await busy(button, () => deleteSubmission(r.session_uuid));
    $('#clips-player').close();
  }

  document.addEventListener('click', async (ev) => {
    const tab = ev.target.closest('[data-ms-tab], [data-ms-go]');
    if (tab) { setTab(tab.dataset.msTab || tab.dataset.msGo); return; }
    const kc = ev.target.closest('#clips-kind-chips button');
    if (kc) {
      libraryPage = 1;
      kindFilter = kc.dataset.kind;
      document.querySelectorAll('#clips-kind-chips button').forEach((b) => b.setAttribute('aria-pressed', String(b === kc)));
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
    try {
      if (act === 'open') openPlayer(Number(el.dataset.i));
      else if (act === 'quick') {
        const r = rows[Number(el.dataset.i)];
        await busy(el, () => post(r.session_uuid, { match_id: el.dataset.m }));
        toast('Linked to the match.', 'success');
        refresh({ force: true });
      } else if (act === 'drop') {
        const r = rows[Number(el.dataset.i)];
        if (confirmTap('drop' + r.session_uuid, el, 'Tap again')) await busy(el, () => deleteSubmission(r.session_uuid));
      } else if (act === 'pick') { $('#clips-pl-match').value = el.dataset.m; syncActions(); }
      else if (act === 'save') {
        const saved = await busy(el, () => saveCurrent(el));
        if (saved) await afterChange('Saved.', false);
      } else if (act === 'save-publish') {
        const saved = await busy(el, async () => {
          const row = await saveCurrent(el);
          if (!row) return null;
          const result = await post(row.session_uuid, { published: true });
          Object.assign(row, result.submission);
          return row;
        });
        if (saved) await afterChange('Published on the match page.', true);
      } else if (act === 'publish') {
        const row = rows[cur];
        if (!row || !confirmTap('unpub', el, 'Tap again to unpublish')) return;
        await busy(el, async () => { Object.assign(row, (await post(row.session_uuid, { published: false })).submission); });
        await afterChange('Taken off the match page.', false);
      } else if (act === 'metadata') {
        const row = rows[cur];
        await busy(el, async () => { Object.assign(row, await API.post(`clips/submissions/${row.session_uuid}/metadata/`, {})); });
        if (rows[cur] === row) showDriveDetails(row);
      }
      else if (act === 'prev') step(-1);
      else if (act === 'next') step(1);
      else if (act === 'remove') await removeCurrent(el);
      else if (act === 'close') $('#clips-player').close();
    } catch (error) {
      toast((error && error.message) || 'That didn’t work. Try again.', 'error');
    }
  });

  document.addEventListener('change', (ev) => { if (ev.target.id === 'clips-pl-match') syncActions(); });

  document.addEventListener('keydown', (ev) => {
    const tabBtn = ev.target.closest && ev.target.closest('[data-ms-tab]');
    if (tabBtn && (ev.key === 'ArrowRight' || ev.key === 'ArrowLeft')) {
      const all = [...document.querySelectorAll('[data-ms-tab]')];
      const next = all[(all.indexOf(tabBtn) + (ev.key === 'ArrowRight' ? 1 : all.length - 1)) % all.length];
      setTab(next.dataset.msTab); next.focus();
      return;
    }
    const dlg = $('#clips-player');
    if (!dlg || !dlg.open || ev.target.closest('select,input,textarea')) return;
    if (ev.key === 'ArrowRight') step(1);
    else if (ev.key === 'ArrowLeft') step(-1);
  });

  // stop playback when closed
  document.addEventListener('close', (ev) => {
    if (ev.target && ev.target.id === 'clips-player') $('#clips-pl-frame').src = 'about:blank';
  }, true);

  document.addEventListener('click', async (event) => {
    const button = event.target.closest('#clips-refresh-metadata');
    if (!button) return;
    const ids = rows.filter((item) => item.status === 'completed' && item.drive_file_id).map((item) => item.session_uuid);
    if (!ids.length) { toast('There are no Drive videos on this page.', 'error'); return; }
    try {
      const {refreshed, failed, more} = await busy(button, () => API.post('clips/metadata/', {clips: ids}));
      await refresh({force: true});
      const message = refreshed || failed ? `Details updated: ${refreshed}. Not available: ${failed}.` : 'Details were checked a moment ago.';
      toast(message + (more ? ' More can be checked in a minute.' : ''), failed ? 'error' : 'success');
    } catch (error) { toast(error.message || 'Could not update the details.', 'error'); }
  });
  let libraryPage = 1;
  let libraryQueue = 'needs_review';
  let filterTimer;
  let requestVersion = 0;
  function selectQueue(value) {
    libraryQueue = value;
    libraryPage = 1;
    for (const button of document.querySelectorAll('[data-clip-queue]')) {
      const active = button.dataset.clipQueue === value;
      button.setAttribute('aria-pressed', String(active));
      if (active) $('#clips-results').setAttribute('aria-label', button.querySelector('span').textContent);
    }
    refresh({ force: true });
  }
  document.addEventListener('change', (event) => {
    if (event.target.id === 'clips-sort') {
      libraryPage = 1;
      refresh({ force: true });
    }
  });
  document.addEventListener('click', (event) => {
    const queue = event.target.closest('[data-clip-queue]');
    if (queue) {
      selectQueue(queue.dataset.clipQueue);
      return;
    }
    const button = event.target.closest('[data-library-step]');
    if (!button) return;
    libraryPage += Number(button.dataset.libraryStep);
    refresh({ force: true });
  });
  function buildFilterQuery() {
    const params = new URLSearchParams({page: libraryPage, queue: libraryQueue || '', sort: $('#clips-sort').value});
    const q = $('#clips-filter-search')?.value.trim() || '';
    if (q) params.set('q', q);
    const mt = $('#clips-filter-match')?.value || 'all';
    if (mt !== 'all') params.set('match', mt);
    if ($('#clips-group').value) params.set('group', $('#clips-group').value);
    if ($('#clips-source').value) params.set('source', $('#clips-source').value);
    if (kindFilter) params.set('kind', kindFilter);
    return `clips/?${params}`;
  }

  async function refresh(options) {
    const opts = options || {};
    const force = opts.force === true;
    if (dashData && !force && (Date.now() - lastFetchedAt) < CACHE_TTL_MS) {
      renderDashboard(dashData);
      return dashData;
    }
    if (inflightPromise && !force) return inflightPromise;

    setSyncStatus('Updating…', false);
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
        setErrorBanner((e && e.message) ? String(e.message) : 'Could not load your media. Try Refresh.');
        setSyncStatus('Not updated', true);
        return dashData;
      } finally {
        if (version === requestVersion) inflightPromise = null;
      }
    })();
    return inflightPromise;
  }

  try { setTab(['library', 'link', 'setup'].includes(localStorage.getItem('toc.mediaTab')) ? localStorage.getItem('toc.mediaTab') : 'library'); } catch (_) { setTab('library'); }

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
      toast('Rules saved.', 'success');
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
      toast('Removed.', 'info');
      refresh({ force: true });
    } catch (e) {
      toast((e && e.message) || 'Could not remove it.', 'error');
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
