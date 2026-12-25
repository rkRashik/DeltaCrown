/**
 * TOC Payments: check entry fees one by one, and see where the prize money goes.
 * Data: GET /api/toc/<slug>/payments/, payments/summary/, prize-pool/, bounties/
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc, act } = TOC;
  const $ = (id) => document.getElementById(id);
  if (!$('view-payments')) return;

  const STATUS = { pending: ['is-warn', 'To check'], submitted: ['is-warn', 'To check'], verified: ['is-good', 'Paid'], rejected: ['is-bad', 'Rejected'], refunded: ['', 'Refunded'], waived: ['is-info', 'Free entry'], expired: ['', 'Expired'] };
  const money = (value) => `৳${Number(value || 0).toLocaleString('en-US', { maximumFractionDigits: 2 })}`;
  const toCheck = (row) => ['pending', 'submitted'].includes(row.status);
  const picked = new Set();
  let data = null;
  let summary = {};
  let filter = 'review';
  let page = 1;

  function render() {
    $('payments-stats').innerHTML = TOC.config.hasEntryFee || summary.total_payments ? `<div class="tc-stats">
      <div class="tc-stat"><span>Collected</span><strong>${money(summary.verified_amount)}</strong><small>of ${money(summary.expected_revenue)} expected</small></div>
      <div class="tc-stat ${summary.pending_count ? 'is-warn' : ''}"><span>To check</span><strong>${summary.pending_count || 0}</strong><small>${money(summary.pending_amount)}</small></div>
      <div class="tc-stat"><span>Paid</span><strong>${summary.verified_count || 0}</strong><small>${esc((summary.method_breakdown || []).map((item) => `${item.method} ${item.count}`).join(', ') || 'no payments yet')}</small></div>
      <div class="tc-stat"><span>Refunded</span><strong>${money(summary.refunded_amount)}</strong><small>${summary.refunded_count || 0} payments</small></div></div>` : '';
    TOC.badge('payments', summary.pending_count);

    const searching = $('payments-find').value.trim();
    $('payments-list').innerHTML = data.results.map((row) => {
      const [tone, label] = STATUS[row.status] || ['', row.status_display];
      return `<div class="tc-row is-wide">${toCheck(row) ? `<input type="checkbox" class="tc-check" data-pick="${row.id}" aria-label="Pick ${esc(row.participant_name)}" ${picked.has(row.id) ? 'checked' : ''}>` : ''}
        <span class="tc-row__icon"><i data-lucide="${row.proof_url ? 'receipt' : 'banknote'}" aria-hidden="true"></i></span>
        <button type="button" class="tc-row__main" data-click="TOC.payments.open" data-click-args="[${row.id}]"><strong>${esc(row.participant_name)}</strong><small>${esc([row.method_display, row.transaction_id, row.payer_account_number].filter(Boolean).join(', ') || 'No payment details')}</small></button>
        <span class="tc-row__badges"><strong class="tc-score">${money(row.amount)}</strong><span class="tc-badge ${tone}">${esc(label)}</span></span></div>`;
    }).join('') || (searching ? TOC.empty('search', 'No payment matches')
      : !TOC.config.hasEntryFee ? TOC.empty('ticket', 'This event is free to join', 'Payments show up here when you set an entry fee in Settings.')
        : filter === 'review' ? TOC.empty('circle-check', 'Nothing to check', 'New payments show up here when players send them.') : TOC.empty('banknote', 'No payments yet'));
    $('payments-pages').innerHTML = TOC.pages(data, 'TOC.payments.goPage');
    renderBulk();
    TOC.icons();
  }
  function renderBulk() {
    $('payments-bulk').hidden = !picked.size;
    $('payments-bulk').querySelector('strong').textContent = `${picked.size} picked`;
  }

  async function refresh() {
    const query = new URLSearchParams({ page, status: filter, search: $('payments-find').value.trim() });
    try {
      [data, summary] = await Promise.all([api.get(`payments/?${query}`), api.get('payments/summary/')]);
      render();
    } catch (e) {
      if (!data) TOC.failed($('payments-list'), e);
    }
  }
  function reload() { page = 1; picked.clear(); return refresh(); }

  /* ── One payment ── */

  function open(id) {
    const row = data.results.find((item) => item.id === id);
    const proof = TOC.safeUrl(row.proof_url);
    const pdf = /\.pdf(\?|$)/i.test(proof);
    const action = (name, label, tone) => `<button type="button" class="tc-btn ${tone}" data-click="TOC.payments.${name}" data-click-args="[${id}]">${label}</button>`;
    TOC.drawer.open(row.participant_name, `<div class="tc-stack">
      ${proof ? (pdf ? `<a class="tc-btn" href="${esc(proof)}" target="_blank" rel="noopener noreferrer"><i data-lucide="file-text" aria-hidden="true"></i>Open the proof (PDF)</a>`
    : `<a class="tc-proof" href="${esc(proof)}" target="_blank" rel="noopener noreferrer"><img src="${esc(proof)}" alt="Payment proof. Opens full size."></a>`) : '<p class="tc-quote">No screenshot was sent with this payment.</p>'}
      ${TOC.facts([['Amount', money(row.amount)], ['Method', row.method_display], ['Transaction ID', row.transaction_id], ['Sent from', row.payer_account_number], ['Sign-up number', row.registration_number], ['Sent', row.submitted_at && TOC.when(row.submitted_at)],
    ['Checked by', row.verified_by], ['Checked', row.verified_at && TOC.when(row.verified_at)], ['Why it was rejected', row.reject_reason], ['Why it is free', row.waive_reason]], 'is-flush')}</div>`,
    toCheck(row) ? `<div class="tc-row__actions">${action('reject', 'Reject', 'is-danger')}${action('verify', 'Confirm payment', 'tc-btn-primary')}</div>`
      : row.status === 'verified' ? `<div class="tc-row__actions">${action('refund', 'Mark as refunded', 'is-danger')}</div>` : '');
  }

  // After one payment is confirmed the next one opens, so a queue takes one click each.
  async function verify(id) {
    if (!(await act(api.post(`payments/${id}/verify/`, {}), 'Payment confirmed.'))) return;
    picked.delete(id);
    await refresh();
    const next = data.results.find((row) => toCheck(row) && row.id !== id);
    if (next) open(next.id); else TOC.drawer.close();
  }
  async function withReason(id, path, ask, done) {
    const reason = await TOC.ask(ask);
    if (reason === null || !(await act(api.post(`payments/${id}/${path}/`, { reason }), done))) return;
    TOC.drawer.close();
    await refresh();
  }
  const reject = (id) => withReason(id, 'reject', { title: 'Reject this payment?', message: 'The player is told why and can send it again.', confirmText: 'Reject', input: { label: 'What is wrong?', multiline: true } }, 'Payment rejected.');
  const refund = (id) => withReason(id, 'refund', { title: 'Mark as refunded?', message: 'This only updates the record. Send the money back yourself.', confirmText: 'Mark as refunded', input: { label: 'Reason', multiline: true } }, 'Marked as refunded.');

  async function bulkVerify() {
    const ok = await TOC.ask({ title: `Confirm ${picked.size} payments?`, message: 'Do this only when you have seen the money for each one.', confirmText: 'Confirm them', danger: false });
    const result = ok && await act(api.post('payments/bulk-verify/', { ids: [...picked] }), (answer) => answer.processed && `${answer.processed} of ${answer.total_requested} confirmed.`);
    if (!result) return;
    if (result.errors.length) TOC.toast(`${result.errors.length} could not be confirmed: ${result.errors[0].error}`, 'warning');
    await reload();
  }

  /* ── Prize money and special prizes ── */

  let bounties = [];
  async function loadPrizes() {
    const [pool, list] = await Promise.all([api.get('prize-pool/').catch(() => null), api.get('bounties/').catch(() => ({ results: [] }))]);
    if (pool) {
      const cut = (value, pct) => Number(value) > 0 && `−${money(value)} (${Number(pct)}%)`;
      $('payments-pool').innerHTML = Number(pool.gross_prize_pool) > 0
        ? `${TOC.facts([['Total', money(pool.gross_prize_pool)], ['Platform fee', cut(pool.platform_cut, pool.platform_fee_pct)], ['Organizer fee', cut(pool.organizer_cut, pool.organizer_fee_pct)],
          ['Special prizes', Number(pool.bounty_allocation) > 0 && `−${money(pool.bounty_allocation)}`], ['For the winners', money(pool.distributable_pool)], ...pool.placements.map((item) => [`Place ${item.place}`, `${money(item.amount)} (${Number(item.percentage)}%)`])])}`
        : TOC.empty('trophy', 'No prize money set');
    }
    bounties = list.results || [];
    $('payments-bounties').innerHTML = bounties.map((item) => `<div class="tc-row"><span class="tc-row__main"><strong>${esc(item.name)}</strong><small>${esc(item.is_assigned ? `Won by ${item.assigned_to}` : [item.bounty_type_display, item.sponsor_name].filter(Boolean).join(', '))}</small></span>
      <strong class="tc-score">${money(item.prize_amount)}</strong>${item.is_assigned ? '' : `<button type="button" class="tc-btn is-sm" data-click="TOC.payments.pickWinner" data-click-args='["${esc(item.id)}"]'>Pick winner</button>
      <button type="button" class="tc-icon-btn is-danger" aria-label="Delete ${esc(item.name)}" data-click="TOC.payments.deleteBounty" data-click-args='["${esc(item.id)}"]'><i data-lucide="trash-2" aria-hidden="true"></i></button>`}</div>`).join('')
      || TOC.empty('award', 'No special prizes', 'For example best player or top scorer.');
    TOC.icons();
  }

  function newBounty() {
    const option = ([value, label]) => `<option value="${value}">${label}</option>`;
    TOC.drawer.open('Add a special prize', `<form id="bounty-form" class="tc-form" data-submit-action="TOC.payments.saveBounty">
      <div class="tc-field"><label for="bounty-name">Name</label><input id="bounty-name" name="name" class="tc-input" required maxlength="200" placeholder="Best player"></div>
      <div class="tc-form-row"><div class="tc-field"><label for="bounty-amount">Amount (৳)</label><input id="bounty-amount" name="prize_amount" type="number" min="1" step="0.01" class="tc-input" required></div>
        <div class="tc-field"><label for="bounty-type">How it is won</label><select id="bounty-type" name="bounty_type" class="tc-input">${[['mvp', 'Best player'], ['stat_leader', 'Tops a stat'], ['community_vote', 'Fans vote'], ['special_achievement', 'Special moment'], ['custom', 'Something else']].map(option).join('')}</select></div></div>
      <div class="tc-form-row"><div class="tc-field"><label for="bounty-source">Paid from</label><select id="bounty-source" name="source" class="tc-input">${[['prize_pool', 'The prize money'], ['sponsor', 'A sponsor'], ['platform', 'OwnLobby']].map(option).join('')}</select></div>
        <div class="tc-field"><label for="bounty-sponsor">Sponsor (optional)</label><input id="bounty-sponsor" name="sponsor_name" class="tc-input" maxlength="200"></div></div>
      <div class="tc-field"><label for="bounty-text">Description (optional)</label><textarea id="bounty-text" name="description" class="tc-input" rows="3"></textarea></div></form>`,
    '<div class="tc-row__actions"><button type="submit" form="bounty-form" class="tc-btn tc-btn-primary">Add prize</button></div>');
  }
  async function saveBounty() {
    const saved = await act(api.post('bounties/', Object.fromEntries(new FormData($('bounty-form')))), 'Prize added.');
    if (!saved) return;
    TOC.drawer.close();
    await loadPrizes();
  }
  async function pickWinner(id) {
    const { participants = [] } = await api.get('checkin/');
    TOC.drawer.open(`Who wins ${bounties.find((item) => item.id === id).name}?`, `<div class="tc-card tc-rows">${participants.map((player) => `<button type="button" class="tc-row" data-click="TOC.payments.giveBounty" data-click-args='["${esc(id)}", ${player.id}, "${esc(player.display_name)}"]'>
      ${TOC.face(player.display_name, player.team_logo)}<span class="tc-row__main"><strong>${esc(player.display_name)}</strong></span></button>`).join('') || TOC.empty('users', 'No players yet')}</div>`);
  }
  async function giveBounty(id, registrationId, name) {
    const reason = await TOC.ask({ title: `Give this prize to ${name}?`, message: 'The winner cannot be changed here afterwards.', confirmText: 'Give the prize', danger: false, input: { label: 'Why (optional)', required: false } });
    if (reason === null || !(await act(api.post(`bounties/${id}/assign/`, { registration_id: registrationId, reason }), `${name} wins the prize.`))) return;
    TOC.drawer.close();
    await loadPrizes();
  }
  async function deleteBounty(id) {
    if (await TOC.ask({ title: 'Delete this prize?', confirmText: 'Delete' }) && await act(api.delete(`bounties/${id}/`), 'Prize deleted.')) await loadPrizes();
  }

  $('payments-list').addEventListener('change', ({ target }) => {
    if (!target.dataset.pick) return;
    picked[target.checked ? 'add' : 'delete'](Number(target.dataset.pick));
    renderBulk();
  });
  $('payments-filter').addEventListener('click', (event) => {
    const item = event.target.closest('[data-filter]');
    if (!item) return;
    filter = item.dataset.filter;
    $('payments-filter').querySelectorAll('button').forEach((other) => other.setAttribute('aria-pressed', other === item));
    reload();
  });
  let typing;
  $('payments-find').addEventListener('input', () => { clearTimeout(typing); typing = setTimeout(reload, 300); });

  TOC.payments = {
    refresh, open, verify, reject, refund, bulkVerify, newBounty, saveBounty, pickWinner, giveBounty, deleteBounty,
    clearPicked: () => { picked.clear(); render(); },
    goPage: (to) => { page = to; window.scrollTo(0, 0); return refresh(); },
  };
  TOC.screen('payments', ({ background } = {}) => { refresh(); if (!background) loadPrizes(); });
})();
