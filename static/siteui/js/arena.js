/* Arena: renders live, fixtures and results from /arena/data/, filters by game, day and search, and plays streams in page. */
(function () {
  'use strict';
  var root = document.getElementById('arena');
  if (!root) return;
  var list = document.getElementById('arena-list');
  var tabsEl = document.getElementById('arena-tabs');
  var daysEl = document.getElementById('arena-days');
  var searchEl = document.getElementById('arena-search');
  var TABS = ['live', 'upcoming', 'results'];
  var params = new URLSearchParams(location.search);
  var state = {
    tab: TABS.indexOf(params.get('tab')) > -1 ? params.get('tab') : root.dataset.tab || 'live',
    game: params.get('game') || root.dataset.game || '',
    q: params.get('q') || root.dataset.q || '',
    date: params.get('date') || root.dataset.date || '',
    dates: null,
  };
  var seq = 0;
  var initial = null;
  try { initial = JSON.parse(document.getElementById('arena-initial').textContent); } catch (e) { /* the first fetch fills in */ }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function icon(name) { return '<svg class="ar-i" aria-hidden="true"><use href="#ar-i-' + name + '"/></svg>'; }
  function ymd(d) { return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); }
  function when(iso) { var d = new Date(iso); return isNaN(d) ? null : d; }

  /* ── Rows ─────────────────────────────────────────────── */
  function stateOf(m, tab) {
    if (m.is_live) return 'live';
    if (m.result_state_label === 'Awaiting Result' || m.result_state_label === 'Staff Review') return 'wait';
    return tab === 'results' || m.result_state_label === 'Completed' ? 'done' : 'soon';
  }
  function status(m, s) {
    var d = when(m.scheduled_time);
    if (s === 'live') return '<span class="ar-st" data-s="live" title="Live"><i class="ar-dot"></i></span>';
    if (s === 'wait') return '<span class="ar-st" data-s="wait" title="' + esc(m.result_state_label) + '">' + icon('wait') + '</span>';
    if (s === 'done') return '<span class="ar-st" data-s="done" title="Finished">' + icon('check') + (d ? '<span>' + esc(d.toLocaleDateString([], { month: 'short', day: 'numeric' })) + '</span>' : '') + '</span>';
    if (!d) return '<span class="ar-st" data-s="soon" title="Time to be confirmed">' + icon('clock') + '</span>';
    var t = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }).split(/\s/);
    return '<span class="ar-st" data-s="soon"><b>' + esc(t[0]) + '</b>' + (t[1] ? '<span>' + esc(t[1]) + '</span>' : '') + '</span>';
  }
  function dayLabel(d) {
    var t = new Date(); t.setHours(0, 0, 0, 0);
    var diff = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()) - t) / 864e5);
    if (diff === 0) return 'Today';
    if (diff === 1) return 'Tomorrow';
    if (diff === -1) return 'Yesterday';
    return d.toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' });
  }
  function meta(m, s) {
    var parts = [];
    var d = when(m.scheduled_time);
    if (!state.date && (s === 'soon' || s === 'wait') && d) parts.push(dayLabel(d));
    if (m.details) parts.push(m.details);
    if (m.bo_label && (m.details || '').indexOf(m.bo_label) < 0) parts.push(m.bo_label);
    if (m.map) parts.push(m.map);
    if (['Awaiting Result', 'Staff Review', 'Forfeit', 'Cancelled'].indexOf(m.result_state_label) > -1) parts.push(m.result_state_label);
    return parts.join(' · ');
  }
  function team(name, logo, score, cls) {
    var ini = esc((name || '?').replace(/[^A-Za-z0-9]/g, '').slice(0, 2).toUpperCase());
    return '<div class="ar-r ' + cls + '"><span class="ar-logo">' + (logo ? '<img src="' + esc(logo) + '" alt="" loading="lazy">' : ini) +
      '</span><span class="ar-nm">' + esc(name) + '</span>' + (score == null ? '' : '<span class="ar-sc">' + esc(score) + '</span>') + '</div>';
  }
  function row(m, tab) {
    var s = stateOf(m, tab);
    var scored = s === 'live' || s === 'done' || s === 'wait';
    var sa = scored && m.score_a != null ? m.score_a : null;
    var sb = scored && m.score_b != null ? m.score_b : null;
    var decided = s === 'done' && sa != null && sb != null && sa !== sb;
    var body;
    if (m.family === 'br') {
      body = '<div class="ar-lobby"><b>' + esc(m.details || 'Lobby') + '</b><span>' + esc([m.map, m.bo_label].filter(Boolean).join(' · ') || m.game_name) + '</span></div>';
    } else {
      body = '<div class="ar-t">' +
        team(m.team_a, m.team_a_logo, sa, decided ? (sa > sb ? 'is-win' : 'is-lose') : '') +
        team(m.team_b, m.team_b_logo, sb, decided ? (sb > sa ? 'is-win' : 'is-lose') : '') +
        (meta(m, s) ? '<p class="ar-meta">' + esc(meta(m, s)) + '</p>' : '') + '</div>';
    }
    var stream = m.embed_url || m.stream_url;
    var act = stream && s !== 'done'
      ? '<button type="button" class="ar-play" aria-label="Watch live" data-arena-open-stream data-stream-title="' + esc(m.team_a + ' vs ' + m.team_b) + '" data-stream-embed="' + esc(m.embed_url || m.stream_url) + '" data-raw-url="' + esc(m.stream_url) + '">' + icon('play') + '</button>'
      : icon('chev');
    return '<article class="ar-m" data-s="' + s + '" data-f="' + esc(m.family || 'vs') + '">' +
      '<a class="ar-m__go" href="' + esc(m.match_url || '#') + '" aria-label="' + esc(m.team_a + ' versus ' + m.team_b + ', open match') + '"></a>' +
      status(m, s) + body + '<span class="ar-x">' + act + '</span></article>';
  }
  function group(g, tab) {
    var l = g.list || [];
    var ic = g.game_icon_url || (l[0] && l[0].game_icon_url);
    return '<section class="ar-g"><h2 class="ar-g__h">' + (ic ? '<img src="' + esc(ic) + '" alt="">' : icon('trophy')) +
      '<span>' + esc(g.grouper) + '</span><small>' + l.length + '</small></h2><div class="ar-g__l">' +
      l.map(function (m) { return row(m, tab); }).join('') + '</div></section>';
  }
  function empty(tab, data) {
    var t = { live: ['Nothing live right now', 'Check Fixtures to see what is coming up.'], upcoming: ['No fixtures found', state.date ? 'Nothing is scheduled for that day.' : 'New fixtures show up here once they are scheduled.'], results: ['No results yet', 'Finished matches appear here.'] }[tab];
    var cta = '';
    if (tab === 'live') cta = '<button type="button" data-go="upcoming">See fixtures</button>';
    else if (tab === 'upcoming' && state.date && data && data.has_results_for_date) cta = '<button type="button" data-go="results">See that day’s results</button>';
    else if (state.date) cta = '<button type="button" data-clear-date>Show all days</button>';
    return '<div class="ar-empty">' + icon(tab === 'live' ? 'lobby' : tab === 'upcoming' ? 'cal' : 'trophy') + '<h2>' + t[0] + '</h2><p>' + t[1] + '</p>' + cta + '</div>';
  }
  function render(groups, data) {
    data = data || {};
    var html = (state.tab === 'results' && data.results_is_fallback ? '<p class="ar-note">Nothing on that day. Showing the latest results instead.</p>' : '') +
      (groups.length ? groups.map(function (g) { return group(g, state.tab); }).join('') : empty(state.tab, data));
    list.innerHTML = html;
    var n = 0;
    if (state.tab === 'live') groups.forEach(function (g) { n += (g.list || []).filter(function (m) { return m.is_live; }).length; });
    if (state.tab === 'live') setLive(n);
  }
  function setLive(n) {
    var pill = document.getElementById('arena-live-pill');
    if (!pill) return;
    document.getElementById('arena-live-count').textContent = n;
    pill.hidden = !n;
  }

  /* ── Controls ─────────────────────────────────────────── */
  function syncTabs() {
    var i = TABS.indexOf(state.tab);
    tabsEl.style.setProperty('--i', i);
    tabsEl.querySelectorAll('[data-tab]').forEach(function (b) { b.setAttribute('aria-selected', String(b.dataset.tab === state.tab)); });
    document.querySelectorAll('#arena-games [data-game]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.game === state.game)); });
    var rail = document.getElementById('arena-streams');
    if (rail) {
      var shown = 0;
      rail.querySelectorAll('.ar-stream').forEach(function (c) { c.hidden = !!state.game && c.dataset.game !== state.game; if (!c.hidden) shown++; });
      rail.hidden = state.tab !== 'live' || !shown;
    }
    renderDays();
  }
  function renderDays() {
    if (state.tab === 'live') { daysEl.hidden = true; return; }
    daysEl.hidden = false;
    var h = '<button type="button" class="ar-day ar-day--wide" data-date="" aria-pressed="' + (!state.date) + '">' + (state.tab === 'results' ? 'Latest' : 'All') + '</button>';
    var start = new Date(); start.setHours(0, 0, 0, 0);
    var dir = state.tab === 'results' ? -1 : 1;
    for (var i = 0; i < 14; i++) {
      var d = new Date(start); d.setDate(d.getDate() + dir * i);
      var key = ymd(d);
      h += '<button type="button" class="ar-day" data-date="' + key + '" aria-pressed="' + (key === state.date) + '"' + (state.dates && state.dates.has(key) ? ' data-has' : '') + '>' +
        '<span>' + (i === 0 ? 'Today' : d.toLocaleDateString([], { weekday: 'short' })) + '</span><b>' + d.getDate() + '</b></button>';
    }
    h += '<label class="ar-day ar-day--pick" aria-label="Pick a date">' + icon('cal') + '<input type="date" data-pick value="' + esc(state.date) + '"></label>';
    daysEl.innerHTML = h;
  }
  function load(opts) {
    opts = opts || {};
    var id = ++seq;
    if (opts.loud !== false) { list.setAttribute('aria-busy', 'true'); if (opts.skeleton) list.innerHTML = '<div class="ar-sk"></div><div class="ar-sk"></div><div class="ar-sk"></div>'; }
    var u = new URL(root.dataset.endpoint, location.origin);
    u.searchParams.set('tab', state.tab);
    if (state.game) u.searchParams.set('game', state.game);
    if (state.q) u.searchParams.set('q', state.q);
    if (state.tab !== 'live' && state.date) u.searchParams.set('date', state.date);
    return fetch(u, { headers: { 'X-Requested-With': 'XMLHttpRequest', Accept: 'application/json' } })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (id !== seq) return;
        var groups = Array.isArray(data.groups) ? data.groups : [];
        if (Array.isArray(data.match_dates)) state.dates = new Set(data.match_dates);
        render(groups, data);
        renderDays();
        var url = new URL(location.href);
        [['tab', state.tab], ['game', state.game], ['q', state.q], ['date', state.tab !== 'live' ? state.date : '']].forEach(function (kv) {
          if (kv[1]) url.searchParams.set(kv[0], kv[1]); else url.searchParams.delete(kv[0]);
        });
        history.replaceState(null, '', url);
      })
      .catch(function () { if (id === seq && !list.children.length) list.innerHTML = '<div class="ar-empty"><h2>Couldn’t load matches</h2><p>Check your connection and try again.</p><button type="button" data-go="' + state.tab + '">Retry</button></div>'; })
      .then(function () { if (id === seq) list.setAttribute('aria-busy', 'false'); });
  }
  function go(patch) { Object.assign(state, patch); syncTabs(); load({ skeleton: true }); }

  tabsEl.addEventListener('click', function (e) { var b = e.target.closest('[data-tab]'); if (b && b.dataset.tab !== state.tab) go({ tab: b.dataset.tab, date: '' }); });
  document.getElementById('arena-games').addEventListener('click', function (e) { var b = e.target.closest('[data-game]'); if (b && b.dataset.game !== state.game) go({ game: b.dataset.game }); });
  daysEl.addEventListener('click', function (e) { var b = e.target.closest('button[data-date]'); if (b) go({ date: b.dataset.date }); });
  daysEl.addEventListener('change', function (e) { if (e.target.matches('[data-pick]') && e.target.value) go({ date: e.target.value }); });
  list.addEventListener('click', function (e) {
    var b = e.target.closest('[data-go],[data-clear-date]');
    if (!b) return;
    if (b.hasAttribute('data-clear-date')) go({ date: '' }); else go({ tab: b.dataset.go });
  });
  var timer;
  searchEl.addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(function () { go({ q: searchEl.value.trim() }); }, 350); });
  setInterval(function () { if (!document.hidden) load({ loud: false }); }, 30000);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) load({ loud: false }); });

  /* ── Player ───────────────────────────────────────────── */
  var theater = document.getElementById('arena-theater');
  var frame = document.getElementById('arena-theater-frame');
  function embed(url) {
    if (!url || url === 'None') return '';
    var u = /^https?:\/\//i.test(url) ? url : 'https://' + url;
    var host = location.hostname;
    var yt = u.match(/(?:youtube(?:-nocookie)?\.com\/(?:[^/]+\/.+\/|(?:v|e(?:mbed)?|live|shorts)\/|.*[?&]v=)|youtu\.be\/)([^"&?/\s]{11})/i);
    if (yt) return 'https://www.youtube.com/embed/' + yt[1] + '?autoplay=1&mute=1&rel=0&origin=' + encodeURIComponent(location.origin);
    var tv = u.match(/twitch\.tv\/videos\/(\d+)/), tc = u.match(/twitch\.tv\/([A-Za-z0-9_]+)\/?$/);
    if (u.indexOf('player.twitch.tv') > -1) return u.indexOf('parent=') > -1 ? u : u + (u.indexOf('?') > -1 ? '&' : '?') + 'parent=' + host;
    if (tv) return 'https://player.twitch.tv/?video=' + tv[1] + '&parent=' + host + '&autoplay=true';
    if (tc) return 'https://player.twitch.tv/?channel=' + tc[1] + '&parent=' + host + '&autoplay=true';
    if (u.indexOf('facebook.com') > -1 && u.indexOf('/videos/') > -1) return 'https://www.facebook.com/plugins/video.php?href=' + encodeURIComponent(u) + '&show_text=0&autoplay=1';
    return u;
  }
  function stopPlayer() { theater.hidden = true; frame.src = 'about:blank'; }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-arena-open-stream]');
    if (!b) return;
    e.preventDefault();
    var raw = b.dataset.rawUrl || b.dataset.streamEmbed;
    var src = embed(b.dataset.streamEmbed) || embed(raw);
    if (!src) return;
    document.getElementById('arena-theater-title').textContent = b.dataset.streamTitle || 'Stream';
    document.getElementById('arena-theater-open').href = /^https?:\/\//i.test(raw) ? raw : 'https://' + raw;
    frame.src = src;
    theater.hidden = false;
    theater.scrollIntoView({ behavior: 'smooth', block: 'center' });
  });
  document.getElementById('arena-theater-close').addEventListener('click', stopPlayer);

  /* ── Start ────────────────────────────────────────────── */
  syncTabs();
  if (initial && Array.isArray(initial.groups) && initial.groups.length) render(initial.groups, {});
  else list.innerHTML = '<div class="ar-sk"></div><div class="ar-sk"></div><div class="ar-sk"></div>';
  load({ loud: false });
})();
