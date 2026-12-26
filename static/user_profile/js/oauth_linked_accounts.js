/*
 * Phase 9 Player Hub controller.
 * Drives connected roster, add-game cards, schema modal, and OTP disconnect flow.
 */

(function () {
    'use strict';

    const ROOT_ID = 'tab-passports';

    const DIRECT_CONNECT_ROUTES = {
        // valorant: RSO approval pending — manual entry only until production approval granted
        cs2:      '/profile/api/oauth/steam/login/?response_mode=json&callback_mode=redirect',
        dota2:    '/profile/api/oauth/steam/login/?response_mode=json&callback_mode=redirect',
        rocketleague: '/profile/api/oauth/epic/login/?response_mode=json&callback_mode=redirect'
    };

    const SLUG_ALIASES = {
        valorant: 'valorant',
        cs2: 'cs2',
        'counter-strike-2': 'cs2',
        counterstrike2: 'cs2',
        dota2: 'dota2',
        'dota-2': 'dota2',
        rocketleague: 'rocketleague',
        'rocket-league': 'rocketleague',
        efootball: 'efootball',
        'efootball-1773578027': 'efootball',
        pubgmobile: 'pubgm',
        'pubg-mobile': 'pubgm',
        pubgm: 'pubgm',
        'ea-fc': 'ea-fc',
        easportsfc26: 'ea-fc',
        fc26: 'ea-fc',
        eafc: 'ea-fc',
        codm: 'codm',
        mlbb: 'mlbb',
        freefire: 'freefire',
        r6siege: 'r6siege',
        'r6-siege': 'r6siege'
    };

    const FIELD_LABEL_OVERRIDES = {
        ign: 'In-Game Name',
        in_game_name: 'In-Game Name',
        game_id: 'Game ID',
        identity_key: 'Game ID',
        ea_id: 'EA ID',
        codm_uid: 'COD Mobile UID',
        user_id: 'User ID',
        player_id: 'Player ID',
        server_id: 'Server ID',
        konami_id: 'Konami ID'
    };

    const state = {
        initialized: false,
        initPromise: null,
        eventsBound: false,
        oauthReturnHandled: false,
        games: [],
        passports: [],
        selectedGame: null,
        modalMode: 'create',
        editingPassportId: null,
        otpPassport: null,
        resendSeconds: 0,
        resendTimerId: null
    };

    function rootEl() {
        return document.getElementById(ROOT_ID);
    }

    function byId(id) {
        return document.getElementById(id);
    }

    function normalize(value) {
        return String(value || '')
            .trim()
            .toLowerCase()
            .replace(/_/g, '-')
            .replace(/\s+/g, '')
            .replace(/[^a-z0-9-]/g, '');
    }

    function canonicalSlug(value) {
        const slug = normalize(value);
        return SLUG_ALIASES[slug] || slug;
    }

    function escapeHtml(value) {
        return String(value || '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function getCsrfToken() {
        const input = document.querySelector('[name=csrfmiddlewaretoken]');
        if (input && input.value) {
            return input.value;
        }

        const cookie = document.cookie
            .split(';')
            .map(function (part) {
                return part.trim();
            })
            .find(function (part) {
                return part.indexOf('csrftoken=') === 0;
            });

        return cookie ? decodeURIComponent(cookie.split('=')[1]) : '';
    }

    async function apiFetch(url, options) {
        const requestOptions = options || {};
        const method = (requestOptions.method || 'GET').toUpperCase();
        const headers = Object.assign({ Accept: 'application/json' }, requestOptions.headers || {});

        if (!headers['Content-Type'] && method !== 'GET') {
            headers['Content-Type'] = 'application/json';
        }

        const csrf = getCsrfToken();
        if (csrf && method !== 'GET') {
            headers['X-CSRFToken'] = csrf;
        }

        const response = await fetch(url, Object.assign({}, requestOptions, { headers: headers }));

        let payload = null;
        try {
            payload = await response.json();
        } catch (error) {
            payload = null;
        }

        if (!response.ok || (payload && payload.success === false)) {
            const err = new Error(
                (payload && (payload.message || payload.error || payload.error_code)) ||
                'Request failed.'
            );
            err.status = response.status;
            err.code = (payload && (payload.error_code || payload.error)) || 'REQUEST_FAILED';
            err.fieldErrors = (payload && (payload.field_errors || payload.fieldErrors)) || {};
            err.payload = payload;
            throw err;
        }

        return payload || {};
    }

    function showToast(message, type) {
        if (typeof window.showToast === 'function') {
            window.showToast({ type: type || 'info', message: message });
            return;
        }

        if (window.Toast && typeof window.Toast[type || 'info'] === 'function') {
            window.Toast[type || 'info'](message);
            return;
        }

        if (type === 'error') {
            console.error('[PlayerHub]', message);
            return;
        }

        console.log('[PlayerHub]', message);
    }

    function getProviderLabel(slug) {
        const canonical = canonicalSlug(slug);
        if (canonical === 'cs2' || canonical === 'dota2') return 'Steam';
        if (canonical === 'valorant') return 'Riot';
        if (canonical === 'rocketleague') return 'Epic';
        return 'Provider';
    }

    function ensureOAuthHandoffOverlay() {
        let overlay = byId('gp-oauth-handoff');
        if (overlay) return overlay;

        overlay = document.createElement('div');
        overlay.id = 'gp-oauth-handoff';
        overlay.className = 'gp-oauth-handoff hidden';
        overlay.innerHTML =
            '<div class="gp-oauth-handoff-card">' +
                '<div class="gp-oauth-handoff-ring"><i class="fa-solid fa-shield-halved"></i></div>' +
                '<h4 id="gp-oauth-handoff-title">Preparing secure sign-in</h4>' +
                '<p id="gp-oauth-handoff-subtitle">Connecting to your game provider...</p>' +
                '<div class="gp-oauth-handoff-loader"><span></span><span></span><span></span></div>' +
            '</div>';

        document.body.appendChild(overlay);
        return overlay;
    }

    function showOAuthHandoff(headline, subtitle) {
        const overlay = ensureOAuthHandoffOverlay();
        const title = byId('gp-oauth-handoff-title');
        const desc = byId('gp-oauth-handoff-subtitle');

        if (title) title.textContent = headline || 'Preparing secure sign-in';
        if (desc) desc.textContent = subtitle || 'Connecting to your game provider...';

        overlay.classList.remove('hidden');
        requestAnimationFrame(function () {
            overlay.classList.add('active');
        });
    }

    function hideOAuthHandoff() {
        const overlay = byId('gp-oauth-handoff');
        if (!overlay) return;

        overlay.classList.remove('active');
        setTimeout(function () {
            overlay.classList.add('hidden');
        }, 220);
    }

    function extractAuthorizationUrl(payload) {
        if (!payload) return '';
        if (typeof payload.authorization_url === 'string' && payload.authorization_url) {
            return payload.authorization_url;
        }
        if (payload.data && typeof payload.data.authorization_url === 'string' && payload.data.authorization_url) {
            return payload.data.authorization_url;
        }
        return '';
    }

    function setButtonLoading(button, isLoading, loadingText) {
        if (!button) return;

        if (isLoading) {
            if (!button.dataset.originalLabel) {
                button.dataset.originalLabel = button.innerHTML;
            }
            button.disabled = true;
            button.classList.add('opacity-70', 'cursor-wait');
            button.innerHTML = '<i class="fa-solid fa-circle-notch fa-spin"></i> ' + escapeHtml(loadingText || 'Connecting...');
            return;
        }

        button.disabled = false;
        button.classList.remove('opacity-70', 'cursor-wait');
        if (button.dataset.originalLabel) {
            button.innerHTML = button.dataset.originalLabel;
            delete button.dataset.originalLabel;
        }
    }

    async function startDirectConnect(slug, route, button) {
        const providerLabel = getProviderLabel(slug);
        setButtonLoading(button, true, 'Connecting...');

        showOAuthHandoff(
            'Preparing ' + providerLabel + ' sign-in',
            'Securing handoff from Player Hub...'
        );

        try {
            const payload = await apiFetch(route);
            const authorizationUrl = extractAuthorizationUrl(payload);
            if (!authorizationUrl) {
                throw new Error('OAuth redirect URL was missing.');
            }

            showOAuthHandoff(
                'Opening ' + providerLabel,
                'Redirecting to secure authentication...'
            );

            window.location.href = authorizationUrl;
        } catch (error) {
            hideOAuthHandoff();
            setButtonLoading(button, false);
            showToast(error.message || ('Could not start ' + providerLabel + ' login.'), 'error');
        }
    }

    async function handleOAuthReturnState() {
        if (state.oauthReturnHandled) {
            return;
        }

        const params = new URLSearchParams(window.location.search || '');
        const provider = params.get('oauth_provider');
        const status = params.get('oauth_status');
        if (!provider || !status) {
            return;
        }

        state.oauthReturnHandled = true;

        const message = params.get('oauth_message') || '';
        const providerLabel = provider.charAt(0).toUpperCase() + provider.slice(1);
        if (status === 'connected' || status === 'success') {
            showOAuthHandoff(
                providerLabel + ' account linked',
                'Refreshing your Player Hub roster...'
            );

            await refreshData();
            setTimeout(function () {
                hideOAuthHandoff();
            }, 900);
            showToast(message || (providerLabel + ' account connected successfully.'), 'success');
        } else if (status === 'warning') {
            hideOAuthHandoff();
            await refreshData();
            showToast(message || (providerLabel + ' connected, but no supported games were found.'), 'warning');
        } else {
            hideOAuthHandoff();
            const errorCode = params.get('oauth_error');
            const fallback = providerLabel + ' sign-in failed.' + (errorCode ? ' (' + errorCode + ')' : '');
            showToast(message || fallback, 'error');
        }

        ['oauth_provider', 'oauth_status', 'oauth_game', 'oauth_message', 'oauth_error'].forEach(function (key) {
            params.delete(key);
        });
        const query = params.toString();
        const nextUrl = window.location.pathname + (query ? ('?' + query) : '') + window.location.hash;
        window.history.replaceState({}, document.title, nextUrl);
    }

    function extractGames(payload) {
        if (!payload) return [];
        if (Array.isArray(payload.data && payload.data.games)) return payload.data.games;
        if (Array.isArray(payload.games)) return payload.games;
        if (Array.isArray(payload.data)) return payload.data;
        if (Array.isArray(payload)) return payload;
        return [];
    }

    function extractPassports(payload) {
        if (!payload) return [];
        if (Array.isArray(payload.data && payload.data.passports)) return payload.data.passports;
        if (Array.isArray(payload.passports)) return payload.passports;
        if (Array.isArray(payload.data)) return payload.data;
        if (Array.isArray(payload)) return payload;
        return [];
    }

    function getPassportSlug(passport) {
        return canonicalSlug(
            passport && (
                (passport.game && passport.game.slug) ||
                passport.game_slug ||
                passport.game_display_name ||
                (passport.game && passport.game.name)
            )
        );
    }

    function findGameBySlug(slug) {
        const target = canonicalSlug(slug);
        return state.games.find(function (game) {
            return canonicalSlug(game.slug || game.name || game.display_name) === target;
        }) || null;
    }

    function getIdentityLabel(passport) {
        if (!passport) return '';

        const metadataIds = passport.metadata || {};
        if (metadataIds.riot_id) return metadataIds.riot_id;
        const ign = passport.ign || passport.in_game_name || passport.identity_key || '';
        if (ign) return ign;

        const metadata = passport.metadata || {};
        const values = Object.keys(metadata).map(function (key) {
            return metadata[key];
        }).filter(Boolean);

        return values.length ? String(values[0]) : 'Linked';
    }

    function getPassportLockState(passport) {
        if (!passport) {
            return {
                kind: 'open',
                isDeleteBlocked: false,
                title: '',
                message: ''
            };
        }

        if (passport.verification_status === 'VERIFIED') {
            return {
                kind: 'verified',
                isDeleteBlocked: true,
                title: 'Verified account',
                message: 'A verified ID cannot be changed or unlinked here. Contact support if it is wrong.'
            };
        }

        if (passport.cooldown && passport.cooldown.is_active) {
            const days = Number(passport.cooldown.days_remaining || 0);
            return {
                kind: 'cooldown',
                isDeleteBlocked: true,
                title: "Can't unlink yet",
                message: days > 0
                    ? 'This game is in cooldown for ' + days + ' more day(s).'
                    : 'This game is in cooldown right now.'
            };
        }

        if (passport.is_locked) {
            const daysLocked = Number(passport.days_locked || 0);
            return {
                kind: 'locked',
                isDeleteBlocked: true,
                title: "Can't unlink yet",
                message: daysLocked > 0
                    ? 'This game is locked for ' + daysLocked + ' more day(s).'
                    : 'This game is currently locked.'
            };
        }

        return {
            kind: 'open',
            isDeleteBlocked: false,
            title: '',
            message: ''
        };
    }

    function showDeletionBlockedMessage(title, message) {
        const text = (title ? title + ': ' : '') + (message || 'This game cannot be unlinked right now.');
        showToast(text, 'warning');
    }

    function getGameDisplay(game, passport) {
        return (game && (game.display_name || game.name)) || passport.game_display_name || 'Game';
    }

    function getGameIconMarkup(game, fallbackText) {
        if (game && (game.icon_url || game.poster_url)) {
            return '<img src="' + escapeHtml(game.icon_url || game.poster_url) + '" alt="' + escapeHtml(fallbackText) + '" loading="lazy" />';
        }

        return escapeHtml(String(fallbackText).slice(0, 2).toUpperCase());
    }

    function humanizeFieldKey(key) {
        return String(key || '')
            .replace(/_/g, ' ')
            .replace(/\s+/g, ' ')
            .trim()
            .replace(/\b\w/g, function (char) {
                return char.toUpperCase();
            })
            .replace(/\bId\b/g, 'ID')
            .replace(/\bIgn\b/g, 'IGN')
            .replace(/\bUid\b/g, 'UID');
    }

    function getSchemaLabelMap(game) {
        const map = {};
        const schema = Array.isArray(game && game.passport_schema) ? game.passport_schema : [];

        schema.forEach(function (field) {
            const key = String(field && field.key || '').trim();
            if (!key) return;

            const label = String(field && (field.label || field.display_name) || '').trim();
            if (label) {
                map[key] = label;
            }
        });

        return map;
    }

    function getFieldDisplayLabel(key, game, preferredLabel) {
        const cleanKey = String(key || '').trim();
        if (!cleanKey) return 'Field';

        const explicit = String(preferredLabel || '').trim();
        if (explicit) {
            return explicit;
        }

        const schemaLabels = getSchemaLabelMap(game);
        if (schemaLabels[cleanKey]) {
            return schemaLabels[cleanKey];
        }

        const override = FIELD_LABEL_OVERRIDES[cleanKey];
        if (override) {
            return override;
        }

        return humanizeFieldKey(cleanKey);
    }

    function isApiSyncedPassport(passport, game) {
        return !!(
            (game && game.api_synced) ||
            (passport && passport.api_synced) ||
            (passport && passport.game && passport.game.api_synced)
        );
    }

    function getFieldValueFromPath(passport, valuePath) {
        if (!valuePath || !passport) return '';
        var parts = String(valuePath).split('.');
        var obj = passport;
        for (var i = 0; i < parts.length; i++) {
            if (obj == null || typeof obj !== 'object') return '';
            obj = obj[parts[i]];
        }
        return (obj == null || obj === '') ? '' : String(obj);
    }

    function getPassportFieldValue(passport, key) {
        const metadata = passport && passport.metadata || {};
        const cleanKey = String(key || '').trim();
        const directValue = metadata[cleanKey];

        if (directValue != null && String(directValue).trim()) {
            return String(directValue);
        }

        if (cleanKey === 'ign' || cleanKey === 'in_game_name') {
            return String(passport && (passport.ign || passport.in_game_name) || '');
        }

        if (cleanKey === 'discriminator') {
            return String(passport && passport.discriminator || '');
        }

        if (cleanKey === 'region') {
            return String(passport && passport.region || '');
        }

        if (cleanKey === 'rank') {
            return String(passport && passport.rank_name || '');
        }

        if (cleanKey === 'game_id') {
            return String(passport && passport.identity_key || '');
        }

        return '';
    }

    var COLLECT_META_SKIP = {
        identity_key: true, live_stats: true, api_synced: true,
        oauth_provider: true, riot_last_match_sync_at: true,
        steamid: true, steam_id: true, avatar: true, avatar_medium: true,
        avatar_full: true, profile_url: true, synced_at: true,
        avatar_url: true, image_url: true, thumbnail_url: true, photo_url: true
    };

    function looksLikeUrl(val) {
        return /^https?:\/\//i.test(String(val || ''));
    }

    function collectMetaTags(passport, game) {
        // Prefer field_schema from the passport (populated by GameProfileSerializer)
        var fieldSchema = Array.isArray(passport && passport.field_schema) ? passport.field_schema : [];
        if (fieldSchema.length) {
            var schemaTags = [];
            for (var si = 0; si < fieldSchema.length; si++) {
                var sf = fieldSchema[si];
                // Normalise key across both schema formats
                var sfKey = String(sf.key || sf.field_name || '').trim();
                if (!sfKey || COLLECT_META_SKIP[sfKey]) continue;
                var sfVal = sf.value_path
                    ? getFieldValueFromPath(passport, sf.value_path)
                    : getPassportFieldValue(passport, sfKey);
                if (!sfVal) continue;
                // Skip raw URL values ; images/links surface in dedicated UI slots, not chips
                if (looksLikeUrl(sfVal)) continue;
                schemaTags.push({
                    key: sfKey,
                    label: sf.display_name || sf.label || getFieldDisplayLabel(sfKey, game),
                    value: sfVal,
                    fieldClass: String(sf.field_class || '')
                });
                if (schemaTags.length >= 4) break;
            }
            if (schemaTags.length) return schemaTags;
        }

        // Fallback: scan metadata dict
        var metadata = passport.metadata || {};
        var tags = [];
        Object.keys(metadata).forEach(function (key) {
            if (COLLECT_META_SKIP[key]) return;
            var value = metadata[key];
            if (value === null || value === undefined || value === '') return;
            if (typeof value === 'object') return;
            // Skip raw URL values ; images/links surface in dedicated UI slots, not chips
            if (looksLikeUrl(value)) return;
            tags.push({ key: key, label: getFieldDisplayLabel(key, game), value: value });
        });

        if (!tags.length && passport.region) {
            tags.push({ key: 'region', label: getFieldDisplayLabel('region', game), value: passport.region });
        }
        if (!tags.length && passport.main_role) {
            tags.push({ key: 'role', label: getFieldDisplayLabel('role', game), value: passport.main_role });
        }
        if (!tags.length && game && game.display_name) {
            tags.push({ key: 'status', label: getFieldDisplayLabel('status', game), value: 'Ready' });
        }
        return tags.slice(0, 4);
    }
    function renderSkeletons(count) {
        const container = document.getElementById('activeRosterGrid');
        if (!container) return;
        container.innerHTML = '<div class="gpc is-loading" aria-hidden="true"><span></span><span></span><span></span></div>'.repeat(count || 3);
    }

    function renderConnectedGames() {
        const container = document.getElementById('activeRosterGrid');
        const counter = byId('gp-roster-count');
        if (!container) return;

        if (counter) counter.textContent = String(state.passports.length);
        if (!state.passports.length) {
            container.innerHTML =
                '<div class="gp-empty"><i class="fa-solid fa-gamepad" aria-hidden="true"></i>' +
                '<div><b>No games saved yet</b>Pick a game below and add your ID. You only do this once per game.</div></div>';
            return;
        }

        container.innerHTML = '';
        state.passports.forEach(function (passport) {
            var game = findGameBySlug(getPassportSlug(passport));
            var gameSlug = getPassportSlug(passport);
            var title = getGameDisplay(game, passport);
            var identity = getIdentityLabel(passport);
            var lockState = getPassportLockState(passport);
            var isLocked = lockState.isDeleteBlocked;
            var id = String(passport.id);

            var providerData = (passport.provider_data && typeof passport.provider_data === 'object')
                ? passport.provider_data : {};
            var isProviderLinked = !!(providerData.steam && providerData.steam.persona_name)
                || !!(providerData.riot && (providerData.riot.puuid || providerData.riot.game_name || providerData.riot.tag_line))
                || !!(providerData.epic && (providerData.epic.account_id || providerData.epic.epic_id || providerData.epic.display_name));

            // verification_status is canonical; is_verified is a deprecated sync field.
            var vstatus = String(passport.verification_status || '').toUpperCase();
            var isVerified = vstatus === 'VERIFIED';
            var tag = vstatus === 'FLAGGED'
                ? '<span class="gpc__tag is-bad" title="Staff could not confirm this ID. Contact support to fix it."><i class="fa-solid fa-triangle-exclamation" aria-hidden="true"></i> Needs attention</span>'
                : isVerified
                    ? '<span class="gpc__tag is-ok" title="This ID is confirmed."><i class="fa-solid fa-circle-check" aria-hidden="true"></i> Verified</span>'
                    : '<span class="gpc__tag" title="You can already join with this ID. Staff may confirm it later.">Not verified</span>';

            var facts = collectMetaTags(passport, game).filter(function (entry) {
                return String(entry.value) !== identity;
            }).slice(0, 4).map(function (entry) {
                return '<div><dt>' + escapeHtml(entry.label || entry.key) + '</dt><dd>' + escapeHtml(String(entry.value)) + '</dd></div>';
            }).join('');
            if (isApiSyncedPassport(passport, game) && isProviderLinked) {
                facts += '<div><dt>Source</dt><dd>' + escapeHtml(getProviderLabel(gameSlug)) + '</dd></div>';
            }

            var visibility = String(passport.visibility || 'PUBLIC').toUpperCase();
            var isPublic = visibility === 'PUBLIC';

            var card = document.createElement('article');
            card.id = 'card-' + id;
            card.className = 'gpc';
            card.innerHTML =
                (game && game.poster_url ? '<img class="gpc__art" src="' + escapeHtml(game.poster_url) + '" alt="" loading="lazy">' : '<span class="gpc__art"></span>') +
                '<div class="gpc__head">' +
                    '<span class="gp-ico">' + getGameIconMarkup(game, title) + '</span>' +
                    '<div class="gpc__who"><h3>' + escapeHtml(title) + '</h3><div class="gpc__name">' + escapeHtml(identity) + '</div>' + tag + '</div>' +
                '</div>' +
                (facts ? '<dl class="gpc__facts">' + facts + '</dl>' : '') +
                '<div class="gpc__foot">' +
                    '<button type="button" class="gp-b gp-b--quiet" data-action="toggle-privacy" data-passport-id="' + id + '" data-game-slug="' + escapeHtml(gameSlug) + '" data-current="' + visibility + '" title="' +
                        (isPublic ? 'Anyone can see this game on your profile. Press to hide it.' : 'Only you can see this game. Press to show it on your profile.') + '">' +
                        '<i class="fa-solid ' + (isPublic ? 'fa-eye' : 'fa-eye-slash') + '" aria-hidden="true"></i> ' + (isPublic ? 'On your profile' : 'Hidden') +
                    '</button>' +
                    (isLocked
                        ? '<span class="gpc__lock" title="' + escapeHtml(lockState.message) + '"><i class="fa-solid fa-lock" aria-hidden="true"></i> Locked</span>'
                        : '<span class="gpc__acts">' +
                            '<button type="button" class="gp-b" data-action="edit" data-passport-id="' + id + '">Edit</button>' +
                            '<button type="button" class="gp-b" data-action="disconnect" data-passport-id="' + id + '">Unlink</button>' +
                          '</span>') +
                '</div>';
            container.appendChild(card);
        });
    }

    function renderAddGames() {
        const grid = byId('gp-add-grid');
        if (!grid) return;

        const linkedSlugs = new Set(state.passports.map(function (passport) {
            return getPassportSlug(passport);
        }));

        const availableGames = state.games.filter(function (game) {
            return !linkedSlugs.has(canonicalSlug(game.slug || game.name || game.display_name));
        });

        if (!availableGames.length) {
            grid.innerHTML = '<div class="gp-empty"><i class="fa-solid fa-circle-check" aria-hidden="true"></i><div><b>Every game is added</b>Your IDs are ready for teams and tournaments.</div></div>';
            return;
        }

        grid.innerHTML = availableGames.map(function (game) {
            const slug = canonicalSlug(game.slug || game.name || game.display_name);
            const title = game.display_name || game.name || slug;
            const how = DIRECT_CONNECT_ROUTES[slug] ? 'Sign in with ' + getProviderLabel(slug) : 'Add your ID';

            return '<button type="button" class="gp-add-btn" data-action="add-game" data-game-slug="' + escapeHtml(slug) + '">' +
                '<span class="gp-ico">' + getGameIconMarkup(game, title) + '</span>' +
                '<div>' + escapeHtml(title) + '<span class="text-xs">' + escapeHtml(how) + '</span></div>' +
                '<i class="fa-solid ' + (DIRECT_CONNECT_ROUTES[slug] ? 'fa-arrow-up-right-from-square' : 'fa-plus') + '" aria-hidden="true"></i>' +
            '</button>';
        }).join('');
    }

    function syncBodyModalLock() {
        const idModal = byId('gp-id-modal');
        const disModal = byId('gp-disconnect-modal');
        const idOpen = !!(idModal && !idModal.classList.contains('hidden'));
        const disOpen = !!(disModal && !disModal.classList.contains('hidden'));

        document.body.classList.toggle('gp-modal-open', idOpen || disOpen);
    }

    function promoteModalsToBody() {
        ['gp-id-modal', 'gp-disconnect-modal'].forEach(function (modalId) {
            const modal = byId(modalId);
            if (!modal || !document.body || modal.parentElement === document.body) {
                return;
            }

            document.body.appendChild(modal);
        });
    }

    function renderPlayerHub() {
        renderConnectedGames();
        renderAddGames();

        window.dispatchEvent(new CustomEvent('game-passports:data-updated', {
            detail: { passports: state.passports }
        }));
    }

    function showFormError(message) {
        const el = byId('gp-id-error');
        if (!el) return;
        el.textContent = message || 'Could not save. Try again.';
        el.classList.remove('hidden');
    }

    function hideFormError() {
        const el = byId('gp-id-error');
        if (!el) return;
        el.textContent = '';
        el.classList.add('hidden');
    }

    function getFieldOptions(field) {
        const sourceOptions = Array.isArray(field && field.options)
            ? field.options
            : (Array.isArray(field && field.choices) ? field.choices : []);

        if (!sourceOptions.length) return [];

        return sourceOptions.map(function (option) {
            if (typeof option === 'string') {
                return { value: option, label: option };
            }

            return {
                value: option && option.value != null ? String(option.value) : '',
                label: option && option.label != null
                    ? String(option.label)
                    : String(option && option.display != null
                        ? option.display
                        : (option && option.value != null ? option.value : ''))
            };
        });
    }

    // Render one field from a passport_schema or field_schema entry.
    // currentPassport is required for locked field classes (VERIFIED_IDENTITY, API_SYNCED).
    function renderSchemaField(field, currentPassport) {
        var key = String(field.key || field.field_name || field.name || 'field');
        var label = getFieldDisplayLabel(key, state.selectedGame, field.label || field.display_name);
        var type = String(field.type || field.field_type || 'text').toLowerCase();
        var required = !!(field.required || field.is_required);
        var fieldClass = String(field.field_class || '').toUpperCase();
        var isSynced = fieldClass === 'VERIFIED_IDENTITY' || fieldClass === 'API_SYNCED';
        var savedValue = !currentPassport ? '' : field.value_path
            ? getFieldValueFromPath(currentPassport, field.value_path)
            : getPassportFieldValue(currentPassport, key);

        // Synced from the game, or an ID that is fixed once saved: show it, don't offer to edit it.
        if (isSynced || (field.immutable && savedValue)) {
            return '<div class="gp-f"><span class="gp-lab">' + escapeHtml(label) + '</span>' +
                '<div class="gp-in is-fixed"><i class="fa-solid fa-lock" aria-hidden="true"></i> ' + escapeHtml(savedValue || 'Not synced yet') + '</div>' +
                '<p class="gp-f__help">' + (isSynced ? 'This comes from your ' + escapeHtml(getProviderLabel(state.selectedGame && state.selectedGame.slug)) + ' account.' : 'Saved IDs are fixed. Contact support if it is wrong.') + '</p></div>';
        }

        var minLength = Number(field.min_length || field.minLength || 0);
        var maxLength = Number(field.max_length || field.maxLength || 0);
        var attrs = ' id="gp-field-' + escapeHtml(key) + '" data-id-field="' + escapeHtml(key) + '" class="gp-in"' + (required ? ' required' : '');
        var control = type === 'select'
            ? '<select' + attrs + '><option value="">Choose</option>' + getFieldOptions(field).map(function (option) {
                return '<option value="' + escapeHtml(option.value) + '">' + escapeHtml(option.label) + '</option>';
            }).join('') + '</select>'
            : '<input type="text" autocomplete="off"' + attrs +
                (field.placeholder ? ' placeholder="' + escapeHtml(String(field.placeholder)) + '"' : '') +
                (minLength ? ' minlength="' + minLength + '"' : '') +
                (maxLength ? ' maxlength="' + maxLength + '"' : '') + '>';

        return '<div class="gp-f">' +
            '<label for="gp-field-' + escapeHtml(key) + '">' + escapeHtml(label) + (required ? '' : ' <small>Optional</small>') + '</label>' +
            control +
            '<p id="gp-field-error-' + escapeHtml(key) + '" class="gp-f__err hidden"></p>' +
            (field.help_text ? '<p class="gp-f__help">' + escapeHtml(field.help_text) + '</p>' : '') +
        '</div>';
    }

    function setIdModalVisible(open) {
        const modal = byId('gp-id-modal');
        const shell = byId('gp-id-modal-shell');
        if (!modal || !shell) return;

        if (open) {
            modal.classList.remove('hidden');
            modal.setAttribute('aria-hidden', 'false');
            setTimeout(function () {
                modal.classList.remove('opacity-0');
                shell.classList.remove('scale-95');
                syncBodyModalLock();
            }, 10);
            return;
        }

        modal.classList.add('opacity-0');
        shell.classList.add('scale-95');
        modal.setAttribute('aria-hidden', 'true');
        setTimeout(function () {
            modal.classList.add('hidden');
            syncBodyModalLock();
        }, 300);
    }

    function openIdModal(slug, options) {
        const modalOptions = options || {};
        const game = findGameBySlug(slug);
        if (!game) {
            showToast('This game is not available right now.', 'error');
            return;
        }

        const editingPassport = modalOptions.passport || null;
        const isEditMode = !!editingPassport;

        state.selectedGame = game;
        state.modalMode = isEditMode ? 'edit' : 'create';
        state.editingPassportId = isEditMode ? Number(editingPassport.id) : null;
        hideFormError();

        const iconEl = byId('gp-id-modal-icon');
        const titleEl = byId('gp-id-modal-title');
        const subtitleEl = byId('gp-id-modal-subtitle');
        var fieldsEl = byId('gp-id-fields');
        var saveBtn = byId('gp-id-save');

        var title = game.display_name || game.name || 'Game';

        if (iconEl) iconEl.innerHTML = getGameIconMarkup(game, title);
        if (titleEl) titleEl.textContent = title;
        if (subtitleEl) subtitleEl.textContent = isEditMode ? 'Update your details' : 'Add your ID exactly as the game shows it';
        if (saveBtn) saveBtn.textContent = isEditMode ? 'Save changes' : 'Save ID';

        // Use field_schema from passport (dynamic) if available in edit mode, else fall back.
        var fieldSchema = isEditMode && Array.isArray(editingPassport.field_schema) && editingPassport.field_schema.length
            ? editingPassport.field_schema
            : null;
        var schema = fieldSchema || (Array.isArray(game.passport_schema) ? game.passport_schema : []);
        var passportForSchema = isEditMode ? editingPassport : null;

        if (fieldsEl) {
            if (!schema.length) {
                fieldsEl.innerHTML = '<p class="gp-alert">This game is not ready for IDs yet. Try again later.</p>';
            } else {
                // What a sign-up needs comes first; rank, role and the like fold away.
                var isMain = function (field) {
                    return field.required || ['ign', 'username'].indexOf(field.key || field.field_name) !== -1;
                };
                var draw = function (field) { return renderSchemaField(field, passportForSchema); };
                var extra = schema.filter(function (field) { return !isMain(field); });
                fieldsEl.innerHTML = schema.filter(isMain).map(draw).join('') + (extra.length
                    ? '<details class="gp-more"' + (isEditMode ? ' open' : '') + '><summary>More details <small>Optional</small></summary><div>' + extra.map(draw).join('') + '</div></details>'
                    : '');
                fieldsEl.scrollTop = 0;
            }
        }

        // Re-enable live validation feedback for manual-entry fields
        bindRealtimeFieldValidation(schema);

        // Pre-fill only USER_EDITABLE / PREFERENCE fields (locked fields render inline)
        if (isEditMode && schema.length) {
            schema.forEach(function (field) {
                var fc = String(field.field_class || '').toUpperCase();
                if (fc === 'VERIFIED_IDENTITY' || fc === 'API_SYNCED') return;

                // Normalise key across both schema formats
                var key = String(field.key || field.field_name || '').trim();
                if (!key) return;

                var input = document.querySelector('[data-id-field="' + key + '"]');
                if (!input) return;

                // No name saved: leave it blank instead of repeating the ID.
                if (key === 'ign' && !(editingPassport.metadata || {}).ign) return;
                var rawValue = getPassportFieldValue(editingPassport, key);
                var value = String(rawValue || '').trim();
                if (!value) return;

                if (String(input.tagName || '').toLowerCase() === 'select') {
                    var hasOption = Array.from(input.options || []).some(function (opt) {
                        return String(opt.value) === value;
                    });
                    if (hasOption) { input.value = value; }
                    return;
                }

                input.value = value;
            });
        }

        setIdModalVisible(true);
    }

    function closeIdModal() {
        setIdModalVisible(false);
        hideFormError();
        state.selectedGame = null;
        state.modalMode = 'create';
        state.editingPassportId = null;
    }

    function setFieldValidationState(fieldKey, message) {
        var input = document.querySelector('[data-id-field="' + fieldKey + '"]');
        var errorEl = byId('gp-field-error-' + fieldKey);
        if (!input) return;

        if (message) {
            input.classList.add('border-red-400');
            input.classList.remove('border-emerald-400');
            if (errorEl) {
                errorEl.textContent = message;
                errorEl.classList.remove('hidden');
            }
            return;
        }

        var hasValue = String(input.value || '').trim().length > 0;
        input.classList.remove('border-red-400');
        if (hasValue) {
            input.classList.add('border-emerald-400');
        } else {
            input.classList.remove('border-emerald-400');
        }

        if (errorEl) {
            errorEl.textContent = '';
            errorEl.classList.add('hidden');
        }
    }

    function bindRealtimeFieldValidation(schema) {
        if (!Array.isArray(schema)) return;

        schema.forEach(function (field) {
            var fc = String(field.field_class || '').toUpperCase();
            if (fc === 'VERIFIED_IDENTITY' || fc === 'API_SYNCED') return;

            var fieldKey = String(field.key || field.field_name || '').trim();
            if (!fieldKey) return;

            var input = document.querySelector('[data-id-field="' + fieldKey + '"]');
            if (!input) return;

            var validateNow = function () {
                var value = String(input.value || '').trim();
                var validationError = validateField(field, value);
                setFieldValidationState(fieldKey, validationError);
            };

            input.addEventListener('input', validateNow);
            input.addEventListener('change', validateNow);
            input.addEventListener('blur', validateNow);
        });
    }

    function validateField(field, value) {
        const text = String(value == null ? '' : value).trim();
        const fieldKey = field.key || field.field_name || '';
        const fieldLabel = getFieldDisplayLabel(fieldKey, state.selectedGame, field.display_name || field.label);
        const isRequired = !!(field.required || field.is_required);
        const minLength = Number(field.min_length || field.minLength || 0);
        const maxLength = Number(field.max_length || field.maxLength || 0);

        if (isRequired && !text) {
            return fieldLabel + ' is required.';
        }

        if (minLength && text && text.length < minLength) {
            return fieldLabel + ' must be at least ' + minLength + ' characters.';
        }

        if (maxLength && text.length > maxLength) {
            return fieldLabel + ' must be at most ' + maxLength + ' characters.';
        }

        if (field.validation_regex && text) {
            try {
                const regex = new RegExp(field.validation_regex);
                if (!regex.test(text)) {
                    return field.validation_error_message || fieldLabel + ' format is invalid.';
                }
            } catch (error) {
                console.warn('[PlayerHub] Invalid regex for field', field.key);
            }
        }

        return '';
    }

    function collectMetadataFromForm() {
        var game = state.selectedGame;
        var result = { metadata: {}, errors: [] };
        var isEditMode = state.modalMode === 'edit';

        if (!game) {
            result.errors.push('No game selected.');
            return result;
        }

        // Use field_schema from the passport being edited if available
        var editingPassport = state.modalMode === 'edit' && state.editingPassportId
            ? state.passports.find(function (p) { return Number(p.id) === Number(state.editingPassportId); })
            : null;
        var fieldSchema = editingPassport && Array.isArray(editingPassport.field_schema) && editingPassport.field_schema.length
            ? editingPassport.field_schema
            : null;
        var schema = fieldSchema || (Array.isArray(game.passport_schema) ? game.passport_schema : []);

        schema.forEach(function (field) {
            // Skip locked fields; immutable flags should only lock on edit mode.
            var fc = String(field.field_class || '').toUpperCase();
            if (!fc) {
                fc = (isEditMode && (field.immutable || field.locked))
                    ? 'VERIFIED_IDENTITY'
                    : 'USER_EDITABLE';
            }
            if (fc === 'VERIFIED_IDENTITY' || fc === 'API_SYNCED') return;

            // Normalise key across both schema formats
            var fieldKey = String(field.key || field.field_name || '').trim();
            var input = document.querySelector('[data-id-field="' + fieldKey + '"]');
            if (!input) return;

            var value = String(input.value || '').trim();
            var validationError = validateField(field, value);

            if (validationError) {
                result.errors.push(validationError);
                return;
            }

            result.metadata[fieldKey] = value;
        });

        return result;
    }

    async function saveIdForm(event) {
        event.preventDefault();
        hideFormError();

        if (!state.selectedGame) {
            showFormError('No game selected.');
            return;
        }

        const assembled = collectMetadataFromForm();
        if (assembled.errors.length) {
            showFormError(assembled.errors[0]);
            return;
        }

        const saveBtn = byId('gp-id-save');
        const originalText = saveBtn ? saveBtn.innerHTML : 'Save ID';
        const isEditMode = state.modalMode === 'edit' && Number(state.editingPassportId) > 0;

        try {
            if (saveBtn) {
                saveBtn.disabled = true;
                saveBtn.innerHTML = '<i class="fa-solid fa-circle-notch fa-spin"></i> Saving...';
            }

            if (isEditMode) {
                const existingPassport = state.passports.find(function (item) {
                    return Number(item.id) === Number(state.editingPassportId);
                });

                await apiFetch('/profile/api/game-passports/update/', {
                    method: 'POST',
                    body: JSON.stringify({
                        id: state.editingPassportId,
                        metadata: assembled.metadata,
                        pinned: existingPassport ? !!existingPassport.is_pinned : false
                    })
                });
            } else {
                await apiFetch('/profile/api/game-passports/create/', {
                    method: 'POST',
                    body: JSON.stringify({
                        game_id: state.selectedGame.id,
                        metadata: assembled.metadata,
                        pinned: false
                    })
                });
            }

            closeIdModal();
            await refreshData();
            showToast(isEditMode ? 'Changes saved.' : 'Game added.', 'success');
        } catch (error) {
            const fieldErrors = error.fieldErrors || {};
            const firstKey = Object.keys(fieldErrors)[0] || '';
            const firstError = firstKey ? fieldErrors[firstKey] : '';
            const message = Array.isArray(firstError) ? firstError[0] : firstError;

            if (firstKey && message) {
                setFieldValidationState(firstKey, String(message));
            }

            showFormError(message || error.message || 'Could not save. Try again.');
        } finally {
            if (saveBtn) {
                saveBtn.disabled = false;
                saveBtn.innerHTML = originalText;
            }
        }
    }

    function showDisconnectError(message) {
        const el = byId('gp-disconnect-error');
        if (!el) return;
        el.textContent = message || 'Could not unlink this game.';
        el.classList.remove('hidden');
    }

    function hideDisconnectError() {
        const el = byId('gp-disconnect-error');
        if (!el) return;
        el.textContent = '';
        el.classList.add('hidden');
    }

    function updateResendUi() {
        const timerEl = byId('gp-disconnect-timer');
        const resendBtn = byId('gp-disconnect-resend');
        if (!timerEl || !resendBtn) return;

        if (state.resendSeconds > 0) {
            timerEl.textContent = 'Resend in ' + state.resendSeconds + 's';
            resendBtn.disabled = true;
            resendBtn.classList.add('opacity-40', 'cursor-not-allowed');
            return;
        }

        timerEl.textContent = '';
        resendBtn.disabled = false;
        resendBtn.classList.remove('opacity-40', 'cursor-not-allowed');
    }

    function clearResendTimer() {
        if (state.resendTimerId) {
            clearInterval(state.resendTimerId);
            state.resendTimerId = null;
        }

        state.resendSeconds = 0;
        updateResendUi();
    }

    function startResendTimer(seconds) {
        clearResendTimer();

        state.resendSeconds = Number(seconds || 60);
        updateResendUi();

        state.resendTimerId = setInterval(function () {
            state.resendSeconds = Math.max(0, state.resendSeconds - 1);
            updateResendUi();

            if (state.resendSeconds === 0) {
                clearResendTimer();
            }
        }, 1000);
    }

    async function requestDeleteOtp(passportId) {
        await apiFetch('/profile/api/game-passports/request-delete-otp/', {
            method: 'POST',
            body: JSON.stringify({ passport_id: passportId })
        });
    }

    async function confirmDeleteOtp(passportId, code) {
        await apiFetch('/profile/api/game-passports/confirm-delete/', {
            method: 'POST',
            body: JSON.stringify({ passport_id: passportId, otp_code: code })
        });
    }

    function setDisconnectModalVisible(open) {
        const modal = byId('gp-disconnect-modal');
        const shell = byId('gp-disconnect-shell');
        if (!modal || !shell) return;

        if (open) {
            modal.classList.remove('hidden');
            modal.setAttribute('aria-hidden', 'false');
            setTimeout(function () {
                modal.classList.remove('opacity-0');
                shell.classList.remove('scale-95');
                syncBodyModalLock();
            }, 10);
            return;
        }

        modal.classList.add('opacity-0');
        shell.classList.add('scale-95');
        modal.setAttribute('aria-hidden', 'true');
        setTimeout(function () {
            modal.classList.add('hidden');
            syncBodyModalLock();
        }, 300);
    }

    function openDisconnectModal(passport) {
        state.otpPassport = passport;
        hideDisconnectError();

        const context = byId('gp-disconnect-context');
        const codeInput = byId('gp-disconnect-code');
        const game = findGameBySlug(getPassportSlug(passport));
        const title = getGameDisplay(game, passport);
        const identity = getIdentityLabel(passport);

        if (context) {
            context.textContent = title + ', ' + identity;
        }

        if (codeInput) {
            codeInput.value = '';
            codeInput.focus();
        }

        startResendTimer(60);
        setDisconnectModalVisible(true);
    }

    function closeDisconnectModal() {
        setDisconnectModalVisible(false);
        hideDisconnectError();
        clearResendTimer();
        state.otpPassport = null;
    }

    async function resendDisconnectCode() {
        if (!state.otpPassport || state.resendSeconds > 0) {
            return;
        }

        try {
            await requestDeleteOtp(state.otpPassport.id);
            startResendTimer(60);
            showToast('A new code has been sent.', 'success');
        } catch (error) {
            const details = (error.payload && error.payload.metadata) || {};
            if (error.status === 429 && Number(details.seconds_remaining || 0) > 0) {
                startResendTimer(Number(details.seconds_remaining));
            }
            const message = error.message || 'Could not resend the code.';
            showDisconnectError(message);
            showToast(message, 'error');
        }
    }

    async function confirmDisconnect() {
        if (!state.otpPassport) {
            showDisconnectError('No game selected.');
            return;
        }

        const input = byId('gp-disconnect-code');
        const confirmBtn = byId('gp-disconnect-confirm');
        const code = input ? String(input.value || '').trim() : '';

        if (!/^\d{6}$/.test(code)) {
            showDisconnectError('Please enter a valid 6-digit code.');
            return;
        }

        const originalText = confirmBtn ? confirmBtn.textContent : 'Unlink';

        try {
            if (confirmBtn) {
                confirmBtn.disabled = true;
                confirmBtn.textContent = 'Unlinking...';
            }

            await confirmDeleteOtp(state.otpPassport.id, code);
            closeDisconnectModal();
            await refreshData();
            showToast('Game unlinked.', 'success');
        } catch (error) {
            const message = error.message || 'Could not unlink this game.';
            showDisconnectError(message);
            showToast(message, 'error');
        } finally {
            if (confirmBtn) {
                confirmBtn.disabled = false;
                confirmBtn.textContent = originalText;
            }
        }
    }

    async function initiateOTPDelete(passportId, triggerButton) {
        const passport = state.passports.find(function (item) {
            return Number(item.id) === Number(passportId);
        });

        if (!passport) {
            showToast('Game link not found.', 'error');
            return;
        }

        const lockState = getPassportLockState(passport);
        if (lockState.isDeleteBlocked) {
            showDeletionBlockedMessage(lockState.title, lockState.message, lockState.kind);
            return;
        }

        setButtonLoading(triggerButton, true, 'Sending code...');
        try {
            await requestDeleteOtp(passport.id);
            openDisconnectModal(passport);
            showToast('Confirmation code sent.', 'success');
        } catch (error) {
            const details = (error.payload && error.payload.metadata) || {};
            if (error.status === 429) {
                // A code is already in their inbox: let them use it.
                openDisconnectModal(passport);
                startResendTimer(Number(details.seconds_remaining) || 60);
                return;
            }
            showToast(error.message || 'Could not send the code. Try again.', 'error');
        } finally {
            setButtonLoading(triggerButton, false);
        }
    }

    async function handleRootClick(event) {
        const actionBtn = event.target.closest('[data-action]');
        if (!actionBtn) return;

        const action = actionBtn.dataset.action;

        if (action === 'add-game') {
            const slug = canonicalSlug(actionBtn.dataset.gameSlug || '');
            const route = DIRECT_CONNECT_ROUTES[slug];

            if (route) {
                await startDirectConnect(slug, route, actionBtn);
                return;
            }

            openIdModal(slug, { mode: 'create' });
            return;
        }

        if (action === 'edit') {
            const passportId = Number(actionBtn.dataset.passportId || '0');
            if (!passportId) return;

            const passport = state.passports.find(function (item) {
                return Number(item.id) === passportId;
            });

            if (!passport) {
                showToast('Game link not found.', 'error');
                return;
            }

            const slug = getPassportSlug(passport);
            const game = findGameBySlug(slug);

            if (isApiSyncedPassport(passport, game)) {
                showToast('Synced games are read-only here. Update from provider sync.', 'warning');
                return;
            }

            setButtonLoading(actionBtn, true, 'Opening...');
            try {
                openIdModal(slug, { mode: 'edit', passport: passport });
            } finally {
                setButtonLoading(actionBtn, false);
            }
            return;
        }

        if (action === 'disconnect') {
            const passportId = Number(actionBtn.dataset.passportId || '0');
            if (!passportId) return;

            if (window.gamePassports && typeof window.gamePassports.initiateOTPDelete === 'function') {
                window.gamePassports.initiateOTPDelete(passportId, actionBtn);
                return;
            }

            initiateOTPDelete(passportId, actionBtn);
        }

        if (action === 'toggle-privacy') {
            const passportId = Number(actionBtn.dataset.passportId || '0');
            const gameSlug = actionBtn.dataset.gameSlug || '';
            const current = String(actionBtn.dataset.current || 'PUBLIC').toUpperCase();
            var newVis = current === 'PUBLIC' ? 'PRIVATE' : 'PUBLIC';

            actionBtn.disabled = true;
            actionBtn.classList.add('gp-btn-disabled');

            try {
                var result = await apiFetch('/profile/api/passports/set-visibility/', {
                    method: 'POST',
                    body: JSON.stringify({ game: gameSlug, visibility: newVis })
                });

                if (result && result.success) {
                    var passport = state.passports.find(function (p) { return Number(p.id) === passportId; });
                    if (passport) passport.visibility = newVis;
                    renderPlayerHub();
                    showToast(newVis === 'PUBLIC' ? 'Shown on your profile.' : 'Hidden from your profile.', 'success');
                } else {
                    showToast((result && result.error) || 'Failed to update privacy', 'error');
                    actionBtn.disabled = false;
                    actionBtn.classList.remove('gp-btn-disabled');
                }
            } catch (err) {
                showToast('Failed to update privacy', 'error');
                actionBtn.disabled = false;
                actionBtn.classList.remove('gp-btn-disabled');
            }
        }
    }

    function bindEvents() {
        if (state.eventsBound) {
            return;
        }

        const root = rootEl();
        if (root) {
            root.addEventListener('click', function (event) {
                handleRootClick(event).catch(function (error) {
                    showToast(error.message || 'Unexpected error while handling action.', 'error');
                });
            });
        }

        const idClose = byId('gp-id-modal-close');
        const idCancel = byId('gp-id-cancel');
        const idOverlay = byId('gp-id-modal-overlay');
        const idForm = byId('gp-id-form');

        if (idClose) idClose.addEventListener('click', closeIdModal);
        if (idCancel) idCancel.addEventListener('click', closeIdModal);
        if (idOverlay) idOverlay.addEventListener('click', closeIdModal);
        if (idForm) idForm.addEventListener('submit', saveIdForm);

        const disOverlay = byId('gp-disconnect-overlay');
        const disCancel = byId('gp-disconnect-cancel');
        const disConfirm = byId('gp-disconnect-confirm');
        const disResend = byId('gp-disconnect-resend');
        const disCode = byId('gp-disconnect-code');

        if (disOverlay) disOverlay.addEventListener('click', closeDisconnectModal);
        if (disCancel) disCancel.addEventListener('click', closeDisconnectModal);
        if (disConfirm) disConfirm.addEventListener('click', confirmDisconnect);
        if (disResend) disResend.addEventListener('click', resendDisconnectCode);

        if (disCode) {
            disCode.addEventListener('input', function (event) {
                event.target.value = String(event.target.value || '').replace(/\D/g, '').slice(0, 6);
            });
            disCode.addEventListener('keydown', function (event) {
                if (event.key === 'Enter') {
                    event.preventDefault();
                    confirmDisconnect();
                }
            });
        }

        document.addEventListener('keydown', function (event) {
            if (event.key !== 'Escape') return;

            const idModal = byId('gp-id-modal');
            if (idModal && !idModal.classList.contains('hidden')) {
                closeIdModal();
                return;
            }

            const disModal = byId('gp-disconnect-modal');
            if (disModal && !disModal.classList.contains('hidden')) {
                closeDisconnectModal();
            }
        });

        // Career deep-link: delegated listener ; supports any [data-career-deep-link] element,
        // including outer container divs. Skips clicks that land on interactive children.
        document.addEventListener('click', function (evt) {
            var trigger = evt.target && typeof evt.target.closest === 'function'
                ? evt.target.closest('[data-career-deep-link]')
                : null;
            if (!trigger) return;
            // If the click hit an interactive child (not the trigger itself), let it handle normally
            if (evt.target !== trigger && evt.target.closest('button, input, select, textarea, a[href]:not([data-career-deep-link])')) return;
            evt.preventDefault();
            if (typeof window.switchTab === 'function') {
                window.switchTab('career');
                setTimeout(function () {
                    var careerEl = document.getElementById('tab-career');
                    if (careerEl) careerEl.scrollIntoView({ behavior: 'smooth', block: 'start' });
                }, 60);
            }
        }, false);

        state.eventsBound = true;
    }

    async function loadData() {
        const responses = await Promise.all([
            apiFetch('/profile/api/games/'),
            apiFetch('/profile/api/game-passports/')
        ]);

        state.games = extractGames(responses[0]);
        state.passports = extractPassports(responses[1]);
    }

    async function refreshData() {
        renderSkeletons(3);
        await loadData();
        renderPlayerHub();
    }

    async function init() {
        if (state.initialized) return;

        const root = rootEl();
        if (!root) return;

        promoteModalsToBody();
        bindEvents();
        await refreshData();
        await handleOAuthReturnState();
        state.initialized = true;
    }

    function ensureInitialized() {
        if (state.initialized) {
            return Promise.resolve();
        }

        if (state.initPromise) {
            return state.initPromise;
        }

        state.initPromise = init()
            .catch(function (error) {
                showToast(error.message || 'Could not load Player Hub.', 'error');
            })
            .finally(function () {
                state.initPromise = null;
            });

        return state.initPromise;
    }

    window.openManualBuilderModal = function (slug) {
        ensureInitialized().then(function () {
            openIdModal(slug);
        });
    };

    window.gamePassports = {
        init: ensureInitialized,
        ensureInitialized: ensureInitialized,
        refresh: refreshData,
        getCurrentPassports: function () {
            return state.passports.slice();
        },
        getPassportLockState: getPassportLockState,
        showDeletionBlockedMessage: showDeletionBlockedMessage,
        initiateOTPDelete: initiateOTPDelete,
        confirmOTPDelete: confirmDisconnect,
        resendOTP: resendDisconnectCode,
        cancelOTPDelete: closeDisconnectModal
    };

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', function () {
            const root = rootEl();
            if (root && root.classList.contains('active')) {
                ensureInitialized();
            }
        });
    } else {
        const root = rootEl();
        if (root && root.classList.contains('active')) {
            ensureInitialized();
        }
    }
})();

// Universal OAuth return handler — fires unconditionally on every page load so
// toasts are shown even when the passports tab is not the active tab on arrival.
function checkAndShowOAuthStatus() {
    var params = new URLSearchParams(window.location.search);
    if (!params.has('oauth_status')) return;

    var status = params.get('oauth_status');
    var rawMsg = params.get('oauth_message') || '';
    var msg = rawMsg ? decodeURIComponent(rawMsg.replace(/\+/g, ' ')) : 'Operation completed';
    var toastType;
    if (status === 'failed' || status === 'error') {
        toastType = 'error';
    } else if (status === 'warning') {
        toastType = 'warning';
    } else {
        toastType = 'success';
    }

    // Poll until window.showToast is ready, THEN fire toast, THEN clean URL.
    var attempts = 0;
    var maxAttempts = 60; // 3 seconds at 50ms intervals
    var timer = setInterval(function () {
        attempts++;
        if (typeof window.showToast === 'function') {
            clearInterval(timer);
            window.showToast({ type: toastType, message: msg });
            // Clean URL only after the toast has been dispatched.
            var nextUrl = window.location.pathname + '?tab=passports';
            window.history.replaceState({}, document.title, nextUrl);
        } else if (attempts >= maxAttempts) {
            clearInterval(timer);
            // Fallback: clean URL anyway to prevent infinite stale params.
            var nextUrl = window.location.pathname + '?tab=passports';
            window.history.replaceState({}, document.title, nextUrl);
        }
    }, 50);
}

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', checkAndShowOAuthStatus);
} else {
    checkAndShowOAuthStatus();
}
