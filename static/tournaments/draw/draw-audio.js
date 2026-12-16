/* Live draw sound: an original synthesized music loop and spoken reveals, per playback device.
 *
 * Listens to events the draw pages raise; it never talks to the server, so nothing here can change or delay a draw.
 *   draw:reveal {name, group, slot}  one participant has just been shown
 *   draw:msg    {type, ...}          the raw draw message (open, snapshot, bulk, undo, complete, abort)
 */
(function () {
  'use strict';
  var audience = !!document.querySelector('.spec-draw');
  var STORE = 'ol-draw-audio';
  var prefs = { music: true, voice: true, musicVol: 0.35, track: 'ceremony', voiceVol: 1, rate: 0.95, lang: 'bn', voiceName: '' };
  if (!audience) { try { Object.assign(prefs, JSON.parse(localStorage.getItem(STORE) || '{}')); } catch (e) {} }
  else { prefs.music = false; prefs.voice = false; prefs.voiceName = ''; }
  window.OwnLobbyDrawAudio = { settings: function () { return {music: !!prefs.music, voice: !!prefs.voice, musicVol: prefs.musicVol, track: prefs.track, voiceVol: prefs.voiceVol, rate: prefs.rate, lang: prefs.lang}; } };
  function save() { try { localStorage.setItem(STORE, JSON.stringify(prefs)); } catch (e) {} }

  var synth = window.speechSynthesis || null;
  var Ctx = window.AudioContext || window.webkitAudioContext || null;
  var enabled = false, live = false, ctx = null, bus = null, timer = null, nextBeat = 0, beat = 0, speaking = 0;
  var said = new Set();   // reveals already announced on this page: reconnects and duplicates stay silent
  var log = (window.__drawAudioLog = []);   // what was asked of the speech and music engines, for checking

  // ── Music: four chords and a soft pulse, written for OwnLobby; no audio file involved ──
  // Three original synthesized scores. No external recording or licensed track.
  var SCORES = {
    ceremony: {bpm:84, chords:[[220,261.63,329.63],[174.61,220,261.63],[130.81,196,329.63],[196,246.94,293.66]], pad:'triangle', pulse:.16, pattern:[0,2,1,2]},
    arena: {bpm:112, chords:[[146.83,174.61,220],[130.81,164.81,196],[116.54,146.83,174.61],[130.81,164.81,196]], pad:'triangle', pulse:.26, pattern:[0,1,2,1]},
    ambient: {bpm:64, chords:[[196,246.94,293.66],[164.81,196,246.94],[130.81,164.81,196],[146.83,220,293.66]], pad:'sine', pulse:.06, pattern:[2,1,2,0]}
  };
  function validTrack(v) { return Object.prototype.hasOwnProperty.call(SCORES,v) ? v : 'ceremony'; }
  prefs.track = validTrack(prefs.track);
  function tone(freq, at, dur, type, peak) {
    var o = ctx.createOscillator(), g = ctx.createGain();
    o.type = type; o.frequency.value = freq;
    g.gain.setValueAtTime(0, at);
    g.gain.linearRampToValueAtTime(peak, at + Math.min(0.25, dur / 3));
    g.gain.exponentialRampToValueAtTime(0.001, at + dur);
    o.connect(g); g.connect(bus); o.start(at); o.stop(at + dur + 0.05);
  }
  function schedule() {
    var score = SCORES[validTrack(prefs.track)], duration = 60 / score.bpm;
    // Skip an overdue queue after a suspended/backgrounded tab.
    if (nextBeat < ctx.currentTime - 1) nextBeat = ctx.currentTime + .03;
    while (nextBeat < ctx.currentTime + .4) {
      var chord = score.chords[Math.floor(beat / 8) % score.chords.length];
      if (beat % 8 === 0) chord.forEach(function(f){ tone(f,nextBeat,duration*7.7,score.pad,.065); });
      if (beat % 2 === 0 || prefs.track === 'arena') tone(chord[0]/2,nextBeat,duration*.7,'sine',score.pulse);
      if (prefs.track !== 'ambient' || beat % 2 === 0) tone(chord[score.pattern[beat%4]]*2,nextBeat+duration*.28,duration*.55,'sine',.042);
      beat++; nextBeat += duration;
    }
  }
  function revealCue() {
    if (!enabled || !prefs.music || !ctx || ctx.state !== 'running') return;
    var now = ctx.currentTime + .015;
    [392,493.88,587.33].forEach(function(f,i){tone(f,now+i*.095,.48,'sine',.12);});
  }
  function level() { return prefs.musicVol * (speaking ? 0.25 : 1); }   // duck under the voice
  function setLevel(seconds) {
    if (!bus) return;
    bus.gain.cancelScheduledValues(ctx.currentTime);
    bus.gain.setTargetAtTime(level(), ctx.currentTime, seconds || 0.15);
  }
  function startMusic() {
    if (!enabled || !prefs.music || !ctx || timer) return;
    nextBeat = ctx.currentTime + 0.05; beat = 0;
    bus.gain.setValueAtTime(0, ctx.currentTime); setLevel(0.6);
    schedule(); timer = setInterval(schedule, 100);
    log.push({ music: 'start' });
  }
  function stopMusic(fade) {
    if (!timer) return;
    clearInterval(timer); timer = null;
    bus.gain.cancelScheduledValues(ctx.currentTime);
    bus.gain.setTargetAtTime(0, ctx.currentTime, (fade || 0.3) / 3);
    log.push({ music: 'stop', fade: fade || 0.3 });
  }

  // ── Voice ──
  function voices() { return synth ? synth.getVoices() : []; }
  function langVoices() {
    return voices().filter(function (v) { return v.lang.toLowerCase().indexOf(prefs.lang) === 0; });
  }
  function pickVoice() {
    var list = langVoices();
    return list.find(function (v) { return v.name === prefs.voiceName; })
      // Never choose an online voice by itself: it would send names to the voice vendor.
      || list.find(function (v) { return v.localService; }) || null;
  }
  var BN_LETTER = { A: 'এ', B: 'বি', C: 'সি', D: 'ডি', E: 'ই', F: 'এফ', G: 'জি', H: 'এইচ', I: 'আই', J: 'জে', K: 'কে', L: 'এল', M: 'এম', N: 'এন', O: 'ও', P: 'পি' };
  function sentence(kind, name, group) {
    var g = String(group || '').replace(/^group\s+/i, '');
    name = String(name || '').replace(/[_-]+/g, ' ');   // usernames read as words
    if (prefs.lang === 'bn') {
      if (kind === 'reveal') return name + ' জায়গা করে নিয়েছেন গ্রুপ ' + (BN_LETTER[g] || g) + '-তে।';
      if (kind === 'bulk') return 'বাকি সবাইকে গ্রুপে রাখা হয়েছে।';
      if (kind === 'complete') return 'গ্রুপ ড্র সম্পন্ন হয়েছে।';
      return 'এটি একটি পরীক্ষামূলক ঘোষণা। প্লেয়ার সেভেন জায়গা করে নিয়েছেন গ্রুপ সি-তে।';
    }
    if (kind === 'reveal') return name + ' has been drawn into Group ' + g + '.';
    if (kind === 'bulk') return 'All remaining participants have been placed.';
    if (kind === 'complete') return 'The group draw is complete.';
    return 'This is a test announcement. Player Seven has been drawn into Group C.';
  }
  function say(text) {
    note(text);
    if (!enabled || !prefs.voice || !synth) return;
    var voice = pickVoice();
    log.push({ say: text, lang: prefs.lang, voice: voice ? voice.name : null });
    if (!voice) return;   // the wrong-language voice would mangle it; the text line still shows
    try {
      synth.cancel(); speaking = 0;   // a newer reveal makes the older one stale
      var u = new SpeechSynthesisUtterance(text);
      u.voice = voice; u.lang = voice.lang; u.volume = prefs.voiceVol; u.rate = prefs.rate;
      var done = function () { speaking = 0; setLevel(0.5); };
      u.onstart = function () { speaking = 1; setLevel(0.1); log.push({ spoke: 'start' }); };
      u.onend = function () { log.push({ spoke: 'end' }); done(); };
      u.onerror = function (e) { log.push({ spoke: 'error', error: e.error }); done(); };
      synth.speak(u);
    } catch (e) { log.push({ spoke: 'error', error: String(e) }); speaking = 0; }
  }
  function hush() { if (synth) synth.cancel(); speaking = 0; setLevel(); }

  // ── Draw events ──
  function key(d) { return [d.group, d.slot, d.name].join('|'); }
  document.addEventListener('draw:reveal', function (e) {
    var d = e.detail || {};
    if (!d.name || said.has(key(d))) return;
    said.add(key(d));
    live = true; startMusic();
    revealCue(); say(sentence('reveal', d.name, d.group));
  });
  document.addEventListener('draw:msg', function (e) {
    var m = e.detail || {};
    if (audience && (m.type === 'draw_session_open' || m.type === 'draw_session_snapshot')) {
      var config = m.type === 'draw_session_open' ? m.broadcast_config : (m.session || {}).broadcast_config;
      var audio = (config || {}).audio || {};
      prefs.music = audio.music === true; prefs.voice = audio.voice === true;
      var nextTrack = validTrack(audio.track);
      if (nextTrack !== prefs.track) { stopMusic(.15); prefs.track = nextTrack; }
      prefs.musicVol = typeof audio.musicVol === 'number' ? audio.musicVol : .35;
      prefs.voiceVol = typeof audio.voiceVol === 'number' ? audio.voiceVol : 1;
      prefs.rate = typeof audio.rate === 'number' ? audio.rate : .95;
      prefs.lang = audio.lang === 'bn' ? 'bn' : 'en';
      prefs.voiceName = ''; // device-local voice only, never send player names to a vendor
      if (!prefs.music) stopMusic(.3); else setLevel();
      if (!prefs.voice) hush();
      root.hidden = !prefs.music && !prefs.voice;
    }
    if (m.type === 'draw_session_open') { said.clear(); live = true; startMusic(); }
    // A snapshot is history (late viewer, refresh, reconnect): follow its state, announce nothing.
    else if (m.type === 'draw_session_snapshot') {
      var s = m.session || {};
      live = !s.finalized && !!s.groups;
      if (live) startMusic(); else stopMusic(1);
    }
    else if (m.type === 'bulk_drawn') { hush(); say(sentence('bulk')); }
    else if (m.type === 'draw_undone') { hush(); said.forEach(function (k) { if (k.indexOf(m.group + '|') === 0) said.delete(k); }); }
    else if (m.type === 'draw_complete') { live = false; say(sentence('complete')); stopMusic(4); }
    else if (m.type === 'draw_aborted') { live = false; said.clear(); hush(); stopMusic(0.5); }
  });

  // ── Controls ──
  var root = document.createElement('div');
  root.className = 'ol-audio';
  root.innerHTML =
    '<button type="button" class="ol-audio__toggle" aria-expanded="false" aria-controls="ol-audio-panel">🔇 Sound off</button>' +
    '<div class="ol-audio__panel" id="ol-audio-panel" role="group" aria-label="Draw sound" hidden>' +
    ' <button type="button" class="ol-audio__enable">Enable sound on this device</button>' +
    ' <label class="ol-audio__row"><input type="checkbox" data-pref="music"> Background music</label>' +
    ' <label class="ol-audio__row">Music volume <input type="range" data-pref="musicVol" min="0" max="1" step="0.05"></label>' +
    ' <label class="ol-audio__row">Soundtrack <select data-pref="track"><option value="ceremony">Ceremony - warm cinematic</option><option value="arena">Arena - rhythmic pulse</option><option value="ambient">Ambient - slow suspense</option></select></label>' +
    ' <button type="button" data-act="preview">Preview music</button>' +
    ' <p class="ol-audio__note">Choose the soundtrack before starting the draw. Viewers follow the published setting.</p>' +
    ' <label class="ol-audio__row"><input type="checkbox" data-pref="voice"> Voice announcements</label>' +
    ' <label class="ol-audio__row">Language <select data-pref="lang"><option value="bn">বাংলা</option><option value="en">English</option></select></label>' +
    ' <label class="ol-audio__row">Voice <select data-pref="voiceName"></select></label>' +
    ' <label class="ol-audio__row">Voice volume <input type="range" data-pref="voiceVol" min="0" max="1" step="0.05"></label>' +
    ' <label class="ol-audio__row">Speed <input type="range" data-pref="rate" min="0.7" max="1.3" step="0.05"></label>' +
    ' <button type="button" data-act="test">Test announcement</button>' +
    ' <p class="ol-audio__note" data-voice-note></p>' +
    '</div>' +
    '<p class="ol-audio__live" aria-live="polite"></p>';
  var toggle = root.querySelector('.ol-audio__toggle'), panel = root.querySelector('.ol-audio__panel');
  var enableBtn = root.querySelector('.ol-audio__enable'), voiceNote = root.querySelector('[data-voice-note]');
  function note(text) { root.querySelector('.ol-audio__live').textContent = text; }

  function fillVoices() {
    var select = root.querySelector('[data-pref="voiceName"]'), list = langVoices();
    select.textContent = '';
    select.add(new Option(list.some(function (v) { return v.localService; }) ? 'Device default' : 'Choose a voice', ''));
    list.forEach(function (v) { select.add(new Option(v.name + (v.localService ? '' : ' (online: names are sent to its vendor)'), v.name)); });
    select.value = list.some(function (v) { return v.name === prefs.voiceName; }) ? prefs.voiceName : '';
    voiceNote.textContent = !synth ? 'This browser cannot speak. Reveals stay on screen as text.'
      : !list.length ? 'No ' + (prefs.lang === 'bn' ? 'Bangla' : 'English') + ' voice on this device. Reveals stay on screen as text.'
      : !pickVoice() ? 'Only online voices here. Pick one to use it.' : '';
    if (!Ctx) voiceNote.textContent += ' Music is not available in this browser.';
  }
  function paint() {
    if (audience) { toggle.textContent = enabled ? 'Mute' : 'Enable sound'; toggle.setAttribute('aria-pressed', String(enabled)); return; }
    toggle.textContent = enabled ? '🔊 Sound on' : '🔇 Sound off';
    enableBtn.textContent = enabled ? 'Mute this device' : 'Enable sound on this device';
  }
  toggle.addEventListener('click', function () {
    if (audience) { enableBtn.click(); return; }
    panel.hidden = !panel.hidden; toggle.setAttribute('aria-expanded', String(!panel.hidden));
    if (!panel.hidden) fillVoices();
  });
  enableBtn.addEventListener('click', function () {
    enabled = !enabled;
    if (enabled) {
      if (Ctx && !ctx) { ctx = new Ctx(); bus = ctx.createGain(); bus.gain.value = 0; bus.connect(ctx.destination); }
      if (ctx && ctx.resume) ctx.resume();
      if (live) startMusic();
    } else { hush(); stopMusic(0.3); }
    paint();
  });
  root.querySelectorAll('[data-pref]').forEach(function (el) {
    var name = el.getAttribute('data-pref');
    if (el.type === 'checkbox') el.checked = !!prefs[name]; else if (name !== 'voiceName') el.value = prefs[name];
    el.addEventListener(el.type === 'range' ? 'input' : 'change', function () {
      prefs[name] = el.type === 'checkbox' ? el.checked : el.type === 'range' ? Number(el.value) : el.value;
      if (name === 'lang') { prefs.voiceName = ''; hush(); }
      save(); fillVoices();
      if (name === 'music') { if (prefs.music && live) startMusic(); else stopMusic(0.3); }
      if (name === 'track') { prefs.track = validTrack(prefs.track); stopMusic(.15); if (live && prefs.music) startMusic(); }
      if (name === 'musicVol') setLevel();
      if (name === 'voice' && !prefs.voice) hush();
    });
  });
  root.querySelector('[data-act="preview"]').addEventListener('click', function () {
    if (!enabled) enableBtn.click();
    startMusic();
    if (!live) setTimeout(function () { if (!live) stopMusic(2); }, 6000);
  });
  root.querySelector('[data-act="test"]').addEventListener('click', function () {
    if (!enabled) enableBtn.click();
    say(sentence('test'));
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !panel.hidden) { panel.hidden = true; toggle.setAttribute('aria-expanded', 'false'); toggle.focus(); }
  });
  if (!audience && synth && synth.addEventListener) synth.addEventListener('voiceschanged', fillVoices);
  window.addEventListener('pagehide', function () { hush(); stopMusic(.1); });
  if (audience) {
    root.classList.add('ol-audio--audience');
    root.hidden = true;
    panel.remove();
    toggle.removeAttribute('aria-expanded');
    toggle.removeAttribute('aria-controls');
    // The detached enable button still handles the user's playback gesture.
    document.querySelector('.spec-header-right').appendChild(root);
  } else document.body.appendChild(root);
  paint();
})();
