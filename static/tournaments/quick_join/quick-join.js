/* Quick Join (CL-02): busy state on submit (stops double taps on slow links), digits-only code, copy link. */
(function () {
  document.addEventListener('submit', function (event) {
    var form = event.target;
    if (!form.matches('[data-qj-form]')) return;
    if (form.dataset.sent === '1') { event.preventDefault(); return; }
    var offline = document.querySelector('[data-offline]');
    if (offline && !navigator.onLine) { // the browser error page would lose what they typed
      event.preventDefault();
      var note = form.querySelector('[data-offline-note]') || form.appendChild(document.createElement('p'));
      note.setAttribute('data-offline-note', ''); note.setAttribute('role', 'alert');
      note.className = 'qj-alert qj-alert--error'; note.textContent = offline.dataset.offline;
      return;
    }
    form.dataset.sent = '1';
    var button = form.querySelector('[type="submit"]');
    if (button && button.dataset.busy) {
      var idle = button.innerHTML;
      button.setAttribute('aria-busy', 'true');
      button.textContent = button.dataset.busy;
      // Slow or dropped connection: allow a retry instead of a dead button. Server steps are idempotent.
      setTimeout(function () {
        delete form.dataset.sent;
        button.removeAttribute('aria-busy');
        button.innerHTML = idle;
      }, 15000);
    }
  });

  // Server-side field errors: put the player on the first one.
  var invalid = document.querySelector('.qj-join [aria-invalid="true"]');
  if (invalid) invalid.focus({ preventScroll: false });

  // A back/forward cache restore must not leave a form stuck in its busy state.
  window.addEventListener('pageshow', function () {
    document.querySelectorAll('[data-qj-form][data-sent]').forEach(function (form) { delete form.dataset.sent; });
  });

  // "Keep me signed in" for the Google route: the choice rides along as ?keep=1.
  var keepBox = document.querySelector('[data-google-keep]'), gLink = document.querySelector('[data-google]');
  if (keepBox && gLink) {
    var gBase = gLink.getAttribute('href');
    keepBox.addEventListener('change', function () { gLink.setAttribute('href', keepBox.checked ? gBase + '&keep=1' : gBase); });
  }

  // Code box: keep digits only, accept a pasted "123 456" / "Code: 123-456", and submit once all 6 are in.
  document.querySelectorAll('[data-digits]').forEach(function (input) {
    var form = input.form;
    function take(text) {
      var digits = (text || '').replace(/\D/g, '').slice(0, 6);
      input.value = digits;
      if (digits.length === 6 && form && form.hasAttribute('data-autosubmit') && form.dataset.sent !== '1') {
        if (form.requestSubmit) form.requestSubmit(); else form.submit();
      }
    }
    input.addEventListener('input', function () { take(input.value); });
    input.addEventListener('paste', function (event) {
      var text = event.clipboardData && event.clipboardData.getData('text');
      if (text) { event.preventDefault(); take(text); }
    });
    // Back from the mail app: put the cursor back in the box so the paste/autofill suggestion is one tap away.
    document.addEventListener('visibilitychange', function () { if (!document.hidden && !input.value) input.focus(); });
  });

  // "New code in 28s": the server enforces the wait; this just shows it.
  document.querySelectorAll('[data-wait]').forEach(function (button) {
    var left = parseInt(button.dataset.wait, 10) || 0;
    var label = button.querySelector('[data-wait-label]');
    if (left <= 0) return;
    button.disabled = true;
    var timer = setInterval(function () {
      left -= 1;
      if (left <= 0) { clearInterval(timer); button.disabled = false; label.textContent = label.dataset.idle; return; }
      label.textContent = label.dataset.idle + ' in ' + left + 's';
    }, 1000);
  });

  // Interrupted flow: the browser may drop this tab while the player is in their mail or game app.
  // Plain answers (game ID, in-game name, Messenger name) are kept on this device until they have joined.
  document.querySelectorAll('[data-draft]').forEach(function (form) {
    var key = form.dataset.draft, store;
    try { store = window.localStorage; store.getItem(key); } catch (e) { return; }
    var fields = form.querySelectorAll('input:not([type=checkbox]):not([type=hidden]), select');
    try {
      var saved = JSON.parse(store.getItem(key) || '{}');
      fields.forEach(function (f) { if (!f.value && saved[f.name]) f.value = saved[f.name]; });
    } catch (e) {}
    form.addEventListener('input', function () {
      var data = {};
      fields.forEach(function (f) { if (f.value) data[f.name] = f.value; });
      try { store.setItem(key, JSON.stringify(data)); } catch (e) {}
    });
  });
  document.querySelectorAll('[data-draft-clear]').forEach(function (el) {
    try { window.localStorage.removeItem(el.dataset.draftClear); } catch (e) {}
  });

  // Competition: show a bracket screenshot next to the pair picker. Local only, never uploaded.
  document.querySelectorAll('.qj-shot input[type="file"]').forEach(function (input) {
    input.addEventListener('change', function () {
      var file = input.files && input.files[0];
      input.closest('.qj-shot').classList.toggle('has-file', !!file);
      var preview = input.dataset.preview && document.getElementById(input.dataset.preview);
      if (!preview) return;
      var oldImage = preview.querySelector('img');
      if (oldImage) URL.revokeObjectURL(oldImage.src);
      preview.replaceChildren();
      if (!file) return;
      var image = document.createElement('img');
      image.className = 'qj-shot__img';
      image.alt = 'In-game bracket screenshot, visible on this device';
      image.src = URL.createObjectURL(file);
      preview.append(image);
    });
  });

  document.querySelectorAll('[data-copy]').forEach(function (button) {
    button.addEventListener('click', async function () {
      try {
        await navigator.clipboard.writeText(button.dataset.copy);
        button.textContent = button.dataset.copied;
      } catch {
        var field = Array.from(document.querySelectorAll('input[readonly], textarea[readonly]')).find(function (input) {
          return input.value === button.dataset.copy;
        });
        if (field) {
          field.focus();
          field.select();
        }
        button.textContent = field ? 'Copy selected text' : 'Copy unavailable';
      }
    });
  });
})();
