# LX2 Lexical Data Integrity and Normalization Report

This report records the LX2 implementation on `feature/lexicon-v1-readiness`.
It uses [`lexicon-v1-readiness-audit.md`](lexicon-v1-readiness-audit.md) as the
baseline authority and does not change CKL scholarly content, research
discovery, or private translation storage.

## Implementation summary

- **Schema v3** (`framework/lexical/schema.py`): adds source provenance fields
  (`license_url`, `redistribution_status`, `content_hash`, `retrieved_at`),
  exact lemma identity (`normalized_lemma_exact`), token/form status fields
  (`strongs_source`, `resolution_status`, `resolution_reason`), `verse_map`,
  and `lexical_builds`; includes in-place migration from v2 local databases.
- **Aramaic support**: Open Scriptures Hebrew Lexicon `xml:lang="arc"` entries
  are imported as `aramaic` (653 entries); OSHB tokens with `A` morphology are
  imported as `aramaic` (4,948 tokens). Original surface forms, morphology
  code/JSON, source IDs, and references are preserved. The OSHB `lemma`
  attribute is a Strong's/prefix code; the database stores the resolved entry
  lemma plus the token Strong's number. Acceptance review clarified this because
  it is not a verbatim copy of the OSHB lemma attribute. Shared H numbers
  resolve to the source-recorded entry language without changing token
  language.
- **Greek Strong's mapping**: new
  `framework/lexical/tools/import_greek_strongs.py` imports only MACULA Greek's
  `strong` attribute at exact `(book, chapter, verse, position)` from pinned
  `Clear-Bible/macula-greek` `8423afe47b9e8f24b7772e808af45c7159a6fe7e`.
  Compound Strong's values and zero values are explicit `source_gap` rows with
  reasons; no mappings are inferred from English position.
- **Word forms**: new `framework/lexical/tools/build_word_forms.py`
  deterministically rebuilds `word_forms` from distinct token tuples with
  stable `form-<sha1[:20]>` IDs and representative provenance/status.
- **Identity and normalization**: added
  `normalize_lemma_identity()` preserving Hebrew points and Greek accents
  (including Greek Extended precomposed vowels) so distinct lemmas never merge,
  while keeping broader search normalization. Hebrew/Aramaic transliteration
  lookup accepts bounded aliases (`hesed` and `checed` find H2617).
- **Morphology**: rewrote Hebrew/Aramaic slash-segment decoding (prefixes,
  Aramaic stems, noun state, pronominal/definite-article suffixes) and Greek
  MorphGNT decoding (fixed-width and legacy compact forms). All tokens decode.
- **Unresolved tokens**: every token/form has `resolution_status`
  (`resolved`, `prefix_or_particle`, or `source_gap`) and an optional reason.
  No lexicon entries or Strong's numbers were fabricated.
- **Versification**: new `framework/lexical/tools/import_verse_map.py` imports
  1,971 OSHB WLC/KJV exception rows. Runtime resolves Psalm 51:1 to token
  Psalm 51:3, Joel 2:28 to Joel 3:1, and Malachi 4:1 to Malachi 3:19.
- **Tooling**: added `framework/lexical/tools/coverage_report.py`; rewrote
  `validate_lexicon.py` to check provenance, statuses, language coverage,
  unclassified tokens, full-corpus thresholds, and pinned 40-character source
  revisions on full databases.
- **Overlapping implementations**: `bhf_agent/lexicon` now reuses canonical
  normalization/identity and delegates runtime queries to
  `framework.lexical.repository`. Its legacy CKL fixture branch remains only
  for backwards test/tool compatibility and is not selected by default paths.
- **Packaging**: `vercel.json` now includes `framework/lexical/**`; Dockerfile
  clones and pins all five source repositories (including MACULA Greek), runs
  all imports and word-form build, and validates strictly. The committed
  `framework/lexical/database/lexicon.sqlite.gz` archive is rebuilt; local
  `lexicon.sqlite` stays ignored. Documentation and database README were
  aligned with the actual packaging behavior.

## Measured baseline vs post-change coverage

### Dictionary entries by language

| Language | Baseline | Post-change |
| --- | ---: | ---: |
| Hebrew | 8,674 | 8,021 |
| Aramaic | 0 | 653 |
| Greek | 5,523 | 5,523 |
| **Total** | **14,197** | **14,197** |

The total is unchanged; 653 entries previously counted as Hebrew are now
source-supported Aramaic entries. No entries were added or removed.

### Verse tokens by language and status

Baseline tokens: 444,339 (306,785 stored as Hebrew, including the 4,948
Aramaic tokens; 137,554 Greek).

| Language | Tokens | Stored Strong's | Resolved | `prefix_or_particle` | `source_gap` | Morphology decoded |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Hebrew | 301,837 | 295,957 (98.0519%) | 295,957 | 5,880 | 0 | 100.0% |
| Aramaic | 4,948 | 4,851 (98.0396%) | 4,851 | 97 | 0 | 100.0% |
| Greek | 137,554 | 137,547 (99.9949%) | 137,547 | 0 | 7 | 100.0% |
| **Total** | **444,339** | **438,355 (98.65%)** | **438,355** | **5,977** | **7** | **100.0%** |

Validator `resolution_status_counts` aggregates `verse_words` and derived
`word_forms` (573,839 resolved, 6,629 `prefix_or_particle`, 12 `source_gap`);
the table above is token-only (444,339 rows).

- **Language correction**: all 4,948 Aramaic tokens are now labelled
  `aramaic`; Hebrew tokens are 301,837.
- **Unresolved reduction**: baseline 7,829 unresolved tokens consisted of 5,977
  prefix tokens hidden from classification and 1,852 Greek lemma-only tokens.
  Post-change, 5,977 are explicit `prefix_or_particle` (5,880 Hebrew, 97
  Aramaic) and only 7 remain `source_gap` (all Greek), a reduction of 7,822
  source-gap tokens (99.91%). Every token is classified; 100% are resolved or
  classified, 438,355 resolved (98.65%).
- **Greek source gaps (7 tokens)**: five compound Strong's values
  (`1537+4053`, `5228+1537+4053`, `1417+3461`) and two source values of `0`.
  Each has `resolution_reason` (`compound_form:...` or
  `mapping_missing:source_value=0`); no entry or Strong's number was invented.
  The validator reports token totals against `verse_words` (7 unresolved
  lemma-only tokens) and records 5 derived `word_forms` rows separately in its
  per-table breakdown.
- **Shared H numbers**: 316 Aramaic tokens resolve to a source-recorded Hebrew
  entry sharing the H number, and 6 Hebrew tokens resolve to a source-recorded
  Aramaic entry. Reasons record `shared_strongs_entry_language:<language>`;
  token language remains source-supported.
- **Morphology**: baseline Hebrew POS 84.4% (258,961/306,785) and 47,824
  Hebrew unknown codes; 602 Aramaic unknown codes; Greek 100%. Post-change,
  Hebrew (301,837), Aramaic (4,948), and Greek (137,554) morphology decoding
  is 100%, with zero unknowns.

### Word forms

| Metric | Baseline | Post-change |
| --- | ---: | ---: |
| `word_forms` rows | 0 | 136,141 |
| Hebrew forms | 0 | 112,153 |
| Aramaic forms | 0 | 3,326 |
| Greek forms | 0 | 20,662 |

Rebuilding `word_forms` twice produces identical counts and stable
`form-<sha1[:20]>` source word IDs. Lookup by pointed/unpointed surface form
returns matching occurrences with status; lookup by `hesed` and `checed`
returns H2617.

### Source provenance

Post-change `lexical_sources` contains six sources, all with 40-character
pinned revisions, license, license URL, attribution, redistribution status,
content hash, and import/retrieval timestamps:

| Source | Pin | License / recorded terms |
| --- | --- | --- |
| Open Scriptures Hebrew Lexicon | `21c9add13bc727d3a951361778e97e3ff7afd1ce` | CC BY 4.0; underlying BDB/Strong's text public domain; attribution `Open Scriptures Hebrew Bible Project` |
| Open Scriptures Greek Lexicon | `0acd2f251c2d35ff8db2dece4e0593979d3ac223` | Public-domain Strong's Greek Dictionary (1890) text; XML prologue at pin states `Public Domain -- Copy Freely`; repository has no LICENSE file (build script GPL 3.0); retained, not expanded |
| OSHB | `3d15126fb1ef74867fc1434be1942e837932691f` | CC BY 4.0; attribution required |
| MorphGNT SBLGNT | `aaed91e57c8e4a8dc9a2383e129ca5e75fe6393d` | Morphology CC BY-SA 3.0; SBLGNT text subject to SBLGNT EULA |
| MACULA Greek SBLGNT Strongs Mapping | `8423afe47b9e8f24b7772e808af45c7159a6fe7e` | CC BY 4.0; attribution `MACULA Greek Linguistic Datasets, available at https://github.com/Clear-Bible/macula-greek/`; mapping field only |
| OSHB VerseMap | `3d15126fb1ef74867fc1434be1942e837932691f` | CC BY 4.0; attribution required |

STEPBible was evaluated locally but not imported or expanded. The acceptance
review corrected the earlier statement that the Greek XML edition has no
license statement: the file prologue at the pinned revision states `Public
Domain -- Copy Freely`. The repository still has no LICENSE file, and the XML
edition wrapper terms remain unconfirmed beyond that prologue; the source row
keeps the earlier conservative wording.

## Verified regression fixtures

The new `tests/test_lexicon_lx2.py` covers both small fixtures and the
packaged corpus. Verified gold cases include:

- **Hebrew**: Genesis 1:1 word 2 `בָּרָא` → H1254, Qal perfect 3ms; Psalm 23:6
  word 3 `וָ/חֶסֶד` → H2617 with noun/common/masculine/singular/absolute and
  `hesed`/`checed` lookup; Psalm 51:3 word 1 `חָנֵּנִי` → H2603 verb imperative
  2ms with 1cs suffix, primary list `[H2603]` separated from homographs;
  English Psalm 51:1 maps to token Psalm 51:3 and resolves H2603;
  1 Chronicles 2:3 word 8 `ל֔/וֹ` is classified `prefix_or_particle` with
  `prefix_token_without_strongs:l` and no fabricated Strong's.
- **Aramaic**: Daniel 2:4 word 5 `מַלְכָּ/א` → `language="aramaic"`, H4430,
  Aramaic noun common masculine singular determined, homograph H4431 separated
  from Hebrew H4428; Daniel 7:1 word 1 → H8140 Aramaic noun feminine singular
  construct; Ezra 4:8 word 2 → H1169 resolved; Daniel 2:9 word 23 `לִ/י`
  classified `prefix_or_particle`.
- **Greek**: John 1:1 word 5 `λόγος` → G3056; John 1:3 word 10 `ἕν` → G1520
  primary (G1519 separated as homograph, never primary); John 3:16 word 5
  `θεός` → G2316; Matthew 6:8 word 5 `οἶδεν`/`οἶδα` → G1492 with MACULA
  provenance and perfect active indicative morphology; Revelation 22:21 word 2
  `χάρις` → G5485.
- **Versification**: Joel 2:28 resolves to token Joel 3:1 (18 ambiguous tokens);
  Malachi 4:1 resolves to token Malachi 3:19 (26 ambiguous tokens); English
  Psalm 51:1 resolves to token Psalm 51:3.
- **Normalization**: exact identity keeps `εἰς`/`εἷς` and `חָנַן`/`חֲנַן`
  separate while search normalization remains accent/point-insensitive.
- **Integrity**: validator strict fails missing provenance; coverage report
  emits per-language counts; source-gap/prefix reasons remain visible.

## LX2 acceptance review (2026-12-26)

This review covered commits `9fa3b530` (LX1 audit documentation) and `0d7443d4`
(LX2 implementation) on `feature/lexicon-v1-readiness` in the dedicated
lexicon worktree. The research-category worktree was not touched.

**Verdict: not accepted for LX3. The feature branch was not pushed.** Several
acceptance checks failed, and redistribution eligibility for the generated
SQLite archive is not established. Commit `0d7443d4` already contains a newly
generated 69,190,286-byte `framework/lexical/database/lexicon.sqlite.gz`; that
new generated data must not be pushed to the public repository until the
license and acceptance blockers below are resolved.

### 1. MACULA Greek mapping validation

Independent parsing of the pinned MACULA Greek lowfat XML at
`8423afe47b9e8f24b7772e808af45c7159a6fe7e` and the pinned MorphGNT SBLGNT
texts at `aaed91e57c8e4a8dc9a2383e129ca5e75fe6393d` produced these results:

- **Extracted Strong's values match MACULA:** all 137,547 stored Greek Strong's
  values equal MACULA's `strong` attribute at the same reference and position;
  there are 0 value mismatches. The 7 non-simple values are the explicit
  `source_gap` rows listed in section 3 below.
- **Tokenisation and surface identity:** all 137,554 database Greek tokens match
  MorphGNT source surface forms and morphology codes exactly (0 mismatches),
  and all 137,554 match MACULA references and positions. Surface forms differ
  from MACULA `normalized` on 1,238 tokens before normalisation (elision
  apostrophes/punctuation only) and on 0 tokens after the existing script
  normalisation.
- **Edition/tokenisation difference:** MACULA at the pin contains 137,741 `w`
  tokens; MorphGNT at the pin contains 137,554. The extra 187 MACULA tokens are
  John 7:53–8:11 (the pericope adulterae), which is absent from the pinned
  MorphGNT texts and therefore from the database. Word Study returns no Greek
  tokens for those verses. MACULA also sources SBLGNT from a different upstream
  commit; this edition difference must be documented or reconciled before using
  the database as a complete Greek token set.
- **Lemma compatibility:** 317 of the 137,554 Greek tokens differ from the
  MorphGNT source lemma because the importer stored the dictionary entry lemma
  instead (for example `οὕτω(ς)` → `οὕτω`, `βαπτιστής` → `Βαπτιστής`). Of the
  137,547 mapped tokens, 124,036 match the
  assigned Greek entry lemma exactly, 1,338 match after script/accent
  normalisation, and **12,173 tokens (597 distinct token-lemma/Strong's pairs)**
  have an entry lemma that differs from the token lemma. Most are expected
  Strong's inflection-specific numbers (for example `λέγω` → G2036 `ἔπω`,
  `εἰμί` → G2076 `ἐστί`), but notable pairs need source review, including 490
  `αὐτός` tokens mapped to G848 `αὑτοῦ` (for example Matthew 1:18!19, where
  MACULA itself records lemma `ἑαυτοῦ` and strong `848` for surface `αὐτούς`)
  and rare name/variant pairs. MACULA's own lemma/strong pair was preserved, but
  the import did not verify lemma compatibility.
- **Identity guard gap:** `import_greek_strongs.py` matches tokens only by
  reference and `(book, chapter, verse, position)`. It never checks MACULA's
  token surface form or lemma agreement with the token. The independent check
  found 0 surface misalignments at the current pins, but **reference and
  position alone do not establish lexical identity**. An automated surface-form
  and lemma-compatibility guard is required before this mapping can be
  accepted as identity-verified.

**Result: mapping extraction and tokenisation pass independent checks; lemma
compatibility and the missing identity guard do not pass acceptance as
written.**

### 2. Prefix/particle classification (5,977 tokens)

Independent parsing of the pinned OSHB `wlc` XML read 306,785 tokens and found
exactly 5,977 tokens with no numeric lemma part. All 5,977 match the database
`prefix_or_particle` rows one-for-one (5,880 Hebrew, 97 Aramaic), and 0
non-prefix tokens are hidden as unresolved. Every token's lemma parts are in
the bounded prefix/particle set (`l`, `b`, `m`, `c/l`, `c/b`, `c/m`, `k`,
`s/l`, `i`, `i/l`, `m/l`); none has a Strong's number or lexicon entry. Two
prefix tokens have no slash in their surface form (`לך`, `הֲ`), and both are
legitimate bound preposition/interrogative particles rather than unresolved
lexical entries.

**Result: pass.** The 5,977 tokens are legitimate non-dictionary prefix or
particle tokens, not undiscovered lexical entries. The 5 derived `word_forms`
`source_gap` rows correspond to the 5 distinct Greek gap tuples; the 7 token
gaps are correctly 7 token rows.

### 3. Seven Greek source gaps

Independent MACULA parsing found exactly 7 tokens with compound, zero, or
empty `strong` values. The database rows and reasons match the source exactly:

| Reference | Surface | MACULA `strong` | Database reason |
| --- | --- | --- | --- |
| Mark 14:31 word 3 | `ἐκπερισσῶς` | `1537+4053` | `compound_form:1537+4053` |
| Luke 3:33 word 6 | `Ἀρνὶ` | `0` | `mapping_missing:source_value=0` |
| Ephesians 3:20 word 7 | `ὑπερεκπερισσοῦ` | `5228+1537+4053` | `compound_form:5228+1537+4053` |
| 1 Thessalonians 3:10 word 4 | `ὑπερεκπερισσοῦ` | `5228+1537+4053` | `compound_form:5228+1537+4053` |
| 1 Thessalonians 5:13 word 4 | `ὑπερεκπερισσοῦ` | `5228+1537+4053` | `compound_form:5228+1537+4053` |
| Revelation 9:16 word 8 | `δισμυριάδες` | `1417+3461` | `compound_form:1417+3461` |
| Revelation 18:13 word 4 | `ἄμωμον` | `0` | `mapping_missing:source_value=0` |

No other compound or zero mappings occur at the pin, and no lexicon entry or
Strong's number was invented for these rows.

**Result: pass.**

### 4. Licenses and redistribution eligibility at exact pins

Licenses were checked against the local clean source checkouts at the pins used
by `Dockerfile` and by the built database:

| Source | Pin | Evidence at pin | Redistribution finding |
| --- | --- | --- | --- |
| Open Scriptures Hebrew Lexicon | `21c9add13bc727d3a951361778e97e3ff7afd1ce` | `readme.md`: CC BY 4.0, credit `Open Scriptures Hebrew Bible Project`; no LICENSE file in tree | Attribution matches the database; acceptable with attribution |
| Open Scriptures Greek Lexicon | `0acd2f251c2d35ff8db2dece4e0593979d3ac223` | no repository LICENSE/README; `strongsgreek.xml` prologue states `Public Domain -- Copy Freely`; `build.pl` header GPL 3.0 | File-level public-domain statement exists; repository-level XML edition wrapper and GPL script boundary remain to be documented; do not expand |
| OSHB (morphhb) and OSHB VerseMap | `3d15126fb1ef74867fc1434be1942e837932691f` | `LICENSE.md`: CC BY 4.0, exact attribution phrase `Original work of the Open Scriptures Hebrew Bible available at https://github.com/openscriptures/morphhb` | Committed archive records the exact phrase; `Dockerfile` overrides it with `Open Scriptures Hebrew Bible Project`, so a Docker-built database would not carry the required wording |
| MorphGNT SBLGNT | `aaed91e57c8e4a8dc9a2383e129ca5e75fe6393d` | `README.md`: SBLGNT text subject to SBLGNT EULA (link); morphology/lemmatisation CC BY-SA 3.0 | SBLGNT license page checked 2026-12-26 currently returns CC BY 4.0, but morphology is **CC BY-SA 3.0 share-alike** |
| MACULA Greek SBLGNT Strongs Mapping | `8423afe47b9e8f24b7772e808af45c7159a6fe7e` | `LICENSE.md`: CC BY 4.0, exact attribution `MACULA Greek Linguistic Datasets, available at https://github.com/Clear-Bible/macula-greek/`; component notices for SBLGNT, MARBLE, Berean, Cherith | Database records the exact attribution and imports only the `strong` field; underlying component notices should be preserved |

**Redistribution blocker:** the generated SQLite database and `.gz` archive
combine MorphGNT morphology/lemmatisation (CC BY-SA 3.0 share-alike) with the
other sources. The repository's `LICENSE-CONTENT` applies CC BY 4.0 to
`framework/` and does not provide a CC BY-SA 3.0-compatible notice or license
for the generated database/archive. In addition, the archive itself embeds no
license/attribution file; source attribution exists only in database metadata
and documentation. Therefore **redistribution eligibility of the generated
SQLite database and compressed archive is not established**. The newly
generated archive must not be pushed until a compliant composite license and
attribution notice are approved. The Greek XML license wording in the original
report was also corrected above: the XML prologue does state public domain.

**Result: fail / blocked.**

### 5. Size, packaging, Vercel, and Docker findings

Measured before and after LX2:

| Artifact | Before (commit `9fa3b530^`) | After (`0d7443d4`) | Change |
| --- | ---: | ---: | ---: |
| `lexicon.sqlite.gz` | 39,946,432 bytes | 69,190,286 bytes | +29,243,854 bytes (+73.2%) |
| Expanded `lexicon.sqlite` | 162,750,464 bytes | 326,868,992 bytes | +164,118,528 bytes (+100.8%) |
| SHA-256 of `.gz` | `76c393b666aa292f245b728cd04f5d0cde668556b21046405e6ccff6250ea0ff` | `9c0299358c5c9625d0b0bd98d3667ec30fb084db0316eacea2eceaeca4267847` | — |

The expanded committed archive matches local `.bhf-data/lexicon.sqlite`
(SHA-256 `b070583e484115e5cfb043c05aa73eef63217e1ea4011b5f5cabdb95695f560a`).

- **Vercel packaging:** `vercel.json` now includes `framework/lexical/**`, so
the function bundle carries the 69,190,286-byte compressed archive. As checked
on 2026-12-26, the standard Python function bundle limit is 500 MB
uncompressed (increased from 250 MB in February 2026) and writable `/tmp` is
limited to 500 MB. The 326,868,992-byte expanded database uses about 65% of
`/tmp` and leaves about 173 MB. On a stale-schema rematerialisation in a reused
`/tmp`, the old v2 database (162,750,464 bytes) plus the new temporary file
(326,868,992 bytes) would peak at about 490 MB, close to the 500 MB limit.
- **Cold start:** local Python extraction of the packaged archive into a
temporary directory took 0.619 s and produced 326,868,992 bytes. Hosted Vercel
cold-start latency, memory, and `/tmp` behavior were not measured; every cold
function instance must extract the archive before the first lexical query, and
`maxDuration` is 60 s.
- **Local deployment risk:** `.gitignore` ignores `*.sqlite` (including
`framework/lexical/database/lexicon.sqlite`), but `.vercelignore` does not
exclude that nested uncompressed file. A CLI deployment of a working tree that
contains the uncompressed database could add 326,868,992 bytes to the bundle
and exceed the bundle limit. The packaging tests check inclusion of the `.gz`
but do not check this nested ignore rule or bundle size.
- **Docker build:** `docker build` was run locally and exited 0. It cloned the
five pinned revisions, ran all imports and the word-form build, passed strict
validation (`14,197` entries, `6` sources, `444,339` verse words, `136,141` word
forms, `0` unresolved Strong's, `7` lemma-only gaps), and passed smoke checks
2/2. The build is not byte-for-byte reproducible: the database stores import,
retrieval, and build timestamps and source-file paths, the base image uses the
mutable tag `python:3.12-slim`, and the `Dockerfile` OSHB/VerseMap attribution
override differs from the committed archive as noted in section 4. Hosted
Vercel preview deployment was not performed.

**Result: packaging mechanics pass, but Vercel hosted behavior is unverified,
storage headroom is tight, Docker attribution/reproducibility defects remain,
and one packaging test fails (see section 7).**

### 6. Versification and textual differences

`wlc/VerseMap.xml` at the pin contains 1,978 `<verse>` rows: 1,971 `full` and
7 `partial`. The importer stores only the 1,971 `full` rows; the 7 `partial`
rows are silently dropped because their `!a`/`!b` suffixes do not match the
reference regex. Dropped rows: 1 Kings 18:34!a ↔ 18:33!b, 1 Kings 20:3!a ↔
20:2!b, 1 Kings 22:21!b ↔ 22:22!a, 1 Kings 22:44 ↔ 22:43!b, Isaiah 63:19!b ↔
64:1, Psalm 13:6!a ↔ 13:5, and Psalm 13:6!b ↔ 13:6.

The runtime also contains a direct-token shortcut in
`WordStudyService._token_reference`: when an English reference has direct
tokens and at most one map row, it returns the direct token reference instead
of the mapped token. Measured on the packaged database, this affects **1,829
distinct English references** where the map row and direct token diverge (out
of 1,837 mapped rows whose direct reference also has tokens). Examples:
1 Chronicles 6:1 maps to token 5:27 but the service returns token 6:1; English
Psalm 51:2 maps to token 51:4 but the service returns token 51:2 (a
superscription); English Psalm 51:3 maps to token 51:5 but the service returns
token 51:3 (which is English 51:1's text). Four English references map to two
token verses (Psalm 51:1, 52:1, 54:1, 60:1); the service picks the last
candidate unconditionally rather than resolving from the selected word. The 7
partial rows fall back to identity, producing false equivalences for their
references (for example 1 Kings 18:33/34, 20:2/3, 22:21/22, 22:43/44, Isaiah
64:1, Psalm 13:5/6).

**Result: fail.** The mapping records source-supported `full` rows correctly,
but runtime resolution assigns false equivalences for most mapped English
references, drops partial mappings without a status, has no explicit
no-equivalent/partial/ambiguous mapping state, and still lacks full
translation coverage. Versification must be corrected before LX3.

### 7. Regression tests run for acceptance

- Lexical, packaging, deployment-focused suite:
  `tests/test_lexicon_lx2.py`, `tests/test_lexical_engine.py`,
  `tests/test_study_actions.py`, `tests/canonical_library/test_lexicon.py`,
  `tests/test_vercel_packaging.py`, `tests/test_vercel_startup.py`,
  `tests/test_docker_compose.py`, `tests/test_release_management_workflows.py`,
  `tests/test_project_dependencies.py`, and
  `tests/test_optional_offline_pack_runtime.py` → **91 passed, 1 warning, 10
  subtests passed**.
- Broader backend/deployment suite (20 files, including `test_web_app.py`,
  `test_vercel_ckl_index.py`, `test_tyndale_vercel_provisioning.py`,
  `test_cold_start_diagnostics.py`, `test_security_hardening.py`,
  `test_full_release_regression_workflow.py`, and lexical onboarding/importers)
  → **282 passed, 63 skipped, 1 failed**.
- **Failure:**
  `tests/test_vercel_ckl_index.py::test_vercel_config_runs_source_build_and_includes_ckl_and_tyndale_runtime_inputs`
  asserts the old exact `includeFiles` set and fails because LX2 added
  `framework/lexical/**`. The validate workflow runs `pytest -q` over the full
  suite, so this branch would fail CI. The LX2 verification note that existing
  tests pass was incomplete.
- `python tools/validate.py framework/` → OK — 94 modules valid.
- Strict `validate_lexicon --strict` on the expanded committed archive → valid:
  14,197 entries, 6 sources, 444,339 verse words, 136,141 word forms, 0
  unresolved Strong's, 7 unresolved lemma-only tokens (5 derived word forms).
- `smoke_lexicon` on the expanded committed archive → Passed 2/2.
- `coverage_report` confirmed 5,977 `prefix_or_particle` tokens and 7 `source_gap`
  tokens; morphology decoded 100% for Hebrew, Aramaic, and Greek.
- `docker build` → exit 0 with strict validation and smoke checks passing.

### 8. Additional limitations and data notes

- Hebrew/Aramaic resolved token rows store the resolved dictionary entry lemma,
  not the raw OSHB `lemma` attribute (which is a Strong's/prefix code). Greek
  resolved rows store the MorphGNT lemma except for the 317 tokens replaced by
  the entry lemma. This affects "original lemma preserved" claims and must be
  documented or corrected.
- The 7 Greek source gaps are correctly explicit, but 5 compound values could
  only be resolved with a verified multi-Strong's/token-splitting design; none
  should be inferred.
- `word_forms` rebuild is deterministic and traceable: 136,141 rows, stable
  `form-<sha1[:20]>` IDs, no duplicate IDs, and every form maps to a token
  tuple; 5 forms are `source_gap` and 652 are `prefix_or_particle`.
- No CKL scholarly content, research discovery, or private translation storage
  was changed by the reviewed commits.
- Hosted Vercel preview, production deployment, and browser/UI behavior were
  not exercised in this environment.

## Acceptance status

**Not accepted. LX3 must not start until the acceptance blockers above are
resolved and the redistribution eligibility question is cleared.** Previously
satisfied implementation-scope items remain verified: measured coverage by
language, Aramaic language correction, explicit prefix/particle and source-gap
classification, deterministic word-form population, provenance fields and
pinned revisions, and no changes to CKL scholarly content or private data. The
outstanding items are: failing packaging regression test, Greek mapping
identity/lemma guard and anomaly review, versification false equivalences and
partial mappings, MorphGNT CC BY-SA composite licensing for the generated
archive, Docker attribution/reproducibility corrections, and hosted Vercel
size/cold-start verification.

## Verification run

- `python -m pytest -q tests/test_lexicon_lx2.py tests/test_lexical_engine.py tests/test_study_actions.py tests/canonical_library/test_lexicon.py tests/test_vercel_packaging.py tests/test_vercel_startup.py`
  → 74 passed, 1 warning, 10 subtests passed.
- `python -m pytest -q tests/test_docker_compose.py tests/test_release_management_workflows.py tests/test_project_dependencies.py tests/test_optional_offline_pack_runtime.py`
  → 17 passed.
- `python tools/validate.py framework/` → OK — 94 modules valid.
- `python -m framework.lexical.tools.validate_lexicon --strict` on the built
  database → valid: 14,197 entries, 6 sources, 444,339 verse words, 136,141
  word forms, 0 unresolved Strong's, 7 unresolved lemma-only tokens.
- `python -m framework.lexical.tools.smoke_lexicon` → Passed 2/2.

Not run in this environment: full repository test suite (a broader 20-file
backend/deployment subset was run during acceptance and reported 1 failure as
recorded above), live Vercel preview deployment, and hosted browser behavior.
A local Docker image build was run during acceptance and exited 0; the Docker
image was not compared row-for-row with the committed archive before local disk
cleanup.

## Remaining blockers

1. **Failing packaging regression test**:
   `tests/test_vercel_ckl_index.py::test_vercel_config_runs_source_build_and_includes_ckl_and_tyndale_runtime_inputs`
   must be aligned with the added `framework/lexical/**` include pattern; the
   validate workflow runs the full suite.
2. **Greek mapping acceptance**: add an automated MACULA token surface/lemma
   identity guard (reference and position alone are insufficient), review the
   12,173 lemma-incompatible tokens/597 pairs (notably 490 `αὐτός` → G848
   `αὑτοῦ` tokens), and resolve the 187-token John 7:53–8:11 edition difference
   between MACULA and the pinned MorphGNT source or document it as an explicit
   coverage gap.
3. **Versification correctness**: stop the runtime from preferring direct token
   references over valid `verse_map` rows; handle the 1,829 affected English
   references, the four multi-mapped Psalm references, and the 7 dropped
   `partial` rows with explicit states; do not assign false equivalences.
4. **Redistribution eligibility**: the generated SQLite database and `.gz`
   archive combine MorphGNT morphology/lemmatisation under CC BY-SA 3.0
   share-alike with CC BY 4.0/public-domain sources. Add a compliant composite
   license/attribution notice for the archive (and correct the `Dockerfile`
   OSHB/VerseMap attribution override to the `LICENSE.md` wording) before
   pushing newly generated data. `LICENSE-CONTENT` (CC BY 4.0) is not enough
   for the share-alike morphology layer.
5. **Hosted Vercel verification**: hosted preview deployment and cold-start
   measurement were not performed. The archive grew to 69,190,286 bytes
   compressed and 326,868,992 bytes expanded; verify `/tmp` 500 MB headroom,
   extraction time, and function bundle size (standard Python limit 500 MB as
   of 2026-12-26). Exclude the untracked nested uncompressed
   `framework/lexical/database/lexicon.sqlite` from CLI deployments or add a
   guard.
6. **Docker reproducibility**: the build succeeds with strict validation, but
   timestamps, source-file paths, attribution overrides, and the mutable
   `python:3.12-slim` tag prevent byte-for-byte reproducibility; pin and
   normalise these before claiming reproducible builds.
7. **Greek XML edition license**: the XML prologue at the pin states `Public
   Domain -- Copy Freely`, but the repository has no LICENSE file and the build
   script is GPL 3.0. Preserve this evidence and obtain review before expanding
   use. Alternative Greek lexicon sources need license clearance first.
8. **Seven Greek source gaps**: five compound Strong's values and two zero
   mappings from MACULA remain explicit `source_gap` rows. Resolving them
   requires another verified source mapping; guessing is disallowed.
9. **Full versification coverage**: `verse_map` stores only the 1,971 OSHB
   exception rows; runtime falls back to identity for other references. Full
   31,103-row per-translation coverage and explicit no-equivalent rows were
   not generated. Thirty-two KJV/ASV references have no SBLGNT token (textual
   omission or numbering), and token Revelation 12:18 has no direct English
   equivalent.
10. **Lexical depth**: senses, semantic domains, and expanded roots are not
    imported; entries show Strong's gloss data only. This requires license
    clearance and belongs to LX5.
11. **Deferred product features**: redesigned Word Study UI and translation
    alignment remain intentionally out of scope for LX2.

## Recommended LX3 scope

1. **Search and concordance API/UI**: use language + Strong's / exact lemma /
   bounded transliteration indexes; expose deterministic pagination and
   occurrence navigation; show source attribution and token status/reason.
2. **Homograph and primary-entry UX**: display primary entry separately from
   homograph alternatives; ensure G1519 never appears under G1520 or vice
   versa.
3. **Versification completion**: generate explicit per-translation mapping
   rows and no-equivalent records for all KJV/ASV references (including the 32
   textually omitted/numbered references) and token verses.
4. **Status surfacing**: make `prefix_or_particle` and `source_gap` visible in
   token pickers and word-study results without fabricating definitions.
5. **Controlled source-gap resolution**: add another verified, license-cleared
   Greek mapping source only after provenance review; keep explicit gaps if no
   source resolves them.
6. **Regression expansion**: add browser/API tests for the gold Hebrew, Aramaic,
   and Greek passages and packaged `.gz` deployment behavior once a preview
   environment is available.
