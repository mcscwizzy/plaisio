/* Framework-free Scripture reading appearance preferences. */
(function (root, factory) {
  const api = factory(root);
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.BHFReaderAppearance = Object.freeze(api);
  }
  if (root?.document?.documentElement) {
    api.applyPreferences(api.readPreferences(), root.document.documentElement);
  }
})(typeof window !== "undefined" ? window : globalThis, function (root) {
  "use strict";

  const STORAGE_KEY = "bhf-reader-appearance";
  const FONT_FAMILIES = Object.freeze({
    "classic-serif": "Georgia, \"Times New Roman\", Times, serif",
    "traditional-serif": "\"Palatino Linotype\", \"Book Antiqua\", Palatino, \"Iowan Old Style\", \"Times New Roman\", serif",
    "modern-sans": "\"Avenir Next\", \"Segoe UI\", \"Helvetica Neue\", Arial, sans-serif",
    "system": "system-ui, -apple-system, BlinkMacSystemFont, \"Segoe UI\", sans-serif",
    "literata": "\"BHF Literata\", Literata, Georgia, \"Times New Roman\", \"Noto Serif Hebrew\", \"Noto Serif Greek\", serif",
    "source-serif-4": "\"BHF Source Serif 4\", \"Source Serif 4\", \"Source Serif Pro\", Georgia, \"Times New Roman\", \"Noto Serif Hebrew\", \"Noto Serif Greek\", serif",
    "lexend": "\"BHF Lexend\", Lexend, \"Avenir Next\", \"Segoe UI\", \"Noto Sans Hebrew\", \"Noto Sans Greek\", sans-serif",
    "atkinson-hyperlegible": "\"BHF Atkinson Hyperlegible\", \"Atkinson Hyperlegible\", Verdana, \"Segoe UI\", \"Noto Sans Hebrew\", \"Noto Sans Greek\", sans-serif",
    "opendyslexic": "\"BHF OpenDyslexic\", OpenDyslexic, Verdana, \"Segoe UI\", \"Noto Sans Hebrew\", \"Noto Sans Greek\", sans-serif",
  });
  const FONT_LABELS = Object.freeze({
    "classic-serif": "Classic Serif",
    "traditional-serif": "Traditional Serif",
    "modern-sans": "Modern Sans Serif",
    "system": "System",
    "literata": "Literata",
    "source-serif-4": "Source Serif 4",
    "lexend": "Lexend",
    "atkinson-hyperlegible": "Atkinson Hyperlegible",
    "opendyslexic": "OpenDyslexic",
  });
  // Families bundled locally from pinned upstream SIL OFL releases. System
  // choices above rely on installed platform fonts and never fetch a CDN.
  const FONT_LOAD_FAMILIES = Object.freeze({
    "literata": "BHF Literata",
    "source-serif-4": "BHF Source Serif 4",
    "lexend": "BHF Lexend",
    "atkinson-hyperlegible": "BHF Atkinson Hyperlegible",
    "opendyslexic": "BHF OpenDyslexic",
  });
  const FONT_OPTIONS = Object.freeze(
    Object.keys(FONT_FAMILIES).map((id) => Object.freeze({
      id,
      label: FONT_LABELS[id],
      stack: FONT_FAMILIES[id],
      bundled: Object.prototype.hasOwnProperty.call(FONT_LOAD_FAMILIES, id),
    })),
  );
  const LIMITS = Object.freeze({
    fontSize: Object.freeze({ min: 15, max: 48, step: 1 }),
    lineHeight: Object.freeze({ min: 1.4, max: 2.2, step: 0.05 }),
  });
  const DEFAULTS = Object.freeze({
    font: "classic-serif",
    fontSize: 18,
    lineHeight: 1.8,
  });
  let memoryPreferences = { ...DEFAULTS };

  function defaultPreferences() {
    return { ...DEFAULTS };
  }

  function resolveStorage(storage) {
    if (storage !== undefined) {
      return storage;
    }
    try {
      return root?.localStorage ?? null;
    } catch (_error) {
      return null;
    }
  }

  function isAlignedToStep(value, limit) {
    const steps = (value - limit.min) / limit.step;
    return Math.abs(steps - Math.round(steps)) < 1e-6;
  }

  function normalizeNumber(value, limit, fallback) {
    if (value === null || value === undefined || value === "") {
      return fallback;
    }
    const number = Number(value);
    if (!Number.isFinite(number)) {
      return fallback;
    }
    if (number < limit.min || number > limit.max) {
      return fallback;
    }
    if (!isAlignedToStep(number, limit)) {
      return fallback;
    }
    return Number(number.toFixed(2));
  }

  function normalizePreferences(value) {
    if (!value || typeof value !== "object" || Array.isArray(value)) {
      return defaultPreferences();
    }
    const font = typeof value.font === "string"
      && Object.prototype.hasOwnProperty.call(FONT_FAMILIES, value.font)
      ? value.font
      : DEFAULTS.font;
    return {
      font,
      fontSize: normalizeNumber(value.fontSize, LIMITS.fontSize, DEFAULTS.fontSize),
      lineHeight: normalizeNumber(value.lineHeight, LIMITS.lineHeight, DEFAULTS.lineHeight),
    };
  }

  function parsePreferences(raw) {
    if (typeof raw !== "string" || !raw.trim()) {
      return defaultPreferences();
    }
    try {
      return normalizePreferences(JSON.parse(raw));
    } catch (_error) {
      return defaultPreferences();
    }
  }

  function readPreferences(storage) {
    const resolvedStorage = resolveStorage(storage);
    if (!resolvedStorage || typeof resolvedStorage.getItem !== "function") {
      return { ...memoryPreferences };
    }
    try {
      const raw = resolvedStorage.getItem(STORAGE_KEY);
      if (raw === null || raw === undefined) {
        return { ...memoryPreferences };
      }
      memoryPreferences = parsePreferences(raw);
      return { ...memoryPreferences };
    } catch (_error) {
      return { ...memoryPreferences };
    }
  }

  function savePreferences(preferences, storage) {
    const normalized = normalizePreferences(preferences);
    memoryPreferences = normalized;
    const resolvedStorage = resolveStorage(storage);
    if (resolvedStorage && typeof resolvedStorage.setItem === "function") {
      try {
        resolvedStorage.setItem(STORAGE_KEY, JSON.stringify(normalized));
      } catch (_error) {
        // Storage can be unavailable in private or restricted contexts.
      }
    }
    return { ...normalized };
  }

  function clearPreferences(storage) {
    memoryPreferences = defaultPreferences();
    const resolvedStorage = resolveStorage(storage);
    if (resolvedStorage && typeof resolvedStorage.removeItem === "function") {
      try {
        resolvedStorage.removeItem(STORAGE_KEY);
      } catch (_error) {
        // Ignore storage errors.
      }
    }
    return { ...memoryPreferences };
  }

  function applyPreferences(preferences, target = root?.document?.documentElement) {
    const normalized = normalizePreferences(preferences);
    if (!target?.style) {
      return normalized;
    }
    target.style.setProperty("--reader-font-family", FONT_FAMILIES[normalized.font]);
    target.style.setProperty("--reader-font-size", `${normalized.fontSize}px`);
    target.style.setProperty("--reader-line-height", String(normalized.lineHeight));
    if (target.dataset) {
      target.dataset.readerFont = normalized.font;
      target.dataset.readerFontSize = String(normalized.fontSize);
      target.dataset.readerLineHeight = String(normalized.lineHeight);
    }
    return normalized;
  }

  function isBundledFont(fontId) {
    return Object.prototype.hasOwnProperty.call(FONT_LOAD_FAMILIES, fontId);
  }

  function whenFontReady(fontId, options = {}) {
    const family = FONT_LOAD_FAMILIES[fontId];
    const doc = options.document || root?.document;
    const fonts = doc?.fonts;
    if (!family || !fonts || typeof fonts.load !== "function") {
      return Promise.resolve(false);
    }
    const loads = [];
    for (const style of ["normal", "italic"]) {
      try {
        loads.push(fonts.load(`${style} 16px "${family}"`));
      } catch (_error) {
        // A browser without FontFaceSet support keeps the fallback stack.
      }
    }
    if (!loads.length) {
      return Promise.resolve(false);
    }
    return Promise.all(loads)
      .then(() => (fonts.ready && typeof fonts.ready.then === "function" ? fonts.ready : true))
      .then(() => true)
      .catch(() => false);
  }

  function resetPreferences(storage, target = root?.document?.documentElement) {
    const defaults = clearPreferences(storage);
    applyPreferences(defaults, target);
    return defaults;
  }

  function preferenceSummary(preferences) {
    const normalized = normalizePreferences(preferences);
    return `${FONT_LABELS[normalized.font]} · ${normalized.fontSize} px · ${normalized.lineHeight} spacing`;
  }

  return {
    STORAGE_KEY,
    FONT_FAMILIES,
    FONT_LABELS,
    FONT_LOAD_FAMILIES,
    FONT_OPTIONS,
    LIMITS,
    DEFAULTS,
    defaultPreferences,
    normalizePreferences,
    parsePreferences,
    readPreferences,
    savePreferences,
    clearPreferences,
    applyPreferences,
    isBundledFont,
    whenFontReady,
    resetPreferences,
    preferenceSummary,
  };
});
