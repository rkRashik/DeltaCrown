/* OwnLobby PWA registration & optional non-intrusive install controller.
 * - Registers root-scoped /sw.js on HTTPS / localhost.
 * - Hides all install controls when already running in standalone mode or inside in-app WebViews.
 * - Uses native beforeinstallprompt on Android Chrome / Samsung Internet / Edge.
 * - Provides a clean, optional 2-step Add to Home Screen sheet on iOS Safari (never auto-popups).
 */
(function () {
  'use strict';

  var ua = navigator.userAgent || '';
  var isInApp = /FBAN|FBAV|FB_IAB|FBIOS|FB4A|Messenger|Instagram|MicroMessenger|Line\/|TikTok|BytedanceWebview|; wv\)/i.test(ua);
  var isStandalone = (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches)
    || window.navigator.standalone === true;
  var isIOS = /iPhone|iPad|iPod/i.test(ua) && !window.MSStream;
  var isSafari = isIOS && /Safari/i.test(ua) && !/CriOS|FxiOS|EdgiOS|OPiOS/i.test(ua);

  // Register Service Worker on secure origins (or localhost) outside embedded WebViews.
  if ('serviceWorker' in navigator && !isInApp) {
    var secure = location.protocol === 'https:' || location.hostname === 'localhost' || location.hostname === '127.0.0.1';
    if (secure) {
      window.addEventListener('load', function () {
        navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function () {});
      });
    }
  }

  var deferredPrompt = null;

  function getInstallButtons() {
    return Array.prototype.slice.call(document.querySelectorAll('[data-pwa-install]'));
  }

  function setInstallVisible(visible) {
    getInstallButtons().forEach(function (btn) {
      btn.hidden = !visible;
      if (visible) {
        btn.style.removeProperty('display');
      }
    });
  }

  function showIOSSheet() {
    if (document.getElementById('ol-ios-pwa-sheet')) return;
    var overlay = document.createElement('div');
    overlay.id = 'ol-ios-pwa-sheet';
    overlay.setAttribute('role', 'dialog');
    overlay.setAttribute('aria-modal', 'true');
    overlay.setAttribute('aria-label', 'Install OwnLobby on iPhone');
    overlay.style.cssText = 'position:fixed;inset:0;z-index:9999;background:rgba(0,0,0,.72);display:flex;align-items:flex-end;justify-content:center;padding:16px;';

    var card = document.createElement('div');
    card.style.cssText = 'width:100%;max-width:420px;background:#17181A;color:#F6F1E7;border:1px solid rgba(246,241,231,.16);border-radius:18px;padding:20px 18px;box-shadow:0 24px 60px rgba(0,0,0,.75);font-family:Inter,system-ui,sans-serif;';

    var title = document.createElement('div');
    title.style.cssText = 'font-size:17px;font-weight:700;margin-bottom:8px;color:#F6F1E7;';
    title.textContent = 'Install OwnLobby on iPhone';

    var en = document.createElement('p');
    en.style.cssText = 'margin:0 0 8px;font-size:14px;line-height:1.5;color:#D6D2C9;';
    en.textContent = '1. Tap the Share button at the bottom of Safari.  2. Scroll and tap "Add to Home Screen".';

    var bn = document.createElement('p');
    bn.setAttribute('lang', 'bn');
    bn.style.cssText = 'margin:0 0 16px;font-size:13px;line-height:1.55;color:#A8A39A;';
    bn.textContent = '১. Safari-র নিচে Share আইকনে ট্যাপ করুন।  ২. "Add to Home Screen" সিলেক্ট করে Add দিন।';

    var closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.textContent = 'Got it';
    closeBtn.style.cssText = 'width:100%;min-height:44px;border:0;border-radius:10px;background:#E2B761;color:#0B0C0C;font-weight:700;font-size:15px;cursor:pointer;';

    function dismiss() {
      overlay.remove();
    }
    closeBtn.addEventListener('click', dismiss);
    overlay.addEventListener('click', function (e) { if (e.target === overlay) dismiss(); });

    card.appendChild(title);
    card.appendChild(en);
    card.appendChild(bn);
    card.appendChild(closeBtn);
    overlay.appendChild(card);
    document.body.appendChild(overlay);
    closeBtn.focus();
  }

  if (isStandalone || isInApp) {
    setInstallVisible(false);
    return;
  }

  window.addEventListener('beforeinstallprompt', function (e) {
    e.preventDefault();
    deferredPrompt = e;
    setInstallVisible(true);
  });

  window.addEventListener('appinstalled', function () {
    deferredPrompt = null;
    setInstallVisible(false);
  });

  if (isSafari) {
    document.addEventListener('DOMContentLoaded', function () {
      setInstallVisible(true);
    });
  }

  document.addEventListener('click', function (e) {
    var btn = e.target.closest('[data-pwa-install]');
    if (!btn) return;
    if (deferredPrompt) {
      var promptEvent = deferredPrompt;
      deferredPrompt = null;
      promptEvent.prompt();
      if (promptEvent.userChoice && promptEvent.userChoice.then) {
        promptEvent.userChoice.then(function (choice) {
          if (choice && choice.outcome === 'accepted') {
            setInstallVisible(false);
          }
        }).catch(function () {});
      }
    } else if (isSafari) {
      showIOSSheet();
    }
  });
})();
