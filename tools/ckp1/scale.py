"""Build and query disposable synthetic indexes using the production SQLite writer."""

import concurrent.futures
import json
import resource
import statistics
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

from bhf_web.services.narrative_explorer import NarrativeExplorerService
from bhf_web.services.unified_research import UnifiedResearchService
from framework.canonical_library.database_builder import _write_database
from framework.canonical_library.loader import CanonicalLibrary
from framework.canonical_library.sqlite_repository import (
    SQLiteCanonicalLibrary,
    SQLiteCanonicalRepository,
)


def rss_mb():
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        value /= 1024 * 1024
    else:
        value /= 1024
    return round(value, 2)


def measure_ms(fn):
    start = time.perf_counter()
    result = fn()
    return round((time.perf_counter() - start) * 1000, 3), result


def timed_samples(fn, count):
    first_ms, first_result = measure_ms(fn)
    samples = []
    result = first_result
    for _ in range(count):
        elapsed, result = measure_ms(fn)
        samples.append(elapsed)
    return {
        "first_ms": first_ms,
        "median_ms": round(statistics.median(samples), 3),
        "p95_ms": round(sorted(samples)[-1], 3),
        "samples_ms": samples,
    }, result


def main():
    factor = int(sys.argv[1])
    if factor not in (1, 2, 5, 10):
        raise ValueError("Expected scale factor 1, 2, 5 or 10")
    study_db_path = sys.argv[2]
    lib = CanonicalLibrary().load()
    original = list(lib.objects_by_id.values())
    for n in range(1, factor):
        for item in original:
            replica = replace(item, id=f"ckp1-{n}-{item.id}")
            lib.objects_by_id[replica.id] = replica
    with tempfile.TemporaryDirectory(prefix="ckp1-synthetic-") as directory:
        path = Path(directory) / "synthetic.sqlite"
        started = time.perf_counter()
        _write_database(
            path,
            library=lib,
            inventory_fingerprint="synthetic",
            manifest_fingerprint="synthetic",
            source_inventory_signature="synthetic",
        )
        build_seconds = round(time.perf_counter() - started, 3)
        print(
            json.dumps(
                {
                    "factor": factor,
                    "objects": len(lib.objects_by_id),
                    "build_seconds": build_seconds,
                    "database_bytes": path.stat().st_size,
                    "rss_after_build_mb": rss_mb(),
                }
            ),
            flush=True,
        )

        repository = SQLiteCanonicalRepository(path, read_only=True)
        try:
            verify_mmap = min(path.stat().st_size, 128 * 1024 * 1024)
            verify_timing, _ = timed_samples(
                lambda: repository.verify(
                    root=None,
                    compare_fingerprint=False,
                    mmap_size_bytes=verify_mmap,
                    integrity_mode="quick",
                ),
                3,
            )
        finally:
            repository.close()
        print(
            json.dumps({"factor": factor, "verify_quick": verify_timing}),
            flush=True,
        )

        readiness_ms, runtime = measure_ms(
            lambda: SQLiteCanonicalLibrary.from_path(path)
        )
        service = NarrativeExplorerService(
            study_db_path=study_db_path, canonical_library_provider=lambda: runtime
        )
        research = UnifiedResearchService(
            narrative_service=service,
            study_db_path=study_db_path,
            editorial_preview_enabled=False,
        )

        def lookup():
            return runtime.retrieve_by_scripture_reference(
                "Genesis 6", limit=sys.maxsize
            )

        def project():
            return service.build("Genesis", 6)

        lookup_timing, lookup_result = timed_samples(lookup, 5)
        project_timing, project_result = timed_samples(project, 5)
        project_bytes = len(
            json.dumps(project_result, ensure_ascii=False, separators=(",", ":"))
        )
        research_cold_timing, research_page = timed_samples(
            lambda: research.search(scope="all", limit=20), 3
        )
        research_warm_timing, _ = timed_samples(
            lambda: research.search(scope="all", limit=20), 5
        )
        research_query_timing, _ = timed_samples(
            lambda: research.search(scope="all", query="covenant", limit=20), 3
        )
        next_cursor = research_page.get("pagination", {}).get("next_cursor") or ""
        research_page_timing, _ = timed_samples(
            lambda: research.search(scope="all", limit=20, cursor=next_cursor), 3
        )
        print(
            json.dumps(
                {
                    "factor": factor,
                    "readiness_ms": readiness_ms,
                    "lookup_matches": len(lookup_result),
                    "lookup": lookup_timing,
                    "projection_items": len(project_result.get("items", [])),
                    "projection_bytes": project_bytes,
                    "projection": project_timing,
                    "research_catalogue_cold": research_cold_timing,
                    "research_warm": research_warm_timing,
                    "research_query": research_query_timing,
                    "research_next_page": research_page_timing,
                    "research_total_matching_records": research_page.get(
                        "total_matching_records"
                    ),
                }
            ),
            flush=True,
        )

        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            concurrent_start = time.perf_counter()
            project_wall = list(
                pool.map(
                    lambda _: measure_ms(project)[0],
                    range(4),
                )
            )
            print(
                json.dumps(
                    {
                        "factor": factor,
                        "concurrent_projection_4": project_wall,
                        "concurrent_projection_wall_ms": round(
                            (time.perf_counter() - concurrent_start) * 1000, 3
                        ),
                    }
                ),
                flush=True,
            )
            research_start = time.perf_counter()
            research_wall = list(
                pool.map(
                    lambda _: measure_ms(
                        lambda: research.search(scope="all", limit=20)
                    )[0],
                    range(4),
                )
            )
            print(
                json.dumps(
                    {
                        "factor": factor,
                        "concurrent_research_4": research_wall,
                        "concurrent_research_wall_ms": round(
                            (time.perf_counter() - research_start) * 1000, 3
                        ),
                    }
                ),
                flush=True,
            )
        print(json.dumps({"factor": factor, "rss_mb": rss_mb()}), flush=True)
        runtime.close()


if __name__ == "__main__":
    main()
