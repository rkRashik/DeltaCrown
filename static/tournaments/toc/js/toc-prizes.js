/**
 * TOC Prizes: the prize money, how the places share it, and special awards.
 * Data: prizes/ and prizes/save/. Who won what is in toc-results.js.
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc, act } = TOC;
  const $ = (id) => document.getElementById(id);
  const form = $('prizes-form');
  if (!form) return;

  let config = null;
  let saved = '';

  const TITLES = ['Champion', 'Runner-up', 'Third place', 'Fourth place'];
  const ICONS = [['medal', 'Medal'], ['trophy', 'Trophy'], ['crown', 'Crown'], ['star', 'Star'], ['shield', 'Shield'], ['crosshair', 'Target'], ['zap', 'Lightning'], ['heart', 'Heart']];
  const TYPES = [['cash', 'Money or coins'], ['hardware', 'An item you send'], ['digital', 'A code or digital item']];
  const IDEAS = {
    SPORTS: [['Golden boot', 'Most goals', 'crosshair'], ['Golden glove', 'Most matches without a goal against', 'shield'], ['Goal of the event', 'The best goal, chosen by the organizer', 'star']],
    FPS: [['MVP', 'Best player of the event', 'medal'], ['Clutch award', 'Most rounds won alone against more players', 'zap'], ['Sharpshooter', 'Highest headshot rate', 'crosshair']],
    MOBA: [['Finals MVP', 'Best player of the final', 'medal'], ['Best support', 'Most assists', 'shield']],
    BR: [['Most eliminations', 'Highest total in all lobbies', 'crosshair'], ['Last one standing', 'Longest average survival', 'shield']],
  };
  const ideas = [...(IDEAS[String(TOC.config.gameCategory || '').toUpperCase()] || [['MVP', 'Best player of the event', 'medal']]), ['Fan favourite', 'Chosen by the viewers', 'heart'], ['Fair play', 'Best behaviour in and around matches', 'star']];

  const number = (value) => Math.max(0, Math.round(Number(value) || 0));
  const ordinal = (n) => `${n}${n % 100 > 10 && n % 100 < 14 ? 'th' : { 1: 'st', 2: 'nd', 3: 'rd' }[n % 10] || 'th'}`;
  const sum = (key) => config.placements.reduce((total, tier) => total + number(tier[key]), 0);
  const options = (list, value) => list.map(([key, label]) => `<option value="${key}" ${key === value ? 'selected' : ''}>${label}</option>`).join('');
  /** "BDT 5,000 and 200 coins", shared with Results and awards. */
  const amount = (prize, currency) => [number(prize?.fiat) ? `${currency} ${number(prize.fiat).toLocaleString()}` : '', number(prize?.coins) ? `${number(prize.coins).toLocaleString()} coins` : ''].filter(Boolean).join(' and ');

  /* ── Drawing ──────────────────────────────────────────────── */

  function render() {
    const { currency } = config;
    const list = ['BDT', 'INR', 'PKR', 'NPR', 'LKR', 'USD', 'EUR', 'GBP'];
    form.elements.currency.innerHTML = options([...new Set([...list, currency])].map((code) => [esc(code), esc(code)]), currency);
    form.elements.fiat_pool.value = config.fiat_pool;
    form.elements.coin_pool.value = config.coin_pool;
    form.elements.certificates_enabled.checked = config.certificates_enabled;
    $('prizes-ideas').innerHTML = ideas.map(([title], i) => `<button type="button" class="tc-btn is-sm is-quiet" data-click="TOC.prizes.addAward" data-click-args="[${i}]"><i data-lucide="plus" aria-hidden="true"></i>${title}</button>`).join('');
    renderTiers();
    renderAwards();
    changed();
  }

  function renderTiers() {
    const cell = (i, key, label, value, max) => `<label><span>${label}</span><input class="tc-input" type="number" min="0" max="${max}" step="1" inputmode="numeric" data-tier="${i}" data-key="${key}" value="${number(value)}"></label>`;
    $('prizes-tiers').innerHTML = config.placements.map((tier, i) => `<div class="tc-tier"><span class="tc-rank ${i ? '' : 'is-first'}">${tier.rank}</span>
      <input class="tc-input" maxlength="80" aria-label="Name of ${ordinal(tier.rank)} place" data-tier="${i}" data-key="title" value="${esc(tier.title)}">
      ${cell(i, 'percent', 'Share, %', tier.percent, 100)}${cell(i, 'fiat', esc(config.currency), tier.fiat, 99999999)}${cell(i, 'coins', 'Coins', tier.coins, 99999999)}</div>`).join('');
    $('prizes-less').hidden = config.placements.length < 2;
  }

  function renderAwards() {
    $('prizes-awards').innerHTML = config.special_awards.map((award, i) => `<details class="tc-fold" ${award.open ? 'open' : ''}><summary><i data-lucide="${esc(award.icon)}" aria-hidden="true"></i><span><strong>${esc(award.title || 'New award')}</strong><small>${esc(award.recipient_name ? `Won by ${award.recipient_name}` : reward(award) || 'No reward yet')}</small></span></summary>
      <div class="tc-form" data-award="${i}">
        <div class="tc-form-row"><div class="tc-field"><label for="award-title-${i}">Name</label><input id="award-title-${i}" class="tc-input" maxlength="120" data-key="title" value="${esc(award.title)}" required></div><div class="tc-field"><label for="award-icon-${i}">Picture</label><select id="award-icon-${i}" class="tc-input" data-key="icon">${options(ICONS.some(([key]) => key === award.icon) ? ICONS : [...ICONS, [esc(award.icon), 'Current picture']], award.icon)}</select></div></div>
        <div class="tc-field"><label for="award-text-${i}">What is it for?</label><input id="award-text-${i}" class="tc-input" maxlength="240" data-key="description" value="${esc(award.description)}"></div>
        <div class="tc-form-row"><div class="tc-field"><label for="award-type-${i}">Reward</label><select id="award-type-${i}" class="tc-input" data-key="type">${options(TYPES, award.type)}</select></div>
        ${award.type === 'cash' ? '' : `<div class="tc-field"><label for="award-item-${i}">What do they get?</label><input id="award-item-${i}" class="tc-input" maxlength="240" data-key="reward_text" value="${esc(award.reward_text)}" placeholder="For example: gaming headset"></div>`}</div>
        <div class="tc-form-row is-two"><div class="tc-field"><label for="award-fiat-${i}">${esc(config.currency)}</label><input id="award-fiat-${i}" class="tc-input" type="number" min="0" max="99999999" step="1" inputmode="numeric" data-key="fiat" value="${number(award.fiat)}"></div><div class="tc-field"><label for="award-coins-${i}">Coins</label><input id="award-coins-${i}" class="tc-input" type="number" min="0" max="99999999" step="1" inputmode="numeric" data-key="coins" value="${number(award.coins)}"></div></div>
        <div><button type="button" class="tc-link is-danger" data-click="TOC.prizes.removeAward" data-click-args="[${i}]">Remove this award</button></div>
      </div></details>`).join('');
    TOC.icons();
  }

  const reward = (award) => [amount(award, config.currency), award.type === 'cash' ? '' : award.reward_text].filter(Boolean).join(' and ');

  const payload = () => ({ ...config, special_awards: config.special_awards.map(({ open, ...award }) => award) });

  /** Totals, the preview and the save line follow every change. */
  function changed() {
    const { currency, fiat_pool: money, coin_pool: coins } = config;
    const share = sum('percent');
    const over = [sum('fiat') > money ? `${currency} ${(sum('fiat') - money).toLocaleString()}` : '', sum('coins') > coins ? `${(sum('coins') - coins).toLocaleString()} coins` : ''].filter(Boolean).join(' and ');
    $('prizes-total').textContent = over ? `The places add up to ${over} more than the prize money.` : `${share}% is shared${share < 100 && (money || coins) ? `, ${100 - share}% is left` : ''}.`;
    $('prizes-total').classList.toggle('is-warn', !!over);
    const places = config.placements.map((tier) => ({ ...tier, text: amount(tier, currency) }));
    const awards = config.special_awards.filter((award) => award.title);
    $('prizes-preview').innerHTML = places.some((tier) => tier.text) || awards.length
      ? `<p class="tc-prize-sum">${esc(amount({ fiat: Math.max(money, sum('fiat')), coins: Math.max(coins, sum('coins')) }, currency) || 'Special awards')}</p><div class="tc-rows tc-panel__list">${places.filter((tier) => tier.text).map((tier) => `<div class="tc-row"><span class="tc-rank ${tier.rank === 1 ? 'is-first' : ''}">${tier.rank}</span><span class="tc-row__main is-text"><strong>${esc(tier.title)}</strong><small>${esc(tier.text)}</small></span></div>`).join('')}${awards.map((award) => `<div class="tc-row"><span class="tc-row__icon"><i data-lucide="${esc(award.icon)}" aria-hidden="true"></i></span><span class="tc-row__main is-text"><strong>${esc(award.title)}</strong><small>${esc(reward(award) || award.description)}</small></span></div>`).join('')}</div>`
      : TOC.empty('gift', 'No prizes yet', 'The event page does not show a prize until you add one.');
    $('prizes-state').textContent = JSON.stringify(payload()) !== saved ? 'Not saved yet' : config.updated_at ? `Saved ${TOC.ago(config.updated_at)}` : '';
    TOC.icons();
  }

  /* ── Editing ──────────────────────────────────────────────── */

  /** Amounts from the shares. When everything is shared, the winner gets what rounding leaves over. */
  function share() {
    [['fiat', number(config.fiat_pool)], ['coins', number(config.coin_pool)]].forEach(([key, pool]) => {
      config.placements.forEach((tier) => { tier[key] = Math.floor(pool * number(tier.percent) / 100); });
      if (sum('percent') === 100) config.placements[0][key] += pool - sum(key);
    });
    renderTiers();
  }

  form.addEventListener('change', ({ target }) => {
    const { tier, key } = target.dataset;
    const award = target.closest('[data-award]');
    if (target.id === 'prizes-split') {
      if (!target.value) return;
      config.placements = target.value.split(',').map((percent, i) => ({ rank: i + 1, title: config.placements[i]?.title || TITLES[i] || `${ordinal(i + 1)} place`, percent: Number(percent) }));
      target.value = '';
      share();
    } else if (tier) {
      const row = config.placements[tier];
      row[key] = key === 'title' ? target.value.trim() || row.title : Math.min(number(target.value), Number(target.max));
      const pool = key === 'fiat' ? config.fiat_pool : config.coin_pool;
      if (key === 'percent') share();
      else if (key !== 'title' && pool) { row.percent = Math.min(100, Math.round(row[key] / pool * 100)); renderTiers(); }
      form.querySelector(`[data-tier="${tier}"][data-key="${key}"]`)?.focus();
    } else if (award) {
      const item = config.special_awards[award.dataset.award];
      item[key] = target.type === 'number' ? number(target.value) : target.value.trim();
      item.open = true;
      const { id } = target;
      renderAwards();
      $(id)?.focus();
    } else if (target.name) {
      config[target.name] = target.type === 'checkbox' ? target.checked : target.type === 'number' ? number(target.value) : target.value;
      if (target.type === 'number') share();
      if (target.name === 'currency') { renderTiers(); renderAwards(); }
    }
    changed();
  });

  form.addEventListener('toc:cancel', () => use(JSON.parse(saved)));

  function addPlace() {
    const rank = config.placements.length + 1;
    config.placements.push({ rank, title: TITLES[rank - 1] || `${ordinal(rank)} place`, percent: 0, fiat: 0, coins: 0 });
    renderTiers();
    changed();
  }
  function removePlace() { config.placements.pop(); share(); changed(); }

  function addAward(idea) {
    const [title, description, icon] = ideas[idea] || ['', '', 'medal'];
    config.special_awards.forEach((award) => { award.open = false; });
    config.special_awards.push({ id: `award-${Date.now()}`, title, description, icon, type: 'cash', fiat: 0, coins: 0, reward_text: '', open: true });
    renderAwards();
    changed();
    $(`award-${title ? 'fiat' : 'title'}-${config.special_awards.length - 1}`).focus();
  }
  function removeAward(i) { config.special_awards.splice(i, 1); renderAwards(); changed(); }

  async function save() {
    const result = await act(api.post('prizes/save/', payload()), 'Prizes saved. The event page shows them now.');
    if (!result) return;
    use(result.config);
    TOC.lock(form);
  }

  function use(next) {
    config = next;
    saved = JSON.stringify(payload());
    render();
  }

  async function refresh() {
    if (config && JSON.stringify(payload()) !== saved) return;
    try {
      use((await api.get('prizes/')).config);
      TOC.lock(form, !config.fiat_pool && !config.coin_pool && !config.special_awards.length);
    } catch (e) {
      if (!config) TOC.failed($('prizes-preview'), e);
    }
  }

  TOC.prizes = { refresh, save, addPlace, removePlace, addAward, removeAward, amount, ordinal };
  TOC.screen('prizes', refresh, 0);
})();
