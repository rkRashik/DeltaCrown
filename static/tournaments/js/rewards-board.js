(function () {
  'use strict';

  var requests = new Map();
  var number = new Intl.NumberFormat('en', { maximumFractionDigits: 2 });
  function escape(value) {
    var entities = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (char) {
      return entities[char];
    });
  }

  function amountMarkup(fiat, coins, currency, coinLabel) {
    var cash = Number(fiat) > 0
      ? '<span class="ol-rewards-cash">' + number.format(fiat) + ' <small>' + escape(currency) + '</small></span>' : '';
    var credit = Number(coins) > 0
      ? '<span class="ol-rewards-coins">' + number.format(coins) + ' <small aria-hidden="true">Coins</small><span class="ol-rewards-sr"> ' + escape(coinLabel) + '</span></span>'  : '';
    return cash || credit ? '<div class="ol-rewards-amounts">' + cash + credit + '</div>' : '';
  }

  function poolMarkup(data, coinLabel, art) {
    var cash = Number(data.fiat_pool) > 0
      ? '<div class="ol-pool-cash"><dt>Cash · ' + escape(data.currency) + '</dt><dd>' + number.format(data.fiat_pool) + '</dd></div>' : '';
    var coins = Number(data.coin_pool) > 0
      ? '<div class="ol-pool-coins"><dt>' + escape(coinLabel) + '</dt><dd>' + number.format(data.coin_pool) + '</dd></div>' : '';
    var hasPool = cash || coins;
    var title = hasPool ? 'Placement prize pool' : data.special_awards.length ? 'Tournament rewards' : 'No prizes listed';
    var message = data.placements_published ? 'Final results published' :
      data.result_status.completed ? 'Final results pending' : 'Prizes listed before results';
    return '<header class="ol-rewards-summary' + (hasPool ? ' ol-rewards-with-pool' : '') + '"><div>' +
      '<h2 tabindex="-1">' + title + '</h2>' +
      (hasPool ? '<dl>' + cash + coins + '</dl><p>' + message + '</p>' : '<p>' + message + '</p>') +
      '</div>' + (hasPool ? '<img src="' + escape(art) + '" alt="" decoding="async">' : '') + '</header>';
  }

  function placementsMarkup(data, coinLabel) {
    var tiers = (data.configured_placements || data.placements)
      .filter(function (tier) { return Number(tier.fiat) > 0 || Number(tier.coins) > 0; })
      .sort(function (a, b) { return a.rank - b.rank; });
    if (!tiers.length) {
      return data.fiat_pool || data.coin_pool
        ? '<section class="ol-rewards-section"><h2>Placements</h2><p>Individual placement amounts haven’t been listed.</p></section>'
        : '';
    }

    function tierMarkup(tier) {
      var rank = Number(tier.rank);
      var defaults = { 1: 'Champion', 2: 'Runner-up', 3: 'Third place' };
      var placement = defaults[rank] || tier.rank_label;
      var title = tier.title && tier.title !== tier.rank_label ? tier.title : placement;
      var winner = data.placements_published && !tier.placement_unresolved && tier.winner && tier.winner.name;
      var result = winner || (data.placements_published && tier.placement_unresolved ? tier.block_reason : '');
      return '<li class="ol-rewards-placement" data-rank="' + rank + '">' +
        '<span class="ol-rewards-rank" aria-hidden="true">' + String(rank).padStart(2, '0') + '</span>' +
        '<div><h3><span class="ol-rewards-sr">' + escape(tier.rank_label) + ' </span>' + escape(title) + '</h3>' +
        (result ? '<p>' + escape(result) + '</p>' : '') + '</div>' +
        amountMarkup(tier.fiat, tier.coins, data.currency, coinLabel) + '</li>';
    }

    return '<section class="ol-rewards-section"><h2>Placements</h2><ol role="list" class="ol-rewards-podium">' +
      tiers.map(tierMarkup).join('') + '</ol></section>';
  }

  function extraRewardText(award, currency) {
    var text = (award.reward_text || '').trim();
    var numeric = text.toLowerCase().replace(/[\s,]/g, '');
    var amount = '(\\d+(?:\\.\\d+)?)';
    var credit = numeric.match(new RegExp('^' + amount + '(?:dc|deltacoins?|coins?|ownlobbycoins?)$'));
    var cash = numeric.match(new RegExp('^(?:(bdt|৳|usd|\\$)' + amount + '|' + amount + '(bdt|usd))$'));
    if (credit && Number(credit[1]) === Number(award.coins)) return '';
    if (cash) {
      var code = ({ '৳': 'bdt', '$': 'usd' })[cash[1]] || cash[1] || cash[4];
      if (code === String(currency).toLowerCase() && Number(cash[2] || cash[3]) === Number(award.fiat)) return '';
    }
    return text.replace(/\b(\d[\d,.]*)\s*(?:DC|DeltaCoins?)\b/gi, '$1 OwnLobby Coins');
  }

  function awardsMarkup(data, coinLabel, marks) {
    if (!data.special_awards.length) return '';
    var awards = data.special_awards.map(function (award) {
      var note = extraRewardText(award, data.currency);
      var recipient = data.placements_published && !award.awaiting_recipient && award.recipient_name;
      var name = String(award.title).toLowerCase();
      var mark = /boot|scorer/.test(name) ? 'boot' : /goal/.test(name) ? 'goal' : 'medal';
      return '<li class="ol-rewards-award" data-mark="' + mark + '"><svg viewBox="0 0 48 48" aria-hidden="true">' +
        '<use href="' + escape(marks) + '#' + mark + '"></use></svg><div><h3>' + escape(award.title) + '</h3>' +
        (award.description ? '<p>' + escape(award.description) + '</p>' : '') +
        (recipient ? '<p>Awarded to ' + escape(recipient) + '</p>' : '') + '</div><div>' +
        amountMarkup(award.fiat, award.coins, data.currency, coinLabel) +
        (note ? '<p>' + escape(note) + '</p>' : '') + '</div></li>';
    });
    return '<section class="ol-rewards-section ol-rewards-awards"><h2>Special awards</h2>' +
      '<ul role="list">' + awards.join('') + '</ul></section>';
  }

  function viewerMarkup(data, coinLabel) {
    if (!data.viewer) return '';
    var result = data.placements_published ? data.your_result : null;
    var prizes = data.your_prizes || [];
    var certificate = data.certificate && data.certificate.download_url;
    var lock = data.claim_actions_locked && data.claim_lock_reason;
    var rows = prizes.map(function (prize) {
      var placement = prize.placement_display || 'Prize';
      var canClaim = prize.claimable && !data.claim_actions_locked;
      var status = canClaim ? 'Ready to claim' : (prize.payout && prize.payout.label);
      return '<li class="ol-rewards-row"><div><h3>' + escape(placement) + '</h3>' +
        (status ? '<p>' + escape(status) + '</p>' : '') + '</div>' +
        (canClaim ? '<button type="button" class="ol-rewards-button" data-rewards-claim="' + escape(prize.id) +
          '" data-amount="' + escape(number.format(prize.amount)) + '" data-placement="' + escape(placement) +
          '" aria-label="Claim prize for ' + escape(placement) + '">Claim prize</button>' : '') + '</li>';
    });
    var resultMarkup = result
      ? '<p>Final placement <strong>' + escape(result.rank_label) + '</strong></p>' +
        (result.prize && (result.prize.fiat || result.prize.coins)
          ? '<p>Configured for this placement</p>' + amountMarkup(result.prize.fiat, result.prize.coins, data.currency, coinLabel) : '')
      : '';
    return '<section class="ol-rewards-section"><h2>Your rewards</h2>' + resultMarkup +
      (rows.length ? '<ul role="list">' + rows.join('') + '</ul>'
        : '<p>' + (data.placements_published ? 'No prize claims are recorded for your entry.'
          : 'Your earned prizes will appear here when they become available.') + '</p>') +
      (lock ? '<p class="ol-rewards-note">' + escape(lock) + '</p>' : '') +
      (certificate ? '<div class="ol-rewards-actions"><a class="ol-rewards-button" href="' +
        escape(certificate) + '">Download certificate</a></div>' : '') + '</section>';
  }

  function getRewards(url) {
    if (!requests.has(url)) {
      var request = fetch(url, { credentials: 'same-origin', headers: { Accept: 'application/json' } })
        .then(function (response) {
          if (!response.ok) throw new Error('Rewards request failed');
          return response.json();
        }).then(function (data) {
          if (!Array.isArray(data.placements) || !Array.isArray(data.special_awards) || !data.result_status) {
            throw new Error('Invalid rewards response');
          }
          return data;
        }).catch(function (error) {
          if (requests.get(url) === request) requests.delete(url);
          throw error;
        });
      requests.set(url, request);
    }
    return requests.get(url);
  }

  function setup(root, observer) {
    var url = root.dataset.rewardsUrl;
    var loading = root.querySelector('[data-rewards-loading]');
    var error = root.querySelector('[data-rewards-error]');
    var content = root.querySelector('[data-rewards-content]');
    var coinLabel = root.dataset.coinsLabel || 'OwnLobby Coins';
    var pending = false;

    function load(options) {
      if (pending) return;
      var retry = options && options.retry;
      var refresh = options && options.refresh;
      pending = true;
      if (refresh) requests.delete(url);
      loading.hidden = false;
      error.hidden = true;
      root.setAttribute('aria-busy', 'true');
      getRewards(url).then(function (data) {
        content.innerHTML = poolMarkup(data, coinLabel, root.dataset.cupArt) + placementsMarkup(data, coinLabel) +
          awardsMarkup(data, coinLabel, root.dataset.awardMarks) + (root.hasAttribute('data-rewards-viewer') ? viewerMarkup(data, coinLabel) : '');
        if (retry || refresh) content.querySelector('h2').focus({ preventScroll: true });
      }).catch(function () {
        if (refresh) content.textContent = '';
        error.hidden = false;
        if (retry || refresh) error.querySelector('button').focus();
      }).then(function () {
        pending = false;
        loading.hidden = true;
        root.removeAttribute('aria-busy');
      });
    }

    root.addEventListener('click', function (event) {
      if (event.target.closest('[data-rewards-retry]')) load({ retry: true });
      var claim = event.target.closest('[data-rewards-claim]');
      if (claim && window.HubEngine) {
        window.HubEngine.openPrizeModal(claim.dataset.rewardsClaim, claim.dataset.amount, claim.dataset.placement);
      }
    });
    if (root.hasAttribute('data-rewards-viewer')) {
      document.addEventListener('hub:prize-claim-updated', function () {
        requests.delete(url);
        if (content.hasChildNodes()) load({ refresh: true });
      });
    }
    if (observer) observer.observe(root);
    else load();
    return load;
  }

  var boards = new Map();
  var observer = 'IntersectionObserver' in window ? new IntersectionObserver(function (entries) {
    entries.forEach(function (entry) {
      var target = entry.target;
      if (entry.isIntersecting) {
        observer.unobserve(target);
        boards.get(target)();
      }
    });
  }, { rootMargin: '200px' }) : null;
  Array.prototype.forEach.call(document.querySelectorAll('[data-rewards-url]'), function (root) {
    boards.set(root, setup(root, observer));
  });
})();
