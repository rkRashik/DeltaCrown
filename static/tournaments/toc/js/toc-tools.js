// The tool pages: plain forms the server answers with a new page.
(() => {
    // Progress on the button and no second send. A slow or dropped connection frees it again after 15 s.
    const free = (form) => {
        delete form.dataset.sent;
        form.querySelectorAll('[aria-busy]').forEach((button) => button.removeAttribute('aria-busy'));
    };
    document.addEventListener('submit', (event) => {
        const form = event.target;
        if (event.defaultPrevented || form.method !== 'post') return;
        if (form.dataset.sent) { event.preventDefault(); return; }
        form.dataset.sent = '1';
        event.submitter?.setAttribute('aria-busy', 'true');
        setTimeout(() => free(form), 15000);
    });
    window.addEventListener('pageshow', () => document.querySelectorAll('form[data-sent]').forEach(free));

    document.addEventListener('click', async (event) => {
        const button = event.target.closest('[data-copy]');
        if (!button) return;
        const label = button.querySelector('span');
        label.dataset.idle ??= label.textContent;
        try {
            await navigator.clipboard.writeText(button.dataset.copy);
            label.textContent = 'Copied';
        } catch {
            label.textContent = 'Copy failed';
        }
        setTimeout(() => { label.textContent = label.dataset.idle; }, 2000);
    });

    // A bracket screenshot to copy names from. It stays on this device.
    document.querySelectorAll('input[type="file"][data-preview]').forEach((input) => {
        input.addEventListener('change', () => {
            const box = document.getElementById(input.dataset.preview);
            const old = box.querySelector('img');
            if (old) URL.revokeObjectURL(old.src);
            box.replaceChildren();
            if (!input.files[0]) return;
            const image = new Image();
            image.alt = 'Your screenshot of the in-game bracket';
            image.src = URL.createObjectURL(input.files[0]);
            box.append(image);
        });
    });

    // Penalties are only asked for when the score is level.
    document.querySelectorAll('form[data-result]').forEach((form) => {
        const { s1, s2 } = form.elements;
        const level = () => { form.querySelector('[data-pens]').hidden = !s1.value || s1.value !== s2.value; };
        form.addEventListener('input', level);
        level();
    });

    // Ways to join: the event page can only open a way that is on.
    const ways = document.getElementById('ways-form');
    if (!ways) return;
    const defaults = Array.from(ways.querySelectorAll('input[name="default"]'));
    function sync() {
        defaults.forEach((choice) => {
            choice.disabled = !ways.elements[choice.value].checked;
            if (choice.disabled) choice.checked = false;
        });
        const open = defaults.filter((choice) => !choice.disabled);
        if (open.length && !open.some((choice) => choice.checked)) open[0].checked = true;
        ways.elements.google_form_url.required = ways.elements.google_form.checked;
        document.getElementById('ways-save').disabled = !open.length;
        document.getElementById('ways-none').hidden = open.length > 0;
    }
    ways.addEventListener('change', sync);
    sync();
})();
