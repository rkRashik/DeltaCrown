/* OwnLobby PWA Service Worker registration & standalone mode helpers.
 * - Registers root-scoped /sw.js on HTTPS / localhost outside embedded WebViews.
 * - Sets document.documentElement.dataset.pwaStandalone = '1' when running installed.
 * - Hides any [data-hide-when-standalone] promotion elements when already installed.
 */
(function () {
  'use strict';

  var ua = navigator.userAgent || '';
  var isInApp = /FBAN|FBAV|FB_IAB|FBIOS|FB4A|Messenger|Instagram|MicroMessenger|Line\/|TikTok|BytedanceWebview|; wv\)/i.test(ua);
  var isStandalone = (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches)
    || window.navigator.standalone === true;

  if (isStandalone) {
    document.documentElement.dataset.pwaStandalone = '1';
    document.addEventListener('DOMContentLoaded', function () {
      document.querySelectorAll('[data-hide-when-standalone]').forEach(function (el) {
        el.setAttribute('hidden', '');
        el.style.display = 'none';
      });
    });
  }

  if ('serviceWorker' in navigator && !isInApp) {
    var secure = location.protocol === 'https:' || location.hostname === 'localhost' || location.hostname === '127.0.0.1';
    if (secure) {
      window.addEventListener('load', function () {
        navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function () {});
      });
    }
  }
})();
