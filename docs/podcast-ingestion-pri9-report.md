# PRI9 implementation report - source-independent public runtime, research discoverability, performance, and deployment acceptance

Status: implemented for review on the existing draft PR to `preview` from
worktree `plaisio-podcast-ingestion`, branch `feature/podcast-research-ingestion`
(draft PR #143). The PR remains draft. PRI10 has not started.

This phase adds the read-only, registry-driven public podcast runtime adapter,
generalizes Research Library, Research Trails, Narrative Explorer, and the PWA
integration for explicitly enabled public sources, protects CKP1-CKP5 indexing
and caching, and records scale, HTTP, browser, packaging, and deployment
acceptance evidence. It does not ingest real Forgotten Jesus or BEMA material,
publish synthetic research to the live application, change CKL scholarship or
Naked Bible artifacts, enable any new production source, merge, promote, or
weaken CI gates.

## Changed and added files

- `bhf_web/services/podcast_public.py` and
  `bhf_web/data/podcast_public_sources.json`: public source registry,
  Naked Bible compatibility descriptor, generic public adapter, strict
  artifact/manifest/schema/source/enablement validation, integrity and path
  checks, source-local failure isolation, dataset-version signatures, and
  cached read-only snapshot/index state.
- `bhf_web/services/unified_research.py`: generic public source rows, dynamic
  source labels and filters, facets, pagination, locator rendering, and
  navigation kind `podcast_public_observation`; existing Naked Bible and CKL
  paths remain unchanged.
- `bhf_web/services/narrative_explorer.py` and
  `bhf_agent/presentation/narrative_explorer.py`: generic public source
  lookup provider, category and passage discovery, source metadata,
  attribution, disclosure, explicit/inferred relationship labels, and
  independently attributed competing interpretations.
- `bhf_web/services/research_trails.py`: source-scoped generic public trails
  with Naked Bible trail compatibility preserved.
- `bhf_web/routes/unified_research.py`: public read-only routes
  `/api/research/podcast-sources`,
  `/api/research/podcast-sources/offline`,
  `/api/research/podcast-sources/{source_id}`, and
  `/api/research/podcast-sources/{source_id}/observations/{observation_id}`.
- `bhf_web/offline.py`: deterministic public podcast projection and optional
  `podcast_public` offline pack, metadata, manifest entry, and public-only
  payloads. The existing pack testid `offline-pack-podcast-research` remains a
  compatibility DOM identifier; the public domain, pack ID, and navigation kind
  are `podcast_public`.
- `bhf_web/static/unified-research-library.js`, `resource-router.js`,
  `study-companion.js`, `companion-discoveries.js`, `narrative-explorer.js`,
  `narrative-presentation-policy.js`, `research-trail-reader.js`, `sw.js`,
  `bhf_web/templates/index.html`: dynamic source filters and labels, official
  source links, disclosures, generic observation details, offline pack
  integration, cache version `20261230pri9`, and service worker cache `v90`.
- `vercel.json`, `tests/test_podcast_research_pri9.py`,
  `tests/playwright/test_podcast_research_pri9.py`,
  `tools/ckp5/podcast_pri9_scale.py`, `tools/ckp5/vercel_package.py`: public
  deployment boundary, acceptance tests, synthetic browser journey, scale
  harness, and package audit extension.
- `docs/screenshots/podcast-pri9/pri9-research-library-synthetic-alpha.png`,
  `pri9-podcast-detail-synthetic-alpha.png`,
  `pri9-narrative-explorer-synthetic-alpha.png`: browser screenshots from the
  synthetic-only Playwright journey.
- Related version/fixture updates: `docs/web-pwa.md`,
  `docs/reader-accessibility-refinements.md`, frontend tests,
  `tests/playwright/test_reader_accessibility_refinements.py`,
  `tests/test_narrative_explorer_ui_config.py`, `tests/test_lexicon_lx6.py`,
  `tests/test_web_app.py`, and
  `tests/webkit/test_safari_research_visibility.py`.

## 1. Public runtime adapter and publication integrity

- **Default registry:** the tracked `bhf_web/data/podcast_public_sources.json`
  enables only `naked_bible_podcast` through the
  `naked_bible_compatibility` adapter. Generic sources are disabled by default;
  adding a registry entry without `enabled: true`, a verified manifest, and a
  valid public artifact never exposes it at runtime.
- **Registry and artifact inputs:** production runtime reads only the tracked
  registry and verified public artifacts under
  `bhf_web/data/podcast-publication/<source_id>/` (`.public.json` plus
  `.manifest.json`). `BHF_PODCAST_PUBLIC_SOURCES_PATH` and
  `BHF_PODCAST_PUBLICATION_ROOT` allow isolated tests/overrides without
  importing the ingestion pipeline or Research Console.
- **Fail-closed validation:** the adapter verifies source identity, manifest
  presence, SHA-256 artifact integrity, schema version, source identity match,
  duplicate observation IDs, stale/unsupported dataset versions, forbidden
  private content, local machine paths, and required enablement before a source
  is admitted. Invalid or missing artifacts are isolated to that source with
  stable reason codes (`PUBLICATION_MANIFEST_MISSING`,
  `PUBLICATION_INTEGRITY_INVALID`, `PUBLICATION_SCHEMA_UNSUPPORTED`,
  `PUBLICATION_SOURCE_MISMATCH`, `PUBLICATION_DUPLICATE_ID`,
  `PUBLICATION_STALE_VERSION`, `PUBLICATION_OBSERVATION_INVALID`,
  `PUBLICATION_FORBIDDEN_CONTENT`); other enabled sources and CKL remain
  available.
- **No production ingestion path:** runtime modules contain no imports of
  `tools.research_console`, queue/worker modules, AI adapters, or transcript
  processing. The reader-route prohibition test guards transcript reads, AI
  calls, outbound network connections, queue access, and SQLite writes while
  serving Research Library, Narrative Explorer, trails, source metadata,
  offline projection, and pack requests.
- **Naked Bible preservation:** Naked Bible identifiers, URLs, attribution,
  observations, trails, disclosure text, navigation targets, route shapes, and
  existing artifact responses remain byte-identical/compatible; the adapter
  exposes them through the same public contracts. Existing Naked Bible tests
  (92 passed, 1 skipped) pass unchanged.

## 2. Research Library, Narrative Explorer, trails, and frontend

- **Research Library:** source filter, search, facets, pagination, subject and
  text filters include generic enabled sources alongside existing CKL,
  archaeology, geography, and Naked Bible records. Generic source labels,
  attribution, disclosures, official episode links, and locator text render
  consistently; catalogue-only entries remain clearly separated from research
  observations.
- **Narrative Explorer:** category and passage discovery include eligible
  generic observations and preserve explicit versus inferred Scripture
  relationships, independently attributed competing interpretations,
  qualifications, research subjects, and source attribution. Passage category
  sections include generic observations without relabeling Naked Bible or CKL
  material; existing coverage and route expectations remain complete.
- **Research Trails:** trails are source-scoped, preserve existing Naked Bible
  trail shapes, and expose generic step/observation navigation through
  `podcast_public_observation` targets.
- **Frontend/PWA:** source filters and labels are dynamic; the synthetic
  Playwright journey verifies library filtering, disclosure labels, explicit
  and inferred relationships, detail official links, and Narrative Explorer
  disclosure. The service worker caches only the public metadata and offline
  projection routes, and the optional `podcast_public` offline pack remains
  explicit-install, non-required, and non-auto-download.

## 3. Performance and scale acceptance

The scale harness (`tools/ckp5/podcast_pri9_scale.py`) uses the isolated
synthetic growth scenario: the fixed CKL index (`65,003,520` bytes) and study
database (`3,899,392` bytes), Naked Bible synthetic public observations at
`610` (1x), `3,050` (5x), and `6,100` (10x), plus two temporary synthetic
sources (`pri9-synthetic-alpha`, `pri9-synthetic-beta`) with 4 / 20 / 40
observations each. No synthetic source or record is committed. All measured
acceptance checks pass; no target was weakened or reinterpreted.

### Service timings (warm p95 unless noted, ms)

Warm timings use `gc.collect()` once before each timed block and GC disabled
during the block (documented in each JSON); cold catalogue/index builds keep GC
enabled. Deep pagination uses 15 interleaved first-page/deep-offset samples.

| Metric | Target 1x / 5x / 10x | 1x measured | 5x measured | 10x measured |
|---|---:|---:|---:|---:|
| Warm podcast source filter p95 | <= 2 / 3 / 5 | 0.262 | 0.471 | 0.997 |
| Warm unfiltered Research Library p95 | <= 10 / 20 / 50 | 0.377 | 0.250 | 1.058 |
| Warm text search p95 | <= 25 / 50 / 150 | 6.801 | 12.819 | 19.809 |
| Warm reference lookup p95 | <= 2 / 5 / 10 | 0.553 | 0.623 | 1.213 |
| Warm generic source filter p95 | n/a | 0.224 | 0.505 | 0.357 |
| Warm subject filter p95 | n/a | 0.361 | 0.756 | 0.438 |
| Warm combined filter + text p95 | n/a | 6.509 | 13.377 | 16.012 |
| Cold catalogue initialization | <= 500 / 1,000 / 1,500 | 353.201 | 190.170 | 269.436 |
| First text index build | <= 200 / 250 / 400 | 61.363 | 114.985 | 186.148 |
| First reference index build | <= 250 / 350 / 500 | 80.787 | 188.932 | 100.166 |
| Deep pagination median difference vs first page | <= 20% | 1.59% | 10.36% | 5.79% |
| Podcast-only peak RSS | <= 160 / 220 / 300 MB | 147.36 | 187.45 | 237.72 |
| 8-worker concurrency p95 | <= 50 / 70 / 100 ms | 20.808 | 34.428 | 62.291 |
| 8-worker concurrency errors | 0 | 0 | 0 | 0 |
| 8-worker throughput | >= 300 / 220 / 150 rps | 561.837 | 337.225 | 245.934 |
| Single-source public artifact | <= 10 / 25 / 50 MiB | 1.40 | 7.00 | 14.01 |
| Local Vercel static staged subtotal | <= 230 / 280 / 350 MiB | 218.89 | 224.56 | 231.66 |
| Forbidden runtime work | 0 | 0 | 0 | 0 |

Additional service/index observations:

| Observation | 1x | 5x | 10x |
|---|---:|---:|---:|
| Indexed records | 6,456 | 8,928 | 12,018 |
| Approximate searchable text | 10.25 MB | 17.01 MB | 25.47 MB |
| Narrative Explorer first projection | 132.491 ms | 153.673 ms | 224.532 ms |
| Narrative Explorer warm median | 41.944 ms | 79.791 ms | 126.426 ms |
| Narrative Explorer items (CKL / Naked / generic) | 65 (26 / 31 / 8) | 221 (26 / 155 / 40) | 416 (26 / 310 / 80) |
| Narrative Explorer projection bytes | 571,173 | 1,865,483 | 3,483,446 |
| Atomic cache rebuild first lookup | 73.786 ms | 108.545 ms | 162.813 ms |
| Snapshot rebuilds after artifact change | 1 | 1 | 1 |
| Old snapshot retained | false | false | false |
| Peak RSS including HTTP harness | 181.84 MB | 239.83 MB | 352.00 MB |

The podcast-only RSS figure is measured in an isolated process after service
and Narrative Explorer measurements and before importing HTTP server/client
dependencies; the HTTP harness peak is reported separately and is not used to
claim the podcast-only target.

### Local HTTP timings (loopback uvicorn; distinct from service timings)

Values below are median / p95 in ms from 8 samples per endpoint via a
persistent `requests.Session`.

| Endpoint | 1x | 5x | 10x |
|---|---:|---:|---:|
| Unfiltered library | 3.799 / 5.499 | 2.950 / 3.243 | 2.936 / 3.192 |
| Podcast source filter | 4.606 / 5.913 | 3.535 / 3.744 | 3.518 / 3.564 |
| Generic source filter | 3.713 / 8.777 | 3.128 / 3.373 | 3.188 / 3.339 |
| Text search | 3.617 / 4.943 | 3.144 / 3.349 | 2.844 / 3.083 |
| Reference lookup | 3.724 / 6.337 | 4.070 / 4.318 | 3.507 / 4.313 |
| Podcast source metadata | 1.121 / 2.969 | 0.991 / 1.475 | 1.163 / 1.448 |
| Narrative Explorer passage endpoint | 48.863 / 92.305 | 91.556 / 94.060 | 147.542 / 216.388 |

### Browser timings and screenshots

Playwright Chromium ran the synthetic-only PRI9 journey against temporary
sources (no synthetic data in the live app or tracked publication directory).
Measured browser timings are kept separate from service/HTTP timings:

| Browser interaction | Time |
|---|---:|
| Research Library open (first synthetic library view) | 2,946.16 ms |
| Research Library source filter | 139.02 ms |
| Podcast detail render | 88.33 ms |
| Narrative Explorer category render | 351.94 ms |

Screenshots:

- [Research Library synthetic source view](../screenshots/podcast-pri9/pri9-research-library-synthetic-alpha.png)
- [Podcast detail synthetic source view](../screenshots/podcast-pri9/pri9-podcast-detail-synthetic-alpha.png)
- [Narrative Explorer synthetic source view](../screenshots/podcast-pri9/pri9-narrative-explorer-synthetic-alpha.png)

All three screenshots are from the synthetic browser test, not from a live
production source. The browser run passed in 14.61 s and wrote
`.bhf-benchmark-evidence/pri9/browser-metrics.json`.

## 4. Offline, PWA, caching, and deployment acceptance

- **Offline/PWA:** `/api/offline/packs/podcast_public` is optional
  (`required: false`, `auto_download: false`,
  `requires_explicit_install: true`), built from the same read-only public
  projection and metadata routes. Cached payloads contain only public
  observations, trails, attribution, disclosures, and official links; drafts,
  private review data, queue state, and local paths are excluded. Service worker
  `v90` bypasses private preview/editorial paths and caches public metadata and
  offline projection only.
- **Cache invalidation:** tests cover changed registry, changed public
  artifact, added source, removed source, concurrent first access, stale
  datasets, and atomic replacement. The harness confirms atomic replacement
  drops the old snapshot reference, rebuilds once, and retains no old snapshot.
- **Vercel local audit:** `tools/ckp5/vercel_package.py` audits the staged public
  package boundary. Recorded local result:
  `205,529,651` bytes (`196.01 MiB`), 1360 included files, 0 missing files,
  `140,526,131` tracked source bytes, 484-byte public registry, no publication
  files, and `74.95%` of the runtime temporary-storage budget used (`125.24 MiB`
  headroom). `vercel.json` includes `bhf_web/data/**` (covering the public
  registry, Naked Bible public data, and any verified publication artifacts; a
  compact pattern stays within Vercel's 256-character `includeFiles` schema
  limit) and excludes only `{.bhf-data/**,build/**}`; ingestion tools, console,
  tests, docs, transcripts, and private state remain excluded.
  Hosted Vercel bundle/function size was **not measured**: no Vercel CLI,
  authenticated project link, or token was available in this environment, so
  hosted confirmation remains blocked and must be recorded from authorized
  build logs when available.
- **Docker:** `docker info` and `docker build` were attempted and both failed
  because the local Docker daemon is unavailable (the Docker socket could not
  be reached: `Cannot connect to the Docker daemon`). Fresh production Docker
  acceptance is therefore **blocked
  and not claimed** here; it remains required by repository policy and must run
  where the daemon is available. No Docker configuration or CI gate was
  weakened.

## 5. Wheel, sdist, and isolated packaging acceptance

The PRI8 local-build limitation is resolved here by building in an isolated
build environment with `uv build --python .venv/bin/python` and checking the
resulting artifacts from an extracted wheel. Evidence is in
`.bhf-benchmark-evidence/pri9/packaging-evidence.txt`.

- Wheel: `biblical_hermeneutics_framework-0.2.0-py3-none-any.whl`,
  `93,193,118` bytes, 1122 members, SHA-256
  `0f4a044e14a7202e9c5cb9cf32fd2732991abf00d0fc407c49d2bb39886b1d95`.
- sdist: `biblical_hermeneutics_framework-0.2.0.tar.gz`, `92,396,397` bytes,
  1369 members, SHA-256
  `b2c87e5a8872a29f280a642cecb0539acdf5c78fe77bfa976feefb2026c2ab98`.
- Both contain the public adapter, public registry, unified research,
  Narrative Explorer, trails, offline module, and frontend runtime assets.
  The wheel does not include `tests/`; the sdist includes the PRI9 tests. The
  generated Tyndale seed database is intentionally built in Docker/CI rather
  than checked into the wheel; the wheel contains the active commentary service
  and public runtime hooks.
- Forbidden scans (wheel and sdist) found 0 entries for
  `podcast-publication`, `research_console`, `.bhf-data`, `session_tokens`,
  `transcript`, `queue.sqlite`, `backups/`, and `normalized/`. The wheel has 0
  `podcast_research` runtime tokens and 110 `podcast_public` tokens.
- Extracted-wheel smoke test passed (`SMOKE_OK`, exit 0) from a temporary
  directory with `PYTHONPATH` pointing only at the extracted wheel:
  default descriptor `naked_bible_podcast` (`naked_bible_compatibility`),
  generic enabled sources `[]`, offline manifest contains `podcast_public`,
  and `build_offline_pack("podcast_public")` returns `pack_id="podcast_public"`.

The deployment-boundary test intentionally asserts that `MANIFEST.in` does not
name `podcast-publication`; public publication artifacts are deployment inputs
through `vercel.json`, while the package ships the read-only registry and
Naked Bible public data. No test file, console, transcript, private state, or
synthetic fixture is included in wheel/sdist deployment artifacts.

## 6. Regression and validation results

Observed in this worktree on 2026-12-30:

| Check | Result |
|---|---|
| `pytest -q tests/test_podcast_research_pri9.py` | 22 collected / passed |
| `pytest -q tests/playwright/test_podcast_research_pri9.py` with synthetic screenshots | 1 passed (14.61 s) |
| `node --test tests/frontend/*.test.js` | 385 passed, 0 failed |
| Playwright regression: unified navigation, NE11d3 journeys, ED1c additional records, Research Console PRI8, reader accessibility refinements | 10 passed (79.66 s) |
| WebKit Safari research visibility | 4 passed (28.58 s) |
| Selenium GUI: unified research library, PWA offline, Naked Bible public beta journey | 22 passed (109.58 s) |
| Naked Bible Python suites | 92 passed, 1 skipped |
| Packaging/security/dependency/category tests (`test_release_path_sanitization`, `test_vercel_packaging`, `test_security_hardening`, `test_docker_compose`, `test_project_dependencies`, `test_research_category_coverage`) | 40 passed |
| PRI2-PRI9 + unified research + trails + Narrative Explorer + CKP2-CKP5 regression group | 852 passed, 1 warning (290.52 s); final log in `.bhf-benchmark-evidence/pri9/pytest-full-regression.log` |
| Framework validation `tools/validate.py framework/` | OK, 94 modules valid |
| CKL validation `tools/ckl_validate.py --root framework/canonical_library` | 687 valid / 687 files, 14 warnings, 0 errors |
| Research integrity `scripts/check_research_integrity.py` | tests=7, failures=0, skipped=1 (transcript-derived rebuild skipped; local source cache absent) |
| NE-9C current compatibility and Naked Bible artifacts/CLI | passed / valid |
| `git diff --check` | passed |

The PRI9 prohibition test snapshots loaded forbidden modules before the app
import/requests and asserts no additional forbidden module is loaded; it also
runs a standalone static-subprocess check that the runtime import path does not
load console, queue, worker, or AI modules. No synthetic publication artifact
or synthetic source registry is committed.

Selenium GUI suites were run after installing the existing optional
`requirements-gui.txt` into `.venv` with `uv pip` (no project dependency file
was changed): `test_unified_research_library.py`, `test_pwa_offline.py`, and
`test_naked_bible_public_beta_journey.py` passed 22 tests in 109.58 s against
Chrome. Playwright Chromium and WebKit browser coverage also passed as listed
above.

## 7. Limitations and outstanding work

- Hosted Vercel bundle/function size measurement is blocked without authorized
  Vercel CLI/project access; the local static audit is not a hosted
  measurement.
- Production Docker acceptance is blocked because the local Docker daemon is
  unavailable; no Docker build success is claimed.
- The full Selenium GUI suite was not run; the applicable unified research
  library, PWA offline, and Naked Bible public beta journey tests passed (22
  tests) after installing the existing optional GUI dependencies. Playwright
  Chromium and WebKit suites passed.
- PRI9 uses synthetic sources only. No real Forgotten Jesus or BEMA material was
  acquired, no real research was published, and no production source was
  enabled. PRI10 remains unstarted and requires per-source rights review, human
  review, and publication gates.
- The browser first-library-open timing includes the synthetic page/UI setup
  measured in Playwright and is not a production load benchmark; the hosted
  browser/network environment was not available.
- No CI workflow, protected-branch rule, CKL content, Naked Bible artifact, or
  release gate was changed or weakened.

## 8. Acceptance checklist

- [x] Universal read-only registry-driven public runtime adapter with Naked
  Bible compatibility and generic sources disabled by default.
- [x] Research Library, Narrative Explorer, trails, Source labels, attribution,
  disclosures, official links, explicit/inferred relationships, competing
  interpretations, facets, filters, and pagination generalized.
- [x] Naked Bible identifiers, outputs, trails, disclosures, routes, and tests
  preserved.
- [x] Publication artifact validation, source-local isolation, stale/duplicate/
  schema/identity/path checks, atomic replacement, and cache invalidation tests.
- [x] CKP1-CKP5 indexing/caching preserved; 1x/5x/10x service, HTTP, browser,
  memory, concurrency, artifact, and static deployment targets all pass.
- [x] Offline/PWA public projection/pack integration verified; no private data
  in offline output.
- [x] Reader requests perform zero transcript reads, AI calls, outbound network
  calls, queue accesses, and production database writes.
- [x] Authoritative wheel/sdist built in isolated environment and smoke tested;
  no forbidden private/test/console content included.
- [x] Local Vercel static package audit recorded; hosted measurement explicitly
  blocked.
- [ ] Production Docker build/browser acceptance: blocked by unavailable Docker
  daemon; must be rerun where Docker is available.
- [ ] Hosted Vercel bundle-size confirmation: blocked without Vercel CLI/token;
  record from authorized build logs when available.
- [x] PRI2-PRI9, frontend, Playwright, WebKit, applicable Selenium, Naked
  Bible, packaging, security, CKL, research integrity, and framework validation
  evidence recorded; final `git diff --check` and synthetic-only/private-state
  checks reviewed.
- [x] Draft PR #143 updated; no merge, production promotion, real source
  ingestion, or PRI10 work performed.

## Reproduction commands

```sh
# PRI9 unit and browser tests
.venv/bin/python -m pytest -q tests/test_podcast_research_pri9.py
BHF_PRI9_SCREENSHOT_DIR="$PWD/docs/screenshots/podcast-pri9" \
BHF_PRI9_BROWSER_METRICS="$PWD/.bhf-benchmark-evidence/pri9/browser-metrics.json" \
.venv/bin/python -m pytest -q tests/playwright/test_podcast_research_pri9.py

# Scale harness (synthetic-only; repeat for 1, 5, 10)
.venv/bin/python tools/ckp5/podcast_pri9_scale.py 1 \
  --ckl-db .bhf-benchmark-evidence/pri8/ckl-integrity.sqlite \
  --study-db .bhf-data/study.sqlite \
  --json-output .bhf-benchmark-evidence/pri9/scale-1.json

# Local Vercel static audit
.venv/bin/python tools/ckp5/vercel_package.py \
  --ckl-db .bhf-benchmark-evidence/pri8/ckl-integrity.sqlite \
  --json-output .bhf-benchmark-evidence/pri9/vercel-current.json

# Isolated authoritative build
/opt/homebrew/bin/uv build --python "$PWD/.venv/bin/python" \
  --out-dir "$PWD/.bhf-benchmark-evidence/pri9/dist" --clear

git diff --check
```
