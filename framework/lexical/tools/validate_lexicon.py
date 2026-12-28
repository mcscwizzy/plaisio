"""Validate lexical database integrity, provenance, and token coverage.

Strict mode fails unresolved Strong's identifiers, malformed token data,
missing provenance fields, and missing resolution statuses. Lemma-only source
gaps are reported and classified; full-corpus strict checks also enforce the
coverage thresholds documented in the LX1 audit.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from framework.canonical_library.lexicon_morphology import decode_morphology

from ..schema import SCHEMA_VERSION

REQUIRED_ENTRY_COLUMNS = {
    "id", "language", "strongs_number", "lemma", "transliteration", "pronunciation",
    "definition", "short_definition", "root", "part_of_speech", "morphology",
    "semantic_domain", "usage_notes", "source", "license", "created_at",
    "normalized_lemma", "normalized_lemma_exact",
}
REQUIRED_TOKEN_COLUMNS = {
    "source_lemma", "dictionary_lemma", "lemma_compatibility",
    "resolution_status", "resolution_reason",
}
REQUIRED_VERSE_MAP_COLUMNS = {
    "token_part", "english_part", "relationship", "mapping_origin", "reason",
}
VALID_LANGUAGES = {"hebrew", "aramaic", "greek"}
VALID_RESOLUTION_STATUSES = {"resolved", "prefix_or_particle", "source_gap"}
CORPUS_THRESHOLD_MIN_TOKENS = 10000


def validate_database(path: str | Path, *, strict: bool = False) -> dict[str, Any]:
    database_path = Path(path)
    if not database_path.is_file():
        raise FileNotFoundError(f"lexical SQLite database not found: {database_path}")
    connection = sqlite3.connect(f"file:{database_path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise ValueError(f"SQLite integrity check failed: {integrity}")
        tables = {
            str(row["name"])
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        required_tables = {
            "lexical_entries",
            "lexical_sources",
            "word_forms",
            "verse_words",
            "verse_map",
            "lexical_metadata",
            "lexical_mapping_classifications",
            "lexical_coverage_gaps",
            "lexical_expanded_entries",
            "lexical_senses",
            "lexical_sense_citations",
            "lexical_semantic_domains",
            "lexical_relations",
            "lexical_morphology_explanations",
            "lexical_source_decisions",
        }
        missing_tables = required_tables - tables
        if missing_tables:
            raise ValueError("missing lexical tables: " + ", ".join(sorted(missing_tables)))
        columns = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(lexical_entries)")
        }
        missing_columns = REQUIRED_ENTRY_COLUMNS - columns
        if missing_columns:
            raise ValueError("missing lexical columns: " + ", ".join(sorted(missing_columns)))
        for token_table in ("verse_words", "word_forms"):
            token_columns = {
                str(row["name"])
                for row in connection.execute(f"PRAGMA table_info({token_table})")
            }
            token_missing = REQUIRED_TOKEN_COLUMNS - token_columns
            if token_missing:
                raise ValueError(
                    f"missing {token_table} identity columns: "
                    + ", ".join(sorted(token_missing))
                )
        map_columns = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(verse_map)")
        }
        map_missing = REQUIRED_VERSE_MAP_COLUMNS - map_columns
        if map_missing:
            raise ValueError(
                "missing verse_map columns: " + ", ".join(sorted(map_missing))
            )
        count = int(connection.execute("SELECT COUNT(*) FROM lexical_entries").fetchone()[0])
        missing_provenance = int(
            connection.execute(
                """
                SELECT COUNT(*) FROM lexical_entries
                WHERE TRIM(COALESCE(source, '')) = ''
                   OR TRIM(COALESCE(license, '')) = ''
                   OR TRIM(COALESCE(created_at, '')) = ''
                """
            ).fetchone()[0]
        )
        if missing_provenance:
            raise ValueError(f"{missing_provenance} lexical entries have incomplete provenance")
        orphaned_sources = int(
            connection.execute(
                """
                SELECT COUNT(*) FROM lexical_entries AS e
                LEFT JOIN lexical_sources AS s ON s.source = e.source
                WHERE s.source IS NULL
                """
            ).fetchone()[0]
        )
        if orphaned_sources:
            raise ValueError(f"{orphaned_sources} lexical entries have no source metadata")
        source_report = _source_report(connection)
        token_report = _validate_token_integrity(connection)
        identity_report = _validate_token_identity(connection)
        verse_map_report = _validate_verse_map(connection)
        coverage_gap_report = _coverage_gap_report(connection)
        classification_report = _classification_report(connection)
        metadata_report = _lexical_metadata_report(connection)
        depth_report = _depth_report(connection)
        schema_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        report = {
            "path": str(database_path),
            "entries": count,
            "sources": int(connection.execute("SELECT COUNT(*) FROM lexical_sources").fetchone()[0]),
            "integrity": integrity,
            "schema_version": schema_version,
            "entries_by_language": _entries_by_language(connection),
            **source_report,
            **token_report,
            **identity_report,
            **verse_map_report,
            **coverage_gap_report,
            **classification_report,
            **depth_report,
            "lexical_metadata": metadata_report,
        }
        if strict:
            problems = _strict_problems(report)
            if problems:
                raise ValueError("lexical token validation failed: " + "; ".join(problems))
        return report
    finally:
        connection.close()


validate_lexicon = validate_database


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail if imported verse tokens/forms have unresolved Strong's numbers, malformed morphology JSON, invalid positions, incomplete provenance, missing resolution statuses, or full-corpus coverage below threshold.",
    )
    args = parser.parse_args(argv)
    result = validate_database(args.database, strict=args.strict)
    print(f"Lexical database valid: {result['entries']} entries, {result['sources']} sources")
    print(
        "Token coverage: "
        f"{result['verse_words']} verse words, {result['word_forms']} word forms, "
        f"{result['unresolved_token_strongs']} unresolved Strong's, "
        f"{result['unresolved_token_lemmas']} unresolved lemmas "
        f"({result['unresolved_lemma_only_tokens']} lemma-only source gaps)"
    )
    print(
        "Resolution status: "
        f"{result['resolution_status_counts'].get('resolved', 0)} resolved, "
        f"{result['resolution_status_counts'].get('prefix_or_particle', 0)} prefix_or_particle, "
        f"{result['resolution_status_counts'].get('source_gap', 0)} source_gap"
    )
    depth_counts = result.get("depth_table_counts") or {}
    print(
        "Lexical depth: "
        f"{depth_counts.get('lexical_expanded_entries', 0)} expanded entries, "
        f"{depth_counts.get('lexical_senses', 0)} senses, "
        f"{depth_counts.get('lexical_sense_citations', 0)} sense citations, "
        f"{depth_counts.get('lexical_relations', 0)} relations, "
        f"{depth_counts.get('lexical_semantic_domains', 0)} semantic domains, "
        f"{depth_counts.get('lexical_morphology_explanations', 0)} morphology explanations"
    )
    return 0


def _entries_by_language(connection: sqlite3.Connection) -> dict[str, int]:
    return {
        str(row["language"]): int(row["entry_count"])
        for row in connection.execute(
            "SELECT language, COUNT(*) AS entry_count FROM lexical_entries GROUP BY language ORDER BY language"
        )
    }


def _source_report(connection: sqlite3.Connection) -> dict[str, Any]:
    columns = {
        str(row[1]) for row in connection.execute("PRAGMA table_info(lexical_sources)")
    }
    rows = connection.execute("SELECT * FROM lexical_sources ORDER BY source").fetchall()
    missing: dict[str, int] = {
        "sources_missing_license": 0,
        "sources_missing_attribution": 0,
        "sources_missing_revision": 0,
        "sources_missing_license_url": 0,
        "sources_missing_redistribution_status": 0,
        "sources_missing_content_hash": 0,
        "sources_unspecified_revision": 0,
    }
    non_pinned_revision = 0
    source_rows: list[dict[str, Any]] = []
    for row in rows:
        data = {key: (row[key] if key in columns else None) for key in row.keys()}
        if "license_url" not in columns:
            data["license_url"] = None
        if "redistribution_status" not in columns:
            data["redistribution_status"] = None
        if "content_hash" not in columns:
            data["content_hash"] = None
        if not str(data.get("license") or "").strip():
            missing["sources_missing_license"] += 1
        if not str(data.get("attribution") or "").strip():
            missing["sources_missing_attribution"] += 1
        revision = str(data.get("revision") or "").strip()
        if not revision:
            missing["sources_missing_revision"] += 1
        elif revision == "unspecified":
            missing["sources_unspecified_revision"] += 1
        if not re.fullmatch(r"[0-9a-fA-F]{40}", revision):
            non_pinned_revision += 1
        if not str(data.get("license_url") or "").strip():
            missing["sources_missing_license_url"] += 1
        if not str(data.get("redistribution_status") or "").strip():
            missing["sources_missing_redistribution_status"] += 1
        if not str(data.get("content_hash") or "").strip():
            missing["sources_missing_content_hash"] += 1
        source_rows.append(
            {
                "source": data.get("source"),
                "license": data.get("license"),
                "attribution": data.get("attribution"),
                "source_url": data.get("source_url"),
                "license_url": data.get("license_url"),
                "revision": data.get("revision"),
                "redistribution_status": data.get("redistribution_status"),
                "content_hash": data.get("content_hash"),
                "imported_at": data.get("imported_at"),
                "retrieved_at": data.get("retrieved_at"),
            }
        )
    return {
        **missing,
        "sources_non_pinned_revision": non_pinned_revision,
        "source_provenance_complete": not any(missing.values()),
        "source_provenance": source_rows,
    }


def _validate_token_integrity(connection: sqlite3.Connection) -> dict[str, Any]:
    table_counts = {
        "verse_words": _table_count(connection, "verse_words"),
        "word_forms": _table_count(connection, "word_forms"),
    }
    unresolved_strongs = {
        table: _unresolved_strongs(connection, table)
        for table in ("verse_words", "word_forms")
    }
    unresolved_lemmas = {
        table: _unresolved_lemmas(connection, table)
        for table in ("verse_words", "word_forms")
    }
    lemma_only_gaps = {
        table: _unresolved_lemma_only_tokens(connection, table)
        for table in ("verse_words", "word_forms")
    }
    invalid_positions = _invalid_verse_word_positions(connection)
    morphology_report = _morphology_report(connection)
    resolution_report = _resolution_report(connection)
    coverage_by_language = _coverage_by_language(connection)
    return {
        **table_counts,
        "unresolved_strongs_by_table": unresolved_strongs,
        "unresolved_lemmas_by_table": unresolved_lemmas,
        "unresolved_lemma_only_by_table": lemma_only_gaps,
        "unresolved_token_strongs": unresolved_strongs["verse_words"],
        "unresolved_token_lemmas": unresolved_lemmas["verse_words"],
        "unresolved_lemma_only_tokens": lemma_only_gaps["verse_words"],
        "invalid_verse_word_positions": invalid_positions,
        **morphology_report,
        **resolution_report,
        "token_coverage_by_language": coverage_by_language,
    }


def _validate_token_identity(connection: sqlite3.Connection) -> dict[str, Any]:
    output: dict[str, Any] = {}
    for table in ("verse_words", "word_forms"):
        prefix = "token" if table == "verse_words" else "word_form"
        source_lemma_missing = int(
            connection.execute(
                f"SELECT COUNT(*) FROM {table} "
                "WHERE TRIM(COALESCE(source_lemma, '')) = ''"
            ).fetchone()[0]
        )
        greek_overwritten = int(
            connection.execute(
                f"SELECT COUNT(*) FROM {table} "
                "WHERE language = 'greek' "
                "AND TRIM(COALESCE(source_lemma, '')) <> '' "
                "AND source_lemma <> lemma"
            ).fetchone()[0]
        )
        resolved_missing_dictionary = int(
            connection.execute(
                f"SELECT COUNT(*) FROM {table} "
                "WHERE resolution_status = 'resolved' "
                "AND TRIM(COALESCE(dictionary_lemma, '')) = ''"
            ).fetchone()[0]
        )
        resolved_missing_compatibility = int(
            connection.execute(
                f"SELECT COUNT(*) FROM {table} "
                "WHERE resolution_status = 'resolved' "
                "AND TRIM(COALESCE(lemma_compatibility, '')) = ''"
            ).fetchone()[0]
        )
        resolved_incompatible = int(
            connection.execute(
                f"SELECT COUNT(*) FROM {table} "
                "WHERE resolution_status = 'resolved' "
                "AND (LOWER(COALESCE(lemma_compatibility, '')) LIKE 'rejected%' "
                "OR LOWER(COALESCE(lemma_compatibility, '')) IN "
                "('incompatible_lexical_assignment', 'unclassified_lemma_mismatch'))"
            ).fetchone()[0]
        )
        rejected_mapping_tokens = int(
            connection.execute(
                f"SELECT COUNT(*) FROM {table} "
                "WHERE resolution_reason LIKE 'incompatible_strongs_mapping:%'"
            ).fetchone()[0]
        )
        rejected_with_identity = int(
            connection.execute(
                f"SELECT COUNT(*) FROM {table} "
                "WHERE resolution_reason LIKE 'incompatible_strongs_mapping:%' "
                "AND (TRIM(COALESCE(strongs_number, '')) <> '' "
                "OR lexicon_entry_id IS NOT NULL "
                "OR TRIM(COALESCE(dictionary_lemma, '')) <> '')"
            ).fetchone()[0]
        )
        resolved_greek = int(
            connection.execute(
                f"SELECT COUNT(*) FROM {table} "
                "WHERE language = 'greek' AND resolution_status = 'resolved'"
            ).fetchone()[0]
        )
        output["source_lemma_missing_" + prefix] = source_lemma_missing
        output["greek_lemma_overwritten_" + prefix] = greek_overwritten
        output["resolved_missing_dictionary_lemma_" + prefix] = resolved_missing_dictionary
        output["resolved_missing_compatibility_" + prefix] = resolved_missing_compatibility
        output["resolved_incompatible_" + prefix] = resolved_incompatible
        output["rejected_mapping_" + prefix] = rejected_mapping_tokens
        output["rejected_mapping_with_identity_" + prefix] = rejected_with_identity
        output["resolved_greek_" + prefix] = resolved_greek
    output["source_lemma_missing_tokens"] = output["source_lemma_missing_token"]
    output["greek_lemma_overwritten_tokens"] = output["greek_lemma_overwritten_token"]
    output["resolved_tokens_missing_dictionary_lemma"] = output[
        "resolved_missing_dictionary_lemma_token"
    ]
    output["resolved_tokens_missing_compatibility"] = output[
        "resolved_missing_compatibility_token"
    ]
    output["resolved_tokens_incompatible"] = output["resolved_incompatible_token"]
    output["rejected_mapping_tokens"] = output["rejected_mapping_token"]
    output["rejected_mapping_tokens_with_lexical_identity"] = output[
        "rejected_mapping_with_identity_token"
    ]
    return output


def _validate_verse_map(connection: sqlite3.Connection) -> dict[str, Any]:
    rows = connection.execute(
        """
        SELECT mapping_origin, relationship, COUNT(*) AS count,
               SUM(CASE WHEN TRIM(COALESCE(token_part, '')) <> ''
                         OR TRIM(COALESCE(english_part, '')) <> ''
                         OR mapping_type = 'partial' THEN 1 ELSE 0 END) AS partial
        FROM verse_map GROUP BY mapping_origin, relationship
        """
    ).fetchall()
    by_origin: dict[str, int] = {}
    by_relationship: dict[str, int] = {}
    partial_rows = 0
    total_rows = 0
    for row in rows:
        count = int(row["count"] or 0)
        total_rows += count
        partial_rows += int(row["partial"] or 0)
        by_origin[str(row["mapping_origin"] or "")] = (
            by_origin.get(str(row["mapping_origin"] or ""), 0) + count
        )
        by_relationship[str(row["relationship"] or "")] = (
            by_relationship.get(str(row["relationship"] or ""), 0) + count
        )
    invalid_rows = int(
        connection.execute(
            """
            SELECT COUNT(*) FROM verse_map
            WHERE TRIM(COALESCE(mapping_origin, '')) = ''
               OR TRIM(COALESCE(relationship, '')) = ''
               OR TRIM(COALESCE(source, '')) = ''
               OR relationship NOT IN (
                   'full','identity','split','merged','partial',
                   'ambiguous','unverified','no_equivalent','token_only'
               )
            """
        ).fetchone()[0]
    )
    partial_full_rows = int(
        connection.execute(
            """
            SELECT COUNT(*) FROM verse_map
            WHERE relationship IN ('full', 'identity')
              AND (
                  TRIM(COALESCE(token_part, '')) <> ''
                  OR TRIM(COALESCE(english_part, '')) <> ''
                  OR mapping_type = 'partial'
              )
            """
        ).fetchone()[0]
    )
    multi_row_full_groups = int(
        connection.execute(
            """
            SELECT COUNT(*) FROM (
                SELECT book, english_chapter, english_verse
                FROM verse_map
                GROUP BY book, english_chapter, english_verse
                HAVING COUNT(*) > 1
                   AND SUM(CASE WHEN relationship IN ('full', 'identity') THEN 1 ELSE 0 END) > 0
            )
            """
        ).fetchone()[0]
    )
    derived_mismatch = int(
        connection.execute(
            """
            SELECT COUNT(*) FROM verse_map
            WHERE mapping_origin = 'derived_identity'
              AND (
                  mapping_type <> 'identity'
                  OR relationship <> 'identity'
                  OR token_chapter <> english_chapter
                  OR token_verse <> english_verse
              )
            """
        ).fetchone()[0]
    )
    no_equivalent_with_tokens = int(
        connection.execute(
            """
            SELECT COUNT(*) FROM verse_map AS vm
            WHERE vm.relationship = 'no_equivalent'
              AND EXISTS (
                  SELECT 1 FROM verse_words AS vw
                  WHERE vw.book = vm.book
                    AND vw.chapter = vm.token_chapter
                    AND vw.verse = vm.token_verse
              )
              AND NOT EXISTS (
                  SELECT 1 FROM verse_map AS other
                  WHERE other.book = vm.book
                    AND other.token_chapter = vm.token_chapter
                    AND other.token_verse = vm.token_verse
                    AND other.relationship NOT IN (
                        'no_equivalent', 'token_only', 'ambiguous'
                    )
                    AND (
                        other.english_chapter <> vm.english_chapter
                        OR other.english_verse <> vm.english_verse
                    )
              )
            """
        ).fetchone()[0]
    )
    return {
        "verse_map_rows": total_rows,
        "verse_map_by_origin": by_origin,
        "verse_map_by_relationship": by_relationship,
        "verse_map_partial_rows": partial_rows,
        "verse_map_edition_rows": int(by_origin.get("edition_versification", 0)),
        "verse_map_derived_identity_rows": int(by_origin.get("derived_identity", 0)),
        "verse_map_no_equivalent_rows": int(by_origin.get("explicit_no_equivalent", 0)),
        "verse_map_invalid_rows": invalid_rows,
        "verse_map_full_rows_with_partial_segments": partial_full_rows,
        "verse_map_multi_row_full_groups": multi_row_full_groups,
        "verse_map_derived_identity_mismatch": derived_mismatch,
        "verse_map_no_equivalent_with_tokens": no_equivalent_with_tokens,
    }


def _coverage_gap_report(connection: sqlite3.Connection) -> dict[str, Any]:
    row = connection.execute(
        """
        SELECT COUNT(*) AS rows, COALESCE(SUM(token_count), 0) AS tokens,
               COUNT(DISTINCT book || '|' || chapter || '|' || verse) AS verses
        FROM lexical_coverage_gaps
        """
    ).fetchone()
    by_language = {
        str(item["language"]): int(item["count"])
        for item in connection.execute(
            "SELECT language, COUNT(*) AS count FROM lexical_coverage_gaps "
            "GROUP BY language ORDER BY language"
        ).fetchall()
    }
    return {
        "coverage_gap_rows": int(row["rows"] or 0),
        "coverage_gap_verses": int(row["verses"] or 0),
        "coverage_gap_tokens": int(row["tokens"] or 0),
        "coverage_gaps_by_language": by_language,
    }


def _classification_report(connection: sqlite3.Connection) -> dict[str, Any]:
    row = connection.execute(
        """
        SELECT COUNT(*) AS pairs,
               SUM(CASE WHEN compatibility = 'accepted' THEN 1 ELSE 0 END) AS accepted,
               SUM(CASE WHEN compatibility = 'rejected' THEN 1 ELSE 0 END) AS rejected,
               SUM(CASE WHEN compatibility NOT IN ('accepted', 'rejected') THEN 1 ELSE 0 END) AS invalid
        FROM lexical_mapping_classifications
        """
    ).fetchone()
    rejected_tokens = int(
        connection.execute(
            "SELECT COALESCE(SUM(token_count), 0) FROM lexical_mapping_classifications "
            "WHERE compatibility = 'rejected'"
        ).fetchone()[0]
    )
    return {
        "mapping_classification_pairs": int(row["pairs"] or 0),
        "mapping_classification_accepted_pairs": int(row["accepted"] or 0),
        "mapping_classification_rejected_pairs": int(row["rejected"] or 0),
        "mapping_classification_invalid_pairs": int(row["invalid"] or 0),
        "mapping_classification_rejected_tokens": rejected_tokens,
    }


def _lexical_metadata_report(connection: sqlite3.Connection) -> dict[str, str]:
    return {
        str(row["key"]): str(row["value"])
        for row in connection.execute(
            "SELECT key, value FROM lexical_metadata ORDER BY key"
        ).fetchall()
    }


DEPTH_DATA_TABLES = (
    "lexical_expanded_entries",
    "lexical_senses",
    "lexical_sense_citations",
    "lexical_semantic_domains",
    "lexical_relations",
    "lexical_morphology_explanations",
)

PERMISSION_RESTRICTED_SOURCE_MARKERS = (
    "tbesh",
    "marble",
    "macula hebrew",
    "sdbh",
)

PROHIBITED_SOURCE_MARKERS = (
    "bdag",
    "halot",
    "twot",
    "nidntt",
)


def _depth_report(connection: sqlite3.Connection) -> dict[str, Any]:
    counts = {table: _table_count(connection, table) for table in DEPTH_DATA_TABLES}
    counts["lexical_source_decisions"] = _table_count(connection, "lexical_source_decisions")
    provenance_missing = 0
    missing_revision = 0
    missing_source_metadata = 0
    for table in DEPTH_DATA_TABLES:
        columns = {
            str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})")
        }
        clauses = [
            "TRIM(COALESCE(source, '')) = ''",
            "TRIM(COALESCE(license, '')) = ''",
            "TRIM(COALESCE(attribution, '')) = ''",
            "source NOT IN (SELECT source FROM lexical_sources)",
        ]
        if "source_revision" in columns:
            clauses.append("TRIM(COALESCE(source_revision, '')) = ''")
        bad = int(
            connection.execute(
                f"SELECT COUNT(*) FROM {table} WHERE " + " OR ".join(clauses)
            ).fetchone()[0]
        )
        provenance_missing += bad
        if "source_revision" in columns:
            missing_revision += int(
                connection.execute(
                    f"SELECT COUNT(*) FROM {table} "
                    "WHERE TRIM(COALESCE(source_revision, '')) = ''"
                ).fetchone()[0]
            )
        missing_source_metadata += int(
            connection.execute(
                f"SELECT COUNT(*) FROM {table} "
                "WHERE source NOT IN (SELECT source FROM lexical_sources)"
            ).fetchone()[0]
        )
    senses_missing_definition = int(
        connection.execute(
            "SELECT COUNT(*) FROM lexical_senses WHERE TRIM(COALESCE(definition, '')) = ''"
        ).fetchone()[0]
    )
    citations_invalid_reference = int(
        connection.execute(
            """
            SELECT COUNT(*) FROM lexical_sense_citations
            WHERE TRIM(COALESCE(book, '')) = ''
               OR TRIM(COALESCE(strongs_number, '')) = ''
               OR chapter <= 0 OR verse <= 0
            """
        ).fetchone()[0]
    )
    orphaned_citations = int(
        connection.execute(
            """
            SELECT COUNT(*) FROM lexical_sense_citations AS c
            LEFT JOIN lexical_senses AS s ON s.id = c.sense_id
            WHERE s.id IS NULL
            """
        ).fetchone()[0]
    )
    relations_missing_target = int(
        connection.execute(
            """
            SELECT COUNT(*) FROM lexical_relations
            WHERE (TRIM(COALESCE(related_lemma, '')) = ''
                   AND TRIM(COALESCE(related_strongs_number, '')) = ''
                   AND TRIM(COALESCE(related_source_entry_id, '')) = '')
               OR TRIM(COALESCE(relation_type, '')) = ''
            """
        ).fetchone()[0]
    )
    morphology_missing_explanation = int(
        connection.execute(
            "SELECT COUNT(*) FROM lexical_morphology_explanations "
            "WHERE TRIM(COALESCE(source_explanation, '')) = ''"
        ).fetchone()[0]
    )
    accepted_sources = [
        str(row[0])
        for row in connection.execute(
            "SELECT source FROM lexical_source_decisions WHERE decision = 'accepted'"
        ).fetchall()
    ]
    excluded_sources = [
        str(row[0])
        for row in connection.execute(
            "SELECT source FROM lexical_source_decisions WHERE decision = 'excluded'"
        ).fetchall()
    ]
    imported_sources = [
        str(row[0])
        for row in connection.execute(
            "SELECT source FROM lexical_sources ORDER BY source"
        ).fetchall()
    ]
    accepted_markers = " ".join(accepted_sources + imported_sources).lower()
    prohibited_imported = [
        marker for marker in PROHIBITED_SOURCE_MARKERS if marker in accepted_markers
    ]
    permission_restricted_imported = [
        marker
        for marker in PERMISSION_RESTRICTED_SOURCE_MARKERS
        if marker in accepted_markers
    ]

    coverage_by_language: dict[str, dict[str, Any]] = {}
    for row in connection.execute(
        """
        SELECT e.language,
               COUNT(*) AS entries,
               SUM(CASE WHEN x.strongs_number IS NOT NULL THEN 1 ELSE 0 END) AS entries_with_expanded,
               COUNT(DISTINCT x.strongs_number) AS distinct_expanded_strongs
        FROM lexical_entries AS e
        LEFT JOIN (
            SELECT DISTINCT language, strongs_number
            FROM lexical_expanded_entries
        ) AS x
          ON x.language = e.language AND x.strongs_number = e.strongs_number
        GROUP BY e.language
        ORDER BY e.language
        """
    ):
        total_entries = int(row["entries"] or 0)
        with_expanded = int(row["entries_with_expanded"] or 0)
        coverage_by_language[str(row["language"])] = {
            "entries": total_entries,
            "entries_with_expanded_data": with_expanded,
            "entries_without_expanded_data": total_entries - with_expanded,
            "distinct_expanded_strongs": int(row["distinct_expanded_strongs"] or 0),
            "expanded_coverage_pct": (
                round(with_expanded * 100.0 / total_entries, 2) if total_entries else 0.0
            ),
            "entries_with_citation": 0,
            "expanded_source_entries_with_citation": 0,
        }
    for language, count in connection.execute(
        """
        SELECT e.language, COUNT(DISTINCT e.id) AS count
        FROM lexical_entries AS e
        WHERE EXISTS (
            SELECT 1
            FROM lexical_expanded_entries AS x
            JOIN lexical_senses AS s ON s.expanded_entry_id = x.id
            JOIN lexical_sense_citations AS c ON c.sense_id = s.id
            WHERE x.language = e.language
              AND x.strongs_number = e.strongs_number
        )
        GROUP BY e.language
        ORDER BY e.language
        """
    ).fetchall():
        key = str(language)
        if key in coverage_by_language:
            coverage_by_language[key]["entries_with_citation"] = int(count or 0)
    for language, count in connection.execute(
        """
        SELECT x.language, COUNT(DISTINCT x.id) AS count
        FROM lexical_expanded_entries AS x
        WHERE EXISTS (
            SELECT 1
            FROM lexical_senses AS s
            JOIN lexical_sense_citations AS c ON c.sense_id = s.id
            WHERE s.expanded_entry_id = x.id
        )
        GROUP BY x.language
        ORDER BY x.language
        """
    ).fetchall():
        key = str(language)
        if key in coverage_by_language:
            coverage_by_language[key]["expanded_source_entries_with_citation"] = int(
                count or 0
            )
    sources_by_language: list[dict[str, Any]] = []
    for table in ("lexical_expanded_entries", "lexical_senses", "lexical_sense_citations"):
        for row in connection.execute(
            f"SELECT source, language, COUNT(*) AS count FROM {table} "
            "GROUP BY source, language ORDER BY source, language"
        ).fetchall():
            sources_by_language.append(
                {
                    "table": table,
                    "source": row["source"],
                    "language": row["language"],
                    "count": int(row["count"] or 0),
                }
            )
    relations_by_type = {
        str(row["relation_type"]): int(row["count"] or 0)
        for row in connection.execute(
            "SELECT relation_type, COUNT(*) AS count FROM lexical_relations "
            "GROUP BY relation_type ORDER BY relation_type"
        ).fetchall()
    }
    morphology_by_language = {
        str(row[0]): int(row[1] or 0)
        for row in connection.execute(
            "SELECT language, COUNT(*) FROM lexical_morphology_explanations "
            "GROUP BY language ORDER BY language"
        ).fetchall()
    }
    return {
        "depth_table_counts": counts,
        "expanded_entry_coverage_by_language": coverage_by_language,
        "depth_counts_by_source_language": sources_by_language,
        "relations_by_type": relations_by_type,
        "morphology_explanations_by_language": morphology_by_language,
        "depth_source_decisions": {
            "accepted": accepted_sources,
            "excluded": excluded_sources,
            "total": len(accepted_sources) + len(excluded_sources),
        },
        "depth_provenance_incomplete": provenance_missing,
        "depth_rows_missing_source_metadata": missing_source_metadata,
        "depth_senses_missing_definition": senses_missing_definition,
        "depth_citations_invalid_reference": citations_invalid_reference,
        "depth_orphaned_citations": orphaned_citations,
        "depth_relations_missing_target": relations_missing_target,
        "depth_morphology_missing_explanation": morphology_missing_explanation,
        "prohibited_sources_imported": prohibited_imported,
        "permission_restricted_sources_imported": permission_restricted_imported,
    }


def _strict_problems(report: dict[str, Any]) -> list[str]:
    checks = (
        ("unresolved_token_strongs", "token Strong's numbers do not resolve"),
        ("invalid_verse_word_positions", "verse words have invalid reference positions"),
        ("invalid_morphology_json", "token morphology JSON is malformed"),
        ("tokens_missing_resolution_status", "tokens are missing a resolution status"),
        ("tokens_invalid_resolution_status", "tokens have an invalid resolution status"),
    )
    problems = []
    for key, label in checks:
        value = int(report.get(key) or 0)
        if value:
            problems.append(f"{value} {label}")
    word_form_unresolved_strongs = int(
        (report.get("unresolved_strongs_by_table") or {}).get("word_forms") or 0
    )
    if word_form_unresolved_strongs:
        problems.append(
            f"{word_form_unresolved_strongs} derived word forms have unresolved Strong's numbers"
        )
    identity_checks = (
        ("source_lemma_missing_tokens", "tokens are missing preserved source lemmas"),
        ("source_lemma_missing_word_form", "word forms are missing preserved source lemmas"),
        ("greek_lemma_overwritten_tokens", "Greek tokens overwrite source lemmas with dictionary lemmas"),
        ("greek_lemma_overwritten_word_form", "Greek word forms overwrite source lemmas with dictionary lemmas"),
        ("resolved_tokens_missing_dictionary_lemma", "resolved tokens are missing dictionary entry lemmas"),
        ("resolved_missing_dictionary_lemma_word_form", "resolved word forms are missing dictionary entry lemmas"),
        ("resolved_tokens_missing_compatibility", "resolved tokens are missing lemma compatibility classifications"),
        ("resolved_missing_compatibility_word_form", "resolved word forms are missing lemma compatibility classifications"),
        ("resolved_tokens_incompatible", "resolved tokens use incompatible lemma mappings"),
        ("resolved_incompatible_word_form", "resolved word forms use incompatible lemma mappings"),
        ("rejected_mapping_tokens_with_lexical_identity", "rejected Strong's mappings still carry a Strong's or dictionary identity"),
        ("rejected_mapping_with_identity_word_form", "rejected word-form mappings still carry a Strong's or dictionary identity"),
        ("verse_map_invalid_rows", "verse_map rows are malformed"),
        ("verse_map_full_rows_with_partial_segments", "full verse_map rows carry partial segment markers"),
        ("verse_map_multi_row_full_groups", "English references have multiple rows marked full/identity"),
        ("verse_map_derived_identity_mismatch", "derived identity verse_map rows do not match direct references"),
        ("verse_map_no_equivalent_with_tokens", "explicit no-equivalent rows point at existing token rows"),
        ("mapping_classification_invalid_pairs", "mapping classification rows have invalid compatibility"),
    )
    for key, label in identity_checks:
        value = int(report.get(key) or 0)
        if value:
            problems.append(f"{value} {label}")
    depth_checks = (
        ("depth_provenance_incomplete", "depth rows have incomplete source provenance"),
        ("depth_rows_missing_source_metadata", "depth rows reference missing source metadata"),
        ("depth_senses_missing_definition", "lexical senses have empty definitions"),
        ("depth_citations_invalid_reference", "sense citations have invalid references"),
        ("depth_orphaned_citations", "sense citations reference missing senses"),
        ("depth_relations_missing_target", "lexical relations have missing targets"),
        ("depth_morphology_missing_explanation", "morphology explanations are empty"),
    )
    for key, label in depth_checks:
        value = int(report.get(key) or 0)
        if value:
            problems.append(f"{value} {label}")
    for key, label in (
        ("prohibited_sources_imported", "prohibited proprietary sources are imported"),
        ("permission_restricted_sources_imported", "permission-restricted sources are imported"),
    ):
        values = report.get(key) or []
        if values:
            problems.append(f"{label}: {', '.join(values)}")
    if int(report.get("schema_version") or 0) < SCHEMA_VERSION:
        problems.append(
            f"schema version {report.get('schema_version')} is older than required {SCHEMA_VERSION}"
        )
    provenance_problems = []
    for key in (
        "sources_missing_license",
        "sources_missing_attribution",
        "sources_missing_revision",
        "sources_unspecified_revision",
        "sources_missing_license_url",
        "sources_missing_redistribution_status",
        "sources_missing_content_hash",
    ):
        if int(report.get(key) or 0):
            provenance_problems.append(f"{report[key]} {key}")
    if provenance_problems:
        problems.append("incomplete source provenance: " + ", ".join(provenance_problems))
    total_tokens = int(report.get("verse_words") or 0)
    if total_tokens >= CORPUS_THRESHOLD_MIN_TOKENS:
        if int(report.get("sources_non_pinned_revision") or 0):
            problems.append(
                f"{report['sources_non_pinned_revision']} sources do not have a pinned 40-character revision"
            )
        coverage = report.get("token_coverage_by_language") or {}
        greek = coverage.get("greek") or {}
        if int(greek.get("tokens") or 0):
            stored_pct = float(greek.get("stored_strongs_pct") or 0)
            if stored_pct < 99.0:
                problems.append(
                    f"Greek stored Strong's coverage {stored_pct:.2f}% is below 99.0%"
                )
        missing_status = int(report.get("tokens_missing_resolution_status") or 0)
        if missing_status:
            problems.append(f"{missing_status} tokens are unclassified")
        for language, stats in coverage.items():
            tokens = int(stats.get("tokens") or 0)
            if tokens and float(stats.get("morphology_decoded_pct") or 100) < 99.0:
                problems.append(
                    f"{language} morphology coverage is below 99.0%"
                )
        if int(report.get("word_forms") or 0) == 0:
            problems.append("word_forms table is empty")
        if int(report.get("verse_map_rows") or 0) == 0:
            problems.append("verse_map table is empty")
        if reported_depth := report.get("depth_table_counts") or {}:
            for table in (
                "lexical_expanded_entries",
                "lexical_senses",
                "lexical_morphology_explanations",
                "lexical_source_decisions",
            ):
                if int(reported_depth.get(table) or 0) == 0:
                    problems.append(f"{table} table has no imported depth data")
            decisions = report.get("depth_source_decisions") or {}
            if not (decisions.get("excluded") or []):
                problems.append("lexical_source_decisions records no excluded sources")
            expanded = report.get("expanded_entry_coverage_by_language") or {}
            for language, stats in expanded.items():
                if int(stats.get("entries") or 0) > 0 and int(
                    stats.get("entries_with_expanded_data") or 0
                ) == 0:
                    problems.append(
                        f"{language} entries have no expanded lexical source data"
                    )
        metadata = report.get("lexical_metadata") or {}
        for key in (
            "dataset_license",
            "dataset_attribution",
            "dataset_changes",
            "dataset_license_url",
            "dataset_redistribution_status",
        ):
            if not str(metadata.get(key) or "").strip():
                problems.append(f"lexical_metadata is missing {key}")
    return problems


def _table_count(connection: sqlite3.Connection, table: str) -> int:
    return int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def _unresolved_strongs(connection: sqlite3.Connection, table: str) -> int:
    return int(
        connection.execute(
            f"""
            SELECT COUNT(*)
            FROM {table} AS token
            LEFT JOIN lexical_entries AS entry
              ON entry.strongs_number = token.strongs_number
            WHERE TRIM(COALESCE(token.strongs_number, '')) <> ''
              AND entry.id IS NULL
            """
        ).fetchone()[0]
    )


def _unresolved_lemmas(connection: sqlite3.Connection, table: str) -> int:
    return int(
        connection.execute(
            f"""
            SELECT COUNT(*)
            FROM {table} AS token
            LEFT JOIN lexical_entries AS entry
              ON entry.strongs_number = token.strongs_number
              OR (
                  entry.language = token.language
                  AND entry.normalized_lemma_exact = token.normalized_lemma_exact
              )
            WHERE (
                    TRIM(COALESCE(token.strongs_number, '')) <> ''
                 OR TRIM(COALESCE(token.normalized_lemma_exact, '')) <> ''
              )
              AND entry.id IS NULL
            """
        ).fetchone()[0]
    )


def _unresolved_lemma_only_tokens(connection: sqlite3.Connection, table: str) -> int:
    return int(
        connection.execute(
            f"""
            SELECT COUNT(*)
            FROM {table} AS token
            LEFT JOIN lexical_entries AS entry
              ON entry.language = token.language
             AND entry.normalized_lemma_exact = token.normalized_lemma_exact
            WHERE TRIM(COALESCE(token.normalized_lemma_exact, '')) <> ''
              AND TRIM(COALESCE(token.strongs_number, '')) = ''
              AND entry.id IS NULL
            """
        ).fetchone()[0]
    )


def _invalid_verse_word_positions(connection: sqlite3.Connection) -> int:
    return int(
        connection.execute(
            """
            SELECT COUNT(*)
            FROM verse_words
            WHERE TRIM(COALESCE(book, '')) = ''
               OR chapter <= 0
               OR verse <= 0
               OR word_position <= 0
            """
        ).fetchone()[0]
    )


def _resolution_report(connection: sqlite3.Connection) -> dict[str, Any]:
    status_counts: dict[str, int] = {}
    missing_status = 0
    invalid_status = 0
    reason_counts: dict[str, int] = {}
    invalid_languages = 0
    for table in ("verse_words", "word_forms"):
        for row in connection.execute(
            f"""
            SELECT language, resolution_status, resolution_reason, COUNT(*) AS count
            FROM {table}
            GROUP BY language, resolution_status, resolution_reason
            """
        ):
            count = int(row["count"])
            language = str(row["language"] or "")
            status = str(row["resolution_status"] or "")
            if language not in VALID_LANGUAGES:
                invalid_languages += count
            if not status:
                missing_status += count
            elif status not in VALID_RESOLUTION_STATUSES:
                invalid_status += count
            else:
                status_counts[status] = status_counts.get(status, 0) + count
            reason = str(row["resolution_reason"] or "").strip()
            if reason and status != "resolved":
                reason_counts[reason] = reason_counts.get(reason, 0) + count
    return {
        "resolution_status_counts": status_counts,
        "resolution_reason_counts": reason_counts,
        "tokens_missing_resolution_status": missing_status,
        "tokens_invalid_resolution_status": invalid_status,
        "tokens_invalid_language": invalid_languages,
    }


def _coverage_by_language(connection: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    output: dict[str, dict[str, Any]] = {}
    for row in connection.execute(
        """
        SELECT
            language,
            COUNT(*) AS tokens,
            SUM(CASE WHEN TRIM(COALESCE(strongs_number, '')) <> '' THEN 1 ELSE 0 END) AS stored_strongs,
            SUM(CASE WHEN resolution_status = 'resolved' THEN 1 ELSE 0 END) AS resolved,
            SUM(CASE WHEN resolution_status = 'prefix_or_particle' THEN 1 ELSE 0 END) AS prefix_or_particle,
            SUM(CASE WHEN resolution_status = 'source_gap' THEN 1 ELSE 0 END) AS source_gap
        FROM verse_words
        GROUP BY language
        ORDER BY language
        """
    ):
        tokens = int(row["tokens"] or 0)
        stored = int(row["stored_strongs"] or 0)
        resolved = int(row["resolved"] or 0)
        output[str(row["language"])] = {
            "tokens": tokens,
            "stored_strongs": stored,
            "stored_strongs_pct": round(100.0 * stored / tokens, 4) if tokens else 0.0,
            "resolved": resolved,
            "resolved_pct": round(100.0 * resolved / tokens, 4) if tokens else 0.0,
            "prefix_or_particle": int(row["prefix_or_particle"] or 0),
            "source_gap": int(row["source_gap"] or 0),
        }
    for language, stats in output.items():
        morphology = _morphology_by_language(connection).get(language)
        if morphology:
            stats.update(morphology)
    return output


def _morphology_by_language(connection: sqlite3.Connection) -> dict[str, dict[str, int]]:
    output: dict[str, dict[str, int]] = {}
    cache: dict[tuple[str, str], dict[str, Any]] = {}
    counts: dict[str, list[int]] = {}
    for row in connection.execute(
        """
        SELECT language, morphology_code, COUNT(*) AS count
        FROM verse_words
        GROUP BY language, morphology_code
        """
    ):
        language = str(row["language"])
        code = str(row["morphology_code"] or "").strip()
        count = int(row["count"])
        bucket = counts.setdefault(language, [0, 0, 0])
        bucket[0] += count
        if not code:
            continue
        key = (language, code)
        if key not in cache:
            cache[key] = decode_morphology(language, code)
        decoded = cache[key]
        if decoded.get("unknown_code"):
            bucket[2] += count
        elif decoded:
            bucket[1] += count
    for language, (total, parsed, unknown) in counts.items():
        output[language] = {
            "morphology_tokens": total,
            "morphology_decoded": parsed,
            "morphology_unknown": unknown,
            "morphology_decoded_pct": round(100.0 * parsed / total, 4) if total else 0.0,
        }
    return output


def _morphology_report(connection: sqlite3.Connection) -> dict[str, Any]:
    invalid_json = 0
    unknown_codes = 0
    parsed_codes = 0
    cache: dict[tuple[str, str], dict[str, Any]] = {}
    for table in ("verse_words", "word_forms"):
        rows = connection.execute(
            f"""
            SELECT language, morphology_code, morphology_json
            FROM {table}
            WHERE TRIM(COALESCE(morphology_code, '')) <> ''
               OR TRIM(COALESCE(morphology_json, '')) <> ''
            """
        ).fetchall()
        for row in rows:
            morphology_json = str(row["morphology_json"] or "").strip()
            if morphology_json:
                try:
                    parsed = json.loads(morphology_json)
                except (TypeError, ValueError):
                    invalid_json += 1
                    parsed = None
                if parsed is not None and not isinstance(parsed, dict):
                    invalid_json += 1
            code = str(row["morphology_code"] or "").strip()
            if code:
                language = str(row["language"])
                key = (language, code)
                if key not in cache:
                    cache[key] = decode_morphology(language, code)
                decoded = cache[key]
                if decoded.get("unknown_code"):
                    unknown_codes += 1
                elif decoded:
                    parsed_codes += 1
    return {
        "parsed_morphology_codes": parsed_codes,
        "unknown_morphology_codes": unknown_codes,
        "invalid_morphology_json": invalid_json,
        "morphology_by_language": _morphology_by_language(connection),
    }


if __name__ == "__main__":
    raise SystemExit(main())
