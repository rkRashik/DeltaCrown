/**
 * ═══════════════════════════════════════════════════════════
 * THE HUB — SPA State Engine
 * DeltaCrown Sprint 12
 *
 * Responsibilities:
 *  • Tab switching (zero full-page reloads)
 *  • API polling (state / announcements every N seconds)
 *  • Countdown timer (phase events)
 *  • Check-in action (POST)
 *  • Mobile sidebar toggle
 *  • Dynamic DOM updates from poll data
 * ═══════════════════════════════════════════════════════════
 */

const HubEngine = (() => {
  // ── Config ──────────────────────────────────────────────
  const POLL_STATE_INTERVAL   = 20_000;   // 20s
  const POLL_ANN_INTERVAL     = 15_000;   // 15s
  const POLL_STATE_INTERVAL_WS = 45_000;  // 45s when WS is healthy
  const POLL_ANN_INTERVAL_WS   = 60_000;  // 60s safety poll when WS is healthy
  const POLL_STATE_MIN_GAP    = 3_500;    // Burst guard for manual/WS-triggered polls
  const POLL_ANN_MIN_GAP      = 5_000;    // Burst guard for announcements
  const COUNTDOWN_TICK        = 1_000;    // 1s
  const BROKEN_AVATAR_CACHE_KEY = 'hub_broken_avatar_urls';
  const HUB_TABS = new Set([
    'overview', 'announcements', 'matches', 'squad', 'schedule',
    'bracket', 'standings', 'results-achievements', 'prizes', 'resources',
    'clips', 'participants', 'rulebook', 'support', 'lobby',
  ]);
  const TAB_ALIASES = {
    disputes: 'support',
    'support-disputes': 'support',
    'hub-tab-support': 'support',
    'share-clips': 'clips',
    results: 'results-achievements',
    rewards: 'results-achievements',
    'results-rewards': 'results-achievements',
    'hall-of-champions': 'results-achievements',
    hall: 'results-achievements',
  };
  const LOCKED_TABS_WHEN_UNVERIFIED = new Set([
    'matches',
    'lobby',
    'squad',
    'schedule',
    'bracket',
    'standings',
    'results-achievements',
    'prizes',
    'resources',
  ]);
  const PRE_MATCH_LOBBY_WINDOW_MINUTES = 30;
  const SIDEBAR_COLLAPSE_KEY = 'hub_sidebar_collapsed';
  const PARTICIPANTS_SORT_KEY = 'hub_participants_sort';
  const OUTCOME_DISMISS_KEY = 'hub_outcome_dismissed_v1';
  const GAME_LOGO_BASE_PATH = '/static/img/game_logos/svg/';
  const HUB_GAME_LOGO_MAP = {
    codm: 'call-of-duty-logo.svg',
    callofdutymobile: 'call-of-duty-logo.svg',
    callofduty: 'call-of-duty-logo.svg',
    codmobile: 'call-of-duty-logo.svg',
    mlbb: 'mobile-legends-bang-bang.svg',
    mobilelegends: 'mobile-legends-bang-bang.svg',
    mobilelegendsbangbang: 'mobile-legends-bang-bang.svg',
    fc26: 'fifa.svg',
    fifa: 'fifa.svg',
    eafc: 'fifa.svg',
    easportsfc: 'fifa.svg',
    easportsfc26: 'fifa.svg',
    efootball: 'Efootball.svg',
    pes: 'Efootball.svg',
    proevolutionsoccer: 'Efootball.svg',
    cs2: 'cs2.svg',
    csgo: 'cs2.svg',
    freefire: 'freefire.svg',
    ff: 'freefire.svg',
    pubg: 'pubg.svg',
    pubgm: 'pubg.svg',
    pubgmobile: 'pubg.svg',
    valorant: 'valorant.svg',
    dota2: 'dota2.svg',
    rocketleague: 'rocket-league.svg',
  };
  const DEFAULT_TIMEZONE = 'Asia/Dhaka';
  const DEFAULT_TIME_FORMAT = '12h';
  const OVERVIEW_BADGE_BASE_CLASS = 'hub-overview-action-badge';
  const OVERVIEW_BADGE_TONE_CLASS = {
    danger: 'danger',
    success: 'success',
    warning: 'warning',
    info: 'info',
  };
  const OVERVIEW_PRIMARY_BTN_BASE_CLASS = 'hub-overview-btn primary';
  const OVERVIEW_SECONDARY_BTN_CLASS = 'hub-overview-btn secondary';
  const OVERVIEW_TERTIARY_BTN_CLASS = 'hub-overview-btn tertiary';
  const OVERVIEW_FORM_PILL_CLASS = {
    win: 'hub-overview-form-pill win',
    loss: 'hub-overview-form-pill loss',
    draw: 'hub-overview-form-pill draw',
    muted: 'hub-overview-form-pill muted',
  };
  const OVERVIEW_ANN_ITEM_CLASS = 'hub-overview-ann-item grid grid-cols-[auto,1fr] gap-3 rounded-xl border border-white/10 px-3 py-3';
  const OVERVIEW_ANN_ITEM_LATEST_CLASS = 'ring-1 ring-cyan-300/35 bg-zinc-900/78';
  const OVERVIEW_ANN_ITEM_DEFAULT_CLASS = 'bg-zinc-950/55';
  const OVERVIEW_ANN_ICON_CLASS = {
    urgent: 'border-rose-300/50 bg-rose-500/15 text-rose-100',
    warning: 'border-amber-300/50 bg-amber-500/15 text-amber-100',
    success: 'border-emerald-300/50 bg-emerald-500/15 text-emerald-100',
    info: 'border-transparent bg-[color:var(--ol-surface-raised)] text-[color:var(--ol-saffron)]',
  };

  // ── State ───────────────────────────────────────────────
  let _shell       = null;
  let _currentTab  = null;
  let _pollStateId = null;
  let _latestOutcomeContext = null;
  let _pollAnnId   = null;
  let _countdownId = null;
  let _timePrefs = { timezone: DEFAULT_TIMEZONE, timeFormat: DEFAULT_TIME_FORMAT };
  let _timePrefsPromise = null;

  // Lazy-load caches (fetched once per session)
  let _resourcesCache    = null;
  let _bracketCache      = null;
  let _standingsCache    = null;
  let _matchesCache      = null;
  let _matchesCacheFetchedAt = 0;
  let _scheduleMatchesCache = null;
  let _scheduleMatchesFetchedAt = 0;
  const _SCHEDULE_CACHE_TTL_MS = 30000;
  let _participantsCache = null;
  let _participantsAll   = [];  // for search filtering
  let _participantsSort = 'joined_desc';
  let _supportTicketsLoaded = false;
  let _participantsPage = 1;
  let _participantsHasMore = false;
  const _participantsPageSize = 24;
  let _supportTicketsPage = 1;
  let _supportTicketsHasMore = false;
  const _supportTicketsPageSize = 20;
  let _openModalId = null;
  let _modalReturnFocusEl = null;
  let _mobileSidebarReturnFocusEl = null;
  let _announcementItems = [];
  let _announcementFilter = 'all';
  let _announcementSearch = '';
  let _announcementSearchTimer = null;
  let _announcementHasMore = false;
  let _announcementLastUpdatedAt = null;
  let _announcementLoading = false;
  let _announcementScrollTimer = null;
  let _statePollInFlight = false;
  let _statePollQueued = false;
  let _statePollFailCount = 0;
  let _lastStatePollStartedAt = 0;
  let _lastAnnouncementPollStartedAt = 0;
  let _lastPolledState = null;
  let _scheduleFilter = 'all';
  let _overviewMatchRefreshInFlight = false;
  let _overviewIntelViewMode = 'auto';
  let _rescheduleModalState = null;
  let _rescheduleModalBusy = false;

  // S27: WebSocket connection for real-time sync
  let _ws = null;
  let _wsReconnectTimer = null;
  let _wsReconnectAttempts = 0;
  let _wsPingId = null;
  let _wsConnected = false;
  let _resizeTimer = null;
  let _onKeyDown = null;
  let _onWindowResize = null;
  let _onHashChange = null;
  let _onPopState = null;
  let _onVisibilityChange = null;
  let _mobileLobbyAnnounced = false;
  let _onViewportScroll = null;
  let _onViewportTouchStart = null;
  let _onViewportPointerDown = null;
  let _mobileChromeIdleTimer = null;
  let _lastViewportScrollTop = 0;
  const WS_RECONNECT_MAX = 3;
  const WS_RECONNECT_BASE = 3000;  // 3s, doubles each retry
  const _brokenAvatarUrls = new Set();
  const _dismissedOutcomeKeys = new Set();
  let _latestOutcomeCommand = null;
  let _outcomeSharePayload = null;
  let _overviewGameBranding = null;
  let _heroFxAnimId = null;
  let _heroFxParticles = [];
  let _outcomeFxAnimId = null;
  let _outcomeFxParticles = [];

  function _isMobileViewport() {
    return window.matchMedia && window.matchMedia('(max-width: 1023px)').matches;
  }

  function _showMobileChrome({ keepDockVisible = false, immediate = false } = {}) {
    if (!_shell) return;
    if (immediate) {
      _shell.classList.add('hub-mobile-dock-snap');
      setTimeout(() => {
        if (_shell) _shell.classList.remove('hub-mobile-dock-snap');
      }, 110);
    }
    _shell.classList.remove('hub-mobile-chrome-hidden');
    if (keepDockVisible) {
      _shell.classList.remove('hub-mobile-dock-idle');
    }
  }

  function _scheduleMobileDockIdle() {
    if (!_shell || !_isMobileViewport()) return;
    if (_mobileChromeIdleTimer) clearTimeout(_mobileChromeIdleTimer);
    _mobileChromeIdleTimer = setTimeout(() => {
      _shell.classList.add('hub-mobile-dock-idle');
    }, 3000);
  }

  function _initMobileChromeGestures() {
    const viewport = document.getElementById('hub-viewport');
    if (!viewport || !_shell) return;

    _lastViewportScrollTop = viewport.scrollTop || 0;

    _onViewportScroll = () => {
      if (!_isMobileViewport()) return;

      const current = viewport.scrollTop || 0;
      const delta = current - _lastViewportScrollTop;

      if (delta > 6 && current > 16) {
        _shell.classList.add('hub-mobile-chrome-hidden');
        _shell.classList.remove('hub-mobile-dock-idle');
      } else if (delta < -4 || current <= 8) {
        _showMobileChrome({ keepDockVisible: true });
      }

      _lastViewportScrollTop = Math.max(0, current);
      _scheduleMobileDockIdle();
    };

    _onViewportTouchStart = () => {
      if (!_isMobileViewport()) return;
      _showMobileChrome({ keepDockVisible: true, immediate: true });
      _scheduleMobileDockIdle();
    };

    _onViewportPointerDown = () => {
      if (!_isMobileViewport()) return;
      _showMobileChrome({ keepDockVisible: true, immediate: true });
      _scheduleMobileDockIdle();
    };

    viewport.addEventListener('scroll', _onViewportScroll, { passive: true });
    viewport.addEventListener('touchstart', _onViewportTouchStart, { passive: true });
    viewport.addEventListener('pointerdown', _onViewportPointerDown, { passive: true });

    if (!_isMobileViewport()) {
      _shell.classList.remove('hub-mobile-chrome-hidden', 'hub-mobile-dock-idle');
      return;
    }

    _showMobileChrome({ keepDockVisible: true });
    _scheduleMobileDockIdle();
  }

  function _emitToast(type, message) {
    const safeType = String(type || 'info').toLowerCase();
    const safeMessage = (message == null) ? '' : String(message);
    if (!safeMessage) return;

    if (window.Toast && typeof window.Toast[safeType] === 'function') {
      window.Toast[safeType](safeMessage);
      return;
    }

    if (typeof window.showToast === 'function') {
      window.showToast({ type: safeType, message: safeMessage });
      return;
    }

    if (safeType === 'error' || safeType === 'warning') {
      console.warn(`[Hub] ${safeType}:`, safeMessage);
    }
  }

  function _buildHubApiPath(pathSuffix) {
    const slug = _shell?.dataset.slug;
    if (!slug || !pathSuffix) return '';
    return `/tournaments/${slug}/hub/api/${pathSuffix}`;
  }

  function _proposalEndpoint(matchId) {
    const id = String(matchId || '').trim();
    if (!id) return '';
    return _buildHubApiPath(`matches/${encodeURIComponent(id)}/reschedule/propose/`);
  }

  function _respondEndpoint(matchId) {
    const id = String(matchId || '').trim();
    if (!id) return '';
    return _buildHubApiPath(`matches/${encodeURIComponent(id)}/reschedule/respond/`);
  }

  function _normalizeTimeFormat(value) {
    const token = String(value || '').trim().toLowerCase();
    if (token === '24' || token === '24h') return '24h';
    return '12h';
  }

  function _normalizeTimezone(value) {
    const tz = String(value || '').trim();
    return tz || DEFAULT_TIMEZONE;
  }

  function _timeFormatOptions(options, includeTime = true) {
    const next = (options && typeof options === 'object') ? { ...options } : {};
    if (!next.timeZone) {
      next.timeZone = _timePrefs.timezone;
    }
    if (includeTime && next.hour12 === undefined && next.hourCycle === undefined) {
      next.hour12 = _timePrefs.timeFormat !== '24h';
    }
    return next;
  }

  function _formatDateTime(value, options) {
    const dt = value instanceof Date ? value : new Date(value);
    if (Number.isNaN(dt.getTime())) return '';
    return dt.toLocaleString([], _timeFormatOptions(options, true));
  }

  function _formatTime(value, options) {
    const dt = value instanceof Date ? value : new Date(value);
    if (Number.isNaN(dt.getTime())) return '';
    return dt.toLocaleTimeString([], _timeFormatOptions(options, true));
  }

  function _formatDate(value, options) {
    const dt = value instanceof Date ? value : new Date(value);
    if (Number.isNaN(dt.getTime())) return '';
    return dt.toLocaleDateString([], _timeFormatOptions(options, false));
  }

  function _loadTimePreferences() {
    if (_timePrefsPromise) return _timePrefsPromise;

    _timePrefsPromise = fetch('/me/settings/platform-global/', {
      credentials: 'same-origin',
      headers: {
        'X-Requested-With': 'XMLHttpRequest',
      },
    })
      .then(async (resp) => {
        if (!resp.ok) throw new Error(`settings_http_${resp.status}`);
        const payload = await resp.json().catch(() => ({}));
        const preferences = (payload && typeof payload === 'object' && payload.preferences)
          ? payload.preferences
          : {};
        _timePrefs = {
          timezone: _normalizeTimezone(preferences.timezone || preferences.timezone_pref),
          timeFormat: _normalizeTimeFormat(preferences.time_format),
        };
        return _timePrefs;
      })
      .catch(() => _timePrefs)
      .then((prefs) => {
        _updateAnnouncementSyncLabel();
        _rerenderMatchSurfacesFromCache();
        return prefs;
      });

    return _timePrefsPromise;
  }

  function _maybeDefaultToParticipantViewOnMobile() {
    if (!_shell || !_isMobileViewport()) return false;
    if (_shell.dataset.canToggleViewMode !== 'true') return false;
    if (_shell.dataset.isStaffView !== 'true') return false;

    const targetRaw = String(_shell.dataset.viewAsParticipantUrl || '').trim();
    if (!targetRaw) return false;

    try {
      const currentUrl = new URL(window.location.href);
      const targetUrl = new URL(targetRaw, window.location.origin);
      if (!targetUrl.hash && currentUrl.hash) {
        targetUrl.hash = currentUrl.hash;
      }
      if (targetUrl.href !== currentUrl.href) {
        window.location.replace(targetUrl.href);
        return true;
      }
    } catch (_err) {
      return false;
    }

    return false;
  }

  function _toDatetimeLocalValue(dateInput) {
    const dt = dateInput instanceof Date ? dateInput : new Date(dateInput);
    if (Number.isNaN(dt.getTime())) return '';
    const local = new Date(dt.getTime() - (dt.getTimezoneOffset() * 60000));
    return local.toISOString().slice(0, 16);
  }

  function _parseLocalDatetime(raw) {
    const value = String(raw || '').trim();
    if (!value) return null;
    const normalized = value.includes('T') ? value : value.replace(' ', 'T');
    const dt = new Date(normalized);
    if (Number.isNaN(dt.getTime())) return null;
    return dt;
  }

  function _formatRescheduleDatetimeLabel(raw) {
    const dt = raw ? new Date(raw) : null;
    if (!dt || Number.isNaN(dt.getTime())) {
      return 'a proposed time';
    }
    return _formatDateTime(dt, {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  }

  function _rescheduleErrorMessage(payload) {
    const code = String(payload?.error || '').trim();
    if (!code) return 'Unable to process the reschedule request right now.';

    if (code === 'participant_rescheduling_disabled') return 'Participant rescheduling is disabled for this tournament.';
    if (code === 'proposal_deadline_passed') return 'The proposal deadline for this match has already passed.';
    if (code === 'pending_request_exists') return 'A pending proposal already exists for this match.';
    if (code === 'pending_request_not_found') return 'No pending proposal was found for this match.';
    if (code === 'pending_request_expired') return 'This proposal expired before a response was submitted.';
    if (code === 'not_match_participant') return 'Only participants in this match can perform this action.';
    if (code === 'proposer_cannot_respond') return 'The proposing side cannot accept or reject its own request.';
    if (code === 'match_not_scheduled') return 'This match must be scheduled before a proposal can be sent.';
    if (code === 'invalid_datetime_format') return 'Use a valid date/time format (YYYY-MM-DDTHH:MM).';
    if (code === 'new_time_must_be_future') return 'Choose a future date/time for the new schedule.';
    if (code === 'new_time_must_differ') return 'Choose a different time from the current schedule.';
    if (code === 'reason_too_long') return 'Reason is too long. Keep it under 500 characters.';
    if (code === 'response_note_too_long') return 'Response note is too long. Keep it under 500 characters.';
    if (code.startsWith('cannot_reschedule_state:')) {
      return 'This match state no longer allows participant reschedule proposals.';
    }

    return code.replace(/_/g, ' ');
  }

  function _collectKnownMatches() {
    const fromMatches = [
      ...((_matchesCache && _matchesCache.active_matches) || []),
      ...((_matchesCache && _matchesCache.match_history) || []),
    ];
    const fromSchedule = [
      ...((_scheduleMatchesCache && _scheduleMatchesCache.active_matches) || []),
      ...((_scheduleMatchesCache && _scheduleMatchesCache.match_history) || []),
    ];
    return [...fromMatches, ...fromSchedule];
  }

  function _findMatchById(matchId) {
    const id = String(matchId || '').trim();
    if (!id) return null;
    const all = _collectKnownMatches();
    return all.find((m) => String(m?.id || '') === id) || null;
  }

  function _openMatchRoom(url) {
    const targetUrl = String(url || '').trim();
    if (!targetUrl) {
      _emitToast('warning', 'Lobby link is not available for this match yet.');
      return;
    }
    window.location.href = targetUrl;
  }

  function _invalidateMatchCaches() {
    _matchesCache = null;
    _scheduleMatchesCache = null; _scheduleMatchesFetchedAt = 0;
    _matchesCacheFetchedAt = 0;
  }

  async function _refreshMatchSurfaces() {
    _invalidateMatchCaches();

    try {
      await _fetchMatches();
    } catch (err) {
      console.warn('[HubEngine] Failed to refresh matches:', err?.message || err);
    }

    try {
      await _fetchScheduleMatches();
    } catch (err) {
      console.warn('[HubEngine] Failed to refresh schedule matches:', err?.message || err);
    }

    _refreshOverviewActionCard({ forceFetch: true, stateData: _lastPolledState });
  }

  function _mutateCachedMatch(matchId, mutator) {
    const normalizedId = String(matchId || '').trim();
    if (!normalizedId || typeof mutator !== 'function') return;

    const mutateCollection = (collection) => {
      if (!Array.isArray(collection)) return;
      collection.forEach((item) => {
        if (String(item?.id || '') === normalizedId) {
          mutator(item);
        }
      });
    };

    [_matchesCache, _scheduleMatchesCache].forEach((cache) => {
      if (!cache || typeof cache !== 'object') return;
      mutateCollection(cache.active_matches);
      mutateCollection(cache.match_history);
    });
  }

  function _rerenderMatchSurfacesFromCache() {
    if (_matchesCache) {
      _renderMatches(_matchesCache);
    } else {
      _renderOverviewActionCard(_scheduleMatchesCache || null, _lastPolledState);
    }

    if (_scheduleMatchesCache) {
      _renderScheduleMatches(_scheduleMatchesCache);
    }
  }

  // ── Init ────────────────────────────────────────────────
  function init() {
    _shell = document.getElementById('hub-shell');
    if (!_shell) return;

    _bindEventSharing();
    _loadBrokenAvatarUrlCache();
    _loadOutcomeDismissState();
    _mountOutcomeSpotlightToBody();
    _applyOverviewGameBranding();
    _startOverviewHeroFx();
    _hydrateOverviewAnnouncementTimesFromDom();
    _hydrateAnnouncementTimesFromDom('#hub-announcements-lifecycle-strip');
    _hydrateAnnouncementTimesFromDom('#hub-announcements-feed');

    const outcomeDismissBtn = document.getElementById('hub-overview-outcome-spotlight-dismiss');
    if (outcomeDismissBtn) {
      outcomeDismissBtn.addEventListener('click', _dismissOutcomeSpotlight);
    }
    const outcomeOverlay = document.getElementById('hub-overview-outcome-spotlight');
    if (outcomeOverlay) {
      outcomeOverlay.addEventListener('click', (event) => {
        if (event.target === outcomeOverlay) {
          _dismissOutcomeSpotlight();
        }
      });
    }

    const shareDismissBtn = document.getElementById('hub-overview-share-dismiss');
    const shareCopyBtn = document.getElementById('hub-overview-share-copy');
    const sharePostBtn = document.getElementById('hub-overview-share-post');
    const shareTriggerBtn = document.getElementById('hub-overview-outcome-spotlight-share-trigger');

    if (shareTriggerBtn) {
      shareTriggerBtn.setAttribute('aria-expanded', 'false');
      shareTriggerBtn.addEventListener('click', _openOutcomeShareModal);
    }

    if (shareDismissBtn) {
      shareDismissBtn.addEventListener('click', _dismissOutcomeShareModal);
    }
    if (shareCopyBtn) {
      shareCopyBtn.addEventListener('click', _copyOutcomeShareCaption);
    }
    if (sharePostBtn) {
      sharePostBtn.addEventListener('click', _submitOutcomeShare);
    }

    if (_maybeDefaultToParticipantViewOnMobile()) {
      return;
    }

    _loadTimePreferences();

    // Start countdown
    _startCountdown();
    _syncDrawCountdown();
    _bindFeedControls();
    _bindParticipantsControls();
    _bindScheduleControls();
    _bindResourcesQuickNav();
    _initDesktopSidebar();
    _initMobileChromeGestures();

    _scheduleFilter = _shell?.dataset.isStaffView === 'true' ? 'all' : 'my';
    _setScheduleFilter(_scheduleFilter, { rerender: false });
    _syncTournamentStatusUi(_shell?.dataset.tournamentStatus || '');
    _pollState()
      .finally(() => {
        _refreshOverviewActionCard({ forceFetch: true, stateData: _lastPolledState });
      });

    // Start polling (auto-pauses in background tab)
    _startPolling();

    // S27: Connect WebSocket for real-time updates
    _connectWebSocket();

    // Keyboard: Escape closes mobile sidebar + modals
    _onKeyDown = (e) => {
      if (e.key === 'Escape') {
        _dismissOutcomeShareModal();
        closeMobileSidebar();
        closeRescheduleModal();
        closeReportModal();
        closeAlertConfirmModal();
        closeAlertModal();
        closeContactModal();
        closeStatusModal();
        closeTicketModal();
        _dismissOutcomeSpotlight();
      }
    };
    document.addEventListener('keydown', _onKeyDown);

    // Retry actions for async error states.
    document.removeEventListener('click', _handleRetryButtonClick);
    document.addEventListener('click', _handleRetryButtonClick);

    // Redraw bracket connector lines on window resize
    _onWindowResize = () => {
      clearTimeout(_resizeTimer);
      _resizeTimer = setTimeout(_redrawBracketLines, 150);
      _startOverviewHeroFx();

      if (!_shell) return;

      if (_isMobileViewport()) {
        _showMobileChrome({ keepDockVisible: true });
        _scheduleMobileDockIdle();
        return;
      }

      _shell.classList.remove('hub-mobile-chrome-hidden', 'hub-mobile-dock-idle');
      if (_mobileChromeIdleTimer) {
        clearTimeout(_mobileChromeIdleTimer);
        _mobileChromeIdleTimer = null;
      }
    };
    window.addEventListener('resize', _onWindowResize);

    // Resolve and hydrate initial tab state from URL without causing extra history entries.
    const initialTab = _resolveInitialTab() || 'overview';
    switchTab(initialTab, {
      historyMode: 'replace',
      smoothScroll: false,
      announceLock: false,
    });

    _onHashChange = () => {
      const hashTab = _resolveInitialTab();
      if (hashTab && hashTab !== _currentTab) {
        switchTab(hashTab, {
          syncUrl: false,
          smoothScroll: false,
          announceLock: false,
        });
      }
    };
    window.addEventListener('hashchange', _onHashChange);

    _onPopState = () => {
      const tab = _resolveInitialTab() || 'overview';
      if (tab !== _currentTab) {
        switchTab(tab, {
          syncUrl: false,
          smoothScroll: false,
          announceLock: false,
        });
      }
    };
    window.addEventListener('popstate', _onPopState);

    _onVisibilityChange = () => {
      if (document.hidden) {
        _stopPolling();
        return;
      }
      _startPolling();
      _recoverCompetitionState();
    };
    document.addEventListener('visibilitychange', _onVisibilityChange);
    window.addEventListener('pageshow', _onCompetitionPageShow);
    window.addEventListener('online', _recoverCompetitionState);

    // Keep WS alive with periodic pings.
    if (_wsPingId) clearInterval(_wsPingId);
    _wsPingId = setInterval(() => {
      if (_ws && _ws.readyState === WebSocket.OPEN) {
        _ws.send(JSON.stringify({ type: 'ping' }));
      }
    }, 30000);
  }

  function _resolveInitialTab() {
    const hashTab = (window.location.hash || '').replace('#', '').trim().toLowerCase();
    const normalizedHash = _normalizeTab(hashTab);
    if (normalizedHash) return normalizedHash;

    try {
      const params = new URLSearchParams(window.location.search || '');
      const queryTab = (params.get('tab') || '').trim().toLowerCase();
      const normalizedQuery = _normalizeTab(queryTab);
      if (normalizedQuery) return normalizedQuery;
    } catch (e) {
      // ignore malformed query strings
    }

    return null;
  }

  function _normalizeTab(rawTab) {
    if (!rawTab) return null;
    if (HUB_TABS.has(rawTab)) return rawTab;
    return TAB_ALIASES[rawTab] || null;
  }

  function _syncUrlForTab(tabId, mode = 'push') {
    if (!window?.history || !window?.location) return;

    const url = new URL(window.location.href);
    const currentHash = (url.hash || '').replace('#', '').toLowerCase();
    if (currentHash === tabId) {
      return;
    }

    // Canonical URL source is hash only; keep query clean.
    url.searchParams.delete('tab');
    url.hash = tabId;

    const state = { ...(window.history.state || {}), hubTab: tabId };
    if (mode === 'replace') {
      window.history.replaceState(state, '', url.toString());
    } else {
      window.history.pushState(state, '', url.toString());
    }
  }

  // ──────────────────────────────────────────────────────────
  // Tab Switching
  // ──────────────────────────────────────────────────────────
  function switchTab(tabId, options = {}) {
    const {
      syncUrl = true,
      historyMode = 'push',
      smoothScroll = true,
      announceLock = true,
    } = options;

    const normalizedTab = _normalizeTab(tabId) || 'overview';

    const shouldLockTab = _isTabLocked(normalizedTab);
    if (normalizedTab === _currentTab) {
      _applyTabLockState(normalizedTab, { announce: false });
      if (syncUrl) _syncUrlForTab(normalizedTab, historyMode);
      document.dispatchEvent(new CustomEvent('hub:tab-activated', {
        detail: { tab: normalizedTab },
      }));
      return;
    }

    const target = document.getElementById('hub-tab-' + normalizedTab);
    if (!target) return;

    // Hide all tab contents
    document.querySelectorAll('.hub-tab-content').forEach(el => {
      el.classList.remove('active');
    });

    // Show target
    target.classList.add('active');

    // Update sidebar nav buttons (both desktop + mobile copies)
    document.querySelectorAll('.hub-nav-btn').forEach(btn => {
      const btnTab = btn.getAttribute('data-hub-tab');
      if (btnTab === normalizedTab) {
        btn.classList.add('active');
        btn.setAttribute('aria-current', 'page');
      } else {
        btn.classList.remove('active');
        btn.removeAttribute('aria-current');
      }
    });

    const inDock = Boolean(document.querySelector('.hub-app-dock [data-hub-tab].active'));
    document.getElementById('hub-mobile-more')?.classList.toggle('hub-more-current', !inDock);
    _currentTab = normalizedTab;
    _applyTabLockState(normalizedTab, {
      announce: shouldLockTab && announceLock,
    });

    if (normalizedTab !== 'overview') {
      _dismissOutcomeSpotlight({ persist: false });
      _dismissOutcomeShareModal();
    } else if (_latestOutcomeCommand) {
      _renderOutcomeExperience(_latestOutcomeCommand, _latestOutcomeContext || {});
    }

    if (syncUrl) {
      _syncUrlForTab(normalizedTab, historyMode);
    }

    // Scroll content to top
    const viewport = document.getElementById('hub-viewport');
    if (viewport) {
      const prefersReducedMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      viewport.scrollTo({ top: 0, behavior: (smoothScroll && !prefersReducedMotion) ? 'smooth' : 'auto' });
    }

    // Close mobile sidebar if open
    closeMobileSidebar();

    // Async data fetch for lazy tabs
    if (normalizedTab === 'resources' && !_resourcesCache) {
      _fetchResources();
    }
    if (normalizedTab === 'bracket' && !_bracketCache) {
      _fetchBracket();
    }
    if (normalizedTab === 'standings' && !_standingsCache) {
      _fetchStandings();
    }
    if (normalizedTab === 'matches') {
      const _matchStale = !_matchesCache || (Date.now() - _matchesCacheFetchedAt) > 30000;
      if (_matchStale) {
        _fetchMatches();
      } else {
        // Instant re-render from cache — no network roundtrip.
        _renderMatches(_matchesCache);
      }
      // Schedule section: TTL-guarded, reuses cache when fresh.
      _fetchScheduleMatches();
    }
    if (normalizedTab === 'participants' && !_participantsCache) {
      _fetchParticipants({ reset: true });
    }
    if (normalizedTab === 'lobby') {
      const _lobbyStale = !_matchesCache || (Date.now() - _matchesCacheFetchedAt) > 30000;
      if (_lobbyStale) {
        _fetchMatches();
      } else {
        _renderMobileLobby(_matchesCache);
      }
    }
    if (normalizedTab === 'standings' && !_participantsCache) {
      _fetchParticipants({ reset: true });
    }
    if (normalizedTab === 'support') {
      _initSupportForm();
      if (!_supportTicketsLoaded) {
        _fetchSupportTickets({ reset: true });
      }
    }
    // S27: Lazy-load match schedule for schedule tab
    if (normalizedTab === 'schedule') {
      _fetchScheduleMatches();
    }

    document.dispatchEvent(new CustomEvent('hub:tab-activated', {
      detail: { tab: normalizedTab },
    }));

    // Re-init lucide icons for dynamic content
    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  // ──────────────────────────────────────────────────────────
  // Mobile Sidebar
  // ──────────────────────────────────────────────────────────
  function openMobileSidebar() {
    const overlay = document.getElementById('hub-mobile-overlay');
    const sidebar = document.getElementById('hub-mobile-sidebar');
    _mobileSidebarReturnFocusEl = document.activeElement;
    if (overlay) overlay.classList.add('open');
    if (sidebar) sidebar.classList.add('open');
    if (sidebar) sidebar.setAttribute('aria-hidden', 'false');
    document.getElementById('hub-mobile-more')?.setAttribute('aria-expanded', 'true');
    document.body.classList.add('hub-mobile-nav-open');

    if (sidebar) {
      _attachModalFocusTrap(sidebar);
      const focusables = _getFocusableElements(sidebar);
      if (focusables.length) {
        focusables[0].focus();
      }
    }
  }

  function _getFocusableElements(container) {
    if (!container) return [];
    return Array.from(container.querySelectorAll(
      'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])'
    )).filter(el => {
      if (!el) return false;
      if (el.offsetParent === null && el !== document.activeElement) return false;
      return !el.hasAttribute('hidden');
    });
  }

  function _attachModalFocusTrap(modal) {
    if (!modal || modal._focusTrapBound) return;

    const handler = (e) => {
      if (e.key !== 'Tab') return;

      const focusables = _getFocusableElements(modal);
      if (!focusables.length) {
        e.preventDefault();
        modal.focus();
        return;
      }

      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };

    modal._focusTrapHandler = handler;
    modal.addEventListener('keydown', handler);
    modal._focusTrapBound = true;
  }

  function _detachModalFocusTrap(modal) {
    if (!modal || !modal._focusTrapBound || !modal._focusTrapHandler) return;
    modal.removeEventListener('keydown', modal._focusTrapHandler);
    delete modal._focusTrapHandler;
    modal._focusTrapBound = false;
  }

  function _openModal(modalId, labelId) {
    const modal = document.getElementById(modalId);
    if (!modal) return;

    if (_openModalId && _openModalId !== modalId) {
      _closeModal(_openModalId, false);
    }

    _openModalId = modalId;
    _modalReturnFocusEl = document.activeElement;

    modal.setAttribute('role', 'dialog');
    modal.setAttribute('aria-modal', 'true');
    if (labelId) {
      modal.setAttribute('aria-labelledby', labelId);
    } else {
      modal.removeAttribute('aria-labelledby');
    }
    modal.classList.remove('hidden');

    _attachModalFocusTrap(modal);

    const focusables = _getFocusableElements(modal);
    if (focusables.length) {
      focusables[0].focus();
    } else {
      modal.setAttribute('tabindex', '-1');
      modal.focus();
    }

    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  function _closeModal(modalId, restoreFocus = true) {
    const modal = document.getElementById(modalId);
    if (!modal) return;

    modal.classList.add('hidden');
    _detachModalFocusTrap(modal);

    if (_openModalId === modalId) {
      _openModalId = null;
    }

    if (restoreFocus && _modalReturnFocusEl && document.contains(_modalReturnFocusEl)) {
      _modalReturnFocusEl.focus();
    }
    if (restoreFocus) {
      _modalReturnFocusEl = null;
    }
  }

  function closeMobileSidebar() {
    const overlay = document.getElementById('hub-mobile-overlay');
    const sidebar = document.getElementById('hub-mobile-sidebar');
    if (overlay) overlay.classList.remove('open');
    if (sidebar) sidebar.classList.remove('open');
    if (sidebar) sidebar.setAttribute('aria-hidden', 'true');
    document.getElementById('hub-mobile-more')?.setAttribute('aria-expanded', 'false');
    document.body.classList.remove('hub-mobile-nav-open');

    if (sidebar) _detachModalFocusTrap(sidebar);
    if (_mobileSidebarReturnFocusEl && document.contains(_mobileSidebarReturnFocusEl)) {
      _mobileSidebarReturnFocusEl.focus();
    }
    _mobileSidebarReturnFocusEl = null;
  }

  // ──────────────────────────────────────────────────────────
  // Countdown Timer
  // ──────────────────────────────────────────────────────────
  function _bindEventSharing() {
    const controls = _shell.querySelector('[data-hub-sharing]');
    if (!controls) return;
    controls.addEventListener('keydown', (event) => {
      if (event.key !== 'Escape' || !controls.open) return;
      event.stopPropagation();
      controls.open = false;
      controls.querySelector('summary').focus();
    });
    const feedback = controls.querySelector('[data-hub-share-feedback]');
    const fallback = controls.querySelector('[data-hub-share-link]');
    controls.addEventListener('click', async (event) => {
      const button = event.target.closest('[data-hub-share]');
      if (!button || button.hidden) return;
      const url = button.dataset.hubShare;
      const title = _shell.dataset.tournamentName;
      feedback.textContent = '';
      fallback.hidden = true;
      try {
        if (navigator.share && (!navigator.canShare || navigator.canShare({ title, url }))) {
          await navigator.share({ title, url });
          return;
        }
      } catch (error) {
        if (error.name === 'AbortError') return;
      }
      try {
        await navigator.clipboard.writeText(url);
        feedback.textContent = button.hasAttribute('data-hub-invite') ? 'Registration link copied' : 'Tournament link copied';
      } catch {
        fallback.value = url;
        fallback.hidden = false;
        fallback.focus();
        fallback.select();
        feedback.textContent = 'Copy the selected link to share it.';
      }
    });
  }

  function _startCountdown() {
    const el = document.getElementById('hub-countdown');
    if (!el || el.hidden) return;

    const targetISO = el.getAttribute('data-target');
    if (!targetISO) return;

    const targetDate = new Date(targetISO);

    function tick() {
      const now  = new Date();
      const diff = targetDate - now;

      if (diff <= 0) {
        _setCountdown('00', '00', '00');
        clearInterval(_countdownId);
        _countdownId = null;
        // Trigger state refresh
        _pollState();
        return;
      }

      const totalSec = Math.floor(diff / 1000);
      const h = String(Math.floor(totalSec / 3600)).padStart(2, '0');
      const m = String(Math.floor((totalSec % 3600) / 60)).padStart(2, '0');
      const s = String(totalSec % 60).padStart(2, '0');
      _setCountdown(h, m, s);
    }

    _countdownId = setInterval(tick, COUNTDOWN_TICK);
    tick();
  }

  function _setCountdown(h, m, s) {
    const hEl = document.getElementById('hub-cd-hours');
    const mEl = document.getElementById('hub-cd-minutes');
    const sEl = document.getElementById('hub-cd-seconds');
    if (hEl) hEl.textContent = h;
    if (mEl) mEl.textContent = m;
    if (sEl) sEl.textContent = s;
  }

  // ──────────────────────────────────────────────────────────
  // Check-In Action
  // ──────────────────────────────────────────────────────────
  async function performCheckIn() {
    if (_isCriticalLocked()) {
      _showLockToast();
      return;
    }

    const url = _shell?.dataset.apiCheckin;
    if (!url) return;

    const checkInButtons = document.querySelectorAll(
      '#hub-checkin-btn, #hub-checkin-btn-lobby, #hub-overview-action-btn[data-hub-action="check_in"]'
    );

    // Disable buttons
    checkInButtons.forEach(btn => {
      btn.disabled = true;
      if (btn.id === 'hub-overview-action-btn') {
        btn.textContent = 'Checking in...';
      } else {
        btn.textContent = 'Checking in...';
      }
    });

    try {
      const resp = await fetch(url, {
        method: 'POST',
        headers: _csrfHeaders({
          'Content-Type': 'application/json',
        }),
        credentials: 'same-origin',
      });

      const data = await resp.json();

      if (data.success) {
        // Update buttons to "done" state
        checkInButtons.forEach(btn => {
          if (btn.id === 'hub-overview-action-btn') {
            btn.dataset.hubAction = 'checked_in';
            btn.textContent = 'Checked In';
          } else {
            btn.className = 'hub-checkin-btn done clip-slant w-full lg:w-auto flex items-center justify-center gap-3';
            btn.innerHTML = '<i data-lucide="check" class="w-5 h-5"></i> Checked In';
          }
          btn.disabled = true;
          btn.onclick = null;
        });

        // Update shell data attribute
        if (_shell) _shell.dataset.isCheckedIn = 'true';

        // Show toast if available
        _emitToast('success', 'Successfully checked in!');

        // Re-init icons
        if (typeof lucide !== 'undefined') lucide.createIcons();

        // Read the saved check-in even if the regular poll just ran.
        _pollState({ force: true });
      } else {
        const errMsg = data.error || 'Check-in failed. Please try again.';
        _emitToast('error', errMsg);
        // Re-enable buttons
        checkInButtons.forEach(btn => {
          btn.disabled = false;
          if (btn.id === 'hub-overview-action-btn') {
            btn.dataset.hubAction = 'check_in';
            btn.textContent = 'Check In Now';
          } else {
            btn.innerHTML = '<i data-lucide="check-circle" class="w-5 h-5"></i> Check In Now';
          }
        });
        if (typeof lucide !== 'undefined') lucide.createIcons();
      }
    } catch (err) {
      console.error('[HubEngine] Check-in error:', err);
      _emitToast('error', 'Network error. Please try again.');
      checkInButtons.forEach(btn => {
        btn.disabled = false;
        if (btn.id === 'hub-overview-action-btn') {
          btn.dataset.hubAction = 'check_in';
          btn.textContent = 'Check In Now';
        } else {
          btn.innerHTML = '<i data-lucide="check-circle" class="w-5 h-5"></i> Check In Now';
        }
      });
      if (typeof lucide !== 'undefined') lucide.createIcons();
    }
  }

  // ──────────────────────────────────────────────────────────
  // State Polling
  // ──────────────────────────────────────────────────────────
  function _startPolling() {
    // T3-3: Skip polling for terminal tournament states
    const initStatus = String(_shell?.dataset.tournamentStatus || '').toLowerCase();
    if (['completed', 'archived', 'cancelled'].includes(initStatus)) return;

    const stateInterval = _wsConnected ? POLL_STATE_INTERVAL_WS : POLL_STATE_INTERVAL;
    const annInterval = _wsConnected ? POLL_ANN_INTERVAL_WS : POLL_ANN_INTERVAL;

    if (!_pollStateId) {
      _pollStateId = setInterval(_pollState, stateInterval);
    }
    if (!_pollAnnId) {
      _pollAnnId = setInterval(_pollAnnouncements, annInterval);
    }
  }

  function _restartPolling() {
    _stopPolling();
    _startPolling();
  }

  function _stopPolling() {
    if (_pollStateId) {
      clearInterval(_pollStateId);
      _pollStateId = null;
    }
    if (_pollAnnId) {
      clearInterval(_pollAnnId);
      _pollAnnId = null;
    }
  }

  function _onCompetitionPageShow(event) {
    if (event.persisted) _recoverCompetitionState();
  }

  function _recoverCompetitionState() {
    _bracketCache = null;
    _standingsCache = null;
    _matchesCache = null;
    _matchesCacheFetchedAt = 0;
    _scheduleMatchesCache = null;
    _scheduleMatchesFetchedAt = 0;
    _pollState({ force: true });
    _pollAnnouncements({ force: true });
    _refreshActiveTab(['matches', 'schedule', 'standings', 'bracket']);
  }

  async function _pollState(options = {}) {
    const url = _shell?.dataset.apiState;
    if (!url) return;

    const force = Boolean(options && options.force);

    if (_statePollInFlight) {
      if (force) {
        _statePollQueued = true;
      }
      return;
    }

    const now = Date.now();
    if (!force && (now - _lastStatePollStartedAt) < POLL_STATE_MIN_GAP) {
      return;
    }

    _statePollInFlight = true;
    _lastStatePollStartedAt = now;

    try {
      const resp = await fetch(url, { credentials: 'same-origin', cache: 'no-store' });
      if (!resp.ok) return;
      const data = await resp.json();
      _lastPolledState = data;
      _statePollFailCount = 0;

      const command = data.command_center;
      if (_shell && command?.state_key) {
        const nextState = command.state_key;
        const nextMatch = String(command.match_id || '');
        if ((nextState !== _shell.dataset.commandState || nextMatch !== _shell.dataset.commandMatch)
            && command.show && ['check_in', 'ready', 'live', 'result_pending', 'reschedule_response', 'disputed'].includes(nextState)) {
          _announceLiveMessage(command.title);
        }
        _shell.dataset.commandState = nextState;
        _shell.dataset.commandMatch = nextMatch;
      }

      if (data.tournament_status) {
        _syncTournamentStatusUi(data.tournament_status, data.current_stage);
      }

      if (data.phase_event) {
        _updateOverviewPhaseEvent(data.phase_event);
      }


      // Update reg count
      const regEl = document.getElementById('hub-reg-count');
      if (regEl && data.reg_count !== undefined) {
        regEl.textContent = data.reg_count;
      }
      const progress = document.getElementById('hub-registration-progress');
      const capacity = document.getElementById('hub-capacity-label');
      const hasCapacity = ['registration_open', 'published'].includes(data.tournament_status) && data.capacity > 0;
      if (progress && data.capacity !== undefined) {
        progress.hidden = !hasCapacity;
        if (hasCapacity) {
          progress.max = data.capacity;
          progress.value = data.reg_count;
        }
      }
      if (capacity && data.capacity !== undefined) {
        capacity.hidden = !hasCapacity;
        capacity.textContent = hasCapacity ? ' / ' + data.capacity : '';
      }
      const invite = _shell?.querySelector('[data-hub-invite]');
      if (invite && typeof data.registration_open === 'boolean') {
        invite.hidden = !data.registration_open || data.tournament_status !== 'registration_open';
      }

      // Update user status label
      const statusEl = document.getElementById('hub-status-label');
      if (statusEl && data.user_status) {
        statusEl.textContent = data.user_status;
      }
      const overviewStatusEl = document.getElementById('hub-overview-status-label');
      if (overviewStatusEl && data.user_status) {
        overviewStatusEl.textContent = data.user_status;
      }

      // Update check-in state if it changed
      if (data.check_in) {
        const shellChecked = _shell?.dataset.isCheckedIn === 'true';
        if (data.check_in.is_checked_in && !shellChecked) {
          _shell.dataset.isCheckedIn = 'true';
          // Could trigger UI update here
        }
      }

      // Update countdown target if phase changed
      const cdEl = document.getElementById('hub-countdown');
      if (cdEl) {
        const eventTarget = data.phase_event?.target;
        const matchTarget = data.command_center?.show && data.command_center.countdown_target;
        if (eventTarget && eventTarget !== matchTarget) {
          const current = cdEl.getAttribute('data-target');
          cdEl.hidden = false;
          if (current !== eventTarget) {
            cdEl.setAttribute('data-target', eventTarget);
            // Restart countdown
            if (_countdownId) clearInterval(_countdownId);
            _startCountdown();
          }
        } else {
          cdEl.setAttribute('data-target', '');
          cdEl.hidden = true;
          _setCountdown('--', '--', '--');
          if (_countdownId) {
            clearInterval(_countdownId);
            _countdownId = null;
          }
        }
      }

      _renderOverviewActionCard(_matchesCache, data);

      const status = String(data.tournament_status || '').toLowerCase();
      const hasBackendCommand = Boolean(data.command_center && Object.prototype.hasOwnProperty.call(data.command_center, 'show'));
      const shouldRefreshOverviewMatch = ['live', 'check_in', 'registration_closed', 'registration_open'].includes(status)
        || !_matchesCache
        || hasBackendCommand;
      const isStale = !_matchesCache || (Date.now() - _matchesCacheFetchedAt) > 60000;
      if (shouldRefreshOverviewMatch && isStale) {
        _refreshOverviewActionCard({ forceFetch: true, stateData: data });
      }

    } catch (err) {
      _statePollFailCount++;
      console.warn('[HubEngine] State poll failed:', err.message);
      if (_statePollFailCount === 3 && typeof window.showToast === 'function') {
        window.showToast('Failed to sync hub data. Check your connection.', 'warning');
      }
    } finally {
      _statePollInFlight = false;
      if (_statePollQueued) {
        _statePollQueued = false;
        _pollState({ force: true });
      }
    }
  }

  // ──────────────────────────────────────────────────────────
  // Announcements Polling
  // ──────────────────────────────────────────────────────────
  async function _pollAnnouncements({ append = false, forceLimit = null, force = false } = {}) {
    const url = _shell?.dataset.apiAnnouncements;
    if (!url) return;
    if (_announcementLoading) return;

    if (!append && !force && (Date.now() - _lastAnnouncementPollStartedAt) < POLL_ANN_MIN_GAP) {
      return;
    }

    const currentCount = Array.isArray(_announcementItems) ? _announcementItems.length : 0;
    const offset = append ? currentCount : 0;
    const pageLimit = Number(forceLimit) > 0
      ? Number(forceLimit)
      : (_currentTab === 'announcements' ? 60 : 20);

    _announcementLoading = true;
    _lastAnnouncementPollStartedAt = Date.now();
    _toggleAnnouncementLoadMoreLoading(append, true);

    try {
      const requestUrl = new URL(url, window.location.origin);
      requestUrl.searchParams.set('limit', String(pageLimit));
      requestUrl.searchParams.set('offset', String(offset));

      const resp = await fetch(requestUrl.toString(), { credentials: 'same-origin' });
      if (!resp.ok) return;
      const data = await resp.json();

      const announcements = Array.isArray(data.announcements) ? data.announcements : [];
      const meta = data.meta || {};
      _announcementHasMore = Boolean(meta.has_more);

      if (append) {
        const existingIds = new Set(_announcementItems.map((item) => item.id));
        announcements.forEach((item) => {
          if (!existingIds.has(item.id)) {
            _announcementItems.push(item);
          }
        });
      } else {
        _announcementItems = announcements;
      }

      _announcementLastUpdatedAt = new Date();
      _updateAnnouncementSyncLabel();
      _toggleAnnouncementLoadMoreLoading(append, false);
      _renderAnnouncementsFeed(_announcementItems);

    } catch (err) {
      console.warn('[HubEngine] Announcements poll failed:', err.message);
    } finally {
      _announcementLoading = false;
      _toggleAnnouncementLoadMoreLoading(append, false);
    }
  }

  function _bindFeedControls() {
    const searchInput = document.getElementById('hub-ann-search');
    if (searchInput && searchInput.dataset.bound !== '1') {
      searchInput.dataset.bound = '1';
      searchInput.addEventListener('input', () => {
        clearTimeout(_announcementSearchTimer);
        _announcementSearchTimer = setTimeout(() => {
          _announcementSearch = (searchInput.value || '').trim().toLowerCase();
          _renderAnnouncementsFeed(_announcementItems);
        }, 160);
      });
    }

    const filters = document.getElementById('hub-ann-filters');
    if (filters && filters.dataset.bound !== '1') {
      filters.dataset.bound = '1';
      filters.querySelectorAll('[data-hub-feed-filter]').forEach((btn) => {
        btn.addEventListener('click', () => {
          _announcementFilter = btn.getAttribute('data-hub-feed-filter') || 'all';
          _renderAnnouncementsFeed(_announcementItems);
        });
      });
    }

    const feed = document.getElementById('hub-announcements-feed');
    if (feed && feed.dataset.boundScroll !== '1') {
      feed.dataset.boundScroll = '1';
      feed.addEventListener('scroll', () => {
        if (_currentTab !== 'announcements') return;
        if (_announcementLoading || !_announcementHasMore) return;

        clearTimeout(_announcementScrollTimer);
        _announcementScrollTimer = setTimeout(() => {
          const nearBottom = feed.scrollTop + feed.clientHeight >= (feed.scrollHeight - 140);
          if (nearBottom) {
            loadMoreAnnouncements();
          }
        }, 80);
      });
    }
  }

  function _updateAnnouncementSyncLabel() {
    const stamp = document.getElementById('hub-ann-last-sync');
    if (!stamp) return;
    if (!_announcementLastUpdatedAt) {
      stamp.textContent = 'Waiting for first sync';
      return;
    }
    stamp.textContent = `Synced ${_formatTime(_announcementLastUpdatedAt, { hour: '2-digit', minute: '2-digit' })}`;
  }

  function _toggleAnnouncementLoadMoreLoading(isLoadingMore, isLoading) {
    const btn = document.getElementById('hub-ann-load-more-btn');
    if (!btn) return;

    btn.disabled = isLoading;
    if (isLoading && isLoadingMore) {
      btn.textContent = 'Loading older updates...';
    } else {
      btn.textContent = 'Load Older';
    }
  }

  function loadMoreAnnouncements() {
    if (_announcementLoading || !_announcementHasMore) return;
    _pollAnnouncements({ append: true, forceLimit: 40 });
  }

  function refreshAnnouncements() {
    if (_announcementLoading) return;
    _pollAnnouncements({ append: false });
  }

  function _normalizeAnnouncementLegacyTime(rawLabel) {
    const text = String(rawLabel || '').trim();
    if (!text) return '';
    const lowered = text.toLowerCase();
    if (lowered === 'just now' || lowered === 'now' || lowered === 'moments ago') return 'Just now';
    return text
      .replace(/minutes?/i, 'min')
      .replace(/hours?/i, 'hr')
      .replace(/\s+/g, ' ')
      .trim();
  }

  function _formatAnnouncementRelativeTime(createdAt) {
    const dt = _toValidDate(createdAt);
    if (!dt) return '';

    const diffSeconds = Math.max(0, Math.floor((Date.now() - dt.getTime()) / 1000));
    if (diffSeconds < 60) return 'Just now';
    if (diffSeconds < 3600) return `${Math.max(1, Math.floor(diffSeconds / 60))} min ago`;
    if (diffSeconds < 86400) return `${Math.max(1, Math.floor(diffSeconds / 3600))} hr ago`;
    if (diffSeconds < 172800) return 'Yesterday';
    if (diffSeconds < 604800) return `${Math.max(2, Math.floor(diffSeconds / 86400))} days ago`;
    if (diffSeconds < 31536000) {
      return _formatDate(dt, { month: 'short', day: 'numeric' }) || '';
    }
    return _formatDate(dt, { year: 'numeric', month: 'short', day: 'numeric' }) || '';
  }

  function _announcementSortTimestamp(announcement) {
    const dt = _toValidDate(
      announcement?.created_at
      || announcement?.createdAt
      || announcement?.timestamp
      || null
    );
    return dt ? dt.getTime() : 0;
  }

  function _announcementSortNumericId(announcement) {
    const rawId = String(announcement?.id || '').trim();
    if (!rawId) return 0;

    const tail = rawId.includes('-') ? rawId.split('-').pop() : rawId;
    const parsed = Number.parseInt(String(tail || ''), 10);
    return Number.isFinite(parsed) ? parsed : 0;
  }

  function _sortAnnouncementsCanonical(items) {
    const source = Array.isArray(items) ? items.slice() : [];
    source.sort((a, b) => {
      const tsDiff = _announcementSortTimestamp(b) - _announcementSortTimestamp(a);
      if (tsDiff !== 0) return tsDiff;

      const idDiff = _announcementSortNumericId(b) - _announcementSortNumericId(a);
      if (idDiff !== 0) return idDiff;

      return String(b?.id || '').localeCompare(String(a?.id || ''));
    });
    return source;
  }

  function _resolveAnnouncementTimeLabel(announcement) {
    const ann = announcement || {};
    const createdAt = _toValidDate(ann.created_at || ann.createdAt || ann.timestamp || null);

    if (createdAt) {
      return _formatAnnouncementRelativeTime(createdAt);
    }
    return 'Time unavailable';
  }

  function _hydrateAnnouncementTimesFromDom(rootSelector) {
    const selector = String(rootSelector || '').trim();
    if (!selector) return;

    const rows = Array.from(document.querySelectorAll(`${selector} [data-ann-created-at]`));
    if (!rows.length) return;

    rows.forEach((node) => {
      const createdAt = node.getAttribute('data-ann-created-at') || '';
      node.textContent = _resolveAnnouncementTimeLabel({ created_at: createdAt });
    });
  }

  function _hydrateOverviewAnnouncementTimesFromDom() {
    _hydrateAnnouncementTimesFromDom('#hub-overview-announcements-feed');
  }

  function _initDesktopSidebar() {
    const shell = document.getElementById('hub-shell');
    if (!shell) return;

    const stored = localStorage.getItem(SIDEBAR_COLLAPSE_KEY);
    if (stored === '1') {
      shell.classList.add('hub-sidebar-collapsed');
    }

    document.querySelectorAll('.hub-sidebar-desktop .hub-nav-btn').forEach((btn) => {
      const labelEl = btn.querySelector('.hub-nav-label') || btn.querySelector('span');
      const label = (labelEl?.textContent || '').trim();
      if (label) {
        btn.setAttribute('data-nav-label', label);
      }
    });

    _syncSidebarToggleIcon();
  }

  function _syncSidebarToggleIcon() {
    const shell = document.getElementById('hub-shell');
    if (!shell) return;

    const collapsed = shell.classList.contains('hub-sidebar-collapsed');

    document.querySelectorAll('[data-hub-sidebar-toggle]').forEach((btn) => {
      const icon = btn.querySelector('i[data-lucide]');
      if (icon) {
        icon.setAttribute('data-lucide', collapsed ? 'panel-left-open' : 'panel-left-close');
      }
      btn.setAttribute('title', collapsed ? 'Expand Sidebar' : 'Collapse Sidebar');
    });

    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  function toggleDesktopSidebar() {
    const shell = document.getElementById('hub-shell');
    if (!shell) return;
    shell.classList.toggle('hub-sidebar-collapsed');
    const collapsed = shell.classList.contains('hub-sidebar-collapsed');
    localStorage.setItem(SIDEBAR_COLLAPSE_KEY, collapsed ? '1' : '0');
    _syncSidebarToggleIcon();
  }

  function openAnnouncementsPanel() {
    switchTab('announcements');
    requestAnimationFrame(() => {
      const feed = document.getElementById('hub-announcements-feed');
      if (!feed) return;
      feed.scrollIntoView({ behavior: 'smooth', block: 'start' });
      feed.classList.add('hub-ann-focus');
      setTimeout(() => feed.classList.remove('hub-ann-focus'), 1200);
    });
  }

  function _renderAnnouncementsFeed(items) {
      const feed = document.getElementById('hub-announcements-feed');

      const source = _sortAnnouncementsCanonical(items);
      const filtered = source.filter((ann) => {
        if (_announcementFilter === 'pinned' && !ann.is_pinned) return false;
        if (_announcementFilter === 'urgent' && String(ann.type || '').toLowerCase() !== 'urgent') return false;
        if (_announcementFilter === 'success' && String(ann.type || '').toLowerCase() !== 'success') return false;
        if (_announcementSearch) {
          const title = String(ann.title || '').toLowerCase();
          const message = String(ann.message || '').toLowerCase();
          if (!title.includes(_announcementSearch) && !message.includes(_announcementSearch)) return false;
        }
        return true;
      });

      const html = filtered.map((ann) => {
        const type = String(ann.type || 'info').toLowerCase();
        const timeLabel = _resolveAnnouncementTimeLabel(ann);

        return `
          <article class="hub-announcement-entry" data-urgent="${type === 'urgent'}">
            <header>
              ${ann.is_pinned ? '<span>Pinned</span>' : ''}
              ${type === 'urgent' ? '<strong>Urgent</strong>' : ''}
              <span data-ann-created-at="${_esc(ann.created_at || ann.createdAt || ann.timestamp || '')}">${_esc(timeLabel)}</span>
            </header>
            ${ann.title ? `<h3>${_esc(ann.title)}</h3>` : ''}
            <p>${_esc(ann.message)}</p>
          </article>`;
      }).join('');

      if (feed) {
        feed.innerHTML = html || '<div class="hub-announcement-empty py-6"><p>No announcements yet</p></div>';
      }

      _renderOverviewAnnouncements(source);

      // Update count
      const countEl = document.getElementById('hub-ann-count');
      if (countEl) {
        const n = filtered.length;
        const total = source.length;
        countEl.textContent = n === total
          ? `${n} update${n !== 1 ? 's' : ''}`
          : `${n}/${total} updates`;
      }

      const loadMoreWrap = document.getElementById('hub-ann-load-more-wrap');
      if (loadMoreWrap) {
        loadMoreWrap.classList.toggle('hidden', !_announcementHasMore);
        loadMoreWrap.classList.toggle('flex', _announcementHasMore);
      }

      const filters = document.getElementById('hub-ann-filters');
      if (filters) {
        filters.querySelectorAll('[data-hub-feed-filter]').forEach((btn) => {
          const f = btn.getAttribute('data-hub-feed-filter');
          const active = f === _announcementFilter || (f === 'all' && _announcementFilter === 'all');
          btn.classList.toggle('bg-white/10', active);
          btn.classList.toggle('text-white', active);
          btn.classList.toggle('font-bold', active);
          btn.classList.toggle('text-gray-500', !active);
          btn.classList.toggle('font-medium', !active);
        });
      }

      if (typeof lucide !== 'undefined') lucide.createIcons();
    }

  function _renderOverviewAnnouncements(items) {
      const feed = document.getElementById('hub-overview-announcements-feed');
      if (!feed) return;

      const source = _sortAnnouncementsCanonical(items).slice(0, 5);
      const html = source.map((ann, index) => {
        const type = String(ann?.type || 'info').toLowerCase();
        const iconClass = OVERVIEW_ANN_ICON_CLASS[type] || OVERVIEW_ANN_ICON_CLASS.info;
        const cardToneClass = index === 0 ? OVERVIEW_ANN_ITEM_LATEST_CLASS : OVERVIEW_ANN_ITEM_DEFAULT_CLASS;
        const timeLabel = _resolveAnnouncementTimeLabel(ann);
        return `
          <article class="${OVERVIEW_ANN_ITEM_CLASS} ${cardToneClass}">
            <div class="${iconClass} mt-0.5 inline-flex h-9 w-9 items-center justify-center rounded-lg border">
              <i data-lucide="${_esc(ann.icon || 'megaphone')}" class="w-3.5 h-3.5"></i>
            </div>
            <div class="flex-1 min-w-0">
              <div class="flex items-center justify-between gap-2">
                <p class="truncate text-sm font-semibold text-white">${_esc(ann.title || 'Announcement')}</p>
                <span class="shrink-0 text-xs text-zinc-500" data-ann-created-at="${_esc(ann.created_at || '')}">${_esc(timeLabel)}</span>
              </div>
              <p class="mt-1 text-xs leading-relaxed text-zinc-400">${_esc(ann.message || '')}</p>
            </div>
          </article>`;
      }).join('');

      feed.innerHTML = html || '<div class="flex flex-col items-center justify-center rounded-xl border border-white/8 bg-black/20 py-10 text-center"><i data-lucide="radio" class="mb-3 h-8 w-8 text-zinc-700"></i><p class="text-sm text-zinc-500">No announcements yet</p><p class="mt-1 text-xs text-zinc-600">Organizer updates will appear here.</p></div>';
  }

  // ──────────────────────────────────────────────────────────
  // Squad Management — Roster Slot Swaps
  // ──────────────────────────────────────────────────────────
  async function swapToSub(membershipId) {
    await _swapSlot(membershipId, 'SUBSTITUTE');
  }

  async function swapToStarter(membershipId) {
    await _swapSlot(membershipId, 'STARTER');
  }

  async function setCaptain(membershipId) {
    if (_isCriticalLocked()) {
      _showLockToast();
      return;
    }
    const url = _shell?.dataset.apiSquadSetCaptain;
    if (!url) {
      _showSquadToast('Captain change endpoint not configured.', true);
      return;
    }

    if (!window.confirm('Make this starter the Captain / IGL? The previous captain will no longer have that role.')) {
      return;
    }

    const card = document.querySelector(`[data-member-id="${membershipId}"]`);
    const btn = card?.querySelector('.squad-set-captain-btn');
    if (btn) {
      btn.classList.add('loading');
      btn.disabled = true;
    }

    try {
      const resp = await fetch(url, {
        method: 'POST',
        headers: _csrfHeaders({ 'Content-Type': 'application/json' }),
        credentials: 'same-origin',
        body: JSON.stringify({ membership_id: membershipId }),
      });
      const data = await resp.json();
      if (data && data.success) {
        _showSquadToast(`${data.display_name} is now Captain / IGL`);
        _refreshSquadTab();
      } else {
        _showSquadToast((data && data.error) || 'Captain change failed', true);
        if (btn) {
          btn.classList.remove('loading');
          btn.disabled = false;
        }
      }
    } catch (err) {
      console.error('[HubEngine] setCaptain error:', err);
      _showSquadToast('Network error. Please try again.', true);
      if (btn) {
        btn.classList.remove('loading');
        btn.disabled = false;
      }
    }
  }

  async function _swapSlot(membershipId, newSlot) {
    if (_isCriticalLocked()) {
      _showLockToast();
      return;
    }

    const url = _shell?.dataset.apiSquad;
    if (!url) return;

    // Find and disable the button
    const card = document.querySelector(`[data-member-id="${membershipId}"]`);
    const btn = card?.querySelector('.squad-swap-btn');
    if (btn) {
      btn.classList.add('loading');
      btn.disabled = true;
    }

    try {
      const resp = await fetch(url, {
        method: 'POST',
        headers: _csrfHeaders({
          'Content-Type': 'application/json',
        }),
        credentials: 'same-origin',
        body: JSON.stringify({
          membership_id: membershipId,
          new_slot: newSlot,
        }),
      });

      const data = await resp.json();

      if (data.success) {
        _showSquadToast(`${data.display_name} moved to ${newSlot.toLowerCase()}`);
        _refreshSquadTab();
      } else {
        _showSquadToast(data.error || 'Swap failed', true);
        if (btn) {
          btn.classList.remove('loading');
          btn.disabled = false;
        }
      }
    } catch (err) {
      console.error('[HubEngine] Squad swap error:', err);
      _showSquadToast('Network error. Please try again.', true);
      if (btn) {
        btn.classList.remove('loading');
        btn.disabled = false;
      }
    }
  }

  async function _refreshSquadTab() {
    const squadTab = document.getElementById('hub-tab-squad');
    if (!squadTab) return;
    try {
      const url = new URL(window.location.href);
      url.hash = 'squad';
      const resp = await fetch(url.toString(), { credentials: 'same-origin' });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const html = await resp.text();
      const parser = new DOMParser();
      const doc = parser.parseFromString(html, 'text/html');
      const freshSquadTab = doc.getElementById('hub-tab-squad');
      if (!freshSquadTab) return;
      squadTab.innerHTML = freshSquadTab.innerHTML;
      if (typeof lucide !== 'undefined') lucide.createIcons();
    } catch (err) {
      console.warn('[HubEngine] Squad tab refresh failed:', err.message);
      _showSquadToast('Roster updated. Refresh the page if you do not see changes.', true);
    }
  }

  function _showSquadToast(message, isError = false) {
    const toast = document.getElementById('squad-toast');
    const msgEl = document.getElementById('squad-toast-msg');
    if (!toast || !msgEl) {
      // Fallback to global toast
      _emitToast(isError ? 'error' : 'success', message);
      return;
    }

    msgEl.textContent = message;
    const inner = toast.querySelector('div');
    if (inner) {
      if (isError) {
        inner.className = 'px-6 py-3 rounded-xl bg-[#f0857b]/10 border border-[#f0857b]/20 backdrop-blur-xl shadow-2xl flex items-center gap-3';
      } else {
        inner.className = 'px-6 py-3 rounded-xl bg-[#7fd3a0]/10 border border-[#7fd3a0]/20 backdrop-blur-xl shadow-2xl flex items-center gap-3';
      }
    }

    toast.classList.remove('hidden');
    setTimeout(() => toast.classList.add('hidden'), 3000);
    _announceLiveMessage(message, isError ? 'assertive' : 'polite');
  }

  async function copyReminder(text) {
    const message = String(text || '').trim();
    if (!message) {
      _emitToast('warning', 'Nothing to copy.');
      return;
    }

    try {
      if (navigator?.clipboard?.writeText) {
        await navigator.clipboard.writeText(message);
      } else {
        const helper = document.createElement('textarea');
        helper.value = message;
        helper.style.position = 'fixed';
        helper.style.left = '-9999px';
        document.body.appendChild(helper);
        helper.focus();
        helper.select();
        document.execCommand('copy');
        document.body.removeChild(helper);
      }
      _emitToast('success', 'Reminder copied.');
    } catch (_err) {
      _emitToast('warning', 'Copy failed. Select the text manually.');
    }
  }

  async function pingMissingIds(userId) {
    if (_isCriticalLocked()) {
      _showLockToast();
      return;
    }

    const url = _shell?.dataset.apiSquadPing;
    if (!url) {
      _emitToast('warning', 'Ping endpoint is not available.');
      return;
    }

    const payload = {};
    if (userId) {
      payload.user_id = userId;
    }

    try {
      const resp = await fetch(url, {
        method: 'POST',
        headers: _csrfHeaders({
          'Content-Type': 'application/json',
        }),
        credentials: 'same-origin',
        body: JSON.stringify(payload),
      });

      const data = await resp.json().catch(() => ({}));
      if (resp.ok && data.success) {
        const sent = Number(data.sent_count || 0);
        let message = data.message || '';
        if (!message) {
          if (userId) {
            message = sent > 0 ? 'Alert sent to player.' : 'No missing Game ID for this player.';
          } else {
            message = sent > 0
              ? `Ping sent to ${sent} player${sent === 1 ? '' : 's'}.`
              : 'No missing Game IDs found.';
          }
        }
        _showSquadToast(message);
      } else {
        _showSquadToast(data.error || 'Failed to notify missing players.', true);
      }
    } catch (err) {
      console.error('[HubEngine] Missing ID ping error:', err);
      _showSquadToast('Network error. Please try again.', true);
    }
  }

  // ──────────────────────────────────────────────────────────
  // Bracket Zoom Controls
  // ──────────────────────────────────────────────────────────
  let _bracketScale = 1;

  function _redrawBracketLines() {
    const tree = document.getElementById('hub-bracket-tree');
    if (!tree) return;
    requestAnimationFrame(() => {
      if (window.DCBracketRenderer && typeof window.DCBracketRenderer.redraw === 'function') {
        window.DCBracketRenderer.redraw(tree);
        return;
      }
      tree.querySelectorAll('.bk-section').forEach(sec => _drawBracketConnectors(sec));
    });
  }

  function bracketZoom(dir) {
    const tree = document.getElementById('hub-bracket-tree');
    if (!tree) return;
    _bracketScale = Math.max(0.3, Math.min(2, _bracketScale + dir * 0.2));
    if (typeof tree.__dcBracketZoom === 'function') {
      tree.__dcBracketZoom(_bracketScale);
      return;
    }
    tree.style.transform = `scale(${_bracketScale})`;
    _redrawBracketLines();
  }

  function bracketFit() {
    const tree = document.getElementById('hub-bracket-tree');
    if (!tree || !window.DCBracketRenderer) return;
    _bracketScale = window.DCBracketRenderer.fit(tree) || 1;
  }

  function bracketReset() {
    const tree = document.getElementById('hub-bracket-tree');
    if (!tree) return;
    _bracketScale = 1;
    if (typeof tree.__dcBracketZoom === 'function') {
      tree.__dcBracketZoom(1);
      return;
    }
    tree.style.transform = 'scale(1)';
    _redrawBracketLines();
  }

  // ── Prize Claim Modal ──
  function _claimModalHtml() {
    return `
      <div class="w-full max-w-2xl mx-4 rounded-2xl hub-glass border border-white/10 p-6 space-y-5 shadow-2xl max-h-[90vh] overflow-y-auto custom-scrollbar">
        <div class="flex items-center justify-between">
          <div>
            <p class="text-xs font-black text-[color:var(--ol-saffron)]">Manual payout required</p>
            <h3 id="prize-claim-title" class="text-lg font-black text-white">Claim Prize</h3>
          </div>
          <button type="button" data-claim-close class="p-1.5 rounded-lg hover:bg-white/10 text-gray-400 hover:text-white transition" aria-label="Close prize claim"><i data-lucide="x" class="w-5 h-5"></i></button>
        </div>
        <div id="claim-modal-prize-info" class="p-4 rounded-xl bg-[#FFB800]/5 border border-[#FFB800]/20">
          <p class="text-xs text-gray-400">Prize Amount</p>
          <p id="claim-modal-amount" class="text-2xl font-black text-[#FFB800]">-</p>
          <p id="claim-modal-placement" class="text-xs text-gray-500 mt-1"></p>
        </div>
        <div class="p-4 rounded-xl bg-white/[0.03] border border-white/10">
          <p class="text-xs font-bold text-white">Organizer review</p>
          <p class="text-xs text-gray-400 mt-1">Submit accurate payout or courier details. No automated payout is triggered; the organizer reviews and pays manually.</p>
        </div>
        <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label for="claim-payout-method" class="block text-xs font-bold text-gray-400 mb-2">Payout Method</label>
            <select id="claim-payout-method" class="w-full bg-black/50 border border-white/10 rounded-xl px-4 py-3 text-sm text-white focus:border-white/15 focus:outline-none transition">
              <option value="bkash">bKash</option>
              <option value="nagad">Nagad</option>
              <option value="rocket">Rocket</option>
              <option value="bank">Bank Transfer</option>
              <option value="other">Other</option>
            </select>
          </div>
          <div>
            <label for="claim-payout-number" class="block text-xs font-bold text-gray-400 mb-2">Number / Account</label>
            <input id="claim-payout-number" type="text" inputmode="text" placeholder="e.g. 017XXXXXXXX or account no." class="w-full bg-black/50 border border-white/10 rounded-xl px-4 py-3 text-sm text-white placeholder-gray-600 focus:border-white/15 focus:outline-none transition">
          </div>
          <div>
            <label for="claim-account-name" class="block text-xs font-bold text-gray-400 mb-2">Account Name</label>
            <input id="claim-account-name" type="text" placeholder="Name on wallet/account" class="w-full bg-black/50 border border-white/10 rounded-xl px-4 py-3 text-sm text-white placeholder-gray-600 focus:border-white/15 focus:outline-none transition">
          </div>
          <div>
            <label for="claim-payout-note" class="block text-xs font-bold text-gray-400 mb-2">Payout Note</label>
            <input id="claim-payout-note" type="text" placeholder="Optional payment instructions" class="w-full bg-black/50 border border-white/10 rounded-xl px-4 py-3 text-sm text-white placeholder-gray-600 focus:border-white/15 focus:outline-none transition">
          </div>
        </div>
        <div class="rounded-xl border border-white/10 bg-black/25 p-4">
          <label class="flex items-center gap-3 text-xs font-bold text-gray-300"><input id="claim-needs-courier" type="checkbox" class="rounded border-white/20 bg-black/60 text-[color:var(--ol-saffron)] focus:ring-[#E2B761]/40"> Physical prize / courier delivery needed</label>
          <div id="claim-courier-fields" class="hidden mt-4 grid grid-cols-1 md:grid-cols-2 gap-4">
            <input id="claim-courier-full-name" type="text" placeholder="Full name" class="bg-black/50 border border-white/10 rounded-xl px-4 py-3 text-sm text-white placeholder-gray-600 focus:border-white/15 focus:outline-none transition">
            <input id="claim-courier-phone" type="text" placeholder="Phone" class="bg-black/50 border border-white/10 rounded-xl px-4 py-3 text-sm text-white placeholder-gray-600 focus:border-white/15 focus:outline-none transition">
            <input id="claim-courier-district" type="text" placeholder="District" class="bg-black/50 border border-white/10 rounded-xl px-4 py-3 text-sm text-white placeholder-gray-600 focus:border-white/15 focus:outline-none transition">
            <input id="claim-courier-notes" type="text" placeholder="Courier notes" class="bg-black/50 border border-white/10 rounded-xl px-4 py-3 text-sm text-white placeholder-gray-600 focus:border-white/15 focus:outline-none transition">
            <textarea id="claim-courier-address" rows="3" placeholder="Full address" class="md:col-span-2 bg-black/50 border border-white/10 rounded-xl px-4 py-3 text-sm text-white placeholder-gray-600 focus:border-white/15 focus:outline-none transition resize-none"></textarea>
          </div>
        </div>
        <input type="hidden" id="claim-transaction-id" value="">
        <button id="claim-submit-btn" type="button" data-claim-submit class="w-full py-3 rounded-xl bg-[#FFB800] hover:bg-[#FFC933] text-black font-black text-sm transition-all ">Submit Claim</button>
        <button type="button" data-claim-contact class="w-full py-2.5 rounded-xl bg-white/5 hover:bg-white/10 border border-white/10 text-gray-300 font-bold text-xs transition">Contact Organizer</button>
        <p id="claim-error" class="hidden text-xs text-[#f0857b] text-center"></p>
        <p id="claim-success" class="hidden text-xs text-[#7fd3a0] text-center"></p>
      </div>`;
  }

  function _bindPrizeClaimModal(modal) {
    modal.addEventListener('click', (event) => {
      if (event.target === modal || event.target.closest('[data-claim-close]')) closePrizeModal();
      if (event.target.closest('[data-claim-submit]')) submitPrizeClaim();
      if (event.target.closest('[data-claim-contact]')) showContactModal();
    });
    modal.addEventListener('change', (event) => {
      if (event.target && event.target.id === 'claim-needs-courier') _onCourierToggle();
      if (event.target && event.target.id === 'claim-payout-method') _onPayoutMethodChange();
    });
    modal.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        closePrizeModal();
      }
    });
  }

  function _ensurePrizeClaimModal() {
    const existing = document.getElementById('prize-claim-modal');
    if (existing) return existing;

    const modal = document.createElement('div');
    modal.id = 'prize-claim-modal';
    modal.className = 'hidden fixed inset-0 z-[200] flex items-center justify-center bg-black/70 backdrop-blur-sm p-4';
    modal.innerHTML = _claimModalHtml();
    document.body.appendChild(modal);
    _bindPrizeClaimModal(modal);
    return modal;
  }

  function openPrizeModal(txId, amount, placement) {
    if (_isCriticalLocked()) {
      _showLockToast();
      return;
    }

    _ensurePrizeClaimModal();

    const txEl = document.getElementById('claim-transaction-id');
    const amountEl = document.getElementById('claim-modal-amount');
    const placementEl = document.getElementById('claim-modal-placement');
    const errEl = document.getElementById('claim-error');
    const okEl = document.getElementById('claim-success');
    const btn = document.getElementById('claim-submit-btn');
    const destEl = document.getElementById('claim-payout-destination');
    const numberEl = document.getElementById('claim-payout-number');
    const nameEl = document.getElementById('claim-account-name');
    const noteEl = document.getElementById('claim-payout-note');
    const courierToggle = document.getElementById('claim-needs-courier');

    if (!txEl || !amountEl || !placementEl || !btn) {
      _announceLiveMessage('Prize claim panel is unavailable. Refresh and try again.', 'assertive');
      return;
    }

    txEl.value = txId || '';
    amountEl.textContent = amount || '-';
    placementEl.textContent = placement || '';
    if (destEl) destEl.value = '';
    if (numberEl) numberEl.value = '';
    if (nameEl) nameEl.value = '';
    if (noteEl) noteEl.value = '';
    if (courierToggle) courierToggle.checked = false;
    ['claim-courier-full-name', 'claim-courier-phone', 'claim-courier-address', 'claim-courier-district', 'claim-courier-notes'].forEach((id) => {
      const input = document.getElementById(id);
      if (input) input.value = '';
    });
    if (errEl) errEl.classList.add('hidden');
    if (okEl) okEl.classList.add('hidden');
    btn.disabled = false;
    btn.textContent = 'Submit Claim';

    // Show/hide destination field based on method
    _onPayoutMethodChange();
    _onCourierToggle();
    const select = document.getElementById('claim-payout-method');
    if (select) {
      select.removeEventListener('change', _onPayoutMethodChange);
      select.addEventListener('change', _onPayoutMethodChange);
    }

    _openModal('prize-claim-modal', 'prize-claim-title');
  }

  function closePrizeModal() {
    _closeModal('prize-claim-modal');
  }

  function _onPayoutMethodChange() {
    const method = document.getElementById('claim-payout-method')?.value;
    const numberEl = document.getElementById('claim-payout-number');
    if (numberEl) {
      if (method === 'bank') numberEl.placeholder = 'Bank account number';
      else if (method === 'other') numberEl.placeholder = 'Payment handle, number, or account';
      else numberEl.placeholder = 'e.g. 017XXXXXXXX';
    }
  }

  function _onCourierToggle() {
    const enabled = document.getElementById('claim-needs-courier')?.checked;
    const fields = document.getElementById('claim-courier-fields');
    if (fields) fields.classList.toggle('hidden', !enabled);
  }

  async function submitPrizeClaim() {
    if (_isCriticalLocked()) {
      _showLockToast();
      return;
    }

    const url = _shell?.dataset.apiPrizeClaim;
    if (!url) return;

    _ensurePrizeClaimModal();

    const txId = document.getElementById('claim-transaction-id')?.value;
    const method = document.getElementById('claim-payout-method')?.value;
    const payoutNumber = document.getElementById('claim-payout-number')?.value.trim() || '';
    const accountName = document.getElementById('claim-account-name')?.value.trim() || '';
    const payoutNote = document.getElementById('claim-payout-note')?.value.trim() || '';
    const needsCourier = !!document.getElementById('claim-needs-courier')?.checked;
    const courier = {
      full_name: document.getElementById('claim-courier-full-name')?.value.trim() || '',
      phone: document.getElementById('claim-courier-phone')?.value.trim() || '',
      address: document.getElementById('claim-courier-address')?.value.trim() || '',
      district: document.getElementById('claim-courier-district')?.value.trim() || '',
      notes: document.getElementById('claim-courier-notes')?.value.trim() || '',
    };
    const btn = document.getElementById('claim-submit-btn');
    const errEl = document.getElementById('claim-error');
    const okEl = document.getElementById('claim-success');

    if (!txId || !method || !btn || !errEl || !okEl) {
      _announceLiveMessage('Prize claim details are missing. Refresh and try again.', 'assertive');
      return;
    }
    if (['bkash', 'nagad', 'rocket'].includes(method) && !payoutNumber) {
      errEl.textContent = 'Enter your payout wallet number.';
      errEl.classList.remove('hidden');
      return;
    }
    if (method === 'bank' && (!payoutNumber || !accountName)) {
      errEl.textContent = 'Enter bank account number and account name.';
      errEl.classList.remove('hidden');
      return;
    }
    if (needsCourier && (!courier.full_name || !courier.phone || !courier.address || !courier.district)) {
      errEl.textContent = 'Enter full courier name, phone, address, and district.';
      errEl.classList.remove('hidden');
      return;
    }

    btn.disabled = true;
    btn.textContent = 'Submitting...';
    errEl.classList.add('hidden');
    okEl.classList.add('hidden');

    try {
      const resp = await fetch(url, {
        method: 'POST',
        headers: _csrfHeaders({
          'Content-Type': 'application/json',
        }),
        credentials: 'same-origin',
        body: JSON.stringify({
          transaction_id: parseInt(txId),
          payout_method: method,
          payout_destination: payoutNumber,
          claim_details: {
            payout_number: payoutNumber,
            account_name: accountName,
            payout_note: payoutNote,
            courier: needsCourier ? courier : {},
          },
        }),
      });

      const data = await resp.json();

      if (data.success) {
        okEl.textContent = data.message || 'Prize claim submitted. Organizer review and manual payout are required.';
        okEl.classList.remove('hidden');
        btn.textContent = 'Claim submitted';
        setTimeout(() => {
          closePrizeModal();
          document.dispatchEvent(new CustomEvent('hub:prize-claim-updated', {
            detail: { transactionId: txId, status: data.status || 'pending' },
          }));
        }, 1500);
      } else {
        errEl.textContent = data.error || 'Failed to claim prize.';
        errEl.classList.remove('hidden');
        btn.disabled = false;
        btn.textContent = 'Submit Claim';
      }
    } catch (err) {
      console.error('[HubEngine] Prize claim error:', err);
      errEl.textContent = 'Network error. Please try again.';
      errEl.classList.remove('hidden');
      btn.disabled = false;
      btn.textContent = 'Submit Claim';
    }
  }

  // ──────────────────────────────────────────────────────────
  // Resources Tab — Async Fetch & Render
  // ──────────────────────────────────────────────────────────
  async function _fetchResources() {
    const url = _shell?.dataset.apiResources;
    if (!url) return;

    const rulesContent = document.getElementById('rules-content');
    const socialSection = document.getElementById('resources-social-section');
    const sponsorsSection = document.getElementById('resources-sponsors-section');
    const emptyState = document.getElementById('resources-empty-state');
    if (rulesContent) rulesContent.classList.add('hidden');
    if (socialSection) socialSection.classList.add('hidden');
    if (sponsorsSection) sponsorsSection.classList.add('hidden');
    if (emptyState) emptyState.classList.add('hidden');
    _show('rules-skeleton');

    try {
      const resp = await fetch(url, { credentials: 'same-origin' });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      _resourcesCache = data;
      _renderResources(data);
    } catch (err) {
      console.warn('[HubEngine] Resources fetch failed:', err.message);
      _hide('rules-skeleton');
      _setResourcesEmptyState('Could not load resources right now.', 'Please check your network and try again.', true);
    }
  }

  function _setResourcesEmptyState(title, subtitle, canRetry) {
    const titleEl = document.getElementById('resources-empty-title');
    const subtitleEl = document.getElementById('resources-empty-subtitle');
    const retryBtn = document.getElementById('resources-empty-retry');

    if (titleEl) titleEl.textContent = title || 'No resources available yet';
    if (subtitleEl) subtitleEl.textContent = subtitle || 'The organizer has not published any resources yet.';
    if (retryBtn) {
      retryBtn.classList.toggle('hidden', !canRetry);
      retryBtn.onclick = canRetry ? _fetchResources : null;
    }

    _show('resources-empty-state');
  }

  function _renderResources(data) {
    _hide('rules-skeleton');

    const hasRules = data.rules?.text || data.rules?.pdf_url;
    const hasSocial = data.social_links && data.social_links.length > 0;
    const hasSponsors = data.sponsors && data.sponsors.length > 0;
    const hasContact = !!(data.contact_email || data.contact_phone);
    const hasSupportInfo = !!data.support_info;

    if (!hasRules && !hasSocial && !hasSponsors && !hasContact && !hasSupportInfo) {
      _syncResourcesQuickNav({ hasRules: false, hasSocial: false, hasSponsors: false });
      _setResourcesEmptyState(
        'No resources available yet',
        'The organizer has not published any resources for this tournament yet.',
        false,
      );
      return;
    }

    _syncResourcesQuickNav({
      hasRules: Boolean(hasRules),
      hasSocial: Boolean(hasSocial || hasContact || hasSupportInfo),
      hasSponsors: Boolean(hasSponsors),
    });

    // ── Rules ──
    if (hasRules) {
      const rulesContent = document.getElementById('rules-content');
      if (rulesContent) rulesContent.classList.remove('hidden');

      // PDF link
      if (data.rules.pdf_url) {
        const pdfLink = document.getElementById('rules-pdf-link');
        if (pdfLink) pdfLink.classList.remove('hidden');
        const pdfUrl = document.getElementById('rules-pdf-url');
        if (pdfUrl) pdfUrl.href = data.rules.pdf_url;
      }

      // Rules text
      if (data.rules.html) {
        const textEl = document.getElementById('rules-text-content');
        if (textEl) {
          textEl.innerHTML = data.rules.html;
        }
      }

      // Terms
      if (data.rules.terms) {
        const termsSec = document.getElementById('terms-section');
        const termsText = document.getElementById('terms-text-content');
        if (termsSec) termsSec.classList.remove('hidden');
        if (termsText) termsText.textContent = data.rules.terms;
      }
    } else {
      _show('rules-empty');
    }

    // ── Social Links ──
    if (hasSocial || hasContact || hasSupportInfo) {
      const socialSection = document.getElementById('resources-social-section');
      if (socialSection) {
        socialSection.classList.remove('hidden');
        socialSection.classList.add('hub-fade-in-up');
      }

      const emailRow = document.getElementById('contact-email-row');
      const phoneRow = document.getElementById('contact-phone-row');
      const supportRow = document.getElementById('resources-support-row');
      if (emailRow) emailRow.classList.add('hidden');
      if (phoneRow) phoneRow.classList.add('hidden');
      if (supportRow) supportRow.classList.add('hidden');

      const grid = document.getElementById('social-links-grid');
      if (grid && hasSocial) {
        const iconMap = {
          discord: 'message-circle', twitter: 'at-sign', instagram: 'camera',
          youtube: 'play', facebook: 'users', tiktok: 'music',
          website: 'globe', twitch: 'tv', youtube_stream: 'radio',
        };
        const subtitleMap = {
          discord: 'Community',
          twitter: 'News',
          instagram: 'Media',
          youtube: 'Videos',
          facebook: 'Page',
          tiktok: 'Clips',
          website: 'Official',
          twitch: 'Live',
          youtube_stream: 'Live',
        };
        let html = '';
        const seenSocial = new Set();
        const uniqueLinks = data.social_links.filter((link) => {
          const normUrl = String(link.url || '').trim().toLowerCase();
          if (!normUrl) return false;
          const dedupeKey = `${link.key || ''}|${normUrl}`;
          if (seenSocial.has(dedupeKey)) return false;
          seenSocial.add(dedupeKey);
          return true;
        });

        uniqueLinks.forEach((link, idx) => {
          const icon = iconMap[link.key] || 'link';
          const sub = subtitleMap[link.key] || 'Channel';
          html += `
            <a href="${_esc(link.url)}" target="_blank" rel="noopener" class="social-link-card" style="animation: fadeIn 220ms ease ${idx * 35}ms both;">
              <div class="social-icon ${_esc(link.key)}">
                <i data-lucide="${icon}" class="w-4 h-4"></i>
              </div>
              <span>
                <span class="social-link-label">${_esc(link.label)}</span>
                <span class="social-link-sub">${_esc(sub)}</span>
              </span>
            </a>`;
        });
        grid.innerHTML = html;
      } else if (grid) {
        grid.innerHTML = '';
      }

      if (hasContact) {
        const emailLink = document.getElementById('contact-email-link');
        const emailText = document.getElementById('contact-email-text');
        if (data.contact_email) {
          if (emailRow) emailRow.classList.remove('hidden');
          if (emailLink) emailLink.href = 'mailto:' + data.contact_email;
          if (emailText) emailText.textContent = data.contact_email;
        }

        const phoneLink = document.getElementById('contact-phone-link');
        const phoneText = document.getElementById('contact-phone-text');
        if (data.contact_phone) {
          const phoneDigits = String(data.contact_phone).replace(/[^\d+]/g, '').replace('+', '');
          if (phoneRow) phoneRow.classList.remove('hidden');
          if (phoneLink) phoneLink.href = 'https://wa.me/' + phoneDigits;
          if (phoneText) phoneText.textContent = data.contact_phone;
        }
      }

      if (hasSupportInfo) {
        const supportText = document.getElementById('resources-support-text');
        if (supportRow) supportRow.classList.remove('hidden');
        if (supportText) supportText.innerHTML = `<span class="hub-support-title">Support & Disputes</span><div class="tournament-prose">${data.support_html || ''}</div>`;
      }
    }

    // ── Sponsors ──
    if (hasSponsors) {
      const sponsorsSection = document.getElementById('resources-sponsors-section');
      if (sponsorsSection) {
        sponsorsSection.classList.remove('hidden');
        sponsorsSection.classList.add('hub-fade-in-up');
      }

      const tierMap = { title: 'sponsors-title', gold: 'sponsors-gold', silver: 'sponsors-silver', bronze: 'sponsors-bronze', partner: 'sponsors-partner' };
      const tierGridMap = { title: 'sponsors-title', gold: 'sponsors-gold-grid', silver: 'sponsors-silver-grid', bronze: 'sponsors-bronze-grid', partner: 'sponsors-partner-grid' };

      // Group sponsors by tier
      const grouped = {};
      data.sponsors.forEach(s => {
        if (!grouped[s.tier]) grouped[s.tier] = [];
        grouped[s.tier].push(s);
      });

      Object.entries(grouped).forEach(([tier, sponsors]) => {
        const wrapper = document.getElementById(tierMap[tier]);
        const grid = document.getElementById(tierGridMap[tier]);
        if (!wrapper) return;
        wrapper.classList.remove('hidden');

        const target = grid || wrapper;
        let html = '';

        sponsors.forEach(s => {
          const isTitle = tier === 'title';
          const cardClass = isTitle ? 'sponsor-card title-sponsor' : 'sponsor-card';
          const img = s.banner_url || s.logo_url;
          const imgTag = img
            ? `<img src="${_esc(img)}" alt="${_esc(s.name)}" class="${isTitle ? 'h-16 p-4' : 'h-10 p-2'} object-contain mx-auto">`
            : `<div class="h-10 flex items-center justify-center text-sm font-bold text-gray-400">${_esc(s.name)}</div>`;

          const link = s.website_url ? `href="${_esc(s.website_url)}" target="_blank" rel="noopener"` : '';
          html += `
            <a ${link} class="${cardClass}">
              ${imgTag}
              <div class="sponsor-info">
                <p class="sponsor-name">${_esc(s.name)}</p>
                ${s.description ? `<p class="text-xs text-gray-500 mt-0.5 line-clamp-2">${_esc(s.description)}</p>` : ''}
              </div>
            </a>`;
        });
        target.innerHTML = html;
      });
    }

    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  function _bindResourcesQuickNav() {
    const nav = document.getElementById('resources-quick-nav');
    if (!nav || nav.dataset.bound === '1') return;

    nav.dataset.bound = '1';
    nav.querySelectorAll('[data-hub-resource-target]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const targetId = btn.getAttribute('data-hub-resource-target');
        if (!targetId) return;

        const target = document.getElementById(targetId);
        if (!target || target.classList.contains('hidden')) return;

        nav.querySelectorAll('[data-hub-resource-target]').forEach((b) => {
          const isActive = b === btn;
          b.classList.toggle('bg-[color:var(--ol-surface-raised)]', isActive);
          b.classList.toggle('text-[color:var(--ol-saffron)]', isActive);
          b.classList.toggle('border-transparent', isActive);
          b.classList.toggle('border-white/15', !isActive);
          b.classList.toggle('text-gray-300', !isActive);
        });

        target.scrollIntoView({ behavior: 'smooth', block: 'start' });
      });
    });
  }

  function _syncResourcesQuickNav(flags) {
    const nav = document.getElementById('resources-quick-nav');
    if (!nav) return;

    const map = {
      rules: Boolean(flags?.hasRules),
      social: Boolean(flags?.hasSocial),
      sponsors: Boolean(flags?.hasSponsors),
    };

    nav.querySelectorAll('[data-hub-resource-key]').forEach((btn) => {
      const key = btn.getAttribute('data-hub-resource-key');
      const enabled = Boolean(map[key]);
      btn.classList.toggle('hidden', !enabled);
      btn.disabled = !enabled;
    });
  }

  // ── DOM helpers ──
  function _show(id) { const el = document.getElementById(id); if (el) el.classList.remove('hidden'); }
  function _hide(id) { const el = document.getElementById(id); if (el) el.classList.add('hidden'); }
  function _formatNumber(n) { return n.toLocaleString('en-US', { maximumFractionDigits: 2 }); }
  function _ordinal(n) {
    const num = parseInt(n);
    if (isNaN(num)) return n;
    const s = ['th', 'st', 'nd', 'rd'];
    const v = num % 100;
    return num + (s[(v - 20) % 10] || s[v] || s[0]);
  }

  function _initials(name, maxChars = 2) {
    const safe = String(name || '').trim();
    if (!safe) return '?';
    // Names like review_aster or in-game tags split on _ . - too, so people get their own letters, not a shared prefix.
    const parts = safe.split(/[\s_.\-]+/).filter(Boolean);
    if (parts.length >= 2) {
      return (parts[0].charAt(0) + parts[1].charAt(0)).toUpperCase().slice(0, maxChars);
    }
    return safe.slice(0, maxChars).toUpperCase();
  }

  function _loadBrokenAvatarUrlCache() {
    try {
      const raw = window.sessionStorage.getItem(BROKEN_AVATAR_CACHE_KEY);
      if (!raw) return;
      const values = JSON.parse(raw);
      if (!Array.isArray(values)) return;
      values.forEach((value) => {
        const url = String(value || '').trim();
        if (url) _brokenAvatarUrls.add(url);
      });
    } catch (_err) {
      // Ignore malformed cache.
    }
  }

  function _persistBrokenAvatarUrlCache() {
    try {
      const values = Array.from(_brokenAvatarUrls).slice(-180);
      window.sessionStorage.setItem(BROKEN_AVATAR_CACHE_KEY, JSON.stringify(values));
    } catch (_err) {
      // Ignore storage failures.
    }
  }

  function _loadOutcomeDismissState() {
    _dismissedOutcomeKeys.clear();
    try {
      const raw = window.localStorage.getItem(OUTCOME_DISMISS_KEY);
      if (!raw) return;
      const values = JSON.parse(raw);
      if (!Array.isArray(values)) return;
      values.forEach((value) => {
        const key = String(value || '').trim();
        if (key) _dismissedOutcomeKeys.add(key);
      });
    } catch (_err) {
      // Ignore malformed storage payload.
    }
  }

  function _persistOutcomeDismissState() {
    try {
      const values = Array.from(_dismissedOutcomeKeys).slice(-200);
      window.localStorage.setItem(OUTCOME_DISMISS_KEY, JSON.stringify(values));
    } catch (_err) {
      // Ignore storage failures.
    }
  }

  function _isOutcomeDismissed(key) {
    const normalized = String(key || '').trim();
    if (!normalized) return false;
    return _dismissedOutcomeKeys.has(normalized);
  }

  function _normalizeGameAlias(rawValue) {
    return String(rawValue || '').toLowerCase().replace(/[^a-z0-9]/g, '');
  }

  function _resolveOverviewGameBranding() {
    if (_overviewGameBranding) {
      return _overviewGameBranding;
    }

    const rawSlug = String(_shell?.dataset.gameSlug || '').trim();
    const rawName = String(_shell?.dataset.gameName || '').trim();
    const candidates = [rawSlug, rawName];

    let normalized = '';
    let logoFile = '';
    for (const raw of candidates) {
      const candidate = _normalizeGameAlias(raw);
      if (!candidate) continue;
      if (HUB_GAME_LOGO_MAP[candidate]) {
        normalized = candidate;
        logoFile = HUB_GAME_LOGO_MAP[candidate];
        break;
      }
      if (!normalized) {
        normalized = candidate;
      }
    }

    _overviewGameBranding = {
      normalized,
      displayName: rawName || rawSlug || 'Tournament',
      logoFile,
      logoUrl: logoFile ? `${GAME_LOGO_BASE_PATH}${logoFile}` : '',
    };
    return _overviewGameBranding;
  }

  function _applyOverviewGameBranding() {
    const branding = _resolveOverviewGameBranding();
    const logoSlots = [
      'hub-overview-game-logo',
      'hub-overview-intel-game-logo',
      'hub-overview-outcome-spotlight-logo',
      'hub-overview-share-preview-logo',
    ];

    logoSlots.forEach((id) => {
      const img = document.getElementById(id);
      if (!img) return;
      const fallback = img.parentElement ? img.parentElement.querySelector('i[data-lucide]') : null;

      if (branding.logoUrl) {
        img.src = branding.logoUrl;
        img.alt = `${branding.displayName} logo`;
        img.classList.remove('hidden');
        if (fallback) {
          fallback.classList.add('hidden');
        }
      } else {
        img.removeAttribute('src');
        img.classList.add('hidden');
        if (fallback) {
          fallback.classList.remove('hidden');
        }
      }
    });

    const ghost = document.getElementById('hub-overview-outcome-spotlight-ghost');
    if (ghost) {
      ghost.style.backgroundImage = branding.logoUrl ? `url("${branding.logoUrl}")` : '';
      ghost.classList.toggle('is-empty', !branding.logoUrl);
    }

    const heroGameName = document.getElementById('hub-overview-hero-game-name');
    if (heroGameName && branding.displayName) {
      heroGameName.textContent = branding.displayName;
    }
  }

  function _stopOverviewHeroFx() {
    if (_heroFxAnimId) {
      cancelAnimationFrame(_heroFxAnimId);
      _heroFxAnimId = null;
    }

    const canvas = document.getElementById('hub-overview-hero-fx-canvas');
    if (!canvas || typeof canvas.getContext !== 'function') {
      _heroFxParticles = [];
      return;
    }

    const ctx = canvas.getContext('2d');
    if (ctx) {
      ctx.clearRect(0, 0, canvas.width || 0, canvas.height || 0);
    }
    _heroFxParticles = [];
  }

  function _startOverviewHeroFx() {
    const card = document.getElementById('hub-overview-action-card');
    const canvas = document.getElementById('hub-overview-hero-fx-canvas');
    if (!card || !canvas || typeof canvas.getContext !== 'function') return;

    const reducedMotion = Boolean(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
    if (card.classList.contains('hidden') || reducedMotion) {
      _stopOverviewHeroFx();
      return;
    }

    if (_heroFxAnimId) {
      return;
    }

    const ratio = Math.max(1, Math.min(window.devicePixelRatio || 1, 2));
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const resizeCanvas = () => {
      const rect = card.getBoundingClientRect();
      const width = Math.max(1, Math.floor(rect.width));
      const height = Math.max(1, Math.floor(rect.height));
      canvas.width = Math.floor(width * ratio);
      canvas.height = Math.floor(height * ratio);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      return { width, height };
    };

    let bounds = resizeCanvas();
    const desiredCount = Math.max(16, Math.round(bounds.width / 52));
    _heroFxParticles = Array.from({ length: desiredCount }).map(() => ({
      x: Math.random() * bounds.width,
      y: Math.random() * bounds.height,
      vx: (Math.random() - 0.5) * 0.18,
      vy: -(Math.random() * 0.26 + 0.06),
      size: Math.random() * 1.7 + 0.6,
      alpha: Math.random() * 0.26 + 0.08,
      decay: Math.random() * 0.0014 + 0.0005,
    }));

    const frame = () => {
      if (!canvas.isConnected || card.classList.contains('hidden')) {
        _stopOverviewHeroFx();
        return;
      }

      const nextRect = card.getBoundingClientRect();
      if (Math.abs(nextRect.width - bounds.width) > 1 || Math.abs(nextRect.height - bounds.height) > 1) {
        bounds = resizeCanvas();
      }

      ctx.clearRect(0, 0, bounds.width, bounds.height);

      _heroFxParticles.forEach((p) => {
        p.x += p.vx;
        p.y += p.vy;
        p.alpha = Math.max(0, p.alpha - p.decay);

        if (p.y < -8 || p.alpha <= 0) {
          p.x = Math.random() * bounds.width;
          p.y = bounds.height + (Math.random() * 16);
          p.alpha = Math.random() * 0.26 + 0.08;
          p.size = Math.random() * 1.7 + 0.6;
        }

        if (p.x < -10) p.x = bounds.width + 8;
        if (p.x > bounds.width + 10) p.x = -8;

        ctx.beginPath();
        ctx.arc(p.x, p.y, p.size, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(56, 189, 248, ${Math.max(0.04, p.alpha)})`;
        ctx.shadowBlur = 8;
        ctx.shadowColor = 'rgba(34, 211, 238, 0.24)';
        ctx.fill();
      });

      ctx.shadowBlur = 0;
      _heroFxAnimId = requestAnimationFrame(frame);
    };

    frame();
  }

  function _mountOutcomeSpotlightToBody() {
    const overlay = document.getElementById('hub-overview-outcome-spotlight');
    if (!overlay || overlay.dataset.portalMounted === '1') return;
    try {
      document.body.appendChild(overlay);
      overlay.dataset.portalMounted = '1';
    } catch (_err) {
      // Keep inline rendering fallback if body append fails.
    }
  }

  function _stopOutcomeSpotlightFx() {
    if (_outcomeFxAnimId) {
      cancelAnimationFrame(_outcomeFxAnimId);
      _outcomeFxAnimId = null;
    }
    const canvas = document.getElementById('hub-overview-spotlight-fx-canvas');
    if (!canvas) return;
    const ctx = canvas.getContext && canvas.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, canvas.width || 0, canvas.height || 0);
    _outcomeFxParticles = [];
  }

  function _startOutcomeSpotlightFx() {
    const canvas = document.getElementById('hub-overview-spotlight-fx-canvas');
    if (!canvas || typeof canvas.getContext !== 'function') return;

    const spotlight = document.getElementById('hub-overview-outcome-spotlight');
    const state = String(spotlight?.getAttribute('data-outcome-state') || 'advanced').toLowerCase();
    const isEliminated = state === 'eliminated';
    const ratio = Math.max(1, Math.min(window.devicePixelRatio || 1, 2));

    const resizeCanvas = () => {
      const width = window.innerWidth || document.documentElement.clientWidth || 1;
      const height = window.innerHeight || document.documentElement.clientHeight || 1;
      canvas.width = Math.floor(width * ratio);
      canvas.height = Math.floor(height * ratio);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      const ctx = canvas.getContext('2d');
      if (ctx) {
        ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      }
    };

    resizeCanvas();

    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    _outcomeFxParticles = Array.from({ length: isEliminated ? 28 : 44 }).map(() => ({
      x: Math.random() * (window.innerWidth || 1),
      y: isEliminated ? Math.random() * (window.innerHeight || 1) : (window.innerHeight || 1) + (Math.random() * 160),
      vx: (Math.random() - 0.5) * (isEliminated ? 0.22 : 0.62),
      vy: isEliminated ? (Math.random() * 0.34 + 0.08) : -(Math.random() * 1.45 + 0.42),
      size: isEliminated ? (Math.random() * 1.4 + 0.5) : (Math.random() * 2.4 + 0.7),
      alpha: isEliminated ? (Math.random() * 0.3 + 0.08) : (Math.random() * 0.45 + 0.24),
      decay: isEliminated ? 0.0004 : 0.0031,
    }));

    const baseColor = isEliminated ? '182, 190, 204' : '0, 229, 255';

    const frame = () => {
      if (!document.body.classList.contains('hub-outcome-open')) {
        _stopOutcomeSpotlightFx();
        return;
      }

      ctx.clearRect(0, 0, canvas.width, canvas.height);

      _outcomeFxParticles.forEach((p) => {
        p.x += p.vx;
        p.y += p.vy;
        p.alpha = Math.max(0, p.alpha - p.decay);

        if (isEliminated) {
          if (p.y > (window.innerHeight || 1) + 12 || p.alpha <= 0) {
            p.y = -10;
            p.x = Math.random() * (window.innerWidth || 1);
            p.alpha = Math.random() * 0.28 + 0.08;
          }
        } else if (p.y < -15 || p.alpha <= 0) {
          p.y = (window.innerHeight || 1) + 12;
          p.x = Math.random() * (window.innerWidth || 1);
          p.alpha = Math.random() * 0.45 + 0.25;
        }

        ctx.beginPath();
        ctx.arc(p.x, p.y, p.size, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(${baseColor}, ${Math.max(0.04, p.alpha)})`;
        ctx.shadowBlur = isEliminated ? 0 : 10;
        ctx.shadowColor = isEliminated ? 'transparent' : `rgba(${baseColor}, 0.7)`;
        ctx.fill();
      });

      ctx.shadowBlur = 0;
      _outcomeFxAnimId = requestAnimationFrame(frame);
    };

    frame();
  }

  function _openOutcomeSpotlight({ force = false } = {}) {
    const spotlight = document.getElementById('hub-overview-outcome-spotlight');
    if (!spotlight) return;

    _dismissOutcomeShareModal();

    const key = String(spotlight.dataset.outcomeKey || '').trim();
    if (!key) return;
    if (!force && _isOutcomeDismissed(key)) return;

    document.body.classList.add('hub-outcome-open');
    spotlight.classList.remove('hidden');
    spotlight.classList.remove('is-open');
    void spotlight.offsetWidth;
    spotlight.classList.add('is-open');
    spotlight.setAttribute('aria-hidden', 'false');

    _startOutcomeSpotlightFx();
  }

  function _dismissOutcomeSpotlight(options = {}) {
    const persist = options?.persist !== false;
    _dismissOutcomeShareModal();
    document.body.classList.remove('hub-outcome-open');
    _stopOutcomeSpotlightFx();
    const spotlight = document.getElementById('hub-overview-outcome-spotlight');
    if (!spotlight) return;

    const key = String(spotlight.dataset.outcomeKey || '').trim();
    if (persist && key) {
      _dismissedOutcomeKeys.add(key);
      _persistOutcomeDismissState();
    }

    spotlight.classList.remove('is-open');
    spotlight.classList.add('hidden');
    spotlight.setAttribute('aria-hidden', 'true');
  }

  function openOutcomeSpotlight() {
    _openOutcomeSpotlight({ force: true });
  }

  function _dismissOutcomeShareModal() {
    document.body.classList.remove('hub-share-open');
    const shareTrigger = document.getElementById('hub-overview-outcome-spotlight-share-trigger');
    if (shareTrigger) {
      shareTrigger.setAttribute('aria-expanded', 'false');
    }
    const actionBar = document.getElementById('hub-overview-outcome-spotlight-action-bar');
    if (actionBar) {
      actionBar.classList.remove('hidden');
    }
    const modal = document.getElementById('hub-overview-share-modal');
    if (!modal) return;
    modal.classList.remove('is-open');
    modal.classList.add('hidden');
    modal.setAttribute('aria-hidden', 'true');
  }

  function _openOutcomeShareModal() {
    const modal = document.getElementById('hub-overview-share-modal');
    if (!modal) return;

    if (!_outcomeSharePayload) {
      _emitToast('info', 'No result spotlight is available to share yet.');
      return;
    }

    const previewTitle = document.getElementById('hub-overview-share-preview-title');
    const previewBody = document.getElementById('hub-overview-share-preview-body');
    const caption = document.getElementById('hub-overview-share-caption');
    const actionBar = document.getElementById('hub-overview-outcome-spotlight-action-bar');
    const shareTrigger = document.getElementById('hub-overview-outcome-spotlight-share-trigger');

    if (previewTitle) {
      previewTitle.textContent = _outcomeSharePayload.title || 'Result Spotlight';
    }
    if (previewBody) {
      previewBody.textContent = _outcomeSharePayload.body || 'Post your moment to the community feed.';
    }
    if (caption) {
      caption.value = _outcomeSharePayload.caption || '';
    }

    _applyOverviewGameBranding();

    const spotlight = document.getElementById('hub-overview-outcome-spotlight');
    if (spotlight && spotlight.classList.contains('hidden')) {
      _openOutcomeSpotlight({ force: true });
      if (spotlight.classList.contains('hidden')) {
        _emitToast('info', 'Open the result spotlight before editing your caption.');
        return;
      }
    }

    modal.classList.remove('hidden');
    modal.classList.remove('is-open');
    void modal.offsetWidth;
    modal.classList.add('is-open');
    modal.setAttribute('aria-hidden', 'false');
    if (actionBar) {
      actionBar.classList.add('hidden');
    }
    if (shareTrigger) {
      shareTrigger.setAttribute('aria-expanded', 'true');
    }
    document.body.classList.add('hub-share-open');

    if (caption) {
      setTimeout(() => {
        caption.focus();
        caption.setSelectionRange(caption.value.length, caption.value.length);
      }, 40);
    }
  }

  async function _copyOutcomeShareCaption() {
    const caption = document.getElementById('hub-overview-share-caption');
    const text = String(caption?.value || _outcomeSharePayload?.caption || '').trim();
    if (!text) {
      _emitToast('warning', 'Caption is empty.');
      return;
    }

    try {
      if (navigator?.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        const helper = document.createElement('textarea');
        helper.value = text;
        helper.style.position = 'fixed';
        helper.style.left = '-9999px';
        document.body.appendChild(helper);
        helper.focus();
        helper.select();
        document.execCommand('copy');
        document.body.removeChild(helper);
      }
      _emitToast('success', 'Share caption copied.');
    } catch (_err) {
      _emitToast('warning', 'Copy failed. Select the caption manually.');
    }
  }

  function _submitOutcomeShare() {
    const caption = document.getElementById('hub-overview-share-caption');
    const text = String(caption?.value || '').trim();
    if (!text) {
      _emitToast('warning', 'Add a caption before posting.');
      return;
    }
    _outcomeSharePayload = {
      ...(_outcomeSharePayload || {}),
      caption: text,
    };
    _emitToast('success', 'Caption is ready to post in community channels.');
    _dismissOutcomeShareModal();
  }

  function _markAvatarUrlBroken(url) {
    const key = String(url || '').trim();
    if (!key) return;
    if (_brokenAvatarUrls.has(key)) return;
    _brokenAvatarUrls.add(key);
    _persistBrokenAvatarUrlCache();
  }

  function _renderAvatarInitial(name, initialClass = 'stnd-team-initial') {
    return `<span class="${initialClass} flex h-full w-full items-center justify-center">${_esc(_initials(name, 2))}</span>`;
  }

  function _renderPortrait(name, url, avatarClass) {
    const initials = _esc(_initials(name, 2));
    const image = url ? `<img src="${_esc(url)}" alt="" loading="lazy" decoding="async" data-fallback="hide">` : '';
    return `<span class="ol-avatar ${avatarClass}" aria-hidden="true"><span>${initials}</span>${image}</span>`;
  }

  function _renderAvatarInner(name, mediaUrl, initialClass = 'stnd-team-initial', imageClass = 'stnd-team-avatar-img') {
    const safeNameRaw = String(name || 'Participant');
    const safeName = _esc(safeNameRaw);
    const normalizedUrl = String(mediaUrl || '').trim();

    if (normalizedUrl && !_brokenAvatarUrls.has(normalizedUrl)) {
      return `<img src="${_esc(normalizedUrl)}" class="${imageClass}" alt="${safeName}" loading="lazy" decoding="async" data-avatar-name="${safeName}" data-avatar-url="${_esc(normalizedUrl)}" data-avatar-initial-class="${_esc(initialClass)}" data-fallback="hide">`;
    }
    return _renderAvatarInitial(safeNameRaw, initialClass);
  }

  function handleAvatarLoadError(imageEl) {
    if (!imageEl) return;

    const failedUrl = String(
      imageEl.getAttribute('data-avatar-url') || imageEl.getAttribute('src') || ''
    ).trim();
    if (failedUrl) {
      _markAvatarUrlBroken(failedUrl);
    }

    const parent = imageEl.parentElement;
    if (!parent) return;

    const fallbackName = imageEl.getAttribute('data-avatar-name') || imageEl.getAttribute('alt') || 'Participant';
    const initialClass = imageEl.getAttribute('data-avatar-initial-class') || 'stnd-team-initial';
    parent.innerHTML = _renderAvatarInitial(fallbackName, initialClass);
  }

  function _humanTournamentStatus(rawStatus) {
    const status = String(rawStatus || '').toLowerCase();
    const labels = {
      registration_open: 'Registration Open',
      registration_closed: 'Registration Closed',
      check_in: 'Check-In',
      live: 'Live',
      completed: 'Completed',
      cancelled: 'Cancelled',
      draft: 'Draft',
      published: 'Published',
    };
    return labels[status] || (status ? (status.charAt(0).toUpperCase() + status.slice(1).replace(/_/g, ' ')) : 'Status');
  }

  function _statusBadgeClass(rawStatus) {
    const status = String(rawStatus || '').toLowerCase();
    if (status === 'live') return 'hub-badge-live';
    if (status === 'check_in') return 'hub-badge-warning';
    if (status === 'completed' || status === 'cancelled') return 'hub-badge-neutral';
    return 'hub-badge-info';
  }

  function _syncTournamentStatusUi(rawStatus, currentStage) {
    const status = String(rawStatus || '').toLowerCase();
    if (!status) return;

    if (_shell) {
      _shell.dataset.tournamentStatus = status;
    }

    const contextual = document.getElementById('hub-mobile-context');
    if (contextual) {
      const pre = ['registration_open','published'].includes(status);
      const tab = pre ? contextual.dataset.registrationTab : (['completed','archived'].includes(status) || contextual.dataset.battleRoyale === 'battle_royale' ? 'prizes' : 'schedule');
      if (contextual.dataset.hubTab !== tab) {
        contextual.dataset.hubTab = tab;
        contextual.dataset.clickArgs = JSON.stringify([tab]);
        const label = contextual.querySelector('.hub-nav-label');
        label.textContent = ({squad:'Squad',participants:'Players',schedule:'Schedule',prizes:'Rewards'})[tab];
        const icon = contextual.querySelector('svg,i');
        if (icon) { const next = document.createElement('i'); next.dataset.lucide = ({squad:'shield',participants:'users',schedule:'calendar',prizes:'trophy'})[tab]; next.className = 'w-5 h-5'; next.setAttribute('aria-hidden','true'); icon.replaceWith(next); if (window.lucide) window.lucide.createIcons(); }
        contextual.classList.toggle('active', _currentTab === tab);
        if (_currentTab === tab) contextual.setAttribute('aria-current','page'); else contextual.removeAttribute('aria-current');
      }
    }
    const playoff = document.getElementById('hub-standings-playoff');
    if (playoff) {
      if (currentStage !== undefined) playoff.dataset.stage = currentStage || '';
      playoff.hidden = playoff.dataset.stage !== 'knockout_stage';
      document.getElementById('hub-standings-playoff-title').textContent =
        status === 'live' ? 'Knockout bracket is live' : 'Knockout bracket';
    }

    const badge = document.getElementById('hub-tournament-status-badge');
    if (badge) {
      badge.className = `hub-badge ${_statusBadgeClass(status)}`;
    }

    const badgeText = document.getElementById('hub-tournament-status-text');
    if (badgeText) {
      badgeText.textContent = _humanTournamentStatus(status);
    }

    const dot = document.getElementById('hub-tournament-status-dot');
    if (dot) {
      const isLive = status === 'live';
      dot.classList.toggle('hidden', !isLive);
      dot.className = `w-1.5 h-1.5 rounded-full ${isLive ? 'bg-[#7fd3a0] animate-pulse' : 'bg-transparent hidden'}`;
    }

  }

  function _updateOverviewPhaseEvent(phaseEvent) {
    const lobbyMilestone = document.getElementById('hub-lobby-milestone');
    if (lobbyMilestone) {
      const nextTime = lobbyMilestone.querySelector('time');
      const target = phaseEvent?.target;
      const date = target ? new Date(target) : null;
      lobbyMilestone.hidden = !date || Number.isNaN(date.getTime());
      if (!lobbyMilestone.hidden) {
        lobbyMilestone.querySelector('dt').textContent = phaseEvent.label;
        nextTime.dateTime = target;
        nextTime.textContent = new Intl.DateTimeFormat(document.documentElement.lang || 'en', {
          weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
        }).format(date);
      }
    }
    const milestone = document.getElementById('hub-next-event-label');
    if (milestone) milestone.textContent = phaseEvent?.label || 'Event schedule';
    const later = document.getElementById('hub-later-milestones');
    if (later && Array.isArray(phaseEvent?.upcoming)) {
      later.closest('details').hidden = phaseEvent.upcoming.length === 0;
      const signature = JSON.stringify(phaseEvent.upcoming);
      if (later.dataset.signature !== signature) {
        later.dataset.signature = signature;
        later.replaceChildren(...phaseEvent.upcoming.map((item) => {
          const row = document.createElement('li');
          const date = document.createElement('time');
          date.dateTime = item.target;
          date.textContent = item.display;
          row.append(item.label, date);
          return row;
        }));
      }
    }
  }

  function _formatCountdownLabel(targetDate) {
    if (!(targetDate instanceof Date) || Number.isNaN(targetDate.getTime())) {
      return 'TBD';
    }
    const diffMs = targetDate.getTime() - Date.now();
    if (diffMs <= 0) return 'Now';
    const totalMinutes = Math.floor(diffMs / 60000);
    const days = Math.floor(totalMinutes / (60 * 24));
    const hours = Math.floor((totalMinutes % (60 * 24)) / 60);
    const mins = totalMinutes % 60;
    if (days > 0) return `${days}d ${hours}h`;
    if (hours > 0) return `${hours}h ${String(mins).padStart(2, '0')}m`;
    return `${mins}m`;
  }

  function _toValidDate(value) {
    if (!value) return null;
    const dt = value instanceof Date ? value : new Date(value);
    if (Number.isNaN(dt.getTime())) return null;
    return dt;
  }

  function _resolveLobbyWindow(match) {
    // ── Canonical lobby state from backend (single source of truth) ──
    // When the backend sends lobby_state, trust it completely.
    const backendState = match?.lobby_state || '';
    if (backendState) {
      const scheduledAt = _toValidDate(match?.scheduled_at);
      const opensAt = _toValidDate(match?.lobby_window_opens_at);
      const closesAt = _toValidDate(match?.lobby_closes_at);
      const rawMinutes = Number.parseInt(String(match?.lobby_window_minutes_before ?? ''), 10);
      const minutesBefore = Number.isFinite(rawMinutes) && rawMinutes > 0
        ? rawMinutes
        : PRE_MATCH_LOBBY_WINDOW_MINUTES;
      const isOpen = backendState === 'lobby_open' || backendState === 'live_grace_or_ready';
      const isClosed = backendState === 'lobby_closed' || backendState === 'forfeit_review';
      const canEnter = match?.lobby_can_enter === true;
      const canReschedule = match?.lobby_can_reschedule === true;
      return {
        isOpen,
        isClosed,
        canEnter,
        canReschedule,
        lobbyState: backendState,
        minutesBefore,
        opensAt,
        closesAt,
        scheduledAt,
        policySummary: match?.lobby_policy_summary || '',
        startsInSeconds: Number.isFinite(Number(match?.lobby_window_starts_in_seconds))
          ? Number(match?.lobby_window_starts_in_seconds)
          : null,
      };
    }

    // ── Fallback: compute locally (legacy / non-hub surfaces) ──
    const state = String(match?.state || '').toLowerCase();
    const terminal = ['completed', 'forfeit', 'cancelled', 'disputed'].includes(state);
    const forcedOpen = ['ready', 'live', 'pending_result'].includes(state);

    const rawMinutes = Number.parseInt(String(match?.lobby_window_minutes_before ?? ''), 10);
    const minutesBefore = Number.isFinite(rawMinutes) && rawMinutes > 0
      ? rawMinutes
      : PRE_MATCH_LOBBY_WINDOW_MINUTES;

    const scheduledAt = _toValidDate(match?.scheduled_at);
    const opensAtFromApi = _toValidDate(match?.lobby_window_opens_at);
    const opensAt = opensAtFromApi || (scheduledAt ? new Date(scheduledAt.getTime() - (minutesBefore * 60 * 1000)) : null);

    const LOBBY_CLOSE_AFTER_MINUTES = 10;
    const closesAtFromApi = _toValidDate(match?.lobby_closes_at);
    const closesAt = closesAtFromApi || (scheduledAt ? new Date(scheduledAt.getTime() + (LOBBY_CLOSE_AFTER_MINUTES * 60 * 1000)) : null);
    const isClosed = !forcedOpen && closesAt ? Date.now() > closesAt.getTime() : false;

    const isOpen = !terminal && !isClosed && (
      forcedOpen
      || (opensAt ? Date.now() >= opensAt.getTime() : false)
    );

    return {
      isOpen,
      isClosed,
      canEnter: isOpen,
      canReschedule: isClosed && !terminal,
      lobbyState: terminal ? 'completed' : (forcedOpen ? 'live_grace_or_ready' : (isClosed ? 'lobby_closed' : (isOpen ? 'lobby_open' : 'upcoming_not_open'))),
      minutesBefore,
      opensAt,
      closesAt,
      scheduledAt,
      policySummary: '',
      startsInSeconds: Number.isFinite(Number(match?.lobby_window_starts_in_seconds))
        ? Number(match?.lobby_window_starts_in_seconds)
        : null,
    };
  }

  function _pickOverviewTargetMatch(matches) {
    const all = Array.isArray(matches) ? matches : [];
    if (!all.length) return null;

    const nonTerminal = all.filter((m) => !['completed', 'forfeit', 'cancelled'].includes(String(m?.state || '').toLowerCase()));
    if (!nonTerminal.length) return null;

    const live = nonTerminal.find((m) => String(m?.state || '').toLowerCase() === 'live');
    if (live) return live;

    const incomingReschedule = _collectIncomingRescheduleMatches(nonTerminal)[0];
    if (incomingReschedule) return incomingReschedule;

    const lobbyOpen = nonTerminal.find((m) => {
      const windowInfo = _resolveLobbyWindow(m);
      return windowInfo.isOpen && Boolean(m?.match_room_url);
    });
    if (lobbyOpen) return lobbyOpen;

    const ready = nonTerminal.find((m) => ['ready', 'check_in', 'pending_result'].includes(String(m?.state || '').toLowerCase()));
    if (ready) return ready;

    const scheduled = nonTerminal
      .filter((m) => m?.scheduled_at)
      .sort((a, b) => new Date(a.scheduled_at) - new Date(b.scheduled_at));

    if (scheduled.length) {
      const now = Date.now();
      const upcoming = scheduled.find((m) => {
        const dt = new Date(m.scheduled_at);
        return !Number.isNaN(dt.getTime()) && dt.getTime() >= now;
      });
      return upcoming || scheduled[0];
    }

    return nonTerminal[0];
  }

  function _collectIncomingRescheduleMatches(matches) {
    const all = Array.isArray(matches) ? matches : [];
    const seen = new Set();
    return all.filter((m) => {
      const pendingId = String(m?.reschedule?.pending_request?.id || '').trim();
      if (!pendingId) return false;
      if (!m?.reschedule?.can_respond) return false;
      if (seen.has(pendingId)) return false;
      seen.add(pendingId);
      return true;
    });
  }

  function _renderIncomingRescheduleInbox(matches) {
    const incoming = _collectIncomingRescheduleMatches(matches);
    if (!incoming.length) return '';

    const cards = incoming.slice(0, 3).map((m) => {
      const matchId = JSON.stringify(String(m.id || ''));
      const proposedAt = _formatRescheduleDatetimeLabel(m?.reschedule?.pending_request?.new_time);
      const opponent = m?.opponent_name || m?.p2_name || m?.p1_name || 'your opponent';
      const canCounter = Boolean(m?.reschedule?.can_counter_offer);

      return `
        <div class="hub-glass rounded-xl border border-amber-300/30 bg-gradient-to-br from-amber-300/12 via-[#17181a]/88 to-[#17181a]/92 p-3">
          <div class="flex flex-col gap-2 lg:flex-row lg:items-center lg:justify-between">
            <div class="min-w-0">
              <p class="text-xs font-black text-amber-200">Response Required</p>
              <p class="text-sm font-semibold text-white mt-1">${_esc(m.round_name || 'Round')} · Match ${_esc(String(m.match_number || ''))}</p>
              <p class="text-xs text-gray-300 mt-1">${_esc(opponent)} proposed ${_esc(proposedAt)}.</p>
            </div>
            <div class="flex flex-wrap gap-2 lg:justify-end">
              <button data-click="HubEngine.respondReschedule" data-click-args='["${matchId}&quot;,&quot;accept"]' class='px-3 py-1.5 rounded-lg border border-[#7fd3a0]/35 bg-[#7fd3a0]/12 text-[#66FFAE] text-xs font-black hover:bg-[#7fd3a0]/20 transition-colors'>Accept</button>
              ${canCounter ? `<button data-click="HubEngine.respondReschedule" data-click-args='["${matchId}&quot;,&quot;counter"]' class='px-3 py-1.5 rounded-lg border border-blue-400/35 bg-blue-400/15 text-blue-100 text-xs font-black hover:bg-blue-400/25 transition-colors'>Propose New Time</button>` : ''}
              <button data-click="HubEngine.respondReschedule" data-click-args='["${matchId}&quot;,&quot;reject"]' class='px-3 py-1.5 rounded-lg border border-[#f0857b]/35 bg-[#f0857b]/12 text-[#FF97AA] text-xs font-black hover:bg-[#f0857b]/20 transition-colors'>Reject</button>
            </div>
          </div>
        </div>`;
    }).join('');

    const overflowCount = incoming.length - 3;
    const overflow = overflowCount > 0
      ? `<p class="text-xs text-gray-500 ">+${overflowCount} more pending reschedule request${overflowCount > 1 ? 's' : ''} in Match Lobby.</p>`
      : '';

    return `
      <div class="mb-4 space-y-2">
        ${cards}
        ${overflow}
      </div>`;
  }

  function _runOverviewCommandAction(rawAction, backendCommand) {
    const action = String(rawAction || 'view_schedule').toLowerCase();
    const command = backendCommand || {};

    if (action === 'open_result_spotlight' || action === 'view_result_spotlight') {
      _openOutcomeSpotlight({ force: true });
      return;
    }

    if (action === 'open_outcome_share' || action === 'share_result') {
      _openOutcomeShareModal();
      return;
    }

    if (action === 'check_in') {
      performCheckIn();
      return;
    }

    if (action === 'open_organizer' && command.cta_url) {
      window.location.assign(command.cta_url);
      return;
    }

    if (action === 'enter_lobby') {
      const targetUrl = command.cta_url || command.match_room_url;
      if (targetUrl) {
        _openMatchRoom(targetUrl);
        return;
      }
      switchTab('matches');
      return;
    }

    if (action === 'respond_reschedule') {
      const matchId = command.match_id || command.matchId;
      if (matchId) {
        respondReschedule(matchId);
        return;
      }
      switchTab('schedule');
      return;
    }

    if (action === 'open_matches' || action === 'view_next_assignment') {
      switchTab('matches');
      return;
    }
    if (action === 'open_prizes') {
      switchTab('prizes');
      return;
    }
    if (action === 'open_results') {
      switchTab('results-achievements');
      return;
    }
    if (action === 'open_bracket') {
      switchTab('bracket');
      return;
    }
    if (action === 'open_standings') {
      switchTab('standings');
      return;
    }
    if (action === 'open_support') {
      switchTab('support');
      return;
    }
    if (action === 'open_announcements') {
      switchTab('announcements');
      return;
    }

    switchTab('schedule');
  }

  function _renderOutcomeCtaButtons(containerEl, ctas, backendCommand, variant) {
    if (!containerEl) return;
    if (variant === 'spotlight') {
      containerEl.innerHTML = '';
      return;
    }
    const rows = Array.isArray(ctas) ? ctas : [];

    const outcomeState = String(backendCommand?.outcome_state || backendCommand?.outcome_experience?.state || '').toLowerCase();
    const iconMap = {
      enter_lobby: 'swords',
      open_bracket: 'git-branch',
      open_matches: 'swords',
      view_next_assignment: 'crosshair',
      open_announcements: 'megaphone',
      open_standings: 'list-ordered',
      open_support: 'life-buoy',
      open_result_spotlight: 'sparkles',
      open_outcome_share: 'send',
      share_result: 'send',
    };

    const normalizeRows = (inputRows) => {
      const unique = new Map();
      inputRows.forEach((cta) => {
        const action = String(cta?.action || '').trim().toLowerCase();
        if (!action || unique.has(action)) return;
        const label = String(cta?.label || action || 'Open').trim() || 'Open';
        unique.set(action, { action, label });
      });
      return Array.from(unique.values());
    };

    let actionRows = [];
    if (variant === 'spotlight') {
      const spotlightRows = normalizeRows(rows.filter((cta) => {
        const action = String(cta?.action || '').toLowerCase();
        return action !== 'open_outcome_share' && action !== 'share_result';
      }));

      const priorityOrder = outcomeState === 'eliminated'
        ? ['open_standings', 'open_bracket', 'open_support', 'open_announcements', 'open_matches']
        : ['enter_lobby', 'open_matches', 'view_next_assignment', 'open_bracket', 'open_announcements', 'open_standings', 'open_support'];

      const seenActions = new Set();
      priorityOrder.forEach((action) => {
        const row = spotlightRows.find((item) => item.action === action);
        if (!row || seenActions.has(action)) return;
        seenActions.add(action);
        actionRows.push(row);
      });

      spotlightRows.forEach((row) => {
        if (seenActions.has(row.action)) return;
        seenActions.add(row.action);
        actionRows.push(row);
      });

      if (!actionRows.length) {
        actionRows.push({
          action: outcomeState === 'eliminated' ? 'open_standings' : 'open_bracket',
          label: outcomeState === 'eliminated' ? 'View Standings' : 'View Bracket',
        });
      }

      actionRows = actionRows.slice(0, 2);
    } else {
      actionRows = normalizeRows(rows).slice(0, 4);
    }

    containerEl.innerHTML = actionRows.map((cta, index) => {
      const action = String(cta?.action || '').trim().toLowerCase();
      const label = String(cta?.label || action || 'Open').trim() || 'Open';
      const icon = iconMap[action] || 'arrow-up-right';
      const buttonClass = variant === 'spotlight'
        ? `hub-outcome-cta-btn ${index === 0 ? 'primary' : 'secondary'}`
        : 'hub-outcome-cta-btn secondary';
      return `<button type="button" data-outcome-action="${_esc(action)}" class="${buttonClass}"><i data-lucide="${icon}" class="w-3.5 h-3.5"></i><span>${_esc(label)}</span></button>`;
    }).join('');

    Array.from(containerEl.querySelectorAll('[data-outcome-action]')).forEach((btn) => {
      btn.onclick = () => {
        const action = btn.getAttribute('data-outcome-action');
        _runOverviewCommandAction(action, backendCommand);
      };
    });

    if (typeof lucide !== 'undefined') {
      lucide.createIcons();
    }
  }

  function _resolveOutcomeMatchContext(backendCommand, source, target) {
    const allMatches = [
      ...((source && Array.isArray(source.active_matches)) ? source.active_matches : []),
      ...((source && Array.isArray(source.match_history)) ? source.match_history : []),
    ];

    const desiredId = String(backendCommand?.match_id || '').trim();
    let selected = null;
    if (desiredId) {
      selected = allMatches.find((item) => String(item?.id || '') === desiredId) || null;
    }
    if (!selected && target) {
      selected = target;
    }
    if (!selected) {
      selected = allMatches.find((item) => ['completed', 'forfeit', 'disputed', 'pending_result'].includes(String(item?.state || '').toLowerCase())) || null;
    }

    const opponentName = String(
      backendCommand?.opponent_name
      || selected?.opponent_name
      || selected?.p2_name
      || selected?.p1_name
      || 'Pending Opponent'
    ).trim();

    const yourScore = selected?.your_score;
    const oppScore = selected?.opponent_score;
    const p1Score = selected?.p1_score;
    const p2Score = selected?.p2_score;
    const hasPerspectiveScore = Number.isFinite(Number(yourScore)) && Number.isFinite(Number(oppScore));
    const hasPairScore = Number.isFinite(Number(p1Score)) && Number.isFinite(Number(p2Score));
    const scoreline = hasPerspectiveScore
      ? `${yourScore} - ${oppScore}`
      : (hasPairScore ? `${p1Score} - ${p2Score}` : 'Awaiting Verification');

    const stageParts = [];
    if (backendCommand?.match_stage_label || selected?.stage_label || selected?.match_stage_label) {
      stageParts.push(backendCommand?.match_stage_label || selected?.stage_label || selected?.match_stage_label);
    }
    if (backendCommand?.match_round_name || selected?.round_name) {
      stageParts.push(backendCommand?.match_round_name || selected?.round_name);
    }
    if (backendCommand?.match_number || selected?.match_number) {
      stageParts.push(`Match #${backendCommand?.match_number || selected?.match_number}`);
    }

    return {
      selected,
      opponentName,
      scoreline,
      stageText: stageParts.join(' · ') || 'Bracket Stage',
    };
  }

  function _renderOutcomeExperience(backendCommand, context = {}) {
    const spotlight = document.getElementById('hub-overview-outcome-spotlight');
    const heroSpotlightBtn = document.getElementById('hub-overview-spotlight-btn');
    const spotlightState = document.getElementById('hub-overview-outcome-spotlight-state');
    const spotlightIcon = document.getElementById('hub-overview-outcome-spotlight-icon');
    const spotlightTitle = document.getElementById('hub-overview-outcome-spotlight-title');
    const spotlightBody = document.getElementById('hub-overview-outcome-spotlight-body');
    const spotlightStage = document.getElementById('hub-overview-outcome-spotlight-stage');
    const spotlightPlayer = document.getElementById('hub-overview-outcome-spotlight-player');
    const spotlightOpponent = document.getElementById('hub-overview-outcome-spotlight-opponent');
    const spotlightScore = document.getElementById('hub-overview-outcome-spotlight-score');
    const spotlightTournament = document.getElementById('hub-overview-outcome-spotlight-tournament');
    const spotlightDismiss = document.getElementById('hub-overview-outcome-spotlight-dismiss');

    const experience = backendCommand && typeof backendCommand === 'object'
      ? (backendCommand.outcome_experience || null)
      : null;
    _latestOutcomeCommand = backendCommand || null;
    _latestOutcomeContext = context || null;

    if (!experience || !experience.enabled) {
      _outcomeSharePayload = null;
      if (heroSpotlightBtn) {
        heroSpotlightBtn.classList.add('hidden');
      }
      if (spotlight) {
        _dismissOutcomeSpotlight({ persist: false });
        spotlight.removeAttribute('data-outcome-key');
        spotlight.removeAttribute('data-outcome-state');
      }
      return;
    }

    const state = String(experience.state || backendCommand?.outcome_state || '').toLowerCase();
    const key = String(experience.key || '').trim();
    const spotlightData = experience.spotlight || {};
    const persistentData = experience.persistent || {};
    const tournamentName = String(_shell?.dataset.tournamentName || spotlightTournament?.textContent || '').trim();
    const gameName = String(_shell?.dataset.gameName || '').trim();
    const titleText = String(spotlightData.title || persistentData.title || (state === 'eliminated' ? 'Run Complete' : 'Victory Confirmed'));
    const bodyText = String(spotlightData.body || persistentData.body || backendCommand?.subtitle || '');
    const suggestion = String(experience.community_post_suggestion || '').trim();
    const outcomeContext = _resolveOutcomeMatchContext(backendCommand, context?.source || null, context?.target || null);

    const fallbackCaption = [
      titleText,
      tournamentName,
      gameName,
    ].filter(Boolean).join(' | ');

    _outcomeSharePayload = {
      title: titleText,
      body: bodyText,
      caption: suggestion || fallbackCaption,
    };

    const spotlightEnabled = Boolean(spotlightData.enabled);
    if (heroSpotlightBtn) {
      const canOpenSpotlight = Boolean(spotlightEnabled && key);
      heroSpotlightBtn.classList.toggle('hidden', !canOpenSpotlight);
      heroSpotlightBtn.classList.toggle('is-fresh', Boolean(canOpenSpotlight && !_isOutcomeDismissed(key)));
      heroSpotlightBtn.innerHTML = '<i data-lucide="sparkles" class="w-4 h-4"></i><span>Reveal</span>';
      heroSpotlightBtn.onclick = canOpenSpotlight
        ? () => _openOutcomeSpotlight({ force: true })
        : null;
    }

    if (!spotlight) {
      return;
    }

    if (!spotlightEnabled || !key) {
      _dismissOutcomeSpotlight({ persist: false });
      return;
    }

    spotlight.dataset.outcomeKey = key;
    spotlight.setAttribute('data-outcome-state', state || 'neutral');

    if (spotlightState) {
      spotlightState.textContent = String(spotlightData.stat_line || (state === 'eliminated' ? 'Run Complete' : 'Advanced'));
    }
    if (spotlightIcon) {
      if (state === 'eliminated') {
        spotlightIcon.innerHTML = '<i data-lucide="shield" class="w-6 h-6"></i>';
      } else {
        spotlightIcon.innerHTML = '<i data-lucide="trophy" class="w-6 h-6"></i>';
      }
    }
    if (spotlightTitle) {
      spotlightTitle.textContent = titleText;
    }
    if (spotlightStage) {
      spotlightStage.textContent = outcomeContext.stageText;
    }
    if (spotlightBody) {
      spotlightBody.textContent = bodyText;
    }
    if (spotlightPlayer) {
      spotlightPlayer.textContent = _shell?.dataset.username || spotlightPlayer.textContent || 'Competitor';
    }
    if (spotlightTournament) {
      spotlightTournament.textContent = tournamentName || spotlightTournament.textContent || 'Tournament';
    }
    if (spotlightOpponent) {
      spotlightOpponent.textContent = `vs ${outcomeContext.opponentName}`;
    }
    if (spotlightScore) {
      spotlightScore.textContent = outcomeContext.scoreline;
    }
    if (spotlightDismiss) {
      spotlightDismiss.setAttribute('aria-label', String(spotlightData.dismiss_label || 'Close spotlight'));
    }
    _applyOverviewGameBranding();

    if (typeof lucide !== 'undefined') {
      lucide.createIcons();
    }
  }

  function _setOverviewBadgeTone(el, tone, label) {
    if (!el) return;
    const safeTone = ['danger', 'success', 'warning', 'info'].includes(tone) ? tone : 'info';
    const toneClass = OVERVIEW_BADGE_TONE_CLASS[safeTone] || OVERVIEW_BADGE_TONE_CLASS.info;
    el.className = `${OVERVIEW_BADGE_BASE_CLASS} ${toneClass}`.trim();
    el.textContent = label || 'Standby';
  }

  function _renderOverviewHeroTitle(titleEl, rawTitle, outcomeState = '') {
    if (!titleEl) return;

    const titleText = String(rawTitle || '').trim() || 'Standby';
    const words = titleText.split(/\s+/).filter(Boolean);
    if (words.length < 2 || titleText.includes(':') || titleText.includes('/')) {
      titleEl.textContent = titleText;
      return;
    }

    const state = String(outcomeState || '').toLowerCase();
    const normalizedWords = words.map((word) => word.replace(/[^A-Za-z]/g, '').toLowerCase());
    let accentIndex = words.length - 1;

    if (state === 'advanced') {
      const preferred = ['bracket', 'qualified', 'advanced', 'advance'];
      const idx = normalizedWords.findIndex((word) => preferred.includes(word));
      if (idx >= 0) accentIndex = idx;
    } else if (state === 'eliminated') {
      const preferred = ['eliminated', 'complete', 'closed', 'out'];
      const idx = normalizedWords.findIndex((word) => preferred.includes(word));
      if (idx >= 0) accentIndex = idx;
    }

    const accentWord = words[accentIndex] || '';
    if (!/^[A-Za-z][A-Za-z0-9_-]{1,}$/.test(accentWord)) {
      titleEl.textContent = titleText;
      return;
    }

    const leadText = words.slice(0, accentIndex).join(' ');
    const tailText = words.slice(accentIndex + 1).join(' ');
    const accentClass = state === 'advanced'
      ? 'is-advanced'
      : state === 'eliminated'
        ? 'is-eliminated'
        : (state === 'live' || state === 'ready')
          ? 'is-live'
          : (state === 'pending' || state === 'standby' || state === 'waiting')
            ? 'is-pending'
            : (state === 'season_complete' || state === 'complete')
              ? 'is-complete'
              : 'is-neutral';

    const htmlChunks = [];
    if (leadText) {
      htmlChunks.push(`<span class="hub-overview-hero-title-main">${_esc(leadText)}</span>`);
    }
    htmlChunks.push(`<span class="hub-overview-hero-title-accent ${accentClass}">${_esc(accentWord)}</span>`);
    if (tailText) {
      htmlChunks.push(`<span class="hub-overview-hero-title-main">${_esc(tailText)}</span>`);
    }
    titleEl.innerHTML = htmlChunks.join(' ');
  }

  function _setOverviewPrimaryAction(buttonEl, config = {}, backendCommand = null) {
    config = _withoutEmptyBracket(config);
    if (!buttonEl) return;
    const action = String(config.action || 'view_schedule').toLowerCase();
    const label = String(config.label || 'View Schedule');
    const tone = ['danger', 'success', 'warning', 'info'].includes(config.tone) ? config.tone : 'info';
    const disabled = Boolean(config.disabled);
    const iconMap = {
      check_in: 'shield-alert',
      enter_lobby: 'swords',
      open_matches: 'crosshair',
      open_results: 'trophy',
      open_bracket: 'git-branch',
      open_standings: 'list-ordered',
      open_support: 'life-buoy',
      open_announcements: 'megaphone',
      respond_reschedule: 'clock-3',
      view_schedule: 'calendar',
      open_organizer: 'settings-2',
      open_result_spotlight: 'sparkles',
      open_outcome_share: 'send',
    };
    const icon = config.icon || iconMap[action] || 'calendar';

    buttonEl.className = OVERVIEW_PRIMARY_BTN_BASE_CLASS;
    buttonEl.dataset.tone = tone;
    buttonEl.dataset.hubAction = action;
    ['data-click', 'data-click-args', 'data-click-href'].forEach((name) => buttonEl.removeAttribute(name));
    buttonEl.disabled = disabled;
    buttonEl.innerHTML = `<i data-lucide="${icon}" class="w-4 h-4"></i><span>${_esc(label)}</span>`;
    buttonEl.onclick = () => {
      if (buttonEl.disabled) return;
      if (typeof config.onClick === 'function') {
        config.onClick();
        return;
      }
      _runOverviewCommandAction(action, backendCommand || {});
    };
  }

  // Before the playoffs are drawn there is no bracket to open: send the player to their group.
  function _withoutEmptyBracket(config = {}) {
    if (String(config.action || '').toLowerCase() !== 'open_bracket' || !_shell?.dataset.groupsOnly) return config;
    return { ...config, action: 'open_standings', label: 'View groups', icon: 'list-ordered', onClick: () => switchTab('standings') };
  }

  function _setOverviewSecondaryAction(buttonEl, config = {}, backendCommand = null) {
    config = _withoutEmptyBracket(config);
    if (!buttonEl) return;
    const show = config.show !== false;
    const variantClass = config.variant === 'tertiary' ? OVERVIEW_TERTIARY_BTN_CLASS : OVERVIEW_SECONDARY_BTN_CLASS;
    buttonEl.className = show ? variantClass : `${variantClass} hidden`;
    if (!show) {
      buttonEl.onclick = null;
      return;
    }

    const action = String(config.action || 'open_matches').toLowerCase();
    const label = String(config.label || 'View Next Assignment');
    const iconMap = {
      open_matches: 'crosshair',
      open_bracket: 'git-branch',
      open_standings: 'list-ordered',
      open_support: 'life-buoy',
      open_announcements: 'megaphone',
      open_result_spotlight: 'sparkles',
      open_outcome_share: 'send',
    };
    const icon = config.icon || iconMap[action] || 'arrow-right';

    buttonEl.dataset.hubAction = action;
    buttonEl.innerHTML = `<i data-lucide="${icon}" class="w-4 h-4"></i><span>${_esc(label)}</span>`;
    buttonEl.onclick = () => {
      if (typeof config.onClick === 'function') {
        config.onClick();
        return;
      }
      _runOverviewCommandAction(action, backendCommand || {});
    };
  }

  function _matchFormToken(match) {
    const explicitWin = match?.is_winner;
    if (explicitWin === true) return 'W';
    if (explicitWin === false) return 'L';

    const yourScore = Number(match?.your_score);
    const oppScore = Number(match?.opponent_score);
    if (Number.isFinite(yourScore) && Number.isFinite(oppScore)) {
      if (yourScore > oppScore) return 'W';
      if (yourScore < oppScore) return 'L';
      return 'D';
    }

    if (match?.is_staff_view) {
      const p1Score = Number(match?.p1_score);
      const p2Score = Number(match?.p2_score);
      if (Number.isFinite(p1Score) && Number.isFinite(p2Score)) {
        if (p1Score > p2Score) return 'W';
        if (p1Score < p2Score) return 'L';
        return 'D';
      }
    }

    const result = String(match?.result || match?.outcome || '').toLowerCase();
    if (result.includes('win')) return 'W';
    if (result.includes('loss') || result.includes('lose')) return 'L';
    if (result.includes('draw') || result.includes('tie')) return 'D';
    return '-';
  }

  function _rerenderOverviewIntelFromCache() {
    const source = _matchesCache || {};
    const allMatches = [
      ...(Array.isArray(source.active_matches) ? source.active_matches : []),
      ...(Array.isArray(source.match_history) ? source.match_history : []),
    ];
    const target = _pickOverviewTargetMatch(allMatches);
    _renderOverviewIntelligence(target, source, _lastPolledState);
  }

  function setOverviewIntelView(view = 'auto') {
    const normalized = String(view || '').toLowerCase();
    if (normalized === 'my' || normalized === 'opponent') {
      _overviewIntelViewMode = normalized;
    } else {
      _overviewIntelViewMode = 'auto';
    }
    _rerenderOverviewIntelFromCache();
  }

  function _renderOverviewIntelligence(target, source, stateData = null) {
    const opponentEl = document.getElementById('hub-overview-intel-opponent');
    const stageEl = document.getElementById('hub-overview-intel-stage');
    const kickerEl = document.getElementById('hub-overview-intel-kicker');
    const microLabelEl = document.getElementById('hub-overview-intel-micro-label');
    const formLabelEl = document.querySelector('#hub-overview-intel-card .hub-overview-intel-form-label');
    const formEl = document.getElementById('hub-overview-intel-form');
    const winrateEl = document.getElementById('hub-overview-intel-stat-winrate');
    const recordEl = document.getElementById('hub-overview-intel-stat-record');
    const liveEl = document.getElementById('hub-overview-intel-stat-live');
    const winrateLabelEl = document.getElementById('hub-overview-intel-stat-winrate-label');
    const recordLabelEl = document.getElementById('hub-overview-intel-stat-record-label');
    const liveLabelEl = document.getElementById('hub-overview-intel-stat-live-label');
    const signalsEl = document.getElementById('hub-overview-intel-signals');
    const noteTitleEl = document.getElementById('hub-overview-intel-note-title');
    const noteEl = document.getElementById('hub-overview-intel-note');
    const intelAvatarEl = document.getElementById('hub-overview-intel-avatar');
    const intelAvatarFallbackEl = document.getElementById('hub-overview-intel-avatar-fallback');
    const toggleMyBtn = document.getElementById('hub-overview-intel-toggle-my');
    const toggleOpponentBtn = document.getElementById('hub-overview-intel-toggle-opponent');
    if (!opponentEl || !stageEl || !formEl || !winrateEl || !recordEl || !liveEl || !noteEl) {
      return;
    }

    const getPathValue = (obj, path) => {
      if (!obj || !path) return undefined;
      return String(path)
        .split('.')
        .reduce((acc, key) => (acc && Object.prototype.hasOwnProperty.call(acc, key) ? acc[key] : undefined), obj);
    };

    const firstNonEmptyValue = (...values) => {
      for (const value of values) {
        if (value === null || value === undefined) continue;
        const text = String(value).trim();
        if (text) return value;
      }
      return '';
    };

    const readNumber = (value) => {
      if (value === null || value === undefined || value === '') return null;
      const parsed = Number(String(value).replace(/[^0-9.-]/g, ''));
      return Number.isFinite(parsed) ? parsed : null;
    };

    const normalizeMetric = (value, { percent = false, precision = 1 } = {}) => {
      const text = String(value ?? '').trim();
      if (!text) return '';
      if (percent) {
        if (text.includes('%')) return text;
        const percentNum = readNumber(text);
        if (percentNum === null) return '';
        return `${Math.round(percentNum)}%`;
      }
      const asNumber = readNumber(text);
      if (asNumber === null) return text;
      if (Number.isInteger(asNumber)) return String(asNumber);
      return asNumber.toFixed(precision);
    };

    const averageFromHistory = (paths, { precision = 1 } = {}) => {
      const values = [];
      orderedHistory.forEach((match) => {
        const raw = firstNonEmptyValue(...paths.map((path) => getPathValue(match, path)));
        const parsed = readNumber(raw);
        if (parsed !== null) values.push(parsed);
      });
      if (!values.length) return '';
      const avg = values.reduce((sum, v) => sum + v, 0) / values.length;
      return Number.isInteger(avg) ? String(avg) : avg.toFixed(precision);
    };

    const sumFromHistory = (paths) => {
      let total = 0;
      let found = false;
      orderedHistory.forEach((match) => {
        const raw = firstNonEmptyValue(...paths.map((path) => getPathValue(match, path)));
        const parsed = readNumber(raw);
        if (parsed === null) return;
        total += parsed;
        found = true;
      });
      return found ? total : null;
    };

    const ratioFromHistory = (numeratorPaths, denominatorPaths, precision = 2) => {
      const numerator = sumFromHistory(numeratorPaths);
      const denominator = sumFromHistory(denominatorPaths);
      if (numerator === null || denominator === null || denominator <= 0) return '';
      const ratio = numerator / denominator;
      return Number.isInteger(ratio) ? String(ratio) : ratio.toFixed(precision);
    };

    const resolveTargetMetric = (paths, opts = {}) => {
      if (!target || typeof target !== 'object') return '';
      const raw = firstNonEmptyValue(...paths.map((path) => getPathValue(target, path)));
      return normalizeMetric(raw, opts);
    };

    const normalizeAvatarCandidateUrl = (value) => {
      const raw = String(value || '').trim();
      if (!raw) return '';

      if (/^(?:https?:|data:|blob:)/i.test(raw)) return raw;
      if (raw.startsWith('//')) return `${window.location.protocol}${raw}`;
      if (raw.startsWith('/')) return raw;

      const cleaned = raw.replace(/^\.\/?/, '');
      if (!cleaned) return '';
      if (cleaned.startsWith('user_avatars/') || cleaned.startsWith('team_logos/')) {
        return `/media/${cleaned}`;
      }
      return `/${cleaned}`;
    };

    const areAvatarUrlsEqual = (left, right) => {
      const a = normalizeAvatarCandidateUrl(left);
      const b = normalizeAvatarCandidateUrl(right);
      return Boolean(a && b && a === b);
    };

    const resolveNavbarAvatarUrl = () => {
      const el = document.querySelector('#hub-navbar a[href="/dashboard/"] img');
      return normalizeAvatarCandidateUrl(el?.getAttribute('src') || '');
    };

    const resolveSelfAvatarUrl = (match) => {
      const navbarAvatar = resolveNavbarAvatarUrl();
      if (!match || typeof match !== 'object') return navbarAvatar;

      const opponentLogo = normalizeAvatarCandidateUrl(match.opponent_logo_url);
      const p1Logo = normalizeAvatarCandidateUrl(match.p1_logo_url);
      const p2Logo = normalizeAvatarCandidateUrl(match.p2_logo_url);

      if (opponentLogo && p1Logo && areAvatarUrlsEqual(opponentLogo, p1Logo) && p2Logo) {
        return p2Logo;
      }
      if (opponentLogo && p2Logo && areAvatarUrlsEqual(opponentLogo, p2Logo) && p1Logo) {
        return p1Logo;
      }

      const sideCandidates = [p1Logo, p2Logo]
        .filter(Boolean)
        .filter((url) => !areAvatarUrlsEqual(url, opponentLogo));

      const candidates = [
        match.profile_avatar_url,
        match.avatar_url,
        navbarAvatar,
        ...sideCandidates,
        match.team_avatar_url,
        match.logo_url,
        match.team_logo_url,
      ];

      for (const candidate of candidates) {
        const normalized = normalizeAvatarCandidateUrl(candidate);
        if (normalized) return normalized;
      }
      return '';
    };

    const resolveOpponentAvatarUrl = (match) => {
      if (!match || typeof match !== 'object') return '';

      const directCandidates = [
        match.opponent_avatar_url,
        match.opponent_profile_avatar_url,
        match.opponent_logo_url,
        match.opponent_photo_url,
      ];
      for (const candidate of directCandidates) {
        const normalized = normalizeAvatarCandidateUrl(candidate);
        if (normalized) return normalized;
      }

      const inferredSelf = resolveSelfAvatarUrl(match);
      const sideCandidates = [
        match.p1_logo_url,
        match.p2_logo_url,
      ]
        .map((url) => normalizeAvatarCandidateUrl(url))
        .filter(Boolean)
        .filter((url) => !areAvatarUrlsEqual(url, inferredSelf));
      if (sideCandidates.length) {
        return sideCandidates[0];
      }

      const fallbackCandidates = [
        match.team_logo_url,
        match.team_avatar_url,
        match.logo_url,
        match.avatar_url,
      ];
      for (const candidate of fallbackCandidates) {
        const normalized = normalizeAvatarCandidateUrl(candidate);
        if (normalized && !areAvatarUrlsEqual(normalized, inferredSelf)) return normalized;
      }
      return '';
    };

    const resolveIntelAvatarUrl = (match, preference = 'auto') => {
      const mode = String(preference || 'auto').toLowerCase();
      if (mode === 'self') {
        return resolveSelfAvatarUrl(match);
      }
      if (mode === 'opponent') {
        return resolveOpponentAvatarUrl(match);
      }
      return resolveOpponentAvatarUrl(match) || resolveSelfAvatarUrl(match);
    };

    const syncIntelAvatar = (displayName, match, preference = 'auto') => {
      if (!intelAvatarEl && !intelAvatarFallbackEl) return;

      const avatarShell = intelAvatarEl ? intelAvatarEl.closest('.hub-overview-intel-avatar') : null;

      const safeName = String(displayName || '').trim();
      const initials = safeName
        ? safeName
            .split(/\s+/)
            .filter(Boolean)
            .slice(0, 2)
            .map((part) => part.charAt(0))
            .join('')
            .toUpperCase()
        : 'OP';

      if (intelAvatarFallbackEl) {
        intelAvatarFallbackEl.textContent = initials || 'OP';
      }

      if (!intelAvatarEl) return;

      const avatarUrl = resolveIntelAvatarUrl(match, preference);
      if (avatarUrl && !_brokenAvatarUrls.has(avatarUrl)) {
        intelAvatarEl.onerror = null;
        intelAvatarEl.src = avatarUrl;
        intelAvatarEl.alt = safeName ? `${safeName} avatar` : 'Intel avatar';
        intelAvatarEl.classList.remove('hidden');
        if (avatarShell) {
          avatarShell.classList.add('has-image');
        }
        if (intelAvatarFallbackEl) {
          intelAvatarFallbackEl.classList.add('hidden');
        }
        intelAvatarEl.onerror = () => {
          _markAvatarUrlBroken(avatarUrl);
          intelAvatarEl.removeAttribute('src');
          intelAvatarEl.classList.add('hidden');
          if (intelAvatarFallbackEl) {
            intelAvatarFallbackEl.classList.remove('hidden');
          }
        };
        return;
      }

      intelAvatarEl.removeAttribute('src');
      intelAvatarEl.classList.add('hidden');
      if (avatarShell) {
        avatarShell.classList.remove('has-image');
      }
      if (intelAvatarFallbackEl) {
        intelAvatarFallbackEl.classList.remove('hidden');
      }
    };

    const normalizeFormTokens = (tokens) => {
      const normalized = Array.isArray(tokens)
        ? tokens
            .map((token) => String(token || '').trim().toUpperCase())
            .map((token) => (token === 'W' || token === 'L' || token === 'D' ? token : '-'))
        : [];
      while (normalized.length < 4) {
        normalized.push('-');
      }
      return normalized.slice(0, 4);
    };

    const renderFormTokens = (tokens) => {
      const normalized = normalizeFormTokens(tokens);
      formEl.innerHTML = normalized
        .map((token) => {
          if (token === 'W') return `<span class="${OVERVIEW_FORM_PILL_CLASS.win}">W</span>`;
          if (token === 'L') return `<span class="${OVERVIEW_FORM_PILL_CLASS.loss}">L</span>`;
          if (token === 'D') return `<span class="${OVERVIEW_FORM_PILL_CLASS.draw}">D</span>`;
          return `<span class="${OVERVIEW_FORM_PILL_CLASS.muted}">-</span>`;
        })
        .join('');
    };

    const branding = _resolveOverviewGameBranding();
    const gameKey = String(branding?.normalized || '').toLowerCase();
    const username = String(_shell?.dataset.username || '').trim();

    const resolveGameProfile = (key) => {
      const value = String(key || '').toLowerCase();
      if (['efootball', 'pes', 'proevolutionsoccer', 'fifa', 'fc24'].some((item) => value.includes(item))) {
        return 'football';
      }
      if (['valorant', 'cs2', 'csgo', 'rainbowsix', 'r6'].some((item) => value.includes(item))) {
        return 'tactical';
      }
      if (['pubg', 'pubgm', 'pubgmobile', 'freefire', 'ff', 'fortnite', 'apex'].some((item) => value.includes(item))) {
        return 'battle-royale';
      }
      if (['dota', 'dota2', 'league', 'lol'].some((item) => value.includes(item))) {
        return 'moba';
      }
      return 'generic';
    };

    const gameProfile = resolveGameProfile(gameKey);
    const intelCardEl = document.getElementById('hub-overview-intel-card');
    if (intelCardEl) {
      intelCardEl.setAttribute('data-intel-game-profile', gameProfile);
    }

    const historyMatches = Array.isArray(source?.match_history) ? source.match_history : [];
    const orderedHistory = historyMatches.slice().sort((a, b) => {
      const aDate = _toValidDate(a?.scheduled_at);
      const bDate = _toValidDate(b?.scheduled_at);
      const aTs = aDate ? aDate.getTime() : 0;
      const bTs = bDate ? bDate.getTime() : 0;
      if (aTs !== bTs) return aTs - bTs;
      return Number(a?.id || 0) - Number(b?.id || 0);
    });

    const latestHistory = orderedHistory.length ? orderedHistory[orderedHistory.length - 1] : null;
    const tournamentStatus = String(stateData?.tournament_status || _shell?.dataset.tournamentStatus || '').toLowerCase();
    const outcomeState = String(stateData?.command_center?.outcome_state || stateData?.command_center?.outcome_experience?.state || '').toLowerCase();
    const runEnded = outcomeState === 'eliminated' || ['completed', 'complete', 'finished', 'closed', 'archived'].includes(tournamentStatus);

    const resolveOpponentIdentity = (match) => {
      if (!match || typeof match !== 'object') {
        return { name: '', isVerified: false };
      }

      let name = String(match?.opponent_name || '').trim();
      const p1Name = String(match?.p1_name || '').trim();
      const p2Name = String(match?.p2_name || '').trim();
      const userLower = username.toLowerCase();

      if (!name) {
        const candidates = [p1Name, p2Name].filter(Boolean);
        const external = candidates.find((candidate) => String(candidate).toLowerCase() !== userLower);
        name = external || candidates[0] || '';
      }

      const lowered = String(name || '').toLowerCase();
      const isPlaceholder = !name
        || lowered === 'tbd'
        || lowered.includes('awaiting')
        || lowered.includes('pending');

      return {
        name: name || 'Stand By',
        isVerified: !isPlaceholder,
      };
    };

    const formatMatchContext = (match) => {
      if (!match || typeof match !== 'object') return '';
      const parts = [];
      if (match?.stage_label || match?.match_stage_label) parts.push(match.stage_label || match.match_stage_label);
      if (match?.round_name) parts.push(match.round_name);
      if (match?.match_number) parts.push(`Match #${match.match_number}`);
      return parts.join(' · ');
    };

    const resolveLastResult = (match) => {
      const token = _matchFormToken(match);
      if (token === 'W') return 'Win';
      if (token === 'L') return 'Loss';
      if (token === 'D') return 'Draw';
      return '—';
    };

    const resolveScoreline = (match) => {
      if (!match || typeof match !== 'object') return '—';
      const yourScore = readNumber(match?.your_score);
      const oppScore = readNumber(match?.opponent_score);
      if (yourScore !== null && oppScore !== null) return `${yourScore}-${oppScore}`;
      const p1Score = readNumber(match?.p1_score);
      const p2Score = readNumber(match?.p2_score);
      if (p1Score !== null && p2Score !== null) return `${p1Score}-${p2Score}`;
      return '—';
    };

    const extractOpponentFormTokens = (match) => {
      if (!match || typeof match !== 'object') return ['-', '-', '-', '-'];
      const candidates = [
        match.opponent_recent_form,
        match.opponent_form,
        match.opponent_last_results,
      ];

      for (const candidate of candidates) {
        if (Array.isArray(candidate) && candidate.length) {
          return normalizeFormTokens(candidate);
        }
        if (typeof candidate === 'string' && candidate.trim()) {
          const split = candidate
            .split(/[^a-zA-Z]+/)
            .filter(Boolean)
            .map((token) => token.trim().toUpperCase());
          if (split.length) {
            return normalizeFormTokens(split);
          }
        }
      }

      return ['-', '-', '-', '-'];
    };

    const scorePairFor = (match) => {
      if (!match) return null;

      const yourScore = Number(match?.your_score);
      const oppScore = Number(match?.opponent_score);
      if (Number.isFinite(yourScore) && Number.isFinite(oppScore)) {
        return { scored: yourScore, conceded: oppScore };
      }

      const p1Score = Number(match?.p1_score);
      const p2Score = Number(match?.p2_score);
      if (Number.isFinite(p1Score) && Number.isFinite(p2Score)) {
        return { scored: p1Score, conceded: p2Score };
      }

      return null;
    };

    const scoredHistory = orderedHistory
      .map((item) => {
        const pair = scorePairFor(item);
        if (!pair) return null;
        return { ...pair, token: _matchFormToken(item) };
      })
      .filter(Boolean);

    let wins = 0;
    let losses = 0;
    let draws = 0;
    orderedHistory.forEach((item) => {
      const token = _matchFormToken(item);
      if (token === 'W') wins += 1;
      if (token === 'L') losses += 1;
      if (token === 'D') draws += 1;
    });

    const myRecentTokens = orderedHistory.slice(-4).reverse().map((item) => _matchFormToken(item));

    const resolvedMatches = wins + losses + draws;
    const decisiveMatches = wins + losses;
    const totalGoals = scoredHistory.reduce((sum, row) => sum + row.scored, 0);
    const cleanSheets = scoredHistory.filter((row) => row.conceded === 0).length;
    const avgGoals = scoredHistory.length ? (totalGoals / scoredHistory.length).toFixed(1) : '';

    const myWinRate = resolvedMatches > 0
      ? `${decisiveMatches > 0 ? Math.round((wins / decisiveMatches) * 100) : 0}%`
      : 'Awaiting Data';
    const hasReliableHistory = resolvedMatches > 0;

    const makePendingStats = (base) => ({
      ...base,
      winrateValue: '—',
      recordValue: '—',
      liveValue: '—',
    });

    const resolvePlayerStats = () => {
      if (gameProfile === 'football') {
        return {
          winrateLabel: 'Win Rate',
          recordLabel: 'Avg Goals / Match',
          liveLabel: 'Clean Sheets',
          winrateValue: hasReliableHistory ? myWinRate : '—',
          recordValue: hasReliableHistory ? (avgGoals || 'N/A') : '—',
          liveValue: hasReliableHistory ? String(cleanSheets) : '—',
        };
      }

      if (gameProfile === 'tactical') {
        const avgRounds = averageFromHistory([
          'your_avg_rounds_won',
          'stats.avg_rounds_won',
          'player_stats.avg_rounds_won',
          'avg_rounds_won',
        ]);
        const kdFromRows = averageFromHistory([
          'your_kd',
          'stats.kd',
          'player_stats.kd',
          'kd_ratio',
          'your_kd_ratio',
        ], { precision: 2 });
        const kdFromTotals = ratioFromHistory(
          ['your_kills', 'kills', 'stats.kills', 'player_stats.kills'],
          ['your_deaths', 'deaths', 'stats.deaths', 'player_stats.deaths'],
          2,
        );
        return {
          winrateLabel: 'Win Rate',
          recordLabel: 'Avg Rounds Won / Match',
          liveLabel: 'K/D',
          winrateValue: hasReliableHistory ? myWinRate : '—',
          recordValue: avgRounds || (hasReliableHistory ? (avgGoals || 'N/A') : '—'),
          liveValue: kdFromRows || kdFromTotals || '—',
        };
      }

      if (gameProfile === 'battle-royale') {
        const avgPlacement = averageFromHistory([
          'your_avg_placement',
          'placement',
          'stats.placement',
          'player_stats.placement',
        ]);
        const avgKills = averageFromHistory([
          'your_avg_kills',
          'your_kills',
          'kills',
          'stats.kills',
          'player_stats.kills',
        ]);
        return {
          winrateLabel: 'Win Rate',
          recordLabel: 'Avg Placement',
          liveLabel: 'Avg Kills / Match',
          winrateValue: hasReliableHistory ? myWinRate : '—',
          recordValue: avgPlacement || '—',
          liveValue: avgKills || '—',
        };
      }

      if (gameProfile === 'moba') {
        const avgKills = averageFromHistory([
          'your_avg_kills',
          'your_kills',
          'kills',
          'stats.kills',
          'player_stats.kills',
        ]);
        const kdaFromRows = averageFromHistory([
          'your_kda',
          'stats.kda',
          'player_stats.kda',
        ], { precision: 2 });
        const kdaFromTotals = ratioFromHistory(
          ['your_kills', 'kills', 'stats.kills', 'player_stats.kills'],
          ['your_deaths', 'deaths', 'stats.deaths', 'player_stats.deaths'],
          2,
        );
        return {
          winrateLabel: 'Win Rate',
          recordLabel: 'Avg Kills / Match',
          liveLabel: 'KDA',
          winrateValue: hasReliableHistory ? myWinRate : '—',
          recordValue: avgKills || '—',
          liveValue: kdaFromRows || kdaFromTotals || '—',
        };
      }

      return {
        winrateLabel: 'Win Rate',
        recordLabel: 'Avg Score / Match',
        liveLabel: 'Matches Played',
        winrateValue: hasReliableHistory ? myWinRate : '—',
        recordValue: hasReliableHistory ? (avgGoals || 'N/A') : '—',
        liveValue: hasReliableHistory ? String(resolvedMatches) : '—',
      };
    };

    const resolveOpponentStats = () => {
      if (gameProfile === 'football') {
        return {
          winrateLabel: 'Win Rate',
          recordLabel: 'Avg Goals / Match',
          liveLabel: 'Clean Sheets',
          winrateValue: resolveTargetMetric(['opponent_win_rate', 'opponent_winrate', 'opponent_stats.win_rate', 'opponent_stats.winrate'], { percent: true }) || '—',
          recordValue: resolveTargetMetric(['opponent_avg_goals', 'opponent_stats.avg_goals', 'opponent_avg_score', 'opponent_stats.avg_score']) || '—',
          liveValue: resolveTargetMetric(['opponent_clean_sheets', 'opponent_stats.clean_sheets']) || '—',
        };
      }

      if (gameProfile === 'tactical') {
        const kdValue = resolveTargetMetric(['opponent_kd', 'opponent_avg_kd', 'opponent_kd_ratio', 'opponent_stats.kd', 'opponent_stats.kd_ratio'], { precision: 2 });
        const cleanMaps = resolveTargetMetric(['opponent_clean_wins', 'opponent_stats.clean_wins', 'opponent_stats.clean_maps']);
        return {
          winrateLabel: 'Win Rate',
          recordLabel: 'Avg Rounds Won / Match',
          liveLabel: kdValue ? 'K/D' : 'Clean Wins / Maps',
          winrateValue: resolveTargetMetric(['opponent_win_rate', 'opponent_winrate', 'opponent_stats.win_rate', 'opponent_stats.winrate'], { percent: true }) || '—',
          recordValue: resolveTargetMetric(['opponent_avg_rounds_won', 'opponent_rounds_won_avg', 'opponent_stats.avg_rounds_won', 'opponent_stats.avg_round_wins']) || '—',
          liveValue: kdValue || cleanMaps || '—',
        };
      }

      if (gameProfile === 'battle-royale') {
        return {
          winrateLabel: 'Win Rate',
          recordLabel: 'Avg Placement',
          liveLabel: 'Avg Kills / Match',
          winrateValue: resolveTargetMetric(['opponent_win_rate', 'opponent_winrate', 'opponent_stats.win_rate', 'opponent_stats.winrate'], { percent: true }) || '—',
          recordValue: resolveTargetMetric(['opponent_avg_placement', 'opponent_placement_avg', 'opponent_stats.avg_placement']) || '—',
          liveValue: resolveTargetMetric(['opponent_avg_kills', 'opponent_kills_avg', 'opponent_stats.avg_kills']) || '—',
        };
      }

      if (gameProfile === 'moba') {
        const kdaValue = resolveTargetMetric(['opponent_kda', 'opponent_stats.kda', 'opponent_kd', 'opponent_stats.kd'], { precision: 2 });
        const deathsValue = resolveTargetMetric(['opponent_avg_deaths', 'opponent_stats.avg_deaths']);
        return {
          winrateLabel: 'Win Rate',
          recordLabel: 'Avg Kills / Match',
          liveLabel: kdaValue ? 'KDA' : 'Avg Deaths / Match',
          winrateValue: resolveTargetMetric(['opponent_win_rate', 'opponent_winrate', 'opponent_stats.win_rate', 'opponent_stats.winrate'], { percent: true }) || '—',
          recordValue: resolveTargetMetric(['opponent_avg_kills', 'opponent_stats.avg_kills']) || '—',
          liveValue: kdaValue || deathsValue || '—',
        };
      }

      return {
        winrateLabel: 'Win Rate',
        recordLabel: 'Avg Score / Match',
        liveLabel: 'Match Record',
        winrateValue: resolveTargetMetric(['opponent_win_rate', 'opponent_winrate', 'opponent_stats.win_rate', 'opponent_stats.winrate'], { percent: true }) || '—',
        recordValue: resolveTargetMetric(['opponent_avg_score', 'opponent_stats.avg_score', 'opponent_avg_goals', 'opponent_stats.avg_goals']) || '—',
        liveValue: String(firstNonEmptyValue(
          getPathValue(target, 'opponent_record'),
          getPathValue(target, 'opponent_stats.record'),
          getPathValue(target, 'opponent_stats.wins') && getPathValue(target, 'opponent_stats.losses')
            ? `${getPathValue(target, 'opponent_stats.wins')}W-${getPathValue(target, 'opponent_stats.losses')}L`
            : '',
        ) || '—'),
      };
    };

    const mySnapshot = {
      kicker: '',
      microLabel: '',
      profileName: username || 'You',
      stageLine: hasReliableHistory
        ? 'Recent verified form available.'
        : 'Awaiting Opponent Assignment.',
      formLabel: 'Recent Form',
      formTokens: myRecentTokens,
      stats: resolvePlayerStats(),
      noteTitle: '',
      note: hasReliableHistory
        ? 'Last verified result and trend are ready.'
        : 'No verified matchup is available yet.',
      signals: [],
      avatarName: username || 'You',
      avatarMatch: target || latestHistory || null,
      avatarPreference: 'self',
      fallbackSignalLabel: '',
    };

    const fallbackSnapshot = {
      kicker: '',
      microLabel: '',
      profileName: 'Awaiting Opponent Assignment',
      stageLine: 'No verified matchup is available yet.',
      formLabel: 'Recent Form',
      formTokens: ['-', '-', '-', '-'],
      stats: makePendingStats(resolvePlayerStats()),
      noteTitle: '',
      note: 'No verified matchup is available yet.',
      signals: [],
      avatarName: username || 'You',
      avatarMatch: target || latestHistory || null,
      avatarPreference: 'self',
      fallbackSignalLabel: '',
    };

    const opponentIdentity = resolveOpponentIdentity(target);
    const hasVerifiedOpponent = Boolean(opponentIdentity.isVerified);
    const opponentFormTokens = hasVerifiedOpponent ? extractOpponentFormTokens(target) : ['-', '-', '-', '-'];

    const opponentStats = resolveOpponentStats();
    const hasOpponentMetricData = [opponentStats.winrateValue, opponentStats.recordValue, opponentStats.liveValue].some((value) => value !== '—');
    const hasOpponentFormData = opponentFormTokens.some((token) => token !== '-');
    const matchContext = formatMatchContext(target);

    const scoutingSnapshot = {
      kicker: '',
      microLabel: '',
      profileName: hasVerifiedOpponent ? opponentIdentity.name : 'Awaiting Opponent Assignment',
      stageLine: hasVerifiedOpponent
        ? (matchContext || 'Recent verified form available.')
        : 'Awaiting Opponent Assignment.',
      formLabel: 'Recent Form',
      formTokens: hasVerifiedOpponent ? opponentFormTokens : ['-', '-', '-', '-'],
      stats: hasVerifiedOpponent ? opponentStats : makePendingStats(opponentStats),
      noteTitle: '',
      note: hasVerifiedOpponent
        ? ((hasOpponentFormData || hasOpponentMetricData)
          ? 'Verified scouting data is ready.'
          : 'No recorded matches for this opponent yet.')
        : 'Opponent scouting unlocks after assignment.',
      signals: [],
      avatarName: hasVerifiedOpponent ? opponentIdentity.name : 'OP',
      avatarMatch: hasVerifiedOpponent ? target : null,
      avatarPreference: 'opponent',
      fallbackSignalLabel: '',
    };

    const scoutingRecapSnapshot = {
      kicker: '',
      microLabel: '',
      profileName: 'No Active Opponent',
      stageLine: 'Opponent scouting unavailable.',
      formLabel: 'Recent Form',
      formTokens: myRecentTokens,
      stats: {
        winrateLabel: 'Last Result',
        recordLabel: 'Final Round',
        liveLabel: 'Scoreline',
        winrateValue: resolveLastResult(latestHistory),
        recordValue: firstNonEmptyValue(
          latestHistory?.round_name,
          latestHistory?.stage_label,
          latestHistory?.match_stage_label,
          '—',
        ),
        liveValue: resolveScoreline(latestHistory),
      },
      noteTitle: '',
      note: 'Review final standings for full recap context.',
      signals: [],
      avatarName: username || 'You',
      avatarMatch: latestHistory || target || null,
      avatarPreference: 'self',
      fallbackSignalLabel: '',
    };

    const requestedView = (_overviewIntelViewMode === 'my' || _overviewIntelViewMode === 'opponent')
      ? _overviewIntelViewMode
      : 'auto';
    const selectedView = requestedView === 'auto'
      ? ((hasVerifiedOpponent || runEnded) ? 'opponent' : 'my')
      : requestedView;

    let snapshot = mySnapshot;
    if (selectedView === 'opponent') {
      snapshot = runEnded && !hasVerifiedOpponent ? scoutingRecapSnapshot : scoutingSnapshot;
    } else if (selectedView === 'my' && !hasReliableHistory && !hasVerifiedOpponent && !runEnded) {
      snapshot = fallbackSnapshot;
    }

    if (toggleMyBtn) {
      const myActive = selectedView === 'my';
      toggleMyBtn.classList.toggle('active', myActive);
      toggleMyBtn.setAttribute('aria-pressed', myActive ? 'true' : 'false');
      toggleMyBtn.disabled = false;
    }
    if (toggleOpponentBtn) {
      const opponentActive = selectedView === 'opponent';
      toggleOpponentBtn.classList.toggle('active', opponentActive);
      toggleOpponentBtn.classList.toggle('is-waiting', !hasVerifiedOpponent && !runEnded);
      toggleOpponentBtn.setAttribute('aria-pressed', opponentActive ? 'true' : 'false');
      toggleOpponentBtn.disabled = false;
    }

    if (kickerEl) kickerEl.textContent = snapshot.kicker;
    if (microLabelEl) microLabelEl.textContent = snapshot.microLabel;
    opponentEl.textContent = snapshot.profileName;
    stageEl.textContent = snapshot.stageLine;
    if (formLabelEl) formLabelEl.textContent = snapshot.formLabel;
    renderFormTokens(snapshot.formTokens);

    if (winrateLabelEl) winrateLabelEl.textContent = snapshot.stats.winrateLabel;
    if (recordLabelEl) recordLabelEl.textContent = snapshot.stats.recordLabel;
    if (liveLabelEl) liveLabelEl.textContent = snapshot.stats.liveLabel;
    winrateEl.textContent = snapshot.stats.winrateValue;
    recordEl.textContent = snapshot.stats.recordValue;
    liveEl.textContent = snapshot.stats.liveValue;

    // With nothing recorded yet, drop the row instead of showing a line of dashes.
    const blank = (value) => !value || ['-', '—', 'N/A'].includes(value);
    formEl.parentElement.style.display = (snapshot.formTokens || []).every(blank) ? 'none' : '';
    winrateEl.closest('.hub-overview-intel-stats-clean').style.display =
      [snapshot.stats.winrateValue, snapshot.stats.recordValue, snapshot.stats.liveValue].every(blank) ? 'none' : '';

    if (noteTitleEl) noteTitleEl.textContent = snapshot.noteTitle;
    noteEl.textContent = snapshot.note;
    if (signalsEl) {
      signalsEl.innerHTML = '';
    }
    syncIntelAvatar(
      snapshot.avatarName || opponentEl.textContent,
      snapshot.avatarMatch,
      snapshot.avatarPreference || 'auto',
    );
  }

  let _drawCountdownId = null;
  function _syncDrawCountdown() {
    const el = document.getElementById('hub-draw-countdown');
    if (!el || el.hidden || !el.dateTime) {
      if (_drawCountdownId) clearInterval(_drawCountdownId);
      _drawCountdownId = null;
      return;
    }
    _updateDrawCountdown();
    if (!_drawCountdownId) _drawCountdownId = setInterval(_updateDrawCountdown, 1000);
  }
  function _updateDrawCountdown() {
    const el = document.getElementById('hub-draw-countdown');
    if (!el || el.hidden || !el.dateTime) return;
    const diff = Date.parse(el.dateTime) - Date.now();
    if (!Number.isFinite(diff)) { el.hidden = true; return; }
    if (diff <= 0) { el.textContent = 'Waiting for the organizer'; return; }
    const seconds = Math.ceil(diff / 1000);
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    el.textContent = hours > 0 ? hours + 'h ' + String(minutes).padStart(2, '0') + 'm' : minutes + 'm ' + String(seconds % 60).padStart(2, '0') + 's';
  }

  function _renderDrawFocus(info, command) {
    const panel = document.getElementById('hub-draw-focus');
    const frame = document.getElementById('hub-draw-frame');
    if (!panel || !frame) return;
    const active = info?.key === 'draw_live' && !command?.show;
    panel.hidden = !active;
    if (_shell) _shell.classList.toggle('hub-is-draw-live', active);
    if (active && !frame.hasAttribute('src')) frame.setAttribute('src', frame.dataset.src);
    if (!active && frame.hasAttribute('src')) frame.removeAttribute('src');
  }

  function _renderParticipation(info) {
    const card = document.getElementById('hub-overview-standby-card');
    if (!card || !info) return;
    const set = (id, text) => { const el = document.getElementById(id); if (el) el.textContent = text || ''; };
    card.dataset.tone = info.tone || 'info';
    if (_shell) _shell.dataset.participationState = info.key || '';
    const drawCountdown = document.getElementById('hub-draw-countdown');
    if (drawCountdown) {
      drawCountdown.hidden = !info.draw_at;
      drawCountdown.dateTime = info.draw_at || '';
      _syncDrawCountdown();
    }
    set('hub-participation-label', info.label);
    set('hub-participation-title', info.title);
    set('hub-participation-message', info.message);
    set('hub-participation-next', info.next_step);
    const next = document.getElementById('hub-participation-next-wrap');
    if (next) next.hidden = !info.next_step;
    const action = document.getElementById('hub-participation-action');
    if (action) {
      action.hidden = !info.action_tab;
      action.textContent = info.action_label;
      action.dataset.clickArgs = JSON.stringify([info.action_tab]);
    }
    const link = document.getElementById('hub-participation-link');
    if (link) {
      link.hidden = !info.action_url;
      link.textContent = info.action_label;
      if (info.action_url) link.href = info.action_url;
      else link.removeAttribute('href');
    }
  }

  function _renderOverviewFixture(match) {
    const fixture = document.getElementById('hub-overview-fixture');
    if (!fixture) return;
    fixture.hidden = !match?.p1_name || !match?.p2_name;
    if (fixture.hidden) return;
    const center = document.getElementById('hub-decision-center');
    const showScore = ['completed', 'forfeit'].includes(match.state)
      && match.p1_score != null && match.p2_score != null;
    center.textContent = showScore ? [match.p1_score, match.p2_score].join('\u2013') : 'v';
    center.toggleAttribute('data-score', showScore);
    center.setAttribute('aria-label', showScore ? 'Official score: ' + center.textContent : 'versus');
    for (const [side, name, avatar] of [
      ['a', match.p1_name, match.p1_logo_url],
      ['b', match.p2_name, match.p2_logo_url],
    ]) {
      const nameNode = document.getElementById('hub-decision-name-' + side);
      const portrait = document.getElementById('hub-decision-portrait-' + side);
      nameNode.textContent = name;
      const identity = JSON.stringify([name, avatar]);
      if (portrait.dataset.identity === identity) continue;
      portrait.dataset.identity = identity;
      portrait.innerHTML = _renderAvatarInner(name, avatar, 'hub-decision-initial', 'hub-decision-image');
    }
  }

  function _renderOverviewActionCard(matchPayload, stateData = null) {
    const card = document.getElementById('hub-overview-action-card');
    // The user-specific server-rendered state remains authoritative until the first poll.
    if (!card || !stateData) return;
    const standbyCard = document.getElementById('hub-overview-standby-card');

    const status = String(stateData?.tournament_status || _shell?.dataset.tournamentStatus || '').toLowerCase();
    const source = matchPayload || _matchesCache || {};
    const allMatches = [
      ...(source.active_matches || []),
      ...(source.match_history || []),
    ];
    const target = _pickOverviewTargetMatch(allMatches);

    const badge = document.getElementById('hub-overview-action-badge');
    const title = document.getElementById('hub-overview-action-title');
    const subtitle = document.getElementById('hub-overview-action-subtitle');
    const meta = document.getElementById('hub-overview-action-meta');
    const timeLabel = document.getElementById('hub-overview-action-time-label');
    const timeValue = document.getElementById('hub-overview-action-time');
    const actionBtn = document.getElementById('hub-overview-action-btn');
    const secondaryBtn = document.getElementById('hub-overview-secondary-btn');
    const heroOutcome = document.getElementById('hub-overview-hero-outcome');
    const statusLabel = document.getElementById('hub-overview-status-label');
    const backendCommand = stateData?.command_center;
    const commandFixture = backendCommand?.match_id
      ? allMatches.find(match => String(match.id) === String(backendCommand.match_id))
      : null;
    _renderOverviewFixture(commandFixture);
    const setHeroTitle = (text, state = '') => {
      _renderOverviewHeroTitle(title, text, state || card.dataset.outcomeState || '');
    };

    const groupLink = document.getElementById('hub-overview-my-group');
    const participation = stateData.participation;
    if (groupLink) {
      const hasGroup = participation?.key === 'grouped';
      const groupLabel = document.getElementById('hub-overview-my-group-name');
      if (groupLabel) groupLabel.textContent = hasGroup ? participation.title : '';
      groupLink.hidden = !hasGroup || !stateData.command_center?.show;
    }
    _renderParticipation(stateData?.participation);
    if (participation?.key === 'grouped' && _currentTab === 'overview') {
      const groupPreview = document.getElementById('hub-overview-group-preview');
      if (_standingsCache && groupPreview?.hidden) _renderMyGroupPreview(_standingsCache);
      if (!_standingsCache && groupPreview && Date.now() - Number(groupPreview.dataset.requestedAt || 0) > 15000) {
        groupPreview.dataset.requestedAt = Date.now();
        _fetchStandings();
      }
      const ovFx = document.getElementById('hub-overview-my-fixtures');
      if (ovFx && ovFx.hidden) {
        if (_scheduleMatchesCache) _renderOverviewMyFixtures(_scheduleMatchesCache);
        else if (Date.now() - Number(ovFx.dataset.requestedAt || 0) > 15000) {
          ovFx.dataset.requestedAt = String(Date.now());
          _fetchScheduleMatches();
        }
      }
    } else if (participation?.key !== 'grouped') {
      const groupPreview = document.getElementById('hub-overview-group-preview');
      if (groupPreview) groupPreview.hidden = true;
    }
    _renderDrawFocus(stateData?.participation, backendCommand);
    document.getElementById('hub-overview-intel-card')?.classList.toggle('hidden', !backendCommand?.match_id);
    _renderOutcomeExperience(backendCommand || null, { source, target });
    _applyOverviewGameBranding();
    _renderOverviewIntelligence(target, source, stateData);

    if (statusLabel && stateData?.user_status) {
      statusLabel.textContent = stateData.user_status;
    }

    if (backendCommand && Object.prototype.hasOwnProperty.call(backendCommand, 'show')) {
      const showCard = Boolean(backendCommand.show);
      card.classList.toggle('hidden', !showCard);
      if (standbyCard) {
        standbyCard.classList.toggle('hidden', showCard);
      }
      if (!showCard) {
        _startOverviewHeroFx();
        return;
      }

      const tone = String(backendCommand.badge_tone || 'info').toLowerCase();
      card.dataset.tone = ['danger', 'success', 'warning', 'info'].includes(tone) ? tone : 'info';
      _setOverviewBadgeTone(badge, tone, backendCommand.badge_label || 'Standby');

      const outcomeState = String(backendCommand.outcome_state || backendCommand.outcome_experience?.state || '').toLowerCase();
      const experience = backendCommand.outcome_experience || {};
      card.dataset.outcomeState = outcomeState || '';
      const lobbyState = String(backendCommand.lobby_state || '').toLowerCase();
      const countdownMode = String(backendCommand.countdown_mode || '').toLowerCase();
      const targetState = String(target?.state || '').toLowerCase();
      const seasonComplete = ['completed', 'complete', 'finished', 'closed', 'archived'].includes(status);
      const hasVerifiedTarget = Boolean(target && !['completed', 'forfeit', 'cancelled'].includes(targetState));

      let heroScenario = 'pending';
      let resolvedTitle = backendCommand.title || 'Waiting for your match';
      let resolvedSubtitle = backendCommand.subtitle || 'Nothing to do right now. Your next match appears here as soon as it is set.';

      if (outcomeState === 'eliminated') {
        heroScenario = 'eliminated';
        resolvedTitle = 'Run Complete';
        resolvedSubtitle = 'Your tournament run has ended. Review final standings, bracket outcomes, and support options if needed.';
      } else if (seasonComplete) {
        heroScenario = 'season_complete';
        resolvedTitle = 'Tournament complete';
        resolvedSubtitle = 'The tournament has finished. See the final results and standings.';
      } else if (countdownMode === 'live' || lobbyState === 'live' || targetState === 'live') {
        heroScenario = 'live';
        resolvedTitle = 'Match day';
        resolvedSubtitle = 'Your tournament is live. Check your match below and follow the steps.';
      } else if (outcomeState === 'advanced') {
        if (hasVerifiedTarget) {
          heroScenario = 'advanced';
          resolvedTitle = 'Advanced in Bracket';
          resolvedSubtitle = 'You won. Watch here for your next match.';
        } else {
          heroScenario = 'pending';
          resolvedTitle = 'Next match pending';
          resolvedSubtitle = 'You advanced. Your next opponent appears here once the bracket updates.';
        }
      } else if (status === 'live' && hasVerifiedTarget) {
        heroScenario = 'live';
        resolvedTitle = 'Match day';
        resolvedSubtitle = 'Your tournament is live. Check your match below and follow the steps.';
      } else {
        heroScenario = 'standby';
        resolvedTitle = 'Waiting for your match';
        resolvedSubtitle = 'Nothing to do right now. Your next match appears here as soon as it is set.';
      }

      const serverStateKey = String(backendCommand.state_key || '').toLowerCase();
      resolvedTitle = backendCommand.title || resolvedTitle;
      resolvedSubtitle = backendCommand.subtitle || resolvedSubtitle;
      const hint = document.getElementById('hub-overview-action-hint');
      if (hint) hint.textContent = backendCommand.hint || '';

      const scenarioState = heroScenario === 'advanced'
        ? 'advanced'
        : heroScenario === 'eliminated'
          ? 'eliminated'
          : heroScenario === 'season_complete'
            ? 'season_complete'
            : heroScenario === 'live'
              ? 'live'
              : 'pending';

      setHeroTitle(resolvedTitle, scenarioState);
      if (subtitle) subtitle.textContent = resolvedSubtitle;

      const metaParts = [];
      if (backendCommand.match_stage_label) metaParts.push(backendCommand.match_stage_label);
      if (backendCommand.match_round_name) metaParts.push(backendCommand.match_round_name);
      if (backendCommand.match_number) metaParts.push(`Match #${backendCommand.match_number}`);
      if (meta) {
        meta.textContent = metaParts.join(' · ');
        meta.classList.toggle('hidden', !meta.textContent);
      }

      if (heroOutcome) {
        if (heroScenario === 'advanced') heroOutcome.textContent = 'Advanced';
        else if (heroScenario === 'eliminated') heroOutcome.textContent = 'Run Ended';
        else if (heroScenario === 'season_complete') heroOutcome.textContent = 'Tournament complete';
        else if (heroScenario === 'live') heroOutcome.textContent = 'Match day';
        else heroOutcome.textContent = ({operations:'Running',awaiting_schedule:'Time not set',scheduled:'Match scheduled',check_in:'Check-in',ready:'Ready',result_pending:'Result pending',disputed:'Under review',opponent_pending:'Opponent pending',reschedule_response:'Action needed'})[serverStateKey] || 'Waiting for your match';
      }

      if (timeLabel) {
        timeLabel.textContent = backendCommand.countdown_label || 'Next Update';
      }

      if (timeValue) {
        const mode = String(backendCommand.countdown_mode || '').toLowerCase();
        const lobbyState = String(backendCommand.lobby_state || '').toLowerCase();
        if (lobbyState === 'lobby_closed' || lobbyState === 'forfeit_review') {
          timeValue.dataset.matchTime = '';
          timeValue.textContent = backendCommand.countdown_text || 'EXPIRED';
          timeValue.classList.add('text-red-400');
          _stopOverviewCountdown();
        } else if (mode === 'live') {
          timeValue.dataset.matchTime = 'live';
          timeValue.textContent = 'LIVE NOW';
          timeValue.classList.remove('text-red-400');
          _stopOverviewCountdown();
        } else if (backendCommand.countdown_target) {
          const targetTime = _toValidDate(backendCommand.countdown_target);
          timeValue.dataset.matchTime = 'countdown';
          timeValue.classList.remove('text-red-400');
          _startOverviewCountdown(targetTime);
        } else {
          timeValue.dataset.matchTime = '';
          timeValue.textContent = backendCommand.countdown_text || 'Awaiting schedule';
          timeValue.classList.remove('text-red-400');
          _stopOverviewCountdown();
        }
      }

      _setOverviewPrimaryAction(actionBtn, {
        action: backendCommand.cta_action || 'view_schedule',
        label: backendCommand.cta_label || 'View Schedule',
        tone,
        disabled: Boolean(backendCommand.cta_disabled),
      }, backendCommand);

      if (outcomeState === 'eliminated') {
        _setOverviewSecondaryAction(secondaryBtn, {
          action: 'open_standings',
          label: 'View Standings',
          icon: 'list-ordered',
        }, backendCommand);
      } else if (outcomeState === 'advanced') {
        _setOverviewSecondaryAction(secondaryBtn, {
          action: 'open_matches',
          label: 'View Next Assignment',
          icon: 'crosshair',
        }, backendCommand);
      } else {
        const review = seasonComplete ? 'open_prizes' : 'open_matches';
        _setOverviewSecondaryAction(secondaryBtn, {
          action: review,
          label: seasonComplete ? 'View prizes' : 'My matches',
          icon: seasonComplete ? 'trophy' : 'swords',
          show: backendCommand.cta_action !== review && backendCommand.cta_action !== 'open_organizer',
        }, backendCommand);
      }

      if (typeof lucide !== 'undefined') lucide.createIcons();
      _startOverviewHeroFx();
      return;
    }

    if (standbyCard) {
      standbyCard.classList.add('hidden');
    }
    card.classList.remove('hidden');
    card.dataset.tone = 'info';
    card.dataset.outcomeState = '';

    if (!target) {
      const seasonComplete = ['completed', 'complete', 'finished', 'closed', 'archived'].includes(status);
      const runEnded = String(stateData?.command_center?.outcome_state || '').toLowerCase() === 'eliminated';
      _setOverviewBadgeTone(badge, 'info', status === 'live' ? 'Live Window' : 'Standby');
      if (runEnded) {
        setHeroTitle('Run Complete', 'eliminated');
      } else if (seasonComplete) {
        setHeroTitle('Tournament complete', 'season_complete');
      } else {
        setHeroTitle('Waiting for your match', 'pending');
      }
      if (subtitle) {
        if (runEnded) {
          subtitle.textContent = 'Your tournament run has ended. Review final standings, bracket outcomes, and support options if needed.';
        } else if (seasonComplete) {
          subtitle.textContent = 'The tournament has finished. See the final results and standings.';
        } else {
          subtitle.textContent = 'Nothing to do right now. Your next match appears here as soon as it is set.';
        }
      }
      if (meta) meta.classList.add('hidden');
      if (heroOutcome) {
        if (runEnded) heroOutcome.textContent = 'Run Ended';
        else if (seasonComplete) heroOutcome.textContent = 'Tournament complete';
        else heroOutcome.textContent = 'Waiting for your match';
      }
      if (timeLabel) {
        const phaseLabel = stateData?.phase_event?.label;
        timeLabel.textContent = phaseLabel ? `${phaseLabel} In` : 'Next Update';
      }
      if (timeValue) {
        timeValue.dataset.matchTime = '';
        timeValue.textContent = stateData?.phase_event?.target ? '--:--' : 'Awaiting schedule';
        timeValue.classList.remove('text-red-400');
      }
      _setOverviewPrimaryAction(actionBtn, {
        action: 'open_bracket',
        label: 'Open Bracket',
        tone: 'info',
        icon: 'git-branch',
        onClick: () => switchTab('bracket'),
      });
      _setOverviewSecondaryAction(secondaryBtn, {
        action: 'open_matches',
        label: 'View Next Assignment',
        icon: 'crosshair',
        onClick: () => switchTab('matches'),
      });
      _stopOverviewCountdown();
      if (typeof lucide !== 'undefined') lucide.createIcons();
      _startOverviewHeroFx();
      return;
    }

    const pendingRequest = target?.reschedule?.pending_request || null;
    const canRespondToProposal = Boolean(target?.reschedule?.can_respond && pendingRequest?.id);
    if (canRespondToProposal) {
      const proposedLabel = _formatRescheduleDatetimeLabel(pendingRequest?.new_time);
      const overviewIsStaff = Boolean(target.is_staff_view);
      const matchup = overviewIsStaff
        ? `${target.p1_name || 'TBD'} vs ${target.p2_name || 'TBD'}`
        : `vs ${target.opponent_name || 'TBD'}`;

      card.dataset.tone = 'warning';
      _setOverviewBadgeTone(badge, 'warning', 'Response Required');
        setHeroTitle(`Reschedule Request: ${matchup}`);
      if (subtitle) subtitle.textContent = 'Your opponent proposed a new match time. Review and accept or reject this request.';
      if (meta) meta.classList.add('hidden');
      if (heroOutcome) heroOutcome.textContent = 'Response Required';
      if (timeLabel) timeLabel.textContent = 'Proposed For';
      if (timeValue) {
        timeValue.dataset.matchTime = '';
        timeValue.textContent = proposedLabel;
        timeValue.classList.remove('text-red-400');
      }
      _setOverviewPrimaryAction(actionBtn, {
        action: 'respond_reschedule',
        label: 'Review Proposal',
        tone: 'warning',
        icon: 'clock-3',
        onClick: () => respondReschedule(target.id),
      });
      _setOverviewSecondaryAction(secondaryBtn, {
        action: 'open_matches',
        label: 'Open Match Lobby',
      });
      _stopOverviewCountdown();
      if (typeof lucide !== 'undefined') lucide.createIcons();
      _startOverviewHeroFx();
      return;
    }

    const targetState = String(target.state || '').toLowerCase();
    const isLive = targetState === 'live';
    const isReady = ['ready', 'check_in'].includes(targetState);
    const isStaffPerspective = Boolean(target.is_staff_view);
    const matchup = isStaffPerspective
      ? `${target.p1_name || 'TBD'} vs ${target.p2_name || 'TBD'}`
      : `vs ${target.opponent_name || 'TBD'}`;
    const scheduled = target.scheduled_at ? new Date(target.scheduled_at) : null;
    const canOpenLobby = Boolean(target.match_room_url);
    const lobbyWindow = _resolveLobbyWindow(target);
    const isLobbyWindowOpen = canOpenLobby && lobbyWindow.isOpen;
    const isLobbyClosed = lobbyWindow.isClosed;
    const opensAt = lobbyWindow.opensAt;

    if (isLive) {
      card.dataset.tone = 'danger';
      _setOverviewBadgeTone(badge, 'danger', 'Live');
      setHeroTitle('Match day', 'live');
      if (heroOutcome) heroOutcome.textContent = 'Match day';
    } else if (isLobbyClosed) {
      card.dataset.tone = 'danger';
      _setOverviewBadgeTone(badge, 'danger', 'Lobby Closed');
      setHeroTitle('Next match pending', 'pending');
      if (heroOutcome) heroOutcome.textContent = 'Window Closed';
    } else if (isLobbyWindowOpen) {
      card.dataset.tone = 'success';
      _setOverviewBadgeTone(badge, 'success', 'Lobby Open');
      setHeroTitle('Match day', 'live');
      if (heroOutcome) heroOutcome.textContent = 'Action Ready';
    } else if (isReady) {
      card.dataset.tone = 'success';
      _setOverviewBadgeTone(badge, 'success', 'Ready');
      setHeroTitle('Match day', 'live');
      if (heroOutcome) heroOutcome.textContent = 'Action Ready';
    } else {
      card.dataset.tone = 'info';
      _setOverviewBadgeTone(badge, 'info', opensAt ? 'Upcoming' : 'Up Next');
      setHeroTitle('Next match pending', 'pending');
      if (heroOutcome) heroOutcome.textContent = 'Pending';
    }

    if (meta) {
      const metaParts = [];
      if (target.stage_label || target.match_stage_label) metaParts.push(target.stage_label || target.match_stage_label);
      if (target.round_name) metaParts.push(target.round_name);
      if (target.match_number) metaParts.push(`Match #${target.match_number}`);
      meta.textContent = metaParts.join(' · ');
      meta.classList.toggle('hidden', !meta.textContent);
    }

    if (subtitle) {
      const lobbyCode = target.lobby_info?.lobby_code || target.lobby_code || '';
      const scheduledLabel = scheduled && !Number.isNaN(scheduled.getTime())
        ? `Match starts ${_formatDateTime(scheduled, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })}.`
        : 'Schedule time pending.';

      if (isLive) {
        subtitle.textContent = 'Your tournament is live. Check your match below and follow the steps.';
      } else if (isLobbyClosed) {
        subtitle.textContent = 'Your lobby window has closed for this assignment. Request a reschedule or contact support if needed.';
      } else if (isLobbyWindowOpen) {
        subtitle.textContent = `Your assignment is active for pre-match operations. Enter lobby and complete setup.${lobbyCode ? ` Lobby ${lobbyCode}.` : ''}`;
      } else if (isReady) {
        subtitle.textContent = `Your next verified matchup is ready. Enter the lobby and prepare for kickoff.${lobbyCode ? ` Lobby ${lobbyCode}.` : ''}`;
      } else if (opensAt) {
        subtitle.textContent = `Assignment pending. Lobby unlocks ${_formatCountdownLabel(opensAt)} before this match.${lobbyCode ? ` Lobby ${lobbyCode}.` : ''}`;
      } else {
        subtitle.textContent = `Assignment pending. ${scheduledLabel}${lobbyCode ? ` Lobby ${lobbyCode}.` : ''}`;
      }
    }

    if (timeLabel) {
      if (isLive || isLobbyClosed) {
        timeLabel.textContent = 'Status';
      } else if (isLobbyWindowOpen) {
        timeLabel.textContent = 'Match Starts In';
      } else {
        timeLabel.textContent = opensAt ? 'Lobby Opens In' : 'Starts In';
      }
    }

    if (timeValue) {
      if (isLive) {
        timeValue.dataset.matchTime = 'live';
        timeValue.textContent = 'LIVE NOW';
        timeValue.classList.remove('text-red-400');
        _stopOverviewCountdown();
      } else if (isLobbyClosed) {
        timeValue.dataset.matchTime = 'closed';
        timeValue.textContent = 'EXPIRED';
        timeValue.classList.add('text-red-400');
        _stopOverviewCountdown();
      } else if (isLobbyWindowOpen) {
        timeValue.dataset.matchTime = 'countdown';
        timeValue.classList.remove('text-red-400');
        _startOverviewCountdown(scheduled);
      } else if (opensAt) {
        timeValue.dataset.matchTime = 'countdown';
        timeValue.classList.remove('text-red-400');
        _startOverviewCountdown(opensAt);
      } else {
        timeValue.dataset.matchTime = 'countdown';
        timeValue.classList.remove('text-red-400');
        _startOverviewCountdown(scheduled);
      }
    }

    if (isLobbyClosed) {
      _setOverviewPrimaryAction(actionBtn, {
        action: 'open_matches',
        label: 'Request Reschedule',
        tone: 'warning',
        icon: 'clock-3',
        onClick: () => switchTab('matches'),
      });
      _setOverviewSecondaryAction(secondaryBtn, {
        action: 'open_support',
        label: 'Open Support',
      });
    } else if (isLive || isReady || isLobbyWindowOpen) {
      _setOverviewPrimaryAction(actionBtn, {
        action: 'enter_lobby',
        label: canOpenLobby ? 'Enter Lobby' : 'Open Match Lobby',
        tone: isLive ? 'danger' : 'success',
        icon: 'swords',
        onClick: () => {
          if (canOpenLobby) {
            _openMatchRoom(target.match_room_url);
            return;
          }
          switchTab('matches');
        },
      });
      _setOverviewSecondaryAction(secondaryBtn, {
        action: 'open_bracket',
        label: 'Open Bracket',
      });
    } else {
      _setOverviewPrimaryAction(actionBtn, {
        action: 'open_bracket',
        label: 'Open Bracket',
        tone: 'info',
        icon: 'git-branch',
        onClick: () => switchTab('bracket'),
      });
      _setOverviewSecondaryAction(secondaryBtn, {
        action: 'open_matches',
        label: 'View Next Assignment',
        icon: 'crosshair',
      });
    }

    if (typeof lucide !== 'undefined') {
      lucide.createIcons();
    }
    _startOverviewHeroFx();
  }

  async function _refreshOverviewActionCard({ forceFetch = false, stateData = null } = {}) {
    const hasBackendCommand = Boolean(
      stateData?.command_center && Object.prototype.hasOwnProperty.call(stateData.command_center, 'show')
    );
    const hasHydratedPayload = Boolean(
      _matchesCache
      && (Array.isArray(_matchesCache.active_matches) || Array.isArray(_matchesCache.match_history))
    );

    const freshEnough = _matchesCache && (Date.now() - _matchesCacheFetchedAt) < 60000;
    if (!forceFetch && freshEnough && (!hasBackendCommand || hasHydratedPayload)) {
      _renderOverviewActionCard(_matchesCache, stateData || _lastPolledState);
      return;
    }

    if (_overviewMatchRefreshInFlight) {
      _renderOverviewActionCard(_matchesCache, stateData || _lastPolledState);
      return;
    }

    const url = _shell?.dataset.apiMatches;
    if (!url) {
      _renderOverviewActionCard(_matchesCache, stateData || _lastPolledState);
      return;
    }

    _overviewMatchRefreshInFlight = true;
    try {
      const resp = await fetch(url, { credentials: 'same-origin' });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      _matchesCache = data;
      _matchesCacheFetchedAt = Date.now();
      _renderOverviewActionCard(data, stateData || _lastPolledState);
    } catch (err) {
      console.warn('[HubEngine] Overview action fetch failed:', err.message);
      _renderOverviewActionCard(_matchesCache, stateData || _lastPolledState);
    } finally {
      _overviewMatchRefreshInFlight = false;
    }
  }

  function _bindScheduleControls() {
    const filterWrap = document.getElementById('schedule-match-filter');
    if (!filterWrap || filterWrap.dataset.bound === '1') {
      _setScheduleFilter(_scheduleFilter, { rerender: false });
      return;
    }

    filterWrap.dataset.bound = '1';
    filterWrap.querySelectorAll('[data-schedule-filter]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const next = btn.getAttribute('data-schedule-filter') || 'all';
        _setScheduleFilter(next, { rerender: true });
      });
    });

    _setScheduleFilter(_scheduleFilter, { rerender: false });
  }

  function _setScheduleFilter(nextFilter, { rerender = true } = {}) {
    const isStaffView = _shell?.dataset.isStaffView === 'true';
    const normalized = String(nextFilter || '').toLowerCase() === 'my' ? 'my' : 'all';
    _scheduleFilter = isStaffView ? 'all' : normalized;

    document.querySelectorAll('#schedule-match-filter [data-schedule-filter]').forEach((btn) => {
      const key = btn.getAttribute('data-schedule-filter') || 'all';
      const active = key === _scheduleFilter;
      btn.className = active
        ? 'hub-schedule-filter-btn active px-3 py-1.5 rounded-md text-xs font-black text-[color:var(--ol-saffron)] bg-[color:var(--ol-surface-raised)] border border-transparent transition-colors'
        : 'hub-schedule-filter-btn px-3 py-1.5 rounded-md text-xs font-black text-gray-400 border border-transparent hover:text-white transition-colors';
    });

    if (!rerender) return;

    if (_scheduleMatchesCache) {
      _renderScheduleMatches(_scheduleMatchesCache);
      return;
    }
    _fetchScheduleMatches();
  }

  // ──────────────────────────────────────────────────────────
  // Utilities
  // ──────────────────────────────────────────────────────────
  function _getCookie(name) {
    const cookies = String(document.cookie || '').split(';');
    const needle = `${name}=`;
    for (const c of cookies) {
      const item = c.trim();
      if (!item.startsWith(needle)) continue;
      return decodeURIComponent(item.slice(needle.length));
    }
    return '';
  }

  function _sanitizeCsrfToken(value) {
    const raw = String(value || '').trim();
    if (!raw) return '';
    return raw.replace(/^['\"]|['\"]$/g, '');
  }

  function _resolveCsrfToken() {
    const shellToken = _sanitizeCsrfToken(_shell?.dataset?.csrfToken || '');
    if (shellToken) return shellToken;

    const hiddenInput = document.querySelector('input[name="csrfmiddlewaretoken"]');
    const inputToken = _sanitizeCsrfToken(hiddenInput ? hiddenInput.value : '');
    if (inputToken) return inputToken;

    const meta = document.querySelector('meta[name="csrf-token"], meta[name="csrfmiddlewaretoken"]');
    const metaToken = _sanitizeCsrfToken(meta ? meta.getAttribute('content') : '');
    if (metaToken) return metaToken;

    return _sanitizeCsrfToken(_getCookie('csrftoken'));
  }

  function _csrfHeaders(extraHeaders) {
    const base = {
      'X-CSRFToken': _resolveCsrfToken(),
      'X-Requested-With': 'XMLHttpRequest',
    };
    return {
      ...base,
      ...(extraHeaders || {}),
    };
  }

  function _esc(str) {
    if (str === null || str === undefined || str === '') return '';
    const div = document.createElement('div');
    div.textContent = String(str);
    return div.innerHTML;
  }

  // ──────────────────────────────────────────────────────────
  // Loading & Error State Helpers
  // ──────────────────────────────────────────────────────────
  /**
   * Show a loading spinner inside a container element.
   * @param {string} containerId  DOM id of the container
   * @param {string} [message]    Optional loading text
   */
  function _showLoading(containerId, message) {
    const el = document.getElementById(containerId);
    if (!el) return;
    const msg = message || 'Loading…';
    el.innerHTML = `
      <div class="flex flex-col items-center justify-center py-16 gap-4 text-gray-400">
        <svg class="animate-spin w-8 h-8 text-[color:var(--ol-saffron)]" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
          <circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle>
          <path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z"></path>
        </svg>
        <span class="text-sm">${_esc(msg)}</span>
      </div>`;
    el.classList.remove('hidden');
  }

  /**
   * Show an error message inside a container element.
   * @param {string} containerId  DOM id of the container
   * @param {string} message      Error text
   * @param {string} [retryAction] Optional retry action key
   */
  function _showError(containerId, message, retryAction) {
    const el = document.getElementById(containerId);
    if (!el) return;
    const retryBtn = retryAction
      ? `<button type="button" data-hub-retry="${_esc(retryAction)}" class="mt-3 px-4 py-2 rounded-lg bg-white/5 hover:bg-white/10 border border-white/10 text-xs font-bold text-white transition-all">Retry</button>`
      : '';
    el.innerHTML = `
      <div class="flex flex-col items-center justify-center py-16 gap-3 text-center">
        <div class="w-12 h-12 rounded-xl bg-[#f0857b]/10 flex items-center justify-center">
          <svg class="w-6 h-6 text-[#f0857b]" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24">
            <circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>
          </svg>
        </div>
        <p class="text-sm text-gray-400 max-w-sm">${_esc(message)}</p>
        ${retryBtn}
      </div>`;
    el.classList.remove('hidden');
    _announceLiveMessage(message, 'assertive');
  }

  function _announceLiveMessage(message, mode = 'polite') {
    const safeMessage = (message || '').trim();
    if (!safeMessage) return;
    const targetId = mode === 'assertive' ? 'hub-live-region-assertive' : 'hub-live-region';
    const region = document.getElementById(targetId);
    if (!region) return;
    region.textContent = '';
    setTimeout(() => {
      region.textContent = safeMessage;
    }, 10);
  }

  function _handleRetryButtonClick(event) {
    const btn = event.target.closest('[data-hub-retry]');
    if (!btn) return;
    const action = btn.getAttribute('data-hub-retry');
    if (!action) return;
    _runRetryAction(action);
  }

  function _runRetryAction(action) {
    switch (action) {
      case 'bracket':
        _fetchBracket();
        break;
      case 'standings':
        _fetchStandings();
        break;
      case 'matches':
        _fetchMatches();
        break;
      default:
        console.warn('[HubEngine] Unknown retry action:', action);
        break;
    }
  }

  // ──────────────────────────────────────────────────────────
  // Map Viewer — Match Game Scores Detail Modal
  // ──────────────────────────────────────────────────────────
  let _mapViewerMatch = null;

  function openMapViewer(matchData) {
    _mapViewerMatch = matchData;
    let modal = document.getElementById('hub-map-viewer-modal');
    if (!modal) {
      modal = document.createElement('div');
      modal.id = 'hub-map-viewer-modal';
      modal.className = 'fixed inset-0 z-[100] flex items-center justify-center hidden';
      modal.onclick = (e) => { if (e.target === modal) closeMapViewer(); };
      document.body.appendChild(modal);
    }

    const m = matchData;
    const gs = Array.isArray(m.game_scores) ? m.game_scores : [];
    const bo = m.best_of || (gs.length > 0 ? gs.length : 1);

    let mapsHtml = '';
    if (gs.length > 0) {
      gs.forEach((g, i) => {
        const mapName = g.map_name || `Map ${i + 1}`;
        const p1r = g.p1_score ?? g.team1_rounds ?? 0;
        const p2r = g.p2_score ?? g.team2_rounds ?? 0;
        const p1Win = p1r > p2r;
        mapsHtml += `
          <div class="flex items-center justify-between px-5 py-3 ${i % 2 === 0 ? 'bg-white/[0.02]' : ''}">
            <div class="flex items-center gap-3">
              <span class="text-xs font-bold text-gray-500 w-14">MAP ${i + 1}</span>
              <span class="text-sm text-white font-medium">${_esc(mapName)}</span>
            </div>
            <div class="flex items-center gap-2">
              <span class="text-lg font-black ${p1Win ? 'text-[#7fd3a0]' : 'text-[#f0857b]'}">${p1r}</span>
              <span class="text-gray-600 text-xs">:</span>
              <span class="text-lg font-black ${p1Win ? 'text-[#f0857b]' : 'text-[#7fd3a0]'}">${p2r}</span>
            </div>
          </div>`;
      });
    } else {
      mapsHtml = `<div class="px-5 py-8 text-center text-sm text-gray-500">No map details available for this match.</div>`;
    }

    modal.innerHTML = `
      <div class="absolute inset-0 bg-black/70 backdrop-blur-sm"></div>
      <div class="relative w-full max-w-md mx-4 hub-glass rounded-2xl border border-white/10 overflow-hidden">
        <div class="p-5 flex items-center justify-between border-b border-white/5">
          <div>
            <h3 class="text-base font-bold text-white">
              ${_esc(m.p1_name || 'Team 1')} vs ${_esc(m.p2_name || 'Team 2')}
            </h3>
            <p class="text-xs text-gray-500 mt-0.5">
              ${_esc(m.round_name || '')} · Match ${m.match_number || ''} · BO${bo}
            </p>
          </div>
          <button data-click="HubEngine.closeMapViewer" class="p-1.5 rounded-lg hover:bg-white/10 text-gray-400 hover:text-white transition-colors">
            <svg class="w-5 h-5" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M18 6L6 18M6 6l12 12"/></svg>
          </button>
        </div>
        <div class="flex items-center justify-between px-5 py-3 bg-white/[0.03]">
          <span class="text-sm font-bold text-white">${_esc(m.p1_name || 'Team 1')}</span>
          <span class="text-2xl font-black text-white">
            ${m.p1_score ?? 0} — ${m.p2_score ?? 0}
          </span>
          <span class="text-sm font-bold text-white">${_esc(m.p2_name || 'Team 2')}</span>
        </div>
        ${mapsHtml}
      </div>`;
    modal.classList.remove('hidden');
  }

  function closeMapViewer() {
    const modal = document.getElementById('hub-map-viewer-modal');
    if (modal) modal.classList.add('hidden');
    _mapViewerMatch = null;
  }

  // ──────────────────────────────────────────────────────────
  // Bracket Tab — Async Fetch & Render
  // ──────────────────────────────────────────────────────────
  async function _fetchBracket() {
    const url = _shell?.dataset.apiBracket;
    if (!url) return;

    _show('bracket-skeleton');
    _hide('bracket-not-generated');
    _hide('bracket-zoom-controls');

    const tree = document.getElementById('hub-bracket-tree');
    if (tree) {
      tree.classList.remove('hidden');
      tree.innerHTML = '';
    }

    try {
      const resp = await fetch(url, { credentials: 'same-origin' });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      _bracketCache = data;
      _hide('bracket-skeleton');

      if (!data.generated && data.group_context?.has_groups && data.group_context?.groups_drawn) {
        const renderedGroupTables = await _renderBracketGroupTablesFallback(data.group_context);
        if (renderedGroupTables) return;
      }

      _renderBracket(data);
    } catch (err) {
      console.warn('[HubEngine] Bracket fetch failed:', err.message);
      _hide('bracket-skeleton');
      _showError('hub-bracket-tree', 'Failed to load bracket. Please try again.', 'bracket');
    }
  }

  let _fmBracketRound = null; // null = auto ('r16'/'qf' on mobile <768px, 'all' on desktop)

  function _resolveBracketRound(is16) {
    if (_fmBracketRound) return _fmBracketRound;
    if (typeof window !== 'undefined' && window.innerWidth < 768) {
      return is16 ? 'r16' : 'qf';
    }
    return 'all';
  }

  function bracketSelectRound(roundKey) {
    _fmBracketRound = roundKey || 'all';
    document.querySelectorAll('.fm-bk-round-pill').forEach(btn => {
      btn.classList.toggle('is-active', btn.dataset.bround === _fmBracketRound);
    });
    document.querySelectorAll('.fm-bk-tree').forEach(treeEl => {
      treeEl.dataset.round = _fmBracketRound;
      requestAnimationFrame(() => _drawFotMobBracketSvg(treeEl));
    });
  }

  function _drawFotMobBracketSvg(treeEl) {
    if (!treeEl) return;
    treeEl.querySelectorAll('.fm-bk-svg').forEach(s => s.remove());
    if (treeEl.dataset.round && treeEl.dataset.round !== 'all') return;
    const cols = Array.from(treeEl.querySelectorAll('.fm-bk-col')).filter(c => c.offsetParent !== null);
    if (cols.length < 2) return;
    const base = treeEl.getBoundingClientRect();
    if (!base.width || !base.height) return;

    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('class', 'fm-bk-svg');
    svg.setAttribute('width', String(Math.ceil(base.width)));
    svg.setAttribute('height', String(Math.ceil(base.height)));
    svg.setAttribute('viewBox', `0 0 ${Math.ceil(base.width)} ${Math.ceil(base.height)}`);
    treeEl.appendChild(svg);

    for (let ci = 0; ci < cols.length - 1; ci++) {
      const curBoxes = cols[ci].querySelectorAll('.fm-bk-box');
      const nxtBoxes = cols[ci + 1].querySelectorAll('.fm-bk-box');
      if (!curBoxes.length || !nxtBoxes.length) continue;
      const ratio = Math.max(1, Math.round(curBoxes.length / nxtBoxes.length));
      nxtBoxes.forEach((nb, ni) => {
        const nr = nb.getBoundingClientRect();
        const ny = nr.top + nr.height / 2 - base.top;
        const nx = nr.left - base.left;
        const childIndices = [];
        for (let j = 0; j < ratio; j++) {
          const idx = ni * ratio + j;
          if (idx < curBoxes.length) childIndices.push(idx);
        }
        if (!childIndices.length) return;
        const firstRect = curBoxes[childIndices[0]].getBoundingClientRect();
        const lastRect = curBoxes[childIndices[childIndices.length - 1]].getBoundingClientRect();
        const cx = firstRect.right - base.left;
        const mx = cx + (nx - cx) * 0.5;
        const yTop = firstRect.top + firstRect.height / 2 - base.top;
        const yBot = lastRect.top + lastRect.height / 2 - base.top;

        childIndices.forEach(idx => {
          const cr = curBoxes[idx].getBoundingClientRect();
          const cy = cr.top + cr.height / 2 - base.top;
          const p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
          p.setAttribute('d', `M${cx},${cy} H${mx}`);
          svg.appendChild(p);
        });
        if (childIndices.length > 1) {
          const v = document.createElementNS('http://www.w3.org/2000/svg', 'path');
          v.setAttribute('d', `M${mx},${yTop} V${yBot}`);
          svg.appendChild(v);
        }
        const out = document.createElementNS('http://www.w3.org/2000/svg', 'path');
        out.setAttribute('d', `M${mx},${ny} H${nx}`);
        svg.appendChild(out);
      });
    }
  }

  function _scheduleFotMobBracketSvg() {
    const run = () => document.querySelectorAll('.fm-bk-tree').forEach(_drawFotMobBracketSvg);
    requestAnimationFrame(() => { run(); setTimeout(run, 180); });
  }
  window.addEventListener('resize', () => {
    clearTimeout(window.__fmBkResizeTimer);
    window.__fmBkResizeTimer = setTimeout(_scheduleFotMobBracketSvg, 120);
  });

  function _buildVisualBracketTreeHtml(koSize, pi, playoffCg) {
    const isPoCg = !!(playoffCg && playoffCg.enabled);
    const is16 = !isPoCg && koSize >= 16;
    const poPairs = [
      ['C2', 'D3', 'P3 · Feeds QF1'],
      ['D2', 'C3', 'P4 · Feeds QF2'],
      ['A2', 'B3', 'P1 · Feeds QF3'],
      ['B2', 'A3', 'P2 · Feeds QF4'],
    ];
    const r16Pairs = [
      ['Seed #1', 'Seed #16 (2nd Ch #4)'],
      ['Seed #8', 'Seed #9'],
      ['Seed #4', 'Seed #13 (2nd Ch #1)'],
      ['Seed #5', 'Seed #12'],
      ['Seed #2', 'Seed #15 (2nd Ch #3)'],
      ['Seed #7', 'Seed #10'],
      ['Seed #3', 'Seed #14 (2nd Ch #2)'],
      ['Seed #6', 'Seed #11'],
    ];
    const qfPairs = isPoCg
      ? [
          ['A1 (Group A #1)', 'Winner P3'],
          ['B1 (Group B #1)', 'Winner P4'],
          ['C1 (Group C #1)', 'Winner P1'],
          ['D1 (Group D #1)', 'Winner P2'],
        ]
      : [
          ['Winner R16 #1', 'Winner R16 #2'],
          ['Winner R16 #3', 'Winner R16 #4'],
          ['Winner R16 #5', 'Winner R16 #6'],
          ['Winner R16 #7', 'Winner R16 #8'],
        ];
    const sfPairs = [
      ['Winner QF 1', 'Winner QF 2'],
      ['Winner QF 3', 'Winner QF 4'],
    ];
    const renderMatchBox = (a, b, tag, isFinal) => `
      <div class="fm-bk-box${isFinal ? ' is-final' : ''}">
        <div class="fm-bk-tag">${_esc(tag)}</div>
        <div class="fm-bk-slot"><span>${_esc(a)}</span><i>–</i></div>
        <div class="fm-bk-slot"><span>${_esc(b)}</span><i>–</i></div>
      </div>`;
    const r16Col = isPoCg
      ? `<div class="fm-bk-col fm-bk-col--r16" data-col-round="r16">
           <div class="fm-bk-head">Playoff Round <span>4</span></div>
           <div class="fm-bk-stack">${poPairs.map(pair => `<div class="fm-bk-node">${renderMatchBox(pair[0], pair[1], pair[2], false)}</div>`).join('')}</div>
         </div>`
      : (is16
      ? `<div class="fm-bk-col fm-bk-col--r16" data-col-round="r16">
           <div class="fm-bk-head">Round of 16 <span>8</span></div>
           <div class="fm-bk-stack">${r16Pairs.map((pair, i) => `<div class="fm-bk-node">${renderMatchBox(pair[0], pair[1], `R16 · M${i + 1}`, false)}</div>`).join('')}</div>
         </div>`
      : '');
    const qfCol = `<div class="fm-bk-col fm-bk-col--qf" data-col-round="qf">
        <div class="fm-bk-head">Quarter-finals <span>4</span></div>
        <div class="fm-bk-stack">${qfPairs.map((pair, i) => `<div class="fm-bk-node">${renderMatchBox((is16 || isPoCg) ? pair[0] : `Seed #${i * 2 + 1}`, (is16 || isPoCg) ? pair[1] : `Seed #${8 - i * 2}`, `QF ${i + 1}`, false)}</div>`).join('')}</div>
      </div>`;
    const sfCol = `<div class="fm-bk-col fm-bk-col--sf" data-col-round="sf">
        <div class="fm-bk-head">Semi-finals <span>2</span></div>
        <div class="fm-bk-stack">${sfPairs.map((pair, i) => `<div class="fm-bk-node">${renderMatchBox(pair[0], pair[1], `SF ${i + 1}`, false)}</div>`).join('')}</div>
      </div>`;
    const finalCol = `<div class="fm-bk-col fm-bk-col--final" data-col-round="final">
        <div class="fm-bk-head">Grand Final <span>1 Match</span></div>
        <div class="fm-bk-stack">
          <div class="fm-bk-node">
            ${renderMatchBox('Winner SF 1', 'Winner SF 2', 'GRAND FINAL', true)}
            <div class="fm-bk-trophy">
              <span class="fm-bk-cup" aria-hidden="true"><i data-lucide="trophy" class="w-4 h-4"></i></span>
              <div><strong>Champion</strong><small>Winner of Final</small></div>
            </div>
          </div>
        </div>
      </div>`;
    const activeRound = _resolveBracketRound(is16 || isPoCg);
    const roundPills = [
      ...(isPoCg ? [['r16', 'Playoff Round']] : (is16 ? [['r16', 'Round of 16']] : [])),
      ['qf', 'Quarter-finals'],
      ['sf', 'Semi-finals'],
      ['final', 'Grand Final'],
      ['all', 'Full Tree'],
    ].map(([k, lbl]) => `<button type="button" class="fm-bk-round-pill${activeRound === k ? ' is-active' : ''}" data-bround="${k}" data-click="HubEngine.bracketSelectRound" data-click-args='["${k}"]'>${lbl}</button>`).join('');
    _scheduleFotMobBracketSvg();
    return `<div class="fm-bk-round-bar" role="group" aria-label="Select bracket round">${roundPills}</div>
      <div class="fm-bk-scroll" role="region" aria-label="Knockout bracket tree">
        <div class="fm-bk-tree${(is16 || isPoCg) ? ' is-16' : ' is-8'}" data-round="${_esc(activeRound)}">
          ${r16Col}${qfCol}${sfCol}${finalCol}
        </div>
      </div>`;
  }

  function _buildProjectedSeedingPanel(groupContext) {
    const poCg = groupContext?.playoff_cross_group;
    if (poCg && poCg.enabled) {
      const ng = Number(poCg.num_groups || 4);
      const gs = Number(poCg.group_size || 5);
      return `<section class="fm-ko-shell mb-6" aria-label="Tournament path and bracket preview">
        <div class="fm-ko-summary" aria-label="Qualification pathway">
          <span class="fm-ko-step-pill"><b>1</b> Groups ${ng}×${gs} <small>40 matches</small></span>
          <span class="fm-ko-sep" aria-hidden="true">→</span>
          <span class="fm-ko-step-pill is-pi"><b>2</b> Playoff <small>2nd &amp; 3rd (8→4)</small></span>
          <span class="fm-ko-sep" aria-hidden="true">→</span>
          <span class="fm-ko-step-pill is-ko"><b>3</b> QF + SF + Final <small>1st Direct QF · 51 total</small></span>
        </div>
        ${_buildVisualBracketTreeHtml(12, null, poCg)}
      </section>`;
    }
    const pi = groupContext?.play_in_stage;
    if (pi && pi.enabled) {
      const ng = Number(pi.num_groups || 6);
      const gs = Number(pi.group_size || 3);
      const adv = Number(pi.direct_per_group || 2);
      const direct = ng * adv;
      const piAdv = Number(pi.advancement_count || 4);
      const koSize = direct + piAdv;
      return `<section class="fm-ko-shell mb-6" aria-label="Knockout bracket preview">
        <div class="fm-ko-summary" aria-label="Qualification pathway">
          <span class="fm-ko-step-pill"><b>1</b> Groups ${ng}×${gs} <small>${direct} direct</small></span>
          <span class="fm-ko-sep" aria-hidden="true">→</span>
          <span class="fm-ko-step-pill is-pi"><b>2</b> ${_esc(pi.name || 'Second Chance')} <small>Top ${piAdv}</small></span>
          <span class="fm-ko-sep" aria-hidden="true">→</span>
          <span class="fm-ko-step-pill is-ko"><b>3</b> Knockout <small>${koSize} players</small></span>
        </div>
        ${_buildVisualBracketTreeHtml(koSize, pi, null)}
      </section>`;
    }
    const pairs = Array.isArray(groupContext?.projected_seeding_pairs)
      ? groupContext.projected_seeding_pairs
      : [];
    if (!pairs.length) return '';

    const koSize = pairs.length * 2;
    return `<section class="fm-ko-shell mb-6" aria-label="Projected knockout bracket">
      <p class="text-xs font-bold text-[color:var(--ol-saffron)] mb-3">${_esc(groupContext?.projected_seeding_title || 'Knockout Bracket Tree')}</p>
      ${_buildVisualBracketTreeHtml(koSize, null, null)}
    </section>`;
  }

  function _buildBracketGroupTables(groups, message, groupContext) {
    let html = '<div class="space-y-8">';

    const projectedPanel = _buildProjectedSeedingPanel(groupContext);
    if (projectedPanel) {
      html += projectedPanel;
    }

    html += `
      <div class="premium-card p-6 border-l-4 border-l-[#E2B761]">
        <p class="text-xs font-bold text-[color:var(--ol-saffron)] mb-2">Group Stage</p>
        <h3 class="font-display font-bold text-xl text-white">Group Tables Are Ready</h3>
        <p class="text-sm text-gray-400 mt-2">${_esc(message || 'Groups are drawn. The organizer will generate round-robin matches next; current group standings are shown below.')}</p>
      </div>`;

    groups.forEach((group) => {
      const standings = Array.isArray(group?.standings) ? group.standings : [];
      html += `
        <div class="mb-8">
          <div class="flex items-center gap-3 mb-6">
            <div class="w-8 h-8 rounded-lg bg-white/10 flex items-center justify-center border border-white/15">
              <i data-lucide="flag" class="w-4 h-4 text-[color:var(--ol-saffron)]"></i>
            </div>
            <h3 class="font-display font-bold text-2xl text-white">${_esc(group?.name || 'Group')}</h3>
          </div>
          <div class="premium-card overflow-x-auto p-1">
            <table class="w-full text-left border-collapse">
              <thead><tr class="bg-black/40 border-b border-white/10">
                <th class="p-4 text-xs font-bold text-gray-500 w-12 text-center">#</th>
                <th class="p-4 text-xs font-bold text-gray-500 min-w-[180px]">Team</th>
                <th class="p-4 text-xs font-bold text-gray-500 text-center">P</th>
                <th class="p-4 text-xs font-bold text-gray-500 text-center">W</th>
                <th class="p-4 text-xs font-bold text-gray-500 text-center">D</th>
                <th class="p-4 text-xs font-bold text-gray-500 text-center">L</th>
                <th class="p-4 text-xs font-bold text-gray-500 text-center hidden md:table-cell">GD</th>
                <th class="p-4 text-sm font-black text-[color:var(--ol-saffron)] text-right pr-6">PTS</th>
              </tr></thead>
              <tbody class="divide-y divide-white/5">`;

      if (!standings.length) {
        html += `<tr><td colspan="8" class="p-6 text-center text-sm text-gray-500">No standings rows available yet.</td></tr>`;
      } else {
        standings.forEach((row) => {
          const gd = Number(row?.goal_difference || 0);
          const isYou = row?.is_you;
          const avatarInner = _renderAvatarInner(row?.name || 'TBD', row?.logo_url || '', '', 'w-9 h-9 rounded-lg object-cover');
          let rankBadge;
          if (row.rank === 1) {
            rankBadge = `<div class="w-7 h-7 rounded bg-gradient-to-br from-yellow-400 to-yellow-600 text-black font-black text-xs flex items-center justify-center mx-auto">${row.rank}</div>`;
          } else if (row.rank === 2) {
            rankBadge = `<div class="w-7 h-7 rounded bg-gray-700 text-white font-black text-xs flex items-center justify-center mx-auto">${row.rank}</div>`;
          } else {
            rankBadge = `<div class="w-7 h-7 rounded bg-gray-800 text-gray-400 font-black text-xs flex items-center justify-center mx-auto">${row.rank ?? '-'}</div>`;
          }
          const rowCls = isYou ? 'bg-white/5 border-l-4 border-l-[#E2B761]' : 'hover:bg-white/5 transition';
          const nameCls = isYou ? 'font-display font-bold text-white text-[color:var(--ol-saffron)]' : 'font-display font-bold text-white';
          const ptsCls = isYou ? 'font-black text-xl text-[color:var(--ol-saffron)] glow-text-primary' : 'font-black text-xl text-white';
          const youTag = isYou ? `<span class="text-xs text-[color:var(--ol-saffron)] font-bold">You</span>` : '';
          html += `
                <tr class="${rowCls}">
                  <td class="p-4 text-center">${rankBadge}</td>
                  <td class="p-4"><div class="flex items-center gap-3"><div class="w-9 h-9 rounded-lg bg-[#050508] overflow-hidden${isYou ? ' ring-2 ring-[#E2B761]' : ''}">${avatarInner}</div><div class="flex flex-col"><span class="${nameCls}">${_esc(row?.name || 'TBD')}</span>${youTag}</div></div></td>
                  <td class="p-4 text-center text-gray-300">${row?.matches_played ?? 0}</td>
                  <td class="p-4 text-center text-[#7fd3a0] font-bold">${row?.won ?? 0}</td>
                  <td class="p-4 text-center text-gray-500">${row?.drawn ?? 0}</td>
                  <td class="p-4 text-center ${(row?.lost || 0) > 0 ? 'text-[#f0857b] font-bold' : 'text-gray-600'}">${row?.lost ?? 0}</td>
                  <td class="p-4 text-center ${gd > 0 ? 'text-[#7fd3a0]' : gd < 0 ? 'text-[#f0857b]' : 'text-gray-400'} hidden md:table-cell">${gd > 0 ? '+' : ''}${gd}</td>
                  <td class="p-4 text-right pr-6 ${ptsCls}">${_esc(String(row?.points ?? 0))}</td>
                </tr>`;
        });
      }

      html += `
              </tbody>
            </table>
          </div>
        </div>`;
    });

    html += '</div>';
    return html;
  }

  async function _renderBracketGroupTablesFallback(groupContext) {
    const tree = document.getElementById('hub-bracket-tree');
    const standingsUrl = _shell?.dataset.apiStandings;
    if (!tree || !standingsUrl) return false;

    try {
      let standingsData = _standingsCache;
      const hasGroupStandings = standingsData
        && standingsData.standings_type === 'groups'
        && Array.isArray(standingsData.groups)
        && standingsData.groups.length > 0;

      if (!hasGroupStandings) {
        const resp = await fetch(standingsUrl, { credentials: 'same-origin' });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        standingsData = await resp.json();
        _standingsCache = standingsData;
      }

      if (!standingsData || standingsData.standings_type !== 'groups' || !Array.isArray(standingsData.groups) || standingsData.groups.length === 0) {
        return false;
      }

      tree.classList.remove('hidden');
      tree.innerHTML = _buildBracketGroupTables(standingsData.groups, groupContext?.message, groupContext);
      _hide('bracket-not-generated');
      _hide('bracket-zoom-controls');
      if (typeof lucide !== 'undefined') lucide.createIcons();
      return true;
    } catch (err) {
      console.warn('[HubEngine] Group standings fallback render failed:', err.message);
      return false;
    }
  }

  function _updateBracketEmptyState(data) {
    const titleEl = document.getElementById('bracket-empty-title');
    const messageEl = document.getElementById('bracket-empty-message');
    const projectedEl = document.getElementById('bracket-empty-projected');
    if (!titleEl || !messageEl) return;

    let title = 'Bracket Not Generated';
    let message = 'The tournament bracket will appear here once the organizer generates matchups. This typically happens after check-in closes.';

    const groupCtx = data && data.group_context ? data.group_context : null;
    if (groupCtx && groupCtx.has_groups) {
      if (groupCtx.groups_drawn) {
        title = 'Group Stage Matches Pending';
        message = groupCtx.message || 'Groups are drawn, but matches are not generated yet. The organizer will generate group-stage matches soon.';
      } else {
        title = 'Group Stage Setup In Progress';
        message = groupCtx.message || 'Group stage is configured but the draw is not finalized yet. Bracket data will appear after those steps are completed.';
      }
    } else if (data && data.has_bracket_record) {
      title = 'Bracket Setup In Progress';
      message = 'A bracket draft exists, but no bracket matches are available yet.';
    }

    titleEl.textContent = title;
    messageEl.textContent = message;

    if (projectedEl) {
      const projectedHtml = _buildProjectedSeedingPanel(groupCtx);
      projectedEl.innerHTML = projectedHtml;
      projectedEl.classList.toggle('hidden', !projectedHtml);
    }
  }

  function _renderBracket(data) {
    _hide('bracket-skeleton');

    const tree = document.getElementById('hub-bracket-tree');
    if (!tree) return;

    if (!data.generated || ((!data.rounds || data.rounds.length === 0) && data.generated_mode !== 'lobbies')) {
      tree.innerHTML = '';
      tree.classList.add('hidden');
      _updateBracketEmptyState(data || {});
      _show('bracket-not-generated');
      _hide('bracket-zoom-controls');
      return;
    }

    const myPid = data.my_participant_id || null;
    function _isMyMatch(m) {
      if (!myPid) return false;
      const p1id = m.participant1?.id || null;
      const p2id = m.participant2?.id || null;
      return p1id === myPid || p2id === myPid;
    }

    tree.classList.remove('hidden');
    _hide('bracket-not-generated');
    _show('bracket-zoom-controls');
    const fmtEl = document.getElementById('bracket-format-label');
    if (fmtEl && data.format_display) fmtEl.textContent = data.format_display;

    // ── Match card renderer (premium demo design) ──
    function matchHTML(m) {
      const p1 = m.participant1 || { name: 'TBD', score: null, is_winner: false };
      const p2 = m.participant2 || { name: 'TBD', score: null, is_winner: false };
      const isLive = m.state === 'live';
      const isDone = m.state === 'completed' || m.state === 'forfeit';
      const isPending = !isDone && !isLive;
      const isTBD = isPending && p1.name === 'TBD' && p2.name === 'TBD';
      const isMine = _isMyMatch(m);
      const mineAttr = isMine ? ' data-mine="1"' : '';
      const mineCls = isMine ? ' bk-mine' : '';
      const p1Avatar = _renderAvatarInner(p1.name || 'TBD', p1.logo_url || '', 'text-xs font-black text-white flex items-center justify-center', 'w-full h-full object-cover');
      const p2Avatar = _renderAvatarInner(p2.name || 'TBD', p2.logo_url || '', 'text-xs font-black text-white flex items-center justify-center', 'w-full h-full object-cover');
      const matchNum = m.match_number ? `M${m.match_number}` : '';

      // ── LIVE match ──
      if (isLive) {
        return `<div class="bk-match bk-live${mineCls}" data-mid="${m.id || ''}"${mineAttr}>
          <div class="bk-match-head" style="background:rgba(226,183,97,0.08);border-bottom:1px solid rgba(226,183,97,0.15);">
            <span class="bk-mnum">${matchNum}</span>
            <span class="bk-badge-live"><span class="bk-dot"></span> LIVE</span>
          </div>
          <div class="bk-team">
            <div class="bk-team-meta"><div class="bk-team-avatar">${p1Avatar}</div><span class="bk-name" style="color:#fff;font-weight:700;">${_esc(p1.name)}</span></div>
            <span class="bk-sc" style="color:#9CA3AF;">${p1.score != null ? p1.score : '-'}</span>
          </div>
          <div class="bk-vs">VS</div>
          <div class="bk-team">
            <div class="bk-team-meta"><div class="bk-team-avatar">${p2Avatar}</div><span class="bk-name" style="color:#fff;font-weight:700;">${_esc(p2.name)}</span></div>
            <span class="bk-sc" style="color:#9CA3AF;">${p2.score != null ? p2.score : '-'}</span>
          </div>
        </div>`;
      }

      // ── UPCOMING / PENDING match ──
      if (isPending) {
        // Canonical bracket badge: lobby_state → check_in/ready → datetime → TBD
        const lobbyState = m.lobby_state || '';
        let upLabel, badgeCls;
        if (lobbyState === 'lobby_open' || lobbyState === 'live_grace_or_ready') {
          upLabel = 'LOBBY OPEN';
          badgeCls = 'bk-badge-up bk-badge-lobby';
        } else if (lobbyState === 'lobby_closed' || lobbyState === 'forfeit_review') {
          upLabel = 'EXPIRED';
          badgeCls = 'bk-badge-up bk-badge-expired';
        } else if (m.state === 'check_in') {
          upLabel = 'CHECK IN';
          badgeCls = 'bk-badge-up';
        } else if (m.state === 'ready') {
          upLabel = 'READY';
          badgeCls = 'bk-badge-up';
        } else if (isTBD) {
          upLabel = 'TBD';
          badgeCls = 'bk-badge-up bk-badge-tbd';
        } else if (m.scheduled_at) {
          // Scheduled match with real participants — show formatted datetime
          const dt = new Date(m.scheduled_at);
          if (!Number.isNaN(dt.getTime())) {
            const opts = _timeFormatOptions({ day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' });
            upLabel = dt.toLocaleString([], opts);
          } else {
            upLabel = 'UPCOMING';
          }
          badgeCls = 'bk-badge-up bk-badge-sched-dt';
        } else {
          upLabel = 'UPCOMING';
          badgeCls = 'bk-badge-up';
        }
        const nameStyle = isTBD ? 'color:#4B5563;font-style:italic;' : '';
        const tbdCls = isTBD ? ' bk-tbd' : '';
        const schedCls = !isTBD ? ' bk-sched' : '';
        return `<div class="bk-match${mineCls}${tbdCls}${schedCls}" data-mid="${m.id || ''}"${mineAttr}>
          <div class="bk-match-head">
            <span class="bk-mnum">${matchNum}</span>
            <span class="${badgeCls}">${_esc(upLabel)}</span>
          </div>
          <div class="bk-team">
            <div class="bk-team-meta"><div class="bk-team-avatar">${p1Avatar}</div><span class="bk-name" style="${nameStyle}">${_esc(p1.name)}</span></div>
            <span class="bk-sc">–</span>
          </div>
          <div class="bk-vs">VS</div>
          <div class="bk-team">
            <div class="bk-team-meta"><div class="bk-team-avatar">${p2Avatar}</div><span class="bk-name" style="${nameStyle}">${_esc(p2.name)}</span></div>
            <span class="bk-sc">–</span>
          </div>
        </div>`;
      }

      // ── COMPLETED match ──
      const p1w = p1.is_winner;
      const p2w = p2.is_winner;
      return `<div class="bk-match bk-done${mineCls}" data-mid="${m.id || ''}"${mineAttr}>
        <div class="bk-match-head">
          <span class="bk-mnum">${matchNum}</span>
          <span class="bk-badge-ft">FT</span>
        </div>
        <div class="bk-team${p1w ? ' bk-w' : ''}"${!p1w && isDone ? ' style="opacity:0.5;"' : ''}>
          <div class="bk-team-meta">${p1w ? '<div style="width:3px;align-self:stretch;border-radius:2px;background:#7fd3a0;box-shadow:0 0 8px rgba(127,211,160,0.3);flex-shrink:0;"></div>' : ''}<div class="bk-team-avatar${p1w ? ' border border-[#7fd3a0]/40' : ''}">${p1Avatar}</div><span class="bk-name">${_esc(p1.name)}</span></div>
          <span class="bk-sc">${p1.score != null ? p1.score : '-'}</span>
        </div>
        <div class="bk-vs">VS</div>
        <div class="bk-team${p2w ? ' bk-w' : ''}"${!p2w && isDone ? ' style="opacity:0.5;"' : ''}>
          <div class="bk-team-meta">${p2w ? '<div style="width:3px;align-self:stretch;border-radius:2px;background:#7fd3a0;box-shadow:0 0 8px rgba(127,211,160,0.3);flex-shrink:0;"></div>' : ''}<div class="bk-team-avatar${p2w ? ' border border-[#7fd3a0]/40' : ''}">${p2Avatar}</div><span class="bk-name">${_esc(p2.name)}</span></div>
          <span class="bk-sc">${p2.score != null ? p2.score : '-'}</span>
        </div>
      </div>`;
    }

    function normalizeGroupRoundName(groupName, roundName, roundNumber) {
      if (!roundName) return roundNumber ? `Round ${roundNumber}` : 'Round';
      const prefix = `${groupName} - `;
      if (groupName && roundName.startsWith(prefix)) {
        return roundName.slice(prefix.length);
      }
      return roundName;
    }

    function buildGroupSectionsFromRounds(rounds) {
      const grouped = {};
      (rounds || []).forEach((round) => {
        const matches = Array.isArray(round?.matches) ? round.matches : [];
        const firstMatch = matches[0] || {};
        const groupName = round?.group_name || firstMatch.group_name || 'Ungrouped';

        if (!grouped[groupName]) {
          grouped[groupName] = {
            group_name: groupName,
            rounds: [],
          };
        }

        grouped[groupName].rounds.push({
          round_number: round?.round_number || 0,
          round_name: normalizeGroupRoundName(groupName, round?.round_name, round?.round_number),
          matches,
        });
      });

      return Object.values(grouped).map((group) => {
        group.rounds.sort((a, b) => (a.round_number || 0) - (b.round_number || 0));
        return group;
      });
    }

    if (data.generated_mode === 'lobbies') {
      const lobbies = Array.isArray(data.lobbies) ? data.lobbies : [];
      tree.innerHTML = lobbies.length ? `<div class="grid grid-cols-1 xl:grid-cols-2 gap-4">${lobbies.map((lobby) => {
        const rows = (lobby.results || []).map((r) => `
          <li class="flex items-center gap-3 py-2 ${r.is_mine ? 'text-[color:var(--ol-saffron)]' : 'text-white'}">
            <span class="w-8 text-sm tabular-nums text-gray-400">#${r.placement}</span>
            <span class="flex-1 min-w-0 truncate text-sm ${r.is_mine ? 'font-semibold' : ''}">${_esc(r.name)}${r.is_mine ? ' (your squad)' : ''}</span>
            <span class="text-sm tabular-nums text-gray-300">${r.kills} kills</span>
          </li>`).join('');
        const meta = [lobby.map_name, lobby.completed ? 'Completed' : (lobby.state_display || 'Scheduled')].filter(Boolean).join(' · ');
        return `<section class="rounded-xl bg-white/[0.04] p-5" aria-label="${_esc(lobby.name)}">
          <div class="flex items-baseline justify-between gap-3 mb-2"><h3 class="font-semibold text-lg text-white">${_esc(lobby.name)}</h3><span class="text-xs text-gray-400">${_esc(meta)}</span></div>
          ${rows ? `<ol class="divide-y divide-white/5">${rows}</ol>` : '<p class="text-sm text-gray-400 py-2">Results appear here once the organizer submits this lobby.</p>'}
        </section>`;
      }).join('')}</div>` : '<p class="text-sm text-gray-400">No lobbies have been created yet.</p>';
      return;
    }

    const fmt = (data.format || '').toLowerCase();
    const isDE = fmt.includes('double');

    const explicitGroupSections = Array.isArray(data.group_stage?.groups) ? data.group_stage.groups : [];
    const shouldRenderGroupStage = data.generated_mode === 'group_stage'
      && (explicitGroupSections.length > 0 || data.rounds.some((round) => !!round?.group_name));

    if (shouldRenderGroupStage) {
      const groupSections = explicitGroupSections.length > 0
        ? explicitGroupSections
        : buildGroupSectionsFromRounds(data.rounds);

      let groupedHtml = _buildProjectedSeedingPanel(data.group_context || null);

      groupSections.forEach((group) => {
        const rounds = Array.isArray(group?.rounds) ? group.rounds : [];
        if (!rounds.length) return;
        const gName = group?.group_name || 'Group';
        const isPlayIn = /second\s*chance|play[-\s]?in/i.test(gName);
        const letter = _groupLetter(gName, isPlayIn);
        const accent = _groupAccentColor(gName, isPlayIn);
        const totalMatches = rounds.reduce((acc, r) => acc + ((r.matches || []).length), 0);

        groupedHtml += `<section class="fm-day-card" style="--gcol:${accent}">
          <header class="fm-day-head">
            <div class="flex items-center gap-2.5 min-w-0">
              <span class="ol-grp-crest ol-grp-crest--sm" aria-hidden="true">${_esc(letter)}</span>
              <h3 class="truncate">${_esc(gName)}</h3>
            </div>
            <span>${totalMatches} ${totalMatches === 1 ? 'match' : 'matches'}</span>
          </header>
          <div class="fm-day-body">`;

        rounds.forEach((round) => {
          const title = round?.round_name || (round?.round_number ? `Round ${round.round_number}` : 'Round');
          const matches = round.matches || [];
          matches.forEach((m) => {
            const p1 = m.participant1 || { name: 'TBD', score: null, is_winner: false };
            const p2 = m.participant2 || { name: 'TBD', score: null, is_winner: false };
            const isLive = m.state === 'live';
            const isDone = m.state === 'completed' || m.state === 'forfeit';
            const isMine = _isMyMatch(m);
            const showScore = isLive || isDone;

            let centerHtml = '';
            if (isLive) {
              centerHtml = `<div class="fm-center is-live"><span class="fm-live-badge">LIVE</span><strong class="fm-score">${_esc(String(p1.score ?? 0))} - ${_esc(String(p2.score ?? 0))}</strong></div>`;
            } else if (isDone) {
              centerHtml = `<div class="fm-center is-done"><strong class="fm-score">${_esc(String(p1.score ?? 0))} - ${_esc(String(p2.score ?? 0))}</strong><small>${m.state === 'forfeit' ? 'WO' : 'FT'}</small></div>`;
            } else if (m.scheduled_at) {
              const clockStr = _formatTime(m.scheduled_at, { hour: 'numeric', minute: '2-digit' });
              const dayShort = _formatDate(m.scheduled_at, { day: 'numeric', month: 'short' });
              centerHtml = `<div class="fm-center is-time"><strong>${_esc(clockStr)}</strong><small>${_esc(dayShort)}</small></div>`;
            } else {
              const upLabel = m.state === 'check_in' ? 'Check-in' : m.state === 'ready' ? 'Ready' : 'TBD';
              centerHtml = `<div class="fm-center is-tbd"><strong>${_esc(upLabel)}</strong></div>`;
            }

            groupedHtml += `<article class="fm-match-row${isMine ? ' is-mine' : ''}">
              <div class="fm-match-meta"><span>${_esc(title)}</span>${isMine ? '<b class="fm-my-dot">YOUR MATCH</b>' : ''}</div>
              <div class="fm-match-grid${showScore ? ' has-score' : ''}">
                <div class="fm-side fm-side--left${p1.is_winner ? ' is-win' : ''}">
                  <span class="fm-pname">${_esc(p1.name || 'TBD')}</span>
                  <span class="fm-av" aria-hidden="true">${_renderAvatarInner(p1.name || 'TBD', p1.logo_url || '', 'hub-decision-initial', 'hub-decision-image')}</span>
                  ${showScore ? `<b class="fm-mscore">${_esc(String(p1.score ?? 0))}</b>` : ''}
                </div>
                ${centerHtml}
                <div class="fm-side fm-side--right${p2.is_winner ? ' is-win' : ''}">
                  <span class="fm-av" aria-hidden="true">${_renderAvatarInner(p2.name || 'TBD', p2.logo_url || '', 'hub-decision-initial', 'hub-decision-image')}</span>
                  <span class="fm-pname">${_esc(p2.name || 'TBD')}</span>
                  ${showScore ? `<b class="fm-mscore">${_esc(String(p2.score ?? 0))}</b>` : ''}
                </div>
              </div>
            </article>`;
          });
        });

        groupedHtml += `</div></section>`;
      });

      tree.innerHTML = groupedHtml;
      if (typeof lucide !== 'undefined') lucide.createIcons();
      return;
    }

    if (window.DCBracketRenderer && typeof window.DCBracketRenderer.renderHub === 'function') {
      window.DCBracketRenderer.renderHub(tree, data, { prefix: 'hub-bk' });
      return;
    }

    // Split rounds into UB, LB, GF sections for double elimination
    let sections = [];
    if (isDE) {
      let ub = [], lb = [], gf = [];
      data.rounds.forEach(r => {
        const rn = (r.round_name || '').toLowerCase();
        if (rn.includes('grand') || rn.includes('gf')) gf.push(r);
        else if (rn.includes('lb') || rn.includes('lower')) lb.push(r);
        else ub.push(r);
      });
      if (ub.length) sections.push({ label: 'UPPER BRACKET', cls: 'bk-ub', icon: '🟢', rounds: ub });
      if (lb.length) sections.push({ label: 'LOWER BRACKET', cls: 'bk-lb', icon: '🔴', rounds: lb });
      if (gf.length) sections.push({ label: 'GRAND FINAL',   cls: 'bk-gf', icon: '👑', rounds: gf });
    } else {
      sections.push({ label: '', cls: '', icon: '', rounds: data.rounds });
    }

    // ── Build HTML for all sections ──
    let html = '';
    sections.forEach(sec => {
      const maxMatches = Math.max(...sec.rounds.map(r => (r.matches || []).length), 1);
      const secH = Math.max(maxMatches * 160, 200);

      if (sec.label) {
        html += `<div class="bk-label ${sec.cls}">${sec.icon} ${sec.label}</div>`;
      }
      html += `<div class="bk-section" data-sec="${sec.cls}">`;
      sec.rounds.forEach((round, ri) => {
        html += `<div class="bk-col">`;
        html += `<div class="bk-col-title">${_esc(round.round_name || 'Round')}</div>`;
        html += `<div class="bk-col-body" style="height:${secH}px">`;
        (round.matches || []).forEach(m => { html += matchHTML(m); });
        html += `</div></div>`;
      });
      html += `</div>`;
    });

    tree.innerHTML = html;

    // Draw SVG connector lines after layout renders
    requestAnimationFrame(() => {
      tree.querySelectorAll('.bk-section').forEach(sec => _drawBracketConnectors(sec));
    });
    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  // ── SVG bracket connector lines ──
  function _drawBracketConnectors(section) {
    const cols = section.querySelectorAll('.bk-col');
    if (cols.length < 2) return;

    section.querySelectorAll('.bk-svg').forEach(s => s.remove());

    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.classList.add('bk-svg');
    svg.style.cssText = 'position:absolute;top:0;left:0;width:100%;height:100%;pointer-events:none;z-index:1;overflow:visible;';
    section.appendChild(svg);

    const base = section.getBoundingClientRect();

    for (let ci = 0; ci < cols.length - 1; ci++) {
      const curCards = cols[ci].querySelectorAll('.bk-match');
      const nxtCards = cols[ci + 1].querySelectorAll('.bk-match');
      if (!curCards.length || !nxtCards.length) continue;

      const ratio = Math.max(1, Math.ceil(curCards.length / nxtCards.length));

      nxtCards.forEach((nc, ni) => {
        const nr = nc.getBoundingClientRect();
        const ny = nr.top + nr.height / 2 - base.top;
        const nx = nr.left - base.left;

        for (let j = 0; j < ratio; j++) {
          const idx = ni * ratio + j;
          if (idx >= curCards.length) break;
          const cc = curCards[idx];
          const cr = cc.getBoundingClientRect();
          const cy = cr.top + cr.height / 2 - base.top;
          const cx = cr.right - base.left;
          const mx = (cx + nx) / 2;

          const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
          path.setAttribute('d', `M${cx},${cy} H${mx} V${ny} H${nx}`);
          const isMyPath = cc.hasAttribute('data-mine') || nc.hasAttribute('data-mine');
          path.classList.add(isMyPath ? 'bk-line-mine' : 'bk-line');
          svg.appendChild(path);
        }
      });
    }
  }

  // ──────────────────────────────────────────────────────────
  // Standings Tab — Async Fetch & Render
  // ──────────────────────────────────────────────────────────
  function _groupAccentColor(name, isPlayIn) {
    if (isPlayIn) return '#e5c178';
    const m = String(name || '').match(/([A-H])\s*$/i);
    const idx = m ? (m[1].toUpperCase().charCodeAt(0) - 65) : 0;
    const palette = ['#0a84ff', '#30d158', '#ff9f0a', '#bf5af2', '#32ade6', '#ff375f', '#64d2ff', '#ffd60a'];
    return palette[Math.abs(idx) % palette.length];
  }

  function _groupLetter(name, isPlayIn) {
    if (isPlayIn) return '2C';
    const m = String(name || '').match(/([A-H])\s*$/i);
    return m ? m[1].toUpperCase() : 'G';
  }

  let _standingsMode = 'short'; // FotMob-style 'short' (P, GD, PTS) vs 'full' (PL, W, D, L, +/-, GD, PTS)

  function setStandingsMode(mode) {
    _standingsMode = mode === 'full' ? 'full' : 'short';
    if (_standingsCache) _renderStandings(_standingsCache);
  }

  function _renderGroupTable(group, isMine, forceShort) {
    const settled = group.standings.some(row => row.is_advancing || row.is_eliminated || row.qualification_zone === 'second_chance' || row.qualification_zone === 'direct_qf' || row.qualification_zone === 'playoff_round');
    const hasResults = group.standings.some(row => row.matches_played);
    const isPlayIn = group.stage_role === 'play_in';
    const isPoCg = !isPlayIn && !!(group.playoff_cross_group || _standingsCache?.playoff_cross_group);
    const isFull = !forceShort && _standingsMode === 'full';
    const advCount = Number(group.advancement_count || (isPlayIn ? 4 : 2));
    const accent = _groupAccentColor(group.name, isPlayIn);
    const letter = _groupLetter(group.name, isPlayIn);
    const hint = isPlayIn
      ? (settled ? `Final · Top ${advCount} qualify for Knockout` : `Stage 2 · Fresh 0-pt table · Top ${advCount} qualify`)
      : (settled ? 'Final group standings' : hasResults ? 'Qualification pending' : 'Fixtures scheduled — awaiting kickoff');
    const rows = group.standings.map((row, idx) => {
      let status = '';
      if (row.qualification_zone === 'direct_qf') status = 'Direct QF';
      else if (row.qualification_zone === 'playoff_round') status = 'Playoff';
      else if (row.qualification_zone === 'direct_knockout') status = 'Direct R16';
      else if (row.qualification_zone === 'second_chance') status = 'Second Chance';
      else if (row.is_advancing) status = 'Qualified';
      else if (row.is_eliminated) status = 'Eliminated';
      else if (row.tie_pending) status = 'Tie pending';
      const pos = idx + 1;
      const zone = isPoCg
        ? (pos === 1 ? 'direct' : (pos <= 3 ? 'play_in' : 'out'))
        : (pos <= advCount ? 'direct' : (!isPlayIn && pos === advCount + 1 ? 'play_in' : 'out'));
      const gdVal = Number(row.goal_difference || 0);
      const gdTxt = (gdVal > 0 ? '+' : '') + String(gdVal);
      const gf = Number(row.goals_for ?? row.points_for ?? 0);
      const ga = Number(row.goals_against ?? row.points_against ?? 0);
      const fullCols = isFull
        ? `<td>${_esc(Number(row.won ?? row.wins ?? 0))}</td><td>${_esc(Number(row.drawn ?? row.draws ?? 0))}</td><td>${_esc(Number(row.lost ?? row.losses ?? 0))}</td><td class="ol-gfga">${_esc(`${gf}-${ga}`)}</td>`
        : '';
      return `<tr data-zone="${zone}"${row.is_you ? ' data-mine' : ''}>
        <td>${hasResults ? _esc(row.rank || pos) : pos}</td>
        <th scope="row"><div class="ol-group-identity">
          ${_renderPortrait(row.name, row.logo_url, 'ol-group-avatar')}
          <span class="ol-player-name" title="${_esc(row.name)}">${_esc(row.name)}</span>${row.is_you ? '<small class="ol-you-pill">YOU</small>' : ''}${status ? `<small class="ol-zone-tag">${status}</small>` : ''}
        </div></th>
        <td>${_esc(Number(row.matches_played || 0))}</td>
        ${fullCols}
        <td>${_esc(gdTxt)}</td>
        <td>${_esc(row.points ?? 0)}</td>
      </tr>`;
    }).join('');
    const badge = isPlayIn
      ? '<span class="ol-grp-tag ol-grp-tag--pi">Stage 2</span>'
      : (isMine ? '<span class="ol-grp-tag ol-grp-tag--mine">Your Group</span>' : '');
    const legend = isPlayIn
      ? `<div class="ol-zone-legend"><span><i class="is-dir"></i>Top ${advCount} qualify for Knockout</span></div>`
      : (isPoCg
          ? `<div class="ol-zone-legend"><span><i class="is-dir"></i>1st Direct QF</span><span><i class="is-pi"></i>2nd–3rd Playoff</span></div>`
          : `<div class="ol-zone-legend"><span><i class="is-dir"></i>Top ${advCount} Direct R16</span><span><i class="is-pi"></i>#${advCount + 1} Second Chance</span></div>`);
    const headCols = isFull
      ? `<th scope="col" aria-label="Position">#</th><th scope="col">Player</th><th scope="col">PL</th><th scope="col">W</th><th scope="col">D</th><th scope="col">L</th><th scope="col">+/-</th><th scope="col">GD</th><th scope="col">PTS</th>`
      : `<th scope="col" aria-label="Position">#</th><th scope="col">Player</th><th scope="col" aria-label="Played">P</th><th scope="col" aria-label="Goal difference">GD</th><th scope="col">PTS</th>`;
    const colGroup = isFull
      ? `<colgroup><col class="ol-rank"><col style="min-width:120px"><col class="ol-stat-xs"><col class="ol-stat-xs"><col class="ol-stat-xs"><col class="ol-stat-xs"><col class="ol-stat"><col class="ol-stat-xs"><col class="ol-stat-xs"></colgroup>`
      : `<colgroup><col class="ol-rank"><col><col class="ol-stat"><col class="ol-stat"><col class="ol-stat"></colgroup>`;
    return `<section class="ol-group-table-block" style="--gcol:${accent}"${isPlayIn ? ' data-stage="play_in"' : ''}>
      <header class="ol-grp-head">
        <span class="ol-grp-crest" aria-hidden="true">${_esc(letter)}</span>
        <div class="ol-grp-title-wrap">
          <div class="ol-grp-title-row"><h3>${_esc(group.name)}</h3>${badge}</div>
          <p>${hint}</p>
        </div>
      </header>
      <div class="ol-table-scroll">
        <table class="ol-group-table${isFull ? ' is-full' : ''}" aria-label="${_esc(group.name)} standings">
          ${colGroup}
          <thead><tr>${headCols}</tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
      ${legend}
    </section>`;
  }

  function _renderMyGroupPreview(data) {
    const panel = document.getElementById('hub-overview-group-preview');
    if (!panel) return;
    const playInMine = data?.groups?.find(group => group.stage_role === 'play_in' && group.standings?.some(row => row.is_you));
    const mine = playInMine || data?.groups?.find(group => group.standings?.some(row => row.is_you));
    panel.hidden = !mine || _shell?.dataset.participationState !== 'grouped';
    if (!panel.hidden) panel.innerHTML = _renderGroupTable(mine, true, true);
  }

  async function _fetchStandings() {
    const url = _shell?.dataset.apiStandings;
    if (!url) return;

    const container = document.getElementById('hub-standings-data');
    if (container) _showLoading('hub-standings-data', 'Loading standings…');
    _hide('standings-empty');

    try {
      const resp = await fetch(url, { credentials: 'same-origin' });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      _standingsCache = data;
      _renderMyGroupPreview(data);
      _hide('standings-skeleton');
      _renderStandings(data);
    } catch (err) {
      console.warn('[HubEngine] Standings fetch failed:', err.message);
      _hide('standings-skeleton');
      const target = container ? 'hub-standings-data' : 'standings-empty';
      _showError(target, 'Failed to load standings. Please try again.', 'standings');
    }
  }

  function _renderStandings(data) {
    _hide('standings-skeleton');

    if (!data.has_standings) {
      _show('standings-empty');
      return;
    }

    _show('standings-format-badge');
    const container = document.getElementById('hub-standings-container');
    if (!container) return;

    let html = '';

    // ── Esports placement tier helpers ──
    function placementLabel(rank, total) {
      if (rank === 1) return '1st';
      if (rank === 2) return '2nd';
      if (rank === 3) return '3rd';
      if (rank <= 4) return '3rd–4th';
      if (rank <= 6) return '5th–6th';
      if (rank <= 8) return '5th–8th';
      if (rank <= 12) return '9th–12th';
      if (rank <= 16) return '13th–16th';
      return `${rank}th`;
    }
    function tierColor(rank) {
      if (rank === 1) return '#FFB800';
      if (rank === 2) return '#C0C0C0';
      if (rank <= 4) return '#CD7F32';
      if (rank <= 8) return '#E2B761';
      return '#4B5563';
    }
    function tierBg(rank) {
      if (rank === 1) return 'rgba(255,184,0,0.08)';
      if (rank === 2) return 'rgba(192,192,192,0.06)';
      if (rank <= 4) return 'rgba(205,127,50,0.05)';
      return 'transparent';
    }
    function tierIcon(rank) {
      if (rank === 1) return '👑';
      if (rank === 2) return '🥈';
      if (rank === 3) return '🥉';
      return '';
    }

    // ── Bracket-derived standings (no groups) ──
    if (data.standings_type === 'bracket' && Array.isArray(data.rows)) {

      // ── Champion banner (premium) ──
      const champ = data.is_final === false ? null : data.rows.find(r => r.rank === 1);
      if (data.is_final === false) {
        html += `<p class="text-sm text-gray-400 mb-4">Results so far. The champion is named when the final is played and the organizer completes the tournament.</p>`;
      }
      if (champ) {
        html += `<div class="premium-card p-8 mb-8 border-l-4 border-l-yellow-400 relative overflow-hidden">`;
        html += `<div class="absolute top-0 right-0 w-32 h-32 bg-gradient-to-bl from-yellow-400/10 to-transparent rounded-bl-full"></div>`;
        html += `<div class="flex items-center gap-6 relative z-10">`;
        html += `<div style="background:linear-gradient(135deg,#FFB800,#E08800);box-shadow:0 0 30px rgba(255,184,0,0.3);" class="w-16 h-16 rounded-xl flex items-center justify-center text-3xl">👑</div>`;
        html += `<div>`;
        html += `<div class="text-xs text-yellow-400 mb-1">Tournament Champion</div>`;
        html += `<div class="font-display font-black text-3xl text-white">${_esc(champ.name)}</div>`;
        html += `<div class="text-xs text-gray-400 mt-1">${champ.wins}W – ${champ.losses}L · Maps ${champ.map_wins || 0}–${champ.map_losses || 0} · RD ${champ.round_diff > 0 ? '+' : ''}${champ.round_diff}</div>`;
        html += `</div></div></div>`;
      }

      // ── Final placements table (premium) ──
      html += `<div class="premium-card overflow-x-auto p-1">`;
      html += `<table class="w-full text-left border-collapse">`;
      html += `<thead><tr class="bg-black/40 border-b border-white/10">`;
      html += `<th class="p-5 text-xs font-bold text-gray-500 w-16 text-center">Place</th>`;
      html += `<th class="p-5 text-xs font-bold text-gray-500 min-w-[200px]">Team</th>`;
      html += `<th class="p-5 text-xs font-bold text-gray-500 text-center">Series</th>`;
      html += `<th class="p-5 text-xs font-bold text-gray-500 text-center hidden md:table-cell">Maps</th>`;
      html += `<th class="p-5 text-xs font-bold text-gray-500 text-center hidden md:table-cell">Rnd Diff</th>`;
      html += `<th class="p-5 text-xs font-bold text-gray-500 text-right pr-8">Win%</th>`;
      html += `</tr></thead><tbody class="divide-y divide-white/5">`;

      data.rows.forEach(row => {
        const tc = tierColor(row.rank);
        let rankBadge;
        if (row.rank === 1) {
          rankBadge = `<div style="background:linear-gradient(135deg,#FFB800,#E08800);box-shadow:0 0 12px rgba(255,184,0,0.35);" class="w-8 h-8 rounded font-black flex items-center justify-center mx-auto text-white">1</div>`;
        } else if (row.rank === 2) {
          rankBadge = `<div style="background:linear-gradient(135deg,#C0C0C0,#808080);" class="w-8 h-8 rounded font-black flex items-center justify-center mx-auto text-gray-900">${row.rank}</div>`;
        } else if (row.rank <= 4) {
          rankBadge = `<div style="background:linear-gradient(135deg,#CD7F32,#7B4A1A);" class="w-8 h-8 rounded font-black flex items-center justify-center mx-auto text-white">${row.rank}</div>`;
        } else {
          rankBadge = `<div class="w-8 h-8 rounded bg-gray-800 text-gray-400 font-black flex items-center justify-center mx-auto">${row.rank}</div>`;
        }
        const isYou = row.is_you;
        const youRowCls = isYou ? 'bg-white/5 hover:bg-white/5 transition border-l-4 border-l-[#E2B761] relative' : 'hover:bg-white/5 transition';
        const nameCls = isYou ? 'font-display font-bold text-lg text-[color:var(--ol-saffron)]' : 'font-display font-bold text-lg text-white';
        const avatarRing = isYou ? ' ring-2 ring-[#E2B761]' : '';
        const youLabel = isYou ? `<span class="text-xs text-[color:var(--ol-saffron)] font-bold">You</span>` : '';
        const totalGames = row.wins + row.losses;
        const winPct = totalGames > 0 ? Math.round((row.wins / totalGames) * 100) : 0;
        const mapW = row.map_wins || 0;
        const mapL = row.map_losses || 0;
        const rdSign = row.round_diff > 0 ? '+' : '';
        const avatarInner = _renderAvatarInner(row.name || 'TBD', row.logo_url || '', '', 'w-10 h-10 rounded-lg object-cover');

        html += `<tr class="${youRowCls}">`;
        html += `<td class="p-5 text-center">${rankBadge}</td>`;
        html += `<td class="p-5"><div class="flex items-center gap-4"><div class="w-10 h-10 rounded-lg bg-[#050508] overflow-hidden${avatarRing}">${avatarInner}</div><div class="flex flex-col"><span class="${nameCls}">${_esc(row.name)}</span>${youLabel}</div></div></td>`;
        html += `<td class="p-5 text-center"><span class=""><span style="color:#7fd3a0" class="font-bold">${row.wins}</span><span class="text-gray-600 mx-1">–</span><span style="color:#f0857b">${row.losses}</span></span></td>`;
        html += `<td class="p-5 text-center text-gray-300 hidden md:table-cell">${mapW}–${mapL}</td>`;
        html += `<td class="p-5 text-center ${row.round_diff > 0 ? 'text-[#7fd3a0]' : row.round_diff < 0 ? 'text-[#f0857b]' : 'text-gray-400'} hidden md:table-cell">${rdSign}${row.round_diff}</td>`;
        html += `<td class="p-5 text-right pr-8"><div class="flex items-center gap-2 justify-end"><div class="w-16 h-1.5 bg-white/10 rounded-full overflow-hidden"><div class="h-full rounded-full" style="width:${winPct}%;background:${tc}"></div></div><span class="text-sm font-bold text-gray-300">${winPct}%</span></div></td>`;
        html += `</tr>`;
      });

      html += `</tbody></table></div>`;
    }

    // Separate Stage 2 (Second Chance Group) cleanly from Stage 1 Groups, putting the player's group first.
    else if (Array.isArray(data.groups) && data.groups.length) {
      html += `<div class="fm-seg-bar" role="group" aria-label="Table detail level">
        <button type="button" class="fm-seg-btn${_standingsMode !== 'full' ? ' is-active' : ''}" data-click="HubEngine.setStandingsMode" data-click-args='["short"]'>Short</button>
        <button type="button" class="fm-seg-btn${_standingsMode === 'full' ? ' is-active' : ''}" data-click="HubEngine.setStandingsMode" data-click-args='["full"]'>Full</button>
      </div>`;
      const playInGroups = data.groups.filter(g => g.stage_role === 'play_in');
      const primaryGroups = data.groups.filter(g => g.stage_role !== 'play_in');
      if (playInGroups.length) {
        html += `<div class="space-y-4 mb-6"><h3 class="text-xs font-bold uppercase tracking-wider text-amber-300/90">Stage 2 · ${_esc(data.play_in_name || 'Second Chance Group')}</h3>`;
        for (const group of playInGroups) {
          const isMine = group.standings?.some(row => row.is_you);
          html += _renderGroupTable(group, isMine);
        }
        html += `</div>`;
      }
      if (primaryGroups.length) {
        if (playInGroups.length) {
          html += `<h3 class="text-xs font-bold uppercase tracking-wider text-gray-400 mb-3">Stage 1 · Group Stage</h3>`;
        }
        const mine = primaryGroups.find(group => group.standings?.some(row => row.is_you));
        const ordered = mine ? [mine, ...primaryGroups.filter(group => group !== mine)] : primaryGroups;
        for (const group of ordered) {
          html += _renderGroupTable(group, group === mine);
        }
      }
    } else {
      _show('standings-empty');
      return;
    }

    container.innerHTML = html;
    container.classList.remove('hidden');
    if (typeof lucide !== 'undefined') lucide.createIcons();
    _updateStandingsIntelligence(data);
  }

  // ── Standings intelligence banner ──
  function _updateStandingsIntelligence(data) {
    const el = document.getElementById('hub-standings-intelligence');
    if (!el) return;
    if (Array.isArray(data.groups)) { el.classList.add('hidden'); return; }

    // Find the user's row across groups or bracket rows
    let myRow = null;
    let myGroup = null;
    if (Array.isArray(data.groups)) {
      for (const g of data.groups) {
        for (const r of (g.standings || [])) {
          if (r.is_you) { myRow = r; myGroup = g.name; break; }
        }
        if (myRow) break;
      }
    } else if (Array.isArray(data.rows)) {
      myRow = data.rows.find(r => r.is_you);
    }

    if (!myRow) { el.classList.add('hidden'); return; }

    let msg = '';
    let icon = 'user';
    let color = 'cyan';

    if (myRow.is_advancing) {
      icon = 'trophy';
      color = 'emerald';
      msg = myGroup
        ? `Rank #${myRow.rank} in ${myGroup} — <span class="text-emerald-400 font-bold">Qualified for Knockout</span>`
        : `Rank #${myRow.rank} — Advancing`;
    } else if (myRow.is_eliminated) {
      icon = 'eye';
      color = 'gray';
      msg = myGroup
        ? `Rank #${myRow.rank} in ${myGroup} — Eliminated from group stage`
        : `Rank #${myRow.rank} — Eliminated`;
    } else {
      msg = (myGroup && !myRow.matches_played)
        ? `<span class="text-white">${_esc(myGroup)}</span> · Standings begin after the first fixture`
        : myGroup
        ? `You are ranked <span class="text-white font-bold">#${myRow.rank}</span> in ${myGroup}`
        : `You are ranked <span class="text-white font-bold">#${myRow.rank}</span>`;

      const adv = data.advancing_per_group;
      if (adv && myGroup && myRow.matches_played) {
        msg += ` · Top ${adv} advance to Knockout`;
      }
    }

    const borderCls = color === 'emerald' ? 'border-emerald-500/20 bg-emerald-500/[0.04]' :
                      color === 'gray' ? 'border-gray-500/20 bg-gray-500/[0.04]' :
                      'border-transparent bg-cyan-500/[0.04]';
    const iconCls = color === 'emerald' ? 'text-emerald-400' :
                    color === 'gray' ? 'text-gray-400' :
                    'text-[color:var(--ol-saffron)]';

    el.innerHTML = `<div class="rounded-xl p-3.5 border ${borderCls} flex items-center gap-3">
      <i data-lucide="${icon}" class="w-4 h-4 ${iconCls} flex-shrink-0"></i>
      <p class="text-xs text-gray-300">${msg}</p>
    </div>`;
    el.classList.remove('hidden');
    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  // ──────────────────────────────────────────────────────────
  // Matches Tab — Async Fetch & Render
  // ──────────────────────────────────────────────────────────
  // ── Announcement intelligence card (populated after matches fetch) ──
  function _updateAnnouncementIntelligence(data) {
    const el = document.getElementById('hub-ann-intelligence');
    if (!el) return;

    const active = Array.isArray(data.active_matches) ? data.active_matches : [];
    const history = Array.isArray(data.match_history) ? data.match_history : [];
    const myPid = data.my_participant_id || null;
    const currentStage = data.current_stage || null;
    const tournamentFormat = data.tournament_format || null;
    const isGroupPlayoff = tournamentFormat === 'group_playoff';

    // Find user's next scheduled/upcoming match
    let myNext = null;
    if (myPid) {
      for (const m of active) {
        const p1id = m.participant1?.id || m.p1_id || null;
        const p2id = m.participant2?.id || m.p2_id || null;
        if (p1id === myPid || p2id === myPid) {
          const s = String(m.state || '');
          if (s === 'scheduled' || s === 'check_in' || s === 'ready') {
            myNext = m;
            break;
          }
        }
      }
    }

    if (!myNext && active.length === 0 && !isGroupPlayoff) {
      el.classList.add('hidden');
      return;
    }

    let html = '';

    // ── Lifecycle Intelligence: Stage Transition Banner ──
    if (isGroupPlayoff && currentStage === 'knockout_stage') {
      const cancelledGroupMatches = history.filter(m => m.state === 'cancelled' && m.phase === 'group_stage').length;
      const knockoutMatches = active.length;
      html += `<div class="flex items-center gap-2.5 mb-3 p-3 rounded-lg" style="background:rgba(16,185,129,0.06);border:1px solid rgba(16,185,129,0.15);">`;
      html += `<div class="w-6 h-6 rounded-md flex items-center justify-center flex-shrink-0" style="background:rgba(16,185,129,0.15);"><i data-lucide="check-circle" class="w-3.5 h-3.5 text-emerald-400"></i></div>`;
      html += `<div>`;
      html += `<span class="text-xs font-bold text-emerald-400">Group Stage Complete</span>`;
      html += `<span class="text-xs text-gray-500 ml-2">Knockout bracket is now live`;
      if (knockoutMatches) html += ` · ${knockoutMatches} match${knockoutMatches > 1 ? 'es' : ''} scheduled`;
      html += `</span></div></div>`;
    }

    // ── Lifecycle Event Cards ──
    const lifecycleEvents = [];

    // Event: Group Stage Complete
    if (isGroupPlayoff && currentStage === 'knockout_stage') {
      lifecycleEvents.push({ icon: 'check-circle', color: 'emerald', title: 'Group Stage Complete', desc: 'All group matches concluded. Bracket seeded from final standings.' });
    }

    // Event: Group Draw Complete (groups exist but still in group stage)
    if (isGroupPlayoff && currentStage === 'group_stage' && active.length > 0) {
      lifecycleEvents.push({ icon: 'layers', color: 'cyan', title: 'Group Draw Complete', desc: 'Groups have been drawn. Group stage matches are underway.' });
    }

    // Event: Bracket Published / Knockout Active
    if (currentStage === 'knockout_stage' && active.length > 0) {
      const knockoutActive = active.filter(m => m.phase === 'knockout_stage' || m.round_name !== 'Group Stage');
      if (knockoutActive.length > 0) {
        lifecycleEvents.push({ icon: 'git-branch', color: 'cyan', title: 'Bracket Published', desc: knockoutActive.length + ' knockout match' + (knockoutActive.length > 1 ? 'es' : '') + ' in bracket.' });
      }
    }

    // Event: Tournament Complete / Rewards Available (all matches done, effective status = completed)
    const allMatchesDone = active.length === 0 && history.length > 0;
    const effectiveStatus = data.effective_status || data.status || null;
    if (allMatchesDone && effectiveStatus === 'completed') {
      lifecycleEvents.push({ icon: 'trophy', color: 'amber', title: 'Tournament Complete', desc: 'All matches concluded. Final standings and rewards are available.' });
    }

    // Events derived from user's match data
    if (myPid) {
      // Find user's completed knockout matches
      const myCompleted = history.filter(m => {
        const p1id = m.participant1?.id || m.p1_id || null;
        const p2id = m.participant2?.id || m.p2_id || null;
        return (p1id === myPid || p2id === myPid) && m.state === 'completed';
      });
      const myKnockoutWins = myCompleted.filter(m => m.winner_id === myPid);
      const myKnockoutLosses = myCompleted.filter(m => m.winner_id && m.winner_id !== myPid);

      // Event: Advanced in bracket (won a knockout match)
      if (myKnockoutWins.length > 0 && currentStage === 'knockout_stage') {
        lifecycleEvents.push({ icon: 'trending-up', color: 'emerald', title: 'Advanced', desc: 'Won ' + myKnockoutWins.length + ' knockout match' + (myKnockoutWins.length > 1 ? 'es' : '') + '. Moving forward in the bracket.' });
      }

      // Event: Eliminated (lost in knockout, no next match)
      if (myKnockoutLosses.length > 0 && !myNext && currentStage === 'knockout_stage') {
        lifecycleEvents.push({ icon: 'x-circle', color: 'red', title: 'Eliminated', desc: 'Your tournament run has ended. Check the bracket for final results.' });
      }

      // Event: Opponent Assigned
      if (myNext) {
        const p1id = myNext.participant1?.id || myNext.p1_id || null;
        const oppName = (p1id === myPid)
          ? (myNext.participant2?.name || myNext.p2_name || 'TBD')
          : (myNext.participant1?.name || myNext.p1_name || 'TBD');
        if (oppName && oppName !== 'TBD') {
          lifecycleEvents.push({ icon: 'crosshair', color: 'amber', title: 'Opponent Assigned', desc: 'You face ' + oppName + ' in your next match.' });
        }
      }

      // Event: Check-in Open
      if (myNext && myNext.state === 'check_in') {
        lifecycleEvents.push({ icon: 'ticket', color: 'amber', title: 'Check-in Open', desc: 'Check in now to confirm your participation.', urgent: true });
      }

      // Event: Match Ready
      if (myNext && myNext.state === 'ready') {
        lifecycleEvents.push({ icon: 'zap', color: 'amber', title: 'Match Ready', desc: 'Both players checked in. Enter the match lobby.', urgent: true });
      }

      // Event: Lobby timing
      if (myNext && myNext.state === 'scheduled' && myNext.scheduled_at) {
        try {
          const d = new Date(myNext.scheduled_at);
          const diff = d.getTime() - Date.now();
          if (diff > 0 && diff <= 1800000) {
            lifecycleEvents.push({ icon: 'clock', color: 'amber', title: 'Lobby Opens Soon', desc: 'Match lobby opens in less than 30 minutes.' });
          }
        } catch (_) {}
      }

      // Event: Match Live (user's match is currently in progress)
      if (myPid) {
        const myLiveMatch = active.find(m => {
          const p1id = m.participant1?.id || m.p1_id || null;
          const p2id = m.participant2?.id || m.p2_id || null;
          return (p1id === myPid || p2id === myPid) && String(m.state || '') === 'live';
        });
        if (myLiveMatch) {
          lifecycleEvents.push({ icon: 'radio', color: 'red', title: 'Match Live', desc: 'Your match is in progress right now.', urgent: true });
        }
      }
    }

    // Render lifecycle event cards
    if (lifecycleEvents.length > 0) {
      html += `<div class="space-y-2 mb-4">`;
      const colorMap = { emerald: 'rgba(16,185,129,VAL)', cyan: 'rgba(6,182,212,VAL)', amber: 'rgba(245,158,11,VAL)', red: 'rgba(239,68,68,VAL)' };
      for (const evt of lifecycleEvents) {
        const cFn = colorMap[evt.color] || colorMap.cyan;
        const border = cFn.replace('VAL', '0.2');
        const bg = cFn.replace('VAL', '0.04');
        const iconColor = evt.color === 'emerald' ? 'text-emerald-400' : evt.color === 'amber' ? 'text-amber-400' : evt.color === 'red' ? 'text-red-400' : 'text-[color:var(--ol-saffron)]';
        html += `<div class="flex items-start gap-2.5 p-2.5 rounded-lg" style="background:${bg};border:1px solid ${border};">`;
        html += `<i data-lucide="${_esc(evt.icon)}" class="w-3.5 h-3.5 ${iconColor} mt-0.5 flex-shrink-0"></i>`;
        html += `<div><span class="text-xs font-bold text-white">${_esc(evt.title)}</span>`;
        html += `<span class="text-xs text-gray-500 ml-1.5">${_esc(evt.desc)}</span></div>`;
        if (evt.urgent) html += `<span class="ml-auto text-[8px] font-black text-amber-400 flex-shrink-0 mt-0.5">Action</span>`;
        html += `</div>`;
      }
      html += `</div>`;
    }

    // ── Your Status Section ──
    html += `<div class="flex items-center gap-2 mb-3">`;
    html += `<span class="hub-badge bg-white/5 text-[color:var(--ol-saffron)] border border-white/15"><i data-lucide="compass" class="w-3 h-3"></i> Your Status</span>`;
    html += `</div>`;

    if (myNext) {
      const p1id = myNext.participant1?.id || myNext.p1_id || null;
      const oppName = (p1id === myPid)
        ? (myNext.participant2?.name || myNext.p2_name || 'TBD')
        : (myNext.participant1?.name || myNext.p1_name || 'TBD');
      const stateLabel = myNext.state === 'check_in' ? 'Check-in Open'
                       : myNext.state === 'ready' ? 'Match Ready'
                       : 'Scheduled';
      const schedAt = myNext.scheduled_at;
      let timeHint = '';
      if (schedAt) {
        try {
          const d = new Date(schedAt);
          if (!isNaN(d.getTime())) {
            const diff = d.getTime() - Date.now();
            if (diff > 0 && diff < 86400000) {
              const hrs = Math.floor(diff / 3600000);
              const mins = Math.floor((diff % 3600000) / 60000);
              timeHint = hrs > 0 ? `in ${hrs}h ${mins}m` : `in ${mins}m`;
            } else {
              timeHint = d.toLocaleString('en-US', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
            }
          }
        } catch (_) {}
      }

      // Stage context for knockout matches
      const phaseHint = (isGroupPlayoff && currentStage === 'knockout_stage' && myNext.round_name)
        ? ` · ${myNext.round_name}` : '';

      html += `<h4 class="font-display font-bold text-base text-white mb-1">Next Match: vs ${_esc(oppName)}</h4>`;
      html += `<p class="text-xs text-gray-400">`;
      html += `<span class="font-bold text-[#FFB800]">${stateLabel}</span>`;
      if (timeHint) html += ` · ${timeHint}`;
      html += phaseHint;
      html += `</p>`;
      if (myNext.state === 'scheduled') {
        html += `<p class="text-xs text-gray-600 mt-2 italic">Lobby opens 30 minutes before match time.</p>`;
      }
    } else if (myPid) {
      // Participant with no upcoming match — check elimination
      const hasLive = active.some(m => m.state === 'live');
      const myFinished = history.filter(m => {
        const p1id = m.participant1?.id || m.p1_id || null;
        const p2id = m.participant2?.id || m.p2_id || null;
        return p1id === myPid || p2id === myPid;
      });
      const myLosses = myFinished.filter(m => {
        return m.loser_id === myPid || (m.winner_id && m.winner_id !== myPid);
      });

      if (isGroupPlayoff && currentStage === 'knockout_stage' && active.length === 0 && myFinished.length > 0) {
        // All knockout matches done and no more scheduled — tournament ending
        html += `<h4 class="font-display font-bold text-base text-white mb-1">Tournament Complete</h4>`;
        html += `<p class="text-xs text-gray-400">All matches have concluded. Check the bracket for final results.</p>`;
      } else if (hasLive) {
        html += `<h4 class="font-display font-bold text-base text-white mb-1">Matches In Progress</h4>`;
        html += `<p class="text-xs text-gray-400">Other matches are being played. Your next match will be determined by current results.</p>`;
      } else {
        html += `<h4 class="font-display font-bold text-base text-white mb-1">Still Competing</h4>`;
        html += `<p class="text-xs text-gray-400">No immediate action needed. Check the Matches tab for updates.</p>`;
      }
    } else {
      // Spectator
      const liveCount = active.filter(m => m.state === 'live').length;
      const upcomingCount = active.filter(m => m.state === 'scheduled' || m.state === 'check_in' || m.state === 'ready').length;
      if (liveCount) {
        html += `<h4 class="font-display font-bold text-base text-white mb-1">${liveCount} Match${liveCount > 1 ? 'es' : ''} Live Now</h4>`;
      } else if (upcomingCount) {
        html += `<h4 class="font-display font-bold text-base text-white mb-1">${upcomingCount} Match${upcomingCount > 1 ? 'es' : ''} Upcoming</h4>`;
      } else if (isGroupPlayoff && currentStage === 'knockout_stage') {
        html += `<h4 class="font-display font-bold text-base text-white mb-1">Knockout Stage Active</h4>`;
        html += `<p class="text-xs text-gray-400">Group stage is complete. Watch the knockout bracket unfold.</p>`;
      }
      if (liveCount || upcomingCount) {
        html += `<p class="text-xs text-gray-400">Follow along in the Matches and Bracket tabs.</p>`;
      }
    }

    el.innerHTML = html;
    el.classList.remove('hidden');
    if (typeof lucide !== 'undefined') lucide.createIcons({ nodes: [el] });
  }

  async function _fetchMatches() {
    const url = _shell?.dataset.apiMatches;
    if (!url) return;

    _show('matches-skeleton');
    _showLoading('hub-match-cards', 'Loading matches…');
    _hide('matches-empty');

    try {
      const resp = await fetch(url, { credentials: 'same-origin' });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      _matchesCache = data;
      _matchesCacheFetchedAt = Date.now();
      _hide('matches-skeleton');
      _renderMatches(data);
      _updateAnnouncementIntelligence(data);
    } catch (err) {
      console.warn('[HubEngine] Matches fetch failed:', err.message);
      _hide('matches-skeleton');
      _showError('hub-match-cards', 'Failed to load matches. Please try again.', 'matches');
    }
  }

  function _matchStatePriority(match) {
    const state = String(match?.state || '').toLowerCase();
    if (state === 'live') return 0;
    if (state === 'ready') return 1;
    if (state === 'check_in') return 2;
    if (state === 'pending_result') return 3;
    if (state === 'scheduled') return 4;
    return 5;
  }

  function _sortMatchesByUrgency(matches) {
    const list = Array.isArray(matches) ? matches.slice() : [];
    const nowMs = Date.now();

    return list.sort((a, b) => {
      const aPriority = _matchStatePriority(a);
      const bPriority = _matchStatePriority(b);
      if (aPriority !== bPriority) return aPriority - bPriority;

      const aTime = _toValidDate(a?.scheduled_at);
      const bTime = _toValidDate(b?.scheduled_at);
      const aTs = aTime ? aTime.getTime() : Number.POSITIVE_INFINITY;
      const bTs = bTime ? bTime.getTime() : Number.POSITIVE_INFINITY;

      const aDistance = Number.isFinite(aTs) ? Math.abs(aTs - nowMs) : Number.POSITIVE_INFINITY;
      const bDistance = Number.isFinite(bTs) ? Math.abs(bTs - nowMs) : Number.POSITIVE_INFINITY;
      if (aDistance !== bDistance) return aDistance - bDistance;
      if (aTs !== bTs) return aTs - bTs;

      const aNumber = Number.parseInt(String(a?.match_number || '0'), 10);
      const bNumber = Number.parseInt(String(b?.match_number || '0'), 10);
      return aNumber - bNumber;
    });
  }

  function _sortMatchHistory(matches) {
    const list = Array.isArray(matches) ? matches.slice() : [];
    return list.sort((a, b) => {
      const aTime = _toValidDate(a?.completed_at) || _toValidDate(a?.scheduled_at);
      const bTime = _toValidDate(b?.completed_at) || _toValidDate(b?.scheduled_at);
      const aTs = aTime ? aTime.getTime() : 0;
      const bTs = bTime ? bTime.getTime() : 0;
      if (aTs !== bTs) return bTs - aTs;

      const aNumber = Number.parseInt(String(a?.match_number || '0'), 10);
      const bNumber = Number.parseInt(String(b?.match_number || '0'), 10);
      return bNumber - aNumber;
    });
  }

  function _renderMatchIdentityBlock(name, mediaUrl, sideLabel, sideClass = '') {
    const safeName = name || 'TBD';
    const avatar = _renderAvatarInner(safeName, mediaUrl || '', 'hub-match-side-initial', 'hub-match-side-image');
    return `
      <div class="hub-match-side ${sideClass}">
        <div class="hub-match-side-avatar">${avatar}</div>
        <div class="min-w-0">
          <p class="hub-match-side-label">${_esc(sideLabel || 'Side')}</p>
          <p class="hub-match-side-name" title="${_esc(safeName)}">${_esc(safeName)}</p>
        </div>
      </div>`;
  }

  function _matchKickoffLabel(match) {
    const scheduled = _toValidDate(match?.scheduled_at);
    if (!scheduled) return 'Schedule pending';
    return _formatDateTime(scheduled, {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  }

  // What the player has to do next, in words. The server picks the code (views/hub.py match_next_step); this adds the
  // local kick-off time and who the opponent is. `room` marks steps that continue in the match room.
  function _nextStepCopy(match) {
    const ns = match && match.next_step;
    if (!ns || !ns.viewer_is_player) return null;
    const opponent = match.opponent_name && match.opponent_name !== 'TBD' ? match.opponent_name : 'your opponent';
    const when = match.scheduled_at
      ? _formatDateTime(match.scheduled_at, { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
      : '';
    const lead = Number(match.lobby_window_minutes_before || 0);
    const copy = {
      opponent_pending: ['Opponent not decided yet', 'Waiting for the earlier match in this round to finish. You will be notified when it is set.'],
      awaiting_schedule: ['Waiting for a kick-off time', 'The organizer has not set a time yet. It will appear here as soon as they do.'],
      scheduled: [when ? `Kick-off ${when}` : 'Scheduled', lead ? `The match room opens ${lead} minutes before kick-off.` : 'The match room opens shortly before kick-off.'],
      check_in: ['Check in now', 'Confirm you are ready so the match can start on time.', 'Open match room'],
      enter_room: ['The room is open', `Join ${opponent}, play the match, then report the score in the room.`, 'Enter match room'],
      in_progress: ['Match in progress', 'When it ends, report the final score in the match room.', 'Open match room'],
      report_result: ['Report your result', ns.opponent_submitted
        ? `${opponent} has already submitted. Enter your score in the match room; scores stay hidden until both sides are in.`
        : `Enter the final score against ${opponent} in the match room. Scores stay hidden until both sides submit.`, 'Report result'],
      awaiting_opponent_report: ['Your score is in', `Waiting for ${opponent} to submit theirs. Scores stay hidden until both sides are in.`],
      disputed: ['Result under review', 'The organizer is reviewing this match. The outcome will appear here.', 'View match room'],
    }[ns.code];
    if (!copy) return null;
    return { code: ns.code, tone: ns.tone, headline: copy[0], detail: copy[1], cta: copy[2] || '' };
  }

  function _renderNextStep(match) {
    const step = _nextStepCopy(match);
    if (!step) return '';
    const tones = {
      action: 'border-[color:var(--ol-saffron)]/40 bg-[color:var(--ol-saffron)]/[0.07]',
      live: 'border-[#7fd3a0]/35 bg-[#7fd3a0]/[0.06]',
      alert: 'border-[#f0857b]/35 bg-[#f0857b]/[0.06]',
      wait: 'border-white/10 bg-white/[0.03]',
    };
    const icons = { action: 'arrow-right-circle', live: 'radio', alert: 'alert-triangle', wait: 'clock', done: 'check' };
    const hasRoom = Boolean(match.match_room_url) && Boolean(step.cta);
    const button = hasRoom
      ? `<button type="button" data-click="HubEngine.openMatchRoom" data-click-args='[${JSON.stringify(String(match.id || ''))}]' class="hub-match-cta hub-match-cta-primary shrink-0">${_esc(step.cta)}</button>`
      : '';
    return `
      <div class="mt-3 flex flex-col gap-3 rounded-lg border p-3 sm:flex-row sm:items-center sm:justify-between ${tones[step.tone] || tones.wait}">
        <div class="flex items-start gap-2.5 min-w-0">
          <i data-lucide="${icons[step.tone] || 'clock'}" class="w-4 h-4 mt-0.5 shrink-0 text-[color:var(--ol-saffron)]" aria-hidden="true"></i>
          <div class="min-w-0"><p class="text-sm font-bold text-white">${_esc(step.headline)}</p><p class="mt-0.5 text-xs leading-relaxed text-gray-400">${_esc(step.detail)}</p></div>
        </div>
        ${button}
      </div>`;
  }

  function openMatchRoom(matchId) {
    const match = _findMatchById(matchId);
    if (!match || !match.match_room_url) {
      _emitToast('warning', 'Match room is not available yet.');
      return;
    }
    _openMatchRoom(match.match_room_url);
  }

  function _matchUrgencyText(match, lobbyWindow, lobbyOpen) {
    const state = String(match?.state || '').toLowerCase();
    if (state === 'live') {
      return 'Match is live. Lock in and report right after final whistle.';
    }
    if (lobbyOpen) {
      return `Room is open ${lobbyWindow.minutesBefore} minutes before kickoff.`;
    }
    if (lobbyWindow.opensAt) {
      return `Room unlocks in ${_formatCountdownLabel(lobbyWindow.opensAt)}.`;
    }
    const scheduled = _toValidDate(match?.scheduled_at);
    if (!scheduled) return 'Kickoff time will appear after organizer scheduling.';
    if (scheduled.getTime() < Date.now()) return 'Kickoff window passed. Waiting for organizer update.';
    return `Kickoff in ${_formatCountdownLabel(scheduled)}.`;
  }

  function _renderMatchActionControls(match, { compact = false } = {}) {
    const m = match || {};
    const matchId = JSON.stringify(String(m.id || ''));
    const hasLobby = Boolean(m.match_room_url);
    const stateRaw = String(m.state || '').toLowerCase();
    const terminalState = ['completed', 'forfeit', 'cancelled', 'disputed'].includes(stateRaw);
    const lobbyWindow = _resolveLobbyWindow(m);
    const lobbyOpen = hasLobby && lobbyWindow.isOpen;
    const lobbyClosed = lobbyWindow.isClosed;
    const reschedule = m.reschedule || {};
    const pendingRequest = reschedule.pending_request || null;
    const canPropose = Boolean(reschedule.can_propose);
    const canRespond = Boolean(reschedule.can_respond && pendingRequest && pendingRequest.id);
    const canCounter = Boolean(reschedule.can_counter_offer && pendingRequest && pendingRequest.id);

    const mySide = Number(reschedule.my_side || 0);
    const proposerSide = Number(pendingRequest?.proposer_side || 0);
    const iProposed = Boolean(pendingRequest && mySide && proposerSide && mySide === proposerSide);

    const proposedLabel = _formatRescheduleDatetimeLabel(pendingRequest?.new_time);

    const notices = [];

    // Lobby-closed alert banner
    if (lobbyClosed && !terminalState) {
      const closedReason = m.lobby_info?.lobby_closed_reason;
      const reasonText = closedReason === 'both_no_show'
        ? 'Both participants failed to check in within the allocated time.'
        : 'The lobby window has expired.';
      notices.push(`<div class="flex items-start gap-2.5 p-3 rounded-lg border border-[#f0857b]/25 bg-[#f0857b]/8"><i data-lucide="alert-triangle" class="w-4 h-4 text-[#f0857b] shrink-0 mt-0.5"></i><p class="text-xs text-[#FF8AA0] leading-relaxed">Lobby Closed — ${_esc(reasonText)}</p></div>`);
    }

    if (pendingRequest) {
      let text = `Reschedule proposal pending for ${proposedLabel}.`;
      if (canRespond) {
        text = `Opponent proposed ${proposedLabel}. Respond below.`;
      } else if (iProposed) {
        text = `You proposed ${proposedLabel}. Waiting for opponent response.`;
      }
      notices.push(`<p class="hub-match-note warning">${_esc(text)}</p>`);
    }

    const buttonBase = compact
      ? 'hub-match-cta hub-match-cta-compact'
      : 'hub-match-cta';

    const makeButton = (label, clickHandler, tone = 'neutral', { disabled = false, icon = '' } = {}) => {
      const disabledAttr = disabled ? ' disabled' : '';
      const disabledClass = disabled ? ' hub-match-cta-disabled' : '';
      const iconHtml = icon ? `<i data-lucide="${icon}" class="w-3.5 h-3.5"></i>` : '';
      // Parse clickHandler string into data-click attributes
      let clickAttrs = '';
      if (clickHandler && clickHandler !== 'void(0)') {
        const hMatch = clickHandler.match(/^([\w.]+)\((.*)\)$/s);
        if (hMatch) {
          clickAttrs = `data-click="${hMatch[1]}"`;
          // Use single quotes for the outer attribute so inner double-quoted strings (e.g. "1363") are
          // preserved as valid HTML. Double-quoting inside double-quoted attributes silently truncates.
          if (hMatch[2].trim()) clickAttrs += ` data-click-args='[${hMatch[2].trim()}]'`;
        }
      }
      return `<button ${clickAttrs} class='${buttonBase} hub-match-cta-${tone}${disabledClass}'${disabledAttr}>${iconHtml}${_esc(label)}</button>`;
    };

    const buttons = [];

    if (terminalState) {
      // Completed/forfeit/disputed — always show report button regardless of match_url presence.
      // openMatchReport() opens an in-page preview and falls back to URL construction internally.
      if (stateRaw === 'completed') {
        buttons.push(makeButton('View Match Report', `HubEngine.openMatchReport(${matchId})`, 'neutral', { icon: 'trophy' }));
      } else if (['forfeit','cancelled','disputed'].includes(stateRaw)) {
        buttons.push(makeButton('View Match Details', `HubEngine.openMatchReport(${matchId})`, 'neutral', { icon: 'file-text' }));
      }
    } else if (lobbyClosed && !['live', 'pending_result'].includes(stateRaw)) {
      // Lobby window expired, match not terminal
      buttons.push(makeButton('Request Reschedule', `HubEngine.requestExpiredLobbyReschedule(${matchId})`, 'warning', { icon: 'calendar-x' }));
    } else if (hasLobby && !(m.next_step && m.next_step.viewer_is_player)) {
      if (lobbyOpen) {
        buttons.push(makeButton('Enter Match Room', `HubEngine.openMatchLobby(${matchId})`, 'primary', { icon: 'log-in' }));
      } else {
        // Lobby not open yet — show unlock countdown notice
        const opensAt = lobbyWindow.opensAt;
        const startsIn = lobbyWindow.startsInSeconds;
        let openNotice = '';
        if (typeof startsIn === 'number' && startsIn > 0) {
          const mins = Math.ceil(startsIn / 60);
          openNotice = mins >= 1440
            ? `Room opens in ${Math.floor(mins / 1440)}d ${Math.floor((mins % 1440) / 60)}h`
            : mins >= 60 ? `Room opens in ${Math.floor(mins / 60)}h ${mins % 60}m` : `Room opens in ${mins}m`;
        } else if (opensAt) {
          openNotice = `Opens at ${opensAt.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}`;
        }
        if (openNotice) {
          notices.push(`<div class="flex items-center gap-2 p-2.5 rounded-lg border border-white/10 bg-white/[0.03]"><i data-lucide="lock" class="w-3.5 h-3.5 text-slate-500 shrink-0"></i><p class="text-xs text-slate-400">${_esc(openNotice)}</p></div>`);
        }
      }
    }

    // Reschedule buttons (only if lobby not closed — closed state has its own CTA)
    if (!lobbyClosed) {
      if (canPropose) {
        buttons.push(makeButton('Propose New Time', `HubEngine.openRescheduleProposal(${matchId})`, 'neutral'));
      }

      if (pendingRequest && iProposed) {
        buttons.push(makeButton('Reschedule Pending', 'void(0)', 'neutral', { disabled: true }));
      }

      if (canRespond) {
        buttons.push(makeButton('Accept', `HubEngine.respondReschedule(${matchId}, "accept")`, 'positive'));
        if (canCounter) {
          buttons.push(makeButton('Counter Offer', `HubEngine.respondReschedule(${matchId}, "counter")`, 'info'));
        }
        buttons.push(makeButton('Reject', `HubEngine.respondReschedule(${matchId}, "reject")`, 'danger'));
      }
    }

    if (!notices.length && buttons.length === 0) return '';

    return `
      <div class="${compact ? 'mt-2.5' : 'mt-3'} space-y-2">
        ${notices.join('')}
        ${buttons.length ? `<div class="hub-match-cta-row">${buttons.join('')}</div>` : ''}
      </div>`;
  }

  // Battle Royale: every squad plays every lobby session, so these are placement lobbies, never "A vs B".
  function _renderBrLobbies(data) {
    const el = document.getElementById('hub-match-cards');
    const lobbies = data.br_lobbies || [];
    if (!el) return;
    if (!lobbies.length) {
      el.innerHTML = '';
      el.classList.add('hidden');
      _renderMatchLobbyEmptyState();
      _show('matches-empty');
      return;
    }
    _hide('matches-empty');
    const badge = (lobby) => lobby.completed
      ? ['Completed', 'bg-white/5 text-gray-300 border-white/15']
      : (String(lobby.state).toLowerCase() === 'live' ? ['Live', 'bg-[#7fd3a0]/10 text-[#7fd3a0] border-[#7fd3a0]/30'] : ['Upcoming', 'bg-[#FFB800]/10 text-[#FFB800] border-[#FFB800]/30']);
    el.innerHTML = lobbies.map((lobby) => {
      const [label, cls] = badge(lobby);
      const when = lobby.scheduled_at
        ? _formatDateTime(lobby.scheduled_at, { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
        : 'Time not set yet';
      const mine = lobby.my_result;
      const standings = (lobby.results || []).slice(0, 3).map((r) => `
        <li class="flex items-center justify-between gap-3 py-1.5 ${r.is_mine ? 'text-[color:var(--ol-saffron)] font-bold' : 'text-gray-300'}">
          <span class="flex min-w-0 items-center gap-2"><span class="w-5 text-xs tabular-nums text-gray-500">${r.placement}</span><span class="truncate">${_esc(r.name)}${r.is_mine ? ' (you)' : ''}</span></span>
          <span class="shrink-0 text-xs tabular-nums text-gray-400">${r.kills} kills</span>
        </li>`).join('');
      let status;
      if (lobby.completed && mine) {
        status = `<p class="text-sm text-white"><span class="text-2xl font-black text-[color:var(--ol-saffron)]">#${mine.placement}</span> <span class="ml-1 text-gray-400">${mine.kills} kills</span></p>`;
      } else if (lobby.completed) {
        status = '<p class="text-sm text-gray-400">Your squad has no result in this lobby.</p>';
      } else if (lobby.room_code) {
        status = `<p class="text-sm text-white">Room code <span class="font-black text-[color:var(--ol-saffron)]">${_esc(lobby.room_code)}</span></p>`;
      } else {
        status = '<p class="text-sm text-gray-400">Room details appear here when the organizer opens the lobby. Results are posted after it ends.</p>';
      }
      return `
        <article class="rounded-xl border border-white/10 bg-black/40 p-4 md:px-5">
          <div class="flex items-center justify-between gap-3">
            <div class="min-w-0"><h3 class="text-base font-bold text-white">${_esc(lobby.name)}</h3><p class="mt-0.5 text-xs text-gray-500">${_esc(when)}${lobby.map_name ? ` · ${_esc(lobby.map_name)}` : ''}</p></div>
            <span class="hub-badge ${cls} shrink-0">${label}</span>
          </div>
          <div class="mt-3">${status}</div>
          ${standings ? `<ul class="mt-3 divide-y divide-white/5 border-t border-white/5 pt-2 text-sm">${standings}</ul>` : ''}
        </article>`;
    }).join('');
    el.classList.remove('hidden');
  }

  function _renderMatches(data) {
    _hide('matches-skeleton');
    if (Array.isArray(data?.br_lobbies)) {
      _renderBrLobbies(data);
      _renderMobileLobby(data);
      _hide('match-history-empty');
      return;
    }
    _renderOverviewActionCard(data, _lastPolledState);

    const activeMatches = _sortMatchesByUrgency(data?.active_matches || []);
    const historyMatches = _sortMatchHistory(data?.match_history || []);
    const isStaff = activeMatches.some((m) => m.is_staff_view) || historyMatches.some((m) => m.is_staff_view);

    // Active matches
    const cardsEl = document.getElementById('hub-match-cards');
    if (cardsEl) {
      if (activeMatches.length > 0) {
        _hide('matches-empty');
        let html = '';
        // Group active matches by stage for section headers
        const knockoutActive = activeMatches.filter(m => m.is_knockout || (m.stage || '').toLowerCase().includes('knockout'));
        const groupActive = activeMatches.filter(m => !m.is_knockout && !(m.stage || '').toLowerCase().includes('knockout'));
        const hasMultipleActiveStages = knockoutActive.length > 0 && groupActive.length > 0;

        if (hasMultipleActiveStages && knockoutActive.length > 0) {
          html += `<div class="flex items-center gap-2 mb-3 mt-2"><i data-lucide="trophy" class="w-4 h-4 text-[#FFB800]"></i><span class="text-xs font-black text-[#FFB800]">Knockout Stage</span><div class="flex-1 h-px bg-white/5"></div></div>`;
        }
        const renderCard = (m) => {
          const stateRaw = String(m?.state || '').toLowerCase();
          const isLive = stateRaw === 'live';
          const isReady = stateRaw === 'ready';
          const hasLobby = Boolean(m?.match_room_url);
          const lobbyWindow = _resolveLobbyWindow(m);
          const lobbyOpen = hasLobby && lobbyWindow.isOpen;
          const lobbyClosed = lobbyWindow.isClosed;

          const tone = isLive || lobbyClosed ? 'alert' : (lobbyOpen || isReady ? 'ready' : 'neutral');
          const statusLabel = m.result_state_label || (lobbyClosed && !isLive
            ? 'Lobby closed'
            : (lobbyOpen && !isLive ? 'Lobby open' : (m.state_display || m.state || 'Scheduled')));

          const p1Name = m?.p1_name || (!isStaff ? 'You' : 'TBD');
          const p2Name = m?.p2_name || m?.opponent_name || 'TBD';
          const p1Logo = m?.p1_logo_url || '';
          const p2Logo = m?.p2_logo_url || m?.opponent_logo_url || '';
          const p1AvatarHtml = _renderAvatarInner(p1Name, p1Logo, 'text-xs font-black text-white flex items-center justify-center', 'w-full h-full object-cover');
          const p2AvatarHtml = _renderAvatarInner(p2Name, p2Logo, 'text-xs font-black text-white flex items-center justify-center', 'w-full h-full object-cover');
          const kickoffLabel = _matchKickoffLabel(m);
          const lobbyCode = m.lobby_info?.lobby_code || '';

          // Presence indicator dots
          const p1OnlineDot = m.p1_online
            ? '<span class="absolute -bottom-0.5 -right-0.5 w-2.5 h-2.5 rounded-full border-2 border-[#0b0c0c]" style="background:#7fd3a0"></span>'
            : '<span class="absolute -bottom-0.5 -right-0.5 w-2.5 h-2.5 rounded-full border-2 border-[#0b0c0c]" style="background:#4B5563"></span>';
          const p2OnlineDot = m.p2_online
            ? '<span class="absolute -bottom-0.5 -right-0.5 w-2.5 h-2.5 rounded-full border-2 border-[#0b0c0c]" style="background:#7fd3a0"></span>'
            : '<span class="absolute -bottom-0.5 -right-0.5 w-2.5 h-2.5 rounded-full border-2 border-[#0b0c0c]" style="background:#4B5563"></span>';

          // Determine which side is "you"
          const isParticipantOwn = Boolean(m.is_my_match && !m.is_staff_view);
          const opponentName = String(m?.opponent_name || '').trim().toLowerCase();
          const isP1You = isParticipantOwn && String(m?.p1_name || '').trim().toLowerCase() !== opponentName;
          const p1Border = isP1You ? 'ring-2 ring-[#E2B761]/70' : '';
          const p2Border = (!isP1You && isParticipantOwn) ? 'ring-2 ring-[#E2B761]/70' : '';
          const p1NameCls = isP1You ? 'text-[color:var(--ol-saffron)]' : 'text-white';
          const p2NameCls = (!isP1You && isParticipantOwn) ? 'text-[color:var(--ol-saffron)]' : 'text-gray-300';

          html += `
            <article class="hub-match-record" data-tone="${tone}">
              <div class="relative p-4 md:px-5 md:py-4">
                <!-- Top row: Round info + Status Badge -->
                <div class="flex items-center justify-between mb-3">
                  <span class="text-xs text-gray-500 ">${_esc(m.round_name || 'Round')} · #${_esc(String(m.match_number || ''))}</span>
                  <span class="hub-match-record-label">${_esc(statusLabel)}</span>
                </div>

                <!-- Middle row: Team A → VS/Score → Team B -->
                <div class="flex items-center justify-between gap-3 md:gap-6">
                  <div class="flex flex-col-reverse items-center gap-2 flex-1 min-w-0 text-center md:flex-row md:gap-3 md:justify-start md:text-right">
                    <span class="font-bold text-sm md:text-base ${p1NameCls} [overflow-wrap:anywhere] md:truncate">${_esc(p1Name)}</span>
                    <div class="relative w-12 h-12 rounded-lg bg-[#0b0c0c] overflow-visible shrink-0">
                      <div class="w-full h-full rounded-lg overflow-hidden border border-white/10 ${p1Border}">${p1AvatarHtml}</div>
                      ${p1OnlineDot}
                    </div>
                  </div>
                  <div class="shrink-0 px-1">
                    <span class="hub-match-record-label" aria-hidden="true">v</span>
                  </div>
                  <div class="flex flex-col items-center gap-2 flex-1 min-w-0 text-center md:flex-row md:gap-3 md:text-left">
                    <div class="relative w-12 h-12 rounded-lg bg-[#0b0c0c] overflow-visible shrink-0">
                      <div class="w-full h-full rounded-lg overflow-hidden border border-white/10 ${p2Border}">${p2AvatarHtml}</div>
                      ${p2OnlineDot}
                    </div>
                    <span class="font-bold text-sm md:text-base ${p2NameCls} [overflow-wrap:anywhere] md:truncate">${p2Name ? _esc(p2Name) : 'TBD'}</span>
                  </div>
                </div>

                <!-- Bottom row: Metadata + Action controls (P5.4 — BO/map/server chips) -->
                <div class="flex flex-wrap items-center gap-x-3 gap-y-1.5 mt-3 pt-3 border-t border-white/5 text-xs">
                  <div class="flex items-center gap-1.5 text-gray-400">
                    <i data-lucide="calendar-clock" class="w-3 h-3 text-[color:var(--ol-saffron)]"></i>
                    <span class="">${_esc(kickoffLabel)}</span>
                  </div>
                  ${m.best_of && m.best_of > 1 ? `<span class="px-1.5 py-0.5 rounded text-xs font-black bg-white/5 border border-white/10 text-gray-500">BO${m.best_of}</span>` : ''}
                  ${m.lobby_info?.map ? `<div class="flex items-center gap-1 text-gray-500"><i data-lucide="map-pin" class="w-3 h-3"></i><span class="text-xs">${_esc(m.lobby_info.map)}</span></div>` : ''}
                  ${m.lobby_info?.server ? `<span class="px-1.5 py-0.5 rounded text-xs font-bold bg-white/4 border border-white/8 text-gray-600">${_esc(m.lobby_info.server)}</span>` : ''}
                  ${lobbyCode ? `<div class="flex items-center gap-1.5 text-[color:var(--ol-saffron)]"><i data-lucide="key-round" class="w-3 h-3"></i><span class="">Room ${_esc(lobbyCode)}</span></div>` : ''}
                  ${m.result_state_label === 'Staff Review' ? '<span class="px-2 py-0.5 rounded text-xs font-black bg-orange-500/12 border border-orange-500/30 text-orange-400">Staff Review</span>' : ''}
                  ${m.result_state_label === 'Awaiting Result' ? '<span class="px-2 py-0.5 rounded text-xs font-black bg-orange-500/8 border border-orange-500/20 text-orange-500/80">Awaiting Result</span>' : ''}
                </div>

                ${_renderNextStep(m)}
                ${_renderMatchActionControls(m)}
              </div>
            </article>`;
        };

        // Render knockout active matches first, then group stage
        knockoutActive.forEach(m => { renderCard(m); });
        if (hasMultipleActiveStages && groupActive.length > 0) {
          html += `<div class="flex items-center gap-2 mb-3 mt-5"><i data-lucide="users" class="w-4 h-4 text-[color:var(--ol-saffron)]"></i><span class="text-xs font-black text-[color:var(--ol-saffron)]">Group Stage</span><div class="flex-1 h-px bg-white/5"></div></div>`;
        }
        groupActive.forEach(m => { renderCard(m); });

        cardsEl.innerHTML = html;
        cardsEl.classList.remove('hidden');
        if (typeof lucide !== 'undefined') lucide.createIcons({ nodes: [cardsEl] });
      } else {
        cardsEl.innerHTML = '';
        cardsEl.classList.add('hidden');
        _renderMatchLobbyEmptyState();
        _show('matches-empty');
      }
    }

    _renderMobileMatchesSchedule(data);
    _renderMobileLobby(data);

    // Match history
    const historyEl = document.getElementById('hub-match-history');
    if (historyEl) {
      if (historyMatches.length > 0) {
        // Store match data for map viewer access
        window._hubMatchHistory = historyMatches;

        // Group history by stage for section headers
        const knockoutHistory = historyMatches.filter(m => m.is_knockout || (m.stage || '').toLowerCase().includes('knockout'));
        const groupHistory = historyMatches.filter(m => !m.is_knockout && !(m.stage || '').toLowerCase().includes('knockout'));
        const hasMultipleStages = knockoutHistory.length > 0 && groupHistory.length > 0;

        let html = '';
        let globalIdx = 0;

        function renderHistoryCard(m, mi) {
          const isWin = m.is_winner === true;
          const isLoss = m.is_winner === false;
          const borderColor = isWin ? '#7fd3a0' : isLoss ? '#f0857b' : '#4B5563';
          const resultBadge = isStaff
            ? (m.winner_name ? _esc(m.winner_name) : '—')
            : (isWin ? 'W' : isLoss ? 'L' : 'D');
          const resultBgClass = isWin ? 'text-[#7fd3a0] bg-[#7fd3a0]/10' : isLoss ? 'text-[#f0857b] bg-[#f0857b]/10' : 'text-gray-400 bg-white/5';
          const p1Score = m.p1_score ?? 0;
          const p2Score = m.p2_score ?? 0;
          const p1ScoreClass = isWin ? 'text-[#7fd3a0] glow-text-success' : 'text-gray-500';
          const p2ScoreClass = isLoss ? 'text-white' : 'text-gray-500';

          const p1Name = isStaff ? _esc(m.p1_name || 'TBD') : _esc(m.p1_name || 'You');
          const p2Name = isStaff ? _esc(m.p2_name || 'TBD') : _esc(m.opponent_name || 'TBD');
          const p1Logo = m.p1_logo_url || '';
          const p2Logo = isStaff ? (m.p2_logo_url || '') : (m.opponent_logo_url || m.p2_logo_url || '');
          const p1AvatarHtml = _renderAvatarInner(p1Name, p1Logo, 'text-xs font-black text-white flex items-center justify-center', 'w-full h-full object-cover');
          const p2AvatarHtml = _renderAvatarInner(p2Name, p2Logo, 'text-xs font-black text-white flex items-center justify-center', 'w-full h-full object-cover');

          const hasDetail = Array.isArray(m.game_scores) && m.game_scores.length > 0;
          const stateRaw = String(m.state || '').toLowerCase();
          const isCompletedHistory = ['completed','forfeit','disputed'].includes(stateRaw);
          // Clickable: prefer map viewer when game_scores exist, else open in-page report for completed.
          const cursorCls = (hasDetail || isCompletedHistory) ? 'cursor-pointer' : '';
          const clickAttr = hasDetail
            ? `data-click="HubEngine.openMapViewer" data-click-args="[window._hubMatchHistory[${mi}]]"`
            : isCompletedHistory
              ? `data-click="HubEngine.openMatchReport" data-click-args='["${m.id || ''}"]'`
              : '';

          html += `
            <div class="premium-card p-4 flex flex-col md:flex-row items-center justify-between gap-4 border-l-4 bg-black/40 hover:bg-black/60 transition ${cursorCls}" style="border-left-color:${borderColor}" ${clickAttr}>
              <div class="flex items-center gap-4 w-full md:w-1/3">
                <span class="text-xs text-gray-500 w-16">${_esc(m.round_name || 'Round')}</span>
                <div class="flex items-center gap-2">
                  <div class="w-8 h-8 rounded bg-[#050508] overflow-hidden">${p1AvatarHtml}</div>
                  <span class="font-display font-bold text-white">${p1Name}</span>
                </div>
              </div>

              <div class="flex items-center justify-center gap-4 w-full md:w-1/3">
                <span class="font-bold text-xl ${p1ScoreClass}">${p1Score}</span>
                <span class="text-xs text-gray-600 bg-black/50 px-2 py-0.5 rounded">FT</span>
                <span class="font-bold text-xl ${p2ScoreClass}">${p2Score}</span>
              </div>

              <div class="flex items-center justify-end gap-4 w-full md:w-1/3">
                <div class="flex items-center gap-2">
                  <span class="font-display font-medium text-gray-400 text-right">${p2Name}</span>
                  <div class="w-8 h-8 rounded bg-[#050508] overflow-hidden opacity-50">${p2AvatarHtml}</div>
                </div>
                <span class="w-8 text-center text-xs font-black ${resultBgClass} py-1 rounded">${resultBadge}</span>
              </div>
            </div>`;
        }

        // Render with stage section headers
        if (hasMultipleStages && knockoutHistory.length) {
          html += `<div class="flex items-center gap-3 mb-3 mt-2"><span class="text-xs font-black text-[color:var(--ol-saffron)] ">Knockout Stage</span><div class="h-px flex-1 bg-white/10"></div></div>`;
          knockoutHistory.forEach((m) => { renderHistoryCard(m, globalIdx); globalIdx++; });
        }
        if (hasMultipleStages && groupHistory.length) {
          html += `<div class="flex items-center gap-3 mb-3 mt-6"><span class="text-xs font-black text-gray-500 ">Group Stage</span><div class="h-px flex-1 bg-white/10"></div></div>`;
          groupHistory.forEach((m) => { renderHistoryCard(m, globalIdx); globalIdx++; });
        }
        if (!hasMultipleStages) {
          historyMatches.forEach((m) => { renderHistoryCard(m, globalIdx); globalIdx++; });
        }

        historyEl.innerHTML = html;
        if (typeof lucide !== 'undefined') lucide.createIcons({ nodes: [historyEl] });
      } else {
        _show('match-history-empty');
      }
    }

    // Icons for empty states and other containers handled by scoped calls above
  }

  function _renderMobileMatchesSchedule(data) {
    const wrap = document.getElementById('hub-mobile-matches-schedule');
    if (!wrap) return;

    const allMatches = [
      ...(data?.active_matches || []),
      ...(data?.match_history || []),
    ];

    if (!allMatches.length) {
      wrap.innerHTML = '<div class="hub-glass rounded-xl p-4 text-center text-xs text-gray-500">No scheduled matches yet.</div>';
      return;
    }

    const sorted = _sortMatchesByUrgency(allMatches);

    const html = sorted.slice(0, 10).map((m) => {
      const scheduled = _toValidDate(m?.scheduled_at);
      const timeLabel = scheduled
        ? _formatDateTime(scheduled, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
        : 'Unscheduled';
      const state = String(m?.state || '').toLowerCase();
      const stateColor = state === 'live'
        ? 'text-[#FF6B88]'
        : state === 'completed' || state === 'forfeit'
          ? 'text-gray-400'
          : state === 'ready'
            ? 'text-[#88FFB7]'
            : 'text-[color:var(--ol-saffron)]';

      const p1Name = m?.p1_name || (!m?.is_staff_view ? 'You' : 'TBD');
      const p2Name = m?.p2_name || m?.opponent_name || 'TBD';
      const p1Avatar = _renderAvatarInner(p1Name, m?.p1_logo_url || '', 'hub-mobile-schedule-initial', 'hub-mobile-schedule-image');
      const p2Avatar = _renderAvatarInner(p2Name, m?.p2_logo_url || m?.opponent_logo_url || '', 'hub-mobile-schedule-initial', 'hub-mobile-schedule-image');

      const relative = scheduled ? _formatCountdownLabel(scheduled) : 'TBD';

      return `
        <div class="hub-mobile-schedule-card">
          <div class="hub-mobile-schedule-top">
            <p class="text-xs text-gray-400 ">${_esc(m.round_name || 'Round')} · Match ${m.match_number || ''}</p>
            <span class="text-xs font-bold ${stateColor}">${_esc(m.state_display || m.state || 'scheduled')}</span>
          </div>

          <div class="hub-mobile-schedule-versus">
            <div class="hub-mobile-schedule-side">
              <div class="hub-mobile-schedule-avatar">${p1Avatar}</div>
              <p class="hub-mobile-schedule-name" title="${_esc(p1Name)}">${_esc(p1Name)}</p>
            </div>
            <p class="hub-mobile-schedule-vs">VS</p>
            <div class="hub-mobile-schedule-side hub-mobile-schedule-side-right">
              <p class="hub-mobile-schedule-name" title="${_esc(p2Name)}">${_esc(p2Name)}</p>
              <div class="hub-mobile-schedule-avatar">${p2Avatar}</div>
            </div>
          </div>

          <div class="hub-mobile-schedule-meta">
            <span>${_esc(timeLabel)}</span>
            <span class="hub-mobile-schedule-dot"></span>
            <span>${_esc(relative)}</span>
          </div>
        </div>`;
    }).join('');

    wrap.innerHTML = html;
  }

  // ──────────────────────────────────────────────────────────
  // Mobile lobby countdown live ticker
  // ──────────────────────────────────────────────────────────
  let _mobileLobbyCountdownId = null;

  function _startMobileLobbyCountdown(targetDate, closesAt, countdownEl, joinBtn, statusEl, panelEl) {
    _stopMobileLobbyCountdown();
    if (!countdownEl || !targetDate) return;

    function tick() {
      const now = Date.now();

      // Check if lobby closed
      if (closesAt && now > closesAt.getTime()) {
        countdownEl.textContent = 'CLOSED';
        countdownEl.style.color = '#ef4444';
        if (statusEl) {
          statusEl.className = 'hub-badge hub-badge-neutral';
          statusEl.textContent = 'Lobby Closed';
        }
        if (joinBtn) {
          joinBtn.textContent = 'Lobby Closed';
          joinBtn.disabled = true;
          joinBtn.classList.remove('hub-mobile-lobby-primary-live');
        }
        if (panelEl) {
          panelEl.classList.remove('hub-mobile-lobby-live', 'hub-mobile-lobby-ready');
          panelEl.classList.add('hub-mobile-lobby-waiting');
        }
        _stopMobileLobbyCountdown();
        return;
      }

      const diff = targetDate.getTime() - now;
      if (diff <= 0) {
        countdownEl.textContent = 'NOW';
        countdownEl.style.color = '';
        // Show remaining lobby time if closesAt is available
        if (closesAt) {
          const lobbyRemaining = closesAt.getTime() - now;
          if (lobbyRemaining > 0) {
            const mins = Math.floor(lobbyRemaining / 60000);
            const secs = Math.floor((lobbyRemaining % 60000) / 1000);
            countdownEl.textContent = `Lobby: ${mins}:${String(secs).padStart(2, '0')}`;
          }
        }
        return;
      }

      const totalSec = Math.floor(diff / 1000);
      const h = Math.floor(totalSec / 3600);
      const m = Math.floor((totalSec % 3600) / 60);
      const s = totalSec % 60;
      countdownEl.style.color = '';

      if (h > 0) {
        countdownEl.textContent = `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
      } else {
        countdownEl.textContent = `${m}:${String(s).padStart(2, '0')}`;
      }
    }

    tick();
    _mobileLobbyCountdownId = setInterval(tick, 1000);
  }

  function _stopMobileLobbyCountdown() {
    if (_mobileLobbyCountdownId) {
      clearInterval(_mobileLobbyCountdownId);
      _mobileLobbyCountdownId = null;
    }
  }

  // ──────────────────────────────────────────────────────────
  // Overview action card live countdown ticker
  // ──────────────────────────────────────────────────────────
  let _overviewCountdownId = null;
  let _overviewCountdownTarget = null;

  function _startOverviewCountdown(targetDate) {
    const el = document.getElementById('hub-overview-action-time');
    if (!el) return;

    // Avoid restarting if same target
    if (_overviewCountdownTarget && targetDate &&
        _overviewCountdownTarget.getTime() === targetDate.getTime() && _overviewCountdownId) {
      return;
    }
    _stopOverviewCountdown();
    if (!targetDate || Number.isNaN(targetDate.getTime())) return;

    _overviewCountdownTarget = targetDate;

    function tick() {
      const diff = targetDate.getTime() - Date.now();
      if (diff <= 0) {
        // Guard: if lobby is already closed, show EXPIRED instead of NOW
        const ccState = _lastPolledState?.command_center?.lobby_state || '';
        if (ccState === 'lobby_closed' || ccState === 'forfeit_review') {
          el.textContent = 'EXPIRED';
          el.classList.add('text-red-400');
        } else {
          el.textContent = 'NOW';
          el.classList.remove('text-red-400');
        }
        _stopOverviewCountdown();
        _pollState();
        return;
      }
      const totalSec = Math.floor(diff / 1000);
      const h = Math.floor(totalSec / 3600);
      const m = Math.floor((totalSec % 3600) / 60);
      const s = totalSec % 60;
      if (h > 0) {
        el.textContent = `${h}h ${String(m).padStart(2, '0')}m ${String(s).padStart(2, '0')}s`;
      } else if (m > 0) {
        el.textContent = `${m}m ${String(s).padStart(2, '0')}s`;
      } else {
        el.textContent = `${s}s`;
      }
    }

    tick();
    _overviewCountdownId = setInterval(tick, 1000);
  }

  function _stopOverviewCountdown() {
    if (_overviewCountdownId) {
      clearInterval(_overviewCountdownId);
      _overviewCountdownId = null;
    }
    _overviewCountdownTarget = null;
  }

  function _renderMobileLobby(data) {
    const panel = document.getElementById('hub-mobile-lobby-panel');
    if (!panel) return;

    const statusEl = document.getElementById('hub-mobile-lobby-status');
    const roundEl = document.getElementById('hub-mobile-lobby-round');
    const titleEl = document.getElementById('hub-mobile-lobby-title');
    const subtitleEl = document.getElementById('hub-mobile-lobby-subtitle');
    const countdownEl = document.getElementById('hub-mobile-lobby-countdown');
    const roomEl = document.getElementById('hub-mobile-lobby-room');
    const joinBtn = document.getElementById('hub-mobile-lobby-join');
    const sideAAvatarEl = document.getElementById('hub-mobile-lobby-side-a-avatar');
    const sideANameEl = document.getElementById('hub-mobile-lobby-side-a-name');
    const sideBAvatarEl = document.getElementById('hub-mobile-lobby-side-b-avatar');
    const sideBNameEl = document.getElementById('hub-mobile-lobby-side-b-name');
    const noteWrap = document.getElementById('hub-mobile-lobby-admin-note');
    const noteText = document.getElementById('hub-mobile-lobby-admin-note-text');

    const allMatches = data?.active_matches || [];
    const live = allMatches.find((m) => String(m.state || '').toLowerCase() === 'live');
    const ready = allMatches.find((m) => String(m.state || '').toLowerCase() === 'ready');
    const warmup = allMatches.find((m) => {
      const lobbyWindow = _resolveLobbyWindow(m);
      return lobbyWindow.isOpen && Boolean(m?.match_room_url);
    });
    const needsYou = allMatches.find((m) => m.next_step && m.next_step.viewer_is_player && ['action', 'alert'].includes(m.next_step.tone));
    const target = needsYou || live || ready || warmup || allMatches[0] || null;

    panel.classList.remove('hub-mobile-lobby-live', 'hub-mobile-lobby-ready', 'hub-mobile-lobby-waiting');
    if (titleEl) titleEl.classList.remove('sr-only');

    // Battle Royale: every squad plays every lobby session, so there is no opponent to show.
    const teamGrid = panel.querySelector('.hub-mobile-lobby-team-grid');
    const brLobbies = Array.isArray(data?.br_lobbies) ? data.br_lobbies : [];
    if (teamGrid) teamGrid.classList.toggle('hidden', brLobbies.length > 0);
    if (brLobbies.length) {
      panel.dataset.empty = 'false';
      const next = brLobbies.find((l) => !l.completed) || brLobbies[brLobbies.length - 1];
      const isLiveLobby = String(next.state || '').toLowerCase() === 'live';
      panel.classList.add(isLiveLobby ? 'hub-mobile-lobby-live' : 'hub-mobile-lobby-waiting');
      if (statusEl) {
        statusEl.className = `hub-badge ${isLiveLobby ? 'hub-badge-danger' : 'hub-badge-info'}`;
        statusEl.textContent = next.completed ? 'Completed' : (isLiveLobby ? 'Live' : 'Upcoming');
      }
      if (roundEl) roundEl.textContent = 'Battle Royale';
      if (titleEl) titleEl.textContent = next.completed ? 'All lobbies are finished' : (next.name || 'Next lobby');
      if (subtitleEl) {
        subtitleEl.textContent = next.completed && next.my_result
          ? `Your squad finished #${next.my_result.placement} with ${next.my_result.kills} kills.`
          : 'Every squad plays every lobby. The room code appears here when the organizer opens it.';
      }
      const when = next.scheduled_at ? new Date(next.scheduled_at) : null;
      if (countdownEl) {
        if (next.completed) { countdownEl.textContent = 'Played'; _stopMobileLobbyCountdown(); }
        else if (when) _startMobileLobbyCountdown(when, null, countdownEl, null, null, panel);
        else { countdownEl.textContent = 'Not set'; _stopMobileLobbyCountdown(); }
      }
      if (roomEl) roomEl.textContent = next.room_code || 'Not assigned';
      if (joinBtn) {
        joinBtn.textContent = 'See my lobbies';
        joinBtn.classList.remove('hub-mobile-lobby-primary-live');
        joinBtn.onclick = () => switchTab('matches');
      }
      if (noteWrap) noteWrap.classList.add('hidden');
      return;
    }

    panel.dataset.empty = target ? 'false' : 'true';
    if (!target) {
      panel.classList.add('hub-mobile-lobby-waiting');
      if (statusEl) {
        statusEl.className = 'hub-badge hub-badge-neutral';
        statusEl.textContent = 'Waiting';
      }
      if (roundEl) roundEl.textContent = 'No match yet';
      if (titleEl) titleEl.textContent = 'Waiting for a match';
      if (subtitleEl) subtitleEl.textContent = 'Your matchup appears here once it’s confirmed.';
      if (countdownEl) countdownEl.textContent = '';
      if (roomEl) roomEl.textContent = '';
      if (joinBtn) {
        joinBtn.textContent = 'See my matches';
        joinBtn.classList.remove('hub-mobile-lobby-primary-live');
        joinBtn.onclick = () => switchTab('matches');
      }
      if (noteWrap) noteWrap.classList.add('hidden');
      return;
    }

    const stateRaw = String(target.state || '').toLowerCase();
    const isLive = stateRaw === 'live';
    const isReady = stateRaw === 'ready';
    const lobbyWindow = _resolveLobbyWindow(target);
    const isWarmup = !isLive && !isReady && lobbyWindow.isOpen && Boolean(target.match_room_url);

    if (isLive) {
      panel.classList.add('hub-mobile-lobby-live');
    } else if (isReady || isWarmup) {
      panel.classList.add('hub-mobile-lobby-ready');
    } else {
      panel.classList.add('hub-mobile-lobby-waiting');
    }

    if (statusEl) {
      statusEl.className = `hub-badge ${isLive ? 'hub-badge-danger' : (isReady || isWarmup) ? 'hub-badge-live' : 'hub-badge-info'}`;
      const stepBadge = {
        opponent_pending: 'Opponent TBD', awaiting_schedule: 'No time yet', scheduled: 'Scheduled', check_in: 'Check-in open',
        enter_room: 'Room open', in_progress: 'Live', report_result: 'Report result', awaiting_opponent_report: 'Score sent',
        disputed: 'Under review',
      }[target.next_step && target.next_step.code];
      statusEl.textContent = lobbyWindow.isClosed && !isLive && !isReady && (!stepBadge || stepBadge === 'Scheduled')
        ? 'Lobby closed'
        : stepBadge || (isLive ? 'Live' : (isWarmup ? 'Room open' : (target.state_display || 'Ready')));
    }
    if (roundEl) roundEl.textContent = `${target.round_name || 'Round'} · Match ${target.match_number || ''}`;
    if (titleEl) {
      const p1 = target.p1_name || 'Player to be assigned';
      const p2 = target.p2_name || target.opponent_name || 'Opponent to be assigned';
      titleEl.textContent = `${p1} vs ${p2}`;
      titleEl.classList.toggle('sr-only', Boolean(target.p1_name && (target.p2_name || target.opponent_name)));

      if (sideAAvatarEl) {
        const p1Online = Boolean(target.p1_online);
        const dotColor = p1Online ? '#7fd3a0' : '#4B5563';
        sideAAvatarEl.innerHTML = _renderAvatarInner(p1, target.p1_logo_url || '', 'hub-mobile-lobby-team-initial', 'hub-mobile-lobby-team-image')
          + `<span class="absolute -bottom-0.5 -right-0.5 w-3 h-3 rounded-full border-2 border-[#17181a]" style="background:${dotColor}"></span>`;
        sideAAvatarEl.style.position = 'relative';
        sideAAvatarEl.style.overflow = 'visible';
      }
      if (sideBAvatarEl) {
        const p2Online = Boolean(target.p2_online);
        const dotColor = p2Online ? '#7fd3a0' : '#4B5563';
        sideBAvatarEl.innerHTML = _renderAvatarInner(p2, target.p2_logo_url || target.opponent_logo_url || '', 'hub-mobile-lobby-team-initial', 'hub-mobile-lobby-team-image')
          + `<span class="absolute -bottom-0.5 -right-0.5 w-3 h-3 rounded-full border-2 border-[#17181a]" style="background:${dotColor}"></span>`;
        sideBAvatarEl.style.position = 'relative';
        sideBAvatarEl.style.overflow = 'visible';
      }
      if (sideANameEl) sideANameEl.textContent = p1;
      if (sideBNameEl) sideBNameEl.textContent = p2;
    }
    const step = _nextStepCopy(target);
    if (subtitleEl && step) {
      subtitleEl.textContent = `${step.headline}. ${step.detail}`;
    } else if (subtitleEl) {
      subtitleEl.textContent = isLive
        ? 'Room is live. Finish strong and submit the result right away.'
        : (isWarmup
          ? `Room opened ${lobbyWindow.minutesBefore} minutes before kickoff. Lock settings and get ready.`
          : (target.scheduled_at
            ? `Kickoff at ${_formatDateTime(target.scheduled_at, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })}. Stay warmed up.`
            : 'Room setup is in progress. Keep your squad ready.'));
    }

    const scheduled = target.scheduled_at ? new Date(target.scheduled_at) : null;
    if (countdownEl) {
      if (isLive) {
        countdownEl.textContent = 'LIVE';
        _stopMobileLobbyCountdown();
      } else if (step && ['report_result', 'awaiting_opponent_report', 'disputed'].includes(step.code)) {
        countdownEl.textContent = 'Played';
        countdownEl.style.color = '';
        _stopMobileLobbyCountdown();
      } else if (lobbyWindow.isClosed) {
        countdownEl.textContent = 'CLOSED';
        countdownEl.style.color = '#ef4444';
        _stopMobileLobbyCountdown();
      } else if (scheduled && !Number.isNaN(scheduled.getTime())) {
        _startMobileLobbyCountdown(scheduled, lobbyWindow.closesAt || null, countdownEl, joinBtn, statusEl, panel);
      } else {
        countdownEl.textContent = 'Not set';
        _stopMobileLobbyCountdown();
      }
    }

    const roomCode = target.lobby_info?.lobby_code || target.lobby_code || 'Not assigned';
    if (roomEl) roomEl.textContent = roomCode;
    const matchRoomUrl = target.match_room_url || '';

    if (joinBtn) {
      if (step && step.cta && matchRoomUrl) {
        joinBtn.textContent = step.cta;
        joinBtn.disabled = false;
        joinBtn.classList.toggle('hub-mobile-lobby-primary-live', step.tone === 'action' || step.tone === 'live');
        joinBtn.onclick = () => { _openMatchRoom(matchRoomUrl); };
      } else if (step && matchRoomUrl) {
        joinBtn.textContent = 'Open match room';
        joinBtn.disabled = false;
        joinBtn.classList.remove('hub-mobile-lobby-primary-live');
        joinBtn.onclick = () => { _openMatchRoom(matchRoomUrl); };
      } else if (lobbyWindow.isClosed && !isLive && !step) {
        joinBtn.textContent = 'Lobby Closed';
        joinBtn.disabled = true;
        joinBtn.classList.remove('hub-mobile-lobby-primary-live');
        joinBtn.onclick = null;
      } else if ((isLive || isReady || isWarmup) && matchRoomUrl) {
        joinBtn.textContent = 'Enter Match Room';
        joinBtn.disabled = false;
        joinBtn.classList.add('hub-mobile-lobby-primary-live');
        joinBtn.onclick = () => {
          _openMatchRoom(matchRoomUrl);
        };
      } else {
        joinBtn.textContent = 'See my matches';
        joinBtn.disabled = false;
        joinBtn.classList.remove('hub-mobile-lobby-primary-live');
        joinBtn.onclick = () => {
          switchTab('matches');
        };
      }
    }

    const note = target.admin_note || target.note || '';
    if (noteWrap && noteText) {
      if (note) {
        noteText.textContent = note;
        noteWrap.classList.remove('hidden');
      } else {
        noteWrap.classList.add('hidden');
      }
    }

    if (_isMobileViewport() && (isLive || isReady || isWarmup) && !_mobileLobbyAnnounced && _currentTab !== 'lobby') {
      _mobileLobbyAnnounced = true;
      _showWsToast(isLive ? 'Your match is live. Open Matches to join.' : 'Your match room is open. Find it in Matches.', 'info');
    }
  }

  function _renderMatchLobbyEmptyState() {
    const emptyEl = document.getElementById('matches-empty');
    if (!emptyEl) return;

    const status = _shell?.dataset.tournamentStatus || '';
    const placement = _shell?.dataset.tournamentFormat === 'battle_royale';
    const noun = placement ? 'lobbies' : 'matches';
    const structure = placement ? 'lobby assignments' : 'bracket';
    let title = placement ? 'No lobbies yet' : 'No matches yet';
    let message = `When the tournament goes live and ${noun} are scheduled, they appear here with check-in and result reporting.`;

    if (status === 'registration' || status === 'registration_open' || status === 'registration_closed') {
      title = `Your ${noun} appear after the draw`;
      message = `The organizer publishes the ${structure} once registration and check-in close. This page updates by itself.`;
    } else if (status === 'check_in') {
      title = 'Check-in is open';
      message = `Your ${noun} appear as soon as the organizer publishes the ${structure} and schedule.`;
    } else if (status === 'live' || status === 'in_progress') {
      title = placement ? 'No lobby to play right now' : 'Nothing to play right now';
      message = `Your next ${placement ? 'lobby' : 'match'} appears here once it is drawn or scheduled. Finished ${noun} are listed below.`;
    }

    emptyEl.innerHTML = `
      <div class="w-16 h-16 rounded-2xl bg-white/5 flex items-center justify-center mb-4">
        <i data-lucide="crosshair" class="w-8 h-8 text-gray-600"></i>
      </div>
      <h3 class="text-lg font-semibold text-white mb-2">${_esc(title)}</h3>
      <p class="text-sm text-gray-500 max-w-xl">${_esc(message)}</p>
      <div class="mt-4 flex flex-wrap items-center justify-center gap-2">
        <button class="px-3 py-2 rounded-lg bg-white/5 hover:bg-white/10 border border-white/10 text-xs font-bold text-gray-300 hover:text-white transition-colors" data-click="HubEngine.switchTab" data-click-args='["schedule"]'>
          View schedule
        </button>
        <button class="px-3 py-2 rounded-lg bg-white/5 hover:bg-white/10 border border-white/10 text-xs font-bold text-gray-300 hover:text-white transition-colors" data-click="HubEngine.switchTab" data-click-args='["${placement ? 'announcements' : 'bracket'}"]'>
          ${placement ? 'Read announcements' : 'Check bracket status'}
        </button>
      </div>
    `;

    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  // ──────────────────────────────────────────────────────────
  // S27: Schedule Tab — Match-Level Schedule
  // (_scheduleMatchesCache, _scheduleMatchesFetchedAt, _SCHEDULE_CACHE_TTL_MS
  //  declared at top of module — see variable block above.)
  // ──────────────────────────────────────────────────────────

  async function _fetchScheduleMatches() {
    const url = _shell?.dataset.apiMatches;
    if (!url) return;

    const skeleton = document.getElementById('schedule-match-skeleton');
    const empty    = document.getElementById('schedule-match-empty');
    const list     = document.getElementById('schedule-match-list');
    if (!skeleton && !empty && !list) return; // no schedule match section

    // Serve from cache without showing skeleton if data is fresh — instant re-render.
    const isFresh = _scheduleMatchesCache && (Date.now() - _scheduleMatchesFetchedAt) < _SCHEDULE_CACHE_TTL_MS;
    if (isFresh) {
      _renderScheduleMatches(_scheduleMatchesCache);
      return;
    }

    if (skeleton) skeleton.classList.remove('hidden');
    if (empty) empty.classList.add('hidden');
    if (list) list.classList.add('hidden');

    try {
      // If the matches tab already fetched fresh data, reuse it for schedule
      // to avoid a duplicate round-trip to the same endpoint.
      let data = null;
      const matchesFresh = _matchesCache && (Date.now() - _matchesCacheFetchedAt) < _SCHEDULE_CACHE_TTL_MS;
      if (matchesFresh && _shell?.dataset.isStaffView === 'true') {
        data = _matchesCache;
      } else {
        const requestUrl = new URL(url, window.location.origin);
        if (_shell?.dataset.isStaffView !== 'true') {
          requestUrl.searchParams.set('scope', 'all');
        }
        const resp = await fetch(requestUrl.toString(), { credentials: 'same-origin' });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        data = await resp.json();
      }
      _scheduleMatchesCache = data;
      _scheduleMatchesFetchedAt = Date.now();
      _renderScheduleMatches(data);
    } catch (err) {
      console.warn('[Hub] Schedule matches fetch failed:', err.message);
      if (skeleton) skeleton.classList.add('hidden');
      if (empty) { empty.classList.remove('hidden'); }
    }
  }

  // ── Schedule date tape & FotMob group filter state ──
  let _scheduleSelectedDay = null; // null = show all
  let _scheduleSelectedGroup = null; // null = all groups

  function scheduleSelectGroup(groupName) {
    _scheduleSelectedGroup = groupName || null;
    if (_scheduleMatchesCache) _renderScheduleMatches(_scheduleMatchesCache);
  }

  function _renderOverviewMyFixtures(data) {
    const box = document.getElementById('hub-overview-my-fixtures');
    if (!box) return;
    const all = [
      ...(data?.active_matches || []),
      ...(data?.match_history || []),
    ].filter(m => m.state !== 'cancelled');
    const mine = all.filter(m => Boolean(m.is_my_match));
    const list = (mine.length ? mine : all).slice(0, 3);
    if (!list.length) { box.hidden = true; return; }
    const heading = mine.length ? 'Your Upcoming Fixtures' : 'Upcoming Tournament Fixtures';
    const rowsHtml = list.map(m => {
      const isComplete = ['completed', 'forfeit'].includes(m.state);
      const isLive = m.state === 'live';
      const p1Name = m.p1_name || 'TBD';
      const p2Name = m.p2_name || 'TBD';
      let mid = '';
      if (isLive) mid = `<div class="fm-center is-live"><span class="fm-live-badge">LIVE</span><strong class="fm-score">${_esc(String(m.p1_score ?? 0))} - ${_esc(String(m.p2_score ?? 0))}</strong></div>`;
      else if (isComplete) mid = `<div class="fm-center is-done"><strong class="fm-score">${_esc(String(m.p1_score ?? 0))} - ${_esc(String(m.p2_score ?? 0))}</strong><small>FT</small></div>`;
      else if (m.scheduled_at) {
        const dayShort = _formatDate(m.scheduled_at, { day: 'numeric', month: 'short' });
        const clockStr = _formatTime(m.scheduled_at, { hour: 'numeric', minute: '2-digit' });
        mid = `<div class="fm-center is-time"><strong>${_esc(clockStr)}</strong><small>${_esc(dayShort)}</small></div>`;
      } else {
        mid = `<div class="fm-center is-tbd"><strong>TBD</strong></div>`;
      }
      const showScore = isLive || isComplete;
      return `<div class="fm-match-row${m.is_my_match ? ' is-mine' : ''}">
        <div class="fm-match-grid${showScore ? ' has-score' : ''}">
          <div class="fm-side fm-side--left"><span class="fm-pname">${_esc(p1Name)}</span><span class="fm-av" aria-hidden="true">${_renderAvatarInner(p1Name, m.p1_logo_url, 'hub-decision-initial', 'hub-decision-image')}</span>${showScore ? `<b class="fm-mscore">${_esc(String(m.p1_score ?? 0))}</b>` : ''}</div>
          ${mid}
          <div class="fm-side fm-side--right"><span class="fm-av" aria-hidden="true">${_renderAvatarInner(p2Name, m.p2_logo_url, 'hub-decision-initial', 'hub-decision-image')}</span><span class="fm-pname">${_esc(p2Name)}</span>${showScore ? `<b class="fm-mscore">${_esc(String(m.p2_score ?? 0))}</b>` : ''}</div>
        </div>
      </div>`;
    }).join('');
    box.hidden = false;
    box.innerHTML = `<div class="fm-day-card" style="margin-bottom:0">
      <header class="fm-day-head">
        <h3>${_esc(heading)}</h3>
        <button type="button" class="fm-ov-link" data-click="HubEngine.switchTab" data-click-args='["schedule"]'>Full schedule →</button>
      </header>
      <div class="fm-day-body">${rowsHtml}</div>
    </div>`;
  }

  function _renderScheduleMatches(data) {
    _renderOverviewMyFixtures(data);
    const skeleton = document.getElementById('schedule-match-skeleton');
    const empty    = document.getElementById('schedule-match-empty');
    const list     = document.getElementById('schedule-match-list');
    const tapeWrap = document.getElementById('schedule-date-tape-wrapper');
    const tape     = document.getElementById('schedule-date-tape');

    if (skeleton) skeleton.classList.add('hidden');

    // Combine active + history matches (exclude cancelled group-stage clutter)
    const allMatches = [
      ...(data.active_matches || []),
      ...(data.match_history || [])
    ].filter(m => m.state !== 'cancelled');

    const isParticipantView = _shell?.dataset.isStaffView !== 'true';
    const filteredMatches = isParticipantView && _scheduleFilter === 'my'
      ? allMatches.filter((m) => Boolean(m.is_my_match))
      : allMatches;

    if (filteredMatches.length === 0) {
      if (tapeWrap) tapeWrap.classList.add('hidden');
      if (empty) {
        empty.classList.remove('hidden');
        empty.innerHTML = `
          <i data-lucide="calendar-off" class="w-10 h-10 text-gray-600 mx-auto mb-3"></i>
          <p class="text-sm text-gray-500">${_scheduleFilter === 'my' ? 'No personal matches scheduled yet.' : 'No matches scheduled yet.'}</p>
          <p class="text-xs text-gray-600 mt-1">${_scheduleFilter === 'my' ? 'Switch to All Matches to browse the full event timetable.' : 'Match times will appear here once the bracket is generated.'}</p>
        `;
      }
      if (list) list.classList.add('hidden');
      if (typeof lucide !== 'undefined') lucide.createIcons();
      return;
    }

    // Sort by scheduled_at (earliest first), unscheduled at end
    const sorted = filteredMatches.slice().sort((a, b) => {
      if (!a.scheduled_at && !b.scheduled_at) return 0;
      if (!a.scheduled_at) return 1;
      if (!b.scheduled_at) return -1;
      return new Date(a.scheduled_at) - new Date(b.scheduled_at);
    });

    // Group by day key (YYYY-MM-DD)
    const dayGroups = {};
    const todayStr = new Date().toDateString();
    sorted.forEach(m => {
      const dt = m.scheduled_at ? new Date(m.scheduled_at) : null;
      const dayKey = dt ? dt.toDateString() : 'Unscheduled';
      if (!dayGroups[dayKey]) dayGroups[dayKey] = { matches: [], date: dt };
      dayGroups[dayKey].matches.push(m);
    });

    // ── Build date tape chips ──
    if (tape && tapeWrap) {
      const dayKeys = Object.keys(dayGroups);
      let tapeHtml = '';

      // "All" chip
      const allActive = _scheduleSelectedDay === null;
      tapeHtml += `<button data-click="HubEngine.scheduleSelectDay" data-click-args="[null]" class="shrink-0 px-4 py-3 rounded-xl border text-center transition-all ${allActive ? 'bg-white/10 border-white/15 ' : 'bg-black/40 border-white/10 hover:border-white/20'}">
        <div class="text-xs ${allActive ? 'text-[color:var(--ol-saffron)]' : 'text-gray-500'}">All</div>
        <div class="font-bold text-sm ${allActive ? 'text-[color:var(--ol-saffron)]' : 'text-gray-400'}">${filteredMatches.length}</div>
      </button>`;

      let todayIdx = -1;
      let chipIdx = 1; // 0 is the "All" chip
      dayKeys.forEach((dayKey) => {
        const info = dayGroups[dayKey];
        const isToday = dayKey === todayStr;
        const isSelected = _scheduleSelectedDay === dayKey;
        const isActive = isSelected;
        const matchCount = info.matches.length;
        const hasLive = info.matches.some(m => m.state === 'live');

        if (isToday) todayIdx = chipIdx;

        let dayLabel, dateLabel;
        if (dayKey === 'Unscheduled') {
          dayLabel = 'TIME';
          dateLabel = 'TBD';
        } else {
          const d = info.date;
          dayLabel = isToday ? 'TODAY' : ['SUN','MON','TUE','WED','THU','FRI','SAT'][d.getDay()];
          dateLabel = `${d.getDate()} ${['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][d.getMonth()]}`;
        }

        const activeCls = isActive
          ? 'bg-white/10 border-white/15 '
          : isToday
            ? 'bg-white/5 border-white/15 hover:border-white/15'
            : 'bg-black/40 border-white/10 hover:border-white/20';
        const textCls = isActive ? 'text-[color:var(--ol-saffron)]' : isToday ? 'text-white' : 'text-gray-400';
        const subCls = isActive ? 'text-[color:var(--ol-saffron)]' : isToday ? 'text-[color:var(--ol-saffron)]' : 'text-gray-500';

        tapeHtml += `<button data-click="HubEngine.scheduleSelectDay" data-click-args='["${_esc(dayKey)}"]' class="shrink-0 px-4 py-3 rounded-xl border text-center transition-all min-w-[72px] ${activeCls} relative" data-tape-day="${_esc(dayKey)}">
          ${hasLive ? '<span class="absolute top-1.5 right-1.5 w-2 h-2 rounded-full bg-[#f0857b] animate-pulse"></span>' : ''}
          <div class="text-xs ${subCls}">${dayLabel}</div>
          <div class="font-bold text-sm ${textCls}">${dateLabel}</div>
          <div class="text-xs ${subCls} mt-0.5">${matchCount} match${matchCount !== 1 ? 'es' : ''}</div>
        </button>`;
        chipIdx++;
      });

      tape.innerHTML = tapeHtml;
      tapeWrap.classList.remove('hidden');

      // Auto-scroll to today chip (or first chip if no today)
      requestAnimationFrame(() => {
        const targetIdx = todayIdx >= 0 ? todayIdx : 0;
        const chips = tape.children;
        if (chips[targetIdx]) {
          chips[targetIdx].scrollIntoView({ behavior: 'auto', inline: 'nearest', block: 'nearest' });
        }
      });

      // If first render and today exists, select today
      if (_scheduleSelectedDay === null && todayIdx >= 0) {
        // Show all on first render by default, tape highlights today
      }
    }

    // ── Filter matches by selected day & optional group pill ──
    const dayFiltered = _scheduleSelectedDay
      ? sorted.filter(m => {
          if (_scheduleSelectedDay === 'Unscheduled') return !m.scheduled_at;
          const dt = m.scheduled_at ? new Date(m.scheduled_at) : null;
          return dt && dt.toDateString() === _scheduleSelectedDay;
        })
      : sorted;

    const availGroups = Array.from(new Set(
      sorted.map(m => m.group_name || m.stage_label || '').filter(g => /^group\s+/i.test(g) || /second chance/i.test(g))
    )).sort();

    const displayMatches = _scheduleSelectedGroup
      ? dayFiltered.filter(m => (m.group_name || m.stage_label || '') === _scheduleSelectedGroup)
      : dayFiltered;

    if (displayMatches.length === 0) {
      if (list) list.classList.add('hidden');
      if (empty) {
        empty.classList.remove('hidden');
        empty.innerHTML = `
          <i data-lucide="calendar-x" class="w-10 h-10 text-gray-600 mx-auto mb-3"></i>
          <p class="text-sm text-gray-500">No matches found for this filter.</p>
        `;
      }
      if (typeof lucide !== 'undefined') lucide.createIcons();
      return;
    }

    // Re-group display matches by day for FotMob card rendering
    const displayGroups = {};
    displayMatches.forEach(m => {
      const day = m.scheduled_at
        ? _formatDate(m.scheduled_at, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })
        : 'Time TBD';
      if (!displayGroups[day]) displayGroups[day] = [];
      displayGroups[day].push(m);
    });

    let html = _renderIncomingRescheduleInbox(displayMatches);
    if (availGroups.length > 1) {
      html += `<div class="fm-filter-pills" role="group" aria-label="Filter fixtures by group">
        <button type="button" class="fm-pill${!_scheduleSelectedGroup ? ' is-active' : ''}" data-click="HubEngine.scheduleSelectGroup" data-click-args='[null]'>All Groups</button>
        ${availGroups.map(g => `<button type="button" class="fm-pill${_scheduleSelectedGroup === g ? ' is-active' : ''}" data-click="HubEngine.scheduleSelectGroup" data-click-args='["${_esc(g)}"]'>${_esc(g.replace(/^Group\s+/i, 'Grp '))}</button>`).join('')}
      </div>`;
    }

    for (const [day, matches] of Object.entries(displayGroups)) {
      const isToday = day !== 'Time TBD' && matches[0]?.scheduled_at && new Date(matches[0].scheduled_at).toDateString() === todayStr;
      html += `<section class="fm-day-card"><header class="fm-day-head"><h3>${isToday ? 'Today' : _esc(day)}</h3><span>${matches.length} ${matches.length === 1 ? 'match' : 'matches'}</span></header><div class="fm-day-body">`;

      matches.forEach(m => {
        const isComplete = ['completed', 'forfeit'].includes(m.state);
        const isLive = m.state === 'live';
        const isClosed = m.state === 'scheduled' && m.is_my_match && _resolveLobbyWindow(m).isClosed;
        const p1Name = m.p1_name || 'TBD';
        const p2Name = m.p2_name || 'TBD';
        const p1Win = isComplete && Number(m.p1_score) > Number(m.p2_score);
        const p2Win = isComplete && Number(m.p2_score) > Number(m.p1_score);

        let centerHtml = '';
        if (isLive) {
          centerHtml = `<div class="fm-center is-live"><span class="fm-live-badge">LIVE</span><strong class="fm-score">${_esc(String(m.p1_score ?? 0))} - ${_esc(String(m.p2_score ?? 0))}</strong></div>`;
        } else if (isComplete) {
          centerHtml = `<div class="fm-center is-done"><strong class="fm-score">${_esc(String(m.p1_score ?? 0))} - ${_esc(String(m.p2_score ?? 0))}</strong><small>${m.state === 'forfeit' ? 'WO' : 'FT'}</small></div>`;
        } else if (m.scheduled_at) {
          const clockStr = _formatTime(m.scheduled_at, { hour: 'numeric', minute: '2-digit' });
          const parts = clockStr.split(' ');
          centerHtml = `<div class="fm-center is-time"><strong>${_esc(parts[0] || clockStr)}</strong>${parts[1] ? `<small>${_esc(parts[1])}</small>` : ''}</div>`;
        } else {
          centerHtml = `<div class="fm-center is-tbd"><strong>TBD</strong></div>`;
        }

        const metaTag = [m.group_name, m.round_name].filter(Boolean).join(' · ');
        const actionControls = _renderMatchActionControls(m, { compact: true });
        const reportBtn = isComplete
          ? `<button type="button" class="fm-mini-btn" data-click="HubEngine.openMatchReport" data-click-args='["${_esc(String(m.id || ''))}"]'>Match Report</button>`
          : '';
        const footerBits = [isClosed ? '<span class="fm-closed-tag">Lobby closed</span>' : '', reportBtn, actionControls].filter(Boolean).join('');

        const showScore = isLive || isComplete;
        html += `<article class="fm-match-row${m.is_my_match ? ' is-mine' : ''}">
          ${metaTag ? `<div class="fm-match-meta"><span>${_esc(metaTag)}</span>${m.is_my_match ? '<b class="fm-my-dot">YOUR MATCH</b>' : ''}</div>` : ''}
          <div class="fm-match-grid${showScore ? ' has-score' : ''}">
            <div class="fm-side fm-side--left${p1Win ? ' is-win' : ''}">
              <span class="fm-pname">${_esc(p1Name)}</span>
              <span class="fm-av" aria-hidden="true">${_renderAvatarInner(p1Name, m.p1_logo_url, 'hub-decision-initial', 'hub-decision-image')}</span>
              ${showScore ? `<b class="fm-mscore">${_esc(String(m.p1_score ?? 0))}</b>` : ''}
            </div>
            ${centerHtml}
            <div class="fm-side fm-side--right${p2Win ? ' is-win' : ''}">
              <span class="fm-av" aria-hidden="true">${_renderAvatarInner(p2Name, m.p2_logo_url, 'hub-decision-initial', 'hub-decision-image')}</span>
              <span class="fm-pname">${_esc(p2Name)}</span>
              ${showScore ? `<b class="fm-mscore">${_esc(String(m.p2_score ?? 0))}</b>` : ''}
            </div>
          </div>
          ${footerBits ? `<div class="fm-match-actions">${footerBits}</div>` : ''}
        </article>`;
      });

      html += '</div></section>';
    }

    if (list) {
      list.innerHTML = html;
      list.classList.remove('hidden');
    }
    if (empty) empty.classList.add('hidden');

    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  function scheduleSelectDay(dayKey) {
    _scheduleSelectedDay = dayKey;
    // Re-render with current cached data
    if (_scheduleMatchesCache) {
      _renderScheduleMatches(_scheduleMatchesCache);
    }
  }

  // Public helper for refresh button
  function refreshScheduleMatches() {
    _scheduleMatchesCache = null; _scheduleMatchesFetchedAt = 0;
    _scheduleSelectedDay = null;
    _fetchScheduleMatches();
  }

  function openMatchLobby(matchId) {
    const match = _findMatchById(matchId);
    if (!match || !match.match_room_url) {
      _emitToast('warning', 'Match room is not available yet.');
      return;
    }
    const stateRaw = String(match.state || '').toLowerCase();
    const terminal = ['completed', 'forfeit', 'cancelled', 'disputed'].includes(stateRaw);
    if (terminal) {
      openMatchReport(matchId);
      return;
    }
    const lobbyWindow = _resolveLobbyWindow(match);
    if (!lobbyWindow.isOpen) {
      const mins = lobbyWindow.minutesBefore || 30;
      const opensAt = lobbyWindow.opensAt;
      if (opensAt) {
        _emitToast('info', `Room opens at ${opensAt.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}.`);
      } else {
        _emitToast('info', `Room opens ${mins} minutes before match time.`);
      }
      return;
    }
    _openMatchRoom(match.match_room_url);
  }

  // ── In-page Match Report Modal ──────────────────────────────────────────
  // Opens a glass overlay with team/score/map/MVP data pulled directly from
  // the cached match payload — no extra network round-trip required.

  function _resolveReportUrl(match) {
    let url = (match && match.match_url) || '';
    if (!url && match) {
      const slug = _shell?.dataset.slug || '';
      const mid = match.id || '';
      if (slug && mid) url = `/tournaments/${slug}/matches/${mid}/`;
    }
    return url;
  }

  function openMatchReport(rawMatchId) {
    // Defensively normalise matchId to a plain numeric/string id — guard against
    // objects, arrays, or truncated attribute values like "[" from bad HTML quoting.
    let matchId = rawMatchId;
    if (matchId && typeof matchId === 'object') {
      // If an object was somehow passed, try to extract its id property.
      matchId = matchId.id || matchId;
    }
    matchId = String(matchId || '').replace(/[^0-9a-zA-Z_-]/g, '').trim();
    if (!matchId || matchId === 'undefined' || matchId === 'null') {
      _emitToast('info', 'Match report is being prepared.');
      return;
    }
    const match = _findMatchById(matchId);
    if (match) {
      _openReportModal(match);
    } else {
      // Cache miss: navigate directly using safely constructed URL.
      const slug = _shell?.dataset.slug || '';
      const url = (slug && matchId) ? `/tournaments/${slug}/matches/${matchId}/` : '';
      if (url) { window.location.href = url; }
      else { _emitToast('info', 'Match report is being prepared.'); }
    }
  }

  function _openReportModal(match) {
    const modal = document.getElementById('hub-report-modal');
    const backdrop = document.getElementById('hub-report-modal-backdrop');
    const panel = document.getElementById('hub-report-modal-panel');
    if (!modal) { window.location.href = _resolveReportUrl(match) || '#'; return; }

    const li = (match.lobby_info && typeof match.lobby_info === 'object') ? match.lobby_info : {};
    const mapName    = String(li.map || li.map_name || '').trim();
    const server     = String(li.server || '').trim();
    const gameMode   = String(li.game_mode || '').trim();
    const bestOf     = Number(match.best_of || 1);
    const state      = String(match.state || '').toLowerCase();
    const isTerminal = ['completed','forfeit','cancelled','disputed'].includes(state);

    // Determine P1/P2 display context (participant vs staff view)
    const isMyMatch = Boolean(match.is_my_match && !match.is_staff_view);
    const p1Name = match.is_staff_view ? (match.p1_name || 'TBD') : (isMyMatch ? 'You' : (match.p1_name || 'TBD'));
    const p2Name = match.is_staff_view ? (match.p2_name || 'TBD') : (isMyMatch ? (match.opponent_name || 'TBD') : (match.p2_name || 'TBD'));
    const p1Logo = match.p1_logo_url || '';
    const p2Logo = match.is_staff_view ? (match.p2_logo_url || '') : (match.opponent_logo_url || match.p2_logo_url || '');
    const p1Score = isMyMatch ? (match.your_score ?? match.p1_score ?? '-') : (match.p1_score ?? '-');
    const p2Score = isMyMatch ? (match.opponent_score ?? match.p2_score ?? '-') : (match.p2_score ?? '-');

    const winnerSide = Number(match.winner_side || 0);
    const isDraw = isTerminal && !winnerSide;
    const p1Wins = winnerSide === 1;
    const p2Wins = winnerSide === 2;

    // ── Populate DOM ────────────────────────────────────────────────────
    function _setEl(id, text) { const e = document.getElementById(id); if (e) e.textContent = text; }
    function _setHref(id, href) { const e = document.getElementById(id); if (e) e.href = href || '#'; }
    function _show(id) { const e = document.getElementById(id); if (e) e.classList.remove('hidden'); }
    function _hide(id) { const e = document.getElementById(id); if (e) e.classList.add('hidden'); }

    // State badge
    const stateBadge = document.getElementById('hub-report-modal-state-badge');
    if (stateBadge) {
      stateBadge.textContent = state === 'completed' ? 'Verified' : (match.result_state_label || match.state_display || state);
      stateBadge.className = 'text-xs font-black px-2.5 py-1 rounded-full border ' +
        (state === 'completed' ? 'bg-emerald-500/15 border-emerald-500/30 text-emerald-300'
        : 'bg-white/5 border-white/10 text-gray-400');
    }
    _setEl('hub-report-modal-round', (match.round_name || '') + (match.match_number ? ` · #${match.match_number}` : ''));

    // Team 1
    const t1Logo = document.getElementById('hub-report-t1-logo');
    if (t1Logo) {
      if (p1Logo) {
        t1Logo.innerHTML = `<img src="${_esc(p1Logo)}" alt="${_esc(p1Name)}" class="w-full h-full object-cover">`;
      } else {
        t1Logo.innerHTML = `<span class="text-xl font-black text-[color:var(--ol-saffron)]">${_esc(p1Name.charAt(0).toUpperCase())}</span>`;
      }
      t1Logo.style.borderColor = p1Wins ? 'rgba(226,183,97,0.6)' : 'rgba(255,255,255,0.08)';
      t1Logo.style.boxShadow = p1Wins ? '0 0 20px rgba(226,183,97,0.2)' : '';
    }
    _setEl('hub-report-t1-name', p1Name);
    const t1Badge = document.getElementById('hub-report-t1-badge');
    if (t1Badge) {
      t1Badge.classList.toggle('hidden', !p1Wins && !isDraw);
      t1Badge.textContent = isDraw ? 'Draw' : 'Victory';
    }

    // Team 2
    const t2Logo = document.getElementById('hub-report-t2-logo');
    if (t2Logo) {
      if (p2Logo) {
        t2Logo.innerHTML = `<img src="${_esc(p2Logo)}" alt="${_esc(p2Name)}" class="w-full h-full object-cover">`;
      } else {
        t2Logo.innerHTML = `<span class="text-xl font-black text-gray-500">${_esc(p2Name.charAt(0).toUpperCase())}</span>`;
      }
      t2Logo.style.borderColor = p2Wins ? 'rgba(226,183,97,0.6)' : 'rgba(255,255,255,0.08)';
      t2Logo.style.boxShadow = p2Wins ? '0 0 20px rgba(226,183,97,0.2)' : '';
    }
    _setEl('hub-report-t2-name', p2Name);
    const t2Badge = document.getElementById('hub-report-t2-badge');
    if (t2Badge) {
      t2Badge.classList.toggle('hidden', !p2Wins && !isDraw);
      t2Badge.textContent = isDraw ? 'Draw' : 'Victory';
    }

    // Scores
    const sc1El = document.getElementById('hub-report-score-1');
    const sc2El = document.getElementById('hub-report-score-2');
    if (sc1El) { sc1El.textContent = String(p1Score); sc1El.style.color = p1Wins ? 'var(--ac,#E2B761)' : p2Wins ? 'rgba(255,255,255,0.25)' : '#aaa'; }
    if (sc2El) { sc2El.textContent = String(p2Score); sc2El.style.color = p2Wins ? 'var(--ac,#E2B761)' : p1Wins ? 'rgba(255,255,255,0.25)' : '#aaa'; }
    _setEl('hub-report-bo-label', bestOf > 1 ? `Best of ${bestOf}` : '');

    // Metadata chips
    const metaEl = document.getElementById('hub-report-meta');
    if (metaEl) {
      const chipCls = 'inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-white/5 border border-white/10 text-xs font-bold text-gray-400';
      let chips = '';
      if (bestOf > 1) chips += `<span class="${chipCls}" style="color:var(--ac,#E2B761);border-color:rgba(226,183,97,0.2);background:rgba(226,183,97,0.06);">BO${bestOf}</span>`;
      if (mapName) chips += `<span class="${chipCls}"><i data-lucide="map" class="w-2.5 h-2.5"></i>${_esc(mapName)}</span>`;
      if (server) chips += `<span class="${chipCls}"><i data-lucide="server" class="w-2.5 h-2.5"></i>${_esc(server)}</span>`;
      if (gameMode) chips += `<span class="${chipCls}">${_esc(gameMode)}</span>`;
      metaEl.innerHTML = chips;
    }

    // MVP from match payload — hub API doesn't include it yet, so show nothing for now.
    _hide('hub-report-mvp');

    // Links
    const reportUrl = _resolveReportUrl(match);
    const bracketUrl = (_shell?.dataset.slug) ? `/tournaments/${_shell.dataset.slug}/bracket/` : '';
    _setHref('hub-report-full-link', reportUrl);
    const bracketEl = document.getElementById('hub-report-bracket-link');
    if (bracketEl && bracketUrl) {
      bracketEl.href = bracketUrl;
      bracketEl.classList.remove('hidden');
    }

    // ── Show modal ───────────────────────────────────────────────────────
    modal.classList.remove('hidden');
    document.body.style.overflow = 'hidden';
    requestAnimationFrame(() => {
      if (backdrop) backdrop.style.opacity = '1';
      if (panel) { panel.style.transform = 'translateY(0)'; panel.style.opacity = '1'; }
      if (typeof lucide !== 'undefined') lucide.createIcons({ nodes: [modal] });
    });
  }

  function closeReportModal() {
    const modal = document.getElementById('hub-report-modal');
    const backdrop = document.getElementById('hub-report-modal-backdrop');
    const panel = document.getElementById('hub-report-modal-panel');
    if (!modal) return;
    if (backdrop) backdrop.style.opacity = '0';
    if (panel) { panel.style.transform = 'translateY(100%)'; panel.style.opacity = '0'; }
    setTimeout(() => {
      modal.classList.add('hidden');
      document.body.style.overflow = '';
    }, 300);
  }

  function _setRescheduleModalBusy(isBusy) {
    _rescheduleModalBusy = Boolean(isBusy);
    const modal = document.getElementById('hub-reschedule-modal');
    if (!modal) return;

    modal.querySelectorAll('button, input, textarea').forEach((el) => {
      if (el.id === 'hub-reschedule-modal-close') return;
      if (el.id === 'hub-reschedule-modal-cancel' && _rescheduleModalBusy) return;
      if ('disabled' in el) {
        el.disabled = _rescheduleModalBusy;
      }
    });

    const cancelBtn = document.getElementById('hub-reschedule-modal-cancel');
    if (cancelBtn) {
      cancelBtn.disabled = false;
    }
  }

  function closeRescheduleModal() {
    if (_rescheduleModalBusy) return;
    _rescheduleModalState = null;
    _closeModal('hub-reschedule-modal');
  }

  function requestExpiredLobbyReschedule(matchId) {
    const match = _findMatchById(matchId);
    const matchLabel = match ? `Match #${match.match_number || match.id}` : `Match #${matchId}`;

    // Switch to support tab and pre-fill the dispute form
    switchTab('support');

    // Small delay to let the tab render before populating fields
    setTimeout(() => {
      selectSupportCategory('dispute');

      const matchRef = document.getElementById('support-match-ref');
      if (matchRef) matchRef.value = matchLabel;

      const subject = document.getElementById('support-subject');
      if (subject) subject.value = `Reschedule Request — ${matchLabel} (Expired Lobby)`;

      const message = document.getElementById('support-message');
      if (message) {
        message.value = `The match lobby for ${matchLabel} has expired. I would like to request an admin-mediated reschedule.\n\nReason: `;
        message.focus();
        _updateCharCount();
      }

      _emitToast('info', 'Expired lobby reschedules require organizer approval. Fill in the details below.');
    }, 200);
  }

  function openRescheduleProposal(matchId) {
    const match = _findMatchById(matchId);
    if (!match) {
      _emitToast('error', 'Unable to find this match in the current view. Refresh and try again.');
      return;
    }

    if (!match?.reschedule?.can_propose) {
      _emitToast('warning', 'Reschedule proposals are not available for this match right now.');
      return;
    }

    const titleEl = document.getElementById('hub-reschedule-modal-title');
    const subtitleEl = document.getElementById('hub-reschedule-modal-subtitle');
    const currentWrapEl = document.getElementById('hub-reschedule-modal-current-wrap');
    const currentValueEl = document.getElementById('hub-reschedule-modal-current');
    const proposedWrapEl = document.getElementById('hub-reschedule-modal-proposed-wrap');
    const proposedValueEl = document.getElementById('hub-reschedule-modal-proposed');
    const datetimeWrapEl = document.getElementById('hub-reschedule-modal-datetime-wrap');
    const datetimeInput = document.getElementById('hub-reschedule-modal-datetime');
    const noteLabelEl = document.getElementById('hub-reschedule-modal-note-label');
    const noteInput = document.getElementById('hub-reschedule-modal-note');
    const noteHintEl = document.getElementById('hub-reschedule-modal-note-hint');
    const helperEl = document.getElementById('hub-reschedule-modal-helper');
    const secondaryBtn = document.getElementById('hub-reschedule-modal-secondary');
    const tertiaryBtn = document.getElementById('hub-reschedule-modal-tertiary');
    const primaryBtn = document.getElementById('hub-reschedule-modal-primary');

    if (!titleEl || !subtitleEl || !datetimeInput || !noteInput || !secondaryBtn || !primaryBtn) {
      _emitToast('error', 'Reschedule modal is not available. Refresh and try again.');
      return;
    }

    const currentScheduled = match.scheduled_at ? new Date(match.scheduled_at) : null;
    const defaultDate = currentScheduled && !Number.isNaN(currentScheduled.getTime())
      ? new Date(currentScheduled.getTime() + (30 * 60 * 1000))
      : new Date(Date.now() + (60 * 60 * 1000));
    defaultDate.setSeconds(0, 0);

    _rescheduleModalState = {
      mode: 'proposal',
      matchId: String(match.id || ''),
    };

    titleEl.textContent = 'Propose Reschedule';
    subtitleEl.textContent = `Send a new kickoff time for Match ${match.match_number || ''}.`;
    if (currentWrapEl) currentWrapEl.classList.remove('hidden');
    if (currentValueEl) {
      currentValueEl.textContent = _formatRescheduleDatetimeLabel(match.scheduled_at) || 'Not scheduled';
    }
    if (proposedWrapEl) proposedWrapEl.classList.add('hidden');
    if (proposedValueEl) proposedValueEl.textContent = '';
    if (datetimeWrapEl) datetimeWrapEl.classList.remove('hidden');

    datetimeInput.value = _toDatetimeLocalValue(defaultDate);
    datetimeInput.min = _toDatetimeLocalValue(new Date(Date.now() + (5 * 60 * 1000)));

    if (noteLabelEl) noteLabelEl.textContent = 'Optional reason for your opponent';
    if (noteHintEl) noteHintEl.textContent = 'Keep this short and actionable (max 500 characters).';
    if (helperEl) helperEl.textContent = 'Time is converted from your selected platform timezone and sent to the server in UTC.';
    noteInput.value = '';
    noteInput.placeholder = 'Example: Player has internet outage until 8:30 PM.';

    secondaryBtn.className = 'hidden';
    secondaryBtn.textContent = 'Reject';
    secondaryBtn.onclick = null;

    if (tertiaryBtn) {
      tertiaryBtn.classList.add('hidden');
      tertiaryBtn.onclick = null;
    }

    primaryBtn.className = 'px-4 py-2 rounded-lg bg-amber-300/20 hover:bg-amber-300/30 border border-amber-300/35 text-amber-100 text-xs font-black transition-colors';
    primaryBtn.textContent = 'Send Proposal';
    primaryBtn.onclick = () => _submitRescheduleProposal();

    _setRescheduleModalBusy(false);
    _openModal('hub-reschedule-modal', 'hub-reschedule-modal-title');
  }

  async function _submitRescheduleProposal() {
    if (_rescheduleModalBusy || !_rescheduleModalState || _rescheduleModalState.mode !== 'proposal') return;

    const match = _findMatchById(_rescheduleModalState.matchId);
    if (!match) {
      _emitToast('error', 'Unable to find this match. Refresh and try again.');
      return;
    }

    const datetimeInput = document.getElementById('hub-reschedule-modal-datetime');
    const noteInput = document.getElementById('hub-reschedule-modal-note');
    const primaryBtn = document.getElementById('hub-reschedule-modal-primary');
    if (!datetimeInput || !noteInput || !primaryBtn) return;

    const parsed = _parseLocalDatetime(datetimeInput.value);
    if (!parsed) {
      _emitToast('error', 'Invalid date/time. Use the date picker format.');
      return;
    }

    const reason = String(noteInput.value || '').trim().slice(0, 500);
    const url = _proposalEndpoint(match.id);
    if (!url) {
      _emitToast('error', 'Reschedule endpoint is unavailable.');
      return;
    }

    const originalLabel = primaryBtn.textContent;

    try {
      _setRescheduleModalBusy(true);
      primaryBtn.textContent = 'Sending...';

      const resp = await fetch(url, {
        method: 'POST',
        headers: _csrfHeaders({
          'Content-Type': 'application/json',
        }),
        credentials: 'same-origin',
        body: JSON.stringify({
          new_time: parsed.toISOString(),
          reason,
        }),
      });

      const payload = await resp.json().catch(() => ({}));
      if (!resp.ok || payload?.success === false) {
        throw new Error(_rescheduleErrorMessage(payload));
      }

      if (payload?.request) {
        _mutateCachedMatch(match.id, (cached) => {
          if (!cached.reschedule || typeof cached.reschedule !== 'object') {
            cached.reschedule = {};
          }
          cached.reschedule.pending_request = payload.request;
          cached.reschedule.can_propose = false;
          cached.reschedule.can_respond = false;
        });
        _rerenderMatchSurfacesFromCache();
      }

      _setRescheduleModalBusy(false);
      closeRescheduleModal();
      _emitToast('success', 'Reschedule proposal sent. Status is now pending opponent approval.');
      void _refreshMatchSurfaces();
    } catch (err) {
      _emitToast('error', err?.message || 'Failed to send reschedule proposal.');
      _setRescheduleModalBusy(false);
      primaryBtn.textContent = originalLabel;
      return;
    }

    primaryBtn.textContent = originalLabel;
  }

  function _openRescheduleCounterOffer(match, pendingRequest) {
    const titleEl = document.getElementById('hub-reschedule-modal-title');
    const subtitleEl = document.getElementById('hub-reschedule-modal-subtitle');
    const currentWrapEl = document.getElementById('hub-reschedule-modal-current-wrap');
    const currentValueEl = document.getElementById('hub-reschedule-modal-current');
    const proposedWrapEl = document.getElementById('hub-reschedule-modal-proposed-wrap');
    const proposedValueEl = document.getElementById('hub-reschedule-modal-proposed');
    const datetimeWrapEl = document.getElementById('hub-reschedule-modal-datetime-wrap');
    const datetimeInput = document.getElementById('hub-reschedule-modal-datetime');
    const noteLabelEl = document.getElementById('hub-reschedule-modal-note-label');
    const noteInput = document.getElementById('hub-reschedule-modal-note');
    const noteHintEl = document.getElementById('hub-reschedule-modal-note-hint');
    const helperEl = document.getElementById('hub-reschedule-modal-helper');
    const secondaryBtn = document.getElementById('hub-reschedule-modal-secondary');
    const tertiaryBtn = document.getElementById('hub-reschedule-modal-tertiary');
    const primaryBtn = document.getElementById('hub-reschedule-modal-primary');

    if (!titleEl || !subtitleEl || !datetimeInput || !noteInput || !primaryBtn) {
      _emitToast('error', 'Reschedule modal is not available. Refresh and try again.');
      return;
    }

    const currentScheduled = match?.scheduled_at ? new Date(match.scheduled_at) : null;
    const proposedScheduled = pendingRequest?.new_time ? new Date(pendingRequest.new_time) : null;
    const seedDate = proposedScheduled && !Number.isNaN(proposedScheduled.getTime())
      ? new Date(proposedScheduled.getTime() + (30 * 60 * 1000))
      : (currentScheduled && !Number.isNaN(currentScheduled.getTime())
        ? new Date(currentScheduled.getTime() + (30 * 60 * 1000))
        : new Date(Date.now() + (60 * 60 * 1000)));
    seedDate.setSeconds(0, 0);

    _rescheduleModalState = {
      mode: 'counter',
      matchId: String(match?.id || ''),
      requestId: String(pendingRequest?.id || ''),
    };

    titleEl.textContent = 'Counter Reschedule Request';
    subtitleEl.textContent = `Match ${match?.match_number || ''} · ${match?.opponent_name || 'Opponent'}`;
    if (currentWrapEl) currentWrapEl.classList.remove('hidden');
    if (currentValueEl) {
      currentValueEl.textContent = _formatRescheduleDatetimeLabel(match?.scheduled_at) || 'Not scheduled';
    }
    if (proposedWrapEl) proposedWrapEl.classList.remove('hidden');
    if (proposedValueEl) proposedValueEl.textContent = _formatRescheduleDatetimeLabel(pendingRequest?.new_time) || '--';
    if (datetimeWrapEl) datetimeWrapEl.classList.remove('hidden');

    datetimeInput.value = _toDatetimeLocalValue(seedDate);
    datetimeInput.min = _toDatetimeLocalValue(new Date(Date.now() + (5 * 60 * 1000)));

    if (noteLabelEl) noteLabelEl.textContent = 'Optional counter-offer note';
    if (noteHintEl) noteHintEl.textContent = 'Keep this short and actionable (max 500 characters).';
    if (helperEl) helperEl.textContent = 'Pick a new kickoff time to send back to your opponent.';
    noteInput.value = '';
    noteInput.placeholder = 'Example: We can play at 9:30 PM instead.';

    if (secondaryBtn) {
      secondaryBtn.classList.add('hidden');
      secondaryBtn.onclick = null;
    }
    if (tertiaryBtn) {
      tertiaryBtn.classList.add('hidden');
      tertiaryBtn.onclick = null;
    }

    primaryBtn.className = 'px-4 py-2 rounded-lg bg-blue-500/20 hover:bg-blue-500/30 border border-blue-500/35 text-blue-100 text-xs font-black transition-colors';
    primaryBtn.textContent = 'Send Counter-Offer';
    primaryBtn.onclick = () => _submitRescheduleResponse('counter');

    _setRescheduleModalBusy(false);
    _openModal('hub-reschedule-modal', 'hub-reschedule-modal-title');
  }

  function respondReschedule(matchId, action = '') {
    const preferredAction = String(action || '').toLowerCase();
    if (preferredAction && !['accept', 'reject', 'counter'].includes(preferredAction)) return;

    const match = _findMatchById(matchId);
    if (!match) {
      _emitToast('error', 'Unable to find this match in the current view. Refresh and try again.');
      return;
    }

    const pendingRequest = match?.reschedule?.pending_request;
    if (!match?.reschedule?.can_respond || !pendingRequest?.id) {
      _emitToast('warning', 'No pending reschedule proposal is waiting for your response.');
      return;
    }

    const titleEl = document.getElementById('hub-reschedule-modal-title');
    const subtitleEl = document.getElementById('hub-reschedule-modal-subtitle');
    const currentWrapEl = document.getElementById('hub-reschedule-modal-current-wrap');
    const proposedWrapEl = document.getElementById('hub-reschedule-modal-proposed-wrap');
    const proposedValueEl = document.getElementById('hub-reschedule-modal-proposed');
    const datetimeWrapEl = document.getElementById('hub-reschedule-modal-datetime-wrap');
    const noteLabelEl = document.getElementById('hub-reschedule-modal-note-label');
    const noteInput = document.getElementById('hub-reschedule-modal-note');
    const noteHintEl = document.getElementById('hub-reschedule-modal-note-hint');
    const helperEl = document.getElementById('hub-reschedule-modal-helper');
    const secondaryBtn = document.getElementById('hub-reschedule-modal-secondary');
    const tertiaryBtn = document.getElementById('hub-reschedule-modal-tertiary');
    const primaryBtn = document.getElementById('hub-reschedule-modal-primary');

    if (!titleEl || !subtitleEl || !proposedValueEl || !noteInput || !secondaryBtn || !primaryBtn) {
      _emitToast('error', 'Reschedule modal is not available. Refresh and try again.');
      return;
    }

    if (preferredAction === 'counter') {
      _openRescheduleCounterOffer(match, pendingRequest);
      return;
    }

    const defaultAction = preferredAction || 'accept';
    const oppositeAction = defaultAction === 'accept' ? 'reject' : 'accept';

    _rescheduleModalState = {
      mode: 'respond',
      matchId: String(match.id || ''),
      requestId: String(pendingRequest.id || ''),
    };

    titleEl.textContent = defaultAction === 'reject' ? 'Reject Reschedule Request' : 'Respond To Reschedule Request';
    subtitleEl.textContent = `Match ${match.match_number || ''} · ${match.opponent_name || 'Opponent'}`;
    if (currentWrapEl) currentWrapEl.classList.add('hidden');
    if (proposedWrapEl) proposedWrapEl.classList.remove('hidden');
    proposedValueEl.textContent = _formatRescheduleDatetimeLabel(pendingRequest.new_time);
    if (datetimeWrapEl) datetimeWrapEl.classList.add('hidden');

    if (noteLabelEl) {
      noteLabelEl.textContent = defaultAction === 'reject'
        ? 'Optional note for rejection'
        : 'Optional note for acceptance';
    }
    if (noteHintEl) noteHintEl.textContent = 'Your note is visible in the request audit log (max 500 characters).';
    if (helperEl) helperEl.textContent = 'Choose accept to move the match immediately, or reject to keep the current schedule.';
    noteInput.value = '';
    noteInput.placeholder = defaultAction === 'reject'
      ? 'Example: Team cannot play this slot; propose after 9:00 PM.'
      : 'Example: Confirmed with our roster, this works.';

    const applyButtonStyle = (btn, btnAction) => {
      if (!btn) return;
      if (btnAction === 'accept') {
        btn.className = 'px-4 py-2 rounded-lg bg-[#7fd3a0]/20 hover:bg-[#7fd3a0]/30 border border-[#7fd3a0]/35 text-[#66FFAE] text-xs font-black transition-colors';
        btn.textContent = 'Accept Proposal';
      } else {
        btn.className = 'px-4 py-2 rounded-lg bg-[#f0857b]/18 hover:bg-[#f0857b]/28 border border-[#f0857b]/35 text-[#FF97AA] text-xs font-black transition-colors';
        btn.textContent = 'Reject Proposal';
      }
    };

    secondaryBtn.classList.remove('hidden');
    applyButtonStyle(primaryBtn, defaultAction);
    applyButtonStyle(secondaryBtn, oppositeAction);

    if (tertiaryBtn) {
      if (match?.reschedule?.can_counter_offer) {
        tertiaryBtn.classList.remove('hidden');
        tertiaryBtn.textContent = 'Propose New Time';
        tertiaryBtn.onclick = () => _openRescheduleCounterOffer(match, pendingRequest);
      } else {
        tertiaryBtn.classList.add('hidden');
        tertiaryBtn.onclick = null;
      }
    }

    primaryBtn.onclick = () => _submitRescheduleResponse(defaultAction);
    secondaryBtn.onclick = () => _submitRescheduleResponse(oppositeAction);

    _setRescheduleModalBusy(false);
    _openModal('hub-reschedule-modal', 'hub-reschedule-modal-title');
  }

  async function _submitRescheduleResponse(action) {
    const normalizedAction = String(action || '').toLowerCase();
    if (!['accept', 'reject', 'counter'].includes(normalizedAction)) return;
    const expectedMode = normalizedAction === 'counter' ? 'counter' : 'respond';
    if (_rescheduleModalBusy || !_rescheduleModalState || _rescheduleModalState.mode !== expectedMode) return;

    const match = _findMatchById(_rescheduleModalState.matchId);
    if (!match) {
      _emitToast('error', 'Unable to find this match. Refresh and try again.');
      return;
    }

    const noteInput = document.getElementById('hub-reschedule-modal-note');
    const primaryBtn = document.getElementById('hub-reschedule-modal-primary');
    const secondaryBtn = document.getElementById('hub-reschedule-modal-secondary');
    const datetimeInput = document.getElementById('hub-reschedule-modal-datetime');
    if (!noteInput || !primaryBtn || !secondaryBtn) return;
    if (normalizedAction === 'counter' && !datetimeInput) return;

    const responseNote = String(noteInput.value || '').trim().slice(0, 500);
    let counterTime = null;
    if (normalizedAction === 'counter') {
      counterTime = _parseLocalDatetime(datetimeInput.value);
      if (!counterTime) {
        _emitToast('error', 'Invalid date/time. Use the date picker format.');
        return;
      }
    }
    const url = _respondEndpoint(match.id);
    if (!url) {
      _emitToast('error', 'Reschedule endpoint is unavailable.');
      return;
    }

    const originalPrimary = primaryBtn.textContent;
    const originalSecondary = secondaryBtn.textContent;

    try {
      _setRescheduleModalBusy(true);
      if (normalizedAction === 'accept') {
        primaryBtn.textContent = 'Accepting...';
      } else if (normalizedAction === 'reject') {
        secondaryBtn.textContent = 'Rejecting...';
      } else {
        primaryBtn.textContent = 'Sending...';
      }

      const resp = await fetch(url, {
        method: 'POST',
        headers: _csrfHeaders({
          'Content-Type': 'application/json',
        }),
        credentials: 'same-origin',
        body: JSON.stringify({
          action: normalizedAction,
          request_id: _rescheduleModalState.requestId,
          response_note: responseNote,
          new_time: counterTime ? counterTime.toISOString() : undefined,
        }),
      });

      const payload = await resp.json().catch(() => ({}));
      if (!resp.ok || payload?.success === false) {
        throw new Error(_rescheduleErrorMessage(payload));
      }

      _mutateCachedMatch(match.id, (cached) => {
        if (!cached.reschedule || typeof cached.reschedule !== 'object') {
          cached.reschedule = {};
        }
        if (normalizedAction === 'counter' && payload?.request) {
          cached.reschedule.pending_request = payload.request;
          cached.reschedule.can_respond = false;
          cached.reschedule.can_counter_offer = false;
          cached.reschedule.can_propose = false;
        } else {
          cached.reschedule.pending_request = null;
          cached.reschedule.can_respond = false;
          cached.reschedule.can_counter_offer = false;
          if (normalizedAction === 'accept' && payload?.scheduled_at) {
            cached.scheduled_at = payload.scheduled_at;
          }
        }
      });
      _rerenderMatchSurfacesFromCache();

      _setRescheduleModalBusy(false);
      closeRescheduleModal();

      if (normalizedAction === 'counter') {
        _emitToast('success', 'Counter-offer sent. Waiting for opponent response.');
      } else if (normalizedAction === 'accept' && payload?.scheduled_at) {
        _emitToast('success', `Reschedule accepted. New time: ${_formatRescheduleDatetimeLabel(payload.scheduled_at)}.`);
      } else {
        _emitToast('success', normalizedAction === 'accept' ? 'Reschedule accepted.' : 'Reschedule rejected.');
      }

      void _refreshMatchSurfaces();
    } catch (err) {
      _emitToast('error', err?.message || 'Failed to submit reschedule response.');
      _setRescheduleModalBusy(false);
      primaryBtn.textContent = originalPrimary;
      secondaryBtn.textContent = originalSecondary;
      return;
    }

    primaryBtn.textContent = originalPrimary;
    secondaryBtn.textContent = originalSecondary;
  }

  // ──────────────────────────────────────────────────────────
  // Participants Tab — Async Fetch & Render
  // ──────────────────────────────────────────────────────────
  async function _fetchParticipants({ reset = false } = {}) {
    const url = _shell?.dataset.apiParticipants;
    if (!url) return;

    if (reset) {
      _participantsPage = 1;
      _participantsHasMore = false;
      _participantsAll = [];
      _participantsCache = null;
      const grid = document.getElementById('participants-grid');
      if (grid) {
        grid.classList.add('hidden');
        grid.innerHTML = '';
      }
      _show('participants-skeleton');
      _hide('participants-no-results');
      _hide('participants-empty');
    }

    try {
      const requestUrl = new URL(url, window.location.origin);
      requestUrl.searchParams.set('page', String(_participantsPage));
      requestUrl.searchParams.set('page_size', String(_participantsPageSize));
      requestUrl.searchParams.set('sort', _participantsSort);
      requestUrl.searchParams.set('include_member_avatars', '1');
      requestUrl.searchParams.set('include_profile_avatars', '1');

      const resp = await fetch(requestUrl.toString(), { credentials: 'same-origin' });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      _participantsCache = data;
      const incoming = data.participants || [];
      const existingIds = new Set(_participantsAll.map((p) => p.id));
      incoming.forEach((p) => {
        if (!existingIds.has(p.id)) _participantsAll.push(p);
      });
      _participantsHasMore = Boolean(data.has_more);
      _participantsPage = Number(data.page || _participantsPage);
      _renderParticipants(_participantsAll);
      _updateParticipantsLoadMoreVisibility();
    } catch (err) {
      console.warn('[HubEngine] Participants fetch failed:', err.message);
      _hide('participants-skeleton');
      _show('participants-empty');
      _updateParticipantsLoadMoreVisibility();
    }
  }

  function loadMoreParticipants() {
    const query = document.getElementById('participants-search')?.value?.trim();
    if (query) return;
    if (!_participantsHasMore) return;

    const btn = document.getElementById('participants-load-more-btn');
    if (btn) {
      btn.disabled = true;
      btn.textContent = 'Loading...';
    }

    _participantsPage += 1;
    _fetchParticipants()
      .finally(() => {
        if (btn) {
          btn.disabled = false;
          btn.textContent = 'Load More';
        }
      });
  }

  function _updateParticipantsLoadMoreVisibility() {
    const wrap = document.getElementById('participants-load-more-wrap');
    if (!wrap) return;
    const query = document.getElementById('participants-search')?.value?.trim();
    const shouldShow = _participantsHasMore && !query;
    wrap.classList.toggle('hidden', !shouldShow);
    wrap.classList.toggle('flex', shouldShow);
  }

  function _participantMetaPill(p) {
    const source = p || {};
    const meta = [];

    const country = source.country_code || source.country || '';
    const region = source.region_code || source.region || '';
    const role = source.player_role || source.role || '';
    const platform = source.platform || '';

    if (country) meta.push(String(country).toUpperCase());
    else if (region) meta.push(String(region));

    if (role) meta.push(String(role));
    if (platform) meta.push(String(platform));
    if (source.seed) meta.push(`Seed #${source.seed}`);

    // Everyone listed here is confirmed, so only an unconfirmed entry (the viewer's own) gets a status.
    if (source.verified === false && source.status_label) meta.push(String(source.status_label));
    if (!meta.length) return '';

    return `<span class="px-2 py-0.5 rounded border border-white/10 bg-white/5 text-xs font-bold text-gray-300 inline-flex items-center gap-1">${_esc(meta.join(' • '))}</span>`;
  }

  function _renderParticipants(list) {
    _hide('participants-skeleton');
    _hide('participants-empty');
    _hide('participants-no-results');

    const grid = document.getElementById('participants-grid');
    if (!grid) return;

    if (!list || list.length === 0) {
      grid.classList.add('hidden');
      _show('participants-empty');
      return;
    }

    // Update count
    const countEl = document.getElementById('participants-count');
    if (countEl && _participantsCache) countEl.textContent = _participantsCache.confirmed_total ?? _participantsCache.total;

    const isTeam = _participantsCache?.is_team;
    let html = '';
    grid.classList.toggle('ol-player-directory', !isTeam);
    list.forEach(p => {
      if (!isTeam) {
        const href = p.detail_url ? `href="${_esc(p.detail_url)}"` : '';
        const tag = href ? 'a' : 'div';
        const name = String(p.name || '');
        html += `<${tag} ${href} class="ol-player-row" data-participant-name="${_esc(name.toLowerCase())}">
          ${_renderPortrait(name, p.logo_url || p.profile_avatar_url, 'ol-player-avatar')}
          <span class="ol-player-name">${_esc(name)}${p.is_you ? '<small>You</small>' : ''}</span>
          <span class="ol-player-status">${p.checked_in ? 'Checked in' : ''}${p.seed ? `<small>Seed ${_esc(p.seed)}</small>` : ''}</span>
        </${tag}>`;
        return;
      }
      const youBorder = p.is_you ? ' border-white/15' : ' border-white/5';
      const youBadge = p.is_you ? `<span class="px-1.5 py-0.5 rounded bg-white/10 text-[color:var(--ol-saffron)] text-[8px] font-black ml-1">You</span>` : '';
      const checkedIn = p.checked_in ? '<span class="w-2 h-2 rounded-full bg-[#7fd3a0] ml-auto shrink-0"></span>' : '';
      const memberCount = (isTeam && p.member_count) ? `<p class="text-xs text-gray-500 ">${p.member_count} Member${p.member_count !== 1 ? 's' : ''}</p>` : '';
      const metaPill = _participantMetaPill(p);

      // Seed badge (top-right of card)
      let seedBadge = '';
      if (p.seed) {
        seedBadge = `<div class="absolute top-3 right-3 text-xs font-bold px-2 py-0.5 rounded-md border ${p.seed <= 4 ? 'bg-[#FFB800]/10 border-[#FFB800]/30 text-[#FFB800]' : 'bg-white/5 border-white/10 text-gray-500'}">#${p.seed}</div>`;
      }

      // P4-C.2 — Team lineup from lineup_snapshot (tournament-specific roster).
      // Preferred over generic TeamMembership avatars for participant cards.
      let lineupSection = '';
      const lineup = Array.isArray(p.lineup) ? p.lineup : [];
      if (isTeam && lineup.length > 0) {
        const starters = lineup.filter(m => m.is_starter);
        const subs     = lineup.filter(m => !m.is_starter);
        const captainName = p.captain_name || '';

        // Up to 3 visible starters + overflow count.
        const visible = starters.slice(0, 3);
        const overflow = starters.length - visible.length + subs.length;
        let names = visible.map(m => {
          const cap = captainName && m.username === captainName;
          return `<span class="flex items-center gap-0.5">${_esc(m.username)}${cap ? '<span class="text-[#FFB800] text-[8px] ml-0.5">C</span>' : ''}</span>`;
        }).join('<span class="text-gray-600">·</span>');
        if (overflow > 0) names += `<span class="text-gray-600">+${overflow}</span>`;

        lineupSection = `<div class="mt-2 flex flex-wrap items-center gap-1 text-xs text-gray-400 min-w-0">${names}</div>`;
        if (subs.length > 0) {
          lineupSection += `<div class="text-xs text-gray-600 mt-0.5 ">${subs.length} substitute${subs.length !== 1 ? 's' : ''}</div>`;
        }
      } else {
        // Fallback: stacked TeamMembership avatars (when lineup_snapshot absent).
        let avatarStack = '';
        if (isTeam && p.member_avatars && p.member_avatars.length > 0) {
          avatarStack = '<div class="flex -space-x-2 overflow-hidden mt-3">';
          p.member_avatars.slice(0, 3).forEach(ma => {
            if (ma.avatar_url) {
              avatarStack += `<img class="inline-block h-8 w-8 rounded-full ring-2 ring-[#0b0c0c] object-cover" src="${_esc(ma.avatar_url)}" alt="${_esc(ma.initial)}" loading="lazy" decoding="async">`;
            } else {
              avatarStack += `<div class="inline-flex h-8 w-8 rounded-full ring-2 ring-[#0b0c0c] bg-gray-800 items-center justify-center text-xs font-bold text-white">${_esc(ma.initial)}</div>`;
            }
          });
          avatarStack += '</div>';
          lineupSection = avatarStack;
        }
      }

      // Logo / avatar (prefer logo_url, fall back to profile_avatar_url)
      const avatarSrc = p.logo_url || p.profile_avatar_url || '';
      const logo = avatarSrc
        ? `<img src="${_esc(avatarSrc)}" class="w-full h-full object-cover" alt="${_esc(p.name)}" loading="lazy" decoding="async" data-fallback="hide">`
        : `<span class="font-black text-xl">${_esc(p.tag)}</span>`;
      const logoColorClass = p.is_you ? 'bg-white/10 text-[color:var(--ol-saffron)]' : 'bg-white/5 text-gray-400';

      // Wrap in link if detail_url exists
      const href = p.detail_url ? ` href="${_esc(p.detail_url)}"` : '';
      const tag = p.detail_url ? 'a' : 'div';

      html += `
        <${tag}${href} class="hub-glass p-5 rounded-xl border${youBorder} hover:border-white/20 transition-all group cursor-pointer block relative" data-participant-name="${_esc(p.name.toLowerCase())}">
          ${seedBadge}
          <div class="flex items-center gap-4 mb-1">
            <div class="w-12 h-12 rounded-lg ${logoColorClass} flex items-center justify-center overflow-hidden border border-white/10 shrink-0 group-hover:scale-110 transition-transform">
              ${logo}
            </div>
            <div class="flex-1 min-w-0">
              <div class="flex items-start gap-1 flex-wrap">
                <h3 class="font-bold text-white text-lg group-hover:text-[color:var(--ol-saffron)] transition-colors break-words whitespace-normal leading-tight">${_esc(p.name)}</h3>
                ${youBadge}
                ${checkedIn}
              </div>
              <div class="mt-1">${metaPill}</div>
              ${memberCount}
            </div>
          </div>
          ${lineupSection}
        </${tag}>`;
    });

    grid.innerHTML = html;
    grid.classList.remove('hidden');
    _renderMobileStandingsParticipants(list);
    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  function _renderMobileStandingsParticipants(list) {
    const wrap = document.getElementById('hub-mobile-standings-participants');
    if (!wrap) return;

    const source = Array.isArray(list) ? list : [];
    if (!source.length) {
      wrap.innerHTML = '<div class="text-xs text-gray-500 text-center py-4">No participant data yet.</div>';
      return;
    }

    const html = source.slice(0, 12).map((p) => {
      const name = _esc(p.name || 'Participant');
      const tag = _esc(p.tag || '?');
      const avatarSrc = p.logo_url || p.profile_avatar_url || '';
      const avatar = avatarSrc
        ? `<img src="${_esc(avatarSrc)}" class="w-full h-full object-cover" alt="${name}" loading="lazy" decoding="async" data-fallback="hide">`
        : `<span class="font-black text-sm">${tag}</span>`;
      const metaPill = _participantMetaPill(p);
      const seed = p.seed ? `<span class="text-xs text-slate-400 font-semibold">#${p.seed}</span>` : '';
      return `
        <div class="rounded-2xl border border-white/10 bg-[rgba(13,20,32,0.68)] p-3.5 ">
          <div class="flex items-start justify-between gap-3">
            <div class="flex items-center gap-2.5 min-w-0">
              <div class="w-10 h-10 rounded-full border border-transparent bg-[color:var(--ol-surface-raised)] flex items-center justify-center overflow-hidden shrink-0">
                ${avatar}
              </div>
              <div class="min-w-0">
                <p class="text-sm font-semibold text-white truncate">${name}</p>
                <div class="mt-1">${metaPill}</div>
              </div>
            </div>
            ${seed}
          </div>
        </div>`;
    }).join('');

    wrap.innerHTML = html;
  }

  function filterParticipants(query) {
    if (!_participantsAll || _participantsAll.length === 0) return;
    const q = (query || '').toLowerCase().trim();

    if (!q) {
      _renderParticipants(_participantsAll);
      _updateParticipantsLoadMoreVisibility();
      return;
    }

    const filtered = _participantsAll.filter(p =>
      p.name.toLowerCase().includes(q) || (p.tag || '').toLowerCase().includes(q)
    );

    if (filtered.length === 0) {
      const grid = document.getElementById('participants-grid');
      if (grid) grid.classList.add('hidden');
      _show('participants-no-results');
    } else {
      _hide('participants-no-results');
      _renderParticipants(filtered);
    }
    _updateParticipantsLoadMoreVisibility();
  }

  function _bindParticipantsControls() {
    const sortSelect = document.getElementById('participants-sort');
    if (sortSelect && sortSelect.dataset.bound !== '1') {
      sortSelect.dataset.bound = '1';
      try {
        const storedSort = window.localStorage?.getItem(PARTICIPANTS_SORT_KEY);
        if (storedSort) {
          _participantsSort = storedSort;
        }
      } catch (e) {
        // Ignore localStorage failures.
      }
      sortSelect.value = _participantsSort;
      sortSelect.addEventListener('change', () => {
        _participantsSort = sortSelect.value || 'joined_desc';
        try {
          window.localStorage?.setItem(PARTICIPANTS_SORT_KEY, _participantsSort);
        } catch (e) {
          // Ignore localStorage failures.
        }
        _fetchParticipants({ reset: true });
      });
    }

    const mobileSearch = document.getElementById('hub-mobile-standings-search');
    if (mobileSearch && mobileSearch.dataset.bound !== '1') {
      mobileSearch.dataset.bound = '1';
      mobileSearch.addEventListener('input', () => {
        const q = (mobileSearch.value || '').toLowerCase().trim();
        if (!q) {
          _renderMobileStandingsParticipants(_participantsAll);
          return;
        }
        const filtered = (_participantsAll || []).filter((p) =>
          String(p.name || '').toLowerCase().includes(q) || String(p.tag || '').toLowerCase().includes(q)
        );
        _renderMobileStandingsParticipants(filtered);
      });
    }
  }

  // ──────────────────────────────────────────────────────────
  // S27: WebSocket — Real-Time Sync
  // ──────────────────────────────────────────────────────────
  function _connectWebSocket() {
    if (!_shell) return;
    const tid = _shell.dataset.tournamentId;
    if (!tid) { console.warn('[Hub] No tournament ID for WS'); return; }

    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    let url = `${proto}://${location.host}/ws/tournament/${tid}/`;
    let jwt = null;
    try {
      jwt = window.localStorage?.getItem('access_token') || window.sessionStorage?.getItem('access_token') || null;
    } catch (e) {
      jwt = null;
    }
    if (jwt) {
      url += `?token=${encodeURIComponent(jwt)}`;
    }

    try {
      _ws = new WebSocket(url);
    } catch (e) {
      console.warn('[Hub] WS failed:', e);
      return;
    }

    _ws.onopen = () => {
      console.info('[Hub] WS connected');
      _wsReconnectAttempts = 0;
      _wsConnected = true;
      _restartPolling();
      _recoverCompetitionState();
      // Add a visual connection indicator
      const ind = document.getElementById('hub-ws-indicator');
      if (ind) { ind.classList.remove('disconnected'); ind.classList.add('connected'); const l = ind.querySelector('.ws-label'); if (l) l.textContent = 'Live updates'; }
    };

    _ws.onmessage = (evt) => {
      try {
        const msg = JSON.parse(evt.data);
        _handleWsMessage(msg);
      } catch (e) {
        console.warn('[Hub] WS parse error:', e);
      }
    };

    _ws.onclose = (evt) => {
      _ws = null;
      _wsConnected = false;
      _restartPolling();
      const ind = document.getElementById('hub-ws-indicator');
      if (ind) { ind.classList.remove('connected'); ind.classList.add('disconnected'); const l = ind.querySelector('.ws-label'); if (l) l.textContent = 'Auto-refresh'; }
      if (evt.code === 4001 || evt.code === 4002 || evt.code === 4003) {
        console.info(`[Hub] WS auth unavailable (${evt.code}) — using poll fallback`);
        return;
      }
      // Auto-reconnect with exponential backoff (skip if clean close)
      if (evt.code !== 1000 && _wsReconnectAttempts < WS_RECONNECT_MAX) {
        const delay = WS_RECONNECT_BASE * Math.pow(2, _wsReconnectAttempts);
        _wsReconnectAttempts++;
        if (_wsReconnectAttempts <= 1) {
          console.info(`[Hub] WS closed (${evt.code}), reconnecting in ${delay}ms`);
        }
        _wsReconnectTimer = setTimeout(_connectWebSocket, delay);
      } else if (_wsReconnectAttempts >= WS_RECONNECT_MAX) {
        console.info('[Hub] WS unavailable — live updates disabled (requires ASGI server)');
      }
    };

    _ws.onerror = () => { /* onclose will fire */ };
  }

  function _handleWsMessage(msg) {
    const type = msg.type;
    console.info('[Hub] WS event:', type);

    switch (type) {
      case 'bracket_state':
        // Initial state on connect — prime bracket cache
        if (msg.bracket) {
          _bracketCache = msg.bracket;
        }
        break;

      case 'draw_state_changed':
      case 'bracket_updated':
      case 'bracket_update':
        // Invalidate bracket + standings + matches caches
        _bracketCache = null;
        _standingsCache = null;
        _matchesCache = null;
        _scheduleMatchesCache = null; _scheduleMatchesFetchedAt = 0;
        _matchesCacheFetchedAt = 0;
        _refreshActiveTab(['bracket', 'standings', 'matches', 'schedule']);
        _pollState({ force: true });
        _refreshOverviewActionCard({ forceFetch: true, stateData: _lastPolledState });
        break;

      case 'match_completed':
        // Invalidate matches + standings
        _matchesCache = null;
        _standingsCache = null;
        _bracketCache = null;
        _scheduleMatchesCache = null; _scheduleMatchesFetchedAt = 0;
        _matchesCacheFetchedAt = 0;
        _refreshActiveTab(['bracket', 'standings', 'matches', 'schedule']);
        _pollState({ force: true });
        _refreshOverviewActionCard({ forceFetch: true, stateData: _lastPolledState });
        // Show a toast notification
        _showWsToast('Match completed', 'info');
        break;

      case 'match_update':
        _matchesCache = null;
        _scheduleMatchesCache = null; _scheduleMatchesFetchedAt = 0;
        _matchesCacheFetchedAt = 0;
        _refreshActiveTab(['matches', 'schedule']);
        _pollState({ force: true });
        _refreshOverviewActionCard({ forceFetch: true, stateData: _lastPolledState });
        break;

      case 'announcement_refresh':
        _pollAnnouncements({ force: true });
        break;

      case 'ping':
        // Server heartbeat ping; reply immediately to avoid timeout close (4004).
        if (_ws && _ws.readyState === WebSocket.OPEN) {
          _ws.send(JSON.stringify({
            type: 'pong',
            timestamp: msg.timestamp || Date.now(),
          }));
        }
        break;

      case 'pong':
        break;

      default:
        // Unknown event — do a general poll refresh
        _pollState({ force: true });
        break;
    }
  }

  /**
   * If the currently active tab is one of the affected tabs,
   * trigger a re-fetch by calling switchTab logic for that tab.
   */
  function _refreshActiveTab(affectedTabs) {
    if (!_currentTab) return;
    if (affectedTabs.includes(_currentTab)) {
      // Force re-render by clearing the tab and reloading
      const oldTab = _currentTab;
      _currentTab = null;  // allow switchTab to proceed
      switchTab(oldTab);
    }
  }

  /**
   * Lightweight toast notification for WS events.
   */
  function _showWsToast(message, level) {
    let container = document.getElementById('hub-toast-container');
    if (!container) {
      container = document.createElement('div');
      container.id = 'hub-toast-container';
      container.style.cssText = 'position:fixed;top:1rem;right:1rem;z-index:9999;display:flex;flex-direction:column;gap:0.5rem;pointer-events:none;';
      document.body.appendChild(container);
    }
    const toast = document.createElement('div');
    const bg = level === 'info' ? '#3b82f6' : level === 'success' ? '#10b981' : '#ef4444';
    toast.style.cssText = `background:${bg};color:#fff;padding:0.75rem 1.25rem;border-radius:0.5rem;font-size:0.875rem;box-shadow:0 4px 12px rgba(0,0,0,0.3);pointer-events:auto;opacity:0;transform:translateX(100%);transition:all 0.3s ease;`;
    toast.textContent = message;
    const dismiss = document.createElement('button');
    dismiss.type = 'button';
    dismiss.setAttribute('aria-label', 'Dismiss notification');
    dismiss.style.cssText = 'min-width:44px;min-height:44px;margin-left:.5rem;color:inherit;';
    dismiss.textContent = '×';
    dismiss.addEventListener('click', () => toast.remove());
    toast.appendChild(dismiss);
    container.appendChild(toast);
    requestAnimationFrame(() => { toast.style.opacity = '1'; toast.style.transform = 'translateX(0)'; });
    setTimeout(() => {
      toast.style.opacity = '0';
      toast.style.transform = 'translateX(100%)';
      setTimeout(() => toast.remove(), 350);
    }, 4000);
    _announceLiveMessage(message, level === 'error' ? 'assertive' : 'polite');
  }

  // ──────────────────────────────────────────────────────────
  // Cleanup (if SPA navigates away)
  // ──────────────────────────────────────────────────────────
  function destroy() {
    if (_drawCountdownId) clearInterval(_drawCountdownId);
    _drawCountdownId = null;
    _stopOverviewHeroFx();
    _stopPolling();
    if (_countdownId) clearInterval(_countdownId);
    if (_wsPingId) clearInterval(_wsPingId);
    if (_resizeTimer) clearTimeout(_resizeTimer);
    if (_mobileChromeIdleTimer) clearTimeout(_mobileChromeIdleTimer);

    const viewport = document.getElementById('hub-viewport');
    if (viewport) {
      if (_onViewportScroll) viewport.removeEventListener('scroll', _onViewportScroll);
      if (_onViewportTouchStart) viewport.removeEventListener('touchstart', _onViewportTouchStart);
      if (_onViewportPointerDown) viewport.removeEventListener('pointerdown', _onViewportPointerDown);
    }

    if (_onKeyDown) document.removeEventListener('keydown', _onKeyDown);
    if (_onWindowResize) window.removeEventListener('resize', _onWindowResize);
    if (_onHashChange) window.removeEventListener('hashchange', _onHashChange);
    if (_onPopState) window.removeEventListener('popstate', _onPopState);
    if (_onVisibilityChange) document.removeEventListener('visibilitychange', _onVisibilityChange);
    window.removeEventListener('pageshow', _onCompetitionPageShow);
    window.removeEventListener('online', _recoverCompetitionState);
    document.removeEventListener('click', _handleRetryButtonClick);

    _onKeyDown = null;
    _onWindowResize = null;
    _onHashChange = null;
    _onPopState = null;
    _onVisibilityChange = null;
    _onViewportScroll = null;
    _onViewportTouchStart = null;
    _onViewportPointerDown = null;
    _mobileChromeIdleTimer = null;
    _wsPingId = null;
    _resizeTimer = null;

    // S27: Close WebSocket
    if (_wsReconnectTimer) clearTimeout(_wsReconnectTimer);
    if (_ws) { _ws.close(1000); _ws = null; }
  }

  // ──────────────────────────────────────────────────────────
  // Registration Status Modal
  // ──────────────────────────────────────────────────────────
  function showStatusModal() {
    _openModal('hub-status-modal', 'hub-status-modal-title');
  }

  function closeStatusModal() {
    _closeModal('hub-status-modal');
  }

  // ──────────────────────────────────────────────────────────
  // Action Center Alert Modal
  // ──────────────────────────────────────────────────────────
  function openAlertModal(source) {
    const titleEl = document.getElementById('hub-alert-modal-title');
    const bodyEl = document.getElementById('hub-alert-modal-body');
    const timeEl = document.getElementById('hub-alert-modal-time');
    const actionEl = document.getElementById('hub-alert-modal-action');
    const typeEl = document.getElementById('hub-alert-modal-type');
    const iconEl = document.getElementById('hub-alert-modal-icon');
    const iconWrapEl = document.getElementById('hub-alert-modal-icon-wrap');
    const modalShell = document.getElementById('hub-alert-modal-shell');
    if (!titleEl || !bodyEl || !timeEl || !actionEl || !typeEl || !iconEl || !iconWrapEl || !modalShell) return;

    const dataset = source && source.dataset ? source.dataset : {};
    const title = (dataset.alertTitle || '').trim() || 'Tournament Alert';
    const body = (dataset.alertBody || '').trim() || 'No details available for this alert.';
    const time = (dataset.alertTime || '').trim();
    const targetUrl = (dataset.alertTargetUrl || '').trim() || '/notifications/';
    const actionLabel = (dataset.alertActionLabel || '').trim() || 'Open';
    const alertId = Number(dataset.alertId || 0);
    const tone = (dataset.alertTone || 'info').trim().toLowerCase();
    const typeLabel = (dataset.alertTypeLabel || 'Update').trim();
    const iconName = (dataset.alertIcon || 'bell-ring').trim().toLowerCase();

    const iconByName = {
      'shield-alert': '⛔',
      'badge-check': '✅',
      'users-round': '👥',
      'receipt-text': '🧾',
      'bell-ring': '🔔',
    };
    const iconByTone = {
      danger: '⛔',
      warning: '⚠',
      success: '✅',
      info: '🔔',
    };

    const toneStyles = {
      danger: { text: '#ff8aa0', border: 'rgba(240,133,123,.35)', bg: 'rgba(240,133,123,.16)', shell: 'rgba(240,133,123,.22)' },
      warning: { text: '#ffd56e', border: 'rgba(255,184,0,.35)', bg: 'rgba(255,184,0,.16)', shell: 'rgba(255,184,0,.22)' },
      success: { text: '#66ffae', border: 'rgba(127,211,160,.35)', bg: 'rgba(127,211,160,.16)', shell: 'rgba(127,211,160,.22)' },
      info: { text: '#a5f3fc', border: 'rgba(34,211,238,.35)', bg: 'rgba(34,211,238,.16)', shell: 'rgba(34,211,238,.22)' },
    };

    const selectedTone = toneStyles[tone] ? tone : 'info';
    const toneStyle = toneStyles[selectedTone];

    const applyTone = (el, bgAlpha = toneStyle.bg) => {
      el.style.backgroundColor = bgAlpha;
      el.style.borderColor = toneStyle.border;
      el.style.color = toneStyle.text;
    };
    applyTone(typeEl);
    applyTone(iconWrapEl);
    applyTone(actionEl, toneStyle.bg);
    modalShell.style.borderColor = toneStyle.shell;

    titleEl.textContent = title;
    bodyEl.textContent = body;
    timeEl.textContent = time;
    typeEl.textContent = typeLabel;
    iconEl.textContent = iconByName[iconName] || iconByTone[selectedTone] || '🔔';
    actionEl.textContent = actionLabel;
    actionEl.href = targetUrl;

    const clearBtn = document.getElementById('hub-alert-modal-clear');
    if (clearBtn) {
      const hasAlertId = alertId > 0;
      clearBtn.dataset.alertId = hasAlertId ? String(alertId) : '';
      clearBtn.disabled = !hasAlertId;
      clearBtn.classList.toggle('opacity-50', !hasAlertId);
      clearBtn.classList.toggle('cursor-not-allowed', !hasAlertId);
    }

    _openModal('hub-alert-modal', 'hub-alert-modal-title');
  }

  function closeAlertModal() {
    _closeModal('hub-alert-modal');
  }

  function requestAlertClear() {
    const clearBtn = document.getElementById('hub-alert-modal-clear');
    const alertId = Number(clearBtn?.dataset?.alertId || 0);
    if (!alertId) return;

    const alertTitle = (document.getElementById('hub-alert-modal-title')?.textContent || '').trim();
    const confirmCopy = document.getElementById('hub-alert-confirm-copy');
    const confirmRoot = document.getElementById('hub-alert-confirm-modal');
    if (!confirmRoot) return;

    if (confirmCopy) {
      confirmCopy.textContent = `This will remove "${alertTitle || 'this alert'}" from your Action Center.`;
    }
    confirmRoot.dataset.alertId = String(alertId);
    _openModal('hub-alert-confirm-modal', 'hub-alert-confirm-title');
  }

  function closeAlertConfirmModal() {
    _closeModal('hub-alert-confirm-modal');
  }

  let _pendingAlertDelete = null;

  function _removeUndoBar() {
    const existing = document.getElementById('hub-alert-undo-bar');
    if (existing) existing.remove();
  }

  function _showUndoBar({ message, onUndo }) {
    _removeUndoBar();
    const bar = document.createElement('div');
    bar.id = 'hub-alert-undo-bar';
    bar.className = 'fixed bottom-4 right-4 z-[120] hub-glass rounded-xl border border-transparent bg-[#17181a]/95 px-4 py-3 ';
    bar.innerHTML = `
      <div class="flex items-center gap-3">
        <p class="text-xs text-gray-100">${_esc(message || 'Alert cleared.')}</p>
        <button type="button" id="hub-alert-undo-btn" class="px-2.5 py-1 rounded-md bg-[color:var(--ol-surface-raised)] bg-[color:var(--ol-surface-raised)] border border-transparent text-[color:var(--ol-saffron)] text-xs font-black ">Undo</button>
      </div>`;
    document.body.appendChild(bar);

    const undoBtn = document.getElementById('hub-alert-undo-btn');
    if (undoBtn) {
      undoBtn.addEventListener('click', () => {
        try {
          if (typeof onUndo === 'function') onUndo();
        } finally {
          _removeUndoBar();
        }
      }, { once: true });
    }
  }

  async function _persistAlertDelete(slug, alertId) {
    const resp = await fetch(`/tournaments/${slug}/hub/api/alerts/${alertId}/delete/`, {
      method: 'POST',
      headers: _csrfHeaders({
        'Content-Type': 'application/json',
      }),
      credentials: 'same-origin',
    });
    const data = await resp.json();
    if (!resp.ok || !data.success) {
      throw new Error(data.error || `HTTP ${resp.status}`);
    }
    return data;
  }

  async function confirmAlertClear() {
    const slug = _shell?.dataset?.slug || '';
    const confirmRoot = document.getElementById('hub-alert-confirm-modal');
    const alertId = Number(confirmRoot?.dataset?.alertId || 0);
    if (!slug || !alertId) return;

    try {
      if (_pendingAlertDelete?.timerId) {
        clearTimeout(_pendingAlertDelete.timerId);
        _pendingAlertDelete = null;
        _removeUndoBar();
      }

      closeAlertConfirmModal();
      closeAlertModal();

      const row = document.querySelector(`[data-hub-alert-row="${alertId}"]`);
      if (row) {
        row.remove();
      }

      const deletionState = {
        slug,
        alertId,
        undone: false,
        timerId: null,
      };
      _pendingAlertDelete = deletionState;

      _showUndoBar({
        message: 'Alert cleared. Undo within 5 seconds.',
        onUndo: async () => {
          deletionState.undone = true;
          if (deletionState.timerId) clearTimeout(deletionState.timerId);
          _pendingAlertDelete = null;
          await refreshActionCenter();
          _emitToast('success', 'Alert restored.');
        },
      });

      deletionState.timerId = setTimeout(async () => {
        if (deletionState.undone) return;
        try {
          await _persistAlertDelete(slug, alertId);
          _removeUndoBar();
          await refreshActionCenter();
          _emitToast('success', 'Alert removed.');
        } catch (persistErr) {
          console.error('[HubEngine] Failed to persist alert delete:', persistErr);
          await refreshActionCenter();
          _emitToast('error', 'Could not remove alert. It has been restored.');
        } finally {
          if (_pendingAlertDelete === deletionState) {
            _pendingAlertDelete = null;
          }
        }
      }, 5000);
    } catch (err) {
      console.error('[HubEngine] Failed to clear alert:', err);
      _emitToast('error', 'Could not clear alert. Please try again.');
    }
  }

  async function refreshActionCenter() {
    const actionCenter = document.getElementById('hub-action-center');
    if (!actionCenter) return;

    try {
      const refreshUrl = new URL(window.location.href);
      refreshUrl.searchParams.set('_ac_refresh', String(Date.now()));
      const resp = await fetch(refreshUrl.toString(), {
        method: 'GET',
        credentials: 'same-origin',
        headers: {
          'X-Requested-With': 'XMLHttpRequest',
        },
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const html = await resp.text();

      const parser = new DOMParser();
      const doc = parser.parseFromString(html, 'text/html');
      const nextActionCenter = doc.getElementById('hub-action-center');
      if (nextActionCenter) {
        actionCenter.replaceWith(nextActionCenter);
        if (typeof lucide !== 'undefined') lucide.createIcons();
      } else {
        actionCenter.remove();
      }
    } catch (err) {
      console.error('[HubEngine] Failed to refresh Action Center:', err);
    }
  }

  // ──────────────────────────────────────────────────────────
  // VIP Pass Modal
  // ──────────────────────────────────────────────────────────
  function openTicketModal() {
    _openModal('ticketModal', 'hub-ticket-modal-title');
    _ensureTicketQr();
  }

  function closeTicketModal() {
    _closeModal('ticketModal');
  }

  async function downloadTicketPass() {
    const card = document.getElementById('hub-ticket-export');
    if (!card) return;

    const button = document.querySelector('#ticketModal button[data-click="HubEngine.downloadTicketPass"]');
    const originalHtml = button ? button.innerHTML : '';

    if (button) {
      button.disabled = true;
      button.innerHTML = '<i data-lucide="loader-2" class="w-4 h-4 animate-spin"></i> Rendering...';
      if (typeof lucide !== 'undefined') lucide.createIcons();
    }

    try {
      if (typeof html2canvas === 'undefined') {
        throw new Error('html2canvas is unavailable');
      }

      if (typeof lucide !== 'undefined') {
        lucide.createIcons();
      }

      _ensureTicketQr();

      await _waitForTicketAssets(card, 2800);
      card.classList.add('is-exporting');

      const rect = card.getBoundingClientRect();
      const canvas = await html2canvas(card, {
        scale: 4,
        backgroundColor: '#050508',
        foreignObjectRendering: false,
        useCORS: true,
        allowTaint: true,
        imageTimeout: 0,
        scrollX: 0,
        scrollY: -window.scrollY,
        width: Math.ceil(rect.width),
        height: Math.ceil(rect.height),
      });

      const link = document.createElement('a');
      link.download = 'VIP_Pass.png';
      link.href = canvas.toDataURL('image/png', 1.0);
      link.click();
    } catch (err) {
      console.error('[HubEngine] VIP pass download failed:', err);
      _emitToast('error', 'Could not generate VIP pass image. Please try again.');
      _announceLiveMessage('Could not generate VIP pass image. Please try again.', 'assertive');
    } finally {
      card.classList.remove('is-exporting');
      if (button) {
        button.disabled = false;
        button.innerHTML = originalHtml;
        if (typeof lucide !== 'undefined') lucide.createIcons();
      }
    }
  }

  async function _waitForTicketAssets(root, timeoutMs = 2500) {
    if (!root) return;

    const waits = [];
    if (document.fonts && document.fonts.ready) {
      waits.push(document.fonts.ready.catch(() => null));
    }
    waits.push(_waitForImageAssets(root, timeoutMs));
    waits.push(_waitForTicketQrReady(Math.min(timeoutMs, 1800)));

    await Promise.all(waits);
    await new Promise((resolve) => setTimeout(resolve, 120));
  }

  function _waitForImageAssets(root, timeoutMs = 2000) {
    return new Promise((resolve) => {
      const images = Array.from(root.querySelectorAll('img'));
      if (!images.length) {
        resolve();
        return;
      }

      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        resolve();
      };

      const pending = images.filter((img) => !img.complete || img.naturalWidth === 0);
      if (!pending.length) {
        finish();
        return;
      }

      let remaining = pending.length;
      const onSettled = () => {
        remaining -= 1;
        if (remaining <= 0) finish();
      };

      pending.forEach((img) => {
        img.addEventListener('load', onSettled, { once: true });
        img.addEventListener('error', onSettled, { once: true });
      });

      setTimeout(finish, timeoutMs);
    });
  }

  function _waitForTicketQrReady(timeoutMs = 1500) {
    return new Promise((resolve) => {
      const started = Date.now();
      (function check() {
        const qrRoot = document.getElementById('hub-ticket-qr');
        if (qrRoot && qrRoot.querySelector('canvas, img')) {
          resolve();
          return;
        }
        if ((Date.now() - started) >= timeoutMs) {
          resolve();
          return;
        }
        setTimeout(check, 40);
      })();
    });
  }

  function _ensureTicketQr() {
    const qrRoot = document.getElementById('hub-ticket-qr');
    if (!qrRoot || typeof QRCode === 'undefined') return;
    if (qrRoot.querySelector('canvas, img')) return;

    const slug = _shell?.dataset?.slug || '';
    qrRoot.innerHTML = '';
    new QRCode(qrRoot, {
      text: `${window.location.origin}/tournaments/${slug}/`,
      width: 150,
      height: 150,
      colorDark: '#000000',
      colorLight: '#ffffff',
      correctLevel: QRCode.CorrectLevel.H,
    });
  }

  // ──────────────────────────────────────────────────────────
  // Contact Admin Modal
  // ──────────────────────────────────────────────────────────
  function showContactModal() {
    _openModal('hub-contact-modal', 'hub-contact-modal-title');
  }

  function closeContactModal() {
    _closeModal('hub-contact-modal');
  }

  // ──────────────────────────────────────────────────────────
  // Support Tab — Category Selection & Form Submission
  // ──────────────────────────────────────────────────────────
  let _supportCategory = 'general';

  function _isCriticalLocked() {
    return _shell?.dataset?.criticalLocked === 'true';
  }

  function _isTabLocked(tabId) {
    const normalizedTab = _normalizeTab(tabId);
    return Boolean(normalizedTab && _isCriticalLocked() && LOCKED_TABS_WHEN_UNVERIFIED.has(normalizedTab));
  }

  function _tabLabel(tabId) {
    const navLabel = document.querySelector(`.hub-nav-btn[data-hub-tab="${tabId}"] > div span:last-child`);
    if (navLabel?.textContent?.trim()) return navLabel.textContent.trim();
    return String(tabId || 'Locked tab')
      .replace(/[-_]+/g, ' ')
      .replace(/\b\w/g, (char) => char.toUpperCase());
  }

  function _getLockReason() {
    return (_shell?.dataset?.lockReason || '').trim() || 'Action is locked until payment verification is complete.';
  }

  function _showLockToast() {
    _emitToast('warning', _getLockReason());
    _announceLiveMessage(_getLockReason(), 'assertive');
  }

  function _applyTabLockState(tabId, { announce = false } = {}) {
    const viewport = document.getElementById('hub-viewport');
    const overlay = document.getElementById('hub-tab-lock-overlay');
    const overlayPanel = document.querySelector('#hub-tab-lock-overlay .hub-tab-lock-overlay-panel');
    const titleEl = document.getElementById('hub-lock-overlay-title');
    const messageEl = document.getElementById('hub-lock-overlay-message');
    const chipEl = document.getElementById('hub-lock-tab-chip');
    const activeTab = document.getElementById('hub-tab-' + tabId);

    document.querySelectorAll('.hub-tab-content').forEach((el) => {
      el.classList.remove('is-lock-blurred');
      if (el.hasAttribute('inert')) el.removeAttribute('inert');
      el.setAttribute('aria-hidden', 'false');
    });

    const isLockedTab = _isTabLocked(tabId);

    if (viewport) {
      viewport.classList.toggle('hub-tab-locked-state', isLockedTab);
    }

    if (overlay) {
      overlay.classList.toggle('active', isLockedTab);
      overlay.setAttribute('aria-hidden', isLockedTab ? 'false' : 'true');
      if (!isLockedTab) {
        _detachModalFocusTrap(overlay);
      }
    }

    if (!isLockedTab) return;

    if (activeTab) {
      activeTab.classList.add('is-lock-blurred');
      activeTab.setAttribute('inert', '');
      activeTab.setAttribute('aria-hidden', 'true');
    }

    const tabLabel = _tabLabel(tabId);
    if (chipEl) chipEl.textContent = tabLabel;
    if (titleEl) titleEl.textContent = `${tabLabel} unlocks after verification`;
    if (messageEl) messageEl.textContent = _getLockReason();

    if (overlay) {
      _attachModalFocusTrap(overlay);
    }
    if (overlayPanel) {
      const focusables = _getFocusableElements(overlayPanel);
      if (focusables.length) {
        focusables[0].focus();
      } else {
        overlayPanel.setAttribute('tabindex', '-1');
        overlayPanel.focus();
      }
    }

    if (announce) {
      _showLockToast();
    }
  }

  async function _fetchSupportTickets({ reset = false } = {}) {
    const url = _shell?.dataset.apiSupport;
    if (!url) return;

    if (reset) {
      _supportTicketsPage = 1;
      _supportTicketsHasMore = false;
    }

    try {
      const requestUrl = new URL(url, window.location.origin);
      requestUrl.searchParams.set('page', String(_supportTicketsPage));
      requestUrl.searchParams.set('page_size', String(_supportTicketsPageSize));

      const resp = await fetch(requestUrl.toString(), { credentials: 'same-origin' });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      _supportTicketsHasMore = Boolean(data.has_more);
      _supportTicketsPage = Number(data.page || _supportTicketsPage);
      _renderSupportTickets(data.tickets || [], { append: !reset, hasMore: _supportTicketsHasMore });
      _supportTicketsLoaded = true;
    } catch (err) {
      console.warn('[HubEngine] Support tickets fetch failed:', err.message);
      const list = document.getElementById('support-tickets-list');
      if (list) {
        list.innerHTML = `
          <div class="text-center py-8">
            <i data-lucide="triangle-alert" class="w-8 h-8 text-[#FFB800] mx-auto mb-2"></i>
            <p class="text-xs text-gray-400">Could not load ticket history</p>
            <p class="text-xs text-gray-600 mt-1">New submissions will still be sent successfully.</p>
          </div>`;
        if (typeof lucide !== 'undefined') lucide.createIcons();
      }
      _toggleSupportLoadMore(false);
    }
  }

  function _renderSupportTickets(tickets, { append = false, hasMore = false } = {}) {
    const list = document.getElementById('support-tickets-list');
    if (!list) return;

    if (!tickets.length) {
      if (!append) {
        list.innerHTML = `
        <div class="text-center py-8">
          <i data-lucide="inbox" class="w-8 h-8 text-gray-700 mx-auto mb-2"></i>
          <p class="text-xs text-gray-500">No support tickets yet</p>
          <p class="text-xs text-gray-600 mt-1">Tickets you submit will appear here</p>
        </div>`;
      }
      _toggleSupportLoadMore(false);
      if (typeof lucide !== 'undefined') lucide.createIcons();
      return;
    }

    const statusClassMap = {
      open: 'bg-[#FFB800]/12 border-[#FFB800]/20 text-[#FFB800]',
      in_review: 'bg-white/10 border-white/15 text-[color:var(--ol-saffron)]',
      resolved: 'bg-[#7fd3a0]/12 border-[#7fd3a0]/20 text-[#7fd3a0]',
      closed: 'bg-white/10 border-white/15 text-gray-300',
    };

    const html = tickets.map((ticket) => {
      const badgeClass = statusClassMap[ticket.status] || statusClassMap.open;
      return `
        <div class="p-4 rounded-xl border border-white/8 bg-white/[0.02] mb-3">
          <div class="flex items-center justify-between gap-2 mb-2">
            <span class="text-xs font-black text-[var(--game-primary)]">${_esc(ticket.category_display || 'Support')}</span>
            <span class="text-xs text-gray-600">${_esc(ticket.time_ago || '')}</span>
          </div>
          <p class="text-sm font-bold text-white">${_esc(ticket.subject || '')}</p>
          ${ticket.match_ref ? `<p class="text-xs text-[#FFB800] mt-1">Match: ${_esc(ticket.match_ref)}</p>` : ''}
          <p class="text-xs text-gray-400 mt-2 leading-relaxed">${_esc(ticket.message || '')}</p>
          <div class="mt-3 inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border text-xs font-bold ${badgeClass}">${_esc(ticket.status_display || 'Open')}</div>
        </div>`;
    }).join('');

    if (append) {
      list.insertAdjacentHTML('beforeend', html);
    } else {
      list.innerHTML = html;
    }
    _toggleSupportLoadMore(hasMore);
    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  function _toggleSupportLoadMore(show) {
    const wrap = document.getElementById('support-load-more-wrap');
    if (!wrap) return;
    wrap.classList.toggle('hidden', !show);
    wrap.classList.toggle('flex', show);
  }

  function loadMoreSupportTickets() {
    if (!_supportTicketsHasMore) return;
    const btn = document.getElementById('support-load-more-btn');
    if (btn) {
      btn.disabled = true;
      btn.textContent = 'Loading...';
    }
    _supportTicketsPage += 1;
    _fetchSupportTickets()
      .finally(() => {
        if (btn) {
          btn.disabled = false;
          btn.textContent = 'Load More Tickets';
        }
      });
  }

  function selectSupportCategory(category) {
    _supportCategory = category;

    // Update active state
    document.querySelectorAll('.support-category-btn').forEach(btn => {
      if (btn.dataset.category === category) {
        btn.classList.add('active');
        btn.setAttribute('aria-pressed', 'true');
      } else {
        btn.classList.remove('active');
        btn.setAttribute('aria-pressed', 'false');
      }
    });

    // Show/hide dispute-specific fields
    const disputeFields = document.getElementById('support-dispute-fields');
    if (disputeFields) {
      disputeFields.classList.toggle('hidden', category !== 'dispute');
    }
  }

  function _updateCharCount() {
    const msg = document.getElementById('support-message');
    const counter = document.getElementById('support-char-count');
    if (msg && counter) {
      counter.textContent = `${msg.value.length} / 2000`;
    }
  }

  // Attach char count listener on first support tab visit
  function _initSupportForm() {
    const msg = document.getElementById('support-message');
    if (msg && !msg._charCountBound) {
      msg.addEventListener('input', _updateCharCount);
      msg._charCountBound = true;
    }
    _updateCharCount();
    if (!_supportCategory) _supportCategory = 'general';
    selectSupportCategory(_supportCategory);
  }

  function _appendSupportTicketPreview(ticket) {
    if (!ticket) return;
    _fetchSupportTickets({ reset: true });
  }

  async function submitSupportRequest() {
    const url = _shell?.dataset.apiSupport;
    const subject = document.getElementById('support-subject')?.value?.trim();
    const message = document.getElementById('support-message')?.value?.trim();
    const matchRef = document.getElementById('support-match-ref')?.value?.trim() || '';
    const errEl = document.getElementById('support-error');
    const okEl = document.getElementById('support-success');
    const btn = document.getElementById('support-submit-btn');

    // Reset states
    if (errEl) errEl.classList.add('hidden');
    if (okEl) okEl.classList.add('hidden');

    // Validate
    if (!subject) {
      if (errEl) { errEl.textContent = 'Please enter a subject.'; errEl.classList.remove('hidden'); }
      _announceLiveMessage('Please enter a subject.', 'assertive');
      return;
    }
    if (!message || message.length < 10) {
      if (errEl) { errEl.textContent = 'Please write a more detailed message (at least 10 characters).'; errEl.classList.remove('hidden'); }
      _announceLiveMessage('Please write a more detailed message.', 'assertive');
      return;
    }

    if (btn) { btn.disabled = true; btn.textContent = 'Sending...'; }

    try {
      if (!url) throw new Error('Support endpoint not available');

      const resp = await fetch(url, {
        method: 'POST',
        headers: _csrfHeaders({
          'Content-Type': 'application/json',
        }),
        credentials: 'same-origin',
        body: JSON.stringify({
          category: _supportCategory,
          subject: subject,
          message: message,
          match_ref: matchRef,
        }),
      });

      const data = await resp.json();

      if (data.success) {
        if (okEl) { okEl.textContent = data.message || 'Your message has been sent to the organizer.'; okEl.classList.remove('hidden'); }
        _announceLiveMessage(data.message || 'Support request sent successfully.', 'polite');
        if (data.ticket) {
          _appendSupportTicketPreview(data.ticket);
        } else {
          _fetchSupportTickets({ reset: true });
        }
        // Clear form
        const subj = document.getElementById('support-subject');
        const msg = document.getElementById('support-message');
        const ref = document.getElementById('support-match-ref');
        if (subj) subj.value = '';
        if (msg) msg.value = '';
        if (ref) ref.value = '';
        _updateCharCount();
      } else {
        if (errEl) { errEl.textContent = data.error || 'Failed to send message.'; errEl.classList.remove('hidden'); }
        _announceLiveMessage(data.error || 'Failed to send support message.', 'assertive');
      }
    } catch (err) {
      console.error('[HubEngine] Support submit error:', err);
      if (errEl) { errEl.textContent = 'Network error. Please try again or contact the organizer directly.'; errEl.classList.remove('hidden'); }
      _announceLiveMessage('Network error. Please try again later.', 'assertive');
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.innerHTML = '<i data-lucide="send" class="w-4 h-4"></i> Send Message';
        if (typeof lucide !== 'undefined') lucide.createIcons();
      }
    }
  }

  function openClipsForMatch(matchId) {
    switchTab('clips');
    const root = document.getElementById('hub-clips-uploader');
    if (root && window.OwnLobbyClipUploader) {
      const ctrl = window.OwnLobbyClipUploader.mount(root, { csrfToken: _shell?.dataset?.csrfToken || '' });
      if (ctrl && matchId) ctrl.setMatchId(matchId);
    }
  }

  // ── Public API ──────────────────────────────────────────
  return {
    init,
    destroy,
    switchTab,
    openClipsForMatch,
    performCheckIn,
    openMobileSidebar,
    closeMobileSidebar,
    toggleDesktopSidebar,
    openAnnouncementsPanel,
    swapToSub,
    swapToStarter,
    setCaptain,
    copyReminder,
    pingMissingIds,
    bracketZoom,
    bracketFit,
    bracketReset,
    // Module 5: Bounty Board
    openPrizeModal,
    closePrizeModal,
    submitPrizeClaim,
    // Module 9: Participants
    filterParticipants,
    loadMoreParticipants,
    loadMoreAnnouncements,
    refreshAnnouncements,
    // Module 10: Contact & Guide
    openAlertModal,
    closeAlertModal,
    requestAlertClear,
    closeAlertConfirmModal,
    confirmAlertClear,
    showContactModal,
    closeContactModal,
    // Module 11: Status Detail
    showStatusModal,
    closeStatusModal,
    openTicketModal,
    closeTicketModal,
    downloadTicketPass,
    openOutcomeSpotlight,
    setOverviewIntelView,
    // Module 12: Support & Disputes
    selectSupportCategory,
    submitSupportRequest,
    loadMoreSupportTickets,
    // S27: WebSocket status
    isWsConnected: () => _ws && _ws.readyState === WebSocket.OPEN,
    refreshScheduleMatches,
    scheduleSelectDay,
    scheduleSelectGroup,
    setStandingsMode,
    bracketSelectRound,
    openMatchLobby,
    openMatchRoom,
    openMatchReport,
    closeReportModal,
    openRescheduleProposal,
    requestExpiredLobbyReschedule,
    closeRescheduleModal,
    respondReschedule,
    // Map viewer
    openMapViewer,
    closeMapViewer,
    retryAction: _runRetryAction,
    handleAvatarLoadError,
  };
})();

// Expose on window so csp-delegator can resolve "HubEngine.*" paths
window.HubEngine = HubEngine;

// Times in the hub are rendered in the viewer's local time; say so, with the offset.
(function labelHubTimezone() {
  const apply = () => {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || '';
    const offset = new Date().toLocaleTimeString([], { timeZoneName: 'short' }).split(' ').pop();
    document.querySelectorAll('[data-hub-timezone]').forEach((el) => {
      el.textContent = `Times are shown in your local time${zone ? ` (${zone}, ${offset})` : ''}.`;
    });
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', apply); else apply();
})();
