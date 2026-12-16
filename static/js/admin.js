/**
 * Section 3: Protected Emergency Admin Dashboard
 */
(function () {
  const { escapeHtml, showAlert, hideAlert, fetchJson } = window.SmartTransit;

  const searchForm = document.getElementById("adminSearchForm");
  const searchBusInput = document.getElementById("searchBusNumber");
  const searchTripInput = document.getElementById("searchTripId");
  const searchRefInput = document.getElementById("adminSearchRefId");
  const clearSearchBtn = document.getElementById("clearAdminSearchBtn");
  const searchFeedback = document.getElementById("adminSearchFeedback");
  const journeysContainer = document.getElementById("journeysResultsContainer");

  const notifyModal = document.getElementById("notifyModal");
  const closeNotifyModal = document.getElementById("closeNotifyModal");
  const cancelNotifyModal = document.getElementById("cancelNotifyModal");
  const simulateNotifyForm = document.getElementById("simulateNotifyForm");
  const notifyModalFeedback = document.getElementById("notifyModalFeedback");
  const notifyJourneyId = document.getElementById("notifyJourneyId");
  const notifyPassengerId = document.getElementById("notifyPassengerId");
  const notifyTargetSummary = document.getElementById("notifyTargetSummary");
  const notifyAlertType = document.getElementById("notifyAlertType");
  const notifySimStatus = document.getElementById("notifySimStatus");
  const notifyCustomNote = document.getElementById("notifyCustomNote");

  const logsBody = document.getElementById("notificationLogsBody");
  const logsFeedback = document.getElementById("logsFeedback");
  const refreshLogsBtn = document.getElementById("refreshLogsBtn");

  function statusPillHtml(status) {
    if (status === "Simulated Sent") return `<span class="status-pill pill-green">Simulated Sent</span>`;
    if (status === "Pending") return `<span class="status-pill pill-amber">Pending</span>`;
    return `<span class="status-pill pill-red">Failed</span>`;
  }

  function renderJourneys(journeys) {
    if (!journeys || journeys.length === 0) {
      journeysContainer.innerHTML = `<div class="card"><p class="empty-cell">No journeys or linked passengers match your search criteria.</p></div>`;
      return;
    }

    journeysContainer.innerHTML = journeys
      .map((j) => {
        const passengerRows = (j.passengers || [])
          .map((p) => {
            const contactsHtml = (p.emergency_contacts || [])
              .map(
                (c) => `
                  <div class="ec-item">
                    <strong>EC${escapeHtml(c.priority)} (${escapeHtml(c.relationship)}):</strong>
                    ${escapeHtml(c.contact_name)} &bull; <code>${escapeHtml(c.contact_mobile)}</code>
                  </div>
                `
              )
              .join("");

            const alightBadge =
              p.alighting_status === "Alighted"
                ? `<span class="status-pill pill-blue">Alighted</span>`
                : `<span class="status-pill pill-green">Onboard</span>`;

            return `
              <tr>
                <td>
                  <strong>${escapeHtml(p.reference_id)}</strong><br>
                  <small>Ticket: <code>${escapeHtml(p.ticket_id)}</code></small>
                </td>
                <td>
                  <strong>${escapeHtml(p.full_name)}</strong><br>
                  <small>Age: ${escapeHtml(p.age)} &bull; Mob: <code>${escapeHtml(p.mobile_number)}</code></small>
                </td>
                <td>
                  ${escapeHtml(p.boarding_point)} &rarr; ${escapeHtml(p.destination)}<br>
                  <small>Pax: ${escapeHtml(p.passenger_count)} &bull; Boarded: ${escapeHtml(p.boarding_time)}</small>
                </td>
                <td>${alightBadge}</td>
                <td><div class="ec-list">${contactsHtml || "<em>None</em>"}</div></td>
                <td>
                  <button
                    type="button"
                    class="btn btn-secondary btn-sm open-notify-btn"
                    data-journey-id="${j.journey_id}"
                    data-passenger-id="${p.passenger_id}"
                    data-summary="Passenger ${escapeHtml(p.full_name)} (${escapeHtml(p.reference_id)}) on Bus ${escapeHtml(j.bus_number)} (${escapeHtml(j.trip_id)})"
                  >
                    Simulate Alert
                  </button>
                </td>
              </tr>
            `;
          })
          .join("");

        return `
          <div class="card journey-card">
            <div class="journey-meta-bar">
              <div class="journey-title-group">
                <h3>Trip <code>${escapeHtml(j.trip_id)}</code> &mdash; Bus <strong>${escapeHtml(j.bus_number)}</strong> (${escapeHtml(j.bus_type)})</h3>
                <div class="journey-submeta">
                  <span>Route: <strong>${escapeHtml(j.route_name)}</strong></span>
                  <span>Started: ${escapeHtml(j.started_at)}</span>
                  <span>Onboard Pax: <strong>${escapeHtml(j.onboard_count)}</strong> / Total Ticketed: ${escapeHtml(j.total_ticketed_count)}</span>
                  <span>Status: <span class="status-pill ${j.journey_status === "Active" ? "pill-green" : "pill-blue"}">${escapeHtml(j.journey_status)}</span></span>
                </div>
              </div>
              <button
                type="button"
                class="btn btn-primary btn-sm open-notify-btn"
                data-journey-id="${j.journey_id}"
                data-passenger-id="ALL"
                data-summary="ALL linked passengers on Bus ${escapeHtml(j.bus_number)} (Trip ${escapeHtml(j.trip_id)} - ${escapeHtml(j.route_name)})"
              >
                Simulate Bus-Wide Alert
              </button>
            </div>

            <div class="table-responsive">
              <table class="data-table">
                <thead>
                  <tr>
                    <th>Ref / Ticket ID</th>
                    <th>Passenger Details (Authorized)</th>
                    <th>Journey Segment</th>
                    <th>Status</th>
                    <th>Emergency Contacts (Admin Only)</th>
                    <th>Demo Alert</th>
                  </tr>
                </thead>
                <tbody>
                  ${passengerRows || `<tr><td colspan="6" class="empty-cell">No passengers recorded on this journey yet.</td></tr>`}
                </tbody>
              </table>
            </div>
          </div>
        `;
      })
      .join("");
  }

  async function runAdminSearch() {
    hideAlert(searchFeedback);
    const params = new URLSearchParams();
    if (searchBusInput.value.trim()) params.set("bus_number", searchBusInput.value.trim());
    if (searchTripInput.value.trim()) params.set("trip_id", searchTripInput.value.trim());
    if (searchRefInput.value.trim()) params.set("reference_id", searchRefInput.value.trim());

    try {
      const data = await fetchJson(`/api/admin/search?${params.toString()}`);
      renderJourneys(data.journeys || []);
    } catch (err) {
      if (err.status === 401) {
        window.location.href = "/admin/login";
        return;
      }
      showAlert(searchFeedback, err.message);
    }
  }

  async function loadNotificationLogs() {
    try {
      const data = await fetchJson("/api/admin/notifications");
      const logs = data.notifications || [];
      if (logs.length === 0) {
        logsBody.innerHTML = `<tr><td colspan="7" class="empty-cell">No simulated notifications logged yet.</td></tr>`;
        return;
      }

      logsBody.innerHTML = logs
        .map(
          (l) => `
            <tr>
              <td><small>${escapeHtml(l.created_at)}</small></td>
              <td><code>${escapeHtml(l.trip_id)}</code><br><strong>${escapeHtml(l.reference_id)}</strong></td>
              <td><strong>${escapeHtml(l.contact_name)}</strong><br><code>${escapeHtml(l.contact_mobile)}</code></td>
              <td>${escapeHtml(l.alert_type)}</td>
              <td class="msg-cell">${escapeHtml(l.message)}</td>
              <td>${statusPillHtml(l.status)}</td>
              <td>
                <div class="action-btn-group">
                  <button type="button" class="btn btn-secondary btn-sm log-status-btn" data-log-id="${l.id}" data-status="Simulated Sent">Sent</button>
                  <button type="button" class="btn btn-ghost btn-sm log-status-btn" data-log-id="${l.id}" data-status="Pending">Pending</button>
                  <button type="button" class="btn btn-ghost btn-sm log-status-btn" data-log-id="${l.id}" data-status="Failed">Failed</button>
                </div>
              </td>
            </tr>
          `
        )
        .join("");
    } catch (err) {
      logsBody.innerHTML = `<tr><td colspan="7" class="empty-cell">${escapeHtml(err.message)}</td></tr>`;
    }
  }

  function openModal(journeyId, passengerId, summary) {
    hideAlert(notifyModalFeedback);
    notifyJourneyId.value = journeyId;
    notifyPassengerId.value = passengerId;
    notifyTargetSummary.textContent = `Target: ${summary}`;
    notifyCustomNote.value = "";
    notifyModal.classList.remove("hidden");
  }

  function hideModal() {
    notifyModal.classList.add("hidden");
  }

  // Event Listeners
  searchForm.addEventListener("submit", (e) => {
    e.preventDefault();
    runAdminSearch();
  });

  clearSearchBtn.addEventListener("click", () => {
    searchBusInput.value = "";
    searchTripInput.value = "";
    searchRefInput.value = "";
    hideAlert(searchFeedback);
    runAdminSearch();
  });

  journeysContainer.addEventListener("click", (e) => {
    const btn = e.target.closest(".open-notify-btn");
    if (!btn) return;
    openModal(
      btn.getAttribute("data-journey-id"),
      btn.getAttribute("data-passenger-id"),
      btn.getAttribute("data-summary")
    );
  });

  closeNotifyModal.addEventListener("click", hideModal);
  cancelNotifyModal.addEventListener("click", hideModal);
  notifyModal.addEventListener("click", (e) => {
    if (e.target === notifyModal) hideModal();
  });

  simulateNotifyForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideAlert(notifyModalFeedback);

    try {
      const res = await fetchJson("/api/admin/notify", {
        method: "POST",
        body: JSON.stringify({
          journey_id: Number(notifyJourneyId.value),
          passenger_id: notifyPassengerId.value,
          alert_type: notifyAlertType.value,
          status: notifySimStatus.value,
          custom_note: notifyCustomNote.value.trim(),
        }),
      });
      hideModal();
      showAlert(logsFeedback, res.message, "success");
      await loadNotificationLogs();
    } catch (err) {
      showAlert(notifyModalFeedback, err.message);
    }
  });

  logsBody.addEventListener("click", async (e) => {
    const btn = e.target.closest(".log-status-btn");
    if (!btn) return;
    hideAlert(logsFeedback);

    const logId = btn.getAttribute("data-log-id");
    const status = btn.getAttribute("data-status");
    try {
      const res = await fetchJson(`/api/admin/notifications/${logId}/status`, {
        method: "POST",
        body: JSON.stringify({ status }),
      });
      showAlert(logsFeedback, res.message, "success");
      await loadNotificationLogs();
    } catch (err) {
      showAlert(logsFeedback, err.message);
    }
  });

  refreshLogsBtn.addEventListener("click", loadNotificationLogs);

  // Initial Dashboard Load
  runAdminSearch();
  loadNotificationLogs();
})();
