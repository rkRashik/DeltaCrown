/**
 * Results & Achievements renderer.
 * Shared visual surface for public, HUB, and TOC. Static/CSP-safe.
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
    if (window.TOC && typeof window.TOC.fetch === 'function') {
      return window.TOC.fetch(url, options);
    }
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
        var winner = unresolved && mode !== 'toc' ? '' : winnerLabel(tier);
        return [
          '<div class="relative rounded-2xl border p-5 text-center transition ' + toneForRank(rank) + (champion ? ' md:-translate-y-5 ' : '') + '">',
          '<div class="absolute right-4 top-3 font-display text-6xl font-semibold text-white/5">' + rank + '</div>',
          '<div class="relative mx-auto mb-4 h-16 w-16">',
          avatarHtml(winner || ordinal(rank), tier, 'h-16 w-16 rounded-2xl'),
          '<span class="absolute -right-2 -bottom-2 flex h-7 w-7 items-center justify-center rounded-xl border border-black/50 bg-black/80"><i data-lucide="' + (champion ? 'crown' : rank === 2 ? 'medal' : 'award') + '" class="h-4 w-4"></i></span>',
          '</div>',
          '<p class="text-xs font-semibold">' + ordinal(rank) + '</p>',
          winner ? '<h4 class="mt-2 truncate font-display text-lg font-semibold text-white">' + esc(winner) + '</h4>' : '',
          unresolved ? (mode === 'toc' ? '<p class="mt-2 text-xs font-bold text-[#FFB800]">Placement unresolved</p>' : '<h4 class="mt-2 font-display text-base font-semibold text-slate-200">Shared by the semi-finalists</h4><p class="mt-1 text-xs text-slate-400">No third-place match was played.</p>') : '',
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
    (data.derived_achievements || []).forEach(function (row) { rows.push({ row: row, awardIndex: null }); });
    (data.special_awards || []).forEach(function (row, idx) { rows.push({ row: row, awardIndex: idx }); });
    if (!rows.length) {
      (data.achievements || []).forEach(function (row) { rows.push({ row: row, awardIndex: null }); });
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
          mode === 'toc' && item.awardIndex !== null ? '<button data-ra-assign-award="' + item.awardIndex + '" class="rounded-lg border border-white/15 px-3 py-1.5 text-xs font-bold text-[color:var(--ol-saffron)]">Assign</button>' : '',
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

  function operationsHtml(data) {
    var ops = data.operations || {};
    var rows = ops.placements || [];
    if (!rows.length) return '';
    var resolution = (ops.status && ops.status.placement_resolution) || (data.result_status && data.result_status.placement_resolution) || {};
    function detailsHtml(claim) {
      if (!claim) return '';
      var details = claim.claim_details || {};
      var payoutInfo = details.payout || {};
      var courier = details.courier || {};
      var parts = [];
      if (claim.payout_method) parts.push(['Method', payoutInfo.method_label || claim.payout_method]);
      if (payoutInfo.payout_number || claim.payout_destination) parts.push(['Number / Account', payoutInfo.payout_number || claim.payout_destination]);
      if (payoutInfo.account_name) parts.push(['Account name', payoutInfo.account_name]);
      if (payoutInfo.note) parts.push(['Payout note', payoutInfo.note]);
      if (courier.full_name || courier.phone || courier.address || courier.district || courier.notes) {
        parts.push(['Courier', [courier.full_name, courier.phone, courier.district, courier.address, courier.notes].filter(Boolean).join(' / ')]);
      }
      if (!parts.length) return '';
      return '<div class="mt-3 grid grid-cols-1 md:grid-cols-2 gap-2">' + parts.map(function (part) {
        return '<div class="rounded-lg border border-white/10 bg-black/25 px-3 py-2"><p class="text-xs text-slate-500">' + esc(part[0]) + '</p><p class="mt-1 text-xs font-semibold text-slate-100 break-words">' + esc(part[1]) + '</p></div>';
      }).join('') + '</div>';
    }
    return [
      '<section class="' + PANEL + ' rounded-2xl p-6">',
      '<div class="mb-5 flex items-center justify-between gap-4">',
      '<h3 class="font-display text-lg font-semibold text-white">Reward Operations</h3>',
      ops.status && ops.status.message ? '<span class="text-xs text-slate-500">' + esc(ops.status.message) + '</span>' : '',
      '</div>',
      resolution.message ? '<div class="mb-4 rounded-xl border border-[#FFB800]/25 bg-[#FFB800]/10 px-4 py-3 text-xs text-[#FFB800]"><i data-lucide="triangle-alert" class="mr-1 inline h-4 w-4"></i>' + esc(resolution.message) + '</div>' : '',
      '<div class="space-y-3">',
      rows.map(function (row) {
        var claim = row.claim || null;
        var payout = row.payout || {};
        var claimId = claim && claim.id ? claim.id : '';
        var claimStatus = claim && claim.status ? String(claim.status) : '';
        var claimClosed = claimStatus === 'paid' || claimStatus === 'rejected';
        var rank = Number(row.rank || 0);
        var canAssignPlacement = rank === 3 || rank === 4 || !!row.placement_unresolved;
        var canCreateThirdPlace = !!(row.placement_unresolved && resolution.can_create_third_place_match);
        var thirdPlacePending = !!(row.placement_unresolved && resolution.third_place_match_exists && !resolution.third_place_match_completed);
        var canReview = !!(row.actions && row.actions.can_review_claim);
        var canMarkPaid = !!(row.actions && row.actions.can_mark_paid && !row.payout_blocked);
        var claimDisabledReason = claimId
          ? (claimClosed ? 'Claim is already ' + claimStatus + '.' : 'Prize claim permission is required.')
          : 'No prize claim has been submitted yet.';
        var paidDisabledReason = row.payout_blocked
          ? (row.block_reason || 'Payout is blocked for this placement.')
          : (claimClosed ? 'Claim is already ' + claimStatus + '.' : claimDisabledReason);
        return [
          '<article class="rounded-2xl border border-white/10 bg-black/30 p-4">',
          '<div class="flex flex-col lg:flex-row lg:items-start lg:justify-between gap-4">',
          '<div class="min-w-0 flex items-start gap-3">',
          avatarHtml(winnerLabel(row), row, 'h-11 w-11 rounded-xl shrink-0'),
          '<div class="min-w-0">',
          '<p class="text-xs text-[color:var(--ol-saffron)]">' + esc(row.rank_label || ordinal(row.rank)) + '</p>',
          '<h4 class="mt-1 truncate font-display text-base font-semibold text-white">' + esc(winnerLabel(row)) + '</h4>',
          row.block_reason ? '<p class="mt-1 text-xs text-[#FFB800]">' + esc(row.block_reason) + '</p>' : '',
          '<div class="mt-3 flex flex-wrap gap-2">',
          badge(claim ? 'Claim ' + claim.status : 'No claim', claim && claim.status === 'paid' ? 'green' : 'gray'),
          badge(payout.label || ('Payout ' + (payout.status || 'not_started')), payout.status === 'blocked' ? 'red' : 'cyan'),
          row.certificate ? badge('Certificate ' + row.certificate.status, 'green') : badge('Certificate pending', 'gray'),
          row.prize ? badge('Prize ' + prizeLabel(data, row.prize), 'gold') : '',
          '</div>',
          detailsHtml(claim),
          '</div>',
          '</div>',
          '<div class="flex flex-wrap gap-2 lg:justify-end">',
          '<button data-ra-contact data-ra-contact-rank="' + esc(row.rank) + '" data-recipient-name="' + esc(winnerLabel(row)) + '" data-rank-label="' + esc(row.rank_label || ordinal(row.rank)) + '" data-claim-status="' + esc(claim ? claim.status : 'No claim') + '" data-payout-status="' + esc(payout.label || payout.status || 'not_started') + '" class="' + BTN + '" title="Open recipient contact details."><i data-lucide="message-square" class="h-3 w-3"></i> Contact</button>',
          canCreateThirdPlace ? '<button data-ra-create-third-place class="' + BTN_WARN + '"><i data-lucide="medal" class="h-3 w-3"></i> Create Third Place Match</button>' : '',
          thirdPlacePending ? '<button class="' + BTN_WARN + ' opacity-60 cursor-not-allowed" disabled><i data-lucide="swords" class="h-3 w-3"></i> Play / Enter Result</button>' : '',
          canAssignPlacement ? '<button data-ra-assign-rank="' + row.rank + '" class="' + BTN + '"><i data-lucide="user-plus" class="h-3 w-3"></i> Manual Assign</button>' : '',
          '<button data-ra-claim="approve" data-claim-id="' + claimId + '" class="' + BTN + '" title="' + esc(canReview ? 'Approve claim for processing.' : claimDisabledReason) + '" ' + (canReview ? '' : 'disabled') + '>Approve</button>',
          '<button data-ra-claim="reject" data-claim-id="' + claimId + '" class="' + BTN_DANGER + '" title="' + esc(canReview ? 'Reject this claim.' : claimDisabledReason) + '" ' + (canReview ? '' : 'disabled') + '>Reject</button>',
          '<button data-ra-claim="mark_paid" data-claim-id="' + claimId + '" class="' + BTN_GOOD + '" title="' + esc(canMarkPaid ? 'Record manual payout as paid.' : paidDisabledReason) + '" ' + (canMarkPaid ? '' : 'disabled') + '>Mark Paid</button>',
          '</div>',
          '</div>',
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
      '<div class="flex flex-wrap gap-2">' + badge(phase.text, phase.tone) + (resolution.message && mode === 'toc' ? badge('Placement action needed', 'red') : '') + '</div>',
      '</header>',
      '<div class="grid grid-cols-1 gap-3 sm:grid-cols-3">',
      tile('Prize pool', pool ? esc(pool) : '<span class="text-slate-400">None published</span>', pool ? '' : 'The organizer has not announced a prize.'),
      tile('Rewarded places', tiers ? String(tiers) : '<span class="text-slate-400">&ndash;</span>', tiers ? 'Placements with a listed reward' : ''),
      tile('Awards', String(((data.special_awards || []).length + (data.derived_achievements || []).length) || 0), 'Special awards and achievements'),
      '</div>',
      mode === 'toc' ? '<div class="rounded-xl bg-white/[0.03] p-3 text-xs text-[#FFB800]">Payment and prize-send controls are visible in the organizer console only.</div>' : '',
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
      mode === 'toc' ? operationsHtml(data) : '',
      '</div>',
    ].join('');
    if (window.lucide && typeof window.lucide.createIcons === 'function') window.lucide.createIcons();
  }

  function recipientModal(root, mode, meta) {
    var modal = document.getElementById('ra-recipient-modal');
    if (!modal) {
      modal = document.createElement('div');
      modal.id = 'ra-recipient-modal';
      modal.className = 'hidden fixed inset-0 z-[400] flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm';
      modal.innerHTML = '<div class="w-full max-w-xl rounded-2xl border border-white/10 bg-[#12121A] p-5"><div class="flex items-center justify-between gap-3"><h3 class="font-display text-lg font-semibold text-white">Select Recipient</h3><button data-ra-close class="text-slate-400 hover:text-white"><i data-lucide="x" class="h-5 w-5"></i></button></div><input data-ra-search type="search" class="mt-4 w-full rounded-xl border border-white/10 bg-black/40 px-4 py-3 text-sm text-white outline-none" placeholder="Search participant or team"><div data-ra-results class="mt-4 max-h-80 overflow-y-auto space-y-2"></div></div>';
      document.body.appendChild(modal);
    }
    modal.__root = root;
    modal.__mode = mode;
    modal.__meta = meta || {};
    modal.classList.remove('hidden');
    var search = modal.querySelector('[data-ra-search]');
    search.value = '';
    search.focus();
    searchRecipients(modal, '');
    modal.onclick = function (event) {
      if (event.target === modal || event.target.closest('[data-ra-close]')) modal.classList.add('hidden');
      var pick = event.target.closest('[data-ra-pick]');
      if (!pick) return;
      chooseRecipient(modal, Number(pick.getAttribute('data-id')), pick.getAttribute('data-name') || '');
    };
    search.oninput = debounce(function () { searchRecipients(modal, search.value); }, 180);
    if (window.lucide) window.lucide.createIcons();
  }

  function debounce(fn, delay) {
    var timer = null;
    return function () {
      var args = arguments;
      clearTimeout(timer);
      timer = setTimeout(function () { fn.apply(null, args); }, delay);
    };
  }

  function searchRecipients(modal, query) {
    var root = modal.__root;
    var base = root.getAttribute('data-api-base') || '';
    var results = modal.querySelector('[data-ra-results]');
    results.innerHTML = '<p class="text-xs text-slate-500">Searching...</p>';
    apiFetch(base + '/prizes/recipients/?q=' + encodeURIComponent(query || '')).then(function (data) {
      var rows = data.results || [];
      results.innerHTML = rows.length ? rows.map(function (row) {
        return '<button data-ra-pick data-id="' + row.registration_id + '" data-name="' + esc(row.name || '') + '" class="w-full rounded-xl border border-white/10 bg-black/30 px-4 py-3 text-left hover:border-white/15 flex items-center gap-3">' + avatarHtml(row.name || '', row, 'h-10 w-10 rounded-xl shrink-0') + '<span class="min-w-0"><span class="block truncate text-sm font-bold text-white">' + esc(row.name || '') + '</span><span class="block truncate text-xs text-slate-500">' + esc(row.subtitle || '') + '</span></span></button>';
      }).join('') : '<p class="text-xs text-slate-500">No matching recipients.</p>';
    }).catch(function () {
      results.innerHTML = '<p class="text-xs text-rose-300">Recipient search failed.</p>';
    });
  }

  function chooseRecipient(modal, id, name) {
    var root = modal.__root;
    var base = root.getAttribute('data-api-base') || '';
    var meta = modal.__meta || {};
    var data = root.__raData || {};
    if (modal.__mode === 'rank') {
      apiFetch(base + '/prizes/placements/assign/', { method: 'POST', body: { rank: meta.rank, recipient_id: id } })
        .then(function (payload) { render(root, normalizePayload(payload)); modal.classList.add('hidden'); });
      return;
    }
    if (modal.__mode === 'award') {
      var cfg = data.config || {};
      var awards = cfg.special_awards || [];
      if (awards[meta.index]) {
        awards[meta.index].recipient_id = id;
        awards[meta.index].recipient_name = name;
      }
      apiFetch(base + '/prizes/save/', { method: 'POST', body: cfg })
        .then(function (payload) { render(root, normalizePayload(payload)); modal.classList.add('hidden'); });
    }
  }

  function contactModal(button, root) {
    var rank = Number(button.getAttribute('data-ra-contact-rank') || 0);
    var rows = (((root || {}).__raData || {}).operations || {}).placements || [];
    var row = rows.find(function (item) { return Number(item.rank || 0) === rank; }) || {};
    var claim = row.claim || {};
    var details = claim.claim_details || {};
    var payoutInfo = details.payout || {};
    var courier = details.courier || {};
    var modal = document.getElementById('ra-contact-modal');
    if (!modal) {
      modal = document.createElement('div');
      modal.id = 'ra-contact-modal';
      modal.className = 'hidden fixed inset-0 z-[420] flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm';
      modal.innerHTML = [
        '<div class="w-full max-w-md rounded-2xl border border-white/10 bg-[#12121A] p-5 shadow-2xl">',
        '<div class="flex items-start justify-between gap-3">',
        '<div><p class="text-xs font-semibold text-[color:var(--ol-saffron)]">Recipient Contact</p><h3 data-ra-contact-title class="mt-1 font-display text-lg font-semibold text-white">Contact Recipient</h3></div>',
        '<button data-ra-contact-close class="rounded-lg p-2 text-slate-400 hover:bg-white/10 hover:text-white" aria-label="Close"><i data-lucide="x" class="h-5 w-5"></i></button>',
        '</div>',
        '<div class="mt-4 rounded-xl border border-white/10 bg-black/35 p-4 space-y-2 text-sm">',
        '<p class="text-slate-400">Messaging integration pending. Recipient details are shown for manual organizer follow-up.</p>',
        '<dl class="grid grid-cols-1 gap-2 text-xs">',
        '<div><dt class="text-slate-500">Recipient</dt><dd data-ra-contact-name class="mt-1 font-bold text-white"></dd></div>',
        '<div><dt class="text-slate-500">Reward Row</dt><dd data-ra-contact-rank class="mt-1 font-bold text-white"></dd></div>',
        '<div><dt class="text-slate-500">Claim</dt><dd data-ra-contact-claim class="mt-1 font-bold text-white"></dd></div>',
        '<div><dt class="text-slate-500">Payout</dt><dd data-ra-contact-payout class="mt-1 font-bold text-white"></dd></div>',
        '</dl>',
        '<div data-ra-contact-details class="mt-4 grid grid-cols-1 gap-2"></div>',
        '</div>',
        '<p class="mt-4 text-xs text-slate-500">Use the participant profile/contact details outside this panel until messaging integration is enabled.</p>',
        '<button data-ra-contact-close class="mt-5 w-full rounded-xl border border-white/10 bg-white/5 px-4 py-3 text-xs font-semibold text-slate-200 hover:bg-white/10">Close</button>',
        '</div>',
      ].join('');
      document.body.appendChild(modal);
      modal.addEventListener('click', function (event) {
        if (event.target === modal || event.target.closest('[data-ra-contact-close]')) {
          modal.classList.add('hidden');
        }
      });
    }
    modal.querySelector('[data-ra-contact-title]').textContent = 'Contact ' + (button.getAttribute('data-recipient-name') || 'Recipient');
    modal.querySelector('[data-ra-contact-name]').textContent = button.getAttribute('data-recipient-name') || 'Unassigned';
    modal.querySelector('[data-ra-contact-rank]').textContent = button.getAttribute('data-rank-label') || '-';
    modal.querySelector('[data-ra-contact-claim]').textContent = button.getAttribute('data-claim-status') || 'No claim';
    modal.querySelector('[data-ra-contact-payout]').textContent = button.getAttribute('data-payout-status') || 'Manual payout required';
    var extra = [];
    if (payoutInfo.method_label || claim.payout_method) extra.push(['Method', payoutInfo.method_label || claim.payout_method]);
    if (payoutInfo.payout_number || claim.payout_destination) extra.push(['Number / Account', payoutInfo.payout_number || claim.payout_destination]);
    if (payoutInfo.account_name) extra.push(['Account name', payoutInfo.account_name]);
    if (payoutInfo.note) extra.push(['Payout note', payoutInfo.note]);
    if (courier.full_name || courier.phone || courier.address || courier.district || courier.notes) {
      extra.push(['Courier', [courier.full_name, courier.phone, courier.district, courier.address, courier.notes].filter(Boolean).join(' / ')]);
    }
    var detailsNode = modal.querySelector('[data-ra-contact-details]');
    if (detailsNode) {
      detailsNode.innerHTML = extra.length ? extra.map(function (item) {
        return '<div class="rounded-lg border border-white/10 bg-black/30 px-3 py-2"><p class="text-xs text-slate-500">' + esc(item[0]) + '</p><p class="mt-1 text-xs font-semibold text-white break-words">' + esc(item[1]) + '</p></div>';
      }).join('') : '<p class="text-xs text-slate-500">No submitted payment details yet.</p>';
    }
    modal.classList.remove('hidden');
    if (window.lucide) window.lucide.createIcons();
  }

  function notify(message, type) {
    if (window.TOC && typeof window.TOC.toast === 'function') {
      window.TOC.toast(message, type || 'info');
      return;
    }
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
      var base = root.getAttribute('data-api-base') || '';
      if (event.target.closest('[data-ra-create-third-place]')) {
        apiFetch(base + '/prizes/bronze/create/', { method: 'POST' })
          .then(function (payload) { render(root, normalizePayload(payload)); })
          .catch(function (error) { notify(error.message || 'Third Place Match creation failed.', 'error'); });
        return;
      }
      var contact = event.target.closest('[data-ra-contact]');
      if (contact) {
        event.preventDefault();
        contactModal(contact, root);
        return;
      }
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
      var assign = event.target.closest('[data-ra-assign-rank]');
      if (assign) {
        recipientModal(root, 'rank', { rank: Number(assign.getAttribute('data-ra-assign-rank') || 0) });
        return;
      }
      var award = event.target.closest('[data-ra-assign-award]');
      if (award) {
        recipientModal(root, 'award', { index: Number(award.getAttribute('data-ra-assign-award') || 0) });
        return;
      }
      var claim = event.target.closest('[data-ra-claim]');
      if (claim && !claim.disabled) {
        var action = claim.getAttribute('data-ra-claim');
        var notes = '';
        var paymentReference = '';
        var paymentNote = '';
        if (action === 'mark_paid') {
          if (!window.confirm('Record this claim as manually paid? This does not trigger an automated payout.')) return;
          paymentReference = window.prompt('Payment transaction reference (optional):', '') || '';
          paymentNote = window.prompt('Payment note (optional):', '') || '';
          notes = 'Manual payout marked paid from Results & Achievements.';
          if (paymentReference) notes += ' Ref: ' + paymentReference;
          if (paymentNote) notes += ' Note: ' + paymentNote;
        } else if (action === 'reject') {
          notes = window.prompt('Optional rejection note:', '') || '';
        }
        apiFetch(base + '/prizes/claims/' + claim.getAttribute('data-claim-id') + '/action/', {
          method: 'POST',
          body: {
            action: action,
            notes: notes,
            payment_reference: paymentReference,
            payment_note: paymentNote,
          },
        }).then(function (payload) {
          render(root, normalizePayload(payload));
          notify(action === 'mark_paid' ? 'Manual payout marked paid.' : (action === 'approve' ? 'Claim approved.' : 'Claim rejected.'), 'success');
        }).catch(function (error) {
          notify(error.message || 'Claim action failed.', 'error');
        });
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
      if (root.__raReady || root.closest('[data-tab-content].hidden-view, .hub-tab-content:not(.active)')) return;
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
  document.addEventListener('toc:tab-changed', function (event) {
    if (event.detail && event.detail.tab === 'results-achievements') init();
  });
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
