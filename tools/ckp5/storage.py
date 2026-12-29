"""Audit CKL SQLite storage by object, row counts, and query plans.

Usage: python tools/ckp5/storage.py --database <path> [--json-output <path>]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any


PAGE_SIZE_PRAGMAS = ("page_size", "page_count", "freelist_count", "auto_vacuum", "journal_mode")


def _row_dicts(connection: sqlite3.Connection, query: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    cursor = connection.execute(query, params)
    columns = [description[0] for description in cursor.description or []]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def audit_database(database: Path) -> dict[str, Any]:
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        connection.row_factory = sqlite3.Row
        pragmas = {
            name: connection.execute(f"PRAGMA {name}").fetchone()[0]
            for name in PAGE_SIZE_PRAGMAS
        }
        page_size = int(pragmas["page_size"])
        page_count = int(pragmas["page_count"])
        freelist_count = int(pragmas["freelist_count"])
        file_size = database.stat().st_size

        dbstat_available = True
        try:
            objects = _row_dicts(
                connection,
                """
                SELECT
                    name,
                    SUM(pgsize) AS bytes,
                    SUM(payload) AS payload_bytes,
                    SUM(unused) AS unused_bytes,
                    COUNT(*) AS pages,
                    SUM(CASE WHEN pagetype = 'leaf' THEN 1 ELSE 0 END) AS leaf_pages,
                    SUM(CASE WHEN pagetype = 'internal' THEN 1 ELSE 0 END) AS internal_pages
                FROM dbstat
                GROUP BY name
                ORDER BY bytes DESC, name
                """,
            )
        except sqlite3.DatabaseError:
            dbstat_available = False
            objects = []

        total_object_bytes = sum(int(item["bytes"]) for item in objects)
        for item in objects:
            item["share_percent"] = round(int(item["bytes"]) / file_size * 100, 3) if file_size else 0.0
            item["page_fill_percent"] = (
                round(int(item["payload_bytes"]) / int(item["bytes"]) * 100, 3)
                if int(item["bytes"])
                else 0.0
            )

        table_counts: dict[str, int] = {}
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            )
        ]
        for table in tables:
            try:
                table_counts[table] = int(
                    connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                )
            except sqlite3.DatabaseError:
                table_counts[table] = -1

        total_payload = sum(int(item["payload_bytes"]) for item in objects)
        total_unused = sum(int(item["unused_bytes"]) for item in objects)
        total_pages = sum(int(item["pages"]) for item in objects)

        keyword_stats: dict[str, Any] = {}
        if "canonical_keywords" in table_counts and table_counts["canonical_keywords"] > 0:
            keyword_stats = {
                "rows": table_counts["canonical_keywords"],
                "distinct_terms": int(
                    connection.execute(
                        "SELECT COUNT(DISTINCT term) FROM canonical_keywords"
                    ).fetchone()[0]
                ),
                "distinct_term_object_pairs": int(
                    connection.execute(
                        "SELECT COUNT(*) FROM (SELECT DISTINCT term, object_id FROM canonical_keywords)"
                    ).fetchone()[0]
                ),
                "distinct_term_field_pairs": int(
                    connection.execute(
                        "SELECT COUNT(*) FROM (SELECT DISTINCT term, field_name FROM canonical_keywords)"
                    ).fetchone()[0]
                ),
                "avg_term_length": round(
                    float(
                        connection.execute(
                            "SELECT AVG(LENGTH(term)) FROM canonical_keywords"
                        ).fetchone()[0]
                        or 0.0
                    ),
                    3,
                ),
                "max_term_length": int(
                    connection.execute(
                        "SELECT COALESCE(MAX(LENGTH(term)), 0) FROM canonical_keywords"
                    ).fetchone()[0]
                ),
                "rows_by_field": [
                    {
                        "field_name": str(row[0]),
                        "rows": int(row[1]),
                        "distinct_terms": int(row[2]),
                        "distinct_objects": int(row[3]),
                    }
                    for row in connection.execute(
                        """
                        SELECT field_name, COUNT(*), COUNT(DISTINCT term), COUNT(DISTINCT object_id)
                        FROM canonical_keywords
                        GROUP BY field_name
                        ORDER BY COUNT(*) DESC, field_name
                        """
                    )
                ],
            }

        index_rows = _row_dicts(
            connection,
            """
            SELECT name, tbl_name, sql
            FROM sqlite_master
            WHERE type = 'index'
            ORDER BY tbl_name, name
            """,
        )
        index_definitions: dict[tuple[str, str], str] = {}
        for row in connection.execute(
            "SELECT name, tbl_name, sql FROM sqlite_master WHERE type = 'index'"
        ):
            if str(row["name"]).startswith("sqlite_autoindex_"):
                index_definitions[(str(row["name"]), str(row["tbl_name"]))] = "PRIMARY KEY / UNIQUE"
            else:
                index_definitions[(str(row["name"]), str(row["tbl_name"]))] = str(row["sql"] or "")

        query_plans = _query_plans(connection)

        fts_tables = sorted(
            name
            for name in table_counts
            if name.startswith("canonical_fts")
        )
        fts_bytes = sum(
            int(item["bytes"]) for item in objects if str(item["name"]).startswith("canonical_fts")
        )

        report = {
            "database": str(database),
            "file_size": file_size,
            "page_size": page_size,
            "page_count": page_count,
            "computed_pages": page_count * page_size,
            "freelist_count": freelist_count,
            "freelist_bytes": freelist_count * page_size,
            "freelist_percent": round(freelist_count / page_count * 100, 3) if page_count else 0.0,
            "auto_vacuum": int(pragmas["auto_vacuum"]),
            "journal_mode": str(pragmas["journal_mode"]),
            "dbstat_available": dbstat_available,
            "dbstat_object_bytes": total_object_bytes,
            "dbstat_payload_bytes": total_payload,
            "dbstat_unused_bytes": total_unused,
            "dbstat_pages": total_pages,
            "page_fill_percent": (
                round(total_payload / total_object_bytes * 100, 3)
                if total_object_bytes
                else 0.0
            ),
            "fts_tables": fts_tables,
            "fts_bytes": fts_bytes,
            "fts_percent": round(fts_bytes / file_size * 100, 3) if file_size else 0.0,
            "table_counts": table_counts,
            "top_objects": objects[:30],
            "objects": objects,
            "keywords": keyword_stats,
            "indexes": [
                {
                    "name": str(row["name"]),
                    "table": str(row["tbl_name"]),
                    "definition": index_definitions.get((str(row["name"]), str(row["tbl_name"])), ""),
                }
                for row in index_rows
                if str(row["name"]) not in {"sqlite_autoindex_canonical_keywords_1"}
                or True
            ],
            "query_plans": query_plans,
        }
        return report
    finally:
        connection.close()


def _query_plans(connection: sqlite3.Connection) -> dict[str, list[str]]:
    queries = {
        "keyword_term_in": "SELECT DISTINCT object_id FROM canonical_keywords WHERE term IN ('covenant','abraham')",
        "keyword_object_eq": "SELECT field_name, term FROM canonical_keywords WHERE object_id = 'covenant' ORDER BY field_name, term",
        "keyword_object_term_in": "SELECT object_id, field_name, term FROM canonical_keywords WHERE object_id IN ('covenant','abraham') AND term IN ('covenant','abraham') ORDER BY object_id, field_name, term",
        "scripture_book": "SELECT object_id, reference_text, book, start_chapter, start_verse, end_chapter, end_verse FROM canonical_scripture_references WHERE book = 'Genesis'",
        "scripture_overlap_legacy": (
            "SELECT object_id, reference_text, book, start_chapter, start_verse, end_chapter, end_verse, 'object' AS link_kind "
            "FROM canonical_scripture_references WHERE book = 'Genesis' "
            "UNION ALL "
            "SELECT object_id, reference_text, book, start_chapter, start_verse, end_chapter, end_verse, 'evidence' AS link_kind "
            "FROM canonical_evidence_scripture_references WHERE book = 'Genesis' "
            "UNION ALL "
            "SELECT object_id, reference_text, book, start_chapter, start_verse, end_chapter, end_verse, 'claim' AS link_kind "
            "FROM canonical_claim_scripture_references WHERE book = 'Genesis' "
            "ORDER BY object_id, reference_text"
        ),
        "fts_search": "SELECT object_id, bm25(canonical_fts) AS rank FROM canonical_fts WHERE canonical_fts MATCH 'covenant'",
        "fts_count": "SELECT COUNT(*) FROM canonical_fts",
    }
    plans: dict[str, list[str]] = {}
    for name, sql in queries.items():
        try:
            plans[name] = [
                str(row[3])
                for row in connection.execute("EXPLAIN QUERY PLAN " + sql)
            ]
        except sqlite3.DatabaseError as exc:
            plans[name] = [f"error: {exc}"]
    return plans


def compare_databases(baseline: Path, current: Path) -> dict[str, Any]:
    """Compare logical CKL table contents between two SQLite databases."""

    def close_connection(path: Path) -> sqlite3.Connection:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        connection.text_factory = str
        return connection

    def table_rows(connection: sqlite3.Connection, table: str) -> tuple[int, str]:
        if table == "ckl_metadata":
            query = "SELECT key, value FROM ckl_metadata WHERE key != 'build_timestamp' ORDER BY key"
        elif table.startswith("canonical_fts") and table != "canonical_fts":
            return 0, ""
        else:
            cursor = connection.execute(f'SELECT * FROM "{table}"')
            column_count = len(cursor.description or ())
            query = f'SELECT * FROM "{table}" ORDER BY ' + ", ".join(
                str(index) for index in range(1, column_count + 1)
            )
        digest = hashlib.sha256()
        count = 0
        for row in connection.execute(query):
            count += 1
            values = []
            for value in row:
                if isinstance(value, (bytes, bytearray)):
                    values.append(["bytes", bytes(value).hex()])
                else:
                    values.append(value)
            digest.update(json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
            digest.update(b"\n")
        return count, digest.hexdigest()

    base = close_connection(baseline)
    cur = close_connection(current)
    try:
        tables = [
            str(row[0])
            for row in base.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            )
            if not str(row[0]).startswith("sqlite_")
        ]
        current_tables = {
            str(row[0])
            for row in cur.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            )
            if not str(row[0]).startswith("sqlite_")
        }
        differences: list[dict[str, Any]] = []
        table_results: dict[str, dict[str, Any]] = {}
        for table in tables:
            if table not in current_tables:
                differences.append({"table": table, "reason": "missing in current"})
                continue
            base_count, base_hash = table_rows(base, table)
            cur_count, cur_hash = table_rows(cur, table)
            same = base_count == cur_count and base_hash == cur_hash
            table_results[table] = {
                "baseline_count": base_count,
                "current_count": cur_count,
                "baseline_sha256": base_hash,
                "current_sha256": cur_hash,
                "identical": same,
            }
            if not same:
                differences.append(
                    {
                        "table": table,
                        "reason": "row content or count mismatch",
                        "baseline_count": base_count,
                        "current_count": cur_count,
                    }
                )
        for table in sorted(current_tables - set(tables)):
            differences.append({"table": table, "reason": "extra in current"})
        return {
            "baseline": str(baseline),
            "current": str(current),
            "identical": not differences,
            "differences": differences,
            "tables": table_results,
        }
    finally:
        base.close()
        cur.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True)
    parser.add_argument("--json-output")
    parser.add_argument("--compare-database", help="Compare logical table contents to this baseline database")
    args = parser.parse_args()

    report = audit_database(Path(args.database))
    if args.compare_database:
        report["comparison"] = compare_databases(Path(args.compare_database), Path(args.database))
    if args.json_output:
        output = Path(args.json_output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")

    print(f"Database: {report['database']}")
    print(f"File size: {report['file_size']:,} bytes ({report['page_count']} pages of {report['page_size']})")
    print(
        f"Freelist: {report['freelist_count']} pages ({report['freelist_bytes']:,} bytes, "
        f"{report['freelist_percent']}%) auto_vacuum={report['auto_vacuum']} journal={report['journal_mode']}"
    )
    print(
        f"dbstat payload: {report['dbstat_payload_bytes']:,} / {report['dbstat_object_bytes']:,} bytes "
        f"({report['page_fill_percent']}% page fill), unused={report['dbstat_unused_bytes']:,}"
    )
    print(f"FTS bytes: {report['fts_bytes']:,} ({report['fts_percent']}%)")
    print()
    print("Top storage objects:")
    for item in report["top_objects"]:
        print(
            f"  {item['name']:55} {int(item['bytes']):12,} {item['share_percent']:6.2f}% "
            f"payload={int(item['payload_bytes']):12,} unused={int(item['unused_bytes']):9,} "
            f"fill={item['page_fill_percent']:5.1f}%"
        )
    if report["keywords"]:
        keywords = report["keywords"]
        print()
        print(
            f"canonical_keywords: rows={keywords['rows']:,} distinct_terms={keywords['distinct_terms']:,} "
            f"term_object_pairs={keywords['distinct_term_object_pairs']:,} "
            f"avg_term_length={keywords['avg_term_length']}"
        )
    print()
    print("Query plans:")
    for name, plan in report["query_plans"].items():
        print(f"  {name}:")
        for line in plan:
            print(f"    {line}")
    if "comparison" in report:
        comparison = report["comparison"]
        print()
        print(
            f"Logical comparison vs {comparison['baseline']}: "
            f"{'identical' if comparison['identical'] else 'DIFFERENCES'} "
            f"({len(comparison['tables'])} tables)"
        )
        for difference in comparison["differences"]:
            print(f"  {difference}")
        if not comparison["identical"]:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
