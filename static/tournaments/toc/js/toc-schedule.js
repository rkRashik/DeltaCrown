/**
 * TOC Schedule: what is played when, day by day, and one planner to set all times.
 * Data: schedule/. Every new time is saved through schedule/plan-fixture/, in the event's own time zone.
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc, act } = TOC;
  const $ = (id) => document.getElementById(id);
  const plan = $('schedule-plan');
  if (!plan) return;

  const ZONE = TOC.config.tournamentTimezone || 'Asia/Dhaka';
  const OPEN = ['scheduled', 'check_in', 'ready'];
  const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  let data = null;
  let show = '';
  let requestsLoaded = false;

  /* ── Times are 'YYYY-MM-DDTHH:MM' text on the event's own clock ── */

  const clock = new Intl.DateTimeFormat('sv-SE', { timeZone: ZONE, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
  const stamp = (iso) => (iso ? clock.format(new Date(iso)).replace(' ', 'T') : '');
  const shift = (time, minutes) => new Date(Date.parse(`${time}Z`) + minutes * 60000).toISOString().slice(0, 16);
  const text = (time, options) => new Date(`${time}Z`).toLocaleString('en-GB', { timeZone: 'UTC', ...options });
  const dayName = (time) => {
    const today = stamp(new Date()).slice(0, 10);
    const name = text(time, { weekday: 'long', day: 'numeric', month: 'long' });
    return { [today]: `Today, ${name}`, [shift(`${today}T00:00`, 1440).slice(0, 10)]: `Tomorrow, ${name}` }[time.slice(0, 10)] || name;
  };
  /** Server round names, without the shorthand. */
  const label = (value) => (value || '').replace(' · ', ', ').replace(/^LB R/, 'Lower round ').replace(/^WB /, 'Upper ').replace(/^GF$/, 'Grand final');
  const about = (phase, detail) => [...new Set([label(phase), detail])].filter(Boolean).join(', ');
  const hour = (time) => text(time, { hour: 'numeric', minute: '2-digit', hour12: true }).toUpperCase();

  /** Matches, plus knockout places that still wait for winners, in one shape. */
  function items() {
    const third = data.third_place;
        return [
      ...data.matches.filter((match) => match.state !== 'cancelled').map((match) => ({
        ref: `m${match.id}`, id: match.id, send: { match_id: match.id }, a: match.side_a || match.participant1_name, b: match.side_b || match.participant2_name,
        players: [match.participant1_id, match.participant2_id].filter(Boolean), time: stamp(match.scheduled_time), phase: match.phase_key, about: about(match.phase_label, match.group_name || match.code),
        state: match.state, open: OPEN.includes(match.state), done: !OPEN.includes(match.state) && match.state !== 'live', score: `${match.participant1_score ?? 0}–${match.participant2_score ?? 0}`,
      })),
      ...data.planned_slots.map((slot) => ({ ref: `n${slot.node_id}`, send: { node_id: slot.node_id }, a: slot.side_a, b: slot.side_b, players: [], time: stamp(slot.planned_time), phase: slot.phase_key, about: about(slot.phase_label, slot.code), waiting: true, open: true })),
      ...(third?.enabled && !third.match_id ? [{ ref: 'third', send: { node_id: 'third' }, a: third.side_a, b: third.side_b, players: [], time: stamp(third.planned_time), phase: data.phases.at(-1)?.key, about: 'Third place', waiting: true, open: true }] : []),
    ];
  }

  /* ── Day by day ───────────────────────────────────────────── */

  function render() {
    const all = items();
    const next = all.filter((item) => !item.done);
    const untimed = next.filter((item) => !item.time);
    const last = next.map((item) => item.time).sort().at(-1);
    show ||= next.length || !all.length ? 'next' : 'done';

    $('schedule-stats').innerHTML = [
      ['Coming up', next.length, last ? `last one ${text(last, { weekday: 'short', day: 'numeric', month: 'short' })}` : '', ''],
      ['No time yet', untimed.length, untimed.length ? 'players do not know when to play' : 'every match has a time', untimed.length ? 'is-warn' : ''],
      ['Played', all.length - next.length, `of ${all.length}`, ''],
    ].map(([label, value, hint, tone]) => `<div class="tc-stat ${tone}"><span>${label}</span><strong>${value}</strong><small>${hint}</small></div>`).join('');
    const nameOf = (id) => data.matches.flatMap((match) => [[match.participant1_id, match.participant1_name], [match.participant2_id, match.participant2_name]]).find(([one]) => one === id)?.[1];
    $('schedule-notes').innerHTML = data.conflicts.map((clash) => `<div class="tc-notice is-danger is-flush"><i data-lucide="triangle-alert" aria-hidden="true"></i><p><strong>${esc(nameOf(clash.participant_id))} has two matches at the same time</strong>${dayName(stamp(clash.overlap_start))}, ${hour(stamp(clash.overlap_start))}. Change one of them.</p></div>`).join('');
    $('schedule-notes').hidden = !data.conflicts.length;

    const picked = $('schedule-round').value;
    $('schedule-round').innerHTML = `<option value="">Every round</option>${data.phases.map((phase) => `<option value="${esc(phase.key)}">${esc(label(phase.label))}</option>`).join('')}`;
    $('schedule-round').value = picked;
    $('schedule-show').querySelectorAll('button').forEach((item) => item.setAttribute('aria-pressed', item.dataset.show === show));
    $('schedule-actions').hidden = !all.length || TOC.isTerminalStatus();
    renderDays(all);
    TOC.icons();
  }

  function renderDays(all) {
    const word = $('schedule-find').value.trim().toLowerCase();
    const round = $('schedule-round').value;
    const rows = all.filter((item) => !!item.done === (show === 'done') && (!round || item.phase === round) && `${item.a} ${item.b}`.toLowerCase().includes(word));
    const days = Object.groupBy ? Object.groupBy(rows, (item) => item.time.slice(0, 10)) : rows.reduce((map, item) => { (map[item.time.slice(0, 10)] ||= []).push(item); return map; }, {});
    const order = Object.keys(days).sort();
    if (show === 'done') order.reverse();
    $('schedule-days').innerHTML = order.map((day) => `<section class="tc-panel"><div class="tc-panel__head"><h2>${day ? dayName(`${day}T00:00`) : 'No time yet'}</h2><span class="tc-hint">${days[day].length} ${days[day].length === 1 ? 'match' : 'matches'}</span></div>
      <div class="tc-rows tc-panel__list">${days[day].sort((a, b) => a.time.localeCompare(b.time)).map(row).join('')}</div></section>`).join('')
      || `<div class="tc-card">${!all.length ? TOC.empty('calendar', 'No matches yet', 'Make the matches in Bracket first. Then set their times here.') : TOC.empty('search', show === 'done' ? 'No played matches here' : 'Nothing is coming up here', 'Try another round or name.')}</div>`;
  }

  function row(item) {
    const badge = item.state === 'live' ? '<span class="tc-badge is-bad">Live</span>' : item.state === 'disputed' ? '<span class="tc-badge is-warn">Disputed</span>' : item.waiting ? '<span class="tc-badge">Waiting for winners</span>' : item.open && item.time && item.time < stamp(new Date()) ? '<span class="tc-badge is-warn">No result yet</span>' : '';
    const main = `<strong>${esc(item.a || 'To be decided')} <span class="tc-vs">vs</span> ${esc(item.b || 'To be decided')}</strong><small>${esc(item.about)}</small>`;
    return `<div class="tc-row"><time class="tc-row__time">${item.time ? hour(item.time) : '–'}</time>
      ${item.id ? `<button type="button" class="tc-row__main" data-click="TOC.brackets.openMatch" data-click-args="[${item.id}]">${main}</button>` : `<span class="tc-row__main is-text">${main}</span>`}
      <span class="tc-row__badges">${badge}${item.done ? `<b class="tc-score">${esc(item.score)}</b>` : ''}</span>
      ${item.open && !TOC.isTerminalStatus() ? `<span class="tc-row__actions"><button type="button" class="tc-btn is-sm" data-cap-require="manage_brackets" data-click="TOC.schedule.openTime" data-click-args='["${item.ref}"]'>${item.time ? 'Change' : 'Set time'}</button></span>` : ''}</div>`;
  }

  /* ── One match ────────────────────────────────────────────── */

  const tell = '<label class="tc-option"><span><strong>Tell the players</strong><small>They get the new time in their notifications</small></span><input type="checkbox" name="tell" class="toc-switch" role="switch" checked></label>';

  function openTime(ref) {
    const item = items().find((one) => one.ref === ref);
    TOC.drawer.open(item.time ? 'Change the time' : 'Set the time', `<form id="schedule-one" class="tc-form" data-submit-action="TOC.schedule.saveTime" data-submit-args='["${ref}"]'>
      <p><strong>${esc(item.a || 'To be decided')} vs ${esc(item.b || 'To be decided')}</strong><br><span class="tc-hint">${esc(item.about)}</span></p>
      <div class="tc-field"><label for="schedule-when">Starts at</label><input id="schedule-when" name="when" type="datetime-local" class="tc-input" required value="${item.time}"><p class="tc-hint">${esc(ZONE)} time</p></div>${tell}</form>`,
    '<div class="tc-row__actions"><button type="submit" form="schedule-one" class="tc-btn tc-btn-primary">Save time</button></div>');
  }
  /** The same sheet, opened from the Matches screen. */
  async function openFor(matchId) {
    await refresh();
    const item = data && items().find((one) => one.id === matchId);
    if (item?.open) openTime(item.ref); else TOC.toast('Only a match that has not started can get a new time.', 'warning');
  }
  async function saveTime(ref) {
    const form = new FormData($('schedule-one'));
    const item = items().find((one) => one.ref === ref);
    if (await act(api.post('schedule/plan-fixture/', { items: [{ ...item.send, scheduled_time: form.get('when') }], notify_participants: !!form.get('tell') }), 'Time saved.')) { TOC.drawer.close(); TOC.matches?.refresh(); return refresh(); }
  }

  /* ── Move many at once ────────────────────────────────────── */

  function openMove() {
    const rounds = data.rounds.map((round) => [round.round, round.round_label]);
    TOC.drawer.open('Move times', `<form id="schedule-move" class="tc-form" data-submit-action="TOC.schedule.move" data-submit-args='["${crypto.randomUUID().replaceAll('-', '')}"]'>
      <div class="tc-field"><label for="move-which">Which matches</label><select id="move-which" name="which" class="tc-input"><option value="all">All that have not started</option>
        ${rounds.map(([number, label]) => `<option value="only-${number}">Only ${esc(label)}</option>`).join('')}${rounds.slice(0, -1).map(([number, label]) => `<option value="after-${number}">Everything after ${esc(label)}</option>`).join('')}</select></div>
      <div class="tc-form-row"><div class="tc-field"><label for="move-minutes">Minutes</label><input id="move-minutes" name="minutes" type="number" class="tc-input" min="5" max="10080" value="30" required></div>
      <div class="tc-field"><label for="move-way">Direction</label><select id="move-way" name="way" class="tc-input"><option value="1">Later</option><option value="-1">Earlier</option></select></div></div>
      <p class="tc-hint">Played and live matches never move.</p></form>`, '<div class="tc-row__actions"><button type="submit" form="schedule-move" class="tc-btn tc-btn-primary">Move them</button></div>');
  }
  async function move(operation) {
    const form = new FormData($('schedule-move'));
    const [which, round] = form.get('which').split('-');
    const minutes = Number(form.get('minutes')) * Number(form.get('way'));
    if (which === 'after' && minutes < 0) return TOC.toast('Matches after a round can only move later.', 'error');
    const saving = which === 'after'
      ? api.post('schedule/add-break/', { after_round: Number(round), break_minutes: minutes, operation_id: operation })
      : api.post('schedule/bulk-shift/', { shift_minutes: minutes, operation_id: operation, ...(round ? { round_number: Number(round) } : {}) });
    if (await act(saving, (done) => `${done.shifted ?? done.matches_shifted} matches moved.`)) { TOC.drawer.close(); return refresh(); }
  }

  /* ── The planner ──────────────────────────────────────────── */

  function openPlan() {
    const all = items().filter((item) => item.open);
    const third = data.third_place;
    const phases = data.phases.map((phase) => [phase, all.filter((item) => item.phase === phase.key)]).filter(([, list]) => list.length);
    if (!phases.length && !third) return TOC.toast('Every match is already played.', 'info');
    const times = items().map((item) => item.time).filter(Boolean).sort();
    const lastDay = times.at(-1)?.slice(0, 10);
    // Continue after the last day of play at the same hour. When all have a time, start where the open ones start.
    const tomorrow = shift(stamp(new Date()), 1440).slice(0, 10);
    const untimed = all.some((item) => !item.time);
    let first = !lastDay ? `${tomorrow}T21:00` : untimed ? shift(times.find((time) => time.startsWith(lastDay)), 1440) : all.map((item) => item.time).sort()[0];
    if (first < stamp(new Date())) first = `${tomorrow}T${first.slice(11)}`;
    const players = new Map(data.matches.flatMap((match) => [[match.participant1_id, match.participant1_name], [match.participant2_id, match.participant2_name]]).filter(([id]) => id));
    const number = (label, name, value, min, max) => `<div class="tc-field"><label for="plan-${name}">${label}</label><input id="plan-${name}" data-fill="${name}" type="number" class="tc-input" min="${min}" max="${max}" inputmode="numeric" value="${value}"></div>`;

    plan.innerHTML = `<div class="tc-stack">
      ${phases.map(([phase, list]) => `<section class="tc-panel"><div class="tc-panel__head"><h2>${esc(label(phase.label))}</h2><span class="tc-hint">${list.length} to set</span></div><div class="tc-rows tc-panel__list">${list.map((item) => `<div class="tc-row is-field"><span class="tc-row__main is-text"><strong>${esc(item.a || 'To be decided')} <span class="tc-vs">vs</span> ${esc(item.b || 'To be decided')}</strong><small>${esc(item.about)}</small></span>
        <input type="datetime-local" class="tc-input tc-row__field" name="${item.ref}" data-before="${item.time}" value="${item.time}" aria-label="Time of ${esc(item.a)} against ${esc(item.b)}"></div>`).join('')}</div></section>`).join('')}
      ${third && !third.match_id ? `<section class="tc-card"><label class="tc-option"><span><strong>Match for third place</strong><small>The two semi-final losers play once more. Save, then set its time.</small></span><input type="checkbox" name="third" class="toc-switch" role="switch" ${third.enabled ? 'checked' : ''}></label></section>` : ''}
      </div>
      <aside class="tc-stack"><section class="tc-card tc-form">
        <div><h2>Fill the times for me</h2><p class="tc-hint">Nothing is saved until you press Save times.</p></div>
        <div class="tc-field"><label for="plan-scope">Which matches</label><select id="plan-scope" data-fill="scope" class="tc-input"><option value="empty">Those without a time</option><option value="all">All of them</option>${phases.map(([phase]) => `<option value="${esc(phase.key)}">${esc(label(phase.label))}</option>`).join('')}</select></div>
        <div class="tc-field"><label for="plan-start">First match starts</label><input id="plan-start" data-fill="start" type="datetime-local" class="tc-input" value="${first}"></div>
        <div class="tc-form-row is-two">${number('Minutes between', 'gap', 30, 5, 600)}${number('At the same time', 'together', 1, 1, 32)}${number('Matches a day', 'perDay', Math.max(8, ...(data.summary.per_day || []).map((day) => day.count)), 1, 200)}
        <div class="tc-field"><label for="plan-next">Next round starts</label><select id="plan-next" data-fill="next" class="tc-input"><option value="1440">The next day</option><option value="0">Straight after</option><option value="60">After 1 hour</option></select></div></div>
        <fieldset class="tc-field"><legend>Play on</legend><div class="tc-days">${[6, 0, 1, 2, 3, 4, 5].map((day) => `<label><input type="checkbox" data-day="${day}" checked><span>${DAYS[day]}</span></label>`).join('')}</div></fieldset>
        <details class="tc-fold is-plain"><summary>Someone cannot play at some time</summary><div class="tc-form"><div class="tc-field"><label for="plan-away">Who</label><select id="plan-away" data-fill="away" class="tc-input"><option value="">Nobody</option>${[...players].map(([id, name]) => `<option value="${id}">${esc(name)}</option>`).join('')}</select></div>
          <div class="tc-field"><label for="plan-from">From</label><input id="plan-from" data-fill="from" type="datetime-local" class="tc-input"></div><div class="tc-field"><label for="plan-until">Until</label><input id="plan-until" data-fill="until" type="datetime-local" class="tc-input"></div></div></details>
        <div><button type="button" class="tc-btn" data-click="TOC.schedule.fillTimes"><i data-lucide="wand-sparkles" aria-hidden="true"></i>Fill the times</button></div></section></aside>
      <div class="tc-savebar"><label class="tc-check-label"><input type="checkbox" name="tell" class="tc-check" checked> Tell the players</label><span id="plan-count" class="tc-hint" aria-live="polite"></span>
        <button type="button" class="tc-btn is-quiet" data-click="TOC.schedule.closePlan">Cancel</button><button type="submit" class="tc-btn tc-btn-primary">Save times</button></div>`;
    toggle(true);
    count();
  }

  function toggle(open) {
    plan.hidden = !open;
    $('schedule-list').hidden = open;
    $('schedule-actions').hidden = open;
    scrollTo({ top: 0 });
    TOC.icons();
  }
  const fields = () => [...plan.querySelectorAll('[data-before]')];
  const changed = () => fields().filter((field) => field.value !== field.dataset.before);
  const thirdChanged = () => plan.elements.third && plan.elements.third.checked !== !!data.third_place.enabled;
  function count() {
    const total = changed().length;
    $('plan-count').textContent = total ? `${total} new ${total === 1 ? 'time' : 'times'}` : 'No new times';
  }

  /** Give every match in each round a time. A player is never put in two matches that start together. */
  function fill(rounds, { start, gap, together, perDay, next, days, away, from, until }) {
    const times = {};
    let evening;  // when the current day of play began; it may run past midnight
    let now;
    let today;
    const openDay = (time) => {
      while (!days.includes(new Date(`${time}Z`).getUTCDay())) time = shift(time, 1440);
      [evening, now, today] = [time, time, 0];
    };
    openDay(start);
    rounds.forEach((round, index) => {
      if (index && next === 1440) openDay(shift(evening, 1440));
      else if (index) now = shift(now, next);
      let queue = [...round];
      while (queue.length) {
        if (today >= perDay) openDay(shift(evening, 1440));
        const busy = new Set(away && now >= from && now < until ? [away] : []);
        const slot = [];
        queue.forEach((item) => {
          if (slot.length >= Math.min(together, perDay - today) || item.players.some((id) => busy.has(id))) return;
          slot.push(item);
          item.players.forEach((id) => busy.add(id));
        });
        if (!slot.length) { openDay(shift(evening, 1440)); continue; }
        slot.forEach((item) => { times[item.ref] = now; });
        queue = queue.filter((item) => !slot.includes(item));
        today += slot.length;
        now = shift(now, gap);
      }
    });
    return times;
  }

  function fillTimes() {
    const value = (name) => plan.querySelector(`[data-fill="${name}"]`).value;
    const days = [...plan.querySelectorAll('[data-day]:checked')].map((day) => Number(day.dataset.day));
    const settings = { start: value('start'), gap: Number(value('gap')), together: Number(value('together')), perDay: Number(value('perDay')), next: Number(value('next')), days, away: Number(value('away')), from: value('from'), until: value('until') };
    if (!settings.start) return TOC.toast('Choose when the first match starts.', 'error');
    if (!days.length) return TOC.toast('Choose at least one day to play on.', 'error');
    if (settings.gap < 5 || settings.together < 1 || settings.perDay < 1) return TOC.toast('Minutes between must be 5 or more, and the other numbers 1 or more.', 'error');
    if (settings.away && !(settings.from && settings.until > settings.from)) return TOC.toast('Say from when until when they cannot play.', 'error');
    const scope = value('scope');
    const current = Object.fromEntries(fields().map((field) => [field.name, field]));
    const chosen = items().filter((item) => current[item.ref] && (scope === 'all' || item.phase === scope || (scope === 'empty' && !current[item.ref].value)));
    const rounds = data.phases.map((phase) => chosen.filter((item) => item.phase === phase.key)).filter((list) => list.length);
    if (!rounds.length) return TOC.toast('All of them already have a time. Choose "All of them" to set new ones.', 'info');
    const times = fill(rounds, settings);
    Object.entries(times).forEach(([ref, time]) => { current[ref].value = time; });
    const lastTime = Object.values(times).sort().at(-1);
    count();
    TOC.toast(`${Object.keys(times).length} times filled, up to ${text(lastTime, { weekday: 'long', day: 'numeric', month: 'long' })}. Check them, then save.`, 'success');
  }

  async function savePlan() {
    const send = Object.fromEntries(items().map((item) => [item.ref, item.send]));
    const list = changed().map((field) => ({ ...send[field.name], scheduled_time: field.value || null }));
    if (!list.length && !thirdChanged()) return TOC.toast('Nothing has changed yet.', 'info');
    const body = { items: list, notify_participants: plan.elements.tell.checked, ...(thirdChanged() ? { third_place: plan.elements.third.checked } : {}) };
    if (await act(api.post('schedule/plan-fixture/', body), (done) => done.message || 'Times saved.')) { closePlan(); return refresh(); }
  }
  const closePlan = () => { plan.innerHTML = ''; toggle(false); };

  /* ── Side cards ───────────────────────────────────────────── */

  const remind = () => act(api.post('schedule/send-reminders/', { minutes_ahead: Number($('schedule-remind').value) }), (done) => (done.reminders_sent ? `Reminder sent to ${done.recipients_notified} players.` : 'No match starts in that time, so nobody was told.'));

  async function saveRequests() {
    const form = new FormData($('schedule-requests'));
    return act(api.put('schedule/participant-rescheduling/', { allow_participant_rescheduling: !!form.get('allow'), deadline_minutes_before: Math.round(Number(form.get('hours')) * 60) }), 'Saved.');
  }

  /* ── Load ─────────────────────────────────────────────────── */

  async function refresh() {
    try {
      const [schedule, requests] = await Promise.all([api.get('schedule/'), requestsLoaded ? null : api.get('schedule/participant-rescheduling/')]);
      data = schedule;
      if (requests) {
        const form = $('schedule-requests').elements;
        form.allow.checked = requests.allow_participant_rescheduling;
        form.hours.value = requests.deadline_hours_before;
        requestsLoaded = true;
      }
      if (plan.hidden) render();
    } catch (e) {
      if (!data) TOC.failed($('schedule-days'), e);
    }
  }

  $('schedule-show').addEventListener('click', (event) => { const item = event.target.closest('[data-show]'); if (item && data) { show = item.dataset.show; render(); } });
  $('schedule-round').addEventListener('change', () => data && renderDays(items()));
  $('schedule-find').addEventListener('input', () => data && renderDays(items()));
  plan.addEventListener('input', () => count());

  TOC.schedule = { refresh, openTime, openFor, saveTime, openMove, move, openPlan, closePlan, fillTimes, savePlan, remind, saveRequests };
  TOC.screen('schedule', refresh);
})();
