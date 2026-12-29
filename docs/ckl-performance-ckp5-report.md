# CKL Performance Phase CKP5 report — storage efficiency, Scripture scalability, deployment readiness, and production acceptance

CKP5 completes the performance sequence on `feature/ckl-performance-scalability`
in the existing `../plaisio-ckl-performance` worktree with PR #141, now marked
ready for review after the final CKP1–CKP5 acceptance checkpoint. It
optimizes CKL SQLite storage, moves Scripture overlap filtering into indexed SQL,
repeats 1x/2x/5x/10x scalability and memory measurements, adds an isolated
synthetic podcast-observation growth scenario, and performs fresh production
Docker and Vercel packaging acceptance. It preserves the CKP2 study-database
gains, CKP3 projection/provider gains, CKP4 Research Library gains, exact
responses, strict provider verification, bounded caches, private study
isolation, offline/PWA behavior, provenance, and publication boundaries.

No CKL JSON, scholarly content, curation record, passage bridge record,
`framework.commentary` module, retired `/api/bhf-commentary` HTTP 410 route,
release gate, or production deployment configuration was changed. No new
infrastructure dependency was introduced. Runtime databases remain under
ignored `.bhf-data/`; preserved benchmark logs and raw JSON evidence live under
ignored `.bhf-benchmark-evidence/`, outside the release path-sanitization scan
scope; synthetic records exist only in memory or disposable database files.
PR #141 is marked ready for review after the final CKP1–CKP5 acceptance
checkpoint and is not merged or promoted to `master`.

All measurements below use the same Apple Silicon host (arm64, 8 logical CPUs,
16 GiB RAM, macOS Darwin 27.2.0, Python 3.12.14 virtual environment, local SSD)
and the same study database copy (`.bhf-data/ckp2-data/study.sqlite`). Raw logs
are in `.bhf-benchmark-evidence/ckp5-results/`; earlier phase logs remain under
`.bhf-benchmark-evidence/ckp{1,2,3,4}-results/`. The pre-CKP5 baseline is the CKP4 tree at
commit `ae2e6cae` and database `.bhf-data/ckp1-ckl.sqlite` (127,057,920 bytes).

## Short answer

| CKP5 acceptance item | Baseline / reference | CKP5 result | Status |
|---|---|---:|---|
| CKL SQLite storage footprint | 127,057,920 bytes (121.17 MiB), 84.859% page fill, 139 freelist pages, 70 indexes | 65,003,520 bytes (61.99 MiB), 92.788% page fill, 0 freelist pages, 61 indexes | Met: −62,054,400 bytes (−48.84%) |
| Remove evidence-backed duplicate index/keyword structures | `canonical_keywords` rowid table + autoindex, `idx_keywords_term`, `idx_keywords_term_type`, and six redundant lookup indexes | Removed 9 structures totaling 59,338,752 bytes; preserved all logical rows and retrieval | Met |
| Preserve every canonical object, claim, source, evidence, citation, relationship, collection | 687 objects / 2,329 claims / 5,348 sources / 1,408 evidence items | All 30 tables logically identical to baseline; fingerprint unchanged | Met |
| Indexed Scripture overlap candidate reduction (target ≥80% where applicable) | Genesis 6: 871 rows; Genesis 1: 871; Genesis 1:1: 871; Acts 2: 837; Exodus 3: 333; John 10: 293; Obadiah 1:19: 73 | Genesis 6: 26 (−97.0%); Genesis 1: 34 (−96.1%); Genesis 1:1: 24 (−97.2%); Acts 2: 67 (−92.0%); Exodus 3: 33 (−90.1%); John 10: 4 (−98.6%); Obadiah 1:19: 20 (−72.6%, small book) | Met; small-book exception documented |
| Exact Scripture overlap semantics | Whole-book, chapter-wide, verse ranges, cross-chapter, claims, evidence, aliases, ranking, deterministic ordering | 128 direct old-vs-new retrieval cases and 713 Research Library queries exact; all measured references `exact_match: true` | Met |
| Scripture lookup latency 1x and 10x vs CKP1 | CKP1 Genesis 6: 2.20 ms at 1x, 21.79 ms at 10x | CKP5 Genesis 6: 0.219 ms median at 1x; 1.32 ms median at 10x; 97.01% fewer candidates at both scales | Met |
| 10x synthetic CKL database and build | 1,270.44 MiB, 171.979 s build, 2,206.3 ms quick verify | 651.35 MiB, 85.336 s build, 1,754.469 ms quick verify | Improved |
| 10x runtime memory separated from database build | CKP1 combined peak 1,142.0 MB; CKP4 peak 583.52 MB including build | Runtime peak 525.23 MB; separate database-build peak 186.81 MB | Improved and separated |
| 10x Research Library targets | CKP4 target: warm text p95 ≤150 ms, cold catalogue ≤1.5 s | Warm text 49.553 ms median / 50.001 ms p95; cold catalogue 1,067.381 ms; deep pagination 0.259 ms median | Met |
| 10x Narrative Explorer projection | CKP1 596.2 ms median, 291 items, 2.74 MB | 155.534 ms median / 262.571 ms p95, 291 items, 2,743,986 bytes | Improved; no scale target regression |
| Synthetic podcast growth (610 → 6,100 observations) | Isolated in-memory replication, CKL fixed at 1x | Warm text 5.857 → 15.177 ms; warm podcast filter 0.104 → 0.305 ms; peak RSS 113.73 → 175.66 MB; zero errors | Bounded |
| Fresh production Docker acceptance | Current branch image build | Build succeeded; CKL verified at 65,003,520 bytes; 14/14 production security checks passed; startup 6.473 s; warm NE p95 72.915 ms; warm Research p95 5.713 ms; offline endpoints 200 | Met |
| Response equivalence | 713 Research Library queries; 46 routes / 15 adapters | 713/713 exact; 46 routes / 15 adapters exact; CKP2/CKP3 paths preserved | Met |
| Authenticated Vercel preview measurement | CKP1 recorded protected preview redirect and no CLI/token | No `vercel` CLI or usable personal token at final checkpoint; project link exists only in the main checkout and its local OIDC token is expired; preview returns HTTP 302 to Vercel SSO; deployment reports Ready | Blocked / documented, not measured |

## Reproducing the measurements

Use the existing CKP1/CKP2 benchmark data and study database copy, or prepare
equivalent ignored files. The optimized CKP5 database used for serving and
verification is `.bhf-data/ckp5-ckl.sqlite`; the pre-CKP5 database remains
`.bhf-data/ckp1-ckl.sqlite` for comparison.

```bash
export PYTHONPATH="$PWD"
export BHF_DATA_DIR="$PWD/.bhf-data/ckp2-data"
export BHF_STUDY_DB_PATH="$PWD/.bhf-data/ckp2-data/study.sqlite"
export BHF_CKL_BACKEND=sqlite
export BHF_CKL_DATABASE_PATH="$PWD/.bhf-data/ckp5-ckl.sqlite"
export BHF_CKL_STALE_DATABASE_POLICY=error

# Build and verify the optimized serving database.
.venv/bin/python -m framework.canonical_library prepare-db \
  --output .bhf-data/ckp5-ckl.sqlite
.venv/bin/python -m framework.canonical_library verify-db \
  --database .bhf-data/ckp5-ckl.sqlite

# Database storage audit and baseline logical comparison.
.venv/bin/python tools/ckp5/storage.py \
  --database .bhf-data/ckp1-ckl.sqlite \
  --compare-database .bhf-data/ckp5-ckl.sqlite \
  > .bhf-benchmark-evidence/ckp5-results/storage-compare.log

# Scripture candidate rows, EXPLAIN QUERY PLAN, latency, and exactness.
.venv/bin/python tools/ckp5/scripture.py \
  --database .bhf-data/ckp5-ckl.sqlite \
  --factor 1 \
  --json-output .bhf-benchmark-evidence/ckp5-results/optimized-scripture.json
# Without --database, --factor 10 builds a disposable synthetic 10x database.
.venv/bin/python tools/ckp5/scripture.py \
  --factor 10 \
  --json-output .bhf-benchmark-evidence/ckp5-results/scripture-10x.json

# 1x/2x/5x/10x scaling; database build runs in a child process.
for factor in 1 2 5 10; do
  .venv/bin/python tools/ckp5/scale.py "$factor" \
    --study-db "$PWD/.bhf-data/ckp2-data/study.sqlite" \
    --json-output ".bhf-benchmark-evidence/ckp5-results/scale-$factor.json"
done

# Isolated synthetic podcast observation growth (in memory only).
for factor in 1 2 5 10; do
  .venv/bin/python tools/ckp5/podcast_scale.py "$factor" \
    --ckl-db "$PWD/.bhf-data/ckp5-ckl.sqlite" \
    --study-db "$PWD/.bhf-data/ckp2-data/study.sqlite" \
    --json-output ".bhf-benchmark-evidence/ckp5-results/podcast-$factor.json"
done

# Response equivalence.
.venv/bin/python tools/ckp4/equivalence.py \
  --output .bhf-benchmark-evidence/ckp5-results/current-equivalence.json
.venv/bin/python tools/ckp4/equivalence.py \
  --baseline .bhf-benchmark-evidence/ckp5-results/baseline-equivalence.json \
  --compare .bhf-benchmark-evidence/ckp5-results/current-equivalence.json
.venv/bin/python tools/ckp2/equivalence.py \
  --output .bhf-benchmark-evidence/ckp5-results/current-routes.json
.venv/bin/python tools/ckp2/equivalence.py \
  --baseline .bhf-benchmark-evidence/ckp5-results/baseline-routes.json \
  --compare .bhf-benchmark-evidence/ckp5-results/current-routes.json

# Local Vercel packaging audit.
.venv/bin/python tools/ckp5/vercel_package.py \
  --json-output .bhf-benchmark-evidence/ckp5-results/vercel-package.json

# Production Docker build and acceptance.
docker build --progress=plain -t plaisio-ckp5-acceptance:local .
docker run --detach --name plaisio-ckp5-production-acceptance \
  --publish 127.0.0.1:18080:8080 \
  --security-opt no-new-privileges:true \
  --env BHF_ENVIRONMENT=production \
  --env BHF_RUNTIME_MODE=web \
  --env BHF_BACKEND_MODE=same-origin \
  --env BHF_DATA_DIR=/app/.bhf-data \
  --env BHF_STUDY_DB_PATH=/app/.bhf-data/study.sqlite \
  --env BHF_LEXICAL_DATABASE_PATH=/app/.bhf-data/lexicon.sqlite \
  --env BHF_COMMENTARY_DB_PATH=/app/.bhf-data/commentary.sqlite \
  --env BHF_MEMORY_ENABLED=false --env BHF_CESIUM_ION_TOKEN= \
  plaisio-ckp5-acceptance:local
.venv/bin/python tools/ckp5/docker_acceptance.py \
  --base-url http://127.0.0.1:18080 \
  --container plaisio-ckp5-production-acceptance \
  --image plaisio-ckp5-acceptance:local \
  --json-output .bhf-benchmark-evidence/ckp5-results/docker-acceptance.json
.venv/bin/python scripts/verify_production_docker.py \
  --base-url http://127.0.0.1:18080 \
  --container plaisio-ckp5-production-acceptance \
  --junitxml .bhf-benchmark-evidence/ckp5-results/production-docker/junit.xml
```

## Consolidated CKP1–CKP5 before-and-after measurements

Values are from the phase reports and saved logs on this host. Where a phase
used a different measurement harness or corpus, the table names the metric so
it is not read as a single-harness comparison.

| Measure | CKP1 baseline | CKP2 | CKP3 | CKP4 | CKP5 final |
|---|---:|---:|---:|---:|---:|
| CKL SQLite size at 1x | 121.17 MiB (127,057,920 B) | unchanged | unchanged | unchanged | **61.99 MiB (65,003,520 B)** |
| CKL SQLite build at 1x | 13.06 s synthetic / 17.55 s standalone | unchanged | unchanged | unchanged | **7.045 s** |
| CKL quick verification at 1x | 162.3 ms | unchanged | unchanged | unchanged | **158.786 ms** |
| SQLite page fill / freelist at 1x | 84.859% / 139 pages | unchanged | unchanged | unchanged | **92.788% / 0 pages** |
| Warm Narrative Explorer Genesis 6 route med / p95 | 229.31 ms / — | 99.97 / 118.16 ms | 46.22 / 67.60 ms | preserved | **43.979 / 62.099 ms local; 46.27 / 72.915 ms production Docker** |
| Warm Narrative Explorer Acts 2 route med / p95 | 403.41 ms / — | 212.46 / 236.43 ms | 89.59 / 116.29 ms | preserved | **87.920 / 114.325 ms current corpus** |
| Warm Research Library unfiltered med / p95 | 189.0 / 226.8 ms | 41.34 / 58.40 ms | 31.237 / 45.135 ms | 2.333 / 2.465 ms | **2.336 / 6.009 ms current corpus (one outlier); 0.206 / 0.436 ms scale 1x; 0.277 / 0.297 ms 10x** |
| Warm Research Library text `covenant` med / p95 | 213.0 / 220.3 ms | 73.54 / 88.45 ms | 63.853 / 78.054 ms | 8.581 / 8.825 ms | **8.461 / 8.629 ms current corpus; 6.132 / 6.388 ms scale 1x; 49.553 / 50.001 ms 10x** |
| Warm Research Library reference med / p95 | 179.2 / 190.7 ms | 39.38 / 55.45 ms | 31.028 / 46.820 ms | 2.366 / 2.548 ms | **2.421 / 2.447 ms current corpus; 0.307 / 0.443 ms scale 1x; 0.478 / 0.501 ms 10x** |
| CKL 10x SQLite size | 1,270.44 MiB | — | — | 1,270.44 MiB | **651.35 MiB (682,987,520 B)** |
| CKL 10x build | 181.73 s | — | — | 171.979 s | **85.336 s** |
| CKL 10x quick verification | 2,206.3 ms | — | — | — | **1,754.469 ms** |
| CKL 10x library readiness | 818.1 ms | — | — | — | **807.085 ms** |
| Research 10x cold catalogue initialization | 3,235.1 ms | — | — | 1,165.303 ms | **1,067.381 ms** |
| Research 10x warm text p95 | 256.2 ms median | — | — | 55.667 ms p95 | **50.001 ms p95** |
| Narrative Explorer 10x projection median | 596.2 ms | — | — | preserved | **155.534 ms** (291 items, 2,743,986 B) |
| 10x process peak RSS | 1,142.0 MB combined | — | — | 583.52 MB combined | **525.23 MB runtime + 186.81 MB separate build** |
| Fresh production Docker warm NE / Research p95 | existing image 174.8 / 131.8 ms (older payload) | — | — | — | **72.915 / 5.713 ms** (current payload) |
| Responses exact against baseline | 46 routes / 15 adapters | 46 / 15 | 46 / 15 | 713 queries + 46 / 15 | **713 / 713 + 46 routes / 15 adapters** |

CKP2 preserved study-database access improvements: Genesis 6 and Acts 2 each
use 1 study-database connection and 10 study SQL statements (down from 161/245
connections and 483/735 statements), with archaeology 4.32 ms and maps 4.64 ms
medians. CKP3 preserved projection construction reductions (Genesis 6 68.70 →
26.07 ms; Acts 2 176.00 → 62.37 ms), the immutable-deployment provider fast
path (0.097 ms p95), and bounded local strict provider checks (2.354 ms p95).
CKP4 preserved the dataset-versioned Research Library index, lazy text,
reference, and filter layers, deep-pagination speed, and preview/private-study
isolation. CKP5 changed storage layout and Scripture SQL only; it did not
remove or bypass any of those gains.

## Database storage analysis

`tools/ckp5/storage.py` audits SQLite with `dbstat`, `PRAGMA page_count`,
`page_size`, `freelist_count`, `auto_vacuum`, `journal_mode`, index inventory,
row counts, table payloads, and the FTS5 tables.

| Measurement | Pre-CKP5 database | Optimized CKP5 database | Change |
|---|---:|---:|---:|
| File size | 127,057,920 B (121.17 MiB) | 65,003,520 B (61.99 MiB) | −62,054,400 B (−48.84%) |
| Allocated pages | 31,020 | 15,870 | −15,150 |
| `dbstat` payload bytes | 107,336,829 | 60,315,697 | −47,021,132 |
| `dbstat` unused page bytes | 10,923,012 | 2,439,999 | −8,483,013 |
| Page utilization | 84.859% | 92.788% | +7.929 points |
| Freelist pages / bytes | 139 / 569,344 | 0 / 0 | removed |
| Indexes + autoindexes | 70 | 61 | −9 |
| FTS5 total bytes | 6,733,824 (5.3%) | 6,733,824 (10.36%) | unchanged bytes |
| Canonical objects / claims / sources / evidence | 687 / 2,329 / 5,348 / 1,408 | identical | unchanged |
| Logical table comparison | — | all 30 tables identical | exact |

Baseline storage was dominated by `canonical_keywords` and its duplicate
access structures for 471,581 keyword rows:

| Structure | Pre-CKP5 bytes | CKP5 decision |
|---|---:|---|
| `canonical_keywords` table | 28,758,016 | Retained; changed to `WITHOUT ROWID` to remove rowid/autoindex duplication |
| `sqlite_autoindex_canonical_keywords_1` | 32,595,968 | Removed by `WITHOUT ROWID` |
| `idx_keywords_term_type` | 16,932,864 | Removed; primary-key term/type prefix and `idx_keywords_object_term` cover retrieval plans |
| `idx_keywords_term` | 8,466,432 | Removed; redundant leading-term index |
| `idx_claim_sources_claim` | 655,360 | Removed; existing `(object_id, claim_id)` primary key is the same leading order |
| `idx_sources_object` | 167,936 | Removed; primary key already leads with `object_id` |
| `idx_relationships_source` | 159,744 | Removed; primary-key/relationship lookup already covers source identity |
| `idx_aliases_normalized_alias` | 126,976 | Removed; existing alias lookup/primary index covers normalized alias |
| `idx_claims_object` | 126,976 | Removed; claim primary key `(object_id, claim_id)` leads with object |
| `idx_scripture_book` | 106,496 | Removed; existing range indexes lead with `book` and range columns |
| **Total removed/eliminated structures** | **59,338,752** | — |

After removing the redundant indexes and rowid table, `dbstat` reports:

| CKP5 object | Bytes | Share of file | Page fill |
|---|---:|---:|---:|
| `canonical_keywords` (`WITHOUT ROWID`) | 27,299,840 | 42.00% | 93.398% |
| `canonical_objects` | 15,126,528 | 23.27% | 96.185% |
| `canonical_fts_content` | 4,595,712 | 7.07% | 89.617% |
| `canonical_evidence_items` | 2,301,952 | 3.54% | 81.97% |
| `canonical_fts_data` | 2,097,152 | 3.23% | 97.869% |
| `canonical_sources` | 1,155,072 | 1.78% | 92.59% |
| `canonical_claims` | 999,424 | 1.54% | 92.39% |
| `canonical_claim_sources` | 823,296 | 1.27% | 92.28% |
| `canonical_scripture_references` | 770,048 | 1.19% | 92.76% |

`_write_database` now ends with `VACUUM` after setting DELETE journal mode, so
the generated file has no freelist pages and compact page fill instead of
leaving the space freed by the removed indexes. Schema version `4` and
retrieval index version `3` are unchanged; existing readers, manifests,
fingerprints, indexes, and compatibility checks continue to work. The logical
comparison tool confirms every table (30 tables, including all canonical
objects, claims, sources, evidence, citations, relationships, aliases,
keywords, scripture references, temporal scopes, and FTS structures) is
identical to the pre-CKP5 database; the inventory fingerprint remains
`49a56467d3b935478be6dd585a48145726f3e0fd1051ec10f6f7a49b28438264`.

### FTS5 evaluation and deliberate retention

FTS5 is 5.3% of the baseline database and 10.36% of the optimized file, but its
absolute size is only 6,733,824 bytes. The existing FTS5 tables
(`canonical_fts`, `canonical_fts_content`, `canonical_fts_data`,
`canonical_fts_idx`, `canonical_fts_docsize`, `canonical_fts_config`) support
exact prefix/ranking behavior used by keyword retrieval. Reworking this to a
contentless FTS5 table would lose `object_id` for unindexed joins and would
require a schema/retrieval-version migration and re-verification for a gain of
about 4.6 MB. That redesign was not justified by the evidence and was not
implemented; the FTS5 structures remain intact and their query plans are
recorded in the storage audit.

## Scripture retrieval optimization

Before CKP5, `retrieve_by_scripture_reference` and keyword-based Scripture
retrieval fetched every Scripture reference row for the affected book across
the canonical, evidence, and claim reference tables, then applied Python
overlap checks. `tools/ckp5/scripture.py` captures `EXPLAIN QUERY PLAN`, SQL
candidate rows, exactness against an independent brute-force scan, and warm
latency.

`framework/canonical_library/sqlite_repository.py` now uses
`_scripture_overlap_query` to push the exact overlap predicate into SQL. Each
reference table gets separate indexed branches: whole-book rows
(`start_chapter IS NULL`) and bounded chapter/verse bounds derived with
`_range_bounds`. Existing `(book, start_chapter, start_verse)` range indexes
filter the candidates, while the Python overlap check remains as a defense so
whole-book, chapter-wide, verse-range, cross-chapter, claim, evidence, alias,
ranking, and deterministic-order semantics are unchanged. The same overlap
filter is applied to the keyword retrieval Scripture candidate query.

Measured candidate rows and latency on the optimized 1x database:

| Reference | Legacy book rows | CKP5 SQL candidates | Candidate reduction | Legacy median / p95 ms | CKP5 median / p95 ms | Matches | Exact |
|---|---:|---:|---:|---:|---:|---:|---|
| Genesis 6 | 871 | 26 | 97.01% | 2.203 / 2.332 | 0.219 / 0.231 | 7 | yes |
| Genesis 1 | 871 | 34 | 96.10% | 2.223 / 2.242 | 0.264 / 0.301 | 21 | yes |
| Genesis 1:1 | 871 | 24 | 97.24% | 2.211 / 2.313 | 0.213 / 0.235 | 13 | yes |
| Genesis 6:1-22 | 871 | 26 | 97.01% | 2.192 / 2.280 | 0.226 / 0.259 | 7 | yes |
| Acts 2 | 837 | 67 | 92.00% | 2.296 / 2.407 | 0.438 / 0.470 | 48 | yes |
| Exodus 3 | 333 | 33 | 90.09% | 0.980 / 1.016 | 0.273 / 0.277 | 28 | yes |
| John 10 | 293 | 4 | 98.63% | 0.791 / 0.835 | 0.140 / 0.151 | 1 | yes |
| John 10:30-38 | 293 | 2 | 99.32% | 0.806 / 0.832 | 0.130 / 0.133 | 1 | yes |
| Obadiah 1:19 | 73 | 20 | 72.56% | 0.310 / 0.318 | 0.186 / 0.209 | 2 | yes |

The ≥80% candidate-row target is met for every tested Genesis, Acts, Exodus,
and John reference, and is 72.56% for Obadiah 1:19 because that is a tiny
73-row book where 20 rows already represent the matching chapter/verse
neighborhood. There is no attempt to distort semantics to hit a percentage on
a small book. `EXPLAIN QUERY PLAN` shows index ranges such as
`SEARCH canonical_scripture_references USING INDEX idx_scripture_range (book=?
AND start_chapter=?)` and bounded `start_chapter>? AND start_chapter<?`
branches, with the legacy plan using only `(book=?)`.

The explicit 10x synthetic comparison (`tools/ckp5/scripture.py --factor 10`,
without `--database`) built a disposable 6,870-object, 682,987,520-byte
database in 97.302 s and reproduced the same candidate reductions with
exactness on all ten references: Genesis 6 8,710 → 260 rows (−97.01%, 70
matches); Genesis 1 8,710 → 340 (−96.10%); Genesis 1:1 8,710 → 240 (−97.24%);
Acts 2 8,370 → 670 (−92.00%, 480 matches); Exodus 3 3,330 → 330 (−90.09%);
John 10 2,930 → 40 (−98.63%); John 10:30-38 2,930 → 20 (−99.32%); Obadiah
1:19 730 → 200 (−72.60%). Every measured reference had `exact_match: true`.
Genesis 6 latency in that tool was **1.341 ms median / 1.469 ms p95 for 70
matches**; in the 10x scale run it was **1.320 ms median / 1.477 ms p95**,
versus CKP1's **21.79 ms median** (about 16.5x lower latency at 10x), with 70
matches preserved. At 1x the CKP5 mixed scale run measured 0.228 ms median /
0.279 ms p95 versus CKP1 2.20 ms. The 10x tool requests `limit=sys.maxsize`
and materializes every match, so its large synthetic result sets (for example
Acts 2 with 480 matches and Exodus 3 with 280 matches) have higher absolute
times than bounded service lookups; the candidate-row and exactness results
are unchanged. Direct old-vs-new retrieval comparison across 128 reference,
keyword, and hybrid cases had **0 differences**; the 713-query Research Library
and 46-route/15-adapter suites also match exactly.

## Scalability and memory measurements (1x, 2x, 5x, 10x)

`tools/ckp5/scale.py` replicates canonical objects with new IDs through the
production `_write_database` path for disposable synthetic databases. Database
construction runs in a child process, so its peak RSS is reported separately
from the runtime service process. The study database and Naked Bible public
dataset remain at real size in this scenario. Each synthetic database is
verified, opened by the shared provider, and exercised for cold startup, first
text/reference/filter index builds, warm requests, projection, concurrency, and
memory.

### Database build, verification, startup, and memory

| Factor | CKL objects | DB size MiB | Build s | Quick verify med / full ms | Cold app startup ms | Library readiness ms | Build peak RSS MB | Runtime baseline → open → cold → warm → concurrency → close RSS MB | Runtime peak RSS MB |
|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|
| 1x | 687 | 61.99 | 7.045 | 158.786 / 218.230 | 7,338.873 | 15.658 | 170.56 | 41.41 → 46.12 → 91.69 → 114.25 → 164.44 → 162.44 | 164.88 |
| 2x | 1,374 | 127.45 | 15.086 | 334.232 / 445.829 | 10,260.341 | 40.959 | 175.61 | 41.36 → 49.25 → 113.47 → 153.86 → 205.19 → 187.03 | 205.62 |
| 5x | 3,435 | 323.89 | 40.722 | 861.878 / 1,141.469 | 6,796.761 | 210.797 | 179.56 | 41.34 → 58.39 → 182.78 → 274.28 → 327.53 → 263.56 | 328.00 |
| 10x | 6,870 | 651.35 | 85.336 | 1,754.469 / 2,333.989 | 7,180.798 | 807.085 | 186.81 | 41.38 → 70.56 → 283.88 → 454.64 → 524.80 → 373.53 | 525.23 |

Notes:

- Cold application startup imports the FastAPI app, enters its lifespan, and
  hits `/api/health` in a fresh child process. The 1x, 5x, and 10x values are
  about 6.8–7.3 s (import boundary around 6.5–7.0 s); the 2x run's import
  measured a one-run 9.1 s spike (total 10.26 s) on the shared host. No CKL
  retrieval work is included in `/api/health`.
- Database construction is separated: the build child peaked at 170.56–186.81
  MB across all factors, while the runtime service process peaked at 164.88 MB
  (1x) and 525.23 MB (10x). The runtime figure includes the synthetic object
  catalogue, Research Library public index layers, projection cache, and
  concurrent work; it is not added to the build child's RSS.
- At 10x, runtime RSS grows from the 41 MB interpreter/service baseline to
  525 MB peak; after closing the runtime and garbage collection it returned to
  373.53 MB in the benchmark process (allocator-retained memory), while the
  actual serving container stays bounded at its measured steady state.

### Cold and warm request scaling

All values are milliseconds; `med / p95` where two numbers are shown.

| Factor | Research records | Cold catalogue init | Warm unfiltered med / p95 | First text index build | Warm text med / p95 | Text no-match med | First reference index build | Warm reference med / p95 | First filter index build | Warm combined med / p95 | Narrative projection first / med / p95 | Projection items / bytes | Genesis 6 lookup first / warm med / p95 |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1x | 6,448 | 149.317 | 0.206 / 0.436 | 58.464 | 6.132 / 6.388 | 5.356 | 105.856 | 0.307 / 0.443 | 17.504 | 6.643 / 7.122 | 131.272 / 37.322 / 55.774 | 57 / 521,640 | 13.476 / 0.228 / 0.279 |
| 2x | 10,872 | 247.844 | 0.209 / 0.232 | 99.459 | 10.703 / 11.180 | 9.236 | 123.335 | 0.337 / 0.359 | 30.927 | 11.142 / 11.801 | 153.351 / 51.748 / 78.260 | 83 / 768,568 | 23.297 / 0.337 / 0.363 |
| 5x | 24,144 | 544.194 | 0.249 / 0.267 | 222.699 | 25.416 / 25.887 | 21.828 | 191.056 | 0.395 / 0.408 | 69.880 | 26.237 / 27.225 | 201.462 / 92.499 / 141.397 | 161 / 1,509,351 | 53.386 / 0.694 / 0.818 |
| 10x | 46,264 | 1,067.381 | 0.277 / 0.297 | 435.253 | 49.553 / 50.001 | 42.320 | 322.289 | 0.478 / 0.501 | 143.913 | 53.267 / 54.312 | 362.109 / 155.534 / 262.571 | 291 / 2,743,986 | 111.048 / 1.320 / 1.477 |

Deep pagination remains effectively offset-independent: at 10x, median 0.271 ms
for offset 50, 0.268 ms for offset 23,132, and 0.259 ms for offset 46,239
(20 records returned, p95 0.260–0.317 ms). The 10x first-text index build is
435.253 ms, first-reference 322.289 ms, and first-filter 143.913 ms, all paid
once per dataset snapshot and followed by warm latency well inside target.
Research text search at 10x is 49.553 ms median / 50.001 ms p95 (target ≤150
ms), unfiltered is 0.277 ms, and reference is 0.478 ms. Projection at 10x is
155.534 ms median / 262.571 ms p95 versus CKP1's 596.2 ms median for the same
291-item response shape.

### Concurrency at 1, 2, 4, 8, and 16 workers

`tools/ckp5/scale.py` sends 16 warm requests per level: 8 Research Library
requests cycling unfiltered, text, reference, and combined-filter shapes, and
8 Narrative Explorer Genesis 6 projections, mixed through the same thread pool.
All levels had **zero errors** at every factor.

| Workers | 1x wall ms / p95 ms / rps | 2x wall / p95 / rps | 5x wall / p95 / rps | 10x wall / p95 / rps |
|---:|---:|---:|---:|---:|
| 1 | 379.348 / 56.532 / 42.18 | 544.723 / 78.102 / 29.37 | 1,041.938 / 140.991 / 15.36 | 1,997.449 / 262.209 / 8.01 |
| 2 | 397.656 / 104.654 / 40.24 | 564.051 / 143.831 / 28.37 | 1,094.503 / 264.593 / 14.62 | 1,974.153 / 485.583 / 8.11 |
| 4 | 411.301 / 231.536 / 38.90 | 595.660 / 303.983 / 26.86 | 1,091.869 / 522.023 / 14.65 | 2,125.439 / 1,016.610 / 7.53 |
| 8 | 655.003 / 641.580 / 24.43 | 845.591 / 844.975 / 18.92 | 1,421.152 / 1,420.141 / 11.26 | 2,364.098 / 2,363.891 / 6.77 |
| 16 | 652.239 / 650.871 / 24.53 | 858.921 / 857.595 / 18.63 | 1,399.467 / 1,398.224 / 11.43 | 2,351.801 / 2,205.087 / 6.80 |

Single-process throughput is best near 1–2 workers and degrades at 8–16 because
projection and JSON work are CPU-bound under the Python GIL; there are no
failed requests. This is the same single-process architectural limit measured
in CKP1–CKP3, now improved by the smaller CKL and CKP2–CKP4 paths. The Docker
service is not configured with multiple workers; multi-worker deployment
remains an operational scaling option rather than a CKP5 change.

### Isolated synthetic podcast observation growth

Previous synthetic scale runs multiplied CKL objects while holding other
research sources constant. `tools/ckp5/podcast_scale.py` adds a separate
scenario in which the CKL database and study database stay fixed at 1x and the
public Naked Bible observation list is replicated only in memory (610 → 1,220 →
3,050 → 6,100 synthetic public observations). The replacement provider is
patched in the service module only; no synthetic scholarly records are written
to Git or durable study data. Total Research Library records grow from 6,448
to 7,058 / 8,888 / 11,938 because CKL/study sources stay fixed.

| Factor | Observations | Records | RSS after open / warm / peak MB | Cold catalogue init ms | Warm unfiltered med / p95 | First text index ms | Warm text med / p95 | First reference index ms | Warm reference med / p95 | First podcast filter ms | Warm podcast filter med / p95 | Searchable text MB |
|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1x | 610 | 6,448 | 63.25 / 113.36 / 113.73 | 292.449 | 0.078 / 0.097 | 56.482 | 5.857 / 6.073 | 101.590 | 0.120 / 0.143 | 11.106 | 0.104 / 0.709 | 10.23 |
| 2x | 1,220 | 7,058 | 64.33 / 119.73 / 120.20 | 291.310 | 0.078 / 0.092 | 70.191 | 6.924 / 7.318 | 106.245 | 0.126 / 0.154 | 12.062 | 0.119 / 0.138 | 11.91 |
| 5x | 3,050 | 8,888 | 67.16 / 140.56 / 141.00 | 159.668 | 0.075 / 0.088 | 103.600 | 10.061 / 11.120 | 112.431 | 0.176 / 0.200 | 18.156 | 0.199 / 0.213 | 16.92 |
| 10x | 6,100 | 11,938 | 71.95 / 175.16 / 175.66 | 203.424 | 0.073 / 0.087 | 163.106 | 15.177 / 15.799 | 137.836 | 0.260 / 1.298 | 23.271 | 0.305 / 0.318 | 25.28 |

Warm podcast-source filtering stays sub-millisecond median and 0.318 ms p95 at
6,100 observations; warm text search grows linearly to 15.177 ms median /
15.799 ms p95, and peak RSS grows 113.73 → 175.66 MB. Concurrency remains
error-free: at 8 workers, wall time is 27.121 / 31.092 / 44.791 / 67.150 ms
(1x/2x/5x/10x), p95 19.568 / 23.446 / 42.420 / 49.481 ms, throughput 589.9 /
514.6 / 357.2 / 238.3 rps for the mixed unfiltered/text/reference/podcast
workload. This shows podcast ingestion growth is driven by the public catalogue
index and searchable text, not by CKL storage; the architecture remains
practical well beyond 10x podcast observations, with text-search memory the
main per-observation cost.

## Deployment acceptance

### Fresh production Docker build and runtime

A fresh image was built from the current branch context with Docker 28.3.2:
`docker build --progress=plain -t plaisio-ckp5-acceptance:local .` succeeded in
about 3.5 minutes (build layers: 207.0 s build + 16.4 s export; image
`sha256:796d09829cfcfe04eca4df4cb369f45054624aa92722f7b7ca2a6c00f4e04563`,
624,435,934 bytes local arm64 image). The build ran the pinned lexical source
import, Tyndale checksum/import/validation, CKL `prepare-db`, and CKL
`verify-db`: `CKL SQLite database verified`, schema 4, retrieval index 3, 687
objects, 2,329 claims, 5,348 sources, 1,408 evidence items, 65,003,520 bytes,
inventory fingerprint
`49a56467d3b935478be6dd585a48145726f3e0fd1051ec10f6f7a49b28438264`. The
container holds the optimized CKL database at `/app/.bhf/ckl.sqlite` and
Tyndale seed at `/app/.bhf-seed/commentary.sqlite` (22,499,328 bytes); the
entrypoint seeded study, Tyndale, and expanded lexicon databases
(384,135,168 bytes) into `/app/.bhf-data` on start.

Production-mode run (same environment and `no-new-privileges` configuration as
the full-regression production Docker job):

| Check | Result |
|---|---|
| Startup from `docker run` to healthy `/api/health` | **6.473 s** |
| `scripts/verify_production_docker.py` | **14/14 passed**, 0 failures |
| CKL verify inside running container | exit 0, 65,003,520 bytes, fingerprint unchanged |
| Cold first Narrative Explorer Genesis 6 (`GET /api/narrative-explorer/v1/passages/Genesis/6`) | 86.409 ms, 523,077 bytes |
| Warm Narrative Explorer med / p95 | **46.270 / 72.915 ms** (15 samples, 523,077 bytes) |
| Cold first Research Library request after startup (fresh container) | 437.730 ms, 6,448 matches, 20 records |
| Research Library first request after NE warmup (same container) | 4.662 ms |
| Warm Research unfiltered med / p95 | **3.979 / 5.713 ms**, 32,647 bytes |
| Warm Research text `covenant` med / p95 | **3.682 / 4.620 ms**, 22,759 bytes |
| Warm Research reference `Genesis 6:1-22` med / p95 | **3.832 / 6.679 ms**, 58,603 bytes |
| Warm pagination offset 20 / offset 3,000 med / p95 | 4.536 / 5.402 ms; 4.111 / 4.143 ms (20 records each) |
| Offline page / service worker / offline manifest | HTTP 200 (774 B / 20,203 B no-store / 6,515 B with 6 packs) |
| Offline assets | `/static/offline/db.js` 200 (46,664 B); `/static/data/lexicon/lexicon-pack.json.gz` 200 (8,832,836 B); `/manifest.webmanifest` 200 |
| Runtime memory (docker stats) | 127.7 MiB before → 132.5 MiB after cold/warm/concurrency sequence |
| Process `/proc/1/status` | `VmRSS` 134,552 kB; `VmHWM` 163,600 kB (~159.8 MiB) |

Security acceptance covered health and production headers (CSP, nosniff,
X-Frame-Options, Referrer-Policy, Permissions-Policy, conditional HSTS),
production docs/route hiding, editorial-preview hiding, removed frontend mount,
device-only map/personal records returning HTTP 410 with private/no-store
headers, cross-origin write blocking (403), sanitized invalid JSON (400),
oversized request rejection (413), sensitive-file 404s, hardened service worker
and static assets, non-root `bhf` user, `no-new-privileges`, and
`BHF_ENVIRONMENT=production`. All 14 checks passed. The production container
log had normal startup and 200 responses for all acceptance requests; no
repository deployment configuration was modified.

### Artifact reproducibility

The CKL database built inside the Docker image and the independently built
local `.bhf-data/ckp5-ckl.sqlite` have identical file size (65,003,520 bytes),
schema 4, retrieval index 3, row counts, inventory fingerprint, and **identical
logical contents across all 30 tables** (`tools/ckp5/storage.py
--compare-database` against the copied container database: `identical (30
tables)`). Raw SQLite SHA-256 values differ
(`906a758d...` local vs `5a34bec6...` container) because `ckl_metadata` records
the database's `build_timestamp` at build time; byte-for-byte image/database
digests are therefore not deterministic, although the serving artifact content
and verification identity are reproducible. This is documented as a
reproducibility property, not hidden; no timestamp semantics or provenance
metadata were changed.

### Vercel package, runtime, storage, and growth ceiling

`tools/ckp5/vercel_package.py` audits the configured Vercel source/package
rules: tracked files minus `.vercelignore`, plus the generated Vercel CKL and
Tyndale artifact sizes (Tyndale measured from the fresh production image seed).
It is a local static audit, not a Vercel CLI staging output; it excludes Python
runtime/dependencies, bytecode, and Vercel's own build output.

| Component | Included files | Bytes | MiB |
|---|---:|---:|---:|
| Tracked deployment source (after `.vercelignore`) | 1,316 | 139,371,737 | 132.92 |
| — of which compressed lexicon seed | 1 | 74,699,072 | 71.24 |
| — of which CKL JSON objects | 695 | 16,032,147 | 15.29 |
| — of which bundled Bible/agent data | 6 | 13,265,593 | 13.07 |
| — of which offline lexicon pack | 1 | 8,832,836 | 8.42 |
| — of which Naked Bible public data | 3 | 7,330,846 | 6.99 |
| Generated CKL SQLite (`ckl.sqlite`) | 1 | 65,003,520 | 61.99 |
| Generated Tyndale database (`tyndale.sqlite`) | 1 | 22,499,328 | 21.46 |
| **Local staged package subtotal** | 1,318 | **226,874,585** | **216.36** |

Constraints and capacity:

- The repository documents a **500 MB function bundle limit** (500 MiB) for the
  standard Python function. The local staged subtotal is 226,874,585 bytes
  (216.36 MiB), leaving 283.64 MiB of headline headroom before runtime and
  dependency overhead. At 80% of that limit (400 MiB), headroom is 183.64 MiB.
- Historical NE-7/NE-7R2 previews observed a stricter **225 MB** enforced limit
  (`LAMBDA_SIZE_EXCEEDED` at 308–317 MB). The current PR's Vercel deployment
  reports **Ready** and deployment completed, so either the project now uses an
  eligible Large Functions path or the hosted artifact differs from this local
  subtotal. The hosted function bundle size still needs authoritative
  confirmation from Vercel build logs; this audit does not claim to have
  measured the hosted function artifact.
- If the CKL database grows proportionally with canonical object count while
  source and Tyndale stay fixed, the 500 MiB bundle permits roughly **4.58x
  additional CKL objects** (5.58x current corpus, about **3,830 objects**) at
  the hard limit, or **2.96x additional** (3.96x current, about **2,722
  objects**) if keeping 20% safety margin (80% of 500 MiB). The realistic
  growth ceiling is therefore about **3.6–4.2x current corpus** with a
  conservative margin, before Python runtime/dependency overhead; it is not
  dominated by SQLite write performance or runtime CPU.
- Runtime `/tmp` budget is documented as 500 MB. The expanded lexical database
  is 384,135,168 bytes; counting the 8,832,836-byte offline pack conservatively
  gives 392,968,004 bytes (74.95%), leaving **125.24 MiB** headroom. CKL and
  Tyndale SQLite files stay in the read-only function bundle rather than
  expanding into `/tmp`; podcast observations and CKL JSON remain the growing
  in-memory catalogue cost.
- Runtime memory measured locally at 1x/10x synthetic CKL is 165/525 MB peak
  RSS, and the production Docker container stayed near 132.5 MiB RSS (159.8 MiB
  process high-water). At 10x, runtime memory is not the first ceiling; bundle
  size at roughly 4–5.6x current CKL is earlier. Hosted function memory limits
  and cold-start RSS were not independently measurable without authorized
  Vercel CLI access.

**Authenticated Vercel preview measurement:** blocked. At the final acceptance
checkpoint there is still no `vercel` CLI binary and no usable Vercel personal
token. A `.vercel/project.json` link exists only in the main checkout (not this
worktree), and the only local Vercel credential in `.env.local` is an OIDC token
that expired before this checkpoint (`VERCEL_OIDC_TOKEN`, not a CLI token). The
preview URL returns HTTP 302 to Vercel SSO, and GitHub CLI confirms the Vercel
preview deployment reports Ready. Deployment protection was not disabled and no
credentials were changed or exposed. The local package, storage, and growth
audit was rerun on the final tree; hosted latency, hosted function size, hosted
memory, and the effective 225 MB vs 500 MB limit remain unmeasured and are
recorded as a limitation rather than an application result. The preview URL
known from the PR comment is
`https://biblical-hermeneutics-framework-git-bf230b-mcscwizzys-projects.vercel.app`.

## Final performance acceptance and verification

- **CKP2 preserved:** targeted CKP2 tests and study-database benchmark; plan
  and counts retained in the CKP2 regression suite.
- **CKP3 preserved:** projection/provider tests, bounded caches, provider
  immutable/local strict checks, and projection parity tests.
- **CKP4 preserved:** dataset-versioned public index, lazy text/reference/filter
  layers, preview/private-study isolation, pagination, and 713-query exact
  equivalence.
- **Exact equivalence:** `equivalence verified: 713 research queries` and
  `equivalence verified: 46 routes, 15 adapters` against pre-CKP5 snapshots;
  128 direct old-vs-new retrieval cases had 0 differences; old-vs-new SQLite
  logical comparison had 30 identical tables.
- **CKL integrity:** optimized database verified schema 4 / retrieval index 3,
  fingerprint unchanged; Docker container database verified again at runtime.
- **New CKP5 tests:** `tests/test_ckp5_storage_and_scripture.py` covers
  `WITHOUT ROWID`/required-index storage metadata and indexed Scripture
  overlap exactness against the JSON library, candidate-row reduction, query
  plan use, and claim/evidence matched-field preservation.

### Verification commands and results

Commands run on the CKP5 tree (logs in `.bhf-benchmark-evidence/ckp5-results/`):

- `.venv/bin/python tools/validate.py framework/` — `OK — 94 module(s)
  valid.` (`validate-framework.log`).
- `.venv/bin/python -m framework.canonical_library verify-db --database
  .bhf-data/ckp5-ckl.sqlite` — verified schema 4, retrieval index 3, 687
  objects, 2,329 claims, 5,348 sources, 1,408 evidence items, 65,003,520
  bytes, inventory fingerprint unchanged
  (`49a56467d3b935478be6dd585a48145726f3e0fd1051ec10f6f7a49b28438264`);
  Docker container verification also exited 0.
- Full non-GUI Python regression in the final initialized environment —
  **3,105 passed, 64 skipped, 2 warnings, 6,024 subtests passed, 0 failed** in
  1,935.12 s, exit code 0
  (`final-acceptance/pytest-output.log`, `final-acceptance/junit.xml`). The
  exact CI command from `.github/workflows/full-regression.yml` was run:
  `python -m pytest -q -n 2 --dist loadfile --ignore=tests/gui
  --ignore=tests/test_web_ui_selenium.py
  --ignore=tests/test_ne6_geography_selenium.py --cov=bhf_web --cov=bhf_agent
  --cov=framework --cov-report=xml:... --cov-report=html:... --junitxml=...
  --log-file=...`. The two earlier environment-sensitive failures are now
  resolved without changing either test:
  1. `tests/test_gui_diagnostics.py::test_gui_diagnostics_capture_compose_state_and_web_logs_before_cleanup`
     passes after creating the runtime `.bhf` directory with the CI
     initialization step (`mkdir -p artifacts/python .bhf`).
  2. `tests/test_release_path_sanitization.py::test_release_and_audit_artifacts_contain_no_machine_absolute_paths`
     passes after moving preserved CKP1–CKP5 benchmark logs and raw evidence
     from `.bhf-data/ckp{N}-results/` to ignored
     `.bhf-benchmark-evidence/ckp{N}-results/`, outside the test's
     `docs`/`.bhf-data` scan scope. Original logs were preserved unchanged;
     `.gitignore` and `.vercelignore` exclude the evidence directory.
- `.venv/bin/python -m pytest -q tests/playwright` — **66 passed** in
  296.42 s (`pytest-playwright.log`).
- `.venv/bin/python -m pytest -q tests/webkit` — **13 passed** in 60.70 s
  (`pytest-webkit.log`).
- `npm test` — **385 passed, 0 failed** (`npm-test.log`).
- `tests/test_ckp5_storage_and_scripture.py` — **2 passed**; broader targeted
  CKL storage/evidence/projection/Vercel subset — **47 passed**.
- Response equivalence repeated at final checkpoint — `equivalence verified:
  713 research queries` and `equivalence verified: 46 routes, 15 adapters`
  (`final-acceptance/equivalence.log`); 128 direct old-vs-new retrieval cases
  had 0 differences; old-vs-new 30-table logical comparison remains
  `identical (30 tables)` (`final-acceptance/storage-compare.log`) with
  optimized database size 65,003,520 bytes, 92.788% page fill, 0 freelist
  pages, 61 indexes.
- CKP2 study-database benchmark (`tools/ckp2/study_db.py`,
  `ckp2-study-db.log`) — Genesis 6 request 45.472 ms with 1 study connection,
  10 study SQL statements, 2 CKL SQL statements, 895 rows returned; Acts 2
  107.062 ms with the same connection/statement counts and 1,613 rows; no
  repeated statements or replay errors. CKP5's indexed Scripture query also
  reduced replayed rows further (CKP3 reported 1,740 / 2,383 rows).
  Archaeology 4.33 ms and maps 4.45 / 7.17 ms medians and all CKP2 indexed
  query plans remain intact.
- CKP3 provider benchmark (`tools/ckp3/provider.py`, `ckp3-provider.log`) —
  local strict inventory signature 1.7934 ms median / 1.8425 ms p95; local
  mutable warm provider 2.1318 / 2.2635 ms; immutable deployment warm provider
  0.0857 / 0.0957 ms; one initialization, repository construction, integrity
  verification, manifest validation, inventory verification, and content
  signature per lifecycle; zero failures/fallbacks.
- Current-corpus route matrix repeated at final checkpoint
  (`tools/ckp1/matrix.py`, `final-acceptance/matrix-current.log`) — Genesis 6
  **43.054 ms median / 59.946 ms p95** (CKP3 target ≤75 ms p95 met); Acts 2
  **85.587 / 109.028 ms** (target ≤120 ms p95 met); Research `all10` 3.648 /
  p95 32.049 ms (one first-sample outlier), text `covenant` 8.494 ms median,
  reference 3.864 / 4.231 ms, passage 43.140 / 76.356 ms. Current-corpus
  `tools/ckp1/research.py` profile
  (`final-acceptance/research-current.log`): cold catalogue 146.674 ms, warm
  unfiltered 2.524 / 2.633 ms, warm text 8.494 / 8.820 ms, reference 2.361 /
  2.460 ms, **text_first 57.095 ms**, matching CKP4's optimized level.
- Indexed Scripture audit repeated at final checkpoint — all measured
  references `exact_match: true`; Genesis 6 reduced 871 book rows to 26
  candidates (−97.01%), Genesis 1 to 34 (−96.10%), Genesis 1:1 to 24
  (−97.24%), Acts 2 to 67 (−92.00%), Exodus 3 to 33 (−90.09%), John 10 to 4
  (−98.63%), John 10:30-38 to 2 (−99.32%), and Obadiah 1:19 to 20 (−72.60%,
  documented small-book exception) (`final-acceptance/optimized-scripture.json`).
- Database upgrade lifecycle verified (`final-acceptance/database-lifecycle.log`):
  the pre-CKP5 artifact `.bhf-data/ckp1-ckl.sqlite` still verifies (schema 4,
  retrieval index 3, fingerprint unchanged, 127,057,920 bytes), while
  `prepare-db` now detects the old physical layout and rebuilds it atomically
  into the optimized 65,003,520-byte layout (WITHOUT ROWID keyword table, no
  legacy duplicate indexes, 0 freelist pages) with the same inventory
  fingerprint. An already-optimized `.bhf-data/ckp5-ckl.sqlite` is reused
  without modification. New lifecycle tests cover legacy-layout rebuild and
  failed-rebuild rollback safety:
  `test_prepare_database_rebuilds_legacy_physical_storage_layout` and
  `test_prepare_database_failed_rebuild_preserves_existing_database` in
  `tests/test_ckl_index_lifecycle.py`; `tests/test_ckl_index_lifecycle.py` plus
  `tests/test_ckp5_storage_and_scripture.py` pass (13 passed).

## Final CKP1–CKP5 integration and acceptance checkpoint

This final checkpoint reconciles the branch, initializes the CI environment,
fixes the database upgrade path, repeats equivalence and storage audits, and
records consolidated readiness. All local CKP1–CKP5 acceptance targets remain
satisfied. Hosted authenticated Vercel acceptance remains the only blocked
measurement, as documented above.

- **Preview reconciliation:** `origin/preview` at `13d5d3e3` is already an
  ancestor of the branch; `git merge origin/preview` reported `Already up to
  date` (0 behind, 6 CKP commits ahead). All recently merged preview
  functionality is preserved.
- **Environment initialization:** created the ignored runtime `.bhf` directory
  with the CI step `mkdir -p artifacts/python .bhf` before running pytest. No
  test was weakened or skipped.
- **Benchmark evidence scope:** preserved the original CKP1–CKP5 logs and raw
  JSON under ignored `.bhf-benchmark-evidence/ckp{N}-results/`, outside the
  release path-sanitization scan (`docs/`, `.bhf-data/`). Tool defaults and
  report paths were updated, and `.gitignore`/`.vercelignore` exclude the
  evidence directory from Git and Vercel packaging.
- **Exact CI non-GUI regression:** **3,105 passed, 64 skipped, 6,024 subtests
  passed, 0 failed**, exit code 0, 1,935.12 s
  (`final-acceptance/pytest-output.log`).
- **Database upgrade lifecycle:** pre-CKP5 artifacts verify unchanged;
  `prepare-db` now rejects the legacy physical layout and rebuilds atomically
  to the optimized 65,003,520-byte layout with the same inventory fingerprint
  (`49a56467d3b935478be6dd585a48145726f3e0fd1051ec10f6f7a49b28438264`);
  already-optimized databases reuse without modification; failed rebuilds
  preserve the existing database bytes and leave no temporary sidecar files.
- **Response equivalence:** 713/713 Research Library queries exact and 46
  routes / 15 adapters exact; 30/30 logical tables identical between pre-CKP5
  and optimized CKL databases.
- **Current-corpus acceptance:** Narrative Explorer Genesis 6 43.054 ms median /
  59.946 ms p95 (target ≤75 ms p95); Acts 2 85.587 / 109.028 ms (target ≤120 ms
  p95); Research warm text 8.494 / 8.820 ms; reference 2.361 / 2.460 ms;
  unfiltered 2.524 / 2.633 ms; cold catalogue 146.674 ms; text_first 57.095 ms.
- **Scalability acceptance preserved:** 10x synthetic CKL 651.35 MiB (48.84%
  smaller at 1x: 121.17 → 61.99 MiB), 85.336 s build, 10x Research warm text
  49.553 ms median / 50.001 ms p95 (target ≤150 ms), cold catalogue 1,067.381 ms
  (target ≤1.5 s), Narrative Explorer projection 155.534 ms median (vs 596.2 ms
  CKP1), runtime peak RSS 525.23 MB plus separate build peak 186.81 MB.
- **Deployment readiness:** local Vercel staged subtotal refreshed to
  226,874,585 bytes (216.36 MiB), 283.64 MiB headroom below the documented
  500 MiB function-bundle limit (183.64 MiB at 80% margin); runtime `/tmp` usage
  74.95% of 500 MB. Production Docker evidence remains as recorded above.
- **Hosted Vercel status:** blocked, not measured. The Vercel preview reports
  Ready and returns HTTP 302 to Vercel SSO; no `vercel` CLI or usable personal
  token is available in the worktree, and the local OIDC token is expired.
- **PR readiness:** PR #141 is marked ready for review to trigger the full
  browser regression. No merge or promotion to `master` was performed, and all
  release gates remain intact.

## Remaining bottlenecks and limitations

1. **Hosted Vercel measurements remain blocked.** The local package/storage/
growth audit is complete and the Vercel preview deployment is Ready, but no
  authorized `vercel` CLI/token or project link is available. Hosted function
  bundle bytes, hosted cold/warm latency, hosted memory, and the effective
  225 MB vs 500 MB limit could not be measured. Do not treat the local static
  subtotal as a hosted artifact measurement.
2. **SQLite CKL builds are content-reproducible, not byte-reproducible.**
  `ckl_metadata.build_timestamp` changes raw file SHA-256 between independent
  builds. Logical tables, schema, row counts, storage layout, and inventory
  fingerprint are identical. If byte-reproducible serving artifacts become a
  requirement, a controlled build timestamp policy would need explicit approval
  and provenance review.
3. **First lazy Research Library layers still pay one-time costs.** At 10x,
  the first text query adds 435.253 ms, the first reference query 322.289 ms,
  and the first combined filter 143.913 ms. Warm requests meet targets. The
  current corpus cold catalogue initialization is about 149 ms in-process and
  about 438 ms for a fresh production container's first Research request;
  cache warming or preloading is not added because it would increase memory
  and cold-start cost for unfiltered/page-only traffic.
4. **Single-process concurrency remains CPU-bound.** Zero errors at all levels,
  but mixed projection/research p95 rises to 2,205 ms at 16 workers on 10x
  data because Python projection and JSON work share one GIL. Multi-worker
  Uvicorn deployment is the architectural lever; it was not introduced here
  without an operational decision and infrastructure approval.
5. **Small-book Scripture candidate percentages can be below 80%.** Obadiah
  1:19 reduces 73 book rows to 20 (72.56%) while preserving all exact matches.
  Larger books tested reduce 90.09–99.32%. The target is met where a
  chapter/verse range meaningfully narrows a book; forcing a smaller candidate
  set would risk changing overlap semantics.
6. **Text search remains an exact in-memory substring scan.** The CKP4
  evaluation of FTS5 token/trigram semantics still applies; CKP5 did not add
  FTS5 schema or a new indexing dependency. Podcast 10x growth raises warm text
  search to 15.177 ms and searchable text to 25.28 MB, which is acceptable at
  current targets but would require an incremental or semantic-preserving
  text index for much larger observation corpora.
7. **Hosted Vercel `/tmp` headroom is finite.** The conservative expanded
  lexicon + offline pack usage is 74.95% of the 500 MB `/tmp` budget, leaving
  about 125 MiB. Any future large runtime-materialized store must account for
  that headroom; the CKL database itself is not materialized there.
8. **No new scholarly or synthetic data was committed.** Synthetic scale and
  podcast scenarios are disposable/in-memory only; source JSON and provenance
  boundaries are unchanged.

## Recommended capacity planning thresholds

| Resource / path | Measured headroom and recommended threshold |
|---|---|
| CKL SQLite file on disk | 61.99 MiB at 687 objects (10x synthetic: 651.35 MiB). Build/verify stay linear and acceptable at 10x; plan disk for at least 2x the current DB per serving copy plus temporary build space. |
| Vercel function bundle (local staged) | 216.36 MiB subtotal excluding runtime/dependency overhead. Treat ~**2,700 objects / ~240 MiB CKL** as the conservative planning ceiling (80% of 500 MiB bundle), and **~3,830 objects** as the hard 500 MiB ceiling if source/Tyndale stay fixed. Re-audit before crossing ~2,500 objects and confirm the hosted limit/Large Functions path via authorized Vercel build logs. |
| Vercel runtime `/tmp` | 74.95% of 500 MB used by expanded lexicon + conservative offline pack; keep non-lexicon `/tmp` growth below ~100 MiB and verify no simultaneous old/new lexicon overlap. |
| Runtime service memory | 165 MB peak at 1x, 328 MB at 5x, 525 MB at 10x synthetic CKL; Docker steady state ~132 MiB RSS / 160 MiB high-water. Plan ≥1 GiB for headroom at 10x; bundle size is reached before memory at current growth. |
| Research text search latency | 49.553 ms median / 50.001 ms p95 at 10x (target ≤150 ms). Keep corpus/searchable-text growth near linear; re-evaluate beyond 2–3x the 10x searchable text size (~25–80 MB) if p95 approaches the target. |
| Narrative Explorer projection | 155.534 ms median at 10x / 291 items (no CKP5 projection redesign). Use multi-worker processes if concurrent projection p95 must stay below ~2 s beyond concurrency 8. |
| Podcast observations | 6,100 observations tested: 175.66 MB peak RSS, 25.28 MB searchable text, warm text 15.177 ms, warm podcast filter 0.305 ms, zero errors. Current architecture is ready for several thousand additional observations; budget roughly linear catalogue RAM (~20 KB per observation observed here) and monitor text-search p95 as observations pass ~10k. |

## Readiness assessment for future podcast ingestion

**Ready for growth at the tested 10x synthetic level within the current
single-process architecture**, subject to the documented hosted Vercel limit
and operational monitoring. Podcast observations enter the public Research
Library catalogue rather than the CKL SQLite database, so they do not increase
the optimized CKL storage footprint or CKL construction time. At 6,100
observations the public catalogue remained bounded in memory (175.66 MB peak
RSS), fast for warm filtering/traversal (sub-millisecond podcast source filter,
0.3 ms p95; 15.8 ms p95 warm text), and error-free under concurrency. The
limits are hosted bundle `/tmp`/function size (unchanged by podcast count;
podcast JSON would grow the deployment source and runtime memory, not CKL
SQLite), RAM per observation (~20 KB in this synthetic projection), and warm
text-search cost. Ingestion should continue to keep podcasts out of CKL
scholarly tables, preserve their public-beta labels and provenance boundaries,
keep the single dataset-versioned public index invalidation path, and re-run
this benchmark when observation count, average text size, or hosted packaging
nears the thresholds above.

## Documentation and deliverables

- New CKP5 tooling: `tools/ckp5/storage.py`, `tools/ckp5/scripture.py`,
  `tools/ckp5/scale.py`, `tools/ckp5/podcast_scale.py`,
  `tools/ckp5/docker_acceptance.py`, `tools/ckp5/vercel_package.py`.
- New regression coverage: `tests/test_ckp5_storage_and_scripture.py`.
- Updated operational/architecture documentation: `docs/architecture.md`,
  `docs/docker.md`, `docs/README.md`, and this report.
- Logs and raw JSON evidence remain ignored under `.bhf-benchmark-evidence/ckp5-results/`;
  no generated database or synthetic record is committed.
- CKP5 and the final CKP1–CKP5 acceptance checkpoint are committed on
  `feature/ckl-performance-scalability` and pushed to PR #141. PR #141 is
  marked ready for review to trigger the full browser regression; it is not
  merged or promoted to `master`.
