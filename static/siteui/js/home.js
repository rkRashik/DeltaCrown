/* OwnLobby home runtime: scroll reveal, count-up, poster tilt, event filter chips and the one-time headline swap.
   Every behaviour is optional: without JS the page is complete and readable. */
(function () {
  'use strict';
  var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var root = document.documentElement;
  root.classList.add('js');

  function reveal() {
    var items = document.querySelectorAll('.hm-rv');
    if (reduce || !('IntersectionObserver' in window)) {
      items.forEach(function (el) { el.classList.add('is-in'); });
      return;
    }
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (e.isIntersecting) { e.target.classList.add('is-in'); io.unobserve(e.target); }
      });
    }, { rootMargin: '0px 0px -8% 0px', threshold: 0.08 });
    items.forEach(function (el) { io.observe(el); });
  }

  function countUp() {
    if (reduce) return;
    document.querySelectorAll('[data-count]').forEach(function (el) {
      var end = parseInt(el.getAttribute('data-count'), 10);
      if (!end || end < 2) return;
      var t0 = null;
      function step(ts) {
        if (t0 === null) t0 = ts;
        var p = Math.min((ts - t0) / 900, 1);
        el.textContent = Math.round(end * (1 - Math.pow(1 - p, 3))).toLocaleString();
        if (p < 1) requestAnimationFrame(step);
      }
      el.textContent = '0';
      requestAnimationFrame(step);
    });
  }

  function tilt() {
    if (reduce || !window.matchMedia('(hover: hover)').matches) return;
    document.querySelectorAll('[data-tilt]').forEach(function (card) {
      card.addEventListener('pointermove', function (e) {
        var r = card.getBoundingClientRect();
        card.style.setProperty('--ry', (((e.clientX - r.left) / r.width - 0.5) * 8).toFixed(2) + 'deg');
        card.style.setProperty('--rx', ((0.5 - (e.clientY - r.top) / r.height) * 8).toFixed(2) + 'deg');
      });
      card.addEventListener('pointerleave', function () {
        card.style.setProperty('--rx', '0deg');
        card.style.setProperty('--ry', '0deg');
      });
    });
  }

  /* Game chips are built from the cards themselves, and hidden when there is only one game. */
  function filters() {
    var bar = document.querySelector('[data-hm-filter]');
    var rail = document.querySelector('[data-hm-rail]');
    if (!bar || !rail) return;
    var cards = Array.prototype.slice.call(rail.querySelectorAll('.hm-ev'));
    var games = {};
    cards.forEach(function (c) { games[c.getAttribute('data-game')] = c.getAttribute('data-label'); });
    var slugs = Object.keys(games);
    if (slugs.length < 2) return;
    function chip(label, slug) {
      var b = document.createElement('button');
      b.type = 'button';
      b.textContent = label;
      b.setAttribute('aria-pressed', slug === '' ? 'true' : 'false');
      b.addEventListener('click', function () {
        bar.querySelectorAll('button').forEach(function (x) { x.setAttribute('aria-pressed', x === b ? 'true' : 'false'); });
        cards.forEach(function (c) { c.hidden = slug !== '' && c.getAttribute('data-game') !== slug; });
        rail.scrollTo({ left: 0, behavior: reduce ? 'auto' : 'smooth' });
      });
      return b;
    }
    bar.appendChild(chip('All', ''));
    slugs.forEach(function (s) { bar.appendChild(chip(games[s], s)); });
    bar.hidden = false;
  }

  /* Signed-in players see their own headline after a short hold; the universal line is always in the markup. */
  function headline() {
    var h = document.querySelector('.hm-h1');
    if (!h || !h.querySelector('.ol-hero-context')) return;
    window.setTimeout(function () {
      h.classList.add('is-personalized');
      h.querySelector('.ol-hero-universal').setAttribute('aria-hidden', 'true');
      h.querySelector('.ol-hero-context').removeAttribute('aria-hidden');
    }, reduce ? 0 : 1600);
  }

  /* Hero carousel: dots follow the scroll position; auto-advance pauses on touch, hover and focus. */
  function carousel() {
    var car = document.querySelector('[data-hm-car]');
    if (!car) return;
    var track = car.querySelector('.hm-car__track');
    var dots = car.querySelectorAll('.hm-car__dots button');
    if (dots.length < 2) return;
    var idx = 0, paused = false;
    function go(i) { track.scrollTo({ left: i * track.clientWidth, behavior: reduce ? 'auto' : 'smooth' }); }
    track.addEventListener('scroll', function () {
      var n = Math.round(track.scrollLeft / track.clientWidth);
      if (n === idx) return;
      idx = n;
      dots.forEach(function (d, k) { d.setAttribute('aria-selected', k === n ? 'true' : 'false'); });
    }, { passive: true });
    dots.forEach(function (d, k) { d.addEventListener('click', function () { go(k); }); });
    ['pointerenter', 'focusin', 'touchstart'].forEach(function (e) { car.addEventListener(e, function () { paused = true; }, { passive: true }); });
    ['pointerleave', 'focusout'].forEach(function (e) { car.addEventListener(e, function () { paused = false; }); });
    if (!reduce) window.setInterval(function () { if (!paused && !document.hidden) go((idx + 1) % dots.length); }, 6000);
  }

  function init() { reveal(); countUp(); tilt(); filters(); headline(); carousel(); }
  if (document.readyState !== 'loading') init();
  else document.addEventListener('DOMContentLoaded', init);
})();
