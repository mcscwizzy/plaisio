"""Compute reproducible logical data hashes independent of build timestamps.

The logical hash covers stable source provenance and all lexical data tables.
It excludes surrogate integer row ids, volatile import/build timestamps, and
absolute local source-file paths that can differ between worktrees or hosts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

LOGICAL_TABLES: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    (
        "lexical_entries",
        ("id", "created_at"),
        ("language", "strongs_number", "lemma", "source", "normalized_lemma"),
    ),
    (
        "lexical_sources",
        ("imported_at", "retrieved_at", "source_file"),
        ("source",),
    ),
    (
        "lexical_metadata",
        (),
        ("key",),
    ),
    (
        "verse_words",
        ("id",),
        ("book", "chapter", "verse", "word_position", "language"),
    ),
    (
        "word_forms",
        ("id",),
        ("language", "normalized_form", "lemma", "strongs_number", "source_word_id"),
    ),
    (
        "verse_map",
        (),
        (
            "book", "token_chapter", "token_verse", "token_part",
            "english_chapter", "english_verse", "english_part", "source",
        ),
    ),
    (
        "lexical_mapping_classifications",
        (),
        (
            "language", "source_lemma", "strongs_number", "entry_lemma",
            "macula_lemma",
        ),
    ),
    (
        "lexical_coverage_gaps",
        (),
        ("book", "chapter", "verse", "language", "source"),
    ),
)

VOLATILE_COLUMNS = {
    "id",
    "created_at",
    "imported_at",
    "retrieved_at",
    "source_file",
    "built_at",
}


def _table_exists(connection: sqlite3.Connection, table: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone()
    return row is not None


def compute_logical_hash(database_path: str | Path) -> dict[str, Any]:
    """Return a deterministic logical hash and per-table digests."""

    path = Path(database_path)
    if not path.is_file():
        raise FileNotFoundError(f"lexical SQLite database not found: {path}")
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    overall = hashlib.sha256()
    tables: dict[str, dict[str, Any]] = {}
    try:
        for table, order_columns, fallback_order in LOGICAL_TABLES:
            if not _table_exists(connection, table):
                tables[table] = {"rows": 0, "sha256": "", "counted": False}
                continue
            columns = [
                str(row[1])
                for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
            ]
            stable_columns = [
                column for column in columns if column not in VOLATILE_COLUMNS
            ]
            table_digest = hashlib.sha256()
            table_digest.update(table.encode("utf-8"))
            table_digest.update(b"\0")
            table_digest.update("\x1f".join(stable_columns).encode("utf-8"))
            table_digest.update(b"\0")
            order = [column for column in order_columns if column in columns]
            if not order:
                order = [column for column in fallback_order if column in columns]
            if not order and stable_columns:
                order = list(stable_columns)
            order_sql = ", ".join(f'"{column}"' for column in order) or "rowid"
            select_columns = ", ".join(
                f'"{column}"' for column in stable_columns
            )
            cursor = connection.execute(
                f"SELECT {select_columns} FROM \"{table}\" ORDER BY {order_sql}"
            )
            row_count = 0
            while True:
                batch = cursor.fetchmany(5000)
                if not batch:
                    break
                for row in batch:
                    payload = [row[column] for column in stable_columns]
                    table_digest.update(
                        json.dumps(
                            payload,
                            ensure_ascii=False,
                            separators=(",", ":"),
                            sort_keys=False,
                        ).encode("utf-8")
                    )
                    table_digest.update(b"\n")
                    row_count += 1
            digest_value = table_digest.hexdigest()
            tables[table] = {
                "rows": row_count,
                "sha256": digest_value,
                "counted": True,
            }
            overall.update(table.encode("utf-8"))
            overall.update(b"\0")
            overall.update(digest_value.encode("utf-8"))
            overall.update(b"\n")
    finally:
        connection.close()
    schema_version = 0
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        schema_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
    finally:
        connection.close()
    return {
        "database": str(path),
        "schema_version": schema_version,
        "logical_sha256": overall.hexdigest(),
        "excluded_volatile_columns": sorted(VOLATILE_COLUMNS),
        "tables": tables,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    result = compute_logical_hash(args.database)
    if args.output is not None:
        args.output.write_text(
            json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    if args.json or args.output is None:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(f"Logical data SHA-256: {result['logical_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
