/* Settings: saved cards open read-only. Each card has its own Edit; Cancel restores that card, Save submits
   the card's form through form.requestSubmit() so the page's existing handler runs, and the green inline
   feedback each handler already adds locks the form's cards again. The page's inline scripts are unchanged. */
(function () {
  'use strict';
  // Run after the page's own DOMContentLoaded handlers, which fill values and fix read-only fields.
  function start() { setTimeout(init, 0); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();

  function init() {
  var shell = document.getElementById('settings-page-shell');
  if (!shell) return;

  // Forms with a single Save. Privacy (instant toggles), passports, wallet and the rest keep their own flows.
  var IDS = ['identity-form', 'connections-form', 'about-form', 'career-form', 'platform-form', 'loadout-form', 'stream-form', 'notifications-form', 'dob-form'];
  var forms = IDS.map(function (id) { return document.getElementById(id); }).filter(Boolean);
  if (!forms.length) return;

  var ICON_EDIT = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>';
  var TOGGLES = ['checkbox', 'radio', 'range', 'color'];
  var units = [];
  var LOOSE_TITLES = { 'identity-form': 'Your details', 'stream-form': 'Your channel', 'loadout-form': 'Your setup', 'career-form': 'Career details', 'platform-form': 'Preferences', 'connections-form': 'Contact details' };

  function fields(root) {
    return Array.prototype.filter.call(root.querySelectorAll('input, select, textarea'), function (el) {
      return el.type !== 'hidden' && el.type !== 'file' && !el.closest('.st-cardbar, .st-cardfoot');
    });
  }

  function remember(unit) {
    unit._stSnap = fields(unit).map(function (el) { return [el, TOGGLES.indexOf(el.type) > -1 ? el.checked : el.value]; });
  }

  function restore(unit) {
    (unit._stSnap || []).forEach(function (pair) {
      var el = pair[0];
      if (TOGGLES.indexOf(el.type) > -1) el.checked = pair[1]; else el.value = pair[1];
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
    });
  }

  function setLocked(unit, locked) {
    unit.classList.toggle('st-locked', locked);
    unit.classList.toggle('st-editing', !locked);
    fields(unit).forEach(function (el) {
      if (el.dataset.stFixed === undefined) el.dataset.stFixed = (el.readOnly || el.disabled) ? '1' : '0';
      if (el.dataset.stFixed === '1') return;
      var isText = el.tagName !== 'SELECT' && TOGGLES.indexOf(el.type) === -1;
      if (isText) el.readOnly = locked;
      // An empty locked date shows the browser's dd/mm/yyyy mask, so say "Not set" instead.
      if (isText && el.type === 'date') {
        var note = el.nextElementSibling && el.nextElementSibling.classList.contains('st-empty-note') ? el.nextElementSibling : null;
        if (locked && !el.value && !note) {
          note = document.createElement('span'); note.className = 'st-empty-note'; note.textContent = 'Not set';
          el.insertAdjacentElement('afterend', note);
        }
        el.classList.toggle('st-empty', locked && !el.value);
        if (note) note.hidden = !(locked && !el.value);
      }
      else if (!isText) {
        if (locked) { el.setAttribute('aria-disabled', 'true'); el.tabIndex = -1; }
        else { el.removeAttribute('aria-disabled'); el.removeAttribute('tabindex'); }
      }
    });
    var edit = unit.querySelector('[data-st-edit]');
    if (edit) edit.hidden = !locked;
    if (unit._stFoot) unit._stFoot.hidden = locked;
    sync();
  }

  // Header Save and the phone save bar give way to the card buttons in these sections.
  function sync() {
    var active = document.querySelector('.tab-section.active');
    var mine = active && units.filter(function (u) { return active.contains(u); });
    if (!mine || !mine.length) shell.removeAttribute('data-st');
    else shell.setAttribute('data-st', mine.some(function (u) { return u.classList.contains('st-editing'); }) ? 'edit' : 'view');
  }

  function button(cls, html, label) {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'st-btn ' + cls;
    b.innerHTML = html;
    if (label) b.setAttribute('aria-label', label);
    return b;
  }

  function wire(unit, form) {
    // A form that sits alone in a card (date of birth) uses that card's title.
    var panel = unit.matches('.glass-panel') ? unit : (unit.tagName === 'FORM' && unit.parentElement.matches('.glass-panel') ? unit.parentElement : null);
    var head = panel ? panel.querySelector(':scope > h3, :scope > div > h3, :scope > h2') : null;
    unit._stHead = head;
    var title = head ? head.textContent.replace(/\d+ to fill|All set/, '').trim() : 'this section';
    var edit = button('st-btn--edit', ICON_EDIT + '<span>Edit</span>', 'Edit ' + title);
    edit.dataset.stEdit = '';
    if (head) head.appendChild(edit);
    else {
      var bar = document.createElement('div');
      bar.className = 'st-cardbar';
      var name = document.createElement('span');
      name.className = 'st-cardbar__title';
      name.textContent = LOOSE_TITLES[form.id] || 'Details';
      bar.appendChild(name);
      bar.appendChild(edit);
      edit.setAttribute('aria-label', 'Edit ' + name.textContent.toLowerCase());
      unit.insertBefore(bar, unit.firstChild);
    }
    var foot = document.createElement('div');
    foot.className = 'st-cardfoot';
    var cancel = button('st-btn--quiet', 'Cancel');
    var save = button('st-btn--primary', 'Save');
    foot.appendChild(cancel);
    foot.appendChild(save);
    unit.appendChild(foot);
    unit._stFoot = foot;

    edit.addEventListener('click', function () {
      remember(unit);
      setLocked(unit, false);
      var first = fields(unit).filter(function (f) { return f.dataset.stFixed !== '1'; })[0];
      if (first) first.focus({ preventScroll: true });
    });
    cancel.addEventListener('click', function () {
      restore(unit);
      setLocked(unit, true);
      if (!units.some(function (u) { return u.classList.contains('st-editing'); }) && typeof window.markSaved === 'function') window.markSaved();
    });
    save.addEventListener('click', function () {
      save.disabled = true;
      save.textContent = 'Saving…';
      setTimeout(function () { save.disabled = false; save.textContent = 'Save'; }, 5000);
      if (typeof form.requestSubmit === 'function') form.requestSubmit();
      else form.dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
    });
  }

  // A short "Saved" check beside the title of the card that was just saved.
  function flashSaved(unit) {
    var where = unit._stHead || unit.querySelector('.st-cardbar__title');
    if (!where) return;
    var old = where.querySelector('.st-saved-mark');
    if (old) old.remove();
    var mark = document.createElement('span');
    mark.className = 'st-saved-mark';
    mark.setAttribute('role', 'status');
    mark.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>Saved';
    var edit = where.querySelector('[data-st-edit]');
    where.insertBefore(mark, edit || null);
    setTimeout(function () { mark.classList.add('is-out'); setTimeout(function () { mark.remove(); }, 400); }, 2400);
  }

  // Locked toggles, selects and choice tiles ignore pointer and keyboard input.
  function guard(e) {
    var unit = e.target.closest('.st-locked');
    if (!unit || e.target.closest('.st-cardbar, .st-cardfoot, [data-st-edit]')) return;
    var t = e.target.closest('input, select, textarea, label');
    if (!t) return;
    if (t.tagName === 'INPUT' && TOGGLES.indexOf(t.type) === -1) return; // read-only text stays selectable
    if (t.tagName === 'TEXTAREA') return;
    if (e.type === 'keydown' && [' ', 'Enter', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].indexOf(e.key) === -1) return;
    e.preventDefault();
    e.stopPropagation();
  }

  forms.forEach(function (form) {
    form.classList.add('st-lockform');
    // A card is the outermost .glass-panel in the form that holds editable fields; loose fields make the form one card.
    var cards = Array.prototype.filter.call(form.querySelectorAll('.glass-panel'), function (p) {
      var outer = p.parentElement.closest('.glass-panel');
      return fields(p).length && !(outer && form.contains(outer));
    });
    var loose = fields(form).some(function (f) { return !cards.some(function (c) { return c.contains(f); }); });
    var mine = loose ? [form] : cards;
    mine.forEach(function (u) { u.classList.add('st-unit'); wire(u, form); units.push(u); });
    ['click', 'mousedown', 'keydown'].forEach(function (type) { form.addEventListener(type, guard, true); });
    // Every save handler appends a green .inline-feedback on success: lock the form's cards again then.
    new MutationObserver(function (records) {
      records.forEach(function (r) {
        Array.prototype.forEach.call(r.addedNodes, function (n) {
          if (n.nodeType === 1 && n.classList.contains('inline-feedback') && n.className.indexOf('green') > -1) {
            mine.forEach(function (u) {
              if (u.classList.contains('st-editing')) flashSaved(u);
              remember(u);
              setLocked(u, true);
              var s = u._stFoot && u._stFoot.querySelector('.st-btn--primary');
              if (s) { s.disabled = false; s.textContent = 'Save'; }
            });
          }
        });
      });
    }).observe(form, { childList: true });
    mine.forEach(function (u) { setLocked(u, true); });
  });

  var watch = new MutationObserver(sync);
  Array.prototype.forEach.call(document.querySelectorAll('.tab-section'), function (t) { watch.observe(t, { attributes: true, attributeFilter: ['class'] }); });
  sync();
  }
})();
