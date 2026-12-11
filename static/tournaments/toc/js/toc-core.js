/**
 * TOC Core — Tournament Operations Center Shell Runtime
 *
 * IIFE that exposes `window.TOC` namespace.
 *
 * Public API:
 *   TOC.navigate(tabId)               — Hash-based tab router
 *   TOC.fetch(url, opts)              — CSRF-aware async fetch wrapper
 *   TOC.drawer.open(title, html)      — Slide-out right drawer
 *   TOC.drawer.close()
 *   TOC.dangerConfirm(opts)            — Styled danger/warning confirmation modal
 *   TOC.toast(message, type, opts)    — Toast notifications
 *   TOC.cmdk.open() / .close() / .toggle()  — Command palette
 *   TOC.badge(tabId, count)           — Nav badge update
 *   TOC.config                        — Alias to TOC_CONFIG
 *
 * Sprint 0 — Foundation Shell
 * Tracker: S0-J1 through S0-J8
 */

;(function () {
    'use strict';

    /* ───────────────────────────────────────────────
       S0-J1: DOM Helpers
       ─────────────────────────────────────────────── */

    const $ = (sel, root) => (root || document).querySelector(sel);
    const $$ = (sel, root) => [...(root || document).querySelectorAll(sel)];

    /* ───────────────────────────────────────────────
       S0-J2: Config
       ─────────────────────────────────────────────── */

    const CFG = window.TOC_CONFIG || {};
    const IS_MAC = /Mac|iPod|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
    const MOD_KEY_LABEL = IS_MAC ? '⌘' : 'Ctrl';
    const _inflightGetRequests = new Map();
    let _activeTabId = '';

    const DEFAULT_TIME_PREFS = Object.freeze({ timezone: 'Asia/Dhaka', timeFormat: '12h' });
    let _timePrefs = { ...DEFAULT_TIME_PREFS };
    let _timePrefsPromise = null;
    let _dateLocalePatched = false;

    const _nativeDateFormatters = {
        toLocaleString: Date.prototype.toLocaleString,
        toLocaleDateString: Date.prototype.toLocaleDateString,
        toLocaleTimeString: Date.prototype.toLocaleTimeString,
    };

    /* ───────────────────────────────────────────────
       S0-J3: Tab Router (hash-based)
       ─────────────────────────────────────────────── */

    const ACTIVE_NAV_CLASSES = ['bg-theme-surface', 'text-theme', 'font-bold'];
    const INACTIVE_NAV_CLASSES = ['text-dc-text', 'hover:bg-dc-panel', 'hover:text-white', 'font-medium'];

    function navigate(tabId, { replace = false } = {}) {
        if (!tabId) tabId = 'overview';
        if (!$$('[data-tab-content]').some(panel => panel.dataset.tabContent === tabId)) {
            tabId = 'overview';
            replace = true;
        }

        // No-op if we are already on this tab.
        if (_activeTabId === tabId) {
            return;
        }

        // Update hash without triggering extra hashchange
        const cleanHash = '#' + tabId;
        if (window.location.hash !== cleanHash) {
            if (replace) history.replaceState(null, '', cleanHash);
            else history.pushState(null, '', cleanHash);
        }

        // Show / hide content panels
        $$('[data-tab-content]').forEach(panel => {
            if (panel.dataset.tabContent === tabId) {
                panel.classList.remove('hidden-view');
            } else {
                panel.classList.add('hidden-view');
            }
        });

        _activeTabId = tabId;

        // Update sidebar active state
        $$('.toc-nav-btn[data-tab]').forEach(btn => {
            const isActive = btn.dataset.tab === tabId;
            if (btn.closest('#toc-secondary-navigation')) {
                if (isActive) {
                    btn.setAttribute('aria-current', 'page');
                } else {
                    btn.removeAttribute('aria-current');
                }
            }
            ACTIVE_NAV_CLASSES.forEach(c => btn.classList.toggle(c, isActive));
            INACTIVE_NAV_CLASSES.forEach(c => btn.classList.toggle(c, !isActive));

            // Icon color
            const icon = $('i[data-lucide]', btn);
            if (icon) {
                icon.classList.toggle('text-theme', isActive);
            }
        });

        // Re-init Lucide icons for newly visible panel
        if (typeof lucide !== 'undefined') {
            lucide.createIcons();
        }

        // Dispatch tab-changed event so tab modules can self-initialize
        document.dispatchEvent(new CustomEvent('toc:tab-changed', {
            detail: { tab: tabId },
        }));
    }

    function onHashChange() {
        const hash = window.location.hash.replace('#', '').trim();
        navigate(hash || 'overview', { replace: true });
    }

    window.addEventListener('hashchange', onHashChange);


    /* ───────────────────────────────────────────────
       Shared Runtime Helpers (CSRF + Time Prefs)
       ─────────────────────────────────────────────── */

    function _sanitizeCsrfToken(value) {
        const raw = String(value || '').trim();
        if (!raw) return '';
        return raw.replace(/^['\"]|['\"]$/g, '');
    }

    function _readCookie(name) {
        const needle = `${name}=`;
        const chunks = String(document.cookie || '').split(';');
        for (const chunk of chunks) {
            const item = chunk.trim();
            if (!item.startsWith(needle)) continue;
            return _sanitizeCsrfToken(decodeURIComponent(item.slice(needle.length)));
        }
        return '';
    }

    function _resolveCsrfToken() {
        const direct = _sanitizeCsrfToken(CFG.csrfToken);
        if (direct) return direct;

        const hiddenInput = document.querySelector('input[name="csrfmiddlewaretoken"]');
        const inputToken = _sanitizeCsrfToken(hiddenInput ? hiddenInput.value : '');
        if (inputToken) return inputToken;

        const meta = document.querySelector('meta[name="csrf-token"], meta[name="csrfmiddlewaretoken"]');
        const metaToken = _sanitizeCsrfToken(meta ? meta.getAttribute('content') : '');
        if (metaToken) return metaToken;

        return _readCookie('csrftoken');
    }

    function _normalizeTimeFormat(value) {
        const token = String(value || '').trim().toLowerCase();
        if (token === '24' || token === '24h') return '24h';
        return '12h';
    }

    function _normalizeTimezone(value) {
        const tz = String(value || '').trim();
        return tz || DEFAULT_TIME_PREFS.timezone;
    }

    function _normalizeLocaleArgs(locales, options) {
        if (
            options === undefined
            && locales
            && typeof locales === 'object'
            && !Array.isArray(locales)
        ) {
            return { locales: undefined, options: locales };
        }
        return { locales, options };
    }

    function _withTimePrefs(options, includeTime) {
        const next = (options && typeof options === 'object') ? { ...options } : {};
        if (!next.timeZone) {
            next.timeZone = _timePrefs.timezone;
        }
        if (includeTime && next.hour12 === undefined && next.hourCycle === undefined) {
            next.hour12 = _timePrefs.timeFormat !== '24h';
        }
        return next;
    }

    function _updateTimePrefs(preferences) {
        _timePrefs = {
            timezone: _normalizeTimezone(preferences && (preferences.timezone || preferences.timezone_pref)),
            timeFormat: _normalizeTimeFormat(preferences && preferences.time_format),
        };
    }

    function _patchDateLocaleFormatters() {
        if (_dateLocalePatched) return;
        _dateLocalePatched = true;

        Date.prototype.toLocaleString = function patchedToLocaleString(locales, options) {
            const args = _normalizeLocaleArgs(locales, options);
            return _nativeDateFormatters.toLocaleString.call(this, args.locales, _withTimePrefs(args.options, true));
        };

        Date.prototype.toLocaleDateString = function patchedToLocaleDateString(locales, options) {
            const args = _normalizeLocaleArgs(locales, options);
            return _nativeDateFormatters.toLocaleDateString.call(this, args.locales, _withTimePrefs(args.options, false));
        };

        Date.prototype.toLocaleTimeString = function patchedToLocaleTimeString(locales, options) {
            const args = _normalizeLocaleArgs(locales, options);
            return _nativeDateFormatters.toLocaleTimeString.call(this, args.locales, _withTimePrefs(args.options, true));
        };
    }

    function _formatWithPrefs(value, method, options, locales) {
        if (!value && value !== 0) return '';
        const dt = value instanceof Date ? value : new Date(value);
        if (Number.isNaN(dt.getTime())) return '';
        const args = _normalizeLocaleArgs(locales, options);
        if (method === 'date') {
            return _nativeDateFormatters.toLocaleDateString.call(dt, args.locales, _withTimePrefs(args.options, false));
        }
        if (method === 'time') {
            return _nativeDateFormatters.toLocaleTimeString.call(dt, args.locales, _withTimePrefs(args.options, true));
        }
        return _nativeDateFormatters.toLocaleString.call(dt, args.locales, _withTimePrefs(args.options, true));
    }

    async function _fetchPlatformTimePrefs() {
        const res = await fetch('/me/settings/platform-global/', {
            credentials: 'same-origin',
            headers: {
                'X-Requested-With': 'XMLHttpRequest',
            },
        });
        if (!res.ok) {
            throw new Error(`settings_http_${res.status}`);
        }
        const payload = await res.json().catch(() => ({}));
        const prefs = payload && typeof payload === 'object'
            ? (payload.preferences || {})
            : {};
        _updateTimePrefs(prefs);
        return { ..._timePrefs };
    }

    function ensureTimePrefs() {
        if (_timePrefsPromise) return _timePrefsPromise;

        _timePrefsPromise = _fetchPlatformTimePrefs()
            .catch(() => ({ ..._timePrefs }))
            .finally(() => {
                document.dispatchEvent(new CustomEvent('toc:timeprefs-updated', {
                    detail: { ..._timePrefs },
                }));
            });

        return _timePrefsPromise;
    }

    function getTimePrefs() {
        return { ..._timePrefs };
    }

    _patchDateLocaleFormatters();
    ensureTimePrefs();


    /* ───────────────────────────────────────────────
       S0-J4: Fetch Wrapper (CSRF-aware)
       ─────────────────────────────────────────────── */

    async function tocFetch(url, opts = {}) {
        const method = ((opts && opts.method) || 'GET').toUpperCase();
        const dedupeKey = method === 'GET' ? url : '';
        if (dedupeKey && _inflightGetRequests.has(dedupeKey)) {
            return _inflightGetRequests.get(dedupeKey);
        }

        const defaults = {
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': _resolveCsrfToken(),
                'X-Requested-With': 'XMLHttpRequest',
            },
            credentials: 'same-origin',
        };

        const config = {
            ...defaults,
            ...opts,
            headers: { ...defaults.headers, ...(opts.headers || {}) },
        };

        // Auto-serialize body objects
        if (config.body && typeof config.body === 'object' && !(config.body instanceof FormData)) {
            config.body = JSON.stringify(config.body);
        }

        // Strip Content-Type for FormData (browser sets boundary)
        if (opts.body instanceof FormData) {
            delete config.headers['Content-Type'];
        }

        // Timeout via AbortController
        const timeout = opts.timeout || 30000;
        const controller = new AbortController();
        config.signal = controller.signal;
        const timer = setTimeout(() => controller.abort(), timeout);

        const requestPromise = (async () => {
            try {
                const res = await fetch(url, config);
                clearTimeout(timer);

                if (!res.ok) {
                    const ct = (res.headers.get('content-type') || '').toLowerCase();
                    let userMessage = '';
                    let payload = null;

                    if (ct.includes('application/json')) {
                        payload = await res.json().catch(() => null);
                        if (payload && typeof payload === 'object') {
                            userMessage = (
                                payload.user_message
                                || payload.error
                                || payload.detail
                                || payload.message
                                || ''
                            );
                        }
                    } else {
                        const text = await res.text().catch(() => '');
                        userMessage = text ? String(text).slice(0, 240) : '';
                    }

                    if (!userMessage) {
                        userMessage = `Request failed (${res.status}). Please try again.`;
                    }

                    const err = new Error(userMessage);
                    err.status = res.status;
                    err.response = res;
                    err.payload = payload;
                    throw err;
                }

                // Mark data as fresh so toc-polish stale warning resets
                if (window.TOC?.polish?.markFresh) window.TOC.polish.markFresh();

                const ct = res.headers.get('content-type') || '';
                return ct.includes('application/json') ? res.json() : res.text();
            } catch (e) {
                clearTimeout(timer);
                if (e.name === 'AbortError') {
                    throw new Error('The request took too long. Please try again.');
                }
                throw e;
            } finally {
                if (dedupeKey) {
                    _inflightGetRequests.delete(dedupeKey);
                }
            }
        })();

        if (dedupeKey) {
            _inflightGetRequests.set(dedupeKey, requestPromise);
        }

        return requestPromise;
    }


    /* ───────────────────────────────────────────────
       S0-J5: Drawer API
       ─────────────────────────────────────────────── */

    const drawer = {
        opener: null,
        revision: 0,
        el: () => $('#toc-drawer'),
        _titleEl: () => $('#toc-drawer-title'),
        _bodyEl: () => $('#toc-drawer-body'),
        _footerEl: () => $('#toc-drawer-footer'),

        open(title, bodyHtml, footerHtml) {
            const el = this.el();
            if (!el) return;
            this.revision += 1;

            const opening = el.classList.contains('hidden');
            if (opening) this.opener = document.activeElement;
            this._titleEl().textContent = title || '';
            this._bodyEl().innerHTML = bodyHtml || '';

            const footer = this._footerEl();
            if (footerHtml) {
                footer.innerHTML = footerHtml;
                footer.classList.remove('hidden');
            } else {
                footer.innerHTML = '';
                footer.classList.add('hidden');
            }

            el.classList.remove('hidden');
            if (opening || !el.contains(document.activeElement)) el.querySelector('[role="dialog"]').focus();

            // Re-init Lucide icons inside drawer
            if (typeof lucide !== 'undefined') {
                lucide.createIcons({ nameAttr: 'data-lucide' });
            }
            return this.revision;
        },

        close() {
            const el = this.el();
            if (!el || el.classList.contains('hidden')) return;
            this.revision += 1;
            el.classList.add('hidden');
            const opener = this.opener;
            this.opener = null;
            if (opener?.isConnected && !document.querySelector('dialog[open]')) opener.focus();
        },
    };
    drawer.el()?.addEventListener('keydown', event => {
        if (event.key !== 'Tab') return;
        const panel = event.currentTarget.querySelector('[role="dialog"]');
        const controls = Array.from(panel.querySelectorAll('a[href], button, input, select, textarea, [tabindex], [contenteditable="true"]'))
            .filter(control => control.tabIndex >= 0 && !control.disabled && control.getClientRects().length);
        const first = controls[0];
        const last = controls.at(-1);
        const focused = document.activeElement;
        if (event.shiftKey ? (focused === first || focused === panel) : (focused === last || focused === panel)) {
            event.preventDefault();
            (event.shiftKey ? last : first)?.focus();
        }
    });



    /* ───────────────────────────────────────────────
       S0-J5b: Danger Confirm Modal
       ─────────────────────────────────────────────── */

    /**
     * Show a styled danger/warning confirmation modal.
     *
     * @param {object} opts
     * @param {string} opts.title        - Bold modal heading
     * @param {string} [opts.message]    - Explanatory sub-text
     * @param {string} [opts.confirmText='Confirm'] - Text for the action button
     * @param {Function} opts.onConfirm  - Called when user confirms
     * @param {'danger'|'warning'} [opts.variant='danger'] - Colour theme
     */
    function dangerConfirm({ title, message, confirmText = 'Confirm', onConfirm, variant = 'danger' }) {
        const id = 'toc-danger-confirm-modal';
        document.getElementById(id)?.remove();

        const isDanger  = variant !== 'warning';
        const btnCls    = isDanger ? 'bg-dc-danger hover:opacity-90 text-white' : 'bg-dc-warning hover:opacity-90 text-dc-bg';
        const borderCls = isDanger ? 'border-t-dc-danger/60'  : 'border-t-dc-warning/60';
        const iconCls   = isDanger ? 'text-dc-danger' : 'text-dc-warning';
        const bgCls     = isDanger ? 'bg-dc-danger/10' : 'bg-dc-warning/10';
        const icon      = isDanger ? 'alert-triangle' : 'alert-circle';

        const modal = document.createElement('div');
        modal.id = id;
        modal.className = 'fixed inset-0 z-[200] flex items-center justify-center';
        modal.innerHTML =
            `<div class="absolute inset-0 bg-black/80 backdrop-blur-md" data-dc-backdrop></div>
            <div class="bg-dc-surface border border-dc-borderLight border-t-2 ${borderCls} shadow-[0_20px_60px_rgba(0,0,0,0.8)] rounded-xl w-full max-w-sm relative z-10 overflow-hidden">
                <div class="p-5 space-y-4">
                    <div class="flex items-start gap-3">
                        <div class="w-9 h-9 rounded-lg ${bgCls} flex items-center justify-center shrink-0">
                            <i data-lucide="${icon}" class="w-4 h-4 ${iconCls}"></i>
                        </div>
                        <div>
                            <h3 class="font-display font-black text-base text-white">${escapeHtml(title)}</h3>
                            ${message ? `<p class="text-xs text-dc-text mt-1">${escapeHtml(message)}</p>` : ''}
                        </div>
                    </div>
                    <div class="flex gap-3">
                        <button data-dc-confirm class="flex-1 ${btnCls} text-sm font-bold py-2 rounded-lg transition">${escapeHtml(confirmText)}</button>
                        <button data-dc-cancel class="text-dc-text text-sm py-2 px-4 hover:text-white transition">Cancel</button>
                    </div>
                </div>
            </div>`;

        document.body.appendChild(modal);
        if (typeof lucide !== 'undefined') lucide.createIcons();

        const remove = () => document.getElementById(id)?.remove();
        modal.querySelector('[data-dc-confirm]').addEventListener('click', () => { remove(); onConfirm(); });
        modal.querySelector('[data-dc-cancel]').addEventListener('click', remove);
        modal.querySelector('[data-dc-backdrop]').addEventListener('click', remove);
        // Focus cancel by default so accidental Enter doesn't trigger confirm
        setTimeout(() => modal.querySelector('[data-dc-cancel]')?.focus(), 50);
    }


    /* ───────────────────────────────────────────────
       S0-J6: Toast API
       ─────────────────────────────────────────────── */

    const TOAST_ICONS = {
        success: 'check-circle-2',
        error: 'alert-triangle',
        warning: 'alert-circle',
        info: 'info',
    };

    const TOAST_COLORS = {
        success: { border: 'border-dc-success/30', bg: 'bg-dc-successBg', text: 'text-dc-success' },
        error:   { border: 'border-dc-danger/30',  bg: 'bg-dc-dangerBg',  text: 'text-dc-danger'  },
        warning: { border: 'border-dc-warning/30', bg: 'bg-dc-warningBg', text: 'text-dc-warning' },
        info:    { border: 'border-theme/30',       bg: 'bg-theme-surface', text: 'text-theme'     },
    };

    function toast(message, type = 'info', opts = {}) {
        const stack = $('#toc-toast-stack');
        if (!stack) return;

        const duration = opts.duration ?? 5000;
        const colors = TOAST_COLORS[type] || TOAST_COLORS.info;
        const iconName = TOAST_ICONS[type] || TOAST_ICONS.info;

        const el = document.createElement('div');
        el.className = `pointer-events-auto flex items-center gap-3 px-4 py-3 rounded-lg border ${colors.border} ${colors.bg} bg-dc-surface shadow-[0_10px_30px_rgba(0,0,0,0.6)] min-w-[280px] max-w-[400px] opacity-0 translate-y-2 transition-all duration-300`;

        el.innerHTML = `
            <i data-lucide="${iconName}" class="w-4 h-4 ${colors.text} shrink-0"></i>
            <span class="text-xs text-dc-textBright flex-1">${escapeHtml(message)}</span>
            <button class="text-dc-text hover:text-white p-1 shrink-0" data-toast-dismiss>
                <i data-lucide="x" class="w-3.5 h-3.5"></i>
            </button>
        `;

        stack.appendChild(el);

        // Init icons in toast
        if (typeof lucide !== 'undefined') lucide.createIcons({ nameAttr: 'data-lucide' });

        // Slide-in animation
        requestAnimationFrame(() => {
            el.classList.remove('opacity-0', 'translate-y-2');
            el.classList.add('opacity-100', 'translate-y-0');
        });

        // Dismiss handler
        const dismissBtn = $('[data-toast-dismiss]', el);
        if (dismissBtn) {
            dismissBtn.addEventListener('click', () => removeToast(el));
        }

        // Auto-dismiss
        if (duration > 0) {
            setTimeout(() => removeToast(el), duration);
        }

        return el;
    }

    function removeToast(el) {
        if (!el || !el.parentNode) return;
        el.classList.add('opacity-0', 'translate-y-2');
        el.classList.remove('opacity-100', 'translate-y-0');
        setTimeout(() => el.remove(), 300);
    }


    /* ───────────────────────────────────────────────
       S0-J7: Command Palette (Cmd+K)
       ─────────────────────────────────────────────── */

    const cmdk = {
        el: () => $('#cmd-palette'),
        inputEl: () => $('#cmdk-input'),

        open() {
            const el = this.el();
            if (!el) return;
            el.classList.remove('hidden');
            // Small delay to let display settle before focusing
            setTimeout(() => {
                const input = this.inputEl();
                if (input) {
                    input.value = '';
                    input.focus();
                }
                this._resetFilter();
            }, 50);
        },

        close() {
            const el = this.el();
            if (el) el.classList.add('hidden');
        },

        toggle() {
            const el = this.el();
            if (!el) return;
            el.classList.contains('hidden') ? this.open() : this.close();
        },

        _resetFilter() {
            $$('.cmdk-item').forEach(item => {
                item.classList.remove('hidden');
                item.classList.remove('bg-dc-panel');
            });
        },

        _filter(query) {
            const q = query.toLowerCase().trim();
            const items = $$('.cmdk-item');
            let firstVisible = null;

            items.forEach(item => {
                const text = item.textContent.toLowerCase();
                const visible = !q || text.includes(q);
                item.classList.toggle('hidden', !visible);
                item.classList.remove('bg-dc-panel');
                if (visible && !firstVisible) firstVisible = item;
            });

            // Highlight first visible item
            if (firstVisible) {
                firstVisible.classList.add('bg-dc-panel');
            }
        },

        _getHighlighted() {
            return $('.cmdk-item.bg-dc-panel:not(.hidden)');
        },

        _moveHighlight(direction) {
            const items = $$('.cmdk-item:not(.hidden)');
            if (!items.length) return;

            const current = this._getHighlighted();
            let idx = current ? items.indexOf(current) : -1;

            if (current) current.classList.remove('bg-dc-panel');

            idx += direction;
            if (idx < 0) idx = items.length - 1;
            if (idx >= items.length) idx = 0;

            items[idx].classList.add('bg-dc-panel');
            items[idx].scrollIntoView({ block: 'nearest' });
        },

        _executeHighlighted() {
            const item = this._getHighlighted();
            if (!item) return;

            const action = item.dataset.action;
            const target = item.dataset.target;

            if (action === 'navigate' && target) {
                navigate(target);
            }
            this.close();
        },
    };


    /* ───────────────────────────────────────────────
       S0-J7 (cont): Cmd+K Input Events
       ─────────────────────────────────────────────── */

    function initCmdK() {
        const input = cmdk.inputEl();
        if (!input) return;

        input.addEventListener('input', (e) => {
            cmdk._filter(e.target.value);
        });

        input.addEventListener('keydown', (e) => {
            if (e.key === 'ArrowDown') {
                e.preventDefault();
                cmdk._moveHighlight(1);
            } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                cmdk._moveHighlight(-1);
            } else if (e.key === 'Enter') {
                e.preventDefault();
                cmdk._executeHighlighted();
            } else if (e.key === 'Escape') {
                e.preventDefault();
                cmdk.close();
            }
        });

        // Item clicks
        $$('.cmdk-item').forEach(item => {
            item.addEventListener('click', () => {
                const action = item.dataset.action;
                const target = item.dataset.target;
                if (action === 'navigate' && target) {
                    navigate(target);
                }
                cmdk.close();
            });
        });
    }


    /* ───────────────────────────────────────────────
       S0-J8: Badge API
       ─────────────────────────────────────────────── */

    function badge(tabId, count) {
        const el = $(`[data-badge="${tabId}"]`);
        if (!el) return;

        if (count && count > 0) {
            el.textContent = count > 99 ? '99+' : String(count);
            el.classList.remove('hidden');
        } else {
            el.textContent = '';
            el.classList.add('hidden');
        }
    }


    /* ───────────────────────────────────────────────
       S0-J8 (cont): Sidebar Collapse
       ─────────────────────────────────────────────── */

    const SIDEBAR_KEY = 'toc-sidebar-collapsed';

    function initSidebarCollapse() {
        const sidebar = $('#toc-sidebar');
        const btn = $('#sidebar-collapse-btn');
        if (!sidebar || !btn) return;

        // Restore state
        if (localStorage.getItem(SIDEBAR_KEY) === '1') {
            sidebar.classList.add('collapsed');
        }

        btn.addEventListener('click', () => {
            sidebar.classList.toggle('collapsed');
            localStorage.setItem(SIDEBAR_KEY, sidebar.classList.contains('collapsed') ? '1' : '0');
        });
    }


    /* ───────────────────────────────────────────────
       Keyboard Shortcuts
       ─────────────────────────────────────────────── */

    function initKeyboard() {
        document.addEventListener('keydown', (e) => {
            if (document.querySelector('dialog[open]')) return;
            // Cmd+K or Ctrl+K → toggle command palette
            if ((e.metaKey || e.ctrlKey) && e.key === 'k') {
                e.preventDefault();
                cmdk.toggle();
                return;
            }

            // Escape → close topmost overlay
            if (e.key === 'Escape') {
                // Command palette
                const cmdPalette = cmdk.el();
                if (cmdPalette && !cmdPalette.classList.contains('hidden')) {
                    cmdk.close();
                    return;
                }

                // Freeze modal
                const freezeModal = $('#modal-freeze');
                if (freezeModal && !freezeModal.classList.contains('hidden')) {
                    freezeModal.classList.add('hidden');
                    return;
                }

                // Drawer
                const drawerEl = drawer.el();
                if (drawerEl && !drawerEl.classList.contains('hidden')) {
                    drawer.close();
                    return;
                }
            }
        });
    }


    /* ───────────────────────────────────────────────
       Utility: Escape HTML
       ─────────────────────────────────────────────── */

    function escapeHtml(str) {
        const div = document.createElement('div');
        div.textContent = str;
        return div.innerHTML;
    }


    /* ───────────────────────────────────────────────
       Initialization
       ─────────────────────────────────────────────── */

    function init() {
        initSidebarCollapse();
        initCmdK();
        initKeyboard();
        ensureTimePrefs();

        // Set platform-aware modifier key label
        const modKeyEl = $('#toc-search-mod-key');
        if (modKeyEl) modKeyEl.textContent = MOD_KEY_LABEL;

        // Navigate to hash or default to overview
        const hash = window.location.hash.replace('#', '').trim();
        navigate(hash || 'overview', { replace: true });
    }

    // Defer routing until all the deferred tab scripts have registered their listeners.
    if (document.readyState === 'complete') {
        init();
    } else {
        document.addEventListener('DOMContentLoaded', init, { once: true });
    }


    /* ───────────────────────────────────────────────
       Public API — window.TOC
       ─────────────────────────────────────────────── */

    /* ── Build api helper: callable as api(url, opts) AND api.get/post/put/delete ── */
    const apiBase = CFG.apiBase || '';
    const _apiUrl = (path) => `${apiBase}/${String(path).replace(/^\//, '')}`;
    const api = function (path, opts) { return tocFetch(_apiUrl(path), opts); };
    api.url    = (path) => _apiUrl(path);
    api.get    = (path) => tocFetch(_apiUrl(path));
    api.post   = (path, data) => tocFetch(_apiUrl(path), { method: 'POST', body: data });
    api.put    = (path, data) => tocFetch(_apiUrl(path), { method: 'PUT', body: data });
    api.patch  = (path, data) => tocFetch(_apiUrl(path), { method: 'PATCH', body: data });
    api.delete = (path) => tocFetch(_apiUrl(path), { method: 'DELETE' });
    api.getRaw = async (path) => {
        const res = await fetch(_apiUrl(path), {
            headers: { 'X-CSRFToken': _resolveCsrfToken(), 'X-Requested-With': 'XMLHttpRequest' },
            credentials: 'same-origin',
        });
        if (!res.ok) throw new Error(`TOC API ${res.status}`);
        return res;
    };

    const time = {
        ensurePrefs: ensureTimePrefs,
        getPrefs: getTimePrefs,
        formatDateTime(value, options, locales) {
            return _formatWithPrefs(value, 'datetime', options || {}, locales);
        },
        formatDate(value, options, locales) {
            return _formatWithPrefs(value, 'date', options || {}, locales);
        },
        formatTime(value, options, locales) {
            return _formatWithPrefs(value, 'time', options || {}, locales);
        },
    };

    const TERMINAL_STATUSES = ['completed', 'archived', 'cancelled'];
    function isTerminalStatus() {
        return TERMINAL_STATUSES.includes((CFG.status || '').toLowerCase());
    }

    window.TOC = {
        config: CFG,
        slug: CFG.tournamentSlug || '',
        api,
        getCsrfToken: _resolveCsrfToken,
        time,
        navigate,
        fetch: tocFetch,
        tocFetch: tocFetch,
        drawer,
        dangerConfirm,
        toast,
        cmdk,
        badge,
        isTerminalStatus,
    };

})();
