"""Measure traced allocation peaks and process RSS for CKP1 request paths."""

import concurrent.futures
import gc
import json
import os
import resource
import subprocess
import sys
import time
import tracemalloc

from bhf_web.services.ckl_provider import VerifiedCKLProvider
from bhf_web.services.narrative_explorer import NarrativeExplorerService
from bhf_web.services.unified_research import UnifiedResearchService
from bhf_web.settings import STUDY_DB_PATH


def current_rss_mb():
    output = subprocess.check_output(
        ["ps", "-o", "rss=", "-p", str(os.getpid())], text=True
    ).strip()
    return round(int(output) / 1024, 2) if output else None


def phase(label, fn, *, repeat=1):
    gc.collect()
    before_rss = current_rss_mb()
    tracemalloc.start()
    started = time.perf_counter()
    result = None
    for _ in range(repeat):
        result = fn()
    elapsed_ms = (time.perf_counter() - started) * 1000 / repeat
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    after_rss = current_rss_mb()
    print(
        json.dumps(
            {
                "phase": label,
                "repeat": repeat,
                "ms_per_call": round(elapsed_ms, 3),
                "traced_current_mb": round(current / 1048576, 2),
                "traced_peak_mb": round(peak / 1048576, 2),
                "rss_before_mb": before_rss,
                "rss_after_mb": after_rss,
                "rss_delta_mb": round((after_rss or 0) - (before_rss or 0), 2),
            }
        ),
        flush=True,
    )
    return result


def main():
    print(
        json.dumps(
            {
                "rss_start_mb": current_rss_mb(),
                "peak_rss_mb": round(
                    resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                    / (1048576 if sys.platform == "darwin" else 1024),
                    2,
                ),
            }
        ),
        flush=True,
    )
    provider_holder = {}

    def cold_provider():
        provider = VerifiedCKLProvider()
        provider_holder["provider"] = provider
        return provider.get_library()

    phase("provider_cold", cold_provider)
    provider = provider_holder["provider"]

    def warm_provider():
        return provider.get_library()

    phase("provider_warm", warm_provider, repeat=100)

    narrative = NarrativeExplorerService(
        study_db_path=STUDY_DB_PATH,
        canonical_library_provider=provider.get_library,
    )
    research = UnifiedResearchService(
        narrative_service=narrative,
        study_db_path=str(STUDY_DB_PATH),
        editorial_preview_enabled=False,
    )
    phase(
        "research_cold",
        lambda: research.search(scope="all", limit=20),
    )
    phase(
        "research_warm",
        lambda: research.search(scope="all", limit=20),
        repeat=10,
    )
    phase(
        "research_query",
        lambda: research.search(scope="all", query="covenant", limit=20),
        repeat=10,
    )
    phase("projection_genesis6", lambda: narrative.build("Genesis", 6), repeat=10)
    phase(
        "projection_4_concurrent",
        lambda: list(
            concurrent.futures.ThreadPoolExecutor(4).map(
                lambda _: narrative.build("Genesis", 6), range(4)
            )
        ),
    )
    phase(
        "research_4_concurrent",
        lambda: list(
            concurrent.futures.ThreadPoolExecutor(4).map(
                lambda _: research.search(scope="all", limit=20), range(4)
            )
        ),
    )
    print(
        json.dumps(
            {
                "rss_end_mb": current_rss_mb(),
                "peak_rss_mb": round(
                    resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                    / (1048576 if sys.platform == "darwin" else 1024),
                    2,
                ),
            }
        ),
        flush=True,
    )
    provider.close()


if __name__ == "__main__":
    main()
