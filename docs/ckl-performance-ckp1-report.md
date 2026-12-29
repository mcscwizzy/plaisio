# CKP1 runtime performance baseline

Development snapshot at `13d5d3e3`. Run `python tools/benchmark_ckp1.py` from the worktree root. The script builds a disposable database from the current corpus, primes each passage once and samples 30 consecutive uncapped lookups in a shared repository. Times include Python overlap testing, object retrieval and scoring. They exclude provider access, HTTP and rendering. The build took 17.20 s and produced 127,057,920 bytes.

| Passage | Objects | Median ms | p95 ms | Maximum ms |
|---|---:|---:|---:|---:|
| Genesis 1 | 21 | 2.52 | 2.64 | 2.75 |
| Genesis 6 | 7 | 2.50 | 2.74 | 2.80 |
| Exodus 3 | 28 | 1.13 | 1.25 | 1.26 |
| Deuteronomy 32 | 14 | 0.60 | 0.65 | 0.65 |
| Psalm 82 | 1 | 1.01 | 1.03 | 1.03 |
| Isaiah 6 | 12 | 1.01 | 1.04 | 1.05 |
| John 1 | 33 | 1.04 | 1.13 | 1.19 |
| John 10 | 1 | 0.92 | 1.78 | 2.21 |
| Acts 2 | 48 | 2.65 | 2.72 | 2.79 |
| Revelation 12 | 2 | 0.57 | 0.60 | 0.62 |
| Genesis 1:1 | 13 | 2.49 | 2.56 | 2.58 |
| John 10:30-38 | 1 | 0.88 | 0.92 | 0.95 |

## Storage and verification

Run `python tools/benchmark_ckl_storage.py`. In one local run, loading the JSON library took 9,718 ms against 15 ms to open the SQLite library. Peak traced Python allocation during initialization was 107,098 KiB and 310 KiB respectively. These measurements exclude application startup and provider verification. Median keyword lookup took 339 ms for JSON and 33 ms for SQLite.

The Scripture query unions three book-filtered tables and sorts by object ID and reference text. Python checks overlap before hydrating matching objects and calculating scores. Genesis 6 returned seven objects and took about as long as Genesis 1 with 21. Matching object count alone is a poor predictor of latency.

The shared provider calculates inventory and manifest identity before checking its verified repository cache. It coalesces concurrent construction and content-signature work. Vercel checks the packaged index against required identity metadata. Any optimization here must exercise stale files, changed manifests, replaced databases and concurrent first access.

## Proposed sequence subject to owner approval

1. CKP2 — test indexed overlap filtering. Require identical ordered results, scores and coverage across book, chapter, cross-chapter, verse and range queries. Compare plans and p95 with uncapped output.
2. CKP3 — profile repeated provider acquisition within requests. Require all existing corruption, staleness and concurrency checks to pass.
3. CKP4 — instrument Explorer domain services and bridge projection independently before selecting cache boundaries. Verify complete serialized responses and reviewed identities.
4. CKP5 — measure category filtering, pagination and browser painting across corpus sizes. Require identical page membership, offline availability and private-data boundaries.

## Outstanding measurements

This initial repository baseline does not establish end-to-end bottleneck rankings. Application cold starts, provider verification, SQL row visits and plans, synthetic scale trials, route-level projection and serialization, browser timings and container measurements remain outstanding.
