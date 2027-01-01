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
  const SCHEMA_VERSIONS = [1, 2];
  const SNAPSHOT_STORES = ["notes", "highlights", "savedStudies", "mapStudies", "mutationQueue", "metadata", "tombstones"];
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
  let installed = false;

  function isObject(value) {
    return Boolean(value) && typeof value === "object" && !Array.isArray(value);
  }

  function isHearJournalRecord(record) {
    return Boolean(record && HEAR_PROMPT_PATTERN.test(String(record.body || "")));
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
      for (const [storeName, value] of Object.entries(payload.stores)) {
        if (!Array.isArray(value)) {
          errors.push(`The backup contents for ${STORE_LABELS[storeName] || storeName} are not a list of records.`);
          continue;
        }
        if (!SNAPSHOT_STORES.includes(storeName)) {
          continue;
        }
        for (const record of value) {
          if (!isObject(record) || !record.id) {
            errors.push(`The backup contains an invalid record in ${STORE_LABELS[storeName] || storeName}.`);
            break;
          }
        }
      }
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
      personalRecords: 0,
      records: 0,
    };
    for (const storeName of SNAPSHOT_STORES) {
      const records = Array.isArray(stores[storeName]) ? stores[storeName] : [];
      counts[storeName] = records.length;
      counts.records += records.length;
      if (["notes", "highlights", "savedStudies", "mapStudies"].includes(storeName)) {
        counts.personalRecords += records.length;
      }
      if (storeName === "notes") {
        counts.hearJournals = records.filter(isHearJournalRecord).length;
      }
    }
    return counts;
  }

  async function restoreSnapshot(db, snapshot, mode = "merge") {
    const validation = validateSnapshot(snapshot);
    if (!validation.ok) {
      throw new Error(validation.errors.join(" "));
    }
    if (!db) {
      throw new Error("Backup restore is unavailable on this device.");
    }
    if (mode === "replace") {
      if (typeof db.replaceSnapshot !== "function") {
        throw new Error("Replace restore is unavailable on this device.");
      }
      return db.replaceSnapshot(snapshot);
    }
    if (typeof db.mergeSnapshot === "function") {
      return db.mergeSnapshot(snapshot);
    }
    if (typeof db.importSnapshot === "function") {
      return db.importSnapshot(snapshot);
    }
    throw new Error("Backup restore is unavailable on this device.");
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
    return `${when}${records}`;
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
  }

  function syncRestoreConfirmLabel() {
    const document = root?.document;
    if (!document) return;
    const checked = document.querySelector('input[name="backup-restore-mode"]:checked');
    const confirm = document.querySelector("[data-backup-restore-confirm]");
    if (!confirm) return;
    confirm.textContent = checked?.value === "replace" ? "Replace this device's data" : "Merge backup";
  }

  function closeRestoreDialog() {
    const dialog = root?.document?.querySelector("[data-backup-restore-dialog]");
    if (dialog?.open) dialog.close();
    activeRestore = null;
  }

  function openRestoreDialog(validation, filename, options = {}) {
    const document = root?.document;
    const dialog = document?.querySelector("[data-backup-restore-dialog]");
    if (!document || !dialog) {
      return false;
    }
    if (!validation?.ok) {
      showBackupStatus((validation?.errors || ["That backup could not be restored."]).join(" "), "error");
      return false;
    }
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
    if (!activeRestore || typeof activeRestore.onConfirm !== "function") return;
    const document = root?.document;
    const error = document?.querySelector("[data-backup-restore-error]");
    const confirm = document?.querySelector("[data-backup-restore-confirm]");
    const checked = document?.querySelector('input[name="backup-restore-mode"]:checked');
    const mode = checked?.value === "replace" ? "replace" : "merge";
    if (error) {
      error.textContent = "";
      error.hidden = true;
    }
    if (confirm) {
      confirm.disabled = true;
      confirm.textContent = mode === "replace" ? "Replacing..." : "Merging...";
    }
    try {
      const result = await activeRestore.onConfirm(mode);
      const filename = activeRestore.filename;
      closeRestoreDialog();
      await refreshBackupSummary();
      showBackupStatus(`Restored ${formatRecordCount(result?.imported_count || 0)} from ${filename ? `“${filename}”` : "backup"} using ${mode === "replace" ? "Replace" : "Merge"}.`, "success");
      if (root?.document) {
        root.document.dispatchEvent(new root.CustomEvent("bhf:backup-restored", {detail: {mode, filename, result}}));
      }
    } catch (failure) {
      if (error) {
        error.textContent = failure?.message || "The backup could not be restored. Your current records were not changed.";
        error.hidden = false;
      }
      if (confirm) {
        confirm.disabled = false;
        syncRestoreConfirmLabel();
      }
    }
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
      if (event.target === dialog) closeRestoreDialog();
    });
    dialog.addEventListener("cancel", () => {
      activeRestore = null;
    });
    dialog.querySelector("[data-backup-restore-close]")?.addEventListener("click", closeRestoreDialog);
    dialog.querySelector("[data-backup-restore-cancel]")?.addEventListener("click", closeRestoreDialog);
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
    SNAPSHOT_STORES,
    STORE_LABELS,
    LAST_BACKUP_KEY,
    isHearJournalRecord,
    validateSnapshot,
    parseBackupText,
    summarizeSnapshot,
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
    install,
  });
});
