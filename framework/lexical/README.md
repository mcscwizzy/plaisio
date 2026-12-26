# Biblical Lexical Engine

The Biblical Lexical Engine is a standalone, deterministic data layer for
Hebrew, Aramaic, and Greek lexical records. It is separate from the Canonical
Knowledge Library (CKL): CKL contains curated hermeneutical and contextual
material, while this subsystem stores externally sourced lexical data and
provenance.

## Sources and licensing

Raw source files are not committed. Developers provide pinned local source
checkouts and must confirm the source license and attribution before importing
them. The importers preserve source name, license, license URL, attribution,
redistribution status, revision, source URL, content hash, and import/retrieval
time in SQLite.

The pinned production inputs are:

- Open Scriptures Hebrew Lexicon (`HebrewStrong.xml`, CC BY 4.0; Aramaic entries
  carry `xml:lang="arc"`)
- Open Scriptures Greek Lexicon (`strongsgreek.xml`; public-domain Strong's 1890
  text; XML edition redistribution terms are unverified and recorded)
- OSHB `morphhb` (`wlc/*.xml` Hebrew/Aramaic tokens and `VerseMap.xml`, CC BY 4.0)
- MorphGNT SBLGNT (`*-morphgnt.txt`, morphology CC BY-SA 3.0; SBLGNT text under
  the SBLGNT EULA)
- MACULA Greek SBLGNT (`lowfat/*.xml`; the `strong`/`lemma` mapping fields and
  surface-form compatibility evidence at each token reference/position are
  used, with no MACULA glosses, senses, semantic domains, or SBLGNT text
  imported; CC BY 4.0)

The generated database is packaged as
`framework/lexical/database/lexicon.sqlite.gz` and committed with its
provenance rows. A local `lexicon.sqlite` is ignored by Git. The runtime
materializes the compressed archive into the writable runtime directory when
no local database exists.

For the download, build, verification, and packaging flow, see
[`docs/compile-lexicon.md`](../../docs/compile-lexicon.md) and the LX2 report at
[`docs/lexicon-v1-lx2-report.md`](../../docs/lexicon-v1-lx2-report.md).

## Runtime API

Runtime code opens SQLite in read-only mode:

```python
from framework.lexical import lookup_word

entry = lookup_word(language="greek", strongs="G3056")
entry = lookup_word(language="hebrew", transliteration="hesed")
entry = lookup_word(language="aramaic", strongs="H4430")
```

Lookups support Strong's number, lemma, and transliteration. Hebrew/Aramaic
transliteration lookup accepts bounded search aliases such as `hesed` and
`checed` without changing lexical identity. A result is one compact record
containing the lexical fields and provenance. Missing databases or missing
entries return `None` from `lookup_word`; callers should treat that as
unavailable data rather than ask the model to invent a definition.

The repository also exposes exact lemma identity lookup
(`lookup_by_lemma_exact`), cross-language Strong's lookup for shared H numbers
(`lookup_by_strongs_any_language`), word-form lookup (`lookup_word_form`), and
English-to-token verse resolution (`resolve_english_verse`).

## Token status

Every imported token and derived word form has a `resolution_status` and
optional `resolution_reason`:

- `resolved`: a source-supported lexicon entry matched by Strong's or exact
  lemma identity.
- `prefix_or_particle`: a token without a Strong's number whose lemma or
  morphology marks a prefix/particle/segmented form; no entry is fabricated.
- `source_gap`: an explicit source gap, such as a compound or zero Greek
  Strong's mapping in MACULA; the reason records the source value.

## Word forms and verse mapping

`python -m framework.lexical.tools.build_word_forms` deterministically rebuilds
`word_forms` from the distinct tuples in `verse_words`. Each row has a stable
`form-<sha1>` source word ID and preserves representative token provenance.

`python -m framework.lexical.tools.import_verse_map` imports the OSHB WLC/KJV
exception verse map into `verse_map` and records all KJV/ASV English
references, including explicit partial, split, merged, ambiguous, no-equivalent,
and token-only rows. Runtime prefers verified/edition mappings and never
derives silent identity when an explicit mapping exists. English Psalm 51:1
resolves to token Psalm 51:3 as an explicit merged mapping; English Joel 2:28
and Malachi 4:1 resolve to tokens Joel 3:1 and Malachi 3:19.

## Validate and report

```bash
python -m framework.lexical.tools.validate_lexicon --strict path/to/lexicon.sqlite
python -m framework.lexical.tools.coverage_report --database path/to/lexicon.sqlite
python -m framework.lexical.tools.smoke_lexicon --database path/to/lexicon.sqlite
```

Strict validation requires source provenance completeness, resolution status
fields, resolved Strong's numbers, valid morphology JSON and positions, and,
for full-corpus databases, Greek Strong's coverage, morphology coverage,
non-empty word forms, and pinned 40-character source revisions. It reports
remaining `prefix_or_particle` and `source_gap` counts explicitly.

## Docker

The Docker image build clones the pinned lexical source revisions (including
MACULA Greek), generates a seeded database, imports Hebrew/Aramaic and Greek
tokens, MACULA Greek Strong's mappings, the OSHB verse map, and word forms,
then validates strictly and smoke tests the result. The seed is stored at:

```text
/app/.bhf-seed/lexicon.sqlite
```

At startup, `scripts/docker-entrypoint.sh` copies the seed into the mounted
runtime path `/app/.bhf-data/lexicon.sqlite` according to the configured seed
policy. With the default Compose volume, this appears on the host as
`.bhf/lexicon.sqlite`.
