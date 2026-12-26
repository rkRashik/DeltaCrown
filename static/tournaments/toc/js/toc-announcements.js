/**
 * TOC Announcements: post news on the event page and notify the right people about it.
 * Data: GET|POST /api/toc/<slug>/announcements/, PUT|DELETE announcements/<id>/
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc, act } = TOC;
  const $ = (id) => document.getElementById(id);
  if (!$('view-announcements')) return;

  const READY = {
    'Matches start soon': 'Matches are about to begin. Open your match room and be ready.',
    'Check-in reminder': 'Check-in is open. Check in before it closes to keep your place.',
    'The schedule changed': 'Match times have changed. Please look at your new times.',
    'The bracket is out': 'The bracket is live. See who you play next.',
    'Live group draw': 'The live group draw starts at [time]. Watch it here: [link]',
    'We are live': 'The stream is on. Watch here: [link]',
    'The next round is ready': 'Your next match is ready. Play it and report the result on time.',
    'Results are final': 'All results are final. Thank you for playing!',
  };
  const WHO = [
    ['all', 'Everyone who signed up', 'Also people waiting for approval'],
    ['registered', 'Confirmed players', 'Only those who have a place'],
    ['checked_in', 'Checked-in players', 'Only those who are here'],
    ['', 'Nobody', 'Just post it on the event page'],
    ['staff', 'Staff only', 'Private. It is not posted on the event page'],
  ];
  let posts = null;

  function render(data) {
    posts = data.announcements;
    const button = (action, item, icon, label, tone = '') => `<button type="button" class="tc-icon-btn ${tone}" title="${label}" aria-label="${label}" data-click="TOC.announcements.${action}" data-click-args="[${item.id}]"><i data-lucide="${icon}" aria-hidden="true"></i></button>`;
    $('announcements-list').innerHTML = posts.map((item) => `<article class="tc-row is-wide">
        <span class="tc-row__icon ${item.is_important ? 'is-warn' : ''}"><i data-lucide="${item.is_important ? 'siren' : 'megaphone'}" aria-hidden="true"></i></span>
        <div class="tc-row__main is-text"><strong>${esc(item.title)}</strong><p>${esc(item.message)}</p><small>${esc([item.author, TOC.ago(item.created_at)].join(', '))}</small></div>
        <span class="tc-row__badges">${item.is_pinned ? '<span class="tc-badge is-gold">Pinned</span>' : ''}${item.is_important ? '<span class="tc-badge is-warn">Important</span>' : ''}</span>
        <span class="tc-row__actions" data-cap-require="make_announcements">${button('pin', item, item.is_pinned ? 'pin-off' : 'pin', item.is_pinned ? 'Unpin' : 'Pin to the top')}${button('compose', item, 'pencil', 'Edit')}${button('remove', item, 'trash-2', 'Delete', 'is-danger')}</span></article>`).join('')
      || TOC.empty('megaphone', 'You have not posted anything yet', 'News shows up on the event page and can also notify players.');
    $('announcements-auto').hidden = !data.lifecycle.length;
    $('announcements-auto-list').innerHTML = data.lifecycle.map((item) => `<div class="tc-row"><span class="tc-row__icon"><i data-lucide="${esc(item.icon)}" aria-hidden="true"></i></span>
        <div class="tc-row__main is-text"><strong>${esc(item.title)}</strong><p>${esc(item.message)}</p></div>${item.created_at ? `<small>${TOC.ago(item.created_at)}</small>` : ''}</div>`).join('');
    TOC.icons();
  }
  async function refresh() {
    try {
      render(await api.get('announcements/'));
    } catch (e) {
      if (!posts) TOC.failed($('announcements-list'), e);
    }
  }

  function compose(id) {
    const post = posts?.find((item) => item.id === id);
    const check = (name, title, text) => `<label class="tc-option"><span><strong>${title}</strong><small>${text}</small></span><input name="${name}" type="checkbox" class="toc-switch" role="switch" ${post?.[name] ? 'checked' : ''}></label>`;
    TOC.drawer.open(post ? 'Edit post' : 'New message', `<form id="announcement-form" class="tc-form" data-submit-action="TOC.announcements.save" data-submit-args="[${post ? id : ''}]">
      ${post ? '' : `<div class="tc-field"><label for="announcement-ready">Start from a ready text (optional)</label><select id="announcement-ready" class="tc-input"><option value="">Write my own</option>${Object.keys(READY).map((title) => `<option>${title}</option>`).join('')}</select></div>`}
      <div class="tc-field"><label for="announcement-title">Title</label><input id="announcement-title" name="title" class="tc-input" required maxlength="200" value="${esc(post?.title || '')}"></div>
      <div class="tc-field"><label for="announcement-message">Message</label><textarea id="announcement-message" name="message" class="tc-input" rows="5">${esc(post?.message || '')}</textarea></div>
      ${post ? '' : `<fieldset class="tc-field"><legend>Who gets a notification</legend>${WHO.map(([value, title, text], index) => `<label class="toc-stage-choice"><input type="radio" name="notify" value="${value}" ${index ? '' : 'checked'}><span><strong>${title}</strong><small>${text}</small></span></label>`).join('')}</fieldset>`}
      ${check('is_important', 'Important', 'It stands out on the event page')}
      ${check('is_pinned', 'Pin to the top', 'It stays first until you unpin it')}</form>`,
    `<div class="tc-row__actions"><button type="submit" form="announcement-form" class="tc-btn tc-btn-primary">${post ? 'Save' : 'Send'}</button></div>`);
    $('announcement-ready')?.addEventListener('change', ({ target }) => {
      if (!target.value) return;
      $('announcement-title').value = target.value;
      $('announcement-message').value = READY[target.value];
    });
  }

  async function save(id) {
    const form = $('announcement-form').elements;
    const body = { title: form.title.value, message: form.message.value, is_important: form.is_important.checked, is_pinned: form.is_pinned.checked };
    if (/\[(time|link)\]/.test(body.message)) return TOC.toast('Fill in the [time] or [link] first.', 'warning');
    if (!id) body.notify = form.notify.value;
    const saved = await act(id ? api.put(`announcements/${id}/`, body) : api.post('announcements/', body), (result) => {
      if (id) return 'Saved.';
      if (!body.notify) return 'Posted.';
      return result.notified ? `Sent to ${result.notified} ${result.notified === 1 ? 'person' : 'people'}.` : 'Posted. There was nobody to notify yet.';
    });
    if (!saved) return;
    TOC.drawer.close();
    await refresh();
  }
  async function pin(id) {
    const post = posts.find((item) => item.id === id);
    if (await act(api.put(`announcements/${id}/`, { is_pinned: !post.is_pinned }), post.is_pinned ? 'Unpinned.' : 'Pinned to the top.')) await refresh();
  }
  async function remove(id) {
    if (await TOC.ask({ title: 'Delete this post?', message: 'It disappears from the event page.', confirmText: 'Delete' }) && await act(api.delete(`announcements/${id}/`), 'Deleted.')) await refresh();
  }

  TOC.announcements = { refresh, compose, save, pin, remove };
  TOC.screen('announcements', refresh, 60000);
})();
