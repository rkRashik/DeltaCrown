/**
 * Results & Achievements renderer.
 * The player hub's results page. The organizer's version is toc/js/toc-results.js. Static/CSP-safe.
 */
(function () {
  'use strict';

  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function fmt(value) {
    return (Number(value) || 0).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  }

  function ordinal(n) {
    n = Number(n) || 0;
    var v = n % 100;
    if (v >= 11 && v <= 13) return n + 'th';
    return n + ({ 1: 'st', 2: 'nd', 3: 'rd' }[n % 10] || 'th');
  }

  function money(data, amount) {
    amount = Number(amount) || 0;
    return amount ? (data.currency || 'BDT') + ' ' + fmt(amount) : '\u2013';
  }

  function winnerLabel(row) {
    if (row && row.winner && row.winner.team_name) return row.winner.team_name;
    if (row && row.team_name) return row.team_name;
    if (row && row.result_label) return row.result_label;
    return ''; // No winner published yet — show nothing
  }

  function prizeLabel(data, prize) {
    prize = prize || {};
    var parts = [];
    if (Number(prize.fiat || 0)) parts.push(money(data, prize.fiat));
    if (Number(prize.coins || 0)) parts.push(fmt(prize.coins) + ' OwnLobby Coins');
    return parts.length ? parts.join(' + ') : '\u2013';
  }

  function imageFor(row) {
    row = row || {};
    var winner = row.winner || {};
    return row.image_url || row.logo_url || row.avatar_url ||
      winner.image_url || winner.logo_url || winner.avatar_url || '';
  }

  function initials(name) {
    return String(name || '?').trim().split(/[\s_.\-]+/).filter(Boolean).slice(0, 2).map(function (part) {
      return part.slice(0, 1).toUpperCase();
    }).join('') || '?';
  }

  function avatarHtml(name, row, sizeClass) {
    var src = imageFor(row);
    var classes = sizeClass || 'h-10 w-10 rounded-xl';
    if (src) {
      return '<img src="' + esc(src) + '" alt="" class="' + classes + ' object-cover border border-white/10 bg-black/40">';
    }
    return '<div class="' + classes + ' border border-white/10 bg-white/5 flex items-center justify-center"><span class="text-xs font-semibold text-slate-200">' + esc(initials(name)) + '</span></div>';
  }

  function toneForRank(rank) {
    if (rank === 1) return 'border-white/15 bg-white/5 text-[color:var(--ol-saffron)]';
    if (rank === 2) return 'border-slate-300/25 bg-slate-300/10 text-slate-200';
    if (rank === 3) return 'border-[#CD7F32]/35 bg-[#CD7F32]/10 text-[#CD7F32]';
    return 'border-white/10 bg-white/[0.03] text-slate-300';
  }

  function badge(text, tone) {
    var map = {
      gold: 'border-white/15 bg-white/5 text-[color:var(--ol-saffron)]',
      cyan: 'border-white/15 bg-white/5 text-[color:var(--ol-saffron)]',
      green: 'border-emerald-400/35 bg-emerald-400/10 text-emerald-300',
      red: 'border-rose-400/35 bg-rose-400/10 text-rose-300',
      gray: 'border-white/10 bg-white/5 text-slate-300',
    };
    return '<span class="inline-flex items-center rounded-full border px-3 py-1 text-xs ' + (map[tone] || map.gray) + '">' + esc(text) + '</span>';
  }

  var PANEL = 'bg-white/[0.03]';
  var BTN = 'inline-flex items-center gap-1.5 rounded-lg border border-white/15 px-3 py-2 text-xs font-semibold text-[color:var(--ol-saffron)] disabled:opacity-40 disabled:cursor-not-allowed';
  var BTN_WARN = 'inline-flex items-center gap-1.5 rounded-lg border border-[#FFB800]/35 px-3 py-2 text-xs font-semibold text-[#FFB800] disabled:opacity-40 disabled:cursor-not-allowed';
  var BTN_DANGER = 'inline-flex items-center gap-1.5 rounded-lg border border-rose-400/35 px-3 py-2 text-xs font-semibold text-rose-300 disabled:opacity-40 disabled:cursor-not-allowed';
  var BTN_GOOD = 'inline-flex items-center gap-1.5 rounded-lg border border-emerald-400/35 px-3 py-2 text-xs font-semibold text-emerald-300 disabled:opacity-40 disabled:cursor-not-allowed';

  function apiFetch(url, options) {
    options = options || {};
    var fetchOptions = {
      method: options.method || 'GET',
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    };
    if (options.body !== undefined) {
      fetchOptions.headers['Content-Type'] = 'application/json';
      fetchOptions.body = JSON.stringify(options.body || {});
    }
    return fetch(url, fetchOptions).then(function (response) {
      return response.json().then(function (data) {
        if (!response.ok) throw new Error(data.error || 'Request failed.');
        return data;
      });
    });
  }

  function normalizePayload(data) {
    if (data && data.public_preview) {
      return Object.assign({}, data.public_preview, {
        operations: data.operations,
        config: data.config,
      });
    }
    return data || {};
  }

  function podiumHtml(data, mode) {
    // Only render podium when the tournament is completed and results are available.
    // Prevents showing empty "Pending" cards for in-progress tournaments.
    var completed = !!(data.result_status && data.result_status.completed);
    var podium = (data.placements || []).slice(0, 3);
    if (!completed || !podium.length) return '';
    var order = podium.length === 3 ? [1, 0, 2] : podium.map(function (_, i) { return i; });
    return [
      '<section class="' + PANEL + ' rounded-2xl p-6 lg:p-8">',
      '<div class="mb-8 flex items-center justify-between gap-4">',
      '<h3 class="font-display text-xl font-semibold text-white flex items-center gap-2"><i data-lucide="crown" class="h-5 w-5 text-[color:var(--ol-saffron)]"></i> Championship Podium</h3>',
      badge('Completed', 'green'),
      '</div>',
      '<div class="grid grid-cols-1 md:grid-cols-3 gap-4 md:gap-6 items-end">',
      order.map(function (idx) {
        var tier = podium[idx];
        if (!tier) return '';
        var rank = Number(tier.rank) || idx + 1;
        var champion = rank === 1;
        var unresolved = !!tier.placement_unresolved;
        var winner = unresolved ? '' : winnerLabel(tier);
        return [
          '<div class="relative rounded-2xl border p-5 text-center transition ' + toneForRank(rank) + (champion ? ' md:-translate-y-5 ' : '') + '">',
          '<div class="absolute right-4 top-3 font-display text-6xl font-semibold text-white/5">' + rank + '</div>',
          '<div class="relative mx-auto mb-4 h-16 w-16">',
          avatarHtml(winner || ordinal(rank), tier, 'h-16 w-16 rounded-2xl'),
          '<span class="absolute -right-2 -bottom-2 flex h-7 w-7 items-center justify-center rounded-xl border border-black/50 bg-black/80"><i data-lucide="' + (champion ? 'crown' : rank === 2 ? 'medal' : 'award') + '" class="h-4 w-4"></i></span>',
          '</div>',
          '<p class="text-xs font-semibold">' + ordinal(rank) + '</p>',
          winner ? '<h4 class="mt-2 truncate font-display text-lg font-semibold text-white">' + esc(winner) + '</h4>' : '',
          unresolved ? '<h4 class="mt-2 font-display text-base font-semibold text-slate-200">Shared by the semi-finalists</h4><p class="mt-1 text-xs text-slate-400">No third-place match was played.</p>' : '',
          '<p class="mt-5 font-display text-2xl font-semibold text-white">' + money(data, tier.fiat) + '</p>',
          tier.coins ? '<p class="mt-1 text-xs text-[color:var(--ol-saffron)]">' + fmt(tier.coins) + ' OwnLobby Coins</p>' : '',
          '</div>',
        ].join('');
      }).join(''),
      '</div>',
      '</section>',
    ].join('');
  }

  function standingsHtml(data) {
    // Only show standings when the tournament is completed.
    var completed = !!(data.result_status && data.result_status.completed);
    var rows = data.standings && data.standings.length ? data.standings : (data.placements || []);
    if (!completed || !rows.length) return '';
    return [
      '<section class="' + PANEL + ' rounded-2xl overflow-hidden">',
      '<div class="border-b border-white/5 px-6 py-5 flex items-center justify-between">',
      '<h3 class="font-display text-lg font-semibold text-white">Detailed Standings</h3>',
      '<span class="text-xs text-slate-500">' + rows.length + ' rows</span>',
      '</div>',
      '<div class="divide-y divide-white/5">',
      rows.map(function (row) {
        var prize = row.prize || row;
        var rank = Number(row.rank || row.placement) || 0;
        var name = winnerLabel(row);
        return [
          '<div class="grid grid-cols-12 gap-3 px-6 py-4 items-center">',
          '<div class="col-span-2 sm:col-span-1 text-xs text-[color:var(--ol-saffron)]">' + esc(row.rank_label || ordinal(rank)) + '</div>',
          '<div class="col-span-10 sm:col-span-5 min-w-0 flex items-center gap-3">',
          avatarHtml(name || ordinal(rank), row, 'h-10 w-10 rounded-xl shrink-0'),
          '<div class="min-w-0">',
          name ? '<p class="truncate text-sm font-bold text-white">' + esc(name) + '</p>' : '',
          '<p class="mt-0.5 text-xs text-slate-500">' + esc(row.title || row.source || '') + '</p>',
          row.block_reason ? '<p class="mt-1 text-xs text-[#FFB800]">' + esc(row.block_reason) + '</p>' : '',
          '</div>',
          '</div>',
          '<div class="col-span-6 sm:col-span-3 text-sm font-display font-semibold text-white">' + money(data, prize.fiat) + '</div>',
          '<div class="col-span-6 sm:col-span-3 text-right text-xs text-[color:var(--ol-saffron)]">' + fmt(prize.coins || 0) + ' OwnLobby Coins</div>',
          '</div>',
        ].join('');
      }).join(''),
      '</div>',
      '</section>',
    ].join('');
  }

  function achievementsHtml(data, mode) {
    var rows = [];
    (data.derived_achievements || []).forEach(function (row) { rows.push({ row: row }); });
    (data.special_awards || []).forEach(function (row) { rows.push({ row: row }); });
    if (!rows.length) {
      (data.achievements || []).forEach(function (row) { rows.push({ row: row }); });
    }
    if (!rows.length) return '';
    return [
      '<section class="' + PANEL + ' rounded-2xl p-6">',
      '<div class="mb-5 flex items-center justify-between gap-4">',
      '<h3 class="font-display text-lg font-semibold text-white">Achievements & Special Awards</h3>',
      '<span class="text-xs text-slate-500">' + rows.length + ' awards</span>',
      '</div>',
      '<div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">',
      rows.map(function (item) {
        var row = item.row || {};
        var reward = row.reward_text || (row.fiat ? money(data, row.fiat) : '') || (row.coins ? fmt(row.coins) + ' OwnLobby Coins' : 'Award');
        var recipient = row.recipient_name || (row.awaiting_recipient ? 'Awaiting assignment' : '');
        return [
          '<article class="rounded-2xl border border-white/10 bg-black/30 p-5">',
          '<div class="flex items-start justify-between gap-3">',
          '<div class="relative">',
          avatarHtml(recipient || row.title || 'Award', row, 'h-11 w-11 rounded-xl'),
          '<span class="absolute -right-2 -bottom-2 flex h-6 w-6 items-center justify-center rounded-lg border border-black/50 bg-black/80"><i data-lucide="' + esc(row.icon || 'award') + '" class="h-3.5 w-3.5 text-[color:var(--ol-saffron)]"></i></span>',
          '</div>',
          '</div>',
          '<h4 class="mt-4 font-display text-base font-semibold text-white">' + esc(row.title || 'Achievement') + '</h4>',
          '<p class="mt-1 min-h-[34px] text-xs leading-relaxed text-slate-400">' + esc(row.description || '') + '</p>',
          '<p class="mt-4 text-xs text-[color:var(--ol-saffron)]">' + esc(reward) + '</p>',
          recipient ? '<p class="mt-2 text-xs font-bold text-[color:var(--ol-saffron)]">' + esc(recipient) + '</p>' : '',
          '</article>',
        ].join('');
      }).join(''),
      '</div>',
      '</section>',
    ].join('');
  }

  function hubOwnResultHtml(data) {
    if (!data.your_result && !data.your_prizes) return '';
    var result = data.your_result || {};
    var prizes = data.your_prizes || [];
    var claimable = prizes.filter(function (p) {
      return !!p.claimable || (!p.claimed && (!p.status || p.status === 'pending'));
    });
    var submittedClaim = prizes.find(function (p) {
      return p.claim && p.claim.status && p.claim.status !== 'rejected';
    });
    return [
      '<section class="' + PANEL + ' rounded-2xl p-6 border-white/15">',
      '<div class="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">',
      '<div>',
      '<h3 class="font-display text-lg font-semibold text-white">Your Result</h3>',
      result.rank ? '<p class="mt-2 text-sm text-slate-300">' + esc(result.rank_label || ordinal(result.rank)) + (result.title && result.title !== (result.rank_label || ordinal(result.rank)) ? ' - ' + esc(result.title) : '') + '</p>' : '<p class="mt-2 text-sm text-slate-400">No prize placement recorded for your registration.</p>',
      '<div class="mt-4 flex flex-wrap gap-2">',
      result.claimable ? badge('Claim available', 'gold') : '',
      result.claim && result.claim.status ? badge('Claim ' + result.claim.status, 'gold') : '',
      result.payout && result.payout.status ? badge(result.payout.label || ('Payout ' + result.payout.status), 'cyan') : '',
      result.certificate ? badge('Certificate available', 'green') : '',
      prizes.length ? badge(prizes.length + ' prize item(s)', 'gold') : '',
      '</div>',
      '</div>',
      '<div class="flex flex-wrap gap-2 lg:justify-end">',
      claimable.length ? claimable.map(function (p) {
        return '<button data-ra-claim-prize data-tx-id="' + esc(p.id) + '" data-amount="' + esc(p.amount || '') + '" data-placement="' + esc(p.placement_display || p.placement || '') + '" class="' + BTN_GOOD + '"><i data-lucide="wallet" class="h-3 w-3"></i> Claim Prize</button>';
      }).join('') : (submittedClaim
        ? '<button class="' + BTN_GOOD + ' opacity-70 cursor-not-allowed" disabled title="Claim already submitted."><i data-lucide="check-circle" class="h-3 w-3"></i> Claim submitted / under review</button>'
        : '<button class="' + BTN + ' opacity-60 cursor-not-allowed" disabled title="No claimable prize is available for this registration."><i data-lucide="wallet" class="h-3 w-3"></i> Claim Status</button>'),
      '<button data-ra-contact-organizer class="' + BTN + '" title="Open organizer contact options."><i data-lucide="message-square" class="h-3 w-3"></i> Contact Organizer</button>',
      '</div>',
      '</div>',
      '</section>',
    ].join('');
  }

  function poolLabel(data) {
    var parts = [];
    if (Number(data.fiat_pool || 0)) parts.push((data.currency || 'BDT') + ' ' + fmt(data.fiat_pool));
    if (Number(data.coin_pool || 0)) parts.push(fmt(data.coin_pool) + ' OwnLobby Coins');
    return parts.join(' + ');
  }

  // One honest phase label from the server's persisted tournament status.
  function phaseOf(data) {
    var status = data.result_status || {};
    var key = String(status.tournament_status || '').toLowerCase();
    if (status.completed) return status.finalized ? { text: 'Results final', tone: 'green' } : { text: 'Awaiting final results', tone: 'gray' };
    if (key === 'cancelled') return { text: 'Cancelled', tone: 'red' };
    if (key === 'live') return { text: 'Competition in progress', tone: 'gray' };
    return { text: 'Competition not started', tone: 'gray' };
  }

  function summaryHtml(data, mode) {
    var status = data.result_status || {};
    var resolution = status.placement_resolution || {};
    var pool = poolLabel(data);
    var phase = phaseOf(data);
    var tiers = (data.placements || []).filter(function (t) { return Number(t.fiat || 0) || Number(t.coins || 0); }).length;
    var tile = function (label, value, note) {
      return '<div class="rounded-xl bg-white/[0.03] p-4"><p class="text-xs text-slate-500">' + label + '</p><p class="mt-1 text-xl font-semibold text-white">' + value + '</p>' + (note ? '<p class="mt-1 text-xs text-slate-500">' + note + '</p>' : '') + '</div>';
    };
    return [
      '<header class="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">',
      '<div><h2 class="font-display text-3xl font-semibold text-white">' + (status.completed ? 'Results &amp; rewards' : 'Prizes') + '</h2>',
      '<p class="mt-1 text-sm text-slate-400">' + (status.completed ? 'Final placements and the rewards that go with them.' : 'What is on offer, and how it is shared. Results appear here when the competition ends.') + '</p></div>',
      '<div class="flex flex-wrap gap-2">' + badge(phase.text, phase.tone) + '</div>',
      '</header>',
      '<div class="grid grid-cols-1 gap-3 sm:grid-cols-3">',
      tile('Prize pool', pool ? esc(pool) : '<span class="text-slate-400">None published</span>', pool ? '' : 'The organizer has not announced a prize.'),
      tile('Rewarded places', tiers ? String(tiers) : '<span class="text-slate-400">&ndash;</span>', tiers ? 'Placements with a listed reward' : ''),
      tile('Awards', String(((data.special_awards || []).length + (data.derived_achievements || []).length) || 0), 'Special awards and achievements'),
      '</div>',
    ].join('');
  }

  function distributionHtml(data) {
    var completed = !!(data.result_status && data.result_status.completed);
    var rows = (data.placements || []).filter(function (t) { return Number(t.fiat || 0) || Number(t.coins || 0); });
    if (completed || !rows.length) return '';
    return [
      '<section class="' + PANEL + ' rounded-2xl">',
      '<h3 class="px-6 pt-5 font-display text-lg font-semibold text-white">Prize distribution</h3>',
      '<div class="mt-3 divide-y divide-white/5 pb-2">',
      rows.map(function (tier) {
        var rank = Number(tier.rank) || 0;
        var parts = [];
        if (Number(tier.fiat || 0)) parts.push(money(data, tier.fiat));
        if (Number(tier.coins || 0)) parts.push(fmt(tier.coins) + ' OwnLobby Coins');
        return '<div class="flex items-center justify-between gap-4 px-6 py-3"><span class="flex items-center gap-3"><span class="flex h-8 w-8 items-center justify-center rounded-lg text-sm font-semibold ' + toneForRank(rank) + '">' + rank + '</span><span class="text-sm text-slate-200">' + ordinal(rank) + ' place</span></span><span class="text-sm font-semibold text-white">' + esc(parts.join(' + ')) + '</span></div>';
      }).join(''),
      '</div>',
      '</section>',
    ].join('');
  }

  function render(root, data) {
    var mode = root.getAttribute('data-results-mode') || 'public';
    root.__raData = data;
    root.innerHTML = [
      '<div class="w-full space-y-6">',
      summaryHtml(data, mode),
      mode === 'hub' ? hubOwnResultHtml(data) : '',
      podiumHtml(data, mode),
      distributionHtml(data),
      standingsHtml(data),
      achievementsHtml(data, mode),
      '</div>',
    ].join('');
    if (window.lucide && typeof window.lucide.createIcons === 'function') window.lucide.createIcons();
  }

  function notify(message, type) {
    if (type === 'error') console.error(message);
    else console.info(message);
  }

  function openHubPrizeClaim(button) {
    if (!button) return;
    if (window.HubEngine && typeof window.HubEngine.openPrizeModal === 'function') {
      window.HubEngine.openPrizeModal(
        button.getAttribute('data-tx-id') || '',
        button.getAttribute('data-amount') || '',
        button.getAttribute('data-placement') || ''
      );
      return;
    }
    notify('Prize claim panel is unavailable. Refresh and try again.', 'error');
  }

  function wire(root) {
    root.addEventListener('click', function (event) {
      if (event.target.closest('[data-ra-contact-organizer]')) {
        event.preventDefault();
        if (window.HubEngine && typeof window.HubEngine.showContactModal === 'function') {
          window.HubEngine.showContactModal();
        } else {
          notify('Organizer contact panel is unavailable. Use the tournament contact channels.', 'error');
        }
        return;
      }
      var hubClaim = event.target.closest('[data-ra-claim-prize]');
      if (hubClaim) {
        event.preventDefault();
        event.__raClaimHandled = true;
        openHubPrizeClaim(hubClaim);
        return;
      }
    });
  }

  function load(root) {
    var url = root.getAttribute('data-results-url');
    if (!url) return;
    root.innerHTML = '<div class="' + PANEL + ' rounded-2xl p-8 text-sm text-slate-400">Loading results...</div>';
    apiFetch(url).then(function (data) {
      render(root, normalizePayload(data));
    }).catch(function (error) {
      root.innerHTML = '<div class="' + PANEL + ' rounded-2xl p-8 text-sm text-rose-300">' + esc(error.message || 'Results unavailable.') + '</div>';
    });
  }

  function init() {
    document.querySelectorAll('[data-results-achievements-engine]').forEach(function (root) {
      if (root.__raReady || root.closest('.hub-tab-content:not(.active)')) return;
      root.__raReady = true;
      wire(root);
      load(root);
    });
  }

  function reloadAll() {
    document.querySelectorAll('[data-results-achievements-engine]').forEach(function (root) {
      if (root.__raReady) load(root);
    });
  }

  document.addEventListener('DOMContentLoaded', init);
  document.addEventListener('hub:tab-activated', function (event) {
    if (event.detail && event.detail.tab === 'results-achievements') init();
  });
  document.addEventListener('click', function (event) {
    var hubClaim = event.target.closest('[data-ra-claim-prize]');
    if (!hubClaim || event.__raClaimHandled) return;
    if (!hubClaim.closest('[data-results-achievements-engine]')) return;
    event.preventDefault();
    openHubPrizeClaim(hubClaim);
  });
  document.addEventListener('hub:prize-claim-updated', reloadAll);
  if (document.readyState !== 'loading') init();
})();
