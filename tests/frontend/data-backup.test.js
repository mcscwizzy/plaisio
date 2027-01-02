const test = require("node:test");
const assert = require("node:assert/strict");

const backup = require("../../bhf_web/static/backup-restore.js");
const vault = require("../../bhf_web/static/study-vault.js");
const dataBackup = require("../../bhf_web/static/data-backup.js");

const PASS = "correct horse battery staple";
const FAST_VAULT = Object.freeze({ ...vault, PBKDF2_ITERATIONS: 100000 });

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

function createStorage(initial = {}) {
  const values = new Map(Object.entries(initial));
  return {
    values,
    getItem(key) { return values.has(key) ? values.get(key) : null; },
    setItem(key, value) { values.set(key, String(value)); },
    removeItem(key) { values.delete(key); },
  };
}

function createOfflineDb({ stores = {}, vaultSettings = {} } = {}) {
  const storeNames = ["notes", "highlights", "savedStudies", "mapStudies", "mutationQueue", "tombstones"];
  const data = {};
  for (const name of storeNames) data[name] = clone(stores[name] || []);
  const settings = new Map(Object.entries(vaultSettings));
  const restoreCalls = [];
  return {
    data,
    settings,
    restoreCalls,
    async exportSnapshot() {
      return {
        app: "bhf-bible-reader",
        schema_version: 2,
        db_name: "bhf-offline",
        db_version: 10,
        exported_at: "2027-01-01T10:00:00.000Z",
        stores: clone(data),
      };
    },
    async list(name) {
      if (storeNames.includes(name)) return clone(data[name]);
      return [];
    },
    async get(store, id) {
      if (store === "vaultSettings") return settings.has(id) ? settings.get(id) : null;
      return null;
    },
    async put(store, value) {
      if (store === "vaultSettings") {
        settings.set(value.id, value);
        return;
      }
      if (storeNames.includes(store)) {
        const list = data[store];
        const index = list.findIndex((record) => record.id === value.id);
        if (index >= 0) list[index] = clone(value);
        else list.push(clone(value));
      }
    },
    async remove(store, id) {
      if (store === "vaultSettings") {
        settings.delete(id);
        return;
      }
      if (storeNames.includes(store)) {
        data[store] = data[store].filter((record) => record.id !== id);
      }
    },
    async mergeSnapshot(snapshot) {
      restoreCalls.push(["merge", snapshot]);
      return {
        imported_count: dataBackup.countBackupRecords(snapshot),
        stores: {},
        conflicts: [],
      };
    },
    async replaceSnapshot(snapshot) {
      restoreCalls.push(["replace", snapshot]);
      return {
        imported_count: dataBackup.countBackupRecords(snapshot),
        stores: {},
        mode: "replace",
      };
    },
  };
}

function createFakeFileHandle(directory, name) {
  return {
    name,
    async getFile() {
      let text = directory.files.get(name)?.text ?? "";
      if (directory.corruptRead && directory.corruptRead(name)) {
        text = `${text}corrupted`;
      }
      return { text: async () => text };
    },
    async createWritable() {
      let buffer = "";
      return {
        async write(value) {
          if (directory.failWrite && directory.failWrite(name, "write")) {
            throw Object.assign(new Error("write interrupted"), { name: "NoModificationAllowedError" });
          }
          buffer += String(value);
        },
        async close() {
          if (directory.delayCloseMs) {
            await new Promise((resolve) => setTimeout(resolve, directory.delayCloseMs));
          }
          if (directory.failWrite && directory.failWrite(name, "close")) {
            throw Object.assign(new Error("close interrupted"), { name: "NoModificationAllowedError" });
          }
          directory.files.set(name, { text: buffer });
        },
        async abort() {},
      };
    },
    async move(nextName) {
      const record = directory.files.get(name);
      directory.files.delete(name);
      directory.files.set(nextName, record || { text: "" });
    },
  };
}

function createFakeDirectory({ name = "PLAISIO Backups", permission = "granted" } = {}) {
  const files = new Map();
  let active = 0;
  let maxActive = 0;
  const directory = {
    name,
    files,
    permission,
    failWrite: null,
    corruptRead: null,
    delayCloseMs: 0,
    get maxConcurrentWrites() { return maxActive; },
    async queryPermission() { return directory.permission; },
    async requestPermission() {
      if (directory.permission === "prompt") directory.permission = "granted";
      return directory.permission;
    },
    async getFileHandle(fileName, { create = false } = {}) {
      if (!files.has(fileName)) {
        if (!create) {
          throw Object.assign(new Error(`missing ${fileName}`), { name: "NotFoundError" });
        }
        files.set(fileName, { text: "" });
      }
      const handle = createFakeFileHandle(directory, fileName);
      const originalCreateWritable = handle.createWritable;
      handle.createWritable = async () => {
        active += 1;
        maxActive = Math.max(maxActive, active);
        const writable = await originalCreateWritable();
        const originalClose = writable.close;
        writable.close = async () => {
          try { return await originalClose(); } finally { active -= 1; }
        };
        return writable;
      };
      return handle;
    },
    async removeEntry(fileName) {
      if (!files.has(fileName)) {
        throw Object.assign(new Error(`missing ${fileName}`), { name: "NotFoundError" });
      }
      files.delete(fileName);
    },
    async *entries() {
      for (const fileName of [...files.keys()]) {
        yield [fileName, { name: fileName, kind: "file" }];
      }
    },
  };
  return directory;
}

function createFakeTimers() {
  let now = 0;
  let sequence = 0;
  const tasks = new Map();
  return {
    setTimeout(callback, delay = 0) {
      const id = ++sequence;
      tasks.set(id, { id, at: now + Math.max(0, Number(delay) || 0), callback });
      return id;
    },
    clearTimeout(id) { tasks.delete(id); },
    pending() { return tasks.size; },
    async advance(ms) {
      now += Math.max(0, Number(ms) || 0);
      for (let guard = 0; guard < 25; guard += 1) {
        const due = [...tasks.values()]
          .filter((task) => task.at <= now)
          .sort((left, right) => left.at - right.at || left.id - right.id);
        if (!due.length) break;
        for (const task of due) {
          tasks.delete(task.id);
          task.callback();
        }
        await flushMicrotasks();
      }
    },
  };
}

async function flushMicrotasks() {
  for (let index = 0; index < 12; index += 1) {
    await Promise.resolve();
  }
}

async function waitFor(check, timeoutMs = 3000) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    if (await check()) return;
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
  throw new Error("Timed out waiting for condition");
}

function createRoot({ directory = null, restricted = false, existingUser = false } = {}) {
  const root = {
    isSecureContext: true,
    document: {
      querySelector() { return null; },
      querySelectorAll() { return []; },
    },
  };
  if (!restricted) {
    root.showDirectoryPicker = async () => directory;
  }
  return root;
}

function createManager({
  directory = null,
  restricted = false,
  offlineDb = createOfflineDb(),
  storage = createStorage(),
  timers = createFakeTimers(),
  passphrase = PASS,
  promptCalls = [],
  downloads = [],
  debounceMs = 1000,
  retryDelaysMs = [500, 1000],
  maxHistory = 5,
  root = null,
} = {}) {
  let clock = Date.parse("2027-01-01T10:00:00.000Z");
  const now = () => new Date((clock += 1000));
  const manager = dataBackup.createBackupManager({
    root: root || createRoot({ directory, restricted }),
    storage,
    offlineDb,
    cryptoApi: globalThis.crypto,
    backupApi: backup,
    studyVault: FAST_VAULT,
    timers,
    now,
    debounceMs,
    retryDelaysMs,
    maxHistory,
    promptPassphrase: async (options) => {
      promptCalls.push(options);
      return passphrase;
    },
    downloadText: (text, filename, mime) => { downloads.push({ text, filename, mime }); },
    showStatus: () => {},
  });
  return { manager, offlineDb, storage, timers, downloads, promptCalls, root: root || createRoot({ directory, restricted }) };
}

function seededDbSnapshot() {
  return {
    app: "bhf-bible-reader",
    schema_version: 2,
    db_name: "bhf-offline",
    db_version: 10,
    exported_at: "2027-01-01T10:00:00.000Z",
    stores: {
      notes: [{ id: "note-1", body: "Synthetic note", updated_at: "2027-01-01T09:00:00.000Z" }],
      highlights: [{ id: "highlight-1", selected_text: "Word", updated_at: "2027-01-01T09:01:00.000Z" }],
      savedStudies: [{ id: "study-1", title: "John 1:1", updated_at: "2027-01-01T09:02:00.000Z" }],
      mapStudies: [{ id: "map-1", updated_at: "2027-01-01T09:03:00.000Z" }],
      mutationQueue: [{ id: "mutation-1", method: "POST", url: "/api/notes" }],
      tombstones: [{ id: "notes:note-old", store: "notes", record_id: "note-old", deleted_at: "2027-01-01T08:00:00.000Z" }],
    },
  };
}

test("backup serialization includes version metadata, integrity, preferences, and reading progress", async () => {
  const storage = createStorage({
    "bhf-theme": "dark",
    "bhf-reader-appearance": "{\"fontSize\":20}",
    "bhf-reader-location": "{\"book\":\"John\",\"chapter\":1}",
    "bhf-recent-passages": "[{\"book\":\"John\",\"chapter\":1}]",
  });
  const db = createOfflineDb({ stores: seededDbSnapshot().stores });
  const snapshot = dataBackup.buildSnapshot({
    dbSnapshot: await db.exportSnapshot(),
    storage,
    now: "2027-01-01T12:00:00.000Z",
    deviceId: "device-0123456789abcdef",
    backupId: "backup-abcdef0123456789",
  });
  assert.equal(snapshot.schema_version, 3);
  assert.equal(snapshot.app, "bhf-bible-reader");
  assert.equal(snapshot.device_id, "device-0123456789abcdef");
  assert.equal(snapshot.backup_id, "backup-abcdef0123456789");
  assert.equal(snapshot.stores.notes.length, 1);
  assert.equal(snapshot.preferences["bhf-theme"], "dark");
  assert.deepEqual(Object.keys(snapshot.reading_progress).sort(), ["bhf-reader-location", "bhf-recent-passages"]);
  assert.equal(Object.hasOwn(snapshot.stores, "translations"), false);
  assert.equal(Object.hasOwn(snapshot.stores, "vaultSettings"), false);

  const envelope = await dataBackup.buildPlainBackup(snapshot, { cryptoApi: globalThis.crypto });
  assert.equal(envelope.format, "plaisio-backup");
  assert.equal(envelope.backup_format_version, 1);
  assert.equal(envelope.encrypted, false);
  assert.equal(envelope.created_at, "2027-01-01T12:00:00.000Z");
  assert.equal(envelope.integrity.algorithm, "SHA-256");
  assert.equal(await dataBackup.verifyEnvelopeIntegrity(envelope), true);

  const tampered = clone(envelope);
  tampered.stores.notes[0].body = "Tampered";
  assert.equal(await dataBackup.verifyEnvelopeIntegrity(tampered), false);
  await assert.rejects(
    dataBackup.parseBackupText(JSON.stringify(tampered)),
    /integrity check/,
  );

  const parsed = await dataBackup.parseBackupText(JSON.stringify(envelope));
  assert.equal(parsed.snapshot.schema_version, 3);
  assert.equal(parsed.snapshot.preferences["bhf-theme"], "dark");
  assert.equal(parsed.snapshot.reading_progress["bhf-reader-location"], "{\"book\":\"John\",\"chapter\":1}");
});

test("schema migrations keep v1 and v2 backups compatible and restore preferences safely", async () => {
  const summary = backup.summarizeSnapshot({
    schema_version: 3,
    stores: seededDbSnapshot().stores,
    preferences: { "bhf-theme": "dark" },
    reading_progress: { "bhf-reader-location": "{}" },
  });
  assert.equal(summary.notes, 1);
  assert.equal(summary.preferences, 1);
  assert.equal(summary.readingProgress, 1);

  const legacyV1 = {
    app: "bhf-bible-reader",
    schema_version: 1,
    stores: { notes: [{ id: "legacy-note", body: "Old backup", updated_at: "2026-12-01T00:00:00.000Z" }] },
  };
  const legacyV2 = {
    app: "bhf-bible-reader",
    schema_version: 2,
    stores: seededDbSnapshot().stores,
  };
  for (const legacy of [legacyV1, legacyV2]) {
    const parsed = await dataBackup.parseBackupText(JSON.stringify(legacy));
    assert.equal(parsed.legacy, true);
    assert.equal(parsed.snapshot.schema_version, legacy.schema_version);
  }

  const storage = createStorage({ "bhf-theme": "light", "bhf-reader-mode": "reader" });
  const mergeResult = backup.applyPreferences(storage, {
    preferences: { "bhf-theme": "dark" },
    reading_progress: {},
  }, "merge");
  assert.equal(mergeResult.applied_count, 1);
  assert.equal(storage.getItem("bhf-theme"), "dark");
  assert.equal(storage.getItem("bhf-reader-mode"), "reader");

  const replaceResult = backup.applyPreferences(storage, {
    preferences: { "bhf-theme": "sepia" },
    reading_progress: {},
  }, "replace");
  assert.equal(storage.getItem("bhf-theme"), "sepia");
  assert.equal(storage.getItem("bhf-reader-mode"), null);
  assert.equal(replaceResult.removed_count, 1);

  const legacyStorage = createStorage({ "bhf-theme": "light" });
  const legacyApply = backup.applyPreferences(legacyStorage, legacyV1, "replace");
  assert.equal(legacyApply.applied_count, 0);
  assert.equal(legacyStorage.getItem("bhf-theme"), "light");

  const schema3 = dataBackup.buildSnapshot({
    dbSnapshot: seededDbSnapshot(),
    storage: createStorage(),
    now: "2027-01-01T12:00:00.000Z",
    deviceId: "device-0123456789abcdef",
    backupId: "backup-abcdef0123456789",
  });
  assert.equal(backup.validateSnapshot(schema3).ok, true);
  assert.match(
    backup.validateSnapshot({ ...schema3, preferences: { "__proto__": "bad", "unknown-key": "x" } }).errors.join(" "),
    /unsupported preferences entry/,
  );
  assert.match(
    backup.validateSnapshot({ ...schema3, preferences: { "bhf-theme": 123 } }).errors.join(" "),
    /not valid/,
  );
});

test("encryption round trip recovers on another device with only the passphrase", async () => {
  const snapshot = dataBackup.buildSnapshot({
    dbSnapshot: seededDbSnapshot(),
    storage: createStorage({ "bhf-theme": "dark" }),
    now: "2027-01-01T12:00:00.000Z",
    deviceId: "device-device-one-111111",
    backupId: "backup-1111222233334444",
  });
  const envelope = await dataBackup.buildEncryptedBackup(snapshot, {
    passphrase: PASS,
    cryptoApi: globalThis.crypto,
    studyVault: FAST_VAULT,
  });
  assert.equal(envelope.encrypted, true);
  assert.equal(JSON.stringify(envelope).includes("Synthetic note"), false);
  assert.equal(await dataBackup.verifyEnvelopeIntegrity(envelope), true);

  const parsed = await dataBackup.parseBackupText(JSON.stringify(envelope), {
    passphrase: PASS,
    cryptoApi: globalThis.crypto,
    studyVault: FAST_VAULT,
  });
  assert.equal(parsed.encrypted, true);
  assert.equal(parsed.device_id, "device-device-one-111111");
  assert.equal(parsed.snapshot.stores.notes[0].body, "Synthetic note");
  assert.equal(parsed.snapshot.preferences["bhf-theme"], "dark");

  await assert.rejects(
    dataBackup.parseBackupText(JSON.stringify(envelope), {
      passphrase: "wrong passphrase!!",
      cryptoApi: globalThis.crypto,
      studyVault: FAST_VAULT,
    }),
    /could not open that vault/,
  );
  await assert.rejects(
    dataBackup.parseBackupText(JSON.stringify(envelope), {
      cryptoApi: globalThis.crypto,
      studyVault: FAST_VAULT,
    }),
    (error) => error.code === "passphrase_required",
  );

  const legacyVault = await vault.encryptSnapshot(seededDbSnapshot(), PASS, {
    iterations: 100000,
    cryptoApi: globalThis.crypto,
  });
  const legacyParsed = await dataBackup.parseBackupText(JSON.stringify(legacyVault), {
    passphrase: PASS,
    cryptoApi: globalThis.crypto,
    studyVault: FAST_VAULT,
  });
  assert.equal(legacyParsed.legacy, true);
  assert.equal(legacyParsed.encrypted, true);
  assert.equal(legacyParsed.snapshot.stores.notes[0].id, "note-1");
});

test("restore validation rejects corrupted, incomplete, unsupported, and malicious backups before writes", async () => {
  const valid = dataBackup.buildSnapshot({
    dbSnapshot: seededDbSnapshot(),
    storage: createStorage(),
    now: "2027-01-01T12:00:00.000Z",
    deviceId: "device-0123456789abcdef",
    backupId: "backup-abcdef0123456789",
  });
  const envelope = await dataBackup.buildPlainBackup(valid, { cryptoApi: globalThis.crypto });

  const cases = [
    ["{not json", /not valid JSON/],
    [JSON.stringify({ ...envelope, backup_format_version: 99 }), /unsupported backup format version/],
    [JSON.stringify({ app: "bhf-bible-reader", schema_version: 99, stores: valid.stores }), /unsupported schema version/],
    [JSON.stringify({ app: "other-app", stores: {} }), /not a PLAISIO backup/],
  ];
  for (const [text, pattern] of cases) {
    await assert.rejects(dataBackup.parseBackupText(text), pattern);
  }

  const duplicate = clone(envelope);
  duplicate.stores.notes = [
    { id: "note-1", body: "First" },
    { id: "note-1", body: "Second" },
  ];
  const duplicateIntegrity = await dataBackup.createIntegrity(duplicate, globalThis.crypto);
  duplicate.integrity = duplicateIntegrity;
  await assert.rejects(
    dataBackup.parseBackupText(JSON.stringify(duplicate)),
    /duplicate record ID "note-1"/,
  );

  const malicious = clone(envelope);
  malicious.preferences = JSON.parse("{\"__proto__\":\"bad\",\"bhf-theme\":\"dark\"}");
  malicious.integrity = await dataBackup.createIntegrity(malicious, globalThis.crypto);
  await assert.rejects(
    dataBackup.parseBackupText(JSON.stringify(malicious)),
    /unsupported preferences entry/,
  );
});

test("backup manager writes encrypted versioned files, verifies writes, prunes only its own history, and isolates devices", async () => {
  const directory = createFakeDirectory();
  const offlineDb = createOfflineDb({ stores: seededDbSnapshot().stores });
  const storage = createStorage();
  const env = createManager({ directory, offlineDb, storage, maxHistory: 3 });
  await env.manager.init();
  await env.manager.chooseDestination({ promptPassphrase: true });
  const first = await env.manager.backUpNow({ trigger: "test" });
  const second = await env.manager.backUpNow({ trigger: "test" });
  const third = await env.manager.backUpNow({ trigger: "test" });
  const fourth = await env.manager.backUpNow({ trigger: "test" });
  assert.equal(first.mode, "directory");
  assert.equal(first.encrypted, true);
  assert.notEqual(first.filename, second.filename);
  assert.notEqual(second.filename, third.filename);
  assert.equal(directory.files.size, 3, "rolling history must be bounded");
  assert.equal(directory.files.has(first.filename), false);
  assert.equal(directory.files.has(fourth.filename), true);

  const otherDeviceFile = "plaisio-backup-device-other-999999-20270101T100000Z-other123.bhfbackup";
  directory.files.set(otherDeviceFile, { text: "other device backup" });
  await env.manager.backUpNow({ trigger: "test" });
  assert.equal(directory.files.has(otherDeviceFile), true, "another device's backup must never be pruned");
  assert.equal(directory.files.size, 4);

  const savedText = directory.files.get(directory.files.has(fourth.filename)
    ? directory.files.has(env.manager.getStatus().state.last_success.filename)
      ? env.manager.getStatus().state.last_success.filename
      : fourth.filename
    : [...directory.files.keys()].find((name) => name.startsWith("plaisio-backup-") && name !== otherDeviceFile));
  const parsed = await dataBackup.parseBackupText(savedText.text, {
    passphrase: PASS,
    cryptoApi: globalThis.crypto,
    studyVault: FAST_VAULT,
  });
  assert.equal(parsed.snapshot.stores.notes[0].body, "Synthetic note");
  assert.equal(parsed.snapshot.preferences["bhf-theme"], undefined);

  const secondDeviceDir = createFakeDirectory();
  const secondStorage = createStorage({ [dataBackup.DEVICE_ID_KEY]: "device-device-two-222222" });
  const secondOfflineDb = createOfflineDb({ stores: seededDbSnapshot().stores });
  const secondEnv = createManager({
    directory: secondDeviceDir,
    offlineDb: secondOfflineDb,
    storage: secondStorage,
  });
  await secondEnv.manager.init();
  await secondEnv.manager.chooseDestination({ promptPassphrase: true });
  const secondResult = await secondEnv.manager.backUpNow({ trigger: "test" });
  assert.notEqual(secondResult.filename, fourth.filename);
  assert.equal(dataBackup.isOwnBackupFilename(secondResult.filename, "device-device-two-222222"), true);
  assert.equal(dataBackup.isOwnBackupFilename(secondResult.filename, env.manager.getStatus().device_id), false);
});

test("automatic scheduling debounces changes, survives restart with pending state, and avoids concurrent writes", async () => {
  const directory = createFakeDirectory();
  const offlineDb = createOfflineDb({ stores: seededDbSnapshot().stores });
  const storage = createStorage();
  const timers = createFakeTimers();
  const env = createManager({ directory, offlineDb, storage, timers, debounceMs: 1500 });
  await env.manager.init();
  await env.manager.chooseDestination({ promptPassphrase: true });
  await env.manager.backUpNow({ trigger: "initial" });
  const initialFiles = directory.files.size;
  assert.equal(initialFiles, 1);

  await env.manager.notifyDataChanged("note");
  await env.manager.notifyDataChanged("highlight");
  await env.manager.notifyDataChanged("saved-study");
  assert.equal(directory.files.size, initialFiles, "debounced changes must not write immediately");
  await timers.advance(1499);
  await flushMicrotasks();
  assert.equal(directory.files.size, initialFiles, "debounce window has not elapsed");
  await timers.advance(1);
  await waitFor(() => directory.files.size === initialFiles + 1);
  assert.equal(env.manager.getStatus().pending, false);

  // Pending state persists across application restarts.
  await env.manager.notifyDataChanged("restart-pending");
  assert.equal(env.manager.getStatus().pending, true);
  const restartedTimers = createFakeTimers();
  const restarted = createManager({
    directory,
    offlineDb,
    storage,
    timers: restartedTimers,
    debounceMs: 0,
  });
  await restarted.manager.init();
  assert.equal(restarted.manager.getStatus().pending, true);
  await restartedTimers.advance(0);
  await waitFor(() => directory.files.size === initialFiles + 2);
  assert.equal(restarted.manager.getStatus().pending, false);

  // Concurrent writes are serialized and interrupted changes schedule one later write.
  directory.delayCloseMs = 40;
  await restarted.manager.notifyDataChanged("slow-write");
  const firstWrite = restarted.manager.backUpNow({ trigger: "manual-one" });
  const secondWrite = restarted.manager.backUpNow({ trigger: "manual-two" });
  await Promise.all([firstWrite, secondWrite]);
  assert.equal(directory.maxConcurrentWrites, 1);
  assert.ok(directory.files.size >= 4);
});

test("permission changes and missing destinations trigger a reconnect workflow without claiming success", async () => {
  const directory = createFakeDirectory({ permission: "prompt" });
  const offlineDb = createOfflineDb({ stores: seededDbSnapshot().stores });
  const storage = createStorage();
  const timers = createFakeTimers();
  const env = createManager({ directory, offlineDb, storage, timers, debounceMs: 100 });
  await env.manager.init();
  await env.manager.chooseDestination({ promptPassphrase: true });
  // chooseDestination requests permission; reset to prompt for automatic behavior.
  directory.permission = "prompt";
  await env.manager.notifyDataChanged("permission-change");
  await timers.advance(100);
  await waitFor(() => env.manager.getStatus().reconnect_required === true);
  assert.equal(directory.files.size, 0);
  assert.equal(env.manager.getStatus().pending, true);
  assert.equal(env.manager.getStatus().last_failure.code, "permission_required");
  assert.equal(env.manager.getStatus().last_success, null);

  directory.permission = "prompt";
  await env.manager.reconnect();
  await timers.advance(0);
  await waitFor(() => directory.files.size === 1);
  assert.equal(env.manager.getStatus().reconnect_required, false);
  assert.equal(env.manager.getStatus().pending, false);

  // Missing destination is reported and never treated as a successful write.
  directory.permission = "granted";
  const originalGetFileHandle = directory.getFileHandle.bind(directory);
  directory.getFileHandle = async () => {
    throw Object.assign(new Error("folder removed"), { name: "NotFoundError" });
  };
  await env.manager.notifyDataChanged("missing-folder");
  await env.manager.backUpNow({ trigger: "manual" }).catch((error) => {
    assert.equal(error.code, "missing_destination");
  });
  assert.equal(env.manager.getStatus().reconnect_required, true);
  directory.getFileHandle = originalGetFileHandle;
});

test("interrupted writes and verification failures preserve previous backups and pending state", async () => {
  const directory = createFakeDirectory();
  const offlineDb = createOfflineDb({ stores: seededDbSnapshot().stores });
  const storage = createStorage();
  const env = createManager({ directory, offlineDb, storage });
  await env.manager.init();
  await env.manager.chooseDestination({ promptPassphrase: true });
  const good = await env.manager.backUpNow({ trigger: "good" });
  const goodText = directory.files.get(good.filename).text;
  const lastSuccessBefore = clone(env.manager.getStatus().last_success);

  directory.failWrite = (name, phase) => phase === "close" && name.includes(".partial");
  await env.manager.notifyDataChanged("interrupted");
  await assert.rejects(env.manager.backUpNow({ trigger: "interrupted" }));
  assert.equal(directory.files.get(good.filename).text, goodText, "previous valid backup must remain intact");
  assert.equal(env.manager.getStatus().pending, true);
  assert.equal(env.manager.getStatus().last_success.filename, lastSuccessBefore.filename);
  assert.match(env.manager.getStatus().last_failure.message, /Backup failed|interrupted|wrote|wrote/i);

  directory.failWrite = null;
  directory.corruptRead = (name) => name.includes(".partial");
  await assert.rejects(
    env.manager.backUpNow({ trigger: "verify-failure" }),
    (error) => error.code === "write_verification_failed",
  );
  assert.equal(env.manager.getStatus().pending, true);
  assert.equal(env.manager.getStatus().last_success.filename, lastSuccessBefore.filename);
  assert.equal([...directory.files.keys()].some((name) => name.endsWith(".partial")), false, "temporary files must be removed");
  assert.equal([...directory.files.keys()].filter((name) => name.endsWith(".bhfbackup")).length, 1, "failed verification must not leave a corrupt final file");

  directory.corruptRead = null;
  const recovered = await env.manager.backUpNow({ trigger: "recovered" });
  assert.equal(recovered.ok, true);
  assert.equal(env.manager.getStatus().pending, false);
  assert.equal(env.manager.getStatus().last_failure, null);
});

test("manual backup works without directory access and local study data remains available", async () => {
  const offlineDb = createOfflineDb({ stores: seededDbSnapshot().stores });
  const storage = createStorage({ "bhf-theme": "dark" });
  const downloads = [];
  const env = createManager({ restricted: true, offlineDb, storage, downloads });
  await env.manager.init();
  const caps = env.manager.getStatus().capabilities;
  assert.equal(caps.restricted, true);
  assert.equal(caps.persistentDirectory, false);
  assert.equal(caps.manualBackup, true);

  await env.manager.notifyDataChanged("offline-change");
  assert.equal(env.manager.getStatus().pending, true);
  assert.equal(downloads.length, 0, "restricted environments must not claim automatic external backups");

  // Manual exports are encrypted by default so restricted browsers never write
  // readable personal data without an explicit choice.
  const result = await env.manager.backUpNow({ trigger: "manual" });
  assert.equal(result.mode, "download");
  assert.equal(result.encrypted, true);
  assert.equal(downloads.length, 1);
  assert.equal(downloads[0].filename.endsWith(".bhfbackup"), true);
  assert.equal(downloads[0].text.includes("Synthetic note"), false, "manual export must not expose readable data");
  const downloaded = JSON.parse(downloads[0].text);
  assert.equal(downloaded.format, "plaisio-backup");
  assert.equal(downloaded.encrypted, true);
  assert.equal(downloaded.schema_version, 3);
  assert.equal(await dataBackup.verifyEnvelopeIntegrity(downloaded), true);
  assert.equal(env.promptCalls.length >= 1, true);
  assert.equal(env.manager.getStatus().pending, false);
  assert.equal(offlineDb.data.notes.length, 1, "backup activity must not alter local study data");

  const parsed = await env.manager.prepareRestore(downloads[0].text);
  assert.equal(parsed.encrypted, true);
  assert.equal(parsed.snapshot.stores.notes[0].body, "Synthetic note");
  assert.equal(parsed.snapshot.preferences["bhf-theme"], "dark");

  // Readable JSON remains an explicit, unencrypted option.
  const readable = await env.manager.backUpNow({ trigger: "manual-readable", format: "plain" });
  assert.equal(readable.mode, "download");
  assert.equal(readable.encrypted, false);
  assert.equal(downloads.length, 2);
  assert.equal(downloads[1].filename.endsWith(".json"), true);
  const readableEnvelope = JSON.parse(downloads[1].text);
  assert.equal(readableEnvelope.encrypted, false);
  assert.equal(readableEnvelope.stores.notes[0].body, "Synthetic note");
  assert.equal(await dataBackup.verifyEnvelopeIntegrity(readableEnvelope), true);
  const readableParsed = await env.manager.prepareRestore(downloads[1].text);
  assert.equal(readableParsed.encrypted, false);
  assert.equal(readableParsed.snapshot.stores.notes[0].body, "Synthetic note");
});

test("manual encrypted export stops when the passphrase prompt is cancelled", async () => {
  const offlineDb = createOfflineDb({ stores: seededDbSnapshot().stores });
  const downloads = [];
  const env = createManager({ restricted: true, offlineDb, storage: createStorage(), downloads, passphrase: null });
  await env.manager.init();
  await assert.rejects(
    env.manager.backUpNow({ trigger: "manual" }),
    (error) => error.code === "passphrase_cancelled",
  );
  assert.equal(downloads.length, 0, "cancelling must not download a readable backup");
  assert.equal(offlineDb.data.notes.length, 1);
});

test("browser capability detection is based on runtime APIs and honest fallbacks", () => {
  const db = createOfflineDb();
  const restricted = dataBackup.detectCapabilities({
    root: { isSecureContext: true, document: {} },
    offlineDb: db,
    cryptoApi: globalThis.crypto,
  });
  assert.equal(restricted.persistentDirectory, false);
  assert.equal(restricted.restricted, true);
  assert.equal(restricted.automaticBackup, false);
  assert.equal(restricted.manualBackup, true);

  const full = dataBackup.detectCapabilities({
    root: { isSecureContext: true, showDirectoryPicker: () => {}, document: {} },
    offlineDb: db,
    cryptoApi: globalThis.crypto,
  });
  assert.equal(full.persistentDirectory, true);
  assert.equal(full.automaticBackup, true);
  assert.equal(full.restricted, false);

  const insecure = dataBackup.detectCapabilities({
    root: { isSecureContext: false, showDirectoryPicker: () => {}, document: {} },
    offlineDb: db,
    cryptoApi: globalThis.crypto,
  });
  assert.equal(insecure.persistentDirectory, false);
  assert.match(insecure.reason, /HTTPS/);

  const noCrypto = dataBackup.detectCapabilities({
    root: { isSecureContext: true, showDirectoryPicker: () => {}, document: {} },
    offlineDb: db,
    cryptoApi: { subtle: null },
  });
  assert.equal(noCrypto.encryption, false);
  assert.equal(noCrypto.automaticBackup, false);
});

test("restore safeguards validate first, save a recovery snapshot, apply preferences, and reject corrupted files without writes", async () => {
  const directory = createFakeDirectory();
  const offlineDb = createOfflineDb({
    stores: seededDbSnapshot().stores,
    vaultSettings: {
      "study-vault-settings": { id: "study-vault-settings", value: { encrypted: true } },
      "study-vault-device-key": { id: "study-vault-device-key", cryptoKey: {} },
    },
  });
  const storage = createStorage({ "bhf-theme": "dark", "bhf-reader-mode": "reader" });
  const env = createManager({ directory, offlineDb, storage });
  await env.manager.init();
  assert.equal(offlineDb.settings.has("study-vault-settings"), false, "obsolete cloud sync tokens must be removed");
  assert.equal(offlineDb.settings.has("study-vault-device-key"), false);

  const incoming = dataBackup.buildSnapshot({
    dbSnapshot: {
      ...seededDbSnapshot(),
      stores: {
        ...seededDbSnapshot().stores,
        notes: [{ id: "restored-note", body: "Restored note", updated_at: "2027-01-01T12:00:00.000Z" }],
      },
    },
    storage: createStorage({ "bhf-theme": "sepia" }),
    now: "2027-01-01T12:30:00.000Z",
    deviceId: "device-other-device-333333",
    backupId: "backup-5555666677778888",
  });
  const envelope = await dataBackup.buildEncryptedBackup(incoming, {
    passphrase: PASS,
    cryptoApi: globalThis.crypto,
    studyVault: FAST_VAULT,
  });
  const text = JSON.stringify(envelope);

  // Corrupted backup is rejected before recovery or restore writes.
  const corrupted = clone(envelope);
  corrupted.cipher.ciphertext = `${corrupted.cipher.ciphertext.slice(0, -4)}AAAA`;
  await assert.rejects(
    env.manager.prepareRestore(JSON.stringify(corrupted)),
    /integrity check|could not open that vault/,
  );
  assert.equal(offlineDb.restoreCalls.length, 0);

  const prepared = await env.manager.prepareRestore(text);
  assert.equal(prepared.snapshot.stores.notes[0].id, "restored-note");
  assert.equal(env.promptCalls.length >= 1, true);

  const result = await env.manager.restoreSnapshotWithSafeguards(
    prepared.snapshot,
    "merge",
    { filename: "plaisio-backup-test.bhfbackup" },
  );
  assert.equal(result.imported_count >= 5, true);
  assert.equal(offlineDb.restoreCalls.length, 1);
  assert.equal(offlineDb.restoreCalls[0][0], "merge");
  const recovery = await env.manager.getRecoverySnapshot();
  assert.ok(recovery, "recovery snapshot must be saved before restore");
  assert.equal(recovery.snapshot.stores.notes[0].id, "note-1");
  assert.equal(storage.getItem("bhf-theme"), "sepia");
  assert.equal(env.manager.getStatus().pending, false);

  const badSnapshot = clone(prepared.snapshot);
  badSnapshot.stores.notes = [{ id: "bad-note", body: 123 }];
  await assert.rejects(
    env.manager.restoreSnapshotWithSafeguards(badSnapshot, "replace"),
    /No records were changed/,
  );
  assert.equal(offlineDb.restoreCalls.length, 1, "invalid restore must not reach the database");
  assert.equal(storage.getItem("bhf-theme"), "sepia");
});

test("first-time onboarding is optional, skips existing users, and marks completion", async () => {
  const dialog = {
    open: false,
    shown: 0,
    closed: 0,
    showModal() { this.open = true; this.shown += 1; },
    close() { this.open = false; this.closed += 1; },
    querySelector(selector) {
      if (selector === "[data-data-protection-start]") return { focus() {} };
      return null;
    },
  };
  const document = {
    querySelector(selector) {
      if (selector === "[data-data-protection-dialog]") return dialog;
      return null;
    },
    querySelectorAll() { return []; },
  };
  const newRoot = {
    isSecureContext: true,
    document,
    CustomEvent: class CustomEvent { constructor(type, init) { this.type = type; this.detail = init?.detail; } },
    dispatchEvent() {},
  };
  const newUser = createManager({
    offlineDb: createOfflineDb(),
    storage: createStorage(),
    root: newRoot,
  });
  await newUser.manager.init();
  assert.equal(dialog.shown, 1, "new users see the optional personal data protection setup");
  newUser.manager.completeOnboarding("skip");
  assert.equal(dialog.closed, 1);
  assert.equal(newUser.storage.getItem(dataBackup.ONBOARDED_KEY), "skip");

  const existingRoot = {
    isSecureContext: true,
    document: {
      querySelector(selector) { return selector === "[data-data-protection-dialog]" ? dialog : null; },
      querySelectorAll() { return []; },
    },
    CustomEvent: class CustomEvent { constructor(type, init) { this.type = type; this.detail = init?.detail; } },
    dispatchEvent() {},
  };
  const existingUser = createManager({
    offlineDb: createOfflineDb({ stores: seededDbSnapshot().stores }),
    storage: createStorage(),
    root: existingRoot,
  });
  const previousShown = dialog.shown;
  await existingUser.manager.init();
  assert.equal(dialog.shown, previousShown, "existing users must not get forced onboarding");
  assert.equal(existingUser.storage.getItem(dataBackup.ONBOARDED_KEY), "existing");
  assert.equal(await existingUser.manager.hasExistingUserData(), true);
});
