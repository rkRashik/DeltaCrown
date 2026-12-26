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
    const askPens = (box) => {
        const [s1, s2] = box.querySelectorAll('[name="s1"], [name="s2"]');
        const level = () => { box.querySelector('[data-pens]').hidden = !s1.value || s1.value !== s2.value; };
        box.addEventListener('input', level);
        level();
    };
    document.querySelectorAll('form[data-result]').forEach(askPens);

    // Read the in-game bracket from a screenshot: fill the form in, never save it.
    const element = (tag, props = {}, ...children) => {
        const node = Object.assign(document.createElement(tag), props);
        node.append(...children);
        return node;
    };
    const score = (row, name, side, what) => element('input', {
        className: 'tc-input', type: 'number', name, min: 0, max: 99, inputMode: 'numeric',
        value: (name[0] === 's' ? row.score : row.pens)[side] ?? '', ariaLabel: `${row.names[side]} ${what}`,
    });
    const line = (row, left, right, names, what) => element('div', { className: 'tc-fixture__line' }, left,
        element('span', { className: 'tc-fixture__score' }, score(row, names[0], 0, what), element('span', { className: 'tc-vs', textContent: '–' }), score(row, names[1], 1, what)), right);
    const resultRow = (row) => {
        const pens = line(row, element('span', { className: 'tc-hint', textContent: 'Penalties' }), element('span'), ['p1', 'p2'], 'penalties');
        pens.dataset.pens = '';
        const box = element('div', { className: 'tc-fixture is-read' },
            element('input', { type: 'hidden', name: 'a', value: row.a }), element('input', { type: 'hidden', name: 'b', value: row.b }),
            line(row, element('strong', { textContent: row.names[0] }), element('strong', { textContent: row.names[1] }), ['s1', 's2'], 'goals'), pens);
        askPens(box);
        return box;
    };
    const fill = {
        pairs(form, data) {
            let done = 0;
            data.pairs.forEach((pair, i) => ['a', 'b'].forEach((side, k) => {
                const select = form.elements[side + i];
                if (select && pair[k]) { select.value = pair[k]; done += 1; }
            }));
            return done ? `${done} of ${form.elements.count.value * 2} names filled in. Check them, then save.` : '';
        },
        results(form, data) {
            form.querySelector('[data-read-rows]').replaceChildren(...data.results.map(resultRow));
            form.querySelector('.tc-form-foot').hidden = !data.results.length;
            const count = data.results.length;
            return count ? `${count} ${count === 1 ? 'result' : 'results'} read. Check the scores, then save.` : '';
        },
    };
    document.querySelectorAll('[data-read]').forEach((button) => {
        const { form } = button;
        const file = form.querySelector('input[type="file"]');
        const note = form.querySelector('[data-read-note]');
        const ready = () => { button.disabled = !file.files.length; };
        file.addEventListener('change', ready);
        ready();
        button.addEventListener('click', async () => {
            const body = new FormData();
            body.set('step', 'read');
            body.set('block', form.elements.block.value);
            body.set('screenshot', file.files[0]);
            button.setAttribute('aria-busy', 'true');
            note.textContent = 'Reading the screenshot. This takes a few seconds.';
            try {
                const response = await fetch(location.pathname, { method: 'POST', body, headers: { 'X-CSRFToken': form.elements.csrfmiddlewaretoken.value } });
                const data = await response.json();
                if (data.error) throw new Error(data.error);
                const said = fill[button.dataset.read](form, data) || 'Nothing usable was found on this screenshot. Enter it by hand.';
                note.textContent = data.unknown.length ? `${said} Not recognised: ${data.unknown.join(', ')}.` : said;
            } catch (error) {
                note.textContent = error instanceof SyntaxError || error instanceof TypeError ? 'The screenshot could not be read. Check your connection and try again.' : error.message;
            }
            button.removeAttribute('aria-busy');
        });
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
