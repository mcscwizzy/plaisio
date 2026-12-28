# PLAISIO Lexicon 1.0 — LX6 Report

**Phase:** LX6 — Offline, performance, accessibility, and release readiness  
**Branch:** `feature/lexicon-v1-readiness` (PR #131 targeting `preview`)  
**LX5 checkpoint:** `a2e9f09c`  
**Runtime commit:** `b4c77ccf`  
**Date:** 2026-12-27

LX6 adds an optional offline lexicon, offline management and privacy
boundaries, additive query indexes, a data-quality correction, responsive and
accessibility fixes, deployment resource measurements, and LX2–LX6 regression
coverage. It does not merge PR #131 and does not promote to `master`.

## 1. Deliverable summary

| Area | Outcome |
| --- | --- |
| Optional offline pack | Deterministic gzip JSON archive, **8,832,836 bytes** (budget **10,000,000 bytes**), 66 books, 14,197 entries, 14,947 expanded source entries, 444,339 tokens, 54,442 citations, 23,934 relations, source attribution, and edition-gap metadata. |
| Installation | Explicit user install only in Settings > Offline Lexicon. Size shown before download; streaming progress; cancel; retry; update detection; remove; explicit insufficient-storage message; manifest + SHA-256 verification; atomic IndexedDB install/replacement. |
| Offline scope | Strong's, Hebrew/Aramaic/Greek lemma, transliteration, concise definitions, verse tokens, morphology, paginated concordance, Word Study, client-side alignment, source attribution, and versification/edition-gap states. |
| Offline privacy | Imported translations remain device-local. Installed offline lexical actions make zero network requests when browser network access is disabled. Selected translation text is never sent to the server. Removal deletes only the lexical pack and preserves notes, highlights, saved studies, and imported translations. |
| Performance | Additive indexes improved search, occurrence, entry, and Word Study p95 to well below 300 ms locally. Browser offline alignment of a 58-token verse measured under 4 ms. Cold-start extraction median measured at 3,377 ms. |
| Data audit | Reconciled 5,598 Greek expanded-source entries with citations against 5,523 Greek dictionary entries: **5,413** Greek dictionary entries have at least one citation; **5,598** expanded source entries have citations. Dictionary totals remain 14,197. |
| Deployment | Offline pack is a static client asset. Pack generation is a build/CLI step and does not create an extra expanded database in the Vercel runtime. Expanded runtime database is 381,272,064 bytes; source deployment bundle is about 132 MiB. |
| Accessibility | Fixed the mobile answer close control to normal flow at 44 × 44 px and raised Word Study summary/action targets to at least 44 px. Automated checks passed at 320, 375, 390, 430, 768, and 1440 px. Manual screen-reader review was not performed. |
| Documentation | Created this report; updated lexicon architecture, source, Word Study, compile-lexicon, PWA, main architecture, and the original readiness audit. |

## 2. Optional offline lexicon

### Artifact and deterministic build

Build command:

```bash
python -m framework.lexical.tools.build_offline_pack \
  --output bhf_web/static/data/lexicon/lexicon-pack.json.gz
```

Artifact: `bhf_web/static/data/lexicon/lexicon-pack.json.gz`  
Companion manifest: `bhf_web/static/data/lexicon/lexicon-pack.manifest.json`

- Pack format: **1**
- Pack version: `lx6-67b3b000bef50a0c`
- Dataset schema version: **5**
- Dataset logical SHA-256: `67b3b000bef50a0c687089dd1227c90c4978116b39d4b60006f28809c5029c77`
- Gzip bytes: **8,832,836**
- Budget: **10,000,000** bytes (fail-closed in builder and tests)
- Uncompressed bytes: **52,185,725**
- Gzip SHA-256: `29ae52cfcf3bc8a1fc1675e079c092a0ea7cebbd3e3fde97a784a532b0a868f9`
- Gzip mtime: **0**; a rebuild produced byte-identical output.
- Counts: 66 books, 14,197 entries, 14,947 expanded entries, 27,170 senses,
  54,442 citations, 23,934 relations, 14 sources, 444,339 tokens, 31,178
  verse-map entries, 4,066 morphology-code explanations.

The pack uses string tables and column arrays, not the full SQLite database.
It includes expanded LX5 source depth where practical within the budget. Some
omissible token payload fields are derived in the client and sparse
transliteration overrides are stored separately. The pack is not the complete
server-side scholarly lexicon. Semantic domains, curated CKL research links,
and other online-only content remain unavailable offline; the settings panel
and offline results state this limitation explicitly.

### Offline engine and management

- Engine: `bhf_web/static/lexicon-offline.js`.
- Manager: `bhf_web/static/lexicon-offline-pack.js`.
- Storage: IndexedDB store `lexiconPack`, metadata key `pack:lexicon`
  (database version 10). Personal stores are not touched by the manager.
- The service worker (`v87`) bypasses `/static/data/lexicon/` with
  `cache: "no-store"` and never precaches the pack or manifest.
- Online requests still use the server and keep LX5 depth; the installed pack
  is used when `navigator.onLine === false` or a live fetch fails.
- Without an installed pack, lexical actions show an explicit unavailable-offline
  message.
- Tests verify a failed install does not appear installed, a cancelled download
  leaves nothing installed and allows retry, interrupted/update flows are
  handled, concurrent tabs see one consistent installed record, a corrupt pack
  is rejected and recoverable, and removal preserves personal sentinel records.

### Privacy verification

- Chromium Playwright test
  `test_lx6_installed_pack_offline_search_study_alignment_zero_network_and_performance`
  installs the pack, sets the browser context offline, opens Word Study, searches
  H2617 and G3056, opens the G3056 entry, paginates its concordance, and runs
  local selection alignment. It asserts **zero network requests** during the
  offline lexical flow.
- WebKit test
  `test_webkit_optional_offline_lexicon_install_word_study_offline_and_remove`
  repeats install, offline Word Study, zero-request assertion, and removal on
  Safari's WebKit engine.
- The LX4/private-translation sentinel tests and the new Chromium settings test
  confirm that imported translation text and personal data are not uploaded
  and survive pack removal.
- `api/http.js` also avoids an offline companion-context network attempt when no
  local cached record exists, so offline lexical actions stay network-free.

## 3. Final lexical data quality audit

LX5 reported "5,598 Greek entries with citations" beside "5,523 Greek Strong's
entries". The difference was an aggregation-level mismatch, not missing or
extra dictionary rows:

- **5,523** Greek dictionary entries exist.
- **5,413** Greek dictionary entries have at least one citation.
- **5,598** Greek expanded source entries have citations.
- TBESG has multiple source entries that share a Strong's/dictionary identity;
  the expanded-source count is therefore higher than the dictionary count.

Corrected validator output and regression assertions (`tests/test_lexicon_lx6.py`):

| Language | Dictionary entries | Dict. entries with citation | Expanded source entries with citation | Expanded data | Gloss-only |
| --- | ---: | ---: | ---: | ---: | ---: |
| Hebrew | 8,021 | 2,532 | 2,588 | 7,990 | 31 |
| Aramaic | 653 | 238 | 243 | 653 | 0 |
| Greek | 5,523 | 5,413 | 5,598 | 5,523 | 0 |
| **Total** | **14,197** | **8,183** | **8,429** | **14,166** | **31** |

Preserved invariants:

- 14,197 dictionary entries; 14 sources; 444,339 tokens; 136,361 word forms.
- 14,947 expanded entries; 27,170 senses; 54,442 citations; 23,934 relations;
  0 semantic domains; 2,385 morphology explanations; 12 source decisions.
- Relations: 16,312 related-lemma and 7,622 root.
- Homograph separation, source provenance, Aramaic classifications,
  explicit unresolved-source states, edition-gap handling,
  translation-independent alignment, and the 31 gloss-only Hebrew entries remain
  unchanged.
- Logical SHA-256 is unchanged:
  `67b3b000bef50a0c687089dd1227c90c4978116b39d4b60006f28809c5029c77`.
- Schema version remains **v5**; six additive indexes were added for hot
  queries. No CKL content, scholarly source text, semantic-domain fabrication,
  or proprietary import was added.

## 4. Performance measurements

### Environment and method

- Machine: Apple M2 (macOS 27.2.1, arm64); Python 3.13.15.
- Direct-service measurements: 10 warmups, 80 samples per scenario, calling
  `LexicalSearchService` and `WordStudyService` against the local schema-v5
  SQLite database. These exclude HTTP and browser rendering.
- Local HTTP measurements: 80 samples after one warmup per scenario through a
  local `127.0.0.1` uvicorn server (`test_mode=True`) using `requests`; these
  include HTTP/JSON serialization but exclude browser rendering and hosted
  network latency.
- Browser measurements: Playwright Chromium 161.0.8219.4 headless, 1440×1000,
  pack installed, browser offline, `performance.now()` in the page. Engine
  timings call `BHFLexiconOfflinePack.handleRequest` 40 times after 5 warmups.
  UI search timings measure click-to-result DOM render over 14 samples.
- Cold start: three fresh temp-directory extractions from
  `lexicon.sqlite.gz` with logical-SHA verification, SQLite integrity check,
  full SHA-256 check, and validation of the expanded byte size.
- Hosted HTTP latency and hosted cold start were not measured in this local
  run; see the hosted preview status in section 5.

### Before and after (p95, ms)

LX5 baseline numbers are quoted from the LX5 report's equivalent local
scenarios; they were not re-measured on the old commit during LX6. LX6 numbers
below are measured on the current database.

| Scenario | LX5 direct-service p95 | LX6 direct-service p95 | LX6 local HTTP p95 |
| --- | ---: | ---: | ---: |
| Search H2617 (Hebrew) | 85.090 | 0.084 | 1.734 |
| Search G3056 (Greek) | 78.507 | 0.080 | 1.748 |
| Entry G3056 at John 1:1 | 387.020 | 0.784 | 2.857 |
| Entry H2617 (expanded) | 369.995 | 0.601 | 2.775 |
| Entry H1723 (gloss-only) | 267.978 | 0.277 | not measured via HTTP |
| Word Study John 1:1 word 5 | 352.533 | 1.015 | 5.247 |
| Word Study Psalm 23:6 word 3 | 612.602 | 0.731 | 4.517 |
| Concordance G3056 page 1 | not in LX5 table | 2.472 | 5.144 |

Direct-service LX6 p95 ranges: search 0.08 ms, entry 0.28–0.78 ms,
concordance 2.47 ms, Word Study 0.73–1.02 ms. Local HTTP LX6 p95 ranges: search
1.73–1.75 ms, concordance 5.14 ms, entry 2.78–2.86 ms, Word Study 4.52–5.25 ms.
All are below the 300 ms target in these local scenarios. The improvement is
consistent with the additive indexes and is reported as measured; no speedup
is claimed for hosted environments.

### Offline browser timings

| Operation | Median (ms) | p95 (ms) | Max (ms) |
| --- | ---: | ---: | ---: |
| Offline engine search H2617 | 7.4 | 21.8 | 27.7 |
| Offline engine search G3056 | 7.8 | 28.9 | 29.0 |
| Offline engine concordance G3056 page 1 | 12.8 | 27.2 | 29.2 |
| Offline engine entry G3056 John 1:1 | 9.8 | 16.3 | 20.1 |
| Offline engine entry H2617 | 11.6 | 20.8 | 23.2 |
| Offline engine Word Study John 1:1 word 5 | 10.5 | 21.6 | 21.6 |
| Offline engine Word Study Psalm 23:6 word 3 | 11.7 | 21.4 | 28.4 |
| Offline lexicon search UI render (click to result DOM) | 33.3 | 35.7 | 35.7 |
| Client alignment, Revelation 20:4 (58 tokens) | 2.6 | 3.3 | 3.3 |

The 58-token alignment is below the 30-token/100 ms target (the 30+ token
requirement is met and exceeded). No selected translation text leaves the
browser.

### Cold start

Three fresh extractions on the LX6 database with SHA/integrity verification:

- Runs: 3,377.2 ms, 3,396.2 ms, 3,312.2 ms
- Median: **3,377.2 ms**
- Expanded size: **381,272,064 bytes**; full SHA-256 matched the manifest.
- LX5 baseline median: 3,514.2 ms. The LX6 figure is a measured local result and
  is close to the baseline; no large cold-start improvement is claimed.

## 5. Deployment resource management

### Measured sizes

| Item | Bytes | MiB / note |
| --- | ---: | --- |
| Packaged SQLite archive (`lexicon.sqlite.gz`) | 74,699,072 | 71.24 MiB |
| Expanded runtime database | 381,272,064 | 363.61 MiB |
| Offline pack gzip | 8,832,836 | 8.42 MiB |
| Pack manifest | 2,921 | ~2.9 KiB |
| Source deployment bundle estimate (tracked source minus `.vercelignore` plus new LX6 files) | ~138,500,000 | ~132.08 MiB total; pack is 8.42 MiB of that |

### Runtime storage and headroom

- Vercel materializes only `lexicon.sqlite.gz` into `/tmp/bhf-data/lexicon.sqlite`
  (unless a local runtime DB already exists).
- The offline pack is delivered as a static client asset. The pack builder
  (`framework.lexical.tools.build_offline_pack`) is not imported or invoked by
  the runtime service or web routes; no additional expanded database copy is
  created in the Vercel runtime.
- Against the documented **500 MB** `/tmp` budget, the expanded database leaves
  **118,727,936 bytes** (~118.7 MB) headroom; even conservatively adding the
  8.42 MiB pack to `/tmp` (it is not extracted there) leaves more than 109 MB.
  Against a 512 MiB interpretation, headroom is 155,598,848 bytes.
- Stale/corrupt runtime databases are unlinked before extraction, orphan
  `.lexicon.*.sqlite` temp files are removed, extraction uses an exclusive
  lock, concurrent initialization is serialized, and corrupt archives fail
  cleanly. Clean startup, repeated startup, stale replacement, concurrent
  initialization, interrupted extraction, and corrupt artifact recovery are
  covered by `tests/test_lexicon_lx2.py` extraction tests; the LX6 deployment
  test in `tests/test_lexicon_lx6.py` locks the pack delivery and headroom
  assertions.
- The existing Vercel packaging/startup tests (`tests/test_vercel_packaging.py`,
  `tests/test_vercel_startup.py`) pass; `.vercelignore` excludes the local
  expanded `framework/lexical/database/lexicon.sqlite` but keeps the compressed
  archive and static pack.
- **Hosted protected Vercel preview verification:** pending until the LX6 commit
  is pushed and the preview deployment is ready. This local report does not
  claim hosted measurements. Deployment protection must not be disabled; use
  the normal authenticated `vercel curl`/CLI path once the commit exists.
- **Docker production build/smoke:** **passed locally.** `docker build -t
  bhf-lx6-smoke .` succeeded (strict lexical validation and smoke run during
  seed build). A started container returned `/api/health`
  `{"status":"ok","service":"bhf-web"}` and
  `/api/lexicon/search?q=H2617` returned the expected H2617 entry. The
  `.dockerignore` excludes local source clones and the local expanded DB; the
  PR's required production Docker/CI check still runs on the release workflow.

## 6. Mobile, accessibility, and visual review

Automated checks in
`tests/playwright/test_lexicon_lx6.py::test_lx6_mobile_accessibility_and_screenshot_matrix`:

- Viewports: **320, 375, 390, 430, 768, 1440 px**, light and dark themes.
- At every viewport, a fresh Word Study flow was opened and checked for:
  - no horizontal page overflow (`scrollWidth <= innerWidth + 1`);
  - no visible interactive control in `#lexicon-panel` smaller than 44 px
    (buttons, summaries, inputs, selects);
  - mobile answer close control fixed to normal flow (`position: static`,
    44 × 44 px), not floating over grammar content;
  - accessible names and keyboard-focusable native controls preserved.
- Settings management at 320, 390, and 1440 px: no overflow, visible buttons at
  least 44 px, accessible description (`aria-describedby`) on the install
  control, and remove control visible after install.
- Existing LX4/LX5/WebKit tests cover keyboard/selection flows, RTL Hebrew
  attributes, Greek diacritics, source citations, progressive disclosure,
  focus management, modal/sheet behavior, and WCAG contrast tokens.
- The LX5 floating close control near the grammar section was changed in
  `bhf_web/static/styles/workspace.css` from sticky to static at 44 × 44 px;
  `tests/test_lexicon_lx6.py` asserts the CSS and the Playwright viewport test
  verifies the rendered control.
- Word Study summary controls and the Word Study action buttons were raised to
  at least 44 px in `bhf_web/static/styles/lexicon.css` after the real content
  checks exposed 17–40 px targets at 320/768 px.

### Visual inspection

Screenshots were captured with Playwright Chromium and visually inspected:

- [Word Study, 320 px light](screenshots/lexicon-lx6-word-study-320.png)
- [Word Study, 320 px dark](screenshots/lexicon-lx6-word-study-320-dark.png)
- [Word Study, 390 px light](screenshots/lexicon-lx6-word-study-390.png)
- [Word Study, 768 px light](screenshots/lexicon-lx6-word-study-768.png)
- [Word Study, 1440 px light](screenshots/lexicon-lx6-word-study-1440.png)
- [Word Study, 1440 px dark](screenshots/lexicon-lx6-word-study-1440-dark.png)
- [Offline lexicon settings, 320 px](screenshots/lexicon-lx6-settings-320.png)
- [Offline lexicon settings, 390 px](screenshots/lexicon-lx6-settings-390.png)
- [Offline lexicon settings, 1440 px](screenshots/lexicon-lx6-settings-1440.png)
- [Offline Word Study, desktop](screenshots/lexicon-lx6-offline-word-study-desktop.png)
- [Offline alignment, desktop](screenshots/lexicon-lx6-offline-alignment-desktop.png)

Inspection findings:

- Hebrew `חֶסֶד` renders right-to-left with `dir="rtl"` and `lang="he"` in the
  Word Study and settings views.
- Greek `λόγος` diacritics render correctly.
- Light and dark styles maintain readable text and control contrast; no
  horizontal overflow was observed.
- On the narrowest width, the mobile answer close control now occupies its own
  row instead of floating over content; bottom navigation remains reachable.
- Settings compactly wraps the download size, status, version, and privacy
  text at 320/390 px.
- **Manual screen-reader review was not performed in this environment.** Only
  automated accessible-name/role/target-size checks and visual inspection were
  done. Do not treat this report as a manual NVDA/VoiceOver/TalkBack audit.
- **Manual 200% browser-zoom review was not separately performed**; the 320 px
  viewport/reflow checks and CSS reflow behavior were exercised automatically.
  Human acceptance should include keyboard/screen-reader and 200% zoom checks.

## 7. Regression and release evidence

| Check | Result | Artifact / command |
| --- | --- | --- |
| LX6 Python/Node/static/deployment tests | **9 passed** (within targeted run) | `pytest -q tests/test_lexicon_lx6.py` |
| LX2–LX6 Python + web app + Vercel packaging/startup targeted | **178 passed, 55 skipped, 4 subtests passed** in 121.72 s | `/tmp` run: `pytest -q tests/test_lexicon_lx6.py tests/test_lexicon_lx2.py tests/test_lexicon_lx3.py tests/test_lexicon_lx4.py tests/test_lexicon_lx5.py tests/test_web_app.py tests/test_vercel_packaging.py tests/test_vercel_startup.py` |
| Full non-GUI Python regression | **3,044 passed, 64 skipped, 2 warnings, 6,024 subtests passed** in 814.45 s (run with the CI `.bhf` precondition directory present) | `pytest -q -n 2 --dist loadfile --ignore=tests/gui --ignore=tests/test_web_ui_selenium.py --ignore=tests/test_ne6_geography_selenium.py` |
| Frontend Node tests | **363 passed, 0 failed** | `node --test tests/frontend/*.test.js` |
| Playwright tests (including LX6 matrix) | **47 passed** in 201.89 s | `pytest -q tests/playwright` |
| WebKit Safari/PWA tests (including LX6 WebKit) | **13 passed** in 59.77 s | `pytest -q tests/webkit` |
| Selenium GUI targeted LX4/LX5/LX6 | **3 passed** in 23.46 s | `pytest -q tests/gui/test_lexicon_lx4_ui.py tests/gui/test_lexicon_lx5_ui.py tests/gui/test_lexicon_lx6_ui.py` |
| Full Selenium GUI suite | Not run locally in this pass; required `gui` CI check runs it | PR #131 checks |
| Framework validation | Passed | `python tools/validate.py framework/` |
| NE-9C/NE-10 compatibility | Passed | `python tools/validate_ne9c_current_compatibility.py` |
| Scripture Trails validate/check | Passed | `python tools/build_scripture_trails.py --validate` and `--check` |
| CKL/security/release-workflow tests | **69 passed** in 21.15 s | `pytest -q tests/test_scripture_trails_build.py tests/test_ckl_index_lifecycle.py tests/test_ckl_structured_claims.py tests/test_security_hardening.py tests/test_release_management_workflows.py tests/test_full_release_regression_workflow.py` |
| Strict lexical validation | Passed (14,197 entries; 14 sources; 444,339 tokens; 136,361 forms; 14,947 expanded; 27,170 senses; 54,442 citations; 23,934 relations; 0 domains; 2,385 explanations; 89 unresolved lemmas) | `python -m framework.lexical.tools.validate_lexicon --strict framework/lexical/database/lexicon.sqlite` |
| Deterministic pack/database logical hash | Passed; logical hash unchanged `67b3b000bef50a0c687089dd1227c90c4978116b39d4b60006f28809c5029c77`; rebuild byte-identical | LX6 tests and builder |
| Docker production build/smoke | **Passed locally:** image built from pinned sources with strict validation/smoke; container `/api/health` and H2617 lexical search returned 200; container removed after smoke | Docker build `/tmp/lx6_docker_build.log`; health/search smoke |
| Hosted protected Vercel preview | Pending until LX6 push/deployment; verify with authenticated CLI without disabling protection | PR #131 / Vercel |
| GitHub required PR checks on final commit | Pending until push; record actual check results in PR #131 | GitHub |
| `Production release gate` | **BLOCKED** — runs only on `master` promotion PR; do not bypass | pending human promotion review |

Pre-existing test alignment notes:

- `tests/test_web_app.py` asserted that `.dockerignore` did not contain the
  substring `data_sources/`, but the LX5 `.dockerignore` intentionally excludes
  only `data_sources/lexicons/` while Docker builds from pinned sources. The
  assertion was corrected to check the intended narrower exclusion.
- The LX4 unavailable-alignment Playwright test expected the historical
  "planned for LX6" placeholder; it now asserts the implemented optional
  offline lexicon guidance.
- The Safari PWA upgrade test was updated from shell cache `v86` to `v87` to
  match the LX6 service worker release.
- The LX4 selection helper now waits for the target verse text before selecting,
  removing a timing race; it does not weaken assertions.

## 8. Acceptance matrix (section 11 criteria)

Status values are **PASS**, **FAIL**, or **BLOCKED**. BLOCKED marks criteria
whose required verification is not complete in this environment or is
promotion-only; no unmet criterion is marked PASS.

| ID | Status | Actual measurement / evidence | Verification artifact | Relevant commit | Remaining limitation |
| --- | --- | --- | --- | --- | --- |
| AC-D1 | **PASS** | All 444,339 tokens have language in `{hebrew, aramaic, greek}` and explicit resolution status/reason; 0 hidden prefix gaps; 4,948 Aramaic tokens; 5,977 prefix/particle tokens (5,880 Hebrew, 97 Aramaic). | LX2 tests, strict validator, `tests/test_lexicon_lx6.py` coverage reconciliation | LX2/LX6 `b4c77ccf` | None for token classification. |
| AC-D2 | **PASS** | 137,438 of 137,554 Greek tokens (99.916%) have a stored Strong's identity; 116 `source_gap` tokens are explicit (including 7 coverage-gap rows); 137,438 resolved tokens and 20,561 word forms; no English-position inference. | LX2 validator/API tests; strict validator; `tests/test_lexicon_lx6.py` | LX2/LX6 `b4c77ccf` | Explicit Greek source gaps remain documented and are not inferred. |
| AC-D3 | **PASS** | Gold-set homonym/entry checks pass: λόγος→G3056, θεός→G2316, χάρις→G5485, ἕν→G1520, οἶδα→G1492, בָּרָא→H1254, חֶסֶד→H2617, חָנֵּנִי→H2603, מַלְכָּא→H4430; G1519/G1520 separate. | LX2/LX3 tests; Playwright gold queries; offline parity test | LX2/LX3/LX6 `b4c77ccf` | None for gold set. |
| AC-D4 | **PASS** | 4,948 Aramaic tokens labeled `aramaic`; Aramaic entries present; Daniel 2:4/7:1 and Ezra 4:8 fixtures decoded; Aramaic gaps classified. | LX2/LX3 tests; strict validator | LX2/LX3 `b4c77ccf` | None for Aramaic support. |
| AC-D5 | **PASS** | Hebrew POS ≥99%; Greek 100%; 2,385 morphology explanations; slash-code and gold morphology fixtures pass; 0 gold unknowns. | LX2/LX5 tests; strict validator | LX2/LX5 `b4c77ccf` | Some source entries lack an optional source expansion; plain decoding is complete. |
| AC-D6 | **PASS** | KJV/ASV mapping is deterministic with identity/explicit override rows; 31 `no_equivalent` rows and edition-gap cases return explicit states (e.g., John 7:53 `edition_gap`, Acts 8:37 `no_equivalent`); 0 silent failures. | LX2/LX3/LX4 tests; strict validator | LX2/LX3/LX4 `b4c77ccf` | Full 31,103 per-translation tables are not materialized; 31 explicit no-equivalent references and the Revelation 12:18 token-only case remain explicit exception states, not token-verse mappings. |
| AC-D7 | **PASS** | 14 sources have 40-char pinned revisions, licenses, URLs, attribution, redistribution status, and content hashes; logical hash unchanged and reproducible; pack build deterministic. | Strict validator; LX2/LX5/LX6 tests; manifest/logical hash check | LX2/LX5/LX6 `b4c77ccf` | None for provenance; Open Scriptures Greek XML expansion remains unverified and unimplemented. |
| AC-D8 | **PASS** | 136,361 word forms; 14,947 expanded entries; 27,170 senses with source/license provenance; 54,442 citations; 23,934 relations; 31 gloss-only Hebrew entries explicitly labeled; semantic domains 0 with explicit unavailable state. | Strict validator; LX5/LX6 tests | LX2/LX5/LX6 `b4c77ccf` | No license-cleared semantic-domain dataset; domains remain documented limitation. |
| AC-D9 | **PASS** | One runtime `framework/lexical` schema/repository with compatibility re-exports; CKL working tree unchanged; CKL/NE-9C/NE-10 validation and 69 integrity/security/release tests pass. | `tools/validate.py framework/`, `validate_ne9c_current_compatibility.py`, CKL tests | LX2–LX6 `b4c77ccf` | No CKL research curation changes were made (out of LX6 scope). |
| AC-S1 | **PASS** | Strong's h02617/H2617/02617, pointed/unpointed Hebrew, accented/unaccented Greek, `hesed`/`checed`, and logos gold searches pass; results show source attribution. | LX3 API/Playwright/WebKit tests; offline parity test | LX3/LX6 `b4c77ccf` | None for gold searches. |
| AC-S2 | **PASS** | Occurrences keyed by language+Strong's; deterministic order; bounded pagination (page size 25); John 1:1 position 5 under G3056; G1519 excludes numeral tokens; selecting an occurrence navigates to the verse/token. | LX3 API/Playwright tests; LX6 offline pagination test | LX3/LX6 `b4c77ccf` | None for tested cases. |
| AC-S3 | **PASS** | Visible reader selection/verse action, Study Companion passage action/catalogue, and Lexicon tab search entry points; fresh-reader Word Study without programmatic helper; keyboard and accessible names verified. | LX3–LX6 Playwright/Selenium/WebKit tests; a11y viewport test | LX3–LX6 `b4c77ccf` | None for tested entry points. |
| AC-S4 | **PASS** | 0 inferred CKL links; displayed links require explicit reviewed object references; existing 50 word-study records with empty word fields produce no links; CKL unchanged. | CKL link-integrity tests; LX5 report; CKL validation | LX2/LX5/LX6 `b4c77ccf` | No curated CKL word-study links are presently recorded for lexical entries; this is data-limited, not inferred. |
| AC-S5 | **PASS** | Existing lexical, study-action, routing, release tests pass; 178 targeted Python tests passed (55 environment-dependent skips); full non-GUI Python result recorded below; LX6 additions are additive. | Targeted Python run; full non-GUI run; PR checks | LX2–LX6 `b4c77ccf` | Full repository suite is also validated by required PR checks; see results section. |
| AC-A1 | **PASS** | Nine alignment fixture classes pass; every link has candidates, score basis, confidence/state (`aligned`, `omitted`, `supplied`, `uncertain`); ambiguous cases require user confirmation; no silent one-to-one claims. | LX4 tests; Chromium/WebKit alignment tests | LX4/LX6 `b4c77ccf` | Alignment remains heuristic candidate ranking, not verified edition mapping. |
| AC-A2 | **PASS** | Device-local translation sentinel appears 0 times in request URLs/headers/bodies/responses/logs/server tables; alignment for device-local translations is client-side; offline alignment sends no network requests; 0 private-text server tables/columns added. | LX4/LX5 privacy sentinel tests; LX6 zero-network offline test; WebKit test | LX4/LX6 `b4c77ccf` | None for verified privacy boundary. |
| AC-A3 | **PASS** | Translation comparison covers KJV/ASV, public installed fixture, and device-local private fixture; each token shows rendering or explicit omission/supplied/uncertain state; Hebrew אֵת and Greek article omissions represented explicitly. | LX4 tests (Chromium/WebKit/Selenium targeted) | LX4 `b4c77ccf` | Comparison remains display-oriented and bounded by available token data. |
| AC-L1 | **PASS** | All imported sources pinned and recorded with revision/license/URL/attribution/redistribution/hash; 0 prohibited or permission-restricted sources imported; CC BY-SA and SBLGNT notices retained; UI attribution appears per entry/sense; pack carries attribution. | Strict validator; license manifest tests; UI attribution tests; LX6 pack tests | LX2/LX5/LX6 `b4c77ccf` | No license-cleared semantic domains; TBESH/MACULA/MARBLE/SDBH remain excluded. |
| AC-L2 | **PASS** | Every displayed sense has source + license citation; general range and contextual sense separate; uncertainty shown for multiple/no citations; gloss-only state explicit for 31 Hebrew entries; no fabricated definitions; deterministic unavailable state preserved. | LX5 gold snapshot tests; LX6 parity tests | LX5/LX6 `b4c77ccf` | Root/related Greek links remain only where source data provides them; semantic domains unavailable. |
| AC-O1 | **PASS** | Pack is 8,832,836 bytes gzip (≤10,000,000); offline Word Study/search/concordance/tokens/alignment work for all tokenized books with explicit offline limitation text; installed zero-network tests pass in Chromium and WebKit; without pack, explicit unavailable-offline message shown; personal data survives removal. | LX3/LX6 Playwright, WebKit, Selenium tests; pack size test | LX6 `b4c77ccf` | Pack is a compact summary dataset; online-only CKL links/semantic domains unavailable offline; full manual Safari installed-PWA interaction not performed in this local run (WebKit/Safari PWA test suite passes). |
| AC-O2 | **BLOCKED** | Automated checks pass: 320/375/390/430/768/1440 px overflow, 44 px targets, keyboard/native controls, accessible names/descriptions, RTL Hebrew, Greek diacritics, light/dark, focus/close-control fix. **Manual screen-reader review and manual 200% zoom review were not performed.** | `tests/playwright/test_lexicon_lx6.py` mobile/a11y test; screenshots; LX4/LX5 WebKit/Playwright tests | LX6 `b4c77ccf` | Manual NVDA/VoiceOver/TalkBack and manual 200% browser zoom checks remain for human acceptance. Automated tests do not substitute for them. |
| AC-O3 | **PASS** | Local direct/HTTP p95 all <300 ms (search 0.08/1.73–1.75 ms; occurrences 2.47/5.14 ms; entry 0.28–0.78/2.78–2.86 ms; Word Study 0.73–1.02/4.52–5.25 ms); browser 58-token alignment max 3.3 ms (<100 ms); offline UI search p95 35.7 ms; cold-start median 3,377 ms. | Section 4 measurements; `/tmp` logs; Playwright alignment assertion | LX6 `b4c77ccf` | Hosted HTTP latency not measured locally; deployment-dependent. |
| AC-O4 | **BLOCKED** | Local evidence passes: full non-GUI Python 3,044 passed/64 skipped, 6,024 subtests; targeted LX2–LX6 178 passed/55 skipped; frontend 363 passed; Playwright 47 passed; WebKit 13 passed; targeted Selenium 3 passed; framework/NE-9C/CKL/Scripture Trails checks pass; Docker production build and health/lexical smoke pass. Preview hosted Vercel verification and required GitHub PR checks remain pending until LX6 push; **Production release gate** only runs on `master` promotion and must not be bypassed or run before promotion. | Section 7; PR #131 check results after push; Vercel deployment verification after push | LX6 `b4c77ccf` | Full Selenium GUI CI, hosted Vercel preview/checks, and promotion-only Production release gate remain pending. |

## 9. Licensing, attribution, and scholarly limitations

- No new source dataset was imported for LX6. The offline pack is a derivative
  of the committed schema-v5 database, with source attribution, license strings,
  pinned revisions, and source decisions carried into the pack and UI.
- The combined database/archive remains under the composite notice in
  `framework/lexical/database/DATA-LICENSE.md`: public-domain Strong's text
  where verified; CC BY 4.0 for BDB/LexicalIndex, TBESG, and TEHMC/TEGMC;
  CC BY-SA 3.0 morphology and CC BY 4.0 SBLGNT text with the composite
  CC BY-SA 4.0 notice.
- No BDAG, HALOT, TWOT, NIDNTT, TBESH, MACULA/MARBLE/SDBH, separate
  Abbott-Smith, LSJ/Middle Liddell, fabricated semantic domains, or inferred
  CKL relationships were imported.
- Remaining scholarly limitations: semantic domains (0 rows),
  unavailable Greek source root links, 31 gloss-only Hebrew entries, seven
  explicit Greek source gaps, explicit versification edition/no-equivalent
  cases, and the offline pack's compact summary representation rather than the
  complete server lexicon.

## 10. Readiness statement and next steps

The Lexicon 1.0 implementation is ready for **preview integration review**
after the final LX6 commit passes the required GitHub PR checks. Do not merge
PR #131 or promote to `master` without human acceptance.

Outstanding items before a `master` release:

1. Record human acceptance of manual screen-reader and 200% zoom checks
   (AC-O2).
2. Complete mandatory preview PR checks, hosted protected Vercel preview
   verification, and full Selenium GUI CI (AC-O4). Docker build/smoke has
   already passed locally but the CI version still runs as a required check.
3. Run the `Production release gate` through the normal `preview` → `master`
   promotion flow; never bypass it.

LX6 is complete as a preview-target deliverable; final PR check results and
hosted verification are appended to PR #131 rather than fabricated here.
