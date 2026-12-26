/**
 * TOC Standings: group tables with the columns that fit the game, and the knockout rounds.
 * Data: GET /api/toc/<slug>/standings/
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc } = TOC;
  const $ = (id) => document.getElementById(id);
  const body = $('standings-body');
  if (!body) return;
  let data = null;
  let stage = '';

  const signed = (value) => (value > 0 ? `+${value}` : String(value || 0));
  const COLUMNS = {
    royale: [['Played', 'matches_played'], ['Kills', 'kills'], ['Placement', 'placement_points'], ['Total', (row) => row.total_score || row.points]],
    goals: [['Played', 'matches_played'], ['Won', 'wins'], ['Drawn', 'draws'], ['Lost', 'losses'], ['Goals', (row) => `${row.goals_for}:${row.goals_against}`], ['Diff', (row) => signed(row.goal_difference)], ['Points', 'points']],
    rounds: [['Played', 'matches_played'], ['Won', 'wins'], ['Drawn', 'draws'], ['Lost', 'losses'], ['Rounds', (row) => signed(row.round_difference)], ['Points', 'points']],
    plain: [['Played', 'matches_played'], ['Won', 'wins'], ['Drawn', 'draws'], ['Lost', 'losses'], ['Points', 'points']],
  };

  /** Columns follow the numbers this game actually records. */
  function columnsFor(groups) {
    const rows = groups.flatMap((group) => group.standings || []);
    const any = (...keys) => rows.some((row) => keys.some((key) => Number(row[key])));
    const kind = any('placement_points', 'kills') && !any('goals_for', 'goals_against') ? 'royale' : any('goals_for', 'goals_against') ? 'goals' : any('rounds_won', 'rounds_lost') ? 'rounds' : 'plain';
    return COLUMNS[kind].filter(([, key]) => key !== 'draws' || any('draws'));
  }

  const isKey = (label) => (['Points', 'Total'].includes(label) ? 'is-key' : '');
  const FORM = { W: ['is-good', 'Won'], D: ['', 'Drew'], L: ['is-bad', 'Lost'] };

  function table(group, columns) {
    const cut = group.qualify_count || 0;
    const rows = group.standings || [];
    const form = rows.some((row) => (row.form || []).length);
    return `<section class="tc-panel"><div class="tc-panel__head"><h2>${esc(group.group_name || 'Table')}</h2>${cut ? `<span class="tc-hint">${cut === 1 ? 'The winner goes' : `Top ${cut} go`} through</span>` : ''}</div>
      <div class="tc-standings"><table class="tc-table"><thead><tr><th class="is-num">#</th><th>${window.TOC_CONFIG.isSolo ? 'Player' : 'Team'}</th>
        ${columns.map(([label]) => `<th class="is-num ${isKey(label)}">${label}</th>`).join('')}${form ? '<th>Last games</th>' : ''}</tr></thead><tbody>
      ${rows.map((row, index) => {
        const through = cut && (row.is_advancing || row.rank <= cut);
        return `<tr ${cut && index + 1 === cut && index + 1 < rows.length ? 'class="is-cut"' : ''}><td class="is-num"><span class="tc-rank ${through ? 'is-in' : ''}" ${through ? 'title="Goes through"' : ''}>${row.rank || index + 1}</span></td>
          <td><strong>${esc(row.name)}</strong></td>
          ${columns.map(([label, key]) => `<td class="is-num ${isKey(label)}">${esc(typeof key === 'function' ? key(row) : Number(row[key] || 0))}</td>`).join('')}
          ${form ? `<td><span class="tc-form-dots">${(row.form || []).map((item) => `<i class="${(FORM[item] || FORM.D)[0]}" title="${(FORM[item] || FORM.D)[1]}">${esc(item)}</i>`).join('')}</span></td>` : ''}</tr>`;
      }).join('')}</tbody></table></div></section>`;
  }

  const ROUND = { done: ['is-good', 'Finished'], live: ['is-bad', 'Live'], now: ['is-gold', 'Now'], up: ['', 'Up next'] };

  function knockout(bracket) {
    if (!bracket?.rounds?.length) return TOC.empty('git-branch', 'No knockout matches yet', 'They show up here once the bracket is published.');
    const side = (match, key, index) => `<span class="${match.winner === key ? 'is-won' : ''}"><span>${esc(match[`participant${index}_name`] || 'To be decided')}</span>${match[`score${index}`] != null && match.match_state === 'completed' ? `<b>${esc(match[`score${index}`])}</b>` : ''}</span>`;
    return `${bracket.champion ? `<div class="tc-notice is-flush"><i data-lucide="trophy" aria-hidden="true"></i><p><strong>${esc(bracket.champion)}</strong>won the event</p></div>` : ''}
      <div class="tc-stack">${bracket.rounds.map((round) => `<section class="tc-panel"><div class="tc-panel__head"><h2>${esc(round.round_label || `Round ${round.round}`)}</h2>
        ${ROUND[round.status] ? `<span class="tc-badge ${ROUND[round.status][0]}">${ROUND[round.status][1]}</span>` : ''}</div>
        <div class="tc-ties">${(round.matches || []).map((match) => `<div class="tc-tie"><small>${esc([match.code, match.when].filter(Boolean).join(', '))}${match.match_state === 'live' ? '<em class="tc-badge is-bad">Live</em>' : ''}</small>
          ${side(match, 'p1', 1)}${side(match, 'p2', 2)}${match.next ? `<small>${esc(match.next)}</small>` : ''}</div>`).join('')}
          ${(round.byes || []).map((bye) => `<div class="tc-tie is-bye"><span><span>${esc(bye.name)}</span></span><small>${esc(bye.note)}</small></div>`).join('')}</div></section>`).join('')}</div>`;
  }

  function render() {
    const groups = data.groups || [];
    const both = groups.length > 0 && !!data.bracket_standings?.rounds?.length;
    if (!stage) stage = both && String(data.current_stage).startsWith('knockout') ? 'knockout' : 'group';
    const shown = !groups.length ? 'knockout' : both ? stage : 'group';
    $('standings-stage').hidden = !both;
    $('standings-stage').querySelectorAll('button').forEach((button) => button.setAttribute('aria-pressed', button.dataset.stage === shown));

    const pick = $('standings-group');
    const chosen = pick.value;
    pick.hidden = shown !== 'group' || groups.length < 5;
    pick.innerHTML = `<option value="">All groups</option>${groups.map((group) => `<option value="${group.group_id}" ${String(group.group_id) === chosen ? 'selected' : ''}>${esc(group.group_name)}</option>`).join('')}`;

    if (shown === 'knockout') {
      body.innerHTML = data.bracket_standings?.rounds?.length ? knockout(data.bracket_standings)
        : `<div class="tc-card">${TOC.empty('list-ordered', 'No standings yet', 'Tables fill in after the first results.')}</div>`;
    } else {
      const list = groups.filter((group) => !chosen || String(group.group_id) === chosen);
      body.innerHTML = `<div class="${list.length > 1 ? 'tc-tables' : 'tc-stack'}">${list.map((group) => table(group, columnsFor(groups))).join('')}</div>`;
    }
    TOC.icons();
  }

  async function refresh() {
    try {
      data = await api.get('standings/');
      render();
    } catch (e) {
      if (!data) TOC.failed(body, e);
    }
  }

  async function exportStandings() {
    const result = await TOC.act(api.get('standings/export/'));
    const rows = result && (Array.isArray(result) ? result : result.rows || result.data);
    if (!rows?.length) return result && TOC.toast('There are no standings to export yet.', 'info');
    TOC.download(`${TOC.slug}-standings.csv`, [Object.keys(rows[0]), ...rows.map((row) => Object.values(row))]);
  }

  $('standings-stage').addEventListener('click', (event) => {
    const button = event.target.closest('[data-stage]');
    if (button) { stage = button.dataset.stage; render(); }
  });
  $('standings-group').addEventListener('change', render);

  TOC.standings = { refresh, exportStandings };
  TOC.screen('standings', refresh);
})();
