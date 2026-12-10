(() => {
    const form = document.querySelector('[data-registration-form]');
    if (!form) return;
    const channels = Array.from(form.querySelectorAll('[data-registration-channel]'));
    const defaults = Array.from(form.querySelectorAll('input[name="default"]'));
    const save = form.querySelector('[data-save-channels]');

    function syncControls() {
        const enabled = new Set();
        channels.forEach((channel) => {
            const toggle = channel.querySelector('input[type="checkbox"]');
            channel.querySelector('[data-channel-state]').textContent = toggle.checked ? 'On' : 'Off';
            channel.toggleAttribute('data-enabled', toggle.checked);
            if (toggle.checked) enabled.add(toggle.name);
        });
        defaults.forEach((choice) => {
            choice.disabled = !enabled.has(choice.value);
            if (choice.disabled) choice.checked = false;
        });
        if (!defaults.some((choice) => choice.checked)) {
            const first = defaults.find((choice) => !choice.disabled);
            if (first) first.checked = true;
        }
        document.getElementById('gf-url').required = enabled.has('google_form');
        save.disabled = !enabled.size;
    }
    form.addEventListener('change', syncControls);
    form.querySelector('[data-confirm-rotate]')?.addEventListener('click', (event) => {
        if (!window.confirm('Replace the current Quick Join link? The old link will stop working.')) event.preventDefault();
    });
    syncControls();
    window.lucide?.createIcons();
})();
