"""Measure Narrative Explorer components and study-database adapters in isolation."""

import json
import statistics
import sys
import time

from fastapi.responses import JSONResponse

from bhf_agent.archaeology_service import ArchaeologyService
from bhf_agent.presentation.narrative_explorer import (
    project_narrative_explorer,
    validate_projection,
)
from bhf_agent.study_db import list_archaeology_items, list_archaeology_sites
from bhf_agent.study_db import list_biblical_places, list_place_references
from bhf_web.map_service import (
    get_map_routes_for_passage,
    resolve_places_for_passage,
)
from bhf_web.services.ckl_provider import VerifiedCKLProvider
from bhf_web.services.naked_bible import (
    passage_observations,
    public_observations,
)
from bhf_web.services.narrative_explorer import NarrativeExplorerService
from bhf_web.settings import STUDY_DB_PATH


PASSAGES = ("Genesis 6", "Exodus 3", "Deuteronomy 32", "John 1", "Acts 2")


def measure(fn, samples=7):
    fn()
    times = []
    result = None
    for _ in range(samples):
        start = time.perf_counter()
        result = fn()
        times.append(round((time.perf_counter() - start) * 1000, 3))
    return {
        "median_ms": round(statistics.median(times), 3),
        "p95_ms": round(sorted(times)[-1], 3),
        "min_ms": min(times),
        "max_ms": max(times),
        "samples_ms": times,
    }, result


def main():
    provider = VerifiedCKLProvider()
    start = time.perf_counter()
    library = provider.get_library()
    provider_cold_ms = round((time.perf_counter() - start) * 1000, 3)
    print(
        json.dumps(
            {
                "provider_cold_ms": provider_cold_ms,
                "provider_metrics": provider.snapshot(),
                "study_db": str(STUDY_DB_PATH),
            }
        ),
        flush=True,
    )

    service = NarrativeExplorerService(
        study_db_path=STUDY_DB_PATH,
        canonical_library_provider=provider.get_library,
    )

    # Study-database source reads used by both Narrative Explorer and the
    # Unified Research Library.
    genesis_text = str(
        service._resolve_passage("Genesis", 6, None, None).get("selected_text")
        or ""
    )
    adapters = {
        "list_biblical_places": lambda: list_biblical_places(path=STUDY_DB_PATH),
        "list_place_references": lambda: list_place_references(path=STUDY_DB_PATH),
        "archaeology_list_sites": lambda: list_archaeology_sites(
            path=STUDY_DB_PATH, include_details=False
        ),
        "archaeology_list_items": lambda: list_archaeology_items(path=STUDY_DB_PATH),
        "archaeology_for_passage": lambda: ArchaeologyService(STUDY_DB_PATH).for_passage(
            book="Genesis", chapter=6, verse_start=None, verse_end=None, limit=25
        ),
        "maps_places_for_passage": lambda: resolve_places_for_passage(
            book="Genesis",
            chapter=6,
            verse_start=1,
            verse_end=9999,
            passage_text=genesis_text,
            path=STUDY_DB_PATH,
            include_related_passages=False,
            include_reference_matches=True,
        ),
        "maps_routes_for_passage": lambda: get_map_routes_for_passage(
            book="Genesis",
            chapter=6,
            verse_start=1,
            verse_end=9999,
            passage_text=genesis_text,
            path=STUDY_DB_PATH,
            include_reference_matches=True,
        ),
        "podcast_public_observations": lambda: public_observations(),
        "podcast_passage_observations": lambda: passage_observations(
            "Genesis 6", ()
        ),
    }
    for name, fn in adapters.items():
        timing, result = measure(fn)
        timing["rows"] = len(result) if hasattr(result, "__len__") else None
        print(json.dumps({"adapter": name, **timing}), flush=True)

    for reference in PASSAGES:
        book, chapter = reference.rsplit(" ", 1)
        chapter = int(chapter)
        passage = service._resolve_passage(book, chapter, None, None)
        resolved_reference = str(passage["reference"])
        lookup_arguments = {
            "book": str(passage["book"]),
            "chapter": int(passage["chapter"]),
            "verse_start": None,
            "verse_end": None,
            "passage_text": str(passage.get("selected_text") or ""),
        }

        raw_lookup, _ = measure(
            lambda: library.retrieve_by_scripture_reference(
                resolved_reference, limit=sys.maxsize
            )
        )
        canonical_lookup, canonical_result = measure(
            lambda: service._lookup_canonical(resolved_reference)
        )
        map_lookup, map_result = measure(
            lambda: service._lookup_maps(**lookup_arguments)
        )
        archaeology_lookup, archaeology_result = measure(
            lambda: service._lookup_archaeology(**lookup_arguments)
        )
        naked_lookup, naked_result = measure(
            lambda: service._lookup_naked_bible(
                **lookup_arguments, reference=resolved_reference
            )
        )

        def build_projection():
            return project_narrative_explorer(
                resolved_reference,
                canonical_lookup=canonical_result,
                map_lookup=map_result,
                archaeology_lookup=archaeology_result,
                naked_bible_lookup=naked_result,
                source_resolver=service._lookup_bridge_source,
            ).to_dict()

        projection_timing, projection = measure(build_projection, samples=5)
        validation_timing, _ = measure(
            lambda: validate_projection(projection), samples=20
        )
        compact = json.dumps(
            projection, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        )
        serialization_timing, _ = measure(
            lambda: json.dumps(
                projection, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            ),
            samples=10,
        )
        response_timing, response = measure(
            lambda: JSONResponse(projection), samples=10
        )
        print(
            json.dumps(
                {
                    "passage": reference,
                    "resolved_reference": resolved_reference,
                    "records": {
                        "ckl": len(canonical_result.records),
                        "maps": len(map_result.records),
                        "archaeology": len(archaeology_result.records),
                        "naked_bible": len(naked_result.records),
                    },
                    "ckl_raw_retrieval": raw_lookup,
                    "ckl_lookup_with_provider_identity": canonical_lookup,
                    "maps_lookup": map_lookup,
                    "archaeology_lookup": archaeology_lookup,
                    "naked_bible_lookup": naked_lookup,
                    "projection_building": projection_timing,
                    "projection_validation": validation_timing,
                    "serialization": {
                        **serialization_timing,
                        "bytes": len(compact.encode("utf-8")),
                    },
                    "json_response_render": {
                        **response_timing,
                        "bytes": len(response.body),
                    },
                    "projection_items": len(projection.get("items", [])),
                }
            ),
            flush=True,
        )
        response.close() if hasattr(response, "close") else None

    print(json.dumps({"provider_metrics_final": provider.snapshot()}), flush=True)
    provider.close()


if __name__ == "__main__":
    main()
