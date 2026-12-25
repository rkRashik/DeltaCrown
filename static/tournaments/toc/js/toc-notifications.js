/**
 * TOC Automatic messages: what players are told without the organizer doing anything.
 * Data: GET /api/toc/<slug>/notifications/, POST notifications/messages/<event>/, POST notifications/email/
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc, act } = TOC;
  const $ = (id) => document.getElementById(id);
  if (!$('view-notifications')) return;
  let data = null;

  function render(next) {
    data = next;
    $('notifications-list').innerHTML = [...new Set(data.messages.map((item) => item.group))].map((group) => `<section class="tc-panel"><div class="tc-panel__head"><h2>${group}</h2></div><div class="tc-rows tc-panel__list">
      ${data.messages.filter((item) => item.group === group).map((item) => `<div class="tc-row ${item.enabled ? '' : 'is-off'}">
        <button type="button" class="tc-row__main is-text" data-click="TOC.notifications.edit" data-click-args='["${item.event}"]'><strong>${esc(item.name)}</strong><p>${esc(item.text)}</p><small>${esc(item.who)}${item.is_edited ? ', your own text' : ''}</small></button>
        <input type="checkbox" class="toc-switch" role="switch" data-event="${item.event}" aria-label="${esc(item.name)}" ${item.enabled ? 'checked' : ''}></div>`).join('')}</div></section>`).join('');
    $('notifications-email').checked = data.email;
    $('notifications-discord').textContent = data.discord ? 'Connected' : 'Not connected';
    $('notifications-log').innerHTML = data.log.map((item) => `<div class="tc-row"><span class="tc-row__main"><strong>${esc(item.subject)}</strong><small>${item.recipient_count} ${item.recipient_count === 1 ? 'person' : 'people'}, ${TOC.ago(item.sent_at)}</small></span></div>`).join('') || TOC.empty('bell', 'Nothing sent yet');
    TOC.icons();
  }
  async function refresh() {
    try {
      render(await api.get('notifications/'));
    } catch (e) {
      if (!data) TOC.failed($('notifications-list'), e);
    }
  }
  async function change(request, done) {
    const result = await act(request, done);
    if (result) render(result); else await refresh();
    return result;
  }

  function edit(event) {
    const item = data.messages.find((message) => message.event === event);
    TOC.drawer.open(item.name, `<form id="notification-form" class="tc-form" data-submit-action="TOC.notifications.save" data-submit-args='["${event}"]'>
      <p class="tc-hint">Goes to: ${esc(item.who.toLowerCase())}. Write {tournament_name} where the event name should be.</p>
      ${item.has_title ? `<div class="tc-field"><label for="notification-title">Title</label><input id="notification-title" name="title" class="tc-input" required maxlength="120" value="${esc(item.title)}"></div>` : ''}
      <div class="tc-field"><label for="notification-text">Message</label><textarea id="notification-text" name="text" class="tc-input" rows="5" required maxlength="500">${esc(item.text)}</textarea></div></form>`,
    `<div class="tc-row__actions">${item.is_edited ? `<button type="button" class="tc-btn mr-auto" data-click="TOC.notifications.reset" data-click-args='["${event}"]'>Use the original text</button>` : ''}<button type="submit" form="notification-form" class="tc-btn tc-btn-primary">Save</button></div>`);
  }
  async function save(event) {
    const form = $('notification-form').elements;
    if (await change(api.post(`notifications/messages/${event}/`, { title: form.title?.value || '', text: form.text.value }), 'Text saved.')) TOC.drawer.close();
  }
  async function reset(event) {
    if (await change(api.post(`notifications/messages/${event}/`, { text: '' }), 'The original text is back.')) TOC.drawer.close();
  }

  $('notifications-list').addEventListener('change', ({ target }) => {
    if (!target.dataset.event) return;
    target.disabled = true;
    change(api.post(`notifications/messages/${target.dataset.event}/`, { enabled: target.checked }), target.checked ? 'Switched on.' : 'Switched off.');
  });
  $('notifications-email').addEventListener('change', ({ target }) => change(api.post('notifications/email/', { enabled: target.checked }), target.checked ? 'Messages are emailed too.' : 'Emails are off.'));

  TOC.notifications = { refresh, edit, save, reset };
  TOC.screen('notifications', refresh, 0);
})();
