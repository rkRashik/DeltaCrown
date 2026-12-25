/**
 * TOC Live streams: the organizer's channels, and which match is on which stream.
 * Data: GET /api/toc/<slug>/streams/, streams/stations/, streams/assign/
 */
;(function () {
  'use strict';

  const TOC = window.TOC;
  const { api, esc, act } = TOC;
  const $ = (id) => document.getElementById(id);
  if (!$('view-streams')) return;
  let data = null;

  const site = (url) => { try { return new URL(url).hostname.replace(/^www\./, ''); } catch { return url; } };

  function render() {
    const query = $('streams-find').value.trim().toLowerCase();
    $('streams-matches').innerHTML = data.matches.filter((match) => `${match.p1} ${match.p2}`.toLowerCase().includes(query)).map((match) => {
      const known = data.stations.some((channel) => channel.url === match.stream_url);
      const option = (value, label) => `<option value="${esc(value)}" ${value === match.stream_url ? 'selected' : ''}>${esc(label)}</option>`;
      return `<div class="tc-row is-wide"><span class="tc-row__icon ${match.stream_url ? 'is-gold' : ''}"><i data-lucide="${match.stream_url ? 'tv' : 'tv-minimal'}" aria-hidden="true"></i></span>
        <span class="tc-row__main"><strong>${esc(TOC.versus(match.p1, match.p2))}</strong><small>${match.state === 'live' ? 'Live now' : match.time ? TOC.when(match.time) : 'No time yet'}</small></span>
        <select class="tc-input tc-row__field" data-match="${match.id}" aria-label="Stream for ${esc(TOC.versus(match.p1, match.p2))}">${option('', 'Not on stream')}${data.stations.map((channel) => option(channel.url, channel.name)).join('')}${match.stream_url && !known ? option(match.stream_url, site(match.stream_url)) : ''}<option value="other">Another link…</option></select></div>`;
    }).join('') || (query ? TOC.empty('search', 'No match found') : TOC.empty('tv', 'No matches left to stream', 'Matches show up here until they are finished.'));
    $('streams-channels').innerHTML = data.stations.map((channel) => `<div class="tc-row"><span class="tc-row__main"><strong>${esc(channel.name)}</strong><small>${TOC.safeUrl(channel.url) ? `<a href="${esc(channel.url)}" target="_blank" rel="noopener noreferrer">${esc(site(channel.url))}</a>` : 'No link yet'}</small></span>
      <button type="button" class="tc-icon-btn" aria-label="Edit ${esc(channel.name)}" data-click="TOC.streams.editChannel" data-click-args='["${esc(channel.id)}"]'><i data-lucide="pencil" aria-hidden="true"></i></button>
      <button type="button" class="tc-icon-btn is-danger" aria-label="Remove ${esc(channel.name)}" data-click="TOC.streams.removeChannel" data-click-args='["${esc(channel.id)}"]'><i data-lucide="trash-2" aria-hidden="true"></i></button></div>`).join('')
      || TOC.empty('radio', 'No channels yet', 'Add your YouTube, Twitch or Facebook channel once, then pick it for a match.');
    TOC.icons();
  }
  async function refresh() {
    if ($('streams-matches').contains(document.activeElement)) return;
    try {
      data = await api.get('streams/');
      render();
    } catch (e) {
      if (!data) TOC.failed($('streams-matches'), e);
    }
  }

  function editChannel(id) {
    const channel = data?.stations.find((item) => item.id === id);
    TOC.drawer.open(channel ? 'Edit channel' : 'Add a channel', `<form id="channel-form" class="tc-form" data-submit-action="TOC.streams.saveChannel" data-submit-args='[${channel ? `"${esc(id)}"` : ''}]'>
      <div class="tc-field"><label for="channel-name">Name</label><input id="channel-name" name="name" class="tc-input" required maxlength="80" placeholder="Main stream" value="${esc(channel?.name || '')}"></div>
      <div class="tc-field"><label for="channel-url">Link</label><input id="channel-url" name="url" type="url" class="tc-input" required placeholder="https://youtube.com/@yourchannel/live" value="${esc(channel?.url || '')}"></div></form>`,
    '<div class="tc-row__actions"><button type="submit" form="channel-form" class="tc-btn tc-btn-primary">Save channel</button></div>');
  }
  async function saveChannel(id) {
    const body = Object.fromEntries(new FormData($('channel-form')));
    if (!(await act(id ? api.put(`streams/stations/${id}/`, body) : api.post('streams/stations/', body), 'Channel saved.'))) return;
    TOC.drawer.close();
    await refresh();
  }
  async function removeChannel(id) {
    if (await TOC.ask({ title: 'Remove this channel?', message: 'Matches already on it keep their link.', confirmText: 'Remove' }) && await act(api.delete(`streams/stations/${id}/`), 'Channel removed.')) await refresh();
  }

  $('streams-matches').addEventListener('change', async ({ target }) => {
    let url = target.value;
    target.blur();
    if (url === 'other') url = await TOC.ask({ title: 'Which stream is it on?', confirmText: 'Save', danger: false, input: { label: 'Link', type: 'url' } });
    if (url !== null) await act(api.post('streams/assign/', { match_id: Number(target.dataset.match), stream_url: url }), url ? 'The match is on stream.' : 'The match is off stream.');
    await refresh();
  });
  $('streams-find').addEventListener('input', () => data && render());

  TOC.streams = { refresh, editChannel, saveChannel, removeChannel };
  TOC.screen('streams', refresh, 60000);
})();
