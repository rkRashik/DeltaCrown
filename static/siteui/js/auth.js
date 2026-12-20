// Password show/hide
(function(){
  document.addEventListener("click", (e)=>{
    const btn = e.target.closest("[data-toggle-password]");
    if (!btn) return;
    const inputId = btn.getAttribute("data-toggle-password");
    const input = document.getElementById(inputId);
    if (!input) return;
    const t = input.getAttribute("type") === "password" ? "text" : "password";
    input.setAttribute("type", t);
    btn.setAttribute("aria-pressed", t === "text" ? "true" : "false");
  });
})();

// Legacy toast removed - now using DC.toast from notifications.js
// Kept for backward compatibility, but redirects to new system
window.dcToast = (msg) => {
  if (window.DC && DC.toast) {
    DC.toast.info(msg);
  } else {
    console.warn('Toast system not loaded');
  }
};

/* OwnLobby account pages: password show/hide, submitting state, numeric code input.
   Progressive enhancement only; every form still posts normally without this file. */
(function () {
  'use strict';

  document.querySelectorAll('[data-auth-pw]').forEach(function (wrap) {
    var input = wrap.querySelector('input');
    var btn = wrap.querySelector('.auth-pw__toggle');
    if (!input || !btn) return;
    btn.hidden = false;
    btn.addEventListener('click', function () {
      var show = input.type === 'password';
      input.type = show ? 'text' : 'password';
      btn.textContent = show ? 'Hide' : 'Show';
      btn.setAttribute('aria-pressed', show ? 'true' : 'false');
      btn.setAttribute('aria-label', (show ? 'Hide ' : 'Show ') + (btn.getAttribute('data-label') || 'password'));
    });
  });

  // Signup: live password strength line (length, mixed case, digit, symbol).
  document.querySelectorAll('[data-auth-meter]').forEach(function (wrap) {
    var input = wrap.querySelector('input');
    if (!input) return;
    var meter = document.createElement('div');
    meter.className = 'auth-meter';
    meter.setAttribute('aria-live', 'polite');
    meter.innerHTML = '<svg viewBox="0 0 400 10" preserveAspectRatio="none" aria-hidden="true"><path/></svg><p class="auth-meter__t"></p>';
    wrap.insertAdjacentElement('afterend', meter);
    var text = meter.querySelector('.auth-meter__t');
    var words = ['', 'Weak. Make it longer.', 'Getting there. Add a number or symbol.', 'Strong. Long beats clever.'];
    input.addEventListener('input', function () {
      var v = input.value, n = 0;
      if (!v) { meter.classList.remove('is-on'); meter.removeAttribute('data-s'); text.textContent = ''; return; }
      if (v.length >= 8) n++;
      if (/[a-z]/.test(v) && /[A-Z]/.test(v)) n++;
      if (/\d/.test(v)) n++;
      if (/[^A-Za-z0-9]/.test(v) || v.length >= 12) n++;
      var s = v.length < 8 ? 1 : n >= 4 ? 3 : n >= 3 ? 2 : 1;
      meter.classList.add('is-on');
      meter.setAttribute('data-s', s);
      text.textContent = words[s];
    });
  });

  // Live check mark once a field looks valid; the form card also gets a "ready" glow when all required fields are.
  document.querySelectorAll('form[data-auth-form] .form-group').forEach(function (group) {
    var input = group.querySelector('input:not([type=hidden]):not([type=checkbox])');
    if (!input || !input.required) return;
    var tick = document.createElement('span');
    tick.className = 'auth-tick';
    tick.setAttribute('aria-hidden', 'true');
    tick.innerHTML = '<svg viewBox="0 0 20 20"><path d="M4 10.5l4 4 8-9"/></svg>';
    group.appendChild(tick);
    var form = input.form;
    var check = function () {
      var ok = input.checkValidity() && input.value.length > 0;
      group.classList.toggle('is-valid', ok);
      form.classList.toggle('is-ready', Array.prototype.every.call(form.querySelectorAll('input[required]:not([type=checkbox])'), function (i) { return i.checkValidity() && i.value; }));
    };
    input.addEventListener('input', check);
    check();
  });

  document.querySelectorAll('form[data-auth-form]').forEach(function (form) {
    form.addEventListener('submit', function () {
      var btn = form.querySelector('button[type="submit"].btn-auth');
      if (!btn || btn.getAttribute('aria-busy') === 'true') return;
      var busy = btn.getAttribute('data-busy-text');
      btn.setAttribute('aria-busy', 'true');
      if (busy) btn.textContent = busy;
      // Disable after the browser has captured the submit so the POST still goes out once.
      setTimeout(function () { btn.disabled = true; }, 0);
    });
  });

  // Back/forward cache restores the page with the busy state still set.
  window.addEventListener('pageshow', function (e) {
    if (!e.persisted) return;
    document.querySelectorAll('button.btn-auth[aria-busy="true"]').forEach(function (btn) {
      btn.disabled = false;
      btn.removeAttribute('aria-busy');
      if (btn.getAttribute('data-idle-text')) btn.textContent = btn.getAttribute('data-idle-text');
    });
  });

  // After a failed submit, put the keyboard on the first field that needs attention.
  var bad = document.querySelector('.auth-form [aria-invalid="true"], .auth-form input.form-input[aria-invalid="true"]');
  if (bad) bad.focus();

  document.querySelectorAll('input[data-digits-only]').forEach(function (input) {
    input.addEventListener('input', function () {
      var clean = input.value.replace(/\D/g, '').slice(0, input.maxLength > 0 ? input.maxLength : 12);
      if (clean !== input.value) input.value = clean;
    });
  });

  document.querySelectorAll('[data-copy-link]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var url = btn.getAttribute('data-copy-link') || window.location.href;
      var copiedLabel = btn.getAttribute('data-copied-text') || 'Link copied!';
      var original = btn.textContent;
      function done() {
        btn.textContent = copiedLabel;
        setTimeout(function () { btn.textContent = original; }, 2600);
      }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(url).then(done).catch(function () {
          fallbackCopy(url);
          done();
        });
      } else {
        fallbackCopy(url);
        done();
      }
    });
  });

  function fallbackCopy(text) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); } catch (_) {}
    document.body.removeChild(ta);
  }
})();
