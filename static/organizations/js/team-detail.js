/* Team page: tabs (hash-aware), follow, apply, withdraw, invites and share. No framework. */
(function () {
  "use strict";
  var root = document.querySelector("[data-td]");
  if (!root) return;
  var slug = root.dataset.teamSlug;
  var $ = function (s, c) { return (c || root).querySelector(s); };
  var $$ = function (s, c) { return Array.prototype.slice.call((c || root).querySelectorAll(s)); };

  function csrf() {
    var m = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  }
  function post(url, body) {
    return fetch(url, {
      method: "POST", credentials: "same-origin",
      headers: { "X-CSRFToken": csrf(), "X-Requested-With": "XMLHttpRequest", "Content-Type": "application/json" },
      body: body ? JSON.stringify(body) : undefined
    }).then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { return { ok: r.ok, status: r.status, data: d }; }); });
  }

  /* Tabs: the hash keeps a tab shareable and the back button honest. */
  function show(name, push) {
    if (!$('[data-td-panel="' + name + '"]')) name = "overview";
    $$("[data-td-panel]").forEach(function (p) { var on = p.dataset.tdPanel === name; p.hidden = !on; p.classList.toggle("is-on", on); });
    $$("[data-td-tabs] [data-td-tab]").forEach(function (t) { var on = t.dataset.tdTab === name; t.classList.toggle("is-on", on); t.setAttribute("aria-selected", on ? "true" : "false"); });
    var bar = $("[data-td-tabs]");
    var cur = bar && bar.querySelector(".is-on");
    if (cur && bar.scrollTo) bar.scrollTo({ left: cur.offsetLeft - 16, behavior: "smooth" });
    if (push) history.replaceState(null, "", name === "overview" ? location.pathname + location.search : "#" + name);
  }
  $$("[data-td-tab]").forEach(function (t) {
    t.addEventListener("click", function () {
      show(t.dataset.tdTab, true);
      var bar = $("[data-td-tabs]");
      if (bar && bar.getBoundingClientRect().top < 0) bar.scrollIntoView({ block: "start" });
    });
  });
  show((location.hash || "").replace("#", "") || "overview", false);

  /* Follow */
  $$("[data-td-follow]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      btn.disabled = true;
      post("/api/vnext/teams/" + encodeURIComponent(slug) + "/follow/").then(function (r) {
        if (r.status === 401) { location.href = "/account/login/?next=" + encodeURIComponent(location.pathname); return; }
        if (r.ok && r.data.success) {
          $$("[data-td-follow]").forEach(function (b) {
            b.setAttribute("aria-pressed", r.data.is_following ? "true" : "false");
            var t = b.querySelector("[data-td-follow-t]");
            if (t) t.textContent = r.data.is_following ? "Following" : "Follow";
          });
          var n = $("[data-td-followers]");
          if (n) n.textContent = r.data.follower_count;
        }
      }).finally(function () { btn.disabled = false; });
    });
  });

  /* Apply sheet */
  var sheet = $('[data-td-sheet="apply"]');
  $$("[data-td-open]").forEach(function (b) { b.addEventListener("click", function () { if (sheet && sheet.showModal) sheet.showModal(); }); });
  if (sheet) {
    $$("[data-td-close]", sheet).forEach(function (b) { b.addEventListener("click", function () { sheet.close(); }); });
    sheet.addEventListener("click", function (e) { if (e.target === sheet) sheet.close(); });
    var form = $("[data-td-apply-form]", sheet), err = $("[data-td-err]", sheet), send = $("[data-td-send]", sheet);
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      err.hidden = true; send.disabled = true; send.textContent = "Sending…";
      post("/api/vnext/teams/" + encodeURIComponent(slug) + "/apply/", {
        message: (form.elements.message.value || "").trim(),
        position: form.elements.position ? form.elements.position.value : ""
      }).then(function (r) {
        if (r.ok) { send.textContent = "Sent"; setTimeout(function () { location.reload(); }, 700); return; }
        err.textContent = (r.data && r.data.error) || "That did not go through. Try again."; err.hidden = false;
        send.disabled = false; send.textContent = "Send request";
      }).catch(function () {
        err.textContent = "No connection. Check your network."; err.hidden = false;
        send.disabled = false; send.textContent = "Send request";
      });
    });
  }

  /* Withdraw a request, accept or decline an invite */
  var wd = $("[data-td-withdraw]");
  if (wd) wd.addEventListener("click", function () {
    if (!window.confirm("Withdraw your request to join?")) return;
    wd.disabled = true;
    post("/api/vnext/teams/" + encodeURIComponent(slug) + "/apply/withdraw/").then(function () { location.reload(); });
  });
  $$("[data-td-invite]").forEach(function (b) {
    b.addEventListener("click", function () {
      b.disabled = true;
      post("/api/vnext/teams/invites/membership/" + encodeURIComponent(b.dataset.inviteId) + "/" + b.dataset.tdInvite + "/").then(function () { location.reload(); });
    });
  });

  /* Share */
  var sh = $("[data-td-share]");
  if (sh) sh.addEventListener("click", function () {
    var data = { title: document.title, url: location.origin + location.pathname };
    if (navigator.share) { navigator.share(data).catch(function () {}); return; }
    if (navigator.clipboard) navigator.clipboard.writeText(data.url).then(function () {
      var o = sh.title; sh.title = "Link copied"; setTimeout(function () { sh.title = o; }, 1500);
    });
  });
})();
