/**
 * TOC Lineups: who plays in every team, captains, and the lock that freezes lineups.
 * Data: GET /api/toc/<slug>/rosters/
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc, act } = TOC;
  const $ = (id) => document.getElementById(id);
  if (!$('view-rosters')) return;

  const LOG = { set_captain: 'New captain', add_player: 'Added', remove_player: 'Removed', rosters_locked: 'Lineups locked', rosters_unlocked: 'Lineups unlocked' };
  let data = null;
  let filter = 'all';
  let openTeam = null;

  function problems(team) {
    const { min_roster_size: min, max_roster_size: max, max_subs: maxSubs, allow_subs: allowSubs } = data.config;
    const count = team.starter_count + team.sub_count;
    const extraSubs = team.sub_count - (allowSubs ? maxSubs : 0);
    const noId = team.players.filter((player) => !player.game_id).length;
    return [count < min && `${min - count} more ${min - count === 1 ? 'player' : 'players'} needed`, count > max && `${count - max} too many players`, extraSubs > 0 && `${extraSubs} too many ${extraSubs === 1 ? 'substitute' : 'substitutes'}`, !team.captain_id && 'No captain', noId && `${noId} without a ${TOC.config.gameIdLabel}`].filter(Boolean);
  }

  function render() {
    const locked = data.config.locked;
    $('rosters-actions').innerHTML = `<button type="button" class="tc-btn ${locked ? '' : 'tc-btn-primary'}" data-cap-require="manage_registrations" data-click="TOC.rosters.${locked ? 'unlock' : 'lock'}"><i data-lucide="${locked ? 'lock-open' : 'lock'}" aria-hidden="true"></i>${locked ? 'Unlock lineups' : 'Lock lineups'}</button>`;
    $('rosters-state').innerHTML = locked ? '<div class="tc-notice is-flush"><i data-lucide="lock" aria-hidden="true"></i><p><strong>Lineups are locked</strong>Nobody can change a lineup until you unlock them.</p></div>' : '';
    const bad = data.teams.filter((team) => problems(team).length);
    const counts = { all: data.teams.length, fix: bad.length };
    $('rosters-filter').querySelectorAll('button').forEach((item) => { item.querySelector('small').textContent = counts[item.dataset.filter] || ''; });
    const query = $('rosters-find').value.trim().toLowerCase();
    $('rosters-list').innerHTML = (filter === 'fix' ? bad : data.teams).filter((team) => [team.team_name, team.tag, ...team.players.map((player) => player.username)].join(' ').toLowerCase().includes(query)).map((team) => {
      const issues = problems(team);
      return `<button type="button" class="tc-row is-wide" data-click="TOC.rosters.open" data-click-args="[${team.team_id}]">${TOC.face(team.team_name, team.logo_url)}
        <span class="tc-row__main"><strong>${esc(team.team_name)}</strong><small>${esc([`${team.players.length} players`, team.captain_name && `captain ${team.captain_name}`].filter(Boolean).join(', '))}</small></span>
        <span class="tc-row__badges">${issues.length ? issues.map((text) => `<span class="tc-badge is-warn">${esc(text)}</span>`).join('') : '<span class="tc-badge is-good">Ready</span>'}</span><i data-lucide="chevron-right" class="max-md:hidden" aria-hidden="true"></i></button>`;
    }).join('') || (query ? TOC.empty('search', 'No team matches') : filter === 'fix' ? TOC.empty('circle-check', 'Every lineup is complete') : TOC.empty('shield', 'No teams yet', 'Teams show up here once they are confirmed.'));

    const rules = $('rosters-rules');
    if (!rules.hasAttribute('data-editing')) {
      ['min_roster_size', 'max_roster_size', 'max_subs'].forEach((key) => { rules.elements[key].value = data.config[key] ?? ''; });
      rules.elements.allow_subs.checked = data.config.allow_subs !== false;
    }
    $('rosters-log').innerHTML = [...(data.change_log || [])].reverse().map((entry) => `<div class="tc-row"><span class="tc-row__main"><strong>${esc([LOG[entry.action] || entry.action.replace(/_/g, ' '), entry.player].filter(Boolean).join(': '))}</strong><small>${esc([entry.team, TOC.when(entry.timestamp)].filter(Boolean).join(', '))}</small></span></div>`).join('') || TOC.empty('history', 'No changes yet');
    TOC.icons();
  }

  async function refresh() {
    try {
      data = await api.get('rosters/');
      render();
    } catch (e) {
      if (!data) TOC.failed($('rosters-list'), e);
    }
  }
  async function change(request, done) {
    const result = await act(request, done);
    await refresh();
    if (result && openTeam) open(openTeam);
    return result;
  }

  function open(teamId) {
    const team = data.teams.find((item) => item.team_id === teamId);
    if (!team) return TOC.drawer.close();
    openTeam = teamId;
    const locked = data.config.locked;
    const link = (url, label) => (TOC.safeUrl(url) ? `<a class="tc-btn is-sm" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${label}</a>` : '');
    const issues = problems(team);
    TOC.drawer.open(team.team_name, `<div class="tc-stack">
      ${issues.length ? `<div class="tc-notice is-flush"><i data-lucide="triangle-alert" aria-hidden="true"></i><p>${esc(issues.join('. '))}.</p></div>` : ''}
      <div class="tc-card tc-rows">${team.players.map((player) => {
    const captain = player.user_id === team.captain_id;
    return `<div class="tc-row">${TOC.face(player.display_name || player.username, player.avatar)}<span class="tc-row__main"><strong>${esc(player.display_name || player.username)}</strong><small>${esc(player.game_id || `No ${TOC.config.gameIdLabel}`)}</small></span>
        ${captain ? '<span class="tc-badge is-gold">Captain</span>' : `${player.roster_slot === 'SUBSTITUTE' ? '<span class="tc-badge">Sub</span>' : ''}${locked ? '' : `<span class="tc-row__actions" data-cap-require="manage_registrations">
          <button type="button" class="tc-icon-btn" title="Make captain" aria-label="Make ${esc(player.username)} captain" data-click="TOC.rosters.setCaptain" data-click-args='[${teamId}, ${player.user_id}, "${esc(player.username)}"]'><i data-lucide="crown" aria-hidden="true"></i></button>
          <button type="button" class="tc-icon-btn is-danger" title="Remove" aria-label="Remove ${esc(player.username)}" data-click="TOC.rosters.removePlayer" data-click-args='[${teamId}, ${player.user_id}, "${esc(player.username)}"]'><i data-lucide="user-minus" aria-hidden="true"></i></button></span>`}`}</div>`;
  }).join('') || TOC.empty('users', 'No players in this lineup')}</div>
      ${locked ? '' : `<div data-cap-require="manage_registrations" class="tc-form"><div class="tc-field"><label for="rosters-add">Add a player</label><input id="rosters-add" type="search" class="tc-input" placeholder="Type a username" autocomplete="off"></div>
        <label class="tc-option"><span><strong>Add as a substitute</strong></span><input id="rosters-add-sub" type="checkbox" class="toc-switch" role="switch"></label><div id="rosters-found" class="tc-card tc-rows" hidden></div></div>`}
      <div class="flex flex-wrap gap-2">${link(team.slug && `/teams/${team.slug}/`, 'Team page')}${link(team.discord_url, 'Discord')}${link(team.website_url, 'Website')}</div></div>`,
    `<div class="tc-row__actions"><button type="button" class="tc-btn" data-cap-require="manage_registrations" data-click="TOC.participants.run" data-click-args='["message", ${team.registration_id}]'>Message team</button></div>`);
    let typing;
    $('rosters-add')?.addEventListener('input', ({ target }) => { clearTimeout(typing); typing = setTimeout(() => find(teamId, target.value.trim()), 300); });
  }

  async function find(teamId, query) {
    const users = query.length < 2 ? [] : await api.get(`users/search/?q=${encodeURIComponent(query)}`).catch(() => []);
    const box = $('rosters-found');
    if (!box) return;
    box.hidden = query.length < 2;
    box.innerHTML = users.map((user) => `<button type="button" class="tc-row" data-click="TOC.rosters.addPlayer" data-click-args="[${teamId}, ${user.id}]">${TOC.face(user.username)}<span class="tc-row__main"><strong>${esc(user.username)}</strong></span><i data-lucide="plus" aria-hidden="true"></i></button>`).join('') || TOC.empty('search', 'No player with that name');
    TOC.icons();
  }

  const addPlayer = (teamId, userId) => change(api.post('rosters/add-player/', { team_id: teamId, user_id: userId, roster_slot: $('rosters-add-sub').checked ? 'SUBSTITUTE' : 'STARTER' }), 'Player added.');
  async function removePlayer(teamId, userId, name) {
    if (await TOC.ask({ title: `Remove ${name}?`, message: 'They leave this lineup for this event only. The team itself does not change.', confirmText: 'Remove' })) await change(api.post('rosters/remove-player/', { team_id: teamId, user_id: userId }), 'Player removed.');
  }
  async function setCaptain(teamId, userId, name) {
    if (await TOC.ask({ title: `Make ${name} the captain?`, message: 'The captain reports results and speaks for the team in this event.', confirmText: 'Make captain', danger: false })) await change(api.post('rosters/captain/', { team_id: teamId, user_id: userId }), `${name} is the captain.`);
  }
  async function lock() {
    openTeam = null;
    if (await TOC.ask({ title: 'Lock all lineups?', message: 'Nobody can change a lineup until you unlock them.', confirmText: 'Lock lineups', danger: false })) await change(api.post('rosters/lock/', {}), 'Lineups are locked.');
  }
  const unlock = () => { openTeam = null; return change(api.post('rosters/unlock/', {}), 'Lineups are open again.'); };

  async function saveRules() {
    const fields = $('rosters-rules').elements;
    const [min, max] = [Number(fields.min_roster_size.value), Number(fields.max_roster_size.value)];
    if (min > max) return TOC.toast('The most players cannot be lower than the fewest.', 'warning');
    openTeam = null;
    if (await change(api.post('rosters/config/', { min_roster_size: min, max_roster_size: max, max_subs: Number(fields.max_subs.value), allow_subs: fields.allow_subs.checked }), 'Lineup rules saved.')) TOC.lock($('rosters-rules'));
  }

  $('rosters-find').addEventListener('input', () => data && render());
  $('rosters-filter').addEventListener('click', (event) => {
    const item = event.target.closest('[data-filter]');
    if (!item || !data) return;
    filter = item.dataset.filter;
    $('rosters-filter').querySelectorAll('button').forEach((other) => other.setAttribute('aria-pressed', other === item));
    render();
  });

  TOC.rosters = { refresh, open, addPlayer, removePlayer, setCaptain, lock, unlock, saveRules };
  TOC.screen('rosters', refresh, 60000);
})();
