/* First-visit profile setup: photo, cover, name and bio, country. Each step saves on its own. */
(function () {
  "use strict";
  var dlg = document.getElementById("ps-dialog");
  if (!dlg || typeof dlg.showModal !== "function") return;
  var meta = document.querySelector('meta[name="csrf-token"]');
  var csrf = meta ? meta.getAttribute("content") : "";
  var steps = dlg.querySelectorAll(".ps-step");
  var LAST_INPUT = 4;
  var at = 1;
  var changed = false;
  var next = dlg.querySelector("[data-ps-next]");
  var skip = dlg.querySelector("[data-ps-skip]");

  function err(msg) {
    var p = steps[at - 1].querySelector(".ps-err");
    if (!p) return;
    p.textContent = msg || "";
    p.hidden = !msg;
  }

  function show(n) {
    at = n;
    steps.forEach(function (s) { s.classList.toggle("is-on", +s.dataset.step === n); });
    var done = n > LAST_INPUT;
    dlg.querySelector(".ps-count").textContent = done ? "All done" : "Step " + n + " of " + LAST_INPUT;
    dlg.querySelector(".ps-bar span").style.width = (Math.min(n, LAST_INPUT + 1) - 1) / LAST_INPUT * 100 + "%";
    skip.hidden = done;
    next.textContent = done ? "View my profile" : n === LAST_INPUT ? "Finish" : "Continue";
    var focusable = steps[n - 1].querySelector("input:not([type=file]), select, textarea, .ps-pick");
    if (focusable) focusable.focus();
  }

  function busy(on) { next.disabled = on; next.classList.toggle("is-busy", on); }

  function post(url, fd) {
    return fetch(url, { method: "POST", body: fd, headers: { "X-CSRFToken": csrf }, credentials: "same-origin" })
      .then(function (r) { return r.json().catch(function () { return { success: false }; }); });
  }

  // Photo and cover: upload as soon as a file is picked, preview the saved image.
  dlg.querySelectorAll("[data-ps-pick]").forEach(function (btn) {
    var kind = btn.dataset.psPick;
    var input = dlg.querySelector('[data-ps-file="' + kind + '"]');
    btn.addEventListener("click", function () { input.click(); });
    input.addEventListener("change", function () {
      var file = input.files && input.files[0];
      if (!file) return;
      var fd = new FormData();
      fd.append("media_type", kind);
      fd.append("file", file);
      var label = btn.querySelector("span");
      label.textContent = "Uploading…";
      btn.disabled = true; busy(true); err("");
      post(dlg.dataset.uploadUrl, fd).then(function (data) {
        btn.disabled = false; busy(false);
        if (!data.success) { label.textContent = "Try another image"; err(data.error || "Upload failed, try again."); return; }
        changed = true;
        var img = dlg.querySelector(kind === "avatar" ? "[data-ps-avatar]" : "[data-ps-cover]");
        img.src = data.avatar_url || data.banner_url || data.url || URL.createObjectURL(file);
        img.hidden = false;
        if (img.nextElementSibling) img.nextElementSibling.hidden = true;
        label.textContent = kind === "avatar" ? "Change photo" : "Change cover";
      }).catch(function () { btn.disabled = false; busy(false); label.textContent = "Try again"; err("Upload failed, check your connection."); });
    });
  });

  var bio = dlg.querySelector("#ps-bio");
  bio.addEventListener("input", function () { dlg.querySelector("[data-ps-left]").textContent = bio.value.length; });

  // Steps 3 and 4 save through the same endpoint as Settings > Profile.
  function saveBasics(withCountry) {
    var name = dlg.querySelector("#ps-name").value.trim();
    if (!name) { err("Add a display name to continue."); return Promise.resolve(false); }
    var fd = new FormData();
    fd.append("display_name", name);
    fd.append("bio", bio.value.trim());
    if (withCountry) fd.append("country", dlg.querySelector("#ps-country").value);
    busy(true); err("");
    return post(dlg.dataset.saveUrl, fd).then(function (data) {
      busy(false);
      if (!data.success) { err(data.error || "Could not save, try again."); return false; }
      changed = true;
      return true;
    }).catch(function () { busy(false); err("Could not save, check your connection."); return false; });
  }

  function finish() { dlg.close(); if (changed) window.location.reload(); }

  next.addEventListener("click", function () {
    if (at > LAST_INPUT) { finish(); return; }
    if (at === 3 || at === 4) {
      saveBasics(at === 4).then(function (ok) { if (ok) show(at + 1); });
      return;
    }
    show(at + 1);
  });
  skip.addEventListener("click", function () { err(""); show(at + 1); });
  dlg.querySelector("[data-ps-close]").addEventListener("click", finish);
  dlg.addEventListener("cancel", function (e) { e.preventDefault(); finish(); });

  dlg.showModal();
  show(1);
})();
