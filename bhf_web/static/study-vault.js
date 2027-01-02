/* Shared PLAISIO encrypted-vault utilities and optional encrypted-file controls. */
(function (root, factory) {
  "use strict";
  const api = factory(root);
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
  if (root && typeof root === "object") {
    root.BHFStudyVault = api;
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

  const VAULT_FORMAT = "bhf-study-vault";
  const VAULT_VERSION = 1;
  const PBKDF2_ITERATIONS = 310000;
  const MIN_PBKDF2_ITERATIONS = 100000;
  const MAX_PBKDF2_ITERATIONS = 1000000;
  const PASSPHRASE_MIN_LENGTH = 12;
  let installed = false;

  function webCrypto(cryptoApi) {
    return cryptoApi || root?.crypto || globalThis.crypto || null;
  }

  function requireCrypto(cryptoApi) {
    const cryptoObj = webCrypto(cryptoApi);
    if (!cryptoObj?.subtle) {
      throw new Error("Encrypted backups require Web Crypto in this browser.");
    }
    return cryptoObj;
  }

  function bytesToBase64(bytes) {
    let value = "";
    for (const byte of bytes) value += String.fromCharCode(byte);
    if (typeof btoa === "function") return btoa(value);
    if (typeof Buffer !== "undefined") return Buffer.from(bytes).toString("base64");
    throw new Error("Base64 encoding is unavailable.");
  }

  function base64ToBytes(value) {
    const normalized = String(value || "");
    if (typeof atob === "function") {
      return Uint8Array.from(atob(normalized), (character) => character.charCodeAt(0));
    }
    if (typeof Buffer !== "undefined") {
      return Uint8Array.from(Buffer.from(normalized, "base64"));
    }
    throw new Error("Base64 decoding is unavailable.");
  }

  function validateIterations(iterations) {
    const value = Number(iterations);
    if (!Number.isInteger(value) || value < MIN_PBKDF2_ITERATIONS || value > MAX_PBKDF2_ITERATIONS) {
      throw new Error("This backup has unsupported encryption settings.");
    }
    return value;
  }

  function validateKdf(kdf) {
    if (!kdf || kdf.name !== "PBKDF2" || kdf.hash !== "SHA-256" || !kdf.salt) {
      throw new Error("This backup has unsupported encryption settings.");
    }
    validateIterations(kdf.iterations);
    try {
      const salt = base64ToBytes(kdf.salt);
      if (!salt.length || salt.length > 128) throw new Error("invalid salt");
    } catch (_error) {
      throw new Error("This backup has unsupported encryption settings.");
    }
    return {
      name: "PBKDF2",
      hash: "SHA-256",
      iterations: Number(kdf.iterations),
      salt: String(kdf.salt),
    };
  }

  function validateCipher(cipher) {
    if (!cipher || cipher.name !== "AES-GCM" || !cipher.iv || !cipher.ciphertext) {
      throw new Error("This backup has unsupported encryption settings.");
    }
    return cipher;
  }

  async function deriveVaultKey(passphrase, salt, usages, iterations = PBKDF2_ITERATIONS, cryptoApi = null) {
    const cryptoObj = requireCrypto(cryptoApi);
    const saltBytes = salt instanceof Uint8Array ? salt : base64ToBytes(salt);
    if (!saltBytes.length) throw new Error("This backup has unsupported encryption settings.");
    const material = await cryptoObj.subtle.importKey(
      "raw",
      new TextEncoder().encode(String(passphrase || "")),
      "PBKDF2",
      false,
      ["deriveKey"],
    );
    return cryptoObj.subtle.deriveKey(
      { name: "PBKDF2", salt: saltBytes, iterations: validateIterations(iterations), hash: "SHA-256" },
      material,
      { name: "AES-GCM", length: 256 },
      false,
      usages,
    );
  }

  async function encryptWithKey(value, cryptoKey, kdf, { cryptoApi = null } = {}) {
    const cryptoObj = requireCrypto(cryptoApi);
    const normalizedKdf = validateKdf(kdf);
    const iv = cryptoObj.getRandomValues(new Uint8Array(12));
    const plaintext = typeof value === "string" ? value : JSON.stringify(value);
    const encrypted = await cryptoObj.subtle.encrypt(
      { name: "AES-GCM", iv },
      cryptoKey,
      new TextEncoder().encode(plaintext),
    );
    return {
      kdf: normalizedKdf,
      cipher: {
        name: "AES-GCM",
        iv: bytesToBase64(iv),
        ciphertext: bytesToBase64(new Uint8Array(encrypted)),
      },
    };
  }

  async function encryptPayload(value, passphrase, { iterations = PBKDF2_ITERATIONS, cryptoApi = null } = {}) {
    const cryptoObj = requireCrypto(cryptoApi);
    const salt = cryptoObj.getRandomValues(new Uint8Array(16));
    const key = await deriveVaultKey(passphrase, salt, ["encrypt", "decrypt"], iterations, cryptoObj);
    return encryptWithKey(value, key, {
      name: "PBKDF2",
      hash: "SHA-256",
      iterations,
      salt: bytesToBase64(salt),
    }, { cryptoApi: cryptoObj });
  }

  async function decryptPayload(kdf, cipher, passphrase, { cryptoApi = null } = {}) {
    const cryptoObj = requireCrypto(cryptoApi);
    const normalizedKdf = validateKdf(kdf);
    validateCipher(cipher);
    let key;
    try {
      key = await deriveVaultKey(
        passphrase,
        normalizedKdf.salt,
        ["decrypt"],
        normalizedKdf.iterations,
        cryptoObj,
      );
    } catch (error) {
      if (/unsupported encryption settings/i.test(String(error?.message || ""))) throw error;
      throw new Error("PLAISIO could not open that vault. Check the passphrase and file.");
    }
    try {
      const decrypted = await cryptoObj.subtle.decrypt(
        { name: "AES-GCM", iv: base64ToBytes(cipher.iv) },
        key,
        base64ToBytes(cipher.ciphertext),
      );
      return new TextDecoder().decode(decrypted);
    } catch (_error) {
      throw new Error("PLAISIO could not open that vault. Check the passphrase and file.");
    }
  }

  async function decryptJsonPayload(kdf, cipher, passphrase, options = {}) {
    const text = await decryptPayload(kdf, cipher, passphrase, options);
    try {
      return JSON.parse(text);
    } catch (_error) {
      throw new Error("PLAISIO could not open that vault. Check the passphrase and file.");
    }
  }

  async function encryptSnapshot(snapshot, passphrase, options = {}) {
    const payload = await encryptPayload(snapshot, passphrase, options);
    return {
      format: VAULT_FORMAT,
      version: VAULT_VERSION,
      encrypted_at: new Date().toISOString(),
      kdf: payload.kdf,
      cipher: payload.cipher,
    };
  }

  function isLegacyVault(value) {
    return Boolean(
      value
      && typeof value === "object"
      && value.format === VAULT_FORMAT
      && Number(value.version) === VAULT_VERSION
    );
  }

  async function decryptVault(vault, passphrase, options = {}) {
    if (!isLegacyVault(vault) || !vault.kdf?.salt || !vault.cipher?.iv || !vault.cipher?.ciphertext) {
      throw new Error("This is not a supported encrypted study vault.");
    }
    validateKdf(vault.kdf);
    validateCipher(vault.cipher);
    return decryptJsonPayload(vault.kdf, vault.cipher, passphrase, options);
  }

  function safeFileDate() {
    return new Date().toISOString().slice(0, 10);
  }

  function setButtonState(button, message, label, busy) {
    if (!button) return;
    const key = button.dataset.vaultStatus;
    const labelKey = button.dataset.vaultLabel;
    const scope = button.closest(".reader-setting-action")?.parentElement || root?.document;
    const status = key ? scope?.querySelector(`[data-${key}]`) : null;
    const value = labelKey ? scope?.querySelector(`[data-${labelKey}]`) : null;
    if (status) status.textContent = message;
    if (value) value.textContent = label;
    button.disabled = Boolean(busy);
  }

  function setVaultStatus(message, label = "Ready") {
    root?.document?.querySelectorAll("[data-study-vault-status]").forEach((node) => { node.textContent = message; });
    root?.document?.querySelectorAll("[data-study-vault-label]").forEach((node) => { node.textContent = label; });
  }

  function requestPassphrase({ confirmation = false } = {}) {
    const dialog = root?.document?.querySelector("[data-study-vault-passphrase-dialog]");
    if (!dialog || typeof dialog.showModal !== "function") {
      return Promise.reject(new Error("This browser cannot securely collect a backup passphrase."));
    }
    const form = dialog.querySelector("form");
    const input = dialog.querySelector("[data-study-vault-passphrase]");
    const confirmationField = dialog.querySelector("[data-study-vault-passphrase-confirm-field]");
    const repeat = dialog.querySelector("input[data-study-vault-passphrase-confirm]");
    const error = dialog.querySelector("[data-study-vault-passphrase-error]");
    const cancel = dialog.querySelector("[data-study-vault-passphrase-cancel]");
    confirmationField.hidden = !confirmation;
    repeat.required = confirmation;
    input.value = "";
    repeat.value = "";
    error.textContent = "";
    return new Promise((resolve) => {
      const finish = (value) => {
        form.removeEventListener("submit", submit);
        cancel.removeEventListener("click", cancelDialog);
        dialog.removeEventListener("cancel", cancelDialog);
        if (dialog.open) dialog.close();
        resolve(value);
      };
      const cancelDialog = (event) => {
        event?.preventDefault?.();
        finish(null);
      };
      const submit = (event) => {
        event.preventDefault();
        if (input.value.length < PASSPHRASE_MIN_LENGTH) {
          error.textContent = "Use a passphrase with at least 12 characters.";
          return;
        }
        if (confirmation && input.value !== repeat.value) {
          error.textContent = "Passphrases did not match.";
          return;
        }
        finish(input.value);
      };
      form.addEventListener("submit", submit);
      cancel.addEventListener("click", cancelDialog);
      dialog.addEventListener("cancel", cancelDialog);
      dialog.showModal();
      input.focus();
    });
  }

  function downloadText(value, filename, mimeType = "application/json") {
    const document = root?.document;
    if (!document) throw new Error("File download is unavailable.");
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([value], { type: mimeType }));
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    root.setTimeout?.(() => URL.revokeObjectURL(link.href), 1000);
  }

  async function currentSnapshot() {
    if (root?.BHFDataBackup?.currentSnapshot) {
      return root.BHFDataBackup.currentSnapshot();
    }
    const offlineDb = root?.BHFOfflineDB;
    if (typeof offlineDb?.exportSnapshot !== "function") {
      throw new Error("Local study records are unavailable.");
    }
    return offlineDb.exportSnapshot();
  }

  async function createEncryptedDownload(button) {
    if (!root?.crypto?.subtle && !webCrypto()?.subtle) {
      throw new Error("Encrypted study vaults require Web Crypto in this browser.");
    }
    const passphrase = await requestPassphrase({ confirmation: true });
    if (!passphrase) return;
    setButtonState(button, "Encrypting vault...", "Working", true);
    try {
      const vault = await encryptSnapshot(await currentSnapshot(), passphrase);
      downloadText(JSON.stringify(vault, null, 2), `bhf-study-vault-${safeFileDate()}.bhfvault`, "application/json");
      setButtonState(button, "Encrypted study vault downloaded", "Export", false);
    } catch (error) {
      setButtonState(button, error.message || "Vault export failed", "Retry", false);
    }
  }

  async function restoreEncryptedVault(file, button) {
    const offlineDb = root?.BHFOfflineDB;
    if (!file || !offlineDb) return;
    const passphrase = await requestPassphrase();
    if (!passphrase) return;
    setButtonState(button, "Opening encrypted vault...", "Working", true);
    try {
      const snapshot = await decryptVault(JSON.parse(await file.text()), passphrase);
      const result = await offlineDb.mergeSnapshot(snapshot);
      const conflictText = result.conflicts?.length ? `; ${result.conflicts.length} conflict copy/copies kept` : "";
      setButtonState(button, `${result.imported_count} records merged${conflictText}`, "Import", false);
    } catch (error) {
      setButtonState(button, error.message || "Vault restore failed", "Retry", false);
    }
  }

  function markdownForSnapshot(snapshot) {
    const stores = snapshot?.stores || {};
    const notes = Array.isArray(stores.notes) ? stores.notes : [];
    const studies = Array.isArray(stores.savedStudies) ? stores.savedStudies : [];
    const highlights = Array.isArray(stores.highlights) ? stores.highlights : [];
    const heading = `# PLAISIO Studies and Notes\n\nExported ${new Date().toLocaleString()}\n`;
    const noteText = notes.map((note) => `## Note: ${note.book || "General"}${note.chapter ? ` ${note.chapter}` : ""}\n\n${note.body || ""}\n\n${note.selected_text ? `> ${note.selected_text}\n` : ""}`).join("\n");
    const studyText = studies.map((study) => `## ${study.title || "Saved study"}\n\n${study.book || ""} ${study.chapter || ""}${study.start_verse ? `:${study.start_verse}${study.end_verse && study.end_verse !== study.start_verse ? `-${study.end_verse}` : ""}` : ""}\n\n${study.answer || ""}\n\n${study.personal_notes ? `### Personal notes\n\n${study.personal_notes}\n` : ""}`).join("\n");
    const highlightText = highlights.map((highlight) => `- ${highlight.book} ${highlight.chapter}:${highlight.start_verse}${highlight.end_verse !== highlight.start_verse ? `-${highlight.end_verse}` : ""} — ${highlight.selected_text || "highlight"}`).join("\n");
    return `${heading}\n${noteText ? `# Notes\n\n${noteText}\n` : ""}${studyText ? `# Saved studies\n\n${studyText}\n` : ""}${highlightText ? `# Highlights\n\n${highlightText}\n` : ""}`;
  }

  async function shareReadableCopy(button) {
    if (typeof root?.BHFOfflineDB?.exportSnapshot !== "function") {
      throw new Error("Offline records are unavailable.");
    }
    setButtonState(button, "Preparing readable copy...", "Working", true);
    try {
      const markdown = markdownForSnapshot(await root.BHFOfflineDB.exportSnapshot());
      if (root?.navigator?.share) {
        await root.navigator.share({ title: "PLAISIO Studies and Notes", text: markdown });
        setButtonState(button, "Shared a readable copy", "Share", false);
      } else {
        downloadText(markdown, `bhf-studies-notes-${safeFileDate()}.md`, "text/markdown");
        setButtonState(button, "Downloaded readable copy", "Share", false);
      }
    } catch (error) {
      if (error?.name === "AbortError") {
        setButtonState(button, "Share cancelled", "Share", false);
      } else {
        setButtonState(button, error.message || "Share failed", "Retry", false);
      }
    }
  }

  function wireVaultControls() {
    const document = root?.document;
    if (!document) return;
    const exportButton = document.querySelector("[data-study-vault-export]");
    const importButton = document.querySelector("[data-study-vault-import]");
    const shareButton = document.querySelector("[data-study-vault-share]");
    const unifiedInput = document.querySelector("[data-offline-snapshot-file]");
    exportButton?.addEventListener("click", () => {
      createEncryptedDownload(exportButton).catch((error) => setButtonState(exportButton, error.message || "Vault export failed", "Retry", false));
    });
    importButton?.addEventListener("click", () => {
      if (unifiedInput) {
        unifiedInput.click();
        return;
      }
      const input = document.createElement("input");
      input.type = "file";
      input.accept = ".bhfvault,application/json";
      input.hidden = true;
      input.addEventListener("change", () => {
        const file = input.files?.[0];
        if (file) {
          restoreEncryptedVault(file, importButton).catch((error) => setButtonState(importButton, error.message || "Vault restore failed", "Retry", false));
        }
      });
      input.click();
    });
    shareButton?.addEventListener("click", () => {
      shareReadableCopy(shareButton).catch((error) => setButtonState(shareButton, error.message || "Share failed", "Retry", false));
    });
  }

  function install() {
    if (installed) return;
    installed = true;
    wireVaultControls();
  }

  return Object.freeze({
    VAULT_FORMAT,
    VAULT_VERSION,
    PBKDF2_ITERATIONS,
    MIN_PBKDF2_ITERATIONS,
    MAX_PBKDF2_ITERATIONS,
    PASSPHRASE_MIN_LENGTH,
    bytesToBase64,
    base64ToBytes,
    validateIterations,
    validateKdf,
    validateCipher,
    deriveVaultKey,
    encryptWithKey,
    encryptPayload,
    decryptPayload,
    decryptJsonPayload,
    encryptSnapshot,
    decryptVault,
    isLegacyVault,
    requestPassphrase,
    downloadText,
    safeFileDate,
    markdownForSnapshot,
    shareReadableCopy,
    createEncryptedDownload,
    restoreEncryptedVault,
    install,
  });
});
