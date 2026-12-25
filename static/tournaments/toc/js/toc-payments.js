/**
 * TOC Payments: check entry fees one by one.
 * Data: GET /api/toc/<slug>/payments/, payments/summary/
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
    refresh, open, verify, reject, refund, bulkVerify,
    clearPicked: () => { picked.clear(); render(); },
    goPage: (to) => { page = to; window.scrollTo(0, 0); return refresh(); },
  };
  TOC.screen('payments', refresh);
})();
