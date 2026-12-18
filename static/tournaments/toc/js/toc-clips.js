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
  function esc(s) { const d = document.createElement('div'); d.textContent = s == null ? '' : String(s); return d.innerHTML; }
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
    setTxt('#clips-stat-unassigned', String(stats.unassigned || 0));
    setTxt('#clips-stat-active', String(stats.active || 0));
    setTxt('#clips-stat-failed', String(stats.failed || 0));
    setTxt('#clips-stat-quota', `${formatBytes(quota.used_bytes || 0)} / ${s.tournament_quota_gb || 50} GB`);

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

  function renderSubmissions(rows, matches, participants) {
    const tbody = $('#clips-submissions-tbody');
    if (!tbody) return;
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="6" class="text-center text-xs text-dc-text py-8">No clip submissions match the current filter.</td></tr>';
      return;
    }

    const matchOpts = ['<option value="">Unassigned match</option>']
      .concat(matches.map((m) => `<option value="${m.id}">${esc(m.label)}</option>`))
      .join('');
    const playerOpts = ['<option value="">Unassigned player</option>']
      .concat((participants || []).map((p) => `<option value="${p.id}">${esc(p.label)}</option>`))
      .join('');

    tbody.innerHTML = rows.map((row) => {
      const submitter = row.submitted_by
        ? `<span class="text-white font-semibold">@${esc(row.submitted_by)}</span>`
        : '<span class="text-dc-warning font-semibold">Anonymous Guest</span>';
      const sourceBadge = `<span class="text-[10px] font-mono text-dc-text">${esc(row.source)}</span>`;
      const noteHtml = row.client_note ? `<p class="text-[11px] text-dc-text mt-1 truncate max-w-[220px]" title="${esc(row.client_note)}">${esc(row.client_note)}</p>` : '';
      const assignBadge = row.assignment_status === 'unassigned'
        ? '<span class="text-[10px] text-dc-warning font-bold">Needs Review</span>'
        : `<span class="text-[10px] text-dc-success font-bold">${esc(row.assignment_status)}</span>`;

      return `<tr>
        <td>
          <div class="font-semibold text-white text-xs truncate max-w-[220px]" title="${esc(row.original_filename)}">${esc(row.original_filename)}</div>
          <div class="text-[10px] text-dc-text font-mono">${esc(row.created_at ? new Date(row.created_at).toLocaleString() : '')}</div>
          ${noteHtml}
        </td>
        <td>
          <div class="text-xs">${submitter}</div>
          <div>${sourceBadge} · ${assignBadge}</div>
        </td>
        <td class="space-y-1.5">
          <select class="toc-input px-2 py-1 text-xs max-w-[210px] block w-full"
                  aria-label="Assign player for ${esc(row.original_filename)}"
                  data-change="TOC.clips.assignPlayer"
                  data-change-args='["${esc(row.session_uuid)}"]'
                  data-change-pass="value">
            ${playerOpts.replace(`value="${row.registration_id}"`, `value="${row.registration_id}" selected`)}
          </select>
          <select class="toc-input px-2 py-1 text-xs max-w-[210px] block w-full"
                  aria-label="Assign match for ${esc(row.original_filename)}"
                  data-change="TOC.clips.assignMatch"
                  data-change-args='["${esc(row.session_uuid)}"]'
                  data-change-pass="value">
            ${matchOpts.replace(`value="${row.match_id}"`, `value="${row.match_id}" selected`)}
          </select>
        </td>
        <td>
          <div class="text-xs text-white font-mono">${formatBytes(row.file_size_bytes)}</div>
          <div class="text-[10px] text-dc-text">${row.upload_mode === 'proxy' ? 'Streaming Fallback' : 'Direct Upload'}</div>
        </td>
        <td>
          ${statusPill(row.status)}
          ${row.error_message ? `<p class="text-[10px] text-dc-danger mt-1 max-w-[180px] truncate" title="${esc(row.error_message)}">${esc(row.error_message)}</p>` : ''}
        </td>
        <td class="text-right space-x-2 whitespace-nowrap">
          ${row.drive_web_view_link ? `<a href="${esc(row.drive_web_view_link)}" target="_blank" rel="noopener" class="text-xs text-theme font-bold hover:underline">Open Drive</a>` : ''}
          ${row.assignment_status === 'unassigned' && row.status === 'completed' ? `<button type="button" data-click="TOC.clips.markReviewed" data-click-args='["${esc(row.session_uuid)}"]' class="text-xs text-dc-success font-bold hover:underline">Mark Reviewed</button>` : ''}
          <button type="button" data-click="TOC.clips.deleteSubmission" data-click-args='["${esc(row.session_uuid)}"]' class="text-xs text-dc-danger hover:underline">Remove</button>
        </td>
      </tr>`;
    }).join('');
  }

  function buildFilterQuery() {
    const params = new URLSearchParams();
    const st = $('#clips-filter-status')?.value || 'all';
    const asg = $('#clips-filter-assignment')?.value || 'all';
    const q = $('#clips-filter-search')?.value.trim() || '';
    if (st && st !== 'all') params.set('status', st);
    if (asg && asg !== 'all') params.set('assignment', asg);
    if (q) params.set('q', q);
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
    inflightPromise = (async () => {
      try {
        const data = await API.get(buildFilterQuery());
        lastFetchedAt = Date.now();
        renderDashboard(data);
        return data;
      } catch (e) {
        const msg = (e && e.message) ? String(e.message) : 'Failed to load Media Submissions';
        setErrorBanner(msg);
        setSyncStatus('Sync failed', true);
        return dashData;
      } finally {
        inflightPromise = null;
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
      const data = await API.post('clips/settings/', payload);
      lastFetchedAt = Date.now();
      renderDashboard(data);
      toast('Media Submissions settings saved.', 'success');
    } catch (e) {
      toast((e && e.message) || 'Failed to save Media Submissions settings.', 'error');
    }
  }

  async function verifyFolder() {
    try {
      const folderId = $('#clips-folder-id')?.value.trim() || '';
      const data = await API.post('clips/folder/', { action: 'verify', drive_folder_id: folderId });
      lastFetchedAt = Date.now();
      renderDashboard(data);
      toast(`Folder verified: ${data.folder?.name || 'OK'}`, 'success');
    } catch (e) {
      toast((e && e.message) || 'Folder verification failed.', 'error');
    }
  }

  async function createFolder() {
    try {
      const parentId = $('#clips-folder-id')?.value.trim() || '';
      const data = await API.post('clips/folder/', { action: 'create', parent_folder_id: parentId });
      lastFetchedAt = Date.now();
      renderDashboard(data);
      toast(`Created Drive folder: ${data.folder?.name || 'OwnLobby Clips'}`, 'success');
    } catch (e) {
      toast((e && e.message) || 'Could not create Drive folder.', 'error');
    }
  }

  async function generateGuestLink() {
    if (dashData && dashData.guest_link && dashData.guest_link.active
        && !confirmTap('regen', $('#clips-generate-link-btn'), 'Tap again: old link stops')) return;
    try {
      const data = await API.post('clips/guest-link/', {});
      lastFetchedAt = Date.now();
      renderDashboard(data);
      toast('New upload link ready. Copy it and share it.', 'success');
    } catch (e) {
      toast((e && e.message) || 'Failed to generate guest link.', 'error');
    }
  }

  async function revokeGuestLink() {
    if (!confirmTap('revoke', $('#clips-revoke-link-btn'), 'Tap again to confirm')) return;
    try {
      const data = await API.delete('clips/guest-link/');
      lastFetchedAt = Date.now();
      renderDashboard(data);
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
      const data = await API.post('clips/oauth/disconnect/', {});
      lastFetchedAt = Date.now();
      renderDashboard(data);
      toast('Google Drive disconnected.', 'info');
    } catch (e) {
      toast((e && e.message) || 'Failed to disconnect Google Drive.', 'error');
    }
  }

  async function assignMatch(sessionUuid, matchId) {
    try {
      await API.post(`clips/submissions/${sessionUuid}/assign/`, { match_id: matchId || null });
      toast('Clip match assignment updated.', 'success');
      refresh({ force: true });
    } catch (e) {
      toast((e && e.message) || 'Failed to assign clip.', 'error');
    }
  }

  async function assignPlayer(sessionUuid, registrationId) {
    try {
      await API.post(`clips/submissions/${sessionUuid}/assign/`, { registration_id: registrationId || null });
      toast('Clip player assignment updated.', 'success');
      refresh({ force: true });
    } catch (e) {
      toast((e && e.message) || 'Failed to assign player.', 'error');
    }
  }

  async function markReviewed(sessionUuid) {
    try {
      await API.post(`clips/submissions/${sessionUuid}/assign/`, { assignment_status: 'reviewed' });
      toast('Clip marked as reviewed.', 'success');
      refresh({ force: true });
    } catch (e) {
      toast((e && e.message) || 'Failed to update clip.', 'error');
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
    refresh({ force: true });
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
    assignMatch,
    assignPlayer,
    markReviewed,
    deleteSubmission,
    applyFilters,
  };
})();
