/**
 * Section 1: Public Passenger Registration
 * Displays ONLY the generated Reference ID and a success message after registration.
 */
(function () {
  const { showAlert, hideAlert, fetchJson } = window.SmartTransit;

  const regForm = document.getElementById("registrationForm");
  const regFeedback = document.getElementById("regFeedback");
  const regSuccessCard = document.getElementById("regSuccessCard");
  const generatedRefId = document.getElementById("generatedRefId");
  const generatedRefSummary = document.getElementById("generatedRefSummary");
  const copyRefBtn = document.getElementById("copyRefBtn");
  const clearRegBtn = document.getElementById("clearRegBtn");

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
        generatedRefSummary.textContent = `Registration successful! Your permanent Reference ID is ${result.reference_id}. Present this ID at bus boarding.`;
        regSuccessCard.classList.remove("hidden");
        showAlert(regFeedback, `Registration successful! Reference ID: ${result.reference_id}`, "success");
        regForm.reset();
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
})();
