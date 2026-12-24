(function () {
  'use strict';

  const API = {
    contractsList:       '/api/v1/contracts/templates/',
    contractsEnroll:     (id) => `/api/v1/contracts/enroll/${id}/`,
    myOperations:        '/api/v1/competitive/my-operations/',
    challengesList:      '/api/v1/challenges/',
    challengeCreate:     '/api/v1/challenges/',
    challengeAccept:     (id) => `/api/v1/challenges/${id}/accept/`,
    challengeResult:     (id) => `/api/v1/challenges/${id}/result/`,
    bountiesList:        '/api/v1/bounties/',
    bountyCreate:        '/api/v1/bounties/',
    bountyClaim:         (id) => `/api/v1/bounties/${id}/claim/`,
    royaleList:          '/api/v1/royale/lobbies/',
    royaleReserve:       (id) => `/api/v1/royale/lobbies/${id}/reserve/`,
  };

  function readHubContext() {
    const el = document.getElementById('hub-context');
    if (!el) return { user_state: 'SOLO', can_issue: false, identity: {}, primary_team: null, wallet: {}, my_teams: [], games: [] };
    try { return JSON.parse(el.textContent) || {}; }
    catch { return { user_state: 'SOLO', can_issue: false, identity: {}, primary_team: null, wallet: {}, my_teams: [], games: [] }; }
  }
  const HUB = readHubContext();

  const STATE = {
    activeTab: 'showdown',
    gameFilter: 'ALL',
    gameManuallySelected: false,
    searchQuery: '',
    operatingTeamId: String((HUB.primary_team && HUB.primary_team.id) || ((HUB.my_teams || [])[0] && (HUB.my_teams || [])[0].id) || ''),
    targetOpponent: null,
    data: { showdown: [], missions: [], bounty: [], dropzone: [], myOperations: [] },
    loaded: { showdown: false, missions: false, bounty: false, dropzone: false, myOperations: false },
    resultOperation: null,
  };

  const TAB_ALIASES = {
    clash: 'showdown',
    showdowns: 'showdown',
    showdown: 'showdown',
    'crown-clash': 'showdown',
    challenges: 'showdown',
    contracts: 'missions',
    contract: 'missions',
    missions: 'missions',
    mission: 'missions',
    'contract-board': 'missions',
    hitlist: 'bounty',
    'the-hitlist': 'bounty',
    bounty: 'bounty',
    bounties: 'bounty',
    royale: 'dropzone',
    'crown-royale': 'dropzone',
    dropzone: 'dropzone',
    operations: 'showdown',
    operation: 'showdown',
    'my-operations': 'showdown',
    ops: 'showdown',
    review: 'showdown',
    reviews: 'showdown',
    disputes: 'showdown',
  };

  const TAB_HASH = {
    showdown: 'showdown',
    missions: 'missions',
    bounty: 'bounty',
    dropzone: 'dropzone',
  };

  // ── CSRF / fetch helpers ──────────────────────────────────────────

  function getCookie(name) {
    const cookies = (document.cookie || '').split(';');
    for (const c of cookies) {
      const v = c.trim();
      if (v.startsWith(name + '=')) return decodeURIComponent(v.substring(name.length + 1));
    }
    return '';
  }

  async function jsonFetch(url, options = {}) {
    const init = Object.assign({ method: 'GET', credentials: 'same-origin', headers: {} }, options);
    init.headers = Object.assign({
      'Accept': 'application/json',
      'Content-Type': 'application/json',
      'X-Requested-With': 'XMLHttpRequest',
    }, init.headers || {});
    if (init.method && init.method.toUpperCase() !== 'GET') {
      init.headers['X-CSRFToken'] = getCookie('csrftoken');
    }
    let res;
    try { res = await fetch(url, init); }
    catch { throw { status: 0, body: { detail: 'Network error.' } }; }
    let body = {};
    try { body = await res.json(); } catch { body = {}; }
    if (!res.ok) throw { status: res.status, body };
    return body;
  }

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  function cleanBountyLogoUrl(value) {
    const url = String(value || '').trim();
    if (!url || /default-logo|placeholder/i.test(url)) return '';
    return url;
  }

  // ── Toast ─────────────────────────────────────────────────────────

  function toast(message, type) {
    const container = document.getElementById('toast-container');
    if (!container) return;
    const node = document.createElement('div');
    const colorClass = type === 'error' ? 'border-dc-neon' : (type === 'info' ? 'border-dc-cyan' : 'border-dc-success');
    const bgGlow = type === 'error' ? 'bg-dc-neon/10' : (type === 'info' ? 'bg-dc-cyan/10' : 'bg-dc-success/10');
    const icon = type === 'error' ? 'fa-xmark text-dc-neon' : (type === 'info' ? 'fa-info text-dc-cyan' : 'fa-check text-dc-success');
    node.className = `glass-heavy border-l-4 ${colorClass} ${bgGlow} rounded-xl p-4 shadow-2xl flex items-center gap-4 max-w-sm pointer-events-auto fade-enter`;
    node.innerHTML = `
      <div class="w-8 h-8 rounded-full border border-current flex items-center justify-center flex-shrink-0">
        <i class="fa-solid ${icon} text-sm"></i>
      </div>
      <p class="text-sm text-white font-medium leading-snug">${esc(message)}</p>`;
    container.appendChild(node);
    setTimeout(() => {
      node.style.transition = 'all 0.4s cubic-bezier(0.16, 1, 0.3, 1)';
      node.style.transform = 'translateX(120%)';
      node.style.opacity = '0';
      setTimeout(() => node.remove(), 420);
    }, 4500);
  }

  function handleApiError(err) {
    const code = err && err.body && err.body.code;
    const detail = (err && err.body && err.body.detail) || 'Something went wrong.';
    if (code === 'INSUFFICIENT_FUNDS') {
      toast('Not enough Coins. Please visit the Treasury to top up.', 'error');
      return;
    }
    if (err && err.status === 403) { toast('Only the team owner, a manager or the captain can do this.', 'error'); return; }
    if (err && err.status === 401) { toast('You need to log in.', 'error'); return; }
    toast(detail, 'error');
  }

  // ── Confirmation modal ────────────────────────────────────────────

  let _confirmDeferred = null;
  let _confirmConfig = {};

  function openConfirm({ title, body, lockNote, teamChoices = [], selectedTeamId = '' }) {
    return new Promise((resolve) => {
      _confirmDeferred = resolve;
      _confirmConfig = { teamChoices };
      document.getElementById('confirm-title').textContent = title || 'Confirm action';
      document.getElementById('confirm-body').textContent = body || '';
      document.getElementById('confirm-lock').textContent = lockNote || '';
      const teamWrap = document.getElementById('confirm-team-wrap');
      const teamSelect = document.getElementById('confirm-team-select');
      if (teamWrap && teamSelect) {
        if (teamChoices.length > 1) {
          fillSelect(teamSelect, teamChoices, { placeholder: '-- Select accepting team --', selectedId: selectedTeamId });
          teamWrap.classList.remove('hidden-spa');
        } else {
          teamSelect.innerHTML = '';
          teamWrap.classList.add('hidden-spa');
        }
      }
      const m = document.getElementById('confirm-modal');
      m.classList.remove('hidden-spa');
    });
  }

  function closeConfirm(result) {
    let value = !!result;
    if (result && (_confirmConfig.teamChoices || []).length > 1) {
      const teamSelect = document.getElementById('confirm-team-select');
      const teamId = teamSelect ? teamSelect.value : '';
      if (!teamId) {
        toast('Select the team that will accept this Showdown.', 'error');
        return;
      }
      value = { confirmed: true, teamId };
    }
    document.getElementById('confirm-modal').classList.add('hidden-spa');
    if (_confirmDeferred) { _confirmDeferred(value); _confirmDeferred = null; }
    _confirmConfig = {};
  }

  // ── Slide-over helpers ────────────────────────────────────────────

  function activeDrawerPanels() {
    return Array.from(document.querySelectorAll('#slide-over-create-clash, #slide-over-create-hitlist'))
      .filter((el) => el instanceof HTMLElement && !el.classList.contains('translate-x-full'));
  }

  function isGuideOpen() {
    const guide = document.getElementById('guide-modal');
    return !!guide && !guide.classList.contains('hidden-spa');
  }

  function lockPageScroll() {
    document.body.classList.add('overflow-hidden');
  }

  function unlockPageScrollIfIdle() {
    if (!activeDrawerPanels().length && !isGuideOpen()) {
      document.body.classList.remove('overflow-hidden');
    }
  }

  function closeGuideModal() {
    const guide = document.getElementById('guide-modal');
    if (guide) guide.classList.add('hidden-spa');
    unlockPageScrollIfIdle();
  }

  function openSlideOver(name, opts = {}) {
    const backdrop = document.getElementById('slide-over-backdrop');
    const panel = document.getElementById(`slide-over-${name}`);
    if (!backdrop || !panel) return;
    if (name === 'create-clash') resetClashForm(opts);
    if (name === 'create-hitlist') resetHitlistForm(opts);
    lockPageScroll();
    backdrop.classList.remove('hidden-spa');
    requestAnimationFrame(() => {
      backdrop.classList.remove('opacity-0');
      panel.classList.remove('translate-x-full');
    });
    const firstInput = panel.querySelector('input:not([type=hidden]), select');
    if (firstInput) setTimeout(() => firstInput.focus(), 250);
  }

  function closeSlideOver(name) {
    const backdrop = document.getElementById('slide-over-backdrop');
    const panel = document.getElementById(`slide-over-${name}`);
    if (!backdrop || !panel) return;
    backdrop.classList.add('opacity-0');
    panel.classList.add('translate-x-full');
    setTimeout(() => {
      if (!activeDrawerPanels().length) backdrop.classList.add('hidden-spa');
      unlockPageScrollIfIdle();
    }, 500);
  }

  // ── Hero / identity hydration ─────────────────────────────────────

  function selectedTeam() {
    const teams = (HUB.all_teams && HUB.all_teams.length) ? HUB.all_teams : (HUB.my_teams || []);
    return teams.find((t) => String(t.id) === String(STATE.operatingTeamId)) || HUB.primary_team || null;
  }

  function canIssueSelectedTeam() {
    const team = selectedTeam();
    if (!team) return false;
    return (HUB.my_teams || []).some((t) => String(t.id) === String(team.id));
  }

  function syncOpenTeamSelects() {
    ['clash-team', 'hitlist-team'].forEach((id) => {
      const el = document.getElementById(id);
      if (!el || !STATE.operatingTeamId) return;
      if (Array.from(el.options).some((opt) => String(opt.value) === String(STATE.operatingTeamId))) {
        el.value = String(STATE.operatingTeamId);
      }
    });
  }

  function setOperatingTeam(teamId) {
    STATE.operatingTeamId = String(teamId || '');
    const team = selectedTeam();
    if (team) HUB.primary_team = team;
    renderHero();
    hydrateLeftColumn();
    renderActionPermissions();
    renderActiveOps();
    renderAllFeeds();
    syncOpenTeamSelects();
    if (!STATE.gameManuallySelected) {
      setGameFilter(defaultGameForSelectedTeam(), { manual: false });
    }
    const hint = document.getElementById('operating-team-hint');
    if (hint) hint.textContent = team ? `${team.name} scopes team-based Showdown, Bounty, and operations. Missions remain solo.` : 'Choose the team context for team-based operations. Missions remain solo.';
  }

  function hydrateTeamSwitcher() {
    const wrap = document.getElementById('operating-team-switcher');
    const select = document.getElementById('operating-team-select');
    const hint = document.getElementById('operating-team-hint');
    const teams = ((HUB.all_teams && HUB.all_teams.length) ? HUB.all_teams : (HUB.my_teams || [])).map((t) => ({
      id: t.id,
      label: `${t.tag ? `${t.name} [${t.tag}]` : t.name}${t.can_issue ? '' : ' - member'}`,
    }));
    if (!wrap || !select || teams.length < 2) return;
    if (!STATE.operatingTeamId && teams[0]) STATE.operatingTeamId = String(teams[0].id);
    fillSelect(select, teams, { selectedId: STATE.operatingTeamId });
    wrap.classList.remove('hidden-spa');
    const team = selectedTeam();
    if (hint) {
      hint.textContent = team
        ? `${team.name || team.label} scopes team-based Showdown, Bounty, and operations. Missions remain solo.`
        : 'Choose the team context for team-based operations. Missions remain solo.';
    }
  }

  function hydrateLeftColumn() {
    const id = HUB.identity || {};
    const team = selectedTeam();
    const wallet = HUB.wallet || {};

    const avatarBox = document.getElementById('ctx-avatar');
    if (avatarBox) {
      if (id.avatar_url) {
        avatarBox.innerHTML = `<img src="${esc(id.avatar_url)}" alt="${esc(id.display_name || '')}" class="w-full h-full object-cover rounded-lg">`;
      } else {
        const initials = String(id.display_name || id.username || '?').trim().slice(0, 2).toUpperCase();
        const fb = document.getElementById('ctx-avatar-fallback');
        if (fb) fb.textContent = initials;
      }
    }
    document.getElementById('ctx-name').textContent = id.name || id.display_name || '—';
    document.getElementById('ctx-role').textContent = id.role_label || 'Player';

    document.getElementById('wallet-type-label').textContent = 'Your wallet';
    document.getElementById('wallet-balance').textContent = (Number(wallet.cached_balance || 0)).toLocaleString();
    document.getElementById('wallet-escrow').textContent = `${Number(wallet.escrow_locked_dc || 0).toLocaleString()} coins`;

    document.getElementById('ctx-stat-1').textContent = '—';
    document.getElementById('ctx-stat-2').textContent = canIssueSelectedTeam() ? 'Captain' : (team ? 'Member' : 'Solo');
  }

  function renderHero() {
    const titleEl = document.getElementById('hero-title');
    const descEl = document.getElementById('hero-desc');
    const actionsEl = document.getElementById('hero-actions');
    const visEl = document.getElementById('hero-visualizer');
    const team = selectedTeam();

    const roleLabel = (r) => ({ OWNER: 'Owner', MANAGER: 'Manager' }[String(r || '').toUpperCase()] || 'Captain');
    visEl.innerHTML = '';
    if (team && canIssueSelectedTeam()) {
      titleEl.textContent = 'Competitive hub';
      descEl.innerHTML = `Playing as <strong class="text-white">${esc(team.name)}</strong> (${esc(roleLabel(team.role))}). Challenge another team to a showdown or post a bounty for others to take on.`;
      actionsEl.innerHTML = `
        <button type="button" data-open-slide="create-clash" class="ch-btn ch-btn--gold">
          <i class="fa-solid fa-bolt" aria-hidden="true"></i> Create showdown
        </button>
        <button type="button" data-open-slide="create-hitlist" class="ch-btn ch-btn--soft">
          <i class="fa-solid fa-crosshairs" aria-hidden="true"></i> Post bounty
        </button>`;
    } else if (HUB.user_state === 'TEAM_MEMBER') {
      titleEl.textContent = 'Competitive hub';
      descEl.innerHTML = `You're on <strong class="text-white">${esc((team && team.name) || 'a team')}</strong>. Only the team owner, a manager or the captain can create showdowns and bounties. You can still play missions on your own.`;
      actionsEl.innerHTML = `
        <button type="button" data-go-tab="missions" class="ch-btn ch-btn--gold">
          <i class="fa-solid fa-scroll" aria-hidden="true"></i> Browse missions
        </button>`;
    } else {
      titleEl.textContent = 'Competitive hub';
      descEl.innerHTML = `Play missions on your own: pick a goal, finish it in your game and earn coins. Join or create a team to take on showdowns and bounties.`;
      actionsEl.innerHTML = `
        <button type="button" data-go-tab="missions" class="ch-btn ch-btn--gold">
          <i class="fa-solid fa-scroll" aria-hidden="true"></i> Browse missions
        </button>
        <a href="/teams/" class="ch-btn ch-btn--soft">
          <i class="fa-solid fa-users" aria-hidden="true"></i> Find a team
        </a>`;
    }
  }

  function renderActionPermissions() {
    const clashBox = document.getElementById('clash-action-container');
    const hitlistBox = document.getElementById('hitlist-action-container');
    const dockCreate = document.getElementById('dock-create-showdown');
    const team = selectedTeam();

    if (canIssueSelectedTeam()) {
      if (dockCreate) {
        dockCreate.removeAttribute('aria-disabled');
        dockCreate.classList.remove('opacity-50', 'cursor-not-allowed');
        dockCreate.title = 'Create a Showdown from your authorized team.';
      }
      clashBox.innerHTML = '';
      hitlistBox.innerHTML = `
        <button type="button" data-open-slide="create-hitlist" class="ch-btn ch-btn--soft">
          <i class="fa-solid fa-crosshairs" aria-hidden="true"></i> Post bounty
        </button>`;
    } else {
      const reason = team ? 'Only the team owner, a manager or the captain can do this.' : 'Join or create a team to take part.';
      if (dockCreate) {
        dockCreate.setAttribute('aria-disabled', 'true');
        dockCreate.classList.add('opacity-50', 'cursor-not-allowed');
        dockCreate.title = reason;
        const sub = dockCreate.querySelector('p:last-child');
        if (sub) sub.textContent = reason;
      }
      const note = team ? 'Captains create showdowns' : 'Showdowns are for teams';
      const bnote = team ? 'Captains post bounties' : 'Bounties are for teams';
      clashBox.innerHTML = `<span class="ch-note" title="${esc(reason)}"><i class="fa-solid fa-lock" aria-hidden="true"></i> ${note}</span>`;
      hitlistBox.innerHTML = `<span class="ch-note" title="${esc(reason)}"><i class="fa-solid fa-lock" aria-hidden="true"></i> ${bnote}</span>`;
    }
  }

  // ── Tab switching ─────────────────────────────────────────────────

  function normalizeTab(name) {
    const key = String(name || '').replace(/^#/, '').trim().toLowerCase();
    return TAB_ALIASES[key] || (['showdown', 'missions', 'bounty', 'dropzone'].includes(key) ? key : 'showdown');
  }

  function switchTab(name, opts = {}) {
    const tab = normalizeTab(name);
    STATE.activeTab = tab;
    document.querySelectorAll('.tab-trigger').forEach((t) => {
      const active = normalizeTab(t.dataset.tab) === tab;
      t.classList.toggle('active', active);
      t.setAttribute('aria-selected', active ? 'true' : 'false');
    });
    document.querySelectorAll('.tab-content').forEach((c) => {
      c.classList.toggle('active', c.id === `tab-content-${tab}`);
    });
    if (opts.updateHash && TAB_HASH[tab]) {
      history.replaceState(null, '', `${window.location.pathname}${window.location.search}#${TAB_HASH[tab]}`);
    }
  }

  function gameList() {
    return HUB.games || [];
  }

  function gameByCode(code) {
    const wanted = String(code || '').toUpperCase();
    return gameList().find((g) => String(g.short_code || '').toUpperCase() === wanted) || null;
  }

  function gameById(id) {
    const wanted = String(id || '');
    return gameList().find((g) => String(g.id) === wanted) || null;
  }

  function defaultGameForSelectedTeam() {
    const team = selectedTeam();
    const teamGame = team && team.game_id ? gameById(team.game_id) : null;
    return teamGame ? String(teamGame.short_code || '').toUpperCase() : (gameList()[0] ? String(gameList()[0].short_code || '').toUpperCase() : 'ALL');
  }

  function smartDefaultGameCode() {
    try {
      const sticky = localStorage.getItem('dc_competitive_game_filter');
      if (sticky === 'ALL' || gameByCode(sticky)) return String(sticky).toUpperCase();
    } catch {}
    const preferred = HUB.preferred_game_id ? gameById(HUB.preferred_game_id) : null;
    if (preferred) return String(preferred.short_code || '').toUpperCase();
    return defaultGameForSelectedTeam();
  }

  function gameIconHtml(game, fallbackCode) {
    const code = fallbackCode || (game && game.short_code) || 'ALL';
    const url = game && (game.icon_url || game.logo_url);
    if (url) return `<img src="${esc(url)}" alt="${esc(code)}" class="h-9 w-9 rounded-xl object-cover border border-white/10 shadow-[0_10px_24px_-18px_rgba(0,229,255,.8)]">`;
    return `<span class="h-9 w-9 rounded-xl border border-white/10 bg-white/[0.06] grid place-items-center text-[10px] font-black uppercase text-white">${esc(code === 'ALL' ? 'All' : code)}</span>`;
  }

  function updateGameSelectorUI() {
    const game = STATE.gameFilter === 'ALL' ? null : gameByCode(STATE.gameFilter);
    const icon = document.getElementById('selected-game-icon');
    const name = document.getElementById('selected-game-name');
    const code = document.getElementById('selected-game-code');
    if (icon) icon.innerHTML = gameIconHtml(game, STATE.gameFilter);
    if (name) name.textContent = game ? (game.name || game.short_code || 'Game') : 'All Games';
    if (code) code.textContent = game ? (game.short_code || 'Game') : 'Global filter';
    document.querySelectorAll('.game-option').forEach((b) => {
      const active = String(b.dataset.gameCode || 'ALL').toUpperCase() === String(STATE.gameFilter || 'ALL').toUpperCase();
      b.classList.toggle('bg-dc-cyan/10', active);
      b.classList.toggle('border-l-2', active);
      b.classList.toggle('border-dc-cyan', active);
      b.classList.toggle('text-white', active);
      b.setAttribute('aria-selected', active ? 'true' : 'false');
    });
  }

  function closeGameSelector() {
    const menu = document.getElementById('game-selector-menu');
    const trigger = document.getElementById('game-selector-trigger');
    if (menu) menu.classList.remove('is-open');
    if (menu) menu.setAttribute('aria-hidden', 'true');
    if (trigger) trigger.setAttribute('aria-expanded', 'false');
  }

  function setGameFilter(code, opts = {}) {
    STATE.gameFilter = code || 'ALL';
    if (opts.manual) STATE.gameManuallySelected = true;
    if (opts.manual) {
      try { localStorage.setItem('dc_competitive_game_filter', String(STATE.gameFilter || 'ALL').toUpperCase()); } catch {}
    }
    updateGameSelectorUI();
    renderAllFeeds();
  }

  function filterByGame(items) {
    if (STATE.gameFilter === 'ALL') return items;
    const selected = String(STATE.gameFilter || '').toUpperCase();
    return items.filter((it) => {
      const code = String(it.game_short_code || (it.template && it.template.game_short_code) || '').toUpperCase();
      return code === selected;
    });
  }

  function filterBySearch(items) {
    const q = (STATE.searchQuery || '').trim().toLowerCase();
    if (!q) return items;
    return items.filter((it) => JSON.stringify(it).toLowerCase().includes(q));
  }

  function applyFilters(items) {
    return filterBySearch(filterByGame(items || []));
  }

  // ── Empty / closure helpers ───────────────────────────────────────

  function closureHtml(item) {
    if (!item || !item.closure_reason) return '';
    const note = item.closure_note || item.closure_reason_display || item.closure_reason;
    const isAmber = /EXPIRED|NO_SHOW|CANCELLED_INSUFFICIENT/i.test(item.closure_reason);
    return `<p class="ch-closed${isAmber ? ' is-warn' : ''}"><span aria-hidden="true"></span>Closed: ${esc(note)}</p>`;
  }

  // Showdowns and bounties need team authority: tell the player how to get in, and offer missions meanwhile.
  function teamGateHtml(mode) {
    const team = selectedTeam();
    const what = mode === 'bounty' ? 'bounties' : 'showdowns';
    const title = team ? `Your captain runs ${what}` : `${what[0].toUpperCase()}${what.slice(1)} are played by teams`;
    const text = team
      ? `Ask the owner, a manager or the captain of ${esc(team.name)} to post or accept one. You play it with your team.`
      : 'Join a team or start your own. Once you lead a team, you can post one or take on another team.';
    const acts = team ? '' : `<div class="ch-gate__acts"><a href="/teams/" class="ch-btn ch-btn--gold">Find a team</a><a href="/teams/create/" class="ch-btn ch-btn--soft">Create a team</a></div>`;
    const missions = (STATE.data.missions || []).slice(0, 3);
    const side = missions.length ? `
      <div class="ch-gate__side">
        <p class="ch-gate__lb">Play solo meanwhile</p>
        <ul>${missions.map((m) => `<li><span>${esc(m.title || 'Mission')}</span>${coinsHtml(m.reward_dc)}</li>`).join('')}</ul>
        <button type="button" data-go-tab="missions" class="ch-link">See all missions</button>
      </div>` : '';
    return `<div class="ch-gate${side ? '' : ' is-single'}"><div class="ch-gate__main"><span class="ch-gate__ic" aria-hidden="true"><i class="fa-solid ${mode === 'bounty' ? 'fa-crosshairs' : 'fa-bolt'}"></i></span><h3>${title}</h3><p>${text}</p>${acts}</div>${side}</div>`;
  }

  function emptyState({ icon, title, sub, ctaText, ctaTab, ctaSlide }) {
    return `
      <div class="ch-empty">
        <span class="ch-empty__ic" aria-hidden="true"><i class="fa-solid ${icon}"></i></span>
        <p class="ch-empty__t">${esc(title)}</p>
        <p class="ch-empty__s">${esc(sub)}</p>
        ${ctaText ? `<button type="button" ${ctaSlide ? `data-open-slide="${esc(ctaSlide)}"` : `data-go-tab="${esc(ctaTab || '')}"`} class="ch-btn ch-btn--gold">${esc(ctaText)}</button>` : ''}
      </div>`;
  }

  // Small game mark for a card: the game's icon, or its short code.
  function cardGameHtml(code) {
    const game = code ? gameByCode(code) : null;
    const url = game && (game.icon_url || game.logo_url);
    const name = game ? (game.name || game.short_code) : (code || '');
    if (!name) return '';
    return `<span class="ch-game">${url ? `<img src="${esc(url)}" alt="" loading="lazy">` : ''}${esc(name)}</span>`;
  }

  function crestHtml(name, logo) {
    const initials = esc(String(name || '?').slice(0, 2).toUpperCase());
    return `<span class="ch-crest">${logo ? `<img src="${esc(logo)}" alt="" data-bounty-logo><span class="hidden">${initials}</span>` : `<span>${initials}</span>`}</span>`;
  }

  function coinsHtml(n) {
    return `<b class="ch-coins"><i class="fa-solid fa-coins" aria-hidden="true"></i>${Number(n || 0).toLocaleString()}</b>`;
  }

  // ── Arena stage: live numbers, the main event and what each mode has open ──
  const REDUCED_MOTION = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function countUp(el, to) {
    if (!el) return;
    to = Math.max(0, Math.round(Number(to) || 0));
    if (REDUCED_MOTION || to === 0) { el.textContent = to.toLocaleString(); return; }
    const t0 = performance.now(), dur = 1100;
    const step = (now) => {
      const k = Math.min(1, (now - t0) / dur), e = 1 - Math.pow(1 - k, 3);
      el.textContent = Math.round(to * e).toLocaleString();
      if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  function stageNumbers() {
    const shows = (STATE.data.showdown || []).filter((c) => c.status === 'OPEN' && !c.closure_reason && Number(c.entry_fee_dc || 0) > 0);
    const bounties = (STATE.data.bounty || []).filter((b) => !!b.is_hitlist && b.is_claimable && !b.closure_reason);
    const missions = (STATE.data.missions || []).filter((m) => !m.closure_reason);
    const lobbies = (STATE.data.dropzone || []).filter((l) => !l.closure_reason && ['OPEN', 'FILLING', 'ANNOUNCED'].includes(String(l.status || '').toUpperCase()));
    const pot = (c) => Number(c.prize_pot_dc || (Number(c.entry_fee_dc || 0) * 2));
    const left = (l) => Number(l.remaining_slots != null ? l.remaining_slots : Math.max(0, Number(l.max_slots || 0) - Number(l.reserved_slots || 0)));
    const byTime = lobbies.slice().sort((a, b) => new Date(a.scheduled_at || 0) - new Date(b.scheduled_at || 0));
    return {
      shows, bounties, missions, lobbies,
      topShow: shows.slice().sort((a, b) => pot(b) - pot(a))[0] || null,
      topBounty: bounties.slice().sort((a, b) => Number(b.reward_amount_dc || 0) - Number(a.reward_amount_dc || 0))[0] || null,
      topMission: missions.slice().sort((a, b) => Number(b.reward_dc || 0) - Number(a.reward_dc || 0))[0] || null,
      nextLobby: byTime[0] || null,
      pot, left,
      stake: shows.reduce((n, c) => n + pot(c), 0) + bounties.reduce((n, b) => n + Number(b.reward_amount_dc || 0), 0),
      slots: lobbies.reduce((n, l) => n + left(l), 0),
    };
  }

  function whenText(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    if (isNaN(d)) return '';
    return d.toLocaleString(undefined, { weekday: 'short', hour: '2-digit', minute: '2-digit' });
  }

  function renderStage() {
    const n = stageNumbers();
    const board = document.getElementById('ch-board');
    if (board) {
      countUp(board.querySelector('[data-count="stake"]'), n.stake);
      countUp(board.querySelector('[data-count="showdowns"]'), n.shows.length);
      countUp(board.querySelector('[data-count="bounties"]'), n.bounties.length);
      countUp(board.querySelector('[data-count="slots"]'), n.slots);
    }
    const stat = (mode, html) => { const el = document.querySelector(`[data-mode-stat="${mode}"]`); if (el) el.innerHTML = html; };
    const c = (v) => `<b>${Number(v || 0).toLocaleString()}</b>`;
    stat('showdown', n.shows.length ? `${c(n.shows.length)} open, top pot ${c(n.pot(n.topShow))} coins` : 'None open yet. A captain can post the first one.');
    stat('missions', n.missions.length ? `${c(n.missions.length)} live, rewards up to ${c(n.topMission.reward_dc)} coins` : 'New missions appear when staff publish them.');
    stat('bounty', n.bounties.length ? `${c(n.bounties.length)} open, top reward ${c(n.topBounty.reward_amount_dc)} coins` : 'No bounties right now.');
    stat('dropzone', n.nextLobby ? `${c(n.slots)} slots left, next drop ${esc(whenText(n.nextLobby.scheduled_at) || 'soon')}` : 'No lobby scheduled yet.');
    renderMainEvent(n);
  }

  function renderMainEvent(n) {
    const box = document.getElementById('ch-main-event');
    if (!box) return;
    let html = '';
    if (n.topShow) {
      const s = n.topShow, g = gameByCode(s.game_short_code);
      const away = s.challenged_team_name || 'Open';
      html = `
        <p class="ch-main__lb"><span class="ch-main__dot" aria-hidden="true"></span>Biggest pot right now</p>
        <div class="ch-main__vs">
          <div class="ch-main__side">${crestHtml(s.challenger_team_tag || s.challenger_team_name, s.challenger_team_logo_url)}<span>${esc(s.challenger_team_name || 'Team')}</span></div>
          <b class="ch-main__x" aria-label="versus">VS</b>
          <div class="ch-main__side${s.challenged_team_name ? '' : ' is-open'}">${s.challenged_team_name ? crestHtml(s.challenged_team_name) : '<span class="ch-crest ch-crest--open"><i class="fa-solid fa-question" aria-hidden="true"></i></span>'}<span>${esc(away === 'Open' ? 'Any team' : away)}</span></div>
        </div>
        <p class="ch-main__pot"><i class="fa-solid fa-coins" aria-hidden="true"></i><b data-main-count>0</b><span>coins in the pot</span></p>
        <p class="ch-main__meta">${esc((g && (g.display_name || g.name)) || s.game_short_code || '')}${s.best_of ? ` &middot; Best of ${esc(s.best_of)}` : ''} &middot; ${Number(s.entry_fee_dc || 0).toLocaleString()} coins each</p>
        <a class="ch-btn ch-btn--gold ch-main__go" href="#showdown" data-stage-go="showdown">See the showdown</a>`;
      box.innerHTML = html; countUp(box.querySelector('[data-main-count]'), n.pot(s)); box.dataset.kind = 'showdown'; return;
    }
    if (n.topBounty) {
      const b = n.topBounty;
      html = `
        <p class="ch-main__lb"><span class="ch-main__dot" aria-hidden="true"></span>Top bounty right now</p>
        <div class="ch-main__vs"><div class="ch-main__side">${crestHtml(b.issuer_team_name, b.issuer_team_logo_url)}<span>${esc(b.issuer_team_name || 'Team')}</span></div></div>
        <p class="ch-main__pot"><i class="fa-solid fa-coins" aria-hidden="true"></i><b data-main-count>0</b><span>coins to whoever beats them</span></p>
        <p class="ch-main__meta">${Number(b.challenger_entry_fee_dc || 0).toLocaleString()} coins to try</p>
        <a class="ch-btn ch-btn--gold ch-main__go" href="#bounty" data-stage-go="bounty">See the bounty</a>`;
      box.innerHTML = html; countUp(box.querySelector('[data-main-count]'), b.reward_amount_dc); box.dataset.kind = 'bounty'; return;
    }
    if (n.nextLobby) {
      const l = n.nextLobby;
      html = `
        <p class="ch-main__lb"><span class="ch-main__dot" aria-hidden="true"></span>Next drop</p>
        <p class="ch-main__title">${esc(l.title || 'Dropzone lobby')}</p>
        <p class="ch-main__pot"><i class="fa-solid fa-parachute-box" aria-hidden="true"></i><b data-main-count>0</b><span>slots left</span></p>
        <p class="ch-main__meta">${esc(whenText(l.scheduled_at))} &middot; ${Number(l.entry_fee_per_slot_dc || 0).toLocaleString()} coins a slot</p>
        <a class="ch-btn ch-btn--gold ch-main__go" href="#dropzone" data-stage-go="dropzone">See the lobby</a>`;
      box.innerHTML = html; countUp(box.querySelector('[data-main-count]'), n.left(l)); box.dataset.kind = 'dropzone'; return;
    }
    if (n.topMission) {
      const m = n.topMission;
      html = `
        <p class="ch-main__lb"><span class="ch-main__dot" aria-hidden="true"></span>Best mission reward</p>
        <p class="ch-main__title">${esc(m.title || 'Mission')}</p>
        <p class="ch-main__pot"><i class="fa-solid fa-coins" aria-hidden="true"></i><b data-main-count>0</b><span>coins when you hit the goal</span></p>
        <a class="ch-btn ch-btn--gold ch-main__go" href="#missions" data-stage-go="missions">See the mission</a>`;
      box.innerHTML = html; countUp(box.querySelector('[data-main-count]'), m.reward_dc); box.dataset.kind = 'missions'; return;
    }
    box.dataset.kind = 'empty';
    box.innerHTML = `
      <p class="ch-main__lb"><span class="ch-main__dot" aria-hidden="true"></span>The arena is quiet</p>
      <p class="ch-main__title">${canIssueSelectedTeam() ? 'Post the first showdown and set the stakes.' : 'Be ready when the first showdown drops.'}</p>
      <p class="ch-main__meta">Showdowns, bounties and lobbies show up here as soon as they open.</p>
      ${canIssueSelectedTeam() ? '<button type="button" class="ch-btn ch-btn--gold ch-main__go" data-open-slide="create-clash">Create showdown</button>' : '<a class="ch-btn ch-btn--soft ch-main__go" href="#missions" data-stage-go="missions">Browse missions</a>'}`;
  }

  document.addEventListener('click', (e) => {
    const go = e.target.closest('[data-stage-go]');
    if (!go) return;
    setTimeout(() => {
      const col = document.getElementById('col-center');
      if (col) col.scrollIntoView({ behavior: REDUCED_MOTION ? 'auto' : 'smooth', block: 'start' });
    }, 60);
  });

  function lockedLabel() {
    return HUB.primary_team ? 'Not available' : 'Team needed';
  }

  // ── Feed renderers ────────────────────────────────────────────────

  function renderClashFeed() {
    const feed = document.getElementById('showdown-feed');
    const list = applyFilters((STATE.data.showdown || []).filter((c) => Number(c.entry_fee_dc || 0) > 0));
    if (!list.length && !canIssueSelectedTeam()) { feed.innerHTML = teamGateHtml('showdown'); return; }
    if (!list.length) {
      feed.innerHTML = emptyState({
        icon: 'fa-bolt',
        title: 'No open showdowns yet',
        sub: canIssueSelectedTeam() ? 'When a team posts a showdown for this game it shows up here. You can post the first one.' : 'When a team posts a showdown for this game it shows up here.',
        ctaText: canIssueSelectedTeam() ? 'Create showdown' : null,
        ctaSlide: canIssueSelectedTeam() ? 'create-clash' : null,
      });
      return;
    }
    feed.innerHTML = list.map((c) => {
      const fee = Number(c.entry_fee_dc || 0);
      const pot = Number(c.prize_pot_dc || (fee * 2));
      const closed = !!c.closure_reason;
      const isHigh = fee >= 1000;
      const canAccept = canIssueSelectedTeam() && !closed && c.status === 'OPEN' && !c.challenged_team_id;
      const opponent = c.challenged_team_name ? `Challenges ${esc(c.challenged_team_name)}` : 'Open to any team';
      return `
        <article class="ch-card ch-card--showdown fade-enter${isHigh ? ' is-high' : ''}">
          <div class="ch-card__who">
            ${crestHtml(c.challenger_team_tag || c.challenger_team_name, c.challenger_team_logo_url)}
            <div class="ch-card__id">
              <h3>${esc(c.challenger_team_name || 'Team')}</h3>
              <p>${cardGameHtml(c.game_short_code)}<span>${opponent}</span></p>
              ${closureHtml(c)}
            </div>
          </div>
          <dl class="ch-card__terms">
            <div><dt>Format</dt><dd>Best of ${Number(c.best_of || 1)}</dd></div>
            <div><dt>Entry</dt><dd>${coinsHtml(fee)}</dd></div>
            <div class="is-pot"><dt>Prize pot</dt><dd>${coinsHtml(pot)}</dd></div>
          </dl>
          <button type="button" ${canAccept ? '' : 'disabled'} data-accept-clash="${esc(c.id)}" data-fee="${fee}" data-challenger-team="${esc(c.challenger_team_id || '')}"
                  class="ch-btn ${canAccept ? 'ch-btn--gold' : 'ch-btn--off'}">${canAccept ? 'Accept' : lockedLabel()}</button>
        </article>`;
    }).join('');
  }

  function renderContractsFeed() {
    const feed = document.getElementById('missions-feed');
    const list = applyFilters(STATE.data.missions);
    if (!list.length) {
      feed.innerHTML = `<div class="col-span-full">${emptyState({ icon: 'fa-scroll', title: 'No missions right now', sub: 'New solo missions appear here when staff publish them. Check back soon.' })}</div>`;
      return;
    }
    feed.innerHTML = list.map((t) => {
      const fee = Number(t.entry_fee_dc || 0);
      const reward = Number(t.reward_dc || 0);
      const missionText = `${t.title || ''} ${t.goal_type_display || ''} ${t.reset_period || ''} ${t.frequency || ''}`.toLowerCase();
      const cadence = missionText.includes('daily') ? 'Daily' : (missionText.includes('weekly') ? 'Weekly' : 'Curated');
      return `
        <article class="ch-card ch-card--mission fade-enter">
          <p class="ch-tags"><span>${esc(cadence)}</span>${t.goal_type_display ? `<span>${esc(t.goal_type_display)}</span>` : ''}${cardGameHtml(t.game_short_code || (t.template && t.template.game_short_code))}</p>
          <h3>${esc(t.title)}</h3>
          ${t.description ? `<p class="ch-card__desc">${esc(t.description)}</p>` : ''}
          <dl class="ch-card__terms">
            <div><dt>Entry</dt><dd>${coinsHtml(fee)}</dd></div>
            <div class="is-pot"><dt>Reward</dt><dd>${coinsHtml(reward)}</dd></div>
          </dl>
          <button type="button" data-enroll-contract="${esc(t.id)}" data-fee="${fee}" class="ch-btn ch-btn--soft">Start mission</button>
        </article>`;
    }).join('');
  }

  function renderHitlistFeed() {
    const feed = document.getElementById('bounty-feed');
    const list = applyFilters((STATE.data.bounty || []).filter((b) => !!b.is_hitlist));
    if (!list.length && !canIssueSelectedTeam()) { feed.innerHTML = teamGateHtml('bounty'); return; }
    if (!list.length) {
      feed.innerHTML = emptyState({
        icon: 'fa-crosshairs',
        title: 'No open bounties',
        sub: 'No bounty matches these filters right now.',
        ctaText: canIssueSelectedTeam() ? 'Post a bounty' : null,
        ctaSlide: canIssueSelectedTeam() ? 'create-hitlist' : null,
      });
      return;
    }
    feed.innerHTML = list.map((b) => {
      const reward = Number(b.reward_amount_dc || 0);
      const entry = Number(b.challenger_entry_fee_dc || 0);
      const closed = !!b.closure_reason;
      const team = selectedTeam();
      const isOwnBounty = team && b.issuer_team_id && String(b.issuer_team_id) === String(team.id);
      const canHunt = canIssueSelectedTeam() && !closed && b.is_claimable && !isOwnBounty;
      const label = canHunt ? 'Claim bounty' : (isOwnBounty ? 'Your bounty' : lockedLabel());
      return `
        <article class="ch-card ch-card--bounty fade-enter">
          <div class="ch-card__who">
            ${crestHtml(b.issuer_team_name, cleanBountyLogoUrl(b.issuer_team_logo_url))}
            <div class="ch-card__id">
              <h3>${esc(b.issuer_team_name || 'Team')}</h3>
              <p>${cardGameHtml(b.game_short_code)}<span>Beat them to claim it</span></p>
            </div>
          </div>
          ${b.title ? `<blockquote class="ch-quote">${esc(b.title)}</blockquote>` : ''}
          ${closureHtml(b)}
          <dl class="ch-card__terms">
            <div><dt>Entry</dt><dd>${coinsHtml(entry)}</dd></div>
            <div class="is-pot"><dt>Reward</dt><dd>${coinsHtml(reward)}</dd></div>
          </dl>
          <button type="button" ${canHunt ? '' : 'disabled'} data-hunt-bounty="${esc(b.id)}" data-fee="${entry}"
                  class="ch-btn ${canHunt ? 'ch-btn--gold' : 'ch-btn--off'}">${label}</button>
        </article>`;
    }).join('');
  }

  function renderRoyaleFeed() {
    const feed = document.getElementById('dropzone-feed');
    const list = applyFilters(STATE.data.dropzone);
    if (!list.length) {
      feed.innerHTML = `<div class="col-span-full">${emptyState({ icon: 'fa-parachute-box', title: 'No lobbies scheduled', sub: 'Battle royale lobbies show up here when they are scheduled. Check back soon.' })}</div>`;
      return;
    }
    feed.innerHTML = list.map((l) => {
      const fee = Number(l.entry_fee_per_slot_dc || 0);
      const max = Number(l.max_slots || 0);
      const taken = Number(l.reserved_slots || 0);
      const remaining = Number(l.remaining_slots || Math.max(0, max - taken));
      const closed = !!l.closure_reason;
      const sched = l.scheduled_at ? new Date(l.scheduled_at) : null;
      const schedText = sched ? sched.toLocaleString(undefined, { weekday: 'short', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '';
      const fillPct = max ? Math.min(100, Math.round((taken / max) * 100)) : 0;
      const lobbyUrl = `/dashboard/competitive/dropzone/lobbies/${esc(l.id)}/`;
      const canReserve = !closed && remaining > 0;
      const urgency = canReserve && remaining <= Math.max(3, Math.ceil(max * 0.12));
      return `
        <article class="ch-card ch-card--drop fade-enter">
          <p class="ch-tags">${cardGameHtml(l.game_short_code)}<span>${esc(l.status_display || l.status || '')}</span>${urgency ? '<span class="is-hot">Filling up</span>' : ''}</p>
          <h3>${esc(l.title)}</h3>
          ${closureHtml(l)}
          ${!closed && schedText ? `<p class="ch-card__when"><i class="fa-regular fa-clock" aria-hidden="true"></i>${esc(schedText)}</p>` : ''}
          <div class="ch-fill" role="img" aria-label="${taken} of ${max} slots taken"><span style="width:${fillPct}%"></span></div>
          <dl class="ch-card__terms">
            <div><dt>Slots</dt><dd>${taken} / ${max}</dd></div>
            <div><dt>Left</dt><dd>${remaining}</dd></div>
            <div class="is-pot"><dt>Entry per slot</dt><dd>${coinsHtml(fee)}</dd></div>
          </dl>
          <div class="ch-card__acts">
            <a href="${lobbyUrl}" class="ch-btn ch-btn--soft">View lobby</a>
            <button type="button" ${canReserve ? '' : 'disabled'} data-reserve-royale="${esc(l.id)}" data-fee="${fee}" class="ch-btn ${canReserve ? 'ch-btn--gold' : 'ch-btn--off'}">Reserve slot</button>
          </div>
        </article>`;
    }).join('');
  }

  function isTeamOp(op) {
    return ['scrim', 'tryout', 'practice', 'vod_review'].includes(String(op.type || ''));
  }

  function isReviewOp(op) {
    const haystack = `${op.status || ''} ${op.next_action_label || ''} ${op.review_state_label || ''}`.toLowerCase();
    return op.is_action_required || /review|dispute|proof|confirmation|rejected|conflict/.test(haystack);
  }

  function isTerminalOp(op) {
    return /SETTLED|COMPLETED|PAID|REJECTED|REFUNDED|VOIDED|CANCELLED|EXPIRED|SIGNED|DECLINED/i.test(op.status || '');
  }

  function hasMatchRoomReady(op) {
    const label = `${op.status || ''} ${op.next_action_label || ''}`.toLowerCase();
    return !!op.match_room_url || /match room|room details|enter/.test(label);
  }

  function operationMatchesSelectedTeam(op) {
    if (!STATE.operatingTeamId) return true;
    if (['mission', 'dropzone'].includes(String(op.type || ''))) return true;
    const team = selectedTeam();
    const selectedName = team && team.name ? String(team.name).toLowerCase() : '';
    const selectedId = String(STATE.operatingTeamId);
    if (op.team_id != null && String(op.team_id) === selectedId) return true;
    if (op.issuer_team_id != null && String(op.issuer_team_id) === selectedId) return true;
    if (op.claiming_team_id != null && String(op.claiming_team_id) === selectedId) return true;
    if (op.challenger_team_id != null && String(op.challenger_team_id) === selectedId) return true;
    if (op.challenged_team_id != null && String(op.challenged_team_id) === selectedId) return true;
    if (selectedName && op.team_name && String(op.team_name).toLowerCase() === selectedName) return true;
    return false;
  }

  function scopedOperations() {
    return (STATE.data.myOperations || []).filter(operationMatchesSelectedTeam);
  }

  function renderCommandMetrics() {
    const operations = scopedOperations();
    const now = Date.now();
    const upcoming = operations.filter((op) => {
      const dt = op.scheduled_at || op.starts_at;
      return dt && new Date(dt).getTime() >= now;
    }).length;
    const review = operations.filter(isReviewOp).length;
    const teamOps = operations.filter(isTeamOp).length;
    const rewards = operations.reduce((sum, op) => sum + Number(op.reward_dc || 0), 0);
    const set = (id, value) => { const el = document.getElementById(id); if (el) el.textContent = value; };
    set('metric-active-ops', operations.length.toLocaleString());
    set('metric-upcoming', upcoming.toLocaleString());
    set('metric-review', review.toLocaleString());
    set('metric-team-ops', teamOps.toLocaleString());
    set('metric-rewards', rewards ? `${rewards.toLocaleString()}` : '0');
    set('ctx-stat-1', operations.length ? operations.length.toLocaleString() : '0');
    renderGuidance();
    renderEcosystemFlow();
    renderTelemetry();
  }

  function guidanceItems() {
    const ops = scopedOperations();
    const reviews = ops.filter(isReviewOp);
    const needsAction = ops.filter((op) => !!op.is_action_required);
    const openShowdowns = (STATE.data.showdown || []).filter((c) => Number(c.entry_fee_dc || 0) > 0 && c.status === 'OPEN');
    const openBounties = (STATE.data.bounty || []).filter((b) => !!b.is_hitlist && b.is_claimable);
    const dropzones = STATE.data.dropzone || [];
    const reservableDropzone = dropzones.find((l) => {
      const max = Number(l.capacity || l.max_slots || 0);
      const taken = Number(l.reserved_count || l.entries_count || 0);
      const status = String(l.status || '').toUpperCase();
      return max > taken && !/SETTLED|CANCELLED|CLOSED|COMPLETED/.test(status);
    });
    const items = [];

    if (needsAction.length) {
      items.push({
        type: 'action',
        icon: 'fa-bolt',
        color: 'text-dc-cyan',
        title: `${needsAction.length} thing${needsAction.length === 1 ? '' : 's'} waiting for you`,
        body: 'A result, proof, match room or offer needs your next step. See Your activity.',
        tab: 'operations',
      });
    }
    if (reviews.length) {
      items.push({
        type: 'review',
        icon: 'fa-shield-halved',
        color: 'text-dc-neon',
        title: 'Something is under review',
        body: 'We are checking proof, a result confirmation or a dispute. You will be told when it is decided.',
        tab: 'review',
      });
    }
    if (!ops.some((op) => op.type === 'showdown')) {
      items.push({
        type: 'showdown',
        icon: 'fa-bolt',
        color: 'text-dc-cyan',
        title: 'No showdown in progress',
        body: canIssueSelectedTeam() ? 'Create one for your team or accept an open showdown.' : 'Only the team owner, a manager or the captain can start a showdown.',
        tab: 'showdown',
      });
    }
    if (canIssueSelectedTeam() && openBounties.length) {
      items.push({
        type: 'bounty',
        icon: 'fa-crosshairs',
        color: 'text-dc-neon',
        title: 'Bounties are open',
        body: 'Your team can take on an open bounty if the rules and entry fee suit you.',
        tab: 'bounty',
      });
    }
    if (reservableDropzone) {
      items.push({
        type: 'dropzone',
        icon: 'fa-map-location-dot',
        color: 'text-dc-gold',
        title: 'Dropzone reservations are open',
        body: `${reservableDropzone.title || 'A lobby'} still has slots available.`,
        tab: 'dropzone',
      });
    }
    if (!HUB.primary_team) {
      items.push({
        type: 'mission',
        icon: 'fa-scroll',
        color: 'text-dc-violet',
        title: 'Play on your own',
        body: 'Missions are the quickest way to compete without a team.',
        tab: 'missions',
      });
    }
    if (!items.length) {
      items.push({
        type: 'ready',
        icon: 'fa-circle-check',
        color: 'text-dc-success',
        title: 'Nothing needs you right now',
        body: openShowdowns.length ? 'There are open showdowns if you want another match.' : 'Browse missions, bounties or Dropzone to start something new.',
        tab: openShowdowns.length ? 'showdown' : 'missions',
      });
    }
    return items.slice(0, 4);
  }

  function renderGuidance() {
    const feed = document.getElementById('guidance-feed');
    const side = document.getElementById('objectives-feed');
    const items = guidanceItems();
    const html = items.map((item) => `
      <button type="button" data-go-tab="${esc(item.tab)}" class="guidance-card ${item.color} text-left p-4 hover:bg-white/[0.045] transition group">
        <div class="flex items-start gap-3">
          <div class="h-9 w-9 rounded-xl border border-white/10 bg-white/[0.04] grid place-items-center shrink-0">
            <i class="fa-solid ${item.icon} text-sm"></i>
          </div>
          <div class="min-w-0">
            <p class="text-sm font-black text-white leading-snug">${esc(item.title)}</p>
            <p class="mt-1 text-[11px] leading-relaxed text-gray-400">${esc(item.body)}</p>
          </div>
          <i class="fa-solid fa-arrow-right text-[10px] text-gray-600 group-hover:text-white ml-auto mt-1"></i>
        </div>
      </button>`).join('');
    if (feed) feed.innerHTML = html;
    if (side) side.innerHTML = items.slice(0, 3).map((item) => `
      <button type="button" data-go-tab="${esc(item.tab)}" class="interactive-lift w-full text-left rounded-2xl border border-white/[0.08] bg-white/[0.03] p-3 hover:bg-white/[0.06] hover:border-white/[0.15] transition">
        <div class="flex items-center gap-3">
          <span class="h-9 w-9 rounded-xl border border-white/10 bg-black/25 grid place-items-center shrink-0"><i class="fa-solid ${item.icon} ${item.color}"></i></span>
          <div class="min-w-0">
            <p class="text-xs font-bold text-white truncate">${esc(item.title)}</p>
            <p class="text-[10px] text-gray-500 truncate">${esc(item.body)}</p>
          </div>
        </div>
      </button>`).join('');
  }

  function renderEcosystemFlow() {
    const el = document.getElementById('ecosystem-flow');
    if (!el) return;
    const flows = [
      { tab: 'showdown', icon: 'fa-bolt', color: 'text-dc-cyan', label: 'Showdown', steps: ['Create', 'Match Room', 'Result', 'Review', 'Settled'] },
      { tab: 'missions', icon: 'fa-scroll', color: 'text-dc-violet', label: 'Missions', steps: ['Start', 'Progress', 'Proof', 'Review', 'Reward'] },
      { tab: 'bounty', icon: 'fa-crosshairs', color: 'text-dc-neon', label: 'Bounty', steps: ['Place', 'Claim', 'Match Room', 'Verify', 'Settle'] },
      { tab: 'dropzone', icon: 'fa-map-location-dot', color: 'text-dc-gold', label: 'Dropzone', steps: ['Reserve', 'Reveal', 'Lobby', 'Scoring', 'Results'] },
    ];
    el.innerHTML = flows.map((flow) => `
      <button type="button" data-go-tab="${esc(flow.tab)}" class="w-full flow-node hover:border-white/20 transition text-left">
        <div class="flex flex-col sm:flex-row sm:items-center gap-3">
          <div class="flex items-center gap-2 w-32 shrink-0">
            <i class="fa-solid ${flow.icon} ${flow.color}"></i>
            <span class="text-xs font-black text-white uppercase tracking-widest">${esc(flow.label)}</span>
          </div>
          <div class="flex-1 grid grid-cols-5 gap-1.5">
            ${flow.steps.map((step, index) => `
              <span class="rounded-lg border border-white/[0.08] bg-white/[0.035] px-2 py-1.5 text-center text-[9px] font-bold uppercase tracking-wider ${index === 0 ? flow.color : 'text-gray-500'}">${esc(step)}</span>
            `).join('')}
          </div>
        </div>
      </button>`).join('');
  }

  function renderTelemetry() {
    const el = document.getElementById('telemetry-list');
    if (!el) return;
    const ops = scopedOperations().slice(0, 6);
    const recent = ops.length ? ops : [
      { type: 'showdown', title: 'Showdown flow ready', next_action_label: 'Open showdowns', status: 'READY' },
      { type: 'mission', title: 'Mission proof/review available', next_action_label: 'Browse Missions', status: 'READY' },
      { type: 'dropzone', title: 'Dropzone lobby browser online', next_action_label: 'View Dropzone', status: 'READY' },
    ];
    el.innerHTML = recent.map((op) => {
      const meta = operationTypeMeta(op.type);
      return `
        <div class="relative pl-5 pb-4 border-l border-white/10 last:pb-0">
          <span class="absolute -left-1.5 top-1 h-3 w-3 rounded-full ${meta.dot} shadow-[0_0_12px_currentColor]"></span>
          <p class="text-xs font-bold text-white">${esc(op.next_action_label || op.status || 'Updated')}</p>
          <p class="text-[11px] text-gray-500 mt-0.5">${esc(op.title || meta.label)}</p>
        </div>`;
    }).join('');
  }

  function operationProgressIndex(op) {
    const label = `${op.status || ''} ${op.next_action_label || ''} ${op.review_state_label || ''}`.toLowerCase();
    if (/settled|completed|signed|accepted|view result|confirmed/.test(label)) return 5;
    if (/review|dispute|proof|confirmation|scoring/.test(label)) return 4;
    if (/match room|scheduled|room details|awaiting results/.test(label)) return 3;
    if (/accepted|reserved|active|track/.test(label)) return 2;
    return 1;
  }

  function operationStatusClass(op) {
    const label = `${op.status || ''} ${op.next_action_label || ''} ${op.review_state_label || ''}`.toLowerCase();
    if (/dispute|conflict/.test(label)) return 'dcx-status-disputed';
    if (/review|proof|confirmation|scoring/.test(label)) return 'dcx-status-review';
    if (/settled|completed|signed|accepted|view result|confirmed/.test(label)) return 'dcx-status-completed';
    if (/refund|void|cancel/.test(label)) return 'dcx-status-refunded';
    if (/fail|reject|not selected|expired/.test(label)) return 'dcx-status-failed';
    if (/match room|room details|ready|live|submit result/.test(label)) return 'dcx-status-live';
    if (/waiting|pending|scheduled|reserved|active|track/.test(label)) return 'dcx-status-waiting';
    return 'dcx-status-ready';
  }

  function renderOperationCard(op, { compact = false } = {}) {
    const typeMeta = operationTypeMeta(op.type);
    const actionUrl = op.next_action_url || op.match_room_url || op.detail_url || '#';
    const opStatus = String(op.status || '').toUpperCase();
    const isPrimarySubmit = op.type === 'showdown' && op.next_action_label === 'Submit Result';
    const canSecondarySubmit = op.type === 'showdown' && !op.match_room_url && ['ACCEPTED', 'SCHEDULED', 'IN_PROGRESS'].includes(opStatus);
    const game = op.game && (op.game.short_code || op.game.name) ? (op.game.short_code || op.game.name) : 'ANY';
    const scheduled = op.scheduled_at || op.starts_at;
    const scheduledText = scheduled ? new Date(scheduled).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '';
    const fee = Number(op.entry_fee_dc || 0);
    const reward = op.reward_dc != null ? `${Number(op.reward_dc || 0).toLocaleString()} coin reward` : (op.reward_summary || '');
    const actionClass = op.is_action_required ? 'text-dc-cyan border-dc-cyan/30 bg-dc-cyan/10' : 'text-gray-300 border-white/10 bg-white/5';
    const detailUrl = op.detail_url || '';
    const showDetailLink = detailUrl && detailUrl !== actionUrl;
    const lobbyDetailUrl = op.lobby_detail_url || '';
    const reviewLabel = op.review_state_label || '';
    const progress = operationProgressIndex(op);
    const pad = compact ? 'padding:10px' : 'padding:14px';
    const titleSize = compact ? 'text-xs' : 'text-sm';
    const actionBtnStyle = op.is_action_required
      ? 'background:rgba(10,132,255,.1); border:1px solid rgba(10,132,255,.25); color:#3FA3FF'
      : 'background:rgba(255,255,255,.03); border:1px solid rgba(255,255,255,.06); color:var(--dc-ink-300)';
    return `
      <div class="rounded-xl transition-all" style="${pad}; border:1px solid rgba(255,255,255,.06); background:rgba(255,255,255,.02)">
        <div class="flex items-start justify-between gap-2 mb-2">
          <div class="min-w-0">
            <div class="flex items-center gap-1.5 mb-1">
              <span class="w-1.5 h-1.5 rounded-full ${typeMeta.dot} ${op.is_action_required ? 'animate-pulse' : ''}"></span>
              <span class="text-[9px] font-bold uppercase tracking-wide ${typeMeta.text}">${typeMeta.label}</span>
            </div>
            <p class="${titleSize} font-bold text-white truncate">${esc(op.title || typeMeta.label)}</p>
          </div>
          <span class="text-[8px] font-bold px-1.5 py-0.5 rounded flex-shrink-0" style="background:rgba(255,255,255,.04); border:1px solid rgba(255,255,255,.06); color:var(--dc-ink-400)">${esc(op.status || 'READY')}</span>
        </div>
        <div class="status-rail ${typeMeta.text} mb-2" aria-hidden="true">
          ${[1, 2, 3, 4, 5].map((i) => `<span class="${i <= progress ? 'is-on' : ''}"></span>`).join('')}
        </div>
        <div class="flex items-center gap-1.5 flex-wrap text-[9px] font-mono mb-2" style="color:var(--dc-ink-500)">
          <span>${esc(game)}</span>
          ${op.team_name ? `<span>·</span><span>${esc(op.team_name)}</span>` : ''}
          ${scheduledText ? `<span>·</span><span>${esc(scheduledText)}</span>` : ''}
          ${fee ? `<span>·</span><span>${fee.toLocaleString()} coins</span>` : ''}
          ${reward ? `<span>·</span><span style="color:var(--dc-gold-400)">${esc(reward)}</span>` : ''}
        </div>
        ${reviewLabel ? `<div class="mb-2 rounded-lg px-2.5 py-1.5 text-[9px] font-bold" style="background:rgba(255,255,255,.03); border:1px solid rgba(255,255,255,.05); color:var(--dc-ink-400)">${esc(reviewLabel)}</div>` : ''}
        ${isPrimarySubmit ? `
          <button type="button" data-submit-showdown-result="${esc(op.id)}" class="flex items-center justify-center gap-1.5 w-full rounded-lg px-3 py-2 text-[10px] font-bold transition-all" style="${actionBtnStyle}">
            <i class="fa-solid fa-flag-checkered text-[9px]"></i> Submit Result
          </button>
        ` : `
          <a href="${esc(actionUrl)}" class="flex items-center justify-center gap-1.5 w-full rounded-lg px-3 py-2 text-[10px] font-bold transition-all" style="${actionBtnStyle}">
            <i class="fa-solid ${op.is_action_required ? 'fa-bolt' : 'fa-arrow-right'} text-[9px]"></i>
            ${esc(op.next_action_label || 'View Details')}
          </a>
        `}
        ${showDetailLink ? `<a href="${esc(detailUrl)}" class="mt-1.5 flex items-center justify-center gap-1.5 w-full rounded-lg px-3 py-1.5 text-[9px] font-bold transition-all" style="background:rgba(255,255,255,.02); border:1px solid rgba(255,255,255,.05); color:var(--dc-ink-300)"><i class="fa-solid fa-list-check text-[8px]"></i> Timeline</a>` : ''}
        ${lobbyDetailUrl ? `<a href="${esc(lobbyDetailUrl)}" class="mt-1.5 flex items-center justify-center gap-1.5 w-full rounded-lg px-3 py-1.5 text-[9px] font-bold transition-all" style="background:rgba(207,167,90,.06); border:1px solid rgba(207,167,90,.12); color:var(--dc-gold-400)"><i class="fa-solid fa-map-location-dot text-[8px]"></i> Lobby</a>` : ''}
        ${canSecondarySubmit ? `<button type="button" data-submit-showdown-result="${esc(op.id)}" class="mt-1.5 flex items-center justify-center gap-1.5 w-full rounded-lg px-3 py-1.5 text-[9px] font-bold transition-all" style="background:rgba(255,255,255,.02); border:1px solid rgba(255,255,255,.05); color:var(--dc-ink-300)"><i class="fa-solid fa-flag-checkered text-[8px]"></i> Submit Result</button>` : ''}
      </div>`;
  }

  function renderActiveOps() {
    const box = document.getElementById('active-ops-container');
    const counter = document.getElementById('ops-count');
    const operations = scopedOperations();
    if (counter) counter.textContent = String(operations.length);
    renderCommandMetrics();
    renderOperationsWorkspace();
    renderReviewWorkspace();
    renderReviewAlert();
    if (!box) return;
    if (!operations.length) {
      box.innerHTML = `<p class="ch-quiet"><strong>Nothing in progress</strong>Showdowns you join, missions you start and slots you reserve show up here.</p>`;
      return;
    }
    const groups = [
      { label: 'Needs action', list: operations.filter((op) => !!op.is_action_required) },
      { label: 'Match Room Ready', list: operations.filter((op) => !op.is_action_required && !isReviewOp(op) && !isTerminalOp(op) && hasMatchRoomReady(op)) },
      { label: 'Waiting', list: operations.filter((op) => !op.is_action_required && !isReviewOp(op) && !isTerminalOp(op) && !hasMatchRoomReady(op)) },
      { label: 'Under Review', list: operations.filter((op) => !op.is_action_required && !isTerminalOp(op) && isReviewOp(op)) },
      { label: 'Completed', list: operations.filter(isTerminalOp).slice(0, 3) },
    ].filter((group) => group.list.length);
    box.innerHTML = groups.map((group) => `
      <div class="rounded-2xl border border-white/[0.055] bg-black/20 p-2.5">
        <div class="mb-2.5 flex items-center justify-between">
          <p class="text-[9px] font-black uppercase tracking-[0.18em] text-gray-400">${esc(group.label)}</p>
          <span class="rounded-full border border-white/10 bg-white/[0.04] px-2 py-0.5 text-[9px] font-mono text-gray-500">${group.list.length}</span>
        </div>
        <div class="space-y-2">${group.list.slice(0, 4).map((op) => renderOperationCard(op, { compact: true })).join('')}</div>
      </div>`).join('');
  }

  function renderReviewAlert() {
    const alert = document.getElementById('review-alert');
    if (!alert) return;
    const reviewOps = scopedOperations().filter(isReviewOp);
    if (!reviewOps.length) {
      alert.classList.add('hidden-spa');
      alert.innerHTML = '';
      return;
    }
    alert.classList.remove('hidden-spa');
    alert.innerHTML = `
      <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div class="flex items-start gap-3">
          <div class="h-10 w-10 rounded-xl border border-dc-neon/25 bg-dc-neon/10 grid place-items-center text-dc-neon shrink-0">
            <i class="fa-solid fa-shield-halved"></i>
          </div>
          <div>
            <p class="text-sm font-black text-white">${reviewOps.length} item${reviewOps.length === 1 ? '' : 's'} under review</p>
            <p class="text-xs text-gray-400 mt-0.5">Proof, result confirmation and dispute progress are listed under Your activity.</p>
          </div>
        </div>
        <a href="/dashboard/competitive/disputes/" class="inline-flex items-center justify-center rounded-xl border border-dc-neon/25 bg-dc-neon/10 px-4 py-2 text-xs font-bold text-dc-neon hover:bg-dc-neon/20">
          Open disputes
        </a>
      </div>`;
  }

  function renderOperationsWorkspace() {
    const box = document.getElementById('operations-workspace');
    if (!box) return;
    const operations = scopedOperations();
    if (!operations.length) {
      box.innerHTML = `<div class="xl:col-span-2">${emptyState({ icon: 'fa-layer-group', title: 'Nothing running yet', sub: 'Start a mission, create a showdown, take on a bounty or reserve a Dropzone slot and it will show up here.' })}</div>`;
      return;
    }
    const groups = [
      { key: 'needs', label: 'Needs action', list: operations.filter((op) => !!op.is_action_required) },
      { key: 'rooms', label: 'Live / Match Room Ready', list: operations.filter((op) => !op.is_action_required && !isReviewOp(op) && !isTerminalOp(op) && hasMatchRoomReady(op)) },
      { key: 'waiting', label: 'Waiting', list: operations.filter((op) => !op.is_action_required && !isReviewOp(op) && !isTerminalOp(op) && !hasMatchRoomReady(op)) },
      { key: 'review', label: 'Under Review', list: operations.filter((op) => !op.is_action_required && !isTerminalOp(op) && isReviewOp(op)) },
      { key: 'closed', label: 'Completed', list: operations.filter(isTerminalOp) },
    ].filter((group) => group.list.length);
    box.innerHTML = groups.map((group) => `
      <div class="xl:col-span-2">
        <div class="flex items-center justify-between mb-3">
          <h3 class="text-[10px] uppercase tracking-[0.24em] font-black text-gray-500">${esc(group.label)}</h3>
          <span class="rounded-full border border-white/10 bg-white/[0.04] px-2 py-0.5 text-[9px] font-mono text-gray-500">${group.list.length}</span>
        </div>
        <div class="grid grid-cols-1 xl:grid-cols-2 gap-4">${group.list.map((op) => renderOperationCard(op)).join('')}</div>
      </div>
    `).join('');
  }

  function renderReviewWorkspace() {
    const box = document.getElementById('review-workspace');
    if (!box) return;
    const reviewOps = scopedOperations().filter(isReviewOp);
    if (!reviewOps.length) {
      box.innerHTML = emptyState({
        icon: 'fa-shield-halved',
        title: 'Nothing waiting for review',
        sub: 'No visible proof, confirmation, or dispute items need your action right now.',
      });
      return;
    }
    box.innerHTML = reviewOps.map((op) => renderOperationCard(op)).join('');
  }

  function operationTypeMeta(type) {
    const map = {
      showdown: { label: 'Showdown', dot: 'bg-dc-cyan', text: 'text-dc-cyan' },
      mission: { label: 'Missions', dot: 'bg-dc-violet', text: 'text-dc-violet' },
      bounty: { label: 'Bounty', dot: 'bg-dc-neon', text: 'text-dc-neon' },
      dropzone: { label: 'Dropzone', dot: 'bg-dc-gold', text: 'text-dc-gold' },
      scrim: { label: 'Scrim', dot: 'bg-emerald-400', text: 'text-emerald-300' },
      tryout: { label: 'Tryout', dot: 'bg-blue-400', text: 'text-blue-300' },
      practice: { label: 'Practice', dot: 'bg-cyan-400', text: 'text-cyan-300' },
      vod_review: { label: 'VOD Review', dot: 'bg-purple-400', text: 'text-purple-300' },
    };
    return map[type] || { label: 'Operation', dot: 'bg-gray-500', text: 'text-gray-400' };
  }

  function renderAllFeeds() {
    renderClashFeed();
    renderContractsFeed();
    renderHitlistFeed();
    renderRoyaleFeed();
  }

  // ── Data fetchers ─────────────────────────────────────────────────

  async function loadClashes() {
    try { STATE.data.showdown = await jsonFetch(API.challengesList); }
    catch { STATE.data.showdown = []; }
    STATE.loaded.showdown = true;
    renderClashFeed();
  }
  async function loadContracts() {
    try { STATE.data.missions = await jsonFetch(API.contractsList); }
    catch { STATE.data.missions = []; }
    STATE.loaded.missions = true;
    renderContractsFeed();
  }
  async function loadHitlist() {
    try { STATE.data.bounty = await jsonFetch(API.bountiesList); }
    catch { STATE.data.bounty = []; }
    STATE.loaded.bounty = true;
    renderHitlistFeed();
  }
  async function loadRoyale() {
    try { STATE.data.dropzone = await jsonFetch(API.royaleList); }
    catch { STATE.data.dropzone = []; }
    STATE.loaded.dropzone = true;
    renderRoyaleFeed();
  }
  async function loadMyOperations() {
    try {
      const body = await jsonFetch(API.myOperations);
      STATE.data.myOperations = Array.isArray(body) ? body : (body.results || []);
    }
    catch { STATE.data.myOperations = []; }
    STATE.loaded.myOperations = true;
    renderActiveOps();
  }

  // ── Action handlers ───────────────────────────────────────────────

  async function onAcceptClash(id, fee, challengerTeamId) {
    const choices = authorityTeamOptions(challengerTeamId);
    if (!choices.length) {
      toast('No eligible managed team can accept this Showdown.', 'error');
      return;
    }
    const ok = await openConfirm({
      title: 'Accept this showdown?',
      body: 'Your team\'s entry is held when you accept. The winner gets the pot once the result is confirmed.',
      lockNote: `${Number(fee).toLocaleString()} coins will be held until this is settled.`,
      teamChoices: choices,
      selectedTeamId: choices.some((team) => String(team.id) === String(STATE.operatingTeamId)) ? STATE.operatingTeamId : (choices.length === 1 ? choices[0].id : ''),
    });
    if (!ok) return;
    const acceptingTeamId = choices.length === 1 ? choices[0].id : ok.teamId;
    if (!acceptingTeamId) {
      toast('Select an accepting team before confirming.', 'error');
      return;
    }
    try {
      const updated = await jsonFetch(API.challengeAccept(id), {
        method: 'POST',
        body: JSON.stringify({ accepting_team_id: Number(acceptingTeamId) }),
      });
      toast(`Locked ${Number(fee).toLocaleString()} coins. The pot is now ${Number(updated.prize_pot_dc || 0).toLocaleString()} coins and your match room is ready.`, 'success');
      await loadClashes();
      await loadMyOperations();
    } catch (err) { handleApiError(err); }
  }

  async function onHuntBounty(id, fee) {
    const team = selectedTeam();
    if (!team) { toast('You need a team to claim Bounties.', 'error'); return; }
    const ok = await openConfirm({
      title: 'Claim this bounty?',
      body: `${team.name} plays the team that posted it. Your entry is held until the result is checked.`,
      lockNote: `${Number(fee).toLocaleString()} coins will be held until this is settled.`,
    });
    if (!ok) return;
    try {
      await jsonFetch(API.bountyClaim(id), {
        method: 'POST',
        body: JSON.stringify({ claiming_team_id: team.id }),
      });
      toast('Bounty claim submitted. Match room spawning.', 'success');
      await loadHitlist();
      await loadMyOperations();
    } catch (err) { handleApiError(err); }
  }

  async function onReserveRoyale(id, fee) {
    const ok = await openConfirm({
      title: 'Reserve a Dropzone slot?',
      body: 'Your entry is held for the lobby. Room details appear before the start. Cancel before the start for a refund.',
      lockNote: `${Number(fee).toLocaleString()} coins will be held as your entry.`,
    });
    if (!ok) return;
    try {
      await jsonFetch(API.royaleReserve(id), { method: 'POST', body: '{}' });
      toast('Slot reserved. See you at match time.', 'success');
      await loadRoyale();
      await loadMyOperations();
    } catch (err) { handleApiError(err); }
  }

  async function onEnrollContract(id, fee) {
    const ok = await openConfirm({
      title: 'Start this mission?',
      body: 'The entry is held until the mission ends. Reach the goal before the deadline to earn the reward.',
      lockNote: `${Number(fee).toLocaleString()} coins will be held until this is settled.`,
    });
    if (!ok) return;
    try {
      await jsonFetch(API.contractsEnroll(id), { method: 'POST', body: '{}' });
      toast('Enrolled. Goal active.', 'success');
      await loadMyOperations();
    } catch (err) { handleApiError(err); }
  }

  function openResultModal(op) {
    STATE.resultOperation = op;
    const modal = document.getElementById('showdown-result-modal');
    if (!modal) return;
    document.getElementById('result-showdown-title').textContent = op.title || 'Showdown Result';
    const challenger = op.challenger_team_name || 'Challenger';
    const challenged = op.challenged_team_name || 'Opponent';
    const resultSel = document.getElementById('showdown-result-result');
    resultSel.innerHTML = `
      <option value="">-- Select result --</option>
      <option value="CHALLENGER_WIN">${esc(challenger)} won</option>
      <option value="CHALLENGED_WIN">${esc(challenged)} won</option>
      <option value="DRAW">Draw</option>`;
    document.getElementById('showdown-result-challenger-label').textContent = challenger;
    document.getElementById('showdown-result-challenged-label').textContent = challenged;
    document.getElementById('showdown-result-challenger-score').value = '';
    document.getElementById('showdown-result-challenged-score').value = '';
    document.getElementById('showdown-result-evidence').value = '';
    showFormError('showdown-result', '');
    modal.classList.remove('hidden-spa');
  }

  function closeResultModal() {
    const modal = document.getElementById('showdown-result-modal');
    if (modal) modal.classList.add('hidden-spa');
    STATE.resultOperation = null;
  }

  async function onSubmitShowdownResult(e) {
    e.preventDefault();
    const op = STATE.resultOperation;
    if (!op) return;
    showFormError('showdown-result', '');

    const resultEl = document.getElementById('showdown-result-result');
    const challengerScoreEl = document.getElementById('showdown-result-challenger-score');
    const challengedScoreEl = document.getElementById('showdown-result-challenged-score');
    const evidenceEl = document.getElementById('showdown-result-evidence');

    const result = resultEl.value;
    const challengerScore = challengerScoreEl.value === '' ? null : Number(challengerScoreEl.value);
    const challengedScore = challengedScoreEl.value === '' ? null : Number(challengedScoreEl.value);
    const evidenceUrl = (evidenceEl.value || '').trim();

    if (!result) return showFormError('showdown-result', 'Select the result.');
    if (challengerScore == null || challengedScore == null || Number.isNaN(challengerScore) || Number.isNaN(challengedScore)) {
      return showFormError('showdown-result', 'Enter both team scores.');
    }

    try {
      await jsonFetch(API.challengeResult(op.id), {
        method: 'POST',
        body: JSON.stringify({
          submitting_team_id: op.team_id || undefined,
          result,
          score_details: {
            challenger: challengerScore,
            challenged: challengedScore,
          },
          evidence_url: evidenceUrl,
        }),
      });
      toast('Showdown result submitted.', 'success');
      closeResultModal();
      await loadClashes();
      await loadMyOperations();
    } catch (err) {
      handleApiError(err);
      const detail = err && err.body && err.body.detail;
      showFormError('showdown-result', detail || 'Could not submit result.');
    }
  }

  // ── Create-clash form ─────────────────────────────────────────────

  function fillSelect(el, options, { placeholder, selectedId } = {}) {
    if (!el) return;
    const parts = [];
    if (placeholder !== undefined) parts.push(`<option value="">${esc(placeholder)}</option>`);
    options.forEach((opt) => {
      const sel = String(opt.id) === String(selectedId) ? ' selected' : '';
      parts.push(`<option value="${esc(opt.id)}"${sel}>${esc(opt.label)}</option>`);
    });
    el.innerHTML = parts.join('');
  }

  function teamOptions() {
    return (HUB.my_teams || []).map((t) => ({
      id: t.id,
      label: t.tag ? `${t.name} [${t.tag}]` : t.name,
    }));
  }

  function authorityTeamOptions(excludeTeamId = '') {
    const excluded = String(excludeTeamId || '');
    return (HUB.my_teams || [])
      .filter((t) => !excluded || String(t.id) !== excluded)
      .sort((a, b) => {
        if (String(a.id) === String(STATE.operatingTeamId)) return -1;
        if (String(b.id) === String(STATE.operatingTeamId)) return 1;
        return 0;
      })
      .map((t) => ({
        id: t.id,
        label: t.tag ? `${t.name} [${t.tag}]` : t.name,
      }));
  }
  function gameOptions() {
    return (HUB.games || []).map((g) => ({
      id: g.id,
      label: g.short_code ? `${g.name} (${g.short_code})` : g.name,
    }));
  }

  function showFormError(name, message) {
    const el = document.getElementById(`${name}-form-error`);
    if (!el) return;
    el.textContent = message || '';
    el.classList.toggle('hidden', !message);
  }

  function setSubmitting(buttonId, busy, busyLabel) {
    const btn = document.getElementById(buttonId);
    if (!btn) return;
    btn.disabled = !!busy;
    const label = btn.querySelector('.submit-label');
    if (!label) return;
    if (busy) {
      btn.dataset.originalLabel = label.innerHTML;
      label.textContent = busyLabel || 'Working…';
    } else if (btn.dataset.originalLabel) {
      label.innerHTML = btn.dataset.originalLabel;
      delete btn.dataset.originalLabel;
    }
  }

  function updateClashPot() {
    const v = Number(document.getElementById('clash-fee').value || 0);
    document.getElementById('clash-pot-display').innerHTML = `<i class="fa-solid fa-coins text-sm mr-1"></i>${(v * 2).toLocaleString()}`;
    const amt = document.getElementById('submit-btn-amt');
    if (amt) amt.textContent = v.toLocaleString();
  }

  function resetClashForm({ opponentId = '', opponentName = '' } = {}) {
    const myTeams = teamOptions();
    fillSelect(document.getElementById('clash-team'), myTeams, {
      placeholder: myTeams.length ? '— Select your team —' : 'No authority team found',
    });
    fillSelect(document.getElementById('clash-game'), gameOptions(), { placeholder: 'Choose a game' });

    const oppSel = document.getElementById('clash-opponent');
    const oppHint = document.getElementById('clash-opponent-hint');
    if (opponentId) {
      const label = opponentName || `Team #${opponentId}`;
      oppSel.innerHTML = `<option value="${esc(opponentId)}" selected>${esc(label)}</option>`;
      oppSel.disabled = true;
      if (oppHint) oppHint.textContent = `Pre-filled from ${label}. Direct challenge.`;
    } else {
      oppSel.disabled = false;
      oppSel.innerHTML = '<option value="">Open challenge: any team can accept</option>';
      if (oppHint) oppHint.textContent = 'Leave it open and any team can accept.';
    }

    document.getElementById('form-create-clash').reset();
    if (opponentId) oppSel.value = String(opponentId);
    document.getElementById('clash-format').value = '3';
    document.getElementById('clash-fee').value = '300';
    document.getElementById('clash-title').value = '';
    const selectedId = STATE.operatingTeamId && myTeams.some((t) => String(t.id) === String(STATE.operatingTeamId)) ? STATE.operatingTeamId : '';
    if (selectedId) document.getElementById('clash-team').value = String(selectedId);
    else if (myTeams.length === 1) document.getElementById('clash-team').value = String(myTeams[0].id);
    document.getElementById('so-acting-as').textContent = `Acting as: ${HUB.primary_team ? HUB.primary_team.name : '—'}`;
    document.getElementById('so-wallet-bal').textContent = `Balance: ${Number((HUB.wallet || {}).cached_balance || 0).toLocaleString()} coins`;
    showFormError('clash', '');
    updateClashPot();
  }

  async function onSubmitClash(e) {
    e.preventDefault();
    showFormError('clash', '');
    const teamSel = document.getElementById('clash-team');
    const oppSel = document.getElementById('clash-opponent');
    const gameSel = document.getElementById('clash-game');
    const titleEl = document.getElementById('clash-title');
    const feeEl = document.getElementById('clash-fee');
    const bestOf = Number(document.getElementById('clash-format').value || 3);

    [teamSel, oppSel, gameSel, titleEl, feeEl].forEach((el) => el && el.classList.remove('is-invalid'));

    const teamId = teamSel.value;
    const oppId = oppSel.value;
    const gameId = gameSel.value;
    const title = (titleEl.value || '').trim();
    const fee = Number(feeEl.value || 0);

    if (!teamId)        { teamSel.classList.add('is-invalid');  return showFormError('clash', 'Select your team.'); }
    if (!gameId)        { gameSel.classList.add('is-invalid');  return showFormError('clash', 'Select a game.'); }
    if (!title)         { titleEl.classList.add('is-invalid');  return showFormError('clash', 'Give the Showdown a title.'); }
    if (!fee || fee < 1){ feeEl.classList.add('is-invalid');    return showFormError('clash', 'The entry must be at least 1 coin.'); }
    if (fee > 1000)     { feeEl.classList.add('is-invalid');    return showFormError('clash', 'The entry can be at most 1,000 coins.'); }

    const ok = await openConfirm({
      title: 'Create this showdown?',
      body: 'Your entry is held now. The other team matches it when they accept. You get it back if it is declined, cancelled or expires.',
      lockNote: `${fee.toLocaleString()} coins will be held until this is settled.`,
    });
    if (!ok) return;

    const payload = {
      challenger_team_id: Number(teamId),
      challenged_team_id: oppId ? Number(oppId) : null,
      game_id: Number(gameId),
      title,
      challenge_type: oppId ? 'DIRECT' : 'OPEN',
      best_of: bestOf,
      entry_fee_dc: fee,
      is_public: true,
    };

    try {
      setSubmitting('clash-submit', true, 'Locking…');
      await jsonFetch(API.challengeCreate, { method: 'POST', body: JSON.stringify(payload) });
      toast(`Showdown created. ${fee.toLocaleString()} coins are held until it is settled.`, 'success');
      closeSlideOver('create-clash');
      await loadClashes();
      await loadMyOperations();
    } catch (err) {
      const code = err && err.body && err.body.code;
      if (code === 'INSUFFICIENT_FUNDS') showFormError('clash', err.body.detail || 'Not enough Coins.');
      handleApiError(err);
    } finally {
      setSubmitting('clash-submit', false);
    }
  }

  // ── Create-hitlist form ───────────────────────────────────────────

  function resetHitlistForm() {
    const myTeams = teamOptions();
    fillSelect(document.getElementById('hitlist-team'), myTeams, {
      placeholder: myTeams.length ? '— Select your team —' : 'No authority team found',
    });
    fillSelect(document.getElementById('hitlist-game'), gameOptions(), { placeholder: 'Choose a game' });
    document.getElementById('form-create-hitlist').reset();
    document.getElementById('hitlist-reward').value = '1000';
    document.getElementById('hitlist-entry').value = '200';
    const selectedId = STATE.operatingTeamId && myTeams.some((t) => String(t.id) === String(STATE.operatingTeamId)) ? STATE.operatingTeamId : '';
    if (selectedId) document.getElementById('hitlist-team').value = String(selectedId);
    else if (myTeams.length === 1) document.getElementById('hitlist-team').value = String(myTeams[0].id);
    showFormError('hitlist', '');
  }

  async function onSubmitHitlist(e) {
    e.preventDefault();
    showFormError('hitlist', '');
    const teamSel = document.getElementById('hitlist-team');
    const gameSel = document.getElementById('hitlist-game');
    const titleEl = document.getElementById('hitlist-title');
    const rewardEl = document.getElementById('hitlist-reward');
    const entryEl = document.getElementById('hitlist-entry');
    [teamSel, gameSel, titleEl, rewardEl, entryEl].forEach((el) => el && el.classList.remove('is-invalid'));

    const teamId = teamSel.value;
    const gameId = gameSel.value;
    const title = (titleEl.value || '').trim();
    const reward = Number(rewardEl.value || 0);
    const entry = Number(entryEl.value || 0);

    if (!teamId)     { teamSel.classList.add('is-invalid');   return showFormError('hitlist', 'Select your team.'); }
    if (!gameId)     { gameSel.classList.add('is-invalid');   return showFormError('hitlist', 'Select a game.'); }
    if (!title)      { titleEl.classList.add('is-invalid');   return showFormError('hitlist', 'Give the bounty a headline.'); }
    if (reward < 1)  { rewardEl.classList.add('is-invalid');  return showFormError('hitlist', 'The reward must be at least 1 coin.'); }
    if (entry < 1)   { entryEl.classList.add('is-invalid');   return showFormError('hitlist', 'The entry must be at least 1 coin.'); }
    if (entry > 1000){ entryEl.classList.add('is-invalid');   return showFormError('hitlist', 'The entry fee can be at most 1,000 coins.'); }

    const ok = await openConfirm({
      title: 'Post this bounty?',
      body: 'Your team posts this bounty for other teams to claim. The reward is held now.',
      lockNote: `${reward.toLocaleString()} coins will be held until this is settled.`,
    });
    if (!ok) return;

    const payload = {
      issuer_team_id: Number(teamId),
      game_id: Number(gameId),
      title,
      bounty_type: 'BEAT_US',
      reward_type: 'CP',
      reward_amount_dc: reward,
      challenger_entry_fee_dc: entry,
      max_claims: 1,
      is_hitlist: true,
      is_public: true,
    };

    try {
      setSubmitting('hitlist-submit', true, 'Locking…');
      await jsonFetch(API.bountyCreate, { method: 'POST', body: JSON.stringify(payload) });
      toast(`Bounty posted. ${reward.toLocaleString()} coins are held until it is settled.`, 'success');
      closeSlideOver('create-hitlist');
      await loadHitlist();
      await loadMyOperations();
    } catch (err) {
      const code = err && err.body && err.body.code;
      if (code === 'INSUFFICIENT_FUNDS') showFormError('hitlist', err.body.detail || 'Not enough Coins.');
      handleApiError(err);
    } finally {
      setSubmitting('hitlist-submit', false);
    }
  }

  // ── URL prefill ───────────────────────────────────────────────────

  function applyUrlPrefill() {
    let params;
    try { params = new URLSearchParams(window.location.search); } catch { return; }
    const teamId = params.get('target_team_id') || params.get('challenge_team_id');
    const teamName = params.get('target_team_name') || params.get('challenge_team_name') || '';
    if (teamId) STATE.targetOpponent = { opponentId: teamId, opponentName: teamName };
    const banner = document.getElementById('target-context-banner');
    if (teamId && banner) {
      banner.classList.remove('hidden-spa');
      banner.innerHTML = `
        <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
          <span><strong class="text-white">Challenging ${esc(teamName || `Team #${teamId}`)}</strong> through Showdown. Select your operating team, then create the match.</span>
          <button type="button" data-open-slide="create-clash" class="inline-flex items-center justify-center rounded-xl border border-dc-cyan/30 bg-dc-cyan/10 px-3 py-2 text-[10px] font-black uppercase tracking-widest text-dc-cyan hover:bg-dc-cyan hover:text-black">Create Showdown</button>
        </div>`;
    }
    if (teamId && canIssueSelectedTeam()) {
      switchTab('showdown', { updateHash: true });
      openSlideOver('create-clash', { opponentId: teamId, opponentName: teamName });
      return;
    }
    const action = (params.get('action') || '').toLowerCase();
    if (['create-clash', 'create-showdown', 'showdown'].includes(action) && canIssueSelectedTeam()) { switchTab('showdown', { updateHash: true }); openSlideOver('create-clash'); }
    if (['create-hitlist', 'create-bounty', 'bounty'].includes(action) && canIssueSelectedTeam()) { switchTab('bounty', { updateHash: true }); openSlideOver('create-hitlist'); }
  }

  // ── Event binding ─────────────────────────────────────────────────

  function bindEvents() {
    document.addEventListener('error', (e) => {
      const img = e.target;
      if (!(img instanceof HTMLImageElement) || !img.matches('[data-bounty-logo]')) return;
      const mark = img.closest('.bounty-team-mark');
      const fallback = img.nextElementSibling;
      img.classList.add('hidden');
      if (fallback) fallback.classList.remove('hidden');
      if (mark) {
        mark.classList.add('is-fallback');
        mark.dataset.hasLogo = 'false';
      }
    }, true);

    // Tab triggers (delegated)
    document.getElementById('tab-triggers').addEventListener('click', (e) => {
      const btn = e.target.closest('[data-tab]');
      if (btn) switchTab(btn.dataset.tab, { updateHash: true });
    });

    // Game selector
    const gameTrigger = document.getElementById('game-selector-trigger');
    const gameMenu = document.getElementById('game-selector-menu');
    if (gameTrigger && gameMenu) {
      gameTrigger.addEventListener('click', (e) => {
        e.stopPropagation();
        const isOpen = gameMenu.classList.toggle('is-open');
        gameMenu.setAttribute('aria-hidden', isOpen ? 'false' : 'true');
        gameTrigger.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
      });
    }

    // Search
    const search = document.getElementById('global-search');
    if (search) {
      search.addEventListener('input', (e) => {
        STATE.searchQuery = e.target.value;
        renderAllFeeds();
      });
    }

    const teamSwitcher = document.getElementById('operating-team-select');
    if (teamSwitcher) {
      teamSwitcher.addEventListener('change', (e) => setOperatingTeam(e.target.value));
    }

    // Global delegated clicks for: open/close slide, go-tab, accept/hunt/reserve/enroll
    document.body.addEventListener('click', (e) => {
      const target = e.target;
      if (!(target instanceof Element)) return;

      const gameOption = target.closest('.game-option');
      if (gameOption) {
        setGameFilter(String(gameOption.dataset.gameCode || 'ALL').toUpperCase(), { manual: true });
        closeGameSelector();
        return;
      }

      const openSlide = target.closest('[data-open-slide]');
      if (openSlide) {
        const slide = openSlide.dataset.openSlide;
        if ((slide === 'create-clash' || slide === 'create-hitlist') && !canIssueSelectedTeam()) {
          toast(selectedTeam() ? 'Captain or manager authority is required.' : 'Join or create a team before starting team reward operations.', 'error');
          return;
        }
        const opts = slide === 'create-clash' && STATE.targetOpponent ? STATE.targetOpponent : {};
        openSlideOver(slide, opts);
        return;
      }

      const openGuide = target.closest('[data-open-guide]');
      if (openGuide) {
        const guide = document.getElementById('guide-modal');
        if (guide) {
          guide.classList.remove('hidden-spa');
          lockPageScroll();
        }
        return;
      }

      const closeGuide = target.closest('[data-close-guide]');
      if (closeGuide) {
        closeGuideModal();
        return;
      }

      const guideMode = target.closest('[data-guide-mode]');
      if (guideMode) {
        const mode = guideMode.dataset.guideMode || 'showdown';
        document.querySelectorAll('[data-guide-mode]').forEach((btn) => {
          btn.classList.toggle('is-active', btn === guideMode);
        });
        document.querySelectorAll('[data-guide-panel]').forEach((panel) => {
          panel.classList.toggle('is-active', panel.dataset.guidePanel === mode);
        });
        return;
      }

      const closeSlide = target.closest('[data-close-slide]');
      if (closeSlide) { closeSlideOver(closeSlide.dataset.closeSlide); return; }

      const goTab = target.closest('[data-go-tab]');
      if (goTab && goTab.dataset.goTab) { switchTab(goTab.dataset.goTab, { updateHash: true }); return; }

      const accept = target.closest('[data-accept-clash]');
      if (accept && !accept.disabled) { onAcceptClash(accept.dataset.acceptClash, accept.dataset.fee, accept.dataset.challengerTeam); return; }

      const hunt = target.closest('[data-hunt-bounty]');
      if (hunt && !hunt.disabled) { onHuntBounty(hunt.dataset.huntBounty, hunt.dataset.fee); return; }

      const reserve = target.closest('[data-reserve-royale]');
      if (reserve && !reserve.disabled) { onReserveRoyale(reserve.dataset.reserveRoyale, reserve.dataset.fee); return; }

      const enroll = target.closest('[data-enroll-contract]');
      if (enroll) { onEnrollContract(enroll.dataset.enrollContract, enroll.dataset.fee); return; }

      const resultBtn = target.closest('[data-submit-showdown-result]');
      if (resultBtn) {
        const op = scopedOperations().find((item) => item.id === resultBtn.dataset.submitShowdownResult);
        if (op && op.match_room_url) { window.location.href = op.match_room_url; return; }
        if (op) openResultModal(op);
        return;
      }

      const closeResult = target.closest('[data-close-result-modal]');
      if (closeResult) { closeResultModal(); return; }

      const cancelConfirm = target.closest('[data-cancel-confirm]');
      if (cancelConfirm) { closeConfirm(false); return; }
    });

    document.addEventListener('click', (e) => {
      const target = e.target;
      if (target instanceof Element && target.closest('#game-selector')) return;
      closeGameSelector();
    });

    // Backdrop click to close slide
    const backdrop = document.getElementById('slide-over-backdrop');
    if (backdrop) {
      backdrop.addEventListener('click', () => {
        closeSlideOver('create-clash');
        closeSlideOver('create-hitlist');
      });
    }

    const guideModal = document.getElementById('guide-modal');
    if (guideModal) {
      guideModal.addEventListener('click', (e) => {
        if (e.target === guideModal) {
          closeGuideModal();
        }
      });
    }

    // Confirm modal
    document.getElementById('confirm-go').addEventListener('click', () => closeConfirm(true));
    document.getElementById('confirm-modal').addEventListener('click', (e) => {
      if (e.target.id === 'confirm-modal') closeConfirm(false);
    });

    // ESC
    document.addEventListener('keydown', (e) => {
      if (e.key !== 'Escape') return;
      if (_confirmDeferred) { closeConfirm(false); return; }
      if (STATE.resultOperation) { closeResultModal(); return; }
      if (isGuideOpen()) { closeGuideModal(); return; }
      closeSlideOver('create-clash');
      closeSlideOver('create-hitlist');
    });

    // Forms
    const clashForm = document.getElementById('form-create-clash');
    if (clashForm) clashForm.addEventListener('submit', onSubmitClash);
    const hitForm = document.getElementById('form-create-hitlist');
    if (hitForm) hitForm.addEventListener('submit', onSubmitHitlist);
    const resultForm = document.getElementById('form-showdown-result');
    if (resultForm) resultForm.addEventListener('submit', onSubmitShowdownResult);

    // Live pot calc
    const fee = document.getElementById('clash-fee');
    if (fee) fee.addEventListener('input', updateClashPot);
  }

  // ── Init ──────────────────────────────────────────────────────────

  function init() {
    document.body.classList.remove('overflow-hidden');
    hydrateTeamSwitcher();
    setGameFilter(smartDefaultGameCode(), { manual: false });
    hydrateLeftColumn();
    renderHero();
    renderActionPermissions();
    bindEvents();
    switchTab(window.location.hash ? window.location.hash.slice(1) : 'showdown');
    window.addEventListener('hashchange', () => switchTab(window.location.hash.slice(1) || 'showdown'));
    // Fetch all in parallel
    Promise.all([loadClashes(), loadContracts(), loadHitlist(), loadRoyale(), loadMyOperations()])
      .then(() => { renderGuidance(); renderEcosystemFlow(); renderTelemetry(); renderStage(); applyUrlPrefill(); });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
