/* Team HQ: Recruiting, Sponsors, Store, Treasury and member suspension. Same /api/vnext/teams/<slug>/ endpoints the classic
   console used; the server checks permissions on every call. Text from the server is escaped before it is shown. */
(function () {
  'use strict';
  var H = window.HQ;
  if (!H) return;
  var $ = H.$, $$ = H.$$;

  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function ico(n) { return '<svg class="hm-i" aria-hidden="true"><use href="#hm-' + n + '"/></svg>'; }
  function safe(u) { return /^https?:\/\//i.test(u || '') ? u : ''; }
  function body(name) { var p = $('[data-hq-panel="' + name + '"]'); return p && $('[data-p-body]', p); }
  function blank(icon, head, text) { return '<div class="hq-blank">' + ico(icon) + '<b>' + esc(head) + '</b><p class="hq-empty">' + esc(text) + '</p></div>'; }
  function fail(el, err, retry) {
    el.innerHTML = '<div class="hq-blank">' + ico(err.status === 403 ? 'lock' : 'clock') + '<b>' + (err.status === 403 ? 'Not available to you' : 'Could not load this') + '</b><p class="hq-empty">' + esc(err.status === 403 ? 'Your role does not include this section.' : err.message) + '</p>' + (err.status === 403 ? '' : '<button type="button" class="hq-btn" data-retry>Try again</button>') + '</div>';
    var b = $('[data-retry]', el); if (b) b.addEventListener('click', function () { el.innerHTML = '<p class="hq-empty">Loading…</p>'; retry(); });
  }
  function opt(list, cur) { return list.map(function (o) { return '<option value="' + esc(o[0]) + '"' + (o[0] === cur ? ' selected' : '') + '>' + esc(o[1]) + '</option>'; }).join(''); }
  function field(label, name, val, attrs) { return '<label>' + esc(label) + '<input name="' + name + '" value="' + esc(val || '') + '" ' + (attrs || '') + '></label>'; }

  /* ---------- Recruiting ---------- */
  var rec = { positions: [], reqs: [], roles: [], defaults: {} };
  function loadRecruiting() {
    var el = body('recruiting'); if (!el) return;
    Promise.all([H.get('recruitment/positions/'), H.get('recruitment/requirements/')]).then(function (r) {
      rec.positions = r[0].positions || []; rec.roles = (r[0].role_choices || []).map(function (c) { return [c.value, c.label]; });
      rec.defaults = r[0].team_defaults || {}; rec.reqs = r[1].requirements || [];
      renderRecruiting(el);
    }, function (e) { fail(el, e, loadRecruiting); });
  }
  function posForm(p) {
    p = p || {};
    return '<form class="hq-form" data-more="position"><input type="hidden" name="id" value="' + esc(p.id || '') + '">' +
      field('Position', 'title', p.title, 'maxlength="60" required placeholder="Entry fragger, IGL, Support"') +
      '<label>Role type<select name="role_category">' + opt(rec.roles, p.role_category || '') + '</select></label>' +
      field('Rank needed', 'rank_requirement', p.rank_requirement, 'maxlength="60" placeholder="Diamond or higher"') +
      '<div class="hq-two">' + field('Region', 'region', p.region || rec.defaults.region, 'maxlength="30"') + field('Platform', 'platform', p.platform || rec.defaults.platform, 'maxlength="30"') + '</div>' +
      field('Short pitch', 'short_pitch', p.short_pitch, 'maxlength="140" placeholder="One line players see first"') +
      '<label>Details<textarea name="description" rows="2" maxlength="200">' + esc(p.description || '') + '</textarea></label>' +
      '<label class="hq-check"><input type="checkbox" name="is_active"' + (p.id && !p.is_active ? '' : ' checked') + '> Open for applications</label>' +
      '<label class="hq-check"><input type="checkbox" name="cross_post_community"' + (p.cross_post_community ? ' checked' : '') + '> Also post to the community feed</label>' +
      '<button type="submit" class="hq-btn hq-btn--go">' + (p.id ? 'Save position' : 'Add position') + '</button>' + (p.id ? '<button type="button" class="hq-btn" data-more-cancel>Cancel</button>' : '') + '</form>';
  }
  function renderRecruiting(el) {
    var list = rec.positions.length ? '<ul class="hq-feed">' + rec.positions.map(function (p) {
      var meta = [p.role_category && p.role_category !== 'OTHER' ? p.role_category : '', p.rank_requirement, p.region, p.platform].filter(Boolean).join(' · ');
      return '<li><span class="hq-ai">' + ico('user-plus') + '</span><span class="hq-feed__t"><b>' + esc(p.title) + '</b><small>' + esc(meta || 'No requirements set') + '</small>' + (p.short_pitch ? '<small>' + esc(p.short_pitch) + '</small>' : '') + '</span>' +
        '<span class="hq-chip ' + (p.is_active ? 'is-go' : '') + '">' + (p.is_active ? 'Open' : 'Closed') + '</span>' +
        '<span class="hq-rowact"><button type="button" class="hq-btn" data-pos-edit="' + p.id + '">Edit</button><button type="button" class="hq-btn is-bad" data-pos-del="' + p.id + '">Remove</button></span></li>';
    }).join('') + '</ul>' : blank('user-plus', 'No open positions', 'Add the roles you are recruiting for. Players can apply from your public page.');
    var reqs = rec.reqs.length ? '<ul class="hq-feed">' + rec.reqs.map(function (r) {
      return '<li><span class="hq-feed__t"><b>' + esc(r.label) + '</b><small>' + esc(r.value) + '</small></span><span class="hq-rowact"><button type="button" class="hq-btn is-bad" data-req-del="' + r.id + '">Remove</button></span></li>';
    }).join('') + '</ul>' : '<p class="hq-empty">Nothing listed yet. Add things like minimum rank, hours or language.</p>';
    el.innerHTML = '<div class="hq-two hq-two--top"><div><article class="hq-card"><h2>Open positions</h2>' + list + '</article></div>' +
      '<div><article class="hq-card" data-pos-form><h2>Add a position</h2>' + posForm() + '</article>' +
      '<article class="hq-card"><h2>What we look for</h2>' + reqs + '<form class="hq-form" data-more="requirement"><div class="hq-two">' + field('Label', 'label', '', 'maxlength="60" required placeholder="Minimum rank"') + field('Value', 'value', '', 'maxlength="120" required placeholder="Diamond"') + '</div><button type="submit" class="hq-btn hq-btn--go">Add requirement</button></form></article></div></div>';
  }

  /* ---------- Sponsors and Store (small lists with an add form) ---------- */
  var TIERS = [['partner', 'Partner'], ['gold', 'Gold sponsor'], ['silver', 'Silver sponsor'], ['bronze', 'Bronze sponsor'], ['community', 'Community sponsor']];
  var sp = [], mer = [];
  function loadSponsors() {
    var el = body('sponsors'); if (!el) return;
    H.get('sponsors/').then(function (d) { sp = d.sponsors || []; renderSponsors(el); }, function (e) { fail(el, e, loadSponsors); });
  }
  function sponsorForm(s) {
    s = s || {};
    return '<form class="hq-form" data-more="sponsor"><input type="hidden" name="id" value="' + esc(s.id || '') + '">' + field('Name', 'name', s.name, 'maxlength="80" required') + field('Website', 'url', s.url, 'type="url" maxlength="300" placeholder="https://"') + field('Logo link', 'logo_url', s.logo_url, 'type="url" maxlength="500" placeholder="https://"') +
      '<label>Level<select name="tier">' + opt(TIERS, s.tier || 'partner') + '</select></label><button type="submit" class="hq-btn hq-btn--go">' + (s.id ? 'Save sponsor' : 'Add sponsor') + '</button>' + (s.id ? '<button type="button" class="hq-btn" data-more-cancel>Cancel</button>' : '') + '</form>';
  }
  function renderSponsors(el) {
    var list = sp.length ? '<ul class="hq-feed">' + sp.map(function (s) {
      return '<li><span class="hq-ai">' + (safe(s.logo_url) ? '<img src="' + esc(s.logo_url) + '" alt="" loading="lazy" data-fallback="hide">' : ico('handshake')) + '</span><span class="hq-feed__t"><b>' + esc(s.name) + '</b><small>' + esc((TIERS.filter(function (t) { return t[0] === s.tier; })[0] || ['', 'Partner'])[1]) + (safe(s.url) ? ' · ' + esc(s.url) : '') + '</small></span>' +
        '<span class="hq-rowact"><button type="button" class="hq-btn" data-sp-edit="' + esc(s.id) + '">Edit</button><button type="button" class="hq-btn is-bad" data-sp-del="' + esc(s.id) + '">Remove</button></span></li>';
    }).join('') + '</ul>' : blank('handshake', 'No sponsors yet', 'Add the partners that back your team. They show on your public page.');
    el.innerHTML = '<div class="hq-two hq-two--top"><article class="hq-card"><h2>Your sponsors</h2>' + list + '</article><article class="hq-card" data-sp-form><h2>Add a sponsor</h2>' + sponsorForm() + '</article></div>';
  }
  function loadStore() {
    var el = body('store'); if (!el) return;
    H.get('merch/').then(function (d) { mer = d.merch || []; renderStore(el); }, function (e) { fail(el, e, loadStore); });
  }
  function merchForm(m) {
    m = m || {};
    return '<form class="hq-form" data-more="merch"><input type="hidden" name="id" value="' + esc(m.id || '') + '">' + field('Item name', 'name', m.name, 'maxlength="80" required') + field('Price', 'price', m.price, 'maxlength="20" placeholder="BDT 800"') + field('Buy link', 'url', m.url, 'type="url" maxlength="300" placeholder="https://"') + field('Photo link', 'image_url', m.image_url, 'type="url" maxlength="300" placeholder="https://"') +
      '<button type="submit" class="hq-btn hq-btn--go">' + (m.id ? 'Save item' : 'Add item') + '</button>' + (m.id ? '<button type="button" class="hq-btn" data-more-cancel>Cancel</button>' : '') + '</form>';
  }
  function renderStore(el) {
    var list = mer.length ? '<ul class="hq-feed">' + mer.map(function (m) {
      return '<li><span class="hq-ai">' + (safe(m.image_url) ? '<img src="' + esc(m.image_url) + '" alt="" loading="lazy" data-fallback="hide">' : ico('shopping-bag')) + '</span><span class="hq-feed__t"><b>' + esc(m.name) + '</b><small>' + esc(m.price || 'No price') + (safe(m.url) ? ' · ' + esc(m.url) : '') + '</small></span>' +
        '<span class="hq-rowact"><button type="button" class="hq-btn" data-me-edit="' + esc(m.id) + '">Edit</button><button type="button" class="hq-btn is-bad" data-me-del="' + esc(m.id) + '">Remove</button></span></li>';
    }).join('') + '</ul>' : blank('shopping-bag', 'No items yet', 'Add a jersey, a mousepad or anything fans can buy. Link to where you sell it.');
    el.innerHTML = '<div class="hq-two hq-two--top"><article class="hq-card"><h2>Your items</h2>' + list + '</article><article class="hq-card" data-me-form><h2>Add an item</h2>' + merchForm() + '</article></div>';
  }

  /* ---------- Team story (Trophies) ---------- */
  var ms = [], msheet = document.getElementById('hq-milestone');
  function loadStory() {
    var el = $('[data-journey-body]'); if (!el) return;
    H.get('journey/').then(function (d) {
      ms = d.milestones;
      el.innerHTML = ms.length ? '<ul class="hq-feed">' + ms.map(function (m) {
        return '<li><span class="hq-ai">' + ico({ TROPHY: 'trophy', TRANSFER: 'user-plus', RANK_UP: 'trending-up' }[m.milestone_type] || 'flag-triangle-right') + '</span><span class="hq-feed__t"><b>' + esc(m.title) + '</b><small>' + esc(new Date(m.milestone_date + 'T00:00').toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })) + '</small>' + (m.description ? '<small>' + esc(m.description) + '</small>' : '') + '</span>' +
          (m.is_visible ? '' : '<span class="hq-chip">Hidden</span>') +
          '<span class="hq-rowact"><button type="button" class="hq-btn" data-ms-toggle="' + m.id + '">' + (m.is_visible ? 'Hide' : 'Show') + '</button><button type="button" class="hq-btn" data-ms-edit="' + m.id + '">Edit</button><button type="button" class="hq-btn is-bad" data-ms-del="' + m.id + '">Remove</button></span></li>';
      }).join('') + '</ul>' : '<p class="hq-empty">Nothing added yet.</p>';
    }, function (e) { fail(el, e, loadStory); });
  }
  function editStory(m) {
    var f = $('form', msheet); f.reset();
    ['id', 'title', 'milestone_date', 'milestone_type', 'description'].forEach(function (k) { if (m) f.elements[k].value = m[k]; else if (k === 'id') f.elements[k].value = ''; });
    msheet.showModal();
  }

  /* ---------- Loading ---------- */
  var loaded = {}, LOAD = { recruiting: loadRecruiting, sponsors: loadSponsors, store: loadStore, trophies: loadStory };
  document.addEventListener('hq:show', function (e) { var n = e.detail; if (LOAD[n] && !loaded[n]) { loaded[n] = true; LOAD[n](); } });
  function reload(n) { loaded[n] = false; document.dispatchEvent(new CustomEvent('hq:show', { detail: n })); }
  var cur = $$('[data-hq-panel]').filter(function (x) { return !x.hidden; })[0];
  if (cur && LOAD[cur.dataset.hqPanel]) { loaded[cur.dataset.hqPanel] = true; LOAD[cur.dataset.hqPanel](); }

  /* The suspended-members card belongs on the Roster tab. */
  var extra = $('.hq-panel-extra'), rp = $('[data-hq-panel="roster"]');
  if (extra && rp) { while (extra.firstChild) rp.appendChild(extra.firstChild); extra.remove(); }

  /* ---------- Actions ---------- */
  function swapForm(sel, html, host) { var c = $(sel); if (!c) return; $('form', c).outerHTML = html; $('h2', c).textContent = host; c.scrollIntoView({ behavior: 'smooth', block: 'center' }); }
  document.addEventListener('click', function (e) {
    var t = e.target, b;
    if ((b = t.closest('[data-pos-edit]'))) { var p = rec.positions.filter(function (x) { return String(x.id) === b.dataset.posEdit; })[0]; if (p) swapForm('[data-pos-form]', posForm(p), 'Edit position'); return; }
    if ((b = t.closest('[data-sp-edit]'))) { var s = sp.filter(function (x) { return String(x.id) === b.dataset.spEdit; })[0]; if (s) swapForm('[data-sp-form]', sponsorForm(s), 'Edit sponsor'); return; }
    if ((b = t.closest('[data-me-edit]'))) { var m = mer.filter(function (x) { return String(x.id) === b.dataset.meEdit; })[0]; if (m) swapForm('[data-me-form]', merchForm(m), 'Edit item'); return; }
    if (t.closest('[data-ms-add]')) { editStory(null); return; }
    if ((b = t.closest('[data-ms-edit]'))) { editStory(ms.filter(function (x) { return String(x.id) === b.dataset.msEdit; })[0]); return; }
    if ((b = t.closest('[data-ms-toggle]'))) { H.busy(b, H.api('journey/' + b.dataset.msToggle + '/toggle/')).then(loadStory, function () {}); return; }
    if (t.closest('[data-more-cancel]')) { var host = t.closest('[data-p]'); reload(host.dataset.p); return; }
    function del(btn, what, path, panel) {
      H.ask({ title: 'Remove this ' + what + '?', text: 'It disappears from your public team page.', ok: 'Remove' }).then(function (y) {
        if (y) H.busy(btn, H.api(path)).then(function () { H.toast('Removed'); reload(panel); }, function () {});
      });
    }
    if ((b = t.closest('[data-pos-del]'))) { del(b, 'position', 'recruitment/positions/' + b.dataset.posDel + '/delete/', 'recruiting'); return; }
    if ((b = t.closest('[data-ms-del]'))) { del(b, 'moment', 'journey/' + b.dataset.msDel + '/delete/', 'trophies'); return; }
    if ((b = t.closest('[data-req-del]'))) { del(b, 'requirement', 'recruitment/requirements/' + b.dataset.reqDel + '/delete/', 'recruiting'); return; }
    if ((b = t.closest('[data-sp-del]'))) { del(b, 'sponsor', 'sponsors/' + encodeURIComponent(b.dataset.spDel) + '/delete/', 'sponsors'); return; }
    if ((b = t.closest('[data-me-del]'))) { del(b, 'item', 'merch/' + encodeURIComponent(b.dataset.meDel) + '/delete/', 'store'); return; }
    if ((b = t.closest('[data-pay-remove]'))) {
      H.ask({ title: 'Remove this payout method?', text: 'Prize money cannot be sent here until you add it again.', ok: 'Remove' }).then(function (y) {
        if (y) H.busy(b, H.api('payment-methods/', { method: b.dataset.payRemove, action: 'remove' })).then(function () { H.toast('Removed'); location.reload(); }, function () {});
      });
      return;
    }
    if ((b = t.closest('[data-reinstate]'))) { status(b.dataset.reinstate, { status: 'ACTIVE' }, b, 'Member reinstated'); return; }
    if (t.closest('[data-m-suspend]')) {
      var mem = H.member && H.member(); if (!mem) return;
      var sh = document.getElementById('hq-member'); if (sh && sh.open) sh.close();
      var d = document.getElementById('hq-suspend'); d.dataset.mid = mem.id; if (d.showModal) d.showModal();
    }
  });

  /* Suspend and reinstate use the form endpoint, so this one posts form fields rather than JSON. */
  function status(id, fields, btn, done) {
    var fd = new URLSearchParams(fields); if (btn) btn.disabled = true;
    return fetch(H.API + 'members/' + id + '/status/', { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRFToken': H.CSRF, 'Content-Type': 'application/x-www-form-urlencoded' }, body: fd.toString() })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok || d.error) throw new Error(d.error || 'Could not update this member.'); return d; }); })
      .then(function () { H.toast(done); setTimeout(function () { location.reload(); }, 600); }, function (err) { if (btn) btn.disabled = false; H.toast(err.message, true); });
  }

  document.addEventListener('submit', function (e) {
    var f = e.target, k;
    if (f.matches('[data-suspend-form]')) {
      e.preventDefault(); var dlg = document.getElementById('hq-suspend'), v = {};
      new FormData(f).forEach(function (val, key) { if (val !== '') v[key] = val; });
      v.status = 'SUSPENDED'; status(dlg.dataset.mid, v, $('[type=submit]', f), 'Member suspended'); return;
    }
    if (f.matches('[data-pay]')) {
      e.preventDefault(); var kind = f.dataset.pay, body = { method: kind, action: 'save' };
      new FormData(f).forEach(function (val, key) { body[key] = String(val).trim(); });
      H.busy($('[type=submit]', f), H.api('payment-methods/', body)).then(function () { H.toast('Saved'); setTimeout(function () { location.reload(); }, 500); }, function () {});
      return;
    }
    if (!(k = f.dataset.more)) return;
    e.preventDefault();
    var o = {}; new FormData(f).forEach(function (val, key) { o[key] = typeof val === 'string' ? val.trim() : val; });
    if (!o.id) delete o.id;
    var call, panel;
    if (k === 'position') { o.is_active = !!f.elements.is_active.checked; o.cross_post_community = !!f.elements.cross_post_community.checked; call = H.api('recruitment/positions/save/', o); panel = 'recruiting'; }
    else if (k === 'requirement') { call = H.api('recruitment/requirements/save/', o); panel = 'recruiting'; }
    else if (k === 'sponsor') { call = H.api('sponsors/save/', o); panel = 'sponsors'; }
    else if (k === 'milestone') { var old = ms.filter(function (x) { return String(x.id) === o.id; })[0]; o.is_visible = old ? old.is_visible : true; call = H.api('journey/save/', o).then(function (d) { msheet.close(); return d; }); panel = 'trophies'; }
    else if (k === 'merch') { call = H.api('merch/save/', o); panel = 'store'; }
    else return;
    H.busy($('[type=submit]', f), call).then(function (d) { H.toast(d.message || 'Saved'); reload(panel); }, function () {});
  });
})();
