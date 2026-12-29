from __future__ import annotations

import sqlite3
from pathlib import Path

from framework.canonical_library import CanonicalLibrary, SQLiteCanonicalLibrary
from framework.canonical_library.database_builder import build_database, verify_database
from framework.canonical_library.database_schema import REQUIRED_INDEXES
from framework.canonical_library.scripture import parse_scripture_query
from framework.canonical_library.sqlite_repository import _scripture_overlap_query
from tests.canonical_library.helpers import make_object, write_library


def _ref(reference: str) -> dict[str, str]:
    return {"reference": reference, "relationship": "primary", "notes": ""}


def _evidence_item(reference: str) -> dict[str, object]:
    return {
        "id": "evidence-anchor",
        "title": "Evidence anchor",
        "evidence_type": "ancient-text",
        "description": "Synthetic evidence fixture.",
        "assertion_type": "primary-evidence",
        "confidence": "medium",
        "confidence_rationale": "Fixture.",
        "passage_relevance": "Fixture relevance.",
        "certainty": "plausible",
        "dispute_status": "not_disputed",
        "primary_observation": "Fixture observation.",
        "scholarly_interpretation": "Fixture interpretation.",
        "temporal_scope": {
            "start_year": None,
            "end_year": None,
            "approximate": False,
            "periods": [],
            "narrative_setting": "",
            "source_composition_start_year": None,
            "source_composition_end_year": None,
            "source_composition_approximate": False,
            "notes": "",
        },
        "geography_ids": [],
        "related_objects": [],
        "related_evidence": [],
        "scripture_references": [
            {
                "reference": reference,
                "relationship": "direct",
                "temporal_relation": "diachronic",
                "relevance_rationale": "Fixture.",
                "weight": 5,
            }
        ],
        "source_ids": ["evidence-source"],
        "claim_ids": [],
        "external_references": [],
        "metadata": {},
        "notes": "",
    }


def _scripture_objects() -> list[dict[str, object]]:
    objects: list[dict[str, object]] = [
        make_object("whole-book", "theme", "Whole book", ["whole book"], scripture_references=[_ref("Genesis")]),
        make_object("chapter-wide", "theme", "Chapter wide", ["chapter wide"], scripture_references=[_ref("Genesis 6")]),
        make_object("chapter-range", "theme", "Chapter range", ["chapter range"], scripture_references=[_ref("Genesis 1-3")]),
        make_object("cross-chapter", "theme", "Cross chapter", ["cross chapter"], scripture_references=[_ref("Genesis 12:3-15:6")]),
        make_object("verse-range", "theme", "Verse range", ["verse range"], scripture_references=[_ref("Genesis 6:3-8")]),
        make_object("single-verse", "theme", "Single verse", ["single verse"], scripture_references=[_ref("Genesis 1:1")]),
        make_object("outside-query", "theme", "Outside query", ["outside query"], scripture_references=[_ref("Genesis 50:1")]),
        make_object(
            "claim-only",
            "theme",
            "Claim only",
            ["claim only"],
            claims=[
                {
                    "id": "claim-anchor",
                    "claim": "A claim anchored in Genesis 6:5.",
                    "claim_type": "biblical_text",
                    "certainty": "textually_explicit",
                    "dispute_status": "not_disputed",
                    "scripture_references": ["Genesis 6:5"],
                    "source_ids": [],
                    "rationale": "Fixture.",
                }
            ],
        ),
        make_object(
            "evidence-only",
            "theme",
            "Evidence only",
            ["evidence only"],
            evidence_items=[_evidence_item("Genesis 6:10-12")],
            sources=[
                {
                    "id": "evidence-source",
                    "title": "Fixture source",
                    "author": "",
                    "publisher": "",
                    "year": None,
                    "locator": "Genesis 6:10-12",
                    "url": "",
                    "source_type": "scripture",
                    "supports": [],
                    "notes": "",
                }
            ],
        ),
        make_object(
            "note-only",
            "theme",
            "Note only",
            ["note only"],
            interpretive_notes=[
                {
                    "note": "A note anchored in Genesis 6:20.",
                    "note_type": "interpretive-caution",
                    "certainty": "probable",
                    "dispute_status": "historical_uncertainty",
                    "sources": [],
                    "scripture_references": ["Genesis 6:20"],
                    "rationale": "Fixture.",
                }
            ],
        ),
    ]
    for chapter in range(10, 50):
        objects.append(
            make_object(
                f"filler-{chapter}",
                "theme",
                f"Filler {chapter}",
                [f"filler {chapter}"],
                scripture_references=[_ref(f"Genesis {chapter}:1")],
            )
        )
    return objects


def _result_signature(results: list[object]) -> list[tuple[object, ...]]:
    return [
        (
            result.object.id,
            result.score,
            result.match_type,
            tuple(result.matched_terms),
            result.matched_alias,
        )
        for result in results
    ]


def test_ckp5_storage_layout_removes_duplicate_indexes_and_preserves_content(tmp_path: Path) -> None:
    root = tmp_path / "ckl"
    database = tmp_path / "ckl.sqlite"
    write_library(root, _scripture_objects()[:6])
    build_database(root, database)
    report = verify_database(database, root=root)
    assert report["object_count"] == 6
    assert report["file_size"] > 0

    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        keywords_sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'canonical_keywords'"
        ).fetchone()[0]
        assert "WITHOUT ROWID" in keywords_sql.upper()
        indexes = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' AND name NOT LIKE 'sqlite_autoindex%'"
            )
        }
        assert REQUIRED_INDEXES.issubset(indexes)
        for removed in (
            "idx_keywords_term",
            "idx_keywords_term_type",
            "idx_scripture_book",
            "idx_claims_object",
            "idx_sources_object",
            "idx_claim_sources_claim",
            "idx_relationships_source",
            "idx_aliases_normalized_alias",
        ):
            assert removed not in indexes
        assert connection.execute("PRAGMA freelist_count").fetchone()[0] == 0
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        connection.close()


def test_ckp5_indexed_scripture_overlap_matches_full_scan_semantics(tmp_path: Path) -> None:
    root = tmp_path / "ckl"
    database = tmp_path / "ckl.sqlite"
    write_library(root, _scripture_objects())
    build_database(root, database)
    json_library = CanonicalLibrary(root=root).load()
    sqlite_library = SQLiteCanonicalLibrary.from_path(database, root=root)
    try:
        references = (
            "Genesis",
            "Genesis 6",
            "Gen 6",
            "Genesis 6:3-8",
            "Genesis 6:5",
            "Genesis 6:10",
            "Genesis 6:20",
            "Genesis 1",
            "Genesis 1:1",
            "Genesis 1-3",
            "Genesis 12:1-15:6",
            "Genesis 50:1",
            "Genesis 99",
        )
        for reference in references:
            json_results = json_library.retrieve_by_scripture_reference(reference, limit=100)
            sqlite_results = sqlite_library.retrieve_by_scripture_reference(reference, limit=100)
            assert _result_signature(sqlite_results) == _result_signature(json_results), reference
            limited = sqlite_library.retrieve_by_scripture_reference(reference, limit=2)
            assert _result_signature(limited) == _result_signature(sqlite_results[:2]), reference

        chapter_results = {
            result.object.id: result
            for result in sqlite_library.retrieve_by_scripture_reference("Genesis 6", limit=100)
        }
        assert "claims" in chapter_results["claim-only"].matched_fields
        assert "evidence_items" in chapter_results["evidence-only"].matched_fields

        repository = sqlite_library.repository
        query = parse_scripture_query("Genesis 6", book_alias_lookup=repository.book_alias_lookup())
        assert query is not None
        sql, params = _scripture_overlap_query(query)
        plan = " ".join(
            str(row[3]) for row in repository._conn.execute("EXPLAIN QUERY PLAN " + sql, params)
        )
        assert "USING INDEX" in plan
        assert "start_chapter" in plan
        candidates = len(repository._conn.execute(sql, params).fetchall())
        book_rows = sum(
            int(repository._conn.execute(f"SELECT COUNT(*) FROM {table} WHERE book = ?", (query.book,)).fetchone()[0])
            for table in (
                "canonical_scripture_references",
                "canonical_evidence_scripture_references",
                "canonical_claim_scripture_references",
            )
        )
        assert book_rows > 30
        assert candidates <= book_rows * 0.2
        assert candidates > 0
    finally:
        sqlite_library.close()
