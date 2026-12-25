/**
 * TOC Results and awards: final places, special award winners, and prize claims.
 * Data: prizes/ and its placements/, claims/, publish/ and bronze/ actions.
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc, act } = TOC;
  const { amount, ordinal } = TOC.prizes || {};
  const $ = (id) => document.getElementById(id);
  if (!$('results-places')) return;

  let data = null;

  const CLAIM = { pending: ['Asks for the prize', 'is-warn'], processing: ['Approved, not sent yet', 'is-warn'], paid: ['Prize sent', 'is-good'], rejected: ['Turned down', ''] };
  const badge = (text, tone = '') => `<span class="tc-badge ${tone}">${text}</span>`;
  const button = (text, action, args, tone = '') => `<button type="button" class="tc-btn is-sm ${tone}" data-click="TOC.results.${action}" data-click-args='${JSON.stringify(args)}'>${text}</button>`;
  const prizeOf = (row) => amount(row.prize, data.config.currency);

  /* ── Drawing ──────────────────────────────────────────────── */

  function render() {
    const { operations: ops, capabilities: may, config } = data;
    const state = ops.status;
    const rows = ops.placements;
    const open = rows.filter((row) => ['pending', 'processing'].includes(row.claim?.status));
    const paid = rows.filter((row) => row.claim?.status === 'paid').length;
    const withPrize = config.placements.filter((tier) => tier.fiat || tier.coins).length;
    const missing = ops.special_awards.filter((award) => award.awaiting_recipient).length;

    $('results-stats').innerHTML = [
      ['Prize money', amount({ fiat: data.public_preview.fiat_pool, coins: data.public_preview.coin_pool }, config.currency) || 'None', withPrize ? `for ${withPrize} ${withPrize === 1 ? 'place' : 'places'}` : 'set it in Prizes'],
      ['Claims to handle', open.length, open.length ? 'winners are waiting' : 'nothing is waiting', open.length ? 'is-warn' : ''],
      ['Prizes sent', `${paid} of ${withPrize}`, 'marked as sent by you'],
      ['Awards without a winner', missing, `${ops.special_awards.length} ${ops.special_awards.length === 1 ? 'award' : 'awards'} in total`, missing && state.completed ? 'is-warn' : ''],
    ].map(([label, value, hint, tone = '']) => `<div class="tc-stat ${tone}"><span>${label}</span><strong>${esc(value)}</strong><small>${hint}</small></div>`).join('');

    const publish = $('results-publish');
    publish.hidden = !state.results_available || !rows.length || !may.can_publish_placements;
    publish.textContent = state.placements_published ? 'Publish again' : 'Publish results';
    publish.classList.toggle('tc-btn-primary', state.completed && !state.placements_published);
    $('results-state').textContent = state.placements_published ? 'Published. Everyone can see them.' : state.completed ? 'Not published yet.' : 'The event is not over. Places can change.';

    const third = state.placement_resolution;
    $('results-notice').hidden = !third.message;
    $('results-notice').innerHTML = !third.message ? '' : `<i data-lucide="medal" aria-hidden="true"></i><p><strong>Third place is not decided</strong>${third.third_place_match_exists ? 'The third-place match has no result yet.' : 'The two players who lost in the semi-finals did not play each other. Their prize waits until this is decided.'}</p>${third.third_place_match_exists ? '<button type="button" class="tc-btn is-sm" data-click="TOC.navigate" data-click-args=\'["matches"]\'>Open matches</button>' : third.can_create_third_place_match && may.can_publish_placements ? button('Make a third-place match', 'makeThirdPlace', []) : ''}`;

    $('results-places').innerHTML = rows.map((row, i) => {
      const name = row.placement_unresolved ? 'Not decided' : row.team_name || row.result_label;
      const [text, tone] = CLAIM[row.claim?.status] || [];
      const choose = may.can_publish_placements && (row.placement_unresolved || ([3, 4].includes(row.rank) && row.source !== 'table'));
      return `<div class="tc-row"><span class="tc-rank ${row.rank === 1 ? 'is-first' : ''}">${row.rank}</span>${TOC.face(name, row.image_url)}
        <span class="tc-row__main is-text"><strong>${esc(name)}</strong><small>${esc([row.title, prizeOf(row)].filter(Boolean).join(', '))}</small></span>
        <span class="tc-row__badges">${text ? badge(text, tone) : prizeOf(row) && state.completed && !row.placement_unresolved ? badge('Prize not claimed yet') : ''}${row.certificate ? badge('Certificate') : ''}</span>
        <span class="tc-row__actions">${row.claim ? button(row.actions.can_review_claim ? 'Handle claim' : 'See claim', 'openClaim', [i], row.actions.can_review_claim ? 'tc-btn-primary' : '') : ''}${choose ? button(row.placement_unresolved ? 'Choose' : 'Change', 'choosePlace', [row.rank]) : ''}</span></div>`;
    }).join('') || TOC.empty('flag', 'No results yet', 'The first places appear here when the last round is played.');

    $('results-awards').innerHTML = ops.special_awards.map((award, i) => `<div class="tc-row"><span class="tc-row__icon"><i data-lucide="${esc(award.icon)}" aria-hidden="true"></i></span>
      <span class="tc-row__main is-text"><strong>${esc(award.title)}</strong><small>${esc(award.awaiting_recipient ? 'No winner yet' : award.recipient_name)}${prizeOf({ prize: award }) || award.reward_text ? `<br>${esc([prizeOf({ prize: award }), award.reward_text].filter(Boolean).join(' and '))}` : ''}</small></span>
      <span class="tc-row__actions">${may.can_edit_prizes ? button(award.awaiting_recipient ? 'Choose' : 'Change', 'chooseAward', [i]) : ''}</span></div>`).join('') || TOC.empty('award', 'No special awards', 'Add awards such as MVP or top scorer in Prizes.');
    TOC.icons();
  }

  async function run(request, done) {
    const result = await act(request, done);
    if (!result) return false;
    data = result;
    render();
    return true;
  }

  /* ── Choosing a player or team ────────────────────────────── */

  let pick = null;
  let people = [];
  let turn = 0;

  async function find(query) {
    const mine = ++turn;
    const box = document.getElementById('results-people');
    try {
      const { results } = await api.get(`prizes/recipients/?q=${encodeURIComponent(query)}`);
      if (mine !== turn || !box) return;
      people = results;
      box.innerHTML = results.map((person, i) => `<button type="button" class="tc-row" data-click="TOC.results.choose" data-click-args="[${i}]">${TOC.face(person.name, person.image_url)}<span class="tc-row__main is-text"><strong>${esc(person.name)}</strong><small>${esc(person.subtitle)}</small></span></button>`).join('') || TOC.empty('search', 'Nobody found', 'Try another name.');
      TOC.icons();
    } catch (e) {
      TOC.failed(box, e);
    }
  }
  function openPicker(title, done, footer = '') {
    pick = done;
    TOC.drawer.open(title, `<div class="tc-find"><i data-lucide="search" aria-hidden="true"></i><input id="results-find" type="search" class="tc-input" placeholder="Find a name" aria-label="Find a name"></div><div id="results-people" class="tc-rows"><div class="tc-skel"><i></i><i></i><i></i></div></div>`, footer);
    let timer;
    $('results-find').addEventListener('input', (event) => { clearTimeout(timer); timer = setTimeout(() => find(event.target.value.trim()), 250); });
    TOC.icons();
    find('');
  }
  async function choose(i) { if (await pick(people[i])) TOC.drawer.close(); }

  const choosePlace = (rank) => openPicker(`Who finished ${ordinal(rank)}?`, (person) => run(api.post('prizes/placements/assign/', { rank, recipient_id: person.registration_id }), `${person.name} is ${ordinal(rank)} now.`));

  function setWinner(i, person) {
    const awards = data.config.special_awards.map((award, at) => (at === i ? { ...award, recipient_id: person?.registration_id || null, recipient_name: person?.name || '' } : award));
    return run(api.post('prizes/save/', { ...data.config, special_awards: awards }), person ? `${person.name} wins ${awards[i].title}.` : 'Winner removed.');
  }
  function chooseAward(i) {
    const award = data.config.special_awards[i];
    openPicker(`Who wins ${award.title}?`, (person) => setWinner(i, person), award.recipient_id || award.recipient_name ? `<button type="button" class="tc-btn is-danger" data-click="TOC.results.clearAward" data-click-args="[${i}]">Remove the winner</button>` : '');
  }
  async function clearAward(i) { if (await setWinner(i, null)) TOC.drawer.close(); }

  /* ── Claims ───────────────────────────────────────────────── */

  function openClaim(i) {
    const row = data.operations.placements[i];
    const { claim } = row;
    const { payout = {}, courier = {}, payment_review: review = {} } = claim.claim_details || {};
    const facts = [
      ['Prize', prizeOf(row)],
      ['Asked by', claim.claimed_by],
      ['Asked on', TOC.when(claim.claimed_at)],
      ['Send it with', payout.method_label || claim.payout_method],
      ['Number or account', payout.payout_number || claim.payout_destination],
      ['Account name', payout.account_name],
      ['Note from the winner', payout.note],
      ['Address', [courier.full_name, courier.phone, courier.address, courier.district, courier.notes].filter(Boolean).join(', ')],
      ['Sent on', claim.paid_at && TOC.when(claim.paid_at)],
      ['Payment reference', review.payment_reference],
      ['Staff notes', claim.admin_notes],
    ].filter(([, value]) => value);
    const act1 = (text, action, tone) => `<button type="button" class="tc-btn ${tone}" data-click="TOC.results.claim" data-click-args='[${i},"${action}"]'>${text}</button>`;
    const footer = row.actions.can_review_claim ? act1('Turn down', 'reject', 'is-danger') + (claim.status === 'pending' ? act1('Approve', 'approve', '') : '') + (row.payout_blocked ? '' : act1('I sent it', 'mark_paid', 'tc-btn-primary')) : '';
    TOC.drawer.open(row.team_name, `<p>${badge(...(CLAIM[claim.status] || [esc(claim.status)]))}</p>${TOC.facts(facts)}${claim.claim_details ? '' : '<p class="tc-hint">Payment details are only shown to staff who handle payments.</p>'}`, footer);
  }

  async function claim(i, action) {
    const row = data.operations.placements[i];
    const body = { action };
    if (action === 'reject') {
      body.notes = await TOC.ask({ title: 'Turn down this claim?', message: `${row.team_name} will not get ${prizeOf(row)}.`, confirmText: 'Turn down', input: { label: 'Why?', multiline: true } });
      if (body.notes === null) return;
    } else if (action === 'mark_paid') {
      body.payment_reference = await TOC.ask({ title: 'Did you send the prize?', message: `OwnLobby does not send ${prizeOf(row)} for you. Confirm this only after you sent it.`, confirmText: 'Yes, I sent it', danger: false, input: { label: 'Payment ID or tracking number', hint: 'Optional', required: false } });
      if (body.payment_reference === null) return;
    }
    if (await run(api.post(`prizes/claims/${row.claim.id}/action/`, body), { approve: 'Approved. Now send the prize.', reject: 'Claim turned down.', mark_paid: 'Marked as sent.' }[action])) TOC.drawer.close();
  }

  /* ── Results ──────────────────────────────────────────────── */

  async function publish() {
    const { completed, placements_published: again } = data.operations.status;
    if (!(await TOC.ask({ title: again ? 'Publish the results again?' : 'Publish the results?', message: completed ? 'The final places are counted again from the matches and shown on the event page.' : 'The event is not over yet. The places on this screen are published as the final result.', confirmText: 'Publish', danger: !completed }))) return;
    await run(api.post('prizes/publish/', {}), 'Results published.');
  }
  const makeThirdPlace = () => run(api.post('prizes/bronze/create/', {}), 'Third-place match made. Set its time in Schedule.');

  async function refresh() {
    try {
      data = await api.get('prizes/');
      render();
    } catch (e) {
      if (!data) TOC.failed($('results-places'), e);
    }
  }

  TOC.results = { refresh, publish, makeThirdPlace, choosePlace, chooseAward, clearAward, choose, openClaim, claim };
  TOC.screen('results-achievements', refresh, 60000);
})();
