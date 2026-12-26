/* Find a team: swaps the server-rendered list in place, and sends the listing and invite forms. */
(function () {
  var root = document.querySelector('[data-ft]');
  if (!root) return;
  var search = root.querySelector('[data-ft-search]'), token = 0, timer;
  var parts = function (doc) { return doc.querySelectorAll('[data-ft-swap]'); };
  var centre = function () {
    var on = root.querySelector('.th-rail .is-on'), rail = on && on.parentNode;
    if (on) rail.scrollLeft = on.offsetLeft - (rail.clientWidth - on.offsetWidth) / 2;
  };

  function load(url, how) {
    var mine = ++token;
    root.classList.add('is-busy');
    fetch(url, { credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (html) {
        if (mine !== token) return;
        var next = parts(new DOMParser().parseFromString(html, 'text/html')), now = parts(root);
        if (next.length !== now.length) throw new Error('shape');
        now.forEach(function (el, i) { el.replaceWith(next[i]); });
        if (how !== 'back') history.pushState(null, '', url);
        if (how === 'top') root.scrollIntoView();
        centre();
        root.classList.remove('is-busy');
      })
      .catch(function () { if (mine === token) location.href = url; });
  }
  function send() {
    clearTimeout(timer);
    var q = new URLSearchParams(new FormData(root.querySelector('[data-ft-form]')));
    Array.from(q.keys()).forEach(function (k) { if (!q.get(k)) q.delete(k); });
    load('?' + q);
  }

  root.addEventListener('click', function (e) {
    var go = e.target.closest('[data-ft-go]');
    if (go && !(e.metaKey || e.ctrlKey || e.shiftKey || e.button)) {
      e.preventDefault();
      search.value = new URL(go.href).searchParams.get('q') || '';
      load(go.getAttribute('href'), go.dataset.ftGo);
      return;
    }
    var open = e.target.closest('[data-ft-open]'), inv = e.target.closest('[data-ft-invite]');
    if (open) document.getElementById(open.dataset.ftOpen).showModal();
    if (inv) {
      var d = document.getElementById('ft-inv');
      d.querySelector('[data-ft-name]').textContent = inv.dataset.name;
      d.querySelector('form').dataset.player = inv.dataset.ftInvite;
      d.querySelector('[data-ft-err]').hidden = true;
      d.showModal();
    }
    if (e.target.matches('dialog') || e.target.closest('[data-ft-close]')) e.target.closest('dialog').close();
    if (e.target.closest('[data-ft-unlist]')) save(e.target.closest('form'), root.querySelector('[data-ft-list-form]').dataset.url, { listed: false });
  });
  document.addEventListener('click', function (e) {
    root.querySelectorAll('.ft-match[open]').forEach(function (d) { if (!d.contains(e.target)) d.open = false; });
  });
  root.addEventListener('change', function (e) { if (e.target.closest('[data-ft-form]')) send(); });
  search.addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(send, 350); });
  window.addEventListener('popstate', function () {
    search.value = new URLSearchParams(location.search).get('q') || '';
    load(location.pathname + location.search, 'back');
  });

  function save(form, url, body) {
    var err = form.querySelector('[data-ft-err]'), buttons = form.querySelectorAll('button');
    err.hidden = true;
    buttons.forEach(function (b) { b.disabled = true; });
    fetch(url, {
      method: 'POST', credentials: 'same-origin', body: JSON.stringify(body),
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
    }).then(function (r) { return r.json().catch(function () { return {}; }); }).then(function (data) {
      if (!data.success) throw new Error(data.error || 'That did not work. Try again.');
      form.closest('dialog').close();
      window.DCToast.show(data.message, 'success');
      if (form.matches('[data-ft-list-form]')) setTimeout(function () { location.reload(); }, 900);
    }).catch(function (x) { err.textContent = x.message; err.hidden = false; })
      .then(function () { buttons.forEach(function (b) { b.disabled = false; }); });
  }
  root.addEventListener('submit', function (e) {
    e.preventDefault();
    var f = e.target;
    if (f.matches('[data-ft-form]')) return send();
    var body = Object.fromEntries(new FormData(f));
    if (f.matches('[data-ft-list-form]')) return save(f, f.dataset.url, body);
    save(f, '/api/vnext/teams/' + encodeURIComponent(body.team) + '/available-players/' + f.dataset.player + '/invite/', {});
  });
  centre();
})();
