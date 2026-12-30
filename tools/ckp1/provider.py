"""Measure CKL provider initialization and source-verification overhead."""

import collections
import json
import os
import statistics
import time
from pathlib import Path

from framework.canonical_library import CKLRepositoryConfig
from framework.canonical_library.database_builder import (
    build_database,
    index_inventory_fingerprint,
    manifest_fingerprint,
)
from framework.canonical_library.retrieval.indexer import (
    inventory_content_signature,
    inventory_signature,
)
from framework.canonical_library.sqlite_repository import (
    SQLiteCanonicalLibrary,
    SQLiteCanonicalRepository,
)


def samples(fn, count=7):
    fn()
    values = []
    for _ in range(count):
        start = time.perf_counter()
        fn()
        values.append(round((time.perf_counter() - start) * 1000, 3))
    return {
        "median_ms": round(statistics.median(values), 3),
        "p95_ms": round(sorted(values)[-1], 3),
        "min_ms": min(values),
        "max_ms": max(values),
        "samples_ms": values,
    }


def main():
    root = Path("framework/canonical_library").resolve()
    database = Path(os.environ["BHF_CKL_DATABASE_PATH"]).resolve()
    if not database.is_file():
        build_database(root, database)
    config = CKLRepositoryConfig(
        backend="sqlite",
        database_path=str(database),
        json_root=str(root),
        stale_database_policy="error",
        read_only=True,
    )

    print(
        json.dumps(
            {
                "json_root": str(root),
                "json_files": sum(
                    1
                    for path in root.rglob("*.json")
                    if path.name != "manifest.json" and "schema" not in path.parts
                ),
                "database": str(database),
                "database_bytes": database.stat().st_size,
            }
        ),
        flush=True,
    )
    for label, fn in (
        ("inventory_signature", lambda: inventory_signature(root)),
        ("manifest_fingerprint", lambda: manifest_fingerprint(root)),
        (
            "inventory_content_signature",
            lambda: inventory_content_signature(root),
        ),
        (
            "index_inventory_fingerprint",
            lambda: index_inventory_fingerprint(database, root=root),
        ),
    ):
        print(json.dumps({"measure": label, **samples(fn)}), flush=True)

    repository = SQLiteCanonicalRepository(database, read_only=True)
    try:
        verify_mmap = min(database.stat().st_size, 128 * 1024 * 1024)
        print(
            json.dumps(
                {
                    "measure": "repository_verify_quick",
                    **samples(
                        lambda: repository.verify(
                            root=root,
                            compare_fingerprint=False,
                            mmap_size_bytes=verify_mmap,
                            integrity_mode="quick",
                        )
                    ),
                }
            ),
            flush=True,
        )
        start = time.perf_counter()
        library = SQLiteCanonicalLibrary(repository, root=root)
        print(
            json.dumps(
                {
                    "measure": "sqlite_library_readiness_ms",
                    "ms": round((time.perf_counter() - start) * 1000, 3),
                }
            ),
            flush=True,
        )
        del library
    finally:
        repository.close()

    # Capture production provider spans for one cold initialization.
    os.environ["BHF_COLD_START_DIAGNOSTICS"] = "1"
    from bhf_web import cold_start_diagnostics as diagnostics

    stages: dict[str, list[float]] = collections.defaultdict(list)

    def record(event, **fields):
        if event == "stage_complete":
            stages[fields["stage"]].append(fields["elapsed_ms"])

    diagnostics._emit = record
    from bhf_web.services.ckl_provider import VerifiedCKLProvider

    provider = VerifiedCKLProvider(config_provider=lambda: config)
    start = time.perf_counter()
    provider.get_library()
    cold_ms = (time.perf_counter() - start) * 1000
    print(
        json.dumps(
            {
                "provider_cold_ms": round(cold_ms, 3),
                "stages": {
                    key: round(sum(values), 3) for key, values in stages.items()
                },
                "metrics": provider.snapshot(),
            }
        ),
        flush=True,
    )

    stages.clear()
    warm_times = []
    for _ in range(100):
        start = time.perf_counter()
        provider.get_library()
        warm_times.append(round((time.perf_counter() - start) * 1000, 3))
    print(
        json.dumps(
            {
                "provider_warm_100": {
                    "median_ms": round(statistics.median(warm_times), 3),
                    "p95_ms": sorted(warm_times)[94],
                    "max_ms": max(warm_times),
                    "samples_ms": warm_times[:10],
                },
                "stages": {
                    key: round(sum(values), 3) for key, values in stages.items()
                },
                "metrics": provider.snapshot(),
            }
        ),
        flush=True,
    )
    provider.close()


if __name__ == "__main__":
    main()
