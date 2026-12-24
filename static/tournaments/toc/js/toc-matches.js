/**
 * TOC Matches Module — Sprint 26: Full Control Room Rebuild
 *
 * Left panel: scrollable match list with group pills, state/round/search filters.
 * Right panel: match detail with inline Score Editor, Evidence Viewer, Audit Trail.
 * Lobby info panel, check-in indicators, match room link.
 * Persistent action row with Medic controls + Confirm/Dispute/Reset.
 * Custom dispute modal (replaces prompt()), lobby editor overlay.
 * Full keyboard navigation & accessibility.
 * XSS protection on all user-generated content.
 *
 * Preserves Sprint 9 verify overlay as full-screen power-user mode.
 */
;(function () {
  'use strict';

  const API = window.TOC?.api;
  const slug = window.TOC?.slug;
  if (!API || !slug) return;

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => document.querySelectorAll(sel);

  /* --- XSS-safe HTML escaping ------------------------------ */
  const _escEl = document.createElement('div');
  function esc(s) {
    _escEl.textContent = s || '';
    return _escEl.innerHTML;
  }

  /* --- State Config ---------------------------------------- */
  const stateConfig = {
    scheduled:      { label: 'Scheduled',  cls: 'bg-dc-info/20 text-dc-info border-dc-info/30' },
    check_in:       { label: 'Check-in',   cls: 'bg-dc-warning/20 text-dc-warning border-dc-warning/30' },
    ready:          { label: 'Ready',       cls: 'bg-dc-success/20 text-dc-success border-dc-success/30' },
    live:           { label: 'Live',        cls: 'bg-dc-success/20 text-dc-success border-dc-success/30' },
    pending_result: { label: 'Pending',     cls: 'bg-dc-warning/20 text-dc-warning border-dc-warning/30' },
    completed:      { label: 'Completed',   cls: 'bg-dc-text/10 text-dc-text border-dc-border' },
    disputed:       { label: 'Disputed',    cls: 'bg-dc-danger/20 text-dc-danger border-dc-danger/30' },
    forfeit:        { label: 'Forfeit',     cls: 'bg-dc-danger/10 text-dc-danger/60 border-dc-danger/20' },
    cancelled:      { label: 'Cancelled',   cls: 'bg-dc-danger/10 text-dc-text/50 border-dc-border' },
  };

  function toast(msg, type) { if (window.TOC?.toast) window.TOC.toast(msg, type); }

  function isRoomOpenState(state) {
    var token = String(state || '').toLowerCase();
    return token !== 'completed' && token !== 'cancelled' && token !== 'forfeit';
  }

  function parseApiError(err) {
    if (!err) return 'Something went wrong. Please try again.';
    if (err.payload && typeof err.payload === 'object') {
      if (err.payload.error) return err.payload.error;
      var blocked = err.payload.details && Array.isArray(err.payload.details.blocked_groups)
        ? err.payload.details.blocked_groups
        : [];
      if (blocked.length && blocked[0] && blocked[0].reason) return blocked[0].reason;
      return err.payload.detail || err.payload.message || err.message || 'Something went wrong. Please try again.';
    }
    return err.message || 'Something went wrong. Please try again.';
  }

  function timeApi() {
    return window.TOC && window.TOC.time ? window.TOC.time : null;
  }

  function formatDateTime(value, options) {
    if (!value) return '';
    var t = timeApi();
    if (t && typeof t.formatDateTime === 'function') {
      return t.formatDateTime(value, options || {});
    }
    var dt = new Date(value);
    if (Number.isNaN(dt.getTime())) return '';
    return dt.toLocaleString(undefined, options || {});
  }

  function formatClock(value, options) {
    if (!value) return '';
    var t = timeApi();
    if (t && typeof t.formatTime === 'function') {
      return t.formatTime(value, options || {});
    }
    var dt = new Date(value);
    if (Number.isNaN(dt.getTime())) return '';
    return dt.toLocaleTimeString(undefined, options || {});
  }

  function toTimestamp(value) {
    if (!value) return 0;
    var dt = new Date(value);
    var ts = dt.getTime();
    return Number.isFinite(ts) ? ts : 0;
  }

  function compareByTimeProximity(a, b) {
    var now = Date.now();
    var ta = toTimestamp(a && a.scheduled_time);
    var tb = toTimestamp(b && b.scheduled_time);
    var hasA = ta > 0;
    var hasB = tb > 0;

    if (hasA && hasB) {
      var da = Math.abs(ta - now);
      var db = Math.abs(tb - now);
      if (da !== db) return da - db;
      if (ta !== tb) return ta - tb;
    } else if (hasA) {
      return -1;
    } else if (hasB) {
      return 1;
    }

    var ar = Number(a && a.round_number) || 0;
    var br = Number(b && b.round_number) || 0;
    if (ar !== br) return ar - br;
    return (Number(a && a.match_number) || 0) - (Number(b && b.match_number) || 0);
  }

  function nameInitials(name) {
    var text = String(name || '').trim();
    if (!text) return '??';
    var bits = text.split(/\s+/).filter(Boolean);
    if (!bits.length) return text.slice(0, 2).toUpperCase();
    if (bits.length === 1) return bits[0].slice(0, 2).toUpperCase();
    return (bits[0].slice(0, 1) + bits[1].slice(0, 1)).toUpperCase();
  }

  function renderParticipantIdentity(name, logoUrl, side, isWinner) {
    var label = name || 'TBD';
    var textClass = isWinner ? 'text-dc-success font-bold' : 'text-dc-textBright';
    var avatar = logoUrl
      ? '<span class="inline-flex h-6 w-6 items-center justify-center overflow-hidden rounded-full border border-white/15 bg-dc-bg shrink-0"><img src="' + esc(logoUrl) + '" alt="" class="h-full w-full object-cover"></span>'
      : '<span class="inline-flex h-6 w-6 items-center justify-center rounded-full border border-white/15 bg-dc-bg text-[10px] font-black text-dc-textBright shrink-0">' + esc(nameInitials(label)) + '</span>';

    if (side === 'left') {
      return '<span class="flex-1 min-w-0 flex items-center gap-2 justify-end">'
        + '<span class="text-sm ' + textClass + ' truncate text-right">' + esc(label) + '</span>'
        + avatar
        + '</span>';
    }

    return '<span class="flex-1 min-w-0 flex items-center gap-2 justify-start">'
      + avatar
      + '<span class="text-sm ' + textClass + ' truncate text-left">' + esc(label) + '</span>'
      + '</span>';
  }

  function isDrawAllowed(match) {
    if (!match) return false;
    if (match.draw_allowed === true) return true;
    return String(match.draw_allowed || '').toLowerCase() === 'true';
  }

  function normalizeWinnerSide(raw) {
    var token = String(raw || '').trim().toLowerCase();
    if (!token) return '';
    if (token === 'a' || token === '1' || token === 'p1' || token === 'participant1' || token === 'team1') return '1';
    if (token === 'b' || token === '2' || token === 'p2' || token === 'participant2' || token === 'team2') return '2';
    if (token === 'draw' || token === 'tie' || token === 'd') return 'draw';
    return '';
  }

  function syncWinnerSelectForMatch(match) {
    var winSel = $('#score-winner');
    var inputA = $('#score-input-a');
    var inputB = $('#score-input-b');
    if (!winSel || !inputA || !inputB) return;

    var drawAllowed = isDrawAllowed(match);
    var drawOpt = winSel.querySelector('option[value="draw"]');
    if (drawAllowed && !drawOpt) {
      drawOpt = document.createElement('option');
      drawOpt.value = 'draw';
      drawOpt.id = 'winner-opt-draw';
      drawOpt.textContent = 'Draw';
      winSel.appendChild(drawOpt);
    }
    if (!drawAllowed && drawOpt) {
      drawOpt.remove();
    }

    var p1 = parseInt(inputA.value, 10);
    var p2 = parseInt(inputB.value, 10);
    if (!Number.isFinite(p1) || !Number.isFinite(p2)) {
      winSel.value = '';
      return;
    }
    if (p1 > p2) {
      winSel.value = 'a';
    } else if (p2 > p1) {
      winSel.value = 'b';
    } else if (drawAllowed) {
      winSel.value = 'draw';
    } else {
      winSel.value = '';
    }
  }

  function groupsAreDrawn(groupsPayload) {
    var stageState = (groupsPayload && groupsPayload.stage && groupsPayload.stage.state)
      ? String(groupsPayload.stage.state).toLowerCase()
      : '';
    if (stageState === 'active' || stageState === 'completed') return true;
    var groups = (groupsPayload && groupsPayload.groups) ? groupsPayload.groups : [];
    return groups.some(function (g) {
      var standings = g && g.standings ? g.standings : [];
      return standings.length > 0 || !!(g && (g.is_drawn || g.is_finalized));
    });
  }

  function getGroupMatchStats(groupsPayload) {
    var groups = (groupsPayload && groupsPayload.groups) ? groupsPayload.groups : [];
    var total = 0;
    groups.forEach(function (g) {
      total += parseInt(g && g.matches_total != null ? g.matches_total : 0, 10) || 0;
    });
    return { total: total };
  }

  async function generateMatchesFromEmptyState() {
    try {
      toast('Checking group stage state...', 'info');
      var groupsPayload = await API.get('groups/');
      if (!groupsPayload || !groupsPayload.exists || !(groupsPayload.groups || []).length) {
        toast('No group stage is configured yet. Open Competition to configure groups first.', 'error');
        if (window.TOC && typeof window.TOC.navigate === 'function') window.TOC.navigate('brackets');
        return;
      }

      if (!groupsAreDrawn(groupsPayload)) {
        toast('Groups are not drawn yet. Draw groups first, then generate matches.', 'error');
        if (window.TOC && typeof window.TOC.navigate === 'function') window.TOC.navigate('brackets');
        return;
      }

      var rounds = (groupsPayload.stage && groupsPayload.stage.format === 'double_round_robin') ? 2 : 1;
      var stats = getGroupMatchStats(groupsPayload);
      var payload = { rounds: rounds };
      if (stats.total > 0) payload.allow_regenerate = true;

      toast(stats.total > 0 ? 'Re-generating group matches...' : 'Generating group matches...', 'info');
      var data = await API.post('groups/generate-matches/', payload);
      var generated = (data && data.generated_matches) ? data.generated_matches : 0;
      toast((generated ? generated + ' group matches generated.' : 'Group matches generated.') + ' Refreshing matches...', 'success');

      await refresh({ force: true });
      if (window.TOC && window.TOC.brackets && typeof window.TOC.brackets.refreshGroups === 'function') {
        window.TOC.brackets.refreshGroups();
      }
    } catch (e) {
      toast(parseApiError(e), 'error');
    }
  }

  let allMatches = [];
  let filteredMatches = [];
  let selectedMatchId = null;
  let _lastRoundOptions = [];
  let selectedMatchDetail = null;
  let activeGroupFilter = '';
  let activeStageFilter = '';
  let _currentStage = null;
  let _debounceTimer = null;
  let _matchesInflight = null;
  let _matchesInflightQueryKey = '';
  let _matchesRequestId = 0;
  let _matchesLastFetchedAt = 0;
  let _matchesLastQueryKey = '';
  let _matchesAutoRefreshTimer = null;
  let _matchesFilterSignature = '';
  let _matchesStateCounts = {};

  let matchesPagination = {
    page: 1,
    page_size: 60,
    total_count: 0,
    total_pages: 1,
    has_next: false,
    has_prev: false,
  };

  const MATCHES_CACHE_TTL_MS = 15000;
  const MATCHES_AUTO_REFRESH_MS = 30000;
  const DEFAULT_PAGE_SIZE = 60;
  const MATCHES_STAT_IDS = ['total', 'live', 'pending', 'completed', 'disputed'];

  function isMatchesTabActive() {
    return (window.location.hash || '').replace('#', '') === 'matches';
  }

  function currentQueryKey() {
    const stateVal = $('#match-filter-state')?.value || '';
    const roundVal = $('#match-filter-round')?.value || '';
    const searchVal = $('#match-search')?.value || '';
    return [
      stateVal,
      roundVal,
      searchVal,
      matchesPagination.page,
      matchesPagination.page_size,
      activeGroupFilter,
      activeStageFilter,
    ].join('::');
  }

  function hasFreshCache(queryKey) {
    return allMatches.length > 0
      && queryKey === _matchesLastQueryKey
      && (Date.now() - _matchesLastFetchedAt) < MATCHES_CACHE_TTL_MS;
  }

  function setMatchesSyncStatus(mode, note) {
    const el = $('#matches-sync-status');
    if (!el) return;

    if (mode === 'loading') {
      el.className = 'toc-mx-sync is-warn';
      el.textContent = note || 'Syncing matches...';
      return;
    }

    if (mode === 'error') {
      el.className = 'toc-mx-sync is-bad';
      el.textContent = note || 'Sync failed';
      return;
    }

    if (_matchesLastFetchedAt > 0) {
      el.className = 'toc-mx-sync';
      el.textContent = 'Updated ' + formatClock(_matchesLastFetchedAt, { hour: '2-digit', minute: '2-digit', second: '2-digit' });
      return;
    }

    el.className = 'toc-mx-sync';
    el.textContent = 'Not synced yet';
  }

  function setMatchesErrorBanner(message) {
    const el = $('#matches-error-banner');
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
          <p class="text-xs font-bold text-white">Matches request failed</p>
          <p class="text-[11px] text-dc-text mt-1">${esc(message)}</p>
          <button type="button" class="mt-2 px-2.5 py-1 rounded border border-dc-danger/40 text-[10px] font-bold uppercase tracking-wider text-dc-danger hover:bg-dc-danger/20 transition-colors" data-click="TOC.matches.refresh" data-click-args="[{&quot;force&quot;:true}]">Retry now</button>
        </div>
      </div>`;
    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  function setMatchesLoading(loading) {
    MATCHES_STAT_IDS.forEach((id) => {
      const el = $(`#matches-stat-${id}`);
      if (!el) return;
      el.classList.toggle('toc-loading-value', loading);
    });
    const list = $('#match-list');
    if (list) {
      list.classList.toggle('toc-panel-loading', loading);
      if (loading) list.setAttribute('aria-busy', 'true');
      else list.removeAttribute('aria-busy');
    }
  }

  /* ============================================================
     FETCH & RENDER
  ============================================================ */
  async function refresh(options) {
    const opts = options || {};
    const force = opts.force === true;
    const silent = opts.silent === true;

    if (typeof opts.page === 'number' && Number.isFinite(opts.page)) {
      matchesPagination.page = Math.max(1, Math.floor(opts.page));
    }
    if (typeof opts.pageSize === 'number' && Number.isFinite(opts.pageSize)) {
      matchesPagination.page_size = Math.max(10, Math.min(120, Math.floor(opts.pageSize)));
    }

    const state = $('#match-filter-state')?.value || '';
    const round = $('#match-filter-round')?.value || '';
    const search = $('#match-search')?.value || '';
    const filterSignature = [state, round, search].join('::');

    if (!opts.keepPage && filterSignature !== _matchesFilterSignature) {
      matchesPagination.page = 1;
    }
    _matchesFilterSignature = filterSignature;

    const queryKey = currentQueryKey();

    if (!force && hasFreshCache(queryKey)) {
      applyGroupFilter();
      renderStats(allMatches, _matchesStateCounts, matchesPagination.total_count);
      populateRoundFilter(allMatches, _lastRoundOptions);
      populateGroupPills(allMatches);
      renderPaginationControls();
      setMatchesSyncStatus('ok');
      return { matches: allMatches };
    }

    if (_matchesInflight && !force && _matchesInflightQueryKey === queryKey) return _matchesInflight;

    if (!silent) {
      setMatchesLoading(true);
      setMatchesSyncStatus('loading', allMatches.length ? 'Refreshing matches...' : 'Loading matches...');
    }

    const requestId = ++_matchesRequestId;
    _matchesInflightQueryKey = queryKey;
    _matchesInflight = (async () => {
      try {
        const data = await API.get(
          'matches/' +
          '?state=' + state +
          '&round=' + round +
          '&search=' + encodeURIComponent(search) +
          '&page=' + encodeURIComponent(matchesPagination.page) +
          '&page_size=' + encodeURIComponent(matchesPagination.page_size || DEFAULT_PAGE_SIZE) +
          (activeStageFilter ? '&stage=' + encodeURIComponent(activeStageFilter) : '')
        );
        if (requestId !== _matchesRequestId) return { matches: allMatches };

        allMatches = data.matches || [];
        _currentStage = data.current_stage || null;
        _matchesStateCounts = (data && typeof data.state_counts === 'object' && data.state_counts) ? data.state_counts : {};
        _lastRoundOptions = Array.isArray(data.round_options) ? data.round_options : [];

        const meta = (data && data.pagination && typeof data.pagination === 'object') ? data.pagination : {};
        matchesPagination.page = Number(meta.page || matchesPagination.page || 1);
        matchesPagination.page_size = Number(meta.page_size || matchesPagination.page_size || DEFAULT_PAGE_SIZE);
        matchesPagination.total_count = Number(
          meta.total_count != null ? meta.total_count : (data.total_count != null ? data.total_count : allMatches.length)
        );
        const inferredTotalPages = Math.max(1, Math.ceil((matchesPagination.total_count || 0) / (matchesPagination.page_size || DEFAULT_PAGE_SIZE)));
        matchesPagination.total_pages = Number(meta.total_pages || inferredTotalPages);
        matchesPagination.has_next = Boolean(meta.has_next != null ? meta.has_next : (matchesPagination.page < matchesPagination.total_pages));
        matchesPagination.has_prev = Boolean(meta.has_prev != null ? meta.has_prev : (matchesPagination.page > 1));

        _matchesLastFetchedAt = Date.now();
        _matchesLastQueryKey = queryKey;

        applyGroupFilter();
        renderStats(allMatches, _matchesStateCounts, matchesPagination.total_count);
        populateRoundFilter(allMatches, _lastRoundOptions);
        populateGroupPills(allMatches);
        renderStageTabs();
        renderPaginationControls();
        setMatchesLoading(false);
        setMatchesErrorBanner('');
        setMatchesSyncStatus('ok');
        return data;
      } catch (e) {
        if (requestId !== _matchesRequestId) return { matches: allMatches };
        const detail = e && e.message ? String(e.message) : 'Request failed';
        console.error('[matches] fetch error', e);
        toast('Failed to load matches', 'error');
        setMatchesLoading(false);
        if (allMatches.length) {
          setMatchesSyncStatus('error', `Using cached data (${detail})`);
          setMatchesErrorBanner(`Live refresh failed, showing cached matches data. ${detail}`);
        } else {
          setMatchesSyncStatus('error', detail);
          setMatchesErrorBanner(detail);
        }
        return { matches: allMatches };
      } finally {
        if (requestId === _matchesRequestId) {
          _matchesInflight = null;
          _matchesInflightQueryKey = '';
        }
      }
    })();

    return _matchesInflight;
  }

  function renderPaginationControls() {
    var pageInfo = $('#match-page-info');
    var prevBtn = $('#match-page-prev');
    var nextBtn = $('#match-page-next');

    if (pageInfo) {
      var totalPages = Math.max(1, Number(matchesPagination.total_pages || 1));
      pageInfo.textContent = 'Page ' + (matchesPagination.page || 1) + ' / ' + totalPages;
    }

    if (prevBtn) {
      prevBtn.disabled = !matchesPagination.has_prev;
      prevBtn.classList.toggle('opacity-40', !matchesPagination.has_prev);
      prevBtn.classList.toggle('cursor-not-allowed', !matchesPagination.has_prev);
    }

    if (nextBtn) {
      nextBtn.disabled = !matchesPagination.has_next;
      nextBtn.classList.toggle('opacity-40', !matchesPagination.has_next);
      nextBtn.classList.toggle('cursor-not-allowed', !matchesPagination.has_next);
    }
  }

  function nextPage() {
    if (!matchesPagination.has_next) return;
    refresh({ page: (matchesPagination.page || 1) + 1, keepPage: true });
  }

  function prevPage() {
    if (!matchesPagination.has_prev) return;
    refresh({ page: Math.max(1, (matchesPagination.page || 1) - 1), keepPage: true });
  }

  function debouncedRefresh() {
    clearTimeout(_debounceTimer);
    _debounceTimer = setTimeout(refresh, 300);
  }

  /* --- Stage phase tabs (Group / Knockout) with context banner -- */
  function renderStageTabs() {
    var container = $('#match-stage-tabs');
    if (!container) return;
    var cfg = window.TOC_CONFIG || {};
    var fmt = (cfg.tournamentFormat || '').toLowerCase();
    if (fmt !== 'group_playoff') { container.classList.add('hidden'); return; }
    container.classList.remove('hidden');
    container.className = 'toc-mx-seg';
    var tabs = [
      { key: 'knockout', label: 'Knockout' },
      { key: 'group_stage', label: 'Group stage' },
      { key: '', label: 'All' },
    ];
    container.innerHTML = tabs.map(function (t) {
      var active = activeStageFilter === t.key;
      return '<button type="button" data-stage="' + t.key + '" data-click="TOC.matches.filterStage" data-click-args="[&quot;' + t.key + '&quot;]" role="tab" aria-selected="' + active + '">' + t.label + '</button>';
    }).join('');
  }

  function filterStage(stage) {
    activeStageFilter = stage || '';
    activeGroupFilter = '';
    matchesPagination.page = 1;
    renderStageTabs();
    refresh({ force: true });
  }

  /* --- Group filter pills ---------------------------------- */
  function populateGroupPills(matches) {
    var container = $('#match-group-pills');
    if (!container) return;
    if (activeStageFilter === 'knockout') { container.innerHTML = ''; return; }
    var groups = [];
    var seen = {};
    matches.forEach(function (m) {
      if (m.group_label && !seen[m.group_label]) { seen[m.group_label] = true; groups.push(m.group_label); }
    });
    groups.sort();
    if (groups.length <= 1) { container.innerHTML = ''; return; }
    var chip = function (value, label) {
      var on = activeGroupFilter === value;
      return '<button type="button" class="match-pill' + (on ? ' active' : '') + '" data-group="' + esc(value) + '" data-click="TOC.matches.filterGroup" data-click-args="[&quot;' + esc(value).replace(/"/g, '\\&quot;') + '&quot;]" role="radio" aria-checked="' + on + '">' + esc(label) + '</button>';
    };
    container.innerHTML = chip('', 'All groups') + groups.map(function (g) { return chip(g, g); }).join('');
  }

  function filterGroup(group) {
    activeGroupFilter = group;
    applyGroupFilter();
    populateGroupPills(allMatches);
  }

  function applyGroupFilter() {
    filteredMatches = activeGroupFilter
      ? allMatches.filter(function (m) { return m.group_label === activeGroupFilter; })
      : allMatches.slice();
    renderMatchList(filteredMatches);
    renderPaginationControls();
    if (selectedMatchId && !filteredMatches.find(function (m) { return m.id === selectedMatchId; })) {
      clearDetail();
    }
  }

  /* --- Stats ----------------------------------------------- */
  function renderStats(matches, stateCounts, totalCount) {
    var el = function (id, val) { var e = $('#matches-stat-' + id); if (e) e.textContent = val; };

    var counts = (stateCounts && typeof stateCounts === 'object') ? stateCounts : {};
    var fallback = {
      live: matches.filter(function (m) { return m.state === 'live'; }).length,
      pending_result: matches.filter(function (m) { return m.state === 'pending_result'; }).length,
      completed: matches.filter(function (m) { return m.state === 'completed'; }).length,
      forfeit: matches.filter(function (m) { return m.state === 'forfeit'; }).length,
      disputed: matches.filter(function (m) { return m.state === 'disputed'; }).length,
    };

    el('total', totalCount != null ? totalCount : matches.length);
    el('live', counts.live != null ? counts.live : fallback.live);
    el('pending', counts.pending_result != null ? counts.pending_result : fallback.pending_result);
    el('completed', Number(counts.completed != null ? counts.completed : fallback.completed) + Number(counts.forfeit != null ? counts.forfeit : fallback.forfeit));
    el('disputed', counts.disputed != null ? counts.disputed : fallback.disputed);
  }

  /* --- Round filter ----------------------------------------
     Prefers the canonical `round_options` payload from the matches API
     (which carries Quarterfinals/Semifinals/Final labels) and falls back
     to deriving labels from the loaded match cards on the current page.
  ---------------------------------------------------------- */
  function populateRoundFilter(matches, roundOptions) {
    var sel = $('#match-filter-round');
    if (!sel) return;

    var options = [];
    if (Array.isArray(roundOptions) && roundOptions.length) {
      options = roundOptions.map(function (o) {
        return { value: o.value, label: o.label || ('Round ' + o.value) };
      });
    } else {
      // Fallback: derive from loaded matches, prefer bracket_round_label.
      var labelByRound = {};
      (matches || []).forEach(function (m) {
        var rn = Number(m.round_number) || 0;
        if (!rn) return;
        if (!labelByRound[rn] && m.bracket_round_label) {
          labelByRound[rn] = m.bracket_round_label;
        } else if (!labelByRound[rn]) {
          labelByRound[rn] = 'Round ' + rn;
        }
      });
      Object.keys(labelByRound).map(Number).sort(function (a, b) { return a - b; })
        .forEach(function (r) { options.push({ value: r, label: labelByRound[r] }); });
    }

    var current = sel.value;
    sel.innerHTML = '<option value="">All rounds</option>' +
      options.map(function (o) {
        return '<option value="' + o.value + '"'
          + (String(o.value) === current ? ' selected' : '')
          + '>' + o.label + '</option>';
      }).join('');
  }

  /* ============================================================
     LEFT PANEL: Match List (virtual-scrolled cards)
  ============================================================ */

  /* --- Virtual scroll state -------------------------------- */
  var _vsItems = [];       // sorted match array for current render
  var _vsRafId = 0;
  var _vsLastStart = -1;
  var _vsLastEnd = -1;
  var CARD_H = 104;        // row height in px (fixed in toc-match-operations.css)
  var VS_BUFFER = 4;       // extra items above/below viewport

  // Short kick-off label in the event's time zone: "Thu 24 Dec · 9:30 PM".
  function kickoffLabel(iso) {
    if (!iso) return 'No time set';
    var d = formatDateTime(iso, { weekday: 'short', day: 'numeric', month: 'short' });
    var t = formatDateTime(iso, { hour: 'numeric', minute: '2-digit' });
    return d && t ? d + ' · ' + t : (d || t || 'No time set');
  }

  function seriesScore(m) {
    var bestOf = Number(m.best_of || 1);
    var gs = m.game_scores || [];
    if (typeof gs === 'string') { try { gs = JSON.parse(gs); } catch (_e) { gs = []; } }
    if (gs && typeof gs === 'object' && !Array.isArray(gs) && Array.isArray(gs.maps)) {
      gs = gs.maps.map(function (mp) { return { p1_score: mp.team1_rounds || 0, p2_score: mp.team2_rounds || 0 }; });
    }
    if (bestOf > 1 && Array.isArray(gs) && gs.length) {
      var a = 0, b = 0;
      gs.forEach(function (g) { if ((g.p1_score || 0) > (g.p2_score || 0)) a++; else if ((g.p2_score || 0) > (g.p1_score || 0)) b++; });
      return [a, b];
    }
    return [m.participant1_score, m.participant2_score];
  }

  var PLAYED_STATES = ['live', 'pending_result', 'completed', 'disputed', 'forfeit'];

  function _buildMatchCard(m) {
    var sc = stateConfig[m.state] || stateConfig.scheduled;
    var isSelected = m.id === selectedMatchId;
    var won = function (n) { return m.winner_id && m.winner_id === m['participant' + n + '_id']; };
    var played = PLAYED_STATES.indexOf(m.state) !== -1;
    var score = seriesScore(m);
    var isSwiss = (window.TOC_CONFIG || {}).tournamentFormat === 'swiss';
    var round = m.bracket_round_label || ((isSwiss ? 'Swiss round ' : 'Round ') + m.round_number);
    var code = m.match_code || ('#' + m.match_number);
    var where = m.stage !== 'knockout' && m.group_label ? m.group_label + ' · ' + round : round;
    var side = function (n) {
      var name = m['participant' + n + '_name'] || '';
      var seed = m['participant' + n + '_seed'] || '';
      var cls = !m.winner_id ? '' : (won(n) ? ' is-w' : ' is-l');
      var val = played && score[n - 1] != null ? score[n - 1] : '';
      var pen = played && Array.isArray(m.shootout) ? '<span class="toc-mx-pen" aria-hidden="true">(' + esc(String(m.shootout[n - 1])) + ')</span>' : '<span class="toc-mx-pen"></span>';
      return '<div class="toc-mx-rp' + cls + (name ? '' : ' is-tbd') + '"><span class="toc-mx-seed">' + esc(seed) + '</span>'
        + '<span class="toc-mx-name" title="' + esc(name) + '">' + esc(name || 'To be decided') + '</span>'
        + pen + '<span class="toc-mx-sc">' + esc(String(val)) + '</span></div>';
    };
    var notes = [];
    if (m.state === 'check_in' || m.state === 'ready') {
      notes.push('Checked in ' + ((m.participant1_checked_in ? 1 : 0) + (m.participant2_checked_in ? 1 : 0)) + '/2');
    }
    if (m.is_paused) notes.push('Paused');
    if (Number(m.best_of || 1) > 1) notes.push('BO' + m.best_of);
    if (played && Array.isArray(m.shootout)) notes.push('Penalties ' + m.shootout[0] + '–' + m.shootout[1]);
    var li = (m.lobby_info && typeof m.lobby_info === 'object') ? m.lobby_info : {};
    var review = String((li.workflow && li.workflow.result_status) || m._workflow_result_status || '');
    if (review === 'ocr_review_needed' || review === 'staff_review_required') notes.push('Needs review');
    var time = m.state === 'completed' && m.completed_at ? 'Finished ' + kickoffLabel(m.completed_at) : kickoffLabel(m.scheduled_time);
    var label = code + ', ' + round + ': ' + (m.participant1_name || 'To be decided') + ' against ' + (m.participant2_name || 'To be decided') + ', ' + sc.label;
    return '<div class="match-card toc-mx-row is-' + esc(m.state || 'scheduled') + (isSelected ? ' is-selected' : '') + '"'
      + ' data-click="TOC.matches.selectMatch" data-click-args="[' + m.id + ']" data-match-id="' + m.id + '"'
      + ' tabindex="0" role="option" aria-selected="' + isSelected + '" aria-label="' + esc(label) + '">'
      + '<div class="toc-mx-rhead"><b>' + esc(code) + '</b><span>' + esc(where) + '</span><em class="toc-mx-pill is-' + esc(m.state || 'scheduled') + '">' + sc.label + '</em></div>'
      + side(1) + side(2)
      + '<div class="toc-mx-rfoot"><span>' + esc(time) + '</span>' + (notes.length ? '<span>' + esc(notes.join(' · ')) + '</span>' : '') + '</div>'
      + '</div>';
  }

  function _vsOnScroll() {
    cancelAnimationFrame(_vsRafId);
    _vsRafId = requestAnimationFrame(_vsRenderVisible);
  }

  function _vsRenderVisible() {
    var list = $('#match-list');
    if (!list || !_vsItems.length) return;
    var viewport = list.querySelector('#vs-viewport');
    if (!viewport) return;

    var scrollTop = list.scrollTop;
    var viewH = list.clientHeight;
    var total = _vsItems.length;

    var startIdx = Math.max(0, Math.floor(scrollTop / CARD_H) - VS_BUFFER);
    var endIdx = Math.min(total, Math.ceil((scrollTop + viewH) / CARD_H) + VS_BUFFER);

    // Skip re-render if visible window hasn't changed
    if (startIdx === _vsLastStart && endIdx === _vsLastEnd) return;
    _vsLastStart = startIdx;
    _vsLastEnd = endIdx;

    list.querySelector('#vs-top').style.height = (startIdx * CARD_H) + 'px';
    list.querySelector('#vs-bottom').style.height = ((total - endIdx) * CARD_H) + 'px';

    var html = '';
    for (var i = startIdx; i < endIdx; i++) {
      html += _buildMatchCard(_vsItems[i]);
    }
    viewport.innerHTML = html;

    if (typeof lucide !== 'undefined') lucide.createIcons({ nodes: [viewport] });
  }

  function renderMatchList(matches) {
    var list = $('#match-list');
    if (!list) return;

    var countEl = $('#match-list-count');
    if (countEl) {
      var totalCount = Number(matchesPagination.total_count || matches.length || 0);
      countEl.textContent = 'Showing ' + matches.length + ' of ' + totalCount + ' match' + (totalCount !== 1 ? 'es' : '');
    }

    if (!matches.length) {
      _vsItems = [];
      list.removeEventListener('scroll', _vsOnScroll);
      var filtered = activeStageFilter || activeGroupFilter || ($('#match-search') || {}).value || ($('#match-filter-state') || {}).value || ($('#match-filter-round') || {}).value;
      list.innerHTML = filtered
        ? '<div class="toc-mx-none"><i data-lucide="search-x" aria-hidden="true"></i><p>No matches fit these filters</p><span>Change the stage, round or status above, or clear the search.</span></div>'
        : '<div class="toc-mx-none"><i data-lucide="swords" aria-hidden="true"></i><p>No matches yet</p><span>Generate them here, then set times in Schedule.</span>'
          + '<div class="toc-mx-none__do"><button type="button" class="toc-mx-btn is-primary" data-click="TOC.matches.generateMatchesFromEmptyState">Generate matches</button>'
          + '<button type="button" class="toc-mx-btn" data-click="TOC.navigate" data-click-args="[&quot;schedule&quot;]">Go to Schedule</button></div></div>';
      if (typeof lucide !== 'undefined') lucide.createIcons();
      return;
    }

    _vsItems = matches.slice().sort(compareByTimeProximity);
    _vsLastStart = -1;
    _vsLastEnd = -1;

    // Scaffold virtual-scroll sentinel divs
    list.innerHTML =
      '<div id="vs-top" style="height:0"></div>' +
      '<div id="vs-viewport"></div>' +
      '<div id="vs-bottom" style="height:0"></div>';

    list.removeEventListener('scroll', _vsOnScroll);
    list.addEventListener('scroll', _vsOnScroll, { passive: true });

    // Initial render of visible window
    _vsRenderVisible();
  }

  /* ============================================================
     RIGHT PANEL: Match Detail
  ============================================================ */
  async function selectMatch(id) {
    // Defensive normalisation — accept a numeric id, a numeric string, or a
    // match object. Earlier code-paths occasionally passed the whole match
    // dict here which serialised to ``[object Object]`` inside the API URL.
    if (id && typeof id === 'object') id = id.id;
    id = Number(id);
    if (!id) return;
    // Stop OCR polling when selecting a different match — the poll guard
    // would catch it on the next tick, but this is cleaner and immediate.
    if (_ocrPollMatchId && _ocrPollMatchId !== id) {
      _stopOcrPolling();
    }
    selectedMatchId = id;

    // Highlight selected card in list
    $$('.match-card').forEach(function (el) {
      var on = parseInt(el.dataset.matchId) === id;
      el.classList.toggle('is-selected', on);
      el.setAttribute('aria-selected', on ? 'true' : 'false');
    });

    // Show detail content, hide empty state
    var empty = $('#match-detail-empty');
    var content = $('#match-detail-content');
    if (empty) empty.classList.add('hidden');
    if (content) content.classList.remove('hidden');
    var grid = document.querySelector('#view-matches .toc-match-grid');
    if (grid) {
      grid.classList.add('has-selection');
      // Stacked layout: bring the picked match into view instead of leaving it below the list.
      if (window.innerWidth < 1024 && grid.children[1]) grid.children[1].scrollIntoView({ behavior: 'smooth', block: 'start' });
    }

    // Render basic header from list data
    var m = allMatches.find(function (x) { return x.id === id; });
    if (m) {
      renderDetailHeader(m);
      updateMedicButtons(m);
    }

    // Fetch extended detail (timeline, evidence, submissions)
    try {
      var data = await API.get('matches/' + id + '/detail/');
      selectedMatchDetail = data;
      if (m) Object.assign(m, data.match || {});
      renderDetailHeader(data.match || m);
      renderScoreEditor(data.match || m, data.submissions || []);
      renderEvidence(data);
      renderAuditTrail(data);
      updateMedicButtons(data.match || m);
    } catch (e) {
      console.error('[matches] detail fetch error', e);
      toast('Failed to load match details', 'error');
      if (m) {
        renderScoreEditor(m, []);
        renderEvidence({ match: m, submissions: [], media: [] });
        renderAuditTrail({ match: m, notes: [], disputes: [], timeline: [] });
      }
    }
  }

  function clearDetail() {
    // Stop any in-progress OCR poll — user navigated away.
    _stopOcrPolling();
    selectedMatchId = null;
    selectedMatchDetail = null;
    var empty = $('#match-detail-empty');
    var content = $('#match-detail-content');
    if (empty) empty.classList.remove('hidden');
    if (content) content.classList.add('hidden');
    document.querySelector('#view-matches .toc-match-grid')?.classList.remove('has-selection');
  }

  /* -- Detail Header -- */
  function renderDetailHeader(m) {
    if (!m) return;
    var sc = stateConfig[m.state] || stateConfig.scheduled;
    var listRow = allMatches.find(function (x) { return x.id === m.id; }) || {};
    var code = m.match_code || listRow.match_code;
    var set = function (sel, text) { var e = $(sel); if (e) e.textContent = text; };

    set('#detail-match-id', code || ('Match #' + m.match_number));
    var stateEl = $('#detail-match-state');
    if (stateEl) { stateEl.textContent = sc.label; stateEl.className = 'toc-mx-state toc-mx-pill is-' + (m.state || 'scheduled'); }

    var meta = function (n) {
      var seed = m['participant' + n + '_seed'] || listRow['participant' + n + '_seed'];
      return [seed ? 'Seed ' + seed : '', m.stage !== 'knockout' ? (m.group_label || '') : ''].filter(Boolean).join(' · ');
    };
    set('#detail-team-a', m.participant1_name || 'To be decided');
    set('#detail-team-b', m.participant2_name || 'To be decided');
    set('#detail-team-a-meta', meta(1));
    set('#detail-team-b-meta', meta(2));

    var played = PLAYED_STATES.indexOf(m.state) !== -1;
    var score = seriesScore(m);
    set('#detail-score-a', score[0] != null ? score[0] : '0');
    set('#detail-score-b', score[1] != null ? score[1] : '0');
    var mid = document.querySelector('#match-detail-header .toc-mx-mid');
    if (mid) mid.dataset.played = played ? 'true' : 'false';
    var sides = document.querySelectorAll('#match-detail-header .toc-mx-side');
    [1, 2].forEach(function (n, i) {
      if (!sides[i]) return;
      sides[i].classList.toggle('is-w', !!m.winner_id && m.winner_id === m['participant' + n + '_id']);
      sides[i].classList.toggle('is-l', !!m.winner_id && m.winner_id !== m['participant' + n + '_id']);
    });

    var round = m.bracket_round_label || ('Round ' + m.round_number);
    set('#detail-round', [round, 'BO' + (m.best_of || 1), kickoffLabel(m.scheduled_time)].join(' · '));

    renderAvatar('detail-avatar-a', m.participant1_avatar_url || m.p1_logo_url || m.participant1_logo_url, m.participant1_name);
    renderAvatar('detail-avatar-b', m.participant2_avatar_url || m.p2_logo_url || m.participant2_logo_url, m.participant2_name);
    renderLobbyRow(m);
    renderCheckinIndicators(m);
  }

  function renderAvatar(containerId, url, name) {
    var el = $('#' + containerId);
    if (!el) return;
    el.innerHTML = url ? '<img src="' + esc(url) + '" alt="">' : '<span>' + esc(name ? nameInitials(name) : '?') + '</span>';
  }

  /* -- Lobby Info Row -- */
  function renderLobbyRow(m) {
    var row = $('#detail-lobby-row');
    if (!row) return;

    var li = m.lobby_info || {};
    var hasLobby = li.lobby_code || li.map || li.server;
    var roomOpen = isRoomOpenState(m.state);

    if (hasLobby || roomOpen) {
      row.classList.remove('hidden');
    } else {
      row.classList.add('hidden');
      return;
    }

    // Lobby code
    var codeEl = $('#detail-lobby-code');
    if (codeEl) {
      if (li.lobby_code) {
        codeEl.classList.remove('hidden');
        var strong = codeEl.querySelector('strong');
        if (strong) strong.textContent = li.lobby_code;
      } else {
        codeEl.classList.add('hidden');
      }
    }

    // Map
    var mapEl = $('#detail-lobby-map');
    if (mapEl) {
      if (li.map) {
        mapEl.classList.remove('hidden');
        var span = mapEl.querySelector('span.text-dc-textBright');
        if (span) span.textContent = li.map;
      } else {
        mapEl.classList.add('hidden');
      }
    }

    // Server
    var serverEl = $('#detail-lobby-server');
    if (serverEl) {
      if (li.server) {
        serverEl.classList.remove('hidden');
        var sSpan = serverEl.querySelector('span.text-dc-textBright');
        if (sSpan) sSpan.textContent = li.server;
      } else {
        serverEl.classList.add('hidden');
      }
    }

    // Match room link
    var roomLink = $('#detail-room-link');
    var roomLinkAdmin = $('#detail-room-link-admin');
    var roomUrl = '/tournaments/' + slug + '/matches/' + m.id + '/room/';
    if (roomLink) {
      roomLink.href = roomUrl;
      roomLink.classList.toggle('hidden', !roomOpen);
    }
    if (roomLinkAdmin) {
      roomLinkAdmin.href = roomUrl + '?admin=1';
      roomLinkAdmin.classList.toggle('hidden', !roomOpen);
    }

    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  /* -- Check-in Indicators -- */
  function renderCheckinIndicators(m) {
    [1, 2].forEach(function (n) {
      var el = $('#detail-checkin-p' + n);
      if (!el) return;
      var on = !!m['participant' + n + '_checked_in'];
      var who = m['participant' + n + '_name'] || ('Player ' + n);
      el.classList.toggle('is-on', on);
      var label = el.querySelector('.toc-mx-ci');
      if (label) label.textContent = who + (on ? ' checked in' : ' not checked in');
      if (m.check_in_deadline && m.state === 'check_in') {
        var mins = Math.max(0, Math.round((new Date(m.check_in_deadline) - new Date()) / 60000));
        el.title = 'Check-in closes in ' + mins + ' min';
      } else {
        el.removeAttribute('title');
      }
    });
  }

  /* -- Copy Lobby Code -- */
  function copyLobbyCode() {
    var m = allMatches.find(function (x) { return x.id === selectedMatchId; });
    if (!m || !m.lobby_info?.lobby_code) return;
    navigator.clipboard.writeText(m.lobby_info.lobby_code).then(function () {
      toast('Lobby code copied', 'success');
    });
  }

  /* -- Medic Buttons -- */
  function updateMedicButtons(m) {
    if (!m) return;
    var btnLive = $('#btn-medic-live');
    var btnPause = $('#btn-medic-pause');
    var btnResume = $('#btn-medic-resume');
    var btnForce = $('#btn-medic-force');
    var actions = $('#match-action-row');
    if (actions) actions.dataset.matchState = m.state || '';
    var resultButton = $('#btn-official-result');
    var resultHint = $('#toc-result-guidance');
    var canRecord = !!(m.participant1_id && m.participant2_id) && !['cancelled','completed','forfeit','walkover'].includes(m.state);
    if (resultButton) resultButton.classList.toggle('hidden', !canRecord);
    if (resultHint) resultHint.hidden = !canRecord;


    [btnLive, btnPause, btnResume, btnForce].forEach(function (b) { if (b) b.classList.add('hidden'); });

    if (['scheduled', 'check_in', 'ready'].includes(m.state)) {
      if (btnLive) btnLive.classList.remove('hidden');
    }
    if (m.state === 'live' && !m.is_paused) {
      if (btnPause) btnPause.classList.remove('hidden');
      if (btnForce) btnForce.classList.remove('hidden');
    }
    if (m.state === 'live' && m.is_paused) {
      if (btnResume) btnResume.classList.remove('hidden');
      if (btnForce) btnForce.classList.remove('hidden');
    }

    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  /* -- Score Editor Tab -- */
  function renderScoreEditor(m, submissions) {
    var labelA = $('#score-label-a');
    var labelB = $('#score-label-b');
    var inputA = $('#score-input-a');
    var inputB = $('#score-input-b');
    var winnerA = $('#winner-opt-a');
    var winnerB = $('#winner-opt-b');
    var winSel = $('#score-winner');

    if (labelA) labelA.textContent = m.participant1_name || 'Team A';
    if (labelB) labelB.textContent = m.participant2_name || 'Team B';
    var hasResult = ['completed','pending_result','disputed','forfeit','walkover'].includes(m.state) || !!(m.participant1_score || m.participant2_score);
    if (inputA) inputA.value = hasResult ? (m.participant1_score ?? 0) : '';
    if (inputB) inputB.value = hasResult ? (m.participant2_score ?? 0) : '';
    if (winnerA) winnerA.textContent = m.participant1_name || 'Team A';
    if (winnerB) winnerB.textContent = m.participant2_name || 'Team B';
    if (winSel) winSel.value = '';
    var noteEl = $('#score-note');
    if (noteEl) noteEl.value = '';

    syncWinnerSelectForMatch(m);
    if (inputA) {
      inputA.oninput = function () { syncWinnerSelectForMatch(m); updateWinnerPreview(); };
    }
    if (inputB) {
      inputB.oninput = function () { syncWinnerSelectForMatch(m); updateWinnerPreview(); };
    }
    if (winSel) winSel.onchange = updateWinnerPreview;
    updateWinnerPreview();

    // Football stats sub-form (eFootball / SPORTS only)
    renderFootballStatsEditor(m);
    showPotm(m);
    applyResultLock(m);

    // AI Score Extractor visibility — hide on BR lobby sessions (those use
    // the dedicated /br-score-screenshot/ endpoint with a leaderboard grid).
    // Also hide on 5v5 team games — the dedicated 5v5 grid takes over.
    var aiBlock = $('#ai-score-extractor');
    var team5v5Block = $('#team-5v5-grid');
    var isBRSession = !!(m && m.lobby_info && m.lobby_info.br_session);
    var is5v5 = is5v5TeamGame();

    if (aiBlock) {
      if (isBRSession || is5v5) {
        aiBlock.classList.add('hidden');
      } else {
        aiBlock.classList.remove('hidden');
      }
      // Reset transient state (file label + button) when match changes.
      var fileEl = $('#ai-score-file');
      if (fileEl) fileEl.value = '';
      var nameEl = $('#ai-score-filename');
      if (nameEl) nameEl.textContent = 'Choose result screenshot…';
      var btn = $('#ai-score-extract-btn');
      if (btn) {
        btn.disabled = false;
        btn.classList.remove('opacity-70', 'cursor-wait');
        var span = btn.querySelector('span');
        if (span) span.textContent = 'Extract';
      }
      _resetSportsSidePicker();
    }

    // 5v5 KDA Grid — shown for MOBA / tactical shooter games on non-BR matches.
    if (team5v5Block) {
      if (is5v5 && !isBRSession) {
        team5v5Block.classList.remove('hidden');
        // Reset transient extractor state.
        var f5 = $('#team-5v5-file');
        if (f5) f5.value = '';
        var fn5 = $('#team-5v5-filename');
        if (fn5) fn5.textContent = 'Choose scoreboard screenshot…';
        var b5 = $('#team-5v5-extract-btn');
        if (b5) {
          b5.disabled = false;
          b5.classList.remove('opacity-70', 'cursor-wait');
          var s5 = b5.querySelector('span');
          if (s5) s5.textContent = 'Extract';
        }
        // Kill any in-flight progress timer from a previous match — if the
        // admin switches mid-extract, the old progress bar should disappear.
        if (typeof _team5v5StopProgress === 'function') _team5v5StopProgress(false);
        var hint = $('#team-5v5-game-hint');
        if (hint) hint.textContent = team5v5GameLabel();
        // Render an empty grid immediately, then populate rosters async.
        renderTeam5v5Grid(m, { participant1_candidates: [], participant2_candidates: [] });
        fetchTeam5v5Rosters(m);
      } else {
        team5v5Block.classList.add('hidden');
      }
    }

    // Render series UI
    renderSeriesPanel(m);
    syncResultWrappers();
  }

  // Collapsible sections around optional tools hide when the tool does not apply to this match.
  function syncResultWrappers() {
    document.querySelectorAll('#detail-tab-score details[data-wraps]').forEach(function (d) {
      var inner = document.getElementById(d.getAttribute('data-wraps'));
      d.hidden = !inner || inner.classList.contains('hidden');
    });
  }

  function stepScore(side, delta) {
    var input = $('#score-input-' + side);
    if (!input) return;
    var v = parseInt(input.value, 10);
    input.value = Math.max(0, (Number.isFinite(v) ? v : 0) + delta);
    var other = $('#score-input-' + (side === 'a' ? 'b' : 'a'));
    if (other && other.value === '') other.value = 0;  // one tap gives a complete scoreline
    input.dispatchEvent(new Event('input', { bubbles: true }));
  }

  function updateWinnerPreview() {
    var out = $('#score-winner-preview');
    if (!out) return;
    var a = $('#score-input-a'), b = $('#score-input-b'), sel = $('#score-winner');
    var nameA = ($('#score-label-a') || {}).textContent || 'Side A';
    var nameB = ($('#score-label-b') || {}).textContent || 'Side B';
    if (!a || !b || a.value === '' || b.value === '') { out.textContent = 'Enter both scores to record the result.'; out.dataset.state = 'empty'; return; }
    var pick = sel ? sel.value : '';
    var ending = currentEnding();
    var level = Number(a.value) === Number(b.value);
    if (ending === 'pens' && pick !== 'a' && pick !== 'b') {
      var k1 = readPens(1), k2 = readPens(2);
      if (!level) { out.textContent = 'A shoot-out only follows a level score.'; out.dataset.state = 'warn'; }
      else if (k1 == null || k2 == null) { out.textContent = 'Enter the shoot-out score.'; out.dataset.state = 'warn'; }
      else if (k1 === k2) { out.textContent = 'The shoot-out cannot end level.'; out.dataset.state = 'warn'; }
      else { out.textContent = 'Winner: ' + (k1 > k2 ? nameA : nameB) + ' on penalties (' + k1 + '–' + k2 + ')'; out.dataset.state = 'ok'; }
      return;
    }
    if (!level && pick !== 'a' && pick !== 'b' && pick !== 'draw') {
      out.textContent = 'Winner: ' + (Number(a.value) > Number(b.value) ? nameA : nameB) + (ending === 'aet' ? ' after extra time' : '');
      out.dataset.state = 'ok';
      return;
    }
    if (pick === 'a' || pick === 'b') {
      out.textContent = 'Winner: ' + (pick === 'a' ? nameA : nameB) + (Number(a.value) === Number(b.value) ? ' (level score, winner chosen below)' : '');
      out.dataset.state = 'ok';
    } else if (pick === 'draw') {
      out.textContent = 'Draw'; out.dataset.state = 'ok';
    } else {
      out.textContent = $('#score-ending') && !$('#score-ending').hidden ? 'Level score: choose Penalties and enter the shoot-out.' : 'Level score: open "Winner override" and pick who goes through.';
      out.dataset.state = 'warn';
    }
  }

  /* ============================================================
     5v5 Team KDA Grid (MLBB / Valorant / CS2 / CoD)
  ============================================================ */
  function is5v5TeamGame() {
    var cfg = window.TOC_CONFIG || {};
    var slug = String(cfg.gameSlug || '').toLowerCase();
    var teamSlugs = [
      'mlbb', 'mobile-legends', 'mobilelegends',
      'valorant',
      'cs2', 'csgo', 'cs:go', 'counter-strike', 'counterstrike',
      'cod', 'callofduty', 'call-of-duty',
    ];
    if (teamSlugs.indexOf(slug) !== -1) return true;
    var cat = String(cfg.gameCategory || '').toUpperCase();
    return cat === 'MOBA' || cat === 'FPS' || cat === 'TACTICAL';
  }

  function team5v5GameLabel() {
    var slug = String((window.TOC_CONFIG || {}).gameSlug || '').toLowerCase();
    if (slug === 'mlbb' || slug.indexOf('mobile-legends') !== -1 || slug === 'mobilelegends') return 'MLBB';
    if (slug === 'valorant') return 'Valorant';
    if (slug.indexOf('cs') === 0 || slug.indexOf('counter') === 0) return 'CS2';
    if (slug === 'cod' || slug.indexOf('callofduty') !== -1 || slug.indexOf('call-of-duty') !== -1) return 'Call of Duty';
    return 'MOBA / Tactical';
  }

  function team5v5ScoreColumnLabel() {
    // Game-specific label for the per-player "score" column in the grid.
    var slug = String((window.TOC_CONFIG || {}).gameSlug || '').toLowerCase();
    if (slug === 'mlbb' || slug.indexOf('mobile-legends') !== -1 || slug === 'mobilelegends') return 'Gold';
    if (slug === 'valorant') return 'ACS';
    return 'Score';
  }

  function _team5v5Escape(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function _team5v5OptionsFor(candidates, lockedUserId) {
    // Build <option> set for a player-picker. V2.2 option-text format:
    //   - With Game Passport: "<passport_ign> (<platform_name>)"
    //                         e.g. "1W Pandaaa (Gunda)"
    //                         (parenthetical suppressed when they match,
    //                          to avoid noisy "Pandaaa (Pandaaa)")
    //   - Without Game Passport: just "<platform_name>"
    // The platform sub-line under the <select> still renders for locked rows
    // (see _team5v5BuildRow) — that's the per-row display, separate from the
    // dropdown text.
    var opts = '<option value="">— pick player —</option>';
    var seen = false;
    (candidates || []).forEach(function (c) {
      var sel = (lockedUserId != null && Number(c.user_id) === Number(lockedUserId)) ? ' selected' : '';
      if (sel) seen = true;
      var displayName;
      if (c.passport_ign) {
        var plat = (c.platform_name || '').trim();
        if (plat && plat.toLowerCase() !== c.passport_ign.toLowerCase()) {
          displayName = c.passport_ign + ' (' + plat + ')';
        } else {
          displayName = c.passport_ign;
        }
      } else {
        displayName = (c.platform_name || '').trim() || c.label || ('User #' + c.user_id);
      }
      opts += '<option value="' + Number(c.user_id) + '"' + sel + '>' + _team5v5Escape(displayName) + '</option>';
    });
    // Sub-swap edge case: locked user_id isn't on the listed starter roster.
    if (lockedUserId != null && !seen) {
      opts += '<option value="' + Number(lockedUserId) + '" selected>(locked: user #' + Number(lockedUserId) + ')</option>';
    }
    return opts;
  }

  function _team5v5FindCandidate(candidates, userId) {
    if (userId == null || !candidates) return null;
    for (var i = 0; i < candidates.length; i++) {
      if (Number(candidates[i].user_id) === Number(userId)) return candidates[i];
    }
    return null;
  }

  function _team5v5BuildRow(side, idx, candidates, lockedUserId, aiIgn, p) {
    // ``side`` ∈ {'a','b'} — which team panel this row belongs to.
    // ``lockedUserId`` non-null = AI mapped this row to a known user.
    // ``p`` is the AI-extracted player row (post-validation) when AI ran.
    var locked = lockedUserId != null;
    var agent = (p && p.agent   != null) ? p.agent   : '';
    var k     = (p && p.kills   != null) ? p.kills   : '';
    var d     = (p && p.deaths  != null) ? p.deaths  : '';
    var a     = (p && p.assists != null) ? p.assists : '';
    var acs   = (p && p.acs     != null) ? p.acs     : '';
    var econ  = (p && p.econ    != null) ? p.econ    : '';
    var fb    = (p && p.fb      != null) ? p.fb      : '';
    var plant = (p && p.plants  != null) ? p.plants  : '';
    var defu  = (p && p.defuses != null) ? p.defuses : '';

    var pickerCls = locked
      ? 'w-full bg-dc-panel border border-emerald-500/30 text-white text-xs rounded px-2 py-1.5 focus:border-theme outline-none'
      : 'w-full bg-dc-bg border border-amber-500/40 text-white text-xs rounded px-2 py-1.5 focus:border-theme outline-none';

    // Platform-name sub-line — shown under the picker when locked AND the
    // platform name differs from the Game Passport IGN (otherwise redundant).
    var platformSub = '';
    if (locked) {
      var lockedCand = _team5v5FindCandidate(candidates, lockedUserId);
      var platName = (lockedCand && lockedCand.platform_name) || (p && p.matched_platform_name) || '';
      var ignName  = (lockedCand && lockedCand.passport_ign)  || (p && p.matched_label)         || '';
      if (platName && platName.toLowerCase() !== (ignName || '').toLowerCase()) {
        platformSub = '<div class="text-[9px] text-dc-text/50 mt-0.5 truncate" title="Platform: ' + _team5v5Escape(platName) + '">Platform: <span class="text-dc-text/70">' + _team5v5Escape(platName) + '</span></div>';
      }
    }
    // AI raw IGN hint — shown only when no auto-match (admin needs context).
    var ignHint = (!locked && aiIgn)
      ? '<div class="text-[9px] font-mono text-amber-400/80 mt-0.5 truncate" title="' + _team5v5Escape(aiIgn) + '">Detected: ' + _team5v5Escape(aiIgn) + '</div>'
      : '';

    var numCell = function (val, statKey, ph, max) {
      return '<td class="px-1 py-2"><input type="number" min="0" max="' + max + '" value="' + _team5v5Escape(val) + '" data-team5v5-stat="' + statKey + '" class="w-12 bg-dc-bg border border-dc-border rounded px-1.5 py-1 text-white text-xs text-center focus:border-theme outline-none" placeholder="' + ph + '"></td>';
    };

    return '<tr class="border-t border-dc-border/30" data-team5v5-row data-team5v5-side="' + side + '" data-team5v5-idx="' + idx + '">'
      // Player column — wider, sticky-feeling so the IGN stays visible while scrolling stats
      + '<td class="px-2 py-2 align-top min-w-[180px]">'
      +   '<select class="' + pickerCls + '" data-team5v5-player>'
      +     _team5v5OptionsFor(candidates, lockedUserId)
      +   '</select>'
      +   platformSub
      +   ignHint
      + '</td>'
      // Agent column — short text input
      + '<td class="px-1 py-2 align-top min-w-[80px]">'
      +   '<input type="text" maxlength="24" value="' + _team5v5Escape(agent) + '" data-team5v5-stat="agent" class="w-full bg-dc-bg border border-dc-border rounded px-1.5 py-1 text-white text-xs focus:border-theme outline-none" placeholder="Agent">'
      + '</td>'
      // KDA + ACS
      + numCell(k,   'kills',   'K',   99)
      + numCell(d,   'deaths',  'D',   99)
      + numCell(a,   'assists', 'A',   99)
      + '<td class="px-1 py-2"><input type="number" min="0" max="200000" value="' + _team5v5Escape(acs) + '" data-team5v5-stat="acs" class="w-16 bg-dc-bg border border-dc-border rounded px-1.5 py-1 text-white text-xs text-center focus:border-theme outline-none" placeholder="0"></td>'
      // V2: Econ, FB, Plants, Defuses
      + numCell(econ,  'econ',    'Econ', 99)
      + numCell(fb,    'fb',      'FB',   99)
      + numCell(plant, 'plants',  'P',    99)
      + numCell(defu,  'defuses', 'D',    99)
      + '</tr>';
  }

  function _team5v5BuildPanel(side, teamName, candidates, players) {
    // ``players`` may be empty (initial render) or a 5-element AI mapping.
    var rows = '';
    var acsLabel = team5v5ScoreColumnLabel();
    for (var i = 0; i < 5; i++) {
      var p = (players && players[i]) || null;
      var lockedUserId = p ? p.user_id : null;
      var ign = p ? p.ign : '';
      rows += _team5v5BuildRow(side, i, candidates, lockedUserId, ign, p);
    }
    var emptyRosterBanner = (!candidates || !candidates.length)
      ? '<div class="px-3 py-1.5 text-[10px] text-amber-300 bg-amber-500/10 border-b border-amber-500/30">No locked roster — pick each player manually after extraction.</div>'
      : '';
    var headerSide = side === 'a' ? 'A' : 'B';
    // 10-column V2 header. The whole table scrolls horizontally inside its
    // overflow-x-auto parent on narrow viewports.
    return '<div class="px-3 py-2 bg-dc-panel/60 border-b border-dc-border/40 flex items-center justify-between">'
      +   '<div class="flex items-center gap-2">'
      +     '<span class="text-[9px] font-mono text-dc-text/60 uppercase tracking-widest">Team ' + headerSide + '</span>'
      +     '<span class="text-xs font-bold text-white truncate">' + _team5v5Escape(teamName || ('Team ' + headerSide)) + '</span>'
      +   '</div>'
      +   '<span class="text-[9px] font-mono text-dc-text/40">' + (candidates ? candidates.length : 0) + ' starter(s)</span>'
      + '</div>'
      + emptyRosterBanner
      + '<div class="overflow-x-auto"><table class="text-xs" style="min-width:100%;">'
      +   '<thead class="bg-dc-bg/50">'
      +     '<tr class="text-[9px] font-bold text-dc-text/70 uppercase tracking-widest">'
      +       '<th class="px-2 py-1.5 text-left">Player</th>'
      +       '<th class="px-1 py-1.5 text-center">Agent</th>'
      +       '<th class="px-1 py-1.5 text-center">K</th>'
      +       '<th class="px-1 py-1.5 text-center">D</th>'
      +       '<th class="px-1 py-1.5 text-center">A</th>'
      +       '<th class="px-1 py-1.5 text-center">' + _team5v5Escape(acsLabel) + '</th>'
      +       '<th class="px-1 py-1.5 text-center">Econ</th>'
      +       '<th class="px-1 py-1.5 text-center">FB</th>'
      +       '<th class="px-1 py-1.5 text-center">Plant</th>'
      +       '<th class="px-1 py-1.5 text-center">Defuse</th>'
      +     '</tr>'
      +   '</thead>'
      +   '<tbody>' + rows + '</tbody>'
      + '</table></div>';
  }

  function renderTeam5v5Grid(m, data) {
    // ``data`` shape: {participant1_candidates, participant2_candidates,
    //                  [participant1_players], [participant2_players]}
    if (!m) return;
    var panelA = $('#team-5v5-panel-a');
    var panelB = $('#team-5v5-panel-b');
    if (!panelA || !panelB) return;
    var nameA = m.participant1_name || 'Team A';
    var nameB = m.participant2_name || 'Team B';
    var candA = (data && data.participant1_candidates) || [];
    var candB = (data && data.participant2_candidates) || [];
    var playersA = (data && data.participant1_players) || null;
    var playersB = (data && data.participant2_players) || null;
    panelA.innerHTML = _team5v5BuildPanel('a', nameA, candA, playersA);
    panelB.innerHTML = _team5v5BuildPanel('b', nameB, candB, playersB);
  }

  // Cached rosters keyed by matchId so we don't re-fetch when the admin
  // re-selects the same match.
  var _team5v5RosterCache = {};

  async function fetchTeam5v5Rosters(m) {
    if (!m || !m.id) return;
    var cached = _team5v5RosterCache[m.id];
    if (cached) {
      renderTeam5v5Grid(m, cached);
      return;
    }
    try {
      var resp = await API.get('matches/' + m.id + '/team-5v5-rosters/');
      _team5v5RosterCache[m.id] = resp;
      // Only re-render if this match is still the selected one.
      if (selectedMatchId === m.id) renderTeam5v5Grid(m, resp);
    } catch (e) {
      // Non-fatal — admin can still run AI extract; mapping just won't auto-link.
      console.warn('[team-5v5] roster fetch failed', e);
    }
  }

  function onTeam5v5FilePicked() {
    var input = $('#team-5v5-file');
    var label = $('#team-5v5-filename');
    if (!input || !label) return;
    var f = input.files && input.files[0];
    label.textContent = f ? f.name : 'Choose scoreboard screenshot…';
  }

  // ─── AI extraction progress UI ────────────────────────────────────────
  // "Soft progress" bar — fills toward 95% based on elapsed time so the admin
  // sees the bar move during the ~60s Gemini call without us lying about
  // actual completion. Hits 100% only when the response actually lands.
  // Stage messages cycle to give the wait a sense of motion.
  var _team5v5ProgressTimer = null;
  var _team5v5ProgressStart = 0;
  var _team5v5Stages = [
    { at: 0,  msg: 'Uploading screenshot…' },
    { at: 4,  msg: 'Processing image…' },
    { at: 10, msg: 'Reading scoreboard layout…' },
    { at: 22, msg: 'Identifying teams by colour…' },
    { at: 35, msg: 'Extracting player KDA…' },
    { at: 50, msg: 'Reading agents + economy…' },
    { at: 65, msg: 'Matching roster IGNs…' },
    { at: 85, msg: 'Almost there…' },
  ];

  function _team5v5UpdateProgress() {
    var elapsedSec = (Date.now() - _team5v5ProgressStart) / 1000;
    // 0..60s → 0..85% linearly; 60..90s → 85..95% slowing; 90s+ stays at 95%.
    var pct;
    if (elapsedSec < 60)      pct = (elapsedSec / 60) * 85;
    else if (elapsedSec < 90) pct = 85 + ((elapsedSec - 60) / 30) * 10;
    else                       pct = 95;

    var fill  = $('#team-5v5-progress-fill');
    var pctEl = $('#team-5v5-progress-percent');
    var msgEl = $('#team-5v5-progress-message-text');

    if (fill)  fill.style.width = pct.toFixed(1) + '%';
    if (pctEl) pctEl.textContent = Math.floor(pct) + '%';

    if (msgEl) {
      var stage = _team5v5Stages[0];
      for (var i = _team5v5Stages.length - 1; i >= 0; i--) {
        if (elapsedSec >= _team5v5Stages[i].at) { stage = _team5v5Stages[i]; break; }
      }
      if (msgEl.textContent !== stage.msg) msgEl.textContent = stage.msg;
    }
  }

  function _team5v5StartProgress() {
    var wrap = $('#team-5v5-progress');
    if (!wrap) return;
    wrap.classList.remove('hidden');
    _team5v5ProgressStart = Date.now();
    if (_team5v5ProgressTimer) clearInterval(_team5v5ProgressTimer);
    _team5v5UpdateProgress();
    _team5v5ProgressTimer = setInterval(_team5v5UpdateProgress, 200);
  }

  function _team5v5StopProgress(success) {
    if (_team5v5ProgressTimer) {
      clearInterval(_team5v5ProgressTimer);
      _team5v5ProgressTimer = null;
    }
    var wrap  = $('#team-5v5-progress');
    var fill  = $('#team-5v5-progress-fill');
    var pctEl = $('#team-5v5-progress-percent');
    var msgEl = $('#team-5v5-progress-message-text');

    if (success && fill && pctEl) {
      // Jump to 100% with a satisfying "Complete!" beat, then hide.
      fill.style.width = '100%';
      pctEl.textContent = '100%';
      if (msgEl) msgEl.textContent = 'Complete!';
      setTimeout(function () {
        if (wrap)  wrap.classList.add('hidden');
        if (fill)  fill.style.width = '0%';
        if (pctEl) pctEl.textContent = '0%';
        if (msgEl) msgEl.textContent = 'Initialising…';
      }, 700);
    } else {
      // Error / abort / match switch — reset and hide silently.
      if (wrap)  wrap.classList.add('hidden');
      if (fill)  fill.style.width = '0%';
      if (pctEl) pctEl.textContent = '0%';
      if (msgEl) msgEl.textContent = 'Initialising…';
    }
  }

  async function extractTeam5v5AI() {
    if (!selectedMatchId) { toast('Select a match first.', 'error'); return; }
    var input = $('#team-5v5-file');
    var btn   = $('#team-5v5-extract-btn');
    if (!input || !btn) return;

    var f = input.files && input.files[0];
    if (!f) { toast('Choose a screenshot file first.', 'info'); return; }
    if (f.size > 8 * 1024 * 1024) {
      toast('Screenshot too large (max 8 MB).', 'error');
      return;
    }

    var span = btn.querySelector('span');
    var origText = span ? span.textContent : 'Extract';
    btn.disabled = true;
    btn.classList.add('opacity-70', 'cursor-wait');
    if (span) span.textContent = 'Extracting…';
    var submitBtn = document.querySelector('[data-click="TOC.matches.submitScore"]');
    if (submitBtn) submitBtn.disabled = true;
    _team5v5StartProgress();

    try {
      var fd = new FormData();
      fd.append('match_id', String(selectedMatchId));
      fd.append('screenshot', f);
      // V2 Valorant extraction (10 players × full economy stats) routinely
      // takes 60-90s on Gemini Flash with the detailed prompt. We give it a
      // 2-minute window so a slow-but-correct response isn't aborted client-side.
      var resp = await API('brackets/team-5v5-score-screenshot/', {
        method:  'POST',
        body:    fd,
        timeout: 120000,
      });
      // Cache the rosters Gemini returned (they're authoritative for this run).
      _team5v5RosterCache[selectedMatchId] = {
        participant1_candidates: resp.participant1_candidates || [],
        participant2_candidates: resp.participant2_candidates || [],
      };
      _team5v5StopProgress(true);
      _applyTeam5v5AIResult(resp);
    } catch (e) {
      _team5v5StopProgress(false);
      toast('Scoreboard scan failed: ' + (e?.message || 'Unknown error'), 'error');
    } finally {
      btn.disabled = false;
      btn.classList.remove('opacity-70', 'cursor-wait');
      if (span) span.textContent = origText;
      if (submitBtn) submitBtn.disabled = false;
    }
  }

  function _applyTeam5v5AIResult(resp) {
    if (!resp) { toast('Scan returned no data.', 'error'); return; }

    var m = allMatches.find(function (x) { return x.id === selectedMatchId; }) || {
      id: selectedMatchId,
      participant1_name: resp.participant1_name,
      participant2_name: resp.participant2_name,
    };

    // Re-render both panels with the AI-mapped players + freshly cached rosters.
    renderTeam5v5Grid(m, {
      participant1_candidates: resp.participant1_candidates || [],
      participant2_candidates: resp.participant2_candidates || [],
      participant1_players:    resp.participant1_players    || [],
      participant2_players:    resp.participant2_players    || [],
    });

    // V2: always populate team-score inputs. The banner numbers are read
    // reliably even when slot mapping (which team is participant1 vs 2) is
    // uncertain — we keep a SEPARATE warning toast for that case so the admin
    // verifies the slot order, not the digits.
    var inputA = $('#score-input-a');
    var inputB = $('#score-input-b');
    var p1Score = (resp.participant1_score != null) ? resp.participant1_score : resp.team_a_score;
    var p2Score = (resp.participant2_score != null) ? resp.participant2_score : resp.team_b_score;
    if (inputA && p1Score != null) {
      inputA.value = String(p1Score);
      inputA.dispatchEvent(new Event('input', { bubbles: true }));
    }
    if (inputB && p2Score != null) {
      inputB.value = String(p2Score);
      inputB.dispatchEvent(new Event('input', { bubbles: true }));
    }

    var teamConf = String(resp.team_mapping_confidence || 'none').toLowerCase();
    if (teamConf !== 'high') {
      var seenLabel = '';
      try {
        var ta = (resp.team_a && resp.team_a.team_name) || '';
        var tb = (resp.team_b && resp.team_b.team_name) || '';
        var sa = (resp.team_a_score != null) ? resp.team_a_score : (resp.team_a && resp.team_a.score);
        var sb = (resp.team_b_score != null) ? resp.team_b_score : (resp.team_b && resp.team_b.score);
        if (ta && tb) seenLabel = ' (Detected: ' + ta + ' ' + sa + '–' + sb + ' ' + tb + ')';
      } catch (_) { /* ignore */ }
      toast('Team detection confidence ' + teamConf + ' — verify which team is A vs B before submitting.' + seenLabel, 'warning');
    }

    // Player-level summary toast.
    var p1Players = Array.isArray(resp.participant1_players) ? resp.participant1_players : [];
    var p2Players = Array.isArray(resp.participant2_players) ? resp.participant2_players : [];
    var totalRows = p1Players.length + p2Players.length;
    var matched = p1Players.concat(p2Players).filter(function (r) {
      return r && r.user_id != null && r.mapping_confidence !== 'none';
    }).length;
    var needsCheck = totalRows - matched;
    var p1Count = (resp.participant1_candidates || []).length;
    var p2Count = (resp.participant2_candidates || []).length;

    if (p1Count === 0 || p2Count === 0) {
      // Edge case: no locked starter roster on at least one side.
      var which = (p1Count === 0 && p2Count === 0)
        ? 'both teams'
        : (p1Count === 0 ? (resp.participant1_name || 'Team A') : (resp.participant2_name || 'Team B'));
      toast(which + ' has no locked starter roster — pick each player manually before submitting.', 'warning');
    } else if (needsCheck === 0 && totalRows > 0) {
      toast('Auto-matched ' + matched + '/' + totalRows + ' players. Review and submit.', 'success');
    } else if (matched === 0) {
      toast('Couldn’t match any players to your roster — please pick each row manually.', 'warning');
    } else {
      toast('Auto-matched ' + matched + '/' + totalRows + ' players. ' + needsCheck + ' need manual verification.', 'warning');
    }
  }

  function _team5v5ReadSide(side) {
    // Read the live grid state for one side ('a' or 'b'). Empty player picks
    // are still included so the backend can skip them — keeps the UI a faithful
    // mirror of what would be saved.
    var rows = document.querySelectorAll('[data-team5v5-row][data-team5v5-side="' + side + '"]');
    var out = [];
    rows.forEach(function (tr) {
      var sel = tr.querySelector('[data-team5v5-player]');
      var uid = sel ? Number(sel.value || 0) : 0;
      var row = { user_id: uid > 0 ? uid : null };
      tr.querySelectorAll('[data-team5v5-stat]').forEach(function (inp) {
        var key = inp.getAttribute('data-team5v5-stat');
        if (!key) return;
        if (key === 'agent') {
          row[key] = inp.value || '';
        } else {
          row[key] = Number(inp.value || 0);
        }
      });
      out.push(row);
    });
    return out;
  }

  async function saveTeam5v5Stats() {
    if (!selectedMatchId) { toast('Select a match first.', 'error'); return; }
    var btn = $('#team-5v5-save-btn');
    var span = btn ? btn.querySelector('span') : null;
    var origText = span ? span.textContent : 'Save Player Stats';

    var payload = {
      participant1_players: _team5v5ReadSide('a'),
      participant2_players: _team5v5ReadSide('b'),
    };
    var totalPicked = payload.participant1_players.concat(payload.participant2_players)
      .filter(function (r) { return r.user_id != null; }).length;
    if (totalPicked === 0) {
      toast('Pick at least one player before saving.', 'info');
      return;
    }

    if (btn) {
      btn.disabled = true;
      btn.classList.add('opacity-70', 'cursor-wait');
      if (span) span.textContent = 'Saving…';
    }
    try {
      var resp = await API.post('matches/' + selectedMatchId + '/team-5v5-player-stats/', payload);
      toast('Saved ' + (resp.saved_count || 0) + ' player stat row(s).', 'success');
      // Refresh cached saved-stats so a subsequent match-reselect shows what
      // we just wrote (not the stale AI snapshot we cached after extract).
      delete _team5v5RosterCache[selectedMatchId];
    } catch (e) {
      toast('Save failed: ' + (parseApiError(e) || 'Unknown error'), 'error');
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.classList.remove('opacity-70', 'cursor-wait');
        if (span) span.textContent = origText;
      }
    }
  }


  /* ============================================================
     AI Score Extractor (Gemini Vision OCR for 1v1 sports screens)
  ============================================================ */
  var _lastSportsScan = null;
  var _lastSportsDirection = null; // 'direct' (home->p1, away->p2) | 'swapped' (away->p1, home->p2)

  function _resetSportsSidePicker() {
    _lastSportsScan = null;
    _lastSportsDirection = null;
    var picker = $('#ai-score-side-picker');
    if (picker) {
      picker.innerHTML = '';
      picker.classList.add('hidden');
      picker.classList.remove(
        'border-amber-500/40', 'bg-amber-500/[0.08]',
        'border-emerald-500/35', 'bg-emerald-500/[0.07]'
      );
    }
  }

  function _formatSportsStatsSummary(homeStats, awayStats) {
    var h = (homeStats && typeof homeStats === 'object') ? homeStats : {};
    var a = (awayStats && typeof awayStats === 'object') ? awayStats : {};
    var parts = [];
    if (h.possession_pct != null || a.possession_pct != null) {
      parts.push('Poss ' + (h.possession_pct != null ? h.possession_pct + '%' : '–') + ' / ' + (a.possession_pct != null ? a.possession_pct + '%' : '–'));
    }
    if (h.shots != null || a.shots != null) {
      parts.push('Shots ' + (h.shots != null ? h.shots : '–') + ' / ' + (a.shots != null ? a.shots : '–'));
    }
    if (h.shots_on_target != null || a.shots_on_target != null) {
      parts.push('On Target ' + (h.shots_on_target != null ? h.shots_on_target : '–') + ' / ' + (a.shots_on_target != null ? a.shots_on_target : '–'));
    }
    if (h.passes_completed != null || a.passes_completed != null) {
      var hAcc = (h.pass_accuracy_pct != null) ? ' (' + h.pass_accuracy_pct + '%)' : '';
      var aAcc = (a.pass_accuracy_pct != null) ? ' (' + a.pass_accuracy_pct + '%)' : '';
      parts.push('Passes ' + (h.passes_completed != null ? h.passes_completed + hAcc : '–') + ' / ' + (a.passes_completed != null ? a.passes_completed + aAcc : '–'));
    }
    if (h.penalties != null || a.penalties != null) {
      parts.push('Pens ' + (h.penalties != null ? h.penalties : '–') + ' / ' + (a.penalties != null ? a.penalties : '–'));
    }
    return parts.join(' · ');
  }

  // Full-time screen stats that have no input of their own: kept from the screenshot read (or the saved match) and sent on save.
  // eFootball full-time screen, top to bottom (TCR-17). auto: worked out from other rows, not typed.
  var FOOTBALL_FIELDS = [
    { key: 'possession_pct', label: 'Possession', max: 100, pct: true },
    { key: 'shots', label: 'Shots', max: 99 },
    { key: 'shots_on_target', label: 'Shots on target', max: 99 },
    { key: 'fouls', label: 'Fouls', max: 99 },
    { key: 'offsides', label: 'Offsides', max: 99 },
    { key: 'corner_kicks', label: 'Corner kicks', max: 99 },
    { key: 'free_kicks', label: 'Free kicks', max: 99 },
    { key: 'passes_attempted', label: 'Passes', max: 9999 },
    { key: 'passes_completed', label: 'Successful passes', max: 9999 },
    { key: 'pass_accuracy_pct', label: 'Pass accuracy', pct: true, auto: true },
    { key: 'crosses', label: 'Crosses', max: 999 },
    { key: 'interceptions', label: 'Interceptions', max: 999 },
    { key: 'tackles', label: 'Tackles', max: 999 },
    { key: 'saves', label: 'Saves', max: 999 },
  ];
  var matchEnding = 'ft';
  var legacyPassAccuracy = { 1: null, 2: null };

  function fsInput(key, side) { return document.querySelector('#score-football-grid [data-fs="' + key + '"][data-side="' + side + '"]'); }
  function fsRead(key, side) {
    var el = fsInput(key, side);
    if (!el || el.value === '') return null;
    var n = parseInt(el.value, 10);
    return Number.isFinite(n) ? n : null;
  }
  function readPens(side) {
    var el = document.getElementById('score-football-t' + side + '-pens');
    if (!el || el.value === '') return null;
    var n = parseInt(el.value, 10);
    return Number.isFinite(n) && n >= 0 ? n : null;
  }

  function buildFootballGrid(nameA, nameB) {
    var grid = document.getElementById('score-football-grid');
    if (!grid) return;
    grid.dataset.nameA = nameA;
    grid.dataset.nameB = nameB;
    var cell = function (f, side) {
      var who = side === 1 ? nameA : nameB;
      if (f.auto) return '<output class="toc-fs__auto" data-fs-out="' + f.key + '" data-side="' + side + '" aria-label="' + esc(who + ' ' + f.label.toLowerCase()) + '">–</output>';
      return '<span class="toc-fs__in"><input type="number" min="0" max="' + f.max + '" inputmode="numeric" data-fs="' + f.key + '" data-side="' + side + '" aria-label="' + esc(who + ' ' + f.label.toLowerCase()) + '">' + (f.pct ? '<i aria-hidden="true">%</i>' : '') + '</span>';
    };
    grid.innerHTML = '<span class="toc-fs__who">' + esc(nameA) + '</span><span></span><span class="toc-fs__who is-b">' + esc(nameB) + '</span>'
      + FOOTBALL_FIELDS.map(function (f) { return cell(f, 1) + '<span class="toc-fs__label">' + f.label + '</span>' + cell(f, 2); }).join('');
    if (!grid.dataset.bound) {
      grid.dataset.bound = '1';
      grid.addEventListener('input', onFootballInput);
    }
  }

  function onFootballInput(e) {
    var el = e.target;
    if (!el || !el.dataset || !el.dataset.fs) return;
    delete el.dataset.auto;
    if (el.dataset.fs === 'possession_pct') {
      // Possession is a split: typing one side fills the other unless it was typed too.
      var other = fsInput('possession_pct', el.dataset.side === '1' ? 2 : 1);
      var v = parseInt(el.value, 10);
      if (other && (other.value === '' || other.dataset.auto)) {
        if (Number.isFinite(v) && v >= 0 && v <= 100) { other.value = String(100 - v); other.dataset.auto = '1'; }
        else if (el.value === '') { other.value = ''; }
      }
    }
    if (el.dataset.fs === 'passes_attempted' || el.dataset.fs === 'passes_completed') legacyPassAccuracy[el.dataset.side] = null;
    refreshFootballDerived();
  }

  function passAccuracy(side) {
    var att = fsRead('passes_attempted', side), done = fsRead('passes_completed', side);
    if (att && done != null && done <= att) return Math.round(done * 100 / att);
    return legacyPassAccuracy[side];
  }

  function refreshFootballDerived() {
    var grid = document.getElementById('score-football-grid');
    if (!grid) return;
    var issues = [];
    [1, 2].forEach(function (side) {
      var name = side === 1 ? grid.dataset.nameA : grid.dataset.nameB;
      var out = grid.querySelector('[data-fs-out="pass_accuracy_pct"][data-side="' + side + '"]');
      var acc = passAccuracy(side);
      if (out) out.textContent = acc == null ? '–' : acc + '%';
      [['shots_on_target', 'shots', 'more shots on target than shots'],
       ['passes_completed', 'passes_attempted', 'more successful passes than passes']].forEach(function (rule) {
        var x = fsRead(rule[0], side), y = fsRead(rule[1], side);
        var wrong = x != null && y != null && x > y;
        var el = fsInput(rule[0], side);
        if (el) el.setAttribute('aria-invalid', wrong ? 'true' : 'false');
        if (wrong) issues.push(name + ' has ' + rule[2] + '.');
      });
    });
    var p1 = fsRead('possession_pct', 1), p2 = fsRead('possession_pct', 2);
    if (p1 != null && p2 != null && Math.abs(p1 + p2 - 100) > 1) issues.push('Possession should add up to 100%.');
    var check = document.getElementById('score-football-check');
    if (check) { check.textContent = issues.join(' '); check.hidden = !issues.length; }
  }

  function fillFootballStats(s1, s2) {
    s1 = s1 || {}; s2 = s2 || {};
    FOOTBALL_FIELDS.forEach(function (f) {
      if (f.auto) return;
      [[1, s1], [2, s2]].forEach(function (pair) {
        var el = fsInput(f.key, pair[0]);
        if (!el) return;
        var v = pair[1][f.key];
        el.value = v == null ? '' : String(v);
        delete el.dataset.auto;
      });
    });
    // Older results stored a typed pass accuracy without the pass counts.
    legacyPassAccuracy = { 1: s1.passes_attempted ? null : (s1.pass_accuracy_pct || null), 2: s2.passes_attempted ? null : (s2.pass_accuracy_pct || null) };
    refreshFootballDerived();
  }

  /* -- How a knockout football match ended: full time, after extra time, or on penalties -- */
  function showEnding(m) {
    var box = $('#score-ending');
    if (!box) return;
    box.hidden = !(isFootballGame() && !isDrawAllowed(m));
    var fs = ((m && m.lobby_info) || {}).football_stats || {};
    var t1 = fs.team1 || {}, t2 = fs.team2 || {};
    var setPens = function (side, v) { var el = document.getElementById('score-football-t' + side + '-pens'); if (el) el.value = v ? String(v) : ''; };
    setPens(1, t1.penalties); setPens(2, t2.penalties);
    [1, 2].forEach(function (side) { var el = document.getElementById('score-football-t' + side + '-pens'); if (el) el.oninput = updateWinnerPreview; });
    var l1 = document.getElementById('score-football-t1-label-pens'), l2 = document.getElementById('score-football-t2-label-pens');
    if (l1) l1.textContent = m.participant1_name || 'Player 1';
    if (l2) l2.textContent = m.participant2_name || 'Player 2';
    setEnding(fs.decided_by || (fs.has_penalties ? 'pens' : 'ft'));
    applyExtraTimeSetting();
  }

  // Extra time is offered unless the organizer turned it off (TOC > Competition > Stats).
  function applyExtraTimeSetting() {
    var btn = document.querySelector('#score-ending [data-end="aet"]');
    var display = window.TOC && window.TOC.display;
    if (!btn || !display) return;
    display.load().then(function (d) {
      var off = d && d.match_stats && d.match_stats.extra_time === false;
      btn.hidden = off && matchEnding !== 'aet';  // a stored "after extra time" result stays editable
    });
  }

  // Player of the match: 0 = auto (the winner), 1 or 2 = the organizer's pick.
  var matchPotm = 0;
  function showPotm(m) {
    var box = $('#score-potm');
    if (!box) return;
    box.hidden = !(m && m.participant1_id && m.participant2_id);
    var a = $('#score-potm-a'), b = $('#score-potm-b');
    if (a) a.textContent = m.participant1_name || 'Player 1';
    if (b) b.textContent = m.participant2_name || 'Player 2';
    var stored = ((m && m.lobby_info) || {}).potm;
    setPotm(stored === 1 || stored === 2 ? stored : 0);
  }
  function setPotm(side) {
    matchPotm = side === 1 || side === 2 ? side : 0;
    $$('#score-potm [data-potm]').forEach(function (btn) { btn.setAttribute('aria-checked', String(Number(btn.dataset.potm) === matchPotm)); });
  }

  // A saved result is read-only until the organizer chooses Edit result, so a stray click cannot change it.
  var unlockedResults = {};
  function applyResultLock(m) {
    var tab = $('#detail-tab-score');
    var banner = $('#score-locked');
    if (!tab || !banner) return;
    var locked = !!(m && (m.state === 'completed' || m.state === 'forfeit') && !unlockedResults[m.id]);
    banner.hidden = !locked;
    tab.classList.toggle('is-locked', locked);
    tab.querySelectorAll('input, select, textarea, button').forEach(function (el) {
      if (el.hasAttribute('data-lock-keep')) return;
      if (locked) { if (!el.disabled) { el.disabled = true; el.setAttribute('data-lock-off', ''); } }
      else if (el.hasAttribute('data-lock-off')) { el.disabled = false; el.removeAttribute('data-lock-off'); }
    });
  }
  function unlockResult() {
    if (!selectedMatchId) return;
    unlockedResults[selectedMatchId] = true;
    var m = allMatches.find(function (x) { return x.id === selectedMatchId; });
    applyResultLock(m || { id: selectedMatchId });
    var first = $('#score-input-a');
    if (first) first.focus();
  }

  function setEnding(kind) {
    matchEnding = ['ft', 'aet', 'pens'].indexOf(kind) !== -1 ? kind : 'ft';
    $$('#score-ending [data-end]').forEach(function (b) { b.setAttribute('aria-checked', b.dataset.end === matchEnding ? 'true' : 'false'); });
    var so = $('#score-shootout');
    if (so) so.hidden = matchEnding !== 'pens';
    updateWinnerPreview();
  }

  function currentEnding() {
    var box = $('#score-ending');
    return box && !box.hidden ? matchEnding : 'ft';
  }

  function _fillSportsInputs(p1Score, p2Score, p1Stats, p2Stats, hasPenalties) {
    var inputA = $('#score-input-a');
    var inputB = $('#score-input-b');
    if (inputA && p1Score != null) {
      inputA.value = String(p1Score);
      inputA.dispatchEvent(new Event('input', { bubbles: true }));
    }
    if (inputB && p2Score != null) {
      inputB.value = String(p2Score);
      inputB.dispatchEvent(new Event('input', { bubbles: true }));
    }
    var s1 = (p1Stats && typeof p1Stats === 'object') ? p1Stats : {};
    var s2 = (p2Stats && typeof p2Stats === 'object') ? p2Stats : {};
    if (Object.keys(s1).length || Object.keys(s2).length) {
      fillFootballStats(s1, s2);
      var det = document.querySelector('details[data-wraps="score-football-stats"]');
      if (det) det.open = true;
    }
    if (hasPenalties && !$('#score-ending')?.hidden) {
      var a = document.getElementById('score-football-t1-pens'), b = document.getElementById('score-football-t2-pens');
      if (a && s1.penalties != null) a.value = String(s1.penalties);
      if (b && s2.penalties != null) b.value = String(s2.penalties);
      setEnding('pens');
    }
  }

  function _getCurrentMatchParticipantNames(resp) {
    var m = allMatches.find(function (x) { return x.id === selectedMatchId; });
    var p1 = (resp && resp.participant1_name) || (m && m.participant1_name) || 'Player 1';
    var p2 = (resp && resp.participant2_name) || (m && m.participant2_name) || 'Player 2';
    return { p1: p1, p2: p2 };
  }

  function _renderSportsAppliedBanner(resp, direction) {
    var picker = $('#ai-score-side-picker');
    if (!picker || !resp) return;
    var names = _getCurrentMatchParticipantNames(resp);
    var hName = resp.home_team || 'Home';
    var aName = resp.away_team || 'Away';
    var hs = resp.home_score;
    var as = resp.away_score;
    var p1Team = direction === 'swapped' ? aName : hName;
    var p2Team = direction === 'swapped' ? hName : aName;
    var p1Score = direction === 'swapped' ? as : hs;
    var p2Score = direction === 'swapped' ? hs : as;
    var p1Stats = direction === 'swapped' ? resp.away_stats : resp.home_stats;
    var p2Stats = direction === 'swapped' ? resp.home_stats : resp.away_stats;
    var statsSummary = _formatSportsStatsSummary(p1Stats, p2Stats);

    picker.classList.remove('hidden', 'border-amber-500/40', 'bg-amber-500/[0.08]');
    picker.classList.add('border-emerald-500/35', 'bg-emerald-500/[0.07]');
    picker.innerHTML =
      '<div class="flex items-start justify-between gap-2 flex-wrap">' +
        '<div class="space-y-0.5 min-w-0">' +
          '<div class="text-[11px] font-bold text-emerald-300">' +
            'Applied: ' + esc(names.p1) + ' (' + esc(p1Team) + ': ' + esc(String(p1Score)) + ') vs ' +
            esc(names.p2) + ' (' + esc(p2Team) + ': ' + esc(String(p2Score)) + ')' +
          '</div>' +
          (statsSummary
            ? '<div class="text-[10px] text-dc-text/80 font-mono">' + esc(statsSummary) + '</div>'
            : '') +
        '</div>' +
        '<div class="flex items-center gap-1.5 shrink-0">' +
          '<button type="button" data-click="TOC.matches.swapSportsSides" class="px-2.5 py-1 rounded bg-dc-bg border border-dc-border hover:border-amber-400/50 text-[10px] font-bold text-amber-200 uppercase tracking-wider transition-colors">Swap sides</button>' +
          '<button type="button" data-click="TOC.matches.dismissSportsSidePicker" class="px-2 py-1 rounded bg-dc-bg border border-dc-border hover:border-white/30 text-[10px] text-dc-text hover:text-white transition-colors">Dismiss</button>' +
        '</div>' +
      '</div>';
  }

  function _renderSportsSideChoicePrompt(resp) {
    var picker = $('#ai-score-side-picker');
    if (!picker || !resp) return;
    var names = _getCurrentMatchParticipantNames(resp);
    var hName = resp.home_team || 'Home';
    var aName = resp.away_team || 'Away';
    var hs = resp.home_score;
    var as = resp.away_score;
    var statsSummary = _formatSportsStatsSummary(resp.home_stats, resp.away_stats);

    picker.classList.remove('hidden', 'border-emerald-500/35', 'bg-emerald-500/[0.07]');
    picker.classList.add('border-amber-500/40', 'bg-amber-500/[0.08]');
    picker.innerHTML =
      '<div class="flex items-start justify-between gap-2">' +
        '<div class="space-y-1 min-w-0">' +
          '<div class="text-[11px] font-bold text-amber-300 uppercase tracking-wider">Confirm Team Sides</div>' +
          '<div class="text-xs text-white font-semibold">' +
            'Detected: <span class="text-amber-200">' + esc(hName) + ' ' + esc(String(hs)) + '</span> – <span class="text-amber-200">' + esc(String(as)) + ' ' + esc(aName) + '</span>' +
          '</div>' +
          (statsSummary
            ? '<div class="text-[10px] text-dc-text/80 font-mono">' + esc(statsSummary) + '</div>'
            : '') +
          '<p class="text-[11px] text-dc-text">In-game team names don\'t match OwnLobby usernames. Select which side is <strong class="text-white">' + esc(names.p1) + '</strong> so scores &amp; stats are placed accurately:</p>' +
        '</div>' +
        '<button type="button" data-click="TOC.matches.dismissSportsSidePicker" class="px-2 py-1 rounded bg-dc-bg border border-dc-border hover:border-white/30 text-[10px] text-dc-text hover:text-white shrink-0 transition-colors">Dismiss</button>' +
      '</div>' +
      '<div class="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-1">' +
        '<button type="button" data-click="TOC.matches.applySportsSideDirect" class="text-left px-3 py-2 rounded-lg bg-dc-bg border border-amber-500/30 hover:border-amber-400 hover:bg-amber-500/10 transition-colors">' +
          '<div class="text-[11px] font-bold text-white">' + esc(hName) + ' (' + esc(String(hs)) + ') = ' + esc(names.p1) + '</div>' +
          '<div class="text-[10px] text-dc-text/80 mt-0.5">' + esc(aName) + ' (' + esc(String(as)) + ') = ' + esc(names.p2) + '</div>' +
        '</button>' +
        '<button type="button" data-click="TOC.matches.applySportsSideSwapped" class="text-left px-3 py-2 rounded-lg bg-dc-bg border border-amber-500/30 hover:border-amber-400 hover:bg-amber-500/10 transition-colors">' +
          '<div class="text-[11px] font-bold text-white">' + esc(aName) + ' (' + esc(String(as)) + ') = ' + esc(names.p1) + '</div>' +
          '<div class="text-[10px] text-dc-text/80 mt-0.5">' + esc(hName) + ' (' + esc(String(hs)) + ') = ' + esc(names.p2) + '</div>' +
        '</button>' +
      '</div>';
  }

  function _applySportsSideMapping(direction) {
    if (!_lastSportsScan) return;
    var resp = _lastSportsScan;
    _lastSportsDirection = direction;
    if (direction === 'swapped') {
      _fillSportsInputs(
        resp.away_score,
        resp.home_score,
        resp.away_stats,
        resp.home_stats,
        !!resp.has_penalties
      );
    } else {
      _fillSportsInputs(
        resp.home_score,
        resp.away_score,
        resp.home_stats,
        resp.away_stats,
        !!resp.has_penalties
      );
    }
    _renderSportsAppliedBanner(resp, direction);
    var p1Score = direction === 'swapped' ? resp.away_score : resp.home_score;
    var p2Score = direction === 'swapped' ? resp.home_score : resp.away_score;
    toast('Applied ' + p1Score + '–' + p2Score + ' and match stats. Review and save.', 'success');
  }

  function applySportsSideDirect() {
    _applySportsSideMapping('direct');
  }

  function applySportsSideSwapped() {
    _applySportsSideMapping('swapped');
  }

  function swapSportsSides() {
    if (!_lastSportsScan) return;
    var nextDir = _lastSportsDirection === 'swapped' ? 'direct' : 'swapped';
    _applySportsSideMapping(nextDir);
  }

  function dismissSportsSidePicker() {
    _resetSportsSidePicker();
  }

  function onSportsFilePicked() {
    var input = $('#ai-score-file');
    var label = $('#ai-score-filename');
    if (!input || !label) return;
    var f = input.files && input.files[0];
    label.textContent = f ? f.name : 'Choose result screenshot…';
  }

  async function extractScoreViaAI() {
    if (!selectedMatchId) { toast('Select a match first.', 'error'); return; }
    var input = $('#ai-score-file');
    var btn   = $('#ai-score-extract-btn');
    if (!input || !btn) return;

    var f = input.files && input.files[0];
    if (!f) { toast('Choose a screenshot file first.', 'info'); return; }

    // Cap upload at 8 MB to match the backend ceiling (avoids burning a
    // round-trip on a doomed request).
    if (f.size > 8 * 1024 * 1024) {
      toast('Screenshot too large (max 8 MB).', 'error');
      return;
    }

    var span = btn.querySelector('span');
    var origText = span ? span.textContent : 'Extract';
    btn.disabled = true;
    btn.classList.add('opacity-70', 'cursor-wait');
    if (span) span.textContent = 'Extracting…';
    // Disable the score Submit while extracting so the admin can't race
    // a partial pre-fill into the API.
    var submitBtn = document.querySelector('[data-click="TOC.matches.submitScore"]');
    if (submitBtn) submitBtn.disabled = true;

    try {
      var fd = new FormData();
      fd.append('match_id', String(selectedMatchId));
      fd.append('screenshot', f);
      var resp = await API.post('brackets/sports-score-screenshot/', fd);
      _applySportsAIResult(resp);
    } catch (e) {
      toast('Scoreboard scan failed: ' + (e?.message || 'Unknown error'), 'error');
    } finally {
      btn.disabled = false;
      btn.classList.remove('opacity-70', 'cursor-wait');
      if (span) span.textContent = origText;
      if (submitBtn) submitBtn.disabled = false;
    }
  }

  function _applySportsAIResult(resp) {
    if (!resp) {
      toast('Scan returned no data.', 'error');
      return;
    }
    var inputA = $('#score-input-a');
    var inputB = $('#score-input-b');
    if (!inputA || !inputB) return;

    _lastSportsScan = resp;
    var confidence = String(resp.mapping_confidence || 'none').toLowerCase();
    var direction = String(resp.mapping_direction || '').toLowerCase();
    var p1 = resp.participant1_score;
    var p2 = resp.participant2_score;

    if (confidence === 'high' && p1 != null && p2 != null) {
      // Confident slot mapping — pre-fill both scores and match stats, and
      // still offer a 1-click Swap sides control in case the organizer wants to flip.
      var resolvedDir = (direction === 'swapped') ? 'swapped' : 'direct';
      _lastSportsDirection = resolvedDir;
      var p1Stats = resp.participant1_stats || (resolvedDir === 'swapped' ? resp.away_stats : resp.home_stats);
      var p2Stats = resp.participant2_stats || (resolvedDir === 'swapped' ? resp.home_stats : resp.away_stats);
      _fillSportsInputs(p1, p2, p1Stats, p2Stats, !!resp.has_penalties);
      _renderSportsAppliedBanner(resp, resolvedDir);
      toast('Scanned ' + p1 + '–' + p2 + ' and match stats. Review and submit.', 'success');
      return;
    }

    // Low / none confidence — ask the organizer to pick which detected side
    // belongs to Participant 1 vs Participant 2 instead of guessing blindly.
    _lastSportsDirection = null;
    _renderSportsSideChoicePrompt(resp);
    var picker = $('#ai-score-side-picker');
    if (picker && typeof picker.scrollIntoView === 'function') {
      picker.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
    toast('Team names did not match usernames — select which side belongs to whom above.', 'warning');
  }


  /* -- Football Stats Editor (eFootball / SPORTS games) -- */
  function isFootballGame() {
    var cfg = window.TOC_CONFIG || {};
    var slug = String(cfg.gameSlug || '').toLowerCase();
    // Same list as tournament_stats.FOOTBALL_SLUGS; the SPORTS category also holds Rocket League.
    return ['efootball', 'pes', 'fifa', 'fc', 'eafc', 'ea-fc', 'ea-sports-fc', 'fc24', 'fc25', 'fc26', 'football'].indexOf(slug) !== -1;
  }

  function renderFootballStatsEditor(m) {
    var section = document.getElementById('score-football-stats');
    if (!section) return;
    showEnding(m || {});
    if (!isFootballGame()) { section.classList.add('hidden'); return; }
    section.classList.remove('hidden');
    buildFootballGrid(m.participant1_name || 'Player 1', m.participant2_name || 'Player 2');
    var existing = ((m.lobby_info || {}).football_stats) || {};
    if (typeof existing !== 'object') existing = {};
    fillFootballStats(existing.team1, existing.team2);
  }

  // Only the rows that were filled in, so an empty form never saves a match full of zeros.
  function collectFootballStats(m) {
    if (!isFootballGame()) return null;
    var t1 = { display_name: m.participant1_name || 'Player 1' };
    var t2 = { display_name: m.participant2_name || 'Player 2' };
    var any = false;
    FOOTBALL_FIELDS.forEach(function (f) {
      [[1, t1], [2, t2]].forEach(function (pair) {
        var v = f.auto ? passAccuracy(pair[0]) : fsRead(f.key, pair[0]);
        if (v != null) { pair[1][f.key] = v; any = true; }
      });
    });
    var ending = currentEnding();
    if (ending === 'pens') { t1.penalties = readPens(1) || 0; t2.penalties = readPens(2) || 0; }
    if (!any && ending === 'ft') return null;
    return { team1: t1, team2: t2, has_penalties: ending === 'pens', decided_by: ending };
  }

  /* -- Series Panel (BO3/BO5) -- */
  function renderSeriesPanel(m) {
    var bestOf = (m && m.best_of) || 1;
    var _rawGs2 = (m && m.game_scores) || [];
    if (typeof _rawGs2 === 'string') { try { _rawGs2 = JSON.parse(_rawGs2); } catch (_e) { _rawGs2 = []; } }
    if (_rawGs2 && typeof _rawGs2 === 'object' && !Array.isArray(_rawGs2) && Array.isArray(_rawGs2.maps)) {
      _rawGs2 = _rawGs2.maps.map(function(mp, i) {
        return { game: i+1, p1_score: mp.team1_rounds||0, p2_score: mp.team2_rounds||0, map_name: mp.map_name||'' };
      });
    }
    var games = Array.isArray(_rawGs2) ? _rawGs2 : [];

    // Update BO buttons
    [1, 3, 5].forEach(function (bo) {
      var btn = $('#bo-btn-' + bo);
      if (!btn) return;
      btn.setAttribute('aria-pressed', bo === bestOf ? 'true' : 'false');
      if (bo === bestOf) {
        btn.classList.add('border-theme', 'text-theme', 'bg-theme/10');
        btn.classList.remove('border-dc-border', 'text-dc-text', 'bg-dc-surface');
      } else {
        btn.classList.remove('border-theme', 'text-theme', 'bg-theme/10');
        btn.classList.add('border-dc-border', 'text-dc-text', 'bg-dc-surface');
      }
    });

    var scorecard = $('#series-scorecard');
    var bo1Inputs = $('#bo1-score-inputs');
    var progressLabel = $('#series-progress-label');

    if (bestOf === 1) {
      if (scorecard) scorecard.classList.add('hidden');
      if (bo1Inputs) bo1Inputs.classList.remove('hidden');
      if (progressLabel) progressLabel.classList.add('hidden');
      return;
    }

    // BO3 or BO5
    if (scorecard) scorecard.classList.remove('hidden');
    if (bo1Inputs) bo1Inputs.classList.add('hidden');

    var winsNeeded = Math.floor(bestOf / 2) + 1;
    var p1Wins = games.filter(function (g) { return g.winner_slot === 1; }).length;
    var p2Wins = games.filter(function (g) { return g.winner_slot === 2; }).length;

    if (progressLabel) {
      progressLabel.classList.remove('hidden');
      progressLabel.textContent = 'BO' + bestOf + ' | ' + p1Wins + '–' + p2Wins;
    }

    var gamesList = $('#series-games-list');
    if (!gamesList) return;

    if (!games.length) {
      gamesList.innerHTML = '<p class="text-xs text-dc-text/50 text-center py-2">No games recorded yet</p>';
      return;
    }

    var p1Name = (m && m.participant1_name) || 'Team A';
    var p2Name = (m && m.participant2_name) || 'Team B';

    gamesList.innerHTML = games.map(function (g) {
      var w1 = g.winner_slot === 1;
      var w2 = g.winner_slot === 2;
      return '<div class="flex items-center gap-3 px-3 py-2 rounded-lg bg-dc-bg border border-dc-border/40">' +
        '<span class="text-xs text-dc-text/50 font-mono w-12 shrink-0">G' + g.game + '</span>' +
        '<span class="flex-1 text-right text-xs ' + (w1 ? 'text-dc-success font-bold' : 'text-dc-textBright') + ' truncate">' + esc(p1Name) + '</span>' +
        '<span class="font-mono font-black text-sm text-white px-3 py-0.5 rounded bg-dc-panel border border-dc-border">' + g.p1 + ' – ' + g.p2 + '</span>' +
        '<span class="flex-1 text-left text-xs ' + (w2 ? 'text-dc-success font-bold' : 'text-dc-textBright') + ' truncate">' + esc(p2Name) + '</span>' +
        '</div>';
    }).join('');
  }

  async function setBestOf(bo) {
    if (!selectedMatchId) return;
    try {
      await API('matches/' + selectedMatchId + '/series/', { method: 'PATCH', body: JSON.stringify({ best_of: bo }), headers: { 'Content-Type': 'application/json' } });
      var m = allMatches.find(function (x) { return x.id === selectedMatchId; });
      if (m) { m.best_of = bo; renderSeriesPanel(m); }
      toast('Series format set to BO' + bo, 'success');
    } catch (e) { toast(e.message || 'Failed to set format', 'error'); }
  }

  function openAddGameScore() {
    if (!selectedMatchId) return;
    var m = allMatches.find(function (x) { return x.id === selectedMatchId; });
    var _rawGs3 = (m && m.game_scores) || [];
    if (typeof _rawGs3 === 'string') { try { _rawGs3 = JSON.parse(_rawGs3); } catch (_e) { _rawGs3 = []; } }
    if (_rawGs3 && typeof _rawGs3 === 'object' && !Array.isArray(_rawGs3) && Array.isArray(_rawGs3.maps)) {
      _rawGs3 = _rawGs3.maps.map(function(mp, i) {
        return { game: i+1, p1_score: mp.team1_rounds||0, p2_score: mp.team2_rounds||0, map_name: mp.map_name||'' };
      });
    }
    var games = Array.isArray(_rawGs3) ? _rawGs3 : [];
    var nextGame = games.length + 1;
    var p1Name = (m && m.participant1_name) || 'Team A';
    var p2Name = (m && m.participant2_name) || 'Team B';

    var html = '<div class="bg-dc-panel border border-dc-border rounded-xl p-6 max-w-sm w-full mx-4 space-y-4">' +
      '<h3 class="text-base font-bold text-white">Record Game ' + nextGame + '</h3>' +
      '<div class="grid grid-cols-2 gap-3">' +
      '<div><label class="text-xs text-dc-text uppercase tracking-widest block mb-1.5">' + esc(p1Name) + '</label>' +
      '<input id="add-game-p1" type="number" min="0" value="0" class="w-full bg-dc-bg border border-dc-border text-white text-2xl font-mono text-center rounded-lg px-3 py-3 focus:border-theme outline-none"></div>' +
      '<div><label class="text-xs text-dc-text uppercase tracking-widest block mb-1.5">' + esc(p2Name) + '</label>' +
      '<input id="add-game-p2" type="number" min="0" value="0" class="w-full bg-dc-bg border border-dc-border text-white text-2xl font-mono text-center rounded-lg px-3 py-3 focus:border-theme outline-none"></div>' +
      '</div>' +
      '<div class="flex gap-2 pt-2">' +
      '<button data-click="TOC.matches.confirmAddGameScore" data-click-args="[' + nextGame + ']" class="flex-1 py-2.5 bg-dc-success/10 border border-dc-success/20 text-dc-success text-xs font-bold rounded-lg hover:bg-dc-success/20 transition-colors">Save Game ' + nextGame + '</button>' +
      '<button data-click="TOC.matches.closeGameScoreModal" class="px-4 py-2.5 bg-dc-panel border border-dc-border text-dc-text text-xs font-bold rounded-lg hover:bg-white/5 transition-colors">Cancel</button>' +
      '</div></div>';

    var backdrop = document.createElement('div');
    backdrop.id = 'game-score-modal';
    backdrop.className = 'fixed inset-0 z-[200] flex items-center justify-center bg-black/70 backdrop-blur-sm';
    backdrop.innerHTML = html;
    backdrop.addEventListener('click', function (e) { if (e.target === backdrop) closeGameScoreModal(); });
    document.body.appendChild(backdrop);
    setTimeout(function () { var inp = document.getElementById('add-game-p1'); if (inp) inp.focus(); }, 50);
  }

  function closeGameScoreModal() {
    var el = document.getElementById('game-score-modal');
    if (el) el.remove();
  }

  async function confirmAddGameScore(gameNumber) {
    var p1Input = document.getElementById('add-game-p1');
    var p2Input = document.getElementById('add-game-p2');
    if (!p1Input || !p2Input) return;
    var p1 = parseInt(p1Input.value, 10) || 0;
    var p2 = parseInt(p2Input.value, 10) || 0;
    if (p1 === p2) { toast('Game cannot end in a tie', 'error'); return; }
    closeGameScoreModal();
    try {
      var result = await API('matches/' + selectedMatchId + '/series/game/', {
        method: 'POST',
        body: JSON.stringify({ game_number: gameNumber, participant1_score: p1, participant2_score: p2 }),
        headers: { 'Content-Type': 'application/json' }
      });
      var m = allMatches.find(function (x) { return x.id === selectedMatchId; });
      if (m) {
        m.best_of = result.best_of;
        m.game_scores = result.games;
        m.participant1_score = result.p1_wins;
        m.participant2_score = result.p2_wins;
        renderSeriesPanel(m);
        renderDetailHeader(m);
      }
      if (result.is_complete) {
        toast('Series complete! Refreshing…', 'success');
        await refresh();
        selectMatch(selectedMatchId);
      } else {
        toast('Game ' + gameNumber + ' recorded', 'success');
      }
    } catch (e) { toast(e.message || 'Failed to record game', 'error'); }
  }

  /* -- Evidence Viewer Tab --
   * Renders the canonical Evidence panel from get_match_detail payload.
   * Reads the RP-added submission fields (screenshot_url, side, score_for,
   * score_against, source, confirmed_at, finalized_at) plus the existing
   * media list + verification_status.
   *
   * Layout:
   *   [Summary banner — match / mismatch / waiting / finalized]
   *   [Side 1 card]    [Side 2 card]
   *   [Free media list — admin-uploaded screenshots / evidence files]
   *
   * Each side card:
   *   - Team name + side label
   *   - Submitted score (large mono)
   *   - Status badge + source tag
   *   - Screenshot thumbnail (click to open lightbox); "No screenshot" state otherwise
   *   - Timestamps (submitted / confirmed / finalized)
   *
   * BO3/BO5 note: we currently render the LATEST submission per side.
   * Per-game evidence visualisation belongs to P3 (needs game_number
   * column on MatchResultSubmission).
   */
  function _evidenceStatusBadge(status) {
    var s = String(status || '').toLowerCase();
    if (s === 'finalized') return { cls: 'bg-emerald-500/20 text-emerald-300 border-emerald-400/30', label: 'Finalized' };
    if (s === 'confirmed') return { cls: 'bg-dc-success/20 text-dc-success border-dc-success/30', label: 'Confirmed' };
    if (s === 'disputed')  return { cls: 'bg-dc-danger/20 text-dc-danger border-dc-danger/30', label: 'Disputed' };
    if (s === 'rejected')  return { cls: 'bg-zinc-500/20 text-zinc-400 border-zinc-500/30', label: 'Rejected' };
    if (s === 'pending')   return { cls: 'bg-dc-warning/20 text-dc-warning border-dc-warning/30', label: 'Pending' };
    return { cls: 'bg-zinc-500/20 text-zinc-400 border-zinc-500/30', label: s || 'Unknown' };
  }

  function _evidenceSourceLabel(source) {
    var s = String(source || '').toLowerCase();
    if (s === 'manual' || s === '') return null;
    if (s === 'admin_override') return { cls: 'text-yellow-300', label: 'Admin Override' };
    if (s === 'ocr')            return { cls: 'text-purple-300', label: 'OCR' };
    if (s === 'auto')           return { cls: 'text-blue-300', label: 'Auto' };
    return { cls: 'text-dc-text', label: s };
  }

  function _evidenceLatestPerSide(subs) {
    // Returns {1: latestSub|null, 2: latestSub|null}. Submissions are
    // already ordered by submitted_at ascending from the backend; we
    // pick the LAST one per side (most recent = current authoritative).
    var bySide = { 1: null, 2: null };
    subs.forEach(function (s) {
      var side = parseInt(s && s.side, 10);
      if (side !== 1 && side !== 2) return;
      bySide[side] = s;
    });
    return bySide;
  }

  function _evidenceCard(side, sub, teamName) {
    var sideLabel = side === 1 ? 'SIDE 1' : 'SIDE 2';
    var sideCls = side === 1 ? 'text-blue-300 border-blue-400/30 bg-blue-500/5'
                              : 'text-purple-300 border-purple-400/30 bg-purple-500/5';
    var dotCls = side === 1 ? 'bg-blue-400 shadow-[0_0_8px_rgba(96,165,250,0.6)]'
                             : 'bg-purple-400 shadow-[0_0_8px_rgba(192,132,252,0.6)]';

    if (!sub) {
      return '<div class="rounded-xl border ' + sideCls + ' p-4">' +
        '<div class="flex items-center justify-between mb-3">' +
          '<div class="flex items-center gap-2">' +
            '<span class="w-2 h-2 rounded-full ' + dotCls + '"></span>' +
            '<span class="text-[10px] font-black uppercase tracking-widest">' + sideLabel + '</span>' +
          '</div>' +
          '<span class="text-[10px] font-bold uppercase tracking-widest text-dc-text/50">Awaiting</span>' +
        '</div>' +
        '<p class="text-sm font-bold text-white truncate">' + esc(teamName || 'Side ' + side) + '</p>' +
        '<div class="mt-3 flex items-center justify-center h-32 rounded-lg border border-dashed border-dc-border/40 bg-dc-bg/40">' +
          '<div class="text-center">' +
            '<i data-lucide="clock" class="w-6 h-6 text-dc-text/40 mx-auto mb-1"></i>' +
            '<p class="text-[11px] text-dc-text/50">Waiting for submission</p>' +
          '</div>' +
        '</div>' +
      '</div>';
    }

    var status = _evidenceStatusBadge(sub.status);
    var sourceTag = _evidenceSourceLabel(sub.source);
    var scoreFor = (sub.score_for != null) ? sub.score_for : '-';
    var scoreAgainst = (sub.score_against != null) ? sub.score_against : '-';
    var primaryUrl = String(sub.screenshot_url || sub.proof_screenshot_file_url || sub.proof_screenshot_url || '').trim();
    var submittedAt = sub.submitted_at ? formatDateTime(sub.submitted_at) : '';
    var confirmedAt = sub.confirmed_at ? formatDateTime(sub.confirmed_at) : '';
    var finalizedAt = sub.finalized_at ? formatDateTime(sub.finalized_at) : '';

    // Screenshot block — thumbnail-with-click or "no screenshot" state.
    var screenshotBlock;
    if (primaryUrl) {
      screenshotBlock = '<button type="button" class="w-full mt-3 rounded-lg overflow-hidden border border-dc-border/40 hover:border-theme transition-colors group" ' +
        'data-click="TOC.matches.openEvidenceLightbox" data-click-args="[&quot;' + esc(primaryUrl) + '&quot;,&quot;' + esc(teamName || 'Side ' + side) + '&quot;]">' +
        '<div class="relative bg-dc-bg" style="aspect-ratio:16/9;">' +
          '<img src="' + esc(primaryUrl) + '" alt="Evidence side ' + side + '" class="w-full h-full object-cover" loading="lazy" ' +
          'onerror="this.parentNode.innerHTML=\'<div class=&quot;w-full h-full flex items-center justify-center text-dc-text/40 text-[11px] font-mono&quot;>Image unavailable</div>\';">' +
          '<div class="absolute inset-0 bg-black/0 group-hover:bg-black/30 transition-colors flex items-center justify-center">' +
            '<i data-lucide="zoom-in" class="w-6 h-6 text-white opacity-0 group-hover:opacity-100 transition-opacity"></i>' +
          '</div>' +
        '</div>' +
      '</button>';
    } else {
      screenshotBlock = '<div class="mt-3 flex items-center justify-center h-32 rounded-lg border border-dashed border-amber-400/30 bg-amber-500/5">' +
        '<div class="text-center">' +
          '<i data-lucide="image-off" class="w-6 h-6 text-amber-300/60 mx-auto mb-1"></i>' +
          '<p class="text-[11px] text-amber-200/80 font-bold">Score submitted — no screenshot</p>' +
        '</div>' +
      '</div>';
    }

    var notesBlock = '';
    var notes = String(sub.submitter_notes || '').trim();
    if (notes) {
      notesBlock = '<div class="mt-3 pt-3 border-t border-dc-border/30">' +
        '<p class="text-[9px] font-black uppercase tracking-widest text-dc-text/50 mb-1">Note</p>' +
        '<p class="text-[11px] text-dc-text leading-relaxed">' + esc(notes) + '</p>' +
      '</div>';
    }

    // P3 — OCR status block. Surfaces scan state and provides the
    // "Scan Evidence" admin action when a screenshot is available.
    var ocrBlock = _evidenceOcrBlock(sub, primaryUrl);

    return '<div class="rounded-xl border ' + sideCls + ' p-4">' +
      '<div class="flex items-center justify-between mb-3">' +
        '<div class="flex items-center gap-2">' +
          '<span class="w-2 h-2 rounded-full ' + dotCls + '"></span>' +
          '<span class="text-[10px] font-black uppercase tracking-widest">' + sideLabel + '</span>' +
        '</div>' +
        '<span class="text-[10px] font-black uppercase tracking-widest px-1.5 py-0.5 rounded border ' + status.cls + '">' + esc(status.label) + '</span>' +
      '</div>' +
      '<p class="text-sm font-bold text-white truncate" title="' + esc(teamName || 'Side ' + side) + '">' + esc(teamName || 'Side ' + side) + '</p>' +
      // Submitted score
      '<div class="mt-2 flex items-baseline gap-2">' +
        '<span class="font-mono font-black text-white text-3xl tabular-nums">' + esc(String(scoreFor)) + '</span>' +
        '<span class="text-dc-text/40 text-sm">vs</span>' +
        '<span class="font-mono font-bold text-dc-text text-xl tabular-nums">' + esc(String(scoreAgainst)) + '</span>' +
        (sourceTag ? '<span class="ml-auto text-[10px] font-bold uppercase tracking-widest ' + sourceTag.cls + '">' + esc(sourceTag.label) + '</span>' : '') +
      '</div>' +
      screenshotBlock +
      // Timestamps
      '<div class="mt-3 grid grid-cols-1 gap-1 text-[10px] text-dc-text/60 font-mono">' +
        (submittedAt ? '<div class="flex items-center justify-between"><span>Submitted</span><span class="text-dc-text">' + esc(submittedAt) + '</span></div>' : '') +
        (confirmedAt ? '<div class="flex items-center justify-between"><span>Confirmed</span><span class="text-dc-success">' + esc(confirmedAt) + '</span></div>' : '') +
        (finalizedAt ? '<div class="flex items-center justify-between"><span>Finalized</span><span class="text-emerald-300">' + esc(finalizedAt) + '</span></div>' : '') +
      '</div>' +
      ocrBlock +
      notesBlock +
    '</div>';
  }

  // P3 — OCR status + scan-evidence button. Reads the new submission
  // fields (ocr_status / ocr_extracted / ocr_confidence / ocr_error /
  // ocr_processed_at). When a screenshot is attached, surfaces a "Scan
  // Evidence" admin action that hits the new submission scan endpoint.
  function _evidenceOcrBlock(sub, hasScreenshotUrl) {
    var status = String(sub.ocr_status || '').toLowerCase();
    var conf = sub.ocr_confidence;
    var extracted = sub.ocr_extracted && typeof sub.ocr_extracted === 'object' ? sub.ocr_extracted : {};
    var err = String(sub.ocr_error || '').trim();
    var processedAt = sub.ocr_processed_at ? formatDateTime(sub.ocr_processed_at) : '';

    // Map status to badge styles + label.
    var badge;
    if (!status || status === '') {
      badge = { cls: 'bg-zinc-500/15 text-zinc-400 border-zinc-500/30', label: 'Not Scanned' };
    } else if (status === 'pending' || status === 'running') {
      badge = { cls: 'bg-blue-500/15 text-blue-300 border-blue-400/30', label: 'Scanning…' };
    } else if (status === 'completed') {
      badge = { cls: 'bg-emerald-500/15 text-emerald-300 border-emerald-400/30', label: 'OCR Complete' };
    } else if (status === 'failed') {
      badge = { cls: 'bg-rose-500/15 text-rose-300 border-rose-400/30', label: 'OCR Failed' };
    } else if (status === 'skipped') {
      badge = { cls: 'bg-zinc-500/15 text-zinc-400 border-zinc-500/30', label: 'Not Supported' };
    } else {
      badge = { cls: 'bg-zinc-500/15 text-zinc-400 border-zinc-500/30', label: status };
    }

    // Extracted-score summary (when present).
    var extractedRow = '';
    var extScoreA = null;
    var extScoreB = null;
    if (extracted && typeof extracted === 'object') {
      // Common shapes: { participant1_score, participant2_score } (5v5 / sports)
      if (extracted.participant1_score != null) extScoreA = extracted.participant1_score;
      if (extracted.participant2_score != null) extScoreB = extracted.participant2_score;
      // Fallback: sports service uses { home_score, away_score }
      if (extScoreA == null && extracted.home_score != null) extScoreA = extracted.home_score;
      if (extScoreB == null && extracted.away_score != null) extScoreB = extracted.away_score;
    }

    var subScore = (sub.score_for != null ? sub.score_for : '?') + '–' + (sub.score_against != null ? sub.score_against : '?');
    var subVsExtracted = '';
    if (status === 'completed' && extScoreA != null && extScoreB != null) {
      var extScore = extScoreA + '–' + extScoreB;
      var matchClass = (String(extScoreA) === String(sub.score_for) && String(extScoreB) === String(sub.score_against))
        ? 'text-emerald-300'
        : 'text-amber-300';
      extractedRow = '<div class="mt-1.5 flex items-center justify-between text-[10px] font-mono">' +
        '<span class="text-dc-text/70">Submitted: <span class="text-dc-text">' + esc(subScore) + '</span></span>' +
        '<span class="' + matchClass + '">Extracted: ' + esc(extScore) + '</span>' +
      '</div>';
    }

    // Confidence bar (only when known).
    var confidenceRow = '';
    if (status === 'completed' && conf != null) {
      var pct = Math.max(0, Math.min(1, Number(conf))) * 100;
      var confColor = pct >= 80 ? 'bg-emerald-400' : (pct >= 50 ? 'bg-amber-400' : 'bg-rose-400');
      confidenceRow = '<div class="mt-1.5">' +
        '<div class="flex items-center justify-between text-[9px] font-bold uppercase tracking-widest text-dc-text/60 mb-1">' +
          '<span>Confidence</span><span>' + Math.round(pct) + '%</span>' +
        '</div>' +
        '<div class="h-1 bg-black/40 rounded-full overflow-hidden">' +
          '<div class="h-full ' + confColor + '" style="width:' + pct.toFixed(1) + '%;"></div>' +
        '</div>' +
      '</div>';
    }

    var errorRow = '';
    if (status === 'failed' && err) {
      errorRow = '<p class="mt-1.5 text-[10px] text-rose-300/90 font-mono leading-snug">' + esc(err) + '</p>';
    }

    var processedRow = processedAt
      ? '<p class="mt-1 text-[9px] text-dc-text/50 font-mono">Last scan: ' + esc(processedAt) + '</p>'
      : '';

    // Scan button — only when a screenshot exists and submission has an id.
    var subId = (sub.id != null) ? String(sub.id) : '';
    var scanBtn = '';
    if (subId && hasScreenshotUrl) {
      // matchId isn't in our serialized submission row; the handler reads
      // selectedMatchId from module state.
      var force = (status === 'completed' || status === 'failed') ? '1' : '0';
      var label = status === 'completed' ? 'Re-scan' : (status === 'failed' ? 'Retry Scan' : 'Scan Evidence');
      // ``data-scan-btn-sub`` lets the scanning-overlay renderer find this
      // button reliably without DOM traversal heuristics.
      scanBtn = '<button type="button" data-scan-btn-sub="' + esc(subId) + '" data-click="TOC.matches.scanEvidence" data-click-args="[' + subId + ',' + force + ']" ' +
        'class="mt-2 w-full inline-flex items-center justify-center gap-1.5 px-2.5 py-1.5 rounded-md border border-theme/40 bg-theme/10 hover:bg-theme/20 text-theme text-[10px] font-black uppercase tracking-widest transition-colors active:scale-95">' +
        '<i data-lucide="scan-line" class="w-3 h-3"></i>' + label +
      '</button>';
      // P3.5 — 5v5 grid population from OCR (only when extraction available).
      if (status === 'completed' && extracted && extracted.participant1_players) {
        scanBtn += '<button type="button" data-click="TOC.matches.populateGridFromOCR" data-click-args="[' + subId + ']" ' +
          'class="mt-1 w-full inline-flex items-center justify-center gap-1.5 px-2.5 py-1.5 rounded-md border border-purple-400/40 bg-purple-500/10 hover:bg-purple-500/20 text-purple-200 text-[10px] font-black uppercase tracking-widest transition-colors active:scale-95">' +
          '<i data-lucide="grid-3x3" class="w-3 h-3"></i>Populate Scorecard' +
        '</button>';
      }
    }

    return '<div class="mt-3 pt-3 border-t border-dc-border/30">' +
      '<div class="flex items-center justify-between">' +
        '<p class="text-[9px] font-black uppercase tracking-widest text-dc-text/50">OCR Status</p>' +
        '<span class="text-[9px] font-black uppercase tracking-widest px-1.5 py-0.5 rounded border ' + badge.cls + '">' + esc(badge.label) + '</span>' +
      '</div>' +
      extractedRow +
      confidenceRow +
      errorRow +
      processedRow +
      scanBtn +
    '</div>';
  }

  function _evidenceSummaryBanner(side1Sub, side2Sub, vs) {
    var bothSubmitted = !!(side1Sub && side2Sub);
    var oneSide = !!side1Sub !== !!side2Sub;
    var hasScreenshot1 = side1Sub && String(side1Sub.screenshot_url || side1Sub.proof_screenshot_file_url || side1Sub.proof_screenshot_url || '').trim().length > 0;
    var hasScreenshot2 = side2Sub && String(side2Sub.screenshot_url || side2Sub.proof_screenshot_file_url || side2Sub.proof_screenshot_url || '').trim().length > 0;
    var missingScreenshots = (side1Sub && !hasScreenshot1) || (side2Sub && !hasScreenshot2);

    // Pure backend-driven verification first; fall back to client mirror check.
    var code = vs && vs.code ? String(vs.code).toLowerCase() : '';
    var label = vs && vs.label ? String(vs.label) : '';
    var detail = vs && vs.detail ? String(vs.detail) : '';

    if (!code && bothSubmitted) {
      // Client-side mirror computation as a fallback if the backend didn't
      // return verification_status (older response format).
      var p1Match = (parseInt(side1Sub.score_for, 10) === parseInt(side2Sub.score_against, 10));
      var p2Match = (parseInt(side1Sub.score_against, 10) === parseInt(side2Sub.score_for, 10));
      code = (p1Match && p2Match) ? 'match' : 'mismatch';
      label = (code === 'match') ? 'Scores Match' : 'Score Mismatch';
    }

    var bannerCls, iconName, iconCls;
    if (code === 'finalized') {
      bannerCls = 'border-emerald-400/30 bg-emerald-500/5'; iconName = 'check-circle-2'; iconCls = 'text-emerald-300';
    } else if (code === 'mismatch') {
      bannerCls = 'border-dc-danger/30 bg-dc-danger/5'; iconName = 'alert-triangle'; iconCls = 'text-dc-danger';
    } else if (code === 'match') {
      bannerCls = 'border-dc-success/30 bg-dc-success/5'; iconName = 'check-circle-2'; iconCls = 'text-dc-success';
    } else if (oneSide) {
      bannerCls = 'border-dc-warning/30 bg-dc-warning/5'; iconName = 'clock'; iconCls = 'text-dc-warning';
      label = label || 'Waiting for opponent';
      detail = detail || 'Only one side has submitted so far.';
    } else {
      bannerCls = 'border-dc-border/40 bg-dc-bg/40'; iconName = 'info'; iconCls = 'text-dc-text/60';
      label = label || 'Pending evidence';
      detail = detail || 'No submissions recorded yet.';
    }

    var warnings = '';
    if (missingScreenshots) {
      warnings = '<div class="mt-2 flex items-center gap-2 text-[11px] text-amber-200/90">' +
        '<i data-lucide="image-off" class="w-3.5 h-3.5"></i>' +
        '<span>One or both sides submitted without a screenshot.</span>' +
      '</div>';
    }

    return '<div class="rounded-xl border ' + bannerCls + ' p-3">' +
      '<div class="flex items-start gap-2.5">' +
        '<div class="w-7 h-7 rounded-lg bg-black/30 border border-white/5 flex items-center justify-center shrink-0">' +
          '<i data-lucide="' + iconName + '" class="w-3.5 h-3.5 ' + iconCls + '"></i>' +
        '</div>' +
        '<div class="flex-1 min-w-0">' +
          '<p class="text-xs font-black uppercase tracking-widest ' + iconCls + '">' + esc(label || 'Status') + '</p>' +
          (detail ? '<p class="text-[11px] text-dc-text mt-0.5 leading-relaxed">' + esc(detail) + '</p>' : '') +
        '</div>' +
      '</div>' +
      warnings +
    '</div>';
  }

  function _evidenceMediaSection(media) {
    if (!media || !media.length) return '';
    var items = media.map(function (m) {
      var url = String(m.url || '').trim();
      if (!url) return '';
      var desc = String(m.description || m.media_type || 'Media').trim();
      return '<button type="button" data-click="TOC.matches.openEvidenceLightbox" data-click-args="[&quot;' + esc(url) + '&quot;,&quot;' + esc(desc) + '&quot;]" ' +
        'class="rounded-lg overflow-hidden border border-dc-border/40 hover:border-theme transition-colors group bg-dc-bg" style="aspect-ratio:16/9;">' +
        '<div class="relative w-full h-full">' +
          '<img src="' + esc(url) + '" alt="' + esc(desc) + '" class="w-full h-full object-cover" loading="lazy" ' +
          'onerror="this.parentNode.innerHTML=\'<div class=&quot;w-full h-full flex items-center justify-center text-dc-text/40 text-[11px] font-mono&quot;>Image unavailable</div>\';">' +
          '<div class="absolute inset-x-0 bottom-0 px-2 py-1 bg-gradient-to-t from-black/80 to-transparent">' +
            '<p class="text-[10px] font-bold text-white truncate">' + esc(desc) + '</p>' +
          '</div>' +
        '</div>' +
      '</button>';
    }).filter(Boolean).join('');
    if (!items) return '';
    return '<div class="mt-4">' +
      '<p class="text-[10px] font-black uppercase tracking-widest text-dc-text/60 mb-2">Admin-uploaded Evidence</p>' +
      '<div class="grid grid-cols-2 md:grid-cols-3 gap-2">' + items + '</div>' +
    '</div>';
  }

  // P3 — Cross-check summary. Compares submitted scores AND extracted (OCR)
  // scores between both sides and produces a single admin recommendation.
  // Pure client-side logic for now; the eventual backend rule can replace
  // this block by reading verification_status.code.
  function _crossCheckSummary(side1, side2, teamA, teamB) {
    function _intOr(v, def) {
      var n = parseInt(v, 10);
      return isFinite(n) ? n : def;
    }
    function _extractedScores(sub) {
      // Returns [p1Score, p2Score] from a submission's ocr_extracted, or [null, null].
      if (!sub) return [null, null];
      var ext = sub.ocr_extracted && typeof sub.ocr_extracted === 'object' ? sub.ocr_extracted : {};
      var a = ext.participant1_score != null ? ext.participant1_score
            : (ext.home_score != null ? ext.home_score : null);
      var b = ext.participant2_score != null ? ext.participant2_score
            : (ext.away_score != null ? ext.away_score : null);
      return [a, b];
    }
    function _hasScreenshot(sub) {
      if (!sub) return false;
      return !!String(sub.screenshot_url || sub.proof_screenshot_file_url || sub.proof_screenshot_url || '').trim();
    }
    var has1 = !!side1, has2 = !!side2;
    var s1Submitted = has1 ? [_intOr(side1.score_for, null), _intOr(side1.score_against, null)] : [null, null];
    var s2Submitted = has2 ? [_intOr(side2.score_for, null), _intOr(side2.score_against, null)] : [null, null];
    var s1Status = has1 ? String(side1.ocr_status || '').toLowerCase() : '';
    var s2Status = has2 ? String(side2.ocr_status || '').toLowerCase() : '';
    var s1Ext = _extractedScores(side1);
    var s2Ext = _extractedScores(side2);
    var s1HasShot = _hasScreenshot(side1);
    var s2HasShot = _hasScreenshot(side2);

    // Compute consistency flags.
    // Submitted scores: side1.for vs side2.against; side1.against vs side2.for
    var submittedConsistent = null;
    if (has1 && has2 && s1Submitted[0] != null && s1Submitted[1] != null
        && s2Submitted[0] != null && s2Submitted[1] != null) {
      submittedConsistent = (s1Submitted[0] === s2Submitted[1] && s1Submitted[1] === s2Submitted[0]);
    }

    // Side A's submitted == side A's OCR (their own perspective).
    var s1SubMatchesOcr = null;
    if (has1 && s1Status === 'completed' && s1Ext[0] != null && s1Ext[1] != null
        && s1Submitted[0] != null && s1Submitted[1] != null) {
      s1SubMatchesOcr = (s1Submitted[0] === s1Ext[0] && s1Submitted[1] === s1Ext[1]);
    }
    var s2SubMatchesOcr = null;
    if (has2 && s2Status === 'completed' && s2Ext[0] != null && s2Ext[1] != null
        && s2Submitted[0] != null && s2Submitted[1] != null) {
      // Side B is participant2 — their score_for is the participant2 score.
      s2SubMatchesOcr = (s2Submitted[0] === s2Ext[1] && s2Submitted[1] === s2Ext[0]);
    }

    // Both OCRs agree on which side scored what?
    var ocrCrossConsistent = null;
    if (s1Status === 'completed' && s2Status === 'completed'
        && s1Ext[0] != null && s1Ext[1] != null && s2Ext[0] != null && s2Ext[1] != null) {
      ocrCrossConsistent = (s1Ext[0] === s2Ext[0] && s1Ext[1] === s2Ext[1]);
    }

    // Determine recommendation tone + label + reason.
    var tone, label, reason, icon;
    if (!has1 && !has2) {
      return null; // nothing to compare — outer empty state handles it.
    }
    if (!has1 || !has2) {
      tone = 'amber'; icon = 'clock';
      label = 'Waiting for both submissions';
      reason = 'Only one side has submitted so far. Once both submissions are in, OCR and cross-check will run.';
    } else if (!s1HasShot || !s2HasShot) {
      tone = 'amber'; icon = 'image-off';
      label = 'Missing screenshot';
      reason = 'One or both sides submitted without a screenshot. Cross-check cannot run on text only.';
    } else if (s1Status === 'failed' || s2Status === 'failed') {
      tone = 'red'; icon = 'x-circle';
      label = 'OCR failed on one side';
      reason = 'A scan failed. Click Retry Scan on the affected side, then re-check.';
    } else if (s1Status !== 'completed' || s2Status !== 'completed') {
      tone = 'amber'; icon = 'scan-line';
      label = 'Waiting for scan';
      reason = 'Scan both screenshots to enable cross-check.';
    } else if (submittedConsistent === true && ocrCrossConsistent === true
               && s1SubMatchesOcr === true && s2SubMatchesOcr === true) {
      tone = 'green'; icon = 'shield-check';
      label = 'Evidence consistent';
      reason = 'Both submissions agree with each other AND with both extracted OCR results. Safe to verify.';
    } else if (submittedConsistent === false) {
      tone = 'red'; icon = 'alert-triangle';
      label = 'Submitted scores disagree';
      reason = 'The two sides reported different scores. Staff review required.';
    } else if (ocrCrossConsistent === false) {
      tone = 'red'; icon = 'alert-triangle';
      label = 'Screenshots disagree';
      reason = 'Both submissions agree, but the two screenshots extract different scores. Manual review required.';
    } else if (s1SubMatchesOcr === false || s2SubMatchesOcr === false) {
      tone = 'amber'; icon = 'alert-triangle';
      label = 'Submitted vs extracted mismatch';
      reason = 'Submitted scores agree with each other, but at least one side\'s screenshot extracts a different score. Verify which is correct.';
    } else {
      tone = 'amber'; icon = 'help-circle';
      label = 'Comparison inconclusive';
      reason = 'Some checks could not run. Manual review recommended.';
    }

    var toneClasses = {
      green: 'border-emerald-400/40 bg-emerald-500/8',
      amber: 'border-amber-400/40 bg-amber-500/8',
      red:   'border-rose-400/40 bg-rose-500/8',
    }[tone] || 'border-dc-border bg-dc-bg/40';
    var iconClasses = {
      green: 'text-emerald-300',
      amber: 'text-amber-300',
      red:   'text-rose-300',
    }[tone] || 'text-dc-text';

    // Detail table — Side A vs Side B rows for submitted + extracted.
    function _scoreCell(a, b) {
      if (a == null || b == null) return '<span class="text-dc-text/40">—</span>';
      return '<span class="font-mono font-bold text-white tabular-nums">' + esc(String(a)) + '–' + esc(String(b)) + '</span>';
    }
    function _matchBadge(matchFlag) {
      if (matchFlag === true)  return '<span class="text-[9px] uppercase tracking-widest text-emerald-300 font-bold">Match</span>';
      if (matchFlag === false) return '<span class="text-[9px] uppercase tracking-widest text-rose-300 font-bold">Mismatch</span>';
      return '<span class="text-[9px] uppercase tracking-widest text-dc-text/40">—</span>';
    }

    var detailTable =
      '<div class="mt-3 grid grid-cols-[1fr_auto_auto_auto] gap-x-3 gap-y-1.5 text-[11px]">' +
        // Header row
        '<span class="text-[9px] font-black uppercase tracking-widest text-dc-text/50">Comparison</span>' +
        '<span class="text-[9px] font-black uppercase tracking-widest text-dc-text/50 text-center">Side A</span>' +
        '<span class="text-[9px] font-black uppercase tracking-widest text-dc-text/50 text-center">Side B</span>' +
        '<span class="text-[9px] font-black uppercase tracking-widest text-dc-text/50 text-right">Status</span>' +
        // Submitted row
        '<span class="text-dc-text">Submitted</span>' +
        '<span class="text-center">' + _scoreCell(s1Submitted[0], s1Submitted[1]) + '</span>' +
        '<span class="text-center">' + _scoreCell(s2Submitted[0], s2Submitted[1]) + '</span>' +
        '<span class="text-right">' + _matchBadge(submittedConsistent) + '</span>' +
        // OCR row
        '<span class="text-dc-text">Extracted</span>' +
        '<span class="text-center">' + _scoreCell(s1Ext[0], s1Ext[1]) + '</span>' +
        '<span class="text-center">' + _scoreCell(s2Ext[0], s2Ext[1]) + '</span>' +
        '<span class="text-right">' + _matchBadge(ocrCrossConsistent) + '</span>' +
        // Per-side sub vs ocr row
        '<span class="text-dc-text">Submitted vs Extracted</span>' +
        '<span class="text-center">' + _matchBadge(s1SubMatchesOcr) + '</span>' +
        '<span class="text-center">' + _matchBadge(s2SubMatchesOcr) + '</span>' +
        '<span class="text-right"></span>' +
      '</div>';

    return '<div class="mt-3 rounded-xl border ' + toneClasses + ' p-3">' +
      '<div class="flex items-start gap-2.5">' +
        '<div class="w-7 h-7 rounded-lg bg-black/30 border border-white/5 flex items-center justify-center shrink-0">' +
          '<i data-lucide="' + icon + '" class="w-3.5 h-3.5 ' + iconClasses + '"></i>' +
        '</div>' +
        '<div class="flex-1 min-w-0">' +
          '<p class="text-xs font-black uppercase tracking-widest ' + iconClasses + '">' + esc(label) + '</p>' +
          '<p class="text-[11px] text-dc-text mt-0.5 leading-relaxed">' + esc(reason) + '</p>' +
        '</div>' +
      '</div>' +
      detailTable +
    '</div>';
  }

  function _adminReviewActions(matchId, comparison, workflowStatus, stagedOverride) {
    // Context-aware admin action row. Shows different primary actions based
    // on the backend comparison state and workflow_result_status.
    var mid = String(matchId || '');
    var safe = comparison && comparison.safe_to_verify;
    var needsReview = comparison && comparison.requires_review;
    var state = String((comparison && comparison.state) || '');
    var wStatus = String(workflowStatus || '');

    // B3 — Determine whether "Verify Result" should be available.
    // Scores must exist (either from comparison data or a staged override).
    var s1 = (comparison && comparison.side1) || {};
    var s2 = (comparison && comparison.side2) || {};
    var scoresExist = (s1.submitted_for != null && s2.submitted_for != null)
      || (stagedOverride && stagedOverride.participant1_score != null);
    // Verify is available when: (OCR says safe AND scores exist) OR (staged override pending).
    var canVerify = (safe && scoresExist)
      || wStatus === 'score_staged_for_override'
      || wStatus === 'ocr_verified_candidate'
      || wStatus === 'ocr_accepted_pending_verify';

    function _btn(action, label, borderCls, textCls, bgCls, icon, disabled) {
      var disabledAttr = disabled ? ' disabled title="Scores required before verifying"' : '';
      var disabledCls  = disabled ? ' opacity-50 cursor-not-allowed' : '';
      return '<button type="button"' + (disabled ? '' : ' data-click="TOC.matches.evidenceAction" data-click-args="[&quot;' + mid + '&quot;,&quot;' + action + '&quot;]"') +
        disabledAttr +
        ' class="px-2 py-1 text-[9px] font-bold uppercase tracking-widest border ' + borderCls + ' ' + textCls + ' rounded transition-colors ' + bgCls + disabledCls +
        ' flex items-center gap-1">' +
        (icon ? '<i data-lucide="' + icon + '" class="w-3 h-3"></i>' : '') + label + '</button>';
    }

    // Staged override banner (shown when a score has been staged but not yet verified).
    var stagedBanner = '';
    if (wStatus === 'score_staged_for_override' && stagedOverride && stagedOverride.participant1_score != null) {
      var sp1 = stagedOverride.participant1_score;
      var sp2 = stagedOverride.participant2_score;
      var stagedBy = stagedOverride.by_username ? ' by ' + esc(stagedOverride.by_username) : '';
      stagedBanner = '<div class="mb-2 p-2 rounded-lg border border-amber-400/30 bg-amber-500/8 text-[10px] text-amber-200 flex items-center gap-1.5">' +
        '<i data-lucide="clock" class="w-3 h-3"></i>' +
        '<span>Score override staged: <strong>' + esc(String(sp1)) + '–' + esc(String(sp2)) + '</strong>' + stagedBy + '. Bracket unchanged. Click Verify Result to finalize.</span>' +
      '</div>';
    }

    var primaryActions = '';
    // Verify Result — primary action when evidence is clean or score is staged.
    if (canVerify) {
      primaryActions = _btn('verify_result', 'Verify Result',
        'border-emerald-500/50', 'text-emerald-200', 'hover:bg-emerald-500/15', 'shield-check', false);
    } else {
      // Show Verify as disabled with tooltip when scores missing.
      primaryActions = _btn('verify_result', 'Verify Result',
        'border-dc-border/40', 'text-dc-text/40', '', 'shield-check', true);
    }

    // Stage Score Override — always available for admin.
    primaryActions += _btn('override_score', 'Stage Score Override',
      'border-amber-400/40', 'text-amber-200', 'hover:bg-amber-500/10', 'pen-line', false);

    // Flag Review for unsafe evidence.
    if (needsReview || state.startsWith('mismatch')) {
      primaryActions += _btn('mark_review', 'Flag Review',
        'border-rose-400/40', 'text-rose-300', 'hover:bg-rose-500/10', 'flag', false);
    }

    var secondaryActions =
      _btn('rescan', 'Rescan All', 'border-theme/40', 'text-theme', 'hover:bg-theme/10', 'scan-line', false) +
      _btn('clear_review_flag', 'Clear Flag', 'border-dc-border', 'text-dc-text', 'hover:bg-dc-surface', null, false);

    return '<div class="mt-3">' +
      '<p class="text-[9px] font-black uppercase tracking-widest text-dc-text/50 mb-1.5">Admin Actions</p>' +
      stagedBanner +
      '<div class="flex flex-wrap items-center gap-1.5">' + primaryActions + secondaryActions + '</div>' +
    '</div>';
  }

  // P3.4 — dispatch admin evidence action to backend.
  // After the action completes, re-selects the match AND switches the
  // detail panel back to the Evidence tab so the admin can see the
  // updated comparison, timeline, and scores without manual tab clicks.
  async function evidenceAction(matchId, action, opts) {
    var options = (opts && typeof opts === 'object') ? opts : {};
    var matchIdNum = Number(matchId) || Number(selectedMatchId);
    if (!matchIdNum) { toast('Select a match first.', 'error'); return; }
    var body = Object.assign({ action: action }, options);

    // Prompt-for-note actions: mark_review, accept_ocr, use_submitted,
    // request_resubmit. Other actions (clear_review_flag, rescan) proceed
    // silently.
    var noteActions = { mark_review: 'Note (optional):', accept_ocr: 'Note (optional):',
                        use_submitted: 'Note (optional):', request_resubmit: 'Reason (optional):' };
    if (noteActions[action] !== undefined) {
      var note = window.prompt(noteActions[action]);
      if (note === null) return;  // User cancelled prompt — bail out.
      if (note) body.note = note;
    }

    try {
      var resp = await API('matches/' + matchIdNum + '/evidence-action/', {
        method: 'POST',
        body: JSON.stringify(body),
      });
      if (action === 'rescan') {
        var queued = (resp && resp.queued && resp.queued.length) || 0;
        toast(queued > 0
          ? 'Scanning in background — Evidence tab will update automatically.'
          : 'Rescan queued (no screenshots found to scan).',
          queued > 0 ? 'info' : 'warning');
      } else {
        toast('Done.', 'success');
      }
    } catch (e) {
      toast(parseApiError(e) || 'Action failed.', 'error');
      return;
    }

    // B4 — Re-select the match to pull fresh data immediately (shows
    // the pending/scanning state), then switch to Evidence tab.
    try {
      await selectMatch(matchIdNum);
      switchDetailTab('evidence');
    } catch (_) { /* non-fatal */ }

    // Start auto-refresh poll for rescan (async OCR). Other actions
    // are synchronous and the re-select above is sufficient.
    if (action === 'rescan' && selectedMatchDetail) {
      var pendingNow = _ocrPendingIn((selectedMatchDetail && selectedMatchDetail.submissions) || []);
      if (pendingNow) {
        _startOcrPolling(matchIdNum);
      }
    }
  }

  // P3.2 — Render the cross-check block from a backend evidence_comparison dict.
  // Mirrors the client-side _crossCheckSummary layout but driven by server data.
  function _crossCheckSummaryFromBackend(cmp, teamA, teamB) {
    if (!cmp || !cmp.state) return '';
    var state = String(cmp.state || '');
    var rec   = String(cmp.recommendation || '');
    var reason = String(cmp.reason || '');
    var s1 = cmp.side1 || {};
    var s2 = cmp.side2 || {};

    var tone, icon;
    if (rec === 'safe_to_verify') { tone = 'green'; icon = 'shield-check'; }
    else if (rec === 'needs_staff_review') { tone = 'red'; icon = 'alert-triangle'; }
    else if (rec === 'rescan_needed') { tone = 'red'; icon = 'x-circle'; }
    else { tone = 'amber'; icon = 'clock'; }

    var toneClasses = { green:'border-emerald-400/40 bg-emerald-500/8', amber:'border-amber-400/40 bg-amber-500/8', red:'border-rose-400/40 bg-rose-500/8' }[tone] || 'border-dc-border bg-dc-bg/40';
    var iconCls = { green:'text-emerald-300', amber:'text-amber-300', red:'text-rose-300' }[tone] || 'text-dc-text';
    var label = {
      consistent:'Evidence Consistent', mismatch_submitted:'Submitted Scores Disagree',
      mismatch_ocr:'Screenshots Disagree', mismatch_submitted_vs_ocr:'Submitted vs Extracted Mismatch',
      waiting_both:'Waiting for Both Submissions', waiting_one:'Waiting for Opponent',
      waiting_scan:'Scan Evidence to Compare', ocr_failed:'OCR Failed — Rescan Needed',
      missing_screenshot:'Missing Screenshot', inconclusive:'Comparison Inconclusive',
    }[state] || esc(state);

    function _sv(v) { return v == null ? '<span class="text-dc-text/40">—</span>' : '<span class="font-mono font-bold text-white tabular-nums">' + esc(String(v)) + '</span>'; }
    function _mb(v) {
      if (v === true)  return '<span class="text-[9px] uppercase tracking-widest text-emerald-300 font-bold">Match</span>';
      if (v === false) return '<span class="text-[9px] uppercase tracking-widest text-rose-300 font-bold">Mismatch</span>';
      return '<span class="text-[9px] uppercase tracking-widest text-dc-text/40">—</span>';
    }
    function _score(sub) { return _sv(sub.submitted_for) + '<span class="text-dc-text/40 mx-1">–</span>' + _sv(sub.submitted_against); }
    function _ocr(sub)   { return _sv(sub.ocr_p1)       + '<span class="text-dc-text/40 mx-1">–</span>' + _sv(sub.ocr_p2); }

    // Per-check checklist (from checks[] array when available).
    var checksArr = (cmp.checks && Array.isArray(cmp.checks)) ? cmp.checks : [];
    var checklistRows = checksArr.map(function (ch) {
      var st = String(ch.status || '');
      var dotCls = { pass:'text-emerald-400', fail:'text-rose-400', warning:'text-amber-400',
                     pending:'text-dc-text/40 animate-pulse', unknown:'text-dc-text/30' }[st] || 'text-dc-text/30';
      var iconName = { pass:'check', fail:'x', warning:'alert-triangle',
                       pending:'clock', unknown:'minus' }[st] || 'minus';
      return '<div class="flex items-start gap-2 py-1">' +
        '<i data-lucide="' + iconName + '" class="w-3 h-3 ' + dotCls + ' shrink-0 mt-0.5"></i>' +
        '<div class="flex-1 min-w-0">' +
          '<span class="text-[10px] font-bold text-dc-text">' + esc(ch.label || ch.id) + '</span>' +
          (ch.detail ? '<p class="text-[9px] text-dc-text/60 mt-0.5 leading-snug">' + esc(ch.detail) + '</p>' : '') +
        '</div>' +
      '</div>';
    }).join('');

    // Staff message (more detailed than reason).
    var staffMsg = cmp.staff_message && cmp.staff_message !== cmp.reason
      ? '<p class="mt-2 text-[11px] text-dc-text/80 leading-relaxed border-t border-dc-border/30 pt-2">' + esc(cmp.staff_message) + '</p>'
      : '';

    var detail =
      '<div class="mt-3 grid grid-cols-[1fr_auto_auto_auto] gap-x-3 gap-y-1.5 text-[11px] border-t border-dc-border/30 pt-3">' +
        '<span class="text-[9px] font-black uppercase tracking-widest text-dc-text/50 col-span-4 mb-1">Score Comparison</span>' +
        '<span class="text-[9px] font-black uppercase tracking-widest text-dc-text/50">Check</span>' +
        '<span class="text-[9px] font-black uppercase tracking-widest text-dc-text/50 text-center">' + esc(teamA) + '</span>' +
        '<span class="text-[9px] font-black uppercase tracking-widest text-dc-text/50 text-center">' + esc(teamB) + '</span>' +
        '<span class="text-[9px] font-black uppercase tracking-widest text-dc-text/50 text-right">Status</span>' +
        '<span class="text-dc-text">Submitted</span>' +
        '<span class="text-center">' + _score(s1) + '</span>' +
        '<span class="text-center">' + _score(s2) + '</span>' +
        '<span class="text-right">' + _mb(cmp.submitted_consistent) + '</span>' +
        '<span class="text-dc-text">Extracted</span>' +
        '<span class="text-center">' + _ocr(s1) + '</span>' +
        '<span class="text-center">' + _ocr(s2) + '</span>' +
        '<span class="text-right">' + _mb(cmp.ocr_cross_consistent) + '</span>' +
        '<span class="text-dc-text">Sub vs OCR</span>' +
        '<span class="text-center">' + _mb(cmp.side1_sub_matches_ocr) + '</span>' +
        '<span class="text-center">' + _mb(cmp.side2_sub_matches_ocr) + '</span>' +
        '<span class="text-right"></span>' +
      '</div>' +
      (checklistRows
        ? '<div class="mt-3 space-y-0 border-t border-dc-border/30 pt-3">' +
            '<p class="text-[9px] font-black uppercase tracking-widest text-dc-text/50 mb-1">Check Details</p>' +
            checklistRows +
          '</div>'
        : '') +
      staffMsg;

    return '<div class="mt-3 rounded-xl border ' + toneClasses + ' p-3">' +
      '<div class="flex items-start gap-2.5">' +
        '<div class="w-7 h-7 rounded-lg bg-black/30 border border-white/5 flex items-center justify-center shrink-0">' +
          '<i data-lucide="' + icon + '" class="w-3.5 h-3.5 ' + iconCls + '"></i>' +
        '</div>' +
        '<div class="flex-1 min-w-0">' +
          '<p class="text-xs font-black uppercase tracking-widest ' + iconCls + '">' + label + '</p>' +
          (reason ? '<p class="text-[11px] text-dc-text mt-0.5 leading-relaxed">' + esc(reason) + '</p>' : '') +
        '</div>' +
      '</div>' +
      detail +
    '</div>';
  }

  // B5 — Group submissions by game_number for BO3/BO5 display.
  // Returns {grouped: bool, games: [{game_number, side1, side2}]}
  function _groupByGame(subs) {
    var hasGameNums = subs.some(function (s) { return s && s.game_number != null; });
    if (!hasGameNums) return { grouped: false, games: null };

    // Build a lookup: game_number → {side1: latest_sub, side2: latest_sub}
    var byGame = {};
    subs.forEach(function (s) {
      if (!s) return;
      var gn = s.game_number != null ? Number(s.game_number) : 0;
      if (!byGame[gn]) byGame[gn] = { 1: null, 2: null };
      var sideKey = s.side === 1 ? 1 : (s.side === 2 ? 2 : 0);
      if (!sideKey) return;
      var existing = byGame[gn][sideKey];
      if (!existing || (s.submitted_at && (!existing.submitted_at || s.submitted_at >= existing.submitted_at))) {
        byGame[gn][sideKey] = s;
      }
    });

    // Sort by game_number; game_number=0 (unset) goes to a "misc" section.
    var games = Object.keys(byGame)
      .map(Number)
      .sort(function (a, b) { return a - b; })
      .map(function (gn) {
        return { game_number: gn, side1: byGame[gn][1], side2: byGame[gn][2] };
      });
    return { grouped: true, games: games };
  }

  function renderEvidence(data) {
    var container = $('#evidence-container');
    var split = $('#evidence-split');
    var mismatch = $('#evidence-mismatch');
    if (!container) return;

    // Hide the legacy split-screen + mismatch banner — new layout encapsulates both.
    if (split) split.classList.add('hidden');
    if (mismatch) mismatch.classList.add('hidden');

    var subs = data.submissions || [];
    var mediaAll = data.media || [];
    var media = mediaAll.filter(function (x) { return x.is_evidence; });
    var vs = data.verification_status;
    var match = data.match || {};
    var teamA = String(match.participant1_name || 'Side 1');
    var teamB = String(match.participant2_name || 'Side 2');

    if (subs.length === 0 && media.length === 0) {
      container.innerHTML = '<div class="text-center py-8">' +
        '<i data-lucide="image-off" class="w-10 h-10 text-dc-border mx-auto mb-2"></i>' +
        '<p class="text-sm text-dc-text/50">No evidence submitted yet</p>' +
        '<p class="text-[11px] text-dc-text/40 mt-1">Once participants submit results, screenshots will appear here.</p>' +
      '</div>';
      if (typeof lucide !== 'undefined') lucide.createIcons();
      return;
    }

    var latest = _evidenceLatestPerSide(subs);
    var summaryHTML = _evidenceSummaryBanner(latest[1], latest[2], vs);

    // P3.2 — use backend evidence_comparison when available; fall back to
    // client-side logic for older responses without the field.
    var backendCmp = (data.evidence_comparison && typeof data.evidence_comparison === 'object')
      ? data.evidence_comparison : null;
    var crossCheckHTML;
    if (backendCmp && backendCmp.state) {
      crossCheckHTML = _crossCheckSummaryFromBackend(backendCmp, teamA, teamB) || '';
    } else {
      crossCheckHTML = _crossCheckSummary(latest[1], latest[2], teamA, teamB) || '';
    }

    // Admin actions row — only rendered when match has a numeric id (i.e.
    // we're inside an actual match detail, not a stale cache render).
    var matchId = match.id ? Number(match.id) : null;
    var workflowStatus = String(data.workflow_result_status || '');
    var stagedOverride = (data.staged_override && typeof data.staged_override === 'object') ? data.staged_override : null;
    var adminActionsHTML = matchId ? _adminReviewActions(matchId, backendCmp, workflowStatus, stagedOverride) : '';

    // B2/B5 — Per-game grouping for BO3/BO5. Backend provides evidence_games[]
    // (computed via compute_per_game_comparison) when any submission has
    // game_number. Fall back to client-side grouping for BO1 or legacy.
    var backendGames = (Array.isArray(data.evidence_games) && data.evidence_games.length)
      ? data.evidence_games : null;
    var grouping = backendGames ? { grouped: true, games: null } : _groupByGame(subs);
    var cardsHTML;
    if (grouping.grouped) {
      // Build a lookup of submissions by id for the backend evidence_games path.
      var subById = {};
      subs.forEach(function (s) { if (s && s.id != null) subById[String(s.id)] = s; });

      var gameList = backendGames || grouping.games;
      cardsHTML = gameList.map(function (g) {
        var gn = g.game_number;
        var gameLabel = gn > 0 ? 'Game ' + gn : 'Ungrouped (Legacy)';
        // Backend evidence_games path: g.side1/side2 are summary dicts (not full subs).
        // Client grouping path: g.side1/side2 are full submission objects.
        // Use submission id to find the full sub object for rendering.
        var _resolveFullSub = function (sideData) {
          if (!sideData) return null;
          // Backend summary has submission_id; client obj has id directly.
          var sid = sideData.submission_id || sideData.id;
          return sid ? (subById[String(sid)] || sideData) : sideData;
        };
        var mapName = g.map || '';
        var p1 = _resolveFullSub(g.side1), p2 = _resolveFullSub(g.side2);
        if (!mapName && p1 && p1.raw_result_payload && p1.raw_result_payload.map) mapName = String(p1.raw_result_payload.map);
        if (!mapName && p2 && p2.raw_result_payload && p2.raw_result_payload.map) mapName = String(p2.raw_result_payload.map);

        // Per-game OCR state badge. Backend state (from compute_per_game_comparison)
        // takes priority; falls back to simple client-side status check.
        var gameOcrState = '';
        var backendState = String(g.state || '');
        if (backendState) {
          var badgeMap = {
            consistent:              { txt:'text-emerald-300', icon:'check-circle-2', label:'Consistent' },
            mismatch_submitted:      { txt:'text-rose-300',    icon:'alert-triangle',  label:'Score Mismatch' },
            mismatch_ocr:            { txt:'text-rose-300',    icon:'alert-triangle',  label:'OCR Mismatch' },
            mismatch_submitted_vs_ocr:{ txt:'text-rose-300',   icon:'alert-triangle',  label:'Sub≠OCR' },
            ocr_failed:              { txt:'text-rose-400',    icon:'x-circle',        label:'Scan Failed' },
            waiting_scan:            { txt:'text-dc-text/50',  icon:'clock',           label:'Awaiting Scan' },
            waiting_one:             { txt:'text-dc-text/50',  icon:'clock',           label:'Awaiting Submission' },
            missing_screenshot:      { txt:'text-amber-300',   icon:'image-off',       label:'Missing Screenshot' },
          };
          var bm = badgeMap[backendState];
          if (bm) {
            gameOcrState = '<span class="text-[9px] uppercase tracking-widest font-bold ' + bm.txt + ' flex items-center gap-1">' +
              '<i data-lucide="' + bm.icon + '" class="w-3 h-3"></i>' + bm.label + '</span>';
          }
        } else if (p1 || p2) {
          // Client-side fallback for when backend evidence_games isn't available.
          var s1st = String((p1 && p1.ocr_status) || '');
          var s2st = String((p2 && p2.ocr_status) || '');
          if (s1st === 'failed' || s2st === 'failed') {
            gameOcrState = '<span class="text-[9px] uppercase tracking-widest font-bold text-rose-400">Scan Failed</span>';
          } else if (s1st === 'pending' || s2st === 'pending' || s1st === 'running' || s2st === 'running') {
            gameOcrState = '<span class="text-[9px] uppercase tracking-widest font-bold text-dc-text/60 animate-pulse">Scanning…</span>';
          }
        }

        return '<div class="mt-3">' +
          '<div class="flex items-center justify-between mb-2">' +
            '<div class="flex items-center gap-2">' +
              '<span class="text-[9px] font-black uppercase tracking-widest border border-dc-border/60 text-dc-text/60 rounded px-2 py-0.5">' + esc(gameLabel) + '</span>' +
              (mapName ? '<span class="text-[9px] text-dc-text/60 font-mono">' + esc(mapName) + '</span>' : '') +
            '</div>' +
            (gameOcrState ? '<div>' + gameOcrState + '</div>' : '') +
          '</div>' +
          '<div class="grid grid-cols-1 md:grid-cols-2 gap-3">' +
            _evidenceCard(1, g.side1, teamA) +
            _evidenceCard(2, g.side2, teamB) +
          '</div>' +
        '</div>';
      }).join('');
    } else {
      // BO1 or no game_number — clean side-by-side layout.
      cardsHTML = '<div class="grid grid-cols-1 md:grid-cols-2 gap-3 mt-3">' +
        _evidenceCard(1, latest[1], teamA) +
        _evidenceCard(2, latest[2], teamB) +
      '</div>';
    }

    var mediaHTML  = _evidenceMediaSection(media);

    // Evidence timeline (audit trail) — from backend when present.
    var timelineHTML = '';
    var timeline = data.evidence_timeline;
    if (Array.isArray(timeline) && timeline.length) {
      var rows = timeline.slice().reverse().map(function (e) {
        var ts = e.ts ? formatDateTime(e.ts) : '';
        var who = e.automated ? 'System' : (e.user_id ? 'User #' + e.user_id : 'Admin');
        return '<div class="flex items-start gap-2 py-1.5 border-b border-dc-border/20 last:border-0">' +
          '<i data-lucide="' + (e.automated ? 'cpu' : 'user') + '" class="w-3 h-3 text-dc-text/50 mt-0.5 shrink-0"></i>' +
          '<div class="flex-1 min-w-0">' +
            '<p class="text-[11px] text-dc-text leading-snug">' + esc(e.detail || e.action) + '</p>' +
            '<p class="text-[9px] text-dc-text/50 mt-0.5">' + esc(who) + ' · ' + esc(ts) + '</p>' +
          '</div>' +
        '</div>';
      }).join('');
      timelineHTML = '<div class="mt-4">' +
        '<p class="text-[9px] font-black uppercase tracking-widest text-dc-text/50 mb-2">Evidence Audit Trail</p>' +
        '<div class="space-y-0">' + rows + '</div>' +
      '</div>';
    }

    // Archived evidence section — submissions from previous match attempts
    // that were soft-archived by reset. Rendered muted, collapsed by default.
    var archivedSubs = (Array.isArray(data.archived_submissions) && data.archived_submissions.length)
      ? data.archived_submissions : [];
    var archivedHTML = '';
    if (archivedSubs.length) {
      var archivedCards = archivedSubs.map(function (s) {
        var imgUrl = String(s.screenshot_url || '').trim();
        var thumb = imgUrl
          ? '<button type="button" data-click="TOC.matches.openEvidenceLightbox" data-click-args="[&quot;' + esc(imgUrl) + '&quot;,&quot;Archived evidence&quot;]" ' +
              'class="w-full mt-2 rounded-lg overflow-hidden border border-dc-border/30 group">' +
              '<div class="relative" style="aspect-ratio:16/9;">' +
                '<img src="' + esc(imgUrl) + '" alt="Archived" class="w-full h-full object-cover opacity-70 group-hover:opacity-90 transition-opacity" loading="lazy" ' +
                'onerror="this.parentNode.innerHTML=\'<div class=&quot;w-full h-full flex items-center justify-center text-dc-text/30 text-[10px]&quot;>Image unavailable</div>\';" />' +
              '</div>' +
            '</button>'
          : '<div class="mt-2 flex items-center justify-center h-16 rounded-lg border border-dashed border-dc-border/30 text-dc-text/30 text-[10px]">No screenshot</div>';
        var sf = s.score_for != null ? s.score_for : '?';
        var sa = s.score_against != null ? s.score_against : '?';
        var sideLabel = s.side === 1 ? ('Side 1 · ' + esc(teamA)) : (s.side === 2 ? ('Side 2 · ' + esc(teamB)) : 'Unknown side');
        var archivedAt = s.archived_at ? formatDateTime(s.archived_at) : '';
        return '<div class="rounded-lg border border-dc-border/25 bg-dc-bg/30 p-3 opacity-80">' +
          '<div class="flex items-center justify-between mb-1">' +
            '<span class="text-[9px] font-black uppercase tracking-widest text-dc-text/50">' + sideLabel + '</span>' +
            '<span class="text-[9px] font-bold uppercase tracking-widest text-zinc-500 bg-zinc-500/10 border border-zinc-500/20 rounded px-1.5 py-0.5">Archived</span>' +
          '</div>' +
          '<p class="text-sm font-mono font-bold text-dc-text/70 tabular-nums">' + esc(String(sf)) + '–' + esc(String(sa)) + '</p>' +
          thumb +
          '<p class="text-[9px] text-dc-text/40 mt-1.5 font-mono">' + esc(archivedAt) + '</p>' +
          (s.archived_reason ? '<p class="text-[9px] text-dc-text/40 leading-snug">' + esc(s.archived_reason) + '</p>' : '') +
        '</div>';
      }).join('');
      archivedHTML = '<details class="mt-4 group">' +
        '<summary class="cursor-pointer flex items-center gap-2 text-[10px] font-black uppercase tracking-widest text-dc-text/50 hover:text-dc-text transition-colors select-none">' +
          '<i data-lucide="clock" class="w-3.5 h-3.5 shrink-0"></i>' +
          'Previous Attempt Evidence (' + archivedSubs.length + ')' +
          '<i data-lucide="chevron-right" class="w-3.5 h-3.5 shrink-0 group-open:rotate-90 transition-transform"></i>' +
        '</summary>' +
        '<div class="mt-3 grid grid-cols-1 sm:grid-cols-2 gap-3">' + archivedCards + '</div>' +
      '</details>';
    }

    container.innerHTML =
      summaryHTML +
      adminActionsHTML +
      crossCheckHTML +
      cardsHTML +
      mediaHTML +
      archivedHTML +
      timelineHTML;

    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  // ── OCR auto-refresh polling ─────────────────────────────────────────────
  //
  // The TOC SPA has no WebSocket — it uses HTTP polling with cache-stamp
  // invalidation. When an async OCR task is queued (rescan action), the
  // backend bumps the matches cache scope when the task completes. The
  // short-lived poller here catches that and re-renders the Evidence tab
  // without a manual refresh.
  //
  // Design:
  //  * Starts ONLY for the specific match whose scan was queued.
  //  * Polls GET matches/<id>/detail/ every 4 seconds.
  //  * Stops automatically when no submission is in pending/running OCR.
  //  * Hard cap of 90 polls (~6 min) prevents infinite loops if worker dies.
  //  * On completion: re-renders Evidence tab in-place, shows one toast.
  //  * While in-flight: updates submission cards' scanning overlay each tick.
  //  * If user navigates away (selectedMatchId changes): next tick detects
  //    the mismatch and stops silently.

  var _ocrPollTimer    = null;
  var _ocrPollMatchId  = null;
  var _ocrPollCount    = 0;
  var _OCR_POLL_MAX    = 90;   // 90 × 4s = 6 min safety ceiling
  var _OCR_POLL_MS     = 4000; // 4-second cadence (generous for Gemini Flash)
  var _ocrToastFired   = false; // prevent duplicate completion toasts per session

  function _ocrPendingIn(submissions) {
    return (submissions || []).some(function (s) {
      var st = String(s && s.ocr_status || '').toLowerCase();
      return st === 'pending' || st === 'running';
    });
  }

  function _startOcrPolling(matchId) {
    var numericId = Number(matchId);
    if (!numericId) return;
    // If we're already polling this match, don't restart.
    if (_ocrPollTimer && _ocrPollMatchId === numericId) return;
    _stopOcrPolling();
    _ocrPollMatchId = numericId;
    _ocrPollCount   = 0;
    _ocrToastFired  = false;
    _ocrPollTimer   = window.setInterval(function () {
      _ocrPollTick(numericId);
    }, _OCR_POLL_MS);
  }

  function _stopOcrPolling() {
    if (_ocrPollTimer) {
      window.clearInterval(_ocrPollTimer);
      _ocrPollTimer = null;
    }
    _ocrPollMatchId = null;
    _ocrPollCount   = 0;
  }

  async function _ocrPollTick(matchId) {
    // Guard 1 — user navigated to a different match while poll was running.
    if (Number(selectedMatchId) !== matchId && selectedMatchId !== null) {
      _stopOcrPolling();
      return;
    }
    // Guard 2 — safety ceiling.
    _ocrPollCount++;
    if (_ocrPollCount > _OCR_POLL_MAX) {
      _stopOcrPolling();
      if (!_ocrToastFired) {
        _ocrToastFired = true;
        toast('OCR scan is taking longer than expected — verify Celery worker is running.', 'warning');
      }
      return;
    }

    var data;
    try {
      data = await API.get('matches/' + matchId + '/detail/');
    } catch (_) {
      // Network hiccup — silent retry on next tick.
      return;
    }

    var subs = (data && data.submissions) || [];
    var stillActive = _ocrPendingIn(subs);

    if (stillActive) {
      // OCR still running — update the Evidence tab in-place so the scanning
      // overlay stays current (new tick may have advanced the stage messages).
      if (Number(selectedMatchId) === matchId) {
        selectedMatchDetail = data;
        renderEvidence(data);
        switchDetailTab('evidence');
      }
      return; // continue polling
    }

    // All scans have settled (completed / failed / skipped / empty).
    _stopOcrPolling();

    if (Number(selectedMatchId) === matchId) {
      selectedMatchDetail = data;
      renderEvidence(data);
      switchDetailTab('evidence');

      if (!_ocrToastFired) {
        _ocrToastFired = true;
        var anyFailed  = subs.some(function (s) { return String(s.ocr_status || '') === 'failed'; });
        var anyDone    = subs.some(function (s) { return String(s.ocr_status || '') === 'completed'; });
        if (anyFailed && !anyDone) {
          toast('Evidence scan failed — check OCR error in the Evidence tab.', 'error');
        } else if (anyFailed) {
          toast('Evidence scan complete (one or more sides failed). Review the Evidence tab.', 'warning');
        } else if (anyDone) {
          toast('Evidence scan complete.', 'success');
        }
      }
    }
  }

  // P3 — Admin Scan Evidence action.
  //
  // Drives a per-card scanning state while the backend OCR pipeline runs.
  // Frontend animates a soft progress bar + cycled stage messages (the OCR
  // call typically takes 30-90s on Gemini Flash, so a passive spinner
  // would feel broken). All copy is platform-native — no vendor names.

  var _scanStages = [
    { at: 0,  msg: 'Preparing evidence…' },
    { at: 8,  msg: 'Reading scoreboard layout…' },
    { at: 22, msg: 'Detecting teams…' },
    { at: 38, msg: 'Extracting score…' },
    { at: 55, msg: 'Matching roster…' },
    { at: 72, msg: 'Comparing result…' },
    { at: 88, msg: 'Saving extraction…' },
  ];

  function _setScanCardState(submissionId, opts) {
    // opts: {phase: 'scanning'|'done'|'error', pct, message, error}
    var btn = document.querySelector('[data-scan-btn-sub="' + submissionId + '"]');
    var overlay = document.querySelector('[data-scan-overlay-sub="' + submissionId + '"]');
    if (!btn || !overlay) return;

    if (opts.phase === 'scanning') {
      btn.disabled = true;
      btn.classList.add('opacity-60', 'cursor-wait');
      overlay.classList.remove('hidden');
      var msgEl = overlay.querySelector('[data-scan-msg]');
      var pctEl = overlay.querySelector('[data-scan-pct]');
      var fillEl = overlay.querySelector('[data-scan-fill]');
      if (msgEl) msgEl.textContent = opts.message || 'Scanning…';
      if (pctEl) pctEl.textContent = Math.floor(opts.pct || 0) + '%';
      if (fillEl) fillEl.style.width = (opts.pct || 0).toFixed(1) + '%';
      overlay.classList.remove('border-rose-400/40', 'bg-rose-500/8');
      overlay.classList.remove('border-emerald-400/40', 'bg-emerald-500/8');
      overlay.classList.add('border-theme/40', 'bg-theme/8');
    } else if (opts.phase === 'done') {
      var msgEl2 = overlay.querySelector('[data-scan-msg]');
      var pctEl2 = overlay.querySelector('[data-scan-pct]');
      var fillEl2 = overlay.querySelector('[data-scan-fill]');
      if (msgEl2) msgEl2.textContent = 'Scan complete';
      if (pctEl2) pctEl2.textContent = '100%';
      if (fillEl2) fillEl2.style.width = '100%';
      overlay.classList.remove('border-theme/40', 'bg-theme/8', 'border-rose-400/40', 'bg-rose-500/8');
      overlay.classList.add('border-emerald-400/40', 'bg-emerald-500/8');
    } else if (opts.phase === 'error') {
      var msgEl3 = overlay.querySelector('[data-scan-msg]');
      if (msgEl3) msgEl3.textContent = opts.error || 'Scan failed';
      overlay.classList.remove('border-theme/40', 'bg-theme/8', 'border-emerald-400/40', 'bg-emerald-500/8');
      overlay.classList.add('border-rose-400/40', 'bg-rose-500/8');
    }
  }

  function _renderScanOverlay(submissionId) {
    // Injects the scanning overlay block above the OCR badge in the card.
    // Idempotent — returns existing element if already mounted.
    var existing = document.querySelector('[data-scan-overlay-sub="' + submissionId + '"]');
    if (existing) return existing;
    var card = document.querySelector('[data-scan-btn-sub="' + submissionId + '"]')?.closest('.rounded-xl');
    if (!card) return null;
    var ocrSection = card.querySelector('.border-t');
    if (!ocrSection) return null;
    var overlay = document.createElement('div');
    overlay.setAttribute('data-scan-overlay-sub', String(submissionId));
    overlay.className = 'mt-3 rounded-lg border border-theme/40 bg-theme/8 p-3';
    overlay.innerHTML =
      '<div class="flex items-center justify-between mb-2">' +
        '<span class="flex items-center gap-1.5 text-[10px] font-black uppercase tracking-widest text-theme">' +
          '<i data-lucide="scan-line" class="w-3.5 h-3.5 animate-pulse"></i>' +
          '<span data-scan-msg>Preparing evidence…</span>' +
        '</span>' +
        '<span class="text-[10px] font-mono font-bold tabular-nums text-theme" data-scan-pct>0%</span>' +
      '</div>' +
      '<div class="h-1 bg-black/40 rounded-full overflow-hidden">' +
        '<div class="h-full bg-gradient-to-r from-theme to-purple-400 transition-all duration-500 ease-out" data-scan-fill style="width:0%;"></div>' +
      '</div>';
    ocrSection.parentNode.insertBefore(overlay, ocrSection);
    if (typeof lucide !== 'undefined') try { lucide.createIcons({nodes:[overlay]}); } catch(_){}
    return overlay;
  }

  async function scanEvidence(submissionId, force) {
    if (!submissionId) { toast('Submission id missing.', 'error'); return; }
    // Normalize ``selectedMatchId`` defensively — guards against any caller
    // that passes a match object instead of the numeric id.
    var matchId = (selectedMatchId && typeof selectedMatchId === 'object')
      ? selectedMatchId.id
      : selectedMatchId;
    matchId = Number(matchId);
    if (!matchId) { toast('Select a match first.', 'error'); return; }
    var forceParam = (force === 1 || force === '1' || force === true) ? '?force=1' : '';
    var endpoint = 'matches/' + matchId + '/submissions/' + submissionId + '/scan/' + forceParam;

    // Mount the scanning overlay above the OCR section, then drive it
    // with a timed soft progress bar + cycled stage messages.
    _renderScanOverlay(submissionId);
    _setScanCardState(submissionId, {phase: 'scanning', pct: 0, message: _scanStages[0].msg});
    var startedAt = Date.now();
    var ticker = window.setInterval(function () {
      var elapsed = (Date.now() - startedAt) / 1000;
      // Approach 95% over ~75s; cap there until response arrives.
      var pct;
      if (elapsed < 60)      pct = (elapsed / 60) * 85;
      else if (elapsed < 90) pct = 85 + ((elapsed - 60) / 30) * 10;
      else                    pct = 95;
      // Pick the latest stage whose ``at`` percentage has been crossed.
      var stage = _scanStages[0];
      for (var i = _scanStages.length - 1; i >= 0; i--) {
        if (pct >= _scanStages[i].at) { stage = _scanStages[i]; break; }
      }
      _setScanCardState(submissionId, {phase: 'scanning', pct: pct, message: stage.msg});
    }, 600);

    var resp = null;
    var errorMsg = '';
    try {
      resp = await API(endpoint, { method: 'POST', timeout: 120000 });
    } catch (e) {
      errorMsg = parseApiError(e) || 'Unknown error';
    }
    window.clearInterval(ticker);

    var status = String((resp && resp.ocr_status) || '').toLowerCase();
    if (status === 'completed') {
      _setScanCardState(submissionId, {phase: 'done'});
      toast('Evidence scanned.', 'success');
    } else if (status === 'failed') {
      _setScanCardState(submissionId, {phase: 'error', error: 'Scan failed: ' + String(resp.ocr_error || 'unknown error')});
      toast('Scan failed: ' + String(resp.ocr_error || 'unknown error'), 'error');
    } else if (status === 'skipped') {
      _setScanCardState(submissionId, {phase: 'error', error: 'Skipped: ' + String(resp.ocr_error || 'no service for this game.')});
      toast('Scan skipped: ' + String(resp.ocr_error || 'no service for this game.'), 'info');
    } else if (errorMsg) {
      _setScanCardState(submissionId, {phase: 'error', error: errorMsg});
      toast('Scan failed: ' + errorMsg, 'error');
    } else {
      _setScanCardState(submissionId, {phase: 'error', error: 'Unexpected response (status=' + status + ')'});
      toast('Unexpected scan response.', 'error');
    }

    // Refresh match detail so updated OCR fields render (this also blows
    // away our overlay — the card is re-rendered from the new payload).
    try {
      await selectMatch(matchId);
    } catch (_) { /* non-fatal */ }
  }

  // P3.5 — 5v5 scorecard: preview + confirm before applying OCR data.
  //
  // Shows a modal preview of the extracted players + scores before
  // populating the KDA grid, so the admin can confirm before overwriting.
  // The preview highlights matched vs unmatched players and the extracted
  // score so they can judge accuracy quickly.
  //
  // After confirming: calls _applyTeam5v5AIResult with the OCR data
  // (existing function that handles roster matching + confidence labels).
  // Admin must still click "Save Player Stats" to persist.

  var _5v5PreviewSubId = null; // submission id pending confirmation

  function populateGridFromOCR(submissionId) {
    if (!submissionId) { toast('Submission id missing.', 'error'); return; }
    if (!selectedMatchDetail || !selectedMatchDetail.submissions) {
      toast('Match detail not loaded.', 'error');
      return;
    }
    var sub = selectedMatchDetail.submissions.find(function (s) {
      return String(s.id) === String(submissionId);
    });
    if (!sub) { toast('Submission not found.', 'error'); return; }
    var ext = sub.ocr_extracted;
    if (!ext || typeof ext !== 'object') {
      toast('No OCR extraction available. Run Scan Evidence first.', 'error');
      return;
    }
    // If no participant player data in extraction, skip preview and apply directly.
    if (!ext.participant1_players && !ext.participant2_players) {
      _applyTeam5v5AIResult(ext);
      toast('Scorecard pre-filled. Review rows and save.', 'success');
      return;
    }

    _5v5PreviewSubId = submissionId;
    _showGridPreviewModal(ext, sub);
  }

  function _showGridPreviewModal(ext, sub) {
    var existing = document.getElementById('5v5-preview-modal');
    if (existing && existing.parentNode) existing.parentNode.removeChild(existing);

    var p1Score = ext.participant1_score != null ? ext.participant1_score : '?';
    var p2Score = ext.participant2_score != null ? ext.participant2_score : '?';
    var confidence = sub && sub.ocr_confidence != null
      ? Math.round(Number(sub.ocr_confidence) * 100) + '%'
      : 'unknown';

    function _playerRows(players, sideLabel) {
      if (!Array.isArray(players) || !players.length) {
        return '<p class="text-[11px] text-dc-text/50 italic py-2">No player data.</p>';
      }
      return players.map(function (p) {
        var matched = p && p.user_id != null;
        var conf = String(p && p.mapping_confidence || '');
        var ign = String((p && p.ign) || '—');
        var label = matched
          ? '<span class="text-emerald-400">' + esc(p.matched_label || ign) + '</span>'
          : '<span class="text-amber-300">' + esc(ign) + ' <span class="text-[9px]">(no match)</span></span>';
        var stats = p
          ? (String(p.kills||0) + '/' + String(p.deaths||0) + '/' + String(p.assists||0) +
             ' ACS:' + String(p.acs||0))
          : '—';
        return '<div class="flex items-center gap-3 py-1 border-b border-dc-border/20 last:border-0 text-[11px]">' +
          '<span class="w-1.5 h-1.5 rounded-full shrink-0 ' + (matched ? 'bg-emerald-400' : 'bg-amber-400') + '"></span>' +
          '<span class="flex-1 min-w-0">' + label + '</span>' +
          '<span class="font-mono text-dc-text shrink-0">' + esc(stats) + '</span>' +
        '</div>';
      }).join('');
    }

    var p1rows = _playerRows(ext.participant1_players, 'Side 1');
    var p2rows = _playerRows(ext.participant2_players, 'Side 2');

    var modal = document.createElement('div');
    modal.id = '5v5-preview-modal';
    modal.className = 'fixed inset-0 z-[200] flex items-center justify-center bg-black/80 backdrop-blur-sm p-4';
    modal.innerHTML =
      '<div class="w-full max-w-2xl bg-dc-panel border border-dc-border rounded-2xl overflow-hidden shadow-2xl">' +
        '<div class="flex items-center justify-between px-5 py-3.5 border-b border-dc-border">' +
          '<div>' +
            '<h3 class="text-sm font-black text-white uppercase tracking-widest">Preview: Populate 5v5 Scorecard</h3>' +
            '<p class="text-[10px] text-dc-text/60 mt-0.5">Extracted score: ' + esc(String(p1Score)) + '–' + esc(String(p2Score)) + ' · Confidence: ' + esc(confidence) + '</p>' +
          '</div>' +
          '<button type="button" id="5v5-preview-close" class="w-8 h-8 rounded-lg bg-dc-bg border border-dc-border flex items-center justify-center hover:bg-white/5">' +
            '<i data-lucide="x" class="w-4 h-4 text-dc-text"></i>' +
          '</button>' +
        '</div>' +
        '<div class="p-5 grid grid-cols-1 md:grid-cols-2 gap-4 max-h-[60vh] overflow-y-auto">' +
          '<div>' +
            '<p class="text-[9px] font-black uppercase tracking-widest text-dc-text/50 mb-2">Side 1 Players</p>' +
            p1rows +
          '</div>' +
          '<div>' +
            '<p class="text-[9px] font-black uppercase tracking-widest text-dc-text/50 mb-2">Side 2 Players</p>' +
            p2rows +
          '</div>' +
        '</div>' +
        '<div class="flex items-center justify-between px-5 py-3.5 border-t border-dc-border bg-dc-bg/60">' +
          '<p class="text-[10px] text-amber-300/90 flex items-center gap-1.5">' +
            '<i data-lucide="alert-triangle" class="w-3.5 h-3.5"></i>' +
            'Unmatched players (amber) will be shown as empty rows for manual assignment.' +
          '</p>' +
          '<div class="flex items-center gap-2">' +
            '<button type="button" id="5v5-preview-cancel" class="px-3 py-2 rounded-lg border border-dc-border text-[11px] font-bold uppercase tracking-widest text-dc-text hover:bg-dc-surface transition-colors">Cancel</button>' +
            '<button type="button" id="5v5-preview-apply" class="px-4 py-2 rounded-lg bg-purple-500/20 border border-purple-500/40 text-purple-200 text-[11px] font-black uppercase tracking-widest hover:bg-purple-500/30 transition-colors flex items-center gap-1.5">' +
              '<i data-lucide="grid-3x3" class="w-3.5 h-3.5"></i>Apply to Scorecard' +
            '</button>' +
          '</div>' +
        '</div>' +
      '</div>';

    document.body.appendChild(modal);
    if (typeof lucide !== 'undefined') try { lucide.createIcons(); } catch (_) {}

    var closeBtn = document.getElementById('5v5-preview-close');
    var cancelBtn = document.getElementById('5v5-preview-cancel');
    var applyBtn = document.getElementById('5v5-preview-apply');
    var _closeModal = function () { if (modal.parentNode) modal.parentNode.removeChild(modal); };

    if (closeBtn) closeBtn.addEventListener('click', _closeModal);
    if (cancelBtn) cancelBtn.addEventListener('click', _closeModal);
    if (applyBtn) applyBtn.addEventListener('click', function () {
      _closeModal();
      _applyTeam5v5AIResult(ext);
      toast('Scorecard populated from OCR. Unmatched rows are empty — assign manually. Save when ready.', 'success');
    });
    modal.addEventListener('click', function (e) {
      if (e.target === modal) _closeModal();
    });
    document.addEventListener('keydown', function esc(e) {
      if (e.key === 'Escape') { _closeModal(); document.removeEventListener('keydown', esc); }
    });
  }

  // Click-to-enlarge lightbox for evidence images.
  function openEvidenceLightbox(url, caption) {
    if (!url) return;
    var existing = document.getElementById('toc-evidence-lightbox');
    if (existing && existing.parentNode) existing.parentNode.removeChild(existing);

    var overlay = document.createElement('div');
    overlay.id = 'toc-evidence-lightbox';
    overlay.className = 'fixed inset-0 z-[200] flex items-center justify-center bg-black/85 backdrop-blur-sm p-4';
    overlay.setAttribute('role', 'dialog');
    overlay.setAttribute('aria-modal', 'true');
    overlay.innerHTML =
      '<button type="button" data-evidence-close ' +
        'class="absolute top-4 right-4 w-10 h-10 rounded-full bg-white/10 hover:bg-white/20 border border-white/20 flex items-center justify-center text-white transition-colors">' +
        '<i data-lucide="x" class="w-5 h-5 pointer-events-none"></i>' +
      '</button>' +
      '<div class="max-w-5xl w-full max-h-[90vh] flex flex-col items-center gap-3">' +
        (caption ? '<p class="text-xs font-bold text-white/80 uppercase tracking-widest">' + esc(caption) + '</p>' : '') +
        '<img src="' + esc(url) + '" alt="' + esc(caption || 'Evidence') + '" class="max-w-full max-h-[80vh] object-contain rounded-lg shadow-2xl" ' +
          'onerror="this.parentNode.innerHTML=\'<p class=&quot;text-white text-sm&quot;>Image could not be loaded.</p>\';" />' +
      '</div>';

    function close() {
      if (overlay.parentNode) overlay.parentNode.removeChild(overlay);
      document.removeEventListener('keydown', onKey);
    }
    function onKey(e) { if (e.key === 'Escape') close(); }

    overlay.addEventListener('click', function (e) {
      if (e.target === overlay || (e.target && e.target.hasAttribute && e.target.hasAttribute('data-evidence-close'))) {
        close();
      }
    });
    document.addEventListener('keydown', onKey);
    document.body.appendChild(overlay);
    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  /* -- Audit Trail Tab -- */
  function renderAuditTrail(data) {
    var container = $('#audit-trail');
    if (!container) return;

    var timeline = data.timeline || [];
    var notes = data.notes || [];
    var disputes = data.disputes || [];

    var entries = [];
    timeline.forEach(function (t) { entries.push({ time: t.created_at, type: 'event', icon: 'activity', color: 'text-theme', text: t.description || t.action }); });
    notes.forEach(function (n) { entries.push({ time: n.created_at, type: 'note', icon: 'message-square', color: 'text-dc-info', text: n.text, by: n.author || ('User #' + (n.user_id || '?')) }); });
    disputes.forEach(function (d) { entries.push({ time: d.opened_at || d.created_at, type: 'dispute', icon: 'flag', color: 'text-dc-danger', text: (d.reason_code || 'dispute') + ': ' + (d.description || ''), by: d.opened_by_name || d.filed_by }); });

    entries.sort(function (a, b) { return new Date(b.time) - new Date(a.time); });

    if (!entries.length) {
      container.innerHTML = '<div class="flex items-center justify-center py-10"><p class="text-sm text-dc-text/50 font-mono">No audit entries</p></div>';
      return;
    }

    container.innerHTML = entries.map(function (e) {
      return '<div class="flex gap-3 px-4 py-3">' +
        '<div class="w-7 h-7 rounded-full bg-dc-bg border border-dc-border flex items-center justify-center shrink-0 mt-0.5">' +
        '<i data-lucide="' + e.icon + '" class="w-3.5 h-3.5 ' + e.color + '"></i></div>' +
        '<div class="flex-1 min-w-0">' +
        '<p class="text-sm text-dc-textBright">' + esc(e.text) + '</p>' +
        '<div class="flex items-center gap-2 mt-0.5">' +
        '<span class="text-xs text-dc-text font-mono">' + (e.time ? formatDateTime(e.time) : '') + '</span>' +
        (e.by ? '<span class="text-xs text-dc-text">&middot; ' + esc(e.by) + '</span>' : '') +
        '</div></div></div>';
    }).join('');

    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  /* -- Detail Tab Switcher -- */
  function switchDetailTab(tab) {
    $$('.detail-tab').forEach(function (el) {
      var t = el.dataset.detailTab;
      if (t === tab) {
        el.classList.add('active', 'text-theme', 'border-b-theme');
        el.classList.remove('text-dc-text', 'border-transparent');
        el.setAttribute('aria-selected', 'true');
      } else {
        el.classList.remove('active', 'text-theme', 'border-b-theme');
        el.classList.add('text-dc-text', 'border-transparent');
        el.setAttribute('aria-selected', 'false');
      }
    });
    $$('.detail-tab-content').forEach(function (el) { el.classList.add('hidden'); });
    var target = $('#detail-tab-' + tab);
    if (target) target.classList.remove('hidden');
    if (tab === 'veto') loadVetoTab();
  }

  /* ============================================================
     ACTIONS -- Medic + Score + Dispute + Reset
  ============================================================ */
  async function markLive(id) {
    var matchId = id || selectedMatchId;
    if (!matchId) return;
    try { await API.post('matches/' + matchId + '/mark-live/'); toast('Match started', 'success'); refresh(); selectMatch(matchId); }
    catch (e) { toast(e.message || 'Failed', 'error'); }
  }

  async function pause(id) {
    var matchId = id || selectedMatchId;
    if (!matchId) return;
    try { await API.post('matches/' + matchId + '/pause/'); toast('Match paused', 'info'); refresh(); selectMatch(matchId); }
    catch (e) { toast(e.message || 'Failed', 'error'); }
  }

  async function resume(id) {
    var matchId = id || selectedMatchId;
    if (!matchId) return;
    try { await API.post('matches/' + matchId + '/resume/'); toast('Match resumed', 'success'); refresh(); selectMatch(matchId); }
    catch (e) { toast(e.message || 'Failed', 'error'); }
  }

  function forceComplete(id) {
    var matchId = id || selectedMatchId;
    if (!matchId) return;
    TOC.dangerConfirm({
      title: 'Force-Complete Match',
      message: 'The match outcome will be finalized immediately. This cannot be undone.',
      confirmText: 'Force Complete',
      onConfirm: async function () {
        try { await API.post('matches/' + matchId + '/force-complete/'); toast('Match force-completed', 'info'); refresh(); selectMatch(matchId); }
        catch (e) { toast(e.message || 'Failed', 'error'); }
      },
    });
  }

  function openOfficialResult() {
    switchDetailTab('score');
    var input = $('#score-input-a');
    if (input) { input.scrollIntoView({block:'center'}); input.focus(); }
  }
  var _officialScoreSaving = false;
  async function submitScore() {
    if (!selectedMatchId) { toast('No match selected', 'error'); return; }
    if (_officialScoreSaving) return;
    var rawA = $('#score-input-a')?.value, rawB = $('#score-input-b')?.value;
    var p1 = Number(rawA), p2 = Number(rawB);
    if (!rawA || !rawB || !Number.isInteger(p1) || !Number.isInteger(p2) || p1 < 0 || p2 < 0) {
      toast('Enter both actual scores as non-negative integers.', 'error'); return;
    }
    var winner = $('#score-winner')?.value || '';
    var note = $('#score-note')?.value || '';
    var selected = allMatches.find(function (x) { return x.id === selectedMatchId; });
    var drawAllowed = isDrawAllowed(selected);
    var winnerSide = normalizeWinnerSide(winner);

    var ending = currentEnding();
    if (ending === 'pens') {
      if (p1 !== p2) { toast('A shoot-out only follows a level score. Enter the score after extra time.', 'error'); return; }
      var k1 = readPens(1), k2 = readPens(2);
      if (k1 == null || k2 == null || k1 === k2) { toast('Enter the shoot-out score. It cannot be level.', 'error'); return; }
      if (!winnerSide) winnerSide = k1 > k2 ? '1' : '2';
    }

    if (p1 === p2) {
      if (drawAllowed) {
        winnerSide = 'draw';
      } else if (!winnerSide) {
        toast('Tie scores require selecting a winner for this format.', 'error');
        return;
      }
    } else if (winnerSide === 'draw') {
      toast('Draw can only be selected when scores are tied.', 'error');
      return;
    } else if (!winnerSide) {
      winnerSide = p1 > p2 ? '1' : '2';
    }

    if (winnerSide === 'draw' && !drawAllowed) {
      toast('Draw results are disabled for this match format.', 'error');
      return;
    }

    var body = { participant1_score: p1, participant2_score: p2 };
    if (winnerSide) body.winner_side = winnerSide;
    if (note) body.admin_note = note;

    var football = collectFootballStats(selected || {
      participant1_name: $('#score-label-a')?.textContent || 'Team A',
      participant2_name: $('#score-label-b')?.textContent || 'Team B',
    });
    if (football) body.football_stats = football;
    var potmBox = $('#score-potm');
    if (potmBox && !potmBox.hidden) body.potm = matchPotm;

    var matchId = selectedMatchId;
    _officialScoreSaving = true;
    var saveButton = document.querySelector('[data-click="TOC.matches.submitScore"]');
    if (saveButton) saveButton.disabled = true;
    try {
      await API.post('matches/' + matchId + '/score/', body, { timeout: 60000 });
      toast('Official result saved', 'success');
      unlockedResults[matchId] = false;  // lock again after saving
      await refresh({force:true});
      if (selectedMatchId === matchId) await selectMatch(matchId);
    } catch (e) {
      if (/took too long/i.test(e.message || '')) {
        // The server usually finishes the save anyway: show what it stored instead of inviting a second save.
        toast('The server is slow. Reloading the match: check the result before saving again.', 'info');
        await refresh({force:true}).catch(function () {});
        if (selectedMatchId === matchId) await selectMatch(matchId).catch(function () {});
      } else {
        toast(e.message || 'Failed to submit score', 'error');
      }
    } finally {
      _officialScoreSaving = false;
      if (saveButton) saveButton.disabled = false;
    }
  }

  /* -- Dispute Modal (replaces prompt()) -- */
  function openDispute() {
    if (!selectedMatchId) { toast('No match selected', 'error'); return; }
    var modal = $('#dispute-modal');
    if (modal) {
      modal.classList.remove('hidden');
      var desc = $('#dispute-description');
      if (desc) { desc.value = ''; desc.focus(); }
      var code = $('#dispute-reason-code');
      if (code) code.value = 'score_mismatch';
    }
  }

  function closeDisputeModal() {
    var modal = $('#dispute-modal');
    if (modal) modal.classList.add('hidden');
  }

  async function confirmDispute() {
    if (!selectedMatchId) return;
    var reasonCode = $('#dispute-reason-code')?.value || 'other';
    var description = $('#dispute-description')?.value || '';
    if (!description.trim()) { toast('Please describe the issue', 'error'); return; }

    try {
      await API.post('matches/' + selectedMatchId + '/verify/', {
        action: 'dispute',
        reason_code: reasonCode,
        notes: description,
        participant1_score: parseInt($('#score-input-a')?.value) || 0,
        participant2_score: parseInt($('#score-input-b')?.value) || 0,
      });
      toast('Dispute opened', 'warning');
      closeDisputeModal();
      refresh();
      selectMatch(selectedMatchId);
    } catch (e) { toast(e.message || 'Failed', 'error'); }
  }

  // ── Reset Match — safety confirmation modal (P3 hardening) ─────────────
  // One-click reset is blocked. Admin must read the consequences panel and
  // type "RESET" before the backend accepts the request. Evidence screenshots
  // are SOFT-ARCHIVED (not deleted) so they remain available for audit.

  function resetMatch() {
    if (!selectedMatchId) { toast('No match selected', 'error'); return; }
    var matchId = selectedMatchId;
    var m = (allMatches || []).find(function (x) { return x.id === matchId; }) || {};
    var matchDetail = selectedMatchDetail ? (selectedMatchDetail.match || {}) : {};
    var p1 = esc(matchDetail.participant1_name || m.participant1_name || 'Side 1');
    var p2 = esc(matchDetail.participant2_name || m.participant2_name || 'Side 2');
    var sc1 = matchDetail.participant1_score != null ? matchDetail.participant1_score : (m.participant1_score != null ? m.participant1_score : '—');
    var sc2 = matchDetail.participant2_score != null ? matchDetail.participant2_score : (m.participant2_score != null ? m.participant2_score : '—');
    var matchState = String(matchDetail.state || m.state || '').toLowerCase();
    var wfStatus = String((selectedMatchDetail && selectedMatchDetail.workflow_result_status) || '');

    // Build context-specific warnings.
    var warnings = [];
    if (matchState === 'completed') warnings.push('Match is already COMPLETED. Bracket may have advanced.');
    if (wfStatus === 'verified' || matchState === 'completed') warnings.push('Result was verified. Resetting will undo this.');
    if (wfStatus.includes('staged') || wfStatus.includes('ocr')) warnings.push('Evidence review/OCR in progress. Review will be cleared.');
    if (wfStatus.includes('review')) warnings.push('Flagged for staff review. Flag will be cleared.');
    var subs = (selectedMatchDetail && selectedMatchDetail.submissions) || [];
    if (subs.length > 0) warnings.push('Both teams\'s submitted evidence will be ARCHIVED (not deleted). Screenshots remain visible in audit.');

    var warningHtml = warnings.map(function (w) {
      return '<div class="flex items-start gap-1.5 text-[11px] text-amber-200">' +
        '<i data-lucide="alert-triangle" class="w-3.5 h-3.5 shrink-0 mt-0.5"></i>' +
        '<span>' + esc(w) + '</span>' +
      '</div>';
    }).join('');

    var existing = document.getElementById('toc-reset-match-modal');
    if (existing && existing.parentNode) existing.parentNode.removeChild(existing);

    var modal = document.createElement('div');
    modal.id = 'toc-reset-match-modal';
    modal.className = 'fixed inset-0 z-[200] flex items-center justify-center bg-black/85 backdrop-blur-sm p-4';
    modal.setAttribute('role', 'dialog');
    modal.setAttribute('aria-modal', 'true');
    modal.innerHTML =
      '<div class="w-full max-w-md bg-dc-panel border border-dc-danger/40 rounded-2xl overflow-hidden shadow-2xl">' +
        '<div class="px-5 py-4 border-b border-dc-border flex items-center gap-3" style="background:linear-gradient(90deg,rgba(239,68,68,.12) 0%,transparent 100%)">' +
          '<div class="w-10 h-10 rounded-xl bg-dc-danger/20 border border-dc-danger/40 flex items-center justify-center shrink-0">' +
            '<i data-lucide="rotate-ccw" class="w-5 h-5 text-dc-danger"></i>' +
          '</div>' +
          '<div>' +
            '<h3 class="text-sm font-black text-white uppercase tracking-widest">Reset Match</h3>' +
            '<p class="text-[10px] text-dc-text/60 mt-0.5">High-risk operation — read carefully before confirming.</p>' +
          '</div>' +
        '</div>' +
        '<div class="p-5 space-y-4">' +
          '<div class="p-3 rounded-xl bg-dc-bg/60 border border-dc-border/40 flex items-center gap-3">' +
            '<div class="flex-1 min-w-0">' +
              '<p class="text-[9px] font-black uppercase tracking-widest text-dc-text/50 mb-1">Match</p>' +
              '<p class="text-sm font-black text-white">' + p1 + '<span class="text-dc-text/40 mx-2">vs</span>' + p2 + '</p>' +
            '</div>' +
            '<div class="text-right shrink-0">' +
              '<p class="text-[9px] font-black uppercase tracking-widest text-dc-text/50 mb-1">Score</p>' +
              '<p class="font-mono font-black text-white tabular-nums">' + esc(String(sc1)) + '–' + esc(String(sc2)) + '</p>' +
            '</div>' +
          '</div>' +
          '<div class="space-y-2 p-3 rounded-xl border border-amber-400/20 bg-amber-500/6">' +
            '<p class="text-[9px] font-black uppercase tracking-widest text-amber-300/80 mb-2">Consequences</p>' +
            '<div class="space-y-1.5">' + (warningHtml || '<p class="text-[11px] text-dc-text/60">Match state will be reset. Participants can re-submit.</p>') + '</div>' +
            '<p class="text-[11px] text-dc-text/60 mt-2 pt-2 border-t border-dc-border/30">Previous evidence screenshots are SOFT-ARCHIVED. They remain visible in the Evidence tab under "Previous Attempt Evidence".</p>' +
          '</div>' +
          '<div>' +
            '<label class="text-[10px] font-black uppercase tracking-widest text-dc-text/60 block mb-1.5">Type <span class="text-dc-danger font-mono">RESET</span> to confirm</label>' +
            '<input id="reset-confirm-input" type="text" maxlength="10" autocomplete="off" spellcheck="false" ' +
              'class="w-full bg-dc-bg border-2 border-dc-danger/30 rounded-lg px-3 py-2.5 text-sm font-mono text-white focus:border-dc-danger outline-none transition-colors text-center uppercase tracking-widest" ' +
              'placeholder="Type RESET" />' +
          '</div>' +
          '<div class="flex items-center gap-2">' +
            '<button id="reset-cancel-btn" class="flex-1 py-2.5 rounded-lg border border-dc-border text-[11px] font-bold uppercase tracking-widest text-dc-text hover:bg-dc-surface transition-colors">Cancel</button>' +
            '<button id="reset-confirm-btn" disabled class="flex-1 py-2.5 rounded-lg border border-dc-danger/40 bg-dc-danger/15 text-dc-danger text-[11px] font-black uppercase tracking-widest transition-colors opacity-40 cursor-not-allowed flex items-center justify-center gap-1.5">' +
              '<i data-lucide="rotate-ccw" class="w-3.5 h-3.5"></i>Confirm Reset' +
            '</button>' +
          '</div>' +
        '</div>' +
      '</div>';

    document.body.appendChild(modal);
    if (typeof lucide !== 'undefined') try { lucide.createIcons(); } catch (_) {}

    var confirmInput = document.getElementById('reset-confirm-input');
    var confirmBtn   = document.getElementById('reset-confirm-btn');
    var cancelBtn    = document.getElementById('reset-cancel-btn');

    function _close() { if (modal.parentNode) modal.parentNode.removeChild(modal); }

    if (confirmInput) confirmInput.addEventListener('input', function () {
      var ready = confirmInput.value.trim().toUpperCase() === 'RESET';
      confirmBtn.disabled = !ready;
      confirmBtn.classList.toggle('opacity-40', !ready);
      confirmBtn.classList.toggle('cursor-not-allowed', !ready);
      confirmBtn.classList.toggle('cursor-pointer', ready);
      confirmBtn.classList.toggle('hover:bg-dc-danger/25', ready);
    });
    if (cancelBtn) cancelBtn.addEventListener('click', _close);
    if (confirmBtn) confirmBtn.addEventListener('click', async function () {
      if (confirmInput.value.trim().toUpperCase() !== 'RESET') return;
      confirmBtn.disabled = true;
      confirmBtn.textContent = 'Resetting…';
      try {
        await API.post('matches/' + matchId + '/reset/', JSON.stringify({
          confirm_reset: true,
          confirmation_text: 'RESET',
        }));
        _close();
        toast('Match reset. Previous evidence archived.', 'info');
        refresh();
        selectMatch(matchId);
        switchDetailTab('evidence');
      } catch (e) {
        var msg = (e && e.payload && e.payload.error) || e?.message || 'Reset failed';
        toast(msg, 'error');
        confirmBtn.disabled = false;
        confirmBtn.innerHTML = '<i data-lucide="rotate-ccw" class="w-3.5 h-3.5"></i>Confirm Reset';
        if (typeof lucide !== 'undefined') try { lucide.createIcons(); } catch (_) {}
      }
    });
    modal.addEventListener('click', function (e) { if (e.target === modal) _close(); });
    document.addEventListener('keydown', function esc(e) {
      if (e.key === 'Escape') { _close(); document.removeEventListener('keydown', esc); }
    });
    if (confirmInput) setTimeout(function () { confirmInput.focus(); }, 80);
  }

  /* ============================================================
     LOBBY EDITOR
  ============================================================ */
  function openLobbyEditor() {
    if (!selectedMatchId) { toast('No match selected', 'error'); return; }
    var m = allMatches.find(function (x) { return x.id === selectedMatchId; });
    var li = (m && m.lobby_info) || {};

    var modal = $('#lobby-editor-modal');
    if (!modal) return;

    var codeInput = $('#lobby-code-input');
    var passInput = $('#lobby-password-input');
    var mapInput = $('#lobby-map-input');
    var serverInput = $('#lobby-server-input');
    var gmInput = $('#lobby-gamemode-input');

    if (codeInput) codeInput.value = li.lobby_code || '';
    if (passInput) passInput.value = li.password || '';
    if (mapInput) mapInput.value = li.map || '';
    if (serverInput) serverInput.value = li.server || '';
    if (gmInput) gmInput.value = li.game_mode || '';

    modal.classList.remove('hidden');
    if (codeInput) codeInput.focus();
  }

  function closeLobbyEditor() {
    var modal = $('#lobby-editor-modal');
    if (modal) modal.classList.add('hidden');
  }

  async function saveLobbyInfo() {
    if (!selectedMatchId) return;
    var lobbyData = {
      lobby_code: $('#lobby-code-input')?.value || '',
      password: $('#lobby-password-input')?.value || '',
      map: $('#lobby-map-input')?.value || '',
      server: $('#lobby-server-input')?.value || '',
      game_mode: $('#lobby-gamemode-input')?.value || '',
    };

    try {
      await API.post('matches/' + selectedMatchId + '/add-note/', {
        text: '[LOBBY_UPDATE] ' + JSON.stringify(lobbyData),
      });
      toast('Lobby info saved', 'success');
      closeLobbyEditor();
      refresh();
      selectMatch(selectedMatchId);
    } catch (e) { toast(e.message || 'Failed to save lobby info', 'error'); }
  }

  /* --- Legacy overlay bridges (reschedule, forfeit) --------- */
  function openScoreDrawer(id) { selectMatch(id); switchDetailTab('score'); }
  function openDetailDrawer(id) { selectMatch(id); }

  function openRescheduleModal(id) {
    var mid = id || selectedMatchId;
    var m = allMatches.find(function (x) { return x.id === mid; });
    if (!m) return;
    var html = '<div class="p-6 space-y-4">' +
      '<h3 class="font-display font-black text-lg text-white">Reschedule Match #' + m.match_number + '</h3>' +
      '<div><label class="text-xs font-bold text-dc-text uppercase tracking-widest block mb-1.5">New Time</label>' +
      '<input id="rs-time" type="datetime-local" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2.5 text-white text-sm focus:border-theme outline-none"></div>' +
      '<div><label class="text-xs font-bold text-dc-text uppercase tracking-widest block mb-1.5">Reason</label>' +
      '<textarea id="rs-reason" rows="2" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2.5 text-white text-sm focus:border-theme outline-none resize-none" placeholder="Optional reason..."></textarea></div>' +
      '<button data-click="TOC.matches.confirmReschedule" data-click-args="[' + mid + ']" class="w-full py-3 bg-dc-warning text-dc-bg text-xs font-black uppercase tracking-widest rounded-lg hover:opacity-90 transition-opacity">Request Reschedule</button></div>';
    showOverlay('reschedule-overlay', html);
  }

  async function confirmReschedule(id) {
    var time = $('#rs-time')?.value;
    if (!time) { toast('Time required', 'error'); return; }
    try {
      await API.post('matches/' + id + '/reschedule/', {
        new_time: new Date(time).toISOString(),
        reason: $('#rs-reason')?.value || '',
      });
      toast('Reschedule requested', 'success');
      closeOverlay('reschedule-overlay');
      refresh();
    } catch (e) { toast(e.message || 'Failed', 'error'); }
  }

  function openForfeit(id) {
    var mid = id || selectedMatchId;
    var m = allMatches.find(function (x) { return x.id === mid; });
    if (!m) return;
    var html = '<div class="p-6 space-y-4">' +
      '<h3 class="font-display font-black text-lg text-white">Declare Forfeit</h3>' +
      '<p class="text-sm text-dc-text">Select which participant is forfeiting:</p>' +
      '<div class="grid grid-cols-2 gap-3">' +
      '<button data-click="TOC.matches.confirmForfeit" data-click-args="[' + mid + ', ' + m.participant1_id + ']" class="py-3 bg-dc-danger/10 border border-dc-danger/30 text-dc-danger text-sm font-bold rounded-lg hover:bg-dc-danger/20 transition-colors">' + esc(m.participant1_name || 'Team A') + '</button>' +
      '<button data-click="TOC.matches.confirmForfeit" data-click-args="[' + mid + ', ' + m.participant2_id + ']" class="py-3 bg-dc-danger/10 border border-dc-danger/30 text-dc-danger text-sm font-bold rounded-lg hover:bg-dc-danger/20 transition-colors">' + esc(m.participant2_name || 'Team B') + '</button>' +
      '</div></div>';
    showOverlay('forfeit-overlay', html);
  }

  async function confirmForfeit(matchId, forfeiterId) {
    try {
      await API.post('matches/' + matchId + '/forfeit/', { forfeiter_id: forfeiterId });
      toast('Forfeit declared', 'info');
      closeOverlay('forfeit-overlay');
      refresh();
    } catch (e) { toast(e.message || 'Failed', 'error'); }
  }

  /* ============================================================
     Sprint 9: Full-screen Verification Overlay
  ============================================================ */
  var _verifyDetail = null;
  var _evidenceIndex = 0;
  var _zoomScale = 1;
  var _panX = 0, _panY = 0;
  var _isPanning = false, _panStartX = 0, _panStartY = 0;

  async function openVerifyScreen(id) {
    var mid = id || selectedMatchId;
    if (!mid) return;
    try {
      var data = await API.get('matches/' + mid + '/detail/');
      _verifyDetail = data;
      _evidenceIndex = 0;
      _zoomScale = 1;
      _panX = 0; _panY = 0;
      renderVerifyScreen(mid, data);
    } catch (e) {
      toast(e.message || 'Failed to load match detail', 'error');
    }
  }

  function renderVerifyScreen(id, data) {
    var m = data.match;
    var vs = data.verification_status || {};
    var subs = data.submissions || [];
    var media = data.media || [];
    var sc = stateConfig[m.state] || stateConfig.scheduled;

    var evidenceSources = [];
    subs.forEach(function (s, idx) {
      if (s.proof_screenshot_url) {
        evidenceSources.push({
          label: s.submitted_by_team_id ? ('Team ' + (idx === 0 ? 'A' : 'B')) : (s.submitted_by_name || 'Sub ' + (idx + 1)),
          url: s.proof_screenshot_url,
          notes: s.submitter_notes,
        });
      }
    });
    media.filter(function (x) { return x.is_evidence; }).forEach(function (x) {
      evidenceSources.push({ label: x.description || x.media_type, url: x.url });
    });

    var bannerMap = {
      match: { icon: '\u{1F7E2}', cls: 'bg-dc-success/10 border-dc-success/30 text-dc-success' },
      mismatch: { icon: '\u{1F534}', cls: 'bg-dc-danger/10 border-dc-danger/30 text-dc-danger' },
      pending: { icon: '\u{1F7E1}', cls: 'bg-dc-warning/10 border-dc-warning/30 text-dc-warning' },
      finalized: { icon: '\u2705', cls: 'bg-dc-text/10 border-dc-border text-dc-textBright' },
    };
    var b = bannerMap[vs.code] || bannerMap.pending;
    var sub0 = (subs[0] && subs[0].raw_result_payload) || {};

    var evTabsHtml = '';
    if (evidenceSources.length > 1) {
      evTabsHtml = '<div class="flex items-center gap-1 ml-3">';
      evidenceSources.forEach(function (ev, i) {
        evTabsHtml += '<button data-click="TOC.matches.switchEvidence" data-click-args="[' + i + ']" class="px-2.5 py-1 rounded text-xs font-bold transition-colors ' +
          (i === 0 ? 'bg-theme text-dc-bg' : 'bg-dc-bg border border-dc-border text-dc-text hover:text-white') +
          '" id="ev-tab-' + i + '">' + esc(ev.label) + '</button>';
      });
      evTabsHtml += '</div>';
    }

    var subsHtml = '';
    if (subs.length > 0) {
      subs.forEach(function (s, idx) {
        var sCls = (s.status === 'confirmed' || s.status === 'finalized') ? 'bg-dc-success/20 text-dc-success' :
          s.status === 'disputed' ? 'bg-dc-danger/20 text-dc-danger' : 'bg-dc-warning/20 text-dc-warning';
        subsHtml += '<div class="flex items-center gap-3 p-3 rounded-lg ' +
          (idx === 0 ? 'bg-blue-500/5 border border-blue-500/20' : 'bg-purple-500/5 border border-purple-500/20') + '">' +
          '<span class="text-xs font-bold uppercase tracking-widest ' +
          (idx === 0 ? 'text-blue-400' : 'text-purple-400') + ' w-16">' +
          (s.submitted_by_team_id ? (idx === 0 ? 'Capt. A' : 'Capt. B') : esc(s.submitted_by_name || 'Unknown')) + '</span>' +
          '<span class="font-mono font-black text-white text-base flex-1 text-center">' +
          ((s.raw_result_payload && s.raw_result_payload.score_p1 != null) ? s.raw_result_payload.score_p1 : '-') + ' - ' +
          ((s.raw_result_payload && s.raw_result_payload.score_p2 != null) ? s.raw_result_payload.score_p2 : '-') + '</span>' +
          '<span class="text-[11px] px-2 py-0.5 rounded font-bold uppercase tracking-wider ' + sCls + '">' + esc(s.status) + '</span></div>';
      });
    } else {
      subsHtml = '<p class="text-xs text-dc-text text-center py-2">No submissions yet</p>';
    }

    var evidenceHtml;
    if (evidenceSources.length > 0) {
      evidenceHtml = '<img id="evidence-img" src="' + esc(evidenceSources[0].url) + '" alt="Evidence" class="max-w-none select-none" draggable="false" style="transform: scale(1) translate(0px, 0px); transition: transform 0.15s ease;" data-fallback="hide-show-next">' +
        '<div id="evidence-fallback" class="hidden absolute inset-0 flex-col items-center justify-center text-dc-text gap-2"><i data-lucide="image-off" class="w-8 h-8 opacity-30"></i><span class="text-sm">Failed to load</span></div>';
    } else {
      evidenceHtml = '<div class="flex flex-col items-center justify-center text-dc-text gap-2"><i data-lucide="image-off" class="w-8 h-8 opacity-30"></i><span class="text-sm">No evidence submitted</span></div>';
    }

    var html = '<div class="flex flex-col h-full max-h-[90vh]">' +
      '<div class="flex items-center justify-between p-4 border-b border-dc-borderLight bg-dc-panel/80">' +
      '<div class="flex items-center gap-3"><div class="w-8 h-8 rounded-lg bg-theme/20 flex items-center justify-center"><i data-lucide="shield-check" class="w-4 h-4 text-theme"></i></div>' +
      '<div><h3 class="font-display font-black text-white text-sm">R' + m.round_number + ' Match #' + m.match_number + ' &mdash; Verification</h3>' +
      '<p class="text-xs text-dc-text">' + esc(m.participant1_name || 'TBD') + ' vs ' + esc(m.participant2_name || 'TBD') + '</p></div></div>' +
      '<div class="flex items-center gap-2"><span class="text-[11px] font-bold uppercase tracking-wider px-2.5 py-1 rounded-full border ' + sc.cls + '">' + sc.label + '</span>' +
      '<button data-click="TOC.matches.closeOverlay" data-click-args="[&quot;verify-overlay&quot;]" class="w-8 h-8 rounded-lg bg-dc-bg border border-dc-border flex items-center justify-center hover:bg-white/5"><i data-lucide="x" class="w-4 h-4 text-dc-text"></i></button></div></div>' +
      '<div class="mx-4 mt-4 p-3 rounded-lg border ' + b.cls + ' flex items-center gap-2"><span class="text-base">' + b.icon + '</span><div>' +
      '<span class="text-xs font-black uppercase tracking-widest">' + esc(vs.label || 'Pending') + '</span>' +
      '<span class="text-xs ml-2 opacity-80">' + esc(vs.detail || '') + '</span></div></div>' +
      '<div class="flex flex-1 overflow-hidden mt-4 mx-4 mb-4 gap-4" style="min-height:0">' +
      '<div class="flex-1 flex flex-col bg-dc-bg border border-dc-border rounded-xl overflow-hidden">' +
      '<div class="flex items-center justify-between p-3 border-b border-dc-border bg-dc-panel/50"><div class="flex items-center gap-2">' +
      '<i data-lucide="image" class="w-3.5 h-3.5 text-theme"></i><span class="text-xs font-bold text-white uppercase tracking-widest">Evidence Viewer</span>' + evTabsHtml + '</div>' +
      '<div class="flex items-center gap-1">' +
      '<button data-click="TOC.matches.zoomEvidence" data-click-args="[-1]" class="w-7 h-7 rounded bg-dc-bg border border-dc-border flex items-center justify-center hover:bg-white/5"><i data-lucide="zoom-out" class="w-3.5 h-3.5 text-dc-text"></i></button>' +
      '<span id="verify-zoom-level" class="text-xs font-mono text-dc-text w-12 text-center">100%</span>' +
      '<button data-click="TOC.matches.zoomEvidence" data-click-args="[1]" class="w-7 h-7 rounded bg-dc-bg border border-dc-border flex items-center justify-center hover:bg-white/5"><i data-lucide="zoom-in" class="w-3.5 h-3.5 text-dc-text"></i></button>' +
      '<button data-click="TOC.matches.resetZoom" class="w-7 h-7 rounded bg-dc-bg border border-dc-border flex items-center justify-center hover:bg-white/5"><i data-lucide="maximize-2" class="w-3.5 h-3.5 text-dc-text"></i></button></div></div>' +
      '<div id="evidence-canvas" class="flex-1 overflow-hidden relative cursor-grab active:cursor-grabbing flex items-center justify-center bg-black/40" onmousedown="TOC.matches.startPan(event)" onmousemove="TOC.matches.doPan(event)" onmouseup="TOC.matches.endPan()" onmouseleave="TOC.matches.endPan()" onwheel="TOC.matches.wheelZoom(event)" ontouchstart="TOC.matches.startTouch(event)" ontouchmove="TOC.matches.doTouch(event)" ontouchend="TOC.matches.endPan()">' +
      evidenceHtml + '</div></div>' +
      '<div class="w-[380px] flex-shrink-0 flex flex-col gap-4 overflow-y-auto pr-1">' +
      '<div class="bg-dc-surface border border-dc-border rounded-xl overflow-hidden"><div class="p-3 border-b border-dc-border bg-dc-panel/50 flex items-center gap-2"><i data-lucide="git-compare" class="w-3.5 h-3.5 text-theme"></i><span class="text-xs font-bold text-white uppercase tracking-widest">Submitted Scores</span></div>' +
      '<div class="p-4 space-y-3">' + subsHtml + '</div></div>' +
      '<div class="bg-dc-surface border border-dc-border rounded-xl overflow-hidden"><div class="p-3 border-b border-dc-border bg-dc-panel/50 flex items-center gap-2"><i data-lucide="target" class="w-3.5 h-3.5 text-theme"></i><span class="text-xs font-bold text-white uppercase tracking-widest">Final Score</span></div>' +
      '<div class="p-4"><div class="grid grid-cols-2 gap-3"><div><label class="text-xs font-bold text-dc-text uppercase tracking-widest block mb-1.5">' + esc(m.participant1_name || 'Team A') + '</label>' +
      '<input id="verify-p1" type="number" value="' + (sub0.score_p1 != null ? sub0.score_p1 : m.participant1_score) + '" min="0" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2.5 text-white text-base font-mono text-center font-bold focus:border-theme outline-none"></div>' +
      '<div><label class="text-xs font-bold text-dc-text uppercase tracking-widest block mb-1.5">' + esc(m.participant2_name || 'Team B') + '</label>' +
      '<input id="verify-p2" type="number" value="' + (sub0.score_p2 != null ? sub0.score_p2 : m.participant2_score) + '" min="0" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2.5 text-white text-base font-mono text-center font-bold focus:border-theme outline-none"></div></div></div></div>' +
      '<textarea id="verify-notes" rows="2" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2.5 text-white text-sm focus:border-theme outline-none resize-none" placeholder="Optional admin note ..."></textarea>' +
      '<div class="space-y-2">' +
      '<button data-click="TOC.matches.verifyAction" data-click-args="[' + id + ',&quot;confirm&quot;]" class="w-full py-3 bg-dc-success text-dc-bg text-xs font-black uppercase tracking-widest rounded-xl hover:opacity-90 transition-opacity flex items-center justify-center gap-2 ' +
      (m.state === 'completed' ? 'opacity-40 pointer-events-none' : '') + '">\u2705 Confirm & Finalize</button>' +
      '<button data-click="TOC.matches.verifyAction" data-click-args="[' + id + ',&quot;dispute&quot;]" class="w-full py-3 bg-dc-danger/20 border border-dc-danger/30 text-dc-danger text-xs font-black uppercase tracking-widest rounded-xl hover:bg-dc-danger/30 transition-colors flex items-center justify-center gap-2 ' +
      (m.state === 'disputed' ? 'opacity-40 pointer-events-none' : '') + '">\u274C Open Dispute</button>' +
      '<button data-click="TOC.matches.verifyAction" data-click-args="[' + id + ',&quot;note&quot;]" class="w-full py-3 bg-dc-panel border border-dc-border text-dc-textBright text-xs font-black uppercase tracking-widest rounded-xl hover:bg-white/5 transition-colors flex items-center justify-center gap-2">\u{1F4DD} Add Admin Note</button>' +
      '</div></div></div></div>';

    showFullOverlay('verify-overlay', html);
  }

  function switchEvidence(idx) {
    if (!_verifyDetail) return;
    var subs = _verifyDetail.submissions || [];
    var media = (_verifyDetail.media || []).filter(function (x) { return x.is_evidence; });
    var sources = [];
    subs.forEach(function (s) { if (s.proof_screenshot_url) sources.push(s); });
    media.forEach(function (x) { sources.push(x); });
    if (idx < 0 || idx >= sources.length) return;
    _evidenceIndex = idx;
    _zoomScale = 1; _panX = 0; _panY = 0;
    var img = document.getElementById('evidence-img');
    if (img) {
      img.src = sources[idx].proof_screenshot_url || sources[idx].url;
      img.style.transform = 'scale(1) translate(0px, 0px)';
      img.style.display = '';
      var fb = document.getElementById('evidence-fallback');
      if (fb) fb.style.display = 'none';
    }
    document.querySelectorAll('[id^="ev-tab-"]').forEach(function (el, i) {
      el.className = i === idx
        ? 'px-2.5 py-1 rounded text-xs font-bold transition-colors bg-theme text-dc-bg'
        : 'px-2.5 py-1 rounded text-xs font-bold transition-colors bg-dc-bg border border-dc-border text-dc-text hover:text-white';
    });
  }

  function zoomEvidence(dir) { _zoomScale = Math.max(0.25, Math.min(5, _zoomScale + dir * 0.25)); applyTransform(); }
  function resetZoom() { _zoomScale = 1; _panX = 0; _panY = 0; applyTransform(); }
  function wheelZoom(e) { e.preventDefault(); zoomEvidence(e.deltaY < 0 ? 1 : -1); }
  function startPan(e) { _isPanning = true; _panStartX = e.clientX - _panX; _panStartY = e.clientY - _panY; }
  function doPan(e) { if (!_isPanning) return; _panX = e.clientX - _panStartX; _panY = e.clientY - _panStartY; applyTransform(); }
  function endPan() { _isPanning = false; }

  // Touch support for evidence pan/zoom
  var _lastTouchDist = 0;
  function startTouch(e) {
    if (e.touches.length === 1) {
      _isPanning = true;
      _panStartX = e.touches[0].clientX - _panX;
      _panStartY = e.touches[0].clientY - _panY;
    } else if (e.touches.length === 2) {
      _lastTouchDist = Math.hypot(
        e.touches[0].clientX - e.touches[1].clientX,
        e.touches[0].clientY - e.touches[1].clientY
      );
    }
  }
  function doTouch(e) {
    e.preventDefault();
    if (e.touches.length === 1 && _isPanning) {
      _panX = e.touches[0].clientX - _panStartX;
      _panY = e.touches[0].clientY - _panStartY;
      applyTransform();
    } else if (e.touches.length === 2) {
      var dist = Math.hypot(
        e.touches[0].clientX - e.touches[1].clientX,
        e.touches[0].clientY - e.touches[1].clientY
      );
      if (_lastTouchDist > 0) {
        var delta = (dist - _lastTouchDist) / 100;
        _zoomScale = Math.max(0.25, Math.min(5, _zoomScale + delta));
        applyTransform();
      }
      _lastTouchDist = dist;
    }
  }

  function applyTransform() {
    var img = document.getElementById('evidence-img');
    if (img) img.style.transform = 'scale(' + _zoomScale + ') translate(' + (_panX / _zoomScale) + 'px, ' + (_panY / _zoomScale) + 'px)';
    var lvl = document.getElementById('verify-zoom-level');
    if (lvl) lvl.textContent = Math.round(_zoomScale * 100) + '%';
  }

  async function verifyAction(id, action) {
    var p1 = parseInt(document.getElementById('verify-p1')?.value) || 0;
    var p2 = parseInt(document.getElementById('verify-p2')?.value) || 0;
    var notes = document.getElementById('verify-notes')?.value || '';
    if (action === 'note' && !notes.trim()) { toast('Please enter a note', 'error'); return; }
    var body = { action: action, participant1_score: p1, participant2_score: p2, notes: notes };
    if (action === 'dispute') body.reason_code = 'score_mismatch';
    try {
      var res = await API.post('matches/' + id + '/verify/', body);
      var labels = { confirmed: 'Match confirmed & finalized', disputed: 'Dispute opened', noted: 'Admin note added' };
      toast(labels[res.status] || 'Action completed', res.status === 'disputed' ? 'warning' : 'success');
      closeOverlay('verify-overlay');
      refresh();
    } catch (e) { toast(e.message || 'Verification failed', 'error'); }
  }

  /* ============================================================
     OVERLAY HELPERS
  ============================================================ */
  function showFullOverlay(id, innerHtml) {
    var existing = document.getElementById(id);
    if (existing) existing.remove();
    var modal = document.createElement('div');
    modal.id = id;
    modal.className = 'fixed inset-0 z-[110] flex items-center justify-center p-4';
    modal.innerHTML = '<div class="absolute inset-0 bg-black/80 backdrop-blur-md" data-click="TOC.matches.closeOverlay" data-click-args="[&quot;' + id + '&quot;]"></div>' +
      '<div class="bg-dc-surface border border-dc-borderLight shadow-[0_20px_60px_rgba(0,0,0,0.8)] rounded-2xl w-full max-w-7xl relative z-10 overflow-hidden" style="height:90vh">' +
      '<div class="h-1 w-full bg-theme"></div>' + innerHtml + '</div>';
    document.body.appendChild(modal);
    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  function showOverlay(id, innerHtml) {
    var existing = document.getElementById(id);
    if (existing) existing.remove();
    var modal = document.createElement('div');
    modal.id = id;
    modal.className = 'fixed inset-0 z-[110] flex items-center justify-center';
    modal.innerHTML = '<div class="absolute inset-0 bg-black/80 backdrop-blur-md" data-click="TOC.matches.closeOverlay" data-click-args="[&quot;' + id + '&quot;]"></div>' +
      '<div class="bg-dc-surface border border-dc-borderLight shadow-[0_20px_60px_rgba(0,0,0,0.8)] rounded-xl w-full max-w-md relative z-10 overflow-hidden">' +
      '<div class="h-1 w-full bg-theme"></div>' + innerHtml + '</div>';
    document.body.appendChild(modal);
    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  function closeOverlay(id) { var el = document.getElementById(id); if (el) el.remove(); }

  /* ============================================================
     MAP VETO
  ============================================================ */
  var _vetoSession    = null;
  var _vetoMapPool    = [];
  var _vetoGameConfig = null;

  async function loadVetoTab() {
    if (!selectedMatchId) return;
    var badge = $('#veto-status-badge');
    if (badge) badge.textContent = 'Loading\u2026';
    try {
      var results = await Promise.all([
        API('settings/veto/' + selectedMatchId + '/').catch(function () { return null; }),
        API('settings/map-pool/').catch(function () { return []; }),
        API('settings/game-config/').catch(function () { return {}; }),
      ]);
      var sessionData = results[0]; var mapPool = results[1]; var gameConfig = results[2];
      _vetoSession    = (sessionData && sessionData.id) ? sessionData : null;
      _vetoMapPool    = Array.isArray(mapPool) ? mapPool.filter(function (mp) { return mp.is_active; }) : [];
      _vetoGameConfig = gameConfig || {};
      _renderVetoState();
    } catch (e) { toast('Failed to load veto data', 'error'); }
  }

  function _renderVetoState() {
    var enabled = !!(_vetoGameConfig && _vetoGameConfig.enable_veto);
    var notCfg    = $('#veto-not-configured');
    var createBtn = $('#veto-create-btn');
    var resetBtn  = $('#veto-reset-btn');
    var seqOverview  = $('#veto-sequence-overview');
    var activeStep   = $('#veto-active-step');
    var picksSection = $('#veto-picks-section');
    var badge      = $('#veto-status-badge');
    var stepLabel  = $('#veto-step-label');

    if (!enabled) {
      if (notCfg)    notCfg.classList.remove('hidden');
      if (createBtn) createBtn.classList.add('hidden');
      if (resetBtn)  resetBtn.classList.add('hidden');
      if (seqOverview)  seqOverview.classList.add('hidden');
      if (activeStep)   activeStep.classList.add('hidden');
      if (picksSection) picksSection.classList.add('hidden');
      if (badge) { badge.textContent = 'Disabled'; badge.className = 'text-xs font-bold px-3 py-1 rounded-full uppercase tracking-widest bg-dc-surface border border-dc-border text-dc-text'; }
      return;
    }
    if (notCfg) notCfg.classList.add('hidden');

    var vs = _vetoSession;
    if (!vs) {
      if (badge) { badge.textContent = 'No Session'; badge.className = 'text-xs font-bold px-3 py-1 rounded-full uppercase tracking-widest bg-dc-surface border border-dc-border text-dc-text'; }
      if (stepLabel)  stepLabel.classList.add('hidden');
      if (createBtn)  createBtn.classList.remove('hidden');
      if (resetBtn)   resetBtn.classList.add('hidden');
      if (seqOverview)  seqOverview.classList.add('hidden');
      if (activeStep)   activeStep.classList.add('hidden');
      if (picksSection) picksSection.classList.add('hidden');
      return;
    }

    if (createBtn) createBtn.classList.add('hidden');
    if (resetBtn)  resetBtn.classList.remove('hidden');

    var statusColors = {
      pending:     'bg-dc-warning/20 text-dc-warning border-dc-warning/30',
      in_progress: 'bg-theme/20 text-theme border-theme/30',
      completed:   'bg-dc-success/20 text-dc-success border-dc-success/30',
      cancelled:   'bg-dc-danger/20 text-dc-danger border-dc-border',
    };
    var sc = statusColors[vs.status] || 'bg-dc-surface border-dc-border text-dc-text';
    if (badge) { badge.textContent = vs.status.replace('_', ' '); badge.className = 'text-xs font-bold px-3 py-1 rounded-full uppercase tracking-widest border ' + sc; }

    // Sequence overview pills
    var seq = vs.sequence || [];
    if (seqOverview && seq.length) {
      seqOverview.classList.remove('hidden');
      var stepsContainer = $('#veto-sequence-steps');
      if (stepsContainer) {
        stepsContainer.innerHTML = seq.map(function (s, i) {
          var completed = i < vs.current_step;
          var active    = i === vs.current_step && vs.status !== 'completed';
          var actionClass = s.action === 'ban' ? 'bg-dc-danger/20 text-dc-danger border-dc-danger/30'
            : s.action === 'pick' ? 'bg-dc-success/20 text-dc-success border-dc-success/30'
            : 'bg-dc-warning/20 text-dc-warning border-dc-warning/30';
          var completedPick = (vs.picks || []).find(function (p) { return p.step === i; });
          var label    = completedPick ? _vetoEsc(completedPick.map || '?') : _vetoEsc(s.action);
          var ringClass = active ? ' ring-2 ring-theme ring-offset-1 ring-offset-dc-bg' : '';
          var opClass   = (completed || active) ? '' : ' opacity-40';
          return '<span class="text-[11px] font-bold px-2 py-1 rounded-lg border ' + actionClass + ringClass + opClass + '" title="Step ' + (i + 1) + ': ' + _vetoEsc(s.action) + ' (' + _vetoEsc(s.team || '') + ')">' + label + '</span>';
        }).join('');
      }
    } else if (seqOverview) {
      seqOverview.classList.add('hidden');
    }

    // Active step panel (pending or in_progress)
    if (vs.status === 'in_progress' || vs.status === 'pending') {
      var currentStepDef = seq[vs.current_step];
      if (currentStepDef && activeStep) {
        activeStep.classList.remove('hidden');
        var m = allMatches.find(function (x) { return x.id === selectedMatchId; });
        var teamName    = _resolveVetoTeam(currentStepDef.team, m);
        var actionLabel = $('#veto-action-label');
        var teamLabel   = $('#veto-team-label');
        var stepCounter = $('#veto-step-counter');
        var mapGrid     = $('#veto-map-grid');
        if (actionLabel) actionLabel.textContent = currentStepDef.action === 'ban' ? 'Ban' : currentStepDef.action === 'pick' ? 'Pick' : 'Decider';
        if (teamLabel)   teamLabel.textContent = teamName + '\u2019s turn';
        if (stepCounter) stepCounter.textContent = 'Step ' + (vs.current_step + 1) + ' / ' + seq.length;
        // Map grid — exclude already used maps
        var usedMaps = (vs.picks || []).map(function (p) { return (p.map || '').toLowerCase(); });
        var available = _vetoMapPool.filter(function (mp) { return !usedMaps.includes((mp.map_name || '').toLowerCase()); });
        if (!available.length) available = _vetoMapPool;
        if (mapGrid) {
          mapGrid.innerHTML = available.map(function (mp) {
            return '<button data-click="TOC.matches.doVetoAction" data-click-pass="dataset.map" data-map="' + _vetoEsc(mp.map_name) + '" '
              + 'class="px-3 py-2 rounded-lg border border-dc-border bg-dc-surface text-xs font-bold text-dc-textBright hover:border-theme/60 hover:bg-theme/10 hover:text-white transition-colors truncate text-left">'
              + _vetoEsc(mp.map_name) + '</button>';
          }).join('');
        }
      } else if (activeStep) { activeStep.classList.add('hidden'); }
      if (stepLabel) stepLabel.classList.add('hidden');
    } else {
      if (activeStep) activeStep.classList.add('hidden');
      if (stepLabel) { stepLabel.classList.remove('hidden'); stepLabel.textContent = vs.status === 'completed' ? 'All steps complete' : ''; }
    }

    // Picks list
    var picks = vs.picks || [];
    if (picksSection && picks.length) {
      picksSection.classList.remove('hidden');
      var picksList = $('#veto-picks-list');
      if (picksList) {
        picksList.innerHTML = picks.map(function (p) {
          var ac = p.action === 'ban' ? 'text-dc-danger bg-dc-danger/10' : p.action === 'pick' ? 'text-dc-success bg-dc-success/10' : 'text-dc-warning bg-dc-warning/10';
          return '<div class="flex items-center gap-2 px-3 py-2 rounded-lg bg-dc-surface/50 border border-dc-border">'
            + '<span class="text-[10px] font-bold uppercase px-2 py-0.5 rounded ' + ac + '">' + _vetoEsc(p.action || '?') + '</span>'
            + '<span class="flex-1 text-xs font-bold text-white truncate">' + _vetoEsc(p.map || '\u2014') + '</span>'
            + '<span class="text-[10px] font-mono text-dc-text">' + _vetoEsc(p.team || '') + '</span>'
            + '</div>';
        }).join('');
      }
    } else if (picksSection) { picksSection.classList.add('hidden'); }
  }

  function _resolveVetoTeam(teamKey, match) {
    if (!match) return teamKey || 'TBD';
    if (teamKey === 'higher_seed' || teamKey === 'team_a') return match.participant1_name || 'Team A';
    if (teamKey === 'lower_seed'  || teamKey === 'team_b') return match.participant2_name || 'Team B';
    return teamKey || 'TBD';
  }

  function _vetoEsc(str) {
    return String(str || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  async function createVetoSession() {
    if (!selectedMatchId) return;
    var seq = (_vetoGameConfig && _vetoGameConfig.veto_sequence) ? _vetoGameConfig.veto_sequence : [];
    if (!seq.length) { toast('No veto sequence defined. Configure it in Settings \u203a Game Config.', 'error'); return; }
    var vetoType = (_vetoGameConfig && _vetoGameConfig.veto_type) || 'standard';
    try {
      await API('settings/veto/' + selectedMatchId + '/', { method: 'POST', body: JSON.stringify({ veto_type: vetoType, sequence: seq }), headers: { 'Content-Type': 'application/json' } });
      var sessionData = await API('settings/veto/' + selectedMatchId + '/').catch(function () { return null; });
      _vetoSession = (sessionData && sessionData.id) ? sessionData : null;
      _renderVetoState();
      toast('Veto session started', 'success');
    } catch (e) { toast(e.message || 'Failed to create session', 'error'); }
  }

  async function resetVetoSession() {
    if (!selectedMatchId) return;
    var seq = (_vetoGameConfig && _vetoGameConfig.veto_sequence) ? _vetoGameConfig.veto_sequence : [];
    var vetoType = (_vetoGameConfig && _vetoGameConfig.veto_type) || 'standard';
    try {
      await API('settings/veto/' + selectedMatchId + '/', { method: 'POST', body: JSON.stringify({ veto_type: vetoType, sequence: seq }), headers: { 'Content-Type': 'application/json' } });
      var sessionData = await API('settings/veto/' + selectedMatchId + '/').catch(function () { return null; });
      _vetoSession = (sessionData && sessionData.id) ? sessionData : null;
      _renderVetoState();
      toast('Veto session reset', 'success');
    } catch (e) { toast(e.message || 'Failed to reset', 'error'); }
  }

  async function doVetoAction(mapName) {
    if (!selectedMatchId || !_vetoSession) return;
    var vs  = _vetoSession;
    var seq = vs.sequence || [];
    var step = seq[vs.current_step];
    if (!step) return;
    try {
      var result = await API('settings/veto/' + selectedMatchId + '/advance/', {
        method: 'POST',
        body: JSON.stringify({ action: step.action, team: step.team, map: mapName }),
        headers: { 'Content-Type': 'application/json' },
      });
      _vetoSession = Object.assign({}, vs, { current_step: result.current_step, status: result.status, picks: result.picks });
      _renderVetoState();
      if (result.status === 'completed') toast('Veto complete!', 'success');
    } catch (e) { toast(e.message || 'Failed to advance veto', 'error'); }
  }

  /* ============================================================
     KEYBOARD NAVIGATION
  ============================================================ */
  function handleKeyboard(e) {
    var matchesTab = $('#view-matches');
    if (!matchesTab || matchesTab.classList.contains('hidden-view')) return;

    // Don't intercept when inside inputs/textareas/selects
    var tag = (e.target?.tagName || '').toLowerCase();
    if (tag === 'input' || tag === 'textarea' || tag === 'select') return;

    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      var idx = -1;
      for (var i = 0; i < filteredMatches.length; i++) {
        if (filteredMatches[i].id === selectedMatchId) { idx = i; break; }
      }
      var next;
      if (e.key === 'ArrowDown') {
        next = idx < filteredMatches.length - 1 ? idx + 1 : 0;
      } else {
        next = idx > 0 ? idx - 1 : filteredMatches.length - 1;
      }
      if (filteredMatches[next]) {
        selectMatch(filteredMatches[next].id);
        // Scroll virtual-scroll container to ensure card is visible
        var vsIdx = _vsItems.findIndex(function(m) { return m.id === filteredMatches[next].id; });
        if (vsIdx >= 0) {
          var list = $('#match-list');
          if (list) list.scrollTop = Math.max(0, vsIdx * CARD_H - list.clientHeight / 2);
        }
      }
    }

    // Enter/Space to select focused match card
    if ((e.key === 'Enter' || e.key === ' ') && e.target?.classList?.contains('match-card')) {
      e.preventDefault();
      var mid = parseInt(e.target.dataset.matchId);
      if (mid) selectMatch(mid);
    }

    // Escape to clear detail or close modals
    if (e.key === 'Escape') {
      var disputeModal = $('#dispute-modal');
      var lobbyModal = $('#lobby-editor-modal');
      if (disputeModal && !disputeModal.classList.contains('hidden')) { closeDisputeModal(); return; }
      if (lobbyModal && !lobbyModal.classList.contains('hidden')) { closeLobbyEditor(); return; }
      var verify = document.getElementById('verify-overlay');
      if (verify) { closeOverlay('verify-overlay'); return; }
      clearDetail();
    }

    // Tab switching: 1=Score, 2=Evidence, 3=Audit, 4=Veto
    if (e.key === '1' && selectedMatchId) { switchDetailTab('score'); }
    if (e.key === '2' && selectedMatchId) { switchDetailTab('evidence'); }
    if (e.key === '3' && selectedMatchId) { switchDetailTab('audit'); }
    if (e.key === '4' && selectedMatchId) { switchDetailTab('veto'); }

    // Quick actions (with no modifier)
    if (e.key === 's' || e.key === 'S') { if (selectedMatchId) { switchDetailTab('score'); $('#score-input-a')?.focus(); } }
    if (e.key === 'd' || e.key === 'D') { if (selectedMatchId) openDispute(); }
    if (e.key === 'n' || e.key === 'N') { if (selectedMatchId) { switchDetailTab('score'); $('#score-note')?.focus(); } }
    if (e.key === 'v' || e.key === 'V') { if (selectedMatchId) openVerifyScreen(); }
    if (e.key === 'l' || e.key === 'L') { if (selectedMatchId) openLobbyEditor(); }
  }

  /* ============================================================
     INIT
  ============================================================ */
  function init() {
    if (!matchesPagination.page_size) {
      matchesPagination.page_size = DEFAULT_PAGE_SIZE;
    }
    // Default to knockout tab for group_playoff tournaments in knockout stage
    var cfg = window.TOC_CONFIG || {};
    var fmt = (cfg.tournamentFormat || '').toLowerCase();
    var stage = (cfg.currentStage || '').toLowerCase();
    if (fmt === 'group_playoff' && stage === 'knockout_stage' && !activeStageFilter) {
      activeStageFilter = 'knockout';
    }
    refresh({ keepPage: true });
    switchDetailTab('score');
    if (typeof lucide !== 'undefined') lucide.createIcons();
    if (!_matchesAutoRefreshTimer) {
      _matchesAutoRefreshTimer = setInterval(() => {
        if (!isMatchesTabActive()) return;
        refresh({ silent: true, keepPage: true });
      }, MATCHES_AUTO_REFRESH_MS);
    }
  }

  document.addEventListener('keydown', handleKeyboard);

  window.TOC = window.TOC || {};
  window.TOC.matches = {
    init: init, refresh: refresh, debouncedRefresh: debouncedRefresh,
    nextPage: nextPage, prevPage: prevPage,
    selectMatch: selectMatch, clearDetail: clearDetail, filterGroup: filterGroup, filterStage: filterStage,
    generateMatchesFromEmptyState: generateMatchesFromEmptyState,
    switchDetailTab: switchDetailTab,
    markLive: markLive, pause: pause, resume: resume, forceComplete: forceComplete,
    submitScore: submitScore, openOfficialResult: openOfficialResult, stepScore: stepScore, setEnding: setEnding, setPotm: setPotm, unlockResult: unlockResult,
    openDispute: openDispute, closeDisputeModal: closeDisputeModal, confirmDispute: confirmDispute,
    resetMatch: resetMatch,
    openLobbyEditor: openLobbyEditor, closeLobbyEditor: closeLobbyEditor, saveLobbyInfo: saveLobbyInfo,
    copyLobbyCode: copyLobbyCode,
    openScoreDrawer: openScoreDrawer, openDetailDrawer: openDetailDrawer,
    openRescheduleModal: openRescheduleModal, confirmReschedule: confirmReschedule,
    openForfeit: openForfeit, confirmForfeit: confirmForfeit,
    openVerifyScreen: openVerifyScreen, verifyAction: verifyAction,
    switchEvidence: switchEvidence, zoomEvidence: zoomEvidence, resetZoom: resetZoom, wheelZoom: wheelZoom,
    startPan: startPan, doPan: doPan, endPan: endPan,
    startTouch: startTouch, doTouch: doTouch,
    closeOverlay: closeOverlay,
    // Series (BO3/BO5)
    setBestOf: setBestOf,
    openAddGameScore: openAddGameScore, closeGameScoreModal: closeGameScoreModal, confirmAddGameScore: confirmAddGameScore,
    // Map Veto
    createVetoSession: createVetoSession, resetVetoSession: resetVetoSession, doVetoAction: doVetoAction,
    // AI Score Extractor (Gemini Vision OCR)
    onSportsFilePicked: onSportsFilePicked,
    extractScoreViaAI: extractScoreViaAI,
    applySportsSideDirect: applySportsSideDirect,
    applySportsSideSwapped: applySportsSideSwapped,
    swapSportsSides: swapSportsSides,
    dismissSportsSidePicker: dismissSportsSidePicker,
    // 5v5 Team KDA Grid (MOBA / Tactical Shooter OCR)
    onTeam5v5FilePicked: onTeam5v5FilePicked,
    extractTeam5v5AI: extractTeam5v5AI,
    saveTeam5v5Stats: saveTeam5v5Stats,
    // Evidence Viewer lightbox (RP — TOC Evidence tab finish)
    openEvidenceLightbox: openEvidenceLightbox,
    // P3 — OCR scan action + review actions + scorecard population
    scanEvidence: scanEvidence,
    evidenceAction: evidenceAction,
    populateGridFromOCR: populateGridFromOCR,
    // Polling control (exposed for testing / programmatic triggers)
    startOcrPolling: _startOcrPolling,
    stopOcrPolling: _stopOcrPolling,
  };

  document.addEventListener('toc:tab-changed', function (e) {
    if (e.detail?.tab === 'matches') init();
  });

  document.addEventListener('toc:timeprefs-updated', function () {
    if (!allMatches.length) return;
    applyGroupFilter();
    if (selectedMatchDetail) {
      renderAuditTrail(selectedMatchDetail);
      if (selectedMatchDetail.match) {
        renderDetailHeader(selectedMatchDetail.match);
      }
    }
    setMatchesSyncStatus('ok');
  });

  document.addEventListener('visibilitychange', function () {
    if (!document.hidden && isMatchesTabActive()) {
      const queryKey = currentQueryKey();
      if (!hasFreshCache(queryKey)) refresh({ silent: true, keepPage: true });
    }
  });
})();
