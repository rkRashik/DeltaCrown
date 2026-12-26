/**
 * TOC Media: the videos players send. Check one, pick its match, publish it. Also the upload link and Google Drive.
 * Data: GET /api/toc/<slug>/clips/?queue=&kind=&match=&group=&source=&sort=&q=&page=
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc, act } = TOC;
  const $ = (id) => document.getElementById(id);
  if (!$('view-clips')) return;

  const KIND = { clip: ['Short clip', 'zap'], highlight: ['Highlight', 'sparkles'], full_match: ['Full match', 'monitor-play'] };
  const SOURCE = { hub: 'the tournament hub', match_room: 'the match room', guest_link: 'the upload link', organizer_import: 'the organizer' };
  const canSetUp = TOC.can('edit_settings');
  const canReview = canSetUp || TOC.can('manage_media');
  const dialog = $('clip-review');
  const filters = $('clips-filters');
  let data = null;
  let queue = 'needs_review';
  let page = 1;
  let asked = 0;         // the list asked for last wins when two answers cross
  let current = null;    // the video in the review window
  let unsaved = false;
  let timer;

  const option = (value, label, chosen) => `<option value="${value}" ${String(value) === String(chosen) ? 'selected' : ''}>${esc(label)}</option>`;
  const title = (video) => video.display_title || video.original_filename || video.drive_filename || 'Untitled video';
  const matchOf = (video) => data.matches.find((match) => match.id === video.match_id)?.label || video.match_label;
  const sender = (video) => (video.submitted_by ? `@${video.submitted_by}` : 'A guest');
  const finished = () => data.submissions.filter((video) => video.status === 'completed');
  const path = (video, action = '') => `clips/submissions/${video.session_uuid}/${action}`;

  function size(bytes) {
    const step = bytes > 0 ? Math.min(3, Math.floor(Math.log(bytes) / Math.log(1024))) : 0;
    return `${(bytes / 1024 ** step).toFixed(step > 2 ? 1 : 0)} ${['B', 'KB', 'MB', 'GB'][step]}`;
  }
  function clock(total) {
    const parts = [Math.floor(total / 3600), Math.floor(total / 60) % 60, Math.floor(total) % 60];
    if (!parts[0]) parts.shift();
    return parts.map((part, index) => (index ? String(part).padStart(2, '0') : part)).join(':');
  }
  /** "1:05", "65" or "1:02:03" to seconds. Empty gives null, anything else NaN. */
  function seconds(text) {
    if (!text.trim()) return null;
    return /^\d{1,5}(:\d{1,2}){0,2}$/.test(text.trim()) ? text.trim().split(':').reduce((sum, part) => sum * 60 + Number(part), 0) : NaN;
  }
  function state(video) {
    if (video.is_published) return ['Published', 'is-good'];
    if (video.status === 'completed') return video.reviewed_at ? ['Not published', ''] : ['Needs review', 'is-warn'];
    return { failed: ['Upload failed', 'is-bad'], expired: ['Upload ran out of time', 'is-bad'], cancelled: ['Cancelled', 'is-bad'] }[video.status] || ['Uploading', ''];
  }

  // ── The list ──────────────────────────────────────────────

  const EMPTY = {
    needs_review: ['Nothing to review', 'New videos from players show up here.'],
    ready: ['Nothing waiting', 'Videos you save without publishing wait here.'],
    published: ['Nothing published yet', 'Publish a video and it plays on its match page.'],
    problems: ['No failed uploads', ''],
    '': ['No videos yet', 'Share the upload link in your group to get the first ones.'],
  };

  function renderList() {
    const { stats } = data;
    $('clips-queue').querySelectorAll('button').forEach((button) => { button.querySelector('small').textContent = stats[button.dataset.queue || 'total'] || ''; });
    TOC.badge('clips', stats.needs_review);

    const [kind, match] = ['kind', 'match'].map((field) => filters.querySelector(`[name=${field}]`));
    if (document.activeElement !== kind) kind.innerHTML = option('', 'All types', kind.value) + Object.entries(KIND).map(([key, [label]]) => option(key, `${label} (${stats.kinds[key] || 0})`, kind.value)).join('');
    if (document.activeElement !== match) {
      match.innerHTML = option('', 'All matches', match.value) + option('none', 'No match yet', match.value)
        + (data.groups.length ? `<optgroup label="Groups">${data.groups.map((group) => option(`group-${group.id}`, group.name, match.value)).join('')}</optgroup>` : '')
        + (data.matches.length ? `<optgroup label="Matches">${data.matches.map((item) => option(item.id, item.label, match.value)).join('')}</optgroup>` : '');
    }

    $('clips-list').innerHTML = data.submissions.map((video) => {
      const [label, tone] = state(video);
      const done = video.status === 'completed';
      const about = [KIND[video.kind]?.[0], video.duration_ms ? clock(video.duration_ms / 1000) : size(video.file_size_bytes), video.trim_start_s || video.trim_end_s ? 'trimmed' : '', video.youtube_url ? 'on YouTube' : ''].filter(Boolean).join(', ');
      const body = `<span class="tc-row__icon ${video.is_published ? 'is-gold' : ''}"><i data-lucide="${done ? KIND[video.kind]?.[1] || 'film' : tone ? 'triangle-alert' : 'upload'}" aria-hidden="true"></i></span>
        <span class="tc-row__main"><strong>${esc(title(video))}</strong><small>${esc(video.match_id ? matchOf(video) : done ? 'No match yet' : video.original_filename)}</small><small>${esc(`${about}. ${sender(video)}, ${TOC.when(video.completed_at || video.created_at)}`)}</small></span>
        <span class="tc-row__badges"><span class="tc-badge ${tone}">${label}</span></span>`;
      if (done) return `<button type="button" class="tc-row is-wide" data-click="TOC.clips.open" data-click-args='["${video.session_uuid}"]'>${body}<i data-lucide="chevron-right" aria-hidden="true"></i></button>`;
      return `<div class="tc-row is-wide">${body}${canReview ? `<button type="button" class="tc-icon-btn is-danger" aria-label="Remove ${esc(title(video))}" data-click="TOC.clips.remove" data-click-args='["${video.session_uuid}"]'><i data-lucide="trash-2" aria-hidden="true"></i></button>` : ''}</div>`;
    }).join('') || (Object.keys(query()).some((key) => !['page', 'queue', 'sort'].includes(key)) ? TOC.empty('search', 'No video found', 'Try another search or filter.') : TOC.empty('film', ...EMPTY[queue]));
    $('clips-pages').innerHTML = TOC.pages(data, 'TOC.clips.goPage');
  }

  // ── Upload link and Google Drive ──────────────────────────

  const button = (label, action, args = '', look = 'is-sm') => `<button type="button" class="tc-btn ${look}" data-click="TOC.clips.${action}" ${args ? `data-click-args='[${args}]'` : ''}>${label}</button>`;

  function renderSetup() {
    const { settings, drive_connection: drive, guest_link: link, quota } = data;
    const steps = [
      [drive.connected, 'Connect Google Drive', 'Videos are kept in a private folder in your own Drive. OwnLobby only sees the files it saves there.', drive.can_authorize_oauth ? `<a class="tc-btn tc-btn-primary" href="${esc(drive.oauth_start_url)}">Connect</a>` : '<span class="tc-hint">Only the organizer can do this.</span>'],
      [settings.drive_folder_id, 'Make a folder for the videos', 'It is made in your Drive with one click.', button('Make folder', 'makeFolder', '', 'tc-btn-primary')],
      [settings.enabled, 'Start accepting videos', 'You can stop at any time.', button('Accept videos', 'accept', 'true', 'tc-btn-primary')],
      [link.active, 'Make the upload link', 'Post it in your group, and players can send their videos.', button('Make link', 'makeLink', '', 'tc-btn-primary')],
    ];
    const next = steps.findIndex(([done]) => !done);
    $('clips-next').hidden = next < 0 || !canSetUp;
    if (next >= 0) $('clips-next').innerHTML = `<i data-lucide="list-checks" aria-hidden="true"></i><p><strong>Step ${next + 1} of ${steps.length}: ${steps[next][1]}</strong>${steps[next][2]}</p>${steps[next][3]}`;

    const open = link.active && settings.enabled;
    $('clips-link').innerHTML = `<div class="tc-panel__head"><h2>Upload link</h2><span class="tc-badge ${open ? 'is-good' : ''}">${open ? 'On' : 'Off'}</span></div>
      <div class="tc-panel__body tc-form">${link.active ? `
        <p class="tc-hint">${settings.enabled ? (settings.access_policy === 'members_only' ? 'Post it in your group. Players sign in to OwnLobby, then upload.' : 'Post it in your group. Players upload without an account.') : 'You are not accepting videos right now, so nobody can upload.'}</p>
        <input class="tc-input w-full" id="clips-url" readonly value="${esc(link.url)}" aria-label="Upload link">
        <div class="tc-row__actions justify-start">${button('<i data-lucide="copy" aria-hidden="true"></i>Copy link', 'copyLink', '', 'tc-btn-primary')}<a class="tc-btn" href="${esc(link.url)}" target="_blank" rel="noopener">See it</a>
        ${canSetUp ? `<details class="tc-menu"><summary class="tc-icon-btn" aria-label="More"><i data-lucide="ellipsis" aria-hidden="true"></i></summary><div>
          <button type="button" data-click="TOC.clips.makeLink"><i data-lucide="refresh-cw" aria-hidden="true"></i>Make a new link</button>
          <button type="button" class="is-danger" data-click="TOC.clips.dropLink"><i data-lucide="link-2-off" aria-hidden="true"></i>Turn the link off</button></div></details>` : ''}</div>`
        : `<p class="tc-hint">There is no upload link yet.${settings.enabled ? ' Players in the event can still send videos from the hub.' : ''}</p>`}</div>`;

    const space = settings.tournament_quota_gb * 1024 ** 3;
    $('clips-drive').innerHTML = `<div class="tc-panel__head"><h2>Google Drive</h2><span class="tc-badge ${drive.connected ? 'is-good' : 'is-warn'}">${drive.connected ? 'Connected' : 'Not connected'}</span></div>
      <div class="tc-panel__body tc-form">${drive.connected ? TOC.facts([['Account', drive.google_email], ['Folder', settings.drive_folder_name || (settings.drive_folder_id ? 'Chosen' : 'None yet')], ['Space used', `${size(quota.used_bytes || 0)} of ${settings.tournament_quota_gb} GB`]], 'is-flush') + TOC.bar(quota.used_bytes || 0, space) : `<p class="tc-hint">${esc(drive.last_error || 'Videos need a Drive to be saved in.')}</p>`}
      ${canSetUp ? `<label class="tc-option"><span><strong>Accept videos</strong><small>Turn it off to stop new uploads</small></span><input type="checkbox" class="toc-switch" role="switch" id="clips-accept" ${settings.enabled ? 'checked' : ''} ${data.ready || settings.enabled ? '' : 'disabled'}></label>
      ${button('<i data-lucide="sliders-horizontal" aria-hidden="true"></i>Upload rules', 'editRules', '', '')}` : ''}</div>`;
  }

  function render() {
    renderList();
    renderSetup();
    TOC.icons();
  }

  function query() {
    const values = { page, queue };
    filters.querySelectorAll('[name]').forEach((field) => { if (field.value.trim()) values[field.name] = field.value.trim(); });
    if (values.match?.startsWith('group-')) { values.group = values.match.slice(6); delete values.match; }
    return values;
  }
  async function refresh() {
    asked += 1;
    const mine = asked;
    try {
      const answer = await api.get(`clips/?${new URLSearchParams(query())}`);
      if (mine !== asked) return;
      data = answer;
      page = data.page;
      render();
    } catch (e) {
      if (!data) TOC.failed($('clips-list'), e);
      else if (mine === asked) TOC.toast(e.message, 'error');
    }
  }
  function goPage(to) { page = to; return refresh(); }

  /** Runs one change to the link, the folder or the rules, then shows the new state. */
  async function change(request, done) {
    const result = await act(request, done);
    if (result) await refresh();
    return result;
  }
  const accept = (on) => change(api.post('clips/settings/', { enabled: on }), on ? 'You are accepting videos.' : 'New uploads are stopped.');
  const makeFolder = () => change(api.post('clips/folder/', { action: 'create' }), ({ folder }) => `Folder “${folder.name}” is ready.`);
  async function makeLink() {
    if (data.guest_link.active && !(await TOC.ask({ title: 'Make a new link?', message: 'The old link stops working at once, and uploads on it are cancelled.', confirmText: 'Make new link' }))) return;
    await change(api.post('clips/guest-link/', {}), 'The upload link is ready. Copy it and share it.');
  }
  async function dropLink() {
    if (await TOC.ask({ title: 'Turn the upload link off?', message: 'Nobody can upload with it any more. Videos you already have stay.', confirmText: 'Turn off' })) await change(api.delete('clips/guest-link/'), 'The upload link is off.');
  }
  async function copyLink() {
    try {
      await navigator.clipboard.writeText(data.guest_link.url);
      TOC.toast('Link copied.', 'success');
    } catch {
      $('clips-url').select();
      TOC.toast('The link is selected. Copy it from there.', 'info');
    }
  }

  function editRules() {
    const { settings, drive_connection: drive } = data;
    const number = (name, label, min, max) => `<div class="tc-field"><label for="rule-${name}">${label}</label><input id="rule-${name}" name="${name}" type="number" inputmode="numeric" class="tc-input" required min="${min}" max="${max}" value="${settings[name]}"></div>`;
    TOC.drawer.open('Upload rules', `<form id="clip-rules" class="tc-form" data-submit-action="TOC.clips.saveRules">
      <div class="tc-field"><label for="rule-access">Who can upload</label><select id="rule-access" name="access_policy" class="tc-input">${option('anyone_with_link', 'Anyone with the link', settings.access_policy)}${option('members_only', 'Only people with an OwnLobby account', settings.access_policy)}</select></div>
      <div class="tc-field"><label for="rule-folder">Folder in Google Drive</label><input id="rule-folder" name="drive_folder_id" class="tc-input" value="${esc(settings.drive_folder_id)}" placeholder="Folder link">
        <p class="tc-hint">${settings.drive_folder_name ? `Now: ${esc(settings.drive_folder_name)}. ` : ''}It must be a folder OwnLobby made.</p>${drive.connected ? '<button type="button" class="tc-link justify-self-start" data-click="TOC.clips.makeFolder">Make a new folder</button>' : ''}</div>
      <div class="tc-form-row is-two">${number('max_file_size_mb', 'Largest video, in MB', 10, 5120)}${number('tournament_quota_gb', 'Space for this event, in GB', 1, 2000)}${number('max_files_per_session', 'Videos in one upload', 1, 50)}${number('max_submissions_per_hour', 'Uploads per hour, each person', 1, 500)}</div>
      <fieldset class="tc-field"><legend>Video formats</legend><div class="tc-chips">${data.formats.map((format) => `<label><input type="checkbox" name="allowed_extensions" value="${format}" ${settings.allowed_extensions.includes(format) ? 'checked' : ''}><span>${format}</span></label>`).join('')}</div></fieldset>
      <div class="tc-field"><label for="rule-notice">What players read before they upload</label><textarea id="rule-notice" name="publication_notice" class="tc-input" rows="3" maxlength="1000">${esc(settings.publication_notice)}</textarea></div>
      ${drive.connected && drive.can_authorize_oauth ? `<div class="tc-links"><a class="tc-link" href="${esc(drive.oauth_start_url)}">Connect another Google account</a><button type="button" class="tc-link is-danger" data-click="TOC.clips.disconnect">Disconnect Google Drive</button></div>` : ''}</form>`,
    '<div class="tc-row__actions"><button type="submit" form="clip-rules" class="tc-btn tc-btn-primary">Save rules</button></div>');
  }
  async function saveRules() {
    const form = new FormData($('clip-rules'));
    const body = { ...Object.fromEntries(form), allowed_extensions: form.getAll('allowed_extensions') };
    const folder = body.drive_folder_id.trim();
    delete body.drive_folder_id;
    // A folder is only kept after Drive says OwnLobby can save into it.
    if (folder !== data.settings.drive_folder_id && folder && !(await act(api.post('clips/folder/', { action: 'verify', drive_folder_id: folder })))) return;
    if (await change(api.post('clips/settings/', body), 'Rules saved.')) TOC.drawer.close();
  }
  async function disconnect() {
    if (await TOC.ask({ title: 'Disconnect Google Drive?', message: 'Uploads stop, and published videos cannot play until you connect again. Your files stay in your Drive.', confirmText: 'Disconnect' }) && await change(api.post('clips/oauth/disconnect/', {}), 'Google Drive is disconnected.')) TOC.drawer.close();
  }

  // ── The review window ─────────────────────────────────────

  function show(video) {
    current = video;
    unsaved = false;
    const list = finished();
    const at = list.findIndex((item) => item.session_uuid === video.session_uuid);
    const guess = !video.match_id && video.suggested_match_ids?.[0];
    const arrow = (to, icon, label) => `<button type="button" class="tc-icon-btn" aria-label="${label}" ${at >= 0 && list[to] ? `data-click="TOC.clips.open" data-click-args='["${list[to].session_uuid}"]'` : 'disabled'}><i data-lucide="${icon}" aria-hidden="true"></i></button>`;
    const file = encodeURIComponent(video.drive_file_id || '');
    const time = (value) => (value ? clock(value) : '');
    dialog.innerHTML = `<header class="tc-sheet__head"><div class="min-w-0"><h2 id="clip-review-title" tabindex="-1" autofocus>${esc(title(video))}</h2><span class="tc-badge ${state(video)[1]}">${state(video)[0]}</span></div>
        <div class="flex flex-none">${arrow(at - 1, 'chevron-left', 'Previous video')}${arrow(at + 1, 'chevron-right', 'Next video')}<button type="button" class="tc-icon-btn" aria-label="Close" data-click="TOC.clips.close"><i data-lucide="x" aria-hidden="true"></i></button></div></header>
      <div class="tc-review__body"><div class="tc-review__video">
          ${file ? `<iframe src="https://drive.google.com/file/d/${file}/preview" allow="autoplay; fullscreen" allowfullscreen title="Video"></iframe>
          <p class="tc-hint">This plays from Google Drive. If it asks you to sign in, use the connected Google account, or <a class="tc-link" href="https://drive.google.com/file/d/${file}/view" target="_blank" rel="noopener">open it in Drive</a>.</p>` : ''}
          ${video.client_note ? `<p class="tc-quote">${esc(video.client_note)}</p>` : ''}
          ${TOC.facts([['Sent by', `${sender(video)}, from ${SOURCE[video.source] || video.source}`], ['Received', TOC.when(video.completed_at || video.created_at)], ['Length', { html: `<span id="clip-length">${video.duration_ms ? clock(video.duration_ms / 1000) : 'Not known yet'}</span>` }], ['Size', size(video.file_size_bytes)], ['File', video.original_filename], ['Name in Drive', video.drive_filename !== video.original_filename && video.drive_filename], ['Reviewed', video.reviewed_at && `${TOC.when(video.reviewed_at)}${video.reviewed_by ? ` by @${video.reviewed_by}` : ''}`]], 'is-flush')}
        </div>
        <form id="clip-form" data-submit-action="TOC.clips.save"><fieldset class="tc-form" ${canReview ? '' : 'disabled'}>
          <div class="tc-field"><label for="clip-match">Match</label><select id="clip-match" name="match" class="tc-input" ${video.is_published ? 'disabled' : ''}>${option('', 'Pick the match', '')}${data.matches.map((match) => option(match.id, match.label, video.match_id || guess)).join('')}${video.match_id && !data.matches.some((match) => match.id === video.match_id) ? option(video.match_id, video.match_label, video.match_id) : ''}</select>
            ${guess ? '<p class="tc-hint">Our guess: the last match of the player who sent it.</p>' : video.is_published ? '<p class="tc-hint">Take it off the match page first to change the match.</p>' : ''}</div>
          <div class="tc-field"><label for="clip-title">Title on the match page</label><input id="clip-title" name="title" class="tc-input" maxlength="255" value="${esc(video.display_title)}" placeholder="Last-minute winner"></div>
          <fieldset class="tc-field"><legend>Type</legend><div class="tc-pick">${Object.entries(KIND).map(([key, [label]]) => `<label><input type="radio" name="kind" value="${key}" ${key === video.kind ? 'checked' : ''}><span>${label}</span></label>`).join('')}</div></fieldset>
          <div class="tc-field"><label for="clip-player">Player in the video (optional)</label><select id="clip-player" name="player" class="tc-input">${option('', 'Nobody in particular', '')}${data.participants.map((person) => option(person.id, person.label, video.registration_id)).join('')}</select></div>
          <fieldset class="tc-field"><legend>Play only a part (optional)</legend><div class="tc-form-row is-two"><label class="tc-field"><span>From</span><input name="start" class="tc-input" inputmode="numeric" placeholder="0:00" value="${time(video.trim_start_s)}"></label><label class="tc-field"><span>To</span><input name="end" class="tc-input" inputmode="numeric" placeholder="The end" value="${time(video.trim_end_s)}"></label></div>
            <p class="tc-hint">Your file in Drive stays whole.</p></fieldset>
          <div class="tc-field"><label for="clip-youtube">YouTube link (optional)</label><input id="clip-youtube" name="youtube" type="url" class="tc-input" maxlength="500" placeholder="https://youtu.be/…" value="${esc(video.youtube_url)}" ${video.is_published ? 'disabled' : ''}>
            <p class="tc-hint">Put the video on YouTube as Unlisted and the match page plays it from there. Private videos do not play.</p></div>
        </fieldset></form></div>
      ${canReview ? `<footer class="tc-sheet__foot tc-row__actions">${button('Remove', 'remove', `"${video.session_uuid}"`, 'is-quiet is-danger mr-auto')}${video.is_published
        ? `${button('Take off the match page', 'unpublish', '', '')}<button type="submit" form="clip-form" class="tc-btn tc-btn-primary">Save</button>`
        : `<button type="submit" form="clip-form" class="tc-btn">Save</button>${button('Save and publish', 'publish', '', 'tc-btn-primary')}`}</footer>` : ''}`;
    if (!dialog.open) dialog.showModal();
    TOC.icons();
    if (canReview && file && !video.duration_ms) readLength(video);
  }

  /** Drive needs a while to work out how long a new video is, so ask again when the video is opened. */
  async function readLength(video) {
    const answer = await api.post(path(video, 'metadata/'), {}).catch(() => null);
    if (!answer?.duration_ms) return;
    video.duration_ms = answer.duration_ms;
    if (current === video && $('clip-length')) $('clip-length').textContent = clock(answer.duration_ms / 1000);
  }

  const leave = async () => !unsaved || Boolean(await TOC.ask({ title: 'Leave without saving?', message: 'Your changes to this video are not saved yet.', confirmText: 'Leave' }));
  async function open(uuid) {
    if (await leave()) show(data.submissions.find((video) => video.session_uuid === uuid));
  }
  async function close() {
    if (await leave()) dialog.close();
  }

  async function send(publish) {
    const fields = $('clip-form').elements;
    const video = current;
    const start = seconds(fields.start.value);
    const end = seconds(fields.end.value);
    const matchId = Number(fields.match.value) || null;
    if (Number.isNaN(start) || Number.isNaN(end)) return TOC.toast('Write times like 1:05.', 'error');
    if (end !== null && end <= (start || 0)) return TOC.toast('The end must come after the start.', 'error');
    if (publish && !matchId) { fields.match.focus(); return TOC.toast('Pick the match first. The video is shown on its page.', 'error'); }
    const moving = video.match_id && video.match_id !== matchId;
    if (moving && !(await TOC.ask({ title: 'Change the match of this video?', message: `Now it belongs to ${matchOf(video)}.`, confirmText: 'Change match', danger: false }))) return undefined;

    const body = {
      confirm_review: true, display_title: fields.title.value, kind: fields.kind.value, match_id: matchId, registration_id: Number(fields.player.value) || null,
      trim_start_s: start, trim_end_s: end, confirmed_previous_match: moving ? video.match_id : null,
    };
    if (!video.is_published) body.youtube_url = fields.youtube.value;
    let answer = await act(api.post(path(video, 'assign/'), body), publish ? '' : 'Saved.');
    if (!answer) return undefined;
    unsaved = false;
    if (publish) answer = await act(api.post(path(video, 'assign/'), { published: true }), 'It is on the match page now.') || answer;

    const list = finished();
    const from = list.indexOf(video) + 1;
    const next = [...list.slice(from), ...list.slice(0, from)].find((item) => item !== video && !item.reviewed_at);
    await refresh();
    if (!publish || !answer.submission.is_published) show({ ...video, ...answer.submission });
    else if (next) show(next);
    else dialog.close();
    return undefined;
  }
  const save = () => send(false);
  const publish = () => send(true);
  async function unpublish() {
    if (!(await TOC.ask({ title: 'Take this video off the match page?', message: 'It stays here and you can publish it again.', confirmText: 'Take it off' }))) return;
    const answer = await change(api.post(path(current, 'assign/'), { published: false }), 'It is off the match page.');
    if (answer) show({ ...current, ...answer.submission });
  }
  async function remove(uuid) {
    const video = data.submissions.find((item) => item.session_uuid === uuid) || current;
    if (!(await TOC.ask({ title: 'Remove this video?', message: `${video.is_published ? 'It also disappears from the match page. ' : ''}${video.drive_file_id ? 'The file itself stays in your Google Drive.' : ''}`, confirmText: 'Remove' }))) return;
    if (!(await change(api.delete(path(video)), 'Video removed.'))) return;
    unsaved = false;
    dialog.close();
  }

  dialog.addEventListener('input', () => { unsaved = true; });
  dialog.addEventListener('cancel', (event) => { if (event.target === dialog) { event.preventDefault(); close(); } });
  dialog.addEventListener('close', (event) => { if (event.target === dialog) dialog.innerHTML = ''; });   // stops the video
  $('clips-queue').addEventListener('click', ({ target }) => {
    const chosen = target.closest('button');
    if (!chosen) return;
    queue = chosen.dataset.queue;
    $('clips-queue').querySelectorAll('button').forEach((item) => item.setAttribute('aria-pressed', String(item === chosen)));
    goPage(1);
  });
  filters.addEventListener('input', ({ target }) => {
    clearTimeout(timer);
    timer = setTimeout(() => goPage(1), target.type === 'search' ? 250 : 0);
  });
  $('clips-drive').addEventListener('change', ({ target }) => { if (target.id === 'clips-accept') accept(target.checked).then((ok) => { if (!ok) target.checked = !target.checked; }); });

  TOC.clips = { refresh, goPage, accept, makeFolder, makeLink, dropLink, copyLink, editRules, saveRules, disconnect, open, close, save, publish, unpublish, remove };
  TOC.screen('clips', refresh, 60000);
})();
