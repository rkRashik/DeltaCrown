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

  function start() {
    heroIcons();
    var side = document.querySelector('#settings-page-shell aside > div');
    if (side) {
      search(side, Array.prototype.slice.call(side.querySelectorAll('.nav-btn')),
        function () { return Array.prototype.slice.call(side.children).filter(function (c) { return c.querySelector('.nav-btn'); }); },
        function (box) { var me = side.querySelector('.st-me'); if (me) me.after(box); else side.prepend(box); });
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
