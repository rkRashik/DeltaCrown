/* TOC: what the public sees, leader boards, knockout endings and player-reported stats (TCR-19).
 * Renders Competition > Stats and the "What the public sees" group in Event page > Public page layout.
 * API: GET/POST display-settings/ (apps/tournaments/api/toc/display.py).
 */
;(function () {
  'use strict';

  var NS = (window.TOC = window.TOC || {});
  var state = { data: null, loading: null };

  var PUBLIC_ROWS = [
    ['private', 'Private event', 'Hide fixtures, results, standings, the bracket and stats from everyone outside the event.'],
    ['bracket', 'Bracket', 'The knockout tree on the event page and the bracket link.'],
    ['standings', 'Standings', 'Group tables, the league table and the leaderboard page.'],
    ['results', 'Fixtures and results', 'The fixtures list, scores, match pages and the spectator page.'],
    ['stats', 'Stats and leaders', 'Golden Boot and Player of the Match cards on the event page.'],
  ];
  var PLAYER_MODES = [
    ['off', 'Off', 'Players report the score only.'],
    ['optional', 'Optional', 'Players can add the full-time stats with their result.'],
    ['required', 'Required', 'Players must add the full-time stats to report a result.'],
  ];

  function esc(v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function load(force) {
    if (state.data && !force) return Promise.resolve(state.data);
    if (state.loading) return state.loading;
    state.loading = NS.api('display-settings/').then(function (d) {
      state.data = d; state.loading = null; render(); return d;
    }).catch(function () {
      state.loading = null;
      ['public', 'stats'].forEach(function (k) { status(k, 'Could not load these settings. Reload the page to try again.', true); });
    });
    return state.loading;
  }

  function sw(name, title, help, checked, extra) {
    var id = 'toc-set-' + name;
    return '<label class="toc-set-row" for="' + id + '"><span><strong>' + esc(title) + '</strong><small>' + esc(help) + '</small></span>' +
      '<input type="checkbox" role="switch" class="toc-switch" id="' + id + '" data-set="' + esc(name) + '"' + (checked ? ' checked' : '') + (extra || '') + '></label>';
  }

  function renderPublic() {
    var box = document.getElementById('toc-pd-rows');
    if (!box || !state.data) return;
    var pd = state.data.public_display;
    box.innerHTML = PUBLIC_ROWS.map(function (r) {
      return r[0] === 'private' ? sw('pd-private', r[1], r[2], pd.private) : sw('pd-' + r[0], r[1], r[2], pd[r[0]] && !pd.private, pd.private ? ' disabled' : '');
    }).join('');
    box.removeAttribute('aria-busy');
    var priv = document.getElementById('toc-set-pd-private');
    if (priv) priv.addEventListener('change', function () {
      PUBLIC_ROWS.slice(1).forEach(function (r) {
        var el = document.getElementById('toc-set-pd-' + r[0]);
        if (!el) return;
        el.disabled = priv.checked;
        if (priv.checked) el.checked = false;
        else el.checked = state.data.public_display[r[0]];
      });
    });
  }

  function renderStats() {
    var boards = document.getElementById('toc-ms-boards');
    if (!boards || !state.data) return;
    var d = state.data;
    var on = d.match_stats.boards;  // null = every board
    var groups = [['result', 'From results'], ['stats', 'From match stats']];
    boards.innerHTML = groups.map(function (g) {
      var items = d.boards.filter(function (b) { return b.source === g[0]; });
      if (!items.length) return '';
      return '<p class="toc-set-sub">' + g[1] + '</p>' + items.map(function (b) {
        var id = 'toc-ms-b-' + b.key;
        var checked = on === null || on.indexOf(b.key) >= 0;
        return '<label class="toc-set-check" for="' + id + '"><input type="checkbox" id="' + id + '" data-board="' + esc(b.key) + '"' + (checked ? ' checked' : '') + '>' +
          '<i data-lucide="' + esc(b.icon) + '" aria-hidden="true"></i><span>' + esc(b.title) + '</span></label>';
      }).join('');
    }).join('');
    boards.removeAttribute('aria-busy');

    var endings = document.getElementById('toc-ms-endings');
    var endRows = document.getElementById('toc-ms-end-rows');
    var player = document.getElementById('toc-ms-player');
    var playerRows = document.getElementById('toc-ms-player-rows');
    if (endings) endings.hidden = !d.football;
    if (endRows) endRows.innerHTML = sw('ms-extra-time', 'Extra time', 'Level knockout matches can go to extra time before penalties. Turn off when they go straight to penalties.', d.match_stats.extra_time);
    if (player) player.hidden = !d.football;
    if (playerRows) playerRows.innerHTML = PLAYER_MODES.map(function (m) {
      var id = 'toc-ms-p-' + m[0];
      return '<label class="toc-set-row is-radio" for="' + id + '"><span><strong>' + m[1] + '</strong><small>' + m[2] + '</small></span>' +
        '<input type="radio" name="toc-ms-player" id="' + id + '" value="' + m[0] + '"' + (d.match_stats.player_stats === m[0] ? ' checked' : '') + '></label>';
    }).join('');
    if (window.lucide) window.lucide.createIcons();
  }

  function render() { renderPublic(); renderStats(); }

  function status(which, msg, bad) {
    var el = document.querySelector('[data-display-status="' + which + '"]');
    if (el) { el.textContent = msg; el.classList.toggle('is-bad', !!bad); }
  }

  function selectBoards(all) {
    document.querySelectorAll('#toc-ms-boards [data-board]').forEach(function (c) { c.checked = !!all; });
  }

  function save(which) {
    if (!state.data) return;
    var body = {};
    if (which === 'public') {
      var pd = { private: !!(document.getElementById('toc-set-pd-private') || {}).checked };
      PUBLIC_ROWS.slice(1).forEach(function (r) {
        var el = document.getElementById('toc-set-pd-' + r[0]);
        pd[r[0]] = pd.private ? state.data.public_display[r[0]] : !!(el && el.checked);
      });
      body.public_display = pd;
    } else {
      var boards = [];
      document.querySelectorAll('#toc-ms-boards [data-board]').forEach(function (c) { if (c.checked) boards.push(c.getAttribute('data-board')); });
      var et = document.getElementById('toc-set-ms-extra-time');
      var mode = document.querySelector('input[name="toc-ms-player"]:checked');
      body.match_stats = { boards: boards.length === state.data.boards.length ? null : boards,
        extra_time: et ? et.checked : true, player_stats: mode ? mode.value : 'off' };
    }
    status(which, 'Saving…');
    NS.api('display-settings/', { method: 'POST', body: JSON.stringify(body) }).then(function (d) {
      state.data = d; render();
      status(which, 'Saved.');
      if (NS.toast) NS.toast('Saved', 'success');
    }).catch(function (e) {
      status(which, (e && e.message) || 'Could not save. Try again.', true);
    });
  }

  function onTab(event) {
    var tab = event && event.detail ? event.detail.tab : '';
    if (tab === 'match-stats' || tab === 'public-hub-config') load(false);
  }

  document.addEventListener('toc:tab-changed', onTab);
  var start = (window.location.hash || '').replace('#', '');
  if (start === 'match-stats' || start === 'public-hub-config') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function () { load(false); });
    else load(false);
  }

  NS.display = { load: load, save: save, selectBoards: selectBoards, settings: function () { return state.data; } };
})();
