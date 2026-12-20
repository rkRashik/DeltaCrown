/* OwnLobby tournament discovery: spotlight carousel, scroll reveal, sticky-bar shadow, active game into view.
   Every behaviour is optional; filters and cards are plain links. */
(function () {
  'use strict';
  var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  document.documentElement.classList.add('js');

  var items = document.querySelectorAll('.tl-rv');
  if (reduce || !('IntersectionObserver' in window)) {
    items.forEach(function (el) { el.classList.add('is-in'); });
  } else {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add('is-in'); io.unobserve(e.target); } });
    }, { rootMargin: '0px 0px -6% 0px', threshold: 0.06 });
    items.forEach(function (el) { io.observe(el); });
  }

  var bar = document.querySelector('[data-tl-bar]');
  if (bar && 'IntersectionObserver' in window) {
    var sentinel = document.createElement('i');
    sentinel.style.cssText = 'position:absolute;height:1px;width:1px;pointer-events:none';
    bar.parentNode.insertBefore(sentinel, bar);
    new IntersectionObserver(function (e) { bar.classList.toggle('is-stuck', !e[0].isIntersecting && e[0].boundingClientRect.top < 0); }).observe(sentinel);
  }

  var games = document.querySelector('[data-tl-games]');
  var on = games && games.querySelector('.is-on');
  if (on && games.scrollWidth > games.clientWidth) games.scrollLeft = Math.max(0, on.offsetLeft - 16);

  var track = document.querySelector('[data-tl-track]');
  var dots = document.querySelectorAll('[data-tl-dots] button');
  if (track && dots.length) {
    var n = dots.length, idx = 0, timer = null, paused = false;
    var go = function (i) { track.scrollTo({ left: track.clientWidth * i + i * 14, behavior: reduce ? 'auto' : 'smooth' }); };
    var mark = function () {
      var i = Math.round(track.scrollLeft / (track.clientWidth + 14));
      if (i === idx) return;
      idx = i;
      dots.forEach(function (d, k) { d.classList.toggle('is-on', k === i); });
    };
    track.addEventListener('scroll', function () { window.requestAnimationFrame(mark); }, { passive: true });
    dots.forEach(function (d, k) { d.addEventListener('click', function () { go(k); }); });
    if (!reduce) {
      ['pointerenter', 'focusin', 'touchstart'].forEach(function (ev) { track.addEventListener(ev, function () { paused = true; }, { passive: true }); });
      ['pointerleave', 'focusout', 'touchend'].forEach(function (ev) { track.addEventListener(ev, function () { paused = false; }, { passive: true }); });
      timer = setInterval(function () { if (!paused && !document.hidden) go((idx + 1) % n); }, 6000);
    }
  }
})();
