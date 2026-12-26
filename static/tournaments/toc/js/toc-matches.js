/**
 * TOC Matches: every match in one list, and one match at a time with its result, what the players sent, and its history.
 * Data: GET /api/toc/<slug>/matches/ and matches/<id>/detail/. The official result is always saved through matches/<id>/score/.
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc, act } = TOC;
  const $ = (id) => document.getElementById(id);
  const view = $('view-matches');
  if (!view) return;

  const { gameSlug, gameCategory, isSolo } = TOC.config;
  const TO_PLAY = ['scheduled', 'check_in', 'ready'];
  const PLAYED = ['completed', 'forfeit'];
  const NEEDS_YOU = ['disputed', 'pending_result'];
  const STATE = {
    scheduled: ['', 'To play'], check_in: ['is-info', 'Checking in'], ready: ['is-info', 'Ready'], live: ['is-good', 'Live'], pending_result: ['is-warn', 'Check the result'],
    disputed: ['is-bad', 'Disputed'], completed: ['', 'Played'], forfeit: ['', 'Walkover'], cancelled: ['', 'Cancelled'],
  };
  const SENT = { pending: ['is-warn', 'Waiting'], confirmed: ['is-good', 'Confirmed'], auto_confirmed: ['is-good', 'Confirmed'], finalized: ['', 'Settled'], disputed: ['is-bad', 'Disputed'], rejected: ['', 'Sent back'] };

  // Same list as tournament_stats.FOOTBALL_SLUGS; the SPORTS category also holds Rocket League.
  const FOOTBALL = ['efootball', 'pes', 'fifa', 'fc', 'eafc', 'ea-fc', 'ea-sports-fc', 'fc24', 'fc25', 'fc26', 'football'].includes(gameSlug);
  const TEAM_STATS = !isSolo && ['FPS', 'MOBA'].includes(gameCategory);
  const MOBA = gameCategory === 'MOBA'; // won by the base, not by kills: the winner of a game is picked, kills are extra
  const inGames = (match) => MOBA || match.best_of > 1;
  const READS_SCREENSHOTS = TEAM_STATS || gameCategory === 'SPORTS';
  // The full-time screen, top to bottom. Pass accuracy is worked out, not typed.
  const FOOTBALL_ROWS = [
    ['possession_pct', 'Possession %', 100], ['shots', 'Shots', 99], ['shots_on_target', 'Shots on target', 99], ['fouls', 'Fouls', 99], ['offsides', 'Offsides', 99],
    ['corner_kicks', 'Corner kicks', 99], ['free_kicks', 'Free kicks', 99], ['passes_attempted', 'Passes', 9999], ['passes_completed', 'Successful passes', 9999],
    ['crosses', 'Crosses', 999], ['interceptions', 'Interceptions', 999], ['tackles', 'Tackles', 999], ['saves', 'Saves', 999],
  ];
  const SHOOTER = ['valorant', 'cs2'].includes(gameSlug);
  const PLAYER_COLUMNS = [
    ['kills', 'K', 'Kills', 99], ['deaths', 'D', 'Deaths', 99], ['assists', 'A', 'Assists', 99],
    ['acs', ...(gameCategory === 'MOBA' ? ['Gold', 'Gold'] : gameSlug === 'valorant' ? ['ACS', 'Combat score'] : ['Score', 'Score']), 200000],
    ...(SHOOTER ? [['fb', 'First', 'First kills', 99], ['plants', 'Plants', 'Plants', 99], ['defuses', 'Defuses', 'Defuses', 99]] : []),
    ...(gameSlug === 'valorant' ? [['econ', 'Econ', 'Economy rating', 99]] : []),
  ];
  const CHARACTER = gameCategory === 'MOBA' ? 'Hero' : gameSlug === 'valorant' ? 'Agent' : ['r6siege', 'ow2'].includes(gameSlug) ? 'Operator' : '';

  let list = null;
  let page = 1;
  let filter = '';
  let current = null;   // the open match: { match, submissions, ... }
  let editing = false;  // a saved result is read-only until the organizer asks to change it
  let dirty = false;
  let scan = null;      // last screenshot that was read: { data, swapped }
  let players = null;   // player stats of the open match, per side
  let maps = null;
  let ticket = 0;       // the match asked for last wins when two answers cross

  const badge = (map, key) => { const [tone, label] = map[key] || ['', key]; return `<span class="tc-badge ${tone}">${esc(label)}</span>`; };
  const name = (match, side) => match[`participant${side}_name`] || 'To be decided';
  const known = (match) => match.participant1_id && match.participant2_id;
  const isLobby = (match) => match.lobby_info?.br_session;
  const codeOf = (match) => {
    if (isLobby(match)) return `Lobby ${match.lobby_info.session_number}`;
    if (match.match_code) return match.match_code;
    if (match.group_label) return `Group ${match.group_label.replace(/^group\s+/i, '')}`;
    const round = TOC.round(match.bracket_round_label);
    return !round ? `Match ${match.match_number}` : /(?<!semi|quarter)final$|^Decider$/i.test(round) ? round : `${round}, match ${match.match_number}`;
  };
  const roundOf = (match) => (match.group_label ? `${codeOf(match)}, ${match.bracket_round_label || ''}` : match.match_code ? [...new Set([codeOf(match), TOC.round(match.bracket_round_label)])].filter(Boolean).join(', ') : codeOf(match)).replace(/, $/, '');
  const shootout = (match) => (match.shootout ? match.shootout.join('–') : '');
  const isPlayed = (match) => PLAYED.includes(match.state);
  const canScore = () => TOC.can('manage_brackets') || TOC.can('resolve_disputes');
  const dayOf = (match) => (match.scheduled_time ? TOC.time.formatDate(match.scheduled_time, { weekday: 'long', day: 'numeric', month: 'long' }, 'en-GB') : 'No time yet');

  /* ── The list ─────────────────────────────────────────────── */

  function row(match) {
    const score = isPlayed(match) || match.state === 'live' || NEEDS_YOU.includes(match.state);
    const side = (n) => `<span class="tc-match__side ${isPlayed(match) && match.winner_side === n ? 'is-won' : ''}">${TOC.face(name(match, n), match[`p${n}_logo_url`])}<span>${esc(name(match, n))}</span>${score ? `<b>${match[`participant${n}_score`] ?? 0}</b>` : ''}</span>`;
    const note = shootout(match) ? `Penalties ${shootout(match)}` : match.scheduled_time ? TOC.time.formatTime(match.scheduled_time, { hour: 'numeric', minute: '2-digit' }) : '';
    return `<button type="button" class="tc-match" ${current?.match.id === match.id ? 'aria-current="true"' : ''} data-click="TOC.matches.open" data-click-args="[${match.id}]">
      <span class="tc-match__top"><strong>${esc(codeOf(match))}</strong><span>${esc(note)}</span>${isPlayed(match) && match.state !== 'forfeit' ? '' : badge(STATE, match.state)}</span>${isLobby(match) ? '' : side(1) + side(2)}</button>`;
  }

  function renderList() {
    const count = (states) => (states ? states.split(',') : Object.keys(list.state_counts)).reduce((sum, state) => sum + (list.state_counts[state] || 0), 0);
    view.querySelectorAll('[data-state]').forEach((button) => {
      button.setAttribute('aria-pressed', String(button.dataset.state === filter));
      button.querySelector('small').textContent = count(button.dataset.state) || '';
    });
    const round = $('matches-round');
    if (round.options.length !== list.round_options.length + 1) {
      const chosen = round.value;
      round.innerHTML = `<option value="">All rounds</option>${list.round_options.map((option) => `<option value="${option.value}">${esc(TOC.round(option.label))}</option>`).join('')}`;
      round.value = chosen;
    }
    const time = (match) => match.scheduled_time || '9999';
    const matches = [...list.matches].sort((a, b) => time(a).localeCompare(time(b)));
    const upcoming = matches.filter((match) => TO_PLAY.includes(match.state));
    const groups = [
      ['Needs you', matches.filter((match) => NEEDS_YOU.includes(match.state))],
      ['Live now', matches.filter((match) => match.state === 'live')],
      ...[...new Set(upcoming.map(dayOf))].map((title) => [title, upcoming.filter((match) => dayOf(match) === title)]),
      ['Played', matches.filter(isPlayed).reverse()],
      ['Cancelled', matches.filter((match) => match.state === 'cancelled')],
    ].filter(([, rows]) => rows.length);
    const { pagination } = list;
    $('matches-list').innerHTML = groups.map(([title, rows]) => `<h2 class="tc-rows__title">${esc(title)}</h2>${rows.map(row).join('')}`).join('')
      + (groups.length ? `<div class="tc-pad">${TOC.pages({ page: pagination.page, pages: pagination.total_pages, page_size: pagination.page_size, total: pagination.total_count }, 'TOC.matches.goPage')}</div>` : '')
      || (filter || round.value || $('matches-find').value ? TOC.empty('search', 'No match fits', filter.startsWith('disputed') ? 'No result is waiting for you.' : '')
        : TOC.empty('swords', 'No matches yet', 'They appear here when you make the groups or the bracket.'));
    TOC.badge('matches', count('disputed,pending_result'));
    TOC.icons();
  }

  async function refresh({ background = false } = {}) {
    try {
      const query = new URLSearchParams({ page, page_size: 120, state: filter, round: $('matches-round').value, search: $('matches-find').value.trim() });
      list = await api.get(`matches/?${query}`);
      renderList();
      if (!current) {
        showDetail(null);
        const first = $('matches-list').querySelector('.tc-match');
        if (first && !background && innerWidth > 860) await open(JSON.parse(first.dataset.clickArgs)[0]);
      } else if (background && !dirty && !$('match-detail').contains(document.activeElement)) await load(current.match.id);
    } catch (e) {
      if (!list) TOC.failed($('matches-list'), e);
    }
  }

  /* ── One match ────────────────────────────────────────────── */

  const side = (match, n) => `<div class="tc-board__side">${TOC.face(name(match, n), match[`p${n}_logo_url`])}<strong>${esc(name(match, n))}</strong>${match[`participant${n}_seed`] ? `<small>${esc(match[`participant${n}_seed`])}</small>` : ''}</div>`;
  const stepper = (match, n) => `<span class="tc-step"><button type="button" class="tc-icon-btn" aria-label="One less for ${esc(name(match, n))}" data-click="TOC.matches.step" data-click-args="[${n},-1]"><i data-lucide="minus" aria-hidden="true"></i></button>
    <input name="score${n}" class="tc-input" type="number" inputmode="numeric" min="0" max="999" required aria-label="Score of ${esc(name(match, n))}" value="${NEEDS_YOU.concat(PLAYED, 'live').includes(match.state) ? match[`participant${n}_score`] ?? '' : ''}">
    <button type="button" class="tc-icon-btn" aria-label="One more for ${esc(name(match, n))}" data-click="TOC.matches.step" data-click-args="[${n},1]"><i data-lucide="plus" aria-hidden="true"></i></button></span>`;
  const choice = (group, value, label, checked) => `<label><input type="radio" name="${group}" value="${value}" ${checked ? 'checked' : ''}><span>${esc(label)}</span></label>`;

  function gamesForm(match) {
    return `<div class="tc-games" role="group" aria-label="Games">${Array.from({ length: match.best_of }, (_, index) => {
      const game = match.game_scores[index] || {};
      const field = (n) => `<input class="tc-input" data-game="${index}" data-side="${n}" type="number" inputmode="numeric" min="0" max="999" value="${game[`p${n}`] ?? ''}" aria-label="Game ${index + 1}, ${esc(name(match, n))}">`;
      const winner = `<select class="tc-input" data-winner="${index}" aria-label="Winner of game ${index + 1}"><option value="">Winner</option>${[1, 2].map((n) => `<option value="${n}" ${game.winner_slot === n ? 'selected' : ''}>${esc(name(match, n))}</option>`).join('')}</select>`;
      return `<div class="tc-games__row"><span>Game ${index + 1}</span>${MOBA ? winner : maps?.length ? `<select class="tc-input" data-map="${index}" aria-label="Map of game ${index + 1}"><option value="">Map</option>${[...new Set([...maps, game.map].filter(Boolean))].map((map) => `<option ${map === game.map ? 'selected' : ''}>${esc(map)}</option>`).join('')}</select>` : '<span></span>'}${field(1)}<i>–</i>${field(2)}</div>`;
    }).join('')}<p class="tc-hint">${MOBA ? 'Pick the winner of each game. The two numbers are kills and are optional. ' : ''}${match.best_of > 1 ? `Leave games that were not played empty. The first to ${Math.floor(match.best_of / 2) + 1} wins.` : ''}</p></div>`;
  }

  function footballForm(match, stats) {
    const cell = ([key, label, max], n) => `<input class="tc-input" type="number" inputmode="numeric" min="0" max="${max}" data-stat="${key}" data-side="${n}" value="${stats[`team${n}`]?.[key] ?? ''}" aria-label="${label}, ${esc(name(match, n))}">`;
    return `<details class="tc-fold" id="match-stats"><summary>Match stats</summary><div class="tc-panel__body">
      <div class="tc-versus"><strong>${esc(name(match, 1))}</strong><span></span><strong>${esc(name(match, 2))}</strong>
      ${FOOTBALL_ROWS.map((item) => `${cell(item, 1)}<span>${item[1]}</span>${cell(item, 2)}`).join('')}<output data-accuracy="1">–</output><span>Pass accuracy</span><output data-accuracy="2">–</output></div>
      <p id="match-stats-check" class="tc-hint is-warn" role="status" hidden></p></div></details>`;
  }

  function resultForm(match) {
    const series = inGames(match);
    const stats = match.lobby_info.football_stats || {};
    const ended = stats.decided_by || 'ft';
    const knockout = !match.draw_allowed;
    const extraTime = TOC.display?.settings()?.match_stats?.extra_time !== false || ended === 'aet';
    const pens = (n) => `<label class="tc-field"><span>${esc(name(match, n))}</span><input class="tc-input" name="pens${n}" type="number" inputmode="numeric" min="0" max="99" value="${ended === 'pens' ? stats[`team${n}`]?.penalties ?? '' : ''}"></label>`;
    return `<form id="match-form" class="tc-panel__body tc-form" data-submit-action="TOC.matches.save">
      ${READS_SCREENSHOTS ? `<div class="tc-shot"><label class="tc-btn"><i data-lucide="scan-line" aria-hidden="true"></i><span>Fill in from a screenshot</span><input id="match-shot" type="file" accept="image/jpeg,image/png,image/webp" class="sr-only"></label><p id="match-shot-note" class="tc-hint" role="status">Optional. The score${TEAM_STATS || FOOTBALL ? ' and the stats are' : ' is'} read from the result screen.</p></div>` : ''}
      <div class="tc-board ${series ? 'is-series' : ''}">${side(match, 1)}${series ? `<output id="match-series" class="tc-board__score">0 – 0</output>` : `${stepper(match, 1)}${stepper(match, 2)}`}${side(match, 2)}</div>
      ${series ? gamesForm(match) : ''}
      ${knockout && FOOTBALL && !series ? `<fieldset class="tc-field"><legend>How it ended</legend><div class="tc-pick">${choice('ended', 'ft', 'Full time', ended === 'ft')}${extraTime ? choice('ended', 'aet', 'Extra time', ended === 'aet') : ''}${choice('ended', 'pens', 'Penalties', ended === 'pens')}</div></fieldset>
        <fieldset id="match-pens" class="tc-field" hidden><legend>Penalty shoot-out</legend><div class="tc-form-row is-two">${pens(1)}${pens(2)}</div></fieldset>`
        : knockout && !series ? `<fieldset id="match-level" class="tc-field" hidden><legend>The score is level. Who goes through?</legend><div class="tc-pick">${choice('through', 1, name(match, 1), match.winner_side === 1)}${choice('through', 2, name(match, 2), match.winner_side === 2)}</div></fieldset>` : ''}
      <p id="match-outcome" class="tc-outcome" role="status"></p>
      ${FOOTBALL && !series ? footballForm(match, stats) : ''}
      ${TEAM_STATS ? `<details class="tc-fold" id="match-players"><summary>Player stats</summary><div id="match-players-body"><div class="tc-skel"><i></i><i></i></div></div></details>` : ''}
      ${isSolo ? `<div class="tc-field"><label for="match-potm">Player of the match</label><select id="match-potm" class="tc-input is-auto">${[[0, 'The winner'], [1, name(match, 1)], [2, name(match, 2)]].map(([value, label]) => `<option value="${value}" ${value === (match.lobby_info.potm || 0) ? 'selected' : ''}>${esc(label)}</option>`).join('')}</select></div>` : ''}
      <div class="tc-field"><label for="match-note">Note for your staff (optional)</label><input id="match-note" class="tc-input" maxlength="500" placeholder="For example: score corrected after the video check"></div>
      <div class="tc-form-foot">${editing ? '<button type="button" class="tc-btn" data-click="TOC.matches.stopEditing">Cancel</button>' : ''}<button type="submit" class="tc-btn tc-btn-primary">Save result</button></div></form>`;
  }

  function savedResult(match) {
    const stats = match.lobby_info.football_stats || {};
    const how = match.state === 'forfeit' ? 'Walkover' : shootout(match) ? `Penalties ${shootout(match)}` : stats.decided_by === 'aet' ? 'After extra time' : '';
    return `<div class="tc-panel__body tc-form"><div class="tc-board is-saved">${side(match, 1)}<div class="tc-board__score">${match.participant1_score ?? 0} – ${match.participant2_score ?? 0}${how ? `<small>${how}</small>` : ''}</div>${side(match, 2)}</div>
      ${match.best_of > 1 && match.game_scores.length ? TOC.facts(match.game_scores.map((game) => [`Game ${game.game}${game.map ? `, ${game.map}` : ''}`, `${game.p1} – ${game.p2}${MOBA ? `, ${name(match, game.winner_slot)} won` : ''}`]), 'is-flush') : ''}
      <p class="tc-outcome is-set">${match.winner_side ? `${esc(name(match, match.winner_side))} won${isSolo ? '' : ' the match'}.` : 'The match ended in a draw.'}</p>
      ${canScore() ? '<div class="tc-form-foot"><button type="button" class="tc-btn" data-click="TOC.matches.edit"><i data-lucide="pencil" aria-hidden="true"></i>Change the result</button></div>' : ''}</div>`;
  }

  function menu(match) {
    const item = (action, icon, label, args = '', tone = '') => `<button type="button" class="${tone}" data-click="TOC.matches.${action}" data-click-args="[${args}]"><i data-lucide="${icon}" aria-hidden="true"></i>${label}</button>`;
    const open = !isPlayed(match) && match.state !== 'cancelled';
    const rows = [
      `<a href="/tournaments/${TOC.slug}/matches/${match.id}/" target="_blank" rel="noopener"><i data-lucide="external-link" aria-hidden="true"></i>See the match page</a>`,
      `<a href="/tournaments/${TOC.slug}/matches/${match.id}/room/?admin=1" target="_blank" rel="noopener"><i data-lucide="door-open" aria-hidden="true"></i>Open the match room</a>`,
      TOC.can('manage_brackets') && TO_PLAY.includes(match.state) && item('changeTime', 'calendar-clock', 'Change the time'),
      canScore() && open && [1, 3, 5, 7].filter((length) => length !== match.best_of).map((length) => item('setLength', 'list-ordered', length === 1 ? 'Make it one game' : `Make it best of ${length}`, length)).join(''),
      canScore() && current.submissions.length && match.state !== 'disputed' && item('openDispute', 'scale', 'Open a dispute'),
      canScore() && known(match) && open && item('openWalkover', 'user-x', 'Someone did not play'),
      canScore() && !TO_PLAY.includes(match.state) && item('restart', 'rotate-ccw', 'Start the match again', '', 'is-danger'),
    ].filter(Boolean);
    return `<details class="tc-menu"><summary class="tc-icon-btn" aria-label="More for this match"><i data-lucide="ellipsis" aria-hidden="true"></i></summary><div>${rows.join('')}</div></details>`;
  }

  function sentRow(sent, match) {
    const [a, b] = sent.side === 2 ? [sent.score_against, sent.score_for] : [sent.score_for, sent.score_against];
    const read = sent.ocr_extracted || {};
    const seen = sent.ocr_status === 'completed' && [read.participant1_score ?? read.home_score, read.participant2_score ?? read.away_score];
    const link = TOC.safeUrl(sent.screenshot_url);
    const open = canScore() && !sent.is_archived && !['finalized', 'rejected'].includes(sent.status);
    return `<div class="tc-row is-wide ${sent.is_archived ? 'is-off' : ''}">${link ? `<a class="tc-thumb" href="${esc(link)}" target="_blank" rel="noopener" aria-label="Open the screenshot"><img src="${esc(link)}" alt="" loading="lazy"></a>` : '<span class="tc-row__icon"><i data-lucide="image-off" aria-hidden="true"></i></span>'}
      <span class="tc-row__main"><strong>${esc(sent.side ? name(match, sent.side) : sent.submitted_by_name)}: ${MOBA && a !== b ? `${esc(name(match, a > b ? 1 : 2))} won` : `${a ?? '–'} – ${b ?? '–'}`}</strong>
        <small>${[sent.game_number && `Game ${sent.game_number}`, TOC.when(sent.submitted_at), !link && 'No screenshot', sent.submitter_notes && `“${esc(sent.submitter_notes)}”`].filter(Boolean).join(', ')}</small>
        ${seen && seen[0] != null ? `<small>The screenshot says ${seen[0]} – ${seen[1]}</small>` : ['pending', 'processing'].includes(sent.ocr_status) ? '<small>Reading the screenshot…</small>' : ''}</span>
      <span class="tc-row__badges">${badge(SENT, sent.status)}</span>
      ${open ? `<span class="tc-row__actions"><button type="button" class="tc-btn is-sm" data-click="TOC.matches.useSent" data-click-args="[${sent.id}]">Use this result</button>${sent.side ? `<button type="button" class="tc-btn is-sm is-quiet" data-click="TOC.matches.sendBack" data-click-args="[${sent.side}]">Ask again</button>` : ''}</span>` : ''}</div>`;
  }

  function sentPanel(match) {
    const { submissions, archived_submissions: before = [], media = [], verification_status: check } = current;
    if (!submissions.length && !media.length && !before.length) return '';
    const verdict = { match: 'Both sent the same score.', mismatch: 'The two scores are different. Look at the screenshots and save the right one.' }[check.code];
    const files = media.map((file) => [TOC.safeUrl(file.file_url || file.url), file]).filter(([link]) => link);
    return `<section class="tc-panel"><div class="tc-panel__head"><h2>What the players sent</h2>${canScore() && submissions.some((sent) => sent.screenshot_url && sent.ocr_status !== 'completed') && READS_SCREENSHOTS ? '<button type="button" class="tc-btn is-sm" data-click="TOC.matches.readSent"><i data-lucide="scan-line" aria-hidden="true"></i>Read the screenshots</button>' : ''}
      </div>${verdict ? `<div class="tc-notice is-flush"><i data-lucide="${check.code === 'match' ? 'check' : 'circle-alert'}" aria-hidden="true"></i><p>${verdict}</p></div>` : ''}
      <div class="tc-rows tc-panel__list">${submissions.map((sent) => sentRow(sent, match)).join('')}
      ${files.map(([link, file]) => `<a class="tc-row" href="${esc(link)}" target="_blank" rel="noopener"><span class="tc-row__icon"><i data-lucide="image" aria-hidden="true"></i></span><span class="tc-row__main"><strong>${esc(file.description || 'Added file')}</strong><small>${TOC.when(file.created_at)}</small></span></a>`).join('')}
      ${before.length ? `<h3 class="tc-rows__title">From before the match was started again</h3>${before.map((sent) => sentRow(sent, match)).join('')}` : ''}</div></section>`;
  }

  function historyPanel() {
    const entries = [
      ...current.evidence_timeline.map((item) => [item.ts, item.detail]),
      ...current.notes.map((item) => [item.created_at, item.text]),
      ...current.disputes.map((item) => [item.opened_at, `Dispute${item.opened_by_name ? ` by ${item.opened_by_name}` : ''}: ${item.description}`]),
    ].sort((a, b) => new Date(b[0]) - new Date(a[0]));
    return `<details class="tc-fold"><summary>History${entries.length ? ` <span class="tc-badge">${entries.length}</span>` : ''}</summary>
      <div class="tc-rows">${entries.map(([time, text]) => `<div class="tc-row"><span class="tc-row__main is-text"><p>${esc(text)}</p><small>${TOC.when(time)}</small></span></div>`).join('') || '<p class="tc-pad tc-hint">Nothing has happened yet.</p>'}</div>
      ${canScore() ? '<form class="tc-pad tc-links" data-submit-action="TOC.matches.addNote"><input id="match-add-note" class="tc-input" maxlength="500" required placeholder="Write a note for your staff" aria-label="Note"><button type="submit" class="tc-btn">Add note</button></form>' : ''}</details>`;
  }

  function showDetail(data) {
    const box = $('match-detail');
    view.dataset.open = data ? data.match.id : '';
    if (!data) { box.innerHTML = `<div class="tc-panel">${TOC.empty('mouse-pointer-click', 'Pick a match', 'Its result, what the players sent and its history open here.')}</div>`; TOC.icons(); return; }
    const { match } = data;
    const royale = isLobby(match);
    const locked = isPlayed(match) && !editing;
    const actions = canScore() && known(match) ? (TO_PLAY.includes(match.state) ? '<button type="button" class="tc-btn" data-click="TOC.matches.start"><i data-lucide="play" aria-hidden="true"></i>Start match</button>'
      : match.state === 'live' ? `<button type="button" class="tc-btn" data-click="TOC.matches.pause"><i data-lucide="${match.is_paused ? 'play' : 'pause'}" aria-hidden="true"></i>${match.is_paused ? 'Continue' : 'Pause'}</button>` : '') : '';
    box.innerHTML = `<button type="button" class="tc-link tc-duo__back" data-click="TOC.matches.close"><i data-lucide="chevron-left" aria-hidden="true"></i>All matches</button>
      <section class="tc-panel"><div class="tc-panel__head"><div><h2>${esc(roundOf(match))}</h2><p>${match.scheduled_time ? TOC.when(match.scheduled_time) : 'No time yet'}${match.best_of > 1 ? `, best of ${match.best_of}` : ''}</p></div>
        <div class="tc-row__actions">${match.is_paused ? '<span class="tc-badge is-warn">Paused</span>' : badge(STATE, match.state)}${actions}${menu(match)}</div></div>
        ${match.state === 'disputed' ? `<div class="tc-notice is-flush"><i data-lucide="scale" aria-hidden="true"></i><p>${current.disputes.some((item) => ['open', 'under_review', 'escalated'].includes(item.status)) ? 'This result is disputed. Saving the right score settles it. <a class="tc-link" href="#disputes">See the dispute</a>' : 'The dispute is settled. Save the right score to finish this match.'}</p></div>` : ''}
        ${royale ? TOC.empty('list-ordered', 'This is a lobby', 'Scores for every squad are entered on the lobby scores screen.') + '<p class="tc-pad"><a class="tc-btn" href="#brackets">Open lobby scores</a></p>'
          : !known(match) ? TOC.empty('hourglass', 'Waiting for the sides', 'You can save a result when both are known.')
            : locked || !canScore() || match.state === 'cancelled' ? savedResult(match) : resultForm(match)}</section>
      ${sentPanel(match)}${historyPanel()}`;
    TOC.icons();
    dirty = false;
    scan = null;
    if ($('match-form')) { outcome(); accuracy(); if (TEAM_STATS) loadPlayers(match); }
  }

  async function load(id) {
    ticket += 1;
    const mine = ticket;
    if (FOOTBALL && !TOC.display.settings()) await TOC.display.load();
    if (maps === null) maps = gameCategory === 'FPS' ? (await api.get('settings/map-pool/').catch(() => [])).filter((map) => map.is_active).map((map) => map.map_name) : [];
    const data = await api.get(`matches/${id}/detail/`);
    if (mine !== ticket) return;
    current = data;
    showDetail(data);
  }

  const leave = async () => !dirty || (await TOC.ask({ title: 'Leave without saving?', message: 'The result you typed is not saved yet.', confirmText: 'Leave' }));

  async function open(id) {
    if (!(await leave())) return;
    editing = false;
    players = null;
    try {
      await load(id);
      if (list) renderList();
      if (matchMedia('(max-width: 860px)').matches) scrollTo(0, 0);
    } catch (e) { TOC.toast(e.message, 'error'); }
  }
  /** A settled dispute still needs its score saved; sentId is the result that stands. */
  async function openSettled(id, sentId) {
    TOC.navigate('matches');
    await open(id);
    if (current?.match.id === id && $('match-form') && current.submissions.some((sent) => sent.id === sentId && sent.score_for !== null)) useSent(sentId);
  }
  async function close() {
    if (!(await leave())) return;
    const id = current?.match.id;
    current = null;
    showDetail(null);
    renderList();
    $('matches-list').querySelector(`[data-click-args="[${id}]"]`)?.scrollIntoView({ block: 'center' });
  }
  const reload = async () => { editing = false; await load(current.match.id); await refresh(); };
  const timeChanged = () => (current && !dirty ? reload() : refresh());
  const edit = () => { editing = true; showDetail(current); $('match-form').querySelector('input[type="number"]').focus(); };
  const stopEditing = () => { editing = false; showDetail(current); };

  /* ── Typing a result ──────────────────────────────────────── */

  const number = (field) => (field && field.value !== '' && Number.isInteger(Number(field.value)) ? Number(field.value) : null);
  const field = (key) => $('match-form').elements[key];
  const statField = (key, n) => $('match-form').querySelector(`[data-stat="${key}"][data-side="${n}"]`);
  const ending = () => field('ended')?.value || 'ft';

  function games() {
    const rows = Array.from({ length: current.match.best_of }, (_, index) => {
      const value = (n) => number($('match-form').querySelector(`[data-game="${index}"][data-side="${n}"]`));
      const winner = Number($('match-form').querySelector(`[data-winner="${index}"]`)?.value) || null;
      return { p1: value(1), p2: value(2), map: $('match-form').querySelector(`[data-map="${index}"]`)?.value || '', ...(MOBA ? { winner } : {}) };
    });
    while (rows.length && rows.at(-1).p1 === null && rows.at(-1).p2 === null && !rows.at(-1).winner) rows.pop();
    return rows;
  }

  /** Who wins with what is typed now. `error` says what is still missing. */
  function result() {
    const { match } = current;
    const won = (n, how = '') => ({ winner: n, text: `${name(match, n)} wins${how}.` });
    if (inGames(match)) {
      const rows = games();
      const wins = [1, 2].map((n) => rows.filter((game) => (MOBA ? game.winner === n : n === 1 ? game.p1 > game.p2 : game.p2 > game.p1)).length);
      $('match-series').textContent = (rows.length ? wins : [match.participant1_score || 0, match.participant2_score || 0]).join(' – ');
      const bad = rows.findIndex((game) => game.p1 === null || game.p2 === null || game.p1 === game.p2);
      if (!rows.length) return { error: MOBA ? 'Pick the winner of each game.' : 'Enter the score of each game.' };
      if (MOBA) {
        const open = rows.findIndex((game) => !game.winner || (game.p1 === null) !== (game.p2 === null));
        if (open >= 0) return { error: rows[open].winner ? `Enter the kills of both sides for game ${open + 1}, or neither.` : `Pick the winner of game ${open + 1}.` };
      } else if (bad >= 0) return { error: rows[bad].p1 !== null && rows[bad].p1 === rows[bad].p2 ? `Game ${bad + 1} cannot end level.` : `Enter both scores for game ${bad + 1}.` };
      if (Math.max(...wins) > match.best_of / 2) return won(wins[0] > wins[1] ? 1 : 2, ` ${Math.max(...wins)}–${Math.min(...wins)}`);
      return { partial: true, text: 'The series goes on. You can save the games played so far.' };
    }
    const [a, b] = [number(field('score1')), number(field('score2'))];
    if (a === null || b === null || a < 0 || b < 0) return { error: 'Enter both scores.' };
    if (ending() === 'pens') {
      const [x, y] = [number(field('pens1')), number(field('pens2'))];
      if (a !== b) return { error: 'Penalties only follow a level score. Enter the score before the shoot-out.' };
      if (x === null || y === null || x === y) return { error: 'Enter the shoot-out score. It cannot be level.' };
      return won(x > y ? 1 : 2, ` ${Math.max(x, y)}–${Math.min(x, y)} on penalties`);
    }
    if (a !== b) return won(a > b ? 1 : 2, ending() === 'aet' ? ' after extra time' : '');
    if (match.draw_allowed) return { winner: 'draw', text: 'The match is a draw.' };
    const through = Number(field('through')?.value);
    return through ? won(through, ' and goes through') : { error: field('ended') ? 'The score is level. Choose “Penalties” and enter the shoot-out.' : 'Pick who goes through.' };
  }

  function outcome() {
    if ($('match-pens')) $('match-pens').hidden = ending() !== 'pens';
    if ($('match-level')) { const a = number(field('score1')); $('match-level').hidden = a === null || a !== number(field('score2')); }
    const now = result();
    $('match-outcome').textContent = now.error || now.text;
    $('match-outcome').classList.toggle('is-set', !now.error);
    $('match-form').querySelector('[type="submit"]').textContent = now.partial ? 'Save games so far' : 'Save result';
  }

  function step(n, change) {
    const input = field(`score${n}`);
    const other = field(`score${n === 1 ? 2 : 1}`);
    input.value = Math.max(0, (number(input) || 0) + change);
    if (other.value === '') other.value = 0;
    dirty = true;
    outcome();
  }

  /** Works out pass accuracy and points at numbers that cannot be right. */
  function accuracy() {
    if (!$('match-stats')) return;
    const { match } = current;
    const wrong = [];
    [1, 2].forEach((n) => {
      const [passes, good] = [number(statField('passes_attempted', n)), number(statField('passes_completed', n))];
      const stored = match.lobby_info.football_stats?.[`team${n}`]?.pass_accuracy_pct;
      $('match-form').querySelector(`[data-accuracy="${n}"]`).textContent = passes && good !== null && good <= passes ? `${Math.round((good * 100) / passes)}%` : passes === null && stored ? `${stored}%` : '–';
      [['shots_on_target', 'shots', 'more shots on target than shots'], ['passes_completed', 'passes_attempted', 'more successful passes than passes']].forEach(([part, whole, text]) => {
        const bad = number(statField(part, n)) !== null && number(statField(whole, n)) !== null && number(statField(part, n)) > number(statField(whole, n));
        statField(part, n).setAttribute('aria-invalid', bad);
        if (bad) wrong.push(`${name(match, n)} has ${text}.`);
      });
    });
    const [p1, p2] = [number(statField('possession_pct', 1)), number(statField('possession_pct', 2))];
    if (p1 !== null && p2 !== null && Math.abs(p1 + p2 - 100) > 1) wrong.push('Possession should add up to 100%.');
    $('match-stats-check').hidden = !wrong.length;
    $('match-stats-check').textContent = wrong.join(' ');
  }

  function footballStats() {
    if (!$('match-stats')) return null;
    const { match } = current;
    const saved = match.lobby_info.football_stats || {};
    const team = (n) => {
      const stats = { display_name: name(match, n) };
      FOOTBALL_ROWS.forEach(([key]) => { const value = number(statField(key, n)); if (value !== null) stats[key] = value; });
      // Older results have a typed pass accuracy without the pass counts.
      if (stats.passes_attempted === undefined && saved[`team${n}`]?.pass_accuracy_pct) stats.pass_accuracy_pct = saved[`team${n}`].pass_accuracy_pct;
      if (ending() === 'pens') stats.penalties = number(field(`pens${n}`));
      return stats;
    };
    const [team1, team2] = [team(1), team(2)];
    const empty = Object.keys(team1).length + Object.keys(team2).length === 2;
    return empty && ending() === 'ft' && !saved.team1 ? null : { team1, team2, has_penalties: ending() === 'pens', decided_by: ending() };
  }

  async function save() {
    const { match } = current;
    const now = result();
    if (now.error) { outcome(); return TOC.toast(now.error, 'warning'); }
    const body = { admin_note: $('match-note').value.trim() };
    if (inGames(match)) body.games = games();
    else Object.assign(body, { participant1_score: number(field('score1')), participant2_score: number(field('score2')), winner_side: now.winner });
    const stats = footballStats();
    if (stats) body.football_stats = stats;
    if ($('match-potm')) body.potm = Number($('match-potm').value);
    // The server may need a while: it moves winners on and tells the players.
    if (!(await act(api.post(`matches/${match.id}/score/`, body, { timeout: 60000 }), now.partial ? 'Games saved.' : 'Result saved.'))) return;
    if (players?.dirty) await act(api.post(`matches/${match.id}/team-5v5-player-stats/`, { participant1_players: readPlayers(1), participant2_players: readPlayers(2) }));
    dirty = false;
    await reload();
  }

  /* ── Player stats of team games ───────────────────────────── */

  async function loadPlayers(match) {
    try {
      players ||= await api.get(`matches/${match.id}/team-5v5-rosters/`);
      if (current?.match.id === match.id) renderPlayers();
    } catch (e) {
      if ($('match-players-body')) $('match-players-body').innerHTML = `<p class="tc-pad tc-hint">${esc(e.message)}</p>`;
    }
  }

  function renderPlayers() {
    const box = $('match-players-body');
    if (!box) return;
    box.innerHTML = [1, 2].map((n) => {
      const people = players[`participant${n}_candidates`] || [];
      const saved = players[`participant${n}_players`] || [];
      const rows = saved.length ? saved : people.map((person) => ({ user_id: person.user_id }));
      const label = (person) => (person.passport_ign && person.platform_name && person.passport_ign.toLowerCase() !== person.platform_name.toLowerCase() ? `${person.passport_ign} (${person.platform_name})` : person.passport_ign || person.platform_name || person.label);
      const options = (chosen) => `<option value="">Pick a player</option>${people.map((person) => `<option value="${person.user_id}" ${person.user_id === chosen ? 'selected' : ''}>${esc(label(person))}</option>`).join('')}${chosen && !people.some((person) => person.user_id === chosen) ? `<option value="${chosen}" selected>Substitute</option>` : ''}`;
      return `<h3 class="tc-rows__title">${esc(name(current.match, n))}</h3><div class="tc-table-wrap"><table class="tc-table tc-players"><thead><tr><th>Player</th>${CHARACTER ? `<th>${CHARACTER}</th>` : ''}${PLAYER_COLUMNS.map(([, short, long]) => `<th title="${long}">${short}</th>`).join('')}</tr></thead>
        <tbody>${Array.from({ length: Math.max(5, Math.min(rows.length, 5)) }, (_, index) => { const player = rows[index] || {}; return `<tr data-player="${n}" data-index="${index}"><td><select class="tc-input" data-key="user_id" aria-label="Player ${index + 1}">${options(player.user_id)}</select>${!player.user_id && player.ign ? `<small class="tc-hint is-warn">Seen as ${esc(player.ign)}</small>` : ''}</td>
          ${CHARACTER ? `<td><input class="tc-input" data-key="agent" maxlength="24" value="${esc(player.agent || '')}" aria-label="${CHARACTER}"></td>` : ''}${PLAYER_COLUMNS.map(([key, , long, max]) => `<td><input class="tc-input" type="number" inputmode="numeric" min="0" max="${max}" data-key="${key}" value="${player[key] ?? ''}" aria-label="${long}"></td>`).join('')}</tr>`; }).join('')}</tbody></table></div>`;
    }).join('');
  }

  function readPlayers(n) {
    return [...$('match-players-body').querySelectorAll(`[data-player="${n}"]`)].map((line) => {
      // Numbers this game has no column for are kept as they were.
      const player = { ...(players[`participant${n}_players`]?.[line.dataset.index] || {}) };
      line.querySelectorAll('[data-key]').forEach((input) => { player[input.dataset.key] = input.dataset.key === 'agent' ? input.value.trim() : Number(input.value || 0); });
      return player;
    });
  }

  /* ── Reading a screenshot ─────────────────────────────────── */

  async function readShot(input) {
    const file = input.files[0];
    input.value = '';
    if (!file) return;
    if (file.size > 8 * 1024 * 1024) return TOC.toast('The screenshot is too large. The limit is 8 MB.', 'warning');
    const id = current.match.id;
    const button = input.closest('label');
    const body = new FormData();
    body.append('match_id', id);
    body.append('screenshot', file);
    button.classList.add('is-loading');
    input.disabled = true;
    $('match-shot-note').textContent = 'Reading the screenshot. This can take up to a minute.';
    try {
      const data = await api.post(`brackets/${TEAM_STATS ? 'team-5v5' : 'sports'}-score-screenshot/`, body, { timeout: 120000 });
      if (current?.match.id === id && $('match-form')) fill(data);
    } catch (e) {
      if (current?.match.id === id && $('match-shot-note')) $('match-shot-note').textContent = 'Nothing was filled in. Type the score yourself.';
      TOC.toast(e.message, 'error');
    } finally {
      button.classList.remove('is-loading');
      input.disabled = false;
    }
  }

  /** Puts a read screenshot into the form. The two sides can be swapped when the names were not recognised. */
  function fill(data, swapped = data.mapping_direction === 'swapped') {
    const game = scan?.data === data ? scan.game : Math.min(games().length, current.match.best_of - 1);
    scan = { data, swapped, game };
    const team = TEAM_STATS;
    const sure = (team ? data.team_mapping_confidence : data.mapping_confidence) === 'high';
    const [first, second] = swapped ? ['away', 'home'] : ['home', 'away'];
    const score = team ? [data.participant1_score ?? data.team_a_score, data.participant2_score ?? data.team_b_score] : [data[`${first}_score`] ?? data.participant1_score, data[`${second}_score`] ?? data.participant2_score];
    if (inGames(current.match)) [1, 2].forEach((n) => { $('match-form').querySelector(`[data-game="${game}"][data-side="${n}"]`).value = score[n - 1] ?? ''; });
    else [1, 2].forEach((n) => { field(`score${n}`).value = score[n - 1] ?? ''; });

    const stats = [data[`${first}_stats`], data[`${second}_stats`]];
    if ($('match-stats') && (stats[0] || stats[1])) {
      stats.forEach((side, index) => FOOTBALL_ROWS.forEach(([key]) => { if (side?.[key] != null) statField(key, index + 1).value = side[key]; }));
      if (data.has_penalties && field('ended')) {
        field('ended').value = 'pens';
        [1, 2].forEach((n) => { field(`pens${n}`).value = stats[n - 1]?.penalties ?? ''; });
      }
      $('match-stats').open = true;
      accuracy();
    }
    if (team && data.participant1_players) {
      players = { ...players, ...data, dirty: true };
      renderPlayers();
      $('match-players').open = true;
    }
    dirty = true;
    outcome();
    $('match-shot-note').innerHTML = `${sure ? 'Filled in from the screenshot. Check it, then save.' : 'Filled in, but the names were not recognised. Check which side is which.'}${team ? '' : ' <button type="button" class="tc-link" data-click="TOC.matches.swapSides">Swap the sides</button>'}`;
    $('match-shot-note').classList.toggle('is-warn', !sure);
  }
  const swapSides = () => fill(scan.data, !scan.swapped);

  /** Fills the form with what one side sent. Nothing is final until the organizer saves. */
  function useSent(id) {
    const sent = current.submissions.find((item) => item.id === id);
    if (isPlayed(current.match) && !editing) edit();
    const [a, b] = sent.side === 2 ? [sent.score_against, sent.score_for] : [sent.score_for, sent.score_against];
    const read = sent.ocr_extracted || {};
    if (sent.ocr_status === 'completed' && [read.mapping_confidence, read.team_mapping_confidence].includes('high') && $('match-shot-note')) fill(read);
    if (inGames(current.match)) {
      const index = (sent.game_number || Math.min(games().length + 1, current.match.best_of)) - 1;
      if (MOBA) $('match-form').querySelector(`[data-winner="${index}"]`).value = a > b ? 1 : 2;
      else [a, b].forEach((value, n) => { $('match-form').querySelector(`[data-game="${index}"][data-side="${n + 1}"]`).value = value; });
    } else [a, b].forEach((value, n) => { field(`score${n + 1}`).value = value; });
    dirty = true;
    outcome();
    $('match-form').scrollIntoView({ block: 'start', behavior: 'smooth' });
    TOC.toast('Filled in. Check it, then save the result.', 'info');
  }

  /* ── Actions ──────────────────────────────────────────────── */

  const run = async (request, done) => { if (await act(request, done)) await reload(); };
  const start = () => run(api.post(`matches/${current.match.id}/mark-live/`), 'The match is live.');
  const pause = () => run(api.post(`matches/${current.match.id}/${current.match.is_paused ? 'resume' : 'pause'}/`), current.match.is_paused ? 'The match continues.' : 'The match is paused.');
  const setLength = (length) => run(api.patch(`matches/${current.match.id}/series/`, { best_of: length }), length === 1 ? 'The match is one game.' : `The match is best of ${length}.`);
  const readSent = () => run(api.post(`matches/${current.match.id}/evidence-action/`, { action: 'rescan' }), 'The screenshots are being read.');
  const changeTime = () => TOC.schedule.openFor(current.match.id);
  const addNote = () => run(api.post(`matches/${current.match.id}/add-note/`, { text: $('match-add-note').value.trim() }), 'Note added.');

  async function sendBack(n) {
    const note = await TOC.ask({ title: `Ask ${name(current.match, n)} to send it again?`, message: 'Their result is sent back and they can add a new one.', confirmText: 'Ask again', danger: false, input: { label: 'Why (kept in the history, optional)', required: false } });
    if (note !== null) await run(api.post(`matches/${current.match.id}/evidence-action/`, { action: 'request_resubmit', side: n, note }), 'They can send a new result now.');
  }
  async function restart() {
    if (!(await TOC.ask({ title: 'Start this match again?', message: 'The score is cleared and the match goes back to “To play”. What the players sent stays in the history.', confirmText: 'Start again' }))) return;
    await run(api.post(`matches/${current.match.id}/reset/`, { confirm_reset: true, confirmation_text: 'RESET' }), 'The match can be played again.');
  }

  function openWalkover() {
    const { match } = current;
    TOC.drawer.open('Someone did not play', `<form id="match-walkover" class="tc-form" data-submit-action="TOC.matches.walkover"><fieldset class="tc-form"><legend class="tc-label mb-2">Who did not show up?</legend>
      ${[1, 2].map((n) => `<label class="toc-stage-choice"><input type="radio" name="absent" value="${match[`participant${n}_id`]}" required><span><strong>${esc(name(match, n))}</strong><small>${esc(name(match, n === 1 ? 2 : 1))} wins the match</small></span></label>`).join('')}</fieldset></form>`,
    '<div class="tc-row__actions"><button type="submit" form="match-walkover" class="tc-btn tc-btn-primary">Save walkover</button></div>');
  }
  async function walkover() {
    const absent = Number(new FormData($('match-walkover')).get('absent'));
    if (await act(api.post(`matches/${current.match.id}/forfeit/`, { forfeiter_id: absent }), 'Walkover saved.')) { TOC.drawer.close(); await reload(); }
  }

  function openDispute() {
    TOC.drawer.open('Open a dispute', `<form id="match-dispute" class="tc-form" data-submit-action="TOC.matches.dispute">
      <div class="tc-field"><label for="dispute-reason">What is wrong</label><select id="dispute-reason" name="reason_code" class="tc-input">${[['score_mismatch', 'The scores do not match'], ['wrong_winner', 'The wrong side won'], ['cheating_suspicion', 'Possible cheating'], ['incorrect_map', 'Wrong map or settings'], ['match_not_played', 'The match was not played'], ['other', 'Something else']].map(([value, label]) => `<option value="${value}">${label}</option>`).join('')}</select></div>
      <div class="tc-field"><label for="dispute-text">What happened</label><textarea id="dispute-text" name="notes" class="tc-input" rows="4" required></textarea></div>
      <p class="tc-hint">The match waits until you settle it in Disputes.</p></form>`,
    '<div class="tc-row__actions"><button type="submit" form="match-dispute" class="tc-btn tc-btn-primary">Open dispute</button></div>');
  }
  async function dispute() {
    const body = { action: 'dispute', ...Object.fromEntries(new FormData($('match-dispute'))) };
    if (await act(api.post(`matches/${current.match.id}/verify/`, body), 'The dispute is open.')) { TOC.drawer.close(); await reload(); }
  }

  /* ── Listening ────────────────────────────────────────────── */

  $('matches-filter').addEventListener('click', (event) => {
    const button = event.target.closest('[data-state]');
    if (button) { filter = button.dataset.state; page = 1; refresh(); }
  });
  $('matches-round').addEventListener('change', () => { page = 1; refresh(); });
  let typing;
  $('matches-find').addEventListener('input', () => { clearTimeout(typing); typing = setTimeout(() => { page = 1; refresh(); }, 300); });
  $('match-detail').addEventListener('input', (event) => {
    const input = event.target;
    if (input.id === 'match-shot') return readShot(input);
    if (!input.closest('#match-form')) return;
    dirty = true;
    if (input.closest('[data-player]')) players.dirty = true;
    if (input.dataset.stat === 'possession_pct') {
      const other = statField('possession_pct', input.dataset.side === '1' ? 2 : 1);
      if ((other.value === '' || other.dataset.auto) && number(input) !== null && number(input) <= 100) { other.value = 100 - number(input); other.dataset.auto = '1'; }
      delete input.dataset.auto;
    }
    if (input.dataset.stat) accuracy(); else outcome();
  });
  document.addEventListener('click', (event) => view.querySelectorAll('.tc-menu[open]').forEach((menuBox) => { if (!menuBox.contains(event.target) || event.target.closest('.tc-menu > div')) menuBox.open = false; }));
  addEventListener('beforeunload', (event) => { if (dirty) event.preventDefault(); });

  const goPage = (to) => { page = to; return refresh(); };
  TOC.matches = { refresh, goPage, open, openSettled, close, edit, stopEditing, step, save, swapSides, useSent, sendBack, readSent, start, pause, setLength, changeTime, timeChanged, addNote, restart, openWalkover, walkover, openDispute, dispute };
  TOC.screen('matches', refresh, 20000);
})();
