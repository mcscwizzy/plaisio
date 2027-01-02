/* PLAISIO local-first Data & Backup manager.
 *
 * PLAISIO saves personal study data locally in the browser. This module
 * creates portable, versioned backups, writes them to a user-selected
 * filesystem folder when the browser supports persistent directory handles,
 * and otherwise provides manual export/import. Cloud synchronization belongs
 * to the operating system and the user's chosen storage provider.
 */
(function (root, factory) {
  "use strict";
  const api = factory(root);
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
  if (root && typeof root === "object") {
    root.BHFDataBackup = api;
    if (root.document && typeof api.install === "function") {
      if (root.document.readyState === "loading") {
        root.document.addEventListener("DOMContentLoaded", () => api.install(root));
      } else {
        root.setTimeout?.(() => api.install(root), 0);
      }
    }
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
  "use strict";

  const APP_ID = "bhf-bible-reader";
  const BACKUP_FORMAT = "plaisio-backup";
  const BACKUP_FORMAT_VERSION = 1;
  const BACKUP_SCHEMA_VERSION = 3;
  const BACKUP_EXTENSION = ".bhfbackup";
  const LEGACY_VAULT_FORMAT = "bhf-study-vault";
  const MAX_HISTORY = 5;
  const DEFAULT_DEBOUNCE_MS = 2500;
  const DEFAULT_RETRY_DELAYS_MS = [15000, 60000, 300000];
  const STATE_KEY = "bhf-data-backup-state";
  const DEVICE_ID_KEY = "bhf-device-id";
  const ONBOARDED_KEY = "bhf-data-protection-onboarded";
  const RECOVERY_SNAPSHOT_ID = "data-backup-recovery-snapshot";
  const DIRECTORY_HANDLE_ID = "data-backup-directory";
  const VAULT_KEY_ID = "data-backup-vault-key";
  const STATE_SETTING_ID = "data-backup-state";
  const LAST_BACKUP_KEY = "bhf-last-successful-backup";
  const PERSONAL_STORES = Object.freeze(["notes", "highlights", "savedStudies", "mapStudies"]);
  const PORTABLE_STORES = Object.freeze([...PERSONAL_STORES, "mutationQueue", "tombstones"]);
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
  const TRACKED_STORAGE_KEYS = new Set([...PREFERENCE_KEYS, ...READING_PROGRESS_KEYS]);
  const OBSOLETE_CLOUD_SYNC_SETTING_IDS = Object.freeze([
    "study-vault-settings",
    "study-vault-device-key",
  ]);
  let installedManager = null;
  let localStoragePatched = false;

  function backupError(message, code, cause) {
    const error = new Error(message);
    if (code) error.code = code;
    if (cause) error.cause = cause;
    return error;
  }

  function getVaultApi(override) {
    return override || root?.BHFStudyVault || globalThis.BHFStudyVault || null;
  }

  function getBackupApi(override) {
    return override || root?.BHFBackup || globalThis.BHFBackup || null;
  }

  function getCrypto(override) {
    return override || root?.crypto || globalThis.crypto || null;
  }

  function bytesToBase64(bytes) {
    let value = "";
    for (const byte of bytes) value += String.fromCharCode(byte);
    if (typeof btoa === "function") return btoa(value);
    if (typeof Buffer !== "undefined") return Buffer.from(bytes).toString("base64");
    throw backupError("Base64 encoding is unavailable.", "encoding_unavailable");
  }

  function stableStringify(value) {
    if (value === null) return "null";
    const type = typeof value;
    if (type === "string" || type === "boolean") return JSON.stringify(value);
    if (type === "number") return Number.isFinite(value) ? JSON.stringify(value) : "null";
    if (Array.isArray(value)) {
      return `[${value.map((item) => (item === undefined ? "null" : stableStringify(item))).join(",")}]`;
    }
    if (type === "object") {
      const keys = Object.keys(value).filter((key) => value[key] !== undefined).sort();
      return `{${keys.map((key) => `${JSON.stringify(key)}:${stableStringify(value[key])}`).join(",")}}`;
    }
    return "null";
  }

  async function sha256Base64(value, cryptoApi = null) {
    const cryptoObj = getCrypto(cryptoApi);
    if (!cryptoObj?.subtle) {
      throw backupError("Backup integrity checks require Web Crypto in this browser.", "encryption_unavailable");
    }
    const bytes = value instanceof Uint8Array ? value : new TextEncoder().encode(String(value));
    const digest = await cryptoObj.subtle.digest("SHA-256", bytes);
    return bytesToBase64(new Uint8Array(digest));
  }

  function defaultStorage(candidateRoot) {
    try {
      return candidateRoot?.localStorage || null;
    } catch (_error) {
      return null;
    }
  }

  function safeGetItem(storage, key) {
    if (!storage || typeof storage.getItem !== "function") return null;
    try {
      return storage.getItem(key);
    } catch (_error) {
      return null;
    }
  }

  function safeSetItem(storage, key, value) {
    if (!storage || typeof storage.setItem !== "function") return false;
    try {
      storage.setItem(key, value);
      return true;
    } catch (_error) {
      return false;
    }
  }

  function nowIso(clock) {
    return new Date((clock?.() ?? Date.now())).toISOString();
  }

  function randomId(prefix, cryptoApi = null) {
    const cryptoObj = getCrypto(cryptoApi);
    if (typeof cryptoObj?.randomUUID === "function") {
      return `${prefix}-${cryptoObj.randomUUID()}`;
    }
    const random = Math.random().toString(16).slice(2);
    return `${prefix}-${Date.now()}-${random}`;
  }

  function isValidDeviceId(value) {
    return typeof value === "string" && /^[a-zA-Z0-9_-]{4,80}$/.test(value);
  }

  async function ensureDeviceId(storage, { generateId = null, cryptoApi = null } = {}) {
    const existing = safeGetItem(storage, DEVICE_ID_KEY);
    if (isValidDeviceId(existing)) return existing;
    const generated = typeof generateId === "function" ? generateId() : randomId("device", cryptoApi);
    const normalized = String(generated || "").replace(/[^a-zA-Z0-9_-]/g, "").slice(0, 80);
    const deviceId = isValidDeviceId(normalized) ? normalized : `device-${Date.now()}`;
    safeSetItem(storage, DEVICE_ID_KEY, deviceId);
    return deviceId;
  }

  function deviceShortId(deviceId) {
    const normalized = String(deviceId || "").replace(/[^a-zA-Z0-9_-]/g, "");
    if (!normalized) return "device";
    if (normalized.length <= 48) return normalized;
    let hash = 0;
    for (const character of normalized) {
      hash = ((hash * 31) + character.charCodeAt(0)) >>> 0;
    }
    return `${normalized.slice(0, 32)}-${hash.toString(16)}`;
  }

  function compactTimestamp(value) {
    const date = new Date(value || Date.now());
    if (Number.isNaN(date.getTime())) return "00000000T000000Z";
    return date.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}Z$/, "Z");
  }

  function backupShortId(backupId) {
    const normalized = String(backupId || "")
      .replace(/^backup[-_]?/i, "")
      .replace(/[^a-zA-Z0-9]/g, "");
    return (normalized || "backup").slice(0, 8);
  }

  function backupFilename(deviceId, createdAt, backupId) {
    return `plaisio-backup-${deviceShortId(deviceId)}-${compactTimestamp(createdAt)}-${backupShortId(backupId)}${BACKUP_EXTENSION}`;
  }

  function manualBackupFilename(deviceId, createdAt, backupId) {
    return `plaisio-backup-${deviceShortId(deviceId)}-${compactTimestamp(createdAt)}-${backupShortId(backupId)}.json`;
  }

  function isOwnBackupFilename(filename, deviceId) {
    const name = String(filename || "");
    return !name.startsWith(".")
      && name.startsWith(`plaisio-backup-${deviceShortId(deviceId)}-`)
      && name.endsWith(BACKUP_EXTENSION);
  }

  function collectPreferenceObject(storage, keys = PREFERENCE_KEYS) {
    const result = {};
    for (const key of keys) {
      const value = safeGetItem(storage, key);
      if (typeof value === "string") result[key] = value;
    }
    return result;
  }

  function buildSnapshot({
    dbSnapshot = {},
    storage = null,
    now = nowIso(),
    deviceId = "device-unknown",
    backupId = randomId("backup"),
  } = {}) {
    const stores = {};
    for (const storeName of PORTABLE_STORES) {
      const records = dbSnapshot?.stores?.[storeName];
      stores[storeName] = Array.isArray(records) ? records : [];
    }
    return {
      app: APP_ID,
      schema_version: BACKUP_SCHEMA_VERSION,
      db_name: String(dbSnapshot?.db_name || "bhf-offline"),
      db_version: Number(dbSnapshot?.db_version || 10),
      exported_at: String(dbSnapshot?.exported_at || now),
      created_at: now,
      device_id: isValidDeviceId(deviceId) ? deviceId : "device-unknown",
      backup_id: String(backupId || randomId("backup")),
      stores,
      preferences: collectPreferenceObject(storage, PREFERENCE_KEYS),
      reading_progress: collectPreferenceObject(storage, READING_PROGRESS_KEYS),
    };
  }

  function integrityInput(envelope) {
    const copy = { ...envelope };
    delete copy.integrity;
    return stableStringify(copy);
  }

  async function createIntegrity(envelope, cryptoApi = null) {
    return {
      algorithm: "SHA-256",
      digest: await sha256Base64(integrityInput(envelope), cryptoApi),
    };
  }

  async function verifyEnvelopeIntegrity(envelope, cryptoApi = null) {
    if (!envelope || typeof envelope !== "object") return false;
    if (envelope.integrity?.algorithm !== "SHA-256" || !envelope.integrity?.digest) return false;
    const expected = await sha256Base64(integrityInput(envelope), cryptoApi);
    return expected === envelope.integrity.digest;
  }

  async function buildPlainBackup(snapshot, { cryptoApi = null } = {}) {
    const envelope = {
      format: BACKUP_FORMAT,
      backup_format_version: BACKUP_FORMAT_VERSION,
      encrypted: false,
      schema_version: BACKUP_SCHEMA_VERSION,
      created_at: snapshot.created_at || nowIso(),
      device_id: snapshot.device_id || "device-unknown",
      backup_id: snapshot.backup_id || randomId("backup"),
      app: snapshot.app || APP_ID,
      db_name: snapshot.db_name || "bhf-offline",
      db_version: Number(snapshot.db_version || 10),
      exported_at: snapshot.exported_at || snapshot.created_at || nowIso(),
      stores: snapshot.stores || {},
      preferences: snapshot.preferences || {},
      reading_progress: snapshot.reading_progress || {},
    };
    envelope.integrity = await createIntegrity(envelope, cryptoApi);
    return envelope;
  }

  async function buildEncryptedBackup(snapshot, {
    passphrase = "",
    key = null,
    kdf = null,
    cryptoApi = null,
    studyVault = null,
  } = {}) {
    const Vault = getVaultApi(studyVault);
    if (!Vault) throw backupError("Encrypted backups are unavailable.", "encryption_unavailable");
    let payload;
    if (key && kdf) {
      payload = await Vault.encryptWithKey(snapshot, key, kdf, { cryptoApi });
    } else {
      if (!passphrase) {
        throw backupError("A backup passphrase is required for encrypted backups.", "passphrase_required");
      }
      payload = await Vault.encryptPayload(snapshot, passphrase, { cryptoApi });
    }
    const envelope = {
      format: BACKUP_FORMAT,
      backup_format_version: BACKUP_FORMAT_VERSION,
      encrypted: true,
      schema_version: snapshot.schema_version || BACKUP_SCHEMA_VERSION,
      created_at: snapshot.created_at || nowIso(),
      device_id: snapshot.device_id || "device-unknown",
      backup_id: snapshot.backup_id || randomId("backup"),
      kdf: payload.kdf,
      cipher: payload.cipher,
    };
    envelope.integrity = await createIntegrity(envelope, cryptoApi);
    return envelope;
  }

  async function decryptBackupEnvelope(envelope, passphrase, { cryptoApi = null, studyVault = null } = {}) {
    if (!envelope || envelope.format !== BACKUP_FORMAT || Number(envelope.backup_format_version) !== BACKUP_FORMAT_VERSION || envelope.encrypted !== true) {
      throw backupError("This is not a supported encrypted PLAISIO backup.", "unsupported_format");
    }
    const Vault = getVaultApi(studyVault);
    if (!Vault) throw backupError("Encrypted backups are unavailable.", "encryption_unavailable");
    const snapshot = await Vault.decryptJsonPayload(envelope.kdf, envelope.cipher, passphrase, { cryptoApi });
    if (!snapshot || typeof snapshot !== "object") {
      throw backupError("This backup file is damaged or incomplete. No records were changed.", "invalid_backup");
    }
    if (snapshot.schema_version !== undefined && Number(snapshot.schema_version) !== Number(envelope.schema_version)) {
      throw backupError("This backup file has inconsistent version information. No records were changed.", "schema_mismatch");
    }
    return snapshot;
  }

  function snapshotFromPlainEnvelope(envelope) {
    return {
      app: envelope.app,
      schema_version: envelope.schema_version,
      db_name: envelope.db_name,
      db_version: envelope.db_version,
      exported_at: envelope.exported_at,
      created_at: envelope.created_at,
      device_id: envelope.device_id,
      backup_id: envelope.backup_id,
      stores: envelope.stores,
      preferences: envelope.preferences,
      reading_progress: envelope.reading_progress,
    };
  }

  function validateSnapshotObject(snapshot, backupApi = null) {
    const Backup = getBackupApi(backupApi);
    if (typeof Backup?.validateSnapshot !== "function") {
      throw backupError("Backup validation is unavailable. No records were changed.", "validation_unavailable");
    }
    return Backup.validateSnapshot(snapshot);
  }

  function validationError(validation) {
    const message = Array.isArray(validation?.errors) && validation.errors.length
      ? validation.errors.join(" ")
      : "Choose a compatible PLAISIO backup.";
    const suffix = /No records were changed/i.test(message) ? "" : " No records were changed.";
    return backupError(`${message}${suffix}`, "invalid_backup");
  }

  async function parseBackupText(text, {
    passphrase = "",
    cryptoApi = null,
    backupApi = null,
    studyVault = null,
  } = {}) {
    let parsed;
    try {
      parsed = JSON.parse(String(text || ""));
    } catch (_error) {
      throw backupError("That file is not valid JSON. Choose a PLAISIO backup file.", "invalid_json");
    }
    const Vault = getVaultApi(studyVault);
    if (Vault?.isLegacyVault?.(parsed) || (parsed?.format === LEGACY_VAULT_FORMAT && parsed?.version === 1)) {
      if (!passphrase) {
        throw backupError("Enter the passphrase for this encrypted study vault.", "passphrase_required");
      }
      const snapshot = await Vault.decryptVault(parsed, passphrase, { cryptoApi });
      const validation = validateSnapshotObject(snapshot, backupApi);
      if (!validation.ok) throw validationError(validation);
      return {
        snapshot: validation.snapshot,
        validation,
        encrypted: true,
        legacy: true,
        format: LEGACY_VAULT_FORMAT,
        created_at: parsed.encrypted_at || "",
        device_id: snapshot?.device_id || "",
        backup_id: snapshot?.backup_id || "",
      };
    }
    if (parsed?.format === BACKUP_FORMAT) {
      const formatVersion = Number(parsed.backup_format_version);
      if (!Number.isInteger(formatVersion) || formatVersion !== BACKUP_FORMAT_VERSION) {
        throw backupError(`This backup uses an unsupported backup format version (${String(parsed.backup_format_version)}). No records were changed.`, "unsupported_format");
      }
      if (!(await verifyEnvelopeIntegrity(parsed, cryptoApi))) {
        throw backupError("This backup file failed its integrity check. The file may be damaged. No records were changed.", "integrity_failed");
      }
      if (parsed.encrypted === true) {
        if (!passphrase) {
          throw backupError("Enter the passphrase for this encrypted PLAISIO backup.", "passphrase_required");
        }
        const snapshot = await decryptBackupEnvelope(parsed, passphrase, { cryptoApi, studyVault });
        const validation = validateSnapshotObject(snapshot, backupApi);
        if (!validation.ok) throw validationError(validation);
        return {
          snapshot: validation.snapshot,
          validation,
          encrypted: true,
          legacy: false,
          format: BACKUP_FORMAT,
          created_at: parsed.created_at || "",
          device_id: parsed.device_id || snapshot?.device_id || "",
          backup_id: parsed.backup_id || snapshot?.backup_id || "",
        };
      }
      if (parsed.encrypted !== false) {
        throw backupError("This backup file has an unsupported encryption state. No records were changed.", "invalid_backup");
      }
      const snapshot = snapshotFromPlainEnvelope(parsed);
      const validation = validateSnapshotObject(snapshot, backupApi);
      if (!validation.ok) throw validationError(validation);
      return {
        snapshot: validation.snapshot,
        validation,
        encrypted: false,
        legacy: false,
        format: BACKUP_FORMAT,
        created_at: parsed.created_at || "",
        device_id: parsed.device_id || "",
        backup_id: parsed.backup_id || "",
      };
    }
    const validation = validateSnapshotObject(parsed, backupApi);
    if (!validation.ok) throw validationError(validation);
    return {
      snapshot: validation.snapshot,
      validation,
      encrypted: false,
      legacy: true,
      format: "legacy-json",
      created_at: parsed?.exported_at || "",
      device_id: parsed?.device_id || "",
      backup_id: parsed?.backup_id || "",
    };
  }

  function countBackupRecords(snapshot) {
    return Object.values(snapshot?.stores || {}).reduce(
      (total, records) => total + (Array.isArray(records) ? records.length : 0),
      0,
    );
  }

  function detectCapabilities({ root: candidateRoot = root, offlineDb = null, cryptoApi = null } = {}) {
    const db = offlineDb ?? candidateRoot?.BHFOfflineDB ?? null;
    const secureContext = candidateRoot?.isSecureContext !== false;
    const directoryPicker = typeof candidateRoot?.showDirectoryPicker === "function";
    const persistentDirectory = secureContext && directoryPicker;
    const localSave = Boolean(db && typeof db.exportSnapshot === "function" && typeof db.list === "function");
    const persistentHandleStorage = Boolean(db && typeof db.get === "function" && typeof db.put === "function");
    const encryption = Boolean(getCrypto(cryptoApi)?.subtle);
    const download = Boolean(candidateRoot?.document);
    const share = Boolean(candidateRoot?.navigator?.share);
    return {
      localSave,
      persistentDirectory,
      persistentHandleStorage,
      encryption,
      download,
      share,
      automaticBackup: persistentDirectory && persistentHandleStorage && encryption && localSave,
      manualBackup: localSave && download,
      restricted: !persistentDirectory,
      storage: localSave ? "indexeddb" : "unavailable",
      reason: persistentDirectory
        ? ""
        : (secureContext
          ? "This browser cannot choose a persistent backup folder."
          : "Automatic folder backups require HTTPS."),
    };
  }

  function normalizePermissionError(error) {
    const name = String(error?.name || "");
    if (name === "NotFoundError") {
      return backupError("The backup folder is missing or unavailable. Choose or reconnect the folder.", "missing_destination", error);
    }
    if (name === "NotAllowedError" || name === "SecurityError") {
      return backupError("PLAISIO does not have permission to write to the backup folder. Reconnect the folder to resume automatic backups.", "permission_required", error);
    }
    if (name === "QuotaExceededError") {
      return backupError("The backup folder or browser storage is full. Free some space and try again.", "storage_full", error);
    }
    if (error?.code) return error;
    return backupError(String(error?.message || "Backup failed."), "backup_failed", error);
  }

  async function queryDirectoryPermission(handle, { request = false } = {}) {
    if (!handle) return "missing";
    try {
      if (typeof handle.queryPermission === "function") {
        let state = await handle.queryPermission({ mode: "readwrite" });
        if (state === "granted") return "granted";
        if (state === "prompt" && request && typeof handle.requestPermission === "function") {
          state = await handle.requestPermission({ mode: "readwrite" });
        }
        return state || "prompt";
      }
      if (request && typeof handle.requestPermission === "function") {
        return (await handle.requestPermission({ mode: "readwrite" })) || "prompt";
      }
      return "granted";
    } catch (error) {
      if (error?.name === "NotFoundError") return "missing";
      if (error?.name === "NotAllowedError" || error?.name === "SecurityError") return "denied";
      return "prompt";
    }
  }

  async function listDirectoryFilenames(handle) {
    const names = [];
    if (!handle) return names;
    if (typeof handle.entries === "function") {
      for await (const entry of handle.entries()) {
        const [name] = entry;
        if (typeof name === "string") names.push(name);
      }
      return names;
    }
    if (typeof handle.values === "function") {
      for await (const entry of handle.values()) {
        if (entry?.name) names.push(String(entry.name));
      }
      return names;
    }
    if (typeof handle.keys === "function") {
      for await (const name of handle.keys()) {
        if (typeof name === "string") names.push(name);
      }
    }
    return names;
  }

  async function readFileText(fileHandle) {
    const file = await fileHandle.getFile();
    if (typeof file?.text === "function") return file.text();
    return String(file ?? "");
  }

  async function writeFileHandle(directoryHandle, filename, text) {
    const handle = await directoryHandle.getFileHandle(filename, { create: true });
    const writable = await handle.createWritable();
    try {
      await writable.write(text);
      await writable.close();
    } catch (error) {
      try { await writable.abort?.(); } catch (_abortError) {}
      throw normalizePermissionError(error);
    }
  }

  async function writeVerifiedFile(directoryHandle, filename, text) {
    const tempName = `.${filename}.${Date.now()}.${Math.random().toString(16).slice(2)}.partial`;
    let movedFinal = false;
    let createdFinal = false;
    try {
      let tempHandle = await directoryHandle.getFileHandle(tempName, { create: true });
      await writeFileHandle(directoryHandle, tempName, text);
      tempHandle = await directoryHandle.getFileHandle(tempName, { create: false });
      const tempText = await readFileText(tempHandle);
      if (tempText !== text) {
        throw backupError("The backup file did not match the data that was written.", "write_verification_failed");
      }
      if (typeof tempHandle.move === "function") {
        await tempHandle.move(filename);
        movedFinal = true;
        const finalHandle = await directoryHandle.getFileHandle(filename, { create: false });
        const finalText = await readFileText(finalHandle);
        if (finalText !== text) {
          throw backupError("The saved backup could not be verified.", "write_verification_failed");
        }
      } else {
        createdFinal = true;
        await writeFileHandle(directoryHandle, filename, text);
        const finalHandle = await directoryHandle.getFileHandle(filename, { create: false });
        const finalText = await readFileText(finalHandle);
        if (finalText !== text) {
          throw backupError("The saved backup could not be verified.", "write_verification_failed");
        }
        try { await directoryHandle.removeEntry(tempName); } catch (_removeError) {}
      }
      return { filename, verified: true };
    } catch (error) {
      if (!movedFinal) {
        try { await directoryHandle.removeEntry(tempName); } catch (_removeError) {}
      }
      if (createdFinal || movedFinal) {
        try { await directoryHandle.removeEntry(filename); } catch (_removeError) {}
      }
      throw normalizePermissionError(error);
    }
  }

  async function pruneOwnBackups(directoryHandle, deviceId, maxHistory = MAX_HISTORY, keepFilename = "") {
    let names;
    try {
      names = await listDirectoryFilenames(directoryHandle);
    } catch (_error) {
      return { pruned: [] };
    }
    const own = names
      .filter((name) => isOwnBackupFilename(name, deviceId))
      .sort((left, right) => String(right).localeCompare(String(left)));
    const ordered = keepFilename
      ? [keepFilename, ...own.filter((name) => name !== keepFilename)]
      : own;
    const removeNames = ordered.slice(Math.max(1, Number(maxHistory) || MAX_HISTORY));
    for (const name of removeNames) {
      try { await directoryHandle.removeEntry(name); } catch (_error) {}
    }
    return { pruned: removeNames };
  }

  function defaultState() {
    return {
      pending: false,
      pending_since: "",
      last_success: null,
      last_failure: null,
      last_restore: null,
      failure_count: 0,
      last_attempt_at: "",
      destination_name: "",
      reconnect_required: false,
      encryption_configured: false,
      updated_at: "",
    };
  }

  function normalizeState(raw) {
    const state = { ...defaultState(), ...(raw && typeof raw === "object" ? raw : {}) };
    state.pending = Boolean(state.pending);
    state.reconnect_required = Boolean(state.reconnect_required);
    state.encryption_configured = Boolean(state.encryption_configured);
    state.failure_count = Number.isFinite(Number(state.failure_count)) ? Number(state.failure_count) : 0;
    return state;
  }

  function createBackupManager(options = {}) {
    const candidateRoot = options.root || root || globalThis;
    const storage = options.storage !== undefined ? options.storage : defaultStorage(candidateRoot);
    const offlineDb = options.offlineDb !== undefined ? options.offlineDb : (candidateRoot?.BHFOfflineDB || null);
    const cryptoApi = options.cryptoApi || getCrypto();
    const backupApi = options.backupApi || getBackupApi();
    const studyVault = options.studyVault || getVaultApi();
    const timers = options.timers || {
      setTimeout: (callback, delay) => (candidateRoot?.setTimeout
        ? candidateRoot.setTimeout(callback, delay)
        : setTimeout(callback, delay)),
      clearTimeout: (handle) => (candidateRoot?.clearTimeout
        ? candidateRoot.clearTimeout(handle)
        : clearTimeout(handle)),
    };
    const debounceMs = Number.isFinite(Number(options.debounceMs))
      ? Number(options.debounceMs)
      : DEFAULT_DEBOUNCE_MS;
    const retryDelaysMs = Array.isArray(options.retryDelaysMs)
      ? options.retryDelaysMs
      : DEFAULT_RETRY_DELAYS_MS;
    const maxHistory = Math.max(1, Number(options.maxHistory || MAX_HISTORY));
    const generateId = options.generateId || null;
    const clock = options.now || null;
    let capabilities = detectCapabilities({ root: candidateRoot, offlineDb, cryptoApi });
    let state = defaultState();
    let deviceId = "";
    let directoryHandle = options.directoryHandle || null;
    let writeInProgress = false;
    let activeBackupPromise = null;
    let repeatRequested = false;
    let debounceTimer = null;
    let retryTimer = null;
    let suppressChangeEvents = false;
    let destroyed = false;

    function now() {
      return nowIso(clock);
    }

    function getPassphrase(opts) {
      if (typeof options.promptPassphrase === "function") return options.promptPassphrase(opts);
      if (typeof studyVault?.requestPassphrase === "function") return studyVault.requestPassphrase(opts);
      return Promise.reject(backupError("This browser cannot securely collect a backup passphrase.", "passphrase_unavailable"));
    }

    function downloadText(text, filename, mimeType = "application/json") {
      if (typeof options.downloadText === "function") {
        return options.downloadText(text, filename, mimeType);
      }
      if (typeof studyVault?.downloadText === "function") {
        return studyVault.downloadText(text, filename, mimeType);
      }
      throw backupError("File download is unavailable in this environment.", "download_unavailable");
    }

    function emitEvent(name, detail) {
      if (typeof options.emitEvent === "function") {
        options.emitEvent(name, detail);
        return;
      }
      try {
        candidateRoot?.dispatchEvent?.(new candidateRoot.CustomEvent(name, { detail }));
      } catch (_error) {
        // Optional listeners must never break backup behavior.
      }
    }

    function showStatus(message, kind = "info") {
      if (typeof options.showStatus === "function") {
        options.showStatus(message, kind);
        return;
      }
      try { backupApi?.showBackupStatus?.(message, kind); } catch (_error) {}
    }

    function writeStateToStorage() {
      safeSetItem(storage, STATE_KEY, JSON.stringify(state));
      if (offlineDb && typeof offlineDb.put === "function") {
        return offlineDb.put("vaultSettings", {
          id: STATE_SETTING_ID,
          state: { ...state, device_id: deviceId },
        }).catch(() => undefined);
      }
      return Promise.resolve();
    }

    async function persistState() {
      state.updated_at = now();
      await writeStateToStorage();
    }

    async function loadState() {
      let raw = null;
      const stored = safeGetItem(storage, STATE_KEY);
      if (stored) {
        try { raw = JSON.parse(stored); } catch (_error) { raw = null; }
      }
      if (!raw && offlineDb && typeof offlineDb.get === "function") {
        try {
          const record = await offlineDb.get("vaultSettings", STATE_SETTING_ID);
          raw = record?.state || null;
        } catch (_error) {
          raw = null;
        }
      }
      state = normalizeState(raw);
      deviceId = await ensureDeviceId(storage, { generateId, cryptoApi });
      state.device_id = deviceId;
    }

    async function readVaultKeyRecord() {
      if (!offlineDb || typeof offlineDb.get !== "function") return null;
      try {
        const record = await offlineDb.get("vaultSettings", VAULT_KEY_ID);
        return record?.key && record?.kdf ? record : null;
      } catch (_error) {
        return null;
      }
    }

    async function ensureVaultKey({ allowPrompt = true } = {}) {
      const existing = await readVaultKeyRecord();
      if (existing) {
        state.encryption_configured = true;
        return existing;
      }
      if (!capabilities.encryption) {
        throw backupError("Encrypted backups are not supported in this browser.", "encryption_unavailable");
      }
      if (!allowPrompt) {
        throw backupError("A backup passphrase is needed before automatic backups can run.", "passphrase_required");
      }
      const passphrase = await getPassphrase({ confirmation: true });
      if (!passphrase) {
        throw backupError("Backup passphrase setup was cancelled.", "passphrase_cancelled");
      }
      if (!offlineDb || typeof offlineDb.put !== "function") {
        throw backupError("This browser cannot store the backup key safely.", "key_storage_unavailable");
      }
      const salt = cryptoApi.getRandomValues(new Uint8Array(16));
      const iterations = studyVault?.PBKDF2_ITERATIONS || 310000;
      const kdf = {
        name: "PBKDF2",
        hash: "SHA-256",
        iterations,
        salt: bytesToBase64(salt),
      };
      const key = await studyVault.deriveVaultKey(passphrase, salt, ["encrypt", "decrypt"], iterations, cryptoApi);
      const record = { id: VAULT_KEY_ID, key, kdf, created_at: now() };
      await offlineDb.put("vaultSettings", record);
      state.encryption_configured = true;
      return record;
    }

    async function loadDirectoryHandle() {
      if (directoryHandle) return directoryHandle;
      if (!offlineDb || typeof offlineDb.get !== "function") return null;
      try {
        const record = await offlineDb.get("vaultSettings", DIRECTORY_HANDLE_ID);
        if (record?.handle) {
          directoryHandle = record.handle;
          if (record.name && !state.destination_name) state.destination_name = String(record.name);
          return directoryHandle;
        }
        if (record?.name && !state.destination_name) state.destination_name = String(record.name);
      } catch (_error) {
        return null;
      }
      return directoryHandle;
    }

    async function saveDirectoryHandle(handle) {
      directoryHandle = handle;
      if (!offlineDb || typeof offlineDb.put !== "function") {
        throw backupError("This browser cannot remember the backup folder.", "handle_storage_unavailable");
      }
      await offlineDb.put("vaultSettings", {
        id: DIRECTORY_HANDLE_ID,
        handle,
        name: String(handle?.name || ""),
      });
    }

    async function removeObsoleteCloudSyncSettings() {
      if (!offlineDb || typeof offlineDb.remove !== "function") return;
      for (const id of OBSOLETE_CLOUD_SYNC_SETTING_IDS) {
        try { await offlineDb.remove("vaultSettings", id); } catch (_error) {}
      }
    }

    async function currentSnapshot() {
      if (!offlineDb || typeof offlineDb.exportSnapshot !== "function") {
        throw backupError("Local saved study data is unavailable.", "local_storage_unavailable");
      }
      const dbSnapshot = await offlineDb.exportSnapshot();
      return buildSnapshot({
        dbSnapshot,
        storage,
        now: now(),
        deviceId,
        backupId: randomId("backup", cryptoApi),
      });
    }

    function recordLastBackup(entry) {
      const target = backupApi;
      if (typeof target?.recordLastBackup === "function") {
        try { target.recordLastBackup(entry, storage); } catch (_error) {}
      } else {
        safeSetItem(storage, LAST_BACKUP_KEY, JSON.stringify(entry));
      }
    }

    function automaticAvailable() {
      return Boolean(capabilities.automaticBackup && directoryHandle);
    }

    async function refreshDestinationState() {
      capabilities = detectCapabilities({ root: candidateRoot, offlineDb, cryptoApi });
      await loadDirectoryHandle();
      state.encryption_configured = Boolean(await readVaultKeyRecord());
    }

    async function renderUi() {
      const document = candidateRoot?.document;
      if (!document) return;
      const setText = (selector, value) => {
        document.querySelectorAll(selector).forEach((node) => { node.textContent = value; });
      };
      setText("[data-local-storage-status]", capabilities.localSave
        ? "Saved in this browser on this device"
        : "Local saved data is unavailable in this browser");
      if (capabilities.restricted) {
        setText("[data-backup-destination]", "Not available in this browser");
      } else {
        setText("[data-backup-destination]", state.destination_name || "No backup folder selected");
      }
      let autoState = "off";
      let autoText = "Off: no folder selected";
      if (capabilities.restricted) {
        autoState = "unsupported";
        autoText = "Not available in this browser";
      } else if (!capabilities.encryption) {
        autoState = "unsupported";
        autoText = "Encryption unavailable in this browser";
      } else if (!state.destination_name) {
        autoState = "off";
        autoText = "Off: no folder selected";
      } else if (state.reconnect_required) {
        autoState = "reconnect";
        autoText = "Reconnect needed";
      } else if (state.pending && state.last_failure?.code === "passphrase_required") {
        autoState = "reconnect";
        autoText = "Passphrase needed before automatic backups";
      } else if (state.pending && state.last_failure) {
        autoState = "error";
        autoText = "Retrying after a failed backup";
      } else {
        autoState = "on";
        autoText = "On: changes back up to your folder";
      }
      setText("[data-auto-backup-status]", autoText);
      document.querySelectorAll("[data-auto-backup-status]").forEach((node) => {
        node.dataset.autoBackupState = autoState;
      });
      const explanation = document.querySelector("[data-auto-backup-explanation]");
      if (explanation) {
        if (capabilities.restricted) {
          explanation.hidden = false;
          explanation.textContent = "Automatic external backups are not available in this browser. Your study data still saves on this device. Use Back Up Now to download an encrypted backup file, and Restore from Backup to recover it. The readable JSON option writes an unencrypted file.";
        } else if (!state.destination_name) {
          explanation.hidden = false;
          explanation.textContent = "Choose a folder in iCloud Drive, OneDrive, Google Drive, Dropbox, or on this device. Your operating system syncs the encrypted backup file; PLAISIO does not connect to those services.";
        } else {
          explanation.hidden = true;
          explanation.textContent = "";
        }
      }
      let pendingState = "clean";
      let pendingText = "No pending changes";
      if (state.pending && state.last_failure) {
        pendingState = "error";
        pendingText = `Backup failed: ${state.last_failure.message}`;
      } else if (state.pending) {
        pendingState = "pending";
        pendingText = "Changes pending backup";
      } else if (!state.last_success) {
        pendingState = "empty";
        pendingText = "No backup created yet";
      }
      setText("[data-backup-pending-status]", pendingText);
      document.querySelectorAll("[data-backup-pending-status]").forEach((node) => {
        node.dataset.backupState = pendingState;
      });
      let encryptionText = "Not set (manual backups ask for a passphrase)";
      if (!capabilities.encryption) {
        encryptionText = "Unavailable in this browser";
      } else if (state.encryption_configured) {
        encryptionText = "Encrypted with your backup passphrase";
      } else if (state.destination_name) {
        encryptionText = "Passphrase needed before automatic backups";
      }
      setText("[data-backup-encryption-status]", encryptionText);
      const lastTargets = document.querySelectorAll("[data-last-backup-status]");
      if (lastTargets.length) {
        const info = backupApi?.readLastBackup?.(storage) || state.last_success;
        const text = backupApi?.formatLastBackup?.(info)
          || (info?.at ? `${info.at}${info.records ? ` · ${info.records} records` : ""}` : "No backup created yet on this device");
        lastTargets.forEach((node) => { node.textContent = text; });
      }
      const locationButton = document.querySelector("[data-backup-location]");
      if (locationButton) {
        locationButton.disabled = !capabilities.persistentDirectory;
        if (!capabilities.persistentDirectory) {
          locationButton.title = capabilities.reason || "This browser cannot choose a backup folder.";
        }
      }
      const reconnectButton = document.querySelector("[data-backup-reconnect]");
      if (reconnectButton) {
        reconnectButton.hidden = !state.reconnect_required;
        reconnectButton.disabled = !directoryHandle;
      }
      const nowButton = document.querySelector("[data-backup-now]");
      if (nowButton) nowButton.setAttribute("aria-busy", writeInProgress ? "true" : "false");
      try {
        await backupApi?.refreshBackupSummary?.({ storage });
      } catch (_error) {
        // Summary counts are informational.
      }
    }

    function scheduleDebounced(reason, delay = debounceMs) {
      if (destroyed) return;
      if (debounceTimer !== null) {
        timers.clearTimeout(debounceTimer);
        debounceTimer = null;
      }
      debounceTimer = timers.setTimeout(() => {
        debounceTimer = null;
        void executeScheduledBackup(reason);
      }, Math.max(0, Number(delay) || 0));
    }

    function clearRetryTimer() {
      if (retryTimer !== null) {
        timers.clearTimeout(retryTimer);
        retryTimer = null;
      }
    }

    function scheduleRetry(error) {
      if (destroyed) return;
      if (!automaticAvailable() || !state.pending) return;
      const code = String(error?.code || "");
      if (["permission_required", "missing_destination", "passphrase_required", "passphrase_cancelled", "encryption_unavailable", "no_destination"].includes(code)) {
        return;
      }
      const attempt = Math.max(0, state.failure_count - 1);
      if (attempt >= retryDelaysMs.length) return;
      clearRetryTimer();
      retryTimer = timers.setTimeout(() => {
        retryTimer = null;
        void executeScheduledBackup("retry");
      }, Math.max(0, Number(retryDelaysMs[attempt]) || 0));
    }

    async function recordFailure(error, { manual = false } = {}) {
      const message = error?.message || "Backup failed.";
      const code = error?.code || "backup_failed";
      if (code === "passphrase_cancelled") return;
      state.pending = true;
      if (!state.pending_since) state.pending_since = now();
      state.last_failure = { at: now(), message, code };
      state.last_attempt_at = state.last_failure.at;
      state.failure_count += 1;
      if (["permission_required", "missing_destination"].includes(code)) {
        state.reconnect_required = true;
      }
      await persistState();
      await renderUi();
      emitEvent("bhf:data-backup-failed", { code, message, manual });
    }

    function startBackupExecution(task) {
      if (writeInProgress && activeBackupPromise) {
        repeatRequested = true;
        return Promise.resolve({ ok: false, skipped: true, reason: "busy" });
      }
      writeInProgress = true;
      const run = (async () => {
        try {
          return await task();
        } finally {
          writeInProgress = false;
          if (diagnosticRepeatRequested()) {
            repeatRequested = false;
            if (state.pending && automaticAvailable()) scheduleDebounced("queued-change");
          }
        }
      })();
      activeBackupPromise = run;
      run.catch(() => undefined).finally(() => {
        if (activeBackupPromise === run) activeBackupPromise = null;
      });
      return run;
    }

    function diagnosticRepeatRequested() {
      return repeatRequested;
    }

    async function performBackupExecution({ manual = false, trigger = "manual", format = "encrypted" } = {}) {
      try {
        const snapshot = await currentSnapshot();
        await loadDirectoryHandle();
        if (directoryHandle) {
          let permission = await queryDirectoryPermission(directoryHandle, { request: manual });
          if (permission !== "granted") {
            const message = permission === "denied" || permission === "prompt"
              ? "PLAISIO needs permission to write backups in the selected folder. Reconnect the folder to resume automatic backups."
              : "The backup folder is missing or unavailable. Choose or reconnect the folder.";
            throw backupError(message, permission === "missing" ? "missing_destination" : "permission_required");
          }
          const keyRecord = await ensureVaultKey({ allowPrompt: manual });
          const envelope = await buildEncryptedBackup(snapshot, {
            key: keyRecord.key,
            kdf: keyRecord.kdf,
            cryptoApi,
            studyVault,
          });
          const text = JSON.stringify(envelope, null, 2);
          const filename = backupFilename(deviceId, envelope.created_at, envelope.backup_id);
          await writeVerifiedFile(directoryHandle, filename, text);
          const history = await pruneOwnBackups(directoryHandle, deviceId, maxHistory, filename);
          const records = countBackupRecords(snapshot);
          state.last_success = {
            at: envelope.created_at,
            filename,
            records,
            encrypted: true,
            mode: "directory",
            destination: state.destination_name || directoryHandle.name || "selected folder",
          };
          state.last_failure = null;
          state.failure_count = 0;
          state.pending = false;
          state.pending_since = "";
          state.reconnect_required = false;
          state.encryption_configured = true;
          state.last_attempt_at = now();
          clearRetryTimer();
          await persistState();
          recordLastBackup({
            at: envelope.created_at,
            filename,
            records,
            encrypted: true,
            mode: "directory",
            destination: state.last_success.destination,
          });
          await renderUi();
          emitEvent("bhf:data-backup-completed", {
            filename,
            records,
            encrypted: true,
            destination: state.last_success.destination,
            trigger,
            pruned: history.pruned,
          });
          return {
            ok: true,
            mode: "directory",
            filename,
            records,
            encrypted: true,
            destination: state.last_success.destination,
            trigger,
          };
        }
        if (!manual) {
          return { ok: false, skipped: true, reason: "no_destination" };
        }
        // Manual exports are encrypted with a passphrase by default so Safari,
        // iOS, and other restricted browsers never write readable personal data
        // unless the user explicitly chooses the readable JSON option.
        const readable = String(format || "").toLowerCase() === "plain";
        let envelope;
        let filename;
        if (readable) {
          envelope = await buildPlainBackup(snapshot, { cryptoApi });
          filename = manualBackupFilename(deviceId, envelope.created_at, envelope.backup_id);
        } else {
          if (!capabilities.encryption) {
            throw backupError(
              "This browser cannot encrypt backups. Use the readable JSON export option only if you accept an unencrypted file.",
              "encryption_unavailable",
            );
          }
          const keyRecord = await readVaultKeyRecord();
          if (keyRecord) {
            envelope = await buildEncryptedBackup(snapshot, {
              key: keyRecord.key,
              kdf: keyRecord.kdf,
              cryptoApi,
              studyVault,
            });
          } else {
            const passphrase = await getPassphrase({ confirmation: true });
            if (!passphrase) {
              throw backupError("Backup cancelled. No file was created.", "passphrase_cancelled");
            }
            envelope = await buildEncryptedBackup(snapshot, { passphrase, cryptoApi, studyVault });
          }
          filename = backupFilename(deviceId, envelope.created_at, envelope.backup_id);
        }
        const encrypted = envelope.encrypted === true;
        const text = JSON.stringify(envelope, null, 2);
        downloadText(text, filename, "application/json");
        const records = countBackupRecords(snapshot);
        state.last_success = {
          at: envelope.created_at,
          filename,
          records,
          encrypted,
          mode: "manual-export",
          destination: "",
        };
        state.last_failure = null;
        state.failure_count = 0;
        state.pending = false;
        state.pending_since = "";
        state.last_attempt_at = now();
        clearRetryTimer();
        await persistState();
        recordLastBackup({
          at: envelope.created_at,
          filename,
          records,
          encrypted,
          mode: "manual-export",
        });
        await renderUi();
        emitEvent("bhf:data-backup-completed", {
          filename,
          records,
          encrypted,
          destination: "",
          trigger,
        });
        return {
          ok: true,
          mode: "download",
          filename,
          records,
          encrypted,
          destination: "",
          trigger,
        };
      } catch (error) {
        const normalized = normalizePermissionError(error);
        await recordFailure(normalized, { manual });
        if (!manual) scheduleRetry(normalized);
        throw normalized;
      }
    }

    async function executeScheduledBackup(reason) {
      if (destroyed || !state.pending) return { ok: false, skipped: true, reason: "not-pending" };
      if (!automaticAvailable()) return { ok: false, skipped: true, reason: "automatic-unavailable" };
      if (writeInProgress) {
        repeatRequested = true;
        return { ok: false, skipped: true, reason: "busy" };
      }
      try {
        const result = await startBackupExecution(() => performBackupExecution({ manual: false, trigger: reason }));
        if (result?.skipped && result.reason === "busy") return result;
        return result;
      } catch (_error) {
        // Status and retry state are already recorded. Local study remains usable.
        return { ok: false, error: true };
      }
    }

    async function backUpNow({ trigger = "manual", format = "encrypted" } = {}) {
      if (writeInProgress && activeBackupPromise) {
        try { await activeBackupPromise; } catch (_error) {}
      }
      return startBackupExecution(() => performBackupExecution({ manual: true, trigger, format }));
    }

    async function notifyDataChanged(reason = "change") {
      if (destroyed || suppressChangeEvents) return { ok: false, suppressed: true };
      state.pending = true;
      if (!state.pending_since) state.pending_since = now();
      await persistState();
      await renderUi();
      emitEvent("bhf:data-backup-pending", { reason });
      if (automaticAvailable()) scheduleDebounced(reason);
      return { ok: true, pending: true };
    }

    async function chooseDestination({ promptPassphrase = true } = {}) {
      capabilities = detectCapabilities({ root: candidateRoot, offlineDb, cryptoApi });
      if (!capabilities.persistentDirectory) {
        throw backupError(
          "This browser cannot choose a backup folder automatically. Use Back Up Now to download a backup file.",
          "directory_picker_unavailable",
        );
      }
      let handle;
      try {
        const picker = typeof options.showDirectoryPicker === "function"
          ? options.showDirectoryPicker
          : candidateRoot.showDirectoryPicker.bind(candidateRoot);
        handle = await picker({ mode: "readwrite", id: "plaisio-data-backup" });
      } catch (error) {
        if (error?.name === "AbortError") return null;
        throw normalizePermissionError(error);
      }
      if (!handle) return null;
      const permission = await queryDirectoryPermission(handle, { request: true });
      if (permission !== "granted") {
        throw backupError("PLAISIO needs permission to write backups in that folder.", "permission_required");
      }
      await saveDirectoryHandle(handle);
      state.destination_name = String(handle.name || "Selected folder");
      state.reconnect_required = false;
      state.last_failure = null;
      state.pending = true;
      if (!state.pending_since) state.pending_since = now();
      if (promptPassphrase) {
        await ensureVaultKey({ allowPrompt: true });
      }
      await persistState();
      await renderUi();
      emitEvent("bhf:data-backup-destination-changed", { destination: state.destination_name });
      return handle;
    }

    async function reconnect() {
      await loadDirectoryHandle();
      if (!directoryHandle) {
        throw backupError("Choose a backup folder first.", "no_destination");
      }
      const permission = await queryDirectoryPermission(directoryHandle, { request: true });
      if (permission !== "granted") {
        const error = backupError(
          permission === "missing"
            ? "The backup folder is missing or unavailable. Choose a new folder."
            : "PLAISIO still does not have permission to write to the backup folder.",
          permission === "missing" ? "missing_destination" : "permission_required",
        );
        state.reconnect_required = true;
        await recordFailure(error);
        throw error;
      }
      state.reconnect_required = false;
      state.last_failure = null;
      await persistState();
      await renderUi();
      emitEvent("bhf:data-backup-reconnected", { destination: state.destination_name });
      if (state.pending) {
        scheduleDebounced("reconnect", 0);
      }
      return true;
    }

    async function checkAccessAvailable() {
      if (destroyed || !state.pending || !directoryHandle) return;
      const permission = await queryDirectoryPermission(directoryHandle, { request: false });
      if (permission === "granted") {
        if (state.reconnect_required || state.last_failure?.code === "permission_required") {
          state.reconnect_required = false;
          state.last_failure = null;
          await persistState();
          await renderUi();
        }
        scheduleDebounced("access-available");
      }
    }

    async function createRecoverySnapshot() {
      const snapshot = await currentSnapshot();
      const record = {
        id: RECOVERY_SNAPSHOT_ID,
        created_at: now(),
        reason: "pre-restore",
        snapshot,
      };
      if (offlineDb && typeof offlineDb.put === "function") {
        try {
          await offlineDb.put("vaultSettings", record);
        } catch (error) {
          throw backupError("PLAISIO could not save a recovery snapshot. No records were changed.", "recovery_snapshot_failed", error);
        }
      } else if (typeof options.saveRecoverySnapshot === "function") {
        await options.saveRecoverySnapshot(record);
      } else {
        throw backupError("PLAISIO could not save a recovery snapshot. No records were changed.", "recovery_snapshot_failed");
      }
      return record;
    }

    async function getRecoverySnapshot() {
      if (!offlineDb || typeof offlineDb.get !== "function") return null;
      try {
        const record = await offlineDb.get("vaultSettings", RECOVERY_SNAPSHOT_ID);
        return record?.snapshot ? record : null;
      } catch (_error) {
        return null;
      }
    }

    async function prepareRestore(text) {
      let passphrase = "";
      for (let attempt = 0; attempt < 2; attempt += 1) {
        try {
          return await parseBackupText(text, {
            passphrase,
            cryptoApi,
            backupApi,
            studyVault,
          });
        } catch (error) {
          if (error?.code === "passphrase_required" && attempt === 0) {
            const entered = await getPassphrase({ confirmation: false });
            if (!entered) {
              throw backupError("Restore cancelled. No records were changed.", "restore_cancelled");
            }
            passphrase = entered;
            continue;
          }
          throw error;
        }
      }
      throw backupError("Restore cancelled. No records were changed.", "restore_cancelled");
    }

    async function restoreSnapshotWithSafeguards(snapshot, mode = "merge", { filename = "" } = {}) {
      const Backup = getBackupApi(backupApi);
      if (!Backup || typeof Backup.validateSnapshot !== "function") {
        throw backupError("Backup validation is unavailable. No records were changed.", "validation_unavailable");
      }
      const validation = Backup.validateSnapshot(snapshot);
      if (!validation.ok) throw validationError(validation);
      if (!offlineDb) {
        throw backupError("Backup restore is unavailable on this device. No records were changed.", "local_storage_unavailable");
      }
      const recovery = await createRecoverySnapshot();
      suppressChangeEvents = true;
      let result;
      try {
        result = await Backup.restoreSnapshot(offlineDb, validation.snapshot, mode);
        const preferences = typeof Backup.applyPreferences === "function"
          ? Backup.applyPreferences(storage, validation.snapshot, mode)
          : { applied_count: 0, removed_count: 0, applied_keys: [], removed_keys: [] };
        state.pending = false;
        state.pending_since = "";
        state.last_failure = null;
        state.failure_count = 0;
        state.last_restore = {
          at: now(),
          filename: String(filename || ""),
          mode: mode === "replace" ? "replace" : "merge",
          records: Number(result?.imported_count || 0),
        };
        await persistState();
        await renderUi();
        const output = {
          ...result,
          preferences,
          recovery_snapshot_id: RECOVERY_SNAPSHOT_ID,
          recovery_snapshot_at: recovery.created_at,
        };
        emitEvent("bhf:data-backup-restored", {
          mode: state.last_restore.mode,
          filename: state.last_restore.filename,
          records: state.last_restore.records,
        });
        return output;
      } finally {
        suppressChangeEvents = false;
      }
    }

    async function hasExistingUserData() {
      if (safeGetItem(storage, ONBOARDED_KEY)) return true;
      if (safeGetItem(storage, LAST_BACKUP_KEY)) return true;
      for (const key of TRACKED_STORAGE_KEYS) {
        if (safeGetItem(storage, key) !== null) return true;
      }
      if (offlineDb && typeof offlineDb.list === "function") {
        for (const storeName of [...PERSONAL_STORES, "tombstones"]) {
          try {
            const records = await offlineDb.list(storeName);
            if (Array.isArray(records) && records.length > 0) return true;
          } catch (_error) {
            // An unavailable store is handled by local-storage status.
          }
        }
      }
      if (offlineDb && typeof offlineDb.get === "function") {
        for (const id of ["reader-location", "recent-passages", "reader-tabs"]) {
          try {
            if (await offlineDb.get("metadata", id)) return true;
          } catch (_error) {}
        }
      }
      return false;
    }

    function onboardingDialog() {
      return candidateRoot?.document?.querySelector("[data-data-protection-dialog]") || null;
    }

    function completeOnboarding(value = "complete") {
      safeSetItem(storage, ONBOARDED_KEY, String(value || "complete"));
      const dialog = onboardingDialog();
      if (dialog?.open && typeof dialog.close === "function") dialog.close();
      emitEvent("bhf:data-protection-onboarding-complete", { choice: value });
    }

    function showOnboarding() {
      const dialog = onboardingDialog();
      if (!dialog) return false;
      if (!dialog.open) {
        if (typeof dialog.showModal === "function") dialog.showModal();
        else dialog.setAttribute("open", "");
      }
      const startButton = dialog.querySelector("[data-data-protection-start]");
      startButton?.focus?.();
      return true;
    }

    function storageAvailableForOnboarding() {
      if (!storage || typeof storage.getItem !== "function" || typeof storage.setItem !== "function") return false;
      try {
        const probe = "__bhf_storage_probe__";
        storage.setItem(probe, "1");
        storage.removeItem(probe);
        return true;
      } catch (_error) {
        return false;
      }
    }

    async function maybeShowOnboarding() {
      if (!storageAvailableForOnboarding()) return false;
      if (safeGetItem(storage, ONBOARDED_KEY)) return false;
      if (await hasExistingUserData()) {
        safeSetItem(storage, ONBOARDED_KEY, "existing");
        return false;
      }
      if (candidateRoot?.BHFTestMode === true) return false;
      return showOnboarding();
    }

    async function init() {
      capabilities = detectCapabilities({ root: candidateRoot, offlineDb, cryptoApi });
      await loadState();
      await loadDirectoryHandle();
      state.encryption_configured = Boolean(await readVaultKeyRecord());
      await removeObsoleteCloudSyncSettings();
      await persistState();
      await renderUi();
      if (state.pending && state.destination_name) {
        if (!directoryHandle) {
          state.reconnect_required = true;
          state.last_failure = {
            at: now(),
            message: "The previously selected backup folder is unavailable. Choose or reconnect the folder.",
            code: "missing_destination",
          };
          await persistState();
          await renderUi();
        } else {
          const permission = await queryDirectoryPermission(directoryHandle, { request: false });
          if (permission === "granted") {
            scheduleDebounced("open", 0);
          } else {
            state.reconnect_required = true;
            state.last_failure = {
              at: now(),
              message: "PLAISIO needs permission to write backups in the selected folder. Reconnect the folder to resume automatic backups.",
              code: "permission_required",
            };
            await persistState();
            await renderUi();
          }
        }
      }
      await maybeShowOnboarding();
      return getStatus();
    }

    function getStatus() {
      return {
        capabilities: { ...capabilities },
        state: { ...state, device_id: deviceId },
        device_id: deviceId,
        destination: state.destination_name || "",
        destination_loaded: Boolean(directoryHandle),
        encryption_configured: Boolean(state.encryption_configured),
        automatic_available: automaticAvailable(),
        pending: Boolean(state.pending),
        last_success: state.last_success,
        last_failure: state.last_failure,
        reconnect_required: Boolean(state.reconnect_required),
        write_in_progress: writeInProgress,
      };
    }

    function destroy() {
      destroyed = true;
      if (debounceTimer !== null) timers.clearTimeout(debounceTimer);
      if (retryTimer !== null) timers.clearTimeout(retryTimer);
      debounceTimer = null;
      retryTimer = null;
    }

    return Object.freeze({
      init,
      refresh: async () => {
        await refreshDestinationState();
        await renderUi();
        return getStatus();
      },
      renderUi,
      getStatus,
      currentSnapshot,
      backUpNow,
      notifyDataChanged,
      chooseDestination,
      reconnect,
      checkAccessAvailable,
      prepareRestore,
      restoreSnapshotWithSafeguards,
      createRecoverySnapshot,
      getRecoverySnapshot,
      hasExistingUserData,
      maybeShowOnboarding,
      showOnboarding,
      completeOnboarding,
      destroy,
      _state: () => state,
    });
  }

  function trackedStorageKey(key) {
    return TRACKED_STORAGE_KEYS.has(String(key || ""));
  }

  function patchLocalStorageTracking(candidateRoot) {
    if (localStoragePatched) return;
    const proto = candidateRoot?.Storage?.prototype;
    if (!proto || typeof proto.setItem !== "function") return;
    const originalSetItem = proto.setItem;
    const originalRemoveItem = proto.removeItem;
    const notify = (key) => {
      if (!trackedStorageKey(key)) return;
      try {
        candidateRoot?.dispatchEvent?.(new candidateRoot.CustomEvent("bhf:personal-data-changed", {
          detail: { key: String(key) },
        }));
      } catch (_error) {}
    };
    proto.setItem = function patchedSetItem(key, value) {
      const result = originalSetItem.call(this, key, value);
      notify(key);
      return result;
    };
    proto.removeItem = function patchedRemoveItem(key) {
      const result = originalRemoveItem.call(this, key);
      notify(key);
      return result;
    };
    localStoragePatched = true;
  }

  function showOnboardingStatus(message) {
    const status = root?.document?.querySelector("[data-data-protection-status]");
    if (status) status.textContent = String(message || "");
  }

  function wireManagerUi(manager) {
    const document = root?.document;
    if (!document) return;
    document.querySelector("[data-backup-readable-export]")?.addEventListener("click", async () => {
      try {
        const result = await manager.backUpNow({ trigger: "manual-readable", format: "plain" });
        if (result?.ok) {
          showStatusFor("Readable JSON backup downloaded without encryption. Anyone with this file can read your notes.", "success");
        }
        manager.renderUi();
      } catch (error) {
        showStatusFor(error?.message || "Could not export a readable backup.", "error");
        manager.renderUi();
      }
    });
    document.querySelector("[data-backup-location]")?.addEventListener("click", async () => {
      try {
        const handle = await manager.chooseDestination({ promptPassphrase: true });
        if (!handle) return;
        showStatusFor("Backup folder selected. PLAISIO will back up changes automatically when this browser can write there.", "success");
        manager.renderUi();
      } catch (error) {
        showStatusFor(error?.message || "Could not select a backup folder.", "error");
        manager.renderUi();
      }
    });
    document.querySelector("[data-backup-reconnect]")?.addEventListener("click", async () => {
      try {
        await manager.reconnect();
        showStatusFor("Backup folder access restored. Pending changes will be backed up.", "success");
      } catch (error) {
        showStatusFor(error?.message || "Could not reconnect the backup folder.", "error");
      }
      manager.renderUi();
    });
    const onboarding = document.querySelector("[data-data-protection-dialog]");
    onboarding?.querySelector("[data-data-protection-start]")?.addEventListener("click", async () => {
      showOnboardingStatus("");
      try {
        const handle = await manager.chooseDestination({ promptPassphrase: true });
        if (!handle) return;
        manager.completeOnboarding("start");
        showStatusFor("Backup folder selected. Automatic encrypted backups are available when this browser permits them.", "success");
      } catch (error) {
        showOnboardingStatus(error?.message || "Could not configure a backup folder.");
      }
    });
    onboarding?.querySelector("[data-data-protection-restore]")?.addEventListener("click", () => {
      manager.completeOnboarding("restore");
      const input = document.querySelector("[data-offline-snapshot-file]");
      input?.click();
    });
    onboarding?.querySelector("[data-data-protection-skip]")?.addEventListener("click", () => {
      manager.completeOnboarding("skip");
    });
    onboarding?.querySelector("[data-data-protection-close]")?.addEventListener("click", () => {
      manager.completeOnboarding("dismissed");
    });
    onboarding?.addEventListener("cancel", () => {
      manager.completeOnboarding("dismissed");
    });
  }

  function showStatusFor(message, kind = "info") {
    try {
      if (root?.BHFBackup?.showBackupStatus) {
        root.BHFBackup.showBackupStatus(message, kind);
        return;
      }
    } catch (_error) {}
    const status = root?.document?.querySelector("[data-backup-status]");
    if (status) {
      status.textContent = String(message || "");
      status.dataset.backupState = kind;
    }
  }

  function install(candidateRoot = root) {
    if (installedManager) return installedManager;
    if (!candidateRoot?.document) return null;
    patchLocalStorageTracking(candidateRoot);
    const manager = createBackupManager({
      root: candidateRoot,
      storage: defaultStorage(candidateRoot),
      offlineDb: candidateRoot.BHFOfflineDB || null,
      cryptoApi: candidateRoot.crypto || getCrypto(),
      backupApi: candidateRoot.BHFBackup || getBackupApi(),
      studyVault: candidateRoot.BHFStudyVault || getVaultApi(),
    });
    installedManager = manager;
    wireManagerUi(manager);
    candidateRoot.addEventListener("bhf:personal-data-changed", (event) => {
      void manager.notifyDataChanged(event?.detail?.store || event?.detail?.key || "change");
    });
    candidateRoot.addEventListener("storage", (event) => {
      if (trackedStorageKey(event?.key)) void manager.notifyDataChanged("storage");
    });
    candidateRoot.document.addEventListener("bhf:settings-opened", () => {
      void manager.refresh();
    });
    candidateRoot.document.addEventListener("visibilitychange", () => {
      if (candidateRoot.document.visibilityState === "visible") void manager.checkAccessAvailable();
    });
    candidateRoot.addEventListener("focus", () => { void manager.checkAccessAvailable(); });
    candidateRoot.addEventListener("online", () => { void manager.checkAccessAvailable(); });
    manager.init().catch(() => undefined);
    return manager;
  }

  function requireManager() {
    const manager = installedManager || install(root);
    if (!manager) throw backupError("Data and backup are unavailable in this environment.", "manager_unavailable");
    return manager;
  }

  return Object.freeze({
    APP_ID,
    BACKUP_FORMAT,
    BACKUP_FORMAT_VERSION,
    BACKUP_SCHEMA_VERSION,
    BACKUP_EXTENSION,
    LEGACY_VAULT_FORMAT,
    MAX_HISTORY,
    DEFAULT_DEBOUNCE_MS,
    DEFAULT_RETRY_DELAYS_MS,
    STATE_KEY,
    DEVICE_ID_KEY,
    ONBOARDED_KEY,
    RECOVERY_SNAPSHOT_ID,
    DIRECTORY_HANDLE_ID,
    VAULT_KEY_ID,
    LAST_BACKUP_KEY,
    PERSONAL_STORES,
    PORTABLE_STORES,
    PREFERENCE_KEYS,
    READING_PROGRESS_KEYS,
    OBSOLETE_CLOUD_SYNC_SETTING_IDS,
    stableStringify,
    sha256Base64,
    ensureDeviceId,
    deviceShortId,
    backupFilename,
    manualBackupFilename,
    isOwnBackupFilename,
    collectPreferenceObject,
    buildSnapshot,
    createIntegrity,
    verifyEnvelopeIntegrity,
    buildPlainBackup,
    buildEncryptedBackup,
    decryptBackupEnvelope,
    parseBackupText,
    countBackupRecords,
    detectCapabilities,
    queryDirectoryPermission,
    writeVerifiedFile,
    pruneOwnBackups,
    createBackupManager,
    patchLocalStorageTracking,
    install,
    getManager: () => installedManager,
    currentSnapshot: () => requireManager().currentSnapshot(),
    backUpNow: (options = {}) => requireManager().backUpNow(options),
    prepareRestore: (text) => requireManager().prepareRestore(text),
    restoreSnapshotWithSafeguards: (snapshot, mode, options) => (
      requireManager().restoreSnapshotWithSafeguards(snapshot, mode, options)
    ),
    chooseDestination: (options) => requireManager().chooseDestination(options),
    reconnect: () => requireManager().reconnect(),
    getStatus: () => requireManager().getStatus(),
    showOnboarding: () => requireManager().showOnboarding(),
    notifyDataChanged: (reason) => requireManager().notifyDataChanged(reason),
  });
});
