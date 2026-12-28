/* Optional offline lexicon pack manager (LX6).
 *
 * The pack is downloaded only after an explicit user action. It is verified
 * against the versioned manifest SHA-256, validated, and stored atomically in
 * IndexedDB. Imported translations, notes, highlights, and saved studies are
 * never touched by removal and are never uploaded.
 */
(function (root, factory) {
  const api = factory(root);
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.BHFLexiconOfflinePack = api;
  }
})(typeof window !== "undefined" ? window : globalThis, function (window) {
  "use strict";

  const MANIFEST_URL = "/static/data/lexicon/lexicon-pack.manifest.json";
  const PACK_STORE = "lexiconPack";
  const PACK_KEY = "pack";
  const METADATA_KEY = "pack:lexicon";
  const LOCK_NAME = "bhf-lexicon-offline-pack";
  const BROADCAST_CHANNEL = "bhf-lexicon-offline-pack";
  const EVENT_NAME = "bhf:lexicon-offline-status";
  const STORAGE_LOCK_KEY = "bhf-lexicon-offline-lock";
  const STORAGE_NOTIFY_KEY = "bhf-lexicon-offline-notify";
  const EXTRA_STORAGE_HEADROOM_BYTES = 512 * 1024;
  const REQUIRED_PATHS = [
    /^\/api\/lexicon\/search$/,
    /^\/api\/lexicon\/entry$/,
    /^\/api\/lexicon\/entries\/[^/]+$/,
    /^\/api\/lexicon\/concordance$/,
    /^\/api\/lexicon\/verse-tokens$/,
    /^\/api\/lexicon\/options$/,
  ];
  const UNAVAILABLE_MESSAGE =
    "Lexical resources are not available offline because the optional offline lexicon is not installed. Connect to the internet, or install the offline lexicon in Settings > Install & offline data.";

  let enginePromise = null;
  let engineVersion = null;
  let activeDownload = null;
  let manifestCache = null;
  let manifestCacheAt = 0;
  let lastStatus = null;
  let channel = null;
  let initialized = false;
  let initializing = null;
  let lockQueue = Promise.resolve();

  function offlineError(message, code, status) {
    const error = new Error(message);
    error.name = "LexiconOfflineError";
    error.code = code || "offline_error";
    error.status = status || 0;
    return error;
  }

  function formatBytes(value) {
    const bytes = Number(value || 0);
    if (!Number.isFinite(bytes) || bytes <= 0) return "unknown size";
    if (bytes < 1024) return `${bytes} bytes`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB (${bytes.toLocaleString("en-US")} bytes)`;
  }

  function nowIso() {
    return new Date().toISOString();
  }

  function isOnline() {
    return typeof navigator === "undefined" || navigator.onLine !== false;
  }

  function offlineDb() {
    return window && window.BHFOfflineDB ? window.BHFOfflineDB : null;
  }

  function browserCrypto() {
    return window && window.crypto ? window.crypto : null;
  }

  async function sha256Hex(buffer) {
    const cryptoApi = browserCrypto();
    if (!cryptoApi || !cryptoApi.subtle || typeof cryptoApi.subtle.digest !== "function") {
      throw offlineError(
        "This browser cannot verify the offline lexicon integrity checksum.",
        "integrity_unavailable",
      );
    }
    const digest = await cryptoApi.subtle.digest("SHA-256", buffer);
    return Array.from(new Uint8Array(digest))
      .map((byte) => byte.toString(16).padStart(2, "0"))
      .join("");
  }

  function bytesToArrayBuffer(value) {
    if (value instanceof ArrayBuffer) return value;
    if (ArrayBuffer.isView(value)) {
      return value.buffer.slice(value.byteOffset, value.byteOffset + value.byteLength);
    }
    return null;
  }

  async function decodePackBuffer(buffer) {
    const bytes = new Uint8Array(buffer);
    if (bytes.length < 2 || bytes[0] !== 0x1f || bytes[1] !== 0x8b) {
      throw offlineError("The offline lexicon download is corrupted (invalid gzip data).", "corrupted_pack");
    }
    if (typeof window.DecompressionStream !== "function") {
      throw offlineError(
        "This browser cannot decompress the offline lexicon. Update the browser or use a supported browser.",
        "decompression_unavailable",
      );
    }
    try {
      const stream = new Blob([bytes]).stream().pipeThrough(new window.DecompressionStream("gzip"));
      const decompressed = await new Response(stream).arrayBuffer();
      return JSON.parse(new TextDecoder("utf-8").decode(decompressed));
    } catch (_error) {
      throw offlineError("The offline lexicon download is corrupted and could not be read.", "corrupted_pack");
    }
  }

  async function fetchManifest(options = {}) {
    const force = options.force === true;
    if (!force && manifestCache && Date.now() - manifestCacheAt < 30000) {
      return manifestCache;
    }
    if (!isOnline()) {
      throw offlineError(
        "Connect to the internet to check the optional offline lexicon download.",
        "offline",
      );
    }
    let response;
    try {
      response = await fetch(MANIFEST_URL, {
        cache: "no-store",
        headers: { Accept: "application/json" },
      });
    } catch (_error) {
      throw offlineError(
        "Could not reach the offline lexicon manifest. Check the connection and try again.",
        "manifest_unreachable",
      );
    }
    if (!response.ok) {
      throw offlineError(
        `Could not load the offline lexicon manifest (HTTP ${response.status}).`,
        "manifest_unavailable",
      );
    }
    let manifest;
    try {
      manifest = await response.json();
    } catch (_error) {
      throw offlineError("The offline lexicon manifest is not valid JSON.", "manifest_invalid");
    }
    validateManifest(manifest);
    manifestCache = manifest;
    manifestCacheAt = Date.now();
    return manifest;
  }

  function validateManifest(manifest) {
    if (!manifest || typeof manifest !== "object") {
      throw offlineError("The offline lexicon manifest is missing.", "manifest_invalid");
    }
    if (manifest.pack_id !== "lexicon" || Number(manifest.format_version) !== 1) {
      throw offlineError("The offline lexicon manifest has an unsupported format.", "manifest_invalid");
    }
    if (
      typeof manifest.pack_version !== "string"
      || typeof manifest.sha256 !== "string"
      || !/^[0-9a-f]{64}$/.test(manifest.sha256)
      || !Number.isFinite(Number(manifest.bytes))
      || Number(manifest.bytes) <= 0
      || typeof manifest.url !== "string"
      || !manifest.url.startsWith("/static/data/lexicon/")
    ) {
      throw offlineError("The offline lexicon manifest is incomplete.", "manifest_invalid");
    }
    if (Number.isFinite(Number(manifest.budget_bytes)) && Number(manifest.bytes) > Number(manifest.budget_bytes)) {
      throw offlineError(
        "The offline lexicon pack exceeds its published size budget and will not be installed.",
        "pack_budget_exceeded",
      );
    }
  }

  function storedMetadataRecord(manifest, parsedCounts) {
    return {
      id: METADATA_KEY,
      cachedAt: nowIso(),
      payload: {
        pack_id: "lexicon",
        label: "Offline Lexicon",
        strategy: "installable_pack",
        pack_version: manifest.pack_version,
        dataset_logical_sha256: manifest.dataset_logical_sha256 || "",
        bytes: Number(manifest.bytes),
        sha256: manifest.sha256,
        object_count: parsedCounts && Number.isFinite(Number(parsedCounts.entries))
          ? Number(parsedCounts.entries)
          : undefined,
        response_count: undefined,
      },
    };
  }

  async function readStoredPack() {
    const db = offlineDb();
    if (!db || typeof db.get !== "function") return null;
    try {
      return await db.get(PACK_STORE, PACK_KEY);
    } catch (_error) {
      return null;
    }
  }

  async function removeStoredPack() {
    const db = offlineDb();
    if (!db) {
      throw offlineError("Offline storage is not available in this browser.", "storage_unavailable");
    }
    if (typeof db.removeLexiconPack === "function") {
      await db.removeLexiconPack();
      return;
    }
    if (typeof db.remove === "function") {
      await db.remove(PACK_STORE, PACK_KEY);
      await db.remove("metadata", METADATA_KEY);
      return;
    }
    throw offlineError("Offline storage cannot remove the lexicon pack.", "storage_unavailable");
  }

  async function saveStoredPack(packRecord, metadataRecord) {
    const db = offlineDb();
    if (!db) {
      throw offlineError("Offline storage is not available in this browser.", "storage_unavailable");
    }
    try {
      if (typeof db.saveLexiconPack === "function") {
        await db.saveLexiconPack(packRecord, metadataRecord);
        return;
      }
      await db.put(PACK_STORE, packRecord);
      await db.put("metadata", metadataRecord);
    } catch (error) {
      const name = String(error && error.name || "");
      if (name === "QuotaExceededError" || /quota/i.test(String(error && error.message || ""))) {
        throw offlineError(
          "Not enough device storage is available to install the offline lexicon. Free space and try again.",
          "insufficient_storage",
        );
      }
      throw offlineError(
        `Could not save the offline lexicon to device storage: ${error && error.message || "storage error"}`,
        "storage_error",
      );
    }
  }

  async function availableStorageBytes() {
    if (!navigator.storage || typeof navigator.storage.estimate !== "function") return null;
    try {
      const estimate = await navigator.storage.estimate();
      if (!estimate || !Number.isFinite(Number(estimate.quota)) || !Number.isFinite(Number(estimate.usage))) {
        return null;
      }
      return Math.max(0, Number(estimate.quota) - Number(estimate.usage));
    } catch (_error) {
      return null;
    }
  }

  function storedRecordValid(record) {
    return Boolean(
      record
      && record.id === PACK_KEY
      && typeof record.version === "string"
      && record.version
      && Number.isFinite(Number(record.bytes))
      && Number(record.bytes) > 0
      && typeof record.sha256 === "string"
      && bytesToArrayBuffer(record.payload)
      && bytesToArrayBuffer(record.payload).byteLength === Number(record.bytes),
    );
  }

  function buildStatus(options = {}) {
    const manifest = options.manifest || null;
    const record = options.record || null;
    const downloading = options.downloading || null;
    const lastError = options.lastError || null;
    const cancelled = options.cancelled === true;
    const installed = storedRecordValid(record);
    const installedVersion = installed ? record.version : null;
    const manifestVersion = manifest ? manifest.pack_version : null;
    const updateAvailable = Boolean(installed && manifestVersion && manifestVersion !== installedVersion);
    return {
      installed,
      installedVersion,
      installedBytes: installed ? Number(record.bytes) : 0,
      installedSha256: installed ? record.sha256 : null,
      installedAt: installed ? record.receivedAt || null : null,
      manifestVersion,
      manifestBytes: manifest ? Number(manifest.bytes) : null,
      manifestSha256: manifest ? manifest.sha256 : null,
      manifestLogicalSha256: manifest ? manifest.dataset_logical_sha256 || null : null,
      manifestCounts: manifest ? manifest.counts || null : null,
      updateAvailable,
      downloading: Boolean(downloading),
      downloadPhase: downloading ? downloading.phase : null,
      downloadedBytes: downloading ? Number(downloading.loaded || 0) : 0,
      totalBytes: downloading ? Number(downloading.total || 0) : (manifest ? Number(manifest.bytes) : (installed ? Number(record.bytes) : 0)),
      lastError,
      cancelled,
      manifestAvailable: Boolean(manifest),
      offline: !isOnline(),
    };
  }

  function notifyPeers() {
    try {
      if (channel && typeof channel.postMessage === "function") {
        channel.postMessage({ type: "status_changed" });
      }
      if (window.localStorage) {
        try {
          window.localStorage.setItem(STORAGE_NOTIFY_KEY, JSON.stringify({ at: Date.now() }));
        } catch (_error) {
          /* private browsing can block localStorage; BroadcastChannel still works */
        }
      }
    } catch (_error) {
      /* cross-tab notifications are best-effort */
    }
  }

  function emitStatus(status) {
    lastStatus = status;
    try {
      const detail = { ...status };
      if (typeof window.CustomEvent === "function" && typeof document !== "undefined") {
        document.dispatchEvent(new window.CustomEvent(EVENT_NAME, { detail }));
      }
    } catch (_error) {
      /* status notifications are best-effort */
    }
    if (typeof document !== "undefined") {
      updateControls(status);
    }
  }

  async function refreshStatus(options = {}) {
    let manifest = options.manifest !== undefined ? options.manifest : manifestCache;
    if (options.fetchManifest !== false && !manifest && isOnline()) {
      try {
        manifest = await fetchManifest({ force: options.forceManifest === true });
      } catch (_error) {
        manifest = null;
      }
    }
    const record = await readStoredPack();
    const downloading = activeDownload
      ? {
          phase: activeDownload.phase,
          loaded: activeDownload.loaded,
          total: activeDownload.total,
        }
      : null;
    const status = buildStatus({
      manifest,
      record,
      downloading,
      lastError: options.lastError !== undefined ? options.lastError : (lastStatus && lastStatus.lastError) || null,
      cancelled: options.cancelled === true,
    });
    emitStatus(status);
    if (options.broadcast === true) notifyPeers();
    return status;
  }

  // ------------------------------------------------------------------
  // Mutations and concurrency
  // ------------------------------------------------------------------
  function localStorageLock(task) {
    const owner = `owner-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    const started = Date.now();
    return new Promise((resolve, reject) => {
      function attempt() {
        let lock = null;
        try {
          lock = JSON.parse(window.localStorage.getItem(STORAGE_LOCK_KEY) || "null");
        } catch (_error) {
          lock = null;
        }
        if (lock && lock.owner !== owner && Date.now() - Number(lock.at || 0) < 300000) {
          if (Date.now() - started > 600000) {
            reject(offlineError("Timed out waiting for another tab to finish updating the offline lexicon.", "lock_timeout"));
            return;
          }
          window.setTimeout(attempt, 250);
          return;
        }
        try {
          window.localStorage.setItem(STORAGE_LOCK_KEY, JSON.stringify({ owner, at: Date.now() }));
        } catch (_error) {
          /* fall through and run the task */
        }
        Promise.resolve()
          .then(task)
          .then(resolve, reject)
          .finally(() => {
            try {
              const current = JSON.parse(window.localStorage.getItem(STORAGE_LOCK_KEY) || "null");
              if (!current || current.owner === owner) {
                window.localStorage.removeItem(STORAGE_LOCK_KEY);
              }
            } catch (_error) {
              /* ignore */
            }
          });
      }
      attempt();
    });
  }

  function withPackLock(task) {
    const locks = typeof navigator !== "undefined" ? navigator.locks : null;
    if (locks && typeof locks.request === "function") {
      return locks.request(LOCK_NAME, { mode: "exclusive" }, () => task());
    }
    return new Promise((resolve, reject) => {
      lockQueue = lockQueue
        .catch(() => undefined)
        .then(() => localStorageLock(task))
        .then(resolve, reject);
    });
  }

  function setActiveDownload(download) {
    activeDownload = download;
    if (download) {
      updateControls(buildStatus({
        manifest: manifestCache,
        record: download.recordSnapshot || null,
        downloading: download,
        lastError: null,
      }));
    }
  }

  async function downloadBuffer(manifest, controller, onProgress) {
    let response;
    try {
      response = await fetch(manifest.url, {
        method: "GET",
        cache: "no-store",
        credentials: "same-origin",
        headers: {
          Accept: "application/gzip, application/octet-stream",
          "X-BHF-Refresh": "true",
        },
        signal: controller.signal,
      });
    } catch (error) {
      if (error && error.name === "AbortError") throw error;
      throw offlineError(
        "Could not download the offline lexicon. Check the connection and try again.",
        "download_failed",
      );
    }
    if (!response.ok) {
      throw offlineError(
        `Could not download the offline lexicon (HTTP ${response.status}).`,
        "download_failed",
      );
    }
    const reader = response.body && typeof response.body.getReader === "function"
      ? response.body.getReader()
      : null;
    if (!reader) {
      const buffer = await response.arrayBuffer();
      const loaded = buffer.byteLength;
      if (onProgress) onProgress(loaded, manifest.bytes);
      if (loaded !== Number(manifest.bytes)) {
        throw offlineError(
          `The offline lexicon download was incomplete (expected ${Number(manifest.bytes).toLocaleString("en-US")} bytes, received ${loaded.toLocaleString("en-US")}).`,
          "incomplete_download",
        );
      }
      return buffer;
    }
    const expected = Number(manifest.bytes);
    const chunks = [];
    let loaded = 0;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (!value) continue;
      chunks.push(value);
      loaded += value.byteLength;
      if (loaded > expected + 1024) {
        try {
          await reader.cancel();
        } catch (_error) {
          /* ignore cancel errors */
        }
        throw offlineError(
          "The offline lexicon download was larger than its manifest size and was rejected.",
          "size_mismatch",
        );
      }
      if (onProgress) onProgress(loaded, expected);
    }
    if (loaded !== expected) {
      throw offlineError(
        `The offline lexicon download was incomplete (expected ${expected.toLocaleString("en-US")} bytes, received ${loaded.toLocaleString("en-US")}).`,
        "incomplete_download",
      );
    }
    const buffer = new ArrayBuffer(loaded);
    const output = new Uint8Array(buffer);
    let offset = 0;
    for (const chunk of chunks) {
      output.set(chunk, offset);
      offset += chunk.byteLength;
    }
    return buffer;
  }

  async function install(options = {}) {
    if (activeDownload) {
      throw offlineError("An offline lexicon download is already in progress in this tab.", "download_in_progress");
    }
    return withPackLock(async () => {
      let manifest;
      try {
        manifest = await fetchManifest({ force: true });
      } catch (error) {
        const message = error && error.message ? error.message : "Could not load the offline lexicon manifest.";
        await refreshStatus({ manifest: null, lastError: message, broadcast: true });
        throw error;
      }
      const existing = await readStoredPack();
      if (
        storedRecordValid(existing)
        && existing.version === manifest.pack_version
        && existing.sha256 === manifest.sha256
      ) {
        const status = await refreshStatus({ manifest });
        return status;
      }
      const available = await availableStorageBytes();
      const required = Number(manifest.bytes) + EXTRA_STORAGE_HEADROOM_BYTES;
      if (available !== null && available < required) {
        const message =
          `Not enough storage for the offline lexicon. Required: ${formatBytes(manifest.bytes)} ` +
          `(plus working space); available: ${formatBytes(available)}. Free device storage and try again.`;
        await refreshStatus({ manifest, lastError: message });
        throw offlineError(message, "insufficient_storage");
      }
      const controller = new AbortController();
      const download = {
        controller,
        phase: "download",
        loaded: 0,
        total: Number(manifest.bytes),
        recordSnapshot: storedRecordValid(existing) ? existing : null,
        cancelled: false,
      };
      activeDownload = download;
      setActiveDownload(download);
      let cancelled = false;
      try {
        const buffer = await downloadBuffer(manifest, controller, (loaded, total) => {
          download.loaded = loaded;
          download.total = total;
          updateControls(buildStatus({
            manifest,
            record: storedRecordValid(existing) ? existing : null,
            downloading: download,
          }));
        });
        if (download.cancelled) {
          cancelled = true;
          throw Object.assign(new Error("download cancelled"), { name: "AbortError" });
        }
        download.phase = "verifying";
        updateControls(buildStatus({ manifest, record: storedRecordValid(existing) ? existing : null, downloading: download }));
        const digest = await sha256Hex(buffer);
        if (digest !== manifest.sha256) {
          throw offlineError(
            "The offline lexicon download failed its integrity check (SHA-256 mismatch) and was not installed.",
            "integrity_mismatch",
          );
        }
        if (download.cancelled) {
          cancelled = true;
          throw Object.assign(new Error("download cancelled"), { name: "AbortError" });
        }
        download.phase = "validating";
        updateControls(buildStatus({ manifest, record: storedRecordValid(existing) ? existing : null, downloading: download }));
        const parsed = await decodePackBuffer(buffer);
        if (
          !parsed
          || Number(parsed.format_version) !== 1
          || parsed.pack_id !== "lexicon"
          || parsed.pack_version !== manifest.pack_version
          || (manifest.dataset_logical_sha256 && parsed.dataset_logical_sha256 !== manifest.dataset_logical_sha256)
          || !parsed.counts
          || Number(parsed.counts.entries) <= 0
          || Number(parsed.counts.tokens) <= 0
        ) {
          throw offlineError(
            "The offline lexicon contents did not match the manifest version and were not installed.",
            "manifest_mismatch",
          );
        }
        if (download.cancelled) {
          cancelled = true;
          throw Object.assign(new Error("download cancelled"), { name: "AbortError" });
        }
        download.phase = "installing";
        updateControls(buildStatus({ manifest, record: storedRecordValid(existing) ? existing : null, downloading: download }));
        const packRecord = {
          id: PACK_KEY,
          version: manifest.pack_version,
          datasetLogicalSha256: manifest.dataset_logical_sha256 || null,
          sha256: manifest.sha256,
          bytes: Number(buffer.byteLength),
          receivedAt: nowIso(),
          payload: buffer,
        };
        await saveStoredPack(packRecord, storedMetadataRecord(manifest, parsed.counts));
        invalidateEngine();
        activeDownload = null;
        const status = await refreshStatus({ manifest, lastError: null, broadcast: true });
        return status;
      } catch (error) {
        if (error && error.name === "AbortError" && (cancelled || download.cancelled)) {
          activeDownload = null;
          const status = await refreshStatus({
            manifest,
            cancelled: true,
            lastError: null,
            record: storedRecordValid(existing) ? existing : null,
            broadcast: true,
          });
          return status;
        }
        activeDownload = null;
        const message = error && error.message ? error.message : "Could not install the offline lexicon.";
        await refreshStatus({ manifest, lastError: message, broadcast: true });
        throw error;
      } finally {
        if (activeDownload === download) activeDownload = null;
      }
    });
  }

  function cancel() {
    if (!activeDownload) return false;
    activeDownload.cancelled = true;
    try {
      activeDownload.controller.abort();
    } catch (_error) {
      /* ignore abort errors */
    }
    return true;
  }

  async function remove() {
    if (activeDownload) {
      cancel();
    }
    return withPackLock(async () => {
      await removeStoredPack();
      invalidateEngine();
      const status = await refreshStatus({ lastError: null, broadcast: true });
      return status;
    });
  }

  function invalidateEngine() {
    enginePromise = null;
    engineVersion = null;
  }

  async function getEngine() {
    const record = await readStoredPack();
    if (!record) {
      throw offlineError(UNAVAILABLE_MESSAGE, "offline_pack_not_installed", 503);
    }
    if (!storedRecordValid(record)) {
      await cleanupCorruptedPack();
      throw offlineError(
        "The stored offline lexicon was corrupted and was removed. Download it again in Settings > Install & offline data.",
        "corrupted_pack",
        503,
      );
    }
    if (enginePromise && engineVersion === `${record.version}:${record.sha256}`) {
      return enginePromise;
    }
    const targetVersion = `${record.version}:${record.sha256}`;
    enginePromise = (async () => {
      const buffer = bytesToArrayBuffer(record.payload);
      let parsed;
      try {
        parsed = await decodePackBuffer(buffer);
      } catch (error) {
        await cleanupCorruptedPack();
        throw offlineError(
          "The stored offline lexicon was corrupted and was removed. Download it again in Settings > Install & offline data.",
          "corrupted_pack",
          503,
        );
      }
      if (
        !parsed
        || Number(parsed.format_version) !== 1
        || parsed.pack_id !== "lexicon"
        || parsed.pack_version !== record.version
        || !window.BHFLexiconOffline
      ) {
        await cleanupCorruptedPack();
        throw offlineError(
          "The stored offline lexicon was invalid and was removed. Download it again in Settings > Install & offline data.",
          "corrupted_pack",
          503,
        );
      }
      return window.BHFLexiconOffline.createEngine(parsed);
    })();
    engineVersion = targetVersion;
    try {
      return await enginePromise;
    } catch (error) {
      if (engineVersion === targetVersion) enginePromise = null;
      throw error;
    }
  }

  async function cleanupCorruptedPack() {
    try {
      await removeStoredPack();
    } catch (_error) {
      /* best effort; the record is already unusable */
    }
    invalidateEngine();
    try {
      const status = await refreshStatus({
        lastError: "The stored offline lexicon was corrupted and was removed.",
        broadcast: true,
      });
      emitStatus(status);
    } catch (_error) {
      /* ignore refresh errors */
    }
  }

  function parseRequestUrl(url) {
    try {
      const base = typeof window.location !== "undefined" ? window.location.origin : "http://localhost";
      const resolved = new URL(String(url || ""), base);
      if (resolved.origin !== base) return null;
      return { pathname: resolved.pathname, params: resolved.searchParams };
    } catch (_error) {
      return null;
    }
  }

  function isLexiconGetPath(pathname) {
    return REQUIRED_PATHS.some((pattern) => pattern.test(pathname));
  }

  function numericParam(params, name, fallback) {
    if (!params || !params.has(name)) return fallback;
    return params.get(name);
  }

  async function executeEngineRequest(engine, pathname, params, options) {
    if (pathname === "/api/lexicon/search") {
      return engine.search(String(numericParam(params, "q", "") || ""), {
        language: numericParam(params, "language", "all"),
        page: numericParam(params, "page", 1),
        page_size: numericParam(params, "page_size", 20),
      });
    }
    if (pathname === "/api/lexicon/entry") {
      return engine.entryDetail({
        language: numericParam(params, "language", null),
        strongs: numericParam(params, "strongs", null),
        book: numericParam(params, "book", null),
        chapter: numericParam(params, "chapter", null),
        verse: numericParam(params, "verse", null),
      });
    }
    const entryMatch = pathname.match(/^\/api\/lexicon\/entries\/([^/]+)$/);
    if (entryMatch) {
      return engine.entryDetail({
        entry_id: decodeURIComponent(entryMatch[1]),
        book: numericParam(params, "book", null),
        chapter: numericParam(params, "chapter", null),
        verse: numericParam(params, "verse", null),
      });
    }
    if (pathname === "/api/lexicon/concordance") {
      return engine.concordance({
        language: numericParam(params, "language", ""),
        strongs: numericParam(params, "strongs", ""),
        page: numericParam(params, "page", 1),
        page_size: numericParam(params, "page_size", 25),
        testament: numericParam(params, "testament", "all"),
        book: numericParam(params, "book", null),
      });
    }
    if (pathname === "/api/lexicon/verse-tokens") {
      return engine.verseTokens(
        numericParam(params, "book", ""),
        numericParam(params, "chapter", null),
        numericParam(params, "verse", null),
      );
    }
    if (pathname === "/api/lexicon/options") {
      return engine.options();
    }
    throw offlineError("This lexical request is not supported offline.", "unsupported_offline_request", 400);
  }

  function requestBodyJson(options) {
    const body = options && options.body;
    if (!body) return {};
    if (typeof body === "string") {
      try {
        return JSON.parse(body);
      } catch (_error) {
        return null;
      }
    }
    if (typeof body === "object") return body;
    return null;
  }

  async function handleRequest(url, options = {}) {
    const parsed = parseRequestUrl(url);
    if (!parsed) return undefined;
    const method = String(options.method || "GET").toUpperCase();
    const isStudyPost = parsed.pathname === "/api/study/actions" && method === "POST";
    const isLexiconGet = method === "GET" && isLexiconGetPath(parsed.pathname);
    if (!isLexiconGet && !isStudyPost) return undefined;

    let payload = null;
    if (isStudyPost) {
      payload = requestBodyJson(options);
      if (!payload) return undefined;
      const action = String(payload.action || payload.study_action || "").toLowerCase();
      if (action !== "word_study") return undefined;
    }

    const record = await readStoredPack();
    if (!storedRecordValid(record)) {
      if (record) {
        await cleanupCorruptedPack();
      }
      if (!isOnline()) {
        throw offlineError(UNAVAILABLE_MESSAGE, "offline_pack_not_installed", 503);
      }
      return undefined;
    }
    let engine;
    try {
      engine = await getEngine();
    } catch (error) {
      if (!isOnline() || (error && error.code === "corrupted_pack")) {
        throw error;
      }
      return undefined;
    }
    if (isStudyPost) {
      return engine.wordStudyAction(payload, String(payload.query || payload.question || ""));
    }
    return executeEngineRequest(engine, parsed.pathname, parsed.params, options);
  }

  // ------------------------------------------------------------------
  // Settings UI
  // ------------------------------------------------------------------
  function controls() {
    if (typeof document === "undefined") return null;
    return document.querySelector("[data-lexicon-offline-manager]");
  }

  function setText(rootElement, selector, text) {
    const node = rootElement.querySelector(selector);
    if (node) node.textContent = text;
  }

  function updateControls(status) {
    const rootElement = controls();
    if (!rootElement) return;
    const installButton = rootElement.querySelector("[data-lexicon-offline-install]");
    const cancelButton = rootElement.querySelector("[data-lexicon-offline-cancel]");
    const removeButton = rootElement.querySelector("[data-lexicon-offline-remove]");
    const progress = rootElement.querySelector("[data-lexicon-offline-progress]");
    const progressText = rootElement.querySelector("[data-lexicon-offline-progress-text]");
    const updateNotice = rootElement.querySelector("[data-lexicon-offline-update]");
    const statusNode = rootElement.querySelector("[data-lexicon-offline-status]");
    const errorNode = rootElement.querySelector("[data-lexicon-offline-error]");
    const sizeNode = rootElement.querySelector("[data-lexicon-offline-size]");
    const versionNode = rootElement.querySelector("[data-lexicon-offline-version]");
    const installedVersionNode = rootElement.querySelector("[data-lexicon-offline-installed-version]");
    const latestVersionNode = rootElement.querySelector("[data-lexicon-offline-latest-version]");

    const sizeBytes = status.manifestBytes || status.installedBytes || null;
    if (sizeNode) {
      sizeNode.textContent = sizeBytes
        ? `${formatBytes(sizeBytes)} compressed`
        : "Unavailable until the manifest loads";
    }
    if (versionNode) {
      const parts = [];
      if (status.installedVersion) parts.push(`Installed ${status.installedVersion}`);
      if (status.manifestVersion) parts.push(`Available ${status.manifestVersion}`);
      versionNode.textContent = parts.length ? parts.join(" · ") : "Not installed";
    }
    if (installedVersionNode) {
      installedVersionNode.textContent = status.installedVersion || "Not installed";
    }
    if (latestVersionNode) {
      latestVersionNode.textContent = status.manifestVersion || (status.installed ? "Connect to check" : "Not checked");
    }

    let state = "not_installed";
    let statusText = "Not installed";
    if (status.downloading) {
      state = status.downloadPhase || "downloading";
      const percent = status.totalBytes
        ? Math.min(100, Math.round((status.downloadedBytes / status.totalBytes) * 100))
        : 0;
      statusText = status.downloadPhase === "download"
        ? `Downloading offline lexicon: ${percent}% (${formatBytes(status.downloadedBytes)} of ${formatBytes(status.totalBytes)})`
        : status.downloadPhase === "verifying"
          ? "Verifying offline lexicon integrity…"
          : status.downloadPhase === "validating"
            ? "Validating offline lexicon contents…"
            : "Installing offline lexicon atomically…";
    } else if (status.lastError) {
      state = "failed";
      statusText = `Offline lexicon download failed: ${status.lastError}`;
    } else if (status.cancelled) {
      state = "cancelled";
      statusText = status.installed
        ? "Download cancelled. The previously installed offline lexicon is still active."
        : "Download cancelled. No offline lexicon was installed.";
    } else if (status.installed && status.updateAvailable) {
      state = "update_available";
      statusText = `Installed · update available (${status.installedVersion} → ${status.manifestVersion})`;
    } else if (status.installed) {
      state = "installed";
      statusText = status.offline
        ? "Installed · ready offline"
        : "Installed · up to date";
    } else if (!status.manifestAvailable) {
      state = "manifest_unavailable";
      statusText = status.offline
        ? "Not installed · connect to the internet to download"
        : "Not installed · download information unavailable, try again";
    }

    rootElement.dataset.lexiconOfflineState = state;
    if (status.installed) rootElement.dataset.lexiconOfflineInstalled = "true";
    else rootElement.dataset.lexiconOfflineInstalled = "false";
    if (status.installedVersion) rootElement.dataset.lexiconOfflineVersion = status.installedVersion;
    else delete rootElement.dataset.lexiconOfflineVersion;
    if (status.manifestVersion) rootElement.dataset.lexiconOfflineAvailableVersion = status.manifestVersion;
    if (status.updateAvailable) rootElement.dataset.lexiconOfflineUpdateAvailable = "true";
    else delete rootElement.dataset.lexiconOfflineUpdateAvailable;

    if (statusNode) {
      statusNode.textContent = statusText;
      statusNode.dataset.state = state;
    }
    if (errorNode) {
      errorNode.hidden = !status.lastError;
      errorNode.textContent = status.lastError || "";
      errorNode.setAttribute("role", "alert");
    }
    if (updateNotice) {
      updateNotice.hidden = !status.updateAvailable || status.downloading;
      if (status.updateAvailable && status.manifestVersion) {
        updateNotice.textContent = `Update available: ${status.installedVersion} → ${status.manifestVersion}. `
          + "The installed version stays active until the update is verified and installed.";
      }
    }
    if (progress) {
      progress.hidden = !status.downloading;
      progress.max = 100;
      const percent = status.totalBytes
        ? Math.min(100, Math.round((status.downloadedBytes / status.totalBytes) * 100))
        : 0;
      progress.value = percent;
      progress.setAttribute("aria-valuetext", statusText);
    }
    if (progressText) {
      progressText.hidden = !status.downloading;
      if (status.downloading) progressText.textContent = statusText;
    }
    if (installButton) {
      installButton.hidden = status.downloading || (status.installed && !status.updateAvailable && !status.lastError);
      installButton.disabled = Boolean(status.downloading) || (!status.manifestAvailable && !status.installed);
      installButton.textContent = status.installed && status.updateAvailable
        ? (status.lastError ? "Retry update" : "Update offline lexicon")
        : status.lastError || status.cancelled
          ? "Retry download"
          : "Download offline lexicon";
    }
    if (cancelButton) {
      cancelButton.hidden = !status.downloading;
      cancelButton.disabled = !status.downloading;
    }
    if (removeButton) {
      removeButton.hidden = !status.installed || status.downloading;
      removeButton.disabled = Boolean(status.downloading);
    }
  }

  function wireControls() {
    const rootElement = controls();
    if (!rootElement || rootElement.dataset.lexiconOfflineBound === "true") return;
    rootElement.dataset.lexiconOfflineBound = "true";
    const installButton = rootElement.querySelector("[data-lexicon-offline-install]");
    const cancelButton = rootElement.querySelector("[data-lexicon-offline-cancel]");
    const removeButton = rootElement.querySelector("[data-lexicon-offline-remove]");
    if (installButton) {
      installButton.addEventListener("click", async () => {
        installButton.disabled = true;
        try {
          await install();
        } catch (_error) {
          /* manager emits the exact error state */
        }
      });
    }
    if (cancelButton) {
      cancelButton.addEventListener("click", () => {
        cancel();
      });
    }
    if (removeButton) {
      removeButton.addEventListener("click", async () => {
        removeButton.disabled = true;
        try {
          await remove();
        } catch (_error) {
          /* status UI reports any storage error */
        }
      });
    }
    rootElement.addEventListener("bhf:refresh", () => {
      void refreshStatus({ fetchManifest: isOnline() });
    });
  }

  function init() {
    if (initialized) return initializing || Promise.resolve(lastStatus);
    initialized = true;
    if (typeof document !== "undefined") {
      wireControls();
      document.addEventListener(EVENT_NAME, (event) => {
        if (event && event.detail) updateControls(event.detail);
      });
    }
    try {
      if (typeof window.BroadcastChannel === "function") {
        channel = new window.BroadcastChannel(BROADCAST_CHANNEL);
        channel.addEventListener("message", () => {
          void refreshStatus({ fetchManifest: false });
        });
      }
    } catch (_error) {
      channel = null;
    }
    if (typeof window.addEventListener === "function") {
      window.addEventListener("storage", (event) => {
        if (event && event.key === STORAGE_NOTIFY_KEY) {
          void refreshStatus({ fetchManifest: false });
        }
      });
      window.addEventListener("online", () => {
        if (controls()) void refreshStatus({ fetchManifest: true, forceManifest: true });
      });
      window.addEventListener("offline", () => {
        if (controls()) void refreshStatus({ fetchManifest: false });
      });
      if (typeof window.addEventListener === "function") {
        window.addEventListener("pageshow", () => {
          if (controls()) void refreshStatus({ fetchManifest: false });
        });
      }
    }
    const shouldFetchManifest = isOnline();
    initializing = refreshStatus({ fetchManifest: shouldFetchManifest })
      .catch(() => refreshStatus({ fetchManifest: false }))
      .then((status) => {
        initializing = null;
        return status;
      });
    return initializing;
  }

  function whenDocumentReady(callback) {
    if (typeof document === "undefined") return;
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", callback, { once: true });
    } else {
      callback();
    }
  }

  whenDocumentReady(() => {
    if (controls()) {
      void init();
    } else if (typeof document !== "undefined") {
      // Settings panel markup can be wired after the shell loads.
      const observer = new MutationObserver(() => {
        if (controls() && !initialized) {
          observer.disconnect();
          void init();
        }
      });
      observer.observe(document.documentElement, { childList: true, subtree: true });
    }
  });

  const api = {
    MANIFEST_URL,
    PACK_STORE,
    PACK_KEY,
    METADATA_KEY,
    UNAVAILABLE_MESSAGE,
    init,
    refresh: refreshStatus,
    install,
    cancel,
    remove,
    getEngine,
    handleRequest,
    fetchManifest,
    availableStorageBytes,
    readStoredPack,
    formatBytes,
    getStatus: () => lastStatus,
    _internal: {
      decodePackBuffer,
      sha256Hex,
      buildStatus,
      validateManifest,
      storedRecordValid,
    },
  };
  return Object.freeze(api);
});
