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
  const paxInput = document.getElementById("etmPassengerCount");
  const paxMinus = document.getElementById("paxMinus");
  const paxPlus = document.getElementById("paxPlus");
  const boardingConfirmedCheck = document.getElementById("etmBoardingConfirmed");
  const clearEtmBtn = document.getElementById("clearEtmBtn");

  const lcdStatus = document.getElementById("etmLcdStatus");
  const lcdTrip = document.getElementById("etmLcdTrip");
  const lcdTotalFare = document.getElementById("lcdTotalFare");
  const lcdUnitFare = document.getElementById("lcdUnitFare");
  const lcdPaxCount = document.getElementById("lcdPaxCount");

  const printTicketBtn = document.getElementById("printTicketBtn");
  const ticketEmptyState = document.getElementById("ticketEmptyState");
  const printableTicket = document.getElementById("printableTicket");

  const fareTableFeedback = document.getElementById("fareTableFeedback");
  const boardingTableFeedback = document.getElementById("boardingTableFeedback");
  const boardingsTableBody = document.getElementById("boardingsTableBody");
  const filterByBusCheck = document.getElementById("filterBySelectedBus");
  const refreshBoardingsBtn = document.getElementById("refreshBoardingsBtn");

  let verifiedRef = null;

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
      lcdTotalFare.innerHTML = "&#8377;0.00";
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
        }),
      });
      lcdUnitFare.textContent = `₹${Number(calc.unit_fare).toFixed(2)}`;
      lcdTotalFare.textContent = `₹${Number(calc.total_fare).toFixed(2)}`;
      lcdStatus.textContent = verifiedRef ? "VERIFIED & READY" : "READY";
    } catch {
      lcdUnitFare.textContent = "₹0.00";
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
    document.getElementById("tktBoardingStatus").textContent = tkt.boarding_status;
    document.getElementById("tktTotalFare").textContent = `₹${Number(tkt.total_fare).toFixed(2)}`;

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
              <td>${escapeHtml(r.passenger_count)} / <strong>&#8377;${Number(r.total_fare).toFixed(2)}</strong></td>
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

    try {
      const result = await fetchJson("/api/conductor/issue-ticket", {
        method: "POST",
        body: JSON.stringify({
          reference_id: refId,
          bus_id: Number(busSelect.value),
          route_id: Number(routeSelect.value),
          boarding_point: boardingSelect.value,
          destination: destinationSelect.value,
          passenger_count: Number(paxInput.value),
          boarding_confirmed: boardingConfirmedCheck.checked,
        }),
      });
      renderPrintableTicket(result.ticket);
      showAlert(etmFeedback, `Ticket ${result.ticket.ticket_id} issued for ${result.ticket.reference_id}!`, "success");
      lcdStatus.textContent = "TICKET ISSUED";
      await loadBoardings();
    } catch (err) {
      showAlert(etmFeedback, err.message);
    }
  });

  clearEtmBtn.addEventListener("click", () => {
    etmRefId.value = "";
    verifiedRef = null;
    verifiedBox.classList.add("hidden");
    verifiedBox.innerHTML = "";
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
      showAlert(boardingTableFeedback, err.message);
    }
  });

  // Initial load
  populateStops();
  loadBoardings();
})();
