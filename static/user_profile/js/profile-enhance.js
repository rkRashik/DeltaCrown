/* Public profile: card watermarks for everyone, and in-place photo/cover upload for the owner. */
(function () {
  "use strict";
  var root = document.querySelector(".profile-zenith-wrapper");
  if (!root) return;

  // Each section card shows its own header icon as a faint watermark.
  root.querySelectorAll(".glass-panel").forEach(function (panel) {
    var icon = panel.querySelector("h2 i[class*='fa-'], h3 i[class*='fa-']");
    if (!icon || panel.querySelector(".pp-ghost")) return;
    var ghost = document.createElement("span");
    ghost.className = "pp-ghost";
    ghost.setAttribute("aria-hidden", "true");
    var i = document.createElement("i");
    i.className = icon.className.replace(/\btext-[\w-\/]+/g, "");
    ghost.appendChild(i);
    panel.classList.add("pp-has-ghost");
    panel.prepend(ghost);
  });

  // Owner only: the template renders these controls only for the profile owner.
  // The CSRF cookie is HttpOnly in production, so read the token base.html puts in a meta tag.
  var meta = document.querySelector('meta[name="csrf-token"]');
  var csrf = meta ? meta.getAttribute("content") : "";
  root.querySelectorAll("[data-pp-upload]").forEach(function (btn) {
    var input = document.getElementById(btn.getAttribute("aria-controls"));
    if (!input) return;
    var label = btn.querySelector("[data-pp-upload-label]");
    var idle = label ? label.textContent : "";
    var hidden = label && label.classList.contains("sr-only");
    function fail(msg) {
      btn.disabled = false;
      if (!label) return;
      label.textContent = msg || "Upload failed, try again";
      if (hidden) { label.classList.remove("sr-only"); btn.classList.add("is-error"); }
      setTimeout(function () {
        label.textContent = idle;
        if (hidden) { label.classList.add("sr-only"); btn.classList.remove("is-error"); }
      }, 4000);
    }
    btn.addEventListener("click", function () { input.click(); });
    input.addEventListener("change", function () {
      var file = input.files && input.files[0];
      if (!file) return;
      var fd = new FormData();
      fd.append("media_type", btn.getAttribute("data-pp-upload"));
      fd.append("file", file);
      btn.disabled = true;
      if (label && !hidden) label.textContent = "Uploading…";
      btn.classList.add("is-busy");
      fetch(btn.getAttribute("data-url"), { method: "POST", body: fd, headers: { "X-CSRFToken": csrf }, credentials: "same-origin" })
        .then(function (r) { return r.json().catch(function () { return { success: false, error: "Upload failed" }; }); })
        .then(function (data) {
          if (data && data.success) { window.location.reload(); return; }
          fail(data && data.error);
        })
        .catch(function () { fail(); });
      input.value = "";
    });
  });
})();
