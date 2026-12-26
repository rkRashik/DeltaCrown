/* OwnLobby knockout bracket: Tree and Matches views over the model from
   apps/tournaments/services/bracket_view_model.py. Used by the Detail Bracket tab and the Hub Bracket.
   OLBracket.mount(root, model) renders into root; calling it again re-renders. */
(function () {
  'use strict';
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const hue = (n) => { let h = 0; for (const c of String(n)) h = (h * 31 + c.codePointAt(0)) % 360; return h; };
  const ini = (n) => ((String(n).match(/[\p{L}\p{N}]+/gu) || [String(n)]).slice(0, 2).map((w) => w[0]).join('')).toUpperCase();
  const svg = (d, size, extra) => `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" ${extra || 'aria-hidden="true"'}>${d}</svg>`;
  const I = {
    tree: svg('<path d="M4 5h5v4H4zM4 15h5v4H4zM15 10h5v4h-5z"/><path d="M9 7h2.5v10H9M11.5 12H15"/>', 16),
    list: svg('<rect x="3" y="4" width="18" height="6" rx="2"/><rect x="3" y="14" width="18" height="6" rx="2"/>', 16),
    find: svg('<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>', 18),
    cup: (s) => svg('<path d="M6 9H4.5a2.5 2.5 0 0 1 0-5H6M18 9h1.5a2.5 2.5 0 0 0 0-5H18M4 22h16M10 14.7V17c0 .6-.5 1-1 1.2C7.9 18.8 7 20.2 7 22M14 14.7V17c0 .6.5 1 1 1.2 1.1.6 2 2 2 3.8M18 2H6v7a6 6 0 0 0 12 0V2Z"/>', s),
    check: svg('<path d="M20 6 9 17l-5-5"/>', 15, 'class="olb-ck" role="img" aria-label="Winner"'),
    arrow: svg('<path d="M5 12h14M13 6l6 6-6 6"/>', 15),
  };
  const STATUS = { done: 'Finished', live: 'Live now', now: 'Now', up: 'Upcoming' };

  function avatar(p) {
    if (p.img) return `<span class="olb-av"><img src="${esc(p.img)}" alt="" loading="lazy"></span>`;
    return `<span class="olb-av" style="--h:${hue(p.name)}">${esc(ini(p.name))}</span>`;
  }
  function row(p, score, cls) {
    if (!p || p.tbd) return `<div class="olb-r is-t"><span class="olb-sd"></span><span class="olb-av is-ghost"></span><span class="olb-nm">${esc(p ? p.tbd : 'To be decided')}</span></div>`;
    const seed = String(p.seed || '');
    return `<div class="olb-r ${cls}" data-p="${esc(p.name)}"><span class="olb-sd${seed.slice(1) === '1' ? ' is-g' : ''}">${esc(seed)}</span>${avatar(p)}<span class="olb-nm" title="${esc(p.name)}">${esc(p.name)}</span>${p.me ? '<span class="olb-you">You</span>' : ''}${cls === 'is-w' ? I.check : ''}<span class="olb-sc">${score == null ? '' : esc(score)}</span></div>`;
  }
  function card(m, opts) {
    const st = m.state === 'ft' ? `<span class="olb-ft">${esc(m.end || 'Finished')}</span>`
      : m.state === 'live' ? '<span class="olb-lv">Live</span>'
        : m.state === 'review' ? '<span class="olb-rv">Awaiting result</span>' : `<span>${esc(m.when)}</span>`;
    const cls = (i) => (!m.win ? '' : m.win === i ? 'is-w' : 'is-l');
    const show = m.state === 'ft' || m.state === 'live' || m.state === 'review';
    const names = [m.a, m.b].filter((x) => x && x.name).map((x) => x.name).join('|');
    const mine = [m.a, m.b].some((x) => x && x.me);
    const tag = m.href ? 'a' : 'div';
    const label = `${m.code}: ${(m.a && (m.a.name || m.a.tbd)) || ''} against ${(m.b && (m.b.name || m.b.tbd)) || ''}`;
    return `<${tag} class="olb-m${opts.final ? ' is-fin' : ''}${mine ? ' is-mine' : ''}"${m.href ? ` href="${esc(m.href)}"` : ''}${opts.id ? ` id="${opts.id}"` : ''} data-names="${esc(names)}" aria-label="${esc(label)}">
      <div class="olb-mh"><b>${opts.final ? I.cup(15) : ''}${esc(m.code)}${m.bo && m.bo !== 'BO1' ? ' · ' + esc(m.bo) : ''}</b>${st}</div>
      ${row(m.a, show ? m.sa : null, cls(1))}${row(m.b, show ? m.sb : null, cls(2))}
      ${opts.next && m.next ? `<div class="olb-nx">${I.arrow}<span>${esc(m.next)}</span></div>` : ''}</${tag}>`;
  }
  function bye(it, id) {
    const p = it.p || { name: 'TBD' };
    const seed = String(p.seed || '');
    return `<div class="olb-bye"${id ? ` id="${id}"` : ''} data-p="${esc(p.name)}" data-names="${esc(p.name)}" title="${esc(it.note)}"><span class="olb-sd${seed.slice(1) === '1' ? ' is-g' : ''}">${esc(seed)}</span>${avatar(p)}<span class="olb-nm">${esc(p.name)}</span>${p.me ? '<span class="olb-you">You</span>' : ''}<span class="olb-tag">Bye</span></div>`;
  }

  function mount(root, model) {
    if (!root || !model || !model.rounds || !model.rounds.length) return;
    let view = 'tree';
    try { view = localStorage.getItem('olb-view') === 'list' ? 'list' : 'tree'; } catch (e) { /* storage blocked */ }
    let query = '', hover = '';
    const R = model.rounds, last = R.length - 1;

    const steps = R.map((r, i) => `<button type="button" class="olb-step is-${r.status}" data-i="${i}" aria-label="${esc(r.name)}"><i></i><b><span class="olb-f">${esc(r.name)}</span><span class="olb-s">${esc(r.short)}</span></b><span>${STATUS[r.status]}</span></button>`).join('');
    const champ = model.champion ? `<strong>${esc(model.champion.name)}</strong>` : '<strong class="is-tbd">To be decided</strong>';
    const cols = R.map((r, i) => {
      const slots = r.items.map((it) => `<div class="olb-slot" style="flex-grow:${it.w}">${it.kind === 'bye' ? bye(it, 'olbt-' + it.id) : card(it, { id: 'olbt-' + it.id, final: i === last })}${i === last ? `<div class="olb-champ"><span class="olb-cup">${I.cup(22)}</span><small>Champion</small>${champ}${model.prize ? `<span class="olb-prize">${esc(model.prize)}</span>` : ''}</div>${model.third ? card(model.third, {}) : ''}` : ''}</div>`).join('');
      return `<div class="olb-col" data-i="${i}"><div class="olb-ch"><b>${esc(r.name)}<span class="olb-chip is-${r.status}">${STATUS[r.status]}</span></b><span>${esc(r.meta)}</span></div><div class="olb-body">${slots}</div></div>`;
    }).join('');
    const listRounds = R.concat(model.third ? [{ name: 'Third place', status: model.third.state === 'ft' ? 'done' : model.third.state === 'live' ? 'live' : 'up', items: [model.third], meta: '1 match' }] : []);
    const list = listRounds.map((r, i) => {
      const byes = r.items.filter((it) => it.kind === 'bye');
      const ms = r.items.filter((it) => it.kind === 'match');
      return `<section class="olb-rd"><div class="olb-rh"><h3>${esc(r.name)}</h3><span class="olb-chip is-${r.status}">${STATUS[r.status]}</span><span class="olb-meta">${ms.length} ${ms.length === 1 ? 'match' : 'matches'}</span></div>
        ${byes.length ? `<div class="olb-wait"><span>Waiting in the ${esc(R[i + 1] ? R[i + 1].name.toLowerCase() : 'next round')}:</span>${byes.map((b) => bye(b)).join('')}</div>` : ''}
        <div class="olb-grid">${ms.map((m) => card(m, { next: true, final: r === R[last] })).join('')}</div></section>`;
    }).join('');

    const unit = model.unit === 'team' ? 'team' : 'player';
    root.classList.add('olb');
    root.innerHTML = `
      ${model.lede ? `<p class="olb-lede">${esc(model.lede)}</p>` : ''}
      <div class="olb-bar">
        <div class="olb-seg" role="group" aria-label="Bracket view"><button type="button" data-v="tree">${I.tree}Tree</button><button type="button" data-v="list">${I.list}Matches</button></div>
        <label class="olb-find">${I.find}<input type="search" placeholder="Find a ${unit}" aria-label="Find a ${unit}" autocomplete="off"></label>
      </div>
      <nav class="olb-steps" aria-label="Rounds">${steps}</nav>
      <div class="olb-tv"><div class="olb-ts"><div class="olb-tree"><svg class="olb-wires" aria-hidden="true"></svg>${cols}</div></div>
        <p class="olb-swipe">${I.arrow}Swipe sideways or tap a round above.</p>
        <div class="olb-key"><span><i class="olb-k"></i>Winner's path</span><span><i class="olb-k is-n"></i>Still to play</span>${R[0].items.some((it) => it.kind === 'bye') ? '<span><i class="olb-k is-d"></i>Bye</span>' : ''}</div></div>
      <div class="olb-lv-wrap" hidden>${list}<p class="olb-none" hidden>No match with that ${unit}.</p></div>`;

    const $ = (s) => root.querySelector(s);
    const tree = $('.olb-tree'), wires = $('.olb-wires'), ts = $('.olb-ts'), tv = $('.olb-tv'), lv = $('.olb-lv-wrap');

    function draw() {
      if (tv.hidden || !tree.offsetWidth) return;
      const box = tree.getBoundingClientRect();
      wires.setAttribute('width', tree.scrollWidth); wires.setAttribute('height', tree.scrollHeight);
      let out = '';
      for (const [f, t, slot, p, kind] of model.edges) {
        const a = root.querySelector('#olbt-' + f), b = root.querySelector('#olbt-' + t);
        if (!a || !b) continue;
        const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect(), rows = b.querySelectorAll('.olb-r'), rr = (rows[slot] || b).getBoundingClientRect();
        const x1 = ra.right - box.left, y1 = ra.top + ra.height / 2 - box.top, x2 = rb.left - box.left, y2 = rr.top + rr.height / 2 - box.top, mx = x1 + (x2 - x1) / 2;
        const hot = p && kind !== 'bye';
        out += `<path class="${kind === 'bye' ? 'is-bye' : ''}${hot ? ' is-hot' : ''}" data-p="${esc(p || '')}" d="M${x1} ${y1}C${mx} ${y1} ${mx} ${y2} ${x2} ${y2}"/>`;
        if (hot) out += `<circle cx="${x2}" cy="${y2}" r="3"/>`;
      }
      wires.innerHTML = out;
      root.classList.toggle('is-overflow', ts.scrollWidth > ts.clientWidth + 2);
      highlight(query || hover);
    }
    function highlight(name) {
      const n = String(name || '').trim().toLowerCase();
      const hit = (s) => !!n && String(s).toLowerCase().includes(n);
      root.querySelectorAll('[data-p]').forEach((el) => { if (el.tagName !== 'path') el.classList.toggle('is-hl', hit(el.dataset.p)); });
      wires.querySelectorAll('path').forEach((el) => el.classList.toggle('is-hl', !!el.dataset.p && hit(el.dataset.p)));
      tree.classList.toggle('is-dim', !!n);
      tree.querySelectorAll('.olb-m, .olb-bye').forEach((el) => el.classList.toggle('is-keep', !!n && (el.dataset.names || '').split('|').some(hit)));
    }
    function filter() {
      const n = query.trim().toLowerCase();
      let any = false;
      lv.querySelectorAll('.olb-rd').forEach((sec) => {
        let vis = 0;
        sec.querySelectorAll('.olb-grid .olb-m').forEach((c) => { const ok = !n || (c.dataset.names || '').toLowerCase().includes(n); c.hidden = !ok; vis += ok; });
        sec.hidden = !vis; any = any || vis > 0;
      });
      lv.querySelector('.olb-none').hidden = any;
      highlight(query);
    }
    function setView(v) {
      view = v;
      root.querySelectorAll('.olb-seg button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.v === v)));
      tv.hidden = v !== 'tree'; lv.hidden = v !== 'list';
      root.classList.toggle('is-list', v === 'list');
      try { localStorage.setItem('olb-view', v); } catch (e) { /* storage blocked */ }
      if (v === 'tree') requestAnimationFrame(draw);
    }

    root.querySelector('.olb-seg').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) setView(b.dataset.v); });
    root.querySelector('.olb-find input').addEventListener('input', (e) => { query = e.target.value; filter(); });
    root.querySelector('.olb-steps').addEventListener('click', (e) => {
      const b = e.target.closest('.olb-step'); if (!b) return;
      const i = +b.dataset.i, smooth = matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';
      if (view === 'tree') { const col = root.querySelector(`.olb-col[data-i="${i}"]`); ts.scrollTo({ left: col.offsetLeft - 20, behavior: smooth }); }
      else { const sec = lv.querySelectorAll('.olb-rd')[i]; if (sec) sec.scrollIntoView({ behavior: smooth, block: 'start' }); }
    });
    tree.addEventListener('mouseover', (e) => { if (query) return; const el = e.target.closest('[data-p]'); const n = el ? el.dataset.p : ''; if (n !== hover) { hover = n; highlight(n); } });
    tree.addEventListener('mouseleave', () => { if (query) return; hover = ''; highlight(''); });

    if (root.__olbObserver) root.__olbObserver.disconnect();
    root.__olbObserver = new ResizeObserver(() => draw());
    root.__olbObserver.observe(tree);
    setView(view);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(draw);
  }

  window.OLBracket = { mount };
  document.querySelectorAll('[data-olb-model]').forEach((root) => {
    const src = document.getElementById(root.dataset.olbModel);
    if (src) { try { mount(root, JSON.parse(src.textContent)); } catch (e) { console.warn('[OLBracket]', e); } }
  });
})();
