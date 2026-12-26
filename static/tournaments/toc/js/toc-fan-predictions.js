/**
 * TOC Fan votes: questions on the event page, and the vote on every match page.
 * Data: the event page's widget settings (poll) and match-center/config/.
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc, act } = TOC;
  const $ = (id) => document.getElementById(id);
  const form = $('votes-form');
  if (!form) return;

  const MAX = { questions: 8, options: 6 };
  const STANDARD = 'Who takes the series?';  // the server's default; the match page words it to fit
  const widgets = window.TOC_INITIAL_DETAIL_WIDGETS || {};
  const IDEAS = {
    SPORTS: [[`Will the final go to ${TOC.config.gameSlug === 'rocketleague' ? 'overtime' : 'penalties'}?`, ['Yes', 'No']], ['How many goals in the final?', ['0 to 2', '3 or 4', '5 or more']]],
    FPS: [['Will the final go to overtime?', ['Yes', 'No']], ['How close will the final be?', ['One side wins every map', 'It goes to the last map', 'Something in between']]],
    MOBA: [['How long will the last game take?', ['Under 30 minutes', '30 to 40 minutes', 'More than 40 minutes']], ['How close will the final be?', ['One side wins every game', 'It goes to the last game']]],
    BR: [['How many eliminations does the next winner get?', ['0 to 5', '6 to 10', '11 or more']], ['Who wins the last lobby?', ['The leader of the table', 'Someone else']]],
  };
  const ideas = [['Who wins the event?', null], ...(IDEAS[String(TOC.config.gameCategory || '').toUpperCase()] || [])];

  let questions = [];
  let saved = '';
  let match = null;
  let names = null;
  let count = 0;

  const id = (kind) => `${kind}-${Date.now()}-${++count}`;
  const option = (name = '') => ({ id: id('o'), name });
  const isBlank = (question) => question.options.every(({ name }) => !name || /^option [a-f]$/i.test(name));
  const poll = () => ({
    enabled: $('votes-on').checked,
    active: $('votes-on').checked,
    questions: questions.map((question) => ({ id: question.id, question: question.question, options: question.options.map(({ id: key, name }) => ({ id: key, name })) })),
  });

  /* ── Event page questions ─────────────────────────────────── */

  function use(source = {}) {
    questions = (source.questions || []).filter((question) => !isBlank(question));  // the placeholder question of a new event is not a question
    $('votes-on').checked = !!(source.enabled && source.active);
    saved = JSON.stringify(poll());
    render();
  }

  function render() {
    $('votes-ideas').innerHTML = [...ideas.map(([text], i) => [text, i]), ['Your own question', -1]].map(([text, i]) => `<button type="button" class="tc-btn is-sm" data-click="TOC.votes.add" data-click-args="[${i}]" ${questions.length >= MAX.questions ? 'disabled' : ''}><i data-lucide="plus" aria-hidden="true"></i>${text}</button>`).join('');
    $('votes-questions').innerHTML = questions.map((question, i) => {
      const votes = question.total_votes || 0;
      return `<section class="tc-card tc-form" data-question="${i}">
        <div class="tc-field"><label for="vote-q-${i}">Question ${questions.length > 1 ? i + 1 : ''}</label><input id="vote-q-${i}" class="tc-input" maxlength="180" value="${esc(question.question)}" required></div>
        <fieldset class="tc-field"><legend>Answers</legend>${question.options.map((item, at) => `<div class="tc-answer"><input class="tc-input" maxlength="80" aria-label="Answer ${at + 1}" data-option="${at}" value="${esc(item.name)}" required>${votes ? `<span>${item.percent || 0}%</span>` : ''}<button type="button" class="tc-icon-btn" aria-label="Remove answer ${at + 1}" data-click="TOC.votes.removeOption" data-click-args="[${i},${at}]" ${question.options.length < 3 ? 'disabled' : ''}><i data-lucide="x" aria-hidden="true"></i></button></div>`).join('')}</fieldset>
        <div class="tc-form-head">${votes ? `<p class="tc-hint">${votes} ${votes === 1 ? 'vote' : 'votes'} so far</p>` : '<span></span>'}<div class="tc-row__actions"><button type="button" class="tc-link is-danger" data-click="TOC.votes.remove" data-click-args="[${i}]">Remove question</button><button type="button" class="tc-btn is-sm" data-click="TOC.votes.addOption" data-click-args="[${i}]" ${question.options.length >= MAX.options ? 'disabled' : ''}><i data-lucide="plus" aria-hidden="true"></i>Add an answer</button></div></div></section>`;
    }).join('') || `<section class="tc-card">${TOC.empty('message-circle-question', 'No questions yet', 'Pick one above. Fans see it on the event page after you save.')}</section>`;
    changed();
    TOC.icons();
  }
  const changed = () => { $('votes-state').textContent = JSON.stringify(poll()) !== saved ? 'Not saved yet' : ''; };

  async function add(i) {
    const [text, answers] = ideas[i] || ['', ['', '']];
    if (!answers) names ||= await act(api.get('prizes/recipients/?q=').then(({ results }) => results.map(({ name }) => name)));
    const list = answers || (names || []).slice(0, names?.length > MAX.options ? MAX.options - 1 : MAX.options).concat(names?.length > MAX.options ? 'Someone else' : []);
    questions.push({ id: id('q'), question: text, options: (list.length > 1 ? list : ['', '']).map(option) });
    if (questions.length === 1) $('votes-on').checked = true;
    render();
    $(`vote-q-${questions.length - 1}`).focus();
  }
  async function remove(i) {
    const { total_votes: votes } = questions[i];
    if (votes && !(await TOC.ask({ title: 'Remove this question?', message: `${votes} ${votes === 1 ? 'person has' : 'people have'} voted. Fans no longer see it after you save.`, confirmText: 'Remove' }))) return;
    questions.splice(i, 1);
    render();
  }
  function addOption(i) {
    questions[i].options.push(option());
    render();
    document.querySelector(`[data-question="${i}"] [data-option="${questions[i].options.length - 1}"]`).focus();
  }
  function removeOption(i, at) { questions[i].options.splice(at, 1); render(); }

  form.addEventListener('input', ({ target }) => {
    const card = target.closest('[data-question]');
    if (card) {
      const question = questions[card.dataset.question];
      if (target.dataset.option) question.options[target.dataset.option].name = target.value;
      else question.question = target.value;
    }
    changed();
  });

  async function save() {
    const result = await act(TOC.fetch(TOC.config.detailWidgetsSaveUrl, { method: 'POST', body: { detail_widgets: { ...widgets, poll: { ...widgets.poll, ...poll() } } } }), questions.length && $('votes-on').checked ? 'Saved. Fans can vote on the event page.' : 'Saved.');
    if (!result) return;
    Object.assign(widgets, result.detail_widgets);
    use(widgets.poll);
    TOC.lock(form);
  }
  form.addEventListener('toc:cancel', () => use(widgets.poll));

  /* ── The vote on match pages ──────────────────────────────── */

  const special = () => Object.entries(match.config.match_overrides).filter(([, item]) => item.poll_question);
  const nameOf = (key) => { const row = match.matches.find((item) => String(item.id) === key); return row ? `${row.participant1_name} vs ${row.participant2_name}` : `Match ${key}`; };

  function renderMatch() {
    const { config, matches } = match;
    const box = $('votes-match').elements;
    box.on.checked = config.enabled && config.show_fan_pulse;
    box.question.value = config.poll_question === STANDARD ? '' : config.poll_question;
    box.special.value = '';
    box.match.innerHTML = `<option value="">Choose a match</option>${matches.filter((row) => !row.is_completed).map((row) => `<option value="${row.id}">${esc(nameOf(String(row.id)))}</option>`).join('')}`;
    $('votes-special').innerHTML = special().map(([key, item]) => `<div class="tc-row"><span class="tc-row__main is-text"><strong>${esc(item.poll_question)}</strong><small>${esc(nameOf(key))}</small></span><button type="button" class="tc-icon-btn" aria-label="Remove this question" data-click="TOC.votes.removeSpecial" data-click-args="[${key}]"><i data-lucide="x" aria-hidden="true"></i></button></div>`).join('');
    TOC.icons();
  }
  /** Every other saved setting of the match pages goes back unchanged. */
  async function sendMatch(overrides, done) {
    const box = $('votes-match').elements;
    const result = await act(api.post('match-center/config/', {
      ...match.config, enabled: true, show_fan_pulse: box.on.checked, poll_question: box.question.value.trim() || STANDARD, poll_option_a: 'Team A', poll_option_b: 'Team B', match_overrides: overrides,
    }), done);
    if (!result) return;
    match = result;
    renderMatch();
    TOC.lock($('votes-match'));
  }
  function saveMatch() {
    const box = $('votes-match').elements;
    const key = box.match.value;
    const text = box.special.value.trim();
    if (!key !== !text) return TOC.toast(key ? 'Write the question for this match.' : 'Choose the match for this question.', 'warning');
    const overrides = match.config.match_overrides;
    return sendMatch(key ? { ...overrides, [key]: { ...overrides[key], poll_question: text } } : overrides, 'Saved. Match pages use it now.');
  }
  function removeSpecial(key) {
    const { poll_question: _, ...rest } = match.config.match_overrides[key];
    return sendMatch({ ...match.config.match_overrides, [key]: rest }, 'Removed. This match asks the usual question.');
  }

  async function refresh() {
    try {
      match = await api.get('match-center/config/');
      renderMatch();
    } catch (e) {
      TOC.failed($('votes-special'), e);
    }
  }

  use(widgets.poll);
  TOC.lock(form, !questions.length);
  TOC.votes = { refresh, save, add, remove, addOption, removeOption, saveMatch, removeSpecial };
  TOC.screen('fan-predictions', refresh, 0);
})();
