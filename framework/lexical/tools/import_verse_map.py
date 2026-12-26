"""Import OSHB verse mappings and build exhaustive English reference coverage.

The OSHB VerseMap uses partial segment suffixes (``!a``/``!b``) and maps
editions with different versification (for example Psalms, Joel, Malachi).
This importer preserves every partial row, labels split/merged relationships,
adds known edition-specific New Testament versification rows, derives identity
rows only for direct token references, and writes explicit ``no_equivalent``
rows for English references without source tokens.  Runtime resolution must
prefer these mappings over direct reference matching.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..provenance import hash_source_paths
from ..schema import SCHEMA_VERSION, ensure_lexical_schema
from .import_verse_tokens import OSIS_BOOKS

DEFAULT_SOURCE = "OSHB VerseMap"
DERIVED_IDENTITY_SOURCE = "Derived identity mapping"
EXPLICIT_NO_EQUIVALENT_SOURCE = "Explicit no-equivalent mapping"
EXPLICIT_AMBIGUOUS_SOURCE = "Explicit ambiguous mapping"
TOKEN_ONLY_SOURCE = "Token-only coverage mapping"
EDITION_VERSION_SOURCE = "Edition versification mapping"
DEFAULT_LICENSE = "CC BY 4.0"
DEFAULT_LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
DEFAULT_ATTRIBUTION = (
    "Original work of the Open Scriptures Hebrew Bible available at "
    "https://github.com/openscriptures/morphhb"
)
DEFAULT_REDISTRIBUTION = "CC BY 4.0 attribution required"
_REF_RE = re.compile(r"([1-3]?[A-Za-z]+)\.(\d+)\.(\d+)(?:!([a-z]))?")

KJV_BOOKS = (
    "Genesis", "Exodus", "Leviticus", "Numbers", "Deuteronomy", "Joshua",
    "Judges", "Ruth", "1 Samuel", "2 Samuel", "1 Kings", "2 Kings",
    "1 Chronicles", "2 Chronicles", "Ezra", "Nehemiah", "Esther", "Job",
    "Psalms", "Proverbs", "Ecclesiastes", "Song of Songs", "Isaiah",
    "Jeremiah", "Lamentations", "Ezekiel", "Daniel", "Hosea", "Joel", "Amos",
    "Obadiah", "Jonah", "Micah", "Nahum", "Habakkuk", "Zephaniah", "Haggai",
    "Zechariah", "Malachi", "Matthew", "Mark", "Luke", "John", "Acts",
    "Romans", "1 Corinthians", "2 Corinthians", "Galatians", "Ephesians",
    "Philippians", "Colossians", "1 Thessalonians", "2 Thessalonians",
    "1 Timothy", "2 Timothy", "Titus", "Philemon", "Hebrews", "James",
    "1 Peter", "2 Peter", "1 John", "2 John", "3 John", "Jude", "Revelation",
)

DEFAULT_KJV_INVENTORY = (
    Path(__file__).resolve().parents[3] / "bhf_agent" / "data" / "kjv_bible.json"
)

# Known New Testament edition differences between SBLGNT/MorphGNT token
# numbering and KJV/ASV English numbering.  These rows are explicit and
# conservative: unsegmented split verses remain flagged as split/partial, and a
# merged English verse remains flagged as merged rather than being silently
# treated as a one-to-one direct reference.
NT_EDITION_MAPPINGS: tuple[dict[str, Any], ...] = (
    {
        "book": "2 Corinthians",
        "token_chapter": 13,
        "token_verse": 12,
        "token_part": "a",
        "english_chapter": 13,
        "english_verse": 12,
        "english_part": "",
        "mapping_type": "partial",
        "relationship": "split",
        "reason": "edition_versification:Greek 13:12 contains KJV 13:12-13; unsegmented split",
    },
    {
        "book": "2 Corinthians",
        "token_chapter": 13,
        "token_verse": 12,
        "token_part": "b",
        "english_chapter": 13,
        "english_verse": 13,
        "english_part": "",
        "mapping_type": "partial",
        "relationship": "split",
        "reason": "edition_versification:Greek 13:12 contains KJV 13:12-13; unsegmented split",
    },
    {
        "book": "2 Corinthians",
        "token_chapter": 13,
        "token_verse": 13,
        "token_part": "",
        "english_chapter": 13,
        "english_verse": 14,
        "english_part": "",
        "mapping_type": "full",
        "relationship": "full",
        "reason": "edition_versification:Greek 13:13 corresponds to KJV 13:14",
    },
    {
        "book": "Acts",
        "token_chapter": 19,
        "token_verse": 40,
        "token_part": "a",
        "english_chapter": 19,
        "english_verse": 40,
        "english_part": "",
        "mapping_type": "partial",
        "relationship": "split",
        "reason": "edition_versification:Greek 19:40 contains KJV 19:40-41; unsegmented split",
    },
    {
        "book": "Acts",
        "token_chapter": 19,
        "token_verse": 40,
        "token_part": "b",
        "english_chapter": 19,
        "english_verse": 41,
        "english_part": "",
        "mapping_type": "partial",
        "relationship": "split",
        "reason": "edition_versification:Greek 19:40 contains KJV 19:40-41; unsegmented split",
    },
    {
        "book": "Revelation",
        "token_chapter": 12,
        "token_verse": 18,
        "token_part": "",
        "english_chapter": 13,
        "english_verse": 1,
        "english_part": "a",
        "mapping_type": "partial",
        "relationship": "merged",
        "reason": "edition_versification:KJV Revelation 13:1 merges Greek 12:18 + 13:1",
    },
    {
        "book": "Revelation",
        "token_chapter": 13,
        "token_verse": 1,
        "token_part": "",
        "english_chapter": 13,
        "english_verse": 1,
        "english_part": "b",
        "mapping_type": "full",
        "relationship": "merged",
        "reason": "edition_versification:KJV Revelation 13:1 merges Greek 12:18 + 13:1",
    },
)


def _parse_reference(value: str) -> tuple[str, int, int, str] | None:
    match = _REF_RE.fullmatch(str(value or "").strip())
    if match is None:
        return None
    osis_book, chapter_text, verse_text, part = match.groups()
    book = OSIS_BOOKS.get(osis_book, osis_book)
    if not book:
        return None
    return book, int(chapter_text), int(verse_text), str(part or "")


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
        for verse_element in book_element:
            if not str(verse_element.tag).endswith("verse"):
                continue
            token_ref = _parse_reference(str(verse_element.attrib.get("wlc") or ""))
            english_ref = _parse_reference(str(verse_element.attrib.get("kjv") or ""))
            if token_ref is None or english_ref is None:
                continue
            token_book, token_chapter, token_verse, token_part = token_ref
            english_book, english_chapter, english_verse, english_part = english_ref
            mapping_type = str(verse_element.attrib.get("type") or "full").strip() or "full"
            if token_part or english_part:
                mapping_type = "partial"
            rows.append(
                {
                    "book": token_book,
                    "token_chapter": token_chapter,
                    "token_verse": token_verse,
                    "token_part": token_part,
                    "english_book": english_book,
                    "english_chapter": english_chapter,
                    "english_verse": english_verse,
                    "english_part": english_part,
                    "mapping_type": mapping_type,
                    "source_word_id": (
                        f"{verse_element.attrib.get('wlc')}->{verse_element.attrib.get('kjv')}"
                    ),
                }
            )
    return rows


def read_kjv_inventory(path: str | Path) -> set[tuple[str, int, int]]:
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"KJV reference inventory not found: {file_path}")
    data = json.loads(file_path.read_text(encoding="utf-8"))
    raw_rows = data.get("resultset", {}).get("row")
    if raw_rows is None and isinstance(data.get("books"), list):
        references: set[tuple[str, int, int]] = set()
        for book in data["books"]:
            name = str(book.get("name") or "")
            for chapter in book.get("chapters") or []:
                chapter_number = int(chapter.get("chapter") or 0)
                for verse in chapter.get("verses") or []:
                    if isinstance(verse, dict):
                        references.add(
                            (
                                name,
                                int(verse.get("chapter") or chapter_number),
                                int(verse.get("verse") or 0),
                            )
                        )
                    else:
                        references.add((name, chapter_number, int(verse)))
        return references
    references = set()
    for row in raw_rows or []:
        fields = row.get("field") if isinstance(row, dict) else row
        if not isinstance(fields, list) or len(fields) < 4:
            continue
        book_index = int(fields[1]) - 1
        if 0 <= book_index < len(KJV_BOOKS):
            references.add((KJV_BOOKS[book_index], int(fields[2]), int(fields[3])))
    return references


def _derive_relationship(
    rows: list[dict[str, Any]],
) -> None:
    token_groups: dict[tuple[str, int, int], set[tuple[int, int]]] = defaultdict(set)
    english_groups: dict[tuple[str, int, int], set[tuple[int, int]]] = defaultdict(set)
    for row in rows:
        token_key = (row["book"], row["token_chapter"], row["token_verse"])
        english_key = (row["english_book"], row["english_chapter"], row["english_verse"])
        token_groups[token_key].add((row["english_chapter"], row["english_verse"]))
        english_groups[english_key].add((row["token_chapter"], row["token_verse"]))
    for row in rows:
        token_key = (row["book"], row["token_chapter"], row["token_verse"])
        english_key = (row["english_book"], row["english_chapter"], row["english_verse"])
        if len(token_groups[token_key]) > 1:
            relationship = "split"
        elif len(english_groups[english_key]) > 1:
            relationship = "merged"
        elif row["token_part"] or row["english_part"] or row["mapping_type"] == "partial":
            relationship = "partial"
        else:
            relationship = "full"
        row["relationship"] = relationship
        row["mapping_origin"] = "verified_map"
        row["reason"] = ""


def import_verse_map(
    database_path: str | Path,
    *,
    verse_map_path: str | Path,
    kjv_inventory_path: str | Path | None = DEFAULT_KJV_INVENTORY,
    full_coverage: bool = True,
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
    _derive_relationship(rows)
    for row in rows:
        if row.get("english_book") != row["book"]:
            row["reason"] = (
                "edition_book_name_or_division_difference:"
                f"{row['book']}->{row['english_book']}"
            )
    content_hash = hash_source_paths([map_path])
    resolved_revision = str(revision or "").strip() or f"local-{content_hash[:12]}"
    now = datetime.now(timezone.utc).isoformat()
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    counts: dict[str, int] = {
        "verse_map": 0,
        "verified_verse_map": len(rows),
        "edition_versification": 0,
        "derived_identity": 0,
        "explicit_no_equivalent": 0,
        "explicit_ambiguous": 0,
        "token_only": 0,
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
                    str(map_path),
                    license_url,
                    redistribution_status,
                    content_hash,
                    now,
                ),
            )
            token_verses = {
                (str(row["book"]), int(row["chapter"]), int(row["verse"]))
                for row in connection.execute(
                    "SELECT DISTINCT book, chapter, verse FROM verse_words"
                ).fetchall()
            }
            verified_english = {
                (row["english_book"], row["english_chapter"], row["english_verse"])
                for row in rows
            }
            verified_tokens = {
                (row["book"], row["token_chapter"], row["token_verse"])
                for row in rows
            }
            # Only token verses that participate in a segmented (partial/split/
            # merged) verified mapping make the direct English reference
            # ambiguous.  A token verse that is fully mapped to a different
            # English reference (for example Nehemiah 7:68 -> KJV 7:69) leaves
            # the direct English reference as an explicit no-equivalent gap
            # rather than a partial/ambiguous mapping.
            verified_segmented_tokens = {
                (row["book"], row["token_chapter"], row["token_verse"])
                for row in rows
                if row.get("token_part")
                or row.get("english_part")
                or row.get("mapping_type") == "partial"
            }
            all_rows: list[dict[str, Any]] = []
            for row in rows:
                all_rows.append(
                    {
                        **row,
                        "source": DEFAULT_SOURCE,
                        "source_word_id": row["source_word_id"],
                    }
                )
            if full_coverage:
                inventory = (
                    read_kjv_inventory(kjv_inventory_path)
                    if kjv_inventory_path is not None
                    else set()
                )
                for mapping in NT_EDITION_MAPPINGS:
                    mapping_token_key = (
                        mapping["book"],
                        mapping["token_chapter"],
                        mapping["token_verse"],
                    )
                    mapping_english_key = (
                        mapping["book"],
                        mapping["english_chapter"],
                        mapping["english_verse"],
                    )
                    if (
                        mapping_token_key not in token_verses
                        and mapping_english_key not in inventory
                    ):
                        continue
                    all_rows.append(
                        {
                            **mapping,
                            "english_book": mapping["book"],
                            "mapping_origin": "edition_versification",
                            "source": EDITION_VERSION_SOURCE,
                            "source_word_id": (
                                f"{mapping['book']}.{mapping['token_chapter']}."
                                f"{mapping['token_verse']}{mapping.get('token_part') or ''}->"
                                f"{mapping['book']}.{mapping['english_chapter']}."
                                f"{mapping['english_verse']}{mapping.get('english_part') or ''}"
                            ),
                        }
                    )
                    counts["edition_versification"] += 1
                    verified_english.add(
                        (mapping["book"], mapping["english_chapter"], mapping["english_verse"])
                    )
                    verified_tokens.add(
                        (mapping["book"], mapping["token_chapter"], mapping["token_verse"])
                    )
                    if (
                        mapping.get("token_part")
                        or mapping.get("english_part")
                        or mapping.get("mapping_type") == "partial"
                    ):
                        verified_segmented_tokens.add(
                            (
                                mapping["book"],
                                mapping["token_chapter"],
                                mapping["token_verse"],
                            )
                        )
                for book, chapter, verse in sorted(inventory):
                    english_key = (book, chapter, verse)
                    if english_key in verified_english:
                        continue
                    direct_key = english_key
                    if direct_key in token_verses:
                        if direct_key in verified_tokens:
                            if direct_key in verified_segmented_tokens:
                                # A token verse that participates in a verified
                                # partial/edition segmented mapping cannot also be
                                # a full identity target for the same reference
                                # number.
                                all_rows.append(
                                    {
                                        "book": book,
                                        "token_chapter": chapter,
                                        "token_verse": verse,
                                        "token_part": "",
                                        "english_book": book,
                                        "english_chapter": chapter,
                                        "english_verse": verse,
                                        "english_part": "",
                                        "mapping_type": "partial",
                                        "relationship": "ambiguous",
                                        "mapping_origin": "explicit_ambiguous",
                                        "source": EXPLICIT_AMBIGUOUS_SOURCE,
                                        "source_word_id": None,
                                        "reason": (
                                            "partial_versification_requires_segment_selection:"
                                            "token verse participates in a verified partial mapping"
                                        ),
                                    }
                                )
                                counts["explicit_ambiguous"] = (
                                    counts.get("explicit_ambiguous", 0) + 1
                                )
                            else:
                                # The same-numbered source token participates in
                                # a full verified mapping to another English
                                # reference (for example Nehemiah 7:68 -> KJV
                                # 7:69), so this English reference has no
                                # equivalent source token.
                                reason = (
                                    "edition_gap:"
                                    "source_token_at_reference_maps_to_other_english_verse"
                                )
                                all_rows.append(
                                    {
                                        "book": book,
                                        "token_chapter": chapter,
                                        "token_verse": verse,
                                        "token_part": "",
                                        "english_book": book,
                                        "english_chapter": chapter,
                                        "english_verse": verse,
                                        "english_part": "",
                                        "mapping_type": "none",
                                        "relationship": "no_equivalent",
                                        "mapping_origin": "explicit_no_equivalent",
                                        "source": EXPLICIT_NO_EQUIVALENT_SOURCE,
                                        "source_word_id": None,
                                        "reason": reason,
                                    }
                                )
                                counts["explicit_no_equivalent"] += 1
                            continue
                        all_rows.append(
                            {
                                "book": book,
                                "token_chapter": chapter,
                                "token_verse": verse,
                                "token_part": "",
                                "english_book": book,
                                "english_chapter": chapter,
                                "english_verse": verse,
                                "english_part": "",
                                "mapping_type": "identity",
                                "relationship": "identity",
                                "mapping_origin": "derived_identity",
                                "source": DERIVED_IDENTITY_SOURCE,
                                "source_word_id": None,
                                "reason": "direct_token_reference_identity",
                            }
                        )
                        counts["derived_identity"] += 1
                        continue
                    reason = _no_equivalent_reason(book, chapter, verse)
                    all_rows.append(
                        {
                            "book": book,
                            "token_chapter": chapter,
                            "token_verse": verse,
                            "token_part": "",
                            "english_book": book,
                            "english_chapter": chapter,
                            "english_verse": verse,
                            "english_part": "",
                            "mapping_type": "none",
                            "relationship": "no_equivalent",
                            "mapping_origin": "explicit_no_equivalent",
                            "source": EXPLICIT_NO_EQUIVALENT_SOURCE,
                            "source_word_id": None,
                            "reason": reason,
                        }
                    )
                    counts["explicit_no_equivalent"] += 1
                # Preserve token references that are not reached by any English
                # mapping row (for example Hebrew pre-verse material omitted by
                # KJV verse numbering).  They use a non-English sentinel key so
                # they remain explicit coverage records without shadowing an
                # English reference that maps elsewhere.
                mapped_tokens = {
                    (row["book"], row["token_chapter"], row["token_verse"])
                    for row in all_rows
                    if row.get("relationship") not in {"no_equivalent", "token_only"}
                }
                for token_book, token_chapter, token_verse in sorted(token_verses):
                    token_key = (token_book, token_chapter, token_verse)
                    if token_key in mapped_tokens:
                        continue
                    all_rows.append(
                        {
                            "book": token_book,
                            "token_chapter": token_chapter,
                            "token_verse": token_verse,
                            "token_part": "",
                            "english_book": token_book,
                            "english_chapter": 0,
                            "english_verse": 0,
                            "english_part": "",
                            "mapping_type": "none",
                            "relationship": "token_only",
                            "mapping_origin": "token_only",
                            "source": TOKEN_ONLY_SOURCE,
                            "source_word_id": None,
                            "reason": (
                                "token_reference_not_mapped_to_english_inventory:"
                                "pre-verse material or unrepresented token verse"
                            ),
                        }
                    )
                    counts["token_only"] = counts.get("token_only", 0) + 1
            connection.execute("DELETE FROM verse_map")
            connection.executemany(
                """
                INSERT OR REPLACE INTO verse_map (
                    book, token_chapter, token_verse, token_part,
                    english_chapter, english_verse, english_part,
                    mapping_type, relationship, mapping_origin, source,
                    source_word_id, reason
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        row["book"],
                        row["token_chapter"],
                        row["token_verse"],
                        row.get("token_part") or "",
                        row["english_chapter"],
                        row["english_verse"],
                        row.get("english_part") or "",
                        row.get("mapping_type") or "full",
                        row.get("relationship") or "full",
                        row.get("mapping_origin") or "verified_map",
                        row["source"],
                        row.get("source_word_id"),
                        row.get("reason") or "",
                    )
                    for row in all_rows
                ],
            )
            counts["verse_map"] = len(all_rows)
            for derived_source, license_text, attribution_text in (
                (
                    EDITION_VERSION_SOURCE,
                    "CC BY 4.0 (OSHB VerseMap); Public Domain (KJV reference inventory)",
                    f"{attribution}; KJV reference inventory public domain",
                ),
                (
                    DERIVED_IDENTITY_SOURCE,
                    "CC BY 4.0 (OSHB VerseMap); Public Domain (KJV reference inventory)",
                    f"{attribution}; KJV reference inventory public domain",
                ),
                (
                    EXPLICIT_NO_EQUIVALENT_SOURCE,
                    "CC BY 4.0 (OSHB VerseMap); Public Domain (KJV reference inventory)",
                    f"{attribution}; KJV reference inventory public domain",
                ),
                (
                    EXPLICIT_AMBIGUOUS_SOURCE,
                    "CC BY 4.0 (OSHB VerseMap); Public Domain (KJV reference inventory)",
                    f"{attribution}; KJV reference inventory public domain",
                ),
                (
                    TOKEN_ONLY_SOURCE,
                    "CC BY 4.0 (OSHB VerseMap); Public Domain (KJV reference inventory)",
                    f"{attribution}; KJV reference inventory public domain",
                ),
            ):
                if not any(row["source"] == derived_source for row in all_rows):
                    continue
                connection.execute(
                    """
                    INSERT INTO lexical_sources (
                        source, license, attribution, source_url, revision,
                        imported_at, source_file, license_url,
                        redistribution_status, content_hash, retrieved_at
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
                        derived_source,
                        license_text,
                        attribution_text,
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
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    finally:
        connection.close()
    return counts


def _no_equivalent_reason(book: str, chapter: int, verse: int) -> str:
    if book == "John" and (
        (chapter == 7 and verse == 53)
        or (chapter == 8 and 1 <= verse <= 11)
    ):
        return "edition_gap:present_in_macula_absent_from_morphgnt"
    return "edition_gap:english_reference_absent_from_pinned_source_tokens"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--verse-map", required=True, type=Path)
    parser.add_argument("--kjv-inventory", type=Path, default=DEFAULT_KJV_INVENTORY)
    parser.add_argument("--no-full-coverage", action="store_true")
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
        kjv_inventory_path=args.kjv_inventory,
        full_coverage=not args.no_full_coverage,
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
        print(f"Verified OSHB rows: {counts['verified_verse_map']}")
        print(f"Edition versification rows: {counts['edition_versification']}")
        print(f"Derived identity rows: {counts['derived_identity']}")
        print(f"Explicit ambiguous rows: {counts['explicit_ambiguous']}")
        print(f"Explicit no-equivalent rows: {counts['explicit_no_equivalent']}")
        print(f"Token-only coverage rows: {counts['token_only']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
