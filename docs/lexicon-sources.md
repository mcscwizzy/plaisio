# Lexicon Sources

BHF only imports lexical data from reproducible local sources whose licenses
have been inspected. Do not scrape websites, and do not import proprietary
lexicon text such as BDAG, HALOT, TWOT, or NIDNTT definitions, or
permission-restricted STEPBible TBESH/MACULA/MARBLE/SDBH fields.

Raw source checkouts should normally live under:

```text
data_sources/lexicons/
```

This directory is ignored by git. Runtime lookup uses SQLite, not raw source
files.

The current standalone lexical runtime expects a generated SQLite file at:

```text
framework/lexical/database/lexicon.sqlite
```

For non-Docker runs, build that file from local source checkouts using
[`compile-lexicon.md`](compile-lexicon.md). Docker builds clone the same pinned
source revisions during image build, generate `/app/.bhf-seed/lexicon.sqlite`,
and copy it to `.bhf/lexicon.sqlite` on first container start.

## Approved Source Plan

| Dataset | Source Repository | Pinned Revision | Data Used | License | Attribution | Redistribution Status | Import Command |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Open Scriptures Strong's dictionaries | `https://github.com/openscriptures/strongs` | `0acd2f251c2d35ff8db2dece4e0593979d3ac223` | Greek Strong's-linked definitions where legally permitted | Source metadata preserved from importer | Preserve upstream attribution | Generated DB only | `python -m framework.lexical.tools.build_lexicon_database --greek <xml> --output framework/lexical/database/lexicon.sqlite` |
| Open Scriptures HebrewLexicon | `https://github.com/openscriptures/HebrewLexicon` | `21c9add13bc727d3a951361778e97e3ff7afd1ce` | Hebrew lemmas, glosses, BDB-linked data where permitted | Source metadata preserved from importer | Preserve upstream attribution | Generated DB only | `python -m framework.lexical.tools.build_lexicon_database --hebrew <xml> --output framework/lexical/database/lexicon.sqlite` |
| Open Scriptures morphhb | `https://github.com/openscriptures/morphhb` | `3d15126fb1ef74867fc1434be1942e837932691f` | Hebrew surface forms, lemmas, Strong's IDs, morphology, verse positions | CC BY 4.0 | Original work of the Open Scriptures Hebrew Bible available at https://github.com/openscriptures/morphhb | Generated DB only | `python -m framework.lexical.tools.import_verse_tokens --oshb-osis-dir <osis-dir> --database framework/lexical/database/lexicon.sqlite ...` |
| MorphGNT SBLGNT | `https://github.com/morphgnt/sblgnt` | `aaed91e57c8e4a8dc9a2383e129ca5e75fe6393d` locally imported | Greek surface forms, lemmas, morphology, verse positions | Morphology/lemmatization CC BY-SA 3.0; SBLGNT text CC BY 4.0 | Tauber, J. K., ed. (2017) MorphGNT: SBLGNT Edition | Combined DB/archive under CC BY-SA 4.0 with composite attribution (see `framework/lexical/database/DATA-LICENSE.md`) | `python -m framework.lexical.tools.import_verse_tokens --morphgnt-dir <morphgnt-dir> --database framework/lexical/database/lexicon.sqlite ...` |
| Open Scriptures BrownDriverBriggs + LexicalIndex | `https://github.com/openscriptures/HebrewLexicon` | `21c9add13bc727d3a951361778e97e3ff7afd1ce` | Expanded Hebrew/Aramaic definitions, numbered senses, source citations, and source-recorded root/related-lemma word groups | CC BY 4.0; underlying BDB (1906) and Strong's Hebrew text public domain | Open Scriptures Hebrew Bible Project (BDB and LexicalIndex) | CC BY 4.0 attribution required; combined DB/archive under CC BY-SA 4.0 | `python -m framework.lexical.tools.import_lexical_depth --bdb <BrownDriverBriggs.xml> --lexical-index <LexicalIndex.xml> ...` |
| STEPBible TBESG | `https://github.com/STEPBible/STEPBible-Data` | `5de0a47f35f0fc13dfe1430d104e5db8a4285f9c` | Greek expanded definitions and numbered source senses with explicit citation references | CC BY 4.0; file header permits inclusion and reformatting with changes noted | Tyndale House Cambridge and STEPBible.org (TBESG, based on Abbott-Smith) | CC BY 4.0 attribution required; combined DB/archive under CC BY-SA 4.0 | `python -m framework.lexical.tools.import_lexical_depth --tbesg <TBESG.txt> ...` |
| STEPBible TEHMC/TEGMC | `https://github.com/STEPBible/STEPBible-Data` | `5de0a47f35f0fc13dfe1430d104e5db8a4285f9c` | Optional exact-code Hebrew/Aramaic/Greek morphology source expansions | CC BY 4.0; file header permits inclusion and reformatting with changes noted | Tyndale House Cambridge and STEPBible.org (TEHMC/TEGMC) | CC BY 4.0 attribution required; combined DB/archive under CC BY-SA 4.0 | `python -m framework.lexical.tools.import_lexical_depth --tehmc <TEHMC.txt> --tegmc <TEGMC.txt> ...` |
| STEPBible TBESH | `https://github.com/STEPBible/STEPBible-Data` | Not imported | Hebrew expanded definitions | Excluded | n/a | Permission from Online Bible required per file header | Not imported |
| MACULA Greek MARBLE @ln/@domain and semantic domains | `https://github.com/Clear-Bible/macula-greek` | `8423afe47b9e8f24b7772e808af45c7159a6fe7e` | Semantic domains and semantic-domain-derived senses | Permission-restricted component fields; not cleared | n/a | Excluded | Not imported |
| MACULA Hebrew / SDBH semantic domains | `https://github.com/Clear-Bible/macula-hebrew` | Not imported | Hebrew/Aramaic semantic domains/senses | Permission-based component fields; not cleared | n/a | Excluded | Not imported |
| Abbott-Smith standalone editions; Perseus LSJ / Middle Liddell | Various | Not imported | Greek lexicon text | Not separately cleared/pinned | n/a | Excluded; Greek depth uses TBESG's separately licensed Abbott-Smith-derived text | Not imported |
| Proprietary dictionaries (BDAG, HALOT, TWOT, NIDNTT) | Various | Not imported | Definitions/senses | Proprietary | n/a | Prohibited | Not imported |

## LX5 source audit and exclusions

LX5 accepts the three pinned depth sources above and preserves source-specific
definitions/senses separately. No semantic-domain dataset is imported:
`lexical_semantic_domains` has 0 rows, and the API/UI state explicitly that no
license-cleared semantic-domain source is available rather than inferring
domains from glosses or translations. `lexical_source_decisions` records 12
decisions (5 accepted, 7 excluded). Exclusions cover TBESH (permission
restricted), TAHOT/TAGNT/TVTMS/TFLSJ (unneeded/redundant), MACULA Greek
MARBLE/MARBLE semantic fields (permission restricted), MACULA Hebrew/SDBH
(permission restricted), standalone Abbott-Smith/Perseus LSJ/Middle Liddell
(not separately cleared or pinned), and proprietary dictionaries. Never import
TBESH or MACULA/MARBLE/SDBH fields without documented permission, and never
import BDAG, HALOT, TWOT, or NIDNTT.

## LX6 offline pack licensing and limitations

The optional offline pack is a deterministic derivative of the committed
schema-v5 lexical database, built at release/build time by
`framework/lexical/tools/build_offline_pack.py` and delivered as a static
client asset (`bhf_web/static/data/lexicon/lexicon-pack.json.gz` with a
companion manifest). It adds no new source dataset and imports no new
proprietary or uncleared text. All source attribution, license strings, pinned
revisions, and source decisions from the database are carried into the pack
and shown in the offline UI. The combined data obligations remain those
documented in `framework/lexical/database/DATA-LICENSE.md`: public-domain
Strong's text where verified, CC BY 4.0 for BDB/LexicalIndex, TBESG, and
TEHMC/TEGMC (Open Scriptures and Tyndale House Cambridge/STEPBible.org), and
CC BY-SA 3.0/CC BY 4.0 for MorphGNT SBLGNT morphology/text with the composite
CC BY-SA 4.0 notice for the combined database/archive.

The pack is 8,832,836 bytes gzip (budget 10,000,000 bytes) and deliberately
omits or derives some omissible token fields and omits online-only content
such as curated CKL word-study links and semantic domains. Semantic domains
remain unimported (0 rows) because no license-cleared dataset exists; TBESH,
MACULA/MARBLE/SDBH fields, Abbott-Smith standalone editions, LSJ/Middle
Liddell, and proprietary dictionaries remain excluded. The pack is not a
substitute for the full server SQLite database, and the offline UI states that
limitation.

## Normalized JSON Import

The importer accepts explicit normalized JSON payloads. It is used for fixtures
and as the stable target contract for source-specific parsers.

```bash
python -m framework.canonical_library build-db
python tools/import_lexicons.py \
  --output .bhf/ckl.sqlite \
  --normalized-json tests/fixtures/lexicon_phase1.json \
  --rebuild
```

## Local Source Manifest Import

The importer also accepts inspected local source manifests. A manifest records
source metadata and local file paths. It still imports into `.bhf/ckl.sqlite`
and still does not download anything.

```bash
python tools/import_lexicons.py \
  --output .bhf/ckl.sqlite \
  --source-manifest data_sources/lexicons/lexicon-sources.json \
  --rebuild
```

Supported manifest source kinds:

- `openscriptures_strongs_json`
- `openscriptures_hebrewlexicon_json`
- `lexicon_json`
- `morphgnt_tsv`
- `morphhb_tsv`
- `verse_words_tsv`
- `word_forms_tsv`

Example:

```json
{
  "sources": [
    {
      "name": "morphgnt-local",
      "kind": "morphgnt_tsv",
      "path": "morphgnt.tsv",
      "repository_url": "https://github.com/morphgnt/sblgnt",
      "revision": "<pinned commit>",
      "license": "<verified license>",
      "attribution": "<required attribution>",
      "redistribution_status": "local-only"
    }
  ]
}
```

TSV verse-word exports must include a header row with:

- `book`
- `chapter`
- `verse`
- `word_position`
- `language` or a prefixed `strongs_number`
- `surface_form`
- `lemma`

Optional columns include `transliteration`, `strongs_number`,
`morphology_code`, `morphology_json`, `source_word_id`, and `source_entry_id`.

The importer:

- Uses a SQLite transaction
- Records source revision, license, attribution, import timestamp, and content
  hash
- Rebuilds only generated lexical tables when `--rebuild` is passed
- Fails clearly on malformed required fields
- Does not download anything
- Records source metadata from each normalized payload or source manifest

## Update Procedure

1. Inspect the upstream license.
2. Pin a release tag or commit SHA.
3. Record repository URL, revision, license, attribution, redistribution status,
   and import command in this file.
4. Create a local source manifest. Start from
   `examples/lexicon-source-manifest.example.json`.
5. Import into a generated SQLite database.
6. Run lexical repository, importer, and onboarding coverage tests.
7. Do not commit raw source data unless redistribution has been confirmed and
   the repository explicitly chooses to vendor it.

## Production Onboarding Smoke Test

After local source files are prepared under `data_sources/lexicons/`, run:

```bash
python -m framework.canonical_library build-db --output .bhf/ckl.sqlite
python tools/import_lexicons.py \
  --output .bhf/ckl.sqlite \
  --source-manifest data_sources/lexicons/lexicon-sources.json \
  --rebuild
python -m framework.canonical_library verify-db --database .bhf/ckl.sqlite
python tools/lexicon_onboard.py \
  --manifest data_sources/lexicons/lexicon-sources.json \
  --database .bhf/ckl.sqlite \
  --coverage-json examples/lexicon-coverage.example.json
python tools/lexicon_smoke.py \
  --database .bhf/ckl.sqlite \
  --coverage-json examples/lexicon-coverage.example.json
```

The onboarding coverage check verifies known required tokens such as John 1:1
`λόγος / G3056` and Psalm 23:6 `חֶסֶד / H2617`. Add more coverage checks for
any source bundle before treating it as production-ready. Use
`examples/lexicon-coverage.expanded.example.json` for a broader Hebrew/Greek
sample once full production datasets are imported.

`lexicon_onboard.py` checks database coverage directly. `lexicon_smoke.py`
checks the same `StudyActionRouter -> WordStudyService` path used by the Word
Study workflow.

## Standalone Runtime Token Import

The standalone runtime database also accepts verse-token imports directly:

```bash
python -m framework.lexical.tools.import_verse_tokens \
  --database framework/lexical/database/lexicon.sqlite \
  --oshb-osis-dir sources/openscriptures/morphhb/wlc \
  --source-name OSHB \
  --source-url https://github.com/openscriptures/morphhb \
  --revision 3d15126fb1ef74867fc1434be1942e837932691f \
  --license "CC BY 4.0" \
  --attribution "Open Scriptures Hebrew Bible Project"

python -m framework.lexical.tools.import_verse_tokens \
  --database framework/lexical/database/lexicon.sqlite \
  --morphgnt-dir sources/openscriptures/morphgnt-sblgnt \
  --source-name "MorphGNT SBLGNT" \
  --source-url https://github.com/morphgnt/sblgnt \
  --revision aaed91e57c8e4a8dc9a2383e129ca5e75fe6393d \
  --license "Morphology CC BY-SA 3.0; SBLGNT text subject to SBLGNT EULA" \
  --attribution "Tauber, J. K., ed. (2017) MorphGNT: SBLGNT Edition"
```

This imports `verse_words` rows into the runtime SQLite file used by the web
Word Study action. A full-verse request should then return a token choice list
with original-language forms and compact English lexical glosses for Hebrew and
Greek; selecting a token resolves the specific dictionary entry and morphology.
