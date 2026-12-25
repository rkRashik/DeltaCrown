/**
 * TOC Sprint 10G — Settings & Configuration (1:1 Database Parity)
 * =================================================================
 * Full game-aware tournament settings with dynamic section visibility.
 * Sections: Basic, Media, Format, Schedule, Venue, Fees, Payment Methods,
 *           Prizes, Rules, Features, Social, Game Config, Map Pool,
 *           Regions, Rulebook, BR Scoring, Certs, Waitlist, SEO.
 */
;(function () {
    'use strict';

    const NS = (window.TOC = window.TOC || {});
    const API = (ep, opts) => NS.api(ep, opts);
    const CFG = () => window.TOC_CONFIG || {};
    const esc = (s) => { const d = document.createElement('div'); d.textContent = s || ''; return d.innerHTML.replaceAll('"', '&quot;').replaceAll("'", '&#39;'); };
    const showOverlay = (...a) => NS.rbac?.showOverlay?.(...a) || console.warn('showOverlay unavailable');
    const closeOverlay = () => NS.rbac?.closeOverlay?.();
    const toast = (m, t) => NS.toast?.(m, t);
    const _richTextEditors = new Map();
    const setVal = (container, field, value, html) => {
        // Defensive: accept (container, field, value) OR a misused
        // (elementId, value) — older callers (applyScoringPreset, etc.)
        // pass an element id as the first arg and only two arguments.
        // Without this guard the string ``container`` has no
        // ``querySelector`` and the entire settings UI crashes.
        if (value === undefined && typeof container === 'string') {
            const byId = document.getElementById(container);
            if (!byId) return;
            const v = field;
            if (byId.type === 'checkbox') byId.checked = !!v;
            else if (byId.tagName === 'TEXTAREA') {
                const editor = _richTextEditors.get(byId);
                if (editor) editor.setData(v || '');
                else byId.value = v || '';
            }
            else byId.value = v ?? '';
            return;
        }
        if (!container || typeof container.querySelector !== 'function') return;
        const el = container.querySelector('[data-field="' + field + '"]');
        if (!el) return;
        if (el.type === 'checkbox') el.checked = !!value;
        else if (el.tagName === 'TEXTAREA') {
            const editor = _richTextEditors.get(el);
            if (editor) editor.setData(value || '', html);
            else el.value = value || '';
        }
        else el.value = value ?? '';
    };
    const getVal = (container, field) => {
        const el = container?.querySelector('[data-field="' + field + '"]');
        if (!el) return undefined;
        if (el.type === 'checkbox') return el.checked;
        if (el.type === 'number') return el.value === '' ? null : Number(el.value);
        if (el.type === 'datetime-local') return el.value ? el.value.replace('T', ' ') : null;
        if (el.tagName === 'TEXTAREA') {
            const editor = _richTextEditors.get(el);
            return editor ? editor.getData() : el.value;
        }
        return el.value;
    };
    const gatherFields = (containerId) => {
        const c = document.getElementById(containerId);
        if (!c) return {};
        const data = {};
        c.querySelectorAll('[data-field]').forEach(el => {
            if (el.disabled && el.closest('[data-team-only]')) return;
            const k = el.getAttribute('data-field');
            if (el.type === 'checkbox') data[k] = el.checked;
            else if (el.type === 'number') data[k] = el.value === '' ? null : Number(el.value);
            else if (el.type === 'datetime-local') data[k] = el.value ? el.value.replace('T', ' ') : null;
            else if (el.tagName === 'TEXTAREA') {
                const editor = _richTextEditors.get(el);
                data[k] = editor ? editor.getData() : el.value;
            }
            else data[k] = el.value;
        });
        return data;
    };

    /* State */
    let vetoSequence = [];
    let rulebookVersions = [];
    let paymentMethods = [];
    let _settingsInflight = null;
    let _settingsLastInitAt = 0;
    let _settingsLoadedOnce = false;
    let _settingsDirty = false;
    let _suspendDirtyTracking = false;
    let _fieldSectionMap = null;
    const _sectionState = {};
    let _settingsVersion = null;
    const _sectionSnapshots = {};
    const _sectionRichSnapshots = {};

    const SETTINGS_CACHE_TTL_MS = 90000;
    const SETTINGS_SECTION_IDS = [
        'settings-basic',
        'settings-media',
        'settings-format',
        'settings-dates',
        'settings-venue',
        'settings-fees',
        'settings-prizes',
        'settings-rules',
        'settings-features',
        'settings-social',
        'settings-waitlist',
        'settings-seo',
    ];

    const OFFICIAL_SOCIAL_DEFAULTS = {
        social_facebook: 'https://www.facebook.com/ownlobbygg',
        social_discord: 'https://discord.gg/UaHRC8Cd',
        social_youtube: '',
        social_instagram: 'https://www.instagram.com/ownlobbygg/',
        contact_phone: '+8801789560202',
        social_website: 'https://ownlobby.com',
    };

    const SETTINGS_CUSTOM_SECTION_SAVERS = {
        'settings-game-section': function () { return saveGameConfig(); },
        'settings-br-section': function () { return saveBRScoring(); },
        'settings-scoring-section': function () { return saveScoringConfig(); },
    };

    function isSettingsTabActive() {
        return (window.location.hash || '').replace('#', '') === 'settings';
    }

    function hasFreshSettingsCache() {
        return _settingsLoadedOnce && _settingsLastInitAt > 0 && (Date.now() - _settingsLastInitAt) < SETTINGS_CACHE_TTL_MS;
    }

    function _formatTime(date) {
        if (!(date instanceof Date) || Number.isNaN(date.getTime())) return '';
        return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    }

    function setSettingsSyncStatus(state, note) {
        const el = document.getElementById('settings-sync-status');
        if (!el) return;

        if (state === 'loading') {
            el.className = 'text-[10px] font-mono text-dc-warning mt-1';
            el.textContent = note || 'Syncing settings...';
            return;
        }

        if (state === 'error') {
            el.className = 'text-[10px] font-mono text-dc-danger mt-1';
            el.textContent = note || 'Sync failed';
            return;
        }

        if (_settingsLastInitAt > 0) {
            el.className = 'text-[10px] font-mono text-dc-text mt-1';
            el.textContent = 'Last sync ' + _formatTime(new Date(_settingsLastInitAt));
            return;
        }

        el.className = 'text-[10px] font-mono text-dc-text mt-1';
        el.textContent = 'Not synced yet';
    }

    function setSettingsErrorBanner(message) {
        const el = document.getElementById('settings-error-banner');
        if (!el) return;

        if (!message) {
            el.classList.add('hidden');
            el.innerHTML = '';
            return;
        }

        el.classList.remove('hidden');
        el.innerHTML = '<div class="flex items-start gap-3">'
            + '<i data-lucide="wifi-off" class="w-4 h-4 text-dc-danger shrink-0 mt-0.5"></i>'
            + '<div class="min-w-0 flex-1">'
            + '<p class="text-xs font-bold text-white">Settings refresh failed</p>'
            + '<p class="text-[11px] text-dc-text mt-1">' + esc(message) + '</p>'
            + '<button type="button" class="mt-2 px-2.5 py-1 rounded border border-dc-danger/40 text-[10px] font-bold uppercase tracking-wider text-dc-danger hover:bg-dc-danger/20 transition-colors" data-click="TOC.settings.init" data-click-args="[{&quot;force&quot;:true}]">Retry now</button>'
            + '</div></div>';
        if (typeof lucide !== 'undefined') {
            try { lucide.createIcons(); } catch (e) { /* ok */ }
        }
    }

    function _markSettingsDirty (isDirty) {
        if (_suspendDirtyTracking) return;
        _settingsDirty = !!isDirty;

        const dirtyEl = document.getElementById('settings-dirty-indicator');
        if (dirtyEl) dirtyEl.classList.toggle('hidden', !_settingsDirty);

        const saveBtn = document.getElementById('btn-settings-save-all');
        if (saveBtn) {
            saveBtn.disabled = !_settingsDirty;
            saveBtn.classList.toggle('opacity-50', !_settingsDirty);
            saveBtn.classList.toggle('cursor-not-allowed', !_settingsDirty);
            if (_settingsDirty) {
                saveBtn.title = 'Save pending settings changes';
            } else {
                saveBtn.title = 'No pending settings changes';
            }
        }
    }

    function _buildFieldSectionMap () {
        if (_fieldSectionMap) return _fieldSectionMap;
        _fieldSectionMap = {};
        document.querySelectorAll('[id^="settings-"][data-field], [id^="settings-"] [data-field]').forEach(function (el) {
            const field = el.getAttribute('data-field');
            if (!field) return;
            const section = el.closest('[id^="settings-"]');
            if (!section || !section.id) return;
            _fieldSectionMap[field] = section.id;
        });
        return _fieldSectionMap;
    }

    function _ensureSectionStateBadges () {
        document.querySelectorAll('#view-settings [id^="settings-"]').forEach(function (section) {
            const details = section.closest('.toc-settings-section');
            if (!details) return;
            const summaryTitle = details.querySelector('header span');
            if (!summaryTitle || summaryTitle.querySelector('[data-settings-section-state]')) return;
            const pill = document.createElement('span');
            pill.setAttribute('data-settings-section-state', section.id);
            pill.className = 'hidden ml-2 px-2 py-0.5 rounded-full text-[9px] uppercase tracking-wider font-bold border';
            summaryTitle.appendChild(pill);
        });
    }

    function _renderSectionState (sectionId, state, text) {
        const pill = document.querySelector('[data-settings-section-state="' + sectionId + '"]');
        if (!pill) return;

        if (!state || state === 'clean') {
            pill.classList.add('hidden');
            pill.textContent = '';
            return;
        }

        pill.classList.remove('hidden');
        pill.classList.remove('border-dc-warning/40', 'text-dc-warning', 'bg-dc-warning/10');
        pill.classList.remove('border-dc-success/40', 'text-dc-success', 'bg-dc-success/10');
        pill.classList.remove('border-theme/40', 'text-theme', 'bg-theme/10');
        pill.classList.remove('border-dc-danger/40', 'text-dc-danger', 'bg-dc-danger/10');

        if (state === 'dirty') {
            pill.classList.add('border-dc-warning/40', 'text-dc-warning', 'bg-dc-warning/10');
            pill.textContent = text || 'Unsaved';
            return;
        }

        if (state === 'saving') {
            pill.classList.add('border-theme/40', 'text-theme', 'bg-theme/10');
            pill.textContent = text || 'Saving';
            return;
        }

        if (state === 'saved') {
            pill.classList.add('border-dc-success/40', 'text-dc-success', 'bg-dc-success/10');
            pill.textContent = text || 'Saved';
            return;
        }

        if (state === 'error') {
            pill.classList.add('border-dc-danger/40', 'text-dc-danger', 'bg-dc-danger/10');
            pill.textContent = text || 'Fix errors';
        }
    }

    function _setSectionState (sectionId, state, text) {
        if (!sectionId) return;
        _sectionState[sectionId] = state;
        _renderSectionState(sectionId, state, text);
    }

    function _refreshGlobalDirtyFromSections () {
        _markSettingsDirty(_dirtySections().length > 0);
    }

    function _syncConditionalVisibility () {
        syncModeVisibility();
        syncCheckInVisibility();
        syncFeeVisibility();
        syncNoShowVisibility();
        syncParticipationVisibility();
        renderRoundRules();
    }

    function _captureSectionSnapshot (sectionId) {
        if (!sectionId) return;
        _sectionSnapshots[sectionId] = gatherFields(sectionId);
        const section = document.getElementById(sectionId);
        _sectionRichSnapshots[sectionId] = {};
        section?.querySelectorAll('textarea[data-field]').forEach(function (input) {
            const editor = _richTextEditors.get(input);
            if (editor) _sectionRichSnapshots[sectionId][input.dataset.field] = editor.getHTML();
        });
    }

    function _captureAllSectionSnapshots () {
        SETTINGS_SECTION_IDS.forEach(function (sectionId) {
            _captureSectionSnapshot(sectionId);
        });
    }

    function _restoreSectionSnapshots (sectionIds) {
        _suspendDirtyTracking = true;
        try {
            (sectionIds || []).forEach(function (sectionId) {
                const section = document.getElementById(sectionId);
                const snapshot = _sectionSnapshots[sectionId];
                if (!section || !snapshot) return;
                Object.keys(snapshot).forEach(function (field) {
                    setVal(section, field, snapshot[field], _sectionRichSnapshots[sectionId]?.[field]);
                });
                _setSectionState(sectionId, 'clean');
            });
            _syncConditionalVisibility();
        } finally {
            _suspendDirtyTracking = false;
        }
    }

    function _updateSettingsVersionFromResponse (result) {
        const version = result && result.settings_version;
        if (typeof version === 'string' && version.length > 0) {
            _settingsVersion = version;
        }
    }

    function _markAllSections (state) {
        document.querySelectorAll('#view-settings [id^="settings-"]').forEach(function (section) {
            _setSectionState(section.id, state);
        });
    }

    function _dirtySections () {
        return Object.keys(_sectionState).filter(function (sectionId) {
            return ['dirty', 'saving', 'error'].includes(_sectionState[sectionId]);
        });
    }

    function _clearFieldErrors () {
        document.querySelectorAll('[data-settings-field-error-for]').forEach(function (el) { el.remove(); });
        document.querySelectorAll('[data-field]').forEach(function (fieldEl) {
            fieldEl.classList.remove('border-dc-danger', 'ring-1', 'ring-dc-danger/40');
            fieldEl.removeAttribute('aria-invalid');
            fieldEl.removeAttribute('aria-describedby');
        });
    }

    function _applyFieldErrors (fieldErrors, sectionErrors) {
        _clearFieldErrors();

        const map = _buildFieldSectionMap();
        const sectionsWithErrors = new Set();
        let focused = false;

        Object.entries(fieldErrors || {}).forEach(function (entry) {
            const field = entry[0];
            const messages = Array.isArray(entry[1]) ? entry[1] : [String(entry[1] || 'Invalid value')];
            const input = Array.from(document.querySelectorAll('#view-settings [data-field]')).find(el => el.dataset.field === field);
            if (!input) return;

            input.classList.add('border-dc-danger', 'ring-1', 'ring-dc-danger/40');
            input.setAttribute('aria-invalid', 'true');

            const errId = 'settings-error-' + field;
            input.setAttribute('aria-describedby', errId);

            const msgEl = document.createElement('p');
            msgEl.id = errId;
            msgEl.setAttribute('data-settings-field-error-for', field);
            msgEl.className = 'mt-1 text-[11px] text-dc-danger';
            msgEl.textContent = messages[0] || 'Invalid value';
            input.insertAdjacentElement('afterend', msgEl);

            const sectionId = map[field];
            if (sectionId) sectionsWithErrors.add(sectionId);

            if (!focused) {
                const panel = input.closest('[data-settings-category]');
                if (panel && panel.hidden) {
                    document.querySelector('[data-settings-category-target="' + panel.dataset.settingsCategory + '"]')?.click();
                }
                input.focus();
                focused = true;
            }
        });

        Object.keys(sectionErrors || {}).forEach(function (sectionId) {
            sectionsWithErrors.add(sectionId);
        });

        sectionsWithErrors.forEach(function (sectionId) {
            _setSectionState(sectionId, 'error');
        });
    }

    async function _extractErrorPayload (e) {
        if (e?.payload) return e.payload; // tocFetch has already consumed the response body
        if (!e || !e.response) return null;
        try {
            return await e.response.clone().json();
        } catch (ignored) {
            return null;
        }
    }

    function _bindDirtyTracking () {
        const sections = SETTINGS_SECTION_IDS.concat(['settings-game-config', 'settings-br-scoring', 'settings-scoring']);

        sections.forEach(function (id) {
            const el = document.getElementById(id);
            if (!el || el.dataset.dirtyBound === '1') return;
            el.dataset.dirtyBound = '1';

            ['input', 'change'].forEach(function (evt) {
                el.addEventListener(evt, function (event) {
                    // File inputs upload on their own; round-rule controls report through their hidden field.
                    if (_suspendDirtyTracking || event.target.type === 'file' || event.target.closest('#round-rules')) return;
                    _setSectionState(id, 'dirty');
                    _refreshGlobalDirtyFromSections();
                });
            });
        });

        const officialToggle = document.querySelector('#settings-basic [data-field="is_official"]');
        if (officialToggle && officialToggle.dataset.officialDefaultsBound !== '1') {
            officialToggle.dataset.officialDefaultsBound = '1';
            officialToggle.addEventListener('change', function () {
                if (!officialToggle.checked) return;
                const social = document.getElementById('settings-social');
                if (!social) return;

                let changed = false;
                Object.keys(OFFICIAL_SOCIAL_DEFAULTS).forEach(function (field) {
                    const current = getVal(social, field);
                    if (current === undefined || current === null || String(current).trim() === '') {
                        setVal(social, field, OFFICIAL_SOCIAL_DEFAULTS[field]);
                        changed = true;
                    }
                });

                if (changed) {
                    _setSectionState('settings-social', 'dirty');
                    _refreshGlobalDirtyFromSections();
                    toast('Official defaults applied to Social links', 'info');
                }
            });
        }
    }

    function _mountRichTextEditor(input) {
        if (!input || !window.TournamentRichText) return null;
        const shell = document.createElement('div');
        shell.className = 'tournament-editor';
        const toolbar = document.createElement('div');
        const editor = document.createElement('div');
        editor.className = 'tournament-editor-body';
        editor.contentEditable = 'true';
        editor.dataset.placeholder = input.placeholder;
        shell.append(toolbar, editor);
        const control = window.TournamentRichText.mount(input, editor, toolbar, input.dataset.richtext);
        control.setData(input.value);
        input.hidden = true;
        input.after(shell);
        return control;
    }

    function _initRichTextEditors() {
        if (!window.TournamentRichText) return;
        for (const input of document.querySelectorAll('#view-settings textarea[data-richtext]')) {
            if (!_richTextEditors.has(input)) _richTextEditors.set(input, _mountRichTextEditor(input));
        }
    }

    function _associateSettingsLabels() {
        document.querySelectorAll('#view-settings input[type="checkbox"][data-field]').forEach(el => el.setAttribute('role', 'switch'));
        document.querySelectorAll('#view-settings label:not([for])').forEach((label, index) => {
            if (label.control) return;
            const control = label.nextElementSibling;
            if (!control?.matches('input, select, textarea')) return;
            if (!control.id) control.id = 'toc-setting-field-' + index;
            label.htmlFor = control.id;
        });
    }

    function _initCategoryNavigation () {
        const nav = document.querySelector('.toc-settings-nav');
        if (!nav || nav.dataset.bound) return;
        nav.dataset.bound = '1';
        const panels = Array.from(document.querySelectorAll('#view-settings [data-settings-category]'));
        const buttons = Array.from(nav.querySelectorAll('[data-settings-category-target]'));
        function revealSelected() {
            const selected = nav.querySelector('[aria-current="page"]');
            if (!selected || nav.scrollWidth <= nav.clientWidth) return;
            const strip = nav.getBoundingClientRect();
            const item = selected.getBoundingClientRect();
            if (item.left < strip.left || item.right > strip.right) {
                nav.scrollLeft += (item.left + item.right - strip.left - strip.right) / 2;
            }
        }
        function select(category, updateHistory) {
            if (!buttons.some(button => button.dataset.settingsCategoryTarget === category)) category = 'general';
            panels.forEach(function (panel) {
                panel.hidden = panel.dataset.settingsCategory !== category;
            });
            buttons.forEach(function (button) {
                if (button.dataset.settingsCategoryTarget === category) button.setAttribute('aria-current', 'page');
                else button.removeAttribute('aria-current');
            });
            requestAnimationFrame(revealSelected);
            if (updateHistory) {
                const url = new URL(window.location.href);
                url.searchParams.set('settings', category);
                history.pushState(null, '', url);
            }
        }
        nav.addEventListener('click', function (event) {
            const button = event.target.closest('[data-settings-category-target]');
            if (button) select(button.dataset.settingsCategoryTarget, true);
        });
        window.addEventListener('popstate', function () {
            select(new URL(window.location.href).searchParams.get('settings') || 'general', false);
        });
        document.fonts.ready.then(revealSelected);
        document.addEventListener('toc:tab-changed', function (event) {
            if (event.detail?.tab === 'settings') requestAnimationFrame(revealSelected);
        });
        select(new URL(window.location.href).searchParams.get('settings') || 'general', false);
    }

    function _ensureSectionActionButtons () {
        const detailsBlocks = document.querySelectorAll('#view-settings .toc-settings-section');
        detailsBlocks.forEach(function (details) {
            if (!details || details.dataset.sectionSaveBound === '1') return;

            const summary = details.querySelector(':scope > header');
            if (!summary) return;

            let sectionId = null;
            const candidates = Array.from(details.querySelectorAll('[id^="settings-"]'));
            const modelSection = candidates.find(function (el) {
                return SETTINGS_SECTION_IDS.includes(el.id) || !!el.querySelector('[data-field]');
            });
            if (modelSection) {
                sectionId = modelSection.id;
            }

            const detailsId = details.id || '';
            const hasCustomSaver = typeof SETTINGS_CUSTOM_SECTION_SAVERS[detailsId] === 'function';
            if (!sectionId && !hasCustomSaver) return;

            const legacyActionWrap = details.querySelector(':scope > .toc-settings-section-actions');
            if (legacyActionWrap) legacyActionWrap.remove();

            const btn = document.createElement('button');
            btn.type = 'button';
            btn.setAttribute('data-settings-save-detail', detailsId || sectionId || 'generic');
            btn.className = 'ml-3 px-3 py-1 rounded-md border text-[10px] font-bold uppercase tracking-wider transition-colors '
                + 'border-theme/35 text-theme hover:text-white hover:border-theme/60 hover:bg-theme/15';
            btn.textContent = 'Save';

            if (SETTINGS_SECTION_IDS.includes(sectionId)) {
                const cancel = document.createElement('button');
                cancel.type = 'button';
                cancel.textContent = 'Cancel';
                cancel.dataset.settingsCancel = sectionId;
                cancel.className = 'toc-workspace-button';
                cancel.addEventListener('click', function () {
                    _restoreSectionSnapshots([sectionId]);
                    _clearFieldErrors();
                    _refreshGlobalDirtyFromSections();
                });
                summary.append(cancel);
            }

            const chevron = summary.querySelector('i[data-lucide="chevron-down"]');
            if (chevron && chevron.parentNode === summary) {
                summary.insertBefore(btn, chevron);
            } else {
                summary.appendChild(btn);
            }

            if (btn) {
                btn.addEventListener('click', function (evt) {
                    evt.preventDefault();
                    evt.stopPropagation();

                    if (hasCustomSaver) {
                        SETTINGS_CUSTOM_SECTION_SAVERS[detailsId]();
                        return;
                    }

                    if (sectionId) {
                        saveSection(sectionId);
                        return;
                    }


                });
            }

            details.dataset.sectionSaveBound = '1';
        });
    }

    function _normalizeSettingsPayload (payload) {
        const normalized = Object.assign({}, payload || {});
        if (typeof normalized.meta_keywords === 'string') {
            normalized.meta_keywords = normalized.meta_keywords.split(',').map(function (s) { return s.trim(); }).filter(Boolean);
        }
        if (typeof normalized.lobby_round_overrides === 'string') {
            const raw = normalized.lobby_round_overrides.trim();
            if (!raw) {
                normalized.lobby_round_overrides = {};
            } else {
                try {
                    normalized.lobby_round_overrides = JSON.parse(raw);
                } catch (_err) {
                    // Keep raw string so backend validation can surface a targeted field error.
                }
            }
        }
        return normalized;
    }

    function _changedSettingsFields(sectionId, fields) {
        const snapshot = _sectionSnapshots[sectionId] || {};
        return Object.fromEntries(Object.entries(fields).filter(([key, value]) =>
            JSON.stringify(value) !== JSON.stringify(snapshot[key])));
    }

    function _finishSectionSave(sectionId, submitted) {
        const editedMeanwhile = submitted && JSON.stringify(gatherFields(sectionId)) !== JSON.stringify(submitted);
        _captureSectionSnapshot(sectionId);
        if (editedMeanwhile) {
            _sectionSnapshots[sectionId] = submitted;
            _setSectionState(sectionId, 'dirty');
            return;
        }
        _setSectionState(sectionId, 'saved');
        setTimeout(function () {
            if (_sectionState[sectionId] === 'saved') _setSectionState(sectionId, 'clean');
        }, 1600);
    }

    // The lifecycle can move on by itself, so the form follows the server's status.
    function _syncStatus(status) {
        const select = document.querySelector('#settings-basic [data-field="status"]');
        if (!select || !status) return;
        const snapshot = _sectionSnapshots['settings-basic'];
        if (!snapshot || select.value === snapshot.status || select.value === status) select.value = status;
        if (snapshot) snapshot.status = status;
    }

    function _reportSettingsSaveError(payload, error) {
        const problem = payload?.error;
        if (problem?.type === 'validation') {
            if (problem.current_status) {
                const select = document.querySelector('#settings-basic [data-field="status"]');
                if (select) select.value = problem.current_status;
                _syncStatus(problem.current_status);
            }
            _applyFieldErrors(problem.fields || {}, problem.sections || {});
            const first = Object.values(problem.fields || {})[0];
            const detail = problem.code === 'invalid_lifecycle_transition' ? '' : (Array.isArray(first) ? first[0] : first);
            toast(detail || problem.message || 'Validation failed', 'error');
        } else if (problem?.type === 'conflict') {
            toast('Settings changed elsewhere. Your edits are retained. Copy them before reloading to review the latest version.', 'warning');
        } else {
            toast('Save failed: ' + (error.message || error), 'error');
        }
    }

    async function saveSection(sectionId) {
        if (!document.getElementById(sectionId) || _sectionState[sectionId] === 'saving') return;
        _clearFieldErrors();
        const fields = gatherFields(sectionId);
        const payload = _normalizeSettingsPayload(_changedSettingsFields(sectionId, fields));
        if (!Object.keys(payload).length) {
            _setSectionState(sectionId, 'clean');
            _refreshGlobalDirtyFromSections();
            return;
        }
        if (_settingsVersion) payload.settings_version = _settingsVersion;
        _setSectionState(sectionId, 'saving');
        try {
            const result = await API('settings/', { method: 'PUT', body: JSON.stringify(payload) });
            _updateSettingsVersionFromResponse(result);
            _finishSectionSave(sectionId, fields);
            _syncStatus(result?.status);
            toast('Section saved', 'success');
        } catch (e) {
            _setSectionState(sectionId, 'error');
            _reportSettingsSaveError(await _extractErrorPayload(e), e);
        } finally {
            _refreshGlobalDirtyFromSections();
        }
    }

    /* ==================================================================
     * LOAD SETTINGS — populates all Tournament-model sections
     * ================================================================== */
    async function loadSettings () {
        try {
            _suspendDirtyTracking = true;
            let s = null;
            try {
                s = await API('settings/');
            } catch (apiErr) {
                const fallback = window.TOC_INITIAL_SETTINGS;
                if (fallback && typeof fallback === 'object' && fallback.basic && fallback.format) {
                    s = fallback;
                } else {
                    throw apiErr;
                }
            }
            if (!s || typeof s !== 'object' || !s.basic || !s.format) {
                const fallback = window.TOC_INITIAL_SETTINGS;
                if (fallback && typeof fallback === 'object' && fallback.basic && fallback.format) {
                    s = fallback;
                } else {
                    throw new Error('Settings payload is missing required sections.');
                }
            }
            if (typeof s?._meta?.settings_version === 'string' && s._meta.settings_version.length > 0) {
                _settingsVersion = s._meta.settings_version;
            }
            // Basic
            const basic = document.getElementById('settings-basic');
            if (basic && s.basic) {
                setVal(basic, 'name', s.basic.name);
                setVal(basic, 'status', s.basic.status);
                setVal(basic, 'description', s.basic.description, s.rich_text_html?.description);
                setVal(basic, 'is_official', s.basic.is_official);
                setVal(basic, 'is_featured', s.basic.is_featured);
            }
            // Media
            const media = document.getElementById('settings-media');
            if (media && s.media) {
                setVal(media, 'promo_video_url', s.media.promo_video_url);
                setVal(media, 'stream_twitch_url', s.media.stream_twitch_url);
                setVal(media, 'stream_youtube_url', s.media.stream_youtube_url);
                _showSavedMedia('banner_image', s.media.banner_image);
                _showSavedMedia('thumbnail_image', s.media.thumbnail_image);
            }
            // Format
            const fmt = document.getElementById('settings-format');
            if (fmt && s.format) {
                setVal(fmt, 'format', s.format.format);
                setVal(fmt, 'participation_type', s.format.participation_type);
                setVal(fmt, 'platform', s.format.platform);
                setVal(fmt, 'mode', s.format.mode);
                setVal(fmt, 'max_participants', s.format.max_participants);
                setVal(fmt, 'min_participants', s.format.min_participants);
                setVal(fmt, 'max_guest_teams', s.format.max_guest_teams);
                setVal(fmt, 'allow_display_name_override', s.format.allow_display_name_override);
                setVal(fmt, 'require_game_passport', s.format.require_game_passport);
                const passportBox = fmt.querySelector('[data-field="require_game_passport"]');
                const passportLock = fmt.querySelector('[data-passport-lock]');
                if (passportBox && passportLock) {
                    const reason = s.format.passport_policy_locked
                        ? 'Fixed: registration has opened or players are already entered.'
                        : (s.format.passport_optional_supported ? '' : 'Always on for team, Duo and API-verified events.');
                    passportBox.disabled = !!reason;
                    passportLock.textContent = reason;
                    passportLock.hidden = !reason;
                }
                // Sync the mode select trigger
                const modeSel = document.getElementById('setting-mode');
                if (modeSel) modeSel.value = s.format.mode || 'online';
            }
            // Dates
            const dates = document.getElementById('settings-dates');
            if (dates && s.dates) {
                ['registration_start', 'registration_end', 'tournament_start', 'tournament_end'].forEach(f => {
                    if (s.dates[f]) setVal(dates, f, s.dates[f].substring(0, 16));
                });
                if (s.dates.timezone_name) setVal(dates, 'timezone_name', s.dates.timezone_name);
            }
            // Venue
            const venue = document.getElementById('settings-venue');
            if (venue && s.venue) {
                setVal(venue, 'venue_name', s.venue.venue_name);
                setVal(venue, 'venue_city', s.venue.venue_city);
                setVal(venue, 'venue_address', s.venue.venue_address);
                setVal(venue, 'venue_map_url', s.venue.venue_map_url);
            }
            // Fees
            const fees = document.getElementById('settings-fees');
            if (fees && s.fees) {
                setVal(fees, 'has_entry_fee', s.fees.has_entry_fee);
                setVal(fees, 'entry_fee_amount', s.fees.entry_fee_amount);
                setVal(fees, 'entry_fee_currency', s.fees.entry_fee_currency);
                setVal(fees, 'entry_fee_deltacoin', s.fees.entry_fee_deltacoin);
                setVal(fees, 'payment_deadline_hours', s.fees.payment_deadline_hours);
                setVal(fees, 'refund_policy', s.fees.refund_policy);
                setVal(fees, 'refund_policy_text', s.fees.refund_policy_text, s.rich_text_html?.refund_policy_text);
                setVal(fees, 'enable_fee_waiver', s.fees.enable_fee_waiver);
                setVal(fees, 'fee_waiver_top_n_teams', s.fees.fee_waiver_top_n_teams);
            }
            // Prizes
            const prizes = document.getElementById('settings-prizes');
            if (prizes && s.prizes) {
                setVal(prizes, 'prize_pool', s.prizes.prize_pool);
                setVal(prizes, 'prize_currency', s.prizes.prize_currency);
                setVal(prizes, 'prize_deltacoin', s.prizes.prize_deltacoin);
            }
            // Rules
            const rules = document.getElementById('settings-rules');
            if (rules && s.rules) {
                setVal(rules, 'rules_text', s.rules.rules_text, s.rich_text_html?.rules_text);
                setVal(rules, 'terms_and_conditions', s.rules.terms_and_conditions);
                setVal(rules, 'require_terms_acceptance', s.rules.require_terms_acceptance);
                if (s.rules.rules_pdf) {
                    const rs = document.getElementById('rules-pdf-status');
                    if (rs) rs.textContent = s.rules.rules_pdf.split('/').pop();
                }
                if (s.rules.terms_pdf) {
                    const ts = document.getElementById('terms-pdf-status');
                    if (ts) ts.textContent = s.rules.terms_pdf.split('/').pop();
                }
            }
            // Features
            const feat = document.getElementById('settings-features');
            if (feat && s.features) {
                setVal(feat, 'require_check_in', s.features.require_check_in ?? s.features.enable_check_in);
                setVal(feat, 'require_coin_toss', s.features.require_coin_toss);
                setVal(feat, 'require_map_veto', s.features.require_map_veto);
                setVal(feat, 'require_match_evidence', s.features.require_match_evidence);
                setVal(feat, 'credential_policy', s.features.credential_policy || 'host');
                setVal(feat, 'check_in_per_round', s.features.check_in_per_round);
                setVal(feat, 'enable_dynamic_seeding', s.features.enable_dynamic_seeding);
                setVal(feat, 'enable_live_updates', s.features.enable_live_updates);
                setVal(feat, 'enable_certificates', s.features.enable_certificates);
                setVal(feat, 'enable_challenges', s.features.enable_challenges);
                setVal(feat, 'enable_fan_voting', s.features.enable_fan_voting);
                setVal(feat, 'check_in_minutes_before', s.features.check_in_minutes_before);
                setVal(feat, 'check_in_closes_minutes_before', s.features.check_in_closes_minutes_before);
                const overridesValue = s.features.lobby_round_overrides;
                const overridesJson = overridesValue && typeof overridesValue === 'object'
                    ? JSON.stringify(overridesValue, null, 2)
                    : String(overridesValue || '');
                setVal(feat, 'lobby_round_overrides', overridesJson);
                applyLobbyCapabilities(s.features.lobby_capabilities || null);
            }
            // Social & Contact
            const social = document.getElementById('settings-social');
            if (social && s.social) {
                setVal(social, 'contact_email', s.social.contact_email);
                setVal(social, 'contact_phone', s.social.contact_phone);
                setVal(social, 'social_discord', s.social.social_discord);
                setVal(social, 'discord_webhook_url', s.social.discord_webhook_url);
                setVal(social, 'social_twitter', s.social.social_twitter);
                setVal(social, 'social_instagram', s.social.social_instagram);
                setVal(social, 'social_youtube', s.social.social_youtube);
                setVal(social, 'social_website', s.social.social_website);
                setVal(social, 'social_facebook', s.social.social_facebook);
                setVal(social, 'social_tiktok', s.social.social_tiktok);
                setVal(social, 'support_info', s.social.support_info, s.rich_text_html?.support_info);
            }
            // Waitlist
            const wait = document.getElementById('settings-waitlist');
            if (wait && s.waitlist) {
                setVal(wait, 'auto_forfeit_no_shows', s.waitlist.auto_forfeit_no_shows);
                setVal(wait, 'waitlist_auto_promote', s.waitlist.waitlist_auto_promote);
                setVal(wait, 'enable_no_show_timer', s.waitlist.enable_no_show_timer);
                setVal(wait, 'no_show_timeout_minutes', s.waitlist.no_show_timeout_minutes);
                setVal(wait, 'max_waitlist_size', s.waitlist.max_waitlist_size);
                syncNoShowVisibility();
            }
            // SEO
            const seo = document.getElementById('settings-seo');
            if (seo && s.seo) {
                setVal(seo, 'meta_description', s.seo.meta_description);
                const kw = s.seo.meta_keywords;
                setVal(seo, 'meta_keywords', Array.isArray(kw) ? kw.join(', ') : kw || '');
            }
            // Sync conditional sections
            _syncConditionalVisibility();
            _captureAllSectionSnapshots();
            return true;
        } catch (e) {
            console.warn('[TOC.settings] loadSettings failed', e);
            return false;
        } finally {
            _suspendDirtyTracking = false;
        }
    }

    /* ==================================================================
     * SAVE ALL — gathers all Tournament-model fields and PUTs them
     * ================================================================== */
    async function saveAll () {
        const pending = _dirtySections().filter(id => _sectionState[id] !== 'saving');
        const core = pending.filter(id => SETTINGS_SECTION_IDS.includes(id));
        const saveBtn = document.getElementById('btn-settings-save-all');
        if (!pending.length || saveBtn.disabled) return;
        _clearFieldErrors();
        saveBtn.disabled = true;
        saveBtn.textContent = 'Saving...';
        try {
            let failure = null;
            for (const id of core) {
                const fields = gatherFields(id);
                const payload = _normalizeSettingsPayload(_changedSettingsFields(id, fields));
                if (!Object.keys(payload).length) { _finishSectionSave(id, fields); continue; }
                if (_settingsVersion) payload.settings_version = _settingsVersion;
                _setSectionState(id, 'saving');
                try {
                    const result = await API('settings/', { method: 'PUT', body: JSON.stringify(payload) });
                    _updateSettingsVersionFromResponse(result);
                    _finishSectionSave(id, fields);
                    _syncStatus(result?.status);
                    _syncSidebarBadges(payload);
                    if (id === 'settings-features') {
                        document.dispatchEvent(new CustomEvent('toc:checkin-config-updated', { detail: {
                            checkin_required: payload.require_check_in ?? payload.enable_check_in,
                            check_in_minutes_before: payload.check_in_minutes_before,
                            check_in_closes_minutes_before: payload.check_in_closes_minutes_before,
                        } }));
                    }
                } catch (e) {
                    _setSectionState(id, 'error');
                    failure = failure || e;
                    if (e.status === 409) break;
                }
            }
            const custom = {
                'settings-game-config': saveGameConfig,
                'settings-br-scoring': saveBRScoring,
                'settings-scoring': saveScoringConfig,
            };
            for (const id of pending) {
                if (custom[id] && !await custom[id]()) return;
            }
            // Report after every section has been tried, so field messages are not cleared by later saves.
            if (failure) throw failure;
            toast('Pending settings saved', 'success');
        } catch (e) {
            core.filter(id => _sectionState[id] === 'saving').forEach(id => _setSectionState(id, 'error'));
            _reportSettingsSaveError(await _extractErrorPayload(e), e);
        } finally {
            saveBtn.textContent = 'Save pending changes';
            _refreshGlobalDirtyFromSections();
        }
    }

    function _syncSidebarBadges (payload) {
        if (payload.participation_type) {
            const el = document.getElementById('sidebar-badge-participation');
            if (el) {
                const isSolo = payload.participation_type === 'solo';
                const icon = el.querySelector('i[data-lucide]');
                if (icon) {
                    icon.setAttribute('data-lucide', isSolo ? 'user' : 'users');
                    if (typeof lucide !== 'undefined') lucide.createIcons();
                }
                const text = el.childNodes[el.childNodes.length - 1];
                if (text && text.nodeType === Node.TEXT_NODE) {
                    text.textContent = ' ' + payload.participation_type.charAt(0).toUpperCase() + payload.participation_type.slice(1);
                }
            }
        }
        if (payload.format) {
            const el = document.getElementById('sidebar-badge-format');
            if (el) {
                const display = payload.format.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
                const text = el.childNodes[el.childNodes.length - 1];
                if (text && text.nodeType === Node.TEXT_NODE) {
                    text.textContent = ' ' + display;
                }
            }
        }
        if (payload.status) {
            const el = document.getElementById('sidebar-badge-status');
            if (el) {
                const display = payload.status.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
                const text = el.childNodes[el.childNodes.length - 1];
                if (text && text.nodeType === Node.TEXT_NODE) {
                    text.textContent = display;
                }
            }
        }
    }

    /* ==================================================================
     * CONDITIONAL SECTION VISIBILITY
     * ================================================================== */
    function syncModeVisibility () {
        const mode = document.getElementById('setting-mode')?.value || 'online';
        const venueSection = document.getElementById('settings-venue-section');
        if (venueSection) venueSection.classList.toggle('hidden', mode === 'online');
    }

    function syncCheckInVisibility () {
        const on = document.getElementById('toggle-check-in')?.checked || false;
        const win = document.getElementById('check-in-window');
        if (win) win.classList.toggle('hidden', !on);
    }

    function syncNoShowVisibility () {
        const on = document.getElementById('toggle-no-show-timer')?.checked || false;
        const det = document.getElementById('no-show-timer-details');
        if (det) det.classList.toggle('hidden', !on);
    }

    function syncFeeVisibility () {
        const on = document.getElementById('toggle-entry-fee')?.checked || false;
        const det = document.getElementById('fee-details');
        if (det) det.classList.toggle('hidden', !on);
    }

    function applyExternalCheckinConfig (cfg) {
        const feat = document.getElementById('settings-features');
        if (!feat || !cfg) return;

        const nextRequired = cfg.checkin_required;
        const nextWindow = cfg.check_in_minutes_before != null ? cfg.check_in_minutes_before : cfg.window_minutes;
        const nextCloses = cfg.check_in_closes_minutes_before;

        if (nextRequired !== undefined) setVal(feat, 'require_check_in', !!nextRequired);
        if (nextWindow !== undefined && nextWindow !== null) setVal(feat, 'check_in_minutes_before', Number(nextWindow));
        if (nextCloses !== undefined && nextCloses !== null) setVal(feat, 'check_in_closes_minutes_before', Number(nextCloses));

        syncCheckInVisibility();
        _captureSectionSnapshot('settings-features');
        _setSectionState('settings-features', 'clean');
        _refreshGlobalDirtyFromSections();
    }

    function _fallbackLobbyCapabilitiesFromGameContext () {
        const cat = String(CFG().gameCategory || 'OTHER').toUpperCase();
        const gt = String(CFG().gameType || 'TEAM_VS_TEAM').toUpperCase();

        let phaseMode = 'veto';
        if (cat === 'MOBA') {
            phaseMode = 'draft';
        } else if (cat === 'BR' || cat === 'SPORTS' || gt === 'BATTLE_ROYALE' || gt === 'FREE_FOR_ALL' || gt === '1V1') {
            phaseMode = 'direct';
        }

        return {
            phase_mode: phaseMode,
            supports_coin_toss: phaseMode === 'veto' || phaseMode === 'draft',
            supports_map_veto: phaseMode === 'veto',
            reference: 'Game category fallback',
        };
    }

    function _setLobbyToggleAvailability (inputEl, allowed, disabledReason) {
        if (!inputEl) return;
        const enabled = !!allowed;
        inputEl.disabled = !enabled;
        if (!enabled) inputEl.checked = false;

        inputEl.classList.toggle('opacity-50', !enabled);
        const label = inputEl.closest('label');
        if (label) {
            label.hidden = !enabled;
            label.classList.toggle('opacity-60', !enabled);
            if (!enabled && disabledReason) {
                label.setAttribute('title', disabledReason);
            } else {
                label.removeAttribute('title');
            }
        }
    }

    function applyLobbyCapabilities (capabilities) {
        const feat = document.getElementById('settings-features');
        if (!feat) return;

        const cap = (capabilities && typeof capabilities === 'object')
            ? capabilities
            : _fallbackLobbyCapabilitiesFromGameContext();

        const supportsCoinToss = !!cap.supports_coin_toss;
        const supportsMapVeto = !!cap.supports_map_veto;

        const coinInput = feat.querySelector('[data-field="require_coin_toss"]');
        const mapInput = feat.querySelector('[data-field="require_map_veto"]');

        _setLobbyToggleAvailability(
            coinInput,
            supportsCoinToss,
            'Coin toss is disabled for this game lobby flow.',
        );
        _setLobbyToggleAvailability(
            mapInput,
            supportsMapVeto,
            'Map veto is disabled for this game lobby flow.',
        );

        _lobbyCaps = cap;
        renderRoundRules();
    }

    /* ==================================================================
     * GAME-AWARE VISIBILITY
     * ================================================================== */
    function syncParticipationVisibility() {
        const field = document.querySelector('#settings-format [data-field="participation_type"]');
        if (!field) return;
        const solo = (field.value || CFG().participationType) === 'solo';
        document.querySelectorAll('[data-team-only]').forEach(group => {
            group.hidden = solo;
            group.querySelectorAll('[data-field]').forEach(control => { control.disabled = solo; });
        });
        if (!field.dataset.visibilityBound) {
            field.dataset.visibilityBound = '1';
            field.addEventListener('change', syncParticipationVisibility);
        }
    }

    function scoringPresetForGame() {
        const {gameCategory, gameType} = CFG();
        if (gameCategory === 'BR' || ['BATTLE_ROYALE', 'FREE_FOR_ALL'].includes(gameType)) return 'br';
        return {FPS: 'valorant', MOBA: 'moba', SPORTS: 'sports'}[gameCategory];
    }
    /** This game's own preset when there is one, else its category preset. */
    function presetKey() {
        const slug = CFG().gameSlug;
        return Object.prototype.hasOwnProperty.call(GAME_PRESETS, slug) ? slug : scoringPresetForGame();
    }

    function syncScoringChoices(type) {
        const key = scoringPresetForGame();
        const types = {
            sports: ['goals', 'win_loss', 'points'],
            valorant: ['rounds', 'win_loss', 'points', 'kills'],
            moba: ['win_loss', 'points'],
            br: ['placement', 'kills', 'points'],
        }[key];
        document.querySelectorAll('[data-scoring-preset]').forEach(button => {
            button.hidden = button.dataset.scoringPreset !== key;
        });
        const own = GAME_PRESETS[CFG().gameSlug];
        const button = own && document.querySelector(`[data-scoring-preset="${key}"]`);
        if (button) {
            button.dataset.clickArgs = JSON.stringify([CFG().gameSlug]);
            const [title, hint] = button.querySelectorAll('p');
            if (title) title.textContent = own.label;
            if (hint) hint.textContent = own.hint;
            button.title = own.hint;
        }
        const presets = document.getElementById('scoring-presets');
        if (presets) presets.parentElement.hidden = !key;
        for (const option of document.querySelectorAll('#scoring-type option')) {
            // Retain the stored choice so existing configurations stay editable.
            option.hidden = !!types && option.value !== type && !types.includes(option.value) && option.value !== 'custom';
        }
    }

    function markScoringDirty() {
        _setSectionState('settings-scoring', 'dirty');
        _refreshGlobalDirtyFromSections();
    }

    function applyGameAwareVisibility () {
        const cat = CFG().gameCategory || 'OTHER';
        const gt  = CFG().gameType || 'TEAM_VS_TEAM';

        const isBR = (cat === 'BR' || gt === 'BATTLE_ROYALE' || gt === 'FREE_FOR_ALL');
        // Sports/Fighting/CCG games typically don't have map pools
        const noMaps = ['SPORTS', 'FIGHTING', 'CCG'].includes(cat) || gt === '1V1';

        // BR Scoring: only for BR games
        const brSection = document.getElementById('settings-br-section');
        if (brSection) brSection.classList.toggle('hidden', !isBR);

        // Map Pool: hide for games without maps
        const mapSection = document.getElementById('settings-mappool-section');
        if (mapSection) mapSection.classList.toggle('hidden', noMaps);

        applyLobbyCapabilities(null);
    }

    /* ==================================================================
     * GAME CONFIG (GameMatchConfig model)
     * ================================================================== */
    async function loadGameConfig (request) {
        try {
            const gc = await (request || API('settings/game-config/'));
            if (!gc) return;
            const c = document.getElementById('settings-game-config');
            if (c) {
                setVal(c, 'default_match_format', gc.default_match_format);
                setVal(c, 'enable_veto', gc.enable_veto);
                setVal(c, 'veto_type', gc.veto_type);
            }
            vetoSequence = gc.veto_sequence || [];
            renderVetoSteps();
            syncVetoVisibility();
        } catch (e) { console.warn('[TOC.settings] loadGameConfig failed', e); }
    }

    function syncVetoVisibility () {
        const on = document.getElementById('toggle-veto')?.checked || false;
        const sel = document.getElementById('veto-type-select');
        const builder = document.getElementById('veto-builder-section');
        if (sel) sel.classList.toggle('hidden', !on);
        if (builder) builder.classList.toggle('hidden', !on);
    }

    async function saveGameConfig () {
        try {
            const c = document.getElementById('settings-game-config');
            const payload = {
                default_match_format: getVal(c, 'default_match_format'),
                enable_veto: getVal(c, 'enable_veto'),
                veto_type: getVal(c, 'veto_type'),
                veto_sequence: vetoSequence,
            };
            await API('settings/game-config/', { method: 'PUT', body: JSON.stringify(payload) });
            toast('Game config saved', 'success');
            _finishSectionSave('settings-game-config');
            _refreshGlobalDirtyFromSections();
            return true;
        } catch (e) { toast('Game config save failed', 'error'); }
    }

    /* ── Veto Builder ── */
    function addVetoStep (action) {
        vetoSequence.push({ action: action, team: 'higher_seed' });
        renderVetoSteps();
    }

    function removeVetoStep (idx) {
        vetoSequence.splice(idx, 1);
        renderVetoSteps();
    }

    function changeVetoTeam (idx, team) {
        if (vetoSequence[idx]) vetoSequence[idx].team = team;
    }

    function renderVetoSteps () {
        const list = document.getElementById('veto-steps-list');
        if (!list) return;
        if (!vetoSequence.length) {
            list.innerHTML = '<p class="text-xs text-dc-text italic">No steps defined. Add bans/picks above.</p>';
            return;
        }
        list.innerHTML = vetoSequence.map((s, i) => {
            var badge = s.action === 'ban' ? 'bg-dc-danger/20 text-dc-danger' : s.action === 'pick' ? 'bg-dc-success/20 text-dc-success' : 'bg-dc-warning/20 text-dc-warning';
            return '<div class="flex items-center gap-2 py-1.5 px-3 bg-dc-surface/50 rounded-lg border border-dc-border">'
                + '<span class="text-[10px] font-bold uppercase px-2 py-0.5 rounded ' + badge + '">' + esc(s.action) + '</span>'
                + '<select data-change="TOC.settings.changeVetoTeam" data-change-args="[' + i + ']" data-change-pass="value" class="flex-1 bg-dc-surface border border-dc-border rounded px-2 py-1 text-xs text-dc-textBright">'
                + '<option value="higher_seed"' + (s.team === 'higher_seed' ? ' selected' : '') + '>Higher Seed</option>'
                + '<option value="lower_seed"' + (s.team === 'lower_seed' ? ' selected' : '') + '>Lower Seed</option>'
                + '</select>'
                + '<button data-click="TOC.settings.removeVetoStep" data-click-args="[' + i + ']" class="p-1 text-dc-danger hover:bg-dc-danger/10 rounded" title="Remove">&times;</button>'
                + '</div>';
        }).join('');
    }

    /* ==================================================================
     * MAP POOL
     * ================================================================== */
    async function loadMapPool () {
        try {
            const maps = await API('settings/map-pool/');
            const list = document.getElementById('map-pool-list');
            if (!list) return;
            if (!maps || !maps.length) {
                list.innerHTML = '<div class="text-center py-4">'
                    + '<p class="text-xs text-dc-text italic">No maps configured for this game yet.</p>'
                    + '<p class="text-[10px] text-dc-text/60 mt-1">Ask an admin to seed the game\'s map pool via Django admin (apps/games).</p>'
                    + '</div>';
                return;
            }
            // RP-fix — Always show the helper banner. Map rows are merged
            // from apps/games (canonical) + per-tournament overrides. The
            // organizer toggles per-tournament; deletion of game-level
            // maps is NOT allowed from TOC.
            const banner = '<div class="mb-3 p-2.5 rounded-lg bg-dc-info/10 border border-dc-info/30 flex items-start gap-2">'
                + '<i data-lucide="info" class="w-3.5 h-3.5 text-dc-info mt-0.5 shrink-0"></i>'
                + '<div class="flex-1">'
                + '<p class="text-[11px] text-dc-info font-bold">Tournament Map Pool</p>'
                + '<p class="text-[10px] text-dc-text mt-0.5">These maps come from the game database. Changes here only affect this tournament. Use Enable/Disable to control which maps are available for veto; game-level edits happen in the games admin.</p>'
                + '</div></div>';

            // Source → label / badge mapping for clarity.
            function _sourceMeta(source) {
                switch (source) {
                    case 'tournament_enabled':
                        return { label: 'Tournament Enabled', cls: 'text-dc-success bg-dc-success/10 border-dc-success/30' };
                    case 'tournament_disabled':
                        return { label: 'Tournament Disabled', cls: 'text-amber-400 bg-amber-500/10 border-amber-500/30' };
                    case 'game_default':
                        return { label: 'Game Default', cls: 'text-dc-info bg-dc-info/10 border-dc-info/30' };
                    case 'custom':
                        return { label: 'Custom Override', cls: 'text-purple-300 bg-purple-500/10 border-purple-500/30' };
                    default:
                        return { label: source || '—', cls: 'text-dc-text bg-dc-surface border-dc-border' };
                }
            }

            list.innerHTML = banner + maps.map(m => {
                const idStr = String(m.id);
                const meta = _sourceMeta(m.source);
                const activeDot = m.is_active ? 'bg-dc-success' : 'bg-dc-text/30';
                const rowDimmed = !m.is_active ? 'opacity-70' : '';

                // Per safe-default rule: TOC never deletes maps. Only toggle
                // is exposed. Global map management lives in Django admin.
                // Toggle lazily materialises a tournament-level MapPoolEntry
                // for game-default rows on first click.
                const toggleBtn = '<button data-click="TOC.settings.toggleMap" '
                    + 'data-click-args="[&quot;' + esc(idStr) + '&quot;,' + (!m.is_active) + ']" '
                    + 'class="px-2.5 py-1 text-[10px] font-bold uppercase tracking-widest border rounded transition-colors '
                    + (m.is_active
                        ? 'border-amber-500/40 text-amber-300 hover:bg-amber-500/10'
                        : 'border-dc-success/40 text-dc-success hover:bg-dc-success/10')
                    + '">' + (m.is_active ? 'Disable' : 'Enable') + '</button>';

                return '<div class="flex items-center justify-between py-2 px-3 bg-dc-surface/50 rounded-lg border border-dc-border ' + rowDimmed + '">'
                    + '<div class="flex items-center gap-2 min-w-0 flex-1">'
                    + '<span class="w-2 h-2 rounded-full ' + activeDot + ' shrink-0"></span>'
                    + '<span class="text-sm text-white font-medium truncate">' + esc(m.map_name) + '</span>'
                    + (m.map_code ? '<span class="text-[10px] text-dc-text font-mono shrink-0">' + esc(m.map_code) + '</span>' : '')
                    + '<span class="text-[9px] uppercase tracking-widest font-bold border rounded px-1.5 py-0.5 ' + meta.cls + '">' + meta.label + '</span>'
                    + '</div>'
                    + '<div class="flex items-center gap-1 shrink-0 ml-2">' + toggleBtn + '</div>'
                    + '</div>';
            }).join('');
            if (typeof lucide !== 'undefined') try { lucide.createIcons(); } catch (_) {}
        } catch (e) { console.warn('[TOC.settings] loadMapPool failed', e); }
    }

    function openAddMap () {
        showOverlay('Add Map', '<div class="space-y-4">'
            + '<div><label class="block text-xs text-dc-text mb-1">Map Name</label>'
            + '<input id="new-map-name" type="text" class="w-full bg-dc-surface border border-dc-border rounded-lg px-3 py-2 text-sm text-dc-textBright focus:outline-none focus:border-theme/50"></div>'
            + '<div><label class="block text-xs text-dc-text mb-1">Map Code</label>'
            + '<input id="new-map-code" type="text" class="w-full bg-dc-surface border border-dc-border rounded-lg px-3 py-2 text-sm text-dc-textBright focus:outline-none focus:border-theme/50"></div>'
            + '<button data-click="TOC.settings.confirmAddMap" class="w-full py-2 rounded-lg bg-theme text-black text-sm font-bold hover:opacity-90">Add Map</button>'
            + '</div>');
    }

    async function confirmAddMap () {
        var name = document.getElementById('new-map-name')?.value?.trim();
        if (!name) return;
        await API('settings/map-pool/', { method: 'POST', body: JSON.stringify({ map_name: name, map_code: document.getElementById('new-map-code')?.value?.trim() || '' }) });
        closeOverlay(); loadMapPool(); toast('Map added', 'success');
    }

    async function toggleMap (id, active) {
        // Routed via the dedicated ``/settings/map-pool/toggle/`` endpoint
        // so synthetic ``game:<pk>`` ids never hit a path-converter that
        // could reject them with 400. JSON body keeps the contract clean.
        try {
            await API('settings/map-pool/toggle/', {
                method: 'POST',
                body: JSON.stringify({ map_id: String(id), is_active: !!active }),
            });
            toast(active ? 'Map enabled for this tournament' : 'Map disabled for this tournament', 'success');
        } catch (e) {
            toast((e && e.payload && e.payload.error) || e?.message || 'Failed to toggle map', 'error');
        }
        loadMapPool();
    }

    // RP-fix — TOC never deletes maps. Kept for backward compat on the
    // namespace but UI never renders the trigger. If it does get called
    // (e.g., from a stale data-click attribute on a cached page), it
    // shows a clear message and bails.
    async function deleteMap (_id) {
        toast('Maps cannot be deleted from TOC. Manage maps in the games admin.', 'info');
    }

    /* ==================================================================
     * SERVER REGIONS
     * ================================================================== */
    async function loadRegions () {
        try {
            const regions = await API('settings/regions/');
            const list = document.getElementById('region-list');
            if (!list) return;
            if (!regions || !regions.length) {
                list.innerHTML = '<p class="text-xs text-dc-text italic text-center py-4">No regions configured.</p>';
                return;
            }
            list.innerHTML = regions.map(r =>
                '<div class="flex items-center justify-between py-2 px-3 bg-dc-surface/50 rounded-lg border border-dc-border">'
                + '<div><span class="text-sm text-white font-medium">' + esc(r.name) + '</span>'
                + ' <span class="text-[10px] text-dc-text font-mono">' + esc(r.code) + '</span></div>'
                + '<button data-click="TOC.settings.deleteRegion" data-click-args="[&quot;' + r.id + '&quot;]" class="px-2 py-1 text-[10px] border border-dc-danger/30 text-dc-danger rounded hover:bg-dc-danger/10 transition-colors">Delete</button>'
                + '</div>'
            ).join('');
        } catch (e) { console.warn('[TOC.settings] loadRegions failed', e); }
    }

    function openAddRegion () {
        showOverlay('Add Region', '<div class="space-y-4">'
            + '<div><label class="block text-xs text-dc-text mb-1">Region Name</label>'
            + '<input id="new-region-name" type="text" class="w-full bg-dc-surface border border-dc-border rounded-lg px-3 py-2 text-sm text-dc-textBright focus:outline-none focus:border-theme/50"></div>'
            + '<div><label class="block text-xs text-dc-text mb-1">Region Code</label>'
            + '<input id="new-region-code" type="text" class="w-full bg-dc-surface border border-dc-border rounded-lg px-3 py-2 text-sm text-dc-textBright focus:outline-none focus:border-theme/50"></div>'
            + '<button data-click="TOC.settings.confirmAddRegion" class="w-full py-2 rounded-lg bg-theme text-black text-sm font-bold hover:opacity-90">Add Region</button>'
            + '</div>');
    }

    async function confirmAddRegion () {
        var name = document.getElementById('new-region-name')?.value?.trim();
        var code = document.getElementById('new-region-code')?.value?.trim();
        if (!name || !code) return;
        await API('settings/regions/', { method: 'POST', body: JSON.stringify({ name: name, code: code }) });
        closeOverlay(); loadRegions(); toast('Region added', 'success');
    }

    async function deleteRegion (id) {
        if (!confirm('Delete this region?')) return;
        await API('settings/regions/' + id + '/', { method: 'DELETE' });
        loadRegions(); toast('Region deleted', 'success');
    }

    /* ==================================================================
     * RULEBOOK VERSIONS
     * ================================================================== */
    async function loadRulebook () {
        try {
            const versions = await API('settings/rulebook/');
            rulebookVersions = versions || [];
            const list = document.getElementById('rulebook-list');
            if (!list) return;
            if (!rulebookVersions.length) {
                list.innerHTML = '<p class="text-xs text-dc-text italic text-center py-4">No rulebook versions yet.</p>';
                return;
            }
            list.innerHTML = rulebookVersions.map(v =>
                '<div class="flex items-center justify-between py-2 px-3 bg-dc-surface/50 rounded-lg border border-dc-border">'
                + '<div class="flex items-center gap-2">'
                + '<span class="text-sm text-white font-bold">v' + esc(v.version) + '</span>'
                + (v.is_active ? '<span class="text-xs text-dc-success">' + (v.matches_public ? 'Published' : 'Changes pending') + '</span>' : '')
                + (v.changelog ? '<span class="text-xs text-dc-text truncate max-w-[200px]">' + esc(v.changelog) + '</span>' : '')
                + '</div>'
                + '<div class="flex items-center gap-1">'
                + '<button data-click="TOC.settings.editRulebook" data-click-args="[&quot;' + v.id + '&quot;]" class="px-2 py-1 text-[10px] border border-dc-border rounded hover:bg-dc-surface transition-colors text-dc-text">Edit</button>'
                + (!v.matches_public || !v.is_active ? '<button data-click="TOC.settings.publishRulebook" data-click-args="[&quot;' + v.id + '&quot;]" class="px-2 py-1 text-[10px] border border-dc-success/30 text-dc-success rounded hover:bg-dc-success/10 transition-colors">Publish</button>' : '')
                + '</div></div>'
            ).join('');
        } catch (e) { console.warn('[TOC.settings] loadRulebook failed', e); }
    }

    let versionEditor = null;

    function openRulebookDrawer(version) {
        versionEditor?.destroy();
        const isNew = !version;
        const action = isNew ? 'confirmCreateRulebook' : 'confirmEditRulebook';
        const args = isNew ? '' : ' data-click-args="[&quot;' + esc(version.id) + '&quot;]"';
        TOC.drawer.open(isNew ? 'New rulebook version' : 'Edit rulebook version ' + version.version,
            '<div class="space-y-4">'
            + (isNew ? '<label class="block">Version name<input id="rulebook-version-name" class="toc-input w-full" maxlength="30" placeholder="For example, 2.0"></label>' : '')
            + '<label for="rulebook-version-content" class="block">Rulebook</label>'
            + '<textarea id="rulebook-version-content" data-richtext="Versioned rulebook" class="toc-input w-full" placeholder="Write the rules for this version."></textarea>'
            + '<label class="block">Change summary<input id="rulebook-version-summary" class="toc-input w-full" value="' + esc(version?.changelog || '') + '"></label>'
            + '<p class="text-sm text-dc-text">Publish this version when you want it to replace the public rulebook.</p>'
            + '<p id="rulebook-version-feedback" role="status" class="text-sm text-dc-danger"></p>'
            + '</div>',
            '<button type="button" data-save-rulebook-version data-click="TOC.settings.' + action + '"' + args
            + ' class="toc-workspace-button toc-workspace-primary">' + (isNew ? 'Create version' : 'Save changes') + '</button>');
        const input = document.getElementById('rulebook-version-content');
        input.value = version?.content || '';
        versionEditor = _mountRichTextEditor(input);
        if (version && typeof version.content_html === 'string') {
            versionEditor?.setData(version.content, version.content_html);
        }
    }

    function openCreateRulebook() {
        openRulebookDrawer(null);
    }

    function editRulebook(versionId) {
        const version = rulebookVersions.find(row => String(row.id) === String(versionId));
        if (version) openRulebookDrawer(version);
    }

    async function saveRulebookVersion(versionId) {
        const name = document.getElementById('rulebook-version-name');
        const feedback = document.getElementById('rulebook-version-feedback');
        if (!versionId && !name?.value.trim()) {
            feedback.textContent = 'Enter a version name.';
            name?.focus();
            return;
        }
        const save = document.querySelector('[data-save-rulebook-version]');
        if (save.disabled) return;
        const revision = TOC.drawer.revision;
        save.disabled = true;
        feedback.textContent = 'Saving...';
        const payload = {
            content: document.getElementById('rulebook-version-content')?.value || '',
            changelog: document.getElementById('rulebook-version-summary')?.value.trim() || '',
        };
        if (!versionId) payload.version = name.value.trim();
        try {
            await API('settings/rulebook/' + (versionId ? versionId + '/' : ''), {
                method: versionId ? 'PUT' : 'POST',
                body: JSON.stringify(payload),
            });
            if (TOC.drawer.revision === revision) {
                versionEditor?.destroy();
                versionEditor = null;
                TOC.drawer.close();
            }
            await loadRulebook();
            toast('Rulebook version saved', 'success');
        } catch (error) {
            feedback.textContent = error.message || 'Unable to save this version.';
        } finally {
            save.disabled = false;
        }
    }

    function confirmCreateRulebook() {
        return saveRulebookVersion(null);
    }

    function confirmEditRulebook(versionId) {
        return saveRulebookVersion(versionId);
    }

    function publishRulebook (versionId) {
        TOC.dangerConfirm({
            title: 'Publish Rulebook Version',
            message: 'This version will replace the rules shown on the public event page and player hub.',
            confirmText: 'Publish Version',
            variant: 'warning',
            onConfirm: async function () {
                await API('settings/rulebook/' + versionId + '/publish/', { method: 'POST' });
                loadRulebook(); toast('Rulebook published', 'success');
            },
        });
    }

    /* ==================================================================
     * BR SCORING
     * ================================================================== */
    async function loadBRScoring () {
        try {
            const br = await API('settings/br-scoring/');
            if (!br) return;
            const c = document.getElementById('settings-br-scoring');
            if (!c) return;
            setVal(c, 'kill_points', br.kill_points);
            var pp = br.placement_points;
            setVal(c, 'placement_points', typeof pp === 'object' ? JSON.stringify(pp, null, 2) : pp || '');
        } catch (e) { /* no BR scoring configured — ok */ }
    }

    async function saveBRScoring () {
        try {
            var c = document.getElementById('settings-br-scoring');
            var ppRaw = getVal(c, 'placement_points');
            var pp = {};
            try { pp = JSON.parse(ppRaw); } catch (e) { toast('Invalid JSON in placement points', 'error'); return; }
            await API('settings/br-scoring/', { method: 'PUT', body: JSON.stringify({
                kill_points: getVal(c, 'kill_points'),
                placement_points: pp,
            }) });
            toast('BR Scoring saved', 'success');
            _finishSectionSave('settings-br-scoring');
            _refreshGlobalDirtyFromSections();
            return true;
        } catch (e) { toast('BR Scoring save failed', 'error'); }
    }

    /* ==================================================================
     * PAYMENT METHODS (TournamentPaymentMethod CRUD)
     * ================================================================== */
    async function loadPaymentMethods () {
        try {
            const methods = await API('settings/payment-methods/');
            paymentMethods = methods || [];
            var list = document.getElementById('payment-methods-list');
            if (!list) return;
            if (!paymentMethods.length) {
                list.innerHTML = '<p class="text-xs text-dc-text italic text-center py-4">No payment methods configured.</p>';
                return;
            }

            function methodLabel (method) {
                var labels = {
                    bkash: 'bKash',
                    nagad: 'Nagad',
                    rocket: 'Rocket',
                    bank_transfer: 'Bank Transfer',
                    deltacoin: 'Coins',
                };
                return labels[method] || (method ? method.charAt(0).toUpperCase() + method.slice(1) : 'Method');
            }

            function summarizeAccount (m) {
                var raw = m.account_number || m.bank_account_number || m.bank_name || '';
                if (!raw) return '';
                var text = String(raw);
                if (/^\d{8,}$/.test(text)) {
                    return '••••' + text.slice(-4);
                }
                return text;
            }

            list.innerHTML = paymentMethods.map(function (m) {
                var label = methodLabel(m.method);
                var acct = summarizeAccount(m);
                return '<div class="flex items-center justify-between py-2 px-3 bg-dc-surface/50 rounded-lg border border-dc-border gap-2">'
                    + '<div class="flex items-center gap-2">'
                    + '<span class="w-2 h-2 rounded-full ' + (m.is_enabled ? 'bg-dc-success' : 'bg-dc-text/30') + '"></span>'
                    + '<span class="text-[11px] px-2 py-0.5 rounded-full border border-dc-border text-dc-textBright bg-dc-bg/70">' + esc(label) + '</span>'
                    + (acct ? '<span class="text-xs text-dc-text">' + esc(acct) + '</span>' : '')
                    + '<span class="text-[10px] ' + (m.is_enabled ? 'text-dc-success' : 'text-dc-text') + '">' + (m.is_enabled ? 'Enabled' : 'Disabled') + '</span>'
                    + '</div>'
                    + '<div class="flex items-center gap-1">'
                    + '<button data-click="TOC.settings.editPaymentMethod" data-click-args="[' + m.id + ']" class="px-2 py-1 text-[10px] border border-dc-border rounded hover:bg-dc-surface transition-colors text-dc-text">Edit</button>'
                    + '<button data-click="TOC.settings.deletePaymentMethod" data-click-args="[' + m.id + ']" class="px-2 py-1 text-[10px] border border-dc-danger/30 text-dc-danger rounded hover:bg-dc-danger/10 transition-colors">Delete</button>'
                    + '</div></div>';
            }).join('');
        } catch (e) { console.warn('[TOC.settings] loadPaymentMethods failed', e); }
    }

    function openAddPaymentMethod () {
        showOverlay('Add Payment Method', '<div class="space-y-4">'
            + '<div><label class="block text-xs text-dc-text mb-1">Provider</label>'
            + '<select id="pm-method" class="w-full bg-dc-surface border border-dc-border rounded-lg px-3 py-2 text-sm text-dc-textBright focus:outline-none focus:border-theme/50" data-change="TOC.settings.syncPaymentMethodFields">'
            + '<option value="bkash">bKash</option><option value="nagad">Nagad</option><option value="rocket">Rocket</option>'
            + '<option value="bank_transfer">Bank Transfer</option><option value="deltacoin">Coins</option></select></div>'
            + '<div id="pm-fields"></div>'
            + '<div class="flex items-center gap-2">'
            + '<button id="pm-submit-add" data-click="TOC.settings.confirmAddPaymentMethod" class="flex-1 py-2 rounded-lg bg-theme text-black text-sm font-bold hover:opacity-90">Add Method</button>'
            + '<button data-click="TOC.settings.dismissPaymentOverlay" class="px-4 py-2 rounded-lg border border-dc-border text-dc-text text-sm hover:bg-dc-surface transition-colors">Cancel</button>'
            + '</div>'
            + '</div>');
        syncPaymentMethodFields();
    }

    function dismissPaymentOverlay () {
        closeOverlay();
    }

    function syncPaymentMethodFields (seed) {
        var method = document.getElementById('pm-method')?.value || 'bkash';
        var container = document.getElementById('pm-fields');
        if (!container) return;
        var s = seed || {};
        var hint = {
            bkash: 'Enter the organizer’s receiving account.',
            nagad: 'Keep account name identical to your KYC/legal display name.',
            rocket: 'Agent wallets are recommended for high-volume tournaments.',
            bank_transfer: 'Include SWIFT and routing details for international/local transfers.',
            deltacoin: 'Add short payout notes if you require memo/reference format.',
        };
        var html = '';
        html += '<div class="mb-2 text-[11px] text-dc-text bg-dc-bg/60 border border-dc-border rounded-lg px-3 py-2">'
            + '<span class="text-dc-textBright font-semibold">Tip:</span> ' + esc(hint[method] || 'Complete all required fields to avoid failed payments.')
            + '</div>';
        if (method === 'bkash' || method === 'nagad' || method === 'rocket') {
            var prefix = method;
            html += '<div class="space-y-3">'
                + '<div><label class="block text-xs text-dc-text mb-1">Account Number</label>'
                + '<input id="pm-account-number" type="text" value="' + esc(s[prefix + '_account_number'] || '') + '" class="w-full bg-dc-surface border border-dc-border rounded-lg px-3 py-2 text-sm text-dc-textBright focus:outline-none focus:border-theme/50" placeholder="01XXXXXXXXX" autocomplete="off"></div>'
                + '<div><label class="block text-xs text-dc-text mb-1">Account Name</label>'
                + '<input id="pm-account-name" type="text" value="' + esc(s[prefix + '_account_name'] || '') + '" class="w-full bg-dc-surface border border-dc-border rounded-lg px-3 py-2 text-sm text-dc-textBright focus:outline-none focus:border-theme/50" autocomplete="name"></div>'
                + '<div><label class="block text-xs text-dc-text mb-1">Account Type</label>'
                + '<select id="pm-account-type" class="w-full bg-dc-surface border border-dc-border rounded-lg px-3 py-2 text-sm text-dc-textBright focus:outline-none focus:border-theme/50">'
                + '<option value="personal">Personal</option><option value="merchant">Merchant</option><option value="agent">Agent</option></select></div>'
                + '<div><label class="block text-xs text-dc-text mb-1">Instructions</label>'
                + '<textarea id="pm-instructions" rows="2" class="w-full bg-dc-surface border border-dc-border rounded-lg px-3 py-2 text-sm text-dc-textBright focus:outline-none focus:border-theme/50">' + esc(s[prefix + '_instructions'] || '') + '</textarea></div>'
                + '<label class="flex items-center gap-2 text-sm text-dc-text cursor-pointer"><input id="pm-ref-required" type="checkbox" ' + ((s[prefix + '_reference_required'] ?? true) ? 'checked' : '') + ' class="rounded border-dc-border bg-dc-surface text-theme"> Reference Required</label>'
                + '</div>';
        } else if (method === 'bank_transfer') {
            html += '<div class="space-y-3">'
                + '<div><label class="block text-xs text-dc-text mb-1">Bank Name</label><input id="pm-bank-name" value="' + esc(s.bank_name || '') + '" type="text" class="w-full bg-dc-surface border border-dc-border rounded-lg px-3 py-2 text-sm text-dc-textBright focus:outline-none focus:border-theme/50"></div>'
                + '<div><label class="block text-xs text-dc-text mb-1">Branch</label><input id="pm-bank-branch" value="' + esc(s.bank_branch || '') + '" type="text" class="w-full bg-dc-surface border border-dc-border rounded-lg px-3 py-2 text-sm text-dc-textBright focus:outline-none focus:border-theme/50"></div>'
                + '<div><label class="block text-xs text-dc-text mb-1">Account Number</label><input id="pm-bank-acct" value="' + esc(s.bank_account_number || '') + '" type="text" class="w-full bg-dc-surface border border-dc-border rounded-lg px-3 py-2 text-sm text-dc-textBright focus:outline-none focus:border-theme/50"></div>'
                + '<div><label class="block text-xs text-dc-text mb-1">Account Name</label><input id="pm-bank-acct-name" value="' + esc(s.bank_account_name || '') + '" type="text" class="w-full bg-dc-surface border border-dc-border rounded-lg px-3 py-2 text-sm text-dc-textBright focus:outline-none focus:border-theme/50"></div>'
                + '<div><label class="block text-xs text-dc-text mb-1">Routing Number</label><input id="pm-bank-routing" value="' + esc(s.bank_routing_number || '') + '" type="text" class="w-full bg-dc-surface border border-dc-border rounded-lg px-3 py-2 text-sm text-dc-textBright focus:outline-none focus:border-theme/50"></div>'
                + '<div><label class="block text-xs text-dc-text mb-1">SWIFT Code</label><input id="pm-bank-swift" value="' + esc(s.bank_swift_code || '') + '" type="text" class="w-full bg-dc-surface border border-dc-border rounded-lg px-3 py-2 text-sm text-dc-textBright focus:outline-none focus:border-theme/50"></div>'
                + '<div><label class="block text-xs text-dc-text mb-1">Instructions</label><textarea id="pm-bank-instructions" rows="2" class="w-full bg-dc-surface border border-dc-border rounded-lg px-3 py-2 text-sm text-dc-textBright focus:outline-none focus:border-theme/50">' + esc(s.bank_instructions || '') + '</textarea></div>'
                + '<label class="flex items-center gap-2 text-sm text-dc-text cursor-pointer"><input id="pm-bank-ref-required" type="checkbox" ' + ((s.bank_reference_required ?? true) ? 'checked' : '') + ' class="rounded border-dc-border bg-dc-surface text-theme"> Reference Required</label>'
                + '</div>';
        } else {
            html += '<div><label class="block text-xs text-dc-text mb-1">Instructions</label>'
                + '<textarea id="pm-dc-instructions" rows="2" class="w-full bg-dc-surface border border-dc-border rounded-lg px-3 py-2 text-sm text-dc-textBright focus:outline-none focus:border-theme/50">' + esc(s.deltacoin_instructions || '') + '</textarea></div>';
        }
        container.innerHTML = html;
        if (method === 'bkash' || method === 'nagad' || method === 'rocket') {
            var typeEl = document.getElementById('pm-account-type');
            if (typeEl) typeEl.value = s[method + '_account_type'] || 'personal';
        }
    }

    function buildPaymentMethodPayload (method) {
        var payload = {};
        if (method === 'bkash' || method === 'nagad' || method === 'rocket') {
            payload[method + '_account_number'] = document.getElementById('pm-account-number')?.value || '';
            payload[method + '_account_name'] = document.getElementById('pm-account-name')?.value || '';
            payload[method + '_account_type'] = document.getElementById('pm-account-type')?.value || 'personal';
            payload[method + '_instructions'] = document.getElementById('pm-instructions')?.value || '';
            payload[method + '_reference_required'] = document.getElementById('pm-ref-required')?.checked ?? true;
        } else if (method === 'bank_transfer') {
            payload.bank_name = document.getElementById('pm-bank-name')?.value || '';
            payload.bank_branch = document.getElementById('pm-bank-branch')?.value || '';
            payload.bank_account_number = document.getElementById('pm-bank-acct')?.value || '';
            payload.bank_account_name = document.getElementById('pm-bank-acct-name')?.value || '';
            payload.bank_routing_number = document.getElementById('pm-bank-routing')?.value || '';
            payload.bank_swift_code = document.getElementById('pm-bank-swift')?.value || '';
            payload.bank_instructions = document.getElementById('pm-bank-instructions')?.value || '';
            payload.bank_reference_required = document.getElementById('pm-bank-ref-required')?.checked ?? true;
        } else {
            payload.deltacoin_instructions = document.getElementById('pm-dc-instructions')?.value || '';
        }
        return payload;
    }

    function validatePaymentMethodPayload (method, payload) {
        function markInvalid (id, message) {
            var el = document.getElementById(id);
            if (!el) {
                toast(message, 'error');
                return false;
            }
            el.classList.add('border-dc-danger');
            el.focus();
            toast(message, 'error');
            return false;
        }

        ['pm-account-number', 'pm-account-name', 'pm-bank-name', 'pm-bank-acct', 'pm-bank-acct-name'].forEach(function (id) {
            var el = document.getElementById(id);
            if (el) el.classList.remove('border-dc-danger');
        });

        if (method === 'bkash' || method === 'nagad' || method === 'rocket') {
            if (!String(payload[method + '_account_number'] || '').trim()) {
                return markInvalid('pm-account-number', 'Account number is required');
            }
            if (!String(payload[method + '_account_name'] || '').trim()) {
                return markInvalid('pm-account-name', 'Account name is required');
            }
        }

        if (method === 'bank_transfer') {
            if (!String(payload.bank_name || '').trim()) {
                return markInvalid('pm-bank-name', 'Bank name is required');
            }
            if (!String(payload.bank_account_number || '').trim()) {
                return markInvalid('pm-bank-acct', 'Bank account number is required');
            }
            if (!String(payload.bank_account_name || '').trim()) {
                return markInvalid('pm-bank-acct-name', 'Bank account name is required');
            }
        }

        return true;
    }

    async function confirmAddPaymentMethod () {
        var method = document.getElementById('pm-method')?.value;
        if (!method) return;
        var payload = { method: method };
        Object.assign(payload, buildPaymentMethodPayload(method));
        if (!validatePaymentMethodPayload(method, payload)) return;

        var btn = document.getElementById('pm-submit-add');
        var previousText = btn ? btn.textContent : '';
        if (btn) {
            btn.disabled = true;
            btn.textContent = 'Adding...';
            btn.classList.add('opacity-70');
        }
        try {
            await API('settings/payment-methods/', { method: 'POST', body: JSON.stringify(payload) });
            closeOverlay(); loadPaymentMethods(); toast('Payment method added', 'success');
        } catch (e) {
            toast('Failed to add payment method', 'error');
        } finally {
            if (btn) {
                btn.disabled = false;
                btn.textContent = previousText || 'Add Method';
                btn.classList.remove('opacity-70');
            }
        }
    }

    function editPaymentMethod (id) {
        var m = paymentMethods.find(function (x) { return Number(x.id) === Number(id); });
        if (!m) { toast('Payment method not found', 'error'); return; }

        var method = m.method || 'deltacoin';
        var labels = { bkash: 'bKash', nagad: 'Nagad', rocket: 'Rocket', bank_transfer: 'Bank Transfer', deltacoin: 'Coins' };
        var label = labels[method] || (method.charAt(0).toUpperCase() + method.slice(1));
        showOverlay('Edit Payment Method: ' + label, '<div class="space-y-4">'
            + '<div><label class="block text-xs text-dc-text mb-1">Provider</label>'
            + '<input type="text" readonly value="' + esc(label) + '" class="w-full bg-dc-bg border border-dc-border rounded-lg px-3 py-2 text-sm text-dc-text"></div>'
            + '<select id="pm-method" class="hidden"><option value="' + esc(method) + '" selected>' + esc(method) + '</option></select>'
            + '<div id="pm-fields"></div>'
            + '<div class="flex items-center justify-between gap-3">'
            + '<label class="flex items-center gap-2 text-sm text-dc-text cursor-pointer"><input id="pm-is-enabled" type="checkbox" ' + (m.is_enabled ? 'checked' : '') + ' class="rounded border-dc-border bg-dc-surface text-theme"> Enabled</label>'
            + '<div class="flex items-center gap-2">'
            + '<button data-click="TOC.settings.dismissPaymentOverlay" class="px-4 py-2 rounded-lg border border-dc-border text-dc-text text-sm hover:bg-dc-surface transition-colors">Cancel</button>'
            + '<button id="pm-submit-edit" data-click="TOC.settings.confirmEditPaymentMethod" data-click-args="[' + Number(id) + ']" class="px-4 py-2 rounded-lg bg-theme text-black text-sm font-bold hover:opacity-90">Save Changes</button>'
            + '</div>'
            + '</div>'
            + '</div>');
        syncPaymentMethodFields(m);
    }

    async function confirmEditPaymentMethod (id) {
        var method = document.getElementById('pm-method')?.value;
        if (!method) return;
        var payload = {
            is_enabled: document.getElementById('pm-is-enabled')?.checked ?? true,
        };
        Object.assign(payload, buildPaymentMethodPayload(method));
        if (!validatePaymentMethodPayload(method, payload)) return;

        var btn = document.getElementById('pm-submit-edit');
        var previousText = btn ? btn.textContent : '';
        if (btn) {
            btn.disabled = true;
            btn.textContent = 'Saving...';
            btn.classList.add('opacity-70');
        }
        try {
            await API('settings/payment-methods/' + id + '/', { method: 'PUT', body: JSON.stringify(payload) });
            closeOverlay();
            loadPaymentMethods();
            toast('Payment method updated', 'success');
        } catch (e) {
            toast('Update failed', 'error');
        } finally {
            if (btn) {
                btn.disabled = false;
                btn.textContent = previousText || 'Save Changes';
                btn.classList.remove('opacity-70');
            }
        }
    }

    async function deletePaymentMethod (id) {
        if (!confirm('Delete this payment method?')) return;
        try {
            await API('settings/payment-methods/' + id + '/', { method: 'DELETE' });
            loadPaymentMethods(); toast('Payment method deleted', 'success');
        } catch (e) { toast('Delete failed', 'error'); }
    }

    /* ==================================================================
     * FILE UPLOAD (banner, thumbnail, rules_pdf, terms_pdf)
     * ================================================================== */
    const MEDIA = {
        banner_image: { kind: 'banner', clear: 'clear_banner_image', label: 'Banner' },
        thumbnail_image: { kind: 'thumbnail', clear: 'clear_thumbnail_image', label: 'Thumbnail' },
    };
    const _savedMedia = {};
    const _failedUploads = {};

    function _paintMedia (fieldName, url, message, state) {
        const kind = MEDIA[fieldName]?.kind;
        if (!kind) return;
        const img = document.getElementById(kind + '-preview');
        if (img) {
            if (url) img.src = url; else img.removeAttribute('src');
            img.hidden = !url;
            img.parentElement.classList.toggle('is-empty', !url);
        }
        const status = document.getElementById(kind + '-status');
        if (status) { status.textContent = message; status.dataset.state = state; }
        document.getElementById('clear-' + kind + '-btn')?.classList.toggle('hidden', !_savedMedia[fieldName]);
        const retry = document.getElementById('retry-' + kind + '-btn');
        if (retry) retry.hidden = state !== 'failed';
    }

    function _showSavedMedia (fieldName, url) {
        _savedMedia[fieldName] = url || '';
        _paintMedia(fieldName, _savedMedia[fieldName], url ? 'Saved' : 'No image yet', 'saved');
    }

    async function _sendFile (fieldName, file) {
        const formData = new FormData();
        formData.append('field', fieldName);
        formData.append('file', file);
        const resp = await fetch(CFG().apiBase + '/settings/upload/', {
            method: 'POST',
            headers: { 'X-CSRFToken': CFG().csrfToken },
            body: formData,
        });
        const body = await resp.json().catch(() => null);
        if (!resp.ok) throw new Error(typeof body?.error === 'string' ? body.error : 'Upload failed (' + resp.status + ')');
        return body;
    }

    async function uploadFile (fieldName, inputEl) {
        const file = inputEl.files && inputEl.files[0];
        if (!file) return;
        inputEl.value = ''; // choosing the same file again must fire change
        await _upload(fieldName, file);
    }

    async function _upload (fieldName, file) {
        const media = MEDIA[fieldName];
        const local = media ? URL.createObjectURL(file) : '';
        const docStatus = media ? null : document.getElementById(fieldName === 'rules_pdf' ? 'rules-pdf-status' : 'terms-pdf-status');
        if (media) _paintMedia(fieldName, local, 'Uploading ' + file.name + '…', 'busy');
        try {
            const result = await _sendFile(fieldName, file);
            delete _failedUploads[fieldName];
            if (media) _showSavedMedia(fieldName, result.url);
            else if (docStatus) docStatus.textContent = file.name;
            toast((media?.label || fieldName.replace(/_/g, ' ')) + ' uploaded and saved', 'success');
        } catch (e) {
            if (media) {
                _failedUploads[fieldName] = file;
                const kept = _savedMedia[fieldName];
                _paintMedia(fieldName, kept, e.message + (kept ? ' The previous image is still in place.' : ''), 'failed');
            }
            toast('Upload failed: ' + e.message, 'error');
        } finally {
            if (local) URL.revokeObjectURL(local);
        }
    }

    function retryUpload (fieldName) {
        if (_failedUploads[fieldName]) _upload(fieldName, _failedUploads[fieldName]);
    }

    async function clearImage (fieldName) {
        const media = MEDIA[fieldName];
        if (!media || !confirm('Remove the saved ' + media.label.toLowerCase() + ' image? This cannot be undone.')) return;
        try {
            const payload = { [media.clear]: true };
            if (_settingsVersion) payload.settings_version = _settingsVersion;
            const result = await API('settings/', { method: 'PUT', body: JSON.stringify(payload) });
            _updateSettingsVersionFromResponse(result);
            _showSavedMedia(fieldName, '');
            toast(media.label + ' removed', 'success');
        } catch (e) { toast('Could not remove image', 'error'); }
    }

    /* ==================================================================
     * ROUND RULES: visual editor over the lobby_round_overrides JSON
     * ================================================================== */
    let _lobbyCaps = {};
    const ROUND_FLAGS = [
        ['require_check_in', 'Check-in', () => true],
        ['require_coin_toss', 'Coin toss', () => !!_lobbyCaps.supports_coin_toss],
        ['require_map_veto', 'Map veto', () => !!_lobbyCaps.supports_map_veto],
    ];

    function _readRoundRules () {
        try {
            const value = JSON.parse(document.getElementById('lobby-round-overrides-input')?.value || '{}');
            return value && typeof value === 'object' && !Array.isArray(value) ? value : {};
        } catch (_err) { return {}; }
    }

    function _writeRoundRules (rules) {
        const input = document.getElementById('lobby-round-overrides-input');
        if (!input) return;
        input.value = JSON.stringify(rules, null, 2);
        input.dispatchEvent(new Event('input', { bubbles: true }));
        renderRoundRules();
    }

    function renderRoundRules () {
        const list = document.getElementById('round-rules-list');
        if (!list) return;
        const rules = _readRoundRules();
        const flags = ROUND_FLAGS.filter(([, , supported]) => supported());
        const keys = Object.keys(rules).sort((a, b) => (a === '*' ? -1 : b === '*' ? 1 : Number(a) - Number(b)));
        document.getElementById('round-rules-empty').hidden = keys.length > 0;
        list.replaceChildren(...keys.map(function (key) {
            const row = document.createElement('div');
            row.className = 'toc-round-rule';
            const all = key === '*';
            row.innerHTML = '<label><span>Applies to</span><select data-round-scope aria-label="Rounds">'
                + '<option value="*">All rounds</option><option value="one">Round</option></select></label>'
                + '<label data-round-number-wrap><span>Round number</span><input data-round-number type="number" min="1" step="1" inputmode="numeric"></label>'
                + flags.map(([flag, label]) => '<label><span>' + label + '</span><select data-round-flag="' + flag + '">'
                    + '<option value="">Inherit default</option><option value="true">Required</option><option value="false">Disabled</option></select></label>').join('')
                + '<button type="button" data-round-remove>Remove</button>';
            const scope = row.querySelector('[data-round-scope]');
            const number = row.querySelector('[data-round-number]');
            scope.value = all ? '*' : 'one';
            number.value = all ? '' : key;
            row.querySelector('[data-round-number-wrap]').hidden = all;

            const rename = function (next) {
                const current = _readRoundRules();
                if (next === key) return;
                if (current[next]) {
                    toast((next === '*' ? 'All rounds' : 'Round ' + next) + ' already has a rule.', 'warning');
                    renderRoundRules();
                    return;
                }
                current[next] = current[key];
                delete current[key];
                _writeRoundRules(current);
            };
            scope.addEventListener('change', function () {
                let next = '*';
                if (scope.value === 'one') { let n = 1; while (rules[String(n)]) n += 1; next = String(n); }
                rename(next);
            });
            number.addEventListener('change', function () {
                const n = Number(number.value);
                if (!Number.isInteger(n) || n < 1) {
                    toast('Round number must be a whole number from 1.', 'warning');
                    renderRoundRules();
                    return;
                }
                rename(String(n));
            });
            row.querySelectorAll('[data-round-flag]').forEach(function (select) {
                const flag = select.dataset.roundFlag;
                select.value = rules[key] && flag in rules[key] ? String(!!rules[key][flag]) : '';
                select.addEventListener('change', function () {
                    const current = _readRoundRules();
                    if (select.value === '') delete current[key][flag];
                    else current[key][flag] = select.value === 'true';
                    _writeRoundRules(current);
                });
            });
            row.querySelector('[data-round-remove]').addEventListener('click', function () {
                const current = _readRoundRules();
                delete current[key];
                _writeRoundRules(current);
            });
            return row;
        }));
    }

    function addRoundRule () {
        const rules = _readRoundRules();
        let key = '*';
        if (rules['*']) { let n = 1; while (rules[String(n)]) n += 1; key = String(n); }
        // Start from the opposite of the event default, so a new rule changes something.
        const defaultOn = !!document.querySelector('#settings-features [data-field="require_check_in"]')?.checked;
        rules[key] = { require_check_in: !defaultOn };
        _writeRoundRules(rules);
    }

    /* ==================================================================
     * S27: SCORING SYSTEM CONFIGURATION
     * ================================================================== */

    const SCORING_PRESETS = {
        valorant: {
            scoring_type: 'rounds',
            win_points: 3, draw_points: 1, loss_points: 0, forfeit_points: -1,
            rounds_to_win: 13, overtime_rounds: 6, ot_halves: 2,
            tiebreakers: ['head_to_head', 'round_difference', 'rounds_won', 'buchholz'],
        },
        moba: {
            scoring_type: 'win_loss',
            win_points: 3, draw_points: 0, loss_points: 0, forfeit_points: -1,
            tiebreakers: ['head_to_head', 'game_wins', 'time_rating'],
        },
        br: {
            scoring_type: 'kills',
            win_points: 0, draw_points: 0, loss_points: 0, forfeit_points: -3,
            tiebreakers: ['total_points', 'total_kills', 'highest_placement', 'avg_placement'],
        },
        sports: {
            scoring_type: 'goals',
            win_points: 3, draw_points: 1, loss_points: 0, forfeit_points: -1,
            match_duration: 90, extra_time: 'extra_time_30', aggregate: false,
            tiebreakers: ['head_to_head', 'goal_difference', 'goals_scored', 'away_goals'],
        },
    };

    // Per-game competitive defaults (current pro/community rules). Category presets above stay the fallback.
    const GAME_PRESETS = {
        valorant: { ...SCORING_PRESETS.valorant, label: 'Valorant', hint: 'First to 13 rounds, overtime win by 2',
            rounds_to_win: 13, overtime_rounds: 2, ot_halves: 0 },
        cs2: { ...SCORING_PRESETS.valorant, label: 'Counter-Strike 2', hint: 'MR12: first to 13, overtime MR3 (6 rounds)',
            rounds_to_win: 13, overtime_rounds: 6, ot_halves: 0 },
        r6siege: { ...SCORING_PRESETS.valorant, label: 'Rainbow Six Siege', hint: 'First to 7 rounds, overtime up to 3 rounds',
            rounds_to_win: 7, overtime_rounds: 3, ot_halves: 1 },
        ow2: { ...SCORING_PRESETS.moba, label: 'Overwatch 2', hint: 'Map wins decide the series, no draws',
            tiebreakers: ['head_to_head', 'game_wins', 'buchholz'] },
        codm: { ...SCORING_PRESETS.moba, label: 'Call of Duty: Mobile', hint: 'Series of modes (Hardpoint, S&D, Control); map wins count',
            tiebreakers: ['head_to_head', 'game_wins', 'buchholz'] },
        dota2: { ...SCORING_PRESETS.moba, label: 'Dota 2', hint: 'Series wins, no draws' },
        lol: { ...SCORING_PRESETS.moba, label: 'League of Legends', hint: 'Series wins, no draws' },
        mlbb: { ...SCORING_PRESETS.moba, label: 'Mobile Legends', hint: 'Series wins, no draws' },
        pubgm: { ...SCORING_PRESETS.br, label: 'PUBG Mobile', hint: 'Placement points plus 1 per kill' },
        freefire: { ...SCORING_PRESETS.br, label: 'Free Fire', hint: 'Placement points plus 1 per kill' },
        apex: { ...SCORING_PRESETS.br, label: 'Apex Legends', hint: 'Placement points plus 1 per kill' },
        efootball: { ...SCORING_PRESETS.sports, label: 'eFootball', hint: 'Goals, 3-1-0 points, knockouts go to penalties',
            extra_time: 'penalties' },
        'ea-fc': { ...SCORING_PRESETS.sports, label: 'EA SPORTS FC', hint: 'Goals, 3-1-0 points, extra time then penalties' },
        rocketleague: { ...SCORING_PRESETS.sports, label: 'Rocket League', hint: '5-minute games, golden-goal overtime, no draws',
            draw_points: 0, match_duration: 5, extra_time: 'golden_goal',
            tiebreakers: ['head_to_head', 'game_wins', 'goal_difference', 'goals_scored'] },
    };
    Object.assign(SCORING_PRESETS, GAME_PRESETS);

    const ALL_TIEBREAKERS = [
        { key: 'head_to_head', label: 'Head-to-Head Record' },
        { key: 'round_difference', label: 'Round Difference' },
        { key: 'rounds_won', label: 'Rounds Won' },
        { key: 'game_wins', label: 'Game Wins (series)' },
        { key: 'goal_difference', label: 'Goal Difference' },
        { key: 'goals_scored', label: 'Goals Scored' },
        { key: 'away_goals', label: 'Away Goals' },
        { key: 'total_points', label: 'Total Points' },
        { key: 'total_kills', label: 'Total Kills' },
        { key: 'highest_placement', label: 'Highest Placement' },
        { key: 'avg_placement', label: 'Average Placement' },
        { key: 'time_rating', label: 'Time Rating' },
        { key: 'buchholz', label: 'Buchholz Score' },
        { key: 'sonneborn_berger', label: 'Sonneborn-Berger' },
        { key: 'coin_flip', label: 'Coin Flip (emergency)' },
    ];

    let _currentTiebreakers = ['head_to_head', 'round_difference', 'rounds_won'];

    /* ── S27: Scoring Config helpers (direct DOM, not data-field) ── */
    function _scoringEl(id) { return document.getElementById(id); }
    function _setScoringVal(id, val) { var el = _scoringEl(id); if (el) el.value = val ?? ''; }
    function _getScoringVal(id) { var el = _scoringEl(id); return el ? el.value : ''; }

    async function loadScoringConfig(request) {
        try {
            const data = await (request || API('settings/game-config/'));
            const rules = data.scoring_rules || {};
            const preset = SCORING_PRESETS[presetKey()];
            const type = rules.scoring_type || preset?.scoring_type || 'win_loss';
            _setScoringVal('scoring-type', type);
            _setScoringVal('scoring-win-pts', rules.win_points ?? 3);
            _setScoringVal('scoring-draw-pts', rules.draw_points ?? 1);
            _setScoringVal('scoring-loss-pts', rules.loss_points ?? 0);
            _setScoringVal('scoring-forfeit-pts', rules.forfeit_points ?? -1);
            _setScoringVal('scoring-rounds-to-win', rules.rounds_to_win ?? 13);
            _setScoringVal('scoring-overtime-rounds', rules.overtime_rounds ?? 6);
            _setScoringVal('scoring-ot-halves', rules.ot_halves ?? 2);
            _setScoringVal('scoring-match-duration', rules.match_duration ?? 90);
            _setScoringVal('scoring-extra-time', rules.extra_time || 'none');

            var aggEl = document.getElementById('scoring-aggregate');
            if (aggEl) aggEl.checked = !!rules.aggregate;

            _currentTiebreakers = rules.tiebreakers || [...(preset?.tiebreakers || ['head_to_head'])];
            onScoringTypeChange(type);
        } catch (e) {
            console.warn('[toc:settings] scoring config load failed', e);
        }
    }

    async function saveScoringConfig() {
        var rules = {
            scoring_type: _getScoringVal('scoring-type'),
            win_points: parseInt(_getScoringVal('scoring-win-pts')) || 0,
            draw_points: parseInt(_getScoringVal('scoring-draw-pts')) || 0,
            loss_points: parseInt(_getScoringVal('scoring-loss-pts')) || 0,
            forfeit_points: parseInt(_getScoringVal('scoring-forfeit-pts')) || 0,
            rounds_to_win: parseInt(_getScoringVal('scoring-rounds-to-win')) || 13,
            overtime_rounds: parseInt(_getScoringVal('scoring-overtime-rounds')) || 0,
            ot_halves: parseInt(_getScoringVal('scoring-ot-halves')) || 0,
            match_duration: parseInt(_getScoringVal('scoring-match-duration')) || 90,
            extra_time: _getScoringVal('scoring-extra-time') || 'none',
            aggregate: document.getElementById('scoring-aggregate')?.checked || false,
            tiebreakers: _currentTiebreakers,
        };
        try {
            await API('settings/game-config/', {
                method: 'POST',
                body: JSON.stringify({ scoring_rules: rules }),
            });
            toast('Scoring configuration saved', 'success');
            _finishSectionSave('settings-scoring');
            _refreshGlobalDirtyFromSections();
            return true;
        } catch (e) {
            toast('Save failed: ' + e.message, 'error');
        }
    }

    function onScoringTypeChange(type) {
        syncScoringChoices(type);
        renderTiebreakers();
        var pointTable = document.getElementById('scoring-point-table');
        var roundsConfig = document.getElementById('scoring-rounds-config');
        var goalsConfig = document.getElementById('scoring-goals-config');

        if (pointTable) pointTable.classList.toggle('hidden', type === 'kills' || type === 'placement');
        if (roundsConfig) roundsConfig.classList.toggle('hidden', type !== 'rounds');
        if (goalsConfig) goalsConfig.classList.toggle('hidden', type !== 'goals');
    }

    function applyScoringPreset(presetName) {
        var preset = SCORING_PRESETS[presetName];
        if (!preset || presetName !== presetKey()) return;

        setVal('scoring-type', preset.scoring_type);
        if (preset.win_points != null) setVal('scoring-win-pts', preset.win_points);
        if (preset.draw_points != null) setVal('scoring-draw-pts', preset.draw_points);
        if (preset.loss_points != null) setVal('scoring-loss-pts', preset.loss_points);
        if (preset.forfeit_points != null) setVal('scoring-forfeit-pts', preset.forfeit_points);
        if (preset.rounds_to_win != null) setVal('scoring-rounds-to-win', preset.rounds_to_win);
        if (preset.overtime_rounds != null) setVal('scoring-overtime-rounds', preset.overtime_rounds);
        if (preset.ot_halves != null) setVal('scoring-ot-halves', preset.ot_halves);
        if (preset.match_duration != null) setVal('scoring-match-duration', preset.match_duration);
        if (preset.extra_time != null) setVal('scoring-extra-time', preset.extra_time);

        var aggEl = document.getElementById('scoring-aggregate');
        if (aggEl) aggEl.checked = !!preset.aggregate;

        if (preset.tiebreakers) {
            _currentTiebreakers = [...preset.tiebreakers];
            renderTiebreakers();
        }

        onScoringTypeChange(preset.scoring_type);
        markScoringDirty();
        toast((preset.label || 'Preset') + ' rules filled in. Save to keep them.', 'info');
    }

    function renderTiebreakers() {
        var container = document.getElementById('tiebreaker-list');
        if (!container) return;

        container.innerHTML = _currentTiebreakers.map(function (key, idx) {
            var tb = ALL_TIEBREAKERS.find(function (t) { return t.key === key; });
            var label = tb ? tb.label : key;
            return '<div class="flex items-center gap-2 p-2 bg-dc-surface border border-dc-border rounded-lg group">' +
                '<span class="text-[10px] font-mono text-dc-text w-5 text-center">' + (idx + 1) + '</span>' +
                '<span class="text-xs text-dc-textBright flex-1">' + esc(label) + '</span>' +
                '<button data-click="TOC.settings.moveTiebreaker" data-click-args="[' + idx + ',-1]" class="text-dc-text hover:text-white transition-colors p-0.5' + (idx === 0 ? ' opacity-20 pointer-events-none' : '') + '"><i data-lucide="chevron-up" class="w-3 h-3"></i></button>' +
                '<button data-click="TOC.settings.moveTiebreaker" data-click-args="[' + idx + ',1]" class="text-dc-text hover:text-white transition-colors p-0.5' + (idx === _currentTiebreakers.length - 1 ? ' opacity-20 pointer-events-none' : '') + '"><i data-lucide="chevron-down" class="w-3 h-3"></i></button>' +
                '<button data-click="TOC.settings.removeTiebreaker" data-click-args="[' + idx + ']" class="text-dc-text hover:text-dc-danger transition-colors p-0.5 opacity-0 group-hover:opacity-100"><i data-lucide="x" class="w-3 h-3"></i></button>' +
                '</div>';
        }).join('');

        // Add button for unused tiebreakers
        const preset = SCORING_PRESETS[presetKey()];
        const general = ['head_to_head', 'total_points', 'buchholz', 'sonneborn_berger', 'coin_flip'];
        const unused = ALL_TIEBREAKERS.filter(t => !_currentTiebreakers.includes(t.key) &&
            (!preset || preset.tiebreakers.includes(t.key) || general.includes(t.key)));
        if (unused.length > 0) {
            container.innerHTML += '<div class="mt-2"><select data-change="TOC.settings.addTiebreaker" data-change-pass="value" class="bg-dc-surface border border-dc-border rounded-lg px-3 py-1.5 text-[10px] text-dc-textBright focus:border-theme/50 outline-none">' +
                '<option value="">+ Add tiebreaker…</option>' +
                unused.map(function (t) { return '<option value="' + t.key + '">' + esc(t.label) + '</option>'; }).join('') +
                '</select></div>';
        }

        if (typeof lucide !== 'undefined') try { lucide.createIcons(); } catch (e) { /* ok */ }
    }

    function addTiebreaker(key) {
        if (!key || _currentTiebreakers.indexOf(key) !== -1) return;
        _currentTiebreakers.push(key);
        renderTiebreakers();
        markScoringDirty();
    }

    function removeTiebreaker(idx) {
        _currentTiebreakers.splice(idx, 1);
        renderTiebreakers();
        markScoringDirty();
    }

    function moveTiebreaker(idx, dir) {
        var newIdx = idx + dir;
        if (newIdx < 0 || newIdx >= _currentTiebreakers.length) return;
        var temp = _currentTiebreakers[idx];
        _currentTiebreakers[idx] = _currentTiebreakers[newIdx];
        _currentTiebreakers[newIdx] = temp;
        renderTiebreakers();
        markScoringDirty();
    }

    /* ==================================================================
     * CLONE TOURNAMENT
     * ================================================================== */
    function cloneTournament() {
        const currentName = document.querySelector('[data-field="name"]')?.value || 'Tournament';
        const defaultName = currentName + ' (Copy)';
        const FIELD = 'w-full bg-dc-bg border border-dc-border/60 rounded-lg px-3 py-2 text-white text-sm focus:border-theme focus:outline-none';
        const FIELD_SM = FIELD;
        const body = `<div class="space-y-5 p-5">
          <div class="flex items-start gap-3 p-3 rounded-lg bg-theme/5 border border-theme/15">
            <i data-lucide="copy" class="w-5 h-5 text-theme flex-shrink-0 mt-0.5"></i>
            <div>
              <p class="text-xs text-dc-textBright font-bold">Clone for Recurring Series</p>
              <p class="text-[11px] text-dc-text mt-0.5">Copies all settings, format, rules, game config, regions, payment methods, scoring, and automation config. Participants, matches, and results are NOT copied.</p>
            </div>
          </div>
          <div>
            <label class="block text-[10px] text-dc-text uppercase tracking-widest mb-1">New Tournament Name *</label>
            <input id="clone-tournament-name" type="text" value="${defaultName.replace(/"/g, '&amp;quot;')}" class="${FIELD}">
          </div>
          <div class="pt-2 border-t border-dc-border/30">
            <p class="text-[10px] text-dc-text/60 italic mb-3">Clone will be created as <span class="text-theme font-bold">Draft</span> — publish when ready.</p>
          </div>
          <div class="pt-2 border-t border-dc-border/30">
            <p class="text-[10px] text-dc-text/60 uppercase tracking-widest mb-2">What gets copied</p>
            <div class="grid grid-cols-2 gap-x-4 gap-y-1 text-[11px] text-dc-text">
              <span>✓ Format &amp; structure</span><span>✓ Game config &amp; scoring</span>
              <span>✓ Map pool &amp; regions</span><span>✓ Rules &amp; terms</span>
              <span>✓ Fee &amp; payment config</span><span>✓ Prize distribution</span>
              <span>✓ Notification config</span><span>✓ Automation rules</span>
            </div>
            <div class="grid grid-cols-2 gap-x-4 gap-y-1 text-[11px] text-dc-text/40 mt-2">
              <span>✗ Participants</span><span>✗ Matches &amp; results</span>
              <span>✗ Brackets &amp; groups</span><span>✗ Disputes &amp; logs</span>
            </div>
          </div>
        </div>`;
        const footer = `<div class="flex gap-3 p-4 pt-0">
          <button id="btn-confirm-clone" data-click="TOC.settings._confirmClone" class="flex-1 bg-theme hover:opacity-90 text-white text-sm font-bold py-2 rounded-lg transition">Clone Tournament</button>
          <button data-click="TOC.drawer.close" class="text-dc-text text-sm py-2 px-4 hover:text-white transition">Cancel</button>
        </div>`;
        TOC.drawer.open('Clone Tournament', body, footer);
        setTimeout(() => {
            const inp = document.getElementById('clone-tournament-name');
            if (inp) { inp.focus(); inp.select(); }
        }, 50);
    }

    async function _confirmClone() {
        const defaultName = (document.querySelector('[data-field="name"]')?.value || 'Tournament') + ' (Copy)';
        const newName = document.getElementById('clone-tournament-name')?.value.trim() || defaultName;
        TOC.drawer.close();

        const btn = document.getElementById('btn-clone-tournament');
        if (btn) { btn.disabled = true; btn.textContent = 'Cloning…'; }

        try {
            const result = await API('settings/clone/', { method: 'POST', body: JSON.stringify({ name: newName }) });
            toast('Tournament cloned! Redirecting…', 'success');
            setTimeout(() => {
                window.location.href = `/toc/${result.slug}/`;
            }, 1200);
        } catch (e) {
            toast((e && e.message) ? e.message : 'Could not clone the tournament right now. Please try again.', 'error');
            if (btn) { btn.disabled = false; btn.textContent = 'Clone Tournament'; }
        }
    }

    /* ==================================================================
     * INIT
     * ================================================================== */
    async function init (options) {
        _initCategoryNavigation();
        _associateSettingsLabels();
        const opts = options || {};
        const force = opts.force === true;
        const silent = opts.silent === true;

        // Background refresh and tab re-entry must never replace an unsaved draft.
        if (_settingsDirty) return;

        if (!force && hasFreshSettingsCache()) {
            _initRichTextEditors();
            setSettingsSyncStatus('ok');
            return;
        }

        if (_settingsInflight && !force) {
            return _settingsInflight;
        }

        if (!silent) {
            setSettingsSyncStatus('loading', _settingsLastInitAt > 0 ? 'Refreshing settings...' : 'Loading settings...');
        }

        _settingsInflight = (async function () {
            try {
                _initRichTextEditors();
                if (!await loadSettings()) {
                    throw new Error('Unable to load tournament settings data.');
                }

                // Render per-section controls as soon as core settings are present.
                _ensureSectionStateBadges();
                _ensureSectionActionButtons();

                applyGameAwareVisibility();
                const gameConfigRequest = API('settings/game-config/');
                const optionalTasks = [];
                if (!document.getElementById('settings-mappool-section')?.classList.contains('hidden')) {
                    optionalTasks.push(loadMapPool());
                }
                if (!document.getElementById('settings-br-section')?.classList.contains('hidden')) {
                    optionalTasks.push(loadBRScoring());
                }
                const results = await Promise.allSettled([
                    loadGameConfig(gameConfigRequest),
                    loadScoringConfig(gameConfigRequest),
                    loadRegions(),
                    loadRulebook(),
                    loadPaymentMethods(),
                    ...optionalTasks,
                ]);

                const failed = results.filter(function (r) { return r && r.status === 'rejected'; });
                if (failed.length > 0) {
                    throw new Error(failed[0] && failed[0].reason && failed[0].reason.message
                        ? String(failed[0].reason.message)
                        : 'One or more settings sections failed to refresh');
                }

                applyGameAwareVisibility();
                _bindDirtyTracking();
                _markSettingsDirty(false);
                _settingsLastInitAt = Date.now();
                _settingsLoadedOnce = true;
                setSettingsErrorBanner('');
                setSettingsSyncStatus('ok');
                _markAllSections('clean');
            } catch (e) {
                const detail = e && e.message ? String(e.message) : 'Request failed';
                _settingsLastInitAt = 0;
                _settingsLoadedOnce = false;
                setSettingsSyncStatus('error', detail);
                setSettingsErrorBanner(detail);
            } finally {
                _settingsInflight = null;
            }
        })();

        return _settingsInflight;
    }

    document.addEventListener('toc:checkin-config-updated', function (e) {
        applyExternalCheckinConfig(e && e.detail ? e.detail : null);
    });

    // Public API
    window.TOC = window.TOC || {};
    window.TOC.settings = {
        init,
        saveAll,
        saveSection,
        saveGameConfig,
        syncModeVisibility,
        syncCheckInVisibility,
        syncNoShowVisibility,
        syncFeeVisibility,
        applyExternalCheckinConfig,
        syncVetoVisibility,
        addVetoStep,
        removeVetoStep,
        changeVetoTeam,
        loadMapPool,
        openAddMap,
        confirmAddMap,
        toggleMap,
        deleteMap,
        openAddRegion,
        confirmAddRegion,
        deleteRegion,
        openCreateRulebook,
        confirmCreateRulebook,
        publishRulebook,
        editRulebook,
        confirmEditRulebook,
        saveBRScoring,
        openAddPaymentMethod,
        syncPaymentMethodFields,
        confirmAddPaymentMethod,
        editPaymentMethod,
        confirmEditPaymentMethod,
        dismissPaymentOverlay,
        deletePaymentMethod,
        uploadFile,
        retryUpload,
        addRoundRule,
        clearImage,
        // S27: Scoring system
        saveScoringConfig,
        onScoringTypeChange,
        applyScoringPreset,
        addTiebreaker,
        removeTiebreaker,
        moveTiebreaker,
        // S28: Tournament cloning
        cloneTournament, _confirmClone,
    };

    // ── Discord Webhook Test Button ──
    document.addEventListener('click', function (e) {
        const btn = e.target.closest('#btn-test-discord-webhook');
        if (!btn) return;

        const input = document.querySelector('[data-field="discord_webhook_url"]');
        const webhookUrl = input ? input.value.trim() : '';
        if (!webhookUrl) {
            window.tocToast?.('Enter a Discord webhook URL first', 'warning');
            return;
        }
        if (!webhookUrl.startsWith('https://discord.com/api/webhooks/')) {
            window.tocToast?.('Invalid Discord webhook URL format', 'warning');
            return;
        }

        btn.disabled = true;
        btn.innerHTML = '<svg class="w-3.5 h-3.5 animate-spin" fill="none" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4" class="opacity-25"></circle><path fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" class="opacity-75"></path></svg> Testing...';

        const slug = window.TOC_CONFIG?.slug || '';
        fetch(`/api/toc/${slug}/settings/discord-webhook-test/`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': document.querySelector('[name=csrfmiddlewaretoken]')?.value || '',
            },
            body: JSON.stringify({ webhook_url: webhookUrl }),
        })
        .then(r => r.json())
        .then(data => {
            if (data.success) {
                window.tocToast?.('✅ Discord webhook test sent! Check your Discord channel.', 'success');
            } else {
                window.tocToast?.(data.error || 'Webhook test failed', 'error');
            }
        })
        .catch(() => window.tocToast?.('Network error testing webhook', 'error'))
        .finally(() => {
            btn.disabled = false;
            btn.innerHTML = '<svg class="w-3.5 h-3.5" viewBox="0 0 24 24" fill="currentColor"><path d="M20.317 4.3698a19.7913 19.7913 0 00-4.8851-1.5152.0741.0741 0 00-.0785.0371c-.211.3753-.4447.8648-.6083 1.2495-1.8447-.2762-3.68-.2762-5.4868 0-.1636-.3933-.4058-.8742-.6177-1.2495a.077.077 0 00-.0785-.037 19.7363 19.7363 0 00-4.8852 1.515.0699.0699 0 00-.0321.0277C.5334 9.0458-.319 13.5799.0992 18.0578a.0824.0824 0 00.0312.0561c2.0528 1.5076 4.0413 2.4228 5.9929 3.0294a.0777.0777 0 00.0842-.0276c.4616-.6304.8731-1.2952 1.226-1.9942a.076.076 0 00-.0416-.1057c-.6528-.2476-1.2743-.5495-1.8722-.8923a.077.077 0 01-.0076-.1277c.1258-.0943.2517-.1923.3718-.2914a.0743.0743 0 01.0776-.0105c3.9278 1.7933 8.18 1.7933 12.0614 0a.0739.0739 0 01.0785.0095c.1202.099.246.1981.3728.2924a.077.077 0 01-.0066.1276 12.2986 12.2986 0 01-1.873.8914.0766.0766 0 00-.0407.1067c.3604.698.7719 1.3628 1.225 1.9932a.076.076 0 00.0842.0286c1.961-.6067 3.9495-1.5219 6.0023-3.0294a.077.077 0 00.0313-.0552c.5004-5.177-.8382-9.6739-3.5485-13.6604a.061.061 0 00-.0312-.0286z"/></svg> Test';
        });
    });

    function _onSettingsVisibilityChange() {
        if (!document.hidden && isSettingsTabActive() && !hasFreshSettingsCache()) {
            init({ silent: true });
        }
    }

    function _onBeforeUnload(e) {
        if (!_settingsDirty) return;
        e.preventDefault();
        e.returnValue = 'You have unsaved settings changes. Are you sure you want to leave?';
        return e.returnValue;
    }

    // Auto-init when navigating to Settings tab
    document.addEventListener('toc:tab-changed', function (e) {
        if (e.detail?.tab === 'settings') {
            _initRichTextEditors();
            init();
        }
    });

    document.addEventListener('visibilitychange', _onSettingsVisibilityChange);
    window.addEventListener('beforeunload', _onBeforeUnload);

    if (isSettingsTabActive()) {
        init({ silent: true });
        _initRichTextEditors();
    } else {
        _bindDirtyTracking();
        _markSettingsDirty(false);
    }
})();
