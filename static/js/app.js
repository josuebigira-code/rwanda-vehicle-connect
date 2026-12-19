/* Rwanda Vehicle Connect - small front-end helpers (HTMX, Alpine, Bootstrap). */
(function () {
  "use strict";

  function getCookie(name) {
    var match = document.cookie.match(new RegExp("(^|;\\s*)" + name + "=([^;]*)"));
    return match ? decodeURIComponent(match[2]) : null;
  }

  // Send the CSRF token with every HTMX request.
  document.addEventListener("htmx:configRequest", function (event) {
    var token = getCookie("csrftoken");
    if (token) {
      event.detail.headers["X-CSRFToken"] = token;
    }
  });

  // Auto-dismiss flash messages after a short delay, but keep them readable.
  window.setTimeout(function () {
    document.querySelectorAll(".flash-stack .alert[data-auto-dismiss]").forEach(function (el) {
      el.classList.remove("show");
      el.classList.add("fade");
      window.setTimeout(function () { el.remove(); }, 300);
    });
  }, 6500);

  // Dashboard mobile sidebar toggle.
  document.addEventListener("click", function (event) {
    var toggle = event.target.closest("[data-dash-toggle]");
    var sidebar = document.querySelector(".dash-sidebar");
    var backdrop = document.querySelector(".dash-backdrop");
    if (toggle && sidebar) {
      var opened = sidebar.classList.toggle("open");
      toggle.setAttribute("aria-expanded", opened ? "true" : "false");
      if (backdrop) { backdrop.classList.toggle("d-none"); }
    }
    if (backdrop && event.target === backdrop && sidebar) {
      sidebar.classList.remove("open");
      backdrop.classList.add("d-none");
    }
  });

  // Dark / light theme toggle with persistence.
  (function () {
    var btn = document.getElementById("theme-toggle");
    var icon = document.getElementById("theme-icon");
    function current() { return document.documentElement.getAttribute("data-theme") || "light"; }
    function syncAria(t) {
      if (btn) { btn.setAttribute("aria-pressed", t === "dark" ? "true" : "false"); }
    }
    function apply(t) {
      document.documentElement.setAttribute("data-theme", t);
      try { localStorage.setItem("rvc-theme", t); } catch (e) {}
      if (icon) { icon.className = t === "dark" ? "bi bi-sun fs-5" : "bi bi-moon-stars fs-5"; }
      syncAria(t);
    }
    if (icon) { icon.className = current() === "dark" ? "bi bi-sun fs-5" : "bi bi-moon-stars fs-5"; }
    syncAria(current());
    if (btn) {
      btn.addEventListener("click", function () {
        apply(current() === "dark" ? "light" : "dark");
      });
    }
  })();

  // Poll payment status while a payment is processing (no redirect-based confirmation).
  document.querySelectorAll("[data-pay-poll]").forEach(function (el) {
    var url = el.getAttribute("data-pay-poll");
    var redirectUrl = el.getAttribute("data-pay-return");
    var attempts = 0;
    var timer = window.setInterval(function () {
      attempts += 1;
      fetch(url, { headers: { "X-Requested-With": "XMLHttpRequest" }, credentials: "same-origin" })
        .then(function (response) { return response.ok ? response.json() : null; })
        .then(function (data) {
          if (!data) { return; }
          if (data.is_successful || data.status === "failed" || data.status === "cancelled") {
            window.clearInterval(timer);
            window.location.href = redirectUrl || data.redirect_url;
          }
        })
        .catch(function () { /* ignore transient network errors */ });
      if (attempts > 80) { window.clearInterval(timer); }
    }, 4000);
  });
})();
