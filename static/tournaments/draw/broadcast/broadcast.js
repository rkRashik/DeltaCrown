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
  const chromaParam = isCleanFeed ? params.get('chroma') : null;
  if (isCleanFeed) root.classList.add('bc--clean');
  if (isEmbed) root.classList.add('bc--embed');
  else root.classList.add('bc--direct', 'theater');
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
    seam: $('bc-seam'),
    waitView: $('bc-wait-view'),
    liveView: $('bc-live-view'),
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

  // ── Fullscreen + Theater + Wake Lock ───────────────────────────────────
  function isFullscreenActive() {
    return !!(document.fullscreenElement || document.webkitFullscreenElement || root.classList.contains('theater'));
  }

  function syncFullscreenBtn() {
    if (!el.fsBtn) return;
    const active = isFullscreenActive();
    el.fsBtn.setAttribute('aria-pressed', String(active));
    el.fsBtn.setAttribute('aria-label', active ? 'Exit full screen' : 'Full screen');
    if (el.fsIcoEnter) el.fsIcoEnter.style.display = active ? 'none' : '';
    if (el.fsIcoExit) el.fsIcoExit.style.display = active ? '' : 'none';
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
      if (document.fullscreenEnabled && document.documentElement.requestFullscreen) await document.documentElement.requestFullscreen();
      else if (document.documentElement.webkitRequestFullscreen) document.documentElement.webkitRequestFullscreen();
      else root.classList.add('theater');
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
    const st = root.dataset.state || 'waiting';
    if (st === 'complete') el.pillText.textContent = 'Final';
    else if (st === 'live') {
      const s = state.session;
      const doneAll = s && s.total > 0 && s.drawn_count >= s.total && !s.finalized;
      el.pillText.textContent = doneAll ? 'Confirming' : 'Live';
    } else el.pillText.textContent = 'Waiting';
  }

  function setStageState(nextState) {
    root.dataset.state = nextState;
    const waiting = nextState === 'waiting';
    if (el.waitView) el.waitView.hidden = !waiting;
    if (el.liveView) el.liveView.hidden = waiting;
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

    if (reducedMotion() || document.hidden || !el.cer) {
      commitVisualReveal(player, group, slot, personal);
      document.dispatchEvent(new CustomEvent('draw:reveal', { detail: { name, group, slot, personal } }));
      done();
      return;
    }

    // Dramatic broadcast pacing (+1.5s–2s extra suspense) + organizer's reveal_delay_s sync:
    // intro (350ms) -> spin (3900ms w/ decelerating tick SFX) -> lock suspense (1050ms + revealDelayS*1000ms) -> reveal hold (3000ms / 3800ms if YOU)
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

    const rowH = el.drumStrip.firstElementChild?.getBoundingClientRect().height || 64;
    const drumH = el.drum?.getBoundingClientRect().height || (rowH * 5);
    const targetY = winIdx * rowH - (drumH - rowH) / 2;

    // Phase 2: Spin + Decelerating Tick SFX
    scheduleTimer(() => {
      if (gen !== state.revealGen) return;
      el.cer.dataset.phase = 'spin';
      emitPhase('anticipation', { durationMs: spinMs, name, group });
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

    // Phase 4: Pure Visual Broadcast Reveal (Portrait + Name + Interactive 4-Group Slot Board)
    scheduleTimer(() => {
      if (gen !== state.revealGen) return;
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
      case 'draw_session_snapshot': onSnapshot(msg.session); break;
      case 'draw_session_open':     onSessionOpen(msg); break;
      case 'player_drawn':          onPlayerDrawn(msg); break;
      case 'player_override':
      case 'draw_undone':           cancelCeremony(); if (msg.session) onSnapshot(msg.session); else state.ws?.send(JSON.stringify({ action: 'snapshot' })); break;
      case 'draw_complete':         onDrawComplete(msg); break;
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
      if (state.ws && state.ws.readyState === WebSocket.OPEN) state.ws.send(JSON.stringify({ action: 'snapshot' }));
      else if (!state.ws || state.ws.readyState === WebSocket.CLOSED) connect();
    }
  });
  window.addEventListener('pagehide', releaseWakeLock);

  syncFullscreenBtn();
  connect();
})();
