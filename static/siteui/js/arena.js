/* Arena: renders the on-air stage and the live, fixtures and results feed from /arena/data/, filters by game, day and
   search without reloading, and plays streams and highlights in the page. Every match card carries its game's colour. */
(function () {
  'use strict';
  var root = document.getElementById('arena');
  if (!root) return;
  var list = document.getElementById('arena-list');
  var stageEl = document.getElementById('arena-stage');
  var tabsEl = document.getElementById('arena-tabs');
  var daysEl = document.getElementById('arena-days');
  var searchEl = document.getElementById('arena-search');
  var gamesEl = document.getElementById('arena-games');
  var gblock = root.querySelector('[data-tl-gblock]');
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
  var stage = [];
  var initial = null;
  try { initial = JSON.parse(document.getElementById('arena-initial').textContent); } catch (e) { /* the first fetch fills in */ }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function icon(name) { return '<svg class="tl-i" aria-hidden="true"><use href="#' + name + '"/></svg>'; }
  function ymd(d) { return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); }
  function when(iso) { var d = new Date(iso); return isNaN(d) ? null : d; }

  /* ── Pieces ───────────────────────────────────────────── */
  function stateOf(m, tab) {
    if (m.is_live) return 'live';
    if (m.result_state_label === 'Awaiting Result' || m.result_state_label === 'Staff Review') return 'wait';
    return tab === 'results' || m.result_state_label === 'Completed' ? 'done' : 'soon';
  }
  function dayLabel(d) {
    var t = new Date(); t.setHours(0, 0, 0, 0);
    var diff = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()) - t) / 864e5);
    if (diff === 0) return 'Today';
    if (diff === 1) return 'Tomorrow';
    if (diff === -1) return 'Yesterday';
    return d.toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'short' });
  }
  function clock(d) { return d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }); }
  function mark(m) {
    return '<span class="tl-logo" style="--gc:' + esc(m.game_rgb) + '">' +
      (m.game_icon_url ? '<img src="' + esc(m.game_icon_url) + '" alt="" loading="lazy">' : icon(m.game_glyph || 'gl-pad')) + '</span>';
  }
  function chip(m, s) {
    var d = when(m.scheduled_time);
    if (s === 'live') return '<span class="ar-chip" data-s="live"><span class="tl-live" aria-hidden="true"></span><span class="tl-sr">Live now</span></span>';
    if (s === 'wait') return '<span class="ar-chip" data-s="wait" title="Waiting on the result">' + icon('hm-clock') + '<span class="tl-sr">Waiting on the result</span></span>';
    if (s === 'done') return '<span class="ar-chip" data-s="done">' + icon('hm-check') + (d ? esc(d.toLocaleDateString([], { month: 'short', day: 'numeric' })) : '') + '</span>';
    return d ? '' : '<span class="ar-chip" data-s="soon">' + icon('hm-clock') + 'TBC</span>'; // the time itself sits between the teams
  }
  function crest(name, logo) {
    var ini = esc((name || '?').replace(/[^A-Za-z0-9]/g, '').slice(0, 2).toUpperCase());
    return '<span class="ar-crest">' + (logo ? '<img src="' + esc(logo) + '" alt="" loading="lazy">' : ini) + '</span>';
  }
  function side(name, logo, cls) {
    return '<div class="ar-side ' + (cls || '') + '">' + crest(name, logo) + '<b>' + esc(name) + '</b></div>';
  }
  function mid(m, s) {
    var d = when(m.scheduled_time);
    if (s === 'soon') return '<div class="ar-mid"><div class="ar-time">' + (d ? esc(clock(d)) : 'TBC') + (d ? '<small>' + esc(dayLabel(d)) + '</small>' : '') + '</div></div>';
    var a = m.score_a, b = m.score_b;
    var decided = s === 'done' && a != null && b != null && a !== b;
    return '<div class="ar-mid"><div class="ar-score"><span class="' + (decided && a < b ? 'is-lose' : '') + '">' + (a == null ? '–' : esc(a)) + '</span><i></i><span class="' + (decided && b < a ? 'is-lose' : '') + '">' + (b == null ? '–' : esc(b)) + '</span></div></div>';
  }
  function tags(m) {
    var t = [];
    if (m.bo_label) t.push(m.bo_label);
    if (m.map) t.push('<svg class="tl-i" aria-hidden="true"><use href="#hm-target"/></svg>' + esc(m.map));
    return t.map(function (x) { return '<span class="ar-tag">' + (x.indexOf('<') === 0 ? x : esc(x)) + '</span>'; }).join('');
  }
  function context(m) {
    var bits = [m.tournament_name];
    if (m.round_number) bits.push('Round ' + m.round_number);
    else if (m.details) bits.push(m.details);
    return bits.filter(Boolean).join(' · ');
  }
  function streamBtn(m, label) {
    var src = m.embed_url || m.stream_url;
    if (!src) return '';
    return '<button type="button" class="ar-play" data-arena-open-stream data-stream-title="' + esc(m.team_a + ' vs ' + m.team_b) + '" data-stream-embed="' + esc(src) + '" data-raw-url="' + esc(m.stream_url || src) + '">' + icon('hm-play') + label + '</button>';
  }

  /* ── Feed card ────────────────────────────────────────── */
  function card(m, tab, i) {
    var s = stateOf(m, tab);
    var lobby = m.family === 'br';
    var decided = s === 'done' && m.score_a != null && m.score_b != null && m.score_a !== m.score_b;
    var body = lobby
      ? '<div class="ar-m__vs">' + mark(m) + '<div class="ar-lobby"><b>' + esc(m.details || 'Lobby') + '</b><span>' + esc([m.map, m.bo_label, m.game_name].filter(Boolean)[0] || '') + '</span></div></div>'
      : '<div class="ar-m__vs">' + side(m.team_a, m.team_a_logo, decided && m.score_a < m.score_b ? 'is-lose' : '') + mid(m, s) + side(m.team_b, m.team_b_logo, decided && m.score_b < m.score_a ? 'is-lose' : '') + '</div>';
    var play = s !== 'done' ? streamBtn(m, s === 'live' ? 'Watch' : 'Stream') : '';
    var foot = (lobby ? '' : tags(m)) + play;
    return '<article class="ar-m' + (lobby ? ' ar-m--lobby' : '') + '" data-s="' + s + '" data-f="' + esc(m.family || 'vs') + '" style="--gc:' + esc(m.game_rgb) + ';--i:' + Math.min(i, 12) + '">' +
      '<a class="ar-m__go" href="' + esc(m.match_url || '#') + '" aria-label="' + esc(m.team_a + ' versus ' + m.team_b + ', open the match') + '"></a>' +
      '<div class="ar-m__top">' + (lobby ? '' : mark(m)) + '<span class="ar-m__ctx">' + esc(context(m)) + '</span>' + chip(m, s) + '</div>' +
      body + (foot ? '<div class="ar-m__foot">' + foot + '</div>' : '') + '</article>';
  }

  /* ── On-air stage ─────────────────────────────────────── */
  function featured(m) {
    var lobby = m.family === 'br';
    var open = '<a class="tl-btn" href="' + esc(m.match_url || '#') + '">' + (lobby ? 'Open the lobby' : 'Match Center') + icon('hm-arrow-right') + '</a>';
    var play = streamBtn(m, 'Watch live').replace('class="ar-play"', 'class="tl-btn tl-btn--gold"');
    var body = lobby
      ? '<div class="ar-lobbyhero">' + mark(m) + '<b>' + esc(m.details || 'Lobby') + '</b><span>' + esc([m.map, m.game_name].filter(Boolean).join(' · ')) + '</span></div>'
      : '<div class="ar-feat__vs">' + side(m.team_a, m.team_a_logo) + mid(m, 'live') + side(m.team_b, m.team_b_logo) + '</div>';
    return '<article class="ar-feat" style="--gc:' + esc(m.game_rgb) + (m.thumbnail_url ? ';--art:url(\'' + esc(m.thumbnail_url) + '\')' : '') + '">' +
      '<div class="ar-feat__top">' + mark(m) + '<span>' + esc(context(m)) + '</span>' + chip(m, 'live') + '</div>' + body +
      '<div class="ar-feat__cta">' + play + open + '</div></article>';
  }
  function mini(m) {
    var lobby = m.family === 'br';
    return '<article class="ar-mini" style="--gc:' + esc(m.game_rgb) + '">' + mark(m) +
      '<span class="ar-mini__t"><span>' + esc(lobby ? (m.details || 'Lobby') : m.team_a + ' vs ' + m.team_b) + '</span><small>' + esc(m.tournament_name) + '</small></span>' +
      (lobby ? '<span class="tl-live" aria-hidden="true"></span>' : '<b class="ar-mini__s">' + esc(m.score_a == null ? 0 : m.score_a) + ' – ' + esc(m.score_b == null ? 0 : m.score_b) + '</b>') +
      '<a href="' + esc(m.match_url || '#') + '" aria-label="Open ' + esc(m.team_a + ' versus ' + m.team_b) + '"></a></article>';
  }
  function renderStage() {
    if (!stage.length) { stageEl.hidden = true; stageEl.innerHTML = ''; return; }
    stageEl.hidden = false;
    if (state.tab !== 'live') {
      stageEl.innerHTML = '<button type="button" class="ar-onair" data-go="live"><span class="tl-live" aria-hidden="true"></span><span>' + stage.length + (stage.length > 1 ? ' matches are' : ' match is') + ' live right now</span><span>Watch' + icon('hm-arrow-right') + '</span></button>';
      return;
    }
    stageEl.innerHTML = featured(stage[0]) + (stage.length > 1 ? '<div class="ar-minis">' + stage.slice(1).map(mini).join('') + '</div>' : '');
  }

  /* ── Feed ─────────────────────────────────────────────── */
  function empty(tab, data) {
    var t = {
      live: ['Nothing live right now', 'Check the fixtures to see what is coming up.'],
      upcoming: ['No fixtures found', state.date ? 'Nothing is scheduled for that day.' : 'New fixtures show up here once they are scheduled.'],
      results: ['No results yet', 'Finished matches will show up here.'],
    }[tab];
    var cta = '';
    if (tab === 'live') cta = '<button type="button" data-go="upcoming">See fixtures</button>';
    else if (tab === 'upcoming' && state.date && data && data.has_results_for_date) cta = '<button type="button" data-go="results">See that day’s results</button>';
    else if (state.date) cta = '<button type="button" data-clear-date>Show all days</button>';
    return '<div class="ar-empty">' + icon(tab === 'live' ? 'hm-gamepad-2' : tab === 'upcoming' ? 'hm-calendar-days' : 'hm-trophy') + '<h2>' + t[0] + '</h2><p>' + t[1] + '</p>' + cta + '</div>';
  }
  function flatten(groups) {
    var all = [];
    groups.forEach(function (g) { (g.list || []).forEach(function (m) { all.push(m); }); });
    return all;
  }
  function render(groups, data) {
    data = data || {};
    var tab = state.tab;
    var all = flatten(groups);
    var live = all.filter(function (m) { return m.is_live; });
    if (tab === 'live') {
      setLive(live.length);
      var onStage = {};
      stage.forEach(function (m) { onStage[m.match_url] = 1; });
      all = all.filter(function (m) { return !onStage[m.match_url]; });
    }
    var note = tab === 'results' && data.results_is_fallback ? '<p class="ar-note">Nothing on that day. Showing the latest results instead.</p>' : '';
    if (!all.length) {
      list.innerHTML = note + (tab === 'live' && stage.length ? '' : empty(tab, data));
      return;
    }
    if (tab !== 'live') {
      var dir = tab === 'results' ? -1 : 1;
      all.sort(function (a, b) { return dir * ((when(a.scheduled_time) || 0) - (when(b.scheduled_time) || 0)); });
    }
    var html = note, last = '', n = 0;
    all.forEach(function (m, i) {
      if (tab !== 'live' && !state.date) {
        var d = when(m.scheduled_time);
        var label = d ? dayLabel(d) : 'To be confirmed';
        if (label !== last) { html += '<h2 class="ar-dh">' + esc(label) + '</h2>'; last = label; }
      }
      html += card(m, tab, i); n++;
    });
    list.innerHTML = html;
  }
  function setLive(n) {
    var pill = document.getElementById('arena-live-pill');
    if (!pill) return;
    document.getElementById('arena-live-count').textContent = n;
    pill.hidden = !n;
  }

  /* ── Controls ─────────────────────────────────────────── */
  function syncGames() {
    var name = 'All games', rgb = '226, 183, 97', ic = icon('hm-layout-grid');
    gamesEl.querySelectorAll('[data-game]').forEach(function (a) {
      var on = a.dataset.game === state.game;
      a.classList.toggle('is-on', on);
      if (on) { name = a.querySelector('span:last-child').textContent; rgb = a.style.getPropertyValue('--gc'); ic = a.querySelector('.tl-logo').innerHTML; }
    });
    var logo = document.getElementById('arena-gsel-logo');
    logo.style.setProperty('--gc', rgb); logo.innerHTML = ic;
    document.getElementById('arena-gsel-name').textContent = name;
    root.style.setProperty('--aura', rgb);
  }
  function syncTabs() {
    tabsEl.querySelectorAll('[data-tab]').forEach(function (b) { b.setAttribute('aria-selected', String(b.dataset.tab === state.tab)); });
    var rail = document.getElementById('arena-streams');
    if (rail) {
      var shown = 0;
      rail.querySelectorAll('.ar-stream').forEach(function (c) { c.hidden = !!state.game && c.dataset.game !== state.game; if (!c.hidden) shown++; });
      rail.hidden = !shown;
    }
    syncGames();
    renderDays();
  }
  function renderDays() {
    if (state.tab === 'live') { daysEl.hidden = true; return; }
    daysEl.hidden = false;
    var h = '<button type="button" class="ar-day ar-day--wide" data-date="" aria-pressed="' + (!state.date) + '">' + (state.tab === 'results' ? 'Latest' : 'All days') + '</button>';
    var start = new Date(); start.setHours(0, 0, 0, 0);
    var dir = state.tab === 'results' ? -1 : 1;
    for (var i = 0; i < 14; i++) {
      var d = new Date(start); d.setDate(d.getDate() + dir * i);
      var key = ymd(d);
      h += '<button type="button" class="ar-day" data-date="' + key + '" aria-pressed="' + (key === state.date) + '"' + (state.dates && state.dates.has(key) ? ' data-has' : '') + '>' +
        '<span>' + (i === 0 ? 'Today' : d.toLocaleDateString([], { weekday: 'short' })) + '</span><b>' + d.getDate() + '</b></button>';
    }
    h += '<label class="ar-day ar-day--pick" aria-label="Pick a date">' + icon('hm-calendar-days') + '<input type="date" data-pick value="' + esc(state.date) + '"></label>';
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
        stage = Array.isArray(data.stage) ? data.stage : [];
        if (Array.isArray(data.match_dates)) state.dates = new Set(data.match_dates);
        renderStage();
        render(Array.isArray(data.groups) ? data.groups : [], data);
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
  function go(patch) { Object.assign(state, patch); syncTabs(); closeSheet(); load({ skeleton: true }); }

  function closeSheet() { if (gblock) gblock.classList.remove('is-open'); root.classList.remove('is-sheet'); document.documentElement.style.overflow = ''; }
  root.addEventListener('click', function (e) {
    if (e.target.closest('[data-tl-gopen]')) { gblock.classList.add('is-open'); root.classList.add('is-sheet'); document.documentElement.style.overflow = 'hidden'; }
    else if (e.target.closest('[data-tl-gclose]')) closeSheet();
  });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') closeSheet(); });
  tabsEl.addEventListener('click', function (e) { var b = e.target.closest('[data-tab]'); if (!b) return; e.preventDefault(); if (b.dataset.tab !== state.tab) go({ tab: b.dataset.tab, date: '' }); });
  gamesEl.addEventListener('click', function (e) { var b = e.target.closest('[data-game]'); if (!b) return; e.preventDefault(); if (b.dataset.game !== state.game) go({ game: b.dataset.game }); else closeSheet(); });
  daysEl.addEventListener('click', function (e) { var b = e.target.closest('button[data-date]'); if (b) go({ date: b.dataset.date }); });
  daysEl.addEventListener('change', function (e) { if (e.target.matches('[data-pick]') && e.target.value) go({ date: e.target.value }); });
  root.addEventListener('click', function (e) {
    var b = e.target.closest('[data-go],[data-clear-date]');
    if (!b) return;
    if (b.hasAttribute('data-clear-date')) go({ date: '' }); else go({ tab: b.dataset.go, date: '' });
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
  if (initial && Array.isArray(initial.groups)) {
    stage = Array.isArray(initial.stage) ? initial.stage : [];
    renderStage();
    if (initial.groups.length || stage.length) render(initial.groups, {});
    else list.innerHTML = '<div class="ar-sk"></div><div class="ar-sk"></div><div class="ar-sk"></div>';
  } else list.innerHTML = '<div class="ar-sk"></div><div class="ar-sk"></div><div class="ar-sk"></div>';
  load({ loud: false });
})();
