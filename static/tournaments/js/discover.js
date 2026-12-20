/* OwnLobby tournament discovery: cinematic spotlight (slides, parallax, countdown), 3D card tilt, scroll reveal.
   Every behaviour is optional: filters and cards are plain links and the first slide is complete without this file. */
(function () {
  'use strict';
  var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var hover = window.matchMedia && window.matchMedia('(hover: hover) and (pointer: fine)').matches;
  var root = document.querySelector('[data-tl]');
  document.documentElement.classList.add('js');
  if (!root) return;

  /* Scroll reveal (also used for cards that arrive later) */
  var io = reduce || !('IntersectionObserver' in window) ? null : new IntersectionObserver(function (entries) {
    entries.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add('is-in'); io.unobserve(e.target); } });
  }, { rootMargin: '0px 0px -6% 0px', threshold: 0.06 });
  var reveal = function (scope) {
    scope.querySelectorAll('.tl-rv:not(.is-in)').forEach(function (el) { if (io) io.observe(el); else el.classList.add('is-in'); });
  };
  reveal(root);

  /* Spotlight */
  var hero = root.querySelector('[data-tl-hero]');
  if (hero) {
    var slides = hero.querySelectorAll('[data-tl-slide]');
    var thumbs = hero.querySelectorAll('[data-tl-thumb]');
    var idx = 0;
    var show = function (i) {
      if (!slides.length) return;
      idx = (i + slides.length) % slides.length;
      slides.forEach(function (s, k) { s.classList.toggle('is-active', k === idx); });
      thumbs.forEach(function (t, k) {
        t.classList.toggle('is-active', k === idx);
        t.setAttribute('aria-selected', k === idx ? 'true' : 'false');
        var bar = t.querySelector('.tl-thumb__bar');
        if (bar) { bar.style.animation = 'none'; void bar.offsetWidth; bar.style.animation = ''; }
      });
      root.style.setProperty('--aura', getComputedStyle(slides[idx]).getPropertyValue('--gc'));
    };
    thumbs.forEach(function (t, k) { t.addEventListener('click', function () { show(k); }); });
    // The progress bar on the active thumbnail drives the rotation, so pausing it pauses the show.
    hero.addEventListener('animationend', function (e) { if (e.animationName === 'tl-prog') show(idx + 1); });
    ['pointerenter', 'focusin'].forEach(function (ev) { hero.addEventListener(ev, function () { hero.classList.add('is-paused'); }); });
    ['pointerleave', 'focusout'].forEach(function (ev) { hero.addEventListener(ev, function () { hero.classList.remove('is-paused'); }); });
    var x0 = null;
    hero.addEventListener('touchstart', function (e) { x0 = e.touches[0].clientX; hero.classList.add('is-paused'); }, { passive: true });
    hero.addEventListener('touchend', function (e) {
      hero.classList.remove('is-paused');
      if (x0 === null) return;
      var dx = e.changedTouches[0].clientX - x0; x0 = null;
      if (Math.abs(dx) > 50) show(idx + (dx < 0 ? 1 : -1));
    });
    if (hover && !reduce) {
      var raf = 0;
      hero.addEventListener('pointermove', function (e) {
        if (raf) return;
        raf = requestAnimationFrame(function () {
          raf = 0;
          var r = hero.getBoundingClientRect();
          hero.style.setProperty('--mx', (((e.clientX - r.left) / r.width - 0.5) * 2).toFixed(3));
          hero.style.setProperty('--my', (((e.clientY - r.top) / r.height - 0.5) * 2).toFixed(3));
        });
      });
      hero.addEventListener('pointerleave', function () { hero.style.setProperty('--mx', 0); hero.style.setProperty('--my', 0); });
    }
    if (slides.length) root.style.setProperty('--aura', getComputedStyle(slides[0]).getPropertyValue('--gc'));
  }

  /* Countdown to start */
  var counters = root.querySelectorAll('[data-tl-count]');
  if (counters.length) {
    var pad = function (n) { return n < 10 ? '0' + n : String(n); };
    var tick = function () {
      var now = Date.now();
      counters.forEach(function (c) {
        var left = Math.max(0, Date.parse(c.getAttribute('data-tl-count')) - now);
        if (isNaN(left)) return;
        var s = Math.floor(left / 1000);
        var v = { d: Math.floor(s / 86400), h: Math.floor(s % 86400 / 3600), m: Math.floor(s % 3600 / 60), s: s % 60 };
        Object.keys(v).forEach(function (k) { var el = c.querySelector('[data-u="' + k + '"]'); if (el) el.textContent = k === 'd' ? String(v[k]) : pad(v[k]); });
      });
    };
    tick();
    setInterval(tick, 1000);
  }

  /* Card tilt, glare and the page glow that takes the game's colour */
  var tilt = function (scope) {
    if (!hover || reduce) return;
    scope.querySelectorAll('[data-tl-card]:not([data-bound])').forEach(function (card) {
      card.setAttribute('data-bound', '');
      var raf = 0;
      card.addEventListener('pointermove', function (e) {
        if (raf) return;
        raf = requestAnimationFrame(function () {
          raf = 0;
          var r = card.getBoundingClientRect();
          var px = (e.clientX - r.left) / r.width, py = (e.clientY - r.top) / r.height;
          card.style.setProperty('--ry', ((px - 0.5) * 7).toFixed(2) + 'deg');
          card.style.setProperty('--rx', ((0.5 - py) * 5).toFixed(2) + 'deg');
          card.style.setProperty('--gx', (px * 100).toFixed(1) + '%');
          card.style.setProperty('--gy', (py * 100).toFixed(1) + '%');
        });
      });
      card.addEventListener('pointerenter', function () { root.style.setProperty('--aura', getComputedStyle(card).getPropertyValue('--gc')); });
      card.addEventListener('pointerleave', function () { card.style.setProperty('--rx', '0deg'); card.style.setProperty('--ry', '0deg'); });
    });
  };
  tilt(root);

  /* Filter bar shadow once it sticks (the bar itself is swapped by filters, so the sentinel watches its parent) */
  var layout = root.querySelector('.tl-layout');
  if (layout && 'IntersectionObserver' in window) {
    var sentinel = document.createElement('i');
    sentinel.style.cssText = 'position:absolute;height:1px;width:1px;pointer-events:none';
    layout.insertBefore(sentinel, layout.firstChild);
    new IntersectionObserver(function (e) {
      var b = root.querySelector('[data-tl-bar]');
      if (b) b.classList.toggle('is-stuck', !e[0].isIntersecting && e[0].boundingClientRect.top < 0);
    }).observe(sentinel);
  }

  /* Filters, search and sort apply in place: fetch the page, swap the parts that change, keep the URL honest */
  var swapParts = ['.tl-filters', '.tl-grid', '.tl-more', '.tl-num'];
  var busy = 0;
  var closeSheet = function () { var g = root.querySelector('[data-tl-gblock]'); if (g) g.classList.remove('is-open'); root.classList.remove('is-sheet'); document.documentElement.style.overflow = ''; };
  var load = function (url, push, append) {
    var ticket = ++busy;
    root.classList.add('is-busy');
    return fetch(url, { credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch' } }).then(function (res) {
      if (!res.ok) throw new Error(res.status);
      return res.text();
    }).then(function (html) {
      if (ticket !== busy) return;
      var doc = new DOMParser().parseFromString(html, 'text/html');
      if (append) {
        var cards = doc.querySelectorAll('.tl-grid > .tl-card');
        var grid = root.querySelector('.tl-grid');
        cards.forEach(function (c) { grid.appendChild(document.importNode(c, true)); });
        var oldMore = root.querySelector('.tl-more'), newMore = doc.querySelector('.tl-more');
        if (oldMore) { if (newMore) oldMore.replaceWith(document.importNode(newMore, true)); else oldMore.remove(); }
      } else {
        swapParts.forEach(function (sel) {
          var cur = root.querySelector(sel), next = doc.querySelector(sel);
          if (cur && next) cur.replaceWith(document.importNode(next, true));
          else if (cur && !next) cur.remove();
          else if (!cur && next && sel === '.tl-more') root.querySelector('.tl-grid').after(document.importNode(next, true));
        });
        var form = root.querySelector('[data-tl-form]'), nform = doc.querySelector('[data-tl-form]');
        if (form && nform) {
          form.querySelectorAll('input[type=hidden]').forEach(function (i) { i.remove(); });
          nform.querySelectorAll('input[type=hidden]').forEach(function (i) { form.insertBefore(document.importNode(i, true), form.firstChild); });
        }
        var num = root.querySelector('[data-count]'); if (num) num.textContent = num.getAttribute('data-count');
      }
      if (push) history.pushState(null, '', url);
      reveal(root); tilt(root); closeSheet();
    }).catch(function () { window.location.href = url; }).then(function () { if (ticket === busy) root.classList.remove('is-busy'); });
  };
  var formUrl = function () {
    var f = root.querySelector('[data-tl-form]');
    var q = new URLSearchParams(new FormData(f));
    Array.from(q.keys()).forEach(function (k) { if (!q.get(k)) q.delete(k); });
    var str = q.toString();
    return window.location.pathname + (str ? '?' + str : '');
  };
  root.addEventListener('click', function (e) {
    var a = e.target.closest('.tl-seg a, .tl-games a, .tl-more');
    if (!a || e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;
    e.preventDefault();
    load(a.href, true, a.classList.contains('tl-more'));
    if (a.closest('.tl-seg') || a.closest('.tl-games')) {
      var top = root.querySelector('.tl-layout').getBoundingClientRect().top + window.scrollY - parseFloat(getComputedStyle(root).getPropertyValue('--tl-top') || 0) - 8;
      if (window.scrollY > top + 40 && window.innerWidth < 1000) window.scrollTo({ top: top, behavior: reduce ? 'auto' : 'smooth' });
    }
  });
  var timer = 0;
  root.addEventListener('input', function (e) {
    if (!e.target.closest('.tl-search__f')) return;
    clearTimeout(timer);
    timer = setTimeout(function () { load(formUrl(), true); }, 320);
  });
  root.addEventListener('submit', function (e) {
    if (!e.target.closest('[data-tl-form]')) return;
    e.preventDefault(); clearTimeout(timer); load(formUrl(), true);
    if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
  });
  root.addEventListener('change', function (e) { if (e.target.closest('[data-tl-sort]')) load(formUrl(), true); });
  window.addEventListener('popstate', function () { load(window.location.href, false); });

  /* Game picker sheet (phones) */
  root.addEventListener('click', function (e) {
    var g = root.querySelector('[data-tl-gblock]');
    if (!g) return;
    if (e.target.closest('[data-tl-gopen]')) { g.classList.add('is-open'); root.classList.add('is-sheet'); document.documentElement.style.overflow = 'hidden'; }
    else if (e.target.closest('[data-tl-gclose]')) closeSheet();
  });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') closeSheet(); });

  /* Result count rolls up once */
  var num = root.querySelector('[data-count]');
  if (num && !reduce) {
    var end = parseInt(num.getAttribute('data-count'), 10), t0 = null;
    if (end > 1) {
      num.textContent = '0';
      requestAnimationFrame(function step(ts) {
        if (t0 === null) t0 = ts;
        var p = Math.min((ts - t0) / 800, 1);
        num.textContent = Math.round(end * (1 - Math.pow(1 - p, 3)));
        if (p < 1) requestAnimationFrame(step);
      });
    }
  }
})();
