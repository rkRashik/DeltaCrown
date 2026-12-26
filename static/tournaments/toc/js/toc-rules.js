/**
 * TOC Rules: the text, terms and PDFs players read, and the settings to choose inside the game.
 * Data: rules/, settings/game-config/ and settings/upload/.
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc, act } = TOC;
  const $ = (id) => document.getElementById(id);
  const form = $('rules-form');
  if (!form) return;

  let data = null;
  let game = null;
  let saved = '';
  let editor;

  /* ── Example rules, by kind of game ───────────────────────── */

  const list = (items) => `<ul>${items.map((item) => `<li>${item}</li>`).join('')}</ul>`;
  const MATCH_RULES = {
    SPORTS: ['Use the match settings shown in your match room. A match with wrong settings is played again.', 'If the connection drops before 10 minutes in the game, start again with the same score. After that, play the time that is left.', 'Take a screenshot of the final score before you leave the match.', 'A level knockout match goes to extra time and penalties when they are switched on.'],
    FPS: ['Join the lobby with the account you signed up with.', 'Each team may pause once in a map for up to 10 minutes when a player loses connection.', 'Using a bug or a map position that is not meant to be reached loses the round.', 'Take a screenshot of the final scoreboard on every map.'],
    MOBA: ['Join the lobby with the account you signed up with.', 'If a player loses connection in the first 5 minutes and before first blood, the game may be started again.', 'Each team may pause for up to 10 minutes in a game.', 'Take a screenshot of the result screen after every game.'],
    BR: ['Sit in the slot your team was given. A team in a wrong slot can be removed from the lobby.', 'The room code is only for your team. Sharing it removes the whole team.', 'Teaming up with another team removes both teams.', 'A lobby is started again only when more than a third of the teams lose connection at the same time.'],
  };
  const starter = () => [
    ['Before the match', list(['Be online 10 minutes before your match and check in.', 'If you are more than 15 minutes late, the other side wins the match.', 'Play only with the game account you signed up with.'])],
    ['During the match', list(MATCH_RULES[String(TOC.config.gameCategory || '').toUpperCase()] || MATCH_RULES.FPS)],
    ['Reporting the result', list(['Send the score and your screenshot in the match room right after the match.', 'If the two sides send different scores, the organizer decides from the screenshots.'])],
    ['Fair play', list(['Cheats, scripts and changed game files are not allowed.', 'Insults, threats and hate speech are not allowed in chat or voice.', 'Playing with someone else\'s account removes you from the event.'])],
    ['Disputes', list(['Open a dispute in the match room within 30 minutes after the match.', 'The decision of the organizer is final.'])],
  ].map(([title, body]) => `<h3>${title}</h3>${body}`).join('');

  /** Put text into the editor as if it was typed, so it counts as a change. */
  function write(html) {
    editor.setData('', html);
    $('rules-text').value = html;
    changed();
    $('rules-editor').scrollIntoView({ block: 'nearest' });
  }
  const useStarter = () => write(starter());
  const addOld = () => { write(editor.getHTML() + data.unseen_notes); $('rules-old').hidden = true; TOC.toast('Added at the end. Check it, then save.', 'success'); };

  /* ── Rules and terms ──────────────────────────────────────── */

  const values = () => ({ rules_text: $('rules-text').value, terms_and_conditions: $('rules-terms').value, require_terms_acceptance: form.elements.require_terms_acceptance.checked });
  const dirty = () => JSON.stringify(values()) !== saved;
  function changed() {
    $('rules-state').textContent = dirty() ? 'Not saved yet' : data?.rules_text ? 'Players see the saved text' : 'Players see no rules yet';
    $('rules-starter').hidden = !!$('rules-editor').textContent.trim();
  }

  function render() {
    editor.setData(data.rules_text, data.rules_html);
    $('rules-terms').value = data.terms_and_conditions;
    form.elements.require_terms_acceptance.checked = data.require_terms_acceptance;
    saved = JSON.stringify(values());
    changed();
    $('rules-old').hidden = !data.unseen_notes;
    if (data.unseen_notes) $('rules-old').innerHTML = '<i data-lucide="info" aria-hidden="true"></i><p><strong>You have older rules that players never saw</strong>They were typed in the old version of this screen, which was not connected to the event page.</p><button type="button" class="tc-btn is-sm" data-click="TOC.rules.addOld">Add them to the rules</button>';
    renderFiles();
  }

  async function save() {
    const result = await act(api.put('rules/', values()), 'Rules saved. Players see them now.');
    if (!result) return;
    data = result;
    render();
    TOC.lock(form);
  }

  /* ── PDFs ─────────────────────────────────────────────────── */

  function renderFiles() {
    $('rules-files').innerHTML = [['rules_pdf', 'Rules'], ['terms_pdf', 'Terms']].map(([key, label]) => `<div class="tc-file"><i data-lucide="file-text" aria-hidden="true"></i><span><strong>${label}</strong>${data[key] ? `<a class="tc-link" href="${esc(TOC.safeUrl(data[key]))}" target="_blank" rel="noopener">Open the PDF</a>` : '<small>No file</small>'}</span>
      <label class="tc-btn is-sm">${data[key] ? 'Replace' : 'Add'}<input type="file" class="sr-only" accept="application/pdf" data-rules-file="${key}"></label>
      ${data[key] ? `<button type="button" class="tc-icon-btn" aria-label="Remove the ${label.toLowerCase()} PDF" data-click="TOC.rules.removeFile" data-click-args='["${key}"]'><i data-lucide="trash-2" aria-hidden="true"></i></button>` : ''}</div>`).join('');
    TOC.icons();
  }
  async function addFile(input) {
    const body = new FormData();
    body.append('field', input.dataset.rulesFile);
    body.append('file', input.files[0]);
    input.parentElement.setAttribute('aria-busy', 'true');
    const result = await act(api.post('settings/upload/', body), 'File added.');
    if (result) data[result.field] = result.url;
    renderFiles();
  }
  async function removeFile(key) {
    if (!(await TOC.ask({ title: 'Remove this PDF?', message: 'The file is deleted. Players read your text instead.', confirmText: 'Remove' }))) return;
    if (await act(api.delete(`settings/upload/?field=${key}`), 'File removed.')) { data[key] = ''; renderFiles(); }
  }

  /* ── Settings inside the game ─────────────────────────────── */

  function renderMatch() {
    $('rules-match').hidden = !game.match_fields.length;
    const current = game.match_settings.values;
    $('rules-match-fields').innerHTML = game.match_fields.map((field) => (field.type === 'checkbox'
      ? `<label class="tc-option"><span><strong>${esc(field.label)}</strong></span><input type="checkbox" class="toc-switch" role="switch" name="${field.key}" ${current[field.key] ? 'checked' : ''}></label>`
      : `<div class="tc-field"><label for="match-${field.key}">${esc(field.label)}</label><input id="match-${field.key}" name="${field.key}" type="${field.type}" class="tc-input" ${field.type === 'number' ? 'min="1" max="999" inputmode="numeric"' : 'maxlength="120"'} placeholder="For example: ${esc(field.example)}" value="${esc(current[field.key] ?? '')}"></div>`)).join('');
  }
  async function saveMatch() {
    const input = $('rules-match').elements;
    const next = Object.fromEntries(game.match_fields.map(({ key, type }) => [key, type === 'checkbox' ? input[key].checked : type === 'number' && input[key].value ? Number(input[key].value) : input[key].value.trim()]));
    if (await act(api.put('settings/game-config/', { match_settings: { values: next } }), 'Saved. Match rooms show it now.')) { game.match_settings.values = next; TOC.lock($('rules-match')); }
  }

  /* ── Load ─────────────────────────────────────────────────── */

  async function refresh() {
    if (data && dirty()) return;
    try {
      [data, game] = await Promise.all([api.get('rules/'), api.get('settings/game-config/')]);
      editor ||= window.TournamentRichText.mount($('rules-text'), $('rules-editor'), $('rules-toolbar'), 'Event rules');
      render();
      renderMatch();
      TOC.lock(form, !data.rules_text && !data.terms_and_conditions);
      TOC.lock($('rules-match'), !Object.keys(game.match_settings.values).length);
    } catch (e) {
      if (!data) TOC.failed($('rules-files'), e);
    }
  }

  form.addEventListener('input', changed);
  addEventListener('beforeunload', (event) => { if (data && dirty()) event.preventDefault(); });
  $('rules-files').addEventListener('change', (event) => { if (event.target.files?.[0]) addFile(event.target); });

  TOC.rules = { refresh, save, useStarter, addOld, removeFile, saveMatch };
  TOC.screen('rules', refresh, 0);
})();
