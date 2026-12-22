/**
 * Section 3: Protected Emergency Admin Dashboard
 */
(function () {
  const { escapeHtml, showAlert, hideAlert, fetchJson } = window.SmartTransit;

  const searchForm = document.getElementById("adminSearchForm");
  const searchBusInput = document.getElementById("searchBusNumber");
  const searchTripInput = document.getElementById("searchTripId");
  const searchRefInput = document.getElementById("adminSearchRefId");
  const searchDateInput = document.getElementById("searchJourneyDate");
  const searchStatusSelect = document.getElementById("searchJourneyStatus");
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
                  <small>Ticket: <code>${escapeHtml(p.ticket_id)}</code></small><br>
                  <small>${escapeHtml(p.scheme_name || "Standard Fare")}</small>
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

        const statusClass =
          j.journey_status === "Active"
            ? "pill-green"
            : j.journey_status === "Completed"
            ? "pill-blue"
            : "pill-amber";
        const holdBadge = j.has_active_hold
          ? `<span class="status-pill pill-red">Incident / Legal Hold</span>`
          : "";

        return `
          <div class="card journey-card">
            <div class="journey-meta-bar">
              <div class="journey-title-group">
                <h3>Trip <code>${escapeHtml(j.trip_id)}</code> &mdash; Bus <strong>${escapeHtml(j.bus_number)}</strong> (${escapeHtml(j.bus_type)})</h3>
                <div class="journey-submeta">
                  <span>Route: <strong>${escapeHtml(j.route_name)}</strong></span>
                  <span>Started: ${escapeHtml(j.started_at)}</span>
                  ${j.completed_at ? `<span>Completed: ${escapeHtml(j.completed_at)}</span>` : ""}
                  ${j.archived_at ? `<span>Archived: ${escapeHtml(j.archived_at)}</span>` : ""}
                  <span>Driver: <strong>${escapeHtml(j.driver_name || "Unassigned")}</strong> (${escapeHtml(j.driver_mobile || "--")})</span>
                  <span>Conductor: <strong>${escapeHtml(j.conductor_name || "Assigned")}</strong> (${escapeHtml(j.conductor_mobile || "--")})</span>
                  <span>Onboard Pax: <strong>${escapeHtml(j.onboard_count)}</strong> / Total Ticketed: ${escapeHtml(j.total_ticketed_count)}</span>
                  <span>Status: <span class="status-pill ${statusClass}">${escapeHtml(j.journey_status)}</span> ${holdBadge}</span>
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
    if (searchDateInput?.value.trim()) params.set("journey_date", searchDateInput.value.trim());
    if (searchStatusSelect?.value && searchStatusSelect.value !== "ALL") {
      params.set("status", searchStatusSelect.value);
    }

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
    if (searchDateInput) searchDateInput.value = "";
    if (searchStatusSelect) searchStatusSelect.value = "ALL";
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

  // =========================================================================
  // Concession Rate Settings, Reports & Audit Log
  // =========================================================================
  const schemeConfigContainer = document.getElementById("schemeConfigContainer");
  const schemeConfigFeedback = document.getElementById("schemeConfigFeedback");
  const filterReportScheme = document.getElementById("filterReportScheme");
  const refreshSchemeReportsBtn = document.getElementById("refreshSchemeReportsBtn");
  const schemeSummaryBody = document.getElementById("schemeSummaryBody");
  const schemeTicketsReportBody = document.getElementById("schemeTicketsReportBody");
  const refreshSchemeAuditBtn = document.getElementById("refreshSchemeAuditBtn");
  const schemeAuditLogsBody = document.getElementById("schemeAuditLogsBody");

  async function loadAdminSchemes() {
    if (!schemeConfigContainer) return;
    try {
      const data = await fetchJson("/api/admin/schemes");
      const schemes = data.schemes || [];
      schemeConfigContainer.innerHTML = schemes
        .map((s) => `
            <div class="result-panel scheme-config-item" data-scheme-code="${escapeHtml(s.scheme_code)}">
              <div class="card-header" style="margin-bottom:10px;">
                <div>
                  <strong>${escapeHtml(s.scheme_name)}</strong> (<code>${escapeHtml(s.scheme_code)}</code>)
                  <div class="privacy-subnote">${escapeHtml(s.description)}</div>
                </div>
                <label class="checkbox-label">
                  <input type="checkbox" class="scheme-active-check" ${s.is_active ? "checked" : ""} />
                  <span>Active</span>
                </label>
              </div>
              <div class="form-grid three-col">
                <div class="form-group">
                  <label>Concession Rate (%)</label>
                  <input type="number" class="scheme-def-pct" min="0" max="100" step="1" value="${escapeHtml(s.default_concession_pct)}" />
                </div>
                <div class="form-group">
                  <label>Secondary Rate (%)</label>
                  <input type="number" class="scheme-other-pct" min="0" max="100" step="1" value="${escapeHtml(s.other_services_concession_pct)}" />
                </div>
                <div class="form-group">
                  <label>Audit Reason</label>
                  <input type="text" class="scheme-reason-input" placeholder="e.g., Official rule update" value="Admin concession rate update" />
                </div>
              </div>
              <button type="button" class="btn btn-primary btn-sm save-scheme-btn">Save Concession Setting</button>
            </div>
          `)
        .join("");
    } catch (err) {
      schemeConfigContainer.innerHTML = `<p class="empty-cell">${escapeHtml(err.message)}</p>`;
    }
  }

  async function loadSchemeReports() {
    if (!schemeSummaryBody) return;
    const scheme = filterReportScheme ? filterReportScheme.value : "ALL";
    try {
      const data = await fetchJson(`/api/admin/scheme-reports?scheme_code=${encodeURIComponent(scheme)}`);
      const summary = data.summary || [];
      schemeSummaryBody.innerHTML =
        summary.length === 0
          ? `<tr><td colspan="6" class="empty-cell">No ticket records yet.</td></tr>`
          : summary
              .map(
                (s) => `
                  <tr>
                    <td><strong>${escapeHtml(s.scheme_name)}</strong> (<code>${escapeHtml(s.scheme_code)}</code>)</td>
                    <td>${escapeHtml(s.ticket_count)}</td>
                    <td>${escapeHtml(s.passenger_count)}</td>
                    <td>&#8377;${Number(s.total_normal_fare).toFixed(2)}</td>
                    <td><strong>&#8377;${Number(s.total_reimbursement_claim).toFixed(2)}</strong></td>
                    <td>&#8377;${Number(s.total_payable_collected).toFixed(2)}</td>
                  </tr>
                `
              )
              .join("");

      const tickets = data.tickets || [];
      schemeTicketsReportBody.innerHTML =
        tickets.length === 0
          ? `<tr><td colspan="6" class="empty-cell">No matching tickets found.</td></tr>`
          : tickets
              .map(
                (t) => `
                  <tr>
                    <td><code>${escapeHtml(t.ticket_id)}</code></td>
                    <td><strong>${escapeHtml(t.reference_id)}</strong> &mdash; ${escapeHtml(t.full_name)}</td>
                    <td>${escapeHtml(t.bus_number)}<br><small>${escapeHtml(t.service_category || "")}</small></td>
                    <td><strong>${escapeHtml(t.scheme_name)}</strong>${t.escort_applied ? "<br><small>+Escort Applied</small>" : ""}</td>
                    <td>
                      Normal: &#8377;${Number(t.normal_fare).toFixed(2)}<br>
                      Conc: -&#8377;${Number(t.concession_amount).toFixed(2)}<br>
                      <strong>Pay: &#8377;${Number(t.final_payable_amount).toFixed(2)}</strong>
                    </td>
                    <td><small>${escapeHtml(t.issued_at)}</small></td>
                  </tr>
                `
              )
              .join("");
    } catch (err) {
      schemeSummaryBody.innerHTML = `<tr><td colspan="6" class="empty-cell">${escapeHtml(err.message)}</td></tr>`;
    }
  }

  async function loadSchemeAuditLogs() {
    if (!schemeAuditLogsBody) return;
    try {
      const data = await fetchJson("/api/admin/scheme-audit-logs");
      const logs = data.logs || [];
      if (logs.length === 0) {
        schemeAuditLogsBody.innerHTML = `<tr><td colspan="6" class="empty-cell">No scheme or fare changes logged yet.</td></tr>`;
        return;
      }
      schemeAuditLogsBody.innerHTML = logs
        .map(
          (l) => `
            <tr>
              <td><small>${escapeHtml(l.created_at)}</small></td>
              <td>${escapeHtml(l.actor_username)} (${escapeHtml(l.actor_role)})</td>
              <td><code>${escapeHtml(l.action_type)}</code></td>
              <td>${escapeHtml(l.target_entity)}</td>
              <td class="msg-cell"><small>${escapeHtml(l.old_value || "-")} &rarr; ${escapeHtml(l.new_value || "-")}</small></td>
              <td><small>${escapeHtml(l.reason || "")}</small></td>
            </tr>
          `
        )
        .join("");
    } catch (err) {
      schemeAuditLogsBody.innerHTML = `<tr><td colspan="6" class="empty-cell">${escapeHtml(err.message)}</td></tr>`;
    }
  }

  if (schemeConfigContainer) {
    schemeConfigContainer.addEventListener("click", async (e) => {
      const btn = e.target.closest(".save-scheme-btn");
      if (!btn) return;
      hideAlert(schemeConfigFeedback);

      const card = btn.closest(".scheme-config-item");
      const code = card.getAttribute("data-scheme-code");
      const defPct = Number(card.querySelector(".scheme-def-pct").value);
      const otherPct = Number(card.querySelector(".scheme-other-pct").value);
      const active = card.querySelector(".scheme-active-check").checked;
      const reason = card.querySelector(".scheme-reason-input").value.trim();

      try {
        const res = await fetchJson(`/api/admin/schemes/${encodeURIComponent(code)}`, {
          method: "POST",
          body: JSON.stringify({
            default_concession_pct: defPct,
            other_services_concession_pct: otherPct,
            is_active: active,
            reason: reason,
          }),
        });
        showAlert(schemeConfigFeedback, res.message, "success");
        await loadSchemeAuditLogs();
      } catch (err) {
        showAlert(schemeConfigFeedback, err.message);
      }
    });
  }

  filterReportScheme?.addEventListener("change", loadSchemeReports);
  refreshSchemeReportsBtn?.addEventListener("click", loadSchemeReports);
  refreshSchemeAuditBtn?.addEventListener("click", loadSchemeAuditLogs);

  // =========================================================================
  // Dashboard KPIs, Centralized DB Status, Journey Lifecycle, Retention,
  // Emergency Backup/Recovery, Incidents & System Audit Log
  // =========================================================================
  const kpiPassengers = document.getElementById("kpiPassengers");
  const kpiActiveJourneys = document.getElementById("kpiActiveJourneys");
  const kpiCompletedJourneys = document.getElementById("kpiCompletedJourneys");
  const kpiArchivedJourneys = document.getElementById("kpiArchivedJourneys");
  const kpiDbStatus = document.getElementById("kpiDbStatus");
  const kpiDbDetail = document.getElementById("kpiDbDetail");
  const kpiSyncStatus = document.getElementById("kpiSyncStatus");
  const kpiLatestBackup = document.getElementById("kpiLatestBackup");
  const kpiBackupDetail = document.getElementById("kpiBackupDetail");

  const journeyLifecycleFeedback = document.getElementById("journeyLifecycleFeedback");
  const activeJourneysBody = document.getElementById("activeJourneysBody");
  const completedJourneysBody = document.getElementById("completedJourneysBody");
  const archivedJourneysBody = document.getElementById("archivedJourneysBody");
  const refreshAllJourneysBtn = document.getElementById("refreshAllJourneysBtn");

  const retentionSettingsForm = document.getElementById("retentionSettingsForm");
  const completedRetentionInput = document.getElementById("completedRetentionDays");
  const archivedRetentionInput = document.getElementById("archivedRetentionDays");
  const autoBackupIntervalInput = document.getElementById("autoBackupIntervalMin");
  const autoBackupEnabledCheck = document.getElementById("autoBackupEnabled");

  const backupFeedback = document.getElementById("backupFeedback");
  const backupSummaryBox = document.getElementById("backupSummaryBox");
  const backupsTableBody = document.getElementById("backupsTableBody");
  const createManualBackupBtn = document.getElementById("createManualBackupBtn");
  const runScheduledBackupBtn = document.getElementById("runScheduledBackupBtn");
  const refreshBackupsBtn = document.getElementById("refreshBackupsBtn");

  const incidentsFeedback = document.getElementById("incidentsFeedback");
  const createIncidentForm = document.getElementById("createIncidentForm");
  const incidentsTableBody = document.getElementById("incidentsTableBody");
  const refreshIncidentsBtn = document.getElementById("refreshIncidentsBtn");

  const systemAuditLogsBody = document.getElementById("systemAuditLogsBody");
  const refreshSystemAuditBtn = document.getElementById("refreshSystemAuditBtn");

  async function loadDashboardOverview() {
    if (!kpiPassengers) return;
    try {
      const data = await fetchJson("/api/admin/dashboard-overview");
      const k = data.kpis || {};
      kpiPassengers.textContent = String(k.total_passengers ?? 0);
      kpiActiveJourneys.textContent = String(k.active_journeys ?? 0);
      kpiCompletedJourneys.textContent = String(k.completed_journeys ?? 0);
      kpiArchivedJourneys.textContent = String(k.archived_journeys ?? 0);

      const db = data.db_status || {};
      kpiDbStatus.textContent = db.status || "Unknown";
      kpiDbStatus.style.color = db.healthy ? "var(--success-text)" : "var(--error-text)";
      kpiDbDetail.textContent = db.healthy
        ? `${db.journal_mode || "WAL"} • FK ON (${db.latency_ms ?? 0}ms)`
        : (db.error || "Check DB connection");

      const localPending = window.SmartTransit.getPendingSyncItems().length;
      const serverPending = Number(db.pending_sync_count || 0);
      const totalPending = localPending + serverPending;
      kpiSyncStatus.textContent = totalPending > 0 ? `${totalPending} Pending` : "Synced (0 Pending)";
      kpiSyncStatus.style.color = totalPending > 0 ? "var(--warn-text)" : "var(--success-text)";

      const bkp = data.latest_backup;
      if (bkp) {
        kpiLatestBackup.textContent = bkp.created_at;
        kpiBackupDetail.textContent = `${bkp.backup_type} • ${bkp.file_available ? "Available" : "Missing"}`;
      } else {
        kpiLatestBackup.textContent = "None Created";
        kpiBackupDetail.textContent = "Click Create Manual Backup";
      }

      const ret = data.retention_settings || {};
      if (completedRetentionInput && ret.completed_retention_days) {
        completedRetentionInput.value = ret.completed_retention_days;
      }
      if (archivedRetentionInput && ret.archived_retention_days) {
        archivedRetentionInput.value = ret.archived_retention_days;
      }
      if (autoBackupIntervalInput && ret.auto_backup_interval_minutes) {
        autoBackupIntervalInput.value = ret.auto_backup_interval_minutes;
      }
      if (autoBackupEnabledCheck && ret.auto_backup_enabled !== undefined) {
        autoBackupEnabledCheck.checked = ret.auto_backup_enabled === "1";
      }
    } catch {
      if (kpiDbStatus) {
        kpiDbStatus.textContent = "Error";
        kpiDbStatus.style.color = "var(--error-text)";
      }
    }
  }

  async function loadJourneysLifecycle() {
    if (!activeJourneysBody) return;
    try {
      const data = await fetchJson("/api/admin/journeys?status=ALL");
      const all = data.journeys || [];
      const active = all.filter((j) => j.status === "Active");
      const completed = all.filter((j) => j.status === "Completed");
      const archived = all.filter((j) => j.status === "Archived");

      activeJourneysBody.innerHTML =
        active.length === 0
          ? `<tr><td colspan="6" class="empty-cell">No active journeys.</td></tr>`
          : active
              .map(
                (j) => `
                  <tr>
                    <td><code>${escapeHtml(j.trip_id)}</code></td>
                    <td><strong>${escapeHtml(j.bus_number)}</strong><br><small>${escapeHtml(j.route_name)}</small></td>
                    <td>${escapeHtml(j.driver_name || "Unassigned")}<br><small>${escapeHtml(j.conductor_name || "Conductor")}</small></td>
                    <td><small>${escapeHtml(j.started_at)}</small></td>
                    <td>${escapeHtml(j.ticket_count)} / ${escapeHtml(j.total_passengers)} pax</td>
                    <td>
                      <button type="button" class="btn btn-primary btn-sm admin-complete-journey-btn" data-id="${j.journey_id}" data-trip="${escapeHtml(j.trip_id)}">Complete Journey</button>
                    </td>
                  </tr>
                `
              )
              .join("");

      completedJourneysBody.innerHTML =
        completed.length === 0
          ? `<tr><td colspan="6" class="empty-cell">No completed journeys yet.</td></tr>`
          : completed
              .map(
                (j) => `
                  <tr>
                    <td><code>${escapeHtml(j.trip_id)}</code></td>
                    <td><strong>${escapeHtml(j.bus_number)}</strong><br><small>${escapeHtml(j.route_name)}</small></td>
                    <td>${escapeHtml(j.driver_name || "Unassigned")}<br><small>${escapeHtml(j.conductor_name || "Conductor")}</small></td>
                    <td><small>${escapeHtml(j.started_at)} &rarr; ${escapeHtml(j.completed_at || "")}</small></td>
                    <td>${escapeHtml(j.ticket_count)} / ${escapeHtml(j.total_passengers)} pax</td>
                    <td>
                      <button type="button" class="btn btn-secondary btn-sm admin-archive-journey-btn" data-id="${j.journey_id}" data-trip="${escapeHtml(j.trip_id)}">Archive Journey</button>
                    </td>
                  </tr>
                `
              )
              .join("");

      archivedJourneysBody.innerHTML =
        archived.length === 0
          ? `<tr><td colspan="6" class="empty-cell">No archived journeys yet.</td></tr>`
          : archived
              .map(
                (j) => `
                  <tr>
                    <td><code>${escapeHtml(j.trip_id)}</code></td>
                    <td><strong>${escapeHtml(j.bus_number)}</strong><br><small>${escapeHtml(j.route_name)}</small></td>
                    <td>${escapeHtml(j.driver_name || "Unassigned")}<br><small>${escapeHtml(j.conductor_name || "Conductor")}</small></td>
                    <td>
                      <small>${escapeHtml(j.archived_at || "")}</small><br>
                      ${j.has_active_hold ? `<span class="status-pill pill-red">Legal / Incident Hold</span>` : `<span class="status-pill pill-green">No Active Hold</span>`}
                    </td>
                    <td>${escapeHtml(j.ticket_count)} / ${escapeHtml(j.total_passengers)} pax</td>
                    <td>
                      <div class="action-btn-group">
                        <button type="button" class="btn btn-secondary btn-sm admin-restore-journey-btn" data-id="${j.journey_id}" data-trip="${escapeHtml(j.trip_id)}">Restore</button>
                        <button type="button" class="btn btn-ghost btn-sm admin-delete-journey-btn" data-id="${j.journey_id}" data-trip="${escapeHtml(j.trip_id)}">Permanent Delete</button>
                      </div>
                    </td>
                  </tr>
                `
              )
              .join("");
    } catch (err) {
      activeJourneysBody.innerHTML = `<tr><td colspan="6" class="empty-cell">${escapeHtml(err.message)}</td></tr>`;
    }
  }

  async function refreshJourneyViews() {
    await Promise.all([loadJourneysLifecycle(), loadDashboardOverview(), runAdminSearch(), loadSystemAuditLogs()]);
  }

  document.getElementById("adminJourneyRetentionCard")?.addEventListener("click", async (e) => {
    const completeBtn = e.target.closest(".admin-complete-journey-btn");
    const archiveBtn = e.target.closest(".admin-archive-journey-btn");
    const restoreBtn = e.target.closest(".admin-restore-journey-btn");
    const deleteBtn = e.target.closest(".admin-delete-journey-btn");

    if (!completeBtn && !archiveBtn && !restoreBtn && !deleteBtn) return;
    hideAlert(journeyLifecycleFeedback);

    try {
      if (completeBtn) {
        const trip = completeBtn.getAttribute("data-trip");
        if (!window.confirm(`Complete journey ${trip}?\n\nNo new tickets can be added after completion, and all passenger & ticket records will be preserved.`)) return;
        const res = await fetchJson(`/api/journeys/${completeBtn.getAttribute("data-id")}/complete`, {
          method: "POST",
          body: JSON.stringify({ confirm: true }),
        });
        showAlert(journeyLifecycleFeedback, res.message, "success");
      } else if (archiveBtn) {
        const trip = archiveBtn.getAttribute("data-trip");
        if (!window.confirm(`Archive completed journey ${trip}?\n\nOnly the journey record moves to Archived Journeys. Passenger profiles and permanent Reference IDs remain active.`)) return;
        const res = await fetchJson(`/api/admin/journeys/${archiveBtn.getAttribute("data-id")}/archive`, {
          method: "POST",
          body: JSON.stringify({ confirm: true }),
        });
        showAlert(journeyLifecycleFeedback, res.message, "success");
      } else if (restoreBtn) {
        const trip = restoreBtn.getAttribute("data-trip");
        if (!window.confirm(`Restore archived journey ${trip} back to Completed Journeys?`)) return;
        const res = await fetchJson(`/api/admin/journeys/${restoreBtn.getAttribute("data-id")}/restore`, {
          method: "POST",
          body: JSON.stringify({ confirm: true }),
        });
        showAlert(journeyLifecycleFeedback, res.message, "success");
      } else if (deleteBtn) {
        const trip = deleteBtn.getAttribute("data-trip");
        if (!window.confirm(`PERMANENT DELETION WARNING for Archived Journey ${trip}:\n\nThis removes the archived journey and its trip tickets while preserving permanent passenger profiles and Reference IDs. Proceed?`)) return;
        const reason = window.prompt(`Enter audit reason for permanent deletion of ${trip}:`, "Retention policy cleanup approved");
        if (!reason) return;
        const res = await fetchJson(`/api/admin/journeys/${deleteBtn.getAttribute("data-id")}/delete-permanent`, {
          method: "POST",
          body: JSON.stringify({ confirm_permanent_delete: true, reason }),
        });
        showAlert(journeyLifecycleFeedback, res.message, "success");
      }
      await refreshJourneyViews();
    } catch (err) {
      showAlert(journeyLifecycleFeedback, err.message);
    }
  });

  retentionSettingsForm?.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideAlert(journeyLifecycleFeedback);
    try {
      const res = await fetchJson("/api/admin/retention", {
        method: "POST",
        body: JSON.stringify({
          completed_retention_days: Number(completedRetentionInput.value),
          archived_retention_days: Number(archivedRetentionInput.value),
          auto_backup_interval_minutes: Number(autoBackupIntervalInput.value),
          auto_backup_enabled: autoBackupEnabledCheck.checked,
        }),
      });
      showAlert(journeyLifecycleFeedback, res.message, "success");
      await Promise.all([loadDashboardOverview(), loadSystemAuditLogs()]);
    } catch (err) {
      showAlert(journeyLifecycleFeedback, err.message);
    }
  });

  refreshAllJourneysBtn?.addEventListener("click", loadJourneysLifecycle);

  // Backups & Recovery
  async function loadBackups() {
    if (!backupsTableBody) return;
    try {
      const data = await fetchJson("/api/admin/backups");
      const latest = data.latest_backup;
      if (latest) {
        const counts = latest.record_counts || {};
        backupSummaryBox.innerHTML = `
          <div class="kv-list">
            <div class="kv-row"><span>Last Successful Backup</span><strong>${escapeHtml(latest.created_at)} (${escapeHtml(latest.backup_type)})</strong></div>
            <div class="kv-row"><span>Backup Status &amp; Availability</span><span class="status-pill pill-green">${escapeHtml(latest.status)} &bull; Available on Storage</span></div>
            <div class="kv-row"><span>Latest File &amp; Size</span><code>${escapeHtml(latest.filename)}</code> (${escapeHtml(latest.size_bytes)} bytes)</div>
            <div class="kv-row"><span>Storage Directory</span><code>${escapeHtml(data.storage_location)}</code></div>
            <div class="kv-row"><span>Backed-Up Records</span><span>Passengers: ${escapeHtml(counts.passengers ?? 0)} &bull; Contacts: ${escapeHtml(counts.emergency_contacts ?? 0)} &bull; Journeys: ${escapeHtml(counts.journeys ?? 0)} &bull; Tickets: ${escapeHtml(counts.tickets ?? 0)} &bull; Incidents: ${escapeHtml(counts.emergency_incidents ?? 0)}</span></div>
          </div>
        `;
      } else {
        backupSummaryBox.innerHTML = `
          <div class="kv-list">
            <div class="kv-row"><span>Backup Availability</span><span class="status-pill pill-amber">No verified backup yet</span></div>
            <div class="kv-row"><span>Storage Directory</span><code>${escapeHtml(data.storage_location)}</code></div>
          </div>
        `;
      }

      const rows = data.backups || [];
      if (rows.length === 0) {
        backupsTableBody.innerHTML = `<tr><td colspan="6" class="empty-cell">No backup history recorded yet. Click Create Manual Backup.</td></tr>`;
        return;
      }

      backupsTableBody.innerHTML = rows
        .map((b) => {
          const counts = b.record_counts || {};
          const availPill = b.file_available
            ? `<span class="status-pill pill-green">Completed &bull; Available</span>`
            : `<span class="status-pill pill-red">${escapeHtml(b.status)} &bull; Unavailable</span>`;
          const actions = b.file_available
            ? `
              <div class="action-btn-group">
                <button type="button" class="btn btn-secondary btn-sm restore-backup-btn" data-id="${b.id}" data-file="${escapeHtml(b.filename)}" data-mode="merge">Safe Merge Restore</button>
                <button type="button" class="btn btn-ghost btn-sm restore-backup-btn" data-id="${b.id}" data-file="${escapeHtml(b.filename)}" data-mode="snapshot">Snapshot Restore</button>
              </div>
            `
            : `<small>N/A</small>`;
          return `
            <tr>
              <td><small>${escapeHtml(b.created_at)}</small></td>
              <td><code>${escapeHtml(b.filename)}</code><br><small>${escapeHtml(b.backup_type)} by ${escapeHtml(b.created_by)}</small></td>
              <td>${availPill}</td>
              <td><small>${escapeHtml(b.size_bytes)} B<br>Pax:${escapeHtml(counts.passengers ?? 0)} J:${escapeHtml(counts.journeys ?? 0)} T:${escapeHtml(counts.tickets ?? 0)}</small></td>
              <td><code>${escapeHtml((b.sha256_checksum || "").slice(0, 12) || "--")}</code></td>
              <td>${actions}</td>
            </tr>
          `;
        })
        .join("");
    } catch (err) {
      backupsTableBody.innerHTML = `<tr><td colspan="6" class="empty-cell">${escapeHtml(err.message)}</td></tr>`;
    }
  }

  createManualBackupBtn?.addEventListener("click", async () => {
    hideAlert(backupFeedback);
    try {
      const res = await fetchJson("/api/admin/backups/create", {
        method: "POST",
        body: JSON.stringify({ notes: "Manual Admin Emergency Backup" }),
      });
      showAlert(backupFeedback, res.message, "success");
      await Promise.all([loadBackups(), loadDashboardOverview(), loadSystemAuditLogs()]);
    } catch (err) {
      showAlert(backupFeedback, err.message);
    }
  });

  runScheduledBackupBtn?.addEventListener("click", async () => {
    hideAlert(backupFeedback);
    try {
      const res = await fetchJson("/api/admin/backups/run-scheduled", {
        method: "POST",
        body: JSON.stringify({ force: true }),
      });
      showAlert(backupFeedback, res.message, "success");
      await Promise.all([loadBackups(), loadDashboardOverview(), loadSystemAuditLogs()]);
    } catch (err) {
      showAlert(backupFeedback, err.message);
    }
  });

  refreshBackupsBtn?.addEventListener("click", loadBackups);

  backupsTableBody?.addEventListener("click", async (e) => {
    const btn = e.target.closest(".restore-backup-btn");
    if (!btn) return;
    hideAlert(backupFeedback);

    const id = btn.getAttribute("data-id");
    const file = btn.getAttribute("data-file");
    const mode = btn.getAttribute("data-mode");
    const msg =
      mode === "merge"
        ? `Run SAFE MERGE RECOVERY from ${file}?\n\nA Pre-Restore Safety backup of your current database will be created first. Missing records from the backup will be restored without overwriting existing records.`
        : `Run FULL SNAPSHOT RESTORE from ${file}?\n\nA Pre-Restore Safety backup of your current database will be created first so no data is permanently lost. Confirm snapshot restore?`;
    if (!window.confirm(msg)) return;

    try {
      const res = await fetchJson(`/api/admin/backups/${id}/restore`, {
        method: "POST",
        body: JSON.stringify({
          confirm: true,
          restore_mode: mode,
          confirm_overwrite: mode === "snapshot",
        }),
      });
      showAlert(backupFeedback, res.message, "success");
      await Promise.all([
        loadBackups(),
        loadDashboardOverview(),
        loadJourneysLifecycle(),
        runAdminSearch(),
        loadSystemAuditLogs(),
      ]);
    } catch (err) {
      showAlert(backupFeedback, err.message);
    }
  });

  // Emergency Incidents & Legal Hold
  async function loadIncidents() {
    if (!incidentsTableBody) return;
    try {
      const data = await fetchJson("/api/admin/incidents");
      const rows = data.incidents || [];
      if (rows.length === 0) {
        incidentsTableBody.innerHTML = `<tr><td colspan="6" class="empty-cell">No emergency incidents recorded.</td></tr>`;
        return;
      }
      incidentsTableBody.innerHTML = rows
        .map((i) => {
          const pill =
            i.status === "Resolved"
              ? `<span class="status-pill pill-green">Resolved</span>`
              : `<span class="status-pill pill-red">${escapeHtml(i.status)}</span>`;
          const holdText = i.legal_hold ? `<br><span class="status-pill pill-amber">Legal Hold Active</span>` : "";
          const actionBtn =
            i.status === "Resolved"
              ? `<small>Closed ${escapeHtml(i.resolved_at || "")}</small>`
              : `<button type="button" class="btn btn-secondary btn-sm resolve-incident-btn" data-id="${i.id}">Resolve &amp; Release Hold</button>`;
          return `
            <tr>
              <td><code>${escapeHtml(i.incident_code)}</code><br><small>${escapeHtml(i.created_at)}</small></td>
              <td>${escapeHtml(i.trip_id || "General")}<br><small>${escapeHtml(i.bus_number || "--")}</small></td>
              <td><strong>${escapeHtml(i.incident_type)}</strong><br><small>Severity: ${escapeHtml(i.severity)}</small></td>
              <td class="msg-cell">${escapeHtml(i.description)}</td>
              <td>${pill}${holdText}</td>
              <td>${actionBtn}</td>
            </tr>
          `;
        })
        .join("");
    } catch (err) {
      incidentsTableBody.innerHTML = `<tr><td colspan="6" class="empty-cell">${escapeHtml(err.message)}</td></tr>`;
    }
  }

  createIncidentForm?.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideAlert(incidentsFeedback);
    try {
      const res = await fetchJson("/api/admin/incidents", {
        method: "POST",
        body: JSON.stringify({
          trip_id: document.getElementById("incTripId").value.trim(),
          incident_type: document.getElementById("incType").value.trim(),
          severity: document.getElementById("incSeverity").value,
          description: document.getElementById("incDescription").value.trim(),
          legal_hold: document.getElementById("incLegalHold").checked,
        }),
      });
      createIncidentForm.reset();
      document.getElementById("incLegalHold").checked = true;
      showAlert(incidentsFeedback, res.message, "success");
      await Promise.all([loadIncidents(), loadJourneysLifecycle(), loadDashboardOverview(), runAdminSearch(), loadSystemAuditLogs()]);
    } catch (err) {
      showAlert(incidentsFeedback, err.message);
    }
  });

  incidentsTableBody?.addEventListener("click", async (e) => {
    const btn = e.target.closest(".resolve-incident-btn");
    if (!btn) return;
    hideAlert(incidentsFeedback);
    try {
      const res = await fetchJson(`/api/admin/incidents/${btn.getAttribute("data-id")}/status`, {
        method: "POST",
        body: JSON.stringify({ status: "Resolved", legal_hold: false }),
      });
      showAlert(incidentsFeedback, res.message, "success");
      await Promise.all([loadIncidents(), loadJourneysLifecycle(), loadDashboardOverview(), runAdminSearch(), loadSystemAuditLogs()]);
    } catch (err) {
      showAlert(incidentsFeedback, err.message);
    }
  });

  refreshIncidentsBtn?.addEventListener("click", loadIncidents);

  // System Audit Log
  async function loadSystemAuditLogs() {
    if (!systemAuditLogsBody) return;
    try {
      const data = await fetchJson("/api/admin/system-audit-logs");
      const rows = data.logs || [];
      if (rows.length === 0) {
        systemAuditLogsBody.innerHTML = `<tr><td colspan="6" class="empty-cell">No system audit activities recorded yet.</td></tr>`;
        return;
      }
      systemAuditLogsBody.innerHTML = rows
        .map(
          (l) => `
            <tr>
              <td><small>${escapeHtml(l.created_at)}</small></td>
              <td>${escapeHtml(l.actor_username)} (${escapeHtml(l.actor_role)})</td>
              <td><span class="status-pill pill-blue">${escapeHtml(l.category)}</span></td>
              <td><code>${escapeHtml(l.action_type)}</code></td>
              <td>${escapeHtml(l.target_entity)}</td>
              <td class="msg-cell"><small>${escapeHtml(l.details || "")}</small></td>
            </tr>
          `
        )
        .join("");
    } catch (err) {
      systemAuditLogsBody.innerHTML = `<tr><td colspan="6" class="empty-cell">${escapeHtml(err.message)}</td></tr>`;
    }
  }

  refreshSystemAuditBtn?.addEventListener("click", loadSystemAuditLogs);

  // Initial Dashboard Load
  loadDashboardOverview();
  runAdminSearch();
  loadNotificationLogs();
  loadAdminSchemes();
  loadSchemeReports();
  loadSchemeAuditLogs();
  loadJourneysLifecycle();
  loadBackups();
  loadIncidents();
  loadSystemAuditLogs();
})();
