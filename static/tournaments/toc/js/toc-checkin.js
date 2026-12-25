/**
 * TOC Check-in: open and close check-in, see who is ready, and check people in by hand.
 * Data: GET /api/toc/<slug>/checkin/
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc, act } = TOC;
  const $ = (id) => document.getElementById(id);
  if (!$('view-checkin')) return;

  let players = [];
  let config = null;
  let filter = 'all';
  let secondsLeft = 0;
  let clock = null;

  function render(data) {
    const first = !config;
    const counts = data.summary || {};
    players = data.participants || [];
    config = data.config || {};
    const on = config.checkin_required !== false;

    $('checkin-off').hidden = on;
    $('checkin-state').textContent = !on ? 'Off' : config.open ? 'Open' : 'Closed';
    $('checkin-done').textContent = counts.checked_in || 0;
    $('checkin-total').textContent = `of ${counts.total || 0} players`;
    $('checkin-waiting').textContent = counts.pending || 0;
    startClock(on && config.open ? counts.time_remaining || 0 : 0, on);

    const waiting = counts.pending || 0;
    $('checkin-actions').innerHTML = !on ? '' : config.open
      ? `${waiting ? '<button type="button" class="tc-btn" data-click="TOC.checkin.blastReminder"><i data-lucide="bell" aria-hidden="true"></i>Remind players</button>' : ''}
         <button type="button" class="tc-btn tc-btn-primary" data-click="TOC.checkin.closeCheckin">Close check-in</button>`
      : `${config.was_opened && waiting ? '<button type="button" class="tc-btn is-danger" data-click="TOC.checkin.autoDQ">Remove no-shows</button>' : ''}
         <button type="button" class="tc-btn tc-btn-primary" data-click="TOC.checkin.openCheckin">Open check-in</button>`;

    // Keep what the organizer is typing when the screen refreshes itself.
    if (first || !$('checkin-rules').contains(document.activeElement)) fillRules();
    renderRounds(data.round_checkin || []);
    renderPlayers();
    TOC.icons();
  }

  function fillRules() {
    $('checkin-required').checked = config.checkin_required !== false;
    $('checkin-per-round').checked = !!config.per_round;
    $('checkin-auto-dq').checked = !!config.auto_dq;
    $('checkin-window').value = config.window_minutes || 15;
    $('checkin-closes').value = config.check_in_closes_minutes_before || 0;
  }

  function startClock(seconds, on) {
    clearInterval(clock);
    secondsLeft = seconds;
    const show = () => {
      const minutes = Math.floor(secondsLeft / 60);
      $('checkin-clock').textContent = secondsLeft > 0 ? `${minutes}:${String(secondsLeft % 60).padStart(2, '0')} left`
        : !on ? 'not used in this event' : config.open ? 'time is up' : config.was_opened ? 'finished' : 'not opened yet';
      if (secondsLeft-- <= 0) clearInterval(clock);
    };
    show();
    if (secondsLeft > 0) clock = setInterval(show, 1000);
  }

  function renderRounds(matches) {
    $('checkin-rounds').hidden = !matches.length;
    const side = (match, key) => match[`${key}_checked_in`]
      ? `<span class="tc-badge is-good">${esc(match[`${key}_name`])}</span>`
      : `<button type="button" class="tc-btn is-sm" data-click="TOC.checkin.forceMatchCheckin" data-click-args='[${match.match_id}, "${key}"]'>Check in ${esc(match[`${key}_name`])}</button>`;
    $('checkin-rounds-list').innerHTML = matches.map((match) => `<div class="tc-row"><span class="tc-row__icon">M${esc(match.match_number)}</span>
      <span class="tc-row__main"><strong>${esc(TOC.versus(match.p1_name, match.p2_name))}</strong></span><span class="tc-row__actions">${side(match, 'p1')}${side(match, 'p2')}</span></div>`).join('');
  }

  function renderPlayers() {
    const query = $('checkin-find').value.trim().toLowerCase();
    const list = players.filter((player) => (filter === 'all' || player.checked_in === (filter === 'done'))
      && `${player.display_name} ${player.username} ${player.team_name}`.toLowerCase().includes(query));
    $('checkin-list').innerHTML = list.map((player) => {
      const detail = player.team_id ? [player.team_tag, player.player_count && `${player.player_count} players`].filter(Boolean).join(', ') : `@${player.username}`;
      return `<div class="tc-row">${TOC.face(player.display_name, player.team_logo)}<span class="tc-row__main"><strong>${esc(player.display_name)}</strong><small>${esc(detail)}</small></span>
        ${player.checked_in ? `<span class="tc-badge is-good"><i data-lucide="check" aria-hidden="true"></i>${player.checked_in_at ? esc(TOC.time.formatTime(player.checked_in_at, { hour: 'numeric', minute: '2-digit' })) : 'Checked in'}</span>`
    : config.checkin_required === false ? '' : `<button type="button" class="tc-btn is-sm" data-click="TOC.checkin.forceCheckin" data-click-args="[${player.id}]">Check in</button>`}</div>`;
    }).join('') || (players.length ? TOC.empty('search', 'Nobody matches') : TOC.empty('users', 'No players yet', 'Confirmed players show up here.'));
    TOC.icons();
  }

  async function refresh() {
    try {
      render(await api.get('checkin/'));
    } catch (e) {
      if (!config) TOC.failed($('checkin-list'), e);
    }
  }
  async function run(request, done) {
    const result = await act(request, done);
    await refresh();
    return result;
  }

  const openCheckin = () => run(api.post('checkin/open/', { window_minutes: config.window_minutes || 15 }), 'Check-in is open. Players were told.');
  const closeCheckin = () => run(api.post('checkin/close/', {}), 'Check-in is closed.');
  const forceCheckin = (id) => run(api.post('checkin/force/', { participant_id: id }), 'Checked in.');
  const forceMatchCheckin = (matchId, side) => run(api.post('checkin/force-match/', { match_id: matchId, side }), 'Checked in.');

  async function autoDQ() {
    const count = players.filter((player) => !player.checked_in).length;
    const ok = await TOC.ask({ title: `Remove ${count} no-shows?`, message: 'Everyone who did not check in loses their place in this event.', confirmText: 'Remove them' });
    if (ok) await run(api.post('checkin/auto-dq/', {}), (result) => `${result.dq_count} players removed.`);
  }
  async function blastReminder() {
    const count = players.filter((player) => !player.checked_in).length;
    const ok = await TOC.ask({ title: `Remind ${count} players?`, message: 'They get a notification to check in now.', confirmText: 'Send reminder', danger: false });
    if (ok) await act(api.post('checkin/blast-reminder/', {}), (result) => `Reminder sent to ${result.sent} players.`);
  }

  async function saveConfig() {
    const button = $('checkin-save');
    button.setAttribute('aria-busy', 'true');
    const result = await run(api.post('checkin/config/', {
      checkin_required: $('checkin-required').checked,
      per_round: $('checkin-per-round').checked,
      auto_dq: $('checkin-auto-dq').checked,
      window_minutes: Number($('checkin-window').value) || 15,
      check_in_closes_minutes_before: Number($('checkin-closes').value) || 0,
    }), 'Check-in rules saved.');
    button.removeAttribute('aria-busy');
    if (result) document.dispatchEvent(new CustomEvent('toc:checkin-config-updated', { detail: result.config }));
  }

  $('checkin-find').addEventListener('input', renderPlayers);
  $('checkin-filter').addEventListener('click', (event) => {
    const button = event.target.closest('[data-filter]');
    if (!button) return;
    filter = button.dataset.filter;
    $('checkin-filter').querySelectorAll('button').forEach((item) => item.setAttribute('aria-pressed', item === button));
    renderPlayers();
  });

  TOC.checkin = { refresh, openCheckin, closeCheckin, forceCheckin, forceMatchCheckin, autoDQ, blastReminder, saveConfig };
  TOC.screen('checkin', refresh, 20000);
})();
