# CKP1 runtime performance baseline and bottleneck investigation

Baseline branch: `feature/ckl-performance-scalability` at `5a545352`, based on
corpus/runtime commit `13d5d3e3`. This report completes the CKP1 investigation
without changing scholarly data or production architecture.

Environment: Apple Silicon (`arm64`), 8 logical CPUs, 16 GiB RAM, macOS
`Darwin 27.2.0`, Python 3.12.14 virtual environment, local SSD. Timings are
single-host measurements. Raw JSON logs are in the ignored local directory
`.bhf-benchmark-evidence/ckp1-results/`. The benchmark scripts are committed under
`tools/ckp1/` so every table below can be reproduced.

## Reproducing the measurements

Build a disposable CKL SQLite index from the current JSON corpus and prepare a
study database copy. All generated files stay under ignored `.bhf-data/`.

```bash
export PYTHONPATH="$PWD"
export BHF_DATA_DIR="$PWD/.bhf-data/ckp1-data"
export BHF_CKL_BACKEND=sqlite
export BHF_CKL_DATABASE_PATH="$PWD/.bhf-data/ckp1-ckl.sqlite"
export BHF_CKL_STALE_DATABASE_POLICY=error
export BHF_COLD_START_DIAGNOSTICS=1   # route stage captures

.venv/bin/python -m framework.canonical_library prepare-db \
  --output "$BHF_CKL_DATABASE_PATH"
.venv/bin/python -c 'from bhf_agent.study_db import initialize_database; initialize_database(".bhf-data/ckp1-data/study.sqlite")'

.venv/bin/python tools/benchmark_ckp1.py
.venv/bin/python tools/benchmark_ckl_storage.py --database "$BHF_CKL_DATABASE_PATH"
.venv/bin/python tools/ckp1/routes.py
.venv/bin/python tools/ckp1/detail.py
.venv/bin/python tools/ckp1/matrix.py
.venv/bin/python tools/ckp1/components.py
.venv/bin/python tools/ckp1/research.py
.venv/bin/python tools/ckp1/sql.py
.venv/bin/python tools/ckp1/scale.py 1  "$PWD/.bhf-data/ckp1-data/study.sqlite"
.venv/bin/python tools/ckp1/scale.py 2  "$PWD/.bhf-data/ckp1-data/study.sqlite"
.venv/bin/python tools/ckp1/scale.py 5  "$PWD/.bhf-data/ckp1-data/study.sqlite"
.venv/bin/python tools/ckp1/scale.py 10 "$PWD/.bhf-data/ckp1-data/study.sqlite"
.venv/bin/python tools/ckp1/concurrency.py
.venv/bin/python tools/ckp1/memory.py
.venv/bin/python tools/ckp1/browser.py
.venv/bin/python tools/ckp1/docker_runtime.py --worktree 700d466716e3
```

Environment differences for specific tools are noted in their sections.
`benchmark_ckp1.py` and `scale.py` build their own disposable databases.
`concurrency.py` starts `uvicorn` as a child process. `browser.py` needs the
Playwright Chromium runtime installed.

## Short answer

The dominant warm-path cost is not CKL Scripture retrieval. It is repeated
study-database catalogue loading for archaeology and maps, plus bridge
projection work. For a warm Narrative Explorer request for Genesis 6
(about 229 ms median in the route matrix), the breakdown was:

| Stage | Warm median (ms) | Approximate share |
|---|---:|---:|
| Archaeology lookup (all 75 items, links, media; N+1 reads) | 94.4 | 41% |
| Projection building for 57 items | 68.5 | 30% |
| Maps lookup (1,338 places, 7,741 place references) | 43.8 | 19% |
| CKL provider identity check (all 729 JSON file stats) | 12.7 | 6% |
| CKL Scripture retrieval | 2.3 | 1% |
| Naked Bible lookup | 2.6 | 1% |
| Projection validation | 0.3 | <1% |
| JSON response serialization | 2.2 | 1% |
| FastAPI/route overhead | remainder | small |

Genesis 6 is not the worst case. Acts 2 reached 405.7 ms median (projection
180.4 ms; maps 102.8 ms; archaeology 103.3 ms; 1,148,063 response bytes).
Cold provider initialization took 316-334 ms. The first Narrative Explorer
request after startup took 692-850 ms, and a cold bytecode-import process took
2.8-7.4 s before serving.

## Current-corpus retrieval baseline

`tools/benchmark_ckp1.py` builds a disposable database and samples 30
consecutive uncapped lookups per passage in one shared repository. Latest run:
build time 17.55 s, database size 127,057,920 bytes. Times cover Python overlap
checks, object retrieval, and scoring; they exclude provider access, HTTP, and
rendering.

| Passage | Objects | Median ms | p95 ms | Maximum ms |
|---|---:|---:|---:|---:|
| Genesis 1 | 21 | 2.21 | 2.40 | 2.42 |
| Genesis 6 | 7 | 2.16 | 2.24 | 2.27 |
| Exodus 3 | 28 | 0.96 | 1.02 | 1.03 |
| Deuteronomy 32 | 14 | 0.53 | 0.56 | 0.57 |
| Psalm 82 | 1 | 0.86 | 0.93 | 0.93 |
| Isaiah 6 | 12 | 0.88 | 0.93 | 0.94 |
| John 1 | 33 | 0.89 | 0.92 | 0.94 |
| John 10 | 1 | 0.78 | 0.79 | 0.79 |
| Acts 2 | 48 | 2.34 | 2.46 | 2.52 |
| Revelation 12 | 2 | 0.52 | 0.53 | 0.54 |
| Genesis 1:1 | 13 | 2.24 | 2.32 | 2.35 |
| John 10:30-38 | 1 | 0.81 | 0.84 | 0.90 |

Retrieval latency does not correlate strongly with the number of matches.
Genesis 6 (7 matches) is about as slow as Genesis 1 (21 matches), because the
book-filtered SQL reads every scripture row for the book and sorts it in
SQLite.

## Cold and warm end-to-end Narrative Explorer latency

### Startup and cold request

- TestClient process import time: 2,834 ms in the diagnostics run and
  6,933 ms in a second non-diagnostics run.
- Local `uvicorn` startup to `/api/health` HTTP 200: 7.35 s.
- First Narrative Explorer request after provider initialization:
  691.7 ms (diagnostics run), 696.7 ms (isolated `uvicorn` run), and 850.8 ms
  in the first concurrency run.
- Cold provider stages (`provider.log`): source identity 25.3 ms, content
  signature 107.1 ms, SQLite repository construction 0.5 ms, index integrity
  verification 157.3 ms, inventory fingerprint 15.2 ms, repository readiness
  9.8 ms; cold provider total 315.6 ms. In the first route trace, the
  repository-initialization span was 343.4 ms and the nested provider
  initialization span was 217.0 ms.
- Cold route support work: maps 47.1 ms, archaeology 139.5 ms, Naked Bible
  24.4 ms (first archive JSON load), projection 100.2 ms, validation 0.3 ms,
  serialization 2.2 ms.

### Warm route matrix

`tools/ckp1/matrix.py` samples each route after one priming request. Values
below are isolated, warm, in-process TestClient timings.

| Route case | Median ms | p95 ms | Max ms | Response bytes |
|---|---:|---:|---:|---:|
| `ne:Genesis 1` | 229.7 | 247.5 | 247.5 | 554,088 |
| `ne:Genesis 6` | 229.5 | 251.4 | 251.4 | 523,077 |
| `ne:Exodus 3` | 270.7 | 289.4 | 289.4 | 710,193 |
| `ne:Deuteronomy 32` | 290.6 | 309.7 | 309.7 | 882,618 |
| `ne:Psalm 82` | 165.6 | 183.6 | 183.6 | 274,387 |
| `ne:Isaiah 6` | 186.1 | 205.4 | 205.4 | 207,125 |
| `ne:John 1` | 297.2 | 314.7 | 314.7 | 495,343 |
| `ne:John 10` | 237.9 | 254.0 | 254.0 | 177,322 |
| `ne:Acts 2` | 405.7 | 420.8 | 420.8 | 1,148,063 |
| `ne:Revelation 12` | 177.1 | 200.1 | 200.1 | 140,969 |
| `ne:Genesis 1:1` | 183.4 | 221.2 | 221.2 | 327,919 |
| `ne:John 10:30-38` | 156.9 | 177.1 | 177.1 | 50,107 |
| `ne:John/10?verse_start=30&verse_end=38` | 157.1 | 180.4 | 180.4 | 50,107 |
| `ne:Genesis/1?verse_start=1` | 185.3 | 208.5 | 208.5 | 327,919 |

The first request for each route is higher while provider or process caches
warm. For Genesis 1, the first request was 678.1 ms and the median warm request
was 229.7 ms.

### Warm stage capture

`routes-diag.log` captured these stages for warm Genesis 6 requests:

| Stage | Median ms |
|---|---:|
| `ckl_source_inventory_identity` (provider identity) | 12.7 |
| `ckl_repository_initialization` | 12.8 |
| `ckl_passage_retrieval` | 2.3 |
| `study_database_acquisition` | 0.4 |
| `map_place_loading` | 9.1 |
| `map_text_matching` | 15.3 |
| `scripture_reference_lookup` | 13.9 |
| `map_marker_serialization` | 3.7 |
| `map_route_loading` | 1.3 |
| `narrative_map_lookup` | 43.8 |
| `archaeology_lookup` | 94.4 |
| `narrative_archaeology_lookup` | 94.4 |
| `narrative_naked_bible_lookup` | 2.6 |
| `narrative_projection_building` | 68.5 |
| `narrative_projection_validation` | 0.3 |
| `response_construction` | 2.2 |
| Route handler total | 225.8-242.5 |

## CKL provider initialization and source verification

`tools/ckp1/provider.py` measured each verification helper directly, then one
cold provider initialization and 100 warm `get_library()` calls with the same
configuration.

| Measurement | Median ms | p95 ms | Notes |
|---|---:|---:|---|
| `inventory_signature` over 729 JSON files | 9.853 | 11.110 | Called on every request |
| `manifest_fingerprint` | 0.187 | 0.514 | Called on every request |
| `inventory_content_signature` | 88.295 | 93.571 | Cached after first call |
| `index_inventory_fingerprint` | 14.256 | 14.457 | Reads all stored payload JSON |
| `repository.verify(quick, 128 MiB mmap cap)` | 158.389 | 160.296 | Integrity, counts, indexes |
| `SQLiteCanonicalLibrary` readiness | 13.262 | — | One-time construction |
| Provider cold `get_library()` | 315.619 | — | Total one-time initialization |
| Provider warm `get_library()` (100 calls) | 11.299 | 11.720 | Per-request cache lookup |

Cold provider stages: source inventory identity 25.313 ms, source content
signature 107.131 ms, SQLite repository construction 0.501 ms, index integrity
verification 157.328 ms, inventory fingerprint verification 15.208 ms,
repository readiness 9.778 ms; total cold provider time 315.619 ms. The nested
`ckl_provider_initialization` span was 195.803 ms; the first route measured a
343.4 ms repository-initialization span that includes the outer verification
steps. After 100 warm calls the provider snapshot showed
100 cache hits, 1 successful initialization, 1 content-signature computation,
and 1 integrity verification. The per-request identity walk (about 11.3 ms)
is repeated on every request and is about 5% of a warm Narrative Explorer
request.

Storage comparison (`tools/benchmark_ckl_storage.py`, default options: median
of 5 samples per operation and 100/1,000 repeated exact lookups):

| Metric | JSON | SQLite |
|---|---:|---:|
| Cold initialization (ms) | 13,811.22 | 13.18 |
| Peak initialization memory (KiB) | 113,116.22 | 302.83 |
| Keyword retrieval (ms) | 322.73 | 31.56 |
| Scripture lookup (ms) | 0.24 | 0.42 |
| Relationship lookup (ms) | 1.04 | 1.03 |
| 1000 repeated exact lookups (ms) | 1.20 | 1.19 |

SQLite is already the right runtime store. The remaining provider cost is
repeated source identity verification, not repository loading.

## Component timings

`tools/ckp1/components.py` timed each service component separately with warm
caches. Raw CKL retrieval excludes the provider identity check; the "CKL with
provider identity" column includes `get_library()`.

| Passage | CKL raw ms | CKL + identity ms | Maps ms | Archaeology ms | Naked Bible ms | Projection ms | Items | Validation ms | Serialization ms | JSON render ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Genesis 6 | 2.21 | 13.82 | 42.15 | 107.35 | 2.49 | 68.48 | 57 | 0.30 | 1.97 | 2.13 |
| Exodus 3 | 0.95 | 12.64 | 51.66 | 96.05 | 1.96 | 103.14 | 53 | 0.39 | 2.73 | 2.90 |
| Deuteronomy 32 | 0.57 | 12.25 | 71.74 | 99.36 | 2.77 | 100.17 | 76 | 0.37 | 3.30 | 3.58 |
| John 1 | 0.89 | 12.52 | 97.49 | 101.62 | 1.79 | 88.33 | 49 | 0.46 | 2.02 | 2.12 |
| Acts 2 | 2.34 | 13.38 | 102.83 | 103.33 | 2.09 | 180.36 | 100 | 1.14 | 4.61 | 5.09 |

Related study-database adapter costs (median, warm):

| Adapter | Median ms | Rows |
|---|---:|---:|
| `list_biblical_places` | 8.93 | 1,338 |
| `list_place_references` | 12.31 | 7,741 |
| `list_archaeology_sites(include_details=False)` | 2.59 | 47 |
| `list_archaeology_items()` (includes per-item links and media) | 89.27 | 75 |
| `ArchaeologyService.for_passage()` | 99.54 | 18 matches |
| `resolve_places_for_passage()` | 39.67 | 7 markers |
| `get_map_routes_for_passage()` | 1.90 | 7 routes |
| `public_observations()` | 0.26 warm; 27.87 first | 610 |
| `passage_observations()` | 1.93 | 31 |

Observations:

- Archaeology and maps reload entire study-database catalogues on every
  request. Archaeology item loading repeats per-item link and media queries
  (about two per item); 75 items plus other lookups produce 161 study
  connections and 483 study SQL statements in one route trace.
- Projection building is CPU-bound Python and scales with projected item
  count: 68 ms for 57 items up to 180 ms for 100 items (Acts 2).
- Serialization and validation are small (2-5 ms and 0.3-1.1 ms). They are
  not priorities for CKP2-CKP5.

## Research Library search, filtering, and pagination

`tools/ckp1/research.py` measured a service instance directly. The first
`scope=all` call builds the canonical catalogue; later calls reuse it.

| Scenario | Median ms | p95 ms | Total matches | Bytes |
|---|---:|---:|---:|---:|
| `scope=all` cold catalogue (first call) | 496.1 | — | 6,448 | 22,690 |
| `scope=all` warm, limit 10 | 189.0 | 226.8 | 6,448 | 22,690 |
| `scope=all` warm, limit 50 | 176.9 | 219.7 | 6,448 | 64,029 |
| Page 2 (offset 10, limit 10) | 173.4 | 204.5 | 6,448 | 22,019 |
| Offset 50 | 169.5 | 186.4 | 6,448 | 21,940 |
| Offset 1,000 | 167.8 | 182.3 | 6,448 | 19,428 |
| Offset 6,000 | 193.4 | 221.1 | 6,448 | 50,171 |
| Text `q=covenant`, first call | 275.2 | — | 570 | 136,788 |
| Text `q=covenant`, warm | 213.0 | 220.3 | 570 | 136,788 |
| Text `q=ckp1NoSuchTerm` warm | 214.7 | 219.4 | 0 | 1,490 |
| Text `q=Genesis 6` warm | 209.3 | 221.3 | 63 | 74,279 |
| Reference `Genesis 6:1-22`, first/warm | 163.8 / 179.2 | 190.7 | 54 | 58,534 |
| Subject `biblical_geography` | 174.0 | 188.0 | 5,248 | 18,955 |
| Source `canonical_knowledge_library` | 170.9 | 193.6 | 4,424 | 54,191 |
| Evidence `historical_context` | 175.6 | 191.0 | 39 | 52,528 |
| `scope=passage` Genesis 6 | 244.5 | 325.1 | 57 | 54,965 |
| `scope=passage` John 10 selected verses | 236.6 | 258.6 | 5 | 17,398 |
| `scope=community_review` | 157.8 | 168.2 | 276 | 47,905 |
| `scope=general_research` (preview disabled) | 0.012 | 0.017 | 0 | 873 |

Warm HTTP route medians from `matrix.py` were 164-239 ms for these cases;
first `scope=all&limit=10` was 414.0 ms; first `q=covenant` was 326.0 ms.
The difference between 164 ms and 239 ms is mostly passage projection and
`scope=passage` work.

Phase timing for the cold and warm `scope=all` requests:

| Phase | Cold call ms | Warm median ms |
|---|---:|---:|
| `_canonical_catalogue` (SQLite payload parsing to 4,424 records) | 216.0 | 0.02 (cache hit) |
| `ArchaeologyService.catalog_count` + `.search` | 95.4 + 80.1 | 50.1 + 52.8 |
| `get_biblical_place_markers` + `get_map_routes` | 32.6 + 3.7 | 25.2 + 2.2 |
| `public_observations` (Naked Bible archive) | 27.9 | 0.5 |
| `_deduplicate` | 1.3 | 1.0 |
| `_facets` | 2.5 | 2.6 |
| `_matches_text` over all records | 1.0 | 1.0 (no text query); 36.1 warm text |
| `_matches_reference_filter` over all records | 0.9 | 0.9-4.3 |

For `q=covenant`, first `_searchable_text` computation across cached records
took 107.3 ms and first `_matches_text` took 115.7 ms. Warm values were
27.8 ms and 36.1 ms. The total record set is 6,448 records
(4,424 CKL + 75 archaeology + 1,339 geography + 610 Naked Bible).

Pagination does not reduce backend work. Offsets 10, 50, 1,000, and 6,000 all
take 167-193 ms because the service always gathers, deduplicates, filters,
facets, and sorts all matching records before slicing a page. Response bytes
change with the page content, but latency does not improve at deep offsets.

## SQL query plans, counts, and rows

Database table counts in the current disposable CKL: 687 `canonical_objects`,
471,581 `canonical_keywords`, 6,370 `canonical_scripture_references`, 1,773
`canonical_evidence_scripture_references`, 3,415
`canonical_claim_scripture_references`, 1,408 `canonical_evidence_items`, and
2,329 `canonical_claims`.

Scripture retrieval SQL is a three-table `UNION ALL` filtered by `book = ?`
and ordered by `object_id, reference_text`. Plan for Genesis 6:

```
MERGE (UNION ALL)
LEFT  SEARCH canonical_scripture_references USING INDEX idx_scripture_range (book=?)
      USE TEMP B-TREE FOR ORDER BY
RIGHT SEARCH canonical_evidence_scripture_references USING INDEX idx_evidence_scripture_reference (book=?)
      USE TEMP B-TREE FOR ORDER BY
      SEARCH canonical_claim_scripture_references USING INDEX idx_claim_scripture_book (book=?)
      USE TEMP B-TREE FOR ORDER BY
```

Rows read from the book-filtered unions and returned matches:

| Reference | Union rows read | Matches | First-call SQL statements | Repeat SQL statements |
|---|---:|---:|---:|---:|
| Genesis 6 | 871 | 7 | 9 | 1 |
| Acts 2 | 837 | 48 | 49 | 1 |
| John 10 | 293 | 1 | 2 | 1 |
| Obadiah 1:19 | 73 | 2 | 3 | 1 |

Other relevant plans:

- Research catalogue read: `SCAN canonical_objects USING INDEX
  sqlite_autoindex_canonical_objects_1` (687 rows; 6,870 at 10x).
- Keyword candidate scan: `SEARCH canonical_keywords USING COVERING INDEX ...
  (term=?)`.
- FTS search: `SCAN canonical_fts VIRTUAL TABLE INDEX 0:M9`.
- Study archaeology items: `SCAN archaeology_items USING INDEX
  idx_archaeology_items_confidence` plus temp B-tree for last two sort terms.
- Study archaeology links/media: index search on `item_id` /
  `archaeology_item_id`.
- Study places: `SCAN biblical_places` (1,338 rows) plus temp B-tree.
- Study place references: `SCAN place_references` (7,741 rows) using the
  reference index.

SQL tracing captured all connections during warm route requests. SQLite's
Python API does not expose an exact "rows examined" counter, so the table also
reports rows returned to Python and table scan sizes from plans.

| Route | Request ms | Total SQL statements | DB connections opened | Unique statements | Rows returned to Python |
|---|---:|---:|---:|---:|---:|
| NE Genesis 6 | 237.3 | 485 (483 study + 2 CKL) | 161 study | 165 | 10,913 |
| Research `scope=all` | 164.0 | 489 study | 163 study | 83 | 9,465 |
| Research `scope=all&q=covenant` | 202.7 | 489 study | 163 study | 83 | 9,465 |
| Research `scope=passage` Genesis 6 | 263.5 | 485 (483 + 2 CKL) | 161 study | 165 | 10,913 |

Most repeated statements are `PRAGMA foreign_keys = ON` and
`PRAGMA database_list` (161-163 executions each, one set per connection).
Archaeology item link reads repeat once per item across `catalog_count` and
`search`. This is a clear N+1 connection/query pattern in the study database
layer.

Keyword/FTS timing: `search_fts("covenant")` median 1.02 ms; legacy
`search_keywords("covenant")` median 28.42 ms; `retrieve_by_keywords` median
24.13 ms.

## Synthetic corpus scaling at 1x, 2x, 5x, and 10x

`tools/ckp1/scale.py` replicates current objects with new IDs through the
production SQLite writer (`_write_database`) and measures the main paths.
Metadata fingerprints are synthetic markers and provider validation is not used
for these synthetic builds; repository verification and query timings are real.

| Metric | 1x | 2x | 5x | 10x |
|---|---:|---:|---:|---:|
| Objects | 687 | 1,374 | 3,435 | 6,870 |
| Build seconds | 13.06 | 29.18 | 83.35 | 181.73 |
| Database bytes | 127,057,920 | 260,378,624 | 662,990,848 | 1,332,051,968 |
| `verify(quick)` median ms | 162.3 | 377.1 | 947.3 | 2,206.3 |
| SQLite library readiness ms | 19.1 | 44.5 | 213.5 | 818.1 |
| Genesis 6 lookup median ms (matches) | 2.20 (7) | 4.42 (14) | 10.91 (35) | 21.79 (70) |
| Projection median ms (items; bytes) | 212.7 (57; 521,640) | 253.3 (83; 768,568) | 352.5 (161; 1,509,351) | 596.2 (291; 2,743,986) |
| Research `scope=all` cold first ms | 463.8 | 705.7 | 1,648.4 | 3,235.1 |
| Research `scope=all` warm median ms | 141.2 | 154.9 | 170.2 | 200.4 |
| Research matching records | 6,448 | 10,872 | 24,144 | 46,264 |
| Research text query first / median ms | 313.2 / 184.6 | 489.3 / 201.9 | 723.4 / 226.3 | 1,175.5 / 256.2 |
| Research next page median ms | 155.5 | 158.3 | 176.3 | 224.2 |
| 4 concurrent projections wall ms | 1,186.9 | 1,323.4 | 1,893.3 | 2,798.9 |
| 4 concurrent research searches wall ms | 787.1 | 887.2 | 827.3 | 1,166.1 |
| Process peak RSS MB | 311.1 | 407.1 | 693.4 | 1,142.0 |

Scaling findings:

- CKL book-index queries scale linearly: lookup grows 2.0x/5.0x/9.9x against
  corpus size as matches grow 2x/5x/10x.
- CKL integrity verification grows about 13.6x at 10x (2.2 s), and readiness
  grows from 19 ms to 818 ms.
- Projection grows sub-linearly per item because fixed map/archaeology/naked
  work remains, but total projection time still reaches 596 ms at 10x with
  2.74 MB JSON responses.
- Warm Research Library latency is masked by fixed study-database reload cost
  (archaeology/maps) until catalogue filtering dominates at larger sizes. The
  cold catalogue build and first text search scale sharply: 3.24 s and 1.18 s
  at 10x.
- Memory grows with corpus size and caches: 311 MB at 1x to 1.14 GB at 10x.

## Concurrent requests and memory

`tools/ckp1/concurrency.py` starts one local `uvicorn` process and sends 16
requests per level. Sampling used `ps -o rss=` every 50-100 ms. Numbers below
are from the isolated run with no other benchmark running.

Server startup: 7.35 s; RSS after startup 89.36 MB; cold first Narrative
Explorer request 696.7 ms (RSS 120.45 MB); warm single Narrative Explorer
median 231.4 ms (RSS 190.69 MB after warm-up).

| Route | Concurrency | Median ms | p95 ms | Throughput rps | Wall s | Errors | RSS before/after (max during) MB |
|---|---:|---:|---:|---:|---:|---:|---|
| NE | 1 | 237.2 | 267.1 | 4.14 | 3.87 | 0 | 190.69 / 190.73 (190.73) |
| NE | 2 | 423.3 | 457.5 | 4.71 | 3.40 | 0 | 190.73 / 193.67 (193.67) |
| NE | 4 | 1,043.1 | 1,352.7 | 3.55 | 4.51 | 0 | 193.67 / 191.78 (204.94) |
| NE | 8 | 4,888.6 | 5,421.1 | 1.56 | 10.25 | 0 | 191.78 / 218.11 (228.12) |
| Research | 1 | 178.6 | 216.6 | 5.44 | 2.94 | 0 | 218.11 / 203.34 (218.12) |
| Research | 2 | 300.1 | 330.9 | 6.75 | 2.37 | 0 | 203.34 / 204.14 (204.14) |
| Research | 4 | 873.4 | 1,102.4 | 4.44 | 3.61 | 0 | 204.14 / 205.70 (205.70) |
| Research | 8 | 2,541.9 | 4,388.2 | 2.84 | 5.63 | 0 | 205.70 / 214.05 (214.05) |

Single-process throughput peaks at concurrency 2 and falls at 4 and 8. Median
latency grows to 4.4x at concurrency 4 and about 21x at concurrency 8 for
Narrative Explorer. This is consistent with CPU-bound Python work under the
Python global interpreter lock (the lock that serializes Python bytecode) and
repeated SQLite connection/query work. There were no failed requests. RSS
stayed around 190-228 MB for Narrative Explorer and 203-218 MB for Research
Library, with small peaks and later allocator/GC drops.

In-process memory peaks (`tools/ckp1/memory.py`; timings in that script are
inflated by tracemalloc and are not used for latency):

| Phase | Traced peak MB | RSS delta MB |
|---|---:|---:|
| Provider cold | 1.92 | +8.25 |
| Provider warm (100 calls) | 0.36 | +0.01 |
| Research cold catalogue | 60.13 | +115.89 |
| Research warm (10 calls) | 9.67 | +0.25 |
| Research text query (10 calls) | 20.15 | +7.83 |
| Projection Genesis 6 (10 calls) | 25.11 | +18.20 |
| 4 concurrent projections | 26.59 | +15.13 |
| 4 concurrent research searches | 27.89 | +9.78 |

The large Research cold delta is the cached canonical catalogue and record
structures. Warm requests add little retained memory, but allocate tens of MB
per batch while building response objects and temporary records.

## Browser rendering, Docker runtime, and Vercel preview

### Browser rendering

`tools/ckp1/browser.py` used Playwright headless Chromium with captured API
responses supplied through a mocked `fetch`. It does not include network or
server time.

| Measurement | Median ms | p95 ms | Min/Max ms |
|---|---:|---:|---:|
| Research Library initial 20-record render | 32.25 | 42.10 | 31.70 / 42.10 |
| Research Library filter refresh (20 records) | 32.30 | 33.10 | 27.50 / 33.10 |
| Research Library next-page refresh | 32.30 | 32.90 | 31.70 / 32.90 |
| Narrative Explorer overview render (57 items) | 0.30 | 8.60 | 0.20 / 8.60 |

The Research Library samples wait for two `requestAnimationFrame` ticks, so
about 32 ms is the frame-wait floor; the component completes rendering within
that window. The Narrative Explorer render produced 77 DOM nodes from a
523,077-byte projection without an animation-frame wait.

### Docker runtime

Docker 28.3.2 on the same host. The existing local image
`biblical-hermeneutics-framework-bhf-web:latest` (ID `700d466716e3`) was built
25 Dec 2026 and reports version 0.2.0. It predates the current branch commit,
which limits direct comparison.

| Run | Startup to `/api/health` | Cold first NE | Warm NE median / p95 | Research warm median / p95 | Bytes / RSS |
|---|---:|---:|---:|---:|---|
| Existing image, native entrypoint | 3.877 s | 916.1 ms | 157.4 / 174.8 ms | 108.9 / 131.8 ms | NE 253,531 B (differs from current 523,077 B); RSS 89.8 → 248.1 → 308.6 MB |
| Existing image + current worktree mounted read-only, current prepared DBs | 4.714 s | 2,780.3 ms | 335.9 / 353.8 ms | 274.4 / 294.6 ms | Bytes match local (523,077 / 22,759); RSS 69.3 → 108.5 → 167.2 MB |

The first run is an indicative prebuilt-runtime measurement only because its
projection payload is smaller than the current branch. The second run runs the
current code and corpus inside the existing image environment through a
read-only bind mount; it matches local payload bytes but is slower because
every CKL provider identity check stats 729 JSON files across the container
mount and filesystem access is slower than the host SSD.

### Protected Vercel preview

The draft PR comment listed preview URL
`https://biblical-hermeneutics-framework-git-bf230b-mcscwizzys-projects.vercel.app`.
Both `/` and `/api/narrative-explorer/v1/passages/Genesis/6` returned HTTP 302
redirects to `https://vercel.com/sso-api` with "Protected by Vercel
Authentication" (0.278 s and 0.181 s for the redirect responses). No
authenticated Vercel CLI or token was available in the workspace, so preview
application latency could not be measured. This is recorded as blocked, not as
an application performance result.

## Bottleneck ranking by measured impact

1. **Study-database archaeology and maps catalogue reloads plus N+1 reads.**
   Warm Narrative Explorer spends 94 ms in archaeology and 44-103 ms in maps;
   warm Research Library spends about 100 ms in archaeology and 25-47 ms in
   maps. One NE request opened 161 study connections, executed 483 study
   statements, and returned 10,913 rows to Python. This is the largest warm
   cost and the main concurrency amplifier.
2. **Narrative Explorer projection building.** 68-180 ms per request and 291
   items at 10x (596 ms). It is CPU-bound and produces 0.5-2.7 MB JSON
   responses. It is the second-largest warm cost and the main reason latency
   grows with passage content.
3. **Per-request CKL provider identity verification.** 11.3 ms on every
   request from a 729-file stat walk; 316-334 ms cold provider initialization
   with 107 ms content hashing and 157 ms quick integrity verification. In a
   bind-mounted container the cold path reached 2.78 s, showing filesystem
   sensitivity.
4. **Research Library full-catalogue work.** Cold canonical catalogue build
   216 ms (496 ms first service call), full 6,448-record filtering on every
   request, first text-search cache 107 ms, and 3.24 s cold catalogue time at
   10x. Pagination does not reduce work by offset.
5. **CKL Scripture retrieval SQL shape.** 0.5-2.6 ms warm, but reads 73-871
   book-wide union rows and uses three temp B-trees; grows to 21.8 ms at 10x.
   Lower absolute impact than items 1-4, but it is the scope of CKP2 and
   affects larger corpora.
6. **Cold verification and readiness cost.** Quick integrity verification is
   158 ms at 1x and 2.2 s at 10x; SQLite library readiness 19 ms to 818 ms.
   Mostly a startup/logarithmic-scale concern; should remain fail-closed.
7. **Single-process concurrency degradation.** Median NE latency rises 4.4x at
   concurrency 4 and ~21x at 8; throughput drops after 2 concurrent requests.
   This is a consequence of CPU-bound Python work plus repeated per-request
   database queries, not a separate cache bug.
8. **Serialization, validation, and browser painting.** 2-5 ms JSON render,
   0.3-1.1 ms validation, 0.3 ms Narrative Explorer overview render, and
   32 ms Research Library fixture render including two animation frames. These
   are small compared with backend and projection work.

## Recommendations and measurable acceptance criteria for CKP2-CKP5

These are recommendations only. CKP2 has not been started.

### CKP2 - Indexed CKL overlap filtering and bounded SQL

Change the Scripture retrieval query so index filtering uses the parsed
book/chapter/verse range instead of reading every reference for the book and
sorting each union branch. Preserve exact overlap semantics, scoring, match
fields, ordering, and coverage.

Acceptance criteria:

- Ordered object IDs, scores, matched terms/fields, and coverage are identical
  to the current implementation for all 12 baseline passages, chapter queries,
  verse/range queries, cross-chapter ranges, empty results, book aliases, and
  both SQLite and JSON repositories.
- Genesis 6 union rows read fall from 871 to at most the number of spans
  overlapping the query range (target at least 80% fewer candidate rows);
  Acts 2 falls from 837 with the same rule.
- Query plan uses the broadened range index without reading all rows for the
  book and without the three temp B-tree sorts (or documents any unavoidable
  final ordering).
- Uncapped Genesis 6 lookup p50/p95 is at most 1 ms at 1x (from 2.16 ms) and
  at most 5 ms at 10x (from 21.79 ms); query count remains 1 for repeated
  lookups.
- CKL integrity checks, provider staleness/corruption tests, and JSON/SQLite
  equivalence tests pass unchanged.

### CKP3 - Provider acquisition and source verification fast path

Remove the repeated full source-inventory walk from warm provider calls while
keeping cold verification and change detection fail-closed. A fast identity
check can combine cheap directory, manifest, and database file metadata with
periodic/full verification, provided it still detects replaced databases,
changed manifests, stale JSON, and concurrent first access.

Acceptance criteria:

- Warm `get_library()` p95 is at most 1 ms (from 11.3 ms) and a 100-call run
  still shows 1 content-signature computation and 1 integrity verification.
- Cold provider initialization remains within 300 ms at 1x (current
  316-334 ms) and drops the duplicated source identity walk; cold initialize
  and warm cache hit both leave the verification metrics correct.
- Bind-mounted/container cold initialization improves from 2.78 s to at most
  1.5 s while still hashing and verifying the packaged sources.
- Existing corruption, stale manifest, replaced database, missing index,
  JSON fallback, and concurrent single-flight provider tests all pass.
- Vercel identity metadata requirements remain fail-closed.

### CKP4 - Study-database query consolidation, Explorer services, and projection

Instrument domain services and projection independently, then remove the N+1
study-database reads and repeated catalogue reloads. Batch archaeology items,
links, media, sites, place references, routes, and source lookups per request.
Cache immutable source snapshots keyed by the study database file signature and
schema version, and cache canonical catalogue/projection inputs by CKL library
identity and study-database signature.

Acceptance criteria:

- One Narrative Explorer request and one Research Library request open at most
  10 study-database connections (from 161-163), execute at most 30 SQL
  statements (from 485-489), and return at most 2,000 rows to Python (from
  9,465-10,913) for the baseline corpus.
- Archaeology lookup median is at most 15 ms (from 96-139 ms); maps lookup
  median is at most 15 ms (from 42-103 ms); per-request provider overhead is
  excluded per CKP3.
- Narrative Explorer warm p95 is at most 75 ms for Genesis 6 (from ~230 ms)
  and at most 120 ms for Acts 2 (from ~406 ms). Projection building median is
  at most 35 ms for Genesis 6 (from 68 ms) and at most 90 ms for Acts 2 (from
  180 ms).
- Research Library warm p95 is at most 75 ms for `scope=all` (from ~190-207 ms);
  `scope=passage` p95 is at most 120 ms (from ~233-239 ms).
- Response payloads (bytes, ordering, facets, source statuses, identities)
  remain identical for the full route matrix. Cache invalidation tests cover
  changed study database, replaced database file, changed CKL source, schema
  migration, and concurrent first access; private-data boundaries remain intact.
- Memory stays bounded after warm-up: RSS at most 250 MB at 1x after warm
  research and projections, with no unbounded growth across repeated requests.

### CKP5 - Filtering, pagination, text search, and browser painting at scale

Index searchable record text, references, subjects, sources, evidence
classifications, and facets when building the Research Library catalogue.
Evaluate filters against the index and fetch only the requested page rather
than gathering, deduplicating, filtering, faceting, and sorting all records on
every request. Keep cursor semantics and page membership exact across corpus
sizes.

Acceptance criteria:

- Page membership, ordering, cursor behavior, facets, completeness, and source
  statuses are identical to current behavior for all Research Library filters,
  text queries, references, selected verses, collection scopes, and offsets.
- Cold first `scope=all` request is at most 500 ms at 1x (from 496 ms) and at
  most 1.5 s at 10x (from 3.24 s). Warm text query p95 is at most 100 ms at 1x
  (from ~213-220 ms) and at most 250 ms at 10x.
- Deep pagination work is independent of offset: offset 6,000 vs offset 10
  median latency difference is within 20%, with equal page correctness.
- Warm `scope=all` p95 stays at most 75 ms at 1x and at most 250 ms at 10x
  (current warm 10x median is 200 ms only because fixed study work masks
  filtering; the implementation must not regress this bound).
- Browser fixture timing remains at most 50 ms p95 for initial 20-record
  render, filter refresh, and next-page refresh in headless Chromium; Narrative
  Explorer overview render remains at most 20 ms p95 (currently ~0.3 ms median,
  8.6 ms p95).
- Offline/PWA availability, private editorial boundaries, and 1x-10x response
  equivalence tests pass. Process peak RSS at 10x stays at or below 1.5 GB
  (currently 1.14 GB).

## Limitations and blocked measurements

- All benchmarks ran on one Apple Silicon macOS host with a local SSD. Values
  include normal machine variance; small p95 samples come from 5-12 samples in
  some component tests. Compare like-for-like rather than mixing host loads.
- TestClient ASGI timings are in-process; the concurrency section uses a real
  `uvicorn` process. Neither includes TLS, a reverse proxy, CDN, or production
  network latency.
- Bytes differ slightly between component `json.dumps` and route `JSONResponse`
  counters in some logs; route response bytes from `matrix.py` are quoted in
  the report where byte size matters.
- SQLite's Python API does not expose exact rows-examined counts. The report
  provides rows returned to Python, table sizes, and `EXPLAIN QUERY PLAN`
  scans/indexes instead.
- Synthetic scaling replicates current objects with new IDs. It does not model
  a new distribution of books, claims, evidence, or study-database catalogues.
  Synthetic databases use placeholder fingerprint metadata and are not passed
  through the production provider's freshness check.
- Research Library timings include in-process caches; cold catalogue and first
  text-search costs are reported separately. Cross-process/worker sharing was
  not measured.
- Browser rendering used captured fixtures with mocked `fetch` in headless
  Chromium. It excludes server/network time and Safari/WebKit/PWA painting;
  Research Library numbers include a two-frame animation wait floor.
- Docker measurements used the existing local image built Dec 25 (older
  payload: 253,531 bytes for NE Genesis 6) or that image with the current
  worktree mounted read-only. The production Dockerfile, with pinned lexical
  and commentary seed builds, was not rebuilt for this task; the mounted run
  also adds bind-mount filesystem overhead.
- The protected Vercel preview returned 302 to Vercel SSO for both page and
  API requests. No authenticated token/CLI was available, so deployment
  latency is blocked and not reported.
- No scholarly data, production architecture, CKP2 implementation, or PR
  merge/promotion was performed. PR #141 remains a draft.

## Regression and integrity checks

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
  tests/test_map_tools.py
```

Results:

- `tools/validate.py framework/`: 94 modules valid, exit 0.
- `verify-db` against the disposable current-corpus index: verified, exit 0
  (687 objects, 2,329 claims, 5,348 sources, 1,408 evidence items, schema 4,
  retrieval index version 3, 127,057,920 bytes).
- Targeted pytest set: 297 passed, 1 skipped, 1 deprecation warning in 44.71 s.
  The skip is an existing skipped case in the selected suite; no failures.
- These tests cover CKL provider verification and lifecycle, Vercel index
  checks, provider consumers, scope semantics, unified research equivalence and
  performance, Narrative Explorer API/projection/passages/map matching,
  research discovery/discovery coverage/trails, archaeology services/resolver/
  data integrity, and map tools/KML.
