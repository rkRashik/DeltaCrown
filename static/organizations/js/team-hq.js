/* Team HQ: tabs, sheets and the actions behind them. Every call goes to the existing /api/vnext/teams/<slug>/ endpoints,
   which check permissions again on the server; this file only decides what to ask and how to show the answer. */
(function () {
  'use strict';
  var root = document.querySelector('[data-hq]');
  if (!root) return;
  var SLUG = root.dataset.slug, CSRF = root.dataset.csrf, API = '/api/vnext/teams/' + encodeURIComponent(SLUG) + '/';
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };

  /* Old #hash links (notifications, bookmarks) land on the right new place. */
  var LEGACY = { command: 'home', 'join-requests': 'roster', competition: 'compete', history: 'activity', achievements: 'trophies',
    guide: 'home', tools: 'home', 'team-profile': 'profile' };
  var tabs = $$('[data-hq-tab]'), panels = $$('[data-hq-panel]');
  function show(name) {
    name = LEGACY[name] || name;
    if (!panels.some(function (p) { return p.dataset.hqPanel === name; })) name = 'home';
    panels.forEach(function (p) { p.hidden = p.dataset.hqPanel !== name; });
    tabs.forEach(function (t) { if (t.dataset.hqTab === name) t.setAttribute('aria-current', 'page'); else t.removeAttribute('aria-current'); });
    root.dataset.tab = name;
    var more = $('[data-hq-more]'), mo = document.getElementById('hq-more');
    if (more) more.classList.toggle('is-on', !!(mo && $('[data-hq-tab="' + name + '"]', mo)));
    if (mo && mo.open) mo.close();
    if (location.hash.slice(1) !== name) history.replaceState(null, '', '#' + name);
    window.scrollTo({ top: 0 });
    document.dispatchEvent(new CustomEvent('hq:show', { detail: name }));
  }
  tabs.forEach(function (t) { t.addEventListener('click', function () { show(t.dataset.hqTab); }); });
  $$('[data-hq-go]').forEach(function (b) { b.addEventListener('click', function () { show(b.dataset.hqGo); }); });
  show(location.hash.slice(1) || 'home');

  var toastEl = $('[data-hq-toast]'), toastT;
  function toast(msg, bad) {
    // Shared engine: same look as every other page and it stays above open sheets (top layer).
    if (window.DCToast) { window.DCToast.show(msg, bad ? 'error' : 'success'); return; }
    toastEl.textContent = msg; toastEl.classList.toggle('is-bad', !!bad); toastEl.hidden = false;
    clearTimeout(toastT); toastT = setTimeout(function () { toastEl.hidden = true; }, 3200);
  }
  function api(path, body, method) {
    return fetch(API + path, { method: method || 'POST', credentials: 'same-origin', headers: { 'X-CSRFToken': CSRF, 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok || d.success === false) throw new Error(d.error || d.message || 'Something went wrong. Try again.'); return d; }); });
  }
  function get(path) {
    return fetch(API + path, { credentials: 'same-origin', headers: { Accept: 'application/json' } })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok || d.success === false) { var e = new Error(d.error || d.message || 'Something went wrong. Try again.'); e.status = r.status; throw e; } return d; }); });
  }
  function busy(btn, work) {
    btn.disabled = true;
    return work.then(function (d) { btn.disabled = false; return d; }, function (e) { btn.disabled = false; toast(e.message, true); throw e; });
  }
  /* A styled confirm instead of the browser's: o = { title, text, ok, tone, typed }. Resolves true or false. */
  function ask(o) {
    var d = document.getElementById('hq-confirm');
    return new Promise(function (resolve) {
      var ok = $('[data-c-ok]', d), no = $('[data-c-cancel]', d), box = $('[data-c-typed]', d), input = $('[data-c-input]', d), done = false;
      $('[data-c-title]', d).textContent = o.title; $('[data-c-text]', d).textContent = o.text || '';
      ok.textContent = o.ok || 'Confirm'; ok.className = 'hq-btn ' + (o.tone === 'go' ? 'hq-btn--go' : 'is-bad');
      box.hidden = !o.typed; input.value = ''; ok.disabled = !!o.typed;
      if (o.typed) $('[data-c-typed-l]', d).textContent = 'Type "' + o.typed + '" to confirm';
      function finish(v) { if (done) return; done = true; ok.onclick = no.onclick = input.oninput = d.onclose = null; if (d.open) d.close(); resolve(v); }
      ok.onclick = function () { finish(true); }; no.onclick = function () { finish(false); }; d.onclose = function () { finish(false); };
      input.oninput = function () { ok.disabled = input.value.trim() !== o.typed; };
      d.showModal(); (o.typed ? input : no).focus();
    });
  }
  /* A saved form shows its values as plain text with an Edit button, so nothing stays open to change by accident. */
  function lockable(form, startLocked) {
    var submit = $('[type=submit]', form); if (!submit || form.dataset.hqLockReady) return;
    form.dataset.hqLockReady = '1';
    var bar = document.createElement('div'); bar.className = 'hq-form__r hq-lockbar';
    submit.parentNode.insertBefore(bar, submit); bar.appendChild(submit);
    function mk(label) { var b = document.createElement('button'); b.type = 'button'; b.className = 'hq-btn'; b.textContent = label; bar.insertBefore(b, submit); return b; }
    var saved = document.createElement('span'); saved.className = 'hq-chip is-go'; saved.textContent = 'Saved'; bar.insertBefore(saved, submit);
    var edit = mk('Edit'), cancel = mk('Cancel'), snap = [];
    function fields() { return $$('input:not([type=hidden]), select, textarea', form).filter(function (f) { return !bar.contains(f); }); }
    function set(locked) {
      form.classList.toggle('is-locked', locked);
      fields().forEach(function (f) {
        f.disabled = locked;
        if (locked && !f.value && f.placeholder !== undefined && f.type !== 'checkbox') { if (f.dataset.ph === undefined) f.dataset.ph = f.placeholder; f.placeholder = 'Not set'; }
        else if (!locked && f.dataset.ph !== undefined) { f.placeholder = f.dataset.ph; delete f.dataset.ph; }
      });
      submit.hidden = locked; cancel.hidden = locked; edit.hidden = !locked; saved.hidden = !locked;
    }
    edit.onclick = function () { snap = fields().map(function (f) { return f.value; }); set(false); var f = fields()[0]; if (f) f.focus(); };
    cancel.onclick = function () { fields().forEach(function (f, i) { f.value = snap[i]; }); set(true); };
    form.addEventListener('hq:saved', function () { set(true); });
    set(!!startLocked);
  }
  $$('[data-hq-lockable]').forEach(function (f) { lockable(f, f.dataset.hqLockable === 'locked'); });
  /* Countdown on the next-match card */
  $$('[data-hq-count]').forEach(function (el) {
    var t = new Date(el.dataset.hqCount);
    function tick() {
      var ms = t - Date.now(); if (isNaN(t)) { el.hidden = true; return; }
      if (ms < -3 * 3600000) { el.hidden = true; return; }
      if (ms <= 0) { el.textContent = 'Starting now'; return; }
      var m = Math.floor(ms / 60000), d = Math.floor(m / 1440), h = Math.floor(m % 1440 / 60);
      el.textContent = 'Starts in ' + (d ? d + ' d ' + h + ' h' : h ? h + ' h ' + (m % 60) + ' min' : m + ' min');
    }
    tick(); setInterval(tick, 30000);
  });
  window.HQ = { member: function () { return member; }, root: root, api: api, get: get, busy: busy, toast: toast, show: show, ask: ask, lockable: lockable, API: API, CSRF: CSRF, $: $, $$: $$ };
  function reloadSoon() { setTimeout(function () { location.reload(); }, 500); }

  /* Sheets */
  function open(id) { var d = document.getElementById('hq-' + id); if (d && d.showModal) d.showModal(); }
  $$('.hq-sheet').forEach(function (d) {
    d.addEventListener('click', function (e) { if (e.target === d || e.target.closest('[data-hq-close]')) d.close(); });
  });
  document.addEventListener('click', function (e) { var o = e.target.closest('[data-hq-open]'); if (o) open(o.dataset.hqOpen); });

  /* Member sheet */
  var member = null, msheet = document.getElementById('hq-member');
  document.addEventListener('click', function (e) {
    var row = e.target.closest('[data-hq-member]');
    if (!row || !msheet) return;
    member = JSON.parse(row.dataset.hqMember);
    $('[data-m-name]', msheet).textContent = member.name; $('[data-m-sub]', msheet).textContent = member.sub;
    $('[data-m-role]', msheet).value = member.role;
    $('[data-m-slot]', msheet).value = member.slot === 'SUBSTITUTE' ? 'SUBSTITUTE' : 'STARTER';
    $('[data-m-player]', msheet).value = member.player_role; $('[data-m-display]', msheet).value = member.display_name;
    $('[data-m-captain]', msheet).checked = member.captain;
    var full = member.edit === 'full';
    [['role-wrap', full], ['suspend', full], ['remove', full], ['captain-wrap', member.edit !== 'self']].forEach(function (x) { $('[data-m-' + x[0] + ']', msheet).hidden = !x[1]; });
    syncSlot(); msheet.showModal();
  });
  function plays(role) { return member.edit !== 'self' && ['PLAYER', 'SUBSTITUTE', 'OWNER'].indexOf(role) > -1; }
  function memberRole() { return member.edit === 'full' ? $('[data-m-role]', msheet).value : member.role; }
  function syncSlot() { $('[data-m-slot-wrap]', msheet).hidden = !plays(memberRole()); }
  if (msheet) {
    $('[data-m-role]', msheet).addEventListener('change', syncSlot);
    $('[data-m-save]', msheet).addEventListener('click', function (e) {
      var body = { player_role: $('[data-m-player]', msheet).value.trim(), display_name: $('[data-m-display]', msheet).value.trim() };
      if (member.edit === 'full') body.role = memberRole();
      if (plays(memberRole())) body.roster_slot = $('[data-m-slot]', msheet).value;
      if (member.edit !== 'self') body.assign_captain = $('[data-m-captain]', msheet).checked ? 'true' : 'false';
      busy(e.currentTarget, api('members/' + member.id + '/role/', body)).then(function () { toast('Saved'); reloadSoon(); }, function () {});
    });
    $('[data-m-photo]', msheet).addEventListener('change', function () {
      var file = this.files[0]; this.value = ''; if (!file) return;
      if (file.size > 5 * 1024 * 1024) { toast('That image is over 5 MB.', true); return; }
      var fd = new FormData(); fd.append('roster_image', file); toast('Uploading…');
      fetch(API + 'members/' + member.id + '/roster-photo/', { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRFToken': CSRF }, body: fd })
        .then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok) throw new Error(d.error || 'Upload failed. Try again.'); }); })
        .then(function () { toast('Photo saved'); reloadSoon(); }, function (err) { toast(err.message, true); });
    });
    $('[data-m-remove]', msheet).addEventListener('click', function (e) {
      var btn = e.currentTarget;
      msheet.close();
      ask({ title: 'Remove ' + member.name + '?', text: 'They lose access to the team right away. You can invite them again later.', ok: 'Remove from team' }).then(function (yes) {
        if (yes) busy(btn, api('members/' + member.id + '/remove/')).then(function () { toast('Removed'); reloadSoon(); }, function () {});
      });
    });
  }

  /* Invites and link */
  var inv = document.getElementById('hq-invite');
  if (inv) $('[data-i-send]', inv).addEventListener('click', function (e) {
    var who = $('[data-i-who]', inv).value.trim(); if (!who) { toast('Enter a username or email', true); return; }
    busy(e.currentTarget, api('invite/', { username_or_email: who, role: $('[data-i-role]', inv).value })).then(function () { toast('Invite sent'); reloadSoon(); }, function () {});
  });
  if (inv) {
    var who = $('[data-i-who]', inv), list = $('#hq-players', inv), typing;
    who.addEventListener('input', function () {
      clearTimeout(typing);
      typing = setTimeout(function () {
        if (who.value.trim().length < 2) return;
        get('search-players/?q=' + encodeURIComponent(who.value.trim())).then(function (d) {
          list.textContent = '';
          d.results.forEach(function (u) { var o = document.createElement('option'); o.value = u.username; o.label = u.display_name; list.appendChild(o); });
        }, function () {});
      }, 250);
    });
    $('[data-i-reset]', inv).addEventListener('click', function (e) {
      var btn = e.currentTarget;
      ask({ title: 'Reset the invite link?', text: 'The old link stops working for everyone who has it. Share the new one again.', ok: 'Reset link' }).then(function (yes) {
        if (yes) busy(btn, api('invite-link/', { regenerate: true })).then(function () { toast('Link reset. Use "share a link" to copy the new one.'); }, function () {});
      });
    });
  }
  $$('[data-hq-share]').forEach(function (b) {
    b.addEventListener('click', function () {
      busy(b, api('invite-link/', {})).then(function (d) {
        var url = location.origin + d.invite_url;
        if (navigator.share) return navigator.share({ title: 'Join my team', url: url }).catch(function () {});
        return navigator.clipboard.writeText(url).then(function () { toast('Invite link copied'); });
      }, function () {});
    });
  });
  document.addEventListener('click', function (e) {
    var c = e.target.closest('[data-hq-cancel-invite]'); if (!c) return;
    var li = c.closest('[data-inv]');
    busy(c, api('invites/' + li.dataset.inv + '/cancel/')).then(function () { li.remove(); toast('Invite cancelled'); }, function () {});
  });
  document.addEventListener('click', function (e) {
    var r = e.target.closest('[data-hq-review]'); if (!r) return;
    var li = r.closest('[data-req]');
    busy(r, api('join-requests/' + li.dataset.req + '/review/', { action: r.dataset.hqReview })).then(function (d) {
      li.remove(); toast(d.message || 'Done'); if (r.dataset.hqReview === 'accept') reloadSoon();
    }, function () {});
  });

  /* Profile and settings */
  $$('[data-hq-form]').forEach(function (f) {
    f.addEventListener('submit', function (e) {
      e.preventDefault();
      var body = {}; new FormData(f).forEach(function (v, k) { body[k] = v; });
      busy($('[type=submit]', f), api(f.dataset.hqForm + '/', body)).then(function () { toast('Saved'); f.dispatchEvent(new Event('hq:saved')); }, function () {});
    });
  });
  /* Logo and banner upload, team colours */
  $$('[data-hq-upload]').forEach(function (inp) {
    inp.addEventListener('change', function () {
      var file = inp.files && inp.files[0], type = inp.dataset.hqUpload;
      inp.value = '';
      if (!file) return;
      if (!/^image\//.test(file.type)) { toast('Choose an image file.', true); return; }
      if (file.size > 5 * 1024 * 1024) { toast('That image is over 5 MB.', true); return; }
      var fd = new FormData(); fd.append('type', type); fd.append('file', file);
      toast('Uploading…');
      fetch(API + 'media/', { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRFToken': CSRF }, body: fd })
        .then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok || d.error) throw new Error(d.error || 'Upload failed. Try again.'); return d; }); })
        .then(function (d) {
          var url = d.url ? d.url + (d.url.indexOf('?') > -1 ? '&' : '?') + 't=' + Date.now() : URL.createObjectURL(file);
          if (type === 'banner') { var b = $('[data-hq-banner]'); b.style.backgroundImage = 'url("' + url + '")'; var e = $('span:not(.hq-banner__logo)', b); if (e) e.remove(); var hb = $('[data-hq-banner-bg]'); if (hb) hb.style.backgroundImage = 'url("' + url + '")'; }
          else { $$('[data-hq-logo], .hq-crest').forEach(function (el) { el.innerHTML = '<img src="' + url + '" alt="">'; }); }
          toast(d.message || 'Saved');
        }, function (err) { toast(err.message, true); });
    });
  });
  var saveColors = $('[data-hq-save-colors]');
  if (saveColors) saveColors.addEventListener('click', function () {
    var box = $('[data-hq-colors]');
    busy(saveColors, api('profile/', { primary_color: $('[name=primary_color]', box).value.toUpperCase(), accent_color: $('[name=accent_color]', box).value.toUpperCase() }))
      .then(function () { toast('Colours saved'); }, function () {});
  });

  $$('[data-hq-toggle]').forEach(function (i) {
    i.addEventListener('change', function () {
      var body = {}; body[i.dataset.hqToggle] = i.checked;
      api('settings/', body).then(function () { toast('Saved'); }, function (err) { i.checked = !i.checked; toast(err.message, true); });
    });
  });
  $$('[data-hq-select]').forEach(function (s) {
    s.addEventListener('change', function () {
      var body = {}; body[s.dataset.hqSelect] = s.value;
      api('settings/', body).then(function () { toast('Saved'); }, function (err) { toast(err.message, true); });
    });
  });
  /* Danger zone */
  var leave = $('[data-hq-leave]');
  if (leave) leave.addEventListener('click', function () {
    ask({ title: 'Leave this team?', text: 'You lose access to the team and its tools. You can ask to rejoin later.', ok: 'Leave team' }).then(function (yes) {
      if (yes) busy(leave, api('leave/')).then(function () { location.href = '/teams/'; }, function () {});
    });
  });
  var dis = $('[data-hq-disband]');
  if (dis) dis.addEventListener('click', function () {
    var name = document.querySelector('.hq-brand__t b').textContent.trim();
    ask({ title: 'Disband ' + name + '?', text: 'This removes the team for everyone and cannot be undone.', typed: name, ok: 'Disband team' }).then(function (yes) {
      if (yes) busy(dis, api('disband/', { confirm: name })).then(function () { location.href = '/teams/'; }, function () {});
    });
  });
  var tr = document.getElementById('hq-transfer');
  if (tr) $('[data-t-go]', tr).addEventListener('click', function (e) {
    var id = $('[data-t-who]', tr).value; if (!id) return;
    busy(e.currentTarget, api('transfer-ownership/', { member_id: Number(id), confirm: true })).then(function () { toast('Ownership transferred'); reloadSoon(); }, function () {});
  });
})();
