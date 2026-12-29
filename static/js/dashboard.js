/**
 * MathHub – Student Dashboard Client Logic
 *
 * Uses the Fetch API to communicate with the Flask backend for:
 *  - Performing subtractions (POST /subtract)
 *  - Loading & searching personal calculation history (GET /history)
 *  - Deleting individual calculation records (DELETE /history/<id>)
 *  - Reusing previous calculations inside the calculator form
 *  - Keeping the CSV export link synced with the active search filter
 */

(function () {
  "use strict";

  // CSRF token injected by Flask into templates/base.html
  const csrfMeta = document.querySelector('meta[name="csrf-token"]');
  const csrfToken = csrfMeta ? csrfMeta.getAttribute("content") : "";

  // DOM References
  const subtractForm = document.getElementById("subtractForm");
  const num1Input = document.getElementById("num1");
  const num2Input = document.getElementById("num2");
  const calcError = document.getElementById("calcError");
  const calculateBtn = document.getElementById("calculateBtn");
  const calculateBtnLabel = document.getElementById("calculateBtnLabel");
  const clearCalcBtn = document.getElementById("clearCalcBtn");

  const resultPanel = document.getElementById("resultPanel");
  const resultStatus = document.getElementById("resultStatus");
  const resultEquation = document.getElementById("resultEquation");
  const resultValue = document.getElementById("resultValue");

  const totalCountEl = document.getElementById("totalCalculationsCount");
  const latestResultStatEl = document.getElementById("latestResultStat");

  const searchInput = document.getElementById("searchInput");
  const clearSearchBtn = document.getElementById("clearSearchBtn");
  const exportCsvBtn = document.getElementById("exportCsvBtn");
  const historyTableBody = document.getElementById("historyTableBody");
  const historySummary = document.getElementById("historySummary");

  const deleteModal = document.getElementById("deleteModal");
  const deleteModalMessage = document.getElementById("deleteModalMessage");
  const cancelDeleteBtn = document.getElementById("cancelDeleteBtn");
  const confirmDeleteBtn = document.getElementById("confirmDeleteBtn");

  const toastContainer = document.getElementById("toastContainer");

  let pendingDeleteId = null;
  let searchDebounceTimer = null;
  let latestCreatedId = null;

  // -------------------------------------------------------------------------
  // Helpers
  // -------------------------------------------------------------------------

  function showToast(message, type = "info") {
    const toast = document.createElement("div");
    toast.className = `toast toast--${type}`;
    toast.textContent = message;
    toastContainer.appendChild(toast);

    window.setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transition = "opacity 0.2s ease";
      window.setTimeout(() => toast.remove(), 220);
    }, 3200);
  }

  function showCalcError(message) {
    calcError.textContent = message;
    calcError.hidden = false;
  }

  function clearCalcError() {
    calcError.textContent = "";
    calcError.hidden = true;
    num1Input.classList.remove("is-invalid");
    num2Input.classList.remove("is-invalid");
  }

  function setCalculateLoading(isLoading) {
    calculateBtn.disabled = isLoading;
    calculateBtnLabel.textContent = isLoading ? "Calculating..." : "Calculate";
  }

  function updateExportHref(query) {
    const trimmed = query.trim();
    if (trimmed) {
      exportCsvBtn.href = `/export?q=${encodeURIComponent(trimmed)}`;
    } else {
      exportCsvBtn.href = "/export";
    }
  }

  function formatEquationText(a, b, res) {
    const bFormatted = b.startsWith("-") ? `(${b})` : b;
    return `${a} − ${bFormatted} = ${res}`;
  }

  function handleUnauthorized() {
    showToast("Your session expired. Redirecting to login...", "error");
    window.setTimeout(() => {
      window.location.href = "/login";
    }, 900);
  }

  function createActionButton(label, className, onClick, ariaLabel) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `btn btn--sm ${className}`;
    btn.textContent = label;
    btn.setAttribute("aria-label", ariaLabel);
    btn.addEventListener("click", onClick);
    return btn;
  }

  // -------------------------------------------------------------------------
  // Rendering History Table
  // -------------------------------------------------------------------------

  function renderHistoryTable(calculations, totalCount, query) {
    historyTableBody.innerHTML = "";
    totalCountEl.textContent = String(totalCount);

    // Update latest result stat when viewing unfiltered results
    if (!query) {
      latestResultStatEl.textContent =
        calculations.length > 0 ? calculations[0].result_display : "—";
    }

    if (calculations.length === 0) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 6;
      td.className = "table-empty";
      td.textContent = query
        ? `No calculations match "${query}".`
        : "No calculations yet. Use the calculator to run your first subtraction!";
      tr.appendChild(td);
      historyTableBody.appendChild(tr);

      historySummary.textContent = query
        ? `Showing 0 of ${totalCount} calculations`
        : "Showing 0 calculations";
      return;
    }

    calculations.forEach((item) => {
      const tr = document.createElement("tr");
      if (latestCreatedId !== null && item.calculation_id === latestCreatedId) {
        tr.classList.add("row-highlight");
      }

      // ID cell
      const idTd = document.createElement("td");
      const idPill = document.createElement("span");
      idPill.className = "id-pill tabular";
      idPill.textContent = `#${item.calculation_id}`;
      idTd.appendChild(idPill);

      // First number cell
      const num1Td = document.createElement("td");
      num1Td.className = "tabular";
      num1Td.textContent = item.num1_display;

      // Second number cell
      const num2Td = document.createElement("td");
      num2Td.className = "tabular";
      num2Td.textContent = item.num2_display;

      // Result cell
      const resultTd = document.createElement("td");
      resultTd.className = "result-cell tabular";
      resultTd.textContent = item.result_display;

      // Date cell
      const dateTd = document.createElement("td");
      dateTd.className = "date-cell tabular";
      dateTd.textContent = item.created_at;

      // Actions cell
      const actionsTd = document.createElement("td");
      actionsTd.className = "actions-col";
      const actionsWrap = document.createElement("div");
      actionsWrap.className = "row-actions";

      const reuseBtn = createActionButton(
        "Reuse",
        "btn--reuse",
        () => reuseCalculation(item),
        `Reuse calculation ${item.calculation_id}`
      );
      const deleteBtn = createActionButton(
        "Delete",
        "btn--delete",
        () => openDeleteModal(item),
        `Delete calculation ${item.calculation_id}`
      );

      actionsWrap.appendChild(reuseBtn);
      actionsWrap.appendChild(deleteBtn);
      actionsTd.appendChild(actionsWrap);

      tr.append(idTd, num1Td, num2Td, resultTd, dateTd, actionsTd);
      historyTableBody.appendChild(tr);
    });

    if (query) {
      historySummary.textContent = `Showing ${calculations.length} of ${totalCount} calculations`;
    } else {
      historySummary.textContent =
        calculations.length === 1
          ? "Showing 1 calculation"
          : `Showing ${calculations.length} calculations`;
    }

    // Clear highlight marker after rendering once
    latestCreatedId = null;
  }

  // -------------------------------------------------------------------------
  // API Calls
  // -------------------------------------------------------------------------

  async function loadHistory(query = "") {
    const trimmed = query.trim();
    updateExportHref(trimmed);

    const url = trimmed
      ? `/history?q=${encodeURIComponent(trimmed)}`
      : "/history";

    try {
      const response = await fetch(url, {
        method: "GET",
        headers: {
          Accept: "application/json",
        },
      });

      if (response.status === 401) {
        handleUnauthorized();
        return;
      }

      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || "Unable to load calculation history.");
      }

      renderHistoryTable(
        data.calculations || [],
        data.total_calculations ?? 0,
        trimmed
      );
    } catch (error) {
      historyTableBody.innerHTML = "";
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 6;
      td.className = "table-empty";
      td.textContent = error.message || "Failed to fetch calculation history.";
      tr.appendChild(td);
      historyTableBody.appendChild(tr);
      showToast(error.message || "Failed to load history.", "error");
    }
  }

  async function handleSubtractSubmit(event) {
    event.preventDefault();
    clearCalcError();

    const rawNum1 = num1Input.value.trim();
    const rawNum2 = num2Input.value.trim();

    setCalculateLoading(true);
    try {
      const response = await fetch("/subtract", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: JSON.stringify({
          num1: rawNum1,
          num2: rawNum2,
        }),
      });

      if (response.status === 401) {
        handleUnauthorized();
        return;
      }

      const data = await response.json();
      if (!response.ok) {
        const message = data.error || "Could not complete calculation.";
        showCalcError(message);
        if (message.includes("First Number")) {
          num1Input.classList.add("is-invalid");
          num1Input.focus();
        } else if (message.includes("Second Number")) {
          num2Input.classList.add("is-invalid");
          num2Input.focus();
        }
        return;
      }

      const calc = data.calculation;
      latestCreatedId = calc.calculation_id;

      resultPanel.classList.remove("is-reused");
      resultPanel.classList.add("is-updated");
      resultStatus.textContent = `Saved as #${calc.calculation_id}`;
      resultEquation.textContent = formatEquationText(
        calc.num1_display,
        calc.num2_display,
        calc.result_display
      );
      resultValue.textContent = calc.result_display;
      latestResultStatEl.textContent = calc.result_display;
      totalCountEl.textContent = String(data.total_calculations);

      // Clear active search so the newly added record is immediately visible
      if (searchInput.value.trim() !== "") {
        searchInput.value = "";
        clearSearchBtn.hidden = true;
      }

      showToast("Calculation saved to your history.", "success");
      await loadHistory("");
    } catch (error) {
      showCalcError("Network error while contacting the MathHub server.");
      showToast("Network error. Please try again.", "error");
    } finally {
      setCalculateLoading(false);
    }
  }

  function reuseCalculation(item) {
    clearCalcError();
    num1Input.value = item.num1_display;
    num2Input.value = item.num2_display;

    resultPanel.classList.remove("is-updated");
    resultPanel.classList.add("is-reused");
    resultStatus.textContent = `Reused from #${item.calculation_id}`;
    resultEquation.textContent = formatEquationText(
      item.num1_display,
      item.num2_display,
      item.result_display
    );
    resultValue.textContent = item.result_display;

    num1Input.focus();
    window.scrollTo({ top: 0, behavior: "smooth" });
    showToast(`Loaded calculation #${item.calculation_id} into calculator.`, "info");
  }

  function openDeleteModal(item) {
    pendingDeleteId = item.calculation_id;
    deleteModalMessage.textContent = `Remove #${item.calculation_id} (${formatEquationText(
      item.num1_display,
      item.num2_display,
      item.result_display
    )}) from your personal history?`;
    deleteModal.hidden = false;
    confirmDeleteBtn.focus();
  }

  function closeDeleteModal() {
    pendingDeleteId = null;
    deleteModal.hidden = true;
  }

  async function confirmDelete() {
    if (pendingDeleteId === null) return;
    const idToDelete = pendingDeleteId;

    confirmDeleteBtn.disabled = true;
    confirmDeleteBtn.textContent = "Deleting...";

    try {
      const response = await fetch(`/history/${encodeURIComponent(idToDelete)}`, {
        method: "DELETE",
        headers: {
          Accept: "application/json",
          "X-CSRFToken": csrfToken,
        },
      });

      if (response.status === 401) {
        handleUnauthorized();
        return;
      }

      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || "Could not delete calculation.");
      }

      closeDeleteModal();
      showToast(`Deleted calculation #${idToDelete}.`, "success");
      await loadHistory(searchInput.value);
    } catch (error) {
      showToast(error.message || "Delete failed.", "error");
    } finally {
      confirmDeleteBtn.disabled = false;
      confirmDeleteBtn.textContent = "Delete";
    }
  }

  // -------------------------------------------------------------------------
  // Event Listeners
  // -------------------------------------------------------------------------

  subtractForm.addEventListener("submit", handleSubtractSubmit);

  [num1Input, num2Input].forEach((input) => {
    input.addEventListener("input", () => {
      if (!calcError.hidden) {
        clearCalcError();
      }
    });
  });

  clearCalcBtn.addEventListener("click", () => {
    num1Input.value = "";
    num2Input.value = "";
    clearCalcError();
    resultPanel.classList.remove("is-updated", "is-reused");
    resultStatus.textContent = "Waiting for input";
    resultEquation.textContent = "A − B = ?";
    resultValue.textContent = "—";
    num1Input.focus();
  });

  searchInput.addEventListener("input", () => {
    const query = searchInput.value;
    clearSearchBtn.hidden = query.length === 0;
    window.clearTimeout(searchDebounceTimer);
    searchDebounceTimer = window.setTimeout(() => {
      loadHistory(query);
    }, 220);
  });

  clearSearchBtn.addEventListener("click", () => {
    searchInput.value = "";
    clearSearchBtn.hidden = true;
    loadHistory("");
    searchInput.focus();
  });

  cancelDeleteBtn.addEventListener("click", closeDeleteModal);
  confirmDeleteBtn.addEventListener("click", confirmDelete);

  deleteModal.addEventListener("click", (event) => {
    if (event.target === deleteModal) {
      closeDeleteModal();
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !deleteModal.hidden) {
      closeDeleteModal();
    }
  });

  // Initial load of personal calculation history
  loadHistory("");
})();
