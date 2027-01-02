const test = require("node:test");
const assert = require("node:assert/strict");

const backup = require("../../bhf_web/static/backup-restore.js");

function fakeStorage() {
  const values = new Map();
  return {
    getItem(key) { return values.has(key) ? values.get(key) : null; },
    setItem(key, value) { values.set(key, String(value)); },
  };
}

function validSnapshot(overrides = {}) {
  return {
    app: "bhf-bible-reader",
    schema_version: 2,
    db_name: "bhf-offline",
    db_version: 10,
    exported_at: "2026-12-31T12:00:00.000Z",
    stores: {
      notes: [
        { id: "note-1", body: "Plain note", updated_at: "2026-12-31T10:00:00.000Z" },
        { id: "note-2", body: "Highlight — What passage stands out?\n\nExplain — Context.", updated_at: "2026-12-31T11:00:00.000Z" },
      ],
      highlights: [{ id: "highlight-1", selected_text: "Word", updated_at: "2026-12-31T10:30:00.000Z" }],
      savedStudies: [{ id: "saved-1", title: "John 1:1", updated_at: "2026-12-31T10:40:00.000Z" }],
      mapStudies: [{ id: "map-1", updated_at: "2026-12-31T09:00:00.000Z" }],
      mutationQueue: [{ id: "mutation-1", method: "POST", url: "/api/notes" }],
      metadata: [],
      tombstones: [],
    },
    ...overrides,
  };
}

test("valid schema 2 backup is accepted", () => {
  const result = backup.validateSnapshot(validSnapshot());
  assert.equal(result.ok, true);
  assert.deepEqual(result.errors, []);
  assert.equal(result.schemaVersion, 2);
  assert.ok(result.snapshot);
});

test("legacy schema 1 and schema-less backups stay compatible", () => {
  const legacy = validSnapshot();
  legacy.schema_version = 1;
  const result = backup.validateSnapshot(legacy);
  assert.equal(result.ok, true);
  assert.equal(result.schemaVersion, 1);
  delete legacy.schema_version;
  const schemaLess = backup.validateSnapshot(legacy);
  assert.equal(schemaLess.ok, true);
  assert.equal(schemaLess.schemaVersion, 1);
});

test("invalid backups are rejected with clear reasons", () => {
  assert.equal(backup.validateSnapshot(null).ok, false);
  assert.equal(backup.validateSnapshot([]).ok, false);
  assert.match(backup.validateSnapshot({stores: {}}).errors.join(" "), /not a PLAISIO backup/);
  assert.match(backup.validateSnapshot({app: "other-app", stores: {}}).errors.join(" "), /not a PLAISIO backup/);
  assert.match(backup.validateSnapshot({app: "bhf-bible-reader", schema_version: 99, stores: {}}).errors.join(" "), /unsupported schema version/);
  assert.match(backup.validateSnapshot({app: "bhf-bible-reader", stores: []}).errors.join(" "), /missing its personal study contents/);
  assert.match(backup.validateSnapshot(validSnapshot({stores: {notes: "bad"}})).errors.join(" "), /not a list of records/);
  assert.match(backup.validateSnapshot(validSnapshot({stores: {notes: [{body: "missing id"}]}})).errors.join(" "), /invalid record/);
  assert.match(backup.parseBackupText("{not json").errors.join(" "), /not valid JSON/);
});

test("empty and incomplete stores are rejected before any destructive operation", () => {
  const schema2Empty = validSnapshot();
  schema2Empty.stores = {};
  const emptyResult = backup.validateSnapshot(schema2Empty);
  assert.equal(emptyResult.ok, false);
  assert.match(emptyResult.errors.join(" "), /no personal study stores/i);
  assert.match(emptyResult.errors.join(" "), /incomplete: missing Notes/);

  const schema1Empty = validSnapshot();
  schema1Empty.schema_version = 1;
  schema1Empty.stores = {};
  const legacyEmpty = backup.validateSnapshot(schema1Empty);
  assert.equal(legacyEmpty.ok, false);
  assert.match(legacyEmpty.errors.join(" "), /no personal study stores/i);

  const incomplete = validSnapshot();
  delete incomplete.stores.savedStudies;
  const incompleteResult = backup.validateSnapshot(incomplete);
  assert.equal(incompleteResult.ok, false);
  assert.match(incompleteResult.errors.join(" "), /incomplete: missing Saved Passages/);

  const metadataOnly = validSnapshot();
  metadataOnly.schema_version = 1;
  metadataOnly.stores = {metadata: [{id: "pack:study", payload: {pack_id: "study"}}]};
  const metadataResult = backup.validateSnapshot(metadataOnly);
  assert.equal(metadataResult.ok, false);
  assert.match(metadataResult.errors.join(" "), /no personal study stores/i);

  const unknownStore = validSnapshot();
  unknownStore.stores.unknown = [];
  const unknownResult = backup.validateSnapshot(unknownStore);
  assert.equal(unknownResult.ok, false);
  assert.match(unknownResult.errors.join(" "), /unsupported store: unknown/);
});

test("legacy schema 1 backups may omit stores while keeping present data valid", () => {
  const legacy = validSnapshot();
  legacy.schema_version = 1;
  legacy.stores = {
    notes: legacy.stores.notes,
    metadata: [{id: "pack:study", payload: {pack_id: "study"}}],
  };
  const result = backup.validateSnapshot(legacy);
  assert.equal(result.ok, true);
  assert.equal(result.schemaVersion, 1);
  const summary = backup.summarizeSnapshot(legacy);
  assert.equal(summary.notes, 2);
  assert.equal(summary.highlights, 0);
  assert.equal(summary.tombstones, 0);
  assert.equal(summary.metadata, 1);
  assert.equal(summary.records, 2);
});

test("record IDs must be non-empty strings and unique within each store", () => {
  for (const badId of [null, "", "   ", " note-1", "note-1 ", 123, {}, "bad\nid"]) {
    const snapshot = validSnapshot();
    snapshot.stores.notes = [{id: badId, body: "Note"}];
    const result = backup.validateSnapshot(snapshot);
    assert.equal(result.ok, false, `expected invalid id ${JSON.stringify(badId)}`);
    assert.match(result.errors.join(" "), /invalid record ID/i);
  }
  const duplicate = validSnapshot();
  duplicate.stores.notes = [
    {id: "note-1", body: "First"},
    {id: "note-1", body: "Second"},
  ];
  const duplicateResult = backup.validateSnapshot(duplicate);
  assert.equal(duplicateResult.ok, false);
  assert.match(duplicateResult.errors.join(" "), /duplicate record ID "note-1" in Notes/);

  const sameAcrossStores = validSnapshot();
  sameAcrossStores.stores.highlights = [{id: "note-1", selected_text: "Word"}];
  assert.equal(backup.validateSnapshot(sameAcrossStores).ok, true);
});

test("required record fields and tombstone structure are validated", () => {
  const cases = [
    ["notes", {id: "note-1"}, /missing required body text/i],
    ["highlights", {id: "highlight-1"}, /missing required selected text/i],
    ["savedStudies", {id: "saved-1"}, /missing a required title/i],
    ["mutationQueue", {id: "mutation-1", url: "/api/maps/study"}, /missing a required method/i],
    ["mutationQueue", {id: "mutation-1", method: "POST"}, /missing a required URL/i],
    ["tombstones", {id: "note-1", store: "notes", record_id: "note-1"}, /not a valid deletion marker/i],
    ["tombstones", {id: "tomb-1", store: "notes", record_id: "note-1"}, /not a valid deletion marker/i],
    ["tombstones", {id: "notes:note-1", store: "tombstones", record_id: "note-1"}, /not a valid deletion marker/i],
    ["tombstones", {id: "notes:note-1", store: "notes"}, /not a valid deletion marker/i],
  ];
  for (const [store, record, pattern] of cases) {
    const snapshot = validSnapshot();
    snapshot.stores[store] = [record];
    const result = backup.validateSnapshot(snapshot);
    assert.equal(result.ok, false, `${store} record should be rejected`);
    assert.match(result.errors.join(" "), pattern);
  }
  const validTombstone = validSnapshot();
  validTombstone.stores.tombstones = [{
    id: "notes:note-1",
    store: "notes",
    record_id: "note-1",
    deleted_at: "2026-12-31T10:00:00.000Z",
  }];
  assert.equal(backup.validateSnapshot(validTombstone).ok, true);
});

test("backup summary counts personal records and HEAR journals", () => {
  const summary = backup.summarizeSnapshot(validSnapshot());
  assert.equal(summary.notes, 2);
  assert.equal(summary.highlights, 1);
  assert.equal(summary.savedStudies, 1);
  assert.equal(summary.mapStudies, 1);
  assert.equal(summary.hearJournals, 1);
  assert.equal(summary.mutationQueue, 1);
  assert.equal(summary.personalRecords, 5);
  assert.equal(summary.records, 6);
  assert.equal(backup.isHearJournalRecord({body: "Highlight — What passage stands out?"}), true);
  assert.equal(backup.isHearJournalRecord({body: "Plain note"}), false);
});

test("last successful backup is stored locally and formatted for display", () => {
  const storage = fakeStorage();
  assert.equal(backup.readLastBackup(storage), null);
  assert.match(backup.formatLastBackup(null), /No backup created yet/);
  const entry = backup.recordLastBackup({
    at: "2026-12-31T12:00:00.000Z",
    filename: "bhf-offline-snapshot-2026-12-31.json",
    records: 5,
    mode: "backup",
  }, storage);
  assert.equal(entry.records, 5);
  const stored = backup.readLastBackup(storage);
  assert.equal(stored.at, "2026-12-31T12:00:00.000Z");
  assert.equal(stored.records, 5);
  assert.match(backup.formatLastBackup(stored), /5 records/);
  assert.match(
    backup.formatLastBackup({ ...stored, mode: "directory", destination: "PLAISIO Backups" }),
    /saved to PLAISIO Backups/,
  );
  assert.match(
    backup.formatLastBackup({ ...stored, mode: "manual-export", encrypted: true }),
    /encrypted backup file downloaded/,
  );
  assert.match(
    backup.formatLastBackup({ ...stored, mode: "manual-export", encrypted: false }),
    /readable JSON file downloaded/,
  );
  storage.setItem(backup.LAST_BACKUP_KEY, "{broken");
  assert.equal(backup.readLastBackup(storage), null);
});

test("restore mode routes merge to mergeSnapshot and replace to replaceSnapshot", async () => {
  const calls = [];
  const fakeDb = {
    async mergeSnapshot(snapshot) {
      calls.push(["merge", snapshot]);
      return {imported_count: 2, stores: {notes: 2}};
    },
    async replaceSnapshot(snapshot) {
      calls.push(["replace", snapshot]);
      return {imported_count: 1, stores: {notes: 1}, mode: "replace"};
    },
  };
  const snapshot = validSnapshot();
  const merged = await backup.restoreSnapshot(fakeDb, snapshot, "merge");
  assert.equal(merged.imported_count, 2);
  const replaced = await backup.restoreSnapshot(fakeDb, snapshot, "replace");
  assert.equal(replaced.mode, "replace");
  assert.deepEqual(calls.map(([mode]) => mode), ["merge", "replace"]);
  assert.equal(calls[0][1], snapshot);
  await assert.rejects(
    backup.restoreSnapshot(fakeDb, {app: "other-app", stores: {}}, "merge"),
    /not a PLAISIO backup.*No records were changed/,
  );
  assert.equal(calls.length, 2);

  const legacy = validSnapshot();
  legacy.schema_version = 1;
  legacy.stores = {notes: legacy.stores.notes};
  await backup.restoreSnapshot(fakeDb, legacy, "merge");
  assert.equal(calls.length, 3);
  assert.equal(calls[2][0], "merge");
});

test("restore rejects replace mode when the device has no replacement support", async () => {
  const fakeDb = {
    async mergeSnapshot() { return {imported_count: 0}; },
  };
  await assert.rejects(
    backup.restoreSnapshot(fakeDb, validSnapshot(), "replace"),
    /Replace restore is unavailable/,
  );
});
