/**
 * phase-coin-toss.js — the winner starts the map veto. Side 1 or staff flips; the server draws the winner.
 */
(function () {
  'use strict';
  if (!window.MatchRoom) return;

  function name(c, side) { return String(c.participantForSide(side).name || 'Side ' + side); }

  window.MatchRoom.registerPhase('coin_toss', {
    label: function () { return 'Coin toss'; },
    narrative: function () { return 'The winner starts the map veto.'; },

    render: function (c) {
      var canFlip = (c.mySide() === 1 || c.bool(c.asObject(c.state.room.me).is_staff, false)) && !c.waitingLocked() && !c.state.requestBusy;
      return '<section class="room-stage room-toss" aria-labelledby="room-toss-heading">' +
        '<header><h3 id="room-toss-heading">Coin toss</h3><p>The winner bans the first map.</p></header>' +
        '<div class="room-toss__sides"><strong>' + c.esc(name(c, 1)) + '</strong>' +
        '<span class="room-coin" id="toss-coin" aria-hidden="true"><i data-lucide="crown"></i></span>' +
        '<strong>' + c.esc(name(c, 2)) + '</strong></div>' +
        (canFlip ? '<button type="button" data-action="coin-toss" class="room-primary-action">Flip the coin</button>'
          : '<p class="room-wait">' + (c.mySide() === 2 ? c.esc(name(c, 1)) + ' flips the coin.' : 'Waiting for the coin toss.') + '</p>') +
        '</section>';
    },

    onAction: async function (action, trigger, c) {
      if (action !== 'coin-toss') return false;
      trigger.disabled = true;
      var coin = document.getElementById('toss-coin');
      if (coin) coin.classList.add('is-flipping');
      await c.sendWorkflowAction('coin_toss', {});
      return true;
    }
  });
})();
