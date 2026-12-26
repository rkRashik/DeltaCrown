/**
 * TOC Stats and Page layout: which leader boards and parts of the event and match pages people see.
 * Data: display-settings/ and match-center/config/. Every switch saves on its own.
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc, act } = TOC;
  const $ = (id) => document.getElementById(id);
  const visible = $('public-display');
  const boards = $('stats-boards');
  const football = $('stats-football');
  if (!visible && !boards) return;

  const PARTS = [
    ['bracket', 'Bracket', 'The knockout tree and its link'],
    ['standings', 'Tables', 'Group tables, the league table and the leader board'],
    ['results', 'Fixtures and results', 'The match list, scores and match pages'],
    ['stats', 'Stats and leaders', 'Top scorer and best player cards'],
  ];
  const PLAYER_STATS = [
    ['off', 'Score only', 'Players send just the score'],
    ['optional', 'They can add stats', 'Shots, possession and more, if they want'],
    ['required', 'They must add stats', 'A result without stats is not accepted'],
  ];
  const MATCH_PARTS = [
    ['show_stats', 'Match stats', 'Shots, possession and other numbers'],
    ['show_media', 'Videos and pictures', 'Highlights and other media of the match'],
  ];
  let data = null;
  let matchPage = null;

  const option = (name, title, text, on, off) => `<label class="tc-option"><span><strong>${title}</strong><small>${text}</small></span><input type="checkbox" class="toc-switch" role="switch" name="${name}" ${on ? 'checked' : ''} ${off ? 'disabled' : ''}></label>`;
  const locked = () => !TOC.can('edit_settings');

  function render() {
    const show = data.public_display;
    if (visible) visible.innerHTML = option('private', 'Private event', 'Only players and staff see fixtures, results, tables and stats', show.private, locked()) + PARTS.map(([key, title, text]) => option(key, title, text, show[key] && !show.private, show.private || locked())).join('');
    if (boards) {
      const on = data.match_stats.boards;  // null means every board
      boards.innerHTML = [['result', 'Counted from results'], ['stats', 'Counted from match stats']].map(([source, title]) => {
        const list = data.boards.filter((board) => board.source === source);
        return list.length ? `<fieldset class="tc-field"><legend>${title}</legend><div class="tc-chips">${list.map((board) => `<label><input type="checkbox" name="${esc(board.key)}" ${!on || on.includes(board.key) ? 'checked' : ''} ${locked() ? 'disabled' : ''}><span><i data-lucide="${esc(board.icon)}" aria-hidden="true"></i>${esc(board.title)}</span></label>`).join('')}</div></fieldset>` : '';
      }).join('') || TOC.empty('bar-chart-3', 'No leader boards for this game yet', 'They appear when the game has stats to count.');
      football.hidden = !data.football;
      football.innerHTML = data.football ? `<section class="tc-card">${option('extra_time', 'Extra time in knockouts', 'Off means a level match goes straight to penalties', data.match_stats.extra_time, locked())}</section>
        <section class="tc-card tc-form"><fieldset class="tc-field"><legend>When players send a result</legend>${PLAYER_STATS.map(([key, title, text]) => `<label class="toc-stage-choice"><input type="radio" name="player_stats" value="${key}" ${data.match_stats.player_stats === key ? 'checked' : ''} ${locked() ? 'disabled' : ''}><span><strong>${title}</strong><small>${text}</small></span></label>`).join('')}</fieldset></section>` : '';
    }
    TOC.icons();
  }

  async function save(body) {
    data = await act(api.post('display-settings/', body), 'Saved.') || data;
    render();  // after a failed save this puts the switch back
  }
  function saveStats() {
    const all = [...boards.querySelectorAll('input')];
    const on = all.filter((input) => input.checked).map((input) => input.name);
    return save({ match_stats: {
      boards: on.length === all.length ? null : on,
      extra_time: football.elements.extra_time?.checked ?? true,
      player_stats: football.elements.player_stats?.value || 'off',
    } });
  }
  function allBoards(on) {
    boards.querySelectorAll('input').forEach((input) => { input.checked = on; });
    return saveStats();
  }

  function renderMatchPage() {
    const own = Object.values(matchPage.match_overrides).filter((item) => MATCH_PARTS.some(([key]) => key in item)).length;
    $('match-display').innerHTML = MATCH_PARTS.map(([key, title, text]) => option(key, title, text, matchPage[key], locked())).join('')
      + (own ? `<p class="tc-hint tc-option">${own} ${own === 1 ? 'match has its' : 'matches have their'} own choice from before. <button type="button" class="tc-link" data-click="TOC.display.sameForAll">Use these for all</button></p>` : '');
  }
  async function saveMatchPage(next) {
    matchPage = (await act(api.post('match-center/config/', { ...matchPage, ...next }), 'Saved.'))?.config || matchPage;
    renderMatchPage();
  }
  const sameForAll = () => saveMatchPage({ match_overrides: Object.fromEntries(Object.entries(matchPage.match_overrides).map(([id, { show_stats, show_media, ...rest }]) => [id, rest])) });

  $('match-display')?.addEventListener('change', ({ target }) => saveMatchPage({ [target.name]: target.checked }));
  visible?.addEventListener('change', (event) => save({ public_display: { ...data.public_display, [event.target.name]: event.target.checked } }));
  boards?.addEventListener('change', saveStats);
  football?.addEventListener('change', saveStats);

  async function refresh() {
    try {
      data = await api.get('display-settings/');
      render();
    } catch (e) {
      if (!data) [visible, boards].forEach((box) => box && TOC.failed(box, e));
    }
  }

  async function refreshPages() {
    refresh();
    try {
      matchPage = (await api.get('match-center/config/')).config;
      renderMatchPage();
    } catch (e) {
      if (!matchPage) TOC.failed($('match-display'), e);
    }
  }

  TOC.display = { load: refresh, allBoards, sameForAll, settings: () => data };
  TOC.screen('match-stats', refresh, 0);
  TOC.screen('public-hub-config', refreshPages, 0);
})();
