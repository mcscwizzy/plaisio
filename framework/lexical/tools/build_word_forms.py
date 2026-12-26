"""Rebuild the derived ``word_forms`` table from verified verse tokens."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from ..schema import SCHEMA_VERSION, ensure_lexical_schema


def build_word_forms(database_path: str | Path) -> dict[str, Any]:
    """Replace ``word_forms`` with deterministic unique inflection rows.

    Each row represents one distinct tuple of language, surface form, lemma,
    Strong's number, and morphology code from ``verse_words``. The row keeps a
    representative lexicon link and token provenance; ``source_word_id`` is a
    stable hash of the tuple so rebuilds are reproducible.
    """

    database = Path(database_path)
    if not database.is_file():
        raise FileNotFoundError(f"lexical SQLite database not found: {database}")
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    counts = {"word_forms": 0, "hebrew": 0, "aramaic": 0, "greek": 0}
    try:
        with connection:
            ensure_lexical_schema(connection)
            connection.execute("DELETE FROM word_forms")
            groups = connection.execute(
                """
                SELECT
                    language, surface_form, normalized_form, lemma,
                    normalized_lemma, normalized_lemma_exact, strongs_number,
                    morphology_code, MIN(id) AS representative_id
                FROM verse_words
                GROUP BY
                    language, surface_form, normalized_form, lemma,
                    normalized_lemma, normalized_lemma_exact, strongs_number,
                    morphology_code
                ORDER BY
                    language, normalized_form, lemma, strongs_number,
                    morphology_code, surface_form
                """
            ).fetchall()
            rows: list[tuple[Any, ...]] = []
            for group in groups:
                representative = connection.execute(
                    """
                    SELECT transliteration, normalized_transliteration,
                           morphology_json, lexicon_entry_id, source,
                           strongs_source, resolution_status, resolution_reason
                    FROM verse_words
                    WHERE id = ?
                    """,
                    (int(group["representative_id"]),),
                ).fetchone()
                identity = (
                    f"{group['language']}|{group['surface_form']}|"
                    f"{group['normalized_form']}|{group['lemma']}|"
                    f"{group['strongs_number'] or ''}|{group['morphology_code'] or ''}"
                )
                source_word_id = "form-" + hashlib.sha1(identity.encode("utf-8")).hexdigest()[:20]
                rows.append(
                    (
                        group["language"],
                        group["surface_form"],
                        group["normalized_form"],
                        group["lemma"],
                        group["normalized_lemma"],
                        group["normalized_lemma_exact"],
                        representative["transliteration"],
                        representative["normalized_transliteration"],
                        group["strongs_number"],
                        group["morphology_code"],
                        representative["morphology_json"],
                        representative["lexicon_entry_id"],
                        representative["source"],
                        source_word_id,
                        representative["strongs_source"],
                        representative["resolution_status"],
                        representative["resolution_reason"],
                    )
                )
            connection.executemany(
                """
                INSERT INTO word_forms (
                    language, surface_form, normalized_form, lemma,
                    normalized_lemma, normalized_lemma_exact, transliteration,
                    normalized_transliteration, strongs_number, morphology_code,
                    morphology_json, lexicon_entry_id, source, source_word_id,
                    strongs_source, resolution_status, resolution_reason
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            for row in connection.execute(
                "SELECT language, COUNT(*) AS count FROM word_forms GROUP BY language"
            ):
                counts[str(row["language"])] = int(row["count"])
            counts["word_forms"] = len(rows)
    finally:
        connection.close()
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    counts = build_word_forms(args.database)
    if args.json:
        print(json.dumps(counts, indent=2, sort_keys=True))
    else:
        print("Built lexical word forms.")
        print(f"Word forms: {counts['word_forms']}")
        print(f"Hebrew: {counts['hebrew']}")
        print(f"Aramaic: {counts['aramaic']}")
        print(f"Greek: {counts['greek']}")
        print(f"Database: {args.database}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
