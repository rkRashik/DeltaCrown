/**
 * TOC Settings: one short form per topic. Each form sends only what changed.
 * Data: settings/, settings/{payment-methods,map-pool,upload,…}/, staff/ and roles/.
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc, act } = TOC;
  const $ = (id) => document.getElementById(id);
  const view = $('view-settings');
  if (!view) return;

  const body = $('settings-body');
  const forms = [...body.querySelectorAll('form[data-settings]')];
  const phone = matchMedia('(max-width: 860px)');
  let settings = null;
  let version = null;
  let methods = [];
  let maps = [];
  let staff = [];
  let roles = [];
  let editor;

  /* ── Sections ─────────────────────────────────────────────── */

  function open(section) {
    if (!section && !phone.matches) section = 'general';
    view.dataset.open = section;
    body.querySelectorAll('[data-panel]').forEach((panel) => { panel.hidden = panel.dataset.panel !== section; });
    $('settings-nav').querySelectorAll('button').forEach((button) => button.toggleAttribute('aria-current', button.dataset.section === section));
    if (phone.matches) scrollTo(0, 0);
    if (section === 'staff') loadStaff();
  }

  /* ── Forms ────────────────────────────────────────────────── */

  const fields = (form) => [...form.elements].filter((input) => input.name);
  const read = (input) => (input.type === 'checkbox' ? input.checked : input.value);
  const changes = (form) => Object.fromEntries(fields(form).filter((input) => read(input) !== settings[input.name]).map((input) => [input.name, read(input)]));

  /** Show a field only when another one has the right value: data-when="mode=lan,hybrid". */
  function reveal(form) {
    form.querySelectorAll('[data-when]').forEach((box) => {
      const [name, wanted] = box.dataset.when.split('=');
      const input = form.elements[name];
      box.hidden = !wanted.split(',').includes(input.type === 'checkbox' ? (input.checked ? 'on' : '') : input.value);
    });
  }
  function mark(form) {
    const dirty = Object.keys(changes(form)).length > 0;
    form.querySelector('[data-state]').textContent = dirty ? 'Not saved yet' : '';
    form.toggleAttribute('data-dirty', dirty);
    const panel = form.closest('[data-panel]');
    $('settings-nav').querySelector(`[data-section="${panel.dataset.panel}"]`).toggleAttribute('data-dirty', panel.matches('[data-dirty]') || !!panel.querySelector('[data-dirty]'));
  }
  /** Nothing was ever written here, so there is nothing to protect. */
  const isEmpty = (form) => !fields(form).some((input) => input.type === 'checkbox' || input.tagName === 'SELECT' || input.value);
  function clearErrors(form) {
    form.querySelectorAll('.tc-error').forEach((note) => note.remove());
    form.querySelectorAll('[aria-invalid]').forEach((input) => input.removeAttribute('aria-invalid'));
  }
  function showErrors(form, errors) {
    const wrong = Object.entries(errors).map(([name, messages]) => {
      const input = form.elements[name];
      if (!input) return null;
      input.setAttribute('aria-invalid', 'true');
      (input.closest('.tc-field') || input.closest('.tc-option')).insertAdjacentHTML('beforeend', `<p class="tc-error" role="alert">${esc(messages[0])}</p>`);
      return input;
    }).filter(Boolean);
    wrong[0]?.focus();
  }

  function fill(form) {
    fields(form).forEach((input) => {
      const value = settings[input.name];
      if (input.type === 'checkbox') input.checked = value;
      else {
        if (input.tagName === 'SELECT' && value && ![...input.options].some((option) => option.value === value)) input.add(new Option(value, value));
        input.value = value;
      }
      // What the browser really holds, so a value it rewrites does not look like a change.
      settings[input.name] = read(input);
    });
    clearErrors(form);
    reveal(form);
    mark(form);
  }

  function take(data) {
    version = data._meta.settings_version;
    const { basic, media, format, dates, venue, fees, social, waitlist, seo, play } = data;
    settings = { ...basic, ...media, ...format, ...venue, ...fees, ...social, ...waitlist, ...seo, ...play, timezone_name: dates.timezone_name };
    ['registration_start', 'registration_end', 'tournament_start', 'tournament_end'].forEach((name) => { settings[name] = (dates[name] || '').slice(0, 16); });
    editor ||= window.TournamentRichText.mount($('set-description'), $('set-description-editor'), $('set-description-toolbar'), 'Event description');
    forms.forEach(fill);
    editor.setData(settings.description, data.rich_text_html.description);
    settings.description = $('set-description').value;
    forms.forEach((form) => TOC.lock(form, isEmpty(form)));

    const { elements } = $('set-format').form;
    elements.format.disabled = format.format_locked;
    $('settings-format-lock').hidden = !format.format_locked;
    elements.participation_type.disabled = format.participation_locked;
    $('settings-type-lock').hidden = !format.participation_locked;
    elements.require_game_passport.disabled = format.passport_policy_locked || !format.passport_optional_supported;
    $('settings-passport').querySelector('small').textContent = format.passport_policy_locked ? 'Fixed, because sign-up has opened' : format.passport_optional_supported ? 'Players connect their game ID before they sign up' : 'Always needed in team events';
    $('settings-points').hidden = !['group_playoff', 'round_robin'].includes(format.format);
    renderPictures();
  }

  async function save(event) {
    const form = event.target.closest('form');
    const body = changes(form);
    clearErrors(form);
    if (!Object.keys(body).length) return TOC.lock(form);
    try {
      const result = await api.put('settings/', { ...body, settings_version: version });
      Object.assign(settings, body);
      version = result.settings_version || result._meta?.settings_version || null;
      mark(form);
      TOC.lock(form);
      TOC.toast('Saved.', 'success');
      if ('format' in body) $('settings-points').hidden = !['group_playoff', 'round_robin'].includes(body.format);
    } catch (e) {
      const error = e.payload?.error;
      showErrors(form, error?.fields || {});
      TOC.toast(error?.type === 'conflict' ? 'Someone else changed the settings. Reload the page, then make your change again.' : error?.fields && Object.keys(error.fields).length ? Object.values(error.fields)[0][0] : e.message, 'error');
    }
  }

  /* ── Pictures ─────────────────────────────────────────────── */

  function renderPictures() {
    $('settings-pictures').innerHTML = [['banner_image', 'Banner', 'Wide picture at the top of the event page'], ['thumbnail_image', 'Card picture', 'Used in lists and shared links']].map(([key, label, hint]) => `<figure class="tc-picture is-${key}">
      <div>${settings[key] ? `<img src="${esc(TOC.safeUrl(settings[key]))}" alt="${label}">` : '<i data-lucide="image" aria-hidden="true"></i>'}</div>
      <figcaption><strong>${label}</strong><small>${hint}</small><span><label class="tc-btn is-sm">${settings[key] ? 'Replace' : 'Add'}<input type="file" class="sr-only" accept="image/jpeg,image/png,image/webp,image/gif" data-picture="${key}"></label>
        ${settings[key] ? `<button type="button" class="tc-btn is-sm is-quiet" data-click="TOC.settings.removePicture" data-click-args='["${key}"]'>Remove</button>` : ''}</span></figcaption></figure>`).join('');
    TOC.icons();
  }
  async function addPicture(input) {
    const upload = new FormData();
    upload.append('field', input.dataset.picture);
    upload.append('file', input.files[0]);
    input.parentElement.setAttribute('aria-busy', 'true');
    const result = await act(api.post('settings/upload/', upload), 'Picture saved.');
    if (result) settings[result.field] = result.url;
    renderPictures();
  }
  async function removePicture(key) {
    if (!(await TOC.ask({ title: 'Remove this picture?', confirmText: 'Remove' }))) return;
    if (await act(api.put('settings/', { [`clear_${key}`]: true }), 'Picture removed.')) { settings[key] = ''; renderPictures(); }
  }

  /* ── Payment methods ──────────────────────────────────────── */

  const METHODS = { bkash: 'bKash', nagad: 'Nagad', rocket: 'Rocket', bank_transfer: 'Bank transfer', deltacoin: 'OwnLobby coins' };
  const field = (name, label, value = '', extra = '') => `<div class="tc-field"><label for="pay-${name}">${label}</label><input id="pay-${name}" name="${name}" class="tc-input" value="${esc(value ?? '')}" ${extra}></div>`;
  const note = (name, value, start = 'Send the entry fee to this account, then paste the transaction ID.') => `<div class="tc-field"><label for="pay-note">What players should do</label><textarea id="pay-note" name="${name}" class="tc-input" rows="3" required>${esc(value || start)}</textarea></div>`;
  const needsId = (name, on) => `<label class="tc-option"><span><strong>Ask for the transaction ID</strong></span><input type="checkbox" name="${name}" class="toc-switch" role="switch" ${on === false ? '' : 'checked'}></label>`;

  function methodFields(kind, saved = {}) {
    if (kind === 'deltacoin') return `<p class="tc-hint">Coins are taken from the player's wallet by themselves. There is nothing to check.</p>${note('deltacoin_instructions', saved.deltacoin_instructions, 'The entry fee is taken from your wallet when you sign up.')}`;
    if (kind === 'bank_transfer') {
      return `<div class="tc-form-row">${field('bank_name', 'Bank', saved.bank_name, 'required')}${field('bank_branch', 'Branch', saved.bank_branch)}</div>
        ${field('bank_account_name', 'Account name', saved.bank_account_name, 'required')}${field('bank_account_number', 'Account number', saved.bank_account_number, 'required')}
        <div class="tc-form-row">${field('bank_routing_number', 'Routing number', saved.bank_routing_number)}${field('bank_swift_code', 'SWIFT code', saved.bank_swift_code)}</div>
        ${note('bank_instructions', saved.bank_instructions)}${needsId('bank_reference_required', saved.bank_reference_required)}`;
    }
    const get = (key) => saved[`${kind}_${key}`];
    return `${field(`${kind}_account_number`, `${METHODS[kind]} number`, get('account_number'), 'required inputmode="tel" maxlength="20" placeholder="01XXXXXXXXX"')}
      <div class="tc-form-row">${field(`${kind}_account_name`, 'Name on the account', get('account_name'))}
        <div class="tc-field"><label for="pay-type">Account type</label><select id="pay-type" name="${kind}_account_type" class="tc-input">${[['personal', 'Personal'], ['merchant', 'Merchant'], ['agent', 'Agent']].map(([value, label]) => `<option value="${value}" ${get('account_type') === value ? 'selected' : ''}>${label}</option>`).join('')}</select></div></div>
      ${note(`${kind}_instructions`, get('instructions'))}${needsId(`${kind}_reference_required`, get('reference_required'))}`;
  }

  function renderMethods() {
    $('settings-methods').innerHTML = methods.length ? methods.map((item) => `<div class="tc-row"><div class="tc-row__main"><strong>${METHODS[item.method]}</strong><small>${esc(item.method === 'deltacoin' ? 'Paid from the wallet' : item.account_number || 'No number yet')}</small></div>
      <div class="tc-row__actions"><button type="button" class="tc-btn is-sm" data-click="TOC.settings.editMethod" data-click-args="[${item.id}]">Edit</button><label class="tc-check-label"><span class="sr-only">${METHODS[item.method]} is on</span><input type="checkbox" class="toc-switch" role="switch" data-method="${item.id}" ${item.is_enabled ? 'checked' : ''}></label></div></div>`).join('')
      : TOC.empty('wallet', 'No way to pay yet', 'Add a number or account, so players know where to send the entry fee.');
    $('settings-add-method').hidden = methods.length >= Object.keys(METHODS).length;
    TOC.icons();
  }
  const loadMethods = async () => { methods = await api.get('settings/payment-methods/'); renderMethods(); };

  function editMethod(id) {
    const saved = methods.find((item) => item.id === id);
    const free = Object.keys(METHODS).filter((kind) => !methods.some((item) => item.method === kind));
    const kind = saved?.method || free[0];
    TOC.drawer.open(saved ? METHODS[kind] : 'Add a way to pay', `<form id="settings-method" class="tc-form" data-submit-action="TOC.settings.saveMethod" data-submit-args="[${saved?.id || 0}]">
      ${saved ? '' : `<div class="tc-field"><label for="pay-kind">Paid with</label><select id="pay-kind" class="tc-input">${free.map((item) => `<option value="${item}">${METHODS[item]}</option>`).join('')}</select></div>`}
      <div id="settings-method-fields" class="tc-form">${methodFields(kind, saved)}</div></form>`,
    `${saved ? `<button type="button" class="tc-btn is-danger" data-click="TOC.settings.removeMethod" data-click-args="[${saved.id}]">Remove</button>` : ''}<button type="submit" form="settings-method" class="tc-btn tc-btn-primary">Save</button>`);
    $('pay-kind')?.addEventListener('change', (event) => { $('settings-method-fields').innerHTML = methodFields(event.target.value); });
  }
  async function saveMethod(id) {
    const form = $('settings-method');
    const values = Object.fromEntries(fields(form).map((input) => [input.name, typeof read(input) === 'string' ? read(input).trim() : read(input)]));
    const request = id ? api.put(`settings/payment-methods/${id}/`, values) : api.post('settings/payment-methods/', { method: $('pay-kind').value, ...values });
    if (await act(request, 'Saved. Players see it when they pay.')) { TOC.drawer.close(); await loadMethods(); }
  }
  async function removeMethod(id) {
    if (!(await TOC.ask({ title: 'Remove this way to pay?', message: 'New players cannot choose it. Payments that were already sent stay.', confirmText: 'Remove' }))) return;
    if (await act(api.delete(`settings/payment-methods/${id}/`), 'Removed.')) { TOC.drawer.close(); await loadMethods(); }
  }
  async function toggleMethod(input) {
    const id = Number(input.dataset.method);
    if (await act(api.put(`settings/payment-methods/${id}/`, { is_enabled: input.checked }), input.checked ? 'Players can use it.' : 'Players cannot choose it now.')) methods.find((item) => item.id === id).is_enabled = input.checked;
    else input.checked = !input.checked;
  }
  const saveNote = async () => { if (await act(api.put('settings/payment-verification-note/', { note: $('set-note').value.trim() }), 'Message saved.')) TOC.lock($('settings-pay-note')); };

  /* ── Maps ─────────────────────────────────────────────────── */

  function renderMaps() {
    $('settings-maps-card').hidden = !maps.length;
    $('settings-maps').innerHTML = maps.map((map) => `<label class="tc-option"><span><strong>${esc(map.map_name)}</strong>${map.can_delete ? '<small>Added by you</small>' : ''}</span>
      <span class="tc-row__actions">${map.can_delete ? `<button type="button" class="tc-icon-btn" aria-label="Remove ${esc(map.map_name)}" data-click="TOC.settings.removeMap" data-click-args='["${esc(map.id)}"]'><i data-lucide="trash-2" aria-hidden="true"></i></button>` : ''}<input type="checkbox" class="toc-switch" role="switch" data-map="${esc(map.id)}" ${map.is_active ? 'checked' : ''}></span></label>`).join('');
    TOC.icons();
  }
  const loadMaps = async () => { maps = await api.get('settings/map-pool/'); renderMaps(); };
  async function toggleMap(input) {
    if (await act(api.post('settings/map-pool/toggle/', { map_id: input.dataset.map, is_active: input.checked }))) await loadMaps();
    else input.checked = !input.checked;
  }
  async function addMap() {
    const name = await TOC.ask({ title: 'Add a map', confirmText: 'Add', danger: false, input: { label: 'Map name' } });
    if (name && await act(api.post('settings/map-pool/', { map_name: name.trim() }), 'Map added.')) await loadMaps();
  }
  async function removeMap(id) {
    if (await TOC.ask({ title: 'Remove this map?', confirmText: 'Remove' }) && await act(api.delete(`settings/map-pool/${id}/`), 'Map removed.')) await loadMaps();
  }

  /* ── Discord ──────────────────────────────────────────────── */

  function testDiscord() {
    const url = $('set-hook').value.trim();
    if (!url) return TOC.toast('Paste the webhook link first.', 'error');
    return act(api.post('settings/discord-webhook-test/', { webhook_url: url }), 'Test message sent. Look in your Discord channel.');
  }

  /* ── Staff ────────────────────────────────────────────────── */

  const CAN = { full_access: 'Everything', edit_settings: 'Change settings', manage_registrations: 'Players and check-in', approve_payments: 'Payments', manage_brackets: 'Bracket, schedule and scores', resolve_disputes: 'Disputes', make_announcements: 'Messages', manage_media: 'Videos and pictures', can_referee_matches: 'Match rooms', view_all: 'See the overview' };
  function describe(role) {
    const caps = role.capabilities || {};
    const names = (caps.full_access ? ['full_access'] : Object.keys(CAN).filter((key) => caps[key])).map((key) => CAN[key]);
    return names.length > 1 && caps.view_all ? names.slice(0, -1).join(', ') : names.join(', ');
  }
  const roleSelect = (selected, extra) => `<select class="tc-input is-auto" ${extra}>${roles.map((role) => `<option value="${role.id}" ${role.id === selected ? 'selected' : ''}>${esc(role.name)}</option>`).join('')}</select>`;

  function renderStaff() {
    $('settings-staff').innerHTML = staff.map((person) => `<div class="tc-row">${TOC.face(person.display_name || person.username)}<div class="tc-row__main"><strong>${esc(person.display_name || person.username)}</strong><small>@${esc(person.username)}</small></div>
      <div class="tc-row__actions">${person.is_owner ? '<span class="tc-badge">Organizer</span>' : `${roleSelect(person.role_id, `aria-label="Role of ${esc(person.username)}" data-staff="${person.user_id}"`)}<button type="button" class="tc-icon-btn" aria-label="Remove ${esc(person.username)}" data-click="TOC.settings.removeStaff" data-click-args="[${person.id}]"><i data-lucide="trash-2" aria-hidden="true"></i></button>`}</div></div>`).join('')
      + (staff.length > 1 ? '' : '<p class="tc-hint tc-pad">You run this event alone. Add someone to share the work.</p>');
    $('settings-roles').innerHTML = roles.map((role) => `<div class="tc-row"><div class="tc-row__main is-text"><strong>${esc(role.name)}</strong><small>${esc(describe(role))}</small></div></div>`).join('');
    TOC.icons();
  }
  async function loadStaff() {
    try {
      [staff, roles] = await Promise.all([api.get('staff/'), api.get('roles/')]);
      renderStaff();
    } catch (e) { TOC.failed($('settings-staff'), e); }
  }
  async function addStaff() {
    if (!roles.length) await loadStaff();
    if (!roles.length) return;
    TOC.drawer.open('Add staff', `<div class="tc-form"><div class="tc-field"><label for="staff-role">Role</label>${roleSelect(null, 'id="staff-role"')}<p id="staff-role-help" class="tc-hint"></p></div>
      <div class="tc-field"><label for="staff-find">Find the person</label><input id="staff-find" type="search" class="tc-input" placeholder="Their OwnLobby username" autocomplete="off"></div><div id="staff-found" class="tc-rows"></div></div>`);
    const role = $('staff-role');
    const help = () => { $('staff-role-help').textContent = `Can use: ${describe(roles.find((item) => item.id === Number(role.value)))}`; };
    role.addEventListener('change', help);
    help();
    let timer;
    $('staff-find').addEventListener('input', (event) => {
      clearTimeout(timer);
      const query = event.target.value.trim();
      timer = setTimeout(async () => {
        const found = query.length < 2 ? [] : await api.get(`users/search/?q=${encodeURIComponent(query)}`).catch(() => []);
        if ($('staff-find')?.value.trim() !== query) return;
        $('staff-found').innerHTML = found.map((user) => `<button type="button" class="tc-row" data-click="TOC.settings.assignStaff" data-click-args="[${user.id}]">${TOC.face(user.username)}<span class="tc-row__main"><strong>${esc(user.username)}</strong></span><span class="tc-badge">Add</span></button>`).join('') || (query.length < 2 ? '' : TOC.empty('user-x', 'Nobody found', 'Check the spelling of the username.'));
        TOC.icons();
      }, 300);
    });
  }
  async function assignStaff(userId) {
    if (await act(api.post('staff/', { user_id: userId, role_id: Number($('staff-role').value) }), 'Added. They can open this workspace now.')) { TOC.drawer.close(); await loadStaff(); }
  }
  async function changeRole(select) {
    if (!(await act(api.post('staff/', { user_id: Number(select.dataset.staff), role_id: Number(select.value) }), 'Role changed.'))) await loadStaff();
  }
  async function removeStaff(id) {
    if (await TOC.ask({ title: 'Remove this person from your staff?', message: 'They cannot open this workspace any more.', confirmText: 'Remove' }) && await act(api.delete(`staff/${id}/`), 'Removed.')) await loadStaff();
  }

  /* ── Copy, archive, delete ────────────────────────────────── */

  async function copyEvent() {
    const name = await TOC.ask({ title: 'Copy this event', message: 'You get a new draft with the same settings.', confirmText: 'Copy', danger: false, input: { label: 'Name of the new event', value: `${settings.name} (copy)` } });
    const made = name && await act(api.post('settings/clone/', { name: name.trim() }), 'Copied. Opening the new draft.');
    if (made) location.assign(location.pathname.replace(TOC.slug, made.slug));
  }
  async function archive() {
    if (await TOC.ask({ title: 'Archive this event?', message: 'It cannot be opened again. You can copy it later to make a new one.', confirmText: 'Archive' }) && await act(api.post('settings/danger/archive/', {}), 'Archived.')) location.reload();
  }
  async function remove() {
    const typed = await TOC.ask({ title: 'Delete this event?', message: 'Players, matches, results and videos of this event are gone for good.', confirmText: 'Delete for good', input: { label: `Type ${TOC.slug} to confirm` } });
    if (typed && await act(api.post('settings/danger/delete/', { confirm_slug: typed.trim() }), 'Event deleted.')) location.assign('/tournaments/');
  }

  /* ── Load ─────────────────────────────────────────────────── */

  async function refresh() {
    if (forms.some((form) => form.hasAttribute('data-dirty'))) return;
    try {
      const [data, note] = await Promise.all([api.get('settings/'), api.get('settings/payment-verification-note/'), loadMethods(), loadMaps()]);
      take(data);
      $('set-note').value = note.note;
      TOC.lock($('settings-pay-note'), !note.note);
      $('settings-loading').hidden = true;
      open(view.dataset.open);
    } catch (e) {
      if (!settings) TOC.failed($('settings-loading'), e);
    }
  }

  $('settings-nav').addEventListener('click', (event) => { const button = event.target.closest('button'); if (button) open(button.dataset.section); });
  forms.forEach((form) => ['input', 'change'].forEach((type) => form.addEventListener(type, () => { if (settings) { reveal(form); mark(form); } })));
  body.addEventListener('change', ({ target }) => {
    if (target.dataset.picture && target.files[0]) addPicture(target);
    else if (target.dataset.method) toggleMethod(target);
    else if (target.dataset.map) toggleMap(target);
    else if (target.dataset.staff) changeRole(target);
  });
  forms.forEach((form) => form.addEventListener('toc:cancel', () => clearErrors(form)));
  addEventListener('beforeunload', (event) => { if (forms.some((form) => form.hasAttribute('data-dirty'))) event.preventDefault(); });

  TOC.settings = { refresh, open, save, removePicture, editMethod, saveMethod, removeMethod, saveNote, addMap, removeMap, testDiscord, addStaff, assignStaff, removeStaff, copyEvent, archive, remove };
  TOC.screen('settings', refresh, 0);
})();
