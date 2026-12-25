/**
 * TOC Overview: what needs the organizer now, what is played next, and the event stage controls.
 * Data: GET /api/toc/<slug>/overview/, refreshed every 30 seconds while the screen is open.
 */
;(function () {
  'use strict';

  const CFG = window.TOC_CONFIG || {};
  const API = CFG.apiBase || '';
  const REFRESH_MS = 30000;
  const $ = (selector) => document.querySelector(selector);
  let timer = null;
  let loadedAt = 0;
  let chosenStage = null;

  function esc(value) {
    const div = document.createElement('div');
    div.textContent = value == null ? '' : value;
    return div.innerHTML;
  }
  function icons() { if (typeof lucide !== 'undefined') lucide.createIcons(); }
  function setText(selector, value) { const el = $(selector); if (el) el.textContent = value; }
  function when(value) {
    return new Date(value).toLocaleString(undefined, { weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' });
  }
  function until(ms) {
    const minutes = Math.max(0, Math.round(ms / 60000));
    if (minutes < 60) return `in ${minutes} min`;
    if (minutes < 1440) return `in ${Math.floor(minutes / 60)} h ${minutes % 60} min`;
    const days = Math.floor(minutes / 1440);
    return `in ${days} ${days === 1 ? 'day' : 'days'}`;
  }
  function ago(value) {
    const minutes = Math.floor((Date.now() - new Date(value)) / 60000);
    if (minutes < 1) return 'just now';
    if (minutes < 60) return `${minutes} min ago`;
    if (minutes < 1440) return `${Math.floor(minutes / 60)} h ago`;
    return `${Math.floor(minutes / 1440)} d ago`;
  }
  /** Only link to screens this person can open. */
  function canOpen(tab) { return !!tab && !!document.querySelector(`[data-tab-content="${CSS.escape(tab)}"]`); }
  function tabName(tab) {
    const link = document.querySelector(`.tc-nav__sub [data-tab="${CSS.escape(tab)}"], .tc-nav__item[data-tab="${CSS.escape(tab)}"]`);
    return link ? link.firstChild.textContent.trim() || link.textContent.trim() : tab;
  }
  function empty(icon, title, text) {
    return `<div class="tc-empty"><i data-lucide="${icon}" aria-hidden="true"></i><strong>${title}</strong>${text ? `<p>${text}</p>` : ''}</div>`;
  }

  async function load({ background = false } = {}) {
    if (background && Date.now() - loadedAt < REFRESH_MS) return;
    const error = $('#overview-error');
    try {
      const data = await TOC.fetch(`${API}/overview/`);
      loadedAt = Date.now();
      error.classList.add('hidden');
      render(data || {});
    } catch (e) {
      error.textContent = `The overview could not load: ${e.message}. It tries again every 30 seconds.`;
      error.classList.remove('hidden');
    }
  }

  function render(data) {
    const status = String(data.status || '').toLowerCase();
    const finished = status === 'completed' || status === 'archived' || !!data.completion?.completed;
    renderStages(data.lifecycle_stepper, data.lifecycle, data.transitions || [], finished);
    renderNumbers(data.operational_counts, data.stats || []);
    renderNeeds(data.alerts || []);
    renderMatches(data.upcoming_matches || [], finished);
    renderGroups(data.group_progress, finished);
    renderDates(data.events || []);
    renderActivity(data.activity_log || []);
    renderStatus(data, status, finished);
    icons();
  }

  /* Stage track: the current stage carries the "what next" line. */
  const STAGE_NAMES = { 'Generate Bracket': 'Bracket', Scheduling: 'Schedule', Completed: 'Results' };
  const STAGE_ICONS = { done: 'check', skipped: 'minus', blocked: 'lock' };

  function renderStages(stepper, lifecycle, transitions, finished) {
    const steps = stepper?.steps || lifecycle?.stages || [];
    $('#lifecycle-stages').innerHTML = steps.map((step) => {
      const name = step.label || step.name || step.key;
      const label = esc(STAGE_NAMES[name] || name);
      const state = step.status === 'active' ? 'now' : step.status;
      return `<li data-state="${esc(state)}" ${state === 'now' ? 'aria-current="step"' : ''} title="${esc(step.detail || '')}">
        <span class="tc-track__dot">${STAGE_ICONS[state] ? `<i data-lucide="${STAGE_ICONS[state]}" aria-hidden="true"></i>` : ''}</span>
        ${canOpen(step.tab) ? `<a href="#${esc(step.tab)}">${label}</a>` : `<span>${label}</span>`}</li>`;
    }).join('');

    const box = $('#lifecycle-next-action');
    const next = stepper?.next_action;
    const goLive = transitions.find((item) => item.to_status === 'live');
    const text = next?.label || (finished ? 'The event is over. Check the final placings and pay the prizes.' : '');
    const tab = next?.tab || (finished ? 'results-achievements' : '');
    box.classList.toggle('hidden', !text && !goLive);
    box.innerHTML = `<p><strong>Next</strong>${esc(text)}</p>
      ${goLive ? `<button type="button" class="tc-btn ${goLive.can_transition ? 'tc-btn-primary' : ''}" data-go-live>${goLive.can_transition ? 'Go live' : 'What is needed to go live'}</button>` : ''}
      ${canOpen(tab) ? `<a class="tc-btn ${goLive ? '' : 'tc-btn-primary'}" href="#${esc(tab)}">Open ${esc(tabName(tab).toLowerCase())}</a>` : ''}`;
    box.querySelector('[data-go-live]')?.addEventListener('click', () => openStageDialog([goLive]));

    const change = $('#btn-transition');
    change.classList.toggle('hidden', !transitions.length);
    change.onclick = () => openStageDialog(transitions);
    $('#lifecycle-stages [aria-current]')?.scrollIntoView({ block: 'nearest', inline: 'center' });
  }

  function renderNumbers(counts, stats) {
    if (counts) {
      setText('#stat-confirmed', counts.confirmed);
      setText('#stat-confirmed-meta', `of ${counts.capacity} places`);
      setText('#stat-pending', counts.pending);
      $('#stat-pending').parentElement.classList.toggle('is-warn', counts.pending > 0);
      setText('#stat-played', counts.matches_played);
      setText('#stat-played-meta', counts.match_total ? `of ${counts.match_total}` : 'no matches yet');
    }
    const disputes = stats.find((item) => item.key === 'disputes');
    setText('#stat-disputes', disputes ? disputes.value : 0);
    $('#stat-disputes').parentElement.classList.toggle('is-alert', Number(disputes?.value) > 0);
  }

  const TONES = { critical: ['is-bad', 'circle-alert'], warning: ['is-warn', 'triangle-alert'], info: ['is-gold', 'info'] };

  function renderNeeds(alerts) {
    const items = alerts.filter((alert) => canOpen(alert.link_tab));
    TOC.badge('overview', items.length);
    $('#action-queue').innerHTML = items.map((alert) => {
      const [tone, icon] = TONES[alert.severity] || TONES.info;
      return `<a class="tc-row" href="#${esc(alert.link_tab)}"><span class="tc-row__icon ${tone}"><i data-lucide="${icon}" aria-hidden="true"></i></span>
        <span class="tc-row__main"><strong>${esc(alert.title)}</strong><small>${esc(alert.description || '')}</small></span><i data-lucide="chevron-right" aria-hidden="true"></i></a>`;
    }).join('') || empty('circle-check', 'Nothing is waiting for you', 'New sign-ups, payments and disputes show up here.');
  }

  function renderMatches(matches, finished) {
    const now = Date.now();
    $('#upcoming-matches').innerHTML = matches.map((match) => {
      const start = match.scheduled_time ? new Date(match.scheduled_time) : null;
      const live = match.state === 'live';
      const badge = live ? '<span class="tc-badge is-bad">Live</span>'
        : match.state === 'pending_result' ? '<span class="tc-badge is-warn">Needs a result</span>'
        : start && start < now ? '<span class="tc-badge is-warn">Not played yet</span>'
        : start ? `<span class="tc-badge">${until(start - now)}</span>` : '<span class="tc-badge">No time set</span>';
      const round = match.round_name || (match.round_number ? `Round ${match.round_number}` : '');
      return `<a class="tc-row" href="/tournaments/${encodeURIComponent(CFG.tournamentSlug)}/matches/${match.id}/room/?admin=1">
        <span class="tc-row__icon">${esc(match.code || `M${match.match_number || ''}`)}</span>
        <span class="tc-row__main"><strong>${esc(match.participant1_name)} vs ${esc(match.participant2_name)}</strong><small>${[round, start && when(start)].filter(Boolean).map(esc).join(', ')}</small></span>${badge}</a>`;
    }).join('') || (finished ? empty('trophy', 'All matches are played') : empty('calendar', 'No matches yet', 'They appear here once the bracket is published.'));
  }

  function renderGroups(progress, finished) {
    const panel = $('#group-progress-panel');
    if (!panel) return;
    panel.hidden = !progress || finished;
    if (panel.hidden) return;
    const bar = (done, total) => `<div class="tc-bar"><i style="width:${total ? Math.round((done / total) * 100) : 0}%"></i></div>`;
    $('#group-progress').innerHTML = `<p class="tc-hint mb-2">${progress.completed_matches || 0} of ${progress.total_matches || 0} matches played</p>${bar(progress.completed_matches, progress.total_matches)}
      <ul class="tc-groups">${(progress.groups || []).map((group) => `<li><span>${esc(group.name)}</span>${bar(group.matches_completed, group.matches_total)}<small>${group.matches_total ? `${group.matches_completed}/${group.matches_total}` : `${group.teams || 0} players`}</small></li>`).join('')}</ul>`;
  }

  function renderDates(events) {
    $('#overview-events').innerHTML = events.map((event) => {
      const date = new Date(event.datetime);
      return `<div class="tc-row"><span class="tc-row__icon">${date.toLocaleDateString(undefined, { day: 'numeric' })}</span>
        <span class="tc-row__main"><strong>${esc(event.title || event.label)}</strong><small>${esc(when(date))}</small></span>
        <small class="tc-hint">${date > Date.now() ? until(date - Date.now()) : 'passed'}</small></div>`;
    }).join('') || empty('calendar', 'No dates ahead');
  }

  function renderActivity(entries) {
    const box = $('#activity-log');
    if (!box) return;
    box.innerHTML = entries.slice(0, 6).map((entry) => `<div class="tc-row"><span class="tc-row__main"><strong>${esc(entry.detail?.description || String(entry.action || 'Change').replace(/[_.]/g, ' '))}</strong>
      <small>${esc(entry.username || 'System')}, ${ago(entry.created_at)}</small></span></div>`).join('') || empty('activity', 'No changes yet');
  }

  function renderStatus(data, status, finished) {
    setText('#toc-status-label', data.status_display);
    $('#toc-status-pill').dataset.status = data.status;
    $('#toc-freeze-banner').classList.toggle('hidden', !data.is_frozen);
    $('#toc-action-btn').hidden = !!data.is_frozen || finished;
    const finish = $('#btn-finalize');
    finish.classList.toggle('hidden', data.status !== 'live' || !!data.is_frozen || finished);
    finish.onclick = openFinalizeModal;
  }

  /* Stage change */
  function openStageDialog(transitions) {
    const confirm = $('#btn-confirm-transition');
    chosenStage = null;
    confirm.disabled = true;
    confirm.onclick = executeTransition;
    $('#transition-reason').value = '';
    $('#transition-choices').innerHTML = transitions.map((item) => `<label class="toc-stage-choice">
      <input type="radio" name="transition_target" value="${esc(item.to_status)}" ${item.can_transition ? '' : 'disabled'}>
      <span><strong>${esc(item.label)}</strong>${item.reason ? `<small>${esc(item.reason)}</small>` : ''}</span></label>`).join('');
    $('#transition-choices').onchange = (event) => { chosenStage = event.target.value; confirm.disabled = false; };
    $('#modal-transition').showModal();
  }

  async function executeTransition() {
    if (!chosenStage) return;
    const button = $('#btn-confirm-transition');
    button.setAttribute('aria-busy', 'true');
    try {
      await TOC.fetch(`${API}/lifecycle/transition/`, { method: 'POST', body: { to_status: chosenStage, reason: $('#transition-reason').value } });
      window.location.reload(); // the server renders the actions for the new stage
    } catch (e) {
      TOC.toast(e.message || 'The stage did not change.', 'error');
    } finally {
      button.removeAttribute('aria-busy');
    }
  }

  function openFinalizeModal() {
    const force = $('#finalize-force');
    if (force) force.checked = false;
    $('#btn-confirm-finalize').onclick = executeFinalize;
    $('#modal-finalize').showModal();
  }

  async function executeFinalize() {
    const button = $('#btn-confirm-finalize');
    button.setAttribute('aria-busy', 'true');
    try {
      const result = await TOC.fetch(`${API}/lifecycle/finalize/`, { method: 'POST', body: { force: !!$('#finalize-force')?.checked } });
      $('#modal-finalize').close();
      TOC.toast(result.message || 'The event is finished.', 'success');
      load();
    } catch (e) {
      TOC.toast(e.payload?.reason || e.message || 'The event could not be finished.', 'error');
    } finally {
      button.removeAttribute('aria-busy');
    }
  }

  /* Pause and resume */
  function openFreeze() {
    const dialog = $('#modal-freeze');
    if (dialog.open) return;
    $('#freeze-error').hidden = true;
    $('#freeze-reason').removeAttribute('aria-invalid');
    dialog.showModal();
  }

  async function executeFreeze() {
    const input = $('#freeze-reason');
    const error = $('#freeze-error');
    const button = $('#modal-freeze-confirm');
    const reason = input.value.trim();
    error.hidden = true;
    input.removeAttribute('aria-invalid');
    if (reason.length < 3) {
      error.textContent = 'Write a reason of at least 3 characters.';
      error.hidden = false;
      input.setAttribute('aria-invalid', 'true');
      input.focus();
      return;
    }
    button.disabled = true;
    try {
      const result = await TOC.fetch(`${API}/lifecycle/freeze/`, { method: 'POST', body: { reason } });
      $('#modal-freeze').close();
      input.value = '';
      $('#toc-freeze-banner').classList.remove('hidden');
      TOC.toast(result.message || 'The event is paused.', 'warning');
      load();
    } catch (e) {
      error.textContent = e.message || 'The event was not paused. Try again.';
      error.hidden = false;
    } finally {
      button.disabled = false;
    }
  }

  async function executeUnfreeze() {
    try {
      const result = await TOC.fetch(`${API}/lifecycle/unfreeze/`, { method: 'POST', body: { reason: 'Resumed from the workspace' } });
      $('#toc-freeze-banner').classList.add('hidden');
      TOC.toast(result.message || 'The event is running again.', 'success');
      load();
    } catch (e) {
      TOC.toast(e.message || 'The event did not resume.', 'error');
    }
  }

  function start() {
    load({ background: true });
    if (timer || TOC.isTerminalStatus()) return;
    timer = setInterval(() => { if (!document.hidden) load({ background: true }); }, REFRESH_MS);
  }
  function stop() { clearInterval(timer); timer = null; }

  document.addEventListener('toc:tab-changed', (event) => (event.detail.tab === 'overview' ? start() : stop()));
  window.TOC.overview = { load, openFreeze, executeFreeze, executeUnfreeze };
})();
