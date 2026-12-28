# LX1: Lexicon architecture and 1.0 readiness audit

> **Implementation status update (2026-12-28):** LX2–LX7 are implemented on
> `feature/lexicon-v1-readiness` (PR #131, `preview` target). The historical
> audit findings below are retained as the baseline. LX6 coverage, offline
> pack size, performance, deployment, and regression evidence are in
> [`lexicon-v1-lx6-report.md`](lexicon-v1-lx6-report.md). The LX7 interactive
> interlinear Word Study, alignment guardrails, offline compatibility,
> performance, screenshots, regression evidence, and outstanding acceptance
> items are in [`lexicon-v1-lx7-report.md`](lexicon-v1-lx7-report.md).
> **AC-O2 remains BLOCKED** pending the owner's manual screen-reader and 200%
> browser-zoom checklist in the LX7 report. LX7 does not merge PR #131 or
> promote to `master`.

**Status:** discovery and architectural assessment only. This change adds
documentation and does not modify runtime behavior, import datasets, remove
legacy code, or change CKL records.

**Branch:** `feature/lexicon-v1-readiness` (from `preview`, base commit
`68ffaa5d`).

**Measured:** 2026-12-25 against the local runtime databases and the packaged
`framework/lexical/database/lexicon.sqlite.gz`.

## 1. Executive summary

The lexical runtime has a sound deterministic core, but it is not yet
1.0-ready as a Word Study experience. The main measured findings are below.

- **One database is duplicated and not reproducible from its metadata.** The
  runtime database at `.bhf/lexicon.sqlite`, `.bhf-data/lexicon.sqlite`, and
  the committed `framework/lexical/database/lexicon.sqlite.gz` have the same
  shape and counts. The committed archive expands to 162,750,464 bytes. Both
  dictionary rows record `revision = unspecified` even though `Dockerfile`
  pins their revisions; the standalone source table lacks `content_hash` and
  `redistribution_status`.
- **The entry layer is Strong's glosses only.** There are 14,197 entries
  (Hebrew 8,674, Greek 5,523, Aramaic 0). Root, morphology, and semantic
  domain are empty for every entry. Usage notes exist for 161 entries. Greek
  `part_of_speech` is empty for all 5,523 Greek entries. The standalone
  database has no `lexical_senses`, `lexical_relations`, or populated
  `word_forms` (0 rows).
- **Greek token Strong's numbers are absent.** All 137,554 Greek tokens have
  `strongs_number = NULL`. Resolution is by lemma only: 135,702 tokens
  resolve; 1,852 tokens (484 lemmas) do not. Shared lemma forms create silent
  wrong-entry errors; for example, John 1:3 `ἕν` ("one") resolves to `G1519`
  (the preposition "into") ahead of `G1520`.
- **Hebrew prefix tokens are hidden from validation.** 5,977 Hebrew tokens
  have no Strong's number (mostly `l`, `b`, `m` prefixes). Their
  `normalized_lemma` is the empty string, so the validator counts only 1,852
  unresolved lemma-only tokens and hides these 5,977. Total tokens without a
  resolved entry: **7,829 of 444,339 (1.76%)**.
- **Aramaic is mislabelled and unsupported.** 4,948 Aramaic tokens (Daniel
  3,702; Ezra 1,229; Jeremiah 15; Genesis 2) are stored as
  `language = 'hebrew'` with Aramaic morphology codes. There are no Aramaic
  entries, and `lookup_question` excludes Aramaic. Of these tokens, 97 have
  no Strong's number and 602 have undecoded morphology.
- **Morphology decoding stops at 84.4% for Hebrew.** Hebrew POS decodes for
  258,961 of 306,785 tokens (84.4%); 47,824 (15.6%) are unknown, mostly
  suffix or slash-segment codes such as `HVqv2ms/Sp1cs` and `HR/Sp3ms`.
  Greek morphology decodes for all 137,554 tokens (validator count), but
  Aramaic codes are decoded with the Hebrew decoder.
- **Versification does not line up with bundled translations.** Against the
  bundled KJV (31,103 verses), 166 KJV references are missing from tokens and
  203 token references have no KJV match. 142 chapters have a different
  maximum verse number: 62 Psalms chapters (66 extra token verses from
  superscriptions) and 80 non-Psalm chapters. Joel has 4 token chapters vs 3
  in KJV; Malachi has 3 vs 4; Psalm 51 token verse 3 is English verse 1.
- **Word Study is effectively undiscoverable in the current UI.** There is no
  Ask tab or answer panel; the Lexicon workspace pane is a placeholder. The
  reader action strip has Explore, Note, and Highlight only. The Study
  Companion passage actions have Note, Highlight, Save Passage, and Compare
  Translations. Recommended resources, including `word_study`, are rendered
  only in the Explore catalogue and are then overwritten by the Explore
  subject list. The "Explore the language" discovery action requires a
  `language` evidence category that current CKL evidence does not produce.
  The GUI test opens Word Study programmatically with
  `openResource('word_study')`, which hides the missing user entry point.
- **There is no alignment layer and no search or concordance.** Selecting an
  English word sends only `surface_form`; the server compares it with original
  lemma/surface/transliteration and returns an ambiguous list of every token
  in the verse (17 choices for "Word" in John 1:1). No alignment data exists
  in any database. No API or UI exists for search by lemma, transliteration,
  or Strong's, or for concordance navigation.
- **CKL word studies are separate and unlinked.** The CKL database has 0 rows
  in its lexical tables and 50 `word_study` objects, all `in_review` /
  `complete` with empty `hebrew_words`, `greek_words`, and `keywords`; none
  have evidence items or claims. Word Study results do not link to them.
- **Offline has no lexical support.** The offline boundary list and client
  stores do not include lexicon or Word Study, and `POST /api/study/actions`
  is not cached. Device-local translations remain in IndexedDB and are not
  uploaded, which must stay true for alignment.
- **Licensing metadata is incomplete or inconsistent.** The database records
  generic `CC BY-SA` for both Open Scriptures dictionaries while upstream
  licensing pages describe public-domain underlying texts (Strong's, BDB)
  with different attribution terms; `LD` pins exist in Docker but are not
  recorded. Several verified CC BY 4.0 candidates can add depth (OSHB
  `VerseMap`, STEPBible, MACULA core fields), subject to per-file license
  checks at pinned revisions.

The recommended direction is a single canonical runtime (the standalone
`framework/lexical/` engine and its SQLite schema), repaired data and
provenance in LX2, search and discoverability in LX3, client-side
translation-independent alignment in LX4, verified lexical depth in LX5, and
offline/accessibility/1.0 readiness in LX6.

## 2. Method

All measurements were taken from the real local artifacts:

- `.bhf/lexicon.sqlite` (read-only SQLite inspection), schema
  `user_version = 2`; `.bhf-data/lexicon.sqlite` and the expanded
  `framework/lexical/database/lexicon.sqlite.gz` match its counts and schema.
- `.bhf/ckl.sqlite` for CKL lexical tables and evidence/word-study counts.
- `framework/canonical_library/objects/word_studies/*.json` for curated
  word-study records.
- Bundled KJV and ASV translation loading via
  `bhf_agent.translation_storage.load_legacy_kjv_bible()` for reference
  comparison.
- Runtime probes through `bhf_agent.lexicon.service.WordStudyService`.
- Code trace through the runtime, frontend, packaging, and test files listed
  in sections 3 and 5.
- `validation`: `framework.lexical.tools.validate_lexicon` and
  `smoke_lexicon`.
- Tests: `.venv/bin/python -m pytest -q tests/test_lexical_engine.py
  tests/test_study_actions.py` → **46 passed, 1 skipped, 1 warning, 10
  subtests passed**. The skipped test is
  `test_generated_runtime_database_has_expected_corpus_shape_when_present`
  because `framework/lexical/database/lexicon.sqlite` (uncompressed) is not
  present on this checkout; only the `.gz` archive is committed.
- Licensing checks: web search against the repositories and license files
  named in section 8. Per-file verification against the upstream LICENSE at
  a pinned revision is still required before any import.

No documentation estimates were used as measurements.

## 3. Architecture trace

### 3.1 Active runtime path

| Layer | Location | Role | Status |
| --- | --- | --- | --- |
| Lexical engine | `framework/lexical/` (`service.py`, `repository.py`, `models.py`, `api.py`, `importers/`, `tools/`) | Standalone SQLite schema, native Open Scriptures XML/OSIS and MorphGNT importers, validation, smoke checks | Active canonical runtime |
| Shared normalization and morphology | `framework/canonical_library/lexicon_normalization.py`, `lexicon_morphology.py` | Normalization and morphology decoding | Imported by active runtime, even though located in the legacy package |
| Database artifact | `framework/lexical/database/lexicon.sqlite.gz` → decompressed to `.bhf-data/lexicon.sqlite` or `BHF_LEXICAL_DATABASE_PATH` | Runtime lexical data | Committed archive (39.9 MB gz; 162,750,464 bytes uncompressed) |
| Application adapter | `bhf_agent/lexicon/` (`service.py`, `repository.py`, `models.py`, `normalization.py`) | `WordStudyService`, token selection, ambiguity, prompt context; can also read legacy CKL tables if their database is passed | Active; duplicate dataclasses and a legacy-schema branch remain |
| Study action routing | `bhf_agent/study_actions.py`, `bhf_agent/runner.py`, `bhf_web/routes/study.py` | `/api/study/actions` with `word_study`; `LexicalLookupService`; direct `/api/lexicon/diagnostics` | Active; no search or concordance route |
| Reader and companion frontend | `bhf_web/templates/index.html`, `bhf_web/static/htmx-lite.js`, `study-companion.js`, `resource-router.js`, `study-recommendations.js`, `companion-discoveries.js` | Word Study rendering, ambiguity token picker, resource routing | Token picker exists; user entry points are missing (section 5) |
| Legacy/model word list | `bhf_agent/data/lexical_terms.json`, `bhf_agent/knowledge.py` | Four curated starter entries (`ruach`, `pneuma`, `nephesh`, `qol`) used by the non-deterministic ask path | Not a Word Study source; should not feed deterministic Word Study |

### 3.2 Overlapping and legacy implementations

Five separate lexical areas exist today:

1. `framework/lexical/` — the active standalone engine. It is the only code
   that builds and reads the populated runtime database.
2. `framework/canonical_library/lexicon_*.py` (`lexicon_importer.py`,
   `lexicon_repository.py`, `lexicon_source_importer.py`,
   `lexicon_onboarding.py`, `lexicon_models.py`, plus shared normalization and
   morphology) — a second CKL-schema lexical layer. The CKL schema contains
   `lexicon_entries`, `lexicon_senses`, `lexicon_relations`,
   `lexicon_sources`, `word_forms`, and `verse_words`, but all are empty in
   `.bhf/ckl.sqlite`. The CLI tools `tools/import_lexicons.py`,
   `tools/lexicon_onboard.py`, and `tools/lexicon_smoke.py` still target
   `.bhf/ckl.sqlite`. Only `lexicon_morphology.py` and
   `lexicon_normalization.py` are actively imported.
3. `bhf_agent/lexicon/` — the active adapter, but it duplicates model types
   and contains a legacy-schema reader branch for CKL tables. Its
   `lookup_surface_form` path delegates to backend transliteration lookup, and
   its `lookup_by_strongs` derives language from the Strong's prefix (`H` →
   Hebrew only), which cannot work for Aramaic entries that also use `H`.
4. `bhf_agent/data/lexical_terms.json` + `bhf_agent/knowledge.py` — four
   curated starter entries used by the non-deterministic ask path. This is not
   sourced from the lexical database and is not used by deterministic Word
   Study.
5. CKL `word_study` objects — 50 curated research records under
   `framework/canonical_library/objects/word_studies/`. They are separate
   scholarly records, not dictionary data. They are visible in the Context
   canonical search (`type=word_study`) but none has `hebrew_words`,
   `greek_words`, or `keywords` populated, none has evidence items or claims,
   and all are `review_status: in_review`, `content_status: complete`.

**Assessment:** the overlap is mostly legacy, not necessary. The standalone
engine and database are the active path; the CKL lexical tables and importers
are unused for runtime data. Normalization and morphology are genuinely shared
and must be retained. Consolidation should happen in LX2/LX3 without removing
compatibility in LX1: make `framework/lexical/` the single schema and runtime
owner, have the adapter delegate to it, retire duplicate models through
re-exports, and keep the 50 CKL word-study objects as linked curated research
(not lexical entries). Do not change CKL content as a side effect.

### 3.3 Build, packaging, and deployment paths

- **Docker (`Dockerfile`)**: pins four revisions via ARGs — HebrewLexicon
  `21c9add13bc727d3a951361778e97e3ff7afd1ce`, strongs
  `0acd2f251c2d35ff8db2dece4e0593979d3ac223`, OSHB
  `3d15126fb1ef74867fc1434be1942e837932691f`, MorphGNT SBLGNT
  `aaed91e57c8e4a8dc9a2383e129ca5e75fe6393d`. It clones the sources, runs
  `build_lexicon_database`, imports OSHB and MorphGNT tokens, validates, runs
  the smoke test, and removes the source checkouts. The OSHB and MorphGNT token
  imports pass `--revision`; the dictionary build (`Dockerfile` lines 50–54)
  does not pass revision or license arguments, so both dictionary source rows
  record `revision = unspecified`.
- **Container start (`scripts/docker-entrypoint.sh`)**: copies the seed from
  `/app/.bhf-seed/lexicon.sqlite` to `/app/.bhf-data/lexicon.sqlite`; Compose
  defaults `BHF_LEXICAL_SEED_POLICY=refresh`.
- **Local runtime (`bhf_agent/lexicon/service.py`)**:
  `BHF_LEXICAL_DATABASE_PATH`, then repository path, then the packaged `.gz`
  (expanded to `BHF_DATA_DIR` or `.bhf-data`), then
  `RUNTIME_DATA_PATHS.data_dir / "lexicon.sqlite"`. `framework/lexical/service.py`
  documents the same materialization for Vercel's writable `/tmp`.
- **Committed artifact**: `framework/lexical/database/lexicon.sqlite.gz` is
  tracked in Git (SHA-256
  `76c393b666aa292f245b728cd04f5d0cde668556b21046405e6ccff6250ea0ff`), and
  `pyproject.toml` package data includes `database/*.sqlite.gz`. This
  contradicts the current statements in `docs/compile-lexicon.md` and
  `docs/lexicon-architecture.md` that the generated runtime database is not
  committed.
- **Vercel (`vercel.json`)**: `functions["bhf_web/app.py"].includeFiles`
  explicitly lists `framework/canonical_library/**`, the Tyndale database, and
  Naked Bible data, but **not** `framework/lexical/**` or
  `framework/lexical/database/lexicon.sqlite.gz`. The packaging test asserts
  the `.gz` is not excluded by `.vercelignore`, but no deployment test asserts
  the file is included in the function bundle. Hosted Word Study must be
  verified on a preview deployment in LX2 before relying on it.
- **Documentation drift**: `docs/compile-lexicon.md` expects 13,938 entries
  (8,435 Hebrew + 5,503 Greek); measured is 14,197 (8,674 + 5,523).
  `docs/lexicon-architecture.md` lists a browser token picker as "not yet
  implemented", but `htmx-lite.js` implements the ambiguity choice list; it
  also describes `lexicon_senses` and `lexicon_relations` as if they belong to
  the standalone runtime, while only the empty CKL schema has them. The
  "runtime path" in `docs/word-study.md` and `docs/compile-lexicon.md` is
  `framework/lexical/database/lexicon.sqlite`, while local web runtime
  normally materializes the committed `.gz` into `.bhf-data/lexicon.sqlite`.

## 4. Database coverage audit

### 4.1 Snapshot shape

- Schema `user_version = 2`; tables: `lexical_sources`, `lexical_entries`,
  `word_forms`, `verse_words`. No `lexical_senses` or `lexical_relations`.
- `lexical_entries`: **14,197**. Hebrew **8,674** (`H1`–`H8674`, complete
  range), Greek **5,523** (`G1`–`G5624`, 101 gaps), Aramaic **0**.
- `verse_words`: **444,339** tokens across **66 books**, **31,140 distinct
  verses**; no duplicate `(book, chapter, verse, word_position)` rows.
- `word_forms`: **0 rows**.
- `lexical_sources`: **4 rows**.
- `validate_database(..., strict=True)` passes; smoke checks pass 2/2
  (`λόγος / G3056`, `חֶסֶד / H2617`). Passing validation does not mean the
  gaps below are absent (see 4.8).

### 4.2 Entry field completeness

| Field | Missing / empty | Measured detail |
| --- | --- | --- |
| `strongs_number`, `lemma`, `transliteration`, `pronunciation`, `short_definition`, `definition` | 0 | Populated for all 14,197 entries |
| `root` | 14,197 (100%) | No root data |
| `morphology` (entry level) | 14,197 (100%) | No entry-level morphology |
| `semantic_domain` | 14,197 (100%) | No semantic domains or senses |
| `usage_notes` | 14,036 (98.9%) | 161 populated, mostly correction notes |
| `part_of_speech` (Greek) | 5,523 of 5,523 (100%) | Hebrew has POS values (for example `n-m`); Greek has none |
| `short_definition` vs `definition` | 10,016 identical (70.6%) | 4,181 shortened (29.5%) |

Entry text is Strong's/KJV-style gloss and definition only. Example `H2617`:
"kindness; by implication (towards God) piety; rarely (by opposition)
reproof, or (subject.) beauty". There is no contextual sense list, semantic
range, root discussion, or lexical relation data in the standalone database.

### 4.3 Duplicates, homonyms, and conflicting entries

- **Strong's duplicates:** 0; all 14,197 Strong's identifiers are distinct.
- **Duplicate definition groups:** 368 groups; for example `H4428` (Hebrew
  king) and `H4430` (Aramaic king) both have the gloss "a king".
- **Shared normalized lemma groups:** 1,486 groups where multiple entries
  share language + normalized lemma. Most are genuine homographs, for example
  Greek `εἰς` → `G1519` (preposition "into") and `G1520` (numeral "one";
  lemma `εἷς`), `οὐ` → `G3756`/`G3757`, `τίς` → `G5100`/`G5101`, `καρπός`
  and `στέφανος` also occur.
- **Ambiguous Greek lemma lookups:** 6,146 Greek tokens across 26 lemmas
  normalize to more than one entry. Because Greek tokens carry no stored
  Strong's number, `WordStudyService` resolves them by lemma and orders
  entries by database order. Measured consequences:
  - John 1:3 position 10 `ἕν` ("one") returns `strongs_number = G1519`
    (preposition) and entries `[G1519, G1520]` — the wrong lexeme is primary.
  - John 1:7 position 3 `εἰς` returns entries `[G1519, G1520]`.
  - The stored lemma for the numeral tokens is `εἰς`, so "occurrences by
    exact lemma" for `G1519` matches 2,096 tokens mixing preposition and
    numeral uses.
- **Hebrew homograph entries are also returned together even when the token
  has an explicit Strong's number:** Psalm 51:3 position 1 `חָנֵּנִי`
  (`H2603`) returns `[H2603, H2604, H2605]`; Daniel 2:4 position 5 (`H4430`)
  returns `[H4430, H4427, H4428, H4429, H4431, H4432]`. The requested
  Strong's entry is first, but the entry list mixes unrelated lexemes sharing
  the consonantal form. The interface needs a primary-entry rule and a clear
  "other entries with the same normalized lemma" presentation.

### 4.4 Original-language verse-token coverage

| Language | Tokens | Share | Stored Strong's | Resolved entry | Unresolved |
| --- | ---: | ---: | ---: | ---: | ---: |
| Hebrew (`language='hebrew'`) | 306,785 | 69.0% | 300,808 | 300,808 (includes 4,851 Aramaic tokens with Strong's numbers that resolve to Hebrew-range entries; see below) | 5,977 |
| Greek (`language='greek'`) | 137,554 | 31.0% | 0 (100% NULL) | 135,702 | 1,852 |
| Aramaic (`language='aramaic'`) | 0 | — | — | — | — |
| **Total** | **444,339** | **100%** | **300,808 (67.7%)** | **436,510 (98.24%)** | **7,829 (1.76%)** |

- **Hebrew unresolved:** 5,977 tokens (1.9% of Hebrew tokens) have
  `strongs_number = NULL`. Their `lemma` values are prefix/particle artifacts:
  `l` (4,413), `b` (1,362), `m` (92), `c/l` (74), `c/b` (16), `k` (9), `c/m`
  (6), `s/l` (2), `i` (1), `i/l` (1), `m/l` (1). Normalization strips these
  non-Hebrew strings to an empty `normalized_lemma`, so the validator's
  lemma-only count misses them. An example is 1 Chronicles 2:3 position 8
  `ל֔/וֹ` (`lemma = l`): Word Study returns `unavailable` with the message
  "Original-language token was found, but no lexicon entry resolved for l at
  1 Chronicles 2:3."
- **Greek unresolved:** 1,852 tokens across 484 distinct lemmas. Largest
  examples: `οἶδα` (296 tokens), `φοβέομαι` (95), `Μωϋσῆς` (79), `Δαυίδ`
  (59), `λοιπός` (55), `δείκνυμι` (33), `ἐλεάω` (32), `ἐπικαλέω` (30),
  `Μαριάμ` (26), `πίμπλημι` (24). These are MorphGNT lemma conventions
  (for example `οἶδα` corresponds to `G1492` `εἴδω`) that the dictionary
  entry's lemma normalization does not match. A probe at Matthew 6:8 position
  5 returns `unavailable`: "Original-language token was found, but no lexicon
  entry resolved for οἶδα at Matthew 6:8."
- **Transliteration:** 7,829 tokens have no transliteration as a direct
  consequence of the same unresolved set. Transliteration search also uses an
  ASCII scheme: `lookup_word(language="hebrew", transliteration="hesed")`
  returns `None`, while `checed` (from entry transliteration `cheçed`) finds
  `H2617`.
- **Aramaic inside the Hebrew counts:** 4,948 tokens carry Aramaic
  morphology codes (`A...`) but are stored with `language = 'hebrew'` by the
  OSHB importer: Daniel 3,702; Ezra 1,229; Jeremiah 15 (Jeremiah 10:11);
  Genesis 2 (Genesis 31:47). Of these, 97 have no Strong's number (mostly
  prefix tokens such as Daniel 2:9 position 23 `לִ֔/י`, `lemma = l`, which
  returns `unavailable`) and 602 have undecoded morphology. All 4,948 tokens
  are covered by Hebrew Strong's entries because the Hebrew dictionary range
  contains the Aramaic Strong's numbers (for example `H4430`, `H8140`).

### 4.5 Morphology

- **Hebrew (306,785 tokens):** POS decodes for 258,961 (84.4%); 47,824
  (15.6%) are unknown. The unknown set is dominated by slash-separated codes
  where the decoder splits on `/` and sees segments such as `Sp3ms`
  (`HR/Sp3ms`) or `Sp1cs` (`HVqv2ms/Sp1cs`, Psalm 51:3 position 1).
- **Greek (137,554 tokens):** the validator reports 100% decoded, 0 unknown.
  Codes include full POS, case, number, gender, tense, voice, and mood fields.
- **Aramaic (4,948 tokens, labelled Hebrew):** Aramaic codes are sent through
  the Hebrew decoder. Examples: Daniel 2:4 position 5 `ANcmsd/Td` decodes as
  `part_of_speech = "article"` instead of a noun; Daniel 7:1 position 1
  `AR/Ncfsc` decodes as noun feminine singular construct, but the language is
  reported as Hebrew.
- **Lookup guard:** `lookup_question` in `bhf_agent/lexicon/service.py`
  accepts only `hebrew` and `greek`, so Aramaic cannot be queried even if
  entries are added later. `framework/lexical/service.py` accepts `aramaic`,
  but no entries or tokens use it.

### 4.6 Versification

The token layer comes from OSHB (Hebrew chapter/verse numbering) and MorphGNT
(Greek New Testament); bundled KJV and ASV both normalize to 31,103 verses.
The token set has 31,140 verses.

- 166 KJV references have no token verse; 203 token verses have no KJV match.
- 142 chapters have a different maximum verse number: **62 Psalms chapters**
  with 66 extra token verses in total, and **80 non-Psalm chapters**.
- Concrete mismatches measured:
  - **Joel**: tokens have 4 chapters, KJV has 3. English Joel 2:28 lookup is
    `unavailable`; token Joel 3:1 (18 tokens) contains the Hebrew 2:28 text.
  - **Malachi**: tokens have 3 chapters, KJV has 4. English Malachi 4:1 is
    `unavailable`; token Malachi 3:19 (26 tokens) contains the English 4:1
    text.
  - **Psalms**: superscriptions are counted as verses. Psalm 51 has 21 token
    verses vs 19 in KJV; token Psalm 51:1 is the superscription
    (`נָצַח מִזְמוֹר דָּוִד`); token Psalm 51:3 position 1 `חָנֵּנִי`
    corresponds to KJV Psalm 51:1 "Have mercy upon me".
  - Other chapter boundaries differ as well (for example Genesis 31/32,
    Exodus 7/8, Leviticus 5/6, Numbers 16/17, 1 Kings 4/5, 1 Chronicles 5/6,
    1 Samuel 21/23/24).
- OSHB provides `wlc/VerseMap.xml` (CC BY 4.0 per upstream `morphhb`
  documentation) for Hebrew↔English verse mapping; the importer does not
  import it. There is no verse-mapping table in the runtime database, and
  `selectedWord` from the reader carries only the English surface form.

### 4.7 Provenance and licensing metadata

| Source row | Entries/tokens | Recorded license | Recorded revision | Recorded attribution |
| --- | --- | --- | --- | --- |
| `Open Scriptures Hebrew Lexicon` | 8,674 entries | `CC BY-SA` | `unspecified` | Open Scriptures Hebrew Bible Project |
| `Open Scriptures Greek Lexicon` | 5,523 entries | `CC BY-SA` | `unspecified` | Open Scriptures Project |
| `OSHB` | 306,785 tokens | `CC BY 4.0` | `3d15126fb1ef74867fc1434be1942e837932691f` | Open Scriptures Hebrew Bible Project |
| `MorphGNT SBLGNT` | 137,554 tokens | `Morphology CC BY-SA 3.0; SBLGNT text subject to SBLGNT EULA` | `aaed91e57c8e4a8dc9a2383e129ca5e75fe6393d` | Tauber, J. K., ed. (2017) MorphGNT: SBLGNT Edition |

- The standalone `lexical_sources` table has no `redistribution_status` and no
  `content_hash` (the legacy CKL schema includes them).
- Default dictionary importers hardcode `license = "CC BY-SA"` and
  `revision = "unspecified"`; `build_lexicon_database` has no revision/license
  CLI arguments, so Docker-pinned dictionary revisions are not recorded.
- Upstream licensing pages differ from the stored generic string: the Open
  Scriptures HebrewLexicon repository describes its files under CC BY 4.0 with
  public-domain BDB/Strong's content, while the `strongs` repository is
  described in some project metadata as CC-BY-SA. The license text, attribution
  wording, and redistribution status for each pinned revision must be checked
  and recorded (section 8).
- `MorphGNT SBLGNT` combines CC BY-SA 3.0 morphology with SBLGNT text terms;
  preserve both attributions and verify current SBLGNT terms before expanding
  use.
- There is no recorded `content_hash` linking a build to a database file, and
  no recorded mapping from Docker ARG to output. Reproducible-build digestion
  cannot be verified from the database alone.
- The committed `.gz` (39.9 MB; expands to 162,750,464 bytes) is generated data
  in Git. Repository guidance says generated databases should not be added to
  Git; this archive is already tracked and referenced by tests and packaging.

### 4.8 Validation and test blind spots

- The validator counts 1,852 unresolved lemma-only tokens but does not count
  the 5,977 Hebrew prefix tokens because their `normalized_lemma` is empty;
  strict validation still passes.
- No test asserts that Greek tokens have a stored Strong's number or that
  lemma-ambiguous tokens resolve to the correct entry.
- No test checks Aramaic tokens or `language = 'aramaic'`.
- No test checks that a KJV/ASV reference maps to a token verse, so the
  166 missing references and 142 mismatched chapters go unnoticed.
- The runtime-database shape test skips when the uncompressed
  `framework/lexical/database/lexicon.sqlite` is absent, so the committed
  `.gz` path is not exercised by that test.
- The only GUI coverage for Word Study calls `openResource('word_study')`
  programmatically rather than using a visible user control.

### 4.9 Per-book token coverage

Measured `verse_words` tokens and tokens with no resolved lexical entry
(Strong's missing or lemma-only mismatch), by book order:

| Book | Tokens | Unresolved | Book | Tokens | Unresolved |
| --- | ---: | ---: | --- | ---: | ---: |
| Genesis | 20,629 | 470 | Isaiah | 16,988 | 316 |
| Exodus | 16,726 | 294 | Jeremiah | 21,976 | 396 |
| Leviticus | 11,955 | 246 | Lamentations | 1,564 | 40 |
| Numbers | 16,422 | 287 | Ezekiel | 18,866 | 380 |
| Deuteronomy | 14,320 | 450 | Daniel | 6,035 | 121 |
| Joshua | 10,083 | 203 | Hosea | 2,386 | 86 |
| Judges | 9,905 | 257 | Joel | 958 | 11 |
| Ruth | 1,306 | 57 | Amos | 2,045 | 26 |
| 1 Samuel | 13,335 | 287 | Obadiah | 292 | 7 |
| 2 Samuel | 11,130 | 223 | Jonah | 688 | 20 |
| 1 Kings | 13,186 | 226 | Micah | 1,400 | 23 |
| 2 Kings | 12,354 | 159 | Nahum | 562 | 7 |
| 1 Chronicles | 10,790 | 119 | Habakkuk | 672 | 14 |
| 2 Chronicles | 13,354 | 195 | Zephaniah | 769 | 4 |
| Ezra | 3,791 | 44 | Haggai | 601 | 8 |
| Nehemiah | 5,336 | 104 | Zechariah | 3,134 | 47 |
| Esther | 3,057 | 53 | Malachi | 876 | 20 |
| Job | 8,399 | 175 | Matthew | 18,329 | 219 |
| Psalms | 19,657 | 425 | Mark | 11,286 | 176 |
| Proverbs | 6,984 | 85 | Luke | 19,446 | 286 |
| Ecclesiastes | 2,999 | 50 | John | 15,438 | 169 |
| Song of Songs | 1,255 | 42 | Acts | 18,412 | 271 |
| Romans | 7,055 | 86 | 1 Corinthians | 6,812 | 86 |
| 2 Corinthians | 4,473 | 68 | Galatians | 2,226 | 17 |
| Ephesians | 2,416 | 33 | Philippians | 1,626 | 21 |
| Colossians | 1,580 | 18 | 1 Thessalonians | 1,473 | 30 |
| 2 Thessalonians | 820 | 12 | 1 Timothy | 1,591 | 29 |
| 2 Timothy | 1,235 | 24 | Titus | 659 | 9 |
| Philemon | 334 | 4 | Hebrews | 4,935 | 72 |
| James | 1,739 | 29 | 1 Peter | 1,678 | 22 |
| 2 Peter | 1,098 | 19 | 1 John | 2,137 | 17 |
| 2 John | 245 | 0 | 3 John | 219 | 3 |
| Jude | 459 | 8 | Revelation | 9,833 | 124 |

## 5. Discoverability and current Word Study behavior

### 5.1 Visible UI inventory

- **Workspace tabs:** Study Notes, Lexicon, Context, Notes, Highlights, Saved,
  Recent passages, Maps. There is no Ask tab, and `index.html` has no
  `#answer-panel`, `.ask-form`, or `#status-panel`, although `htmx-lite.js`
  still calls `activateWorkspaceTab("ask")` and `insertSelectedTextIntoAskQuestion`
  in legacy code paths.
- **Lexicon tab (`#workspace-pane-lexicon` / `#lexicon-panel`):** displays only
  the static sentence "Use Word Study on a verse word to open its lexicon
  meanings here." There is no search box, Strong's/lemma/transliteration
  lookup, picker, or button. Without an already-open Word Study result, it is
  a dead end.
- **Reader action strip (`.passage-action-strip`):** Explore, Note, Highlight
  only (`data-passage-action="explore|note|highlight"`). No Word Study action.
- **Study Companion passage actions:** Note, Highlight, Save Passage (disabled
  until a selection exists), Compare Translations. No Word Study action.
- **Study Companion research catalogue:** seven subject rows (Biblical
  Narrative; Archaeology & Ancient History; Biblical Geography; Divine Council
  & Cosmic Geography; Themes & Biblical Connections; People, Events &
  Relationships; Language & Text) and collection rows (Research Library,
  Archaeology, Biblical Geography, Tyndale Study Notes, Naked Bible). These are
  rendered in the Explore catalogue and replace the `data-companion-recommended`
  and `data-companion-deeper` lists; `word_study` is not one of the rows.
  `resource-router.js` `renderResearchSources` also omits Word Study.
- **Discovery action:** `companion-discoveries.js` has an `explore_language`
  action that calls `openResource("word_study")`. Presentation code emits it
  only when a passage evidence item has category `language`. The CKL database
  has 0 evidence items for `word_study` objects, and its recorded evidence
  types contain no `language` category (1,408 evidence items in the current
  database: literary-convention 387, worldview-concept 286, cultural-practice
  212, institution 123, geography-environment 109, historical-event 81,
  ancient-text 36, material-culture 32, person 32, people-group 24,
  historical-period 22, archaeological-site 18, inscription 17, manuscript 15,
  artifact 6, primary-source 6, other 2).
- **Recommendation engine:** `study-recommendations.js` includes `word_study`
  in `RESOURCES` and genre scores; `companion_context.py` reports
  `resources.word_study` with state `available` when a passage has tokens
  (count from `count_passage_words`). However, `data-companion-recommended`
  exists only inside the hidden Explore catalogue, and `renderExploreOverview`
  overwrites it with the fixed subject rows. In normal passage mode, the
  recommendations never render.
- **Current reachable paths:** (a) calling
  `BHFStudyCompanion.openResource("word_study")` or
  `BHFStudyActions.perform("word_study")` programmatically from the browser
  console or tests; (b) the internal legacy resource dispatcher if invoked from
  an existing Word Study context; (c) the Explore catalogue `Language & Text`
  subject opens CKL research search, not Word Study; (d) Context CKL search
  `type=word_study` lists the 50 curated objects, not lexical entries. None of
  these is a visible, labelled Word Study control for an ordinary user.
- **Test masking:** `tests/gui/test_study_companion.py` line 1081 opens Word
  Study with `window.BHFStudyCompanion.openResource('word_study')`, so the test
  passes without exercising a discoverable control.

### 5.2 Current Word Study runtime behaviour (measured probes)

| Probe | Result |
| --- | --- |
| Genesis 1:1 position 2 (`בָּרָא`, H1254) | `complete` |
| Psalm 23:6 position 3 (`וָ/חֶסֶד`, H2617) | `complete` |
| John 1:1 position 5 (`λόγος`), or by `strongs_number=G3056` | `complete` via lemma; token Strong's is NULL; returns only `G3056` |
| John 3:16 position 5 (`θεός`) | `complete` via lemma; token Strong's is NULL; `G2316` |
| Revelation 22:21 position 2 (`χάρις`) | `complete` via lemma; token Strong's is NULL; `G5485` |
| John 1:3 position 10 (`ἕν`, "one") | `complete` but wrong primary entry `G1519`; entries `[G1519, G1520]` |
| Matthew 6:8 position 5 (`οἶδα`) | `unavailable`: no lexicon entry resolved for `οἶδα` |
| 1 Chronicles 2:3 position 8 (`ל֔/וֹ`, lemma `l`) | `unavailable`: no lexicon entry resolved for `l` |
| Daniel 2:4 position 5 (`מַלְכָּ/א`, H4430) | `complete`; language reported `hebrew`; entries `[H4430, H4427, H4428, H4429, H4431, H4432]` |
| Daniel 7:1 position 1 (`בִּ/שְׁנַת`, H8140) | `complete`; reported `hebrew` with Aramaic code `AR/Ncfsc` |
| Ezra 4:8 position 2 (`בְּעֵל`, H1169) | `complete`; reported `hebrew`; entries `[H1169, H1166, H1167, H1168]` |
| English-only selection "Word" at John 1:1 | `ambiguous` with all 17 token choices; no ranking or alignment |
| English lookup Joel 2:28 | `unavailable` (token Joel 3:1 holds the text) |
| English lookup Malachi 4:1 | `unavailable` (token Malachi 3:19 holds the text) |
| Transliteration lookup `hesed` | returns nothing; `checed` finds H2617 |

## 6. Translation-independent alignment and private translation boundary

### 6.1 Current state

There is no word-level alignment data or alignment code. Searches for
`alignment`/`interlinear` across the runtime find only unrelated CKL ranking
code and legacy warning text. The reader sends `selectedWord` as
`{surfaceForm: EnglishSelectedText}`; `WordStudyService` matches that against
original lemma, surface form, and transliteration. An English string almost
never matches those fields, so the service returns every token in the verse as
`ambiguous` (John 1:1 "Word" → 17 choices). This is honest (it does not guess)
but it is not useful alignment.

### 6.2 Installed translation types and the privacy boundary

- **Bundled server-side translations:** KJV and ASV JSON under
  `bhf_agent/data/`; normalized by `translation_storage`. Lexical alignment
  hints may be computed on the server if they use only original-language and
  public translation data.
- **Server-installed public translations:** managed through translation
  routes/storage. They are public data and may be used for server-side
  rendering comparison in the same way as bundled translations.
- **Device-local privately imported translations:** XML is parsed in the
  browser and stored in IndexedDB (`translations` store); the text is never
  uploaded. Chapter reads go through the offline database (`/api/bible/...`
  served locally). `/api/translations/import/notice` only returns a notice.
- **Hard privacy rule for alignment:** alignment for a device-local
  translation must never send the translation's chapter text, phrases, or
  tokens to the server. Do not add server-side storage for privately imported
  translation text. The server may return original-language token metadata
  (reference, token position, language, surface form, lemma, Strong's,
  morphology, gloss) for the verse; candidate scoring against the private
  translation must run in the browser. No alignment records for private
  translations are persisted server-side; any cache is device-local.

### 6.3 Failure modes alignment must represent

The alignment layer must be evaluated and tested against all of these, not
only word-position proximity:

1. **One-to-many:** one original-language token renders as several translation
   words (Hebrew `בְּ/רֵאשִׁית` "In the beginning"; prefixed article +
   noun `הַ/שָּׁמַיִם` "the heavens").
2. **Many-to-one:** several tokens render as one translation word or phrase
   (Hebrew `וְ/אֵת` "and ..."; compound Greek verb forms; periphrastic
   constructions).
3. **Word-order differences:** verb-subject-object Hebrew order vs English
   order; Greek hyperbaton; adjectival and genitive reordering.
4. **Omitted words:** Hebrew direct-object marker `אֵת`, Greek articles,
   particles such as `δὲ`, `μέν`, `οὖν`, and repeated prepositions may have no
   English word; a translation may also supply words absent from the source.
5. **Textual variants and base-text differences:** OSHB/MT vs other Hebrew
   witnesses; SBLGNT vs other Greek editions; Qere/Ketiv, restored readings,
   and verse-splitting differences. Do not merge variant readings into one
   token list; label the base text and keep variant data separate/provenanced.
6. **Ambiguous matches:** one English word can match several source tokens
   (for example repeated `λόγος` in John 1:1; "was" matching two `ἦν`).
   Confidence must be explicit and a user confirmation is required when the
   candidate is not unique.
7. **Translation-specific renderings:** "only begotten" vs "one and only",
   "LORD" vs "Yahweh", "mercy" vs "steadfast love" for `חֶסֶד`. Alignment
   must be candidate-based using recorded glosses/renderings, not a single
   hard-coded English equivalent.

### 6.4 Proposed deterministic alignment architecture (LX4)

1. **Inputs:** original-language verse token set (base text recorded),
   verified per-token glosses/renderings and morphology from licensed sources
   (section 8), and the selected translation text. Never use English word
   index as the mapping.
2. **Candidate generation:** for each original-language token, use recorded
   KJV/Strong's-style renderings, verified gloss data, and morphology to
   propose candidate translation word spans. Score candidates deterministically
   with transparent signals (gloss match, lemma/Strong's match, inflection,
   ordering as a weak tiebreaker only, explicit gap/omission class). Expose
   the score components to the UI; no opaque model inference.
3. **Alignment shapes:** represent many-to-many mappings as explicit links
   between token sets and translation spans, with `aligned`, `omitted`,
   `supplied`, and `uncertain` states. Never force a one-to-one link.
4. **User confirmation:** selecting a translation word shows ranked candidate
   original-language tokens with form, lemma, gloss, and position. If exactly
   one link is confirmed by alignment, still show how it was determined; if
   ambiguous, require the user to choose (preserving the current honest
   ambiguity behavior, but with useful ordering and explanation).
5. **Privacy:** server endpoint accepts only reference and optional selected
   token metadata; returns original-language token metadata + glosses.
   Client-side matching is used for device-local translations. Use a sentinel
   private phrase in tests to assert it never appears in URLs, headers,
   request bodies, or server logs.
6. **Translation comparison:** extend `renderTranslationComparison` (which
   already loads readable translations through the reader loader) to compare
   original-language token renderings side by side; private translation text
   stays in local rendering code.
7. **Offline:** cache per-verse original-language token payloads in
   IndexedDB for recently viewed verses, or offer an optional compressed
   token pack. Measured projection: a TSV export of the 10 token columns
   (book, chapter, verse, position, language, surface form, lemma, Strong's,
   morphology code, transliteration) compresses to **6,298,243 bytes gzip**;
   a five-column entries export compresses to **334,481 bytes gzip**
   (about **6.6 MB** combined). This is an estimate for design only; no data
   was added to the repository.

### 6.5 Constraints for evaluation of installed translations

- Bundled/public translations: alignment candidates and tests can use the
  server; still label the translation edition and base text.
- Device-local imports: alignment must work when online for token metadata
  and optionally offline with cached token metadata; if no metadata is cached
  and the device is offline, show an explicit "Word Study needs original-
  language data for this verse" state rather than guessing.
- Server-installed translations that are not bundled must keep their existing
  licensing/attribution rules; do not ship their text inside new alignment
  assets.

## 7. Evaluation of requested capabilities

| Capability | Current state (measured) | Opportunity | Constraints / dependencies |
| --- | --- | --- | --- |
| Contextual senses and semantic ranges | Absent: no senses table, no semantic domains, 100% `semantic_domain` empty; definition is a Strong's/KJV gloss | Add reviewed sense/domain layers from verified sources; distinguish general range from contextual sense; show uncertainty where sources do not determine one sense | Requires verified source per field (section 8); no fabricated senses; preserve attribution and license; no totality transfer |
| Morphology explanations | Codes and partial decoded JSON exist; Greek 100% decoded, Hebrew 84.4% POS decoded, Aramaic misdecoded | Expand decoder (prefix/suffix segments, Aramaic codes), add plain-language explanations of tense/voice/mood/case/number/gender/state; link to word form in verse | Decoder changes must keep deterministic schema; add morphology fixtures (Psalm 51:3, Daniel 2:4, Daniel 7:1); avoid overclaiming tense/aspect semantics |
| Search by lemma, transliteration, Strong's | No route or UI; repository supports exact lookup; transliteration uses ASCII scheme (`hesed` fails); Greek lemma matching confuses homonyms | Strong's/lemma/transliteration search with language filter, normalization (pointed/unpointed Hebrew; accented/unaccented Greek; final sigma; ASCII and scholarly transliteration aliases), exact entry disambiguation | Fix Greek token Strong's and normalized lemma mapping first (LX2); search result ranking must keep distinct Strong's distinct; test against `H2617`, `G1519`, `G1520` |
| Concordance and occurrence navigation | Backend has `find_occurrences` by lemma (exact), no API/UI; occurrences by lemma mix homonyms (for example the `εἰς` lemma matches 2,096 tokens) | Occurrence list keyed by Strong's + language after LX2, with reference, surface form, deterministic order, pagination, and navigation to the reader at the exact token | Occurrence navigation must honor verse mapping; Greek currently has no stored Strong's so counts are lemma-only; large counts need bounded pages |
| Translation rendering comparisons | `renderTranslationComparison` compares readable translations; no original-language rendering comparison or alignment | Show each token's rendering across bundled, public installed, and device-local translations using LX4 alignment; show omissions and many-to-many mappings explicitly | Device-local text must stay in browser; no server-side storage or unnecessary transmission; editions vary in wording and versification |
| Links to relevant CKL research | 50 CKL `word_study` objects exist (`in_review`, `complete`) with empty word fields, no evidence items or claims; Word Study results do not link to them | Surface curated CKL word studies alongside lexical entries when explicit identifier/lemma/Strong's links exist; label review status and separate curated research from dictionary data | Do not alter CKL curation in LX1; links require explicit recorded references and authorized curation; CKL integrity gates apply; presentation fails closed for legacy word_study prose |
| Accessible mobile and desktop UI | Word Study unreachable via visible controls; Lexicon tab placeholder; no search/concordance UI; existing reader/companion has responsive patterns | Add visible entry points (reader selection, companion, Lexicon tab), keyboard-operable token/search controls, labelled language and morphology text, responsive layouts, and readable original-language typography | Preserve existing workspace tabs and release gates; 320px to desktop checks; screen reader labels and focus states; no dead-end panes |
| Offline functionality | No lexicon/Word Study in offline boundary list, client stores, or manifest; `POST /api/study/actions` not cached; private translations remain local | Cache per-verse token/gloss payloads and optionally an installed compact Word Study pack (~6.6 MB gzip projection); keep alignment for private translations on-device; explicit unavailable state when no data | Offline data must respect source licenses (MorphGNT CC BY-SA 3.0 + SBLGNT terms; OSHB CC BY 4.0); do not cache private translation text server-side; PWA/Safari regression coverage must stay intact |

## 8. Licensing-compatible scholarly sources

No source may be imported based on this table alone. Before import, verify
the upstream LICENSE/README at a pinned commit, record repository URL,
revision, license, attribution, redistribution status, and content hash, and
obtain the repository's normal review. Do not import proprietary or
unverified datasets (for example BDAG, HALOT, TWOT, or NIDNTT definitions).

| Candidate | Upstream | Verified license signal (2026-12-25 search) | What it could add | Caveats / required checks |
| --- | --- | --- | --- | --- |
| Open Scriptures HebrewLexicon | <https://github.com/openscriptures/HebrewLexicon> | README describes files under CC BY 4.0; underlying BDB (1906) and Strong's Hebrew dictionary are public domain | Better Hebrew glosses, BDB entries, root and sense structure; correct attribution and license metadata | Upstream README terms must be confirmed at pinned commit `21c9add...`; importer must store exact license text and attribution. Current DB records generic `CC BY-SA` |
| Open Scriptures Strong's Greek | <https://github.com/openscriptures/strongs> | Project metadata describes the Open Scriptures digital edition as CC-BY-SA; the Strong's 1890 text itself is public domain | Already the source of Greek definitions; check whether better structured fields exist | License differs from the Hebrew source; verify at pinned commit `0acd2f2...`; record the license URL |
| Open Scriptures morphhb (`wlc/VerseMap.xml`) | <https://github.com/openscriptures/morphhb> | CC BY 4.0 (OSHB) | Hebrew↔English verse mapping to fix 142 mismatched chapters and 166 missing KJV references | Import verse-map table with provenance; test Joel, Malachi, Psalms; keep mapping direction explicit |
| STEPBible-Data | <https://github.com/STEPBible/STEPBible-Data> | CC BY 4.0 (Tyndale House Cambridge / STEPBible.org); file headers allow including data in software with attribution and reformatting | TAHOT/TAGNT tagged original texts with morphology, Strong's, glosses and variants; TEHMC/TEGMC morphology expansions; TVTMS versification; TBESG Greek brief lexicon (based on Abbott-Smith); TFLSJ LSJ-based Greek lexicon | Pin by commit SHA (no tagged releases). File headers contain specific statements: the TBESH brief Hebrew lexicon header says to gain permission from Online Bible before applying those definitions — do not import TBESH definitions without clearance. Check each file header for its own terms and attribution wording |
| Clear Bible MACULA Greek | <https://github.com/Clear-Bible/macula-greek> | CC BY 4.0 (© Biblica, Inc.); includes SBLGNT/Nestle1904, syntax, morphology, word data, glosses | Greek syntax, morphology, lemma/Strong's mapping (solves Greek token Strong's and `οἶδα` → `G1492`), syntax-informed alignment candidates, contextual senses/semantic frames where cleared | Combined datasets contain fields from sources with separate terms (for example MARBLE/Louw-Nida-derived word senses and Berean/Cherith glosses). LICENSE lists component sources; import only fields verified CC BY 4.0 and record per-field provenance. Verify SBLGNT text terms against the repository's SBLGNT edition |
| Clear Bible MACULA Hebrew | <https://github.com/Clear-Bible/macula-hebrew> | CC BY 4.0 (© Biblica, Inc.) per the same Clear Bible license pattern; verify that repository's LICENSE.md | Hebrew/Aramaic word-level data, syntax, lemma/Strong's, glosses, semantic domains | Check component-source licenses (WLC/OSHB-derived, SDBH/MARBLE-derived semantic domains) before importing sense/domain columns; verify Aramaic tagging and entries |
| Public-domain lexica (BDB 1906, Abbott-Smith 1922, Thayer 1889) | Public-domain texts; digital editions may carry their own terms | Text copyright expired; digital edition terms vary | Fuller Greek/Hebrew lexical depth without modern proprietary lexicons | If using a digital edition (for example a TEI Abbott-Smith edition or the Open Scriptures BDB XML), the edition's license governs the files; verify LICENSE at the pinned source |
| Perseus LSJ / Middle Liddell | Perseus Digital Library | CC BY-SA 4.0 for Perseus-derived texts (verify current terms) | Deep Greek classical/koine lexical range | Share-alike obligations need review; do not mix into a database without a licensing decision; STEPBible TFLSJ may be a CC BY 4.0 route to LSJ-based content (verify) |

**Prohibited without explicit permission:** BDAG, HALOT, TWOT, NIDNTT,
Louw & Nida lexicons/definitions (including any Louw-Nida-derived sense
fields not verified as CC BY 4.0), and unverified website scrapes. For
MACULA semantic domains/word senses derived from UBS MARBLE/SDBH, treat them
as permission-based until the specific release terms are verified.

**Current SBLGNT handling:** the database records `SBLGNT text subject to
SBLGNT EULA`; do not broaden text reuse or ship new SBLGNT-derived text
without verifying the current upstream terms. MorphGNT morphology remains
`CC BY-SA 3.0`, and any redistribution must preserve that attribution and
share-alike handling.

## 9. Prioritized gap analysis

Priorities: **P0** blocks a credible 1.0 Word Study experience; **P1** blocks
useful depth, alignment, or research flow; **P2** is architecture, packaging,
or polish debt that can follow if P0/P1 are handled.

| ID | Priority | Gap | Measured evidence | Target phase |
| --- | --- | --- | --- | --- |
| G1 | P0 | No discoverable user entry point to Word Study | Lexicon tab placeholder; reader/companion have no Word Study action; recommendation list hidden/overwritten; language discovery category absent; GUI test uses programmatic API | LX3 |
| G2 | P0 | Greek tokens have no stored Strong's numbers; 1,852 unresolved tokens; wrong-entry homonym resolution | 137,554 Greek tokens with NULL Strong's; John 1:3 `ἕν` returns G1519 ahead of G1520; `οἶδα` unavailable | LX2 |
| G3 | P0 | Aramaic mislabelled as Hebrew, no Aramaic entries, broken morphology, excluded from lookup | 4,948 Aramaic tokens with `language='hebrew'`; 0 Aramaic entries; 97 unresolved and 602 undecoded; Daniel 2:4 decoded as article | LX2 |
| G4 | P0 | Versification mismatch blocks lookups | 166 KJV refs missing; 203 extra token refs; 142 chapters with different max verse; Joel, Malachi, Psalms fail | LX2 |
| G5 | P0 | Lexical definitions lack senses, ranges, roots, and semantic domains; Greek POS absent; morphology gaps | Root/morphology/semantic_domain 100% empty; Greek POS 100% empty; Hebrew morphology 15.6% unknown; word_forms 0 rows | LX2 (morphology), LX5 (depth) |
| G6 | P0 | Provenance metadata incomplete and docs/packaging contradictory | Dictionary revisions unspecified; no content_hash/redistribution_status; Vercel includeFiles lacks `framework/lexical/**`; committed `.gz`; docs entry counts 13,938 vs 14,197 | LX2 |
| G7 | P1 | Hebrew prefix tokens hidden from validation and Word Study | 5,977 prefix tokens with empty normalized lemma; 1 Chronicles 2:3 `l` unavailable; validator passes with hidden gaps | LX2 |
| G8 | P1 | Homograph entries mixed in results; transliteration scheme limits lookup | Psalm 51:3 returns `[H2603–H2605]`; Daniel 2:4 returns 6 entries; `hesed` fails while `checed` matches | LX2/LX3 |
| G9 | P1 | No search by lemma/transliteration/Strong's and no concordance/navigation | No API or UI route; occurrences by lemma conflate homonyms (2,096 `εἰς`-lemma tokens) | LX3 |
| G10 | P1 | No translation-independent alignment; English selection returns whole-verse ambiguity | No alignment data/code; "Word" in John 1:1 gives 17 unordered choices | LX4 |
| G11 | P1 | CKL word studies unlinked and unpopulated with word fields | 50 `word_study` objects with empty `hebrew_words`/`greek_words`/`keywords`, no evidence/claims; no link from results | LX3/LX5 (with CKL review) |
| G12 | P1 | No offline lexical/Word Study support | Offline boundary list and stores lack lexicon; `/api/study/actions` not cached | LX6 |
| G13 | P1 | Morphology lacks plain-language explanations and Aramaic handling | Decoded JSON only; slash codes unknown; Aramaic misdecoded | LX2/LX5 |
| G14 | P2 | Overlapping legacy lexical layers and duplicate models | Two schemas/importers/repositories; CKL lexical tables empty; 4-entry `lexical_terms.json`; duplicate dataclasses | LX2/LX3 (non-breaking) |
| G15 | P2 | Accessibility and mobile Word Study experience unvalidated | No visible controls, no search/concordance UI, no keyboard/reader tests for new flows | LX3/LX6 |
| G16 | P2 | Documentation drift and reproducibility gaps | `compile-lexicon.md` expected counts; `lexicon-architecture.md` status and table claims; no build digest or content hash | LX2/LX6 |

## 10. Proposed implementation phases LX2–LX6

Each phase is a separate change set with its own pull requests to `preview`.
None of these phases is performed in LX1. Every phase must preserve the BHF
Neutrality Charter, deterministic retrieval, explicit uncertainty, existing
release gates, CKL integrity, and the private-translation boundary.

### LX2 — Data foundation, provenance, and schema integrity

**Goal:** make the canonical lexical database measured, reproducible, and
linguistically correct before adding new UI or depth.

- Adopt `framework/lexical/` as the single canonical schema/runtime; extend
  `lexical_sources` with `license_url`, `redistribution_status`, `content_hash`,
  `retrieved_at`; make license/revision arguments required in
  `build_lexicon_database`; pass Docker-pinned dictionary revisions (and any
  other source parameters) and record build digest.
- Resolve the committed database artifact policy: either keep the `.gz`
  deliberately with tracked provenance (and fix docs/CI accordingly) or move
  build to release/packaging with a reproducible artifact; verify the Vercel
  function bundle includes the file (or fails clearly when Word Study is
  unavailable).
- Fix Aramaic: store `language = 'aramaic'` for the 4,948 tokens, import
  Aramaic entries from the verified Hebrew/Aramaic source, remove H-prefix
  language inference, add Aramaic to lookup/question guards, and add a
  dedicated Aramaic morphology decoder path.
- Fix Greek token Strong's coverage using a verified mapping (for example
  MACULA Greek or STEPBible TAGNT after license verification): populate
  `strongs_number` for tokens, resolve `οἶδα → G1492`, keep lemma-only gaps
  visible with reasons, and stop first-match lemma resolution. Separate
  homograph normalized-lemma lookup from exact Strong's lookup; add a
  primary-entry rule.
- Expand Hebrew morphology decoding for slash/suffix codes (prefix segments,
  pronominal suffixes) and handle prefix-only tokens (`l`, `b`, `m`, `k`, `c`)
  as classified prefix/particle tokens rather than hidden unresolved tokens.
  Make validation count and classify every token gap; strict validation must
  fail if coverage drops below the 1.0 thresholds.
- Import and use a Hebrew↔English verse map (OSHB `VerseMap.xml` CC BY 4.0
  and/or STEPBible TVTMS after verification); add deterministic resolution of
  KJV/ASV references to token verses; add fixtures for Joel 2:28, Malachi 4:1,
  Psalm 51:1, and the 166 missing KJV references.
- Populate `word_forms` for inflected forms from verified token/lexicon data,
  with provenance; add a lexicon search normalization contract (Strong's
  normalization, pointed/unpointed Hebrew, Greek accent/final sigma, and
  transliteration aliases so both `hesed` and `checed` find H2617).
- Add a read-only coverage audit command/tool and golden fixtures; keep
  legacy CKL lexical modules importable (re-export normalization/morphology)
  without removing them; do not change CKL data.

**Exit tests/gates:** new strict validation thresholds; golden coverage tests
for the fixtures in section 12; Docker build records pinned source revisions
and digests; a preview deployment check proves Word Study can load on Vercel
(or documents an explicit unavailable state); CKL integrity checks unchanged;
existing lexical and study-action suites updated and passing.

### LX3 — Search, concordance, and discoverable Word Study

**Goal:** make Word Study reachable and useful from ordinary reader flow.

- Add deterministic lexical query endpoints/services: exact Strong's search
  (with or without prefix/leading zeros, language filter, distinct entries),
  lemma search (pointed/unpointed Hebrew; accented/unaccented Greek;
  transliteration aliases), and occurrence/concordance queries keyed by
  `(language, strongs_number)` with surface form, reference, token position,
  deterministic order, and bounded pagination.
- Populate the Lexicon workspace tab with a real search box and entry/token
  picker; add visible Word Study entry from the reader selection flow and
  Study Companion passage actions; fix the Explore catalogue/`Language & Text`
  subject so it reaches Word Study; ensure recommendations are not silently
  overwritten; remove dead legacy Ask references or keep them inert.
- Render entry results with primary Strong's entry, labeled homograph
  alternatives, concise definition, morphology explanation, occurrence count,
  source attribution, and uncertainty/safeguard notices. Do not use English
  word index as an alignment.
- Link curated CKL word-study records only where explicit reviewed references
  exist; display CKL review status and keep lexical dictionary data separate
  from curated research. No unreviewed CKL edits.
- Add keyboard/focus/ARIA coverage for the new controls and responsive checks
  at mobile and desktop widths (following existing Playwright/GUI patterns).

**Exit tests/gates:** end-to-end tests start from a normal reader view (not a
programmatic helper), open Word Study, search `H2617`, `G1519`, `G1520`,
`hesed`, select Genesis 1:1 word 2, navigate an occurrence, and use the
Lexicon tab. Accessibility checks and the existing GUI/WebKit/Playwright
coverage pass. No change to deterministic routing or CKL gates.

### LX4 — Translation-independent alignment

**Goal:** align a translation selection to original-language tokens from
linguistic evidence, without English position and without exposing private
translation text.

- Add the alignment model and fixtures for one-to-one, one-to-many,
  many-to-one, reordering, omission, supplied words, variants, and ambiguous
  matches. Represent links as token sets ↔ translation spans with explicit
  states and confidence; word order is only a weak tiebreaker.
- Server payload: original-language token metadata + verified glosses for the
  requested verse (no private translation text). Client: candidate scoring
  against the selected translation text; device-local translations stay in
  IndexedDB and never leave the browser.
- UI: translation selection shows ranked original-language candidates with
  form, lemma, gloss, position, and mapping basis; ambiguous cases require
  confirmation; clear "omitted/supplied/uncertain" labels in comparison views.
- Extend translation rendering comparison to show original-language tokens
  alongside readable translations without server-side private data.
- Privacy tests with a sentinel private phrase: assert 0 occurrences of the
  phrase in URLs, headers, request bodies, responses, and server logs; assert
  no new server table/columns store private translation text.

**Exit tests/gates:** alignment fixture suite passes every required relation
class; network/privacy tests pass; no silent single mapping for ambiguous
words; existing normalization/translation tests and Safari/PWA checks pass;
licenses for gloss/renderings sources recorded.

### LX5 — Contextual depth from verified scholarly sources

**Goal:** add lexical depth and research linkage without inventing data or
using proprietary sources.

- Import only license-verified sources (section 8) at pinned revisions with
  per-file LICENSE checks: for example licensed HebrewLexicon/BDB fields,
  STEPBible TAHOT/TAGNT/TEHMC/TEGMC/TVTMS or MACULA core fields (not
  permission-based fields unless cleared), and Abbott-Smith/TBESG Greek data
  after checks. Add per-field provenance and license attribution.
- Add schema and importers for senses, semantic ranges/domains, roots, and
  lexical relations with source citations and uncertainty labels. Entries
  without verified sense data stay explicitly "Strong's gloss only"; never
  fabricate senses.
- Add plain-language morphology explanations (case, number, gender, tense,
  voice, mood, state, prefix/suffix) grounded in decoded data; display them
  beside original-language tokens and in Word Study results.
- Add contextual sense display: separate general lexical range from likely
  contextual sense, and state uncertainty where the sources do not decide a
  single sense. Preserve neutrality and all interpretation guardrails.
- Reviewed CKL linking: where separately authorized curation provides explicit
  lemma/Strong's references, link those CKL `word_study` records; otherwise
  omit links rather than infer them. Keep CKL content unchanged in LX5 unless a
  distinct, reviewed curation task authorizes it.

**Exit tests/gates:** license/provenance test fails if any imported source
lacks revision, license, attribution, redistribution status, or content hash;
per-source attribution rendered; sense/domain coverage reported measured, not
estimated; no prohibited source present; CKL integrity checks pass; snapshot
tests for reviewed fixtures.

### LX6 — Offline, performance, accessibility, and 1.0 release readiness

**Goal:** complete the 1.0 experience across supported modes and release gates.

- Add optional Word Study offline data: per-verse token/gloss caching plus an
  optional compressed pack within an explicit size budget (measured design
  estimate about 6.6 MB gzip for tokens + entry summaries; final budget set
  after LX5 data selection). Add explicit offline unavailable states when no
  pack/cache exists.
- Keep alignment for private translations on-device offline; never upload
  private text. Keep the offline manifest/boundary documentation aligned.
- Mobile/desktop accessibility: keyboard paths, screen-reader names, focus
  order, contrast, 200% zoom/reflow, and touch targets; test at narrow mobile
  and desktop viewports; include Safari/PWA regression coverage.
- Performance budgets: deterministic search/occurrence responses and verse
  alignment remain bounded (for example search p95 under 300 ms locally and
  client alignment under 100 ms for a 30-token verse on a representative
  device; adjust only with measured baselines).
- Documentation and release: update `lexicon-architecture.md`,
  `lexicon-sources.md`, `word-study.md`, `compile-lexicon.md`, `architecture.md`,
  and this audit with final measured numbers; run complete mandatory release
  regression and production release gate before any `master` release. No CI
  or gate weakening.

**LX6 implementation outcome:** the optional deterministic offline pack, settings
management and privacy boundary, additive query indexes, data-quality
reconciliation, mobile/accessibility fixes, deployment resource verification,
and LX2–LX6 regression tests are recorded in
[`lexicon-v1-lx6-report.md`](lexicon-v1-lx6-report.md). All section 11 criteria
are classified there with PASS/FAIL/BLOCKED status; promotion-only release
gates that require `preview`-to-`master` promotion remain documented as pending
rather than bypassed. PR #131 remains open for human review.

**LX7 implementation outcome:** the default Word Study presentation is now a
compact interactive interlinear built from existing lexical tokens, translation
text, and LX4 alignment evidence. Translation and original-language order,
token/English-word selection, explicit candidate confirmation, stable token
identities, synchronized reader highlighting, an updating selected-word panel
with LX5 progressive disclosure, return-flow preservation, and the optional
detailed token list are recorded with screenshots and regression evidence in
[`lexicon-v1-lx7-report.md`](lexicon-v1-lx7-report.md). LX7 did not alter the
lexical dataset, offline pack, CKL records, or source licensing. AC-O2 remains
BLOCKED until manual screen-reader and 200% zoom acceptance is recorded by the
project owner. PR #131 remains open for human review and is not merged or
promoted.

**Exit tests/gates:** all 1.0 acceptance criteria in section 11 pass; full
mandatory regression including Python, frontend, Firefox/Chrome, WebKit,
dependency, research integrity, and production Docker checks passes; offline
and privacy tests pass.

## 11. Measurable 1.0 acceptance criteria

Baselines are the measurements in sections 3–6. Each criterion requires an
automated check or a recorded verification artifact before 1.0 sign-off.

### Data and coverage

| ID | Criterion | Baseline | Target | Verification |
| --- | --- | --- | --- | --- |
| AC-D1 | Token language and resolution classification | 4,948 Aramaic tokens labelled `hebrew`; 5,977 prefix tokens hidden from validator; 7,829 unresolved (1.76%) | 100% of tokens have `language` in `{hebrew, aramaic, greek}`; 100% have explicit status (`resolved`, `prefix_or_particle`, `source_gap`) with reason; hidden gaps = 0 | Validator query and coverage test over all 444,339 rows |
| AC-D2 | Stored Strong's coverage | Greek stored Strong's 0%; overall 300,808/444,339 (67.7%); resolved entry 436,510 (98.24%) | Greek stored Strong's ≥99.0%; overall resolved or classified = 100%; Greek source gaps ≤0.5%; 100% of mappings carry verified source provenance; 0 mappings inferred from English position | DB queries plus provenance table assertions |
| AC-D3 | Homonym and entry correctness | John 1:3 `ἕν` returns G1519 as primary; G1519 lemma search returns 2,096 mixed tokens; Psalm 51:3 returns `[H2603–H2605]` | Gold set has 0 wrong primary entries: `λόγος→G3056`, `θεός→G2316`, `χάρις→G5485`, `ἕν→G1520`, `οἶδα→G1492`, `בָּרָא→H1254`, `חֶסֶד→H2617`, `חָנֵּנִי→H2603`, `מַלְכָּא→H4430`; `G1519` and `G1520` never mix as primary entries | Runtime fixture suite and corpus invariant queries |
| AC-D4 | Aramaic support | 4,948 tokens labelled Hebrew; 0 Aramaic entries; 97 unresolved and 602 undecoded | All 4,948 Aramaic tokens labelled `aramaic`; Aramaic entries present under their Strong's and searchable; Daniel 2:4 noun masculine singular determined, Daniel 7:1 noun feminine singular construct, Ezra 4:8 resolved; Aramaic gaps classified | Dedicated Aramaic fixtures and coverage query |
| AC-D5 | Morphology decoding | Hebrew POS 84.4% (258,961/306,785); Hebrew unknown 47,824; Aramaic misdecoded; Greek 100% | Hebrew POS ≥99%; Greek remains 100%; all gold fixtures decode expected POS and case/number/gender/tense/voice/mood/state, including slash codes `HVqv2ms/Sp1cs` and `HR/Sp3ms`; 0 gold-fixture unknowns | Decoder tests plus golden-token assertions |
| AC-D6 | Versification mapping | 166 KJV refs missing; 203 extra token refs; 142 chapters with different max verse | 100% of KJV (31,103) and ASV (31,103) references map deterministically to token verses; 100% of token verses map to a reference or an explicit no-equivalent record; Joel 2:28→Joel 3:1, Malachi 4:1→Malachi 3:19, Psalm 51:1→Psalm 51:3 all resolve | Verse-map table test against both bundled translations |
| AC-D7 | Provenance and reproducibility | 2 of 4 sources have `unspecified` revision; no `content_hash`/`redistribution_status`; docs count mismatch | 100% of sources have 40-character revision, license, license URL, attribution, redistribution status, and content hash; validator fails if any missing; a recorded rebuild produces the same content hash; no undocumented generated artifact | Build test, validator negative test, source-row assertions |
| AC-D8 | Word forms and lexical depth | `word_forms` 0; semantic domain 100% empty; no senses | `word_forms` populated from verified data for inflected surfaces, or explicit gap counts; ≥1 verified sense/domain source imported with per-field provenance; 100% of displayed senses carry source + license; entries without verified senses display "Strong's gloss only" | Import provenance and schema tests |
| AC-D9 | Consolidation and CKL integrity | Two lexical schemas/importers; duplicate models; CKL lexical tables empty; 50 CKL word-study files | One runtime lexical schema/owner; legacy imports remain compatible through re-exports; CKL files unchanged unless a separately authorized curation task applies; CKL integrity checks pass | Import-graph test, `git diff` for CKL, CKL gate |

### Search, discovery, and CKL links

| ID | Criterion | Baseline | Target | Verification |
| --- | --- | --- | --- | --- |
| AC-S1 | Search by Strong's, lemma, transliteration | No API/UI; `hesed` fails; homonyms conflated | Strong's accepts `H2617`, `h02617`, `02617` with language filter; lemma accepts pointed/unpointed Hebrew and accented/unaccented Greek; transliteration accepts `hesed` and `checed`; gold search set has 0 false primary entries; every result shows source attribution | API tests and browser tests |
| AC-S2 | Concordance and occurrence navigation | No API/UI; lemma occurrences mix homonyms | Occurrences keyed by language + Strong's; deterministic order by book, chapter, verse, word position; bounded pagination; selecting an occurrence opens the reader at the exact verse/token; John 1:1 position 5 appears under `G3056`; numeral tokens do not appear under `G1519` | API count-vs-DB tests and navigation test |
| AC-S3 | Discoverable entry points | No visible Word Study control; Lexicon tab placeholder; test calls helper API | At least three visible entry points: reader selection/verse action, Study Companion passage action/catalogue, and Lexicon tab search; fresh-reader end-to-end test opens Word Study for Genesis 1:1 word 2 without programmatic helper; keyboard-only path succeeds; controls have accessible names | GUI/Playwright/WebKit tests from normal reader state |
| AC-S4 | CKL research links | 50 unlinked `in_review` word-study objects with empty word fields | 100% of displayed CKL word-study links have object ID, review status, and recorded explicit reference; 0 inferred links; CKL unchanged except separately reviewed curation | Link-integrity test and CKL gate |
| AC-S5 | Deterministic study behavior preserved | 46 passed, 1 skipped lexical/study-action tests | All existing lexical, study action, routing, and release-gate tests pass; additions are additive; skipped runtime-shape test runs against the packaged `.gz` path | Test suite output |

### Alignment, privacy, licensing, offline, and release

| ID | Criterion | Baseline | Target | Verification |
| --- | --- | --- | --- | --- |
| AC-A1 | Translation-independent alignment | No alignment; "Word" in John 1:1 returns 17 unordered choices | 9 fixture classes pass: 1:1, 1:many, many:1, reordering, omission, supplied word, variant/base text, repeated ambiguous token, translation-specific rendering; every link has candidates, score basis, confidence/state (`aligned`, `omitted`, `supplied`, `uncertain`); ambiguous cases require user confirmation; 0 silent one-to-one claims where multiple candidates exist; word position is never the sole alignment basis | Alignment fixture suite and UI tests |
| AC-A2 | Private translation boundary | Private translations stay in IndexedDB; translation chapter reads local; import notice only | Sentinel phrase from a device-local translation appears 0 times in request URLs, headers, bodies, responses, logs, and server tables; alignment for device-local translations runs client-side; server schema adds 0 private-text tables/columns; existing import notice behavior retained | Network-capture privacy test, schema diff, log inspection |
| AC-A3 | Translation comparison coverage | Translation comparison loads readable translations; no original-language rendering comparison | Works for bundled KJV/ASV, any public installed translation fixture, and a device-local private fixture; each token shows rendering or explicit omission/supplied/uncertain state; Hebrew `אֵת` and Greek article omissions are represented explicitly | Cross-translation fixture tests |
| AC-L1 | Source licensing and attribution | Generic CC BY-SA for both dictionaries; dictionary revisions unspecified; no content hash | 100% of imported sources verified at pinned commits against upstream LICENSE/README and recorded with the fields in AC-D7; 0 prohibited sources (BDAG, HALOT, TWOT, NIDNTT, unverified data, or uncleared permission-based fields); CC BY-SA and SBLGNT obligations documented and honored; source attribution appears in UI for every entry/sense | License manifest test and rendered attribution test |
| AC-L2 | Contextual senses, ranges, and uncertainty | Strong's gloss only; no senses/domains | Every displayed sense has source + license citation; general range and likely contextual sense are separate; uncertainty shown when sources do not decide one sense; entries without verified senses explicitly show "Strong's gloss only"; no fabricated definitions; deterministic unavailable state preserved | Snapshot tests for gold entries (including H2617, G3056) and negative tests |
| AC-O1 | Offline Word Study | No lexicon/Word Study in offline boundary, stores, or manifest; study action not cached | With the optional pack installed, Word Study search/occurrences and verse alignment work offline for all tokenized books with 0 network requests; without the pack, an explicit unavailable state appears; measured pack size ≤10 MB gzip (design estimate ~6.6 MB); private translations remain device-local; PWA/Safari tests pass | Offline Playwright/WebKit tests, pack size measurement |
| AC-O2 | Accessibility and responsive UI | No new Word Study controls to validate | All new controls keyboard operable with visible focus and accessible names; original-language text carries language attributes and readable direction/size; no critical automated accessibility violations and manual screen-reader check recorded; usable at 320px mobile and desktop widths with no content loss; WCAG 2.1 AA contrast | Accessibility tests, manual check record, viewport tests |
| AC-O3 | Performance budgets | No search/alignment UI to measure | Local search and paginated occurrence queries p95 <300 ms; client-side alignment of a 30-token verse <100 ms on a representative device; measured baseline recorded with hardware/browser and sample size | Performance log in the phase report |
| AC-O4 | Release readiness | Vercel bundle inclusion unverified; 1 skipped lexical shape test | Full mandatory release regression and `Production release gate` pass; Vercel preview proves the lexical database is packaged and Word Study works (or exposes an explicit unavailable state with an alert); no skipped mandatory checks; docs updated with final measured numbers | CI run, preview deployment check, documentation diff |

## 12. Representative Hebrew, Aramaic, and Greek test cases

These cases are the minimum gold set for LX2–LX6. Current behavior is
measured on the LX1 snapshot; expected behavior is the 1.0 target.

### 12.1 Passage and token cases

| ID | Language | Passage / token | Current measured behavior (LX1) | Expected LX 1.0 behavior | Target phase |
| --- | --- | --- | --- | --- | --- |
| HB-1 | Hebrew | Genesis 1:1, word 2: `בָּרָא`, H1254 | `complete`; morphology `HVqp3ms` decoded (verb, Qal, perfect, 3ms); stored H1254 present | Primary entry H1254 with source attribution; morphology explanation "Qal perfect 3ms"; concordance keyed by H1254 (54 stored token occurrences today) and navigation opens Genesis 1:1 word 2; no unrelated homograph mixed as primary | LX2/LX3 |
| HB-2 | Hebrew | Psalm 23:6, word 3: `וָ/חֶסֶד`, lemma `חֶסֶד`, H2617 | `complete`; morphology `HC/Ncmsa` decoded (noun, common, masculine, singular, absolute); translation lookup `hesed` fails while `checed` finds H2617; H2617 stored on 251 tokens | Both `hesed` and `checed` find H2617; lemma search works pointed/unpointed; concordance shows H2617 occurrences deterministically; verified sense/semantic range shown with citation and uncertainty, not a totality claim | LX2/LX3/LX5 |
| HB-3 | Hebrew | Psalm 51:3, word 1: `חָנֵּנִי`, H2603; English Psalm 51:1 | `complete` with mixed entries `[H2603, H2604, H2605]`; morphology `HVqv2ms/Sp1cs` unknown; English Psalm 51:1 is inconsistent with token verse 3 | English Psalm 51:1 resolves through the verse map to token Psalm 51:3 (not to the superscription at token 51:1); entry list separates homographs and makes H2603 primary; morphology decoded as verb with 2ms imperative + 1cs suffix; concordance works | LX2/LX3 |
| HB-4 | Hebrew | 1 Chronicles 2:3, word 8: `ל֔/וֹ`, lemma `l` | `unavailable` (no lexicon entry for `l`); token has no Strong's and empty `normalized_lemma`, hidden from validator counts | Token classified as prefix/preposition-with-pronoun-suffix (or resolved to a verified entry) with visible status and no fabricated Strong's; counted in coverage; verse remains navigable | LX2 |
| HB-5 | Hebrew | English Malachi 4:1 and Joel 2:28 vs token Malachi 3:19 and Joel 3:1 | Both English lookups `unavailable`; token Malachi 3:19 has 26 tokens, token Joel 3:1 has 18 tokens | Verse map resolves English Malachi 4:1 → Malachi 3:19 and Joel 2:28 → Joel 3:1; both open Word Study and token picker with original-language text | LX2 |
| AR-1 | Aramaic | Daniel 2:4, word 5: `מַלְכָּ/א`, H4430 | `complete`; reported as `language='hebrew'`; morphology code `ANcmsd/Td`; entries `[H4430, H4427, H4428, H4429, H4431, H4432]`; gloss "a king" duplicates H4428 | `language='aramaic'`; morphology decoded as Aramaic noun, common, masculine, singular, determined; primary H4430 from an Aramaic entry (distinct from Hebrew H4428); homographs separated; Aramaic search and concordance work | LX2/LX3 |
| AR-2 | Aramaic | Daniel 7:1, word 1: `בִּ/שְׁנַת`, H8140 | `complete`; reported `hebrew`; Aramaic code `AR/Ncfsc` decoded as noun, feminine, singular, construct; H8140 has 7 stored occurrences | `language='aramaic'`; same decoded morphology with Aramaic labeling; Aramaic entry H8140; concordance opens Daniel 7:1 word 1 | LX2/LX3 |
| AR-3 | Aramaic | Ezra 4:8, word 2: `בְּעֵל`, H1169 | `complete`; reported `hebrew`; entries `[H1169, H1166, H1167, H1168]` | `language='aramaic'`; primary H1169 with homographs separated; Aramaic label visible; search and occurrences work | LX2/LX3 |
| AR-4 | Aramaic | Daniel 2:9, word 23: `לִ/י`, lemma `l`; aggregate: 97 unresolved Aramaic tokens | `unavailable` (no lexicon entry for `l`); counted in the 5,977 hidden Hebrew rows | Aramaic prefix/pronoun token resolved or classified in Aramaic path; 100% of 4,948 Aramaic tokens classified; no Aramaic token reported as Hebrew | LX2 |
| GK-1 | Greek | John 1:1, word 5: `λόγος`, G3056 | `complete` via lemma; token `strongs_number = NULL`; morphology `N-NSM` decoded | Stored Strong's G3056 from verified mapping; primary entry G3056; noun nominative masculine singular explanation; search `λόγος`, `logos`, and G3056; concordance includes John 1:1 word 5 and opens the reader there | LX2/LX3 |
| GK-2 | Greek | John 1:3, word 10: `ἕν` (stored lemma `εἰς`; numeral "one") | `complete` but wrong primary `G1519` (preposition); entries `[G1519, G1520]`; lemma lookup for `εἰς` mixes 2,096 tokens | Stored Strong's G1520 and primary entry G1520 (numeral "one", adjective; morphology `A-NSN`); G1519 search excludes it; G1520 search includes it; no silent lemma-first resolution | LX2/LX3 |
| GK-3 | Greek | John 3:16, word 5: `θεός`, G2316 | `complete` via lemma; stored Strong's NULL; morphology `N-NSM` decoded | Stored G2316; primary entry G2316; noun nominative masculine singular explanation; concordance/search work and exclude homonym errors | LX2/LX3 |
| GK-4 | Greek | Matthew 6:8, word 5: `οἶδεν`, lemma `οἶδα` | `unavailable`: no lexicon entry resolved for `οἶδα`; morphology code `V-3XAI-S--` | Saved verified mapping resolves to G1492 (`εἴδω`) with recorded mapping provenance; morphology decoded and explained; if any token remains unmapped, show explicit source-gap status with lemma; never a fake definition | LX2 |
| GK-5 | Greek | Revelation 22:21, word 2: `χάρις`, G5485 | `complete` via lemma; stored Strong's NULL; morphology `N-NSF` decoded | Stored G5485; primary entry G5485; noun nominative feminine singular explanation; end-of-canon navigation works and KJV Revelation 22:21 maps to this token verse | LX2/LX3 |
| GK-6 | English selection | John 1:1, selected English "Word" (from KJV or a device-local translation) | `ambiguous` with all 17 Greek tokens listed in order; no ranking, confidence, or alignment; no translation text sent except the selected word | LX4 ranked candidate tokens (pos 5 and pos 8 `λόγος`, with gloss/lemma/Strong's), explicit mapping basis, and user confirmation; if ambiguous, user chooses; device-local translation text never leaves the browser | LX4 |
| AL-1 | Alignment | Greek `ὁ` and Hebrew `אֵת` omitted in an English translation; Hebrew `בְּ/רֵאשִׁית` → "In the beginning"; John 1:1 `λόγος` appears at positions 5 and 8 both rendered "Word" | No alignment exists | One-to-many and many-to-one links represented as token sets ↔ word spans; omitted tokens labelled `omitted`; repeated token instances disambiguated by candidates and confirmation; never inferred from English position (English KJV word 5 is "the", not `λόγος`) | LX4 |
