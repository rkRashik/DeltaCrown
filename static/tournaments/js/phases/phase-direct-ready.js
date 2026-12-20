/**
 * phase-direct-ready.js — Direct Ready Check phase module
 */
(function () {
  'use strict';
  if (!window.MatchRoom) return;

  function renderReadyChip(c, side, isReady) {
    var participant = c.participantForSide(side);
    var name = String(participant.name || 'Side ' + side);
    return '<li class="room-ready-side"' + (isReady ? ' data-checked="true"' : '') + '>' +
      '<span>' + c.esc(name) + '</span><strong>' + (isReady ? 'Ready' : 'Waiting') + '</strong></li>';
  }

  window.MatchRoom.registerPhase('direct_ready', {
    label: function () { return 'Ready'; },
    narrative: function () { return 'Both players confirm before the room details open.'; },

    render: function (c) {
      var workflow = c.asObject(c.state.room.workflow);
      var ready = c.asObject(workflow.direct_ready);
      var ready1 = c.bool(ready['1'], false);
      var ready2 = c.bool(ready['2'], false);
      var side = c.mySide();
      var meReady = side === 1 ? ready1 : (side === 2 ? ready2 : false);
      var canReady = (side === 1 || side === 2) && !meReady && !c.state.requestBusy && !c.waitingLocked();
      var statusText = ready1 && ready2
        ? 'Both ready. Opening the room details.'
        : (meReady ? 'Waiting for your opponent.' : 'The room details open when both players are ready.');
      var button = canReady
        ? '<button type="button" data-action="direct-ready" class="room-primary-action">I\'m ready</button>'
        : (meReady ? '<p class="room-ready-confirmed">You\'re ready</p>' : '');

      return '<section class="room-stage room-ready-access" aria-labelledby="room-ready-heading">' +
        '<header><h3 id="room-ready-heading">Confirm readiness</h3><p>' + c.esc(statusText) + '</p></header>' +
        '<ul class="room-ready-list" aria-label="Readiness by player">' +
        renderReadyChip(c, 1, ready1) + renderReadyChip(c, 2, ready2) + '</ul>' +
        button + '</section>';
    },

    onAction: async function (action, trigger, c) {
      if (action !== 'direct-ready') return false;
      await c.sendWorkflowAction('direct_ready', {});
      return true;
    }
  });
})();
