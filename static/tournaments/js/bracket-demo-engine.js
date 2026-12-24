/**
 * DeltaCrown bracket renderer inspired by Bracket_demo.html.
 * Static/CSP-safe. Used by HUB and TOC renderers; public detail can also
 * delegate to it when the bracket API is available.
 */
(function () {
  'use strict';

  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function safeId(prefix, value) {
    return prefix + '-' + String(value == null ? '' : value).replace(/[^A-Za-z0-9_-]/g, '-');
  }

  function isPlaceholderName(value) {
    var text = String(value || '').trim().toLowerCase();
    return !text || ['tba', 'tbd', 'pending', 'to be decided', 'to be announced'].indexOf(text) >= 0;
  }

  function isThirdPlaceMatch(match) {
    var label = String(match.round_name || match.round_label || match.title || '').toLowerCase();
    var type = String(match.bracket_type || match.node_type || '').toLowerCase();
    return !!(
      match.is_third_place_match ||
      match.third_place_match ||
      type === 'third-place' ||
      type === 'third_place' ||
      type === 'thirdplace' ||
      label.indexOf('third place') >= 0 ||
      label.indexOf('bronze') >= 0
    );
  }

  function roundName(totalTeamsInRound, fallback) {
    if (fallback && !/^round\s+\d+$/i.test(String(fallback))) return fallback;
    if (totalTeamsInRound === 2) return 'Grand Final';
    if (totalTeamsInRound === 4) return 'Semifinals';
    if (totalTeamsInRound === 8) return 'Quarterfinals';
    if (totalTeamsInRound === 16) return 'Round of 16';
    if (totalTeamsInRound === 32) return 'Round of 32';
    return fallback || 'Round';
  }

  function participantLogo(name, logo) {
    if (logo) return '<img src="' + esc(logo) + '" alt="" class="dc-av dc-av-img">';
    var words = String(name || '?').trim().split(/[\s_.\-]+/).filter(Boolean);
    var initial = (words.length > 1 ? words[0].charAt(0) + words[1].charAt(0) : (words[0] || '?').slice(0, 1)).toUpperCase();
    return '<span class="dc-av" aria-hidden="true">' + esc(initial) + '</span>';
  }

  function teamRow(participant, isWinner, isBottom, isDone) {
    var p = participant || {};
    var name = p.name || 'TBD';
    var tbd = name === 'TBD' && !p.id;
    var score = p.score != null && (isDone || p.score) ? p.score : '\u2013';
    return [
      '<div class="dc-team-row' + (isWinner ? ' is-winner' : (isDone ? ' is-loser' : '')) + (tbd ? ' is-tbd' : '') + '">',
      tbd ? '<span class="dc-av dc-av-empty" aria-hidden="true"></span>' : participantLogo(name, p.logo_url || p.logo || ''),
      '<span class="dc-bracket-participant">' + esc(tbd ? 'To be decided' : name) + '</span>',
      isWinner ? '<i data-lucide="check" class="dc-win-mark" aria-label="Winner"></i>' : '',
      '<span class="dc-bracket-score">' + esc(score) + '</span>',
      '</div>',
    ].join('');
  }

  function whenLabel(match) {
    if (!match.scheduled_at) return '';
    var d = new Date(match.scheduled_at);
    if (isNaN(d.getTime())) return '';
    return d.toLocaleString([], { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' });
  }

  function stateBadge(match, isFinal, isThird) {
    var state = String(match.state || '').toLowerCase();
    if (state === 'live') return '<span class="dc-state-badge live"><span class="dc-dot" aria-hidden="true"></span>Live</span>';
    if (state === 'completed' || state === 'forfeit') return '<span class="dc-state-badge done">' + (state === 'forfeit' ? 'Forfeit' : 'Full time') + '</span>';
    var when = whenLabel(match);
    if (when) return '<span class="dc-state-badge">' + esc(when) + '</span>';
    return '<span class="dc-state-badge">' + esc(match.state_display || 'Pending') + '</span>';
  }

  function matchCard(match, options) {
    options = options || {};
    var id = safeId(options.prefix || 'match', match.render_id || match.id || match.match_number || Math.random());
    var next = match.next_id ? safeId(options.prefix || 'match', match.next_id) : '';
    var side = match.side || options.side || 'left';
    var p1 = match.participant1 || {};
    var p2 = match.participant2 || {};
    var isDone = ['completed', 'forfeit'].indexOf(String(match.state || '').toLowerCase()) >= 0;
    var isFinal = !!match.is_final;
    var isThird = isThirdPlaceMatch(match);
    var nodeAttr = match.node_json ? ' data-node="' + esc(match.node_json) + '"' : '';
    var label = match.card_label || (isFinal ? (match.final_label || 'Final') : isThird ? 'Third place' : ('Match ' + (match.match_number || match.render_label || '')));
    var aria = label + ': ' + (p1.name || 'to be decided') + ' versus ' + (p2.name || 'to be decided');
    return [
      '<div class="match-wrapper" id="' + id + '" data-next="' + next + '" data-side="' + esc(side) + '"' + (match.is_mine ? ' data-mine="1"' : '') + '>',
      '<div class="match-card bracket-match-card dc-match-card ' + (isFinal ? 'dc-final-card ' : '') + (isThird ? 'dc-third-card ' : '') + (match.is_mine ? 'is-mine ' : '') + '" tabindex="0" role="group" aria-label="' + esc(aria) + '"' + nodeAttr + '>',
      '<div class="dc-bracket-match-header"><span class="dc-match-label">' + esc(label) + '</span>' + stateBadge(match, isFinal, isThird) + '</div>',
      teamRow(p1, !!p1.is_winner, false, isDone),
      teamRow(p2, !!p2.is_winner, true, isDone),
      '</div>',
      '</div>',
    ].join('');
  }

  function normalizeHub(data) {
    var mine = data.my_participant_id || null;
    var last = (data.rounds || []).length - 1;
    var rounds = (data.rounds || []).map(function (round, ri) {
      return {
        round_number: Number(round.round_number || 0),
        round_name: round.round_name || round.round_label || '',
        lane: round.lane || '',
        matches: (round.matches || []).map(function (m, idx) {
          var out = Object.assign({}, m);
          out.round_name = round.round_name || round.round_label || '';
          out.render_id = 'h-' + (round.round_number || 0) + '-' + (m.match_number || idx + 1) + '-' + (m.id || idx);
          out.is_mine = !!(mine && ((m.participant1 && m.participant1.id === mine) || (m.participant2 && m.participant2.id === mine)));
          if (!round.lane && ri === last && round.matches.length === 1 && !m.is_third_place_match) out.is_final = true;
          return out;
        }),
      };
    });
    return {
      format: data.format || '',
      format_display: data.format_display || '',
      total_matches: Number(data.total_matches || 0),
      total_rounds: Number(data.total_rounds || rounds.length || 0),
      rounds: rounds,
    };
  }

  function normalizeToc(data) {
    var nodeRounds = {};
    (data.nodes || []).forEach(function (node, idx) {
      var rn = Number(node.round_number || 0);
      if (!nodeRounds[rn]) nodeRounds[rn] = [];
      var m = node.match || {};
      var winnerId = node.winner_id || m.winner_id;
      var p1Id = node.participant1_id || m.participant1_id;
      var p2Id = node.participant2_id || m.participant2_id;
      var p1Name = isPlaceholderName(node.participant1_name) ? (m.participant1_name || 'TBD') : node.participant1_name;
      var p2Name = isPlaceholderName(node.participant2_name) ? (m.participant2_name || 'TBD') : node.participant2_name;
      var nodeJson = JSON.stringify(node);
      nodeRounds[rn].push({
        id: m.id || node.match_id || node.id,
        match_number: node.match_number || node.match_number_in_round || m.match_number || idx + 1,
        card_label: node.card_label || '',
        parent_match_number: node.parent_match_number || null,
        render_id: 't-' + rn + '-' + (node.match_number || node.match_number_in_round || idx + 1) + '-' + node.id,
        state: m.state || node.state || 'scheduled',
        state_display: m.state_display || (node.planned_time ? '' : (m.id ? '' : 'Waiting')),
        // kick-off on the card (a waiting slot shows the time planned in Schedule)
        scheduled_at: m.scheduled_time || node.planned_time || '',
        bracket_type: node.bracket_type || '',
        is_third_place_match: isThirdPlaceMatch(node),
        node_json: nodeJson,
        participant1: {
          id: p1Id,
          name: p1Name || 'TBD',
          score: m.participant1_score,
          is_winner: !!(winnerId && p1Id && winnerId === p1Id),
          logo_url: node.participant1_logo || '',
        },
        participant2: {
          id: p2Id,
          name: p2Name || 'TBD',
          score: m.participant2_score,
          is_winner: !!(winnerId && p2Id && winnerId === p2Id),
          logo_url: node.participant2_logo || '',
        },
      });
    });
    var bRoundNames = (data.bracket && data.bracket.round_names) || {};
    var rounds = Object.keys(nodeRounds).sort(function (a, b) { return Number(a) - Number(b); }).map(function (rn) {
      var matches = nodeRounds[rn].sort(function (a, b) { return Number(a.match_number || 0) - Number(b.match_number || 0); });
      var customName = bRoundNames[String(rn)] || (matches[0] && matches[0].round_name) || '';
      return {
        round_number: Number(rn),
        round_name: customName || roundName(matches.length * 2, 'Round ' + rn),
        matches: matches,
      };
    });
    return {
      format: data.bracket && data.bracket.format || '',
      format_display: data.bracket && data.bracket.format || '',
      total_matches: data.bracket && data.bracket.total_matches || 0,
      total_rounds: data.bracket && data.bracket.total_rounds || rounds.length,
      rounds: rounds,
    };
  }

  function splitThirdPlace(rounds) {
    var third = [];
    var main = [];
    rounds.forEach(function (round) {
      var mainMatches = [];
      (round.matches || []).forEach(function (match) {
        if (isThirdPlaceMatch(match)) third.push(match);
        else mainMatches.push(match);
      });
      if (mainMatches.length) {
        main.push(Object.assign({}, round, { matches: mainMatches }));
      }
    });
    return { main: main, third: third };
  }

  function estimateTeams(rounds) {
    var first = rounds[0];
    return first ? Math.max(2, (first.matches || []).length * 2) : 0;
  }

  function resolveParentMatch(match, mi, curMatches, nextMatches) {
    if (!nextMatches || !nextMatches.length) return null;
    if (match && match.parent_match_number) {
      var byNum = nextMatches.find(function (nm) {
        return Number(nm.match_number || 0) === Number(match.parent_match_number);
      });
      if (byNum) return byNum;
    }
    if (curMatches && curMatches.length === nextMatches.length) {
      return nextMatches[mi] || null;
    }
    return nextMatches[Math.floor(mi / 2)] || null;
  }

  function assignStandardNext(rounds, prefix) {
    rounds.forEach(function (round, ri) {
      round.matches.forEach(function (match, mi) {
        match.render_id = match.render_id || (prefix + '-' + ri + '-' + mi);
        match.side = 'left';
        match.is_final = ri === rounds.length - 1;
        if (ri < rounds.length - 1) {
          var next = resolveParentMatch(match, mi, round.matches, rounds[ri + 1].matches);
          if (next) {
            var nextIdx = rounds[ri + 1].matches.indexOf(next);
            next.render_id = next.render_id || (prefix + '-' + (ri + 1) + '-' + (nextIdx >= 0 ? nextIdx : Math.floor(mi / 2)));
            match.next_id = next.render_id;
          }
        }
      });
    });
  }

  function columnHtml(round, label, side, prefix) {
    return [
      '<div class="dc-bracket-col">',
      '<div class="dc-bracket-round ' + (side === 'right' ? 'right-0' : 'left-0') + '">' + esc(label) + '</div>',
      (round.matches || []).map(function (match) { return matchCard(match, { prefix: prefix, side: side }); }).join(''),
      '</div>',
    ].join('');
  }

  function standardHtml(rounds, prefix) {
    assignStandardNext(rounds, prefix);
    return '<div class="dc-bracket-container relative flex items-center gap-12 lg:gap-20 min-w-max">' +
      rounds.map(function (round) {
        return columnHtml(round, round.round_name || roundName((round.matches || []).length * 2), 'left', prefix);
      }).join('') +
      '</div>';
  }

  // Swiss and other round-based formats: columns of pairings, no tree, no champion card.
  function roundsHtml(rounds, prefix) {
    rounds.forEach(function (round, ri) {
      round.matches.forEach(function (match, mi) {
        match.render_id = match.render_id || (prefix + '-r' + ri + '-' + mi);
        match.is_final = false;
        match.card_label = 'Board ' + (match.match_number || mi + 1);
      });
    });
    return '<div class="dc-bracket-container relative flex items-start gap-12 lg:gap-20 min-w-max">' +
      rounds.map(function (round) { return columnHtml(round, round.round_name, 'left', prefix); }).join('') + '</div>';
  }

  // Double elimination: winners tree, losers rounds, then the grand final, each in its own lane.
  var LANE_TITLES = { winners: 'Winners bracket', losers: 'Losers bracket', grand_final: 'Grand final' };
  function lanesHtml(rounds, prefix) {
    return ['winners', 'losers', 'grand_final'].map(function (lane) {
      var laneRounds = rounds.filter(function (r) { return r.lane === lane; });
      if (!laneRounds.length) return '';
      if (lane === 'winners') {
        assignStandardNext(laneRounds, prefix + '-w');
        laneRounds.forEach(function (r) { r.matches.forEach(function (m) { m.is_final = false; }); });
      } else {
        laneRounds.forEach(function (r, ri) {
          r.matches.forEach(function (m, mi) {
            m.render_id = m.render_id || (prefix + '-' + lane + '-' + ri + '-' + mi);
            m.is_final = lane === 'grand_final' && !/reset/i.test(r.round_name);
            m.final_label = 'Grand final';
          });
        });
      }
      return '<section class="dc-bracket-lane" aria-label="' + LANE_TITLES[lane] + '">' +
        '<h3 class="dc-bracket-lane-title">' + LANE_TITLES[lane] + '</h3>' +
        '<div class="dc-bracket-container relative flex items-start gap-12 lg:gap-20 min-w-max">' +
        laneRounds.map(function (round) { return columnHtml(round, round.round_name, 'left', prefix); }).join('') +
        '</div></section>';
    }).join('');
  }

  function splitHtml(rounds, prefix) {
    var finalRound = rounds[rounds.length - 1] || { matches: [] };
    var finalMatch = (finalRound.matches || [])[0] || null;
    var wingRounds = rounds.slice(0, -1);
    var left = [];
    var right = [];
    wingRounds.forEach(function (round, ri) {
      var half = Math.ceil((round.matches || []).length / 2);
      left.push(Object.assign({}, round, { matches: round.matches.slice(0, half) }));
      right.push(Object.assign({}, round, { matches: round.matches.slice(half) }));
      left[ri].matches.forEach(function (m, mi) {
        m.render_id = m.render_id || (prefix + '-l-' + ri + '-' + mi);
        m.side = 'left';
        var next = ri === wingRounds.length - 1 ? finalMatch : resolveParentMatch(m, mi, left[ri].matches, left[ri + 1] && left[ri + 1].matches);
        if (next) {
          var lIdx = left[ri + 1] ? left[ri + 1].matches.indexOf(next) : Math.floor(mi / 2);
          next.render_id = next.render_id || (ri === wingRounds.length - 1 ? prefix + '-final' : prefix + '-l-' + (ri + 1) + '-' + (lIdx >= 0 ? lIdx : Math.floor(mi / 2)));
          m.next_id = next.render_id;
        }
      });
      right[ri].matches.forEach(function (m, mi) {
        m.render_id = m.render_id || (prefix + '-r-' + ri + '-' + mi);
        m.side = 'right';
        var next = ri === wingRounds.length - 1 ? finalMatch : resolveParentMatch(m, mi, right[ri].matches, right[ri + 1] && right[ri + 1].matches);
        if (next) {
          var rIdx = right[ri + 1] ? right[ri + 1].matches.indexOf(next) : Math.floor(mi / 2);
          next.render_id = next.render_id || (ri === wingRounds.length - 1 ? prefix + '-final' : prefix + '-r-' + (ri + 1) + '-' + (rIdx >= 0 ? rIdx : Math.floor(mi / 2)));
          m.next_id = next.render_id;
        }
      });
    });
    if (finalMatch) {
      finalMatch.render_id = finalMatch.render_id || (prefix + '-final');
      finalMatch.is_final = true;
      finalMatch.side = 'center';
    }
    return [
      '<div class="dc-bracket-container relative flex items-center gap-12 lg:gap-20 min-w-max">',
      '<div class="flex gap-12 lg:gap-20">',
      left.map(function (round) { return columnHtml(round, round.round_name || roundName((round.matches || []).length * 4), 'left', prefix); }).join(''),
      '</div>',
      '<div class="flex flex-col justify-center items-center relative z-20">',
      '<div class="absolute -top-8 text-[10px] font-bold text-amber-500/80 uppercase whitespace-nowrap">Grand Final</div>',
      '<div class="mb-6 w-12 h-12 rounded-full bg-gradient-to-tr from-amber-500 to-yellow-300 p-[1px] shadow-[0_0_30px_rgba(245,158,11,0.2)]"><div class="w-full h-full bg-[#05080f] rounded-full flex items-center justify-center"><i data-lucide="trophy" class="w-6 h-6 text-amber-400"></i></div></div>',
      finalMatch ? matchCard(finalMatch, { prefix: prefix, side: 'center' }) : '',
      '</div>',
      '<div class="flex flex-row-reverse gap-12 lg:gap-20">',
      right.map(function (round) { return columnHtml(round, round.round_name || roundName((round.matches || []).length * 4), 'right', prefix); }).join(''),
      '</div>',
      '</div>',
    ].join('');
  }

  function placementHtml(matches, prefix) {
    if (!matches.length) return '';
    matches.forEach(function (m, idx) {
      m.render_id = m.render_id || (prefix + '-third-' + idx);
      m.is_third_place_match = true;
      m.side = 'center';
    });
    return [
      '<div class="dc-placement-strip sticky left-0 mt-6 flex flex-col items-center gap-3">',
      '<div class="flex items-center gap-3 text-[10px] font-black uppercase text-amber-300/90">',
      '<span class="h-px w-14 bg-amber-300/20"></span>',
      '<i data-lucide="medal" class="w-4 h-4"></i>',
      '<span>Third Place Match</span>',
      '<span class="h-px w-14 bg-amber-300/20"></span>',
      '</div>',
      '<div class="flex flex-wrap justify-center gap-4">',
      matches.map(function (match) { return matchCard(match, { prefix: prefix, side: 'center' }); }).join(''),
      '</div>',
      '</div>',
    ].join('');
  }

  function renderBracket(root, data, options) {
    options = options || {};
    if (!root) return;
    var normalized = options.kind === 'toc' ? normalizeToc(data || {}) : normalizeHub(data || {});
    var split = splitThirdPlace(normalized.rounds || []);
    var rounds = split.main;
    if (!rounds.length) {
      root.innerHTML = '<div class="dc-bracket-empty">The bracket has not been drawn yet.</div>';
      return;
    }
    var fmt = String(normalized.format || '').toLowerCase();
    var hasDouble = fmt.indexOf('double') >= 0 || rounds.some(function (r) {
      return /lower|lb|grand final|gf/i.test(r.round_name || '');
    });
    var prefix = options.prefix || ('dc-bk-' + Math.floor(Math.random() * 100000));
    var teams = estimateTeams(rounds);
    var bracketHtml;
    if (rounds.some(function (r) { return r.lane; })) bracketHtml = lanesHtml(rounds, prefix);
    else if (fmt.indexOf('swiss') >= 0) bracketHtml = roundsHtml(rounds, prefix);
    else if (!hasDouble && (teams >= 16 || rounds.length >= 4) && rounds.length >= 3) bracketHtml = splitHtml(rounds, prefix);
    else bracketHtml = standardHtml(rounds, prefix);
    root.classList.add('dc-bracket-render-root');
    root.style.transform = 'none';
    root.style.transformOrigin = 'top left';
    root.innerHTML = [
      roundNavHtml(rounds),
      '<div class="dc-bracket-shell overflow-auto custom-scrollbar">',
      '<div class="dc-bracket-scale">',
      '<div class="dc-bracket-stage">',
      bracketHtml,
      placementHtml(split.third, prefix),
      '</div>',
      '</div>',
      '</div>',
    ].join('');
    prepareZoom(root, 1);
    window.requestAnimationFrame(function () { drawConnectors(root); });
    enablePan(root);
    bindRoundNav(root);
    if (window.lucide && typeof window.lucide.createIcons === 'function') window.lucide.createIcons();
  }

  // Round chips: a small-screen way to jump the canvas to a round without dragging.
  function roundNavHtml(rounds) {
    var names = [];
    rounds.forEach(function (r) { if (r.round_name && names.indexOf(r.round_name) < 0) names.push(r.round_name); });
    if (names.length < 3) return '';
    return '<nav class="dc-bracket-roundnav" aria-label="Jump to round">' + names.map(function (n) {
      return '<button type="button" data-round-jump="' + esc(n) + '">' + esc(n) + '</button>';
    }).join('') + '</nav>';
  }

  function bindRoundNav(root) {
    var nav = root.querySelector('.dc-bracket-roundnav');
    if (!nav) return;
    var calm = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    nav.addEventListener('click', function (event) {
      var btn = event.target.closest('[data-round-jump]');
      if (!btn) return;
      var target = Array.prototype.find.call(root.querySelectorAll('.dc-bracket-round'), function (el) {
        return el.textContent.trim() === btn.getAttribute('data-round-jump');
      });
      if (target) target.scrollIntoView({ behavior: calm ? 'auto' : 'smooth', inline: 'start', block: 'nearest' });
    });
  }

  function prepareZoom(root, initialScale) {
    var shell = root.querySelector('.dc-bracket-shell');
    var scaleBox = root.querySelector('.dc-bracket-scale');
    var stage = root.querySelector('.dc-bracket-stage');
    if (!shell || !scaleBox || !stage) return;

    function apply(scale) {
      var nextScale = Math.max(0.3, Math.min(2, Number(scale) || 1));
      root.__dcBracketScale = nextScale;
      stage.style.transformOrigin = 'top left';
      stage.style.transform = 'scale(' + nextScale + ')';
      var width = Math.ceil(stage.scrollWidth * nextScale);
      var height = Math.ceil(stage.scrollHeight * nextScale);
      scaleBox.style.width = Math.max(width, shell.clientWidth + 160, 720) + 'px';
      scaleBox.style.height = Math.max(height, shell.clientHeight + 120, 560) + 'px';
      window.requestAnimationFrame(function () { drawConnectors(root); });
    }

    root.__dcBracketZoom = apply;
    root.__dcBracketFit = function () {
      var natural = stage.scrollWidth / (root.__dcBracketScale || 1);
      apply(Math.max(0.3, Math.min(1, (shell.clientWidth - 24) / natural)));
      return root.__dcBracketScale;
    };
    apply(initialScale || root.__dcBracketScale || 1);
    if (!root.__dcResizeReady) {
      root.__dcResizeReady = true;
      window.addEventListener('resize', function () {
        if (!document.body.contains(root)) return;
        apply(root.__dcBracketScale || 1);
      });
    }
  }

  function enablePan(root) {
    var shell = root.querySelector('.dc-bracket-shell');
    if (!shell || shell.__dcPanReady) return;
    shell.__dcPanReady = true;
    var dragging = false;
    var startX = 0;
    var startY = 0;
    var scrollLeft = 0;
    var scrollTop = 0;

    shell.addEventListener('pointerdown', function (event) {
      if (event.button !== 0) return;
      if (event.target.closest('button,a,input,textarea,select')) return;
      dragging = true;
      startX = event.clientX;
      startY = event.clientY;
      scrollLeft = shell.scrollLeft;
      scrollTop = shell.scrollTop;
      shell.classList.add('is-panning');
      shell.setPointerCapture(event.pointerId);
    });
    shell.addEventListener('pointermove', function (event) {
      if (!dragging) return;
      shell.scrollLeft = scrollLeft - (event.clientX - startX);
      shell.scrollTop = scrollTop - (event.clientY - startY);
    });
    function endPan(event) {
      if (!dragging) return;
      dragging = false;
      shell.classList.remove('is-panning');
      try { shell.releasePointerCapture(event.pointerId); } catch (e) {}
    }
    shell.addEventListener('pointerup', endPan);
    shell.addEventListener('pointercancel', endPan);
    shell.addEventListener('wheel', function (event) {
      if (!event.shiftKey || Math.abs(event.deltaX) >= Math.abs(event.deltaY)) return;
      shell.scrollLeft += event.deltaY;
      event.preventDefault();
    }, { passive: false });
  }

  function drawConnectors(root) {
    var containers = root.querySelectorAll('.dc-bracket-container');
    containers.forEach(function (container) {
      var old = container.querySelector('svg.bracket-connectors');
      if (old) old.remove();
      var scale = Number(root.__dcBracketScale || 1) || 1;
      var rect = container.getBoundingClientRect();
      var svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      svg.classList.add('bracket-connectors');
      var svgWidth = container.offsetWidth || (rect.width / scale);
      var svgHeight = container.offsetHeight || (rect.height / scale);
      svg.setAttribute('width', svgWidth);
      svg.setAttribute('height', svgHeight);
      svg.style.width = svgWidth + 'px';
      svg.style.height = svgHeight + 'px';
      container.querySelectorAll('.match-wrapper').forEach(function (match) {
        var nextId = match.getAttribute('data-next');
        if (!nextId) return;
        var escapedNextId = window.CSS && CSS.escape ? CSS.escape(nextId) : nextId.replace(/([ #;?%&,.+*~':"!^$[\]()=>|/@])/g, '\\$1');
        var next = container.querySelector('#' + escapedNextId);
        if (!next) return;
        var side = match.getAttribute('data-side');
        var mr = match.querySelector('.match-card').getBoundingClientRect();
        var nr = next.querySelector('.match-card').getBoundingClientRect();
        var startX = (side === 'right' ? mr.left - rect.left : mr.right - rect.left) / scale;
        var startY = (mr.top + (mr.height / 2) - rect.top) / scale;
        var endX = (side === 'right' ? nr.right - rect.left : nr.left - rect.left) / scale;
        var endY = (nr.top + (nr.height / 2) - rect.top) / scale;
        var midX = startX + (endX - startX) / 2;
        var path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
        path.setAttribute('d', 'M ' + startX + ' ' + startY + ' C ' + midX + ' ' + startY + ', ' + midX + ' ' + endY + ', ' + endX + ' ' + endY);
        var mineLine = match.getAttribute('data-mine') === '1';
        path.setAttribute('stroke', mineLine ? '#E2B761' : 'rgba(255,255,255,0.18)');
        path.setAttribute('stroke-width', mineLine ? '2' : '1.5');
        path.setAttribute('fill', 'none');
        path.setAttribute('stroke-linecap', 'round');
        svg.appendChild(path);
      });
      container.prepend(svg);
    });
  }

  window.DCBracketRenderer = {
    renderHub: function (root, data, options) {
      renderBracket(root, data, Object.assign({ kind: 'hub' }, options || {}));
    },
    renderToc: function (root, data, options) {
      renderBracket(root, data, Object.assign({ kind: 'toc' }, options || {}));
      var scrollport = root.querySelector('.dc-bracket-shell');
      if (scrollport) {
        scrollport.tabIndex = 0;
        scrollport.setAttribute('role', 'region');
        scrollport.setAttribute('aria-label', 'Tournament bracket');
      }
    },
    redraw: drawConnectors,
    fit: function (root) { return root && typeof root.__dcBracketFit === 'function' ? root.__dcBracketFit() : 1; },
  };
})();
