// Help and legal pages: mark the section being read in the contents rail, and keep its chip in view on phones.
(function () {
  var nav = document.querySelector('.ol-doc .ol-sidenav');
  if (!nav || !('IntersectionObserver' in window)) return;
  var links = Array.prototype.slice.call(nav.querySelectorAll('a[href^="#"]'));
  var byId = {};
  links.forEach(function (a) { var el = document.getElementById(a.getAttribute('href').slice(1)); if (el) byId[el.id] = a; });
  var current = null;
  function mark(a) {
    if (!a || a === current) return;
    if (current) current.classList.remove('is-active');
    a.classList.add('is-active'); current = a;
    if (nav.scrollWidth > nav.clientWidth) nav.scrollTo({ left: a.offsetLeft - 16, behavior: 'smooth' });
  }
  var io = new IntersectionObserver(function (entries) {
    entries.forEach(function (e) { if (e.isIntersecting) mark(byId[e.target.id]); });
  }, { rootMargin: '-25% 0px -65% 0px' });
  Object.keys(byId).forEach(function (id) { io.observe(document.getElementById(id)); });
  mark(links[0]);
})();
