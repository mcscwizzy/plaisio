from __future__ import annotations

import base64
import concurrent.futures
import json
from pathlib import Path

import pytest

import bhf_web.services.unified_research as unified
from bhf_web.services.unified_research import (
    UnifiedResearchService,
    _deduplicate,
    _facets,
    _filter_reference_spans,
    _matches_reference_filter,
    _matches_text,
    _normalize_filter,
    _record_reference_spans,
)
from framework.canonical_library.database_builder import build_database
from framework.canonical_library.sqlite_repository import SQLiteCanonicalLibrary
from tests.canonical_library.helpers import make_object, write_library


PUBLIC_ROWS = [
    {
        "id": "nb-community",
        "speaker": "Dr. Community",
        "official_source_url": "https://example.test/nb-community",
        "source_locator": "Episode 1",
        "research_domain": "covenant",
        "original_explanation": "Community covenant draft with Hebrew notes",
        "evidence_classification": "covenant",
        "applicable_passage_anchors": [{"reference": "Genesis 6:1-4"}],
        "publication_status": "community_review",
        "community_review": True,
        "research_collection": "general_research",
        "episode": {"title": "Community Episode", "episode_number": 1},
        "review_status": "draft",
    },
    {
        "id": "nb-beta",
        "speaker": "Dr. Beta",
        "official_source_url": "https://example.test/nb-beta",
        "source_locator": "Episode 2",
        "research_domain": "ark",
        "original_explanation": "Public beta covenant ark observation",
        "evidence_classification": "historical_context",
        "applicable_passage_anchors": [{"reference": "John 10:10"}],
        "publication_status": "public_beta",
        "research_collection": "general_research",
        "episode": {"title": "Beta Episode", "episode_number": 2},
    },
    {
        "id": "nb-design",
        "speaker": "Dr. Design",
        "official_source_url": "https://example.test/nb-design",
        "source_locator": "Episode 3",
        "research_domain": "method",
        "original_explanation": "Hermeneutical design observation",
        "evidence_classification": "method",
        "applicable_passage_anchors": [],
        "publication_status": "public_beta",
        "research_collection": "hermeneutical_principles",
        "episode": {"title": "Design Episode", "episode_number": 3},
    },
]


ARCHAEOLOGY_ROWS = [
    {
        "id": "arch-1",
        "name": "Covenant Site",
        "item_type": "archaeological-site",
        "description": "Covenant archaeology artifacts",
        "scripture_links": [
            {"book": "Genesis", "chapter": 6, "verse_start": 1, "verse_end": 4, "relationship_type": "historical_context"}
        ],
    },
    {
        "id": "arch-2",
        "name": "Greek Inscription",
        "item_type": "inscription",
        "description": "Covenant inscription Psalm text",
        "scripture_links": [{"reference": "Psalms 82:1"}],
    },
]

PLACE_ROWS = [
    {
        "id": "place-1",
        "name": "Covenant Place",
        "description": "Covenant geography",
        "place_type": "city",
        "scripture_links": [{"reference": "Genesis 6:1-8"}],
        "sources": [{"id": "map-src", "title": "Map Source"}],
        "confidence": "high",
        "notes": "covenant place note",
    }
]

ROUTE_ROWS = [
    {
        "id": "route-1",
        "name": "Covenant Route",
        "description": "Route covenant",
        "route_type": "journey",
        "scripture_links": [{"reference": "Exodus 21:2"}],
        "sources": [{"id": "route-src", "title": "Route Source"}],
        "confidence": "probable",
    }
]


class _FakeArchaeology:
    def __init__(self, *_args, **_kwargs) -> None:
        pass

    def catalog_count(self) -> int:
        return len(ARCHAEOLOGY_ROWS)

    def search(self, *, limit: int = 100, offset: int = 0, **_kwargs):
        return ARCHAEOLOGY_ROWS[offset:offset + limit]


class _MutableNarrativeService:
    def __init__(self, library: object) -> None:
        self.library = library
        self.canonical_library_provider = lambda: self.library

    def build(self, *_args, **_kwargs):
        raise AssertionError("indexed catalogue search must not build a passage projection")


def _canonical_objects(prefix: str = "") -> list[dict]:
    p = prefix
    sources = [
        {
            "id": "src-1", "title": "Source One", "author": "Author A", "publisher": "",
            "year": None, "locator": "", "url": "https://example.test/1", "source_type": "academic-book", "notes": "",
        },
        {
            "id": "src-2", "title": "Source Two", "author": "", "publisher": "Press B",
            "year": 2020, "locator": "Page 2", "url": "", "source_type": "reference-work", "notes": "",
        },
        {
            "id": "src-3", "title": "Source Three", "author": "Author C", "publisher": "",
            "year": None, "locator": "", "url": "", "source_type": "scripture", "notes": "",
        },
    ]
    return [
        make_object(
            f"{p}place-a",
            "place",
            f"{p}Genesis Covenant Place",
            ["Place alias"],
            summary="Covenant place ark Hebrew inscription",
            content_status="draft",
            review_status="in_review",
            scripture_references=[
                {"reference": "Genesis 6:1-8", "relationship": "primary", "notes": "covenant note"},
                {"reference": "Psalm 82:1-8", "relationship": "background", "notes": ""},
            ],
            sources=sources,
            evidence_items=[
                {
                    "id": "ev-1",
                    "evidence_type": "archaeological-site",
                    "title": "Covenant evidence",
                    "description": "Covenant evidence with Greek text",
                    "assertion_type": "primary-evidence",
                    "confidence": "high",
                    "confidence_rationale": "Primary artifact context",
                    "passage_relevance": "Relevant to the covenant passage",
                    "scripture_references": [
                        {"reference": "John 10:1", "relationship": "direct", "temporal_relation": "contemporary", "relevance_rationale": "Primary passage relevance"},
                        {"reference": "John 10:10", "relationship": "direct", "temporal_relation": "contemporary", "relevance_rationale": "Primary passage relevance"},
                        {"reference": "John 10:30", "relationship": "direct", "temporal_relation": "contemporary", "relevance_rationale": "Primary passage relevance"},
                    ],
                    "source_ids": ["src-1", "src-2"],
                }
            ],
            claims=[
                {
                    "id": "cl-1",
                    "claim_type": "biblical_theology",
                    "claim": "Covenant claim with Hebrew grammar",
                    "certainty": "probable",
                    "dispute_status": "not_disputed",
                    "scripture_references": ["Genesis 6:1"],
                    "source_ids": ["src-3"],
                }
            ],
        ),
        make_object(
            f"{p}theme-a",
            "theme",
            f"{p}Covenant Theme",
            ["Theme alias"],
            summary="Covenant themes and divine council Hebrew",
            content_status="draft",
            review_status="in_review",
            scripture_references=[
                {"reference": "Genesis 6", "relationship": "primary", "notes": ""},
                {"reference": "Exodus 21:2-5", "relationship": "background", "notes": ""},
            ],
            sources=sources,
            evidence_items=[
                {
                    "id": "ev-2",
                    "evidence_type": "ancient-text",
                    "title": "Textual observation",
                    "description": "Covenant Hebrew manuscript textual criticism",
                    "assertion_type": "primary-evidence",
                    "confidence": "medium",
                    "confidence_rationale": "Manuscript evidence",
                    "passage_relevance": "Relevant to the covenant text",
                    "scripture_references": [{"reference": "Genesis 6:1", "relationship": "direct", "temporal_relation": "contemporary", "relevance_rationale": "Primary passage relevance"}],
                    "source_ids": ["src-3"],
                }
            ],
        ),
        make_object(
            f"{p}person-a",
            "person",
            f"{p}Noah Person",
            ["Person alias"],
            summary="Covenant person ark narrative",
            content_status="draft",
            review_status="in_review",
            scripture_references=[{"reference": "Genesis 6:9", "relationship": "primary", "notes": ""}],
            sources=sources,
        ),
        make_object(
            f"{p}book-a",
            "book",
            f"{p}Genesis Book",
            ["Book alias"],
            summary="Covenant book literary context",
            content_status="draft",
            review_status="in_review",
            genre=["narrative"],
            scripture_references=[{"reference": "Genesis 1-50", "relationship": "primary", "notes": ""}],
            sources=sources,
            claims=[
                {
                    "id": "cl-book",
                    "claim_type": "literary",
                    "claim": "Covenant literary claim",
                    "certainty": "probable",
                    "dispute_status": "not_disputed",
                    "source_ids": ["src-3"],
                }
            ],
        ),
    ]

def _library(tmp_path: Path, name: str = "one", prefix: str = "") -> SQLiteCanonicalLibrary:
    root = tmp_path / f"{name}-source"
    database = tmp_path / f"{name}.sqlite"
    write_library(root, _canonical_objects(prefix))
    build_database(root, database)
    return SQLiteCanonicalLibrary.from_path(database, root=root)


def _patch_sources(monkeypatch, *, public_rows=None, archaeology_rows=None, place_rows=None, route_rows=None):
    monkeypatch.setattr(unified, "public_observations", lambda *args, **kwargs: list(public_rows if public_rows is not None else PUBLIC_ROWS))
    monkeypatch.setattr(unified, "ArchaeologyService", _FakeArchaeology)
    monkeypatch.setattr(unified, "get_biblical_place_markers", lambda **kwargs: list(place_rows if place_rows is not None else PLACE_ROWS))
    monkeypatch.setattr(unified, "get_map_routes", lambda **kwargs: list(route_rows if route_rows is not None else ROUTE_ROWS))
    monkeypatch.setattr(unified, "public_passage_observations", lambda *args, **kwargs: [])


def _service(library, study_db_path: Path, *, editorial_preview_enabled: bool = False) -> UnifiedResearchService:
    return UnifiedResearchService(
        narrative_service=_MutableNarrativeService(library),  # type: ignore[arg-type]
        study_db_path=str(study_db_path),
        editorial_preview_enabled=editorial_preview_enabled,
    )


@pytest.fixture
def fixture_library(tmp_path, monkeypatch):
    study_db = tmp_path / "study.sqlite"
    study_db.write_bytes(b"study-v1")
    library = _library(tmp_path)
    _patch_sources(monkeypatch)
    service = _service(library, study_db)
    yield service, library, study_db, tmp_path
    library.close()


def _brute_expected(service: UnifiedResearchService, library: object, arguments: dict) -> dict:
    records, source_results = service._load_catalogue_sources(library)
    records = _deduplicate(records)
    scope = str(arguments.get("scope") or "all").strip().casefold()
    collection = arguments.get("collection") or ""
    if scope == "community_review" or collection == "community_review":
        records = [record for record in records if record.get("community_review") is True]
    elif collection in {"general_research", "hermeneutical_principles"}:
        records = [record for record in records if record.get("collection") == collection]
    search_text = str(arguments.get("query") or "").strip()
    reference_text = str(arguments.get("reference") or "").strip()
    query_spans = _filter_reference_spans(search_text) if search_text else ()
    reference_spans = _filter_reference_spans(reference_text) if reference_text else ()
    base = []
    for record in records:
        spans = _record_reference_spans(record) if (reference_spans or query_spans) else ()
        if not _matches_reference_filter(record, reference_text, reference_spans=reference_spans, record_spans=spans):
            continue
        if not _matches_text(record, search_text, query_spans=query_spans, record_spans=spans):
            continue
        base.append(record)
    facets = _facets(base)
    subject = arguments.get("subject") or ""
    source = arguments.get("source") or ""
    evidence_classification = arguments.get("evidence_classification") or ""
    matches = [
        record for record in base
        if (not subject or subject in record["subject_ids"])
        and (not source or source == record["source_id"])
        and (not evidence_classification or _normalize_filter(record.get("evidence_classification")) == _normalize_filter(evidence_classification))
    ]
    matches.sort(key=lambda item: item["record_identity"])
    offset = int(arguments.get("_offset", 0))
    limit = max(1, min(int(arguments.get("limit", 20)), 50))
    page = matches[offset:offset + limit]
    source_records = []
    for source_id, template in source_results.items():
        entry = dict(template)
        count = sum(1 for record in matches if record["source_id"] == source_id)
        entry["known_matching_records"] = count
        if entry["completeness"] == "complete":
            entry["total_matching_records"] = count
        else:
            entry["total_matching_records"] = None
        source_records.append(entry)
    complete = all(entry["completeness"] == "complete" for entry in source_records)
    unavailable = any(entry["status"] in {"unavailable", "failed"} for entry in source_records)
    completeness = "complete" if complete else "unknown" if unavailable and not any(
        entry["status"] in {"success", "empty", "partial"} for entry in source_records
    ) else "partial"
    return {
        "results": page,
        "facets": facets,
        "sources": source_records,
        "known_matching_records": len(matches),
        "total_matching_records": len(matches) if completeness == "complete" else None,
        "returned_records": len(page),
        "completeness": completeness,
        "additional_records_available": True if offset + len(page) < len(matches) else False if complete else None,
        "has_more": offset + len(page) < len(matches),
    }


def _assert_matches(actual: dict, expected: dict) -> None:
    for key in (
        "results",
        "facets",
        "sources",
        "known_matching_records",
        "total_matching_records",
        "returned_records",
        "completeness",
        "additional_records_available",
        "has_more",
    ):
        if key == "has_more":
            assert actual["pagination"]["has_more"] == expected["has_more"]
        else:
            assert actual[key] == expected[key], key
    assert actual["pagination"]["known_matching_records"] == expected["known_matching_records"]
    assert actual["pagination"]["returned_count"] == expected["returned_records"]
    if expected["has_more"]:
        assert actual["pagination"]["next_cursor"]


def test_indexed_search_matches_bruteforce_across_supported_filters(fixture_library):
    service, library, _study_db, _tmp = fixture_library
    scenarios = [
        {"scope": "all", "limit": 50},
        {"scope": "all", "limit": 1},
        {"scope": "all", "limit": 50, "subject": "biblical_geography"},
        {"scope": "all", "limit": 50, "subject": "language_text"},
        {"scope": "all", "limit": 50, "source": "archaeology"},
        {"scope": "all", "limit": 50, "source": "naked_bible_podcast"},
        {"scope": "all", "limit": 50, "source": "biblical_geography"},
        {"scope": "all", "limit": 50, "evidence_classification": "archaeological-site"},
        {"scope": "all", "limit": 50, "evidence_classification": "archaeological site"},
        {"scope": "all", "limit": 50, "evidence_classification": "biblical_theology"},
        {"scope": "all", "limit": 50, "evidence_classification": "covenant"},
        {"scope": "all", "limit": 50, "query": "covenant"},
        {"scope": "all", "limit": 50, "query": "COVENANT"},
        {"scope": "all", "limit": 50, "query": "a"},
        {"scope": "all", "limit": 50, "query": "ckp4NoSuchTerm"},
        {"scope": "all", "limit": 50, "query": "Genesis 6"},
        {"scope": "all", "limit": 50, "query": "covenant", "subject": "themes_biblical_connections", "source": "canonical_knowledge_library"},
        {"scope": "all", "limit": 50, "subject": "biblical_geography", "source": "biblical_geography"},
        {"scope": "all", "limit": 50, "reference": "Genesis 6:1-22"},
        {"scope": "all", "limit": 50, "reference": "John 10:1,10,30"},
        {"scope": "all", "limit": 50, "reference": "Psalms 82"},
        {"scope": "all", "limit": 50, "reference": "Genesis"},
        {"scope": "all", "limit": 50, "reference": "Genesis 6"},
        {"scope": "all", "limit": 50, "reference": "Exodus 21:2-5"},
        {"scope": "all", "limit": 50, "reference": "Notabook 1:1"},
        {"scope": "all", "limit": 50, "reference": "Genesis 6:1-22", "subject": "biblical_narrative"},
        {"scope": "all", "limit": 50, "reference": "Genesis 6:1-22", "query": "ark"},
        {"scope": "all", "limit": 50, "query": "covenant", "evidence_classification": "biblical theology"},
        {"scope": "community_review", "limit": 50},
        {"scope": "community_review", "limit": 50, "query": "covenant"},
        {"scope": "all", "collection": "general_research", "limit": 50},
        {"scope": "all", "collection": "hermeneutical_principles", "limit": 50},
        {"scope": "all", "collection": "community_review", "limit": 50},
    ]
    for arguments in scenarios:
        actual = service.search(**arguments)
        expected = _brute_expected(service, library, arguments)
        _assert_matches(actual, expected)
        assert actual["query"]["scope"] == str(arguments.get("scope") or "all").strip().casefold()

    # Invalid reference filter cannot match any record.
    empty = service.search(scope="all", reference="Notabook 1:1", limit=50)
    assert empty["known_matching_records"] == 0
    assert empty["results"] == []
    assert empty["facets"] == {"subjects": [], "sources": [], "evidence_classifications": []}


def test_indexed_cursor_pagination_deep_pages_do_not_build_text_or_reference_indexes(fixture_library):
    service, library, _study_db, _tmp = fixture_library
    base = service.search(scope="all", limit=3)
    index = service._catalogue_index
    assert index is not None
    assert index.searchable_texts_cache is None
    assert index.reference_index is None
    assert index.filter_index is None

    total = base["known_matching_records"]
    assert total >= 6
    assert base["pagination"]["next_cursor"]
    deep_offset = max(0, total - 5)
    cursor_raw = json.loads(base64.urlsafe_b64decode(base["pagination"]["next_cursor"] + "=="))
    cursor_raw["offset"] = deep_offset
    deep_cursor = base64.urlsafe_b64encode(
        json.dumps(cursor_raw, separators=(",", ":")).encode()
    ).decode().rstrip("=")
    deep = service.search(scope="all", limit=5, cursor=deep_cursor)
    expected_order = sorted(index.records, key=lambda item: item["record_identity"])
    assert deep["results"] == expected_order[deep_offset:deep_offset + 5]
    assert deep["pagination"]["offset"] == deep_offset
    assert deep["known_matching_records"] == total
    assert index.searchable_texts_cache is None
    assert index.reference_index is None

    # Filtered pagination uses the filter index, not text hydration.
    filtered = service.search(scope="all", subject="biblical_geography", limit=3)
    assert filtered["known_matching_records"] >= 1
    assert index.filter_index is not None
    assert index.searchable_texts_cache is None
    next_cursor = filtered["pagination"]["next_cursor"]
    if next_cursor:
        page2 = service.search(scope="all", subject="biblical_geography", limit=3, cursor=next_cursor)
        assert page2["pagination"]["offset"] == 3
        assert len(page2["results"]) <= 3
        assert index.searchable_texts_cache is None


def test_index_reuses_single_catalogue_and_lazy_caches_are_bounded(fixture_library):
    service, library, _study_db, _tmp = fixture_library
    first = service.search(scope="all", limit=10)
    index = service._catalogue_index
    second = service.search(scope="all", limit=10)
    assert first["results"] == second["results"]
    assert service._catalogue_index is index

    service.search(scope="all", query="covenant", limit=10)
    service.search(scope="all", reference="Genesis 6:1-22", limit=10)
    service.search(scope="all", subject="biblical_geography", limit=10)
    service.search(scope="all", source="archaeology", limit=10)
    service.search(scope="all", evidence_classification="covenant", limit=10)
    service.search(scope="community_review", limit=10)
    service.search(scope="all", collection="general_research", limit=10)
    service.search(scope="all", query="covenant", limit=10)
    assert service._catalogue_index is index
    assert index.searchable_texts_cache is not None
    assert index.reference_index is not None
    assert index.filter_index is not None
    assert len(service._canonical_search_cache) <= len(service._canonical_record_ids)
    assert len(service._canonical_reference_cache) <= len(service._canonical_record_ids)
    assert len(index.scope_facets_cache) <= 4
    assert len(service._canonical_catalogue_cache[1]) == len(service._canonical_record_ids)


def test_catalogue_index_invalidates_on_study_database_and_library_changes(fixture_library, monkeypatch):
    service, library, study_db, tmp_path = fixture_library
    first = service.search(scope="all", limit=10)
    old_index = service._catalogue_index
    assert old_index is not None

    # Study database file stamp change rebuilds the index; canonical cache stays shared.
    study_db.write_bytes(b"study-v2-with-a-different-size")
    second = service.search(scope="all", limit=10)
    assert service._catalogue_index is not None
    assert service._catalogue_index is not old_index
    assert second["known_matching_records"] == first["known_matching_records"]

    # Library replacement rebuilds both canonical records and the catalogue index.
    second_library = _library(tmp_path, name="second", prefix="second-")
    try:
        service.narrative_service.library = second_library
        before = service._catalogue_index
        third = service.search(scope="all", limit=50)
        assert service._catalogue_index is not before
        assert any("second-" in str(record["id"]) for record in third["results"])

        # A source function identity change rebuilds from the new source.
        before_function = service._catalogue_index
        monkeypatch.setattr(
            unified,
            "public_observations",
            lambda *args, **kwargs: [{**PUBLIC_ROWS[0], "id": "nb-replaced", "original_explanation": "replacement marker"}],
        )
        replaced = service.search(scope="all", query="replacement marker", limit=10)
        assert service._catalogue_index is not before_function
        assert [record["id"] for record in replaced["results"]] == ["nb-replaced"]
    finally:
        second_library.close()


def test_naked_bible_file_cache_reloads_when_dataset_files_change(tmp_path, monkeypatch):
    import bhf_web.services.naked_bible as naked_bible

    archive = tmp_path / "archive.json"
    public_beta = tmp_path / "public_beta.json"
    community_beta = tmp_path / "community_beta.json"
    monkeypatch.setattr(naked_bible, "ARCHIVE_PATH", archive)
    monkeypatch.setattr(naked_bible, "PUBLIC_BETA_PATH", public_beta)
    monkeypatch.setattr(naked_bible, "COMMUNITY_BETA_PATH", community_beta)
    archive.write_text('{"epochs": []}', encoding="utf-8")
    public_beta.write_text('{"observations": []}', encoding="utf-8")
    assert naked_bible.load_archive() == {"epochs": []}
    assert naked_bible.load_public_beta() == {"observations": []}
    archive.write_text('{"epochs": [1, 2, 3]}', encoding="utf-8")
    public_beta.write_text('{"observations": [{"id": "changed"}]}', encoding="utf-8")
    assert naked_bible.load_archive() == {"epochs": [1, 2, 3]}
    assert naked_bible.load_public_beta() == {"observations": [{"id": "changed"}]}


def test_editorial_preview_drafts_never_enter_shared_catalogue_index(fixture_library, monkeypatch):
    service, library, _study_db, _tmp = fixture_library
    service.editorial_preview_enabled = True
    draft = {
        "id": "draft-private-1",
        "preview_title": "Private Draft covenant marker",
        "original_explanation": "Private draft covenant text",
        "preview_collection": "general_research",
        "publication_status": "draft",
        "review_status": "draft",
        "evidence_classification": "covenant",
        "applicable_passage_anchors": [{"reference": "Genesis 6:1"}],
    }
    monkeypatch.setattr(unified, "preview_observations", lambda *args, **kwargs: [draft])
    monkeypatch.setattr(unified, "collection_observations", lambda *args, **kwargs: [draft])

    preview_result = service.search(scope="all", preview=True, query="private draft", limit=10)
    assert [record["id"] for record in preview_result["results"]] == ["draft-private-1"]
    assert preview_result["sources"][-1]["draft_only"] is True
    assert service._catalogue_index is None

    public_result = service.search(scope="all", query="private draft", limit=10)
    assert public_result["known_matching_records"] == 0
    index = service._catalogue_index
    assert index is not None
    assert all(record["id"] != "draft-private-1" for record in index.records)
    assert all(not record.get("draft_only") for record in index.records)

    preview_again = service.search(scope="all", preview=True, query="private draft", limit=10)
    assert [record["id"] for record in preview_again["results"]] == ["draft-private-1"]
    assert service._catalogue_index is index


def test_indexed_searches_are_thread_safe_and_match_sequential_responses(fixture_library):
    service, library, study_db, _tmp = fixture_library
    base = service.search(scope="all", limit=3)
    assert base["pagination"]["next_cursor"]
    cursor_raw = json.loads(base64.urlsafe_b64decode(base["pagination"]["next_cursor"] + "=="))
    cursor_raw["offset"] = max(0, base["known_matching_records"] - 5)
    deep_cursor = base64.urlsafe_b64encode(
        json.dumps(cursor_raw, separators=(",", ":")).encode()
    ).decode().rstrip("=")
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
        {"scope": "all", "limit": 20, "subject": "biblical_geography"},
        {"scope": "all", "limit": 20, "cursor": deep_cursor},
        {"scope": "all", "limit": 20},
    ]
    expected = [service.search(**arguments) for arguments in jobs]

    concurrent_service = _service(library, study_db)
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futures = [
            pool.submit(concurrent_service.search, **jobs[position % len(jobs)])
            for position in range(36)
        ]
        results = [future.result() for future in futures]
    for position, result in enumerate(results):
        expected_result = expected[position % len(jobs)]
        for key in (
            "query",
            "completeness",
            "total_matching_records",
            "known_matching_records",
            "returned_records",
            "additional_records_available",
            "sources",
            "facets",
            "pagination",
            "results",
        ):
            assert result[key] == expected_result[key], (position, key)
    assert concurrent_service._catalogue_index is not None
    assert concurrent_service._canonical_catalogue_cache is not None
    assert concurrent_service._catalogue_index.record_count >= len(concurrent_service._canonical_catalogue_cache[1])
