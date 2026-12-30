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
    var target = targetId ? document.getElementById(targetId) : null;
    var status = statusId ? document.getElementById(statusId) : null;
    if (!target) {
      setStatus(status, "Prompt text is not available.");
      return;
    }
    var text = typeof target.value === "string" ? target.value : target.textContent || "";
    if (!text.trim()) {
      setStatus(status, "No prompt text to copy.");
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
        setStatus(status, copied ? "Prompt copied to clipboard." : "Selected prompt text. Press Ctrl/Cmd+C to copy.");
      } catch (error) {
        setStatus(status, "Selected prompt text. Press Ctrl/Cmd+C to copy.");
      }
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () {
        setStatus(status, "Prompt copied to clipboard.");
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

  document.querySelectorAll("form").forEach(function (form) {
    if (form.querySelector("[data-confirm-checkbox]")) {
      updateConfirmState(form);
      var checkbox = form.querySelector("[data-confirm-checkbox]");
      checkbox.addEventListener("change", function () {
        updateConfirmState(form);
      });
    }
    if (form.hasAttribute("data-loading-form")) {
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
})();
