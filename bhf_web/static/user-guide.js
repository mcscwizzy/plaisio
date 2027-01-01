/* Built-in PLAISIO guide, Study Companion preferences, and My Study navigation. */
(function () {
  "use strict";

  const AUTO_OPEN_KEY = "bhf-companion-auto-open";
  const TEXT_SIZE_KEY = "bhf-companion-text-size";
  let guideOrigin = null;

  function storageGet(key) {
    try {
      return window.localStorage?.getItem(key);
    } catch (_error) {
      return null;
    }
  }

  function storageSet(key, value) {
    try {
      window.localStorage?.setItem(key, value);
    } catch (_error) {
      // Preferences remain in memory for this session when storage is blocked.
    }
  }

  function guideDialog() {
    return document.querySelector("[data-plaisio-guide]");
  }

  function jumpToGuideSection(dialog, sectionKey, focus = false) {
    if (!dialog || !sectionKey) return;
    const section = dialog.querySelector(`[data-guide-section="${sectionKey}"]`);
    if (!section) return;
    dialog.querySelectorAll("[data-guide-section]").forEach((item) => {
      if (item === section) {
        item.open = true;
      }
    });
    const body = dialog.querySelector("[data-guide-body]");
    if (body && section.scrollIntoView) {
      const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
      section.scrollIntoView({block: "start", behavior: reduced ? "auto" : "smooth"});
    } else if (section.scrollIntoView) {
      section.scrollIntoView({block: "start"});
    }
    if (focus) {
      const summary = section.querySelector("summary");
      summary?.focus?.({preventScroll: true});
    }
  }

  function openGuide(options = {}) {
    const dialog = guideDialog();
    if (!dialog) return false;
    if (!dialog.open) {
      guideOrigin = options.trigger || document.activeElement;
      if (typeof dialog.showModal === "function") {
        dialog.showModal();
      } else {
        dialog.setAttribute("open", "");
      }
      const body = dialog.querySelector("[data-guide-body]");
      if (body) body.scrollTop = 0;
      document.body.classList.add("guide-open");
    }
    const sectionKey = typeof options.section === "string" ? options.section : "";
    if (sectionKey) {
      window.requestAnimationFrame(() => jumpToGuideSection(dialog, sectionKey, false));
    }
    window.requestAnimationFrame(() => {
      const close = dialog.querySelector("[data-guide-close]");
      close?.focus?.({preventScroll: true});
    });
    return true;
  }

  function closeGuide() {
    const dialog = guideDialog();
    if (!dialog || !dialog.open) return;
    if (typeof dialog.close === "function") {
      dialog.close();
    } else {
      dialog.removeAttribute("open");
    }
    document.body.classList.remove("guide-open");
    const origin = guideOrigin;
    guideOrigin = null;
    if (origin && origin.isConnected && typeof origin.focus === "function") {
      window.requestAnimationFrame(() => origin.focus({preventScroll: true}));
    }
  }

  function wireGuide() {
    const dialog = guideDialog();
    if (!dialog || dialog.dataset.guideBound === "true") return;
    dialog.dataset.guideBound = "true";
    dialog.querySelectorAll("[data-guide-close]").forEach((button) => {
      button.addEventListener("click", () => closeGuide());
    });
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) closeGuide();
    });
    dialog.addEventListener("cancel", () => {
      document.body.classList.remove("guide-open");
      const origin = guideOrigin;
      guideOrigin = null;
      if (origin && origin.isConnected && typeof origin.focus === "function") {
        window.setTimeout(() => origin.focus({preventScroll: true}), 0);
      }
    });
    dialog.querySelectorAll("[data-guide-jump]").forEach((link) => {
      link.addEventListener("click", (event) => {
        event.preventDefault();
        jumpToGuideSection(dialog, link.dataset.guideJump, true);
      });
    });
    dialog.querySelectorAll("[data-guide-section] summary").forEach((summary) => {
      summary.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          // Native details toggle handles keyboard activation.
          return;
        }
      });
    });
  }

  function wireGuideTriggers() {
    document.addEventListener("click", (event) => {
      const trigger = event.target?.closest?.("[data-open-user-guide]");
      if (!trigger) return;
      event.preventDefault();
      openGuide({trigger, section: trigger.dataset.openUserGuide || ""});
    });
  }

  function syncAutoOpenPreference() {
    const enabled = storageGet(AUTO_OPEN_KEY) !== "false";
    document.querySelectorAll("[data-companion-auto-open-toggle]").forEach((button) => {
      button.setAttribute("aria-pressed", String(enabled));
      const label = button.querySelector("[data-companion-auto-open-label]");
      if (label) label.textContent = enabled ? "On" : "Off";
      const status = button.querySelector("[data-companion-auto-open-status]");
      if (status) {
        status.textContent = enabled
          ? "Show a quick preview when you select a verse on a small screen"
          : "Study Companion stays closed until you open it";
      }
    });
  }

  function syncTextSizePreference() {
    const large = storageGet(TEXT_SIZE_KEY) === "large";
    document.documentElement.dataset.companionTextSize = large ? "large" : "default";
    document.querySelectorAll("[data-companion-text-size-toggle]").forEach((button) => {
      button.setAttribute("aria-pressed", String(large));
      const label = button.querySelector("[data-companion-text-size-label]");
      if (label) label.textContent = large ? "On" : "Off";
      const status = button.querySelector("[data-companion-text-size-status]");
      if (status) {
        status.textContent = large
          ? "Study Companion text is larger"
          : "Use larger text in the Study Companion";
      }
    });
  }

  function wireCompanionPreferences() {
    document.querySelectorAll("[data-companion-auto-open-toggle]").forEach((button) => {
      if (button.dataset.preferenceBound === "true") return;
      button.dataset.preferenceBound = "true";
      button.addEventListener("click", () => {
        const currentlyEnabled = storageGet(AUTO_OPEN_KEY) !== "false";
        storageSet(AUTO_OPEN_KEY, currentlyEnabled ? "false" : "true");
        syncAutoOpenPreference();
        document.dispatchEvent(new CustomEvent("bhf:companion-preference-changed", {
          detail: {preference: "auto-open", enabled: !currentlyEnabled},
        }));
      });
    });
    document.querySelectorAll("[data-companion-text-size-toggle]").forEach((button) => {
      if (button.dataset.preferenceBound === "true") return;
      button.dataset.preferenceBound = "true";
      button.addEventListener("click", () => {
        const currentlyLarge = storageGet(TEXT_SIZE_KEY) === "large";
        storageSet(TEXT_SIZE_KEY, currentlyLarge ? "default" : "large");
        syncTextSizePreference();
        document.dispatchEvent(new CustomEvent("bhf:companion-preference-changed", {
          detail: {preference: "text-size", large: !currentlyLarge},
        }));
      });
    });
    syncAutoOpenPreference();
    syncTextSizePreference();
  }

  function activeNotesView() {
    const pressed = document.querySelector("[data-notes-view][aria-pressed='true']");
    if (pressed?.dataset?.notesView) return pressed.dataset.notesView;
    const active = document.querySelector("#workspace-tab-notes");
    if (active?.getAttribute("aria-selected") === "true") {
      if (document.querySelector("#workspace-pane-notes [data-notes-view='hear'].is-active")) return "hear";
      return "notes";
    }
    return "notes";
  }

  function syncMyStudyNav() {
    const activeTab = document.querySelector(".workspace-tab[aria-selected='true']")?.dataset?.workspaceTab
      || document.querySelector("[data-workspace-tab][aria-selected='true']")?.dataset?.workspaceTab
      || "";
    let current = "";
    if (activeTab === "highlights") current = "highlights";
    else if (activeTab === "saved") current = "saved";
    else if (activeTab === "notes") current = activeNotesView() === "hear" ? "hear" : "notes";
    document.querySelectorAll("[data-my-study-nav]").forEach((button) => {
      const active = button.dataset.myStudyNav === current;
      button.classList.toggle("is-active", active);
      if (active) {
        button.setAttribute("aria-current", "page");
      } else {
        button.removeAttribute("aria-current");
      }
    });
  }

  function openMyStudySection(section) {
    if (!section) return;
    if (section === "notes") {
      if (typeof window.showNotesView === "function") {
        window.showNotesView("all");
      } else {
        window.BHFStudyActions?.openWorkspaceTab?.("notes");
      }
    } else if (section === "hear") {
      if (typeof window.showNotesView === "function") {
        window.showNotesView("hear");
      } else {
        window.BHFStudyActions?.openWorkspaceTab?.("notes");
      }
    } else if (section === "highlights") {
      window.BHFStudyActions?.openWorkspaceTab?.("highlights")
        || window.activateWorkspaceTab?.("highlights");
    } else if (section === "saved") {
      window.BHFStudyActions?.openWorkspaceTab?.("saved")
        || window.activateWorkspaceTab?.("saved");
    }
    window.requestAnimationFrame(syncMyStudyNav);
  }

  function wireMyStudyNav() {
    document.querySelectorAll("[data-my-study-nav]").forEach((button) => {
      if (button.dataset.myStudyBound === "true") return;
      button.dataset.myStudyBound = "true";
      button.addEventListener("click", () => openMyStudySection(button.dataset.myStudyNav));
    });
    document.addEventListener("bhf:workspace-tab-changed", syncMyStudyNav);
    document.addEventListener("bhf:notes-view-changed", syncMyStudyNav);
    const observer = new MutationObserver(() => syncMyStudyNav());
    const body = document.body;
    if (body) {
      observer.observe(body, {attributes: true, attributeFilter: ["data-app-section", "data-active-workspace-tab"]});
    }
    document.querySelectorAll(".workspace-tab, [data-notes-view]").forEach((element) => {
      observer.observe(element, {attributes: true, attributeFilter: ["aria-selected", "aria-pressed", "class"]});
    });
    syncMyStudyNav();
  }

  function wireSettingsLifecycle() {
    const sheet = document.querySelector("#reader-controls-sheet");
    if (!sheet) return;
    let wasOpen = sheet.open;
    const sync = () => {
      const isOpen = Boolean(sheet.open);
      if (isOpen === wasOpen) return;
      wasOpen = isOpen;
      if (isOpen) {
        const list = sheet.querySelector(".reader-settings-list");
        if (list) list.scrollTop = 0;
        window.BHFBackup?.refreshBackupSummary?.();
        document.dispatchEvent(new CustomEvent("bhf:settings-opened"));
      } else {
        document.dispatchEvent(new CustomEvent("bhf:settings-closed"));
      }
    };
    const observer = new MutationObserver(sync);
    observer.observe(sheet, {attributes: true, attributeFilter: ["open"]});
    sync();
  }

  function init() {
    wireGuide();
    wireGuideTriggers();
    wireCompanionPreferences();
    wireMyStudyNav();
    wireSettingsLifecycle();
  }

  window.BHFUserGuide = Object.freeze({
    open: openGuide,
    close: closeGuide,
    jump: jumpToGuideSection,
  });

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
