# Lexical database

This directory holds the committed packaged runtime database:

```text
framework/lexical/database/lexicon.sqlite.gz
```

The compressed archive is tracked in Git and included by package data
(`database/*.sqlite.gz`). It contains a schema version 3 SQLite database built
from pinned, inspected Open Scriptures, MorphGNT, and MACULA Greek sources as
described in [`docs/compile-lexicon.md`](../../../docs/compile-lexicon.md).
It includes Hebrew, Aramaic, and Greek dictionary entries, verse tokens, word
forms, and the OSHB exception verse map, with source provenance rows.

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

Rebuild from pinned source checkouts and replace the packaged archive with:

```bash
gzip -n -9 -c framework/lexical/database/lexicon.sqlite \
  > framework/lexical/database/lexicon.sqlite.gz
```

Validate the materialized database strictly and run the smoke test before
committing a replacement archive.
