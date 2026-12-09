/* Quick Join (CL-02): busy state on submit (stops double taps on slow links), digits-only code, copy link. */
(function () {
  document.addEventListener('submit', function (event) {
    var form = event.target;
    if (!form.matches('[data-qj-form]')) return;
    if (form.dataset.sent === '1') { event.preventDefault(); return; }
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

  // A back/forward cache restore must not leave a form stuck in its busy state.
  window.addEventListener('pageshow', function () {
    document.querySelectorAll('[data-qj-form][data-sent]').forEach(function (form) { delete form.dataset.sent; });
  });

  document.querySelectorAll('[data-digits]').forEach(function (input) {
    input.addEventListener('input', function () {
      var digits = input.value.replace(/\D/g, '').slice(0, 6);
      if (digits !== input.value) input.value = digits;
    });
  });

  // Competition: show a bracket screenshot next to the pair picker. Local only, never uploaded.
  document.querySelectorAll('.qj-shot input[type="file"]').forEach(function (input) {
    input.addEventListener('change', function () {
      var file = input.files && input.files[0];
      input.closest('.qj-shot').classList.toggle('has-file', !!file);
      var img = input.dataset.preview && document.getElementById(input.dataset.preview);
      if (!img) return;
      if (img.src) URL.revokeObjectURL(img.src);
      img.hidden = !file;
      if (file) img.src = URL.createObjectURL(file);
    });
  });

  document.querySelectorAll('[data-copy]').forEach(function (button) {
    button.addEventListener('click', function () {
      var done = function () { button.textContent = button.dataset.copied; };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(button.dataset.copy).then(done, function () {});
      }
    });
  });
})();
