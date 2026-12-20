/* Team discovery: 3D spotlight deck, game picker, and game filtering without a page reload. */
(function () {
  var root = document.querySelector('[data-th]');
  if (!root) return;

  // Spotlight deck: the centre card is live, its neighbours sit behind it. Auto-advances, pauses on hover or touch.
  var deck = root.querySelector('[data-th-reel]');
  if (deck) {
    var slides = [].slice.call(deck.querySelectorAll('[data-th-slide]'));
    var dots = [].slice.call(deck.querySelectorAll('[data-th-dot]'));
    var at = 0, timer = null, n = slides.length;
    var place = function () {
      slides.forEach(function (s, k) {
        var d = ((k - at) % n + n) % n; if (d > n / 2) d -= n;
        s.setAttribute('data-pos', Math.abs(d) > 1 ? 2 : d);
        s.tabIndex = d === 0 ? 0 : -1;
      });
      dots.forEach(function (d, k) { d.setAttribute('aria-selected', k === at ? 'true' : 'false'); });
    };
    var show = function (i) { at = (i + n) % n; place(); };
    var stop = function () { if (timer) clearInterval(timer); timer = null; };
    var play = function () {
      stop();
      if (n > 1 && !matchMedia('(prefers-reduced-motion: reduce)').matches) timer = setInterval(function () { show(at + 1); }, 4800);
    };
    place();
    dots.forEach(function (d, k) { d.addEventListener('click', function () { show(k); play(); }); });
    slides.forEach(function (s, k) {
      s.addEventListener('click', function (e) { if (s.getAttribute('data-pos') !== '0') { e.preventDefault(); show(k); play(); } });
    });
    ['mouseenter', 'touchstart', 'focusin'].forEach(function (e) { deck.addEventListener(e, stop, { passive: true }); });
    ['mouseleave', 'touchend', 'focusout'].forEach(function (e) { deck.addEventListener(e, play, { passive: true }); });
    var sx = null;
    deck.addEventListener('touchstart', function (e) { sx = e.touches[0].clientX; }, { passive: true });
    deck.addEventListener('touchend', function (e) {
      if (sx === null) return;
      var dx = e.changedTouches[0].clientX - sx; sx = null;
      if (Math.abs(dx) > 40) show(at + (dx < 0 ? 1 : -1));
    }, { passive: true });
    // Pointer tilt on the live card (desktop only).
    if (matchMedia('(hover: hover)').matches && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
      deck.addEventListener('mousemove', function (e) {
        var r = deck.getBoundingClientRect();
        deck.style.setProperty('--ry', ((e.clientX - r.left) / r.width - .5) * 14 + 'deg');
        deck.style.setProperty('--rx', (.5 - (e.clientY - r.top) / r.height) * 10 + 'deg');
      });
      deck.addEventListener('mouseleave', function () { deck.style.setProperty('--ry', '0deg'); deck.style.setProperty('--rx', '0deg'); });
    }
    play();
  }

  // Game picker dialog.
  var dlg = root.querySelector('[data-th-pick]'), open = root.querySelector('[data-th-open]');
  if (!dlg || !open) return;
  var bar = root.querySelector('.th-bar');
  open.addEventListener('click', function () { dlg.showModal ? dlg.showModal() : dlg.setAttribute('open', ''); });
  root.querySelector('[data-th-close]').addEventListener('click', function () { dlg.close(); });
  dlg.addEventListener('click', function (e) { if (e.target === dlg) dlg.close(); });   // tap outside closes it

  // Picking a game swaps the results from the server-rendered page and keeps the URL shareable.
  if (!window.fetch || !window.DOMParser) return;
  var token = 0;
  dlg.addEventListener('click', function (e) {
    var a = e.target.closest('[data-th-game]');
    if (!a || e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;
    e.preventDefault();
    var mine = ++token;
    bar.classList.add('is-busy');
    fetch(a.getAttribute('href'), { credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (html) {
        if (mine !== token) return;
        var doc = new DOMParser().parseFromString(html, 'text/html');
        var next = doc.querySelector('[data-th-swap]'), cur = root.querySelector('[data-th-swap]');
        if (!next || !cur) throw new Error('shape');
        cur.innerHTML = next.innerHTML;
        dlg.querySelectorAll('[data-th-game]').forEach(function (g) { g.classList.toggle('is-on', g === a); });
        open.querySelector('[data-th-cur-name]').textContent = a.dataset.name;
        var lg = open.querySelector('[data-th-cur-logo]'), src = a.querySelector('.th-logo');
        lg.innerHTML = src.innerHTML; lg.style.setProperty('--gc', a.style.getPropertyValue('--gc') || '#e2b761');
        root.querySelector('[data-th-count]').textContent = next.dataset.count || '';
        history.replaceState(null, '', a.getAttribute('href') === '?game=all' ? location.pathname : a.getAttribute('href'));
        dlg.close();
      })
      .catch(function () { location.href = a.getAttribute('href'); })
      .then(function () { if (mine === token) bar.classList.remove('is-busy'); });
  });
})();
