/* Team HQ panels that load their own data: Training, Tryouts, Community, Discord, Activity, Trophies, and the
   "This week" and "Recent activity" cards on Overview. Calls the same /api/vnext/teams/<slug>/ endpoints the classic
   console uses; the server checks permissions again on every call. Text from the server is escaped before it is shown. */
(function () {
  'use strict';
  var H = window.HQ;
  if (!H) return;
  var $ = H.$, $$ = H.$$, can = H.root.dataset.canManage === '1';

  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function ico(n) { return '<svg class="hm-i" aria-hidden="true"><use href="#hm-' + n + '"/></svg>'; }
  function when(iso) { if (!iso) return ''; var d = new Date(iso); return isNaN(d) ? '' : d.toLocaleString(undefined, { weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }); }
  function ago(iso) {
    var d = new Date(iso); if (isNaN(d)) return '';
    var m = Math.round((Date.now() - d) / 60000);
    if (m < 1) return 'just now'; if (m < 60) return m + ' min ago';
    var h = Math.round(m / 60); if (h < 24) return h + ' h ago';
    var dd = Math.round(h / 24); if (dd < 30) return dd + ' d ago';
    return d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
  }
  function url(u) { return /^https?:\/\//i.test(u || '') ? u : '#'; }
  function chip(t, tone) { return '<span class="hq-chip' + (tone ? ' is-' + tone : '') + '">' + esc(t) + '</span>'; }
  function title(s) { s = String(s || '').toLowerCase().replace(/_/g, ' '); return s.charAt(0).toUpperCase() + s.slice(1); }
  var TONE = { OPEN: 'go', ACCEPTED: 'go', SCHEDULED: 'go', COMPLETED: '', REVIEWED: '', REJECTED: 'bad', CANCELLED: 'bad', PENDING: 'warn', REVIEWING: 'warn', OBSERVATION: 'warn', INVITED: 'warn', needs_review: 'warn', upcoming: 'go' };
  function status(s) { return chip(title(s), TONE[s] || ''); }
  function empty(icon, head, text, action) {
    return '<div class="hq-blank">' + ico(icon) + '<b>' + esc(head) + '</b>' + (text ? '<p class="hq-empty">' + esc(text) + '</p>' : '') + (action || '') + '</div>';
  }
  function panel(name) { return $('[data-hq-panel="' + name + '"]'); }
  function body(name) { var p = panel(name); return p && $('[data-p-body]', p); }
  function fail(el, err, retry) {
    if (!el) return;
    el.innerHTML = empty(err.status === 403 ? 'lock' : 'clock', err.status === 403 ? 'Not available to you' : 'Could not load this',
      err.status === 403 ? 'Your role does not include this section.' : err.message, err.status === 403 ? '' : '<button type="button" class="hq-btn" data-retry>Try again</button>');
    var b = $('[data-retry]', el); if (b) b.addEventListener('click', function () { el.innerHTML = '<p class="hq-empty">Loading…</p>'; retry(); });
  }
  function strip(cells) {
    return '<div class="hq-strip">' + cells.map(function (c) { return '<div class="hq-cell"><p class="hq-kpi__l">' + esc(c[0]) + '</p><p class="hq-kpi__v">' + esc(c[1]) + '</p>' + (c[2] ? '<p class="hq-kpi__s">' + esc(c[2]) + '</p>' : '') + '</div>'; }).join('') + '</div>';
  }
  function small(label, attrs, bad) { return '<button type="button" class="hq-btn hq-btn--sm' + (bad ? ' is-bad' : '') + '" ' + attrs + '>' + label + '</button>'; }
  function room(u) { return u ? '<a class="hq-btn hq-btn--sm" href="' + esc(u) + '">Match room</a>' : ''; }
  function card(head, inner, act) { return '<article class="hq-card"><h2>' + head + (act || '') + '</h2>' + inner + '</article>'; }
  /* Two short lines read better than one long line of dots: the time first, the details under it. */
  function meta(first, rest) { rest = rest.filter(Boolean); return '<small>' + esc(first || '') + '</small>' + (rest.length ? '<small>' + esc(rest.join(' · ')) + '</small>' : ''); }
  function rows(items, one) { return items.length ? '<ul class="hq-feed">' + items.map(one).join('') + '</ul>' : ''; }

  function acts() { var a = Array.prototype.filter.call(arguments, Boolean).join(''); return a && '<span class="hq-rowact">' + a + '</span>'; }

  /* ---------- Training (also feeds Tryouts and "This week") ---------- */
  var tdata = null, LIVE = ['OPEN', 'ACCEPTED'];
  function training(force) { if (!tdata || force) tdata = H.get('training/'); return tdata; }
  function refreshTraining() {
    tdata = null;
    ['training', 'tryouts', 'week'].forEach(function (k) { loaded[k] = false; });
    var cur = current(); if (cur) load(cur);
    loadWeek();
  }

  function renderTraining(d) {
    var el = body('training'), st = d.stats || {}, mg = d.permissions && d.permissions.can_manage_training;
    var act = $('[data-train-act]'); if (act) act.hidden = !mg;
    var mine = d.scrims || [], open = d.open_scrims || [];
    var scrim = rows(mine, function (s) {
      return '<li><span class="hq-dot is-' + (s.status === 'OPEN' ? 'go' : 'off') + '"></span><span class="hq-feed__t"><b>' + esc(s.title || 'Scrim') + '</b>' +
        meta(when(s.scheduled_at), [s.format, s.server_region, s.accepted_team_name ? 'vs ' + s.accepted_team_name : '']) + '</span>' + status(s.status) + acts(room(s.match_room_url), mg && LIVE.indexOf(s.status) > -1 && small('Cancel', 'data-cancel="scrims/' + s.id + '"', true)) + '</li>';
    });
    var openList = rows(open, function (s) {
      return '<li><span class="hq-dot is-go"></span><span class="hq-feed__t"><b>' + esc(s.requesting_team_name) + '</b>' + meta(when(s.scheduled_at), [s.format, s.server_region]) + '</span>' +
        (mg ? '<button type="button" class="hq-btn hq-btn--sm" data-scrim-accept="' + s.id + '">Accept</button>' : '') + '</li>';
    });
    var practice = rows(d.practice_sessions || [], function (p) {
      return '<li><span class="hq-dot is-' + (p.attendance_status === 'upcoming' ? 'go' : 'off') + '"></span><span class="hq-feed__t"><b>' + esc(p.title) + '</b>' +
        meta(when(p.scheduled_at), [p.duration_minutes ? p.duration_minutes + ' min' : '', p.focus]) + (p.goals ? '<small>' + esc(p.goals) + '</small>' : '') + '</span>' + status(p.status === 'CANCELLED' ? p.status : p.attendance_status) + acts(mg && p.attendance_status === 'upcoming' && p.status === 'SCHEDULED' && small('Cancel', 'data-cancel="practice/' + p.id + '"', true)) + '</li>';
    });
    var vods = rows(d.vod_reviews || [], function (v) {
      return '<li><span class="hq-dot is-' + (v.status === 'OPEN' ? 'go' : 'off') + '"></span><span class="hq-feed__t"><b><a href="' + esc(url(v.url)) + '" target="_blank" rel="noopener noreferrer">' + esc(v.title) + '</a></b><small>' +
        esc([title(v.category), v.reviewer ? 'by ' + v.reviewer : ''].filter(Boolean).join(' · ')) + '</small>' + (v.notes ? '<small>' + esc(v.notes) + '</small>' : '') + '</span>' + status(v.status) + acts(mg && v.status === 'OPEN' && small('Mark reviewed', 'data-cancel="vods/' + v.id + '"')) + '</li>';
    });
    el.innerHTML = strip([['Open scrims', st.open_scrims || 0, 'posted by your team'], ['Upcoming practice', st.upcoming_practice || 0, 'scheduled'], ['VODs to review', st.open_vods || 0], mg ? ['Tryouts waiting', st.pending_tryouts || 0, 'applications'] : null].filter(Boolean)) +
      '<div class="hq-cols3">' +
      card('Scrims', (scrim || empty('swords', 'No scrims yet', mg ? 'Post one and teams of your game can accept it.' : '')) + (openList ? '<h3 class="hq-h3">Open to accept</h3>' + openList : '')) +
      card('Practice', practice || empty('clock', 'No practice scheduled', mg ? 'Plan a session so everyone knows when to show up.' : '')) +
      card('VOD reviews', vods || empty('play', 'No VODs yet', mg ? 'Add a recording and note what to look for.' : '')) + '</div>';
  }

  function renderTryouts(d) {
    var el = body('tryouts'), list = d.tryout_applications || [], sess = {};
    (d.tryout_sessions || []).forEach(function (s) { if (s.application_id) sess[s.application_id] = s; });
    if (!list.length) { el.innerHTML = empty('search', 'No applications yet', 'Turn on Recruiting in Settings and players can apply to try out.'); return; }
    var pend = list.filter(function (a) { return ['PENDING', 'REVIEWING', 'INVITED', 'SCHEDULED', 'OBSERVATION'].indexOf(a.status) > -1; }).length;
    el.innerHTML = strip([['Waiting', pend, 'need a decision'], ['Accepted', list.filter(function (a) { return a.status === 'ACCEPTED'; }).length], ['Total', list.length]]) +
      '<div class="hq-tryouts">' + list.map(function (a) {
        var closed = a.status === 'ACCEPTED' || a.status === 'REJECTED';
        var btns = '';
        if (!closed) btns += '<button type="button" class="hq-btn hq-btn--sm" data-tryout="' + a.id + '" data-act="schedule">Schedule</button><button type="button" class="hq-btn hq-btn--sm" data-tryout="' + a.id + '" data-act="OBSERVE">Observe</button><button type="button" class="hq-btn hq-btn--sm hq-btn--go" data-tryout="' + a.id + '" data-act="ACCEPT">Accept</button><button type="button" class="hq-btn hq-btn--sm is-bad" data-tryout="' + a.id + '" data-act="REJECT">Decline</button>';
        if (a.status === 'ACCEPTED' && !a.has_join_offer) btns += '<button type="button" class="hq-btn hq-btn--sm hq-btn--go" data-tryout="' + a.id + '" data-act="offer">Send join offer</button>';
        if (a.has_join_offer) btns += chip('Offer sent', 'go');
        return '<article class="hq-card hq-tryout"><div class="hq-tryout__h"><span class="hq-av">' + esc((a.applicant_username || '?').slice(0, 2).toUpperCase()) + '</span><span class="hq-who"><b>' + esc(a.applicant_username) + '</b><small>' +
          esc([a.ign, a.preferred_role, a.rank_tier].filter(Boolean).join(' · ')) + '</small></span>' + status(a.status) + '</div>' +
          (a.availability ? '<p class="hq-tryout__m"><b>Available</b> ' + esc(a.availability) + '</p>' : '') +
          (a.notes ? '<p class="hq-tryout__m">' + esc(a.notes) + '</p>' : '') +
          (sess[a.id] && sess[a.id].scheduled_at ? '<p class="hq-tryout__m"><b>Tryout</b> ' + esc(when(sess[a.id].scheduled_at)) + '</p>' : '') +
          '<div class="hq-tryout__a">' + btns + '</div></article>';
      }).join('') + '</div>';
  }

  /* ---------- This week (Overview) ---------- */
  function loadWeek() {
    var el = $('[data-p-week] [data-p-body]'); if (!el) return;
    training().then(function (d) {
      var now = Date.now(), items = [];
      (d.practice_sessions || []).forEach(function (p) { if (p.status === 'SCHEDULED' && new Date(p.scheduled_at) >= now) items.push({ t: p.scheduled_at, n: p.title, k: 'Practice' }); });
      (d.scrim_bookings || []).forEach(function (b) { if (b.status === 'ACCEPTED' && new Date(b.scheduled_at) >= now) items.push({ t: b.scheduled_at, n: 'Scrim vs ' + (b.requesting_team_name === (H.root.dataset.name || '') ? b.accepted_team_name : b.requesting_team_name), k: 'Scrim' }); });
      (d.tryout_sessions || []).forEach(function (s) { if (s.scheduled_at && new Date(s.scheduled_at) >= now) items.push({ t: s.scheduled_at, n: 'Tryout' + (s.applicant_username ? ': ' + s.applicant_username : ''), k: 'Tryout' }); });
      items.sort(function (a, b) { return new Date(a.t) - new Date(b.t); });
      el.innerHTML = items.length ? rows(items.slice(0, 4), function (i) { return '<li><span class="hq-dot is-go"></span><span class="hq-feed__t"><b>' + esc(i.n) + '</b><small>' + esc(when(i.t)) + '</small></span>' + chip(i.k) + '</li>'; })
        : '<p class="hq-empty">Nothing planned.</p>' + (can ? '<button type="button" class="hq-btn hq-btn--sm" data-hq-open="practice">Schedule practice</button>' : '');
    }, function () { el.innerHTML = '<p class="hq-empty">Nothing planned.</p>'; });
  }

  /* ---------- Activity ---------- */
  var actState = { filter: '', page: 1, items: [], more: false };
  var ACT_ICON = { JOINED: 'user-plus', REMOVED: 'x', LEFT: 'arrow-left', ROLE_CHANGED: 'shield-check', TOURNAMENT_REGISTER: 'trophy', ROSTER_ADD: 'user-plus', ROSTER_REMOVE: 'x', UPDATE: 'settings' };
  function actRow(e) {
    return '<li><span class="hq-ai">' + ico(ACT_ICON[e.event_type] || 'clock') + '</span><span class="hq-feed__t"><b>' + esc(e.description) + '</b><small>' +
      esc([e.actor && e.actor !== e.user ? 'by ' + e.actor : '', ago(e.timestamp)].filter(Boolean).join(' · ')) + '</small></span>' + (e.is_pinned ? chip('Pinned', 'warn') : '') + (e.is_milestone ? chip('Milestone') : '') + '</li>';
  }
  function loadRecent() {
    var el = $('[data-p-recent] [data-p-body]'); if (!el) return;
    H.get('activity/').then(function (d) {
      var ev = (d.events || []).slice(0, 5);
      el.innerHTML = ev.length ? '<ul class="hq-feed">' + ev.map(actRow).join('') + '</ul>' : '<p class="hq-empty">Nothing has happened yet.</p>';
    }, function () { el.innerHTML = '<p class="hq-empty">Activity is not available.</p>'; });
  }
  function renderActivity() {
    var el = body('activity');
    var f = [['', 'All'], ['roster', 'Roster'], ['tournament', 'Tournaments'], ['settings', 'Settings']];
    el.innerHTML = '<div class="hq-filter" role="group" aria-label="Filter activity">' + f.map(function (x) { return '<button type="button" data-af="' + x[0] + '"' + (actState.filter === x[0] ? ' aria-pressed="true"' : '') + '>' + x[1] + '</button>'; }).join('') + '</div>' +
      '<article class="hq-card">' + (actState.items.length ? '<ul class="hq-feed is-lg">' + actState.items.map(actRow).join('') + '</ul>' : empty('clock', 'Nothing here yet', 'Changes to the roster, settings and tournaments show up as they happen.')) +
      (actState.more ? '<button type="button" class="hq-btn" data-a-more>Show more</button>' : '') + '</article>';
  }
  function loadActivity(more) {
    var el = body('activity');
    if (!more) { actState.page = 1; actState.items = []; }
    H.get('activity/?page=' + actState.page + '&filter=' + encodeURIComponent(actState.filter)).then(function (d) {
      actState.items = actState.items.concat(d.events || []); actState.more = !!d.has_more; renderActivity();
    }, function (e) { fail(el, e, function () { loadActivity(false); }); });
  }

  /* ---------- Trophies ---------- */
  function loadTrophies() {
    var el = body('trophies');
    H.get('trophies/').then(function (d) {
      var t = d.trophies || [];
      if (!t.length) { el.innerHTML = empty('trophy', 'No trophies yet', 'Top-three finishes in tournaments land here on their own.'); return; }
      var shown = t.filter(function (x) { return !x.hidden; }).length;
      el.innerHTML = strip([['Trophies', t.length], ['Visible on your page', shown], ['Hidden', t.length - shown]]) +
        '<div class="hq-trophies">' + t.map(function (x) {
          return '<article class="hq-card hq-trophy' + (x.hidden ? ' is-hidden' : '') + '"><span class="hq-medal is-p' + esc(x.placement || 0) + '">' + esc(x.placement || '·') + '</span><div class="hq-feed__t"><b>' + esc(x.tournament_name || x.event || x.title) + '</b><small>' +
            esc([x.placement_label, x.date ? String(x.date).slice(0, 10) : ''].filter(Boolean).join(' · ')) + '</small></div>' +
            (can ? '<label class="hq-sw hq-sw--inline" title="Show on the public team page"><input type="checkbox" data-trophy="' + esc(x.key) + '"' + (x.hidden ? '' : ' checked') + '><span class="sr-only">Show on public page</span></label>' : (x.hidden ? chip('Hidden') : '')) + '</article>';
        }).join('') + '</div>' + (can ? '<p class="hq-note">The switch controls whether a trophy appears on your public team page.</p>' : '');
    }, function (e) { fail(el, e, loadTrophies); });
  }

  /* ---------- Community ---------- */
  function mediaTag(u, t) {
    return /\.(mp4|webm|mov)(\?|$)/i.test(u) ? '<video src="' + esc(u) + '" controls preload="metadata"></video>' : '<img src="' + esc(u) + '" alt="' + esc(t) + '" loading="lazy">';
  }
  function del(kind, id) { return can ? '<button type="button" class="hq-ib is-bad" data-del="' + kind + '/' + id + '" aria-label="Delete">' + ico('x') + '</button>' : ''; }
  function loadCommunity() {
    var el = body('community');
    H.get('community/').then(function (d) {
      var composer = can ? '<form class="hq-card hq-form hq-composer" data-hq-post="post"><h2>Post to your team</h2><textarea name="content" rows="3" maxlength="2000" required placeholder="Match day, roster news, a reminder"></textarea>' +
        '<div class="hq-composer__r"><select name="type" aria-label="Post type"><option value="update">Update</option><option value="announcement">Announcement</option><option value="alert">Alert</option><option value="general">General</option></select>' +
        '<label class="hq-check"><input type="checkbox" name="pinned"> Pin to top</label><label class="hq-check"><input type="checkbox" name="share"> Also share in Community</label><button type="submit" class="hq-btn hq-btn--go">Post</button></div></form>' : '';
      var posts = rows(d.posts || [], function (p) {
        return '<li><span class="hq-ai">' + ico(p.pinned ? 'flag-triangle-right' : 'megaphone') + '</span><span class="hq-feed__t"><b class="hq-post">' + esc(p.content) + '</b><small>' + esc(p.author) + ' · ' + esc(p.time_ago) + '</small></span>' + (p.pinned ? chip('Pinned', 'warn') : chip(title(p.type))) + del('posts', p.id) + '</li>';
      });
      var gallery = (d.gallery || []).length ? '<div class="hq-gallery">' + d.gallery.map(function (g) { return '<figure>' + mediaTag(g.url, g.title) + '<figcaption>' + esc(g.title) + '</figcaption>' + del('media', g.id) + '</figure>'; }).join('') + '</div>' : empty('layers', 'No media yet', can ? 'Upload screenshots, clips and team photos.' : '');
      var hl = rows(d.highlights || [], function (h) {
        return '<li><span class="hq-ai">' + ico('play') + '</span><span class="hq-feed__t"><b><a href="' + esc(url(h.url)) + '" target="_blank" rel="noopener noreferrer">' + esc(h.title) + '</a></b><small>' + esc(h.description || '') + '</small></span>' + del('highlights', h.id) + '</li>';
      });
      el.innerHTML = '<div class="hq-split">' + '<div class="hq-stack">' + composer + card('Team feed', posts || empty('megaphone', 'No posts yet', can ? 'Your first post appears here and on the team page.' : '')) + '</div>' +
        '<div class="hq-stack">' + card('Highlights', hl || empty('play', 'No highlights yet', can ? 'Link a highlight reel from YouTube or Twitch.' : ''), can ? '<button type="button" class="hq-btn hq-btn--sm" data-hq-open="highlight">Add</button>' : '') +
        card('Gallery', gallery, can ? '<label class="hq-btn hq-btn--sm">Upload<input type="file" accept="image/*,video/mp4,video/webm" data-media-up hidden></label>' : '') + '</div></div>';
    }, function (e) { fail(el, e, loadCommunity); });
  }

  /* ---------- Discord ---------- */
  var chatLast = 0, chatTimer = null;
  function chatRow(m) { return '<li class="' + (m.source === 'web' ? 'is-web' : '') + '" data-msg="' + m.id + '"><b>' + esc(m.author) + '</b><span>' + esc(m.content) + '</span><small>' + esc(ago(m.timestamp)) + '</small></li>'; }
  function pollChat(first) {
    var list = $('[data-chat-list]'); if (!list) return;
    H.get('discord/chat/' + (chatLast ? '?after=' + chatLast : '')).then(function (d) {
      var ms = (d.messages || []).slice().sort(function (a, b) { return a.id - b.id; });
      if (first) list.innerHTML = '';
      ms.forEach(function (m) { if (!$('[data-msg="' + m.id + '"]', list)) list.insertAdjacentHTML('beforeend', chatRow(m)); chatLast = Math.max(chatLast, m.id); });
      if (!list.children.length) list.innerHTML = '<li class="hq-empty">No messages yet. Say something.</li>';
      else { var e = $('li.hq-empty', list); if (e) e.remove(); }
      if (ms.length) list.scrollTop = list.scrollHeight;
    }, function () {});
  }
  function loadDiscord() {
    var el = body('discord');
    H.get('discord/').then(function (d) {
      var on = d.discord_bot_active, hasHook = !!d.discord_webhook_url_masked;
      function f(label, name, val, hint, type) { return '<label>' + label + '<input name="' + name + '" type="' + (type || 'text') + '" value="' + esc(val || '') + '" autocomplete="off"' + (hint ? ' placeholder="' + esc(hint) + '"' : '') + '></label>'; }
      el.innerHTML = '<div class="hq-split"><div class="hq-stack">' +
        '<article class="hq-card hq-status"><span class="hq-ai is-' + (on ? 'go' : 'off') + '">' + ico(on ? 'check' : 'clock') + '</span><div class="hq-feed__t"><b>' + (on ? 'Bot is in your server' : 'Bot not connected') + '</b><small>' +
        (d.discord_guild_id ? (on ? 'Match alerts and chat sync are live.' : 'Add the bot to your server, then save again to re-check.') : 'Enter your server ID below to begin.') + '</small></div>' +
        (d.discord_bot_invite_url ? '<a class="hq-btn hq-btn--sm" href="' + esc(d.discord_bot_invite_url) + '" target="_blank" rel="noopener noreferrer">Add the bot</a>' : '') + '</article>' +
        '<form class="hq-card hq-form hq-form--2" data-hq-post="discord"><h2>Connection</h2>' +
        f('Server ID', 'discord_guild_id', d.discord_guild_id, 'Right-click your server, Copy Server ID') +
        f('Invite link', 'discord_url', d.discord_url, 'https://discord.gg/...', 'url') +
        f('Announcement channel ID', 'discord_announcement_channel_id', d.discord_announcement_channel_id) +
        f('Chat channel ID', 'discord_chat_channel_id', d.discord_chat_channel_id) +
        f('Voice channel ID', 'discord_voice_channel_id', d.discord_voice_channel_id) +
        f('Captain role ID', 'discord_captain_role_id', d.discord_captain_role_id) +
        f('Manager role ID', 'discord_manager_role_id', d.discord_manager_role_id) +
        '<label>Webhook URL' + (hasHook ? ' <span class="hq-chip is-go">Saved</span>' : '') + '<input name="discord_webhook_url" type="password" autocomplete="off" placeholder="' + (hasHook ? 'Saved. Paste a new one to replace it' : 'https://discord.com/api/webhooks/...') + '"></label>' +
        '<div class="hq-form__r"><button type="submit" class="hq-btn hq-btn--go">Save</button>' + (hasHook ? '<button type="button" class="hq-btn" data-hook="test">Send a test</button><button type="button" class="hq-btn is-bad" data-hook="clear">Remove webhook</button>' : '') + '</div>' +
        '<p class="hq-note">Channel and role IDs are numbers. Turn on Developer Mode in Discord to copy them.</p></form></div>' +
        '<div class="hq-stack"><article class="hq-card hq-chat"><h2>Team chat <small>Syncs with Discord</small></h2><ul class="hq-chatlist" data-chat-list aria-live="polite"><li class="hq-empty">Loading…</li></ul>' +
        '<form class="hq-chat__f" data-hq-post="chat"><input name="content" maxlength="1000" placeholder="Message the team" autocomplete="off" aria-label="Message"><button type="submit" class="hq-btn hq-btn--go">Send</button></form></article></div></div>';
      H.lockable($('[data-hq-post="discord"]', el), !!(d.discord_guild_id || hasHook));
      chatLast = 0; pollChat(true);
      clearInterval(chatTimer); chatTimer = setInterval(function () { if (current() === 'discord' && !document.hidden) pollChat(false); else if (current() !== 'discord') clearInterval(chatTimer); }, 15000);
    }, function (e) { fail(el, e, loadDiscord); });
  }

  /* ---------- Safety and privacy (Settings) ---------- */
  function sw(key, label, hint, on, dis) {
    return '<label class="hq-sw"><span><b>' + esc(label) + '</b><small>' + esc(hint) + '</small></span><input type="checkbox" data-safe="' + key + '"' + (on ? ' checked' : '') + (dis ? ' disabled' : '') + '></label>';
  }
  function loadSafety() {
    var card = $('[data-p-safety]'); if (!card) return;
    var el = $('[data-p-body]', card), hidden = card.dataset.hiddenOwner;
    var own = (card.dataset.owner === '1' ? sw('lock', 'Lock the roster', 'Nobody can join, leave or be moved until you unlock it. You can still make changes yourself. Use it during a tournament.', card.dataset.locked === '1') : '') +
      (hidden ? sw('hide', 'Hide that I own the team', 'Your public team page shows you as a player.', hidden === '1') : '');
    H.get('competitive-settings/').then(function (d) {
      var c = d.settings || {}, edit = c.can_edit;
      el.innerHTML = own +
        sw('allow_public_scrim_availability', 'Public scrim requests', 'Teams of your game can see your scrims and accept them. Off keeps scrims to people with the link.', c.allow_public_scrim_availability, !edit) +
        sw('allow_public_tryout_applications', 'Open tryout applications', 'Anyone can apply to try out. Off takes applications by invite only.', c.allow_public_tryout_applications, !edit) +
        (edit ? '' : '<p class="hq-note">Only owners and managers can change these.</p>');
    }, function () {
      el.innerHTML = own || '<p class="hq-empty">Not available to you.</p>';
    });
  }
  document.addEventListener('change', function (e) {
    var i = e.target.closest('[data-safe]'); if (!i) return;
    var key = i.dataset.safe, on = i.checked;
    var call = key === 'lock' ? H.api('roster/lock/', { locked: on }) : key === 'hide' ? H.api('owner-privacy/', { hide_ownership: on }) : (function () { var b = {}; b[key] = on; return H.api('competitive-settings/', b, 'PATCH'); })();
    i.disabled = true;
    call.then(function () { i.disabled = false; H.toast(key === 'lock' ? (on ? 'Roster locked' : 'Roster unlocked') : 'Saved'); },
      function (err) { i.disabled = false; i.checked = !on; H.toast(err.message, true); });
  });

  /* ---------- Loader ---------- */
  var loaded = {};
  var LOADERS = {
    training: function () { training().then(renderTraining, function (e) { fail(body('training'), e, function () { refreshTraining(); }); }); },
    tryouts: function () { training().then(renderTryouts, function (e) { fail(body('tryouts'), e, function () { refreshTraining(); }); }); },
    community: loadCommunity, discord: loadDiscord, trophies: loadTrophies, activity: function () { loadActivity(false); },
    home: function () { loadWeek(); loadRecent(); }, settings: loadSafety
  };
  function current() { var p = $$('[data-hq-panel]').filter(function (x) { return !x.hidden; })[0]; return p && p.dataset.hqPanel; }
  function load(name) { if (!LOADERS[name]) return; if (loaded[name]) return; loaded[name] = true; LOADERS[name](); }
  document.addEventListener('hq:show', function (e) { load(e.detail); });
  load(current());

  /* ---------- Actions ---------- */
  function value(form) { var o = {}; new FormData(form).forEach(function (v, k) { o[k] = v; }); return o; }
  var tryoutId = null;
  document.addEventListener('click', function (e) {
    var t = e.target;
    var acc = t.closest('[data-scrim-accept]');
    if (acc) { H.busy(acc, H.api('training/scrims/' + acc.dataset.scrimAccept + '/accept/')).then(function (d) { H.toast(d.message || 'Scrim accepted'); refreshTraining(); }, function () {}); return; }
    var cx = t.closest('[data-cancel]');
    if (cx) {
      var what = cx.dataset.cancel, vod = what.indexOf('vods') === 0, end = function () { H.busy(cx, H.api('training/' + what + '/cancel/')).then(function (d) { H.toast(d.message || 'Done'); refreshTraining(); }, function () {}); };
      if (vod) end(); else H.ask({ title: what.indexOf('scrims') === 0 ? 'Cancel this scrim?' : 'Cancel this practice?', text: what.indexOf('scrims') === 0 ? 'If another team accepted it, they are told.' : 'It stays in the list as cancelled.', ok: 'Yes, cancel it' }).then(function (y) { if (y) end(); });
      return;
    }
    var dl = t.closest('[data-del]');
    if (dl) {
      H.ask({ title: 'Delete this?', text: 'It disappears from your team page. This cannot be undone.', ok: 'Delete' }).then(function (y) {
        if (y) H.busy(dl, H.api('community/' + dl.dataset.del + '/delete/')).then(function () { H.toast('Deleted'); loaded.community = false; load('community'); }, function () {});
      });
      return;
    }
    var ty = t.closest('[data-tryout]');
    if (ty) {
      var id = ty.dataset.tryout, act = ty.dataset.act;
      if (act === 'schedule') { tryoutId = id; var d = document.getElementById('hq-tryout-when'); if (d && d.showModal) d.showModal(); return; }
      if (act === 'offer') { H.busy(ty, H.api('training/tryouts/' + id + '/offer/')).then(function (r) { H.toast(r.message || 'Offer sent'); refreshTraining(); }, function () {}); return; }
      var go = function () { H.busy(ty, H.api('training/tryouts/' + id + '/review/', { status: act })).then(function (r) { H.toast(r.message || 'Updated'); refreshTraining(); }, function () {}); };
      if (act === 'REJECT') H.ask({ title: 'Decline this applicant?', text: 'They are told their tryout was declined.', ok: 'Decline' }).then(function (y) { if (y) go(); }); else go();
      return;
    }
    var af = t.closest('[data-af]');
    if (af) { actState.filter = af.dataset.af; loadActivity(false); return; }
    if (t.closest('[data-a-more]')) { actState.page += 1; loadActivity(true); return; }
    var hk = t.closest('[data-hook]');
    if (hk) {
      if (hk.dataset.hook === 'test') H.busy(hk, H.api('discord/test-webhook/')).then(function (r) { H.toast(r.message || 'Test sent'); }, function () {});
      else H.ask({ title: 'Remove the saved webhook?', text: 'Match alerts to your Discord channel stop until you add a new one.', ok: 'Remove webhook' }).then(function (y) {
        if (y) H.busy(hk, H.api('discord/save/', { clear_webhook: true })).then(function () { H.toast('Webhook removed'); loaded.discord = false; load('discord'); }, function () {});
      });
    }
  });
  document.addEventListener('change', function (e) {
    var tr = e.target.closest('[data-trophy]');
    if (tr) { H.api('trophies/visibility/', { key: tr.dataset.trophy, hidden: !tr.checked }).then(function () { H.toast(tr.checked ? 'Shown on your page' : 'Hidden from your page'); tr.closest('.hq-trophy').classList.toggle('is-hidden', !tr.checked); }, function (err) { tr.checked = !tr.checked; H.toast(err.message, true); }); return; }
    var up = e.target.closest('[data-media-up]');
    if (up && up.files[0]) {
      var f = up.files[0]; up.value = '';
      if (f.size > 10 * 1024 * 1024) { H.toast('That file is over 10 MB.', true); return; }
      var fd = new FormData(); fd.append('file', f); fd.append('title', f.name.replace(/\.[^.]+$/, '')); fd.append('category', 'general');
      H.toast('Uploading…');
      fetch(H.API + 'community/media/', { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRFToken': H.CSRF }, body: fd })
        .then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok || d.error) throw new Error(d.error || 'Upload failed. Try again.'); return d; }); })
        .then(function () { H.toast('Uploaded'); loaded.community = false; load('community'); }, function (err) { H.toast(err.message, true); });
    }
  });

  document.addEventListener('submit', function (e) {
    var f = e.target.closest('[data-hq-post]'); if (!f) return;
    e.preventDefault();
    var kind = f.dataset.hqPost, v = value(f), btn = $('[type=submit]', f), dlg = f.closest('dialog');
    var call, done;
    if (kind === 'scrim') { call = H.api('training/scrims/', v); done = function () { H.toast('Scrim posted'); refreshTraining(); }; }
    else if (kind === 'practice') { call = H.api('training/practice/', v); done = function () { H.toast('Practice scheduled'); refreshTraining(); }; }
    else if (kind === 'vod') { call = H.api('training/vods/', v); done = function () { H.toast('VOD added'); refreshTraining(); }; }
    else if (kind === 'tryout-when') { call = H.api('training/tryouts/' + tryoutId + '/schedule/', v); done = function () { H.toast('Tryout scheduled'); refreshTraining(); }; }
    else if (kind === 'highlight') { call = H.api('community/highlights/', v); done = function () { H.toast('Highlight added'); loaded.community = false; load('community'); }; }
    else if (kind === 'post') { v.pinned = !!v.pinned; v.share = !!v.share; call = H.api('community/posts/', v); done = function () { H.toast('Posted'); loaded.community = false; load('community'); }; }
    else if (kind === 'discord') { call = H.api('discord/save/', v); done = function () { H.toast('Saved. Checking that the bot is in your server.'); loaded.discord = false; load('discord'); }; }
    else if (kind === 'chat') {
      if (!String(v.content || '').trim()) return;
      call = H.api('discord/chat/send/', { content: v.content }); done = function () { f.reset(); pollChat(false); };
    }
    else return;
    H.busy(btn, call).then(function (d) { if (dlg) { dlg.close(); f.reset(); } done(d); }, function () {});
  });
})();
