/**
 * phase-completed.js — Completed phase module (RP-D)
 *
 * Premium result reveal:
 *   - Winner team panel (large, accent glow, animated entry).
 *   - Loser team panel (subdued).
 *   - Big score readout with monospaced tabular numerals.
 *   - BO3/BO5 awareness: shows series wins + per-game record.
 *   - Match report status badge.
 *   - Next-action CTAs: View Bracket / Back to Hub.
 *
 * Reads ``workflow.final_result``, ``workflow.series`` (P2.C),
 * ``match.participant1/2`` (with ``logo_url``), ``urls.bracket`` / ``urls.hub``.
 * Falls back to participant scores when final_result is absent.
 */
(function () {
  'use strict';
  if (!window.MatchRoom) return;

  function _participant(c, sideObj) {
    var p = c.asObject(sideObj);
    var name = String(p.name || p.team_name || p.username || '').trim();
    return {
      id: c.toInt(p.id, 0),
      name: name || 'Participant',
      logo: String(p.logo_url || '').trim(),
    };
  }

  function _teamRow(c, participant, score, isWinner) {
    var initials = participant.name.trim().split(/\s+/).map(function (word) {
      return word.charAt(0);
    }).slice(0, 2).join('').toUpperCase();
    var avatar = '<span class="room-result-avatar" aria-hidden="true">' +
      c.esc(initials) + (participant.logo
        ? '<img src="' + c.esc(participant.logo) + '" alt="" data-fallback="hide">' : '') + '</span>';
    return '<li class="room-result-team"' + (isWinner ? ' data-winner="true"' : '') + '>' +
      avatar + '<span class="room-result-name">' + c.esc(participant.name) + '</span>' +
      '<strong>' + (score == null ? '–' : c.esc(score)) + '</strong></li>';
  }

  function _seriesGames(c, series, p1Name, p2Name) {
    var games = c.asList(series.games);
    if (!games.length) return '';
    var rows = games.map(function (g, i) {
      var ws = c.toInt(g.winner_slot, 0);
      var p1Win = ws === 1, p2Win = ws === 2;
      var mapName = String(g.map || ('Game ' + (i + 1)));
      var s1 = c.toInt(g.p1, 0), s2 = c.toInt(g.p2, 0);
      return '<div class="flex items-center gap-2 px-3 py-2 rounded-lg bg-black/30 border border-white/[0.05]">' +
        '<span class="text-[9px] font-black text-gray-600 uppercase tracking-widest w-10 shrink-0">G' + (i+1) + '</span>' +
        '<span class="text-xs text-gray-400 flex-1 truncate">' + c.esc(mapName) + '</span>' +
        '<span class="text-xs font-black tabular-nums ' + (p1Win ? 'text-ac' : 'text-gray-500') + '">' + s1 + '</span>' +
        '<span class="text-[10px] text-gray-700 mx-1">–</span>' +
        '<span class="text-xs font-black tabular-nums ' + (p2Win ? 'text-ac' : 'text-gray-500') + '">' + s2 + '</span>' +
      '</div>';
    }).join('');
    return '<div class="mt-5 pt-4 border-t border-white/[0.06]">' +
      '<p class="text-[10px] font-black uppercase tracking-widest text-gray-500 mb-2">Series Breakdown</p>' +
      '<div class="flex flex-col gap-1.5">' + rows + '</div>' +
    '</div>';
  }

  window.MatchRoom.registerPhase('completed', {
    label: function () { return 'Match Complete'; },
    narrative: function () { return 'The official match result is available.'; },

    render: function (c) {
      var workflow = c.asObject(c.state.room.workflow);
      var finalResult = c.asObject(workflow.final_result);
      var match = c.asObject(c.state.room.match);
      var urls = c.asObject(c.state.room.urls);
      var p1 = _participant(c, match.participant1);
      var p2 = _participant(c, match.participant2);
      var winnerId = c.toInt(match.winner_id, 0);
      var winnerSide = c.toInt(finalResult.winner_side, 0) ||
        (winnerId && winnerId === p1.id ? 1 : (winnerId && winnerId === p2.id ? 2 : 0));
      var p1Score = finalResult.participant1_score ?? c.asObject(match.participant1).score;
      var p2Score = finalResult.participant2_score ?? c.asObject(match.participant2).score;
      var groupMatch = match.stage === 'group_stage';
      var outcome = winnerSide === 1 ? p1.name + ' wins'
        : winnerSide === 2 ? p2.name + ' wins'
        : p1Score != null && p2Score != null && p1Score === p2Score ? 'Match drawn' : 'Match complete';
      var next = groupMatch ? urls.hub + '#standings' : urls.bracket || urls.hub;
      var nextLabel = groupMatch ? 'View group standings' : 'View bracket';
      var roundLabel = match.round_label || (groupMatch ? 'Group stage' : '');
      var status = match.state === 'forfeit' ? 'Walkover' : 'Official result';

      var clipsCfg = c.asObject(c.state.room.clips);
      var clipsBtn = clipsCfg.enabled
        ? '<button type="button" data-action="open-share-clips">Share clips</button>'
        : '';

      return '<section class="room-result-board" aria-labelledby="room-result-heading">' +
        '<header><p>' + c.esc(status + (roundLabel ? ' · ' + roundLabel : '')) + '</p>' +
        '<h2 id="room-result-heading">' + c.esc(outcome) + '</h2></header>' +
        '<ul class="room-result-scoreline" aria-label="Final score">' + _teamRow(c, p1, p1Score, winnerSide === 1) +
        _teamRow(c, p2, p2Score, winnerSide === 2) + '</ul>' +
        _seriesGames(c, c.asObject(workflow.series), p1.name, p2.name) +
        '<div class="room-result-actions"><a class="room-primary-action" href="' + c.esc(next) + '">' + nextLabel + '</a>' +
        '<a href="' + c.esc(urls.match_detail || urls.hub) + '">Match report</a>' + clipsBtn + '</div></section>';
    },

    onAction: async function (action, trigger, c) {
      if (action !== 'open-share-clips') return false;
      var modal = document.getElementById('mr-clips-modal');
      var root = document.getElementById('mr-clips-uploader');
      if (!modal || !root) return false;
      var cfg = Object.assign({}, c.asObject(c.state.room.clips));
      var csrfEl = document.getElementById('match-room-csrf-token');
      cfg.csrfToken = csrfEl ? csrfEl.value : '';
      if (window.OwnLobbyClipUploader) window.OwnLobbyClipUploader.mount(root, cfg);
      modal.classList.remove('hidden-state');
      modal.classList.add('flex');
      var closeBtn = document.getElementById('mr-clips-close');
      if (closeBtn && !closeBtn.dataset.boundClips) {
        closeBtn.dataset.boundClips = '1';
        var close = function () { modal.classList.add('hidden-state'); modal.classList.remove('flex'); };
        closeBtn.addEventListener('click', close);
        modal.addEventListener('click', function (ev) { if (ev.target === modal) close(); });
      }
      return true;
    }
  });
})();
