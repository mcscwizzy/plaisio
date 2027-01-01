/* Lightweight progressive enhancements for the private local Research Console. */
(function () {
  "use strict";

  function setStatus(element, message) {
    if (!element) {
      return;
    }
    element.textContent = message;
  }

  function copyPrompt(button) {
    var targetId = button.getAttribute("data-copy-target");
    var statusId = button.getAttribute("data-copy-status");
    var successMessage = button.getAttribute("data-copy-label") || "Prompt copied to clipboard.";
    var target = targetId ? document.getElementById(targetId) : null;
    var status = statusId ? document.getElementById(statusId) : null;
    if (!target) {
      setStatus(status, "Text is not available.");
      return;
    }
    var text = typeof target.value === "string" ? target.value : target.textContent || "";
    if (!text.trim()) {
      setStatus(status, "No text to copy.");
      return;
    }
    function fallbackCopy() {
      try {
        target.focus();
        if (typeof target.select === "function") {
          target.select();
        } else if (window.getSelection && document.createRange) {
          var range = document.createRange();
          range.selectNodeContents(target);
          var selection = window.getSelection();
          selection.removeAllRanges();
          selection.addRange(range);
        }
        var copied = document.execCommand && document.execCommand("copy");
        setStatus(status, copied ? successMessage : "Selected text. Press Ctrl/Cmd+C to copy.");
      } catch (error) {
        setStatus(status, "Selected text. Press Ctrl/Cmd+C to copy.");
      }
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () {
        setStatus(status, successMessage);
      }).catch(fallbackCopy);
    } else {
      fallbackCopy();
    }
  }

  document.addEventListener("click", function (event) {
    var button = event.target.closest ? event.target.closest("[data-copy-target]") : null;
    if (!button) {
      return;
    }
    event.preventDefault();
    copyPrompt(button);
  });

  function updateConfirmState(form) {
    var checkbox = form.querySelector("[data-confirm-checkbox]");
    var submit = form.querySelector("[data-confirm-submit]");
    if (!checkbox || !submit) {
      return;
    }
    submit.disabled = !checkbox.checked;
  }

  function bindLoadingForm(form) {
    if (!form || !form.hasAttribute("data-loading-form")) {
      return;
    }
    form.addEventListener("submit", function (event) {
      if (event.defaultPrevented) {
        return;
      }
      var submit = form.querySelector("button[type='submit']");
      if (submit) {
        submit.disabled = true;
        submit.setAttribute("data-loading", "true");
        var original = submit.getAttribute("data-original-label") || submit.textContent;
        submit.setAttribute("data-original-label", original);
        submit.textContent = "Working…";
      }
      form.setAttribute("aria-busy", "true");
    });
  }

  document.querySelectorAll("form").forEach(function (form) {
    if (form.querySelector("[data-confirm-checkbox]")) {
      updateConfirmState(form);
      var checkbox = form.querySelector("[data-confirm-checkbox]");
      checkbox.addEventListener("change", function () {
        updateConfirmState(form);
      });
    }
    bindLoadingForm(form);
  });

  var detailsToggles = document.querySelectorAll("[data-copy-details]");
  detailsToggles.forEach(function (node) {
    node.addEventListener("click", function () {
      var targetId = node.getAttribute("data-copy-details");
      var target = document.getElementById(targetId);
      if (!target) {
        return;
      }
      if (target.tagName === "DETAILS") {
        target.open = !target.open;
      }
    });
  });

  // Bounded read-only polling for completed proposal files. It never writes and
  // never imports automatically; ingestion remains an explicit operator action.
  function renderPollFiles(tbody, files) {
    if (!tbody) {
      return;
    }
    tbody.textContent = "";
    if (!files || !files.length) {
      var emptyRow = document.createElement("tr");
      var emptyCell = document.createElement("td");
      emptyCell.setAttribute("colspan", "4");
      emptyCell.className = "muted";
      emptyCell.textContent = "No proposal files are waiting in the inbox.";
      emptyRow.appendChild(emptyCell);
      tbody.appendChild(emptyRow);
      return;
    }
    files.forEach(function (file) {
      var row = document.createElement("tr");
      var nameCell = document.createElement("td");
      var code = document.createElement("code");
      code.textContent = file.name || "";
      nameCell.appendChild(code);
      var bytesCell = document.createElement("td");
      bytesCell.textContent = String(file.bytes === undefined ? "" : file.bytes);
      var modifiedCell = document.createElement("td");
      modifiedCell.textContent = file.modified_at || "";
      var kindCell = document.createElement("td");
      var badge = document.createElement("span");
      if (file.is_partial) {
        badge.className = "badge warn";
        badge.textContent = "partial temp";
      } else if (file.is_json) {
        badge.className = "badge info";
        badge.textContent = "proposal JSON";
      } else {
        badge.className = "badge neutral";
        badge.textContent = "other";
      }
      kindCell.appendChild(badge);
      row.appendChild(nameCell);
      row.appendChild(bytesCell);
      row.appendChild(modifiedCell);
      row.appendChild(kindCell);
      tbody.appendChild(row);
    });
  }

  function selectElement(selector, root) {
    return (root || document).querySelector(selector);
  }

  function setStepState(stepsRoot, key, status) {
    if (!stepsRoot) {
      return null;
    }
    var item = stepsRoot.querySelector('[data-step="' + key + '"]');
    if (!item) {
      return null;
    }
    item.classList.remove("current", "pending", "done");
    item.classList.add(status);
    if (status === "current") {
      item.setAttribute("aria-current", "step");
    } else {
      item.removeAttribute("aria-current");
    }
    var stateNode = item.querySelector(".step-state");
    if (stateNode) {
      stateNode.textContent = status;
    }
    return item;
  }

  // Live transition from Run Freebuff to Import Results. This only reveals the
  // existing explicit import form (with its CSRF token). It never submits.
  function applyResearchImportTransition(container) {
    var stateBox = selectElement('[data-testid="workflow-state"]');
    if (!stateBox) {
      return;
    }
    var waiting = selectElement('[data-testid="waiting-for-proposals"]');
    if (waiting) {
      waiting.hidden = true;
    }
    if (stateBox.getAttribute("data-state") === "import_results") {
      return;
    }
    var stepsRoot = selectElement('[data-testid="workflow-steps"]');
    setStepState(stepsRoot, "run_freebuff", "done");
    var importStep = setStepState(stepsRoot, "import_results", "current");
    var stateLabel = container.getAttribute("data-detected-label") || "Import results";
    var stateDescription = container.getAttribute("data-detected-description") || "";
    var heading = selectElement("#workflow-state-heading", stateBox);
    if (heading) {
      heading.textContent = stateLabel;
    }
    var description = selectElement("[data-state-description]", stateBox);
    if (description && stateDescription) {
      description.textContent = stateDescription;
    }
    var stepNumber = selectElement("[data-step-number]", stateBox);
    var stepLabel = selectElement("[data-step-label]", stateBox);
    if (importStep) {
      var numberNode = importStep.querySelector(".step-number");
      var labelNode = importStep.querySelector(".step-label");
      if (stepNumber && numberNode) {
        stepNumber.textContent = numberNode.textContent;
      }
      if (stepLabel && labelNode) {
        stepLabel.textContent = labelNode.textContent;
      }
    }
    stateBox.setAttribute("data-state", "import_results");
    var stepsSummary = selectElement("[data-workflow-summary]");
    if (stepsSummary && stepNumber && stepsSummary.textContent) {
      stepsSummary.textContent = "All workflow steps (step " + stepNumber.textContent + " of " + (selectElement("[data-step-total]", stateBox) || {}).textContent + " is current)";
    }
    var nextPanel = selectElement('[data-testid="next-action"]', stateBox);
    var template = container.querySelector("template[data-import-template]");
    if (nextPanel && template && template.content) {
      nextPanel.setAttribute("data-action-kind", "ingest");
      nextPanel.textContent = "";
      var title = document.createElement("h3");
      title.textContent = "Next action";
      nextPanel.appendChild(title);
      nextPanel.appendChild(template.content.cloneNode(true));
      bindLoadingForm(nextPanel.querySelector("form"));
    }
  }

  // Live transition for the synthetic smoke screen: reveal the explicit import
  // button and mark the Ingest proposal step as current. It never submits.
  function applySmokeImportTransition() {
    var step = selectElement('[data-testid="smoke-step-ingest"]');
    if (!step) {
      return;
    }
    step.classList.add("smoke-step-current");
    var button = step.querySelector("[data-smoke-import-button]");
    if (button) {
      button.hidden = false;
      button.disabled = false;
    }
    var waiting = selectElement('[data-testid="smoke-waiting"]');
    if (waiting) {
      waiting.hidden = true;
    }
  }

  document.querySelectorAll("[data-poll-url]").forEach(function (container) {
    var startButton = container.querySelector("[data-poll-start]");
    var stopButton = container.querySelector("[data-poll-stop]");
    var statusNode = container.querySelector("[data-poll-status]");
    var filesBody = container.querySelector("[data-poll-files]");
    var countBadge = container.querySelector("[data-testid='proposal-file-count']");
    var transition = container.getAttribute("data-poll-transition") || "";
    var url = container.getAttribute("data-poll-url");
    if (!startButton || !url) {
      return;
    }
    var limit = 10;
    var interval = 3000;
    var attempts = 0;
    var timer = null;
    var active = false;

    function stopPolling(message) {
      active = false;
      if (timer) {
        clearTimeout(timer);
        timer = null;
      }
      if (stopButton) {
        stopButton.hidden = true;
      }
      if (message) {
        setStatus(statusNode, message);
      }
    }

    function scheduleNext() {
      if (!active) {
        return;
      }
      if (attempts >= limit) {
        stopPolling("Bounded read-only polling stopped after " + limit + " checks. Refresh or check again.");
        return;
      }
      timer = setTimeout(runPoll, interval);
    }

    function runPoll() {
      if (!active) {
        return;
      }
      attempts += 1;
      fetch(url, {
        credentials: "same-origin",
        headers: { Accept: "application/json" },
        cache: "no-store"
      }).then(function (response) {
        if (!response.ok) {
          throw new Error("poll_failed");
        }
        return response.json();
      }).then(function (data) {
        if (!data || data.read_only !== true) {
          throw new Error("poll_not_read_only");
        }
        renderPollFiles(filesBody, data.files || []);
        if (countBadge) {
          countBadge.textContent = String(data.json_file_count || 0) + " JSON file(s)";
        }
        if (data.has_unimported_proposals) {
          if (transition === "research-import") {
            applyResearchImportTransition(container);
          } else if (transition === "smoke-import") {
            applySmokeImportTransition(container);
          }
          stopPolling(
            "Check " + attempts + "/" + limit + ": " + String(data.json_file_count || 0) +
            " proposal JSON file(s) waiting. Import completed proposals explicitly when ready."
          );
          return;
        }
        if (attempts >= limit) {
          stopPolling("Bounded read-only polling stopped after " + limit + " checks. Waiting for completed proposal files.");
          return;
        }
        setStatus(
          statusNode,
          "Read-only check " + attempts + "/" + limit + ": waiting for completed proposal files."
        );
        scheduleNext();
      }).catch(function () {
        stopPolling("Polling stopped: the read-only file check failed. Nothing was imported.");
      });
    }

    startButton.addEventListener("click", function () {
      stopPolling("");
      limit = parseInt(container.getAttribute("data-poll-limit") || "10", 10);
      interval = parseInt(container.getAttribute("data-poll-interval") || "3000", 10);
      if (!(limit > 0)) {
        limit = 10;
      }
      if (!(interval > 0)) {
        interval = 3000;
      }
      active = true;
      attempts = 0;
      if (stopButton) {
        stopButton.hidden = false;
      }
      setStatus(statusNode, "Checking proposal files (read-only, at most " + limit + " checks)…");
      runPoll();
    });

    if (stopButton) {
      stopButton.addEventListener("click", function () {
        stopPolling("Polling stopped by operator. No files were imported.");
      });
    }
  });
})();
