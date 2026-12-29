# CKL Performance Phase CKP3 report — Narrative Explorer projection and CKL provider acquisition

CKP3 continues the work from CKP1 and CKP2 in the existing
`../plaisio-ckl-performance` worktree on `feature/ckl-performance-scalability`
with draft PR #141. It optimizes Narrative Explorer projection construction and
warm CKL provider acquisition while preserving CKP2 study-database gains. No
scholarly content, CKL JSON, curation records, passage bridge records, or
retired commentary routes were changed. No new branch or PR was created, no
merge or promotion was performed, and PR #141 remains a draft.

All measurements below use the same local host, study database copy, and
disposable CKL SQLite index as the CKP2 report. Raw JSON logs are in the ignored
local directory `.bhf-benchmark-evidence/ckp3-results/`; CKP1/CKP2 baseline logs remain in
`.bhf-benchmark-evidence/ckp1-results/` and `.bhf-benchmark-evidence/ckp2-results/`. The direct performance
baseline for CKP3 is the CKP2 optimized tree at commit `c2e77d1e`; pre-CKP2
(CKP1-tree) results are shown where useful.

## Short answer

| CKP3 target | Baseline | CKP3 result | Result |
|---|---:|---:|---|
| Reduce projection construction by at least 50% | Genesis 6 68.70 ms; Acts 2 176.00 ms (CKP2) | Genesis 6 26.07 ms (-62.0%); Acts 2 62.37 ms (-64.6%) | Met |
| Warm Narrative Explorer p95 at most 75 ms for Genesis 6 | 118.16 ms (CKP2); 229.31 ms median pre-CKP2 | 67.60 ms p95 (46.22 ms median) | Met |
| Warm Narrative Explorer p95 at most 120 ms for Acts 2 | 236.43 ms (CKP2); 403.41 ms median pre-CKP2 | 116.29 ms p95 (89.59 ms median) | Met |
| Warm CKL provider p95 at most 1 ms where achievable without weakening correctness | 11.72 ms p95 (CKP1/CKP2 local strict) | 0.097 ms p95 in immutable deployment; 2.354 ms p95 in mutable local strict mode | Met for immutable deployment; local strict limitation documented below |
| Preserve CKP2 database connections and queries | Genesis 6: 1 connection, 10 study + 2 CKL SQL; Acts 2: 1 connection, 10 study + 2 CKL SQL | Same counts, same rows, zero repeated statements | Met |
| Improve concurrent request throughput | See concurrency table | Throughput improved at concurrency 1, 2, 4, and 8 for both measured routes; zero errors | Met |
| Bounded memory and cache growth | CKP2 peak RSS 191.20 MB | CKP3 peak RSS 190.25 MB; new caches explicitly bounded | Met |
| Compare all responses with CKP1 and CKP2 baselines | 46 routes, 15 adapters | Exact match against both baseline snapshots | Met |

The local mutable provider target of 1 ms was not met. Its strict identity path
must stat every packaged JSON file (687 files in this corpus), which alone costs
about 0.9 ms on this host, before manifest, database, and content-signature
checks. The immutable deployment path meets the target at 0.097 ms p95 without
weakening the mutable local path; see limitations.

## Reproducing the measurements

Use the existing CKP1/CKP2 benchmark data and CKL index, or prepare equivalent
copies. All generated files stay under ignored `.bhf-data/`.

```bash
export PYTHONPATH="$PWD"
export BHF_DATA_DIR="$PWD/.bhf-data/ckp2-data"
export BHF_STUDY_DB_PATH="$PWD/.bhf-data/ckp2-data/study.sqlite"
export BHF_CKL_BACKEND=sqlite
export BHF_CKL_DATABASE_PATH="$PWD/.bhf-data/ckp1-ckl.sqlite"
export BHF_CKL_STALE_DATABASE_POLICY=error

.venv/bin/python tools/ckp1/matrix.py > .bhf-benchmark-evidence/ckp3-results/optimized-matrix.log
.venv/bin/python tools/ckp1/components.py > .bhf-benchmark-evidence/ckp3-results/optimized-components.log
.venv/bin/python tools/ckp1/research.py > .bhf-benchmark-evidence/ckp3-results/optimized-research.log
.venv/bin/python tools/ckp1/concurrency.py > .bhf-benchmark-evidence/ckp3-results/optimized-concurrency.log
.venv/bin/python tools/ckp1/memory.py > .bhf-benchmark-evidence/ckp3-results/optimized-memory.log
.venv/bin/python tools/ckp1/browser.py > .bhf-benchmark-evidence/ckp3-results/optimized-browser.log
.venv/bin/python tools/ckp2/study_db.py \
  --output "$PWD/.bhf-benchmark-evidence/ckp3-results/optimized-study-db.json"
.venv/bin/python tools/ckp3/provider.py \
  > .bhf-benchmark-evidence/ckp3-results/optimized-provider-modes.log
```

Response-equivalence snapshots were captured and compared with:

```bash
.venv/bin/python tools/ckp2/equivalence.py \
  --output .bhf-benchmark-evidence/ckp3-results/current.json
.venv/bin/python tools/ckp2/equivalence.py \
  --baseline .bhf-benchmark-evidence/ckp2-results/current.json \
  --compare .bhf-benchmark-evidence/ckp3-results/current.json
.venv/bin/python tools/ckp2/equivalence.py \
  --baseline .bhf-benchmark-evidence/ckp2-results/baseline.json \
  --compare .bhf-benchmark-evidence/ckp3-results/current.json
```

Both comparisons reported `equivalence verified: 46 routes, 15 adapters` with
exit status 0. The CKP2 `baseline.json` snapshot is the CKP1-tree baseline, and
`current.json` is the CKP2 optimized snapshot.

## Profiling after CKP2

After CKP2, the remaining Narrative Explorer cost was dominated by projection
construction rather than study-database I/O:

- Genesis 6 projection building: 68.70 ms of 99.97 ms median route time.
- Acts 2 projection building: 176.00 ms of 212.46 ms median route time.
- CKL lookup including provider identity: 12.50 ms (Genesis 6) and 14.13 ms
  (Acts 2); the warm provider identity path itself measured 11.30 ms median /
  11.72 ms p95.
- CKL raw retrieval was only 2.25 ms (Genesis 6) and 2.30 ms (Acts 2), while
  maps and archaeology lookups were already about 4–7 ms each after CKP2.

Profiling repeated projection work identified: re-parsing Scripture
references, redoing overlap and specificity checks, rebuilding normalized
anchors, reclassifying semantic relationships for identical authored metadata,
repeated deep copies and `asdict` traversals, repeated mapping conversion of
CKL objects, a redundant third pass over CKL records, and repeated directory
walks plus per-file stats for the CKL source inventory identity.

## Implementation

### Projection construction

- `bhf_agent/presentation/references.py` adds bounded caches for normalized
  standard anchors, reference overlap results, and anchor specificity
  (LRU max 32,768 each). Existing public functions keep the same results.
- `bhf_agent/presentation/eligibility.py` uses the cached normalized anchors
  rather than re-parsing and formatting each anchor on every admission check.
- `bhf_agent/presentation/relevance.py` caches requested-book lookup (LRU
  1,024), book-context checks (LRU 8,192), and semantic relationship
  classification (LRU 16,384) keyed by passage reference, normalized anchors,
  and all authored metadata fields that affect classification.
- `bhf_agent/presentation/narrative_explorer.py` serializes projection
  dataclasses in explicit field order through `to_dict` instead of `asdict`,
  avoiding recursive deep copies and preserving key order and optional
  `selection_required` / `navigation` behavior. `_jsonable` and
  `_safe_projection_value` return immutable primitives directly. Personal-data
  key detection is cached with LRU 4,096. `_eligible_anchor_entries` no longer
  deep-copies every anchor into a probe and precomputes the overlap result;
  `_external_anchor_entries` uses cached standard reference spans.
  `_project_ckl_lookup` caches each parent mapping for the second CKL pass and
  collects bridge source objects during the existing pass instead of doing a
  third `CanonicalObject.to_dict()` pass.

All existing research coverage, ordering, evidence, relationships, provenance,
publication status, and private-metadata filtering rules are unchanged.

### CKL source inventory identity

`framework/canonical_library/retrieval/indexer.py` now builds the source
inventory listing once per root and reuses it while directory metadata guards
are current. The listing cache is a bounded process-local map with a maximum of
16 roots. `inventory_signature` still emits the exact legacy payload (relative
path, size, mtime, ctime, `"json"`, manifest first, sorted by path segments)
and SHA-256; equality with the legacy implementation is covered by tests.

A new `inventory_tree_signature` hashes only directory guards plus manifest
metadata. It detects added, removed, or replaced inventory files and
directories and manifest changes without reading JSON contents. It is exported
through `framework.canonical_library.retrieval` and
`framework.canonical_library`, and is used only by the immutable deployment
provider path.

### CKL provider acquisition

`bhf_web/services/ckl_provider.py` keeps the mutable/local path strict and
unchanged in its correctness checks:

- Every local call still computes the source inventory signature, manifest
  fingerprint, content-signature key (cached content hash keyed by the file
  signature), and database file signature.
- Changed JSON content (including a same-size in-place rewrite), replaced or
  corrupt databases, stale manifests, schema changes, and concurrent
  initialization are still detected and tested.
- Single-flight initialization, post-initialization source-change checks, and
  shutdown clearing remain in place.

For immutable Vercel deployments, `is_vercel_runtime()` enables a bounded
`_immutable_verified` cache (maximum 16 configuration entries). A warm hit
checks `inventory_tree_signature` for directory structure and manifest state plus
the database file stat guard, then returns the already verified library under
the provider lock. A guard mismatch, missing entry, closed provider, or changed
configuration falls back to the full strict initialization and verification
path. Full content signature, manifest fingerprint, schema, and quick database
integrity verification still run on cold initialization; the immutable cache
is cleared on close.

## Measured results

### Projection construction and route latency

Projection building medians from `tools/ckp1/components.py` (same passages and
items):

| Passage | Items | CKP2 projection ms | CKP3 projection ms | Reduction |
|---|---:|---:|---:|---:|
| Genesis 6 | 57 | 68.698 | 26.074 | 62.0% |
| Exodus 3 | 53 | 103.686 | 36.665 | 64.6% |
| Deuteronomy 32 | 76 | 100.944 | 35.791 | 64.5% |
| John 1 | 49 | 88.803 | 31.666 | 64.3% |
| Acts 2 | 100 | 176.002 | 62.366 | 64.6% |

The CKL lookup including provider identity fell from 12.503 ms to 4.521 ms for
Genesis 6 and from 14.134 ms to 4.834 ms for Acts 2; raw CKL retrieval was
unchanged at about 2.24 ms and 2.35 ms. Maps lookup (4.565 ms and 7.507 ms),
archaeology lookup (4.256 ms and 4.283 ms), and Naked Bible lookup (1.322 ms and
1.220 ms) remain near CKP2 levels.

Warm Narrative Explorer matrix (medians and p95 in ms; `CKP1/pre-CKP2` is the
baseline commit `73611bf7`):

| Route case | CKP1/pre-CKP2 median | CKP2 median | CKP3 median | CKP2 p95 | CKP3 p95 | CKP3 reduction vs CKP2 |
|---|---:|---:|---:|---:|---:|---:|
| `ne:Genesis 1` | 227.56 | 96.54 | 47.97 | 128.47 | 62.56 | 50.3% |
| `ne:Genesis 6` | 229.31 | 99.97 | 46.22 | 118.16 | 67.60 | 53.8% |
| `ne:Exodus 3` | 271.30 | 135.19 | 56.73 | 154.58 | 75.71 | 58.0% |
| `ne:Deuteronomy 32` | 290.80 | 133.69 | 59.62 | 155.65 | 78.25 | 55.4% |
| `ne:Psalm 82` | 163.23 | 43.38 | 24.15 | 44.33 | 42.41 | 44.3% |
| `ne:Isaiah 6` | 187.28 | 60.15 | 28.73 | 76.93 | 50.27 | 52.2% |
| `ne:John 1` | 297.93 | 119.36 | 52.69 | 138.98 | 71.44 | 55.9% |
| `ne:John 10` | 233.16 | 65.69 | 29.34 | 83.21 | 31.02 | 55.3% |
| `ne:Acts 2` | 403.41 | 212.46 | 89.59 | 236.43 | 116.29 | 57.8% |
| `ne:Revelation 12` | 175.53 | 46.26 | 24.15 | 47.94 | 46.90 | 47.8% |
| `ne:Genesis 1:1` | 183.64 | 65.61 | 32.62 | 88.39 | 33.89 | 50.3% |
| `ne:John 10:30-38` | 154.68 | 34.82 | 17.36 | 53.40 | 45.50 | 50.2% |
| `ne:John/10?verse_start=30&verse_end=38` | 155.43 | 34.16 | 16.94 | 34.94 | 20.95 | 50.4% |
| `ne:Genesis/1?verse_start=1` | 184.53 | 65.92 | 33.49 | 66.50 | 55.13 | 49.2% |

The two acceptance routes met their warm p95 targets: Genesis 6 is 67.60 ms
(target 75 ms) and Acts 2 is 116.29 ms (target 120 ms). First-request times
were 78.24 ms (Genesis 6) and 147.86 ms (Acts 2), down from 128.37 ms and
266.72 ms in CKP2.

### CKL provider acquisition

Provider measurements on the actual 687-object / 729-file corpus:

| Measurement | CKP1/CKP2 baseline ms | CKP3 ms | Notes |
|---|---:|---:|---|
| `inventory_signature` local strict median / p95 | 9.853 / 11.110 | 1.843 / 1.871 | exact legacy payload preserved; listing cache |
| Local listing fast path median / p95 | — | 1.743 / 1.848 | replicate run `tools/ckp3/provider.py` |
| `inventory_tree_signature` immutable guard median / p95 | — | 0.044 / 0.054 | directory + manifest metadata only |
| Warm local mutable provider median / p95 | 11.299 / 11.720 | 2.211 / 2.354 | strict per-file stat + content-signature key check |
| Warm immutable deployment provider median / p95 | — | 0.084 / 0.097 | Vercel immutable fast path |

The warm local provider path improved from 11.72 ms to 2.35 ms p95 (-79.9%,
4.98x faster), while the immutable deployment path is 0.097 ms p95 and meets
the 1 ms target. Cold initialization remains about 318 ms because full content
hashing and quick SQLite integrity verification still run; both provider modes
show one repository construction and one integrity verification in their
diagnostics.

### Research Library

CKP2 database and provider changes also reduced Research Library time because
its adapters share the provider and study-DB scope. CKP3 medians/p95:

| Scenario | CKP2 median ms | CKP3 median ms | CKP3 p95 ms |
|---|---:|---:|---:|
| `all_cold_catalogue` | 269.118 | 267.143 | 267.143 |
| `all_warm` | 41.337 | 31.237 | 45.135 |
| `all_limit50` | 41.062 | 31.029 | 46.317 |
| `text_warm` (`query=covenant`) | 73.537 | 63.853 | 78.054 |
| `text_no_match` | 72.147 | 63.046 | 78.727 |
| `text_scripture` (`Genesis 6`) | 78.525 | 69.278 | 83.656 |
| `reference_warm` | 39.378 | 31.028 | 46.820 |
| `scope_passage` | 99.540 | 44.563 | 45.843 |
| `scope_passage_selected_verses` | 65.953 | 30.015 | 47.307 |
| `scope_community_review` | 32.463 | 22.795 | 42.724 |

Text-query scenarios remain dominated by Research Library index scanning and
ranking; that work is deferred to CKP4.

### CKP2 study-DB gains preserved

`tools/ckp2/study_db.py` on CKP3 found:

- Genesis 6: 1 study connection, 10 study SQL statements, 2 CKL SQL
  statements, 1,740 rows returned to Python, 47.394 ms request time.
- Acts 2: 1 study connection, 10 study SQL statements, 2 CKL SQL statements,
  2,383 rows returned to Python, 110.597 ms request time.
- Research Library: 1 study connection, 7 study SQL statements, 218 rows.
- No repeated statements and no replay errors were reported.

These match the CKP2 optimized connection and statement counts. The CKP2
regression test `tests/test_ckp2_study_db_performance.py` passes.

### Concurrency

Measured against a single-process uvicorn server with 16 requests per level and
zero errors at every level (`tools/ckp1/concurrency.py`):

| Route | Concurrency | CKP2 RPS | CKP3 RPS | CKP2 p95 ms | CKP3 p95 ms |
|---|---:|---:|---:|---:|---:|
| Narrative Explorer | 1 | 9.61 | 18.94 | 124.24 | 72.63 |
| Narrative Explorer | 2 | 9.65 | 19.30 | 300.29 | 154.21 |
| Narrative Explorer | 4 | 8.78 | 16.09 | 700.78 | 333.75 |
| Narrative Explorer | 8 | 6.01 | 9.38 | 1538.37 | 986.40 |
| Research Library | 1 | 22.26 | 27.68 | 62.57 | 57.48 |
| Research Library | 2 | 22.96 | 28.33 | 100.09 | 100.83 |
| Research Library | 4 | 22.10 | 26.78 | 266.63 | 228.71 |
| Research Library | 8 | 17.70 | 21.59 | 590.26 | 492.64 |

Narrative Explorer throughput improved 97% at concurrency 1, 100% at 2, 83% at
4, and 56% at 8; Research Library improved 24%, 23%, 21%, and 22% respectively.
Narrative Explorer p95 improved at all four levels, and Research Library p95
improved at concurrency 1, 4, and 8 (concurrency 2 is essentially flat within
measurement noise). Server RSS stayed bounded during the concurrency run
(195.23 MB to 206.47 MB across phases). Single-process latency still rises at
concurrency 8 because the workload is CPU-bound and the server shares one
Python process; this is not a multi-worker throughput claim.

### Memory and caches

`tools/ckp1/memory.py` under tracemalloc reported:

- Peak process RSS: 190.25 MB on CKP3 versus 191.20 MB on CKP2.
- Warm provider call: 13.812 ms and 0.27 MB traced peak, with 0.00 MB RSS
  delta, versus 40.351 ms and 0.36 MB traced peak on CKP2.
- Warm Research Library call: 222.849 ms (CKP2 250.465 ms), with 0.26 MB RSS
  delta.
- Genesis 6 projection: 244.484 ms (CKP2 486.362 ms) with 20.51 MB traced peak
  and 8.53 MB RSS delta (CKP2 20.20 MB and 8.78 MB).
- Four concurrent projections: 913.679 ms (CKP2 1928.758 ms) with 6.21 MB RSS
  delta; four concurrent Research calls: 928.06 ms (CKP2 1060.542 ms).

New caches are explicitly bounded:

- Reference anchor normalization, overlap, and specificity: LRU max 32,768 each.
- Requested book, book-context checks, and semantic classification: LRU max
  1,024, 8,192, and 16,384.
- Personal-data key detection: LRU max 4,096.
- Inventory directory-listing cache: max 16 roots, replaced when full.
- Immutable provider verification cache: max 16 configuration entries, cleared
  on close.

Existing provider verified-library and source-signature maps remain keyed by
verified source identities and are cleared on shutdown; they do not grow per
warm request. No new request-scoped or unbounded cache was added.

### Browser render floor

The browser profile is unchanged because no frontend code changed. Research
Library initial refresh median was about 32.6 ms with a p95 of 60 ms (the
two-frame refresh floor), Narrative Explorer overview render median was 0.3 ms
with p95 7.9 ms, 77 DOM nodes, and 523,077 bytes of projection data, matching
CKP2 levels. `tests/playwright` and `tests/webkit` pass.

## Verification

Commands run on the CKP3 tree:

- `.venv/bin/python tools/validate.py framework/` — `OK — 94 module(s) valid.`
- `.venv/bin/python -m framework.canonical_library verify-db --database
  .bhf-data/ckp1-ckl.sqlite` — verified schema version 4, retrieval index
  version 3, 687 objects, 2,329 claims, 5,348 sources, 1,408 evidence items,
  127,057,920 bytes, inventory fingerprint
  `49a56467d3b935478be6dd585a48145726f3e0fd1051ec10f6f7a49b28438264`.
- Targeted Python regression suite (Narrative Explorer, curation, passages,
  projection parity, provider/lifecycle/Vercel/startup, consumers, scope
  semantics, Research Library, archaeology, maps, public cache, and new CKP3
  tests) — `816 passed, 1 skipped` in 148.44 s. Log:
  `.bhf-benchmark-evidence/ckp3-results/pytest-final.log`.
- Canonical library index, storage, loader, manifest, schema, schema package,
  and evidence architecture tests — `124 passed, 13 subtests passed` in 27.71 s.
- `.venv/bin/python -m pytest -q tests/playwright` — `66 passed` in
  298.63 s.
- `.venv/bin/python -m pytest -q tests/webkit` — `13 passed` in 59.62 s.
- `npm test` — `385 passed`, 0 failed.
- Response equivalence — 46 routes and 15 adapters matched both CKP1 and CKP2
  snapshots; log `.bhf-benchmark-evidence/ckp3-results/equivalence-compare.log`.

New CKP3 regression tests cover:

- `tests/test_ckp3_inventory_signature.py`: exact legacy signature payload,
  same-length content change detection, added/removed files and directories,
  manifest changes, tree signature structure tracking without content reads,
  and bounded listing cache size.
- `tests/test_ckp3_projection_performance.py`: projection field order and
  nested depth, private-key filtering, output/source isolation, deterministic
  repeat projection, bounded cache behavior, and semantic classification cache
  keyed on all authored metadata fields.
- `tests/test_ckp3_provider_acquisition.py`: mutable local detection of
  same-size in-place JSON content changes, replaced/corrupt databases, stale
  manifests, schema/payload changes; immutable Vercel single-flight reuse
  without repeated inventory work; immutable guard detection of added files,
  manifest changes, and database changes; and bounded immutable cache.

## Remaining bottlenecks and limitations

1. **Local strict provider identity is about 2.35 ms p95, not 1 ms.** The
   mutable local path must preserve strict change detection, including
   stat-level checks for every JSON source file and the database on each warm
   call. With 687 JSON files, that alone is roughly 0.9 ms of syscall time
   before manifest and content-signature-key checks, so the 1 ms target is not
   achievable on this host without weakening local correctness. The immutable
   Vercel deployment fast path reaches 0.097 ms p95 and is the path intended to
   meet the 1 ms goal.
2. **Immutable deployment guard assumes immutable packaged contents.** The
   Vercel warm guard checks directory structure, manifest metadata, and the
   database file guard, but does not re-read every JSON file on each warm hit.
   An in-place content edit that somehow preserved directory and manifest
   metadata would be detected on the next cold verification, not on a warm
   cache hit. This trade-off is limited to `is_vercel_runtime()` deployments
   with immutable artifacts; mutable local development always uses the strict
   full metadata/content-cache path. Cold initialization still performs full
   source content hashing, manifest/fingerprint comparison, schema validation,
   and quick database integrity verification.
3. **Projection is still the largest Narrative Explorer runtime component.**
   Genesis 6 projection is 26.07 ms and Acts 2 is 62.37 ms, with total warm
   route medians of 46.22 ms and 89.59 ms. Remaining work includes repeated
   relationship traversal and object construction, JSON serialization around
   2–4 ms, and domain adapters around 4–7 ms each. Further gains may need
   stronger indexing or precomputed immutable projection structures rather than
   more per-call caches.
4. **Research Library text search is still about 64 ms median / 78–79 ms p95**
   for `query=covenant` and no-match queries, and cursor scenarios remain
   around 30–45 ms p95. Decoding and ranking the Research Library search index
   was not the CKP3 target and is left for CKP4. Warm `scope=all` is now
   31.24 ms median.
5. **Single-process concurrency at level 8 still degrades latency.** Throughput
   improved at every concurrency level, but a single Python process is
   CPU-bound at concurrency 8. Multi-worker deployment or async offload is
   outside CKP3 and does not change the correctness model.
6. **CKP4 has not started.** No merge, branch promotion, production deployment,
   CKL JSON update, curation/bridge record change, or retired-route change was
   performed. PR #141 remains a draft.
