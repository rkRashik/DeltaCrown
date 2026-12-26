(function () {
  "use strict";

  var createApp = document.getElementById("createApp");
  if (!createApp) {
    return;
  }

  function parseJsonById(id, fallback) {
    var node = document.getElementById(id);
    if (!node) {
      return fallback;
    }
    try {
      return JSON.parse(node.textContent || "");
    } catch (error) {
      return fallback;
    }
  }

  function byId(id) {
    return document.getElementById(id);
  }

  function toArray(nodeList) {
    return Array.prototype.slice.call(nodeList || []);
  }

  function escapeHtml(value) {
    return String(value || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/\"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function slugify(value) {
    return String(value || "")
      .toLowerCase()
      .trim()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 80);
  }

  function toMoney(value) {
    var number = Number(value || 0);
    if (Number.isNaN(number)) {
      return "0.00";
    }
    return number.toFixed(2);
  }

  function toInt(value, fallback) {
    var parsed = parseInt(String(value || ""), 10);
    if (Number.isNaN(parsed)) {
      return fallback;
    }
    return parsed;
  }

  function relativeLuminance(r, g, b) {
    function ch(v) { v = v / 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b);
  }

  function getCookie(name) {
    var parts = document.cookie.split(";");
    for (var i = 0; i < parts.length; i += 1) {
      var part = parts[i].trim();
      if (part.indexOf(name + "=") === 0) {
        return decodeURIComponent(part.slice(name.length + 1));
      }
    }
    return "";
  }

  function formatLabel(value) {
    return String(value || "")
      .replace(/_/g, " ")
      .replace(/\b\w/g, function (letter) {
        return letter.toUpperCase();
      });
  }

  function safeDateLabel(value) {
    if (!value) {
      return "-";
    }
    var date = new Date(value);
    if (Number.isNaN(date.getTime())) {
      return "-";
    }
    return date.toLocaleString();
  }

  function platformLabel(value) {
    var found = platformChoices.find(function (item) {
      return item.value === value;
    });
    if (found) {
      return found.label;
    }
    return formatLabel(value);
  }

  function gameCategory(game) {
    return game && (game.category_label || game.category || "General");
  }

  function gameDisplayName(game) {
    return (game && (game.display_name || game.name)) || "Unknown";
  }

  function gameFallbackLetters(game) {
    if (!game) {
      return "GM";
    }
    if (game.short_code) {
      return String(game.short_code).slice(0, 2).toUpperCase();
    }
    var name = gameDisplayName(game);
    var words = name.trim().split(/\s+/).filter(Boolean);
    if (words.length === 1) {
      return words[0].slice(0, 2).toUpperCase();
    }
    return ((words[0][0] || "") + (words[1][0] || "")).toUpperCase() || "GM";
  }

  function getRecommendedSizes(game) {
    var list = game && Array.isArray(game.recommended_sizes) ? game.recommended_sizes : [];
    var parsed = list
      .map(function (value) {
        return toInt(value, 0);
      })
      .filter(function (value) {
        return value > 1 && value <= 256;
      });

    if (!parsed.length) {
      return [8, 16, 32, 64];
    }

    var unique = [];
    parsed.forEach(function (value) {
      if (unique.indexOf(value) === -1) {
        unique.push(value);
      }
    });

    return unique;
  }

  function defaultRosterMin(game) {
    if (!game) {
      return 1;
    }
    if (toInt(game.min_roster_size, 0) > 0) {
      return toInt(game.min_roster_size, 1);
    }
    if (toInt(game.team_size, 0) > 0) {
      return toInt(game.team_size, 1);
    }
    var display = String(game.team_size_display || "");
    var match = display.match(/(\d+)/);
    if (match) {
      return toInt(match[1], 1);
    }
    return state.participationUi === "solo" ? 1 : 5;
  }

  function defaultRosterMax(game) {
    var min = defaultRosterMin(game);
    if (!game) {
      return min;
    }
    if (toInt(game.max_roster_size, 0) > 0) {
      return toInt(game.max_roster_size, min);
    }
    if (toInt(game.team_size, 0) > 0) {
      return toInt(game.team_size, min) + 2;
    }
    return state.participationUi === "solo" ? 1 : Math.max(min + 2, min);
  }

  function defaultRosterSubs(game) {
    if (!game) {
      return state.participationUi === "solo" ? 0 : 2;
    }
    if (toInt(game.max_subs, -1) >= 0) {
      return toInt(game.max_subs, 0);
    }
    if (state.participationUi === "solo") {
      return 0;
    }
    return 2;
  }

  function getDefaultServer(game) {
    if (!game) {
      return "Global";
    }
    return game.recommended_server || game.server_region || game.default_region || "Global";
  }

  function getDefaultParticipation(game) {
    var value = String((game && game.recommended_participation) || "team").toLowerCase();
    if (value === "solo") {
      return "solo";
    }
    if (value === "squad") {
      return "squad";
    }
    return "team";
  }

  var games = parseJsonById("gamesData", []);
  var formatChoices = parseJsonById("formatChoicesData", []);
  var platformChoices = parseJsonById("platformChoicesData", []);

  var isStaff = createApp.dataset.isStaff === "true";
  var canAfford = createApp.dataset.canAfford === "true";
  var apiCreateUrl = createApp.dataset.apiCreateUrl || "/api/tournaments/tournaments/";
  // Prefer the server-rendered CSRF token so CSRF_COOKIE_HTTPONLY=True does not break AJAX.
  var csrfToken = createApp.dataset.csrfToken || getCookie("csrftoken");

  var steps = [
    { id: 1, title: "Game", sub: "Select game", icon: "Gamepad2" },
    { id: 2, title: "Details", sub: "Name & info", icon: "FileText" },
    { id: 3, title: "Format", sub: "Bracket & roster", icon: "Swords" },
    { id: 4, title: "Schedule & Payment", sub: "Dates & fees", icon: "CalendarDays" },
    { id: 5, title: "Rules", sub: "Eligibility & rulebook", icon: "ScrollText" },
    { id: 6, title: "Review", sub: "Summary", icon: "ListChecks" },
    { id: 7, title: "Create draft", sub: "Review hosting costs", icon: "Rocket" }
  ];

  var currentStep = 1;
  var selectedGame = games.length ? games[0] : null;
  var activeCategory = "All";

  var state = {
    name: "",
    slug: "",
    tournamentBrief: "",
    description: "",
    timezone: "Asia/Dhaka",
    communityLinks: [],
    supportContact: "",

    format: "single_elimination",
    maxParticipants: 16,
    participationUi: "team",
    platform: platformChoices.length ? platformChoices[0].value : "pc",
    rosterMin: 5,
    rosterMax: 7,
    rosterSubs: 2,
    resultProof: "screenshot",
    serverRegion: "Global",

    registrationStart: "",
    registrationEnd: "",
    tournamentStart: "",
    tournamentEnd: "",

    venueMode: "online",
    isOfficial: false,

    hasEntryFee: false,
    entryFeeAmount: 0,
    entryFeeCurrency: "BDT",
    paymentMethods: ["bkash"],

    prizePool: 0,
    prizeCurrency: "BDT",
    prizeFirst: 50,
    prizeSecond: 30,
    prizeThird: 20,

    minAge: "none",
    countryRestriction: "",
    rankRestriction: "",
    rulesText: "",

    enableDynamicSeeding: false,
    enableLiveUpdates: true,
    enableCertificates: true,
    enableChallenges: false,
    enableFanVoting: false,
    enableCheckIn: true,
    checkInMinutes: 15
  };

  var paymentMethodWhitelist = ["bkash", "nagad", "rocket", "bank_transfer", "deltacoin"];

  function elValue(id, fallback) {
    var node = byId(id);
    if (!node) {
      return fallback;
    }
    return node.value;
  }

  function setText(id, value) {
    var node = byId(id);
    if (node) {
      node.textContent = String(value || "");
    }
  }

  function setHtml(id, html) {
    var node = byId(id);
    if (node) {
      node.innerHTML = html;
    }
  }

  function showToast(message, duration) {
    if (window.DCToast) { window.DCToast.show(message, 'info', duration); return; }
    var toast = byId("toast");
    if (!toast) {
      return;
    }
    toast.textContent = message;
    toast.classList.remove("hidden");
    clearTimeout(showToast.timer);
    showToast.timer = setTimeout(function () {
      toast.classList.add("hidden");
    }, duration || 2600);
  }

  function openGuideModal() {
    var modal = byId("guideModal");
    if (!modal) {
      return;
    }
    modal.classList.remove("hidden");
    modal.classList.add("flex");
  }

  function closeGuideModal() {
    var modal = byId("guideModal");
    if (!modal) {
      return;
    }
    modal.classList.add("hidden");
    modal.classList.remove("flex");
  }

  function setLoading(isLoading) {
    var overlay = byId("loadingOverlay");
    if (!overlay) {
      return;
    }
    overlay.classList.toggle("hidden", !isLoading);
    overlay.classList.toggle("flex", isLoading);
  }

  function setDeployOverlay(visible, title, text) {
    var overlay = byId("deployOverlay");
    if (!overlay) {
      return;
    }
    overlay.classList.toggle("hidden", !visible);
    overlay.classList.toggle("flex", visible);
    if (title) {
      setText("deployTitle", title);
    }
    if (text) {
      setText("deployText", text);
    }
  }

  function selectedVenueMode() {
    var radios = document.querySelectorAll('input[name="venueMode"]');
    for (var i = 0; i < radios.length; i += 1) {
      if (radios[i].checked) {
        return radios[i].value;
      }
    }
    return "online";
  }

  function updateExpandPanel(panelId, open) {
    var panel = byId(panelId);
    if (!panel) {
      return;
    }
    panel.classList.toggle("open", !!open);
  }

  function collectCommunityLinks() {
    var links = [];
    var rows = document.querySelectorAll(".community-link-row");
    for (var i = 0; i < rows.length; i++) {
      var platform = rows[i].querySelector(".community-link-platform");
      var url = rows[i].querySelector(".community-link-url");
      if (platform && url && url.value.trim()) {
        links.push({ platform: platform.value, url: url.value.trim() });
      }
    }
    return links;
  }

  function syncIdentityState() {
    state.name = String(elValue("tournamentName", "")).trim();
    state.slug = slugify(state.name) || "untitled";
    state.tournamentBrief = String(elValue("tournamentBrief", "")).trim();
    state.description = String(elValue("description", "")).trim();
    state.timezone = String(elValue("timezoneSelect", "Asia/Dhaka"));
    state.communityLinks = collectCommunityLinks();
    state.supportContact = String(elValue("supportContact", "")).trim();
  }

  function syncArchitectureState() {
    state.maxParticipants = Math.max(2, Math.min(256, toInt(elValue("capacitySlider", state.maxParticipants), state.maxParticipants)));
    state.rosterMin = Math.max(1, toInt(elValue("rosterMin", state.rosterMin), state.rosterMin));
    state.rosterMax = Math.max(state.rosterMin, toInt(elValue("rosterMax", state.rosterMax), state.rosterMax));
    state.rosterSubs = Math.max(0, toInt(elValue("rosterSubs", state.rosterSubs), state.rosterSubs));
    state.resultProof = String(elValue("resultProof", "screenshot"));
    state.serverRegion = String(elValue("serverRegion", "Global")).trim() || "Global";

    var dynamicSeeding = byId("enableDynamicSeeding");
    if (dynamicSeeding) {
      state.enableDynamicSeeding = !!dynamicSeeding.checked;
    }
    var liveUpdates = byId("enableLiveUpdates");
    if (liveUpdates) {
      state.enableLiveUpdates = !!liveUpdates.checked;
    }
    var certificates = byId("enableCertificates");
    if (certificates) {
      state.enableCertificates = !!certificates.checked;
    }
    var challenges = byId("enableChallenges");
    if (challenges) {
      state.enableChallenges = !!challenges.checked;
    }
    var fanVoting = byId("enableFanVoting");
    if (fanVoting) {
      state.enableFanVoting = !!fanVoting.checked;
    }
    var checkInMin = byId("checkInMinutes");
    state.enableCheckIn = byId("enableCheckIn")?.checked ?? true;
    if (checkInMin) {
      checkInMin.disabled = !state.enableCheckIn;
      state.checkInMinutes = Math.max(5, Math.min(120, toInt(checkInMin.value, 15)));
    }
  }

  function syncEconomyState() {
    state.registrationStart = String(elValue("regStart", ""));
    state.registrationEnd = String(elValue("regEnd", ""));
    state.tournamentStart = String(elValue("tourStart", ""));
    state.tournamentEnd = String(elValue("tourEnd", ""));

    state.venueMode = selectedVenueMode();
    if (!isStaff) {
      state.venueMode = "online";
    }

    var officialToggle = byId("officialToggle");
    state.isOfficial = isStaff && officialToggle ? !!officialToggle.checked : false;

    var feeToggle = byId("entryFeeToggle");
    state.hasEntryFee = !!(feeToggle && feeToggle.checked);
    state.entryFeeAmount = Math.max(0, Number(elValue("entryFeeAmount", 0)) || 0);
    state.entryFeeCurrency = String(elValue("entryFeeCurrency", "BDT"));


    state.prizePool = Math.max(0, Number(elValue("prizePool", 0)) || 0);
    state.prizeCurrency = String(elValue("prizeCurrency", "BDT"));
    state.prizeFirst = Math.max(0, Math.min(100, toInt(elValue("prizeFirst", 50), 50)));
    state.prizeSecond = Math.max(0, Math.min(100, toInt(elValue("prizeSecond", 30), 30)));
    state.prizeThird = Math.max(0, Math.min(100, toInt(elValue("prizeThird", 20), 20)));

    state.paymentMethods = collectPaymentMethods();
  }

  function syncRulesState() {
    state.minAge = String(elValue("minAge", "none"));
    state.countryRestriction = String(elValue("countryRestriction", "")).trim();
    state.rankRestriction = String(elValue("rankRestriction", "")).trim();
    state.rulesText = String(elValue("rulesText", "")).trim();
  }

  function collectPaymentMethods() {
    var checkboxes = document.querySelectorAll(".payment-method-checkbox");
    var selected = [];
    for (var i = 0; i < checkboxes.length; i += 1) {
      var box = checkboxes[i];
      if (box.checked) {
        selected.push(String(box.value));
      }
    }

    selected = selected.filter(function (method) {
      return paymentMethodWhitelist.indexOf(method) >= 0;
    });

    if (!state.hasEntryFee) {
      return [];
    }

    if (state.entryFeeCurrency === "DC") {
      return ["deltacoin"];
    }

    return selected.filter(function (method) { return method !== "deltacoin"; });
  }

  function normalizeParticipationType() {
    if (state.participationUi === "solo") {
      return "solo";
    }
    return "team";
  }

  function stepIcon(name) {
    var icon = window.lucide?.icons?.[name];
    return icon ? window.lucide.createElement(icon, { width: 16, height: 16, "aria-hidden": "true" }) : null;
  }

  function renderSteppers() {
    var desktop = byId("desktopStepper");
    var select = byId("mobileStepSelect");

    if (desktop) {
      desktop.innerHTML = steps
        .map(function (step) {
          return (
            '<button type="button" class="tw-step" data-step-jump="' + step.id + '">' +
              '<span class="tw-step-icon" data-step-dot="' + step.id + '"></span>' +
              "<span><strong>" + escapeHtml(step.title) + "</strong><small>" + escapeHtml(step.sub) + "</small></span>" +
            "</button>"
          );
        })
        .join("");
    }

    if (select) {
      select.innerHTML = steps.map(function (step) {
        return '<option value="' + step.id + '">' + escapeHtml(step.title) + "</option>";
      }).join("");
      select.addEventListener("change", function () {
        goToStep(toInt(select.value, 1));
        select.value = String(currentStep);
      });
    }

    toArray(document.querySelectorAll("[data-step-jump]")).forEach(function (button) {
      button.addEventListener("click", function () {
        var target = toInt(button.getAttribute("data-step-jump"), 1);
        goToStep(target);
      });
    });
  }

  function updateStepperUi() {
    var percent = ((currentStep / steps.length) * 100) + "%";
    setText("desktopStepCount", "Step " + currentStep + " of " + steps.length);
    setText("mobileStepCount", "Step " + currentStep + " of " + steps.length);
    ["timelineBar", "mobileProgress"].forEach(function (id) {
      if (byId(id)) byId(id).style.width = percent;
    });
    if (byId("mobileStepSelect")) byId("mobileStepSelect").value = String(currentStep);

    var bottomProgress = byId("bottomProgress");
    if (bottomProgress) {
      bottomProgress.style.width = ((currentStep / steps.length) * 100) + "%";
    }

    var bottomStepLabel = byId("bottomStepLabel");
    if (bottomStepLabel) {
      bottomStepLabel.textContent = currentStep + " / " + steps.length;
    }

    steps.forEach(function (step) {
      var dot = document.querySelector('[data-step-dot="' + step.id + '"]');
      if (!dot) return;
      var done = step.id < currentStep;
      var button = dot.parentElement;
      button.classList.toggle("done", done);
      button.classList.toggle("active", step.id === currentStep);
      if (step.id === currentStep) button.setAttribute("aria-current", "step");
      else button.removeAttribute("aria-current");
      button.setAttribute("aria-label", step.title + (done ? ", completed" : ""));
      dot.replaceChildren(stepIcon(done ? "Check" : step.icon) || String(step.id));
    });

    toArray(document.querySelectorAll("[data-panel]")).forEach(function (panel) {
      var id = panel.id || "";
      var stepNumber = toInt(id.replace("step-", ""), 1);
      panel.classList.toggle("hidden", stepNumber !== currentStep);
    });

    var prevBtn = byId("prevBtn");
    if (prevBtn) {
      prevBtn.classList.toggle("hidden", currentStep === 1);
      prevBtn.classList.toggle("inline-flex", currentStep !== 1);
    }

    var nextBtn = byId("nextBtn");
    if (nextBtn) {
      nextBtn.classList.toggle("hidden", currentStep === steps.length);
      nextBtn.textContent = currentStep === steps.length - 1 ? "Continue to create draft" : "Continue";
    }
  }

  function clearError() {
    var error = byId("wizardError");
    error.hidden = true;
    toArray(document.querySelectorAll('[aria-errormessage="wizardError"]')).forEach(function (field) {
      field.removeAttribute("aria-invalid");
      field.removeAttribute("aria-errormessage");
    });
  }

  function showError(message, fieldId) {
    clearError();
    var error = byId("wizardError");
    error.textContent = message;
    error.hidden = false;
    var field = fieldId && byId(fieldId);
    if (field) {
      field.setAttribute("aria-invalid", "true");
      field.setAttribute("aria-errormessage", "wizardError");
      requestAnimationFrame(function () { field.focus(); });
    } else {
      byId("mainScroll").scrollIntoView({ block: "start" });
    }
    return false;
  }

  function validateStep(stepNumber) {
    syncIdentityState();
    syncArchitectureState();
    syncEconomyState();
    syncRulesState();

    if (stepNumber === 1) {
      if (!selectedGame) {
        showError("Please select a game before continuing.");
        return false;
      }
      return true;
    }

    if (stepNumber === 2) {
      if (!state.name) {
        showError("Please enter a tournament name.", "tournamentName");
        return false;
      }
      if (!state.description) {
        showError("Please provide a tournament description.", "description-editor");
        return false;
      }
      return true;
    }

    if (stepNumber === 3) {
      if (!state.format) {
        showError("Please choose a tournament format.");
        return false;
      }
      if (state.maxParticipants < 2) {
        showError("Max participants must be at least 2.");
        return false;
      }
      if (state.rosterMax < state.rosterMin) {
        showError("Roster max cannot be lower than roster min.");
        return false;
      }
      return true;
    }

    if (stepNumber === 4) {
      if (!state.registrationStart) return showError("Choose when registration opens.", "regStart");
      if (!state.registrationEnd) return showError("Choose when registration closes.", "regEnd");
      if (!state.tournamentStart) return showError("Choose a tournament start date.", "tourStart");

      var regStart = new Date(state.registrationStart);
      var regEnd = new Date(state.registrationEnd);
      var tourStart = new Date(state.tournamentStart);

      if (!(regStart < regEnd)) return showError("Registration must close after it opens.", "regEnd");
      if (!(regEnd < tourStart)) return showError("Start the tournament after registration closes.", "tourStart");
      if (state.tournamentEnd && !(new Date(state.tournamentEnd) > tourStart)) {
        return showError("Tournament end must be after it starts.", "tourEnd");
      }
      if (state.enableCheckIn && (!byId("checkInMinutes").value || !byId("checkInMinutes").validity.valid)) {
        return showError("Set check-in between 5 and 120 minutes before the start.", "checkInMinutes");
      }
      if (state.venueMode !== "online" && !elValue("venueName", "").trim()) return showError("Enter the venue name.", "venueName");
      if (state.venueMode !== "online" && !elValue("venueAddress", "").trim()) return showError("Enter the venue address.", "venueAddress");
      if (state.hasEntryFee && state.entryFeeAmount <= 0) return showError("Enter an amount above zero for a paid tournament.", "entryFeeAmount");
      if (state.hasEntryFee && state.entryFeeCurrency === "DC" && !Number.isInteger(state.entryFeeAmount)) {
        return showError("An entry fee in coins must be a whole number.", "entryFeeAmount");
      }
      if (state.hasEntryFee && !state.paymentMethods.length) return showError("Select at least one payment method.", "payment-method-bkash");
      if (state.prizePool && state.prizeCurrency === "DC" && !Number.isInteger(state.prizePool)) {
        return showError("A prize in coins must be a whole number.", "prizePool");
      }
      if (state.prizePool) {
        var prizeFields = ["prizeFirst", "prizeSecond", "prizeThird"];
        var shares = prizeFields.map(function (id) { return byId(id).valueAsNumber; });
        var invalid = shares.findIndex(function (share) { return !Number.isInteger(share) || share < 0 || share > 100; });
        if (invalid !== -1) return showError("Enter a whole percentage from 0 to 100.", prizeFields[invalid]);
        if (shares.reduce(function (sum, share) { return sum + share; }, 0) !== 100) {
          return showError("Prize shares must add up to 100%.", "prizeFirst");
        }
      }

      return true;
    }

    return true;
  }

  function goToStep(targetStep) {
    clearError();
    var target = Math.max(1, Math.min(steps.length, toInt(targetStep, 1)));

    if (target > currentStep) {
      for (var step = currentStep; step < target; step += 1) {
        if (!validateStep(step)) {
          return;
        }
      }
    }

    currentStep = target;
    updateStepperUi();
    updateReviewSummary();

    var mainScroll = byId("mainScroll");
    if (mainScroll) {
      mainScroll.scrollIntoView({ block: "start", behavior: "smooth" });
    }
  }

  function nextStep() {
    clearError();
    if (currentStep >= steps.length) {
      return;
    }
    if (!validateStep(currentStep)) {
      return;
    }
    currentStep += 1;
    updateStepperUi();
    updateReviewSummary();
  }

  function prevStep() {
    clearError();
    if (currentStep <= 1) {
      return;
    }
    currentStep -= 1;
    updateStepperUi();
    updateReviewSummary();
  }

  function renderCategoryFilters() {
    var categories = ["All"];
    games.forEach(function (game) {
      var category = gameCategory(game);
      if (categories.indexOf(category) === -1) {
        categories.push(category);
      }
    });

    setHtml(
      "categoryFilters",
      categories
        .map(function (category) {
          var activeClass = category === activeCategory
            ? "border-[var(--accent)] bg-[rgba(var(--accent-rgb),0.14)] text-white"
            : "border-white/10 bg-white/5 text-white/60";
          return (
            '<button type="button" class="rounded-full border px-4 py-2 text-xs font-bold transition ' + activeClass + '" data-category-filter="' + escapeHtml(category) + '">' +
              escapeHtml(category) +
            "</button>"
          );
        })
        .join("")
    );

    toArray(document.querySelectorAll("[data-category-filter]")).forEach(function (button) {
      button.addEventListener("click", function () {
        activeCategory = button.getAttribute("data-category-filter") || "All";
        renderCategoryFilters();
        filterGameCards();
      });
    });
  }

  function renderGameCards() {
    var html = games
      .map(function (game) {
        var gameId = String(game.id);
        var selected = selectedGame && String(selectedGame.id) === gameId;
        var name = gameDisplayName(game);
        var category = gameCategory(game);
        var hasIcon = !!game.icon_url;
        var artwork = game.card_image_url
          ? '<img class="tournament-game-art" src="' + escapeHtml(game.card_image_url) + '" alt="" loading="lazy" decoding="async">'
          : '';

        var iconEl = hasIcon
          ? '<img src="' + escapeHtml(game.icon_url) + '" alt="" class="h-8 w-8 rounded-lg object-cover shadow-lg">'
          : '<span class="font-space text-[11px] font-extrabold text-white/90">' + escapeHtml(gameFallbackLetters(game)) + '</span>';

        return (
          '<button type="button" class="game-card-portrait" aria-label="' + escapeHtml(name) + '" aria-pressed="' + Boolean(selected) + '" data-game-id="' + escapeHtml(gameId) + '" data-game-name="' + escapeHtml(name.toLowerCase()) + '" data-game-category="' + escapeHtml(category) + '">' +
            artwork +
            '<span class="card-overlay pointer-events-none"></span>' +
            '<span class="card-info z-10">' +
              '<span class="flex h-10 w-10 items-center justify-center rounded-xl border border-white/20 bg-black/60 backdrop-blur-sm">' + iconEl + '</span>' +
              '<strong class="font-space text-xs font-extrabold leading-tight text-white drop-shadow-lg">' + escapeHtml(name) + '</strong>' +
            '</span>' +
            (selected ? '<span class="card-selected-badge" aria-hidden="true">✓</span>' : '') +
          '</button>'
        );
      })
      .join("");

    setHtml("gameGrid", html);

    toArray(document.querySelectorAll("[data-game-id]")).forEach(function (button) {
      button.addEventListener("click", function () {
        var gameId = button.getAttribute("data-game-id");
        var found = games.find(function (game) {
          return String(game.id) === String(gameId);
        });
        if (!found || found === selectedGame) {
          return;
        }
        selectedGame = found;
        applyGameDefaults(found);
        renderGameCards();
        filterGameCards();
        document.querySelector('[data-game-id="' + CSS.escape(gameId) + '"]')?.focus();
      });
    });

    filterGameCards();
  }

  function filterGameCards() {
    var query = String(elValue("gameSearch", "")).trim().toLowerCase();
    var cards = toArray(document.querySelectorAll("[data-game-id]"));
    var visible = 0;

    cards.forEach(function (card) {
      var name = String(card.getAttribute("data-game-name") || "").toLowerCase();
      var category = String(card.getAttribute("data-game-category") || "");

      var matchesName = !query || name.indexOf(query) >= 0;
      var matchesCategory = activeCategory === "All" || activeCategory === category;
      var show = matchesName && matchesCategory;
      card.classList.toggle("hidden", !show);
      if (show) {
        visible += 1;
      }
    });

    setText("gameCount", visible + " game" + (visible === 1 ? "" : "s"));
  }

  function ensureSupportedFormat(formatValue) {
    var supportedMap = selectedGame && selectedGame.supported_formats ? selectedGame.supported_formats : {};
    if (supportedMap[formatValue] !== false) {
      return formatValue;
    }

    var recommended = selectedGame && selectedGame.recommended_format;
    if (recommended && supportedMap[recommended] !== false) {
      return recommended;
    }

    var firstAllowed = formatChoices.find(function (choice) {
      return supportedMap[choice.value] !== false;
    });

    return firstAllowed ? firstAllowed.value : "single_elimination";
  }

  // Small line drawing of how each format runs; strokes use currentColor so the card colour carries through.
  var FORMAT_DIAGRAMS = {
    single_elimination: '<path d="M4 8h18v12H4M4 36h18v12H4M22 14h14v14h10M22 42h14V28"/><path d="M46 28h16"/><circle cx="66" cy="28" r="3"/>',
    double_elimination: '<path d="M4 6h16v10H4M20 11h14v8h8M4 26h16v-10"/><path d="M4 38h16v10H4M20 43h14v-8h8"/><path d="M42 19h10v8h12M42 35h10v-8"/><circle cx="68" cy="27" r="3"/>',
    round_robin: '<circle cx="36" cy="8" r="3.5"/><circle cx="58" cy="28" r="3.5"/><circle cx="36" cy="48" r="3.5"/><circle cx="14" cy="28" r="3.5"/><path d="M36 11.5v33M17.5 28h37M38.5 10.5l17 15M33.5 10.5l-17 15M38.5 45.5l17-15M33.5 45.5l-17-15"/>',
    swiss: '<rect x="4" y="12" width="14" height="8" rx="2"/><rect x="4" y="36" width="14" height="8" rx="2"/><rect x="28" y="4" width="14" height="8" rx="2"/><rect x="28" y="24" width="14" height="8" rx="2"/><rect x="28" y="44" width="14" height="8" rx="2"/><path d="M18 16l10-8M18 16l10 12M18 40l10-12M18 40l10 8M42 8h10M42 28h10M42 48h10"/><circle cx="58" cy="8" r="3"/><circle cx="58" cy="28" r="3"/><circle cx="58" cy="48" r="3"/>',
    group_playoff: '<rect x="4" y="4" width="20" height="20" rx="3"/><rect x="4" y="32" width="20" height="20" rx="3"/><path d="M9 10h10M9 14h10M9 18h10M9 38h10M9 42h10M9 46h10"/><path d="M24 14h12v14h8M24 42h12V28"/><path d="M44 28h14"/><circle cx="62" cy="28" r="3"/>',
    battle_royale: '<rect x="4" y="6" width="60" height="7" rx="2"/><rect x="4" y="18" width="48" height="7" rx="2"/><rect x="4" y="30" width="38" height="7" rx="2"/><rect x="4" y="42" width="26" height="7" rx="2"/>'
  };
  function formatDiagram(value) {
    var body = FORMAT_DIAGRAMS[value];
    if (!body) return "";
    return '<svg class="wz-format-diagram" viewBox="0 0 72 56" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + body + "</svg>";
  }

  function renderFormatCards() {
    var supportedMap = selectedGame && selectedGame.supported_formats ? selectedGame.supported_formats : {};
    var recommended = selectedGame && selectedGame.recommended_format;

    setHtml(
      "formatGrid",
      formatChoices
        .map(function (choice) {
          var supported = supportedMap[choice.value] !== false;
          var selected = state.format === choice.value;
          var classes = "choice-card rounded-2xl p-4 text-left" +
            (selected ? " selected" : "") +
            (supported ? "" : " disabled");
          var recommendedBadge = recommended === choice.value
            ? '<span class="rounded-full border border-[var(--accent)]/35 bg-[rgba(var(--accent-rgb),0.12)] px-2 py-0.5 text-[10px] font-bold uppercase tracking-[0.12em] text-[var(--accent)]">Recommended</span>'
            : "";
          var unsupportedBadge = !supported
            ? '<span class="rounded-full border border-red-500/30 bg-red-500/10 px-2 py-0.5 text-[10px] font-bold uppercase tracking-[0.12em] text-red-300">Unsupported</span>'
            : "";

          return (
            '<button type="button" class="' + classes + '" data-format-value="' + escapeHtml(choice.value) + '" aria-pressed="' + selected + '" ' + (supported ? "" : "disabled") + '>' +
              '<div class="flex items-start gap-4">' +
                formatDiagram(choice.value) +
                '<div class="min-w-0">' +
                  '<strong class="block text-sm font-bold">' + escapeHtml(choice.label) + "</strong>" +
                  '<p class="mt-1 text-xs text-white/55">' + escapeHtml(choice.description || "") + "</p>" +
                  '<p class="mt-1 text-[11px] text-white/40">Best for: ' + escapeHtml(choice.best_for || "") + "</p>" +
                "</div>" +
              "</div>" +
              '<div class="mt-2 flex flex-wrap gap-2">' + recommendedBadge + unsupportedBadge + "</div>" +
            "</button>"
          );
        })
        .join("")
    );

    toArray(document.querySelectorAll("[data-format-value]")).forEach(function (button) {
      button.addEventListener("click", function () {
        var value = button.getAttribute("data-format-value");
        state.format = ensureSupportedFormat(value);
        renderFormatCards();
        updateArchitectureSummary();
      });
    });
  }

  function gamePlatforms(game) {
    var configured = new Set((game?.platforms || []).map(function (platform) {
      return String(platform).toLowerCase().trim();
    }));
    var matches = platformChoices.filter(function (choice) {
      return configured.has(choice.value) || configured.has(choice.label.toLowerCase()) ||
        (configured.has("console") && ["ps5", "xbox", "switch"].includes(choice.value));
    });
    return matches.length ? matches : platformChoices;
  }

  function renderPlatformCards() {
    setHtml(
      "platformGrid",
      gamePlatforms(selectedGame)
        .map(function (choice) {
          var selected = state.platform === choice.value;
          return (
            '<button type="button" class="choice-card rounded-xl px-3 py-3 text-xs font-bold ' + (selected ? "selected" : "") + '" aria-pressed="' + selected + '" data-platform-value="' + escapeHtml(choice.value) + '">' +
              escapeHtml(choice.label) +
            "</button>"
          );
        })
        .join("")
    );

    toArray(document.querySelectorAll("[data-platform-value]")).forEach(function (button) {
      button.addEventListener("click", function () {
        var value = button.getAttribute("data-platform-value");
        state.platform = value || "pc";
        renderPlatformCards();
        updateArchitectureSummary();
        document.querySelector('[data-platform-value="' + CSS.escape(state.platform) + '"]')?.focus();
      });
    });
  }

  function renderSizeChips() {
    var sizes = getRecommendedSizes(selectedGame);
    setHtml(
      "sizeChips",
      sizes
        .map(function (size) {
          var selected = Number(size) === Number(state.maxParticipants);
          var cls = selected
            ? "border-[var(--accent)] bg-[rgba(var(--accent-rgb),0.14)] text-white"
            : "border-white/10 bg-white/5 text-white/70";
          return '<button type="button" class="rounded-xl border px-3 py-1.5 text-xs font-bold ' + cls + '" data-size-choice="' + size + '">' + size + "</button>";
        })
        .join("")
    );

    toArray(document.querySelectorAll("[data-size-choice]")).forEach(function (button) {
      button.addEventListener("click", function () {
        var size = Math.max(2, Math.min(256, toInt(button.getAttribute("data-size-choice"), 16)));
        state.maxParticipants = size;
        var slider = byId("capacitySlider");
        if (slider) {
          slider.value = String(size);
        }
        setText("capacityLabel", String(size));
        renderSizeChips();
        updateArchitectureSummary();
      });
    });
  }

  function setParticipationUi(participation) {
    var value = String(participation || "team").toLowerCase();
    if (value !== "solo" && value !== "squad") {
      value = "team";
    }
    state.participationUi = value;

    var teamBtn = byId("btnTeam");
    var soloBtn = byId("btnSolo");
    var squadBtn = byId("btnSquad");

    if (teamBtn) {
      teamBtn.classList.toggle("selected", value === "team");
    }
    if (soloBtn) {
      soloBtn.classList.toggle("selected", value === "solo");
    }
    if (squadBtn) {
      squadBtn.classList.toggle("selected", value === "squad");
    }

    [teamBtn, soloBtn, squadBtn].forEach(function (button) {
      if (button) button.setAttribute("aria-pressed", String(button.classList.contains("selected")));
    });

    if (value === "solo") {
      state.rosterMin = 1;
      state.rosterMax = 1;
      state.rosterSubs = 0;
      if (byId("rosterMin")) byId("rosterMin").value = "1";
      if (byId("rosterMax")) byId("rosterMax").value = "1";
      if (byId("rosterSubs")) byId("rosterSubs").value = "0";
    }

    updateArchitectureSummary();
  }

  function updateIdentityPreview() {
    syncIdentityState();
    setText("slugPreview", state.slug || "untitled");
    setText("previewName", state.name || "Untitled Tournament");
    setText("previewSlug", state.slug || "untitled");
    setText("launchName", state.name || "Untitled Tournament");
    setText("launchNameFinal", state.name || "Untitled Tournament");
    setText("previewRegion", state.timezone);
  }

  function updateArchitectureSummary() {
    syncArchitectureState();

    setText("capacityLabel", String(state.maxParticipants));

    var slider = byId("capacitySlider");
    if (slider && String(slider.value) !== String(state.maxParticipants)) {
      slider.value = String(state.maxParticipants);
    }

    setText("sumSlots", String(state.maxParticipants));
    setText("sumRoster", state.rosterMin + "-" + state.rosterMax + " (+" + state.rosterSubs + " subs)");
    setText("sumPlatform", platformLabel(state.platform));
    setText("sumServer", state.serverRegion || "Global");
    setText("launchSlots", String(state.maxParticipants));
    setText("launchSlotsFinal", String(state.maxParticipants));

    var gameName = gameDisplayName(selectedGame);
    var participationLabel = state.participationUi === "solo" ? "Solo" : (state.participationUi === "squad" ? "Squad" : "Team");

    setHtml(
      "configPreview",
      [
        ["Game", gameName],
        ["Format", formatLabel(state.format)],
        ["Participation", participationLabel],
        ["Capacity", String(state.maxParticipants)],
        ["Platform", platformLabel(state.platform)],
        ["Server", state.serverRegion || "Global"]
      ]
        .map(function (row) {
          return '<div class="flex items-center justify-between gap-3 border-b border-white/10 py-2 last:border-0"><span class="text-white/45">' + escapeHtml(row[0]) + '</span><span class="text-right font-semibold text-white/90">' + escapeHtml(row[1]) + "</span></div>";
        })
        .join("")
    );
  }

  function updateEconomySummary() {
    syncEconomyState();

    var entrySummary = state.hasEntryFee
      ? (state.entryFeeCurrency === "DC"
          ? String(Math.max(0, toInt(state.entryFeeAmount, 0))) + " DC"
          : toMoney(state.entryFeeAmount) + " " + state.entryFeeCurrency)
      : "Free";

    var prizeSummary = state.prizeCurrency === "DC"
      ? String(Math.max(0, toInt(state.prizePool, 0))) + " DC"
      : toMoney(state.prizePool) + " " + state.prizeCurrency;

    setText("sumEntry", entrySummary);
    setText("sumCurrency", state.entryFeeCurrency || "BDT");
    setText("sumPrize", prizeSummary);
    setText("launchEntry", entrySummary);
    setText("launchEntryFinal", entrySummary);

    updateExpandPanel("feePanel", state.hasEntryFee);
    toArray(document.querySelectorAll(".payment-method-checkbox")).forEach(function (box) {
      var isCoinMethod = box.value === "deltacoin";
      var coinFee = state.entryFeeCurrency === "DC";
      box.disabled = !state.hasEntryFee || isCoinMethod !== coinFee || isCoinMethod;
      if (isCoinMethod) box.checked = state.hasEntryFee && coinFee;
    });

    var showLan = isStaff && (state.venueMode === "lan" || state.venueMode === "hybrid");
    updateExpandPanel("lanFields", showLan);

    if (!isStaff) {
      updateExpandPanel("lanFields", false);
      var onlineRadio = document.querySelector('input[name="venueMode"][value="online"]');
      if (onlineRadio) {
        onlineRadio.checked = true;
      }
      state.venueMode = "online";
    }
  }

  function updateReviewSummary() {
    syncIdentityState();
    syncArchitectureState();
    syncEconomyState();
    syncRulesState();

    var paymentMethods = state.paymentMethods.length
      ? state.paymentMethods.map(formatLabel).join(", ")
      : "None";

    var entrySummary = state.hasEntryFee
      ? (state.entryFeeCurrency === "DC"
          ? String(Math.max(0, toInt(state.entryFeeAmount, 0))) + " DC"
          : toMoney(state.entryFeeAmount) + " " + state.entryFeeCurrency)
      : "Free";

    var prizeSummary = state.prizeCurrency === "DC"
      ? String(Math.max(0, toInt(state.prizePool, 0))) + " DC"
      : toMoney(state.prizePool) + " " + state.prizeCurrency;

    var shortDate = function (value) { return value ? safeDateLabel(value) : "Not set"; };
    var participation = state.participationUi === "solo" ? "Solo" : (state.participationUi === "squad" ? "Squad" : "Team");
    var plainText = function (id) {
      return Array.from(byId(id)?.childNodes || []).map(function (node) { return node.textContent.trim(); }).filter(Boolean).join(" ");
    };
    var excerpt = function (text) { return text.length > 160 ? text.slice(0, 160) + "…" : text; };
    var checked = function (id) { return Boolean(byId(id)?.checked); };
    var extras = [["enableDynamicSeeding", "Dynamic seeding"], ["enableLiveUpdates", "Live updates"], ["enableCertificates", "Certificates"],
      ["enableChallenges", "Challenges"], ["enableFanVoting", "Fan voting"]]
      .filter(function (item) { return checked(item[0]); }).map(function (item) { return item[1]; }).join(", ");
    var links = collectCommunityLinks();
    var linkText = (Array.isArray(links) ? links : Object.values(links || {}))
      .map(function (link) { return typeof link === "string" ? link : link.url; }).filter(Boolean).join(", ");

    var groups = [
      ["Tournament identity", 2, [["Tournament", state.name || "Not set"], ["Game", gameDisplayName(selectedGame)],
        ["Brief", state.tournamentBrief || "None"], ["Description", excerpt(plainText("description-editor")) || "Not set"],
        ["Community links", linkText || "None"], ["Support", state.supportContact || "None"]]],
      ["Competition structure", 3, [["Format", formatLabel(state.format)], ["Capacity", String(state.maxParticipants)],
        ["Participation", participation], ["Roster", state.rosterMin + "-" + state.rosterMax + " (+" + state.rosterSubs + " subs)"],
        ["Platform", platformLabel(state.platform)], ["Server", state.serverRegion || "Global"],
        ["Result proof", formatLabel(elValue("resultProof", "screenshot"))], ["Extras", extras || "None"]]],
      ["Schedule", 4, [["Registration opens", shortDate(state.registrationStart)], ["Registration closes", shortDate(state.registrationEnd)],
        ["Starts", shortDate(state.tournamentStart)], ["Ends", shortDate(state.tournamentEnd)],
        ["Check-in", checked("enableCheckIn") ? elValue("checkInMinutes", "") + " minutes before start" : "Off"],
        ["Timezone", state.timezone], ["Venue", formatLabel(state.venueMode || "online")], ["Official", state.isOfficial ? "Yes" : "No"]]],
      ["Eligibility and rules", 5, [["Minimum age", elValue("minAge", "none") === "none" ? "No limit" : elValue("minAge", "")],
        ["Country", elValue("countryRestriction", "") || "Open"], ["Rank", elValue("rankRestriction", "") || "Open"],
        ["Rulebook", excerpt(plainText("rulesText-editor")) || "None"]]],
      ["Entry and rewards", 4, [["Entry fee", entrySummary], ["Payment methods", state.hasEntryFee ? paymentMethods : "Not needed"],
        ["Prize pool", prizeSummary], ["Prize split", Number(state.prizePool) > 0
          ? elValue("prizeFirst", "0") + "% / " + elValue("prizeSecond", "0") + "% / " + elValue("prizeThird", "0") + "%" : "None"]]],
      ["Branding", 2, [["Banner", previewImage("bannerPreview") ? "Added" : "Not added"], ["Logo", previewImage("logoPreview") ? "Added" : "Not added"]]]
    ];

    setHtml(
      "reviewContent",
      groups.map(function (group) {
        return '<section><header><h3>' + group[0] + '</h3><button type="button" data-edit-step="' + group[1] +
          '" aria-label="Edit ' + group[0].toLowerCase() + '">Edit</button></header><dl>' +
          group[2].map(function (row) {
            return "<div><dt>" + escapeHtml(row[0]) + "</dt><dd>" + escapeHtml(row[1]) + "</dd></div>";
          }).join("") + "</dl></section>";
      }).join("")
    );
    renderPreview(entrySummary, prizeSummary, participation);
  }

  function previewImage(id) {
    return byId(id)?.querySelector("img")?.src || "";
  }

  // Representative of the public tournament card (banner, else logo) and event header.
  // Images are the local data URLs; nothing is uploaded before submission.
  function renderPreview(entry, prize, participation) {
    var banner = previewImage("bannerPreview");
    var logo = previewImage("logoPreview");
    var art = banner || logo;
    var name = escapeHtml(state.name || "Untitled Tournament");
    var game = escapeHtml(gameDisplayName(selectedGame));
    var start = state.tournamentStart
      ? new Date(state.tournamentStart).toLocaleDateString("en-US", { month: "short", day: "numeric" }) : "Date not set";
    var image = function (src, cls) { return src ? '<img class="' + cls + '" src="' + escapeHtml(src) + '" alt="">' : ""; };
    var card = '<p class="tw-preview-label">Tournament card preview</p><article class="tw-card">' +
      '<div class="tw-card-art">' + (image(art, "") || "<span>No artwork yet</span>") + "<b>" + participation + "</b><b>Draft</b></div>" +
      '<div class="tw-card-body"><p><span>' + game + "</span><span>" + escapeHtml(start) + "</span></p><h4>" + name + "</h4>" +
      "<dl><div><dt>Prize</dt><dd>" + escapeHtml(Number(state.prizePool) > 0 ? prize : "—") + "</dd></div><div><dt>Entry</dt><dd>" +
      escapeHtml(entry) + "</dd></div><div><dt>Slots</dt><dd>0/" + escapeHtml(String(state.maxParticipants)) + "</dd></div></dl></div></article>";
    var header = '<p class="tw-preview-label">Event page header</p><div class="tw-event">' + image(banner, "tw-event-banner") +
      "<div>" + image(logo, "tw-event-logo") + "<span><strong>" + name + "</strong><small>" + game + " · " +
      escapeHtml(formatLabel(state.format)) + " · " + escapeHtml(platformLabel(state.platform)) + "</small></span></div></div>";
    toArray(document.querySelectorAll("[data-card-preview]")).forEach(function (node) {
      node.innerHTML = card + header;
    });
  }

  // Mix a game colour toward white or black until it reads on the theme background.
  function readableColor(hex, toward, isReadable) {
    var match = /^#([0-9a-f]{6})$/i.exec(hex || "");
    if (!match) return "";
    var rgb = [0, 2, 4].map(function (i) { return parseInt(match[1].substr(i, 2), 16); });
    var luminance = function (c) {
      return c.map(function (v) { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); })
        .reduce(function (sum, v, i) { return sum + v * [0.2126, 0.7152, 0.0722][i]; }, 0);
    };
    for (var step = 0; step < 20 && !isReadable(luminance(rgb)); step += 1) {
      rgb = rgb.map(function (v) { return Math.round(v + (toward - v) * 0.12); });
    }
    return "rgb(" + rgb.join(",") + ")";
  }

  function applyGameTheme(game) {
    var efootball = /efootball/i.test(game.slug || "");
    var base = efootball ? "#3d9bff" : game.primary_color;
    // The payload's placeholder purple means no colour was configured.
    if (base === "#7c3aed") base = "";
    var values = {
      "--game-on-dark": readableColor(base, 255, function (l) { return l >= 0.28; }),
      "--game-on-light": readableColor(base, 0, function (l) { return l <= 0.16; }),
      "--game-mark": efootball ? "#ffd60a" : ""
    };
    Object.keys(values).forEach(function (name) {
      if (values[name]) createApp.style.setProperty(name, values[name]);
      else createApp.style.removeProperty(name);
    });
  }

  function applyGameDefaults(game) {
    if (!game) {
      return;
    }
    applyGameTheme(game);

    state.format = ensureSupportedFormat(game.recommended_format || state.format || "single_elimination");
    var platforms = gamePlatforms(game);
    state.platform = platforms.find(function (platform) { return platform.value === game.recommended_platform; })?.value ||
      platforms[0]?.value || "pc";
    setParticipationUi(getDefaultParticipation(game));

    var sizes = getRecommendedSizes(game);
    state.maxParticipants = sizes[0] || 16;

    state.rosterMin = defaultRosterMin(game);
    state.rosterMax = Math.max(state.rosterMin, defaultRosterMax(game));
    state.rosterSubs = defaultRosterSubs(game);
    state.serverRegion = getDefaultServer(game);

    if (byId("rosterMin")) byId("rosterMin").value = String(state.rosterMin);
    if (byId("rosterMax")) byId("rosterMax").value = String(state.rosterMax);
    if (byId("rosterSubs")) byId("rosterSubs").value = String(state.rosterSubs);
    if (byId("serverRegion")) byId("serverRegion").value = state.serverRegion;

    if (byId("capacitySlider")) byId("capacitySlider").value = String(state.maxParticipants);
    setText("capacityLabel", String(state.maxParticipants));

    if (byId("rulesText") && !String(byId("rulesText").value || "").trim() && game.rule_template) {
      setRulebookSource(String(game.rule_template));
    }

    setText("contextIcon", gameFallbackLetters(game));
    setText("contextTitle", gameDisplayName(game));
    setText("contextSub", gameCategory(game) + " protocol");

    var tips = Array.isArray(game.tips) && game.tips.length
      ? game.tips[0]
      : (game.subtitle || "Use game defaults and verify participant rules before launch.");
    setText("contextTip", tips);

    setText("selectedHeroIcon", gameFallbackLetters(game));
    setText("selectedHeroName", gameDisplayName(game));
    setText("quickSlots", String(state.maxParticipants));
    setText("quickRoster", state.rosterMin + "-" + state.rosterMax);
    setText("quickPlatform", platformLabel(state.platform));
    setText("quickServer", state.serverRegion || "Global");
    setText("previewGame", gameDisplayName(game));
    setText("launchGame", gameDisplayName(game));
    setText("launchGameFinal", gameDisplayName(game));

    var advisor = Array.isArray(game.tips) && game.tips.length
      ? game.tips.join(" ")
      : "Verify map/mode rules, anti-cheat expectations, and dispute process before publish.";
    setText("advisorTip", advisor);

    renderFormatCards();
    renderPlatformCards();
    renderSizeChips();
    updateArchitectureSummary();
    updateEconomySummary();
    updateReviewSummary();
  }

  function loadRuleTemplate() {
    if (!selectedGame || !byId("rulesText")) {
      return;
    }
    if (selectedGame.rule_template) {
      setRulebookSource(String(selectedGame.rule_template));
      showToast("Game-specific template loaded");
    } else {
      showToast("No game-specific template found");
    }
  }

  function generateSmartRules() {
    var formatName = formatLabel(state.format);
    var lines = [
      "OwnLobby Tournament Rulebook",
      "",
      "1) Follow all organizer instructions and fair-play standards.",
      "2) Tournament format: " + formatName + ".",
      "3) Result proof requirement: " + formatLabel(state.resultProof) + ".",
      "4) Disputes must include clear evidence within 15 minutes.",
      state.enableCheckIn ? "5) Check-in and schedule times are binding." : "5) Schedule times are binding."
    ];

    if (state.rankRestriction) {
      lines.push("6) Rank restriction: " + state.rankRestriction + ".");
    }

    if (byId("rulesText")) {
      setRulebookSource(lines.join("\n"));
      showToast("Smart rules generated");
    }
  }

  function buildRulesText() {
    var lines = [];

    // Only what the organizer really set: a public rulebook should not list "none" and "n/a".
    var who = [["Minimum age: ", state.minAge], ["Country: ", state.countryRestriction], ["Rank: ", state.rankRestriction]]
      .filter(function (row) { return row[1]; });
    if (who.length) {
      lines.push("\n[Who can join]");
      who.forEach(function (row) { lines.push(row[0] + row[1]); });
    }

    if (state.venueMode === "lan" || state.venueMode === "hybrid") {
      var place = [["Venue: ", elValue("venueName", "")], ["City: ", elValue("venueCity", "")], ["Map: ", elValue("venueMap", "")]]
        .filter(function (row) { return row[1]; });
      if (place.length) {
        lines.push("\n[Where to play]");
        place.forEach(function (row) { lines.push(row[0] + row[1]); });
      }
    }

    if (/^<[a-z]/i.test(state.rulesText)) {
      return state.rulesText + lines.map(function (line) {
        return line.startsWith("\n[")
          ? "<h3>" + escapeHtml(line.trim().slice(1, -1)) + "</h3>"
          : "<p>" + escapeHtml(line) + "</p>";
      }).join("");
    }
    return [state.rulesText, lines.join("\n")].join("\n").trim();
  }

  function toIso(value) {
    if (!value) {
      return null;
    }
    var date = new Date(value);
    if (Number.isNaN(date.getTime())) {
      return null;
    }
    return date.toISOString();
  }

  function communityUrl(platform) {
    var link = state.communityLinks.find(function (entry) { return entry.platform === platform; });
    return link ? link.url : "";
  }

  function buildPayload() {
    syncIdentityState();
    syncArchitectureState();
    syncEconomyState();
    syncRulesState();

    var paymentMethods = state.paymentMethods;

    var entryFeeAmount = "0.00";
    var entryFeeDeltaCoin = 0;

    if (state.hasEntryFee) {
      if (state.entryFeeCurrency === "DC") {
        entryFeeDeltaCoin = Math.max(0, toInt(state.entryFeeAmount, 0));
      } else {
        entryFeeAmount = toMoney(state.entryFeeAmount);
      }
    }

    var prizePool = "0.00";
    var prizeDeltaCoin = 0;
    if (state.prizeCurrency === "DC") {
      prizeDeltaCoin = Math.max(0, toInt(state.prizePool, 0));
    } else {
      prizePool = toMoney(state.prizePool);
    }

    var payload = {
      name: state.name,
      game_id: selectedGame ? selectedGame.id : null,
      format: state.format,
      max_participants: state.maxParticipants,
      roster_min: state.rosterMin,
      roster_max: state.rosterMax,
      roster_subs: state.rosterSubs,
      server_region: state.serverRegion === "Global" ? "" : state.serverRegion,
      registration_start: toIso(state.registrationStart),
      registration_end: toIso(state.registrationEnd),
      tournament_start: toIso(state.tournamentStart),
      tournament_end: toIso(state.tournamentEnd),
      description: state.description,
      platform: state.platform,
      timezone_name: state.timezone,
      mode: state.venueMode,
      venue_name: elValue("venueName", ""),
      venue_city: elValue("venueCity", ""),
      venue_address: elValue("venueAddress", ""),
      venue_map_url: elValue("venueMap", ""),
      social_discord: communityUrl("discord"),
      social_website: communityUrl("website"),
      support_info: state.supportContact,
      participation_type: normalizeParticipationType(),
      has_entry_fee: state.hasEntryFee,
      entry_fee_amount: entryFeeAmount,
      entry_fee_currency: state.hasEntryFee ? state.entryFeeCurrency : "BDT",
      entry_fee_deltacoin: entryFeeDeltaCoin,
      payment_methods: paymentMethods,
      prize_pool: prizePool,
      prize_currency: state.prizeCurrency,
      prize_deltacoin: prizeDeltaCoin,
      prize_distribution: state.prizePool ? {
        percent: { "1": state.prizeFirst, "2": state.prizeSecond, "3": state.prizeThird }
      } : {},
      rules_text: buildRulesText(),
      enable_check_in: state.enableCheckIn,
      check_in_minutes_before: state.checkInMinutes,
      enable_dynamic_seeding: !!state.enableDynamicSeeding,
      enable_live_updates: !!state.enableLiveUpdates,
      enable_certificates: !!state.enableCertificates,
      enable_challenges: !!state.enableChallenges,
      enable_fan_voting: !!state.enableFanVoting,
      is_official: isStaff ? !!state.isOfficial : false,
      meta_description: state.tournamentBrief || ""
    };

    return payload;
  }

  function collectResponseError(data) {
    if (!data || typeof data !== "object") {
      return "Tournament creation failed.";
    }

    // Human-readable message takes priority (402 INSUFFICIENT_DELTACOIN etc.)
    if (data.message) {
      return data.message;
    }
    if (data.detail) {
      return data.detail;
    }

    // Field-level validation errors — surface the first field problem
    if (data.details && typeof data.details === "object") {
      var detailKeys = Object.keys(data.details);
      for (var i = 0; i < detailKeys.length; i += 1) {
        var field = detailKeys[i];
        var msgs = data.details[field];
        if (Array.isArray(msgs) && msgs.length) {
          return field + ": " + msgs[0];
        }
        if (typeof msgs === "string") {
          return field + ": " + msgs;
        }
      }
    }

    if (data.error && typeof data.error === "string" && data.error !== "Validation error") {
      return data.error;
    }

    // Fallback: flatten top-level string/array values
    var keys = Object.keys(data);
    for (var j = 0; j < keys.length; j += 1) {
      var key = keys[j];
      if (key === "code" || key === "error") {
        continue;
      }
      var value = data[key];
      if (Array.isArray(value)) {
        return key + ": " + value.join(", ");
      }
      if (typeof value === "string") {
        return key + ": " + value;
      }
    }

    return data.error || "Tournament creation failed.";
  }

  function submitTournament() {
    var submitButton = byId("btnSubmit");
    if (submitButton && submitButton.disabled) {
      showError("Insufficient Coins balance to host a tournament. Please top up your wallet.");
      return;
    }

    clearError();
    for (var step = 1; step < steps.length; step += 1) {
      if (!validateStep(step)) {
        currentStep = step;
        updateStepperUi();
        return;
      }
    }

    var payload = buildPayload();

    if (!payload.name || !payload.game_id) {
      showError("Please complete required fields before submitting.");
      return;
    }

    submitButton.disabled = true;
    setDeployOverlay(true, "Creating your draft", "Saving tournament details");
    setLoading(true);

    var bannerFile = byId("bannerInput") && byId("bannerInput").files && byId("bannerInput").files[0];
    var logoFile = byId("logoInput") && byId("logoInput").files && byId("logoInput").files[0];
    var hasFiles = !!(bannerFile || logoFile);

    var fetchOptions;
    if (hasFiles) {
      var fd = new FormData();
      var complexFields = ["prize_distribution", "payment_methods", "meta_keywords"];
      Object.keys(payload).forEach(function (key) {
        if (complexFields.indexOf(key) !== -1) {
          fd.append(key, JSON.stringify(payload[key]));
        } else if (payload[key] !== null && payload[key] !== undefined) {
          fd.append(key, String(payload[key]));
        }
      });
      if (bannerFile) fd.append("banner_image", bannerFile);
      if (logoFile) fd.append("thumbnail_image", logoFile);
      fetchOptions = {
        method: "POST",
        headers: { "X-CSRFToken": csrfToken },
        body: fd
      };
    } else {
      fetchOptions = {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken
        },
        body: JSON.stringify(payload)
      };
    }

    fetch(apiCreateUrl, fetchOptions)
      .then(function (response) {
        return response
          .json()
          .catch(function () {
            return {};
          })
          .then(function (data) {
            return {
              ok: response.ok,
              status: response.status,
              data: data
            };
          });
      })
      .then(function (result) {
        if (!result.ok) {
          submitButton.disabled = false;
          setLoading(false);
          setDeployOverlay(false);
          showError(collectResponseError(result.data));
          return;
        }

        setDeployOverlay(true, "Draft created", "Opening the organizer workspace");

        var redirectUrl = result.data.redirect_url;
        if (!redirectUrl && result.data.tournament && result.data.tournament.slug) {
          redirectUrl = "/toc/" + result.data.tournament.slug + "/?onboarding=true";
        }
        if (!redirectUrl) {
          redirectUrl = "/tournaments/";
        }

        window.location.href = redirectUrl;
      })
      .catch(function () {
        submitButton.disabled = false;
        setLoading(false);
        setDeployOverlay(false);
        showError("Network error while creating tournament. Please try again.");
      });
  }

  var richTextEditors = {};

  function initRichTextEditors() {
    document.querySelectorAll('[data-rt-editor]').forEach(function (editor) {
      var field = editor.dataset.rtEditor;
      var input = byId(field);
      var toolbar = editor.previousElementSibling;
      richTextEditors[field] = window.TournamentRichText.mount(input, editor, toolbar, editor.dataset.label);
    });
  }

  function setRulebookSource(value) {
    var input = byId("rulesText");
    if (!input) return;
    var editor = richTextEditors.rulesText;
    if (editor) editor.setData(value);
    else input.value = value;
    input.dispatchEvent(new Event('input', { bubbles: true }));
    state.rulesText = value;
  }

  function bindInputs() {
    var gameSearch = byId("gameSearch");
    if (gameSearch) {
      gameSearch.addEventListener("input", filterGameCards);
    }

    var nameInput = byId("tournamentName");
    if (nameInput) {
      nameInput.addEventListener("input", function () {
        updateIdentityPreview();
        updateReviewSummary();
      });
    }

    ["tournamentBrief", "description", "timezoneSelect", "communityLink", "supportContact"].forEach(function (id) {
      var node = byId(id);
      if (!node) {
        return;
      }
      node.addEventListener("input", function () {
        updateIdentityPreview();
        updateReviewSummary();
      });
      node.addEventListener("change", function () {
        updateIdentityPreview();
        updateReviewSummary();
      });
    });

    // ── File upload preview ───────────────────────────────────────────────
    var MAX_FILE_BYTES = 5 * 1024 * 1024;
    var ALLOWED_TYPES = ["image/jpeg", "image/png", "image/webp", "image/gif"];

    function setupFileUpload(inputId, previewId, emptyId, clearId, errorId) {
      var input = byId(inputId);
      var preview = byId(previewId);
      var empty = byId(emptyId);
      var clearBtn = byId(clearId);
      var errorEl = byId(errorId);
      if (!input || !preview || !empty) return;

      function clearFile() {
        input.value = "";
        preview.replaceChildren();
        preview.classList.add("hidden");
        if (clearBtn) clearBtn.classList.add("hidden");
        empty.classList.remove("hidden");
        if (errorEl) errorEl.classList.add("hidden");
        updateReviewSummary();
      }

      input.addEventListener("change", function () {
        if (errorEl) errorEl.classList.add("hidden");
        var file = input.files && input.files[0];
        if (!file) { clearFile(); return; }
        if (ALLOWED_TYPES.indexOf(file.type) === -1) {
          clearFile();
          if (errorEl) { errorEl.textContent = "Only JPEG, PNG, WEBP or GIF allowed."; errorEl.classList.remove("hidden"); }
          return;
        }
        if (file.size > MAX_FILE_BYTES) {
          clearFile();
          if (errorEl) { errorEl.textContent = "File exceeds 5 MB limit."; errorEl.classList.remove("hidden"); }
          return;
        }
        var reader = new FileReader();
        reader.onload = function (e) {
          if (input.files?.[0] !== file) return;
          var image = document.createElement("img");
          image.className = "h-full w-full object-cover rounded-xl";
          image.alt = previewId === "bannerPreview" ? "Banner preview" : "Logo preview";
          image.src = e.target.result;
          preview.replaceChildren(image);
          preview.classList.remove("hidden");
          if (clearBtn) clearBtn.classList.remove("hidden");
          empty.classList.add("hidden");
          updateReviewSummary();
        };
        reader.readAsDataURL(file);
      });

      if (clearBtn) {
        clearBtn.addEventListener("click", function (e) {
          e.preventDefault();
          e.stopPropagation();
          clearFile();
        });
      }
    }

    setupFileUpload("bannerInput", "bannerPreview", "bannerEmpty", "bannerClear", "bannerError");
    setupFileUpload("logoInput",   "logoPreview",  "logoEmpty",  "logoClear",  "logoError");

    var capacitySlider = byId("capacitySlider");
    if (capacitySlider) {
      capacitySlider.addEventListener("input", function () {
        state.maxParticipants = Math.max(2, Math.min(256, toInt(capacitySlider.value, 16)));
        setText("capacityLabel", String(state.maxParticipants));
        renderSizeChips();
        updateArchitectureSummary();
        updateReviewSummary();
      });
    }

    ["rosterMin", "rosterMax", "rosterSubs", "resultProof", "serverRegion"].forEach(function (id) {
      var node = byId(id);
      if (!node) {
        return;
      }
      node.addEventListener("input", function () {
        updateArchitectureSummary();
        updateReviewSummary();
      });
      node.addEventListener("change", function () {
        updateArchitectureSummary();
        updateReviewSummary();
      });
    });

    var teamBtn = byId("btnTeam");
    if (teamBtn) {
      teamBtn.addEventListener("click", function () {
        setParticipationUi("team");
        updateReviewSummary();
      });
    }

    var soloBtn = byId("btnSolo");
    if (soloBtn) {
      soloBtn.addEventListener("click", function () {
        setParticipationUi("solo");
        updateReviewSummary();
      });
    }

    var squadBtn = byId("btnSquad");
    if (squadBtn) {
      squadBtn.addEventListener("click", function () {
        setParticipationUi("squad");
        updateReviewSummary();
      });
    }

    var advancedToggle = byId("advancedToggle");
    if (advancedToggle) {
      advancedToggle.addEventListener("change", function () {
        updateExpandPanel("advancedPanel", advancedToggle.checked);
      });
    }

    ["enableDynamicSeeding", "enableLiveUpdates", "enableCertificates", "enableChallenges", "enableFanVoting"].forEach(function (id) {
      var node = byId(id);
      if (!node) {
        return;
      }
      node.addEventListener("change", function () {
        updateArchitectureSummary();
      });
    });

    var checkInMinutesInput = byId("checkInMinutes");
    byId("enableCheckIn")?.addEventListener("change", syncArchitectureState);
    if (checkInMinutesInput) {
      checkInMinutesInput.addEventListener("input", function () {
        state.checkInMinutes = Math.max(5, Math.min(120, toInt(checkInMinutesInput.value, 15)));
      });
    }

    var addLinkBtn = byId("addCommunityLink");
    if (addLinkBtn) {
      addLinkBtn.addEventListener("click", function () {
        var container = byId("communityLinksContainer");
        if (!container) return;
        var row = document.createElement("div");
        row.className = "community-link-row flex gap-2";
        row.innerHTML = '<select class="community-link-platform dc-input w-[130px] rounded-xl px-3 py-3 text-sm"><option value="discord">Discord</option><option value="website">Website</option></select><input type="url" class="community-link-url dc-input flex-1 rounded-xl px-4 py-3" placeholder="https://..."><button type="button" class="rounded-xl border border-white/10 bg-white/5 px-2 py-1 text-xs text-white/50 hover:text-red-400 hover:bg-red-500/10 transition" onclick="this.parentElement.remove()">✕</button>';
        container.appendChild(row);
      });
    }

    ["regStart", "regEnd", "checkInOpen", "tourStart", "tourEnd", "entryFeeAmount", "entryFeeCurrency", "prizePool", "prizeCurrency", "prizeFirst", "prizeSecond", "prizeThird", "venueName", "venueCity", "venueAddress", "venueMap"].forEach(function (id) {
      var node = byId(id);
      if (!node) {
        return;
      }
      node.addEventListener("input", function () {
        updateEconomySummary();
        updateReviewSummary();
      });
      node.addEventListener("change", function () {
        updateEconomySummary();
        updateReviewSummary();
      });
    });

    var feeToggle = byId("entryFeeToggle");
    if (feeToggle) {
      feeToggle.addEventListener("change", function () {
        updateEconomySummary();
        updateReviewSummary();
      });
    }

    toArray(document.querySelectorAll(".payment-method-checkbox")).forEach(function (box) {
      box.addEventListener("change", function () {
        updateEconomySummary();
        updateReviewSummary();
      });
    });

    toArray(document.querySelectorAll('input[name="venueMode"]')).forEach(function (radio) {
      if (!isStaff && radio.value !== "online") {
        radio.disabled = true;
      }

      radio.addEventListener("change", function () {
        updateEconomySummary();
        updateReviewSummary();
      });
    });

    var officialToggle = byId("officialToggle");
    if (officialToggle) {
      if (!isStaff) {
        officialToggle.checked = false;
        officialToggle.disabled = true;
      }
      officialToggle.addEventListener("change", function () {
        updateReviewSummary();
      });
    }

    ["minAge", "countryRestriction", "rankRestriction", "rulesText"].forEach(function (id) {
      var node = byId(id);
      if (!node) {
        return;
      }
      node.addEventListener("input", updateReviewSummary);
      node.addEventListener("change", updateReviewSummary);
    });

    var loadTemplateButton = byId("btnLoadRuleTemplate");
    if (loadTemplateButton) {
      loadTemplateButton.addEventListener("click", loadRuleTemplate);
    }

    var generateRulesButton = byId("generateRules");
    if (generateRulesButton) {
      generateRulesButton.addEventListener("click", generateSmartRules);
    }

    var nextInlineButtons = toArray(document.querySelectorAll("[data-next-inline]"));
    nextInlineButtons.forEach(function (button) {
      button.addEventListener("click", nextStep);
    });

    var proceedLaunchButtons = toArray(document.querySelectorAll("[data-proceed-launch]"));
    proceedLaunchButtons.forEach(function (button) {
      button.addEventListener("click", function () {
        var nextBtn = byId("nextBtn");
        if (nextBtn) {
          nextBtn.click();
        }
      });
    });

    var prevButton = byId("prevBtn");
    if (prevButton) {
      prevButton.addEventListener("click", prevStep);
    }

    var nextButton = byId("nextBtn");
    if (nextButton) {
      nextButton.addEventListener("click", nextStep);
    }

    var submitButton = byId("btnSubmit");
    if (submitButton) {
      submitButton.addEventListener("click", submitTournament);
    }


    var desktopGuideButton = byId("desktopGuideBtn");
    if (desktopGuideButton) {
      desktopGuideButton.addEventListener("click", openGuideModal);
    }

    var mobileGuideButton = byId("mobileGuideBtn");
    if (mobileGuideButton) {
      mobileGuideButton.addEventListener("click", openGuideModal);
    }

    var closeGuideButton = byId("closeGuide");
    if (closeGuideButton) {
      closeGuideButton.addEventListener("click", closeGuideModal);
    }

    var guideModal = byId("guideModal");
    if (guideModal) {
      guideModal.addEventListener("click", function (event) {
        if (event.target === guideModal) {
          closeGuideModal();
        }
      });
    }

  }

  function seedScheduleDefaults() {
    var now = new Date();
    var registrationStart = new Date(now.getTime() + 60 * 60 * 1000);
    var registrationEnd = new Date(now.getTime() + 4 * 24 * 60 * 60 * 1000);
    var tournamentStart = new Date(now.getTime() + 7 * 24 * 60 * 60 * 1000);
    var tournamentEnd = new Date(tournamentStart.getTime() + 24 * 60 * 60 * 1000);

    function toLocalValue(date) {
      var local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
      return local.toISOString().slice(0, 16);
    }

    if (byId("regStart")) byId("regStart").value = toLocalValue(registrationStart);
    if (byId("regEnd")) byId("regEnd").value = toLocalValue(registrationEnd);
    if (byId("tourStart")) byId("tourStart").value = toLocalValue(tournamentStart);
    if (byId("tourEnd")) byId("tourEnd").value = toLocalValue(tournamentEnd);

    state.registrationStart = byId("regStart") ? byId("regStart").value : "";
    state.registrationEnd = byId("regEnd") ? byId("regEnd").value : "";
    state.tournamentStart = byId("tourStart") ? byId("tourStart").value : "";
    state.tournamentEnd = byId("tourEnd") ? byId("tourEnd").value : "";
  }

  function initialize() {
    initRichTextEditors();
    renderSteppers();
    renderCategoryFilters();
    renderGameCards();
    renderFormatCards();
    renderPlatformCards();
    renderSizeChips();

    seedScheduleDefaults();
    bindInputs();
    window.lucide?.createIcons?.();
    // Previews are open beside the form on desktop and folded away on small screens.
    var wide = window.matchMedia("(min-width: 1024px)");
    var syncPreviews = function () {
      toArray(document.querySelectorAll(".tw-preview")).forEach(function (node) { node.open = wide.matches; });
    };
    syncPreviews();
    wide.addEventListener("change", syncPreviews);
    // Any choice on any step refreshes the review and previews.
    ["input", "change", "click"].forEach(function (type) {
      byId("tournamentForm").addEventListener(type, function () { updateReviewSummary(); });
    });
    byId("reviewContent").addEventListener("click", function (event) {
      var edit = event.target.closest("[data-edit-step]");
      if (edit) goToStep(edit.dataset.editStep);
    });

    if (selectedGame) {
      applyGameDefaults(selectedGame);
    }

    if (byId("entryFeeCurrency")) {
      state.entryFeeCurrency = byId("entryFeeCurrency").value || "BDT";
    }
    if (byId("prizeCurrency")) {
      state.prizeCurrency = byId("prizeCurrency").value || "BDT";
    }

    updateExpandPanel("feePanel", false);
    var inputTimeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    setText("schedule-input-timezone", "Dates use your device timezone (" + inputTimeZone + ").");
    updateExpandPanel("advancedPanel", false);
    updateExpandPanel("lanFields", false);

    if (!isStaff) {
      var onlineRadio = document.querySelector('input[name="venueMode"][value="online"]');
      if (onlineRadio) {
        onlineRadio.checked = true;
      }
    }

    updateIdentityPreview();
    updateArchitectureSummary();
    updateEconomySummary();
    updateReviewSummary();
    updateStepperUi();

    if (!canAfford && !isStaff) {
      var submitButton = byId("btnSubmit");
      if (submitButton) {
        submitButton.disabled = true;
      }
    }
  }

  window.nextStep = nextStep;
  window.prevStep = prevStep;
  window.goToStep = goToStep;
  window.submitTournament = submitTournament;
  window.loadRuleTemplate = loadRuleTemplate;

  initialize();
})()
