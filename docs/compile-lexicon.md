# Compile the Lexicon

PLAISIO ships the packaged lexical runtime database as
`framework/lexical/database/lexicon.sqlite.gz`. The uncompressed
`framework/lexical/database/lexicon.sqlite` is a local build artifact and is
ignored by Git. Developers rebuild it from pinned Open Scriptures (HebrewLexicon, BDB/
LexicalIndex, strongs, morphhb), MorphGNT, MACULA Greek, and STEPBible
source checkouts/downloads.

Runtime expects either a local `framework/lexical/database/lexicon.sqlite` or
the packaged archive. When only the archive exists,
`framework.lexical.service.bundled_lexical_database_path()` decompresses it into
`BHF_DATA_DIR`, `/tmp/bhf-data` on Vercel, or `.bhf-data` locally.

## Flow

```text
download pinned sources
        |
        v
build dictionary entries (Hebrew + Aramaic + Greek)
        |
        v
import OSHB tokens, MorphGNT tokens, MACULA Greek Strong's (compatibility-guarded)
        |
        v
import OSHB verse map + exhaustive KJV coverage rows
        |
        v
build word_forms
        |
        v
import LX5 expanded depth + source senses + contextual citations +
relations + morphology expansions
        |
        v
validate --strict + smoke + coverage report + stamp dataset identity
        |
        v
gzip -n -9 -> framework/lexical/database/lexicon.sqlite.gz
        |
        v
update lexicon.manifest.json (sizes, SHA-256, row counts, logical hash)
```

## Pinned sources

Keep raw source checkouts outside committed paths. The repository ignores
`sources/` and `data_sources/lexicons/`. Verified pins:

| Source | Repository / path | Revision | License / terms |
| --- | --- | --- | --- |
| Hebrew lexicon | `openscriptures/HebrewLexicon/HebrewStrong.xml` | `21c9add13bc727d3a951361778e97e3ff7afd1ce` | CC BY 4.0; underlying BDB/Strong's text public domain; attribution `Open Scriptures Hebrew Bible Project` |
| Greek lexicon | `openscriptures/strongs/greek/StrongsGreekDictionaryXML_1.4/strongsgreek.xml` | `0acd2f251c2d35ff8db2dece4e0593979d3ac223` | XML prologue: `Public Domain -- Copy Freely`; XML e-text prepared by Ulrik Petersen. Repository has no LICENSE file; its `build.pl` GPL 3.0 script is not imported. |
| OSHB tokens + verse map | `openscriptures/morphhb/wlc/*.xml` and `wlc/VerseMap.xml` | `3d15126fb1ef74867fc1434be1942e837932691f` | CC BY 4.0; attribution `Original work of the Open Scriptures Hebrew Bible available at https://github.com/openscriptures/morphhb` |
| MorphGNT SBLGNT | `morphgnt/sblgnt/*-morphgnt.txt` | `aaed91e57c8e4a8dc9a2383e129ca5e75fe6393d` | Morphology/lemmatization CC BY-SA 3.0; SBLGNT text CC BY 4.0 at official SBLGNT license endpoint (pinned README points to http://sblgnt.com/license/) |
| MACULA Greek | `Clear-Bible/macula-greek/SBLGNT/lowfat/*.xml` | `8423afe47b9e8f24b7772e808af45c7159a6fe7e` | CC BY 4.0; attribution `MACULA Greek Linguistic Datasets, available at https://github.com/Clear-Bible/macula-greek/`; uses strong/lemma mapping fields and surface-form compatibility evidence (no MACULA glosses, senses, semantic domains, or SBLGNT text) |
| Open Scriptures BDB / LexicalIndex | `openscriptures/HebrewLexicon/BrownDriverBriggs.xml` + `LexicalIndex.xml` | `21c9add13bc727d3a951361778e97e3ff7afd1ce` | CC BY 4.0; underlying BDB (1906) and Strong's Hebrew dictionary text public domain. Used for expanded definitions, numbered senses, citations, and source-recorded word-group/root links. |
| STEPBible TBESG | `STEPBible/STEPBible-Data/Lexicons/TBESG - Translators Brief lexicon of Extended Strongs for Greek - STEPBible.org CC BY.txt` | `5de0a47f35f0fc13dfe1430d104e5db8a4285f9c` | CC BY 4.0; attribution Tyndale House Cambridge and STEPBible.org (based on Abbott-Smith). Used for Greek expanded definitions, numbered senses, and explicit source citations. |
| STEPBible TEHMC/TEGMC | `STEPBible/STEPBible-Data/Morphology codes/TEHMC ...` and `TEGMC ...` | `5de0a47f35f0fc13dfe1430d104e5db8a4285f9c` | CC BY 4.0; attribution Tyndale House Cambridge and STEPBible.org. Used for optional exact-code morphology source expansions. |
| KJV reference inventory | `bhf_agent/data/kjv_bible.json` | Repository data file | King James Version public domain; used to enumerate English references for explicit no-equivalent rows |

```bash
mkdir -p sources/openscriptures data_sources/lexicons
git clone https://github.com/openscriptures/HebrewLexicon sources/openscriptures/HebrewLexicon
git -C sources/openscriptures/HebrewLexicon checkout 21c9add13bc727d3a951361778e97e3ff7afd1ce
git clone https://github.com/openscriptures/strongs sources/openscriptures/strongs
git -C sources/openscriptures/strongs checkout 0acd2f251c2d35ff8db2dece4e0593979d3ac223
git clone https://github.com/openscriptures/morphhb sources/openscriptures/morphhb
git -C sources/openscriptures/morphhb checkout 3d15126fb1ef74867fc1434be1942e837932691f
git clone https://github.com/morphgnt/sblgnt sources/openscriptures/morphgnt-sblgnt
git -C sources/openscriptures/morphgnt-sblgnt checkout aaed91e57c8e4a8dc9a2383e129ca5e75fe6393d
git clone https://github.com/Clear-Bible/macula-greek data_sources/lexicons/macula-greek
git -C data_sources/lexicons/macula-greek checkout 8423afe47b9e8f24b7772e808af45c7159a6fe7e
mkdir -p data_sources/lexicons/stepbible
STEPBIBLE_REV=5de0a47f35f0fc13dfe1430d104e5db8a4285f9c
curl -fsSL --retry 3 -o "data_sources/lexicons/stepbible/TBESG - Translators Brief lexicon of Extended Strongs for Greek - STEPBible.org CC BY.txt" \
  "https://raw.githubusercontent.com/STEPBible/STEPBible-Data/$STEPBIBLE_REV/Lexicons/TBESG%20-%20Translators%20Brief%20lexicon%20of%20Extended%20Strongs%20for%20Greek%20-%20STEPBible.org%20CC%20BY.txt"
curl -fsSL --retry 3 -o "data_sources/lexicons/stepbible/TEHMC - Translators Expansion of Hebrew Morphology Codes - STEPBible.org CC BY.txt" \
  "https://raw.githubusercontent.com/STEPBible/STEPBible-Data/$STEPBIBLE_REV/Morphology%20codes/TEHMC%20-%20Translators%20Expansion%20of%20Hebrew%20Morphology%20Codes%20-%20STEPBible.org%20CC%20BY.txt"
curl -fsSL --retry 3 -o "data_sources/lexicons/stepbible/TEGMC - Translators Expansion of Greek Morphhology Codes - STEPBible.org CC BY.txt" \
  "https://raw.githubusercontent.com/STEPBible/STEPBible-Data/$STEPBIBLE_REV/Morphology%20codes/TEGMC%20-%20Translators%20Expansion%20of%20Greek%20Morphhology%20Codes%20-%20STEPBible.org%20CC%20BY.txt"
```

`BrownDriverBriggs.xml` and `LexicalIndex.xml` are already present in the
pinned `HebrewLexicon` checkout. Do not fetch STEPBible TBESH definitions
(permission from Online Bible is required) or import MACULA/MARBLE semantic
domains/SDBH fields (permission-restricted) or proprietary dictionaries.

## Build dictionary entries

The Hebrew XML carries Aramaic entries with `xml:lang="arc"`; the importer
classifies them as `aramaic` instead of `hebrew`. The source-derived split is:

```text
Hebrew:  8,021 entries
Aramaic:   653 entries
Greek:   5,523 entries
Total:  14,197 entries
```

```bash
python3 -m framework.lexical.tools.build_lexicon_database \
  --hebrew sources/openscriptures/HebrewLexicon/HebrewStrong.xml \
  --greek sources/openscriptures/strongs/greek/StrongsGreekDictionaryXML_1.4/strongsgreek.xml \
  --hebrew-revision 21c9add13bc727d3a951361778e97e3ff7afd1ce \
  --greek-revision 0acd2f251c2d35ff8db2dece4e0593979d3ac223 \
  --output framework/lexical/database/lexicon.sqlite \
  --hebrew-license "CC BY 4.0" \
  --hebrew-license-url https://creativecommons.org/licenses/by/4.0/ \
  --hebrew-redistribution-status "Redistribution allowed with attribution; underlying BDB/Strong's text public domain" \
  --greek-license "Public Domain -- Copy Freely (strongsgreek.xml XML prologue); XML e-text prepared by Ulrik Petersen" \
  --greek-license-url "https://github.com/openscriptures/strongs/blob/0acd2f251c2d35ff8db2dece4e0593979d3ac223/greek/StrongsGreekDictionaryXML_1.4/strongsgreek.xml" \
  --greek-attribution "Strong's Exhaustive Concordance (1890) by James Strong; XML e-text prepared by Ulrik Petersen (Open Scriptures strongs)" \
  --greek-redistribution-status "Public domain XML text per prologue; upstream repository build script GPL 3.0 is not imported"
```

## Import Hebrew/Aramaic tokens

```bash
python3 -m framework.lexical.tools.import_verse_tokens \
  --database framework/lexical/database/lexicon.sqlite \
  --oshb-osis-dir sources/openscriptures/morphhb/wlc \
  --source-name OSHB \
  --source-url https://github.com/openscriptures/morphhb \
  --revision 3d15126fb1ef74867fc1434be1942e837932691f \
  --license "CC BY 4.0" \
  --license-url https://creativecommons.org/licenses/by/4.0/ \
  --redistribution-status "CC BY 4.0 attribution required; combined dataset under CC BY-SA 4.0 with composite attribution and changes notice (see framework/lexical/database/DATA-LICENSE.md)" \
  --attribution "Original work of the Open Scriptures Hebrew Bible available at https://github.com/openscriptures/morphhb" \
  --rebuild-tokens
```

OSHB tokens with `A...` morphology are stored as `aramaic` (4,948 tokens);
the remainder are `hebrew` (301,837 tokens). Original surface forms, lemma,
morphology code, source word ID, and references are preserved. Tokens without
Strong's numbers whose lemma is a prefix/particle are classified
`prefix_or_particle` rather than given fabricated Strong's numbers.

## Import Greek tokens

Do not pass `--rebuild-tokens` here; it would clear the Hebrew/Aramaic rows.

```bash
python3 -m framework.lexical.tools.import_verse_tokens \
  --database framework/lexical/database/lexicon.sqlite \
  --morphgnt-dir sources/openscriptures/morphgnt-sblgnt \
  --source-name "MorphGNT SBLGNT" \
  --source-url https://github.com/morphgnt/sblgnt \
  --revision aaed91e57c8e4a8dc9a2383e129ca5e75fe6393d \
  --license "Morphology/lemmatization CC BY-SA 3.0; SBLGNT text CC BY 4.0 (official license endpoint); pinned README references SBLGNT EULA endpoint" \
  --license-url "https://creativecommons.org/licenses/by-sa/3.0/; https://creativecommons.org/licenses/by/4.0/; http://sblgnt.com/license/" \
  --redistribution-status "Morphology CC BY-SA 3.0 share-alike; SBLGNT text CC BY 4.0 attribution; combined DB/archive distributed under CC BY-SA 4.0 with composite attribution and changes notice (see framework/lexical/database/DATA-LICENSE.md)" \
  --attribution "Tauber, J. K., ed. (2017) MorphGNT: SBLGNT Edition, Version 6.12, DOI 10.5281/zenodo.376200; SBLGNT copyright 2010 Society of Biblical Literature and Logos Bible Software"
```

MorphGNT tokens carry surface form, source lemma, morphology, and references
but no Strong's numbers. They are populated from a separately attributed
mapping source below.

## Import MACULA Greek Strong's mappings

The `strong` and `lemma` mapping attributes, the MACULA normalized/surface
token text (for compatibility comparison), and the token reference/position are
read. No SBLGNT text, gloss, sense, or semantic-domain field is imported. The
pinned Greek XML dictionary is required for surface-form and lemma
compatibility checks.

```bash
python3 -m framework.lexical.tools.import_greek_strongs \
  --database framework/lexical/database/lexicon.sqlite \
  --macula-dir data_sources/lexicons/macula-greek/SBLGNT/lowfat \
  --greek-dictionary sources/openscriptures/strongs/greek/StrongsGreekDictionaryXML_1.4/strongsgreek.xml \
  --revision 8423afe47b9e8f24b7772e808af45c7159a6fe7e \
  --license "CC BY 4.0" \
  --license-url https://creativecommons.org/licenses/by/4.0/ \
  --attribution "MACULA Greek Linguistic Datasets, available at https://github.com/Clear-Bible/macula-greek/" \
  --redistribution-status "CC BY 4.0 attribution required; uses MACULA strong/lemma mapping fields and surface-form compatibility evidence only (no MACULA glosses, senses, semantic domains, or SBLGNT text; SBLGNT surface text is imported separately from MorphGNT)"
```

Every token keeps its MorphGNT source lemma in `source_lemma` and `lemma`; a
verified entry stores the dictionary lemma separately in `dictionary_lemma`.
The importer checks surface-form alignment and lemma compatibility before
assigning a Strong's entry. Compatible mismatches are recorded as accepted
conventions in `lexical_mapping_classifications` with an explicit
`lemma_convention:<category>` resolution reason. Incompatible mappings are
rejected as `source_gap` rows with no Strong's number or lexicon entry, and
classified/documented with reasons. At the pinned revision there are 742
classification rows, including 90 rejected pairs representing 109 tokens; 12
coverage-gap rows (187 tokens) document the John 7:53–8:11 edition difference
between MACULA and MorphGNT. Existing compound (`1537+4053`,
`5228+1537+4053`, `1417+3461`) and zero Strong's values remain explicit
`source_gap` rows; none are guessed or assigned English positions.

## Import the OSHB exception verse map

```bash
python3 -m framework.lexical.tools.import_verse_map \
  --database framework/lexical/database/lexicon.sqlite \
  --verse-map sources/openscriptures/morphhb/wlc/VerseMap.xml \
  --kjv-inventory bhf_agent/data/kjv_bible.json \
  --revision 3d15126fb1ef74867fc1434be1942e837932691f \
  --license "CC BY 4.0" \
  --license-url https://creativecommons.org/licenses/by/4.0/ \
  --attribution "Original work of the Open Scriptures Hebrew Bible available at https://github.com/openscriptures/morphhb" \
  --redistribution-status "CC BY 4.0 attribution required; combined dataset under CC BY-SA 4.0 with composite attribution and changes notice (see framework/lexical/database/DATA-LICENSE.md)"
```

The importer preserves all 1,978 OSHB `<verse>` rows, including the seven
partial `!a`/`!b` relationships (split/merged/partial), adds edition-specific
New Testament versification rows for 2 Corinthians 13:12–14, Acts 19:40–41,
and Revelation 12:18–13:1, derives identity only for direct token references,
marks direct-token segmented partial references as explicit `ambiguous`,
records English references without tokens, and same-reference full-shift gaps
such as Nehemiah 7:68 → KJV/ASV 7:69, as explicit `no_equivalent`, and records
70 token-only coverage rows. Production rows total 31,178 (1,978 verified map,
7 edition, 29,088 derived identity, 4 explicit ambiguous, 31 explicit
no-equivalent, 70 token-only). Runtime always prefers verified/edition rows
over direct token identity and never silently equates partial, split, merged,
ambiguous, token-only, or no-equivalent references. So Joel 2:28 resolves
ambiguously to the mapped token set (Joel 3:1), Malachi 4:1 to Malachi 3:19,
and English Psalm 51:1 reports explicit ambiguity rather than choosing a
false equivalence.

## Build word forms

```bash
python3 -m framework.lexical.tools.build_word_forms \
  --database framework/lexical/database/lexicon.sqlite
```

This deterministically rebuilds `word_forms`: 136,361 unique tuples (Hebrew
112,370; Aramaic 3,328; Greek 20,663). Each row has a stable
`form-<sha1[:20]>` source word ID and preserves representative token status,
source/dictionary lemma identity, compatibility, and provenance.

## Import expanded lexical depth and morphology (LX5)

Run this after `build_word_forms`; it deterministically replaces the seven LX5
depth tables and records the accepted/excluded source decisions.

```bash
python3 -m framework.lexical.tools.import_lexical_depth \
  --database framework/lexical/database/lexicon.sqlite \
  --bdb sources/openscriptures/HebrewLexicon/BrownDriverBriggs.xml \
  --lexical-index sources/openscriptures/HebrewLexicon/LexicalIndex.xml \
  --tbesg "data_sources/lexicons/stepbible/TBESG - Translators Brief lexicon of Extended Strongs for Greek - STEPBible.org CC BY.txt" \
  --tehmc "data_sources/lexicons/stepbible/TEHMC - Translators Expansion of Hebrew Morphology Codes - STEPBible.org CC BY.txt" \
  --tegmc "data_sources/lexicons/stepbible/TEGMC - Translators Expansion of Greek Morphhology Codes - STEPBible.org CC BY.txt" \
  --bdb-revision 21c9add13bc727d3a951361778e97e3ff7afd1ce \
  --stepbible-revision 5de0a47f35f0fc13dfe1430d104e5db8a4285f9c
```

The importer preserves source-specific definitions and sense distinctions,
assigns deterministic identifiers (`bdb:...`, `bdb-sense:...`,
`tbesg:...`, `tbesg-sense:...`, `rel:...`, `morph:...`), and attaches
license, attribution, pinned revision, and source locators. Expected LX5 shape:

```text
Expanded entries: 14,947 (BDB 9,238; TBESG 5,709)
Senses: 27,170 (BDB 16,918; TBESG 10,252)
Sense citations: 54,442 (BDB 3,485; TBESG 50,957)
Relations: 23,934 (root 7,622; related_lemma 16,312)
Semantic domains: 0 (no license-cleared dataset)
Morphology expansions: 2,385 (TEHMC/TEGMC)
Source decisions: 12 (5 accepted; 7 explicitly excluded)
```

Contextual senses require an explicit source citation attached to a numbered
sense. Multiple citations for the same verse are reported as
`multiple_attested` with uncertainty; entries with no citation are
`not_attested`; entries without expanded data stay explicitly
`strongs_gloss_only`.

## Validate, smoke test, and report

```bash
python3 -m framework.lexical.tools.validate_lexicon --strict \
  framework/lexical/database/lexicon.sqlite
python3 -m framework.lexical.tools.smoke_lexicon \
  --database framework/lexical/database/lexicon.sqlite
python3 -m framework.lexical.tools.coverage_report \
  --database framework/lexical/database/lexicon.sqlite
python3 -m framework.lexical.tools.logical_hash \
  --database framework/lexical/database/lexicon.sqlite \
  --stamp
```

The `--stamp` step writes the logical dataset SHA-256 to the
`dataset_logical_sha256` metadata row. That row is excluded from the logical
hash, so stamping does not change the digest it stores. Runtime initialization
compares it with `lexicon.manifest.json` and replaces an outdated runtime
database even when its schema version is unchanged.

Expected full-database shape (schema version 5):

```text
Entries: 14,197 (Hebrew 8,021, Aramaic 653, Greek 5,523)
Verse words: 444,339
Word forms: 136,361
Token resolution: resolved 438,246; prefix_or_particle 5,977; source_gap 116
Aggregate (verse_words + word_forms): resolved 573,853; prefix 6,629; source_gap 218
Greek: 137,554 tokens; 137,438 resolved; 116 source_gap (109 rejected mapping tokens,
       7 pre-existing compound/zero source gaps)
Morphology: 100% decoded for Hebrew, Aramaic, and Greek
Sources: 14 with pinned revisions, license, license URL, attribution,
         redistribution status, and content hash
Verse map: 31,178 rows covering all 31,103 KJV references and all token references
Classifications: 742 rows; 90 rejected pairs / 109 rejected tokens
Coverage gaps: 12 rows (John 7:53–8:11), 187 tokens
Lexical depth: expanded entries 14,947; senses 27,170; citations 54,442;
         relations 23,934; semantic domains 0; morphology expansions 2,385;
         source decisions 12
```

Strict validation fails unresolved Strong's numbers, malformed morphology
JSON, invalid positions, missing resolution statuses, incomplete source
provenance, non-pinned revisions on full-corpus databases, low Greek Strong's
or morphology coverage, empty `word_forms`, mapping/identity contradictions,
and missing required schema v5 tables or columns, plus incomplete depth provenance, invalid citations, missing relation targets, prohibited/permission-restricted sources, and missing depth coverage. It reports explicit
`prefix_or_particle` and `source_gap` counts rather than hiding them. The
logical hash excludes surrogate IDs, import/build timestamps, and local source
paths so rebuilt data with identical content hashes identically.

## Package the database

The tracked artifact is the compressed archive; the uncompressed file is not
committed:

```bash
gzip -n -9 -c framework/lexical/database/lexicon.sqlite \
  > framework/lexical/database/lexicon.sqlite.gz
```

Validation and smoke tests run against the uncompressed local database before
creating or replacing the archive. Tests also decompress the packaged archive
into a temporary directory and verify counters, provenance, morphology, word
forms, and gold fixtures.

## Build the optional offline lexicon pack (LX6)

After the canonical SQLite database is rebuilt and validated, build the
optional client-side pack deterministically:

```bash
python -m framework.lexical.tools.build_offline_pack \
  --output bhf_web/static/data/lexicon/lexicon-pack.json.gz
```

The command writes the gzip artifact and `lexicon-pack.manifest.json`. It fails
closed if the gzip artifact exceeds **10,000,000 bytes**. The LX6 artifact is
**8,832,836 bytes gzip** (uncompressed 52,185,725 bytes; SHA-256
`29ae52cfcf3bc8a1fc1675e079c092a0ea7cebbd3e3fde97a784a532b0a868f9`;
pack version `lx6-67b3b000bef50a0c`). Rebuilding twice with the same database
produces byte-identical output; the gzip mtime is fixed at 0. The command does
not modify the SQLite database or CKL data. Do not commit a locally
materialized `lexicon.sqlite`; only the compressed archive, manifest, pack, and
pack manifest belong in Git. The pack is delivered as a static file and is not
extracted to Vercel `/tmp`; runtime extraction continues to materialize only
`lexicon.sqlite.gz` (expanded 381,272,064 bytes). See
[`lexicon-v1-lx6-report.md`](lexicon-v1-lx6-report.md) for size, performance,
and deployment measurements.

## Composite license and attribution

The generated SQLite database and archive are an adapted dataset distributed
under CC BY-SA 4.0, with all upstream attributions and a statement of changes
in [`framework/lexical/database/DATA-LICENSE.md`](../framework/lexical/database/DATA-LICENSE.md).
The app code remains under the repository code license; `LICENSE-CONTENT`
remains CC BY 4.0 for repository content. Do not redistribute the generated
archive without shipping the attribution/change notice and preserving the
pinned source provenance and license metadata in the database.

## Docker

For Docker, the image build clones the pinned source revisions, downloads the
pinned STEPBible TBESG/TEHMC/TEGMC files, imports the dictionary, tokens,
MACULA Greek mappings, verse map, word forms, and LX5 expanded depth, runs
strict validation and the smoke test, then stores the seed at
`/app/.bhf-seed/lexicon.sqlite`:

```bash
docker compose up -d --build bhf-web
```

The Docker build passes `--greek-dictionary` to the Greek mapping importer
and uses the same pinned source revisions and composite CC BY-SA 4.0 notices
as the packaged archive. On container startup the seed is copied to
`/app/.bhf-data/lexicon.sqlite` according to `BHF_LEXICAL_SEED_POLICY`. With
the default Compose volume this appears on the host as `.bhf/lexicon.sqlite`.
Docker build arguments pin each source revision, including
`BHF_MACULA_GREEK_REVISION` and `BHF_STEPBIBLE_REVISION`. The Docker build
uses the same BDB/LexicalIndex pin as `BHF_HEBREW_LEXICON_REVISION`.

## Troubleshooting

If Word Study says the lexical database is missing, confirm either the local
runtime path or the packaged archive exists:

```text
framework/lexical/database/lexicon.sqlite
framework/lexical/database/lexicon.sqlite.gz
```

On Vercel, `vercel.json` includes `framework/lexical/**` so the function
receives the packaged archive and source modules. The runtime expands the
archive to `/tmp/bhf-data/lexicon.sqlite` on first use. Hosted preview
deployment behavior cannot be verified from a local checkout alone.

Do not replace missing or source-gap lexical data with LLM guesses or
speculative Strong's numbers. Missing entries remain `source_gap` or report
unavailable deterministic data with the explicit token status and reason.

For legacy CKL lexical source-manifest tooling, see
[`docs/lexicon-sources.md`](lexicon-sources.md). That path remains for legacy
fixtures and is not the production runtime lexical database.
