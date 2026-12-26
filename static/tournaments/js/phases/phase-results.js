/**
 * phase-results.js — Results Submission phase module v20260405c
 *
 * Improved UX: visual score card, clear submission flow, live feedback.
 */
(function () {
  'use strict';
  if (!window.MatchRoom) return;

  function renderOpponentSubmission(c, submission) {
    if (!submission) {
      return '<div class="flex flex-col items-center justify-center py-6">' +
        '<div class="w-10 h-10 rounded-full bg-white/[0.03] border border-white/[0.06] flex items-center justify-center mb-3 animate-pulse">' +
        '<i data-lucide="clock" class="w-5 h-5 text-gray-600"></i></div>' +
        '<p class="text-xs text-gray-500">Waiting for opponent to submit their score...</p></div>';
    }
    var row = c.asObject(submission);
    var proof = String(row.proof_screenshot_url || '').trim();
    if (c.bool(row.blind_masked, false)) {
      return '<div class="py-4 space-y-2 text-center">' +
        '<div class="w-10 h-10 rounded-full bg-emerald-500/10 border border-emerald-500/20 flex items-center justify-center mx-auto mb-2">' +
        '<i data-lucide="check" class="w-5 h-5 text-emerald-400"></i></div>' +
        '<p class="text-sm text-white font-semibold">Opponent submitted</p>' +
        '<p class="text-[10px] text-gray-500">Score hidden (blind mode) · ' + c.esc(c.shortClock(row.submitted_at)) + '</p></div>';
    }
    return '<div class="py-4 space-y-3 text-center">' +
      '<p class="text-3xl font-display font-black text-white tabular-nums">' + c.esc(String(row.score_for || 0)) + ' <span class="text-gray-600">-</span> ' + c.esc(String(row.score_against || 0)) + '</p>' +
      '<p class="text-[10px] text-gray-500">Submitted at ' + c.esc(c.shortClock(row.submitted_at)) + '</p>' +
      (proof ? '<a class="inline-flex items-center gap-1 text-[10px] text-ac hover:underline" href="' + c.esc(proof) + '" target="_blank" rel="noopener"><i data-lucide="image" class="w-3 h-3"></i> View proof</a>' : '') + '</div>';
  }

  // Full-time stats players can add with their score (TOC > Competition > Stats > Stats from players).
  var STAT_FIELDS = [
    ['possession_pct', 'Possession %', 100], ['shots', 'Shots', 99], ['shots_on_target', 'Shots on target', 99],
    ['fouls', 'Fouls', 99], ['offsides', 'Offsides', 99], ['corner_kicks', 'Corner kicks', 99],
    ['free_kicks', 'Free kicks', 99], ['passes_attempted', 'Passes', 9999], ['passes_completed', 'Successful passes', 9999],
    ['crosses', 'Crosses', 999], ['interceptions', 'Interceptions', 999], ['tackles', 'Tackles', 999], ['saves', 'Saves', 999],
  ];
  function statsMode(c) {
    var mode = String(c.asObject(c.asObject(c.state.room.workflow).policy).player_stats || 'off');
    return mode === 'optional' || mode === 'required' ? mode : 'off';
  }
  function renderStatsInputs(c, canSubmit) {
    var mode = statsMode(c);
    if (mode === 'off') return '';
    var rows = STAT_FIELDS.map(function (f) {
      var cell = function (who) {
        return '<td><input type="number" min="0" max="' + f[2] + '" inputmode="numeric" data-room-stat="' + f[0] + '" data-room-side="' + who + '" ' +
          'aria-label="' + c.esc(f[1] + (who === 'mine' ? ', you' : ', opponent')) + '" class="room-stat-input" ' + (canSubmit ? '' : 'disabled') + '></td>';
      };
      return '<tr>' + cell('mine') + '<th scope="row">' + c.esc(f[1]) + '</th>' + cell('theirs') + '</tr>';
    }).join('');
    return '<details class="room-stats"' + (mode === 'required' ? ' open' : '') + '>' +
      '<summary>Full-time stats' + (mode === 'required' ? ' <span class="room-stats__req">Required</span>' : ' <span class="room-stats__opt">Optional</span>') + '</summary>' +
      '<p class="room-stats__hint">Copy the numbers from the full-time stats screen. Pass accuracy is worked out for you.</p>' +
      '<table class="room-stats__table"><thead><tr><th scope="col">You</th><th scope="col"><span class="sr-only">Stat</span></th><th scope="col">Opponent</th></tr></thead><tbody>' + rows + '</tbody></table>' +
      '</details>';
  }

  function _nextStepCTAs(c) {
    // CTA row rendered once the participant has submitted — gives them
    // an explicit "what to do now" so they don't sit confused waiting.
    var urls = c.asObject(c.state.room.urls);
    var bracketHref = String(urls.bracket || urls.match_detail || '#');
    var hubHref = String(urls.hub || urls.match_detail || '#');
    return '<div class="mt-3 flex flex-wrap items-center gap-2">' +
      '<a href="' + c.esc(hubHref) + '" class="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-white/20 text-[11px] font-bold uppercase tracking-widest text-white hover:bg-white/5 transition-colors active:scale-95">' +
        '<i data-lucide="house" class="w-3.5 h-3.5"></i>Back to Hub' +
      '</a>' +
      '<a href="' + c.esc(bracketHref) + '" class="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-white/20 text-[11px] font-bold uppercase tracking-widest text-white hover:bg-white/5 transition-colors active:scale-95">' +
        '<i data-lucide="git-branch" class="w-3.5 h-3.5"></i>View Bracket' +
      '</a>' +
      '<span class="text-[10px] text-gray-500 ml-1">or stay here for live updates</span>' +
    '</div>';
  }

  // What happens to the result now, by workflow.result_status.
  var CHECKED = ['check-circle-2', 'text-emerald-300', 'The result is final', 'The bracket and tables are updated.'];
  var DIFFERENT = ['alert-triangle', 'text-amber-300', 'The two results are different', 'An organizer looks at both and decides. You get a notification.'];
  var REVIEW = ['shield', 'text-amber-300', 'An organizer checks the result', 'You can leave this page. You get a notification when it is final.'];
  var STATUS = {
    score_staged_for_override: ['clock', 'text-amber-300', 'An organizer changed the result', 'It counts as soon as they confirm it.'],
    ocr_review_needed: REVIEW, staff_review_required: REVIEW, consistent_low_confidence: REVIEW,
    ocr_verified_candidate: REVIEW, ocr_accepted_pending_verify: REVIEW,
    verified: CHECKED, admin_overridden: CHECKED, verified_draw: CHECKED, admin_overridden_draw: CHECKED,
    mismatch: DIFFERENT, tie_pending_review: DIFFERENT, admin_tie_pending_review: DIFFERENT
  };

  function renderResultStatusBanner(c, hasSubmitted, oppSubmitted) {
    var note = STATUS[String(c.asObject(c.state.room.workflow).result_status || '').toLowerCase()] ||
      (!hasSubmitted ? null : oppSubmitted
        ? ['loader', 'text-ac', 'Comparing both results', 'If they match, the result is final at once.']
        : ['check', 'text-emerald-300', 'Your result is sent', 'Waiting for your opponent. You can leave this page: the result is final when both match.']);
    return note ? '<div class="room-turn" role="status"><i data-lucide="' + note[0] + '" class="w-5 h-5 shrink-0 ' + note[1] + '" aria-hidden="true"></i>' +
      '<div class="flex-1"><strong>' + note[2] + '</strong><small>' + note[3] + '</small></div></div>' + _nextStepCTAs(c) : '';
  }

  function renderWinnerChoice(c, canSubmit, chosen) {
    var side = c.mySide() || 1;
    return '<fieldset class="room-winner"' + (canSubmit ? '' : ' disabled') + '><legend>Who won?</legend>' +
      [['me', side], ['them', 3 - side]].map(function (option) {
        return '<label><input type="radio" name="result-winner" value="' + option[0] + '"' + (chosen === option[0] ? ' checked' : '') + '><span>' +
          c.esc(c.participantForSide(option[1]).name || 'Side ' + option[1]) + '</span></label>';
      }).join('') + '</fieldset>';
  }

  window.MatchRoom.registerPhase('results', {
    label: function () { return 'Results'; },
    narrative: function (c) {
      if (c && c.requiresMatchEvidence && c.requiresMatchEvidence()) {
        return 'Send the result with a screenshot.';
      }
      return 'Send the result.';
    },

    render: function (c) {
      var side = c.mySide();
      var me = c.asObject(c.state.room.me);
      var match = c.asObject(c.state.room.match);
      var p1 = c.asObject(match.participant1);
      var p2 = c.asObject(match.participant2);
      var canSubmit = c.bool(me.can_submit_result, false) && (side === 1 || side === 2);
      var submission = side ? c.workflowSubmission(side) : null;
      var oppSubmission = side ? c.workflowSubmission(c.opponentSide()) : null;
      var hasSubmitted = Boolean(submission && (submission.submission_id || submission.submitted_at));

      var scoreFor = submission ? c.toInt(submission.score_for, 0) : '';
      var scoreAgainst = submission ? c.toInt(submission.score_against, 0) : '';
      var series = c.asObject(c.asObject(c.state.room.workflow).series);
      var what = c.toInt(series.best_of, 1) > 1 ? 'game ' + c.toInt(series.current_game, 1) : 'the match';
      var note = submission ? String(submission.note || '') : '';
      var proof = submission ? String(submission.proof_screenshot_url || '') : '';
      var evidenceRequired = c.requiresMatchEvidence();
      var submitDisabled = !(canSubmit && !c.waitingLocked() && !c.state.requestBusy);

      // Step indicator
      var step1Done = hasSubmitted;
      var step2Done = Boolean(oppSubmission && (oppSubmission.submission_id || oppSubmission.submitted_at));
      var stepHtml =
        '<div class="flex items-center gap-3 mb-5">' +
        '<div class="flex items-center gap-2">' +
        '<div class="w-6 h-6 rounded-full flex items-center justify-center text-[10px] font-black ' +
        (step1Done ? 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30' : 'bg-ac/15 text-ac border border-ac/30') + '">' +
        (step1Done ? '<i data-lucide="check" class="w-3 h-3"></i>' : '1') + '</div>' +
        '<span class="text-[10px] font-bold ' + (step1Done ? 'text-emerald-400' : 'text-white') + ' uppercase tracking-wider">You</span></div>' +
        '<div class="h-px flex-1 ' + (step1Done ? 'bg-emerald-500/30' : 'bg-white/10') + '"></div>' +
        '<div class="flex items-center gap-2">' +
        '<div class="w-6 h-6 rounded-full flex items-center justify-center text-[10px] font-black ' +
        (step2Done ? 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30' : 'bg-white/[0.05] text-gray-500 border border-white/10') + '">' +
        (step2Done ? '<i data-lucide="check" class="w-3 h-3"></i>' : '2') + '</div>' +
        '<span class="text-[10px] font-bold ' + (step2Done ? 'text-emerald-400' : 'text-gray-500') + ' uppercase tracking-wider">Opponent</span></div>' +
        '<div class="h-px flex-1 ' + (step1Done && step2Done ? 'bg-emerald-500/30' : 'bg-white/10') + '"></div>' +
        '<div class="flex items-center gap-2">' +
        '<div class="w-6 h-6 rounded-full flex items-center justify-center text-[10px] font-black ' +
        (step1Done && step2Done ? 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30' : 'bg-white/[0.05] text-gray-500 border border-white/10') + '">' +
        '<i data-lucide="shield-check" class="w-3 h-3"></i></div>' +
        '<span class="text-[10px] font-bold ' + (step1Done && step2Done ? 'text-emerald-400' : 'text-gray-500') + ' uppercase tracking-wider">Verify</span></div></div>';

      return '<section class="room-stage room-score-stage" aria-labelledby="room-score-heading">' +
        '<header><h3 id="room-score-heading">' + (hasSubmitted ? 'Your result is sent' : 'Report the result of ' + what) + '</h3>' +
        '<p>Your opponent cannot see it until both of you have sent it.</p></header>' +
        '<div class="mt-5">' + stepHtml + '</div>' +

        '<div class="room-score-reports">' +

        // My submission
        '<form id="result-submit-form" class="rounded-xl border border-white/[0.08] bg-black/30 p-4">' +
        '<div class="flex items-center justify-between mb-4">' +
        '<p class="text-xs font-bold text-white">Your result</p>' +
        (hasSubmitted ? '<span class="text-[9px] uppercase tracking-widest font-black text-emerald-400 bg-emerald-500/10 px-2 py-1 rounded-full border border-emerald-500/20">Submitted</span>' : '<span class="text-[9px] uppercase tracking-widest font-black text-ac bg-ac/10 px-2 py-1 rounded-full border border-ac/20">Pending</span>') +
        '</div>' +

        // Score card
        (c.isMoba() ? renderWinnerChoice(c, canSubmit, hasSubmitted ? (scoreFor > scoreAgainst ? 'me' : 'them') : '') :
        '<div class="flex items-center justify-center gap-4 py-3 px-2 rounded-xl bg-white/[0.02] border border-white/[0.05]">' +
        '<div class="flex-1 text-center">' +
        '<label class="block text-sm text-gray-400 mb-1" for="result-score-for">You</label>' +
        '<input id="result-score-for" type="number" min="0" value="' + c.esc(String(scoreFor)) + '" ' + (canSubmit ? '' : 'disabled') +
        ' class="w-16 mx-auto block text-center text-2xl font-display font-black text-white bg-transparent border-b-2 border-white/20 focus:border-ac outline-none pb-1 tabular-nums" /></div>' +
        '<span class="text-sm font-black text-gray-600 pt-4">vs</span>' +
        '<div class="flex-1 text-center">' +
        '<label class="block text-sm text-gray-400 mb-1" for="result-score-against">Opponent</label>' +
        '<input id="result-score-against" type="number" min="0" value="' + c.esc(String(scoreAgainst)) + '" ' + (canSubmit ? '' : 'disabled') +
        ' class="w-16 mx-auto block text-center text-2xl font-display font-black text-white bg-transparent border-b-2 border-white/20 focus:border-ac outline-none pb-1 tabular-nums" /></div></div>') +

        (hasSubmitted ? '' : renderStatsInputs(c, canSubmit)) +

        // Evidence
        '<div class="mt-4 space-y-3">' +
        '<label class="block text-[10px] font-bold text-gray-400 uppercase tracking-wider">Screenshot of the result ' + (evidenceRequired ? '<span class="text-red-400">*</span>' : '') +
        '<input id="result-proof-file" type="file" accept="image/*" class="lobby-input mt-1.5 py-2" ' + (canSubmit ? (evidenceRequired ? 'required' : '') : 'disabled') + ' /></label>' +
        '<label class="block text-[10px] font-bold text-gray-400 uppercase tracking-wider">Or a link to it' +
        '<input id="result-proof-url" class="lobby-input mt-1.5" placeholder="https://..." value="' + c.esc(proof) + '" ' + (canSubmit ? '' : 'disabled') + ' /></label>' +
        (proof ? '<p class="text-[10px] text-gray-500">Attached: <a class="text-ac hover:underline" href="' + c.esc(proof) + '" target="_blank" rel="noopener">View</a></p>' : '') +
        '<label class="block text-[10px] font-bold text-gray-400 uppercase tracking-wider">Note' +
        '<textarea id="result-note" class="lobby-input mt-1.5 min-h-[60px]" placeholder="Optional" ' + (canSubmit ? '' : 'disabled') + '>' + c.esc(note) + '</textarea></label></div>' +

        (hasSubmitted ? '<p class="mt-3 text-[10px] text-amber-300/80 flex items-center gap-1.5"><i data-lucide="lock" class="w-3 h-3"></i> To change it, ask the organizer.</p>' : '') +
        '<div class="mt-4 flex justify-end">' +
        '<button type="submit" class="px-5 py-2.5 rounded-xl text-xs font-black uppercase tracking-wider transition-all ' +
        (hasSubmitted ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/25 cursor-default' : (submitDisabled ? 'bg-white/[0.05] text-gray-500 border border-white/10 cursor-not-allowed' : 'bg-ac text-black hover:bg-ac/90 active:scale-95')) + '" ' +
        (submitDisabled || hasSubmitted ? 'disabled' : '') + '>' +
        (hasSubmitted ? '<i data-lucide="check" class="w-3.5 h-3.5 inline mr-1"></i>Submitted' : 'Send the result') + '</button></div></form>' +

        // Opponent panel
        '<div class="rounded-xl border border-white/[0.08] bg-black/30 p-4">' +
        '<div class="flex items-center justify-between mb-2">' +
        '<p class="text-xs font-bold text-white">Opponent\'s result</p>' +
        (step2Done ? '<span class="text-[9px] uppercase tracking-widest font-black text-emerald-400 bg-emerald-500/10 px-2 py-1 rounded-full border border-emerald-500/20">Submitted</span>' : '<span class="text-[9px] uppercase tracking-widest font-black text-gray-500 bg-white/[0.03] px-2 py-1 rounded-full border border-white/[0.06]">Waiting</span>') +
        '</div>' +
        renderOpponentSubmission(c, oppSubmission) +
        '</div></div>' +

        renderResultStatusBanner(c, step1Done, step2Done) +
        '</section>';
    },

    onAction: async function () { return false; },

    // {mine, theirs} from the stats table, null when nothing was typed; used by match-room-core submit.
    collectStats: function () {
      var out = { mine: {}, theirs: {} };
      var any = false;
      Array.prototype.forEach.call(document.querySelectorAll('[data-room-stat]'), function (el) {
        if (el.value === '') return;
        var v = parseInt(el.value, 10);
        if (!isFinite(v) || v < 0) return;
        out[el.getAttribute('data-room-side')][el.getAttribute('data-room-stat')] = v;
        any = true;
      });
      return any ? out : null;
    },
    statsMode: statsMode
  });
})();
