/**
 * TOC Standings: group tables with the columns that fit the game, and who is still in the knockout.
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
  const number = (value) => Number(value || 0);
  const goals = (row) => `${number(row.goals_for)}:${number(row.goals_against)}`;
  // [heading, value, what it means]. The last column is what the table is sorted by.
  const RECORD = [['W', 'wins', 'Won'], ['D', 'draws', 'Drawn'], ['L', 'losses', 'Lost']];
  const COLUMNS = {
    royale: [['Kills', 'kills', 'Eliminations in all lobbies'], ['Place', 'placement_points', 'Points for finishing places'], ['Total', (row) => number(row.total_score || row.points), 'Total points']],
    goals: [...RECORD, ['Goals', goals, 'Goals scored and let in'], ['+/−', (row) => signed(row.goal_difference), 'Goal difference'], ['Points', 'points', 'Points']],
    rounds: [...RECORD, ['+/−', (row) => signed(row.round_difference), 'Round difference'], ['Points', 'points', 'Points']],
    plain: [...RECORD, ['Points', 'points', 'Points']],
  };

  /** Columns follow the numbers this game actually records. */
  function kindOf(groups) {
    const rows = groups.flatMap((group) => group.standings || []);
    const any = (...keys) => rows.some((row) => keys.some((key) => number(row[key])));
    return any('placement_points', 'kills') && !any('goals_for', 'goals_against') ? 'royale' : any('goals_for', 'goals_against') ? 'goals' : any('rounds_won', 'rounds_lost') ? 'rounds' : 'plain';
  }

  const value = (row, key) => (typeof key === 'function' ? key(row) : number(row[key]));
  const FORM = { W: ['is-good', 'Won'], D: ['', 'Drew'], L: ['is-bad', 'Lost'] };
  const dots = (form) => `<span class="tc-form-dots">${[...form].reverse().map((item) => `<i class="${(FORM[item] || FORM.D)[0]}" title="${(FORM[item] || FORM.D)[1]}">${esc(item)}</i>`).join('')}</span>`;
  const record = (row) => [`${number(row.wins)} won`, number(row.draws) ? `${row.draws} drawn` : '', `${number(row.losses)} lost`].filter(Boolean).join(', ');

  /** A bar next to the points: how far each one is behind the leader. In battle royale it shows placement and kills. */
  function share(row, key, best, kind) {
    const total = value(row, key);
    const part = (amount, tone) => `<i class="${tone}" style="width:${best > 0 ? Math.max(0, Math.min(100, amount / best * 100)) : 0}%"></i>`;
    return `<span class="tc-share" aria-hidden="true">${kind === 'royale' ? part(number(row.placement_points), '') + part(total - number(row.placement_points), 'is-soft') : part(total, '')}</span>`;
  }

  function table(group, kind) {
    const cut = group.qualify_count || 0;
    const rows = group.standings || [];
    const drawn = rows.some((row) => number(row.draws));
    const columns = COLUMNS[kind].filter(([, key]) => key !== 'draws' || drawn);
    const [, last] = columns[columns.length - 1];
    const best = Math.max(0, ...rows.map((row) => value(row, last)));
    const form = rows.some((row) => (row.form || []).length);
    const wide = columns.length + 3 + (form ? 1 : 0);
    return `<section class="tc-panel"><div class="tc-panel__head"><h2>${esc(group.group_name || 'Table')}</h2>${kind === 'royale' ? '<span class="tc-hint tc-share-key"><i></i>Places<i class="is-soft"></i>Kills</span>' : ''}</div>
      <table class="tc-table tc-standings"><thead><tr><th><span class="sr-only">Place</span></th><th>${TOC.config.isSolo ? 'Player' : 'Team'}</th><th class="is-num is-extra" title="Matches played">P</th>
        ${columns.map(([label, , hint], i) => `<th class="is-num ${i === columns.length - 1 ? 'is-key' : 'is-extra'}" title="${hint}">${label}</th>`).join('')}${form ? '<th class="is-extra">Last matches</th>' : ''}</tr></thead><tbody>
      ${rows.map((row, index) => {
        const through = cut && (row.is_advancing || index < cut);
        return `${cut && index === cut ? `<tr class="tc-cut"><td colspan="${wide}"><span>${cut === 1 ? 'The winner goes' : `The top ${cut} go`} through</span></td></tr>` : ''}
          <tr class="${through ? 'is-in' : ''}"><td><span class="tc-rank ${through ? 'is-in' : ''}">${row.rank || index + 1}</span></td>
          <td><span class="tc-who">${TOC.face(row.name, row.image)}<span><strong title="${esc(row.name)}">${esc(row.name)}</strong><small>${kind === 'royale' ? `${number(row.kills)} kills` : record(row)}</small></span></span></td><td class="is-num is-extra">${number(row.matches_played)}</td>
          ${columns.map(([, key], i) => (i === columns.length - 1 ? `<td class="is-num is-key"><b>${value(row, key)}</b>${share(row, key, best, kind)}</td>` : `<td class="is-num is-extra">${value(row, key)}</td>`)).join('')}
          ${form ? `<td class="is-extra">${dots(row.form || [])}</td>` : ''}</tr>`;
      }).join('')}</tbody></table></section>`;
  }

  /** The best three of a single table, once somebody has played. */
  function podium(group, kind) {
    const rows = (group.standings || []).slice(0, 3);
    if (rows.length < 3 || !rows.some((row) => number(row.matches_played))) return '';
    const [label, key] = COLUMNS[kind][COLUMNS[kind].length - 1];
    return `<div class="tc-podium">${rows.map((row, i) => `<div class="${i ? '' : 'is-first'}"><span class="tc-rank ${i ? '' : 'is-first'}">${i + 1}</span>${TOC.face(row.name, row.image)}<strong>${esc(row.name)}</strong><small>${value(row, key)} ${label === 'Total' || value(row, key) !== 1 ? 'points' : 'point'}</small></div>`).join('')}</div>`;
  }

  const TONE = { champion: 'trophy', medal: 'medal', in: 'circle-check', out: 'circle-x' };

  /** Who is still in, and where everybody else went out. The matches are in the Bracket screen. */
  function knockout(bracket) {
    const steps = bracket.steps || [];
    return `${steps.length ? `<ol class="tc-funnel">${steps.map((step) => `<li class="is-${esc(step.state)}" ${['now', 'live'].includes(step.state) ? 'aria-current="step"' : ''}><b>${step.count}</b><span>${esc(step.title)}</span></li>`).join('')}</ol>` : ''}
      <div class="tc-places">${bracket.places.map((part) => `<section class="tc-panel is-${part.kind} ${part.people.length > 1 || part.kind === 'champion' ? 'is-wide' : ''}"><div class="tc-panel__head"><h2><i data-lucide="${TONE[part.kind]}" aria-hidden="true"></i>${esc(part.title)}</h2>${part.people.length > 1 ? `<span class="tc-hint">${part.people.length}</span>` : ''}</div>
        <ul class="tc-people">${part.people.map((who) => `<li>${TOC.face(who.name, who.image)}<span><strong>${esc(who.name)}${who.seed ? ` <em>${esc(who.seed)}</em>` : ''}</strong><small>${esc(who.note)}</small></span></li>`).join('')}</ul></section>`).join('')}</div>`;
  }

  function render() {
    const groups = data.groups || [];
    const drawn = !!data.bracket_standings?.places?.length;
    const both = groups.length > 0 && drawn;
    if (!stage) stage = both && String(data.current_stage).startsWith('knockout') ? 'knockout' : 'group';
    const shown = !groups.length ? 'knockout' : both ? stage : 'group';
    $('standings-stage').hidden = !both;
    $('standings-stage').querySelectorAll('button').forEach((button) => button.setAttribute('aria-pressed', button.dataset.stage === shown));

    const pick = $('standings-group');
    const chosen = pick.value;
    pick.hidden = shown !== 'group' || groups.length < 5;
    pick.innerHTML = `<option value="">All groups</option>${groups.map((group) => `<option value="${group.group_id}" ${String(group.group_id) === chosen ? 'selected' : ''}>${esc(group.group_name)}</option>`).join('')}`;

    if (shown === 'knockout') {
      body.innerHTML = drawn ? knockout(data.bracket_standings)
        : `<div class="tc-card">${TOC.empty('list-ordered', 'No standings yet', 'Tables fill in after the first results.')}</div>`;
    } else {
      const list = groups.filter((group) => !chosen || String(group.group_id) === chosen);
      const kind = kindOf(groups);
      body.innerHTML = `${groups.length === 1 ? podium(groups[0], kind) : ''}<div class="${list.length > 1 ? 'tc-tables' : 'tc-stack'}">${list.map((group) => table(group, kind)).join('')}</div>`;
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
