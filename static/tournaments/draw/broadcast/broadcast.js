/* OwnLobby Live Draw spectator broadcast engine.
 *
 * Server-authoritative: every draw outcome commits immediately to `state.session`, independent of
 * presentation animations. Rapid draws queue cleanly; reconnect/undo/bulk/finalize/abort always
 * snap to authoritative server state without stale overlays.
 */
(function () {
  'use strict';

  const root = document.getElementById('bc-root');
  if (!root) return;

  const TOURNAMENT_ID = Number(root.dataset.tournamentId);
  const TOURNAMENT_NAME = root.dataset.tournamentName || 'Live Draw';
  const HUB_URL = root.dataset.hubUrl || '';
  const START_ISO = root.dataset.startIso || '';
  const ownRegs = new Set(JSON.parse(root.dataset.ownRegs || '[]').map(String));

  const params = new URLSearchParams(window.location.search);
  const isCleanFeed = params.get('broadcast') === '1';
  const chromaParam = isCleanFeed ? params.get('chroma') : null;
  const isEmbedded = params.get('embed') === '1';

  if (isCleanFeed) root.classList.add('bc--clean');
  if (isEmbedded) root.classList.add('bc--embed');
  if (chromaParam === 'green' || chromaParam === 'true') {
    document.documentElement.style.background = '#00b140';
    document.body.style.background = '#00b140';
    root.style.background = '#00b140';
  } else if (chromaParam === 'magenta' || chromaParam === 'pink') {
    document.documentElement.style.background = '#ff00ff';
    document.body.style.background = '#ff00ff';
    root.style.background = '#ff00ff';
  }

  // ── Bilingual copy (English + Bangla) ──────────────────────────────────
  const COPY = {
    en: {
      sub: 'Group Draw Ceremony',
      waiting: 'Waiting',
      live: 'Live',
      awaitingFinalize: 'Confirming',
      complete: 'Final',
      reconnecting: 'Reconnecting…',
      waitTitle: 'Draw starts soon',
      waitScheduled: 'Scheduled ceremony',
      waitSub: 'Stay on this screen — the ceremony starts automatically',
      reminder: 'Add calendar reminder',
      days: 'Days', hrs: 'Hrs', min: 'Min', sec: 'Sec',
      groupsLabel: 'Groups',
      playersLabel: 'Players',
      drawnLabel: 'Drawn',
      awaitingPick: 'Awaiting first pick…',
      allPlaced: 'All players placed — confirming groups…',
      finalTitle: 'Groups confirmed',
      finalSub: 'All participants have been assigned to their groups',
      fixturesSuffix: 'matches',
      groupWord: 'Group',
      topQualify: 'Top {n} advance',
      youBadge: 'YOU',
      myGroupWaiting: 'Waiting for your draw',
      myGroupWaitingNote: 'We will highlight your group the moment you are drawn',
      myGroupTitle: 'Your Group: {g}',
      myGroupProvisional: 'Provisional until the organizer confirms the draw',
      myGroupFinal: 'Confirmed — view your matches in the Tournament Hub',
      viewMyGroup: 'My Group',
      openHub: 'Hub',
      selecting: 'Selecting participant…',
      selected: 'Drawn into',
      youDrawn: 'You have been drawn',
      yourGroupIs: 'Your group is',
      pickStep: 'Pick {n} of {t}',
      verifyRecord: 'Verify draw record',
      verifyExplain: 'SHA-256 digest of the official group assignments.',
      fullscreenEnter: 'Full screen',
      fullscreenExit: 'Exit full screen',
      soundOn: 'Sound on',
      soundOff: 'Enable sound',
      tapForSound: 'Tap for broadcast sound',
      langToggle: 'বাং',
    },
    bn: {
      sub: 'গ্রুপ ড্র অনুষ্ঠান',
      waiting: 'অপেক্ষায়',
      live: 'লাইভ',
      awaitingFinalize: 'নিশ্চিত হচ্ছে',
      complete: 'চূড়ান্ত',
      reconnecting: 'পুনরায় সংযুক্ত হচ্ছে…',
      waitTitle: 'ড্র শীঘ্রই শুরু হবে',
      waitScheduled: 'নির্ধারিত ড্র সময়',
      waitSub: 'এই পেজে থাকুন — ড্র শুরু হলে স্বয়ংক্রিয়ভাবে দেখা যাবে',
      reminder: 'ক্যালেন্ডারে রিমাইন্ডার যোগ করুন',
      days: 'দিন', hrs: 'ঘণ্টা', min: 'মিনিট', sec: 'সেকেন্ড',
      groupsLabel: 'গ্রুপ',
      playersLabel: 'খেলোয়াড়',
      drawnLabel: 'ড্র হয়েছে',
      awaitingPick: 'প্রথম নির্বাচনের অপেক্ষায়…',
      allPlaced: 'সবাইকে গ্রুপে রাখা হয়েছে — চূড়ান্ত হচ্ছে…',
      finalTitle: 'গ্রুপ চূড়ান্ত হয়েছে',
      finalSub: 'সকল খেলোয়াড়ের গ্রুপ নির্ধারিত হয়েছে',
      fixturesSuffix: 'ম্যাচ',
      groupWord: 'গ্রুপ',
      topQualify: 'শীর্ষ {n} পরের রাউন্ডে',
      youBadge: 'আপনি',
      myGroupWaiting: 'আপনার ড্র-এর অপেক্ষায়',
      myGroupWaitingNote: 'আপনার নাম উঠলেই আপনার গ্রুপ হাইলাইট হবে',
      myGroupTitle: 'আপনার গ্রুপ: {g}',
      myGroupProvisional: 'আয়োজক চূড়ান্ত না করা পর্যন্ত এটি অস্থায়ী',
      myGroupFinal: 'চূড়ান্ত — টুর্নামেন্ট হাবে আপনার ম্যাচ দেখুন',
      viewMyGroup: 'আমার গ্রুপ',
      openHub: 'হাব',
      selecting: 'খেলোয়াড় নির্বাচন হচ্ছে…',
      selected: 'নির্বাচিত গ্রুপ',
      youDrawn: 'আপনি নির্বাচিত হয়েছেন',
      yourGroupIs: 'আপনার গ্রুপ',
      pickStep: 'নির্বাচন {n} / {t}',
      verifyRecord: 'ড্র রেকর্ড যাচাই',
      verifyExplain: 'অফিশিয়াল গ্রুপ অ্যাসাইনমেন্টের SHA-256 হ্যাশ।',
      fullscreenEnter: 'ফুল স্ক্রিন',
      fullscreenExit: 'বের হন',
      soundOn: 'সাউন্ড চালু',
      soundOff: 'সাউন্ড চালু করুন',
      tapForSound: 'সাউন্ড চালু করতে ট্যাপ করুন',
      langToggle: 'EN',
    },
  };

  let lang = 'en';
  try {
    const saved = localStorage.getItem('ol-draw-lang');
    if (saved === 'bn' || saved === 'en') lang = saved;
  } catch (_) {}

  function t(key, vars) {
    let str = (COPY[lang] && COPY[lang][key]) || COPY.en[key] || key;
    if (vars) {
      Object.keys(vars).forEach(k => { str = str.replace('{' + k + '}', vars[k]); });
    }
    return str;
  }

  // ── DOM References ─────────────────────────────────────────────────────
  const $ = id => document.getElementById(id);
  const el = {
    sub: $('bc-sub'),
    pillText: $('bc-pill-text'),
    langBtn: $('bc-lang'),
    fsBtn: $('bc-fs'),
    fsIcoEnter: $('bc-fs-enter'),
    fsIcoExit: $('bc-fs-exit'),
    seam: $('bc-seam'),
    waitTitle: $('bc-wait-title'),
    waitSub: $('bc-wait-sub'),
    countdown: $('bc-countdown'),
    reminder: $('bc-reminder'),
    spotPortrait: $('bc-spot-pt'),
    spotName: $('bc-spot-name'),
    spotMeta: $('bc-spot-meta'),
    drawnNum: $('bc-drawn'),
    totalNum: $('bc-total'),
    drawnLabel: $('bc-drawn-label'),
    viewers: $('bc-viewers'),
    viewersNum: $('bc-viewers-num'),
    doneTitle: $('bc-done-title'),
    doneSub: $('bc-done-sub'),
    doneStats: $('bc-done-stats'),
    tabs: $('bc-tabs'),
    track: $('bc-track'),
    meDock: $('bc-me'),
    meCrest: $('bc-me-crest'),
    meTitle: $('bc-me-title'),
    meNote: $('bc-me-note'),
    meJump: $('bc-me-jump'),
    meHub: $('bc-me-hub'),
    record: $('bc-record'),
    recordLabel: $('bc-record-label'),
    recordHash: $('bc-record-hash'),
    recordExplain: $('bc-record-explain'),
    cer: $('bc-cer'),
    cerStep: $('bc-cer-step'),
    cerAsk: $('bc-cer-ask'),
    drum: $('bc-drum'),
    drumStrip: $('bc-drum-strip'),
    cerPt: $('bc-cer-pt'),
    cerName: $('bc-cer-name'),
    cerGroupWrap: $('bc-cer-group'),
    cerCrest: $('bc-cer-crest'),
    cerGroupLabel: $('bc-cer-group-label'),
    cerGroupName: $('bc-cer-group-name'),
    cerYou: $('bc-cer-you'),
    cerSub: $('bc-cer-sub'),
    confetti: $('bc-confetti'),
    liveRegion: $('bc-live-sr'),
  };

  // ── State ──────────────────────────────────────────────────────────────
  const state = {
    session: null,
    activeGroup: null,
    ownGroup: null,
    poolNames: [],
    revealQueue: [],
    revealing: false,
    revealGen: 0,
    timers: [],
    ws: null,
    reconnectTimer: null,
    wakeLock: null,
    lastDrawn: null,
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

  function crestSVG(letter, gIdx) {
    const g = gIdx != null ? gIdx : groupIndex(letter);
    const label = esc(String(letter || '?').slice(0, 3));
    return (
      '<svg class="crest" data-g="' + g + '" viewBox="0 0 64 72" aria-hidden="true">' +
      '<path class="c-fill" d="M32 3 L60 13 V37 C60 53 47 64 32 69 C17 64 4 53 4 37 V13 Z"/>' +
      '<path class="c-in" d="M32 8 L55 16 V36 C55 49 44 59 32 63 C20 59 9 49 9 36 V16 Z"/>' +
      '<text x="32" y="38">' + label + '</text>' +
      '</svg>'
    );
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

  function announceSR(text) {
    if (el.liveRegion) el.liveRegion.textContent = text;
  }

  function emitPhase(phase, detail) {
    document.dispatchEvent(new CustomEvent('draw:phase', { detail: Object.assign({ phase }, detail || {}) }));
  }

  // ── Language application ───────────────────────────────────────────────
  function applyCopy() {
    document.documentElement.lang = lang;
    if (el.sub) el.sub.textContent = t('sub');
    if (el.langBtn) {
      el.langBtn.textContent = t('langToggle');
      el.langBtn.setAttribute('aria-label', lang === 'en' ? 'Switch to Bangla' : 'Switch to English');
    }
    if (el.waitTitle) el.waitTitle.textContent = START_ISO ? t('waitScheduled') : t('waitTitle');
    if (el.waitSub) el.waitSub.textContent = t('waitSub');
    if (el.reminder) el.reminder.textContent = t('reminder');
    if (el.drawnLabel) el.drawnLabel.textContent = t('drawnLabel');
    if (el.doneTitle) el.doneTitle.textContent = t('finalTitle');
    if (el.doneSub) el.doneSub.textContent = t('finalSub');
    if (el.meJump) el.meJump.textContent = t('viewMyGroup');
    if (el.meHub) el.meHub.textContent = t('openHub');
    if (el.recordLabel) el.recordLabel.textContent = t('verifyRecord');
    if (el.recordExplain) el.recordExplain.textContent = t('verifyExplain');
    if (el.cerYou) el.cerYou.textContent = t('youBadge');
    syncStatusPill();
    updateOwnDock(false);
    if (state.lastDrawn) {
      renderSpotlight(state.lastDrawn.player, state.lastDrawn.group);
    } else if (state.session) {
      renderEmptySpotlight();
    }
    if (state.session) renderBoard();
    syncFullscreenBtn();
  }

  if (el.langBtn) {
    el.langBtn.addEventListener('click', () => {
      lang = lang === 'en' ? 'bn' : 'en';
      try { localStorage.setItem('ol-draw-lang', lang); } catch (_) {}
      applyCopy();
    });
  }

  // ── Fullscreen + Theater fallback + Wake Lock ──────────────────────────
  function isFullscreenActive() {
    return !!(document.fullscreenElement || document.webkitFullscreenElement || root.classList.contains('theater'));
  }

  function syncFullscreenBtn() {
    if (!el.fsBtn) return;
    const active = isFullscreenActive();
    el.fsBtn.setAttribute('aria-pressed', String(active));
    el.fsBtn.setAttribute('aria-label', active ? t('fullscreenExit') : t('fullscreenEnter'));
    if (el.fsIcoEnter) el.fsIcoEnter.hidden = active;
    if (el.fsIcoExit) el.fsIcoExit.hidden = !active;
  }

  async function toggleFullscreen() {
    if (isFullscreenActive()) {
      root.classList.remove('theater');
      try {
        if (document.fullscreenElement && document.exitFullscreen) await document.exitFullscreen();
        else if (document.webkitFullscreenElement && document.webkitExitFullscreen) document.webkitExitFullscreen();
      } catch (_) {}
      syncFullscreenBtn();
      return;
    }
    try {
      if (document.fullscreenEnabled && document.documentElement.requestFullscreen) {
        await document.documentElement.requestFullscreen();
      } else if (document.documentElement.webkitRequestFullscreen) {
        document.documentElement.webkitRequestFullscreen();
      } else {
        root.classList.add('theater');
      }
    } catch (_) {
      root.classList.add('theater');
    }
    syncFullscreenBtn();
  }

  if (el.fsBtn) el.fsBtn.addEventListener('click', toggleFullscreen);
  document.addEventListener('fullscreenchange', syncFullscreenBtn);
  document.addEventListener('webkitfullscreenchange', syncFullscreenBtn);
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && root.classList.contains('theater')) {
      root.classList.remove('theater');
      syncFullscreenBtn();
    }
  });

  async function requestWakeLock() {
    if (!navigator.wakeLock || document.hidden) return;
    if (state.wakeLock && !state.wakeLock.released) return;
    try { state.wakeLock = await navigator.wakeLock.request('screen'); } catch (_) {}
  }

  function releaseWakeLock() {
    if (state.wakeLock && !state.wakeLock.released) {
      try { state.wakeLock.release(); } catch (_) {}
    }
    state.wakeLock = null;
  }

  // ── Waiting Countdown & Calendar Reminder ──────────────────────────────
  if (START_ISO && el.countdown) {
    const targetMs = Date.parse(START_ISO);
    if (!Number.isNaN(targetMs)) {
      const renderCountdown = () => {
        const diff = Math.max(0, Math.floor((targetMs - Date.now()) / 1000));
        if (diff <= 0) {
          el.countdown.hidden = true;
          return;
        }
        el.countdown.hidden = false;
        const d = Math.floor(diff / 86400);
        const h = Math.floor((diff % 86400) / 3600);
        const m = Math.floor((diff % 3600) / 60);
        const s = diff % 60;
        const pad = n => String(n).padStart(2, '0');
        const cells = d > 0
          ? [[d, t('days')], [pad(h), t('hrs')], [pad(m), t('min')]]
          : [[pad(h), t('hrs')], [pad(m), t('min')], [pad(s), t('sec')]];
        el.countdown.innerHTML = cells.map(([v, l]) => '<div><b>' + v + '</b><span>' + esc(l) + '</span></div>').join('');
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
      const blob = new Blob([ics], { type: 'text/calendar;charset=utf-8' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = 'ownlobby-live-draw.ics';
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(a.href), 30000);
    });
  }

  // ── Status & Progress ──────────────────────────────────────────────────
  function syncStatusPill() {
    if (!el.pillText) return;
    if (root.dataset.conn === 'down') {
      el.pillText.textContent = t('reconnecting');
      return;
    }
    const st = root.dataset.state || 'waiting';
    if (st === 'complete') el.pillText.textContent = t('complete');
    else if (st === 'live') {
      const s = state.session;
      const doneAll = s && s.total > 0 && s.drawn_count >= s.total && !s.finalized;
      el.pillText.textContent = doneAll ? t('awaitingFinalize') : t('live');
    } else {
      el.pillText.textContent = t('waiting');
    }
  }

  function setStageState(nextState) {
    root.dataset.state = nextState;
    syncStatusPill();
    if (nextState === 'live') requestWakeLock();
    else releaseWakeLock();
  }

  function updateProgress() {
    const s = state.session;
    const drawn = s ? Number(s.drawn_count || 0) : 0;
    const total = s ? Number(s.total || 0) : 0;
    const pct = total > 0 ? Math.min(1, drawn / total) : 0;
    if (el.seam) el.seam.style.setProperty('--p', pct.toFixed(4));
    if (el.drawnNum) el.drawnNum.textContent = String(drawn);
    if (el.totalNum) el.totalNum.textContent = String(total);
  }

  function renderEmptySpotlight() {
    const s = state.session;
    const doneAll = s && s.total > 0 && s.drawn_count >= s.total && !s.finalized;
    if (el.spotPortrait) el.spotPortrait.hidden = true;
    if (el.spotName) {
      el.spotName.textContent = doneAll ? t('allPlaced') : t('awaitingPick');
      el.spotName.classList.add('spot-empty');
    }
    if (el.spotMeta) el.spotMeta.innerHTML = '';
  }

  function renderSpotlight(player, groupLetter) {
    if (!player) { renderEmptySpotlight(); return; }
    const name = player.display_name || player.name || '?';
    const gIdx = groupIndex(groupLetter);
    if (el.spotPortrait) {
      el.spotPortrait.hidden = false;
      setPortrait(el.spotPortrait, name, player.avatar_url || '', 64);
    }
    if (el.spotName) {
      el.spotName.textContent = name;
      el.spotName.classList.remove('spot-empty');
    }
    if (el.spotMeta) {
      el.spotMeta.innerHTML =
        crestSVG(groupLetter, gIdx) +
        '<span>' + esc(t('groupWord') + ' ' + groupLetter) + '</span>' +
        (isOwnPlayer(player) ? '<span class="you">' + esc(t('youBadge')) + '</span>' : '');
      const svg = el.spotMeta.querySelector('.crest');
      if (svg) svg.style.setProperty('--cz', '24px');
    }
  }

  // ── Personal "My Group" Dock ───────────────────────────────────────────
  function findOwnGroup() {
    if (isCleanFeed || !ownRegs.size || !state.session?.assignments) return null;
    for (const [g, players] of Object.entries(state.session.assignments)) {
      if ((players || []).some(isOwnPlayer)) return g;
    }
    return null;
  }

  function updateOwnDock(celebrate) {
    if (!el.meDock) return;
    if (isCleanFeed || !ownRegs.size) {
      el.meDock.hidden = true;
      return;
    }
    const prev = state.ownGroup;
    const g = findOwnGroup();
    state.ownGroup = g;
    el.meDock.hidden = false;

    if (g) {
      const gIdx = groupIndex(g);
      if (el.meCrest) el.meCrest.innerHTML = crestSVG(g, gIdx);
      if (el.meTitle) el.meTitle.textContent = t('myGroupTitle', { g });
      if (el.meNote) el.meNote.textContent = state.session?.finalized ? t('myGroupFinal') : t('myGroupProvisional');
      if (el.meJump) el.meJump.hidden = false;
      if (el.meHub) el.meHub.classList.toggle('btn--gold', !!state.session?.finalized);
      if (celebrate && g !== prev) {
        el.meDock.classList.remove('pulse');
        void el.meDock.offsetWidth;
        el.meDock.classList.add('pulse');
        if (!reducedMotion() && !document.hidden && navigator.vibrate) {
          try { navigator.vibrate([90, 50, 140]); } catch (_) {}
        }
      }
    } else {
      if (el.meCrest) el.meCrest.innerHTML = crestSVG('?', 0);
      if (el.meTitle) el.meTitle.textContent = t('myGroupWaiting');
      if (el.meNote) el.meNote.textContent = t('myGroupWaitingNote');
      if (el.meJump) el.meJump.hidden = true;
      if (el.meHub) el.meHub.classList.remove('btn--gold');
    }
  }

  if (el.meJump) {
    el.meJump.addEventListener('click', () => {
      if (state.ownGroup) focusGroupCard(state.ownGroup, true);
    });
  }

  // ── Board (Group Tabs + Snappable Cards) ───────────────────────────────
  function focusGroupCard(gLetter, smooth) {
    state.activeGroup = gLetter;
    if (el.tabs) {
      el.tabs.querySelectorAll('.tab').forEach(btn => {
        btn.setAttribute('aria-selected', String(btn.dataset.group === gLetter));
      });
    }
    const card = el.track?.querySelector('.gc[data-group="' + CSS.escape(gLetter) + '"]');
    if (card) {
      card.scrollIntoView({
        behavior: smooth && !reducedMotion() ? 'smooth' : 'instant',
        inline: 'center',
        block: 'nearest',
      });
    }
  }

  function renderBoard(freshGroup, freshSlot) {
    const s = state.session;
    if (!s || !el.track || !el.tabs) return;
    const groups = s.groups || [];
    const groupSize = Number(s.group_size || 4);
    const assignments = s.assignments || {};
    const advancement = s.advancement || {};

    if (!state.activeGroup || !groups.includes(state.activeGroup)) {
      state.activeGroup = state.ownGroup || groups[0] || null;
    }

    // Tabs (mobile)
    el.tabs.innerHTML = groups.map((g, idx) => {
      const players = assignments[g] || [];
      const mine = state.ownGroup === g ? '1' : '0';
      const selected = state.activeGroup === g ? 'true' : 'false';
      return (
        '<button type="button" role="tab" class="tab" data-group="' + esc(g) + '" data-mine="' + mine + '" aria-selected="' + selected + '">' +
        crestSVG(g, idx % 8) +
        '<span>' + esc(t('groupWord') + ' ' + g) + '</span>' +
        '<span class="gc-n">' + players.length + '/' + groupSize + '</span>' +
        '</button>'
      );
    }).join('');

    el.tabs.querySelectorAll('.tab').forEach(btn => {
      btn.addEventListener('click', () => focusGroupCard(btn.dataset.group, true));
    });

    // Cards
    el.track.innerHTML = '';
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
      card.setAttribute('aria-label', t('groupWord') + ' ' + g);

      const pips = Array.from({ length: groupSize }, (_, i) =>
        '<i class="' + (i < players.length ? 'on' : '') + '"></i>'
      ).join('');

      const header = document.createElement('div');
      header.className = 'gc-h';
      header.innerHTML =
        crestSVG(g, gIdx) +
        '<h3>' + esc(t('groupWord') + ' ' + g) + '</h3>' +
        (adv && s.finalized ? '<span class="adv">' + esc(t('topQualify', { n: adv })) + '</span>' : '<span class="pips" aria-hidden="true">' + pips + '</span>') +
        '<span class="gc-n">' + players.length + '/' + groupSize + '</span>';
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
          li.dataset.slot = String(i + 1);

          const no = document.createElement('span');
          no.className = 'slot-no';
          no.textContent = String(i + 1);

          const pt = document.createElement('span');
          pt.className = 'pt';
          pt.setAttribute('aria-hidden', 'true');
          setPortrait(pt, p.display_name || p.name || '?', p.avatar_url || '', 32);

          const nameSpan = document.createElement('span');
          nameSpan.className = 'slot-name';
          nameSpan.textContent = p.display_name || p.name || '?';

          li.append(no, pt, nameSpan);
          if (own) {
            const badge = document.createElement('span');
            badge.className = 'you';
            badge.textContent = t('youBadge');
            li.appendChild(badge);
          }
        } else {
          li.className = 'slot empty';
          li.innerHTML = '<span class="slot-no">' + (i + 1) + '</span><span class="ghost-pt" aria-hidden="true"></span><span class="ghost" aria-hidden="true"></span>';
        }
        list.appendChild(li);
      }

      card.appendChild(list);
      el.track.appendChild(card);
    });
  }

  // Sync active tab when user swipes horizontally on mobile
  if (el.track) {
    let scrollTimer = null;
    el.track.addEventListener('scroll', () => {
      clearTimeout(scrollTimer);
      scrollTimer = setTimeout(() => {
        const cards = Array.from(el.track.querySelectorAll('.gc'));
        if (!cards.length) return;
        const center = el.track.scrollLeft + el.track.clientWidth / 2;
        let closest = cards[0];
        let minDist = Infinity;
        for (const c of cards) {
          const dist = Math.abs(c.offsetLeft + c.offsetWidth / 2 - center);
          if (dist < minDist) { minDist = dist; closest = c; }
        }
        if (closest && closest.dataset.group !== state.activeGroup) {
          state.activeGroup = closest.dataset.group;
          el.tabs?.querySelectorAll('.tab').forEach(btn => {
            btn.setAttribute('aria-selected', String(btn.dataset.group === state.activeGroup));
          });
        }
      }, 90);
    }, { passive: true });
  }

  // ── Confetti (restrained champagne-gold + group-color particles) ───────
  function burstConfetti(groupIdx, personal) {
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

    const colors = personal
      ? ['#ecd49a', '#cfa75a', '#efe9de', '#f7e5b4']
      : ['#cfa75a', '#efe9de', '#8f897d'];
    const count = personal ? 56 : 26;
    const particles = Array.from({ length: count }, () => {
      const angle = -Math.PI / 2 + (Math.random() - 0.5) * 1.9;
      const speed = (personal ? 7 : 5) + Math.random() * 6;
      return {
        x: w * 0.5 + (Math.random() - 0.5) * 80,
        y: h * 0.44,
        vx: Math.cos(angle) * speed,
        vy: Math.sin(angle) * speed - 2,
        w: 4 + Math.random() * 5,
        h: 3 + Math.random() * 4,
        rot: Math.random() * Math.PI * 2,
        vrot: (Math.random() - 0.5) * 0.25,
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
        p.vy += 0.22;
        p.vx *= 0.99;
        p.rot += p.vrot;
        p.life -= 0.014;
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
      if (alive && frames < 110) requestAnimationFrame(tick);
      else ctx2d.clearRect(0, 0, w, h);
    }
    requestAnimationFrame(tick);
  }

  // ── Ceremony Motion Sequence (Queued, Interruptible, Clean) ────────────
  function clearCeremonyTimers() {
    while (state.timers.length) clearTimeout(state.timers.pop());
  }

  function scheduleTimer(fn, ms) {
    const id = setTimeout(fn, ms);
    state.timers.push(id);
    return id;
  }

  function cancelCeremony() {
    state.revealGen++;
    clearCeremonyTimers();
    state.revealQueue = [];
    state.revealing = false;
    if (el.cer) {
      el.cer.dataset.phase = 'idle';
      el.cer.dataset.personal = '0';
    }
    if (el.drumStrip) {
      el.drumStrip.style.transition = 'none';
      el.drumStrip.innerHTML = '';
    }
  }

  function enqueueReveal(item) {
    // If more than 2 reveals are queued (rapid organizer clicks), keep only the latest 2 so UI stays crisp.
    if (state.revealQueue.length >= 2) {
      state.revealQueue = state.revealQueue.slice(-1);
    }
    state.revealQueue.push(item);
    if (!state.revealing) drainRevealQueue();
  }

  function drainRevealQueue() {
    if (!state.revealQueue.length) {
      state.revealing = false;
      return;
    }
    state.revealing = true;
    const item = state.revealQueue.shift();
    const fast = state.revealQueue.length > 0;
    runCeremonyReveal(item, fast, () => {
      state.revealing = false;
      drainRevealQueue();
    });
  }

  function runCeremonyReveal(item, fast, done) {
    const gen = state.revealGen;
    const { player, group, slot, drawnCount, total, poolSnapshot } = item;
    const name = player.display_name || player.name || '?';
    const avatarUrl = player.avatar_url || '';
    const personal = isOwnPlayer(player);
    const gIdx = groupIndex(group);

    // Reduced motion, hidden tab, or tiny pool: skip drum, flash board & announce immediately.
    if (reducedMotion() || document.hidden || !el.cer) {
      finalizeRevealUI(player, group, slot, personal);
      document.dispatchEvent(new CustomEvent('draw:reveal', { detail: { name, group, slot, personal } }));
      done();
      return;
    }

    const spinMs = fast ? 1100 : 2700;
    const holdMs = personal ? 2400 : (fast ? 900 : 1600);

    // Build vertical drum reel
    const others = (poolSnapshot || []).filter(n => n && n !== name);
    const totalRows = 28;
    const winIdx = 22;
    const rows = Array.from({ length: totalRows }, (_, i) => {
      if (i === winIdx) return name;
      if (!others.length) return name;
      return others[i % others.length];
    });

    el.cer.dataset.personal = '0';
    el.cer.dataset.phase = 'intro';
    if (el.cerStep) el.cerStep.textContent = t('pickStep', { n: drawnCount, t: total });
    if (el.cerAsk) el.cerAsk.textContent = t('selecting');

    el.drumStrip.style.transition = 'none';
    el.drumStrip.style.transform = 'translateY(0)';
    el.drumStrip.innerHTML = rows.map(r => '<div class="drum-row">' + esc(r) + '</div>').join('');

    // Measure actual row height once (supports desktop 72px, mobile 60px, landscape 40px)
    const rowH = el.drumStrip.firstElementChild?.getBoundingClientRect().height || 60;
    const drumH = el.drum?.getBoundingClientRect().height || (rowH * 5);
    const centerOffset = (drumH - rowH) / 2;
    const targetY = winIdx * rowH - centerOffset;

    emitPhase('anticipation', { durationMs: spinMs, name, group });

    // Start spin on next frame
    requestAnimationFrame(() => {
      if (gen !== state.revealGen) return;
      el.cer.dataset.phase = 'spin';
      el.drumStrip.style.transition = 'transform ' + spinMs + 'ms cubic-bezier(.12, .85, .14, 1)';
      el.drumStrip.style.transform = 'translateY(' + (-targetY) + 'px)';
    });

    // Reveal phase: exclusively show the card (drum fades out cleanly)
    scheduleTimer(() => {
      if (gen !== state.revealGen) return;
      el.cer.dataset.personal = personal ? '1' : '0';
      el.cer.dataset.phase = 'reveal';

      setPortrait(el.cerPt, name, avatarUrl, null);
      if (el.cerName) el.cerName.textContent = name;
      if (el.cerCrest) el.cerCrest.innerHTML = crestSVG(group, gIdx);
      if (el.cerGroupLabel) el.cerGroupLabel.textContent = personal ? t('yourGroupIs') : t('selected');
      if (el.cerGroupName) el.cerGroupName.textContent = t('groupWord') + ' ' + group;
      if (el.cerSub) el.cerSub.textContent = personal ? t('youDrawn') : '';

      burstConfetti(gIdx, personal);
      emitPhase(personal ? 'celebrate' : 'reveal', { name, group, slot, personal });
      document.dispatchEvent(new CustomEvent('draw:reveal', { detail: { name, group, slot, personal } }));
      announceSR(name + ' — ' + t('groupWord') + ' ' + group);

      // Commit visual spotlight & personal dock
      finalizeRevealUI(player, group, slot, personal);
    }, spinMs + 60);

    // Dismiss overlay cleanly
    scheduleTimer(() => {
      if (gen !== state.revealGen) return;
      el.cer.dataset.phase = 'idle';
      el.cer.dataset.personal = '0';
      scheduleTimer(() => {
        if (gen !== state.revealGen) return;
        el.drumStrip.innerHTML = '';
        done();
      }, 260);
    }, spinMs + 60 + holdMs);
  }

  function finalizeRevealUI(player, group, slot, personal) {
    state.lastDrawn = { player, group };
    renderSpotlight(player, group);
    renderBoard(group, slot);
    updateOwnDock(personal);
    focusGroupCard(group, true);

    const card = el.track?.querySelector('.gc[data-group="' + CSS.escape(group) + '"]');
    if (card) {
      card.classList.add('receiving');
      setTimeout(() => card.classList.remove('receiving'), 1400);
    }
  }

  // ── Complete Screen ────────────────────────────────────────────────────
  function renderCompleteInfo(hash, totalMatches) {
    const s = state.session;
    if (el.doneStats && s) {
      const parts = [
        (s.groups?.length || 0) + ' ' + t('groupsLabel'),
        (s.drawn_count || s.total || 0) + ' ' + t('playersLabel'),
      ];
      if (totalMatches) parts.push(totalMatches + ' ' + t('fixturesSuffix'));
      el.doneStats.innerHTML = parts.map(p => '<span>' + esc(p) + '</span>').join('');
    }
    if (el.record) {
      if (hash) {
        el.record.hidden = false;
        if (el.recordHash) el.recordHash.textContent = hash;
      } else {
        el.record.hidden = true;
      }
    }
  }

  // ── WebSocket Event Handlers ───────────────────────────────────────────
  function rebuildPoolFromSession(s) {
    const names = [];
    for (const players of Object.values(s.assignments || {})) {
      (players || []).forEach(p => {
        const n = p.display_name || p.name;
        if (n && !names.includes(n)) names.push(n);
      });
    }
    (s.queue || []).forEach(p => {
      const n = p.display_name || p.name;
      if (n && !names.includes(n)) names.push(n);
    });
    state.poolNames = names;
  }

  function onSnapshot(s) {
    cancelCeremony();
    if (!s) {
      state.session = null;
      state.lastDrawn = null;
      setStageState('waiting');
      updateProgress();
      updateOwnDock(false);
      return;
    }
    state.session = s;
    rebuildPoolFromSession(s);
    if (s.viewer_count != null) onViewerCount({ count: s.viewer_count });

    // Pick most recent drawn player if any
    state.lastDrawn = null;
    for (const [g, list] of Object.entries(s.assignments || {})) {
      if (list && list.length) state.lastDrawn = { player: list[list.length - 1], group: g };
    }

    updateProgress();
    updateOwnDock(false);
    renderBoard();

    if (s.finalized) {
      setStageState('complete');
      renderCompleteInfo(s.seed_hash || null, s.total_matches || 0);
    } else {
      setStageState('live');
      if (state.lastDrawn) renderSpotlight(state.lastDrawn.player, state.lastDrawn.group);
      else renderEmptySpotlight();
    }
    if (state.ownGroup) focusGroupCard(state.ownGroup, false);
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
    state.lastDrawn = null;
    rebuildPoolFromSession(state.session);
    setStageState('live');
    updateProgress();
    updateOwnDock(false);
    renderEmptySpotlight();
    renderBoard();
    emitPhase('open', { total: state.session.total });
  }

  function onPlayerDrawn(msg) {
    const player = msg.player || {};
    const group = msg.assigned_group;
    const slot = msg.group_slot || msg.group_count || 1;
    const name = player.display_name || player.name || '?';

    // Capture pool snapshot BEFORE removing the drawn player
    const poolSnapshot = state.poolNames.slice();
    if (!poolSnapshot.includes(name)) poolSnapshot.push(name);

    // Authoritative state commit immediately
    if (state.session) {
      if (!state.session.assignments[group]) state.session.assignments[group] = [];
      state.session.assignments[group].push(player);
      state.session.drawn_count = msg.drawn_count;
      state.session.total = msg.total;
      if (Array.isArray(state.session.queue)) {
        state.session.queue = state.session.queue.filter(p =>
          String(p.registration_id ?? p.display_name) !== String(player.registration_id ?? name)
        );
      }
    }
    const idx = state.poolNames.indexOf(name);
    if (idx > -1) state.poolNames.splice(idx, 1);

    setStageState('live');
    updateProgress();
    syncStatusPill();

    enqueueReveal({
      player,
      group,
      slot,
      drawnCount: msg.drawn_count || 0,
      total: msg.total || 0,
      poolSnapshot,
    });
  }

  function onBulkDrawn(msg) {
    cancelCeremony();
    const prevOwn = state.ownGroup;
    if (msg.session) {
      onSnapshot(msg.session);
      if (state.ownGroup && state.ownGroup !== prevOwn) {
        state.ownGroup = prevOwn;
        updateOwnDock(true);
      }
      return;
    }
    (msg.results || []).forEach(r => {
      if (state.session && r.player && r.assigned_group) {
        if (!state.session.assignments[r.assigned_group]) state.session.assignments[r.assigned_group] = [];
        state.session.assignments[r.assigned_group].push(r.player);
        state.lastDrawn = { player: r.player, group: r.assigned_group };
      }
    });
    if (state.session) {
      state.session.drawn_count = msg.drawn_count ?? state.session.drawn_count;
      state.session.total = msg.total ?? state.session.total;
    }
    updateProgress();
    updateOwnDock(true);
    if (state.lastDrawn) renderSpotlight(state.lastDrawn.player, state.lastDrawn.group);
    renderBoard();
    syncStatusPill();
  }

  function onDrawUndone(msg) {
    cancelCeremony();
    if (msg.session) { onSnapshot(msg.session); return; }
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(JSON.stringify({ action: 'snapshot' }));
    }
  }

  function onPlayerOverride(msg) {
    cancelCeremony();
    if (msg.session) { onSnapshot(msg.session); return; }
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(JSON.stringify({ action: 'snapshot' }));
    }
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
      case 'draw_session_snapshot': onSnapshot(msg.session); break;
      case 'draw_session_open':     onSessionOpen(msg); break;
      case 'player_drawn':          onPlayerDrawn(msg); break;
      case 'player_override':       onPlayerOverride(msg); break;
      case 'draw_complete':         onDrawComplete(msg); break;
      case 'draw_aborted':          onDrawAborted(); break;
      case 'bulk_drawn':            onBulkDrawn(msg); break;
      case 'draw_undone':           onDrawUndone(msg); break;
      case 'viewer_count':          onViewerCount(msg); break;
      case 'broadcast_update':      break; // handled by draw-audio.js via draw:msg
    }
  }

  // ── WebSocket Connection & Recovery ────────────────────────────────────
  const WS_URL = (window.location.protocol === 'https:' ? 'wss://' : 'ws://') +
    window.location.host + '/ws/tournament/' + TOURNAMENT_ID + '/group-draw/';

  function connect() {
    clearTimeout(state.reconnectTimer);
    root.dataset.conn = 'wait';
    syncStatusPill();
    try {
      state.ws = new WebSocket(WS_URL);
    } catch (_) {
      root.dataset.conn = 'down';
      syncStatusPill();
      state.reconnectTimer = setTimeout(connect, 2500);
      return;
    }
    state.ws.onopen = () => {
      root.dataset.conn = 'up';
      syncStatusPill();
    };
    state.ws.onclose = () => {
      root.dataset.conn = 'down';
      syncStatusPill();
      state.reconnectTimer = setTimeout(connect, 2500);
    };
    state.ws.onerror = () => {
      root.dataset.conn = 'down';
      syncStatusPill();
    };
    state.ws.onmessage = e => {
      try { handleMessage(JSON.parse(e.data)); } catch (_) {}
    };
  }

  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) {
      if (root.dataset.state === 'live') requestWakeLock();
      if (state.ws && state.ws.readyState === WebSocket.OPEN) {
        state.ws.send(JSON.stringify({ action: 'snapshot' }));
      } else if (!state.ws || state.ws.readyState === WebSocket.CLOSED) {
        connect();
      }
    }
  });

  window.addEventListener('pagehide', releaseWakeLock);

  // Boot
  applyCopy();
  connect();
})();
