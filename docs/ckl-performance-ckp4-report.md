# CKL Performance Phase CKP4 report — Research Library search, filtering, indexing, facets, and pagination

CKP4 continues the work from CKP1, CKP2, and CKP3 in the existing
`../plaisio-ckl-performance` worktree on `feature/ckl-performance-scalability`
with draft PR #141. It optimizes Research Library search, filtering, facets,
and pagination for future research corpus growth while preserving the CKP2
study-database gains and CKP3 Narrative Explorer/provider gains. No scholarly
content, CKL JSON, curation records, passage bridge records, or retired
commentary routes were changed. No new branch or PR was created, no merge or
promotion was performed, CKP5 was not started, and PR #141 remains a draft.

All measurements below use the same local host, study database copy, and
disposable CKL SQLite index as the CKP2 and CKP3 reports. Raw logs are in the
ignored local directory `.bhf-benchmark-evidence/ckp4-results/`; CKP1/CKP2/CKP3 baseline
logs remain under `.bhf-benchmark-evidence/ckp{1,2,3}-results/`. The pre-CKP4 baseline for
the current corpus is the CKP3 optimized tree at commit `74967130`; the
pre-change Research Library profile is `.bhf-benchmark-evidence/ckp4-results/baseline-research.log`
and the pre-change response snapshot is
`.bhf-benchmark-evidence/ckp4-results/baseline-equivalence.json`.

## Short answer

| CKP4 acceptance target | Baseline / reference | CKP4 result | Status |
|---|---|---:|---|
| Warm text search p95 at most 40 ms at current corpus size | 77.415 ms p95 / 63.077 ms median | 8.825 ms p95 / 8.581 ms median | Met |
| Warm unfiltered library p95 at most 45 ms | 44.540 ms p95 / 30.630 ms median (CKP3 report warm median 31.24 ms) | 2.465 ms p95 / 2.333 ms median | Met |
| Warm text-search p95 at most 150 ms at 10x | Target introduced for CKP4 | 55.667 ms p95 / 51.019 ms median | Met |
| Cold catalogue initialization at most 1.5 s at 10x | Target introduced for CKP4; previous synthetic 10x corpus was 46,264 records | 1,165.303 ms | Met |
| Deep pagination avoids unnecessary full-catalogue hydration | Every request scanned, filtered, sorted, copied, and hydrated the complete catalogue | Page window taken from ordered index; 10x offsets 23,132 and 46,239: 0.264 / 0.267 ms median, 20 records returned | Met |
| Bounded memory and cache growth | Repeated requests allocated full candidate/result lists and copies | One dataset-versioned public index per service with lazy layers; peak RSS 239.28 MB (1x) and 583.52 MB (10x) for a 1.33 GB CKL database; no per-query caches | Met |
| Preserve CKP2 and CKP3 gains | CKP2 study-database plan improvements; CKP3 provider immutable 0.097 ms p95, local strict 2.354 ms p95 | CKP2/CKP3 regression tests pass; CKP4 provider immutable 0.0924 ms p95, local strict 2.3565 ms p95; 46 routes / 15 adapters match CKP3 snapshot | Met |
| Exact response equivalence across supported filters and scopes | Existing implementation | 713/713 Research Library queries exact raw JSON bytes and canonical hashes; 46 routes / 15 adapters exact | Met |

The current-corpus cold catalogue initialization also improved from 308.274 ms
(the measured pre-change baseline on this host; earlier CKP3 report recorded
267.14 ms) to 140.725 ms. CKP2/CKP3 route paths not on the new public index
path remain unchanged; passage and preview scopes still use the existing
legacy path.

## Reproducing the measurements

Use the CKP1/CKP2 benchmark data and CKL index, or prepare equivalent copies.
All generated files stay under ignored `.bhf-data/`.

```bash
export PYTHONPATH="$PWD"
export BHF_DATA_DIR="$PWD/.bhf-data/ckp2-data"
export BHF_STUDY_DB_PATH="$PWD/.bhf-data/ckp2-data/study.sqlite"
export BHF_CKL_BACKEND=sqlite
export BHF_CKL_DATABASE_PATH="$PWD/.bhf-data/ckp1-ckl.sqlite"
export BHF_CKL_STALE_DATABASE_POLICY=error

# Current-corpus Research Library profile (same scenarios as CKP1/CKP2/CKP3)
.venv/bin/python tools/ckp1/research.py \
  > .bhf-benchmark-evidence/ckp4-results/optimized-research.log

# 1x/2x/5x/10x disposable synthetic SQLite benchmarks
for factor in 1 2 5 10; do
  .venv/bin/python tools/ckp4/scale.py "$factor" \
    > ".bhf-benchmark-evidence/ckp4-results/scale-$factor.log"
done

# Exact Research Library response equivalence
.venv/bin/python tools/ckp4/equivalence.py \
  --output .bhf-benchmark-evidence/ckp4-results/current-equivalence.json
.venv/bin/python tools/ckp4/equivalence.py \
  --baseline .bhf-benchmark-evidence/ckp4-results/baseline-equivalence.json \
  --compare .bhf-benchmark-evidence/ckp4-results/current-equivalence.json

# Cross-route regression against the CKP3 snapshot
.venv/bin/python tools/ckp2/equivalence.py \
  --output .bhf-benchmark-evidence/ckp4-results/routes-equivalence.json
.venv/bin/python tools/ckp2/equivalence.py \
  --baseline .bhf-benchmark-evidence/ckp3-results/current.json \
  --compare .bhf-benchmark-evidence/ckp4-results/routes-equivalence.json
```

The synthetic scale tool copies only the canonical CKL object inventory into a
disposable SQLite database (using the same mechanism as the CKP1 synthetic
benchmark); the study database and Naked Bible public dataset remain at real
size. The factor multipliers produce 687/1,374/3,435/6,870 CKL objects and
6,448/10,872/24,144/46,264 Research Library records.

## SQLite and FTS5 evaluation

SQLite 3.53.1 on this host has FTS5 and the `trigram` tokenizer enabled, so
FTS5 was evaluated before choosing an in-memory index. It was not used:

- The default `unicode61` tokenizer splits on word boundaries and drops
  punctuation and many combining marks. Existing text search is an exact
  casefolded substring match over the existing normalized searchable text; it
  supports one- and two-character queries, punctuation fragments, and combined
  Unicode forms that word-token matching would change.
- The `trigram` tokenizer requires at least three characters for reliable
  substring matching and changes short-query and boundary behavior. It also
  introduces different query syntax and ranking behavior instead of preserving
  the existing deterministic record ordering and result membership.
- The Research Library is a composite across CKL SQLite, study-database maps
  and archaeology, and Naked Bible JSON sources. A SQLite FTS table would
  duplicate searchable text in another store, require a synchronization and
  dataset-versioning path across all of those sources, and add index build,
  disk, and cold-start cost. The existing CKL retrieval FTS index cannot index
  the complete composite catalogue or private/preview isolation boundaries.
- The compact normalized in-memory searchable tuple measured 10.23 MB at 1x
  and 82.45 MB at 10x (about 49 bytes overhead per entry), with warm text p95
  of 8.825 ms at 1x and 55.667 ms at 10x. This meets all targets without a new
  indexing dependency, schema migration, or changed search semantics.

## Implementation

### Dataset-versioned public catalogue index

`bhf_web/services/unified_research.py` adds a single cached
`_ResearchCatalogueIndex` per `UnifiedResearchService` for non-preview,
non-passage public scopes and collections:

- The index is keyed by a dataset signature: canonical library identity and
  inventory fingerprint, study database path and main/WAL/SHM file stamps,
  CKL SQLite main/WAL/SHM file stamps, `public_beta_signature()` (including the
  Naked Bible archive/public-beta file state), and the identities of the map,
  archaeology, and public-observation source functions/classes. A changed
  study database, library, CKL database, Naked Bible file, or source callable
  causes a cold rebuild; there is no unbounded signature or result cache.
- The public index holds the already-deduplicated, deterministically sorted
  public records once. It stores source result templates and precomputed
  unfiltered facet/source counts so an unfiltered request does not repeat
  source discovery, deduplication, sorting, or facet counting.
- Passage and preview scopes, explicit `preview=true`, editorial drafts, and
  unavailable/general-research scope behavior remain on the existing path.
  Preview drafts never enter the shared public index, and private/device-local
  study data is not cached.
- Index layers are lazy and single-flight under a lock: the base record order
  and unfiltered facets are built on cold catalogue initialization; the filter
  index, searchable text tuple, and reference index are built only when their
  first corresponding query arrives. Concurrent first queries share one build.
- The canonical CKL conversion is shared with the existing passage path and
  optimized without changing field order or payloads: SQLite payloads are
  streamed through `iter_object_payload_stream`, subject classification reuses
  a canonical subject context, parent references/sources and mapping checks are
  fast-pathed, and cyclic GC is suspended during bulk catalogue conversion.
  `naked_bible.load_archive` and `load_public_beta` now use a bounded,
  file-stamp-keyed cache (maximum 4 entries per function) so changed archive
  files reload automatically without unbounded old-file retention.

### Indexes and exact query behavior

- **_CatalogueFilterIndex** stores sorted record-index postings for subjects,
  sources, normalized evidence classifications, collections, community-review
  membership, review status, content status, and publication status. Combined
  filters intersect the smallest posting list first, preserving sorted record
  order. Empty postings short-circuit to an empty result.
- **_ReferenceSpanIndex** parses each record's Scripture references once into
  normalized book/chapter/verse spans, stores exact book postings, book-only
  wildcard postings, and sorted interval starts/ends per book, and uses
  `bisect` to find candidate overlapping records while retaining the exact
  existing overlap rules, including noncontiguous verse selections and
  chapter-level spans.
- **Searchable texts** are precomputed from the exact existing searchable
  field composition and normalization. Warm text search scans this tuple with
  the same casefolded substring predicate as before; reference-shaped query
  text still gets the same overlap matching. No-match queries use the same
  exact predicate and return zero records.
- **Facets** are computed from the base match set before subject/source/
  evidence refinements, exactly as before, with counts, labels, and ordering
  preserved. Scope-collection facets are cached only under that scope key.
- **Pagination** preserves cursor/offset validation, query fingerprints, next
  cursor layout, page membership, source completeness/count fields, and key
  order. Unfiltered requests slice the ordered page window directly; filtered,
  text, and reference paths select record indices and hydrate only the
  requested page's records. Deep offset navigation does not rebuild the
  catalogue, sort the full record list, or build text/reference caches.
- **Response layout** remains byte-identical, including source metadata key
  order, `known_matching_records`, `total_matching_records`, pagination
  fields, and query echo fields, as verified by the equivalence snapshot.

### Memory and cache bounds

- One public catalogue snapshot is retained per service per current dataset
  signature; invalidation replaces it rather than accumulating old versions.
  Canonical library changes reset the canonical record cache and drop the
  previous index reference.
- All index layers are derived from that one snapshot; no second full
  catalogue copy is stored. The searchable text tuple is a compact tuple of
  strings; filter/reference postings are tuples/frozensets of integer record
  indices.
- `scope_facets_cache` is keyed only by supported scope/collection keys (a
  small fixed key space), not by arbitrary queries. Canonical search/reference
  caches are keyed by the canonical records of the current library and are
  cleared on invalidation/build. No request-level result cache is added.
- Private/preview records and device-local translations are outside the shared
  index; preview requests still use the legacy path with draft isolation.

## Measured results

### Current-corpus Research Library profile

From `tools/ckp1/research.py` on the same host/study database/CKL index
(`baseline-research.log` vs `optimized-research.log`):

| Scenario | Baseline median / p95 (ms) | CKP4 median / p95 (ms) | Records |
|---|---:|---:|---:|
| Cold catalogue initialization (`scope=all`) | 308.274 / — | 140.725 / — | 6,448 |
| Warm unfiltered | 30.630 / 44.540 | 2.333 / 2.465 | 6,448 |
| Unfiltered limit 50 | 30.246 / 46.333 | 2.317 / 2.422 | 6,448 |
| Unfiltered page 2 | 30.566 / 44.556 | 2.342 / 2.617 | 6,448 |
| Unfiltered offset 50 | 31.062 / 43.758 | 2.337 / 2.363 | 6,448 |
| Unfiltered offset 1,000 | 30.387 / 43.180 | 2.309 / 2.332 | 6,448 |
| Unfiltered offset 6,000 | 31.671 / 45.352 | 2.319 / 2.397 | 6,448 |
| Text first query (includes lazy text index build) | 143.462 / — | 57.556 / — | 570 |
| Warm text `covenant` | 63.077 / 77.415 | 8.581 / 8.825 | 570 |
| Text no-match | 61.476 / 74.165 | 7.694 / 7.727 | 0 |
| Text Scripture query `Genesis 6` | 67.811 / 84.779 | 8.486 / 8.991 | 63 |
| Reference `Genesis 6:1-22` (warm after index build) | 30.705 / 45.273 | 2.366 / 2.548 | 54 |
| Subject filter | 31.012 / 47.860 | 2.479 / 2.999 | 5,248 |
| Source filter | 30.397 / 45.533 | 2.367 / 2.401 | 4,424 |
| Evidence filter | 35.863 / 52.025 | 2.366 / 2.444 | 39 |
| Passage scope (legacy path preserved) | 44.262 / 45.163 | 44.060 / 45.755 | 57 |
| Passage scope noncontiguous selected verses | 28.552 / 48.142 | 28.196 / 48.347 | 5 |
| Community-review scope | 22.504 / 41.535 | 2.366 / 2.404 | 276 |
| General-research scope unavailable | 0.016 / 0.020 | 0.014 / 0.018 | 0 |

Warm text and no-match searches drop from about 63 ms median / 77–84 ms p95
to about 8–9 ms, and warm unfiltered/filter/reference requests drop from about
30–36 ms to about 2.3–2.5 ms. The passage scope is deliberately unchanged and
still measures about 44 ms; it remains a CKP2/CKP3-preserved legacy path.

### Synthetic scale results (1x, 2x, 5x, 10x)

All values are milliseconds unless noted. `Cold init` is the first
`scope=all, limit=20` request including catalogue build. `Text init` and
`Reference init` include the one-time lazy index build; `Filter init` is the
first combined query with text, subject, and source filters. Deep pagination is
the median for the requested offset (20 records returned).

| Factor | CKL objects | Records | CKL SQLite MB | Build s | Cold init | Warm unfiltered med/p95 | Text init | Warm text med/p95 | No-match med/p95 | Ref init | Warm ref med/p95 | Filter init |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1x | 687 | 6,448 | 121.17 | 12.360 | 160.740 | 0.261 / 0.272 | 57.794 | 6.475 / 6.732 | 5.346 / 5.753 | 162.417 | 0.295 / 0.337 | 17.669 |
| 2x | 1,374 | 10,872 | 248.32 | 28.007 | 269.792 | 0.259 / 0.275 | 99.910 | 11.317 / 11.741 | 9.514 / 9.882 | 181.125 | 0.342 / 0.361 | 32.058 |
| 5x | 3,435 | 24,144 | 632.28 | 82.358 | 556.545 | 0.280 / 0.314 | 219.295 | 25.642 / 26.297 | 21.980 / 22.273 | 253.317 | 0.391 / 0.418 | 71.276 |
| 10x | 6,870 | 46,264 | 1,270.44 | 171.979 | 1,165.303 | 0.280 / 0.297 | 436.976 | 51.019 / 55.667 | 42.465 / 45.335 | 413.366 | 0.454 / 0.524 | 136.601 |

| Factor | Combined subject+source med/p95 | Combined text+subject+source med/p95 | Combined reference+subject med/p95 | Deep offset / median | Peak RSS MB |
|---:|---:|---:|---:|---:|---:|
| 1x | 0.548 / 0.575 | 6.592 / 6.830 | 0.347 / 0.376 | 50: 0.252; 3,224: 0.228; 6,423: 0.284 | 239.28 |
| 2x | 0.488 / 0.545 | 11.312 / 11.571 | 0.286 / 0.331 | 50: 0.192; 5,436: 0.192; 10,847: 0.198 | 276.94 |
| 5x | 0.660 / 0.804 | 26.306 / 26.894 | 0.495 / 0.504 | 50: 0.269; 12,072: 0.289; 24,119: 0.282 | 398.56 |
| 10x | 0.753 / 0.771 | 51.076 / 54.136 | 0.702 / 0.715 | 50: 0.290; 23,132: 0.264; 46,239: 0.267 | 583.52 |

The 10x cold initialization (1,165.303 ms) and warm text p95 (55.667 ms) meet
their targets. The 10x deep-pagination offset 50 request had one 6.018 ms
sample in its 10-sample p95 (median 0.290 ms); its later offsets and median
remain sub-millisecond, and no page request hydrates more than the requested
page plus index-level candidates. The first text/reference/filter queries pay
a bounded one-time lazy build; those costs are reported explicitly rather than
hidden in warm numbers.

Concurrency (8 workers, 32 mixed warm requests: unfiltered, text, reference,
and text+subject+source; zero errors at every factor):

| Factor | Wall ms | Median ms | p95 ms | Max ms | Errors |
|---:|---:|---:|---:|---:|---:|
| 1x | 105.607 | 25.837 | 38.923 | 44.837 | 0 |
| 2x | 183.511 | 38.668 | 70.873 | 100.608 | 0 |
| 5x | 429.738 | 106.309 | 176.851 | 195.817 | 0 |
| 10x | 810.262 | 175.995 | 298.703 | 431.406 | 0 |

### Index size and retained memory

Per-index statistics at the end of each scale run:

| Factor | Searchable texts MB | Subject postings | Source postings | Evidence postings | Reference intervals | Canonical peak RSS MB |
|---:|---:|---:|---:|---:|---:|---:|
| 1x | 10.23 | 19,722 | 6,448 | 6,448 | 13,277 | 239.28 |
| 2x | 18.26 | 37,171 | 10,872 | 10,872 | 24,113 | 276.94 |
| 5x | 42.33 | 89,518 | 24,144 | 24,144 | 56,621 | 398.56 |
| 10x | 82.45 | 176,763 | 46,264 | 46,264 | 110,801 | 583.52 |

Additional filter postings at 10x are 5 collection, 276 community-review, 44,850
review-status, 44,850 content-status, and 610 publication-status postings. The
10x CKL SQLite database is 1,332,051,968 bytes (1,270.44 MB). Peak RSS is the
process high-water mark after building the disposable synthetic database and
running the service benchmark; retained service memory is bounded by the
single current snapshot and its lazily built layers, not by query count.

### Equivalence and preserved gains

- `tools/ckp4/equivalence.py` captured 713 Research Library queries before the
  optimization (baseline) and after optimization: base scopes and limits,
  cursors and deep offsets, invalid cursor behavior, every subject, every
  source, every evidence classification, subject+source and evidence+source
  combinations, text and no-match queries, reference queries, noncontiguous
  selected verse scopes, community-review scope, collection scopes, and
  unavailable general-research scope. Comparison checked raw JSON bytes and
  canonical sorted-key SHA-256 hashes; all 713 matched exactly.
- `tools/ckp2/equivalence.py` captured 46 routes and 15 adapters on the CKP4
  tree and matched the CKP3 snapshot `.bhf-benchmark-evidence/ckp3-results/current.json`
  exactly (`equivalence verified: 46 routes, 15 adapters`).
- CKP3 provider measurements remained at the CKP3 level: immutable deployment
  warm p95 0.0924 ms, mutable local strict warm p95 2.3565 ms, one
  initialization, one integrity verification, and one source manifest/
  inventory/content signature computation per provider lifecycle.
- CKP2/CKP3 study database and projection paths were not replaced by the
  Research Library index; their targeted regression tests pass, and the
  passage scope remains at its pre-CKP4 latency (44.060 ms median / 45.755 ms
  p95).

## Verification

Commands run on the CKP4 tree:

- `.venv/bin/python tools/validate.py framework/` — `OK — 94 module(s) valid.`
- `.venv/bin/python -m framework.canonical_library verify-db --database
  .bhf-data/ckp1-ckl.sqlite` — verified schema version 4, retrieval index
  version 3, 687 objects, 2,329 claims, 5,348 sources, 1,408 evidence items,
  127,057,920 bytes, inventory fingerprint
  `49a56467d3b935478be6dd585a48145726f3e0fd1051ec10f6f7a49b28438264`
  (unchanged from CKP3).
- Broad Python regression suite (Research Library, CKP2/CKP3/CKP4 tests,
  Narrative Explorer, curation, passages, projection parity, provider,
  lifecycle, Vercel, startup, consumers, archaeology, maps, public cache,
  Naked Bible public/preview tests, and public-beta feedback privacy checks) —
  `896 passed, 1 skipped` in 170.45 s. Log:
  `.bhf-benchmark-evidence/ckp4-results/pytest-broad.log`.
- `.venv/bin/python -m pytest -q tests/playwright` — `66 passed` in 293.87 s.
  Log: `.bhf-benchmark-evidence/ckp4-results/pytest-playwright.log`.
- `.venv/bin/python -m pytest -q tests/webkit` — `13 passed` in 60.52 s. Log:
  `.bhf-benchmark-evidence/ckp4-results/pytest-webkit.log`.
- `npm test` — `385 passed`, 0 failed (including the frontend alignment
  privacy test). Log: `.bhf-benchmark-evidence/ckp4-results/npm-test.log`.
- Response equivalence — 713 Research Library queries matched raw JSON and
  canonical hashes; 46 routes and 15 adapters matched the CKP3 snapshot.
  Logs: `.bhf-benchmark-evidence/ckp4-results/equivalence-compare.log` and
  `.bhf-benchmark-evidence/ckp4-results/routes-equivalence.log`.
- CKP2 study-database benchmark (`tools/ckp2/study_db.py`) exited 0 and
  preserved the indexed query plans in
  `.bhf-benchmark-evidence/ckp4-results/optimized-study-db.json`. CKP3 provider/acquisition
  benchmark (`tools/ckp3/provider.py`) exited 0 with immutable deployment
  warm p95 0.0924 ms and mutable local strict warm p95 2.3565 ms;
  log `.bhf-benchmark-evidence/ckp4-results/optimized-provider-modes.log`.

Pre-existing verification notes: the broad Python run skipped one existing
test and emitted the repository's existing Starlette `httpx` deprecation
warning; no new failures were introduced.

New CKP4 regression coverage is in `tests/test_ckp4_research_index.py`:

- Brute-force response equivalence against an independent full-scan
  implementation across filters, scopes, references, text, facets, sources,
  and cursors, including exact counts and page membership.
- Deep unfiltered pagination does not trigger searchable-text or reference
  index construction and returns only the requested page.
- Filter/search/reference index reuse and bounded cache behavior; repeated
  requests do not grow query-keyed caches.
- Invalidation when the study database changes, when the canonical library
  changes, and when a source function identity changes; Naked Bible archive
  file changes reload by file stamp.
- Preview draft requests never populate or read the shared public index, and
  concurrent first/warm requests match sequential responses.

## Remaining bottlenecks and limitations

1. **First text/reference/filter queries pay lazy index build cost.** At 10x,
   the first text query adds about 437 ms, the first reference query about
   413 ms, and the first combined filter/materialized text query about 137 ms
   on this host. Subsequent warm requests meet the latency targets by a wide
   margin. The cold target covers catalogue initialization, not the first
   text/reference query; the lazy layers avoid making every unfiltered or deep
   page request pay for unused indexes.
2. **Text search is an exact in-memory substring scan, not an inverted token
   index.** It preserves existing substring/Unicode semantics and deterministic
   ordering, and scales linearly to the measured 10x target. Much larger
   corpora (well beyond 10x) would need either a semantically equivalent
   incremental text index or a target revision; FTS5 token/trigram options
   evaluated here would change match semantics and were not used.
3. **Local mutable provider identity remains a CKP3 trade-off.** CKP4 did not
   weaken the strict mutable-local source checks; the immutable deployment
   provider path remains the below-1-ms path documented in CKP3. The CKP4
   dataset signature adds file-stat checks and library inventory identity to
   Research Library cache validation, so a mutable local request pays that
   existing strict identity cost.
4. **Passage scopes remain on the legacy projection path and are still about
   44 ms median / 46 ms p95.** They were intentionally left outside the
   public catalogue index to preserve CKP2/CKP3 projection behavior and
   preview isolation; no CKP2/CKP3 gains were removed.
5. **No FTS5 schema or new indexing dependency was added.** SQLite 3.53.1
   FTS5/trigram support was tested as available, but its token semantics,
   short-query behavior, ranking/order differences, and cross-source
   synchronization cost made it unsuitable for exact equivalence; details are
   in the FTS5 evaluation above.

No scholarly content, CKL JSON, NE-9C curation records, NE-10 passage bridge
records, `framework.commentary`, retired `/api/bhf-commentary` HTTP 410
behavior, release gates, or production deployments were changed. No CKP5 work,
merge, or promotion was performed. PR #141 remains a draft.
