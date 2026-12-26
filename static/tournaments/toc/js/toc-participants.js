/**
 * TOC Participants: who signed up, who still needs a decision, and everything about one player or team.
 * Data: GET /api/toc/<slug>/participants/, system-checks/, emergency-subs/, free-agents/
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc, act, facts } = TOC;
  const $ = (id) => document.getElementById(id);
  if (!$('view-participants')) return;

  const caps = window.TOC_USER_CAPABILITIES || [];
  const canPay = caps.includes('full_access') || caps.includes('approve_payments');
  const STATUS = {
    confirmed: ['is-good', 'Ready'], auto_approved: ['is-good', 'Ready'], pending: ['is-warn', 'To approve'], submitted: ['is-warn', 'To approve'],
    needs_review: ['is-warn', 'To approve'], payment_submitted: ['is-warn', 'Check payment'], waitlisted: ['is-info', 'Waitlist'],
    rejected: ['is-bad', 'Removed'], cancelled: ['', 'Cancelled'], no_show: ['is-bad', 'No-show'], draft: ['', 'Not finished'],
  };
  const REVIEW = ['pending', 'submitted', 'needs_review', 'payment_submitted'];
  const PAY = { Verified: 'is-good', Pending: 'is-warn', Rejected: 'is-bad' };
  const IDENTITY = { user_id: 'User ID', username: 'In-game name', team_name: 'Dream Team name', konami_id: 'KONAMI ID', messenger_name: 'Messenger name' };

  const reason = (label, required = true) => ({ label: required ? label : `${label} (optional)`, required, multiline: true });
  const ACTIONS = {
    approve: { path: 'approve', done: 'Approved.' },
    reject: { path: 'reject', done: 'Rejected.', ask: { title: 'Reject this sign-up?', confirmText: 'Reject', input: reason('Reason', false) } },
    disqualify: { path: 'disqualify', done: 'Removed from the event.', refund: true, ask: { title: 'Remove from the event?', message: 'They lose their place and cannot play any more matches.', confirmText: 'Remove', input: reason('Reason') } },
    block: { path: 'hard-block', done: 'Blocked.', refund: true, ask: { title: 'Block from this event?', message: 'They are removed and cannot sign up for this event again.', confirmText: 'Block', input: reason('Reason') } },
    unblock: { path: 'unblock', done: 'The block is lifted.', ask: { title: 'Lift the block?', message: 'They can sign up for this event again.', confirmText: 'Lift the block', danger: false, input: reason('Note', false) } },
    promote: { path: 'promote-waitlist', done: 'Moved into the event.' },
    waitlist: { path: 'move-to-waitlist', done: 'Moved to the waitlist.', ask: { title: 'Give them another chance?', message: 'They go to the waitlist. You can move them into the event from there.', confirmText: 'Move to waitlist', danger: false, input: reason('Reason') } },
    checkin: { path: 'toggle-checkin', done: (result) => (result.participant?.checked_in ? 'Checked in.' : 'Check-in removed.') },
    verify: { path: 'verify-payment', done: 'Payment confirmed.' },
    waive: { path: 'fee-waiver', done: 'They can join without paying.', ask: { title: 'Let them join for free?', message: 'The entry fee is marked as waived.', confirmText: 'Waive the fee', danger: false, input: reason('Reason') } },
    convert: { path: 'convert-guest', done: 'The guest team is now a normal team.' },
    message: { path: 'notify', done: (result) => result.message, body: (message) => ({ subject: 'Message from the organizer', message }), ask: { title: 'Send a message', message: 'Everyone in this sign-up gets a notification and an email.', confirmText: 'Send', danger: false, input: reason('Message') } },
  };

  let data = null;
  let checks = {};
  let filter = '';
  let page = 1;
  let current = null;
  const picked = new Set();

  const badge = (row) => { const [tone, label] = row.is_hard_blocked ? ['is-bad', 'Blocked'] : STATUS[row.status] || STATUS.draft; return `<span class="tc-badge ${tone}">${label}</span>`; };
  const flags = (row) => checks[row.id] || [];
  const button = (action, id, label, tone = '', cap = 'manage_registrations') => `<button type="button" class="tc-btn ${tone}" data-cap-require="${cap}" data-click="TOC.participants.run" data-click-args='["${action}", ${id}]'>${label}</button>`;

  function rowDetail(row) {
    if (filter === 'inactive') return row.out_reason || 'No reason was written';
    const who = row.team_id ? row.coordinator && `Captain ${row.coordinator}` : row.game_id && `${TOC.config.gameIdLabel}: ${row.game_id}`;
    const at = !row.team_id && row.username && row.username !== row.participant_name && `@${row.username}`;
    return [at, who, row.seed && `Seed ${row.seed}`, `${row.seed || who || at ? 'signed' : 'Signed'} up ${TOC.ago(row.registered_at)}`].filter(Boolean).join(', ');
  }

  function render() {
    const counts = data.counts || {};
    const total = { '': counts.all, review: counts.review, waitlisted: counts.waitlisted, inactive: counts.inactive };
    $('participants-filter').querySelectorAll('button').forEach((item) => { item.querySelector('small').textContent = total[item.dataset.filter] || ''; });
    TOC.badge('participants', counts.review);

    const rows = data.results;
    const quick = { waitlisted: ['promote', 'Move in'] }[filter];
    $('participants-list').innerHTML = rows.map((row) => `<div class="tc-row is-wide">
        <input type="checkbox" class="tc-check" data-pick="${row.id}" data-cap-require="manage_registrations" aria-label="Pick ${esc(row.participant_name)}" ${picked.has(row.id) ? 'checked' : ''}>
        ${TOC.face(row.participant_name, row.team_logo_url || row.profile_avatar_url)}
        <button type="button" class="tc-row__main" data-click="TOC.participants.openDetail" data-click-args="[${row.id}]"><strong>${esc(row.participant_name)}</strong><small>${esc(rowDetail(row))}</small></button>
        <span class="tc-row__badges">${flags(row).length ? `<span class="tc-badge is-warn" title="${esc(flags(row).map((flag) => flag.message).join('\n'))}"><i data-lucide="triangle-alert" aria-hidden="true"></i>${flags(row).length}<span class="sr-only"> warnings</span></span>` : ''}
          ${row.checked_in ? '<span class="tc-badge is-good"><i data-lucide="check" aria-hidden="true"></i>Checked in</span>' : ''}
          ${TOC.config.hasEntryFee && row.payment_status !== 'None' ? `<span class="tc-badge ${PAY[row.payment_status] || ''}">${row.payment_status === 'Verified' ? 'Paid' : row.payment_status === 'Pending' ? 'Payment to check' : esc(row.payment_status)}</span>` : ''}${badge(row)}</span>
        ${quick ? button(quick[0], row.id, quick[1], 'is-sm') : REVIEW.includes(row.status) ? button('approve', row.id, 'Approve', 'is-sm is-success') : ''}</div>`).join('')
      || (filtered() ? TOC.empty('search', 'Nobody matches') : {
        review: TOC.empty('circle-check', 'Nobody is waiting for you', 'New sign-ups that need your approval show up here.'),
        waitlisted: TOC.empty('list-ordered', 'The waitlist is empty'),
        inactive: TOC.empty('user-x', 'Nobody was removed'),
      }[filter] || TOC.empty('users', 'No sign-ups yet', 'Players and teams show up here as soon as they join.'));
    $('participants-pages').innerHTML = TOC.pages(data, 'TOC.participants.goPage');
    renderBulk();
    TOC.icons();
  }

  const filtered = () => ['find', 'payment', 'checkin'].some((key) => $(`participants-${key}`)?.value.trim());

  function renderBulk() {
    $('participants-bulk').hidden = !picked.size;
    $('participants-bulk').querySelector('strong').textContent = `${picked.size} picked`;
  }

  async function refresh() {
    const query = new URLSearchParams({ page, ordering: $('participants-order').value, status: filter, search: $('participants-find').value.trim(), payment: $('participants-payment')?.value || '', checkin: $('participants-checkin').value });
    try {
      data = await api.get(`participants/?${query}`);
      render();
    } catch (e) {
      if (!data) TOC.failed($('participants-list'), e);
    }
  }
  function reload() { page = 1; picked.clear(); return refresh(); }

  async function load({ background } = {}) {
    await refresh();
    if (background) return;
    const [verification, swaps, free] = await Promise.all([
      api.get('participants/system-checks/').catch(() => ({})),
      TOC.config.isSolo ? {} : api.get('emergency-subs/?status=pending').catch(() => ({})),
      TOC.config.isSolo ? {} : api.get('free-agents/?status=available').catch(() => ({})),
    ]);
    checks = verification.per_registration || {};
    if (data) render();
    renderSwaps(swaps.results || []);
    renderFree(free.results || []);
  }

  function renderSwaps(list) {
    $('participants-swaps').hidden = !list.length;
    $('participants-swaps-list').innerHTML = list.map((swap) => `<div class="tc-row"><span class="tc-row__icon is-warn"><i data-lucide="replace" aria-hidden="true"></i></span>
      <span class="tc-row__main"><strong>${esc(swap.substitute_player)} for ${esc(swap.dropping_player)}</strong><small>${esc([swap.reason, TOC.ago(swap.created_at)].filter(Boolean).join(', '))}</small></span>
      <span class="tc-row__actions" data-cap-require="manage_registrations"><button type="button" class="tc-btn is-sm is-danger" data-click="TOC.participants.swap" data-click-args='["${esc(swap.id)}", "deny"]'>Deny</button>
      <button type="button" class="tc-btn is-sm is-success" data-click="TOC.participants.swap" data-click-args='["${esc(swap.id)}", "approve"]'>Approve</button></span></div>`).join('');
    TOC.icons();
  }
  async function swap(id, answer) {
    if (await act(api.post(`emergency-subs/${id}/${answer}/`, { notes: '' }), answer === 'approve' ? 'The swap is approved.' : 'The swap is denied.')) await load();
  }

  function renderFree(list) {
    $('participants-free').hidden = !list.length;
    $('participants-free-list').innerHTML = list.map((player) => `<div class="tc-row">${TOC.face(player.username)}
      <span class="tc-row__main"><strong>${esc(player.username)}</strong><small>${esc([player.preferred_role, player.rank_info, player.game_id].filter(Boolean).join(', '))}</small></span>
      <button type="button" class="tc-btn is-sm" data-cap-require="manage_registrations" data-click="TOC.participants.placePlayer" data-click-args='["${esc(player.id)}", "${esc(player.username)}"]'>Put in a team</button></div>`).join('');
    TOC.icons();
  }
  async function placePlayer(id, name) {
    const teams = (await api.get('rosters/')).teams || [];
    TOC.drawer.open(`Put ${name} in a team`, `<div class="tc-card tc-rows">${teams.map((team) => `<button type="button" class="tc-row" data-click="TOC.participants.confirmPlace" data-click-args='["${esc(id)}", ${team.team_id}]'>
      ${TOC.face(team.team_name, team.logo_url)}<span class="tc-row__main"><strong>${esc(team.team_name)}</strong><small>${team.players.length} players</small></span><i data-lucide="chevron-right" aria-hidden="true"></i></button>`).join('') || TOC.empty('shield', 'No teams in this event yet')}</div>`);
  }
  async function confirmPlace(id, teamId) {
    if (!(await act(api.post(`free-agents/${id}/assign/`, { team_id: teamId }), 'The player is in the team.'))) return;
    TOC.drawer.close();
    await load();
  }

  /* ── One participant ── */

  const panel = (title, body) => (body ? `<section class="tc-panel"><div class="tc-panel__head"><h3>${title}</h3></div>${body}</section>` : '');

  function paymentPanel(payment) {
    if (!payment) return '';
    const proof = TOC.safeUrl(payment.proof_image);
    return panel('Payment', `${facts([
      ['Status', { html: `<span class="tc-badge ${PAY[payment.status_display] || ''}">${esc(payment.status_display)}</span>` }], ['Method', payment.method], ['Amount', payment.amount_bdt && `৳${payment.amount_bdt}`],
      ['Transaction ID', payment.transaction_id], ['Sent from', payment.payer_account_number], ['Reference', payment.reference_number], ['Checked by', payment.verified_by], ['Why it was rejected', payment.reject_reason]])}
      ${proof ? `<div class="tc-panel__body"><a class="tc-proof" href="${esc(proof)}" target="_blank" rel="noopener noreferrer"><img src="${esc(proof)}" alt="Payment proof. Opens full size."></a></div>` : ''}`);
  }

  function lineupPanel(player) {
    const role = (entry) => (entry.role === 'OWNER' || entry.is_igl || entry.is_tournament_captain ? '<span class="tc-badge is-gold">Captain</span>' : entry.roster_slot === 'SUBSTITUTE' ? '<span class="tc-badge">Sub</span>' : '');
    return player.lineup_snapshot?.length ? panel(`Lineup (${player.lineup_snapshot.length})`, `<div class="tc-rows tc-panel__list">${player.lineup_snapshot.map((entry) => {
      const name = entry.display_name || entry.username || 'Unknown';
      return `<div class="tc-row"><span class="tc-row__main"><strong>${entry.username ? `<a href="/@${esc(entry.username)}/" target="_blank" rel="noopener">${esc(name)}</a>` : esc(name)}</strong><small>${esc(entry.game_id || `No ${TOC.config.gameIdLabel}`)}</small></span>${role(entry)}</div>`;
    }).join('')}</div>`) : '';
  }

  function moreActions(player) {
    const row = (action, icon, title, text, cap = 'manage_registrations') => `<button type="button" class="tc-row" data-cap-require="${cap}" data-click="TOC.participants.run" data-click-args='["${action}", ${player.id}]'><span class="tc-row__icon"><i data-lucide="${icon}" aria-hidden="true"></i></span><span class="tc-row__main"><strong>${title}</strong><small>${text}</small></span></button>`;
    const inside = !['rejected', 'cancelled', 'no_show'].includes(player.status);
    return `<details class="tc-fold"><summary>More actions</summary><div class="tc-rows">
      ${inside ? row('checkin', 'user-check', player.checked_in ? 'Undo check-in' : 'Check in', player.checked_in ? 'Mark them as not here yet' : 'Mark them as here and ready') : row('waitlist', 'undo-2', 'Give another chance', 'Move them to the waitlist')}
      ${TOC.config.hasEntryFee && inside && player.payment?.status !== 'verified' ? row('waive', 'ticket-check', 'Waive the entry fee', 'Let them join without paying', 'approve_payments') : ''}
      ${player.is_guest_team ? row('convert', 'shield-check', 'Turn into a normal team', 'This team signed up as a guest') : ''}
      ${['confirmed', 'auto_approved'].includes(player.status) ? row('disqualify', 'user-x', 'Remove from the event', 'They lose their place') : ''}
      ${player.is_hard_blocked ? row('unblock', 'lock-open', 'Lift the block', esc(player.hard_block_reason)) : row('block', 'ban', 'Block', 'Remove them and stop them signing up again')}
    </div></details>`;
  }

  async function openDetail(id) {
    const revision = TOC.drawer.open('Loading', '<div class="tc-skel"><i></i><i></i><i></i></div>');
    try {
      const player = await api.get(`participants/${id}/`);
      if (revision !== TOC.drawer.revision) return;
      current = player;
      const answers = Object.entries({ ...player.registration_data, ...(player.registration_data?.identity || {}) })
        .filter(([key, value]) => value !== null && value !== '' && typeof value !== 'object' && !['identity_source', 'disqualification_reason'].includes(key))
        .map(([key, value]) => [IDENTITY[key] || key.replace(/_/g, ' ').replace(/^./, (letter) => letter.toUpperCase()), value === true ? 'Yes' : value]);
      const team = player.team_info || {};
      const captain = player.coordinator || {};
      const link = (url, label) => (TOC.safeUrl(url) ? `<a class="tc-btn is-sm" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${label}</a>` : '');
      const links = link(player.team_slug && `/teams/${player.team_slug}/`, 'Team page') + link(!player.team_id && player.username && `/@${player.username}/`, 'Player profile') + link(team.discord_url, 'Discord') + link(team.website_url, 'Website');
      const body = `<div class="tc-stack">
        ${flags(player).length ? `<div class="tc-notice is-flush"><i data-lucide="triangle-alert" aria-hidden="true"></i><p>${flags(player).map((flag) => `<strong>${esc(flag.message)}</strong>${esc(flag.details || '')}`).join('<br>')}</p></div>` : ''}
        ${player.out_reason && !['confirmed', 'auto_approved'].includes(player.status) ? `<p class="tc-quote">${esc(player.out_reason)}</p>` : ''}
        ${facts([['Status', { html: badge(player) }], ['Sign-up number', player.registration_number], ['Signed up', TOC.when(player.registered_at)], ['Check-in', player.checked_in ? 'Done' : 'Not yet'],
    ['Seed', player.seed], ['Slot', player.slot_number], ['Waitlist place', player.waitlist_position], ['Captain', captain.display_name], [`Captain's ${player.game_meta?.game_id_label || 'Game ID'}`, captain.game_id]], 'is-flush')}
        ${links ? `<div class="flex flex-wrap gap-2">${links}</div>` : ''}
        ${paymentPanel(player.payment)}
        ${panel('How to reach them', facts((player.communication_channels || []).map((channel) => [channel.label, channel.value])))}
        ${lineupPanel(player)}
        ${panel('Sign-up answers', facts(answers))}
        ${moreActions(player)}</div>`;
      const decide = REVIEW.includes(player.status) ? button('reject', id, 'Reject', 'is-danger') + (canPay && player.payment?.status_display === 'Pending' ? button('verify', id, 'Confirm payment', 'tc-btn-primary', 'approve_payments') : button('approve', id, 'Approve', 'tc-btn-primary'))
        : player.status === 'waitlisted' ? button('promote', id, 'Move into the event', 'tc-btn-primary') : '';
      TOC.drawer.open(player.participant_name, body, `<div class="tc-row__actions">${button('message', id, 'Message', 'mr-auto')}${decide}</div>`);
    } catch (e) {
      TOC.drawer.close();
      TOC.toast(e.message, 'error');
    }
  }

  async function run(action, id) {
    const { path, done, ask, refund, body: build } = ACTIONS[action];
    const revision = TOC.drawer.revision;
    const inSheet = !TOC.drawer.el().classList.contains('hidden');
    let body = {};
    if (ask) {
      const answer = await TOC.ask(ask);
      if (answer === null) return;
      body = build ? build(answer) : { reason: answer };
    }
    if (refund && canPay && current?.id === id && current.payment?.status === 'verified') {
      body.auto_refund = !!(await TOC.ask({ title: 'Give the entry fee back too?', message: 'The payment is marked as refunded. Send the money yourself.', confirmText: 'Mark as refunded', cancelText: 'No refund', danger: false }));
    }
    if (!(await act(api.post(`participants/${id}/${path}/`, body), done))) return;
    await refresh();
    if (inSheet && revision === TOC.drawer.revision) {
      if (action === 'checkin' || action === 'message') openDetail(id); else TOC.drawer.close();
    }
  }

  async function bulk(action) {
    const count = picked.size;
    let why = '';
    if (action === 'reject') {
      why = await TOC.ask({ title: `Reject ${count} sign-ups?`, confirmText: 'Reject them', input: reason('Reason', false) });
      if (why === null) return;
    }
    const result = await act(api.post('participants/bulk-action/', { action, ids: [...picked], reason: why }), (answer) => answer.processed && `${answer.processed} of ${answer.total_requested} done.`);
    if (!result) return;
    if (result.errors?.length) TOC.toast(`${result.errors.length} could not be changed: ${result.errors[0].error}`, 'warning');
    picked.clear();
    await refresh();
  }
  function pickAll(on) {
    picked.clear();
    if (on) data.results.forEach((row) => picked.add(row.id));
    render();
  }

  $('participants-list').addEventListener('change', ({ target }) => {
    if (!target.dataset.pick) return;
    picked[target.checked ? 'add' : 'delete'](Number(target.dataset.pick));
    renderBulk();
  });
  $('participants-filter').addEventListener('click', (event) => {
    const item = event.target.closest('[data-filter]');
    if (!item) return;
    filter = item.dataset.filter;
    $('participants-filter').querySelectorAll('button').forEach((other) => other.setAttribute('aria-pressed', other === item));
    reload();
  });
  let typing;
  $('participants-find').addEventListener('input', () => { clearTimeout(typing); typing = setTimeout(reload, 300); });
  ['payment', 'checkin', 'order'].forEach((key) => $(`participants-${key}`)?.addEventListener('change', reload));

  const strict = $('participants-strict');
  if (strict) {
    strict.checked = !!TOC.config.verificationPolicy?.free_entry_requires_team_verification;
    strict.addEventListener('change', async () => {
      strict.disabled = true;
      if (!(await act(api.post('participants/verification-policy/', { free_entry_requires_team_verification: strict.checked }), strict.checked ? 'Strict checks are on.' : 'Strict checks are off.'))) strict.checked = !strict.checked;
      strict.disabled = false;
    });
  }

  TOC.participants = { refresh, openDetail, run, bulk, pickAll, swap, placePlayer, confirmPlace, goPage: (to) => { page = to; window.scrollTo(0, 0); return refresh(); } };
  TOC.screen('participants', load);
})();
