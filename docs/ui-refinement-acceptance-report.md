# PLAISIO UI refinement acceptance report

Date: 2026-12-31
Branch: `fix/research-navigation-duplicates` (existing draft PR #144 against `preview`)

This report records the seven-phase UI and UX refinement delivered in PR #144:
GUI cleanup, the built-in **How to Use PLAISIO** guide, simplified Backup &
Restore, redesigned Settings, restructured My Study navigation, responsive and
accessibility polish, and acceptance verification.

## Scope and preserved boundaries

- No scholarly content, CKL JSON records, NE-9C curation records, NE-10 passage
  bridge records, source identities, provenance, or Tyndale Open Study Notes
  data were changed.
- Retired BHF Commentary generation and `/api/bhf-commentary` HTTP 410
  compatibility behavior are unchanged.
- No new podcast ingestion was started. Podcast research routes, PRI tests, and
  the Research Library source integration continue to work.
- No accounts, cloud storage, push notifications, browser dependencies, backend
  service providers, or database/schema migrations were added.
- Personal study records remain device-local. Existing record IDs, IndexedDB
  stores, and editing behavior are preserved.
- Existing release gates, validation workflow, CKL checks, and browser test
  suites were not weakened or skipped.

## Phase 1 — GUI cleanup and research navigation

- Preserved the earlier duplicate destination fixes in Explore subjects,
  Research Library collections, and tools.
- Added human-readable fallback labels in `study-companion.js` for internal
  resource IDs that previously appeared as raw IDs or the generic "Study
  Resource" header.
- The primary narrative card now announces **"Open Narrative Explorer for the
  selected passage"** in Explore mode and keeps **"Open Dig Deeper for the
  selected passage"** in Passage mode, with matching visible labels.
- `narrative-explorer.js` expands source labels and exports `sourceDomainLabel()`
  so `ckl`, `maps`, `archaeology`, and `unified_research` render as readable
  reader text instead of internal keys.
- Reconciled shared asset versions to `20261231ui1`, added the refinement
  stylesheet and new scripts to the service worker, and bumped the offline shell
  cache to `bhf-shell-v91` / `bhf-static-v91`.
- All seven canonical Explore subjects remain present, unique, and reachable.

## Phase 2 — Built-in "How to Use PLAISIO" guide

- Added a polished, accessible, offline `<dialog id="plaisio-guide-dialog">`
  reachable from Settings (including the Settings introduction shortcut) and
  through **More → Settings**.
- Includes sixteen expandable sections: Getting Started, Reading Scripture,
  Importing Bible Translations, Using the Study Companion, Exploring Biblical
  Narrative, Research Library and Collections, Word Study and the Interlinear
  Lexicon, Comparing Translations, Archaeology and Biblical Maps, Podcast
  Research, Research Trails, Personal Notes and Highlights, HEAR Journals,
  Offline Reading and Research, Backing Up and Restoring Personal Study Data,
  and Reader Accessibility.
- Uses short practical instructions, real generated screenshots stored under
  `bhf_web/static/guide/`, topic jump links, native disclosure controls, a
  labelled close button, and focus restoration to the opening control.
- Guide scripts, styles, and screenshots are precached by the service worker so
  the guide works offline. No unimplemented features are described.

## Phase 3 — Backup & Restore

- Added a new `BHFBackup` module (`bhf_web/static/backup-restore.js`) and
  integrated it with the existing offline snapshot architecture in `pwa.js`
  and `offline/db.js`.
- Settings now shows **Last successful backup** (when known), **Backup
  contents** counts (notes, highlights, saved passages, HEAR journals, map
  studies), **Create Backup**, and **Restore Backup**, plus a device-local
  explanation.
- Backups cover notes, highlights, saved passages, HEAR journals, and map
  studies. They intentionally exclude downloaded translations, offline packs,
  caches, and provider credentials.
- Restores validate the file before any data changes. Malformed, invalid, or
  incompatible backups show an error and leave records untouched.
- Valid backups open a preview dialog with a contents summary and two explicit
  modes: **Merge (recommended)**, which uses transactional `mergeSnapshot` and
  retains newer local data and conflict copies; and **Replace**, which uses the
  new transactional `replaceSnapshot` after an explicit warning.
- Schema version 1 and schema-less legacy snapshots remain compatible.
- The existing optional encrypted `.bhfvault` export/import controls were
  preserved under the Backup & Restore section.

### Backup & Restore safety remediation (follow-up review)

A focused safety review of Phase 3 found and corrected these issues without
redesigning the interface:

- **Validation gaps** — snapshots with an empty `stores` object, schema-2
  backups missing required stores, invalid or whitespace/control-character record
  IDs, duplicate record IDs, records missing required fields, malformed
  tombstones, unknown stores, and metadata-only legacy snapshots could pass
  validation or fail only after writes began. `backup-restore.js` now validates
  the app/schema envelope, non-empty personal-study contents, complete schema-2
  portable stores, valid/unique IDs, required record fields, and tombstone
  consistency before any write. Schema-1 and schema-less backups remain
  compatible when they contain at least one valid portable store; legacy
  `metadata` entries are accepted and ignored.
- **Non-transactional restore and destructive legacy Replace** — `mergeSnapshot`
  previously wrote records across separate transactions, so a mid-restore error
  could leave a partial merge. `replaceSnapshot` cleared every snapshot store
  even when a legacy schema-1 backup omitted that store, treating absence as
  permission to delete local data. Merge, Replace, and import now validate first
  and complete in one readwrite IndexedDB transaction with explicit abort on
  synchronous and asynchronous failures. Errors state that the restore was
  rolled back and no records were changed. Legacy backups replace or merge only
  the portable stores they contain; omitted stores are preserved locally.
- **Offline installation state mixed into backups** — exported and restored
  `metadata` included device-local `pack:*` installation entries, which could
  import false pack status or clear/replace existing translation, research, map,
  and Lexicon pack installations during Replace. Exports now contain only the
  six portable personal-study stores (`notes`, `highlights`, `savedStudies`,
  `mapStudies`, `mutationQueue`, `tombstones`). Restores never write or clear
  `metadata`, `translations`, `lexiconPack`, caches, or other device-local
  stores; existing pack installation state is preserved.
- **Restore dialog and view refresh gaps** — the dialog could be dismissed by
  Escape, backdrop click, close/cancel controls, or started twice while a
  restore was pending, and open My Study panels were not refreshed after a
  successful restore. While restoring, the dialog now locks its controls,
  blocks dismissal and duplicate submissions, and exposes `data-restore-state`
  plus `aria-busy`. Failure keeps the dialog open with the rollback message and
  re-enabled controls for retry; success closes the dialog, reports the restored
  count and mode, refreshes Notes, Highlights, and Saved Passages views through
  `BHFStudyPanels.refreshPersonalStudyViews()`, and dispatches
  `bhf:backup-restored`. Post-commit UI refresh errors no longer report a
  committed restore as failed.

## Phase 4 — Settings redesign

Settings is now organized into seven ordered task sections:

1. **Reading & Appearance** — Scripture appearance (font, size, line spacing),
   Theme, Reader mode.
2. **Study & Research** — implemented Study Companion preferences: open on verse
   selection and larger Study Companion text.
3. **Bible Translations** — manage/install translations and import a Bible.
4. **Offline & Storage** — offline readiness, offline storage, clear caches,
   study/maps/sources/podcast research packs, and the optional Offline Lexicon
   manager with its privacy note.
5. **Backup & Restore** — summarized backup state and restore workflow.
6. **Help & About** — guide shortcut, application version from `VERSION`,
   sources/attribution, font licenses, privacy statement.
7. **Advanced** — existing offline refresh/sync controls, encrypted study vault
   and cloud-sync details, and other advanced diagnostics behind progressive
   disclosure.

All existing settings hooks and test IDs used by offline, PWA, translation,
lexicon, mobile layout, and vault tests were retained. A final preview CI run
caught that the Settings translation action had been renamed from the documented
**Manage translations** label while an existing mobile-layout test still checked
that text; the visible label was restored without changing or weakening the test.
A later CI run exposed a stale header read in the existing Phase 6F Selenium
research-discovery test; its back-navigation check now waits for the header text
through the browser DOM and keeps the same assertion.

## Phase 5 — My Study and personal study

- Added a My Study sub-navigation: **Notes**, **HEAR Journals**, **Highlights**,
  and **Saved Passages**.
- Notes gain a three-way view switcher (all/passage/HEAR), search, filter, sort
  controls (newest, oldest, Scripture reference), HEAR detection and badges,
  previews, save-state confirmation (`data-note-save-state`), edit/delete
  actions, and direct **Open in Scripture** links.
- Highlights and Saved Passages gain search, Scripture reference buttons, empty
  states, and **Open in Scripture** actions that return to the Bible reader at
  the right passage.
- Existing note editor, HEAR prompt insertion, canonical object inputs,
  attachment controls, record IDs, and storage behavior are unchanged. No
  database migrations were added.

## Phase 6 — Responsive, visual, and accessibility polish

- Preserved PLAISIO's light/dark visual identity, typography, and palette.
- Added `bhf_web/static/styles/guide.css` imported last so refinement styles
  layer over existing styles without editing existing stylesheets.
- Added visible keyboard focus styles, large touch targets (at least 44 px for
  new controls on coarse/mobile layouts), text wrapping (`overflow-wrap:
  anywhere`), responsive rules down to 320 px, and dark-theme overrides so
  custom buttons and My Study navigation keep sufficient contrast.
- Verified layouts at 320, 375, 390, 430, 768, 1024, and 1440 px widths with no
  horizontal overflow in Settings, Guide, My Study sub-navigation, notes pane,
  or document.
- Existing reader accessibility tests continue to verify 48 px Scripture text,
  200% browser zoom equivalent (720 CSS px viewport), keyboard focus, and
  light/dark readability.
- Reader position and appearance preferences remain unchanged.

## Phase 7 — Screenshots, tests, and acceptance

### Screenshots

Before screenshots were captured from the baseline commit; after screenshots and
guide images were captured from the refined build using isolated synthetic local
study data and no browser console or page errors.

| Interface | Before | After |
| --- | --- | --- |
| Settings desktop light | [before](screenshots/ui-refinement/before/settings-desktop-light.png) | [after](screenshots/ui-refinement/after/settings-desktop-light.png) |
| Settings desktop dark | [before](screenshots/ui-refinement/before/settings-desktop-dark.png) | [after](screenshots/ui-refinement/after/settings-desktop-dark.png) |
| Settings mobile light | [before](screenshots/ui-refinement/before/settings-mobile-light.png) | [after](screenshots/ui-refinement/after/settings-mobile-light.png) |
| Settings mobile dark | [before](screenshots/ui-refinement/before/settings-mobile-dark.png) | [after](screenshots/ui-refinement/after/settings-mobile-dark.png) |
| My Study desktop light | [before](screenshots/ui-refinement/before/my-study-desktop-light.png) | [after](screenshots/ui-refinement/after/my-study-desktop-light.png) |
| My Study desktop dark | [before](screenshots/ui-refinement/before/my-study-desktop-dark.png) | [after](screenshots/ui-refinement/after/my-study-desktop-dark.png) |
| My Study mobile light | [before](screenshots/ui-refinement/before/my-study-mobile-light.png) | [after](screenshots/ui-refinement/after/my-study-mobile-light.png) |
| My Study mobile dark | [before](screenshots/ui-refinement/before/my-study-mobile-dark.png) | [after](screenshots/ui-refinement/after/my-study-mobile-dark.png) |

Additional after screenshots:

- My Study HEAR, Highlights, and Saved Passages desktop views:
  [HEAR](screenshots/ui-refinement/after/my-study-hear-desktop-light.png),
  [Highlights](screenshots/ui-refinement/after/my-study-highlights-desktop-light.png),
  [Saved](screenshots/ui-refinement/after/my-study-saved-desktop-light.png)
- Backup & Restore desktop/mobile light and dark:
  [desktop light](screenshots/ui-refinement/after/backup-desktop-light.png),
  [desktop dark](screenshots/ui-refinement/after/backup-desktop-dark.png),
  [mobile light](screenshots/ui-refinement/after/backup-mobile-light.png),
  [mobile dark](screenshots/ui-refinement/after/backup-mobile-dark.png)
- Built-in guide desktop/mobile light and dark:
  [desktop light](screenshots/ui-refinement/after/guide-desktop-light.png),
  [desktop dark](screenshots/ui-refinement/after/guide-desktop-dark.png),
  [mobile light](screenshots/ui-refinement/after/guide-mobile-light.png),
  [mobile dark](screenshots/ui-refinement/after/guide-mobile-dark.png)
- Guide illustrations: `bhf_web/static/guide/reading.png`,
  `study-companion.png`, `research.png`, `my-study.png`, `backup.png`.

### Automated verification

All commands were run from the repository root with the project virtual
environment and `PYTHONPATH=.`.

| Command | Result |
| --- | --- |
| `node --test tests/frontend/*.test.js` | 409 passed, 0 failed (final revision) |
| `pytest -q tests/test_web_app.py tests/test_lexicon_lx6.py tests/test_lexicon_lx7.py tests/test_narrative_explorer_ui_config.py` | 100 passed, 55 existing conditional skips, 0 failed; 4 subtests passed |
| `pytest -q tests/test_ckp2_study_db_performance.py tests/test_ckp3_inventory_signature.py tests/test_ckp3_projection_performance.py tests/test_ckp3_provider_acquisition.py tests/test_ckp4_research_index.py tests/test_ckp5_storage_and_scripture.py tests/test_podcast_research_pri10a.py tests/test_podcast_research_pri10b.py` | 60 passed, 0 failed |
| `pytest -q tests/test_unified_research_performance.py tests/test_podcast_research_pri9.py` | 28 passed, 0 failed |
| `pytest -q tests/playwright/test_ui_refinement.py tests/playwright/test_research_navigation_duplicates.py tests/playwright/test_reader_accessibility_refinements.py` | 11 passed, 0 failed |
| `pytest -q tests/playwright/test_backup_restore_safety.py tests/playwright/test_ui_refinement.py::test_backup_restore_round_trip_merge_replace_and_invalid_rejection` | 6 passed, 0 failed (final revision) |
| `pytest -q tests/playwright/test_podcast_research_pri9.py tests/playwright/test_lexicon_lx7.py::test_lx7_john_1_1_distinct_logos_chooser_confirmation_modes_and_screenshots` | 2 passed, 0 failed |
| `python tools/capture_ui_refinement.py` | exit 0, no browser console/page errors |

New regression coverage added:

- `tests/frontend/ui-refinement.test.js` — Settings sections/hooks, Study
  preferences/version, 16 guide topics and offline assets, backup/restore markup,
  My Study hooks, Narrative Explorer labels, responsive/accessibility CSS.
- `tests/frontend/backup-restore.test.js` — schema 2 and legacy schema 1
  validation, empty/incomplete/unknown-store rejection, invalid and duplicate
  record IDs, required fields and tombstones, legacy omitted-store acceptance,
  contents/HEAR counting, last backup metadata, and merge/replace routing.
- `tests/frontend/study-companion-context.test.js` — accessible Explore and
  Passage narrative card labels.
- `tests/playwright/test_backup_restore_safety.py` — rejection before writes for
  empty, incomplete, invalid-ID, duplicate-ID, and malformed snapshots; legacy
  schema-1 missing-store Replace preserving local data; offline pack,
  translation, and Lexicon state preservation plus metadata exclusion/ignore;
  mid-merge and mid-replace write failures rolling back all stores and allowing
  retry with accurate errors; restore dialog blocking Escape/backdrop/close/
  duplicate submission while pending; and restoring a device-one backup onto a
  fresh device with Notes, Highlights, and Saved Passages refreshed in place.
- `tests/playwright/test_ui_refinement.py` — settings persistence and guide
  accessibility, supported widths and touch targets, My Study navigation/filter/
  sort/note create/edit/HEAR/Scripture return, backup round trip with merge,
  replace, invalid rejection and legacy compatibility, Explore accessible labels,
  Research Library opening, and Word Study/interlinear smoke coverage.

Existing regression coverage confirmed for duplicate navigation, reader
accessibility, offline/PWA fonts and caches, Settings/offline/PWA GUI behavior,
podcast research integration, LX6/LX7 interlinear and lexicon behavior, and
CKP2–CKP5 performance/storage projections. CKP1 baseline artifacts are
unchanged.

### Not run locally in this pass

- Full Selenium GUI, Playwright WebKit/Safari/PWA, and Docker/production release
  gate suites were not run locally; the preview PR workflow runs the required
  validation, GUI, WebKit, and release checks.
- No production deployment or live-site inspection was performed. Screenshots
  come from an isolated local server with synthetic personal study data.

## Related documentation updates

- [Using the PLAISIO website and PWA](web-pwa.md) — guide, My Study navigation,
  grouped Settings, Backup & Restore behavior, and service worker cache
  `bhf-shell-v91` / `bhf-static-v91`.
- [Documentation index](README.md) — links this report.
