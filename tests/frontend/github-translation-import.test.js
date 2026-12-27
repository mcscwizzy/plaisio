const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const rootDir = path.resolve(__dirname, "../..");
const helper = require(path.join(rootDir, "bhf_web/static/github-translation-import.js"));
const catalog = JSON.parse(
  fs.readFileSync(
    path.join(rootDir, "bhf_web/static/data/translations/github-english-translations.json"),
    "utf8",
  ),
);
const catalogSource = fs.readFileSync(
  path.join(rootDir, "bhf_web/static/data/translations/github-english-translations.json"),
  "utf8",
);
const htmxSource = fs.readFileSync(path.join(rootDir, "bhf_web/static/htmx-lite.js"), "utf8");
const indexTemplate = fs.readFileSync(path.join(rootDir, "bhf_web/templates/index.html"), "utf8");
const serviceWorkerSource = fs.readFileSync(path.join(rootDir, "bhf_web/static/sw.js"), "utf8");

const REVISION = "61622da8959f66266a977e50effd9534e9093384";
const EXPECTED_FILES = [
  "EnglishASVBible.xml",
  "EnglishAmplifiedBible.xml",
  "EnglishAmplifiedClassicBible.xml",
  "EnglishBereanBible.xml",
  "EnglishCSBBible.xml",
  "EnglishDarbyBible.xml",
  "EnglishEASYBible.xml",
  "EnglishERVBible.xml",
  "EnglishESVBible.xml",
  "EnglishGNTBible.xml",
  "EnglishGWBible.xml",
  "EnglishHCSBBible.xml",
  "EnglishKJBible.xml",
  "EnglishLSBBible.xml",
  "EnglishMEVBible.xml",
  "EnglishNASBBible.xml",
  "EnglishNASUBible.xml",
  "EnglishNETBible.xml",
  "EnglishNIRVBible.xml",
  "EnglishNIVBible.xml",
  "EnglishNKJBible.xml",
  "EnglishNLTBible.xml",
  "EnglishNRSVBible.xml",
  "EnglishPassionBible.xml",
  "EnglishRSVBible.xml",
  "EnglishTLBible.xml",
  "EnglishTyndale1537Bible.xml",
  "EnglishYLTBible.xml",
];

test("GitHub translation catalog contains metadata only for the audited English sources", () => {
  assert.equal(catalog.schema_version, 1);
  assert.equal(catalog.repository.url, helper.REPOSITORY_URL);
  assert.equal(catalog.repository.source_revision, REVISION);
  assert.equal(catalog.repository.license_file_present, false);
  assert.equal(catalog.translations.length, 28);
  assert.deepEqual(
    catalog.translations.map((entry) => entry.xml_filename).sort(),
    EXPECTED_FILES.slice().sort(),
  );
  assert.equal(/\<verse\b/i.test(catalogSource), false, "catalog must not contain Bible verse text");
  assert.equal(/\<bible\b/i.test(catalogSource), false, "catalog must not contain Bible XML");
  for (const entry of catalog.translations) {
    for (const field of [
      "id",
      "abbreviation",
      "name",
      "language",
      "language_code",
      "repository_url",
      "xml_url",
      "source_revision",
      "copyright",
      "import_eligibility",
      "eligibility_reason",
    ]) {
      assert.ok(Object.prototype.hasOwnProperty.call(entry, field), `${entry.id} missing ${field}`);
    }
    assert.equal(entry.language_code, "en");
    assert.equal(entry.third_party, true);
    assert.equal(entry.source, "github");
    assert.equal(entry.repository_url, helper.REPOSITORY_URL);
    assert.equal(entry.source_revision, REVISION);
    assert.equal(
      entry.xml_url,
      `https://raw.githubusercontent.com/Beblia/Holy-Bible-XML-Format/${REVISION}/${entry.xml_filename}`,
    );
    assert.equal(entry.source_page_url.startsWith(`${helper.REPOSITORY_URL}/blob/${REVISION}/`), true);
    assert.ok(["eligible", "unverified"].includes(entry.import_eligibility));
  }
});

test("catalog disclaimer, lawful-use confirmation, footer, and third-party label stay exact", () => {
  assert.equal(
    catalog.disclaimer,
    "PLAISIO supports XML imports but does not endorse, host, distribute, or provide support for third-party translation resources; users are responsible for obtaining translations lawfully.",
  );
  assert.equal(
    catalog.lawful_use_confirmation,
    "I confirm that I have the right to use the translation I import on this device.",
  );
  assert.equal(catalog.footer, "Imported translations are stored on this device only.");
  assert.equal(catalog.third_party_label, "Source: GitHub · Third-party resource");
  assert.equal(catalog.disclaimer, helper.DISCLAIMER);
  assert.equal(catalog.lawful_use_confirmation, helper.LAWFUL_USE_CONFIRMATION);
  assert.equal(catalog.footer, helper.DEVICE_ONLY_FOOTER);
  assert.equal(catalog.third_party_label, helper.THIRD_PARTY_SOURCE_LABEL);
});

test("catalog retains public-domain verification metadata for every source", () => {
  const eligible = catalog.translations
    .filter((entry) => entry.import_eligibility === "eligible")
    .map((entry) => entry.id)
    .sort();
  assert.deepEqual(eligible, ["asv", "bsb", "darby", "kjv", "tyn", "ylt"]);
  for (const entry of catalog.translations.filter((item) => item.import_eligibility === "eligible")) {
    assert.match(entry.copyright, /public domain/i);
    assert.ok(entry.expected_book_count > 0);
    assert.ok(entry.expected_minimum_verse_count > 0);
  }
  for (const id of ["csb", "esv", "niv", "nasb", "lsb", "nlt", "nkjv", "nrsv", "tpt"]) {
    const entry = catalog.translations.find((item) => item.id === id);
    assert.equal(entry.import_eligibility, "unverified", id);
    assert.ok(entry.eligibility_reason);
  }
  assert.ok(helper.validateCatalog(catalog));
});

test("search filters translations by abbreviation, name, and edition", () => {
  const entries = catalog.translations;
  assert.equal(helper.filterCatalog(entries, "").length, entries.length);
  assert.deepEqual(helper.filterCatalog(entries, "csb").map((entry) => entry.id).sort(), ["csb", "hcsb"]);
  assert.deepEqual(helper.filterCatalog(entries, "ESV").map((entry) => entry.id), ["esv"]);
  assert.deepEqual(helper.filterCatalog(entries, "standard version").map((entry) => entry.id).sort(), [
    "asv",
    "esv",
    "nrsv",
    "rsv",
  ]);
  assert.deepEqual(helper.filterCatalog(entries, "1537").map((entry) => entry.id), ["tyn"]);
  assert.deepEqual(helper.filterCatalog(entries, "no such translation"), []);
});

test("entry state offers Import for every uninstalled source and keeps verification metadata", () => {
  const bsb = catalog.translations.find((entry) => entry.id === "bsb");
  const csb = catalog.translations.find((entry) => entry.id === "csb");
  const asv = catalog.translations.find((entry) => entry.id === "asv");

  assert.deepEqual(helper.entryState(bsb, new Set(["asv", "kjv"])), {
    id: "bsb",
    installed: false,
    eligible: true,
    canImport: true,
    statusLabel: "Import",
  });
  const csbState = helper.entryState(csb, new Set());
  assert.equal(csbState.eligible, false);
  assert.equal(csbState.canImport, true);
  assert.equal(csbState.statusLabel, "Import");
  assert.equal(helper.entryState(csb, new Set(["csb"])).installed, true);
  assert.equal(helper.entryState(csb, new Set(["csb"])).canImport, false);
  assert.equal(helper.entryState(bsb, new Set(["bsb"])).installed, true);
  assert.equal(helper.entryState(bsb, new Set(["bsb"])).canImport, false);
  assert.equal(helper.entryState(asv, ["asv", "kjv"]).installed, true);
  for (const entry of catalog.translations) {
    if (["asv", "kjv"].includes(entry.id)) {
      continue;
    }
    assert.equal(helper.entryState(entry, ["asv", "kjv"]).canImport, true, entry.id);
  }
});

test("catalog validation rejects duplicate ids, unsafe URLs, and unpinned revisions", () => {
  assert.throws(() => helper.validateCatalog(null), /invalid/i);
  const duplicate = JSON.parse(JSON.stringify(catalog));
  duplicate.translations.push({ ...duplicate.translations[0] });
  assert.throws(() => helper.validateCatalog(duplicate), /duplicate/i);

  const unsafe = JSON.parse(JSON.stringify(catalog));
  unsafe.translations[0].xml_url = "javascript:alert(1)";
  assert.throws(() => helper.validateCatalog(unsafe), /unsafe/i);

  const unpinned = JSON.parse(JSON.stringify(catalog));
  unpinned.translations[0].source_revision = "master";
  assert.throws(() => helper.validateCatalog(unpinned), /revision/i);

  const invalidEligibility = JSON.parse(JSON.stringify(catalog));
  invalidEligibility.translations[0].import_eligibility = "maybe";
  assert.throws(() => helper.validateCatalog(invalidEligibility), /eligibility/i);
});

test("catalog validation enforces the approved repository, pinned revision, and expected filename", () => {
  const mutate = (change) => {
    const copy = JSON.parse(JSON.stringify(catalog));
    const entry = copy.translations.find((item) => item.id === "bsb");
    change(entry);
    return copy;
  };
  assert.ok(helper.validateCatalog(catalog));
  for (const entry of catalog.translations) {
    assert.equal(entry.xml_filename, helper.APPROVED_SOURCE_FILES[entry.id]);
  }
  assert.throws(
    () => helper.validateCatalog(mutate((entry) => { entry.repository_url = "https://github.com/Other/Repo"; })),
    /repository/i,
  );
  assert.throws(
    () => helper.validateCatalog(mutate((entry) => { entry.repository_url = "http://github.com/Beblia/Holy-Bible-XML-Format"; })),
    /repository/i,
  );
  assert.throws(
    () => helper.validateCatalog(mutate((entry) => { entry.source_revision = "a".repeat(40); })),
    /revision/i,
  );
  assert.throws(
    () => helper.validateCatalog(mutate((entry) => { entry.xml_filename = "EnglishDarbyBible.xml"; })),
    /filename/i,
  );
  assert.throws(
    () => helper.validateCatalog(mutate((entry) => { entry.id = "unknown"; })),
    /approved source/i,
  );
  assert.throws(
    () => helper.validateCatalog(mutate((entry) => { entry.xml_url = entry.xml_url.replace("raw.githubusercontent.com", "evil.example.com"); })),
    /source URL/i,
  );
  assert.throws(
    () => helper.validateCatalog(mutate((entry) => { entry.xml_url = entry.xml_url.replace("EnglishBereanBible.xml", "EnglishDarbyBible.xml"); })),
    /source URL/i,
  );
  assert.throws(
    () => helper.validateCatalog(mutate((entry) => { entry.xml_url = `${entry.xml_url}?raw=1`; })),
    /source URL/i,
  );
  assert.throws(
    () => helper.validateCatalog(mutate((entry) => { entry.xml_url = entry.xml_url.replace("/Beblia/Holy-Bible-XML-Format/", "/Other/Repo/"); })),
    /source URL/i,
  );
  assert.throws(
    () => helper.validateCatalog(mutate((entry) => { entry.source_page_url = "https://github.com/Other/Repo/blob/main/EnglishBereanBible.xml"; })),
    /source page/i,
  );
});

test("download helpers describe progress, limits, rate limits, and network failures", () => {
  assert.equal(helper.formatBytes(512), "512 B");
  assert.equal(helper.formatBytes(2048), "2.0 KB");
  assert.match(helper.downloadProgressText(524288, 1048576), /50% \(512\.0 KB of 1\.0 MB\)/);
  assert.match(helper.downloadProgressText(1024, 0), /Downloading XML/);
  assert.equal(helper.contentLength("1234"), 1234);
  assert.equal(helper.contentLength(""), 0);
  assert.match(helper.tooLargeMessage(), /import limit/);
  assert.equal(helper.isTooLargeError(new Error(helper.tooLargeMessage())), true);
  assert.match(helper.httpStatusMessage(429), /rate limiting/i);
  assert.match(helper.httpStatusMessage(404), /not available/i);
  assert.match(helper.httpStatusMessage(503), /trouble/i);
  assert.match(helper.networkErrorMessage({name: "TypeError"}), /Could not reach GitHub/);
  assert.match(helper.networkErrorMessage({name: "AbortError"}), /timed out/i);
  assert.equal(helper.isQuotaError({name: "QuotaExceededError"}), true);
  assert.equal(helper.isQuotaError({code: 22}), true);
  assert.equal(helper.isQuotaError(new Error("other")), false);
});

test("provenance, duplicate handling, and dataset validation preserve source attribution", () => {
  const bsb = catalog.translations.find((entry) => entry.id === "bsb");
  const csb = catalog.translations.find((entry) => entry.id === "csb");
  const provenance = helper.buildProvenance(bsb, "2026-12-26T00:00:00.000Z");
  assert.deepEqual(provenance, {
    provider: "github",
    third_party: true,
    repository_url: helper.REPOSITORY_URL,
    source_url: bsb.xml_url,
    source_filename: bsb.xml_filename,
    source_revision: REVISION,
    attribution: bsb.attribution,
    copyright: bsb.copyright,
    import_eligibility: "eligible",
    eligibility_reason: bsb.eligibility_reason,
    imported_at: "2026-12-26T00:00:00.000Z",
  });
  const unverifiedProvenance = helper.buildProvenance(csb, "2026-12-26T00:00:00.000Z");
  assert.equal(unverifiedProvenance.import_eligibility, "unverified");
  assert.equal(unverifiedProvenance.eligibility_reason, csb.eligibility_reason);
  assert.equal(unverifiedProvenance.third_party, true);

  const duplicateRecord = {
    id: "bsb",
    payload: {dataset: {translation: {source_url: bsb.xml_url}}, installation: {device_local: true}},
  };
  const conflictRecord = {
    id: "bsb",
    payload: {dataset: {translation: {source: "manual.xml"}}, installation: {device_local: true}},
  };
  assert.equal(helper.classifyExistingRecord(null, bsb), "none");
  assert.equal(helper.classifyExistingRecord(duplicateRecord, bsb), "duplicate");
  assert.equal(helper.classifyExistingRecord(conflictRecord, bsb), "conflict");

  const dataset = {
    dataset: {
      books: [
        {name: "Genesis", chapters: [{chapter: 1, verses: [{verse: 1, text: "Synthetic test verse."}]}]},
      ],
    },
  };
  assert.deepEqual(helper.validateImportedDataset(dataset, {}), {book_count: 1, verse_count: 1});
  assert.throws(
    () => helper.validateImportedDataset(dataset, {abbreviation: "BSB", expected_book_count: 66}),
    /expects 66/,
  );
  assert.throws(
    () => helper.validateImportedDataset({dataset: {books: []}}, {}),
    /no readable books/,
  );
});

test("Import Bible dialog tabs the GitHub and manual flows and keeps metadata in details", () => {
  assert.equal(htmxSource.includes("data-translation-import-manual"), true);
  assert.equal(htmxSource.includes("Import Your Own XML File"), true);
  assert.equal(htmxSource.includes("Import from GitHub"), true);
  assert.equal(htmxSource.includes("data-translation-import-tab"), true);
  assert.equal(htmxSource.includes("setTranslationImportTab"), true);
  assert.equal(htmxSource.includes("data-github-import-consent"), true);
  assert.equal(htmxSource.includes("githubImportAcknowledged"), true);
  assert.equal(htmxSource.includes("translation-github-details"), true);
  assert.equal(htmxSource.includes("translation-github-abbreviation"), true);
  assert.equal(htmxSource.includes("translation-github-attribution"), true);
  assert.equal(htmxSource.includes("translation-github-icon"), true);
  assert.equal(
    htmxSource.includes('https://github.com/Beblia/Holy-Bible-XML-Format'),
    true,
  );
  assert.equal(htmxSource.includes(helper.DISCLAIMER), true);
  assert.equal(htmxSource.includes(helper.LAWFUL_USE_CONFIRMATION), true);
  assert.equal(htmxSource.includes(helper.DEVICE_ONLY_FOOTER), true);
  assert.equal(htmxSource.includes("data-github-import-confirm"), true);
  assert.equal(htmxSource.includes("data-github-import-search"), true);
  assert.equal(htmxSource.includes("data-github-import-list"), true);
  assert.equal(htmxSource.includes("data-github-translation-import"), true);
  assert.equal(htmxSource.includes("importButton.textContent = \"Import\";"), true);
  assert.equal(htmxSource.includes("Unverified source"), false);
  assert.equal(htmxSource.includes("status.textContent = \"Unverified\";"), false);
  assert.equal(htmxSource.includes("Direct import is not enabled"), false);
  assert.equal(htmxSource.includes("button.disabled = busy;"), true);
  assert.equal(htmxSource.includes("parseDeviceTranslationXml"), true);
  assert.equal(htmxSource.includes("offlineDb.cacheApiResponse(offlineDataUrl, payload)"), true);
  assert.equal(htmxSource.includes("classifyExistingRecord"), true);
  assert.equal(htmxSource.includes("source_revision: provenance.source_revision"), true);
  assert.equal(htmxSource.includes('credentials: "omit"'), true);
  assert.equal(htmxSource.includes("/api/translations/import/notice"), false);
  assert.equal(htmxSource.includes("data-translation-import-name"), true);
  assert.equal(htmxSource.includes("data-translation-import-file"), true);
  assert.equal(htmxSource.includes("data-translation-import-confirm"), true);
  assert.equal(htmxSource.includes("data-close-translation-import"), true);
});

test("shell loads the GitHub import helper and caches the catalog metadata", () => {
  const helperIndex = indexTemplate.indexOf(
    "<script src=\"{{ static_asset('/github-translation-import.js') }}?v=20261227translations1\" defer></script>",
  );
  const htmxIndex = indexTemplate.indexOf(
    "<script src=\"{{ static_asset('/htmx-lite.js') }}?v=20261227translations1\" defer></script>",
  );
  assert.ok(helperIndex > 0 && htmxIndex > 0 && helperIndex < htmxIndex);
  assert.equal(
    serviceWorkerSource.includes("/static/github-translation-import.js"),
    true,
  );
  assert.equal(
    serviceWorkerSource.includes("/static/data/translations/github-english-translations.json"),
    true,
  );
  assert.equal(serviceWorkerSource.includes(REVISION), false);
});
