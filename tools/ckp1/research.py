"""Measure Research Library search, filtering, pagination, and source phases."""

import base64
import collections
import json
import statistics
import time

from fastapi.responses import JSONResponse

import bhf_web.services.unified_research as unified
from bhf_agent.archaeology_service import ArchaeologyService
from bhf_web.services.ckl_provider import VerifiedCKLProvider
from bhf_web.services.narrative_explorer import NarrativeExplorerService
from bhf_web.services.unified_research import UnifiedResearchService
from bhf_web.settings import STUDY_DB_PATH


SPANS: dict[str, list[float]] = collections.defaultdict(list)
CALLS: collections.Counter[str] = collections.Counter()


def track_function(module, name, label=None):
    original = getattr(module, name)

    def timed(*args, **kwargs):
        start = time.perf_counter()
        try:
            return original(*args, **kwargs)
        finally:
            label_name = label or name
            SPANS[label_name].append((time.perf_counter() - start) * 1000)
            CALLS[label_name] += 1

    setattr(module, name, timed)


def track_method(owner, name, label=None):
    original = getattr(owner, name)

    def timed(self, *args, **kwargs):
        start = time.perf_counter()
        try:
            return original(self, *args, **kwargs)
        finally:
            label_name = label or f"{owner.__name__}.{name}"
            SPANS[label_name].append((time.perf_counter() - start) * 1000)
            CALLS[label_name] += 1

    setattr(owner, name, timed)


for function_name in (
    "_canonical_catalogue",
    "_deduplicate",
    "_facets",
    "_matches_text",
    "_matches_reference_filter",
    "public_observations",
    "public_passage_observations",
    "get_biblical_place_markers",
    "get_map_routes",
):
    track_function(unified, function_name)

for method_name in ("catalog_count", "search", "for_passage"):
    track_method(ArchaeologyService, method_name)

track_method(UnifiedResearchService, "_canonical_records")
track_method(UnifiedResearchService, "_searchable_text")


def phase_summary():
    output = {}
    for label, values in sorted(SPANS.items()):
        output[label] = {
            "calls": CALLS[label],
            "total_ms": round(sum(values), 3),
            "median_ms": round(statistics.median(values), 4),
            "max_ms": round(max(values), 3),
        }
    return output


def cursor_at(cursor, offset):
    raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
    data = json.loads(raw)
    data["offset"] = offset
    encoded = json.dumps(data, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(encoded).decode().rstrip("=")


def serialize_ms(payload):
    start = time.perf_counter()
    response = JSONResponse(payload)
    elapsed = (time.perf_counter() - start) * 1000
    return round(elapsed, 3), len(response.body)


def run_scenario(name, service, *, warmups=0, samples=5, **arguments):
    for _ in range(warmups):
        service.search(**arguments)
    timings = []
    payload = None
    for _ in range(samples):
        SPANS.clear()
        CALLS.clear()
        start = time.perf_counter()
        payload = service.search(**arguments)
        timings.append(round((time.perf_counter() - start) * 1000, 3))
    phases = phase_summary()
    response_ms, response_bytes = serialize_ms(payload)
    print(
        json.dumps(
            {
                "scenario": name,
                "arguments": {
                    key: value
                    for key, value in arguments.items()
                    if key in {"scope", "query", "subject", "source", "collection",
                               "evidence_classification", "book", "chapter",
                               "selected_verses", "reference", "cursor", "limit"}
                    and value not in ("", None, ())
                },
                "median_ms": round(statistics.median(timings), 3),
                "p95_ms": round(sorted(timings)[math_index(len(timings))], 3),
                "samples_ms": timings,
                "response_bytes": response_bytes,
                "json_response_ms": response_ms,
                "completeness": payload.get("completeness"),
                "total_matching_records": payload.get("total_matching_records"),
                "known_matching_records": payload.get("known_matching_records"),
                "returned_records": payload.get("returned_records"),
                "next_cursor": bool(payload.get("pagination", {}).get("next_cursor")),
                "phases": phases,
            }
        ),
        flush=True,
    )
    return payload


def math_index(length):
    return max(0, min(length - 1, (95 * length + 99) // 100 - 1))


def main():
    provider = VerifiedCKLProvider()
    provider.get_library()
    narrative = NarrativeExplorerService(
        study_db_path=STUDY_DB_PATH,
        canonical_library_provider=provider.get_library,
    )
    service = UnifiedResearchService(
        narrative_service=narrative,
        study_db_path=str(STUDY_DB_PATH),
        editorial_preview_enabled=False,
    )

    cold = run_scenario("all_cold_catalogue", service, samples=1, scope="all", limit=10)
    print(
        json.dumps(
            {
                "scenario": "all_cold_catalogue_detail",
                "phases": phase_summary(),
            }
        ),
        flush=True,
    )
    run_scenario("all_warm", service, warmups=1, samples=10, scope="all", limit=10)
    run_scenario("all_limit50", service, warmups=1, samples=7, scope="all", limit=50)
    run_scenario(
        "all_page2",
        service,
        warmups=1,
        samples=5,
        scope="all",
        limit=10,
        cursor=cold["pagination"]["next_cursor"],
    )
    for offset in (50, 1000, 6000):
        run_scenario(
            f"all_offset{offset}",
            service,
            warmups=1,
            samples=5,
            scope="all",
            limit=10,
            cursor=cursor_at(cold["pagination"]["next_cursor"], offset),
        )

    run_scenario("text_first", service, samples=1, scope="all", query="covenant", limit=10)
    run_scenario(
        "text_warm", service, warmups=1, samples=7, scope="all", query="covenant", limit=10
    )
    run_scenario(
        "text_no_match",
        service,
        warmups=1,
        samples=5,
        scope="all",
        query="ckp1NoSuchTerm",
        limit=10,
    )
    run_scenario(
        "text_scripture",
        service,
        warmups=1,
        samples=5,
        scope="all",
        query="Genesis 6",
        limit=10,
    )
    run_scenario(
        "reference_first",
        service,
        samples=1,
        scope="all",
        reference="Genesis 6:1-22",
        limit=10,
    )
    run_scenario(
        "reference_warm",
        service,
        warmups=1,
        samples=5,
        scope="all",
        reference="Genesis 6:1-22",
        limit=10,
    )
    run_scenario(
        "filter_subject",
        service,
        warmups=1,
        samples=5,
        scope="all",
        subject="biblical_geography",
        limit=10,
    )
    run_scenario(
        "filter_source",
        service,
        warmups=1,
        samples=5,
        scope="all",
        source="canonical_knowledge_library",
        limit=10,
    )
    run_scenario(
        "filter_evidence",
        service,
        warmups=1,
        samples=5,
        scope="all",
        evidence_classification="historical_context",
        limit=10,
    )
    run_scenario(
        "scope_passage",
        service,
        warmups=1,
        samples=5,
        scope="passage",
        book="Genesis",
        chapter=6,
        limit=20,
    )
    run_scenario(
        "scope_passage_selected_verses",
        service,
        warmups=1,
        samples=5,
        scope="passage",
        book="John",
        chapter=10,
        selected_verses="1,10,30",
        limit=20,
    )
    run_scenario(
        "scope_community_review",
        service,
        warmups=1,
        samples=5,
        scope="community_review",
        limit=10,
    )
    run_scenario(
        "scope_general_research_unavailable",
        service,
        warmups=1,
        samples=5,
        scope="general_research",
        limit=10,
    )
    print(json.dumps({"provider_metrics": provider.snapshot()}), flush=True)
    provider.close()


if __name__ == "__main__":
    main()
