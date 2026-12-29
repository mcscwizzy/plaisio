"""Capture and compare deterministic CKP2 route and adapter responses.

Run once from the baseline commit and once from the optimized tree with the
same study database and CKL index, then compare the saved snapshots.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Any


PUBLIC_PASSAGES = (
    "Genesis 1",
    "Genesis 6",
    "Exodus 3",
    "Deuteronomy 32",
    "Psalm 82",
    "Isaiah 6",
    "John 1",
    "John 10",
    "Acts 2",
    "Revelation 12",
    "Genesis 1:1",
    "John 10:30-38",
)

RESEARCH_PATHS = (
    "/api/research/library?scope=all&limit=10",
    "/api/research/library?scope=all&limit=50",
    "/api/research/library?scope=all&q=covenant&limit=10",
    "/api/research/library?scope=all&q=ckp1NoSuchTerm&limit=10",
    "/api/research/library?scope=all&q=Genesis%206&limit=10",
    "/api/research/library?scope=all&reference=Genesis%206:1-22&limit=10",
    "/api/research/library?scope=all&subject=biblical_geography&limit=10",
    "/api/research/library?scope=all&source=canonical_knowledge_library&limit=10",
    "/api/research/library?scope=all&evidence_classification=historical_context&limit=10",
    "/api/research/library?scope=passage&book=Genesis&chapter=6&limit=20",
    "/api/research/library?scope=passage&book=John&chapter=10&selected_verses=1,10,30&limit=20",
    "/api/research/library?scope=community_review&limit=10",
    "/api/research/library?scope=general_research&limit=10",
)

MAP_AND_ARCHAEOLOGY_PATHS = (
    "/api/maps/catalog",
    "/api/maps/catalog?period=NT%20%2F%20Roman%20period",
    "/api/maps/biblical-places",
    "/api/maps/routes",
    "/api/maps/historical-layers",
    "/api/maps/political-context",
    "/api/maps/search?q=Jerusalem",
    "/api/maps/places-for-passage?book=Genesis&chapter=6",
    "/api/maps/places-for-passage?book=Acts&chapter=2",
    "/api/maps/routes-for-passage?book=Acts&chapter=2",
    "/api/maps/archaeology-for-passage?book=John&chapter=9&verse_start=7&verse_end=11",
    "/api/maps/related-passages-for-place?place_id=jerusalem",
    "/api/archaeology/for-passage?book=Genesis&chapter=12&verse_start=1&verse_end=9",
    "/api/archaeology/for-passage?book=John&chapter=9&verse_start=7&verse_end=11",
    "/api/archaeology/for-passage?book=2%20Kings&chapter=20&verse_start=20&verse_end=20",
    "/api/archaeology/items/pilate-stone",
    "/api/archaeology/sites/jerusalem-archaeology",
    "/api/archaeology/search?q=Pilate",
)


def passage_path(passage: str) -> str:
    match = re.match(r"^(.+) (\d+):(\d+)(?:-(\d+))?$", passage)
    base = "/api/narrative-explorer/v1/passages/"
    if not match:
        return base + passage.replace(" ", "/")
    book, chapter, start, end = match.groups()
    query = {"verse_start": start}
    if end:
        query["verse_end"] = end
    return base + urllib.parse.quote(book) + f"/{chapter}?" + urllib.parse.urlencode(query)


def cursor_at(cursor: str, offset: int) -> str:
    raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
    data = json.loads(raw)
    data["offset"] = offset
    encoded = json.dumps(data, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(encoded).decode().rstrip("=")


def _digest(payload: Any) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _adapter_snapshots() -> dict[str, dict[str, Any]]:
    import bhf_agent as _bhf_agent  # noqa: F401 - preserve package import order
    from bhf_agent.archaeology_service import ArchaeologyService
    from bhf_agent.study_db import (
        list_archaeology_items,
        list_archaeology_sites,
        list_biblical_places,
        list_map_routes,
        list_place_references,
    )
    from bhf_web.settings import STUDY_DB_PATH

    service = ArchaeologyService(STUDY_DB_PATH)
    snapshots: dict[str, Any] = {
        "archaeology_items": list_archaeology_items(path=STUDY_DB_PATH),
        "archaeology_sites_details": list_archaeology_sites(path=STUDY_DB_PATH),
        "archaeology_sites_compact": list_archaeology_sites(
            path=STUDY_DB_PATH,
            include_details=False,
        ),
        "archaeology_catalog_count": service.catalog_count(),
        "archaeology_search_all": service.search(limit=100, include_media=False),
        "archaeology_search_media": service.search(limit=100, include_media=True),
        "archaeology_get_item": service.get_item("pilate-stone"),
        "archaeology_get_site": service.get_site("jerusalem-archaeology"),
        "archaeology_related_ckl": service.related_to_ckl("pontius-pilate"),
        "archaeology_related_ckl_ezekiel": service.related_to_ckl("ezekiel"),
        "archaeology_for_passage_john9": service.for_passage(
            book="John",
            chapter=9,
            verse_start=7,
            verse_end=11,
        ),
        "archaeology_for_passage_isaiah36": service.for_passage(
            book="Isaiah",
            chapter=36,
        ),
        "biblical_places": list_biblical_places(path=STUDY_DB_PATH),
        "place_references": list_place_references(path=STUDY_DB_PATH),
        "map_routes": list_map_routes(path=STUDY_DB_PATH),
    }
    output: dict[str, dict[str, Any]] = {}
    for name, payload in snapshots.items():
        output[name] = {
            "sha256": _digest(payload),
            "bytes": len(
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            ),
        }
    return output


def capture() -> dict[str, Any]:
    from fastapi.testclient import TestClient

    from bhf_web.app import app

    paths: list[str] = [passage_path(passage) for passage in PUBLIC_PASSAGES]
    paths.extend(
        (
            "/api/narrative-explorer/v1/passages/John/10?verse_start=30&verse_end=38",
            "/api/narrative-explorer/v1/passages/Genesis/1?verse_start=1",
        )
    )
    paths.extend(RESEARCH_PATHS)
    paths.extend(MAP_AND_ARCHAEOLOGY_PATHS)

    routes: dict[str, dict[str, Any]] = {}
    with TestClient(app) as client:
        for path in paths:
            # Prime caches before capturing the deterministic warm response.
            client.get(path)
            response = client.get(path)
            payload = response.json() if response.headers.get("content-type", "").startswith("application/json") else None
            routes[path] = {
                "status_code": response.status_code,
                "bytes": len(response.content),
                "sha256": hashlib.sha256(response.content).hexdigest(),
                "canonical_sha256": _digest(payload) if payload is not None else None,
                "payload": payload,
            }
        all_response = client.get("/api/research/library?scope=all&limit=10")
        all_payload = all_response.json()
        next_cursor = all_payload.get("pagination", {}).get("next_cursor")
        if next_cursor:
            for offset in (10, 1000, 6000):
                path = "/api/research/library?" + urllib.parse.urlencode(
                    {
                        "scope": "all",
                        "limit": 10,
                        "cursor": cursor_at(next_cursor, offset),
                    }
                )
                client.get(path)
                response = client.get(path)
                payload = response.json()
                routes[path] = {
                    "status_code": response.status_code,
                    "bytes": len(response.content),
                    "sha256": hashlib.sha256(response.content).hexdigest(),
                    "canonical_sha256": _digest(payload),
                    "payload": payload,
                }
    return {"routes": routes, "adapters": _adapter_snapshots()}


def compare(baseline: dict[str, Any], current: dict[str, Any]) -> int:
    failures = 0
    for section in ("routes", "adapters"):
        base_items = baseline.get(section, {})
        current_items = current.get(section, {})
        missing = sorted(set(base_items) - set(current_items))
        extra = sorted(set(current_items) - set(base_items))
        if missing:
            print(f"{section}: missing in current: {missing}")
            failures += len(missing)
        if extra:
            print(f"{section}: extra in current: {extra}")
            failures += len(extra)
        for key in sorted(set(base_items) & set(current_items)):
            base_entry = base_items[key]
            current_entry = current_items[key]
            if section == "routes":
                base_digest = base_entry.get("canonical_sha256")
                current_digest = current_entry.get("canonical_sha256")
                same = (
                    base_entry.get("status_code") == current_entry.get("status_code")
                    and base_digest == current_digest
                    and base_entry.get("sha256") == current_entry.get("sha256")
                )
                if not same:
                    print(
                        f"route mismatch: {key} "
                        f"status={base_entry.get('status_code')}/{current_entry.get('status_code')} "
                        f"bytes={base_entry.get('bytes')}/{current_entry.get('bytes')} "
                        f"canonical={base_digest} != {current_digest}"
                    )
                    failures += 1
            else:
                if base_entry.get("sha256") != current_entry.get("sha256"):
                    print(
                        f"adapter mismatch: {key} "
                        f"bytes={base_entry.get('bytes')}/{current_entry.get('bytes')} "
                        f"sha={base_entry.get('sha256')} != {current_entry.get('sha256')}"
                    )
                    failures += 1
    if failures:
        print(f"equivalence failures: {failures}")
        return 1
    print(
        f"equivalence verified: {len(baseline.get('routes', {}))} routes, "
        f"{len(baseline.get('adapters', {}))} adapters"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args()

    if args.baseline and args.compare:
        baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
        current = json.loads(args.compare.read_text(encoding="utf-8"))
        return compare(baseline, current)
    payload = capture()
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    if args.summary:
        print(
            json.dumps(
                {
                    "routes": len(payload["routes"]),
                    "adapters": len(payload["adapters"]),
                    "route_bytes": {
                        path: entry["bytes"] for path, entry in payload["routes"].items()
                    },
                    "adapter_hashes": payload["adapters"],
                },
                indent=2,
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
