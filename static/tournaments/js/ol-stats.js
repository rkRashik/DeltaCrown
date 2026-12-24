/* Event stats behaviour (partials/_stats_board.html): filter chips, "Show all" and share images.
   Delegated, so it works when the Hub swaps tabs in and on the Detail page. */
(function () {
  'use strict';

  function shareData() {
    const node = document.getElementById('ost-share');
    if (!node) return null;
    try { return JSON.parse(node.textContent); } catch (e) { return null; }
  }

  document.addEventListener('click', function (event) {
    const chip = event.target.closest('[data-ost-group]');
    if (chip) {
      const root = chip.closest('[data-ost]');
      const group = chip.getAttribute('data-ost-group');
      root.querySelectorAll('[data-ost-group]').forEach(function (c) { c.setAttribute('aria-pressed', String(c === chip)); });
      root.querySelectorAll('.ost-board').forEach(function (b) { b.hidden = !!group && b.dataset.group !== group; });
      return;
    }
    const more = event.target.closest('[data-ost-more]');
    if (more) {
      const box = more.closest('.ost-board, .ost-hero__chase');
      const open = more.getAttribute('aria-expanded') !== 'true';
      box.querySelectorAll('[data-extra]').forEach(function (row) { row.hidden = !open; });
      more.setAttribute('aria-expanded', String(open));
      if (!more.dataset.label) more.dataset.label = more.textContent;
      more.textContent = open ? 'Show less' : more.dataset.label;
      return;
    }
    const share = event.target.closest('[data-ost-share]');
    if (share) {
      const data = shareData();
      const board = data && data.boards && data.boards[share.getAttribute('data-ost-share')];
      if (!board || !window.OLShareCard) return;
      window.OLShareCard.open({ event: data.event, game: data.game, url: data.url, title: board.title,
        unit: board.unit, note: board.note, lower: board.lower, rows: board.rows });
    }
  });
})();
