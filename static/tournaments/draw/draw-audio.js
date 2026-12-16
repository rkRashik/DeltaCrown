/* OwnLobby Live Draw broadcast audio & announcer engine.
 *
 * Plays original MP3 soundtracks (Championship, Arena, Suspense) and synchronized ceremony SFX via
 * HTMLAudioElement (unlockable inside a single tap gesture on iOS Safari, Android Chrome, and
 * Messenger WebView — unaffected by iOS ringer-switch WebAudio muting), with Web Speech API
 * announcer personas (Sports Announcer, Esports Commentator, Calm Presenter) in English and Bangla.
 *
 * Organizer controls all audio configuration. Spectators receive only a simple Mute / Enable Sound
 * control and follow the organizer's published broadcast_config in real time.
 */
(function () {
  'use strict';

  var bcRoot = document.getElementById('bc-root');
  var audience = !!(bcRoot || document.querySelector('.spec-draw'));
  var AUDIO_BASE = (bcRoot && bcRoot.dataset.audioBase) || '/static/tournaments/draw/audio/';
  if (AUDIO_BASE.slice(-1) !== '/') AUDIO_BASE += '/';

  var TRACK_ALIASES = {
    championship: 'championship',
    arena: 'arena',
    suspense: 'suspense',
    ceremony: 'championship',
    ambient: 'suspense',
  };
  var TRACK_FILES = {
    championship: 'bgm-championship.mp3',
    arena: 'bgm-arena.mp3',
    suspense: 'bgm-suspense.mp3',
  };
  var SFX_FILES = {
    open: 'sfx-open.mp3',
    anticipation: 'sfx-anticipation.mp3',
    tick: 'sfx-tick.mp3',
    reveal: 'sfx-reveal.mp3',
    celebrate: 'sfx-celebrate.mp3',
    finalize: 'sfx-finalize.mp3',
  };
  var VOICE_STYLES = {
    sports:  { rateMul: 1.00, pitch: 0.96, label: 'Sports announcer' },
    esports: { rateMul: 1.12, pitch: 1.08, label: 'Esports commentator' },
    calm:    { rateMul: 0.88, pitch: 0.92, label: 'Calm presenter' },
  };

  function validTrack(v) { return TRACK_ALIASES[v] || 'championship'; }
  function validStyle(v) { return VOICE_STYLES[v] ? v : 'sports'; }

  var STORE = 'ol-draw-audio-v2';
  var prefs = {
    music: true,
    sfx: true,
    voice: true,
    musicVol: 0.35,
    track: 'championship',
    voiceVol: 1.0,
    rate: 0.96,
    lang: 'en',
    voiceStyle: 'sports',
    voiceName: '',
  };

  if (!audience) {
    try { Object.assign(prefs, JSON.parse(localStorage.getItem(STORE) || '{}')); } catch (_) {}
    prefs.track = validTrack(prefs.track);
    prefs.voiceStyle = validStyle(prefs.voiceStyle);
  } else {
    // Spectators start silent until organizer's broadcast_config arrives
    prefs.music = false;
    prefs.sfx = true;
    prefs.voice = false;
    prefs.voiceName = '';
  }

  function save() {
    if (audience) return;
    try { localStorage.setItem(STORE, JSON.stringify(prefs)); } catch (_) {}
  }

  function currentSettings() {
    return {
      music: !!prefs.music,
      sfx: prefs.sfx !== false,
      voice: !!prefs.voice,
      musicVol: Number(prefs.musicVol),
      track: validTrack(prefs.track),
      voiceVol: Number(prefs.voiceVol),
      rate: Number(prefs.rate),
      lang: prefs.lang === 'bn' ? 'bn' : 'en',
      voiceStyle: validStyle(prefs.voiceStyle),
    };
  }

  window.OwnLobbyDrawAudio = {
    settings: currentSettings,
    status: function () {
      return {
        enabled: enabled,
        live: live,
        bgmPlaying: !!(bgmEl && !bgmEl.paused && bgmEl.currentTime > 0),
        track: prefs.track,
        autoplayBlocked: autoplayBlocked,
      };
    },
  };

  // ── Playback State ─────────────────────────────────────────────────────
  var synth = window.speechSynthesis || null;
  var enabled = false;
  var live = false;
  var speaking = 0;
  var autoplayBlocked = false;
  var said = new Set();
  var log = (window.__drawAudioLog = []);

  var bgmEl = null;
  var bgmTrackLoaded = '';
  var rampRaf = 0;
  var sfxPool = {};

  function createAudioEl(src, loop) {
    var a = new Audio();
    a.preload = 'auto';
    a.loop = !!loop;
    a.playsInline = true;
    a.setAttribute('playsinline', '');
    a.crossOrigin = 'anonymous';
    a.src = src;
    return a;
  }

  function ensureBgm(trackKey) {
    var key = validTrack(trackKey);
    var src = AUDIO_BASE + TRACK_FILES[key];
    if (!bgmEl) {
      bgmEl = createAudioEl(src, true);
      bgmTrackLoaded = key;
    } else if (bgmTrackLoaded !== key) {
      var wasPlaying = !bgmEl.paused;
      bgmEl.pause();
      bgmEl.src = src;
      bgmEl.load();
      bgmTrackLoaded = key;
      if (wasPlaying && enabled && prefs.music && live) startBgm();
    }
    return bgmEl;
  }

  function targetBgmVol() {
    if (!enabled || !prefs.music) return 0;
    return Math.max(0, Math.min(1, Number(prefs.musicVol || 0.35) * (speaking ? 0.24 : 1.0)));
  }

  function rampBgmVolume(target, durationMs, onDone) {
    if (!bgmEl) { if (onDone) onDone(); return; }
    cancelAnimationFrame(rampRaf);
    var startVol = bgmEl.volume;
    var endVol = Math.max(0, Math.min(1, target));
    if (!durationMs || durationMs <= 16) {
      bgmEl.volume = endVol;
      if (onDone) onDone();
      return;
    }
    var t0 = performance.now();
    function step(now) {
      var p = Math.min(1, (now - t0) / durationMs);
      bgmEl.volume = Math.max(0, Math.min(1, startVol + (endVol - startVol) * p));
      if (p < 1) rampRaf = requestAnimationFrame(step);
      else if (onDone) onDone();
    }
    rampRaf = requestAnimationFrame(step);
  }

  function startBgm() {
    if (!enabled || !prefs.music) return;
    var a = ensureBgm(prefs.track);
    a.volume = 0;
    var p = a.play();
    log.push({ music: 'start', track: prefs.track });
    if (p && typeof p.then === 'function') {
      p.then(function () {
        autoplayBlocked = false;
        updateSoundGate();
        rampBgmVolume(targetBgmVol(), 600);
      }).catch(function (err) {
        autoplayBlocked = true;
        log.push({ music: 'blocked', error: String(err && err.name || err) });
        updateSoundGate();
      });
    } else {
      rampBgmVolume(targetBgmVol(), 600);
    }
  }

  function stopBgm(fadeMs) {
    if (!bgmEl) return;
    log.push({ music: 'stop', fadeMs: fadeMs || 300 });
    rampBgmVolume(0, fadeMs || 300, function () {
      if (bgmEl && bgmEl.volume <= 0.005) bgmEl.pause();
    });
  }

  function playSfx(name) {
    if (!enabled || prefs.sfx === false) return;
    var file = SFX_FILES[name];
    if (!file) return;
    var a = sfxPool[name];
    if (!a) {
      a = createAudioEl(AUDIO_BASE + file, false);
      sfxPool[name] = a;
    }
    try {
      a.pause();
      a.currentTime = 0;
      a.volume = Math.min(1, Math.max(0.25, Number(prefs.musicVol || 0.35) * 1.45));
      var p = a.play();
      if (p && p.catch) p.catch(function () {});
      log.push({ sfx: name });
    } catch (_) {}
  }

  function unlockAudioElements() {
    // Synchronously prime BGM & core SFX inside user tap gesture for iOS Safari / Messenger WebView
    var a = ensureBgm(prefs.track);
    if (prefs.music && live) {
      startBgm();
    } else {
      // Prime element silently so later play() succeeds without a fresh gesture
      a.volume = 0;
      var p = a.play();
      if (p && p.then) {
        p.then(function () { a.pause(); a.currentTime = 0; autoplayBlocked = false; updateSoundGate(); }).catch(function () {});
      }
    }
    ['open', 'anticipation', 'reveal', 'celebrate', 'finalize'].forEach(function (k) {
      if (!sfxPool[k]) sfxPool[k] = createAudioEl(AUDIO_BASE + SFX_FILES[k], false);
    });
  }

  // ── Announcer Voice ────────────────────────────────────────────────────
  var BN_LETTER = {
    A: 'এ', B: 'বি', C: 'সি', D: 'ডি', E: 'ই', F: 'এফ', G: 'জি', H: 'এইচ',
    I: 'আই', J: 'জে', K: 'কে', L: 'এল', M: 'এম', N: 'এন', O: 'ও', P: 'পি',
  };

  function voices() { return synth ? synth.getVoices() : []; }
  function langVoices() {
    return voices().filter(function (v) { return (v.lang || '').toLowerCase().indexOf(prefs.lang) === 0; });
  }
  function pickVoice() {
    var list = langVoices();
    if (!list.length) return null;
    if (!audience && prefs.voiceName) {
      var chosen = list.find(function (v) { return v.name === prefs.voiceName; });
      if (chosen) return chosen;
    }
    // Prefer device-local voices so participant names are never sent to third-party cloud TTS
    var locals = list.filter(function (v) { return v.localService; });
    if (!locals.length) return null;
    if (prefs.voiceStyle === 'esports' && locals.length > 1) return locals[1];
    if (prefs.voiceStyle === 'calm' && locals.length > 2) return locals[2];
    return locals[0];
  }

  function sentence(kind, name, group) {
    var g = String(group || '').replace(/^group\s+/i, '');
    name = String(name || '').replace(/[_-]+/g, ' ');
    var style = validStyle(prefs.voiceStyle);
    if (prefs.lang === 'bn') {
      var bg = BN_LETTER[g] || g;
      if (kind === 'reveal') {
        if (style === 'esports') return name + ' চলে গেলেন গ্রুপ ' + bg + '-তে!';
        if (style === 'calm') return name + ', গ্রুপ ' + bg + '।';
        return name + ' জায়গা করে নিয়েছেন গ্রুপ ' + bg + '-তে।';
      }
      if (kind === 'bulk') return 'বাকি সবাইকে গ্রুপে রাখা হয়েছে।';
      if (kind === 'complete') return 'গ্রুপ ড্র চূড়ান্তভাবে সম্পন্ন হয়েছে।';
      return 'এটি একটি পরীক্ষামূলক ঘোষণা। রাফি আহমেদ জায়গা করে নিয়েছেন গ্রুপ এ-তে।';
    }
    if (kind === 'reveal') {
      if (style === 'esports') return name + ' locks into Group ' + g + '!';
      if (style === 'calm') return name + ', Group ' + g + '.';
      return name + ' has been drawn into Group ' + g + '.';
    }
    if (kind === 'bulk') return 'All remaining participants have been placed.';
    if (kind === 'complete') return 'The group draw is officially complete.';
    return 'Test announcement. Rafi Ahmed has been drawn into Group A.';
  }

  function say(text) {
    note(text);
    if (!enabled || !prefs.voice || !synth) return;
    var voice = pickVoice();
    log.push({ say: text, lang: prefs.lang, style: prefs.voiceStyle, voice: voice ? voice.name : null });
    if (!voice) return;
    try {
      synth.cancel();
      speaking = 0;
      var style = VOICE_STYLES[validStyle(prefs.voiceStyle)];
      var u = new SpeechSynthesisUtterance(text);
      u.voice = voice;
      u.lang = voice.lang;
      u.volume = Math.max(0, Math.min(1, Number(prefs.voiceVol || 1)));
      u.rate = Math.max(0.65, Math.min(1.35, Number(prefs.rate || 0.96) * style.rateMul));
      u.pitch = style.pitch;
      var done = function () { speaking = 0; rampBgmVolume(targetBgmVol(), 450); };
      u.onstart = function () { speaking = 1; rampBgmVolume(targetBgmVol(), 120); log.push({ spoke: 'start' }); };
      u.onend = function () { log.push({ spoke: 'end' }); done(); };
      u.onerror = function (e) { log.push({ spoke: 'error', error: e.error }); done(); };
      synth.speak(u);
    } catch (e) {
      log.push({ spoke: 'error', error: String(e) });
      speaking = 0;
    }
  }

  function hush() {
    if (synth) { try { synth.cancel(); } catch (_) {} }
    speaking = 0;
    rampBgmVolume(targetBgmVol(), 250);
  }

  // ── Synchronized Draw Events ───────────────────────────────────────────
  function applyBroadcastAudio(audio) {
    if (!audio || typeof audio !== 'object') return;
    prefs.music = audio.music === true;
    prefs.sfx = audio.sfx !== false;
    prefs.voice = audio.voice === true;
    var nextTrack = validTrack(audio.track);
    if (nextTrack !== prefs.track) {
      prefs.track = nextTrack;
      if (bgmEl) ensureBgm(nextTrack);
    }
    prefs.musicVol = typeof audio.musicVol === 'number' ? audio.musicVol : 0.35;
    prefs.voiceVol = typeof audio.voiceVol === 'number' ? audio.voiceVol : 1.0;
    prefs.rate = typeof audio.rate === 'number' ? audio.rate : 0.96;
    prefs.lang = audio.lang === 'bn' ? 'bn' : 'en';
    prefs.voiceStyle = validStyle(audio.voiceStyle);
    prefs.voiceName = '';
    if (!prefs.music) stopBgm(300);
    else if (enabled && live) startBgm();
    else rampBgmVolume(targetBgmVol(), 200);
    if (!prefs.voice) hush();
    if (audience) {
      var anyAudio = prefs.music || prefs.voice || prefs.sfx;
      if (audBtn) audBtn.hidden = !anyAudio;
      updateSoundGate();
    }
  }

  function keyOf(d) { return [d.group, d.slot, d.name].join('|'); }

  document.addEventListener('draw:phase', function (e) {
    var d = e.detail || {};
    if (d.phase === 'open') {
      playSfx('open');
    } else if (d.phase === 'anticipation') {
      playSfx('anticipation');
    } else if (d.phase === 'celebrate') {
      playSfx('celebrate');
    } else if (d.phase === 'reveal') {
      playSfx('reveal');
    } else if (d.phase === 'finalize') {
      playSfx('finalize');
    }
  });

  document.addEventListener('draw:reveal', function (e) {
    var d = e.detail || {};
    if (!d.name || said.has(keyOf(d))) return;
    said.add(keyOf(d));
    live = true;
    if (enabled && prefs.music && (!bgmEl || bgmEl.paused)) startBgm();
    // Slight delay so the reveal SFX impact lands before the announcer speaks
    setTimeout(function () { say(sentence('reveal', d.name, d.group)); }, 180);
  });

  document.addEventListener('draw:msg', function (e) {
    var m = e.detail || {};
    if (audience && (m.type === 'draw_session_open' || m.type === 'draw_session_snapshot' || m.type === 'broadcast_update')) {
      var cfg = m.type === 'draw_session_snapshot' ? (m.session || {}).broadcast_config : m.broadcast_config;
      if (cfg && cfg.audio) applyBroadcastAudio(cfg.audio);
    }
    if (m.type === 'draw_session_open') {
      said.clear();
      live = true;
      if (enabled && prefs.music) startBgm();
      updateSoundGate();
    } else if (m.type === 'draw_session_snapshot') {
      var s = m.session || {};
      live = !s.finalized && !!(s.groups && s.groups.length);
      if (live && enabled && prefs.music) startBgm();
      else if (!live) stopBgm(800);
      updateSoundGate();
    } else if (m.type === 'bulk_drawn') {
      hush();
      playSfx('reveal');
      say(sentence('bulk'));
    } else if (m.type === 'draw_undone') {
      hush();
      var g = m.from_group || m.group;
      said.forEach(function (k) { if (k.indexOf(g + '|') === 0) said.delete(k); });
    } else if (m.type === 'draw_complete') {
      live = false;
      playSfx('finalize');
      say(sentence('complete'));
      stopBgm(3200);
      updateSoundGate();
    } else if (m.type === 'draw_aborted') {
      live = false;
      said.clear();
      hush();
      stopBgm(400);
      updateSoundGate();
    }
  });

  // Recover audio cleanly when mobile browser returns from background
  document.addEventListener('visibilitychange', function () {
    if (document.hidden) {
      if (bgmEl && !bgmEl.paused) bgmEl.pause();
    } else if (enabled && live && prefs.music && bgmEl && bgmEl.paused) {
      startBgm();
    }
  });
  window.addEventListener('pagehide', function () { hush(); stopBgm(100); });

  // ── UI: Audience (simple mute/enable + one-tap gate) vs Organizer Panel ─
  var audBtn = null;
  var soundGate = null;
  var liveNoteEl = null;

  function note(text) {
    if (liveNoteEl) liveNoteEl.textContent = text;
  }

  function updateSoundGate() {
    if (!audience || !soundGate) return;
    var wantsAudio = (prefs.music || prefs.voice) && live;
    var show = wantsAudio && (!enabled || autoplayBlocked);
    soundGate.hidden = !show;
  }

  if (audience) {
    var slot = document.getElementById('bc-audio-slot') || document.querySelector('.spec-header-right');
    audBtn = document.createElement('button');
    audBtn.type = 'button';
    audBtn.className = 'icon-btn';
    audBtn.setAttribute('aria-pressed', 'false');
    audBtn.setAttribute('aria-label', 'Enable sound');
    audBtn.innerHTML =
      '<svg class="ico ico-off" viewBox="0 0 24 24" aria-hidden="true"><path d="M11 5L6 9H2v6h4l5 4V5z"/><line x1="23" y1="9" x2="17" y2="15"/><line x1="17" y1="9" x2="23" y2="15"/></svg>' +
      '<svg class="ico ico-on" viewBox="0 0 24 24" aria-hidden="true" hidden><path d="M11 5L6 9H2v6h4l5 4V5z"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/></svg>';

    soundGate = document.createElement('button');
    soundGate.type = 'button';
    soundGate.className = 'sound-gate';
    soundGate.hidden = true;
    soundGate.innerHTML =
      '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M11 5L6 9H2v6h4l5 4V5z"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/></svg>' +
      '<span>Tap for broadcast sound</span>';

    function paintAudience() {
      audBtn.setAttribute('aria-pressed', String(enabled));
      audBtn.setAttribute('aria-label', enabled ? 'Mute sound' : 'Enable sound');
      var offIco = audBtn.querySelector('.ico-off');
      var onIco = audBtn.querySelector('.ico-on');
      if (offIco) offIco.hidden = enabled;
      if (onIco) onIco.hidden = !enabled;
      updateSoundGate();
    }

    function toggleAudienceSound() {
      enabled = !enabled;
      if (enabled) {
        autoplayBlocked = false;
        unlockAudioElements();
      } else {
        hush();
        stopBgm(250);
      }
      paintAudience();
    }

    audBtn.addEventListener('click', toggleAudienceSound);
    soundGate.addEventListener('click', function () {
      if (!enabled) enabled = true;
      autoplayBlocked = false;
      unlockAudioElements();
      paintAudience();
    });

    if (slot) slot.appendChild(audBtn);
    if (bcRoot) bcRoot.appendChild(soundGate);
    paintAudience();
    return;
  }

  // ── Organizer Panel (Draw Director) ────────────────────────────────────
  var root = document.createElement('div');
  root.className = 'ol-audio';
  root.innerHTML =
    '<button type="button" class="ol-audio__toggle" aria-expanded="false" aria-controls="ol-audio-panel">Broadcast audio</button>' +
    '<div class="ol-audio__panel" id="ol-audio-panel" role="group" aria-label="Broadcast audio settings" hidden>' +
    ' <button type="button" class="ol-audio__enable">Enable sound on this device</button>' +
    ' <label class="ol-audio__row"><input type="checkbox" data-pref="music"> Background soundtrack</label>' +
    ' <label class="ol-audio__row">Soundtrack <select data-pref="track">' +
    '   <option value="championship">Championship — cinematic orchestral</option>' +
    '   <option value="arena">Arena — modern esports stadium</option>' +
    '   <option value="suspense">Suspense — electronic tension</option>' +
    ' </select></label>' +
    ' <label class="ol-audio__row">Music volume <input type="range" data-pref="musicVol" min="0" max="1" step="0.05"></label>' +
    ' <label class="ol-audio__row"><input type="checkbox" data-pref="sfx"> Ceremony sound effects</label>' +
    ' <button type="button" data-act="preview">Preview soundtrack</button>' +
    ' <p class="ol-audio__note">Spectators follow your broadcast soundtrack and announcer settings automatically.</p>' +
    ' <label class="ol-audio__row"><input type="checkbox" data-pref="voice"> Voice announcer</label>' +
    ' <label class="ol-audio__row">Announcer style <select data-pref="voiceStyle">' +
    '   <option value="sports">Sports announcer</option>' +
    '   <option value="esports">Esports commentator</option>' +
    '   <option value="calm">Calm presenter</option>' +
    ' </select></label>' +
    ' <label class="ol-audio__row">Language <select data-pref="lang"><option value="en">English</option><option value="bn">বাংলা</option></select></label>' +
    ' <label class="ol-audio__row">Device voice <select data-pref="voiceName"></select></label>' +
    ' <label class="ol-audio__row">Voice volume <input type="range" data-pref="voiceVol" min="0" max="1" step="0.05"></label>' +
    ' <label class="ol-audio__row">Voice speed <input type="range" data-pref="rate" min="0.7" max="1.3" step="0.05"></label>' +
    ' <button type="button" data-act="test">Test announcement</button>' +
    ' <p class="ol-audio__note" data-voice-note></p>' +
    '</div>' +
    '<p class="ol-audio__live" aria-live="polite"></p>';

  var toggle = root.querySelector('.ol-audio__toggle');
  var panel = root.querySelector('.ol-audio__panel');
  var enableBtn = root.querySelector('.ol-audio__enable');
  var voiceNote = root.querySelector('[data-voice-note]');
  liveNoteEl = root.querySelector('.ol-audio__live');

  function fillVoices() {
    var select = root.querySelector('[data-pref="voiceName"]');
    var list = langVoices();
    select.textContent = '';
    select.add(new Option(list.some(function (v) { return v.localService; }) ? 'Device default (local)' : 'Choose a voice', ''));
    list.forEach(function (v) {
      select.add(new Option(v.name + (v.localService ? '' : ' (online)'), v.name));
    });
    select.value = list.some(function (v) { return v.name === prefs.voiceName; }) ? prefs.voiceName : '';
    voiceNote.textContent = !synth ? 'Speech synthesis is not available in this browser.'
      : !list.length ? 'No ' + (prefs.lang === 'bn' ? 'Bangla' : 'English') + ' voice on this device. Reveals stay on screen.'
      : !pickVoice() ? 'Only online voices are available on this device.' : '';
  }

  function paintOrganizer() {
    toggle.textContent = enabled ? 'Audio: On' : 'Audio: Off';
    enableBtn.textContent = enabled ? 'Mute this device' : 'Enable sound on this device';
  }

  toggle.addEventListener('click', function () {
    panel.hidden = !panel.hidden;
    toggle.setAttribute('aria-expanded', String(!panel.hidden));
    if (!panel.hidden) fillVoices();
  });

  enableBtn.addEventListener('click', function () {
    enabled = !enabled;
    if (enabled) unlockAudioElements();
    else { hush(); stopBgm(250); }
    paintOrganizer();
  });

  root.querySelectorAll('[data-pref]').forEach(function (el) {
    var name = el.getAttribute('data-pref');
    if (el.type === 'checkbox') el.checked = !!prefs[name];
    else if (name !== 'voiceName') el.value = prefs[name];

    el.addEventListener(el.type === 'range' ? 'input' : 'change', function () {
      prefs[name] = el.type === 'checkbox' ? el.checked : el.type === 'range' ? Number(el.value) : el.value;
      if (name === 'lang') { prefs.voiceName = ''; hush(); }
      if (name === 'track') {
        prefs.track = validTrack(prefs.track);
        ensureBgm(prefs.track);
        if (enabled && live && prefs.music) startBgm();
      }
      if (name === 'music') { if (prefs.music && live && enabled) startBgm(); else stopBgm(250); }
      if (name === 'musicVol') rampBgmVolume(targetBgmVol(), 120);
      if (name === 'voice' && !prefs.voice) hush();
      save();
      fillVoices();
      document.dispatchEvent(new CustomEvent('draw:broadcast-config-changed', { detail: currentSettings() }));
    });
  });

  var previewTimer = null;
  root.querySelector('[data-act="preview"]').addEventListener('click', function () {
    clearTimeout(previewTimer);
    if (!enabled) { enabled = true; paintOrganizer(); }
    ensureBgm(prefs.track);
    var prevLive = live;
    live = true;
    startBgm();
    if (!prevLive) {
      previewTimer = setTimeout(function () {
        if (!prevLive) { live = false; stopBgm(900); }
      }, 6500);
    }
  });

  root.querySelector('[data-act="test"]').addEventListener('click', function () {
    if (!enabled) { enabled = true; paintOrganizer(); }
    playSfx('reveal');
    setTimeout(function () { say(sentence('test')); }, 200);
  });

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !panel.hidden) {
      panel.hidden = true;
      toggle.setAttribute('aria-expanded', 'false');
      toggle.focus();
    }
  });

  if (synth && synth.addEventListener) synth.addEventListener('voiceschanged', fillVoices);
  document.body.appendChild(root);
  paintOrganizer();
})();
