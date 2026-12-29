# CKL Performance Phase CKP2 report — study database access optimization

CKP2 continues the work from CKP1 in the existing
`../plaisio-ckl-performance` worktree on `feature/ckl-performance-scalability`
with draft PR #141. It prioritizes study database access optimization over CKL
Scripture overlap indexing. No scholarly data, CKL JSON, curation records, or
passage bridge records were changed. No new branch or PR was created, no merge
or promotion was performed, and PR #141 remains a draft.

All measurements below use the same local host, study database copy, and
disposable CKL SQLite index for baseline and optimized runs. Raw JSON logs are
in the ignored local directory `.bhf-benchmark-evidence/ckp2-results/`. The baseline was
commit `73611bf7`; the optimized tree includes the CKP2 changes described
below.

## Short answer

Every CKP2 performance target was met for the measured representative routes.

| CKP2 target | Baseline | Optimized | Result |
|---|---:|---:|---|
| Study database connections per Narrative Explorer request (at most 10) | 161 (Genesis 6), 245 (Acts 2) | 1 (both), 2 cold first Genesis 6 | Met |
| Study SQL statements per request (at most 30) | 483 (Genesis 6), 735 (Acts 2) | 10 (both), 19 cold first Genesis 6 | Met |
| Median Narrative Explorer reduction for Genesis 6 (at least 40%) | 229.31 ms | 99.97 ms | Met (-56.4%) |
| Median Narrative Explorer reduction for Acts 2 (at least 40%) | 403.41 ms | 212.46 ms | Met (-47.3%) |
| Archaeology lookup median (at most 15 ms) | 102.69 ms (Genesis 6), 110.34 ms (Acts 2) | 4.32 ms, 4.33 ms | Met |
| Maps lookup median (at most 15 ms) | 42.49 ms (Genesis 6), 102.79 ms (Acts 2) | 4.64 ms, 7.46 ms | Met |
| Concurrency 1, 2, 4, 8 throughput and latency | See table | Improved at every level, zero errors | Met |
| Rows returned to Python, Genesis 6 | 10,913 | 1,740 | Met CKP1 <= 2,000 goal |
| Rows returned to Python, Acts 2 | 11,542 | 2,383 | Above CKP1 <= 2,000 goal; see remaining costs |
| Research Library warm `scope=all` median | 166.23 ms | 41.34 ms | Met (-75.1%) |

Remaining costs are now dominated by CPU-bound projection building, CKL provider
identity checks, Research Library filtering, and single-process concurrency
degradation. Map reference hydration for Acts 2 also keeps returned rows above
the aspirational 2,000-row CKP1 recommendation.

## Reproducing the measurements

Use the existing CKP1 benchmark data and CKL index, or prepare equivalent
copies. All generated files stay under ignored `.bhf-data/`.

```bash
export PYTHONPATH="$PWD"
export BHF_DATA_DIR="$PWD/.bhf-data/ckp2-data"
export BHF_STUDY_DB_PATH="$PWD/.bhf-data/ckp2-data/study.sqlite"
export BHF_CKL_BACKEND=sqlite
export BHF_CKL_DATABASE_PATH="$PWD/.bhf-data/ckp1-ckl.sqlite"
export BHF_CKL_STALE_DATABASE_POLICY=error

.venv/bin/python tools/ckp2/study_db.py \
  --output "$PWD/.bhf-benchmark-evidence/ckp2-results/optimized-study-db.json"
.venv/bin/python tools/ckp1/matrix.py > .bhf-benchmark-evidence/ckp2-results/optimized-matrix.log
.venv/bin/python tools/ckp1/components.py > .bhf-benchmark-evidence/ckp2-results/optimized-components.log
.venv/bin/python tools/ckp1/research.py > .bhf-benchmark-evidence/ckp2-results/optimized-research.log
.venv/bin/python tools/ckp1/concurrency.py > .bhf-benchmark-evidence/ckp2-results/optimized-concurrency.log
.venv/bin/python tools/ckp1/memory.py > .bhf-benchmark-evidence/ckp2-results/optimized-memory.log
.venv/bin/python tools/ckp1/browser.py > .bhf-benchmark-evidence/ckp2-results/optimized-browser.log
```

Baseline runs used the same commands and environment with a temporary archive
of commit `73611bf7` first on `PYTHONPATH`. Equivalence snapshots were captured
with `tools/ckp2/equivalence.py --output <snapshot.json>` from both trees and
compared with:

```bash
.venv/bin/python tools/ckp2/equivalence.py \
  --baseline .bhf-benchmark-evidence/ckp2-results/baseline.json \
  --compare .bhf-benchmark-evidence/ckp2-results/current.json
```

## Implementation

### Request-scoped connection reuse

`bhf_agent/db/connection.py` now provides `study_connection_scope()`, a
reentrant synchronous scope backed by a `ContextVar` and a request-local
`_ConnectionScope`.

- `connect()` reuses one connection per resolved database path and access mode
  inside the scope. The connection is retained for the request and closed when
  the outermost scope ends.
- Scoped connections still commit or roll back on each `with connect(path) as
  connection` block. `_ScopedConnection.__exit__` keeps the handle open while
  preserving SQLite transaction context-manager behavior.
- A scope is owned by its creating thread. If context is copied to another
  thread, that thread gets its own scope or a non-shared connection, so one
  request never shares a mutable study connection or transaction with another.
- Read-only and writable connections use distinct keys. No user-study state is
  stored in a module-level cache.
- `bhf_agent/study_db.py` records the database path and schema-ready stamp on
  each connection, so `_ensure_schema` does not repeatedly run
  `PRAGMA database_list` for the same handle.

Read paths in Narrative Explorer, the archaeology service, map service, and
Unified Research Library run inside this scope. The scope is intentionally not
a cross-request pool.

### Archaeology optimization

`bhf_agent/db/repositories/archaeology.py` and
`bhf_agent/archaeology_service.py` now:

- Batch-load item Scripture links, item media, and site media with chunked
  `IN` queries instead of per-item queries.
- Batch-load source metadata through `_attach_sources` and
  `get_sources_batch`.
- Count the catalogue with `SELECT COUNT(*)` rather than loading every item
  for `catalog_count()`.
- Skip source attachment in search paths that discard it.
- Add an optional indexed `scripture_reference` filter to
  `list_archaeology_items`; the resolver uses it so passage links are selected
  through `idx_archaeology_scripture_links_reference` rather than reading every
  link row. The bounded item/site scans still supply the authoritative ranking
  and related-context rules.
- Batch archaeology-to-CKL links for `get_site()` and batch item loads for
  `related_to_ckl()`. `get_site()` now uses one connection and one CKL-link
  query instead of one query per site item.
- Reuse preloaded `scripture_links` and `media` in cards when the keys exist,
  avoiding fallback N+1 queries for records with empty lists.

All existing evidence, ranking, eligibility, caution, source, and media rules
are unchanged.

### Maps optimization

`bhf_agent/db/repositories/maps.py`, `bhf_web/map_service.py`,
`bhf_web/services/map_matching.py`, and
`bhf_web/services/map_serializers.py` now:

- Use indexed passage loaders for place references and route references:
  `list_place_references_for_passage` and
  `list_route_references_for_passage`.
- Batch-load references for matched marker IDs with
  `list_place_references_for_ids` and batch route references for route
  records. The existing serializer seam is preserved; monkeypatched serializers
  still receive the original calling convention.
- Batch political-context layer references and route source metadata.
- Reuse route `scripture_links` in `route_to_item` instead of querying them
  again.
- Avoid full reference hydration when the Research Library map path does not
  use it (`get_biblical_place_markers(include_references=False)`). Raw
  `place_reference` rows have no `reference` field, so the existing
  normalization already produced `[]` for Research map records; the response
  is byte-identical.
- Add two narrowly bounded caches because batched queries alone left the maps
  places lookup above the 15 ms target (about 25 ms in isolated measurement):
  - `study_db._BIBLICAL_PLACES_CACHE`: at most 8 database paths, keyed by the
    resolved path and file stamp `(dev, ino, size, mtime_ns, ctime_ns)`, stores
    the unfiltered place catalogue. Returned records are defensive clones with
    fresh `aliases` and `periods` lists; period filtering is applied per call.
  - `map_service._PLACE_MATCH_INDEX`: at most 8 database paths, keyed by file
    stamp plus a place-list signature, stores prepared `(raw, normalized)` place
    terms and the maximum term word count. It is only used when the default
    `list_biblical_places` function is active, so monkeypatched catalogue
    loaders bypass it.
- Replace repeated per-term substring checks with a passage phrase set built
  from the normalized passage tokens up to the cached maximum term length.
  Stopword and empty-term filtering, candidate term order, matched terminology,
  and `PassageTextMatcher` behavior remain equivalent. Text matching is now
  exact set membership over bounded noun phrases instead of per-term substring
  scans.

### Source metadata batching

`bhf_agent/db/repositories/sources.py` adds `get_sources_batch()`, and
`bhf_agent/study_db.py` adds the bounded `_SOURCE_CACHE` and `_attach_sources`
helper. The reference lookup in `get_sources_batch()` now uses one `UNION ALL`
query over the seven reference tables per 100-source-id chunk, preserving
table order and name ordering for each source. This reduces a cold source
metadata load from eight statements (sources plus seven tables) to two, while
keeping the full reference list and counts identical.

### Research Library integration

`bhf_web/services/unified_research.py` now runs search inside the request
scope, uses the archaeology count query and batched search records, and avoids
unused map place-reference hydration. Ordering, counts, facets, filters,
classifications, pagination, and searchable fields are unchanged. The broader
Research Library search-index and filtering redesign remains deferred to CKP4,
as requested.

### Cache summary

All new caches are process-local, bounded, keyed by the resolved database path
and file stamp, and contain only immutable database catalogue metadata or
prepared search terms. They do not cache user notes, highlights, saved studies,
or other mutable user-study state. File replacement changes the inode and
timestamps, which invalidates every cache. Regression tests cover defensive
cloning, database replacement invalidation, cache bypass with monkeypatched
loaders, and database schema freshness.

## Before-and-after SQL access and timings

`tools/ckp2/study_db.py` traces warm requests after one computing request.
Values are from the final optimized tree and the baseline archive.

| Route | Mode | Study connections | Study SQL | CKL SQL | Total SQL | Rows returned | Request ms |
|---|---|---:|---:|---:|---:|---:|---:|
| `/api/narrative-explorer/v1/passages/Genesis/6` | Baseline | 161 | 483 | 2 | 485 | 10,913 | 222.31 |
| | Optimized | 1 | 10 | 2 | 12 | 1,740 | 98.91 |
| `/api/narrative-explorer/v1/passages/Acts/2` | Baseline | 245 | 735 | 2 | 737 | 11,542 | 411.71 |
| | Optimized | 1 | 10 | 2 | 12 | 2,383 | 229.05 |
| `/api/research/library?scope=all&limit=10` | Baseline | 163 | 489 | 0 | 489 | 9,465 | 164.49 |
| | Optimized | 1 | 7 | 0 | 7 | 218 | 59.61 |
| `/api/research/library?scope=all&q=covenant&limit=10` | Baseline | 163 | 489 | 0 | 489 | 9,465 | 195.99 |
| | Optimized | 1 | 7 | 0 | 7 | 218 | 68.94 |
| `/api/research/library?scope=passage&book=Genesis&chapter=6&limit=20` | Baseline | 161 | 483 | 2 | 485 | 10,913 | 251.93 |
| | Optimized | 1 | 10 | 2 | 12 | 1,740 | 123.16 |

Additional observations:

- A cold first Genesis 6 request on the optimized tree opened 2 study
  connections and executed 19 study SQL statements (37 before the source
  `UNION ALL` consolidation), so it also stays inside the 10-connection and
  30-statement targets.
- Warm optimized routes contain no repeated SQL statements. The baseline
  Genesis 6 route executed `PRAGMA foreign_keys = ON` and `PRAGMA database_list`
  161 times each and repeated per-item archaeology link queries.
- Genesis 6 study SQL rows include 668 place references for the four matched
  places, 75 archaeology items, 75 media rows, 47 sites, and 1 route. Acts 2
  includes 1,331 place references for its matched places, which is the main
  reason it remains above 2,000 rows.
- Query plans use the existing reference indexes:

| Query shape | `EXPLAIN QUERY PLAN` result |
|---|---|
| Archaeology links for items | `SEARCH archaeology_scripture_links USING INDEX idx_archaeology_scripture_links_item (item_id=?)` |
| Archaeology links filtered by passage | `SEARCH archaeology_scripture_links USING INDEX idx_archaeology_scripture_links_reference (book=? AND chapter=? AND verse_start<?)` |
| Place references filtered by passage | `SEARCH place_references USING INDEX idx_place_references_reference (book=? AND chapter=? AND verse_start<?)` |
| Place references by matched IDs | `SEARCH place_references USING INDEX idx_place_references_place (place_id=?)` |
| Route references filtered by passage | `SEARCH route_references USING INDEX idx_route_references_reference (book=? AND chapter=? AND verse_start<?)` |
| Full catalogue reads (bounded, still needed for ranking/context) | `SCAN archaeology_items USING INDEX idx_archaeology_items_confidence`; `SCAN biblical_places USING INDEX idx_biblical_places_confidence` |

No schema migration or new index was required. The indexed passage queries
avoid scanning the full reference table; the remaining full catalogue scans are
bounded by the current catalogue size and are used only where ranking or
related-context semantics require the complete candidate set.

## Component timings

`tools/ckp1/components.py` warm component medians:

| Passage | Maps lookup baseline → optimized | Archaeology lookup baseline → optimized | Projection build baseline → optimized | Items |
|---|---:|---:|---:|---:|
| Genesis 6 | 42.49 → 4.64 ms | 102.69 → 4.32 ms | 68.71 → 68.70 ms | 57 |
| Exodus 3 | 51.17 → 5.98 ms | 100.78 → 4.35 ms | 103.13 → 103.69 ms | 53 |
| Deuteronomy 32 | 73.30 → 7.22 ms | 101.81 → 4.31 ms | 99.89 → 100.94 ms | 76 |
| John 1 | 92.73 → 6.45 ms | 109.60 → 4.33 ms | 89.00 → 88.80 ms | 49 |
| Acts 2 | 102.79 → 7.46 ms | 110.34 → 4.33 ms | 174.47 → 176.00 ms | 100 |

Related study-database adapter medians:

| Adapter | Baseline | Optimized | Rows |
|---|---:|---:|---:|
| `list_biblical_places` | 9.22 ms | 0.69 ms | 1,338 |
| `list_place_references` | 12.25 ms | 12.61 ms | 7,741 |
| `archaeology_list_items` | 97.85 ms | 3.28 ms | 75 |
| `archaeology_for_passage` | 86.95 ms | 4.36 ms | 18 |
| `maps_places_for_passage` | 40.69 ms | 4.29 ms | 7 |
| `maps_routes_for_passage` | 1.99 ms | 0.86 ms | 7 |

The archaeology and maps lookup targets of 15 ms are met for every measured
passage. Projection building is now the largest Narrative Explorer component
and is unchanged, which is why warm route p95 remains above the older CKP1
aspirational p95 targets (Genesis 6 118.16 ms optimized vs 75 ms target; Acts 2
236.43 ms vs 120 ms).

## Route matrix before and after

`tools/ckp1/matrix.py` warm in-process TestClient medians and p95 values.
Response bytes are identical in every row.

| Route case | Baseline ms | Optimized ms | Reduction | Baseline p95 | Optimized p95 | Bytes baseline / optimized |
|---|---:|---:|---:|---:|---:|---:|
| `ne:Genesis 1` | 227.56 | 96.54 | 57.6% | 244.28 | 128.47 | 554,088 / 554,088 |
| `ne:Genesis 6` | 229.31 | 99.97 | 56.4% | 248.29 | 118.16 | 523,077 / 523,077 |
| `ne:Exodus 3` | 271.30 | 135.19 | 50.2% | 293.86 | 154.58 | 710,193 / 710,193 |
| `ne:Deuteronomy 32` | 290.80 | 133.69 | 54.0% | 309.18 | 155.65 | 882,618 / 882,618 |
| `ne:Psalm 82` | 163.23 | 43.38 | 73.4% | 182.25 | 44.33 | 274,387 / 274,387 |
| `ne:Isaiah 6` | 187.28 | 60.15 | 67.9% | 202.07 | 76.93 | 207,125 / 207,125 |
| `ne:John 1` | 297.93 | 119.36 | 59.9% | 312.54 | 138.98 | 495,343 / 495,343 |
| `ne:John 10` | 233.16 | 65.69 | 71.8% | 252.62 | 83.21 | 177,322 / 177,322 |
| `ne:Acts 2` | 403.41 | 212.46 | 47.3% | 418.73 | 236.43 | 1,148,063 / 1,148,063 |
| `ne:Revelation 12` | 175.53 | 46.26 | 73.6% | 194.99 | 47.94 | 140,969 / 140,969 |
| `ne:Genesis 1:1` | 183.64 | 65.61 | 64.3% | 207.15 | 88.39 | 327,919 / 327,919 |
| `ne:John 10:30-38` | 154.68 | 34.82 | 77.5% | 175.61 | 53.40 | 50,107 / 50,107 |
| `ne:John/10?verse_start=30&verse_end=38` | 155.43 | 34.16 | 78.0% | 174.97 | 34.94 | 50,107 / 50,107 |
| `ne:Genesis/1?verse_start=1` | 184.53 | 65.92 | 64.3% | 206.68 | 66.50 | 327,919 / 327,919 |
| `research:all10` | 164.12 | 38.66 | 76.4% | 190.63 | 62.86 | 22,759 / 22,759 |
| `research:all50` | 166.77 | 38.69 | 76.8% | 191.29 | 64.46 | 64,098 / 64,098 |
| `research:offset10` | 166.52 | 37.95 | 77.2% | 193.74 | 64.70 | 22,088 / 22,088 |
| `research:offset1000` | 169.96 | 38.95 | 77.1% | 200.78 | 62.62 | 19,497 / 19,497 |
| `research:offset6000` | 169.63 | 38.59 | 77.3% | 194.21 | 62.02 | 50,240 / 50,240 |
| `research:q=covenant` | 192.19 | 68.87 | 64.2% | 216.33 | 93.87 | 136,857 / 136,857 |
| `research:q=no_match` | 198.69 | 66.39 | 66.6% | 218.74 | 93.56 | 1,559 / 1,559 |
| `research:q=Genesis6` | 202.29 | 73.08 | 63.9% | 226.78 | 101.32 | 74,348 / 74,348 |
| `research:reference` | 167.17 | 40.32 | 75.9% | 198.72 | 68.55 | 58,603 / 58,603 |
| `research:subject` | 164.79 | 37.66 | 77.1% | 190.98 | 66.24 | 19,024 / 19,024 |
| `research:source` | 164.76 | 38.70 | 76.5% | 195.19 | 64.12 | 54,260 / 54,260 |
| `research:evidence` | 169.37 | 42.52 | 74.9% | 203.34 | 70.42 | 52,597 / 52,597 |
| `research:scope=passage` | 231.93 | 101.98 | 56.0% | 271.08 | 127.44 | 55,034 / 55,034 |
| `research:selected_verses` | 236.38 | 67.17 | 71.6% | 264.11 | 69.58 | 17,467 / 17,467 |
| `research:community_review` | 160.88 | 33.92 | 78.9% | 195.40 | 59.31 | 47,974 / 47,974 |
| `research:general_research` | 1.03 | 1.03 | 0.2% | 1.13 | 1.19 | 942 / 942 |

### Research Library service scenarios

`tools/ckp1/research.py` service-level results (selected; full log in
`.bhf-benchmark-evidence/ckp2-results/`):

| Scenario | Baseline median | Optimized median | Baseline p95 | Optimized p95 |
|---|---:|---:|---:|---:|
| `all_cold_catalogue` | 461.28 ms | 269.12 ms | — | — |
| `all_warm` | 166.23 ms | 41.34 ms | 179.16 ms | 58.40 ms |
| `all_limit50` | 167.17 ms | 41.06 ms | 182.03 ms | 55.40 ms |
| `all_page2` | 167.39 ms | 40.48 ms | 182.42 ms | 53.14 ms |
| `all_offset1000` | 170.98 ms | 40.75 ms | 186.07 ms | 54.91 ms |
| `all_offset6000` | 165.66 ms | 39.68 ms | 180.42 ms | 53.85 ms |
| `text_first` | 276.49 ms | 152.22 ms | — | — |
| `text_warm` | 203.13 ms | 73.54 ms | 215.46 ms | 88.45 ms |
| `text_scripture` | 206.88 ms | 78.53 ms | 222.03 ms | 94.69 ms |
| `reference_warm` | 166.38 ms | 39.38 ms | 182.50 ms | 55.45 ms |
| `filter_subject` | 166.93 ms | 42.18 ms | 203.03 ms | 55.91 ms |
| `filter_source` | 168.55 ms | 40.87 ms | 184.43 ms | 57.91 ms |
| `filter_evidence` | 174.15 ms | 44.70 ms | 186.32 ms | 63.11 ms |
| `scope_passage` | 232.17 ms | 99.54 ms | 247.56 ms | 100.44 ms |
| `scope_passage_selected_verses` | 236.86 ms | 65.95 ms | 251.53 ms | 67.93 ms |
| `scope_community_review` | 159.04 ms | 32.46 ms | 181.25 ms | 54.85 ms |
| `scope_general_research_unavailable` | 0.013 ms | 0.015 ms | 0.018 ms | 0.020 ms |

Counts, completeness values, and response bytes are identical in every
scenario. Deep pagination offsets 10 through 6,000 remain within about 1 ms of
each other in the optimized warm runs; filtering still scans the full Research
catalogue per request, which is deferred to CKP4.

## Concurrency results

`tools/ckp1/concurrency.py` starts a real single-process `uvicorn` server and
sends 16 requests per concurrency level after one warmup request.

### Narrative Explorer

| Concurrency | Baseline median | Optimized median | Baseline p95 | Optimized p95 | Baseline RPS | Optimized RPS | Errors baseline / optimized |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 230.45 ms | 101.30 ms | 259.00 ms | 124.24 ms | 4.20 | 9.61 | 0 / 0 |
| 2 | 419.31 ms | 198.81 ms | 493.50 ms | 300.29 ms | 4.83 | 9.65 | 0 / 0 |
| 4 | 1,035.13 ms | 460.95 ms | 1,240.40 ms | 700.78 ms | 3.72 | 8.78 | 0 / 0 |
| 8 | 4,368.15 ms | 1,277.21 ms | 5,225.97 ms | 1,538.37 ms | 1.72 | 6.01 | 0 / 0 |

### Research Library

| Concurrency | Baseline median | Optimized median | Baseline p95 | Optimized p95 | Baseline RPS | Optimized RPS | Errors baseline / optimized |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 170.15 ms | 39.34 ms | 193.38 ms | 62.57 ms | 5.74 | 22.26 | 0 / 0 |
| 2 | 290.69 ms | 86.14 ms | 315.22 ms | 100.09 ms | 6.88 | 22.96 | 0 / 0 |
| 4 | 671.85 ms | 179.45 ms | 881.31 ms | 266.63 ms | 5.84 | 22.10 | 0 / 0 |
| 8 | 2,231.84 ms | 429.25 ms | 4,267.61 ms | 590.26 ms | 2.99 | 17.70 | 0 / 0 |

Cold first Narrative Explorer request after server startup fell from
2,499.75 ms to 509.50 ms in this run, and startup-to-ready fell from 7.07 s to
3.22 s (startup timing includes normal environment variance). Throughput
improves over baseline at every level. Absolute throughput still decreases at
concurrency 8 because projection and JSON work is CPU-bound in one Python
worker; this is unchanged architecture and a CKP5 target.

## Memory results

`tools/ckp1/memory.py` tracemalloc peaks and process RSS deltas:

| Phase | Baseline traced peak | Optimized traced peak | Baseline RSS delta | Optimized RSS delta |
|---|---:|---:|---:|---:|
| Provider cold | 1.92 MB | 1.92 MB | +8.21 MB | +8.05 MB |
| Provider warm (100 calls) | 0.36 MB | 0.36 MB | +0.01 MB | +0.02 MB |
| Research cold catalogue | 60.13 MB | 60.13 MB | +115.88 MB | +115.73 MB |
| Research warm (10 calls) | 9.67 MB | 3.94 MB | +0.19 MB | +0.23 MB |
| Research text query (10 calls) | 20.15 MB | 14.42 MB | +7.87 MB | +7.86 MB |
| Projection Genesis 6 (10 calls) | 25.11 MB | 20.20 MB | +17.92 MB | +8.78 MB |
| 4 concurrent projections | 26.43 MB | 8.15 MB | +14.07 MB | +6.66 MB |
| 4 concurrent research searches | 27.34 MB | 12.35 MB | +10.48 MB | +5.00 MB |
| Process end RSS / peak RSS | 208.50 / 214.45 MB | 189.14 / 191.20 MB | | |

Cold canonical catalogue memory is unchanged; that is the dominant one-time
cost. Warm and concurrent phases use less memory because repeated study
queries and full catalogue hydration are removed. The bounded caches did not
raise end-of-run RSS above baseline.

## Correctness and response equivalence

`tools/ckp2/equivalence.py` captured deterministic responses from the baseline
commit and the optimized tree with the same database and CKL index. It compared
both SHA-256 of raw HTTP response bytes and canonical sorted-JSON hashes, plus
adapter output hashes.

Result: **equivalence verified: 46 routes, 15 adapters**, with no mismatches.

Covered routes include:

- All 12 CKP1 Narrative Explorer passages (chapters, single verse, verse range,
  and query-style verse range), verifying identities, ordering, projection
  items, Scripture associations, evidence/citations, map markers/routes, and
  archaeology fields.
- Research Library scopes and filters: `scope=all`, `all&limit=50`, text
  queries including no match and Genesis 6, reference, subject, source,
  evidence classification, passage scope, selected verses, community review,
  general research unavailable state, and cursor offsets 10, 1,000, and 6,000.
- Maps routes: catalogue, period filter, biblical places, routes, historical
  layers, political context, search, places-for-passage, routes-for-passage,
  archaeology-for-passage, related-passages-for-place.
- Archaeology routes: for-passage, item detail, site detail, search.

Adapter snapshots compare all archaeology items, sites with and without
details, catalogue count, search with and without media, item detail, site
detail, CKL links, passage resolution, biblical places, place references, and
map routes.

Additional regression coverage in `tests/test_ckp2_study_db_performance.py`
verifies:

- Reentrant connection reuse, read-only separation, close on scope exit,
  commit/rollback semantics, and thread isolation (including copied context).
- Bounded place cache cloning and invalidation after database file replacement,
  including map text matching using the new catalogue.
- Batched archaeology catalogue/site/CKL reads with connection and SQL bounds
  and no per-item media or CKL loops.
- Map passage and grouped reference loaders matching full-table filtered reads.
- Indexed query plans for place, route, and archaeology reference lookups.

No scholarly data was modified. Private-study and device-local translation
boundaries, review/publication statuses, offline assets, and PWA behavior are
covered by the passing Python, frontend, Playwright, and WebKit suites below.

## Regression, integrity, and browser checks

Run from the worktree:

```bash
.venv/bin/python tools/validate.py framework/
.venv/bin/python -m framework.canonical_library verify-db \
  --database .bhf-data/ckp1-ckl.sqlite
.venv/bin/python -m pytest -q \
  tests/test_verified_ckl_provider.py \
  tests/test_ckl_index_lifecycle.py \
  tests/test_vercel_ckl_index.py \
  tests/test_ckl_provider_consumers.py \
  tests/test_ckl_scope_semantics.py \
  tests/test_unified_research_performance.py \
  tests/test_narrative_explorer_api.py \
  tests/test_narrative_explorer_projection.py \
  tests/test_narrative_explorer_passages.py \
  tests/test_narrative_explorer_map_matching.py \
  tests/test_ed2a_narrative_explorer_projection.py \
  tests/test_unified_research.py \
  tests/test_unified_research_route.py \
  tests/test_phase6f_research_discovery.py \
  tests/test_research_category_coverage.py \
  tests/test_naked_bible_research.py \
  tests/test_research_trails.py \
  tests/test_archaeology_service.py \
  tests/test_archaeology_resolver.py \
  tests/test_archaeology_data_integrity.py \
  tests/test_map_kml.py \
  tests/test_map_tools.py \
  tests/test_ckp2_study_db_performance.py
npm test
.venv/bin/python -m pytest -q tests/playwright
.venv/bin/python -m pytest -q tests/webkit
```

Results:

- `tools/validate.py framework/`: 94 modules valid, exit 0.
- `framework.canonical_library verify-db` against the disposable current-corpus
  index: verified, exit 0 (687 objects, 1,408 evidence items, 5,348 sources,
  schema 4, 127,057,920 bytes).
- Targeted Python pytest set: **305 passed, 1 skipped**, 1 existing
  deprecation warning in 26.90 s. The skipped case is in the selected existing
  suite; no failures.
- Frontend Node test suite (`npm test`): **385 passed, 0 failed**.
- Playwright Chromium browser suite (`tests/playwright`): **66 passed**.
- WebKit Safari/PWA research suite (`tests/webkit`): **13 passed**.
- Headless Chromium rendering (`tools/ckp1/browser.py`) is effectively
  unchanged: Research Library initial/filter/next-page medians ~32 ms
  (two-frame wait floor) and Narrative Explorer overview render ~0.3 ms
  median, 3.2 ms p95, 57 items, 77 DOM nodes. The UI assets were not changed.

## Remaining costs and unmet aspirational targets

- **Projection building** now dominates Narrative Explorer latency: 68.70 ms
  for Genesis 6 and 176.00 ms for Acts 2. This was out of CKP2 scope and is why
  route p95 remains above the older CKP1 p95 targets even though median
  reductions exceed 40%.
- **CKL provider identity** still costs about 13 ms per warm request in its
  existing path; the CKL SQL queries are still 2 statements and not part of
  CKP2.
- **Acts 2 row volume** is 2,383 rows, above the CKP1 aspirational 2,000-row
  goal. Most of the excess is 1,331 place-reference rows hydrated for matched
  Acts 2 map markers; archaeology catalogue scans and media rows account for
  the rest. Preserving exact marker output requires these rows; reducing them
  needs a consumer-shaped reference projection or aggregation in a later phase
  rather than silent truncation.
- **Research Library filtering/search** still scans and filters the full
  6,448-record catalogue per request. Warm `scope=all` is now 41.34 ms median
  (58.40 ms p95), but text queries remain 73.54 ms median (88.45 ms p95) and
  scored passage scope is 99.54 ms median. Broader search-index redesign is
  deferred to CKP4.
- **Single-process concurrency** still degrades at concurrency 4 and 8 because
  projection, Research filtering, and JSON serialization are CPU-bound in one
  process. CKP2 improves throughput 2.3x at concurrency 1 and 3.5x at
  concurrency 8 for Narrative Explorer, and 3.9x to 5.9x for Research Library,
  but it does not add workers.
- **Cold canonical catalogue memory** remains about 60 MB traced peak and
  +115 MB RSS on the first Research call; this is unchanged from CKP1.
- **Browser rendering** was measured with captured fixtures and mocked fetch in
  headless Chromium; Safari/WebKit painting and real network time are not
  included in those render numbers. The separate WebKit test suite passes.

## Updated CKP3-CKP5 recommendations

These are recommendations only. CKP2 did not start CKP3, merge, or promote.

### CKP3 — CKL read path: provider acquisition fast path and indexed Scripture overlap

Combine the original CKP1 CKP3 provider work with the deferred CKL Scripture
overlap indexing, since CKP2 addressed the study database access bottleneck
instead.

- Remove the repeated full source-inventory walk from warm provider calls while
  keeping cold verification, staleness detection, corruption detection, and
  fail-closed behavior. Keep warm `get_library()` p95 at most 1 ms and preserve
  a single content-signature computation and integrity verification on cold
  initialization.
- Change CKL Scripture retrieval to filter by parsed book/chapter/verse range
  through the range index instead of reading every reference for the book and
  sorting three union branches. Preserve exact overlap semantics, scoring,
  matched terms/fields, ordering, coverage, and both SQLite/JSON behavior.
- Acceptance: warm provider p95 <= 1 ms; cold initialization within 300 ms at
  1x and <= 1.5 s in the bind-mounted container path; Genesis 6 union rows read
  fall from 871 to at most the overlapping span count (at least 80% fewer);
  uncapped Genesis 6 lookup p50/p95 <= 1 ms at 1x and <= 5 ms at 10x; query
  count remains 1 for repeated lookups; all CKL integrity, stale, replaced
  database, fallback, and concurrent provider tests pass.
- Re-run the CKP2 equivalence snapshot and add CKL-specific response
  equivalence before considering this phase complete.

### CKP4 — Research Library search index and projection cost

Defer broader search-index redesign until this phase, as CKP2 requested.

- Build a deterministic, invalidated Research Library search/filter index or
  precomputed record projections so warm filtering does not scan and normalize
  every catalogue record per request. Keep facets, classifications, counts,
  ordering, pagination, source status, and editorial boundaries identical.
- Target warm `scope=all` p95 <= 75 ms (already met in CKP2 at 58.40 ms), text
  query p95 <= 100 ms, and scored `scope=passage` p95 <= 120 ms. Preserve
  offset-independent pagination.
- Reduce projection work or add a narrowly bounded projection-input cache keyed
  by CKL library identity and study database signature; target projection build
  median <= 35 ms for Genesis 6 and <= 90 ms for Acts 2, and warm Narrative
  Explorer p95 <= 75 ms / <= 120 ms for those passages. Do not cache mutable
  user study state; keep cache invalidation tests for database replacement,
  stale CKL data, schema migration, and concurrent first access.
- This is the phase to review map marker reference volume for consumers that
  need only a bounded display projection, with explicit equivalence evidence
  rather than silent truncation.

### CKP5 — Scale, filtering/pagination at size, browser/PWA painting, and concurrency architecture

- Extend the CKP1 synthetic scaling checks to the CKP2 study access paths and
  the CKP4 Research index at 1x, 2x, 5x, and 10x. Keep response equivalence,
  cache invalidation, and fail-closed provider checks at each scale.
- Require deep pagination work to stay independent of offset (offset 6,000 vs
  offset 10 within 20%) and all 1x-10x response equivalence and offline/PWA
  tests to pass.
- Measure browser rendering at scale, including Research Library initial,
  filter, and next-page refresh p95 <= 50 ms in headless Chromium, Narrative
  Explorer overview render p95 <= 20 ms, and Safari/WebKit/PWA painting in an
  isolated environment.
- Address single-process CPU degradation at concurrency 4 and 8: measure
  bounded multi-worker/process deployment or move pure projection and
  serialization work off the request event loop. Report throughput and p95 at
  concurrency 1, 2, 4, and 8 against the CKP2 optimized baseline (Narrative
  Explorer 9.61/9.65/8.78/6.01 RPS; Research Library
  22.26/22.96/22.10/17.70 RPS) and keep zero-error behavior and memory bounded.

## Limitations

- All timings are single-host Apple Silicon macOS measurements with local SSD
  data. TestClient timings are in-process; concurrency uses one real uvicorn
  process. Network, TLS, proxy, CDN, and production deployment latency are not
  included.
- Warm route and service timings assume provider and catalogue priming before
  measurement, matching CKP1. Cold first-request and cold provider costs are
  reported separately where measured.
- Rows returned are counted by replaying traced SELECT SQL on a read-only
  connection; SQLite does not expose exact rows-examined counts, so indexed
  plans and table sizes supply query-shape evidence.
- The baseline used a temporary archive of commit `73611bf7` with the same
  study database and CKL index. No production Docker rebuild, Vercel preview
  deployment, or production promotion was performed.
- No scholarly data, CKL JSON, curation records, or passage bridge records were
  changed. No CKP3 implementation, merge, push, or promotion was performed. PR
  #141 remains a draft.
