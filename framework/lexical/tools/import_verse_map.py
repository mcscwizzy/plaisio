"""Import the OSHB WLC-to-KJV verse map into the lexical database."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..provenance import hash_source_paths
from ..schema import SCHEMA_VERSION, ensure_lexical_schema
from .import_verse_tokens import OSIS_BOOKS

DEFAULT_SOURCE = "OSHB VerseMap"
DEFAULT_LICENSE = "CC BY 4.0"
DEFAULT_LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
DEFAULT_ATTRIBUTION = (
    "Original work of the Open Scriptures Hebrew Bible available at "
    "https://github.com/openscriptures/morphhb"
)
DEFAULT_REDISTRIBUTION = "CC BY 4.0 attribution required"
_REF_RE = re.compile(r"([1-3]?[A-Za-z]+)\.(\d+)\.(\d+)")


def read_verse_map(path: str | Path) -> list[dict[str, Any]]:
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"verse map not found: {file_path}")
    root = ET.parse(file_path).getroot()
    rows: list[dict[str, Any]] = []
    for book_element in root.iter():
        if not str(book_element.tag).endswith("book"):
            continue
        osis_book = str(book_element.attrib.get("osisID") or "").strip()
        if not osis_book:
            continue
        book = OSIS_BOOKS.get(osis_book, osis_book)
        for verse_element in book_element:
            if not str(verse_element.tag).endswith("verse"):
                continue
            token_match = _REF_RE.fullmatch(str(verse_element.attrib.get("wlc") or ""))
            english_match = _REF_RE.fullmatch(str(verse_element.attrib.get("kjv") or ""))
            if token_match is None or english_match is None:
                continue
            rows.append(
                {
                    "book": book,
                    "token_chapter": int(token_match.group(2)),
                    "token_verse": int(token_match.group(3)),
                    "english_chapter": int(english_match.group(2)),
                    "english_verse": int(english_match.group(3)),
                    "mapping_type": str(verse_element.attrib.get("type") or "full"),
                    "source_word_id": (
                        f"{verse_element.attrib.get('wlc')}->{verse_element.attrib.get('kjv')}"
                    ),
                }
            )
    return rows


def import_verse_map(
    database_path: str | Path,
    *,
    verse_map_path: str | Path,
    source_url: str = "https://github.com/openscriptures/morphhb",
    revision: str | None = None,
    license_name: str = DEFAULT_LICENSE,
    license_url: str = DEFAULT_LICENSE_URL,
    attribution: str = DEFAULT_ATTRIBUTION,
    redistribution_status: str = DEFAULT_REDISTRIBUTION,
) -> dict[str, Any]:
    database = Path(database_path)
    if not database.is_file():
        raise FileNotFoundError(f"lexical SQLite database not found: {database}")
    map_path = Path(verse_map_path)
    rows = read_verse_map(map_path)
    content_hash = hash_source_paths([map_path])
    resolved_revision = str(revision or "").strip() or f"local-{content_hash[:12]}"
    now = datetime.now(timezone.utc).isoformat()
    connection = sqlite3.connect(database)
    connection.execute("PRAGMA foreign_keys = ON")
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
                    str(map_path),
                    license_url,
                    redistribution_status,
                    content_hash,
                    now,
                ),
            )
            connection.execute("DELETE FROM verse_map WHERE source = ?", (DEFAULT_SOURCE,))
            connection.executemany(
                """
                INSERT OR REPLACE INTO verse_map (
                    book, token_chapter, token_verse, english_chapter,
                    english_verse, mapping_type, source, source_word_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        row["book"],
                        row["token_chapter"],
                        row["token_verse"],
                        row["english_chapter"],
                        row["english_verse"],
                        row["mapping_type"],
                        DEFAULT_SOURCE,
                        row["source_word_id"],
                    )
                    for row in rows
                ],
            )
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    finally:
        connection.close()
    return {"verse_map": len(rows), "source": DEFAULT_SOURCE}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--verse-map", required=True, type=Path)
    parser.add_argument("--source-url", default="https://github.com/openscriptures/morphhb")
    parser.add_argument("--revision", default=None)
    parser.add_argument("--license", default=DEFAULT_LICENSE)
    parser.add_argument("--license-url", default=DEFAULT_LICENSE_URL)
    parser.add_argument("--attribution", default=DEFAULT_ATTRIBUTION)
    parser.add_argument("--redistribution-status", default=DEFAULT_REDISTRIBUTION)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    counts = import_verse_map(
        args.database,
        verse_map_path=args.verse_map,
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
        print("Imported OSHB verse map.")
        print(f"Verse mappings: {counts['verse_map']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
