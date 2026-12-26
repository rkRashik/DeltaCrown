/* Create organization (/orgs/create/): one form, posted to /api/vnext/organizations/create/. */
(() => {
  'use strict';
  const root = document.getElementById('oc-create');
  const form = document.getElementById('oc-form');
  if (!form) return;
  const API = '/api/vnext/organizations/';
  const f = form.elements;
  const out = (k) => root.querySelector(`[data-oc="${k}"]`);
  let ownSlug = false;

  const slugify = (v) => v.toLowerCase().normalize('NFKD').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 50).replace(/-+$/, '');

  function setError(name, message) {
    const box = document.getElementById(`e-${name}`);
    if (!box) return false;
    box.textContent = message || '';
    box.hidden = !message;
    if (message) f[name].setAttribute('aria-invalid', 'true'); else f[name].removeAttribute('aria-invalid');
    return true;
  }

  function preview() {
    const name = f.name.value.trim();
    const tag = f.tag.value.trim().toUpperCase();
    out('name').textContent = name || 'Your organization';
    out('tag').textContent = tag;
    out('tag').hidden = !tag;
    const mark = out('mark');
    if (mark) mark.textContent = (tag || name || '?').slice(0, 3).toUpperCase();
    out('type').textContent = f.organization_type.selectedOptions[0].text;
    out('place').textContent = [f.hq_city.value.trim(), f.region_code.selectedOptions[0].text].filter(Boolean).join(', ');
  }

  form.addEventListener('input', (e) => {
    if (e.target === f.slug) {
      ownSlug = !!f.slug.value;
      f.slug.value = f.slug.value.toLowerCase().replace(/[^a-z0-9-]/g, '-').replace(/-{2,}/g, '-');
    }
    if (e.target === f.name && !ownSlug) { f.slug.value = slugify(f.name.value); setError('slug', ''); }
    if (e.target.name) setError(e.target.name, '');
    form.querySelector('[data-oc-err]').hidden = true;
    preview();
  });

  /* Say a name or address is taken as soon as the field is left, not after the whole form is filled. */
  async function check(name) {
    const value = f[name].value.trim();
    if (!value) return;
    try {
      const r = await fetch(`${API}validate-${name}/?${name}=${encodeURIComponent(value)}`, { credentials: 'same-origin' });
      const d = await r.json();
      if (f[name].value.trim() === value && !d.ok) setError(name, d.field_errors && d.field_errors[name]);
    } catch (err) { /* the server checks again on submit */ }
  }
  f.name.addEventListener('change', () => { check('name'); if (!ownSlug) check('slug'); });
  f.slug.addEventListener('change', () => check('slug'));

  f.logo.addEventListener('change', () => {
    const file = f.logo.files[0];
    if (!file) return;
    const url = URL.createObjectURL(file);
    root.querySelectorAll('[data-oc-crest]').forEach((box) => {
      const img = document.createElement('img');
      img.alt = '';
      img.src = url;
      box.replaceChildren(img);
    });
    setError('logo', '');
  });

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const btn = form.querySelector('[type="submit"]');
    if (f.name.value.trim().length < 3) { setError('name', 'Enter a name with at least 3 characters'); f.name.focus(); return; }
    if (!f.slug.value) { setError('slug', 'Type an address using English letters or numbers'); f.slug.focus(); return; }
    btn.disabled = true;
    btn.textContent = 'Creating…';
    try {
      const body = new FormData(form);
      if (!f.logo.files[0]) body.delete('logo');
      const r = await fetch(`${API}create/`, { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRFToken': root.dataset.csrf }, body });
      const d = await r.json().catch(() => ({}));
      if (r.ok) { location.href = d.organization_url; return; }
      // The form checker answers {field: [message]}; the service answers {field: "name"} plus one message.
      const details = d.details || {};
      const field = typeof details.field === 'string' ? details.field : Object.keys(details).find((k) => f[k] && Array.isArray(details[k]));
      const message = (field && Array.isArray(details[field]) && details[field][0]) || d.safe_message || d.message || 'Something went wrong. Try again.';
      if (!field || !setError(field, message)) {
        const box = form.querySelector('[data-oc-err]');
        box.textContent = message;
        box.hidden = false;
      } else f[field].focus();
    } catch (err) {
      const box = form.querySelector('[data-oc-err]');
      box.textContent = 'No connection. Check your internet and try again.';
      box.hidden = false;
    }
    btn.disabled = false;
    btn.textContent = 'Create organization';
  });

  preview();
})();
