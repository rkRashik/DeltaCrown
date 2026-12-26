/* Team page: tabs (hash-aware), follow, apply, withdraw, invites and share. No framework. */
(function () {
  "use strict";
  var root = document.querySelector("[data-td]");
  if (!root) return;
  var slug = root.dataset.teamSlug;
  var $ = function (s, c) { return (c || root).querySelector(s); };
  var $$ = function (s, c) { return Array.prototype.slice.call((c || root).querySelectorAll(s)); };

  function csrf() {
    var meta = document.querySelector('meta[name="csrf-token"]');
    if (meta && meta.content) return meta.content;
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

  function toast(msg, bad) { if (window.DCToast) window.DCToast.show(msg, bad ? "error" : "success"); else window.alert(msg); }
  function fail(btn, r) { btn.disabled = false; toast((r && (r.data.safe_message || r.data.error)) || "No connection. Try again.", true); }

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
        } else fail(btn, r);
      }).catch(function () { fail(btn); }).finally(function () { btn.disabled = false; });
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
    post("/api/vnext/teams/" + encodeURIComponent(slug) + "/apply/withdraw/").then(function (r) { if (r.ok) location.reload(); else fail(wd, r); }, function () { fail(wd); });
  });
  $$("[data-td-invite]").forEach(function (b) {
    b.addEventListener("click", function () {
      b.disabled = true;
      post("/api/vnext/teams/invites/membership/" + encodeURIComponent(b.dataset.inviteId) + "/" + b.dataset.tdInvite + "/").then(function (r) { if (r.ok) location.reload(); else fail(b, r); }, function () { fail(b); });
    });
  });

  /* Share */
  var sh = $("[data-td-share]");
  if (sh) sh.addEventListener("click", function () {
    var data = { title: document.title, url: location.origin + location.pathname };
    if (navigator.share) { navigator.share(data).catch(function () {}); return; }
    if (navigator.clipboard) navigator.clipboard.writeText(data.url).then(function () { toast("Link copied"); });
  });

  /* Team chat: the same endpoints the Team HQ Discord tab uses. Members and team admins only (the server checks). */
  var chat = $("[data-td-chat]");
  if (chat) {
    var list = $("[data-td-chat-list]", chat), form = $("[data-td-chat-form]", chat), box = form.elements.content;
    var api = "/api/vnext/teams/" + encodeURIComponent(slug) + "/discord/chat/", last = 0, timer = null, mine = null;
    var esc = function (s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); };
    var clock = function (iso) { var d = new Date(iso); return isNaN(d) ? "" : d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }); };
    var line = function (m) {
      var web = m.source === "web", me = web && String(m.author_id) === chat.dataset.me;
      return '<li class="td-chat__m' + (me ? " is-web" : "") + '"><b>' + esc(me ? "You" : m.author) + '</b><span class="td-chat__t">' + esc(m.content) + '</span><small>' + clock(m.timestamp) + (web ? "" : " · from Discord") + '</small></li>';
    };
    var paint = function (rows, replace) {
      var stick = list.scrollHeight - list.scrollTop - list.clientHeight < 80;
      if (replace) list.innerHTML = "";
      rows.forEach(function (m) { last = Math.max(last, m.id || 0); list.insertAdjacentHTML("beforeend", line(m)); });
      if (!list.children.length) list.innerHTML = '<li class="td-chat__empty">No messages yet. Say hello.</li>';
      else { var e = list.querySelector(".td-chat__empty"); if (e) e.remove(); }
      if (stick || replace) list.scrollTop = list.scrollHeight;
    };
    var pull = function (first) {
      fetch(api + (first ? "?limit=60" : "?after=" + last), { credentials: "same-origin" })
        .then(function (r) { return r.json().then(function (d) { if (!r.ok) throw new Error(d.error || "Chat is unavailable"); return d; }); })
        .then(function (d) { var rows = d.messages || []; if (first || rows.length) paint(rows, first); }, function (e) { if (first) list.innerHTML = '<li class="td-chat__empty">' + esc(e.message) + '</li>'; });
    };
    $("[data-td-chat-open]").addEventListener("click", function () {
      if (chat.showModal) chat.showModal(); else chat.setAttribute("open", "");
      last = 0; pull(true); timer = setInterval(function () { if (!document.hidden) pull(false); }, 4000); box.focus();
    });
    var stop = function () { clearInterval(timer); };
    chat.addEventListener("close", stop);
    $("[data-td-chat-close]", chat).addEventListener("click", function () { chat.close(); });
    box.addEventListener("keydown", function (e) { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); } });
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var text = box.value.trim(); if (!text) return;
      var b = $("button", form); b.disabled = true;
      post(api + "send/", { content: text }).then(function (r) {
        if (!r.ok) { fail(b, r); return; }
        b.disabled = false; box.value = ""; pull(false);
      }, function () { fail(b); });
    });
  }
})();
