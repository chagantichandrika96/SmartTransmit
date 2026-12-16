/**
 * Section 1: Passenger Registration & Reference ID Search
 */
(function () {
  const { escapeHtml, showAlert, hideAlert, fetchJson } = window.SmartTransit;

  const regForm = document.getElementById("registrationForm");
  const regFeedback = document.getElementById("regFeedback");
  const regSuccessCard = document.getElementById("regSuccessCard");
  const generatedRefId = document.getElementById("generatedRefId");
  const generatedRefSummary = document.getElementById("generatedRefSummary");
  const copyRefBtn = document.getElementById("copyRefBtn");
  const clearRegBtn = document.getElementById("clearRegBtn");

  const searchForm = document.getElementById("passengerSearchForm");
  const searchRefInput = document.getElementById("searchRefId");
  const searchFeedback = document.getElementById("searchFeedback");
  const searchResultBox = document.getElementById("searchResultBox");
  const clearSearchBtn = document.getElementById("clearSearchBtn");

  function validateMobile(val) {
    const cleaned = (val || "").replace(/[\s\-()]+/g, "").replace(/^(\+91|91)/, "");
    return /^[6-9]\d{9}$/.test(cleaned);
  }

  if (regForm) {
    regForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      hideAlert(regFeedback);
      regSuccessCard.classList.add("hidden");

      const payload = {
        full_name: document.getElementById("fullName").value.trim(),
        age: document.getElementById("age").value.trim(),
        mobile_number: document.getElementById("mobileNumber").value.trim(),
        ec1_name: document.getElementById("ec1Name").value.trim(),
        ec1_mobile: document.getElementById("ec1Mobile").value.trim(),
        ec1_relationship: document.getElementById("ec1Relationship").value.trim() || "Family",
        ec2_name: document.getElementById("ec2Name").value.trim(),
        ec2_mobile: document.getElementById("ec2Mobile").value.trim(),
        ec2_relationship: document.getElementById("ec2Relationship").value.trim() || "Guardian",
        consent_accepted: document.getElementById("consentAccepted").checked,
      };

      if (!payload.full_name || payload.full_name.length < 2) {
        return showAlert(regFeedback, "Please enter a valid passenger full name.");
      }
      const ageNum = Number(payload.age);
      if (!Number.isInteger(ageNum) || ageNum < 1 || ageNum > 120) {
        return showAlert(regFeedback, "Age must be a whole number between 1 and 120.");
      }
      if (!validateMobile(payload.mobile_number)) {
        return showAlert(regFeedback, "Passenger mobile must be a valid 10-digit number starting with 6-9.");
      }
      if (!payload.ec1_name || !validateMobile(payload.ec1_mobile)) {
        return showAlert(regFeedback, "Emergency Contact 1 requires a valid name and 10-digit mobile number.");
      }
      if (!payload.ec2_name || !validateMobile(payload.ec2_mobile)) {
        return showAlert(regFeedback, "Emergency Contact 2 requires a valid name and 10-digit mobile number.");
      }
      if (!payload.consent_accepted) {
        return showAlert(regFeedback, "You must accept the safety & privacy consent checkbox to register.");
      }

      try {
        const result = await fetchJson("/api/passengers/register", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        generatedRefId.textContent = result.reference_id;
        generatedRefSummary.textContent = `Registered ${result.full_name} on ${result.registered_at}. Use ${result.reference_id} at the Conductor ETM to issue tickets.`;
        regSuccessCard.classList.remove("hidden");
        showAlert(regFeedback, `Success! Generated permanent Reference ID ${result.reference_id}.`, "success");
        regForm.reset();
        searchRefInput.value = result.reference_id;
      } catch (err) {
        showAlert(regFeedback, err.message);
      }
    });
  }

  if (copyRefBtn) {
    copyRefBtn.addEventListener("click", async () => {
      const code = generatedRefId.textContent.trim();
      try {
        await navigator.clipboard.writeText(code);
        copyRefBtn.textContent = "Copied!";
        setTimeout(() => (copyRefBtn.textContent = "Copy ID"), 1500);
      } catch {
        copyRefBtn.textContent = code;
      }
    });
  }

  if (clearRegBtn) {
    clearRegBtn.addEventListener("click", () => {
      regForm.reset();
      hideAlert(regFeedback);
      regSuccessCard.classList.add("hidden");
    });
  }

  async function runPassengerSearch(refId) {
    hideAlert(searchFeedback);
    searchResultBox.classList.add("hidden");
    searchResultBox.innerHTML = "";

    const cleaned = (refId || "").trim().toUpperCase();
    if (!/^ST\d{4,}$/.test(cleaned)) {
      return showAlert(searchFeedback, "Enter a valid Reference ID format (e.g., ST1001).");
    }

    try {
      const data = await fetchJson(`/api/passengers/search?ref_id=${encodeURIComponent(cleaned)}`);
      if (data.authorized) {
        const contactsHtml = (data.emergency_contacts || [])
          .map(
            (c) => `
              <div class="ec-item">
                <strong>Contact ${escapeHtml(c.priority)} (${escapeHtml(c.relationship)}):</strong>
                ${escapeHtml(c.contact_name)} &mdash; ${escapeHtml(c.contact_mobile)}
              </div>
            `
          )
          .join("");
        searchResultBox.innerHTML = `
          <div class="kv-list">
            <div class="kv-row"><span>Reference ID</span><strong>${escapeHtml(data.reference_id)}</strong></div>
            <div class="kv-row"><span>Status</span><span class="status-pill pill-green">${escapeHtml(data.status)}</span></div>
            <div class="kv-row"><span>Full Name</span><strong>${escapeHtml(data.full_name)}</strong></div>
            <div class="kv-row"><span>Age</span><span>${escapeHtml(data.age)}</span></div>
            <div class="kv-row"><span>Mobile</span><span>${escapeHtml(data.mobile_number)}</span></div>
            <div class="kv-row"><span>Registered On</span><span>${escapeHtml(data.registered_at)}</span></div>
          </div>
          <div class="ec-list" style="margin-top:10px;">${contactsHtml}</div>
        `;
      } else {
        searchResultBox.innerHTML = `
          <div class="kv-list">
            <div class="kv-row"><span>Reference ID</span><strong>${escapeHtml(data.reference_id)}</strong></div>
            <div class="kv-row"><span>Verification Status</span><span class="status-pill pill-green">${escapeHtml(data.status)}</span></div>
            <div class="kv-row"><span>Passenger Name (Masked)</span><span>${escapeHtml(data.masked_name)}</span></div>
            <div class="kv-row"><span>Mobile (Masked)</span><span>${escapeHtml(data.masked_mobile)}</span></div>
            <div class="kv-row"><span>Registered On</span><span>${escapeHtml(data.registered_at)}</span></div>
          </div>
          <p class="privacy-subnote">${escapeHtml(data.privacy_notice)}</p>
        `;
      }
      searchResultBox.classList.remove("hidden");
    } catch (err) {
      showAlert(searchFeedback, err.message);
    }
  }

  if (searchForm) {
    searchForm.addEventListener("submit", (e) => {
      e.preventDefault();
      runPassengerSearch(searchRefInput.value);
    });
  }

  if (clearSearchBtn) {
    clearSearchBtn.addEventListener("click", () => {
      searchRefInput.value = "";
      hideAlert(searchFeedback);
      searchResultBox.classList.add("hidden");
      searchResultBox.innerHTML = "";
    });
  }

  document.querySelectorAll("[data-ref]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const ref = btn.getAttribute("data-ref");
      searchRefInput.value = ref;
      runPassengerSearch(ref);
    });
  });
})();
