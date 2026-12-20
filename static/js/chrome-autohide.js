/* Phones: slide the site header and bottom tab bar away while reading (scrolling down), bring them back on any
   scroll up, near the top or bottom, or while typing. Pages opt in by loading this file. */
(function () {
  'use strict';
  const mq = window.matchMedia('(max-width: 1023px)');
  const root = document.documentElement;
  const header = document.getElementById('dc-mobile-header');
  const nav = document.getElementById('dc-bottom-nav');
  if (!header && !nav) return;

  let hidden = false;
  let lastY = window.scrollY;
  let ticking = false;

  function set(next) {
    if (next === hidden) return;
    hidden = next;
    if (header) header.style.transform = next ? 'translate3d(0, -100%, 0)' : '';
    if (nav) nav.style.transform = next ? 'translate3d(0, 100%, 0)' : '';
    root.classList.toggle('ol-chrome-hidden', next);
  }

  function update() {
    ticking = false;
    const y = window.scrollY;
    const dy = y - lastY;
    const nearBottom = window.innerHeight + y >= document.documentElement.scrollHeight - 48;
    if (!mq.matches || y < 80 || nearBottom) { set(false); lastY = y; return; }
    if (Math.abs(dy) < 8) return;
    set(dy > 0);
    lastY = y;
  }

  window.addEventListener('scroll', () => {
    if (!ticking) { ticking = true; requestAnimationFrame(update); }
  }, { passive: true });
  document.addEventListener('focusin', (e) => {
    if (e.target && e.target.matches && e.target.matches('input, textarea, select')) set(false);
  });
  mq.addEventListener('change', () => set(false));
})();
