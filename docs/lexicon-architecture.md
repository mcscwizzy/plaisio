# Lexicon Architecture

The standalone Biblical Lexical Engine lives under `framework/lexical/`. Its
SQLite store is independent of CKL and contains normalized Hebrew, Aramaic, and
Greek lexical records, verse tokens, word forms, LX5 expanded source depth, and
source provenance. CKL remains the home for curated hermeneutical/contextual
objects and retains its legacy word-study tables for compatibility; LX2–LX5 did
not change CKL scholarly content, research discovery, or private translation
storage.

BHF lexical support is a deterministic, offline layer beside the Canonical
Knowledge Library (CKL). It does not replace curated CKL objects and does not
ask a model to reconstruct original-language data from memory.

## Ownership and consolidation

`framework/lexical` owns the runtime lexical SQLite schema and repository.
`bhf_agent/lexicon` is an application-facing adapter over that repository:

- Canonical normalization and morphology decoders live in
  `framework/canonical_library/lexicon_normalization.py` and
  `lexicon_morphology.py`; `bhf_agent/lexicon/normalization.py` re-exports
  them rather than keeping a second implementation.
- `bhf_agent/lexicon/repository.py` delegates normal runtime queries to
  `framework.lexical.repository.LexicalRepository`. It keeps a read-only
  legacy branch for older CKL fixture databases used by existing tests and
  tooling; that branch is never selected by default paths.
- `bhf_agent/lexicon/service.py` resolves by exact Strong's number first and
  reports homograph entries separately. It never mixes lemma-only matches into
  the primary entry list.

## Layers

1. Raw external source data lives outside runtime lookup under ignored local
   paths (`sources/openscriptures/`, `data_sources/lexicons/`) and is pinned by
   commit SHA.
2. Normalized standalone lexical data is imported into
   `framework/lexical/database/lexicon.sqlite` and packaged as the committed
   `framework/lexical/database/lexicon.sqlite.gz`.
3. Runtime code queries compact repository and word-study objects.

Normal application startup never downloads source data and never parses raw
XML, OSIS, TSV, or JSON source files. When no local database exists, runtime
materializes the packaged `.gz` into the writable runtime directory
(`BHF_DATA_DIR`, `/tmp/bhf-data` on Vercel, or `.bhf-data` locally).

Docker image builds clone pinned source revisions, build the seeded database at
`/app/.bhf-seed/lexicon.sqlite`, validate it strictly, and remove source
checkouts before the final image layer completes. `vercel.json` includes
`framework/lexical/**` for the FastAPI function.

## SQLite Tables (schema version 5)

- `lexical_sources`: source name, license, license URL, attribution, source URL,
  pin revision, redistribution status, source file, content hash, and
  import/retrieval timestamps.
- `lexical_entries`: language (`hebrew`, `aramaic`, `greek`), Strong's number,
  original lemma, transliteration, definition/gloss, morphology fields, source,
  search-normalized lemma, and accent/point-preserving `normalized_lemma_exact`.
- `lexical_expanded_entries`: source-specific expanded dictionary entries
  linked to language/Strong's identity, with source label, lemma,
  transliteration, part of speech, definition/gloss, and per-source
  provenance.
- `lexical_senses`: deterministic source-numbered senses/definitions with
  source locator and per-source attribution; `lexical_sense_citations` stores
  explicit source references attached to those senses.
- `lexical_semantic_domains`: schema-ready table with 0 imported rows; no
  license-cleared semantic-domain dataset is available in LX5.
- `lexical_relations`: source-recorded word-group root and related-lemma
  relations with attribution and source-index locators.
- `lexical_morphology_explanations`: deterministic plain-language morphology
  explanations and optional TEHMC/TEGMC exact-code source expansions for
  2,385 distinct codes.
- `lexical_source_decisions`: accepted and excluded source audit rows with
  revision, license, and reasons.
- The legacy CKL `lexicon_senses`/`lexicon_relations` tables remain separate
  and are not used by the standalone runtime.
- `verse_words`: original-language token rows with surface form, lemma,
  Strong's number, morphology code/JSON, source word ID, representative lexicon
  link, `strongs_source`, `resolution_status`, and `resolution_reason`.
- `word_forms`: deterministically rebuilt distinct surface/lemma/morphology/
  Strong's tuples with stable `form-<sha1[:20]>` source word IDs and
  representative provenance/status.
- `verse_map`: explicit OSHB WLC/KJV exception mappings with direction encoded
  as token chapter/verse vs English chapter/verse.
- `lexical_builds`: schema version, build timestamp, build digest, and source
  content digests.

Indexes cover Strong's identifiers, search/exact lemmas, transliteration,
surface forms, references, word positions, token language/status, and verse-map
English references.

Schema version 5 is created by `framework/lexical/schema.py`. Older local v2–v4
databases are migrated in place by `ensure_lexical_schema()` when possible;
validation requires schema version 5.

## Token language and resolution

- **Aramaic entries**: Open Scriptures Hebrew Lexicon Aramaic entries carry
  `xml:lang="arc"` and are imported as `aramaic` (653 entries). Hebrew entries
  remain `hebrew` (8,021 entries).
- **Aramaic tokens**: OSHB tokens whose morphology starts with `A` are
  imported as `aramaic` (4,948 tokens), preserving original form, lemma,
  morphology, source ID, and reference. Hebrew tokens are 301,837.
- **Resolution statuses**: every token/form has `resolved`,
  `prefix_or_particle`, or `source_gap`. Prefixes/particles without Strong's
  numbers are classified (`5,977` tokens: `5,880` Hebrew, `97` Aramaic) with no
  fabricated entries. Greek compound/zero MACULA mappings are explicit
  `source_gap` rows with reasons (`5` compound, `2` zero).
- **Shared H numbers**: 316 Aramaic tokens and 6 Hebrew tokens resolve to
  source-recorded entries of the other language sharing an H number; the token
  language stays as recorded by its source and the reason records
  `shared_strongs_entry_language:<language>`.

## Normalization and identity

Original forms are always preserved. Separate normalized fields support:

- Hebrew/Aramaic pointed and consonantal search lookup (search normalization
  removes points; identity retains them)
- Greek accented and unaccented search lookup (search normalization removes
  combining marks; identity preserves precomposed Greek Extended accents)
- Greek final sigma normalization
- Unicode composed/decomposed forms
- Strong's numbers with or without leading zeros and H/G prefixes
- Transliteration search with bounded Hebrew/Aramaic alias variants (`hesed`
  and `checed` find H2617)

`normalize_lemma_identity()` is the identity key used for exact lemma matching.
It never merges distinct lemmas: `εἰς` (G1519) and `εἷς` (G1520), and Hebrew
`חָנַן` (H2603) and `חֲנַן` (H2604), remain distinct. Search normalization is
deliberately broader for user queries; it is not used to link Strong's or
assign primary entries.

## Runtime Flow

`framework.lexical.repository.LexicalRepository` is the query boundary. It
supports:

- `lookup_by_strongs`, `lookup_by_strongs_any_language`
- `lookup_by_lemma`, `lookup_by_lemma_exact`
- `lookup_by_transliteration`, `lookup_word_form`
- `lookup_verse_words`, `lookup_word_at_position`
- `count_verse_words`, `count_passage_words`
- `find_occurrences`, `find_occurrences_by_strongs`
- `resolve_english_verse`
- `sources`, `counts_by_language`

`bhf_agent.lexicon.service.WordStudyService`:

1. Maps an English reference through `verse_map` exception rows (and identity
   otherwise). For a multi-mapped reference such as Psalm 51:1 it picks the
   last mapped token verse with tokens (Psalm 51:3); the full rows remain in
   `verse_map`.
2. Resolves the selected token/position.
3. Resolves the primary lexical entry by exact Strong's number first, then
   exact lemma identity; homograph entries are exposed separately.
4. Emits deterministic context and a bounded prompt context with source
   attribution. If no entry resolves, it returns `unavailable` with the token
   status/reason and never asks the model to invent data.

## LX5 contextual depth and Word Study

`framework/lexical/importers/openscriptures_bdb.py` imports pinned
`BrownDriverBriggs.xml` + `LexicalIndex.xml` (CC BY 4.0) for Hebrew/Aramaic
expanded definitions, numbered senses, explicit citations, and source word-group
root/related-lemma links. `framework/lexical/importers/stepbible.py` imports
pinned STEPBible TBESG (Greek definitions/senses/citations) and
TEHMC/TEGMC morphology expansions (CC BY 4.0). The importer is deterministic,
idempotent, and records 12 accepted/excluded source decisions; no LLM
dependency or generated definitions are used.

`framework/lexical/depth.py` provides bounded payloads (at most 80 senses per
source entry, 60 relations, 20 contextual senses, 4,000-character clipped
definitions, and 4 contextual senses per verse token). `entry_depth_payload`
returns source-specific expanded entries, source-numbered semantic ranges,
semantic-domain status, relation groups with the root guardrail, contextual
sense status (`no_reference`, `not_attested`, `attested`, `multiple_attested`),
morphology payload, and attribution. Entries without expanded data return
`status: "strongs_gloss_only"` and an explicit notice; no senses, roots, or
contextual meanings are fabricated.

Contextual senses are returned only when an accepted source cites the requested
verse for a specific numbered sense. Multiple citations for the same verse are
`multiple_attested` with an explicit uncertainty note. A missing citation is
`not_attested` and does not mean the word has no meaning there. Contextual
meaning is never derived from an English translation or from LX4 alignment
candidates. Root links include a guardrail stating that a historical root or
related word does not determine a word's meaning.

`LexicalSearchService` adds `expanded_depth` and optional `book`/`chapter`/
`verse` parameters to entry detail and `/api/lexicon/entry` and
`/api/lexicon/entries/{entry_id}`. `/api/lexicon/verse-tokens` stays a
reference-only GET endpoint and enriches tokens with plain morphology and
bounded source-cited contextual senses. `bhf_agent.lexicon.service` carries
the same fields through Word Study results and ambiguity token choices.
`bhf_web/static/lexicon-workspace.js` and `bhf_web/static/htmx-lite.js` render
progressive-disclosure expanded senses, semantic-domain status, relation
groups, source attribution, contextual-sense uncertainty, and plain-language
grammar while keeping scholarly terminology and codes available in advanced
details.

CKL links are included only when reviewed `word_study` records contain an
explicit matching Strong's number, lemma, or transliteration in
`hebrew_words`/`greek_words`. Existing CKL records with empty word fields yield
no links; LX5 does not infer research relationships or modify CKL content.
Device-local translation text and LX4 alignment uncertainty behavior remain
unchanged, and no private translation text is sent to lexical APIs.

## Morphology

`framework/canonical_library/lexicon_morphology.py` decodes Hebrew/Aramaic
slash-separated OSHB morphology (language marker, prefix segments, main
part-of-speech and stem/tense/person/gender/number/state, pronominal and
definite-article suffixes) and Greek MorphGNT codes (both fixed-width and
legacy compact forms). All 3,464 distinct Hebrew/Aramaic codes and the Greek
codes decode; token morphology is 100% decoded for Hebrew, Aramaic, and Greek.
`explain_morphology(language, code)` produces plain-language part of speech,
person, gender, number, case, tense, voice, mood, Hebrew/Aramaic stems,
construct/absolute/determined state, and prefix/suffix/particle explanations
while preserving scholarly terms and original codes. Exact-code source
expansions come from pinned TEHMC/TEGMC rows when available.

## Remaining gaps

- Full per-translation versification tables (31,103 KJV/ASV references) are not
  materialized; the database stores 1,971 OSHB exception rows and runtime
  falls back to identity. Thirty-two KJV/ASV references have no SBLGNT token
  (textual omission or numbering) and one token verse (Revelation 12:18) has no
  direct English equivalent; explicit no-equivalent rows remain for a later
  versification pass.
- Open Scriptures Greek XML edition redistribution terms are unverified at the
  pinned revision; the existing public-domain Strong's text import is retained
  and not expanded.
- Seven Greek tokens remain explicit `source_gap` rows (compound/zero MACULA
  values).
- No license-cleared semantic-domain dataset is imported in LX5; entries show
  source definitions and numbered senses and explicitly report semantic
  domains as not available. TBESH and MACULA/MARBLE/SDBH fields remain excluded
  until explicit permission is cleared.
- Thirty-one Hebrew entries (0.39%) have only a Strong's gloss because no
  accepted BDB mapping exists; they are explicitly labeled `strongs_gloss_only`.
- BDB root/related-lemma links exist only where LexicalIndex records a source
  word group; no Greek root relationships are fabricated. Contextual citations
  are available only where TBESG/BDB explicitly cite a verse for a sense.
- LX4 heuristic alignment and LX5 contextual sense are distinct: alignment
  candidates are not verified mappings and never imply a contextual sense.
- Optional offline Word Study data packaging, accessibility polish, and 1.0
  release budgets remain LX6 work.
