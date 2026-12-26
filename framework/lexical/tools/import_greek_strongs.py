"""Import verified Greek lemma-to-Strong's mappings from MACULA Greek SBLGNT.

The importer reads the MACULA ``strong``, ``lemma``, and surface form for each
token.  Assigning a Strong's entry is guarded by source-supported surface and
lemma compatibility, not by reference and word position alone.  The MorphGNT
source lemma is preserved in ``source_lemma`` and ``lemma``; the resolved
dictionary entry lemma is stored separately in ``dictionary_lemma``.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from framework.canonical_library.lexicon_normalization import (
    normalize_lemma_identity,
    normalize_script_form,
)

from ..provenance import hash_source_paths
from ..schema import SCHEMA_VERSION, ensure_lexical_schema
from .greek_lemma_compat import GreekLemmaClassifier, classify_greek_rows

DEFAULT_SOURCE = "MACULA Greek SBLGNT Strongs Mapping"
DEFAULT_LICENSE = "CC BY 4.0"
DEFAULT_LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
DEFAULT_ATTRIBUTION = (
    "MACULA Greek Linguistic Datasets, available at "
    "https://github.com/Clear-Bible/macula-greek/"
)
DEFAULT_REDISTRIBUTION = (
    "CC BY 4.0 attribution required; uses MACULA strong/lemma mapping fields "
    "and surface-form compatibility evidence only (no MACULA glosses, senses, "
    "semantic domains, or SBLGNT text; SBLGNT surface text is imported "
    "separately from MorphGNT)"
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


def read_macula_greek_tokens(
    path: str | Path,
) -> dict[tuple[str, int, int, int], dict[str, str]]:
    """Return token refs with raw strong, lemma, and surface fields."""

    directory = Path(path)
    if not directory.is_dir():
        raise NotADirectoryError(f"MACULA Greek directory not found: {directory}")
    files = sorted(directory.glob("*.xml"))
    if not files:
        raise FileNotFoundError(f"no MACULA Greek XML files found in {directory}")
    mappings: dict[tuple[str, int, int, int], dict[str, str]] = {}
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
            surface = str(element.attrib.get("normalized") or "").strip()
            if not surface:
                surface = "".join(element.itertext()).strip()
            mappings[(book, int(chapter), int(verse), int(position))] = {
                "strong": str(element.attrib.get("strong") or "").strip(),
                "lemma": str(element.attrib.get("lemma") or "").strip(),
                "surface": surface,
            }
    return mappings


def read_macula_greek_strongs(path: str | Path) -> dict[tuple[str, int, int, int], str]:
    """Return ``(book, chapter, verse, position) -> raw strong`` mappings."""

    return {
        key: token["strong"]
        for key, token in read_macula_greek_tokens(path).items()
    }


def import_greek_strongs(
    database_path: str | Path,
    *,
    macula_dir: str | Path,
    greek_dictionary: str | Path | None = None,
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
    mappings = read_macula_greek_tokens(directory)
    source_files = sorted(str(path) for path in directory.glob("*.xml"))
    content_hash = hash_source_paths(source_files)
    resolved_revision = str(revision or "").strip() or f"local-{content_hash[:12]}"
    now = datetime.now(timezone.utc).isoformat()
    classifier = GreekLemmaClassifier(greek_dictionary)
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
        "surface_mismatch": 0,
        "incompatible_lemma_assignment": 0,
        "unclassified_lemma_rejected": 0,
        "accepted_with_lemma_convention": 0,
        "classification_pairs": 0,
        "coverage_gap_verses": 0,
        "coverage_gap_tokens": 0,
        "greek_tokens_missing_macula": 0,
    }
    classification_counts: Counter[tuple[Any, ...]] = Counter()
    classification_evidence: dict[tuple[Any, ...], str] = {}
    classification_compat: dict[tuple[Any, ...], str] = {}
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
                SELECT id, book, chapter, verse, word_position, surface_form,
                       lemma, source_lemma, strongs_number
                FROM verse_words
                WHERE language = 'greek'
                ORDER BY book, chapter, verse, word_position
                """
            ).fetchall()
            token_keys = {
                (
                    str(token["book"]),
                    int(token["chapter"]),
                    int(token["verse"]),
                    int(token["word_position"]),
                )
                for token in tokens
            }
            entry_by_strongs: dict[str, sqlite3.Row | None] = {}
            unmatched_macula: Counter[tuple[str, int, int]] = Counter()
            for key, macula_token in mappings.items():
                if key not in token_keys:
                    unmatched_macula[key[:3]] += 1
            missing_in_macula: Counter[tuple[str, int, int]] = Counter()
            for token in tokens:
                key = (
                    str(token["book"]),
                    int(token["chapter"]),
                    int(token["verse"]),
                    int(token["word_position"]),
                )
                macula = mappings.get(key)
                if macula is None:
                    counts["unmatched_tokens"] += 1
                    missing_in_macula[key[:3]] += 1
                    source_lemma = str(token["source_lemma"] or token["lemma"] or "")
                    _update_token(
                        connection,
                        token,
                        strongs_number=None,
                        entry_id=None,
                        dictionary_lemma=None,
                        lemma_compatibility="",
                        source_lemma=source_lemma,
                        source_name=DEFAULT_SOURCE,
                        status="source_gap",
                        reason=f"no_macula_mapping:source_lemma={source_lemma}",
                    )
                    counts["updated_tokens"] += 1
                    continue
                counts["matched_tokens"] += 1
                raw = macula["strong"]
                source_lemma = str(token["source_lemma"] or token["lemma"] or "").strip()
                if not source_lemma:
                    source_lemma = str(token["lemma"] or "").strip()
                macula_lemma = macula["lemma"] or source_lemma
                if not _surface_compatible(str(token["surface_form"]), macula["surface"]):
                    counts["surface_mismatch"] += 1
                    reason = (
                        "macula_surface_mismatch:"
                        f"{token['surface_form']}!={macula['surface']}"
                    )
                    _update_token(
                        connection,
                        token,
                        strongs_number=None,
                        entry_id=None,
                        dictionary_lemma=None,
                        lemma_compatibility="rejected:surface_mismatch",
                        source_lemma=source_lemma,
                        source_name=DEFAULT_SOURCE,
                        status="source_gap",
                        reason=reason,
                    )
                    classification_counts[
                        (source_lemma, raw or "missing", "", macula_lemma, "surface_mismatch")
                    ] += 1
                    classification_evidence[
                        (source_lemma, raw or "missing", "", macula_lemma, "surface_mismatch")
                    ] = f"MACULA surface '{macula['surface']}' != source surface '{token['surface_form']}'."
                    classification_compat[
                        (source_lemma, raw or "missing", "", macula_lemma, "surface_mismatch")
                    ] = "rejected"
                    counts["updated_tokens"] += 1
                    continue
                if "+" in raw:
                    counts["compound_form"] += 1
                    _update_token(
                        connection,
                        token,
                        strongs_number=None,
                        entry_id=None,
                        dictionary_lemma=None,
                        lemma_compatibility="",
                        source_lemma=source_lemma,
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
                        strongs_number=None,
                        entry_id=None,
                        dictionary_lemma=None,
                        lemma_compatibility="",
                        source_lemma=source_lemma,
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
                    entry_by_strongs[normalized] = connection.execute(
                        """
                        SELECT id, lemma
                        FROM lexical_entries
                        WHERE language = 'greek' AND strongs_number = ?
                        ORDER BY source, id
                        LIMIT 1
                        """,
                        (normalized,),
                    ).fetchone()
                entry = entry_by_strongs[normalized]
                if entry is None:
                    counts["strongs_not_in_dictionary"] += 1
                    reason = f"strongs_not_in_dictionary:{normalized}"
                    _update_token(
                        connection,
                        token,
                        strongs_number=None,
                        entry_id=None,
                        dictionary_lemma=None,
                        lemma_compatibility="",
                        source_lemma=source_lemma,
                        source_name=DEFAULT_SOURCE,
                        status="source_gap",
                        reason=reason,
                    )
                    classification_counts[
                        (source_lemma, normalized, "", macula_lemma, "strongs_not_in_dictionary")
                    ] += 1
                    classification_evidence[
                        (source_lemma, normalized, "", macula_lemma, "strongs_not_in_dictionary")
                    ] = f"Strong's entry {normalized} is absent from the dictionary."
                    classification_compat[
                        (source_lemma, normalized, "", macula_lemma, "strongs_not_in_dictionary")
                    ] = "rejected"
                    counts["updated_tokens"] += 1
                    continue
                entry_lemma = str(entry["lemma"])
                mapping_result, cross_result = classify_greek_rows(
                    classifier,
                    source_lemma=source_lemma,
                    strongs_number=normalized,
                    entry_lemma=entry_lemma,
                    macula_lemma=macula_lemma,
                )
                group = (
                    source_lemma,
                    normalized,
                    entry_lemma,
                    macula_lemma,
                    mapping_result.classification,
                )
                if not mapping_result.accepted:
                    if mapping_result.classification == "incompatible_lexical_assignment":
                        counts["incompatible_lemma_assignment"] += 1
                    else:
                        counts["unclassified_lemma_rejected"] += 1
                    rejected_reason = (
                        "incompatible_strongs_mapping:"
                        f"{normalized}:{source_lemma}->{entry_lemma}:"
                        f"{mapping_result.classification}"
                    )
                    _update_token(
                        connection,
                        token,
                        strongs_number=None,
                        entry_id=None,
                        dictionary_lemma=None,
                        lemma_compatibility=f"rejected:{mapping_result.classification}",
                        source_lemma=source_lemma,
                        source_name=DEFAULT_SOURCE,
                        status="source_gap",
                        reason=rejected_reason,
                    )
                    classification_counts[group] += 1
                    evidence = mapping_result.evidence or (
                        f"Source lemma {source_lemma} does not support dictionary entry "
                        f"{entry_lemma} ({normalized})."
                    )
                    if cross_result is not None and cross_result.classification != mapping_result.classification:
                        evidence = f"{evidence} | MACULA lemma: {cross_result.evidence}"
                    classification_evidence[group] = evidence
                    classification_compat[group] = "rejected"
                    counts["updated_tokens"] += 1
                    continue
                classification = mapping_result.classification
                if cross_result is not None and cross_result.classification not in {
                    "exact",
                    "normalized_script",
                }:
                    # Keep the more specific source-to-entry convention, but
                    # retain the MACULA cross-source classification evidence.
                    if classification in {"exact", "normalized_script"}:
                        classification = cross_result.classification
                if not (source_lemma == entry_lemma == macula_lemma) and classification != "exact":
                    table_group = (
                        source_lemma,
                        normalized,
                        entry_lemma,
                        macula_lemma,
                        classification if cross_result is None or cross_result.accepted else mapping_result.classification,
                    )
                    if cross_result is None or not cross_result.accepted:
                        table_group = group
                    classification_counts[table_group] += 1
                    evidence = mapping_result.evidence
                    if cross_result is not None and cross_result.classification != mapping_result.classification:
                        evidence = f"{evidence} | MACULA lemma: {cross_result.evidence}"
                    classification_evidence[table_group] = evidence
                    classification_compat[table_group] = "accepted"
                reason = None
                if mapping_result.classification not in {"exact", "normalized_script"}:
                    reason = f"lemma_convention:{mapping_result.classification}"
                    counts["accepted_with_lemma_convention"] += 1
                if (
                    cross_result is not None
                    and not cross_result.accepted
                    and mapping_result.classification == "exact"
                ):
                    reason = "lemma_convention:source_entry_exact_macula_annotation_mismatch"
                _update_token(
                    connection,
                    token,
                    strongs_number=normalized,
                    entry_id=int(entry["id"]),
                    dictionary_lemma=entry_lemma,
                    lemma_compatibility=classification,
                    source_lemma=source_lemma,
                    source_name=DEFAULT_SOURCE,
                    status="resolved",
                    reason=reason,
                )
                counts["resolved"] += 1
                counts["updated_tokens"] += 1
            connection.execute(
                "DELETE FROM lexical_mapping_classifications WHERE language = 'greek'"
            )
            connection.executemany(
                """
                INSERT INTO lexical_mapping_classifications (
                    language, source_lemma, strongs_number, entry_lemma,
                    macula_lemma, classification, compatibility, token_count,
                    evidence
                )
                VALUES ('greek', ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        key[0],
                        key[1],
                        key[2],
                        key[3],
                        key[4],
                        classification_compat[key],
                        count,
                        classification_evidence.get(key, ""),
                    )
                    for key, count in sorted(classification_counts.items())
                ],
            )
            counts["classification_pairs"] = len(classification_counts)
            connection.execute(
                "DELETE FROM lexical_coverage_gaps WHERE language = 'greek' AND source = ?",
                (DEFAULT_SOURCE,),
            )
            gap_rows: list[tuple[Any, ...]] = []
            for (book, chapter, verse), count in sorted(unmatched_macula.items()):
                gap_rows.append(
                    (
                        book,
                        chapter,
                        verse,
                        "greek",
                        DEFAULT_SOURCE,
                        DEFAULT_SOURCE,
                        "MorphGNT SBLGNT",
                        count,
                        "edition_gap:present_in_macula_absent_from_morphgnt",
                    )
                )
            for (book, chapter, verse), count in sorted(missing_in_macula.items()):
                gap_rows.append(
                    (
                        book,
                        chapter,
                        verse,
                        "greek",
                        DEFAULT_SOURCE,
                        "MorphGNT SBLGNT",
                        DEFAULT_SOURCE,
                        count,
                        "edition_gap:present_in_morphgnt_absent_from_macula",
                    )
                )
            connection.executemany(
                """
                INSERT OR REPLACE INTO lexical_coverage_gaps (
                    book, chapter, verse, language, source, present_in,
                    absent_from, token_count, reason
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                gap_rows,
            )
            counts["coverage_gap_verses"] = len(gap_rows)
            counts["coverage_gap_tokens"] = sum(row[7] for row in gap_rows)
            counts["greek_tokens_missing_macula"] = sum(missing_in_macula.values())
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    finally:
        connection.close()
    return counts


def _surface_compatible(source_surface: str, macula_surface: str) -> bool:
    if not macula_surface:
        return True
    return normalize_script_form(source_surface, language="greek") == normalize_script_form(
        macula_surface, language="greek"
    )


def _update_token(
    connection: sqlite3.Connection,
    token: sqlite3.Row,
    *,
    strongs_number: str | None,
    entry_id: int | None,
    dictionary_lemma: str | None,
    lemma_compatibility: str,
    source_lemma: str,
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
            resolution_reason = ?,
            source_lemma = ?,
            lemma = ?,
            normalized_lemma = ?,
            normalized_lemma_exact = ?,
            dictionary_lemma = ?,
            lemma_compatibility = ?
        WHERE id = ?
        """,
        (
            strongs_number,
            entry_id,
            source_name if strongs_number else None,
            status,
            reason,
            source_lemma,
            source_lemma,
            normalize_script_form(source_lemma, language="greek"),
            normalize_lemma_identity(source_lemma, language="greek"),
            dictionary_lemma,
            lemma_compatibility,
            int(token["id"]),
        ),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--macula-dir", required=True, type=Path)
    parser.add_argument(
        "--greek-dictionary",
        type=Path,
        default=None,
        help="Pinned Open Scriptures Strong's Greek XML for compatibility checks",
    )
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
        greek_dictionary=args.greek_dictionary,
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
