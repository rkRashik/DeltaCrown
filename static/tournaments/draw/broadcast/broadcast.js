/* OwnLobby Live Draw Spectator Engine — English-only, single-screen 2x2 mobile board,
 * dramatic multi-phase broadcast ceremony (intro -> avatar roulette + tick SFX -> lock-in suspense -> group slam).
 */
(function () {
  'use strict';

  const root = document.getElementById('bc-root');
  if (!root) return;

  const TOURNAMENT_ID = Number(root.dataset.tournamentId);
  const TOURNAMENT_NAME = root.dataset.tournamentName || 'Live Draw';
  const START_ISO = root.dataset.startIso || '';
  const ownRegs = new Set(JSON.parse(root.dataset.ownRegs || '[]').map(String));

  const params = new URLSearchParams(window.location.search);
  const isCleanFeed = params.get('broadcast') === '1';
  const isEmbed = params.get('embed') === '1';
  const previewScene = params.get('preview') === '1' ? (params.get('scene') || '') : '';
  const chromaParam = isCleanFeed ? params.get('chroma') : null;
  if (isCleanFeed) root.classList.add('bc--clean');
  if (isEmbed) root.classList.add('bc--embed');
  else root.classList.add('bc--direct');
  if (chromaParam === 'green' || chromaParam === 'true') {
    document.documentElement.style.background = '#00b140';
    document.body.style.background = '#00b140';
    root.style.background = '#00b140';
  } else if (chromaParam === 'magenta' || chromaParam === 'pink') {
    document.documentElement.style.background = '#ff00ff';
    document.body.style.background = '#ff00ff';
    root.style.background = '#ff00ff';
  }

  const $ = id => document.getElementById(id);
  const el = {
    pillText: $('bc-pill-text'),
    fsBtn: $('bc-fs'),
    fsIcoEnter: $('bc-fs-enter'),
    fsIcoExit: $('bc-fs-exit'),
    fsHud: $('bc-fs-hud'),
    fsExitHud: $('bc-fs-exit-hud'),
    fsSoundHud: $('bc-fs-sound'),
    seam: $('bc-seam'),
    waitView: $('bc-wait-view'),
    liveView: $('bc-live-view'),
    sceneView: $('bc-scene-view'),
    qualStrip: $('bc-qual-strip'),
    countdown: $('bc-countdown'),
    reminder: $('bc-reminder'),
    heroLive: $('bc-hero-live'),
    heroDone: $('bc-hero-done'),
    spotPt: $('bc-spot-pt'),
    spotKicker: $('bc-spot-kicker'),
    spotName: $('bc-spot-name'),
    spotMeta: $('bc-spot-meta'),
    drawnNum: $('bc-drawn'),
    totalNum: $('bc-total'),
    remLabel: $('bc-remaining-lbl'),
    viewers: $('bc-viewers'),
    viewersNum: $('bc-viewers-num'),
    doneStats: $('bc-done-stats'),
    grid: $('bc-grid'),
    meDock: $('bc-me'),
    meCrest: $('bc-me-crest'),
    meTitle: $('bc-me-title'),
    meNote: $('bc-me-note'),
    meJump: $('bc-me-jump'),
    meHub: $('bc-me-hub'),
    record: $('bc-record'),
    recordHash: $('bc-record-hash'),
    cer: $('bc-cer'),
    cerStep: $('bc-cer-step'),
    cerAsk: $('bc-cer-ask'),
    drum: $('bc-drum'),
    drumStrip: $('bc-drum-strip'),
    cerPt: $('bc-cer-pt'),
    cerName: $('bc-cer-name'),
    cerBoard: $('bc-cer-board'),
    cerLockNote: $('bc-cer-lock-note'),
    confetti: $('bc-confetti'),
    liveRegion: $('bc-live-sr'),
  };

  const state = {
    session: null,
    ownGroup: null,
    revealDelayS: 0,
    poolPlayers: [], // { name, avatar_url }
    revealQueue: [],
    revealing: false,
    revealGen: 0,
    timers: [],
    ws: null,
    reconnectTimer: null,
    wakeLock: null,
    lastDrawn: null,
    ceremony: { scene: previewScene || 'waiting', paused: false, context: null },
  };

  const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function isOwnPlayer(player) {
    if (isCleanFeed || !ownRegs.size || !player) return false;
    return player.registration_id != null && ownRegs.has(String(player.registration_id));
  }

  function groupIndex(letter) {
    const groups = state.session?.groups || [];
    const idx = groups.indexOf(letter);
    if (idx >= 0) return idx % 8;
    const code = String(letter || 'A').toUpperCase().charCodeAt(0) - 65;
    return ((code % 8) + 8) % 8;
  }

  function initialsOf(name) {
    const parts = String(name || '?').trim().split(/\s+/).filter(Boolean);
    if (!parts.length) return '?';
    if (parts.length === 1) return Array.from(parts[0]).slice(0, 2).join('').toUpperCase();
    return ((Array.from(parts[0])[0] || '') + (Array.from(parts[1])[0] || '')).toUpperCase();
  }

  function toneOf(name) {
    let h = 0;
    const s = String(name || '');
    for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
    return Math.abs(h) % 4;
  }

  function esc(v) {
    return String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function badgeHTML(letter, gIdx) {
    const g = gIdx != null ? gIdx : groupIndex(letter);
    return '<span class="g-badge" data-g="' + g + '" aria-hidden="true">' + esc(String(letter || '?').slice(0, 2)) + '</span>';
  }

  function setPortrait(container, name, avatarUrl, sizePx) {
    if (!container) return;
    if (sizePx) container.style.setProperty('--sz', sizePx + 'px');
    container.dataset.tone = String(toneOf(name));
    container.dataset.img = '0';
    let mono = container.querySelector('.pt-mono');
    let img = container.querySelector('.pt-img');
    if (!mono) {
      mono = document.createElement('span');
      mono.className = 'pt-mono';
      container.appendChild(mono);
    }
    if (!img) {
      img = document.createElement('img');
      img.className = 'pt-img';
      img.alt = '';
      img.decoding = 'async';
      container.appendChild(img);
    }
    mono.textContent = initialsOf(name);
    img.onload = null;
    img.onerror = null;
    if (avatarUrl) {
      img.onload = () => { container.dataset.img = '1'; };
      img.onerror = () => { container.dataset.img = '0'; img.removeAttribute('src'); };
      img.src = avatarUrl;
      if (img.complete && img.naturalWidth > 0) container.dataset.img = '1';
    } else {
      img.removeAttribute('src');
    }
  }

  function emitPhase(phase, detail) {
    document.dispatchEvent(new CustomEvent('draw:phase', { detail: Object.assign({ phase }, detail || {}) }));
  }

  // ── Fullscreen + Clean Stream Mode + Wake Lock ─────────────────────────
  let fsHudTimer = null;
  function isFullscreenActive() {
    return !!(document.fullscreenElement || document.webkitFullscreenElement || root.classList.contains('theater'));
  }

  const isLandscapeStream = () => window.matchMedia('(orientation: landscape) and (max-height: 539px)').matches;

  function wakeFsHud() {
    if (!el.fsHud || (!isFullscreenActive() && !isLandscapeStream())) return;
    el.fsHud.hidden = false;
    el.fsHud.classList.add('is-awake');
    clearTimeout(fsHudTimer);
    fsHudTimer = setTimeout(() => { el.fsHud?.classList.remove('is-awake'); }, 2600);
  }

  function syncFullscreenBtn() {
    const active = isFullscreenActive();
    const cleanMode = active || isLandscapeStream();
    root.classList.toggle('is-fs', active);
    if (el.fsBtn) {
      el.fsBtn.setAttribute('aria-pressed', String(active));
      el.fsBtn.setAttribute('aria-label', active ? 'Exit full screen' : 'Full screen');
    }
    if (el.fsIcoEnter) el.fsIcoEnter.style.display = active ? 'none' : '';
    if (el.fsIcoExit) el.fsIcoExit.style.display = active ? '' : 'none';
    if (el.fsHud) {
      el.fsHud.hidden = !cleanMode;
      if (cleanMode) wakeFsHud();
      else { clearTimeout(fsHudTimer); el.fsHud.classList.remove('is-awake'); }
    }
  }
  window.addEventListener('resize', syncFullscreenBtn);
  window.addEventListener('orientationchange', syncFullscreenBtn);

  async function toggleFullscreen() {
    if (isFullscreenActive()) {
      root.classList.remove('theater', 'is-fs');
      try {
        if (document.fullscreenElement && document.exitFullscreen) await document.exitFullscreen();
        else if (document.webkitFullscreenElement && document.webkitExitFullscreen) document.webkitExitFullscreen();
      } catch (_) {}
      syncFullscreenBtn();
      return;
    }
    try {
      if (document.fullscreenEnabled && document.documentElement.requestFullscreen) await document.documentElement.requestFullscreen();
      else if (document.documentElement.webkitRequestFullscreen) document.documentElement.webkitRequestFullscreen();
      else root.classList.add('theater');
    } catch (_) {
      root.classList.add('theater');
    }
    syncFullscreenBtn();
  }

  if (el.fsBtn) el.fsBtn.addEventListener('click', toggleFullscreen);
  if (el.fsExitHud) el.fsExitHud.addEventListener('click', toggleFullscreen);
  if (el.fsSoundHud) {
    el.fsSoundHud.addEventListener('click', () => {
      const mainAudioBtn = document.querySelector('#bc-audio-slot button');
      if (mainAudioBtn) mainAudioBtn.click();
      wakeFsHud();
    });
  }
  root.addEventListener('pointerdown', wakeFsHud, { passive: true });
  root.addEventListener('mousemove', wakeFsHud, { passive: true });
  document.addEventListener('fullscreenchange', syncFullscreenBtn);
  document.addEventListener('webkitfullscreenchange', syncFullscreenBtn);
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && root.classList.contains('theater')) {
      root.classList.remove('theater', 'is-fs');
      syncFullscreenBtn();
    }
  });

  async function requestWakeLock() {
    if (!navigator.wakeLock || document.hidden) return;
    if (state.wakeLock && !state.wakeLock.released) return;
    try { state.wakeLock = await navigator.wakeLock.request('screen'); } catch (_) {}
  }
  function releaseWakeLock() {
    if (state.wakeLock && !state.wakeLock.released) { try { state.wakeLock.release(); } catch (_) {} }
    state.wakeLock = null;
  }

  // ── Waiting Countdown & Reminder ───────────────────────────────────────
  if (START_ISO && el.countdown) {
    const targetMs = Date.parse(START_ISO);
    if (!Number.isNaN(targetMs)) {
      const renderCountdown = () => {
        const diff = Math.max(0, Math.floor((targetMs - Date.now()) / 1000));
        if (diff <= 0) { el.countdown.hidden = true; return; }
        el.countdown.hidden = false;
        const d = Math.floor(diff / 86400);
        const h = Math.floor((diff % 86400) / 3600);
        const m = Math.floor((diff % 3600) / 60);
        const s = diff % 60;
        const pad = n => String(n).padStart(2, '0');
        const cells = d > 0
          ? [[d, 'Days'], [pad(h), 'Hrs'], [pad(m), 'Min']]
          : [[pad(h), 'Hrs'], [pad(m), 'Min'], [pad(s), 'Sec']];
        el.countdown.innerHTML = cells.map(([v, l]) => '<div><b>' + v + '</b><span>' + l + '</span></div>').join('');
      };
      renderCountdown();
      window.setInterval(renderCountdown, 1000);
    }
  }
  if (el.reminder && START_ISO) {
    el.reminder.addEventListener('click', () => {
      const target = new Date(Date.parse(START_ISO));
      const fmt = d => d.toISOString().replace(/[-:]/g, '').replace(/\.\d{3}Z$/, 'Z');
      const ics = [
        'BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//OwnLobby//Live Draw//EN',
        'BEGIN:VEVENT', 'SUMMARY:' + TOURNAMENT_NAME + ' — Live Draw',
        'UID:ownlobby-draw-' + TOURNAMENT_ID + '@ownlobby',
        'DTSTAMP:' + fmt(new Date()), 'DTSTART:' + fmt(target),
        'URL:' + window.location.origin + window.location.pathname,
        'BEGIN:VALARM', 'ACTION:DISPLAY', 'TRIGGER:-PT15M', 'DESCRIPTION:Live Draw starting soon',
        'END:VALARM', 'END:VEVENT', 'END:VCALENDAR', '',
      ].join('\r\n');
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([ics], { type: 'text/calendar;charset=utf-8' }));
      a.download = 'ownlobby-live-draw.ics';
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(a.href), 30000);
    });
  }

  // ── Stage State & Hero ─────────────────────────────────────────────────
  function syncStatusPill() {
    if (!el.pillText) return;
    if (root.dataset.conn === 'down') { el.pillText.textContent = 'Reconnecting…'; return; }
    if (state.ceremony && state.ceremony.paused) { el.pillText.textContent = 'Paused'; return; }
    const sc = state.ceremony ? state.ceremony.scene : 'waiting';
    if (sc === 'starting_soon') { el.pillText.textContent = 'Starting Soon'; return; }
    if (sc === 'opening') { el.pillText.textContent = 'Opening'; return; }
    if (sc === 'format') { el.pillText.textContent = 'Format'; return; }
    if (sc === 'fixtures') { el.pillText.textContent = 'Schedule'; return; }
    if (sc === 'bracket') { el.pillText.textContent = 'Knockout'; return; }
    if (sc === 'closing') { el.pillText.textContent = 'Closing'; return; }
    const st = root.dataset.state || 'waiting';
    if (st === 'complete') el.pillText.textContent = 'Final';
    else if (st === 'live') {
      const s = state.session;
      const doneAll = s && s.total > 0 && s.drawn_count >= s.total && !s.finalized;
      el.pillText.textContent = doneAll ? 'Confirming' : 'Live';
    } else el.pillText.textContent = 'Waiting';
  }

  function renderQualificationStrip() {
    if (!el.qualStrip) return;
    const fmt = state.ceremony?.context?.format;
    const show = (root.dataset.state === 'complete' || state.ceremony?.scene === 'groups') && fmt;
    el.qualStrip.hidden = !show;
    if (!show) return;
    if (fmt.playoff_cross_group) {
      el.qualStrip.innerHTML =
        '<span class="qual-pill qual-pill--ok"><i aria-hidden="true"></i>1st each group → Quarter-Finals (' + fmt.direct_total + ')</span>' +
        '<span class="qual-pill qual-pill--warn"><i aria-hidden="true"></i>2nd &amp; 3rd → Playoff Round (' + (fmt.playoff_count || 8) + ' → 4 QF)</span>';
    } else if (fmt.play_in_enabled) {
      el.qualStrip.innerHTML =
        '<span class="qual-pill qual-pill--ok"><i aria-hidden="true"></i>Top ' + fmt.direct_per_group + ' each group → Round of ' + fmt.knockout_size + ' (' + fmt.direct_total + ')</span>' +
        '<span class="qual-pill qual-pill--warn"><i aria-hidden="true"></i>#3 each group → ' + esc(fmt.play_in_name || 'Second Chance') + ' (' + fmt.play_in_count + ' → Top ' + fmt.play_in_advances + ')</span>';
    } else {
      el.qualStrip.innerHTML =
        '<span class="qual-pill qual-pill--ok"><i aria-hidden="true"></i>Top ' + fmt.direct_per_group + ' from each group advance to Knockout</span>';
    }
  }

  function renderCeremonyScene() {
    if (!el.sceneView) return;
    const scene = previewScene || (state.ceremony && state.ceremony.scene) || 'waiting';
    const ctx = (state.ceremony && state.ceremony.context) || {};
    const fmt = ctx.format || {
      total_players: Number(el.totalNum?.textContent || 18),
      num_groups: 6, group_size: 3, direct_per_group: 2, direct_total: 12,
      play_in_enabled: true, play_in_name: 'Second Chance Group', play_in_count: 6,
      play_in_advances: 4, knockout_size: 16, total_matches: 48,
    };

    const customScenes = ['starting_soon', 'opening', 'format', 'fixtures', 'bracket', 'closing'];
    const isCustom = customScenes.includes(scene);
    const isPaused = !!(state.ceremony && state.ceremony.paused);
    root.dataset.paused = isPaused ? '1' : '0';
    el.sceneView.dataset.scene = scene;
    el.sceneView.hidden = !isCustom;
    if (isCustom) {
      if (el.waitView) el.waitView.hidden = true;
      if (el.liveView) el.liveView.hidden = true;
    } else {
      const st = root.dataset.state || 'waiting';
      const showLive = st !== 'waiting' || ((scene === 'groups' || scene === 'draw') && state.session);
      if (el.waitView) el.waitView.hidden = showLive;
      if (el.liveView) el.liveView.hidden = !showLive;
      renderQualificationStrip();
      syncStatusPill();
      return;
    }

    const OWNLOBBY_WORDMARK_SVG = '<svg class="slate-wordmark" viewBox="0 0 950 240" fill="none" aria-label="OwnLobby"><g transform="translate(0,22.8) scale(1.62)"><path d="M12 92 L24 43 L60 18 L96 43 L108 92 L84 79 L78 49 L60 37 L42 49 L36 79 Z" fill="#F6F1E7"/><path d="M53 57 L68 47 L68 84 L53 93 Z" fill="#E2B761"/></g><g fill="#F6F1E7"><path d="M765 -24C1167 -24 1477 259 1477 744C1477 1230 1167 1514 765 1514C361 1514 52 1230 52 744C52 261 361 -24 765 -24ZM765 290C551 290 414 456 414 744C414 1033 551 1200 765 1200C978 1200 1115 1033 1115 744C1115 456 978 290 765 290Z" transform="translate(204.12,152.4) scale(0.046875,-0.046875)"/><path d="M329 0H684L801 395C824 473 845 556 866 639C887 556 908 473 930 395L1047 0H1402L1727 1056H1359L1280 726C1251 602 1225 470 1199 339C1168 470 1137 603 1105 726L1018 1056H713L626 726C594 603 563 470 532 339C505 470 478 603 448 726L366 1056H4Z" transform="translate(275.79,152.4) scale(0.046875,-0.046875)"/><path d="M440 574C440 718 510 785 619 785C728 785 791 717 791 592V0H1135V664C1135 924 1001 1079 772 1079C613 1079 506 1006 436 885V1056H96V0H440Z" transform="translate(356.985,152.4) scale(0.046875,-0.046875)"/><path d="M96 0H1116V306H456V1490H96Z" transform="translate(414.69,152.4) scale(0.046875,-0.046875)"/><path d="M608 -24C939 -24 1163 193 1163 528C1163 861 939 1080 608 1080C277 1080 52 861 52 528C52 193 277 -24 608 -24ZM608 250C487 250 401 349 401 528C401 706 488 806 608 806C728 806 815 706 815 528C815 349 728 250 608 250Z" transform="translate(468.975,152.4) scale(0.046875,-0.046875)"/><path d="M742 -23C1019 -23 1198 196 1198 530C1198 853 1012 1079 745 1079C608 1079 509 1026 442 914H440V1490H96V0H436V163H438C492 40 603 -23 742 -23ZM645 252C515 252 426 361 426 530C426 697 515 805 645 805C772 805 850 702 850 530C850 356 772 252 645 252Z" transform="translate(525.93,152.4) scale(0.046875,-0.046875)"/><path d="M742 -23C1019 -23 1198 196 1198 530C1198 853 1012 1079 745 1079C608 1079 509 1026 442 914H440V1490H96V0H436V163H438C492 40 603 -23 742 -23ZM645 252C515 252 426 361 426 530C426 697 515 805 645 805C772 805 850 702 850 530C850 356 772 252 645 252Z" transform="translate(584.565,152.4) scale(0.046875,-0.046875)"/><path d="M129 -418H360C537 -418 638 -340 710 -149L1165 1056H809L650 570C627 497 605 423 585 349C564 423 543 497 520 570L364 1056H4L410 2L392 -46C367 -123 347 -151 275 -151H129Z" transform="translate(643.2,152.4) scale(0.046875,-0.046875)"/></g></svg>';
    const TROPHY_HERO_SVG = '<svg class="slate-hero-trophy" viewBox="0 0 96 96" fill="none" aria-hidden="true"><defs><linearGradient id="olTrophyGrad" x1="18" y1="12" x2="78" y2="84" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#FFF2CC"/><stop offset="0.45" stop-color="#E5C178"/><stop offset="1" stop-color="#9E7432"/></linearGradient></defs><path d="M26 16h44v20c0 13.5-9.8 23-22 23s-22-9.5-22-23V16Z" fill="url(#olTrophyGrad)" fill-opacity="0.22" stroke="url(#olTrophyGrad)" stroke-width="2.8" stroke-linejoin="round"/><path d="M26 23H14c0 12 4.8 19.5 12 21M70 23h12c0 12-4.8 19.5-12 21" stroke="url(#olTrophyGrad)" stroke-width="2.6" stroke-linecap="round"/><path d="M48 59v14M34 80h28M38 73h20l3 7H35l3-7Z" stroke="url(#olTrophyGrad)" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/><path d="M36 25h24" stroke="#FFF2CC" stroke-opacity="0.6" stroke-width="1.8" stroke-linecap="round"/></svg>';

    if (scene === 'starting_soon') {
      const art = document.querySelector('.wait-art')?.getAttribute('src') || '';
      const copy = ctx.ceremony_copy || {};
      const title = copy.opening_title || ctx.tournament_name || TOURNAMENT_NAME;
      el.sceneView.innerHTML =
        '<div class="scene-card scene-card--fit slate-stage slate-stage--hero">' +
        (art ? '<img class="wait-art" src="' + esc(art) + '" alt="" style="opacity:.18">' : '') +
        '<div class="slate-spotlight" aria-hidden="true"></div><div class="slate-sheen" aria-hidden="true"></div>' +
        '<div class="slate-brand-top slate-anim" style="--d:30ms">' + OWNLOBBY_WORDMARK_SVG + '</div>' +
        '<span class="scene-kicker slate-anim" style="--d:90ms;align-self:center"><span class="k-dot" aria-hidden="true"></span>Stream Starting Soon</span>' +
        '<h2 class="slate-display slate-anim" style="--d:160ms">' + esc(title) + '</h2>' +
        '<div class="slate-rule slate-anim" style="--d:210ms" aria-hidden="true"></div>' +
        '<p class="slate-lead slate-anim" style="--d:250ms">Official live group draw ceremony begins shortly. Groups and matchday fixtures will be revealed live.</p>' +
        '<div class="slate-meta-rail slate-anim" style="--d:310ms">' +
        '<span><strong class="num">' + fmt.total_players + '</strong> Players</span><i></i>' +
        '<span><strong class="num">' + fmt.num_groups + '</strong> Groups</span><i></i>' +
        '<span><strong class="num">' + fmt.total_matches + '</strong> Matches</span>' +
        '</div></div>';
    } else if (scene === 'opening') {
      const art = document.querySelector('.wait-art')?.getAttribute('src') || '';
      const copy = ctx.ceremony_copy || {};
      const kicker = copy.opening_kicker || 'Official Live Ceremony';
      const title = copy.opening_title || ctx.tournament_name || TOURNAMENT_NAME;
      const sub = copy.opening_subtitle || 'Official group draw ceremony. Watch live as every player discovers their path to the championship.';
      el.sceneView.innerHTML =
        '<div class="scene-card scene-card--fit slate-stage slate-stage--hero">' +
        (art ? '<img class="wait-art" src="' + esc(art) + '" alt="" style="opacity:.24">' : '') +
        '<div class="slate-spotlight" aria-hidden="true"></div><div class="slate-sheen" aria-hidden="true"></div>' +
        '<div class="slate-brand-top slate-anim" style="--d:30ms">' + OWNLOBBY_WORDMARK_SVG + '</div>' +
        '<span class="scene-kicker slate-anim" style="--d:90ms;align-self:center"><span class="k-dot" aria-hidden="true"></span>' + esc(kicker) + '</span>' +
        '<h1 class="slate-display slate-anim" style="--d:160ms">' + esc(title) + '</h1>' +
        '<div class="slate-rule slate-anim" style="--d:210ms" aria-hidden="true"></div>' +
        '<p class="slate-lead slate-anim" style="--d:250ms">' + esc(sub) + '</p>' +
        '<div class="slate-meta-rail slate-anim" style="--d:310ms">' +
        '<span><strong class="num">' + fmt.total_players + '</strong> Players</span><i></i>' +
        '<span><strong class="num">' + fmt.num_groups + '</strong> Groups</span><i></i>' +
        '<span><strong class="num">' + fmt.total_matches + '</strong> Matches</span>' +
        '</div></div>';
    } else if (scene === 'format') {
      const letters = Array.from({ length: fmt.num_groups }, (_, i) => String.fromCharCode(65 + i));
      const grpCards = letters.map((g, idx) => {
        const slots = Array.from({ length: fmt.group_size }, (_, si) => {
          const rank = si + 1;
          const isDirect = rank <= fmt.direct_per_group;
          const isPlayoffZone = fmt.playoff_cross_group ? (rank === 2 || rank === 3) : !!fmt.play_in_enabled;
          const cls = isDirect ? 'fmt-slot fmt-slot--dir' : (isPlayoffZone ? 'fmt-slot fmt-slot--pi' : 'fmt-slot');
          const mark = isDirect ? '✓' : (isPlayoffZone ? '↓' : '×');
          return '<div class="' + cls + '"><span>' + g + rank + '</span><b>' + mark + '</b></div>';
        }).join('');
        return '<div class="fmt-grp" data-g="' + (idx % 8) + '"><div class="fmt-grp-top">' + badgeHTML(g, idx) + '<span>Group ' + g + '</span></div><div class="fmt-slots">' + slots + '</div></div>';
      }).join('');
      const stage2Html = fmt.playoff_cross_group
        ? '<div class="fmt-stage fmt-stage--col" style="--st:1"><div class="fmt-stage-h"><span class="fmt-stage-tag"><b>2</b>Qualification Split</span></div><div class="fmt-split fmt-split--col">' +
          '<div class="fmt-box fmt-box--ok"><strong class="num">' + fmt.direct_total + ' Direct QF</strong><span>Quarter-Finals</span><small>1st from each group skips Playoffs</small></div>' +
          '<div class="fmt-box fmt-box--warn"><strong class="num">' + (fmt.playoff_count || 8) + ' → 4 QF</strong><span>Playoff Round (P1–P4)</span><small>2nd &amp; 3rd cross-group · 4th–5th out</small></div>' +
          '</div></div>'
        : (fmt.play_in_enabled
        ? '<div class="fmt-stage fmt-stage--col" style="--st:1"><div class="fmt-stage-h"><span class="fmt-stage-tag"><b>2</b>Qualification Split</span></div><div class="fmt-split fmt-split--col">' +
          '<div class="fmt-box fmt-box--ok"><strong class="num">' + fmt.direct_total + ' Direct</strong><span>Round of ' + fmt.knockout_size + '</span><small>Top ' + fmt.direct_per_group + ' from each group</small></div>' +
          '<div class="fmt-box fmt-box--warn"><strong class="num">' + fmt.play_in_count + ' → Top ' + fmt.play_in_advances + '</strong><span>' + esc(fmt.play_in_name || 'Second Chance Group') + '</span><small>Fresh 0 pts · Bottom ' + Math.max(0, fmt.play_in_count - fmt.play_in_advances) + ' out</small></div>' +
          '</div></div>'
        : '');
      const koRungs = fmt.playoff_cross_group
        ? [['Playoff Round', '8 Players · 4 Matches'], ['Quarter-Finals', '4 Group #1 + 4 PO Winners'], ['Semi-Finals', '4 Players · 2 Matches'], ['Grand Final', 'Tournament Champion']]
        : (fmt.knockout_size >= 16
        ? [['Round of 16', '16 Players · 8 Matches'], ['Quarter-Finals', '8 Players · 4 Matches'], ['Semi-Finals', '4 Players · 2 Matches'], ['Grand Final', 'Tournament Champion']]
        : [['Quarter-Finals', '8 Players'], ['Semi-Finals', '4 Players'], ['Final', '2 Players'], ['Champion', 'Trophy']]);
      el.sceneView.innerHTML =
        '<div class="scene-card scene-card--fit scene-card--fmt">' +
        '<div class="fx-bar-compact"><div class="fx-bar-title"><strong>Road to the Trophy</strong><span>' + fmt.total_players + ' Players · ' + fmt.num_groups + ' Groups × ' + fmt.group_size + '</span></div>' +
        '<span class="fx-tz">' + fmt.total_matches + ' Total Matches</span></div>' +
        '<div class="fmt-board">' +
        '<div class="fmt-stage fmt-stage--col" style="--st:0"><div class="fmt-stage-h"><span class="fmt-stage-tag"><b>1</b>Group Stage</span><span class="fmt-stage-meta num">' + fmt.num_groups + '×' + fmt.group_size + '</span></div>' +
        '<div class="fmt-groups fmt-groups--2x2">' + grpCards + '</div></div>' +
        stage2Html +
        '<div class="fmt-stage fmt-stage--col" style="--st:2"><div class="fmt-stage-h"><span class="fmt-stage-tag"><b>' + ((fmt.play_in_enabled || fmt.playoff_cross_group) ? '3' : '2') + '</b>Knockout Path</span><span class="fmt-stage-meta num">' + (fmt.playoff_cross_group ? '12 Qualifiers' : (fmt.knockout_size + ' Qualifiers')) + '</span></div>' +
        '<div class="fmt-ladder fmt-ladder--col">' + koRungs.map((r, i) => '<div class="fmt-rung' + (i === koRungs.length - 1 ? ' fmt-rung--final' : '') + '"><strong>' + r[0] + '</strong><span>' + r[1] + '</span></div>').join('') + '</div></div>' +
        '</div></div>';
    } else if (scene === 'fixtures') {
      const fx = ctx.fixtures || [];
      const tzLbl = ctx.timezone_label || 'BST (UTC+6)';
      if (!fx.length) {
        el.sceneView.innerHTML =
          '<div class="scene-card">' +
          '<div class="fx-head-bar"><span class="scene-kicker">Published Fixtures</span><span class="fx-tz">All times in ' + esc(tzLbl) + '</span></div>' +
          '<h2 class="scene-h">Match Schedule</h2>' +
          '<div class="fmt-stage"><p class="scene-sub">Match kickoff times will appear here automatically once finalized with Auto-Schedule or published in TOC.</p></div></div>';
      } else {
        const dayMap = new Map();
        fx.forEach(m => {
          const dk = m.date_key || m.date || 'TBA';
          if (!dayMap.has(dk)) dayMap.set(dk, { key: dk, label: m.date || dk, items: [] });
          dayMap.get(dk).items.push(m);
        });
        const days = Array.from(dayMap.values());
        if (!state.fxDay || !dayMap.has(state.fxDay)) state.fxDay = days[0].key;
        const activeDay = dayMap.get(state.fxDay) || days[0];
        const tabsHtml = days.map((d, idx) => (
          '<button type="button" class="fx-day-tab' + (d.key === activeDay.key ? ' is-active' : '') + '" data-fx-day="' + esc(d.key) + '">' +
          '<b>Day ' + (idx + 1) + '</b><span>' + esc(d.label) + '</span><em>' + d.items.length + '</em></button>'
        )).join('');
        const rowsHtml = activeDay.items.map((m, i) => {
          const gRaw = String(m.group_name || '');
          const gLetter = gRaw.replace(/^Group\s+/i, '').trim().slice(0, 2) || ('R' + (m.round_number || 1));
          const gIdx = Math.max(0, gLetter.charCodeAt(0) - 65) % 8;
          return (
            '<div class="fx-bcard slate-anim" style="--d:' + Math.min(i * 45, 360) + 'ms">' +
            '<div class="fx-bcard-top">' +
            '<span class="fx-bcard-grp" data-g="' + gIdx + '">' + esc(gRaw || ('Round ' + m.round_number)) + '</span>' +
            '<span class="fx-bcard-time num">' + esc(m.time) + '</span></div>' +
            '<div class="fx-bcard-vs">' +
            '<div class="fx-bside fx-bside--l"><span class="fx-bname">' + esc(m.p1) + '</span><span class="fx-binit" data-tone="' + toneOf(m.p1) + '">' + esc(initialsOf(m.p1)) + '</span></div>' +
            '<span class="fx-bmid">VS</span>' +
            '<div class="fx-bside fx-bside--r"><span class="fx-binit" data-tone="' + toneOf(m.p2) + '">' + esc(initialsOf(m.p2)) + '</span><span class="fx-bname">' + esc(m.p2) + '</span></div>' +
            '</div></div>'
          );
        }).join('');
        el.sceneView.innerHTML =
          '<div class="scene-card scene-card--fit scene-card--fx">' +
          '<div class="fx-bar-compact">' +
          '<div class="fx-bar-title"><strong>' + esc(activeDay.label) + '</strong><span>' + activeDay.items.length + ' Matches</span></div>' +
          '<div class="fx-day-tabs">' + tabsHtml + '</div>' +
          '<span class="fx-tz">' + esc(tzLbl) + ' · ' + fx.length + ' total</span></div>' +
          '<div class="fx-bgrid">' + rowsHtml + '</div></div>';
        el.sceneView.querySelectorAll('[data-fx-day]').forEach(btn => {
          btn.addEventListener('click', () => {
            state.fxDay = btn.dataset.fxDay;
            renderCeremonyScene();
          });
        });
      }
    } else if (scene === 'bracket') {
      let inner = '';
      if (ctx.champion && ctx.champion.champion) {
        inner += '<div class="champ-banner"><span class="scene-kicker">Official Champion</span><h3>🏆 ' + esc(ctx.champion.champion) + '</h3>' +
          (ctx.champion.runner_up ? '<p class="scene-sub" style="margin:4px auto 0">Runner-Up: ' + esc(ctx.champion.runner_up) + '</p>' : '') + '</div>';
      }
      if (ctx.second_chance && ctx.second_chance.rows && ctx.second_chance.rows.length) {
        inner += '<div class="fmt-stage"><div class="fmt-stage-h"><span class="fmt-stage-tag"><b>2</b>' + esc(ctx.second_chance.name) + '</span><span class="fmt-stage-meta">Top ' + ctx.second_chance.advancement_count + ' qualify</span></div>' +
          '<div class="fx-grid">' + ctx.second_chance.rows.map(r => (
            '<div class="fx-row"><div class="fx-vs"><span>#' + r.rank + ' ' + esc(r.name) + '</span><em class="num">' + r.points + ' pts</em></div></div>'
          )).join('') + '</div></div>';
      }
      const roundsToShow = (ctx.knockout_rounds && ctx.knockout_rounds.length)
        ? ctx.knockout_rounds
        : (ctx.projected_bracket || []);
      const isProjected = !(ctx.knockout_rounds && ctx.knockout_rounds.length) && roundsToShow.length > 0;
      if (roundsToShow.length) {
        inner += '<div class="ms-tree">' + roundsToShow.map((rd, rIdx) => (
          '<div class="ms-col slate-anim" style="--d:' + (rIdx * 70) + 'ms">' +
          '<div class="ms-col-h"><h4>' + esc(rd.label) + '</h4><span>' + esc(rd.subtitle || ((rd.matches || []).length + ' ' + ((rd.matches || []).length === 1 ? 'Match' : 'Matches'))) + '</span></div>' +
          '<div class="ms-col-cards">' + (rd.matches || []).map(m => (
            '<div class="ms-match' + (rIdx === roundsToShow.length - 1 ? ' ms-match--final' : '') + '">' +
            (m.code ? '<div class="ms-match-meta"><b>' + esc(m.code) + '</b><span>' + esc(m.feeds || (isProjected ? 'Projected' : '')) + '</span></div>' : '') +
            '<div class="ms-side' + (m.p1 === 'TBD' ? ' is-tbd' : (m.winner && m.winner === m.p1 ? ' is-win' : '')) + '"><span>' + esc(m.p1) + '</span><em>–</em></div>' +
            '<div class="ms-side' + (m.p2 === 'TBD' ? ' is-tbd' : (m.winner && m.winner === m.p2 ? ' is-win' : '')) + '"><span>' + esc(m.p2) + '</span><em>–</em></div>' +
            '</div>'
          )).join('') + '</div></div>'
        )).join('') + '</div>';
      }
      if (!inner) {
        inner = '<div class="fmt-stage"><p class="scene-sub">Knockout matchups and standings appear here automatically once confirmed.</p></div>';
      }
      el.sceneView.innerHTML =
        '<div class="scene-card scene-card--fit scene-card--bk"><div class="fx-bar-compact">' +
        '<div class="fx-bar-title"><strong>Knockout Bracket</strong><span>' + (fmt.playoff_cross_group ? 'Playoff P1–P4 → QF (1st Direct) → SF → Final' : (isProjected ? 'Projected Path' : 'Championship Stage')) + '</span></div>' +
        '<span class="fx-tz">' + fmt.total_matches + ' Total Matches</span></div>' + inner + '</div>';
    } else if (scene === 'closing') {
      const hubUrl = root.dataset.hubUrl || '#';
      const copy = ctx.ceremony_copy || {};
      const cKicker = copy.closing_kicker || 'Ceremony Complete';
      const cTitle = copy.closing_title || (ctx.tournament_name || TOURNAMENT_NAME);
      const cSub = copy.closing_subtitle || 'Groups are locked and the road to the trophy is set. Check your fixtures, standings, and match rooms inside the Tournament Hub.';
      const cNote = copy.closing_note || (ctx.fixtures && ctx.fixtures.length ? ('First Kickoff: ' + ctx.fixtures[0].date + ' · ' + ctx.fixtures[0].time + ' ' + (ctx.timezone_label || 'BST')) : '');
      el.sceneView.innerHTML =
        '<div class="scene-card scene-card--fit slate-stage slate-stage--hero">' +
        '<div class="slate-spotlight" aria-hidden="true"></div><div class="slate-sheen" aria-hidden="true"></div>' +
        '<div class="slate-trophy-wrap slate-anim" style="--d:30ms">' + TROPHY_HERO_SVG + '</div>' +
        '<span class="scene-kicker slate-anim" style="--d:90ms;align-self:center">' + esc(cKicker) + '</span>' +
        '<h2 class="slate-display slate-anim" style="--d:160ms">' + esc(cTitle) + '</h2>' +
        '<div class="slate-rule slate-anim" style="--d:210ms" aria-hidden="true"></div>' +
        '<p class="slate-lead slate-anim" style="--d:250ms">' + esc(cSub) + '</p>' +
        (cNote ? '<div class="slate-note slate-anim" style="--d:300ms">' + esc(cNote) + '</div>' : '') +
        '<div class="slate-anim slate-close-foot" style="--d:350ms"><a class="btn btn--white" href="' + esc(hubUrl) + '">Open Tournament Hub</a><div class="slate-brand-foot">' + OWNLOBBY_WORDMARK_SVG + '</div></div>' +
        '</div>';
    }
    syncStatusPill();
  }

  function applyCeremony(ceremony) {
    if (!ceremony) return;
    state.ceremony = {
      scene: previewScene || ceremony.scene || 'waiting',
      paused: !!ceremony.paused,
      context: ceremony.context || state.ceremony.context,
    };
    renderCeremonyScene();
  }

  if (previewScene) {
    renderCeremonyScene();
  }

  function setStageState(nextState) {
    root.dataset.state = nextState;
    const waiting = nextState === 'waiting';
    const curScene = previewScene || (state.ceremony && state.ceremony.scene) || 'waiting';
    const isCustomScene = ['starting_soon', 'opening', 'format', 'fixtures', 'bracket', 'closing'].includes(curScene);
    if (!isCustomScene) {
      if (el.waitView) el.waitView.hidden = !waiting;
      if (el.liveView) el.liveView.hidden = waiting;
    }
    if (el.heroLive) el.heroLive.hidden = nextState !== 'live';
    if (el.heroDone) el.heroDone.hidden = nextState !== 'complete';
    syncStatusPill();
    if (nextState === 'live') requestWakeLock();
    else releaseWakeLock();
  }

  function updateProgress() {
    const s = state.session;
    const drawn = s ? Number(s.drawn_count || 0) : 0;
    const total = s ? Number(s.total || 0) : 0;
    const rem = Math.max(0, total - drawn);
    const pct = total > 0 ? Math.min(1, drawn / total) : 0;
    if (el.seam) el.seam.style.setProperty('--p', pct.toFixed(4));
    if (el.drawnNum) el.drawnNum.textContent = String(drawn);
    if (el.totalNum) el.totalNum.textContent = String(total);
    if (el.remLabel) el.remLabel.textContent = rem === 0 && total > 0 ? 'Confirming…' : rem + ' left';
  }

  function renderHeroEmpty() {
    const s = state.session;
    const doneAll = s && s.total > 0 && s.drawn_count >= s.total && !s.finalized;
    if (el.spotPt) el.spotPt.hidden = true;
    if (el.spotKicker) el.spotKicker.textContent = doneAll ? 'ALL PLAYERS PLACED' : 'LIVE CEREMONY';
    if (el.spotName) el.spotName.textContent = doneAll ? 'Waiting for organizer confirmation…' : 'Ready for next pick…';
    if (el.spotMeta) el.spotMeta.innerHTML = '';
  }

  function renderHeroSpotlight(player, groupLetter, slotNum) {
    if (!player) { renderHeroEmpty(); return; }
    const name = player.display_name || player.name || '?';
    const gIdx = groupIndex(groupLetter);
    if (el.spotPt) {
      el.spotPt.hidden = false;
      setPortrait(el.spotPt, name, player.avatar_url || '', 48);
    }
    if (el.spotKicker) el.spotKicker.textContent = isOwnPlayer(player) ? 'YOU WERE JUST DRAWN' : 'LAST DRAWN';
    if (el.spotName) el.spotName.textContent = name;
    if (el.spotMeta) {
      el.spotMeta.innerHTML =
        badgeHTML(groupLetter, gIdx) +
        '<span>Group ' + esc(groupLetter) + (slotNum ? ' · Slot ' + slotNum : '') + '</span>' +
        (isOwnPlayer(player) ? '<span class="you">YOU</span>' : '');
    }
    const heroBox = document.getElementById('bc-hero');
    if (heroBox) {
      heroBox.classList.remove('is-new');
      void heroBox.offsetWidth;
      heroBox.classList.add('is-new');
    }
  }

  // ── Persistent Personal "My Group" Dock ────────────────────────────────
  function findOwnGroup() {
    if (isCleanFeed || !ownRegs.size || !state.session?.assignments) return null;
    for (const [g, players] of Object.entries(state.session.assignments)) {
      if ((players || []).some(isOwnPlayer)) return g;
    }
    return null;
  }

  function updateOwnDock(celebrate) {
    if (!el.meDock) return;
    if (isCleanFeed || !ownRegs.size) { el.meDock.hidden = true; return; }
    const prev = state.ownGroup;
    const g = findOwnGroup();
    state.ownGroup = g;
    el.meDock.hidden = false;

    if (g) {
      if (el.meCrest) el.meCrest.innerHTML = badgeHTML(g, groupIndex(g));
      if (el.meTitle) el.meTitle.textContent = 'Your Group: Group ' + g;
      if (el.meNote) el.meNote.textContent = state.session?.finalized
        ? 'Confirmed — check your fixtures in the Hub'
        : 'Provisional until the organizer finalizes the draw';
      if (el.meJump) el.meJump.hidden = false;
      if (celebrate && g !== prev) {
        el.meDock.classList.remove('pulse');
        void el.meDock.offsetWidth;
        el.meDock.classList.add('pulse');
        if (!reducedMotion() && !document.hidden && navigator.vibrate) {
          try { navigator.vibrate([100, 50, 160]); } catch (_) {}
        }
      }
    } else {
      if (el.meCrest) el.meCrest.innerHTML = badgeHTML('?', 0);
      if (el.meTitle) el.meTitle.textContent = 'Waiting for your draw';
      if (el.meNote) el.meNote.textContent = 'Your group will highlight here when you are drawn';
      if (el.meJump) el.meJump.hidden = true;
    }
  }

  if (el.meJump) {
    el.meJump.addEventListener('click', () => {
      if (!state.ownGroup) return;
      const card = el.grid?.querySelector('.gc[data-group="' + CSS.escape(state.ownGroup) + '"]');
      if (card) {
        card.scrollIntoView({ behavior: reducedMotion() ? 'instant' : 'smooth', block: 'center' });
        card.classList.add('receiving');
        setTimeout(() => card.classList.remove('receiving'), 1200);
      }
    });
  }

  // ── Compact 2x2 / 4-Col Group Grid (ALL Groups Visible At Once!) ───────
  function renderBoard(freshGroup, freshSlot) {
    const s = state.session;
    if (!s || !el.grid) return;
    const groups = s.groups || [];
    const groupSize = Number(s.group_size || 4);
    const assignments = s.assignments || {};
    const advancement = s.advancement || {};

    el.grid.dataset.count = String(groups.length);
    el.grid.innerHTML = '';
    groups.forEach((g, idx) => {
      const gIdx = idx % 8;
      const players = assignments[g] || [];
      const mine = state.ownGroup === g;
      const adv = Number(advancement[g] || 0);

      const card = document.createElement('section');
      card.className = 'gc';
      card.dataset.group = g;
      card.dataset.g = String(gIdx);
      if (mine) card.dataset.mine = '1';

      const header = document.createElement('div');
      header.className = 'gc-h';
      header.innerHTML =
        badgeHTML(g, gIdx) +
        '<h3>Group ' + esc(g) + '</h3>' +
        (adv && s.finalized ? '<span class="gc-adv">Top ' + adv + '</span>' : '') +
        '<span class="gc-n num">' + players.length + '/' + groupSize + '</span>';
      card.appendChild(header);

      const list = document.createElement('ol');
      list.className = 'gc-list';
      const slotCount = Math.max(groupSize, players.length);
      for (let i = 0; i < slotCount; i++) {
        const li = document.createElement('li');
        const p = players[i];
        if (p) {
          const own = isOwnPlayer(p);
          const isFresh = freshGroup === g && freshSlot === (i + 1);
          li.className = 'slot' + (own ? ' mine' : '') + (isFresh ? ' fresh' : '');

          const no = document.createElement('span');
          no.className = 'slot-no num';
          no.textContent = String(i + 1);

          const pt = document.createElement('span');
          pt.className = 'pt';
          pt.setAttribute('aria-hidden', 'true');
          setPortrait(pt, p.display_name || p.name || '?', p.avatar_url || '', 22);

          const nameSpan = document.createElement('span');
          nameSpan.className = 'slot-name';
          nameSpan.textContent = p.display_name || p.name || '?';

          li.append(no, pt, nameSpan);
          if (own) {
            const badge = document.createElement('span');
            badge.className = 'you';
            badge.textContent = 'YOU';
            li.appendChild(badge);
          }
        } else {
          li.className = 'slot empty';
          li.innerHTML = '<span class="slot-no num">' + (i + 1) + '</span><span class="ghost-pt" aria-hidden="true"></span><span class="ghost" aria-hidden="true"></span>';
        }
        list.appendChild(li);
      }
      card.appendChild(list);
      el.grid.appendChild(card);
    });
  }

  // ── Confetti (Group-colored + Gold burst) ──────────────────────────────
  const GROUP_COLORS = ['#0a84ff', '#30d158', '#ff9f0a', '#bf5af2', '#32ade6', '#ff375f', '#64d2ff', '#ffd60a'];

  function burstConfetti(gIdx, personal) {
    if (reducedMotion() || !el.confetti) return;
    const canvas = el.confetti;
    const ctx2d = canvas.getContext('2d');
    if (!ctx2d) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = canvas.clientWidth || window.innerWidth;
    const h = canvas.clientHeight || window.innerHeight;
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    ctx2d.scale(dpr, dpr);

    const gColor = GROUP_COLORS[gIdx % GROUP_COLORS.length];
    const colors = personal ? ['#f5dda3', '#e5c178', '#ffffff', gColor] : [gColor, '#ffffff', '#e5c178'];
    const count = personal ? 72 : 38;
    const particles = Array.from({ length: count }, () => {
      const angle = -Math.PI / 2 + (Math.random() - 0.5) * 2.3;
      const speed = (personal ? 8 : 6) + Math.random() * 7;
      return {
        x: w * 0.5 + (Math.random() - 0.5) * 90,
        y: h * 0.44,
        vx: Math.cos(angle) * speed,
        vy: Math.sin(angle) * speed - 2.5,
        w: 5 + Math.random() * 5,
        h: 3 + Math.random() * 4,
        rot: Math.random() * Math.PI * 2,
        vrot: (Math.random() - 0.5) * 0.28,
        color: colors[Math.floor(Math.random() * colors.length)],
        life: 1,
      };
    });

    let frames = 0;
    function tick() {
      ctx2d.clearRect(0, 0, w, h);
      let alive = false;
      for (const p of particles) {
        p.x += p.vx;
        p.y += p.vy;
        p.vy += 0.21;
        p.vx *= 0.99;
        p.rot += p.vrot;
        p.life -= 0.012;
        if (p.life > 0) {
          alive = true;
          ctx2d.save();
          ctx2d.globalAlpha = Math.max(0, p.life);
          ctx2d.translate(p.x, p.y);
          ctx2d.rotate(p.rot);
          ctx2d.fillStyle = p.color;
          ctx2d.fillRect(-p.w / 2, -p.h / 2, p.w, p.h);
          ctx2d.restore();
        }
      }
      frames++;
      if (alive && frames < 130) requestAnimationFrame(tick);
      else ctx2d.clearRect(0, 0, w, h);
    }
    requestAnimationFrame(tick);
  }

  // ── High-Excitement Multi-Phase Broadcast Ceremony ─────────────────────
  function clearCeremonyTimers() { while (state.timers.length) clearTimeout(state.timers.pop()); }
  function scheduleTimer(fn, ms) { const id = setTimeout(fn, ms); state.timers.push(id); return id; }

  function cancelCeremony() {
    state.revealGen++;
    clearCeremonyTimers();
    state.revealQueue = [];
    state.revealing = false;
    if (el.cer) { el.cer.dataset.phase = 'idle'; el.cer.dataset.personal = '0'; }
    if (el.drumStrip) { el.drumStrip.style.transition = 'none'; el.drumStrip.innerHTML = ''; }
  }

  function enqueueReveal(item) {
    if (state.revealQueue.length >= 2) state.revealQueue = state.revealQueue.slice(-1);
    state.revealQueue.push(item);
    if (!state.revealing) drainRevealQueue();
  }

  function drainRevealQueue() {
    if (!state.revealQueue.length) { state.revealing = false; return; }
    state.revealing = true;
    const item = state.revealQueue.shift();
    const fast = state.revealQueue.length > 0;
    runCeremony(item, fast, () => {
      state.revealing = false;
      drainRevealQueue();
    });
  }

  function runCeremony(item, fast, done) {
    const gen = state.revealGen;
    const { player, group, slot, drawnCount, total, poolSnapshot } = item;
    const name = player.display_name || player.name || '?';
    const avatarUrl = player.avatar_url || '';
    const personal = isOwnPlayer(player);
    const gIdx = groupIndex(group);

    if (!el.cer) {
      commitVisualReveal(player, group, slot, personal);
      document.dispatchEvent(new CustomEvent('draw:reveal', { detail: { name, group, slot, personal } }));
      done();
      return;
    }

    // Dramatic broadcast pacing (+1.5s–2s extra suspense) + organizer's reveal_delay_s sync.
    // Always plays the drum spin & reveal even on desktop/OBS background capture or Windows reduced-motion laptops.
    const extraDelayMs = fast ? 0 : Math.max(0, Number(state.revealDelayS || 0)) * 1000;
    const introMs = fast ? 150 : 350;
    const spinMs = fast ? 1300 : 3900;
    const lockMs = (fast ? 350 : 1050) + extraDelayMs;
    const holdMs = personal ? 3800 : (fast ? 1200 : 3000);

    const others = (poolSnapshot || []).filter(p => p && p.name !== name);
    const totalRows = 32;
    const winIdx = 26;
    const rows = Array.from({ length: totalRows }, (_, i) => {
      if (i === winIdx) return { name, avatar_url: avatarUrl, win: true };
      if (!others.length) return { name, avatar_url: avatarUrl, win: false };
      return others[i % others.length];
    });

    el.cer.dataset.personal = '0';
    el.cer.dataset.g = String(gIdx);
    el.cer.dataset.phase = 'intro';
    if (el.cerStep) el.cerStep.textContent = 'Pick ' + drawnCount + ' of ' + total;
    if (el.cerAsk) el.cerAsk.textContent = 'Drawing next player…';

    el.drumStrip.style.transition = 'none';
    el.drumStrip.style.transform = 'translateY(0)';
    el.drumStrip.innerHTML = rows.map(r => {
      const tone = toneOf(r.name);
      const init = esc(initialsOf(r.name));
      const imgTag = r.avatar_url ? '<img class="pt-img" src="' + esc(r.avatar_url) + '" alt="" style="opacity:1">' : '';
      return (
        '<div class="drum-row' + (r.win ? ' is-winner' : '') + '">' +
        '<span class="pt" data-tone="' + tone + '" data-img="' + (r.avatar_url ? '1' : '0') + '">' +
        '<span class="pt-mono">' + init + '</span>' + imgTag + '</span>' +
        '<span class="dn">' + esc(r.name) + '</span></div>'
      );
    }).join('');

    // Measure unscaled CSS layout pixels so @keyframes cerIn scale(.97 -> 1.0) never shifts stop position
    const winEl = el.drumStrip.children[winIdx];
    const rowH = winEl?.offsetHeight || el.drumStrip.firstElementChild?.offsetHeight || 64;
    const drumH = el.drum?.clientHeight || (rowH * 5);
    const targetY = (winEl ? winEl.offsetTop : winIdx * rowH) - (drumH - rowH) / 2;

    // Force initial layout commit so Chromium/Edge/Safari never skips the CSS transform transition
    void el.drumStrip.offsetHeight;

    // Phase 2: Spin + Decelerating Tick SFX
    scheduleTimer(() => {
      if (gen !== state.revealGen) return;
      el.cer.dataset.phase = 'spin';
      emitPhase('anticipation', { durationMs: spinMs, name, group });
      void el.drumStrip.offsetHeight;
      el.drumStrip.style.transition = 'transform ' + spinMs + 'ms cubic-bezier(.10, .86, .16, 1)';
      el.drumStrip.style.transform = 'translateY(' + (-targetY) + 'px)';

      // Schedule decelerating ticks matching the 3.9s reel slowdown
      if (!fast) {
        const tickTimes = [140, 260, 390, 530, 690, 870, 1080, 1320, 1590, 1900, 2260, 2680, 3160, 3680];
        tickTimes.forEach(ms => {
          scheduleTimer(() => { if (gen === state.revealGen) emitPhase('tick', {}); }, ms);
        });
      }
    }, introMs);

    // Phase 3: Minimalistic Visual Lock-In Suspense (SVG Radial Ring + Scanning Group Orbs — zero verbose text)
    scheduleTimer(() => {
      if (gen !== state.revealGen) return;
      el.cer.dataset.phase = 'lock';
      if (el.cerAsk) el.cerAsk.textContent = 'PLAYER SELECTED';
      emitPhase('tick', {});
      if (el.cerLockNote) {
        const groups = state.session?.groups || ['A', 'B', 'C', 'D'];
        const orbsHtml = '<div class="lock-orbs">' + groups.map((g, idx) => (
          '<span class="lock-orb" data-g="' + (idx % 8) + '" style="--i:' + idx + '">' + esc(g) + '</span>'
        )).join('') + '</div>';
        if (extraDelayMs > 0) {
          const secs = Math.ceil(lockMs / 1000);
          el.cerLockNote.innerHTML =
            '<div class="lock-ring" aria-label="' + secs + '">' +
            '<svg viewBox="0 0 44 44" aria-hidden="true">' +
            '<circle class="lr-track" cx="22" cy="22" r="19"/>' +
            '<circle class="lr-arc" id="bc-lr-arc" cx="22" cy="22" r="19"/>' +
            '</svg>' +
            '<b id="bc-lr-num">' + secs + '</b>' +
            '</div>' + orbsHtml;
          const arc = document.getElementById('bc-lr-arc');
          if (arc) {
            arc.style.transition = 'none';
            arc.style.strokeDashoffset = '0';
            void arc.getBoundingClientRect();
            arc.style.transition = 'stroke-dashoffset ' + lockMs + 'ms linear';
            arc.style.strokeDashoffset = '119.38';
          }
          for (let s = secs - 1; s >= 1; s--) {
            scheduleTimer(() => {
              if (gen === state.revealGen) {
                const numEl = document.getElementById('bc-lr-num');
                if (numEl) numEl.textContent = String(s);
                emitPhase('tick', {});
              }
            }, (secs - s) * 1000);
          }
        } else {
          el.cerLockNote.innerHTML = orbsHtml;
        }
      }
    }, introMs + spinMs);

    // Phase 4: Pure Visual Broadcast Reveal (drum instantly removed — ZERO overlap/ghosting!)
    scheduleTimer(() => {
      if (gen !== state.revealGen) return;
      if (el.drumStrip) { el.drumStrip.style.transition = 'none'; el.drumStrip.innerHTML = ''; }
      el.cer.dataset.personal = personal ? '1' : '0';
      el.cer.dataset.g = String(gIdx);
      el.cer.dataset.phase = 'reveal';

      setPortrait(el.cerPt, name, avatarUrl, null);
      if (el.cerName) el.cerName.textContent = name;
      if (el.cerBoard) {
        const groups = state.session?.groups || [group];
        const gSize = Number(state.session?.group_size || 5);
        const assigns = state.session?.assignments || {};
        el.cerBoard.dataset.count = String(groups.length);
        el.cerBoard.innerHTML = groups.map((g, idx) => {
          const isTarget = g === group;
          const count = (assigns[g] || []).length;
          const pips = Array.from({ length: gSize }, (_, pi) => {
            if (isTarget && pi === slot - 1) return '<i class="hit"></i>';
            if (pi < count) return '<i class="filled"></i>';
            return '<i></i>';
          }).join('');
          return (
            '<div class="cv-tile' + (isTarget ? ' is-target' : '') + '" data-g="' + (idx % 8) + '">' +
            '<span class="cv-badge">' + esc(g) + '</span>' +
            '<span class="cv-pips">' + pips + '</span>' +
            '</div>'
          );
        }).join('');
      }

      burstConfetti(gIdx, personal);
      emitPhase(personal ? 'celebrate' : 'reveal', { name, group, slot, personal });
      document.dispatchEvent(new CustomEvent('draw:reveal', { detail: { name, group, slot, personal } }));
      if (el.liveRegion) el.liveRegion.textContent = name + ' placed in Group ' + group;

      commitVisualReveal(player, group, slot, personal);
    }, introMs + spinMs + lockMs);

    // Phase 5: Clean Dismissal back to 2x2 Board
    scheduleTimer(() => {
      if (gen !== state.revealGen) return;
      el.cer.dataset.phase = 'idle';
      el.cer.dataset.personal = '0';
      scheduleTimer(() => {
        if (gen !== state.revealGen) return;
        el.drumStrip.innerHTML = '';
        done();
      }, 260);
    }, introMs + spinMs + lockMs + holdMs);
  }

  function commitVisualReveal(player, group, slot, personal) {
    state.lastDrawn = { player, group, slot };
    renderHeroSpotlight(player, group, slot);
    renderBoard(group, slot);
    updateOwnDock(personal);

    const card = el.grid?.querySelector('.gc[data-group="' + CSS.escape(group) + '"]');
    if (card) {
      card.classList.add('receiving');
      setTimeout(() => card.classList.remove('receiving'), 1500);
    }
  }

  function renderCompleteInfo(hash, totalMatches) {
    const s = state.session;
    if (el.doneStats && s) {
      const parts = [
        (s.groups?.length || 0) + ' Groups',
        (s.drawn_count || s.total || 0) + ' Players',
      ];
      if (totalMatches) parts.push(totalMatches + ' Matches');
      el.doneStats.textContent = parts.join(' · ');
    }
    if (el.record) {
      el.record.hidden = !hash;
      if (hash && el.recordHash) el.recordHash.textContent = hash;
    }
  }

  // ── WebSocket Handlers ─────────────────────────────────────────────────
  function rebuildPool(s) {
    const seen = new Set();
    const list = [];
    const add = p => {
      const n = p.display_name || p.name;
      if (n && !seen.has(n)) { seen.add(n); list.push({ name: n, avatar_url: p.avatar_url || '' }); }
    };
    for (const players of Object.values(s.assignments || {})) (players || []).forEach(add);
    (s.queue || []).forEach(add);
    state.poolPlayers = list;
  }

  function applyRevealDelay(cfg) {
    if (cfg && typeof cfg.reveal_delay_s === 'number' && cfg.reveal_delay_s >= 0) {
      state.revealDelayS = Math.min(15, Math.floor(cfg.reveal_delay_s));
    }
  }

  function onSnapshot(s) {
    window.__lastDrawSnapshot = s || null;
    cancelCeremony();
    if (!s) {
      state.session = null;
      state.lastDrawn = null;
      state.revealDelayS = 0;
      setStageState('waiting');
      updateProgress();
      updateOwnDock(false);
      return;
    }
    state.session = s;
    applyRevealDelay(s.broadcast_config);
    rebuildPool(s);
    if (s.viewer_count != null) onViewerCount({ count: s.viewer_count });

    state.lastDrawn = null;
    for (const [g, list] of Object.entries(s.assignments || {})) {
      if (list && list.length) state.lastDrawn = { player: list[list.length - 1], group: g, slot: list.length };
    }

    updateProgress();
    updateOwnDock(false);
    renderBoard();

    if (s.finalized) {
      setStageState('complete');
      renderCompleteInfo(s.seed_hash || null, s.total_matches || 0);
    } else {
      setStageState('live');
      if (state.lastDrawn) renderHeroSpotlight(state.lastDrawn.player, state.lastDrawn.group, state.lastDrawn.slot);
      else renderHeroEmpty();
    }
  }

  function onSessionOpen(msg) {
    cancelCeremony();
    const assignments = {};
    (msg.groups || []).forEach(g => { assignments[g] = []; });
    let drawnCount = 0;
    if (msg.pre_assigned) {
      Object.entries(msg.pre_assigned).forEach(([g, list]) => {
        if (!Array.isArray(list)) return;
        assignments[g] = list.slice();
        drawnCount += list.length;
      });
    }
    state.session = {
      groups: msg.groups || [],
      group_size: msg.group_size || 4,
      assignments,
      drawn_count: drawnCount,
      total: msg.total || 0,
      queue: msg.queue || [],
      finalized: false,
      broadcast_config: msg.broadcast_config || null,
    };
    window.__lastDrawSnapshot = state.session;
    applyRevealDelay(msg.broadcast_config);
    state.lastDrawn = null;
    rebuildPool(state.session);
    setStageState('live');
    if (state.ceremony) state.ceremony.scene = previewScene || 'draw';
    renderCeremonyScene();
    updateProgress();
    updateOwnDock(false);
    renderHeroEmpty();
    renderBoard();
    emitPhase('open', { total: state.session.total });
  }

  function onPlayerDrawn(msg) {
    const player = msg.player || {};
    const group = msg.assigned_group;
    const slot = msg.group_slot || msg.group_count || 1;
    const name = player.display_name || player.name || '?';

    const poolSnapshot = state.poolPlayers.slice();
    if (!poolSnapshot.some(p => p.name === name)) poolSnapshot.push({ name, avatar_url: player.avatar_url || '' });

    if (state.session) {
      if (!state.session.assignments[group]) state.session.assignments[group] = [];
      state.session.assignments[group].push(player);
      state.session.drawn_count = msg.drawn_count;
      state.session.total = msg.total;
    }
    state.poolPlayers = state.poolPlayers.filter(p => p.name !== name);

    setStageState('live');
    if (state.ceremony) state.ceremony.scene = previewScene || 'draw';
    renderCeremonyScene();
    updateProgress();
    syncStatusPill();
    enqueueReveal({ player, group, slot, drawnCount: msg.drawn_count || 0, total: msg.total || 0, poolSnapshot });
  }

  function onBulkDrawn(msg) {
    cancelCeremony();
    const prevOwn = state.ownGroup;
    if (msg.session) {
      onSnapshot(msg.session);
      if (state.ownGroup && state.ownGroup !== prevOwn) { state.ownGroup = prevOwn; updateOwnDock(true); }
      return;
    }
    (msg.results || []).forEach(r => {
      if (state.session && r.player && r.assigned_group) {
        if (!state.session.assignments[r.assigned_group]) state.session.assignments[r.assigned_group] = [];
        state.session.assignments[r.assigned_group].push(r.player);
        state.lastDrawn = { player: r.player, group: r.assigned_group, slot: r.group_slot };
      }
    });
    if (state.session) {
      state.session.drawn_count = msg.drawn_count ?? state.session.drawn_count;
      state.session.total = msg.total ?? state.session.total;
    }
    updateProgress();
    updateOwnDock(true);
    if (state.lastDrawn) renderHeroSpotlight(state.lastDrawn.player, state.lastDrawn.group, state.lastDrawn.slot);
    renderBoard();
    syncStatusPill();
  }

  function onDrawComplete(msg) {
    cancelCeremony();
    emitPhase('finalize', {});
    if (msg.session) { onSnapshot(msg.session); return; }
    if (state.session) state.session.finalized = true;
    setStageState('complete');
    renderCompleteInfo(msg.seed_hash || null, msg.total_matches || 0);
    updateOwnDock(false);
    renderBoard();
  }

  function onDrawAborted() {
    cancelCeremony();
    state.session = null;
    state.lastDrawn = null;
    window.__lastDrawSnapshot = null;
    setStageState('waiting');
    updateProgress();
    updateOwnDock(false);
  }

  function onViewerCount(msg) {
    const n = Number(msg.count || 0);
    if (el.viewersNum) el.viewersNum.textContent = String(n);
    if (el.viewers) el.viewers.hidden = n <= 0 || isCleanFeed;
  }

  function handleMessage(msg) {
    document.dispatchEvent(new CustomEvent('draw:msg', { detail: msg }));
    switch (msg.type) {
      case 'draw_session_snapshot': onSnapshot(msg.session); if (msg.ceremony) applyCeremony(msg.ceremony); break;
      case 'scene_change':          if (msg.ceremony) applyCeremony(msg.ceremony); break;
      case 'draw_session_open':     onSessionOpen(msg); break;
      case 'player_drawn':          onPlayerDrawn(msg); break;
      case 'player_override':
      case 'draw_undone':           cancelCeremony(); if (msg.session) onSnapshot(msg.session); else state.ws?.send(JSON.stringify({ action: 'snapshot' })); break;
      case 'draw_complete':         if (msg.ceremony) applyCeremony(msg.ceremony); if (state.ceremony) state.ceremony.scene = previewScene || 'groups'; onDrawComplete(msg); renderCeremonyScene(); break;
      case 'draw_aborted':          onDrawAborted(); break;
      case 'bulk_drawn':            onBulkDrawn(msg); break;
      case 'viewer_count':          onViewerCount(msg); break;
      case 'broadcast_update':      applyRevealDelay(msg.broadcast_config); break;
    }
  }

  const WS_URL = (window.location.protocol === 'https:' ? 'wss://' : 'ws://') +
    window.location.host + '/ws/tournament/' + TOURNAMENT_ID + '/group-draw/';

  function connect() {
    clearTimeout(state.reconnectTimer);
    root.dataset.conn = 'wait';
    syncStatusPill();
    try { state.ws = new WebSocket(WS_URL); } catch (_) {
      root.dataset.conn = 'down'; syncStatusPill(); state.reconnectTimer = setTimeout(connect, 2500); return;
    }
    state.ws.onopen = () => { root.dataset.conn = 'up'; syncStatusPill(); };
    state.ws.onclose = () => { root.dataset.conn = 'down'; syncStatusPill(); state.reconnectTimer = setTimeout(connect, 2500); };
    state.ws.onerror = () => { root.dataset.conn = 'down'; syncStatusPill(); };
    state.ws.onmessage = e => { try { handleMessage(JSON.parse(e.data)); } catch (_) {} };
  }

  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) {
      if (root.dataset.state === 'live') requestWakeLock();
      if (state.revealing || state.revealQueue.length > 0) return;
      if (state.ws && state.ws.readyState === WebSocket.OPEN) state.ws.send(JSON.stringify({ action: 'snapshot' }));
      else if (!state.ws || state.ws.readyState === WebSocket.CLOSED) connect();
    }
  });
  window.addEventListener('pagehide', releaseWakeLock);

  syncFullscreenBtn();
  connect();
})();
