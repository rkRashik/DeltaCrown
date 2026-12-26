// Registration form: which details players give, and the organizer's own questions.
(() => {
    const TOGGLES = {
        solo: [['enable_age_field', 'Age'], ['enable_country_field', 'Country or region'], ['enable_platform_field', 'Platform and server'],
            ['enable_rank_field', 'Rank'], ['enable_phone_field', 'Phone'], ['enable_discord_field', 'Discord'],
            ['enable_preferred_contact_field', 'Preferred contact']],
        team: [['enable_team_logo_upload', 'Team logo'], ['enable_team_banner_upload', 'Team banner'], ['enable_team_bio', 'Team bio'],
            ['enable_captain_whatsapp_field', 'Captain WhatsApp'], ['enable_captain_phone_field', 'Captain phone'],
            ['enable_captain_discord_field', 'Captain Discord'], ['enable_preferred_communication', 'Preferred channel']],
        payment: [['enable_payment_mobile_number_field', 'Sender number'], ['enable_payment_screenshot_field', 'Payment screenshot'],
            ['enable_payment_notes_field', 'Payment notes']],
    };
    const STATES = { required: 'Required', optional: 'Optional', hidden: 'Not asked' };
    const $ = (id) => document.getElementById(`reg-${id}`);
    const form = $('form');
    const el = (tag, props = {}, ...children) => {
        const node = Object.assign(document.createElement(tag), props);
        node.append(...children);
        return node;
    };
    const icon = (name) => { const node = el('i'); node.dataset.lucide = name; return node; };
    const select = (value, options, label) => {
        const node = el('select', { className: 'tc-input', ariaLabel: label }, ...options.map(([v, t]) => el('option', { value: v, textContent: t })));
        node.value = value;
        return node;
    };
    const slug = (text) => text.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 40);
    let config = null, questions = [], dirty = false, saved = '';

    function status(message, bad = false) { $('status').textContent = message; $('status').classList.toggle('tc-error', bad); }
    function changed() { dirty = true; $('save').disabled = false; status('Not saved yet'); preview(); }

    function renderFields() {
        const rows = config.player_fields;
        $('details').hidden = !rows.length;
        $('details-note').textContent = config.fields_locked
            ? 'These are fixed now, because sign-ups have opened.'
            : 'Asked on Quick Join and on the full form.';
        $('fields').replaceChildren(...rows.map((field) => {
            const control = select(field.state, Object.entries(STATES), field.label);
            control.classList.add('tc-row__field', 'is-short');
            control.disabled = field.fixed || config.fields_locked;
            control.onchange = () => { field.state = control.value; changed(); };
            const name = el('span', { className: 'tc-row__main' }, el('strong', { textContent: field.label }));
            if (field.fixed) name.append(el('small', { textContent: 'The game needs this' }));
            return el('div', { className: 'tc-row' }, name, control);
        }));
    }

    function renderQuestions() {
        if (!questions.length) {
            $('questions').replaceChildren(el('div', { className: 'tc-empty' }, el('strong', { textContent: 'No extra questions' }), el('p', { textContent: 'Add one if you need something else, such as a phone number.' })));
            return;
        }
        $('questions').replaceChildren(...questions.map((question, index) => {
            const input = (key, label, placeholder = '') => {
                const node = el('input', { className: 'tc-input', value: question[key] || '', placeholder, maxLength: 120 });
                node.oninput = () => { question[key] = node.value; changed(); };
                return el('label', { className: 'tc-field' }, el('span', { textContent: label }), node);
            };
            const type = select(question.type || 'text', [['text', 'Text'], ['tel', 'Phone'], ['email', 'Email'], ['url', 'Link']], 'Answer type');
            type.onchange = () => { question.type = type.value; changed(); };
            const required = el('input', { type: 'checkbox', className: 'tc-check', checked: !!question.required });
            required.onchange = () => { question.required = required.checked; changed(); };
            const move = (step) => { questions.splice(index + step, 0, questions.splice(index, 1)[0]); renderQuestions(); changed(); };
            const button = (label, name, disabled, onclick) => el('button', { type: 'button', className: 'tc-icon-btn', ariaLabel: label, title: label, disabled, onclick }, icon(name));
            return el('div', { className: 'tc-question' },
                el('div', { className: 'tc-form-row is-three' }, input('label', 'Question'),
                    el('label', { className: 'tc-field' }, el('span', { textContent: 'Answer type' }), type), input('placeholder', 'Example answer')),
                el('div', { className: 'tc-form-foot' }, el('label', { className: 'tc-check-label' }, required, 'Required'),
                    el('span', { className: 'tc-row__actions' }, button('Move up', 'arrow-up', index === 0, () => move(-1)),
                        button('Move down', 'arrow-down', index === questions.length - 1, () => move(1)),
                        button('Remove question', 'trash-2', false, () => { questions.splice(index, 1); renderQuestions(); changed(); }))));
        }));
        window.lucide?.createIcons();
    }

    function renderToggles() {
        const groups = [config.solo ? 'solo' : 'team'].concat(config.has_entry_fee ? ['payment'] : []);
        $('toggles').replaceChildren(...groups.flatMap((group) => TOGGLES[group]).map(([key, label]) => {
            const box = el('input', { type: 'checkbox', className: 'toc-switch', role: 'switch', checked: !!config[key] });
            box.onchange = () => { config[key] = box.checked; changed(); };
            return el('label', { className: 'tc-option' }, el('strong', { textContent: label }), box);
        }));
    }

    function preview() {
        const full = !config.solo || config.has_entry_fee || config.quick_join === 'full_form'
            || questions.some((q) => q.required && (q.key || slug(q.label || '')) !== 'email');
        $('mode').textContent = full ? 'Players fill in the full form.' : 'Quick Join: sign in, then one short screen.';
        const items = config.player_fields.filter((f) => f.state !== 'hidden').map((f) => [f.label, f.state])
            .concat(questions.filter((q) => q.label).map((q) => [q.label, q.required ? 'required' : 'optional']));
        $('preview').replaceChildren(...[['Email or Google sign-in', 'required'], ...items, ['Agree to the rules', 'required']]
            .map(([label, state]) => el('div', {}, el('dt', { textContent: label }), el('dd', { textContent: STATES[state] }))));
    }

    function apply(data) {
        config = data;
        saved = JSON.stringify(data);
        questions = (data.communication_channels || []).map((q) => ({ ...q }));
        $('passport').textContent = data.passport_required
            ? 'A Game Passport is needed too, so the game ID is checked.'
            : 'A Game Passport is not needed. Game details are saved with the sign-up only.';
        renderFields(); renderQuestions(); renderToggles(); preview();
        dirty = false;
        $('save').disabled = true;
    }

    async function send(options) {
        const response = await fetch(form.dataset.api, { credentials: 'same-origin', ...options });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.error || data.detail || 'That did not work. Try again.');
        return data;
    }

    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        const payload = {
            communication_channels: questions.filter((q) => (q.label || '').trim())
                .map((q) => ({ ...q, key: slug(q.key || q.label) || 'question', placeholder: q.placeholder || '' })),
            identity_field_states: Object.fromEntries(config.player_fields.map((f) => [f.name, f.state])),
        };
        Object.values(TOGGLES).flat().forEach(([key]) => { if (key in config) payload[key] = !!config[key]; });
        const keys = payload.communication_channels.map((q) => q.key);
        if (new Set(keys).size !== keys.length) { status('Two questions are the same. Change one of them.', true); return; }
        $('save').setAttribute('aria-busy', 'true');
        try {
            const data = await send({ method: 'PUT', body: JSON.stringify(payload),
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': form.elements.csrfmiddlewaretoken.value } });
            apply(data.configuration);
            status('Saved');
            window.TOC.lock(form);
        } catch (error) {
            status(error.message, true);
        } finally {
            $('save').removeAttribute('aria-busy');
        }
    });
    $('add').onclick = () => {
        questions.push({ key: '', label: '', placeholder: '', type: 'text', required: false });
        renderQuestions(); changed();
        $('questions').lastElementChild.querySelector('input').focus();
    };
    form.addEventListener('toc:cancel', () => { apply(JSON.parse(saved)); status(''); });
    window.addEventListener('beforeunload', (event) => { if (dirty) event.preventDefault(); });
    send().then((data) => { apply(data); status(''); }).catch((error) => status(error.message, true));
})();
