# Lexical database

Licensing and attribution for the generated database and archive are documented
in [DATA-LICENSE.md](DATA-LICENSE.md). The combined database/archive is an
adapted dataset distributed under CC BY-SA 4.0 with upstream attributions and a
change notice.

This directory holds the committed packaged runtime database:

```text
framework/lexical/database/lexicon.sqlite.gz
```

The compressed archive is tracked in Git and included by package data
(`database/*.sqlite.gz`). It contains a schema version 4 SQLite database built
from pinned, inspected Open Scriptures, MorphGNT, MACULA Greek, and KJV
inventory sources as described in [`docs/compile-lexicon.md`](../../../docs/compile-lexicon.md).
It includes Hebrew, Aramaic, and Greek dictionary entries, verse tokens, word
forms, full KJV/English verse mapping coverage, Greek lemma-compatibility
classifications, explicit coverage gaps, and source provenance rows.

Reproducible archive metadata is recorded in [lexicon.manifest.json](lexicon.manifest.json),
including archive and expanded SHA-256 values, byte sizes, row counts,
pinned revisions, and the logical data SHA-256 (computed independently of
surrogate IDs, timestamps, local source paths, and the runtime dataset
identity row). Stamp the database with `logical_hash --stamp` so its
`dataset_logical_sha256` metadata row matches the manifest. Runtime
initialization reads the packaged manifest and replaces a runtime database
whose identity does not match, even when its schema version is unchanged.

A locally materialized `lexicon.sqlite` in this directory is ignored by Git. If
it is absent, `framework.lexical.service.bundled_lexical_database_path()`
decompresses `lexicon.sqlite.gz` into the writable runtime directory
(`BHF_DATA_DIR`, `/tmp/bhf-data` on Vercel, or `.bhf-data` locally) on first
use. The old local development path `framework/lexical/database/lexicon.sqlite`
still takes precedence when present.

Runtime does not download sources and does not parse raw XML, OSIS, TSV, or
JSON source files.

Do not place raw XML, downloaded dictionaries, or other source exports in this
directory. If both the local database and the packaged archive are missing,
Word Study must report unavailable deterministic lexical data rather than
substituting LLM guesses.

## Rebuilding

Rebuild from pinned source checkouts using the flow and commands in
[`docs/compile-lexicon.md`](../../../docs/compile-lexicon.md), including
`import_greek_strongs --greek-dictionary`, exhaustive verse mapping, and
`build_word_forms`. Validate strictly, run the smoke test, then replace the
packaged archive with a deterministic archive:

```bash
gzip -n -9 -c framework/lexical/database/lexicon.sqlite \
  > framework/lexical/database/lexicon.sqlite.gz
```

After stamping and replacing the archive, regenerate SHA-256 values, row counts,
and the logical hash in `lexicon.manifest.json` using
`python -m framework.lexical.tools.logical_hash --database <expanded-db>`
plus archive and expanded hashes. Commit `DATA-LICENSE.md` and the license,
attribution, and change notices with the archive.

Validate the materialized database strictly and run the smoke test before
committing a replacement archive.
