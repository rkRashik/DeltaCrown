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
    var card = document.querySelector('[data-tilt]');
    if (!card || reduce || !window.matchMedia('(hover: hover)').matches) return;
    var stage = card.parentElement;
    stage.addEventListener('pointermove', function (e) {
      var r = card.getBoundingClientRect();
      var x = (e.clientX - r.left) / r.width - 0.5;
      var y = (e.clientY - r.top) / r.height - 0.5;
      card.style.setProperty('--ry', (x * 10).toFixed(2) + 'deg');
      card.style.setProperty('--rx', (-y * 10).toFixed(2) + 'deg');
    });
    stage.addEventListener('pointerleave', function () {
      card.style.setProperty('--rx', '0deg');
      card.style.setProperty('--ry', '0deg');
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

  function init() { reveal(); countUp(); tilt(); filters(); headline(); }
  if (document.readyState !== 'loading') init();
  else document.addEventListener('DOMContentLoaded', init);
})();
