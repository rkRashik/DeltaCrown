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

        // Re-init Lucide icons for newly visible panel
        if (typeof lucide !== 'undefined') {
            lucide.createIcons();
        }

        window.scrollTo(0, 0);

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
                        // Services may return a structured error object; show its text, not "[object Object]".
                        if (userMessage && typeof userMessage === 'object') userMessage = userMessage.message || '';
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

                _lastFetchAt = Date.now();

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
       Ask before acting
       ─────────────────────────────────────────────── */

    /**
     * One dialog for "are you sure" and "why".
     * Resolves to true (or the typed text when `input` is given), or null when cancelled.
     *
     * @param {{title: string, message?: string, confirmText?: string, cancelText?: string, danger?: boolean,
     *          input?: {label: string, value?: string, hint?: string, type?: string, required?: boolean, multiline?: boolean}}} opts
     */
    function ask({ title, message, confirmText = 'Confirm', cancelText = 'Cancel', danger = true, input = null }) {
        return new Promise((resolve) => {
            const modal = document.createElement('dialog');
            modal.className = 'tc-dialog';
            const attrs = input ? `id="tc-ask-input" class="tc-input" ${input.required === false ? '' : 'required'}` : '';
            modal.innerHTML = `<form method="dialog"><h2>${escapeHtml(title)}</h2>
                ${message ? `<p>${escapeHtml(message)}</p>` : ''}
                ${input ? `<div class="tc-field mt-4"><label for="tc-ask-input">${escapeHtml(input.label)}</label>
                    ${input.multiline ? `<textarea ${attrs} rows="3"></textarea>` : `<input ${attrs} type="${input.type || 'text'}">`}
                    ${input.hint ? `<p class="tc-hint">${escapeHtml(input.hint)}</p>` : ''}</div>` : ''}
                <div class="tc-dialog__foot">
                    <button type="button" class="tc-btn" data-cancel ${input ? '' : 'autofocus'}>${escapeHtml(cancelText)}</button>
                    <button class="tc-btn ${danger ? 'is-danger' : 'tc-btn-primary'}" value="ok">${escapeHtml(confirmText)}</button>
                </div></form>`;
            document.body.appendChild(modal);
            const field = modal.querySelector('#tc-ask-input');
            if (field) field.value = input.value || '';
            modal.querySelector('[data-cancel]').addEventListener('click', () => modal.close(''));
            modal.addEventListener('close', () => {
                const ok = modal.returnValue === 'ok';
                modal.remove();
                resolve(!ok ? null : field ? field.value.trim() : true);
            });
            modal.showModal();
            field?.focus();
        });
    }

    function dangerConfirm({ title, message, confirmText, onConfirm, variant }) {
        ask({ title, message, confirmText, danger: variant !== 'warning' }).then(ok => ok && onConfirm());
    }

    /** The same "nothing here" block on every screen. */
    function empty(icon, title, text = '') {
        return `<div class="tc-empty"><i data-lucide="${icon}" aria-hidden="true"></i><strong>${escapeHtml(title)}</strong>${text ? `<p>${escapeHtml(text)}</p>` : ''}</div>`;
    }

    /** Picture of a player or team, or their first letter. */
    function face(name, image) {
        return image ? `<img class="tc-face" src="${escapeHtml(image)}" alt="" loading="lazy" width="36" height="36">` : `<span class="tc-face" aria-hidden="true">${escapeHtml((name || '?').trim().charAt(0).toUpperCase())}</span>`;
    }

    /** Runs one server action: says what happened, or why it did not. Returns the answer, or null when it failed. */
    async function act(request, done) {
        try {
            const result = await request;
            const text = typeof done === 'function' ? done(result) : done;
            if (text) toast(text, 'success');
            return result || {};
        } catch (e) {
            toast(e.message, 'error');
            return null;
        }
    }

    /** A list of label and value. Leaves out empty values. Pass { html } for a badge or a link. */
    function facts(rows, extra = '') {
        const body = rows.filter(([, value]) => value !== null && value !== undefined && value !== '' && value !== false)
            .map(([label, value]) => `<div><dt>${escapeHtml(label)}</dt><dd>${value.html ?? escapeHtml(value)}</dd></div>`).join('');
        return body && `<dl class="tc-facts-list ${extra}">${body}</dl>`;
    }

    /** Only web addresses and site paths may become a link. */
    function safeUrl(url) {
        return /^(https?:\/\/|\/(?!\/))/i.test(url || '') ? url : '';
    }

    /** "1–50 of 120" with arrows. `action` gets the page number. */
    function pages({ page, pages: last, page_size: size, total }, action) {
        if (last <= 1) return '';
        const arrow = (to, icon, label) => `<button type="button" class="tc-icon-btn" aria-label="${label}" ${to < 1 || to > last ? 'disabled' : ''} data-click="${action}" data-click-args="[${to}]"><i data-lucide="${icon}" aria-hidden="true"></i></button>`;
        return `<nav class="tc-pages" aria-label="Pages"><span>${(page - 1) * size + 1}–${Math.min(page * size, total)} of ${total}</span>${arrow(page - 1, 'chevron-left', 'Previous page')}${arrow(page + 1, 'chevron-right', 'Next page')}</nav>`;
    }

    function bar(done, total) {
        return `<div class="tc-bar"><i style="width:${total ? Math.min(100, Math.round((done / total) * 100)) : 0}%"></i></div>`;
    }

    /** Saves rows as a CSV file. Cells that look like a formula are defused, because spreadsheets run them. */
    function download(name, rows) {
        const cell = (value) => `"${String(value ?? '').replace(/^([=+\-@])/, "'$1").replace(/"/g, '""')}"`;
        const link = document.createElement('a');
        link.href = URL.createObjectURL(new Blob([rows.map((row) => row.map(cell).join(',')).join('\r\n')], { type: 'text/csv;charset=utf-8' }));
        link.download = name;
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    }

    /** Loads a screen when it opens, and again every `every` ms while it stays open. */
    function screen(tabId, load, every = 30000) {
        let timer;
        document.addEventListener('toc:tab-changed', ({ detail }) => {
            clearInterval(timer);
            if (detail.tab !== tabId) return;
            load();
            if (every && !isTerminalStatus()) timer = setInterval(() => { if (!document.hidden) load({ background: true }); }, every);
        });
    }

    /** What a screen shows when its first load fails. */
    function failed(box, error) {
        box.innerHTML = empty('wifi-off', 'This could not load', `${error.message} It tries again while the screen is open.`);
        icons();
    }

    /** "A vs B", or just the name of a battle royale lobby. */
    const versus = (a, b) => (b ? `${a} vs ${b}` : a);

    /** A server round name in plain words: "LB R2" is "Lower round 2", "WB Semifinal" is "Upper semifinal". */
    function round(name) {
        return String(name || '').replace(' · ', ', ').replace(/^LB R/, 'Lower round ').replace(/^WB R/, 'Upper round ').replace(/^GF$/, 'Grand final').replace('Grand Final Reset', 'Decider').replace('Third Place Match', 'Third place')
            .replace(/^WB /, 'Upper ').replace(/^LB /, 'Lower ').replace(/^(Upper|Lower|Grand) ([A-Z])/, (_, side, letter) => `${side} ${letter.toLowerCase()}`);
    }

    /** "Thu 24 Dec, 9:30 PM" in the organizer's own time format. */
    function when(value) {
        return _formatWithPrefs(value, 'datetime', { weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }, 'en-GB').replace(/ (am|pm)$/, (m) => m.toUpperCase());
    }

    function ago(value) {
        const minutes = Math.floor((Date.now() - new Date(value)) / 60000);
        if (minutes < 1) return 'just now';
        if (minutes < 60) return `${minutes} min ago`;
        if (minutes < 1440) return `${Math.floor(minutes / 60)} h ago`;
        const days = Math.floor(minutes / 1440);
        return `${days} ${days === 1 ? 'day' : 'days'} ago`;
    }

    function icons() {
        if (typeof lucide !== 'undefined') lucide.createIcons();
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

    function toast(message, type = 'info', opts = {}) {
        const stack = $('#toc-toast-stack');
        if (!stack) return;

        const duration = opts.duration ?? 5000;
        const el = document.createElement('div');
        el.className = `tc-toast is-${TOAST_ICONS[type] ? type : 'info'}`;
        el.innerHTML = `
            <i data-lucide="${TOAST_ICONS[type] || TOAST_ICONS.info}" aria-hidden="true"></i>
            <span>${escapeHtml(message)}</span>
            <button type="button" class="tc-icon-btn" data-toast-dismiss aria-label="Dismiss"><i data-lucide="x" aria-hidden="true"></i></button>
        `;
        stack.appendChild(el);
        // The top layer is the only place above an open dialog.
        if (stack.showPopover) {
            stack.popover = 'manual';
            if (stack.matches(':popover-open')) stack.hidePopover();
            stack.showPopover();
        }
        if (typeof lucide !== 'undefined') lucide.createIcons();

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
        el?.remove();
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
                this._filter('');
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

        _filter(query) {
            const words = query.toLowerCase().trim().split(/\s+/);
            let first = null;
            $$('.cmdk-item').forEach(item => {
                const text = item.textContent.toLowerCase();
                const visible = words.every(word => text.includes(word));
                item.classList.toggle('hidden', !visible);
                delete item.dataset.on;
                if (visible && !first) first = item;
            });
            if (first) first.dataset.on = '';
            $('#cmdk-none')?.classList.toggle('hidden', !!first);
        },

        _moveHighlight(direction) {
            const items = $$('.cmdk-item:not(.hidden)');
            if (!items.length) return;
            const current = items.findIndex(item => 'on' in item.dataset);
            if (current >= 0) delete items[current].dataset.on;
            const next = items[(current + direction + items.length) % items.length];
            next.dataset.on = '';
            next.scrollIntoView({ block: 'nearest' });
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
                $('.cmdk-item[data-on]:not(.hidden)')?.click();
            } else if (e.key === 'Escape') {
                e.preventDefault();
                cmdk.close();
            }
        });

        $$('.cmdk-item').forEach(item => item.addEventListener('click', () => cmdk.close()));
    }


    /* ───────────────────────────────────────────────
       S0-J8: Badge API
       ─────────────────────────────────────────────── */

    /** Count on a menu item. A closed group shows the sum of its screens. */
    function badge(tabId, count) {
        $$(`[data-badge="${tabId}"]`).forEach(el => _setCount(el, count));
        $$('[data-workspace-section]').forEach(section => {
            const sum = $$('[data-badge]', section).reduce((total, el) => total + Number(el.dataset.count || 0), 0);
            $$(`[data-group-badge="${section.dataset.workspaceSection}"]`).forEach(el => _setCount(el, sum));
        });
    }

    function _setCount(el, count) {
        el.dataset.count = count > 0 ? count : 0;
        el.textContent = count > 99 ? '99+' : count > 0 ? String(count) : '';
        el.classList.toggle('hidden', !(count > 0));
    }


    /* Long-open tabs: say so instead of showing old numbers. */
    const STALE_AFTER_MS = 5 * 60 * 1000;
    let _lastFetchAt = Date.now();
    let _staleToast = null;
    setInterval(() => {
        if (document.hidden || _staleToast?.isConnected || Date.now() - _lastFetchAt < STALE_AFTER_MS) return;
        _staleToast = toast('This screen has been open for a while. Reload to see the latest.', 'info', { duration: 0 });
    }, 60000);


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
        div.textContent = str ?? '';
        return div.innerHTML.replace(/"/g, '&quot;');
    }


    /* ───────────────────────────────────────────────
       Initialization
       ─────────────────────────────────────────────── */

    function init() {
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
    api.post   = (path, data, opts) => tocFetch(_apiUrl(path), { method: 'POST', body: data, ...(opts || {}) });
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

    /** May this person do it? The server checks again; this only decides what to show. */
    const can = (capability) => (window.TOC_USER_CAPABILITIES || []).some((item) => item === 'full_access' || item === capability);

    window.TOC = {
        ...window.TOC,  // lock() from toc-workspace.js
        config: CFG,
        can,
        slug: CFG.tournamentSlug || '',
        api,
        getCsrfToken: _resolveCsrfToken,
        time,
        navigate,
        fetch: tocFetch,
        tocFetch: tocFetch,
        drawer,
        dangerConfirm,
        ask,
        esc: escapeHtml,
        empty,
        face,
        act,
        bar,
        facts,
        safeUrl,
        pages,
        download,
        screen,
        failed,
        icons,
        versus,
        round,
        when,
        ago,
        toast,
        cmdk,
        badge,
        isTerminalStatus,
    };

})();
