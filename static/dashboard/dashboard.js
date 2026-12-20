/* Dashboard actions: next-match countdown, daily reward claim, invite accept/decline, application withdraw, mark all read.
   Every action posts to the endpoint the page already had; feedback uses the shared toast. */
(function () {
  "use strict";
  var root = document.getElementById("dashboard");
  if (!root) return;

  function csrf() {
    var m = document.querySelector("meta[name='csrf-token']");
    if (m) return m.getAttribute("content");
    var c = document.cookie.split(";").map(function (s) { return s.trim(); }).filter(function (s) { return s.indexOf("csrftoken=") === 0; })[0];
    return c ? c.slice(10) : "";
  }
  function post(url, json) {
    var h = { "X-CSRFToken": csrf(), "X-Requested-With": "XMLHttpRequest" };
    if (json) h["Content-Type"] = "application/json";
    return fetch(url, { method: "POST", headers: h, credentials: "same-origin" });
  }
  function say(kind, msg) {
    var t = window.DCToast;
    if (t && typeof t[kind] === "function") t[kind](msg);
  }

  /* Countdown to the next match: 1d 4h, 3h 20m, then mm:ss in the last hour. */
  var count = root.querySelector(".db-count[data-ts]");
  if (count) {
    var at = Date.parse(count.getAttribute("data-ts")), out = count.querySelector("[data-count]");
    var pad = function (n) { return (n < 10 ? "0" : "") + n; };
    var tick = function () {
      var s = Math.round((at - Date.now()) / 1000);
      if (isNaN(s) || !out) return;
      if (s <= 0) { out.textContent = "Now"; return; }
      var d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
      out.textContent = d ? d + "d " + h + "h" : h ? h + "h " + pad(m) + "m" : pad(m) + ":" + pad(s % 60);
      setTimeout(tick, d || h ? 30000 : 1000);
    };
    tick();
  }

  /* Daily reward: two buttons (the strip chip and the card) do the same thing. */
  var claims = [document.getElementById("dbClaim"), document.getElementById("dbClaim2")].filter(Boolean);
  function claim() {
    claims.forEach(function (b) { b.disabled = true; });
    post("/api/daily-reward/claim/", true).then(function (r) { return r.json(); }).then(function (d) {
      if (!d.ok) { claims.forEach(function (b) { b.disabled = false; }); say("info", d.error || "Already claimed. Come back tomorrow."); return; }
      var today = document.getElementById("dbToday");
      if (today) { today.className = "is-done"; var s = today.querySelector("span"); if (s) s.innerHTML = '<svg class="tl-i db-i" aria-hidden="true"><use href="#hm-check"/></svg>'; }
      var n = document.getElementById("dbStreak"); if (n && d.streak != null) n.textContent = d.streak;
      var c = document.getElementById("dbCoins"); if (c && d.balance != null) c.textContent = Number(d.balance).toLocaleString();
      var chip = document.getElementById("dbClaim"); if (chip) chip.remove();
      var card = document.getElementById("dbClaim2"); if (card) card.outerHTML = '<p class="db-fine"><svg class="tl-i db-i" aria-hidden="true"><use href="#hm-check"/></svg>Claimed today</p>';
      say("success", "+" + d.xp_earned + " XP" + (d.dc_earned > 0 ? " · +" + d.dc_earned + " coins" : "") + (d.milestone ? " · " + d.milestone.label + "!" : ""));
    }).catch(function () { claims.forEach(function (b) { b.disabled = false; }); say("error", "Could not claim. Try again."); });
  }
  claims.forEach(function (b) { b.addEventListener("click", claim); });

  /* Invites and applications */
  function dismiss(row) { row.classList.add("is-gone"); setTimeout(function () { var list = row.parentNode; row.remove(); if (list && !list.children.length) { var sec = list.closest(".db-sec"); if (sec) sec.remove(); } }, 260); }
  root.addEventListener("click", function (e) {
    var inv = e.target.closest("[data-invite]");
    if (inv) {
      var row = inv.closest(".db-invite"), act = inv.getAttribute("data-invite");
      post("/notifications/api/team-invite/" + row.dataset.inviteId + "/" + act + "/").catch(function () {});
      say(act === "accept" ? "success" : "info", act === "accept" ? "You joined " + row.dataset.team : "Invite declined");
      dismiss(row); return;
    }
    var w = e.target.closest("[data-withdraw]");
    if (w) {
      var app = w.closest(".db-app");
      post("/api/join-request/" + app.dataset.jrId + "/withdraw/").catch(function () {});
      say("info", "Application to " + app.dataset.team + " withdrawn");
      dismiss(app);
    }
  });

  /* Next 7 days: tap a day to see its matches. Opens on today, else the first day with something on. */
  var week = document.getElementById("dbWeek");
  if (week) {
    var days = [].slice.call(week.querySelectorAll(".db-day")), panels = [].slice.call(week.querySelectorAll(".db-dayp"));
    var pick = function (i) {
      days.forEach(function (d, k) { d.setAttribute("aria-selected", k === i ? "true" : "false"); });
      panels.forEach(function (p, k) { p.hidden = k !== i; });
    };
    week.addEventListener("click", function (e) { var d = e.target.closest(".db-day"); if (d) pick(+d.dataset.day); });
    var first = days.findIndex(function (d) { return d.classList.contains("is-today"); });
    if (first < 0) first = Math.max(0, days.findIndex(function (d) { return d.classList.contains("has-ev"); }));
    pick(first);
  }

  /* Check in for the next match without opening the Hub. The room link replaces the button once it works. */
  var ci = document.getElementById("dbCheckin");
  if (ci) ci.addEventListener("click", function () {
    ci.disabled = true;
    post(ci.dataset.url).then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { return { ok: r.ok && d.success !== false, d: d }; }); }).then(function (x) {
      if (!x.ok) { ci.disabled = false; var e = x.d.error || ""; say("error", e === "check_in_not_open" ? "Check-in has not opened yet." : e === "check_in_closed" ? "Check-in is closed for this match." : e === "lobby_not_open" ? "The lobby opens closer to kick-off." : "Could not check in. Open the room instead."); return; }
      say("success", "You are checked in");
      ci.outerHTML = '<a class="db-btn db-btn--go" href="' + ci.dataset.room + '"><svg class="tl-i db-i" aria-hidden="true"><use href="#hm-swords"/></svg>Enter match room</a>';
    }).catch(function () { ci.disabled = false; say("error", "Could not check in. Open the room instead."); });
  });

  /* Add the next match to a calendar. The file carries a 15 minute alarm, so the phone itself does the reminding. */
  var cal = root.querySelector(".db-cal");
  if (cal) cal.addEventListener("click", function (e) {
    var b = e.target.closest("[data-cal]"); if (!b) return;
    var s = new Date(cal.dataset.start), en = new Date(s.getTime() + 60 * 60000);
    var f = function (d) { return d.toISOString().replace(/[-:]/g, "").replace(/\.\d+/, ""); };
    var link = location.origin + cal.dataset.url, text = (cal.dataset.title || "Match") + " · " + (cal.dataset.where || "");
    if (isNaN(s)) return;
    if (b.dataset.cal === "google") {
      window.open("https://calendar.google.com/calendar/render?action=TEMPLATE&text=" + encodeURIComponent(text) + "&dates=" + f(s) + "/" + f(en) + "&details=" + encodeURIComponent("Open the match: " + link), "_blank", "noopener");
      return;
    }
    var esc = function (v) { return String(v).replace(/[\\;,]/g, "\\$&").replace(/\n/g, "\\n"); };
    var ics = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//OwnLobby//Dashboard//EN", "BEGIN:VEVENT", "UID:match-" + s.getTime() + "@ownlobby", "DTSTAMP:" + f(new Date()),
      "DTSTART:" + f(s), "DTEND:" + f(en), "SUMMARY:" + esc(text), "DESCRIPTION:" + esc("Open the match: " + link), "URL:" + link,
      "BEGIN:VALARM", "TRIGGER:-PT15M", "ACTION:DISPLAY", "DESCRIPTION:" + esc(text + " starts in 15 minutes"), "END:VALARM", "END:VEVENT", "END:VCALENDAR"].join("\r\n");
    var a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([ics], { type: "text/calendar" })); a.download = "ownlobby-match.ics";
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
    say("success", "Saved. Open it to add the match with a 15 minute reminder.");
  });

  /* Pin a squad: it leads the Dashboard from now on. */
  root.addEventListener("click", function (e) {
    var pin = e.target.closest("[data-pin]"); if (!pin || pin.getAttribute("aria-pressed") === "true") return;
    var body = new FormData(); body.append("team_id", pin.dataset.pin);
    fetch("/dashboard/pin-team/", { method: "POST", body: body, headers: { "X-CSRFToken": csrf(), "X-Requested-With": "XMLHttpRequest" }, credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw 0; root.querySelectorAll("[data-pin]").forEach(function (b) { b.setAttribute("aria-pressed", "false"); b.closest(".db-team").classList.remove("is-pinned"); });
        var li = pin.closest(".db-team"); pin.setAttribute("aria-pressed", "true"); li.classList.add("is-pinned"); li.parentNode.insertBefore(li, li.parentNode.firstChild); say("success", "Main squad set"); })
      .catch(function () { say("error", "Could not change your main squad."); });
  });

  /* Mark all read */
  var all = document.getElementById("dbReadAll");
  if (all) all.addEventListener("click", function () {
    post("/notifications/mark-all-read/").catch(function () {});
    root.querySelectorAll("#dbFeed .is-new").forEach(function (li) { li.classList.remove("is-new"); });
    document.querySelectorAll(".notif-badge, .notification-count").forEach(function (b) { b.textContent = "0"; });
    var chip = root.querySelector(".db-need--red"); if (chip) chip.remove();
    all.remove(); say("success", "All caught up");
  });
})();
