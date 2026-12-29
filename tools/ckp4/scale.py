"""Measure CKP4 Research Library performance at synthetic corpus scales.

Usage: python tools/ckp4/scale.py <1|2|5|10> [study_db_path]

Only the canonical CKL catalogue is scaled (matching the CKP1 synthetic
benchmark), while the study database and Naked Bible public dataset stay at
their real size.  The synthetic SQLite database is disposable.
"""

from __future__ import annotations

import argparse
import base64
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
from bhf_web.settings import STUDY_DB_PATH
from framework.canonical_library.database_builder import _write_database
from framework.canonical_library.loader import CanonicalLibrary
from framework.canonical_library.sqlite_repository import SQLiteCanonicalLibrary


def rss_mb() -> float:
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


def p95(values: list[float]) -> float:
    ordered = sorted(values)
    position = max(0, min(len(ordered) - 1, (95 * len(ordered) + 99) // 100 - 1))
    return round(ordered[position], 3)


def timing_summary(fn, *, warmups: int = 1, samples: int = 20) -> tuple[dict, object]:
    for _ in range(warmups):
        fn()
    timings: list[float] = []
    result = None
    for _ in range(samples):
        elapsed, result = measure_ms(fn)
        timings.append(elapsed)
    return {
        "median_ms": round(statistics.median(timings), 3),
        "p95_ms": p95(timings),
        "min_ms": round(min(timings), 3),
        "max_ms": round(max(timings), 3),
        "samples": samples,
        "samples_ms": timings,
    }, result


def cursor_at(cursor: str, offset: int) -> str:
    raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
    data = json.loads(raw)
    data["offset"] = offset
    encoded = json.dumps(data, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(encoded).decode().rstrip("=")


def index_stats(service: UnifiedResearchService) -> dict:
    index = getattr(service, "_catalogue_index", None)
    if index is None:
        return {}
    stats: dict[str, object] = {
        "records": index.record_count,
        "all_facets_built": bool(index.all_facets),
        "source_counts": len(index.all_source_counts),
        "filter_index_built": index.filter_index is not None,
        "searchable_texts_built": index.searchable_texts_cache is not None,
        "reference_index_built": index.reference_index is not None,
        "scope_facets_entries": len(index.scope_facets_cache),
    }
    texts = index.searchable_texts_cache
    if texts is not None:
        stats["searchable_texts_characters"] = sum(len(text) for text in texts)
        stats["searchable_texts_approx_mb"] = round(
            (sum(len(text.encode("utf-8")) for text in texts) + len(texts) * 49) / (1024 * 1024),
            2,
        )
    if index.filter_index is not None:
        filter_index = index.filter_index
        stats["filter_postings"] = {
            "subjects": sum(len(value) for value in filter_index.subjects.values()),
            "sources": sum(len(value) for value in filter_index.sources.values()),
            "evidence": sum(len(value) for value in filter_index.evidence.values()),
            "collection": sum(len(value) for value in filter_index.collection.values()),
            "community_review": len(filter_index.community_review),
            "review_status": sum(len(value) for value in filter_index.review_status.values()),
            "content_status": sum(len(value) for value in filter_index.content_status.values()),
            "publication_status": sum(len(value) for value in filter_index.publication_status.values()),
        }
    if index.reference_index is not None:
        reference_index = index.reference_index
        stats["reference_index"] = {
            "books": len(reference_index.all_records),
            "all_record_postings": sum(len(value) for value in reference_index.all_records.values()),
            "book_any_postings": sum(len(value) for value in reference_index.any_record.values()),
            "intervals": sum(len(value) for value in reference_index.intervals.values()),
        }
    return stats


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("factor", type=int, choices=(1, 2, 5, 10))
    parser.add_argument("study_db_path", nargs="?", default=None)
    args = parser.parse_args()
    factor = args.factor
    study_db_path = str(args.study_db_path or STUDY_DB_PATH)

    lib = CanonicalLibrary().load()
    original = list(lib.objects_by_id.values())
    for n in range(1, factor):
        for item in original:
            replica = replace(item, id=f"ckp1-{n}-{item.id}")
            lib.objects_by_id[replica.id] = replica

    with tempfile.TemporaryDirectory(prefix="ckp4-synthetic-") as directory:
        path = Path(directory) / "synthetic.sqlite"
        build_start = time.perf_counter()
        _write_database(
            path,
            library=lib,
            inventory_fingerprint="synthetic",
            manifest_fingerprint="synthetic",
            source_inventory_signature="synthetic",
        )
        build_seconds = round(time.perf_counter() - build_start, 3)
        build_event = {
            "factor": factor,
            "objects": len(lib.objects_by_id),
            "build_seconds": build_seconds,
            "database_bytes": path.stat().st_size,
            "rss_after_build_mb": rss_mb(),
        }
        print(json.dumps(build_event), flush=True)

        readiness_ms, runtime = measure_ms(lambda: SQLiteCanonicalLibrary.from_path(path))
        narrative = NarrativeExplorerService(
            study_db_path=study_db_path,
            canonical_library_provider=lambda: runtime,
        )
        service = UnifiedResearchService(
            narrative_service=narrative,
            study_db_path=study_db_path,
            editorial_preview_enabled=False,
        )

        cold_ms, base_payload = measure_ms(
            lambda: service.search(scope="all", limit=20)
        )
        total_records = int(base_payload.get("total_matching_records") or base_payload.get("known_matching_records") or 0)
        print(
            json.dumps(
                {
                    "factor": factor,
                    "readiness_ms": readiness_ms,
                    "cold_catalogue_init_ms": cold_ms,
                    "cold_records": base_payload.get("known_matching_records"),
                    "research_total_matching_records": total_records,
                    "rss_after_cold_mb": rss_mb(),
                }
            ),
            flush=True,
        )

        warm_summary, _ = timing_summary(
            lambda: service.search(scope="all", limit=20), warmups=2, samples=30
        )
        print(json.dumps({"factor": factor, "warm_unfiltered": warm_summary}), flush=True)

        text_init_ms, text_payload = measure_ms(
            lambda: service.search(scope="all", query="covenant", limit=10)
        )
        text_summary, _ = timing_summary(
            lambda: service.search(scope="all", query="covenant", limit=10),
            warmups=1,
            samples=30,
        )
        print(
            json.dumps(
                {
                    "factor": factor,
                    "text_index_init_ms": text_init_ms,
                    "text_warm": text_summary,
                    "text_known": text_payload.get("known_matching_records"),
                }
            ),
            flush=True,
        )

        nomatch_summary, _ = timing_summary(
            lambda: service.search(scope="all", query="ckp4NoSuchTerm", limit=10),
            warmups=1,
            samples=20,
        )
        print(json.dumps({"factor": factor, "text_no_match": nomatch_summary}), flush=True)

        reference_init_ms, reference_payload = measure_ms(
            lambda: service.search(scope="all", reference="Genesis 6:1-22", limit=10)
        )
        reference_summary, _ = timing_summary(
            lambda: service.search(scope="all", reference="Genesis 6:1-22", limit=10),
            warmups=1,
            samples=20,
        )
        print(
            json.dumps(
                {
                    "factor": factor,
                    "reference_index_init_ms": reference_init_ms,
                    "reference_warm": reference_summary,
                    "reference_known": reference_payload.get("known_matching_records"),
                }
            ),
            flush=True,
        )

        filter_init_ms, combined_payload = measure_ms(
            lambda: service.search(
                scope="all",
                query="covenant",
                subject="themes_biblical_connections",
                source="canonical_knowledge_library",
                limit=10,
            )
        )
        combined_summary, _ = timing_summary(
            lambda: service.search(
                scope="all",
                query="covenant",
                subject="themes_biblical_connections",
                source="canonical_knowledge_library",
                limit=10,
            ),
            warmups=1,
            samples=20,
        )
        combined_no_query_summary, _ = timing_summary(
            lambda: service.search(
                scope="all",
                subject="biblical_geography",
                source="biblical_geography",
                limit=10,
            ),
            warmups=1,
            samples=20,
        )
        combined_reference_summary, _ = timing_summary(
            lambda: service.search(
                scope="all",
                reference="Genesis 6:1-22",
                subject="biblical_narrative",
                limit=10,
            ),
            warmups=1,
            samples=20,
        )
        print(
            json.dumps(
                {
                    "factor": factor,
                    "filter_index_init_ms": filter_init_ms,
                    "combined_filters": {
                        "query_subject_source": combined_summary,
                        "known": combined_payload.get("known_matching_records"),
                        "subject_source": combined_no_query_summary,
                        "reference_subject": combined_reference_summary,
                    },
                }
            ),
            flush=True,
        )

        base_cursor = base_payload.get("pagination", {}).get("next_cursor")
        deep_summary: dict[str, object] = {}
        if base_cursor:
            offsets = sorted({50, max(0, total_records // 2), max(0, total_records - 25)})
            for offset in offsets:
                cursor = cursor_at(base_cursor, offset)
                summary, payload = timing_summary(
                    lambda cursor=cursor: service.search(scope="all", limit=20, cursor=cursor),
                    warmups=1,
                    samples=10,
                )
                deep_summary[str(offset)] = {
                    **summary,
                    "returned_records": payload.get("returned_records"),
                    "offset": payload.get("pagination", {}).get("offset"),
                }
        print(json.dumps({"factor": factor, "deep_pagination": deep_summary}), flush=True)

        # Concurrency: mix warm unfiltered, text, reference, and combined-filter reads.
        jobs = [
            {"scope": "all", "limit": 20, "query": "covenant"},
            {"scope": "all", "limit": 20, "reference": "Genesis 6:1-22"},
            {
                "scope": "all",
                "limit": 20,
                "query": "covenant",
                "subject": "themes_biblical_connections",
                "source": "canonical_knowledge_library",
            },
            {"scope": "all", "limit": 20},
        ]

        def run_job(index: int) -> tuple[float, bool]:
            started = time.perf_counter()
            try:
                service.search(**jobs[index % len(jobs)])
                return round((time.perf_counter() - started) * 1000, 3), True
            except Exception:  # noqa: BLE001 - benchmark reports errors instead of hiding them
                return round((time.perf_counter() - started) * 1000, 3), False

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            concurrent_start = time.perf_counter()
            concurrent_results = list(pool.map(run_job, range(32)))
            concurrent_wall_ms = round((time.perf_counter() - concurrent_start) * 1000, 3)
        concurrent_timings = [elapsed for elapsed, _ok in concurrent_results]
        print(
            json.dumps(
                {
                    "factor": factor,
                    "concurrency": {
                        "workers": 8,
                        "requests": len(concurrent_results),
                        "errors": sum(0 if ok else 1 for _elapsed, ok in concurrent_results),
                        "wall_ms": concurrent_wall_ms,
                        "median_ms": round(statistics.median(concurrent_timings), 3),
                        "p95_ms": p95(concurrent_timings),
                        "max_ms": round(max(concurrent_timings), 3),
                    },
                }
            ),
            flush=True,
        )

        stats = index_stats(service)
        print(
            json.dumps(
                {
                    "factor": factor,
                    "index_stats": stats,
                    "rss_final_mb": rss_mb(),
                    "database_bytes": path.stat().st_size,
                }
            ),
            flush=True,
        )
        runtime.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
