# PLAISIO Lexicon 1.0 — LX4 Translation-Independent Word Alignment Report

Status: implementation complete on branch `feature/lexicon-v1-readiness`
(PR #131, draft, target `preview`). LX1–LX3 milestones are preserved.
`preview` and `master` are not modified directly. No merge or promotion was
performed, and LX5/LX6 was not started.

Checkpoint before LX4: `deb35ab5`.

## 1. Alignment architecture

### Server-side token payload (reference only)

- `framework/lexical/search.py` adds `LexicalSearchService.verse_tokens(...)`.
- `bhf_web/routes/lexicon.py` adds `GET /api/lexicon/verse-tokens?book&chapter&verse`.
- The route accepts only a Scripture reference. It returns original-language
  token metadata, verified source renderings, lexical entry metadata,
  versification mapping details, and source attribution. It does not accept
  or return translation text, selected English words, or imported translation
  content.
- Responses are bounded to at most 200 tokens per verse and carry
  `Cache-Control: public, max-age=300`. Each token keeps its LX2 position,
  token reference, language, surface form, lemma, transliteration, Strong's
  identity, morphology code and parsed morphology, definitions, and source
  provenance.
- English versification is resolved through the existing verified LX2
  `verse_map`, never by forcing position equivalence. Explicit statuses are
  returned: `mapped`, `merged`, `split`, `partial`, `ambiguous`,
  `no_equivalent`, `edition_gap`, and `unmapped`, with notices and mapping
  rows. For example, Psalm 51:1 reports merged token references to Psalm 51:2
  and 51:3, and Psalm 51:3 maps explicitly to original-language Psalm 51:5.
  John 7:53 returns `edition_gap` with zero tokens and a notice that the
  verse is absent from MorphGNT.
- `alignment.verified_edition_mappings` is an explicit empty list in the LX2
  payload. No verified per-translation token alignments exist in LX2, so the
  server does not fabricate them.

### Verified source-rendering sidecar

LX2 definitions do not carry the KJV usage/renderings lists that a user expects
to recognize (for example H7225 does not include “beginning” in its LX2
definition). To avoid modifying the LX2 SQLite archive, manifest, hash, or CKL
records, LX4 adds a committed sidecar:

- `framework/lexical/database/renderings.json.gz` (14,298 entries; 14,048 with
  renderings; 250 without; about 205 KB compressed).
- `framework/lexical/database/renderings.manifest.json` records archive
  SHA-256, file sizes, counts, source revisions, source digests, licenses, and
  attribution.
- `framework/lexical/renderings.py` verifies the archive digest and loads
  renderings for a Strong's identity.
- `framework/lexical/tools/build_rendering_index.py` deterministically builds
  the sidecar from the already-pinned LX2 upstream sources. The build uses
  source-provided usage/KJV rendering lists only. No AI-generated mappings or
  definitions are introduced.

### Client-side alignment engine

`bhf_web/static/lexicon-alignment.js` is a reusable UMD module
(`window.BHFLexiconAlignment`, engine version `lx4-1`). It performs no network
or storage I/O. It contains:

- English tokenization, normalization, simple stemming, irregular inflection
  handling (`gave` → `give`, `was` → `be`, `saith` → `say`, and others),
  modernized aliases, and transliteration aliases.
- Lexical candidate generation from verified source renderings, source
  glosses/definitions, transliteration, and recorded prefix morphology
  (definite article, conjunction, preposition). Prefix spans can support
  multiword renderings such as Hebrew בְּ/רֵאשִׁית → “In the beginning.”
- Explicit models for:
  - one English word to one token and one token to multiple English words;
  - multiple English words to one token (phrase spans);
  - many-to-many associations through independent per-token candidate sets;
  - reordered renderings (a token’s matched span precedes an earlier token’s
    matched span in translation word order);
  - omitted tokens (`omitted`) and supplied English words (`supplied`);
  - ambiguous matches (`ambiguous_match`) when more than one lexical identity
    remains within the deterministic threshold;
  - unresolved source gaps (`unresolved`) and no-equivalent matches;
  - translation-specific textual differences (`no_equivalent`);
  - explicit verified edition mappings supplied by a future verified source
    (`verified_alignment`, `association_type: "verified_edition_mapping"`), and
    explicit user confirmation (`user_confirmed`).
- The engine never assumes English and original-language word positions match.
  Word order contributes at most a small tiebreaker (`ORDER_WEIGHT = 0.04`).
- The engine refuses to present heuristic scores as verified scholarly facts.
  Every result carries `confidence_note`, and candidates are labelled
  `Probable lexical candidate (heuristic)` unless an explicit verified mapping
  was supplied. A candidate is never silently selected when multiple plausible
  identities remain.

### Reader experience

`bhf_web/static/htmx-lite.js` and `bhf_web/static/reader-selection.js` add an
explicit text-selection hint while preserving existing verse-click behavior:

- Selecting English text in a verse adds `textSelection` to the shared reader
  selection state (phrase or single-word selections both work). Existing
  navigation, verse selection, highlighting, notes, and passage actions stay
  intact.
- When Word Study is opened from a text selection, PLAISIO runs the alignment
  flow in the browser. It requests only
  `/api/lexicon/verse-tokens?book=…&chapter=…&verse=…`; it reads the active
  translation verse text through the existing reader/IndexedDB path
  (`loadChapterData`), which supports public installed translations and
  device-local XML imports (manual and GitHub-imported) without sending their
  text anywhere.
- The alignment panel shows the selected phrase, translation label, reference,
  versification notice, confidence note, source attribution, candidate list,
  and an expandable direct token picker. Candidate cards show original-language
  form, transliteration, Strong's number, morphology, source definition,
  matched English text, mapping evidence, multiword/ambiguity labels, and the
  association type.
- The user must click **Confirm this token/token set** (or confirm a token from
  the direct token list) before a user-confirmed association is shown. The
  confirmed view offers **Open lexical entry** and **View concordance** using
  the existing LX3 Lexicon workspace and concordance navigation.
- Explicit state labels distinguish Verified alignment, Possible match,
  Ambiguous match, No equivalent, Omitted or supplied word, and Unresolved
  source gap. Supplied English words and omitted/unmatched tokens are listed
  separately.
- If token data cannot be loaded, the panel shows an explicit
  “Original-language data unavailable” state that states offline/unavailable
  conditions, notes that the selected translation text was not sent to the
  server, and explains that full offline lexical support is LX6 scope.
- Clicking a verse without a text selection keeps the existing LX3 token-picker
  flow and tests.

### Compare Translations

`bhf_web/static/resource-router.js` extends `renderTranslationComparison` with
an **Original-language tokens across translations** table for each selected
verse (bounded to the first five selected verses). The existing parallel
translation text sections remain. For each verse and each installed
translation:

- The browser fetches only the reference-based verse-token payload.
- It computes `alignVerse` locally against that translation’s verse text.
- The table shows the original-language token and, per translation, the
  probable rendering text with explicit state badges. Cells label missing
  renderings, ambiguous matches, multiword renderings, reordered renderings,
  verified edition mappings if supplied, and unresolved tokens. Supplied or
  unmatched English words are listed per translation.
- The section states that cells are probable lexical candidates, not verified
  edition-specific mappings, and does not force one-to-one mappings.
- If token data is unavailable, the section shows an explicit offline or
  unavailable note instead of inventing a mapping.

## 2. Candidate ranking methodology

The ranking is deterministic and intentionally transparent, not a scholarly
confidence statistic:

- Lexical evidence is scored first: verified source rendering (exact `0.90`,
  inflection `0.72`), source gloss/definition (`0.82`/`0.64` with gloss
  factor), recorded prefix morphology (`0.80`/`0.72`), and transliteration
  (`0.58`/`0.50`). Single-letter function renderings other than “a” are
  reduced.
- Selection candidates combine lexical evidence with coverage and precision of
  the selected span, plus the weak order tiebreaker. The order term uses
  normalized token position versus translation word position and never
  replaces lexical evidence.
- Ambiguity threshold: another candidate within `0.08` of the top lexical score
  at the same selection coverage makes the result `ambiguous_match`.
- Repeated tokens with the same lexical identity remain separate candidates by
  token position/reference; the engine does not merge identities or silently
  pick one.
- Explicit user confirmation records a user-confirmed association; it does not
  change the underlying lexical identity or create scholarly data.

## 3. Translation compatibility

- KJV and ASV: verified directly in unit, Playwright, WebKit, and Selenium
  tests.
- Publicly available installed translations: comparison uses all installed
  translations returned by `getReadableTranslations`, and the reader flow uses
  the active translation chapter data.
- GitHub-imported and manually imported XML translations: stored locally in
  IndexedDB; chapter text is loaded through the device-local path. No
  per-translation lexicon database is created. Matching is translation
  independent and runs in the browser.
- Translations without verified alignment data receive ranked lexical
  candidates only, never fabricated exact mappings. Because LX2 contains no
  verified per-edition token mapping, all per-translation associations are
  presented as heuristic candidates until user confirmation.

## 4. Privacy verification

Server request surface for LX4 alignment and comparison is reference-only:

- `GET /api/lexicon/verse-tokens` accepts only `book`, `chapter`, and `verse`.
  Extra query parameters are ignored and never echoed. POST returns HTTP 405.
- The alignment engine contains no `fetch`, `XMLHttpRequest`, `sendBeacon`,
  `WebSocket`, IndexedDB, or localStorage usage.
- The Playwright privacy test imports a private XML translation containing
  sentinel text, selects a sentinel-bearing phrase, runs alignment, and opens
  Compare Translations. It asserts:
  - no request URL, request body, or request header contains the sentinel
    translation text, selected phrase, `<XMLBIBLE`, or `translation_xml`;
  - no `/api/study/actions` POST occurs;
  - every `/api/lexicon/verse-tokens` request is a GET with only the three
    reference parameters.
- Python sentinel tests send sentinel values as unsolicited query parameters
  and a POST body and assert the response never echoes or stores them and that
  the LX2 database and rendering sidecar do not contain them.
- Frontend privacy tests assert the alignment and comparison entry points build
  reference-only URLs, use client-side alignment, label uncertainty explicitly,
  and preserve existing device-local deterministic study payload stripping.
- Existing LX3 device-local Word Study and GitHub/XML import tests continue to
  pass.

## 5. Performance and UI

- Per-verse payloads are bounded (`max_tokens: 200`, truncation reported).
  The complete alignment/rendering index is not loaded into browser memory.
- The rendering sidecar is a server-side Python lookup; the browser receives
  only token metadata/renderings for one verse at a time.
- Alignment for a selection runs on demand; Compare Translations aligns only
  the selected verses (up to five per render) in the browser.
- LX3 search, entry detail, and concordance routes and performance paths were
  not changed.
- CSS uses existing PLAISIO tokens, supports light/dark themes, wraps long
  content, scrolls wide comparison tables inside their own wrapper, and uses
  touch-sized action targets at mobile width.
- Existing reader selection, highlights, notes, translation switching,
  browser back/forward (LX3 occurrence navigation), PWA service-worker
  refresh, keyboard selection, and mobile layout tests pass.
- No new speedup is claimed; no benchmark timing was measured beyond test
  completion and bounded payload assertions.

## 6. Source licensing and provenance

- LX2 SQLite archive/manifest/hash and CKL scholarly records were not
  modified.
- Sidecar sources (already pinned for LX2):
  - Open Scriptures Hebrew Lexicon `HebrewStrong.xml`, revision
    `21c9add13bc727d3a951361778e97e3ff7afd1ce`, CC BY 4.0, attribution Open
    Scriptures Hebrew Bible Project; underlying Strong's/BDB public domain.
  - Open Scriptures Greek Strong's `strongsgreek.xml`, revision
    `0acd2f251c2d35ff8db2dece4e0593979d3ac223`, XML prologue “Public Domain --
    Copy Freely”; e-text prepared by Ulrik Petersen.
- `renderings.manifest.json` records licenses, revisions, file digests, and
  attribution; `framework/lexical/database/DATA-LICENSE.md` was updated with
  the sidecar notice and statement of changes.
- No AI-generated lexical mappings or definitions were added.

## 7. Acceptance cases verified

Real LX2 token payloads and explicitly marked synthetic fixtures cover:

| Case | Result |
| --- | --- |
| Genesis 1:1 — bara / create | `created` → probable H1254 (inflection evidence), morphology and source rendering shown |
| Genesis 1:1 — multiword bereshit | `In the beginning` → H7225 multiword candidate with prefix-span evidence |
| Genesis 1:1 — direct-object particle | Unmatched H853 marked `omitted`; second H853 has conjunction-prefix possible match for “and” |
| Psalm 23:6 — hesed | KJV `mercy` and ASV `lovingkindness` both candidate H2617, position 3 |
| Psalm 51 — versification | Psalm 51:1 reports `merged` with tokens from original-language 51:2 and 51:3; Psalm 51:3 maps explicitly to 51:5; `mercy` stays ambiguous between H2617 and H7356 |
| Daniel 2:4 — Aramaic | `king` includes Aramaic H4430 (noun) and Hebrew H4428 ambiguously; Aramaic token identity preserved |
| John 1:1 — repeated logos | `Word` yields distinct candidates at positions 5, 8, 17 (plus article token sets), `ambiguous_match`; never auto-selected |
| John 1:3 — G1520 vs G1519 | G1520 present at position 10; G1519 absent from verse and excluded in synthetic distinguishing test; G1520 candidate only for “one” in controlled fixture |
| John 3:16 — reordered/multiword | `only begotten` → G3439 multiword; `gave` → G1325 irregular inflection; ASV/KJV God → G2316 position 5 |
| Omitted Greek articles | Synthetic no-article translation text marks all five John 3:16 G3588 articles `omitted` |
| Supplied English words | Synthetic variant text marks supplied/unmatched words explicitly |
| Repeated English words | Repeated `Word`, `God`, `was` remain separate token candidates |
| Ambiguous glosses | Psalm 51 `mercy` and synthetic many-to-many share-rendering case remain ambiguous |
| Reordered words | Synthetic reordered span sets `reordered: true` on the later token |
| Textual variants | Synthetic `formed` for Genesis creation has no candidate and returns `no_equivalent` / supplied-word explanation |
| Verified edition mapping hook | Synthetic explicit mapping yields `verified_alignment` / `verified_edition_mapping`; heuristic run stays `possible_match` |
| Unresolved source gap | Synthetic `source_gap` token yields `unresolved` with no invented definition |
| Unmapped/edition gap | John 7:53 returns `edition_gap`, zero tokens, explicit notice, no candidate mapping |

## 8. Test results

Commands run on 2026-12-27 (local branch):

- `.venv/bin/python -m pytest -q tests/test_lexicon_lx4.py tests/test_lexicon_lx2.py tests/test_lexicon_lx3.py` — **58 passed**.
- `node --test tests/frontend/*.test.js` — **355 passed** (includes LX4 alignment, engine fixtures, privacy sentinel tests, SW/assets, reader, import, security).
- `.venv/bin/python -m pytest -q tests/playwright/test_lexicon_lx4.py` — **6 passed** (desktop alignment, phrase/multiword, translation switch, ambiguous manual confirmation, private XML sentinel alignment + comparison matrix, offline/unavailable state, bounded reference-only request, screenshots).
- `.venv/bin/python -m pytest -q tests/playwright/test_lexicon_lx3.py` — **11 passed** (LX3 regression).
- `.venv/bin/python -m pytest -q tests/webkit/test_lexicon_lx4_webkit.py` — **1 passed** (WebKit alignment, confirmation, entry, mobile width, reference-only requests).
- `.venv/bin/python -m pytest -q tests/webkit/test_lexicon_lx3_webkit.py` — **1 passed** (LX3 WebKit regression).
- `.venv/bin/python -m pytest -q tests/webkit/test_safari_research_visibility.py` — **4 passed** (Safari/PWA service-worker refresh against cache version v83).
- `.venv/bin/python -m pytest -q tests/gui/test_lexicon_lx4_ui.py` — **1 passed** (Selenium Chrome alignment, confirmation, lexical entry, reference-only requests).
- `.venv/bin/python -m pytest -q tests/gui/test_bible_reader_phase1.py -k "stylesheet_loads or taps_ranges"` — **2 passed** (reader selection/touch and offline stylesheet PWA behavior).
- `.venv/bin/python -m pytest -q tests/test_web_app.py -k "service_worker or manifest or 1333 or shell"` — **5 passed**.
- `.venv/bin/python -m pytest -q tests/test_github_translation_catalog.py tests/test_narrative_explorer_ui_config.py` — **2 passed**.
- `.venv/bin/python tools/validate.py framework/` — **OK — 94 module(s) valid**.

Affected pinned shell asset versions were updated consistently in templates,
`bhf_web/static/style.css`, `bhf_web/static/sw.js` (`CACHE_VERSION = "v83"`),
and their existing tests: `style.css`, `lexicon.css`, `reader-selection.js`,
`lexicon-alignment.js` (new), `htmx-lite.js`, `resource-router.js`, and
`study-companion.js` use version `20261227lx4`; `lexicon-workspace.js` was not
changed and keeps `20261226lx3final1`.

## 9. Screenshots

Captured by Playwright Chromium on the local test server:

- [Alignment candidates — desktop light](screenshots/lexicon-lx4-desktop-light.png)
- [Confirmed alignment — desktop dark](screenshots/lexicon-lx4-desktop-dark.png)
- [Alignment — mobile dark](screenshots/lexicon-lx4-mobile-dark.png)
- [Compare Translations token matrix — desktop light](screenshots/lexicon-lx4-comparison-desktop.png)

Screenshots were visually inspected for layout, RTL form display, state labels,
and mobile width without overflow.

## 10. Hosted Vercel verification

Verified on 2026-12-27 against the protected Vercel preview deployment for the
LX4 runtime commit `cf1d4839` on `feature/lexicon-v1-readiness`, using the
authenticated Vercel CLI (`mcscwizzy`, Vercel CLI 69.10.0) and `vercel curl`
automatic protection bypass. Deployment protection was **not** disabled.

- Deployment: `https://biblical-hermeneutics-framework-jyekbbp0s-mcscwizzys-projects.vercel.app`
  (project `biblical-hermeneutics-framework`, target `preview`, status Ready).
- `vercel inspect` confirmed Ready status; `vercel curl /api/lexicon/verse-tokens?book=Genesis&chapter=1&verse=1`
  returned HTTP 200 with `cache-control: public, max-age=300`, seven verified
  Genesis 1:1 tokens (H7225 with source renderings including “beginning”, H1254
  with “create”), `verified_edition_mappings: []`, and the translation-
  independent alignment note.
- Hosted GET with sentinel query parameters (`selected_text`, `translation_text`)
  did not echo the sentinel. Hosted POST to the token endpoint returned HTTP
  405. Hosted `John 7:53` returned `edition_gap`, zero tokens, and an explicit
  notice.
- Hosted `/` shell contains `lexicon-alignment.js?v=20261227lx4`,
  `htmx-lite.js?v=20261227lx4`, and `style.css?v=20261227lx4`; hosted `/sw.js`
  contains `CACHE_VERSION = "v83"`, `lexicon-alignment.js?v=20261227lx4`, and
  `study-companion.js?v=20261227lx4`.
- A docs-only report follow-up commit may follow this runtime commit; it does
  not change the verified runtime behavior.

## 11. Known limitations

- LX2 has no verified per-edition token alignment data. All candidate
  associations are therefore heuristic lexical candidates; the engine supports
  verified edition mappings when a reviewed source provides them, but none are
  shipped in LX4.
- Candidate matching uses lexical renderings, glosses, morphology, and
  transliteration. It does not perform syntax, discourse, or semantic-role
  analysis. Repeated function words and shared glosses legitimately remain
  ambiguous until the user confirms.
- Source KJV usage lists can contain overlapping renderings (for example “one”
  in multiple Strong's entries). The UI keeps these as ambiguous candidates
  rather than choosing one silently.
- Hebrew/Greek prefix morphology can produce a probable function-word candidate
  set in addition to a base content-word candidate; the UI labels these as
  possible candidates and requires confirmation.
- Synthetically constructed fixtures are explicitly marked as not scholarly
  data and are used only to exercise relationship/state handling.
- Compare Translations aligns up to the first five selected verses per render
  and does not build a full chapter alignment database in browser memory.
- Offline original-language tokens are available only when the token response
  is already cached by the browser/service worker; otherwise the explicit
  offline-unavailable state is shown. Full offline lexical support remains
  LX6 scope.
- Deployment protection on hosted Vercel preview remains enabled; hosted checks
  use authenticated Vercel CLI access and do not disable protection.
