/* Settings: saved sections open read-only; Edit unlocks them, Cancel restores, a successful save locks again.
   Works beside the page's inline scripts without changing them: it reads the green inline feedback each save
   handler already adds to its form, and submits through form.requestSubmit() so the existing handlers run. */
(function () {
  'use strict';
  // Run after the page's own DOMContentLoaded handlers, which fill values and fix read-only fields.
  function start() { setTimeout(init, 0); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();

  function init() {
  var shell = document.getElementById('settings-page-shell');
  if (!shell) return;

  // Sections with a single Save. Privacy (instant toggles), passports, wallet and the rest keep their own flows.
  var IDS = ['identity-form', 'connections-form', 'about-form', 'career-form', 'platform-form', 'loadout-form', 'stream-form', 'notifications-form'];
  var forms = IDS.map(function (id) { return document.getElementById(id); }).filter(Boolean);
  if (!forms.length) return;

  var ICON_LOCK = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>';
  var ICON_EDIT = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>';
  var TOGGLES = ['checkbox', 'radio', 'range', 'color'];

  function fields(form) {
    return Array.prototype.filter.call(form.querySelectorAll('input, select, textarea'), function (el) {
      return el.type !== 'hidden' && el.type !== 'file' && !el.closest('.st-editbar');
    });
  }

  function remember(form) {
    form._stSnap = fields(form).map(function (el) {
      return [el, TOGGLES.indexOf(el.type) > -1 ? el.checked : el.value];
    });
  }

  function setLocked(form, locked) {
    form.classList.toggle('st-locked', locked);
    form.classList.toggle('st-editing', !locked);
    fields(form).forEach(function (el) {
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
      else if (locked) { el.setAttribute('aria-disabled', 'true'); el.tabIndex = -1; }
      else { el.removeAttribute('aria-disabled'); el.removeAttribute('tabindex'); }
    });
    var bar = form.querySelector(':scope > .st-editbar');
    if (bar) {
      bar.querySelector('.st-editbar__text').textContent = locked ? 'Saved' : 'Editing';
      bar.querySelector('[data-st-edit]').hidden = !locked;
      bar.querySelector('[data-st-cancel]').hidden = locked;
      bar.querySelector('[data-st-save]').hidden = locked;
    }
    sync();
  }

  function restore(form) {
    (form._stSnap || []).forEach(function (pair) {
      var el = pair[0];
      if (TOGGLES.indexOf(el.type) > -1) el.checked = pair[1]; else el.value = pair[1];
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
    });
  }

  function anyEditing() { return forms.some(function (f) { return f.classList.contains('st-editing'); }); }

  // Header Save and the phone save bar only make sense while the open section is being edited.
  function sync() {
    var active = document.querySelector('.tab-section.active');
    var form = active && forms.filter(function (f) { return active.contains(f); })[0];
    if (!form) shell.removeAttribute('data-st');
    else shell.setAttribute('data-st', form.classList.contains('st-editing') ? 'edit' : 'view');
  }

  function bar(form) {
    var el = document.createElement('div');
    el.className = 'st-editbar';
    el.innerHTML =
      '<span class="st-editbar__state">' + ICON_LOCK + '<span class="st-editbar__text">Saved</span></span>' +
      '<span class="st-editbar__actions">' +
        '<button type="button" class="st-btn st-btn--quiet" data-st-cancel hidden>Cancel</button>' +
        '<button type="button" class="st-btn st-btn--primary" data-st-save hidden>Save changes</button>' +
        '<button type="button" class="st-btn st-btn--edit" data-st-edit>' + ICON_EDIT + '<span>Edit</span></button>' +
      '</span>';
    el.querySelector('[data-st-edit]').addEventListener('click', function () {
      remember(form);
      setLocked(form, false);
      var first = fields(form).filter(function (f) { return f.dataset.stFixed !== '1'; })[0];
      if (first) first.focus({ preventScroll: true });
    });
    el.querySelector('[data-st-cancel]').addEventListener('click', function () {
      restore(form);
      setLocked(form, true);
      if (!anyEditing() && typeof window.markSaved === 'function') window.markSaved();
    });
    el.querySelector('[data-st-save]').addEventListener('click', function () {
      if (typeof form.requestSubmit === 'function') form.requestSubmit();
      else form.dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
    });
    return el;
  }

  // Locked toggles, selects and choice tiles ignore pointer and keyboard input.
  function guard(e) {
    var form = e.currentTarget;
    if (!form.classList.contains('st-locked') || e.target.closest('.st-editbar')) return;
    var t = e.target.closest('input, select, textarea, label');
    if (!t) return;
    if (t.tagName === 'INPUT' && TOGGLES.indexOf(t.type) === -1) return; // read-only text stays selectable
    if (t.tagName === 'TEXTAREA') return;
    if (e.type === 'keydown' && [' ', 'Enter', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].indexOf(e.key) === -1) return;
    e.preventDefault();
    e.stopPropagation();
  }

  forms.forEach(function (form) {
    form.insertBefore(bar(form), form.firstChild);
    ['click', 'mousedown', 'keydown'].forEach(function (type) { form.addEventListener(type, guard, true); });
    // Every save handler appends a green .inline-feedback on success: lock again then.
    new MutationObserver(function (records) {
      records.forEach(function (r) {
        Array.prototype.forEach.call(r.addedNodes, function (n) {
          if (n.nodeType === 1 && n.classList.contains('inline-feedback') && n.className.indexOf('green') > -1) {
            remember(form);
            setLocked(form, true);
          }
        });
      });
    }).observe(form, { childList: true });
    setLocked(form, true);
  });

  // Keep the header and phone save bar in step with the open section.
  var tabs = document.querySelectorAll('.tab-section');
  var watch = new MutationObserver(sync);
  Array.prototype.forEach.call(tabs, function (t) { watch.observe(t, { attributes: true, attributeFilter: ['class'] }); });
  sync();
  }
})();
