(() => {
    const sidebar = document.getElementById('toc-sidebar');
    const toggle = document.getElementById('toc-mobile-navigation');
    const workspace = document.getElementById('toc-workspace-main');
    if (sidebar && toggle && workspace) {
        const mobile = window.matchMedia('(max-width: 820px)');
        const subnav = document.getElementById('toc-secondary-navigation');
        const locationLabel = document.getElementById('toc-location-label');
        function syncSections(tab) {
            const selected = Array.from(subnav.querySelectorAll('[data-tab]')).find((button) => button.dataset.tab === tab);
            const activeGroup = selected?.closest('[data-workspace-subnav]');
            subnav.hidden = !activeGroup;
            subnav.querySelectorAll('[data-workspace-subnav]').forEach((section) => {
                section.hidden = section !== activeGroup;
            });
            sidebar.querySelectorAll('[data-workspace-group]').forEach((button) => {
                const active = button.dataset.workspaceGroup === (activeGroup?.dataset.workspaceSubnav || 'workspace');
                if (active) button.setAttribute('aria-current', 'true');
                else button.removeAttribute('aria-current');
            });
            locationLabel.textContent = activeGroup?.getAttribute('aria-label') || 'Overview';
        }
        const setNavigation = (open) => {
            sidebar.classList.toggle('toc-mobile-open', open);
            toggle.setAttribute('aria-expanded', String(open));
            workspace.classList.toggle('toc-navigation-open', open);
        };
        toggle.addEventListener('click', () => {
            const opening = toggle.getAttribute('aria-expanded') !== 'true';
            setNavigation(opening);
            if (opening) sidebar.querySelector('[aria-current="true"]')?.focus();
        });
        document.addEventListener('toc:tab-changed', (event) => {
            syncSections(event.detail.tab);
            if (mobile.matches && sidebar.classList.contains('toc-mobile-open')) {
                setNavigation(false);
                toggle.focus();
            }
        });
        document.addEventListener('keydown', (event) => {
            if (event.key === 'Escape' && sidebar.classList.contains('toc-mobile-open')) {
                setNavigation(false);
                toggle.focus();
            }
        });
        mobile.addEventListener('change', () => setNavigation(false));
        syncSections(window.location.hash.slice(1) || 'overview');
    }

    const panel = document.querySelector('[data-workspace-sharing]');
    const manual = panel?.querySelector('[data-workspace-links]');
    if (!manual) return;

    const feedback = panel.querySelector('[data-workspace-feedback]');
    const publicLink = manual.querySelector('input');
    const invitation = panel.querySelector('[data-workspace-invitation]');
    const share = panel.querySelector('[data-workspace-share]');
    let feedbackTimer;

    function report(message) {
        clearTimeout(feedbackTimer);
        feedback.textContent = message;
        feedbackTimer = setTimeout(() => { feedback.textContent = ''; }, 3500);
    }

    function showManual(input) {
        manual.open = true;
        input.focus();
        input.select();
        report('Link selected for copying.');
    }

    async function copy(input, message) {
        try {
            await navigator.clipboard.writeText(input.value);
            report(message);
        } catch {
            showManual(input);
        }
    }

    panel.querySelectorAll('[data-workspace-copy]').forEach((link) => {
        const input = Array.from(manual.querySelectorAll('input')).find((field) => field.value === link.href);
        if (!input) return;
        link.addEventListener('click', (event) => {
            if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            copy(input, 'Link copied.');
        });
    });

    panel.querySelector('[data-workspace-copy-invitation]')?.addEventListener('click', () => {
        copy(invitation, 'Invitation copied.');
    });

    if (share && navigator.share) {
        share.hidden = false;
        share.addEventListener('click', async () => {
            try {
                await navigator.share({
                    title: document.getElementById('toc-event-name').textContent,
                    url: publicLink.value,
                });
            } catch (error) {
                if (error.name !== 'AbortError') showManual(publicLink);
            }
        });
    }
    document.addEventListener('click', (event) => {
        if (manual.open && !panel.contains(event.target)) manual.open = false;
    });
    manual.addEventListener('keydown', (event) => {
        if (event.key !== 'Escape') return;
        manual.open = false;
        manual.querySelector('summary').focus();
    });
})();

document.querySelector('[data-toc-payment-note]')?.addEventListener('submit', async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const field = form.elements.note;
    const button = form.querySelector('button[type="submit"]');
    const status = form.querySelector('[role="status"]');
    const apiBase = window.TOC_CONFIG.apiBase;
    button.disabled = true;
    status.textContent = 'Saving…';
    try {
        const saved = await window.TOC.fetch(`${apiBase}/settings/payment-verification-note/`, {
            method: 'PUT',
            body: { note: field.value },
        });
        status.textContent = 'Note saved.';
        if (field.value.trim() === saved.note) field.value = saved.note;
    } catch (error) {
        status.textContent = error.message || 'Could not save the note.';
    } finally {
        button.disabled = false;
    }
});

// The catalog is server-scoped; local filtering makes switching immediate.
(() => {
    const switcher = document.querySelector('.toc-switcher');
    const search = switcher?.querySelector('[data-tournament-search]');
    if (!search) return;
    const options = Array.from(switcher.querySelectorAll('[data-tournament-option]'));
    search.addEventListener('input', () => {
        const query = search.value.trim().toLocaleLowerCase();
        let count = 0;
        for (const option of options) {
            option.hidden = !option.textContent.toLocaleLowerCase().includes(query);
            if (!option.hidden) count++;
        }
        switcher.querySelector('[data-tournament-no-results]').hidden = count > 0 || !options.length;
    });
    switcher.addEventListener('toggle', () => { if (switcher.open) search.focus(); });
    document.addEventListener('click', event => {
        if (switcher.open && !switcher.contains(event.target)) switcher.open = false;
    });
    switcher.addEventListener('keydown', event => {
        if (event.key === 'Escape') {
            switcher.open = false;
            switcher.querySelector('summary').focus();
        }
    });
})();
