/**
 * TOC Analytics: sign-ups, match progress, money and audience in one read-only screen.
 * Data: GET /api/toc/<slug>/analytics/
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc, bar } = TOC;
  const box = document.getElementById('analytics-body');
  if (!box) return;
  let loaded = false;

  function money(value, currency) {
    return `${currency === 'BDT' ? '৳' : `${currency || ''} `}${Number(value || 0).toLocaleString('en-US')}`;
  }
  function meter(label, done, total) {
    return `<li><span>${esc(label)}</span>${bar(done, total)}<small>${done} of ${total}</small></li>`;
  }
  function fact(label, value) {
    return `<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`;
  }
  function panel(title, body, link = '') {
    return `<section class="tc-panel"><div class="tc-panel__head"><h2>${title}</h2>${link}</div>${body}</section>`;
  }

  function render(data) {
    const signups = data.registration || {};
    const matches = data.matches || {};
    const cash = data.revenue || {};
    const crowd = data.engagement || {};
    const stages = matches.stage_breakdown || {};
    const finished = (data.timeline || []).filter((item) => item.type === 'match');
    const views = (crowd.page_views || 0) + (crowd.bracket_views || 0) + (crowd.unique_visitors || 0);

    const stageRows = Object.entries({ 'Group stage': stages.group_stage, Knockout: stages.knockout }).filter(([, stage]) => stage?.total);
    const roundRows = stageRows.length ? [] : (matches.rounds || []).map((round) => [`Round ${round.round}`, round]);

    box.innerHTML = `
      <div class="tc-stats">
        <div class="tc-stat"><span>Players</span><strong>${signups.approved || 0}</strong><small>of ${signups.capacity || 0} places</small></div>
        <div class="tc-stat"><span>Matches played</span><strong>${matches.completed || 0}</strong><small>of ${matches.total || 0}</small></div>
        <div class="tc-stat"><span>Event finished</span><strong>${matches.completion_pct || 0}%</strong><small>${matches.in_progress ? `${matches.in_progress} live now` : 'no match live now'}</small></div>
        <div class="tc-stat"><span>Money in</span><strong>${money(cash.net_revenue, cash.currency)}</strong><small>${cash.entry_fee ? `${money(cash.entry_fee, cash.currency)} each` : 'free entry'}</small></div>
      </div>
      <div class="tc-split">
        <div class="tc-stack">
          ${panel('Match progress', stageRows.length + roundRows.length
            ? `<div class="tc-panel__body"><ul class="tc-meters">${[...stageRows, ...roundRows].map(([label, row]) => meter(label, row.completed, row.total)).join('')}</ul></div>`
            : TOC.empty('swords', 'No matches yet', 'Progress shows here once matches exist.'))}
          ${panel('Closest matches', (matches.closest_matches || []).length ? `<div class="tc-rows tc-panel__list">${matches.closest_matches.map((match) => `<div class="tc-row">
              <span class="tc-row__main"><strong>${esc(match.p1)} vs ${esc(match.p2)}</strong></span>
              <span class="tc-score">${esc(match.score)}</span><small class="tc-hint">${match.diff ? `${match.diff} apart` : 'level'}</small></div>`).join('')}</div>`
            : TOC.empty('scale', 'No results yet'))}
          ${panel('Latest results', finished.length ? `<div class="tc-rows tc-panel__list">${finished.slice(0, 8).map((item) => `<div class="tc-row">
              <span class="tc-row__main"><strong>${esc(item.title)}</strong><small>${esc(item.detail || '')}</small></span><small class="tc-hint">${TOC.ago(item.timestamp)}</small></div>`).join('')}</div>`
            : TOC.empty('activity', 'Nothing yet'))}
        </div>
        <div class="tc-stack">
          ${panel('Sign-ups', `<div class="tc-panel__body"><ul class="tc-meters">
              ${meter('Confirmed', signups.approved || 0, signups.total || 0)}${meter('Waiting', signups.pending || 0, signups.total || 0)}${meter('Rejected', signups.rejected || 0, signups.total || 0)}
            </ul></div>`, '<a class="tc-link" href="#participants">Participants</a>')}
          ${panel('Money', `<dl class="tc-facts-list">
              ${fact('Paid entries', cash.entry_fee ? cash.paid_count || 0 : 'free entry')}${fact('Collected', money(cash.total_revenue, cash.currency))}
              ${fact('Refunded', `${money(cash.refund_amount, cash.currency)}${cash.refund_count ? ` (${cash.refund_count})` : ''}`)}${fact('Prize pool', money(cash.prize_pool, cash.currency))}${fact('Kept', money(cash.net_revenue, cash.currency))}</dl>`,
            '<a class="tc-link" href="#payments">Payments</a>')}
          ${panel('Match health', `<dl class="tc-facts-list">
              ${fact('Average length', matches.avg_duration_minutes ? `${matches.avg_duration_minutes} min` : 'not recorded')}
              ${fact('Walkovers', `${matches.forfeited || 0} (${matches.forfeit_rate || 0}%)`)}${fact('Disputed', `${matches.by_state?.disputed || 0} (${matches.dispute_rate || 0}%)`)}</dl>`)}
          ${panel('Audience', `<dl class="tc-facts-list">${fact('Matches on stream', `${crowd.streamed_matches || 0} of ${crowd.total_matches || 0}`)}
              ${views ? fact('Page views', crowd.page_views) + fact('Bracket views', crowd.bracket_views) + fact('Visitors', crowd.unique_visitors) : ''}</dl>`)}
        </div>
      </div>`;
    TOC.icons();
  }

  async function refresh() {
    try {
      render(await api.get('analytics/'));
      loaded = true;
    } catch (e) {
      if (!loaded) TOC.failed(box, e);
    }
  }

  async function exportReport() {
    try {
      const data = await api.get('analytics/export/');
      const rows = [
        ['Event', data.tournament], ['Created', data.generated_at],
        ['Sign-ups', data.registration?.total_registrations], ['Confirmed', data.registration?.confirmed], ['Waiting', data.registration?.pending],
        ['Rejected', data.registration?.rejected], ['Waitlist', data.registration?.waitlisted],
        ['Matches', data.matches?.total], ['Played', data.matches?.completed], ['Walkovers', data.matches?.forfeited], ['To play', data.matches?.pending], ['Disputed', data.matches?.disputed],
        ['Paid entries', data.revenue?.total_entries], ['Money collected', data.revenue?.gross_revenue], ['Prize pool', data.revenue?.prize_pool],
      ];
      TOC.download(`${TOC.slug}-report.csv`, rows);
    } catch (e) {
      TOC.toast(`The report was not exported. ${e.message}`, 'error');
    }
  }

  TOC.analytics = { refresh, exportReport };
  TOC.screen('analytics', refresh, 60000);
})();
