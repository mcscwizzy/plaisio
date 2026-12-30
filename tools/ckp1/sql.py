"""Trace CKL and study-database SQL for CKP1.

Outputs query plans, per-route query counts, rows returned to Python, and
keyword/FTS timing. SQLite's Python API does not expose rows examined directly,
so full-scan table sizes and query rows returned are reported instead.
"""

import collections
import json
import os
import statistics
import sys
import time
from pathlib import Path

from framework.canonical_library.sqlite_repository import SQLiteCanonicalRepository


def timed_samples(fn, samples=21):
    fn()
    times = []
    for _ in range(samples):
        start = time.perf_counter()
        fn()
        times.append((time.perf_counter() - start) * 1000)
    return {
        "first_ms": round(times[0], 3) if times else None,
        "median_ms": round(statistics.median(times), 3),
        "p95_ms": round(sorted(times)[-1], 3),
        "max_ms": round(max(times), 3),
    }


def main():
    database_path = Path(os.environ["BHF_CKL_DATABASE_PATH"])
    repository = SQLiteCanonicalRepository(database_path)
    try:
        print(
            json.dumps(
                {
                    "database": str(database_path),
                    "bytes": database_path.stat().st_size,
                    "counts": {
                        table: repository._conn.execute(
                            f'SELECT COUNT(*) FROM "{table}"'
                        ).fetchone()[0]
                        for table in (
                            "canonical_objects",
                            "canonical_keywords",
                            "canonical_scripture_references",
                            "canonical_evidence_scripture_references",
                            "canonical_claim_scripture_references",
                            "canonical_evidence_items",
                            "canonical_claims",
                        )
                    },
                }
            ),
            flush=True,
        )
        for reference in ("Genesis 6", "Acts 2", "John 10", "Obadiah 1:19"):
            for mode in ("first", "repeat"):
                traced = []
                repository._conn.set_trace_callback(traced.append)
                matches = repository.retrieve_by_scripture_reference(
                    reference, limit=sys.maxsize
                )
                repository._conn.set_trace_callback(None)
                query = next(sql for sql in traced if "UNION ALL" in sql)
                rows = len(list(repository._conn.execute(query)))
                print(
                    json.dumps(
                        {
                            "reference": reference,
                            "mode": mode,
                            "sql_statements": len(traced),
                            "union_rows": rows,
                            "matches": len(matches),
                            "query": query,
                        }
                    ),
                    flush=True,
                )
            if reference == "Genesis 6":
                plan = [
                    row[3]
                    for row in repository._conn.execute(
                        "EXPLAIN QUERY PLAN " + query
                    )
                ]
                print(json.dumps({"plan": "scripture_union", "detail": plan}), flush=True)

        for label, query in (
            (
                "canonical_objects_full_scan",
                "SELECT payload_json FROM canonical_objects ORDER BY id",
            ),
            (
                "keyword_candidate_scan",
                "SELECT DISTINCT object_id FROM canonical_keywords WHERE term IN ('covenant')",
            ),
            (
                "fts_search",
                "SELECT object_id, bm25(canonical_fts) AS rank FROM canonical_fts WHERE canonical_fts MATCH 'covenant'",
            ),
        ):
            plan = [
                row[3]
                for row in repository._conn.execute("EXPLAIN QUERY PLAN " + query)
            ]
            print(json.dumps({"plan": label, "detail": plan}), flush=True)

        for name, fn in (
            ("fts", lambda: repository.search_fts("covenant")),
            ("keyword", lambda: repository.search_keywords("covenant")),
            (
                "retrieve_by_keywords",
                lambda: repository.retrieve_by_keywords("covenant", limit=10),
            ),
        ):
            print(json.dumps({"method": name, **timed_samples(fn, 11)}), flush=True)
    finally:
        repository.close()

    # Trace query counts and rows returned across application routes.
    import sqlite3

    original_connect = sqlite3.connect
    events = []
    connection_stats = collections.Counter()

    def database_label(database):
        text = str(database)
        if text.startswith("file:"):
            text = text[5:].split("?", 1)[0]
        return Path(text).name

    def traced_connect(*args, **kwargs):
        connection = original_connect(*args, **kwargs)
        label = database_label(args[0] if args else kwargs.get("database", ""))
        connection_stats[label] += 1

        def record(statement):
            events.append((label, statement))

        connection.set_trace_callback(record)
        return connection

    sqlite3.connect = traced_connect
    try:
        from fastapi.testclient import TestClient

        from bhf_web.app import app

        with TestClient(app) as client:
            routes = (
                "/api/narrative-explorer/v1/passages/Genesis/6",
                "/api/research/library?scope=all&limit=10",
                "/api/research/library?scope=all&q=covenant&limit=10",
                "/api/research/library?scope=passage&book=Genesis&chapter=6&limit=20",
            )
            for path in routes:
                # Warm the provider and the in-process research catalogue.
                client.get(path).raise_for_status()
                events.clear()
                connection_stats.clear()
                start = time.perf_counter()
                response = client.get(path)
                elapsed_ms = round((time.perf_counter() - start) * 1000, 3)
                response.raise_for_status()
                statement_count = len(events)
                by_database = collections.Counter(label for label, _sql in events)
                unique = collections.Counter(events)
                repeated = [
                    (label, count, sql)
                    for (label, sql), count in unique.items()
                    if count > 1
                ]
                # Count rows returned for each distinct SELECT by replaying it
                # on a read-only connection. The traced text has parameters
                # substituted by SQLite.
                study_path = Path(
                    os.environ.get(
                        "BHF_STUDY_DB_PATH",
                        Path(os.environ.get("BHF_DATA_DIR", ".bhf-data"))
                        / "study.sqlite",
                    )
                )
                replay = {}
                rows_returned_total = 0
                for (label, sql), count in unique.items():
                    normalized = sql.strip()
                    if not normalized.upper().startswith("SELECT"):
                        continue
                    target = database_path if "ckp1-ckl" in label else study_path
                    if not target.is_file():
                        continue
                    try:
                        connection = original_connect(
                            f"file:{target}?mode=ro", uri=True
                        )
                        try:
                            rows = len(connection.execute(sql).fetchall())
                        finally:
                            connection.close()
                    except Exception as exc:  # noqa: BLE001 - keep trace evidence
                        replay[normalized[:120]] = {
                            "error": type(exc).__name__,
                            "count": count,
                        }
                        continue
                    rows_returned_total += rows * count
                    replay[normalized[:120]] = {"rows": rows, "executions": count}
                print(
                    json.dumps(
                        {
                            "route": path,
                            "status": response.status_code,
                            "bytes": len(response.content),
                            "request_ms": elapsed_ms,
                            "sql_statements": statement_count,
                            "connections_opened": dict(connection_stats),
                            "statements_by_database": dict(by_database),
                            "unique_statements": len(unique),
                            "rows_returned_to_python": rows_returned_total,
                            "repeated_statements": [
                                {
                                    "database": label,
                                    "executions": count,
                                    "sql": " ".join(sql.split())[:180],
                                }
                                for label, count, sql in sorted(
                                    repeated, key=lambda item: -item[1]
                                )[:12]
                            ],
                            "replay_errors": [
                                value for value in replay.values() if "error" in value
                            ],
                        }
                    ),
                    flush=True,
                )
    finally:
        sqlite3.connect = original_connect

    # Study-database query plans for the dominant full-table reads.
    study_path = Path(
        os.environ.get(
            "BHF_STUDY_DB_PATH",
            Path(os.environ.get("BHF_DATA_DIR", ".bhf-data")) / "study.sqlite",
        )
    )
    if study_path.is_file():
        connection = sqlite3.connect(f"file:{study_path}?mode=ro", uri=True)
        try:
            plan_queries = (
                (
                    "study_archaeology_items",
                    "SELECT * FROM archaeology_items ORDER BY confidence_rank DESC, period, name",
                ),
                (
                    "study_archaeology_links",
                    "SELECT * FROM archaeology_scripture_links WHERE item_id = 'a' ORDER BY book, chapter, verse_start, verse_end",
                ),
                (
                    "study_archaeology_media",
                    "SELECT * FROM archaeology_media WHERE archaeology_item_id = 'a' ORDER BY title, id",
                ),
                (
                    "study_biblical_places",
                    "SELECT * FROM biblical_places ORDER BY confidence_rank DESC, name",
                ),
                (
                    "study_place_references",
                    "SELECT * FROM place_references ORDER BY book, chapter, verse_start, verse_end",
                ),
                (
                    "study_map_routes",
                    "SELECT * FROM map_routes ORDER BY confidence_rank DESC, name",
                ),
                (
                    "study_archaeology_sites",
                    "SELECT * FROM archaeology_sites ORDER BY confidence_rank DESC, name",
                ),
            )
            for label, query in plan_queries:
                plan = [
                    row[3]
                    for row in connection.execute("EXPLAIN QUERY PLAN " + query)
                ]
                print(json.dumps({"plan": label, "detail": plan}), flush=True)
        finally:
            connection.close()


if __name__ == "__main__":
    main()
