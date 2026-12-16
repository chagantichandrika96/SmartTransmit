/**
 * SmartTransit Shared UI Utilities
 */
(function () {
  const toggleBtn = document.getElementById("navToggle");
  const mainNav = document.getElementById("mainNav");
  if (toggleBtn && mainNav) {
    toggleBtn.addEventListener("click", () => {
      const isOpen = mainNav.classList.toggle("open");
      toggleBtn.setAttribute("aria-expanded", String(isOpen));
    });
  }

  window.SmartTransit = {
    escapeHtml(value) {
      const div = document.createElement("div");
      div.textContent = value == null ? "" : String(value);
      return div.innerHTML;
    },

    showAlert(el, message, type = "error") {
      if (!el) return;
      el.className = `alert ${type === "success" ? "alert-success" : "alert-error"}`;
      el.textContent = message;
      el.classList.remove("hidden");
    },

    hideAlert(el) {
      if (!el) return;
      el.classList.add("hidden");
      el.textContent = "";
    },

    async fetchJson(url, options = {}) {
      const resp = await fetch(url, {
        headers: {
          "Content-Type": "application/json",
          ...(options.headers || {}),
        },
        ...options,
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        const err = new Error(data.error || `Request failed (${resp.status})`);
        err.status = resp.status;
        err.data = data;
        throw err;
      }
      return data;
    },
  };
})();
