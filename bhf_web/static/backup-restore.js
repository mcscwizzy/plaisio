/* Personal study backup validation, summary, and restore dialog helpers. */
(function (root, factory) {
  "use strict";
  const api = factory(root);
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
  if (root && typeof root === "object") {
    root.BHFBackup = api;
    if (root.document && typeof api.install === "function") {
      if (root.document.readyState === "loading") {
        root.document.addEventListener("DOMContentLoaded", () => api.install(root));
      } else {
        api.install(root);
      }
    }
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
  "use strict";

  const APP_ID = "bhf-bible-reader";
  const SCHEMA_VERSIONS = [1, 2, 3];
  const PERSONAL_STORES = Object.freeze(["notes", "highlights", "savedStudies", "mapStudies"]);
  const PORTABLE_STORES = Object.freeze([...PERSONAL_STORES, "mutationQueue", "tombstones"]);
  const LEGACY_DEVICE_STORES = Object.freeze(["metadata"]);
  const SNAPSHOT_STORES = PORTABLE_STORES;
  const KNOWN_STORES = new Set([...PORTABLE_STORES, ...LEGACY_DEVICE_STORES]);
  const PREFERENCE_KEYS = Object.freeze([
    "bhf-theme",
    "bhf-reader-appearance",
    "bhf-reader-translation",
    "bhf-reader-mode",
    "bhf-reader-tabs",
    "bhf-reader-speech-rate",
    "bhf-reader-speech-voice",
    "bhf-reader-speech-auto-next",
    "bhf-companion-auto-open",
    "bhf-companion-text-size",
  ]);
  const READING_PROGRESS_KEYS = Object.freeze([
    "bhf-reader-location",
    "bhf-recent-passages",
    "bhf-app-section",
    "bhf-mobile-section",
  ]);
  const MAX_PREFERENCE_VALUE_LENGTH = 250000;
  const STORE_LABELS = Object.freeze({
    notes: "Notes",
    highlights: "Highlights",
    savedStudies: "Saved Passages",
    mapStudies: "Map studies",
    mutationQueue: "Queued offline changes",
    metadata: "Metadata",
    tombstones: "Deleted record markers",
  });
  const LAST_BACKUP_KEY = "bhf-last-successful-backup";
  const HEAR_PROMPT_PATTERN = /Highlight\s+[—-]\s+What passage stands out\?/i;
  let activeRestore = null;
  let restoreInProgress = false;
  let installed = false;

  function isObject(value) {
    return Boolean(value) && typeof value === "object" && !Array.isArray(value);
  }

  function isHearJournalRecord(record) {
    return Boolean(record && HEAR_PROMPT_PATTERN.test(String(record.body || "")));
  }

  function isValidRecordId(value) {
    if (typeof value !== "string") return false;
    if (!value || value !== value.trim()) return false;
    if (/[\u0000-\u001f\u007f]/.test(value)) return false;
    return true;
  }

  function isValidTombstone(record) {
    if (!PERSONAL_STORES.includes(record.store)) return false;
    if (!isValidRecordId(record.record_id)) return false;
    return record.id === `${record.store}:${record.record_id}`;
  }

  function validateRecordFields(storeName, record, label, errors) {
    if (storeName === "notes") {
      if (typeof record.body !== "string") {
        errors.push(`${label} record "${record.id}" is missing required body text.`);
      }
      if (record.selected_text !== undefined && typeof record.selected_text !== "string") {
        errors.push(`${label} record "${record.id}" has invalid selected text.`);
      }
      return;
    }
    if (storeName === "highlights") {
      if (typeof record.selected_text !== "string") {
        errors.push(`${label} record "${record.id}" is missing required selected text.`);
      }
      return;
    }
    if (storeName === "savedStudies") {
      if (typeof record.title !== "string") {
        errors.push(`${label} record "${record.id}" is missing a required title.`);
      }
      return;
    }
    if (storeName === "mutationQueue") {
      if (typeof record.method !== "string" || !record.method.trim()) {
        errors.push(`${label} record "${record.id}" is missing a required method.`);
      }
      if (typeof record.url !== "string" || !record.url.trim()) {
        errors.push(`${label} record "${record.id}" is missing a required URL.`);
      }
      return;
    }
    if (storeName === "tombstones" && !isValidTombstone(record)) {
      errors.push(`${label} record "${record.id}" is not a valid deletion marker.`);
    }
  }

  function validateStoreRecords(storeName, records, errors) {
    const label = STORE_LABELS[storeName] || storeName;
    const seenIds = new Set();
    for (const record of records) {
      if (!isObject(record)) {
        errors.push(`The backup contains an invalid record in ${label}.`);
        continue;
      }
      if (!isValidRecordId(record.id)) {
        errors.push(`The backup contains an invalid record ID in ${label}.`);
        continue;
      }
      if (seenIds.has(record.id)) {
        errors.push(`The backup contains duplicate record ID "${record.id}" in ${label}.`);
        continue;
      }
      seenIds.add(record.id);
      validateRecordFields(storeName, record, label, errors);
    }
  }

  function validatePreferenceGroup(value, label, allowedKeys, errors) {
    if (value === undefined) return;
    if (!isObject(value)) {
      errors.push(`The backup ${label} are not valid.`);
      return;
    }
    for (const key of Object.keys(value)) {
      if (!allowedKeys.includes(key)) {
        errors.push(`The backup contains an unsupported ${label} entry: ${key}.`);
        continue;
      }
      const entry = value[key];
      if (typeof entry !== "string") {
        errors.push(`The backup ${label} entry "${key}" is not valid.`);
      } else if (entry.length > MAX_PREFERENCE_VALUE_LENGTH) {
        errors.push(`The backup ${label} entry "${key}" is too large.`);
      }
    }
  }

  function validateSnapshot(payload) {
    const errors = [];
    if (!isObject(payload)) {
      return {ok: false, errors: ["The backup file does not contain a PLAISIO backup object."], snapshot: null};
    }
    if (payload.app !== APP_ID) {
      errors.push("This file is not a PLAISIO backup. Choose a backup created by PLAISIO.");
    }
    const hasSchemaVersion = payload.schema_version !== undefined && payload.schema_version !== null && payload.schema_version !== "";
    const schemaVersion = hasSchemaVersion ? Number(payload.schema_version) : 1;
    if (!Number.isInteger(schemaVersion) || !SCHEMA_VERSIONS.includes(schemaVersion)) {
      errors.push(`This backup uses an unsupported schema version (${String(payload.schema_version)}).`);
    }
    if (!isObject(payload.stores)) {
      errors.push("The backup is missing its personal study contents.");
    } else {
      const storeNames = Object.keys(payload.stores);
      if (storeNames.length === 0) {
        errors.push("The backup contains no personal study stores.");
      }
      for (const storeName of storeNames) {
        const value = payload.stores[storeName];
        if (!KNOWN_STORES.has(storeName)) {
          errors.push(`The backup contains an unsupported store: ${storeName}.`);
          continue;
        }
        if (!Array.isArray(value)) {
          errors.push(`The backup contents for ${STORE_LABELS[storeName] || storeName} are not a list of records.`);
          continue;
        }
        validateStoreRecords(storeName, value, errors);
      }
      if (schemaVersion === 2 || schemaVersion === 3) {
        for (const storeName of PORTABLE_STORES) {
          if (!Object.prototype.hasOwnProperty.call(payload.stores, storeName)) {
            errors.push(`The backup is incomplete: missing ${STORE_LABELS[storeName] || storeName}.`);
          }
        }
      } else if (schemaVersion === 1) {
        if (!PORTABLE_STORES.some((storeName) => Object.prototype.hasOwnProperty.call(payload.stores, storeName))) {
          errors.push("The backup contains no personal study stores.");
        }
      }
    }
    if (schemaVersion === 3) {
      validatePreferenceGroup(payload.preferences, "preferences", PREFERENCE_KEYS, errors);
      validatePreferenceGroup(payload.reading_progress, "reading progress", READING_PROGRESS_KEYS, errors);
    }
    return {
      ok: errors.length === 0,
      errors,
      snapshot: errors.length === 0 ? payload : null,
      schemaVersion,
    };
  }

  function parseBackupText(text) {
    let payload;
    try {
      payload = JSON.parse(String(text || ""));
    } catch (_error) {
      return {ok: false, errors: ["That file is not valid JSON. Choose a PLAISIO backup file."], snapshot: null};
    }
    return validateSnapshot(payload);
  }

  function summarizeSnapshot(snapshot) {
    const stores = isObject(snapshot?.stores) ? snapshot.stores : {};
    const counts = {
      notes: 0,
      highlights: 0,
      savedStudies: 0,
      mapStudies: 0,
      hearJournals: 0,
      mutationQueue: 0,
      metadata: 0,
      tombstones: 0,
      preferences: isObject(snapshot?.preferences) ? Object.keys(snapshot.preferences).length : 0,
      readingProgress: isObject(snapshot?.reading_progress) ? Object.keys(snapshot.reading_progress).length : 0,
      personalRecords: 0,
      records: 0,
    };
    for (const storeName of PORTABLE_STORES) {
      const records = Array.isArray(stores[storeName]) ? stores[storeName] : [];
      counts[storeName] = records.length;
      counts.records += records.length;
      if (PERSONAL_STORES.includes(storeName)) {
        counts.personalRecords += records.length;
      }
      if (storeName === "notes") {
        counts.hearJournals = records.filter(isHearJournalRecord).length;
      }
    }
    counts.metadata = Array.isArray(stores.metadata) ? stores.metadata.length : 0;
    return counts;
  }

  async function restoreSnapshot(db, snapshot, mode = "merge") {
    const validation = validateSnapshot(snapshot);
    if (!validation.ok) {
      throw new Error(`${validation.errors.join(" ")} No records were changed.`);
    }
    if (!db) {
      throw new Error("Backup restore is unavailable on this device. No records were changed.");
    }
    if (mode === "replace") {
      if (typeof db.replaceSnapshot !== "function") {
        throw new Error("Replace restore is unavailable on this device. No records were changed.");
      }
      return db.replaceSnapshot(snapshot);
    }
    if (typeof db.mergeSnapshot === "function") {
      return db.mergeSnapshot(snapshot);
    }
    if (typeof db.importSnapshot === "function") {
      return db.importSnapshot(snapshot);
    }
    throw new Error("Backup restore is unavailable on this device. No records were changed.");
  }

  function applyPreferenceGroup(target, values, allowedKeys, mode) {
    const applied = [];
    const removed = [];
    if (!isObject(values)) return { applied, removed };
    if (mode === "replace") {
      for (const key of allowedKeys) {
        if (Object.prototype.hasOwnProperty.call(values, key)) continue;
        try {
          if (typeof target.getItem === "function" && target.getItem(key) === null) continue;
          target.removeItem(key);
          removed.push(key);
        } catch (_error) {
          // A blocked or full storage must not hide a committed restore.
        }
      }
    }
    for (const key of allowedKeys) {
      if (!Object.prototype.hasOwnProperty.call(values, key)) continue;
      const value = values[key];
      if (typeof value !== "string") continue;
      try {
        target.setItem(key, value);
        applied.push(key);
      } catch (_error) {
        // A blocked or full storage must not hide a committed restore.
      }
    }
    return { applied, removed };
  }

  function applyPreferences(storage, snapshot, mode = "merge") {
    const target = getStorage(storage);
    if (!target) {
      return { applied_count: 0, removed_count: 0, applied_keys: [], removed_keys: [] };
    }
    const preferences = applyPreferenceGroup(target, snapshot?.preferences, PREFERENCE_KEYS, mode);
    const progress = applyPreferenceGroup(target, snapshot?.reading_progress, READING_PROGRESS_KEYS, mode);
    const appliedKeys = [...preferences.applied, ...progress.applied];
    const removedKeys = [...preferences.removed, ...progress.removed];
    return {
      applied_count: appliedKeys.length,
      removed_count: removedKeys.length,
      applied_keys: appliedKeys,
      removed_keys: removedKeys,
    };
  }

  function formatDateTime(value) {
    const date = new Date(value || "");
    if (Number.isNaN(date.getTime())) return "";
    try {
      return new Intl.DateTimeFormat(undefined, {dateStyle: "medium", timeStyle: "short"}).format(date);
    } catch (_error) {
      return date.toLocaleString();
    }
  }

  function formatRecordCount(count) {
    const value = Number(count || 0);
    return `${value} ${value === 1 ? "record" : "records"}`;
  }

  function getStorage(storage) {
    if (storage && typeof storage.getItem === "function") return storage;
    try {
      return root?.localStorage || null;
    } catch (_error) {
      return null;
    }
  }

  function recordLastBackup(info = {}, storage = null) {
    const target = getStorage(storage);
    const entry = {
      at: info.at || new Date().toISOString(),
      filename: String(info.filename || ""),
      records: Number(info.records || 0),
      mode: String(info.mode || "backup"),
      destination: String(info.destination || ""),
      encrypted: info.encrypted === undefined ? undefined : Boolean(info.encrypted),
    };
    if (target) {
      try {
        target.setItem(LAST_BACKUP_KEY, JSON.stringify(entry));
      } catch (_error) {
        // A full or blocked localStorage must not break the completed backup.
      }
    }
    return entry;
  }

  function readLastBackup(storage = null) {
    const target = getStorage(storage);
    if (!target) return null;
    try {
      const parsed = JSON.parse(target.getItem(LAST_BACKUP_KEY) || "null");
      if (!isObject(parsed) || !parsed.at) return null;
      return {
        at: String(parsed.at),
        filename: String(parsed.filename || ""),
        records: Number(parsed.records || 0),
        mode: String(parsed.mode || "backup"),
        destination: String(parsed.destination || ""),
        encrypted: parsed.encrypted === undefined ? undefined : Boolean(parsed.encrypted),
      };
    } catch (_error) {
      return null;
    }
  }

  function formatLastBackup(info) {
    if (!info?.at) return "No backup created yet on this device";
    const when = formatDateTime(info.at);
    if (!when) return "No backup created yet on this device";
    const records = info.records > 0 ? ` · ${formatRecordCount(info.records)}` : "";
    let target = "";
    if (info.mode === "directory") {
      target = ` · saved to ${info.destination || "backup folder"}`;
    } else if (info.mode === "manual-export") {
      target = info.encrypted === false
        ? " · readable JSON file downloaded"
        : " · encrypted backup file downloaded";
    }
    return `${when}${records}${target}`;
  }

  function showBackupStatus(message, kind = "info") {
    const status = root?.document?.querySelector("[data-backup-status]");
    if (!status) return;
    status.textContent = String(message || "");
    status.dataset.backupState = kind;
  }

  function updateCountElements(counts) {
    const document = root?.document;
    if (!document) return;
    for (const key of ["notes", "highlights", "savedStudies", "hearJournals", "mapStudies"]) {
      const target = document.querySelector(`[data-backup-count="${key}"]`);
      if (target) target.textContent = String(Number(counts?.[key] || 0));
    }
  }

  async function refreshBackupSummary(options = {}) {
    const document = root?.document;
    if (!document) return;
    const lastTarget = document.querySelector("[data-last-backup-status]");
    if (lastTarget) {
      lastTarget.textContent = formatLastBackup(readLastBackup(options.storage || null));
    }
    const offlineDb = root?.BHFOfflineDB;
    if (!offlineDb || typeof offlineDb.list !== "function") return;
    try {
      const [notes, highlights, savedStudies, mapStudies] = await Promise.all([
        offlineDb.list("notes"),
        offlineDb.list("highlights"),
        offlineDb.list("savedStudies"),
        offlineDb.list("mapStudies"),
      ]);
      updateCountElements({
        notes: notes.length,
        highlights: highlights.length,
        savedStudies: savedStudies.length,
        mapStudies: mapStudies.length,
        hearJournals: notes.filter(isHearJournalRecord).length,
      });
    } catch (_error) {
      // Counts are informational; the backup itself does not depend on them.
    }
  }

  function fillRestoreDialog(validation, filename) {
    const document = root?.document;
    if (!document) return;
    const counts = summarizeSnapshot(validation.snapshot);
    const summary = document.querySelector("[data-backup-restore-summary]");
    if (summary) {
      const label = filename ? `“${filename}”` : "This backup";
      summary.textContent = `${label} is a valid PLAISIO backup${validation.schemaVersion === 1 ? " (older schema version 1, compatible)" : ""}. Review the contents before restoring.`;
    }
    const contents = document.querySelector("[data-backup-restore-contents]");
    if (contents) {
      contents.replaceChildren();
      const items = [
        [STORE_LABELS.notes, counts.notes],
        [STORE_LABELS.highlights, counts.highlights],
        [STORE_LABELS.savedStudies, counts.savedStudies],
        ["HEAR Journals", counts.hearJournals],
        [STORE_LABELS.mapStudies, counts.mapStudies],
        [STORE_LABELS.mutationQueue, counts.mutationQueue],
        ["Preferences", counts.preferences],
        ["Reading progress", counts.readingProgress],
      ];
      for (const [label, value] of items) {
        const row = document.createElement("span");
        row.className = "backup-restore-chip";
        row.textContent = `${label}: ${value}`;
        contents.appendChild(row);
      }
    }
    const error = document.querySelector("[data-backup-restore-error]");
    if (error) {
      error.textContent = "";
      error.hidden = true;
    }
    const merge = document.querySelector('input[name="backup-restore-mode"][value="merge"]');
    if (merge) merge.checked = true;
    const confirm = document.querySelector("[data-backup-restore-confirm]");
    if (confirm) {
      confirm.textContent = "Merge backup";
      confirm.disabled = false;
    }
    const dialog = document.querySelector("[data-backup-restore-dialog]");
    if (dialog) {
      dialog.dataset.restoreState = "idle";
      dialog.querySelector(".backup-restore-panel")?.removeAttribute("aria-busy");
    }
    setRestoreControlsDisabled(false);
  }

  function setRestoreControlsDisabled(disabled) {
    const dialog = root?.document?.querySelector("[data-backup-restore-dialog]");
    if (!dialog) return;
    for (const selector of [
      "[data-backup-restore-confirm]",
      "[data-backup-restore-cancel]",
      "[data-backup-restore-close]",
    ]) {
      const control = dialog.querySelector(selector);
      if (control) control.disabled = Boolean(disabled);
    }
    dialog.querySelectorAll('input[name="backup-restore-mode"]').forEach((input) => {
      input.disabled = Boolean(disabled);
    });
    const panel = dialog.querySelector(".backup-restore-panel");
    if (panel) panel.setAttribute("aria-busy", disabled ? "true" : "false");
  }

  function syncRestoreConfirmLabel() {
    if (restoreInProgress) return;
    const document = root?.document;
    if (!document) return;
    const checked = document.querySelector('input[name="backup-restore-mode"]:checked');
    const confirm = document.querySelector("[data-backup-restore-confirm]");
    if (!confirm) return;
    confirm.textContent = checked?.value === "replace" ? "Replace this device's data" : "Merge backup";
  }

  function closeRestoreDialog(force = false) {
    if (restoreInProgress && !force) return false;
    const dialog = root?.document?.querySelector("[data-backup-restore-dialog]");
    if (dialog?.open) dialog.close();
    if (!restoreInProgress) activeRestore = null;
    return true;
  }

  function isRestoreInProgress() {
    return restoreInProgress;
  }

  function openRestoreDialog(validation, filename, options = {}) {
    const document = root?.document;
    const dialog = document?.querySelector("[data-backup-restore-dialog]");
    if (!document || !dialog) {
      return false;
    }
    if (restoreInProgress) {
      return false;
    }
    if (!validation?.ok) {
      showBackupStatus((validation?.errors || ["That backup could not be restored."]).join(" "), "error");
      return false;
    }
    restoreInProgress = false;
    activeRestore = {validation, filename: String(filename || ""), onConfirm: options.onConfirm};
    fillRestoreDialog(validation, filename);
    if (typeof dialog.showModal === "function") {
      if (!dialog.open) dialog.showModal();
    } else {
      dialog.setAttribute("open", "");
    }
    const checked = document.querySelector('input[name="backup-restore-mode"]:checked');
    checked?.focus?.();
    return true;
  }

  async function handleRestoreSubmit(event) {
    event.preventDefault();
    if (restoreInProgress) return;
    if (!activeRestore || typeof activeRestore.onConfirm !== "function") return;
    const restore = activeRestore;
    const document = root?.document;
    const dialog = document?.querySelector("[data-backup-restore-dialog]");
    const error = document?.querySelector("[data-backup-restore-error]");
    const confirm = document?.querySelector("[data-backup-restore-confirm]");
    const checked = document?.querySelector('input[name="backup-restore-mode"]:checked');
    const mode = checked?.value === "replace" ? "replace" : "merge";
    if (error) {
      error.textContent = "";
      error.hidden = true;
    }
    restoreInProgress = true;
    setRestoreControlsDisabled(true);
    if (dialog) {
      dialog.dataset.restoreState = "restoring";
      dialog.querySelector(".backup-restore-panel")?.setAttribute("aria-busy", "true");
    }
    if (confirm) {
      confirm.textContent = mode === "replace" ? "Replacing..." : "Merging...";
    }
    let result;
    try {
      result = await restore.onConfirm(mode);
    } catch (failure) {
      restoreInProgress = false;
      setRestoreControlsDisabled(false);
      const message = failure?.message || "Restore failed before completion.";
      if (error) {
        error.textContent = message;
        error.hidden = false;
      }
      if (dialog) {
        dialog.dataset.restoreState = "error";
        dialog.querySelector(".backup-restore-panel")?.setAttribute("aria-busy", "false");
      }
      syncRestoreConfirmLabel();
      showBackupStatus(`Restore failed: ${message}`, "error");
      return;
    }
    if (dialog) {
      dialog.dataset.restoreState = "complete";
    }
    restoreInProgress = false;
    setRestoreControlsDisabled(false);
    closeRestoreDialog(true);
    try {
      await refreshBackupSummary();
    } catch (_error) {
      // Fresh backup summary is best-effort after a committed restore.
    }
    showBackupStatus(
      `Restored ${formatRecordCount(result?.imported_count || 0)} from ${restore.filename ? `“${restore.filename}”` : "backup"} using ${mode === "replace" ? "Replace" : "Merge"}.`,
      "success",
    );
  }

  function install(scopeRoot = root) {
    if (installed) return;
    installed = true;
    const document = scopeRoot?.document;
    if (!document) return;
    document.addEventListener("change", (event) => {
      if (event.target?.matches?.('input[name="backup-restore-mode"]')) {
        syncRestoreConfirmLabel();
      }
    });
    const dialog = document.querySelector("[data-backup-restore-dialog]");
    if (!dialog) return;
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog && !restoreInProgress) closeRestoreDialog();
    });
    dialog.addEventListener("cancel", (event) => {
      if (restoreInProgress) {
        event.preventDefault();
        return;
      }
      activeRestore = null;
    });
    dialog.addEventListener("close", () => {
      if (!restoreInProgress) activeRestore = null;
    });
    dialog.querySelector("[data-backup-restore-close]")?.addEventListener("click", () => closeRestoreDialog());
    dialog.querySelector("[data-backup-restore-cancel]")?.addEventListener("click", () => closeRestoreDialog());
    dialog.querySelector("form")?.addEventListener("submit", handleRestoreSubmit);
    refreshBackupSummary();
    document.dispatchEvent(new root.CustomEvent("bhf:backup-ui-ready"));
  }

  if (root?.document && typeof root.document.addEventListener === "function") {
    root.document.addEventListener("bhf:settings-opened", () => {
      refreshBackupSummary();
      showBackupStatus("", "info");
    });
  }

  return Object.freeze({
    APP_ID,
    SCHEMA_VERSIONS,
    PERSONAL_STORES,
    PORTABLE_STORES,
    SNAPSHOT_STORES,
    PREFERENCE_KEYS,
    READING_PROGRESS_KEYS,
    STORE_LABELS,
    LAST_BACKUP_KEY,
    isHearJournalRecord,
    validateSnapshot,
    parseBackupText,
    summarizeSnapshot,
    applyPreferences,
    restoreSnapshot,
    formatDateTime,
    formatRecordCount,
    recordLastBackup,
    readLastBackup,
    formatLastBackup,
    showBackupStatus,
    refreshBackupSummary,
    openRestoreDialog,
    closeRestoreDialog,
    isRestoreInProgress,
    install,
  });
});
