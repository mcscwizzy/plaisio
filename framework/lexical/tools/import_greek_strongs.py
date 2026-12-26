"""Import verified Greek lemma-to-Strong's mappings from MACULA Greek SBLGNT.

Only the ``strong`` field and reference position are read from the pinned
MACULA Greek XML. No SBLGNT text, gloss, sense, or semantic-domain field is
imported. MACULA Greek is licensed CC BY 4.0 (Biblica, Inc.); see LICENSE.md at
the pinned revision.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from ..provenance import hash_source_paths
from ..schema import SCHEMA_VERSION, ensure_lexical_schema

DEFAULT_SOURCE = "MACULA Greek SBLGNT Strongs Mapping"
DEFAULT_LICENSE = "CC BY 4.0"
DEFAULT_LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
DEFAULT_ATTRIBUTION = (
    "MACULA Greek Linguistic Datasets, available at "
    "https://github.com/Clear-Bible/macula-greek/"
)
DEFAULT_REDISTRIBUTION = (
    "CC BY 4.0 attribution required; imports lemma-to-Strong's mapping fields "
    "only (no SBLGNT text, glosses, senses, or semantic domains)"
)

MACULA_BOOKS = {
    "MAT": "Matthew",
    "MRK": "Mark",
    "LUK": "Luke",
    "JHN": "John",
    "ACT": "Acts",
    "ROM": "Romans",
    "1CO": "1 Corinthians",
    "2CO": "2 Corinthians",
    "GAL": "Galatians",
    "EPH": "Ephesians",
    "PHP": "Philippians",
    "COL": "Colossians",
    "1TH": "1 Thessalonians",
    "2TH": "2 Thessalonians",
    "1TI": "1 Timothy",
    "2TI": "2 Timothy",
    "TIT": "Titus",
    "PHM": "Philemon",
    "HEB": "Hebrews",
    "JAS": "James",
    "1PE": "1 Peter",
    "2PE": "2 Peter",
    "1JN": "1 John",
    "2JN": "2 John",
    "3JN": "3 John",
    "JUD": "Jude",
    "REV": "Revelation",
}

_REF_RE = re.compile(r"([1-3]?[A-Z]{2,3}) (\d+):(\d+)!(\d+)")


def read_macula_greek_strongs(path: str | Path) -> dict[tuple[str, int, int, int], str]:
    """Return ``(book, chapter, verse, position) -> raw strong`` mappings."""

    directory = Path(path)
    if not directory.is_dir():
        raise NotADirectoryError(f"MACULA Greek directory not found: {directory}")
    files = sorted(directory.glob("*.xml"))
    if not files:
        raise FileNotFoundError(f"no MACULA Greek XML files found in {directory}")
    mappings: dict[tuple[str, int, int, int], str] = {}
    for file_path in files:
        root = ET.parse(file_path).getroot()
        for element in root.iter():
            if not str(element.tag).endswith("w"):
                continue
            ref = str(element.attrib.get("ref") or "").strip()
            if not ref:
                continue
            match = _REF_RE.fullmatch(ref)
            if match is None:
                continue
            book_code, chapter, verse, position = match.groups()
            book = MACULA_BOOKS.get(book_code)
            if not book:
                continue
            mappings[(book, int(chapter), int(verse), int(position))] = str(
                element.attrib.get("strong") or ""
            ).strip()
    return mappings


def import_greek_strongs(
    database_path: str | Path,
    *,
    macula_dir: str | Path,
    source_url: str = "https://github.com/Clear-Bible/macula-greek",
    revision: str | None = None,
    license_name: str = DEFAULT_LICENSE,
    license_url: str = DEFAULT_LICENSE_URL,
    attribution: str = DEFAULT_ATTRIBUTION,
    redistribution_status: str = DEFAULT_REDISTRIBUTION,
) -> dict[str, Any]:
    database = Path(database_path)
    if not database.is_file():
        raise FileNotFoundError(f"lexical SQLite database not found: {database}")
    directory = Path(macula_dir)
    mappings = read_macula_greek_strongs(directory)
    source_files = sorted(str(path) for path in directory.glob("*.xml"))
    content_hash = hash_source_paths(source_files)
    resolved_revision = str(revision or "").strip() or f"local-{content_hash[:12]}"
    now = datetime.now(timezone.utc).isoformat()
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    counts = {
        "mappings": len(mappings),
        "matched_tokens": 0,
        "updated_tokens": 0,
        "resolved": 0,
        "compound_form": 0,
        "mapping_missing": 0,
        "strongs_not_in_dictionary": 0,
        "unmatched_tokens": 0,
        "conflicting_strongs": 0,
    }
    try:
        with connection:
            ensure_lexical_schema(connection)
            connection.execute(
                """
                INSERT INTO lexical_sources (
                    source, license, attribution, source_url, revision, imported_at,
                    source_file, license_url, redistribution_status, content_hash,
                    retrieved_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source) DO UPDATE SET
                    license = excluded.license,
                    attribution = excluded.attribution,
                    source_url = excluded.source_url,
                    revision = excluded.revision,
                    imported_at = excluded.imported_at,
                    source_file = excluded.source_file,
                    license_url = excluded.license_url,
                    redistribution_status = excluded.redistribution_status,
                    content_hash = excluded.content_hash,
                    retrieved_at = excluded.retrieved_at
                """,
                (
                    DEFAULT_SOURCE,
                    license_name,
                    attribution,
                    source_url,
                    resolved_revision,
                    now,
                    ";".join(str(path) for path in directory.glob("*.xml")),
                    license_url,
                    redistribution_status,
                    content_hash,
                    now,
                ),
            )
            tokens = connection.execute(
                """
                SELECT id, book, chapter, verse, word_position, strongs_number
                FROM verse_words
                WHERE language = 'greek'
                """
            ).fetchall()
            entry_by_strongs: dict[str, int] = {}
            for token in tokens:
                key = (
                    str(token["book"]),
                    int(token["chapter"]),
                    int(token["verse"]),
                    int(token["word_position"]),
                )
                raw = mappings.get(key)
                if raw is None:
                    counts["unmatched_tokens"] += 1
                    continue
                counts["matched_tokens"] += 1
                if "+" in raw:
                    counts["compound_form"] += 1
                    _update_token(
                        connection,
                        token,
                        strongs=None,
                        entry_id=None,
                        source_name=DEFAULT_SOURCE,
                        status="source_gap",
                        reason=f"compound_form:{raw}",
                    )
                    counts["updated_tokens"] += 1
                    continue
                if not raw or not raw.isdigit() or int(raw) == 0:
                    counts["mapping_missing"] += 1
                    _update_token(
                        connection,
                        token,
                        strongs=None,
                        entry_id=None,
                        source_name=DEFAULT_SOURCE,
                        status="source_gap",
                        reason=f"mapping_missing:source_value={raw or 'empty'}",
                    )
                    counts["updated_tokens"] += 1
                    continue
                normalized = f"G{int(raw)}"
                existing = str(token["strongs_number"] or "").strip()
                if existing and existing != normalized:
                    counts["conflicting_strongs"] += 1
                    continue
                if normalized not in entry_by_strongs:
                    row = connection.execute(
                        """
                        SELECT id FROM lexical_entries
                        WHERE language = 'greek' AND strongs_number = ?
                        ORDER BY source, id
                        LIMIT 1
                        """,
                        (normalized,),
                    ).fetchone()
                    entry_by_strongs[normalized] = int(row["id"]) if row else -1
                entry_id = entry_by_strongs[normalized]
                if entry_id > 0:
                    status, reason = "resolved", None
                    counts["resolved"] += 1
                else:
                    status, reason = "source_gap", f"strongs_not_in_dictionary:{normalized}"
                    counts["strongs_not_in_dictionary"] += 1
                    entry_id = None
                _update_token(
                    connection,
                    token,
                    strongs=normalized,
                    entry_id=entry_id,
                    source_name=DEFAULT_SOURCE,
                    status=status,
                    reason=reason,
                )
                counts["updated_tokens"] += 1
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    finally:
        connection.close()
    return counts


def _update_token(
    connection: sqlite3.Connection,
    token: sqlite3.Row,
    *,
    strongs: str | None,
    entry_id: int | None,
    source_name: str,
    status: str,
    reason: str | None,
) -> None:
    connection.execute(
        """
        UPDATE verse_words
        SET strongs_number = ?,
            lexicon_entry_id = ?,
            strongs_source = ?,
            resolution_status = ?,
            resolution_reason = ?
        WHERE id = ?
        """,
        (strongs, entry_id, source_name if strongs else None, status, reason, int(token["id"])),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--macula-dir", required=True, type=Path)
    parser.add_argument("--source-url", default="https://github.com/Clear-Bible/macula-greek")
    parser.add_argument("--revision", default=None)
    parser.add_argument("--license", default=DEFAULT_LICENSE)
    parser.add_argument("--license-url", default=DEFAULT_LICENSE_URL)
    parser.add_argument("--attribution", default=DEFAULT_ATTRIBUTION)
    parser.add_argument("--redistribution-status", default=DEFAULT_REDISTRIBUTION)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    counts = import_greek_strongs(
        args.database,
        macula_dir=args.macula_dir,
        source_url=args.source_url,
        revision=args.revision,
        license_name=args.license,
        license_url=args.license_url,
        attribution=args.attribution,
        redistribution_status=args.redistribution_status,
    )
    if args.json:
        print(json.dumps(counts, indent=2, sort_keys=True))
    else:
        print("Imported MACULA Greek Strong's mappings.")
        for key in sorted(counts):
            print(f"{key}: {counts[key]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
