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
  imported as `aramaic` (4,948 tokens). Original surface forms, lemma,
  morphology code/JSON, source IDs, and references are preserved. Shared H
  numbers resolve to the source-recorded entry language without changing token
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
| Open Scriptures Greek Lexicon | `0acd2f251c2d35ff8db2dece4e0593979d3ac223` | Public-domain Strong's Greek Dictionary (1890) text; XML edition license not stated at pin (build script GPL 3.0); retained, not expanded |
| OSHB | `3d15126fb1ef74867fc1434be1942e837932691f` | CC BY 4.0; attribution required |
| MorphGNT SBLGNT | `aaed91e57c8e4a8dc9a2383e129ca5e75fe6393d` | Morphology CC BY-SA 3.0; SBLGNT text subject to SBLGNT EULA |
| MACULA Greek SBLGNT Strongs Mapping | `8423afe47b9e8f24b7772e808af45c7159a6fe7e` | CC BY 4.0; attribution `MACULA Greek Linguistic Datasets, available at https://github.com/Clear-Bible/macula-greek/`; mapping field only |
| OSHB VerseMap | `3d15126fb1ef74867fc1434be1942e837932691f` | CC BY 4.0; attribution required |

STEPBible was evaluated locally but not imported or expanded. The Open
Scriptures Greek XML edition uncertainty is preserved in the source row rather
than replaced with an inferred license claim.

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

## Acceptance status

Satisfied for LX2 scope:

- measured baseline and post-change coverage by language (above);
- source-supported language correction for Aramaic entries and tokens;
- documented unresolved reduction (7,829 → 5,977 explicit prefix/particle plus
  7 explicit source gaps) and remaining gap explanations;
- verified word-form population and lookup;
- preserved source attribution and pinned reproducible imports;
- no changes to CKL scholarly content, research discovery, or private
  translation storage;
- existing lexical, study action, and packaged-runtime tests continue to pass
  after the LX2 updates.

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

Not run in this environment: full repository test suite, Docker image build,
and live Vercel preview deployment.

## Remaining blockers

1. **Hosted Vercel verification**: `vercel.json` and database materialization
   are covered by packaging/startup tests, but a preview deployment cannot be
   performed or inspected from this local worktree environment.
2. **Greek XML edition license**: Open Scriptures Greek XML redistribution terms
   remain unverified at the pin; the existing import is retained without
   expansion. Alternative Greek lexicon sources need license clearance first.
3. **Seven Greek source gaps**: five compound Strong's values and two zero
   mappings from MACULA remain explicit `source_gap` rows. Resolving them
   requires another verified source mapping; guessing is disallowed.
4. **Full versification coverage**: `verse_map` stores only the 1,971 OSHB
   exception rows; runtime falls back to identity for other references. Full
   31,103-row per-translation coverage and explicit no-equivalent rows were
   not generated. Thirty-two KJV/ASV references have no SBLGNT token (textual
   omission or numbering), and token Revelation 12:18 has no direct English
   equivalent.
5. **Lexical depth**: senses, semantic domains, and expanded roots are not
   imported; entries show Strong's gloss data only. This requires license
   clearance and belongs to LX5.
6. **Deferred product features**: redesigned Word Study UI and translation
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
