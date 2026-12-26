// Shell behaviour shared by the TOC and its tool pages.
window.lucide?.createIcons();
(() => {
    const menu = document.getElementById('toc-sidebar');
    const toggle = document.getElementById('toc-mobile-navigation');
    const label = document.getElementById('toc-location-label');
    const main = document.getElementById('toc-workspace-main');
    const all = (selector) => document.querySelectorAll(selector);

    function mark(links, active) {
        links.forEach((link) => {
            if (active(link)) link.setAttribute('aria-current', 'page');
            else link.removeAttribute('aria-current');
        });
    }

    document.addEventListener('toc:tab-changed', ({ detail: { tab } }) => {
        const current = menu.querySelector(`[data-tab="${CSS.escape(tab)}"]`);
        const section = current?.closest('[data-workspace-section]');
        const group = section?.dataset.workspaceSection;
        mark(menu.querySelectorAll('.toc-nav-btn'), (link) => link === current);
        mark(all('.tc-pills a'), (link) => link.dataset.tabLink === tab);
        mark(all('.tc-bottom a'), (link) => link.dataset.workspaceGroup === group);
        mark([toggle], () => !document.querySelector('.tc-bottom a[aria-current]'));
        all('[data-workspace-section]').forEach((el) => el.toggleAttribute('data-open', el === section));
        all('[data-workspace-pills]').forEach((el) => { el.hidden = el.dataset.workspacePills !== group; });
        document.querySelector('.tc-pills:not([hidden]) [aria-current]')?.scrollIntoView({ block: 'nearest', inline: 'center' });
        label.textContent = current ? current.firstChild.nodeType === 3 ? current.firstChild.textContent.trim() : section.querySelector('.tc-nav__item').childNodes[1].textContent.trim() : 'Overview';
        document.title = `${label.textContent} · ${window.TOC_CONFIG?.tournamentName || document.title.split(' · ').pop()}`;
        openMenu(false);
    });

    document.querySelector('.tc-pills:not([hidden]) [aria-current]')?.scrollIntoView({ block: 'nearest', inline: 'center' });

    function openMenu(open) {
        if (toggle.getAttribute('aria-expanded') === String(open)) return;
        menu.toggleAttribute('data-open', open);
        toggle.setAttribute('aria-expanded', String(open));
        main.inert = open;
        document.documentElement.style.overflow = open ? 'hidden' : '';
        if (open) menu.querySelector('[data-close-navigation]').focus();
        else toggle.focus({ preventScroll: true });
    }
    toggle.addEventListener('click', () => openMenu(true));
    menu.querySelector('[data-close-navigation]').addEventListener('click', () => openMenu(false));

    // Pop-up menus: one open at a time, closed by a click outside, a choice or Escape.
    const pops = Array.from(all('details[data-pop], .toc-switcher'));
    document.addEventListener('click', (event) => {
        pops.forEach((pop) => {
            if (pop.open && (!pop.contains(event.target) || event.target === pop || event.target.closest('.tc-menu__item'))) pop.open = false;
        });
        if (event.target.closest('[data-dismiss-notice]')) event.target.closest('.tc-notice').remove();
    });
    document.addEventListener('keydown', (event) => {
        if (event.key !== 'Escape') return;
        const pop = pops.find((item) => item.open);
        if (pop) {
            pop.open = false;
            pop.querySelector('summary').focus();
        } else openMenu(false);
    });
})();

(() => {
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
                    title: window.TOC_CONFIG.tournamentName,
                    url: publicLink.value,
                });
            } catch (error) {
                if (error.name !== 'AbortError') showManual(publicLink);
            }
        });
    }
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
})();

// A saved form stays closed until Edit is pressed, so nothing changes by accident.
// A screen calls TOC.lock(form) after it saved, or TOC.lock(form, true) when there is nothing saved yet.
// Screens that draw their own fields put them back on "toc:cancel".
(() => {
    const TOC = window.TOC ||= {};
    const saveOf = (form) => form.querySelector(':is(.tc-form-foot, .tc-savebar) > button[type="submit"]');

    TOC.lock = (form, open = false) => {
        const save = saveOf(form);
        const hadFocus = save.parentElement.contains(document.activeElement);
        form.toggleAttribute('data-editing', open);
        form.querySelectorAll('.tc-lock').forEach((part) => { part.disabled = !open; });
        form.querySelectorAll('.tournament-editor-body').forEach((editor) => { editor.contentEditable = open; });
        form.querySelectorAll('input[type="datetime-local"]').forEach((input) => { input.toggleAttribute('data-empty', !input.value); });
        const [edit, cancel] = save.parentElement.querySelectorAll('[data-lock-button]');
        edit.hidden = open;
        cancel.hidden = save.hidden = !open;
        if (hadFocus) (open ? cancel : edit).focus({ preventScroll: true });
    };

    document.querySelectorAll('form[data-lock]').forEach((form) => {
        const save = saveOf(form);
        // Everything but the save line goes into fieldsets the browser can switch off.
        if (!form.querySelector('.tc-lock')) {
            for (let node = save.parentElement; node !== form; node = node.parentElement) {
                const before = [];
                const after = [];
                let side = before;
                [...node.parentElement.childNodes].forEach((item) => { if (item === node) side = after; else side.push(item); });
                [before, after].filter((items) => items.some((item) => item.nodeType === 1)).forEach((items) => {
                    const part = Object.assign(document.createElement('fieldset'), { className: 'tc-lock' });
                    items[0].before(part);
                    part.append(...items);
                });
            }
        }
        form.querySelectorAll('input, textarea').forEach((input) => { input.placeholder ||= ' '; });  // lets the styles find an empty field

        let kept = [];
        const button = (label, icon) => {
            const node = Object.assign(document.createElement('button'), { type: 'button', className: 'tc-btn', innerHTML: `${icon ? `<i data-lucide="${icon}" aria-hidden="true"></i>` : ''}${label}` });
            node.dataset.lockButton = '';
            if (save.dataset.capRequire) node.dataset.capRequire = save.dataset.capRequire;
            save.before(node);
            return node;
        };
        button('Edit', 'pencil').addEventListener('click', () => {
            kept = [...[...form.elements].map((input) => [input, input.type === 'checkbox' || input.type === 'radio' ? 'checked' : 'value']),
                ...[...form.querySelectorAll('.tournament-editor-body')].map((editor) => [editor, 'innerHTML'])].map(([item, key]) => [item, key, item[key]]);
            TOC.lock(form, true);
        });
        button('Cancel').addEventListener('click', () => {
            kept.forEach(([item, key, value]) => { if (item[key] !== value) item[key] = value; });
            form.dispatchEvent(new Event('toc:cancel'));
            form.dispatchEvent(new Event('input', { bubbles: true }));
            TOC.lock(form);
        });
        TOC.lock(form, form.dataset.lock === 'open');
    });
    window.lucide?.createIcons();
})();
