"""Time warm HTTP routes for Narrative Explorer and the Research Library."""

import base64
import json
import re
import statistics
import time
import urllib.parse

from fastapi.testclient import TestClient

from bhf_web.app import app
from tools.benchmark_ckp1 import PASSAGES


def stats(values):
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, (95 * len(ordered) + 99) // 100 - 1))
    return {
        "median_ms": round(statistics.median(values), 3),
        "p95_ms": round(ordered[index], 3),
        "min_ms": round(min(values), 3),
        "max_ms": round(max(values), 3),
        "samples_ms": [round(value, 3) for value in values],
    }


def cursor_at(cursor, offset):
    raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
    data = json.loads(raw)
    data["offset"] = offset
    encoded = json.dumps(data, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(encoded).decode().rstrip("=")


def measure_path(client, label, path, samples):
    start = time.perf_counter()
    response = client.get(path)
    first_ms = round((time.perf_counter() - start) * 1000, 3)
    response.raise_for_status()
    payload = response.json()
    timings = []
    for _ in range(samples):
        start = time.perf_counter()
        response = client.get(path)
        timings.append((time.perf_counter() - start) * 1000)
        response.raise_for_status()
    print(
        json.dumps(
            {
                "label": label,
                "path": path,
                "first_request_ms": first_ms,
                **stats(timings),
                "response_bytes": len(response.content),
                "results": len(payload.get("results", []))
                if isinstance(payload, dict) and "results" in payload
                else None,
                "items": len(payload.get("items", []))
                if isinstance(payload, dict) and "items" in payload
                else None,
                "known_matching_records": payload.get("known_matching_records")
                if isinstance(payload, dict)
                else None,
                "total_matching_records": payload.get("total_matching_records")
                if isinstance(payload, dict)
                else None,
            }
        ),
        flush=True,
    )
    return payload


def passage_path(passage):
    match = re.match(r"^(.+) (\d+):(\d+)(?:-(\d+))?$", passage)
    base = "/api/narrative-explorer/v1/passages/"
    if not match:
        return base + passage.replace(" ", "/")
    book, chapter, start, end = match.groups()
    query = {"verse_start": start}
    if end:
        query["verse_end"] = end
    return base + urllib.parse.quote(book) + f"/{chapter}?" + urllib.parse.urlencode(query)


def main():
    with TestClient(app) as client:
        for passage in PASSAGES:
            path = passage_path(passage)
            measure_path(client, f"ne:{passage}", path, samples=10)
        measure_path(
            client,
            "ne:John/10?verse_start=30&verse_end=38",
            "/api/narrative-explorer/v1/passages/John/10?verse_start=30&verse_end=38",
            samples=10,
        )
        measure_path(
            client,
            "ne:Genesis/1?verse_start=1",
            "/api/narrative-explorer/v1/passages/Genesis/1?verse_start=1",
            samples=10,
        )

        all_page = measure_path(
            client,
            "research:all10",
            "/api/research/library?scope=all&limit=10",
            samples=10,
        )
        measure_path(
            client,
            "research:all50",
            "/api/research/library?scope=all&limit=50",
            samples=10,
        )
        next_cursor = all_page["pagination"]["next_cursor"]
        for offset in (10, 1000, 6000):
            cursor = cursor_at(next_cursor, offset)
            path = (
                "/api/research/library?"
                + urllib.parse.urlencode(
                    {"scope": "all", "limit": 10, "cursor": cursor}
                )
            )
            measure_path(client, f"research:offset{offset}", path, samples=8)
        research_paths = (
            ("research:q=covenant", "/api/research/library?scope=all&q=covenant&limit=10"),
            (
                "research:q=no_match",
                "/api/research/library?scope=all&q=ckp1NoSuchTerm&limit=10",
            ),
            (
                "research:q=Genesis6",
                "/api/research/library?scope=all&q=Genesis%206&limit=10",
            ),
            (
                "research:reference",
                "/api/research/library?scope=all&reference=Genesis%206:1-22&limit=10",
            ),
            (
                "research:subject",
                "/api/research/library?scope=all&subject=biblical_geography&limit=10",
            ),
            (
                "research:source",
                "/api/research/library?scope=all&source=canonical_knowledge_library&limit=10",
            ),
            (
                "research:evidence",
                "/api/research/library?scope=all&evidence_classification=historical_context&limit=10",
            ),
            (
                "research:scope=passage",
                "/api/research/library?scope=passage&book=Genesis&chapter=6&limit=20",
            ),
            (
                "research:selected_verses",
                "/api/research/library?scope=passage&book=John&chapter=10&selected_verses=1,10,30&limit=20",
            ),
            (
                "research:community_review",
                "/api/research/library?scope=community_review&limit=10",
            ),
            (
                "research:general_research",
                "/api/research/library?scope=general_research&limit=10",
            ),
        )
        for label, path in research_paths:
            measure_path(client, label, path, samples=8)


if __name__ == "__main__":
    main()
