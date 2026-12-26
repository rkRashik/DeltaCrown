/**
 * TOC Disputes: result disputes and help requests from the player hub, decided in one side sheet.
 * Data: GET /api/toc/<slug>/disputes/
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc } = TOC;
  const $ = (id) => document.getElementById(id);
  if (!$('view-disputes')) return;

  const GROUP = { open: 'open', under_review: 'open', escalated: 'escalated' };
  const SEVERITY = { critical: 0, high: 1, medium: 2, low: 3 };
  const STATUS = {
    open: ['is-warn', 'New'], under_review: ['is-info', 'In review'], escalated: ['is-bad', 'Passed up'],
    resolved_for_submitter: ['is-good', 'Settled'], resolved_for_opponent: ['is-good', 'Settled'], cancelled: ['', 'Cancelled'], dismissed: ['', 'Dismissed'],
  };
  let items = null;
  let filter = 'open';
  let current = null;

  const groupOf = (item) => GROUP[item.status] || 'closed';
  const isHelp = (item) => item.source_type === 'hub_support';
  const titleOf = (item) => (isHelp(item) ? item.subject || item.reason_display : item.reason_display);
  const badge = (item) => { const [tone, label] = STATUS[item.status] || STATUS.open; return `<span class="tc-badge ${tone}">${label}</span>`; };
  const path = (item, action) => `disputes/${item.id}/${action}/`;

  function render() {
    const query = $('disputes-find').value.trim().toLowerCase();
    const source = $('disputes-source').value;
    const count = (key) => items.filter((item) => groupOf(item) === key).length;
    $('disputes-open-count').textContent = count('open') || '';
    $('disputes-escalated-count').textContent = count('escalated') || '';
    $('disputes-closed-count').textContent = count('closed') || '';
    TOC.badge('disputes', count('open') + count('escalated'));

    const list = items.filter((item) => groupOf(item) === filter && (!source || item.source_type === source)
      && [titleOf(item), item.description, item.match_label, item.opened_by_name, item.opened_by_team_name].join(' ').toLowerCase().includes(query));
    if (filter !== 'closed') list.sort((a, b) => (SEVERITY[a.severity] ?? 4) - (SEVERITY[b.severity] ?? 4));
    $('disputes-list').innerHTML = list.map((item) => `<button type="button" class="tc-row" data-click="TOC.disputes.openDetail" data-click-args='["${esc(item.ui_id)}"]'>
        <span class="tc-row__icon ${filter === 'closed' ? '' : item.severity === 'critical' ? 'is-bad' : 'is-warn'}"><i data-lucide="${isHelp(item) ? 'life-buoy' : 'scale'}" aria-hidden="true"></i></span>
        <span class="tc-row__main"><strong>${esc(titleOf(item))}</strong><small>${esc([item.match_label, item.opened_by_team_name || item.opened_by_name, TOC.ago(item.opened_at)].filter(Boolean).join(', '))}</small></span>
        ${badge(item)}<i data-lucide="chevron-right" aria-hidden="true"></i></button>`).join('')
      || (query || source ? TOC.empty('search', 'Nothing matches')
        : filter === 'open' ? TOC.empty('circle-check', 'Nothing to decide', 'When a player disputes a result or asks for help, it shows up here.')
          : TOC.empty('scale', filter === 'escalated' ? 'Nothing was passed up' : 'Nothing settled yet'));
    TOC.icons();
  }

  async function refresh() {
    try {
      items = (await api.get('disputes/')).disputes || [];
      render();
    } catch (e) {
      if (!items) TOC.failed($('disputes-list'), e);
    }
  }

  function proof(item) {
    const link = [item.file_url, item.url].find((url) => /^(https?:\/\/|\/)/.test(url || ''));
    const label = esc(item.notes || String(item.evidence_type || 'File').replace(/_/g, ' '));
    const icon = `<i data-lucide="${item.evidence_type === 'video' ? 'video' : 'image'}" aria-hidden="true"></i>`;
    return link ? `<a class="tc-row" href="${esc(link)}" target="_blank" rel="noopener noreferrer"><span class="tc-row__icon">${icon}</span><span class="tc-row__main"><strong>${label}</strong></span><i data-lucide="external-link" aria-hidden="true"></i></a>`
      : `<div class="tc-row"><span class="tc-row__icon">${icon}</span><span class="tc-row__main"><strong>${label}</strong></span></div>`;
  }

  async function openDetail(ref) {
    const help = ref.startsWith('hub-');
    const id = parseInt(ref.replace(/^\D+/, ''), 10);
    const revision = TOC.drawer.open('Loading', '<div class="tc-skel"><i></i><i></i><i></i></div>');
    try {
      const [item, staff] = await Promise.all([
        api.get(help ? `disputes/hub-tickets/${id}/` : `disputes/${id}/`),
        api.get('staff/').catch(() => []),
      ]);
      if (revision !== TOC.drawer.revision) return;
      current = item;
      const open = groupOf(item) !== 'closed' && item.is_actionable !== false;
      const fact = (label, value) => (value ? `<div><dt>${label}</dt><dd>${esc(value)}</dd></div>` : '');
      TOC.drawer.open(titleOf(item), `
        <div class="tc-stack">
          <p class="tc-quote">${esc(item.description || 'No message was written.')}</p>
          <dl class="tc-facts-list is-flush">${fact('Match', item.match_label)}${fact('From', item.opened_by_team_name ? `${item.opened_by_name} (${item.opened_by_team_name})` : item.opened_by_name)}
            ${fact('Sent', TOC.when(item.opened_at))}${fact(open ? 'Handled by' : 'Settled by', item.resolved_by_name)}${fact('Settled', item.resolved_at && TOC.when(item.resolved_at))}
            <div><dt>Status</dt><dd>${badge(item)}</dd></div></dl>
          ${item.evidence?.length ? `<section class="tc-panel"><div class="tc-panel__head"><h3>Proof</h3></div><div class="tc-rows tc-panel__list">${item.evidence.map(proof).join('')}</div></section>` : ''}
          ${item.resolution_notes ? `<div><p class="tc-label">Notes</p><p class="tc-quote">${esc(item.resolution_notes)}</p></div>` : ''}
          ${item.match_id && !help ? `<a class="tc-btn" href="#matches" data-click="TOC.drawer.close"><i data-lucide="swords" aria-hidden="true"></i>Open matches to fix the score</a>` : ''}
          ${open ? `<form class="tc-form" data-cap-require="resolve_disputes" data-submit-action="TOC.disputes.resolve">
            ${help ? '' : `<fieldset class="tc-form"><legend class="tc-label mb-2">Your decision</legend>
              <label class="toc-stage-choice"><input type="radio" name="ruling" value="submitter_wins" required><span><strong>The submitted result stands</strong><small>You check and save it next</small></span></label>
              <label class="toc-stage-choice"><input type="radio" name="ruling" value="opponent_wins"><span><strong>The dispute is right</strong><small>You enter the right score next</small></span></label>
              <label class="toc-stage-choice"><input type="radio" name="ruling" value="cancelled"><span><strong>Cancel the dispute</strong></span></label></fieldset>`}
            <div class="tc-field"><label for="dispute-notes">${help ? 'What you did' : 'Why (kept with the dispute)'}</label><textarea id="dispute-notes" class="tc-input" rows="3"></textarea></div>
            <div class="tc-field"><label for="dispute-staff">Hand it to someone else</label><select id="dispute-staff" class="tc-input"><option value="">Keep it as it is</option>
              ${staff.map((person) => `<option value="${person.user_id}">${esc(person.display_name || person.username)}</option>`).join('')}</select></div></form>` : ''}
        </div>`,
      open ? `<div class="tc-row__actions" data-cap-require="resolve_disputes"><button type="button" class="tc-btn mr-auto" data-click="TOC.disputes.escalate">Pass up</button>
          <button type="button" class="tc-btn tc-btn-primary" data-click="TOC.disputes.resolve">${help ? 'Mark as solved' : 'Settle dispute'}</button></div>` : '');
      $('dispute-staff')?.addEventListener('change', (event) => event.target.value && assign(event.target.value));
    } catch (e) {
      TOC.drawer.close();
      TOC.toast(e.message, 'error');
    }
  }

  async function finish(request, done) {
    if (!(await TOC.act(request, done))) return false;
    TOC.drawer.close();
    refresh();
    return true;
  }
  async function resolve() {
    const item = current;
    const ruling = isHelp(current) ? 'submitter_wins' : document.querySelector('[name="ruling"]:checked')?.value;
    if (!ruling) return TOC.toast('Pick a decision first.', 'warning');
    const done = await finish(api.post(path(current, 'resolve'), { ruling, resolution_notes: $('dispute-notes').value.trim(), source_type: current.source_type }), isHelp(current) ? 'Marked as solved.' : 'The dispute is settled. Now save the score.');
    if (done && !isHelp(item)) TOC.matches.openSettled(item.match_id, ruling !== 'opponent_wins' && item.submission_id);
  }
  async function escalate() {
    const reason = await TOC.ask({ title: 'Pass this up?', message: 'It stays open and is marked for the head admin.', confirmText: 'Pass up', danger: false, input: { label: 'Reason (optional)', required: false, multiline: true } });
    if (reason !== null) await finish(api.post(path(current, 'escalate'), { reason, source_type: current.source_type }), 'Passed up.');
  }
  const assign = (staffId) => finish(api.post(path(current, 'assign'), { staff_user_id: Number(staffId), source_type: current.source_type }), 'Handed over.');

  $('disputes-find').addEventListener('input', () => items && render());
  $('disputes-source').addEventListener('change', () => items && render());
  $('disputes-filter').addEventListener('click', (event) => {
    const button = event.target.closest('[data-filter]');
    if (!button || !items) return;
    filter = button.dataset.filter;
    $('disputes-filter').querySelectorAll('button').forEach((item) => item.setAttribute('aria-pressed', item === button));
    render();
  });

  TOC.disputes = { refresh, openDetail, resolve, escalate };
  TOC.screen('disputes', refresh);
})();
