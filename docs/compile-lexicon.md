# Compile the Lexicon

PLAISIO ships the packaged lexical runtime database as
`framework/lexical/database/lexicon.sqlite.gz`. The uncompressed
`framework/lexical/database/lexicon.sqlite` is a local build artifact and is
ignored by Git. Developers rebuild it from pinned Open Scriptures, MorphGNT,
and MACULA Greek source checkouts.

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
import OSHB tokens, MorphGNT tokens, MACULA Greek Strong's, OSHB verse map
        |
        v
build word_forms
        |
        v
validate --strict + smoke + coverage report
        |
        v
gzip -n -9 -> framework/lexical/database/lexicon.sqlite.gz
```

## Pinned sources

Keep raw source checkouts outside committed paths. The repository ignores
`sources/` and `data_sources/lexicons/`. Verified pins:

| Source | Repository / path | Revision | License / terms |
| --- | --- | --- | --- |
| Hebrew lexicon | `openscriptures/HebrewLexicon/HebrewStrong.xml` | `21c9add13bc727d3a951361778e97e3ff7afd1ce` | CC BY 4.0; underlying BDB/Strong's text public domain; attribution `Open Scriptures Hebrew Bible Project` |
| Greek lexicon | `openscriptures/strongs/greek/StrongsGreekDictionaryXML_1.4/strongsgreek.xml` | `0acd2f251c2d35ff8db2dece4e0593979d3ac223` | Public-domain Strong's Greek Dictionary (1890) text; XML edition license not stated at the pin (build script GPL 3.0); retain existing import, do not expand until cleared |
| OSHB tokens + verse map | `openscriptures/morphhb/wlc/*.xml` and `wlc/VerseMap.xml` | `3d15126fb1ef74867fc1434be1942e837932691f` | CC BY 4.0; attribution `Original work of the Open Scriptures Hebrew Bible available at https://github.com/openscriptures/morphhb` |
| MorphGNT SBLGNT | `morphgnt/sblgnt/*-morphgnt.txt` | `aaed91e57c8e4a8dc9a2383e129ca5e75fe6393d` | Morphology CC BY-SA 3.0; SBLGNT text subject to the SBLGNT EULA |
| MACULA Greek | `Clear-Bible/macula-greek/SBLGNT/lowfat/*.xml` | `8423afe47b9e8f24b7772e808af45c7159a6fe7e` | CC BY 4.0; attribution `MACULA Greek Linguistic Datasets, available at https://github.com/Clear-Bible/macula-greek/`; imports only `strong` attribute and reference/position |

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
```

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
  --output framework/lexical/database/lexicon.sqlite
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
  --redistribution-status "CC BY 4.0 attribution required" \
  --attribution "Open Scriptures Hebrew Bible Project" \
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
  --license "Morphology CC BY-SA 3.0; SBLGNT text subject to SBLGNT EULA" \
  --license-url "https://creativecommons.org/licenses/by-sa/3.0/; http://sblgnt.com/license/" \
  --redistribution-status "Morphology CC BY-SA 3.0 share-alike; SBLGNT text subject to SBLGNT EULA" \
  --attribution "Tauber, J. K., ed. (2017) MorphGNT: SBLGNT Edition"
```

MorphGNT tokens carry surface form, lemma, morphology, and references but no
Strong's numbers. They are populated from a separately attributed mapping
source below.

## Import MACULA Greek Strong's mappings

Only the `strong` attribute and the token reference/position are read. No
SBLGNT text, gloss, sense, or semantic-domain field is imported.

```bash
python3 -m framework.lexical.tools.import_greek_strongs \
  --database framework/lexical/database/lexicon.sqlite \
  --macula-dir data_sources/lexicons/macula-greek/SBLGNT/lowfat \
  --revision 8423afe47b9e8f24b7772e808af45c7159a6fe7e \
  --license "CC BY 4.0" \
  --license-url https://creativecommons.org/licenses/by/4.0/ \
  --attribution "MACULA Greek Linguistic Datasets, available at https://github.com/Clear-Bible/macula-greek/" \
  --redistribution-status "CC BY 4.0 attribution required; imports lemma-to-Strong's mapping fields only (no SBLGNT text, glosses, senses, or semantic domains)"
```

At the pinned revision, 137,547 of 137,554 Greek tokens resolve to dictionary
entries. Five compound values (`1537+4053`, `5228+1537+4053`, `1417+3461`) and
two source values of `0` are recorded as explicit `source_gap` rows with
reasons; they are not guessed or assigned English positions.

## Import the OSHB exception verse map

```bash
python3 -m framework.lexical.tools.import_verse_map \
  --database framework/lexical/database/lexicon.sqlite \
  --verse-map sources/openscriptures/morphhb/wlc/VerseMap.xml \
  --revision 3d15126fb1ef74867fc1434be1942e837932691f \
  --license "CC BY 4.0" \
  --license-url https://creativecommons.org/licenses/by/4.0/ \
  --attribution "Open Scriptures Hebrew Bible Project" \
  --redistribution-status "CC BY 4.0 attribution required"
```

This stores 1,971 WLC/KJV exception rows. Runtime uses those rows first and
identity when no row exists, so Joel 2:28 resolves to Joel 3:1, Malachi 4:1 to
Malachi 3:19, and English Psalm 51:1 to token Psalm 51:3.

## Build word forms

```bash
python3 -m framework.lexical.tools.build_word_forms \
  --database framework/lexical/database/lexicon.sqlite
```

This deterministically rebuilds `word_forms`: 136,141 unique tuples (Hebrew
112,153; Aramaic 3,326; Greek 20,662). Each row has a stable
`form-<sha1[:20]>` source word ID and preserves representative token status and
provenance.

## Validate, smoke test, and report

```bash
python3 -m framework.lexical.tools.validate_lexicon --strict \
  framework/lexical/database/lexicon.sqlite
python3 -m framework.lexical.tools.smoke_lexicon \
  --database framework/lexical/database/lexicon.sqlite
python3 -m framework.lexical.tools.coverage_report \
  --database framework/lexical/database/lexicon.sqlite
```

Expected full-database shape:

```text
Entries: 14,197 (Hebrew 8,021, Aramaic 653, Greek 5,523)
Verse words: 444,339
Word forms: 136,141
Resolution: resolved 438,355; prefix_or_particle 5,977; source_gap 7
Morphology: 100% decoded for Hebrew, Aramaic, and Greek
Sources: 6 with pinned revisions, license, license URL, attribution,
         redistribution status, and content hash
```

Strict validation fails unresolved Strong's numbers, malformed morphology
JSON, invalid positions, missing resolution statuses, incomplete source
provenance, non-pinned revisions on full-corpus databases, low Greek Strong's
or morphology coverage, and an empty `word_forms` table. It reports explicit
`prefix_or_particle` and `source_gap` counts rather than hiding them.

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

## Docker

For Docker, the image build clones the pinned source revisions, imports the
dictionary, tokens, MACULA Greek mappings, verse map, and word forms, runs
strict validation and the smoke test, then stores the seed at
`/app/.bhf-seed/lexicon.sqlite`:

```bash
docker compose up -d --build bhf-web
```

On container startup the seed is copied to `/app/.bhf-data/lexicon.sqlite`
according to `BHF_LEXICAL_SEED_POLICY`. With the default Compose volume this
appears on the host as `.bhf/lexicon.sqlite`. Docker build arguments pin each
source revision, including `BHF_MACULA_GREEK_REVISION`.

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
