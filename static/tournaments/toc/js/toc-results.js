/**
 * TOC Results and awards: final places, special award winners, and giving everyone their prize.
 * Data: prizes/ and its placements/, fund/, send/, <prize id>/, publish/ and bronze/ actions.
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc, act } = TOC;
  const { amount, ordinal } = TOC.prizes || {};
  const $ = (id) => document.getElementById(id);
  if (!$('results-places')) return;

  let data = null;

  // Money and items, which the organizer sends themselves.
  const HAND = { waiting: ['Waiting for their details', ''], ready: ['Ready to send', 'is-warn'], asked_again: ['Asked for new details', ''], sent: ['Sent', 'is-good'] };
  const badge = (text, tone = '') => `<span class="tc-badge ${tone}">${text}</span>`;
  const button = (text, action, args, tone = '') => `<button type="button" class="tc-btn is-sm ${tone}" data-click="TOC.results.${action}" data-click-args='${JSON.stringify(args)}'>${text}</button>`;
  const prizeOf = (row) => amount(row.prize, data.config.currency);

  /* ── Drawing ──────────────────────────────────────────────── */

  /** Where one prize is, as badges. */
  function progress(d) {
    if (!d) return '';
    if (d.other_winner) return badge(`Already given to ${esc(d.other_winner)}`, 'is-bad');
    const [text, tone] = HAND[d.hand_state] || [];
    return [
      d.coins_state ? badge(d.coins_state === 'sent' ? 'Coins sent' : 'Coins not sent yet', d.coins_state === 'sent' ? 'is-good' : '') : '',
      text ? badge(d.received_at ? 'Winner got it' : text, tone) : '',
    ].join('');
  }
  const handOver = (d, list, i) => (!d || !d.hand_state || !data.capabilities.can_manage_payouts ? '' : button(d.hand_state === 'sent' ? 'Details' : 'Send', 'openPrize', [list, i], d.hand_state === 'ready' ? 'tc-btn-primary' : ''));

  /** The event's own coins: how many are here, how many the winners need, and one button to send them. */
  function renderFund(prizes) {
    const { fund, status: state } = data.operations;
    const box = $('results-fund');
    const planned = data.config.placements.concat(data.config.special_awards).reduce((total, row) => total + row.coins, 0);
    const need = state.completed ? fund?.need : planned;
    box.hidden = !fund || !(need || fund.left || prizes.some((d) => d.coins));
    if (box.hidden) return;
    const missing = Math.max(0, need - fund.left);
    const extra = Math.max(0, fund.left - need);
    const winners = prizes.filter((d) => d.coins_state === 'waiting').length;
    const coins = (n) => `${n.toLocaleString()} coins`;
    const message = !need ? (extra ? `${coins(extra)} are left over.` : 'Every coin prize was sent.')
      : missing ? `Add ${coins(missing)} more to cover the prizes.`
        : !state.completed ? 'Ready. You can send them when the event is over.'
          : !state.placements_published ? 'Ready. Publish the results, then send them.' : `Ready for ${winners} ${winners === 1 ? 'winner' : 'winners'}.`;
    box.innerHTML = `<div class="tc-fund__main"><span class="tc-row__icon is-gold"><i data-lucide="coins" aria-hidden="true"></i></span>
        <div><h2>Prize coins</h2><p><strong>${fund.left.toLocaleString()}</strong> in this event${need ? `, ${need.toLocaleString()} needed for the prizes` : ''}</p></div></div>
      ${need ? `<div class="tc-bar" role="img" aria-label="${Math.min(100, Math.floor(fund.left / need * 100))}% covered"><i style="width:${Math.min(100, fund.left / need * 100)}%"></i></div>` : ''}
      <div class="tc-fund__foot"><p class="tc-hint">${message}</p><span class="tc-row__actions">
        ${extra ? button('Take back what is left', 'takeBack', [], 'is-quiet') : ''}${button('Add coins', 'openFund', [], missing ? 'tc-btn-primary' : '')}
        ${winners && !missing && state.placements_published ? button(`Send to ${winners} ${winners === 1 ? 'winner' : 'winners'}`, 'sendCoins', [], 'tc-btn-primary') : ''}</span></div>`;
  }

  function render() {
    const { operations: ops, capabilities: may, config } = data;
    const state = ops.status;
    const rows = ops.placements;
    const pool = data.public_preview;
    const prizes = [...rows, ...ops.special_awards].map((row) => row.delivery).filter(Boolean);
    const done = prizes.filter((d) => d.coins_state !== 'waiting' && ['', 'sent'].includes(d.hand_state)).length;
    const ready = prizes.filter((d) => d.hand_state === 'ready').length;
    const withPrize = config.placements.filter((tier) => tier.fiat || tier.coins).length;
    const missing = ops.special_awards.filter((award) => award.awaiting_recipient).length;

    $('results-stats').innerHTML = [
      ['Prize money', amount({ fiat: pool.fiat_pool, coins: pool.fiat_pool ? 0 : pool.coin_pool }, config.currency) || 'None', withPrize ? `${pool.fiat_pool && pool.coin_pool ? `and ${pool.coin_pool.toLocaleString()} coins, ` : ''}for ${withPrize} ${withPrize === 1 ? 'place' : 'places'}` : 'set it in Prizes'],
      ['Prizes given', prizes.length ? `${done} of ${prizes.length}` : 0, state.completed ? 'coins, money and items' : 'after the event ends', prizes.length && done === prizes.length ? 'is-good' : ''],
      ['Ready for you to send', ready, ready ? 'winners gave their details' : 'nothing is waiting', ready ? 'is-warn' : ''],
      ['Awards without a winner', missing, `${ops.special_awards.length} ${ops.special_awards.length === 1 ? 'award' : 'awards'} in total`, missing && state.completed ? 'is-warn' : ''],
    ].map(([label, value, hint, tone = '']) => `<div class="tc-stat ${tone}"><span>${label}</span><strong>${esc(value)}</strong><small>${hint}</small></div>`).join('');
    renderFund(prizes);

    const publish = $('results-publish');
    publish.hidden = !state.results_available || !rows.length || !may.can_publish_placements;
    publish.textContent = state.placements_published ? 'Publish again' : 'Publish results';
    publish.classList.toggle('tc-btn-primary', state.completed && !state.placements_published);
    $('results-state').textContent = state.placements_published ? 'Published. Everyone can see them.' : state.completed ? 'Not published yet.' : 'The event is not over. Places can change.';

    const third = state.placement_resolution;
    $('results-notice').hidden = !third.message;
    $('results-notice').innerHTML = !third.message ? '' : `<i data-lucide="medal" aria-hidden="true"></i><p><strong>Third place is not decided</strong>${third.third_place_match_exists ? 'The third-place match has no result yet.' : 'The two sides that lost in the semi-finals did not play each other. Their prize waits until this is decided.'}</p>${third.third_place_match_exists ? '<button type="button" class="tc-btn is-sm" data-click="TOC.navigate" data-click-args=\'["matches"]\'>Open matches</button>' : third.can_create_third_place_match && may.can_publish_placements ? button('Make a third-place match', 'makeThirdPlace', []) : ''}`;

    $('results-places').innerHTML = rows.map((row, i) => {
      const name = row.placement_unresolved ? 'Not decided' : row.team_name || row.result_label;
      const choose = may.can_publish_placements && (row.placement_unresolved || ([3, 4].includes(row.rank) && row.source !== 'table'));
      return `<div class="tc-row"><span class="tc-rank ${row.rank === 1 ? 'is-first' : ''}">${row.rank}</span>${TOC.face(name, row.image_url)}
        <span class="tc-row__main is-text"><strong>${esc(name)}</strong><small>${esc([row.title, prizeOf(row)].filter(Boolean).join(', '))}</small>${progress(row.delivery)}${row.certificate ? badge('Certificate') : ''}</span>
        <span class="tc-row__actions">${handOver(row.delivery, 'places', i)}${choose ? button(row.placement_unresolved ? 'Choose' : 'Change', 'choosePlace', [row.rank]) : ''}</span></div>`;
    }).join('') || TOC.empty('flag', 'No results yet', 'The first places appear here when the last round is played.');

    $('results-awards').innerHTML = ops.special_awards.map((award, i) => `<div class="tc-row"><span class="tc-row__icon"><i data-lucide="${esc(award.icon)}" aria-hidden="true"></i></span>
      <span class="tc-row__main is-text"><strong>${esc(award.title)}</strong><small>${esc(award.awaiting_recipient ? (award.suggested ? `${award.suggested.name} leads with ${award.suggested.why}` : 'No winner yet') : award.recipient_name)}${prizeOf({ prize: award }) || award.reward_text ? `<br>${esc([prizeOf({ prize: award }), award.reward_text].filter(Boolean).join(' and '))}` : ''}</small>${progress(award.delivery)}${award.suggested && may.can_edit_prizes ? `<br>${button(`Give it to ${esc(award.suggested.name)}`, 'takeSuggestion', [i], 'tc-btn-primary')}` : ''}</span>
      <span class="tc-row__actions">${handOver(award.delivery, 'awards', i)}${!may.can_edit_prizes ? '' : award.delivery?.coins_state === 'sent' || award.delivery?.hand_state === 'sent' ? '' : button(award.awaiting_recipient ? 'Choose' : 'Change', 'chooseAward', [i])}</span></div>`).join('') || TOC.empty('award', 'No special awards', 'Add awards such as MVP or top scorer in Prizes.');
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

  const takeSuggestion = (i) => setWinner(i, data.operations.special_awards[i].suggested);

  /* ── Prize coins ──────────────────────────────────────────── */

  function openFund() {
    const { fund, status: state } = data.operations;
    const planned = data.config.placements.concat(data.config.special_awards).reduce((total, row) => total + row.coins, 0);
    const missing = Math.max(0, (state.completed ? fund.need : planned) - fund.left);
    const source = (value, title, hint, checked) => `<label class="toc-stage-choice"><input type="radio" name="source" value="${value}" ${checked ? 'checked' : ''}><span><strong>${title}</strong><small>${hint}</small></span></label>`;
    TOC.drawer.open('Add prize coins', `<form id="results-fund-form" class="tc-form" data-submit-action="TOC.results.addCoins">
      <p class="tc-hint">The coins stay in this event until you send the prizes. What is left over goes back to where it came from.</p>
      <div class="tc-field"><label for="results-fund-amount">How many coins?</label><input id="results-fund-amount" name="amount" class="tc-input" type="number" min="1" max="10000000" step="1" inputmode="numeric" value="${missing || ''}" required>${missing ? `<p class="tc-hint">${missing.toLocaleString()} are still needed for the prizes.</p>` : ''}</div>
      <fieldset class="tc-field"><legend>From where?</legend>${fund.can_use_platform ? source('platform', 'OwnLobby main coins', 'Only super admins can use these', true) : ''}${source('wallet', 'My wallet', `You have ${fund.my_coins.toLocaleString()} coins`, !fund.can_use_platform)}</fieldset>
    </form>`, '<button type="submit" form="results-fund-form" class="tc-btn tc-btn-primary">Add coins</button>');
  }
  async function addCoins() {
    const { amount: count, source } = document.getElementById('results-fund-form').elements;
    if (await run(api.post('prizes/fund/', { amount: count.value, from_platform: source.value === 'platform' }), `${Number(count.value).toLocaleString()} coins added.`)) TOC.drawer.close();
  }
  async function takeBack() {
    if (await TOC.ask({ title: 'Take back the coins that are left?', message: 'They go back to the wallets they came from. Coins for open prizes stay here.', confirmText: 'Take back', danger: false })) await run(api.post('prizes/fund/return/', {}), 'The coins went back.');
  }
  async function sendCoins() {
    const list = [...data.operations.placements, ...data.operations.special_awards].filter((row) => row.delivery?.coins_state === 'waiting');
    const lines = list.map(({ delivery: d, team_name: name, recipient_name: winner }) => `${name || winner}: ${d.coins.toLocaleString()} coins${d.to ? ` to @${d.to}` : ''}`).join('. ');
    if (await TOC.ask({ title: 'Send the coin prizes?', message: `${lines}. This cannot be undone.`, confirmText: 'Send coins', danger: false })) await run(api.post('prizes/send/', {}), 'Coins sent. The winners were told.');
  }

  /* ── Money and items ──────────────────────────────────────── */

  const prizeRow = (list, i) => data.operations[list === 'awards' ? 'special_awards' : 'placements'][i];

  function openPrize(list, i) {
    const row = prizeRow(list, i);
    const d = row.delivery;
    const { payout = {}, courier = {} } = d.claim?.claim_details || {};
    const name = row.team_name || row.recipient_name;
    const facts = [
      ['What to send', [d.fiat ? `${data.config.currency} ${d.fiat.toLocaleString()}` : '', d.item].filter(Boolean).join(' and ')],
      ['For', [row.title, d.to && `@${d.to}`].filter(Boolean).join(', ')],
      ['Send it with', payout.method_label],
      ['Number or account', payout.payout_number],
      ['Account name', payout.account_name],
      ['Note from the winner', payout.note],
      ['Address', [courier.full_name, courier.phone, courier.address, courier.district, courier.notes].filter(Boolean).join(', ')],
      ['Sent on', d.claim?.paid_at && TOC.when(d.claim.paid_at)],
      ['Payment reference', d.reference],
      ['Winner confirmed', d.received_at && TOC.when(d.received_at)],
      ['You asked for', d.reason],
    ].filter(([, value]) => value);
    const waiting = { waiting: 'The winner was asked where to send it and has not answered yet. If you already gave it to them, mark it as sent.', asked_again: 'Waiting for the winner to correct their details.' }[d.hand_state];
    const act1 = (text, action, tone) => `<button type="button" class="tc-btn ${tone}" data-click="TOC.results.${action}" data-click-args='["${list}",${i}]'>${text}</button>`;
    TOC.drawer.open(name, `<p>${progress(d)}</p>${TOC.facts(facts)}${waiting ? `<p class="tc-hint">${waiting}</p>` : ''}`, d.hand_state === 'sent' ? '' : (d.hand_state === 'ready' ? act1('Details are wrong', 'askAgain', '') : '') + act1('I sent it', 'markSent', 'tc-btn-primary'));
  }
  async function markSent(list, i) {
    const row = prizeRow(list, i);
    const reference = await TOC.ask({ title: 'Did you send this prize?', message: `OwnLobby does not send money or items for you. ${row.team_name || row.recipient_name} is told that it is on the way.`, confirmText: 'Yes, I sent it', danger: false, input: { label: 'Payment ID or tracking number', hint: 'Optional. The winner sees it.', required: false } });
    if (reference !== null && await run(api.post(`prizes/${row.delivery.id}/`, { action: 'sent', reference }), 'Marked as sent.')) TOC.drawer.close();
  }
  async function askAgain(list, i) {
    const row = prizeRow(list, i);
    const reason = await TOC.ask({ title: 'Ask for new details?', message: `${row.team_name || row.recipient_name} gets a message and fills in the form again.`, confirmText: 'Ask again', danger: false, input: { label: 'What is wrong?', hint: 'For example: this bKash number does not work', multiline: true } });
    if (reason !== null && await run(api.post(`prizes/${row.delivery.id}/`, { action: 'ask_again', reason }), 'The winner was asked again.')) TOC.drawer.close();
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

  TOC.results = { refresh, publish, makeThirdPlace, choosePlace, chooseAward, clearAward, choose, takeSuggestion, openFund, addCoins, takeBack, sendCoins, openPrize, markSent, askAgain };
  TOC.screen('results-achievements', refresh, 60000);
})();
