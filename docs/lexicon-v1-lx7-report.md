# PLAISIO Lexicon 1.0 — LX7 Report

**Phase:** LX7 — Interactive Interlinear Word Study and UX Refinement
**Branch:** `feature/lexicon-v1-readiness` (PR #131 targeting `preview`)
**LX6 checkpoint:** `d77b9df1`
**Date:** 2026-12-28

LX7 replaces the default numbered token-card Word Study view with a compact,
interactive interlinear display built from the existing lexical tokens,
translation text, and LX4 alignment evidence. It is a presentation and
interaction phase: the lexical dataset, offline pack, LX2–LX6 scholarly data,
CKL records, and source licensing were not rebuilt or changed.

## 1. Deliverable summary

| Area | Outcome |
| --- | --- |
| Default Word Study | Compact interlinear with original-language tokens directly above matching English words or phrases, natural inline wrapping, and no repeated per-token cards. |
| Selection | Select an original-language token or an English word. A single candidate opens immediately as a suggested alignment; multiple candidates use a compact chooser with explicit confirmation; zero candidates are shown as unmapped. |
| Highlighting | Selected token identity and its associated English span are highlighted independently; repeated occurrences of the same lemma keep distinct identities. Reader selection is synchronized where a supported association exists. |
| Viewing modes | Default Translation order, plus Original-language order with canonical sequence, Hebrew/Aramaic RTL, Greek LTR, and supported English renderings. Mode changes preserve token identities and alignment data. |
| Guardrails | Verified lexical identity, probable alignment, user confirmation, ambiguous candidates, reordered one-to-many/many-to-one spans, unresolved matches, unmatched tokens, omitted/unknown matches, and edition-gap/no-equivalent states remain distinct. Unmatched tokens are retained in an unmatched section. |
| Detail panel | One updating panel with form, transliteration, Strong's, gloss, plain morphology, Open lexical entry, and Concordance; LX5 progressive disclosure hydrates lazily and is not auto-expanded. |
| Alternate list | The detailed original-language token list remains available behind an optional `Detailed token list` control and is not the default view. |
| Return flow | Opening a lexical entry or concordance from the selected-word panel can return to Word Study with selection, order, and scroll context preserved. |
| Mobile/accessibility | Responsive wrapping, no horizontal page scroll at 320/375/390/430/768/1440 px, 44 px touch targets, visible focus, accessible names, language/direction attributes, selection announcements, and light/dark contrast pass automated checks. Manual screen-reader and 200% zoom checks remain outstanding for AC-O2. |
| Offline | Uses the existing LX6 pack and engine unchanged. Installed offline Word Study, detail, chooser, lexical entry, return flow, and client alignment make zero network requests. Pack remains **8,832,836 bytes gzip** (budget 10,000,000), with dataset logical SHA-256 `67b3b000bef50a0c687089dd1227c90c4978116b39d4b60006f28809c5029c77`. |
| Performance | One bounded token request per selected verse, one lazy detail request per new selected word, no per-word request burst. Measured clean local run: initial interlinear render median 1.6 ms (max 2.1 ms); click-to-basic detail 58.8 ms; click-to-complete detail 69.9 ms. |

## 2. Implementation

### New pure interlinear module

`bhf_web/static/lexicon-interlinear.js` (`window.BHFLexiconInterlinear`) is a
pure UMD module with no network, storage, or DOM side effects. It exports
model builders, candidate matching, HTML renderers, direction/language helpers,
stable token identities, and basic-detail rendering:

- `buildVerseModel` / `buildPassageModel`: combine one or more verse token
  payloads with the selected translation text and `BHFLexiconAlignment.alignVerse`
  results. Translation word offsets are reconstructed sequentially from the
  displayed translation text, so punctuation, spacing, and wording stay intact.
- Stable identity: `${token_reference}|${position}|${language}`. The same
  surface or lemma in another occurrence or another verse is a different
  identity.
- `renderInterlinear`: Translation order and Original-language order. Each
  token group keeps the original-language token and its English word together
  so wrapping cannot separate them. Hebrew and Aramaic use `dir="rtl"` with
  `lang="he"` / `lang="arc"`; Greek uses `dir="ltr"` with `lang="el"`.
- `renderCandidateChooser`: compact candidate list with explicit selection
  buttons and a close/cancel path. No candidate is selected until the user
  confirms one.
- `renderSelectedDetailBasic`: immediate selected-word summary with form,
  transliteration, Strong's, language, plain morphology, gloss, and actions.

### Controller and interaction flow

`bhf_web/static/htmx-lite.js` adds the LX7 controller. Passage-level Word
Study requests without an explicit token selection are routed through
`requestInterlinearWordStudy`; LX4 client alignment, reader selection,
concordance, lexical entry, and offline request paths remain intact.

- **Bounded loading:** tokens come from
  `GET /api/lexicon/verse-tokens?book=...&chapter=...&verse=...`, one request
  per selected verse (bounded to 24 verses per Word Study), with a 100-entry
  token cache. Alignment runs in the browser using existing LX4 logic.
- **Lazy detail:** selecting a token renders the basic detail immediately,
  then sends one `POST /api/study/actions` request containing reference,
  position, language, lemma/form, and `originalLanguage: true` with
  `selectedText: ""`. Detailed results are cached up to 100 identities.
  Translation text is never sent to the server.
- **English selection:** clicking an English word computes candidates from
  the existing alignment model. One candidate opens as a suggested alignment
  with a Confirm association button; multiple candidates open the chooser;
  zero candidates show the explicit unmapped/no-supported-association state.
  English word position is never used to infer a token.
- **Selection synchronization:** selecting a token calls the existing reader
  selection context with the token's book/chapter/verse/position/language,
  marks the reader verse as linked, and restores the selected token when
  returning to Word Study.
- **Mode switching:** switching modes re-renders token order only. The
  selected identity, selected span, confirmation sets, and hydrated detail
  stay unchanged. Multi-verse models keep each verse's tokens scoped to its
  own reference and never mix tokens between verses.
- **Clear selection:** the selected-word panel exposes a `Back to verse`
  control (`data-word-study-back`) that clears the selected token, removes
  highlights and the associated span, and restores shared verse selection
  context without closing Word Study.
- **Return context:** opening a lexical entry or concordance preserves the
  Word Study DOM (via `data-preserve-on-workspace-show`), selected token,
  order, and scroll position. A dynamic “Back to Word Study” bar restores
  them and returns focus to the selected-word area.
- **Alternate token list:** `Detailed token list` lazily renders the prior
  ambiguity list from the same models and keeps token selection wired to the
  shared selected-word panel.

### Assets and cache versions

- `lexicon-interlinear.js?v=20261227lx7` is loaded after `lexicon-alignment.js`
  and before `htmx-lite.js` in `bhf_web/templates/index.html`.
- `style.css`, `lexicon.css`, and `htmx-lite.js` use `?v=20261227lx7`;
  `templates/offline.html` uses the matching style version.
- Service worker `CACHE_VERSION` is `v88`, with both versioned and unversioned
  LX7 script/style entries. The offline pack and manifest remain excluded from
  precache and use `cache: "no-store"`.

## 3. Alignment safeguards and scholarship

LX4 and LX5 safeguards are preserved and surfaced in the interlinear UI:

- **Verified lexical identity vs probable alignment:** tokens keep verified
  form, lemma, Strong's number, morphology, and resolution status. Placement
  above an English word is shown as a probable lexical candidate, not a
  verified edition-specific mapping. The guardrail states: “PLAISIO does not
  infer a token from English word position.”
- **User confirmation:** selecting a candidate or confirming an association
  is tracked separately from direct token selection and from a single
  possible candidate. Confirmed tokens receive a distinct badge and
  `aria-pressed` state.
- **Ambiguity and reordering:** multiple candidates remain unselected until
  confirmed. Reordered candidates, one-to-many/many-to-one associations, and
  unmatched tokens are labelled; unmatched tokens are retained in a dedicated
  section rather than discarded.
- **Unresolved, missing, and edition states:** unknown/no-supported matches,
  omitted or supplied words, `prefix_or_particle` tokens, unresolved source
  gaps, explicit no-equivalent references (Acts 8:37), and edition-gap
  references (John 7:53) keep explicit status text and notices. Hebrew
  prefixes, articles, and particles such as Genesis 1:1 `H853` are not
  silently removed.
- **No invented content:** LX7 adds no definitions, morphology, senses,
  alignments, contextual interpretations, or AI generation. Detail content is
  the existing deterministic LX5 lexical result with its existing source
  attribution and progressive disclosures.

## 4. Visual acceptance and screenshots

The LX7 Playwright suite captures the screenshot matrix into
`docs/screenshots/` as `lexicon-lx7-*.png`. The following views are linked
here; the desktop Greek and Hebrew, chooser, selected detail, expanded
definitions, mobile Greek/Aramaic, 320 px, and offline views were visually
reviewed during implementation for compact flow, wrapping, highlights, contrast,
and readable Hebrew points/Greek accents.

- Desktop Greek interlinear:
  [light](screenshots/lexicon-lx7-desktop-greek-interlinear-light.png) ·
  [dark](screenshots/lexicon-lx7-desktop-greek-interlinear-dark.png)
- Desktop Greek original-language order:
  [light](screenshots/lexicon-lx7-desktop-greek-original-order-light.png)
- Desktop Greek ambiguous chooser:
  [light](screenshots/lexicon-lx7-desktop-greek-ambiguous-chooser-light.png) ·
  [dark](screenshots/lexicon-lx7-desktop-greek-ambiguous-chooser-dark.png)
- Desktop Greek selected-word details:
  [light](screenshots/lexicon-lx7-desktop-greek-selected-word-details-light.png) ·
  [dark](screenshots/lexicon-lx7-desktop-greek-selected-word-details-dark.png)
- Desktop Greek expanded scholarly definitions:
  [light](screenshots/lexicon-lx7-desktop-greek-expanded-definitions-light.png) ·
  [dark](screenshots/lexicon-lx7-desktop-greek-expanded-definitions-dark.png)
- Desktop Hebrew interlinear:
  [light](screenshots/lexicon-lx7-desktop-hebrew-interlinear-light.png) ·
  [dark](screenshots/lexicon-lx7-desktop-hebrew-interlinear-dark.png)
- Desktop Aramaic original-language order:
  [light](screenshots/lexicon-lx7-desktop-aramaic-original-order-light.png)
- Desktop edition-gap handling:
  [light](screenshots/lexicon-lx7-desktop-edition-gap-light.png)
- Mobile Greek interlinear:
  [light](screenshots/lexicon-lx7-mobile-greek-interlinear-light.png) ·
  [dark](screenshots/lexicon-lx7-mobile-greek-interlinear-dark.png)
- Mobile Greek selected-word details:
  [light](screenshots/lexicon-lx7-mobile-greek-selected-details-light.png) ·
  [dark](screenshots/lexicon-lx7-mobile-greek-selected-details-dark.png)
- Mobile Hebrew selected-word details:
  [light](screenshots/lexicon-lx7-mobile-hebrew-selected-details-light.png) ·
  [dark](screenshots/lexicon-lx7-mobile-hebrew-selected-details-dark.png)
- Mobile Aramaic interlinear:
  [light](screenshots/lexicon-lx7-mobile-aramaic-interlinear-light.png) ·
  [dark](screenshots/lexicon-lx7-mobile-aramaic-interlinear-dark.png)
- Mobile 320 px Hebrew selected details:
  [light](screenshots/lexicon-lx7-mobile-320-hebrew-selected-details.png)
- Offline Word Study:
  [light](screenshots/lexicon-lx7-offline-word-study-light.png) ·
  [dark](screenshots/lexicon-lx7-offline-word-study-dark.png)

## 5. Accessibility and mobile review

Automated LX7 checks (`tests/playwright/test_lexicon_lx7.py`) verify:

- Keyboard reachability of order controls, token buttons, English word
  buttons, chooser candidates, confirmation, and detail disclosures.
- Visible focus ring (outline present, at least 2 px) and Enter selection.
- Accessible names for tokens (Strong's, language, alignment status), English
  words (candidate count/state), toolbar groups, and view controls.
- `lang`/`dir` on original-language forms and translation flow; Hebrew/Aramaic
  RTL layout order and Greek LTR; LTR English renderings inside RTL flows.
- Polite selection announcements including form, Strong's, language, status,
  and association state; chooser open/confirm announcements.
- Light and dark contrast measurements of at least 4.5:1 for token forms,
  English words, guardrails, instructions, and the selected-word detail panel.
- Viewports 320, 375, 390, 430, 768, and 1440 px with no horizontal page
  overflow and a reachable selected-word panel. Existing mobile Study
  Companion dock navigation and close-control behavior remain in place.
- Minimum 44 px touch targets for interactive Word Study controls, compact
  spacing, and wrapping groups that keep tokens with their English words.
- Reduced-motion styles and focus restoration after returning from lexical
  entry/concordance.

### AC-O2 status: BLOCKED (manual checks outstanding)

Automated tests and simulated viewport resizing are not a manual screen-reader
or browser-zoom check. **AC-O2 remains BLOCKED until the project owner records
the manual checks below.**

Owner acceptance checklist:

1. **Screen reader (desktop):** With NVDA + Firefox/Chrome (or VoiceOver +
   Safari), open John 1:1 and Psalm 23:6 Word Study. Confirm token and English
   word buttons have understandable names including language and Strong's
   information; selecting a token announces the selection once; choosing an
   English word announces candidate count/status and the chooser confirmation;
   the selected-word panel heading, details, and collapsed disclosures read in
   a sensible order; hidden duplicate controls are not announced.
2. **Screen reader (mobile):** With TalkBack + Chrome on Android and VoiceOver
   + Safari on iOS at 390 px and 320 px, confirm touch selection works, Hebrew
   points and Greek accents are not clipped, wrapping keeps tokens with their
   English words, the selected-word panel is reachable, and the Study
   Companion dock/navigation and close controls still work.
3. **200% browser zoom:** At 200% zoom in Chrome, Firefox, and Safari (desktop
   widths 1440 px and 768 px as starting points), confirm no horizontal page
   scroll, no clipped text or Hebrew/Greek marks, visible focus, and a
   reachable selected-word panel and detail actions.
4. **Sign-off:** Record who performed each check, browser/OS/assistive
   technology versions, and results in PR #131. Change AC-O2 from BLOCKED to
   PASS only after that human acceptance.

## 6. Offline compatibility

- Uses the existing LX6 offline pack and `lexicon-offline.js` engine through
  the existing `requestJson` routing; no separate offline database or
  duplicate lexical dataset was added.
- Pack artifact unchanged: `bhf_web/static/data/lexicon/lexicon-pack.json.gz`,
  **8,832,836 bytes gzip** (≤ 10,000,000), SHA-256
  `29ae52cfcf3bc8a1fc1675e079c092a0ea7cebbd3e3fde97a784a532b0a868f9`,
  pack version `lx6-67b3b000bef50a0c`, schema v5, dataset logical SHA-256
  `67b3b000bef50a0c687089dd1227c90c4978116b39d4b60006f28809c5029c77`.
- The Playwright offline test installs the pack, disables browser network,
  opens Word Study, selects tokens, opens the chooser, opens a lexical entry,
  returns to Word Study, and asserts zero network requests. Existing LX6
  WebKit offline install/use/removal coverage also passes.
- Device-local translations remain in browser storage; imported/private
  sentinel text is displayed locally in the interlinear and never appears in
  request URLs or bodies. The service worker still excludes the pack and
  manifest from precache.

## 7. Performance and request behavior

Measured with Playwright Chromium (headless, local test server, 1440×1000)
on John 1:1 using the final LX7 test run:

| Measurement | Result |
| --- | ---: |
| Passage open/render to visible interlinear article | 113.4 ms |
| Initial interlinear model + render (16 samples after warm-up) | median **1.6 ms**, max **2.1 ms** |
| Click token to basic selected-word detail | **58.8 ms** |
| Click token to complete hydrated detail | **69.9 ms** |
| Token API requests for one verse | **1** |
| Detail API requests after first and second token selections | **1 each** (2 total; cached token data reused) |
| Per-word lexical requests | **0** |

The passage-open and detail measurements varied between runs (107.4–449.2 ms
passage open, 37.9–152.9 ms basic detail, and 58.2–1000.2 ms complete detail
depending on local load; the clean single-test run is reported in the table). They
include UI navigation and server work, not only interlinear rendering. No
speedup claim is made for hosted environments. Request-bound assertions
confirm one bounded token request per verse and lazy detail hydration rather
than a separate lexical request for every displayed word.

## 8. Regression evidence

The following results were observed in this local environment, including the
final Lexicon 1.0 acceptance checkpoint on `eb738f42`:

| Check | Result |
| --- | --- |
| Frontend Node tests (`node --test tests/frontend/*.test.js`) | **377 passed, 0 failed** |
| LX7 module tests (`tests/frontend/lexicon-interlinear.test.js`) | **13 passed** |
| LX7 Python asset/pack/guardrail checks (`tests/test_lexicon_lx7.py`) | **3 passed** |
| LX7 Playwright browser tests (`tests/playwright/test_lexicon_lx7.py`) | **12 passed** in 52.81 s on the final test file |
| Full Playwright Chromium suite (`tests/playwright`) | **59 passed** in 252.10 s on the final code and test file |
| Full WebKit suite (`tests/webkit`) | **13 passed** in 65.46 s |
| Full non-GUI Python suite (CI job command: `pytest -q -n 2 --dist loadfile --ignore=tests/gui --ignore=tests/test_web_ui_selenium.py --ignore=tests/test_ne6_geography_selenium.py`) | **3,060 passed, 64 skipped, 2 warnings, 6,024 subtests passed** in 891.44 s, run with the CI-equivalent `.bhf` precondition directory present |
| Missing `.bhf` precondition (`test_gui_diagnostics.py`) | Resolved with the standard CI setup `mkdir -p artifacts/python .bhf`; `tests/test_gui_diagnostics.py` **2 passed**. The directory is local, gitignored runtime state created by CI on a fresh checkout. |
| Pack-generation concurrency (`tests/test_web_ui_selenium.py::test_reader_translation_request_completes_during_study_pack_generation`) | **1 passed** in 22.44 s. The wall-clock "pack still running" assertion was replaced by a deterministic server-side gate that holds study pack generation while the Bible chapter request and a translation change complete, then releases pack generation and asserts the pack completes with HTTP 200 and `pack_id = study`. No sleeps, production slowdown, or weakened assertions were added. |
| Framework validation (`python tools/validate.py framework/`) | **94 modules valid** |
| NE-9C/NE-10 compatibility (`tools/validate_ne9c_current_compatibility.py`) | **passed** (read-only) |
| CKL validation (`tools/ckl_validate.py --root framework/canonical_library`) | **687 valid, 0 errors, 14 pre-existing warnings**; CKL files unchanged |
| Scripture Trails (`--validate`, `--check`, `tests/test_scripture_trails_build.py`) | **valid / current / 33 passed** |
| Targeted Selenium GUI lexicon tests (`tests/gui/test_lexicon_lx4_ui.py`, `lx5`, `lx6`) | **3 passed** in 18.73 s |
| Full Selenium GUI suite (`tests/gui`) | **271 passed** in 1439.77 s (23:59) in the local Chrome run |
| Docker production build and smoke | **passed locally.** `docker build -t bhf-lx7-smoke .` exited 0 with strict lexical validation and smoke run during seed build. A started container returned `/api/health` `{"status":"ok","service":"bhf-web"}`, `/api/lexicon/search?q=H2617` returned the expected H2617 entry, and `/` served `lexicon-interlinear.js?v=20261227lx7`, `htmx-lite.js?v=20261227lx7`, and `style.css?v=20261227lx7`. Container removed after smoke; CI production Docker gate still runs on the release workflow. |
| Hosted Vercel preview verification (checkpoint `eb738f42`, 2026-12-28) | **passed** against the protected preview deployment using authenticated `vercel curl` (Vercel CLI 69.10.0, user `mcscwizzy`); deployment protection was not disabled. Details below. |
| Required GitHub PR checks on checkpoint `eb738f42` | **all passed**: `validate` (2m17s), `validate-build-package` (27s), `WebKit Safari and PWA research tests` (2m39s), `Vercel` (deployment completed), `gui` (40m42s), and `Vercel Preview Comments`. |

### Hosted Vercel verification (checkpoint `eb738f42`)

The protected preview deployment
`https://biblical-hermeneutics-framework-r3bd4p443-mcscwizzys-projects.vercel.app`
(`dpl_BxNYtpFpEf6WYQVzfEaddQCpzR6W`, project
`biblical-hermeneutics-framework`, target `preview`, status Ready) matched
`githubCommitSha` `eb738f42d4819f2e01fcaf7ea91f34adc8114f58`.

- Hosted `/` served `lexicon-interlinear.js?v=20261227lx7`,
  `htmx-lite.js?v=20261227lx7`, and `style.css?v=20261227lx7`; hosted
  `/static/sw.js` contained `CACHE_VERSION = "v88"` and the `20261227lx7`
  precache entries.
- Hosted `GET /api/lexicon/verse-tokens?book=John&chapter=1&verse=1` returned
  HTTP 200 with `cache-control: public, max-age=300`, 17 verified tokens,
  John 1:1 identity versification, G3056 λόγος at position 5, empty
  `verified_edition_mappings`, and no sentinel query parameters in the
  response.
- Hosted `POST /api/study/actions` for John 1:1 position 5 G3056 returned
  `action = word_study`, `status = complete`, and a complete `word_study`
  payload containing G3056 with no sentinel text.
- Hosted `GET /api/lexicon/search?q=H2617&language=hebrew` returned H2617
  חֶסֶד, and `GET /api/lexicon/entry?language=greek&strongs=G3056&book=John&chapter=1&verse=1`
  returned lemma λόγος with `expanded_depth.status = expanded`.
- Hosted `/api/offline/manifest` reported the lexicon pack at
  `8,832,836` bytes with URL `/static/data/lexicon/lexicon-pack.json.gz`
  and SHA-256
  `29ae52cfcf3bc8a1fc1675e079c092a0ea7cebbd3e3fde97a784a532b0a868f9`;
  hosted `/static/data/lexicon/lexicon-pack.json.gz` returned HTTP 200 with
  `content-length: 8832836`.

The LX7 changes did not modify CKL content, lexical source data, the offline
pack, or LX2–LX6 scholarly outputs. Existing LX3/LX5/LX6 browser tests were
updated only where the new default interlinear and lazy hydration changed
timing/DOM assumptions (for example, waiting for hydrated detail and checking
hyphen-separated local marker words in the interlinear flow); assertions were
not removed or weakened.

## 9. Outstanding acceptance items

1. **AC-O2 manual checks (BLOCKED):** complete the owner checklist in section 5
   (desktop/mobile screen reader and 200% zoom) before marking AC-O2 passed.
2. **Final PR verification:** local full Playwright (59 passed), full Selenium
   GUI (271 passed), LX7 browser/module tests, WebKit (13 passed), Docker
   build/smoke, targeted `.bhf` precondition checks, pack-concurrency test, and
   full non-GUI Python regression (3,060 passed, 64 skipped, 6,024 subtests)
   all passed. Hosted protected Vercel preview verification passed on checkpoint
   `eb738f42`, and the required GitHub PR checks on `eb738f42` all passed
   without disabling deployment protection or bypassing checks. The acceptance
   checkpoint corrective commit changes only `tests/test_web_ui_selenium.py` and
   this report; it preserves runtime behavior, the lexical dataset, and the
   offline pack, and runs the normal preview PR checks again.
3. **Promotion-only `Production release gate`:** runs only through the normal
   `preview` → `master` workflow after human acceptance. LX7 does not merge
   PR #131 and does not promote to `master`.

## 10. Readiness statement

LX7 is complete as a preview-target implementation and is ready for human
review on PR #131. The interlinear Word Study experience, selection/
confirmation flow, two order modes, LX4/LX5 safeguards, selected-word detail
panel, mobile behavior, offline compatibility, automated accessibility
coverage, screenshots, and regression evidence are in place. Do not merge
PR #131 or promote to `master` without human acceptance and the required
preview-to-master gates.
