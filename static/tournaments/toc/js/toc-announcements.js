/**
 * TOC Announcements Module — Sprint 8
 *
 * Announcement feed, compose form, broadcast with recipient
 * targeting, and Quick Comms pre-built templates.
 */
(function () {
    'use strict';

    const API = window.TOC?.api;
    if (!API) return;

    /* ------------------------------------------------------------------ */
    /*  State                                                              */
    /* ------------------------------------------------------------------ */
    let announcements = [];
    let lifecycleEvents = [];
    let stats = { total: 0, pinned: 0, important: 0 };
    let debounceTimer = null;

    /* ------------------------------------------------------------------ */
    /*  Load & Render                                                      */
    /* ------------------------------------------------------------------ */

    async function refresh() {
        const search = document.getElementById('ann-search')?.value || '';
        const pinned = document.getElementById('ann-pinned-filter')?.checked || false;
        try {
            const res = await API.get(`announcements/?search=${encodeURIComponent(search)}&pinned=${pinned}`);
            announcements = res.announcements || [];
            lifecycleEvents = res.lifecycle || [];
            stats = res.stats || stats;
            renderStats();
            renderFeed();
        } catch (e) { console.warn('Announcements load error', e); }
    }

    function debouncedRefresh() {
        clearTimeout(debounceTimer);
        debounceTimer = setTimeout(refresh, 300);
    }

    function renderStats() {
        const el = (id, val) => { const e = document.getElementById(id); if (e) e.textContent = val; };
        el('ann-stat-total', stats.total);
        el('ann-stat-pinned', stats.pinned);
        el('ann-stat-important', stats.important);
    }

    function escapeText(value) {
        const node = document.createElement('span');
        node.textContent = value ?? '';
        return node.innerHTML.replaceAll('"', '&quot;').replaceAll("'", '&#39;');
    }

    function renderFeed() {
        const container = document.getElementById('announcement-feed');
        if (!container) return;
        const item = (title, message, meta, icon, tone, tags, actions = '') => `
            <article class="toc-announcement">
                <span class="toc-announcement-icon" data-tone="${tone}">
                    <i data-lucide="${escapeText(icon)}" aria-hidden="true"></i>
                </span>
                <div class="toc-announcement-body">
                    <div class="flex items-center flex-wrap gap-2">
                        <h4>${escapeText(title)}</h4>
                        ${tags.filter(Boolean).map(tag => `<span class="toc-announcement-tag">${tag}</span>`).join('')}
                    </div>
                    <p class="toc-announcement-message">${escapeText(message)}</p>
                    <p class="toc-announcement-meta">${escapeText(meta)}</p>
                </div>
                ${actions}
            </article>`;
        const action = (method, args, label, icon) => `
            <button type="button" data-click="TOC.announcements.${method}" data-click-args="${args}"
                aria-label="${label}" title="${label}" data-cap-require="make_announcements">
                <i data-lucide="${icon}" aria-hidden="true"></i>
            </button>`;
        const manualHtml = announcements.map(a => {
            const visual = inferAnnouncementVisual(a);
            return item(a.title, a.message, [a.author, relativeTime(a.created_at)].filter(Boolean).join(' · '),
                visual.icon, visual.status, [a.is_pinned && 'Pinned', a.is_important && 'Important', visual.label],
                `<div class="toc-announcement-actions">
                    ${action('togglePin', `[${Number(a.id)}, ${!a.is_pinned}]`, a.is_pinned ? 'Unpin announcement' : 'Pin announcement', a.is_pinned ? 'pin-off' : 'pin')}
                    ${action('editAnnouncement', `[${Number(a.id)}]`, 'Edit announcement', 'pencil')}
                    ${action('deleteAnnouncement', `[${Number(a.id)}]`, 'Delete announcement', 'trash-2')}
                </div>`);
        }).join('');
        const tones = { emerald: 'success', amber: 'warning', red: 'danger', cyan: 'info' };
        const lifecycleHtml = lifecycleEvents.length ? `
            <div class="toc-announcement-subheading"><h3>Tournament activity</h3><span>${lifecycleEvents.length} events</span></div>
            ${lifecycleEvents.map(evt => item(evt.title, evt.message, relativeTime(evt.created_at),
                evt.icon || 'info', tones[evt.color] || 'info',
                [evt.is_important && 'Important', evt.scope === 'personal' ? 'Participant only' : 'Everyone'])).join('')}
        ` : '';
        container.innerHTML = manualHtml + lifecycleHtml ||
            '<p class="text-sm text-dc-text">No announcements match this view.</p>';
        if (typeof lucide !== 'undefined') lucide.createIcons();
    }

    /* ------------------------------------------------------------------ */
    /*  Compose                                                            */
    /* ------------------------------------------------------------------ */

    function openCompose() {
        const html = `
            <div class="space-y-4">
                <h3 class="font-semibold text-dc-textBright text-lg">Compose Announcement</h3>
                <div>
                    <label for="compose-title" class="block text-[13px] text-dc-text mb-1">Title</label>
                    <input id="compose-title" type="text" required autofocus class="tc-input w-full">
                </div>
                <div>
                    <label for="compose-message" class="block text-[13px] text-dc-text mb-1">Message</label>
                    <textarea id="compose-message" rows="5" class="tc-input w-full"></textarea>
                </div>
                <div class="flex items-center gap-4">
                    <label class="flex items-center gap-2 text-sm text-dc-text cursor-pointer">
                        <input id="compose-pinned" type="checkbox" class="tc-check"> Pin
                    </label>
                    <label class="flex items-center gap-2 text-sm text-dc-text cursor-pointer">
                        <input id="compose-important" type="checkbox" class="tc-check"> Important
                    </label>
                </div>
                <button data-click="TOC.announcements.confirmCompose" class="tc-btn tc-btn-primary w-full">Publish</button>
            </div>
        `;
        showOverlay(html);
    }

    async function confirmCompose() {
        const titleInput = document.getElementById('compose-title');
        const title = titleInput.value.trim();
        titleInput.setCustomValidity(title ? '' : 'Enter a title for the announcement.');
        if (!titleInput.reportValidity()) {
            titleInput.setCustomValidity('');
            return;
        }
        try {
            await API.post('announcements/', {
                title,
                message: document.getElementById('compose-message')?.value || '',
                is_pinned: document.getElementById('compose-pinned')?.checked || false,
                is_important: document.getElementById('compose-important')?.checked || false,
            });
            closeOverlay();
            refresh();
            window.TOC?.toast?.('Announcement published', 'success');
        } catch (e) { window.TOC?.toast?.('Publish failed', 'error'); }
    }

    /* ------------------------------------------------------------------ */
    /*  Edit / Delete / Pin                                                */
    /* ------------------------------------------------------------------ */

    function editAnnouncement(id) {
        const a = announcements.find(x => x.id === id);
        if (!a) return;
        const html = `
            <div class="space-y-4">
                <h3 class="font-semibold text-dc-textBright text-lg">Edit Announcement</h3>
                <div>
                    <label for="edit-ann-title" class="block text-[13px] text-dc-text mb-1">Title</label>
                    <input id="edit-ann-title" type="text" autofocus value="${escapeText(a.title)}" class="tc-input w-full">
                </div>
                <div>
                    <label for="edit-ann-message" class="block text-[13px] text-dc-text mb-1">Message</label>
                    <textarea id="edit-ann-message" rows="5" class="tc-input w-full">${escapeText(a.message)}</textarea>
                </div>
                <button data-click="TOC.announcements.confirmEdit" data-click-args="[${id}]" class="tc-btn tc-btn-primary w-full">Save</button>
            </div>
        `;
        showOverlay(html);
    }

    async function confirmEdit(id) {
        try {
            await API.put(`announcements/${id}/`, {
                title: document.getElementById('edit-ann-title')?.value?.trim() || '',
                message: document.getElementById('edit-ann-message')?.value || '',
            });
            closeOverlay();
            refresh();
        } catch (e) { window.TOC?.toast?.('Update failed', 'error'); }
    }

    async function deleteAnnouncement(id) {
        if (!confirm('Delete this announcement?')) return;
        try {
            await API.delete(`announcements/${id}/`);
            refresh();
        } catch (e) { window.TOC?.toast?.('Delete failed', 'error'); }
    }

    async function togglePin(id, pinned) {
        try {
            await API.put(`announcements/${id}/`, { is_pinned: pinned });
            refresh();
        } catch (e) { window.TOC?.toast?.('Pin toggle failed', 'error'); }
    }

    /* ------------------------------------------------------------------ */
    /*  Broadcast                                                          */
    /* ------------------------------------------------------------------ */

    function broadcast(target) {
        const html = `
            <div class="space-y-4">
                <h3 class="font-semibold text-dc-textBright text-lg">Broadcast to: <span class="text-theme">${target}</span></h3>
                <div>
                    <label class="block text-[13px] text-dc-text mb-1">Title *</label>
                    <input id="broadcast-title" type="text" class="tc-input w-full">
                </div>
                <div>
                    <label class="block text-[13px] text-dc-text mb-1">Message</label>
                    <textarea id="broadcast-message" rows="4" class="tc-input w-full"></textarea>
                </div>
                <label class="flex items-center gap-2 text-sm text-dc-text cursor-pointer">
                    <input id="broadcast-important" type="checkbox" class="tc-check"> Mark as important
                </label>
                <button data-click="TOC.announcements.confirmBroadcast" data-click-args="['${target}']" class="tc-btn tc-btn-primary w-full">Send Broadcast</button>
            </div>
        `;
        showOverlay(html);
    }

    async function confirmBroadcast(target) {
        const title = document.getElementById('broadcast-title')?.value?.trim();
        if (!title) return;
        try {
            const res = await API.post('announcements/broadcast/', {
                title,
                message: document.getElementById('broadcast-message')?.value || '',
                is_important: document.getElementById('broadcast-important')?.checked || false,
                targets: target,
            });
            closeOverlay();
            refresh();
            window.TOC?.toast?.(`Broadcast sent to ${res.notified || 0} recipients`, 'success');
        } catch (e) { window.TOC?.toast?.('Broadcast failed', 'error'); }
    }

    /* ------------------------------------------------------------------ */
    /*  Quick Comms                                                        */
    /* ------------------------------------------------------------------ */

    function openQuickComms() {
        const templates = [
            { key: 'match_starting', label: 'Matches Starting Soon', icon: 'play-circle', symbol: '⚔️', mode: 'quick' },
            { key: 'check_in_reminder', label: 'Check-In Reminder', icon: 'bell', symbol: '✅', mode: 'quick' },
            { key: 'schedule_update', label: 'Schedule Updated', icon: 'calendar', symbol: '🗓️', mode: 'quick' },
            { key: 'bracket_published', label: 'Bracket Published', icon: 'git-branch', symbol: '🧩', mode: 'quick' },
            { key: 'results_finalized', label: 'Results Finalized', icon: 'trophy', symbol: '🏆', mode: 'quick' },
            { key: 'live_group_draw', label: 'Live Group Draw Notice', icon: 'radio', symbol: '📡', mode: 'form' },
            { key: 'stream_live', label: 'Stream Is Live', icon: 'tv', symbol: '🎥', mode: 'form' },
            { key: 'round_ready', label: 'Round Ready Callout', icon: 'swords', symbol: '🔥', mode: 'form' },
        ];
        const html = `
            <div class="space-y-4">
                <h3 class="font-semibold text-dc-textBright text-lg flex items-center gap-2">
                    <i data-lucide="zap" class="w-5 h-5 text-dc-warning"></i> Quick Comms
                </h3>
                <p class="text-[13px] text-dc-text">One-click + smart parameter templates for faster organizer communication.</p>
                <div class="space-y-2">
                    ${templates.map(t => `
                        <button data-click="TOC.announcements.openSmartCard" data-click-args="['${t.key}']" class="w-full p-3 rounded-lg border border-dc-border hover:border-theme/40 transition-colors text-left flex items-center gap-3">
                            <span class="text-base leading-none">${t.symbol || '📣'}</span>
                            <i data-lucide="${t.icon}" class="w-5 h-5 text-theme shrink-0"></i>
                            <span class="text-sm font-semibold text-dc-textBright">${t.label}</span>
                            <span class="ml-auto text-xs ${t.mode === 'quick' ? 'text-dc-success' : 'text-dc-warning'}">${t.mode === 'quick' ? 'One Tap' : 'Smart Card'}</span>
                        </button>
                    `).join('')}
                </div>
            </div>
        `;
        showOverlay(html);
    }

    async function sendQuickComm(templateKey) {
        try {
            const res = await API.post('announcements/quick-comms/', { template: templateKey });
            closeOverlay();
            refresh();
            window.TOC?.toast?.(`Quick Comm sent to ${res.notified || 0} recipients`, 'success');
        } catch (e) { window.TOC?.toast?.('Quick Comm failed', 'error'); }
    }

    function openSmartCard(templateKey) {
        const forms = {
            live_group_draw: {
                title: '📡 Live Group Draw will happen at {time}',
                message: '🎯 Live group draw starts at {time}. Join now: {link}',
                fields: [
                    { id: 'time', label: 'Draw Time', placeholder: '8:30 PM (GMT+6)' },
                    { id: 'link', label: 'Live Draw Link', placeholder: 'https://...' },
                ],
            },
            stream_live: {
                title: '🎥 Stream is now LIVE',
                message: '📺 We are live now. Watch here: {link}',
                fields: [
                    { id: 'link', label: 'Stream Link', placeholder: 'https://...' },
                ],
            },
            round_ready: {
                title: '🔥 Round {round} is ready',
                message: '⚔️ Round {round} matches are ready. Check match lobby and report on time.',
                fields: [
                    { id: 'round', label: 'Round Number/Name', placeholder: 'R2 / Quarter Final' },
                ],
            },
        };

        const cfg = forms[templateKey];
        if (!cfg) {
            sendQuickComm(templateKey);
            return;
        }

        const fieldsHtml = cfg.fields.map(f =>
            '<div><label class="block text-[13px] text-dc-text mb-1">' + f.label + '</label>' +
            '<input id="smart-' + f.id + '" type="text" placeholder="' + f.placeholder + '" class="tc-input w-full"></div>'
        ).join('');

        showOverlay(
            '<div class="space-y-4">' +
                '<h3 class="font-semibold text-dc-textBright text-lg">Smart Announcement Card</h3>' +
                '<p class="text-[13px] text-dc-text">Auto-generate a polished announcement with your input.</p>' +
                fieldsHtml +
                '<button data-click="TOC.announcements.sendSmartCard" data-click-args="[&quot;' + templateKey + '&quot;]" class="tc-btn tc-btn-primary w-full">Publish Smart Card</button>' +
            '</div>'
        );
    }

    async function sendSmartCard(templateKey) {
        const forms = {
            live_group_draw: {
                title: '📡 Live Group Draw will happen at {time}',
                message: '🎯 Live group draw starts at {time}. Join now: {link}',
                required: ['time', 'link'],
            },
            stream_live: {
                title: '🎥 Stream is now LIVE',
                message: '📺 We are live now. Watch here: {link}',
                required: ['link'],
            },
            round_ready: {
                title: '🔥 Round {round} is ready',
                message: '⚔️ Round {round} matches are ready. Check match lobby and report on time.',
                required: ['round'],
            },
        };
        const cfg = forms[templateKey];
        if (!cfg) return;

        const values = {};
        for (const key of cfg.required) {
            values[key] = (document.getElementById('smart-' + key)?.value || '').trim();
            if (!values[key]) {
                window.TOC?.toast?.('Please fill all required fields.', 'error');
                return;
            }
        }

        let title = cfg.title;
        let message = cfg.message;
        Object.keys(values).forEach((key) => {
            title = title.replaceAll('{' + key + '}', values[key]);
            message = message.replaceAll('{' + key + '}', values[key]);
        });

        try {
            await API.post('announcements/broadcast/', {
                title,
                message,
                is_important: true,
                targets: 'all',
            });
            closeOverlay();
            refresh();
            window.TOC?.toast?.('Smart announcement published.', 'success');
        } catch (e) {
            window.TOC?.toast?.('Smart card publish failed', 'error');
        }
    }

    /* ------------------------------------------------------------------ */
    /*  Helpers                                                            */
    /* ------------------------------------------------------------------ */

    function relativeTime(iso) {
        if (!iso) return '';
        const diff = (Date.now() - new Date(iso).getTime()) / 1000;
        if (diff < 60) return 'just now';
        if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
        if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
        return `${Math.floor(diff / 86400)}d ago`;
    }

    function inferAnnouncementVisual(item) {
        const text = String((item?.title || '') + ' ' + (item?.message || '')).toLowerCase();
        if (item?.is_important || text.includes('urgent') || text.includes('critical')) {
            return { symbol: '🚨', icon: 'siren', label: 'Urgent', status: 'danger', tone: 'bg-dc-dangerBg text-dc-danger' };
        }
        if (text.includes('draw') || text.includes('schedule') || text.includes('time')) {
            return { symbol: '🗓️', icon: 'calendar-clock', label: 'Schedule', status: 'warning', tone: 'bg-dc-warningBg text-dc-warning' };
        }
        if (text.includes('stream') || text.includes('live')) {
            return { symbol: '📡', icon: 'radio', label: 'Live', status: 'info', tone: 'bg-dc-infoBg text-dc-info' };
        }
        if (text.includes('result') || text.includes('winner') || text.includes('qualified')) {
            return { symbol: '🏆', icon: 'trophy', label: 'Result', status: 'success', tone: 'bg-dc-successBg text-dc-success' };
        }
        return { symbol: '📣', icon: 'megaphone', label: 'Update', status: 'info', tone: 'bg-theme-muted text-theme' };
    }

    function showOverlay(html) {
        let overlay = document.getElementById('announcements-overlay');
        if (!overlay) {
            overlay = document.createElement('dialog');
            overlay.id = 'announcements-overlay';
            overlay.className = 'toc-stage-dialog toc-announcement-dialog';
            overlay.setAttribute('aria-labelledby', 'announcements-dialog-title');
            overlay.addEventListener('click', e => { if (e.target === overlay) closeOverlay(); });
            document.body.appendChild(overlay);
        }
        overlay.innerHTML = `<div class="toc-announcement-dialog-content">
            <form method="dialog" class="toc-announcement-dialog-close">
                <button class="toc-workspace-button" aria-label="Close announcement dialog">Close</button>
            </form>
            ${html}
        </div>`;
        const heading = overlay.querySelector('h2, h3, h4');
        if (heading) heading.id = 'announcements-dialog-title';
        if (!overlay.open) overlay.showModal();
        if (typeof lucide !== 'undefined') lucide.createIcons();
    }

    function closeOverlay() {
        const overlay = document.getElementById('announcements-overlay');
        if (overlay?.open) overlay.close();
    }

    /* ================================================================== */
    /*  AUTOMATION CONTROL CENTER v2 — Full Rebuild + Polish              */
    /*  Premium command-center panel: group navigation, rich cards,       */
    /*  summary stats, mobile-responsive, animated, accessible.           */
    /* ================================================================== */

    /* ── Constants ─────────────────────────────────────────────────── */

    /* Wiring classification for honest UI treatment */
    const WIRING = {
        fully_wired:       { label: 'Both',           badge: 'bg-dc-successBg text-dc-success', icon: 'radio-tower', desc: 'Push notification + feed display' },
        notification_only: { label: 'Notification',   badge: 'bg-dc-infoBg text-dc-info',       icon: 'bell',        desc: 'Push notification only' },
        feed_only:         { label: 'Feed Only',      badge: 'bg-dc-warningBg text-dc-warning',    icon: 'rss',         desc: 'Announcement feed only' },
        coming_soon:       { label: 'Coming Soon',    badge: 'bg-dc-panel text-dc-text',       icon: 'lock',        desc: 'Not yet implemented' },
    };

    const CHANNEL = {
        both:         { label: 'Notification + Feed', icon: 'radio-tower', color: 'text-dc-success' },
        notification: { label: 'Notification',        icon: 'bell',        color: 'text-dc-info' },
        feed:         { label: 'Feed',                icon: 'rss',         color: 'text-dc-warning' },
        none:         { label: 'None',                icon: 'circle-off',  color: 'text-dc-text' },
    };

    const AUD = {
        public:         { label: 'Public',                desc: 'Visible to anyone browsing the tournament page',           color: 'bg-dc-infoBg text-dc-info',    icon: 'globe' },
        all:            { label: 'All Participants',      desc: 'Sent to every registered participant',                     color: 'bg-dc-successBg text-dc-success', icon: 'users' },
        personal:       { label: 'Affected Participant',  desc: 'Only the specific player affected by this event',          color: 'bg-dc-warningBg text-dc-warning', icon: 'user' },
        not_checked_in: { label: 'Not Checked-in',        desc: 'Players who have not yet checked in for their match',      color: 'bg-dc-dangerBg text-dc-danger',    icon: 'user-x' },
        checked_in:     { label: 'Checked-in Only',       desc: 'Players who have already checked in',                      color: 'bg-dc-successBg text-dc-success',    icon: 'user-check' },
        staff:          { label: 'Staff Only',            desc: 'Tournament staff and organizers only',                     color: 'bg-theme-muted text-theme', icon: 'shield' },
    };

    const TRIGGER_HUMANIZE = {
        'Status → registration_open':            'When registration opens',
        'Status → registration_closed':          'When registration closes',
        'Status → completed':                    'When the tournament is completed',
        '24 h before registration deadline':     '24 hours before registration deadline',
        'Check-in window opens':                 'When the check-in window opens',
        '15 min before check-in closes':         '15 minutes before check-in closes',
        'Groups drawn & published':              'When groups are drawn and published',
        'Group matches created':                 'When group stage matches are generated',
        'All group matches concluded':           'When all group matches are finished',
        'Participant qualifies from group':       'When a participant qualifies for knockout',
        'Bracket seeded & published':            'When the knockout bracket is published',
        'First knockout match begins':           'When the first knockout match starts',
        'Winner of bracket match':               'When a participant wins a bracket match',
        'Participant knocked out':               'When a participant is eliminated',
        'Next-round matchup determined':         'When a new opponent is assigned',
        '~30 min before lobby opens':            '~30 minutes before lobby opens',
        'Match lobby check-in window starts':    'When the match lobby check-in opens',
        'Check-in window closes without entry':  'When a participant misses the check-in window',
        'Match transitions to live state':       'When a match goes live',
        'Organizer starts broadcast':            'When the stream goes live',
    };

    /* Per-category helper text explaining the operational purpose */
    const EVENT_PURPOSE = {
        registration_open:      'Drives sign-ups by announcing the tournament is accepting entries.',
        registration_closing:   'Creates urgency for undecided players to register before the deadline.',
        registrations_closed:   'Confirms registration is locked so participants know the field is set.',
        checkin_open:           'Prompts participants to confirm attendance before the window expires.',
        checkin_closing:        'Final warning for no-shows — gives them one last chance to check in.',
        group_draw_completed:   'Lets players see their group assignment and prepare for opponents.',
        matches_generated:      'Tells players their matches are scheduled and ready to play.',
        group_stage_completed:  'Closes the group phase and signals the transition to knockout.',
        qualified_to_knockout:  'Personal congrats and next-step guidance for advancing players.',
        bracket_published:      'Reveals the knockout draw so fans and players can see matchups.',
        knockout_live:          'Signals that elimination matches have officially started.',
        advanced_to_next_round: 'Celebrates the win and tells the player who they face next.',
        eliminated:             'Respectful notification that the player\'s run has ended.',
        opponent_assigned:      'Tells a player exactly who they play next — critical for preparation.',
        lobby_opens_soon:       'Early heads-up so the player can be ready when the lobby opens.',
        lobby_is_open:          'Immediate call-to-action: check in or risk missing the match.',
        lobby_expired:          'Warns the player they missed check-in — may trigger forfeit rules.',
        match_live:             'Confirms the match is underway — good luck message.',
        stream_live:            'Drives viewership by announcing the live broadcast to the public.',
        tournament_completed:   'Final wrap-up: results, prizes, and thank-yous to all participants.',
    };

    /* Group-level context descriptions */
    const GROUP_DESC = {
        registration: 'Notifications for the sign-up period — from open to close.',
        checkin:      'Reminders and alerts during the tournament check-in window.',
        group:        'Events during group stage play, from draw through completion.',
        knockout:     'Bracket progression events — seeding, wins, and eliminations.',
        match:        'Per-match alerts: lobby reminders, opponent alerts, and live status.',
        completion:   'End-of-tournament wrap-up and broadcast notifications.',
    };

    /* CSS keyframe injection for panel animation (once) */
    let _autoStyleInjected = false;
    function _injectAutoStyles() {
        if (_autoStyleInjected) return;
        _autoStyleInjected = true;
        const style = document.createElement('style');
        style.textContent = `
            @keyframes autoFadeIn { from { opacity: 0; } to { opacity: 1; } }
            @keyframes autoSlideUp { from { opacity: 0; transform: translateY(24px) scale(0.98); } to { opacity: 1; transform: translateY(0) scale(1); } }
            @keyframes autoFadeOut { from { opacity: 1; } to { opacity: 0; } }
            @keyframes autoSlideDown { from { opacity: 1; transform: translateY(0) scale(1); } to { opacity: 0; transform: translateY(16px) scale(0.98); } }
            .auto-backdrop-enter { animation: autoFadeIn 0.25s ease-out both; }
            .auto-panel-enter { animation: autoSlideUp 0.3s cubic-bezier(0.16, 1, 0.3, 1) both; animation-delay: 0.05s; }
            .auto-backdrop-exit { animation: autoFadeOut 0.2s ease-in both; }
            .auto-panel-exit { animation: autoSlideDown 0.2s ease-in both; }
            .auto-card-body-anim { overflow: hidden; transition: max-height 0.25s ease-out, opacity 0.2s ease-out; }
            .auto-card-body-collapsed { max-height: 0 !important; opacity: 0; }
            .auto-card-body-expanded { opacity: 1; }
        `;
        document.head.appendChild(style);
    }

    /* ── State ─────────────────────────────────────────────────────── */

    let _autoData = null;       // { categories, groups } from API
    let _autoLocal = [];        // local editable copy of categories
    let _autoOriginal = '';     // JSON snapshot for dirty detection
    let _autoActiveGroup = '';  // currently selected group key

    function _isAutoDirty() {
        return JSON.stringify(_autoLocal.map(c => ({ k: c.key, e: c.enabled, m: c.custom_message })))
            !== _autoOriginal;
    }

    function _autoStats() {
        const total = _autoLocal.length;
        const wired = _autoLocal.filter(c => c.wiring !== 'coming_soon');
        const enabled = wired.filter(c => c.enabled).length;
        const disabled = wired.length - enabled;
        const comingSoon = _autoLocal.filter(c => c.wiring === 'coming_soon').length;
        const customized = _autoLocal.filter(c => c.custom_message).length;
        return { total, wired: wired.length, enabled, disabled, comingSoon, customized };
    }

    /* ── Open / Close with animation ───────────────────────────────── */

    async function openAutomation() {
        _injectAutoStyles();
        try {
            const res = await API.get('announcements/automation/');
            _autoData = { categories: res.categories || [], groups: res.groups || [] };
        } catch (e) {
            window.TOC?.toast?.('Failed to load automation config', 'error');
            return;
        }

        _autoLocal = _autoData.categories.map(c => ({ ...c }));
        _autoOriginal = JSON.stringify(_autoLocal.map(c => ({ k: c.key, e: c.enabled, m: c.custom_message })));
        _autoActiveGroup = _autoData.groups[0]?.key || '';

        _renderAutomationPanel();
    }

    function _closeAutomation() {
        if (_isAutoDirty()) {
            if (!confirm('You have unsaved changes. Discard them?')) return;
        }
        const root = document.getElementById('auto-panel-root');
        if (!root) { return; }

        // Animate out
        const backdrop = root.querySelector('#auto-backdrop');
        const shell = root.querySelector('#auto-panel-shell');
        if (backdrop) { backdrop.classList.remove('auto-backdrop-enter'); backdrop.classList.add('auto-backdrop-exit'); }
        if (shell)    { shell.classList.remove('auto-panel-enter');    shell.classList.add('auto-panel-exit'); }

        document.removeEventListener('keydown', _autoEscHandler);
        setTimeout(() => {
            root.remove();
            document.body.style.overflow = '';
        }, 250);
        _autoData = null;
        _autoLocal = [];
    }

    /* ── Master Render ─────────────────────────────────────────────── */

    function _renderAutomationPanel() {
        document.getElementById('auto-panel-root')?.remove();
        closeOverlay();

        const root = document.createElement('div');
        root.id = 'auto-panel-root';
        root.className = 'fixed inset-0 z-[200] flex items-stretch';
        root.innerHTML = `
            <!-- Backdrop with fade-in -->
            <div id="auto-backdrop" class="absolute inset-0 bg-scrim auto-backdrop-enter"></div>

            <!-- Panel shell with slide-up -->
            <div id="auto-panel-shell" class="relative z-10 flex flex-col w-full max-w-[1100px] mx-auto my-2 sm:my-4 md:my-6 rounded-xl overflow-hidden border border-dc-border auto-panel-enter"
                 style="background: var(--ws-surface); box-shadow: var(--ws-shadow);">

                <!-- HEADER -->
                ${_autoRenderHeader()}

                <!-- MOBILE GROUP SELECTOR (visible below lg) -->
                <div id="auto-mobile-nav" class="lg:hidden border-b border-dc-border overflow-x-auto" style="background: var(--ws-raised); scrollbar-width: none;">
                    ${_autoRenderMobileNav()}
                </div>

                <!-- MOBILE STATS BAR (visible below xl) -->
                <div class="xl:hidden flex items-center gap-3 px-4 py-2.5 border-b border-dc-border overflow-x-auto" style="background: var(--ws-raised); scrollbar-width: none;">
                    ${(() => {
                        const s = _autoStats();
                        return `
                            <span class="flex items-center gap-1.5 text-xs text-dc-text whitespace-nowrap"><i data-lucide="check-circle" class="w-3 h-3 text-dc-success"></i> ${s.enabled}/${s.wired} active</span>
                            <span class="text-dc-text">·</span>
                            <span class="flex items-center gap-1.5 text-xs text-dc-text whitespace-nowrap"><i data-lucide="circle-off" class="w-3 h-3 text-dc-text"></i> ${s.disabled} off</span>
                            <span class="text-dc-text">·</span>
                            <span class="flex items-center gap-1.5 text-xs text-dc-text whitespace-nowrap"><i data-lucide="lock" class="w-3 h-3 text-dc-text"></i> ${s.comingSoon} planned</span>
                            <span class="text-dc-text">·</span>
                            <span class="flex items-center gap-1.5 text-xs text-dc-warning whitespace-nowrap"><i data-lucide="pencil" class="w-3 h-3"></i> ${s.customized} custom</span>
                        `;
                    })()}
                </div>

                <!-- BODY: Nav + Content + Summary -->
                <div class="flex flex-1 min-h-0 overflow-hidden">
                    <!-- LEFT NAV (desktop only) -->
                    <nav id="auto-nav" class="hidden lg:block w-56 flex-shrink-0 border-r border-dc-border overflow-y-auto" style="background: var(--ws-raised);">
                        ${_autoRenderNav()}
                    </nav>

                    <!-- CENTER CONTENT -->
                    <main id="auto-content" class="flex-1 overflow-y-auto p-4 sm:p-6" style="scrollbar-width: thin; scrollbar-color: rgba(255,255,255,0.08) transparent;">
                        ${_autoRenderContent()}
                    </main>

                    <!-- RIGHT SUMMARY (desktop only) -->
                    <aside id="auto-summary" class="w-60 flex-shrink-0 border-l border-dc-border overflow-y-auto p-5 hidden xl:block" style="background: var(--ws-raised);">
                        ${_autoRenderSummary()}
                    </aside>
                </div>

                <!-- FOOTER -->
                ${_autoRenderFooter()}
            </div>
        `;

        document.body.appendChild(root);
        document.body.style.overflow = 'hidden';

        root.querySelector('#auto-backdrop').addEventListener('click', _closeAutomation);
        document.addEventListener('keydown', _autoEscHandler);
        _autoBindNav();
        _autoBindCards();
        _autoBindFooter();
        if (typeof lucide !== 'undefined') lucide.createIcons({ attrs: { 'stroke-width': 1.75 } });
    }

    function _autoEscHandler(e) {
        if (e.key === 'Escape') {
            e.preventDefault();
            _closeAutomation();
        }
    }

    /* ── Header ────────────────────────────────────────────────────── */

    function _autoRenderHeader() {
        const s = _autoStats();
        return `
            <header class="flex items-center gap-3 sm:gap-4 px-4 sm:px-6 py-3 sm:py-4 border-b border-dc-border" style="background: var(--ws-raised);">
                <div class="w-10 h-10 sm:w-11 sm:h-11 rounded-xl flex items-center justify-center flex-shrink-0" style="background: var(--ws-amber-bg);">
                    <i data-lucide="radar" class="w-5 h-5 text-dc-textBright"></i>
                </div>
                <div class="flex-1 min-w-0">
                    <h2 class="text-sm sm:text-base font-semibold text-dc-textBright leading-tight" style="font-family: 'Outfit','Space Grotesk',system-ui,sans-serif;">Automation Control Center</h2>
                    <p class="text-xs sm:text-[13px] text-dc-text mt-0.5 hidden sm:block">Configure lifecycle notifications across tournament phases.</p>
                </div>
                <div class="flex items-center gap-2 sm:gap-3 flex-shrink-0">
                    <span class="inline-flex items-center gap-1.5 px-2.5 py-1 sm:px-3 sm:py-1.5 rounded-full text-xs sm:text-xs font-medium ${s.enabled === s.wired ? 'bg-dc-successBg text-dc-success' : 'bg-dc-warningBg text-dc-warning'}">
                        <span class="w-1.5 h-1.5 rounded-full animate-pulse ${s.enabled === s.wired ? 'bg-dc-success' : 'bg-dc-warning'}"></span>
                        ${s.enabled}/${s.wired} active
                    </span>
                    ${s.comingSoon ? `<span class="hidden sm:inline-flex items-center gap-1 px-2 py-1 rounded-full text-xs font-semibold bg-dc-panel text-dc-text"><i data-lucide="lock" class="w-2.5 h-2.5"></i> ${s.comingSoon} planned</span>` : ''}
                    <button id="auto-close-btn" class="tc-icon-btn" title="Close (Esc)">
                        <i data-lucide="x" class="w-4.5 h-4.5"></i>
                    </button>
                </div>
            </header>`;
    }

    /* ── Mobile Navigation (horizontal pills) ─────────────────────── */

    function _autoRenderMobileNav() {
        const groups = _autoData.groups || [];
        return `
            <div class="flex items-center gap-1.5 px-3 py-2.5" style="-webkit-overflow-scrolling: touch;">
                ${groups.map(g => {
                    const cats = _autoLocal.filter(c => c.group === g.key);
                    const wired = cats.filter(c => c.wiring !== 'coming_soon');
                    const active = wired.filter(c => c.enabled).length;
                    const isActive = g.key === _autoActiveGroup;
                    return `
                        <button class="tc-btn auto-nav-btn flex-shrink-0 ${isActive
                                ? 'bg-dc-panel text-dc-textBright'
                                : 'text-dc-text hover:text-dc-textBright hover:bg-dc-panel'
                            }"
                            data-group="${g.key}">
                            <i data-lucide="${g.icon}" class="w-3.5 h-3.5"></i>
                            <span>${g.label}</span>
                            <span class="text-xs ${isActive ? 'text-dc-text' : 'text-dc-text'}">${wired.length ? active + '/' + wired.length : '—'}</span>
                        </button>`;
                }).join('')}
            </div>`;
    }

    /* ── Left Navigation (desktop) ─────────────────────────────────── */

    function _autoRenderNav() {
        const groups = _autoData.groups || [];
        return `
            <div class="py-3 px-2.5 space-y-0.5">
                <div class="px-3 pb-2 mb-1">
                    <span class="text-xs font-medium text-dc-text">Phase Groups</span>
                </div>
                ${groups.map(g => {
                    const cats = _autoLocal.filter(c => c.group === g.key);
                    const wired = cats.filter(c => c.wiring !== 'coming_soon');
                    const active = wired.filter(c => c.enabled).length;
                    const isActive = g.key === _autoActiveGroup;
                    return `
                        <button class="auto-nav-btn w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-left transition-all duration-150 ${isActive
                                ? 'bg-dc-panel text-dc-textBright'
                                : 'text-dc-text hover:text-dc-textBright hover:bg-dc-panel'
                            }"
                            data-group="${g.key}">
                            <div class="w-8 h-8 rounded-lg flex items-center justify-center flex-shrink-0 ${isActive ? 'bg-dc-panel' : 'bg-dc-panel'}">
                                <i data-lucide="${g.icon}" class="w-4 h-4 ${isActive ? 'text-dc-textBright' : 'text-dc-text'}"></i>
                            </div>
                            <div class="flex-1 min-w-0">
                                <div class="text-[13px] font-semibold leading-tight truncate">${g.label}</div>
                                <div class="text-xs mt-0.5 ${isActive ? 'text-dc-text' : 'text-dc-text'}">${wired.length ? active + '/' + wired.length + ' active' : 'All planned'}</div>
                            </div>
                        </button>`;
                }).join('')}
            </div>`;
    }

    /* ── Center Content ────────────────────────────────────────────── */

    function _autoRenderContent() {
        const group = (_autoData.groups || []).find(g => g.key === _autoActiveGroup);
        if (!group) return '<div class="text-dc-text text-sm py-12 text-center">Select a category group</div>';

        const cats = _autoLocal.filter(c => c.group === _autoActiveGroup);
        const wired = cats.filter(c => c.wiring !== 'coming_soon');
        const groupDesc = GROUP_DESC[_autoActiveGroup] || '';
        return `
            <div class="mb-5">
                <div class="flex items-center gap-3 mb-1">
                    <div class="w-8 h-8 rounded-lg flex items-center justify-center bg-dc-panel">
                        <i data-lucide="${group.icon}" class="w-4.5 h-4.5 text-dc-textBright"></i>
                    </div>
                    <div>
                        <h3 class="text-base font-semibold text-dc-textBright">${group.label}</h3>
                        <p class="text-xs text-dc-text leading-relaxed mt-0.5">${groupDesc}</p>
                    </div>
                    <span class="ml-auto text-xs text-dc-text tabular-nums">${wired.length ? wired.filter(c => c.enabled).length + ' of ' + wired.length + ' active' : 'All planned'}</span>
                </div>
            </div>
            <div class="space-y-3" id="auto-cards-list">
                ${cats.map(c => _autoRenderCard(c)).join('')}
            </div>`;
    }

    function _autoRenderCard(cat) {
        const audience = AUD[cat.audience] || AUD.all;
        const trigger = TRIGGER_HUMANIZE[cat.trigger] || cat.trigger;
        const purpose = EVENT_PURPOSE[cat.key] || '';
        const hasCustom = !!cat.custom_message;
        const wire = WIRING[cat.wiring] || WIRING.coming_soon;
        const chan = CHANNEL[cat.channel] || CHANNEL.none;
        const isComingSoon = cat.wiring === 'coming_soon';

        // Three clear states with distinct visual weight
        let stateLabel, stateCls, stateIcon;
        if (isComingSoon) {
            stateLabel = 'Planned'; stateCls = 'bg-dc-panel text-dc-text'; stateIcon = 'lock';
        } else if (!cat.enabled) {
            stateLabel = 'Off'; stateCls = 'bg-dc-panel text-dc-text'; stateIcon = 'circle-off';
        } else if (hasCustom) {
            stateLabel = 'Custom'; stateCls = 'bg-dc-warningBg text-dc-warning'; stateIcon = 'pencil';
        } else {
            stateLabel = 'Default'; stateCls = 'bg-dc-successBg text-dc-success'; stateIcon = 'check';
        }

        return `
            <div class="auto-card rounded-xl border transition-all duration-200 ${isComingSoon
                    ? 'border-dc-border opacity-40 pointer-events-auto'
                    : cat.enabled
                        ? 'border-dc-border hover:border-dc-border'
                        : 'border-dc-border opacity-55'
                }"
                style="background: ${isComingSoon ? '#08080d' : cat.enabled ? '#0f0f18' : '#0a0a10'}; border-left: 3px solid ${isComingSoon ? '#1a1a22' : !cat.enabled ? '#27272a' : (hasCustom ? 'rgb(245 158 11 / 0.5)' : 'rgb(16 185 129 / 0.4)')};"
                data-auto-key="${cat.key}">

                <!-- Card Header — who / when / what at a glance -->
                <div class="flex items-start gap-3 px-4 sm:px-5 py-3.5">
                    <!-- Toggle (disabled for coming_soon) -->
                    <label class="relative inline-flex items-center flex-shrink-0 mt-0.5 ${isComingSoon ? 'cursor-not-allowed' : 'cursor-pointer'}" title="${isComingSoon ? 'Coming soon — not yet implemented' : cat.enabled ? 'Disable' : 'Enable'}">
                        <input type="checkbox" class="sr-only peer auto-toggle" data-key="${cat.key}" ${cat.enabled && !isComingSoon ? 'checked' : ''} ${isComingSoon ? 'disabled' : ''}>
                        <div class="w-10 h-[22px] rounded-full transition-colors duration-200 peer-focus-visible:ring-2 peer-focus-visible:ring-emerald-500/40 peer-focus-visible:ring-offset-1 peer-focus-visible:ring-offset-black after:content-[''] after:absolute after:top-[3px] after:left-[3px] after:rounded-full after:h-4 after:w-4 after:transition-all after:duration-200 peer-checked:after:translate-x-[18px] peer-checked:after:bg-white ${isComingSoon ? 'bg-dc-panel cursor-not-allowed' : 'bg-dc-panel peer-checked:bg-dc-success'} ${isComingSoon ? 'after:bg-zinc-700' : 'after:bg-zinc-400'}"></div>
                    </label>

                    <!-- Event Info -->
                    <div class="flex-1 min-w-0">
                        <div class="flex items-center gap-2 flex-wrap">
                            <span class="text-[13px] font-semibold leading-tight ${isComingSoon ? 'text-dc-text' : cat.enabled ? 'text-dc-textBright' : 'text-dc-text'}">${cat.label}</span>
                            <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold ${stateCls}">
                                <i data-lucide="${stateIcon}" class="w-2.5 h-2.5"></i>
                                ${stateLabel}
                            </span>
                            <!-- Delivery channel badge -->
                            <span class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-xs font-semibold ${wire.badge}" title="${wire.desc}">
                                <i data-lucide="${chan.icon}" class="w-2.5 h-2.5"></i>
                                ${chan.label}
                            </span>
                        </div>

                        <!-- Trigger timing -->
                        <div class="flex items-center gap-1.5 mt-1">
                            <i data-lucide="zap" class="w-3 h-3 flex-shrink-0 ${isComingSoon ? 'text-dc-text' : 'text-dc-text'}"></i>
                            <span class="text-xs leading-snug ${isComingSoon ? 'text-dc-text' : 'text-dc-text'}">${trigger}</span>
                        </div>

                        <!-- Recipients + purpose row -->
                        <div class="flex items-center gap-2 mt-1.5 flex-wrap">
                            <span class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-xs font-semibold ${isComingSoon ? 'bg-dc-panel text-dc-text' : audience.color}" title="${audience.desc}">
                                <i data-lucide="${audience.icon}" class="w-2.5 h-2.5"></i>
                                ${audience.label}
                            </span>
                            ${purpose ? `<span class="text-xs leading-snug hidden sm:inline ${isComingSoon ? 'text-dc-text' : 'text-dc-text'}">— ${purpose}</span>` : ''}
                        </div>

                        ${!isComingSoon ? `
                        <!-- Current message preview (always visible for wired categories) -->
                        <div class="mt-2 px-2.5 py-1.5 rounded-md text-xs leading-relaxed border border-dashed ${hasCustom ? 'border-dc-warning/30 text-dc-warning bg-dc-warningBg' : 'border-dc-border text-dc-text bg-dc-panel'}">
                            ${hasCustom ? '<span class="text-dc-warning font-medium text-xs mr-1">Custom:</span>' : ''}${escapeText(cat.custom_message || cat.default_message)}
                        </div>
                        ` : ''}
                    </div>

                    <!-- Expand toggle (hidden for coming_soon) -->
                    ${!isComingSoon ? `
                    <button class="tc-icon-btn auto-expand-btn flex-shrink-0 mt-0.5" data-key="${cat.key}" title="Edit message">
                        <i data-lucide="chevron-down" class="w-4 h-4 transition-transform duration-200"></i>
                    </button>
                    ` : ''}
                </div>

                ${!isComingSoon ? `
                <!-- Expandable Configuration Section (animated) -->
                <div class="auto-card-body auto-card-body-anim auto-card-body-collapsed border-t border-dc-border" data-body-key="${cat.key}" style="max-height: 0;">
                    <div class="px-4 sm:px-5 py-4 space-y-4" style="background: rgba(0,0,0,0.2);">
                        <!-- Default message -->
                        <div>
                            <label class="flex items-center gap-1.5 text-xs font-medium text-dc-text mb-2">
                                <i data-lucide="file-text" class="w-3 h-3"></i> Default Message
                            </label>
                            <div class="px-3 py-2.5 rounded-lg text-[13px] text-dc-text leading-relaxed border border-dashed border-dc-border" style="background: rgba(255,255,255,0.015);">
                                ${cat.default_message}
                            </div>
                        </div>

                        <!-- Custom override -->
                        <div>
                            <label class="flex items-center gap-1.5 text-xs font-medium text-dc-text mb-2">
                                <i data-lucide="pencil" class="w-3 h-3"></i> Custom Override
                                <span class="normal-case font-normal text-dc-text ml-1">— leave empty to use default</span>
                            </label>
                            <textarea class="tc-input auto-custom-msg w-full resize-none"
                                data-key="${cat.key}"
                                rows="2"
                                placeholder="Write a custom message that participants will see…">${escapeText(cat.custom_message)}</textarea>
                        </div>

                        <!-- Live preview — shows what participants actually receive -->
                        <div>
                            <label class="flex items-center gap-1.5 text-xs font-medium text-dc-text mb-2">
                                <i data-lucide="eye" class="w-3 h-3"></i> What participants will see
                            </label>
                            <div class="rounded-lg border border-dc-border overflow-hidden" style="background: var(--ws-surface);">
                                <div class="flex items-center gap-2.5 px-3.5 py-2.5 border-b border-dc-border">
                                    <div class="w-6 h-6 rounded-md bg-dc-infoBg flex items-center justify-center">
                                        <i data-lucide="bell" class="w-3 h-3 text-dc-info"></i>
                                    </div>
                                    <div class="flex-1 min-w-0">
                                        <span class="text-[13px] font-semibold text-dc-textBright">${cat.label}</span>
                                        <span class="ml-2 text-xs text-dc-text">Tournament Notification</span>
                                    </div>
                                    <span class="text-xs text-dc-text tabular-nums">just now</span>
                                </div>
                                <div class="px-3.5 py-3 text-[13px] text-dc-textBright leading-relaxed auto-preview-text" data-preview-key="${cat.key}">
                                    ${escapeText(cat.custom_message || cat.default_message)}
                                </div>
                                <div class="px-3.5 pb-2.5 flex items-center gap-2">
                                    <span class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-xs font-semibold ${audience.color}">
                                        <i data-lucide="${audience.icon}" class="w-2 h-2"></i> Sent to: ${audience.label}
                                    </span>
                                </div>
                            </div>
                        </div>
                    </div>
                </div>
                ` : ''}
            </div>`;
    }

    /* ── Right Summary ─────────────────────────────────────────────── */

    function _autoRenderSummary() {
        const s = _autoStats();
        return `
            <div class="space-y-5">
                <div>
                    <span class="text-xs font-medium text-dc-text">Configuration Summary</span>
                </div>

                <div class="space-y-3">
                    <div class="flex items-center justify-between">
                        <span class="flex items-center gap-1.5 text-[13px] text-dc-text"><i data-lucide="check-circle" class="w-3 h-3 text-dc-success"></i> Active</span>
                        <span class="text-sm font-semibold text-dc-success tabular-nums" id="auto-sum-active">${s.enabled}</span>
                    </div>
                    <div class="w-full h-1.5 rounded-full bg-dc-panel overflow-hidden">
                        <div class="h-full rounded-full bg-dc-success transition-all duration-300" id="auto-sum-bar" style="width: ${s.wired ? (s.enabled / s.wired * 100) : 0}%"></div>
                    </div>
                    <div class="flex items-center justify-between">
                        <span class="flex items-center gap-1.5 text-[13px] text-dc-text"><i data-lucide="circle-off" class="w-3 h-3 text-dc-text"></i> Disabled</span>
                        <span class="text-sm font-semibold text-dc-text tabular-nums" id="auto-sum-disabled">${s.disabled}</span>
                    </div>
                    <div class="flex items-center justify-between">
                        <span class="flex items-center gap-1.5 text-[13px] text-dc-text"><i data-lucide="lock" class="w-3 h-3 text-dc-text"></i> Coming Soon</span>
                        <span class="text-sm font-semibold text-dc-text tabular-nums">${s.comingSoon}</span>
                    </div>
                    <div class="flex items-center justify-between">
                        <span class="flex items-center gap-1.5 text-[13px] text-dc-text"><i data-lucide="pencil" class="w-3 h-3 text-dc-warning"></i> Custom</span>
                        <span class="text-sm font-semibold text-dc-warning tabular-nums" id="auto-sum-custom">${s.customized}</span>
                    </div>
                    <div class="flex items-center justify-between border-t border-dc-border pt-2">
                        <span class="text-[13px] text-dc-text">Wired events</span>
                        <span class="text-sm font-semibold text-dc-textBright tabular-nums">${s.wired} of ${s.total}</span>
                    </div>
                </div>

                <div class="border-t border-dc-border pt-4">
                    <span class="text-xs font-medium text-dc-text">Unsaved Changes</span>
                    <div class="mt-2 flex items-center gap-2" id="auto-dirty-indicator">
                        <span class="w-2 h-2 rounded-full bg-dc-panel"></span>
                        <span class="text-xs text-dc-text">No changes</span>
                    </div>
                </div>

                <div class="border-t border-dc-border pt-4">
                    <span class="text-xs font-medium text-dc-text">Phase Breakdown</span>
                    <div class="mt-3 space-y-2.5">
                        ${(_autoData.groups || []).map(g => {
                            const cats = _autoLocal.filter(c => c.group === g.key);
                            const wired = cats.filter(c => c.wiring !== 'coming_soon');
                            const active = wired.filter(c => c.enabled).length;
                            const pct = wired.length ? (active / wired.length * 100) : 0;
                            return `
                                <div>
                                    <div class="flex items-center justify-between text-xs mb-1">
                                        <span class="text-dc-text">${g.label}</span>
                                        <span class="tabular-nums ${!wired.length ? 'text-dc-text' : active === wired.length ? 'text-dc-success' : (active === 0 ? 'text-dc-text' : 'text-dc-warning')}">${wired.length ? active + '/' + wired.length : '—'}</span>
                                    </div>
                                    <div class="w-full h-1 rounded-full bg-dc-panel overflow-hidden">
                                        <div class="h-full rounded-full transition-all duration-300 ${!wired.length ? 'bg-dc-panel' : active === wired.length ? 'bg-dc-successBg' : (active === 0 ? 'bg-dc-panel' : 'bg-dc-warningBg')}" style="width: ${pct}%"></div>
                                    </div>
                                </div>`;
                        }).join('')}
                    </div>
                </div>
            </div>`;
    }

    /* ── Footer ────────────────────────────────────────────────────── */

    function _autoRenderFooter() {
        return `
            <footer class="flex items-center justify-between gap-3 px-4 sm:px-6 py-3 sm:py-3.5 border-t border-dc-border" style="background: var(--ws-raised);">
                <button id="auto-btn-reset" class="tc-btn">
                    <span class="hidden sm:inline">Reset to Defaults</span><span class="sm:hidden">Reset</span>
                </button>
                <div class="flex items-center gap-2">
                    <button id="auto-btn-cancel" class="tc-btn">
                        Cancel
                    </button>
                    <button id="auto-btn-save" class="tc-btn"
                        style="background: var(--ws-accent); color: var(--ws-on-accent);">
                        <span class="hidden sm:inline">Save Configuration</span><span class="sm:hidden">Save</span>
                    </button>
                </div>
            </footer>`;
    }

    /* ── Event Bindings ────────────────────────────────────────────── */

    function _autoBindNav() {
        const root = document.getElementById('auto-panel-root');
        if (!root) return;
        root.querySelectorAll('.auto-nav-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                _autoActiveGroup = btn.dataset.group;
                _autoRefreshUI();
            });
        });
    }

    function _autoBindCards() {
        const root = document.getElementById('auto-panel-root');
        if (!root) return;

        // Toggles
        root.querySelectorAll('.auto-toggle').forEach(toggle => {
            toggle.addEventListener('change', () => {
                const cat = _autoLocal.find(c => c.key === toggle.dataset.key);
                if (cat) cat.enabled = toggle.checked;
                _autoRefreshUI();
            });
        });

        // Expand/collapse with smooth animation
        root.querySelectorAll('.auto-expand-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                const body = root.querySelector(`[data-body-key="${btn.dataset.key}"]`);
                if (!body) return;
                const icon = btn.querySelector('[data-lucide]');
                const isCollapsed = body.classList.contains('auto-card-body-collapsed');
                if (isCollapsed) {
                    // Expand: measure content, set max-height, animate
                    body.classList.remove('auto-card-body-collapsed');
                    body.classList.add('auto-card-body-expanded');
                    body.style.maxHeight = body.scrollHeight + 'px';
                    if (icon) icon.style.transform = 'rotate(180deg)';
                    // Re-init lucide icons in newly visible section
                    if (typeof lucide !== 'undefined') lucide.createIcons({ attrs: { 'stroke-width': 1.75 } });
                } else {
                    // Collapse: set explicit height first, then collapse
                    body.style.maxHeight = body.scrollHeight + 'px';
                    requestAnimationFrame(() => {
                        body.classList.add('auto-card-body-collapsed');
                        body.classList.remove('auto-card-body-expanded');
                        body.style.maxHeight = '0';
                    });
                    if (icon) icon.style.transform = '';
                }
            });
        });

        // Custom message textarea live update
        root.querySelectorAll('.auto-custom-msg').forEach(ta => {
            ta.addEventListener('input', () => {
                const cat = _autoLocal.find(c => c.key === ta.dataset.key);
                if (cat) cat.custom_message = ta.value.trim();
                // Update preview
                const preview = root.querySelector(`[data-preview-key="${ta.dataset.key}"]`);
                if (preview) preview.textContent = ta.value.trim() || cat.default_message;
                _autoUpdateDirtyState();
            });
        });
    }

    function _autoBindFooter() {
        const root = document.getElementById('auto-panel-root');
        if (!root) return;
        root.querySelector('#auto-close-btn')?.addEventListener('click', _closeAutomation);
        root.querySelector('#auto-btn-cancel')?.addEventListener('click', _closeAutomation);
        root.querySelector('#auto-btn-save')?.addEventListener('click', saveAutomation);
        root.querySelector('#auto-btn-reset')?.addEventListener('click', _autoResetDefaults);
    }

    /* ── UI Refresh ────────────────────────────────────────────────── */

    function _autoRefreshUI() {
        const root = document.getElementById('auto-panel-root');
        if (!root) return;

        const nav = root.querySelector('#auto-nav');
        if (nav) nav.innerHTML = _autoRenderNav();

        const mobileNav = root.querySelector('#auto-mobile-nav');
        if (mobileNav) mobileNav.innerHTML = _autoRenderMobileNav();

        const content = root.querySelector('#auto-content');
        if (content) content.innerHTML = _autoRenderContent();

        const summary = root.querySelector('#auto-summary');
        if (summary) summary.innerHTML = _autoRenderSummary();

        _autoBindNav();
        _autoBindCards();
        _autoUpdateDirtyState();

        if (typeof lucide !== 'undefined') lucide.createIcons({ attrs: { 'stroke-width': 1.75 } });
    }

    function _autoUpdateDirtyState() {
        const dirty = _isAutoDirty();
        const el = document.getElementById('auto-dirty-indicator');
        if (el) {
            el.innerHTML = dirty
                ? '<span class="w-2 h-2 rounded-full bg-dc-warning animate-pulse"></span><span class="text-xs text-dc-warning font-semibold">Unsaved changes</span>'
                : '<span class="w-2 h-2 rounded-full bg-dc-panel"></span><span class="text-xs text-dc-text">No changes</span>';
        }
        const s = _autoStats();
        const setTx = (id, v) => { const e = document.getElementById(id); if (e) e.textContent = v; };
        setTx('auto-sum-active', s.enabled);
        setTx('auto-sum-disabled', s.disabled);
        setTx('auto-sum-custom', s.customized);
        const bar = document.getElementById('auto-sum-bar');
        if (bar) bar.style.width = (s.wired ? (s.enabled / s.wired * 100) : 0) + '%';
    }

    /* ── Save ──────────────────────────────────────────────────────── */

    async function saveAutomation() {
        const categories = _autoLocal.map(c => ({
            key: c.key,
            enabled: c.enabled,
            custom_message: c.custom_message || '',
        }));

        const btn = document.getElementById('auto-btn-save');
        if (btn) { btn.textContent = 'Saving…'; btn.style.opacity = '0.6'; btn.disabled = true; }

        try {
            await API.put('announcements/automation/', { categories });
            _autoOriginal = JSON.stringify(_autoLocal.map(c => ({ k: c.key, e: c.enabled, m: c.custom_message })));
            _autoUpdateDirtyState();
            window.TOC?.toast?.('Automation config saved', 'success');

            setTimeout(() => {
                const root = document.getElementById('auto-panel-root');
                if (!root) return;
                // Animate out
                const backdrop = root.querySelector('#auto-backdrop');
                const shell = root.querySelector('#auto-panel-shell');
                if (backdrop) { backdrop.classList.remove('auto-backdrop-enter'); backdrop.classList.add('auto-backdrop-exit'); }
                if (shell)    { shell.classList.remove('auto-panel-enter');    shell.classList.add('auto-panel-exit'); }
                setTimeout(() => {
                    root.remove();
                    document.body.style.overflow = '';
                    document.removeEventListener('keydown', _autoEscHandler);
                    refresh();
                }, 250);
            }, 600);
        } catch (e) {
            window.TOC?.toast?.('Failed to save automation config', 'error');
        } finally {
            if (btn) { btn.textContent = 'Save Configuration'; btn.style.opacity = '1'; btn.disabled = false; }
        }
    }

    function _autoResetDefaults() {
        if (!confirm('Reset all automation settings to defaults? This will enable all categories and clear custom messages.')) return;
        _autoLocal.forEach(c => {
            c.enabled = true;
            c.custom_message = '';
        });
        _autoRefreshUI();
    }

    /* ------------------------------------------------------------------ */
    /*  Init / Boot                                                        */
    /* ------------------------------------------------------------------ */

    let _booted = false;

    function init() {
        if (_booted) { refresh(); return; }
        _booted = true;
        refresh();
    }

    function _boot() {
        const activeTab = (window.location.hash || '#overview').replace('#', '') || 'overview';
        if (activeTab === 'announcements') init();

        document.addEventListener('toc:tab-changed', function (e) {
            if (e.detail && e.detail.tab === 'announcements') init();
        });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', _boot);
    } else {
        _boot();
    }

    // Public API
    window.TOC = window.TOC || {};
    window.TOC.announcements = {
        init,
        refresh,
        debouncedRefresh,
        openCompose,
        confirmCompose,
        editAnnouncement,
        confirmEdit,
        deleteAnnouncement,
        togglePin,
        broadcast,
        confirmBroadcast,
        openQuickComms,
        openSmartCard,
        sendSmartCard,
        sendQuickComm,
        openAutomation,
        saveAutomation,
        _closeOverlay: closeOverlay,
        _closeAutomation,
    };
})();
