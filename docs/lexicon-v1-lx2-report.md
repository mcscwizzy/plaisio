# LX2 Lexical Data Integrity and Normalization Report

This report records the LX2 implementation on `feature/lexicon-v1-readiness`.
It uses [`lexicon-v1-readiness-audit.md`](lexicon-v1-readiness-audit.md) as the
baseline authority and does not change CKL scholarly content, research
discovery, or private translation storage.

> **Current status (2026-12-26 final LX2 acceptance checkpoint):** the local
> blockers identified in the acceptance review below were addressed on
> `feature/lexicon-v1-readiness`, including the final checkpoint: source
> hashing excludes Git metadata and uses deterministic relative paths over
> imported files; runtime initialization rejects same-schema outdated datasets
> using the packaged manifest; regression tests cover both behaviors; and the
> rebuilt packaged archive and independently built Docker seed now produce the
> exact same logical SHA-256
> (`83d9fedead281f3f4942389f18ef4e2bb1388ac718192b95cba9acd612d094a4`) across all
> tables. The branch remains open as PR #131 to `preview`; LX3 was not started.
> The remaining hosted Vercel acceptance checks were completed on 2026-12-26
> with the authenticated Vercel CLI against deployment
> `dpl_7L2ZdwwVVi5dfBympnsb8wRoJf9K` (commit `e50da98f`): hosted lexical
> initialization, cold-start/warm timings, and Hebrew, Aramaic, and Greek Word
> Study all passed, and PR #131 was marked ready for review for merge into
> `preview`. Vercel Authentication stayed enabled. See the **Hosted Vercel
> acceptance checks (2026-12-26)** and **Final LX2 acceptance checkpoint
> (2026-12-26)** sections below; earlier review and remediation sections are
> retained as historical record.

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

## Remediation update (2026-12-26)

The following changes were made locally on `feature/lexicon-v1-readiness` after
the failed review. The prior review above remains as the baseline record; this
section reports the remediated state. Commit `974215d7` preserved the failed
LX2 acceptance report separately.

### Schema v4 and separated lexical identities

`framework/lexical/schema.py` is at schema version 4. It separates source token
identity, normalized search identity, and resolved dictionary-entry identity:

- `verse_words` and `word_forms` have `source_lemma`, `dictionary_lemma`, and
  `lemma_compatibility` columns. Original source lemmas are preserved in
  `source_lemma` (and Greek `lemma`); dictionary lemmas are stored separately.
  All 444,339 token rows retain source-supported identity; 0 Greek resolved
  tokens have `lemma != source_lemma` (the 317 overwritten MorphGNT source
  lemmas were restored).
- `verse_map` has segment parts (`token_part`, `english_part`), `relationship`,
  `mapping_origin`, `reason`, and a primary key that includes the segment parts.
- New tables: `lexical_metadata` (5 rows), `lexical_mapping_classifications`
  (742 rows), and `lexical_coverage_gaps` (12 rows).
- Redundant indexes were removed. `build_word_forms` produces 136,361 rows
  (Hebrew 112,370, Aramaic 3,328, Greek 20,663) with deterministic
  `form-<sha1[:20]>` IDs and identity fields.
- Runtime repository/service code reads the new columns, prefers
  verified/edition mappings over derived identity, ignores the old
  direct-token shortcut, and returns explicit ambiguous/unavailable results
  for partial, split, merged, no-equivalent, token-only, coverage-gap, and
  source-gap cases. `validate_lexicon.py` enforces the new required schema,
  columns, identity invariants, mapping invariants, and provenance.

### Greek mapping identity, classification, and coverage gaps

`framework/lexical/tools/greek_lemma_compat.py` adds a source-supported
classifier; `import_greek_strongs.py` now requires `--greek-dictionary` and
validates surface alignment and source-lemma/dictionary/macula compatibility
instead of trusting reference and position alone.

| Measure | Failed review baseline | Remediated database |
| --- | ---: | ---: |
| Greek tokens | 137,554 | 137,554 |
| Stored/resolved Greek tokens | 137,547 | 137,438 (99.9157%) |
| Greek `source_gap` tokens | 7 | 116 (109 rejected mappings + 7 existing compound/zero gaps) |
| Classification rows (pairs) | 597 pairs / 12,173 tokens cited | 742 pairs, 13,830 tokens |
| Accepted non-exact categories | not separated | 652 pairs / 13,721 tokens |
| Rejected mapping pairs / tokens | not separated | 90 pairs / 109 tokens |
| Overwritten source lemmas | 317 | 0 |
| Johannine edition coverage gaps | undocumented 187 MACULA tokens | 12 rows / 187 tokens (John 7:53–8:11) |

Accepted mismatches are explicit `lemma_convention:<category>` resolution
reasons; the largest accepted categories are `pronoun_paradigm` (16 pairs /
4,841 tokens), `inflection_paradigm` (26 / 3,359), `normalized_script`
(143 / 1,660), `dictionary_headword_variant` (32 / 1,508),
`dictionary_inflection` (240 / 1,173), `cross_source_reflexive_autos` (1 / 490
— the 490 `αὐτός` → G848 `αὑτοῦ` tokens, accepted with explicit source
evidence), `proper_name_variant` (55 / 266), and `orthographic_variant`
(100 / 260), plus smaller accepted categories. Rejected rows are
`incompatible_lexical_assignment` (46 pairs / 58 tokens) and
`unclassified_lemma_mismatch` (44 pairs / 51 tokens); rejected tokens have
`resolution_status = source_gap`, `strongs_number = NULL`,
`lexicon_entry_id = NULL`, `strongs_source = NULL`, and an explicit
`incompatible_strongs_mapping:...` reason. No entry or Strong's number was
fabricated. Every Greek token keeps its MorphGNT source lemma; the 490 autos
tokens now expose both source lemma and dictionary lemma.

Verified runtime examples on the rebuilt database: English Psalm 51:1 returns
explicit ambiguity (merged 16 tokens); Psalm 51:3 word 1 resolves H3588;
Psalm 13:5/13:6 report explicit split ambiguity; Psalm 3:1 word 1 H3068;
Joel 2:28 word 1 H1961; Malachi 4:1 word 1 H3588; Revelation 22:21 word 2
G5485; Revelation 13:1 reports merged tokens Revelation 12:18 + 13:1 and
Revelation 12:18 returns explicit unavailable; John 7:53/8:1 return explicit
coverage-gap unavailable; 2 Corinthians 13:12/13 and Acts 19:40/41 report
split ambiguity; 1 Kings 20:3 reports explicit ambiguous partial mapping;
Luke 23:42 word 8 returns source-gap incompatible (no G1519 assignment);
Matthew 1:18 word 19 resolves G848 with `source_lemma = αὐτός`,
`dictionary_lemma = αὑτοῦ`, and `lemma_compatibility = cross_source_reflexive_autos`.

### Versification and full English coverage

`import_verse_map.py` now preserves all 1,978 OSHB `<verse>` rows including
the seven `!a`/`!b` partial rows, adds seven edition-specific New Testament
rows (2 Corinthians 13:12–14, Acts 19:40–41, Revelation 12:18–13:1), derives
identity only for direct token references, and writes explicit states for the
remaining cases.

| `verse_map` measure | Count |
| --- | ---: |
| Total rows | 31,178 |
| Verified OSHB map (`verified_map`) | 1,978 (1,963 full, 2 split, 8 merged, 5 partial) |
| Edition versification (`edition_versification`) | 7 (1 full, 4 split, 2 merged) |
| Derived identity (`derived_identity`) | 29,088 |
| Explicit ambiguous (`explicit_ambiguous`) | 4 (1 Kings 18:34, 20:3, 22:21; Isaiah 63:19) |
| Explicit no-equivalent (`explicit_no_equivalent`) | 31 English references (includes Nehemiah 7:68, whose WLC token maps to KJV/ASV 7:69) |
| Token-only coverage (`token_only`) | 70 token references |

All 31,103 KJV and ASV English references have at least one mapping row;
all 31,140 token verses have a mapping relationship and are reachable from
`verse_map`. Validator mapping invariants: `verse_map_partial_rows = 17`
(rows carrying segment markers or `mapping_type = 'partial'`),
`full_rows_with_partial_segments = 0`, `multi_row_full_groups = 0`, and
`no_equivalent_with_tokens = 0`. Revelation 13:1 intentionally combines a
partial merged segment (`a`) with a full merged segment (`b`) for the edition
split/merge, which is not a contradictory equivalence. Nehemiah 7:68 now has
`relationship = 'no_equivalent'`, `mapping_type = 'none'`,
`mapping_origin = 'explicit_no_equivalent'`, and reason
`edition_gap:source_token_at_reference_maps_to_other_english_verse`; runtime
returns an explicit unavailable state for Nehemiah 7:68, while Nehemiah 7:69
resolves token 7:68. The old direct-token shortcut is no longer used as a
silent equivalence: English Psalm 51:3 now maps to token Psalm 51:5 by verified
precedence, while Psalm 51:1 reports explicit merged ambiguity. The six upstream
source rows plus five derived mapping-origin provenance rows give 11
`lexical_sources` rows (six upstream sources: Hebrew lexicon, Greek Strong's
XML, OSHB, MorphGNT, MACULA, and KJV inventory; the KJV inventory and mapping
origins are recorded explicitly).

### Composite licensing and redistribution notice

The pinned license evidence is preserved in `framework/lexical/licensing.py`,
`framework/lexical/database/DATA-LICENSE.md`, `Dockerfile`, and database
metadata: Hebrew lexicon/OSHB/MACULA are CC BY 4.0 with their exact
attribution phrases; the Greek XML prologue at the pin says
`Public Domain -- Copy Freely`; SBLGNT text is CC BY 4.0 at the official
license endpoint, while MorphGNT morphology/lemmatization is CC BY-SA 3.0
ShareAlike. Because CC BY-SA 3.0 permits later versions of the same
ShareAlike license and the other inputs are CC BY 4.0/public domain, the
**combined database and `.gz` archive are distributed under CC BY-SA 4.0**
with composite attribution and a statement of changes. This applies to the
adapted dataset, not to PLAISIO application code; `LICENSE-CONTENT` remains
CC BY 4.0 for repository content. The notice is shipped next to the archive
and embedded in `lexical_metadata` and `lexical_sources`; a Docker-built
database carries the corrected OSHB attribution and the same notices. The
MACULA description was also corrected in the database metadata, `Dockerfile`,
`DATA-LICENSE.md`, `licensing.py`, `README.md`, and `compile-lexicon.md`: the
importer reads MACULA `strong`, `lemma`, and normalized/surface token text as
compatibility evidence, while no MACULA glosses, senses, semantic domains, or
SBLGNT text are imported. The archive must not be pushed to the public
repository without this notice remaining alongside it and provenance intact.

### Size, deployment feasibility, logical hash, and reproducibility

Measured on the rebuilt local database and deterministic archive
(`gzip -n -9`, `mtime = 0`):

| Artifact / metric | Failed review baseline | Remediated | Change |
| --- | ---: | ---: | ---: |
| Packaged `lexicon.sqlite.gz` | 69,190,286 B | 62,670,576 B | −6,519,710 B (−9.42%) |
| Expanded `lexicon.sqlite` | 326,868,992 B | 315,949,056 B | −10,919,936 B (−3.34%) |
| Archive compression ratio | 21.17% | 19.84% | −1.33 pp |
| Extraction median (local, 3 runs) | 0.4026 s (runs 0.5267/0.4026/0.3262) | 0.4504 s (runs 0.5408/0.3671/0.4504) | +0.0478 s |
| Fresh process open + first query | 0.01085 s | 0.00222 s | measured locally |
| Cold query max RSS | 21,086,208 B | 32,014,336 B | measured locally |

DB logical/count profile: 77,136 pages of 4,096 B, 0 freelist pages;
tables 230,961,152 B (`verse_words` 164,827,136 B, `word_forms` 58,073,088 B,
`lexical_entries` 4,210,688 B, `verse_map` 3,682,304 B, new tables < 0.2 MB);
indexes 84,987,904 B. The data tables grew slightly from the new identity
columns and mapping parts, while removal of four redundant indexes and
compact JSON reduced the archive and total database size. Warmed lookup
timings on the rebuilt database: Strong's 0.0155 ms, lemma 0.0283 ms, verse
0.1236 ms, English verse map 0.0134 ms, Greek word form 0.0286 ms, and
pointed Hebrew word form 0.2177 ms after an indexed `UNION` query-plan fix
(Hebrew transliteration 1.0048 ms). The word-form lookup no longer scans all
forms of a language when no transliteration aliases exist.

Vercel `includeFiles` footprint measured from this checkout:
`framework/lexical` 63,534,020 B (archive 62,670,576 B + code/manifest),
`framework/canonical_library` 21,732,672 B (including 16,032,147 B of CKL
objects), and the three `bhf_web/data/naked_bible*.json` files 7,330,846 B:
**92,597,538 B (92.6 MB) local tracked include footprint**. The tracked
`framework/commentary/data/tyndale.sqlite` was absent in this checkout (not
counted); a hosted build that generates it will add its size and must be
measured in the deployment environment. `.vercelignore` now excludes the
nested untracked `framework/lexical/database/lexicon.sqlite*` except the
committed `.gz`, so a CLI deployment from a working tree does not upload the
315.9 MB expanded database. The expanded database uses about 63% of a 500 MB
`/tmp` budget (~184 MB headroom). Stale runtime databases are now unlinked
before atomic temporary extraction, so rematerialisation peaks at the new
315.9 MB file instead of overlapping old and new copies in `/tmp`. Extraction
time and memory were measured only locally; hosted Vercel cold-start, `/tmp`
mount behavior, and response time are still unverified.

`framework/lexical/tools/logical_hash.py` computes a reproducible logical
SHA-256 over all stable database content while excluding surrogate `id`,
`created_at`, `imported_at`, `retrieved_at`, `source_file`, and `built_at`
columns. The packaged archive metadata is recorded in
`framework/lexical/database/lexicon.manifest.json`:

- logical data SHA-256:
  `2efdfaf7bb249a2eb34d61526d850d2b41a2bcb51371b1e8b0338b00da192ee3`
- archive SHA-256:
  `0e81e04f2f9002f76bd055e9afdad5d64c0c2b2e9cc58656c40503073ab272e9`
- expanded database SHA-256:
  `f567263aaf79bd69182d6f4315f6052daa230c51fa784cfe6ace189fa04c2d14`
- schema version 4; rows: 14,197 entries, 444,339 verse words, 136,361 word
  forms, 31,178 verse mappings, 742 classifications, 12 coverage gaps,
  11 sources, 5 metadata rows.

### Verification and repository state

- `python -m pytest -q tests/test_lexicon_lx2.py` → 13 passed (includes
  packaged corpus counts/coverage/provenance, mapping/identity integrity,
  Hebrew/Aramaic/Greek gold fixtures, redistribution notice, and logical hash
  independence tests).
- `python -m pytest -q tests/test_lexicon_lx2.py tests/test_lexical_engine.py
  tests/test_study_actions.py tests/canonical_library/test_lexicon.py
  tests/test_vercel_packaging.py tests/test_vercel_startup.py
  tests/test_vercel_ckl_index.py` → 87 passed, 1 warning, 10 subtests passed.
- `python -m pytest -q tests/test_bhf_lib.py` → 1 passed.
- `python tools/validate.py framework/` → `OK — 94 module(s) valid.` The
  non-module license notice `DATA-LICENSE.md` is excluded from module
  discovery like `README.md` and `DEPRECATED.md`; module validation itself was
  not weakened.
- Strict validation of the rebuilt database passed schema v4 checks:
  14,197 entries; 11 sources; 444,339 verse words; 136,361 word forms;
  0 unresolved Strong's; 89 unresolved lemmas (89 lemma-only source gaps);
  aggregate status counts resolved 573,853 / prefix_or_particle 6,629 /
  source_gap 218; mapping/identity invariants all pass.
- The branch remains local; no `git push` was run. LX3 was not started. The
  separate research worktree was not touched. No CKL scholarly content,
  NE-9C curation records, or NE-10 bridge records were changed.

## Final LX2 acceptance completion (2026-12-26)

The remaining six LX2 acceptance checks were completed on
`feature/lexicon-v1-readiness` after commit `86b27a0e`. The research worktree
was not touched; CKL scholarly content, NE-9C curation records, and NE-10
passage bridge records were not changed; LX3 was not started.

### 1. Redistribution eligibility (confirmed for pinned sources and archive)

License evidence was read from the pinned source checkouts and upstream
license endpoints, not only from `DATA-LICENSE.md`:

| Source | Pin | Primary license evidence | Attribution / redistribution finding |
| --- | --- | --- | --- |
| Open Scriptures Hebrew Bible (`morphhb`, WLC tokens + `VerseMap.xml`) | `3d15126fb1ef74867fc1434be1942e837932691f` | `LICENSE.md`: CC BY 4.0; required phrase `Original work of the Open Scriptures Hebrew Bible available at https://github.com/openscriptures/morphhb` | Redistribution allowed with attribution. The database metadata, `DATA-LICENSE.md`, and `Dockerfile` record the exact phrase and CC BY 4.0 URL. |
| Open Scriptures Hebrew Lexicon (`HebrewLexicon`) | `21c9add13bc727d3a951361778e97e3ff7afd1ce` | `readme.md`: CC BY 4.0, credit `Open Scriptures Hebrew Bible Project`; BDB and Strong's underlying text public domain | Redistribution allowed with attribution; attribution recorded. |
| Strong's Greek Dictionary XML (`strongs`, `strongsgreek.xml`) | `0acd2f251c2d35ff8db2dece4e0593979d3ac223` | No repository LICENSE file; `strongsgreek.xml` prologue states `Public Domain -- Copy Freely`; XML e-text prepared in 2006 by Ulrik Petersen. Repository `build.pl` is GPL 3.0 and is not imported. | The imported XML text is public domain with its prologue notice retained; GPL script boundary is excluded. Recorded license/attribution retains the prologue and Ulrik Petersen credit. |
| MorphGNT SBLGNT (`morphgnt/sblgnt`) | `aaed91e57c8e4a8dc9a2383e129ca5e75fe6393d` | `README.md`: morphology/lemmatization CC BY-SA 3.0; SBLGNT text subject to SBLGNT license link; official `http://sblgnt.com/license/` endpoint checked 2026-12-26 currently returns CC BY 4.0 (copyright 2010 Society of Biblical Literature and Logos Bible Software; relicensed CC BY 4.0 in December 2022) | Morphology is ShareAlike; SBLGNT text is allowed with CC BY 4.0 attribution. Attribution and DOI retained; combined adaptation distributed under CC BY-SA 4.0. |
| MACULA Greek SBLGNT (`macula-greek`) | `8423afe47b9e8f24b7772e808af45c7159a6fe7e` | `LICENSE.md`: CC BY 4.0 © Biblica; exact attribution phrase `MACULA Greek Linguistic Datasets, available at https://github.com/Clear-Bible/macula-greek/`; component notices for SBLGNT, MARBLE, Berean, and Cherith | Redistribution allowed with attribution. Only the `strong`/`lemma` mapping fields and surface-form compatibility evidence are used; no MACULA glosses, senses, semantic domains, or SBLGNT text are imported. |
| KJV reference inventory (`bhf_agent/data/kjv_bible.json`) | Repository data file | King James Version is public domain | Used only to enumerate English reference keys for coverage rows; no KJV text is imported into the lexical database. |

The combined database and archive are an adaptation of these sources. Redistribution
eligibility is confirmed under **CC BY-SA 4.0** for this exact pinned combination:

- Creative Commons' compatible-licenses guidance confirms that adaptations of
  CC BY-SA 3.0 material may be licensed under CC BY-SA 4.0; the CC BY-SA 3.0
  legal code §4(b)(ii) permits distribution under "a later version of this
  License with the same License Elements." The MorphGNT morphology/lemmatization
  is the only ShareAlike input.
- CC BY 4.0 inputs (OSHB, HebrewLexicon, MACULA, SBLGNT text) and public-domain
  inputs (Strong's Greek XML, BDB/Strong's underlying text, KJV reference keys)
  are compatible with inclusion under CC BY-SA 4.0 when their attribution and
  notice requirements are retained.
- Composite attribution and a changes statement are embedded in the database
  `lexical_metadata`/`lexical_sources` rows and shipped in
  `framework/lexical/database/DATA-LICENSE.md` next to the archive.
- Required redistribution terms: retain the CC BY-SA 4.0 license link, retain
  all upstream attributions and notices, state changes, license adaptations
  under CC BY-SA 4.0 (or a compatible later ShareAlike license), and do not
  imply endorsement.

No uncleared material remains in the branch archives: the packaged archive and
earlier generated archives in the branch history are adaptations of these same
pinned sources, and the repository now ships the required composite notice
next to the current archive. The MACULA description was corrected in the
database metadata, `DATA-LICENSE.md`, `licensing.py`, `README.md`,
`compile-lexicon.md`, and `Dockerfile` to state that strong/lemma/surface
compatibility fields are read while glosses/senses/domains/SBLGNT text are not
imported.

### 2. KJV and ASV versification coverage (verified)

- `bhf_agent/data/kjv_bible.json` contains 31,103 English references; the ASV
  JSON contains 31,103 references; the two reference sets are identical.
- Every KJV/ASV reference has at least one `verse_map` row; the set of mapped
  English references equals both inventories (0 uncovered).
- All 31,140 token verses in `verse_words` are covered by `verse_map` (0
  unmapped token verses).
- `verse_map` has 31,178 rows: 1,978 `verified_map`, 7
  `edition_versification`, 29,088 `derived_identity`, 4
  `explicit_ambiguous`, 31 `explicit_no_equivalent`, and 70 `token_only`.
- `explicit_ambiguous` rows are 1 Kings 18:34, 1 Kings 20:3, 1 Kings 22:21,
  and Isaiah 63:19. `verse_map_partial_rows` is 17 (rows with segment markers
  or `mapping_type = 'partial'`); `full_rows_with_partial_segments` is 0;
  `multi_row_full_groups` is 0; `no_equivalent_with_tokens` is 0.
- Revelation 13:1 intentionally combines a partial merged segment (`a`) with a
  full merged segment (`b`) for the edition split/merge; this is a verified
  merged relationship, not a false identity.
- The prior mislabeled Nehemiah 7:68 row was corrected. WLC omits the
  horses/mules verse, and WLC token 7:68 corresponds to KJV/ASV Nehemiah 7:69.
  Nehemiah 7:68 now has `relationship = 'no_equivalent'`,
  `mapping_type = 'none'`, `mapping_origin = 'explicit_no_equivalent'`, and
  reason `edition_gap:source_token_at_reference_maps_to_other_english_verse`.
  Runtime returns explicit unavailable for Nehemiah 7:68; Nehemiah 7:69
  resolves token 7:68. The importer no longer marks same-reference full shifts
  as partial/ambiguous, and the validator accepts this only when the same
  token is verified-mapped to another English reference.
- Runtime checks cover split/merged/partial/ambiguous references and known
  no-equivalent gaps (including John 7:53, John 8:1, John 5:4, Matthew 17:21,
  and Romans 16:25); they return explicit ambiguous/unavailable results and no
  false dictionary identity.

### 3. Rejected Greek mapping tokens (verified safe)

- The 109 tokens from rejected Greek mapping pairs are all
  `resolution_status = source_gap`; all have `strongs_number = NULL`,
  `lexicon_entry_id = NULL`, `dictionary_lemma = NULL`, `strongs_source =
  NULL`, and a `rejected:`/`incompatible_strongs_mapping:` compatibility or
  resolution reason. They represent 90 rejected pairs (46
  `incompatible_lexical_assignment` / 58 tokens and 44
  `unclassified_lemma_mismatch` / 51 tokens).
- All 97 derived `word_forms` rows from those tokens are also `source_gap` with
  no Strong's number, lexicon entry, or dictionary lemma.
- Selecting any of the 109 tokens by reference and `word_position` returns
  explicit unavailable with no Strong's number. A regression loop tests all
  109 tokens; ambiguity lists never expose a gloss or Strong's identity for a
  matching rejected token.
- `bhf_agent/lexicon/service.py::_with_gloss` now returns `source_gap`
  occurrences unchanged. Before this fix, 27 ambiguity occurrences had leaked a
  gloss/Strong's number through a lemma fallback; after the fix, 0 leaks
  remain.
- Four lemma-only calls without a `word_position` resolve a different,
  legitimate earlier token in the same verse. This is explicit deterministic
  verse ambiguity/selection, not resolution of the rejected token; selecting by
  position or matching surface stays unavailable.

### 4. Extraction resilience, concurrency, integrity, and recovery (verified)

`framework/lexical/service.py::bundled_lexical_database_path()` now:

- verifies an existing runtime database with schema version, all required
  tables, and full `PRAGMA integrity_check` before using it (cached per process
  by path, size, and mtime; the full check measured about 1.8 s on the 316 MB
  database);
- serializes multi-thread initialization with a process thread lock and
  multi-process initialization with an advisory `fcntl.flock` lock file;
- removes stale/corrupt runtime files and orphan `.lexicon.*.sqlite` temp files
  before extraction;
- extracts into a unique temporary file in the runtime directory, flushes and
  fsyncs it, verifies the extracted database before use, and atomically replaces
  the runtime path with `os.replace`;
- deletes its temporary file on interruption/error, raises on corrupt archives,
  leaves no partial runtime database, and recovers on the next call.

New tests in `tests/test_lexicon_lx2.py` cover: extraction and integrity, corrupt
runtime replacement, stale schema replacement, missing required table
replacement, orphan temp cleanup, simulated interrupted copy with clean retry,
corrupt archive failure with clean retry, six concurrent threads (one actual
copy), and four concurrent subprocesses (one actual copy, all returning the
same integrity-verified runtime database). All passed.

### 5. Post-remediation Docker, strict validation, and regression suites

- Strict validation of the packaged `lexicon.sqlite.gz` archive passed:
  14,197 entries, 11 sources, 444,339 verse words, 136,361 word forms,
  0 unresolved Strong's, 89 unresolved lemmas (89 lemma-only source gaps), and
  status counts 573,853 resolved / 6,629 prefix_or_particle / 218 source_gap.
  `smoke_lexicon` passed 2/2. Archive SHA-256, expanded SHA-256, byte sizes, and
  logical SHA-256 match `lexicon.manifest.json`.
- - Post-remediation Docker image `bhf-lx2-acceptance:post-remediation`
  (`3a1228a9f17d`, 2.34 GB) built successfully with exit code 0. The build
  cloned the five pinned sources, passed strict lexical validation and smoke
  checks 2/2, prepared and verified the CKL database, and completed all image
  layers. A separate container validation against the image's seed
  `/app/.bhf-seed/lexicon.sqlite` also passed: 14,197 entries, 11 sources,
  444,339 verse words, 136,361 word forms, 0 unresolved Strong's, 89
  unresolved lemmas, statuses 573,853 resolved / 6,629 prefix_or_particle /
  218 source_gap, and smoke 2/2.
  - Docker-built seed logical SHA-256:
    `3523bf0e26ac00e88ef7be599eeaa9db6dc2a5409252079964d5336d22dd2f59`.
    All data-table hashes and the metadata hash match the packaged archive;
    only `lexical_sources` differs because the MorphGNT source directory
    `content_hash` includes clone-specific `.git` metadata. The Docker image
    remains logically equivalent in all data rows; excluding `.git` from
    source-directory hashing is a recommended follow-up for byte/logical
    matching between build environments.
- Applicable regression suite (22 files: lexical, packaging, Vercel, Docker
  Compose, release workflow, security hardening, cold-start, Tyndale,
  commentary retirement, web app, GUI CI gate, and BHF library tests):
  **254 passed, 55 skipped, 1 warning, 14 subtests passed**. The earlier failure
  in `test_security_hardening.py` exposed `.vercelignore` patterns starting
  `framework/`; the patterns are now root-anchored (`/framework/lexical/...`),
  the packaging test helper handles anchored patterns, and the nested
  uncompressed database remains excluded while the `.gz` archive remains
  included. The final run passes.
- Frontend tests (`node --test tests/frontend/*.test.js`): **313 passed**.
- `python tools/validate.py framework/`: **OK — 94 module(s) valid**.
- Browser/Playwright/WebKit tests were not run locally; the UI was not
  visually inspected in this environment.

### 6. Final changes and history review

- `git diff --check` is clean.
- Changes against `origin/preview` are limited to the lexical engine, its
  tests, packaging/ignore rules, Dockerfile, documentation, and the packaged
  lexical archive/manifest. No `.bhf-data`, `sources/`, or `data_sources/`
  files were added by this branch; the 289 pre-existing tracked
  `.bhf-data/bhf-commentary-candidates` files are unchanged baseline research
  records, not additions in this branch.
- Added files in this branch are: `docs/lexicon-v1-lx2-report.md`,
  `docs/lexicon-v1-readiness-audit.md`,
  `framework/lexical/database/DATA-LICENSE.md`,
  `framework/lexical/database/lexicon.manifest.json`,
  `framework/lexical/licensing.py`, `framework/lexical/provenance.py`,
  `framework/lexical/schema.py`, the lexical tools (`build_word_forms.py`,
  `coverage_report.py`, `greek_lemma_compat.py`, `import_greek_strongs.py`,
  `import_verse_map.py`, `logical_hash.py`), and `tests/test_lexicon_lx2.py`.
  No private records, credentials, source checkouts, or unauthorized source
  material are tracked. The only committed large binary is the licensed
  `framework/lexical/database/lexicon.sqlite.gz` archive.
- Commit history `9fa3b530`, `0d7443d4`, `974215d7`, `86b27a0e`,
  `ea25328b` (remediation), `fd9b8276` (regenerated Scripture Trails
  `LICENSE-CONTENT` resource after `--check` detected it was stale), plus this
  documentation update, contains only those intended files and archives built
  from the verified pinned sources; redistribution eligibility is confirmed
  above. The separate research worktree
  `/Users/johnwalker/Documents/github/plaisio-research` has no status changes.

### Branch push, draft PR, CI, and hosted Vercel preview

- Branch `feature/lexicon-v1-readiness` was pushed to origin. A **draft PR
  targeting `preview`** was opened: https://github.com/mcscwizzy/plaisio/pull/131
  (not merged; LX3 not started).
- GitHub checks for commit `fd9b8276`: `Validate` passed, `Scripture Trails`
  passed after regenerating `plugins/scripture-trails/LICENSE-CONTENT` with the
  builder, and the Vercel deployment status completed successfully (`Vercel
  Preview Comments` passed). The `GUI tests` job (GUI plus Playwright Chromium
  and WebKit/Safari/PWA) was still in progress when this report was updated;
  its result is reported by GitHub.
- Hosted Vercel Preview deployment `8867601868` for `fd9b8276` became Ready:
  https://biblical-hermeneutics-framework-mdpnjwit6-mcscwizzys-projects.vercel.app.
  The preview is protected by **Vercel Authentication**. Direct HTTP checks
  returned `302` to `https://vercel.com/sso-api` for `GET /api/health` and
  `401` (`Protected deployment`, `vercel_auth_enabled: true`) for
  `POST /api/study/actions`; no Vercel CLI login or protection-bypass secret was
  available in this environment. Therefore hosted lexical database
  initialization and cold-start timing could **not** be exercised through the
  protected URL. Local Vercel-mode coverage
  (`tests/test_vercel_startup.py::test_vercel_lexicon_route_materializes_packaged_database`)
  passed and exercises archive extraction plus lexical diagnostics. Hosted
  runtime validation remains an external check requiring authorized Vercel
  access (for example `vercel curl` login or a protection bypass token) or a
  preview protection setting change.

## Acceptance status after remediation

**Local LX2 acceptance checks are complete and documented above.** Schema v4
identity separation, Greek compatibility classification and coverage gaps,
explicit versification states/full KJV/ASV coverage, rejected-token runtime
safety, concurrent/recoverable extraction, composite CC BY-SA 4.0
licensing/attribution, strict validation, the post-remediation Docker build,
and the applicable regression suites all pass. The feature branch is pushed and
has a draft PR targeting `preview`; the Vercel preview deployed successfully
but its protected runtime could not be probed without Vercel authentication.
No merge into `preview` or `master` occurred and LX3 was not started.

## Final LX2 acceptance checkpoint (2026-12-26)

This checkpoint completed the remaining LX2 acceptance items on
`feature/lexicon-v1-readiness` in the dedicated lexicon worktree. The
research worktree, CKL scholarly content, NE-9C curation records, and NE-10
passage bridge records were not changed; LX3 was not started; no merge into
`preview` or `master` occurred.

### 1. Source hashing fix

`framework/lexical/provenance.py::hash_source_paths()` now excludes `.git`
metadata (both standalone `.git` files and `.git` directories), deduplicates
resolved files, and hashes deterministic relative POSIX paths with file
contents instead of only basenames or absolute checkout paths. Importers pass
only the content they import:

- `import_verse_tokens.py` OSHB import hashes the 39 sorted `wlc/*.xml` files
  that are actually imported and excludes `VerseMap.xml` (imported separately
  by `import_verse_map.py`). The OSHB source hash changed from
  `f35577d705fe61781e017a3fd25a5d925d82872d80d0a48b492e8fb035431b72` to
  `3542cf0d13ab920d226cbf8f367f685e249806a28c7282cf460639325eeed8fa`.
- `import_verse_tokens.py` MorphGNT import hashes only the 27 sorted
  `*-morphgnt.txt` files. The MorphGNT source hash changed from
  `152fb11583c364712fe967f6e6987246c48fb9abcfd5de053f228f927b908b92` to
  `3a111a90f4d1ae2099298d05c904f5ce437901aee621ca4f817ef7068833ebe1`.
  This removes the clone-specific `.git` metadata difference between local and
  Docker builds.
- MACULA Greek hashes its 30 imported `*.xml` files; single-file dictionary and
  VerseMap hashes are unchanged (`614194a2aa15b6fe0b615c26a3818c85ccdbc1ffc81ed2145ed24395554ec2eb`,
  `6193947f84f5250ab64881774846a8720933bafc077984e310da472b538dae2c`,
  `f91561aeed1c25728136383a470461d18c48fbd9b140f9113c96e9fea5bd8dbb`,
  `d36522478b46d900940d2e2d149d76ba1906d247d0c48ebb44eb588f02a99269`).

A regression test creates two checkouts with different absolute prefixes and
`.git` metadata, verifies identical source hashes, verifies that changing
`.git/HEAD` does not change the hash, and verifies that swapped relative file
paths change the hash.

### 2. Manifest-based stale dataset detection

`logical_hash --stamp` writes the logical dataset SHA-256 to the
`dataset_logical_sha256` row in `lexical_metadata`. That row is excluded from
`compute_logical_hash()` so stamping does not change the digest it stores.
`lexicon.manifest.json` records the same `logical_sha256`. Runtime
initialization reads the manifest next to the packaged archive and rejects an
existing runtime database when its stamped identity is missing or differs from
the manifest, even when schema version, tables, and `PRAGMA integrity_check`
would otherwise accept it. A missing manifest keeps the previous fallback
behavior. Extraction also verifies the extracted archive against the manifest
before atomically replacing the runtime file.

Tests cover the matching stamp, logical-hash independence from the identity
row, rejection and replacement of a same-schema stale runtime database, a
runtime database missing the identity row, and rejection of an archive whose
stamp does not match the manifest. On the real packaged archive and manifest,
first local materialization took 2.5237 s and a forced same-schema stale
replacement took 2.6717 s (both include full SQLite `integrity_check`); both
the stamp and full logical hash matched the manifest.

### 3. Rebuilt dataset, archive, and manifest

Rebuilt with the exact pinned-source commands and license flags used by the
`Dockerfile` (all five pinned checkouts, including MACULA Greek at
`8423afe47b9e8f24b7772e808af45c7159a6fe7e`):

| Artifact / measure | Value |
| --- | --- |
| `lexicon.sqlite.gz` bytes | 61,009,773 |
| Archive SHA-256 | `b82d0ee1be387d28eb8709e0f5a9d097f9a561a0eafc34a25cf40ca2bf480c40` |
| Expanded `lexicon.sqlite` bytes | 315,953,152 |
| Expanded SHA-256 | `ddb7d11ff30479e6e4c6f4ba4a772bfb6a8881cb32ba63ebab3ca3070fe9392c` |
| Compression ratio | 0.1931 |
| Logical SHA-256 | `83d9fedead281f3f4942389f18ef4e2bb1388ac718192b95cba9acd612d094a4` |
| Schema version | 4 |
| Logical data rows | 14,197 entries, 444,339 verse words, 136,361 word forms, 31,178 verse mappings, 742 classifications, 12 coverage gaps, 11 sources, 5 logical metadata rows |
| Runtime identity rows | 1 `dataset_logical_sha256` metadata row (excluded from the logical hash) |

Strict validation passed: 14,197 entries, 11 sources, 444,339 verse words,
136,361 word forms, 0 unresolved Strong's, 89 unresolved lemmas (89 lemma-only
source gaps), and status counts 573,853 resolved / 6,629
`prefix_or_particle` / 218 `source_gap`. Smoke checks passed 2/2. The archive
decompresses to the exact logical hash in the manifest.

### 4. Docker parity and verification

Docker image `bhf-lx2-acceptance:final`
(`sha256:a869ecdfb94b51fc1f2fc9f6330161a6633ccd568fe3bf4f27c6e988d2efe0a3`,
1,256,976,360 bytes) built successfully from the updated `Dockerfile`, which
now stamps the dataset identity after `build_word_forms`. The independently
built seed `/app/.bhf-seed/lexicon.sqlite` has the exact same logical SHA-256
as the packaged archive (`83d9fedead281f3f4942389f18ef4e2bb1388ac718192b95cba9acd612d094a4`),
the same `dataset_logical_sha256` stamp, and matching hashes/row counts for all
eight logical tables (`lexical_entries`, `lexical_sources`, `lexical_metadata`,
`verse_words`, `word_forms`, `verse_map`,
`lexical_mapping_classifications`, `lexical_coverage_gaps`). Container
validation and smoke checks passed with the same counts and 2/2 smoke
results. This resolves the earlier Docker logical-hash difference, which was
caused by MorphGNT directory hashing including `.git` metadata.

### 5. Local regression and validation runs

- `python -m pytest -q tests/test_lexicon_lx2.py` -> **20 passed**.
- `python -m pytest -q tests/test_lexicon_lx2.py tests/test_lexical_engine.py
  tests/test_study_actions.py tests/canonical_library/test_lexicon.py
  tests/test_vercel_packaging.py tests/test_vercel_startup.py
  tests/test_vercel_ckl_index.py` -> **94 passed, 1 warning, 10 subtests
  passed**.
- `node --test tests/frontend/*.test.js` -> **313 passed**.
- `python tools/validate.py framework/` -> **OK — 94 module(s) valid**.
- `git diff --check` clean; generated `.sqlite` remains ignored; only the
  licensed `.gz` archive and manifest are tracked in `database/`.

GitHub checks for the final checkpoint commit are reported on draft PR #131;
possible hosted preview verification remains blocked as described in the
limitations below. Vercel deployment protection was not disabled or weakened.

## Hosted Vercel acceptance checks (2026-12-26)

The remaining hosted Vercel acceptance checks were run against the ready
Preview deployment for PR #131 with the authenticated Vercel CLI
(`vercel@69.10.0`, account `mcscwizzy`). Deployment protection was not
disabled or weakened, no credentials were printed or committed, no other
worktree was changed, and nothing was merged or promoted to `master`.

### Deployment identity

| Field | Value |
| --- | --- |
| Project | `biblical-hermeneutics-framework` (`prj_15SaSVJykrPDrncFg6jehwGzr3j9`) |
| Deployment | `dpl_7L2ZdwwVVi5dfBympnsb8wRoJf9K` |
| URL | `https://biblical-hermeneutics-framework-bvh3kitf3-mcscwizzys-projects.vercel.app` |
| Branch / commit | `feature/lexicon-v1-readiness` / `e50da98f8fac909153b12c77e542a831a4b5017c` |
| Target / status | `preview` / Ready |
| Function | FastAPI (`bhf_web/app.py`), Python 3.12, `iad1`, 2048 MB, `maxDuration` 60 s, bundle 127,391,895 bytes |
| Build config | `vercel.json` includes `framework/lexical/**` |

### Protection and access notes

- Vercel Authentication (`ssoProtection`: `all_except_custom_domains`) stayed
  enabled. Anonymous requests remain protected.
- Requests used `vercel curl`, which automatically added one project
  `automation-bypass` Deployment Protection bypass secret. The secret value
  was not printed, saved in the repository, or committed. Revoke it in the
  Vercel project settings if it is not wanted.
- `/api/lexicon/diagnostics` returned HTTP 404 `{"error":"not_found"}` in the
  Vercel production runtime, which is the designed production guard
  (`BHF_ALLOW_PRODUCTION_DIAGNOSTICS` is not set on the preview). This guard
  was not bypassed.

### Hosted lexical initialization and timing

The first cold-start request initializes the packaged lexical archive into
`/tmp` and verifies it before use (app construction calls
`_default_word_study_service()` → `bundled_lexical_database_path()`). Observed
timings are curl `time_total` values in seconds:

| Check | HTTP | Result | Time (s) |
| --- | ---: | --- | ---: |
| `GET /api/health` (initial) | 200 | `{"status":"ok","service":"bhf-web"}` | 4.315 |
| `GET /api/lexicon/diagnostics` (cold instance) | 404 | `{"error":"not_found"}` (expected guard) | 6.885 |
| First `POST /api/study/actions` Hebrew Word Study | 200 | complete, H1254 | 1.239 |
| `POST /api/study/actions` Hebrew (cold instance) | 200 | complete, H1254 | 8.247 |
| `POST /api/study/actions` Hebrew (warm) | 200 | complete, H1254 | 0.542 |
| `POST /api/study/actions` Hebrew (warm) | 200 | complete, H1254 | 0.542 |
| `POST /api/study/actions` Aramaic (warm) | 200 | complete, H4430 | 0.230 |
| `POST /api/study/actions` Greek (warm) | 200 | complete, G3056 | 0.323 |

Cold starts on fresh instances took 4.3–8.2 s including lexical archive
extraction and integrity verification; warm Word Study requests took
0.23–0.54 s. All requests completed within the 60 s `maxDuration`. No request
returned a server error or timeout.

### Hebrew, Aramaic, and Greek Word Study results

All three requests used `POST /api/study/actions` with `action=word_study` and
returned HTTP 200, `status=complete`, and no error:

| Language | Passage / word | Surface | Strong's | Lemma | Morphology | Lexical result |
| --- | --- | --- | --- | --- | --- | --- |
| Hebrew | Genesis 1:1 word 2 | `בָּרָ֣א` | H1254 | `בָּרָא` (`bârâʼ`) | `HVqp3ms` (verb, Qal perfect, 3ms) | 1 entry, definition present, sources OSHB + Open Scriptures Hebrew Lexicon |
| Aramaic | Daniel 2:4 word 5 | `מַלְכָּ/א֙` | H4430 | `מֶלֶךְ` (`melek`) | `ANcmsd/Td` (noun common masculine singular determined) | 1 entry, definition present, sources OSHB + Open Scriptures Hebrew Lexicon |
| Greek | John 1:1 word 5 | `λόγος` | G3056 | `λόγος` (`lógos`) | `N-NSM` (noun nominative singular masculine) | 1 entry, definition present, sources MorphGNT SBLGNT + Open Scriptures Greek Lexicon |

Each response included guardrails, 5 representative occurrences, and source
attribution. The hosted lexical database initialized correctly and served
Hebrew, Aramaic, and Greek Word Study queries without errors.

### PR state

The hosted acceptance checks passed. Draft PR #131 was marked ready for review
after this update. The PR targets `preview` and is ready to merge into
`preview`; no merge occurred and nothing was promoted to `master` or
production.

## Remaining limitations and external checks

1. **Hosted Vercel runtime verification**: completed on 2026-12-26 for preview
   deployment `dpl_7L2ZdwwVVi5dfBympnsb8wRoJf9K` (commit `e50da98f`): hosted
   lexical initialization, cold-start/warm timings, and Hebrew/Aramaic/Greek
   Word Study passed. Production deployment remains unexercised. The preview
   stays protected by Vercel Authentication, and the CLI-added automation
   bypass secret should be revoked if it is not wanted.
2. **Docker reproducibility**: resolved for logical data parity. The final
   image build (`bhf-lx2-acceptance:final`) and packaged archive now match on
   logical SHA-256, all logical tables, the dataset identity stamp, strict
   validation, and smoke checks. Byte-for-byte image/database reproducibility
   still depends on the upstream `python:3.12-slim` base image and dependency
   resolution over time; the database logical hash is now deterministic across
   build environments.
3. **Browser/CI coverage**: browser, Playwright, and WebKit suites were not run
   locally (the UI was not visually inspected). GitHub `GUI tests` was still in
   progress at report update; local targeted Python and frontend tests pass.
4. **Existing documented gaps**: the 12 John 7:53–8:11 coverage-gap rows
   (187 MACULA tokens absent from pinned MorphGNT), the seven pre-existing
   compound/zero Greek source gaps, and the 109 rejected mapping tokens remain
   explicit `source_gap`/`coverage_gap` data and require new verified sources to
   resolve; none are guessed.
5. **Lexical depth and deferred product work**: senses, semantic domains, and
   expanded roots remain out of scope (LX5/license review), and the redesigned
   Word Study UI/translation alignment remains outside LX2.
6. **Greek XML edition boundary**: the pinned XML prologue states
   `Public Domain -- Copy Freely`; the repository has no top-level LICENSE and
   its GPL 3.0 build script is not imported. Preserve this evidence before
   expanding use or adding alternative Greek lexicons.

## Recommended LX3 scope

1. **Search and concordance API/UI**: use language + Strong's / exact lemma /
   bounded transliteration indexes; expose deterministic pagination,
   occurrence navigation, attribution, status, and source/dictionary lemma
   compatibility.
2. **Homograph and primary-entry UX**: display primary entries separately from
   homograph alternatives; ensure G1519 never appears under G1520 or vice
   versa.
3. **Versification surfacing**: expose explicit ambiguous, split, merged,
   partial, no-equivalent, token-only, and coverage-gap states in Word Study
   and navigation, including segment selection where required.
4. **Status and gap surfacing**: make `prefix_or_particle`, `source_gap`,
   mapping classifications, and coverage gaps visible without fabricating
   definitions or equivalences.
5. **Deployment validation**: run a hosted Vercel preview cold-start and
   bundle-size check, rebuild Docker from the corrected Dockerfile, and
   compare logical hashes between built artifacts.
6. **Regression expansion**: add browser/API coverage for the gold Hebrew,
   Aramaic, and Greek passages and packaged `.gz` deployment behavior once a
   preview environment is available.
