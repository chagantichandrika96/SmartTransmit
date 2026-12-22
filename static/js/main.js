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

    getPendingSyncItems() {
      try {
        return JSON.parse(localStorage.getItem("smarttransit_pending_sync") || "[]");
      } catch {
        return [];
      }
    },

    queuePendingSync(entityType, payload) {
      const items = this.getPendingSyncItems();
      const opId = `OP-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      items.push({
        client_op_id: opId,
        entity_type: entityType,
        payload,
        queued_at: new Date().toISOString(),
      });
      localStorage.setItem("smarttransit_pending_sync", JSON.stringify(items));
      return opId;
    },

    async flushPendingSync() {
      const items = this.getPendingSyncItems();
      if (items.length === 0) return { synced: 0, remaining: 0 };
      const res = await this.fetchJson("/api/sync/push", {
        method: "POST",
        body: JSON.stringify({ operations: items }),
      });
      const results = res.results || [];
      const confirmedIds = new Set(
        results
          .filter((r) => r.status === "Synced" || r.status === "Duplicate Skipped")
          .map((r) => r.client_op_id)
      );
      const remaining = items.filter((it) => !confirmedIds.has(it.client_op_id));
      localStorage.setItem("smarttransit_pending_sync", JSON.stringify(remaining));
      return {
        synced: confirmedIds.size,
        remaining: remaining.length,
        results,
      };
    },
  };
})();
