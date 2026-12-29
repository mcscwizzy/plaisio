"""Measure CKP5 database, service, projection, concurrency, and memory scaling.

Usage:
  python tools/ckp5/scale.py <1|2|5|10> [--study-db PATH] [--json-output PATH]

The database build runs in a child process so database construction memory is
reported separately from runtime service memory.
"""

from __future__ import annotations

import argparse
import base64
import concurrent.futures
import gc
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Any


SCRIPT_PATH = Path(__file__).resolve()
REPOSITORY_ROOT = SCRIPT_PATH.parents[2]


def _ru_maxrss_mb(value: int) -> float:
    if sys.platform == "darwin":
        return round(value / (1024 * 1024), 2)
    return round(value / 1024, 2)


def peak_rss_mb() -> float:
    import resource

    return _ru_maxrss_mb(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


def current_rss_mb(pid: int | None = None) -> float:
    target = os.getpid() if pid is None else pid
    try:
        output = subprocess.check_output(
            ["ps", "-o", "rss=", "-p", str(target)],
            text=True,
            timeout=5,
        ).strip()
        if output:
            return round(int(output.split()[0]) / 1024, 2)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return peak_rss_mb()


def p95(values: list[float]) -> float:
    ordered = sorted(values)
    position = max(0, min(len(ordered) - 1, (95 * len(ordered) + 99) // 100 - 1))
    return round(ordered[position], 3)


def measure_ms(fn):
    started = time.perf_counter()
    result = fn()
    return round((time.perf_counter() - started) * 1000, 3), result


def timing_summary(fn, *, warmups: int = 1, samples: int = 20) -> tuple[dict[str, Any], Any]:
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


def build_synthetic_database(factor: int, output: Path) -> dict[str, Any]:
    from framework.canonical_library.database_builder import _write_database, verify_database
    from framework.canonical_library.loader import CanonicalLibrary

    library = CanonicalLibrary().load()
    original = list(library.objects_by_id.values())
    for repetition in range(1, factor):
        for item in original:
            replica = replace(item, id=f"ckp5-{repetition}-{item.id}")
            library.objects_by_id[replica.id] = replica
    started = time.perf_counter()
    _write_database(
        output,
        library=library,
        inventory_fingerprint="synthetic",
        manifest_fingerprint="synthetic",
        source_inventory_signature="synthetic",
    )
    build_seconds = round(time.perf_counter() - started, 3)
    build_peak = peak_rss_mb()
    report = verify_database(output, compare_fingerprint=False, integrity_mode="quick")
    return {
        "factor": factor,
        "objects": len(library.objects_by_id),
        "build_seconds": build_seconds,
        "database_bytes": output.stat().st_size,
        "build_peak_rss_mb": build_peak,
        "build_retained_rss_mb": current_rss_mb(),
        "verify_object_count": report["object_count"],
    }


def cold_start_child() -> int:
    process_started = time.perf_counter()
    from fastapi.testclient import TestClient

    import_started = time.perf_counter()
    from bhf_web.app import app

    import_ms = round((time.perf_counter() - import_started) * 1000, 3)
    with TestClient(app) as client:
        health_started = time.perf_counter()
        response = client.get("/api/health")
        health_ms = round((time.perf_counter() - health_started) * 1000, 3)
    total_ms = round((time.perf_counter() - process_started) * 1000, 3)
    print(
        json.dumps(
            {
                "status_code": response.status_code,
                "import_ms": import_ms,
                "health_ms": health_ms,
                "startup_total_ms": total_ms,
                "peak_rss_mb": peak_rss_mb(),
                "retained_rss_mb": current_rss_mb(),
            }
        ),
        flush=True,
    )
    return 0 if response.status_code == 200 else 1


def measure_cold_start(database: Path, study_db: Path) -> dict[str, Any]:
    environment = os.environ.copy()
    environment.update(
        {
            "PYTHONPATH": str(REPOSITORY_ROOT),
            "BHF_CKL_BACKEND": "sqlite",
            "BHF_CKL_DATABASE_PATH": str(database),
            "BHF_CKL_STALE_DATABASE_POLICY": "ignore",
            "BHF_DATA_DIR": str(study_db.parent),
            "BHF_STUDY_DB_PATH": str(study_db),
        }
    )
    completed = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--cold-start-child"],
        cwd=str(REPOSITORY_ROOT),
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"cold start child failed ({completed.returncode}): {completed.stderr[-1000:]}"
        )
    lines = [line for line in completed.stdout.splitlines() if line.strip()]
    if not lines:
        raise RuntimeError("cold start child produced no JSON output")
    return json.loads(lines[-1])


def index_stats(service: Any) -> dict[str, Any]:
    index = getattr(service, "_catalogue_index", None)
    if index is None:
        return {}
    stats: dict[str, Any] = {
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
            (sum(len(text.encode("utf-8")) for text in texts) + len(texts) * 49)
            / (1024 * 1024),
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
    if "--cold-start-child" in sys.argv:
        return cold_start_child()

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("factor", type=int, choices=(1, 2, 5, 10))
    parser.add_argument("--study-db", default=None)
    parser.add_argument("--json-output", default=None)
    args = parser.parse_args()
    factor = args.factor

    from bhf_web.services.narrative_explorer import NarrativeExplorerService
    from bhf_web.services.unified_research import UnifiedResearchService
    from bhf_web.settings import STUDY_DB_PATH
    from framework.canonical_library.database_builder import verify_database
    from framework.canonical_library.sqlite_repository import SQLiteCanonicalLibrary

    study_db = Path(args.study_db or STUDY_DB_PATH).resolve()
    runtime_baseline_rss = current_rss_mb()
    runtime_peak_before = peak_rss_mb()

    with tempfile.TemporaryDirectory(prefix="ckp5-scale-") as directory:
        database = Path(directory) / "synthetic.sqlite"
        build_completed = subprocess.run(
            [
                sys.executable,
                str(SCRIPT_PATH),
                "--build-child",
                str(factor),
                str(database),
            ],
            cwd=str(REPOSITORY_ROOT),
            env={**os.environ, "PYTHONPATH": str(REPOSITORY_ROOT)},
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
        if build_completed.returncode != 0:
            raise RuntimeError(
                f"build child failed ({build_completed.returncode}): "
                f"{build_completed.stderr[-1000:]}"
            )
        build_lines = [line for line in build_completed.stdout.splitlines() if line.strip()]
        build_report = json.loads(build_lines[-1])

        cold_start = measure_cold_start(database, study_db)

        verify_samples: list[float] = []
        for _ in range(3):
            verify_ms, _ = measure_ms(
                lambda: verify_database(
                    database,
                    compare_fingerprint=False,
                    integrity_mode="quick",
                )
            )
            verify_samples.append(verify_ms)
        full_verify_ms, _ = measure_ms(
            lambda: verify_database(
                database,
                compare_fingerprint=False,
                integrity_mode="full",
            )
        )

        readiness_ms, runtime = measure_ms(lambda: SQLiteCanonicalLibrary.from_path(database))
        narrative = NarrativeExplorerService(
            study_db_path=study_db,
            canonical_library_provider=lambda: runtime,
        )
        service = UnifiedResearchService(
            narrative_service=narrative,
            study_db_path=str(study_db),
            editorial_preview_enabled=False,
        )

        rss_after_open = current_rss_mb()

        scripture_first_ms, scripture_first_result = measure_ms(
            lambda: runtime.retrieve_by_scripture_reference("Genesis 6", limit=sys.maxsize)
        )
        scripture_warm, _ = timing_summary(
            lambda: runtime.retrieve_by_scripture_reference("Genesis 6", limit=sys.maxsize),
            warmups=1,
            samples=15,
        )

        cold_research_ms, base_payload = measure_ms(
            lambda: service.search(scope="all", limit=20)
        )
        total_records = int(
            base_payload.get("total_matching_records")
            or base_payload.get("known_matching_records")
            or 0
        )
        rss_after_cold = current_rss_mb()

        warm_unfiltered, _ = timing_summary(
            lambda: service.search(scope="all", limit=20), warmups=2, samples=20
        )
        text_init_ms, text_payload = measure_ms(
            lambda: service.search(scope="all", query="covenant", limit=10)
        )
        warm_text, _ = timing_summary(
            lambda: service.search(scope="all", query="covenant", limit=10),
            warmups=1,
            samples=20,
        )
        no_match, _ = timing_summary(
            lambda: service.search(scope="all", query="ckp5NoSuchTerm", limit=10),
            warmups=1,
            samples=10,
        )
        reference_init_ms, reference_payload = measure_ms(
            lambda: service.search(scope="all", reference="Genesis 6:1-22", limit=10)
        )
        warm_reference, _ = timing_summary(
            lambda: service.search(scope="all", reference="Genesis 6:1-22", limit=10),
            warmups=1,
            samples=20,
        )
        combined_init_ms, combined_payload = measure_ms(
            lambda: service.search(
                scope="all",
                query="covenant",
                subject="themes_biblical_connections",
                source="canonical_knowledge_library",
                limit=10,
            )
        )
        warm_combined, _ = timing_summary(
            lambda: service.search(
                scope="all",
                query="covenant",
                subject="themes_biblical_connections",
                source="canonical_knowledge_library",
                limit=10,
            ),
            warmups=1,
            samples=10,
        )

        next_cursor = base_payload.get("pagination", {}).get("next_cursor")
        deep_pagination: dict[str, Any] = {}
        if next_cursor and total_records > 20:
            offsets = sorted({50, max(0, total_records // 2), max(0, total_records - 25)})
            for offset in offsets:
                cursor = cursor_at(next_cursor, offset)
                summary, payload = timing_summary(
                    lambda cursor=cursor: service.search(
                        scope="all", limit=20, cursor=cursor
                    ),
                    warmups=1,
                    samples=5,
                )
                deep_pagination[str(offset)] = {
                    **summary,
                    "returned_records": payload.get("returned_records"),
                    "offset": payload.get("pagination", {}).get("offset"),
                }

        rss_after_warm = current_rss_mb()

        projection_first_ms, projection_first_result = measure_ms(
            lambda: narrative.build("Genesis", 6)
        )
        projection_summary, projection_result = timing_summary(
            lambda: narrative.build("Genesis", 6), warmups=1, samples=5
        )
        projection_bytes = len(
            json.dumps(projection_result, ensure_ascii=False, separators=(",", ":"))
        )
        rss_after_projection = current_rss_mb()

        research_jobs = (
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
        )

        def research_job(index: int) -> tuple[float, bool]:
            started = time.perf_counter()
            try:
                service.search(**research_jobs[index % len(research_jobs)])
                return round((time.perf_counter() - started) * 1000, 3), True
            except Exception:  # noqa: BLE001 - keep errors visible in benchmark output
                return round((time.perf_counter() - started) * 1000, 3), False

        def projection_job(_index: int) -> tuple[float, bool]:
            started = time.perf_counter()
            try:
                narrative.build("Genesis", 6)
                return round((time.perf_counter() - started) * 1000, 3), True
            except Exception:  # noqa: BLE001 - keep errors visible in benchmark output
                return round((time.perf_counter() - started) * 1000, 3), False

        concurrency: dict[str, Any] = {}
        for workers in (1, 2, 4, 8, 16):
            sequence = ["research", "projection"] * 8
            with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
                start_wall = time.perf_counter()
                futures = [
                    pool.submit(
                        research_job if kind == "research" else projection_job, index
                    )
                    for index, kind in enumerate(sequence)
                ]
                results = [future.result() for future in futures]
                wall_ms = round((time.perf_counter() - start_wall) * 1000, 3)
            research_times = [
                elapsed
                for (elapsed, _ok), kind in zip(results, sequence)
                if kind == "research"
            ]
            projection_times = [
                elapsed
                for (elapsed, _ok), kind in zip(results, sequence)
                if kind == "projection"
            ]
            all_times = [elapsed for elapsed, _ok in results]
            concurrency[str(workers)] = {
                "workers": workers,
                "requests": len(results),
                "research_requests": len(research_times),
                "projection_requests": len(projection_times),
                "errors": sum(0 if ok else 1 for _elapsed, ok in results),
                "wall_ms": wall_ms,
                "throughput_rps": round(len(results) / (wall_ms / 1000), 3)
                if wall_ms
                else 0.0,
                "median_ms": round(statistics.median(all_times), 3),
                "p95_ms": p95(all_times),
                "max_ms": round(max(all_times), 3),
                "research_median_ms": round(statistics.median(research_times), 3),
                "research_p95_ms": p95(research_times),
                "projection_median_ms": round(statistics.median(projection_times), 3),
                "projection_p95_ms": p95(projection_times),
            }
        rss_after_concurrency = current_rss_mb()
        runtime_peak = peak_rss_mb()

        stats = index_stats(service)
        retained_peak = peak_rss_mb()

        del service
        del narrative
        runtime.close()
        del runtime
        gc.collect()
        rss_after_close = current_rss_mb()

        report = {
            "factor": factor,
            "study_db": str(study_db),
            "database": {
                "object_count": build_report["objects"],
                "size_bytes": database.stat().st_size,
                "size_mb": round(database.stat().st_size / (1024 * 1024), 2),
                "build_seconds": build_report["build_seconds"],
                "build_peak_rss_mb": build_report["build_peak_rss_mb"],
                "build_retained_rss_mb": build_report["build_retained_rss_mb"],
                "verify_object_count": build_report["verify_object_count"],
            },
            "verify": {
                "quick_median_ms": round(statistics.median(verify_samples), 3),
                "quick_p95_ms": p95(verify_samples),
                "quick_samples_ms": verify_samples,
                "full_ms": full_verify_ms,
            },
            "cold_start": cold_start,
            "readiness_ms": readiness_ms,
            "memory": {
                "runtime_baseline_rss_mb": runtime_baseline_rss,
                "runtime_peak_before_service_mb": runtime_peak_before,
                "rss_after_open_mb": rss_after_open,
                "rss_after_cold_research_mb": rss_after_cold,
                "rss_after_warm_research_mb": rss_after_warm,
                "rss_after_projection_mb": rss_after_projection,
                "rss_after_concurrency_mb": rss_after_concurrency,
                "runtime_peak_rss_mb": runtime_peak,
                "runtime_retained_rss_mb": retained_peak,
                "rss_after_close_mb": rss_after_close,
            },
            "scripture": {
                "first_lookup_ms": scripture_first_ms,
                "matches": len(scripture_first_result),
                "warm_lookup": scripture_warm,
            },
            "research": {
                "cold_catalogue_init_ms": cold_research_ms,
                "total_matching_records": total_records,
                "warm_unfiltered": warm_unfiltered,
                "text_index_init_ms": text_init_ms,
                "warm_text": warm_text,
                "text_known": text_payload.get("known_matching_records"),
                "text_no_match": no_match,
                "reference_index_init_ms": reference_init_ms,
                "warm_reference": warm_reference,
                "reference_known": reference_payload.get("known_matching_records"),
                "filter_index_init_ms": combined_init_ms,
                "warm_combined": warm_combined,
                "combined_known": combined_payload.get("known_matching_records"),
                "deep_pagination": deep_pagination,
            },
            "projection": {
                "first_ms": projection_first_ms,
                "items": len(projection_first_result.get("items", [])),
                "bytes": projection_bytes,
                "warm": projection_summary,
            },
            "concurrency": concurrency,
            "index_stats": stats,
        }
        if args.json_output:
            output = Path(args.json_output)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
        print(json.dumps(report, indent=2, sort_keys=True), flush=True)
    return 0


if __name__ == "__main__":
    if "--build-child" in sys.argv:
        build_parser = argparse.ArgumentParser()
        build_parser.add_argument("--build-child", action="store_true")
        build_parser.add_argument("factor", type=int, choices=(1, 2, 5, 10))
        build_parser.add_argument("output")
        build_args = build_parser.parse_args()
        print(
            json.dumps(
                build_synthetic_database(build_args.factor, Path(build_args.output)),
                sort_keys=True,
            ),
            flush=True,
        )
        raise SystemExit(0)
    raise SystemExit(main())
