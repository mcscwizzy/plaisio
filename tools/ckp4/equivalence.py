"""Capture and compare Research Library responses across scopes and filters.

Run once before CKP4 changes and once after, using the same study database and
CKL index, then compare raw JSON bytes and canonical JSON hashes.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
from pathlib import Path
from typing import Any


def cursor_at(cursor: str, offset: int) -> str:
    raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
    data = json.loads(raw)
    data["offset"] = offset
    encoded = json.dumps(data, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(encoded).decode().rstrip("=")


def _encode(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _digest(payload: Any, *, sort_keys: bool) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=sort_keys,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _service():
    from bhf_web.services.ckl_provider import VerifiedCKLProvider
    from bhf_web.services.narrative_explorer import NarrativeExplorerService
    from bhf_web.services.unified_research import UnifiedResearchService
    from bhf_web.settings import STUDY_DB_PATH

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
    return provider, service


def _capture_result(service: Any, arguments: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    try:
        payload = service.search(**arguments)
    except Exception as exc:  # noqa: BLE001 - preserve exact error behavior
        error = {"error": type(exc).__name__, "message": str(exc)}
        return error, {"error": error}
    return payload, {"response": payload}


def capture() -> dict[str, Any]:
    provider, service = _service()
    try:
        base_args = {"scope": "all", "limit": 10}
        base, _ = _capture_result(service, base_args)
        facets = base["facets"]
        subjects = [entry["id"] for entry in facets["subjects"]]
        sources = [entry["id"] for entry in facets["sources"]]
        evidence = [entry["id"] for entry in facets["evidence_classifications"]]
        total = int(base.get("known_matching_records") or 0)

        queries: list[tuple[str, dict[str, Any]]] = [
            ("base", base_args),
            ("base_limit1", {"scope": "all", "limit": 1}),
            ("base_limit50", {"scope": "all", "limit": 50}),
            ("base_cursor_10", {"scope": "all", "limit": 10, "cursor": base["pagination"]["next_cursor"]}),
        ]
        for offset in (50, 1000, max(0, total - 25), max(0, total - 1)):
            queries.append(
                (
                    f"base_offset_{offset}",
                    {
                        "scope": "all",
                        "limit": 10,
                        "cursor": cursor_at(base["pagination"]["next_cursor"], offset),
                    },
                )
            )
        for subject in subjects:
            queries.append((f"subject_{subject}", {"scope": "all", "limit": 10, "subject": subject}))
        for source in sources:
            queries.append((f"source_{source}", {"scope": "all", "limit": 10, "source": source}))
        for evidence_item in evidence:
            queries.append(
                (
                    f"evidence_{evidence_item}",
                    {"scope": "all", "limit": 10, "evidence_classification": evidence_item},
                )
            )
        for subject in subjects:
            for source in sources:
                queries.append(
                    (
                        f"combined_subject_{subject}_source_{source}",
                        {"scope": "all", "limit": 10, "subject": subject, "source": source},
                    )
                )
        for evidence_item in evidence:
            for source in sources:
                queries.append(
                    (
                        f"combined_evidence_{evidence_item}_source_{source}",
                        {
                            "scope": "all",
                            "limit": 10,
                            "evidence_classification": evidence_item,
                            "source": source,
                        },
                    )
                )

        queries.extend(
            (
                ("text_covenant", {"scope": "all", "query": "covenant", "limit": 10}),
                ("text_no_match", {"scope": "all", "query": "ckp4NoSuchTerm", "limit": 10}),
                ("text_genesis6", {"scope": "all", "query": "Genesis 6", "limit": 10}),
                ("text_case", {"scope": "all", "query": "COVENANT", "limit": 10}),
                ("text_short", {"scope": "all", "query": "a", "limit": 10}),
                (
                    "text_covenant_subject",
                    {
                        "scope": "all",
                        "query": "covenant",
                        "subject": "themes_biblical_connections",
                        "limit": 10,
                    },
                ),
                (
                    "text_covenant_source",
                    {
                        "scope": "all",
                        "query": "covenant",
                        "source": "canonical_knowledge_library",
                        "limit": 10,
                    },
                ),
                (
                    "text_covenant_evidence",
                    {
                        "scope": "all",
                        "query": "covenant",
                        "evidence_classification": evidence[0] if evidence else "",
                        "limit": 10,
                    },
                ),
            )
        )
        text_payload, _ = _capture_result(
            service, {"scope": "all", "query": "covenant", "limit": 10}
        )
        if text_payload.get("pagination", {}).get("next_cursor"):
            queries.append(
                (
                    "text_covenant_cursor_10",
                    {
                        "scope": "all",
                        "query": "covenant",
                        "limit": 10,
                        "cursor": text_payload["pagination"]["next_cursor"],
                    },
                )
            )

        for reference in ("Genesis 6:1-22", "John 10:1,10,30", "Psalms 82", "Genesis"):
            queries.append(
                (
                    f"reference_{reference}",
                    {"scope": "all", "limit": 10, "reference": reference},
                )
            )
        for subject in subjects:
            queries.append(
                (
                    f"reference_genesis6_subject_{subject}",
                    {
                        "scope": "all",
                        "limit": 10,
                        "reference": "Genesis 6:1-22",
                        "subject": subject,
                    },
                )
            )

        queries.extend(
            [
                (
                    "scope_passage_genesis6",
                    {"scope": "passage", "book": "Genesis", "chapter": 6, "limit": 20},
                ),
                (
                    "scope_passage_selected_verses",
                    {
                        "scope": "passage",
                        "book": "John",
                        "chapter": 10,
                        "selected_verses": "1,10,30",
                        "limit": 20,
                    },
                ),
                (
                    "scope_passage_range_selected",
                    {
                        "scope": "passage",
                        "book": "Genesis",
                        "chapter": 6,
                        "verse_start": 1,
                        "verse_end": 22,
                        "selected_verses": "1,4,7,10",
                        "limit": 20,
                    },
                ),
                (
                    "scope_passage_query_filter",
                    {
                        "scope": "passage",
                        "book": "Genesis",
                        "chapter": 6,
                        "reference": "Genesis 6:1-22",
                        "query": "ark",
                        "subject": "biblical_narrative",
                        "source": "canonical_knowledge_library",
                        "limit": 20,
                    },
                ),
                ("scope_community_review", {"scope": "community_review", "limit": 10}),
                (
                    "scope_community_review_text",
                    {"scope": "community_review", "query": "covenant", "limit": 10},
                ),
                ("scope_general_research", {"scope": "general_research", "limit": 10}),
                (
                    "scope_hermeneutical_principles",
                    {"scope": "hermeneutical_principles", "limit": 10},
                ),
                (
                    "collection_general_research",
                    {"scope": "all", "collection": "general_research", "limit": 10},
                ),
                (
                    "collection_hermeneutical_principles",
                    {"scope": "all", "collection": "hermeneutical_principles", "limit": 10},
                ),
                (
                    "invalid_cursor",
                    {"scope": "all", "limit": 10, "cursor": "not-a-cursor"},
                ),
            ]
        )

        captured: dict[str, Any] = {}
        for name, arguments in queries:
            payload, _ = _capture_result(service, arguments)
            captured[name] = {
                "arguments": arguments,
                "raw_sha256": hashlib.sha256(_encode(payload).encode("utf-8")).hexdigest(),
                "canonical_sha256": _digest(payload, sort_keys=True),
                "raw_json": _encode(payload),
            }
        return {
            "schema": "ckp4-equivalence-1",
            "facet_ids": {"subjects": subjects, "sources": sources, "evidence": evidence},
            "queries": captured,
        }
    finally:
        provider.close()


def compare(baseline: dict[str, Any], current: dict[str, Any]) -> int:
    left = baseline.get("queries", {})
    right = current.get("queries", {})
    failures = 0
    missing = sorted(set(left) ^ set(right))
    if missing:
        print("query keys differ:", ", ".join(missing[:20]))
        failures += len(missing)
    if baseline.get("facet_ids") != current.get("facet_ids"):
        print("facet id sets differ")
        failures += 1
    for key in sorted(set(left) & set(right)):
        base_entry = left[key]
        current_entry = right[key]
        if (
            base_entry.get("raw_sha256") != current_entry.get("raw_sha256")
            or base_entry.get("canonical_sha256") != current_entry.get("canonical_sha256")
        ):
            print(
                f"research query mismatch: {key} "
                f"raw={base_entry.get('raw_sha256')} != {current_entry.get('raw_sha256')} "
                f"canonical={base_entry.get('canonical_sha256')} != {current_entry.get('canonical_sha256')}"
            )
            failures += 1
    if failures:
        print(f"equivalence failures: {failures}")
        return 1
    print(f"equivalence verified: {len(left)} research queries")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    if args.baseline and args.compare:
        return compare(
            json.loads(args.baseline.read_text(encoding="utf-8")),
            json.loads(args.compare.read_text(encoding="utf-8")),
        )
    payload = capture()
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"queries": len(payload["queries"]), "facets": payload["facet_ids"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
