/* Framework-free helpers for the GitHub third-party translation import dialog. */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.BHFGitHubTranslations = Object.freeze(api);
  }
})(typeof window !== "undefined" ? window : globalThis, function () {
  "use strict";

  const CATALOG_PATH = "/static/data/translations/github-english-translations.json";
  const REPOSITORY_URL = "https://github.com/Beblia/Holy-Bible-XML-Format";
  const APPROVED_REVISION = "61622da8959f66266a977e50effd9534e9093384";
  const APPROVED_RAW_ORIGIN = "https://raw.githubusercontent.com";
  const APPROVED_SOURCE_FILES = Object.freeze({
    amp: "EnglishAmplifiedBible.xml",
    ampc: "EnglishAmplifiedClassicBible.xml",
    asv: "EnglishASVBible.xml",
    bsb: "EnglishBereanBible.xml",
    csb: "EnglishCSBBible.xml",
    darby: "EnglishDarbyBible.xml",
    easy: "EnglishEASYBible.xml",
    erv: "EnglishERVBible.xml",
    esv: "EnglishESVBible.xml",
    gnt: "EnglishGNTBible.xml",
    gw: "EnglishGWBible.xml",
    hcsb: "EnglishHCSBBible.xml",
    kjv: "EnglishKJBible.xml",
    lsb: "EnglishLSBBible.xml",
    mev: "EnglishMEVBible.xml",
    nasb: "EnglishNASBBible.xml",
    nasu: "EnglishNASUBible.xml",
    net: "EnglishNETBible.xml",
    nirv: "EnglishNIRVBible.xml",
    niv: "EnglishNIVBible.xml",
    nkjv: "EnglishNKJBible.xml",
    nlt: "EnglishNLTBible.xml",
    nrsv: "EnglishNRSVBible.xml",
    tpt: "EnglishPassionBible.xml",
    rsv: "EnglishRSVBible.xml",
    tlb: "EnglishTLBible.xml",
    tyn: "EnglishTyndale1537Bible.xml",
    ylt: "EnglishYLTBible.xml",
  });
  const DISCLAIMER =
    "PLAISIO supports XML imports but does not endorse, host, distribute, or provide support for third-party translation resources; users are responsible for obtaining translations lawfully.";
  const LAWFUL_USE_CONFIRMATION =
    "I confirm that I have the right to use the translation I import on this device.";
  const DEVICE_ONLY_FOOTER =
    "Imported translations are stored on this device only.";
  const THIRD_PARTY_SOURCE_LABEL =
    "Source: GitHub · Third-party resource";
  const MAX_DOWNLOAD_BYTES = 25 * 1024 * 1024;
  const DOWNLOAD_TIMEOUT_MS = 120000;
  const ELIGIBLE = "eligible";
  const UNVERIFIED = "unverified";

  function normalizeId(value) {
    return String(value || "").trim().toLowerCase();
  }

  function normalizeSearch(value) {
    return String(value || "").toLowerCase().replace(/\s+/gu, " ").trim();
  }

  function isSafeHttpsUrl(value) {
    const raw = String(value || "").trim();
    if (!raw.startsWith("https://")) {
      return false;
    }
    try {
      const parsed = new URL(raw);
      return parsed.protocol === "https:";
    } catch (_error) {
      return false;
    }
  }

  function validateCatalogEntry(entry) {
    if (!entry || typeof entry !== "object") {
      throw new Error("GitHub translation catalog entry is invalid.");
    }
    const id = normalizeId(entry.id);
    if (!/^[a-z0-9][a-z0-9_-]{1,31}$/u.test(id)) {
      throw new Error("GitHub translation catalog entry has an invalid identifier.");
    }
    if (!String(entry.abbreviation || "").trim() || !String(entry.name || "").trim()) {
      throw new Error("GitHub translation catalog entry is missing its name.");
    }
    if (entry.import_eligibility !== ELIGIBLE && entry.import_eligibility !== UNVERIFIED) {
      throw new Error("GitHub translation catalog entry has an invalid import eligibility status.");
    }
    const expectedFilename = APPROVED_SOURCE_FILES[id];
    if (!expectedFilename) {
      throw new Error("GitHub translation catalog entry does not match an approved source identifier.");
    }
    if (String(entry.xml_filename || "").trim() !== expectedFilename) {
      throw new Error("GitHub translation catalog entry does not match the expected source filename.");
    }
    if (String(entry.repository_url || "").trim() !== REPOSITORY_URL) {
      throw new Error("GitHub translation catalog entry has an unapproved repository URL.");
    }
    const revision = String(entry.source_revision || "").trim();
    if (!/^[a-f0-9]{40}$/iu.test(revision)) {
      throw new Error("GitHub translation catalog entry is missing a pinned source revision.");
    }
    if (revision.toLowerCase() !== APPROVED_REVISION) {
      throw new Error("GitHub translation catalog entry is not pinned to the approved source revision.");
    }
    const expectedXmlUrl = `${APPROVED_RAW_ORIGIN}/Beblia/Holy-Bible-XML-Format/${APPROVED_REVISION}/${expectedFilename}`;
    const xmlUrl = String(entry.xml_url || "").trim();
    if (!isSafeHttpsUrl(xmlUrl) || xmlUrl !== expectedXmlUrl) {
      throw new Error("GitHub translation catalog entry has an unsafe or unapproved source URL.");
    }
    const expectedSourcePageUrl = `${REPOSITORY_URL}/blob/${APPROVED_REVISION}/${expectedFilename}`;
    if (
      entry.source_page_url !== undefined
      && entry.source_page_url !== null
      && String(entry.source_page_url).trim() !== expectedSourcePageUrl
    ) {
      throw new Error("GitHub translation catalog entry has an unapproved source page URL.");
    }
    return entry;
  }

  function validateCatalog(catalog) {
    if (!catalog || typeof catalog !== "object" || !Array.isArray(catalog.translations)) {
      throw new Error("GitHub translation catalog is invalid.");
    }
    const seen = new Set();
    for (const entry of catalog.translations) {
      validateCatalogEntry(entry);
      const id = normalizeId(entry.id);
      if (seen.has(id)) {
        throw new Error("GitHub translation catalog contains duplicate identifiers.");
      }
      seen.add(id);
    }
    return catalog;
  }

  function filterCatalog(entries, query) {
    const list = Array.isArray(entries) ? entries : [];
    const normalized = normalizeSearch(query);
    if (!normalized) {
      return list.slice();
    }
    return list.filter((entry) => {
      const haystack = normalizeSearch([
        entry.abbreviation,
        entry.name,
        entry.id,
        entry.edition,
      ].filter(Boolean).join(" "));
      return haystack.includes(normalized);
    });
  }

  function installedIdSet(installedIds) {
    if (installedIds instanceof Set) {
      return new Set(Array.from(installedIds).map(normalizeId));
    }
    if (Array.isArray(installedIds)) {
      return new Set(installedIds.map(normalizeId));
    }
    return new Set();
  }

  function entryState(entry, installedIds) {
    const id = normalizeId(entry && entry.id);
    const installed = installedIdSet(installedIds).has(id);
    const eligible = entry && entry.import_eligibility === ELIGIBLE;
    return {
      id,
      installed,
      eligible,
      canImport: Boolean(eligible && !installed),
      statusLabel: installed
        ? "Installed"
        : (eligible ? "Import available" : "Unverified source"),
    };
  }

  function sourcePageUrl(entry) {
    if (entry && isSafeHttpsUrl(entry.source_page_url)) {
      return String(entry.source_page_url).trim();
    }
    const revision = String(entry && entry.source_revision || "").trim();
    const filename = String(entry && entry.xml_filename || "").trim();
    if (!revision || !filename) {
      return String(entry && entry.repository_url || REPOSITORY_URL);
    }
    return `${REPOSITORY_URL}/blob/${revision}/${filename}`;
  }

  function formatBytes(bytes) {
    const value = Math.max(0, Number(bytes) || 0);
    if (value < 1024) {
      return `${Math.round(value)} B`;
    }
    if (value < 1024 * 1024) {
      return `${(value / 1024).toFixed(1)} KB`;
    }
    return `${(value / (1024 * 1024)).toFixed(1)} MB`;
  }

  function downloadProgressText(received, total) {
    const safeReceived = Math.max(0, Number(received) || 0);
    const safeTotal = Number(total) || 0;
    if (safeTotal <= 0) {
      return `Downloading XML... ${formatBytes(safeReceived)}`;
    }
    const percent = Math.min(100, Math.round((safeReceived / safeTotal) * 100));
    return `Downloading XML... ${percent}% (${formatBytes(safeReceived)} of ${formatBytes(safeTotal)})`;
  }

  function contentLength(value) {
    const raw = String(value || "").trim();
    return /^\d+$/u.test(raw) ? Number(raw) : 0;
  }

  function tooLargeMessage() {
    return `The source file is larger than the ${formatBytes(MAX_DOWNLOAD_BYTES)} import limit.`;
  }

  function isTooLargeError(error) {
    return Boolean(error && String(error.message || error) === tooLargeMessage());
  }

  function httpStatusMessage(status) {
    const code = Number(status) || 0;
    if (code === 429) {
      return "GitHub is rate limiting requests right now. Try again later.";
    }
    if (code === 404) {
      return "This source file is not available on GitHub. You can still import your own XML file.";
    }
    if (code === 403) {
      return "GitHub refused the download request. Try again later or import your own XML file.";
    }
    if (code >= 500) {
      return "GitHub is having trouble right now. Try again later or import your own XML file.";
    }
    return `The source file could not be downloaded (HTTP ${code || "error"}).`;
  }

  function networkErrorMessage(error) {
    const name = String(error && error.name || "");
    if (name === "AbortError") {
      return "The download timed out. Check your connection, then try again.";
    }
    if (name === "TypeError") {
      return "Could not reach GitHub. Check your connection, then try again. You can still import your own XML file.";
    }
    return "The download was interrupted. Try again, or import your own XML file.";
  }

  function isQuotaError(error) {
    if (!error) {
      return false;
    }
    const name = String(error.name || "");
    const message = String(error.message || "");
    return name === "QuotaExceededError"
      || name === "NS_ERROR_DOM_QUOTA_REACHED"
      || Number(error.code) === 22
      || /quota|storage/i.test(message);
  }

  function buildProvenance(entry, importedAt) {
    validateCatalogEntry(entry);
    return {
      provider: "github",
      third_party: true,
      repository_url: String(entry.repository_url),
      source_url: String(entry.xml_url),
      source_filename: String(entry.xml_filename || ""),
      source_revision: String(entry.source_revision),
      attribution: String(entry.attribution || ""),
      copyright: String(entry.copyright || ""),
      import_eligibility: String(entry.import_eligibility),
      imported_at: String(importedAt || new Date().toISOString()),
    };
  }

  function classifyExistingRecord(record, entry) {
    if (!record) {
      return "none";
    }
    const payload = record.payload || {};
    const translation = payload.dataset && payload.dataset.translation
      ? payload.dataset.translation
      : {};
    const installation = payload.installation || {};
    const existingSource = String(
      translation.source_url || installation.source_url || translation.source || "",
    ).trim();
    if (existingSource && entry && existingSource === String(entry.xml_url || "").trim()) {
      return "duplicate";
    }
    return "conflict";
  }

  function countDatasetVerses(dataset) {
    const books = Array.isArray(dataset && dataset.books) ? dataset.books : [];
    let verses = 0;
    for (const book of books) {
      for (const chapter of Array.isArray(book && book.chapters) ? book.chapters : []) {
        verses += Array.isArray(chapter && chapter.verses) ? chapter.verses.length : 0;
      }
    }
    return verses;
  }

  function validateImportedDataset(payload, entry) {
    const dataset = payload && payload.dataset;
    const books = Array.isArray(dataset && dataset.books) ? dataset.books : [];
    const verseCount = countDatasetVerses(dataset);
    if (!books.length || verseCount <= 0) {
      throw new Error("Bible XML contains no readable books and verses.");
    }
    const expectedBooks = Number(entry && entry.expected_book_count);
    if (Number.isFinite(expectedBooks) && expectedBooks > 0 && books.length !== expectedBooks) {
      throw new Error(
        `${entry.abbreviation || "The translation"} has ${books.length} books, but the catalog expects ${expectedBooks}.`,
      );
    }
    const minimum = Number(entry && entry.expected_minimum_verse_count);
    if (Number.isFinite(minimum) && minimum > 0 && verseCount < minimum) {
      throw new Error(
        `${entry.abbreviation || "The translation"} has too few verses (${verseCount}) to match the catalog record.`,
      );
    }
    const maximum = Number(entry && entry.expected_maximum_verse_count);
    if (Number.isFinite(maximum) && maximum > 0 && verseCount > maximum) {
      throw new Error(
        `${entry.abbreviation || "The translation"} has unexpected verses (${verseCount}) and was not imported.`,
      );
    }
    return {book_count: books.length, verse_count: verseCount};
  }

  return Object.freeze({
    CATALOG_PATH,
    REPOSITORY_URL,
    APPROVED_REVISION,
    APPROVED_RAW_ORIGIN,
    APPROVED_SOURCE_FILES,
    DISCLAIMER,
    LAWFUL_USE_CONFIRMATION,
    DEVICE_ONLY_FOOTER,
    THIRD_PARTY_SOURCE_LABEL,
    MAX_DOWNLOAD_BYTES,
    DOWNLOAD_TIMEOUT_MS,
    ELIGIBLE,
    UNVERIFIED,
    normalizeId,
    normalizeSearch,
    isSafeHttpsUrl,
    validateCatalogEntry,
    validateCatalog,
    filterCatalog,
    entryState,
    sourcePageUrl,
    formatBytes,
    downloadProgressText,
    contentLength,
    tooLargeMessage,
    isTooLargeError,
    httpStatusMessage,
    networkErrorMessage,
    isQuotaError,
    buildProvenance,
    classifyExistingRecord,
    countDatasetVerses,
    validateImportedDataset,
  });
});
