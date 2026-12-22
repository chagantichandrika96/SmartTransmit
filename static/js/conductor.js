/**
 * Section 2: Conductor Electronic Ticket Machine (ETM) & Fare/Boarding Controls
 */
(function () {
  const { escapeHtml, showAlert, hideAlert, fetchJson } = window.SmartTransit;

  const seedEl = document.getElementById("routesSeedData");
  let routesData = seedEl ? JSON.parse(seedEl.textContent) : [];

  const etmForm = document.getElementById("etmTicketForm");
  const etmFeedback = document.getElementById("etmFeedback");
  const etmRefId = document.getElementById("etmRefId");
  const verifyRefBtn = document.getElementById("verifyRefBtn");
  const verifiedBox = document.getElementById("verifiedPassengerBox");

  const busSelect = document.getElementById("etmBusId");
  const routeSelect = document.getElementById("etmRouteId");
  const boardingSelect = document.getElementById("etmBoardingPoint");
  const destinationSelect = document.getElementById("etmDestination");
  const categorySelect = document.getElementById("etmPassengerCategory");
  const paxInput = document.getElementById("etmPassengerCount");
  const paxMinus = document.getElementById("paxMinus");
  const paxPlus = document.getElementById("paxPlus");
  const boardingConfirmedCheck = document.getElementById("etmBoardingConfirmed");
  const clearEtmBtn = document.getElementById("clearEtmBtn");

  const previewNormalFare = document.getElementById("previewNormalFare");
  const previewCategory = document.getElementById("previewCategory");
  const previewDiscount = document.getElementById("previewDiscount");
  const previewPayable = document.getElementById("previewPayable");

  const lcdStatus = document.getElementById("etmLcdStatus");
  const lcdTrip = document.getElementById("etmLcdTrip");
  const lcdTotalFare = document.getElementById("lcdTotalFare");
  const lcdNormalFare = document.getElementById("lcdNormalFare");
  const lcdConcession = document.getElementById("lcdConcession");
  const lcdUnitFare = document.getElementById("lcdUnitFare");
  const lcdPaxCount = document.getElementById("lcdPaxCount");
  const lcdSchemeName = document.getElementById("lcdSchemeName");
  const lcdSchemeStatus = document.getElementById("lcdSchemeStatus");

  const printTicketBtn = document.getElementById("printTicketBtn");
  const ticketEmptyState = document.getElementById("ticketEmptyState");
  const printableTicket = document.getElementById("printableTicket");
  const tktFreeTravelBanner = document.getElementById("tktFreeTravelBanner");

  const fareTableFeedback = document.getElementById("fareTableFeedback");
  const boardingTableFeedback = document.getElementById("boardingTableFeedback");
  const boardingsTableBody = document.getElementById("boardingsTableBody");
  const filterByBusCheck = document.getElementById("filterBySelectedBus");
  const refreshBoardingsBtn = document.getElementById("refreshBoardingsBtn");
  const conductorJourneysBody = document.getElementById("conductorJourneysBody");
  const conductorJourneysFeedback = document.getElementById("conductorJourneysFeedback");
  const refreshConductorJourneysBtn = document.getElementById("refreshConductorJourneysBtn");
  const syncStatusText = document.getElementById("syncStatusText");
  const syncNowBtn = document.getElementById("syncNowBtn");

  let verifiedRef = null;

  function refreshSyncBanner() {
    if (!syncStatusText) return;
    const pending = window.SmartTransit.getPendingSyncItems();
    const online = navigator.onLine;
    if (!online || pending.length > 0) {
      syncStatusText.className = "status-pill pill-amber";
      syncStatusText.textContent = `${online ? "Online" : "Offline"} • ${pending.length} Pending Sync`;
      syncNowBtn?.classList.toggle("hidden", pending.length === 0);
    } else {
      syncStatusText.className = "status-pill pill-green";
      syncStatusText.textContent = "Online • 0 Pending Sync";
      syncNowBtn?.classList.add("hidden");
    }
  }

  async function trySyncPending() {
    refreshSyncBanner();
    const pending = window.SmartTransit.getPendingSyncItems();
    if (pending.length === 0 || !navigator.onLine) return;
    try {
      const res = await window.SmartTransit.flushPendingSync();
      if (res.synced > 0) {
        showAlert(etmFeedback, `Synchronized ${res.synced} locally queued record(s) without duplicates.`, "success");
        await Promise.all([loadBoardings(), loadConductorJourneys()]);
      }
    } catch {
      // Keep local queue untouched until sync succeeds
    } finally {
      refreshSyncBanner();
    }
  }

  function getSelectedRoute() {
    const rid = Number(routeSelect.value);
    return routesData.find((r) => Number(r.id) === rid) || null;
  }

  function populateStops() {
    const route = getSelectedRoute();
    if (!route) return;
    const stops = route.stops || [];

    boardingSelect.innerHTML = stops
      .map((s) => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`)
      .join("");
    destinationSelect.innerHTML = stops
      .map((s) => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`)
      .join("");

    if (stops.length > 1) {
      boardingSelect.selectedIndex = 0;
      destinationSelect.selectedIndex = stops.length - 1;
    }
    updateLiveFare();
  }

  async function updateLiveFare() {
    const routeId = Number(routeSelect.value);
    const boardingPoint = boardingSelect.value;
    const destination = destinationSelect.value;
    const paxCount = Math.max(1, Math.min(10, Number(paxInput.value) || 1));
    paxInput.value = paxCount;
    lcdPaxCount.textContent = String(paxCount);

    if (!routeId || !boardingPoint || !destination || boardingPoint === destination) {
      lcdUnitFare.innerHTML = "&#8377;0.00";
      lcdNormalFare.innerHTML = "&#8377;0.00";
      lcdConcession.innerHTML = "&#8377;0.00";
      lcdTotalFare.innerHTML = "&#8377;0.00";
      previewNormalFare.textContent = "₹0.00";
      previewCategory.textContent = categorySelect.options[categorySelect.selectedIndex]?.text || "General Passenger";
      previewDiscount.textContent = "₹0.00";
      previewPayable.textContent = "₹0.00";
      lcdStatus.textContent = boardingPoint === destination ? "SAME STOP" : "SELECT STOPS";
      return;
    }

    try {
      const calc = await fetchJson("/api/conductor/calculate-fare", {
        method: "POST",
        body: JSON.stringify({
          route_id: routeId,
          boarding_point: boardingPoint,
          destination: destination,
          passenger_count: paxCount,
          passenger_category: categorySelect.value,
        }),
      });
      const normalStr = `₹${Number(calc.normal_fare).toFixed(2)}`;
      const discStr = calc.concession_amount > 0 ? `-₹${Number(calc.concession_amount).toFixed(2)} (${calc.concession_pct}%)` : "₹0.00";
      const payStr = `₹${Number(calc.final_payable_amount).toFixed(2)}`;

      lcdUnitFare.textContent = `₹${Number(calc.unit_fare).toFixed(2)}`;
      lcdNormalFare.textContent = normalStr;
      lcdConcession.textContent = discStr;
      lcdTotalFare.textContent = payStr;
      lcdSchemeName.textContent = calc.passenger_category_label || "General Passenger";
      lcdSchemeStatus.textContent = calc.is_free_travel
        ? "FREE TRAVEL (₹0)"
        : calc.concession_pct > 0
        ? `${calc.concession_pct}% Concession`
        : "Normal Fare";

      previewNormalFare.textContent = normalStr;
      previewCategory.textContent = calc.passenger_category_label || "General Passenger";
      previewDiscount.textContent = discStr;
      previewPayable.textContent = calc.is_free_travel ? "₹0.00 (FREE TRAVEL)" : payStr;

      lcdStatus.textContent = verifiedRef ? "VERIFIED & READY" : "READY";
    } catch {
      lcdUnitFare.textContent = "₹0.00";
      lcdNormalFare.textContent = "₹0.00";
      lcdConcession.textContent = "₹0.00";
      lcdTotalFare.textContent = "₹0.00";
    }
  }

  async function verifyPassenger(refCode) {
    hideAlert(etmFeedback);
    verifiedBox.classList.add("hidden");
    verifiedRef = null;

    const cleaned = (refCode || "").trim().toUpperCase();
    etmRefId.value = cleaned;
    if (!/^ST\d{4,}$/.test(cleaned)) {
      lcdStatus.textContent = "INVALID REF";
      return showAlert(etmFeedback, "Enter a valid Reference ID (e.g., ST1001).");
    }

    try {
      const data = await fetchJson(`/api/conductor/verify/${encodeURIComponent(cleaned)}`);
      verifiedRef = data.reference_id;
      verifiedBox.innerHTML = `
        Verified: <strong>${escapeHtml(data.reference_id)}</strong> &mdash;
        ${escapeHtml(data.full_name)} (${escapeHtml(data.registration_status || "Verified")})
      `;
      verifiedBox.classList.remove("hidden");

      lcdStatus.textContent = "VERIFIED";
      await updateLiveFare();
    } catch (err) {
      if (err.status === 401) {
        window.location.href = "/conductor/login";
        return;
      }
      lcdStatus.textContent = "NOT FOUND";
      showAlert(etmFeedback, err.message);
    }
  }

  function renderPrintableTicket(tkt) {
    document.getElementById("tktTicketId").textContent = tkt.ticket_id;
    document.getElementById("tktTripId").textContent = tkt.trip_id;
    document.getElementById("tktIssuedAt").textContent = tkt.issued_at;
    document.getElementById("tktRefId").textContent = tkt.reference_id;
    document.getElementById("tktPassengerName").textContent = tkt.passenger_name;
    document.getElementById("tktBusNumber").textContent = tkt.bus_number;
    document.getElementById("tktRouteName").textContent = tkt.route_name;
    document.getElementById("tktBoarding").textContent = tkt.boarding_point;
    document.getElementById("tktDestination").textContent = tkt.destination;
    document.getElementById("tktPaxCount").textContent = String(tkt.passenger_count);
    document.getElementById("tktSchemeName").textContent = tkt.passenger_category_label || tkt.scheme_name || "General Passenger";
    document.getElementById("tktNormalFare").textContent = `₹${Number(tkt.normal_fare ?? tkt.total_fare).toFixed(2)}`;
    document.getElementById("tktConcession").textContent =
      Number(tkt.concession_amount || 0) > 0
        ? `-₹${Number(tkt.concession_amount).toFixed(2)} (${tkt.concession_pct ?? 0}%)`
        : "₹0.00";
    document.getElementById("tktBoardingStatus").textContent = tkt.boarding_status;

    const finalAmt = Number(tkt.final_payable_amount ?? tkt.total_fare);
    if (tkt.is_free_travel) {
      tktFreeTravelBanner.classList.remove("hidden");
      document.getElementById("tktTotalFare").textContent = "₹0";
    } else {
      tktFreeTravelBanner.classList.add("hidden");
      document.getElementById("tktTotalFare").textContent = `₹${finalAmt.toFixed(2)}`;
    }

    lcdTrip.textContent = tkt.trip_id;
    ticketEmptyState.classList.add("hidden");
    printableTicket.classList.remove("hidden");
    printTicketBtn.disabled = false;
  }

  async function loadBoardings() {
    const busFilter = filterByBusCheck.checked ? `?bus_id=${encodeURIComponent(busSelect.value)}` : "";
    try {
      const data = await fetchJson(`/api/conductor/boardings${busFilter}`);
      const rows = data.boardings || [];
      if (rows.length === 0) {
        boardingsTableBody.innerHTML = `<tr><td colspan="10" class="empty-cell">No ticketed boardings found for this selection.</td></tr>`;
        return;
      }

      boardingsTableBody.innerHTML = rows
        .map((r) => {
          const isAlighted = r.alighting_status === "Alighted";
          const alightPill = isAlighted
            ? `<span class="status-pill pill-blue">Alighted</span><br><small>${escapeHtml(r.alighting_time || "")}</small>`
            : `<span class="status-pill pill-green">Onboard</span>`;
          const actionBtn = isAlighted
            ? `<button type="button" class="btn btn-ghost btn-sm toggle-alighting-btn" data-jp-id="${r.journey_passenger_id}" data-next="Onboard">Mark Onboard</button>`
            : `<button type="button" class="btn btn-secondary btn-sm toggle-alighting-btn" data-jp-id="${r.journey_passenger_id}" data-next="Alighted">Mark Alighted</button>`;

          return `
            <tr>
              <td><code>${escapeHtml(r.ticket_id)}</code></td>
              <td><code>${escapeHtml(r.trip_id)}</code></td>
              <td><strong>${escapeHtml(r.reference_id)}</strong></td>
              <td>${escapeHtml(r.passenger_name)}</td>
              <td>${escapeHtml(r.bus_number)}</td>
              <td>${escapeHtml(r.boarding_point)} &rarr; ${escapeHtml(r.destination)}</td>
              <td>
                <strong>${escapeHtml(r.scheme_name || "Standard Fare")}</strong><br>
                <small>
                  Pax ${escapeHtml(r.passenger_count)} &bull;
                  Normal &#8377;${Number(r.normal_fare > 0 ? r.normal_fare : r.total_fare).toFixed(2)} &bull;
                  Conc -&#8377;${Number(r.concession_amount || 0).toFixed(2)} &bull;
                  <strong>Pay &#8377;${Number(r.total_fare).toFixed(2)}</strong>
                </small>
              </td>
              <td><span class="status-pill pill-green">Confirmed</span></td>
              <td>${alightPill}</td>
              <td>${actionBtn}</td>
            </tr>
          `;
        })
        .join("");
    } catch (err) {
      boardingsTableBody.innerHTML = `<tr><td colspan="10" class="empty-cell">${escapeHtml(err.message)}</td></tr>`;
    }
  }

  // Event Wiring
  verifyRefBtn.addEventListener("click", () => verifyPassenger(etmRefId.value));
  document.querySelectorAll("[data-etm-ref]").forEach((btn) => {
    btn.addEventListener("click", () => verifyPassenger(btn.getAttribute("data-etm-ref")));
  });

  routeSelect.addEventListener("change", populateStops);
  boardingSelect.addEventListener("change", updateLiveFare);
  destinationSelect.addEventListener("change", updateLiveFare);
  categorySelect.addEventListener("change", updateLiveFare);
  paxInput.addEventListener("change", updateLiveFare);

  paxMinus.addEventListener("click", () => {
    paxInput.value = Math.max(1, (Number(paxInput.value) || 1) - 1);
    updateLiveFare();
  });

  paxPlus.addEventListener("click", () => {
    paxInput.value = Math.min(10, (Number(paxInput.value) || 1) + 1);
    updateLiveFare();
  });

  busSelect.addEventListener("change", () => {
    if (filterByBusCheck.checked) loadBoardings();
  });
  filterByBusCheck.addEventListener("change", loadBoardings);
  refreshBoardingsBtn.addEventListener("click", loadBoardings);

  etmForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideAlert(etmFeedback);

    const refId = etmRefId.value.trim().toUpperCase();
    if (!/^ST\d{4,}$/.test(refId)) {
      return showAlert(etmFeedback, "Enter and verify a valid Passenger Reference ID (e.g., ST1001).");
    }
    if (boardingSelect.value === destinationSelect.value) {
      return showAlert(etmFeedback, "Boarding point and destination cannot be the same.");
    }
    if (!boardingConfirmedCheck.checked) {
      return showAlert(etmFeedback, "Please check 'Confirm Boarding' before issuing the ticket.");
    }

    const ticketPayload = {
      reference_id: refId,
      bus_id: Number(busSelect.value),
      route_id: Number(routeSelect.value),
      boarding_point: boardingSelect.value,
      destination: destinationSelect.value,
      passenger_count: Number(paxInput.value),
      passenger_category: categorySelect.value,
      boarding_confirmed: boardingConfirmedCheck.checked,
    };

    try {
      const result = await fetchJson("/api/conductor/issue-ticket", {
        method: "POST",
        body: JSON.stringify(ticketPayload),
      });
      renderPrintableTicket(result.ticket);
      showAlert(
        etmFeedback,
        `Ticket ${result.ticket.ticket_id} generated (${result.ticket.passenger_category_label}, Payable ₹${Number(result.ticket.final_payable_amount).toFixed(2)})!`,
        "success"
      );
      lcdStatus.textContent = "TICKET ISSUED";
      await Promise.all([loadBoardings(), loadConductorJourneys()]);
    } catch (err) {
      if (err instanceof TypeError || !navigator.onLine) {
        const opId = window.SmartTransit.queuePendingSync("issue_ticket", ticketPayload);
        refreshSyncBanner();
        showAlert(
          etmFeedback,
          `Connection unavailable. Ticket queued locally (${opId}) and preserved for safe synchronization when connectivity returns.`
        );
        return;
      }
      showAlert(etmFeedback, err.message);
    }
  });

  clearEtmBtn.addEventListener("click", () => {
    etmRefId.value = "";
    verifiedRef = null;
    verifiedBox.classList.add("hidden");
    verifiedBox.innerHTML = "";
    categorySelect.value = "GENERAL";
    lcdSchemeName.textContent = "General Passenger";
    lcdSchemeStatus.textContent = "Normal Fare";
    paxInput.value = "1";
    boardingConfirmedCheck.checked = true;
    hideAlert(etmFeedback);
    lcdStatus.textContent = "READY";
    lcdTrip.textContent = "AUTO-LINK";
    updateLiveFare();
  });

  printTicketBtn.addEventListener("click", () => {
    window.print();
  });

  // Editable Demo Fare Table saving
  document.querySelectorAll(".save-fare-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      hideAlert(fareTableFeedback);
      const row = btn.closest("tr");
      const routeId = Number(row.getAttribute("data-route-id"));
      const baseFare = Number(row.querySelector(".base-fare-input").value);
      const perStopFare = Number(row.querySelector(".stop-fare-input").value);

      try {
        const res = await fetchJson(`/api/routes/${routeId}/fare`, {
          method: "POST",
          body: JSON.stringify({ base_fare: baseFare, per_stop_fare: perStopFare }),
        });
        const target = routesData.find((r) => Number(r.id) === routeId);
        if (target) {
          target.base_fare = res.base_fare;
          target.per_stop_fare = res.per_stop_fare;
        }
        showAlert(fareTableFeedback, res.message, "success");
        updateLiveFare();
      } catch (err) {
        showAlert(fareTableFeedback, err.message);
      }
    });
  });

  // Alighting Status Updates
  boardingsTableBody.addEventListener("click", async (e) => {
    const btn = e.target.closest(".toggle-alighting-btn");
    if (!btn) return;
    hideAlert(boardingTableFeedback);

    const jpId = btn.getAttribute("data-jp-id");
    const nextStatus = btn.getAttribute("data-next");
    try {
      const res = await fetchJson(`/api/conductor/alighting/${jpId}`, {
        method: "POST",
        body: JSON.stringify({ alighting_status: nextStatus }),
      });
      showAlert(boardingTableFeedback, res.message, "success");
      await loadBoardings();
    } catch (err) {
      if (err instanceof TypeError || !navigator.onLine) {
        const opId = window.SmartTransit.queuePendingSync("update_alighting", {
          journey_passenger_id: Number(jpId),
          alighting_status: nextStatus,
        });
        refreshSyncBanner();
        showAlert(boardingTableFeedback, `Offline: Alighting update queued locally (${opId}) for sync.`);
        return;
      }
      showAlert(boardingTableFeedback, err.message);
    }
  });

  async function loadConductorJourneys() {
    if (!conductorJourneysBody) return;
    try {
      const data = await fetchJson("/api/conductor/journeys?status=ALL");
      const rows = data.journeys || [];
      if (rows.length === 0) {
        conductorJourneysBody.innerHTML = `<tr><td colspan="8" class="empty-cell">No active or recent journeys found.</td></tr>`;
        return;
      }
      conductorJourneysBody.innerHTML = rows
        .map((j) => {
          const isCompleted = j.status === "Completed";
          const statusPill = isCompleted
            ? `<span class="status-pill pill-blue">Completed</span>`
            : `<span class="status-pill pill-green">Active</span>`;
          const actionBtn = isCompleted
            ? `<small>Completed at ${escapeHtml(j.completed_at || "")}</small>`
            : `<button type="button" class="btn btn-primary btn-sm complete-journey-btn" data-journey-id="${j.journey_id}" data-trip-id="${escapeHtml(j.trip_id)}">Complete Journey</button>`;
          return `
            <tr>
              <td><code>${escapeHtml(j.trip_id)}</code></td>
              <td><strong>${escapeHtml(j.bus_number)}</strong><br><small>${escapeHtml(j.service_category || "")}</small></td>
              <td>${escapeHtml(j.route_name)}</td>
              <td>${escapeHtml(j.driver_name || "Assigned")}</td>
              <td><small>${escapeHtml(j.started_at)}</small></td>
              <td>${escapeHtml(j.ticket_count)} tickets / ${escapeHtml(j.onboard_count)} onboard</td>
              <td>${statusPill}</td>
              <td>${actionBtn}</td>
            </tr>
          `;
        })
        .join("");
    } catch (err) {
      conductorJourneysBody.innerHTML = `<tr><td colspan="8" class="empty-cell">${escapeHtml(err.message)}</td></tr>`;
    }
  }

  conductorJourneysBody?.addEventListener("click", async (e) => {
    const btn = e.target.closest(".complete-journey-btn");
    if (!btn) return;
    hideAlert(conductorJourneysFeedback);

    const journeyId = btn.getAttribute("data-journey-id");
    const tripId = btn.getAttribute("data-trip-id");
    if (!window.confirm(`Confirm Complete Journey for ${tripId}?\n\nOnce completed, no new tickets can be added to ${tripId}, while all passenger manifests and tickets remain preserved.`)) {
      return;
    }
    try {
      const res = await fetchJson(`/api/journeys/${journeyId}/complete`, {
        method: "POST",
        body: JSON.stringify({ confirm: true }),
      });
      showAlert(conductorJourneysFeedback, res.message, "success");
      await loadConductorJourneys();
    } catch (err) {
      showAlert(conductorJourneysFeedback, err.message);
    }
  });

  refreshConductorJourneysBtn?.addEventListener("click", loadConductorJourneys);
  syncNowBtn?.addEventListener("click", trySyncPending);
  window.addEventListener("online", trySyncPending);
  window.addEventListener("offline", refreshSyncBanner);

  // Initial load
  refreshSyncBanner();
  populateStops();
  loadBoardings();
  loadConductorJourneys();
})();
