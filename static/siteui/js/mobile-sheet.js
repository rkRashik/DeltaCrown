(() => {
    if (!window.HTMLDialogElement || !HTMLDialogElement.prototype.showModal) return;

    const stateKey = 'olMobileSheet';
    const viewport = window.visualViewport;
    let active;
    let afterBack;

    function fitViewport() {
        if (!active || !viewport) return;
        active.sheet.style.setProperty('--sheet-vv-height', `${viewport.height}px`);
        active.sheet.style.setProperty('--sheet-vv-top', `${viewport.offsetTop}px`);
    }

    function filterOptions(sheet) {
        const search = sheet.querySelector('[data-sheet-search]');
        if (!search) return;
        const query = search.value.trim().toLowerCase();
        let matches = 0;
        for (const option of sheet.querySelectorAll('[data-sheet-option]')) {
            option.hidden = query !== '' && !option.dataset.sheetOption.toLowerCase().includes(query);
            if (!option.hidden) matches += 1;
        }
        sheet.querySelector('[data-sheet-empty]').hidden = matches > 0;
        sheet.querySelector('.ol-sheet__body').scrollTop = 0;
    }

    function open(trigger) {
        const sheet = document.getElementById(trigger.dataset.sheetOpen);
        if (!sheet || active || !trigger.getClientRects().length) return;

        const scrollY = window.scrollY;
        const properties = ['position', 'top', 'width', 'overflow'];
        const previousStyles = properties.map(property => document.body.style.getPropertyValue(property));
        active = { sheet, trigger, scrollY, properties, previousStyles, url: location.href };
        Object.assign(document.body.style, {
            position: 'fixed', top: `-${scrollY}px`, width: '100%', overflow: 'hidden'
        });
        fitViewport();
        viewport?.addEventListener('resize', fitViewport);
        viewport?.addEventListener('scroll', fitViewport);

        const search = sheet.querySelector('[data-sheet-search]');
        if (search) search.value = '';
        filterOptions(sheet);
        sheet.showModal();
        sheet.querySelector('.ol-sheet__body').scrollTop = 0;
        trigger.setAttribute('aria-expanded', 'true');
    }

    function close() {
        if (!active || active.sheet.classList.contains('is-closing')) return;
        const { sheet, trigger, scrollY, properties, previousStyles } = active;
        // Keep keyboard focus and the scroll lock inside the modal until its exit finishes.
        sheet.classList.add('is-closing');
        const finish = () => {
            active = null;
            sheet.close();
            sheet.classList.remove('is-closing');
            viewport?.removeEventListener('resize', fitViewport);
            viewport?.removeEventListener('scroll', fitViewport);
            properties.forEach((property, index) => document.body.style.setProperty(property, previousStyles[index]));
            window.scrollTo({ top: scrollY, behavior: 'instant' });
            trigger.setAttribute('aria-expanded', 'false');
            trigger.focus({ preventScroll: true });
            // Entries traversed with Forward can reach the modal again during the exit.
            if (history.state?.[stateKey] === sheet.id) open(trigger);
        };
        const animation = sheet.getAnimations()[0];
        if (animation) animation.finished.then(finish, finish);
        else finish();
    }

    function dismiss(callback) {
        if (active && history.state?.[stateKey] === active.sheet.id) {
            if (afterBack) return;
            afterBack = callback || (() => {});
            history.back();
        } else {
            close();
            callback?.();
        }
    }

    window.OwnLobbySheets = { commit: dismiss };

    document.addEventListener('click', event => {
        const trigger = event.target.closest('[data-sheet-open]');
        if (trigger && !active) {
            open(trigger);
            if (active) history.pushState({ ...history.state, [stateKey]: active.sheet.id }, '');
            return;
        }
        if (!active) return;
        if (event.target === active.sheet || event.target.closest('[data-sheet-close]')) {
            dismiss();
            return;
        }
        const option = event.target.closest('a[data-sheet-navigate]');
        if (option && event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
            event.preventDefault();
            if (option.hasAttribute('aria-current')) dismiss();
            else location.replace(option.href);
        }
    });

    document.addEventListener('cancel', event => {
        if (event.target !== active?.sheet) return;
        event.preventDefault();
        dismiss();
    }, true);

    document.addEventListener('keydown', event => {
        if (!active || event.key !== 'Escape' || event.isComposing) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        dismiss();
    }, true);

    document.addEventListener('input', event => {
        if (active && event.target.matches('[data-sheet-search]')) filterOptions(active.sheet);
    });

    document.addEventListener('submit', event => {
        if (!active || !event.target.matches('[data-sheet-submit]')) return;
        event.preventDefault();
        const url = new URL(event.target.action);
        const params = new URLSearchParams(new FormData(event.target));
        for (const field of event.target.querySelectorAll('[data-sheet-omit-empty]')) {
            if (field.value === '') params.delete(field.name);
        }
        url.search = params;
        location.replace(url);
    });

    window.addEventListener('popstate', event => {
        const id = event.state?.[stateKey];
        if (active && !id) {
            // The underlying page and its filters have not changed.
            if (active.url === location.href) event.stopImmediatePropagation();
            const callback = afterBack;
            afterBack = null;
            close();
            callback?.();
        } else if (id && !active) {
            const trigger = [...document.querySelectorAll('[data-sheet-open]')].find(button => button.dataset.sheetOpen === id && button.getClientRects().length);
            if (trigger) {
                event.stopImmediatePropagation();
                open(trigger);
            }
        }
    }, true);

    window.addEventListener('resize', () => {
        if (active && !active.trigger.getClientRects().length) dismiss();
    });

    // A reload on the transient entry starts with a usable, closed page.
    if (history.state?.[stateKey]) {
        const state = { ...history.state };
        delete state[stateKey];
        history.replaceState(state, '');
    }
})();
