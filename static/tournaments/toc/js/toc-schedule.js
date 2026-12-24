/**
 * TOC Schedule Module — Sprint 27 (Complete Rewrite)
 *
 * World-class schedule manager with:
 *  - 3 view modes: Timeline (Gantt), List (Table), Calendar (Day Grid)
 *  - Conflict detection with visual indicators
 *  - Inline reschedule per match
 *  - Advanced filters (group, round, state, date)
 *  - Smart stats (estimated completion, matches/day, conflicts)
 *  - Auto-schedule with smart defaults
 *  - Bulk shift & break insertion
 *  - Timezone-aware display
 *  - Keyboard shortcuts (Ctrl+1/2/3 for views)
 *
 * Inspired by: Toornament, start.gg, FACEIT scheduling UX
 */
;(function () {
  'use strict';

  const API = window.TOC?.api;
  const slug = window.TOC?.slug;
  if (!API || !slug) return;

  const $ = (sel, ctx) => (ctx || document).querySelector(sel);
  const $$ = (sel, ctx) => [...((ctx || document).querySelectorAll(sel))];

  /* ═══════════════════════════════════════════════════════════════
   *  Constants & State
   * ═══════════════════════════════════════════════════════════════ */

  const MATCH_STATES = {
    scheduled:      { label: 'Scheduled',    icon: 'clock',          color: 'bg-dc-info/20 text-dc-info border-dc-info/30',         dot: 'bg-dc-info' },
    check_in:       { label: 'Check-in',     icon: 'user-check',     color: 'bg-dc-warning/20 text-dc-warning border-dc-warning/30', dot: 'bg-dc-warning' },
    ready:          { label: 'Ready',        icon: 'check-circle-2', color: 'bg-dc-success/20 text-dc-success border-dc-success/30', dot: 'bg-dc-success' },
    live:           { label: 'Live',         icon: 'play-circle',    color: 'bg-dc-success/20 text-dc-success border-dc-success/30', dot: 'bg-dc-success animate-pulse' },
    pending_result: { label: 'Pending',      icon: 'hourglass',      color: 'bg-dc-warning/20 text-dc-warning border-dc-warning/30', dot: 'bg-dc-warning' },
    completed:      { label: 'Completed',    icon: 'check',          color: 'bg-dc-text/10 text-dc-text border-dc-border',           dot: 'bg-dc-text/40' },
    disputed:       { label: 'Disputed',     icon: 'shield-alert',   color: 'bg-dc-danger/20 text-dc-danger border-dc-danger/30',   dot: 'bg-dc-danger' },
    forfeit:        { label: 'Forfeit',      icon: 'flag',           color: 'bg-dc-danger/10 text-dc-danger/60 border-dc-danger/20', dot: 'bg-dc-danger/40' },
    cancelled:      { label: 'Cancelled',    icon: 'x-circle',       color: 'bg-dc-danger/10 text-dc-text/50 border-dc-border',     dot: 'bg-dc-text/20' },
  };

  let state = {
    data: null,
    currentStage: null,
    viewMode: 'timeline',   // timeline | list | calendar
    filters: {
      group: '',
      round: '',
      state: '',
      search: '',
      dateFrom: '',
      dateTo: '',
      stage: '',             // '' | 'group_stage' | 'knockout'
    },
    conflicts: [],
    conflictMatchIds: new Set(),
    expanded: {},            // phase key (or 'group') -> true when a finished stage is opened
    sortKey: 'time',         // time | round | state | match
    sortAsc: true,
    showLocalTime: true,
  };

  const CACHE_TTL_MS = 20000;
  const AUTO_REFRESH_MS = 45000;
  const STAT_IDS = ['total-matches', 'scheduled', 'live', 'completed', 'conflicts', 'est-end'];

  let inflightPromise = null;
  let activeRequestId = 0;
  let lastFetchedAt = 0;
  let autoRefreshTimer = null;
  let _initialized = false;

  function toast(msg, type) { if (window.TOC?.toast) window.TOC.toast(msg, type); }
  function _esc(s) { const d = document.createElement('div'); d.textContent = s || ''; return d.innerHTML; }

  function isScheduleTabActive() {
    return (window.location.hash || '').replace('#', '') === 'schedule';
  }

  function hasFreshCache() {
    return !!state.data && (Date.now() - lastFetchedAt) < CACHE_TTL_MS;
  }

  function setSyncStatus(mode, note) {
    const el = $('#schedule-sync-status');
    if (!el) return;
    if (mode === 'loading') {
      el.className = 'text-[10px] font-mono text-dc-warning mt-1';
      el.textContent = note || 'Syncing schedule...';
      return;
    }
    if (mode === 'error') {
      el.className = 'text-[10px] font-mono text-dc-danger mt-1';
      el.textContent = note || 'Sync failed';
      return;
    }
    if (lastFetchedAt > 0) {
      el.className = 'text-[10px] font-mono text-dc-text mt-1';
      el.textContent = 'Last sync ' + new Date(lastFetchedAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
      return;
    }
    el.className = 'text-[10px] font-mono text-dc-text mt-1';
    el.textContent = 'Not synced yet';
  }

  function setErrorBanner(message) {
    const el = $('#schedule-error-banner');
    if (!el) return;
    if (!message) {
      el.classList.add('hidden');
      el.innerHTML = '';
      return;
    }
    el.classList.remove('hidden');
    el.innerHTML = `
      <div class="flex items-start gap-3">
        <i data-lucide="wifi-off" class="w-4 h-4 text-dc-danger shrink-0 mt-0.5"></i>
        <div class="min-w-0 flex-1">
          <p class="text-xs font-bold text-white">Schedule request failed</p>
          <p class="text-[11px] text-dc-text mt-1">${_esc(message)}</p>
          <button type="button" class="mt-2 px-2.5 py-1 rounded border border-dc-danger/40 text-[10px] font-bold uppercase tracking-wider text-dc-danger hover:bg-dc-danger/20 transition-colors" data-click="TOC.schedule.refresh" data-click-args="[{&quot;force&quot;:true}]">Retry now</button>
        </div>
      </div>`;
    _reinitIcons();
  }

  function setLoading(loading) {
    STAT_IDS.forEach((id) => {
      const el = $(`#sched-${id}`);
      if (!el) return;
      el.classList.toggle('toc-loading-value', loading);
    });
    const content = getScheduleContainer();
    if (content) {
      content.classList.toggle('toc-panel-loading', loading);
      if (loading) content.setAttribute('aria-busy', 'true');
      else content.removeAttribute('aria-busy');
    }
  }

  function getScheduleContainer() {
    const panel = $('[data-tab-content="schedule"]');
    if (!panel) return null;
    return $('#schedule-content', panel);
  }

  /* ═══════════════════════════════════════════════════════════════
   *  Data Fetching
   * ═══════════════════════════════════════════════════════════════ */

  async function refresh(options) {
    const opts = options || {};
    const force = opts.force === true;
    const silent = opts.silent === true;

    if (state.data && !force) {
      renderAll();
      if (hasFreshCache()) return state.data;
    }

    if (inflightPromise && !force) return inflightPromise;

    if (!silent) {
      setLoading(true);
      setSyncStatus('loading', state.data ? 'Refreshing schedule...' : 'Loading schedule...');
    }

    const requestId = ++activeRequestId;
    inflightPromise = (async () => {
      try {
        const data = await API.get('schedule/');
        if (requestId !== activeRequestId) return state.data || data;
        state.data = data;
        state.currentStage = data.current_stage || null;
        lastFetchedAt = Date.now();

        // Build conflict lookup set
        state.conflicts = data.conflicts || [];
        state.conflictMatchIds = new Set();
        state.conflicts.forEach(c => {
          state.conflictMatchIds.add(c.match_a);
          state.conflictMatchIds.add(c.match_b);
        });

        renderAll();
        setLoading(false);
        setErrorBanner('');
        setSyncStatus('ok');
        return data;
      } catch (e) {
        if (requestId !== activeRequestId) return state.data;
        const detail = e && e.message ? String(e.message) : 'Request failed';
        console.error('[schedule] fetch error', e);
        setLoading(false);
        toast('Failed to load schedule', 'error');
        if (state.data) {
          setSyncStatus('error', `Using cached data (${detail})`);
          setErrorBanner(`Live refresh failed, showing cached schedule data. ${detail}`);
        } else {
          setSyncStatus('error', detail);
          setErrorBanner(detail);
        }
        return state.data;
      } finally {
        if (requestId === activeRequestId) inflightPromise = null;
      }
    })();

    return inflightPromise;
  }

  /* ═══════════════════════════════════════════════════════════════
   *  Master Renderer
   * ═══════════════════════════════════════════════════════════════ */

  function renderAll() {
    if (!state.data) return;
    renderStats(state.data);
    renderViewModeButtons();
    renderFilters();
    renderScheduleStageTabs();

    const matches = getFilteredMatches();
    const container = getScheduleContainer();
    if (!container) return;

    switch (state.viewMode) {
      case 'list':     renderListView(container, matches); break;
      case 'calendar': renderCalendarView(container, matches); break;
      default:         renderTimelineView(container, matches); break;
    }

    _reinitIcons();
  }

  /* ═══════════════════════════════════════════════════════════════
   *  Filtered Match List
   * ═══════════════════════════════════════════════════════════════ */

  function getAllMatches() {
    if (!state.data?.rounds) return [];
    const roundsRaw = state.data.rounds;
    if (Array.isArray(roundsRaw)) {
      return roundsRaw.flatMap(r => (r.matches || []).map(m => ({ ...m, _round: r.round })));
    }
    return Object.entries(roundsRaw).flatMap(([rn, ms]) => ms.map(m => ({ ...m, _round: parseInt(rn) })));
  }

  function getFilteredMatches() {
    let matches = getAllMatches();
    const f = state.filters;

    if (f.stage === 'group_stage') matches = matches.filter(m => m.stage !== 'knockout');
    if (f.stage === 'knockout') matches = matches.filter(m => m.stage === 'knockout');
    if (f.group) matches = matches.filter(m => (m.group_name || '').toLowerCase().includes(f.group.toLowerCase()));
    if (f.round) matches = matches.filter(m => (m.phase_key || String(m.round_number)) === f.round);
    if (f.state) matches = matches.filter(m => m.state === f.state);
    if (f.search) {
      const q = f.search.toLowerCase();
      matches = matches.filter(m =>
        (m.participant1_name || '').toLowerCase().includes(q) ||
        (m.participant2_name || '').toLowerCase().includes(q) ||
        String(m.match_number).includes(q)
      );
    }
    if (f.dateFrom) {
      const from = new Date(f.dateFrom);
      matches = matches.filter(m => m.scheduled_time && new Date(m.scheduled_time) >= from);
    }
    if (f.dateTo) {
      const to = new Date(f.dateTo);
      to.setHours(23, 59, 59);
      matches = matches.filter(m => m.scheduled_time && new Date(m.scheduled_time) <= to);
    }

    // Sort
    matches.sort((a, b) => {
      let cmp = 0;
      switch (state.sortKey) {
        case 'round': cmp = (a.round_number || 0) - (b.round_number || 0); break;
        case 'state': cmp = (a.state || '').localeCompare(b.state || ''); break;
        case 'match': cmp = (a.match_number || 0) - (b.match_number || 0); break;
        default: // time
          const ta = a.scheduled_time ? new Date(a.scheduled_time).getTime() : Infinity;
          const tb = b.scheduled_time ? new Date(b.scheduled_time).getTime() : Infinity;
          cmp = ta - tb;
      }
      return state.sortAsc ? cmp : -cmp;
    });

    return matches;
  }

  /* ═══════════════════════════════════════════════════════════════
   *  Stats Rendering (6 cards)
   * ═══════════════════════════════════════════════════════════════ */

  function renderStats(data) {
    const s = data.summary || {};
    _setText('#sched-total-matches', s.total ?? '—');
    _setText('#sched-scheduled', s.scheduled ?? '—');
    _setText('#sched-live', s.live ?? '—');
    _setText('#sched-completed', s.completed ?? '—');
    _setText('#sched-conflicts', s.conflicts ?? 0);

    // Estimated end
    if (s.estimated_end) {
      try {
        const d = new Date(s.estimated_end);
        _setText('#sched-est-end', d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) +
          ' ' + d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' }));
      } catch { _setText('#sched-est-end', '—'); }
    } else {
      _setText('#sched-est-end', '—');
    }

    // Conflict count badge styling
    const conflictEl = $('#sched-conflicts');
    if (conflictEl) {
      if ((s.conflicts || 0) > 0) {
        conflictEl.classList.add('text-dc-danger', 'drop-shadow-[0_0_10px_rgba(255,42,85,0.6)]');
      } else {
        conflictEl.classList.remove('text-dc-danger', 'drop-shadow-[0_0_10px_rgba(255,42,85,0.6)]');
        conflictEl.classList.add('text-dc-success');
      }
    }
  }

  /* ═══════════════════════════════════════════════════════════════
   *  View Mode Toggle
   * ═══════════════════════════════════════════════════════════════ */

  function renderViewModeButtons() {
    const btnTimeline = $('#btn-view-timeline');
    const btnList = $('#btn-view-list');
    const btnCalendar = $('#btn-view-calendar');

    [btnTimeline, btnList, btnCalendar].forEach(btn => {
      if (btn) {
        btn.classList.remove('bg-theme', 'text-dc-bg', 'border-theme');
        btn.classList.add('bg-dc-panel', 'text-dc-textBright', 'border-dc-border');
      }
    });

    const active = state.viewMode === 'timeline' ? btnTimeline :
                   state.viewMode === 'list' ? btnList : btnCalendar;
    if (active) {
      active.classList.remove('bg-dc-panel', 'text-dc-textBright', 'border-dc-border');
      active.classList.add('bg-theme', 'text-dc-bg', 'border-theme');
    }
  }

  function setViewMode(mode) {
    state.viewMode = mode;
    renderAll();
  }

  /* ═══════════════════════════════════════════════════════════════
   *  Filter Bar
   * ═══════════════════════════════════════════════════════════════ */

  function renderFilters() {
    // Populate round dropdown from data — prefer canonical round_label
    // (Quarterfinal / Semifinal / Final) emitted by the schedule API.
    const roundSelect = $('#sched-filter-round');
    const phaseList = state.data?.phases || [];
    if (roundSelect && roundSelect.options.length <= 1 && phaseList.length) {
      // One entry per stage round, so group Round 1 and the Playoff Round never share a filter.
      phaseList.forEach(p => {
        const opt = document.createElement('option');
        opt.value = p.key;
        opt.textContent = p.label;
        roundSelect.appendChild(opt);
      });
    }
    if (roundSelect && roundSelect.options.length <= 1) {
      const rounds = (state.data?.rounds || [])
        .slice()
        .sort((a, b) => (a.round || 0) - (b.round || 0));
      rounds.forEach(r => {
        const opt = document.createElement('option');
        opt.value = r.round;
        opt.textContent = r.round_label || `Round ${r.round}`;
        roundSelect.appendChild(opt);
      });
    }

    // Populate group dropdown from data
    const groupSelect = $('#sched-filter-group');
    if (groupSelect && groupSelect.options.length <= 1) {
      const groups = new Set();
      getAllMatches().forEach(m => { if (m.group_name) groups.add(m.group_name); });
      [...groups].sort().forEach(g => {
        const opt = document.createElement('option');
        opt.value = g;
        opt.textContent = g;
        groupSelect.appendChild(opt);
      });
    }
  }

  /* --- Stage phase tabs (Schedule) ----------------------- */
  function renderScheduleStageTabs() {
    var container = $('#sched-stage-tabs');
    if (!container) return;
    var cfg = window.TOC_CONFIG || {};
    var fmt = (cfg.tournamentFormat || '').toLowerCase();
    if (fmt !== 'group_playoff') { container.classList.add('hidden'); return; }
    container.classList.remove('hidden');

    var tabs = [
      { key: '', label: 'All' },
      { key: 'group_stage', label: 'Group Stage' },
      { key: 'knockout', label: 'Knockout' },
    ];
    container.innerHTML = tabs.map(function(t) {
      var active = state.filters.stage === t.key;
      return '<button data-stage="' + t.key + '" class="' +
        (active ? 'bg-theme/15 text-theme border-theme/30' : 'bg-dc-bg text-dc-text border-dc-border hover:text-white') +
        ' px-3 py-1.5 rounded-lg text-xs font-bold uppercase tracking-wider transition-all border" ' +
        'data-click="TOC.schedule.filterStage" data-click-args="[&quot;' + t.key + '&quot;]" role="tab" aria-selected="' + active + '">' +
        t.label + '</button>';
    }).join('');
  }

  function filterScheduleStage(stg) {
    state.filters.stage = stg || '';
    if (stg === 'knockout') state.filters.group = '';
    renderAll();
  }

  function updateFilter(key, value) {
    state.filters[key] = value;
    renderAll();
  }

  function clearFilters() {
    state.filters = { group: '', round: '', state: '', search: '', dateFrom: '', dateTo: '', stage: '' };
    ['#sched-filter-group', '#sched-filter-round', '#sched-filter-state', '#sched-search', '#sched-date-from', '#sched-date-to'].forEach(sel => {
      const el = $(sel);
      if (el) el.value = '';
    });
    renderAll();
  }

  /* ═══════════════════════════════════════════════════════════════
   *  VIEW 1: Timeline (Round-Grouped Gantt-Style)
   * ═══════════════════════════════════════════════════════════════ */

  /* Stage-aware timeline: one block per stage round; finished stages fold away so the round
   * that needs work is on top. Knockout slots whose match does not exist yet show as waiting
   * cards that can already get a kick-off time. */
  function renderTimelineView(container, matches) {
    const phases = (state.data && state.data.phases) || [];
    if (!phases.length) { renderRoundTimeline(container, matches); return; }
    const f = state.filters;
    const byPhase = {};
    matches.forEach(m => { (byPhase[m.phase_key] = byPhase[m.phase_key] || []).push(m); });
    const slotsByPhase = {};
    const slotFilterOff = f.group || f.state || f.dateFrom || f.dateTo || f.stage === 'group_stage';
    if (!slotFilterOff) {
      const q = (f.search || '').toLowerCase();
      (state.data.planned_slots || []).forEach(x => {
        if (f.round && x.phase_key !== f.round) return;
        if (q && !(x.side_a + ' ' + x.side_b + ' ' + x.code).toLowerCase().includes(q)) return;
        (slotsByPhase[x.phase_key] = slotsByPhase[x.phase_key] || []).push(x);
      });
    }
    const visible = phases.filter(p => (byPhase[p.key] || []).length || (slotsByPhase[p.key] || []).length);
    if (!visible.length) { container.innerHTML = renderEmptyState(); _reinitIcons(); return; }

    let html = renderStageFocus(phases);
    const groupPhases = visible.filter(p => p.stage === 'group_stage');
    const groupDone = groupPhases.length && groupPhases.every(p => p.status === 'done');
    if (groupDone && !f.round && !f.search) {
      html += renderFoldedStage(groupPhases, byPhase);
    } else {
      groupPhases.forEach(p => { html += renderPhaseBlock(p, byPhase[p.key] || [], []); });
    }
    visible.filter(p => p.stage === 'knockout').forEach(p => {
      html += renderPhaseBlock(p, byPhase[p.key] || [], slotsByPhase[p.key] || []);
    });
    container.innerHTML = html;
  }

  function renderStageFocus(phases) {
    const now = phases.find(p => p.status === 'live') || phases.find(p => p.status === 'current');
    if (!now) return '';
    const next = phases.slice(phases.indexOf(now) + 1).find(p => p.status !== 'done');
    const untimed = phases.filter(p => p.status !== 'done').reduce((n, p) => n + (p.total - p.timed), 0);
    return `
      <div class="toc-sched-focus mb-6">
        <div><span class="toc-sched-focus__k">Now</span><b>${_esc(now.label)}</b><span>${now.done} of ${now.total} played</span></div>
        ${next ? `<div><span class="toc-sched-focus__k">Next</span><b>${_esc(next.label)}</b><span>${next.waiting ? next.waiting + ' waiting for winners' : next.total + ' matches'}</span></div>` : ''}
        <div><span class="toc-sched-focus__k">Without a time</span><b>${untimed}</b><span>${untimed ? 'Schedule matches sets them in one go' : 'Every remaining match has a time'}</span></div>
        <div class="toc-sched-focus__cta"><button type="button" class="toc-sched-plan-btn" data-click="TOC.schedule.openFixturePlanner"><i data-lucide="calendar-range" class="w-3.5 h-3.5"></i> Schedule matches</button></div>
      </div>`;
  }

  function renderFoldedStage(groupPhases, byPhase) {
    const total = groupPhases.reduce((n, p) => n + p.total, 0);
    const open = !!state.expanded.group;
    const name = (groupPhases[0].label || 'Group stage').split(' · ')[0];
    let html = `
      <div class="toc-sched-fold mb-6">
        <button type="button" class="toc-sched-fold__h" data-click="TOC.schedule.togglePhase" data-click-args="[&quot;group&quot;]" aria-expanded="${open}">
          <i data-lucide="${open ? 'chevron-down' : 'chevron-right'}" class="w-4 h-4"></i>
          <b>${_esc(name)}</b>
          <span>${groupPhases.length} rounds · ${total} of ${total} played</span>
          <span class="toc-sched-chip is-done">Done</span>
        </button>`;
    if (open) groupPhases.forEach(p => { html += renderPhaseBlock(p, byPhase[p.key] || [], [], true); });
    return html + '</div>';
  }

  function renderPhaseBlock(p, ms, slots, nested) {
    const open = p.status !== 'done' || nested || !!state.expanded[p.key];
    const chip = { done: ['Done', 'is-done'], live: ['Live', 'is-live'], current: ['Now', 'is-now'], upcoming: ['Up next', 'is-up'] }[p.status] || ['', ''];
    const canPlan = p.status !== 'done' && (slots.length || ms.some(m => ['scheduled', 'check_in', 'ready'].includes(m.state)));
    const badge = p.stage === 'knockout'
      ? (p.label === 'Final' ? 'F' : p.label.split(/[\s-]+/).map(w => w[0] || '').join('').slice(0, 3).toUpperCase())
      : 'R' + (p.key.split(':')[1] || '');
    const meta = [`${p.total} match${p.total !== 1 ? 'es' : ''}`, `${p.timed} with a time`];
    if (p.waiting) meta.push(`${p.waiting} waiting for winners`);
    return `
      <div class="mb-8" data-phase="${_esc(p.key)}">
        <div class="flex items-center gap-4 mb-4">
          <div class="w-10 h-10 rounded-xl bg-theme/10 border border-theme/20 flex items-center justify-center shrink-0">
            <span class="text-xs font-mono font-black text-theme">${_esc(badge)}</span>
          </div>
          <div class="flex-1 min-w-0">
            <button type="button" class="flex items-center gap-3 text-left" ${p.status === 'done' && !nested ? `data-click="TOC.schedule.togglePhase" data-click-args="[&quot;${_esc(p.key)}&quot;]"` : 'disabled'}>
              <h4 class="text-sm font-bold text-white tracking-wide">${_esc(p.label)}</h4>
              <span class="toc-sched-chip ${chip[1]}">${chip[0]}</span>
              ${p.live ? `<span class="text-[9px] font-bold text-dc-success">${p.live} live</span>` : ''}
            </button>
            <p class="text-[11px] text-dc-text mt-1">${p.done} of ${p.total} played · ${meta.slice(1).join(' · ')}</p>
          </div>
          ${canPlan ? `<button type="button" class="toc-sched-plan-btn" data-click="TOC.schedule.openPlanRound" data-click-args="[&quot;${_esc(p.key)}&quot;]"><i data-lucide="calendar-range" class="w-3.5 h-3.5"></i> Schedule round</button>` : ''}
        </div>
        ${open ? `<div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4 gap-3 pl-14">
          ${ms.map(m => renderTimelineCard(m)).join('')}${slots.map(renderSlotCard).join('')}
        </div>` : ''}
      </div>`;
  }

  function renderSlotCard(x) {
    const when = x.planned_time ? formatTime(x.planned_time) : 'No time yet';
    return `
      <div class="toc-sched-card is-slot" data-node-id="${x.node_id}">
        <div class="toc-sched-card-top">
          <div class="flex items-center gap-1.5 min-w-0">
            <span class="toc-sched-mnum">${_esc(x.code)}</span>
          </div>
          <span class="toc-sched-status border bg-dc-text/5 text-dc-text border-dc-border">Waiting</span>
        </div>
        <div class="toc-sched-players">
          <div class="toc-sched-player"><span class="toc-sched-dot"></span><span class="toc-sched-name">${_esc(x.side_a)}</span></div>
          <div class="toc-sched-player"><span class="toc-sched-dot"></span><span class="toc-sched-name">${_esc(x.side_b)}</span></div>
        </div>
        <div class="toc-sched-card-foot">
          <div class="toc-sched-time ${x.planned_time ? '' : 'is-empty'}">
            <i data-lucide="${x.planned_time ? 'calendar-clock' : 'calendar-x'}" class="w-3 h-3 shrink-0"></i>
            <span>${_esc(when)}</span>${x.planned_time ? '<span class="toc-sched-dur">· planned</span>' : ''}
          </div>
          <div class="toc-sched-btns">
            <button type="button" class="toc-sched-btn" data-click="TOC.schedule.openPlanSlot" data-click-args="[${x.node_id}]">${x.planned_time ? 'Change' : 'Set time'}</button>
          </div>
        </div>
      </div>`;
  }

  function togglePhase(key) {
    state.expanded[key] = !state.expanded[key];
    renderAll();
  }

  function toLocalInput(d) {
    const pad = n => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }

  function defaultKickoff(phaseKey) {
    // After the previous round's last kick-off plus an hour, or the next full hour.
    const phases = state.data?.phases || [];
    const idx = phases.findIndex(p => p.key === phaseKey);
    const earlier = new Set(phases.slice(0, Math.max(idx, 0)).map(p => p.key));
    const times = getAllMatches().filter(m => earlier.has(m.phase_key) && m.scheduled_time).map(m => new Date(m.scheduled_time).getTime())
      .concat((state.data.planned_slots || []).filter(x => earlier.has(x.phase_key) && x.planned_time).map(x => new Date(x.planned_time).getTime()));
    const d = new Date(Math.max(Date.now(), times.length ? Math.max(...times) + 3600000 : 0));
    const m = d.getMinutes();
    d.setMinutes(m === 0 || m === 30 ? m : (m < 30 ? 30 : 60), 0, 0);  // next half hour
    return toLocalInput(d);
  }

  function openPlanRound(phaseKey) {
    const p = (state.data?.phases || []).find(x => x.key === phaseKey);
    if (!p) return;
    const open = getAllMatches().filter(m => m.phase_key === phaseKey && ['scheduled', 'check_in', 'ready'].includes(m.state));
    const slots = (state.data.planned_slots || []).filter(x => x.phase_key === phaseKey);
    const names = open.map(m => (m.code || 'M' + m.match_number) + ' · ' + (m.participant1_name || 'TBD') + ' vs ' + (m.participant2_name || 'TBD'))
      .concat(slots.map(x => x.code + ' · ' + x.side_a + ' vs ' + x.side_b));
    const html = `
      <div class="p-6 space-y-5">
        <div>
          <h3 class="font-display font-black text-lg text-white">Schedule ${_esc(p.label)}</h3>
          <p class="text-[11px] text-dc-text mt-1">Sets kick-offs in bracket order. Played and live matches never move. Slots still waiting for winners keep the time and get it as soon as their match exists.</p>
        </div>
        <ol class="toc-sched-plan-list">${names.map(n => `<li>${_esc(n)}</li>`).join('')}</ol>
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <label class="block sm:col-span-3"><span class="text-[10px] font-bold text-dc-text block mb-1">First kick-off (your local time)</span>
            <input id="pr-start" type="datetime-local" value="${defaultKickoff(phaseKey)}" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2.5 text-white text-xs focus:border-theme outline-none"></label>
          <label class="block"><span class="text-[10px] font-bold text-dc-text block mb-1">Minutes between kick-offs</span>
            <input id="pr-gap" type="number" min="5" max="1440" value="30" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2.5 text-white text-xs focus:border-theme outline-none"></label>
          <label class="block"><span class="text-[10px] font-bold text-dc-text block mb-1">Matches at the same time</span>
            <input id="pr-together" type="number" min="1" max="16" value="1" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2.5 text-white text-xs focus:border-theme outline-none"></label>
          <label class="flex items-center gap-2 text-[11px] text-dc-textBright"><input id="pr-notify" type="checkbox" checked> Notify players</label>
        </div>
        <div class="flex gap-3">
          <button data-click="TOC.schedule.closeOverlay" data-click-args="[&quot;plan-round-overlay&quot;]" class="flex-1 py-2.5 bg-dc-panel border border-dc-border text-dc-textBright text-xs font-bold rounded-lg hover:bg-white/5">Cancel</button>
          <button data-click="TOC.schedule.confirmPlanRound" data-click-args="[&quot;${_esc(phaseKey)}&quot;]" class="flex-1 py-2.5 bg-theme text-dc-bg text-xs font-black rounded-lg hover:opacity-90">Set ${names.length} kick-off${names.length !== 1 ? 's' : ''}</button>
        </div>
      </div>`;
    showOverlay('plan-round-overlay', html);
  }

  async function confirmPlanRound(phaseKey) {
    const val = $('#pr-start')?.value;
    if (!val) { toast('Pick the first kick-off', 'error'); return; }
    try {
      const res = await API.post('schedule/plan-round/', {
        phase_key: phaseKey,
        start_time: new Date(val).toISOString(),
        gap_minutes: parseInt($('#pr-gap')?.value, 10) || 30,
        concurrent: parseInt($('#pr-together')?.value, 10) || 1,
        notify_participants: !!$('#pr-notify')?.checked,
      });
      toast(res?.message || 'Round scheduled', 'success');
      closeOverlay('plan-round-overlay');
      refresh({ force: true });
    } catch (e) {
      toast(e.message || 'Could not schedule the round', 'error');
    }
  }

  function openPlanSlot(nodeId) {
    const x = (state.data?.planned_slots || []).find(s => s.node_id === nodeId);
    if (!x) return;
    const value = x.planned_time ? toLocalInput(new Date(x.planned_time)) : defaultKickoff(x.phase_key);
    const html = `
      <div class="p-6 space-y-5">
        <div>
          <h3 class="font-display font-black text-lg text-white">${_esc(x.code)} kick-off</h3>
          <p class="text-[11px] text-dc-text mt-1">${_esc(x.side_a)} vs ${_esc(x.side_b)}. The match is created when both sides are known and takes this time automatically.</p>
        </div>
        <label class="block"><span class="text-[10px] font-bold text-dc-text block mb-1">Kick-off (your local time)</span>
          <input id="ps-time" type="datetime-local" value="${value}" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2.5 text-white text-xs focus:border-theme outline-none"></label>
        <div class="flex gap-3">
          ${x.planned_time ? `<button data-click="TOC.schedule.confirmPlanSlot" data-click-args="[${nodeId}, true]" class="py-2.5 px-4 bg-dc-panel border border-dc-border text-dc-textBright text-xs font-bold rounded-lg hover:bg-white/5">Clear</button>` : ''}
          <button data-click="TOC.schedule.closeOverlay" data-click-args="[&quot;plan-slot-overlay&quot;]" class="flex-1 py-2.5 bg-dc-panel border border-dc-border text-dc-textBright text-xs font-bold rounded-lg hover:bg-white/5">Cancel</button>
          <button data-click="TOC.schedule.confirmPlanSlot" data-click-args="[${nodeId}]" class="flex-1 py-2.5 bg-theme text-dc-bg text-xs font-black rounded-lg hover:opacity-90">Save time</button>
        </div>
      </div>`;
    showOverlay('plan-slot-overlay', html);
  }

  async function confirmPlanSlot(nodeId, clear) {
    const val = $('#ps-time')?.value;
    if (!clear && !val) { toast('Pick a kick-off time', 'error'); return; }
    try {
      const res = await API.post('schedule/plan-slot/', { node_id: nodeId, scheduled_time: clear ? null : new Date(val).toISOString() });
      toast(res?.message || 'Saved', 'success');
      closeOverlay('plan-slot-overlay');
      refresh({ force: true });
    } catch (e) {
      toast(e.message || 'Could not save the time', 'error');
    }
  }

  function renderRoundTimeline(container, matches) {
    const rounds = {};
    matches.forEach(m => {
      const rn = m.round_number || 0;
      if (!rounds[rn]) rounds[rn] = [];
      rounds[rn].push(m);
    });
    const roundKeys = Object.keys(rounds).sort((a, b) => parseInt(a) - parseInt(b));

    if (!roundKeys.length) {
      container.innerHTML = renderEmptyState();
      _reinitIcons();
      return;
    }

    // Map round_number → canonical label (Quarterfinal/Semifinal/Final).
    const labelByRound = {};
    (state.data?.rounds || []).forEach(r => {
      if (r && r.round != null) labelByRound[String(r.round)] = r.round_label || '';
    });
    // Secondary: pull from any match that already has bracket_round_label.
    matches.forEach(m => {
      const k = String(m.round_number || '');
      if (k && !labelByRound[k] && m.bracket_round_label) {
        labelByRound[k] = m.bracket_round_label;
      }
    });

    container.innerHTML = roundKeys.map(rn => {
      const roundMatches = rounds[rn];
      const scheduled = roundMatches.filter(m => m.scheduled_time).length;
      const completed = roundMatches.filter(m => m.state === 'completed' || m.state === 'forfeit').length;
      const live = roundMatches.filter(m => m.state === 'live').length;
      const pct = roundMatches.length > 0 ? Math.round((completed / roundMatches.length) * 100) : 0;
      const label = labelByRound[String(rn)] || `Round ${rn}`;
      const badge = label && label !== `Round ${rn}` ? label.split(' ').map(s => s[0] || '').join('').slice(0, 3).toUpperCase() : `R${rn}`;

      return `
        <div class="mb-8">
          <div class="flex items-center gap-4 mb-4">
            <div class="w-10 h-10 rounded-xl bg-theme/10 border border-theme/20 flex items-center justify-center shrink-0">
              <span class="text-xs font-mono font-black text-theme">${_esc(badge)}</span>
            </div>
            <div class="flex-1">
              <div class="flex items-center gap-3">
                <h4 class="text-sm font-bold text-white uppercase tracking-widest">${_esc(label)}</h4>
                <span class="text-[10px] font-mono text-dc-text">${roundMatches.length} match${roundMatches.length !== 1 ? 'es' : ''}</span>
                ${live > 0 ? '<span class="text-[9px] font-bold text-dc-success bg-dc-success/15 px-2 py-0.5 rounded-full border border-dc-success/30 animate-pulse">' + live + ' LIVE</span>' : ''}
              </div>
              <div class="flex items-center gap-2 mt-1.5">
                <div class="flex-1 h-1 bg-dc-bg rounded-full overflow-hidden max-w-[200px]">
                  <div class="h-full bg-gradient-to-r from-theme to-dc-success rounded-full transition-all duration-500" style="width:${pct}%"></div>
                </div>
                <span class="text-[9px] font-mono text-dc-text">${pct}%</span>
              </div>
            </div>
            <div class="flex items-center gap-2 text-[9px] font-mono text-dc-text">
              ${scheduled > 0 ? '<span class="bg-dc-info/10 text-dc-info px-2 py-0.5 rounded border border-dc-info/20">' + scheduled + ' scheduled</span>' : ''}
              ${completed > 0 ? '<span class="bg-dc-text/5 text-dc-text px-2 py-0.5 rounded border border-dc-border">' + completed + ' done</span>' : ''}
            </div>
          </div>
          <div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4 gap-3 pl-14">
            ${roundMatches.map(m => renderTimelineCard(m)).join('')}
          </div>
        </div>`;
    }).join('');
  }

  function renderMatchActions(m, compact = false) {
    const roomUrl = m.id ? buildLobbyUrl(m.id, false) : '';
    const adminRoomUrl = m.id ? buildLobbyUrl(m.id, true) : '';
    const btns = [];
    if (canReschedule(m)) {
      if (m.scheduled_time) {
        btns.push(`<button type="button" data-click="TOC.schedule.openReschedule" data-click-args="[${m.id},&quot;${m.scheduled_time || ''}&quot;]" class="toc-sched-btn toc-sched-btn--accent">${compact ? 'Edit' : 'Edit Time'}</button>`);
      } else {
        btns.push(`<button type="button" data-click="TOC.schedule.openManualSchedule" data-click-args="[${m.id}]" class="toc-sched-btn toc-sched-btn--green">Schedule</button>`);
      }
    }
    if (roomUrl) {
      btns.push(`<a href="${roomUrl}" target="_blank" rel="noopener" class="toc-sched-btn toc-sched-btn--blue">Lobby</a>`);
    }
    if (adminRoomUrl) {
      btns.push(`<a href="${adminRoomUrl}" target="_blank" rel="noopener" class="toc-sched-btn toc-sched-btn--amber">Admin</a>`);
    }
    if (m.stream_url) {
      btns.push(`<a href="${_esc(m.stream_url)}" target="_blank" rel="noopener" class="toc-sched-btn" title="Watch Stream"><i data-lucide="tv" class="w-3 h-3"></i></a>`);
    }
    return btns.join('');
  }

  function renderTimelineCard(m) {
    const si = MATCH_STATES[m.state] || MATCH_STATES.scheduled;
    const hasConflict = state.conflictMatchIds.has(m.id);
    const time = formatTime(m.scheduled_time);
    const duration = getDuration(m);
    const p1Win = m.winner_id && m.winner_id === m.participant1_id;
    const p2Win = m.winner_id && m.winner_id === m.participant2_id;
    const stagePill = m.stage === 'knockout' && m.bracket_round_label && !m.phase_key
      ? `<span class="toc-sched-pill toc-sched-pill--amber">${_esc(m.bracket_round_label)}</span>`
      : m.group_name && m.stage !== 'knockout'
        ? `<span class="toc-sched-pill toc-sched-pill--accent">${_esc(m.group_name)}</span>`
        : '';

    return `
      <div class="toc-sched-card ${hasConflict ? 'is-conflict' : ''}" data-match-id="${m.id}">
        ${hasConflict ? '<div class="toc-sched-conflict-dot" title="Scheduling conflict"><i data-lucide="alert-triangle" class="w-3 h-3"></i></div>' : ''}
        <div class="toc-sched-card-top">
          <div class="flex items-center gap-1.5 min-w-0">
            <span class="toc-sched-mnum">${m.code ? _esc(m.code) : 'M' + (m.match_number || '—')}</span>
            ${stagePill}
          </div>
          <span class="toc-sched-status border ${si.color}">${si.label}</span>
        </div>
        <div class="toc-sched-players">
          <div class="toc-sched-player ${p1Win ? 'is-winner' : ''}">
            <span class="toc-sched-dot ${p1Win ? 'is-win' : ''}"></span>
            <span class="toc-sched-name">${_esc(m.side_a || m.participant1_name || 'TBD')}</span>
            <span class="toc-sched-score">${m.participant1_score ?? '—'}</span>
          </div>
          <div class="toc-sched-player ${p2Win ? 'is-winner' : ''}">
            <span class="toc-sched-dot ${p2Win ? 'is-win' : ''}"></span>
            <span class="toc-sched-name">${_esc(m.side_b || m.participant2_name || 'TBD')}</span>
            <span class="toc-sched-score">${m.participant2_score ?? '—'}</span>
          </div>
        </div>
        <div class="toc-sched-card-foot">
          <div class="toc-sched-time">
            <i data-lucide="clock" class="w-3 h-3 shrink-0"></i>
            <span>${time}</span>
            ${duration ? `<span class="toc-sched-dur">· ${duration}</span>` : ''}
          </div>
          <div class="toc-sched-btns">${renderMatchActions(m, false)}</div>
        </div>
      </div>`;
  }

  /* ═══════════════════════════════════════════════════════════════
   *  VIEW 2: List (Dense Sortable Table)
   * ═══════════════════════════════════════════════════════════════ */

  function renderListView(container, matches) {
    if (!matches.length) {
      container.innerHTML = renderEmptyState();
      _reinitIcons();
      return;
    }

    container.innerHTML = `
      <div class="overflow-x-auto">
        <table class="w-full text-xs">
          <thead>
            <tr class="border-b border-dc-borderLight">
              ${listHeader('match', '#', 'w-16')}
              ${listHeader('round', 'Round', 'w-20')}
              <th class="text-left text-[9px] font-bold text-dc-text uppercase tracking-widest px-3 py-3">Group</th>
              <th class="text-left text-[9px] font-bold text-dc-text uppercase tracking-widest px-3 py-3 min-w-[160px]">Team 1</th>
              <th class="text-center text-[9px] font-bold text-dc-text uppercase tracking-widest px-2 py-3 w-20">Score</th>
              <th class="text-left text-[9px] font-bold text-dc-text uppercase tracking-widest px-3 py-3 min-w-[160px]">Team 2</th>
              ${listHeader('state', 'Status', 'w-24')}
              ${listHeader('time', 'Scheduled', 'w-36')}
              <th class="text-center text-[9px] font-bold text-dc-text uppercase tracking-widest px-3 py-3 min-w-[280px]">Actions</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-dc-border/30">
            ${matches.map(m => renderListRow(m)).join('')}
          </tbody>
        </table>
      </div>`;
  }

  function listHeader(sortKey, label, widthClass) {
    const isActive = state.sortKey === sortKey;
    const arrow = isActive ? (state.sortAsc ? '↑' : '↓') : '';
    return '<th class="text-left text-[9px] font-bold text-dc-text uppercase tracking-widest px-3 py-3 cursor-pointer hover:text-white transition-colors ' + widthClass + '" data-click="TOC.schedule.toggleSort" data-click-args="[&quot;' + sortKey + '&quot;]">' +
      label + ' <span class="text-theme">' + arrow + '</span></th>';
  }

  function renderListRow(m) {
    const si = MATCH_STATES[m.state] || MATCH_STATES.scheduled;
    const hasConflict = state.conflictMatchIds.has(m.id);
    const time = formatTime(m.scheduled_time);
    const p1Win = m.winner_id && m.winner_id === m.participant1_id;
    const p2Win = m.winner_id && m.winner_id === m.participant2_id;
    const roomUrl = m.id ? buildLobbyUrl(m.id, false) : '';
    const adminRoomUrl = m.id ? buildLobbyUrl(m.id, true) : '';

    return `
      <tr class="hover:bg-white/[0.02] transition-colors ${hasConflict ? 'bg-dc-danger/5' : ''}" data-match-id="${m.id}">
        <td class="px-3 py-3">
          <div class="flex items-center gap-1.5">
            ${hasConflict ? '<i data-lucide="alert-triangle" class="w-3 h-3 text-dc-danger shrink-0"></i>' : ''}
            <span class="font-mono font-bold text-dc-textBright">${m.match_number || '—'}</span>
          </div>
        </td>
        <td class="px-3 py-3"><span class="bg-theme/10 text-theme font-mono font-bold px-2 py-0.5 rounded text-[10px]">R${m.round_number || '—'}</span></td>
        <td class="px-3 py-3 text-dc-text text-[10px]">${m.stage === 'knockout' && m.bracket_round_label ? '<span class="text-amber-300">' + _esc(m.bracket_round_label) + '</span>' : _esc(m.group_name || '—')}</td>
        <td class="px-3 py-3"><span class="${p1Win ? 'text-dc-success font-bold' : 'text-dc-textBright'}">${_esc(m.participant1_name || 'TBD')}</span></td>
        <td class="px-2 py-3 text-center">
          <span class="font-mono font-black ${p1Win ? 'text-dc-success' : 'text-dc-textBright'}">${m.participant1_score ?? '—'}</span>
          <span class="text-dc-text/40 mx-0.5">:</span>
          <span class="font-mono font-black ${p2Win ? 'text-dc-success' : 'text-dc-textBright'}">${m.participant2_score ?? '—'}</span>
        </td>
        <td class="px-3 py-3"><span class="${p2Win ? 'text-dc-success font-bold' : 'text-dc-textBright'}">${_esc(m.participant2_name || 'TBD')}</span></td>
        <td class="px-3 py-3"><span class="text-[8px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full border ${si.color}">${si.label}</span></td>
        <td class="px-3 py-3 font-mono text-[10px] text-dc-text">${time}</td>
        <td class="px-3 py-3 text-center">
          <div class="flex items-center justify-center gap-1.5 flex-nowrap">
            ${renderMatchActions(m, false)}
            <button type="button" data-click="TOC.navigate" data-click-args="[&quot;matches&quot;]" class="toc-sched-btn" title="View Match Detail"><i data-lucide="external-link" class="w-3 h-3"></i></button>
          </div>
        </td>
      </tr>`;
  }

  function toggleSort(key) {
    if (state.sortKey === key) {
      state.sortAsc = !state.sortAsc;
    } else {
      state.sortKey = key;
      state.sortAsc = true;
    }
    renderAll();
  }

  /* ═══════════════════════════════════════════════════════════════
   *  VIEW 3: Calendar (Day-Based Grid)
   * ═══════════════════════════════════════════════════════════════ */

  function renderCalendarView(container, matches) {
    const days = {};
    const unscheduled = [];

    matches.forEach(m => {
      if (!m.scheduled_time) { unscheduled.push(m); return; }
      const d = new Date(m.scheduled_time);
      const dayKey = d.toISOString().split('T')[0];
      if (!days[dayKey]) days[dayKey] = [];
      days[dayKey].push(m);
    });

    const dayKeys = Object.keys(days).sort();

    if (!dayKeys.length && !unscheduled.length) {
      container.innerHTML = renderEmptyState();
      _reinitIcons();
      return;
    }

    const todayStr = new Date().toISOString().split('T')[0];

    container.innerHTML =
      dayKeys.map(dk => {
        const dayMatches = days[dk];
        const d = new Date(dk + 'T00:00:00');
        const dayLabel = d.toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' });
        const isToday = dk === todayStr;

        // Group by time slot (hour)
        const hourSlots = {};
        dayMatches.forEach(m => {
          const h = new Date(m.scheduled_time).getHours();
          const slotKey = String(h).padStart(2, '0') + ':00';
          if (!hourSlots[slotKey]) hourSlots[slotKey] = [];
          hourSlots[slotKey].push(m);
        });

        return `
          <div class="mb-8">
            <div class="flex items-center gap-3 mb-4 sticky top-0 z-10 bg-dc-surface/80 backdrop-blur-md py-2">
              <div class="w-10 h-10 rounded-xl ${isToday ? 'bg-theme' : 'bg-dc-panel'} border ${isToday ? 'border-theme' : 'border-dc-border'} flex items-center justify-center shrink-0">
                <span class="text-sm font-mono font-black ${isToday ? 'text-dc-bg' : 'text-dc-text'}">${d.getDate()}</span>
              </div>
              <div>
                <h4 class="text-sm font-bold text-white">${dayLabel}</h4>
                <span class="text-[10px] font-mono text-dc-text">${dayMatches.length} match${dayMatches.length !== 1 ? 'es' : ''}</span>
                ${isToday ? '<span class="text-[8px] font-bold text-theme bg-theme/10 px-2 py-0.5 rounded-full border border-theme/20 ml-2">TODAY</span>' : ''}
              </div>
            </div>
            <div class="space-y-4 pl-14">
              ${Object.entries(hourSlots).sort(([a], [b]) => a.localeCompare(b)).map(([slot, slotMatches]) => `
                <div>
                  <div class="flex items-center gap-2 mb-2">
                    <span class="text-[10px] font-mono font-bold text-dc-info bg-dc-info/10 px-2 py-0.5 rounded border border-dc-info/20">${slot}</span>
                    <div class="flex-1 h-px bg-dc-border"></div>
                    <span class="text-[9px] font-mono text-dc-text">${slotMatches.length} match${slotMatches.length !== 1 ? 'es' : ''}</span>
                  </div>
                  <div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-2">
                    ${slotMatches.map(m => renderCalendarCard(m)).join('')}
                  </div>
                </div>
              `).join('')}
            </div>
          </div>`;
      }).join('') +

      (unscheduled.length ? `
        <div class="mb-8">
          <div class="flex items-center gap-3 mb-4">
            <div class="w-10 h-10 rounded-xl bg-dc-danger/10 border border-dc-danger/20 flex items-center justify-center">
              <i data-lucide="calendar-x" class="w-5 h-5 text-dc-danger"></i>
            </div>
            <div>
              <h4 class="text-sm font-bold text-dc-danger">Unscheduled</h4>
              <span class="text-[10px] font-mono text-dc-text">${unscheduled.length} match${unscheduled.length !== 1 ? 'es' : ''} without times</span>
            </div>
          </div>
          <div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-2 pl-14">
            ${unscheduled.map(m => renderCalendarCard(m)).join('')}
          </div>
        </div>
      ` : '');
  }

  function renderCalendarCard(m) {
    const si = MATCH_STATES[m.state] || MATCH_STATES.scheduled;
    const hasConflict = state.conflictMatchIds.has(m.id);
    const timeOnly = m.scheduled_time ? new Date(m.scheduled_time).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' }) : 'No time';
    const roomUrl = m.id ? buildLobbyUrl(m.id, false) : '';
    const adminRoomUrl = m.id ? buildLobbyUrl(m.id, true) : '';

    return `
      <div class="bg-dc-bg border ${hasConflict ? 'border-dc-danger/60' : 'border-dc-border'} rounded-lg p-3 hover:border-dc-borderLight transition-all group relative">
        ${hasConflict ? '<div class="absolute -top-1 -right-1 w-4 h-4 rounded-full bg-dc-danger flex items-center justify-center"><i data-lucide="alert-triangle" class="w-2.5 h-2.5 text-white"></i></div>' : ''}
        <div class="flex items-center justify-between mb-2">
          <div class="flex items-center gap-1.5">
            <span class="text-[9px] font-mono font-bold text-dc-text">M${m.match_number || '—'}</span>
            <span class="text-[8px] font-mono text-dc-text/50">R${m.round_number || '—'}</span>
          </div>
          <span class="text-[7px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded-full border ${si.color}">${si.label}</span>
        </div>
        <div class="flex items-center justify-between text-[10px] mb-1">
          <span class="text-dc-textBright truncate max-w-[100px]">${_esc(m.participant1_name || 'TBD')}</span>
          <span class="font-mono font-bold text-dc-text">${m.participant1_score ?? '—'} : ${m.participant2_score ?? '—'}</span>
          <span class="text-dc-textBright truncate max-w-[100px] text-right">${_esc(m.participant2_name || 'TBD')}</span>
        </div>
        <div class="flex items-center justify-between gap-2 pt-2 border-t border-dc-border/40">
          <span class="text-[10px] font-mono text-dc-text">${timeOnly}</span>
          <div class="flex items-center gap-1.5 flex-wrap justify-end">
            ${renderMatchActions(m, true)}
          </div>
        </div>
      </div>`;
  }

  /* ═══════════════════════════════════════════════════════════════
   *  Empty State
   * ═══════════════════════════════════════════════════════════════ */

  function renderEmptyState() {
    const total = state.data?.summary?.total || 0;
    const hasMatches = total > 0;
    const hasBracket = state.data?.context?.has_bracket || false;
    const hasGroups  = state.data?.context?.has_groups  || false;
    const ready      = hasBracket || hasGroups; // structure exists
    const fmt        = (window.TOC_CONFIG || {}).tournamentFormat || '';
    const isRR       = fmt === 'round_robin';

    if (!hasMatches) {
      if (ready) {
        // Format-specific messages and CTAs
        if (isRR) {
          // Round Robin: groups exist but fixtures not generated yet
          return `
          <div class="flex flex-col items-center justify-center py-16 text-center max-w-lg mx-auto">
            <div class="w-16 h-16 rounded-2xl bg-theme/10 border border-theme/20 flex items-center justify-center mb-6">
              <i data-lucide="list-ordered" class="w-8 h-8 text-theme/60"></i>
            </div>
            <h3 class="text-lg font-display font-black text-white mb-2">Fixtures Not Generated Yet</h3>
            <p class="text-sm text-dc-text mb-6">Go to the <strong class="text-white">League Table</strong> tab and click <strong class="text-white">Generate Fixtures</strong> to create all pairwise matches and activate the standings table.</p>
            <div class="flex gap-3">
              <button data-click="TOC.navigate" data-click-args="[&quot;brackets&quot;]" class="px-5 py-2.5 bg-theme text-dc-bg text-[10px] font-black uppercase tracking-widest rounded-lg hover:opacity-90 transition-opacity flex items-center gap-2">
                <i data-lucide="list-ordered" class="w-4 h-4"></i> Go to League Table
              </button>
              <button data-click="TOC.schedule.openUserGuide" class="px-5 py-2.5 bg-dc-panel border border-dc-border text-dc-textBright text-[10px] font-bold uppercase tracking-widest rounded-lg hover:bg-white/5 transition-colors flex items-center gap-2">
                <i data-lucide="book-open" class="w-4 h-4"></i> Guide
              </button>
            </div>
          </div>`;
        }

        // Default: bracket/groups exist but matches not yet generated
        const what = hasGroups ? 'groups have been seeded' : 'bracket has been generated';
        const action = hasGroups ? 'Use the <strong class="text-theme">Generate Matches</strong> action in the Groups sub-tab to create round-robin fixtures.' : 'Bracket nodes exist but match records have not been created yet. Try resetting and regenerating the bracket.';
        return `
        <div class="flex flex-col items-center justify-center py-16 text-center max-w-lg mx-auto">
          <div class="w-16 h-16 rounded-2xl bg-dc-panel border border-dc-border flex items-center justify-center mb-6">
            <i data-lucide="calendar-clock" class="w-8 h-8 text-dc-warning/50"></i>
          </div>
          <h3 class="text-lg font-display font-black text-white mb-2">Structure Ready — No Matches Yet</h3>
          <p class="text-sm text-dc-text mb-6">Your ${what}. ${action}</p>
          <div class="flex gap-3">
            <button data-click="TOC.navigate" data-click-args="[&quot;brackets&quot;]" class="px-5 py-2.5 bg-theme text-dc-bg text-[10px] font-black uppercase tracking-widest rounded-lg hover:opacity-90 transition-opacity flex items-center gap-2">
              <i data-lucide="git-branch" class="w-4 h-4"></i> Go to Brackets
            </button>
            <button data-click="TOC.schedule.openUserGuide" class="px-5 py-2.5 bg-dc-panel border border-dc-border text-dc-textBright text-[10px] font-bold uppercase tracking-widest rounded-lg hover:bg-white/5 transition-colors flex items-center gap-2">
              <i data-lucide="book-open" class="w-4 h-4"></i> Guide
            </button>
          </div>
        </div>`;
      }

      // No matches and no bracket/groups — need to start from scratch
      return `
        <div class="flex flex-col items-center justify-center py-16 text-center max-w-lg mx-auto">
          <div class="w-16 h-16 rounded-2xl bg-dc-panel border border-dc-border flex items-center justify-center mb-6">
            <i data-lucide="calendar-x" class="w-8 h-8 text-dc-text/20"></i>
          </div>
          <h3 class="text-lg font-display font-black text-white mb-2">No Matches Yet</h3>
          <p class="text-sm text-dc-text mb-8">Matches are created when you generate brackets. Follow these steps:</p>

          <div class="w-full space-y-3 text-left mb-8">
            <div class="bg-dc-panel border border-dc-borderLight rounded-xl p-4 flex items-start gap-3">
              <span class="w-7 h-7 rounded-lg bg-theme/20 flex items-center justify-center text-xs font-black text-theme shrink-0">1</span>
              <div>
                <p class="text-xs font-bold text-white">Generate Brackets</p>
                <p class="text-[10px] text-dc-text mt-0.5">Go to the <strong class="text-theme">Brackets</strong> tab and generate groups/brackets from your registrations.</p>
              </div>
            </div>
            <div class="flex justify-center"><i data-lucide="chevron-down" class="w-4 h-4 text-dc-text/30"></i></div>
            <div class="bg-dc-panel border border-dc-borderLight rounded-xl p-4 flex items-start gap-3">
              <span class="w-7 h-7 rounded-lg bg-theme/20 flex items-center justify-center text-xs font-black text-theme shrink-0">2</span>
              <div>
                <p class="text-xs font-bold text-white">Auto-Schedule or Manual</p>
                <p class="text-[10px] text-dc-text mt-0.5">Come back here and use <strong class="text-theme">Auto-Schedule</strong> for automatic time assignment, or schedule each match manually.</p>
              </div>
            </div>
            <div class="flex justify-center"><i data-lucide="chevron-down" class="w-4 h-4 text-dc-text/30"></i></div>
            <div class="bg-dc-panel border border-dc-borderLight rounded-xl p-4 flex items-start gap-3">
              <span class="w-7 h-7 rounded-lg bg-theme/20 flex items-center justify-center text-xs font-black text-theme shrink-0">3</span>
              <div>
                <p class="text-xs font-bold text-white">Fine-Tune & Manage</p>
                <p class="text-[10px] text-dc-text mt-0.5">Use Bulk Shift, Add Break, and individual reschedule to perfect your tournament schedule.</p>
              </div>
            </div>
          </div>

          <div class="flex gap-3">
            <button data-click="TOC.navigate" data-click-args="[&quot;brackets&quot;]" class="px-5 py-2.5 bg-theme text-dc-bg text-[10px] font-black uppercase tracking-widest rounded-lg hover:opacity-90 transition-opacity flex items-center gap-2">
              <i data-lucide="git-branch" class="w-4 h-4"></i> Go to Brackets
            </button>
            <button data-click="TOC.schedule.openUserGuide" class="px-5 py-2.5 bg-dc-panel border border-dc-border text-dc-textBright text-[10px] font-bold uppercase tracking-widest rounded-lg hover:bg-white/5 transition-colors flex items-center gap-2">
              <i data-lucide="book-open" class="w-4 h-4"></i> Guide
            </button>
          </div>
        </div>`;
    }

    // Has matches but none match current filters
    return `
      <div class="flex flex-col items-center justify-center py-16 text-center">
        <div class="w-16 h-16 rounded-2xl bg-dc-panel border border-dc-border flex items-center justify-center mb-4">
          <i data-lucide="search-x" class="w-8 h-8 text-dc-text/20"></i>
        </div>
        <h3 class="text-lg font-bold text-white mb-2">No Matches Found</h3>
        <p class="text-sm text-dc-text mb-6">${total} match${total !== 1 ? 'es' : ''} exist but none match your current filters.</p>
        <div class="flex gap-3">
          <button data-click="TOC.schedule.clearFilters" class="px-4 py-2 bg-dc-panel border border-dc-border text-dc-textBright text-[10px] font-bold uppercase tracking-widest rounded-lg hover:bg-white/5 transition-colors flex items-center gap-1.5">
            <i data-lucide="filter-x" class="w-3.5 h-3.5"></i> Clear Filters
          </button>
          <button data-click="TOC.schedule.openAutoSchedule" class="px-4 py-2 bg-theme text-dc-bg text-[10px] font-black uppercase tracking-widest rounded-lg hover:opacity-90 transition-opacity flex items-center gap-1.5">
            <i data-lucide="sparkles" class="w-3.5 h-3.5"></i> Auto-Schedule
          </button>
        </div>
      </div>`;
  }

  /* ═══════════════════════════════════════════════════════════════
   *  Inline Reschedule
   * ═══════════════════════════════════════════════════════════════ */

  function canReschedule(m) {
    return m.state !== 'completed' && m.state !== 'forfeit' && m.state !== 'cancelled';
  }

  function buildLobbyUrl(matchId, isAdminView) {
    if (!matchId) return '';
    const base = '/tournaments/' + encodeURIComponent(slug) + '/matches/' + encodeURIComponent(String(matchId)) + '/room/';
    return isAdminView ? (base + '?admin=1') : base;
  }

  function openReschedule(matchId, currentTime) {
    let defaultVal = '';
    if (currentTime) {
      try {
        const d = new Date(currentTime);
        defaultVal = d.getFullYear() + '-' +
          String(d.getMonth() + 1).padStart(2, '0') + '-' +
          String(d.getDate()).padStart(2, '0') + 'T' +
          String(d.getHours()).padStart(2, '0') + ':' +
          String(d.getMinutes()).padStart(2, '0');
      } catch { /* ignore */ }
    }

    const html = `
      <div class="p-6 space-y-4">
        <div class="flex items-center gap-3 mb-1">
          <div class="w-8 h-8 rounded-lg bg-theme/10 flex items-center justify-center">
            <i data-lucide="calendar-clock" class="w-4 h-4 text-theme"></i>
          </div>
          <h3 class="font-display font-black text-lg text-white">Reschedule Match</h3>
        </div>
        <p class="text-[10px] text-dc-text">Change the scheduled time for this match.</p>
        <div>
          <label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">New Date & Time</label>
          <input id="rs-time" type="datetime-local" value="${defaultVal}" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2.5 text-white text-xs focus:border-theme outline-none">
        </div>
        <div class="flex gap-3">
          <button data-click="TOC.schedule.closeOverlay" data-click-args="[&quot;reschedule-overlay&quot;]" class="flex-1 py-2.5 bg-dc-panel border border-dc-border text-dc-textBright text-xs font-bold uppercase tracking-widest rounded-lg hover:bg-white/5 transition-colors">Cancel</button>
          <button data-click="TOC.schedule.confirmReschedule" data-click-args="[${matchId}]" class="flex-1 py-2.5 bg-theme text-dc-bg text-xs font-black uppercase tracking-widest rounded-lg hover:opacity-90 transition-opacity">Reschedule</button>
        </div>
      </div>`;
    showOverlay('reschedule-overlay', html);
  }

  async function confirmReschedule(matchId) {
    const val = $('#rs-time')?.value;
    if (!val) { toast('Please select a date and time', 'error'); return; }

    try {
      await API.post('schedule/' + matchId + '/reschedule/', {
        scheduled_time: new Date(val).toISOString(),
      });
      toast('Match rescheduled', 'success');
      closeOverlay('reschedule-overlay');
      refresh();
    } catch (e) {
      toast(e.message || 'Reschedule failed', 'error');
    }
  }

  /* ═══════════════════════════════════════════════════════════════
   *  Manual Schedule (Per-Match)
   * ═══════════════════════════════════════════════════════════════ */

  function openManualSchedule(matchId) {
    const allMatches = getAllMatches();
    const match = allMatches.find(m => m.id === matchId);
    const label = match ? 'M' + (match.match_number || '?') + ' — ' + _esc(match.participant1_name || 'TBD') + ' vs ' + _esc(match.participant2_name || 'TBD') : 'Match #' + matchId;

    // Default: tomorrow 10:00 AM or next full hour
    const now = new Date();
    now.setMinutes(0, 0, 0);
    now.setHours(now.getHours() + 1);
    const defaultVal = now.getFullYear() + '-' +
      String(now.getMonth() + 1).padStart(2, '0') + '-' +
      String(now.getDate()).padStart(2, '0') + 'T' +
      String(now.getHours()).padStart(2, '0') + ':' +
      String(now.getMinutes()).padStart(2, '0');

    const html = `
      <div class="p-6 space-y-5">
        <div class="flex items-center gap-3">
          <div class="w-10 h-10 rounded-xl bg-green-600/10 border border-green-600/20 flex items-center justify-center">
            <i data-lucide="calendar-plus" class="w-5 h-5 text-green-400"></i>
          </div>
          <div>
            <h3 class="font-display font-black text-lg text-white">Schedule Match</h3>
            <p class="text-[10px] text-dc-text font-mono">Manually set time for a specific match</p>
          </div>
        </div>
        <div class="bg-dc-panel border border-dc-borderLight rounded-lg p-3">
          <p class="text-[10px] text-white font-bold">${label}</p>
          ${match?.stage === 'knockout' && match?.bracket_round_label ? '<p class="text-[9px] text-amber-300 mt-0.5">' + _esc(match.bracket_round_label) + ' · Round ' + (match.round_number || '?') + '</p>' : match?.group_name ? '<p class="text-[9px] text-dc-text mt-0.5">Group: ' + _esc(match.group_name) + ' · Round ' + (match.round_number || '?') + '</p>' : ''}
        </div>
        <div>
          <label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Date & Time</label>
          <input id="ms-time" type="datetime-local" value="${defaultVal}" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2.5 text-white text-xs focus:border-theme outline-none">
        </div>
        <div>
          <label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Check-in Window (minutes before match)</label>
          <div class="relative">
            <input id="ms-checkin" type="number" value="15" min="0" max="120" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2.5 pr-12 text-white text-xs focus:border-theme outline-none">
            <span class="absolute right-3 top-1/2 -translate-y-1/2 text-[9px] text-dc-text">min</span>
          </div>
          <p class="text-[9px] text-dc-text/60 mt-1">Set to 0 to skip check-in deadline</p>
        </div>
        <div class="flex gap-3">
          <button data-click="TOC.schedule.closeOverlay" data-click-args="[&quot;manual-schedule-overlay&quot;]" class="flex-1 py-2.5 bg-dc-panel border border-dc-border text-dc-textBright text-xs font-bold uppercase tracking-widest rounded-lg hover:bg-white/5 transition-colors">Cancel</button>
          <button data-click="TOC.schedule.confirmManualSchedule" data-click-args="[${matchId}]" class="flex-1 py-2.5 bg-green-600 text-white text-xs font-black uppercase tracking-widest rounded-lg hover:bg-green-500 transition-colors flex items-center justify-center gap-2">
            <i data-lucide="calendar-check" class="w-4 h-4"></i> Schedule
          </button>
        </div>
      </div>`;

    showOverlay('manual-schedule-overlay', html);
  }

  async function confirmManualSchedule(matchId) {
    const val = $('#ms-time')?.value;
    if (!val) { toast('Please select a date and time', 'error'); return; }

    const payload = {
      scheduled_time: new Date(val).toISOString(),
    };
    const checkin = parseInt($('#ms-checkin')?.value);
    if (checkin > 0) payload.check_in_minutes = checkin;

    try {
      await API.post('schedule/' + matchId + '/manual/', payload);
      toast('Match scheduled successfully', 'success');
      closeOverlay('manual-schedule-overlay');
      refresh();
    } catch (e) {
      toast(e.message || 'Scheduling failed', 'error');
    }
  }

  /* ═══════════════════════════════════════════════════════════════
   *  ICS Calendar Export
   * ═══════════════════════════════════════════════════════════════ */

  function exportICS() {
    // Trigger browser download via anchor click
    const url = API.url('schedule/export.ics');
    const a = document.createElement('a');
    a.href = url;
    a.download = '';
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    toast('Downloading schedule as .ics calendar file…', 'success');
  }

  async function sendReminders() {
    const rawWindow = window.prompt('Send reminders for matches starting within how many minutes?', '45');
    if (rawWindow === null) return;

    const minutesAhead = parseInt(rawWindow, 10);
    if (!Number.isFinite(minutesAhead) || minutesAhead < 1 || minutesAhead > 240) {
      toast('Please enter a value between 1 and 240 minutes.', 'error');
      return;
    }

    const forceEmail = window.confirm('Send reminders via both in-app notifications and email?');

    try {
      const result = await API.post('schedule/send-reminders/', {
        minutes_ahead: minutesAhead,
        force_email: forceEmail,
      });
      toast(result?.message || 'Reminders sent', 'success');
    } catch (e) {
      toast(e.message || 'Failed to send reminders', 'error');
    }
  }

  async function openParticipantRescheduleSettings() {
    let settings = {
      allow_participant_rescheduling: false,
      deadline_minutes_before: 120,
    };

    try {
      const data = await API.get('schedule/participant-rescheduling/');
      if (data && typeof data === 'object') {
        settings = {
          allow_participant_rescheduling: !!data.allow_participant_rescheduling,
          deadline_minutes_before: parseInt(data.deadline_minutes_before, 10) || 120,
        };
      }
    } catch (e) {
      toast(e.message || 'Failed to load participant reschedule settings', 'error');
      return;
    }

    const html = `
      <div class="p-6 space-y-5">
        <div class="flex items-center gap-3">
          <div class="w-10 h-10 rounded-xl bg-dc-info/10 border border-dc-info/20 flex items-center justify-center">
            <i data-lucide="handshake" class="w-5 h-5 text-dc-info"></i>
          </div>
          <div>
            <h3 class="font-display font-black text-lg text-white">Participant Rescheduling</h3>
            <p class="text-[10px] text-dc-text font-mono">Configure team-vs-team negotiation window</p>
          </div>
        </div>

        <label class="flex items-start gap-3 cursor-pointer bg-dc-panel border border-dc-borderLight rounded-xl p-3">
          <input id="prs-enabled" type="checkbox" ${settings.allow_participant_rescheduling ? 'checked' : ''} class="mt-0.5 w-4 h-4 rounded bg-dc-bg border-dc-border accent-theme">
          <span>
            <span class="text-xs font-bold text-white block">Allow participant initiated reschedule proposals</span>
            <span class="text-[10px] text-dc-text">When enabled, each side can propose new times from the Hub and the opponent can accept/reject.</span>
          </span>
        </label>

        <div>
          <label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Proposal Deadline (minutes before match)</label>
          <div class="relative">
            <input id="prs-deadline-minutes" type="number" min="5" max="10080" value="${settings.deadline_minutes_before}" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2.5 pr-14 text-white text-xs focus:border-theme outline-none">
            <span class="absolute right-3 top-1/2 -translate-y-1/2 text-[9px] text-dc-text">minutes</span>
          </div>
          <p class="text-[9px] text-dc-text/60 mt-1">Example: 120 means participants can propose changes until 2 hours before kickoff.</p>
        </div>

        <div class="flex gap-3">
          <button data-click="TOC.schedule.closeOverlay" data-click-args="[&quot;participant-reschedule-settings-overlay&quot;]" class="flex-1 py-2.5 bg-dc-panel border border-dc-border text-dc-textBright text-xs font-bold uppercase tracking-widest rounded-lg hover:bg-white/5 transition-colors">Cancel</button>
          <button data-click="TOC.schedule.saveParticipantRescheduleSettings" data-busy-label="Saving…" class="flex-1 py-2.5 bg-theme text-dc-bg text-xs font-black uppercase tracking-widest rounded-lg hover:opacity-90 transition-opacity">Save Settings</button>
        </div>
      </div>`;

    showOverlay('participant-reschedule-settings-overlay', html);
  }

  async function saveParticipantRescheduleSettings() {
    const allow = !!$('#prs-enabled')?.checked;
    const rawDeadline = $('#prs-deadline-minutes')?.value;
    const deadlineMinutes = parseInt(rawDeadline, 10);

    if (!Number.isFinite(deadlineMinutes) || deadlineMinutes < 5 || deadlineMinutes > 10080) {
      toast('Deadline must be between 5 and 10080 minutes.', 'error');
      return;
    }

    try {
      await API.put('schedule/participant-rescheduling/', {
        allow_participant_rescheduling: allow,
        deadline_minutes_before: deadlineMinutes,
      });
      toast('Participant reschedule settings updated', 'success');
      closeOverlay('participant-reschedule-settings-overlay');
    } catch (e) {
      toast(e.message || 'Failed to update participant reschedule settings', 'error');
    }
  }

  /* ═══════════════════════════════════════════════════════════════
   *  User Guide / Help Panel
   * ═══════════════════════════════════════════════════════════════ */

  function openUserGuide() {
    const html = `
      <div class="p-6 space-y-5 max-h-[80vh] overflow-y-auto">
        <div class="flex items-center gap-3">
          <div class="w-10 h-10 rounded-xl bg-theme/10 border border-theme/20 flex items-center justify-center">
            <i data-lucide="book-open" class="w-5 h-5 text-theme"></i>
          </div>
          <div>
            <h3 class="font-display font-black text-lg text-white">Schedule Manager Guide</h3>
            <p class="text-[10px] text-dc-text font-mono">Everything you need to manage match times</p>
          </div>
        </div>

        <div class="space-y-4">
          <div class="bg-dc-panel border border-dc-borderLight rounded-xl p-4">
            <div class="flex items-center gap-2 mb-2">
              <span class="w-6 h-6 rounded-lg bg-theme/20 flex items-center justify-center text-[10px] font-black text-theme">1</span>
              <h4 class="text-sm font-bold text-white">Generate Brackets First</h4>
            </div>
            <p class="text-[10px] text-dc-text leading-relaxed">Before scheduling, go to the <strong class="text-white">Brackets</strong> tab and generate your groups/brackets. This creates the matches that need scheduling.</p>
          </div>

          <div class="bg-dc-panel border border-dc-borderLight rounded-xl p-4">
            <div class="flex items-center gap-2 mb-2">
              <span class="w-6 h-6 rounded-lg bg-theme/20 flex items-center justify-center text-[10px] font-black text-theme">2</span>
              <h4 class="text-sm font-bold text-white">Auto-Schedule (Recommended)</h4>
            </div>
            <p class="text-[10px] text-dc-text leading-relaxed">Click <strong class="text-theme">Auto-Schedule</strong> to automatically assign time slots. Configure match duration (default: 60min), break time between matches (15min), and round breaks (30min). The wizard shows a live preview of estimated duration.</p>
          </div>

          <div class="bg-dc-panel border border-dc-borderLight rounded-xl p-4">
            <div class="flex items-center gap-2 mb-2">
              <span class="w-6 h-6 rounded-lg bg-theme/20 flex items-center justify-center text-[10px] font-black text-theme">3</span>
              <h4 class="text-sm font-bold text-white">Manual Scheduling</h4>
            </div>
            <p class="text-[10px] text-dc-text leading-relaxed">Use the visible <strong class="text-white">Schedule</strong> or <strong class="text-white">Edit Time</strong> button on each match card/row to set a specific kickoff. You can also set a check-in window so players get notified before the match.</p>
          </div>

          <div class="bg-dc-panel border border-dc-borderLight rounded-xl p-4">
            <div class="flex items-center gap-2 mb-2">
              <span class="w-6 h-6 rounded-lg bg-theme/20 flex items-center justify-center text-[10px] font-black text-theme">4</span>
              <h4 class="text-sm font-bold text-white">Fine-Tune</h4>
            </div>
            <p class="text-[10px] text-dc-text leading-relaxed">Use <strong class="text-dc-warning">Bulk Shift</strong> to move all matches forward or backward. Use <strong class="text-purple-400">Add Break</strong> to insert pauses between rounds (e.g., lunch breaks). Reschedule individual matches by clicking the clock icon.</p>
          </div>

          <div class="bg-dc-panel border border-dc-borderLight rounded-xl p-4">
            <div class="flex items-center gap-2 mb-2">
              <span class="w-6 h-6 rounded-lg bg-theme/20 flex items-center justify-center text-[10px] font-black text-theme">5</span>
              <h4 class="text-sm font-bold text-white">Views & Filters</h4>
            </div>
            <p class="text-[10px] text-dc-text leading-relaxed">Switch between <strong class="text-white">Timeline</strong> (round-based), <strong class="text-white">List</strong> (table with sorting), and <strong class="text-white">Calendar</strong> (day grid) views. Use filters to narrow by group, round, state, or date range. <span class="text-dc-info">Keyboard: Ctrl+1/2/3</span> for views, <span class="text-dc-info">R</span> to refresh.</p>
          </div>

          <div class="bg-dc-info/5 border border-dc-info/20 rounded-lg p-3">
            <p class="text-[9px] text-dc-info font-bold uppercase tracking-widest mb-1"><i data-lucide="lightbulb" class="w-3 h-3 inline mr-1"></i> Pro Tips</p>
            <ul class="text-[10px] text-dc-text space-y-1 ml-4 list-disc">
              <li>Red-bordered matches indicate <strong class="text-dc-danger">scheduling conflicts</strong> (overlapping times)</li>
              <li>Use "Reschedule existing" in Auto-Schedule to completely rebuild the schedule</li>
              <li>Set concurrent matches > 1 if you have multiple game stations/servers</li>
              <li>Check-in deadlines auto-notify players before their match time</li>
            </ul>
          </div>
        </div>

        <button data-click="TOC.schedule.closeOverlay" data-click-args="[&quot;user-guide-overlay&quot;]" class="w-full py-2.5 bg-dc-panel border border-dc-border text-dc-textBright text-xs font-bold uppercase tracking-widest rounded-lg hover:bg-white/5 transition-colors">Got it</button>
      </div>`;

    showOverlay('user-guide-overlay', html);
  }

  /* ═══════════════════════════════════════════════════════════════
   *  Auto-Schedule (Enhanced with Smart Defaults)
   * ═══════════════════════════════════════════════════════════════ */

  function knockoutPhases() {
    return (state.data?.phases || []).filter(p => p.stage === 'knockout');
  }

  function openAutoSchedule() {
    if ((state.data?.phases || []).length) { openFixturePlanner(); return; }
    openAutoScheduleClassic();
  }

  function openAutoScheduleClassic() {
    closeFixturePlanner();
    const trigger = document.activeElement;
    const matches = getAllMatches();
    const tz = window.TOC_CONFIG?.tournamentTimezone || 'Asia/Dhaka';
    const tocCfg = window.TOC_CONFIG || {};
    const gameCat = String(tocCfg.gameCategory || '').toLowerCase();
    const gameSlug = String(tocCfg.gameSlug || '').toLowerCase();
    const isFootball = gameCat.includes('sports') || gameSlug.includes('football') || gameSlug.includes('fc');
    const isTactical = gameCat.includes('fps') || gameCat.includes('moba');
    const defaultMatchLen = isFootball ? 20 : (isTactical ? 45 : 30);

    const tomorrow = new Date(Date.now() + 86400000);
    const dateParts = new Intl.DateTimeFormat('en', {timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit'})
      .formatToParts(tomorrow);
    const part = type => dateParts.find(item => item.type === type).value;
    const defaultStart = `${part('year')}-${part('month')}-${part('day')}T21:00`;
    const rounds = (state.data?.rounds || []).map(row => row.round).sort((a, b) => a - b);
    const days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
    const entrants = new Map();
    for (const match of matches) {
      if (match.participant1_id) entrants.set(match.participant1_id, match.participant1_name);
      if (match.participant2_id) entrants.set(match.participant2_id, match.participant2_name);
    }

    // Stage-wise breakdown for the organizer right pane
    const groupMatches = matches.filter(m => m.stage !== 'knockout' && !m.bracket_id);
    const koMatches = matches.filter(m => m.stage === 'knockout' || !!m.bracket_id);
    const unschedTotal = matches.filter(m => !m.scheduled_time && m.state !== 'cancelled').length;
    const isCrossPlayoff = !!tocCfg.playoffCrossGroup || (tocCfg.tournamentFormat === 'group_playoff' && groupMatches.length === 40);
    const stageBreakdownRows = isCrossPlayoff
      ? [
          { label: 'Group Stage (4×5 RR)', count: groupMatches.length || 40, generated: groupMatches.length },
          { label: 'Playoff Round (P1–P4)', count: 4, generated: koMatches.filter(m => m.round_number === 1).length },
          { label: 'Quarter-Finals', count: 4, generated: koMatches.filter(m => m.round_number === 2).length },
          { label: 'Semi-Finals & Final', count: 3, generated: koMatches.filter(m => (m.round_number || 0) >= 3).length },
        ]
      : [
          ...(groupMatches.length ? [{ label: 'Group Stage', count: groupMatches.length, generated: groupMatches.length }] : []),
          ...(koMatches.length ? [{ label: 'Knockout Bracket', count: koMatches.length, generated: koMatches.length }] : []),
        ];
    const projectedTotal = stageBreakdownRows.reduce((acc, r) => acc + r.count, 0) || matches.length;

    const SCHEDULE_PRESETS = {
      night_cup: {
        title: 'Night Cup (Overnight)',
        meta: '21:00–00:30 · 8/night · 2 at once',
        dailyStart: '21:00', dailyEnd: '00:30', cap: '8', concurrent: '2',
        duration: String(isFootball ? 20 : defaultMatchLen), brk: '5', roundBreak: '15',
        days: [0, 1, 2, 3, 4, 5, 6], startTime: '21:00',
      },
      evening_league: {
        title: 'Evening League',
        meta: '19:00–22:30 · 8/day · 2 at once',
        dailyStart: '19:00', dailyEnd: '22:30', cap: '8', concurrent: '2',
        duration: String(isFootball ? 25 : defaultMatchLen), brk: '5', roundBreak: '15',
        days: [0, 1, 2, 3, 4, 5, 6], startTime: '19:00',
      },
      weekend_marathon: {
        title: 'Weekend Series',
        meta: 'Fri–Sun · 15:00–23:00 · 4 at once',
        dailyStart: '15:00', dailyEnd: '23:00', cap: '16', concurrent: '4',
        duration: String(defaultMatchLen), brk: '5', roundBreak: '15',
        days: [4, 5, 6], startTime: '15:00',
      },
      single_day: {
        title: 'Single-Day Express',
        meta: '14:00–23:30 · No cap · 4 at once',
        dailyStart: '14:00', dailyEnd: '23:30', cap: '', concurrent: '4',
        duration: String(isFootball ? 15 : defaultMatchLen), brk: '5', roundBreak: '10',
        days: [0, 1, 2, 3, 4, 5, 6], startTime: '14:00',
      },
    };

    const dialog = document.createElement('dialog');
    dialog.id = 'auto-schedule-overlay';
    dialog.className = 'toc-schedule-wizard';
    dialog.setAttribute('aria-labelledby', 'as-title');
    dialog.innerHTML = `
      <form>
        <header class="toc-schedule-head">
          <div><h2 id="as-title">Auto-schedule fixtures</h2><p>Times shown in ${_esc(tz)} · Supports overnight windows past midnight.</p></div>
          <button type="button" data-as-close aria-label="Close scheduling wizard">×</button>
        </header>
        <div class="toc-schedule-body">
          <div class="toc-schedule-settings">
          <h3 class="toc-schedule-pane-title">Esports schedule presets</h3>
          <div class="toc-sched-presets" role="group" aria-label="Schedule presets">
            ${Object.entries(SCHEDULE_PRESETS).map(([key, preset]) => `
              <button type="button" class="toc-sched-preset-btn" data-as-preset="${key}">
                <strong>${_esc(preset.title)}</strong>
                <span>${_esc(preset.meta)}</span>
              </button>
            `).join('')}
          </div>
          <label>First available kickoff<input id="as-start" type="datetime-local" value="${defaultStart}" required></label>
          <fieldset class="toc-schedule-block">
            <legend>Matchdays &amp; daily window</legend>
            <div id="as-matchdays" class="toc-schedule-days">
              ${days.map((day, index) => `<label>
                <input type="checkbox" name="matchdays" value="${index}" checked>
                <span aria-hidden="true">${day.slice(0, 3)}</span><span class="sr-only">${day}</span>
              </label>`).join('')}
            </div>
            <div class="toc-schedule-grid">
              <label>Daily start<input id="as-daily-start" type="time" value="21:00"></label>
              <label>Daily end (can cross 12 AM)<input id="as-daily-end" type="time" value="00:30"></label>
              <label>Matches per day<input id="as-daily-cap" type="number" min="1" value="8" placeholder="No limit"></label>
              <label>Concurrent matches<input id="as-concurrent" type="number" value="${matches.length > 16 ? 2 : 1}" min="1" max="32" required></label>
            </div>
          </fieldset>
          <fieldset class="toc-schedule-block">
            <legend>Fixture timing</legend>
            <div class="toc-schedule-grid">
              <label>Match length (min)<input id="as-duration" type="number" value="${defaultMatchLen}" min="5" required></label>
              <label>Break between matches (min)<input id="as-break" type="number" value="5" min="0" required></label>
              <label>Break between rounds (min)<input id="as-round-break" type="number" value="15" min="0" required></label>
              <label>Round<select id="as-round"><option value="">All rounds</option>
                ${rounds.map(round => `<option value="${Number(round)}">Round ${Number(round)}</option>`).join('')}
              </select></label>
            </div>
          </fieldset>
          <details class="toc-schedule-block">
            <summary>Participant availability</summary>
            <label>Unavailable participant<select id="as-unavailable-player"><option value="">None</option></select></label>
            <div class="toc-schedule-grid">
              <label>From<input type="datetime-local" id="as-unavailable-from"></label>
              <label>Until<input type="datetime-local" id="as-unavailable-until"></label>
            </div>
          </details>
          <label class="toc-schedule-check"><input id="as-reschedule-existing" type="checkbox"> Include already scheduled fixtures</label>
          <label class="toc-schedule-check"><input id="as-notify" type="checkbox" checked> Notify participants when published</label>
          </div>
          <aside class="toc-schedule-preview-pane" aria-label="Schedule review">
          <h3 class="toc-schedule-pane-title">Stage match summary &amp; preview</h3>
          <div class="toc-sched-summary-card">
            <div class="toc-sched-summary-head">
              <span>Tournament Match Load</span>
              <strong>${matches.length}${projectedTotal > matches.length ? ' / ' + projectedTotal : ''} fixtures</strong>
            </div>
            <div class="toc-sched-summary-rows">
              ${stageBreakdownRows.map(row => `
                <div class="toc-sched-summary-row">
                  <span>${_esc(row.label)}</span>
                  <span>${row.generated ? row.generated + ' ready' : 'Pending'}${row.count !== row.generated ? ' · ' + row.count + ' planned' : ''}</span>
                </div>
              `).join('') || `<div class="toc-sched-summary-row"><span>All active fixtures</span><span>${matches.length} ready</span></div>`}
            </div>
            <div class="toc-sched-summary-meta">
              <span>Unscheduled now: <strong>${unschedTotal}</strong></span>
              <span id="as-capacity-summary">Calculating window…</span>
            </div>
          </div>
          <p class="toc-schedule-status" role="status">${matches.length ? 'Review stage load & click Preview fixtures to generate slots.' : 'Generate fixtures before scheduling.'}</p>
          <div id="as-server-plan" class="toc-schedule-plan" aria-label="Schedule preview" tabindex="-1" hidden></div>
          </aside>
        </div>
        <footer class="toc-schedule-actions">
          <button type="button" data-as-close>Cancel</button>
          <button id="as-submit" type="submit"${matches.length ? '' : ' disabled'}>Preview fixtures</button>
        </footer>
      </form>`;

    (document.querySelector('.toc-workspace') || document.body).append(dialog);
    const field = id => dialog.querySelector(id);
    const form = field('form');
    const button = field('#as-submit');
    const plan = field('#as-server-plan');
    const status = field('[role="status"]');
    const capSummaryEl = field('#as-capacity-summary');
    let preview = null;
    let changes = 0;
    for (const [id, name] of entrants) field('#as-unavailable-player').add(new Option(name || String(id), id));

    function updateCapacityEstimate() {
      if (!capSummaryEl) return;
      const ds = field('#as-daily-start')?.value;
      const de = field('#as-daily-end')?.value;
      const dur = Math.max(5, Number(field('#as-duration')?.value || 20));
      const brk = Math.max(0, Number(field('#as-break')?.value || 5));
      const conc = Math.max(1, Number(field('#as-concurrent')?.value || 1));
      const cap = Number(field('#as-daily-cap')?.value || 0);
      const resched = !!field('#as-reschedule-existing')?.checked;
      const roundVal = field('#as-round')?.value;
      const targetCount = matches.filter(m => {
        if (m.state === 'cancelled') return false;
        if (roundVal && String(m.round_number) !== String(roundVal)) return false;
        return resched ? true : !m.scheduled_time;
      }).length;

      if (ds && de) {
        const [sh, sm] = ds.split(':').map(Number);
        const [eh, em] = de.split(':').map(Number);
        const startMin = sh * 60 + sm;
        const endMinRaw = eh * 60 + em;
        if (startMin === endMinRaw) {
          capSummaryEl.textContent = 'Window start & end cannot match';
          return;
        }
        const overnight = endMinRaw < startMin;
        const totalMin = (overnight ? 1440 : 0) + endMinRaw - startMin;
        const hrs = Math.floor(totalMin / 60);
        const mins = totalMin % 60;
        const slotsInWin = Math.max(0, Math.floor((totalMin + brk) / (dur + brk))) * conc;
        const perNight = cap > 0 ? Math.min(cap, slotsInWin) : slotsInWin;
        const nightsNeeded = perNight > 0 && targetCount > 0 ? Math.ceil(targetCount / perNight) : 0;
        capSummaryEl.textContent = `${hrs}h${mins ? ' ' + mins + 'm' : ''}${overnight ? ' overnight' : ''} · ${perNight}/day · ~${nightsNeeded || 1} day${nightsNeeded === 1 ? '' : 's'} for ${targetCount} matches`;
      } else {
        capSummaryEl.textContent = `Target queue: ${targetCount} match${targetCount === 1 ? '' : 'es'}`;
      }
    }

    dialog.querySelectorAll('[data-as-preset]').forEach(presetBtn => {
      presetBtn.addEventListener('click', () => {
        const p = SCHEDULE_PRESETS[presetBtn.dataset.asPreset];
        if (!p) return;
        dialog.querySelectorAll('[data-as-preset]').forEach(b => b.classList.toggle('is-active', b === presetBtn));
        field('#as-daily-start').value = p.dailyStart;
        field('#as-daily-end').value = p.dailyEnd;
        field('#as-daily-cap').value = p.cap;
        field('#as-concurrent').value = p.concurrent;
        field('#as-duration').value = p.duration;
        field('#as-break').value = p.brk;
        field('#as-round-break').value = p.roundBreak;
        field('#as-start').value = valueDate(field('#as-start').value) + 'T' + p.startTime;
        const daySet = new Set(p.days);
        dialog.querySelectorAll('#as-matchdays input[type="checkbox"]').forEach(cb => {
          cb.checked = daySet.has(Number(cb.value));
        });
        form.dispatchEvent(new Event('input', {bubbles:true}));
        status.textContent = `${p.title} preset applied. Click Preview fixtures to generate slots.`;
      });
    });
    function valueDate(value) { return (value || defaultStart).split('T')[0]; }
    form.addEventListener('input', () => {
      changes += 1;
      updateCapacityEstimate();
      if (!preview) return;
      preview = null;
      plan.hidden = true;
      button.textContent = 'Preview fixtures';
      status.textContent = 'Settings changed. Preview the updated schedule.';
    });
    updateCapacityEstimate();
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (button.disabled) return;
      const value = id => field(id).value;
      const matchdays = new FormData(form).getAll('matchdays').map(Number);
      if (!matchdays.length) { status.textContent = 'Select at least one matchday.'; field('#as-matchdays input').focus(); return; }
      const notify = field('#as-notify').checked;
      const payload = {
        start_time: value('#as-start'),
        match_duration_minutes: Number(value('#as-duration')),
        break_minutes: Number(value('#as-break')),
        max_concurrent: Number(value('#as-concurrent')),
        round_break_minutes: Number(value('#as-round-break')),
        reschedule_existing: field('#as-reschedule-existing').checked,
        notify_participants: notify,
        force_email: notify,
        matchdays,
      };
      if (value('#as-round')) payload.round_number = Number(value('#as-round'));
      if (value('#as-daily-start')) payload.daily_start = value('#as-daily-start');
      if (value('#as-daily-end')) payload.daily_end = value('#as-daily-end');
      if (value('#as-daily-cap')) payload.matches_per_day = Number(value('#as-daily-cap'));
      if (value('#as-unavailable-player')) {
        const from = value('#as-unavailable-from'), until = value('#as-unavailable-until');
        if (!from || !until || from >= until) { status.textContent = 'Choose a valid unavailable window.'; field('#as-unavailable-from').focus(); return; }
        payload.unavailable = [{participant_id: Number(value('#as-unavailable-player')), starts_at: from, ends_at: until}];
      }
      const publish = Boolean(preview);
      const revision = changes;
      button.disabled = true;
      status.textContent = publish ? 'Publishing schedule…' : 'Checking fixture availability…';
      const requestPlan = preview;
      try {
        const result = await API.post('schedule/auto-generate/', {
          ...payload, preview: !publish, ...(publish ? {plan_id: requestPlan.id} : {}),
        });
        if (publish) {
          toast(result.message, 'success');
          if (dialog.open) dialog.close();
          refresh();
          return;
        }
        if (!dialog.open) return;
        if (revision !== changes) { status.textContent = 'Settings changed. Preview the updated schedule.'; return; }
        status.textContent = result.message;
        plan.replaceChildren();
        const date = new Intl.DateTimeFormat(undefined, {timeZone: tz, weekday: 'short', month: 'short', day: 'numeric'});
        const time = new Intl.DateTimeFormat(undefined, {timeZone: tz, hour: 'numeric', minute: '2-digit'});
        let currentDay, list;
        for (const fixture of result.matches || []) {
          const starts = new Date(fixture.scheduled_time);
          const day = date.format(starts);
          if (day !== currentDay) {
            const heading = document.createElement('h3');
            heading.textContent = day;
            list = document.createElement('ol');
            plan.append(heading, list);
            currentDay = day;
          }
          const item = document.createElement('li');
          const kickoff = document.createElement('time');
          kickoff.dateTime = fixture.scheduled_time;
          kickoff.textContent = time.format(starts);
          const pairing = document.createElement('span');
          pairing.textContent = `${fixture.participant1} vs ${fixture.participant2}`;
          item.append(kickoff, pairing);
          list.append(item);
        }
        plan.hidden = !result.scheduled;
        preview = result.scheduled ? {id: result.plan_id} : null;
        button.textContent = preview ? 'Publish schedule' : 'Preview fixtures';
        if (preview) plan.focus();
      } catch (error) {
        preview = null;
        plan.hidden = true;
        button.textContent = 'Preview fixtures';
        status.textContent = error.message || 'Could not prepare the schedule.';
      } finally {
        button.disabled = false;
      }
    });

    dialog.querySelectorAll('[data-as-close]').forEach(control => control.addEventListener('click', () => dialog.close()));
    dialog.addEventListener('close', () => { dialog.remove(); trigger?.focus(); }, {once: true});
    dialog.showModal();
  }

  /* ═══════════════════════════════════════════════════════════════
   *  Bulk Shift (Enhanced)
   * ═══════════════════════════════════════════════════════════════ */

  function openBulkShift() {
    const rounds = (state.data?.rounds || []).map(r => r.round).sort((a, b) => a - b);
    const roundOptions = rounds.map(rn => '<option value="' + rn + '">Round ' + rn + '</option>').join('');

    const html = `
      <div class="p-6 space-y-5">
        <div class="flex items-center gap-3">
          <div class="w-10 h-10 rounded-xl bg-dc-warning/10 border border-dc-warning/20 flex items-center justify-center">
            <i data-lucide="clock" class="w-5 h-5 text-dc-warning"></i>
          </div>
          <div>
            <h3 class="font-display font-black text-lg text-white">Bulk Shift Schedule</h3>
            <p class="text-[10px] text-dc-text font-mono">Move matches forward or backward in time</p>
          </div>
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Minutes to Shift</label>
            <input id="bs-minutes" type="number" value="30" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2.5 text-white text-xs focus:border-theme outline-none" placeholder="e.g. 30 or -30">
            <p class="text-[9px] text-dc-text/60 mt-1">Positive = forward, negative = backward</p>
          </div>
          <div>
            <label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Apply To</label>
            <select id="bs-round" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2.5 text-white text-xs focus:border-theme outline-none">
              <option value="">All Rounds</option>
              ${roundOptions}
            </select>
          </div>
        </div>
        <div class="flex gap-3">
          <button data-click="TOC.schedule.closeOverlay" data-click-args="[&quot;bulk-shift-overlay&quot;]" class="flex-1 py-2.5 bg-dc-panel border border-dc-border text-dc-textBright text-xs font-bold uppercase tracking-widest rounded-lg hover:bg-white/5 transition-colors">Cancel</button>
          <button data-click="TOC.schedule.confirmBulkShift" class="flex-1 py-2.5 bg-dc-warning text-dc-bg text-xs font-black uppercase tracking-widest rounded-lg hover:opacity-90 transition-opacity flex items-center justify-center gap-2">
            <i data-lucide="clock" class="w-4 h-4"></i> Apply Shift
          </button>
        </div>
      </div>`;

    showOverlay('bulk-shift-overlay', html);
  }

  async function submitScheduleAdjustment(button, endpoint, payload) {
    if (button.disabled) return null;
    const operationId = button.dataset.operationId ||= Array.from(
      crypto.getRandomValues(new Uint8Array(16)), value => value.toString(16).padStart(2, '0'),
    ).join('');
    button.disabled = true;
    try {
      return await API.post(endpoint, { ...payload, operation_id: operationId });
    } finally {
      button.disabled = false;
    }
  }

  async function confirmBulkShift() {
    const minutes = parseInt($('#bs-minutes')?.value);
    if (!minutes) { toast('Minutes required', 'error'); return; }
    const payload = { shift_minutes: minutes };
    const roundVal = $('#bs-round')?.value;
    if (roundVal) payload.round_number = parseInt(roundVal);

    try {
      const result = await submitScheduleAdjustment(
        document.querySelector('[data-click="TOC.schedule.confirmBulkShift"]'), 'schedule/bulk-shift/', payload,
      );
      if (!result) return;
      toast((result.shifted || 0) + ' matches shifted ' + (minutes > 0 ? '+' : '') + minutes + 'min', 'success');
      closeOverlay('bulk-shift-overlay');
      refresh();
    } catch (e) {
      toast(e.message || 'Shift failed', 'error');
    }
  }

  /* ═══════════════════════════════════════════════════════════════
   *  Add Break (Enhanced)
   * ═══════════════════════════════════════════════════════════════ */

  function openAddBreak() {
    const rounds = (state.data?.rounds || []).map(r => r.round).sort((a, b) => a - b);
    const roundOptions = rounds.map(rn => '<option value="' + rn + '" ' + (rn === 1 ? 'selected' : '') + '>After Round ' + rn + '</option>').join('');

    const html = `
      <div class="p-6 space-y-5">
        <div class="flex items-center gap-3">
          <div class="w-10 h-10 rounded-xl bg-purple-600/10 border border-purple-600/20 flex items-center justify-center">
            <i data-lucide="coffee" class="w-5 h-5 text-purple-400"></i>
          </div>
          <div>
            <h3 class="font-display font-black text-lg text-white">Insert Break</h3>
            <p class="text-[10px] text-dc-text font-mono">Add a break between rounds</p>
          </div>
        </div>
        <p class="text-[10px] text-dc-text/80">All matches after the selected round will be shifted forward by the break duration.</p>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Insert Break</label>
            <select id="ab-round" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2.5 text-white text-xs focus:border-theme outline-none">
              ${roundOptions}
            </select>
          </div>
          <div>
            <label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Duration (min)</label>
            <input id="ab-minutes" type="number" value="30" min="5" max="480" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2.5 text-white text-xs focus:border-theme outline-none">
          </div>
        </div>
        <div>
          <label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Label</label>
          <input id="ab-label" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2.5 text-white text-xs focus:border-theme outline-none" value="Break" placeholder="e.g. Lunch Break, Halftime">
        </div>
        <div class="flex gap-3">
          <button data-click="TOC.schedule.closeOverlay" data-click-args="[&quot;add-break-overlay&quot;]" class="flex-1 py-2.5 bg-dc-panel border border-dc-border text-dc-textBright text-xs font-bold uppercase tracking-widest rounded-lg hover:bg-white/5 transition-colors">Cancel</button>
          <button data-click="TOC.schedule.confirmAddBreak" class="flex-1 py-2.5 bg-purple-600 text-white text-xs font-black uppercase tracking-widest rounded-lg hover:bg-purple-500 transition-colors flex items-center justify-center gap-2">
            <i data-lucide="coffee" class="w-4 h-4"></i> Insert Break
          </button>
        </div>
      </div>`;

    showOverlay('add-break-overlay', html);
  }

  async function confirmAddBreak() {
    try {
      const result = await submitScheduleAdjustment(
        document.querySelector('[data-click="TOC.schedule.confirmAddBreak"]'), 'schedule/add-break/', {
        after_round: parseInt($('#ab-round')?.value) || 1,
        break_minutes: parseInt($('#ab-minutes')?.value) || 30,
        label: $('#ab-label')?.value?.trim() || 'Break',
      });
      if (!result) return;
      toast('Break inserted — ' + (result.matches_shifted || 0) + ' matches shifted', 'success');
      closeOverlay('add-break-overlay');
      refresh();
    } catch (e) {
      toast(e.message || 'Failed to insert break', 'error');
    }
  }

  /* ═══════════════════════════════════════════════════════════════
   *  Overlay / Modal Helpers
   * ═══════════════════════════════════════════════════════════════ */


  /* ═══════════════════════════════════════════════════════════════
   *  Smart scheduler: every stage that still needs times on one board.
   *  Tick matches (or whole rounds), auto-fill them with a start, a gap,
   *  how many play at once and when the next round starts, adjust any
   *  card by hand, then save once. Times are in the tournament's zone.
   * ═══════════════════════════════════════════════════════════════ */

  const OPEN_STATES = ['scheduled', 'check_in', 'ready'];

  function tournamentZone() {
    return window.TOC_CONFIG?.tournamentTimezone || 'Asia/Dhaka';
  }

  function zoneParts(iso) {
    if (!iso) return { date: '', time: '' };
    const d = new Date(iso);
    if (isNaN(d)) return { date: '', time: '' };
    const parts = {};
    new Intl.DateTimeFormat('en-CA', { timeZone: tournamentZone(), year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
      .formatToParts(d).forEach(p => { parts[p.type] = p.value; });
    return { date: `${parts.year}-${parts.month}-${parts.day}`, time: `${parts.hour}:${parts.minute}` };
  }

  function zoneLabel(iso) {
    if (!iso) return '';
    return new Date(iso).toLocaleString(undefined, { timeZone: tournamentZone(), weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' });
  }

  function addMinutes(date, time, minutes) {
    // Wall-clock arithmetic on 'YYYY-MM-DD' + 'HH:MM' in the tournament's zone.
    const [y, mo, d] = date.split('-').map(Number);
    const [h, mi] = time.split(':').map(Number);
    const t = new Date(Date.UTC(y, mo - 1, d, h, mi + minutes));
    const pad = n => String(n).padStart(2, '0');
    return { date: `${t.getUTCFullYear()}-${pad(t.getUTCMonth() + 1)}-${pad(t.getUTCDate())}`, time: `${pad(t.getUTCHours())}:${pad(t.getUTCMinutes())}` };
  }

  function codeNumber(code) {
    const m = /(\d+)$/.exec(code || '');
    return m ? parseInt(m[1], 10) : 0;
  }

  function plannerPhases() {
    // Knockout rounds always (the fixture reads top to bottom); other stages only while they still need times.
    return (state.data?.phases || []).filter(p => p.stage === 'knockout' || p.status !== 'done');
  }

  function fixtureColumns() {
    const all = getAllMatches();
    const slots = state.data?.planned_slots || [];
    return plannerPhases().map(p => {
      const items = all.filter(m => m.phase_key === p.key).map(m => {
        const locked = !OPEN_STATES.includes(m.state);
        return {
          ref: 'm' + m.id, payload: { match_id: m.id }, code: m.code || ('M' + m.match_number),
          a: m.side_a || m.participant1_name || 'TBD', b: m.side_b || m.participant2_name || 'TBD',
          group: p.stage === 'knockout' ? '' : (m.group_name || ''),
          iso: m.scheduled_time, locked, state: m.state,
          score: locked && m.state !== 'live' ? `${m.participant1_score ?? 0}–${m.participant2_score ?? 0}` : '',
        };
      }).concat(slots.filter(x => x.phase_key === p.key).map(x => ({
        ref: 'n' + x.node_id, payload: { node_id: x.node_id }, code: x.code, a: x.side_a, b: x.side_b, group: '',
        iso: x.planned_time, locked: false, state: 'waiting', score: '',
      })));
      if (p.stage === 'knockout') items.sort((x, y) => codeNumber(x.code) - codeNumber(y.code));
      return { phase: p, items };
    });
  }

  function fixtureCard(it) {
    const v = zoneParts(it.iso);
    const status = it.state === 'live' ? '<span class="toc-fx-tag is-live">Live</span>'
      : it.locked ? `<span class="toc-fx-tag is-done">${_esc(it.score || 'Played')}</span>`
      : it.state === 'waiting' ? '<span class="toc-fx-tag">Waiting</span>' : '<span class="toc-fx-tag is-ready">Ready</span>';
    const pick = it.locked ? '' : `<input type="checkbox" class="toc-fx-pick" data-fx-pick="${it.ref}" aria-label="Select ${_esc(it.code)}">`;
    const when = it.locked
      ? `<p class="toc-fx-when">${_esc(zoneLabel(it.iso) || 'No time')}</p>`
      : `<div class="toc-fx-inputs">
           <label><span class="sr-only">${_esc(it.code)} date</span><input type="date" data-fx-ref="${it.ref}" data-fx-part="date" value="${v.date}"></label>
           <label><span class="sr-only">${_esc(it.code)} time</span><input type="time" step="300" data-fx-ref="${it.ref}" data-fx-part="time" value="${v.time}"></label>
         </div>`;
    return `
      <div class="toc-fx-card${it.locked ? ' is-locked' : ''}" data-fx-card="${it.ref}">
        <div class="toc-fx-card__top">${pick}<b>${_esc(it.code)}</b>${it.group ? `<span class="toc-fx-group">${_esc(it.group)}</span>` : ''}${status}</div>
        <p class="toc-fx-side">${_esc(it.a)}</p>
        <p class="toc-fx-side">${_esc(it.b)}</p>
        ${when}
      </div>`;
  }

  function fixtureColumn(col) {
    const open = col.items.filter(it => !it.locked);
    const key = _esc(col.phase.key);
    return `
      <section class="toc-fx-col" data-fx-col="${key}" aria-label="${_esc(col.phase.label)}">
        <header class="toc-fx-col__h">
          <h4>${_esc(col.phase.label)}</h4>
          <span>${col.phase.done} of ${col.phase.total} played</span>
        </header>
        ${open.length ? `<label class="toc-fx-colpick"><input type="checkbox" data-fx-colpick="${key}"> Select ${open.length} open match${open.length !== 1 ? 'es' : ''}</label>` : '<p class="toc-fx-note">Every match in this round is played or live.</p>'}
        <div class="toc-fx-col__list">${col.items.map(fixtureCard).join('')}</div>
      </section>`;
  }

  function thirdPlaceBlock() {
    const t = state.data?.third_place;
    if (!t) return '';
    if (t.match_id) {
      const m = getAllMatches().find(x => x.id === t.match_id);
      if (m) {
        const locked = !OPEN_STATES.includes(m.state);
        return `<div class="toc-fx-third"><h5>Third place</h5>${fixtureCard({ ref: 'm' + m.id, payload: { match_id: m.id }, code: 'Third place', a: t.side_a, b: t.side_b, group: '', iso: m.scheduled_time, locked, state: m.state, score: locked && m.state !== 'live' ? `${m.participant1_score ?? 0}–${m.participant2_score ?? 0}` : '' })}</div>`;
      }
    }
    const on = state.fixture?.third ?? t.enabled;
    return `
      <div class="toc-fx-third">
        <label class="toc-fx-switch"><input type="checkbox" id="fx-third" ${on ? 'checked' : ''} data-change="TOC.schedule.toggleFixtureThird"> Third-place match</label>
        ${on ? fixtureCard({ ref: 'third', payload: { node_id: 'third' }, code: 'Third place', a: t.side_a, b: t.side_b, group: '', iso: t.planned_time, locked: false, state: 'waiting', score: '' }) : '<p class="toc-fx-note">Losers of the Semi-finals play for third. The match is created when both Semi-finals finish.</p>'}
      </div>`;
  }

  function defaultFillStart() {
    // The day after the last scheduled day, at that day's first kick-off (event nights keep their usual start).
    const timed = [];
    fixtureColumns().forEach(c => c.items.forEach(it => { if (it.iso) timed.push(zoneParts(it.iso)); }));
    if (!timed.length) {
      const d = new Date(Date.now() + 30 * 60000);
      d.setMinutes(d.getMinutes() < 30 ? 30 : 60, 0, 0);
      return zoneParts(d.toISOString());
    }
    const lastDay = timed.map(t => t.date).sort().pop();
    const first = timed.filter(t => t.date === lastDay).map(t => t.time).sort()[0];
    return addMinutes(lastDay, first, 24 * 60);
  }

  function openFixturePlanner() {
    const cols = fixtureColumns();
    if (!cols.length) { toast('Nothing to schedule yet: generate the matches first', 'error'); return; }
    state.fixture = state.fixture || { third: null, hidden: {} };
    state.fixture.hidden = state.fixture.hidden || {};
    // First open: hide finished rounds, so the board starts with the work left.
    if (!state.fixture.seeded) {
      cols.forEach(c => { if (c.phase.status === 'done') state.fixture.hidden[c.phase.key] = true; });
      state.fixture.seeded = true;
    }
    closeFixturePlanner();
    const visible = cols.filter(c => !state.fixture.hidden[c.phase.key]);
    const lastKo = [...visible].reverse().find(c => c.phase.stage === 'knockout');
    const body = visible.map(c => c === lastKo && /^ko:\d+$/.test(c.phase.key) && c.phase.label === 'Final'
      ? fixtureColumn(c).replace(/<\/section>\s*$/, thirdPlaceBlock() + '</section>')
      : fixtureColumn(c)).join('') || '<p class="toc-fx-note">Pick at least one stage above.</p>';
    const chips = cols.map(c => {
      const on = !state.fixture.hidden[c.phase.key];
      return `<button type="button" class="toc-fx-chip${on ? ' is-on' : ''}" aria-pressed="${on}" data-click="TOC.schedule.toggleFixturePhase" data-click-args="[&quot;${_esc(c.phase.key)}&quot;]">${_esc(c.phase.label)}<span>${c.phase.done}/${c.phase.total}</span></button>`;
    }).join('');
    const f = state.fixture.fill || Object.assign(defaultFillStart(), { gap: 30, together: 1, next: 'day', brk: 60 });
    const host = document.querySelector('.toc-workspace') || document.body;
    const el = document.createElement('div');
    el.id = 'fixture-planner';
    el.className = 'toc-fx';
    el.setAttribute('role', 'dialog');
    el.setAttribute('aria-modal', 'true');
    el.setAttribute('aria-labelledby', 'fx-title');
    el.innerHTML = `
      <div class="toc-fx__panel">
        <header class="toc-fx__head">
          <div>
            <h3 id="fx-title">Schedule matches</h3>
            <p>Times are ${_esc(tournamentZone())}. Played and live matches never move. Matches still waiting for winners keep their time and get it when they are created.</p>
          </div>
          <button type="button" class="toc-fx-close" data-click="TOC.schedule.closeFixturePlanner" aria-label="Close"><i data-lucide="x" class="w-5 h-5"></i></button>
        </header>
        <div class="toc-fx__tools">
          <div class="toc-fx-chips" role="group" aria-label="Stages shown">${chips}</div>
          <div class="toc-fx-auto" role="group" aria-label="Auto-fill">
            <label>First match<span class="toc-fx-pair"><input type="date" id="fx-a-date" value="${f.date}"><input type="time" step="300" id="fx-a-time" value="${f.time}"></span></label>
            <label>Minutes apart<input type="number" id="fx-a-gap" min="0" max="600" step="5" value="${f.gap}"></label>
            <label>At the same time<input type="number" id="fx-a-together" min="1" max="16" value="${f.together}"></label>
            <label>Next round starts<select id="fx-a-next">
              <option value="day" ${f.next === 'day' ? 'selected' : ''}>Next day, same time</option>
              <option value="break" ${f.next === 'break' ? 'selected' : ''}>After a break</option>
              <option value="same" ${f.next === 'same' ? 'selected' : ''}>Straight after</option>
            </select></label>
            <label class="toc-fx-brk" ${f.next === 'break' ? '' : 'hidden'}>Break (min)<input type="number" id="fx-a-brk" min="0" max="1440" step="5" value="${f.brk}"></label>
            <label class="toc-fx-switch"><input type="checkbox" id="fx-a-empty" ${f.onlyEmpty ? 'checked' : ''}> Only matches without a time</label>
            <button type="button" class="toc-fx-btn is-accent" data-click="TOC.schedule.autoFillFixture"><span id="fx-a-label">Auto-fill all shown</span></button>
          </div>
        </div>
        <div class="toc-fx__board">${body}</div>
        <footer class="toc-fx__foot">
          <label class="toc-fx-switch"><input type="checkbox" id="fx-notify" checked> Notify players of new times</label>
          <span id="fx-dirty" class="toc-fx-dirty" aria-live="polite"></span>
          <button type="button" class="toc-fx-link" data-click="TOC.schedule.openAutoScheduleClassic">Classic auto-schedule</button>
          <button type="button" class="toc-fx-btn is-ghost" data-click="TOC.schedule.closeFixturePlanner">Cancel</button>
          <button type="button" class="toc-fx-btn is-primary" id="fx-save" data-click="TOC.schedule.saveFixture" data-busy-label="Saving…">Save schedule</button>
        </footer>
      </div>`;
    host.appendChild(el);
    el.addEventListener('input', onFixtureInput);
    el.addEventListener('change', onFixtureInput);
    el.addEventListener('keydown', e => { if (e.key === 'Escape') closeFixturePlanner(); });
    document.body.style.overflow = 'hidden';
    if (!state.fixture.initial) state.fixture.initial = collectFixture();
    markFixtureDirty();
    _reinitIcons();
    el.querySelector('.toc-fx-close')?.focus();
  }

  function onFixtureInput(e) {
    const t = e.target;
    if (t.matches?.('[data-fx-colpick]')) {
      document.querySelectorAll(`#fixture-planner [data-fx-col="${CSS.escape(t.dataset.fxColpick)}"] [data-fx-pick]`).forEach(c => { c.checked = t.checked; });
    }
    if (t.id === 'fx-a-next') {
      const brk = document.querySelector('#fixture-planner .toc-fx-brk');
      if (brk) brk.hidden = t.value !== 'break';
    }
    const picked = document.querySelectorAll('#fixture-planner [data-fx-pick]:checked').length;
    const label = document.getElementById('fx-a-label');
    if (label) label.textContent = picked ? `Auto-fill ${picked} selected` : 'Auto-fill all shown';
    markFixtureDirty();
  }

  function closeFixturePlanner() {
    const el = document.getElementById('fixture-planner');
    if (!el) return;
    el.remove();
    document.body.style.overflow = '';
  }

  function collectFixture() {
    const out = {};
    document.querySelectorAll('#fixture-planner [data-fx-ref]').forEach(inp => {
      const ref = inp.dataset.fxRef;
      out[ref] = out[ref] || { date: '', time: '' };
      out[ref][inp.dataset.fxPart] = inp.value;
    });
    return out;
  }

  function changedFixture() {
    const now = collectFixture();
    const before = state.fixture?.initial || {};
    const edits = state.fixture?.edits || {};
    const merged = Object.assign({}, edits, now);  // edits on stages hidden right now still count
    return Object.keys(merged).filter(ref => {
      const a = merged[ref], b = before[ref] || { date: '', time: '' };
      return a.date !== b.date || a.time !== b.time;
    }).map(ref => ({ ref, ...merged[ref] }));
  }

  function markFixtureDirty() {
    const n = changedFixture().length;
    const thirdChanged = state.fixture && state.fixture.third !== null && state.fixture.third !== undefined && state.fixture.third !== !!state.data?.third_place?.enabled;
    const label = document.getElementById('fx-dirty');
    if (label) label.textContent = n ? `${n} change${n !== 1 ? 's' : ''} not saved` : (thirdChanged ? 'Third-place change not saved' : 'No changes');
    const save = document.getElementById('fx-save');
    if (save) save.disabled = !n && !thirdChanged;
  }

  function rememberFixture() {
    // Keep typed times, ticks and auto-fill settings across a re-render.
    state.fixture.edits = Object.assign(state.fixture.edits || {}, collectFixture());
    state.fixture.picks = Array.from(document.querySelectorAll('#fixture-planner [data-fx-pick]:checked')).map(c => c.dataset.fxPick);
    const v = id => document.getElementById(id)?.value;
    if (document.getElementById('fx-a-date')) {
      state.fixture.fill = { date: v('fx-a-date'), time: v('fx-a-time'), gap: v('fx-a-gap'), together: v('fx-a-together'), next: v('fx-a-next'), brk: v('fx-a-brk'), onlyEmpty: !!document.getElementById('fx-a-empty')?.checked };
    }
  }

  function restoreFixture() {
    Object.entries(state.fixture.edits || {}).forEach(([ref, val]) => ['date', 'time'].forEach(part => {
      const inp = document.querySelector(`#fixture-planner [data-fx-ref="${ref}"][data-fx-part="${part}"]`);
      if (inp) inp.value = val[part];
    }));
    (state.fixture.picks || []).forEach(ref => {
      const c = document.querySelector(`#fixture-planner [data-fx-pick="${ref}"]`);
      if (c) c.checked = true;
    });
    onFixtureInput({ target: document.body });
  }

  function toggleFixturePhase(key) {
    rememberFixture();
    state.fixture.hidden[key] = !state.fixture.hidden[key];
    openFixturePlanner();
    restoreFixture();
  }

  function autoFillFixture() {
    const v = id => document.getElementById(id)?.value;
    const date = v('fx-a-date'), time = v('fx-a-time');
    if (!date || !time) { toast('Pick the day and time of the first match', 'error'); return; }
    const gap = Math.max(0, parseInt(v('fx-a-gap'), 10) || 0);
    const together = Math.max(1, parseInt(v('fx-a-together'), 10) || 1);
    const next = v('fx-a-next');
    const brk = Math.max(0, parseInt(v('fx-a-brk'), 10) || 0);
    const onlyEmpty = !!document.getElementById('fx-a-empty')?.checked;
    const picked = new Set(Array.from(document.querySelectorAll('#fixture-planner [data-fx-pick]:checked')).map(c => c.dataset.fxPick));
    const get = (ref, part) => document.querySelector(`#fixture-planner [data-fx-ref="${ref}"][data-fx-part="${part}"]`);
    let roundStart = { date, time };
    let filled = 0;
    fixtureColumns().filter(c => !state.fixture.hidden[c.phase.key]).forEach(col => {
      const targets = [];
      document.querySelectorAll(`#fixture-planner [data-fx-col="${CSS.escape(col.phase.key)}"] [data-fx-card]`).forEach(card => {
        const ref = card.dataset.fxCard;
        if (!get(ref, 'date')) return;  // locked
        if (picked.size && !picked.has(ref)) return;
        if (onlyEmpty && get(ref, 'date').value) return;
        targets.push(ref);
      });
      if (!targets.length) return;
      let last = roundStart;
      targets.forEach((ref, k) => {
        const t = addMinutes(roundStart.date, roundStart.time, gap * Math.floor(k / together));
        get(ref, 'date').value = t.date;
        get(ref, 'time').value = t.time;
        last = t;
        filled += 1;
      });
      // Where the next round begins.
      if (next === 'day') roundStart = addMinutes(roundStart.date, roundStart.time, 24 * 60);
      else roundStart = addMinutes(last.date, last.time, gap + (next === 'break' ? brk : 0));
    });
    if (!filled) { toast(picked.size ? 'The selected matches are already timed' : 'Nothing open to fill', 'info'); return; }
    toast(`${filled} match${filled !== 1 ? 'es' : ''} filled. Check the times, then Save schedule.`, 'success');
    markFixtureDirty();
  }

  function toggleFixtureThird() {
    rememberFixture();
    state.fixture.third = !!document.getElementById('fx-third')?.checked;
    openFixturePlanner();
    restoreFixture();
  }

  async function saveFixture() {
    rememberFixture();
    const changes = changedFixture();
    const refs = {};
    fixtureColumns().forEach(c => c.items.forEach(it => { refs[it.ref] = it.payload; }));
    const t = state.data?.third_place;
    if (t?.match_id) refs['m' + t.match_id] = { match_id: t.match_id };
    refs.third = { node_id: 'third' };
    const items = [];
    for (const c of changes) {
      if (!refs[c.ref]) continue;
      if ((c.date && !c.time) || (!c.date && c.time)) { toast('Each match needs both a day and a time', 'error'); return; }
      items.push({ ...refs[c.ref], scheduled_time: c.date ? `${c.date}T${c.time}` : null });
    }
    const body = { items, notify_participants: !!document.getElementById('fx-notify')?.checked };
    if (state.fixture?.third !== null && state.fixture?.third !== undefined) body.third_place = state.fixture.third;
    const btn = document.getElementById('fx-save');
    if (btn) { btn.disabled = true; btn.textContent = 'Saving…'; }
    try {
      const res = await API.post('schedule/plan-fixture/', body);
      toast(res?.message || 'Schedule saved', 'success');
      state.fixture = null;
      closeFixturePlanner();
      refresh({ force: true });
    } catch (e) {
      toast(e.message || 'Could not save the schedule', 'error');
      if (btn) { btn.disabled = false; btn.textContent = 'Save schedule'; }
    }
  }

  function showOverlay(id, innerHtml) {
    const existing = document.getElementById(id);
    if (existing) existing.remove();
    const modal = document.createElement('div');
    modal.id = id;
    modal.className = 'fixed inset-0 z-[110] flex items-start sm:items-center justify-center p-3 sm:p-5';
    modal.innerHTML = `
      <div class="absolute inset-0 bg-black/80 backdrop-blur-md" data-click="TOC.schedule.closeOverlay" data-click-args="['${id}']"></div>
      <div class="bg-dc-surface border border-dc-borderLight shadow-[0_20px_60px_rgba(0,0,0,0.8)] rounded-xl w-full max-w-3xl max-h-[90vh] relative z-10 overflow-hidden flex flex-col">
        <div class="h-1 w-full bg-theme"></div>
        <div class="min-h-0 overflow-y-auto">${innerHtml}</div>
      </div>`;
    document.body.appendChild(modal);
    _reinitIcons();
  }

  function closeOverlay(id) {
    document.getElementById(id)?.remove();
  }

  /* ═══════════════════════════════════════════════════════════════
   *  Utility Functions
   * ═══════════════════════════════════════════════════════════════ */

  function formatTime(iso) {
    if (!iso) return 'Not scheduled';
    try {
      const d = new Date(iso);
      return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) +
        ' ' + d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
    } catch { return iso; }
  }

  function getDuration(m) {
    if (!m.started_at || !m.completed_at) return '';
    try {
      const start = new Date(m.started_at);
      const end = new Date(m.completed_at);
      const mins = Math.round((end - start) / 60000);
      if (mins < 60) return mins + 'm';
      return Math.floor(mins / 60) + 'h ' + (mins % 60) + 'm';
    } catch { return ''; }
  }

  const TIME_UNIT_FACTORS = {
    minutes: 1,
    hours: 60,
    days: 1440,
  };

  function convertScheduleInputToMinutes(rawValue, rawUnit, fallbackMinutes, minMinutes) {
    const unit = TIME_UNIT_FACTORS[rawUnit] ? rawUnit : 'minutes';
    const factor = TIME_UNIT_FACTORS[unit];
    const parsed = Number.parseFloat(rawValue);
    if (!Number.isFinite(parsed)) return fallbackMinutes;
    const minutes = Math.round(parsed * factor);
    const minAllowed = Number.isFinite(minMinutes) ? minMinutes : 0;
    return Math.max(minAllowed, minutes);
  }

  function _setText(sel, val) { const el = $(sel); if (el) el.textContent = val; }

  function _reinitIcons() {
    if (typeof lucide !== 'undefined') {
      try { lucide.createIcons(); } catch { /* ignore */ }
    }
  }

  /* ═══════════════════════════════════════════════════════════════
   *  Keyboard Shortcuts
   * ═══════════════════════════════════════════════════════════════ */

  function handleKeyboard(e) {
    const panel = $('[data-tab-content="schedule"]');
    if (!panel || panel.classList.contains('hidden-view')) return;

    if (e.ctrlKey || e.metaKey) {
      if (e.key === '1') { e.preventDefault(); setViewMode('timeline'); }
      if (e.key === '2') { e.preventDefault(); setViewMode('list'); }
      if (e.key === '3') { e.preventDefault(); setViewMode('calendar'); }
    }

    if (e.key === 'r' && !e.ctrlKey && !e.metaKey && e.target.tagName !== 'INPUT' && e.target.tagName !== 'SELECT') {
      refresh();
    }
  }

  /* ═══════════════════════════════════════════════════════════════
   *  Debounce helper for search input
   * ═══════════════════════════════════════════════════════════════ */

  let _searchTimer = null;
  function debouncedSearch(value) {
    clearTimeout(_searchTimer);
    _searchTimer = setTimeout(() => updateFilter('search', value), 250);
  }

  /* ═══════════════════════════════════════════════════════════════
   *  Init & Public API
   * ═══════════════════════════════════════════════════════════════ */

  function init() {
    if (!_initialized) {
      document.addEventListener('keydown', handleKeyboard);
      document.addEventListener('visibilitychange', () => {
        if (!document.hidden && isScheduleTabActive() && !hasFreshCache()) {
          refresh({ silent: true });
        }
      });
      _initialized = true;
    }
    refresh();
    if (!autoRefreshTimer && !(window.TOC && TOC.isTerminalStatus && TOC.isTerminalStatus())) {
      autoRefreshTimer = setInterval(() => {
        if (!isScheduleTabActive()) return;
        refresh({ silent: true });
      }, AUTO_REFRESH_MS);
    }
  }

  window.TOC = window.TOC || {};
  window.TOC.schedule = {
    init,
    refresh,
    setViewMode,
    updateFilter,
    clearFilters,
    filterStage: filterScheduleStage,
    debouncedSearch,
    toggleSort,
    openAutoSchedule,
    openAutoScheduleClassic,
    openFixturePlanner,
    closeFixturePlanner,
    toggleFixturePhase,
    autoFillFixture,
    toggleFixtureThird,
    saveFixture,
    openBulkShift,
    confirmBulkShift,
    openAddBreak,
    confirmAddBreak,
    openReschedule,
    confirmReschedule,
    openManualSchedule,
    confirmManualSchedule,
    togglePhase,
    openPlanRound,
    confirmPlanRound,
    openPlanSlot,
    confirmPlanSlot,
    openUserGuide,
    openParticipantRescheduleSettings,
    saveParticipantRescheduleSettings,
    exportICS,
    sendReminders,
    closeOverlay,
  };

  document.addEventListener('toc:tab-changed', function (e) {
    if (e.detail?.tab === 'schedule') init();
  });
})();
