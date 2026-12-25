/**
 * TOC — Participants Tab (toc-participants.js)
 *
 * Tier-1 Esports Organizer UX
 * - Semantic status badges (FACEIT-style)
 * - System verification checks column
 * - Quick Review inline panel (zero-drawer verification fast-lane)
 * - Drawer overhaul with card-based layout
 * - Destructive action safety confirmations (custom modal, reason required)
 * - Optimistic UI (instant DOM updates, zero reloads)
 * - Rich CSV export (registration answers, txn IDs, phone numbers)
 */
;(function () {
  'use strict';

  const $ = (s, c) => (c || document).querySelector(s);
  const $$ = (s, c) => [...(c || document).querySelectorAll(s)];
  const canReviewPayments = () => (window.TOC_USER_CAPABILITIES || []).some(cap => cap === 'full_access' || cap === 'approve_payments');

  /* ── State ─────────────────────────────────────────────────────── */
  let currentPage = 1;
  let currentData = null;     // latest API response
  let selectedIds = new Set();
  let currentOrdering = '-registered_at';
  let debounceTimer = null;
  let systemChecks = {};       // { regId: [flags] }  — cached per tab load
  let systemChecksLoadedAt = 0;
  let systemChecksPromise = null;
  let expandedQuickReview = null; // currently expanded row id (or null)
  let verificationToggleBound = false;
  let verificationStatusTimer = null;
  const SYSTEM_CHECKS_TTL_MS = 25000;

  /* ── Semantic Status Badges ────────────────────────────────────── */
  const STATUS_CONFIG = {
    payment_submitted:  { bg: 'bg-dc-warningBg',    border: 'border-dc-warning/30',   text: 'text-dc-warning',   label: 'Awaiting Verification', icon: 'clock' },
    submitted:          { bg: 'bg-dc-warningBg',    border: 'border-dc-warning/30',   text: 'text-dc-warning',   label: 'Awaiting Verification', icon: 'clock' },
    needs_review:       { bg: 'bg-dc-warningBg',    border: 'border-dc-warning/30',   text: 'text-dc-warning',   label: 'Awaiting Verification', icon: 'clock' },
    confirmed:          { bg: 'bg-dc-successBg',  border: 'border-dc-success/30', text: 'text-dc-success', label: 'Ready to Play', icon: 'check-circle' },
    auto_approved:      { bg: 'bg-dc-successBg',  border: 'border-dc-success/30', text: 'text-dc-success', label: 'Ready to Play', icon: 'check-circle' },
    pending:            { bg: 'bg-dc-warningBg',   border: 'border-dc-warning/30',  text: 'text-dc-warning',  label: 'Action Required', icon: 'alert-circle' },
    waitlisted:         { bg: 'bg-theme-muted',   border: 'border-dc-border',  text: 'text-theme',  label: 'Waitlist', icon: 'clock-3' },
    rejected:           { bg: 'bg-dc-dangerBg',      border: 'border-dc-danger/30',     text: 'text-dc-danger',     label: 'Disqualified', icon: 'x-circle' },
    cancelled:          { bg: 'bg-dc-panel',     border: 'border-dc-border',    text: 'text-dc-text',    label: 'Cancelled', icon: 'minus-circle' },
    no_show:            { bg: 'bg-dc-dangerBg',      border: 'border-dc-danger/30',     text: 'text-dc-danger',     label: 'Disqualified', icon: 'x-circle' },
    draft:              { bg: 'bg-dc-panel',     border: 'border-dc-border',    text: 'text-dc-text',    label: 'Draft', icon: 'file-edit' },
  };

  const PAYMENT_CONFIG = {
    Verified: { bg: 'bg-dc-successBg', border: 'border-dc-success/30', text: 'text-dc-success' },
    Pending:  { bg: 'bg-dc-warningBg',   border: 'border-dc-warning/30',   text: 'text-dc-warning' },
    Rejected: { bg: 'bg-dc-dangerBg',     border: 'border-dc-danger/30',     text: 'text-dc-danger'  },
    None:     { bg: 'bg-dc-panel',     border: 'border-dc-border',    text: 'text-dc-text' },
  };

  /* ── Load ───────────────────────────────────────────────────────── */

  async function load() {
    const params = new URLSearchParams();
    params.set('page', currentPage);
    params.set('ordering', currentOrdering);

    const status = $('#filter-status')?.value;
    const payment = $('#filter-payment')?.value;
    const checkin = $('#filter-checkin')?.value;
    const search = $('#filter-search')?.value?.trim();

    if (status) params.set('status', status);
    if (payment) params.set('payment', payment);
    if (checkin) params.set('checkin', checkin);
    if (search) params.set('search', search);

    try {
      const data = await TOC.fetch(`${TOC.config.apiBase}/participants/?${params}`);
      currentData = data;
      render(data);
      updateBadge(data.total);
    } catch (err) {
      console.error('[TOC.participants] load error:', err);
      const tbody = $('#participants-tbody');
      if (tbody) {
        tbody.innerHTML = `
          <tr><td colspan="9" class="px-6 py-12 text-center">
            <p class="text-dc-danger text-sm">Failed to load participants.</p>
            <button data-click="TOC.participants.load" class="tc-link mt-3 underline">Retry</button>
          </td></tr>`;
      }
    }
  }

  /** Fetch system checks in background and patch visible check icons */
  async function loadSystemChecks(options) {
    const opts = options || {};
    const now = Date.now();
    if (!opts.force && systemChecksLoadedAt > 0 && (now - systemChecksLoadedAt) < SYSTEM_CHECKS_TTL_MS) {
      return;
    }
    if (systemChecksPromise) {
      return systemChecksPromise;
    }

    systemChecksPromise = (async function () {
    try {
      const data = await TOC.fetch(`${TOC.config.apiBase}/participants/system-checks/`);
      systemChecks = data.per_registration || {};
      systemChecksLoadedAt = Date.now();
      // Re-render check icons for visible rows
      if (currentData) {
        currentData.results.forEach(row => {
          const cell = document.querySelector(`[data-checks-id="${row.id}"]`);
          if (cell) cell.innerHTML = renderCheckIcon(row.id);
        });
        if (typeof lucide !== 'undefined') lucide.createIcons();
      }
    } catch (e) {
      console.warn('[TOC.participants] system checks load error:', e);
    } finally {
      systemChecksPromise = null;
    }
    })();

    return systemChecksPromise;
  }

  /* ── Verification Policy Toggle (Free Entry) ───────────────────── */

  function setVerificationStatus(message) {
    const el = $('#free-verification-status');
    if (!el) return;
    el.textContent = message || '';
  }

  async function saveVerificationPolicy(enabled) {
    const toggle = $('#toggle-free-verification');
    if (!toggle || !window.TOC || !TOC.config) return;

    toggle.disabled = true;
    if (verificationStatusTimer) {
      clearTimeout(verificationStatusTimer);
      verificationStatusTimer = null;
    }
    setVerificationStatus('Saving...');

    try {
      const payload = { free_entry_requires_team_verification: !!enabled };
      const data = await TOC.fetch(`${TOC.config.apiBase}/participants/verification-policy/`, {
        method: 'POST',
        body: payload,
      });
      const policy = (data && data.policy) ? data.policy : payload;
      if (window.TOC_CONFIG) {
        window.TOC_CONFIG.verificationPolicy = policy;
      }
      setVerificationStatus('Saved');
      if (window.TOC && TOC.toast) {
        TOC.toast('Verification policy updated', 'success');
      }
    } catch (err) {
      toggle.checked = !enabled;
      setVerificationStatus('Save failed');
      if (window.TOC && TOC.toast) {
        TOC.toast(err.message || 'Failed to update policy', 'error');
      }
    } finally {
      toggle.disabled = false;
      verificationStatusTimer = setTimeout(() => setVerificationStatus(''), 2000);
    }
  }

  function initVerificationToggle() {
    if (verificationToggleBound) return;
    const toggle = $('#toggle-free-verification');
    if (!toggle) return;
    verificationToggleBound = true;
    const policy = (window.TOC_CONFIG && window.TOC_CONFIG.verificationPolicy) || {};
    toggle.checked = !!policy.free_entry_requires_team_verification;
    toggle.addEventListener('change', () => {
      saveVerificationPolicy(toggle.checked);
    });
  }

  /* ── Render Grid ────────────────────────────────────────────────── */

  function render(data) {
    // Dynamic column header for IGL/Game ID column
    var thIgl = document.getElementById('th-igl-gameid');
    if (thIgl) {
      var cfg = window.TOC_CONFIG || {};
      if (cfg.isSolo) {
        thIgl.textContent = cfg.gameIdLabel || 'Game ID';
        thIgl.title = 'Player game-specific identifier';
      } else {
        thIgl.textContent = 'IGL';
        thIgl.title = 'In-Game Leader / Captain';
      }
    }
    renderRows(data.results);
    renderPagination(data);
    selectedIds.clear();
    expandedQuickReview = null;
    updateBulkBar();
    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  function renderRows(rows) {
    const tbody = $('#participants-tbody');
    if (!tbody) return;

    if (!rows || rows.length === 0) {
      tbody.innerHTML = `
        <tr><td colspan="9" class="px-6 py-16 text-center">
          <div class="flex flex-col items-center gap-3">
            <i data-lucide="inbox" class="w-10 h-10 text-dc-text"></i>
            <p class="text-dc-text text-sm">No participants found.</p>
            <p class="text-dc-text text-[13px]">Adjust filters or wait for registrations.</p>
          </div>
        </td></tr>`;
      return;
    }

    tbody.innerHTML = rows.map(row => {
      const scBase = STATUS_CONFIG[row.status] || STATUS_CONFIG.draft;
      const sc = row.is_hard_blocked
        ? { bg: 'bg-dc-dangerBg', border: 'border-dc-danger/30', text: 'text-dc-danger', label: 'Blocked', icon: 'ban' }
        : scBase;
      const pc = PAYMENT_CONFIG[row.payment_status] || PAYMENT_CONFIG.None;
      const checked = selectedIds.has(row.id) ? 'checked' : '';
      const isAwaitingVerification = ['payment_submitted', 'submitted', 'needs_review'].includes(row.status);

      let html = `
        <tr class="border-b border-dc-border hover:bg-dc-panel transition-colors cursor-pointer group"
            data-reg-id="${row.id}">
          <td class="px-3 py-2.5" data-click="event.stopPropagation">
            <input type="checkbox" class="tc-check row-select" value="${row.id}" ${checked}
                   data-change="TOC.participants.toggleSelect" data-change-args="[${row.id}]" data-change-pass="checked">
          </td>
          <td class="px-3 py-2.5" data-click="TOC.participants.openDetail" data-click-args="[${row.id}]">
            <div class="flex items-center gap-2.5">
              ${(row.team_logo_url || row.profile_avatar_url)
                ? `<img src="${esc(row.team_logo_url || row.profile_avatar_url)}" alt="" class="w-7 h-7 rounded-lg object-cover flex-shrink-0"
                       data-fallback="hide-show-next">
                   <div class="w-7 h-7 rounded-lg bg-theme-muted border border-theme/40 items-center justify-center flex-shrink-0" style="display:none">
                     <span class="text-xs font-semibold text-theme">${(row.participant_name || '?')[0].toUpperCase()}</span>
                   </div>`
                : `<div class="w-7 h-7 rounded-lg bg-theme-muted border border-theme/40 flex items-center justify-center flex-shrink-0">
                     <span class="text-xs font-semibold text-theme">${(row.participant_name || '?')[0].toUpperCase()}</span>
                   </div>`}
              <div class="min-w-0">
                <div class="flex items-center gap-1.5">
                  <p class="text-dc-textBright text-[13px] font-semibold truncate max-w-[160px]">${esc(row.participant_name)}</p>
                  ${row.team_tag ? `<span class="text-xs px-1 py-0.5 rounded bg-theme-muted text-theme border border-theme/40 font-semibold leading-none">${esc(row.team_tag)}</span>` : ''}
                </div>
                <p class="text-dc-text text-xs tabular-nums truncate">${esc(row.registration_number || row.username || '')}</p>
              </div>
              ${row.is_guest_team ? '<span class="px-1.5 py-0.5 bg-theme-muted border border-dc-border text-theme text-xs font-medium rounded">Guest</span>' : ''}
            </div>
          </td>
          <td class="px-3 py-2.5" data-click="TOC.participants.openDetail" data-click-args="[${row.id}]">
            <span class="inline-flex items-center gap-1 px-2 py-0.5 border text-xs font-medium rounded-md ${sc.bg} ${sc.border} ${sc.text}">
              <i data-lucide="${sc.icon}" class="w-2.5 h-2.5"></i>
              ${esc(sc.label)}
            </span>
          </td>
          <td class="px-3 py-2.5" data-click="TOC.participants.openDetail" data-click-args="[${row.id}]">
            <span class="inline-flex px-2 py-0.5 border text-xs font-medium rounded-md ${pc.bg} ${pc.border} ${pc.text}">
              ${esc(row.payment_status)}
            </span>
          </td>
          <td class="px-3 py-2.5 text-center" data-checks-id="${row.id}">
            ${renderCheckIcon(row.id)}
          </td>
          <td class="px-3 py-2.5 text-center" data-click="event.stopPropagation">
            <button data-click="TOC.participants.toggleCheckin" data-click-args="[${row.id}]"
                    class="tc-icon-btn ${
                      row.checked_in
                        ? 'bg-dc-successBg border-dc-success/30'
                        : 'bg-dc-panel border-dc-border'
                    }">
              <span class="absolute top-0.5 w-3.5 h-3.5 rounded-full transition-all ${
                row.checked_in
                  ? 'left-[14px] bg-dc-success'
                  : 'left-0.5 bg-dc-panel'
              }"></span>
            </button>
          </td>
          <td class="px-3 py-2.5 text-center tabular-nums text-dc-textBright text-[13px]" data-click="TOC.participants.openDetail" data-click-args="[${row.id}]">
            ${row.seed != null ? row.seed : '<span class="text-dc-text">—</span>'}
          </td>
          <td class="px-3 py-2.5 tabular-nums text-dc-text text-xs" data-click="TOC.participants.openDetail" data-click-args="[${row.id}]">
            ${row.team_id
              ? (row.coordinator
                  ? `<div class="flex flex-col"><span class="text-theme text-xs not-italic">${esc(row.coordinator)}</span>${row.coordinator_game_id ? `<span class="text-dc-text text-xs tabular-nums">${esc(row.coordinator_game_id)}</span>` : ''}</div>`
                  : '<span class="text-dc-text">—</span>')
              : `${esc(row.game_id || '—')}${row.game_id_self_reported ? '<span class="block text-xs font-sans text-dc-text">Self-reported</span>' : ''}`}
          </td>
          <td class="px-3 py-2.5 text-right" data-click="event.stopPropagation">
            <div class="flex items-center justify-end gap-1 opacity-80 group-hover:opacity-100 transition-opacity">
              <button data-click="TOC.participants.openDetail" data-click-args="[${row.id}]"
                title="View participant" class="tc-icon-btn participant-view-button">
                <i data-lucide="eye" class="w-3 h-3 text-dc-text"></i>
              </button>
              ${isAwaitingVerification ? `
                <button data-click="TOC.participants.toggleQuickReview" data-click-args="[${row.id}]"
                  title="Quick Review" class="tc-icon-btn">
                  <i data-lucide="scan-eye" class="w-3 h-3 text-theme"></i>
                </button>` : ''}
              ${actionButton(row, 'approve', 'check', 'emerald-400', 'Approve')}
              ${actionButton(row, 'reject', 'x', 'red-400', 'Reject')}
              ${actionButton(row, 'dq', 'shield-off', 'amber-400', 'DQ')}
              ${actionButton(row, 'promote_waitlist', 'arrow-up-circle', 'violet-400', 'Promote')}
              ${actionButton(row, 'notify', 'megaphone', 'sky-400', 'Alert')}
              ${actionButton(row, 'hard_block', 'ban', 'rose-400', 'Block')}
              ${actionButton(row, 'unblock', 'shield-check', 'emerald-300', 'Unblock')}
              ${actionButton(row, 'verify', 'badge-check', 'sky-400', 'Verify Pay')}
            </div>
          </td>
        </tr>`;

      // Quick Review inline panel (collapses below the row)
      if (expandedQuickReview === row.id && isAwaitingVerification) {
        html += renderQuickReviewPanel(row);
      }

      return html;
    }).join('');
  }

  /* ── System Check Icon (per row) ────────────────────────────────── */

  function renderCheckIcon(regId) {
    const flags = systemChecks[String(regId)] || systemChecks[regId];
    if (!flags || flags.length === 0) {
      return `<span class="inline-flex items-center justify-center w-5 h-5 rounded-full bg-dc-successBg" title="All checks passed">
                <i data-lucide="check" class="w-3 h-3 text-dc-success"></i>
              </span>`;
    }
    const hasCritical = flags.some(f => f.severity === 'critical');
    const color = hasCritical ? 'red' : 'amber';
    const tooltip = flags.map(f => `${f.severity.toUpperCase()}: ${f.message}`).join('&#10;');
    return `<span class="inline-flex items-center justify-center w-5 h-5 rounded-full cursor-help bg-${color}-500/10"
                  title="${tooltip}">
              <i data-lucide="alert-triangle" class="w-3 h-3 text-${color}-400"></i>
            </span>`;
  }

  /* ── Quick Review Inline Panel ──────────────────────────────────── */

  function toggleQuickReview(id) {
    expandedQuickReview = (expandedQuickReview === id) ? null : id;
    if (currentData) {
      renderRows(currentData.results);
      if (typeof lucide !== 'undefined') lucide.createIcons();
    }
  }

  function renderQuickReviewPanel(row) {
    const qp = row.quick_payment;
    if (!qp) {
      return `<tr class="quick-review-row border-b border-theme/40 bg-theme-muted" data-qr-id="${row.id}">
        <td colspan="9" class="px-6 py-4">
          <p class="text-dc-text text-[13px]">No payment data found for this registration.</p>
        </td>
      </tr>`;
    }
    return `<tr class="quick-review-row border-b border-theme/40 bg-theme-muted" data-qr-id="${row.id}">
      <td colspan="9" class="px-4 py-3">
        <div class="flex items-start gap-6 max-w-3xl">
          <div class="flex-1 space-y-2 text-[13px]">
            <div class="flex items-center gap-2 mb-2">
              <i data-lucide="scan-eye" class="w-3.5 h-3.5 text-theme"></i>
              <span class="text-xs font-medium text-theme">Quick Review</span>
            </div>
            <div class="grid grid-cols-2 gap-x-6 gap-y-1.5">
              <div><span class="text-dc-text text-xs">Transaction ID</span><p class="text-dc-textBright tabular-nums text-[13px] font-semibold">${esc(qp.transaction_id || '—')}</p></div>
              <div><span class="text-dc-text text-xs">Sender Phone</span><p class="text-dc-textBright tabular-nums text-[13px] font-semibold">${esc(qp.payer_account_number || '—')}</p></div>
              <div><span class="text-dc-text text-xs">Amount</span><p class="text-dc-textBright tabular-nums text-[13px]">${qp.amount_bdt ? '৳' + esc(qp.amount_bdt) : '—'}</p></div>
              <div><span class="text-dc-text text-xs">Method</span><p class="text-dc-textBright text-[13px]">${esc(qp.method || '—')}</p></div>
            </div>
          </div>
          <div class="flex-shrink-0">
            ${qp.proof_url
              ? `<img src="${qp.proof_url}" alt="Payment proof"
                      data-click="window.open" data-click-args="['${qp.proof_url}', &quot;_blank&quot;]"
                      class="w-20 h-20 object-cover rounded-lg border border-dc-border cursor-zoom-in hover:opacity-80 hover:border-theme/40 transition-all" />`
              : `<div class="w-20 h-20 rounded-lg border border-dc-border bg-dc-panel flex items-center justify-center">
                   <i data-lucide="image-off" class="w-5 h-5 text-dc-text"></i>
                 </div>`}
          </div>
          <div class="flex flex-col gap-2 flex-shrink-0 pt-2">
            <button data-click="TOC.participants.rowAction" data-click-args="[&quot;verify&quot;, ${row.id}]" data-cap-require="approve_payments"
                    class="tc-btn">
              <i data-lucide="check-circle" class="w-3 h-3"></i> Verify
            </button>
            <button data-click="TOC.participants.rowAction" data-click-args="[&quot;reject&quot;, ${row.id}]" data-cap-require="manage_registrations"
                    class="tc-btn is-danger">
              <i data-lucide="x-circle" class="w-3 h-3"></i> Reject
            </button>
          </div>
        </div>
      </td>
    </tr>`;
  }

  function actionButton(row, action, icon, color, title) {
    const showApprove = ['pending', 'needs_review', 'submitted'].includes(row.status);
    const showReject = ['pending', 'needs_review', 'submitted', 'payment_submitted'].includes(row.status);
    const showDQ = row.status === 'confirmed' || row.status === 'auto_approved';
    const showPromote = row.status === 'waitlisted';
    const showNotify = ['waitlisted', 'pending', 'needs_review', 'submitted', 'payment_submitted', 'confirmed', 'auto_approved', 'rejected'].includes(row.status);
    const showHardBlock = !row.is_hard_blocked;
    const showUnblock = !!row.is_hard_blocked;
    const showVerify = row.payment_status === 'Pending';

    if (action === 'approve' && !showApprove) return '';
    if (action === 'reject' && !showReject) return '';
    if (action === 'dq' && !showDQ) return '';
    if (action === 'promote_waitlist' && !showPromote) return '';
    if (action === 'notify' && !showNotify) return '';
    if (action === 'hard_block' && !showHardBlock) return '';
    if (action === 'unblock' && !showUnblock) return '';
    if (action === 'verify' && !showVerify) return '';

    // Map actions to capabilities for RBAC gating
    var capMap = {
      approve: 'manage_registrations',
      reject: 'manage_registrations',
      dq: 'manage_registrations',
      promote_waitlist: 'manage_registrations',
      notify: 'manage_registrations',
      hard_block: 'manage_registrations',
      unblock: 'manage_registrations',
      verify: 'approve_payments',
    };
    var capAttr = capMap[action] ? ' data-cap-require="' + capMap[action] + '"' : '';

    return `<button data-click="TOC.participants.rowAction" data-click-args='["${action}", ${row.id}]'
              title="${title}"${capAttr}
              class="tc-icon-btn border-${color}/20 bg-${color}/5 hover:bg-${color}/15">
              <i data-lucide="${icon}" class="w-3 h-3 text-${color}"></i>
            </button>`;
  }

  /* ── Pagination ─────────────────────────────────────────────────── */

  function renderPagination(data) {
    const info = $('#pagination-info');
    const controls = $('#pagination-controls');
    if (!info || !controls) return;

    const start = (data.page - 1) * data.page_size + 1;
    const end = Math.min(data.page * data.page_size, data.total);
    info.textContent = data.total > 0
      ? `${start}–${end} of ${data.total}`
      : 'No results';

    if (data.pages <= 1) {
      controls.innerHTML = '';
      return;
    }

    let html = '';
    // Prev
    html += `<button ${data.page <= 1 ? 'disabled' : ''} data-click="TOC.participants.goPage" data-click-args="[${data.page - 1}]"
              class="tc-icon-btn">
              <i data-lucide="chevron-left" class="w-3 h-3"></i></button>`;

    // Page numbers (show up to 7: first ... middle ... last)
    const pages = buildPageNumbers(data.page, data.pages);
    for (const p of pages) {
      if (p === '...') {
        html += `<span class="px-1 text-dc-text text-xs">…</span>`;
      } else {
        const active = p === data.page;
        html += `<button data-click="TOC.participants.goPage" data-click-args="[${p}]"
                  class="tc-icon-btn ${active
                      ? 'border-theme/40 bg-theme-muted text-theme'
                      : 'border-dc-border text-dc-text hover:text-dc-textBright hover:border-dc-border'
                    }">${p}</button>`;
      }
    }

    // Next
    html += `<button ${data.page >= data.pages ? 'disabled' : ''} data-click="TOC.participants.goPage" data-click-args="[${data.page + 1}]"
              class="tc-icon-btn">
              <i data-lucide="chevron-right" class="w-3 h-3"></i></button>`;

    controls.innerHTML = html;
  }

  function buildPageNumbers(current, total) {
    if (total <= 7) return Array.from({ length: total }, (_, i) => i + 1);
    const pages = [];
    pages.push(1);
    if (current > 3) pages.push('...');
    for (let i = Math.max(2, current - 1); i <= Math.min(total - 1, current + 1); i++) {
      pages.push(i);
    }
    if (current < total - 2) pages.push('...');
    pages.push(total);
    return pages;
  }

  /* ── Selection & Bulk ───────────────────────────────────────────── */

  function toggleSelect(id, checked) {
    if (checked) selectedIds.add(id);
    else selectedIds.delete(id);
    updateBulkBar();
  }

  function toggleSelectAll(checkbox) {
    const rows = $$('.row-select');
    if (checkbox.checked) {
      rows.forEach(r => { r.checked = true; selectedIds.add(parseInt(r.value)); });
    } else {
      rows.forEach(r => { r.checked = false; });
      selectedIds.clear();
    }
    updateBulkBar();
  }

  function updateBulkBar() {
    const bar = $('#bulk-action-bar');
    const count = $('#bulk-count');
    if (!bar) return;

    if (selectedIds.size > 0) {
      bar.classList.remove('hidden');
      bar.classList.add('flex');
      if (count) count.textContent = `${selectedIds.size} selected`;
    } else {
      bar.classList.add('hidden');
      bar.classList.remove('flex');
    }
  }

  async function bulkAction(action) {
    if (selectedIds.size === 0) return;
    const ids = [...selectedIds];

    let reason = '';
    if (action === 'reject' || action === 'disqualify') {
      reason = await promptReason(`Reason for bulk ${action}?`, action === 'reject');
      if (reason === null) return; // cancelled
    }

    try {
        const result = await TOC.fetch(`${TOC.config.apiBase}/participants/bulk-action/`, {
        method: 'POST',
        body: JSON.stringify({ action, ids, reason }),
      });
        TOC.toast(`Done: ${result.processed}/${result.total_requested} participants updated.`, 'success');
      if (result.errors && result.errors.length > 0) {
          TOC.toast(`Completed with ${result.errors.length} issue(s).`, 'warning');
        console.warn('[TOC.participants] Bulk errors:', result.errors);
      }
      selectedIds.clear();
      load();
    } catch (err) {
          TOC.toast((err && err.message) ? err.message : 'Could not complete the bulk action. Please try again.', 'error');
    }
  }

  /* ── Inline Row Actions — Optimistic UI ───────────────────────── */

  async function rowAction(action, id) {
    const drawerRevision = TOC.drawer.el()?.contains(document.activeElement) ? TOC.drawer.revision : null;
    let endpoint = '';
    let body = {};

    switch (action) {
      case 'approve':
        endpoint = `${TOC.config.apiBase}/participants/${id}/approve/`;
        break;
      case 'reject': {
        const reason = await promptReason('Rejection reason:', true);
        if (reason === null) return;
        endpoint = `${TOC.config.apiBase}/participants/${id}/reject/`;
        body = { reason };
        break;
      }
      case 'dq': {
        const reason = await promptReason('Disqualification reason (required):', false);
        if (reason === null) return;
        if (!reason.trim()) {
          TOC.toast('A reason is required for disqualification.', 'warning');
          return;
        }
        const autoRefund = canReviewPayments() && window.confirm('Refund this participant payment now?');
        endpoint = `${TOC.config.apiBase}/participants/${id}/disqualify/`;
        body = { reason, auto_refund: autoRefund };
        break;
      }
      case 'verify':
        endpoint = `${TOC.config.apiBase}/participants/${id}/verify-payment/`;
        break;
      case 'promote_waitlist':
        endpoint = `${TOC.config.apiBase}/participants/${id}/promote-waitlist/`;
        break;
      case 'notify': {
        const message = await promptReason('Participant alert/message:', false);
        if (message === null) return;
        if (!message.trim()) {
          TOC.toast('Message is required.', 'warning');
          return;
        }
        endpoint = `${TOC.config.apiBase}/participants/${id}/notify/`;
        body = { subject: 'TOC Alert', message: message.trim() };
        break;
      }
      case 'hard_block': {
        const reason = await promptReason('Permanent block reason (required):', false);
        if (reason === null) return;
        if (!reason.trim()) {
          TOC.toast('A block reason is required.', 'warning');
          return;
        }
        const autoRefund = canReviewPayments() && window.confirm('Refund this participant payment now?');
        endpoint = `${TOC.config.apiBase}/participants/${id}/hard-block/`;
        body = { reason: reason.trim(), auto_refund: autoRefund };
        break;
      }
      case 'unblock': {
        const note = await promptReason('Unblock note (optional):', true);
        if (note === null) return;
        endpoint = `${TOC.config.apiBase}/participants/${id}/unblock/`;
        body = { reason: (note || '').trim() };
        break;
      }
      default:
        return;
    }

    // Optimistic: dim the row during API call
    const tr = document.querySelector(`tr[data-reg-id="${id}"]`);
    if (tr) tr.style.opacity = '0.5';

    try {
      const result = await TOC.fetch(endpoint, {
        method: 'POST',
        body: JSON.stringify(body),
      });
      const isSuccess = (typeof result.ok === 'boolean') ? result.ok : !result.error;
      if (isSuccess) {
        if (drawerRevision !== null && TOC.drawer.revision === drawerRevision) TOC.drawer.close();
        TOC.toast(result.message || 'Done: action completed successfully.', 'success');
        // Optimistic DOM update — splice the new row data in
        if (result.participant && currentData) {
          const idx = currentData.results.findIndex(r => r.id === id);
          if (idx !== -1) {
            currentData.results[idx] = result.participant;
            if (expandedQuickReview === id) expandedQuickReview = null;
            renderRows(currentData.results);
            if (typeof lucide !== 'undefined') lucide.createIcons();
          } else {
            load();
          }
        } else {
          load();
        }
      } else {
        if (tr) tr.style.opacity = '1';
        TOC.toast(result.error || 'Could not complete this action. Please try again.', 'error');
      }
    } catch (err) {
      if (tr) tr.style.opacity = '1';
      const msg = (err && err.message) ? err.message : 'Could not complete the action. Please try again.';
      TOC.toast(msg, 'error');
    }
  }

  /* ── Destructive Action Confirmation Modal ──────────────────────── */

  /**
   * Custom confirmation modal — replaces native prompt() / confirm().
   * Returns entered reason string, or null if cancelled.
   * @param {string} question - label above the textarea
   * @param {boolean} optional - if true, empty reason is accepted
   */
  function promptReason(question, optional) {
    return new Promise(resolve => {
      const dialog = document.createElement('dialog');
      const notification = question.startsWith('Participant alert');
      const previous = document.activeElement;
      dialog.className = 'toc-reason-dialog';
      dialog.setAttribute('aria-labelledby', 'toc-reason-title');
      dialog.innerHTML = `
        <form method="dialog">
          <h2 id="toc-reason-title">${notification ? 'Send a message' : 'Confirm participant action'}</h2>
          <label for="confirm-reason-input">${esc(question)} ${optional ? '(optional)' : ''}</label>
          <textarea id="confirm-reason-input" rows="3" ${optional ? '' : 'required'} autofocus></textarea>
          <div class="toc-reason-actions">
            <button type="button" class="toc-workspace-button" data-dismiss>Cancel</button>
            <button value="confirm" class="toc-workspace-button ${notification ? 'toc-workspace-primary' : 'toc-reason-danger'}">${notification ? 'Send message' : 'Confirm'}</button>
          </div>
        </form>`;
      document.body.append(dialog);
      const input = dialog.querySelector('textarea');
      dialog.querySelector('[data-dismiss]').addEventListener('click', () => dialog.close());
      dialog.addEventListener('close', () => {
        const value = dialog.returnValue === 'confirm' ? input.value : null;
        dialog.remove();
        if (previous?.getClientRects().length) previous.focus();
        else TOC.drawer.el()?.querySelector('[role="dialog"]')?.focus();
        resolve(value);
      }, { once: true });
      dialog.showModal();
    });
  }

  /* ── Check-in Toggle (Optimistic) ─────────────────────────────── */

  async function toggleCheckin(id) {
    // Optimistic: flip the toggle immediately in the UI
    if (currentData) {
      const idx = currentData.results.findIndex(r => r.id === id);
      if (idx !== -1) {
        currentData.results[idx] = { ...currentData.results[idx], checked_in: !currentData.results[idx].checked_in };
        renderRows(currentData.results);
        if (typeof lucide !== 'undefined') lucide.createIcons();
      }
    }

    try {
      const result = await TOC.fetch(`${TOC.config.apiBase}/participants/${id}/toggle-checkin/`, {
        method: 'POST',
        body: JSON.stringify({}),
      });
      if (result.ok) {
        const state = result.participant?.checked_in ? 'checked in' : 'checked out';
        TOC.toast(`Done: participant ${state}.`, 'success');
        // Merge server truth back into state
        if (result.participant && currentData) {
          const idx = currentData.results.findIndex(r => r.id === id);
          if (idx !== -1) {
            currentData.results[idx] = result.participant;
            renderRows(currentData.results);
            if (typeof lucide !== 'undefined') lucide.createIcons();
          }
        }
      } else {
        TOC.toast(result.error || 'Could not complete the check-in toggle.', 'error');
        load(); // revert on failure
      }
    } catch (err) {
        TOC.toast((err && err.message) ? err.message : 'Could not complete the check-in action.', 'error');
      load(); // revert on failure
    }
  }

  /* ── Participant Detail Drawer — Card-based Layout ────────────── */

  async function openDetail(id) {
    const revision = TOC.drawer.open('Loading participant...', '<div role="status" aria-label="Loading participant" class="flex items-center justify-center h-40"><div class="w-5 h-5 border-2 border-theme/40 border-t-transparent rounded-full animate-spin"></div></div>');

    try {
      const d = await TOC.fetch(`${TOC.config.apiBase}/participants/${id}/`);
      if (TOC.drawer.revision !== revision) return;
      const sc = STATUS_CONFIG[d.status] || STATUS_CONFIG.draft;
      const ti = d.team_info || {};
      const gm = d.game_meta || {};
      const gameIdLabel = gm.game_id_label || 'Game ID';

      // Team avatar — with onerror fallback for broken/missing logos
      const initials = (d.participant_name || '?')[0].toUpperCase();
      const avatarFallback = `<div class="w-10 h-10 rounded-xl bg-theme-muted border border-theme/40 flex items-center justify-center flex-shrink-0">
            <span class="text-base font-semibold text-theme">${initials}</span>
          </div>`;
      const avatarSrc = ti.logo_url || d.profile_avatar_url || '';
      const avatarHtml = avatarSrc
        ? `<img src="${esc(avatarSrc)}" alt="" class="w-10 h-10 rounded-xl object-cover border border-dc-border"
               data-fallback="hide-show-next">
           <div class="w-10 h-10 rounded-xl bg-theme-muted border border-theme/40 items-center justify-center flex-shrink-0" style="display:none">
            <span class="text-base font-semibold text-theme">${initials}</span>
           </div>`
        : avatarFallback;

      // ━━ Card 1: Identity ━━
      const identityCard = `
        <div class="toc-participant-details-section">
          <div class="toc-participant-details-heading">
            <h3>${d.team_id ? 'Team' : 'Player'} Identity</h3>
          </div>
          <div class="toc-participant-details-body space-y-2.5">
            <div class="flex items-center gap-3 mb-3">
              ${avatarHtml}
              <div class="min-w-0">
                <div class="flex items-center gap-2">
                  ${d.team_slug ? `<a href="/teams/${esc(d.team_slug)}/" target="_blank" class="text-dc-textBright font-semibold text-sm hover:text-theme transition-colors">${esc(d.participant_name)}</a>` : `<strong class="text-sm">${esc(d.participant_name)}</strong>`}
                  ${ti.tag ? `<span class="text-xs px-1.5 py-0.5 rounded bg-dc-surface border border-dc-border text-dc-text tabular-nums">[${esc(ti.tag)}]</span>` : ''}
                </div>
                <p class="toc-participant-muted text-xs tabular-nums">${esc(d.registration_number || '')}</p>
              </div>
            </div>
            ${d.username ? `<div class="flex justify-between"><span class="toc-participant-muted">Username</span><span class="text-dc-textBright">@${esc(d.username)}</span></div>` : ''}
            <div class="flex justify-between"><span class="toc-participant-muted">Status</span>
              <span class="inline-flex items-center gap-1 px-2 py-0.5 toc-participant-status" data-tone="${sc.icon === 'check-circle' ? 'success' : sc.icon === 'x-circle' ? 'danger' : 'neutral'}">
                <i data-lucide="${sc.icon}" class="w-2.5 h-2.5"></i> ${esc(sc.label)}
              </span>
            </div>
            <div class="flex justify-between"><span class="toc-participant-muted">Check-In</span>
              <span class="${d.checked_in ? 'toc-participant-success font-semibold' : 'toc-participant-muted'}">${d.checked_in ? '✓ Checked In' : 'Not checked in'}</span>
            </div>
            ${d.seed != null ? `<div class="flex justify-between"><span class="toc-participant-muted">Seed</span><span class="text-dc-textBright tabular-nums font-semibold">#${d.seed}</span></div>` : ''}
            ${d.slot_number != null ? `<div class="flex justify-between"><span class="toc-participant-muted">Slot</span><span class="text-dc-textBright tabular-nums">${d.slot_number}</span></div>` : ''}
            ${d.waitlist_position != null ? `<div class="flex justify-between"><span class="toc-participant-muted">Waitlist</span><span class="text-dc-textBright tabular-nums">#${d.waitlist_position}</span></div>` : ''}
            ${d.is_guest_team ? '<div class="flex justify-between"><span class="toc-participant-muted">Guest Team</span><span class="text-theme font-semibold">Yes</span></div>' : ''}
            <div class="flex justify-between"><span class="toc-participant-muted">Registered</span><span class="text-dc-textBright tabular-nums text-xs">${formatDate(d.registered_at)}</span></div>
          </div>
        </div>`;

      // ━━ Card 1b: Coordinator / IGL ━━
      let coordinatorCard = '';
      const coord = d.coordinator;
      if (coord && coord.display_name) {
        coordinatorCard = `
          <div class="toc-participant-details-section">
            <div class="toc-participant-details-heading flex items-center gap-2">
              <i data-lucide="crown" class="w-3 h-3 text-dc-warning"></i>
              <h3>IGL / Coordinator</h3>
            </div>
            <div class="toc-participant-details-body space-y-2">
              <div class="flex justify-between">
                <span class="toc-participant-muted">Name</span>
                ${coord.profile_slug
                  ? `<a href="/u/${esc(coord.profile_slug)}/" target="_blank" class="text-theme hover:underline font-medium">${esc(coord.display_name)}</a>`
                  : `<span class="text-dc-textBright font-medium">${esc(coord.display_name)}</span>`}
              </div>
              <div class="flex justify-between"><span class="toc-participant-muted">Role</span><span class="text-dc-warning text-xs font-semibold">${esc(coord.role || 'IGL')}</span></div>
              ${coord.game_id ? `<div class="flex justify-between"><span class="toc-participant-muted">${esc(gameIdLabel)}</span><span class="toc-participant-success tabular-nums text-xs">${esc(coord.game_id)}</span></div>` : ''}
            </div>
          </div>`;
      }

      // ━━ Card 1c: Communication Channels ━━
      let commCard = '';
      const channels = d.communication_channels || [];
      if (channels.length > 0) {
        const iconMap = { discord: 'message-circle', whatsapp: 'phone', phone: 'phone', messenger: 'message-square', email: 'mail', telegram: 'send' };
        commCard = `
          <div class="toc-participant-details-section">
            <div class="toc-participant-details-heading">
              <h3>Communication</h3>
            </div>
            <div class="toc-participant-details-body space-y-2">
              ${channels.map(ch => {
                const icon = iconMap[(ch.key || '').toLowerCase()] || 'globe';
                const val = ch.value || '—';
                return `<div class="flex items-center justify-between">
                  <span class="flex items-center gap-1.5 toc-participant-muted"><i data-lucide="${icon}" class="w-3 h-3"></i>${esc(ch.label)}</span>
                  <span class="text-dc-textBright tabular-nums text-xs">${esc(val)}</span>
                </div>`;
              }).join('')}
            </div>
          </div>`;
      }

      // ━━ Card 2: Automated Checks ━━
      const regFlags = systemChecks[String(d.id)] || systemChecks[d.id] || [];
      const checksCard = `
        <div class="toc-participant-details-section">
          <div class="toc-participant-details-heading">
            <h3>Automated Checks</h3>
          </div>
          <div class="toc-participant-details-body">
            ${regFlags.length === 0
              ? `<div class="flex items-center gap-2 toc-participant-success">
                   <i data-lucide="check-circle" class="w-4 h-4"></i>
                   <span class="font-semibold">All system checks passed</span>
                 </div>`
              : `<div class="space-y-2">${regFlags.map(f => {
                  const c = f.severity === 'critical' ? 'red' : f.severity === 'warning' ? 'amber' : 'sky';
                  return `<div class="flex items-start gap-2 p-2 rounded-lg border bg-${c}-500/5 border-${c}-500/10">
                    <i data-lucide="${f.severity === 'info' ? 'info' : 'alert-triangle'}" class="w-3.5 h-3.5 flex-shrink-0 mt-0.5 text-${c}-400"></i>
                    <div>
                      <span class="text-xs font-medium text-${c}-400">${esc(f.severity)}</span>
                      <p class="text-dc-textBright text-[13px] mt-0.5">${esc(f.message)}</p>
                      ${f.details ? `<p class="toc-participant-muted text-xs mt-0.5">${esc(f.details)}</p>` : ''}
                    </div>
                  </div>`;
                }).join('')}</div>`
            }
          </div>
        </div>`;

      // ━━ Card 3: Payment Details ━━
      let paymentCard = '';
      if (d.payment) {
        const ppc = PAYMENT_CONFIG[d.payment.status_display] || PAYMENT_CONFIG.None;
        paymentCard = `
          <div class="toc-participant-details-section">
            <div class="toc-participant-details-heading">
              <h3>Payment Details</h3>
            </div>
            <div class="toc-participant-details-body space-y-2">
              <div class="flex justify-between"><span class="toc-participant-muted">Status</span><span class="font-semibold ${ppc.text}">${esc(d.payment.status_display)}</span></div>
              ${d.payment.method ? `<div class="flex justify-between"><span class="toc-participant-muted">Method</span><span class="text-dc-textBright">${esc(d.payment.method)}</span></div>` : ''}
              ${d.payment.amount_bdt ? `<div class="flex justify-between"><span class="toc-participant-muted">Amount</span><span class="text-dc-textBright tabular-nums font-semibold">৳${esc(d.payment.amount_bdt)}</span></div>` : ''}
              ${d.payment.transaction_id ? `<div class="flex justify-between"><span class="toc-participant-muted">Transaction ID</span><span class="text-dc-textBright tabular-nums text-xs">${esc(d.payment.transaction_id)}</span></div>` : ''}
              ${d.payment.payer_account_number ? `<div class="flex justify-between"><span class="toc-participant-muted">Sender Phone</span><span class="text-dc-textBright tabular-nums text-xs">${esc(d.payment.payer_account_number)}</span></div>` : ''}
              ${d.payment.reference_number ? `<div class="flex justify-between"><span class="toc-participant-muted">Reference</span><span class="text-dc-textBright tabular-nums text-xs">${esc(d.payment.reference_number)}</span></div>` : ''}
              ${d.payment.verified_by ? `<div class="flex justify-between"><span class="toc-participant-muted">Verified By</span><span class="text-dc-textBright">${esc(d.payment.verified_by)}</span></div>` : ''}
              ${d.payment.reject_reason ? `<div class="flex justify-between"><span class="toc-participant-muted">Reject Reason</span><span class="toc-participant-danger">${esc(d.payment.reject_reason)}</span></div>` : ''}
              ${d.payment.proof_image ? `
                <div class="mt-2 pt-2 border-t border-dc-border">
                  <p class="text-xs toc-participant-muted mb-2">Payment Proof</p>
                  <img src="${d.payment.proof_image}" alt="Payment proof"
                       data-click="window.open" data-click-args="['${d.payment.proof_image}', &quot;_blank&quot;]"
                       class="w-full max-h-48 object-contain rounded-lg border border-dc-border cursor-zoom-in hover:opacity-80 transition-opacity" />
                </div>` : ''}
            </div>
          </div>`;
      }

      // ━━ Card 4: Registration Answers ━━
      let regAnswersCard = '';
      // Game details are stored as one object; show each as its own row.
      const identityLabels = { user_id: 'User ID', username: 'In-game username', team_name: 'Dream Team name', konami_id: 'KONAMI ID', messenger_name: 'Messenger name' };
      const regData = { ...(d.registration_data || {}), ...((d.registration_data || {}).identity || {}) };
      const regDataFiltered = Object.entries(regData).filter(([k, v]) => !['communication_channels', 'identity'].includes(k) && v !== '');
      if (regDataFiltered.length > 0) {
        regAnswersCard = `
          <div class="toc-participant-details-section">
            <div class="toc-participant-details-heading">
              <h3>Registration Answers</h3>
            </div>
            <div class="toc-participant-details-body space-y-2">
              ${regDataFiltered.map(([k, v]) => `
                <div class="flex justify-between gap-3">
                  <span class="toc-participant-muted shrink-0">${esc(identityLabels[k] || k.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase()))}</span>
                  <span class="text-dc-textBright text-right tabular-nums text-xs break-all">${esc(typeof v === 'object' ? JSON.stringify(v) : String(v))}</span>
                </div>
              `).join('')}
            </div>
          </div>`;
      }

      // ━━ Card 5: Roster with Game IDs ━━
      let lineupCard = '';
      if (d.lineup_snapshot && d.lineup_snapshot.length > 0) {
        const roleIcon = (p) => {
          if (p.role === 'OWNER' || p.is_igl || p.is_tournament_captain) return `<span class="inline-flex items-center gap-0.5 text-xs px-1.5 py-0.5 rounded font-semibold bg-dc-warningBg text-dc-warning"><i data-lucide="crown" class="w-2.5 h-2.5"></i>IGL</span>`;
          if (p.roster_slot === 'SUBSTITUTE') return `<span class="text-xs px-1.5 py-0.5 rounded bg-dc-panel text-dc-text">SUB</span>`;
          return `<span class="text-xs px-1.5 py-0.5 rounded bg-dc-panel text-dc-text border border-dc-border">START</span>`;
        };
        lineupCard = `
          <div class="toc-participant-details-section">
            <div class="toc-participant-details-heading">
              <h3>Roster (${d.lineup_snapshot.length})</h3>
            </div>
            <table class="w-full text-xs">
              <thead><tr class="border-b border-dc-border toc-participant-muted">
                <th class="text-left px-4 py-1.5">Player</th>
                <th class="text-left px-2 py-1.5">Role</th>
                <th class="text-left px-2 py-1.5">${esc(gameIdLabel)}</th>
              </tr></thead>
              <tbody class="divide-y divide-dc-border">
                ${d.lineup_snapshot.map(p => {
                  const name = p.display_name || p.username || 'Unknown';
                  const profileLink = p.profile_slug ? `<a href="/u/${esc(p.profile_slug)}/" target="_blank" class="text-dc-textBright hover:text-theme transition-colors">${esc(name)}</a>` : `<span class="text-dc-textBright">${esc(name)}</span>`;
                  const gid = p.game_id ? `<span class="tabular-nums toc-participant-success">${esc(p.game_id)}</span>` : `<span class="toc-participant-muted">—</span>`;
                  return `<tr class="hover:bg-dc-panel">
                    <td class="px-4 py-1.5">${profileLink}</td>
                    <td class="px-2 py-1.5">${roleIcon(p)}</td>
                    <td class="px-2 py-1.5">${gid}</td>
                  </tr>`;
                }).join('')}
              </tbody>
            </table>
          </div>`;
      }

      // ━━ Team links ━━
      let teamLinksCard = '';
      if (ti.discord_invite_url || ti.twitter_url || ti.website_url) {
        teamLinksCard = `
          <div class="toc-participant-details-section">
            <div class="toc-participant-details-heading">
              <h3>Team Links</h3>
            </div>
            <div class="p-4 flex flex-wrap gap-2">
              ${ti.discord_invite_url ? `<a href="${esc(ti.discord_invite_url)}" target="_blank" class="tc-btn"><i data-lucide="message-circle" class="w-3 h-3"></i>Discord</a>` : ''}
              ${ti.twitter_url ? `<a href="${esc(ti.twitter_url)}" target="_blank" class="tc-btn"><i data-lucide="twitter" class="w-3 h-3"></i>Twitter</a>` : ''}
              ${ti.website_url ? `<a href="${esc(ti.website_url)}" target="_blank" class="tc-btn"><i data-lucide="globe" class="w-3 h-3"></i>Website</a>` : ''}
            </div>
          </div>`;
      }

      // ━━ Timestamps ━━
      const timestampsHtml = `
        <div class="pt-3 border-t border-dc-border text-xs toc-participant-muted space-y-1">
          <p>Created: ${formatDate(d.created_at)}</p>
          <p>Updated: ${formatDate(d.updated_at)}</p>
        </div>`;

      const html = `<div class="space-y-3">${identityCard}${coordinatorCard}${commCard}${checksCard}${paymentCard}${regAnswersCard}${lineupCard}${teamLinksCard}${timestampsHtml}</div>`;

      // ━━ Footer: contextual actions with safety friction ━━
      let footerActions = [];
      if (['pending', 'needs_review', 'submitted', 'payment_submitted'].includes(d.status)) {
        footerActions.push(`
          <button data-click="TOC.participants.rowAction" data-click-args="[&quot;approve&quot;, ${d.id}]"
                  class="toc-workspace-button toc-participant-action toc-participant-action--primary">
            <i data-lucide="check-circle" class="w-3.5 h-3.5"></i> Approve
          </button>`);
        footerActions.push(`
          <button data-click="TOC.participants.rowAction" data-click-args="[&quot;reject&quot;, ${d.id}]"
                  class="toc-workspace-button toc-participant-action toc-participant-action--destructive">
            <i data-lucide="x-circle" class="w-3.5 h-3.5"></i> Reject
          </button>`);
      }
      if (d.status === 'confirmed' || d.status === 'auto_approved') {
        footerActions.push(`
          <button data-click="TOC.participants.rowAction" data-click-args="[&quot;dq&quot;, ${d.id}]"
                  class="toc-workspace-button toc-participant-action toc-participant-action--destructive">
            <i data-lucide="shield-off" class="w-3.5 h-3.5"></i> Disqualify
          </button>`);
      }
      if (d.status === 'waitlisted') {
        footerActions.push(`
          <button data-click="TOC.participants.rowAction" data-click-args="[&quot;promote_waitlist&quot;, ${d.id}]"
                  class="toc-workspace-button toc-participant-action toc-participant-action--secondary">
            <i data-lucide="arrow-up-circle" class="w-3.5 h-3.5"></i> Promote Waitlist
          </button>`);
      }
      footerActions.push(`
        <button data-click="TOC.participants.rowAction" data-click-args="[&quot;notify&quot;, ${d.id}]"
                class="toc-workspace-button toc-participant-action toc-participant-action--secondary">
          <i data-lucide="megaphone" class="w-3.5 h-3.5"></i> Send message
        </button>`);
      if (d.is_hard_blocked) {
        footerActions.push(`
          <button data-click="TOC.participants.rowAction" data-click-args="[&quot;unblock&quot;, ${d.id}]"
                  class="toc-workspace-button toc-participant-action toc-participant-action--primary">
            <i data-lucide="shield-check" class="w-3.5 h-3.5"></i> Remove Block
          </button>`);
      } else {
        footerActions.push(`
          <button data-click="TOC.participants.rowAction" data-click-args="[&quot;hard_block&quot;, ${d.id}]"
                  class="toc-workspace-button toc-participant-action toc-participant-action--destructive">
            <i data-lucide="ban" class="w-3.5 h-3.5"></i> Block participant
          </button>`);
      }
      if (canReviewPayments() && d.payment && d.payment.status_display === 'Pending') {
        footerActions.push(`
          <button data-click="TOC.participants.rowAction" data-click-args="[&quot;verify&quot;, ${d.id}]"
                  class="toc-workspace-button toc-participant-action toc-participant-action--secondary">
            <i data-lucide="badge-check" class="w-3.5 h-3.5"></i> Verify Payment
          </button>`);
      }

      // Send message to team IGL
      if (d.team_id && coord && coord.display_name) {
        footerActions.push(`
          <button data-click="TOC.notifications.teamMessage" data-click-args="[${d.team_id}]"
                  class="toc-workspace-button toc-participant-action toc-participant-action--secondary">
            <i data-lucide="send" class="w-3.5 h-3.5"></i> Message Team
          </button>`);
      }

      const footerHtml = footerActions.length > 0
        ? `<div class="flex gap-2 flex-wrap">${footerActions.join('')}</div>`
        : '';

      TOC.drawer.open(d.participant_name, html, footerHtml);
      if (typeof lucide !== 'undefined') lucide.createIcons();
    } catch (err) {
      if (TOC.drawer.revision !== revision) return;
      TOC.drawer.open('Participant details', `<p class="toc-participant-danger text-sm p-4">Failed to load participant details.</p>`);
    }
  }

  /* ── S2-F9: CSV Export ──────────────────────────────────────────── */

  function exportCSV() {
    const url = `${TOC.config.apiBase}/participants/export/`;
    window.open(url, '_blank');
  }

  /* ── Sorting ────────────────────────────────────────────────────── */

  function handleSort(e) {
    const btn = e.target.closest('.sort-header');
    if (!btn) return;
    const field = btn.dataset.sort;
    if (!field) return;

    if (currentOrdering === field) {
      currentOrdering = `-${field}`;
    } else if (currentOrdering === `-${field}`) {
      currentOrdering = field;
    } else {
      currentOrdering = field;
    }
    currentPage = 1;
    load();
  }

  /* ── Filter Bindings ────────────────────────────────────────────── */

  function bindFilters() {
    const filters = ['#filter-status', '#filter-payment', '#filter-checkin'];
    filters.forEach(sel => {
      const el = $(sel);
      if (el) {
        el.addEventListener('change', () => {
          currentPage = 1;
          load();
        });
      }
    });

    const searchInput = $('#filter-search');
    if (searchInput) {
      searchInput.addEventListener('input', () => {
        clearTimeout(debounceTimer);
        debounceTimer = setTimeout(() => {
          currentPage = 1;
          load();
        }, 350);
      });
    }

    // Sort headers
    const thead = $('table.data-grid thead');
    if (thead) {
      thead.addEventListener('click', handleSort);
    }

    initVerificationToggle();
  }

  /* ── Navigation ─────────────────────────────────────────────────── */

  function goPage(p) {
    currentPage = p;
    load();
    // Scroll to top of grid
    const grid = $('[data-tab-content="participants"]');
    if (grid) grid.scrollTo({ top: 0, behavior: 'smooth' });
  }

  /* ── Badge Update ───────────────────────────────────────────────── */

  function updateBadge(total) {
    if (typeof TOC.badge === 'function') {
      TOC.badge('participants', total || 0);
    }
  }

  /* ── Helpers ────────────────────────────────────────────────────── */

  function esc(str) {
    if (!str) return '';
    const d = document.createElement('div');
    d.textContent = String(str);
    return d.innerHTML;
  }

  function formatDate(isoStr) {
    if (!isoStr) return '—';
    try {
      const d = new Date(isoStr);
      return d.toLocaleDateString('en-US', {
        month: 'short', day: 'numeric', year: 'numeric',
        hour: '2-digit', minute: '2-digit',
      });
    } catch {
      return isoStr;
    }
  }

  /* ── Init ───────────────────────────────────────────────────────── */

  function init() {
    load();
    loadSystemChecks(); // background — non-blocking
  }

  // Bind to TOC tab system — load when participants tab is shown
  document.addEventListener('toc:tab-changed', function (e) {
    if (e.detail?.tab === 'participants') init();
  });

  // First-time load if we land directly on participants tab
  if (window.location.hash === '#participants') {
    setTimeout(init, 100);
  }

  // Bind filters after DOM ready
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', bindFilters);
  } else {
    bindFilters();
  }

  /* ── Public API ─────────────────────────────────────────────────── */
  window.TOC = window.TOC || {};
  window.TOC.participants = {
    load,
    refresh: load,
    init,
    goPage,
    toggleSelect,
    toggleSelectAll,
    bulkAction,
    rowAction,
    toggleCheckin,
    openDetail,
    exportCSV,
    toggleQuickReview,
    loadSystemChecks,
  };

})();
