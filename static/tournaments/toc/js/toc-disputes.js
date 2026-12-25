/**
 * TOC Disputes Module — Sprint 7
 * Dispute queue, detail drawer, resolution, escalation, staff assignment,
 * evidence management, nav badge.
 */
;(function () {
  'use strict';

  const API = window.TOC?.api;
  const slug = window.TOC?.slug;
  if (!API || !slug) return;

  const $ = (sel) => document.querySelector(sel);

  /** Disable a button, add a spinner, and restore on done. Returns a restore function. */
  function withSpinner(btn) {
    if (!btn) return function() {};
    var orig = btn.innerHTML;
    btn.disabled = true;
    btn.classList.add('opacity-50', 'pointer-events-none');
    btn.innerHTML = '<span class="inline-block w-4 h-4 border-2 border-current border-t-transparent rounded-full animate-spin mr-1"></span>' + orig;
    return function() {
      btn.disabled = false;
      btn.classList.remove('opacity-50', 'pointer-events-none');
      btn.innerHTML = orig;
    };
  }

  const severityConfig = {
    critical: { label: 'Critical', cls: 'bg-dc-dangerBg text-dc-danger', order: 0 },
    high:     { label: 'High',     cls: 'bg-dc-dangerBg text-dc-danger border border-dc-danger/30', order: 1 },
    medium:   { label: 'Medium',   cls: 'bg-dc-warningBg text-dc-warning border border-dc-warning/30', order: 2 },
    low:      { label: 'Low',      cls: 'bg-dc-text/10 text-dc-text border border-dc-border', order: 3 },
  };

  const statusConfig = {
    open:                    { label: 'Open',        cls: 'bg-dc-dangerBg text-dc-danger border-dc-danger/30' },
    under_review:            { label: 'Reviewing',   cls: 'bg-dc-warningBg text-dc-warning border-dc-warning/30' },
    escalated:               { label: 'Escalated',   cls: 'bg-theme-muted text-theme border-dc-border' },
    resolved_for_submitter:  { label: 'Resolved',    cls: 'bg-dc-successBg text-dc-success border-dc-success/30' },
    resolved_for_opponent:   { label: 'Resolved',    cls: 'bg-dc-successBg text-dc-success border-dc-success/30' },
    cancelled:               { label: 'Cancelled',   cls: 'bg-dc-text/10 text-dc-text border-dc-border' },
  };

  function toast(msg, type) { if (window.TOC?.toast) window.TOC.toast(msg, type); }

  function escHtml(value) {
    return String(value ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function normalizeSourceType(sourceType) {
    return sourceType === 'hub_support' ? 'hub_support' : 'match_dispute';
  }

  function safeUrl(rawUrl) {
    if (!rawUrl) return '';
    try {
      const parsed = new URL(String(rawUrl), window.location.origin);
      if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
        return parsed.href;
      }
    } catch (e) {
      // Invalid URL inputs are rendered as plain text only.
    }
    return '';
  }

  function formatUserDisplay(name, id) {
    if (name && id) return `${name} (ID: ${id})`;
    if (name) return name;
    if (id) return `User #${id}`;
    return '—';
  }

  function formatTeamDisplay(name, id) {
    if (name && id) return `${name} (ID: ${id})`;
    if (name) return name;
    if (id) return `Team #${id}`;
    return '—';
  }

  let allDisputes = [];
  let _debounceTimer = null;

  /* ─── Fetch & render ─────────────────────────────────────── */
  async function refresh() {
    const status = $('#dispute-filter-status')?.value || '';
    const source = $('#dispute-filter-source')?.value || '';
    const search = $('#dispute-search')?.value || '';
    try {
      const data = await API.get(`disputes/` +
        `?status=${status}&source=${source}&search=${encodeURIComponent(search)}`);
      allDisputes = data.disputes || [];
      renderQueue(allDisputes);
      renderCounters(allDisputes, data.open_count);
      updateNavBadge(data.open_count);
    } catch (e) {
      console.error('[disputes] fetch error', e);
    }
  }

  function debouncedRefresh() {
    clearTimeout(_debounceTimer);
    _debounceTimer = setTimeout(refresh, 300);
  }

  /* ─── Counters ───────────────────────────────────────────── */
  function renderCounters(disputes, openCount) {
    const source = $('#dispute-filter-source')?.value || '';
    const openLabel = $('#disputes-open-label');
    const reviewLabel = $('#disputes-review-label');
    const escalatedLabel = $('#disputes-escalated-label');

    if (source === 'hub_support') {
      if (openLabel) openLabel.textContent = 'Open Hub Tickets';
      if (reviewLabel) reviewLabel.textContent = 'Hub In Review';
      if (escalatedLabel) escalatedLabel.textContent = 'Escalated';
    } else if (source === 'match_dispute') {
      if (openLabel) openLabel.textContent = 'Open Match Disputes';
      if (reviewLabel) reviewLabel.textContent = 'Under Review';
      if (escalatedLabel) escalatedLabel.textContent = 'Escalated';
    } else {
      if (openLabel) openLabel.textContent = 'Open Disputes';
      if (reviewLabel) reviewLabel.textContent = 'Under Review';
      if (escalatedLabel) escalatedLabel.textContent = 'Escalated';
    }

    const el = (id, val) => { const e = $(`#disputes-${id}`); if (e) e.textContent = val; };
    el('open-count', openCount || 0);
    el('review-count', disputes.filter(d => d.status === 'under_review').length);
    el('escalated-count', disputes.filter(d => d.status === 'escalated').length);
  }

  /* ─── S7-F6: Nav badge ──────────────────────────────────── */
  function updateNavBadge(count) {
    const badge = document.querySelector('[data-tab="disputes"] .dispute-badge');
    if (badge) {
      badge.textContent = count;
      badge.classList.toggle('hidden', !count);
    }
    // Also try to add badge dynamically if not present
    const navBtn = document.querySelector('[data-tab="disputes"]');
    if (navBtn && !badge && count > 0) {
      const b = document.createElement('span');
      b.className = 'dispute-badge absolute -top-1 -right-1 w-4 h-4 bg-dc-dangerBg text-dc-danger text-xs font-semibold rounded-full flex items-center justify-center';
      b.textContent = count;
      navBtn.style.position = 'relative';
      navBtn.appendChild(b);
    }
  }

  /* ─── S7-F1: Dispute queue rendering ─────────────────────── */
  function renderQueue(disputes) {
    const container = $('#dispute-queue');
    if (!container) return;

    if (!disputes.length) {
      container.innerHTML = `
        <div class="flex items-center justify-center h-40 text-dc-text text-sm py-12">
          <div class="text-center">
            <i data-lucide="check-circle" class="w-12 h-12 text-dc-success/20 mx-auto mb-3"></i>
            <p>No disputes found</p>
          </div>
        </div>`;
      if (typeof lucide !== 'undefined') lucide.createIcons();
      return;
    }

    // Sort by severity then date
    const sorted = [...disputes].sort((a, b) => {
      const sa = severityConfig[a.severity]?.order ?? 4;
      const sb = severityConfig[b.severity]?.order ?? 4;
      if (sa !== sb) return sa - sb;
      return new Date(b.opened_at) - new Date(a.opened_at);
    });

    container.innerHTML = sorted.map(d => {
      const sev = severityConfig[d.severity] || severityConfig.low;
      const st = statusConfig[d.status] || statusConfig.open;
      const timeAgo = relativeTime(d.opened_at);
      const safeUiId = escHtml(d.ui_id || d.id);
      const safeMatchId = d.match_id ? escHtml(d.match_id) : '';
      const safeReason = escHtml(d.reason_display);
      const safeDesc = escHtml(d.description?.substring(0, 120) || '');
      const safeAssigned = d.resolved_by_user_id ? escHtml(d.resolved_by_user_id) : '';
      const sourceBadge = d.source_type === 'hub_support'
        ? '<span class="text-xs text-dc-info bg-dc-infoBg border border-dc-info/30 px-1.5 py-0.5 rounded-full">Hub Ticket</span>'
        : '';
      return `
        <div class="p-4 hover:bg-dc-panel transition-colors cursor-pointer flex items-start gap-4" data-click="TOC.disputes.openDetail" data-click-args="['${safeUiId}']">
          <div class="flex-shrink-0 mt-1">
            <span class="text-xs font-medium px-2 py-0.5 rounded-full ${sev.cls}">${sev.label}</span>
          </div>
          <div class="flex-1 min-w-0">
            <div class="flex items-center gap-2 mb-1">
              <span class="text-[13px] font-semibold text-dc-textBright">Dispute #${escHtml(d.id)}</span>
              <span class="text-xs font-medium px-2 py-0.5 rounded-full border ${st.cls}">${st.label}</span>
              ${sourceBadge}
              ${d.match_id ? `<span class="text-xs text-dc-text tabular-nums">Match #${safeMatchId}</span>` : ''}
            </div>
            <p class="text-xs text-dc-text truncate">${safeReason}: ${safeDesc}${d.description?.length > 120 ? '...' : ''}</p>
            <div class="flex items-center gap-3 mt-1 text-xs text-dc-text">
              <span>${escHtml(timeAgo)}</span>
              ${d.resolved_by_user_id ? `<span>Assigned: #${safeAssigned}</span>` : ''}
            </div>
          </div>
          <div class="flex-shrink-0">
            <i data-lucide="chevron-right" class="w-4 h-4 text-dc-text"></i>
          </div>
        </div>`;
    }).join('');

    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  /* ─── S7-F2: Dispute detail drawer ──────────────────────── */
  async function openDetail(ref) {
    const normalized = String(ref || '');
    const isHubTicket = normalized.startsWith('hub-');
    const numericId = parseInt(normalized.replace(/^[a-z]+-/, ''), 10);
    if (!Number.isFinite(numericId)) {
      toast('Invalid dispute reference', 'error');
      return;
    }
    try {
      const detailUrl = isHubTicket ? `disputes/hub-tickets/${numericId}/` : `disputes/${numericId}/`;
      const d = await API.get(detailUrl);
      const sev = severityConfig[d.severity] || severityConfig.low;
      const st = statusConfig[d.status] || statusConfig.open;
      const isOpen = ['open', 'under_review', 'escalated'].includes(d.status) && d.is_actionable !== false;
      const sourceType = normalizeSourceType(d.source_type);
      const openedByText = formatUserDisplay(d.opened_by_name, d.opened_by_user_id);
      const resolvedByText = formatUserDisplay(d.resolved_by_name, d.resolved_by_user_id);
      const teamText = (d.opened_by_team_name || d.opened_by_team_id)
        ? formatTeamDisplay(d.opened_by_team_name, d.opened_by_team_id)
        : '';
      const matchText = d.match_id ? `#${d.match_id}` : (d.match_ref || 'N/A');
      const sourceHint = d.source_type === 'hub_support'
        ? `<div class="text-xs font-medium text-dc-info">Source: HUB Support Ticket</div>`
        : '';

      const html = `
        <div class="p-6 space-y-4 max-h-[80vh] overflow-y-auto">
          <div class="flex items-center justify-between">
            <h3 class="font-semibold text-lg text-dc-textBright">Dispute #${d.id}</h3>
            <div class="flex items-center gap-2">
              <span class="text-xs font-medium px-2 py-0.5 rounded-full ${sev.cls}">${sev.label}</span>
              <span class="text-xs font-medium px-2 py-0.5 rounded-full border ${st.cls}">${st.label}</span>
            </div>
          </div>

          <div class="space-y-2 text-xs">
            <div class="flex justify-between text-dc-text"><span>Reason</span><span class="text-dc-textBright">${escHtml(d.reason_display)}</span></div>
            <div class="flex justify-between text-dc-text"><span>Match</span><span class="text-dc-textBright tabular-nums">${escHtml(matchText)}</span></div>
            <div class="flex justify-between text-dc-text"><span>Opened By</span><span class="text-dc-textBright">${escHtml(openedByText)}</span></div>
            ${teamText ? `<div class="flex justify-between text-dc-text"><span>Team</span><span class="text-dc-textBright">${escHtml(teamText)}</span></div>` : ''}
            <div class="flex justify-between text-dc-text"><span>Opened</span><span class="text-dc-textBright tabular-nums">${escHtml(d.opened_at ? new Date(d.opened_at).toLocaleString() : '—')}</span></div>
            ${resolvedByText !== '—' ? `<div class="flex justify-between text-dc-text"><span>Resolved By</span><span class="text-dc-textBright">${escHtml(resolvedByText)}</span></div>` : ''}
            ${d.resolved_at ? `<div class="flex justify-between text-dc-text"><span>Resolved</span><span class="text-dc-textBright tabular-nums">${escHtml(new Date(d.resolved_at).toLocaleString())}</span></div>` : ''}
          </div>

          <div class="bg-dc-panel border border-dc-border rounded-lg p-3">
            <p class="text-xs font-medium text-dc-text mb-1">Description</p>
            ${sourceHint}
            <p class="text-[13px] text-dc-textBright leading-relaxed">${escHtml(d.description || 'No description provided.')}</p>
          </div>

          ${d.resolution_notes ? `
          <div class="bg-dc-panel border border-dc-border rounded-lg p-3">
            <p class="text-xs font-medium text-dc-text mb-1">Resolution Notes</p>
            <p class="text-[13px] text-dc-textBright leading-relaxed">${escHtml(d.resolution_notes)}</p>
          </div>` : ''}

          ${d.evidence?.length ? `
          <div>
            <p class="text-xs font-medium text-dc-text mb-2">Evidence (${d.evidence.length})</p>
            <div class="space-y-2">
              ${d.evidence.map(e => {
                const evidenceUrl = safeUrl(e.url);
                const safeEvidenceTitle = escHtml(e.notes || e.evidence_type);
                const safeEvidenceTextUrl = escHtml(e.url || '');
                if (!evidenceUrl) {
                  return `
                <div class="flex items-center gap-2 bg-dc-panel border border-dc-border rounded-lg p-2">
                  <i data-lucide="${e.evidence_type === 'video' ? 'video' : 'image'}" class="w-4 h-4 text-theme flex-shrink-0"></i>
                  <div class="flex-1 min-w-0">
                    <p class="text-xs text-dc-textBright truncate">${safeEvidenceTitle}</p>
                    <p class="text-xs text-dc-text truncate">${safeEvidenceTextUrl || 'Invalid evidence URL'}</p>
                  </div>
                </div>`;
                }
                return `
                <a href="${escHtml(evidenceUrl)}" target="_blank" rel="noopener noreferrer" class="tc-icon-btn">
                  <i data-lucide="${e.evidence_type === 'video' ? 'video' : 'image'}" class="w-4 h-4 text-theme flex-shrink-0"></i>
                  <div class="flex-1 min-w-0">
                    <p class="text-xs text-dc-textBright truncate">${safeEvidenceTitle}</p>
                    <p class="text-xs text-dc-text truncate">${safeEvidenceTextUrl}</p>
                  </div>
                  <i data-lucide="external-link" class="w-3 h-3 text-dc-text flex-shrink-0"></i>
                </a>`;
              }).join('')}
            </div>
          </div>` : ''}

          ${isOpen ? `
          <div class="border-t border-dc-border pt-4 space-y-3">
            <p class="text-xs font-medium text-dc-text">Actions</p>
            <div class="grid grid-cols-2 gap-2">
              <button data-click="TOC.disputes.openResolveForm" data-click-args="[${d.id}, '${sourceType}']" data-cap-require="resolve_disputes" class="tc-btn">Resolve</button>
              <button data-click="TOC.disputes.escalate" data-click-args="[${d.id}, '${sourceType}']" data-cap-require="resolve_disputes" class="tc-btn">Escalate</button>
            </div>
            <div class="flex gap-2">
              <input id="assign-staff-id" type="number" placeholder="Staff User ID" class="tc-input flex-1">
              <button data-click="TOC.disputes.assign" data-click-args="[${d.id}, '${sourceType}']" data-cap-require="resolve_disputes" class="tc-btn">Assign</button>
            </div>
          </div>` : ''}
        </div>`;
      showOverlay('dispute-detail-overlay', html);
    } catch (e) {
      toast(e.message || 'Failed to load dispute', 'error');
    }
  }

  /* ─── S7-F3: Resolution form ────────────────────────────── */
  function openResolveForm(id, sourceType) {
    closeOverlay('dispute-detail-overlay');
    const source = normalizeSourceType(sourceType);
    const html = `
      <div class="p-6 space-y-4">
        <h3 class="font-semibold text-lg text-dc-textBright">Resolve Dispute #${id}</h3>
        <div>
          <label class="text-xs font-medium text-dc-text block mb-1">Ruling</label>
          <select id="resolve-ruling" class="tc-input w-full">
            <option value="submitter_wins">Submitter Wins</option>
            <option value="opponent_wins">Opponent Wins</option>
            <option value="cancelled">Cancel Dispute</option>
          </select>
        </div>
        <div>
          <label class="text-xs font-medium text-dc-text block mb-1">Resolution Notes</label>
          <textarea id="resolve-notes" rows="3" class="tc-input w-full resize-none" placeholder="Explain your ruling..."></textarea>
        </div>
        <button data-click="TOC.disputes.confirmResolve" data-click-args="[${id}, '${source}']" data-cap-require="resolve_disputes" class="tc-btn w-full">Issue Ruling</button>
      </div>`;
    showOverlay('resolve-overlay', html);
  }

  async function confirmResolve(id, sourceType) {
    var btn = $('[onclick*="confirmResolve"]');
    var restore = withSpinner(btn);
    try {
      await API.post(`disputes/${id}/resolve/`, {
        ruling: $('#resolve-ruling')?.value || 'submitter_wins',
        resolution_notes: $('#resolve-notes')?.value || '',
        source_type: sourceType || 'match_dispute',
      });
      toast('Dispute resolved', 'success');
      closeOverlay('resolve-overlay');
      refresh();
    } catch (e) { toast(e.message || 'Failed', 'error'); }
    finally { restore(); }
  }

  /* ─── S7-F4: Escalate ───────────────────────────────────── */
  function escalate(id, sourceType) {
    const source = normalizeSourceType(sourceType);
    showOverlay('escalate-overlay', `
      <div class="p-5 space-y-4">
        <div class="flex items-center justify-between">
          <h3 class="font-semibold text-base text-dc-textBright">Escalate Dispute</h3>
          <button data-click="TOC.disputes.closeOverlay" data-click-args="[&quot;escalate-overlay&quot;]" class="tc-link"><i data-lucide="x" class="w-4 h-4"></i></button>
        </div>
        <p class="text-[13px] text-dc-text">Escalating will flag this dispute for senior staff review.</p>
        <div>
          <label class="block text-xs text-dc-text mb-1">Reason <span class="normal-case text-dc-text">(optional)</span></label>
          <textarea id="escalate-reason" rows="3" class="tc-input w-full resize-none" placeholder="Describe why this needs escalation..."></textarea>
        </div>
        <div class="flex gap-3">
          <button data-click="TOC.disputes._confirmEscalate" data-click-args="['${id}', '${source}']" class="tc-btn flex-1">Escalate</button>
          <button data-click="TOC.disputes.closeOverlay" data-click-args="[&quot;escalate-overlay&quot;]" class="tc-btn">Cancel</button>
        </div>
      </div>`);
  }

  async function _confirmEscalate(id, sourceType) {
    const reason = document.getElementById('escalate-reason')?.value.trim() || '';
    var btn = $('[onclick*="_confirmEscalate"]');
    var restore = withSpinner(btn);
    try {
      await API.post(`disputes/${id}/escalate/`, {
        reason,
        source_type: sourceType || 'match_dispute',
      });
      toast('Dispute escalated', 'info');
      closeOverlay('escalate-overlay');
      closeOverlay('dispute-detail-overlay');
      refresh();
    } catch (e) { toast(e.message || 'Failed', 'error'); }
    finally { restore(); }
  }

  /* ─── S7-F5: Staff assignment ───────────────────────────── */
  async function assign(id, sourceType) {
    const staffId = $('#assign-staff-id')?.value;
    if (!staffId) { toast('Enter staff user ID', 'error'); return; }
    try {
      await API.post(`disputes/${id}/assign/`, {
        staff_user_id: parseInt(staffId),
        source_type: sourceType || 'match_dispute',
      });
      toast('Dispute assigned', 'success');
      closeOverlay('dispute-detail-overlay');
      refresh();
    } catch (e) { toast(e.message || 'Failed', 'error'); }
  }

  /* ─── Helpers ────────────────────────────────────────────── */
  function relativeTime(iso) {
    if (!iso) return '';
    const diff = Date.now() - new Date(iso).getTime();
    const mins = Math.floor(diff / 60000);
    if (mins < 1) return 'just now';
    if (mins < 60) return `${mins}m ago`;
    const hrs = Math.floor(mins / 60);
    if (hrs < 24) return `${hrs}h ago`;
    return `${Math.floor(hrs / 24)}d ago`;
  }

  function showOverlay(id, innerHtml) {
    document.getElementById(id)?.remove();
    const modal = document.createElement('div');
    modal.id = id;
    modal.className = 'fixed inset-0 z-[110] flex items-center justify-center';
    modal.innerHTML = `
      <div class="absolute inset-0 bg-scrim" data-click="TOC.disputes.closeOverlay" data-click-args="['${id}']"></div>
      <div class="bg-dc-surface border border-dc-border rounded-xl w-full max-w-lg relative z-10 overflow-hidden">
        <div class="h-1 w-full bg-accent"></div>
        ${innerHtml}
      </div>`;
    document.body.appendChild(modal);
    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  function closeOverlay(id) { document.getElementById(id)?.remove(); }

  /* ─── Init ───────────────────────────────────────────────── */
  function init() { refresh(); }

  window.TOC = window.TOC || {};
  window.TOC.disputes = {
    init, refresh, debouncedRefresh,
    openDetail, openResolveForm, confirmResolve,
    escalate, _confirmEscalate, assign,
    closeOverlay,
  };

  document.addEventListener('toc:tab-changed', function (e) {
    if (e.detail?.tab === 'disputes') init();
  });
})();
