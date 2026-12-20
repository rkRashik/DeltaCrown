/* Team discovery: spotlight reel, and game filtering without a page reload. */
(function () {
  var root = document.querySelector('[data-th]');
  if (!root) return;

  // Spotlight reel: auto-advances, pauses while hovered or touched.
  var reel = root.querySelector('[data-th-reel]');
  if (reel) {
    var slides = [].slice.call(reel.querySelectorAll('[data-th-slide]'));
    var dots = [].slice.call(reel.querySelectorAll('[data-th-dot]'));
    var at = 0, timer = null;
    var show = function (i) {
      at = (i + slides.length) % slides.length;
      slides.forEach(function (s, k) { s.classList.toggle('is-on', k === at); });
      dots.forEach(function (d, k) { d.setAttribute('aria-selected', k === at ? 'true' : 'false'); });
    };
    var play = function () {
      stop();
      if (slides.length > 1 && !matchMedia('(prefers-reduced-motion: reduce)').matches) timer = setInterval(function () { show(at + 1); }, 5000);
    };
    var stop = function () { if (timer) clearInterval(timer); timer = null; };
    dots.forEach(function (d, k) { d.addEventListener('click', function () { show(k); play(); }); });
    ['mouseenter', 'touchstart', 'focusin'].forEach(function (e) { reel.addEventListener(e, stop, { passive: true }); });
    ['mouseleave', 'touchend', 'focusout'].forEach(function (e) { reel.addEventListener(e, play, { passive: true }); });
    var sx = null;
    reel.addEventListener('touchstart', function (e) { sx = e.touches[0].clientX; }, { passive: true });
    reel.addEventListener('touchend', function (e) {
      if (sx === null) return;
      var dx = e.changedTouches[0].clientX - sx; sx = null;
      if (Math.abs(dx) > 40) show(at + (dx < 0 ? 1 : -1));
    }, { passive: true });
    play();
  }

  // Game strip: swap the results from the server-rendered page, keep the URL shareable.
  var strip = root.querySelector('[data-th-games]');
  if (!strip || !window.fetch || !window.DOMParser) return;
  var token = 0;
  strip.addEventListener('click', function (e) {
    var a = e.target.closest('[data-th-game]');
    if (!a || e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;
    e.preventDefault();
    var mine = ++token;
    strip.classList.add('is-busy');
    fetch(a.getAttribute('href'), { credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (html) {
        if (mine !== token) return;
        var doc = new DOMParser().parseFromString(html, 'text/html');
        var next = doc.querySelector('[data-th-swap]'), cur = root.querySelector('[data-th-swap]');
        if (!next || !cur) throw new Error('shape');
        cur.innerHTML = next.innerHTML;
        strip.querySelectorAll('[data-th-game]').forEach(function (g) {
          var on = g === a;
          g.classList.toggle('is-on', on);
          on ? g.setAttribute('aria-current', 'true') : g.removeAttribute('aria-current');
        });
        history.replaceState(null, '', a.getAttribute('href') === '?game=all' ? location.pathname : a.getAttribute('href'));
        a.scrollIntoView({ inline: 'center', block: 'nearest', behavior: 'smooth' });
      })
      .catch(function () { location.href = a.getAttribute('href'); })
      .then(function () { if (mine === token) strip.classList.remove('is-busy'); });
  });
})();
