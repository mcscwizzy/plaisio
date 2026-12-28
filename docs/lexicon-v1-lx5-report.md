# PLAISIO Lexicon 1.0 — LX5 Contextual Depth Report

This report records the LX5 implementation on `feature/lexicon-v1-readiness`
(PR #131 targeting `preview`) and follows the LX5 requirements in
[`lexicon-v1-readiness-audit.md`](lexicon-v1-readiness-audit.md). The LX4
acceptance checkpoint was `e6448080`. LX2, LX3, and LX4 behavior is preserved.

> **Status:** implementation, data build, local regression tests, and visual
> checks are complete. Docker and hosted preview verification results are in
> sections 8 and 9. No merge, promotion, or LX6 work was done.

## 1. Objective and result

LX5 adds source-supported lexical depth to the existing Strong's-based
lexicon:

- Open Scriptures Brown–Driver–Briggs (`BrownDriverBriggs.xml`) and
  `LexicalIndex.xml` expanded definitions, numbered senses, sense citations,
  and source word-group root/related-lemma relationships.
- STEPBible TBESG expanded Greek definitions, numbered senses, sense citations,
  and transliteration.
- STEPBible TEHMC/TEGMC morphology expansions for Hebrew, Aramaic, and Greek.
- Source-cited contextual sense lookup, bounded queries, progressive-disclosure
  Word Study and Lexicon UI, and plain-language morphology.

No LLM/AI definitions or lexical classifications were added. No proprietary
dictionaries or permission-restricted fields were imported.

## 2. Scholarly source audit

The database stores 12 LX5 source decisions in `lexical_source_decisions`
(5 accepted for depth sourcing, 7 excluded). Existing LX2 sources remain in the
source inventory; the accepted sources table below includes them for a complete
view. Decisions are recorded in the database, manifest,
`framework/lexical/licensing.py`, `framework/lexical/database/DATA-LICENSE.md`,
and `docs/lexicon-sources.md`.

### Accepted and existing sources

| Source | Pinned revision | License and attribution | Imported fields |
| --- | --- | --- | --- |
| Open Scriptures HebrewLexicon (`HebrewStrong.xml`) | `21c9add13bc727d3a951361778e97e3ff7afd1ce` | CC BY 4.0; underlying Strong's Hebrew dictionary public domain; attribution Open Scriptures Hebrew Bible Project | Strong's entries, transliteration, definitions, renderings (existing LX2/LX4) |
| Open Scriptures `BrownDriverBriggs.xml` + `LexicalIndex.xml` | `21c9add13bc727d3a951361778e97e3ff7afd1ce` | CC BY 4.0 at the pinned `readme.md`; underlying BDB (1906) public domain; attribution Open Scriptures Hebrew Bible Project | BDB definitions, source-numbered senses, sense citations; LexicalIndex word-group root and related-lemma relationships. TWOT numbers are used for grouping only; no TWOT definition text is imported. |
| Open Scriptures Greek Strong's (`strongsgreek.xml`) | `0acd2f251c2d35ff8db2dece4e0593979d3ac223` | Public-domain Strong's Greek dictionary text per XML prologue (“Public Domain -- Copy Freely”); e-text prepared by Ulrik Petersen; repository build script GPL 3.0 is not imported | Existing LX2 Greek dictionary entries |
| STEPBible TBESG | `5de0a47f35f0fc13dfe1430d104e5db8a4285f9c` | CC BY 4.0 per file header and repository README; attribution Tyndale House and STEPBible.org | Abbott-Smith-based Greek definitions, source-numbered senses, sense citations, transliteration, gloss |
| STEPBible TEHMC/TEGMC | `5de0a47f35f0fc13dfe1430d104e5db8a4285f9c` | CC BY 4.0 per file headers; attribution Tyndale House and STEPBible.org | Hebrew, Aramaic, and Greek morphology code expansions and examples |

MACULA Greek mapping fields (`strong` and lemma compatibility evidence) remain
accepted only as in LX2, under CC BY 4.0 Clear mapping terms at revision
`8423afe47b9e8f24b7772e808af45c7159a6fe7e`. MACULA glosses, MARBLE semantic
domains, and SBLGNT text are not imported from MACULA.

### Excluded sources

| Source | Reason for exclusion |
| --- | --- |
| STEPBible TBESH | File header requires permission from Online Bible before definitions are applied. All TBESH definitions are excluded without explicit clearance. |
| STEPBible TAHOT/TAGNT/TVTMS/TFLSJ | Not required for LX5: Hebrew tokens come from OSHB, Greek tokens from MorphGNT, and versification from OSHB `VerseMap.xml`. TFLSJ is large and would duplicate Greek data already supplied by TBESG. Excluded to avoid unnecessary dataset size. |
| MACULA Greek MARBLE `@ln`/`@domain` and semantic-domain fields | MARBLE word-sense data is used with permission and is not CC BY 4.0. These fields are not cleared for redistribution and are excluded. |
| MACULA Hebrew | Repository license is CC BY 4.0, but its SDBH semantic domains and senses are permission-based. All fields are excluded; LX5 does not need this source. |
| Abbott-Smith standalone digital editions | Original Abbott-Smith (1922) is public domain, but separate digital-edition terms vary. Evaluated through the accepted STEPBible TBESG (CC BY 4.0, Abbott-Smith-based); no separate edition is imported. |
| Perseus LSJ / Middle Liddell | Share-alike terms and size were not needed for LX5; TBESG provides the accepted Greek lexical depth. Not imported. |
| Proprietary dictionaries (BDAG, HALOT, TWOT, NIDNTT) | Proprietary or permission-restricted. No text, senses, or definitions are imported. |

## 3. Data expansion and architecture

Schema version 5 adds these depth tables:

- `lexical_expanded_entries` — per-source expanded entry records linked to
  Strong's identities and source entry IDs (14,947 rows).
- `lexical_senses` — source-numbered lexical senses, labels, definitions, and
  source locators (27,170 rows).
- `lexical_sense_citations` — explicit source citations attached to senses
  (54,442 rows).
- `lexical_semantic_domains` — semantic domains (0 rows; no license-cleared
  dataset is imported).
- `lexical_relations` — source word-group root and related-lemma links
  (23,934 rows: 7,622 root, 16,312 related lemma).
- `lexical_morphology_explanations` — TEHMC/TEGMC morphology expansions and
  examples (2,385 rows).
- `lexical_source_decisions` — accepted/excluded source register (12 rows).

Each row carries source identity, license, attribution, revision, and source
entry or locator provenance. Deterministic identifiers are derived from source
identity and locator keys. Source-specific definitions and sense distinctions
are stored separately and are not flattened into one definition.

The importer pipeline is implemented in:

- `framework/lexical/importers/openscriptures_bdb.py`
- `framework/lexical/importers/stepbible.py`
- `framework/lexical/importers/_references.py`
- `framework/lexical/tools/import_lexical_depth.py`
- `framework/lexical/depth.py` (bounded queries)

Query bounds prevent unbounded responses: at most 80 senses per source, 60
relations, 20 contextual senses, 4,000 definition characters, and 3 sample
citations on list payloads. The existing LX2/LX3/LX4 routes and alignment
behavior remain compatible.

### Manifest and database artifacts

The LX4 checkpoint had schema 4, 14,197 entries, 11 sources, archive size
61,009,773 bytes, and expanded size 315,953,152 bytes. LX5 rebuilt the same
14,197 entries with schema 5 and 14 sources:

- Expanded database: `359,792,640` bytes (343.12 MiB), SHA-256
  `5c864f6d2a705c73d660581fa207554fa2017513b83872096442a9ea78a5d04e`.
- Compressed archive: `69,731,260` bytes (66.50 MiB), SHA-256
  `fb387dfbedab0aa6d0fed997084fb5c10a3b1ef57df5c677d5d8f64e17a39d6c`.
- Compression ratio: `0.1938`.
- Logical dataset SHA-256: `67b3b000bef50a0c687089dd1227c90c4978116b39d4b60006f28809c5029c77`.

The archive grew by 8,721,487 bytes (8.32 MiB) and the expanded database by
43,839,488 bytes (41.81 MiB) compared with LX4. The manifest records all tables,
row counts, volatile-column exclusions, provenance, and archive/expanded
digests.

Vercel temporary storage: the packaged archive is read-only in the deployment
bundle (66.50 MiB). At first use, the service extracts the expanded database
into the writable runtime directory (`/tmp/bhf-data` on Vercel). The expanded
file is 343.12 MiB, so the runtime needs at least about **350 MiB of writable
`/tmp`** (plus small headroom for other runtime files). Stale extracts are
removed before a new extract, and the archive is replaced atomically, so a
second full database copy is not retained. This fits within the documented
500 MB `/tmp` budget, but leaves limited margin if other features add large
temporary files.

## 4. Contextual Word Study and hermeneutical guardrails

`framework/lexical/depth.py` returns distinct layers:

- **Dictionary definition**: source expanded definition (BDB or TBESG), shown
  with source and attribution.
- **General semantic range**: source glosses and numbered senses, clearly
  labelled as lexical range rather than context-specific meaning.
- **Source-attested contextual sense**: returned only when an accepted source
  explicitly cites the reference for a numbered sense. Status is `attested`
  (one source sense), `multiple_attested` (more than one source sense cites
  the reference), `not_attested` (no citation; does not imply no meaning),
  `no_reference`, or `no_lexical_identity`.
- **Morphology**: plain-language explanation from verified codes, with the
  original code and scholarly terminology retained.
- **Interpretive observations**: kept separate from lexical/source evidence;
  no interpretive claim is generated.

When multiple senses cite the same reference, `uncertain` is true and the UI
shows the uncertainty note. Contextual senses are never derived from an
English translation or from LX4 heuristic alignment candidates. No citation
is not shown as “no meaning.”

Root and related-word links display the source word-group guardrail: a
historical root or related word does not determine a word's meaning in
context; meaning is established from attested usage and context. No root
gloss is injected as a definition.

Semantic domains display 0 imported rows with an explicit note that no
license-cleared semantic-domain dataset is imported and that domains are not
inferred from Strong's glosses or English translations.

Where no expanded data exists, the entry is explicitly marked as having only a
Strong's gloss (`Only a Strong's gloss is available for this entry in the
imported dataset...`), with no fabricated expanded senses, root links, or
contextual citations.

### CKL research integration

Reviewed CKL `word_study` records in the current library do not contain
populated explicit Strong's/lemma word-field references. LX5 therefore shows
no CKL research links: no automatic inference is made, and no explicit
relationship is invented. No CKL scholarly content, curations, NE-9C records,
or NE-10 passage bridges were created, rewritten, or reclassified.

### Plain-language morphology

`explain_morphology` in `framework/canonical_library/lexicon_morphology.py`
and the TEHMC/TEGMC expansions explain part of speech, person, gender, number,
case, tense, voice, mood, Hebrew/Aramaic stems and states, and prefixes,
suffixes, and particles in plain language. The original morphology code and
scholarly labels remain available. Morphology expansions total 2,385:
617 Hebrew and 304 Aramaic from TEHMC, and 1,464 Greek from TEGMC.

### Private translations

LX5 performs no per-translation lexical database build. Bundled and
device-local translations remain independent; privately imported Bible text is
not uploaded or included in telemetry or lexical APIs. All LX4 alignment
uncertainty labels and edition-gap, ambiguous, no-equivalent, and
unresolved-source behavior remain unchanged. Frontend tests enforce that
`lexicon-workspace.js` contains no `http(s)://` endpoints, storage APIs, or
selected/translation text parameters.

## 5. Coverage by language and source

Before LX5, the LX4 checkpoint had 14,197 dictionary entries and no expanded
entry, sense, citation, relation, semantic-domain, or morphology-explanation
rows. LX5 coverage is:

| Language | Strong's entries | Entries with expanded data | Coverage | Expanded source entries | Senses | Citations | Entries with a citation | Distinct cited verses | Entries with relation links |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Hebrew | 8,021 | 7,990 | 99.61% | 8,571 BDB | 16,118 | 3,241 | 2,588 | 2,518 | 7,606 |
| Aramaic | 653 | 653 | 100.00% | 667 BDB | 800 | 244 | 243 | 135 | 609 |
| Greek | 5,523 | 5,523 | 100.00% | 5,709 TBESG | 10,252 | 50,957 | 5,598 | 11,355 | 0 |
| **Total** | **14,197** | **14,166** | **99.78%** | **14,947** | **27,170** | **54,442** | **8,429** | **13,497 corpus-wide** | **8,215** |

- The 31 Hebrew entries without expanded data are Strong's-gloss-only entries
  (for example H1723); they show the explicit gloss-only note.
- All 14,197 entries remain present; original lemmas, transliterations,
  Hebrew points, Greek accents/diacritics, homographs, and Strong's
  distinctions are preserved.
- Sense citations cover 11,325 of 27,170 senses (41.68%). 6,479 senses have
  more than one citation.
- Contextual lookup distinguishes 49,547 distinct `(language, Strong's,
  verse)` attestations; 2,710 of these (5.47%) have more than one cited source
  sense and are flagged uncertain at lookup time.
- Relation rows: 7,622 root and 16,312 related lemma, from BDB/LexicalIndex word
  groups (8,215 entries with at least one relation: 7,606 Hebrew, 609
  Aramaic, 0 Greek).
- Semantic domains: **0 rows**; no cleared dataset.
- Contextual citations span 13,497 distinct verse references across 65 books.
- Source breakdown: BDB/LexicalIndex contributes 9,238 expanded entries
  (8,571 Hebrew, 667 Aramaic), 16,918 senses, and 3,485 citations. TBESG
  contributes 5,709 Greek expanded entries, 10,252 senses, and 50,957
  citations.

## 6. Performance measurements

Measured on 2026-12-27 on an Apple M2 (Darwin 27.2.0) with Python 3.13.15.
Measurements call the Python lexical/search/Word Study services directly
against the local schema-v5 database, after 10 warmup iterations and over 80
measured iterations per scenario. They include SQLite access and construction
of the returned Python/JSON payloads, but exclude HTTP/browser rendering,
network latency, and container startup. These are measurements, not speedup
claims.

### Cold start

Fresh extraction from the packaged `lexicon.sqlite.gz` into an empty temporary
runtime directory, including SHA-256 manifest verification and SQLite
integrity/usability checks:

- Runs: 3,514.2 ms, 3,776.5 ms, 2,791.6 ms.
- Median: **3,514.2 ms** (range 2,791.6–3,776.5 ms).

### Warm request latency (ms)

| Scenario | Median | p95 | Min | Max |
| --- | ---: | ---: | ---: | ---: |
| Search `H2617` (Hebrew) | 59.078 | 85.090 | 53.263 | 95.619 |
| Search `G3056` (Greek) | 57.636 | 78.507 | 52.429 | 93.749 |
| Entry detail `G3056` at John 1:1 | 274.082 | 387.020 | 231.410 | 461.885 |
| Entry detail `H2617` (expanded depth) | 240.932 | 369.995 | 199.470 | 411.392 |
| Entry detail `H1723` (Strong's-gloss-only) | 191.655 | 267.978 | 167.111 | 350.944 |
| Word Study John 1:1 word 5 (`G3056`) | 215.578 | 352.533 | 177.771 | 389.648 |
| Word Study Psalm 23:6 word 3 (`H2617`) | 381.815 | 612.602 | 320.416 | 821.170 |

Search latency remains low. Entry and Word Study latency are higher than LX3
because they now assemble multiple source layers and bounded depth data; the
observed p95 ranges exceed 300 ms for some entry/Word Study scenarios and are a
candidate for LX6 query/index tuning.

## 7. Licensing, provenance, and reproducibility

- New attribution and license text was added to
  `framework/lexical/licensing.py`, `framework/lexical/database/DATA-LICENSE.md`,
  and `docs/lexicon-sources.md`; the combined database remains under the
  existing composite license with attribution and changes notices.
- `lexical_sources` records source URL, pinned revision, license, license URL,
  attribution, redistribution status, source file names, and content hash for
  each accepted source. No excluded source data is imported.
- `logical_hash.py` covers all 15 data tables while excluding volatile
  surrogate IDs, timestamps, and absolute source paths. The manifest logical
  SHA-256 and the Docker-built seed are reported in section 8.
- `Dockerfile` now downloads the exact pinned STEPBible filenames and runs
  `import_lexical_depth` before logical-hash stamping, strict validation, and
  smoke tests. `.dockerignore` excludes local ignored source clones, source
  caches, and the generated local `framework/lexical/database/lexicon.sqlite`
  so the image builds the seed database from pinned sources only. The local
  Docker build therefore does not copy a developer's expanded database into
  the image.

## 8. Test results and verification

Local commands run on 2026-12-27 after merging `origin/preview` (no preview
commits were missing):

- `.venv/bin/python -m pytest -q tests/test_lexicon_lx2.py tests/test_lexicon_lx3.py tests/test_lexicon_lx4.py tests/test_lexicon_lx5.py tests/test_web_app.py tests/test_github_translation_catalog.py tests/test_public_beta_feedback.py` — **167 passed, 55 skipped, 4 subtests passed**.
- `node --test tests/frontend/*.test.js` — **363 passed** (includes LX5 depth UI, LX4 alignment, privacy, importer, service worker, and security tests).
- `.venv/bin/python -m pytest -q tests/playwright` — **41 passed** (full Playwright Chromium suite, including LX5 desktop/mobile Word Study depth tests and all LX4/LX3 flows).
- `.venv/bin/python -m pytest -q tests/webkit` — **12 passed** (full WebKit Safari/PWA suite, including LX5 WebKit coverage and service-worker cache refresh).
- `.venv/bin/python -m framework.lexical.tools.validate_lexicon --strict framework/lexical/database/lexicon.sqlite` — **Lexical database valid: 14,197 entries, 14 sources**; strict depth checks pass (14,947 expanded entries, 27,170 senses, 54,442 citations, 23,934 relations, 0 semantic domains, 2,385 morphology explanations).
- `.venv/bin/python -m framework.lexical.tools.smoke_lexicon --database framework/lexical/database/lexicon.sqlite` — **2/2 passed** (Greek logos/G3056 and Hebrew hesed/H2617).
- `.venv/bin/python tools/validate.py framework/` — **OK — 94 module(s) valid**.
- `.venv/bin/python tools/ckl_validate.py --root framework/canonical_library --json` — **passed**.
- `.venv/bin/python -m pytest -q tests/test_ckl_coverage_report.py tests/test_ckl_index_lifecycle.py tests/test_ckl_provider_consumers.py tests/test_ckl_scope_semantics.py tests/test_ckl_structured_claims.py tests/test_verified_ckl_provider.py tests/test_vercel_ckl_index.py` — **46 passed**.
- `.venv/bin/python tools/validate_ne9c_current_compatibility.py` — **passed** (NE-9C/NE-10 read-only hashes unchanged).
- Logged hash verification: host logical SHA-256 **`67b3b000bef50a0c687089dd1227c90c4978116b39d4b60006f28809c5029c77`**.
- `.venv/bin/python -m pytest -q tests/gui` — **270 passed in 1319.28s (21:59)** (full local Selenium GUI suite, including LX5 UI and reader/PWA checks). The first full local pass found one stale reader asset-version assertion in `tests/gui/test_bible_reader_phase1.py` (updated from `20261227lx4final1` to `20261227lx5final2`) and one local test-server environment mismatch in `tests/gui/conftest.py` (the fixture now sets the same `BHF_LOCAL_EDITORIAL_PREVIEW=1` and `BHF_ENVIRONMENT=local` values as `docker-compose.selenium.yml` for the local preview-scope test). After those fixes, the full suite passed cleanly.
- Docker build and smoke: passed; logical hash matches the manifest (details below).
- Hosted Vercel preview and GitHub PR checks: passed (details below and in section 9).
- `git diff --check`: reported below.

### Gold-standard acceptance cases exercised by tests

- **H2617 — hesed**: BDB expanded senses, citations, and root relations;
  Psalm 23:6 returns explicit `not_attested` contextual status with no
  inferred meaning; transliteration alias search (`hesed`/`checed`).
- **H430 — elohim**: expanded BDB senses and plural morphology explanation;
  literal/source meanings stay distinct from contextual claims.
- **H1254 — bara**: expanded BDB entry; Genesis 1:1 Qal perfect 3ms plain
  morphology; Hebrew right-to-left rendering.
- **H4430 — Aramaic king**: source-recorded Aramaic entry preserved at Daniel
  2:4 word 5, separated from Hebrew H4428; Aramaic prefix token `ל` is an
  explicit `prefix_or_particle` with no fabricated Strong's entry.
- **G3056 — logos**: TBESG senses, citations, and John 1:1 nominative plain
  morphology; Greek diacritics preserved.
- **G26 — agape**: expanded TBESG entry and source-distinct senses.
- **G4151 — pneuma**: expanded TBESG entry and source-cited contextual lookup.
- **G1519 versus G1520**: distinct Greek Strong's entries and token mappings;
  John 1:3 word 10 resolves to G1520, never G1519; no heuristic or alignment
  candidate is used as a contextual sense.
- **H1723 — gloss-only**: entry with no expanded rows displays the explicit
  Strong's-gloss-only explanation; 31 Hebrew entries have this state.
- **Homographs, prefixes/particles, gaps**: homograph separation, prefix and
  particle tokens, edition gap John 7:53, no-equivalent mappings, ambiguous
  mappings, and unresolved-source behavior remain covered by LX2–LX5 tests.

### Docker and hosted results

- **Docker build and smoke (2026-12-27):** `docker build -t bhf-lx5-local .` completed with exit 0 (image 565,643,840 bytes; build context 139.66 MB). The image's `/app/.bhf-seed/lexicon.sqlite` is `359,792,640` bytes and has logical SHA-256 **`67b3b000bef50a0c687089dd1227c90c4978116b39d4b60006f28809c5029c77`**, matching the packaged manifest and host database exactly. The image contains the packaged archive with SHA-256 `fb387dfbedab0aa6d0fed997084fb5c10a3b1ef57df5c677d5d8f64e17a39d6c` (69,731,260 bytes), excludes the developer's local generated `lexicon.sqlite` (`local_db_in_image False`), passes `validate_lexicon --strict` (`14,197 entries, 14 sources`), and passes `smoke_lexicon` 2/2. Two initial build attempts failed because the host disk filled; the final build used the corrected official STEPBible filenames, the updated OSHB redistribution status, and the narrowed `.dockerignore`. No Docker build failure remains in the final artifacts.
- **Hosted Vercel preview (2026-12-27):** authenticated checks against the protected preview deployment for runtime commit `7563d77b` passed; see section 9 for the deployment and endpoint evidence. Deployment protection was not disabled.
- **GitHub PR checks for runtime commit `7563d77b` (2026-12-27/28):** all required checks passed: `validate` (2m2s), `validate-build-package` (35s), `WebKit Safari and PWA research tests` (2m11s), `Vercel` (deployment completed), and `gui` (`GUI tests`, 40m40s). `Vercel Preview Comments` also passed. A later remote GUI rerun had one intermittent Chrome WebDriver stale-element failure in the existing `tests/gui/test_canonical_browser.py` editor test (`Node with given id does not belong to the document`); that wait now reads `document.body.innerText` with `execute_script` instead of a stale `body.text` element, and the targeted test passed locally. This test-harness robustness fix does not change runtime behavior.

## 9. Hosted Vercel verification

Verified on 2026-12-27 against the protected Vercel preview deployment for the
LX5 runtime commit `7563d77b` on `feature/lexicon-v1-readiness`, using the
authenticated Vercel CLI (`mcscwizzy`, Vercel CLI 69.10.0) and `vercel curl`
automatic protection bypass. Deployment protection was **not** disabled.

- Deployment: `https://biblical-hermeneutics-framework-2cyh1cjpe-mcscwizzys-projects.vercel.app`
  (`dpl_DdpD9Ebsp9DeaZJajfyusukHDfv7`; project
  `biblical-hermeneutics-framework`, target `preview`, status Ready;
  `vercel inspect` confirmed Ready and `vercel list --json` matched
  `githubCommitSha` `7563d77b77700f1363819c7fac27bfacaa016b3c`).
- Hosted `GET /api/lexicon/entry?language=greek&strongs=G3056&book=John&chapter=1&verse=1`
  returned HTTP 200 with lemma λόγος, `expanded_depth.status = expanded`,
  `contextual_sense.status = attested`, sense `III`, and `uncertain = false`.
- Hosted `GET /api/lexicon/entry?language=hebrew&strongs=H2617` returned HTTP
  200 with lemma חֶסֶד, 2 expanded entries, 7 senses, six relation items,
  `semantic_domains.status = not_available` with zero items, and
  `contextual_sense.status = no_reference` when no verse was supplied.
- Hosted `GET /api/lexicon/entry?language=hebrew&strongs=H1723` returned HTTP
  200 with `expanded_depth.status = strongs_gloss_only` and the explicit
  Strong's-gloss-only notice.
- Hosted `GET /api/lexicon/entry?language=greek&strongs=G4151&book=John&chapter=3&verse=8`
  returned `contextual_sense.status = multiple_attested`, `uncertain = true`,
  two attested options, and the uncertainty note.
- Hosted `GET /api/lexicon/verse-tokens?book=Genesis&chapter=1&verse=1`
  returned HTTP 200 with `cache-control: public, max-age=300`, seven verified
  tokens (`H7225`, `H1254`, `H430`, `H853`, `H8064`, `H853`, `H776`), the LX4
  alignment object (`verified_edition_mappings: []` and the imported-translation
  versification assumption), plain-language morphology on H1254, and
  `contextual_sense.status = not_attested` for H1254. Hosted sentinel query
  parameters (`selected_text`, `translation_text`) were absent from the
  response. Hosted POST to the token endpoint returned HTTP 405. Hosted John
  7:53 returned `versification.status = edition_gap`, zero tokens, and the
  explicit no-equivalent notice.
- Hosted `GET /api/lexicon/search?q=H2617&language=hebrew` returned H2617
  חֶסֶד. Hosted `/` contained `style.css?v=20261227lx5final2`,
  `htmx-lite.js?v=20261227lx5final2`, and
  `lexicon-workspace.js?v=20261227lx5final2`; hosted `/static/style.css`
  imported `lexicon.css?v=20261227lx5final2`; hosted `/sw.js` contained
  `CACHE_VERSION = "v86"` and the `20261227lx5final2` precache entries.
- A docs-only report follow-up commit may follow this runtime commit; it does
  not change the verified runtime behavior.

## 10. Screenshots and visual inspection

Captured by Playwright Chromium on the local test server and committed under
`docs/screenshots/`:

- [Word Study expanded depth — desktop light](screenshots/lexicon-lx5-desktop-word-study.png)
- [Word Study expanded depth — desktop dark](screenshots/lexicon-lx5-desktop-word-study-dark.png)
- [Hebrew expanded Lexicon/Word Study — desktop light](screenshots/lexicon-lx5-desktop-hebrew-depth.png)
- [Word Study expanded depth — mobile dark](screenshots/lexicon-lx5-mobile-word-study-dark.png)

Visual inspection confirmed numbered senses, source attribution, contextual
status, root/domain/grammar sections, RTL Hebrew rendering, Greek diacritics,
and mobile progressive disclosure without content overflow. On narrow mobile,
the existing floating close control sits near the grammar area; it did not
cover required content in the inspected screenshot, but it is a small layout
collision to watch in future UI work.

## 11. Known limitations

- Semantic domains are intentionally empty (0 rows): no license-cleared
  semantic-domain dataset exists, and domains are not inferred.
- Contextual senses require an explicit citation in an accepted source; many
  senses have no citation. `not_attested` means no source citation at that
  reference, not that the word has no meaning there.
- Citations are stored at the source's reference granularity. Several source
  senses can cite the same verse for one Strong's number, so the UI reports
  multiple attested options with explicit uncertainty instead of choosing one.
- 31 Hebrew entries have only a Strong's gloss; expanded source definitions,
  root links, or contextual citations are unavailable for them.
- Greek entries have no root/related-lemma rows because TBESG does not supply
  the BDB/LexicalIndex word-group structure; Greek depth is definitions, senses,
  and citations.
- BDB is an older scholarly lexicon; its English wording, transliteration, and
  abbreviations are shown as source text and may be archaic. Sources are not
  flattened into modern editorial definitions.
- No CKL research links appear yet because current reviewed CKL word-study
  records lack explicit populated Strong's/lemma fields. This is deliberate
  rather than an inferred relationship.
- Entry/Word Study warm latency (p95 up to about 613 ms in the measured
  scenario) and cold-start extraction (about 3.5 s) are measured costs, not
  optimized in LX5. Vercel `/tmp` needs about 350 MiB for the expanded file.
- LX4 heuristic alignment remains heuristic; LX5 contextual senses do not use
  those candidates. Root links carry an explicit non-determinism guardrail.
- Hosted deployment protection remains enabled; hosted verification uses the
  authenticated Vercel CLI and does not disable protection.

## 12. Recommended LX6 scope

1. Add semantic domains only from a source with cleared redistribution terms
   (for example explicitly cleared SDBH/MARBLE fields), with field-level
   provenance; otherwise keep the empty-domain explanation.
2. Improve contextual precision with token-position citations where an
   accepted source provides them, while retaining verse-level uncertainty
   handling.
3. Tune bounded depth queries and indexes to bring entry/Word Study p95 below
   300 ms, and reduce cold-start extraction latency without duplicating the
   database.
4. Add reviewed CKL word-study links only after reviewed records contain
   explicit Strong's/lemma references, with strict deterministic matching and
   no inferred relationships.
5. Extend offline/PWA lexical depth and evaluation of source coverage for the
   31 gloss-only Hebrew entries and Greek lexical relationships if a cleared
   source is found.
6. Continue translation-independent operation and privacy guarantees; do not
   add LLM-generated definitions or import permission-restricted fields.

## 13. Acceptance checklist

- [x] Preserve LX2, LX3, and LX4 functionality and tests.
- [x] Evaluate candidate sources and record accepted/excluded decisions.
- [x] Exclude STEPBible permission-restricted and MACULA/MARBLE/SDBH
  permission fields; no BDAG/HALOT/TWOT/NIDNTT imports.
- [x] Add expanded entries, numbered senses, citations, root/related-lemma
  relations, semantic-domain table with explicit zero-row state, morphology
  explanations, and contextual lookup with uncertainty labels.
- [x] Keep source definitions distinct; preserve Hebrew/Aramaic/Greek identity,
  diacritics, homographs, and Strong's distinctions.
- [x] Add progressive-disclosure Lexicon/Word Study UI, RTL/Aramaic and Greek
  diacritic checks, desktop/mobile screenshots, and visual inspection.
- [x] Maintain translation independence/privacy and LX4 alignment behavior.
- [x] Update schema/manifest/logical hash/license notices/architecture docs.
- [x] Measure dataset size, Vercel temp storage, cold start, warm search, entry
  lookup, and Word Study latency.
- [x] Gold-standard fixtures and LX2–LX5 regression, frontend, Playwright,
  WebKit, Selenium GUI, strict validation, CKL integrity, framework validation.
- [x] Docker build/smoke and logical-hash verification (matching manifest).
- [x] Hosted Vercel preview and GitHub PR check results: all passed (section 8/9).
- [x] Create `docs/lexicon-v1-lx5-report.md` and update source/architecture
  documentation.
- [x] Commit LX5 changes to `feature/lexicon-v1-readiness` and update PR #131
  without merging or beginning LX6.
