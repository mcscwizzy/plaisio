"""Measure CKL Scripture overlap retrieval candidate rows and latency.

Usage:
  python tools/ckp5/scripture.py [--database <path>] [--factor 1|2|5|10]
  python tools/ckp5/scripture.py --database <path> --json-output <path>

Without --database, a disposable synthetic database is built for the requested
factor using the same replication approach as the CKP1/CKP4 scale tools.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from framework.canonical_library.database_builder import _write_database
from framework.canonical_library.loader import CanonicalLibrary
from framework.canonical_library.scripture import (
    ScriptureReferenceSpan,
    parse_scripture_query,
    scripture_reference_overlaps,
)
from framework.canonical_library.sqlite_repository import SQLiteCanonicalRepository


REFERENCES = (
    "Genesis 6",
    "Genesis 1",
    "Genesis 1:1",
    "Genesis 6:1-22",
    "Genesis 12:3; 15:6",
    "Exodus 3",
    "Acts 2",
    "John 10",
    "John 10:30-38",
    "Obadiah 1:19",
)


def p95(values: list[float]) -> float:
    ordered = sorted(values)
    position = max(0, min(len(ordered) - 1, (95 * len(ordered) + 99) // 100 - 1))
    return round(ordered[position], 3)


def timing(fn, *, warmups: int = 2, samples: int = 15) -> dict[str, float]:
    for _ in range(warmups):
        fn()
    timings: list[float] = []
    for _ in range(samples):
        started = time.perf_counter()
        fn()
        timings.append((time.perf_counter() - started) * 1000)
    return {
        "median_ms": round(statistics.median(timings), 3),
        "p95_ms": p95(timings),
        "min_ms": round(min(timings), 3),
        "max_ms": round(max(timings), 3),
        "samples": samples,
    }


def _legacy_book_rows(connection, book: str) -> int:
    return int(
        connection.execute(
            """
            SELECT (
                SELECT COUNT(*) FROM canonical_scripture_references WHERE book = ?
            ) + (
                SELECT COUNT(*) FROM canonical_evidence_scripture_references WHERE book = ?
            ) + (
                SELECT COUNT(*) FROM canonical_claim_scripture_references WHERE book = ?
            )
            """,
            (book, book, book),
        ).fetchone()[0]
    )


def _brute_force_matches(repository: SQLiteCanonicalRepository, reference: str) -> list[str]:
    lookup = repository.book_alias_lookup()
    query = parse_scripture_query(reference, book_alias_lookup=lookup)
    if query is None:
        return []
    rows = repository._conn.execute(
        """
        SELECT object_id, book, start_chapter, start_verse, end_chapter, end_verse
        FROM canonical_scripture_references WHERE book = ?
        UNION ALL
        SELECT object_id, book, start_chapter, start_verse, end_chapter, end_verse
        FROM canonical_evidence_scripture_references WHERE book = ?
        UNION ALL
        SELECT object_id, book, start_chapter, start_verse, end_chapter, end_verse
        FROM canonical_claim_scripture_references WHERE book = ?
        """,
        (query.book, query.book, query.book),
    ).fetchall()
    matches: set[str] = set()
    for row in rows:
        candidate = ScriptureReferenceSpan(
            book=str(row["book"]),
            start_chapter=row["start_chapter"],
            start_verse=row["start_verse"],
            end_chapter=row["end_chapter"],
            end_verse=row["end_verse"],
        )
        if scripture_reference_overlaps(query, candidate):
            matches.add(str(row["object_id"]))
    return sorted(matches)


def _capture_query_rows(repository: SQLiteCanonicalRepository, reference: str) -> int:
    traced: list[str] = []
    repository._conn.set_trace_callback(traced.append)
    try:
        repository.retrieve_by_scripture_reference(reference, limit=sys.maxsize)
    finally:
        repository._conn.set_trace_callback(None)
    union_sql = next((sql for sql in traced if "UNION ALL" in sql), None)
    if union_sql is None:
        return 0
    return len(repository._conn.execute(union_sql).fetchall())


def _plan_detail(repository: SQLiteCanonicalRepository, reference: str) -> list[str]:
    traced: list[str] = []
    repository._conn.set_trace_callback(traced.append)
    try:
        repository.retrieve_by_scripture_reference(reference, limit=5)
    finally:
        repository._conn.set_trace_callback(None)
    union_sql = next((sql for sql in traced if "UNION ALL" in sql), None)
    if union_sql is None:
        return []
    return [
        str(row[3])
        for row in repository._conn.execute("EXPLAIN QUERY PLAN " + union_sql)
    ]


def _measure_repository(repository: SQLiteCanonicalRepository, references: tuple[str, ...]) -> dict[str, Any]:
    results: dict[str, Any] = {}
    for reference in references:
        query = parse_scripture_query(reference, book_alias_lookup=repository.book_alias_lookup())
        book_rows = _legacy_book_rows(repository._conn, query.book) if query is not None else 0
        sql_rows = _capture_query_rows(repository, reference)
        matches = repository.retrieve_by_scripture_reference(reference, limit=sys.maxsize)
        brute_force_ids = _brute_force_matches(repository, reference)
        result_ids = sorted(result.object.id for result in matches)
        results[reference] = {
            "book": query.book if query is not None else None,
            "legacy_book_rows": book_rows,
            "sql_candidate_rows": sql_rows,
            "candidate_reduction_percent": (
                round((1 - sql_rows / book_rows) * 100, 2) if book_rows else 0.0
            ),
            "matches": len(matches),
            "result_ids": result_ids,
            "brute_force_ids": brute_force_ids,
            "exact_match": result_ids == brute_force_ids,
            "latency": timing(
                lambda reference=reference: repository.retrieve_by_scripture_reference(
                    reference, limit=sys.maxsize
                ),
                warmups=2,
                samples=15,
            ),
            "plan": _plan_detail(repository, reference),
        }
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database")
    parser.add_argument("--factor", type=int, choices=(1, 2, 5, 10), default=1)
    parser.add_argument("--json-output")
    parser.add_argument(
        "--allow-mismatch",
        action="store_true",
        help="Report mismatches without failing (used while comparing legacy baselines)",
    )
    args = parser.parse_args()

    temp_context = None
    if args.database:
        database = Path(args.database)
        factor = args.factor
    else:
        factor = args.factor
        library = CanonicalLibrary().load()
        original = list(library.objects_by_id.values())
        for n in range(1, factor):
            for item in original:
                replica = replace(item, id=f"ckp5-{n}-{item.id}")
                library.objects_by_id[replica.id] = replica
        temp_context = tempfile.TemporaryDirectory(prefix="ckp5-scripture-")
        database = Path(temp_context.name) / "synthetic.sqlite"
        started = time.perf_counter()
        _write_database(
            database,
            library=library,
            inventory_fingerprint="synthetic",
            manifest_fingerprint="synthetic",
            source_inventory_signature="synthetic",
        )
        build_seconds = round(time.perf_counter() - started, 3)
        print(
            json.dumps(
                {
                    "factor": factor,
                    "build_seconds": build_seconds,
                    "database_bytes": database.stat().st_size,
                    "objects": len(library.objects_by_id),
                }
            ),
            flush=True,
        )

    repository = SQLiteCanonicalRepository(database, read_only=True)
    try:
        measurements = _measure_repository(repository, REFERENCES)
        summary = {
            "database": str(database),
            "factor": factor,
            "size_bytes": database.stat().st_size,
            "references": measurements,
            "all_exact_match": all(item["exact_match"] for item in measurements.values()),
        }
        if args.json_output:
            output = Path(args.json_output)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")
        print(json.dumps(summary, indent=2, sort_keys=True), flush=True)
        if not summary["all_exact_match"] and not args.allow_mismatch:
            return 1
    finally:
        repository.close()
        if temp_context is not None:
            temp_context.cleanup()
    return 0


if __name__ == "__main__":
    sys.exit(main())
