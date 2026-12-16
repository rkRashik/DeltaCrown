/**
 * OwnLobby Unified Toast Compatibility Bridge
 * Delegates all showToast() calls to the modern swipeable OwnLobby Toast Engine
 * defined in toast-modern.js (replacing legacy Toastify blue-glass popups).
 */
(function () {
  'use strict';

  function dispatch(options, maybeType, maybeDuration) {
    if (window.DCToast && typeof window.DCToast.show === 'function') {
      if (typeof options === 'string') {
        return window.DCToast.show(options, maybeType || 'info', maybeDuration);
      }
      return window.DCToast.show(options);
    }
    if (typeof options === 'string') {
      console.log('[Toast]', maybeType || 'info', options);
    } else if (options && options.message) {
      console.log('[Toast]', options.type || 'info', options.message);
    }
    return null;
  }

  window.showToast = dispatch;
})();
