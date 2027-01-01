# PLAISIO GUI duplication audit and remediation

**Branch:** `fix/research-navigation-duplicates`  
**Worktree:** `../plaisio-gui-cleanup` (isolated from the podcast ingestion worktree and PR #143)  
**Base:** latest `origin/preview` (`ab08edad`)  
**Date:** 2026-12-31

## Scope

Audit and correct duplicate public-facing research entries in:

- Explore
- Subjects, Collections, and Tools
- Research Library
- Narrative Explorer research sources
- Study Companion
- Mobile navigation dock and More/Settings menu
- Desktop navigation
- Search results and category filters

Scholarly content, CKL JSON, curation records, and NE-10 passage bridge records were not changed. No CKL records were deleted or merged.

---

## Root causes

Each duplication was traced to navigation/template composition, not to the research API or projection pipeline.

### 1. Explore duplicate subject cards and subject navigation (template composition + responsive rendering)

`bhf_web/templates/index.html` contains a static Dig Deeper block with:

- a primary `Biblical Narrative` card (`data-testid="companion-narrative-explorer"`), and
- a `.companion-dig-deeper-subjects` `<nav>` with six Narrative Explorer category buttons.

In Explore mode, `study-companion.js` also rendered the seven canonical `data-companion-recommended` subject rows and the eight collection/tool rows. The `.is-explore-mode` CSS hid passage actions, study notes, and the Dig Deeper section heading, but left the static primary card and six-button subject navigation visible.

At mobile widths (≤680 px), `.companion-dig-deeper-subjects` becomes a single-column grid, making the duplicate subject labels especially visible. The six static buttons and seven Explore subject rows both appeared in the same scroll area, and "Biblical Narrative" appeared three times (primary card, Dig Deeper category button, Explore subject row).

### 2. Duplicate local editorial preview link (template composition)

The Explore catalogue template contained a static anchor:

`/research/naked-bible/editorial-preview` ("General Research and Hermeneutical Principles · local preview")

`study-companion.js` also generated the same destination in the dynamic Explore collections list ("General Research & Hermeneutical Principles · local preview"). The labels differed (`and` vs `&`), so the duplicate was easy to miss in text review but produced two visible links to the same destination.

### 3. Duplicate Research Library collection/tool shortcuts (navigation configuration in renderer)

`unified-research-library.js` rendered collection/tool shortcuts twice:

- header `.unified-research-collections`: Archaeology collection, Biblical Geography, Tyndale Study Notes, Naked Bible episode catalogue
- footer `.unified-research-footer-links`: Open Archaeology collection, Open Biblical Geography, Open Tyndale Study Notes, Open the Naked Bible Podcast episode catalogue

The footer repeated the same four destinations under different labels. The footer block was removed; the header navigation is retained.

### 4. Duplicated canonical subject definitions (navigation configuration)

The seven subject IDs and labels were hard-coded independently in `study-companion.js` and `unified-research-library.js`. That risked future alias/label drift as podcast research adds categories. The canonical public subject list now lives in `bhf_web/static/research-navigation.js`, aligned with `bhf_web/services/research_subjects.py` (`SUBJECTS`) and shared by both renderers. A test compares frontend and backend subject IDs/labels/order.

A small `uniqueNavigationEntries` helper in the same module uses canonical destination keys (`href:`, explicit destination, or `resource|mode|category|subject|state|detail`) to prevent duplicate entries if future adapter/category lists overlap. Both Explore and the Research Library render through it.

### 5. Service worker and cached shell assets

The audit found no evidence that the observed duplication came from service-worker caching or stale API responses. However, changing shell scripts/styles without new cache keys would leave existing Safari/PWA profiles on old assets. Changed assets now use `v=20261231guidup1`:

- `style.css`
- `styles/companion.css`
- `research-navigation.js` (new)
- `unified-research-library.js`
- `study-companion.js`

`CACHE_VERSION` was raised from `v89` to `v90`, so old `bhf-shell-v89` / `bhf-static-v89` caches retire cleanly while API caches (`bhf-api-*`) and IndexedDB study data remain untouched.

### 6. API, projection, and index construction

`UnifiedResearchService._deduplicate` uses `record_identity = f"{source_id}|{raw_id}"`. It merges repeated returns of the same identity by unioning subjects, references, and sources, while retaining genuinely distinct records that share a title or Scripture reference. `_facets` counts unique records and emits subjects in canonical `SUBJECTS` order.

No API, projection, or index duplicate root cause was found. Synthetic overlapping source/category fixtures were added to lock this behavior down as podcast research grows.

### 7. Intentional context-specific shortcuts and navigation

The following were reviewed and deliberately preserved because they are distinct destinations/contexts, not duplicates:

- Dock navigation: Bible, My Study, Explore, More (four unique destinations; More opens settings/reader controls).
- Research sources groups in Narrative Explorer: `Open Biblical Geography & Maps` (maps explorer) vs `Open Biblical Geography` (passage geography tool); `Archaeology & Ancient History` (`/archaeology` collection) vs `Archaeology for this Passage` (passage archaeology tool).
- Narrative Explorer's six subject sections vs Explore's seven subjects: Language & Text intentionally folds into the Biblical Narrative section in Narrative Explorer (`_NARRATIVE_SECTION_BY_SUBJECT`), while Explore lists Language & Text as a seventh research subject.
- Research result action buttons ("Open complete research detail") repeat per record because each belongs to a distinct scholarly record; they are not navigation duplicates.

---

## Changes made

| File | Change |
| --- | --- |
| `bhf_web/static/research-navigation.js` | New canonical frontend `SUBJECTS` (7 subjects with descriptions) and `uniqueNavigationEntries` / `canonicalNavigationKey` helpers. |
| `bhf_web/static/study-companion.js` | Explore mode hides `.companion-dig-deeper-subjects` (`hidden` attribute), relabels the primary card to **Narrative Explorer**, builds subjects/collections from the canonical module, and deduplicates entries. Passage overview restores the Dig Deeper subject navigation and **Biblical Narrative** card label. |
| `bhf_web/templates/index.html` | Removed the static duplicate editorial-preview anchor from the Explore catalogue; loads `research-navigation.js`; bumped changed shell asset versions. |
| `bhf_web/static/styles/companion.css` | Added `.companion-dig-deeper-subjects[hidden] { display: none; }` and an Explore-mode hide rule for `.companion-dig-deeper-subjects`. |
| `bhf_web/static/unified-research-library.js` | Uses shared canonical subjects; header collection/tool entries are deduplicated by destination; removed the duplicate footer shortcut block. |
| `bhf_web/static/style.css`, other templates | Bumped `companion.css` and `style.css` version keys consistently. |
| `bhf_web/static/sw.js` | Precaches `research-navigation.js` with the new version keys; `CACHE_VERSION` `v89` → `v90`. |
| `tests/frontend/research-navigation-duplicates.test.js` | New tests for canonical subjects, synthetic duplicate navigation entries, template uniqueness, and unique Research Library collections/subject options with no footer duplicates. |
| `tests/frontend/study-companion-context.test.js` | Fixture updated for the canonical module; new test covers Explore hiding the duplicate subject nav, primary-card relabeling, unique destinations, and passage restoration. |
| `tests/frontend/study-companion-layout.test.js`, `resource-router.test.js`, pinned asset tests | Updated canonical-source assertions, added unique-destination checks for research source groups, and updated pinned cache keys/cache version. |
| `tests/test_research_navigation_duplicates.py` | New Python tests for frontend/backend subject alignment, synthetic overlapping sources/categories, unique facets/filter counts, and preservation/merge rules for distinct vs duplicate records. |
| `tests/playwright/test_research_navigation_duplicates.py` | New Chromium responsive test across 320, 375, 390, 430, 768, 1024, 1440 px and light/dark themes checking Explore and Research Library uniqueness, hidden Dig Deeper targets, and accessibility-hidden buttons. |
| `tests/webkit/test_phase6f_research_discovery.py` | Added WebKit mobile/desktop test for hidden duplicate subject nav, relabeled card, unique Explore/research library collections, footer removal, and light/dark check. |
| `docs/web-pwa.md`, `docs/reader-accessibility-refinements.md` | Updated cache version and version-key notes. |

---

## Before/after inventory

The audit script ran against `origin/preview` (before) and this branch (after) in Chromium at all seven widths and both themes. Complete machine-readable results are in:

- `docs/screenshots/gui-duplication-audit/before/inventory.json`
- `docs/screenshots/gui-duplication-audit/after/inventory.json`

### Explore

| Measurement | Before (all 7 widths, light/dark) | After (all 7 widths, light/dark) |
| --- | --- | --- |
| Duplicate visible labels | 6 labels: "Biblical Narrative" ×3, and 5 subjects ×2 | 0 |
| Duplicate visible destinations | 1: `/research/naked-bible/editorial-preview` ×2 | 0 |
| `.companion-dig-deeper-subjects` | visible, `display: grid`, 6 visible buttons | `hidden=true`, `display: none`, 0 visible buttons, all 6 inside hidden ancestor |
| Primary Dig Deeper card label | "Biblical Narrative" | "Narrative Explorer" (once) |
| Explore subject rows | 7 unique canonical subjects | 7 unique canonical subjects |
| Explore collection/tool rows | 8, including duplicate preview link | 8 unique canonical destinations |
| Dock visible labels | Bible, My Study, Explore, More | Bible, My Study, Explore, More |

Before duplicate labels in Explore (all widths):

- Biblical Narrative (primary card, `narrative_explorer` category button, `browse_research` subject row)
- Archaeology & Ancient History (Dig Deeper button + Explore subject row)
- Biblical Geography (Dig Deeper button + Explore subject row)
- Divine Council & Cosmic Geography (Dig Deeper button + Explore subject row)
- Themes & Biblical Connections (Dig Deeper button + Explore subject row)
- People, Events & Relationships (Dig Deeper button + Explore subject row)

After: the Dig Deeper subject grid is gone from Explore; the primary card is uniquely labeled Narrative Explorer; the Explore subjects and collections remain in their original order.

### Research Library

| Measurement | Before | After |
| --- | --- | --- |
| Visible library entries | 35 | 31 |
| Header collection/tool buttons | 9 unique | 9 unique |
| Footer duplicate links (`library-footer`) | 4 | 0 |
| Subject filter options | All subjects + 7 unique subjects | All subjects + 7 unique subjects |
| Result action label | "Open complete research detail" per distinct result | Unchanged (one per distinct record) |

Before footer duplicates:

- Open the Naked Bible Podcast episode catalogue
- Open Archaeology collection
- Open Biblical Geography
- Open Tyndale Study Notes

After: the four footer links are absent; the same destinations remain once in the header collections navigation.

### Screenshots (captured before/after)

All widths and themes are in `docs/screenshots/gui-duplication-audit/{before,after}/`:

- `explore-{320,375,390,430,768,1024,1440}-{light,dark}.png`
- `research-library-{320,375,390,430,768,1024,1440}-{light,dark}.png`
- `research-library-bottom-{390,1440}-{light,dark}.png`

Key comparisons (visually inspected):

**Mobile Explore, 390 px light — before: three "Biblical Narrative" entries and duplicated subject grid; after: one Narrative Explorer entry and one subject list**

| Before | After |
| --- | --- |
| ![Explore 390 light before](screenshots/gui-duplication-audit/before/explore-390-light.png) | ![Explore 390 light after](screenshots/gui-duplication-audit/after/explore-390-light.png) |

**Desktop Explore, 1440 px dark — before: card + six-button subject grid + Subjects list; after: single subject list**

| Before | After |
| --- | --- |
| ![Explore 1440 dark before](screenshots/gui-duplication-audit/before/explore-1440-dark.png) | ![Explore 1440 dark after](screenshots/gui-duplication-audit/after/explore-1440-dark.png) |

**Mobile Research Library, 390 px dark — before: duplicate footer collection links at bottom; after: footer duplicates removed**

| Before | After |
| --- | --- |
| ![Library bottom 390 dark before](screenshots/gui-duplication-audit/before/research-library-bottom-390-dark.png) | ![Library bottom 390 dark after](screenshots/gui-duplication-audit/after/research-library-bottom-390-dark.png) |

**Small viewport, 320 px light after**

![Explore 320 light after](screenshots/gui-duplication-audit/after/explore-320-light.png)

Additional representative after screenshots inspected across widths/themes:

- [390 px dark Explore after](screenshots/gui-duplication-audit/after/explore-390-dark.png)
- [375 px light Explore after](screenshots/gui-duplication-audit/after/explore-375-light.png)
- [430 px light Explore after](screenshots/gui-duplication-audit/after/explore-430-light.png)
- [768 px light Explore after](screenshots/gui-duplication-audit/after/explore-768-light.png)
- [1024 px light Explore after](screenshots/gui-duplication-audit/after/explore-1024-light.png)
- [1440 px dark Research Library after](screenshots/gui-duplication-audit/after/research-library-1440-dark.png)

The hidden `.companion-dig-deeper-subjects` navigation is `display: none` and all six buttons are inside a `[hidden]` ancestor in Explore, so it contributes neither a visible duplicate nor an accessibility/tab target. In passage view, the Dig Deeper subject grid and its six category buttons remain available as before.

---

## Test results

Run from `../plaisio-gui-cleanup` with `PYTHONPATH=.` and the existing podcast-worktree virtualenv interpreter (no changes to the podcast worktree).

| Check | Result |
| --- | --- |
| `node --test tests/frontend/*.test.js` | **390 passed, 0 failed** |
| `pytest -q tests/test_research_navigation_duplicates.py tests/test_unified_research.py tests/test_research_category_coverage.py tests/test_phase6f_research_discovery.py tests/test_narrative_explorer_ui_config.py tests/test_web_app.py -k "not slow"` | **118 passed, 55 skipped, 1 warning, 4 subtests passed** (skips are existing selection/environment skips; no failures) |
| `pytest -q tests/test_lexicon_lx6.py tests/test_lexicon_lx7.py` | **14 passed** |
| `pytest -q tests/playwright/test_research_navigation_duplicates.py` | **1 passed** (all 7 widths × light/dark) |
| `pytest -q tests/playwright/test_study_companion.py` | **1 passed** |
| `pytest -q tests/webkit/test_phase6f_research_discovery.py` | **4 passed** (includes new WebKit duplicate check) |
| `pytest -q tests/webkit/test_safari_research_visibility.py` | **4 passed** |
| `python scripts/check_research_integrity.py --artifacts /tmp/gui-cleanup-research-integrity` | **7 checks, 0 failures, 1 skipped** (`naked-bible-beta-verify` skipped because local `plaisio-source-cache/text` is not committed; committed beta artifacts validated) |
| `pytest -q tests/test_unified_research_performance.py tests/test_ckp4_research_index.py tests/test_ckp3_inventory_signature.py` | **17 passed** |
| Before/after Chromium screenshot/inventory audit | **Completed for 320, 375, 390, 430, 768, 1024, 1440 px × light/dark** |

---

## Remaining limitations

- The before/after inventory uses the current test-mode fixtures with editorial preview enabled; it is not a production data snapshot. API behavior for real CKL/podcast data is covered by the backend tests and synthetic overlapping fixtures.
- Repeated "Open complete research detail" labels in the Research Library inventory are per-record action buttons for distinct scholarly records. They are intentionally retained; deduplicating them would hide genuine records.
- The audit/inventory helper script was temporary and was removed before commit; the durable coverage lives in the new frontend, Python, Playwright, and WebKit tests.
- Full CI browser matrices (Firefox/Chrome, full Playwright/WebKit/Selenium release suites) were not run locally; targeted frontend, Python, Chromium Playwright, WebKit, CKL integrity, and CKP performance checks were run and passed.
- No podcast source onboarding was started and PR #143 / the podcast worktree was not modified.
