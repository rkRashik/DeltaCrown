/* Rankings: search the loaded page of teams, keep the chosen game in view, and share your rank. */
(function () {
  var root = document.querySelector('[data-lb]');
  if (!root) return;
  var rail = root.querySelector('[data-lb-games]');
  if (rail) {
    var on = rail.querySelector('.is-on');
    if (on && on.scrollIntoView) on.scrollIntoView({ block: 'nearest', inline: 'center' });
    rail.addEventListener('wheel', function (e) { if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) { rail.scrollLeft += e.deltaY; e.preventDefault(); } }, { passive: false });
  }
  var share = root.querySelector('[data-lb-share]');
  if (share) share.addEventListener('click', function () {
    var data = { title: share.dataset.title, url: location.href };
    if (navigator.share) navigator.share(data).catch(function () {});
    else if (navigator.clipboard) navigator.clipboard.writeText(data.url);
  });
  var list = root.querySelector('[data-lb-list]'), search = root.querySelector('[data-lb-search]');
  if (!list || !search) return;
  var rows = [].slice.call(list.children), empty = root.querySelector('[data-lb-empty]');
  search.addEventListener('input', function () {
    var q = search.value.trim().toLowerCase(), shown = 0;
    rows.forEach(function (r) { var ok = !q || r.dataset.name.indexOf(q) > -1; r.hidden = !ok; if (ok) shown++; });
    if (empty) empty.hidden = shown > 0;
  });
})();
