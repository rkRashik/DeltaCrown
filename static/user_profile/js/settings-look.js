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
      empty.hidden = shown > 0;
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

  function start() {
    heroIcons();
    cardChips();
    ghosts();
    passwordFold();
    quietHours();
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
