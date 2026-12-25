/**
 * TOC Activity log: who changed what, plus problems the server found in the sign-ups.
 * Data: GET /api/toc/<slug>/audit-log/, refreshed every 15 seconds while the screen is open.
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { esc, api } = TOC;
  const $ = (id) => document.getElementById(id);
  let rows = [];

  function visibleRows() {
    const words = $('logs-find').value.toLowerCase().trim().split(/\s+/);
    const screen = $('logs-screen').value;
    return rows.filter((row) => {
      const text = `${row.summary} ${row.username}`.toLowerCase();
      return (!screen || row.screen === screen) && words.every((word) => text.includes(word));
    });
  }

  function screenName(id) {
    return document.querySelector(`#logs-screen option[value="${CSS.escape(id || '-')}"]`)?.textContent || '';
  }

  function render() {
    const feed = $('logs-feed');
    const list = visibleRows();
    if (!list.length) {
      feed.innerHTML = rows.length ? TOC.empty('search', 'No change matches', 'Try another word, screen or time.') : TOC.empty('activity', 'No changes yet', 'Everything staff change in this workspace is listed here.');
      TOC.icons();
      return;
    }
    let day = '';
    feed.innerHTML = list.map((row) => {
      const date = TOC.time.formatDate(row.created_at, { weekday: 'long', day: 'numeric', month: 'long' });
      const heading = date === day ? '' : `<h2 class="tc-rows__title">${esc(date)}</h2>`;
      day = date;
      const fields = (row.diff?.fields || []).map((field) => field.replace(/_/g, ' ')).join(', ');
      return `${heading}<div class="tc-row"><span class="tc-row__main"><strong>${esc(row.summary)}</strong>
        <small>${esc([row.username, screenName(row.screen)].filter(Boolean).join(', '))}${fields ? `<span class="tc-row__more" title="${esc(fields)}">Changed: ${esc(fields)}</span>` : ''}</small></span>
        <time class="tc-hint" datetime="${esc(row.created_at)}">${esc(TOC.time.formatTime(row.created_at, { hour: 'numeric', minute: '2-digit' }))}</time></div>`;
    }).join('');
  }

  function renderProblems(summary) {
    const items = summary?.items || [];
    TOC.badge('logs', summary?.critical_count || 0);
    $('logs-problems').hidden = !items.length;
    $('logs-problems-list').innerHTML = items.map((item) => `<div class="tc-row"><span class="tc-row__icon is-bad"><i data-lucide="triangle-alert" aria-hidden="true"></i></span>
      <span class="tc-row__main"><strong>${esc(item.title)}</strong><small>${esc(item.detail)}</small></span>
      ${item.code === 'capacity_overflow' ? '<button type="button" class="tc-btn is-sm" data-click="TOC.logs.fixCapacity">Fix</button>' : '<a class="tc-btn is-sm" href="#participants">Open participants</a>'}</div>`).join('');
    TOC.icons();
  }

  async function refresh() {
    const hours = Number($('logs-since').value);
    const query = new URLSearchParams({ include_summary: 1, limit: 300 });
    if (hours) query.set('since', new Date(Date.now() - hours * 3600000).toISOString());
    try {
      const data = await api.get(`audit-log/?${query}`);
      rows = data.rows;
      render();
      renderProblems(data.anomaly_summary);
    } catch (e) {
      if (!rows.length) TOC.failed($('logs-feed'), e);
    }
  }

  /** Shows who would be removed first, and only changes anything after a second yes. */
  async function fixCapacity() {
    try {
      const plan = await api.post('audit-log/repair-capacity-overflow/', { apply: false });
      const names = (plan.repaired_usernames || []).join(', ');
      if (!names) return TOC.toast(plan.message || 'There is nobody to remove safely.', 'info');
      const reason = await TOC.ask({
        title: 'Remove the extra players?',
        message: `These players were rejected before and became active again: ${names}. They go back to rejected.`,
        confirmText: 'Remove them',
        input: { label: 'Reason', value: 'Removed again after being reactivated by mistake.' },
      });
      if (!reason) return;
      const done = await api.post('audit-log/repair-capacity-overflow/', { apply: true, reason });
      TOC.toast(done.message, 'success');
      refresh();
    } catch (e) {
      TOC.toast(e.message, 'error');
    }
  }

  function exportCsv() {
    const lines = visibleRows().map((row) => [row.created_at, row.username, row.summary, screenName(row.screen), (row.diff?.fields || []).join(' ')]);
    TOC.download(`${TOC.slug}-activity.csv`, [['Time', 'Person', 'Change', 'Screen', 'Fields'], ...lines]);
  }

  if (!$('view-logs')) return;
  $('logs-find').addEventListener('input', render);
  $('logs-screen').addEventListener('change', render);
  $('logs-since').addEventListener('change', refresh);
  TOC.screen('logs', refresh, 15000);

  TOC.logs = { refresh, fixCapacity, exportCsv };
})();
