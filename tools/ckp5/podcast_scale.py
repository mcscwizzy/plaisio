"""Isolated synthetic podcast-observation growth scenario for Research Library.

Usage:
  python tools/ckp5/podcast_scale.py <1|2|5|10> [--ckl-db PATH] [--study-db PATH]

The CKL corpus and study database stay at current size. Public Naked Bible
observations are replicated only in memory for this benchmark; no synthetic
research records are written to the repository.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import gc
import json
import os
import resource
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


SCRIPT_PATH = Path(__file__).resolve()
REPOSITORY_ROOT = SCRIPT_PATH.parents[2]


def peak_rss_mb() -> float:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        return round(value / (1024 * 1024), 2)
    return round(value / 1024, 2)


def current_rss_mb() -> float:
    try:
        output = subprocess.check_output(
            ["ps", "-o", "rss=", "-p", str(os.getpid())],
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


def timing_summary(fn, *, warmups: int = 1, samples: int = 15) -> tuple[dict[str, Any], Any]:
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("factor", type=int, choices=(1, 2, 5, 10))
    parser.add_argument("--ckl-db", default=str(REPOSITORY_ROOT / ".bhf-data" / "ckp5-ckl.sqlite"))
    parser.add_argument(
        "--study-db",
        default=os.environ.get(
            "BHF_STUDY_DB_PATH",
            str(REPOSITORY_ROOT / ".bhf-data" / "ckp2-data" / "study.sqlite"),
        ),
    )
    parser.add_argument("--json-output")
    args = parser.parse_args()
    factor = args.factor

    import bhf_web.services.unified_research as unified_research
    from bhf_web.services.narrative_explorer import NarrativeExplorerService
    from bhf_web.services.naked_bible import public_observations as load_public_observations
    from bhf_web.services.unified_research import UnifiedResearchService
    from framework.canonical_library.sqlite_repository import SQLiteCanonicalLibrary

    ckl_db = Path(args.ckl_db).resolve()
    study_db = Path(args.study_db).resolve()

    base_observations = load_public_observations()
    synthetic_observations: list[dict[str, Any]] = []
    for repetition in range(factor):
        for item in base_observations:
            clone = dict(item)
            if repetition:
                clone["id"] = f"ckp5-podcast-{repetition}-{item.get('id')}"
            if isinstance(item.get("episode"), dict):
                clone["episode"] = dict(item["episode"])
            for key in (
                "scripture_relationships",
                "interpretive_qualifications",
                "competing_interpretations",
                "community_review_reasons",
                "collections",
            ):
                if isinstance(item.get(key), list):
                    clone[key] = list(item[key])
            synthetic_observations.append(clone)

    def synthetic_provider() -> list[dict[str, Any]]:
        return synthetic_observations

    unified_research.public_observations = synthetic_provider

    baseline_rss = current_rss_mb()
    runtime = SQLiteCanonicalLibrary.from_path(ckl_db)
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

    cold_ms, base_payload = measure_ms(lambda: service.search(scope="all", limit=20))
    total_records = int(
        base_payload.get("total_matching_records")
        or base_payload.get("known_matching_records")
        or 0
    )
    rss_after_cold = current_rss_mb()
    warm_unfiltered, _ = timing_summary(
        lambda: service.search(scope="all", limit=20), warmups=2, samples=15
    )
    text_init_ms, text_payload = measure_ms(
        lambda: service.search(scope="all", query="covenant", limit=10)
    )
    warm_text, _ = timing_summary(
        lambda: service.search(scope="all", query="covenant", limit=10),
        warmups=1,
        samples=15,
    )
    reference_init_ms, reference_payload = measure_ms(
        lambda: service.search(scope="all", reference="Genesis 6:1-22", limit=10)
    )
    warm_reference, _ = timing_summary(
        lambda: service.search(scope="all", reference="Genesis 6:1-22", limit=10),
        warmups=1,
        samples=15,
    )
    podcast_filter_init_ms, podcast_payload = measure_ms(
        lambda: service.search(scope="all", source="naked_bible_podcast", limit=10)
    )
    warm_podcast_filter, _ = timing_summary(
        lambda: service.search(scope="all", source="naked_bible_podcast", limit=10),
        warmups=1,
        samples=15,
    )
    rss_after_warm = current_rss_mb()

    def warm_job(index: int) -> tuple[float, bool]:
        jobs = (
            {"scope": "all", "limit": 20, "query": "covenant"},
            {"scope": "all", "limit": 20, "reference": "Genesis 6:1-22"},
            {"scope": "all", "limit": 20, "source": "naked_bible_podcast"},
            {"scope": "all", "limit": 20},
        )
        started = time.perf_counter()
        try:
            service.search(**jobs[index % len(jobs)])
            return round((time.perf_counter() - started) * 1000, 3), True
        except Exception:  # noqa: BLE001 - report errors instead of hiding them
            return round((time.perf_counter() - started) * 1000, 3), False

    concurrency: dict[str, Any] = {}
    for workers in (1, 4, 8):
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            started = time.perf_counter()
            results = list(pool.map(warm_job, range(16)))
            wall_ms = round((time.perf_counter() - started) * 1000, 3)
        times = [elapsed for elapsed, _ok in results]
        concurrency[str(workers)] = {
            "workers": workers,
            "requests": len(results),
            "errors": sum(0 if ok else 1 for _elapsed, ok in results),
            "wall_ms": wall_ms,
            "throughput_rps": round(len(results) / (wall_ms / 1000), 3) if wall_ms else 0.0,
            "median_ms": round(statistics.median(times), 3),
            "p95_ms": p95(times),
            "max_ms": round(max(times), 3),
        }

    index = getattr(service, "_catalogue_index", None)
    index_summary: dict[str, Any] = {}
    if index is not None:
        index_summary = {
            "records": index.record_count,
            "naked_bible_podcast_records": index.all_source_counts.get("naked_bible_podcast", 0),
            "filter_index_built": index.filter_index is not None,
            "searchable_texts_built": index.searchable_texts_cache is not None,
            "reference_index_built": index.reference_index is not None,
            "scope_facets_entries": len(index.scope_facets_cache),
        }
        if index.filter_index is not None:
            index_summary["source_postings"] = sum(
                len(value) for value in index.filter_index.sources.values()
            )
        if index.searchable_texts_cache is not None:
            texts = index.searchable_texts_cache
            index_summary["searchable_texts_approx_mb"] = round(
                (sum(len(text.encode("utf-8")) for text in texts) + len(texts) * 49)
                / (1024 * 1024),
                2,
            )

    runtime_peak = peak_rss_mb()
    rss_after_concurrency = current_rss_mb()
    del service
    del narrative
    runtime.close()
    del runtime
    gc.collect()
    rss_after_close = current_rss_mb()

    report = {
        "factor": factor,
        "baseline_public_observations": len(base_observations),
        "synthetic_public_observations": len(synthetic_observations),
        "ckl_database": str(ckl_db),
        "study_database": str(study_db),
        "memory": {
            "baseline_rss_mb": baseline_rss,
            "rss_after_open_mb": rss_after_open,
            "rss_after_cold_research_mb": rss_after_cold,
            "rss_after_warm_research_mb": rss_after_warm,
            "rss_after_concurrency_mb": rss_after_concurrency,
            "peak_rss_mb": runtime_peak,
            "rss_after_close_mb": rss_after_close,
        },
        "research": {
            "cold_catalogue_init_ms": cold_ms,
            "total_matching_records": total_records,
            "warm_unfiltered": warm_unfiltered,
            "text_index_init_ms": text_init_ms,
            "warm_text": warm_text,
            "text_known": text_payload.get("known_matching_records"),
            "reference_index_init_ms": reference_init_ms,
            "warm_reference": warm_reference,
            "reference_known": reference_payload.get("known_matching_records"),
            "podcast_filter_init_ms": podcast_filter_init_ms,
            "warm_podcast_filter": warm_podcast_filter,
            "podcast_filter_known": podcast_payload.get("known_matching_records"),
        },
        "concurrency": concurrency,
        "index": index_summary,
    }
    if args.json_output:
        output = Path(args.json_output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
