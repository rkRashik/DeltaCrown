/**
 * phase-live.js — Live Match phase module  v20260405b
 */
(function () {
  'use strict';
  if (!window.MatchRoom) return;

  function credentialRow(c, label, value) {
    return '<div class="room-credential"><dt>' + c.esc(label) + '</dt><dd>' +
      c.esc(value || 'Pending') + '</dd></div>';
  }

  window.MatchRoom.registerPhase('live', {
    label: function () { return 'Live Match'; },
    narrative: function () { return 'Match is live. Finish gameplay, then move to result declaration.'; },

    render: function (c) {
      var lobby = c.asObject(c.state.room.lobby);
      var creds = c.asObject(c.asObject(c.state.room.workflow).credentials);
      var side = c.mySide();
      var isParticipant = side === 1 || side === 2;
      var busy = c.bool(c.state.requestBusy, false);

      var schema = c.credentialSchema().filter(function (field) {
        return String(c.asObject(field).key || '') !== 'notes';
      });

      var rows = schema.map(function (field) {
        var row = c.asObject(field);
        var key = String(row.key || '').trim();
        if (!key) return '';
        var label = String(row.label || c.credentialLabelForKey(key) || key);
        var value = String(lobby[key] || creds[key] || '');
        return credentialRow(c, label, value);
      }).filter(Boolean).join('');
      // No number at all until the host enters the in-game room number.
      var hasRoom = String(lobby.lobby_code || creds.lobby_code || '').trim() !== '';
      if (!hasRoom) rows = '<p class="room-credential-wait">Waiting for the host to share the room number.</p>';

      var proceed = '';
      if (isParticipant) {
        var disabled = busy || c.waitingLocked();
        proceed = '<footer class="room-result-action">' +
          '<div><h4>Finished playing?</h4><p>Return here to report the final score.</p></div>' +
          '<button type="button" data-action="proceed-to-results" class="room-primary-action"' +
          (disabled ? ' disabled' : '') + '>' +
          (busy ? 'Please wait…' : 'Report score') + '</button></footer>';
      }

      return '<section class="room-stage room-live-access" aria-labelledby="room-access-heading">' +
        '<header><h3 id="room-access-heading">Game lobby</h3><p>Use these details in game.</p></header>' +
        (hasRoom ? '<dl class="room-credentials">' + rows + '</dl>' : rows) +
        proceed + '</section>';
    },

    onAction: async function (action, _trigger, c) {
      if (action === 'proceed-to-results') {
        await c.sendWorkflowAction('start_results', {});
        return true;
      }
      return false;
    }
  });
})();
