/* Rankings: filter the loaded list by game and search, in the browser. */
(function () {
  var root = document.querySelector('[data-lb]'), list = root && root.querySelector('[data-lb-list]');
  if (!list) return;
  var rows = [].slice.call(list.children), empty = root.querySelector('[data-lb-empty]');
  var search = root.querySelector('[data-lb-search]'), dlg = root.querySelector('[data-th-pick]');
  var game = '', q = '';
  var apply = function () {
    var shown = 0;
    rows.forEach(function (r) {
      var ok = (!game || r.dataset.game === game) && (!q || r.dataset.name.indexOf(q) > -1);
      r.hidden = !ok; if (ok) shown++;
    });
    if (empty) empty.hidden = shown > 0;
  };
  search.addEventListener('input', function () { q = search.value.trim().toLowerCase(); apply(); });
  var pick = function (a) {
    game = a.dataset.lbGame || '';
    dlg.querySelectorAll('[data-lb-game]').forEach(function (t) { t.classList.toggle('is-on', t === a); });
    var btn = root.querySelector('[data-th-open]');
    btn.querySelector('[data-th-cur-name]').textContent = a.dataset.name;
    var lg = btn.querySelector('[data-th-cur-logo]'); lg.innerHTML = a.querySelector('.th-logo').innerHTML;
    lg.style.setProperty('--gc', a.style.getPropertyValue('--gc') || '#e2b761');
    apply();
  };
  dlg.addEventListener('click', function (e) {
    var a = e.target.closest('[data-lb-game]'); if (!a) return;
    e.preventDefault(); pick(a); dlg.close();
  });
  // A shared link like ?game=VAL opens already filtered.
  var want = new URLSearchParams(location.search).get('game');
  if (want) {
    var t = dlg.querySelector('[href$="game=' + encodeURIComponent(want) + '"]'); if (t) pick(t);
  }
})();
