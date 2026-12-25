/* Settings look: a big icon beside each section title, and a search box that filters
   the sidebar and the phone list. Display only: no saves, no contract changes. */
(function () {
  'use strict';

  function heroIcons() {
    document.querySelectorAll('#settings-page-shell .tab-section[id^="tab-"]').forEach(function (section) {
      var key = section.id.slice(4);
      var src = document.querySelector('aside .nav-btn[data-target="' + key + '"] > i:first-child');
      var head = section.querySelector('h1, h2');
      if (!src || !head || head.querySelector('.st-hero-ico')) return;
      var tile = document.createElement('span');
      tile.className = 'st-hero-ico';
      tile.dataset.k = key;
      tile.setAttribute('aria-hidden', 'true');
      var glyph = document.createElement('i');
      glyph.className = src.className.replace(/\bw-\d+\b|\btext-center\b/g, '').trim();
      tile.appendChild(glyph);
      head.classList.add('st-hero-head');
      head.prepend(tile);
    });
  }

  function search(container, items, groupsOf, place) {
    if (!container || !items.length) return;
    var box = document.createElement('label');
    box.className = 'st-search';
    box.innerHTML = '<i class="fa-solid fa-magnifying-glass" aria-hidden="true"></i><input type="search" placeholder="Search settings" aria-label="Search settings" autocomplete="off">';
    var empty = document.createElement('p');
    empty.className = 'st-search-empty';
    empty.textContent = 'No matching settings';
    empty.hidden = true;
    place(box);
    box.after(empty);
    var input = box.querySelector('input');
    var deepCount = deepSearch(box, input);
    input.addEventListener('input', function () {
      var q = input.value.trim().toLowerCase();
      var shown = 0;
      items.forEach(function (el) {
        var hit = !q || el.textContent.toLowerCase().indexOf(q) > -1;
        if (hit) { el.removeAttribute('data-st-hidden'); shown++; } else el.setAttribute('data-st-hidden', '');
      });
      groupsOf().forEach(function (g) {
        var any = g.querySelector('.nav-btn:not([data-st-hidden]), .st-m-row:not([data-st-hidden])');
        if (any) g.removeAttribute('data-st-hidden'); else g.setAttribute('data-st-hidden', '');
      });
      empty.hidden = shown > 0 || deepCount() > 0;
    });
  }


  // "All set" / "2 to fill" chip on each card title, so people see what is left to add.
  var CARD_FORMS = '#identity-form, #connections-form, #about-form, #career-form, #loadout-form, #stream-form';
  var FIELD = 'input[type="text"], input[type="email"], input[type="tel"], input[type="url"], input[type="date"], input:not([type]), textarea, select';

  function fieldsOf(card) {
    return Array.prototype.filter.call(card.querySelectorAll(FIELD), function (f) {
      return f.name && !f.disabled && f.type !== 'hidden' && f.offsetParent !== null;
    });
  }

  function paintChip(card) {
    var chip = card.querySelector(':scope > h3 > .st-card-chip, :scope > div > h3 > .st-card-chip');
    if (!chip) return;
    var empty = fieldsOf(card).filter(function (f) { return !String(f.value || '').trim(); }).length;
    chip.textContent = empty ? empty + ' to fill' : 'All set';
    chip.classList.toggle('is-done', !empty);
  }

  function cardChips() {
    document.querySelectorAll(CARD_FORMS).forEach(function (form) {
      form.querySelectorAll('.glass-panel').forEach(function (card) {
        var h3 = card.querySelector(':scope > h3, :scope > div > h3');
        if (!h3 || h3.querySelector('.st-card-chip') || !fieldsOf(card).length) return;
        var chip = document.createElement('span');
        chip.className = 'st-card-chip';
        h3.appendChild(chip);
        paintChip(card);
      });
      form.addEventListener('input', function (e) { var c = e.target.closest('.glass-panel'); if (c) paintChip(c); });
      form.addEventListener('change', function (e) { var c = e.target.closest('.glass-panel'); if (c) paintChip(c); });
    });
  }

  // Faint copy of each card's title icon in its corner.
  function ghosts() {
    document.querySelectorAll('#settings-content-main .tab-section .glass-panel').forEach(function (card) {
      var icon = card.querySelector(':scope > h3 > i, :scope > div > h3 > i, :scope > h2 > i');
      if (!icon || card.querySelector(':scope > .st-ghost')) return;
      var g = document.createElement('span');
      g.className = 'st-ghost';
      g.setAttribute('aria-hidden', 'true');
      var i = document.createElement('i');
      i.className = icon.className.replace(/\btext-[\w\-\/]+/g, '').trim();
      g.appendChild(i);
      card.classList.add('st-has-ghost');
      card.prepend(g);
    });
  }

  // Change password opens on request instead of showing three empty boxes.
  function passwordFold() {
    var form = document.getElementById('change-password-form');
    var card = form && form.closest('.glass-panel');
    var head = card && card.querySelector(':scope > h3');
    if (!head || head.querySelector('.st-fold')) return;
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'st-btn st-btn--edit st-fold';
    b.setAttribute('aria-expanded', 'false');
    b.setAttribute('aria-controls', 'change-password-form');
    b.innerHTML = '<span>Change</span>';
    head.appendChild(b);
    var note = document.createElement('p');
    note.className = 'st-fold-note';
    note.textContent = 'Use a password you do not use anywhere else.';
    head.after(note);
    form.hidden = true;
    b.addEventListener('click', function () {
      var open = form.hidden;
      form.hidden = !open;
      note.hidden = open;
      b.setAttribute('aria-expanded', String(open));
      b.querySelector('span').textContent = open ? 'Close' : 'Change';
      if (open) { var f = form.querySelector('input:not([type=hidden])'); if (f) f.focus(); }
      else form.reset();
    });
  }

  // Quiet hours times only matter while quiet hours are on.
  function quietHours() {
    var t = document.querySelector('#notifications-form input[name="quiet_hours_enabled"]');
    var start = document.querySelector('#notifications-form input[name="quiet_hours_start"]');
    var grid = start && start.closest('.grid');
    if (!t || !grid) return;
    var hint = grid.nextElementSibling && grid.nextElementSibling.tagName === 'P' ? grid.nextElementSibling : null;
    // style, not hidden: Tailwind's .grid display rule beats the hidden attribute
    function paint() { grid.style.display = t.checked ? '' : 'none'; if (hint) hint.style.display = t.checked ? '' : 'none'; }
    t.addEventListener('change', paint);
    paint();
  }


  // Profile: the photo card doubles as a live preview of name and bio while you type.
  function profilePreview() {
    var meta = document.querySelector('#tab-identity .st-cover-meta');
    var form = document.getElementById('identity-form');
    if (!meta || !form || meta.querySelector('.st-cover-bio')) return;
    var name = meta.querySelector('b');
    var dn = form.querySelector('[name="display_name"]');
    var bio = form.querySelector('[name="bio"]');
    var tag = document.createElement('span');
    tag.className = 'st-preview-tag';
    tag.textContent = 'How visitors see you';
    meta.prepend(tag);
    var line = document.createElement('p');
    line.className = 'st-cover-bio';
    meta.appendChild(line);
    function paint() {
      if (dn && name) name.textContent = dn.value.trim() || name.textContent;
      var b = bio ? bio.value.trim() : '';
      line.textContent = b || 'No bio yet. Use Edit below to add one.';
      line.classList.toggle('is-empty', !b);
    }
    [dn, bio].forEach(function (el) { if (el) { el.addEventListener('input', paint); el.addEventListener('change', paint); } });
    paint();
  }

  // Privacy: three presets that set the switches at once; each switch still saves through the page's own handler.
  var PERSONAL = ['show_real_name', 'show_email', 'show_phone', 'show_age', 'show_gender', 'show_nationality', 'show_country', 'show_preferred_contact'];
  var CONTACT = ['show_real_name', 'show_email', 'show_phone', 'show_preferred_contact'];
  var PRESETS = [
    { id: 'public', label: 'Public', icon: 'fa-earth-asia', note: 'Your games, teams and results are visible. Contact details stay hidden.',
      value: function (n) { if (n === 'is_private_account') return false; if (CONTACT.indexOf(n) > -1) return false; return true; } },
    { id: 'balanced', label: 'Balanced', icon: 'fa-scale-balanced', note: 'Games, teams and results are visible. Personal details are hidden.',
      value: function (n) { if (n === 'is_private_account' || n === 'show_inventory_value') return false; if (PERSONAL.indexOf(n) > -1) return false; return true; } },
    { id: 'private', label: 'Private', icon: 'fa-lock', note: 'Only you see your details. Teams can still invite you.',
      value: function (n) { if (n === 'is_private_account') return true; return n === 'allow_team_invites' || n === 'allow_friend_requests'; } },
  ];

  function privacyPresets() {
    var form = document.getElementById('privacy-form');
    if (!form || form.querySelector('.st-presets')) return;
    var boxes = Array.prototype.filter.call(form.querySelectorAll('input[type="checkbox"]'), function (b) {
      return /^(show_|allow_|is_private_account$)/.test(b.name);
    });
    if (!boxes.length) return;
    var card = document.createElement('div');
    card.className = 'glass-panel p-6 st-presets';
    card.innerHTML = '<h3 class="font-bold text-white text-lg">Quick setup</h3><p>Pick a starting point, then fine-tune any switch below. Changes save straight away.</p><div class="st-presets__row" role="group" aria-label="Privacy presets"></div>';
    var row = card.querySelector('.st-presets__row');
    function current() {
      var hit = PRESETS.filter(function (p) { return boxes.every(function (b) { return b.checked === p.value(b.name); }); })[0];
      row.querySelectorAll('button').forEach(function (btn) { btn.setAttribute('aria-pressed', hit && btn.dataset.preset === hit.id ? 'true' : 'false'); });
    }
    PRESETS.forEach(function (p) {
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'st-preset';
      btn.dataset.preset = p.id;
      btn.innerHTML = '<i class="fa-solid ' + p.icon + '" aria-hidden="true"></i><b></b><small></small>';
      btn.querySelector('b').textContent = p.label;
      btn.querySelector('small').textContent = p.note;
      btn.addEventListener('click', function () {
        boxes.forEach(function (b) {
          var want = p.value(b.name);
          if (b.checked !== want) { b.checked = want; b.dispatchEvent(new Event('change', { bubbles: true })); }
        });
        current();
      });
      row.appendChild(btn);
    });
    var anchor = form.querySelector('.glass-panel');
    form.insertBefore(card, anchor || null);
    form.addEventListener('change', current);
    current();
  }

  // Phone list: game chips take the game's own colour (set here, not inline, for the CSP).
  function gameChips() {
    document.querySelectorAll('.st-m-game[data-color]').forEach(function (g) {
      if (/^#[0-9a-f]{3,8}$/i.test(g.dataset.color)) g.style.setProperty('--g', g.dataset.color);
    });
  }

  // Gift and trade: pick items from your inventory instead of typing their code.
  function itemPickers() {
    var list = document.getElementById('inventory-list');
    var inputs = document.querySelectorAll('#gift-form [name="item_slug"], #trade-form [name="offered_item_slug"]');
    if (!list || !inputs.length) return;
    var dl = document.createElement('datalist');
    dl.id = 'st-inventory-items';
    document.body.appendChild(dl);
    inputs.forEach(function (i) { i.setAttribute('list', dl.id); i.setAttribute('autocomplete', 'off'); });
    function fill() {
      var search = document.getElementById('inventory-search');
      if (search && search.value) return; // keep the full list, not a filtered one
      var items = list._filteredItems || [];
      if (!items.length) return;
      dl.innerHTML = '';
      items.forEach(function (it) {
        if (!it.item_slug) return;
        var o = document.createElement('option');
        o.value = it.item_slug;
        o.label = it.item_name + ' (' + it.quantity + ')';
        o.textContent = o.label;
        dl.appendChild(o);
      });
    }
    new MutationObserver(fill).observe(list, { childList: true });
    fill();
  }

  // Search inside sections, the way phone settings apps do: cards, fields and switches, with where they live.
  var index = null;
  // Action buttons worth finding by name (photo, cover, password, sessions, passports).
  var ACTIONS = '.dc-cover-change, .st-fold, button[onclick*="logout" i], #tab-security button:not([type="submit"]):not(.st-btn), #tab-passports button.gp-add-btn';
  function textOf(el) {
    var c = el.cloneNode(true);
    c.querySelectorAll('.st-card-chip, .st-btn, .st-saved-mark, .st-ghost, i, svg, span.text-gray-500, span.text-xs').forEach(function (x) { x.remove(); });
    return c.textContent.replace(/\s+/g, ' ').replace(/\*$/, '').trim();
  }
  function sectionName(key) {
    var nav = document.querySelector('aside .nav-btn[data-target="' + key + '"], #mobile-settings-index .st-m-row[data-target="' + key + '"] .st-m-label');
    return nav ? textOf(nav).replace(/\s*\d+$/, '') : key; // drop unread badges
  }
  function buildIndex() {
    index = [];
    var seen = {};
    document.querySelectorAll('#settings-page-shell .tab-section[id^="tab-"]').forEach(function (sec) {
      var key = sec.id.slice(4);
      var sname = sectionName(key);
      function add(el, title) {
        if (!title || title.length > 60) return;
        var card = el.closest('.glass-panel');
        var head = card && card.querySelector(':scope > h3, :scope > div > h3');
        var cardTitle = head && head !== el ? textOf(head) : '';
        var id = key + '|' + title.toLowerCase();
        if (seen[id]) return;
        seen[id] = 1;
        index.push({ key: key, title: title, crumb: sname + (cardTitle && cardTitle !== title ? ' \u203A ' + cardTitle : ''), hay: (title + ' ' + cardTitle + ' ' + sname).toLowerCase() });
      }
      sec.querySelectorAll('h3').forEach(function (h) { if (!h.closest('dialog, [role="dialog"], .hidden')) add(h, textOf(h)); });
      sec.querySelectorAll('.z-label').forEach(function (l) { if (!l.closest('dialog, [role="dialog"]')) add(l, textOf(l)); });
      sec.querySelectorAll('.z-toggle-wrapper').forEach(function (w) {
        var t = w.previousElementSibling;
        if (t) add(t, textOf(t.querySelector('h4, b, strong, span') || t));
      });
      sec.querySelectorAll(ACTIONS).forEach(function (b) { if (!b.closest('dialog, [role="dialog"]')) add(b, textOf(b)); });
    });
  }
  function findTarget(key, title) {
    var sec = document.getElementById('tab-' + key);
    if (!sec) return null;
    var els = sec.querySelectorAll('h3, .z-label, .z-toggle-wrapper, ' + ACTIONS);
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      var src = el.classList.contains('z-toggle-wrapper') ? el.previousElementSibling : el;
      if (!src) continue;
      var t = textOf(el.classList.contains('z-toggle-wrapper') ? (src.querySelector('h4, b, strong, span') || src) : src);
      if (t !== title) continue;
      if (el.matches(ACTIONS)) return el.getClientRects().length ? el : el.closest('.glass-panel');
      return el.classList.contains('z-toggle-wrapper') ? el.parentElement : (el.classList.contains('z-label') ? el.parentElement : el.closest('.glass-panel') || el);
    }
    return null;
  }
  function reveal() {
    var raw = sessionStorage.getItem('st-find');
    if (!raw) return;
    var want;
    try { want = JSON.parse(raw); } catch (e) { sessionStorage.removeItem('st-find'); return; }
    var el = findTarget(want.k, want.t);
    // getClientRects, not offsetParent: the phone detail view is a fixed layer
    if (!el || !el.getClientRects().length) return; // section not open yet: a later call will try again
    sessionStorage.removeItem('st-find');
    el.scrollIntoView({ block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
    el.classList.remove('st-found');
    void el.offsetWidth;
    el.classList.add('st-found');
    setTimeout(function () { el.classList.remove('st-found'); }, 2200);
  }
  function go(hit) {
    sessionStorage.setItem('st-find', JSON.stringify({ k: hit.key, t: hit.title }));
    // Clear the filter first: it may have hidden the very row we need to open.
    document.querySelectorAll('#settings-page-shell .st-search input').forEach(function (i) {
      if (i.value) { i.value = ''; i.dispatchEvent(new Event('input', { bubbles: true })); }
    });
    var navs = document.querySelectorAll('aside .nav-btn[data-target="' + hit.key + '"], #mobile-settings-index .st-m-row[data-target="' + hit.key + '"]');
    var nav = Array.prototype.filter.call(navs, function (n) { return n.getClientRects().length; })[0] || navs[0];
    if (nav) nav.click();
    [250, 600, 1100].forEach(function (ms) { setTimeout(reveal, ms); });
  }
  function deepSearch(box, input) {
    var panel = document.createElement('div');
    panel.className = 'st-results';
    panel.setAttribute('role', 'listbox');
    panel.hidden = true;
    box.after(panel);
    input.setAttribute('aria-controls', panel.id = 'st-results-' + Math.random().toString(36).slice(2, 7));
    var hits = [], active = -1;
    function paint() {
      panel.querySelectorAll('.st-result').forEach(function (r, i) { r.classList.toggle('is-active', i === active); r.setAttribute('aria-selected', i === active ? 'true' : 'false'); });
    }
    function render() {
      var q = input.value.trim().toLowerCase();
      panel.innerHTML = '';
      active = -1;
      if (q.length < 2) { panel.hidden = true; hits = []; return; }
      if (!index) buildIndex();
      var words = q.split(/\s+/);
      hits = index.filter(function (e) { return words.every(function (w) { return e.hay.indexOf(w) > -1; }); })
        .map(function (e) { var t = e.title.toLowerCase(); return { e: e, s: t.indexOf(q) === 0 ? 0 : t.indexOf(q) > -1 ? 1 : e.hay.indexOf(q) > -1 ? 2 : 3 }; });
      // When the whole phrase matches somewhere, loose word-by-word matches are noise.
      if (hits.some(function (x) { return x.s < 3; })) hits = hits.filter(function (x) { return x.s < 3; });
      hits = hits.sort(function (a, b) { return a.s - b.s; }).slice(0, 8).map(function (x) { return x.e; });
      if (!hits.length) { panel.hidden = true; return; }
      hits.forEach(function (h, i) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'st-result';
        b.setAttribute('role', 'option');
        b.innerHTML = '<i class="fa-solid fa-arrow-turn-down fa-rotate-90" aria-hidden="true"></i><span><b></b><small></small></span>';
        b.querySelector('b').textContent = h.title;
        b.querySelector('small').textContent = h.crumb;
        b.addEventListener('mousedown', function (e) { e.preventDefault(); });
        b.addEventListener('click', function () { panel.hidden = true; go(h); });
        b.addEventListener('mouseenter', function () { active = i; paint(); });
        panel.appendChild(b);
      });
      panel.hidden = false;
    }
    input.addEventListener('input', render);
    input.addEventListener('focus', render);
    input.addEventListener('blur', function () { setTimeout(function () { panel.hidden = true; }, 150); });
    input.addEventListener('keydown', function (e) {
      if (panel.hidden || !hits.length) return;
      if (e.key === 'ArrowDown') { active = (active + 1) % hits.length; paint(); e.preventDefault(); }
      else if (e.key === 'ArrowUp') { active = (active - 1 + hits.length) % hits.length; paint(); e.preventDefault(); }
      else if (e.key === 'Enter') { e.preventDefault(); panel.hidden = true; go(hits[Math.max(active, 0)]); }
      else if (e.key === 'Escape') { panel.hidden = true; }
    });
    return function () { return hits.length; };
  }

  function start() {
    heroIcons();
    cardChips();
    ghosts();
    passwordFold();
    quietHours();
    profilePreview();
    privacyPresets();
    gameChips();
    itemPickers();
    setTimeout(reveal, 700);
    var side = document.querySelector('#settings-page-shell aside > div');
    if (side) {
      search(side, Array.prototype.slice.call(side.querySelectorAll('.nav-btn')),
        function () { return Array.prototype.slice.call(side.children).filter(function (c) { return c.querySelector('.nav-btn'); }); },
        function (box) { side.prepend(box); });
    }
    var idx = document.getElementById('mobile-settings-index');
    if (idx) {
      search(idx, Array.prototype.slice.call(idx.querySelectorAll('.st-m-row')),
        function () { return Array.prototype.slice.call(idx.querySelectorAll('.st-m-group, .st-m-list')); },
        function (box) { var t = idx.querySelector('.st-m-title'); if (t) t.after(box); else idx.prepend(box); });
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
