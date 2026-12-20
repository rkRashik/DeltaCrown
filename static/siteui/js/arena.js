/* Arena: a scoreboard for every tournament. One day at a time, what is on air first, then matches grouped by
   tournament, then clips. Day, game, search and status all change in place from /arena/data/; swiping the feed
   moves a day. Streams and clips play right where they are (no popup). Layout, favourite games and teams are kept on
   this device. Each game brings its own colour (--gc). */
(function () {
  'use strict';
  var root = document.getElementById('arena');
  if (!root) return;
  var el = {
    days: document.getElementById('arena-days'), air: document.getElementById('arena-air'), feed: document.getElementById('arena-feed'),
    seg: document.getElementById('arena-seg'), games: document.getElementById('arena-games'), qs: root.querySelectorAll('[data-ar-q]'),
    clips: document.getElementById('arena-clips'), cliplist: document.getElementById('arena-cliplist'), date: document.getElementById('arena-date'),
    pill: document.getElementById('arena-live-pill'), pillN: document.getElementById('arena-live-count'),
  };
  var gblock = root.querySelector('[data-tl-gblock]');
  var params = new URLSearchParams(location.search);
  var FILTERS = ['all', 'live', 'done', 'soon', 'clips'];
  var state = {
    f: FILTERS.indexOf(params.get('show')) > -1 ? params.get('show') : 'all',
    game: params.get('game') || root.dataset.game || '',
    q: params.get('q') || root.dataset.q || '',
    date: params.get('date') || root.dataset.date || '',
  };
  var prefs = { layout: 'center', games: [], teams: [], only: false };
  try { Object.assign(prefs, JSON.parse(localStorage.getItem('ol-arena') || '{}')); } catch (e) { /* private mode: defaults */ }
  function savePrefs() { try { localStorage.setItem('ol-arena', JSON.stringify(prefs)); } catch (e) { /* not saved */ } }
  var data = null, seq = 0, firstPaint = true;
  try { data = JSON.parse(document.getElementById('arena-initial').textContent); } catch (e) { /* the first fetch fills in */ }

  /* ── Small helpers ────────────────────────────────────── */
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; });
  }
  function icon(name) { return '<svg class="tl-i" aria-hidden="true"><use href="#' + name + '"/></svg>'; }
  function ymd(d) { return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); }
  function dayOf(key) { var p = key.split('-'); return new Date(+p[0], +p[1] - 1, +p[2]); }
  function addDays(key, n) { var d = dayOf(key); d.setDate(d.getDate() + n); return ymd(d); }
  function when(iso) { var d = iso ? new Date(iso) : null; return d && !isNaN(d) ? d : null; }
  function clock(d) { return d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }); }
  function clockParts(d) { var m = clock(d).match(/^(.*?)\s*([AaPp]\.?[Mm]\.?)$/); return m ? '<b>' + esc(m[1]) + '</b><small>' + esc(m[2].toUpperCase().replace(/\./g, '')) + '</small>' : '<b>' + esc(clock(d)) + '</b>'; }
  function today() { return (data && data.today) || ymd(new Date()); }
  function dayName(key) {
    var t = today();
    if (key === t) return 'Today';
    if (key === addDays(t, 1)) return 'Tomorrow';
    if (key === addDays(t, -1)) return 'Yesterday';
    return dayOf(key).toLocaleDateString([], { weekday: 'long' });
  }
  function initials(name) { return esc((name || '?').replace(/[^A-Za-z0-9]/g, '').slice(0, 2).toUpperCase()); }
  function crest(name, logo, cls) { return '<span class="ar-crest ' + (cls || '') + '">' + (logo ? '<img src="' + esc(logo) + '" alt="" loading="lazy">' : initials(name)) + '</span>'; }
  function gameMark(m) {
    return '<span class="tl-logo" style="--gc:' + esc(m.game_rgb) + '">' + (m.game_icon_url ? '<img src="' + esc(m.game_icon_url) + '" alt="" loading="lazy">' : icon(m.game_glyph || 'gl-pad')) + '</span>';
  }
  function isFav(m) { return prefs.teams.indexOf(m.team_a) > -1 || prefs.teams.indexOf(m.team_b) > -1; }
  function favGame(slug) { return prefs.games.indexOf(slug) > -1; }
  function tournamentUrl(m) { return (m.match_url || '').split('/matches/')[0] + '/'; }
  function playable(m) { return m.state === 'live' ? (m.embed_url || m.stream_url) : (m.media_embed || m.media_raw); }

  /* ── Day strip ────────────────────────────────────────── */
  function renderDays() {
    var counts = (data && data.days) || {}, h = '';
    for (var i = -3; i <= 3; i++) {
      var key = addDays(state.date, i), d = dayOf(key), c = counts[key];
      h += '<button type="button" class="ar-day" data-date="' + key + '" aria-pressed="' + (key === state.date) + '"' + (c && c.live ? ' data-live' : c && c.n ? ' data-has' : '') + '>' +
        '<span>' + (key === today() ? 'Today' : d.toLocaleDateString([], { weekday: 'short' })) + '</span><b>' + d.getDate() + '</b></button>';
    }
    el.days.innerHTML = h;
    el.date.value = state.date;
  }

  /* ── On air ───────────────────────────────────────────── */
  function playBtn(m, label, cls) {
    var src = playable(m);
    if (!src) return '';
    var raw = m.state === 'live' ? m.stream_url : m.media_raw;
    return '<button type="button" class="' + (cls || 'ar-pb') + '" data-play data-embed="' + esc(src) + '" data-raw="' + esc(raw || src) + '" data-title="' + esc(m.team_a + ' vs ' + m.team_b) + '" data-match="' + esc(m.match_url || '') + '" aria-label="' + esc(label) + '">' + icon(m.state === 'live' ? 'hm-radio' : 'hm-play') + '</button>';
  }
  function airMatch(m) {
    var lobby = m.family === 'br';
    var center = lobby
      ? '<div class="ar-oa__lobby">' + gameMark(m) + '<b>' + esc(m.details || 'Lobby') + '</b></div>'
      : '<div class="ar-oa__vs">' + '<div class="ar-oa__t">' + crest(m.team_a, m.team_a_logo) + '<b>' + esc(m.team_a) + '</b></div>' +
        '<div class="ar-oa__s"><b>' + esc(m.score_a == null ? 0 : m.score_a) + '</b><i></i><b>' + esc(m.score_b == null ? 0 : m.score_b) + '</b></div>' +
        '<div class="ar-oa__t">' + crest(m.team_b, m.team_b_logo) + '<b>' + esc(m.team_b) + '</b></div></div>';
    return '<article class="ar-oa" style="--gc:' + esc(m.game_rgb) + (m.thumbnail_url ? ';--art:url(\'' + esc(m.thumbnail_url) + '\')' : '') + '">' +
      '<a class="ar-oa__go" href="' + esc(m.match_url || '#') + '" aria-label="' + esc(m.team_a + ' versus ' + m.team_b + ', open the match') + '"></a>' +
      '<div class="ar-oa__top">' + gameMark(m) + '<span>' + esc(m.tournament_name) + '</span><i class="ar-live"><span class="tl-live" aria-hidden="true"></span></i></div>' +
      center + playBtn(m, 'Watch live', 'ar-pb ar-pb--big') + '</article>';
  }
  function airStream(s) {
    return '<article class="ar-oa ar-oa--stream" style="--gc:226, 183, 97' + (s.thumbnail_url ? ';--art:url(\'' + esc(s.thumbnail_url) + '\')' : '') + '">' +
      '<div class="ar-oa__top"><span class="tl-logo">' + icon('hm-radio') + '</span><span>' + esc(s.channel_name || s.platform || 'Live') + '</span><i class="ar-live"><span class="tl-live" aria-hidden="true"></span>' + (s.viewers_label ? '<em>' + esc(s.viewers_label.replace(/ watching/i, '')) + '</em>' : '') + '</i></div>' +
      '<div class="ar-oa__cap"><b>' + esc(s.title) + '</b></div>' +
      '<button type="button" class="ar-pb ar-pb--big" data-play data-embed="' + esc(s.embed_url || s.stream_url) + '" data-raw="' + esc(s.stream_url || s.embed_url) + '" data-title="' + esc(s.title) + '" data-match="' + esc(s.target_url || '') + '" aria-label="Watch live">' + icon('hm-radio') + '</button></article>';
  }
  function renderAir() {
    var cards = ((data && data.live) || []).filter(function (m) { return m.state === 'live'; }).map(airMatch);
    ((data && data.streams) || []).filter(function (s) { return s.source !== 'match' && (s.embed_url || s.stream_url); }).forEach(function (s) { cards.push(airStream(s)); });
    el.air.hidden = !cards.length || state.f === 'clips' || state.f === 'done' || state.f === 'soon';
    el.air.innerHTML = cards.length ? '<h2 class="ar-h"><span class="tl-live" aria-hidden="true"></span>On air</h2><div class="ar-air__row">' + cards.join('') + '</div>' : '';
  }

  /* ── Match rows ───────────────────────────────────────── */
  function stamp(m) {
    var d = when(m.scheduled_time);
    if (m.state === 'live') return '<span class="ar-t" data-s="live"><span class="tl-live" aria-hidden="true"></span><span class="tl-sr">Live now</span></span>';
    if (m.state === 'wait') return '<span class="ar-t" data-s="wait" title="Waiting on the result">' + icon('hm-clock') + '<span class="tl-sr">Waiting on the result</span></span>';
    if (m.state === 'done') return '<span class="ar-t" data-s="done">' + icon('hm-check') + (d ? '<small>' + esc(clock(d).replace(/\s?([AP])M$/i, '$1').toLowerCase()) + '</small>' : '') + '</span>';
    return '<span class="ar-t" data-s="soon">' + (d ? clockParts(d) : '<b>TBC</b>') + '</span>';
  }
  function dot(m) {
    if (m.state === 'live') return '<span class="ar-d" data-s="live"><span class="tl-live" aria-hidden="true"></span><span class="tl-sr">Live now</span></span>';
    if (m.state === 'wait') return '<span class="ar-d" data-s="wait" title="Waiting on the result">' + icon('hm-clock') + '<span class="tl-sr">Waiting on the result</span></span>';
    if (m.state === 'done') return '<span class="ar-d" data-s="done">' + icon('hm-check') + '<span class="tl-sr">Finished</span></span>';
    return '<span class="ar-d" data-s="soon"><i></i><span class="tl-sr">Coming up</span></span>';
  }
  function rowCentre(m, i) {
    var a = m.score_a, b = m.score_b, played = m.state !== 'soon' && a != null && b != null;
    var decided = m.state === 'done' && played && a !== b, d = when(m.scheduled_time);
    var mid = played
      ? '<span class="ar-mid' + (m.state === 'live' ? ' is-live' : '') + '"><b class="' + (decided && a < b ? 'is-lose' : '') + '">' + esc(a) + '</b><i></i><b class="' + (decided && b < a ? 'is-lose' : '') + '">' + esc(b) + '</b></span>'
      : '<span class="ar-mid ar-mid--t">' + (d ? clockParts(d) : '<b>TBC</b>') + '</span>';
    var cls = function (mine, other) { return (prefs.teams.indexOf(mine) > -1 ? ' is-fav' : '') + (decided && other ? ' is-lose' : ''); };
    var watch = playBtn(m, m.state === 'live' ? 'Watch live' : m.media_kind === 'replay' ? 'Watch the replay' : 'Watch the highlights', m.state === 'live' ? 'ar-pb ar-pb--live' : 'ar-pb');
    return '<div class="ar-r ar-r--c" data-s="' + m.state + '" style="--i:' + Math.min(i, 10) + '">' +
      '<a class="ar-r__go" href="' + esc(m.match_url || '#') + '" aria-label="' + esc(m.team_a + ' versus ' + m.team_b + ', open the match') + '"></a>' +
      dot(m) + '<span class="ar-ts ar-ts--a' + cls(m.team_a, a < b) + '"><b>' + esc(m.team_a) + '</b>' + crest(m.team_a, m.team_a_logo) + '</span>' + mid +
      '<span class="ar-ts ar-ts--b' + cls(m.team_b, b < a) + '">' + crest(m.team_b, m.team_b_logo) + '<b>' + esc(m.team_b) + '</b></span><span class="ar-w">' + watch + '</span></div>';
  }
  function row(m, i) {
    var lobby = m.family === 'br';
    if (!lobby && prefs.layout === 'center') return rowCentre(m, i);
    var a = m.score_a, b = m.score_b, played = m.state !== 'soon' && a != null && b != null;
    var decided = m.state === 'done' && played && a !== b;
    var teams = lobby
      ? '<span class="ar-lobby">' + gameMark(m) + '<span><b>' + esc(m.details || 'Lobby') + '</b><small>' + esc([m.map, m.game_name].filter(Boolean).join(' · ')) + '</small></span></span>'
      : '<span class="ar-tm' + (decided && a > b ? ' is-win' : decided ? ' is-lose' : '') + (prefs.teams.indexOf(m.team_a) > -1 ? ' is-fav' : '') + '">' + crest(m.team_a, m.team_a_logo) + '<b>' + esc(m.team_a) + '</b></span>' +
        '<span class="ar-tm' + (decided && b > a ? ' is-win' : decided ? ' is-lose' : '') + (prefs.teams.indexOf(m.team_b) > -1 ? ' is-fav' : '') + '">' + crest(m.team_b, m.team_b_logo) + '<b>' + esc(m.team_b) + '</b></span>';
    var score = !lobby && played
      ? '<span class="ar-sc' + (m.state === 'live' ? ' is-live' : '') + '"><b class="' + (decided && a < b ? 'is-lose' : '') + '">' + esc(a) + '</b><b class="' + (decided && b < a ? 'is-lose' : '') + '">' + esc(b) + '</b></span>'
      : '<span class="ar-sc"></span>';
    var watch = playBtn(m, m.state === 'live' ? 'Watch live' : m.media_kind === 'replay' ? 'Watch the replay' : 'Watch the highlights', m.state === 'live' ? 'ar-pb ar-pb--live' : 'ar-pb');
    return '<div class="ar-r' + (isFav(m) ? ' is-fav' : '') + '" data-s="' + m.state + '" style="--i:' + Math.min(i, 10) + '">' +
      '<a class="ar-r__go" href="' + esc(m.match_url || '#') + '" aria-label="' + esc(m.team_a + ' versus ' + m.team_b + ', open the match') + '"></a>' +
      stamp(m) + '<span class="ar-tms">' + teams + '</span>' + score + '<span class="ar-w">' + watch + '</span></div>';
  }
  function group(g) {
    return '<section class="ar-g" style="--gc:' + esc(g.game_rgb) + '">' +
      '<a class="ar-gh" href="' + esc(tournamentUrl(g.matches[0])) + '"><span class="tl-logo">' + (g.game_icon_url ? '<img src="' + esc(g.game_icon_url) + '" alt="" loading="lazy">' : icon(g.game_glyph || 'gl-pad')) + '</span>' +
      '<span class="ar-gh__t"><b>' + esc(g.tournament_name) + '</b><small>' + esc(g.game_name) + '</small></span>' + icon('hm-chevron-right') + '</a>' +
      g.matches.map(row).join('') + '</section>';
  }

  /* ── Clips ────────────────────────────────────────────── */
  function clip(c, big) {
    return '<button type="button" class="ar-c' + (big ? ' ar-c--big' : '') + '" data-play data-embed="' + esc(c.embed_url || c.watch_url) + '" data-raw="' + esc(c.watch_url) + '" data-title="' + esc(c.title) + '" data-match="' + esc(c.match_url) + '" style="--gc:' + esc(c.game_rgb) + '">' +
      '<span class="ar-c__t">' + (c.thumbnail_url ? '<img src="' + esc(c.thumbnail_url) + '" alt="" loading="lazy">' : '') + '<span class="ar-c__p">' + icon('hm-play') + '</span>' +
      '<span class="ar-c__k" data-k="' + esc(c.kind) + '">' + icon(c.kind === 'replay' ? 'hm-radio' : 'hm-sparkles') + '</span>' + (c.duration_label ? '<em>' + esc(c.duration_label) + '</em>' : '') + '</span>' +
      '<span class="ar-c__b"><b>' + esc(c.title) + '</b><small>' + esc(c.subtitle) + '</small></span></button>';
  }
  function renderClips() {
    var media = (data && data.media) || [];
    el.clips.hidden = !media.length || state.f === 'clips';
    el.cliplist.innerHTML = media.slice(0, 4).map(function (c) { return clip(c); }).join('');
  }

  /* ── Feed ─────────────────────────────────────────────── */
  function matchesOf(g) {
    var picked = prefs.games.length || prefs.teams.length;
    return g.matches.filter(function (m) {
      if (prefs.only && picked && !favGame(m.game_slug) && !isFav(m)) return false;
      if (state.f === 'live') return m.state === 'live';
      if (state.f === 'done') return m.state === 'done' || m.state === 'wait';
      if (state.f === 'soon') return m.state === 'soon';
      return true;
    });
  }
  function counts() {
    var c = { all: 0, live: 0, done: 0, soon: 0, clips: ((data && data.media) || []).length };
    ((data && data.groups) || []).forEach(function (g) { g.matches.forEach(function (m) {
      c.all++;
      if (m.state === 'live') c.live++; else if (m.state === 'soon') c.soon++; else c.done++;
    }); });
    return c;
  }
  function empty(c) {
    var t = today(), near = null, best = 1e9;
    Object.keys((data && data.days) || {}).forEach(function (k) {
      var n = data.days[k].n, gap = Math.abs((dayOf(k) - dayOf(state.date)) / 864e5);
      if (n && k !== state.date && gap < best) { best = gap; near = k; }
    });
    var msg = state.f === 'live' ? 'Nothing is live right now' : state.f === 'done' ? 'No results on this day' : state.f === 'soon' ? 'Nothing coming up on this day' : 'No matches on this day';
    var cta = near ? '<button type="button" data-date="' + near + '">' + icon('hm-calendar-days') + (near === t ? 'Back to today' : 'Jump to ' + dayOf(near).toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' })) + '</button>' : '';
    if (state.f !== 'all' && c.all) cta = '<button type="button" data-show="all">' + icon('hm-layout-grid') + 'Show everything on this day</button>';
    return '<div class="ar-empty">' + icon(state.f === 'live' ? 'hm-gamepad-2' : 'hm-trophy') + '<h2>' + msg + '</h2>' + cta + '</div>';
  }
  function renderFeed() {
    var c = counts();
    el.seg.querySelectorAll('[data-f]').forEach(function (a) {
      a.classList.toggle('is-on', a.dataset.f === state.f);
      a.setAttribute('aria-selected', String(a.dataset.f === state.f));
      var n = el.seg.querySelector('[data-n="' + a.dataset.f + '"]'); n.textContent = c[a.dataset.f] || '';
    });
    var live = ((data && data.live) || []).filter(function (m) { return m.state === 'live'; }).length;
    el.pillN.textContent = live; el.pill.hidden = !live;
    var html;
    if (state.f === 'clips') {
      var media = (data && data.media) || [];
      html = media.length ? '<div class="ar-cgrid">' + media.map(function (x) { return clip(x, true); }).join('') + '</div>' : '<div class="ar-empty">' + icon('hm-play') + '<h2>No highlights yet</h2></div>';
    } else {
      var rank = function (x) { return x.ms.some(isFav) ? 0 : favGame(x.g.game_slug) ? 1 : 2; };
      var groups = ((data && data.groups) || []).map(function (g) { return { g: g, ms: matchesOf(g) }; }).filter(function (x) { return x.ms.length; })
        .map(function (x, i) { x.i = i; return x; }).sort(function (a, b) { return rank(a) - rank(b) || a.i - b.i; });
      html = groups.length
        ? '<h2 class="ar-dh">' + esc(dayName(state.date)) + '<small>' + esc(dayOf(state.date).toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' })) + '</small></h2>' +
          groups.map(function (x) { return group(Object.assign({}, x.g, { matches: x.ms })); }).join('')
        : empty(c);
    }
    el.feed.innerHTML = html;
    if (firstPaint) firstPaint = false; else el.feed.classList.remove('is-swap');
  }
  function paint() {
    renderDays(); renderAir(); renderFeed(); renderClips(); syncGames();
  }

  /* ── Controls ─────────────────────────────────────────── */
  function syncGames() {
    var name = 'All games', rgb = '226, 183, 97', ic = icon('hm-layout-grid');
    el.games.querySelectorAll('[data-game]').forEach(function (a) {
      var on = a.dataset.game === state.game;
      a.classList.toggle('is-on', on);
      if (on) { name = a.querySelector('span:last-child').textContent; rgb = a.style.getPropertyValue('--gc'); ic = a.querySelector('.tl-logo').innerHTML; }
    });
    var logo = document.getElementById('arena-gsel-logo');
    logo.style.setProperty('--gc', rgb); logo.innerHTML = ic;
    document.getElementById('arena-gsel-name').textContent = name;
    root.style.setProperty('--aura', rgb);
  }
  function load(quiet, dir) {
    var id = ++seq;
    if (!quiet) { el.feed.setAttribute('aria-busy', 'true'); root.classList.add('is-busy'); el.feed.dataset.dir = dir || ''; el.feed.classList.add('is-swap'); }
    var u = new URL(root.dataset.endpoint, location.origin);
    u.searchParams.set('date', state.date);
    if (state.game) u.searchParams.set('game', state.game);
    if (state.q) u.searchParams.set('q', state.q);
    return fetch(u, { headers: { 'X-Requested-With': 'XMLHttpRequest', Accept: 'application/json' } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) {
        if (id !== seq) return;
        data = d; paint();
        var url = new URL(location.href);
        [['date', state.date !== today() ? state.date : ''], ['game', state.game], ['q', state.q], ['show', state.f !== 'all' ? state.f : '']].forEach(function (kv) {
          if (kv[1]) url.searchParams.set(kv[0], kv[1]); else url.searchParams.delete(kv[0]);
        });
        history.replaceState(null, '', url);
      })
      .catch(function () { if (id === seq && !quiet) el.feed.innerHTML = '<div class="ar-empty">' + icon('hm-zap') + '<h2>Couldn’t load matches</h2><button type="button" data-retry>Try again</button></div>'; })
      .then(function () { if (id === seq) { el.feed.setAttribute('aria-busy', 'false'); root.classList.remove('is-busy'); } });
  }
  function go(patch, dir) { Object.assign(state, patch); if (patch.date != null || patch.game != null || patch.q != null) load(false, dir); else paint(); closeSheet(); }
  function step(n) { go({ date: addDays(state.date, n) }, n > 0 ? 'next' : 'prev'); }

  function closeSheet() { if (gblock) gblock.classList.remove('is-open'); root.classList.remove('is-sheet'); document.documentElement.style.overflow = ''; }
  root.addEventListener('click', function (e) {
    var t = e.target;
    if (t.closest('[data-tl-gopen]')) { gblock.classList.add('is-open'); root.classList.add('is-sheet'); document.documentElement.style.overflow = 'hidden'; return; }
    if (t.closest('[data-tl-gclose]')) { closeSheet(); return; }
    var seg = t.closest('#arena-seg [data-f]');
    if (seg) { e.preventDefault(); go({ f: seg.dataset.f }); history.replaceState(null, '', (function () { var u = new URL(location.href); if (state.f !== 'all') u.searchParams.set('show', state.f); else u.searchParams.delete('show'); return u; })()); return; }
    var g = t.closest('#arena-games [data-game]');
    if (g) { e.preventDefault(); if (g.dataset.game !== state.game) go({ game: g.dataset.game }); else closeSheet(); return; }
    var d = t.closest('button[data-date]');
    if (d) { go({ date: d.dataset.date, f: state.f }, d.dataset.date > state.date ? 'next' : 'prev'); return; }
    var s = t.closest('[data-step]');
    if (s) { step(+s.dataset.step); return; }
    var sh = t.closest('[data-show]');
    if (sh) { go({ f: sh.dataset.show }); return; }
    if (t.closest('[data-retry]')) load(false);
  });
  el.date.addEventListener('change', function () { if (el.date.value) go({ date: el.date.value }); });
  el.date.parentNode.addEventListener('click', function () { try { el.date.showPicker(); } catch (e) { /* older browsers use the native control */ } });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') { closeSheet(); closeSettings(); closeInline(); } });
  var timer;
  el.qs.forEach(function (input) {
    input.addEventListener('input', function () {
      el.qs.forEach(function (o) { if (o !== input) o.value = input.value; });
      clearTimeout(timer); timer = setTimeout(function () { go({ q: input.value.trim() }); }, 320);
    });
  });

  /* Swipe the feed sideways to change the day, like a pager */
  var sx = 0, sy = 0, tracking = false;
  el.feed.addEventListener('touchstart', function (e) { if (e.touches.length !== 1 || state.f === 'clips') return; sx = e.touches[0].clientX; sy = e.touches[0].clientY; tracking = true; }, { passive: true });
  el.feed.addEventListener('touchend', function (e) {
    if (!tracking) return; tracking = false;
    var dx = e.changedTouches[0].clientX - sx, dy = e.changedTouches[0].clientY - sy;
    if (Math.abs(dx) > 70 && Math.abs(dx) > Math.abs(dy) * 1.8) step(dx < 0 ? 1 : -1);
  }, { passive: true });

  function idle() { return !root.querySelector('.ar-inl'); } // never repaint under a playing video
  setInterval(function () { if (!document.hidden && idle() && state.date === today()) load(true); }, 30000);
  document.addEventListener('visibilitychange', function () { if (!document.hidden && idle()) load(true); });

  /* ── Inline player: the video plays where the button is ── */
  function embedUrl(url) {
    if (!url || url === 'None') return '';
    var u = /^https?:\/\//i.test(url) ? url : 'https://' + url, host = location.hostname;
    var yt = u.match(/(?:youtube(?:-nocookie)?\.com\/(?:[^/]+\/.+\/|(?:v|e(?:mbed)?|live|shorts)\/|.*[?&]v=)|youtu\.be\/)([^"&?/\s]{11})/i);
    if (yt) return 'https://www.youtube.com/embed/' + yt[1] + '?autoplay=1&rel=0&playsinline=1&origin=' + encodeURIComponent(location.origin);
    var tv = u.match(/twitch\.tv\/videos\/(\d+)/), tc = u.match(/twitch\.tv\/([A-Za-z0-9_]+)\/?$/);
    if (u.indexOf('player.twitch.tv') > -1) return u.indexOf('parent=') > -1 ? u : u + (u.indexOf('?') > -1 ? '&' : '?') + 'parent=' + host;
    if (tv) return 'https://player.twitch.tv/?video=' + tv[1] + '&parent=' + host + '&autoplay=true';
    if (tc) return 'https://player.twitch.tv/?channel=' + tc[1] + '&parent=' + host + '&autoplay=true';
    if (u.indexOf('facebook.com') > -1 && u.indexOf('/videos/') > -1) return 'https://www.facebook.com/plugins/video.php?href=' + encodeURIComponent(u) + '&show_text=0&autoplay=1';
    return u;
  }
  function closeInline() {
    root.querySelectorAll('.ar-inl').forEach(function (n) { n.remove(); });
    root.querySelectorAll('.is-playing').forEach(function (n) { n.classList.remove('is-playing'); });
  }
  function openInline(b) {
    var src = embedUrl(b.dataset.embed) || embedUrl(b.dataset.raw);
    if (!src) return;
    closeInline();
    var host = b.closest('.ar-oa, .ar-c, .ar-r');
    var box = document.createElement('div');
    box.className = 'ar-inl';
    box.innerHTML = '<iframe title="' + esc(b.dataset.title || 'Player') + '" src="' + esc(src) + '" referrerpolicy="origin" allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowfullscreen></iframe>' +
      '<button type="button" class="ar-inl__x" data-inl-close aria-label="Close the video">' + icon('hm-x') + '</button>';
    if (host.classList.contains('ar-r')) host.insertAdjacentElement('afterend', box);
    else (host.querySelector('.ar-c__t') || host).appendChild(box);
    host.classList.add('is-playing');
    box.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-play]');
    if (b && root.contains(b)) { e.preventDefault(); e.stopPropagation(); openInline(b); return; }
    if (e.target.closest('[data-inl-close]')) { closeInline(); }
  }, true);

  /* ── Customise: layout, favourite games and teams ─────── */
  var sheet = document.getElementById('arena-sheet'), sbox = sheet.querySelector('.ar-sh__box');
  function chips() {
    var games = [].map.call(el.games.querySelectorAll('[data-game]'), function (a) { return { slug: a.dataset.game, name: a.querySelector('span:last-child').textContent, rgb: a.style.getPropertyValue('--gc'), mark: a.querySelector('.tl-logo').innerHTML }; }).filter(function (g) { return g.slug; });
    document.getElementById('arena-fav-games').innerHTML = games.map(function (g) {
      return '<button type="button" class="ar-chip" data-fav-game="' + esc(g.slug) + '" aria-pressed="' + favGame(g.slug) + '" style="--gc:' + esc(g.rgb) + '"><span class="tl-logo">' + g.mark + '</span>' + esc(g.name) + '</button>';
    }).join('');
    var seen = {}, names = prefs.teams.slice();
    ((data && data.groups) || []).forEach(function (g) { g.matches.forEach(function (m) { [m.team_a, m.team_b].forEach(function (t) { if (t && t !== 'TBD') names.push(t); }); }); });
    names = names.filter(function (t) { return !seen[t] && (seen[t] = 1); }).slice(0, 30);
    document.getElementById('arena-fav-teams').innerHTML = names.length ? names.map(function (t) {
      return '<button type="button" class="ar-chip" data-fav-team="' + esc(t) + '" aria-pressed="' + (prefs.teams.indexOf(t) > -1) + '"><span class="ar-crest">' + initials(t) + '</span>' + esc(t) + '</button>';
    }).join('') : '<p class="ar-sh__n">Teams playing on this day show up here.</p>';
    sheet.querySelectorAll('[data-layout]').forEach(function (b) { b.setAttribute('aria-checked', String(b.dataset.layout === prefs.layout)); });
    document.getElementById('arena-only').checked = !!prefs.only;
  }
  function openSettings() { chips(); sheet.hidden = false; document.documentElement.style.overflow = 'hidden'; }
  function closeSettings() { if (sheet.hidden) return; sheet.hidden = true; document.documentElement.style.overflow = ''; }
  function toggle(list, v) { var i = list.indexOf(v); if (i > -1) list.splice(i, 1); else list.push(v); }
  document.addEventListener('click', function (e) {
    if (!root.contains(e.target)) return;
    var t = e.target;
    if (t.closest('[data-sheet-open]')) { openSettings(); return; }
    if (t.closest('[data-sheet-close]')) { closeSettings(); return; }
    var l = t.closest('[data-layout]'), g = t.closest('[data-fav-game]'), tm = t.closest('[data-fav-team]');
    if (!l && !g && !tm) return;
    if (l) prefs.layout = l.dataset.layout;
    if (g) toggle(prefs.games, g.dataset.favGame);
    if (tm) toggle(prefs.teams, tm.dataset.favTeam);
    savePrefs(); chips(); renderFeed();
  });
  document.getElementById('arena-only').addEventListener('change', function (e) { prefs.only = e.target.checked; savePrefs(); renderFeed(); });
  /* Pull the sheet down to close it */
  var py = 0;
  sbox.addEventListener('touchstart', function (e) { py = e.touches[0].clientY; sbox.style.transition = 'none'; }, { passive: true });
  sbox.addEventListener('touchmove', function (e) { var dy = e.touches[0].clientY - py; if (dy > 0 && sbox.querySelector('.ar-sh__b').scrollTop === 0) sbox.style.transform = 'translateY(' + dy + 'px)'; }, { passive: true });
  sbox.addEventListener('touchend', function (e) { var dy = e.changedTouches[0].clientY - py; sbox.style.transition = ''; sbox.style.transform = ''; if (dy > 110 && sbox.querySelector('.ar-sh__b').scrollTop === 0) closeSettings(); }, { passive: true });

  /* ── Start ────────────────────────────────────────────── */
  if (!state.date) state.date = today();
  if (data && data.groups) paint(); else load(false);
  if (data && data.day && data.day !== state.date) load(false);
})();
