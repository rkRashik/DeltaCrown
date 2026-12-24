/**
 * TOC Brackets Module — Sprint 29 Rebuild
 * Context-aware sub-navigation: Group Stage · Playoff Bracket · Schedule · Qualifier Pipelines
 * State-aware button management, re-generation guards, reset groups, schedule view.
 */
;(function () {
  'use strict';

  const API = window.TOC?.api;
  const slug = window.TOC?.slug;
  if (!API || !slug) return;

  const stateColors = {
    scheduled:      'border-dc-border text-dc-text',
    live:           'border-dc-success text-dc-success',
    completed:      'border-dc-info text-dc-info',
    pending_result: 'border-dc-warning text-dc-warning',
    disputed:       'border-dc-danger text-dc-danger',
    forfeit:        'border-dc-text text-dc-text',
    cancelled:      'border-dc-danger/50 text-dc-danger/50',
  };

  function toast(msg, type) { if (window.TOC?.toast) window.TOC.toast(msg, type); }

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

  /** Parse error body from API — returns human-readable message */
  function parseError(e) {
    // HTTP status-specific friendly messages
    if (e && e.status) {
      if (e.status === 403) return 'You do not have permission to perform this action.';
      if (e.status === 404) return 'The requested resource was not found. It may have been deleted.';
      if (e.status === 409) return 'This action conflicts with the current state. Please refresh and try again.';
      if (e.status === 429) return 'Too many requests — please wait a moment and try again.';
      if (e.status >= 500) return 'Server error — our team has been notified. Please try again later.';
    }
    var payload = (e && e.payload && typeof e.payload === 'object')
      ? e.payload
      : ((e && e.body && typeof e.body === 'object') ? e.body : null);
    if (payload && payload.error) return payload.error;
    if (payload && payload.detail) return payload.detail;
    var blocked = payload && payload.details && Array.isArray(payload.details.blocked_groups)
      ? payload.details.blocked_groups
      : [];
    if (blocked.length && blocked[0] && blocked[0].reason) return blocked[0].reason;
    // Non-field validation errors from DRF
    if (payload && payload.non_field_errors && payload.non_field_errors.length) {
      return payload.non_field_errors.join('. ');
    }
    if (e && e.message) return e.message;
    return 'Something went wrong. Please try again.';
  }

  function getGroupMatchStats(data) {
    var groups = (data && data.groups) ? data.groups : [];
    var total = 0;
    var completed = 0;
    groups.forEach(function(g) {
      total += parseInt(g && g.matches_total != null ? g.matches_total : 0, 10) || 0;
      completed += parseInt(g && g.matches_completed != null ? g.matches_completed : 0, 10) || 0;
    });
    return {
      total: total,
      completed: completed,
      allCompleted: total > 0 && completed >= total,
    };
  }

  function areGroupsDrawn(data) {
    var stageState = (data && data.stage && data.stage.state) ? String(data.stage.state).toLowerCase() : '';
    if (stageState === 'active' || stageState === 'completed') return true;
    var groups = (data && data.groups) ? data.groups : [];
    return groups.some(function (g) {
      var standings = g && g.standings ? g.standings : [];
      return standings.length > 0 || !!(g && (g.is_drawn || g.is_finalized));
    });
  }

  /* --- State ------------------------------------------------ */
  let bracketData  = null;
  let groupsData   = null;
  let pipelinesData = [];
  let scheduleData = null;
  let activeSubTab = null;
  let _bracketsInflight = null;
  let _bracketsRequestId = 0;
  let _bracketsLastFetchedAt = 0;
  let _scheduleInflight = null;
  let _scheduleRequestId = 0;
  let _scheduleLastFetchedAt = 0;

  const BRACKETS_CACHE_TTL_MS = 20000;
  const BRACKETS_SCHEDULE_CACHE_TTL_MS = 20000;

  function hasFreshBracketsCache() {
    return !!bracketData && (Date.now() - _bracketsLastFetchedAt) < BRACKETS_CACHE_TTL_MS;
  }

  function hasFreshScheduleCache() {
    return !!scheduleData && (Date.now() - _scheduleLastFetchedAt) < BRACKETS_SCHEDULE_CACHE_TTL_MS;
  }

  function getBracketsScheduleContainer() {
    return document.querySelector('#brackets-schedule-content');
  }

  /* ================================================================
   *  SUB-NAVIGATION
   * ================================================================ */
  function switchSubTab(tab) {
    activeSubTab = tab;
    document.querySelectorAll('.brackets-pill').forEach(function(btn) {
      var t = btn.dataset.subtab;
      if (t === tab) {
        btn.classList.remove('border-dc-border', 'text-dc-text');
        btn.classList.add('bg-theme/15', 'border-theme/40', 'text-white');
      } else {
        btn.classList.remove('bg-theme/15', 'border-theme/40', 'text-white');
        btn.classList.add('border-dc-border', 'text-dc-text');
      }
    });
    document.querySelectorAll('.brackets-subview').forEach(function(v) { v.classList.add('hidden'); });
    var target = document.querySelector('#sub-' + tab);
    if (target) target.classList.remove('hidden');

    // Lazy-load schedule on first switch, then reuse short-lived cache.
    if (tab === 'schedule') refreshSchedule({ useCache: true });
    if (tab === 'swiss') refreshSwiss();
  }

  function initSubNav() {
    var fmt = window.TOC_CONFIG?.tournamentFormat || '';
    var nav = document.querySelector('#brackets-subnav');
    if (!nav) return;

    // Pills are now rendered conditionally by the Django template (toc/base.html
    // ~line 1228) based on tournament_format, so we no longer need to hide them
    // here. We only need to pick the correct default sub-tab to open.
    //
    // Default sub-tab per format:
    //   round_robin   → 'groups'   (League Table sub-view)
    //   swiss         → 'swiss'
    //   group_playoff → 'groups' or 'bracket' (depending on stage)
    //   single/double → 'bracket'
    //   battle_royale → 'groups'   (placeholder until BR sub-views land)
    var stage = (window.TOC_CONFIG || {}).currentStage || '';
    var defaultTab;
    if (fmt === 'swiss') {
      defaultTab = 'swiss';
    } else if (fmt === 'round_robin') {
      defaultTab = 'groups';
    } else if (fmt === 'battle_royale') {
      defaultTab = 'groups';   // BR sub-views are stubs in Phase 6
    } else if (fmt === 'group_playoff' && stage === 'knockout_stage') {
      defaultTab = 'bracket';
    } else if (fmt === 'group_playoff') {
      defaultTab = 'groups';
    } else {
      // single_elimination, double_elimination, fallback
      defaultTab = 'bracket';
    }
    switchSubTab(defaultTab);
  }

  /* ================================================================
   *  DATA FETCH
   * ================================================================ */
  async function refresh(options) {
    var opts = options || {};
    var force = opts.force === true;
    var useCache = opts.useCache === true;

    if (!force && useCache && hasFreshBracketsCache()) {
      renderGroupsView(groupsData);
      renderBracketView(bracketData, groupsData);
      renderPipelinesView(pipelinesData || []);
      updateBracketButtons();
      updateGroupButtons();
      return {
        bracketData: bracketData,
        groupsData: groupsData,
      };
    }

    if (_bracketsInflight && !force) return _bracketsInflight;

    var requestId = ++_bracketsRequestId;
    _bracketsInflight = (async function() {
      try {
        var fmt = window.TOC_CONFIG?.tournamentFormat || '';
        var isSwiss = fmt === 'swiss';
        var results = await Promise.all([
          API.get('brackets/').catch(function() { return null; }),
          isSwiss ? Promise.resolve(null) : API.get('groups/').catch(function() { return null; }),
          API.get('pipelines/').catch(function() { return []; }),
        ]);
        if (requestId !== _bracketsRequestId) {
          return {
            bracketData: bracketData,
            groupsData: groupsData,
          };
        }

        bracketData = results[0];
        groupsData  = results[1];
        pipelinesData = results[2] || [];
        _bracketsLastFetchedAt = Date.now();

        renderGroupsView(groupsData);
        renderBracketView(bracketData, groupsData);
        renderPipelinesView(pipelinesData);
        updateBracketButtons();
        updateGroupButtons();
        if (isSwiss) refreshSwiss();

        return {
          bracketData: bracketData,
          groupsData: groupsData,
        };
      } catch (e) {
        console.error('[brackets] fetch error', e);
        throw e;
      } finally {
        if (requestId === _bracketsRequestId) {
          _bracketsInflight = null;
        }
      }
    })();

    return _bracketsInflight;
  }

  /* ================================================================
   *  TYPED CONFIRMATION MODAL — Professional Reset Safety
   * ================================================================ */
  function showTypedConfirmation(title, message, requiredWord) {
    return new Promise(function(resolve) {
      // Remove any existing confirmation overlay
      var existing = document.getElementById('toc-typed-confirm-overlay');
      if (existing) existing.remove();

      var overlay = document.createElement('div');
      overlay.id = 'toc-typed-confirm-overlay';
      overlay.className = 'fixed inset-0 z-[9999] flex items-center justify-center bg-black/70 backdrop-blur-sm';
      overlay.innerHTML = ''
        + '<div class="bg-dc-panel border border-dc-border rounded-2xl shadow-2xl max-w-md w-full mx-4 overflow-hidden">'
        + '  <div class="px-6 pt-6 pb-4">'
        + '    <div class="flex items-center gap-3 mb-4">'
        + '      <div class="w-10 h-10 rounded-xl bg-red-500/10 border border-red-500/20 flex items-center justify-center">'
        + '        <i data-lucide="alert-triangle" class="w-5 h-5 text-red-400"></i>'
        + '      </div>'
        + '      <h3 class="text-lg font-bold text-white">' + title + '</h3>'
        + '    </div>'
        + '    <p class="text-sm text-dc-text mb-5">' + message + '</p>'
        + '    <div class="bg-red-500/5 border border-red-500/20 rounded-lg px-4 py-3 mb-4">'
        + '      <p class="text-xs text-red-400 mb-2">Type <strong class="text-white font-mono">' + requiredWord + '</strong> to confirm:</p>'
        + '      <input type="text" id="toc-confirm-input" autocomplete="off" spellcheck="false"'
        + '             class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2 text-sm text-white font-mono'
        + '             focus:outline-none focus:border-red-500/50 placeholder-zinc-600"'
        + '             placeholder="Type ' + requiredWord + ' here...">'
        + '    </div>'
        + '  </div>'
        + '  <div class="px-6 py-4 border-t border-dc-border/50 flex items-center justify-end gap-3">'
        + '    <button id="toc-confirm-cancel" class="px-4 py-2 text-xs font-bold text-dc-text hover:text-white transition-colors rounded-lg border border-dc-border hover:border-dc-border/80">Cancel</button>'
        + '    <button id="toc-confirm-ok" disabled class="px-4 py-2 text-xs font-bold text-white bg-red-600/80 rounded-lg opacity-30 cursor-not-allowed transition-all">Confirm Reset</button>'
        + '  </div>'
        + '</div>';

      document.body.appendChild(overlay);
      if (typeof lucide !== 'undefined') lucide.createIcons();

      var input = document.getElementById('toc-confirm-input');
      var okBtn = document.getElementById('toc-confirm-ok');
      var cancelBtn = document.getElementById('toc-confirm-cancel');

      function cleanup(result) {
        overlay.remove();
        resolve(result);
      }

      input.addEventListener('input', function() {
        var match = input.value.trim() === requiredWord;
        okBtn.disabled = !match;
        if (match) {
          okBtn.classList.remove('opacity-30', 'cursor-not-allowed');
          okBtn.classList.add('hover:bg-red-600');
        } else {
          okBtn.classList.add('opacity-30', 'cursor-not-allowed');
          okBtn.classList.remove('hover:bg-red-600');
        }
      });

      input.addEventListener('keydown', function(e) {
        if (e.key === 'Enter' && !okBtn.disabled) cleanup(true);
        if (e.key === 'Escape') cleanup(false);
      });

      okBtn.addEventListener('click', function() { cleanup(true); });
      cancelBtn.addEventListener('click', function() { cleanup(false); });
      overlay.addEventListener('click', function(e) {
        if (e.target === overlay) cleanup(false);
      });

      setTimeout(function() { input.focus(); }, 100);
    });
  }

  /* ================================================================
   *  BUTTON STATE MANAGEMENT — Sprint 29 (HIDE instead of disable)
   * ================================================================ */
  function updateBracketButtons() {
    var genBtn  = document.querySelector('#btn-bracket-generate');
    var rstBtn  = document.querySelector('#btn-bracket-reset');
    var pubBtn  = document.querySelector('#btn-bracket-publish');

    var fmt = (window.TOC_CONFIG || {}).tournamentFormat || '';

    // RR + BR: existence is signalled via bracketData.is_round_robin flag
    // (set by get_bracket() when a GroupStage exists) rather than bracketData.bracket.
    var nonBracketFmt = (fmt === 'round_robin' || fmt === 'battle_royale');
    var exists;
    if (nonBracketFmt) {
      exists = !!(bracketData && bracketData.is_round_robin && bracketData.exists);
    } else {
      exists = !!(bracketData && bracketData.exists && bracketData.bracket);
    }
    var published = !!(exists && !nonBracketFmt && bracketData.bracket && bracketData.bracket.is_finalized);

    if (genBtn) {
      if (exists || fmt === 'group_playoff') {
        genBtn.classList.add('hidden');
      } else {
        genBtn.classList.remove('hidden');
        genBtn.disabled = false;
        // Format-aware label for the generate button
        if (fmt === 'round_robin') {
          genBtn.innerHTML = genBtn.innerHTML.replace('Generate Bracket', 'Generate Fixtures');
        } else if (fmt === 'swiss') {
          genBtn.innerHTML = genBtn.innerHTML.replace('Generate Bracket', 'Generate Round 1');
        } else if (fmt === 'battle_royale') {
          genBtn.innerHTML = genBtn.innerHTML.replace('Generate Bracket', 'Generate Lobbies');
        }
      }
    }
    if (rstBtn) {
      if (!exists) {
        rstBtn.classList.add('hidden');
      } else {
        rstBtn.classList.remove('hidden');
        rstBtn.disabled = false;
      }
    }
    if (pubBtn) {
      // Publish is only meaningful for tree brackets; hide for non-bracket formats
      if (!exists || published || nonBracketFmt || fmt === 'swiss') {
        pubBtn.classList.add('hidden');
      } else {
        pubBtn.classList.remove('hidden');
        pubBtn.disabled = false;
      }
    }
  }

  function updateGroupButtons() {
    var drawBtn      = document.querySelector('#btn-group-draw');
    var resetBtn     = document.querySelector('#btn-group-reset');
    var genMatchesBtn = document.querySelector('#btn-group-generate-matches');
    var isDrawn      = areGroupsDrawn(groupsData);
    var matchStats   = getGroupMatchStats(groupsData);
    var hasMatches   = matchStats.total > 0;
    var fmt          = (window.TOC_CONFIG || {}).tournamentFormat || '';
    var isRR         = fmt === 'round_robin';
    var isBR         = fmt === 'battle_royale';
    var isAtomic     = isRR || isBR;  // formats with no manual draw step

    if (drawBtn) {
      // RR + BR: no manual draw step — fixtures/lobbies are generated atomically.
      if (isAtomic || isDrawn) {
        drawBtn.classList.add('hidden');
      } else {
        drawBtn.classList.remove('hidden');
        drawBtn.disabled = false;
      }
    }
    if (resetBtn) {
      // Show Reset only when groups are drawn (RR: when fixtures exist)
      if (!isDrawn) {
        resetBtn.classList.add('hidden');
      } else {
        resetBtn.classList.remove('hidden');
      }
    }
    if (genMatchesBtn) {
      // RR + BR: button is always visible (no draw step prerequisite). Label
      // stays format-aware ("Generate Fixtures" / "Generate Lobbies") and is
      // never overwritten with "Generate Matches" wording.
      if (isRR) {
        genMatchesBtn.classList.remove('hidden');
        genMatchesBtn.disabled = false;
        if (hasMatches) {
          genMatchesBtn.innerHTML = '<i data-lucide="refresh-cw" class="w-3 h-3 inline mr-1"></i>Re-Generate Fixtures';
          genMatchesBtn.title = 'Replace existing fixtures with a fresh pairwise schedule.';
        } else {
          genMatchesBtn.innerHTML = '<i data-lucide="zap" class="w-3 h-3 inline mr-1"></i>Generate Fixtures';
          genMatchesBtn.title = 'Generate all pairwise fixtures and activate the League Table.';
        }
      } else if (isBR) {
        genMatchesBtn.classList.remove('hidden');
        genMatchesBtn.disabled = false;
        if (hasMatches) {
          genMatchesBtn.innerHTML = '<i data-lucide="refresh-cw" class="w-3 h-3 inline mr-1"></i>Re-Generate Lobbies';
          genMatchesBtn.title = 'Replace existing lobby sessions with a fresh set.';
        } else {
          genMatchesBtn.innerHTML = '<i data-lucide="crosshair" class="w-3 h-3 inline mr-1"></i>Generate Lobbies';
          genMatchesBtn.title = 'Create N lobby sessions and activate the leaderboard.';
        }
      } else if (isDrawn) {
        // Group + Playoff: button shown after group draw is complete.
        genMatchesBtn.classList.remove('hidden');
        genMatchesBtn.disabled = false;
        if (hasMatches) {
          genMatchesBtn.innerHTML = '<i data-lucide="refresh-cw" class="w-3 h-3 inline mr-1"></i>Re-Generate Matches';
          genMatchesBtn.title = 'Replace existing group-stage matches with a fresh round-robin schedule.';
        } else {
          genMatchesBtn.innerHTML = '<i data-lucide="swords" class="w-3 h-3 inline mr-1"></i>Generate Matches';
          genMatchesBtn.title = 'Create round-robin group-stage matches from the current draw.';
        }
      } else {
        genMatchesBtn.classList.add('hidden');
      }
    }
    iconsRefresh();
  }

  /* ================================================================
   *  GROUP STAGE VIEW
   * ================================================================ */
  function renderStageRoadmapBanner(data) {
    var cfg = window.TOC_CONFIG || {};
    if (cfg.tournamentFormat !== 'group_playoff') return '';
    var groups = (data && data.groups) ? data.groups : [];
    var primaryGroups = groups.filter(function(g) { return g.stage_role !== 'play_in'; });
    var playInGroups = groups.filter(function(g) { return g.stage_role === 'play_in'; });
    var pi = (data && data.play_in_stage) ? data.play_in_stage : {};
    var poCg = !!(data && data.playoff_cross_group);
    var piOn = !poCg && !!pi.enabled;
    var ng = primaryGroups.length || (poCg ? 4 : 6);
    var gs = (primaryGroups[0] && primaryGroups[0].max_participants) ? primaryGroups[0].max_participants : (poCg ? 5 : 3);
    var adv = poCg ? 1 : ((primaryGroups[0] && primaryGroups[0].advancement_count) ? primaryGroups[0].advancement_count : 2);
    var directTotal = ng * adv;
    var piCount = piOn ? ng : 0;
    var piAdv = piOn ? (parseInt(pi.advancement_count, 10) || 4) : 0;
    var koSize = poCg ? 12 : (directTotal + piAdv);
    var s1Played = 0, s1Total = 0, s2Played = 0, s2Total = 0;
    primaryGroups.forEach(function(g) { s1Played += (g.matches_completed || 0); s1Total += (g.matches_total || 0); });
    playInGroups.forEach(function(g) { s2Played += (g.matches_completed || 0); s2Total += (g.matches_total || 0); });
    var s1Exp = ng * (gs * (gs - 1) / 2);
    var s2Exp = piOn && piCount >= 2 ? (piCount * (piCount - 1) / 2) : 0;
    var s3Exp = poCg ? 11 : Math.max(0, koSize - 1);
    var hasBracket = !!(bracketData && bracketData.exists);
    var lockedAfterS1 = playInGroups.length > 0 || hasBracket;

    var s1Status = !primaryGroups.length ? ['Setup', 'border-white/15 text-dc-text']
      : (s1Total > 0 && s1Played >= s1Total) ? ['Complete', 'border-emerald-400/40 text-emerald-300 bg-emerald-500/10']
      : s1Total > 0 ? ['Live ' + s1Played + '/' + s1Total, 'border-sky-400/40 text-sky-300 bg-sky-500/10']
      : [areGroupsDrawn(data) ? 'Drawn' : 'Awaiting draw', 'border-amber-400/40 text-amber-300 bg-amber-500/10'];
    var s2Status = poCg ? [hasBracket ? 'Bracket generated' : 'After group stage', 'border-amber-400/40 text-amber-300 bg-amber-500/10']
      : (!piOn ? ['Off', 'border-white/10 text-dc-text/60']
      : !playInGroups.length ? ['Ready after Stage 1', 'border-amber-400/35 text-amber-300 bg-amber-500/10']
      : (s2Total > 0 && s2Played >= s2Total) ? ['Complete', 'border-emerald-400/40 text-emerald-300 bg-emerald-500/10']
      : ['Live ' + s2Played + '/' + s2Total, 'border-amber-400/45 text-amber-300 bg-amber-500/15']);
    var s3Status = hasBracket ? ['Active', 'border-emerald-400/40 text-emerald-300 bg-emerald-500/10']
      : [poCg ? '8 QF slots' : 'Pending ' + koSize + ' Qualifiers', 'border-white/15 text-dc-text'];

    var gColors = ['#0a84ff', '#30d158', '#ff9f0a', '#bf5af2', '#32ade6', '#ff375f', '#64d2ff', '#ffd60a'];
    var gChips = Array.from({ length: Math.min(ng, 8) }, function(_, idx) {
      var letter = String.fromCharCode(65 + idx);
      return '<span style="display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;border-radius:6px;font-size:11px;font-weight:800;color:#fff;background:' + gColors[idx % gColors.length] + '">' + letter + '</span>';
    }).join('');

    var actionsHtml = poCg
      ? '<span style="background:rgba(16,185,129,.15);color:#6ee7b7;border:1px solid rgba(16,185,129,.35)" class="text-[11px] font-mono px-2.5 py-1 rounded-full">20P Kickoff Format Active</span>'
      : !lockedAfterS1
      ? '<div class="flex items-center gap-2 flex-wrap">'
        + '<button type="button" data-click="TOC.brackets.openMultiStageFormat" style="background:#1e2230;color:#ffffff;border:1px solid rgba(255,255,255,.18)" class="px-3 py-1.5 rounded-lg text-xs font-bold hover:opacity-90 transition">Customize Stages</button>'
        + '<button type="button" data-click="TOC.brackets.applyKickoffPreset" style="background:rgba(245,198,92,.18);color:#fce39c;border:1px solid rgba(245,198,92,.45)" class="px-3 py-1.5 rounded-lg text-xs font-bold hover:opacity-90 transition">Apply 18P Kickoff Format (6×3 + 2nd Chance)</button>'
        + '</div>'
      : '<span style="background:rgba(16,185,129,.15);color:#6ee7b7;border:1px solid rgba(16,185,129,.35)" class="text-[11px] font-mono px-2.5 py-1 rounded-full">Format Locked (Stage 2/3 Active)</span>';

    return '<section class="mb-6 rounded-2xl p-5" style="background:#12141c;border:1px solid rgba(255,255,255,.12);color:#e5e7eb" aria-label="Tournament stage roadmap">'
      + '<div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 mb-4">'
      + '<div><p style="color:#f5c65c" class="text-[10px] font-mono uppercase tracking-widest font-bold">Tournament Format Roadmap</p>'
      + '<h3 style="color:#ffffff" class="text-base font-bold mt-0.5">' + (poCg ? 'Group Stage + Playoff Round + Quarter-Finals' : (piOn ? '3-Stage Championship Format' : '2-Stage Group + Knockout Format')) + ' <span style="color:#a1a8b8" class="text-xs font-normal ml-2">' + (s1Exp + s2Exp + s3Exp) + ' total matches</span></h3></div>'
      + actionsHtml + '</div>'
      + '<div class="grid grid-cols-1 lg:grid-cols-3 gap-3">'
      + '<div style="background:#181b26;border:1px solid rgba(255,255,255,.10)" class="rounded-xl p-4 flex flex-col justify-between gap-3">'
      + '<div class="flex items-center justify-between gap-2"><span style="color:#ffffff" class="text-xs font-bold">1. Group Stage</span><span class="px-2 py-0.5 rounded-full border text-[10px] font-semibold ' + s1Status[1] + '">' + s1Status[0] + '</span></div>'
      + '<div class="flex flex-wrap gap-1.5">' + gChips + '</div>'
      + '<p style="color:#c2c8d6" class="text-xs">' + ng + ' groups &times; ' + gs + ' players &middot; <strong style="color:#6ee7b7">' + (poCg ? '1st/group Direct QF (' + directTotal + ')' : 'Top ' + adv + ' direct (' + directTotal + ')') + '</strong> &middot; ' + s1Exp + ' matches</p></div>'
      + '<div style="background:' + ((piOn || poCg) ? 'rgba(245,158,11,.08)' : '#161922') + ';border:1px solid ' + ((piOn || poCg) ? 'rgba(245,158,11,.42)' : 'rgba(255,255,255,.10)') + '" class="rounded-xl p-4 flex flex-col justify-between gap-3">'
      + '<div class="flex items-center justify-between gap-2"><span style="color:#ffffff" class="text-xs font-bold">2. ' + (poCg ? 'Playoff Round (P1–P4)' : esc(pi.name || 'Second Chance Group')) + '</span><span class="px-2 py-0.5 rounded-full border text-[10px] font-semibold ' + s2Status[1] + '">' + s2Status[0] + '</span></div>'
      + (poCg
          ? '<div class="flex items-center gap-2 text-xs font-bold"><span style="background:rgba(245,158,11,.18);color:#fde68a;border:1px solid rgba(245,158,11,.38)" class="px-2 py-1 rounded-md">8 (2nd &amp; 3rd)</span><span style="color:#f5c65c">&rarr;</span><span style="background:rgba(16,185,129,.18);color:#6ee7b7;border:1px solid rgba(16,185,129,.38)" class="px-2 py-1 rounded-md">4 QF Slots</span></div>'
            + '<p style="color:#c2c8d6" class="text-xs">A2vB3 · B2vA3 · C2vD3 · D2vC3 &middot; 4 matches &middot; 4th–5th out</p>'
          : (piOn
          ? '<div class="flex items-center gap-2 text-xs font-bold"><span style="background:rgba(245,158,11,.18);color:#fde68a;border:1px solid rgba(245,158,11,.38)" class="px-2 py-1 rounded-md">' + piCount + ' × #' + (pi.source_rank || 3) + '</span><span style="color:#f5c65c">&rarr;</span><span style="background:rgba(16,185,129,.18);color:#6ee7b7;border:1px solid rgba(16,185,129,.38)" class="px-2 py-1 rounded-md">Top ' + piAdv + ' Qualify</span></div>'
            + '<p style="color:#c2c8d6" class="text-xs">Fresh 0-pt round-robin &middot; ' + s2Exp + ' matches &middot; Bottom ' + Math.max(0, piCount - piAdv) + ' eliminated</p>'
          : '<p style="color:#9ca3af" class="text-xs">Disabled. Click <strong style="color:#fff">Customize Stages</strong> to enable Second Chance Group.</p>'))
      + '</div>'
      + '<div style="background:linear-gradient(145deg,rgba(245,198,92,.10),#181b26);border:1px solid rgba(245,198,92,.35)" class="rounded-xl p-4 flex flex-col justify-between gap-3">'
      + '<div class="flex items-center justify-between gap-2"><span style="color:#ffffff" class="text-xs font-bold">' + ((piOn || poCg) ? '3' : '2') + (poCg ? '. Quarter-Finals to Final' : '. Knockout Stage') + '</span><span class="px-2 py-0.5 rounded-full border text-[10px] font-semibold ' + s3Status[1] + '">' + s3Status[0] + '</span></div>'
      + '<div class="flex flex-wrap gap-1.5 text-[11px] font-bold">'
      + (poCg ? '' : (koSize >= 16 ? '<span style="background:rgba(255,255,255,.10);color:#ffffff" class="px-2 py-1 rounded-md">R16 (8)</span>' : ''))
      + '<span style="background:rgba(255,255,255,.10);color:#ffffff" class="px-2 py-1 rounded-md">QF (4)</span>'
      + '<span style="background:rgba(255,255,255,.10);color:#ffffff" class="px-2 py-1 rounded-md">SF (2)</span>'
      + '<span style="background:rgba(245,198,92,.22);color:#fce39c;border:1px solid rgba(245,198,92,.48)" class="px-2 py-1 rounded-md">Final 🏆</span></div>'
      + '<p style="color:#c2c8d6" class="text-xs">' + (poCg ? '4 Direct QF + 4 Playoff Winners · 7 matches' : ((piOn ? (directTotal + ' direct + ' + piAdv + ' Second Chance = ') : '') + '<strong style="color:#ffffff">' + koSize + ' players</strong> &middot; ' + s3Exp + ' matches')) + '</p></div>'
      + '</div></section>';
  }

  function renderGroupsView(data) {
    var container = document.querySelector('#groups-content');
    var meta      = document.querySelector('#groups-stage-meta');
    var cfg       = window.TOC_CONFIG || {};
    if (!container) return;

    var isRR = cfg.tournamentFormat === 'round_robin';

    if (!data || !data.exists || !data.groups || !data.groups.length) {
      if (meta) meta.textContent = '';
      if (isRR) {
        // Round Robin: fixtures not yet generated — show a generate prompt instead
        // of the "Configure Groups" screen (there are no groups to configure manually).
        container.innerHTML = '<div class="flex flex-col items-center justify-center py-20 text-center">'
          + '<div class="w-16 h-16 rounded-2xl bg-theme/10 border border-theme/20 flex items-center justify-center mb-5">'
          + '<i data-lucide="list-ordered" class="w-8 h-8 text-theme/60"></i></div>'
          + '<h3 class="text-lg font-bold text-white mb-2">League Table Not Generated Yet</h3>'
          + '<p class="text-sm text-dc-text max-w-sm mb-6">Click <strong class="text-white">Generate Fixtures</strong> to create all pairwise fixtures and activate the standings table for this Round Robin tournament.</p>'
          + '<button data-click="TOC.brackets.generate" class="px-5 py-2.5 bg-theme text-dc-bg text-xs font-black uppercase tracking-widest rounded-lg hover:opacity-90 transition-opacity">'
          + '<i data-lucide="zap" class="w-3.5 h-3.5 inline mr-1.5"></i>Generate Fixtures</button></div>';
      } else {
        container.innerHTML = renderStageRoadmapBanner(data)
          + '<div class="flex flex-col items-center justify-center py-14 text-center">'
          + '<div class="w-16 h-16 rounded-2xl bg-dc-panel border border-dc-border flex items-center justify-center mb-5">'
          + '<i data-lucide="layout-grid" class="w-8 h-8 text-dc-text/30"></i></div>'
          + '<h3 class="text-lg font-bold text-white mb-2">No Group Stage Configured</h3>'
          + '<p class="text-sm text-dc-text max-w-sm mb-6">Use <strong class="text-white">Apply 18P Kickoff Format</strong> above or configure custom groups below.</p>'
          + '<button data-click="TOC.brackets.openGroupConfig" class="px-5 py-2.5 bg-theme text-dc-bg text-xs font-black uppercase tracking-widest rounded-lg hover:opacity-90 transition-opacity">'
          + '<i data-lucide="plus" class="w-3.5 h-3.5 inline mr-1.5"></i>Configure Groups</button></div>';
      }
      iconsRefresh();
      return;
    }

    var hasStandings = data.groups.some(function(g) { return g.standings && g.standings.length > 0; });
    var allFinalized = data.groups.every(function(g) { return g.is_finalized; });
    var matchStats = getGroupMatchStats(data);

    // Meta bar
    if (meta) {
      var stateLabel = data.stage && data.stage.state ? data.stage.state.toUpperCase() : 'SETUP';
      var stateClass = data.stage && data.stage.state === 'active' ? 'border-emerald-500/30 text-emerald-400 bg-emerald-500/5'
        : data.stage && data.stage.state === 'completed' ? 'border-sky-500/30 text-sky-400 bg-sky-500/5'
        : 'border-amber-500/30 text-amber-400 bg-amber-500/5';
      meta.innerHTML = data.groups.length + ' Groups &middot; ' + (data.stage && data.stage.format ? data.stage.format.replace(/_/g, ' ') : 'Round Robin')
        + ' <span class="ml-3 px-2 py-0.5 rounded-full border text-[9px] font-mono font-bold ' + stateClass + '">' + stateLabel + '</span>';
    }

    // PRE-DRAW: Hero with Live Draw Director CTA
    if (!hasStandings) {
      var totalPlayers = data.groups.reduce(function(sum, g) { return sum + (g.member_count || (g.members ? g.members.length : 0) || 0); }, 0);
      var poolChips = data.groups.map(function(g) {
        return '<span class="px-3 py-1.5 bg-dc-bg border border-dc-border rounded-lg text-xs text-dc-textBright font-semibold">'
          + esc(g.name) + ' <span class="text-dc-text/50 font-mono ml-1">' + (g.member_count || (g.members ? g.members.length : 0) || 0) + '</span></span>';
      }).join('');
      container.innerHTML = renderStageRoadmapBanner(data)
        + '<div class="glass-box rounded-2xl border border-dc-border overflow-hidden">'
        + '<div class="px-8 py-14 text-center bg-gradient-to-b from-dc-panel/40 to-transparent">'
        + '<div class="w-20 h-20 rounded-2xl bg-theme/10 border border-theme/20 flex items-center justify-center mx-auto mb-6">'
        + '<i data-lucide="dice-5" class="w-10 h-10 text-theme/70"></i></div>'
        + '<h3 class="text-xl font-display font-black text-white mb-2">Groups Ready for Live Draw</h3>'
        + '<p class="text-sm text-dc-text max-w-lg mx-auto mb-8">'
        + (totalPlayers > 0 ? '<span class="text-white font-bold">' + totalPlayers + '</span> participants' : data.groups.length + ' empty groups')
        + ' waiting to be drawn into <span class="text-white font-bold">' + data.groups.length + ' Groups</span></p>'
        + '<div class="flex items-center justify-center gap-4 flex-wrap">'
        + '<a href="/tournaments/' + slug + '/draw/director/" target="_blank" class="inline-flex items-center gap-2 px-6 py-3 bg-theme text-dc-bg text-xs font-black uppercase tracking-widest rounded-xl hover:opacity-90 transition-opacity shadow-lg shadow-theme/20">'
        + '<i data-lucide="radio" class="w-4 h-4"></i> Start Live Draw</a>'
        + '<a href="/tournaments/' + slug + '/draw/live/" target="_blank" class="inline-flex items-center gap-2 px-6 py-3 bg-dc-panel border border-dc-border text-dc-textBright text-xs font-bold uppercase tracking-widest rounded-xl hover:border-dc-borderLight transition-colors">'
        + '<i data-lucide="eye" class="w-4 h-4"></i> Spectator Link</a></div>'
        + '<button data-click="TOC.brackets.showDrawGuide" class="mt-4 text-[10px] text-dc-text/50 hover:text-white transition cursor-pointer flex items-center justify-center gap-1 mx-auto">'
        + '<i data-lucide="help-circle" class="w-3 h-3"></i> How does the Live Draw work?</button></div>'
        + (data.groups.length > 0 ? '<div class="border-t border-dc-border/30 px-8 py-5">'
        + '<p class="text-[10px] font-mono text-dc-text/50 uppercase tracking-widest mb-3">Group Pool Overview</p>'
        + '<div class="flex flex-wrap gap-2">' + poolChips + '</div></div>' : '')
        + '</div>';
      iconsRefresh();
      return;
    }

    // POST-DRAW: Separate Stage 1 primary groups from Stage 2 Second Chance Group
    var formatInfoHtml = buildFormatInfoPanel(data);
    var primaryGroups = data.groups.filter(function(g) { return g.stage_role !== 'play_in'; });
    var playInGroups = data.groups.filter(function(g) { return g.stage_role === 'play_in'; });
    var cols = primaryGroups.length <= 4 ? 2 : primaryGroups.length <= 6 ? 3 : 4;
    var colClass = 'grid grid-cols-1 md:grid-cols-2'
      + (cols >= 3 ? ' lg:grid-cols-3' : '')
      + (cols >= 4 ? ' xl:grid-cols-4' : '')
      + ' gap-4';
    var cardsHtml = primaryGroups.map(function(g) { return renderGroupCard(g, data.stage); }).join('');
    var playInHtml = '';
    var playInCfg = data.play_in_stage || {};
    if (playInCfg.enabled) {
      if (playInGroups.length) {
        playInHtml = '<div class="mt-6"><div class="flex items-center justify-between mb-3">'
          + '<h4 class="text-xs font-mono uppercase tracking-widest text-amber-300">Stage 2 &middot; ' + esc(playInCfg.name || 'Second Chance Group') + '</h4>'
          + '<button data-click="TOC.brackets.previewKnockout" class="px-3 py-1.5 bg-theme/15 border border-theme/30 text-theme text-[11px] font-bold rounded-lg hover:bg-theme/20 transition">Preview 16-Player Knockout</button>'
          + '</div>'
          + playInGroups.map(function(g) { return renderGroupCard(g, data.stage); }).join('')
          + '</div>';
      } else {
        playInHtml = '<div class="mt-6 p-5 glass-box rounded-xl border border-amber-400/25 bg-amber-400/[0.03] flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">'
          + '<div><p class="text-[10px] font-mono uppercase tracking-widest text-amber-300 mb-1">Stage 2 Configured</p>'
          + '<h4 class="text-sm font-bold text-white">' + esc(playInCfg.name || 'Second Chance Group') + '</h4>'
          + '<p class="text-xs text-dc-text mt-1">All #' + (playInCfg.source_rank || 3) + ' finishers enter a fresh 0-pt round-robin; top ' + (playInCfg.advancement_count || 4) + ' join direct qualifiers in Knockout.</p></div>'
          + '<div class="flex items-center gap-2 flex-wrap">'
          + '<button data-click="TOC.brackets.previewPlayIn" class="px-4 py-2 bg-dc-panel border border-dc-border text-white text-xs font-bold rounded-lg hover:border-theme/40 transition">Preview Qualifiers</button>'
          + '<button data-click="TOC.brackets.generatePlayIn" class="px-4 py-2 bg-theme text-dc-bg text-xs font-black uppercase tracking-wider rounded-lg hover:opacity-90 transition">Generate ' + esc(playInCfg.name || 'Second Chance') + '</button>'
          + '</div></div>';
      }
    }
    var extra = '';

    if (matchStats.total === 0) {
      var formatLabel = (data.stage && data.stage.format === 'double_round_robin')
        ? 'double round-robin'
        : 'round-robin';
      extra += '<div class="mt-6 p-6 glass-box rounded-xl border border-emerald-500/20 bg-emerald-500/[0.03]">'
        + '<div class="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">'
        + '<div class="text-left">'
        + '<p class="text-[10px] font-mono uppercase tracking-widest text-emerald-300/70 mb-2">Next Step</p>'
        + '<h4 class="text-sm font-bold text-white mb-1">Generate Group Matches</h4>'
        + '<p class="text-xs text-dc-text max-w-xl">Groups are drawn, but no ' + formatLabel + ' matches exist yet. Generate matches now, then schedule kickoff times in the Schedule sub-tab.</p>'
        + '</div>'
        + '<button data-click="TOC.brackets.generateGroupMatches" class="px-5 py-2.5 bg-theme text-dc-bg text-xs font-black uppercase tracking-widest rounded-lg hover:opacity-90 transition-opacity whitespace-nowrap">'
        + '<i data-lucide="swords" class="w-3.5 h-3.5 inline mr-1.5"></i>Generate Round-Robin Matches</button>'
        + '</div></div>';
    }

    if (!allFinalized && bracketData && !bracketData.exists) {
      var finCount = data.groups.filter(function(g) { return g.is_finalized; }).length;
      extra += '<div class="mt-6 p-5 glass-box rounded-xl border border-dc-border text-center">'
        + '<p class="text-sm text-dc-text mb-3">All group matches must be completed before generating the playoff bracket.</p>'
        + '<div class="w-full bg-dc-bg rounded-full h-2 overflow-hidden mt-3"><div class="h-full bg-theme/60 rounded-full transition-all" style="width:' + Math.round(finCount / data.groups.length * 100) + '%"></div></div>'
        + '<div class="flex items-center justify-center gap-3 text-[10px] font-mono text-dc-text/50 mt-2">'
        + '<span>' + finCount + '/' + data.groups.length + ' groups finalized</span></div></div>';
    }
    if (allFinalized && (!bracketData || !bracketData.exists)) {
      extra += '<div class="mt-6 p-6 glass-box rounded-xl border border-emerald-500/20 bg-emerald-500/[0.03] text-center">'
        + '<i data-lucide="check-circle" class="w-6 h-6 text-emerald-400 mx-auto mb-3"></i>'
        + '<h4 class="text-sm font-bold text-white mb-1">All Groups Finalized</h4>'
        + '<p class="text-xs text-dc-text mb-4">Switch to the <strong class="text-white">Playoff Bracket</strong> tab to generate the bracket from group standings.</p>'
        + '<button data-click="TOC.brackets.switchSubTab" data-click-args="[&quot;bracket&quot;]" class="px-5 py-2 bg-theme/15 border border-theme/30 text-theme text-xs font-bold rounded-lg hover:bg-theme/20 transition-colors">Go to Playoff Bracket &rarr;</button></div>';
    }

    // Draw Audit Hash
    var auditHtml = '';
    var drawAudit = data.stage && data.stage.draw_audit;
    if (drawAudit && drawAudit.seed_hash) {
      var hashDisplay = drawAudit.seed_hash.length > 20
        ? drawAudit.seed_hash.substring(0, 12) + '\u2026' + drawAudit.seed_hash.slice(-8)
        : drawAudit.seed_hash;
      auditHtml = '<div class="mt-6 px-5 py-4 glass-box rounded-xl border border-dc-border/30 flex items-center justify-between">'
        + '<div class="flex items-center gap-3">'
        + '<i data-lucide="shield-check" class="w-4 h-4 text-dc-text/40 flex-shrink-0"></i>'
        + '<div>'
        + '<span class="text-[9px] text-dc-text/50 uppercase tracking-widest font-mono">Draw Verification Hash</span>'
        + '<div class="font-mono text-[11px] text-dc-text/80 mt-0.5 select-all cursor-text" title="' + drawAudit.seed_hash + '">' + hashDisplay + '</div>'
        + '</div></div>'
        + '<div class="relative group">'
        + '<i data-lucide="info" class="w-3.5 h-3.5 text-dc-text/30 cursor-help"></i>'
        + '<div class="absolute bottom-full right-0 mb-2 w-64 p-3 bg-dc-bg border border-dc-border rounded-lg text-[10px] text-dc-text/70 leading-relaxed'
        + ' opacity-0 pointer-events-none group-hover:opacity-100 group-hover:pointer-events-auto transition-opacity z-50 shadow-xl">'
        + 'This cryptographic hash proves the draw was mathematically random and untampered. '
        + 'The SHA-256 seed was generated at draw time and cannot be reverse-engineered.'
        + (drawAudit.drawn_at ? '<div class="mt-1.5 text-dc-text/40 font-mono">Drawn: ' + new Date(drawAudit.drawn_at).toLocaleString() + '</div>' : '')
        + '</div></div></div>';
    }

    container.innerHTML = renderStageRoadmapBanner(data) + formatInfoHtml + '<div class="' + colClass + '">' + cardsHtml + '</div>' + playInHtml + auditHtml + extra;
    iconsRefresh();
  }

  function renderGroupCard(group, stage) {
    var advanceCount = group.advancement_count || (stage ? stage.advancement_count_per_group : 0) || 2;
    var standings = group.standings || [];
    var pLabel = (window.TOC_CONFIG || {}).isSolo ? 'players' : 'teams';

    var header = '<div class="flex items-center justify-between px-4 py-3 bg-dc-panel/30 border-b border-dc-border/50">'
      + '<div class="flex items-center gap-2.5">'
      + '<div class="w-2 h-2 rounded-full ' + (group.is_finalized ? 'bg-emerald-400' : 'bg-amber-400') + '"></div>'
      + '<h4 class="text-sm font-bold text-white tracking-wide">' + esc(group.name) + '</h4></div>'
      + '<span class="text-[9px] font-mono text-dc-text">' + standings.length + ' ' + pLabel
      + (group.is_finalized ? ' &middot; <span class="text-emerald-400 font-bold">Final</span>' : '') + '</span></div>';

    var body = '';
    if (standings.length) {
      var rows = standings.map(function(s, idx) {
        var inAdv = idx < advanceCount && !s.is_eliminated;
        var isElim = s.is_eliminated;
        return '<tr class="border-b border-dc-border/10 hover:bg-white/[0.015] transition-colors ' + (isElim ? 'opacity-35' : '') + '">'
          + '<td class="py-2 px-3"><div class="flex items-center gap-1.5">'
          + '<div class="w-0.5 h-4 rounded-full ' + (inAdv ? 'bg-amber-400' : 'bg-transparent') + '"></div>'
          + '<span class="font-mono font-bold text-dc-text/70">' + (s.rank || idx + 1) + '</span></div></td>'
          + '<td class="py-2 px-3 text-dc-textBright font-medium truncate max-w-[120px]">' + esc(s.team_name || s.player_name || s.user_id || '\u2014') + '</td>'
          + '<td class="py-2 px-1 text-center font-mono text-dc-text">' + (s.wins != null ? s.wins : 0) + '</td>'
          + '<td class="py-2 px-1 text-center font-mono text-dc-text">' + (s.draws != null ? s.draws : 0) + '</td>'
          + '<td class="py-2 px-1 text-center font-mono text-dc-text">' + (s.losses != null ? s.losses : 0) + '</td>'
          + '<td class="py-2 px-1 text-center font-mono text-dc-text/40">' + (s.goal_difference != null ? (s.goal_difference > 0 ? '+' : '') + s.goal_difference : '\u2014') + '</td>'
          + '<td class="py-2 px-1 text-center font-mono font-black ' + (inAdv ? 'text-dc-textBright' : 'text-dc-text') + '">' + (s.points != null ? s.points : 0) + '</td></tr>';
      }).join('');
      body = '<table class="w-full text-[10px]"><thead><tr class="text-dc-text/70 border-b border-dc-border/20 bg-dc-panel/10">'
        + '<th class="text-left py-2 px-3 w-8">#</th><th class="text-left py-2 px-3">Team</th>'
        + '<th class="text-center py-2 px-1 w-6">W</th><th class="text-center py-2 px-1 w-6">D</th>'
        + '<th class="text-center py-2 px-1 w-6">L</th><th class="text-center py-2 px-1 w-8">GD</th>'
        + '<th class="text-center py-2 px-1 w-8 font-black">Pts</th>'
        + '</tr></thead><tbody>' + rows + '</tbody></table>';
      if (advanceCount > 0) {
        body += '<div class="px-3 py-2 border-t border-dc-border/10">'
          + '<span class="text-[9px] text-dc-text/40 flex items-center gap-1">'
          + '<span class="inline-block w-2 h-2 rounded-full bg-amber-400/50"></span>Top ' + advanceCount + ' advance</span></div>';
      }
    } else {
      body = '<div class="py-8 text-center text-dc-text/30 text-[10px]">No standings yet</div>';
    }

    return '<div class="glass-box rounded-xl overflow-hidden border border-dc-border hover:border-dc-borderLight transition-colors">'
      + header + body + renderTieNotices(group) + '</div>';
  }

  /* ================================================================
   *  PLAYOFF BRACKET VIEW
   * ================================================================ */
  function renderBracketView(data, gData) {
    var container  = document.querySelector('#bracket-content');
    var infoBar    = document.querySelector('#bracket-info-bar');
    var seedEditor = document.querySelector('#seeding-editor');
    if (!container) return;

    var fmt = window.TOC_CONFIG ? window.TOC_CONFIG.tournamentFormat : '';
    var isGroupPlayoff = fmt === 'group_playoff';
    var isRoundRobin   = fmt === 'round_robin';
    var isBattleRoyale = fmt === 'battle_royale';

    // Battle Royale: no bracket tree — the Brackets sub-tab hosts the lobby
    // session score-entry grid (one card per generated lobby).
    if (isBattleRoyale) {
      if (infoBar)    infoBar.classList.add('hidden');
      if (seedEditor) seedEditor.classList.add('hidden');
      renderBRLobbiesView(container);
      return;
    }

    // Round Robin: no Bracket tree — the Playoff Bracket sub-tab shows a
    // friendly redirect to the Group Stage sub-tab where the league table lives.
    if (isRoundRobin) {
      if (infoBar)    infoBar.classList.add('hidden');
      if (seedEditor) seedEditor.classList.add('hidden');
      container.innerHTML = '<div class="flex flex-col items-center justify-center py-16 text-center">'
        + '<div class="w-16 h-16 rounded-2xl bg-theme/10 border border-theme/20 flex items-center justify-center mb-5">'
        + '<i data-lucide="list-ordered" class="w-8 h-8 text-theme/60"></i></div>'
        + '<h3 class="text-lg font-bold text-white mb-2">Round Robin — No Bracket Tree</h3>'
        + '<p class="text-sm text-dc-text max-w-md mb-6">Round Robin tournaments use a League Table, not a bracket tree. All fixtures and standings are in the <strong class="text-white">Group Stage</strong> sub-tab.</p>'
        + '<button data-click="TOC.brackets.switchSubTab" data-click-args="[&quot;groups&quot;]" class="px-5 py-2.5 bg-theme text-dc-bg text-xs font-black uppercase tracking-widest rounded-lg hover:opacity-90 transition-opacity">'
        + '<i data-lucide="layout-grid" class="w-3.5 h-3.5 inline mr-1.5"></i>View League Table</button></div>';
      iconsRefresh();
      return;
    }

    var btnGen = document.querySelector('#btn-bracket-generate');
    var btnReset = document.querySelector('#btn-bracket-reset');
    var btnPub = document.querySelector('#btn-bracket-publish');

    // No bracket yet
    if (!data || !data.exists || !data.bracket) {
      if (infoBar)    infoBar.classList.add('hidden');
      if (seedEditor) seedEditor.classList.add('hidden');
      if (btnGen)     btnGen.classList.toggle('hidden', isGroupPlayoff);
      if (btnReset)   btnReset.classList.add('hidden');
      if (btnPub)     btnPub.classList.add('hidden');

      var groupsFinalized = gData && gData.groups && gData.groups.every(function(g) { return g.is_finalized; });
      var hasGroups = gData && gData.exists && gData.groups && gData.groups.length > 0;
      var poCg = !!(gData && gData.playoff_cross_group);

      if (isGroupPlayoff && hasGroups && !groupsFinalized) {
        var advPerGroup = (gData.stage ? gData.stage.advancement_count_per_group : 0) || (poCg ? 3 : 2);
        var totalAdv = (gData.groups ? gData.groups.length : 0) * advPerGroup;
        var seedPairs = buildGroupToKnockoutSeeding(gData.groups, advPerGroup);
        var pairsHtml = '';
        if (poCg) {
          pairsHtml = '<div class="max-w-2xl w-full mt-2">'
            + '<div class="grid grid-cols-1 md:grid-cols-2 gap-3 text-left">'
            + '<div class="toc-sched-card"><div class="toc-sched-card-top"><span class="toc-sched-pill toc-sched-pill--amber">Playoff Round (P1–P4)</span><span class="text-[11px] font-mono text-dc-text">2nd &amp; 3rd Place</span></div>'
            + '<div class="space-y-1.5 text-xs font-semibold"><div class="flex justify-between"><span>P1 · A2 vs B3</span><span class="text-dc-text">&rarr; QF3</span></div><div class="flex justify-between"><span>P2 · B2 vs A3</span><span class="text-dc-text">&rarr; QF4</span></div><div class="flex justify-between"><span>P3 · C2 vs D3</span><span class="text-dc-text">&rarr; QF1</span></div><div class="flex justify-between"><span>P4 · D2 vs C3</span><span class="text-dc-text">&rarr; QF2</span></div></div></div>'
            + '<div class="toc-sched-card"><div class="toc-sched-card-top"><span class="toc-sched-pill toc-sched-pill--accent">Quarter-Finals (QF1–QF4)</span><span class="text-[11px] font-mono text-dc-text">1st Direct + Winners</span></div>'
            + '<div class="space-y-1.5 text-xs font-semibold"><div class="flex justify-between"><span>QF1 · A1 vs Winner P3</span><span class="text-dc-text">&rarr; SF1</span></div><div class="flex justify-between"><span>QF2 · B1 vs Winner P4</span><span class="text-dc-text">&rarr; SF1</span></div><div class="flex justify-between"><span>QF3 · C1 vs Winner P1</span><span class="text-dc-text">&rarr; SF2</span></div><div class="flex justify-between"><span>QF4 · D1 vs Winner P2</span><span class="text-dc-text">&rarr; SF2</span></div></div></div>'
            + '</div></div>';
        } else if (seedPairs.length > 0) {
          pairsHtml = '<div class="max-w-md w-full"><p class="text-[10px] font-mono text-dc-text uppercase tracking-widest mb-3">Projected Seeding (Cross-Match)</p><div class="grid grid-cols-2 gap-2">'
            + seedPairs.map(function(p) {
              return '<div class="toc-sched-card py-2 px-3 flex-row items-center justify-between text-xs font-semibold">'
                + '<span>' + p.p1Label + '</span>'
                + '<span class="text-dc-text text-[10px] mx-1">vs</span>'
                + '<span>' + p.p2Label + '</span></div>';
            }).join('') + '</div></div>';
        }

        container.innerHTML = '<div class="flex flex-col items-center justify-center py-12 text-center">'
          + '<div class="w-14 h-14 rounded-2xl bg-amber-500/10 border border-amber-500/20 flex items-center justify-center mb-4">'
          + '<i data-lucide="clock" class="w-7 h-7 text-amber-400"></i></div>'
          + '<h3 class="text-lg font-bold mb-2">Playoff Bracket Pending</h3>'
          + '<p class="text-sm text-dc-text max-w-md mb-5">Finish Group Stage matches and confirm standings to advance the top <strong class="font-bold">' + totalAdv + '</strong> ' + ((window.TOC_CONFIG || {}).isSolo ? 'players' : 'teams') + ' into ' + (poCg ? 'Playoffs &amp; Quarter-Finals.' : 'the playoff bracket.') + '</p>'
          + pairsHtml
          + '<button type="button" data-click="TOC.brackets.switchSubTab" data-click-args="[&quot;groups&quot;]" class="mt-6 toc-sched-btn toc-sched-btn--accent px-4 py-2 text-xs">'
          + '<i data-lucide="arrow-left" class="w-3.5 h-3.5"></i> Back to Group Stage</button></div>';
      } else if (isGroupPlayoff && hasGroups && groupsFinalized) {
        container.innerHTML = '<div class="flex flex-col items-center justify-center py-16 text-center">'
          + '<div class="w-16 h-16 rounded-2xl bg-emerald-500/10 border border-emerald-500/20 flex items-center justify-center mb-5">'
          + '<i data-lucide="zap" class="w-8 h-8 text-emerald-400"></i></div>'
          + '<h3 class="text-lg font-bold mb-2">Group Stage Complete</h3>'
          + '<p class="text-sm text-dc-text max-w-md mb-6">All groups finalized. Generate the knockout bracket directly from confirmed group standings.</p>'
          + '<button data-click="TOC.brackets.generatePlayoffs" class="px-6 py-3 bg-theme text-dc-bg text-xs font-black uppercase tracking-widest rounded-xl hover:opacity-90 transition-opacity shadow-lg">'
          + '<i data-lucide="trophy" class="w-4 h-4 inline mr-2"></i>Generate Playoffs</button></div>';
      } else {
        container.innerHTML = '<div class="flex flex-col items-center justify-center py-16 text-center">'
          + '<div class="w-16 h-16 rounded-2xl bg-dc-panel border border-dc-border flex items-center justify-center mb-5">'
          + '<i data-lucide="git-branch" class="w-8 h-8 text-dc-text/40"></i></div>'
          + '<h3 class="text-lg font-bold mb-2">No Bracket Generated</h3>'
          + '<p class="text-sm text-dc-text max-w-sm mb-6">Click <strong>Generate</strong> above to create the bracket from current registrations.</p></div>';
      }
      iconsRefresh();
      return;
    }

    if (btnGen)   btnGen.classList.add('hidden');
    if (btnReset) btnReset.classList.remove('hidden');
    if (btnPub)   btnPub.classList.toggle('hidden', !!data.bracket.is_finalized);

    // Bracket exists — show info bar
    var b = data.bracket;
    if (infoBar) {
      infoBar.classList.remove('hidden');
      var fmtEl   = document.querySelector('#bracket-format');
      var rndEl   = document.querySelector('#bracket-rounds');
      var matchEl = document.querySelector('#bracket-matches');
      var seedEl  = document.querySelector('#bracket-seeding');
      var statEl  = document.querySelector('#bracket-status');
      if (fmtEl)   fmtEl.textContent   = (b.format || '').replace(/[-_]/g, ' ');
      if (rndEl)   rndEl.textContent   = b.total_rounds || '\u2014';
      if (matchEl) matchEl.textContent = b.total_matches || '\u2014';
      var seedWords = { playoff_cross_group: 'group standings (cross-group playoff)', group_standings: 'group standings' };
      if (seedEl)  seedEl.textContent  = seedWords[b.seeding_mode] || (b.seeding_method || '').replace(/[-_]/g, ' ');
      if (statEl) {
        // "Draft" while matches are being played read as if nothing was live.
        statEl.textContent = b.is_finalized ? 'Published' : b.has_matches ? 'In play' : 'Draft';
        statEl.className = b.is_finalized || b.has_matches ? 'font-bold text-emerald-400' : 'font-bold text-amber-400';
      }
    }

    var nodes = data.nodes || [];
    if (!nodes.length) {
      container.innerHTML = '<p class="text-dc-text text-center py-12">Bracket generated but no match nodes found.</p>';
      return;
    }

    // Single elimination and Group + Playoff: the same Tree / Matches bracket the Detail page and Hub show.
    var useShared = data.view_model && window.OLBracket;
    // Double elimination: the generic renderer merges upper and lower rounds that share a number,
    // so it uses the split Winners / Losers drawing below instead.
    var isDoubleElim = nodes.some(function (n) { return n.bracket_type === 'losers'; });
    if (useShared || (!isDoubleElim && window.DCBracketRenderer && typeof window.DCBracketRenderer.renderToc === 'function')) {
      if (useShared) {
        container.innerHTML = '<div class="toc-olb"></div>';
        window.OLBracket.mount(container.firstChild, data.view_model);
        if (!container.dataset.olbClicks) {
          container.dataset.olbClicks = '1';
          // A match card opens that match in the Matches tab instead of the public page.
          container.addEventListener('click', function (e) {
            var a = e.target.closest('a.olb-m[href]');
            var id = a && (a.getAttribute('href').match(/\/matches\/(\d+)/) || [])[1];
            if (!id || e.ctrlKey || e.metaKey || e.shiftKey) return;
            e.preventDefault();
            window.TOC.navigate('matches');
            setTimeout(function () { window.TOC.matches && window.TOC.matches.selectMatch(Number(id)); }, 300);
          });
        }
      } else {
        window.DCBracketRenderer.renderToc(container, data, { prefix: 'toc-bk' });
      }
      if (seedEditor && !b.is_finalized && !b.has_matches && nodes.length) {
        seedEditor.classList.remove('hidden');
        renderSeedList(nodes);
      } else if (seedEditor) {
        seedEditor.classList.add('hidden');
      }
      iconsRefresh();
      return;
    }

    var hasLosers = nodes.some(function(n) { return n.bracket_type === 'losers'; });
    if (hasLosers) {
      var winnersNodes = nodes.filter(function(n) { return n.bracket_type !== 'losers'; });
      var losersNodes  = nodes.filter(function(n) { return n.bracket_type === 'losers'; });
      // Bridge annotation: LB Finals winner advances to GF slot 2
      var bridgeHtml = '<div class="flex items-center justify-center gap-3 py-3 px-5 border-y border-dc-border/20 bg-gradient-to-r from-transparent via-amber-500/[0.04] to-transparent">'
        + '<div class="h-px flex-1 bg-gradient-to-r from-transparent to-amber-500/30"></div>'
        + '<div class="flex items-center gap-2 text-[9px] font-bold text-amber-400/70 uppercase tracking-widest">'
        + '<i data-lucide="arrow-up" class="w-3 h-3"></i>'
        + 'LB Finals Winner → Grand Finals Slot 2'
        + '</div>'
        + '<div class="h-px flex-1 bg-gradient-to-l from-transparent to-amber-500/30"></div>'
        + '</div>';
      container.innerHTML = '<div class="glass-box rounded-xl overflow-hidden">'
        + '<div class="p-4 border-b border-dc-border/30">'
        + '<div class="flex items-center gap-2 mb-3"><div class="w-2.5 h-2.5 rounded-full bg-emerald-400"></div>'
        + '<h3 class="text-xs font-bold text-white uppercase tracking-widest">Winners Bracket</h3></div>'
        + '<div class="overflow-x-auto">' + buildBracketGrid(winnersNodes, 'winners') + '</div></div>'
        + bridgeHtml
        + '<div class="p-4"><div class="flex items-center gap-2 mb-3">'
        + '<div class="w-2.5 h-2.5 rounded-full bg-red-400"></div>'
        + '<h3 class="text-xs font-bold text-white uppercase tracking-widest">Losers Bracket</h3></div>'
        + '<div class="overflow-x-auto">' + buildBracketGrid(losersNodes, 'losers') + '</div></div></div>';
      requestAnimationFrame(function() {
        drawBracketConnectors('bracket-grid-winners');
        drawBracketConnectors('bracket-grid-losers');
      });
    } else {
      container.innerHTML = '<div class="glass-box rounded-xl overflow-hidden">'
        + '<div class="p-4 overflow-x-auto">' + buildBracketGrid(nodes, 'main') + '</div></div>';
      requestAnimationFrame(function() { drawBracketConnectors('bracket-grid-main'); });
    }

    // Seeding editor (only if draft)
    if (seedEditor && !b.is_finalized && nodes.length) {
      seedEditor.classList.remove('hidden');
      renderSeedList(nodes);
    } else if (seedEditor) {
      seedEditor.classList.add('hidden');
    }
    iconsRefresh();
  }

  /* ================================================================
   *  BATTLE ROYALE — Lobby Session Score Entry
   *  ----------------------------------------------------------------
   *  Renders one card per generated lobby session. Each card has:
   *    - File input + "Extract via AI" button (POST /brackets/br-score-screenshot/)
   *    - Map name input
   *    - Per-team grid (placement + kills inputs)
   *    - Submit (POST /brackets/br-score-entry/)
   *  Pre-fills inputs from any existing match.game_scores.br_results so
   *  organizers can edit a previously-submitted result.
   * ================================================================ */
  var _brStateByMatch = {}; // matchId -> { participants: [{id,label}], submitting: bool, extracting: bool }

  function _brEscape(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  async function renderBRLobbiesView(container) {
    if (!container) return;
    container.innerHTML = '<div class="flex items-center justify-center py-16">'
      + '<div class="text-xs font-mono text-dc-text/50">Loading lobby sessions…</div></div>';

    var matchesResp, standingsResp;
    try {
      var pair = await Promise.all([
        API.get('matches/?page_size=200').catch(function () { return null; }),
        API.get('groups/standings/').catch(function () { return null; }),
      ]);
      matchesResp = pair[0]; standingsResp = pair[1];
    } catch (e) {
      container.innerHTML = '<div class="py-16 text-center text-dc-danger text-xs">'
        + 'Failed to load lobby sessions: ' + _brEscape(parseError(e)) + '</div>';
      return;
    }

    var allMatches = (matchesResp && Array.isArray(matchesResp.matches)) ? matchesResp.matches : [];
    var sessions = allMatches.filter(function (m) {
      var info = m.lobby_info || {};
      return info.br_session === true;
    });
    sessions.sort(function (a, b) {
      var an = (a.lobby_info && a.lobby_info.session_number) || 0;
      var bn = (b.lobby_info && b.lobby_info.session_number) || 0;
      return an - bn;
    });

    // Build participant list from leaderboard standings (the single Group
    // returned by the BattleRoyaleStrategy).
    var participants = [];
    try {
      var groups = (standingsResp && Array.isArray(standingsResp.groups)) ? standingsResp.groups : [];
      var seen = {};
      groups.forEach(function (g) {
        (g.standings || []).forEach(function (s) {
          var pid = s.team_id || s.user_id;
          if (!pid || seen[pid]) return;
          seen[pid] = true;
          participants.push({
            id: pid,
            label: s.team_name || s.username || s.display_name || ('Participant #' + pid),
          });
        });
      });
    } catch (_) { /* no-op */ }

    // Empty state — no lobby sessions generated yet.
    if (!sessions.length) {
      container.innerHTML = '<div class="flex flex-col items-center justify-center py-16 text-center">'
        + '<div class="w-16 h-16 rounded-2xl bg-theme/10 border border-theme/20 flex items-center justify-center mb-5">'
        + '<i data-lucide="crosshair" class="w-8 h-8 text-theme/60"></i></div>'
        + '<h3 class="text-lg font-bold text-white mb-2">No Lobby Sessions Yet</h3>'
        + '<p class="text-sm text-dc-text max-w-md mb-6">Click <strong class="text-white">Generate</strong> above to create lobby sessions from your saved Battle Royale settings.</p></div>';
      iconsRefresh();
      return;
    }

    if (!participants.length) {
      container.innerHTML = '<div class="py-16 text-center text-dc-warning text-xs">'
        + 'Lobby sessions exist but the leaderboard has no participants yet. '
        + 'Reset and re-generate to seed the leaderboard.</div>';
      return;
    }

    // Persist participant list per match for handlers (DOM is the source of
    // truth for the editable grid; we just need labels for AI pre-fill).
    sessions.forEach(function (m) {
      _brStateByMatch[m.id] = _brStateByMatch[m.id] || {};
      _brStateByMatch[m.id].participants = participants;
    });

    var configFmtOpts = (window.TOC_CONFIG && window.TOC_CONFIG.formatOptions) || {};
    var screenshotRequired = configFmtOpts.is_screenshot_required === true;

    var headerHtml = '<div class="flex items-center justify-between mb-5">'
      + '<div>'
      + '<h3 class="text-sm font-black text-white uppercase tracking-widest">Lobby Sessions — Score Entry</h3>'
      + '<p class="text-[10px] text-dc-text font-mono mt-0.5">'
      + sessions.length + ' session(s) · ' + participants.length + ' participant(s)'
      + (screenshotRequired ? ' · <span class="text-amber-400">screenshot required</span>' : '')
      + '</p>'
      + '</div>'
      + '</div>';

    container.innerHTML = headerHtml
      + '<div class="space-y-4">'
      + sessions.map(function (m) { return _brRenderSessionCard(m, participants, screenshotRequired); }).join('')
      + '</div>';
    iconsRefresh();
  }

  function _brRenderSessionCard(m, participants, screenshotRequired) {
    var info  = m.lobby_info || {};
    var sn    = info.session_number || '?';
    var map   = info.map_name || '';
    var state = (m.state || '').toString().toLowerCase();
    var isCompleted = state === 'completed' || state === 'forfeit';

    // Pre-fill from existing br_results if the lobby has already been scored.
    var existing = {};
    var scores = m.game_scores || {};
    if (Array.isArray(scores.br_results)) {
      scores.br_results.forEach(function (r) {
        if (r && r.participant_id != null) {
          existing[r.participant_id] = {
            placement: r.placement, kills: r.kills,
          };
        }
      });
    }

    var stateBadge = isCompleted
      ? '<span class="inline-flex items-center gap-1 text-[9px] font-bold uppercase tracking-widest px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-400 border border-emerald-500/30"><i data-lucide="check-circle-2" class="w-3 h-3"></i>Completed</span>'
      : '<span class="inline-flex items-center gap-1 text-[9px] font-bold uppercase tracking-widest px-2 py-0.5 rounded bg-dc-panel border border-dc-border text-dc-text">Pending</span>';

    var rowsHtml = participants.map(function (p) {
      var ex = existing[p.id] || {};
      var place = ex.placement != null ? ex.placement : '';
      var kills = ex.kills     != null ? ex.kills     : '';
      return '<tr class="border-b border-dc-border/20 last:border-b-0">'
        + '<td class="px-3 py-2 text-xs text-white">' + _brEscape(p.label) + '</td>'
        + '<td class="px-2 py-2 w-24"><input type="number" min="1" max="100" value="' + _brEscape(place) + '" data-br-pid="' + p.id + '" data-br-field="placement" class="w-full bg-dc-bg border border-dc-border rounded px-2 py-1 text-white text-xs text-center focus:border-theme outline-none" placeholder="—"></td>'
        + '<td class="px-2 py-2 w-24"><input type="number" min="0" max="100" value="' + _brEscape(kills) + '" data-br-pid="' + p.id + '" data-br-field="kills" class="w-full bg-dc-bg border border-dc-border rounded px-2 py-1 text-white text-xs text-center focus:border-theme outline-none" placeholder="0"></td>'
        + '</tr>';
    }).join('');

    return '<div class="glass-box rounded-xl border border-dc-border" data-br-card="' + m.id + '">'
      // Header
      + '<div class="flex items-center justify-between p-4 border-b border-dc-border/40 bg-dc-panel/30">'
      + '<div class="flex items-center gap-3">'
      + '<div class="w-10 h-10 rounded-lg bg-theme/10 border border-theme/20 flex items-center justify-center">'
      + '<i data-lucide="crosshair" class="w-5 h-5 text-theme"></i></div>'
      + '<div>'
      + '<div class="text-sm font-black text-white">Session #' + _brEscape(sn) + '</div>'
      + '<div class="text-[10px] font-mono text-dc-text uppercase tracking-widest">Match ID ' + m.id + (map ? ' · ' + _brEscape(map) : '') + '</div>'
      + '</div></div>'
      + stateBadge
      + '</div>'
      // AI extract row
      + '<div class="p-4 border-b border-dc-border/40 bg-dc-bg/40">'
      + '<div class="flex items-center gap-3 flex-wrap">'
      + '<label class="flex-1 min-w-[260px] cursor-pointer flex items-center gap-2 px-3 py-2 bg-dc-bg border border-dashed border-dc-border rounded-lg hover:border-theme/40 transition-colors">'
      + '<i data-lucide="image" class="w-4 h-4 text-dc-text"></i>'
      + '<span class="text-xs text-dc-text" data-br-filename-for="' + m.id + '">Choose result screenshot…</span>'
      + '<input type="file" accept="image/png,image/jpeg,image/webp" class="hidden" data-br-file="' + m.id + '" data-change="TOC.brackets.onBRFilePicked" data-change-args=\'[' + m.id + ']\'>'
      + '</label>'
      + '<button type="button" data-click="TOC.brackets.extractBRSessionAI" data-click-args=\'[' + m.id + ']\' class="px-3 py-2 bg-purple-500/15 border border-purple-500/30 text-purple-300 text-[10px] font-bold uppercase tracking-widest rounded-lg hover:bg-purple-500/25 transition-colors flex items-center gap-1.5" data-br-extract-btn="' + m.id + '">'
      + '<i data-lucide="sparkles" class="w-3.5 h-3.5"></i><span>Scoreboard Scan</span></button>'
      + '<input type="text" placeholder="Map name (e.g. Erangel)" value="' + _brEscape(map) + '" data-br-mapname="' + m.id + '" class="w-44 bg-dc-bg border border-dc-border rounded-lg px-3 py-2 text-white text-xs focus:border-theme outline-none">'
      + '</div>'
      + '<p class="text-[10px] text-dc-text mt-2">Upload an end-of-match screenshot. The system reads placements + kills; you review and edit before submitting.</p>'
      + '</div>'
      // Score grid
      + '<div class="overflow-x-auto">'
      + '<table class="w-full text-xs">'
      + '<thead class="bg-dc-panel/50"><tr class="text-[9px] font-bold text-dc-text uppercase tracking-widest">'
      + '<th class="px-3 py-2 text-left">Participant</th>'
      + '<th class="px-2 py-2 text-center w-24">Placement</th>'
      + '<th class="px-2 py-2 text-center w-24">Kills</th>'
      + '</tr></thead>'
      + '<tbody>' + rowsHtml + '</tbody></table>'
      + '</div>'
      // Submit row
      + '<div class="flex items-center justify-end gap-2 p-3 border-t border-dc-border/40 bg-dc-panel/20">'
      + '<button type="button" data-click="TOC.brackets.submitBRSession" data-busy-label="Saving…" data-click-args=\'[' + m.id + ']\' data-cap-require="manage_brackets" class="px-4 py-2 bg-theme text-dc-bg text-[10px] font-black uppercase tracking-widest rounded-lg hover:opacity-90 transition-opacity flex items-center gap-1.5" data-br-submit-btn="' + m.id + '">'
      + '<i data-lucide="send" class="w-3.5 h-3.5"></i><span>' + (isCompleted ? 'Re-submit' : 'Submit') + '</span></button>'
      + '</div>'
      + '</div>';
  }

  function onBRFilePicked(matchId) {
    var input = document.querySelector('[data-br-file="' + matchId + '"]');
    var label = document.querySelector('[data-br-filename-for="' + matchId + '"]');
    if (!input || !label) return;
    var f = input.files && input.files[0];
    label.textContent = f ? f.name : 'Choose result screenshot…';
  }

  async function extractBRSessionAI(matchId) {
    var input  = document.querySelector('[data-br-file="' + matchId + '"]');
    var btn    = document.querySelector('[data-br-extract-btn="' + matchId + '"]');
    if (!input || !btn) return;

    var f = input.files && input.files[0];
    if (!f) { toast('Choose a screenshot file first.', 'info'); return; }

    var state = _brStateByMatch[matchId] = _brStateByMatch[matchId] || {};
    if (state.extracting) return;
    state.extracting = true;
    btn.disabled = true;
    var span = btn.querySelector('span');
    var origText = span ? span.textContent : '';
    if (span) span.textContent = 'Extracting…';
    btn.classList.add('opacity-70', 'cursor-wait');

    try {
      var fd = new FormData();
      fd.append('match_id', String(matchId));
      fd.append('screenshot', f);
      var resp = await API.post('brackets/br-score-screenshot/', fd);
      _brApplyAIResult(matchId, resp);
      var n = (resp && Array.isArray(resp.results)) ? resp.results.length : 0;
      toast('Scanned ' + n + ' row(s). Review and submit.', 'success');
    } catch (e) {
      toast('Scoreboard scan failed: ' + parseError(e), 'error');
    } finally {
      state.extracting = false;
      btn.disabled = false;
      btn.classList.remove('opacity-70', 'cursor-wait');
      if (span) span.textContent = origText || 'Scoreboard Scan';
    }
  }

  function _brApplyAIResult(matchId, resp) {
    if (!resp) return;
    var results = Array.isArray(resp.results) ? resp.results : [];
    var card = document.querySelector('[data-br-card="' + matchId + '"]');
    if (!card) return;

    // Reset numeric inputs (so an old fill doesn't shadow a new partial fill).
    Array.from(card.querySelectorAll('[data-br-pid][data-br-field]')).forEach(function (el) {
      el.value = '';
    });

    results.forEach(function (r) {
      if (!r || r.participant_id == null) return;
      var placeEl = card.querySelector('[data-br-pid="' + r.participant_id + '"][data-br-field="placement"]');
      var killsEl = card.querySelector('[data-br-pid="' + r.participant_id + '"][data-br-field="kills"]');
      if (placeEl) placeEl.value = (r.placement != null ? String(r.placement) : '');
      if (killsEl) killsEl.value = (r.kills     != null ? String(r.kills)     : '');
    });

    if (resp.map_name) {
      var mapEl = card.querySelector('[data-br-mapname="' + matchId + '"]');
      if (mapEl && !mapEl.value) mapEl.value = resp.map_name;
    }
  }

  async function submitBRSession(matchId) {
    var card = document.querySelector('[data-br-card="' + matchId + '"]');
    if (!card) return;
    var btn = card.querySelector('[data-br-submit-btn="' + matchId + '"]');
    var state = _brStateByMatch[matchId] = _brStateByMatch[matchId] || {};
    if (state.submitting) return;

    var rows = [];
    Array.from(card.querySelectorAll('[data-br-pid][data-br-field="placement"]')).forEach(function (el) {
      var pid = parseInt(el.dataset.brPid, 10);
      var placeStr = (el.value || '').trim();
      if (!pid || placeStr === '') return; // skip rows with no placement
      var killsEl = card.querySelector('[data-br-pid="' + pid + '"][data-br-field="kills"]');
      var killsStr = killsEl ? (killsEl.value || '').trim() : '';
      var placement = parseInt(placeStr, 10);
      var kills = killsStr === '' ? 0 : parseInt(killsStr, 10);
      if (Number.isNaN(placement) || placement < 1) return;
      if (Number.isNaN(kills) || kills < 0) kills = 0;
      rows.push({ participant_id: pid, placement: placement, kills: kills });
    });

    if (!rows.length) {
      toast('Enter at least one placement before submitting.', 'error');
      return;
    }
    // Cheap duplicate-placement guard.
    var placements = rows.map(function (r) { return r.placement; });
    var dupe = placements.filter(function (p, i) { return placements.indexOf(p) !== i; });
    if (dupe.length) {
      toast('Duplicate placement #' + dupe[0] + '. Each row needs a unique finish.', 'error');
      return;
    }

    var mapEl = card.querySelector('[data-br-mapname="' + matchId + '"]');
    var mapName = mapEl ? (mapEl.value || '').trim() : '';

    state.submitting = true;
    if (btn) {
      btn.disabled = true;
      btn.classList.add('opacity-70', 'cursor-wait');
    }
    try {
      await API.post('brackets/br-score-entry/', {
        match_id: matchId,
        results:  rows,
        map_name: mapName,
      });
      toast('Session #' + matchId + ' submitted.', 'success');
      // Refresh so the card re-renders with the new state + standings update.
      refresh({ useCache: false });
    } catch (e) {
      toast('Submit failed: ' + parseError(e), 'error');
    } finally {
      state.submitting = false;
      if (btn) {
        btn.disabled = false;
        btn.classList.remove('opacity-70', 'cursor-wait');
      }
    }
  }

  /* --- Bracket grid builder ---------------------------------- */
  function buildBracketGrid(nodes, gridId) {
    var rounds = {};
    nodes.forEach(function(n) {
      var rn = n.round_number || 0;
      if (!rounds[rn]) rounds[rn] = [];
      rounds[rn].push(n);
    });
    var sortedRounds = Object.keys(rounds).sort(function(a, b) { return a - b; });
    var totalRounds = sortedRounds.length;
    sortedRounds.forEach(function(rn) {
      rounds[rn].sort(function(a, b) { return (a.match_number || a.position || 0) - (b.match_number || b.position || 0); });
    });

    return '<div class="bracket-tree-wrap flex gap-0 min-w-max py-4 px-2" id="bracket-grid-' + gridId + '">'
      + sortedRounds.map(function(rn, idx) {
          var roundNodes = rounds[rn];
          var isGfRound  = roundNodes.some(function(n) { return n.is_gf; });
          var isGfrRound = roundNodes.some(function(n) { return n.is_gf_reset; });
          var isLbGrid  = gridId === 'losers';
          var roundLabel = isGfrRound ? '\u26A1 GF Reset'
            : isGfRound ? '\uD83D\uDC51 Grand Finals'
            : idx === totalRounds - 1 && totalRounds > 1 && !isLbGrid ? 'Final'
            : idx === totalRounds - 2 && totalRounds > 2 && !isLbGrid ? 'Semi-Finals'
            : isLbGrid ? 'LB Round ' + parseInt(rn)
            : 'Round ' + parseInt(rn);
          return '<div class="bracket-round" data-round="' + rn + '">'
            + '<div class="text-[9px] font-bold text-dc-text/50 uppercase tracking-widest text-center mb-3 pb-2 border-b border-dc-border/20 mx-2">' + roundLabel + '</div>'
            + roundNodes.map(function(n, mi) { return renderMatchCard(n, idx, mi); }).join('')
            + '</div>';
        }).join('')
      + '</div>';
  }

  function renderMatchCard(node, roundIdx, matchIdx) {
    var m = node.match;
    var state = m ? m.state || 'scheduled' : 'scheduled';
    var sc = stateColors[state] || stateColors.scheduled;
    var p1Win = node.winner_id && node.winner_id === node.participant1_id;
    var p2Win = node.winner_id && node.winner_id === node.participant2_id;
    var isBye = node.is_bye;
    var nodeId = node.id || (roundIdx + '-' + matchIdx);
    var nodeJsonAttr = JSON.stringify(node).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

    // Live pulse indicator
    var liveDot = state === 'live'
      ? '<span class="absolute top-1 right-1 flex h-2 w-2"><span class="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span><span class="relative inline-flex rounded-full h-2 w-2 bg-emerald-500"></span></span>'
      : '';

    var defaultLogo = '/static/img/teams/default-logo.svg';
    var p1Logo = node.participant1_logo || '';
    var p2Logo = node.participant2_logo || '';
    var p1Name = _swissEsc(node.participant1_name || (isBye ? 'BYE' : 'TBD'));
    var p2Name = _swissEsc(node.participant2_name || 'TBD');
    var isTeam = typeof TOC_CONFIG !== 'undefined' && !TOC_CONFIG.isSolo;

    // Build logo or letter-avatar for each participant
    function teamAvatar(logo, name, hasId) {
      if (!isTeam || !hasId) return '';
      if (logo) {
        return '<img src="' + logo + '" alt="" class="w-5 h-5 rounded-full object-cover border border-dc-border/30 flex-shrink-0"'
          + ' data-fallback="hide-show-next">'
          + '<div class="w-5 h-5 rounded-full bg-theme-surface border border-theme-border items-center justify-center flex-shrink-0" style="display:none">'
          + '<span class="text-[8px] font-bold text-theme">' + (name || '?')[0].toUpperCase() + '</span></div>';
      }
      return '<div class="w-5 h-5 rounded-full bg-theme-surface border border-theme-border flex items-center justify-center flex-shrink-0">'
        + '<span class="text-[8px] font-bold text-theme">' + (name || '?')[0].toUpperCase() + '</span></div>';
    }
    var p1LogoHtml = teamAvatar(p1Logo, p1Name, node.participant1_id);
    var p2LogoHtml = teamAvatar(p2Logo, p2Name, node.participant2_id);

    // Series wins for BO3/BO5
    var bestOf = (m && m.best_of) ? m.best_of : 1;
    var rawGs = (m && m.game_scores) ? m.game_scores : [];
    if (typeof rawGs === 'string') { try { rawGs = JSON.parse(rawGs); } catch (_e) { rawGs = []; } }
    if (rawGs && typeof rawGs === 'object' && !Array.isArray(rawGs) && Array.isArray(rawGs.maps)) {
      rawGs = rawGs.maps.map(function(mp, i) {
        return { game: i+1, p1_score: mp.team1_rounds||0, p2_score: mp.team2_rounds||0, map_name: mp.map_name||'' };
      });
    }
    var gameScores = Array.isArray(rawGs) ? rawGs : [];
    var p1Wins = 0; var p2Wins = 0;
    gameScores.forEach(function(g) {
      if (g.p1_score > g.p2_score) p1Wins++; else if (g.p2_score > g.p1_score) p2Wins++;
    });
    var showSeries = bestOf > 1 && gameScores.length > 0;
    var p1Score = showSeries ? p1Wins : (m && m.participant1_score != null ? m.participant1_score : '\u2014');
    var p2Score = showSeries ? p2Wins : (m && m.participant2_score != null ? m.participant2_score : '\u2014');
    var boTag = bestOf > 1 ? '<span class="text-[8px] font-mono text-dc-text/40 ml-1">BO' + bestOf + '</span>' : '';

    // GF / GFR visual treatment
    var isGf  = !!node.is_gf;
    var isGfr = !!node.is_gf_reset;
    // GFR nodes have is_bye=true from backend but are conditional matches, not byes
    var byeClass    = (isBye && !isGfr) ? 'bracket-bye-card opacity-40' : '';
    var extraBorder = isGfr ? 'border-amber-500/40' : isGf ? 'border-amber-400/50' : '';
    // For GFR/GF show TBD with contextual labels (not 'BYE').
    // GF slot 2 is always the LB winner.  GF slot 1 is the WB winner.
    if (isGf) {
      if (!node.participant1_id) p1Name = '🏆 WB Winner';
      if (!node.participant2_id) p2Name = '🔴 LB Winner';
    }
    if (isGfr) {
      p1Name = esc(node.participant1_name || 'TBD');
      p2Name = esc(node.participant2_name || 'TBD');
    }
    var gfBanner  = isGf  ? '<div class="text-[8px] font-bold text-amber-400 uppercase tracking-widest text-center py-1 bg-amber-500/5 border-b border-amber-500/20">\uD83D\uDC51 Grand Finals</div>' : '';
    var gfrBanner = isGfr ? '<div class="text-[8px] font-bold text-amber-300/80 uppercase tracking-widest text-center py-1 bg-amber-500/[0.04] border-b border-amber-500/20">\u26A1 GF Reset \u00B7 If Needed</div>' : '';

    return '<div class="bracket-match-card relative bg-dc-bg border ' + sc + ' ' + extraBorder + ' rounded-lg overflow-hidden hover:border-dc-borderLight mx-2 my-1 cursor-pointer transition-colors ' + byeClass + '"'
      + ' data-node-id="' + nodeId + '" data-round="' + roundIdx + '" data-match="' + matchIdx + '"'
      + ' data-node="' + nodeJsonAttr + '">'
      + liveDot
      + gfBanner + gfrBanner
      + '<div class="flex items-center justify-between px-3 py-2 border-b border-dc-border/30 ' + (p1Win ? 'bg-emerald-500/[0.06]' : '') + '">'
      + '<div class="flex items-center gap-2 min-w-0 flex-1">' + p1LogoHtml
      + '<span class="text-xs ' + (p1Win ? 'text-white font-bold' : 'text-white/70') + ' truncate max-w-[120px]">' + p1Name + '</span></div>'
      + '<span class="text-xs font-mono font-bold ' + (p1Win ? 'text-emerald-400' : 'text-dc-text/50') + '">' + p1Score + boTag + '</span></div>'
      + '<div class="flex items-center justify-between px-3 py-2 ' + (p2Win ? 'bg-emerald-500/[0.06]' : '') + '">'
      + '<div class="flex items-center gap-2 min-w-0 flex-1">' + p2LogoHtml
      + '<span class="text-xs ' + (p2Win ? 'text-white font-bold' : 'text-white/70') + ' truncate max-w-[120px]">' + p2Name + '</span></div>'
      + '<span class="text-xs font-mono font-bold ' + (p2Win ? 'text-emerald-400' : 'text-dc-text/50') + '">' + p2Score + '</span></div></div>';
  }

  /* --- SVG bracket connector lines --------------------------- */
  function drawBracketConnectors(gridId) {
    var grid = document.getElementById(gridId);
    if (!grid) return;
    var oldSvg = grid.querySelector('svg.bracket-connectors');
    if (oldSvg) oldSvg.remove();
    var roundCols = grid.querySelectorAll('.bracket-round');
    if (roundCols.length < 2) return;

    var gridRect = grid.getBoundingClientRect();
    var svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.classList.add('bracket-connectors');
    svg.setAttribute('width', gridRect.width);
    svg.setAttribute('height', gridRect.height);
    svg.style.width = gridRect.width + 'px';
    svg.style.height = gridRect.height + 'px';

    for (var ri = 0; ri < roundCols.length - 1; ri++) {
      var curCards  = roundCols[ri].querySelectorAll('.bracket-match-card');
      var nextCards = roundCols[ri + 1].querySelectorAll('.bracket-match-card');
      for (var ni = 0; ni < nextCards.length; ni++) {
        var topCard  = curCards[ni * 2];
        var botCard  = curCards[ni * 2 + 1];
        var destCard = nextCards[ni];
        if (!destCard) continue;
        var destRect = destCard.getBoundingClientRect();
        var destY = destRect.top + destRect.height / 2 - gridRect.top;
        var destX = destRect.left - gridRect.left;
        if (topCard) {
          var r = topCard.getBoundingClientRect();
          drawConnector(svg, r.right - gridRect.left, r.top + r.height / 2 - gridRect.top, destX, destY);
        }
        if (botCard) {
          var r2 = botCard.getBoundingClientRect();
          drawConnector(svg, r2.right - gridRect.left, r2.top + r2.height / 2 - gridRect.top, destX, destY);
        }
      }
    }
    grid.prepend(svg);
  }

  function drawConnector(svg, x1, y1, x2, y2) {
    var midX = x1 + (x2 - x1) / 2;
    var path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    path.setAttribute('d', 'M ' + x1 + ' ' + y1 + ' H ' + midX + ' V ' + y2 + ' H ' + x2);
    path.setAttribute('stroke', 'rgba(255,255,255,0.15)');
    path.setAttribute('stroke-width', '1.5');
    path.setAttribute('fill', 'none');
    svg.appendChild(path);
  }

  /* --- Redraw connectors on window resize (debounced) -------- */
  var _resizeTimer = null;
  window.addEventListener('resize', function() {
    clearTimeout(_resizeTimer);
    _resizeTimer = setTimeout(function() {
      drawBracketConnectors('bracket-grid-winners');
      drawBracketConnectors('bracket-grid-losers');
      drawBracketConnectors('bracket-grid-main');
    }, 200);
  });

  /* --- Seeding editor ---------------------------------------- */
  function renderSeedList(nodes) {
    var container = document.querySelector('#seed-list');
    if (!container) return;
    var minRound = nodes.reduce(function(min, n) { return Math.min(min, n.round_number); }, 999);
    var round1 = nodes.filter(function(n) { return n.round_number === 1 || n.round_number === minRound; });
    var participants = [];
    var seen = {};
    round1.forEach(function(n) {
      [{ id: n.participant1_id, name: n.participant1_name, logo: n.participant1_logo || '' },
       { id: n.participant2_id, name: n.participant2_name, logo: n.participant2_logo || '' }].forEach(function(p) {
        if (p.id && !seen[p.id]) { seen[p.id] = true; participants.push(p); }
      });
    });

    var isTeam = typeof TOC_CONFIG !== 'undefined' && !TOC_CONFIG.isSolo;

    container.innerHTML = participants.map(function(p, i) {
      var logoHtml = '';
      if (isTeam) {
        if (p.logo) {
          logoHtml = '<img src="' + p.logo + '" alt="" class="w-6 h-6 rounded-full object-cover border border-dc-border/30 flex-shrink-0"'
            + ' data-fallback="hide-show-next">'
            + '<div class="w-6 h-6 rounded-full bg-theme-surface border border-theme-border items-center justify-center flex-shrink-0" style="display:none">'
            + '<span class="text-[9px] font-bold text-theme">' + esc((p.name || '?')[0].toUpperCase()) + '</span></div>';
        } else {
          logoHtml = '<div class="w-6 h-6 rounded-full bg-theme-surface border border-theme-border flex items-center justify-center flex-shrink-0">'
            + '<span class="text-[9px] font-bold text-theme">' + esc((p.name || '?')[0].toUpperCase()) + '</span></div>';
        }
      }
      return '<div class="flex items-center gap-3 bg-dc-bg border border-dc-border rounded-lg px-3 py-2 hover:border-dc-borderLight transition-colors cursor-move" data-reg-id="' + p.id + '" draggable="true">'
        + '<span class="w-6 h-6 rounded bg-dc-panel border border-dc-border flex items-center justify-center text-[10px] font-mono font-bold text-theme">' + (i + 1) + '</span>'
        + logoHtml
        + '<span class="text-xs text-dc-textBright font-semibold flex-1">' + esc(p.name || 'Unknown') + '</span>'
        + '<i data-lucide="grip-vertical" class="w-3 h-3 text-dc-text/20"></i></div>';
    }).join('');

    // Drag-and-drop
    var dragEl = null;
    container.querySelectorAll('[draggable]').forEach(function(el) {
      el.addEventListener('dragstart', function() { dragEl = el; el.classList.add('opacity-50'); });
      el.addEventListener('dragend', function() { if (dragEl) dragEl.classList.remove('opacity-50'); dragEl = null; });
      el.addEventListener('dragover', function(e) { e.preventDefault(); });
      el.addEventListener('drop', function(e) {
        e.preventDefault();
        if (dragEl && dragEl !== el) {
          var parent = el.parentNode;
          var children = Array.from(parent.children);
          var fromIdx = children.indexOf(dragEl);
          var toIdx = children.indexOf(el);
          if (fromIdx < toIdx) el.after(dragEl); else el.before(dragEl);
          parent.querySelectorAll('[data-reg-id]').forEach(function(row, i) {
            var badge = row.querySelector('span');
            if (badge) badge.textContent = i + 1;
          });
        }
      });
    });
    iconsRefresh();
  }

  async function saveSeedOrder() {
    var list = document.querySelector('#seed-list');
    if (!list) return;
    var seeds = Array.from(list.querySelectorAll('[data-reg-id]')).map(function(el, i) {
      return { registration_id: parseInt(el.dataset.regId), seed: i + 1 };
    });
    try {
      await API.put('brackets/seeds/', { seeds: seeds });
      toast('Seed order saved', 'success');
      refresh();
    } catch (e) { toast(parseError(e) || 'Failed to save seeds', 'error'); }
  }

  /* ================================================================
   *  BRACKET ACTIONS
   * ================================================================ */
  async function generate() {
    var fmt = (window.TOC_CONFIG || {}).tournamentFormat || '';
    var isRR = fmt === 'round_robin';
    var isBR = fmt === 'battle_royale';

    // Frontend guard: bracketData.exists is true for RR/BR when fixtures/lobbies exist
    if (bracketData && bracketData.exists) {
      var alreadyMsg = isRR ? 'Fixtures already generated. Reset them before regenerating.'
        : isBR ? 'Lobby sessions already generated. Reset them before regenerating.'
        : 'A bracket already exists. Reset it before generating a new one.';
      toast(alreadyMsg, 'error');
      return;
    }

    var title, message, confirmText, generatingMsg, doneMsg;
    if (isRR) {
      title = 'Generate Fixtures';
      message = 'All pairwise fixtures will be generated from confirmed registrations and the League Table will be created.';
      confirmText = 'Generate Fixtures';
      generatingMsg = 'Generating fixtures…';
      doneMsg = 'Fixtures generated!';
    } else if (isBR) {
      title = 'Generate Lobby Sessions';
      message = 'Lobby sessions will be created based on your saved Configure settings (default 4). All teams play in every lobby; you enter scores per session.';
      confirmText = 'Generate Lobbies';
      generatingMsg = 'Generating lobby sessions…';
      doneMsg = 'Lobbies generated!';
    } else if (fmt === 'swiss') {
      title = 'Generate Round 1';
      message = 'Round 1 pairings will be generated from confirmed registrations. You will not be able to edit seeding afterward without resetting.';
      confirmText = 'Generate Round 1';
      generatingMsg = 'Generating round 1…';
      doneMsg = 'Round 1 generated!';
    } else {
      title = 'Generate Bracket';
      message = 'A bracket will be generated from the current confirmed registrations. You will not be able to edit seeding afterward without resetting.';
      confirmText = 'Generate Bracket';
      generatingMsg = 'Generating bracket…';
      doneMsg = 'Bracket generated';
    }

    TOC.dangerConfirm({
      title: title,
      message: message,
      confirmText: confirmText,
      variant: 'warning',
      onConfirm: async function () {
        var btn = document.querySelector('#btn-bracket-generate') || document.querySelector('[onclick*="generate()"]');
        var restore = withSpinner(btn);
        try {
          toast(generatingMsg, 'info');
          await API.post('brackets/generate/');
          toast(doneMsg, 'success');
          refresh({ force: true });
        } catch (e) {
          toast(parseError(e), 'error');
        } finally {
          restore();
        }
      },
    });
  }

  async function resetBracket() {
    var fmt = (window.TOC_CONFIG || {}).tournamentFormat || '';
    var isRR = fmt === 'round_robin';
    var isBR = fmt === 'battle_royale';
    var nonBracketFmt = isRR || isBR;

    // For RR/BR, exists is signalled via bracketData.is_round_robin.
    var hasContent = nonBracketFmt
      ? !!(bracketData && bracketData.is_round_robin && bracketData.exists)
      : !!(bracketData && bracketData.exists);

    if (!hasContent) {
      var noContentMsg = isRR ? 'No fixtures to reset.'
        : isBR ? 'No lobby sessions to reset.'
        : 'No bracket to reset.';
      toast(noContentMsg, 'error');
      return;
    }

    var title, message;
    if (isRR) {
      title = 'Reset Fixtures';
      message = 'This will permanently delete all generated fixtures and the League Table. Participant standings will be wiped. This cannot be undone.';
    } else if (isBR) {
      title = 'Reset Lobby Sessions';
      message = 'This will permanently delete all lobby sessions, score entries, and the leaderboard. Match results will be wiped. This cannot be undone.';
    } else {
      title = 'Reset Bracket';
      message = 'This will permanently delete the current bracket, all matches, and all match data. This action CANNOT be undone.';
    }

    var confirmed = await showTypedConfirmation(title, message, 'RESET');
    if (!confirmed) return;

    var btn = document.querySelector('#btn-bracket-reset');
    var restore = withSpinner(btn);
    try {
      await API.post('brackets/reset/');
      toast(isRR ? 'Fixtures reset' : isBR ? 'Lobby sessions reset' : 'Bracket reset', 'info');
      refresh();
      restore();
      return;
    } catch (e) {
      // Safety-gate response from backend — handle structured error codes.
      var code     = e && e.payload && e.payload.code;
      var details  = (e && e.payload && e.payload.details) || {};
      restore();

      if (code === 'tournament_finalized') {
        toast(
          'This tournament is already completed. Reset is permanently locked. Archive and clone the tournament instead.',
          'error'
        );
        return;
      }

      if (code === 'force_requires_admin') {
        toast(
          'This tournament has played matches. Only a platform admin can override this.',
          'error'
        );
        return;
      }

      if (code === 'fixtures_in_progress') {
        // Stage 2: ask for admin force-confirm
        var dirtyN = parseInt(details.dirty_count || 0, 10);
        var totalN = parseInt(details.total_matches || 0, 10);
        var sample = Array.isArray(details.sample_states)
          ? details.sample_states.map(function(s){ return s[0] + '×' + s[1]; }).join(', ')
          : '';
        var dangerMsg =
          '⚠️  ' + dirtyN + ' of ' + totalN + ' matches have already been played or are in progress' +
          (sample ? ' (' + sample + ')' : '') + '.\n\n' +
          'Force-resetting will permanently destroy ALL match results, scores, ' +
          'and standings. This is an admin override and is logged.\n\n' +
          'Only proceed if a platform admin has explicitly authorised it.';
        var forceConfirmed = await showTypedConfirmation(
          'Admin Force Reset',
          dangerMsg,
          'FORCE-RESET'
        );
        if (!forceConfirmed) return;

        var btn2 = document.querySelector('#btn-bracket-reset');
        var restore2 = withSpinner(btn2);
        try {
          await API.post('brackets/reset/', { force: true });
          toast(isRR ? 'Fixtures force-reset by admin.' : isBR ? 'Lobby sessions force-reset by admin.' : 'Bracket force-reset by admin.', 'info');
          refresh();
        } catch (e2) {
          var code2 = e2 && e2.payload && e2.payload.code;
          if (code2 === 'force_requires_admin') {
            toast('Force reset rejected — your account does not have platform-admin permission.', 'error');
          } else {
            toast(parseError(e2), 'error');
          }
        } finally { restore2(); }
        return;
      }

      // Generic error path
      toast(parseError(e), 'error');
    }
  }

  async function publish() {
    if (!bracketData || !bracketData.exists) {
      toast('No bracket to publish.', 'error');
      return;
    }
    if (bracketData.bracket && bracketData.bracket.is_finalized) {
      toast('Bracket is already published.', 'error');
      return;
    }
    TOC.dangerConfirm({
      title: 'Publish Bracket',
      message: 'The bracket will become visible to all participants and the public. Changes will require a reset.',
      confirmText: 'Publish Bracket',
      variant: 'warning',
      onConfirm: async function () {
        var btn = document.querySelector('#btn-bracket-publish') || document.querySelector('[onclick*="publish"]');
        var restore = withSpinner(btn);
        try {
          await API.post('brackets/publish/');
          toast('Bracket published', 'success');
          refresh();
        } catch (e) { toast(parseError(e), 'error'); }
        finally { restore(); }
      },
    });
  }

  /* ================================================================
   *  PUBLIC BRACKET SHARING
   * ================================================================ */
  function shareBracket() {
    // Reuse module-level slug from window.TOC?.slug (defined at top of IIFE)
    const origin = window.location.origin;
    const publicUrl = `${origin}/tournaments/${slug}/bracket/`;
    const embedCode = `<iframe src="${publicUrl}" width="100%" height="700" frameborder="0" allowfullscreen style="border:none;border-radius:12px;"></iframe>`;

    const html = `
      <div class="p-6 space-y-5">
        <div class="flex items-center gap-3">
          <div class="w-10 h-10 rounded-xl bg-theme/10 border border-theme/20 flex items-center justify-center">
            <i data-lucide="share-2" class="w-5 h-5 text-theme"></i>
          </div>
          <div>
            <h3 class="font-display font-black text-lg text-white">Share Bracket</h3>
            <p class="text-[10px] text-dc-text font-mono">Public link & embed code — no login required</p>
          </div>
        </div>

        <div class="space-y-4">
          <div class="space-y-2">
            <label class="text-[10px] font-bold text-dc-text uppercase tracking-widest">Public Bracket Link</label>
            <div class="flex gap-2">
              <input type="text" value="${publicUrl}" readonly
                class="flex-1 bg-dc-base border border-dc-border rounded-lg px-3 py-2 text-xs font-mono text-dc-textBright outline-none focus:border-theme/50"
                data-click="this.select">
              <button data-click-copy="${publicUrl}"
                class="px-4 py-2 bg-theme text-dc-bg text-xs font-bold rounded-lg hover:opacity-90 transition-opacity flex items-center gap-1.5">
                <i data-lucide="copy" class="w-3.5 h-3.5"></i> Copy
              </button>
              <a href="${publicUrl}" target="_blank"
                class="px-4 py-2 bg-dc-panel border border-dc-border text-dc-textBright text-xs font-bold rounded-lg hover:bg-white/5 transition-colors flex items-center gap-1.5">
                <i data-lucide="external-link" class="w-3.5 h-3.5"></i> Open
              </a>
            </div>
          </div>

          <div class="space-y-2">
            <label class="text-[10px] font-bold text-dc-text uppercase tracking-widest">Embed Code (iframe)</label>
            <div class="flex gap-2">
              <textarea id="bracket-share-embed" readonly rows="3"
                class="flex-1 bg-dc-base border border-dc-border rounded-lg px-3 py-2 text-xs font-mono text-dc-text outline-none focus:border-theme/50 resize-none"
                data-click="this.select">${embedCode}</textarea>
              <button data-click="__copySelector" data-click-args="[&quot;#bracket-share-embed&quot;]"
                class="px-4 py-2 bg-dc-panel border border-dc-border text-dc-textBright text-xs font-bold rounded-lg hover:bg-white/5 transition-colors flex items-center gap-1.5 self-start">
                <i data-lucide="copy" class="w-3.5 h-3.5"></i> Copy
              </button>
            </div>
          </div>

          <div class="bg-dc-panel/50 border border-dc-border/50 rounded-xl p-4 text-xs text-dc-text">
            <i data-lucide="info" class="w-3.5 h-3.5 inline-block text-dc-info mr-1 align-[-3px]"></i>
            The public bracket view is accessible to everyone without login.
            It shows the bracket in read-only mode with live match results.
          </div>
        </div>

        <div class="flex justify-end">
          <button data-click="TOC.brackets.closeOverlay" data-click-args="[&quot;bracket-share-overlay&quot;]" class="px-4 py-2 bg-dc-panel border border-dc-border text-dc-text text-xs font-bold rounded-lg hover:bg-white/5 transition-colors">
            Close
          </button>
        </div>
      </div>`;

    showOverlay('bracket-share-overlay', html);
    if (typeof lucide !== 'undefined') {
      try { lucide.createIcons(); } catch (_) {}
    }
  }

  /* ================================================================
   *  GROUP STAGE ACTIONS
   * ================================================================ */
  function renderTieNotices(group) {
    return (group.unresolved_ties || []).map(function (tie, tieIndex) {
      var options = tie.map(function (_, i) { return '<option value="' + (i + 1) + '">' + (i + 1) + '</option>'; }).join('');
      var rows = tie.map(function (p) {
        return '<label class="flex items-center justify-between gap-3 py-1 text-xs text-dc-textBright"><span class="truncate">' + escapeTieText(p.name) + '</span>'
          + '<select data-tie-player="' + p.participant_id + '" class="bg-dc-bg border border-dc-border rounded-md px-2 py-2 text-white text-xs"><option value="">Place</option>' + options + '</select></label>';
      }).join('');
      var key = group.id + '-' + tieIndex;
      return '<div class="border-t border-amber-500/30 bg-amber-500/5 px-4 py-3" data-tie="' + key + '">'
        + '<p class="text-xs font-bold text-amber-300">Tie to resolve before the playoffs</p>'
        + '<p class="text-[11px] text-dc-text mt-1 mb-2">Level on points, goal difference, goals scored and head-to-head. Play a deciding match or apply your published rule, then record the order (1 = higher).</p>'
        + rows
        + '<input data-tie-reason maxlength="500" placeholder="How it was decided, e.g. deciding match 2-1" class="w-full mt-2 bg-dc-bg border border-dc-border rounded-md px-2 py-2 text-white text-xs">'
        + '<button data-click="TOC.brackets.resolveTie" data-click-args="[&quot;' + key + '&quot;]" class="w-full mt-2 min-h-[44px] bg-theme text-dc-bg text-xs font-bold rounded-lg">Record decision</button></div>';
    }).join('');
  }

  // Names are typed by players: never place one into markup unescaped.
  function esc(value) {
    return escapeTieText(value).replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function escapeTieText(value) {
    var node = document.createElement('div');
    node.textContent = String(value == null ? '' : value);
    return node.innerHTML;
  }

  async function resolveTie(key) {
    var box = document.querySelector('[data-tie="' + key + '"]');
    if (!box) return;
    var picks = Array.prototype.map.call(box.querySelectorAll('[data-tie-player]'), function (el) {
      return { id: Number(el.getAttribute('data-tie-player')), place: Number(el.value) };
    });
    var places = picks.map(function (p) { return p.place; });
    if (places.some(function (place, i) { return !place || places.indexOf(place) !== i; })) {
      toast('Give every tied player a different place.', 'error');
      return;
    }
    picks.sort(function (a, b) { return a.place - b.place; });
    try {
      await API.post('groups/resolve-tie/', {
        group_id: key.split('-')[0],
        order: picks.map(function (p) { return p.id; }),
        reason: box.querySelector('[data-tie-reason]').value,
      });
      toast('Tie resolved and recorded', 'success');
      await refreshGroups();
    } catch (e) { toast(parseError(e), 'error'); }
  }

  async function refreshGroups() {
    try {
      var data = await API.get('groups/');
      groupsData = data;
      renderGroupsView(data);
      updateGroupButtons();
    } catch (e) { console.error('[brackets] groups error', e); }
  }

  async function recalcStandings() {
    try {
      toast('Recalculating standings\u2026', 'info');
      await API.get('groups/standings/');
      await refreshGroups();
      toast('Standings updated', 'success');
    } catch (e) { toast('Failed to recalculate standings', 'error'); }
  }

  /* ================================================================
   *  FORMAT CONFIG MODAL — dispatches per-format
   *  Reads/writes tournament.config['format_options'] via the
   *  /brackets/format-config/ endpoint.
   * ================================================================ */
  async function openFormatConfig() {
    var fmt = (window.TOC_CONFIG || {}).tournamentFormat || '';

    // Pre-fill from saved config (single GET for all formats)
    var saved = {};
    try {
      var resp = await API.get('brackets/format-config/');
      saved = (resp && resp.format_options) || {};
    } catch (e) { saved = {}; }

    if (fmt === 'swiss')         return _openSwissConfig(saved);
    if (fmt === 'round_robin')   return _openRRConfig(saved);
    if (fmt === 'battle_royale') return _openBRConfig(saved);

    toast('Format configuration is not yet available for this tournament format.', 'info');
  }

  /* Battle Royale config modal */
  function _openBRConfig(saved) {
    var lobbiesCount = parseInt(saved.lobbies_per_match_day || 4, 10) || 4;
    var advance      = parseInt(saved.advancement_count || 16, 10) || 16;
    var matrix       = saved.scoring_matrix || {};
    var killPts      = parseInt(matrix.kill_points || 1, 10) || 1;
    var screenshotRequired = saved.is_screenshot_required === true;
    var placementPts = matrix.placement_points || {
      '1':15, '2':12, '3':10, '4':8, '5':6, '6':4, '7':2, '8':1,
    };

    // Build placement-points grid (top 10 positions)
    var placementHtml = '';
    for (var pos = 1; pos <= 10; pos++) {
      var val = placementPts[String(pos)] != null ? placementPts[String(pos)] : 0;
      placementHtml += '<div class="flex items-center gap-2">'
        + '<span class="w-8 text-[10px] font-mono text-dc-text">#' + pos + '</span>'
        + '<input type="number" min="0" data-fc-placement="' + pos + '" value="' + val + '" class="flex-1 bg-dc-bg border border-dc-border rounded-md px-2 py-1 text-white text-xs" />'
        + '</div>';
    }

    var html = '<div class="p-6 space-y-5 max-w-lg max-h-[80vh] overflow-y-auto">'
      + '<div>'
      + '<h3 class="font-display font-black text-lg text-white">Battle Royale Settings</h3>'
      + '<p class="text-[10px] text-dc-text mt-0.5 font-mono uppercase tracking-widest">Saved options apply to the next Generate Lobbies call.</p>'
      + '</div>'

      // Lobbies per match day
      + '<div>'
      + '<label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Lobby Sessions to Create</label>'
      + '<input id="fc-lobbies" type="number" value="' + lobbiesCount + '" min="1" max="50" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2 text-white text-xs focus:border-theme outline-none">'
      + '<p class="text-[10px] text-dc-text mt-1">Number of lobby/map sessions to generate up-front (e.g. 4 maps × phase). All teams play in every session.</p>'
      + '</div>'

      // Advancement
      + '<div>'
      + '<label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Top N Advance to Next Phase</label>'
      + '<input id="fc-advance" type="number" value="' + advance + '" min="1" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2 text-white text-xs focus:border-theme outline-none">'
      + '</div>'

      // Kill points
      + '<div>'
      + '<label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Points per Kill</label>'
      + '<input id="fc-kill-pts" type="number" value="' + killPts + '" min="0" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2 text-white text-xs focus:border-theme outline-none">'
      + '</div>'

      // Placement points table
      + '<div>'
      + '<label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-2">Placement Points (Top 10)</label>'
      + '<div class="space-y-2 bg-dc-bg/30 border border-dc-border/30 rounded-lg p-3">' + placementHtml + '</div>'
      + '<p class="text-[10px] text-dc-text mt-1">Finishes outside the top 10 score 0 placement points (kills only).</p>'
      + '</div>'

      // Screenshot enforcement (AI extraction)
      + '<div>'
      + '<label class="flex items-center gap-2 cursor-pointer select-none">'
      + '<input id="fc-screenshot-required" type="checkbox" ' + (screenshotRequired ? 'checked' : '') + ' class="rounded border-dc-border bg-dc-bg text-theme">'
      + '<span class="text-xs font-bold text-white uppercase tracking-widest">Require screenshot for score entry</span>'
      + '</label>'
      + '<p class="text-[10px] text-dc-text mt-1 ml-6">When enabled, organizers must upload a result screenshot. The system reads placements + kills automatically; admin reviews before submitting.</p>'
      + '</div>'

      + '<div class="flex gap-2 pt-2">'
      + '<button data-click="TOC.brackets.confirmFormatConfig" class="flex-1 py-2.5 bg-theme text-dc-bg text-xs font-black uppercase tracking-widest rounded-lg hover:opacity-90 transition-opacity">Save Settings</button>'
      + '<button data-click="TOC.brackets.closeFormatConfig" class="px-4 py-2.5 bg-dc-bg border border-dc-border text-dc-text text-xs font-bold uppercase tracking-widest rounded-lg hover:text-white transition-colors">Cancel</button>'
      + '</div>'
      + '</div>';

    showOverlay('format-config-overlay', html);
  }

  /* Swiss-specific config modal */
  function _openSwissConfig(saved) {
    var totalRounds = parseInt(saved.total_rounds || 0, 10) || 0; // 0 = auto (ceil(log2(n)))
    var dropAfter   = parseInt(saved.drop_after_losses || 0, 10) || 0; // 0 = no auto-drop
    var tieRules    = Array.isArray(saved.tiebreaker_rules) && saved.tiebreaker_rules.length
      ? saved.tiebreaker_rules
      : ['wins', 'buchholz', 'sonneborn_berger', 'opponent_avg'];

    var TIE_OPTIONS = [
      { key: 'wins',              label: 'Wins' },
      { key: 'buchholz',          label: 'Buchholz (sum of opponent wins)' },
      { key: 'sonneborn_berger',  label: 'Sonneborn-Berger' },
      { key: 'opponent_avg',      label: 'Average Opponent Score' },
      { key: 'head_to_head',      label: 'Head-to-Head' },
      { key: 'cumulative',        label: 'Cumulative Score' },
    ];
    var tieHtml = TIE_OPTIONS.map(function(t) {
      var checked = tieRules.indexOf(t.key) !== -1 ? 'checked' : '';
      var order   = tieRules.indexOf(t.key);
      var orderBadge = order >= 0
        ? '<span class="ml-2 text-[9px] text-theme font-mono">#' + (order + 1) + '</span>'
        : '';
      return '<label class="flex items-center gap-2 px-2 py-1.5 rounded hover:bg-dc-bg/40 cursor-pointer">'
        + '<input type="checkbox" class="fc-tie" data-key="' + t.key + '" ' + checked + ' />'
        + '<span class="text-xs text-white">' + t.label + '</span>'
        + orderBadge
        + '</label>';
    }).join('');

    var html = '<div class="p-6 space-y-5 max-w-lg">'
      + '<div>'
      + '<h3 class="font-display font-black text-lg text-white">Swiss Settings</h3>'
      + '<p class="text-[10px] text-dc-text mt-0.5 font-mono uppercase tracking-widest">Saved options apply to the next Generate Round 1 call.</p>'
      + '</div>'

      // Total rounds
      + '<div>'
      + '<label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Total Rounds</label>'
      + '<input id="fc-total-rounds" type="number" value="' + totalRounds + '" min="0" max="20" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2 text-white text-xs focus:border-theme outline-none">'
      + '<p class="text-[10px] text-dc-text mt-1">Set to <strong class="text-white">0</strong> for automatic ceil(log2(participants)). Override only if you want a fixed-length event.</p>'
      + '</div>'

      // Drop-after-losses
      + '<div>'
      + '<label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Eliminate after N Losses</label>'
      + '<input id="fc-drop-after" type="number" value="' + dropAfter + '" min="0" max="10" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2 text-white text-xs focus:border-theme outline-none">'
      + '<p class="text-[10px] text-dc-text mt-1">Set to <strong class="text-white">0</strong> to keep all participants until end (classic Swiss). Set to <strong class="text-white">3</strong> for FACEIT-style "3 losses → out".</p>'
      + '</div>'

      // Tiebreakers
      + '<div>'
      + '<label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Tiebreaker Order</label>'
      + '<p class="text-[10px] text-dc-text mb-2">Checked rules apply in the order shown (#1 first).</p>'
      + '<div class="space-y-1 bg-dc-bg/30 border border-dc-border/30 rounded-lg p-2">' + tieHtml + '</div>'
      + '</div>'

      + '<div class="flex gap-2 pt-2">'
      + '<button data-click="TOC.brackets.confirmFormatConfig" data-fc-format="swiss" class="flex-1 py-2.5 bg-theme text-dc-bg text-xs font-black uppercase tracking-widest rounded-lg hover:opacity-90 transition-opacity">Save Settings</button>'
      + '<button data-click="TOC.brackets.closeFormatConfig" class="px-4 py-2.5 bg-dc-bg border border-dc-border text-dc-text text-xs font-bold uppercase tracking-widest rounded-lg hover:text-white transition-colors">Cancel</button>'
      + '</div>'
      + '</div>';

    showOverlay('format-config-overlay', html);
  }

  /* Round Robin config modal — original implementation */
  function _openRRConfig(saved) {

    var rounds        = parseInt(saved.rounds || 1, 10);
    var advance       = parseInt(saved.advancement_count || 1, 10);
    var matchFormat   = saved.match_format || 'bo1';
    var pts           = saved.points_system || { win: 3, draw: 1, loss: 0 };
    var tieRules      = Array.isArray(saved.tiebreaker_rules) && saved.tiebreaker_rules.length
      ? saved.tiebreaker_rules
      : ['points', 'wins', 'goal_difference', 'goals_for'];

    // Build tiebreaker checkboxes
    var TIE_OPTIONS = [
      { key: 'points',           label: 'Points' },
      { key: 'wins',             label: 'Wins' },
      { key: 'head_to_head',     label: 'Head-to-Head' },
      { key: 'goal_difference',  label: 'Goal/Score Difference' },
      { key: 'goals_for',        label: 'Goals/Score For' },
      { key: 'round_difference', label: 'Round Difference' },
      { key: 'kill_difference',  label: 'Kill Difference' },
    ];
    var tieHtml = TIE_OPTIONS.map(function(t, idx) {
      var checked = tieRules.indexOf(t.key) !== -1 ? 'checked' : '';
      var order = tieRules.indexOf(t.key);
      var orderBadge = order >= 0
        ? '<span class="ml-2 text-[9px] text-theme font-mono">#' + (order + 1) + '</span>'
        : '';
      return '<label class="flex items-center gap-2 px-2 py-1.5 rounded hover:bg-dc-bg/40 cursor-pointer">'
        + '<input type="checkbox" class="fc-tie" data-key="' + t.key + '" ' + checked + ' />'
        + '<span class="text-xs text-white">' + t.label + '</span>'
        + orderBadge
        + '</label>';
    }).join('');

    var html = '<div class="p-6 space-y-5 max-w-lg">'
      + '<div>'
      + '<h3 class="font-display font-black text-lg text-white">Round Robin Settings</h3>'
      + '<p class="text-[10px] text-dc-text mt-0.5 font-mono uppercase tracking-widest">Saved options apply to the next Generate Fixtures call.</p>'
      + '</div>'

      // Rounds
      + '<div>'
      + '<label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Round-Robin Cycles</label>'
      + '<select id="fc-rounds" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2 text-white text-xs focus:border-theme outline-none">'
      + '<option value="1"' + (rounds === 1 ? ' selected' : '') + '>Single Round Robin (each pair plays once)</option>'
      + '<option value="2"' + (rounds === 2 ? ' selected' : '') + '>Double Round Robin (home + away)</option>'
      + '</select>'
      + '</div>'

      // Advancement
      + '<div>'
      + '<label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Top N Advance to Next Stage</label>'
      + '<input id="fc-advance" type="number" value="' + advance + '" min="1" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2 text-white text-xs focus:border-theme outline-none">'
      + '<p class="text-[10px] text-dc-text mt-1">Number of top-ranked participants who qualify for the next stage / are declared champion (set to 1 for a single winner).</p>'
      + '</div>'

      // Match format
      + '<div>'
      + '<label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Default Match Format</label>'
      + '<select id="fc-match-format" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2 text-white text-xs focus:border-theme outline-none">'
      + '<option value="bo1"' + (matchFormat === 'bo1' ? ' selected' : '') + '>Best of 1</option>'
      + '<option value="bo3"' + (matchFormat === 'bo3' ? ' selected' : '') + '>Best of 3</option>'
      + '<option value="bo5"' + (matchFormat === 'bo5' ? ' selected' : '') + '>Best of 5</option>'
      + '</select>'
      + '</div>'

      // Points system
      + '<div>'
      + '<label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Points System</label>'
      + '<div class="grid grid-cols-3 gap-2">'
      + '<div><label class="block text-[9px] text-dc-text mb-1">Win</label>'
      + '<input id="fc-pts-win" type="number" value="' + (pts.win == null ? 3 : pts.win) + '" class="w-full bg-dc-bg border border-dc-border rounded-lg px-2 py-1.5 text-white text-xs"></div>'
      + '<div><label class="block text-[9px] text-dc-text mb-1">Draw</label>'
      + '<input id="fc-pts-draw" type="number" value="' + (pts.draw == null ? 1 : pts.draw) + '" class="w-full bg-dc-bg border border-dc-border rounded-lg px-2 py-1.5 text-white text-xs"></div>'
      + '<div><label class="block text-[9px] text-dc-text mb-1">Loss</label>'
      + '<input id="fc-pts-loss" type="number" value="' + (pts.loss == null ? 0 : pts.loss) + '" class="w-full bg-dc-bg border border-dc-border rounded-lg px-2 py-1.5 text-white text-xs"></div>'
      + '</div>'
      + '</div>'

      // Tiebreakers
      + '<div>'
      + '<label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Tiebreaker Order</label>'
      + '<p class="text-[10px] text-dc-text mb-2">Checked rules apply in the order shown (#1 first). Uncheck to disable.</p>'
      + '<div class="space-y-1 bg-dc-bg/30 border border-dc-border/30 rounded-lg p-2">' + tieHtml + '</div>'
      + '</div>'

      + '<div class="flex gap-2 pt-2">'
      + '<button data-click="TOC.brackets.confirmFormatConfig" class="flex-1 py-2.5 bg-theme text-dc-bg text-xs font-black uppercase tracking-widest rounded-lg hover:opacity-90 transition-opacity">Save Settings</button>'
      + '<button data-click="TOC.brackets.closeFormatConfig" class="px-4 py-2.5 bg-dc-bg border border-dc-border text-dc-text text-xs font-bold uppercase tracking-widest rounded-lg hover:text-white transition-colors">Cancel</button>'
      + '</div>'
      + '</div>';

    showOverlay('format-config-overlay', html);
  }

  function closeFormatConfig() {
    closeOverlay('format-config-overlay');
  }

  async function confirmFormatConfig() {
    var fmt = (window.TOC_CONFIG || {}).tournamentFormat || '';
    try {
      // Tiebreaker rules — preserve checkbox DOM order (shared across formats)
      var tieRules = Array.from(document.querySelectorAll('.fc-tie:checked'))
        .map(function(el){ return el.dataset.key; })
        .filter(Boolean);

      var payload;
      if (fmt === 'swiss') {
        var totalRounds  = document.querySelector('#fc-total-rounds');
        var dropAfter    = document.querySelector('#fc-drop-after');
        if (!tieRules.length) tieRules = ['wins', 'buchholz'];
        payload = {
          total_rounds:      parseInt(totalRounds ? totalRounds.value : 0, 10) || 0,
          drop_after_losses: parseInt(dropAfter ? dropAfter.value : 0, 10) || 0,
          tiebreaker_rules:  tieRules,
        };
      } else if (fmt === 'battle_royale') {
        var lobbiesI = document.querySelector('#fc-lobbies');
        var advI     = document.querySelector('#fc-advance');
        var killPtsI = document.querySelector('#fc-kill-pts');
        var screenshotI = document.querySelector('#fc-screenshot-required');
        var placementPts = {};
        Array.from(document.querySelectorAll('[data-fc-placement]')).forEach(function(el){
          var pos = el.dataset.fcPlacement;
          var v = parseInt(el.value, 10);
          if (!Number.isNaN(v)) placementPts[pos] = v;
        });
        payload = {
          lobbies_per_match_day:  parseInt(lobbiesI ? lobbiesI.value : 4, 10) || 4,
          advancement_count:      parseInt(advI ? advI.value : 16, 10) || 16,
          is_screenshot_required: !!(screenshotI && screenshotI.checked),
          scoring_matrix: {
            kill_points:      parseInt(killPtsI ? killPtsI.value : 1, 10) || 1,
            placement_points: placementPts,
          },
        };
      } else {
        // Round Robin (default branch)
        var rounds      = document.querySelector('#fc-rounds');
        var advance     = document.querySelector('#fc-advance');
        var matchFormat = document.querySelector('#fc-match-format');
        var winI        = document.querySelector('#fc-pts-win');
        var drawI       = document.querySelector('#fc-pts-draw');
        var lossI       = document.querySelector('#fc-pts-loss');
        if (!tieRules.length) tieRules = ['points', 'wins'];
        payload = {
          rounds:            parseInt(rounds ? rounds.value : 1, 10) || 1,
          advancement_count: parseInt(advance ? advance.value : 1, 10) || 1,
          match_format:      matchFormat ? matchFormat.value : 'bo1',
          points_system: {
            win:  parseInt(winI  ? winI.value  : 3, 10),
            draw: parseInt(drawI ? drawI.value : 1, 10),
            loss: parseInt(lossI ? lossI.value : 0, 10),
          },
          tiebreaker_rules: tieRules,
        };
      }

      await API.post('brackets/format-config/', payload);
      toast(
        fmt === 'swiss'
          ? 'Settings saved. Next Generate Round 1 will use these.'
          : 'Settings saved. Next Generate Fixtures will use these.',
        'success'
      );
      closeOverlay('format-config-overlay');
    } catch (e) { toast(parseError(e), 'error'); }
  }

  function openGroupConfig() {
    return openFormatAdvisor('group_playoff');
  }

  function _detectGameGenre(meta) {
    var cat = String(meta.game_category || window.TOC_CONFIG?.gameCategory || '').toLowerCase();
    var slugG = String(meta.game_slug || window.TOC_CONFIG?.gameSlug || '').toLowerCase();
    var nameG = String(meta.game_name || window.TOC_CONFIG?.gameName || '').toLowerCase();
    var hay = cat + ' ' + slugG + ' ' + nameG;
    if (/battle.?royale|pubg|free.?fire|apex|warzone|fortnite|bgmi/.test(hay)) return 'battle_royale';
    if (/sports|football|efootball|fifa|fc.?2[4-9]|pes|nba|rocket/.test(hay)) return 'sports';
    if (/fps|moba|valorant|cs2|csgo|counter|dota|mlbb|mobile.?legends|league|lol|codm/.test(hay)) return 'fps_moba';
    return 'classic';
  }

  function _buildAdvisorRecommendations(meta, overrideCount) {
    var count = Number(overrideCount || meta.confirmed_count || window.TOC_CONFIG?.confirmedCount || 0) || Number(meta.max_participants || 16) || 16;
    var genre = _detectGameGenre(meta);
    var unit = (window.TOC_CONFIG || {}).isSolo ? 'players' : 'teams';
    var recs = [];

    // ── Sports / Football (eFootball, EA FC, FIFA) ──
    if (count >= 18 && count <= 22) {
      recs.push({
        id: 'kickoff_20',
        cats: ['recommended', 'sports'],
        genreFit: genre === 'sports',
        badge: genre === 'sports' ? ('Best for ' + count + ' ' + unit) : 'Balanced 20-Slot Cup',
        title: '4×5 Groups → Playoff + Direct QF',
        sub: '4 groups of 5 · 1st Direct QF, 2nd–3rd Playoff (P1–P4) · 51 matches',
        format: 'group_playoff', mode: 'playoff_cross_group',
        groups: 4, size: 5, adv: 3, rr: 1,
        stages: ['4×5 Groups (40)', 'Playoff P1–P4 (4)', 'QF · SF · Final (7)'],
      });
    }
    if (count >= 16 && count <= 20) {
      recs.push({
        id: 'cl_6x3_sc',
        cats: ['recommended', 'sports'],
        genreFit: genre === 'sports',
        badge: '3-Stage + Second Chance',
        title: '6×3 Groups → Second Chance → R16',
        sub: 'Top 2 direct + 6 third-place Second Chance group → 16-player bracket',
        format: 'group_playoff', mode: 'play_in_second_chance',
        groups: 6, size: 3, adv: 2, rr: 1,
        stages: ['6×3 Groups (18)', 'Second Chance (15)', 'R16 to Final (15)'],
      });
    }

    // Dynamic Group + Knockout auto-sized to ANY participant count
    var gCount = count >= 28 ? 8 : (count >= 12 ? 4 : 2);
    var gSize = Math.max(3, Math.ceil(count / gCount));
    var gAdv = gSize >= 4 ? 2 : 1;
    var gMatches = gCount * ((gSize * (gSize - 1)) / 2);
    var koSlots = gCount * gAdv;
    var koMatches = Math.max(1, koSlots - 1);
    recs.push({
      id: 'groups_std',
      cats: ['recommended', 'sports', 'fps_moba'],
      genreFit: genre === 'sports' || genre === 'fps_moba',
      badge: genre === 'fps_moba' ? 'GSL / Group Stage + Playoffs' : 'Dynamic Cup (' + count + ' ' + unit + ')',
      title: gCount + ' Groups × ' + gSize + ' → Top ' + gAdv + ' Knockout',
      sub: (gMatches + koMatches) + ' total matches · Auto-sized for ' + count + ' ' + unit,
      format: 'group_playoff', mode: 'standard',
      groups: gCount, size: gSize, adv: gAdv, rr: 1,
      stages: [gCount + '×' + gSize + ' Groups (' + gMatches + ')', 'Knockout Top ' + koSlots + ' (' + koMatches + ')'],
    });

    // ── Tactical FPS & MOBA (Valorant, CS2, Dota 2, MLBB) ──
    recs.push({
      id: 'double_elim',
      cats: ['recommended', 'fps_moba', 'classic'],
      genreFit: genre === 'fps_moba',
      badge: genre === 'fps_moba' ? ('Pro ' + (meta.game_name || 'Esports') + ' Standard') : 'Upper + Lower Bracket',
      title: 'Double Elimination Championship',
      sub: count + ' ' + unit + ' · ~' + Math.max(2, count * 2 - 2) + ' matches · Two losses to eliminate',
      format: 'double_elimination', mode: 'standard',
      groups: 0, size: 0, adv: 0, rr: 1,
      stages: ['Upper Bracket', 'Lower Bracket', 'Grand Final'],
    });

    recs.push({
      id: 'swiss',
      cats: ['recommended', 'fps_moba', 'sports'],
      genreFit: genre === 'fps_moba',
      badge: genre === 'fps_moba' ? 'Major / Worlds Swiss Format' : 'Skill-Matched Rounds',
      title: 'Swiss System League',
      sub: Math.min(7, Math.max(3, Math.ceil(Math.log2(Math.max(4, count))))) + ' rounds · Equal-record pairings for ' + count + ' ' + unit,
      format: 'swiss', mode: 'standard',
      groups: 0, size: 0, adv: 0, rr: 1,
      stages: ['Dynamic W-L Pairings', 'Buchholz Tiebreakers'],
    });

    // ── Battle Royale (PUBG Mobile, Free Fire, Apex) ──
    var brLobbies = count > 20 ? Math.ceil(count / 16) : 1;
    recs.push({
      id: 'br_lobbies',
      cats: [genre === 'battle_royale' ? 'recommended' : 'battle_royale', 'battle_royale'],
      genreFit: genre === 'battle_royale',
      badge: genre === 'battle_royale' ? 'Best for Battle Royale' : 'Battle Royale Points',
      title: brLobbies > 1 ? (brLobbies + '-Lobby Qualifiers → Finals') : 'Lobby Points Championship Series',
      sub: count + ' ' + unit + ' · Placement + Kills scoring across 4–6 drops',
      format: 'battle_royale', mode: 'standard',
      groups: 0, size: 0, adv: 0, rr: 1,
      stages: [brLobbies > 1 ? (brLobbies + ' Qualifier Lobbies') : '4–6 Drop Series', 'Cumulative Points Table', 'Finals Crown'],
    });

    // ── Classic Fast & League Formats ──
    recs.push({
      id: 'single_elim',
      cats: ['recommended', 'fps_moba', 'sports', 'classic'],
      genreFit: false,
      badge: 'Fastest (1 Session)',
      title: 'Single Elimination Knockout',
      sub: count + ' ' + unit + ' · ' + Math.max(1, count - 1) + ' matches · Instant bracket with auto-byes',
      format: 'single_elimination', mode: 'standard',
      groups: 0, size: 0, adv: 0, rr: 1,
      stages: ['Opening Round (Byes)', 'QF · SF · Final'],
    });

    recs.push({
      id: 'round_robin',
      cats: ['sports', 'classic'],
      genreFit: count <= 10,
      badge: count <= 10 ? 'Best for Small League' : 'Full League',
      title: count <= 8 ? 'Home & Away Round-Robin League' : 'Single Round-Robin League',
      sub: 'Everyone plays everyone · ' + ((count * (count - 1)) / 2) + ' matches',
      format: 'round_robin', mode: 'standard',
      groups: 0, size: 0, adv: 0, rr: count <= 8 ? 2 : 1,
      stages: ['Full League Table', 'Points & Goal Diff'],
    });

    // Sort genre-fit presets first
    recs.sort(function(a, b) { return (b.genreFit ? 1 : 0) - (a.genreFit ? 1 : 0); });
    return recs;
  }

  function _renderAdvisorRoadmapHtml(stateObj) {
    var stages = [];
    if (stateObj.format === 'group_playoff') {
      var ng = Math.max(2, Number(stateObj.groups) || 4);
      var gs = Math.max(2, Number(stateObj.size) || 5);
      var adv = Math.max(1, Number(stateObj.adv) || 2);
      var rrMult = stateObj.rr === 2 ? 2 : 1;
      var s1 = ng * ((gs * (gs - 1)) / 2) * rrMult;
      if (stateObj.mode === 'playoff_cross_group') {
        stages = [
          { step: 'Stage 1', name: ng + '×' + gs + ' Group Stage', detail: s1 + ' matches · 1st Direct QF · 2nd–3rd Playoff' },
          { step: 'Stage 2', name: 'Playoff Round (P1–P4)', detail: '4 cross-group matches · 4th–5th eliminated' },
          { step: 'Stage 3', name: 'QF → SF → Grand Final', detail: '7 elimination matches · 51 total matches' },
        ];
      } else if (stateObj.mode === 'play_in_second_chance') {
        var scMatches = (ng * (ng - 1)) / 2;
        var koTotal = ng * 2 + 4;
        stages = [
          { step: 'Stage 1', name: ng + '×' + gs + ' Group Stage', detail: s1 + ' matches · Top 2 direct' },
          { step: 'Stage 2', name: 'Second Chance Group', detail: scMatches + ' matches · #3 teams play fresh table' },
          { step: 'Stage 3', name: 'Knockout (' + koTotal + ')', detail: (koTotal - 1) + ' matches to Champion' },
        ];
      } else {
        var advTot = ng * adv;
        stages = [
          { step: 'Stage 1', name: ng + '×' + gs + ' Group Stage', detail: s1 + ' matches · Top ' + adv + ' per group qualify' },
          { step: 'Stage 2', name: 'Knockout (' + advTot + ')', detail: Math.max(1, advTot - 1) + ' elimination matches to Champion' },
        ];
      }
    } else if (stateObj.format === 'single_elimination') {
      stages = [
        { step: 'Stage 1', name: 'Single Elimination Bracket', detail: 'Auto-byes to power-of-2 · Lose once = eliminated' },
        { step: 'Stage 2', name: 'Grand Final', detail: '1 Champion · Fastest schedule' },
      ];
    } else if (stateObj.format === 'double_elimination') {
      stages = [
        { step: 'Stage 1', name: 'Upper & Lower Brackets', detail: 'Two losses to be eliminated · Fair recovery' },
        { step: 'Stage 2', name: 'Grand Final', detail: 'Upper Winner vs Lower Winner' },
      ];
    } else if (stateObj.format === 'swiss') {
      stages = [
        { step: 'Stage 1', name: 'Swiss Rounds', detail: 'Players face opponents with matching W-L record' },
        { step: 'Stage 2', name: 'Standings Crown', detail: 'Buchholz & head-to-head tiebreakers' },
      ];
    } else if (stateObj.format === 'round_robin') {
      stages = [
        { step: 'Stage 1', name: 'Full League Table', detail: 'Every participant plays every other participant' },
        { step: 'Stage 2', name: 'Final Table', detail: 'Highest points wins championship' },
      ];
    } else {
      stages = [
        { step: 'Stage 1', name: 'Lobby Drop Series', detail: 'Multi-lobby placement + elimination points' },
        { step: 'Stage 2', name: 'Aggregate Leaderboard', detail: 'Highest series score wins' },
      ];
    }
    return '<div class="toc-fmt-roadmap">'
      + stages.map(function(st, i) {
          return (i > 0 ? '<span class="toc-fmt-arrow" aria-hidden="true">&rarr;</span>' : '')
            + '<div class="toc-fmt-stage"><small>' + st.step + '</small><strong>' + st.name + '</strong><span>' + st.detail + '</span></div>';
        }).join('')
      + '</div>';
  }

  async function openFormatAdvisor(preferredFormat) {
    var meta = {};
    try {
      meta = await API.get('brackets/format-config/');
    } catch (e) { meta = {}; }

    var curFmt = preferredFormat || meta.tournament_format || (window.TOC_CONFIG || {}).tournamentFormat || 'group_playoff';
    var curMode = meta.playoff_cross_group ? 'playoff_cross_group' : (meta.play_in_enabled ? 'play_in_second_chance' : 'standard');
    var gs = meta.group_stage || {};
    var gCur = groupsData && groupsData.stage ? groupsData.stage : {};
    var stateObj = {
      format: curFmt,
      mode: curMode,
      groups: Number(gs.num_groups || gCur.num_groups || 4) || 4,
      size: Number(gs.group_size || gCur.group_size || 5) || 5,
      adv: Number(gs.advancement_count || gCur.advancement_count_per_group || (curMode === 'playoff_cross_group' ? 3 : 2)) || 2,
      rr: (gs.format || gCur.format) === 'double_round_robin' ? 2 : 1,
    };

    var recs = _buildAdvisorRecommendations(meta);
    var gameLabel = meta.game_name || (window.TOC_CONFIG || {}).gameName || 'Game';
    var countLabel = (meta.confirmed_count || (window.TOC_CONFIG || {}).confirmedCount || 0) + ' confirmed ' + ((window.TOC_CONFIG || {}).isSolo ? 'players' : 'teams');
    var locked = !!meta.format_locked;
    var activeCat = 'recommended';

    function renderRecCards(catKey) {
      var list = catKey === 'all' ? recs : recs.filter(function(r) { return (r.cats || []).indexOf(catKey) !== -1; });
      if (!list.length) list = recs;
      return list.map(function(r) {
        var active = r.format === stateObj.format && (r.format !== 'group_playoff' || r.mode === stateObj.mode);
        return '<button type="button" class="toc-fmt-rec' + (active ? ' is-active' : '') + '" data-fmt-rec="' + esc(r.id) + '">'
          + '<span class="toc-fmt-badge">' + esc(r.badge) + '</span>'
          + '<strong>' + esc(r.title) + '</strong>'
          + '<span class="toc-fmt-sub">' + esc(r.sub) + '</span>'
          + '<div class="toc-fmt-tags">' + r.stages.map(function(s) { return '<span>' + esc(s) + '</span>'; }).join('') + '</div>'
          + '</button>';
      }).join('');
    }

    var catTabsHtml = [
      ['recommended', 'Recommended for ' + gameLabel],
      ['sports', 'Sports & Football'],
      ['fps_moba', 'FPS & MOBA'],
      ['battle_royale', 'Battle Royale'],
      ['all', 'All Formats'],
    ].map(function(pair) {
      return '<button type="button" class="toc-fmt-cat-btn' + (pair[0] === activeCat ? ' is-active' : '') + '" data-fmt-cat="' + pair[0] + '">' + esc(pair[1]) + '</button>';
    }).join('');

    var html = '<div class="toc-fmt-modal">'
      + '<div class="toc-fmt-head">'
      + '<div><p class="toc-fmt-eyebrow">' + esc(gameLabel) + ' · ' + esc(countLabel) + '</p>'
      + '<h3 class="toc-fmt-title">Tournament Format Advisor &amp; Setup</h3></div>'
      + '<button type="button" data-click="TOC.brackets.closeOverlay" data-click-args="[&quot;group-config-overlay&quot;]" class="toc-sched-btn">Close</button>'
      + '</div>'
      + (locked ? '<div class="toc-fmt-lock-note">Draws, brackets, or matches already exist. Reset active stages in TOC before switching primary tournament format.</div>' : '')
      + '<div class="toc-fmt-cats">' + catTabsHtml + '</div>'
      + '<div id="toc-fmt-recs-host" class="toc-fmt-recs">' + renderRecCards(activeCat) + '</div>'
      + '<div class="toc-fmt-sec-label">Live Tournament Roadmap Preview</div>'
      + '<div id="toc-fmt-roadmap-host">' + _renderAdvisorRoadmapHtml(stateObj) + '</div>'
      + '<div id="toc-fmt-group-fields" class="toc-fmt-fields' + (stateObj.format === 'group_playoff' ? '' : ' hidden') + '">'
      + '<div><label>Groups</label><input id="fa-groups" type="number" min="2" max="32" value="' + stateObj.groups + '"></div>'
      + '<div><label>Players / Group</label><input id="fa-size" type="number" min="2" max="16" value="' + stateObj.size + '"></div>'
      + '<div><label>Advance / Group</label><input id="fa-adv" type="number" min="1" max="16" value="' + stateObj.adv + '"></div>'
      + '<div><label>Group Matches</label><select id="fa-rr"><option value="round_robin"' + (stateObj.rr === 1 ? ' selected' : '') + '>Single RR</option><option value="double_round_robin"' + (stateObj.rr === 2 ? ' selected' : '') + '>Double RR</option></select></div>'
      + '<div style="grid-column:1/-1"><label>Qualification Mode</label><select id="fa-mode">'
      + '<option value="playoff_cross_group"' + (stateObj.mode === 'playoff_cross_group' ? ' selected' : '') + '>1st Direct QF + 2nd &amp; 3rd Cross-Group Playoff (P1–P4)</option>'
      + '<option value="play_in_second_chance"' + (stateObj.mode === 'play_in_second_chance' ? ' selected' : '') + '>Top N Direct + Second Chance Group Stage</option>'
      + '<option value="standard"' + (stateObj.mode === 'standard' ? ' selected' : '') + '>Standard Group Top N Direct Knockout</option>'
      + '</select></div>'
      + '</div>'
      + '<div class="toc-fmt-foot">'
      + '<button type="button" data-click="TOC.brackets.closeOverlay" data-click-args="[&quot;group-config-overlay&quot;]" class="toc-sched-btn">Cancel</button>'
      + '<button type="button" id="fa-save-btn" class="toc-sched-btn toc-sched-btn--accent px-5 py-2.5 text-xs"' + (locked ? ' disabled' : '') + '>Apply Format &amp; Save</button>'
      + '</div></div>';

    showOverlay('group-config-overlay', html, { maxWidthClass: 'max-w-4xl max-h-[90vh] overflow-y-auto' });
    var root = document.getElementById('group-config-overlay');
    if (!root) return;

    function syncPreview() {
      var roadHost = root.querySelector('#toc-fmt-roadmap-host');
      var gpBox = root.querySelector('#toc-fmt-group-fields');
      if (gpBox) gpBox.classList.toggle('hidden', stateObj.format !== 'group_playoff');
      if (roadHost) roadHost.innerHTML = _renderAdvisorRoadmapHtml(stateObj);
      root.querySelectorAll('[data-fmt-rec]').forEach(function(btn) {
        var r = recs.find(function(x) { return x.id === btn.dataset.fmtRec; });
        var active = r && r.format === stateObj.format && (r.format !== 'group_playoff' || r.mode === stateObj.mode);
        btn.classList.toggle('is-active', !!active);
      });
    }

    function bindRecClicks() {
      root.querySelectorAll('[data-fmt-rec]').forEach(function(btn) {
        btn.addEventListener('click', function() {
          var r = recs.find(function(x) { return x.id === btn.dataset.fmtRec; });
          if (!r) return;
          stateObj.format = r.format;
          stateObj.mode = r.mode;
          if (r.format === 'group_playoff') {
            stateObj.groups = r.groups;
            stateObj.size = r.size;
            stateObj.adv = r.adv;
            stateObj.rr = r.rr;
            root.querySelector('#fa-groups').value = r.groups;
            root.querySelector('#fa-size').value = r.size;
            root.querySelector('#fa-adv').value = r.adv;
            root.querySelector('#fa-rr').value = r.rr === 2 ? 'double_round_robin' : 'round_robin';
            root.querySelector('#fa-mode').value = r.mode;
          }
          syncPreview();
        });
      });
    }
    bindRecClicks();

    root.querySelectorAll('[data-fmt-cat]').forEach(function(catBtn) {
      catBtn.addEventListener('click', function() {
        activeCat = catBtn.dataset.fmtCat || 'recommended';
        root.querySelectorAll('[data-fmt-cat]').forEach(function(b) {
          b.classList.toggle('is-active', b.dataset.fmtCat === activeCat);
        });
        var recsHost = root.querySelector('#toc-fmt-recs-host');
        if (recsHost) {
          recsHost.innerHTML = renderRecCards(activeCat);
          bindRecClicks();
        }
      });
    });

    ['#fa-groups', '#fa-size', '#fa-adv', '#fa-rr', '#fa-mode'].forEach(function(sel) {
      var inp = root.querySelector(sel);
      if (!inp) return;
      inp.addEventListener('input', function() {
        stateObj.groups = parseInt(root.querySelector('#fa-groups').value, 10) || 4;
        stateObj.size = parseInt(root.querySelector('#fa-size').value, 10) || 4;
        stateObj.adv = parseInt(root.querySelector('#fa-adv').value, 10) || 2;
        stateObj.rr = root.querySelector('#fa-rr').value === 'double_round_robin' ? 2 : 1;
        stateObj.mode = root.querySelector('#fa-mode').value || 'standard';
        syncPreview();
      });
    });

    var saveBtn = root.querySelector('#fa-save-btn');
    if (saveBtn) {
      saveBtn.addEventListener('click', async function() {
        saveBtn.disabled = true;
        try {
          var body = {
            tournament_format: stateObj.format,
            group_playoff_mode: stateObj.mode,
          };
          if (stateObj.format === 'group_playoff') {
            body.group_config = {
              num_groups: stateObj.groups,
              group_size: stateObj.size,
              advancement_count: stateObj.adv,
              format: stateObj.rr === 2 ? 'double_round_robin' : 'round_robin',
            };
          }
          var res = await API.post('brackets/format-config/', body);
          toast('Tournament format saved', 'success');
          closeOverlay('group-config-overlay');
          if (res && res.format_switched) {
            window.location.hash = 'brackets';
            window.location.reload();
          } else {
            refresh({ force: true, useCache: false });
          }
        } catch (err) {
          toast(parseError(err), 'error');
          saveBtn.disabled = false;
        }
      });
    }
  }

  async function confirmGroupConfig() {
    try {
      var numGroups = document.querySelector('#gc-num-groups');
      var groupSize = document.querySelector('#gc-group-size');
      var gcFormat  = document.querySelector('#gc-format');
      var gcAdvance = document.querySelector('#gc-advance');
      await API.post('groups/configure/', {
        num_groups: parseInt(numGroups ? numGroups.value : 4) || 4,
        group_size: parseInt(groupSize ? groupSize.value : 4) || 4,
        format: gcFormat ? gcFormat.value : 'round_robin',
        advancement_count: parseInt(gcAdvance ? gcAdvance.value : 2) || 2,
      });
      toast('Groups configured', 'success');
      closeOverlay('group-config-overlay');
      refreshGroups();
    } catch (e) { toast(parseError(e), 'error'); }
  }

  async function drawGroups() {
    // Frontend guard — backend also guards
    var stageState = (groupsData && groupsData.stage) ? groupsData.stage.state : 'pending';
    if (stageState === 'active' || stageState === 'completed') {
      toast('Groups already drawn. Reset first to re-draw.', 'error');
      return;
    }
    TOC.dangerConfirm({
      title: 'Execute Group Draw',
      message: 'Participants will be randomly assigned to groups. You can reset and re-draw if needed.',
      confirmText: 'Draw Groups',
      variant: 'warning',
      onConfirm: async function () {
        try {
          var notifyParticipants = window.confirm('Do you want to notify all participants via email/app that the group draw is complete?');
          await API.post('groups/draw/', {
            method: 'random',
            notify_participants: notifyParticipants,
            force_email: notifyParticipants,
          });
          toast('Groups drawn successfully', 'success');
          if (notifyParticipants) {
            toast('Participants were notified via app/email.', 'info');
          }
          toast('Next step: generate round-robin matches for each group.', 'info');
          refreshGroups();
        } catch (e) { toast(parseError(e), 'error'); }
      },
    });
  }

  async function resetGroups() {
    var confirmed = await showTypedConfirmation(
      'Reset Group Draw',
      'This will clear all group standings and match data, returning groups to pending state. This action CANNOT be undone.',
      'RESET'
    );
    if (!confirmed) return;
    var btn = document.querySelector('#btn-group-reset') || document.querySelector('[onclick*="resetGroups"]');
    var restore = withSpinner(btn);
    try {
      await API.post('groups/reset/');
      toast('Group draw reset', 'info');
      refreshGroups();
    } catch (e) { toast(parseError(e), 'error'); }
    finally { restore(); }
  }

  function generateGroupMatches() {
    if (!areGroupsDrawn(groupsData)) {
      toast('Draw groups first, then generate matches.', 'error');
      return;
    }

    var stats = getGroupMatchStats(groupsData);
    var rounds = (groupsData && groupsData.stage && groupsData.stage.format === 'double_round_robin') ? 2 : 1;
    var formatLabel = rounds === 2 ? 'double round-robin' : 'round-robin';
    var hasExisting = stats.total > 0;

    TOC.dangerConfirm({
      title: hasExisting ? 'Re-Generate Group Matches' : 'Generate Group Matches',
      message: hasExisting
        ? 'Existing group-stage matches will be replaced with a fresh ' + formatLabel + ' schedule for every group. Continue?'
        : 'This will create all ' + formatLabel + ' matches for every group based on the current draw.',
      confirmText: hasExisting ? 'Re-Generate Matches' : 'Generate Matches',
      variant: 'warning',
      onConfirm: async function () {
        var btn = document.querySelector('#btn-group-generate-matches') || document.querySelector('[onclick*="generateGroupMatches"]');
        var restore = withSpinner(btn);
        try {
          toast(hasExisting ? 'Re-generating group matches…' : 'Generating group matches…', 'info');
          var payload = { rounds: rounds };
          if (hasExisting) payload.allow_regenerate = true;
          var data = await API.post('groups/generate-matches/', payload);
          var generated = (data && data.generated_matches) ? data.generated_matches : 0;
          toast((generated ? generated + ' group matches generated.' : 'Group matches generated.') + ' Review Schedule to confirm kickoff times.', 'success');
          await refresh();
          if (window.TOC && window.TOC.matches && typeof window.TOC.matches.refresh === 'function') {
            window.TOC.matches.refresh({ force: true, silent: true });
          }
          if (activeSubTab === 'schedule') {
            await refreshSchedule();
          }
        } catch (e) {
          toast(parseError(e), 'error');
        } finally {
          restore();
        }
      },
    });
  }

  function generatePlayoffs() {
    TOC.dangerConfirm({
      title: 'Generate Playoff Bracket',
      message: 'The playoff bracket will be seeded from current group standings. This will lock in group stage results.',
      confirmText: 'Generate Playoffs',
      variant: 'warning',
      onConfirm: async function () {
        var btn = document.querySelector('[onclick*="generatePlayoffs"]');
        var restore = withSpinner(btn);
        try {
          toast('Generating playoff bracket…', 'info');
          var seedingMethod = (groupsData && groupsData.playoff_cross_group) ? 'playoff_cross_group' : 'group_standings';
          await API.post('brackets/generate/', { seeding_method: seedingMethod });
          toast('Playoff bracket generated!', 'success');
          switchSubTab('bracket');
          refresh();
        } catch (e) {
          toast(parseError(e), 'error');
        } finally {
          restore();
        }
      },
    });
  }

  function startLiveDraw() {
    window.open('/tournaments/' + slug + '/draw/director/', '_blank');
  }

  function buildGroupToKnockoutSeeding(groups, advancePerGroup) {
    if (groupsData && groupsData.playoff_cross_group && groups && groups.length >= 4) {
      return [
        { p1Label: 'P1: A2', p2Label: 'B3 → QF3' },
        { p1Label: 'P2: B2', p2Label: 'A3 → QF4' },
        { p1Label: 'P3: C2', p2Label: 'D3 → QF1' },
        { p1Label: 'P4: D2', p2Label: 'C3 → QF2' },
        { p1Label: 'QF1: A1', p2Label: 'Winner P3' },
        { p1Label: 'QF2: B1', p2Label: 'Winner P4' },
        { p1Label: 'QF3: C1', p2Label: 'Winner P1' },
        { p1Label: 'QF4: D1', p2Label: 'Winner P2' },
      ];
    }
    var pairs = [];
    for (var i = 0; i < groups.length; i += 2) {
      var gA = groups[i]; var gB = groups[i + 1];
      if (!gB) break;
      var aL = (gA.name || '').replace('Group ', '');
      var bL = (gB.name || '').replace('Group ', '');
      pairs.push({ p1Label: aL + '1', p2Label: bL + '2' });
      if (advancePerGroup >= 2) pairs.push({ p1Label: bL + '1', p2Label: aL + '2' });
    }
    return pairs;
  }

  /* ================================================================
   *  SCHEDULE VIEW — Sprint 29
   * ================================================================ */
  async function refreshSchedule(options) {
    var opts = options || {};
    var force = opts.force === true;
    var useCache = opts.useCache === true;

    if (!force && useCache && hasFreshScheduleCache() && scheduleData) {
      renderScheduleView(scheduleData);
      return scheduleData;
    }

    if (_scheduleInflight && !force) return _scheduleInflight;

    var requestId = ++_scheduleRequestId;
    _scheduleInflight = (async function() {
      try {
        var data = await API.get('schedule/');
        if (requestId !== _scheduleRequestId) return scheduleData || data;
        scheduleData = data;
        _scheduleLastFetchedAt = Date.now();
        renderScheduleView(data);
        return data;
      } catch (e) {
        if (requestId !== _scheduleRequestId) return scheduleData;
        console.error('[brackets] schedule error', e);
        var c = getBracketsScheduleContainer();
        if (c) c.innerHTML = '<p class="text-dc-text text-center py-12">Failed to load schedule.</p>';
        return scheduleData;
      } finally {
        if (requestId === _scheduleRequestId) {
          _scheduleInflight = null;
        }
      }
    })();

    return _scheduleInflight;
  }

  function renderScheduleView(data) {
    var container = getBracketsScheduleContainer();
    if (!container) return;

    var matches = data && data.matches ? data.matches : [];
    var conflicts = data && data.conflicts ? data.conflicts : [];
    var summary = data && data.summary ? data.summary : {};
    var context = data && data.context ? data.context : {};

    if (!matches.length) {
      var emptyTitle = 'No Matches Scheduled';
      var emptyDesc = 'Generate a bracket first, then auto-schedule or manually set match times.';
      var actionHtml = '';
      if (context.has_groups) {
        emptyTitle = 'Group Matches Not Generated';
        emptyDesc = 'Groups are configured, but no group-stage matches exist yet. Go to Group Stage and generate round-robin matches first.';
        actionHtml = '<button data-click="TOC.brackets.switchSubTab" data-click-args="[&quot;groups&quot;]" class="px-4 py-2 bg-theme/15 border border-theme/30 text-theme text-xs font-bold rounded-lg hover:bg-theme/20 transition-colors">Go to Group Stage</button>';
      }
      container.innerHTML = '<div class="flex flex-col items-center justify-center py-20 text-center">'
        + '<div class="w-16 h-16 rounded-2xl bg-dc-panel border border-dc-border flex items-center justify-center mb-5">'
        + '<i data-lucide="calendar" class="w-8 h-8 text-dc-text/30"></i></div>'
        + '<h3 class="text-lg font-bold text-white mb-2">' + emptyTitle + '</h3>'
        + '<p class="text-sm text-dc-text max-w-sm mb-6">' + emptyDesc + '</p>'
        + actionHtml
        + '</div>';
      iconsRefresh();
      return;
    }

    // Summary stats
    var statsHtml = '<div class="grid grid-cols-2 md:grid-cols-4 gap-3 mb-6">';
    var statItems = [
      { label: 'Total', value: summary.total_matches || matches.length, icon: 'hash' },
      { label: 'Scheduled', value: summary.scheduled || matches.filter(function(m) { return m.scheduled_time; }).length, icon: 'calendar' },
      { label: 'Completed', value: summary.completed || matches.filter(function(m) { return m.state === 'completed'; }).length, icon: 'check-circle' },
      { label: 'Conflicts', value: conflicts.length, icon: 'alert-triangle' },
    ];
    statItems.forEach(function(s) {
      var isConflict = s.label === 'Conflicts' && s.value > 0;
      statsHtml += '<div class="glass-box rounded-xl p-4 border border-dc-border' + (isConflict ? ' border-dc-danger/30 bg-dc-danger/[0.03]' : '') + '">'
        + '<div class="flex items-center gap-2 mb-1"><i data-lucide="' + s.icon + '" class="w-3.5 h-3.5 ' + (isConflict ? 'text-dc-danger' : 'text-dc-text/40') + '"></i>'
        + '<span class="text-[9px] font-bold text-dc-text uppercase tracking-widest">' + s.label + '</span></div>'
        + '<p class="text-xl font-mono font-black ' + (isConflict ? 'text-dc-danger' : 'text-white') + '">' + s.value + '</p></div>';
    });
    statsHtml += '</div>';

    // Conflicts warning
    var conflictHtml = '';
    if (conflicts.length > 0) {
      conflictHtml = '<div class="mb-6 p-4 glass-box rounded-xl border border-dc-danger/20 bg-dc-danger/[0.03]">'
        + '<div class="flex items-center gap-2 mb-2"><i data-lucide="alert-triangle" class="w-4 h-4 text-dc-danger"></i>'
        + '<span class="text-xs font-bold text-dc-danger uppercase tracking-widest">Schedule Conflicts</span></div>'
        + '<div class="space-y-1">' + conflicts.slice(0, 5).map(function(c) {
          return '<p class="text-[10px] text-dc-text">Match #' + c.match_a + ' overlaps with Match #' + c.match_b
            + ' <span class="text-dc-text/40">(participant ' + c.participant_id + ')</span></p>';
        }).join('') + (conflicts.length > 5 ? '<p class="text-[10px] text-dc-text/50">\u2026and ' + (conflicts.length - 5) + ' more</p>' : '') + '</div></div>';
    }

    // Group by stage first, then by day within each stage
    var currentStage = (data && data.current_stage) || (window.TOC_CONFIG || {}).currentStage || '';
    var stageOrder = currentStage === 'knockout_stage' ? ['knockout', 'group_stage'] : ['group_stage', 'knockout'];
    var byStage = { knockout: [], group_stage: [] };
    matches.forEach(function(m) {
      var stage = m.stage || 'group_stage';
      if (!byStage[stage]) byStage[stage] = [];
      byStage[stage].push(m);
    });

    var stageLabels = { knockout: 'Knockout Stage', group_stage: 'Group Stage' };
    var stageIcons = { knockout: 'trophy', group_stage: 'users' };

    var tableHtml = stageOrder.map(function(stageKey) {
      var stageMatches = byStage[stageKey] || [];
      if (!stageMatches.length) return '';

      var isCurrentStage = (stageKey === 'knockout' && currentStage === 'knockout_stage') || (stageKey === 'group_stage' && currentStage === 'group_stage');
      var isHistorical = !isCurrentStage && stageMatches.every(function(m) { return m.state === 'cancelled' || m.state === 'completed' || m.state === 'forfeit'; });

      // Group by day within stage
      var byDay = {};
      stageMatches.forEach(function(m) {
        var day = m.scheduled_time ? new Date(m.scheduled_time).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' }) : 'Unscheduled';
        if (!byDay[day]) byDay[day] = [];
        byDay[day].push(m);
      });

      var stageHeader = '<div class="flex items-center gap-2 mb-3 mt-4 first:mt-0">'
        + '<i data-lucide="' + (stageIcons[stageKey] || 'swords') + '" class="w-4 h-4 ' + (isCurrentStage ? 'text-theme' : 'text-dc-text/30') + '"></i>'
        + '<span class="text-xs font-black uppercase tracking-widest ' + (isCurrentStage ? 'text-theme' : 'text-dc-text/40') + '">' + (stageLabels[stageKey] || stageKey) + '</span>'
        + (isCurrentStage ? '<span class="text-[8px] font-bold bg-theme/15 text-theme border border-theme/20 px-2 py-0.5 rounded-full uppercase">Current</span>' : '')
        + (isHistorical ? '<span class="text-[8px] font-bold bg-dc-bg text-dc-text/40 border border-dc-border px-2 py-0.5 rounded-full uppercase">Historical</span>' : '')
        + '<span class="text-[9px] text-dc-text/30 ml-auto">' + stageMatches.length + ' match' + (stageMatches.length !== 1 ? 'es' : '') + '</span></div>';

      var dayHtml = Object.keys(byDay).map(function(day) {
        var dayMatches = byDay[day];
        var rows = dayMatches.map(function(m) {
          var sc = stateColors[m.state] || stateColors.scheduled;
          var time = m.scheduled_time ? new Date(m.scheduled_time).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '\u2014';
          var roundLabel = m.bracket_round_label || ('R' + (m.round_number || '\u2014'));
          return '<tr class="border-b border-dc-border/10 hover:bg-white/[0.02] transition-colors' + (isHistorical ? ' opacity-50' : '') + '">'
            + '<td class="py-2.5 px-3 text-[10px] font-mono text-dc-text/60">' + time + '</td>'
            + '<td class="py-2.5 px-3 text-[10px] font-mono text-dc-text/40">' + roundLabel + ' M' + (m.match_number || '\u2014') + '</td>'
            + '<td class="py-2.5 px-3 text-xs text-white/80 font-medium">' + esc(m.participant1_name || 'TBD') + '</td>'
            + '<td class="py-2.5 px-1 text-center text-dc-text/20 text-[10px]">vs</td>'
            + '<td class="py-2.5 px-3 text-xs text-white/80 font-medium">' + esc(m.participant2_name || 'TBD') + '</td>'
            + '<td class="py-2.5 px-3 text-center"><span class="text-[9px] font-bold uppercase px-2 py-0.5 rounded-full border ' + sc + '">' + (m.state || 'scheduled') + '</span></td>'
            + '<td class="py-2.5 px-3 text-center font-mono text-xs text-white/60">'
            + (m.participant1_score != null ? m.participant1_score + ' - ' + m.participant2_score : '\u2014') + '</td></tr>';
        }).join('');

        return '<div class="mb-4"><div class="text-[10px] font-bold text-dc-text/50 uppercase tracking-widest mb-2 px-1">' + day + '</div>'
          + '<div class="glass-box rounded-xl overflow-hidden border border-dc-border' + (isHistorical ? ' border-dc-border/50' : '') + '">'
          + '<table class="w-full text-[10px]"><thead><tr class="text-dc-text/60 border-b border-dc-border/30 bg-dc-panel/20">'
          + '<th class="text-left py-2 px-3 w-16">Time</th><th class="text-left py-2 px-3 w-20">Round</th>'
          + '<th class="text-left py-2 px-3">Home</th><th class="w-6"></th><th class="text-left py-2 px-3">Away</th>'
          + '<th class="text-center py-2 px-3 w-20">Status</th><th class="text-center py-2 px-3 w-16">Score</th>'
          + '</tr></thead><tbody>' + rows + '</tbody></table></div></div>';
      }).join('');

      return stageHeader + dayHtml;
    }).filter(Boolean).join('<div class="border-t border-dc-border/20 my-4"></div>');

    container.innerHTML = statsHtml + conflictHtml + tableHtml;
    iconsRefresh();
  }

  /* ================================================================
   *  PIPELINES VIEW
   * ================================================================ */
  function renderPipelinesView(list) {
    var container = document.querySelector('#pipelines-content');
    if (!container) return;

    if (!list || !list.length) {
      container.innerHTML = '<div class="flex flex-col items-center justify-center py-20 text-center">'
        + '<div class="w-16 h-16 rounded-2xl bg-dc-panel border border-dc-border flex items-center justify-center mb-5">'
        + '<i data-lucide="git-merge" class="w-8 h-8 text-dc-text/30"></i></div>'
        + '<h3 class="text-lg font-bold text-white mb-2">No Pipelines Configured</h3>'
        + '<p class="text-sm text-dc-text max-w-sm mb-6">Create qualifier pipelines to define multi-stage tournament paths.</p></div>';
      iconsRefresh();
      return;
    }

    container.innerHTML = list.map(function(p) {
      var stages = (p.stages || []).map(function(s, i) {
        return '<span class="text-[10px] bg-dc-bg border border-dc-border rounded-lg px-2.5 py-1 text-white/70 font-medium">' + esc(s.name) + '</span>'
          + (i < (p.stages || []).length - 1 ? '<i data-lucide="arrow-right" class="w-3 h-3 text-dc-text/20"></i>' : '');
      }).join('');
      return '<div class="glass-box rounded-xl p-5 border border-dc-border hover:border-dc-borderLight transition-colors group">'
        + '<div class="flex items-start justify-between mb-3"><div>'
        + '<h4 class="text-sm font-bold text-white">' + esc(p.name) + '</h4>'
        + '<span class="text-[9px] font-bold uppercase text-dc-text tracking-wider">' + p.status + '</span></div>'
        + '<button data-click="TOC.brackets.deletePipeline" data-click-args="[&quot;' + p.id + '&quot;]" class="opacity-0 group-hover:opacity-100 transition-opacity w-7 h-7 rounded-lg bg-red-500/10 text-red-400 flex items-center justify-center hover:bg-red-500/20">'
        + '<i data-lucide="trash-2" class="w-3.5 h-3.5"></i></button></div>'
        + (p.description ? '<p class="text-xs text-dc-text mb-3">' + p.description + '</p>' : '')
        + '<div class="flex items-center gap-1.5 flex-wrap">' + stages + '</div></div>';
    }).join('');
    iconsRefresh();
  }

  async function refreshPipelines() {
    try {
      var data = await API.get('pipelines/');
      renderPipelinesView(data);
    } catch (e) { console.error('[brackets] pipelines error', e); }
  }

  function openCreatePipeline() {
    var html = '<div class="p-6 space-y-4">'
      + '<h3 class="font-display font-black text-lg text-white">New Pipeline</h3>'
      + '<div><label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Name</label>'
      + '<input id="pl-name" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2 text-white text-xs focus:border-theme outline-none" placeholder="e.g. Open Qualifier"></div>'
      + '<div><label class="text-[9px] font-bold text-dc-text uppercase tracking-widest block mb-1">Description</label>'
      + '<textarea id="pl-desc" rows="2" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2 text-white text-xs focus:border-theme outline-none resize-none" placeholder="Optional description..."></textarea></div>'
      + '<button data-click="TOC.brackets.confirmCreatePipeline" class="w-full py-2.5 bg-purple-600 text-white text-xs font-black uppercase tracking-widest rounded-lg hover:bg-purple-500 transition-colors">Create Pipeline</button></div>';
    showOverlay('pipeline-create-overlay', html);
  }

  async function confirmCreatePipeline() {
    var nameEl = document.querySelector('#pl-name');
    var name = nameEl ? nameEl.value.trim() : '';
    if (!name) { toast('Name required', 'error'); return; }
    var btn = document.querySelector('[onclick*="confirmCreatePipeline"]');
    var restore = withSpinner(btn);
    try {
      var descEl = document.querySelector('#pl-desc');
      await API.post('pipelines/', { name: name, description: descEl ? descEl.value.trim() : '' });
      toast('Pipeline created', 'success');
      closeOverlay('pipeline-create-overlay');
      refreshPipelines();
    } catch (e) { toast(parseError(e), 'error'); }
    finally { restore(); }
  }

  async function deletePipeline(id) {
    TOC.dangerConfirm({
      title: 'Delete Pipeline',
      body: 'Are you sure you want to delete this pipeline? This cannot be undone.',
      confirmLabel: 'Delete',
      onConfirm: async function() {
        try {
          await API.delete('pipelines/' + id + '/');
          toast('Pipeline deleted', 'success');
          refreshPipelines();
        } catch (e) { toast(parseError(e), 'error'); }
      }
    });
  }

  /* ================================================================
   *  OVERLAY HELPERS
   * ================================================================ */
  function showOverlay(id, innerHtml, opts) {
    var existing = document.getElementById(id);
    if (existing) existing.remove();
    var widthCls = (opts && opts.maxWidthClass) ? opts.maxWidthClass : 'max-w-md';
    var modal = document.createElement('div');
    modal.id = id;
    modal.className = 'fixed inset-0 z-[110] flex items-center justify-center p-4';
    modal.innerHTML = '<div class="absolute inset-0 bg-black/80 backdrop-blur-md" data-click="TOC.brackets.closeOverlay" data-click-args="[&quot;' + id + '&quot;]"></div>'
      + '<div class="bg-dc-surface border border-dc-borderLight shadow-[0_20px_60px_rgba(0,0,0,0.8)] rounded-xl w-full ' + widthCls + ' relative z-10 overflow-hidden" style="background:var(--ws-surface,#141419);color:var(--ws-ink,#f5f3ed)">'
      + '<div class="h-1 w-full bg-theme"></div>' + innerHtml + '</div>';
    document.body.appendChild(modal);
    modal._escHandler = function(ev) {
      if (ev.key === 'Escape') closeOverlay(id);
    };
    document.addEventListener('keydown', modal._escHandler);
  }

  function closeOverlay(id) {
    var el = document.getElementById(id);
    if (el) {
      if (el._escHandler) document.removeEventListener('keydown', el._escHandler);
      el.remove();
    }
  }

  /* --- Match card interaction -------------------------------- */
  function onMatchCardClick(node) {
    // GFR nodes start as is_bye=true until activated — still show info for them.
    if (!node || (node.is_bye && !node.is_gf_reset)) return;
    var m = node.match;
    var state = m ? m.state || 'scheduled' : 'scheduled';
    var p1Name = node.participant1_name || 'TBD';
    var p2Name = node.participant2_name || 'TBD';
    var sc = stateColors[state] || 'border-dc-border text-dc-text';

    var html = '<div class="p-6 space-y-4">'
      + '<div class="flex items-center justify-between">'
      + '<h3 class="font-display font-black text-lg text-white">Match Details</h3>'
      + '<span class="text-[9px] font-bold uppercase tracking-widest px-2 py-0.5 rounded-full border ' + sc + '">' + state + '</span></div>'
      + '<div class="bg-dc-bg rounded-xl border border-dc-border p-5">'
      + '<div class="flex items-center justify-between">'
      + '<div class="flex-1 text-center">'
      + '<p class="text-sm font-bold ' + (node.winner_id === node.participant1_id ? 'text-emerald-400' : 'text-white') + '">' + esc(p1Name) + '</p>'
      + '<p class="text-2xl font-mono font-black mt-1 ' + (node.winner_id === node.participant1_id ? 'text-emerald-400' : 'text-dc-text') + '">' + (m && m.participant1_score != null ? m.participant1_score : '\u2014') + '</p></div>'
      + '<div class="mx-4 text-dc-text/20 font-bold text-sm uppercase tracking-widest">vs</div>'
      + '<div class="flex-1 text-center">'
      + '<p class="text-sm font-bold ' + (node.winner_id === node.participant2_id ? 'text-emerald-400' : 'text-white') + '">' + esc(p2Name) + '</p>'
      + '<p class="text-2xl font-mono font-black mt-1 ' + (node.winner_id === node.participant2_id ? 'text-emerald-400' : 'text-dc-text') + '">' + (m && m.participant2_score != null ? m.participant2_score : '\u2014') + '</p></div></div></div>'
      + '<div class="grid grid-cols-2 gap-2 text-[10px]">'
      + '<div class="bg-dc-bg rounded-lg p-2.5 border border-dc-border/50"><span class="text-dc-text/60">Round</span>'
      + '<p class="text-white font-mono font-bold mt-0.5">' + (node.round_number || '\u2014') + '</p></div>'
      + '<div class="bg-dc-bg rounded-lg p-2.5 border border-dc-border/50"><span class="text-dc-text/60">Match</span>'
      + '<p class="text-white font-mono font-bold mt-0.5">#' + (node.match_number || node.position || '\u2014') + '</p></div>'
      + (m && m.scheduled_time ? '<div class="bg-dc-bg rounded-lg p-2.5 border border-dc-border/50 col-span-2"><span class="text-dc-text/60">Scheduled</span>'
        + '<p class="text-white font-mono font-bold mt-0.5">' + new Date(m.scheduled_time).toLocaleString() + '</p></div>' : '')
      + '</div>';

    // Action buttons based on state
    if (m) {
      html += '<div class="flex gap-2 flex-wrap">';
      if (state === 'scheduled') {
        html += '<button data-click="TOC.matches.markLive" data-click-args="[' + m.id + ']" data-click-also="TOC.brackets.closeOverlay" data-click-also-args="[&quot;bracket-match-detail&quot;]"  class="flex-1 py-2.5 bg-emerald-500/15 text-emerald-400 text-xs font-bold rounded-lg hover:bg-emerald-500/25 transition-colors">'
          + '<i data-lucide="play" class="w-3 h-3 inline mr-1"></i>Start</button>';
      }
      if (state === 'live') {
        html += '<button data-click="TOC.matches.openScoreDrawer" data-click-args="' + esc(JSON.stringify([m.id, p1Name, p2Name])) + '"  class="flex-1 py-2.5 bg-theme/15 text-theme text-xs font-bold rounded-lg hover:bg-theme/25 transition-colors">'
          + '<i data-lucide="edit-3" class="w-3 h-3 inline mr-1"></i>Score</button>';
      }
      if (state !== 'completed' && state !== 'forfeit' && state !== 'cancelled') {
        html += '<button data-click="TOC.brackets.forfeitFromBracket" data-click-args="[' + m.id + ']" class="py-2.5 px-4 bg-dc-danger/10 border border-dc-danger/20 text-dc-danger text-xs font-bold rounded-lg hover:bg-dc-danger/20 transition-colors">'
          + '<i data-lucide="flag" class="w-3 h-3 inline mr-1"></i>Forfeit</button>';
      }
      html += '</div>';
    }
    html += '</div>';
    showOverlay('bracket-match-detail', html);
    iconsRefresh();
  }

  function forfeitFromBracket(matchId) {
    TOC.dangerConfirm({
      title: 'Declare Match Forfeit',
      message: 'You will be redirected to Match Operations to select the forfeiting side. Forfeits are permanent.',
      confirmText: 'Proceed to Forfeit',
      onConfirm: function () {
        closeOverlay('bracket-match-detail');
        if (window.TOC && window.TOC.switchTab) window.TOC.switchTab('matches');
        toast('Open Match #' + matchId + ' in Match Operations to select forfeit side.', 'info');
      },
    });
  }

  /* --- Utility ----------------------------------------------- */
  function iconsRefresh() {
    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  /* ================================================================
   *  FORMAT INFO PANEL
   * ================================================================ */
  function buildFormatInfoPanel(data) {
    if (!data || !data.stage) return '';
    var stage = data.stage;
    var format = stage.format || 'round_robin';
    var formatLabel = format === 'double_round_robin' ? 'Double Round-Robin'
      : format === 'round_robin' ? 'Round-Robin' : format.replace(/_/g, ' ');
    var advPerGroup = stage.advancement_count_per_group || 2;
    var config = stage.config || {};
    var pointsSys = config.points_system || {};
    var tiebreakers = config.tiebreaker_rules || ['goal_difference', 'goals_for'];
    var tiebreakerLabels = {
      head_to_head: 'Head-to-Head', goal_difference: 'Goal Difference',
      goals_for: 'Goals For', goals_against: 'Goals Against',
      wins: 'Wins', fair_play: 'Fair Play', drawing_of_lots: 'Drawing of Lots',
    };
    var tbStr = tiebreakers.map(function(t) { return tiebreakerLabels[t] || t.replace(/_/g, ' '); }).join(' \u2192 ');

    var items = [
      { icon: 'layout-grid', label: 'Format', value: formatLabel },
      { icon: 'trophy', label: 'Advancing', value: 'Top ' + advPerGroup + ' per group' },
    ];
    if (tiebreakers.length > 0) items.push({ icon: 'scale', label: 'Tiebreakers', value: 'Points \u2192 ' + tbStr });
    if (pointsSys.win != null) items.push({ icon: 'hash', label: 'Points', value: 'W=' + (pointsSys.win || 3) + '  D=' + (pointsSys.draw != null ? pointsSys.draw : 1) + '  L=' + (pointsSys.loss != null ? pointsSys.loss : 0) });

    var chips = items.map(function(it) {
      return '<div class="flex items-center gap-2 px-3 py-2 border border-dc-border/30 rounded-lg" style="background:var(--ws-raised,rgba(255,255,255,0.03))">'
        + '<i data-lucide="' + it.icon + '" class="w-3 h-3 flex-shrink-0" style="color:var(--ws-muted)"></i>'
        + '<span class="text-[10px] font-bold uppercase tracking-widest" style="color:var(--ws-muted)">' + it.label + '</span>'
        + '<span class="text-[11px] font-semibold" style="color:var(--ws-ink)">' + it.value + '</span></div>';
    }).join('');

    return '<div class="mb-5 p-4 glass-box rounded-xl border border-dc-border/30 bg-gradient-to-r from-dc-panel/20 to-transparent">'
      + '<div class="flex flex-wrap gap-2">' + chips + '</div></div>';
  }

  /* ================================================================
   *  DRAW GUIDE MODAL
   * ================================================================ */
  /* ================================================================
   *  SWISS STANDINGS
   * ================================================================ */
  var _swissData = null;

  async function refreshSwiss() {
    var container = document.querySelector('#swiss-standings-container');
    if (!container) return;
    try {
      var data = await API.get('swiss/standings/');
      _swissData = data;
      renderSwissView(data);
    } catch (e) {
      if (container) container.innerHTML = '<div class="flex flex-col items-center justify-center py-16">'
        + '<i data-lucide="info" class="w-8 h-8 text-dc-border mb-3"></i>'
        + '<p class="text-sm text-dc-text/50">No Swiss bracket generated yet.</p>'
        + '<button data-click="TOC.brackets.generate" class="mt-4 px-5 py-2 bg-theme text-dc-bg text-xs font-black uppercase tracking-widest rounded-lg hover:opacity-90">'
        + '<i data-lucide="zap" class="w-3.5 h-3.5 inline mr-1.5"></i>Generate Swiss Bracket</button></div>';
      iconsRefresh();
    }
  }

  function renderSwissView(data) {
    // Round info header
    var curEl   = document.querySelector('#swiss-current-round');
    var totEl   = document.querySelector('#swiss-total-rounds');
    var badge   = document.querySelector('#swiss-complete-badge');
    var advBtn  = document.querySelector('#btn-swiss-advance');
    var cur = data.current_round || 0;
    var tot = data.total_rounds  || 0;
    var done = cur >= tot;
    if (curEl) curEl.textContent = cur;
    if (totEl) totEl.textContent = tot;
    if (badge) { if (done) badge.classList.remove('hidden'); else badge.classList.add('hidden'); }
    if (advBtn) { if (done) advBtn.setAttribute('disabled', ''); else advBtn.removeAttribute('disabled'); }

    var standings = data.standings || [];
    var container = document.querySelector('#swiss-standings-container');
    if (!container) return;
    if (!standings.length) {
      container.innerHTML = '<p class="text-dc-text/50 text-sm text-center py-12">No standings data yet.</p>';
      return;
    }
    var isSolo = (window.TOC_CONFIG || {}).isSolo;
    var entityLabel = isSolo ? 'Player' : 'Team';
    var html = '<div class="glass-box rounded-xl overflow-hidden">'
      + '<div class="overflow-x-auto">'
      + '<table class="w-full text-xs">'
      + '<thead><tr class="border-b border-dc-border/40">'
      + '<th class="px-4 py-3 text-left font-bold text-dc-text uppercase tracking-widest w-10">#</th>'
      + '<th class="px-4 py-3 text-left font-bold text-dc-text uppercase tracking-widest">' + entityLabel + '</th>'
      + '<th class="px-4 py-3 text-center font-bold text-dc-success uppercase tracking-widest">W</th>'
      + '<th class="px-4 py-3 text-center font-bold text-dc-danger uppercase tracking-widest">L</th>'
      + '<th class="px-4 py-3 text-center font-bold text-dc-text uppercase tracking-widest">Bye</th>'
      + '<th class="px-4 py-3 text-center font-bold text-dc-text uppercase tracking-widest">Buchholz</th>'
      + '</tr></thead><tbody>';

    standings.forEach(function(s, i) {
      var isTop = i < 4;
      var rowClass = isTop ? 'border-b border-dc-border/20 bg-theme/5' : 'border-b border-dc-border/10 hover:bg-dc-surface/60 transition-colors';
      var rankClass = i === 0 ? 'text-amber-400 font-black' : i < 3 ? 'text-dc-textBright font-bold' : 'text-dc-text';
      html += '<tr class="' + rowClass + '">'
        + '<td class="px-4 py-3 font-mono ' + rankClass + '">' + (i + 1) + '</td>'
        + '<td class="px-4 py-3"><div class="flex items-center gap-2">'
        + (s.seed ? '<span class="text-[10px] font-mono text-dc-text/50 w-5">\u00b7' + s.seed + '</span>' : '<span class="w-5"></span>')
        + '<span class="font-bold text-white truncate max-w-[200px]">' + _swissEsc(s.name || 'TBD') + '</span>'
        + '</div></td>'
        + '<td class="px-4 py-3 text-center font-mono text-dc-success font-bold">' + (s.wins || 0) + '</td>'
        + '<td class="px-4 py-3 text-center font-mono text-dc-danger">' + (s.losses || 0) + '</td>'
        + '<td class="px-4 py-3 text-center font-mono text-dc-text">' + (s.byes || 0) + '</td>'
        + '<td class="px-4 py-3 text-center font-mono text-dc-textBright">' + (s.buchholz || 0) + '</td>'
        + '</tr>';
    });

    html += '</tbody></table></div></div>';
    container.innerHTML = html;
    iconsRefresh();
  }

  function _swissEsc(str) {
    return String(str || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }

  async function advanceSwissRound() {
    var btn = document.querySelector('#btn-swiss-advance');
    var restore = withSpinner(btn);
    try {
      var data = await API.post('swiss/advance-round/', {});
      _swissData = data;
      renderSwissView(data);
      toast('Round advanced — new pairings created', 'success');
      // Refresh bracket nodes too so match list updates
      var bData = await API.get('brackets/').catch(function() { return null; });
      if (bData) { bracketData = bData; renderBracketView(bData, groupsData); }
    } catch (e) {
      toast(parseError(e), 'error');
    } finally {
      restore();
    }
  }

  function showDrawGuide() {
    var steps = [
      { title: 'Real-Time WebSocket Broadcast', desc: 'The draw is broadcast live to all connected spectators via WebSocket. Every draw action is instantly visible.' },
      { title: 'Lottery Spinner Animation', desc: 'Each participant is drawn with a cinematic spinning reel animation, scrolling through remaining participants before landing.' },
      { title: 'Spectator Link', desc: 'Share the spectator URL with players and fans. They see a polished waiting screen until the director starts the draw.' },
      { title: 'Cryptographic Audit Hash', desc: 'When finalized, a SHA-256 hash of all group assignments is stored, creating an immutable tamper-evident record.' },
      { title: 'Manual Pick Mode', desc: 'Directors can switch to Manual Pick to hand-select assignments, bypassing the spinner for seeded or invited players.' },
    ];
    var html = '<div class="p-6 space-y-5 max-w-lg">'
      + '<div class="flex items-center gap-3 mb-2">'
      + '<div class="w-10 h-10 rounded-xl bg-theme/10 border border-theme/20 flex items-center justify-center">'
      + '<i data-lucide="help-circle" class="w-5 h-5 text-theme/70"></i></div>'
      + '<h3 class="font-display font-black text-lg text-white">How does the Live Draw work?</h3></div>'
      + '<div class="space-y-3 text-sm text-dc-text leading-relaxed">'
      + steps.map(function(s, i) {
        return '<div class="flex gap-3">'
          + '<div class="w-6 h-6 rounded-full bg-theme/10 border border-theme/20 flex items-center justify-center flex-shrink-0 mt-0.5">'
          + '<span class="text-theme text-[10px] font-black">' + (i + 1) + '</span></div>'
          + '<div><span class="text-white font-semibold">' + s.title + '</span>'
          + '<p class="text-dc-text/70 text-xs mt-1">' + s.desc + '</p></div></div>';
      }).join('')
      + '</div></div>';
    showOverlay('draw-guide', html);
  }

  /* ================================================================
   *  EVENT DELEGATION — bracket match card clicks
   * ================================================================ */
  document.addEventListener('click', function(e) {
    var card = e.target.closest('.bracket-match-card');
    if (!card) return;
    var raw = card.getAttribute('data-node');
    if (!raw) return;
    try {
      var node = JSON.parse(raw);
      if (typeof onMatchCardClick === 'function') onMatchCardClick(node);
    } catch (_) { /* ignore malformed data */ }
  });

  /* ================================================================
   *  INIT
   * ================================================================ */
  function init() {
    initSubNav();
    refresh({ useCache: true });
  }

  async function previewPlayIn() {
    try {
      var data = await API.get('groups/play-in/preview/');
      var blockersHtml = (data.blockers && data.blockers.length)
        ? '<div class="p-3 rounded-lg bg-red-500/10 border border-red-500/30 text-xs text-red-200 space-y-1">' + data.blockers.map(function(b) { return '<div>&bull; ' + esc(b) + '</div>'; }).join('') + '</div>'
        : '<div class="p-3 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-xs text-emerald-300">Ready to publish ' + esc(data.config.name) + ' (' + data.expected_play_in_matches + ' matches).</div>';
      var directList = (data.direct_qualifiers || []).map(function(q) {
        return '<li class="text-xs text-dc-textBright flex justify-between"><span>' + esc(q.name) + '</span><span class="text-dc-text/60 font-mono">' + esc(q.group_name) + ' #' + q.rank + '</span></li>';
      }).join('');
      var piList = (data.play_in_qualifiers || []).map(function(q) {
        return '<li class="text-xs text-amber-200 flex justify-between"><span>' + esc(q.name) + '</span><span class="text-dc-text/60 font-mono">' + esc(q.group_name) + ' #' + q.rank + '</span></li>';
      }).join('');
      var html = '<div class="p-6 space-y-4 max-w-2xl">'
        + '<h3 class="text-lg font-bold text-white">Stage 2 Qualification Preview</h3>'
        + blockersHtml
        + '<div class="grid grid-cols-1 md:grid-cols-2 gap-4">'
        + '<div class="p-4 rounded-xl bg-dc-bg border border-dc-border"><h4 class="text-xs font-mono uppercase text-emerald-400 mb-2">Direct to Knockout (' + (data.direct_qualifiers || []).length + ')</h4><ul class="space-y-1.5">' + (directList || '<li class="text-xs text-dc-text/50">None yet</li>') + '</ul></div>'
        + '<div class="p-4 rounded-xl bg-dc-bg border border-amber-400/30"><h4 class="text-xs font-mono uppercase text-amber-300 mb-2">' + esc(data.config.name) + ' (' + (data.play_in_qualifiers || []).length + ')</h4><ul class="space-y-1.5">' + (piList || '<li class="text-xs text-dc-text/50">None yet</li>') + '</ul></div>'
        + '</div>'
        + (data.ready && !data.already_generated ? '<div class="flex justify-end"><button data-click="TOC.brackets.generatePlayIn" class="px-5 py-2.5 bg-theme text-dc-bg text-xs font-black uppercase rounded-lg">Confirm &amp; Generate Stage 2</button></div>' : '')
        + '</div>';
      showOverlay('play-in-preview', html);
    } catch (e) {
      toast((e && e.message) || 'Failed to load play-in preview', 'error');
    }
  }

  async function generatePlayIn() {
    try {
      var res = await API.post('groups/play-in/generate/', {});
      closeOverlay();
      toast((res.group_name || 'Second Chance Group') + ' generated (' + (res.matches_created || 0) + ' matches)', 'success');
      await refresh({ useCache: false });
    } catch (e) {
      toast((e && e.message) || 'Could not generate Second Chance Group', 'error');
    }
  }

  async function previewKnockout() {
    try {
      var data = await API.get('brackets/knockout-preview/');
      var blockersHtml = (data.blockers && data.blockers.length)
        ? '<div class="p-3 rounded-lg bg-red-500/10 border border-red-500/30 text-xs text-red-200 space-y-1">' + data.blockers.map(function(b) { return '<div>&bull; ' + esc(b) + '</div>'; }).join('') + '</div>'
        : '<div class="p-3 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-xs text-emerald-300">Ready: ' + data.direct_count + ' direct + ' + data.play_in_count + ' Second Chance = ' + data.total_qualifiers + ' Knockout qualifiers.</div>';
      var matchupsHtml = (data.projected_round1_matchups || []).map(function(m) {
        return '<div class="flex items-center justify-between py-2 px-3 rounded-lg bg-dc-bg border border-dc-border text-xs">'
          + '<span class="text-white font-semibold">#' + m.seed1 + ' ' + esc(m.participant1 ? m.participant1.name : 'TBD') + '</span>'
          + '<span class="text-dc-text/40 font-mono">vs</span>'
          + '<span class="text-white font-semibold">#' + m.seed2 + ' ' + esc(m.participant2 ? m.participant2.name : 'TBD') + '</span></div>';
      }).join('');
      var html = '<div class="p-6 space-y-4 max-w-2xl">'
        + '<h3 class="text-lg font-bold text-white">Knockout Bracket Preview (Round of ' + (data.total_qualifiers || 16) + ')</h3>'
        + blockersHtml
        + '<div class="space-y-2">' + (matchupsHtml || '<p class="text-xs text-dc-text/50">No projected matchups yet.</p>') + '</div>'
        + (data.ready ? '<div class="flex justify-end"><button data-click="TOC.brackets.generatePlayoffs" class="px-5 py-2.5 bg-theme text-dc-bg text-xs font-black uppercase rounded-lg">Generate Knockout Bracket</button></div>' : '')
        + '</div>';
      showOverlay('knockout-preview', html);
    } catch (e) {
      toast((e && e.message) || 'Failed to load knockout preview', 'error');
    }
  }

  async function openMultiStageFormat() {
    if (groupsData && groupsData.playoff_cross_group) {
      toast('The 20-player cross-group playoff format is already active. Second Chance is not part of this format.', 'info');
      return;
    }
    var pi = (groupsData && groupsData.play_in_stage) ? groupsData.play_in_stage : {};
    var html = '<div class="p-6 space-y-4 max-w-lg">'
      + '<h3 class="text-lg font-bold text-white">Customize Multi-Stage Format</h3>'
      + '<p class="text-xs text-dc-text">Configure Stage 2 (Second Chance Group) before generating Stage 2 or Knockout.</p>'
      + '<label class="flex items-center gap-3 p-3 rounded-xl bg-dc-bg border border-dc-border cursor-pointer">'
      + '<input type="checkbox" id="ms-pi-enabled" class="w-4 h-4 accent-amber-400" ' + (pi.enabled ? 'checked' : '') + '>'
      + '<div><span class="text-sm font-bold text-white block">Enable Stage 2 · Second Chance Group</span>'
      + '<span class="text-xs text-dc-text">Third-place finishers play a fresh 0-pt round-robin for remaining Knockout spots.</span></div></label>'
      + '<div class="grid grid-cols-2 gap-3">'
      + '<div><label class="text-xs text-dc-text block mb-1">Stage 2 Name</label>'
      + '<input id="ms-pi-name" type="text" value="' + esc(pi.name || 'Second Chance Group') + '" class="w-full px-3 py-2 rounded-lg bg-dc-bg border border-dc-border text-sm text-white"></div>'
      + '<div><label class="text-xs text-dc-text block mb-1">Source Rank from Groups</label>'
      + '<input id="ms-pi-rank" type="number" min="2" max="8" value="' + (pi.source_rank || 3) + '" class="w-full px-3 py-2 rounded-lg bg-dc-bg border border-dc-border text-sm text-white"></div>'
      + '</div>'
      + '<div><label class="text-xs text-dc-text block mb-1">Qualifiers Advancing from Stage 2 to Knockout</label>'
      + '<input id="ms-pi-adv" type="number" min="1" max="16" value="' + (pi.advancement_count || 4) + '" class="w-full px-3 py-2 rounded-lg bg-dc-bg border border-dc-border text-sm text-white"></div>'
      + '<div class="flex justify-end gap-2 pt-2">'
      + '<button type="button" data-click="TOC.brackets.closeOverlay" class="px-4 py-2 rounded-lg border border-dc-border text-xs font-bold text-dc-text">Cancel</button>'
      + '<button type="button" data-click="TOC.brackets.saveMultiStageFormat" data-busy-label="Saving…" class="px-5 py-2 rounded-lg bg-theme text-dc-bg text-xs font-black uppercase">Save Format</button>'
      + '</div></div>';
    showOverlay('multi-stage-format', html);
  }

  async function saveMultiStageFormat() {
    if (groupsData && groupsData.playoff_cross_group) {
      toast('Second Chance is incompatible with the active cross-group playoff format.', 'error');
      return;
    }
    try {
      var enabled = !!document.getElementById('ms-pi-enabled')?.checked;
      var name = (document.getElementById('ms-pi-name')?.value || 'Second Chance Group').trim();
      var sourceRank = parseInt(document.getElementById('ms-pi-rank')?.value, 10) || 3;
      var advCount = parseInt(document.getElementById('ms-pi-adv')?.value, 10) || 4;
      await API.post('groups/play-in/config/', {
        enabled: enabled,
        name: name,
        source_rank: sourceRank,
        advancement_count: advCount,
        points_win: 3,
        points_draw: 1,
        points_loss: 0,
      });
      closeOverlay();
      toast('Multi-stage format updated', 'success');
      await refresh({ force: true, useCache: false });
    } catch (e) {
      toast(parseError(e), 'error');
    }
  }

  async function applyKickoffPreset() {
    if (groupsData && groupsData.playoff_cross_group) {
      toast('The 20-player Kickoff format is active. The older 18-player preset cannot be applied here.', 'error');
      return;
    }
    try {
      if (!groupsData || !groupsData.exists || !groupsData.groups || !groupsData.groups.length) {
        await API.post('groups/configure/', {
          num_groups: 6,
          group_size: 3,
          format: 'round_robin',
          advancement_count: 2,
          points_win: 3,
          points_draw: 1,
          points_loss: 0,
        });
      }
      await API.post('groups/play-in/config/', {
        enabled: true,
        name: 'Second Chance Group',
        source_rank: 3,
        advancement_count: 4,
        points_win: 3,
        points_draw: 1,
        points_loss: 0,
      });
      toast('18-Player Kickoff Format applied (6 Groups × 3 + Second Chance Top 4 → Round of 16)', 'success');
      await refresh({ force: true, useCache: false });
    } catch (e) {
      toast(parseError(e), 'error');
    }
  }

  window.TOC = window.TOC || {};
  window.TOC.brackets = {
    init: init, refresh: refresh, generate: generate, resetBracket: resetBracket, publish: publish,
    shareBracket: shareBracket,
    saveSeedOrder: saveSeedOrder, resolveTie: resolveTie, refreshGroups: refreshGroups, recalcStandings: recalcStandings,
    openGroupConfig: openGroupConfig, confirmGroupConfig: confirmGroupConfig,
    openMultiStageFormat: openMultiStageFormat, saveMultiStageFormat: saveMultiStageFormat, applyKickoffPreset: applyKickoffPreset,
    openFormatConfig: openFormatConfig,
    openFormatAdvisor: openFormatAdvisor,
    confirmFormatConfig: confirmFormatConfig,
    closeFormatConfig: closeFormatConfig,
    drawGroups: drawGroups, resetGroups: resetGroups, generateGroupMatches: generateGroupMatches,
    previewPlayIn: previewPlayIn, generatePlayIn: generatePlayIn, previewKnockout: previewKnockout,
    generatePlayoffs: generatePlayoffs, startLiveDraw: startLiveDraw, switchSubTab: switchSubTab,
    refreshPipelines: refreshPipelines, openCreatePipeline: openCreatePipeline, confirmCreatePipeline: confirmCreatePipeline,
    deletePipeline: deletePipeline, closeOverlay: closeOverlay, onMatchCardClick: onMatchCardClick,
    forfeitFromBracket: forfeitFromBracket,
    showDrawGuide: showDrawGuide, refreshSchedule: refreshSchedule,
    // Swiss
    refreshSwiss: refreshSwiss, advanceSwissRound: advanceSwissRound,
    // Battle Royale lobby score entry
    onBRFilePicked: onBRFilePicked,
    extractBRSessionAI: extractBRSessionAI,
    submitBRSession: submitBRSession,
  };

  document.addEventListener('toc:tab-changed', function (e) {
    if (e.detail && e.detail.tab === 'brackets') init();
  });
})();
