"""Measure CKP2 study-database access, SQL statements, rows, and plans."""

from __future__ import annotations

import argparse
import collections
import json
import os
import sqlite3
import statistics
import time
from pathlib import Path
from typing import Any


ROUTES = (
    "/api/narrative-explorer/v1/passages/Genesis/6",
    "/api/narrative-explorer/v1/passages/Acts/2",
    "/api/research/library?scope=all&limit=10",
    "/api/research/library?scope=all&q=covenant&limit=10",
    "/api/research/library?scope=passage&book=Genesis&chapter=6&limit=20",
)

PASSAGES = ("Genesis 6", "Acts 2")


def _stats(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, (95 * len(ordered) + 99) // 100 - 1))
    return {
        "median_ms": round(statistics.median(values), 3),
        "p95_ms": round(ordered[index], 3),
        "min_ms": round(min(values), 3),
        "max_ms": round(max(values), 3),
    }


def _study_path() -> Path:
    return Path(
        os.environ.get(
            "BHF_STUDY_DB_PATH",
            Path(os.environ.get("BHF_DATA_DIR", ".bhf-data")) / "study.sqlite",
        )
    )


def _ckl_path() -> Path:
    return Path(
        os.environ.get("BHF_CKL_DATABASE_PATH", ".bhf-data/ckp1-ckl.sqlite")
    )


def _route_measurements() -> list[dict[str, Any]]:
    from fastapi.testclient import TestClient

    from bhf_web.app import app

    original_connect = sqlite3.connect
    events: list[tuple[str, str]] = []
    connection_counts: collections.Counter[str] = collections.Counter()
    study_path = _study_path()
    ckl_path = _ckl_path()

    def label(database: Any) -> str:
        text = str(database)
        if text.startswith("file:"):
            text = text[5:].split("?")[0]
        return text

    def traced(*args, **kwargs):
        connection = original_connect(*args, **kwargs)
        database = args[0] if args else kwargs.get("database", "")
        name = label(database)
        connection_counts[name] += 1
        connection.set_trace_callback(lambda sql: events.append((name, sql)))
        return connection

    sqlite3.connect = traced
    results: list[dict[str, Any]] = []
    try:
        with TestClient(app) as client:
            for path in ROUTES:
                client.get(path).raise_for_status()
                events.clear()
                connection_counts.clear()
                start = time.perf_counter()
                response = client.get(path)
                request_ms = round((time.perf_counter() - start) * 1000, 3)
                response.raise_for_status()
                route_events = list(events)
                route_connections = collections.Counter(connection_counts)
                unique = collections.Counter(route_events)
                study_statements = sum(
                    1 for database, _sql in route_events if str(study_path) in database
                )
                ckl_statements = sum(
                    1 for database, _sql in route_events if str(ckl_path) in database
                )
                rows_returned = 0
                replay_errors: list[str] = []
                for (database, sql), count in unique.items():
                    normalized = sql.strip()
                    if not normalized.upper().startswith("SELECT"):
                        continue
                    target = ckl_path if str(ckl_path) in database else study_path
                    if not target.is_file():
                        continue
                    try:
                        connection = original_connect(
                            f"file:{target}?mode=ro", uri=True
                        )
                        try:
                            rows = len(connection.execute(normalized).fetchall())
                        finally:
                            connection.close()
                    except Exception as exc:  # noqa: BLE001 - keep trace evidence
                        replay_errors.append(type(exc).__name__)
                        continue
                    rows_returned += rows * count
                repeated = [
                    {
                        "database": database,
                        "executions": count,
                        "sql": " ".join(sql.split())[:180],
                    }
                    for (database, sql), count in sorted(
                        unique.items(), key=lambda item: -item[1]
                    )
                    if count > 1
                ][:10]
                results.append(
                    {
                        "route": path,
                        "status": response.status_code,
                        "bytes": len(response.content),
                        "request_ms": request_ms,
                        "sql_statements": len(route_events),
                        "study_sql_statements": study_statements,
                        "ckl_sql_statements": ckl_statements,
                        "study_connections_opened": sum(
                            count
                            for database, count in route_connections.items()
                            if str(study_path) in database
                        ),
                        "connections_opened": dict(route_connections),
                        "rows_returned_to_python": rows_returned,
                        "repeated_statements": repeated,
                        "replay_errors": replay_errors,
                    }
                )
    finally:
        sqlite3.connect = original_connect
    return results


def _component_measurements() -> list[dict[str, Any]]:
    from bhf_agent.archaeology_service import ArchaeologyService
    from bhf_agent.bible import resolve_passage
    from bhf_web.map_service import (
        get_map_routes_for_passage,
        resolve_places_for_passage,
    )

    study_path = _study_path()
    original_connect = sqlite3.connect
    events: list[str] = []
    connection_count = 0

    def traced(*args, **kwargs):
        nonlocal connection_count
        connection = original_connect(*args, **kwargs)
        connection_count += 1
        connection.set_trace_callback(lambda sql: events.append(sql))
        return connection

    service = ArchaeologyService(study_path)
    results: list[dict[str, Any]] = []
    for reference in PASSAGES:
        book, chapter_text = reference.rsplit(" ", 1)
        chapter = int(chapter_text)
        passage_text = str(
            resolve_passage(book, chapter, None, None).get("selected_text") or ""
        )
        operations = {
            "archaeology_for_passage": lambda: service.for_passage(
                book=book,
                chapter=chapter,
                verse_start=None,
                verse_end=None,
                limit=25,
            ),
            "maps_places_for_passage": lambda: resolve_places_for_passage(
                book=book,
                chapter=chapter,
                verse_start=1,
                verse_end=9999,
                passage_text=passage_text,
                path=study_path,
                include_related_passages=False,
                include_reference_matches=True,
            ),
            "maps_routes_for_passage": lambda: get_map_routes_for_passage(
                book=book,
                chapter=chapter,
                verse_start=1,
                verse_end=9999,
                passage_text=passage_text,
                path=study_path,
                include_reference_matches=True,
            ),
        }
        for label, operation in operations.items():
            operation()
            samples: list[float] = []
            for _ in range(10):
                start = time.perf_counter()
                operation()
                samples.append((time.perf_counter() - start) * 1000)
            sqlite3.connect = traced
            events.clear()
            connection_count = 0
            try:
                operation()
            finally:
                sqlite3.connect = original_connect
            results.append(
                {
                    "passage": reference,
                    "operation": label,
                    **_stats(samples),
                    "connections_opened": connection_count,
                    "sql_statements": len(events),
                }
            )
    return results


def _query_plans() -> dict[str, list[str]]:
    study_path = _study_path()
    if not study_path.is_file():
        return {}
    queries = {
        "archaeology_items_full": (
            "SELECT * FROM archaeology_items "
            "ORDER BY confidence_rank DESC, period, name",
            (),
        ),
        "archaeology_links_by_items": (
            "SELECT * FROM archaeology_scripture_links "
            "WHERE item_id IN (?, ?) "
            "ORDER BY item_id, book, chapter, verse_start, verse_end",
            ("pilate-stone", "gallio-inscription"),
        ),
        "archaeology_links_indexed_passage": (
            "SELECT * FROM archaeology_scripture_links "
            "WHERE item_id IN (?, ?) AND book = ? AND chapter = ? "
            "AND verse_start <= ? AND verse_end >= ? "
            "ORDER BY item_id, book, chapter, verse_start, verse_end",
            ("pilate-stone", "gallio-inscription", "Genesis", 6, 9999, 1),
        ),
        "place_references_indexed_passage": (
            "SELECT * FROM place_references "
            "WHERE book = ? AND chapter = ? AND verse_start <= ? AND verse_end >= ? "
            "ORDER BY book, chapter, verse_start, verse_end",
            ("Genesis", 6, 9999, 1),
        ),
        "place_references_by_ids": (
            "SELECT * FROM place_references WHERE place_id IN (?, ?) "
            "ORDER BY place_id, book, chapter, verse_start, verse_end",
            ("openbible-a094036", "openbible-a2f3001"),
        ),
        "route_references_indexed_passage": (
            "SELECT * FROM route_references "
            "WHERE book = ? AND chapter = ? AND verse_start <= ? AND verse_end >= ? "
            "ORDER BY book, chapter, verse_start, verse_end",
            ("Acts", 2, 9999, 1),
        ),
        "biblical_places_full": (
            "SELECT * FROM biblical_places ORDER BY confidence_rank DESC, name",
            (),
        ),
    }
    plans: dict[str, list[str]] = {}
    connection = sqlite3.connect(f"file:{study_path}?mode=ro", uri=True)
    try:
        for name, (sql, parameters) in queries.items():
            plans[name] = [
                str(row[3]) for row in connection.execute("EXPLAIN QUERY PLAN " + sql, parameters)
            ]
    finally:
        connection.close()
    return plans


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    payload = {
        "routes": _route_measurements(),
        "components": _component_measurements(),
        "query_plans": _query_plans(),
    }
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
