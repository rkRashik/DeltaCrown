/* Public tournament page: tabs, fixtures filters, dialogs, poster tilt, countdowns, live refresh and the organizer
   Customize dialog. Server-rendered markup does the rest; this file only adds behaviour. */
(function () {
  'use strict';
  const root = document.getElementById('dx');
  if (!root) return;
  root.classList.add('dx-js');
  const $ = (sel, el) => (el || root).querySelector(sel);
  const $$ = (sel, el) => Array.from((el || root).querySelectorAll(sel));
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const csrf = () => (document.querySelector('meta[name="csrf-token"]') || {}).content || '';
  const toast = (msg, type) => { if (window.showToast) window.showToast(msg, type || 'info'); };
  const icons = () => { if (window.lucide && window.lucide.createIcons) window.lucide.createIcons(); };
  /* centre a chip inside its own horizontal strip without moving the page */
  const centre = (el, smooth) => {
    const strip = el && el.parentElement;
    if (!strip) return;
    const dx = el.getBoundingClientRect().left - strip.getBoundingClientRect().left;
    strip.scrollTo({ left: strip.scrollLeft + dx - (strip.clientWidth - el.offsetWidth) / 2, behavior: smooth && !reduced ? 'smooth' : 'auto' });
  };

  async function postJSON(url, body) {
    const res = await fetch(url, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Accept': 'application/json', 'Content-Type': 'application/json', 'X-CSRFToken': csrf(), 'X-Requested-With': 'XMLHttpRequest' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    let data = {};
    try { data = await res.json(); } catch (e) { /* not JSON */ }
    return { ok: res.ok && data.success !== false, status: res.status, data };
  }

  /* ---------- tabs */
  const ALIAS = { schedule: 'matches', fixtures: 'matches', lobbies: 'matches', participants: 'players', teams: 'players',
    squads: 'players', table: 'standings', leaderboard: 'standings', media: 'overview', updates: 'overview' };
  const tabs = $$('.dx-tab');
  const keys = tabs.map((t) => t.dataset.tab);
  const bar = $('.dx-tabs');

  function show(key, opts) {
    opts = opts || {};
    key = ALIAS[key] || key;
    if (!keys.includes(key)) key = 'overview';
    tabs.forEach((t) => t.setAttribute('aria-selected', String(t.dataset.tab === key)));
    $$('.dx-panel').forEach((p) => {
      const on = p.dataset.panel === key;
      if (on && p.hidden) { p.classList.add('is-entering'); setTimeout(() => p.classList.remove('is-entering'), 700); }
      p.hidden = !on;
      if (on) $$('.dx-rv', p).forEach((el) => el.classList.add('is-in'));
    });
    const sel = tabs.find((t) => t.dataset.tab === key);
    centre(sel, true);
    if (opts.hash !== false) history.replaceState(null, '', key === 'overview' ? location.pathname + location.search : '#' + key);
    if (opts.scroll && bar) {
      const y = bar.getBoundingClientRect().top + window.scrollY - parseFloat(getComputedStyle(root).getPropertyValue('--d-top') || 0);
      if (window.scrollY > y) window.scrollTo({ top: y, behavior: reduced ? 'auto' : 'smooth' });
    }
  }
  tabs.forEach((t) => t.addEventListener('click', () => show(t.dataset.tab, { scroll: true })));
  root.addEventListener('click', (e) => {
    const go = e.target.closest('[data-dx-go]');
    if (go) { e.preventDefault(); show(go.dataset.dxGo, { scroll: true }); }
  });
  const hash = location.hash.replace('#', '');
  if (hash && (ALIAS[hash] || hash) !== 'overview') {
    show(hash, { hash: false });
    /* deep links land on the section, not on the hero */
    requestAnimationFrame(() => {
      const top = parseFloat(getComputedStyle(root).getPropertyValue('--d-top')) || 0;
      if (bar) window.scrollTo(0, bar.getBoundingClientRect().top + window.scrollY - top);
    });
  }
  window.addEventListener('hashchange', () => show(location.hash.replace('#', ''), { hash: false }));

  /* compact title + action in the tab bar once the hero scrolls away */
  const mini = $('.dx-tabs__mini');
  const hero = $('.dx-hero');
  if (mini && hero && 'IntersectionObserver' in window) {
    new IntersectionObserver(([en]) => {
      const on = !en.isIntersecting;
      mini.classList.toggle('is-on', on);
      mini.inert = !on;
    }, { rootMargin: '-120px 0px 0px 0px' }).observe(hero);
  }

  /* ---------- fixtures: filter, day, group, sort */
  const list = $('[data-dx-list]');
  if (list) {
    const state = { v: 'all', day: root.dataset.defaultDay || '', group: '', sort: 'smart', focus: '' };
    const seg = $('[data-dx-seg]');
    const sel = seg ? $('[aria-selected="true"]', seg) : null;
    if (sel) state.v = sel.dataset.v;
    const rows = $$('.dx-mc', list);
    rows.forEach((r, i) => { r._home = r.parentElement; r._idx = i; });
    const gap = (r) => {
      const n = $$('.dx-mc__s', r).map((e) => parseInt(e.textContent, 10));
      return n.length === 2 && n.every(Number.isFinite) ? Math.abs(n[0] - n[1]) : null;
    };
    const focusOk = (r, f) => {
      const s = r.dataset.section, ts = +r.dataset.ts || 0, now = Date.now() / 1000;
      if (f === 'soon') return (s === 'next' || s === 'you') && ts > 0 && ts - now < 10800 && ts - now > -3600;
      if (f === 'wait') return s === 'wait';
      if (f === 'close') return (s === 'done') && gap(r) !== null && gap(r) <= 1;
      if (f === 'big') return (s === 'done') && gap(r) !== null && gap(r) >= 3;
      return true;
    };
    const match = (r) => {
      const s = r.dataset.section;
      if (state.group && r.dataset.group !== state.group) return false;
      if (state.focus && !focusOk(r, state.focus)) return false;
      if (state.v === 'mine') return r.dataset.mine === '1';
      if (state.v === 'live') return s === 'live' || s === 'you';
      if (state.v === 'todo') return s === 'you' || s === 'next';
      if (state.v === 'done') return s === 'done' || s === 'wait';
      return true;
    };
    // Counts on the filter tabs: every match across all days, ignoring group.
    const tally = { all: rows.length, mine: 0, todo: 0, done: 0 };
    rows.forEach((r) => {
      const s = r.dataset.section;
      if (r.dataset.mine === '1') tally.mine += 1;
      if (s === 'you' || s === 'next') tally.todo += 1;
      if (s === 'done' || s === 'wait') tally.done += 1;
    });
    if (seg) $$('button', seg).forEach((b) => { const n = $('[data-c]', b); if (n && tally[b.dataset.v]) n.textContent = tally[b.dataset.v]; });
    function apply() {
      const blocks = $$('[data-day-block]', list);
      let visible = 0;
      blocks.forEach((b) => {
        const on = blocks.length === 1 || b.dataset.dayBlock === state.day;
        b.hidden = !on;
        let flat = $('.dx-flat', b);
        const own = rows.filter((r) => b.contains(r));
        if (state.sort === 'time' || state.sort === 'latest') {
          if (!flat) { flat = document.createElement('div'); flat.className = 'dx-flat'; b.appendChild(flat); }
          own.sort((a, z) => state.sort === 'latest' ? (+z.dataset.ts || 0) - (+a.dataset.ts || 0) : (+a.dataset.ts || 9e12) - (+z.dataset.ts || 9e12)).forEach((r) => flat.appendChild(r));
          $$('.dx-lsec', b).forEach((s) => { s.hidden = true; });
        } else {
          own.sort((a, z) => a._idx - z._idx).forEach((r) => r._home.appendChild(r));
          if (flat) flat.remove();
        }
        own.forEach((r) => { r.hidden = !match(r); if (on && !r.hidden) visible += 1; });
        if (state.sort !== 'time') {
          $$('.dx-lsec', b).forEach((s) => {
            const n = $$('.dx-mc', s).filter((r) => !r.hidden).length;
            s.hidden = n === 0;
            const c = $('[data-count]', s);
            if (c) c.textContent = n;
          });
        }
      });
      const empty = $('[data-dx-empty]', list);
      if (empty) empty.hidden = visible > 0;
      apply.visible = visible;
      const tables = $$('[data-aside-group]');
      if (tables.length) {
        const want = tables.find((t) => t.dataset.asideGroup === state.group) || tables[0];
        tables.forEach((t) => { t.hidden = t !== want; });
      }
    }
    if (seg) {
      const btns = $$('button', seg);
      const thumb = $('.dx-seg__thumb', seg);
      const place = () => { const i = btns.findIndex((b) => b.dataset.v === state.v); if (thumb) seg.style.setProperty('--i', Math.max(i, 0)); };
      btns.forEach((b) => b.addEventListener('click', () => {
        state.v = b.dataset.v;
        btns.forEach((x) => x.setAttribute('aria-selected', String(x === b)));
        place(); apply();
        // This day has nothing for the new filter: jump to the nearest day that does (latest for Played, earliest otherwise).
        if (!apply.visible) {
          const days = $$('.dx-day');
          const hit = days.filter((d) => rows.some((r) => match(r) && r.closest('[data-day-block]').dataset.dayBlock === d.dataset.day));
          const d = state.v === 'done' ? hit[hit.length - 1] : hit[0];
          if (d) d.click();
        }
      }));
      place();
    }
    $$('.dx-day').forEach((d) => d.addEventListener('click', () => {
      state.day = d.dataset.day;
      $$('.dx-day').forEach((x) => x.setAttribute('aria-selected', String(x === d)));
      centre(d, true);
      apply();
    }));
    const today = $('.dx-day[aria-selected="true"]');
    if (today) centre(today, false);
    const pick = (kind, v) => {
      state[kind] = v;
      const s = $('[data-dx-' + kind + ']');
      if (s) { s.value = v; if (s._sync) s._sync(); }
      $$('[data-dx-pick="' + kind + '"]').forEach((b) => b.setAttribute('aria-checked', String(b.dataset.v === v)));
      apply();
    };
    const g = $('[data-dx-group]');
    if (g) g.addEventListener('change', () => pick('group', g.value));
    const so = $('[data-dx-sort]');
    if (so) so.addEventListener('change', () => pick('sort', so.value));
    const fo = $('[data-dx-focus]');
    if (fo) fo.addEventListener('change', () => pick('focus', fo.value));
    $$('[data-dx-pick]').forEach((b) => b.addEventListener('click', () => pick(b.dataset.dxPick, b.dataset.v)));

    /* Counts inside the menus; presets with no matches are removed. */
    const countFor = { group: (v) => rows.filter((r) => r.dataset.group === v).length, focus: (v) => rows.filter((r) => focusOk(r, v)).length };
    [['group', g], ['focus', fo]].forEach(([kind, s]) => {
      if (!s) return;
      Array.from(s.options).forEach((o) => {
        if (!o.value) return;
        const n = countFor[kind](o.value);
        if (kind === 'focus' && !n) { o.remove(); $$('[data-dx-pick="focus"][data-v="' + o.value + '"]').forEach((b) => b.remove()); return; }
        o.dataset.n = n;
        $$('[data-dx-pick="' + kind + '"][data-v="' + o.value + '"]').forEach((b) => b.insertAdjacentHTML('afterbegin', '<small class="dx-rl__n">' + n + '</small>'));
      });
    });
    if (fo && fo.options.length < 2) {
      fo.closest('.dx-select').remove();
      const first = $('[data-dx-pick="focus"]');
      if (first) { const list = first.closest('.dx-rlist'); list.previousElementSibling.remove(); list.remove(); }
    }

    /* Custom menus in place of the native lists; the select stays as the source of truth and keyboard fallback. */
    $$('.dx-select').forEach((box) => {
      const sel = $('select', box);
      if (!sel) return;
      box.classList.add('is-dd');
      const val = document.createElement('span');
      val.className = 'dx-dd__v';
      sel.before(val);
      const menu = document.createElement('div');
      menu.className = 'dx-dd__menu';
      menu.setAttribute('role', 'listbox');
      menu.hidden = true;
      box.appendChild(menu);
      const check = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>';
      const build = () => {
        menu.innerHTML = '';
        Array.from(sel.options).forEach((o) => {
          const b = document.createElement('button');
          b.type = 'button'; b.setAttribute('role', 'option'); b.dataset.v = o.value;
          b.setAttribute('aria-selected', String(o.value === sel.value));
          b.innerHTML = '<span>' + o.textContent + '</span>' + (o.dataset.n ? '<small>' + o.dataset.n + '</small>' : '') + check;
          b.addEventListener('click', (e) => { e.stopPropagation(); sel.value = o.value; sel.dispatchEvent(new Event('change')); close(); });
          menu.appendChild(b);
        });
      };
      const sync = () => {
        const o = sel.options[sel.selectedIndex];
        val.textContent = o ? o.textContent : '';
        box.classList.toggle('is-set', !!sel.value && sel.selectedIndex > 0 && sel !== $('[data-dx-sort]'));
        $$('[role="option"]', menu).forEach((b) => b.setAttribute('aria-selected', String(b.dataset.v === sel.value)));
      };
      sel._sync = sync;
      function close() { menu.hidden = true; box.classList.remove('is-open'); }
      function open() {
        $$('.dx-select.is-open').forEach((x) => { if (x !== box) { x.classList.remove('is-open'); const m = $('.dx-dd__menu', x); if (m) m.hidden = true; } });
        build(); menu.hidden = false; box.classList.add('is-open');
        const cur = $('[aria-selected="true"]', menu); if (cur) cur.focus({ preventScroll: true });
      }
      box.addEventListener('click', (e) => { if (e.target.closest('.dx-dd__menu')) return; e.preventDefault(); menu.hidden ? open() : close(); });
      sel.addEventListener('keydown', (e) => { if (['Enter', ' ', 'ArrowDown', 'ArrowUp'].includes(e.key)) { e.preventDefault(); open(); } });
      menu.addEventListener('keydown', (e) => {
        const items = $$('button', menu), i = items.indexOf(document.activeElement);
        if (e.key === 'ArrowDown') { e.preventDefault(); (items[i + 1] || items[0]).focus(); }
        else if (e.key === 'ArrowUp') { e.preventDefault(); (items[i - 1] || items[items.length - 1]).focus(); }
        else if (e.key === 'Escape') { e.preventDefault(); close(); sel.focus(); }
      });
      document.addEventListener('click', (e) => { if (!box.contains(e.target)) close(); });
      sel.addEventListener('change', sync);
      sync();
    });
    apply();
  }

  /* whole match rows open the Match Center */
  root.addEventListener('click', (e) => {
    const row = e.target.closest('.dx-mc[data-href]');
    if (row && !e.target.closest('a, button')) location.href = row.dataset.href;
  });
  root.addEventListener('keydown', (e) => {
    const row = e.target.closest && e.target.closest('.dx-mc[data-href]');
    if (row && e.target === row && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); location.href = row.dataset.href; }
  });

  /* ---------- dialogs */
  function open(id) {
    const d = document.getElementById(id);
    if (d && !d.open) { d.showModal(); icons(); }
    return d;
  }
  root.addEventListener('click', (e) => {
    const o = e.target.closest('[data-dx-open]');
    if (o) { e.preventDefault(); open(o.dataset.dxOpen); return; }
    const c = e.target.closest('[data-dx-close]');
    if (c) { const d = c.closest('dialog'); if (d) d.close(); return; }
    const z = e.target.closest('[data-dx-zoom]');
    if (z) { const d = document.getElementById('dx-zoom'); $('img', d).src = z.dataset.dxZoom; d.showModal(); return; }
    const a = e.target.closest('[data-dx-ann]');
    if (a) {
      const d = document.getElementById('dx-ann');
      const body = $('[data-dx-ann-body]', d);
      body.replaceChildren($('template', a).content.cloneNode(true));
      d.showModal(); icons();
    }
  });
  $$('dialog.dx-dlg').forEach((d) => {
    d.addEventListener('click', (e) => { if (e.target === d) d.close(); });
    /* phones: drag the sheet down to close */
    let y0 = null;
    d.addEventListener('touchstart', (e) => { y0 = d.scrollTop <= 0 ? e.touches[0].clientY : null; }, { passive: true });
    d.addEventListener('touchmove', (e) => {
      if (y0 === null) return;
      const dy = e.touches[0].clientY - y0;
      if (dy > 0) d.style.transform = 'translateY(' + dy + 'px)';
    }, { passive: true });
    d.addEventListener('touchend', (e) => {
      if (y0 === null) return;
      const dy = e.changedTouches[0].clientY - y0;
      d.style.transform = '';
      if (dy > 90) d.close();
      y0 = null;
    });
  });

  /* ---------- poster: tilt toward the pointer, light follows */
  const poster = $('.dx-poster');
  if (poster && !reduced && window.matchMedia('(hover: hover) and (pointer: fine)').matches) {
    poster.addEventListener('pointermove', (e) => {
      const r = poster.getBoundingClientRect();
      const x = (e.clientX - r.left) / r.width;
      const y = (e.clientY - r.top) / r.height;
      poster.style.setProperty('--ry', ((x - 0.5) * 12).toFixed(2) + 'deg');
      poster.style.setProperty('--rx', ((0.5 - y) * 8).toFixed(2) + 'deg');
      poster.style.setProperty('--mx', (x * 100).toFixed(1) + '%');
      poster.style.setProperty('--my', (y * 100).toFixed(1) + '%');
    });
    poster.addEventListener('pointerleave', () => { ['--ry', '--rx', '--mx', '--my'].forEach((p) => poster.style.removeProperty(p)); });
  }

  /* ---------- countdowns */
  const counts = $$('[data-dx-count]');
  function tick() {
    const now = Date.now();
    counts.forEach((el) => {
      const t = Date.parse(el.dataset.dxCount);
      if (!t) return;
      let s = Math.max(0, Math.round((t - now) / 1000));
      const d = Math.floor(s / 86400); s -= d * 86400;
      const h = Math.floor(s / 3600); s -= h * 3600;
      const m = Math.floor(s / 60);
      el.textContent = t <= now ? 'now' : d ? d + 'd ' + h + 'h' : h ? h + 'h ' + m + 'm' : Math.max(m, 1) + 'm';
    });
  }
  if (counts.length) { tick(); setInterval(tick, 30000); }

  /* ---------- reveal on scroll */
  const rv = $$('.dx-rv');
  rv.forEach((el) => {
    const sibs = Array.from(el.parentElement.children).filter((c) => c.classList.contains('dx-rv'));
    el.style.setProperty('--i', Math.min(sibs.indexOf(el), 6));
  });
  if ('IntersectionObserver' in window && !reduced) {
    const io = new IntersectionObserver((ens) => ens.forEach((en) => {
      if (en.isIntersecting) { en.target.classList.add('is-in'); io.unobserve(en.target); }
    }), { rootMargin: '0px 0px -8% 0px' });
    rv.forEach((el) => io.observe(el));
  } else {
    rv.forEach((el) => el.classList.add('is-in'));
  }

  /* ---------- About: fold long text */
  $$('[data-dx-about]').forEach((box) => {
    const btn = box.parentElement.querySelector('[data-dx-more]');
    if (!btn || box.scrollHeight <= box.clientHeight + 8) return;
    box.classList.add('is-clamped');
    btn.hidden = false;
    btn.addEventListener('click', () => {
      const openNow = box.classList.toggle('is-open');
      btn.firstChild.textContent = openNow ? 'Show less' : 'Read more';
    });
  });

  /* ---------- players search */
  const search = $('[data-dx-search]');
  if (search) {
    const people = $$('.dx-pl');
    const none = $('[data-dx-noresult]');
    search.addEventListener('input', () => {
      const q = search.value.trim().toLowerCase();
      let n = 0;
      people.forEach((p) => { const on = !q || p.dataset.name.includes(q); p.hidden = !on; if (on) n += 1; });
      if (none) none.hidden = n > 0;
    });
  }

  /* ---------- share */
  root.addEventListener('click', async (e) => {
    const b = e.target.closest('[data-dx-share]');
    if (!b) return;
    const data = { title: document.title, url: location.href.split('#')[0] };
    if (navigator.share) {
      try { await navigator.share(data); } catch (err) { /* closed */ }
      return;
    }
    try { await navigator.clipboard.writeText(data.url); toast('Link copied', 'success'); } catch (err) { toast(data.url, 'info'); }
  });

  /* ---------- notify the team captain */
  root.addEventListener('click', async (e) => {
    const b = e.target.closest('[data-dx-notify]');
    if (!b || b.disabled) return;
    b.disabled = true;
    const label = b.textContent;
    b.textContent = 'Sending…';
    try {
      const r = await postJSON(b.dataset.dxNotify);
      if (r.ok) { b.textContent = 'Captain notified'; toast(r.data.message || 'Your captain has been notified.', 'success'); return; }
      toast(r.data.error || 'Could not send that. Try again.', 'error');
    } catch (err) { toast('Could not send that. Try again.', 'error'); }
    b.disabled = false;
    b.textContent = label;
  });

  /* ---------- fan predictions */
  const pollBox = $('[data-dx-poll]');
  if (pollBox) {
    const paint = (poll) => {
      (poll.questions || []).forEach((q) => {
        const box = $('.dx-poll[data-poll-id="' + q.id + '"]', pollBox);
        if (!box) return;
        box.classList.toggle('is-voted', !!q.has_user_voted);
        (q.options || []).forEach((o) => {
          const btn = $('[data-option-id="' + o.id + '"]', box);
          if (!btn) return;
          btn.style.setProperty('--p', o.percent || 0);
          $('b', btn).textContent = (o.percent || 0) + '%';
          btn.classList.toggle('is-pick', q.user_choice_id === o.id);
          btn.disabled = !!q.has_user_voted;
        });
        const t = $('[data-total]', box);
        if (t) t.textContent = q.total_votes || 0;
      });
    };
    pollBox.addEventListener('click', async (e) => {
      const q = e.target.closest('[data-dx-q]');
      if (q) {
        $$('[data-dx-q]', pollBox).forEach((x) => x.setAttribute('aria-pressed', String(x === q)));
        $$('.dx-poll', pollBox).forEach((p) => { p.hidden = p.dataset.pollId !== q.dataset.dxQ; });
        return;
      }
      const o = e.target.closest('.dx-poll__o');
      if (!o || o.disabled) return;
      const box = o.closest('.dx-poll');
      try {
        const r = await postJSON(pollBox.dataset.voteUrl, { poll_id: box.dataset.pollId, option_id: o.dataset.optionId });
        if (r.status === 401 || r.status === 403) { toast('Sign in to vote', 'info'); return; }
        if (!r.ok) { toast(r.data.error || 'Your vote did not go through. Try again.', 'error'); return; }
        if (r.data.poll_widget) paint(r.data.poll_widget);
        toast('Vote counted', 'success');
      } catch (err) { toast('Your vote did not go through. Try again.', 'error'); }
    });
  }

  /* ---------- organizer: Customize page */
  const custom = document.getElementById('dx-customize');
  const seedEl = document.getElementById('dc-detail-widget-seed');
  if (custom && seedEl) {
    const form = $('[data-dx-custom]', custom);
    let seed = {};
    try { seed = JSON.parse(seedEl.textContent) || {}; } catch (e) { seed = {}; }
    const field = (name) => form.elements.namedItem(name);
    const fill = () => {
      ['sponsor', 'bounty', 'bottom_board', 'socials', 'talent'].forEach((k) => {
        const w = seed[k] || {};
        const en = field(k + '.enabled');
        if (en) en.checked = !!w.enabled;
        Object.keys(w).forEach((f) => {
          const el = field(k + '.' + f);
          if (!el || f === 'enabled') return;
          if (k === 'talent' && f === 'items') el.value = (w.items || []).map((t) => [t.name, t.role].filter(Boolean).join(', ')).join('\n');
          else if (f === 'logos') el.value = (w.logos || []).join(', ');
          else el.value = w[f] == null ? '' : w[f];
        });
      });
    };
    const read = () => {
      const out = JSON.parse(JSON.stringify(seed));
      const val = (n) => (field(n) ? field(n).value.trim() : '');
      const on = (n) => !!(field(n) && field(n).checked);
      out.sponsor = Object.assign({}, seed.sponsor, { enabled: on('sponsor.enabled'), title: val('sponsor.title'), subtitle: val('sponsor.subtitle'), logo_url: val('sponsor.logo_url') });
      const old = {};
      ((seed.talent || {}).items || []).forEach((t) => { old[(t.name || '').toLowerCase()] = t; });
      out.talent = { enabled: on('talent.enabled'), items: val('talent.items').split('\n').map((line) => {
        const [name, ...role] = line.split(',');
        const n = (name || '').trim();
        return n ? { name: n, role: role.join(',').trim(), avatar_url: (old[n.toLowerCase()] || {}).avatar_url || '' } : null;
      }).filter(Boolean) };
      out.bounty = Object.assign({}, seed.bounty, { enabled: on('bounty.enabled'), title: val('bounty.title'), task: val('bounty.task'), reward: Math.max(0, Math.round(Number(val('bounty.reward')) || 0)) });
      out.bottom_board = Object.assign({}, seed.bottom_board, { enabled: on('bottom_board.enabled'), title: val('bottom_board.title'), banner_url: val('bottom_board.banner_url'), logos: val('bottom_board.logos').split(',').map((s) => s.trim()).filter(Boolean) });
      out.socials = Object.assign({}, seed.socials, { enabled: on('socials.enabled'), discord: val('socials.discord'), facebook: val('socials.facebook'), youtube: val('socials.youtube'), instagram: val('socials.instagram') });
      return out;
    };
    custom.addEventListener('close', fill);
    fill();
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const btn = form.querySelector('[type="submit"]');
      btn.setAttribute('aria-disabled', 'true');
      try {
        const r = await postJSON(custom.dataset.widgetSaveUrl, { detail_widgets: read() });
        if (!r.ok) throw new Error(r.data.error || 'Could not save. Try again.');
        if (r.data.detail_widgets) seed = r.data.detail_widgets;
        toast('Page updated', 'success');
        custom.close();
        setTimeout(() => location.reload(), 500);
      } catch (err) {
        toast(err.message || 'Could not save. Try again.', 'error');
      } finally { btn.removeAttribute('aria-disabled'); }
    });
  }
  const focus = new URLSearchParams(location.search).get('focus');
  if (focus === 'widget-editor' || focus === 'page-layout') {
    show('overview', { hash: false });
    if (custom) setTimeout(() => open('dx-customize'), 300);
  } else if (focus === 'fan-predictions') {
    show('overview', { hash: false });
    const p = document.getElementById('fan-predictions');
    if (p) setTimeout(() => p.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'center' }), 300);
  }

  /* ---------- live refresh: seats while registration is open, reload when the phase changes */
  const stateUrl = root.dataset.stateUrl;
  if (stateUrl && ['registration', 'live', 'upcoming'].includes(root.dataset.phase)) {
    let first = null;
    const poll = async () => {
      if (document.hidden) return;
      try {
        const r = await fetch(stateUrl, { credentials: 'same-origin', headers: { 'Accept': 'application/json' } });
        if (!r.ok) return;
        const s = await r.json();
        $$('[data-slots-filled]').forEach((el) => { el.textContent = s.slots_filled; });
        if (first === null) first = s.status_key;
        else if (s.status_key !== first) { toast('The event just moved on. Refreshing…', 'info'); setTimeout(() => location.reload(), 1200); }
      } catch (err) { /* offline: try again next time */ }
    };
    setInterval(poll, 45000);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });
  }
})();
