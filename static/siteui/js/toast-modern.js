/**
 * OwnLobby Modern Toast & Notification Engine
 * Apple / Sonner-inspired dark charcoal toasts with:
 * - Direct DOM close button (100% CSP-safe, zero broken inline handlers)
 * - Native pointer/touch swipe-to-dismiss (horizontal left/right or swipe down)
 * - Smart safe-area placement (never covers mobile navbar or bottom tab bar)
 * - Pause-on-hover/touch & subtle hairline progress indicator
 * - Full backward compatibility: window.DCToast, window.Toast, window.showToast
 */
(function () {
  'use strict';

  var SVG_ICONS = {
    success: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="m8.5 12.2 2.3 2.3 4.8-5"/></svg>',
    error:   '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="m15 9-6 6"/><path d="m9 9 6 6"/></svg>',
    warning: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
    info:    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><line x1="12" y1="11" x2="12" y2="16"/><line x1="12" y1="7.5" x2="12.01" y2="7.5"/></svg>',
    close:   '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>',
  };

  function normalizeType(t) {
    var s = String(t || 'info').toLowerCase();
    if (s.indexOf('error') !== -1 || s.indexOf('danger') !== -1) return 'error';
    if (s.indexOf('warn') !== -1) return 'warning';
    if (s.indexOf('success') !== -1) return 'success';
    return 'info';
  }

  function injectStyles() {
    if (document.getElementById('ol-toast-styles')) return;
    var style = document.createElement('style');
    style.id = 'ol-toast-styles';
    style.textContent = [
      '#dc-toast-container {',
      /* popover="manual" puts the stack in the top layer so it stays above open modal dialogs; reset its UA box styles */
      '  inset: auto; margin: 0; padding: 0; border: 0; background: transparent; overflow: visible; height: auto; max-height: none;',
      '  position: fixed; z-index: 99999; pointer-events: none;',
      '  display: flex; flex-direction: column-reverse; gap: 10px;',
      '  right: 20px; bottom: 20px; width: min(400px, calc(100vw - 32px));',
      '  font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", system-ui, sans-serif;',
      '}',
      /* Phones: native-style notification that drops in from the top; swipe up to dismiss. */
      '@media (max-width: 640px) {',
      '  #dc-toast-container {',
      '    left: 10px; right: 10px; width: auto; bottom: auto; flex-direction: column;',
      '    top: calc(8px + env(safe-area-inset-top, 0px)); gap: 8px;',
      '  }',
      '  .ol-toast { border-radius: 22px; padding: 11px 10px 11px 12px; align-items: center; transform: translate3d(0, -22px, 0) scale(0.96); }',
      '  .ol-toast.is-open { transform: translate3d(0, 0, 0) scale(1); }',
      '  .ol-toast__body { padding-top: 0; }',
      '  .ol-toast__bar { display: none; }',
      '}',
      '.ol-toast {',
      '  position: relative; overflow: hidden; pointer-events: auto;',
      '  display: flex; align-items: flex-start; gap: 11px;',
      '  padding: 13px 12px 15px 14px; border-radius: 16px;',
      '  background: rgba(20, 20, 26, 0.96);',
      '  backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px);',
      '  border: 1px solid rgba(255, 255, 255, 0.12);',
      '  box-shadow: 0 18px 42px rgba(0, 0, 0, 0.56), 0 2px 8px rgba(0, 0, 0, 0.32);',
      '  color: #f4f4f8; touch-action: none; user-select: none; -webkit-user-select: none;',
      '  transform: translate3d(0, 18px, 0) scale(0.97); opacity: 0;',
      '  transition: transform 0.28s cubic-bezier(0.22, 1, 0.36, 1), opacity 0.24s ease;',
      '  will-change: transform, opacity;',
      '}',
      '.ol-toast.is-open { transform: translate3d(0, 0, 0) scale(1); opacity: 1; }',
      '.ol-toast.is-dragging { transition: none !important; cursor: grabbing; }',
      '.ol-toast.is-closing { opacity: 0; pointer-events: none; transition: transform 0.22s ease, opacity 0.2s ease; }',
      '.ol-toast__ico {',
      '  flex: none; width: 28px; height: 28px; border-radius: 999px;',
      '  display: grid; place-items: center; margin-top: 1px;',
      '}',
      '.ol-toast__ico svg { width: 16px; height: 16px; }',
      '.ol-toast--success .ol-toast__ico { background: rgba(48, 209, 88, 0.14); color: #30d158; }',
      '.ol-toast--error   .ol-toast__ico { background: rgba(255, 69, 58, 0.15); color: #ff5a52; }',
      '.ol-toast--warning .ol-toast__ico { background: rgba(255, 159, 10, 0.16); color: #ff9f0a; }',
      '.ol-toast--info    .ol-toast__ico { background: rgba(229, 193, 120, 0.15); color: #f5dda3; }',
      '.ol-toast__body { flex: 1; min-width: 0; padding-top: 2px; }',
      '.ol-toast__title { font-size: 13.5px; font-weight: 700; color: #ffffff; line-height: 1.25; margin-bottom: 2px; }',
      '.ol-toast__msg { font-size: 13px; font-weight: 500; color: #dcdce6; line-height: 1.42; word-break: break-word; }',
      '.ol-toast__act {',
      '  flex: none; min-height: 36px; padding: 0 14px; margin: -4px 0; border: 0; border-radius: 999px;',
      '  background: #e2b761; color: #1a1305; font: inherit; font-size: 13px; font-weight: 700; cursor: pointer;',
      '}',
      '.ol-toast__act:active { transform: scale(0.95); }',
      '.ol-toast__close {',
      '  flex: none; width: 32px; height: 32px; margin: -4px -2px -4px 2px;',
      '  border-radius: 10px; border: 0; background: rgba(255, 255, 255, 0.06);',
      '  color: #a8a8b6; display: grid; place-items: center; cursor: pointer;',
      '  transition: background-color 0.15s, color 0.15s, transform 0.12s;',
      '}',
      '.ol-toast__close svg { width: 15px; height: 15px; pointer-events: none; }',
      '.ol-toast__close:hover, .ol-toast__close:focus-visible { background: rgba(255, 255, 255, 0.14); color: #ffffff; outline: none; }',
      '.ol-toast__close:active { transform: scale(0.92); }',
      '.ol-toast__bar {',
      '  position: absolute; left: 0; right: 0; bottom: 0; height: 2.5px;',
      '  transform-origin: left center; opacity: 0.75;',
      '}',
      '.ol-toast__bar { background: rgba(255, 255, 255, 0.22); }',
      '@keyframes olToastShrink { from { transform: scaleX(1); } to { transform: scaleX(0); } }',
      '@media (prefers-reduced-motion: reduce) { .ol-toast, .ol-toast__bar { transition: none !important; animation: none !important; } }',
    ].join('\n');
    document.head.appendChild(style);
  }

  function ToastManager() {
    this.container = null;
    this.active = [];
    this.maxVisible = 4;
  }

  ToastManager.prototype.ensureContainer = function () {
    injectStyles();
    if (this.container && document.body.contains(this.container)) return this.container;
    var existing = document.getElementById('dc-toast-container');
    if (existing) {
      this.container = existing;
      return existing;
    }
    var c = document.createElement('div');
    c.id = 'dc-toast-container';
    c.setAttribute('role', 'region');
    c.setAttribute('aria-label', 'Notifications');
    c.setAttribute('aria-live', 'polite');
    document.body.appendChild(c);
    this.container = c;
    return c;
  };

  // Keep the stack above any open modal dialog (those live in the top layer, above every z-index).
  ToastManager.prototype.promote = function (c) {
    if (!c.showPopover) return;
    try {
      if (!c.hasAttribute('popover')) c.setAttribute('popover', 'manual');
      if (!c.matches(':popover-open')) c.showPopover();
      else if (document.querySelector('dialog[open]')) { c.hidePopover(); c.showPopover(); }
    } catch (e) { /* older browsers: z-index only */ }
  };

  ToastManager.prototype.show = function (message, type, duration, title, closeable, action) {
    if (typeof message === 'object' && message !== null) {
      var opts = message;
      return this.show(
        opts.message || opts.text || '',
        opts.type || 'info',
        opts.duration,
        opts.title || '',
        opts.close !== false,
        opts.action
      );
    }
    var msgText = String(message == null ? '' : message).trim();
    if (!msgText) return null;

    var container = this.ensureContainer();
    this.promote(container);
    var kind = normalizeType(type);
    var ms = (typeof duration === 'number' && duration >= 0) ? duration : (kind === 'error' ? 6000 : 4500);
    var showClose = closeable !== false;

    // Deduplicate identical active message
    for (var i = 0; i < this.active.length; i++) {
      if (this.active[i]._olKey === kind + '|' + msgText) {
        this.remove(this.active[i], 'instant');
        break;
      }
    }
    while (this.active.length >= this.maxVisible) {
      this.remove(this.active[0], 'instant');
    }

    var toast = document.createElement('div');
    toast.className = 'ol-toast ol-toast--' + kind;
    toast.setAttribute('role', kind === 'error' ? 'alert' : 'status');
    toast._olKey = kind + '|' + msgText;

    var ico = document.createElement('div');
    ico.className = 'ol-toast__ico';
    ico.setAttribute('aria-hidden', 'true');
    ico.innerHTML = SVG_ICONS[kind] || SVG_ICONS.info;

    var body = document.createElement('div');
    body.className = 'ol-toast__body';
    if (title) {
      var tEl = document.createElement('div');
      tEl.className = 'ol-toast__title';
      tEl.textContent = String(title);
      body.appendChild(tEl);
    }
    var mEl = document.createElement('div');
    mEl.className = 'ol-toast__msg';
    mEl.textContent = msgText;
    body.appendChild(mEl);

    toast.appendChild(ico);
    toast.appendChild(body);

    var self = this;
    if (action && action.label && typeof action.onClick === 'function') {
      var actBtn = document.createElement('button');
      actBtn.type = 'button';
      actBtn.className = 'ol-toast__act';
      actBtn.textContent = String(action.label);
      actBtn.addEventListener('pointerdown', function (e) { e.stopPropagation(); });
      actBtn.addEventListener('click', function (e) {
        e.preventDefault();
        e.stopPropagation();
        self.remove(toast, 'fade');
        action.onClick();
      });
      toast.appendChild(actBtn);
    }
    if (showClose) {
      var closeBtn = document.createElement('button');
      closeBtn.type = 'button';
      closeBtn.className = 'ol-toast__close';
      closeBtn.setAttribute('aria-label', 'Dismiss notification');
      closeBtn.innerHTML = SVG_ICONS.close;
      closeBtn.addEventListener('pointerdown', function (e) { e.stopPropagation(); });
      closeBtn.addEventListener('click', function (e) {
        e.preventDefault();
        e.stopPropagation();
        self.remove(toast, 'fade');
      });
      toast.appendChild(closeBtn);
    }

    var bar = null;
    if (ms > 0) {
      bar = document.createElement('div');
      bar.className = 'ol-toast__bar';
      bar.style.animation = 'olToastShrink ' + ms + 'ms linear forwards';
      toast.appendChild(bar);
    }

    // Auto-dismiss timer with pause on hover / drag
    var remaining = ms;
    var startedAt = Date.now();
    var timer = null;
    function startTimer() {
      if (ms <= 0 || toast._olRemoved) return;
      startedAt = Date.now();
      clearTimeout(timer);
      timer = setTimeout(function () { self.remove(toast, 'fade'); }, Math.max(80, remaining));
      if (bar) bar.style.animationPlayState = 'running';
    }
    function pauseTimer() {
      if (ms <= 0 || toast._olRemoved) return;
      clearTimeout(timer);
      remaining = Math.max(0, remaining - (Date.now() - startedAt));
      if (bar) bar.style.animationPlayState = 'paused';
    }
    toast._olClearTimer = function () { clearTimeout(timer); };

    toast.addEventListener('mouseenter', pauseTimer);
    toast.addEventListener('mouseleave', startTimer);

    // Smooth Pointer Swipe-to-Dismiss (Left, Right, or Down)
    var dragging = false;
    var startX = 0, startY = 0, dx = 0, dy = 0, startT = 0;

    function onStart(clientX, clientY) {
      if (toast._olRemoved) return;
      dragging = true;
      startX = clientX;
      startY = clientY;
      dx = 0;
      dy = 0;
      startT = Date.now();
      pauseTimer();
      toast.classList.add('is-dragging');
    }
    // Toasts sit at the top on phones (swipe up to dismiss) and at the bottom elsewhere (swipe down).
    var fromTop = window.matchMedia && window.matchMedia('(max-width: 640px)').matches;
    var sign = fromTop ? -1 : 1;
    function onMove(clientX, clientY) {
      if (!dragging) return;
      dx = clientX - startX;
      dy = sign * Math.max(-16, sign * (clientY - startY)); // free toward the edge, gentle resistance away from it
      var dist = Math.max(Math.abs(dx), Math.max(0, sign * dy) * 1.4);
      var op = Math.max(0.18, 1 - dist / 180);
      toast.style.transform = 'translate3d(' + dx + 'px, ' + dy + 'px, 0)';
      toast.style.opacity = String(op);
    }
    function onEnd() {
      if (!dragging) return;
      dragging = false;
      toast.classList.remove('is-dragging');
      var elapsed = Math.max(1, Date.now() - startT);
      var edge = sign * dy; // distance moved toward the toast's own screen edge
      var vx = Math.abs(dx) / elapsed;
      var vy = edge / elapsed;
      if (Math.abs(dx) > 64 || edge > 42 || vx > 0.55 || vy > 0.45) {
        var exitX = Math.abs(dx) >= edge ? (dx >= 0 ? 320 : -320) : 0;
        var exitY = Math.abs(dx) >= edge ? dy : sign * 120;
        toast.style.transition = 'transform 0.2s ease, opacity 0.18s ease';
        toast.style.transform = 'translate3d(' + exitX + 'px, ' + exitY + 'px, 0)';
        toast.style.opacity = '0';
        self.remove(toast, 'swipe');
      } else {
        toast.style.transform = '';
        toast.style.opacity = '';
        startTimer();
      }
    }

    toast.addEventListener('pointerdown', function (e) {
      if (e.target && e.target.closest && e.target.closest('.ol-toast__close')) return;
      if (e.button !== undefined && e.button !== 0) return;
      if (toast.setPointerCapture) { try { toast.setPointerCapture(e.pointerId); } catch (_) {} }
      onStart(e.clientX, e.clientY);
    });
    toast.addEventListener('pointermove', function (e) { if (dragging) onMove(e.clientX, e.clientY); });
    toast.addEventListener('pointerup', onEnd);
    toast.addEventListener('pointercancel', onEnd);

    container.appendChild(toast);
    this.active.push(toast);

    requestAnimationFrame(function () {
      toast.classList.add('is-open');
      startTimer();
    });

    return toast;
  };

  ToastManager.prototype.remove = function (toast, mode) {
    if (typeof toast === 'string') toast = document.getElementById(toast);
    if (!toast || toast._olRemoved) return;
    toast._olRemoved = true;
    if (toast._olClearTimer) toast._olClearTimer();
    this.active = this.active.filter(function (t) { return t !== toast; });

    if (mode === 'instant') {
      if (toast.parentNode) toast.parentNode.removeChild(toast);
      return;
    }
    toast.classList.remove('is-open');
    toast.classList.add('is-closing');
    if (mode !== 'swipe') {
      var up = window.matchMedia && window.matchMedia('(max-width: 640px)').matches;
      toast.style.transform = 'translate3d(0, ' + (up ? -14 : 14) + 'px, 0) scale(0.96)';
      toast.style.opacity = '0';
    }
    setTimeout(function () {
      if (toast.parentNode) toast.parentNode.removeChild(toast);
    }, 230);
  };

  ToastManager.prototype.success = function (m, d, t) { return this.show(m, 'success', d, t); };
  ToastManager.prototype.error   = function (m, d, t) { return this.show(m, 'error', d, t); };
  ToastManager.prototype.warning = function (m, d, t) { return this.show(m, 'warning', d, t); };
  ToastManager.prototype.info    = function (m, d, t) { return this.show(m, 'info', d, t); };

  // Dismiss newest toast on Escape key
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && manager.active.length) {
      manager.remove(manager.active[manager.active.length - 1], 'fade');
    }
  });

  var manager = new ToastManager();
  window.DCToast = manager;
  window.Toast = {
    show:    function (o) { return manager.show(o); },
    success: function (m, d, t) { return manager.success(m, d, t); },
    error:   function (m, d, t) { return manager.error(m, d, t); },
    warning: function (m, d, t) { return manager.warning(m, d, t); },
    info:    function (m, d, t) { return manager.info(m, d, t); },
    remove:  function (el) { return manager.remove(el, 'fade'); },
  };
  window.showToast = function (options, maybeType, maybeDuration) {
    if (typeof options === 'string') {
      return manager.show(options, maybeType || 'info', maybeDuration);
    }
    return manager.show(options);
  };
})();
