/* OwnLobby Live Draw Broadcast Audio & Announcer Engine.
 *
 * Loads BEFORE broadcast.js so every WebSocket message and ceremony phase is captured from frame 1.
 * Uses pure Web Audio API (AudioContext + fetch('/tournaments/draw/sound/<key>/') -> decodeAudioData)
 * with ZERO <audio> elements and ZERO .mp3 URLs — preventing desktop download managers (IDM) from
 * intercepting ceremony audio while delivering seamless looping and zero-latency SFX on mobile & desktop.
 */
(function () {
  'use strict';

  var bcRoot = document.getElementById('bc-root');
  var audience = !!(bcRoot || document.querySelector('.spec-draw'));
  var SOUND_API_BASE = '/tournaments/draw/sound/';

  var TRACK_ALIASES = {
    championship: 'championship', arena: 'arena', suspense: 'suspense',
    ceremony: 'championship', ambient: 'suspense',
  };
  var VALID_SFX = {
    open: true, anticipation: true, tick: true, reveal: true, celebrate: true, finalize: true,
  };
  var VOICE_STYLES = {
    sports:  { rateMul: 1.00, pitch: 0.96 },
    esports: { rateMul: 1.12, pitch: 1.08 },
    calm:    { rateMul: 0.88, pitch: 0.92 },
  };

  function validTrack(v) { return TRACK_ALIASES[v] || 'championship'; }
  function validStyle(v) { return VOICE_STYLES[v] ? v : 'sports'; }

  var STORE = 'ol-draw-audio-v2';
  var prefs = {
    music: true,
    sfx: true,
    voice: true,
    musicVol: 0.42,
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

  // ── Pure Web Audio API Playback Engine (Zero <audio> tags / Zero IDM hijack) ──
  var synth = window.speechSynthesis || null;
  var enabled = false;
  var live = false;
  var speaking = 0;
  var autoplayBlocked = false;
  var said = new Set();
  var log = (window.__drawAudioLog = []);

  var AudioCtx = window.AudioContext || window.webkitAudioContext || null;
  var ctx = null;
  var masterGain = null;
  var bgmGain = null;
  var sfxGain = null;
  var bgmNode = null;
  var bgmTrackPlaying = '';
  var bgmStartedAt = 0;
  var bgmWantPlay = false;
  var decodedCache = {};
  var inflightFetch = {};

  function ensureContext() {
    if (!AudioCtx) return null;
    if (!ctx) {
      try {
        ctx = new AudioCtx();
        masterGain = ctx.createGain();
        bgmGain = ctx.createGain();
        sfxGain = ctx.createGain();
        bgmGain.gain.value = 0;
        sfxGain.gain.value = 1;
        bgmGain.connect(masterGain);
        sfxGain.connect(masterGain);
        masterGain.connect(ctx.destination);
      } catch (_) { ctx = null; }
    }
    return ctx;
  }

  function unlockContext() {
    var c = ensureContext();
    if (!c) return Promise.resolve(false);
    try {
      // iOS Safari synchronous silent-buffer unlock inside tap gesture
      var silent = c.createBuffer(1, 1, 22050);
      var src = c.createBufferSource();
      src.buffer = silent;
      src.connect(c.destination);
      src.start(0);
    } catch (_) {}
    if (c.state === 'suspended' && typeof c.resume === 'function') {
      return c.resume().then(function () {
        autoplayBlocked = (c.state !== 'running');
        return !autoplayBlocked;
      }).catch(function () {
        autoplayBlocked = true;
        return false;
      });
    }
    autoplayBlocked = (c.state !== 'running');
    return Promise.resolve(!autoplayBlocked);
  }

  function loadSoundBuffer(key) {
    if (decodedCache[key]) return Promise.resolve(decodedCache[key]);
    if (inflightFetch[key]) return inflightFetch[key];
    var c = ensureContext();
    if (!c) return Promise.resolve(null);
    inflightFetch[key] = fetch(SOUND_API_BASE + encodeURIComponent(key) + '/', {
      credentials: 'same-origin',
      headers: { 'Accept': 'application/octet-stream' },
    }).then(function (resp) {
      if (!resp.ok) throw new Error('HTTP ' + resp.status);
      return resp.arrayBuffer();
    }).then(function (arr) {
      return c.decodeAudioData(arr);
    }).then(function (audioBuf) {
      decodedCache[key] = audioBuf;
      delete inflightFetch[key];
      return audioBuf;
    }).catch(function (err) {
      delete inflightFetch[key];
      log.push({ loadError: key, error: String(err && err.message || err) });
      return null;
    });
    return inflightFetch[key];
  }

  window.OwnLobbyDrawAudio = {
    settings: currentSettings,
    status: function () {
      var playing = !!(bgmNode && ctx && ctx.state === 'running');
      return {
        enabled: enabled,
        live: live,
        music: prefs.music,
        sfx: prefs.sfx,
        track: prefs.track,
        bgmPlaying: playing,
        bgmTime: playing ? Number((ctx.currentTime - bgmStartedAt).toFixed(2)) : 0,
        autoplayBlocked: autoplayBlocked,
        engine: 'webaudio',
      };
    },
  };

  function showAudioToast(text) {
    var toast = document.getElementById('bc-audio-toast');
    if (!toast || !text) return;
    toast.textContent = text;
    toast.hidden = false;
    clearTimeout(showAudioToast._t);
    showAudioToast._t = setTimeout(function () { toast.hidden = true; }, 2400);
  }

  function targetBgmVol() {
    if (!enabled || !prefs.music) return 0;
    return Math.max(0, Math.min(1, Number(prefs.musicVol || 0.42) * (speaking ? 0.22 : 1.0)));
  }

  function rampBgmVolume(target, durationMs, onDone) {
    if (!bgmGain || !ctx) { if (onDone) onDone(); return; }
    var now = ctx.currentTime;
    var dur = Math.max(0.02, (durationMs || 250) / 1000);
    var endVol = Math.max(0, Math.min(1, target));
    try {
      bgmGain.gain.cancelScheduledValues(now);
      bgmGain.gain.setValueAtTime(bgmGain.gain.value, now);
      bgmGain.gain.linearRampToValueAtTime(endVol, now + dur);
    } catch (_) {
      bgmGain.gain.value = endVol;
    }
    if (onDone) setTimeout(onDone, Math.ceil(dur * 1000) + 20);
  }

  function ensureBgm(trackKey) {
    var key = validTrack(trackKey);
    loadSoundBuffer(key);
    if (bgmTrackPlaying && bgmTrackPlaying !== key && bgmNode) {
      var shouldRestart = enabled && prefs.music && live;
      stopBgmImmediate();
      if (shouldRestart) startBgm();
    }
    return key;
  }

  function stopBgmImmediate() {
    bgmWantPlay = false;
    if (bgmNode) {
      try { bgmNode.stop(); bgmNode.disconnect(); } catch (_) {}
      bgmNode = null;
    }
    bgmTrackPlaying = '';
  }

  function startBgm() {
    if (!enabled || !prefs.music) return;
    var c = ensureContext();
    if (!c) return;
    var key = validTrack(prefs.track);
    bgmWantPlay = true;
    if (bgmNode && bgmTrackPlaying === key && c.state === 'running') {
      rampBgmVolume(targetBgmVol(), 350);
      return;
    }
    log.push({ music: 'start', track: key });
    unlockContext().then(function (ok) {
      if (!bgmWantPlay || !enabled || !prefs.music) return;
      if (!ok) {
        autoplayBlocked = true;
        log.push({ music: 'blocked', error: 'AudioContext suspended' });
        updateSoundGate();
        return;
      }
      autoplayBlocked = false;
      updateSoundGate();
      loadSoundBuffer(key).then(function (buf) {
        if (!buf || !bgmWantPlay || !enabled || !prefs.music || validTrack(prefs.track) !== key) return;
        stopBgmImmediate();
        bgmWantPlay = true;
        try {
          var node = c.createBufferSource();
          node.buffer = buf;
          node.loop = true;
          node.connect(bgmGain);
          bgmGain.gain.setValueAtTime(0.01, c.currentTime);
          node.start(0);
          bgmNode = node;
          bgmTrackPlaying = key;
          bgmStartedAt = c.currentTime;
          rampBgmVolume(targetBgmVol(), 550);
        } catch (err) {
          log.push({ music: 'error', error: String(err && err.message || err) });
        }
      });
    });
  }

  function stopBgm(fadeMs) {
    bgmWantPlay = false;
    if (!bgmNode) return;
    log.push({ music: 'stop', fadeMs: fadeMs || 280 });
    var nodeRef = bgmNode;
    rampBgmVolume(0, fadeMs || 280, function () {
      if (!bgmWantPlay && bgmNode === nodeRef) {
        stopBgmImmediate();
      }
    });
  }

  function playSfx(name) {
    if (!enabled || prefs.sfx === false || !VALID_SFX[name]) return;
    var c = ensureContext();
    if (!c) return;
    if (c.state === 'suspended') {
      c.resume().catch(function () {});
    }
    loadSoundBuffer(name).then(function (buf) {
      if (!buf || !enabled || prefs.sfx === false || !ctx || ctx.state !== 'running') return;
      try {
        var src = ctx.createBufferSource();
        var g = ctx.createGain();
        var vol = name === 'tick' ? 0.42 : Math.min(1, Math.max(0.35, Number(prefs.musicVol || 0.42) * 1.45));
        g.gain.value = vol;
        src.buffer = buf;
        src.connect(g);
        g.connect(sfxGain);
        src.start(0);
        if (name !== 'tick') log.push({ sfx: name });
      } catch (_) {}
    });
  }

  function unlockAndStart(showFeedback) {
    unlockContext().then(function () {
      // Pre-warm BGM & SFX buffers cleanly via octet-stream fetch (zero IDM popups)
      loadSoundBuffer(validTrack(prefs.track));
      ['tick', 'open', 'anticipation', 'reveal', 'celebrate', 'finalize'].forEach(loadSoundBuffer);

      if (live && prefs.music) {
        startBgm();
        if (showFeedback) showAudioToast('Broadcast sound on');
      } else {
        playSfx('tick');
        updateSoundGate();
        if (showFeedback) showAudioToast(live ? 'Sound effects on' : 'Sound ready — music starts with the draw');
      }
    });
  }

  // ── Voice Announcer ────────────────────────────────────────────────────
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
      if (kind === 'reveal') return name + ' জায়গা করে নিয়েছেন গ্রুপ ' + bg + '-তে।';
      if (kind === 'bulk') return 'বাকি সবাইকে গ্রুপে রাখা হয়েছে।';
      if (kind === 'complete') return 'গ্রুপ ড্র সম্পন্ন হয়েছে।';
      return 'এটি একটি পরীক্ষামূলক ঘোষণা। রাফি আহমেদ গ্রুপ এ-তে।';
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

  // ── Event Synchronization ──────────────────────────────────────────────
  function applyBroadcastAudio(audio) {
    if (!audio || typeof audio !== 'object') return;
    if (typeof audio.music === 'boolean') prefs.music = audio.music;
    if (typeof audio.sfx === 'boolean') prefs.sfx = audio.sfx;
    if (typeof audio.voice === 'boolean') prefs.voice = audio.voice;
    var nextTrack = validTrack(audio.track);
    if (nextTrack !== prefs.track) {
      prefs.track = nextTrack;
      if (bgmNode) ensureBgm(nextTrack);
    }
    if (typeof audio.musicVol === 'number') prefs.musicVol = audio.musicVol;
    if (typeof audio.voiceVol === 'number') prefs.voiceVol = audio.voiceVol;
    if (typeof audio.rate === 'number') prefs.rate = audio.rate;
    if (audio.lang === 'bn' || audio.lang === 'en') prefs.lang = audio.lang;
    if (audio.voiceStyle) prefs.voiceStyle = validStyle(audio.voiceStyle);
    prefs.voiceName = '';
    if (!prefs.music) stopBgm(300);
    else if (enabled && live) startBgm();
    else rampBgmVolume(targetBgmVol(), 200);
    if (!prefs.voice) hush();
    if (audience) updateSoundGate();
  }

  function keyOf(d) { return [d.group, d.slot, d.name].join('|'); }

  document.addEventListener('draw:phase', function (e) {
    var d = e.detail || {};
    if (d.phase === 'open') playSfx('open');
    else if (d.phase === 'anticipation') playSfx('anticipation');
    else if (d.phase === 'tick') playSfx('tick');
    else if (d.phase === 'celebrate') playSfx('celebrate');
    else if (d.phase === 'reveal') playSfx('reveal');
    else if (d.phase === 'finalize') playSfx('finalize');
  });

  document.addEventListener('draw:reveal', function (e) {
    var d = e.detail || {};
    if (!d.name || said.has(keyOf(d))) return;
    said.add(keyOf(d));
    live = true;
    if (enabled && prefs.music && !bgmNode) startBgm();
    setTimeout(function () { say(sentence('reveal', d.name, d.group)); }, 220);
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

  document.addEventListener('visibilitychange', function () {
    if (document.hidden) {
      if (ctx && ctx.state === 'running') ctx.suspend().catch(function () {});
    } else if (enabled && live && prefs.music) {
      if (ctx && ctx.state === 'suspended') ctx.resume().catch(function () {});
      if (!bgmNode) startBgm();
    }
  });
  window.addEventListener('pagehide', function () { hush(); stopBgm(100); });

  // ── Audience UI: Header Sound Pill + Waiting Hero CTA + Floating Gate ──
  var audBtn = null;
  var soundGate = null;
  var waitSoundBtn = document.getElementById('bc-wait-sound');
  var waitSoundLbl = document.getElementById('bc-wait-sound-label');
  var liveNoteEl = null;
  function note(text) { if (liveNoteEl) liveNoteEl.textContent = text; }

  function updateSoundGate() {
    if (!audience || !audBtn) return;
    // Highlight the header Sound pill directly instead of a floating bottom pill that overlaps slot 5 / My Group!
    var wantsAudio = (prefs.music || prefs.voice || prefs.sfx) && live;
    var needsTap = wantsAudio && (!enabled || autoplayBlocked);
    audBtn.classList.toggle('needs-tap', needsTap);
    var lbl = audBtn.querySelector('.sound-lbl');
    if (lbl) lbl.textContent = enabled ? 'On' : (needsTap ? 'Tap Sound' : 'Sound');
    if (soundGate) soundGate.hidden = true;
  }

  if (audience) {
    var slot = document.getElementById('bc-audio-slot');
    audBtn = document.createElement('button');
    audBtn.type = 'button';
    audBtn.className = 'sound-pill';
    audBtn.id = 'bc-sound-btn';
    audBtn.setAttribute('aria-pressed', 'false');
    audBtn.setAttribute('aria-label', 'Enable broadcast sound');
    audBtn.innerHTML =
      '<svg class="ico ico-off" viewBox="0 0 24 24" aria-hidden="true"><path d="M11 5L6 9H2v6h4l5 4V5z"/><line x1="23" y1="9" x2="17" y2="15"/><line x1="17" y1="9" x2="23" y2="15"/></svg>' +
      '<svg class="ico ico-on" style="display:none" viewBox="0 0 24 24" aria-hidden="true"><path d="M11 5L6 9H2v6h4l5 4V5z"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/></svg>' +
      '<span class="sound-lbl">Sound</span>';

    soundGate = document.createElement('button');
    soundGate.type = 'button';
    soundGate.className = 'sound-gate';
    soundGate.hidden = true;
    soundGate.innerHTML =
      '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M11 5L6 9H2v6h4l5 4V5z"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/></svg>' +
      '<span>Tap for broadcast sound</span>';

    function paintAudience() {
      audBtn.setAttribute('aria-pressed', String(enabled));
      audBtn.setAttribute('aria-label', enabled ? 'Mute broadcast sound' : 'Enable broadcast sound');
      var offIco = audBtn.querySelector('.ico-off');
      var onIco = audBtn.querySelector('.ico-on');
      var lbl = audBtn.querySelector('.sound-lbl');
      if (offIco) offIco.style.display = enabled ? 'none' : '';
      if (onIco) onIco.style.display = enabled ? '' : 'none';
      if (lbl) lbl.textContent = enabled ? 'On' : 'Sound';
      if (waitSoundLbl) waitSoundLbl.textContent = enabled ? 'Broadcast Sound Ready ✓' : 'Enable Broadcast Sound';
      updateSoundGate();
    }

    function setAudienceSound(next) {
      enabled = !!next;
      if (enabled) {
        autoplayBlocked = false;
        unlockAndStart(true);
      } else {
        hush();
        stopBgm(220);
        showAudioToast('Sound muted');
      }
      paintAudience();
    }

    audBtn.addEventListener('click', function () { setAudienceSound(!enabled); });
    soundGate.addEventListener('click', function () { setAudienceSound(true); });
    if (waitSoundBtn) waitSoundBtn.addEventListener('click', function () { setAudienceSound(!enabled); });

    if (slot) slot.appendChild(audBtn);
    if (bcRoot) bcRoot.appendChild(soundGate);

    // Hydrate if snapshot arrived before audio script executed
    if (window.__lastDrawSnapshot) {
      var snap = window.__lastDrawSnapshot;
      if (snap.broadcast_config && snap.broadcast_config.audio) applyBroadcastAudio(snap.broadcast_config.audio);
      live = !snap.finalized && !!(snap.groups && snap.groups.length);
    }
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
    list.forEach(function (v) { select.add(new Option(v.name + (v.localService ? '' : ' (online)'), v.name)); });
    select.value = list.some(function (v) { return v.name === prefs.voiceName; }) ? prefs.voiceName : '';
    voiceNote.textContent = !synth ? 'Speech synthesis is not available in this browser.'
      : !list.length ? 'No ' + (prefs.lang === 'bn' ? 'Bangla' : 'English') + ' voice on this device.'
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
    if (enabled) unlockAndStart(false);
    else { hush(); stopBgm(220); }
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
      if (name === 'music') { if (prefs.music && live && enabled) startBgm(); else stopBgm(220); }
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
        if (!prevLive) { live = false; stopBgm(800); }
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
