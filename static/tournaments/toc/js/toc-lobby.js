/**
 * TOC Lobbies: share room codes for upcoming matches, and the rules every match room follows.
 * Data: GET /api/toc/<slug>/lobby/, POST lobby/config/. Codes are saved by the match room itself.
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc, act } = TOC;
  const $ = (id) => document.getElementById(id);
  if (!$('view-lobby')) return;
  let data = null;
  let filter = 'all';

  const room = (id) => `/tournaments/${TOC.slug}/matches/${id}/room/`;

  function render() {
    const missing = data.matches.filter((match) => !match.values.lobby_code);
    const counts = { all: data.matches.length, missing: missing.length };
    $('lobby-filter').querySelectorAll('button').forEach((item) => { item.querySelector('small').textContent = counts[item.dataset.filter] || ''; });
    const query = $('lobby-find').value.trim().toLowerCase();
    $('lobby-matches').innerHTML = (filter === 'missing' ? missing : data.matches).filter((match) => `${match.p1} ${match.p2}`.toLowerCase().includes(query)).map((match) => {
      const code = match.values.lobby_code;
      return `<div class="tc-row is-wide"><span class="tc-row__icon ${code ? 'is-good' : ''}"><i data-lucide="${code ? 'key-round' : 'clock'}" aria-hidden="true"></i></span>
        <span class="tc-row__main"><strong>${esc(TOC.versus(match.p1, match.p2))}</strong><small>${match.state === 'live' ? 'Live now' : match.time ? TOC.when(match.time) : 'No time yet'}</small></span>
        <span class="tc-row__badges">${code ? `<button type="button" class="tc-badge is-good" title="Copy the code" data-click="TOC.lobby.copy" data-click-args='["${esc(code)}"]'><i data-lucide="copy" aria-hidden="true"></i>${esc(code)}</button>` : '<span class="tc-badge">No code yet</span>'}</span>
        <span class="tc-row__actions">${match.state === 'live' ? '' : `<button type="button" class="tc-btn is-sm" data-cap-require="manage_brackets" data-click="TOC.lobby.share" data-click-args="[${match.id}]">${code ? 'Change' : 'Share code'}</button>`}
          <a class="tc-icon-btn" href="${room(match.id)}?admin=1" target="_blank" rel="noopener" title="Open match room" aria-label="Open match room for ${esc(TOC.versus(match.p1, match.p2))}"><i data-lucide="external-link" aria-hidden="true"></i></a></span></div>`;
    }).join('') || (query ? TOC.empty('search', 'No match found') : filter === 'missing' ? TOC.empty('circle-check', 'Every match has a code') : TOC.empty('key-round', 'No upcoming matches', 'Matches show up here until they are finished.'));

    const form = $('lobby-rules');
    if (!form.hasAttribute('data-editing')) {
      Object.entries(data.config).forEach(([key, value]) => { const field = form.elements[key]; if (field) field[field.type === 'checkbox' ? 'checked' : 'value'] = value; });
      form.querySelectorAll('[data-only]').forEach((part) => { part.hidden = !data.capabilities[part.dataset.only]; });
    }
    TOC.icons();
  }
  async function refresh() {
    try {
      data = await api.get('lobby/');
      render();
    } catch (e) {
      if (!data) TOC.failed($('lobby-matches'), e);
    }
  }

  function share(id) {
    const match = data.matches.find((item) => item.id === id);
    TOC.drawer.open('Share the room code', `<form id="lobby-form" class="tc-form" data-submit-action="TOC.lobby.saveCode" data-submit-args="[${id}]">
      <p class="tc-hint">${esc(match.p1)} and ${esc(match.p2)} see this in their match room straight away.</p>
      ${data.fields.map((field) => `<div class="tc-field"><label for="lobby-${esc(field.key)}">${esc(field.label)}${field.required ? '' : ' (optional)'}</label><input id="lobby-${esc(field.key)}" name="${esc(field.key)}" class="tc-input" maxlength="500" autocomplete="off" ${field.required ? 'required' : ''} value="${esc(match.values[field.key] || '')}"></div>`).join('')}</form>`,
    '<div class="tc-row__actions"><button type="submit" form="lobby-form" class="tc-btn tc-btn-primary">Share with players</button></div>');
  }
  async function saveCode(id) {
    const body = { action: 'save_credentials', ...Object.fromEntries(new FormData($('lobby-form'))) };
    if (!(await act(TOC.fetch(`${room(id)}workflow/?admin=1`, { method: 'POST', body }), 'Players can see the code now.'))) return;
    TOC.drawer.close();
    await refresh();
  }
  const copy = (code) => navigator.clipboard.writeText(code).then(() => TOC.toast('Code copied.', 'success'), () => TOC.toast('Your browser did not allow copying.', 'warning'));

  async function saveRules() {
    const body = {};
    [...$('lobby-rules').elements].filter((field) => field.name).forEach((field) => { body[field.name] = field.type === 'checkbox' ? field.checked : field.value; });
    if (!(await act(api.post('lobby/config/', body), 'Match room rules saved.'))) return;
    Object.assign(data.config, body);
    TOC.lock($('lobby-rules'));
  }

  $('lobby-find').addEventListener('input', () => data && render());
  $('lobby-filter').addEventListener('click', (event) => {
    const item = event.target.closest('[data-filter]');
    if (!item || !data) return;
    filter = item.dataset.filter;
    $('lobby-filter').querySelectorAll('button').forEach((other) => other.setAttribute('aria-pressed', other === item));
    render();
  });

  TOC.lobby = { refresh, share, saveCode, saveRules, copy };
  TOC.screen('lobby', refresh);
})();
