# PRI10A report: final podcast ingestion integration and pilot readiness

Date: 2026-12-30
Branch: `feature/podcast-research-ingestion`
Draft PR: #143 (base `preview`)
Scope: PRI10A only. No merge, promotion, real podcast ingestion, public source
enablement, or synthetic publication.

## 1. Integration and reconciliation

- Reconciled with `origin/preview`: merge base
  `ab08edad8cbbfb540f4e53440b35f15854d521ef`; branch had 10 commits ahead of
  `origin/preview` and none behind at session start. No merge or rebase was used.
- Preserved PRI1–PRI9 functionality and merged PLAISIO code. No CKL JSON, NE-9C,
  NE-10, Naked Bible artifact, or retired commentary route was changed.
- Updated the architecture, data contract, roadmap, PRI3 limitations, and
  operations runbook to match the PRI10A behavior.

## 2. Pilot-readiness limitations resolved

### 2.1 Deterministic raw PDF extraction

New module: `framework/research/podcasts/pdf_transcript.py`
(`pdf-transcript/1.0`). It is pure Python with no new dependency.

- Supports classic PDF objects, object streams, page trees, Flate/ASCIIHex/
  ASCII85 streams, simple/composite fonts with ToUnicode CMaps, and page-order
  text extraction.
- Preserves page order and page locators. Real blank pages remain in
  `page_count` and page locators.
- Normalizer version is `transcript-normalizer/1.1`; PDF documents carry the
  `pdf_text_extracted` quality flag and `content_type: application/pdf`.
- Fails closed with stable errors: malformed/truncated PDFs and bad streams
  map to `TRANSCRIPT_MALFORMED`; encrypted PDFs and unsupported filters map to
  `TRANSCRIPT_UNSUPPORTED`; textless PDFs map to `TRANSCRIPT_EMPTY`.
- `application/pdf` and `application/x-pdf` are allowed acquisition content
  types (`application/x-pdf` normalizes to `application/pdf`).
- Interrupted extraction was tested by raising a simulated `KeyboardInterrupt`
  during PDF extraction. The state tree stayed byte-identical, no partial
  normalization checkpoint was created, and a retry succeeded.

### 2.2 Bounded same-URL refresh and checksum revalidation

New `run_refresh` in `framework/research/podcasts/pipeline.py` and CLI stage
`refresh` (also accepted by `retry --stage refresh`).

- Re-fetches the same official transcript URL within `--limit`/`--offset`
  bounds and supports `--only-episode`.
- Revalidates the existing cached blob against the manifest/checkpoint checksum
  before comparing new bytes. A missing blob returns `CACHE_BLOB_MISSING`; a
  corrupted blob returns `CACHE_INTEGRITY_ERROR`, with zero writes and unchanged
  state.
- Unchanged bytes: zero writes, no new acquisition or normalization revision,
  no manifest or checkpoint changes.
- Changed bytes: stores a new cache blob and manifest entry while retaining old
  blobs and entries; writes a new acquisition checkpoint revision with
  `refresh: true`, new checksum, and `previous_checksum_sha256`; retains all
  earlier acquisition checkpoints; normalization creates a new revision and
  normalized document while retaining older documents. The source registry
  revision is unchanged.
- Dry-run performs zero writes and zero network requests. Missing acquisition
  authorization returns `blocked` with zero network requests and zero writes.
  Authentication/usage-limit errors pause the source as in acquisition.
- Tests cover malformed/encrypted/truncated/textless/bad-Flate PDFs, PDF end-to-
  end acquisition and normalization, interrupted extraction recovery, unchanged
  refresh, changed refresh history preservation, corrupt cache detection,
  dry-run, authorization blocking, and bounded `has_more` pagination.

## 3. Generic multi-podcast scalability and PRI10A performance remediation

Updated `tools/ckp5/podcast_pri9_scale.py` so each run loads:

- Synthetic Naked Bible observations: 610 / 3,050 / 6,100 (retained from PRI9).
- Generic public adapter observations: 610 / 3,050 / 6,100 total, distributed
  across three temporary sources (`pri9-synthetic-alpha`, `pri9-synthetic-beta`,
  `pri9-synthetic-gamma`): 204/203/203, 1017/1017/1016, and 2034/2033/2033.
- CKL and study SQLite databases retained at 1x.
- Original `GROWTH_TARGETS` unchanged. Synthetic data stayed in memory/temporary
  directories and was never committed or deployed.
- Added offline pack measurement for `build_offline_pack("podcast_public")` and
  retained deployment package measurements. The PRI9 `build_public_podcast_projection`
  duplicate generic source listing was fixed so each enabled generic source
  appears once in the offline projection.

### 3.1 Measured bottlenecks and remediation

Profiling at 5x/10x identified the following retained memory sources. The
remediation is implemented in application code and the measurement harness;
no research content, source attribution, provenance, or acceptance target was
weakened or removed.

- **Synthetic fixture construction and harness retention:** the harness deep
  copied 610/3,050/6,100 Naked Bible observations and retained per-source
  observation lists plus 40 MB JSON strings/bytes while writing artifacts.
  The harness now shallow-copies top-level synthetic provider records while
  sharing immutable nested data, streams artifacts/manifests through a temporary
  file with incremental SHA-256, and counts JSON bytes incrementally. Isolated
  child-process probes separate interpreter/import memory, provider
  construction, fixture generation, and runtime memory.
- **Duplicate artifact and record representations:** `podcast_public` validation
  now returns the validated observation mapping in place and releases raw
  artifact bytes before generic validation. Catalogue rows are compact slot
  records with pooled immutable reference/subject/status tuples; full records
  are hydrated lazily from the original observation/source only for returned
  pages, with a bounded 256-record materialization cache.
- **Searchable text cache:** the joined per-record `tuple[str, ...]` text cache
  (39.52 MB approximated at 10x) was replaced by a lazy inverted part index
  (`_SearchableTextIndex`, 17.98 MB estimated at 10x, 88,296 tokens) with exact
  single-token substring semantics and a fallback to exact joined text for
  queries containing whitespace. Compact podcast/Naked rows extract the same
  token parts directly without building full records; token-set parity was
  checked against materialized records. Canonical search-text reuse is primed
  only for returned canonical pages, bounded by canonical record IDs.
- **Narrative Explorer projection:** podcast lookup records omit unused
  duplicate fields; redundant deep copies in external projection helpers were
  removed (default `to_dict()` still returns isolated copies, verified by
  CKP3 isolation tests; the service uses its owned-copy path); projection
  dataclasses use slots; `_jsonable` avoids copying already-safe containers
  when the service owns the output; and a bounded single-entry projection cache
  keys on resolved passage, study/CKL file signatures, public beta and podcast
  source signatures, and provider identities. Custom providers bypass the
  cache. Warm projection p95 drops to sub-millisecond while first projection
  still builds the full response.
- **HTTP and offline serialization:** Narrative Explorer, podcast offline
  projection, and offline pack routes stream compact UTF-8 JSON with a
  bounded chunk buffer instead of constructing a full JSON string and bytes
  copy. The benchmark client consumes streamed bytes incrementally. The
  offline projection itself preserves the same public payload.
- **Measurement equivalence note:** `projection_bytes` now reports actual
  compact UTF-8 JSON bytes counted incrementally rather than the previous
  Python character-count metric (1x: 4,290,387 characters vs 4,294,874 UTF-8
  bytes; 10x: 40,793,978 vs 40,836,985). The JSON value content is unchanged;
  response-equivalence tests and projection parity checks pass.

### 3.2 Before/after measurements (all 15 preserved targets met)

Evidence: `.bhf-benchmark-evidence/pri10a/scale-1.json`, `scale-5.json`,
`scale-10.json` (before), and `scale-1-final.json`, `scale-5-final.json`,
`scale-10-final.json` (after). Final regression: `.bhf-benchmark-evidence/pri10a/full-non-gui-final.log`.

| Metric (unit) | 1x before -> after | 5x before -> after | 10x before -> after | Target (1x/5x/10x) | Result |
|---|---:|---:|---:|---|---|
| Peak RSS (MB) | 180.03 -> **155.50** | 383.28 -> **213.03** | 590.83 -> **291.75** | <=160 / 220 / 300 | **Met at all factors** |
| Offline pack build peak RSS (MB) | 198.12 -> 167.86 | 445.25 -> 223.33 | 713.75 -> 301.31 | no preserved target; recorded | **Reduced 15–58%** |
| HTTP harness peak RSS (MB) | 310.31 -> 191.56 | 889.92 -> 255.95 | 1407.42 -> 346.39 | no preserved target; recorded | **Reduced 38–75%** |
| Cold catalogue init (ms) | 371.12 -> 307.38 | 429.36 -> 211.81 | 294.44 -> 291.24 | <=500 / 1000 / 1500 | Met |
| Warm unfiltered p95 (ms) | 0.57 -> 0.56 | 0.55 -> 0.55 | 0.50 -> 0.55 | <=10 / 20 / 50 | Met |
| Warm source filter p95 (ms) | 0.55 -> 0.57 | 0.71 -> 0.69 | 0.83 -> 0.82 | <=2 / 3 / 5 | Met |
| Warm generic source filter p95 (ms) | 0.42 -> 0.29 | 0.58 -> 0.60 | 0.65 -> 0.64 | recorded | Recorded |
| Warm text p95 (ms) | 7.71 -> 5.58 | 13.98 -> 8.18 | 22.64 -> 11.28 | <=25 / 50 / 150 | Met |
| Warm reference p95 (ms) | 1.38 -> 1.41 | 2.79 -> 2.90 | 5.00 -> 4.82 | <=2 / 5 / 10 | Met |
| First text index init (ms) | 74.20 -> 102.12 | 169.16 -> 188.91 | 284.80 -> 302.12 | <=200 / 250 / 400 | Met |
| First reference index init (ms) | 81.79 -> 77.76 | 95.51 -> 92.59 | 116.10 -> 110.18 | <=250 / 350 / 500 | Met |
| Deep pagination offset difference (%) | 2.26 -> 7.16 | 2.84 -> 2.60 | 1.45 -> 1.81 | <=20 | Met |
| Concurrency 8 errors | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 | Met |
| Concurrency 8 p95 (ms) | 30.26 -> 22.00 | 43.78 -> 27.04 | 79.66 -> 54.37 | <=50 / 70 / 100 | Met |
| Concurrency 8 throughput (rps) | 480.13 -> 630.97 | 247.82 -> 385.76 | 150.76 -> 258.12 | >=300 / 220 / 150 | Met |
| Narrative Explorer first projection (ms) | 284.36 -> 216.40 | 963.33 -> 706.07 | 1854.02 -> 1399.94 | no preserved target; recorded | **Reduced 24–27%** |
| Narrative Explorer warm projection p95 (ms) | 224.36 -> 0.87 | 867.60 -> 0.87 | 1951.97 -> 0.85 | no preserved target; recorded | **Bounded cache** |
| Narrative Explorer HTTP median / p95 (ms) | 207.70 / 265.64 -> 70.91 / 72.08 | 1016.52 / 1145.28 -> 332.42 / 333.11 | 2201.06 / 2237.08 -> 660.16 / 679.44 | recorded | **Reduced** |
| Offline `podcast_public` pack JSON (MiB) | 4.07 -> 4.07 | 19.73 -> 19.73 | 39.31 -> 39.31 | no preserved target; unchanged content | Recorded |
| Static staged deployment subtotal (MiB) | 220.33 -> 220.40 | 231.72 -> 231.80 | 245.98 -> 246.05 | <=230 / 280 / 350 | Met |
| Single-source artifact probe (MiB) | 1.40 -> 1.40 | 7.00 -> 7.00 | 14.01 -> 14.01 | <=10 / 25 / 50 | Met |
| Forbidden work count | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 | Met |

All 15 preserved targets pass at 1x, 5x, and 10x. The offline pack includes all
four source IDs without duplicates, generic filter counts match the expected
source count at each factor, and all Narrative Explorer source IDs and item
counts are unchanged.

### 3.3 Runtime memory versus fixture and harness overhead

Isolated child-process probes and stage captures show that the peak target is
runtime memory, not synthetic fixture construction or harness overhead:

| Stage (MB) | 1x | 5x | 10x |
|---|---:|---:|---:|
| Harness start (stdlib only) | 25.72 | 25.80 | 25.78 |
| Fixture generation peak (streamed artifacts) | 25.78 | 25.86 | 25.81 |
| Isolated import + service modules probe | 42.19 | 42.19 | 42.14 |
| Isolated synthetic provider construction probe | 56.03 | 58.17 | 60.92 |
| In-process baseline after imports/provider | 63.89 | 65.83 | 68.52 |
| After runtime open | 68.14 | 70.00 | 72.72 |
| After cold catalogue search | 97.89 | 117.69 | 146.44 |
| After warm search/index builds | 125.95 | 155.95 | 194.02 |
| After Narrative Explorer projection (podcast-only peak) | 155.50 | 213.03 | 291.75 |
| Offline pack peak (separate stage) | 167.86 | 223.33 | 301.31 |
| HTTP harness peak (separate process stage) | 191.56 | 255.95 | 346.39 |

Searchable index memory (approximate MB): old joined text cache 11.65 / 24.03 /
39.52 MB versus new inverted postings 9.39 / 13.31 / 17.98 MB, with 49,860 /
66,944 / 88,296 unique part tokens.

### 3.4 Remaining performance limitations

- First Narrative Explorer projection still constructs the complete in-memory
  response (about 1.40 s and a 40.8 MB UTF-8 JSON payload at 10x) because the
  service returns and validates a dict; repeated requests use the bounded
  single-entry cache (~0.85 ms p95). The cached dict is treated as read-only by
  callers; custom providers bypass the cache.
- Offline pack generation still builds the full 39.31 MiB JSON payload in memory
  before the streamed route sends it; the separate 10x offline peak is 301.31 MB,
  just over 300 MB, and is not a preserved `GROWTH_TARGETS` metric.
- Searchable phrase queries (whitespace-containing text) fall back to scanning
  materialized rows for exact joined text; single-token queries use the
  inverted index. First text index initialization is slower than before at 1x
  (102 ms vs 74 ms) and 10x (302 ms vs 285 ms) but remains below target with
  large margins.
- Synthetic 1x/5x/10x workloads remain in-memory/temporary test fixtures; no
  real podcast ingestion or public source enablement was performed.

## 4. Deployment acceptance

### 4.1 Vercel publication boundary

`vercel.json` no longer uses `bhf_web/data/**`. `includeFiles` is 227 characters
(limit 256):

```text
{framework/canonical_library/**,framework/lexical/**,framework/commentary/data/tyndale.sqlite,bhf_web/data/naked_bible_*.json,bhf_web/data/podcast_public_sources.json,bhf_web/data/podcast-publication/*/*.{public,manifest}.json}
```

- Only top-level Naked Bible public JSON files, the public registry JSON, and
  `podcast-publication/<source>/<source>.{public,manifest}.json` are included.
- `.vercelignore` and `.dockerignore` deny the publication tree and whitelist
  only those two public artifact suffixes. Private/draft JSON, text files,
  temporary files, nested paths, and undeclared publication sources are excluded.
- `tools/ckp5/vercel_package.py` gained an include-boundary audit. It checks the
  pattern length, rejects the broad glob, classifies tracked data paths, and
  requires a publication artifact source to be enabled in the public registry.
  Current audit: `safe_for_private_or_unpublished_research: true`, violations
  `[]`, matched tracked data files are only the three Naked Bible public JSONs
  and `podcast_public_sources.json`.
- Local static Vercel audit (with CKL SQLite
  `.bhf-benchmark-evidence/pri8/ckl-integrity.sqlite`): staged subtotal
  `196.02 MiB` (205,545,484 bytes), excluding Python runtime/dependencies and
  Vercel build output. Evidence: `.bhf-benchmark-evidence/pri10a/vercel-current.json`.

### 4.2 Wheel, sdist, and Docker behavior with a generic artifact present

A temporary synthetic generic publication artifact (public JSON, manifest,
private JSON, and private text file) was placed under
`bhf_web/data/podcast-publication/pri10a-temp-generic/` and removed after the
check.

- `uv build` succeeded for both artifacts:
  - wheel: 93,193,086 bytes, SHA-256
    `5996ab8dd115a8f607dde2cded1295fde2aecfd0c3282d901bbfd6f8f99d37f3`
  - sdist: 92,402,054 bytes, SHA-256
    `2587cf64417efeb1fd5294a90219acf3da52ad407a6a8f60b5e527ba157c5514`
- Neither the wheel nor the sdist contained `podcast-publication` or synthetic
  private draft paths. `MANIFEST.in` and `pyproject.toml` package data exclude
  nested publication artifacts; top-level public JSON package data is retained.
- Vercel include matches the public artifact and not the private JSON;
  `.vercelignore` excludes private files and includes the allowed public files.
- Docker static boundary: `Dockerfile` keeps `COPY . .`, and `.dockerignore`
  now whitelists only public publication suffixes, so a public artifact enters
  the image context while private/draft files do not.
- **Docker build and runtime smoke were not run:** Docker client 28.3.2 is
  installed, but `docker info` failed with `Cannot connect to the Docker
  daemon at the local Docker socket. Is the docker daemon running?`. Evidence:
  `.bhf-benchmark-evidence/pri10a/docker-info.log`.
- **Hosted Vercel measurement was not run:** no `vercel` CLI, `.vercel` project
  link, or `VERCEL_TOKEN` is available. Only the local static audit above was
  possible.

## 5. Freebuff operator acceptance preparation

- The Research Console already provides the marked synthetic demo workspace and
  Synthetic Freebuff smoke-test workflow. The operating procedure in
  `docs/podcast-ingestion-operations-runbook.md` now gives exact owner steps:
  start the marked demo workspace, sign in, prepare the synthetic smoke job,
  copy the prompt, run Freebuff manually, write one atomic proposal to the job
  inbox, ingest it in Worker Manager, validate the draft/pending/ineligible
  result with console/CLI checks, and record the operator-attested outcome.
- The workflow does not simulate Freebuff, does not substitute fake worker
  results, and stores `console_executed_attended_session: false` in
  `synthetic-smoke-test.json`.
- **Actual operator-attended Freebuff execution remains outstanding.** No
  completion was recorded in PRI10A. The owner must run the manual synthetic
  session and record the outcome only after it succeeds.
- Console smoke workflow and demo tests are included in the console/Playwright
  verification below.

## 6. Metadata-only pilot plans

Created `docs/podcast-ingestion-pri10a-pilot-plans.md` for Forgotten Jesus and
BEMA Discipleship. It records observed official sources, formats, potential
adapter requirements, third-party host considerations (BEMA transcript links
on published Google Docs), and required authorization decisions. No transcript,
show note, PDF, or Google Docs page was acquired or processed; no source was
added to a registry, enabled, or published. Unknown fields and rights remain
`unknown`/`null` pending owner verification and written decisions.

## 7. Final verification

Verification logs are under `.bhf-benchmark-evidence/pri10a/` (ignored local
evidence).

- `python tools/validate.py framework/`: passed, `OK — 94 module(s) valid.`
- `python scripts/validate_naked_bible_artifacts.py`: passed, all four checks
  valid, no errors.
- `python scripts/check_research_integrity.py --database
  .bhf-benchmark-evidence/pri8/ckl-integrity.sqlite`: 7 checks, 0 failures,
  1 documented skip (`naked-bible-beta-verify` needs private
  `plaisio-source-cache/text`, not committed).
- `node --test tests/frontend/*.test.js`: 385 passed.
- Focused performance/research suites (`tests/test_podcast_research_pri10a.py`,
  `test_podcast_research_pri9.py`, `test_podcast_research_pri8.py`,
  `test_ckp4_research_index.py`, `test_unified_research_performance.py`,
  `test_unified_research_route.py`, `test_presentation_bundle_export.py`,
  `test_optional_offline_pack_runtime.py`, `test_research_category_coverage.py`,
  `test_research_trails.py`, `test_ckp3_projection_performance.py`,
  `test_ne6r2_projection_parity.py`, `test_podcast_research_pri2.py`):
  147 passed, 1 warning. Additional Narrative Explorer API/projection tests
  passed in the full regression below.
- Scale harness (`tools/ckp5/podcast_pri9_scale.py 1/5/10`): all 15 preserved
  `GROWTH_TARGETS` met at all three factors; peak RSS 155.50 / 213.03 /
  291.75 MB against 160 / 220 / 300 MB. Evidence:
  `.bhf-benchmark-evidence/pri10a/scale-1-final.json`,
  `scale-5-final.json`, `scale-10-final.json`.
- Full non-GUI regression against the final implementation:
  `TMPDIR=/tmp/pri10a-short .venv/bin/python -m pytest -q -n 4 --dist loadfile
  --ignore=tests/gui --ignore=tests/playwright` with an initialized `.bhf`
  directory: **3274 passed, 65 skipped, 4 warnings, 6024 subtests passed in
  541.10s (0:09:01); 0 failed.** Log:
  `.bhf-benchmark-evidence/pri10a/full-non-gui-final.log`.
- Regression environment preconditions (no assertions or tests weakened): the
  short `TMPDIR=/tmp/pri10a-short` avoids the macOS long temporary path causing
  the PRI8 fake-tool PR-title test to exceed its 200-character title limit; the
  ignored `.bhf` directory satisfies the GUI diagnostics host filesystem
  summary test. Both previously failing tests were verified individually
  (6 passed) and passed in the full run. The other three prior failures were
  already fixed in code/tests as described earlier.
- Browser/GUI suites (`tests/playwright`, `tests/webkit`, Selenium smoke/relevant
  GUI) were not rerun during this final performance remediation checkpoint;
  earlier PRI10A evidence remains in the repository but is not claimed as a new
  final remediation run. This checkpoint was scoped to the complete non-GUI
  regression above, which passed with zero failures.
- Docker build/smoke: blocked by unavailable Docker daemon. Rechecked during
  final acceptance: `docker info` exited 1 with `Cannot connect to the Docker
  daemon` at the local Docker socket (`Is the docker daemon running?`);
  evidence: `.bhf-benchmark-evidence/pri10a/docker-info-final.log`. No Docker
  build or runtime smoke was claimed or performed.
- Hosted Vercel measurement: blocked by no `vercel` CLI, `.vercel` project
  link, or `VERCEL_TOKEN`; only the local static audit above is available.
- `git diff --check`: passed.

## 8. Consolidated PRI1–PRI10A acceptance evidence

| Phase | Scope | Evidence in this run / repository |
|---|---|---|
| PRI1 | Architecture, data contract, roadmap, rights gates | Reviewed and updated docs; no CODE change beyond documented design. |
| PRI2 | Universal registry, schemas, fixtures, locators, CLI validation | `tests/test_podcast_research_pri2.py`; registry/fixture validation in targeted suite. |
| PRI3 | Resumable discovery/verification/acquisition/normalization, cache, revision history | `tests/test_podcast_research_pri3.py`; PDF/refresh additions in PRI10A tests. |
| PRI4 | SQLite queue, worker leases, sessions, inbox ingestion, recovery | `tests/test_podcast_research_pri4.py`. |
| PRI5 | Chunk planning, prompt packages, proposal coverage, validation | `tests/test_podcast_research_pri5.py`. |
| PRI6 | Review queue, rights, editorial review, publication gates | `tests/test_podcast_research_pri6.py`. |
| PRI7 | Private Research Console, backup/restore, security boundaries | `tests/test_podcast_research_pri7.py`; console browser tests. |
| PRI8 | Worker operations, smoke workflow, security, deployment boundaries | `tests/test_podcast_research_pri8.py`; Playwright console tests. |
| PRI9 | Generic public adapter, public artifacts, offline projection, scale packaging | `tests/test_podcast_research_pri9.py`; updated scale evidence in section 3. |
| PRI10A | PDF extraction, bounded refresh, generic scale, deployment boundary, smoke instructions, metadata-only plans, final performance remediation | `tests/test_podcast_research_pri10a.py`; final scale/deployment evidence and peak RSS targets in section 3; this report. |

## 9. Remaining blockers and exact next actions

1. **Docker daemon unavailable:** start Docker Desktop/daemon, then build the
   production image and run the runtime smoke test plus
   `tools/ckp5/docker_acceptance.py`. No Docker build was claimed or performed.
2. **Hosted Vercel access unavailable:** authorize a Vercel project link/token
   and measure the hosted preview bundle and runtime before relying on hosted
   size/performance numbers. Local static audit only.
3. **Actual Freebuff smoke session outstanding:** owner follows the exact steps
   in `docs/podcast-ingestion-operations-runbook.md` and records the
   operator-attested outcome only after the real attended run.
4. **Performance residual limitations (targets met):** all 15 preserved PRI9
   targets pass at 1x/5x/10x, including peak RSS 155.50 / 213.03 / 291.75 MB.
   The 10x offline pack build peak is 301.31 MB (just above 300 MB) because the
   pack payload is still constructed in memory before the streamed route; first
   Narrative Explorer projection still constructs the full response (~1.4 s at
   10x) and the bounded cache is read-only for callers. These are documented
   limitations in section 3.4, not failures of the preserved targets.
5. **Pilot rights decisions:** Forgotten Jesus and BEMA Discipleship remain
   metadata-only; no pilot ingestion or enablement may begin until written
   acquisition, processing, quotation, and publication decisions (and BEMA's
   third-party transcript host decision) are recorded.
