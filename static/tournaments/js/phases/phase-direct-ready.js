/**
 * phase-direct-ready.js — Direct Ready Check phase module
 */
(function () {
  'use strict';
  if (!window.MatchRoom) return;

  function renderReadyChip(c, side, isReady) {
    var participant = c.participantForSide(side);
    var name = String(participant.name || 'Side ' + side);
    var cls = isReady
      ? 'bg-green-500/15 border border-green-400/30 text-green-300'
      : 'bg-amber-500/15 border border-amber-400/30 text-amber-200';
    return '<div class="p-3 rounded-xl border border-white/10 bg-black/40">' +
      '<p class="text-xs text-white font-semibold truncate">' + c.esc(name) + '</p>' +
      '<p class="mt-2 inline-flex px-2 py-1 rounded-full text-[10px] font-bold uppercase tracking-wider ' + cls + '">' +
      (isReady ? 'Ready' : 'Not yet') + '</p></div>';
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
        ? '<button type="button" data-action="direct-ready" class="mt-5 w-full py-4 rounded-2xl bg-ac text-black text-sm font-bold active:scale-95 transition-transform">I\'m ready</button>'
        : (meReady ? '<p class="mt-5 w-full py-4 rounded-2xl text-center text-sm font-bold text-ac border border-ac-subtle">You\'re ready</p>' : '');

      return '<section class="glass-panel rounded-3xl p-5 md:p-7">' +
        '<h3 class="text-xl md:text-2xl font-bold text-white">Ready to play?</h3>' +
        '<p class="text-sm text-gray-400 mt-1">' + c.esc(statusText) + '</p>' +
        '<div class="mt-4 grid grid-cols-2 gap-3">' +
        renderReadyChip(c, 1, ready1) + renderReadyChip(c, 2, ready2) + '</div>' +
        button + '</section>';
    },

    onAction: async function (action, trigger, c) {
      if (action !== 'direct-ready') return false;
      await c.sendWorkflowAction('direct_ready', {});
      return true;
    }
  });
})();
