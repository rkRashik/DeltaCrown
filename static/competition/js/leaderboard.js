/* Rankings: search the loaded page of teams, and keep the chosen game in view in the game rail. */
(function () {
  var root = document.querySelector('[data-lb]');
  if (!root) return;
  var on = root.querySelector('[data-lb-games] .is-on');
  if (on && on.scrollIntoView) on.scrollIntoView({ block: 'nearest', inline: 'center' });
  var rail = root.querySelector('[data-lb-games]'), next = root.querySelector('[data-lb-next]');
  if (rail && next) {
    next.addEventListener('click', function () { rail.scrollBy({ left: rail.clientWidth * .7, behavior: 'smooth' }); });
    rail.addEventListener('wheel', function (e) { if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) { rail.scrollLeft += e.deltaY; e.preventDefault(); } }, { passive: false });
  }
  var list = root.querySelector('[data-lb-list]'), search = root.querySelector('[data-lb-search]');
  if (!list || !search) return;
  var rows = [].slice.call(list.children), empty = root.querySelector('[data-lb-empty]');
  search.addEventListener('input', function () {
    var q = search.value.trim().toLowerCase(), shown = 0;
    rows.forEach(function (r) { var ok = !q || r.dataset.name.indexOf(q) > -1; r.hidden = !ok; if (ok) shown++; });
    if (empty) empty.hidden = shown > 0;
  });
})();
