/**
 * TOC Bracket: choose the format, draw groups, make the bracket, and follow it. One "next step" at a time.
 * Data: brackets/, brackets/format-config/, groups/, swiss/standings/ and, for battle royale, matches/.
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc, act } = TOC;
  const $ = (id) => document.getElementById(id);
  const body = $('bracket-body');
  if (!body) return;

  let config = null;   // format and its rules
  let bracket = {};    // the knockout or Swiss bracket
  let groups = {};     // groups, league table or battle royale leader board
  let swiss = null;
  let lobbies = [];    // battle royale lobbies
  let view = '';
  let drawn = '';

  const solo = () => TOC.config.isSolo;
  const people = (count) => `${count} ${solo() ? (count === 1 ? 'player' : 'players') : (count === 1 ? 'team' : 'teams')}`;
  const matchesText = (count) => `${count} ${count === 1 ? 'match' : 'matches'}`;
  const button = (label, action, args, extra = '') => `<button type="button" class="tc-btn ${extra}" data-cap-require="manage_brackets" data-click="TOC.brackets.${action}" ${args === undefined ? '' : `data-click-args='${esc(JSON.stringify([args]))}'`}>${esc(label)}</button>`;
  const form = (id) => new FormData($(id));
  const number = (data, key) => Number(data.get(key));

  /* ── Where the competition is ─────────────────────────────── */

  const main = () => (groups.groups || []).filter((group) => group.stage_role !== 'play_in');
  const second = () => (groups.groups || []).find((group) => group.stage_role === 'play_in');
  const played = (list) => list.reduce((sum, group) => [sum[0] + group.matches_completed, sum[1] + group.matches_total], [0, 0]);
  const finished = (list) => { const [done, total] = played(list); return total > 0 && done >= total; };
  const hasGroupsDrawn = () => main().some((group) => group.standings.length);
  const champion = () => bracket.view_model?.champion || lastWinner();
  /** Double elimination: whoever won the grand final, or the decider when it was needed. */
  function lastWinner() {
    const [final, decider] = ['is_gf', 'is_gf_reset'].map((key) => (bracket.nodes || []).find((node) => node[key]));
    const last = decider && !decider.is_bye ? decider : final;
    return last?.winner_id ? { name: last.winner_id === last.participant1_id ? last.participant1_name : last.participant2_name } : null;
  }
  const over = (text) => [text, '<a class="tc-btn tc-btn-primary" href="#results-achievements">Open results and awards</a>'];
  const least = () => (config.tournament_format === 'double_elimination' ? 3 : 2);
  const ready = () => config.confirmed_count >= least();

  /** Steps for the line on top, and the one thing to do next. */
  function progress() {
    const made = !!bracket.exists;
    const step = (label, done, detail = '') => ({ label, done, detail });
    const kind = config.tournament_format;
    const waiting = `You need at least ${least()} confirmed ${solo() ? 'players' : 'teams'} first.`;
    let steps;
    let next = null;
    const goOn = (text, label, action) => {
      if (!ready()) return [waiting, ''];
      if (config.sign_up_open) return ['Sign-up is still open. Close it first: anyone who joins later gets no match.', button('Close sign-up', 'closeSignUp', undefined, 'tc-btn-primary')];
      return [text, button(label, action, undefined, 'tc-btn-primary')];
    };

    if (kind === 'group_playoff') {
      const chance = groups.play_in_stage?.enabled;
      const name = groups.play_in_stage?.name || 'Second chance group';
      const [done, total] = played(main());
      steps = [
        step('Draw the groups', hasGroupsDrawn()),
        step('Group matches', finished(main()), total ? `${done} of ${total} played` : ''),
        ...(chance ? [step(name, second() && finished([second()]))] : []),
        step('Knockout', !!champion(), made ? 'made' : ''),
      ];
      const ties = (groups.groups || []).some((group) => group.unresolved_ties.length);
      if (!groups.exists) next = ['Choose how many groups to play.', button('Set up the groups', 'openFormat', undefined, 'tc-btn-primary')];
      else if (!hasGroupsDrawn()) next = goOn(`${groups.groups.length} groups are waiting for the draw.`, 'Draw the groups', 'openDraw');
      else if (!total) next = [`The groups are drawn. Now make their matches. ${eachMatch()}`, button('Make the matches', 'makeGroupMatches', undefined, 'tc-btn-primary')];
      else if (made) next = publishStep();
      else if (!finished(main())) next = [`Group matches are being played: ${done} of ${total} are finished.`, '<a class="tc-btn" href="#matches">Open matches</a>'];
      else if (ties) next = ['Some players are level. Decide their order below.', ''];
      else if (chance && !second()) next = [`The groups are finished. Now make the ${name}.`, button('Check and make it', 'openSecondChance', undefined, 'tc-btn-primary')];
      else if (chance && !finished([second()])) next = [`${name} is being played.`, '<a class="tc-btn" href="#matches">Open matches</a>'];
      else next = ['The groups are finished. Now make the knockout.', button('Make the knockout', 'openKnockout', undefined, 'tc-btn-primary')];
    } else if (kind === 'round_robin' || kind === 'battle_royale') {
      const royale = kind === 'battle_royale';
      const scored = lobbies.filter((item) => item.state === 'completed').length;
      const [done, total] = royale ? [scored, lobbies.length] : played(groups.groups || []);
      steps = [step(royale ? 'Make the lobbies' : 'Make the matches', made), step(royale ? 'Enter the scores' : 'Play', total > 0 && done >= total, total ? `${done} of ${total}` : '')];
      if (!made) next = goOn(royale ? 'Every team plays in every lobby.' : `Everyone plays everyone. ${eachMatch()}`, steps[0].label, 'makeLeague');
      else if (done < total) next = royale ? [`${total - done} ${total - done === 1 ? 'lobby has' : 'lobbies have'} no scores yet.`, ''] : [`${done} of ${total} matches are finished.`, '<a class="tc-btn" href="#matches">Open matches</a>'];
      else next = over(`${royale ? 'Every lobby is scored' : 'Every match is played'}. Check the table, then publish the results.`);
    } else if (kind === 'swiss') {
      const now = swiss?.current_round || 0;
      const total = swiss?.total_rounds || 0;
      const open = (bracket.nodes || []).filter((node) => node.round_number === now && !node.is_bye && !node.winner_id).length;
      steps = made ? Array.from({ length: total }, (_, index) => step(`Round ${index + 1}`, index + 1 < now || (index + 1 === now && !open))) : [step('Make round 1', false)];
      if (!made) next = goOn('Round 1 pairs everyone. Later rounds pair equal records.', 'Make round 1', 'openMake');
      else if (open) next = [`${matchesText(open)} left in round ${now}.`, '<a class="tc-btn" href="#matches">Open matches</a>'];
      else if (now < total) next = [`Round ${now} is finished.`, button(`Make round ${now + 1}`, 'nextRound', undefined, 'tc-btn-primary')];
      else next = over('The last round is finished. Check the table, then publish the results.');
    } else {
      steps = [step('Make the bracket', made), step('Publish', !!bracket.bracket?.is_finalized), step('Play', !!champion())];
      if (!made) next = goOn(`${people(config.confirmed_count)} are confirmed.`, 'Make the bracket', 'openMake');
      else next = publishStep();
    }
    return { steps, next };
  }

  function publishStep() {
    if (champion()) return over(`${champion().name} wins the event. Check the places, then publish the results.`);
    if (!bracket.bracket?.is_finalized) return ['Publish the bracket to notify every player. It cannot be changed after that.', button('Publish the bracket', 'publish', undefined, 'tc-btn-primary')];
    return ['The bracket is published. Winners move on by themselves.', '<a class="tc-btn" href="#matches">Open matches</a>'];
  }

  /* ── Draw the screen ──────────────────────────────────────── */

  function render() {
    const { steps, next } = progress();
    const current = steps.findIndex((item) => !item.done);
    $('bracket-stages').innerHTML = steps.map((item, index) => `<li data-state="${item.done ? 'done' : index === current ? 'now' : 'up'}" ${index === current ? 'aria-current="step"' : ''}>
      <span class="tc-track__dot">${item.done ? '<i data-lucide="check" aria-hidden="true"></i>' : ''}</span><span>${esc(item.label)}${item.detail ? `<small>${esc(item.detail)}</small>` : ''}</span></li>`).join('');
    $('bracket-next').classList.toggle('hidden', !next);
    if (next) $('bracket-next').innerHTML = `<p><strong>Next</strong>${esc(next[0])}</p>${next[1]}`;
    $('bracket-about').textContent = `${FORMATS[config.tournament_format]?.[0] || 'Format'}, ${people(config.confirmed_count)} confirmed`;

    const both = hasGroupsDrawn() && bracket.exists && config.tournament_format === 'group_playoff';
    const shown = both ? view || 'knockout' : hasGroupsDrawn() || !bracket.exists ? 'groups' : 'knockout';
    $('bracket-view').hidden = !both;
    $('bracket-view').querySelectorAll('button').forEach((item) => item.setAttribute('aria-pressed', item.dataset.view === shown));
    renderRestart();

    // Redrawing would lose the organizer's place in the tree or a half-filled tie form.
    const picture = JSON.stringify([shown, config, bracket, groups, swiss, lobbies]);
    if (picture !== drawn && !body.contains(document.activeElement)) {
      drawn = picture;
      if (config.tournament_format === 'battle_royale') body.innerHTML = bracket.exists ? royale() : waitingArt('crosshair', 'No lobbies yet');
      else if (config.tournament_format === 'swiss') body.innerHTML = bracket.exists ? swissView() : waitingArt('rows-3', 'No rounds yet');
      else if (shown === 'groups') body.innerHTML = hasGroupsDrawn() ? groupCards() : waitingArt('git-branch', config.tournament_format === 'group_playoff' ? 'The groups are not drawn yet' : 'Nothing is made yet');
      else drawKnockout();
    }
    TOC.icons();
  }

  const waitingArt = (icon, title) => `<div class="tc-card">${TOC.empty(icon, title, 'Follow the next step above. Matches show up here after that.')}</div>`;

  function groupCards() {
    const list = groups.groups;
    const audit = groups.stage?.draw_audit;
    const card = (group) => `<section class="tc-panel"><div class="tc-panel__head"><h2>${esc(group.name)}</h2><span class="tc-hint">${group.matches_total ? `${group.matches_completed} of ${group.matches_total} played` : 'No matches yet'}</span></div>
      ${group.unresolved_ties.map((tie, index) => tieForm(group, tie, index)).join('')}
      <ol class="tc-pool">${group.standings.map((row, index) => `<li><span class="tc-rank ${row.is_advancing || index < group.advancement_count ? 'is-in' : ''}">${row.rank || index + 1}</span><strong>${esc(row.team_name)}</strong><b>${row.points}</b></li>`).join('')}</ol></section>`;
    return `<div class="tc-pools">${list.map(card).join('')}</div>
      <p class="tc-hint tc-pools__note">Green places go through${audit?.seed_hash ? `. Draw proof: <code title="${esc(audit.seed_hash)}">${esc(audit.seed_hash.slice(0, 12))}…</code>` : ''}. <a class="tc-link" href="#standings">Full tables</a></p>`;
  }

  function tieForm(group, tie, index) {
    const id = `tie-${group.id}-${index}`;
    return `<form id="${id}" class="tc-tie-form tc-form" data-cap-require="manage_brackets" data-submit-action="TOC.brackets.saveTie" data-submit-args="[${Number(group.id)}, ${index}]">
      <div><strong>These ${solo() ? 'players' : 'teams'} are level</strong><p class="tc-hint">Points, goals and head to head are all equal. Play one more match or use your published rule, then set the order.</p></div>
      ${tie.map((row) => `<label class="tc-option"><span><strong>${esc(row.name)}</strong></span><select class="tc-input" name="p${row.participant_id}" required><option value="">Place</option>${tie.map((_, place) => `<option>${place + 1}</option>`).join('')}</select></label>`).join('')}
      <div class="tc-field"><label for="${id}-why">How it was decided</label><input id="${id}-why" name="reason" class="tc-input" maxlength="500" required placeholder="For example: deciding match, 2–1"></div>
      <div><button type="submit" class="tc-btn tc-btn-primary">Save the order</button></div></form>`;
  }

  async function saveTie(groupId, index) {
    const data = form(`tie-${groupId}-${index}`);
    const places = [...data].filter(([key]) => key.startsWith('p')).map(([key, place]) => [Number(key.slice(1)), Number(place)]);
    if (new Set(places.map(([, place]) => place)).size !== places.length) return TOC.toast('Give each one a different place.', 'error');
    const order = places.sort((a, b) => a[1] - b[1]).map(([id]) => id);
    if (await act(api.post('groups/resolve-tie/', { group_id: groupId, order, reason: data.get('reason') }), 'Order saved.')) { document.activeElement?.blur(); return refresh(); }
  }

  /* ── Knockout and Swiss ───────────────────────────────────── */

  function drawKnockout() {
    if (bracket.view_model && window.OLBracket) {
      body.innerHTML = '<div class="tc-card tc-tree-card toc-olb"><div></div></div>';
      window.OLBracket.mount(body.querySelector('.tc-tree-card > div'), bracket.view_model);
      return;
    }
    // Double elimination: two trees side by side do not fit one drawing, so each is a row of rounds.
    const nodes = (bracket.nodes || []).filter((node) => !node.is_bye || node.is_gf_reset);
    if (!nodes.length) { body.innerHTML = `<div class="tc-card">${TOC.empty('git-branch', 'This bracket has no matches', 'Delete it under "Start over" and make it again.')}</div>`; return; }
    const lower = nodes.filter((node) => node.bracket_type === 'losers');
    const upper = nodes.filter((node) => node.bracket_type !== 'losers' && !node.is_gf && !node.is_gf_reset);
    const last = nodes.filter((node) => node.is_gf || node.is_gf_reset);
    // The same names as in the match list.
    const NAMES = ['final', 'semifinal', 'quarterfinal'];
    const fromEnd = (list, round) => Math.max(...list.map((node) => node.round_number)) - round;
    const tree = (title, hint, list, name) => (list.length ? `<section class="tc-panel"><div class="tc-panel__head"><h2>${title}</h2><span class="tc-hint">${hint}</span></div><div class="tc-tree">${byRound(list).map(([round, items]) => `<div><h3>${name(round, items)}</h3>${items.map(tie).join('')}</div>`).join('')}</div></section>` : '');
    body.innerHTML = `<div class="tc-stack">
      ${tree('Upper bracket', 'Nobody here has lost yet', upper, (round) => `Upper ${NAMES[fromEnd(upper, round)] || `round ${round}`}`)}
      ${tree('Lower bracket', 'One more loss and they are out', lower, (round) => `Lower ${NAMES.slice(0, 2)[fromEnd(lower, round)] || `round ${round}`}`)}
      ${tree('Grand final', 'The second match is played only if the lower side wins the first', last, (_, items) => (items[0].is_gf_reset ? 'Decider' : 'Grand final'))}</div>`;
  }

  function byRound(nodes) {
    const rounds = new Map();
    nodes.forEach((node) => rounds.set(node.round_number, [...(rounds.get(node.round_number) || []), node]));
    return [...rounds].sort((a, b) => a[0] - b[0]);
  }

  function tie(node) {
    const match = node.match;
    const done = match?.state === 'completed' || match?.state === 'forfeit';
    const side = (index) => {
      const won = node.winner_id && node.winner_id === node[`participant${index}_id`];
      return `<span class="${won ? 'is-won' : ''}"><span>${esc(node[`participant${index}_name`] || (node.is_gf_reset ? 'Only if needed' : 'To be decided'))}</span>${done ? `<b>${esc(match[`participant${index}_score`])}</b>` : ''}</span>`;
    };
    const time = match?.scheduled_time || node.planned_time;
    const label = match?.state === 'live' ? '<em class="tc-badge is-bad">Live</em>' : done ? '' : `<small>${time ? TOC.when(time) : node.is_gf_reset ? '' : 'No time yet'}</small>`;
    return `<${match ? `button type="button" data-click="TOC.brackets.openMatch" data-click-args="[${match.id}]"` : 'div'} class="tc-tie">${side(1)}${side(2)}${label}</${match ? 'button' : 'div'}>`;
  }

  const openMatch = (id) => { TOC.navigate('matches'); setTimeout(() => TOC.matches?.open(id), 300); };

  function swissView() {
    return `<div class="tc-split"><div class="tc-stack">${byRound(bracket.nodes || []).reverse().map(([round, items]) => `<section class="tc-panel"><div class="tc-panel__head"><h2>Round ${round}</h2></div><div class="tc-ties">${items.map(tie).join('')}</div></section>`).join('')}</div>
      <section class="tc-panel"><div class="tc-panel__head"><h2>Table</h2></div><div class="tc-standings"><table class="tc-table"><thead><tr><th class="is-num">#</th><th>${solo() ? 'Player' : 'Team'}</th><th class="is-num">Won</th><th class="is-num">Lost</th><th class="is-num" title="How many wins their opponents have. It splits equal records.">Rivals' wins</th></tr></thead>
      <tbody>${(swiss?.standings || []).map((row, index) => `<tr><td class="is-num"><span class="tc-rank">${index + 1}</span></td><td><strong>${esc(row.name)}</strong></td><td class="is-num is-key">${row.wins}</td><td class="is-num">${row.losses}</td><td class="is-num">${row.buchholz}</td></tr>`).join('')}</tbody></table></div></section></div>`;
  }

  const nextRound = async () => { if (await act(api.post('swiss/advance-round/', {}), 'The next round is ready.')) return refresh(); };

  /* ── Battle royale lobbies ────────────────────────────────── */

  const squads = () => (groups.groups?.[0]?.standings || []).map((row) => ({ id: row.team_id || row.user_id, name: row.team_name }));

  function royale() {
    return `<section class="tc-panel"><div class="tc-panel__head"><h2>Lobbies</h2><a class="tc-link" href="#standings">Leader board</a></div><div class="tc-rows tc-panel__list">${lobbies.map((lobby) => {
      const done = lobby.state === 'completed';
      return `<div class="tc-row"><span class="tc-row__icon ${done ? 'is-good' : ''}"><i data-lucide="${done ? 'check' : 'crosshair'}" aria-hidden="true"></i></span>
        <span class="tc-row__main"><strong>Lobby ${esc(lobby.lobby_info.session_number)}</strong><small>${esc([lobby.scheduled_time && TOC.when(lobby.scheduled_time), lobby.lobby_info.map_name, !done && lobby.lobby_info.lobby_code && `Room ${lobby.lobby_info.lobby_code}`].filter(Boolean).join(', ') || 'No time set')}</small></span>
        ${done ? '' : `<span class="tc-row__badges"><span class="tc-badge ${lobby.lobby_info.lobby_code ? 'is-good' : ''}">${lobby.lobby_info.lobby_code ? 'Room open' : 'No scores yet'}</span></span>`}
        <span class="tc-row__actions">${done ? '' : button('Room details', 'openRoom', lobby.id, 'is-sm')}${button(done ? 'Change scores' : 'Enter scores', 'openScores', lobby.id, 'is-sm')}</span></div>`;
    }).join('')}</div></section>`;
  }

  function openRoom(id) {
    const { lobby_info: info } = lobbies.find((item) => item.id === id);
    const field = (name, label, value, hint = '') => `<div class="tc-field"><label for="room-${name}">${label}</label><input id="room-${name}" name="${name}" class="tc-input" maxlength="60" autocomplete="off" value="${esc(value || '')}">${hint}</div>`;
    TOC.drawer.open(`Lobby ${info.session_number} room`, `<form id="lobby-room" class="tc-form" data-submit-action="TOC.brackets.saveRoom" data-submit-args="[${id}]">
      <p class="tc-hint">Make the room in the game first. Confirmed ${solo() ? 'players' : 'teams'} see these details in their Hub and get a notification.</p>
      ${field('lobby_code', 'Room ID', info.lobby_code)}${field('password', 'Password', info.password)}${field('map_name', 'Map (optional)', info.map_name)}
      <p class="tc-hint">To hide the room again, empty the room ID and save.</p></form>`,
    `<div class="tc-row__actions"><button type="submit" form="lobby-room" class="tc-btn tc-btn-primary">Save and tell the ${solo() ? 'players' : 'teams'}</button></div>`);
  }

  async function saveRoom(id) {
    const data = Object.fromEntries(form('lobby-room'));
    if (!(await act(api.post('brackets/br-room/', { match_id: id, ...data }), (result) => (result.notified ? `Saved. ${result.notified} people were told.` : 'Saved.')))) return;
    TOC.drawer.close();
    document.activeElement?.blur();
    return refresh();
  }

  const scoreCell = (row, key, label, min, before) => `<td><input type="number" class="tc-input" name="${key}-${row.id}" min="${min}" max="100" inputmode="numeric" aria-label="${label} of ${esc(row.name)}" value="${before[row.id]?.[key] ?? ''}"></td>`;

  function openScores(id) {
    const lobby = lobbies.find((item) => item.id === id);
    const before = Object.fromEntries((lobby.game_scores?.br_results || []).map((row) => [row.participant_id, row]));
    TOC.drawer.open(`Lobby ${lobby.lobby_info.session_number} scores`, `<form id="lobby-scores" class="tc-form" data-submit-action="TOC.brackets.saveScores" data-submit-args="[${id}]">
      <label class="tc-option"><span><strong>Read a screenshot</strong><small>Fills in places and kills. Check them before you save.</small></span><span class="tc-btn is-sm">Choose picture<input type="file" class="sr-only" accept="image/png,image/jpeg,image/webp" data-scan="${id}"></span></label>
      <div class="tc-field"><label for="lobby-map">Map (optional)</label><input id="lobby-map" name="map" class="tc-input" maxlength="60" value="${esc(lobby.lobby_info.map_name || '')}"></div>
      <div class="tc-table-wrap"><table class="tc-table tc-score-table"><thead><tr><th>${solo() ? 'Player' : 'Team'}</th><th>Place</th><th>Kills</th></tr></thead><tbody>
      ${squads().map((row) => `<tr><td><strong>${esc(row.name)}</strong></td>${scoreCell(row, 'placement', 'Place', 1, before)}${scoreCell(row, 'kills', 'Kills', 0, before)}</tr>`).join('')}</tbody></table></div>
      <p class="tc-hint">Leave the place empty for ${solo() ? 'a player' : 'a team'} that did not play.</p></form>`,
    '<div class="tc-row__actions"><button type="submit" form="lobby-scores" class="tc-btn tc-btn-primary">Save scores</button></div>');
  }

  async function scan(input) {
    const upload = new FormData();
    upload.append('match_id', input.dataset.scan);
    upload.append('screenshot', input.files[0]);
    const label = input.parentElement;
    label.setAttribute('aria-busy', 'true');
    const result = await act(api.post('brackets/br-score-screenshot/', upload), (data) => `Read ${data.results.length} rows. Check them before you save.`);
    label.removeAttribute('aria-busy');
    if (!result) return;
    const fields = $('lobby-scores')?.elements;
    if (!fields) return;
    result.results.forEach((row) => ['placement', 'kills'].forEach((key) => { if (fields[`${key}-${row.participant_id}`]) fields[`${key}-${row.participant_id}`].value = row[key] ?? ''; }));
    if (result.map_name && !fields.map.value) fields.map.value = result.map_name;
  }

  async function saveScores(id) {
    const data = form('lobby-scores');
    const results = squads().filter((row) => data.get(`placement-${row.id}`)).map((row) => ({ participant_id: row.id, placement: number(data, `placement-${row.id}`), kills: number(data, `kills-${row.id}`) }));
    if (!results.length) return TOC.toast('Enter at least one place.', 'error');
    const twice = results.find((row, index) => results.findIndex((other) => other.placement === row.placement) !== index);
    if (twice) return TOC.toast(`Two rows have place ${twice.placement}.`, 'error');
    if (!(await act(api.post('brackets/br-score-entry/', { match_id: id, results, map_name: data.get('map').trim() }), 'Scores saved.'))) return;
    TOC.drawer.close();
    document.activeElement?.blur();  // or render() keeps the old list
    return refresh();
  }

  /* ── Making things ────────────────────────────────────────── */

  const choice = (name, value, title, text, checked) => `<label class="toc-stage-choice"><input type="radio" name="${name}" value="${value}" ${checked ? 'checked' : ''}><span><strong>${esc(title)}</strong><small>${esc(text)}</small></span></label>`;
  const thirdPlace = '<label class="tc-option"><span><strong>Match for third place</strong><small>The two semi-final losers play once more</small></span><input type="checkbox" name="third" class="toc-switch" role="switch"></label>';
  const LENGTHS = { bo1: 'One game', bo3: 'Best of 3', bo5: 'Best of 5', bo7: 'Best of 7' };
  const eachMatch = () => `Each match is ${(LENGTHS[config.match_format] || LENGTHS.bo1).toLowerCase()}; you can change that in Settings.`;
  const lengthField = () => `<div class="tc-field"><label for="make-length">Length of each match</label><select id="make-length" name="length" class="tc-input is-auto">${Object.entries(LENGTHS).map(([value, label]) => `<option value="${value}" ${value === config.match_format ? 'selected' : ''}>${label}</option>`).join('')}</select><p class="tc-hint">You can make one match longer later, for example the final.</p></div>`;
  const foot = (id, label) => `<div class="tc-row__actions"><button type="submit" form="${id}" class="tc-btn tc-btn-primary">${esc(label)}</button></div>`;

  function openMake() {
    const swissRound = config.tournament_format === 'swiss';
    TOC.drawer.open(swissRound ? 'Make round 1' : 'Make the bracket', `<form id="bracket-make" class="tc-form" data-submit-action="TOC.brackets.make">
      <fieldset class="tc-field"><legend>Who meets whom first</legend>
        ${choice('order', 'slot-order', 'By sign-up order', 'First to sign up gets the best place', true)}
        ${choice('order', 'random', 'Random draw', 'The computer mixes everyone')}
        ${solo() ? '' : choice('order', 'ranked', 'By team ranking', 'The strongest teams meet late. Every team needs a ranking')}
        ${choice('order', 'manual', 'By your seed numbers', 'You decide who is strongest')}</fieldset>
      <div>${button('Set seed numbers', 'openSeeds', undefined, 'is-sm')}</div>
      ${lengthField()}
      ${config.tournament_format === 'single_elimination' ? thirdPlace : ''}
      <p class="tc-hint">Matches are made straight away from the ${people(config.confirmed_count)} confirmed now.</p></form>`, foot('bracket-make', swissRound ? 'Make round 1' : 'Make the bracket'));
  }
  async function make() {
    const data = form('bracket-make');
    const body = { seeding_method: data.get('order'), match_format: data.get('length'), ...(data.get('third') ? { third_place_match_enabled: true } : {}) };
    if (await act(api.post('brackets/generate/', body), 'Done. The matches are ready.')) { TOC.drawer.close(); return refresh(); }
  }

  async function closeSignUp() {
    const sure = await TOC.ask({ title: 'Close sign-up?', message: 'Nobody can join or change their entry after this. You can open it again with a later closing date in Settings.', confirmText: 'Close sign-up', danger: false });
    if (sure && await act(api.post('lifecycle/transition/', { to_status: 'registration_closed' }), 'Sign-up is closed.')) window.location.reload(); // the server renders the actions for the new stage
  }

  async function makeLeague() {
    const royaleEvent = config.tournament_format === 'battle_royale';
    const sure = await TOC.ask({ title: royaleEvent ? 'Make the lobbies?' : 'Make the matches?', message: `They are made from the ${people(config.confirmed_count)} confirmed now. Late sign-ups are not added.`, confirmText: 'Make them', danger: false });
    if (sure && await act(api.post('brackets/generate/'), royaleEvent ? 'The lobbies are ready.' : 'The matches are ready.')) return refresh();
  }

  async function openSeeds() {
    const page = (number) => api.get(`participants/?status=confirmed&ordering=registered_at&page=${number}`);
    const first = await act(page(1));
    const rest = first && await act(Promise.all(Array.from({ length: first.pages - 1 }, (_, index) => page(index + 2))));
    if (!rest) return;
    const rows = [first, ...Object.values(rest)].flatMap((item) => item.results);
    TOC.drawer.open('Seed numbers', `<form id="bracket-seeds" class="tc-form" data-submit-action="TOC.brackets.saveSeeds"><p class="tc-hint">1 is the strongest. Leave a number empty and that ${solo() ? 'player' : 'team'} comes after the numbered ones, by sign-up order.</p>
      <div class="tc-table-wrap"><table class="tc-table tc-score-table"><thead><tr><th>${solo() ? 'Player' : 'Team'}</th><th>Seed</th></tr></thead><tbody>
      ${rows.map((row) => `<tr><td><strong>${esc(row.participant_name)}</strong></td><td><input type="number" class="tc-input" min="1" max="${rows.length}" inputmode="numeric" name="${row.id}" data-signed="${esc(row.registered_at || '')}" aria-label="Seed of ${esc(row.participant_name)}" value="${row.seed ?? ''}"></td></tr>`).join('')}</tbody></table></div></form>`, foot('bracket-seeds', 'Save seeds'));
  }
  async function saveSeeds() {
    const fields = [...$('bracket-seeds').elements].filter((field) => field.name);
    const given = fields.filter((field) => field.value).map((field) => field.value);
    if (new Set(given).size !== given.length) return TOC.toast('Give each one a different number.', 'error');
    // Everyone gets a number, so a late sign-up cannot slip between two seeds.
    const seeds = fields.sort((a, b) => (Number(a.value) || Infinity) - (Number(b.value) || Infinity) || a.dataset.signed.localeCompare(b.dataset.signed)).map((field, index) => ({ registration_id: Number(field.name), seed: index + 1 }));
    if (!(await act(api.put('brackets/seeds/', { seeds }), 'Seeds saved.'))) return;
    openMake();
    $('bracket-make').elements.order.value = 'manual';
  }

  function openDraw() {
    const director = `/tournaments/${TOC.slug}/draw/director/`;
    TOC.drawer.open('Draw the groups', `<form id="bracket-draw" class="tc-form" data-submit-action="TOC.brackets.draw">
      <p>${people(config.confirmed_count)} go into ${groups.groups.length} groups at random.</p>
      <label class="tc-option"><span><strong>Tell everyone when it is done</strong><small>In their notifications and by email</small></span><input type="checkbox" name="tell" class="toc-switch" role="switch" checked></label></form>
      <hr class="tc-line"><h3>Or draw it live</h3><p class="tc-hint">Open the draw stage, share the viewer link and pull names one by one in front of everyone.</p>
      <div class="tc-row__actions mt-3"><a class="tc-btn" href="${director}" target="_blank" rel="noopener">Open the draw stage</a><a class="tc-btn is-quiet" href="/tournaments/${TOC.slug}/draw/live/" target="_blank" rel="noopener">Viewer page</a></div>`, foot('bracket-draw', 'Draw now'));
  }
  async function draw() {
    const tell = !!form('bracket-draw').get('tell');
    if (await act(api.post('groups/draw/', { method: 'random', notify_participants: tell, force_email: tell }), 'The groups are drawn.')) { TOC.drawer.close(); return refresh(); }
  }

  async function makeGroupMatches() {
    const twice = groups.stage?.format === 'double_round_robin';
    if (await act(api.post('groups/generate-matches/', { rounds: twice ? 2 : 1 }), (data) => `${matchesText(data.generated_matches || played(main())[1])} made. Set their times in Schedule.`)) return refresh();
  }

  async function openSecondChance() {
    const plan = await act(api.get('groups/play-in/preview/'));
    if (!plan) return;
    const list = (title, rows) => `<div><h3>${esc(title)}</h3><ul class="tc-pool">${rows.map((row) => `<li><strong>${esc(row.name)}</strong><small>${esc(row.group_name)}, place ${row.rank}</small></li>`).join('')}</ul></div>`;
    TOC.drawer.open(plan.config.name, `<form id="bracket-second" class="tc-form" data-submit-action="TOC.brackets.makeSecondChance">${blockers(plan.blockers)}
      ${list('Play in this group', plan.play_in_qualifiers)}${list('Already in the knockout', plan.direct_qualifiers)}</form>`, plan.ready && !plan.already_generated ? foot('bracket-second', 'Make this group') : '');
  }
  async function makeSecondChance() {
    if (await act(api.post('groups/play-in/generate/', {}), (data) => `${matchesText(data.matches_created || 0)} made.`)) { TOC.drawer.close(); return refresh(); }
  }

  async function openKnockout() {
    const plan = await act(api.get('brackets/knockout-preview/'));
    if (!plan) return;
    const name = (row) => (row ? esc(row.name) : '<em>Free round</em>');
    TOC.drawer.open('Make the knockout', `<form id="bracket-knockout" class="tc-form" data-submit-action="TOC.brackets.makeKnockout">${blockers(plan.blockers)}
      <p>${people(plan.total_qualifiers)} go through. Group results are locked after this.</p>
      ${groups.playoff_cross_group ? '' : `<div><h3>First round</h3><ul class="tc-pool">${(plan.projected_round1_matchups || []).map((row) => `<li><strong>${name(row.participant1)}</strong><small>against</small><strong>${name(row.participant2)}</strong></li>`).join('')}</ul></div>`}
      ${lengthField()}${thirdPlace}</form>`, plan.ready ? foot('bracket-knockout', 'Make the knockout') : '');
  }
  async function makeKnockout() {
    const body = { match_format: form('bracket-knockout').get('length'), seeding_method: groups.playoff_cross_group ? 'playoff_cross_group' : 'group_standings', ...(form('bracket-knockout').get('third') ? { third_place_match_enabled: true } : {}) };
    if (await act(api.post('brackets/generate/', body), 'The knockout is ready.')) { TOC.drawer.close(); view = 'knockout'; return refresh(); }
  }
  const blockers = (list) => (list?.length ? `<div class="tc-notice is-danger is-flush"><i data-lucide="triangle-alert" aria-hidden="true"></i><p>${list.map(esc).join('<br>')}</p></div>` : '');

  async function publish() {
    const sure = await TOC.ask({ title: 'Publish the bracket?', message: 'Every player gets a notification. To change the bracket later you have to start it over.', confirmText: 'Publish', danger: false });
    if (sure && await act(api.post('brackets/publish/'), 'The bracket is published.')) return refresh();
  }

  /* ── Start over ───────────────────────────────────────────── */

  const RESTART = {
    bracket: ['Delete the bracket', 'All its matches and results are deleted.', 'brackets/reset/'],
    league: ['Delete all matches', 'All matches, results and the table are deleted.', 'brackets/reset/'],
    second: ['Delete the second chance group', 'Its matches and results are deleted.', 'groups/play-in/reset/'],
    groups: ['Undo the draw', 'All group matches and results are deleted.', 'groups/reset/'],
  };
  function renderRestart() {
    const league = ['round_robin', 'battle_royale'].includes(config.tournament_format);
    const kinds = league ? (bracket.exists ? ['league'] : []) : [...(bracket.exists ? ['bracket'] : []), ...(second() && !bracket.exists ? ['second'] : []), ...(hasGroupsDrawn() && !bracket.exists && !second() ? ['groups'] : [])];
    $('bracket-restart').hidden = !kinds.length;
    $('bracket-restart').querySelector('.tc-rows').innerHTML = kinds.map((kind) => `<div class="tc-row"><span class="tc-row__main"><strong>${RESTART[kind][0]}</strong><small>${RESTART[kind][1]}</small></span><span class="tc-row__actions">${button('Delete', 'restart', kind, 'is-danger is-sm')}</span></div>`).join('');
  }
  async function restart(kind, force = false) {
    const [title, message, path] = RESTART[kind];
    const word = await TOC.ask({ title: `${title}?`, message: force ? 'Matches are already played. Their results are gone for good.' : `${message} This cannot be undone.`, confirmText: 'Delete', input: { label: 'Type DELETE to confirm' } });
    if (!word) return;
    if (word.trim().toUpperCase() !== 'DELETE') return TOC.toast('Nothing was deleted. Type DELETE to confirm.', 'info');
    try {
      await api.post(path, force ? { force: true } : {});
      TOC.toast('Deleted.', 'success');
      return refresh();
    } catch (e) {
      const code = e.payload?.code;
      if (code === 'fixtures_in_progress' && !force) return restart(kind, true);
      TOC.toast({
        force_requires_admin: 'Matches are already played, so only an OwnLobby admin can delete this.',
        tournament_finalized: 'This event is finished, so its results are locked.',
      }[code] || e.message, 'error');
    }
  }

  /* ── Format and rules ─────────────────────────────────────── */

  const FORMATS = {
    single_elimination: ['Knockout', 'Lose once and you are out. The quickest format.'],
    double_elimination: ['Double elimination', 'Out after two losses, so one bad match is not the end.'],
    group_playoff: ['Groups, then knockout', 'Everyone gets a few matches first. The best go to the knockout.'],
    round_robin: ['League', 'Everyone plays everyone. The table decides.'],
    swiss: ['Swiss', 'Every round pairs equal records. Nobody goes out early.'],
    battle_royale: ['Battle royale', 'Points for place and kills over several lobbies.'],
  };
  const FITS = { SPORTS: ['group_playoff', 'round_robin'], FPS: ['double_elimination', 'swiss'], MOBA: ['double_elimination', 'group_playoff'], BR: ['battle_royale'] };
  const PLACE_POINTS = [15, 12, 10, 8, 6, 4, 2, 1, 0, 0];

  /** Group sizes that suit this many players. */
  function suggestGroups(count) {
    if (count >= 18 && count <= 20) return { num_groups: 4, group_size: 5, advancement_count: 3, mode: 'playoff_cross_group' };
    const amount = count >= 28 ? 8 : count >= 12 ? 4 : 2;
    const size = Math.max(3, Math.ceil(count / amount));
    return { num_groups: amount, group_size: size, advancement_count: size >= 4 ? 2 : 1, mode: 'standard' };
  }

  const field = (label, name, value, { min = 0, max = 100, hint = '' } = {}) => `<div class="tc-field"><label for="fmt-${name}">${label}</label><input id="fmt-${name}" name="${name}" type="number" class="tc-input" min="${min}" max="${max}" inputmode="numeric" value="${value ?? ''}">${hint ? `<p class="tc-hint">${hint}</p>` : ''}</div>`;
  const select = (label, name, value, options) => `<div class="tc-field"><label for="fmt-${name}">${label}</label><select id="fmt-${name}" name="${name}" class="tc-input">${options.map(([key, text]) => `<option value="${key}" ${String(key) === String(value) ? 'selected' : ''}>${text}</option>`).join('')}</select></div>`;

  function rules(kind) {
    const saved = config.format_options || {};
    if (kind === 'group_playoff') {
      const stage = config.group_stage;
      const start = stage.num_groups ? { ...stage, mode: config.playoff_cross_group ? 'playoff_cross_group' : config.play_in_enabled ? 'play_in_second_chance' : 'standard' } : suggestGroups(config.confirmed_count || config.max_participants);
      const chance = groups.play_in_stage || {};
      return `<div class="tc-form-row">${field('Groups', 'num_groups', start.num_groups, { min: 2, max: 32 })}${field(`${solo() ? 'Players' : 'Teams'} in a group`, 'group_size', start.group_size, { min: 2, max: 16 })}${field('Go through from each', 'advancement_count', start.advancement_count, { min: 1, max: 16 })}</div>
        ${select('Each pair meets', 'group_format', start.format, [['round_robin', 'Once'], ['double_round_robin', 'Twice']])}
        ${select('After the groups', 'mode', start.mode, [['standard', 'Everyone who goes through starts the knockout together'], ['playoff_cross_group', 'Winners skip a round, 2nd and 3rd play for the other places (4 groups)'], ['play_in_second_chance', 'A second chance group plays for the last places']])}
        <div data-chance class="tc-form-row">${field('Place that gets a second chance', 'source_rank', chance.source_rank || 3, { min: 2, max: 8 })}${field('Go through from that group', 'chance_count', chance.advancement_count || 4, { min: 1, max: 16 })}</div>`;
    }
    if (kind === 'round_robin') {
      const points = saved.points_system || { win: 3, draw: 1, loss: 0 };
      return `${select('Each pair meets', 'rounds', saved.rounds || 1, [[1, 'Once'], [2, 'Twice, home and away']])}
        <div class="tc-form-row">${field('Points for a win', 'win', points.win)}${field('For a draw', 'draw', points.draw)}${field('For a loss', 'loss', points.loss)}</div>
        ${field('Places that go through', 'advancement_count', saved.advancement_count || 1, { min: 1, hint: 'Marked green in the table. Use 1 when the top place wins the event.' })}`;
    }
    if (kind === 'swiss') return field('Rounds', 'total_rounds', saved.total_rounds || '', { max: 20, hint: 'Leave empty and the number fits how many people play.' });
    if (kind === 'battle_royale') {
      const matrix = saved.scoring_matrix || {};
      return `<div class="tc-form-row">${field('Lobbies', 'lobbies_per_match_day', saved.lobbies_per_match_day || 4, { min: 1, max: 50 })}${field('Points for a kill', 'kill_points', matrix.kill_points || 1, { min: 1 })}${field('Places that go through', 'advancement_count', saved.advancement_count || 16, { min: 1 })}</div>
        <fieldset class="tc-field"><legend>Points for each place</legend><div class="tc-places">${PLACE_POINTS.map((points, index) => `<label><span>${index + 1}</span><input type="number" class="tc-input" name="place${index + 1}" min="0" max="100" inputmode="numeric" value="${matrix.placement_points?.[index + 1] ?? (matrix.placement_points ? 0 : points)}"></label>`).join('')}</div></fieldset>`;
    }
    return '<p class="tc-hint">Nothing else to set. You choose the seeds when you make the bracket.</p>';
  }

  /** "40 group matches, then 11 in the knockout" for what the form says now. */
  function sum(data) {
    const count = config.confirmed_count || config.max_participants;
    const pairs = (size) => (size * (size - 1)) / 2;
    switch (data.get('format')) {
      case 'single_elimination': return `${matchesText(count - 1)} for ${people(count)}.`;
      case 'double_elimination': return `About ${matchesText(count * 2 - 2)} for ${people(count)}.`;
      case 'round_robin': return `${matchesText(pairs(count) * number(data, 'rounds'))} for ${people(count)}.`;
      case 'swiss': { const rounds = number(data, 'total_rounds') || Math.ceil(Math.log2(Math.max(2, count))); return `${rounds} rounds, ${matchesText(rounds * Math.floor(count / 2))} for ${people(count)}.`; }
      case 'battle_royale': return `${number(data, 'lobbies_per_match_day')} lobbies with ${people(count)} in each.`;
      default: {
        const amount = number(data, 'num_groups');
        const groupMatches = amount * pairs(number(data, 'group_size')) * (data.get('group_format') === 'double_round_robin' ? 2 : 1);
        const chance = data.get('mode') === 'play_in_second_chance';
        const through = amount * number(data, 'advancement_count') + (chance ? number(data, 'chance_count') : 0);
        const places = amount * number(data, 'group_size');
        return `${matchesText(groupMatches)} in the groups${chance ? `, ${pairs(amount)} in the second chance group` : ''}, then ${matchesText(Math.max(0, through - 1))} in the knockout.${places < count ? ` There is no place for ${people(count - places)}: add groups or make them bigger.` : ''}`;
      }
    }
  }

  function openFormat() {
    const kind = config.tournament_format;
    const good = FITS[config.game_category] || [];
    const locked = config.format_locked;
    TOC.drawer.open('Format and rules', `<form id="bracket-format" class="tc-form" data-submit-action="TOC.brackets.saveFormat">
      ${locked ? '<div class="tc-notice is-flush"><i data-lucide="lock" aria-hidden="true"></i><p><strong>Matches or a draw already exist</strong>Use "Start over" at the bottom of the screen before you change the format.</p></div>' : ''}
      <fieldset class="tc-form" ${locked ? 'disabled' : ''}>
        <div>${Object.entries(FORMATS).sort(([a], [b]) => good.includes(b) - good.includes(a)).map(([key, [title, text]]) => choice('format', key, title, `${text}${good.includes(key) ? ` Often used for ${config.game_name}.` : ''}`, key === kind)).join('')}</div>
        <div id="format-rules" class="tc-form">${rules(kind)}</div>
      </fieldset>
      <p id="format-sum" class="tc-hint" aria-live="polite"></p></form>`, locked ? '' : foot('bracket-format', 'Save format'));
    const box = $('bracket-format');
    const update = () => {
      const data = locked ? null : new FormData(box);
      const chance = box.querySelector('[data-chance]');
      if (chance) chance.hidden = box.elements.mode.value !== 'play_in_second_chance';
      $('format-sum').textContent = data ? sum(data) : '';
    };
    box.addEventListener('input', (event) => {
      if (event.target.name === 'format') $('format-rules').innerHTML = rules(event.target.value);
      update();
    });
    update();
  }

  async function saveFormat() {
    const data = form('bracket-format');
    const kind = data.get('format');
    const mode = data.get('mode');
    if (mode === 'playoff_cross_group' && (number(data, 'num_groups') !== 4 || number(data, 'advancement_count') !== 3)) return TOC.toast('For that knockout you need 4 groups with 3 going through from each.', 'error');
    const payload = { tournament_format: kind, ...{
      group_playoff: () => ({ group_playoff_mode: mode, group_config: { num_groups: number(data, 'num_groups'), group_size: number(data, 'group_size'), advancement_count: number(data, 'advancement_count'), format: data.get('group_format') } }),
      round_robin: () => ({ rounds: number(data, 'rounds'), advancement_count: number(data, 'advancement_count') || 1, points_system: { win: number(data, 'win'), draw: number(data, 'draw'), loss: number(data, 'loss') } }),
      swiss: () => ({ total_rounds: number(data, 'total_rounds') }),
      battle_royale: () => ({ lobbies_per_match_day: number(data, 'lobbies_per_match_day') || 4, advancement_count: number(data, 'advancement_count') || 1, scoring_matrix: { kill_points: number(data, 'kill_points') || 1, placement_points: Object.fromEntries(PLACE_POINTS.map((_, index) => [index + 1, number(data, `place${index + 1}`)])) } }),
    }[kind]?.() };
    const save = async () => {
      const result = await api.post('brackets/format-config/', payload);
      if (mode === 'play_in_second_chance') await api.post('groups/play-in/config/', { enabled: true, name: groups.play_in_stage?.name || 'Second Chance Group', source_rank: number(data, 'source_rank'), advancement_count: number(data, 'chance_count'), points_win: 3, points_draw: 1, points_loss: 0 });
      return result;
    };
    const saved = await act(save(), 'Format saved.');
    if (!saved) return;
    TOC.drawer.close();
    // Other screens and the menu follow the format, so the page has to load again.
    if (saved.format_switched) return location.reload();
    return refresh();
  }

  /* ── Load ─────────────────────────────────────────────────── */

  async function refresh() {
    try {
      const [rulesData, bracketData, groupData] = await Promise.all([api.get('brackets/format-config/'), api.get('brackets/'), api.get('groups/')]);
      const kind = rulesData.tournament_format;
      const swissData = kind === 'swiss' && bracketData.exists ? await api.get('swiss/standings/') : null;
      const matchData = kind === 'battle_royale' && bracketData.exists ? await api.get('matches/?page_size=200') : null;
      [config, bracket, groups, swiss] = [rulesData, bracketData, groupData, swissData];
      lobbies = (matchData?.matches || []).filter((match) => match.lobby_info?.br_session).sort((a, b) => a.lobby_info.session_number - b.lobby_info.session_number);
      render();
    } catch (e) {
      if (!config) TOC.failed(body, e);
    }
  }

  $('bracket-view').addEventListener('click', (event) => {
    const item = event.target.closest('[data-view]');
    if (!item || !config) return;
    view = item.dataset.view;
    render();
  });
  body.addEventListener('click', (event) => {
    // A bracket card opens the match in Matches instead of the public page.
    const link = event.target.closest('a.olb-m[href]');
    const id = link?.getAttribute('href').match(/\/matches\/(\d+)/)?.[1];
    if (!id || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    openMatch(Number(id));
  });
  document.addEventListener('change', (event) => { if (event.target.matches('[data-scan]') && event.target.files[0]) scan(event.target); });

  TOC.brackets = { refresh, refreshGroups: refresh, openFormat, saveFormat, closeSignUp, openMake, make, makeLeague, openSeeds, saveSeeds, openDraw, draw, makeGroupMatches, openSecondChance, makeSecondChance, openKnockout, makeKnockout, publish, restart, saveTie, nextRound, openRoom, saveRoom, openScores, saveScores, openMatch };
  TOC.screen('brackets', refresh);
})();
