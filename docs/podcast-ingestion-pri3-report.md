# PRI3 implementation report - resumable discovery, metadata verification, authorized acquisition, and normalization

Status: implemented for review on the existing draft PR to `preview` from
worktree `plaisio-podcast-ingestion`, branch `feature/podcast-research-ingestion`
(draft PR #143). The PR remains draft.

This phase implements podcast ingestion stages 1-4 only. It does not begin PRI4,
implement AI extraction, build the Research Console, change production behavior,
alter CKL content, modify Naked Bible archives or public artifacts, weaken CI
gates, merge, or promote to `master`.

All acquisition and normalization runs use synthetic fixtures and mocked network
responses. No real Forgotten Jesus or BEMA transcript was acquired. No
transcript or private state is committed or included in deployment packages.

## Changed and added files

- `framework/research/podcasts/security.py`: HTTPS URL validation, host
  allowlists, credentials/ports/encoded traversal rejection, private-network DNS
  resolution checks, safe path joining, safe XML parsing with DTD/entity
  rejection and size/depth limits.
- `framework/research/podcasts/fetching.py`: `SafeFetcher` with redirect-by-
  redirect destination validation, bounded redirects/bytes/retries, content-type
  checks, fixture and urllib transports, and auth/usage-limit pause
  classification without retry.
- `framework/research/podcasts/storage.py`: isolated state root resolution,
  atomic writes, per-episode revision checkpoints with attempt history, source
  cache manifest and checksummed blobs, normalized document storage, run state,
  quarantine of leftover temporary files, recovery, and status summaries.
- `framework/research/podcasts/adapters.py`: generic source adapter interface
  with reusable RSS/Atom and HTML archive discovery, episode page metadata
  parsing, and read-only Naked Bible adapter compatibility.
- `framework/research/podcasts/transcript.py`: deterministic UTF-8 text, HTML,
  and timed-marker normalization with paragraph, chunk, optional page, and
  optional timestamp locators validated by PRI2 `validate_locator`.
- `framework/research/podcasts/pipeline.py`: independently runnable discovery,
  metadata verification, acquisition, and normalization stages plus recovery.
- `framework/research/podcasts/errors.py` and
  `framework/research/podcasts/__init__.py`: PRI3 error codes and exports.
- `tools/podcast_research.py`: PRI3 `discover`, `verify-metadata` (`verify`),
  `acquire`, `normalize`, `retry`, optional-source `status`, `cache status`,
  `recover`, `--dry-run`, stage aliases, and test-only mocked transport fixture
  support. Existing PRI1/PRI2 commands are preserved.
- `tests/fixtures/podcast_research/pri3/`: synthetic teaching source registry,
  RSS feed, HTML archive with unsafe links, three episode pages, three synthetic
  transcript styles (form-feed pages, timed markers, plain text), and mocked
  transport responses.
- `tests/test_podcast_research_pri3.py`: PRI3 security, adapter, stage,
  incremental, interruption, CLI, fixture, and compatibility tests.
- Documentation updates: `docs/podcast-ingestion-registry-and-validation.md`
  (PRI3 commands, state layout, normalized representation, error codes,
  limitations), `docs/podcast-ingestion-roadmap.md` (PRI3 status),
  `docs/podcast-ingestion-architecture.md` (implementation paths), and
  `docs/README.md` (index entry).

## Implemented stage behavior

- **Discovery** reads a source's official RSS/Atom feed and HTML archive through
  the reusable adapter, merges candidates, reconciles stable episode identity
  with PRI2 GUID rules (`reconcile_episode_identity`), rejects non-official or
  unsafe links, and writes one checkpoint per episode and bounded batch cursor.
- **Metadata verification** fetches each episode page through the safe fetcher,
  compares title, publication date, and transcript link, records verification
  status (`verified` or `partially_verified`) and conflicts, and follows the
  Naked Bible read-only path when registered.
- **Acquisition** checks acquisition authorization alone before any request,
  fetches only the official transcript URL through the safe fetcher, stores raw
  bytes under a checksummed cache blob with manifest provenance (requested URL,
  final URL, redirect chain, retrieval time, HTTP status, content type, byte
  size, checksum, and rights decision reference), and enforces processing
  independence.
- **Normalization** checks processing authorization independently, requires a
  current complete acquisition checkpoint and matching cache blob, verifies the
  blob checksum, and writes a deterministic normalized document. Paragraph and
  chunk anchors are always generated; page locators exist only for form-feed
  pages; timestamp locators exist only for explicit timed markers. No timestamps
  or page numbers are invented, and no excerpt field is added.
- **Incremental updates and revisions**: discovery fingerprint uses observed
  metadata and adapter version; verification fingerprint uses discovery/registry
  episode fields and adapter version; acquisition fingerprint uses episode
  metadata, transcript URL, acquisition rights, and adapter version;
  normalization fingerprint uses episode hash, transcript checksum, origin URL,
  parser version, and processing rights. Quotation and publication decisions do
  not change stage inputs. Same fingerprint complete checkpoints skip. Failed or
  paused checkpoints keep the same revision and append attempts. Changed inputs or
  `--force` create the next revision and preserve earlier checkpoint files,
  cache blobs, and normalized documents.
- **Interruption recovery**: checkpoints are written atomically after each
  episode, a bounded batch returns a cursor, completed episodes skip on resume,
  and leftover atomic temporary files are recovered into quarantine and never
  accepted as checkpoints. A killed worker preserves earlier complete
  checkpoints.
- **Pause behavior**: HTTP 401/403, HTTP 429, rate-limit exhaustion headers, and
  provider usage-limit JSON bodies pause the source immediately with no retry.
  Further stage calls return paused and issue zero requests until `retry
  --reset-pause`. Transient 408/425/5xx responses retry up to `--max-retries`
  (default 2, total 3 attempts). Permanent 4xx, unsafe, oversized, and parse
  failures are not retried.
- **Dry-run**: all stage commands plan from registry and local state with zero
  persistent writes and zero network requests. Exit code `0` is success or
  dry-run, `2` is paused or blocked by authorization, and `1` is an error.
- **Isolation**: default state root is `.bhf-data/podcast-research`
  (`BHF_PODCAST_STATE_DIR` or `--state-dir` override). Inside the repository only
  ignored `.bhf-data` and `.bhf-benchmark-evidence` roots are allowed; tracked
  paths, symlinks, absolute path parts, and `..` traversal are rejected.
  Benchmark evidence uses `.bhf-benchmark-evidence/`, outside the release
  path-sanitization scan scope, not `docs/` or `.bhf-data/`.

## Measured verification results

Run from the isolated worktree using `.venv/bin/python` and local ignored state
roots. No real network transcript source was used.

| Check | Measured result |
|---|---|
| `python tools/validate.py framework/` | Exit `0`: `OK — 94 module(s) valid.` |
| `python -m pytest -q tests/test_podcast_research_pri3.py` | Exit `0`: `45 passed in 7.17s`. |
| Targeted regression set (PRI3 and PRI2 tests plus Naked Bible research, public beta, editorial preview, public projection, reconciliation, consolidation, verification, batch runner, unified research, unified research route, research trails, research category coverage, Narrative Explorer API, CKP4, CKP5, release path sanitization, and Vercel packaging) | Exit `0`: `265 passed, 1 skipped, 1 warning in 25.30s`. The skip is the existing Naked Bible deterministic transcript rebuild condition requiring private local transcript cache. |
| CLI acceptance flow with synthetic PRI3 fixtures | All stage and status commands exit `0`; dry-run exits `0` with unchanged state snapshot. Details below. |
| `python scripts/check_research_integrity.py --artifacts .bhf-benchmark-evidence/pri3/research-integrity --database .bhf-benchmark-evidence/pri3/ckl-integrity.sqlite` | Exit `0`: `tests=7 failures=0 skipped=1`; CKL JSON validation, CKL SQLite build/verify, Naked Bible archive validate/report, and beta artifact validation pass. `naked-bible-beta-verify` skipped with its existing private-cache reason. |
| `python tools/naked_bible_research.py validate` | Exit `0`; stdout SHA-256 `c8cbecec28ff6e045a0f020db33b9aae6d237e5e028a6671f4b83d42f15fdd6c` (unchanged from PRI2 baseline). |
| `python tools/naked_bible_research.py report` | Exit `0`; stdout SHA-256 `a079218a7995d6d306d0a4ca8bd6660b5a34566c928ddcde32b504ac50668ffd` (unchanged). |
| `python tools/naked_bible_research.py export-public --output <ignored path>` | Exit `0`; exported file SHA-256 `8047e893932eb6d89beb263b42a99563e033cf77cf4102b3aa5cd8b7174a0a95`, byte-identical to committed `bhf_web/data/naked_bible_public.json`. |
| `python scripts/validate_naked_bible_artifacts.py` | Exit `0`; stdout SHA-256 `de5cf508030fc07dc4aa60057196a06941c3d6034974f374c500620ca7f0253e` (unchanged). |
| `python tools/naked_bible_public_beta.py verify` | Exit `1`, pre-existing condition: deterministic rebuild reports mismatches because the private local transcript cache is not present; committed artifacts validate separately and hashes are unchanged. No files changed. |
| `python tools/podcast_research.py fixtures validate` | Exit `0`, `valid: true`, PRI2 registry (3 sources), proposal, public artifact, 4 locator types, PRI3 registry (1 source), and PRI3 transport fixture valid. |
| `git diff --check` | Exit `0`. |

### CLI acceptance measurements

Commands used the synthetic PRI3 registry and transport fixture with an isolated
ignored state directory. JSON outputs and evidence were kept under the ignored
`.bhf-benchmark-evidence/pri3/` root.

| Stage or command | Exit | Writes | Network requests | Pending | Processed | Skipped | Blocked | Failed | Rejected |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `discover --source pri3-teaching --limit 20` | 0 | 3 | 2 | 3 | 3 | 0 | 0 | 0 | 2 |
| `verify-metadata --source pri3-teaching --limit 20` | 0 | 3 | 3 | 3 | 3 | 0 | 0 | 0 | 0 |
| `acquire --source pri3-teaching --limit 20` | 0 | 9 | 3 | 3 | 3 | 0 | 0 | 0 | 0 |
| `normalize --source pri3-teaching --limit 20` | 0 | 3 | 0 | 3 | 3 | 0 | 0 | 0 | 0 |
| Repeat `discover` | 0 | 0 | 2 | 0 | 0 | 3 | 0 | 0 | 2 |
| Repeat `normalize` | 0 | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 |
| `status --source pri3-teaching` | 0 | 0 | 0 | - | - | - | - | - | - |
| `discover --dry-run` | 0 | 0 | 0 | - | - | - | - | - | - |

- Status reported 3 cache entries, 3 normalized documents, and no leftover
  temporary files. Source-less `status` also returned exit `0` and listed the
  single local source.
- Dry-run left a SHA-256 snapshot of every state file unchanged.
- Normalized document measurements from the three fixture transcript styles:
  - plain: `locator_types = ["chunk", "paragraph"]`, 3 locators, 2 paragraphs,
    `page_count = null`, 0 timestamp segments.
  - form-feed pages: `locator_types = ["page", "chunk", "paragraph"]`, 10
    locators, 6 paragraphs, `page_count = 3`, 0 timestamp segments.
  - timed: `locator_types = ["timestamp", "chunk", "paragraph"]`, 7 locators,
    3 paragraphs, 3 timestamp segments, `page_count = null`.
- The archive fixture included an insecure `http` link and an external host
  link; discovery rejected both with structured URL security errors.

## Security and isolation evidence

- URL validation tests reject non-HTTPS, non-allowlisted hosts, credentials,
  non-default ports, raw/encoded `..` traversal, backslashes, loopback/private
  IPv4/IPv6 hosts, `localhost`, `file:`, and `javascript:` URLs.
- Redirect tests reject redirects to a non-allowlisted host or a private network
  destination before the destination is requested, and record the rejected
  error without a cache entry.
- XML parser tests reject `DOCTYPE`/`ENTITY` and external entity payloads, and
  enforce size and nesting limits.
- Fetch tests reject oversized responses, unsupported content types, and
  malformed JSON/HTML/feed/transcript content. Fixture transport rejects
  traversal body paths.
- State tests reject unsafe state roots, source/episode/doc path traversal,
  symlink escape, corrupted cache blobs, and tracked in-repository state roots.
- Authorization tests prove missing acquisition authorization produces zero
  source acquisition requests and a machine-readable blocked checkpoint.
  Processing authorization is tested independently.
- Deployment and repository hygiene tests confirm `.gitignore`, `.vercelignore`,
  `vercel.json` include files, and `MANIFEST.in` do not include local state,
  normalized transcripts, cache blobs, or benchmark evidence; no production
  runtime module imports the new ingestion modules.
- Local PRI1/PRI2 temporary test outputs that contained machine paths were moved
  from `.bhf-data/` to ignored `.bhf-benchmark-evidence/`. The repository release
  path-sanitization test and Vercel packaging test pass.

## Compatibility evidence

Naked Bible and public artifacts are byte-identical before and after PRI3 changes.

| Artifact | Baseline SHA-256 | Resulting SHA-256 | Result |
|---|---|---|---|
| `bhf_web/data/naked_bible_public.json` | `8047e893932eb6d89beb263b42a99563e033cf77cf4102b3aa5cd8b7174a0a95` | `8047e893932eb6d89beb263b42a99563e033cf77cf4102b3aa5cd8b7174a0a95` | Byte-identical |
| `bhf_web/data/naked_bible_public_beta.json` | `b4b3e627e88480307fb81af1ee74c4de7512c1f92155852c3b71bd902958fa7e` | `b4b3e627e88480307fb81af1ee74c4de7512c1f92155852c3b71bd902958fa7e` | Byte-identical |
| `bhf_web/data/naked_bible_community_beta.json` | `b4b3e627e88480307fb81af1ee74c4de7512c1f92155852c3b71bd902958fa7e` | `b4b3e627e88480307fb81af1ee74c4de7512c1f92155852c3b71bd902958fa7e` | Byte-identical |
| `framework/research/naked_bible/archive.json` | `aec2039b5c92202827d9386ba344ecd131097030b35e78ac4771177084c4656e` | `aec2039b5c92202827d9386ba344ecd131097030b35e78ac4771177084c4656e` | Unchanged input |
| `docs/narrative-explorer/naked-bible-transcript-audit/public-beta/public-beta-audit.json` | `6a01d13c3b09989e5b658550eacc12f02696c148d4717128233dd1dea2ca82e0` | `6a01d13c3b09989e5b658550eacc12f02696c148d4717128233dd1dea2ca82e0` | Unchanged input |

Existing PRI2 Naked Bible compatibility round-trip and public projection tests
remain passing. No CKL JSON, CKL SQLite input, NE-9C, or NE-10 record changed.
`vercel.json` `includeFiles`, `.vercelignore`, and `MANIFEST.in` remain unchanged.

## Limitations and notes

- PRI3 normalizes UTF-8 text extracted from form-feed PDF-like text, plain text,
  HTML, SRT/VTT-style timed markers, and bracketed timestamp markers. It does not
  parse raw PDF binary streams; a future phase can add extraction while keeping
  the same deterministic locator contract. **PRI10A update:** raw PDF extraction
  with page locators is now implemented in `pdf_transcript.py` and
  `transcript-normalizer/1.1`; see `docs/podcast-ingestion-pri10a-report.md`.
- Acquisition skips unchanged metadata and transcript URL without a network
  request. To detect changed bytes at the same URL, use changed metadata/URL or
  an explicit `--force` acquisition refresh; changed bytes then create a new
  revision and new normalized document while preserving older revisions.
  **PRI10A update:** bounded same-URL `refresh` with cache checksum revalidation
  is now implemented; unchanged refresh performs zero writes and changed refresh
  preserves history and source registry revisions. See
  `docs/podcast-ingestion-pri10a-report.md`.
- Authentication or usage-limit pauses require an operator to address the cause
  and call `retry ... --reset-pause`; calls without reset make zero requests.
- The Naked Bible public beta verify command remains dependent on the private
  local `plaisio-source-cache/text` transcript cache. Its existing failure is
  reported, and committed public-beta artifacts are validated separately.
- No full browser suite, Docker build, Vercel hosted bundle, Playwright suite, or
  production release gate was run; no runtime production, deployment, or public
  artifact input changed.

## Implementation acceptance checklist

1. [x] Generic podcast source adapter interface with reusable RSS and HTML
   discovery; tests cover feed/HTML merge, unsafe links, and metadata parsing.
2. [x] Discovery, metadata verification, authorized acquisition, and
   deterministic normalization are independently executable stages and CLI
   commands.
3. [x] CLI includes discovery, verification (aliases), acquisition, normalization,
   status, dry-run, retry, cache status, and recovery commands with documented
   exit codes.
4. [x] PRI2 episode identifiers, GUID reconciliation, schemas, validators, and
   fingerprints are reused; repeat discovery produces no duplicates, changed
   metadata retains stable identity, and changed content creates a new revision
   retaining history.
5. [x] Atomic per-episode checkpoints, incremental updates, bounded batches, and
   interruption recovery are tested, including a killed worker process.
6. [x] Normalization is deterministic and preserves paragraph, chunk, page, and
   timestamp locators only where source material provides them; no locators are
   invented.
7. [x] Source hashes, retrieval provenance, normalization versions, and
   independent acquisition/processing rights decisions are recorded.
8. [x] Completed batch work is preserved on interruption and only unfinished or
   changed episodes are reprocessed.
9. [x] Authentication errors and provider usage limits pause processing with no
   repeated retries until explicit reset.
10. [x] Host allowlists including redirects, unsafe URL/path/traversal/private
    network/XML/oversized/malformed content rejection, isolated ignored local
    storage, dry-run zero writes, and independent authorization are verified.
11. [x] Synthetic fixtures and mocked network responses are used only; no real
    Forgotten Jesus or BEMA transcript was acquired.
12. [x] Naked Bible archives and public artifacts remain byte-identical; no
    private state or transcript material is committed or included in public
    deployment packages.
13. [x] PRI3 acceptance tests, targeted regressions, framework validation,
    research integrity validation, and `git diff --check` pass; skipped existing
    private-cache checks are reported with their documented reason.

## Reproduction commands

```sh
.venv/bin/python tools/validate.py framework/
.venv/bin/python -m pytest -q tests/test_podcast_research_pri3.py
.venv/bin/python -m pytest -q \
  tests/test_podcast_research_pri3.py tests/test_podcast_research_pri2.py \
  tests/test_naked_bible_research.py tests/test_naked_bible_public_beta.py \
  tests/test_naked_bible_editorial_preview.py tests/test_naked_bible_public_projection.py \
  tests/test_naked_bible_reconciliation.py tests/test_naked_bible_consolidation.py \
  tests/test_naked_bible_verification.py tests/test_naked_bible_batch_runner.py \
  tests/test_unified_research.py tests/test_unified_research_route.py \
  tests/test_research_trails.py tests/test_research_category_coverage.py \
  tests/test_narrative_explorer_api.py tests/test_ckp4_research_index.py \
  tests/test_ckp5_storage_and_scripture.py tests/test_release_path_sanitization.py \
  tests/test_vercel_packaging.py
.venv/bin/python tools/podcast_research.py fixtures validate
.venv/bin/python tools/naked_bible_research.py validate
.venv/bin/python tools/naked_bible_research.py report
.venv/bin/python tools/naked_bible_research.py export-public --output <ignored path>
.venv/bin/python scripts/validate_naked_bible_artifacts.py
.venv/bin/python scripts/check_research_integrity.py \
  --artifacts .bhf-benchmark-evidence/pri3/research-integrity \
  --database .bhf-benchmark-evidence/pri3/ckl-integrity.sqlite
.venv/bin/python tools/podcast_research.py discover \
  --source pri3-teaching --registry tests/fixtures/podcast_research/pri3/registry.json \
  --state-dir <ignored state dir> \
  --transport-fixture tests/fixtures/podcast_research/pri3/transport.json --limit 20 --json
.venv/bin/python tools/podcast_research.py verify-metadata \
  --source pri3-teaching --registry tests/fixtures/podcast_research/pri3/registry.json \
  --state-dir <ignored state dir> \
  --transport-fixture tests/fixtures/podcast_research/pri3/transport.json --limit 20 --json
.venv/bin/python tools/podcast_research.py acquire \
  --source pri3-teaching --registry tests/fixtures/podcast_research/pri3/registry.json \
  --state-dir <ignored state dir> \
  --transport-fixture tests/fixtures/podcast_research/pri3/transport.json --limit 20 --json
.venv/bin/python tools/podcast_research.py normalize \
  --source pri3-teaching --registry tests/fixtures/podcast_research/pri3/registry.json \
  --state-dir <ignored state dir> \
  --transport-fixture tests/fixtures/podcast_research/pri3/transport.json --limit 20 --json
.venv/bin/python tools/podcast_research.py status --source pri3-teaching \
  --state-dir <ignored state dir> --json
git diff --check
```
