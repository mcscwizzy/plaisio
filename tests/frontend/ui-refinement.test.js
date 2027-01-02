const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const narrativeExplorer = require("../../bhf_web/static/narrative-explorer.js");

const indexSource = fs.readFileSync("bhf_web/templates/index.html", "utf8");
const styleSource = fs.readFileSync("bhf_web/static/style.css", "utf8");
const guideCss = fs.readFileSync("bhf_web/static/styles/guide.css", "utf8");
const swSource = fs.readFileSync("bhf_web/static/sw.js", "utf8");
const companionSource = fs.readFileSync("bhf_web/static/study-companion.js", "utf8");
const notesSource = fs.readFileSync("bhf_web/static/htmx-study-panels.js", "utf8");
const userGuideSource = fs.readFileSync("bhf_web/static/user-guide.js", "utf8");
const appSource = fs.readFileSync("bhf_web/app.py", "utf8");

test("settings present seven ordered task sections while preserving existing controls", () => {
  const sections = [...indexSource.matchAll(/data-settings-section="([^"]+)"/g)].map((match) => match[1]);
  assert.deepEqual(sections, ["reading", "study", "translations", "offline", "backup", "help", "advanced"]);
  for (const title of [
    "Reading &amp; Appearance",
    "Study &amp; Research",
    "Bible Translations",
    "Offline &amp; Storage",
    "Data &amp; Backup",
    "Help &amp; About",
    "Advanced",
  ]) {
    assert.ok(indexSource.includes(title), `missing settings section ${title}`);
  }
  for (const hook of [
    'data-testid="mobile-reader-appearance"',
    'data-testid="mobile-theme-toggle"',
    'data-testid="mobile-reader-mode-toggle"',
    'data-testid="library-manage-translations"',
    'data-testid="library-import-bible"',
    'data-testid="pwa-install"',
    'data-testid="pwa-update"',
    'data-testid="offline-storage"',
    'data-testid="offline-readiness"',
    'data-testid="offline-clear-caches"',
    'data-testid="offline-snapshot-export"',
    'data-testid="offline-snapshot-import"',
    'data-testid="offline-pack-study"',
    'data-testid="offline-pack-maps"',
    'data-testid="offline-pack-sources"',
    'data-testid="offline-pack-podcast-research"',
    'data-testid="lexicon-offline-manager"',
    'data-testid="study-vault-export"',
    'data-testid="study-vault-import"',
    'data-testid="offline-sync-retry"',
    'data-backup-now',
    'data-backup-location',
    'data-backup-reconnect',
    'data-backup-destination',
    'data-local-storage-status',
    'data-auto-backup-status',
    'data-backup-pending-status',
    'data-backup-encryption-status',
    'data-auto-backup-explanation',
  ]) {
    assert.ok(indexSource.includes(hook), `settings lost existing hook ${hook}`);
  }
  assert.ok(indexSource.includes("data-lexicon-offline-status"));
  assert.ok(indexSource.includes('id="lexicon-offline-privacy"'));
  assert.ok(indexSource.includes("data-offline-snapshot-file"));
  assert.ok(indexSource.includes("data-data-protection-dialog"));
  assert.ok(indexSource.includes("Your personal study data belongs to you. Choose where PLAISIO stores your backups."));
  assert.ok(indexSource.includes("Continue without an external backup"));
  assert.equal(indexSource.includes("data-vault-onedrive-connect"), false);
  assert.equal(indexSource.includes("data-vault-cloudkit-connect"), false);
  assert.equal(indexSource.includes("data-vault-onedrive-sync"), false);
  assert.equal(indexSource.includes("data-vault-cloudkit-sync"), false);
  assert.equal(indexSource.includes("Cloud vault sync"), false);
  assert.ok(indexSource.indexOf("data-settings-section=\"backup\"") < indexSource.indexOf("data-settings-section=\"help\""));
  assert.ok(indexSource.indexOf("data-settings-section=\"help\"") < indexSource.indexOf("data-settings-section=\"advanced\""));
});

test("settings expose only implemented Study Companion preferences and version information", () => {
  assert.match(indexSource, /data-companion-auto-open-toggle/);
  assert.match(indexSource, /data-companion-text-size-toggle/);
  assert.match(indexSource, /data-app-version/);
  assert.match(indexSource, /\{\{ app_version \}\}/);
  assert.match(appSource, /app_version_file = Path\(__file__\)\.resolve\(\)\.parent\.parent \/ "VERSION"/);
  assert.match(indexSource, /href="\/sources"/);
  assert.match(indexSource, /Font licenses/);
  assert.match(userGuideSource, /bhf-companion-auto-open/);
  assert.match(userGuideSource, /bhf-companion-text-size/);
  assert.match(companionSource, /COMPANION_AUTO_OPEN_KEY = "bhf-companion-auto-open"/);
  assert.match(companionSource, /companionAutoOpenEnabled\(\)/);
});

test("built-in guide contains all sixteen required expandable topics and offline assets", () => {
  const sections = [...indexSource.matchAll(/data-guide-section="([^"]+)"/g)].map((match) => match[1]);
  assert.equal(sections.length, 16);
  assert.equal(new Set(sections).size, 16);
  for (const label of [
    "Getting Started",
    "Reading Scripture",
    "Importing Bible Translations",
    "Using the Study Companion",
    "Exploring Biblical Narrative",
    "Research Library and Collections",
    "Word Study and the Interlinear Lexicon",
    "Comparing Translations",
    "Archaeology and Biblical Maps",
    "Podcast Research",
    "Research Trails",
    "Personal Notes and Highlights",
    "HEAR Journals",
    "Offline Reading and Research",
    "Backing Up and Restoring Personal Study Data",
    "Reader Accessibility",
  ]) {
    assert.ok(indexSource.includes(label), `guide missing topic ${label}`);
  }
  assert.match(indexSource, /id="plaisio-guide-dialog"/);
  assert.match(indexSource, /data-open-user-guide data-testid="settings-user-guide-shortcut"/);
  assert.match(indexSource, /data-open-user-guide data-testid="settings-user-guide"/);
  assert.match(indexSource, /<details class="guide-section"[^>]*data-guide-section="getting-started" open>/);
  assert.match(indexSource, /Insert optional HEAR prompts/);
  assert.match(indexSource, /Invalid or incompatible files are rejected before anything changes/);
  for (const image of ["reading.png", "study-companion.png", "research.png", "my-study.png", "backup.png"]) {
    const file = path.join("bhf_web/static/guide", image);
    assert.ok(fs.existsSync(file), `missing guide image ${image}`);
    const stat = fs.statSync(file);
    assert.ok(stat.size > 5000, `guide image ${image} looks empty`);
    assert.ok(indexSource.includes(`/guide/${image}`), `guide does not use ${image}`);
    assert.ok(swSource.includes(`"/static/guide/${image}"`), `service worker missing unversioned ${image}`);
    assert.ok(swSource.includes(`"/static/guide/${image}?v=20261231ui1"`), `service worker missing versioned ${image}`);
  }
  assert.ok(indexSource.includes("static_asset('/guide/reading.png') }}?v=20261231ui1"));
  assert.match(userGuideSource, /function openGuide/);
  assert.match(userGuideSource, /function closeGuide/);
  assert.match(userGuideSource, /data-guide-jump/);
});

test("guide and refinement assets are imported and precached for offline upgrades", () => {
  assert.ok(styleSource.includes('./styles/guide.css?v=20261231ui1'));
  assert.ok(swSource.includes('const CACHE_VERSION = "v92"'));
  for (const asset of [
    "/static/styles/guide.css?v=20261231ui1",
    "/static/styles/guide.css",
    "/static/backup-restore.js?v=20261231ui1",
    "/static/backup-restore.js",
    "/static/data-backup.js?v=20270101data1",
    "/static/data-backup.js",
    "/static/user-guide.js?v=20261231ui1",
    "/static/user-guide.js",
    "/static/offline/db.js?v=20261231ui1",
    "/static/htmx-study-panels.js?v=20261231ui1",
    "/static/narrative-explorer.js?v=20261231ui1",
    "/static/study-companion.js?v=20261231ui1",
    "/static/pwa.js?v=20261231ui1",
  ]) {
    assert.ok(swSource.includes(`"${asset}"`), `service worker missing ${asset}`);
  }
  const dbSource = fs.readFileSync("bhf_web/static/offline/db.js", "utf8");
  assert.match(dbSource, /async function replaceSnapshot/);
});

test("backup and restore dialog explains merge and replace with validation and device-local data", () => {
  assert.match(indexSource, /id="backup-restore-dialog"/);
  assert.match(indexSource, /data-last-backup-status/);
  assert.match(indexSource, /Last successful backup/);
  assert.match(indexSource, /Backup contents/);
  assert.match(indexSource, /Back Up Now/);
  assert.match(indexSource, /Restore from Backup/);
  assert.match(indexSource, /name="backup-restore-mode" value="merge" checked/);
  assert.match(indexSource, /name="backup-restore-mode" value="replace"/);
  assert.match(indexSource, /Merge \(recommended\)/);
  assert.match(indexSource, /Deletes personal study records currently on this device/);
  assert.match(indexSource, /PLAISIO does not upload personal study data to its own servers or accounts/);
  assert.match(indexSource, /iCloud Drive, OneDrive, Google Drive, or Dropbox/);
  assert.match(indexSource, /data-backup-restore-error/);
  assert.match(indexSource, /data-backup-contents-list/);
  assert.ok(indexSource.includes("HEAR Journals"));
  assert.ok(indexSource.includes("Saved Passages"));
});

test("My Study navigation and note tools preserve existing personal study hooks", () => {
  for (const section of ["notes", "hear", "highlights", "saved"]) {
    assert.ok(indexSource.includes(`data-my-study-nav="${section}"`), `missing My Study nav ${section}`);
  }
  for (const label of ["Notes", "HEAR Journals", "Highlights", "Saved Passages"]) {
    assert.ok(indexSource.includes(label), `missing My Study label ${label}`);
  }
  for (const hook of [
    'id="notes-heading"',
    'id="notes-count"',
    'data-testid="new-note-panel-button"',
    'data-testid="all-notes-button"',
    'data-testid="passage-notes-button"',
    'data-testid="hear-notes-button"',
    'id="notes-search"',
    'data-notes-filter',
    'data-notes-sort',
    'data-note-save-status',
    'id="note-editor"',
    'data-testid="note-textarea"',
    'data-insert-hear-template',
    'data-attach-note-selection',
    'data-clear-note-reference',
    'name="canonical_object_ids"',
    'data-testid="save-note-button"',
    'id="notes-list"',
    'id="highlights-list"',
    'data-highlights-search',
    'id="saved-studies-list"',
    'data-saved-studies-search',
  ]) {
    assert.ok(indexSource.includes(hook), `My Study lost hook ${hook}`);
  }
  assert.match(indexSource, /<h2 id="saved-studies-heading">Saved Passages<\/h2>/);
  assert.match(notesSource, /HEAR_JOURNAL_PATTERN = \/Highlight/);
  assert.match(notesSource, /function goToScripture/);
  assert.match(notesSource, /Open in Scripture/);
  assert.match(notesSource, /noteSaveState/);
  assert.match(notesSource, /Open \$\{referenceText\} in Scripture/);
  assert.match(notesSource, /note-badge-hear/);
  assert.match(notesSource, /function renderSavedStudies/);
  assert.match(notesSource, /data-notes-filter/);
  assert.match(notesSource, /data-notes-sort/);
});

test("Narrative Explorer accessibility and internal resource labels fall back to reader text", () => {
  assert.match(companionSource, /narrative_explorer: "Biblical Narrative"/);
  assert.match(companionSource, /browse_research: "Research Library"/);
  assert.match(companionSource, /function resourceLabelFor/);
  assert.match(companionSource, /Open Narrative Explorer for the selected passage/);
  assert.match(companionSource, /entry\.dataset\.companionResourceLabel = label/);
  assert.equal(narrativeExplorer.sourceDomainLabel("ckl"), "Evidence library");
  assert.equal(narrativeExplorer.sourceDomainLabel("unified_research"), "Research library");
  assert.equal(narrativeExplorer.sourceDomainLabel("some_internal_domain"), "Some internal domain");
  assert.equal(narrativeExplorer.sourceDomainLabel(""), "");
});

test("refinement stylesheet keeps focus visibility, touch targets, wrapping, and responsive breakpoints", () => {
  assert.match(guideCss, /:focus-visible/);
  assert.match(guideCss, /min-height: 44px/);
  assert.match(guideCss, /overflow-wrap: anywhere/);
  assert.match(guideCss, /@media \(max-width: 680px\)/);
  assert.match(guideCss, /@media \(max-width: 360px\)/);
  assert.match(guideCss, /grid-template-columns: repeat\(2, minmax\(0, 1fr\)\)/);
  assert.match(guideCss, /html\[data-theme="dark"\] \.my-study-nav-item/);
  assert.match(guideCss, /data-companion-text-size="large"/);
});
