# Word Study

PLAISIO word study support is being built around deterministic Greek and Hebrew
data. The model is an explanation layer only; lexical source data comes from
the local SQLite database.

## Current Runtime

The deterministic Word Study action uses the standalone lexical SQLite
database through an application service layer. The packaged database is
`framework/lexical/database/lexicon.sqlite.gz`; a local
`framework/lexical/database/lexicon.sqlite` takes precedence when present.
When only the archive exists, runtime expands it into the writable runtime
directory (`BHF_DATA_DIR`, `/tmp/bhf-data` on Vercel, or `.bhf-data` locally).
The model explanation path receives compact retrieved lexical context only
after deterministic data is found.

Docker builds generate a seeded lexical database at
`/app/.bhf-seed/lexicon.sqlite` with Hebrew, Aramaic, and Greek entries, verse
tokens, word forms, MACULA Greek Strong's mappings, and the OSHB exception
verse map. On first container start, the entrypoint copies that seed to the
mounted runtime path, `.bhf/lexicon.sqlite` on the host and
`/app/.bhf-data/lexicon.sqlite` in the container, according to the configured
seed policy.

## Runtime Data

When the lexical database is populated, runtime code can retrieve:

- Original-language word with source-supported language (`hebrew`, `aramaic`, or `greek`)
- Lemma
- Transliteration
- Strong's identifier and mapping provenance
- Morphology code and decoded morphology (including Aramaic stems/states and Hebrew/Greek suffixes)
- Concise gloss/definition data
- Verse word positions and verse-map resolution
- Representative occurrences by Strong's number
- Token resolution status (`resolved`, `prefix_or_particle`, or `source_gap`) with reason
- Source attribution

Tokens that are prefixes/particles without a Strong's number are classified
`prefix_or_particle`; Greek compound/zero MACULA mappings are explicit
`source_gap` rows. Word Study reports these statuses instead of inventing an
entry or Strong's number.

If a selected English word cannot be aligned to one original-language token,
the UI should present all original words in the verse and let the user choose.
It should not guess silently.

## Offline Word Study

Settings > Offline Lexicon offers an optional, explicitly installed offline
pack. PLAISIO never downloads the full lexical database automatically. The
LX6 pack is 8,832,836 bytes gzip (budget 10,000,000 bytes) and includes search,
concordance, verse tokens, morphology, Word Study, expanded source depth,
source attribution, edition-gap handling, and client-side alignment for all
tokenized books. Settings shows the download size, progress, status, dataset
version, update availability, retry, cancellation, and removal controls.
Verification uses the versioned manifest and SHA-256; incomplete or corrupt
packs are rejected, and removal deletes no personal study data.

When the device is offline with the pack installed, lexical actions use the
client engine and make no network requests. Imported translations stay
device-local; offline alignment never sends selected translation text to the
server. Without the pack, lexical actions show an explicit unavailable-offline
message. Online requests still use the server and keep the full LX5 depth.
Semantic domains, curated CKL research links, and other online-only content
remain unavailable offline. The offline pack is a compact summary dataset, not
the complete server-SQLite scholarly lexicon.

## Interpretation Guardrails

Word-study displays and model explanations should warn against:

- Root fallacy
- Strong's-number fallacy
- Illegitimate totality transfer
- English reverse-lookup fallacy
- Morphology neglect
- Context neglect
- Frequency fallacy
- Etymology over context

Concise displays should show a brief caution by default, with fuller
explanation available in Scholar View.

## Compact Prompt Context

When a model explanation is requested, PLAISIO should pass compact lexical context,
roughly 150-350 tokens by default. It should include source names and cautions,
but not full lexicon entries, raw XML, SQL, filenames, retrieval scores, or large
occurrence lists.

The answer should distinguish general semantic range from the likely
contextual sense and state uncertainty when the data does not determine a single
sense.

## Troubleshooting

If the device is offline and the optional Offline Lexicon is not installed,
reconnect or install the pack from Settings; the Lexicon and Word Study panels
say that lexical resources are unavailable offline.

If both the local database and `framework/lexical/database/lexicon.sqlite.gz`
are missing, startup logs a diagnostic with the expected path and build
command. Word Study should treat lexical data as unavailable in that state; it
must not invent Hebrew, Aramaic, or Greek definitions, Strong's numbers, or
lexical ranges from model memory.

In Docker, if Word Study is still using an old lexical database, remove
`.bhf/lexicon.sqlite` and rebuild/restart the web container so the image seed is
copied into the mounted runtime directory.

For download, build, and verification commands, see
[`compile-lexicon.md`](compile-lexicon.md). The smoke test intentionally fails
clearly when the database is missing and prints the import command needed to
create it in the runtime location.

Older CKL lexical source-manifest tooling remains documented in
`docs/lexicon-sources.md` for legacy fixtures and broader source imports:

```bash
python tools/import_lexicons.py --output .bhf/ckl.sqlite --source-manifest <manifest.json> --rebuild
```
