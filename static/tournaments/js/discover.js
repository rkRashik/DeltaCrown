/* OwnLobby tournament discovery: cinematic spotlight (slides, parallax, countdown), 3D card tilt, scroll reveal.
   Every behaviour is optional: filters and cards are plain links and the first slide is complete without this file. */
(function () {
  'use strict';
  var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var hover = window.matchMedia && window.matchMedia('(hover: hover) and (pointer: fine)').matches;
  var root = document.querySelector('[data-tl]');
  document.documentElement.classList.add('js');
  if (!root) return;

  /* Scroll reveal */
  var items = root.querySelectorAll('.tl-rv');
  if (reduce || !('IntersectionObserver' in window)) {
    items.forEach(function (el) { el.classList.add('is-in'); });
  } else {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add('is-in'); io.unobserve(e.target); } });
    }, { rootMargin: '0px 0px -6% 0px', threshold: 0.06 });
    items.forEach(function (el) { io.observe(el); });
  }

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
  if (hover && !reduce) {
    root.querySelectorAll('[data-tl-card]').forEach(function (card) {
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
  }

  /* Filter bar shadow once it sticks, and the chosen game scrolled into view */
  var bar = root.querySelector('[data-tl-bar]');
  if (bar && 'IntersectionObserver' in window) {
    var sentinel = document.createElement('i');
    sentinel.style.cssText = 'position:absolute;height:1px;width:1px;pointer-events:none';
    bar.parentNode.insertBefore(sentinel, bar);
    new IntersectionObserver(function (e) { bar.classList.toggle('is-stuck', !e[0].isIntersecting && e[0].boundingClientRect.top < 0); }).observe(sentinel);
  }
  var games = root.querySelector('[data-tl-games]');
  var on = games && games.querySelector('.is-on');
  if (on && games.scrollWidth > games.clientWidth) games.scrollLeft = Math.max(0, on.offsetLeft - 16);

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
