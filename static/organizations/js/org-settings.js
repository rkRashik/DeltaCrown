/* Organization settings (/orgs/<slug>/control-plane/).
   Each section form saves on its own to POST /api/vnext/orgs/<slug>/settings/ (multipart, only that form's fields).
   Staff, verification, transfer and delete use their own endpoints under the same prefix. */
(() => {
  'use strict';
  const root = document.getElementById('ocs');
  if (!root) return;

  const SLUG = root.dataset.slug;
  const CSRF = root.dataset.csrf;
  const API = `/api/vnext/orgs/${encodeURIComponent(SLUG)}`;
  const toast = (msg, type) => {
    if (window.DCToast && window.DCToast.show) window.DCToast.show(msg, type || 'success');
  };

  async function post(path, body) {
    const isForm = body instanceof FormData;
    const res = await fetch(API + path, {
      method: 'POST',
      credentials: 'same-origin',
      headers: isForm ? { 'X-CSRFToken': CSRF } : { 'X-CSRFToken': CSRF, 'Content-Type': 'application/json' },
      body: isForm ? body : JSON.stringify(body),
    });
    let data = {};
    try { data = await res.json(); } catch (e) { /* empty body */ }
    if (!res.ok || data.success === false) {
      const err = new Error(data.message || data.detail || 'Something went wrong. Try again.');
      err.field = data.details && data.details.field;
      throw err;
    }
    return data;
  }

  function showError(scope, err) {
    const box = scope.querySelector('[data-ocs-err]');
    if (box) { box.textContent = err.message; box.hidden = false; }
    if (err.field) {
      const input = scope.querySelector(`[name="${err.field}"]`);
      if (input) { input.setAttribute('aria-invalid', 'true'); input.focus(); }
    }
  }
  function clearError(scope) {
    const box = scope.querySelector('[data-ocs-err]');
    if (box) box.hidden = true;
    scope.querySelectorAll('[aria-invalid]').forEach((el) => el.removeAttribute('aria-invalid'));
  }

  /* ---------- Sections ---------- */
  const ALIASES = { general: 'profile', overview: 'profile', branding: 'brand', social: 'links', roster: 'teams',
    finance: 'payouts', treasury: 'payouts', members: 'staff', governance: 'staff' };
  const tabs = [...root.querySelectorAll('[data-ocs-tab]')];
  const panes = [...root.querySelectorAll('[data-ocs-pane]')];
  function show(name, focus) {
    name = ALIASES[name] || name;
    if (!panes.some((p) => p.dataset.ocsPane === name)) name = 'profile';
    panes.forEach((p) => { p.hidden = p.dataset.ocsPane !== name; });
    tabs.forEach((t) => {
      const on = t.dataset.ocsTab === name;
      t.classList.toggle('is-on', on);
      if (on) { t.setAttribute('aria-current', 'page'); t.scrollIntoView({ block: 'nearest', inline: 'center' }); }
      else t.removeAttribute('aria-current');
    });
    if (focus) {
      const h = root.querySelector(`[data-ocs-pane="${name}"] h2`);
      if (h) { h.setAttribute('tabindex', '-1'); h.focus({ preventScroll: true }); }
    }
  }
  tabs.forEach((t) => t.addEventListener('click', (e) => {
    e.preventDefault();
    history.replaceState(null, '', '#' + t.dataset.ocsTab);
    show(t.dataset.ocsTab, true);
  }));
  window.addEventListener('hashchange', () => show(location.hash.slice(1)));
  show(location.hash.slice(1) || 'profile');

  /* ---------- Character counters ---------- */
  root.querySelectorAll('[data-count]').forEach((el) => {
    const out = el.parentElement.querySelector('.ocs-count');
    const max = parseInt(el.getAttribute('maxlength'), 10);
    const update = () => { if (out) out.textContent = `${el.value.length} / ${max}`; };
    el.addEventListener('input', update);
    update();
  });

  /* ---------- Section forms ---------- */
  const dirtyForms = new Set();
  root.querySelectorAll('[data-ocs-form]').forEach((form) => {
    const label = form.dataset.ocsForm;
    const save = form.querySelector('button[type="submit"]');
    const reset = form.querySelector('[data-ocs-reset]');
    const state = form.querySelector('[data-ocs-state]');
    const setDirty = (on) => {
      if (on) dirtyForms.add(form); else dirtyForms.delete(form);
      save.disabled = !on;
      reset.disabled = !on;
      state.textContent = on ? 'Unsaved changes' : '';
      state.classList.toggle('is-dirty', on);
    };
    /* Saved values stay read-only until Edit is pressed. */
    const edit = document.createElement('button');
    edit.type = 'button';
    edit.className = 'ocs-btn';
    edit.textContent = 'Edit';
    const head = form.previousElementSibling;
    const text = document.createElement('div');
    text.append(...head.childNodes);
    head.classList.add('ocs-pane__head--edit');
    head.append(text, edit);
    const fields = [...form.querySelectorAll('input, select, textarea')];
    const lock = (on) => {
      form.classList.toggle('is-locked', on);
      fields.forEach((el) => {
        el.disabled = on;
        if (!el.placeholder && !el.dataset.ph) return;
        if (on) { el.dataset.ph = el.placeholder; el.placeholder = 'Not set'; } else el.placeholder = el.dataset.ph;
      });
      edit.hidden = !on;
    };
    edit.addEventListener('click', () => { lock(false); reset.disabled = false; (fields.find((el) => el.type !== 'file' && el.type !== 'color') || edit).focus(); });
    lock(true);
    form.addEventListener('input', () => { clearError(form); setDirty(true); });
    form.addEventListener('change', () => setDirty(true));
    reset.addEventListener('click', () => {
      form.reset();
      form.querySelectorAll('[data-ocs-preview]').forEach((box) => { box.innerHTML = box.dataset.original || ''; });
      form.querySelectorAll('[data-count], [data-ocs-hex], [data-ocs-split]').forEach((el) => el.dispatchEvent(new Event('input')));
      clearError(form);
      setDirty(false);
      lock(true);
    });
    form.querySelectorAll('[data-ocs-preview]').forEach((box) => { box.dataset.original = box.innerHTML; });

    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      clearError(form);
      const body = new FormData();
      form.querySelectorAll('[name]').forEach((el) => {
        if (el.type === 'checkbox') body.append(el.name, el.checked ? '1' : '0');
        else if (el.type === 'file') { if (el.files[0]) body.append(el.name, el.files[0]); }
        else body.append(el.name, el.value.trim());
      });
      save.disabled = true;
      save.textContent = 'Saving…';
      try {
        await post('/settings/', body);
        fields.forEach((el) => {  // Cancel must return to what was just saved, not to what the page loaded with
          if (el.type === 'checkbox') el.defaultChecked = el.checked;
          else if (el.tagName === 'SELECT') [...el.options].forEach((o) => { o.defaultSelected = o.selected; });
          else if (el.type !== 'file' && !el.matches('[data-ocs-slug-input]')) el.defaultValue = el.value;
        });
        setDirty(false);
        lock(true);
        form.querySelectorAll('[data-ocs-preview]').forEach((box) => { box.dataset.original = box.innerHTML; });
        form.querySelectorAll('input[type="file"]').forEach((el) => { el.value = ''; });
        toast(`${label} saved`);
        const name = form.querySelector('[name="name"]');
        if (name) { root.dataset.name = name.value.trim(); root.querySelectorAll('[data-ocs-name]').forEach((n) => { n.textContent = name.value.trim(); }); }
      } catch (err) {
        showError(form, err);
        save.disabled = false;
        toast(err.message, 'error');
      } finally {
        save.textContent = 'Save changes';
      }
    });
  });
  window.addEventListener('beforeunload', (e) => {
    if (dirtyForms.size) { e.preventDefault(); e.returnValue = ''; }
  });

  /* ---------- Image previews ---------- */
  root.querySelectorAll('input[type="file"]').forEach((input) => {
    input.addEventListener('change', () => {
      const file = input.files[0];
      const box = root.querySelector(`[data-ocs-preview="${input.name}"]`);
      if (!file || !box) return;
      const img = document.createElement('img');
      img.alt = '';
      img.src = URL.createObjectURL(file);
      box.replaceChildren(img);
      if (input.name === 'logo') root.querySelector('[data-ocs-crest]').replaceChildren(img.cloneNode());
    });
  });

  /* ---------- Brand colour ---------- */
  const picker = root.querySelector('[data-ocs-color]');
  const hex = root.querySelector('[data-ocs-hex]');
  if (picker && hex) {
    const apply = (v) => { if (/^#[0-9a-f]{6}$/i.test(v)) root.style.setProperty('--org', v); };
    picker.addEventListener('input', () => { hex.value = picker.value.toUpperCase(); apply(picker.value); hex.dispatchEvent(new Event('change', { bubbles: true })); });
    hex.addEventListener('input', () => { if (/^#[0-9a-f]{6}$/i.test(hex.value)) { picker.value = hex.value; apply(hex.value); } });
  }

  /* ---------- Prize share ---------- */
  const split = root.querySelector('[data-ocs-split]');
  if (split) {
    const org = root.querySelector('[data-ocs-org]');
    const team = root.querySelector('[data-ocs-team]');
    split.addEventListener('input', () => { org.textContent = `${split.value}%`; team.textContent = `${100 - split.value}%`; });
  }

  /* ---------- Copy address ---------- */
  root.querySelectorAll('[data-ocs-copy]').forEach((btn) => btn.addEventListener('click', async () => {
    try { await navigator.clipboard.writeText(btn.dataset.ocsCopy); toast('Address copied'); }
    catch (e) { toast('Copy failed', 'error'); }
  }));

  /* ---------- Page address ---------- */
  const slugBox = root.querySelector('[data-ocs-slug]');
  if (slugBox) {
    const input = slugBox.querySelector('[data-ocs-slug-input]');
    const btn = slugBox.querySelector('[data-ocs-slug-save]');
    const err = root.querySelector('[data-ocs-slug-err]');
    const current = SLUG;
    // Kept out of the Profile form's saved fields (no name attribute); it posts to its own endpoint.
    input.addEventListener('input', (e) => {
      e.stopPropagation();
      input.value = input.value.toLowerCase().replace(/[^a-z0-9-]/g, '-').replace(/-{2,}/g, '-');
      btn.disabled = !input.value || input.value === current;
      err.hidden = true;
      input.removeAttribute('aria-invalid');
    });
    input.addEventListener('change', (e) => e.stopPropagation());
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      try {
        const data = await post('/address/', { slug: input.value.replace(/^-+|-+$/g, '') });
        toast('Page address changed');
        dirtyForms.clear();
        location.href = data.settings_url + '#profile';
      } catch (e) {
        err.textContent = e.message;
        err.hidden = false;
        input.setAttribute('aria-invalid', 'true');
        btn.disabled = false;
      }
    });
  }

  /* ---------- Staff ---------- */
  const staff = root.querySelector('[data-ocs-staff]');
  if (staff) {
    staff.addEventListener('change', async (e) => {
      const select = e.target.closest('[data-ocs-role]');
      if (!select) return;
      const row = select.closest('[data-member]');
      const before = select.dataset.was || [...select.options].find((o) => o.defaultSelected)?.value;
      select.disabled = true;
      try {
        await post(`/members/${row.dataset.member}/role/`, { role: select.value });
        select.dataset.was = select.value;
        toast(`${row.dataset.username} is now ${select.selectedOptions[0].text.toLowerCase()}`);
      } catch (err) {
        select.value = before;
        toast(err.message, 'error');
      } finally {
        select.disabled = false;
      }
    });
    staff.addEventListener('click', async (e) => {
      const btn = e.target.closest('[data-ocs-remove]');
      if (!btn) return;
      const row = btn.closest('[data-member]');
      if (btn.dataset.armed !== '1') {
        // Second tap confirms; avoids a blocking browser dialog.
        btn.dataset.armed = '1';
        btn.textContent = 'Tap again to remove';
        setTimeout(() => { if (btn.isConnected) { btn.dataset.armed = ''; btn.textContent = 'Remove'; } }, 4000);
        return;
      }
      btn.disabled = true;
      try {
        await post(`/members/${row.dataset.member}/remove/`, {});
        toast(`${row.dataset.username} removed from staff`);
        row.remove();
      } catch (err) {
        btn.disabled = false;
        toast(err.message, 'error');
      }
    });
  }
  const add = root.querySelector('[data-ocs-add]');
  if (add) {
    add.addEventListener('submit', async (e) => {
      e.preventDefault();
      clearError(add);
      const username = add.elements.username.value.trim().replace(/^@/, '');
      if (!username) { showError(add, { message: 'Enter their OwnLobby username', field: 'username' }); return; }
      const btn = add.querySelector('button[type="submit"]');
      btn.disabled = true;
      try {
        await post('/members/add/', { username, role: add.elements.role.value });
        toast(`${username} added to staff`);
        location.hash = 'staff';
        location.reload();
      } catch (err) {
        showError(add, err);
        btn.disabled = false;
      }
    });
  }

  /* ---------- Verification ---------- */
  const verify = root.querySelector('[data-ocs-verify]');
  if (verify) {
    verify.addEventListener('submit', async (e) => {
      e.preventDefault();
      clearError(verify);
      const note = verify.elements.note.value.trim();
      if (note.length < 20) { showError(verify, { message: 'Tell us a little more (at least 20 characters)', field: 'note' }); return; }
      const btn = verify.querySelector('button[type="submit"]');
      btn.disabled = true;
      try {
        await post('/verification/', { note });
        toast('Verification requested');
        location.hash = 'verification';
        location.reload();
      } catch (err) {
        showError(verify, err);
        btn.disabled = false;
      }
    });
  }

  /* ---------- Danger zone ---------- */
  root.querySelectorAll('[data-ocs-danger]').forEach((form) => {
    const confirm = form.querySelector('[data-ocs-confirm]');
    const btn = form.querySelector('button[type="submit"]');
    if (!confirm || !btn) return;
    confirm.addEventListener('input', () => { btn.disabled = confirm.value.trim() !== root.dataset.name; });
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      clearError(form);
      if (btn.disabled) return;
      btn.disabled = true;
      const kind = form.dataset.ocsDanger;
      try {
        if (kind === 'transfer') {
          const data = await post('/transfer/', { membership_id: form.elements.membership_id.value, confirm_name: confirm.value.trim() });
          toast(`${data.new_owner} now owns the organization`);
          setTimeout(() => location.reload(), 900);
        } else {
          await post('/delete/', { confirm_name: confirm.value.trim() });
          dirtyForms.clear();
          location.href = '/orgs/';
        }
      } catch (err) {
        showError(form, err);
        btn.disabled = false;
      }
    });
  });
})();
