# Lexicon 1.0 — Phase LX3 report

**Phase:** LX3 — Search, Concordance, and Discoverable Word Study
**Branch:** `feature/lexicon-v1-readiness`
**Pull request:** #131 (target `preview`)
**LX2 completed checkpoint:** `a8b21cb6`
**LX3 implementation commit:** `2a80bd78`
**Final preview integration commit:** `3c3f7788`
**Status:** LX3 final integration and acceptance checkpoint complete; PR #131 is ready for review and was not merged into `preview` or promoted to `master`.

> This report records LX3 evidence separately from LX2. The LX2 data,
> provenance, versification, and integrity work remains the completed
> baseline; LX3 adds deterministic search, the Lexicon workspace, paginated
> concordance, entry details, and discoverable original-language Word Study.
> No LX4–LX6 work was started.

## Final integration checkpoint (2026-12-26)

- Merged the latest `origin/preview` (including PR #132 and PR #133) into
  `feature/lexicon-v1-readiness`. The only template conflict was
  `bhf_web/templates/index.html`; it was resolved to keep
  `github-translation-import.js`, `htmx-lite.js`, and `lexicon-workspace.js`,
  with the translation importer and all LX2/LX3 behavior preserved. Merge and
  integration commits: `91213891` and `3c3f7788`.
- Reconciled shell versions: `20261226lx3final2` for `style.css` and
  `htmx-lite.js`; `20261226lx3final1` for `styles/lexicon.css`,
  `lexicon-workspace.js`, `resource-router.js`, and `study-companion.js`;
  `20261226translations2` for `github-translation-import.js` and
  `workspace.css`. Service-worker cache is `CACHE_VERSION = "v82"`
  (`bhf-shell-v82` / `bhf-static-v82`), with matching template, CSS, manifest,
  test, and documentation assertions.
- Merged shared reader navigation and UI components retain the third-party
  translation importer, every pinned GitHub catalog source remains importable,
  and the `20261226lx3final2`/`v82` shell refreshes stale assets without
  breaking existing PWA caches or personal data.
- Added readable part-of-speech labels from the pinned Open Scriptures
  HebrewLexicon `PartsOfSpeech.xml` revision
  `21c9add13bc727d3a951361778e97e3ff7afd1ce` (for example `n-m` → Noun
  Masculine, `n-f` → Noun Feminine, `n-pr-loc` → Proper Name Location). The
  raw source code remains in the API payload and the UI `title` tooltip;
  unknown codes stay unchanged.
- Corrected device-local privacy handling: `deterministicStudyPayload` now
  strips `selected_text`, `surface_form`, `lemma`, and `query` whenever the
  source translation or the currently selected translation is device-local,
  including original-language Word Study follow-up requests. Original-language
  Word Study still returns `translation_text: null`.
- Added browser coverage for Word Study and concordance with device-local
  translations: a manual XML import flow and a GitHub-imported BSB flow in
  Playwright Chromium, including token selection, privacy payload assertions,
  and concordance navigation. Removed a machine-specific absolute path from
  `docs/lexicon-v1-lx2-report.md` so the merged release-path sanitization test
  passes.

## Architecture and API design

### Server-side lexical search service

`framework/lexical/search.py` adds a standalone, read-only query layer over
the existing canonical lexical SQLite database. It does not generate
definitions with a model, modify CKL records, or infer an original-language
token from English word position.

The service exposes:

- **Search** — Strong's identifiers, Hebrew/Aramaic/Greek lemma or script
  form, transliteration, and attested word forms; optional language filter
  (`all`, `hebrew`, `aramaic`, `greek`), deterministic ordering, and bounded
  pagination.
- **Entry detail** — primary identity, source definitions and attribution,
  attested word forms, decoded morphology, provenance, source gaps,
  homograph/alternative entries, unresolved or rejected associations, and
  reviewed CKL word-study links when an explicit reviewed relationship exists.
- **Concordance** — occurrences keyed by `(language, strongs_number)` and
  entry identity, with book/testament filters, token position, morphology,
  surface form, reference mapping status, and safe navigation candidates.

Matching behavior:

- Strong's input is validated and normalized for case and leading zeros
  (`h02617` → `H2617`, `g03056` → `G3056`). Numeric-only input such as `2617`
  is rejected with `ambiguous_strongs_prefix` unless a language filter is
  supplied; the service never guesses between Hebrew/Aramaic and Greek.
- A Strong's letter is checked against an explicit language filter and
  returns `language_mismatch` when they conflict.
- Pointed and unpointed Hebrew/Aramaic are normalized with the existing
  canonical normalization helpers; accented and unaccented Greek normalize
  through the same helpers without discarding language identity.
- Verified transliteration aliases come from the LX2 normalization layer, so
  `hesed` and `checed` resolve to the same lexical identity while both
  H2617 and the distinct homograph H2618 remain separately returned when
  they match.
- Entries are deduplicated and sorted deterministically by language, Strong's
  number, source, and entry ID; text-match reason (`lemma`, `transliteration`,
  `word_form`) is reported. Pagination validates `page` (`1..10000`) and
  `page_size` (`1..50`), and query text is limited to 120 characters.

`framework/lexical/repository.py` exposes a public `connection` property for
the search service. The committed LX2 database archive, schema, manifests,
and scholarly CKL records were not modified.

### HTTP API

Routes are registered in `bhf_web/app.py` from `bhf_web/routes/lexicon.py`:

| Method | Route | Purpose |
| --- | --- | --- |
| `GET` | `/api/lexicon/search` | `q`, `language`, `page`, `page_size` |
| `GET` | `/api/lexicon/entries/{entry_id}` | Entry detail by database ID |
| `GET` | `/api/lexicon/entry` | Entry detail by `language` + `strongs` |
| `GET` | `/api/lexicon/concordance` | `language`, `strongs`, `page`, `page_size`, `testament`, `book` |
| `GET` | `/api/lexicon/options` | Language filters and canonical book list |

Invalid input returns HTTP 400 with a stable error code; missing entries
return HTTP 404; a missing lexical database returns HTTP 503
`lexical_unavailable`, which the UI presents as an explicit unavailable state.
The API is translation-independent and receives no device-local translation
text.

### Word Study integration

`bhf_web/routes/study.py`, `bhf_agent/study_actions.py`, and
`bhf_agent/lexicon/service.py` add an explicit original-language token mode to
the existing deterministic Word Study action:

- Payload fields `original_language`, `token_book`, `token_chapter`, and
  `token_verse` bypass English word-position mapping and resolve a verified
  token from the original-language corpus.
- Without `word_position`, the existing token picker is reused for the
  original-language verse. Each choice shows reference, surface form,
  transliteration, Strong's identifier, position, morphology, concise
  source-provided definition (`short_definition`), and resolution status.
- Ambiguous English selections remain ambiguous; no English token alignment
  was added (that is LX4 work).
- Original-language Word Study responses force `translation_text` to `None`,
  preserving device-local translation privacy.

## UI changes

- **Lexicon workspace** (`bhf_web/templates/index.html`,
  `bhf_web/static/lexicon-workspace.js`, `bhf_web/static/styles/lexicon.css`):
  replaces the nonfunctional Lexicon tab with search, language filters,
  result cards, loading/empty/error/unavailable states, pagination controls,
  entry detail, provenance, source gaps, alternatives/homographs, and
  concordance. The UI remains mounted in the existing Study Companion panel
  and uses PLAISIO's existing theme tokens and typography.
- **Dictionary entry detail**: separates primary identity, source dictionary
  lemma distinctions, alternative same-language homographs, rejected
  associations, source gaps, attested forms, morphology, provenance, and
  concordance. CKL links render only for reviewed relationships returned by
  the service and open the canonical browser with `/?canonical=<id>`.
- **Part-of-speech labels**: verified Open Scriptures HebrewLexicon codes are
  shown as readable descriptions in search cards, the entry header, and the
  grammar detail table; the raw code stays available in a source-code tooltip.
- **Concordance**: paginated occurrences show biblical reference, surface
  form, lemma, Strong's number, token position, morphology when available,
  verified-identity badge, and reference mapping status. Testament/book filters
  are server-side; no full concordance is loaded into browser memory.
- **Discoverable Word Study**:
  - Reader passage actions and Study Companion expose Word Study.
  - Explore / Language & Text exposes Word Study; with no verse selection it
    opens the Lexicon workspace, and with a selection it opens the Word Study
    token picker.
  - Original-language Word Study results link to the lexical entry and
    concordance, and the token picker lists every verified original-language
    token for the verse.
  - Research sources includes a Word Study entry point.
- **Reference navigation**: occurrences with unsupported, split, merged,
  partial, ambiguous, token-only, no-equivalent, or edition-gap mappings show
  an explicit notice and optional manual choices instead of navigating
  silently to a questionable verse. Supported occurrences navigate to the
  original-language/English passage through LX2 `verse_map` evidence, open
  Word Study at that token, preserve the reader tab, selected translation,
  and browser back/forward history.
- **Privacy**: `deterministicStudyPayload` strips `selected_text`,
  `surface_form`, `lemma`, and `query` whenever either the source translation
  or the active selected translation is device-local, including original-language
  Word Study follow-up requests. Translation switching and Word Study were
  exercised with device-local XML and GitHub-imported translations; private
  text was not found in requests, logs, or telemetry (covered by tests).

## Search and concordance semantics

1. Strong's search is exact after normalization and can return Hebrew and
   Aramaic rows for an `H` identifier, keeping language distinct.
2. Lemma/script search uses canonical normalization and exact lemma identity,
   preserving pointed/unpointed and language distinctions.
3. Transliteration search uses verified aliases only. Searching `hesed` or
   `checed` returns the matching lexical entries, including distinct
   homographs, without merging their identities.
4. Word-form search uses the LX2 attested word-form table and reports the
   matching form.
5. Empty, whitespace, overlength, invalid language, invalid pagination, and
   invalid Strong's input are explicit errors; empty results are a valid
   successful response.
6. Concordance identity is always the pair of language and Strong's number
   (and the underlying entry), not normalized spelling. Each occurrence row
   includes original-language reference, surface form, lemma, Strong's,
   token position, morphology when present, and mapping status.
7. Reference navigation is driven by LX2 `verse_map` evidence. The service
   emits explicit statuses and manual candidates for partial/split/merged/
   ambiguous/token-only/no-equivalent/edition-gap cases; the UI never invents
   a destination when no safe mapping exists.

## Lexical identity safeguards

- No AI-generated definitions, pronunciations, roots, domains, or grammar.
- Missing definitions and morphology are shown as unavailable rather than
  filled in.
- Source dictionary definitions are labelled as lexical possibilities, not
  automatic interpretations of every occurrence.
- Homographs stay separate (for example, H2617 and H2618; Hebrew vs Aramaic
  entries; H2603 separated from H2604/H2605 alternatives; G1520 distinct
  from G1519).
- Rejected lexical mappings are displayed from LX2 classification data rather
  than being silently resolved.
- CKL records were not changed; links are read-only and conditional on
  existing reviewed relationships.
- Device-local XML translation text stays on the device and is not uploaded.

## Performance measurements

### Local HTTP (isolated app server, 25 warm requests each)

Measured with the FastAPI app running locally over HTTP; values are request
wall-clock milliseconds.

| Endpoint/query | First request | Median | p95 | Max |
| --- | ---: | ---: | ---: | ---: |
| Search `H2617` | 114.1 ms | 58.1 ms | 63.3 ms | 71.4 ms |
| Search `hesed` | 121.4 ms | 108.9 ms | 112.0 ms | 122.1 ms |
| Search `λόγος` | 62.0 ms | 56.6 ms | 57.9 ms | 58.7 ms |
| Entry H2617 | 262.7 ms | 161.0 ms | 165.8 ms | 178.6 ms |
| Entry G3056 | 165.0 ms | 159.8 ms | 163.5 ms | 168.5 ms |
| Concordance H2617 page 1 (25) | 120.4 ms | 111.5 ms | 114.6 ms | 115.2 ms |
| Concordance G3056 page 1 (25) | 109.2 ms | 110.0 ms | 113.9 ms | 114.9 ms |

The UI requests bounded pages only; the full lexicon and concordance are
never sent to the browser.

### Hosted Vercel Preview (2026-12-26)

Verified with authenticated Vercel CLI `vercel@69.10.0`
(`vercel curl` against the protected Preview deployment; no protection was
disabled and no credentials were printed or stored). Timings are curl
`time_total` values in seconds.

| Check | HTTP | Result | Time (s) |
| --- | ---: | --- | ---: |
| `GET /api/health` (initial cold instance) | 200 | `{"status":"ok","service":"bhf-web"}` | 7.498 |
| `GET /` | 200 | Merged LX3 + importer assets present | 0.302 |
| Search `H2617` (first) | 200 | 1 Hebrew result; `part_of_speech: "n-m"` | 0.259 |
| Search `hesed` | 200 | 2 results (H2617 + H2618 homograph) | 0.324 |
| Search `checed` | 200 | 2 results (H2617 + H2618 homograph) | 0.344 |
| Search `λόγος` | 200 | 1 result | 0.263 |
| Search `logos` | 200 | 1 result | 0.241 |
| Entry H2617 (first) | 200 | Hebrew H2617; `part_of_speech: "n-m"` | 0.394 |
| Entry G3056 | 200 | Greek G3056 | 0.383 |
| Entry H4430 | 200 | Aramaic H4430 | 0.351 |
| Concordance H2617 page 1 (first) | 200 | total 251; 25 rows; page 1 of 11 | 0.346 |
| Concordance H2617 Psalms page 1 | 200 | total 129; 25 rows; page 1 of 6 | 0.195 |
| Concordance G3056 page 1 | 200 | total 330; 25 rows | 0.318 |
| Word Study Psalm 51:3 word 1 | 200 | complete, H2603, 1 lexical entry | 1.193 |
| Word Study John 1:1 word 5 | 200 | complete, G3056 entry | 0.340 |
| Word Study Daniel 2:4 word 5 | 200 | complete, H4430 entry | 0.175 |
| Word Study privacy request | 200 | private text absent; `translation_text` false | 0.599 |

Warm repeats (8 requests each):

| Endpoint | Median (s) | p95 (s) | Max (s) |
| --- | ---: | ---: | ---: |
| Search H2617 | 0.244 | 0.256 | 0.256 |
| Entry H2617 | 0.357 | 0.392 | 0.392 |
| Concordance H2617 page 1 | 0.318 | 0.327 | 0.327 |

Hosted checks also confirmed:

- `GET /` included `style.css?v=20261226lx3final2`,
  `htmx-lite.js?v=20261226lx3final2`,
  `github-translation-import.js?v=20261226translations2`,
  `lexicon-workspace.js?v=20261226lx3final1`,
  `resource-router.js?v=20261226lx3final1`, and
  `study-companion.js?v=20261226lx3final1`.
- `/static/sw.js` returned `CACHE_VERSION = "v82"` and the matching versioned
  shell and lexicon assets.
- `/static/lexicon-workspace.js` (54,750 bytes) returned HTTP 200 and included
  the verified `"n-m": "Noun Masculine"` mapping, `partOfSpeechLabel`, and
  raw-code `title="Source code: ..."` rendering.
- `/api/lexicon/search?q=H2617` returned one Hebrew H2617 entry with raw
  `part_of_speech: "n-m"` (frontend maps it to the readable label).
- `/api/lexicon/concordance?language=hebrew&strongs=H2617&book=Psalms&page=1&page_size=25`
  returned total 129, 25 occurrences, page 1 of 6.
- Original-language Word Study returned `status=complete` with a lexical entry
  for Psalm 51:3 (Hebrew), John 1:1 (Greek), and Daniel 2:4 (Aramaic).
- A privacy request with device-local source metadata returned no private text
  and no `translation_text`.

Cold starts on fresh instances took about 7 seconds including packaged
lexical archive extraction and verification; warm API requests were roughly
0.18–0.40 seconds. The function stayed within the 60 s `maxDuration`.

## Accessibility and responsiveness

- Semantic headings, labels, `aria-live` status regions, error alerts, and
  descriptive button names were added to search, results, entry detail, and
  concordance.
- Search submits through native form submission (Enter or the visible Search
  button); focus moves to the search field when opening Lexicon search and
  returns to the previously focused control/result where appropriate.
- Keyboard and focus checks passed in Playwright Chromium and WebKit;
  browser Back/Forward restores reader selection and Word Study occurrence.
- Touch targets use full-width or minimum 44 px controls on mobile; the
  mobile layout was exercised at 390 × 844 in WebKit.
- Hebrew and Aramaic original-language text uses right-to-left rendering and
  `unicode-bidi` isolation in result, entry, and concordance surfaces.
- Light and dark styles use existing PLAISIO CSS variables; the Lexicon styles
  follow the existing theme tokens.
- Explicit loading, empty, error, unavailable, and offline-unavailable states
  are rendered. Full offline lexical support is deferred to LX6; when lexical
  resources are unavailable offline the UI states that clearly rather than
  failing silently.

## Gold-standard acceptance results

All cases below are covered by the verified LX2 dataset and tests in
`tests/test_lexicon_lx3.py` and the browser suites. Browser tests start from
visible user-facing controls and do not bypass discoverability.

| Area | Case | Verified result |
| --- | --- | --- |
| Hebrew | Genesis 1:1 — H1254 | Word Study resolves original-language token, verb Qal perfect morphology, concordance and definition source present |
| Hebrew | Psalm 23:6 — H2617 | `hesed`/`checed` search resolves H2617; concordance and entry navigate to Psalms 23:6 |
| Hebrew | Search `hesed` and `checed` for H2617 | Both aliases return H2617; distinct homograph H2618 remains separate |
| Hebrew | Psalm 51:1 in English maps correctly; H2603 separated from homographs | English passage mapping resolves the original-language verse; H2603 primary entry is separated from H2604/H2605 alternatives and rejected mappings stay visible |
| Aramaic | Daniel 2:4 — H4430 | Language is Aramaic; morphology, search, entry, and concordance verified |
| Aramaic | Daniel 7:1 — H8140 | Language is Aramaic; search, entry, and concordance verified |
| Aramaic | Ezra 4:8 — H1169 | Language is Aramaic; search, entry, and concordance verified |
| Greek | John 1:1 — G3056 | `λόγος`, `logos`, and `G3056` all resolve G3056; Word Study shows noun masculine singular nominative |
| Greek | John 1:3 — G1520 distinct from G1519 | Search and concordance keep G1520 and G1519 as distinct identities |
| Greek | John 3:16 — G2316 | Search, entry, and concordance verified |
| Greek | Revelation 22:21 — G5485 | Search, entry, and concordance verified |

Additional coverage verified by tests:

- Homograph separation, source-gap handling, rejected lexical mappings, and
  partial/ambiguous/split/merged/token-only/no-equivalent/edition-gap
  reference states.
- Deterministic concordance pagination (including page boundaries, filters,
  and empty pages), empty results, invalid searches, numeric-only ambiguity,
  language mismatches, and query-length limits.
- Rapid searches and stale-response cancellation: a delayed earlier response
  cannot overwrite the newer result.
- Concordance navigation, safe mapping notices, manual candidate actions,
  browser back/forward behavior, translation switching, and device-local
  translation privacy.
- Lexicon workspace, Word Study discovery, entry detail, concordance, mobile
  layout, and offline-unavailable state in Chromium/WebKit browser tests.

### Test and validation evidence

| Check | Result |
| --- | --- |
| `python -m pytest -q tests/test_lexicon_lx3.py` | **27 passed** |
| `node --test tests/frontend/lexicon-workspace.test.js` | **11 passed** |
| `node --test tests/frontend/*.test.js` | **337 passed** |
| `python -m pytest -q tests/playwright/test_lexicon_lx3.py` | **11 passed** (includes manual XML and GitHub-import device-local tests) |
| Full Playwright Chromium (`tests/playwright`) | **25 passed** |
| Full WebKit (`tests/webkit`) | **10 passed** |
| Merged targeted Python suite (`test_web_app`, `test_github_translation_catalog`, lexical/LX2/LX3, `test_study_actions`, UI config, security, path sanitization, Vercel packaging/startup/CKL) | **225 passed, 55 skipped, 14 subtests passed** |
| Full local non-GUI Python regression | **2978 passed, 64 skipped, 6024 subtests passed**; two failures found and fixed, rechecked with targeted 31 passed; 9 collection errors were from untracked local `data_sources/lexicons/macula-greek/test` missing `lxml` (not tracked, not in CI) |
| Selected Selenium GUI suites (`test_workspace_panels`, `test_study_companion`, `test_pwa_offline`, `test_bible_reader_phase1`, `test_passage_navigation`) | **61 passed** |
| `tests/gui/ne11d1/test_ne11d5_responsive_actions.py` | **2 passed** |
| `python tools/validate.py framework/` | **OK — 94 modules** |
| Scripture Trails `--validate` and `--check` | **OK — workspace valid** |
| `git diff --check` | clean |

GitHub Actions checks on the final PR head are tracked in PR #131. The
integration commit `3c3f7788` passed Validate, Scripture Trails, WebKit
Safari/PWA, Vercel, and the merged local GUI coverage; the final documentation
commit changes only acceptance documentation. No Selenium test was retired,
so the Playwright migration register was not changed.

## Hosted verification identity

| Field | Value |
| --- | --- |
| Vercel project | `biblical-hermeneutics-framework` |
| Deployment | `dpl_3rAiCuNu8qG7haJ4fxTh8VnygGW3` |
| URL | `https://biblical-hermeneutics-framework-n1m829u6m-mcscwizzys-projects.vercel.app` |
| Branch / commit | `feature/lexicon-v1-readiness` / `3c3f7788` |
| Target / status | `preview` / Ready |
| Function | FastAPI (`bhf_web/app.py`), Python 3.12, `iad1`, `maxDuration` 60 s |
| Protection | Vercel Authentication kept enabled; `vercel curl` supplied the CLI's protection bypass without printing or storing the secret |

The deployment was created automatically by the push to the existing branch.
Production was not exercised, merged, or promoted. The final acceptance report
commit may change the PR head without changing runtime code; the hosted checks
above identify the integrated runtime commit explicitly.

## Screenshots

Desktop (Chromium):

- [Lexicon workspace](screenshots/lexicon-lx3-workspace-desktop.png)
- [Word Study](screenshots/lexicon-lx3-word-study-desktop.png)
- [Concordance](screenshots/lexicon-lx3-concordance-desktop.png)

Mobile (WebKit, 390 × 844):

- [Lexicon workspace](screenshots/lexicon-lx3-workspace-mobile.png)
- [Word Study](screenshots/lexicon-lx3-word-study-mobile.png)
- [Concordance](screenshots/lexicon-lx3-concordance-mobile.png)

## Known limitations

- Translation-specific word alignment is not implemented; English selections
  that are not a verified original-language token remain explicitly ambiguous.
- Full offline lexical support is not implemented (LX6 scope). The Lexicon
  shows an explicit unavailable/offline state when lexical resources cannot
  be reached.
- Hosted production behavior remains unexercised; verification was performed
  on the protected Preview deployment.
- Source definitions are presented as lexical possibilities from the
  attributed source dictionaries, not as automatic interpretations of every
  occurrence.
- Morphology is shown only for verified token attributes available in the
  LX2 corpus; missing attributes are omitted rather than inferred.
- Reviewed CKL word-study links appear only for records already present with
  an explicit reviewed lexical relationship; none were fabricated.
- Readable part-of-speech labels map only verified Open Scriptures
  HebrewLexicon codes; unknown source codes stay verbatim.

## Deferred work

- **LX4:** translation-specific word alignment and verified per-translation
  token mapping. Not started.
- **LX5:** remaining lexicon study integration work per the readiness roadmap.
  Not started.
- **LX6:** full offline lexical resources and sync/offline workflow. Not
  started.
