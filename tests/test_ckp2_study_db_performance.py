"""CKP2 regression coverage for study database access and batching."""

from __future__ import annotations

import contextvars
import os
import shutil
import sqlite3
import threading
from pathlib import Path

import pytest

from bhf_agent.archaeology_service import ArchaeologyService
from bhf_agent.db.connection import connect, study_connection_scope
from bhf_agent.study_db import (
    list_archaeology_ckl_links,
    list_archaeology_items,
    list_biblical_places,
    list_place_references,
    list_place_references_for_ids,
    list_place_references_for_passage,
    list_route_references,
    list_route_references_for_ids,
    list_route_references_for_passage,
)
from bhf_web.map_service import resolve_places_for_passage
from tests.support.study_db import initialized_database


def _trace_study_connections(monkeypatch, path: Path):
    real_connect = sqlite3.connect
    statements: list[str] = []
    opened: list[sqlite3.Connection] = []
    target = str(path)

    def traced(database, *args, **kwargs):
        connection = real_connect(database, *args, **kwargs)
        if target in str(database):
            opened.append(connection)
            connection.set_trace_callback(lambda sql: statements.append(sql))
        return connection

    monkeypatch.setattr(sqlite3, "connect", traced)
    return opened, statements


def test_study_connection_scope_reuses_and_closes_connections(tmp_path) -> None:
    database = tmp_path / "study.sqlite"
    initialized_database(database)

    with study_connection_scope():
        first = connect(database)
        second = connect(database)
        assert first is second
        read_only = connect(database, read_only=True)
        assert read_only is not first
        assert first.execute("SELECT 1").fetchone()[0] == 1
        with study_connection_scope():
            assert connect(database) is first
            assert connect(database, read_only=True) is read_only

    with pytest.raises(sqlite3.ProgrammingError):
        first.execute("SELECT 1")
    with pytest.raises(sqlite3.ProgrammingError):
        read_only.execute("SELECT 1")


def test_study_connection_scope_preserves_transaction_semantics(tmp_path) -> None:
    database = tmp_path / "study.sqlite"
    initialized_database(database)

    with study_connection_scope():
        connection = connect(database)
        connection.execute("CREATE TEMP TABLE scope_tx (value TEXT)")
        with connect(database) as scoped:
            scoped.execute("INSERT INTO scope_tx VALUES ('committed')")
        with pytest.raises(RuntimeError):
            with connect(database) as scoped:
                scoped.execute("INSERT INTO scope_tx VALUES ('rolled-back')")
                raise RuntimeError("rollback")
        values = [
            row[0]
            for row in connection.execute("SELECT value FROM scope_tx ORDER BY value")
        ]
        assert values == ["committed"]


def test_study_connection_scope_is_not_shared_across_threads(tmp_path) -> None:
    database = tmp_path / "study.sqlite"
    initialized_database(database)
    connections: dict[str, sqlite3.Connection] = {}
    barrier = threading.Barrier(2)

    def worker(name: str) -> None:
        with study_connection_scope():
            connection = connect(database)
            connections[name] = connection
            barrier.wait(timeout=5)
            assert connection.execute("SELECT 1").fetchone()[0] == 1

    threads = [
        threading.Thread(target=worker, args=(name,)) for name in ("first", "second")
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert all(not thread.is_alive() for thread in threads)
    assert connections["first"] is not connections["second"]

    with study_connection_scope():
        main_connection = connect(database)
        inherited = contextvars.copy_context()

        result: dict[str, object] = {}

        def inherited_worker() -> None:
            inherited_connection = connect(database)
            with study_connection_scope():
                scoped_connection = connect(database)
                result["same_in_worker_scope"] = scoped_connection is connect(database)
                result["connection"] = scoped_connection
            result["inherited_connection"] = inherited_connection
            result["main_connection"] = main_connection

        thread = threading.Thread(target=lambda: inherited.run(inherited_worker))
        thread.start()
        thread.join(timeout=10)
        assert not thread.is_alive()
        assert result["connection"] is not main_connection
        assert result["inherited_connection"] is not main_connection
        assert result["same_in_worker_scope"] is True


def test_biblical_places_cache_clones_and_invalidates_on_replacement(tmp_path) -> None:
    database = tmp_path / "study.sqlite"
    initialized_database(database)
    original = list_biblical_places(path=database)
    assert original
    cached = list_biblical_places(path=database)
    assert cached == original
    place_id = original[0]["id"]
    if cached[0]["aliases"]:
        cached[0]["aliases"].append("cache-mutation-must-not-leak")
        assert "cache-mutation-must-not-leak" not in list_biblical_places(path=database)[0]["aliases"]

    replacement_name = "Cache Replacement Place With A Longer Name"
    initial_match = resolve_places_for_passage(
        book="Genesis",
        chapter=6,
        verse_start=1,
        verse_end=9999,
        passage_text=replacement_name,
        path=database,
        include_related_passages=False,
        include_reference_matches=False,
    )
    assert place_id not in initial_match["matched_place_ids"]

    replacement = tmp_path / "replacement.sqlite"
    shutil.copyfile(database, replacement)
    with sqlite3.connect(replacement) as connection:
        connection.execute(
            "UPDATE biblical_places SET name = ? WHERE id = ?",
            (replacement_name, place_id),
        )
    os.replace(replacement, database)

    updated = list_biblical_places(path=database)
    updated_place = next(place for place in updated if place["id"] == place_id)
    assert updated_place["name"] == replacement_name
    replaced_match = resolve_places_for_passage(
        book="Genesis",
        chapter=6,
        verse_start=1,
        verse_end=9999,
        passage_text=replacement_name,
        path=database,
        include_related_passages=False,
        include_reference_matches=False,
    )
    assert place_id in replaced_match["matched_place_ids"]
    assert replacement_name in replaced_match["matched_terms"][place_id]


def test_archaeology_service_batches_catalog_and_site_reads(tmp_path, monkeypatch) -> None:
    database = tmp_path / "study.sqlite"
    initialized_database(database)
    service = ArchaeologyService(database)
    service.search(limit=100, include_media=True)

    expected_count = len(
        list_archaeology_items(path=database, include_sources=False)
    )
    opened, statements = _trace_study_connections(monkeypatch, database)
    records = service.search(limit=100, include_media=True)
    assert len(records) == expected_count
    assert len(opened) == 1
    assert len(statements) <= 10
    joined = " ".join(" ".join(statements).split())
    assert "archaeology_scripture_links WHERE item_id IN" in joined
    assert "archaeology_media WHERE archaeology_item_id IN" in joined
    assert "archaeology_media WHERE archaeology_item_id = ?" not in joined

    opened.clear()
    statements.clear()
    site = service.get_site("jerusalem-archaeology")
    assert site["related_ckl"]
    assert len(opened) == 1
    assert len(statements) <= 25
    assert sum("FROM archaeology_ckl_links" in sql for sql in statements) == 1

    opened.clear()
    statements.clear()
    related = service.related_to_ckl("ezekiel")
    assert related
    assert len(opened) == 1
    assert len(statements) <= 15


def test_maps_passage_and_batch_reference_loaders_match_full_reads(tmp_path) -> None:
    database = tmp_path / "study.sqlite"
    initialized_database(database)
    all_place_references = list_place_references(path=database)
    passage_place_references = list_place_references_for_passage(
        "John", 9, 7, 11, path=database
    )
    assert passage_place_references
    expected_place_ids = {
        reference["place_id"]
        for reference in all_place_references
        if reference["book"] == "John"
        and reference["chapter"] == 9
        and reference["verse_start"] <= 11
        and reference["verse_end"] >= 7
    }
    assert {reference["place_id"] for reference in passage_place_references} == expected_place_ids
    assert all(
        reference["book"] == "John"
        and reference["chapter"] == 9
        and reference["verse_start"] <= 11
        and reference["verse_end"] >= 7
        for reference in passage_place_references
    )
    grouped_places = list_place_references_for_ids(
        sorted(expected_place_ids), path=database
    )
    assert set(grouped_places) == expected_place_ids
    for place_id, references in grouped_places.items():
        expected_for_place = [
            reference
            for reference in all_place_references
            if reference["place_id"] == place_id
        ]
        assert references == expected_for_place

    all_route_references = list_route_references(path=database)
    passage_route_references = list_route_references_for_passage(
        "Acts", 2, 1, 47, path=database
    )
    expected_route_references = [
        reference
        for reference in all_route_references
        if reference["book"] == "Acts"
        and reference["chapter"] == 2
        and reference["verse_start"] <= 47
        and reference["verse_end"] >= 1
    ]
    assert passage_route_references == expected_route_references
    route_ids = sorted({reference["route_id"] for reference in all_route_references})
    grouped_routes = list_route_references_for_ids(route_ids, path=database)
    assert set(grouped_routes) == set(route_ids)
    for route_id, references in grouped_routes.items():
        assert references == [
            reference
            for reference in all_route_references
            if reference["route_id"] == route_id
        ]


def test_indexed_passage_queries_avoid_full_scans(tmp_path) -> None:
    database = tmp_path / "study.sqlite"
    initialized_database(database)
    with sqlite3.connect(database) as connection:
        place_plan = [
            row[3]
            for row in connection.execute(
                """
                EXPLAIN QUERY PLAN
                SELECT * FROM place_references
                WHERE book = ? AND chapter = ? AND verse_start <= ? AND verse_end >= ?
                ORDER BY book, chapter, verse_start, verse_end
                """,
                ("Genesis", 6, 9999, 1),
            )
        ]
        route_plan = [
            row[3]
            for row in connection.execute(
                """
                EXPLAIN QUERY PLAN
                SELECT * FROM route_references
                WHERE book = ? AND chapter = ? AND verse_start <= ? AND verse_end >= ?
                ORDER BY book, chapter, verse_start, verse_end
                """,
                ("Acts", 2, 9999, 1),
            )
        ]
        archaeology_plan = [
            row[3]
            for row in connection.execute(
                """
                EXPLAIN QUERY PLAN
                SELECT * FROM archaeology_scripture_links
                WHERE item_id IN (?, ?)
                  AND book = ? AND chapter = ? AND verse_start <= ? AND verse_end >= ?
                ORDER BY item_id, book, chapter, verse_start, verse_end
                """,
                ("pilate-stone", "gallio-inscription", "Genesis", 6, 9999, 1),
            )
        ]
    assert any("idx_place_references_reference" in row for row in place_plan)
    assert any("idx_route_references_reference" in row for row in route_plan)
    assert any(
        "idx_archaeology_scripture_links_reference" in row
        or "idx_archaeology_scripture_links_item" in row
        for row in archaeology_plan
    )
    assert not any("SCAN place_references" in row for row in place_plan)
    assert not any("SCAN route_references" in row for row in route_plan)
    assert not any("SCAN archaeology_scripture_links" in row for row in archaeology_plan)


def test_extended_archaeology_helpers_preserve_links_for_site_items(tmp_path) -> None:
    database = tmp_path / "study.sqlite"
    initialized_database(database)
    service = ArchaeologyService(database)
    site = service.get_site("jerusalem-archaeology")
    expected = []
    seen = set()
    for item in site["archaeology_items"]:
        for link in list_archaeology_ckl_links(item["id"], path=database):
            key = (link["ckl_object_id"], link["relationship"])
            if key not in seen:
                seen.add(key)
                expected.append(link)
    assert site["related_ckl"] == expected
