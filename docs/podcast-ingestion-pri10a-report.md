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

## 3. Generic multi-podcast scalability (PRI9 target extension)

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

Evidence: `.bhf-benchmark-evidence/pri10a/scale-1.json`, `scale-5.json`,
`scale-10.json` (ignored local evidence). Key measurements:

| Metric | 1x (610 generic + 610 Naked) | 5x (3,050 + 3,050) | 10x (6,100 + 6,100) | PRI9 target 1x/5x/10x | Result |
|---|---:|---:|---:|---|---|
| Cold catalogue init (ms) | 371.12 | 429.36 | 294.44 | <=500 / 1000 / 1500 | Met |
| Warm unfiltered p95 (ms) | 0.57 | 0.55 | 0.50 | <=10 / 20 / 50 | Met |
| Warm source filter p95 (ms) | 0.55 | 0.71 | 0.83 | <=2 / 3 / 5 | Met |
| Warm generic source filter p95 (ms) | 0.42 | 0.58 | 0.65 | no separate PRI9 target; measured | Recorded |
| Warm text p95 (ms) | 7.71 | 13.98 | 22.64 | <=25 / 50 / 150 | Met |
| Warm reference p95 (ms) | 1.38 | 2.79 | 5.00 | <=2 / 5 / 10 | Met |
| First text index init (ms) | 74.20 | 169.16 | 284.80 | <=200 / 250 / 400 | Met |
| First reference index init (ms) | 81.79 | 95.51 | 116.10 | <=250 / 350 / 500 | Met |
| Deep pagination offset difference (%) | 2.26 | 2.84 | 1.45 | <=20 | Met |
| Concurrency 8 errors | 0 | 0 | 0 | 0 | Met |
| Concurrency 8 p95 (ms) | 30.26 | 43.78 | 79.66 | <=50 / 70 / 100 | Met |
| Concurrency 8 throughput (rps) | 480.13 | 247.82 | 150.76 | >=300 / 220 / 150 | Met |
| Narrative Explorer first projection (ms) | 284.36 | 963.33 | 1854.02 | no separate PRI9 target; measured | Recorded |
| Narrative Explorer warm projection p95 (ms) | 224.36 | 867.60 | 1951.97 | no separate PRI9 target; measured | Recorded |
| Offline `podcast_public` pack JSON (MiB) | 4.07 | 19.73 | 39.31 | no separate PRI9 target; measured | Recorded |
| Static staged deployment subtotal (MiB) | 220.33 | 231.72 | 245.98 | <=230 / 280 / 350 | Met |
| Single-source artifact probe (MiB) | 1.40 | 7.00 | 14.01 | <=10 / 25 / 50 | Met |
| Forbidden work count | 0 | 0 | 0 | 0 | Met |
| **Peak RSS (MB)** | **180.03** | **383.28** | **590.83** | **<=160 / 220 / 300** | **Unmet (all factors)** |

Honest unmet result: the preserved PRI9 peak RSS target is not met when the
generic adapter carries 610/3,050/6,100 observations in addition to the Naked
Bible collection and CKL. The measured podcast-only peaks are 180.03 MB,
383.28 MB, and 590.83 MB against targets 160 MB, 220 MB, and 300 MB. Offline
pack build peaks were 198.12 MB, 445.25 MB, and 713.75 MB; HTTP harness peaks
were 310.31 MB, 889.92 MB, and 1407.42 MB. All other 14 of 15 preserved targets
passed at all three factors. The offline pack includes all four source IDs
without duplicates, and the generic filter count matched the expected source
count at each factor.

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
- Targeted podcast/research suite (`tests/test_podcast_research_pri2.py` through
  `pri10a`, `test_unified_research.py`, `test_unified_research_route.py`,
  `test_research_trails.py`, `test_narrative_explorer_api.py`): 264 passed,
  1 warning.
- Playwright Chromium and WebKit browser suites (`tests/playwright` and
  `tests/webkit`, including podcast and console tests): 85 passed, 1 warning.
- Selenium Chrome GUI smoke (`tests/gui/test_smoke.py`): 3 passed. Relevant
  Selenium GUI files for podcast, public projection, research trails, and
  offline/PWA behavior (`test_naked_bible_catalog.py`,
  `test_unified_research_library.py`, `test_naked_bible_public_beta_journey.py`,
  `phase5d6/test_research_trails.py`, `ne11d1/test_ne11d3_offline.py`,
  `test_pwa_offline.py`): 37 passed. The full 271-test `tests/gui -m "not slow"`
  run was stopped after a partial run to bound local runtime; it is not
  claimed as a completed full GUI pass.
- Security, release, and packaging tests (`tests/test_security_hardening.py`,
  `tests/test_vercel_packaging.py`, `test_release_management_workflows.py`,
  `test_full_release_regression_workflow.py`): 33 passed.
- Full non-GUI regression (`python -m pytest -q -n 4 --dist loadfile
  --ignore=tests/gui --ignore=tests/playwright`): 3269 passed, 65 skipped,
  4 warnings, 6024 subtests passed; 5 failed. Three failures were fixed and
  retested: the Vercel config test now asserts the tightened include patterns,
  the LX7 service-worker version assertion was aligned to the PRI9 `v90`
  service worker, and the new report no longer contains a local absolute path
  (`3 passed`). Two failures are local environment preconditions, not changed
  code: the PRI8 fake-tool PR-title test exceeds the 200-character title limit
  only when `TMPDIR` is a long macOS temporary path (passes with short `TMPDIR`,
  `1 passed`), and the GUI diagnostics test expects the ignored `.bhf` directory
  to exist (passes with a temporary `.bhf`, `2 passed`).
- Docker build/smoke: blocked by unavailable Docker daemon (above).
- Hosted Vercel measurement: blocked by no CLI/project link/token (above).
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
| PRI10A | PDF extraction, bounded refresh, generic scale, deployment boundary, smoke instructions, metadata-only plans | `tests/test_podcast_research_pri10a.py`; scale/deployment evidence; this report. |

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
4. **Memory target unmet:** preserved PRI9 peak RSS targets fail at 1x/5x/10x
   with the additional 610/3,050/6,100 generic observations; all other 14
   targets pass. Reduce per-record memory or revise the target through an
   explicit owner decision before claiming full PRI9 target compliance.
5. **Pilot rights decisions:** Forgotten Jesus and BEMA Discipleship remain
   metadata-only; no pilot ingestion or enablement may begin until written
   acquisition, processing, quotation, and publication decisions (and BEMA's
   third-party transcript host decision) are recorded.
