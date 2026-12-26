/**
 * phase-map-veto.js — teams ban and pick maps in turn.
 *
 * Reads workflow.veto {sequence, step, pool, bans, picks, step_expires_at, time_per_action_seconds, last_action},
 * workflow.map_pool_meta [{name, image_url}] and workflow.coin_toss. The server owns the clock and the rules.
 */
(function () {
  'use strict';
  if (!window.MatchRoom) return;

  function name(c, side) { return String(c.participantForSide(side).name || 'Side ' + side); }

  function secondsLeft(iso) {
    var end = Date.parse(iso || '');
    return isNaN(end) ? null : Math.max(0, Math.floor((end - Date.now()) / 1000));
  }

  function turn(c) {
    var veto = c.asObject(c.asObject(c.state.room.workflow).veto);
    var steps = c.asList(veto.sequence);
    var index = Math.max(0, c.toInt(veto.step, 0));
    var step = c.asObject(steps[index]);
    return { veto: veto, steps: steps, index: index, side: c.toInt(step.side, 0) || 1, action: step.action === 'pick' ? 'pick' : 'ban' };
  }

  // What happened to each map so far: {ascent: {action, side, game}}
  function played(c, now) {
    var bans = c.asList(now.veto.bans).slice();
    var picks = c.asList(now.veto.picks).slice();
    var out = {};
    var game = 0;
    now.steps.slice(0, now.index).forEach(function (step) {
      var pick = step.action === 'pick';
      var map = String((pick ? picks : bans).shift() || '');
      if (map) out[map.toLowerCase()] = { action: pick ? 'pick' : 'ban', side: c.toInt(step.side, 1), game: pick ? ++game : 0 };
    });
    return out;
  }

  window.MatchRoom.registerPhase('map_veto', {
    label: function () { return 'Map veto'; },
    narrative: function () { return 'Teams ban and pick maps in turn.'; },

    render: function (c) {
      var workflow = c.asObject(c.state.room.workflow);
      var now = turn(c);
      var staff = c.bool(c.asObject(c.state.room.me).is_staff, false);
      var mine = c.mySide() === now.side;
      var left = secondsLeft(now.veto.step_expires_at);
      var open = (mine || staff) && !c.waitingLocked() && !c.state.requestBusy && left !== 0;
      var done = played(c, now);
      var images = {};
      c.asList(workflow.map_pool_meta).forEach(function (map) { if (map && map.image_url) images[String(map.name).toLowerCase()] = map.image_url; });

      var bans = now.steps.filter(function (step) { return step.action !== 'pick'; }).length;
      var picks = now.steps.length - bans;
      var pool = c.mapPool();
      var rule = [bans && bans + (bans === 1 ? ' ban' : ' bans'), picks && picks + (picks === 1 ? ' pick' : ' picks')].filter(Boolean).join(' and ') + '.' +
        (picks < c.toInt(c.asObject(c.state.room.match).best_of, 1) ? ' The last map left is the decider.' : '');
      var toss = c.toInt(c.asObject(workflow.coin_toss).winner_side, 0);
      var last = c.asObject(now.veto.last_action);
      var note = last.auto ? 'Time ran out, so ' + last.item + ' was ' + (last.action === 'pick' ? 'picked' : 'banned') + ' at random.'
        : (!now.index && toss ? name(c, toss) + ' won the coin toss and starts.' : '');
      var say = left === 0 ? 'Time is up. A map is chosen at random.'
        : mine ? 'Your turn: ' + now.action + ' a map' : name(c, now.side) + ' is ' + (now.action === 'pick' ? 'picking' : 'banning') + ' a map';

      var cards = pool.map(function (map) {
        var key = String(map).toLowerCase();
        var did = done[key];
        var status = did ? (did.action === 'pick' ? 'Game ' + did.game + ', ' : 'Banned, ') + name(c, did.side) : (open ? (now.action === 'pick' ? 'Pick' : 'Ban') : 'Open');
        return '<li><button type="button" class="room-map"' + (did ? ' data-state="' + did.action + '"' : '') +
          (open && !did ? ' data-action="veto-map" data-map="' + encodeURIComponent(map) + '"' : ' disabled') + '>' +
          (images[key] ? '<img src="' + c.esc(images[key]) + '" alt="" loading="lazy">' : '') +
          '<strong>' + c.esc(map) + '</strong><small>' + c.esc(status) + '</small></button></li>';
      }).join('');

      return '<section class="room-stage" aria-labelledby="room-veto-heading">' +
        '<header><h3 id="room-veto-heading">Map veto</h3><p>' + c.esc(rule) + '</p></header>' +
        '<div class="room-turn"' + (mine ? ' data-mine' : '') + ' role="status"><div><strong>' + c.esc(say) + '</strong>' +
        '<small>Step ' + Math.min(now.index + 1, now.steps.length) + ' of ' + now.steps.length + (note ? '. ' + c.esc(note) : '') + '</small></div>' +
        (left === null ? '' : '<span class="room-turn__time" data-veto-timer aria-label="Seconds left">' + left + '</span>') + '</div>' +
        (cards ? '<ul class="room-maps">' + cards + '</ul>' : '<p class="room-wait">This event has no maps yet. Ask the organizer to add them.</p>') +
        '</section>';
    },

    onAction: async function (action, trigger, c) {
      if (action !== 'veto-map') return false;
      await c.sendWorkflowAction('veto_action', { item: decodeURIComponent(trigger.getAttribute('data-map') || ''), expected_action: turn(c).action });
      return true;
    },

    // Every second. If the server's own sweep has not moved the step 3 seconds after the time ran out, the side to act asks for it.
    onTick: function (c) {
      var now = turn(c);
      var left = secondsLeft(now.veto.step_expires_at);
      if (left === null) { c.state._vetoForceAt = 0; return; }
      var clock = document.querySelector('[data-veto-timer]');
      if (clock) {
        clock.textContent = String(left);
        clock.classList.toggle('is-urgent', left <= 5);
      }
      if (left > 0 || c.state.requestBusy) return;
      if (c.mySide() !== now.side && !c.bool(c.asObject(c.state.room.me).is_staff, false)) return;
      if (!c.state._vetoForceAt) c.state._vetoForceAt = Date.now();
      else if (Date.now() - c.state._vetoForceAt > 3000 && !c.state._vetoForceFired) {
        c.state._vetoForceFired = true;
        c.sendWorkflowAction('veto_force_advance', {}).finally(function () {
          setTimeout(function () { c.state._vetoForceFired = false; c.state._vetoForceAt = 0; }, 5000);
        });
      }
    }
  });
})();
