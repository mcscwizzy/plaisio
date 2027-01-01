const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const rootDir = path.resolve(__dirname, "../..");
const appearance = require(path.join(rootDir, "bhf_web/static/reader-appearance.js"));

const template = fs.readFileSync(path.join(rootDir, "bhf_web/templates/index.html"), "utf8");
const readerCss = fs.readFileSync(path.join(rootDir, "bhf_web/static/styles/reader.css"), "utf8");
const companionCss = fs.readFileSync(path.join(rootDir, "bhf_web/static/styles/companion.css"), "utf8");
const fontsCss = fs.readFileSync(path.join(rootDir, "bhf_web/static/styles/fonts.css"), "utf8");
const styleCss = fs.readFileSync(path.join(rootDir, "bhf_web/static/style.css"), "utf8");
const htmxSource = fs.readFileSync(path.join(rootDir, "bhf_web/static/htmx-lite.js"), "utf8");
const companionSource = fs.readFileSync(path.join(rootDir, "bhf_web/static/study-companion.js"), "utf8");
const appearanceSource = fs.readFileSync(path.join(rootDir, "bhf_web/static/reader-appearance.js"), "utf8");
const workerSource = fs.readFileSync(path.join(rootDir, "bhf_web/static/sw.js"), "utf8");
const offlineSource = fs.readFileSync(path.join(rootDir, "bhf_web/offline.py"), "utf8");
const pwaDocs = fs.readFileSync(path.join(rootDir, "docs/web-pwa.md"), "utf8");
const fontReadme = fs.readFileSync(path.join(rootDir, "bhf_web/static/fonts/README.md"), "utf8");

const FONT_FILES = [
  "literata-regular.woff2",
  "literata-italic.woff2",
  "source-serif-4-regular.woff2",
  "source-serif-4-italic.woff2",
  "lexend-regular.woff2",
  "atkinson-hyperlegible-regular.woff2",
  "atkinson-hyperlegible-italic.woff2",
  "opendyslexic-regular.woff2",
  "opendyslexic-italic.woff2",
];
const LICENSE_FILES = [
  "OFL-Literata.txt",
  "OFL-SourceSerif4.md",
  "OFL-Lexend.txt",
  "OFL-AtkinsonHyperlegible.txt",
  "OFL-OpenDyslexic.txt",
];
const NEW_FONT_IDS = [
  "literata",
  "source-serif-4",
  "lexend",
  "atkinson-hyperlegible",
  "opendyslexic",
];

function createStorage(initial = {}) {
  const values = new Map(Object.entries(initial));
  return {
    getItem(key) {
      return values.has(key) ? values.get(key) : null;
    },
    setItem(key, value) {
      values.set(key, String(value));
    },
    removeItem(key) {
      values.delete(key);
    },
  };
}

test("appearance API preserves the original font IDs and adds five self-hosted options", () => {
  assert.deepEqual(
    appearance.FONT_OPTIONS.map((option) => option.id),
    [
      "classic-serif",
      "traditional-serif",
      "modern-sans",
      "system",
      ...NEW_FONT_IDS,
    ],
  );
  assert.deepEqual(
    appearance.FONT_OPTIONS.map((option) => option.label),
    [
      "Classic Serif",
      "Traditional Serif",
      "Modern Sans Serif",
      "System",
      "Literata",
      "Source Serif 4",
      "Lexend",
      "Atkinson Hyperlegible",
      "OpenDyslexic",
    ],
  );
  for (const option of appearance.FONT_OPTIONS) {
    assert.equal(option.bundled, NEW_FONT_IDS.includes(option.id), option.id);
    assert.equal(appearance.isBundledFont(option.id), NEW_FONT_IDS.includes(option.id));
  }
  for (const [id, family] of Object.entries(appearance.FONT_LOAD_FAMILIES)) {
    assert.equal(appearance.FONT_FAMILIES[id].startsWith(`"${family}"`), true, id);
    assert.match(appearance.FONT_FAMILIES[id], /Noto (Serif|Sans) Hebrew/, id);
    assert.match(appearance.FONT_FAMILIES[id], /Noto (Serif|Sans) Greek/, id);
  }
  assert.match(fontReadme, /not treatments for dyslexia/i);
  assert.match(fontReadme, /do not guarantee/i);
  assert.match(fontReadme, /SIL Open Font License/);
  assert.match(template, /not a treatment and does not guarantee a reading result/i);
});

test("appearance limits extend Scripture size to 15-48 px while preserving saved preferences", () => {
  assert.deepEqual(appearance.LIMITS.fontSize, {min: 15, max: 48, step: 1});
  assert.deepEqual(appearance.DEFAULTS, {font: "classic-serif", fontSize: 18, lineHeight: 1.8});
  for (const fontSize of [15, 18, 24, 36, 48]) {
    assert.deepEqual(
      appearance.normalizePreferences({font: "literata", fontSize, lineHeight: 1.8}),
      {font: "literata", fontSize, lineHeight: 1.8},
    );
  }
  assert.deepEqual(
    appearance.normalizePreferences({font: "classic-serif", fontSize: 49, lineHeight: 1.8}),
    {font: "classic-serif", fontSize: 18, lineHeight: 1.8},
  );
  assert.deepEqual(
    appearance.normalizePreferences({font: "classic-serif", fontSize: 14, lineHeight: 1.8}),
    {font: "classic-serif", fontSize: 18, lineHeight: 1.8},
  );

  for (const legacy of [
    {font: "classic-serif", fontSize: 18, lineHeight: 1.8},
    {font: "traditional-serif", fontSize: 20, lineHeight: 1.9},
    {font: "modern-sans", fontSize: 24, lineHeight: 1.7},
    {font: "system", fontSize: 15, lineHeight: 2.1},
  ]) {
    const storage = createStorage({ "bhf-reader-appearance": JSON.stringify(legacy) });
    assert.deepEqual(appearance.readPreferences(storage), legacy);
  }

  const storage = createStorage();
  const saved = appearance.savePreferences(
    {font: "atkinson-hyperlegible", fontSize: 48, lineHeight: 1.8},
    storage,
  );
  assert.deepEqual(saved, {font: "atkinson-hyperlegible", fontSize: 48, lineHeight: 1.8});
  assert.deepEqual(appearance.readPreferences(storage), saved);
  assert.equal(
    appearance.preferenceSummary(saved),
    "Atkinson Hyperlegible · 48 px · 1.8 spacing",
  );
  assert.deepEqual(appearance.resetPreferences(storage), appearance.DEFAULTS);
  assert.equal(storage.getItem("bhf-reader-appearance"), null);
});

test("bundled font readiness waits for normal and italic font faces", async () => {
  const requested = [];
  const fonts = {
    load(spec) {
      requested.push(spec);
      return Promise.resolve([{}]);
    },
    ready: Promise.resolve(),
  };
  assert.equal(await appearance.whenFontReady("opendyslexic", {document: {fonts}}), true);
  assert.deepEqual(requested, [
    'normal 16px "BHF OpenDyslexic"',
    'italic 16px "BHF OpenDyslexic"',
  ]);
  requested.length = 0;
  assert.equal(await appearance.whenFontReady("system", {document: {fonts}}), false);
  assert.deepEqual(requested, []);
  assert.equal(await appearance.whenFontReady("lexend", {document: {}}), false);
});

test("appearance dialog uses an accessible native font dropdown and 15-48 px controls", () => {
  const start = template.indexOf('id="reader-appearance-dialog"');
  const end = template.indexOf("</dialog>", start);
  const dialogMarkup = template.slice(start, end);
  assert.match(dialogMarkup, /<select[^>]*data-reader-appearance-font[^>]*>/);
  assert.doesNotMatch(dialogMarkup, /type="radio"/);
  assert.doesNotMatch(dialogMarkup, /<input[^>]*value="classic-serif"/);
  const options = Array.from(
    dialogMarkup.matchAll(/<option value="([^"]+)"[^>]*>([^<]+)<\/option>/g),
  ).map((match) => ({value: match[1], label: match[2].trim()}));
  assert.deepEqual(options, appearance.FONT_OPTIONS.map((option) => ({
    value: option.id,
    label: option.label,
  })));
  assert.match(dialogMarkup, /id="reader-appearance-font-size"[^>]*min="15"[^>]*max="48"[^>]*step="1"[^>]*value="18"/);
  assert.match(dialogMarkup, /data-reader-appearance-font-size-decrease/);
  assert.match(dialogMarkup, /data-reader-appearance-font-size-increase/);
  assert.match(dialogMarkup, /data-reader-appearance-font-size-value[^>]*>18 px</);
  assert.match(dialogMarkup, /aria-valuetext="18 pixels"/);
  assert.match(dialogMarkup, /data-reader-appearance-line-height/);
  assert.match(dialogMarkup, /data-reader-appearance-preview/);
  assert.match(dialogMarkup, /data-reader-appearance-reset/);
  assert.match(dialogMarkup, /data-reader-appearance-done/);
  assert.match(template, /data-testid="reader-appearance-font"/);
});

test("desktop Study Companion minimize reuses companion state and exposes a restore control", () => {
  assert.match(companionSource, /const STATES = new Set\(\[[^\]]*"minimized"/);
  assert.match(companionSource, /minimizedFromState/);
  assert.match(companionSource, /function restoreMinimizedCompanion\(/);
  assert.match(companionSource, /minimizedFromState = previousState === "full" \? "full" : "study"/);
  assert.match(companionSource, /window\.BHFReader\?\.captureReadingAnchor/);
  assert.match(companionSource, /window\.BHFReader\?\.restoreReadingAnchor/);
  assert.match(companionSource, /classList\.toggle\("companion-minimized"/);
  assert.match(companionSource, /layoutOnlyChange = normalized === "minimized" \|\| previousState === "minimized"/);
  assert.match(companionSource, /panel\.inert = normalized === "closed" \|\| normalized === "minimized"/);
  assert.match(companionSource, /getState: \(\) => \(\{state: currentState/);

  assert.match(template, /data-companion-state-control="minimized"/);
  assert.match(template, /class="[^"]*companion-minimize-button[^"]*"[^>]*>Minimize</);
  assert.match(template, /data-companion-restore-control/);
  assert.match(template, /data-testid="companion-restore-control"/);
  assert.match(template, /aria-controls="study-panel"[^>]*hidden>Restore Study Companion</);

  assert.match(htmxSource, /captureReadingAnchor:\s*\(\) => captureVisibleReaderAppearanceAnchor\(\)/);
  assert.match(htmxSource, /restoreReadingAnchor:\s*\(anchor\) => restoreReaderAppearanceAnchor\(anchor\)/);
  assert.match(htmxSource, /function captureVisibleReaderAppearanceAnchor/);
  assert.match(htmxSource, /function restoreReaderAppearanceAnchor/);
  assert.match(htmxSource, /whenFontReady/);
  assert.match(htmxSource, /stepReaderAppearanceFontSize/);
  assert.match(htmxSource, /max:\s*48/);
  assert.match(htmxSource, /aria-valuetext/);

  assert.match(
    companionCss,
    /\.study-panel\[data-companion-state="minimized"\][\s\S]*?display:\s*none/,
  );
  assert.match(
    companionCss,
    /body\.companion-minimized \.reader-layout\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)/,
  );
  assert.match(
    companionCss,
    /body\.companion-minimized \.reader-column\s*\{[^}]*width:\s*min\(100%,\s*960px\)[^}]*margin:\s*0 auto/,
  );
  assert.match(companionCss, /body\.companion-minimized \.reader-toolbar\s*\{[^}]*position:\s*sticky/);
  assert.match(
    companionCss,
    /@media \(max-width: 900px\)\s*\{[\s\S]*?\.companion-minimize-button\s*\{\s*display:\s*none/,
  );
  assert.match(
    companionCss,
    /@media \(max-width: 900px\)\s*\{[\s\S]*?\[data-companion-restore-control\]\s*\{\s*display:\s*none !important/,
  );
});

test("self-hosted WOFF2 fonts and required license notices are present", () => {
  const fontDir = path.join(rootDir, "bhf_web/static/fonts");
  let totalBytes = 0;
  for (const file of FONT_FILES) {
    const filePath = path.join(fontDir, file);
    assert.equal(fs.existsSync(filePath), true, `missing ${file}`);
    const buffer = fs.readFileSync(filePath);
    assert.equal(buffer.subarray(0, 4).toString("latin1"), "wOF2", `${file} is not WOFF2`);
    assert.equal(buffer.length > 1000, true, `${file} is unexpectedly small`);
    totalBytes += buffer.length;
  }
  assert.equal(totalBytes < 700 * 1024, true, `font payload too large: ${totalBytes}`);
  for (const file of LICENSE_FILES) {
    const filePath = path.join(fontDir, "licenses", file);
    assert.equal(fs.existsSync(filePath), true, `missing license ${file}`);
    const text = fs.readFileSync(filePath, "utf8");
    assert.match(text, /open font license/i, file);
    assert.match(text, /copyright/i, file);
  }

  const fontFaces = Array.from(fontsCss.matchAll(/@font-face\s*\{[^}]+\}/g));
  assert.equal(fontFaces.length, 9);
  assert.doesNotMatch(fontsCss, /https?:\/\//);
  for (const file of FONT_FILES) {
    assert.match(
      fontsCss,
      new RegExp(`url\\("\\.\\./fonts/${file.replace(/\./g, "\\.")}\\?v=20261228reader1"\\) format\\("woff2"\\)`),
      file,
    );
  }
  assert.doesNotMatch(appearanceSource, /https?:\/\//);
  assert.doesNotMatch(readerCss, /https?:\/\/[^"')]*font/i);
  assert.match(styleCss, /@import url\("\.\/styles\/fonts\.css\?v=20261228reader1"\)/);
});

test("service worker and offline manifest include versioned self-hosted fonts", () => {
  assert.match(workerSource, /const CACHE_VERSION = "v90"/);
  assert.match(workerSource, /"\/static\/styles\/fonts\.css\?v=20261228reader1"/);
  for (const file of FONT_FILES) {
    assert.equal(
      workerSource.includes(`"/static/fonts/${file}?v=20261228reader1"`),
      true,
      `service worker missing ${file}`,
    );
    assert.equal(
      offlineSource.includes(`"/static/fonts/${file}"`),
      true,
      `offline manifest missing ${file}`,
    );
  }
  assert.match(offlineSource, /"\/static\/styles\/fonts\.css"/);
  assert.match(pwaDocs, /bhf-shell-v90/);
  assert.match(pwaDocs, /bhf-static-v90/);
  assert.match(pwaDocs, /20261228reader1/);
  assert.match(pwaDocs, /WOFF2 Scripture fonts/);
});

test("refresh appearance controls keep visible focus, 44 px targets, and safe wrapping", () => {
  assert.match(readerCss, /\.chapter-text\s*\{[^}]*overflow-wrap:\s*anywhere/);
  assert.match(readerCss, /\.reader-appearance-preview-text\s*\{[^}]*overflow-wrap:\s*anywhere/);
  assert.match(
    readerCss,
    /\.reader-appearance-dialog button:focus-visible,\s*\.reader-appearance-dialog select:focus-visible,\s*\.reader-appearance-dialog input:focus-visible\s*\{[^}]*outline:\s*3px solid var\(--accent\)/,
  );
  assert.match(readerCss, /\.reader-appearance-step\s*\{[^}]*width:\s*44px[^}]*min-width:\s*44px[^}]*height:\s*44px[^}]*min-height:\s*44px/);
  assert.match(readerCss, /\.reader-appearance-slider input\[type="range"\]\s*\{[^}]*height:\s*44px/);
  assert.match(readerCss, /\.reader-appearance-font-field select\s*\{[^}]*min-height:\s*44px/);
  assert.match(readerCss, /\.reader-appearance-footer button\s*\{[^}]*min-height:\s*44px/);
  assert.match(readerCss, /\.reader-toolbar select,\s*\.reader-search input\s*\{[^}]*min-height:\s*44px/);
  assert.match(readerCss, /\.reader-tab,\s*\.reader-tab-close,\s*\.reader-new-tab\s*\{[^}]*min-height:\s*44px/);
  assert.match(readerCss, /\.reader-recent-item\s*\{[^}]*min-height:\s*44px/);
  assert.match(readerCss, /\.reader-chapter-step\s*\{[^}]*min-width:\s*44px[^}]*min-height:\s*44px/);
  assert.match(companionCss, /\.companion-header-actions button:focus-visible/);
  assert.match(companionCss, /\.companion-icon-button\s*\{[^}]*width:\s*44px[^}]*min-width:\s*44px[^}]*min-height:\s*44px/);
  assert.match(companionCss, /\.companion-minimize-button\s*\{[^}]*min-width:\s*44px/);
});
