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
    if (data.placements_published) {
      // After the event everyone finds their own place here, also without a prize.
      var listed = tiers.map(function (tier) { return Number(tier.rank); });
      tiers = tiers.concat((data.standings || []).filter(function (row) { return listed.indexOf(Number(row.rank)) < 0; }))
        .sort(function (a, b) { return a.rank - b.rank; });
    }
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
      var winner = data.placements_published && !tier.placement_unresolved && ((tier.winner && tier.winner.name) || tier.team_name);
      var result = winner ? title : (data.placements_published && tier.placement_unresolved ? tier.block_reason : '');
      return '<li class="ol-rewards-placement" data-rank="' + rank + '">' +
        '<span class="ol-rewards-rank" aria-hidden="true">' + String(rank) + '</span>' +
        '<div><h3><span class="ol-rewards-sr">' + escape(tier.rank_label) + ' </span>' + escape(winner || title) + '</h3>' +
        (result && !(winner && rank > 3 && title === tier.rank_label) ? '<p>' + escape(result) + '</p>' : '') + '</div>' +
        amountMarkup(tier.fiat, tier.coins, data.currency, coinLabel) + '</li>';
    }

    return '<section class="ol-rewards-section"><h2>' + (data.placements_published ? 'Final places' : 'Placements') + '</h2><ol role="list" class="ol-rewards-podium">' +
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

  var WHO = 'Your team’s owner, manager or captain arranges this.';
  function prizeText(prize) {
    var lines = [];
    if (prize.coins_state === 'sent') lines.push('The coins are in your wallet.');
    if (prize.coins_state === 'waiting') lines.push('The organizer sends the coins to your wallet. You don’t have to do anything.');
    if (prize.hand_state === 'waiting') lines.push(prize.can_fill_in ? 'Tell the organizer where to send ' + (Number(prize.fiat) > 0 ? 'the money.' : 'it.') : WHO);
    if (prize.hand_state === 'ready') lines.push('The organizer has your details' + (prize.send_to ? ' (' + prize.send_to + ')' : '') + ' and will send it.');
    if (prize.hand_state === 'asked_again') lines.push('The organizer needs new details: ' + prize.reason);
    if (prize.hand_state === 'sent') {
      lines.push((prize.received_at ? 'You confirmed that it arrived.' : 'The organizer sent it.') + (prize.reference ? ' Reference: ' + prize.reference : ''));
    }
    return lines.map(function (line) { return '<p>' + escape(line) + '</p>'; }).join('');
  }

  function viewerMarkup(data, coinLabel) {
    var prizes = data.your_prizes || [];
    var certificate = data.certificate && data.certificate.download_url;
    var place = data.placements_published && data.your_result;
    if (!data.viewer || !(prizes.length || certificate || place)) return '';
    var rows = prizes.map(function (prize) {
      var label = { waiting: 'Get my prize', ready: 'Change details', asked_again: 'Correct details' }[prize.hand_state];
      var button = prize.can_fill_in ? '<button type="button" class="ol-rewards-button' + (prize.hand_state === 'ready' ? ' is-quiet' : '') + '" data-prize-open="' + prize.id + '">' + label + '</button>'
        : prize.can_confirm ? '<button type="button" class="ol-rewards-button" data-prize-received="' + prize.id + '">I got it</button>' : '';
      return '<li class="ol-prize"><div class="ol-prize-what"><h3>' + escape(prize.title) + '</h3>' +
        amountMarkup(prize.fiat, prize.coins, prize.currency, coinLabel) + (prize.item ? '<strong>' + escape(prize.item) + '</strong>' : '') + '</div>' +
        '<div class="ol-prize-state">' + prizeText(prize) + button + '</div></li>';
    });
    return '<section class="ol-rewards-section"><h2 tabindex="-1">' + (prizes.length ? 'You won' : place ? 'You finished ' + escape(place.rank_label) : 'Your certificate') + '</h2>' +
      (rows.length ? '<ul role="list" class="ol-prizes">' + rows.join('') + '</ul>' : '') +
      (certificate ? '<div class="ol-rewards-actions"><a class="ol-rewards-button is-quiet" href="' + escape(certificate) + '">Download certificate</a></div>' : '') + '</section>';
  }

  var METHODS = [['bkash', 'bKash'], ['nagad', 'Nagad'], ['rocket', 'Rocket'], ['bank', 'Bank'], ['other', 'Something else']];
  function field(name, label, value, extra) {
    return '<label class="ol-prize-field"><span>' + label + '</span><input name="' + name + '" value="' + escape(value) + '" ' + (extra || '') + '></label>';
  }

  /** Only asks what this prize needs: an account for money, an address for an item. */
  function openPrizeForm(root, data, prize, send) {
    var saved = data.saved_numbers || {};
    var old = prize.details || {};
    var courier = old.courier || {};
    var method = old.method || ['bkash', 'nagad', 'rocket', 'bank'].filter(function (key) { return saved[key]; })[0] || 'bkash';
    var dialog = document.createElement('dialog');
    dialog.className = 'ol-prize-dialog';
    dialog.setAttribute('aria-labelledby', 'ol-prize-title');
    dialog.innerHTML = '<form><h2 id="ol-prize-title">Where should it go?</h2><p>' + escape(prize.title) + ': ' +
      escape([Number(prize.fiat) > 0 ? prize.currency + ' ' + number.format(prize.fiat) : '', prize.item].filter(Boolean).join(' and ')) + '. Only the organizer’s payment staff see this.</p>' +
      (Number(prize.fiat) > 0 ? '<fieldset><legend>Get the money with</legend><div class="ol-prize-methods">' + METHODS.map(function (item) {
        return '<label><input type="radio" name="method" value="' + item[0] + '"' + (item[0] === method ? ' checked' : '') + '><span>' + item[1] + '</span></label>';
      }).join('') + '</div></fieldset><div data-method-fields></div>' : '') +
      (prize.item ? '<fieldset><legend>Delivery</legend>' + field('full_name', 'Name', courier.full_name, 'autocomplete="name" maxlength="120"') +
        field('phone', 'Phone', courier.phone, 'type="tel" autocomplete="tel" maxlength="40"') +
        field('address', 'Address', courier.address, 'autocomplete="street-address" maxlength="500"') + field('district', 'District', courier.district, 'maxlength="120"') +
        '<p>For a code or a digital prize, leave the address empty and say below where to send it.</p></fieldset>' +
        (Number(prize.fiat) > 0 ? '' : field('note', 'Note for the organizer', old.note, 'maxlength="500"')) : '') +
      '<p class="ol-prize-error" role="alert"></p><div class="ol-prize-foot"><button type="button" class="ol-rewards-button is-quiet" data-cancel>Cancel</button><button class="ol-rewards-button">Send details</button></div></form>';
    root.appendChild(dialog);
    var form = dialog.querySelector('form');
    var fields = dialog.querySelector('[data-method-fields]');
    function drawMethod() {
      if (!fields) return;
      var key = form.elements.method.value;
      var same = key === old.method;
      var label = METHODS.filter(function (item) { return item[0] === key; })[0][1];
      fields.innerHTML = key === 'other' ? field('note', 'How can the organizer send you the money?', same ? old.note : '', 'maxlength="500" required')
        : field('number', key === 'bank' ? 'Account number' : label + ' number', same ? old.payout_number : saved[key], 'inputmode="numeric" autocomplete="off" maxlength="80" required') +
          (key === 'bank' ? field('name', 'Account name', same ? old.account_name : saved.bank_name, 'maxlength="120" required') + field('note', 'Bank and branch', same ? old.note : saved.bank_note, 'maxlength="500" required') : '');
    }
    drawMethod();
    form.addEventListener('change', function (event) { if (event.target.name === 'method') drawMethod(); });
    dialog.addEventListener('click', function (event) { if (event.target === dialog || event.target.closest('[data-cancel]')) dialog.close(); });
    dialog.addEventListener('close', function () { dialog.remove(); });
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      var values = Object.fromEntries(new FormData(form));
      var button = form.querySelector('.ol-prize-foot button:last-child');
      button.disabled = true;
      send({ prize_id: prize.id, method: values.method, number: values.number, name: values.name, note: values.note,
        courier: { full_name: values.full_name, phone: values.phone, address: values.address, district: values.district } })
        .then(function () { dialog.close(); }, function (error) {
          button.disabled = false;
          form.querySelector('.ol-prize-error').textContent = error.message;
        });
    });
    dialog.showModal();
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
    var current = null;

    function draw(data) {
      current = data;
      content.innerHTML = (root.hasAttribute('data-rewards-viewer') ? viewerMarkup(data, coinLabel) : '') + poolMarkup(data, coinLabel, root.dataset.cupArt) +
        placementsMarkup(data, coinLabel) + awardsMarkup(data, coinLabel, root.dataset.awardMarks);
    }

    function send(body) {
      var token = document.querySelector('meta[name="csrf-token"]');
      return fetch(url, { method: 'POST', credentials: 'same-origin', body: JSON.stringify(body),
        headers: { Accept: 'application/json', 'Content-Type': 'application/json', 'X-CSRFToken': token ? token.content : '' } })
        .catch(function () { throw new Error('No connection. Try again.'); })
        .then(function (response) {
          return response.json().catch(function () { return {}; }).then(function (data) {
            if (!response.ok) throw new Error(data.error || 'That did not work. Try again.');
            requests.set(url, Promise.resolve(data));
            draw(data);
            document.dispatchEvent(new CustomEvent('hub:prize-claim-updated'));
          });
        });
    }

    function load(options) {
      if (pending) return;
      var retry = options && options.retry;
      pending = true;
      loading.hidden = false;
      error.hidden = true;
      root.setAttribute('aria-busy', 'true');
      getRewards(url).then(function (data) {
        draw(data);
        if (retry) content.querySelector('h2').focus({ preventScroll: true });
      }).catch(function () {
        error.hidden = false;
        if (retry) error.querySelector('button').focus();
      }).then(function () {
        pending = false;
        loading.hidden = true;
        root.removeAttribute('aria-busy');
      });
    }

    root.addEventListener('click', function (event) {
      if (event.target.closest('[data-rewards-retry]')) load({ retry: true });
      var open = event.target.closest('[data-prize-open]');
      if (open) openPrizeForm(root, current, current.your_prizes.filter(function (prize) { return prize.id === Number(open.dataset.prizeOpen); })[0], send);
      var got = event.target.closest('[data-prize-received]');
      if (got) {
        got.disabled = true;
        send({ prize_id: Number(got.dataset.prizeReceived), action: 'received' }).catch(function (error) {
          got.disabled = false;
          got.insertAdjacentHTML('beforebegin', '<p role="alert">' + escape(error.message) + '</p>');
        });
      }
    });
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
