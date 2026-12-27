"""Read-only SQLite repository for lexical runtime lookups."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from pathlib import Path
from typing import Any

from framework.canonical_library.lexicon_normalization import (
    normalize_lemma_identity,
    normalize_script_form,
    normalize_strongs_number,
    normalize_transliteration as normalize_lexical_transliteration,
    transliteration_aliases,
)

from .models import LexicalEntry, WordOccurrence


class LexicalRepository:
    """Query the generated lexical database without loading source XML."""

    def __init__(self, database_path: str | Path, *, read_only: bool = True) -> None:
        self.path = Path(database_path)
        self.read_only = read_only
        self._local = threading.local()
        self._connections: list[sqlite3.Connection] = []
        self._lock = threading.Lock()
        self._table_cache: dict[str, bool] = {}

    def close(self) -> None:
        with self._lock:
            connections = list(self._connections)
            self._connections.clear()
        for connection in connections:
            connection.close()

    def __del__(self) -> None:
        """Close thread-local connections if the repository is not closed explicitly."""

        try:
            self.close()
        except (AttributeError, TypeError):
            # Destructors can run after partially initialized objects or module
            # globals have already been torn down during interpreter shutdown.
            pass

    def lookup_by_strongs(self, language: str, strongs: str) -> list[LexicalEntry]:
        language = language.strip().lower()
        normalized = _normalize_strongs(strongs, language)
        if not normalized:
            return []
        rows = self._connection.execute(
            """
            SELECT e.*, s.attribution
            FROM lexical_entries AS e
            LEFT JOIN lexical_sources AS s ON s.source = e.source
            WHERE e.language = ? AND e.strongs_number = ?
            ORDER BY e.source, e.id
            """,
            (language, normalized),
        ).fetchall()
        return [_entry_from_row(row) for row in rows]

    def lookup_by_strongs_any_language(self, strongs: str) -> list[LexicalEntry]:
        """Look up a Strong's identifier across Hebrew/Aramaic/Greek.

        Strong's identifiers are unique within the H range and the G range, so
        an exact identifier is safe cross-language identity. This is needed for
        Aramaic tokens whose dictionary entry is tagged as a shared proper name
        in the Hebrew source (for example H426 / H1841).
        """

        normalized = normalize_strongs_number(strongs)
        if not normalized:
            return []
        if normalized[0] not in {"H", "G"}:
            return []
        rows = self._connection.execute(
            """
            SELECT e.*, s.attribution
            FROM lexical_entries AS e
            LEFT JOIN lexical_sources AS s ON s.source = e.source
            WHERE e.strongs_number = ?
            ORDER BY CASE e.language WHEN 'aramaic' THEN 0 ELSE 1 END, e.source, e.id
            """,
            (normalized,),
        ).fetchall()
        return [_entry_from_row(row) for row in rows]

    def lookup_by_lemma(self, language: str, lemma: str) -> list[LexicalEntry]:
        language = language.strip().lower()
        normalized = _normalize_form(lemma, language=language)
        if not normalized:
            return []
        rows = self._connection.execute(
            """
            SELECT e.*, s.attribution
            FROM lexical_entries AS e
            LEFT JOIN lexical_sources AS s ON s.source = e.source
            WHERE e.language = ? AND e.normalized_lemma = ?
            ORDER BY e.source, e.id
            """,
            (language, normalized),
        ).fetchall()
        return [_entry_from_row(row) for row in rows]

    def lookup_by_lemma_exact(self, language: str, lemma: str) -> list[LexicalEntry]:
        language = language.strip().lower()
        normalized = normalize_lemma_identity(lemma, language=language)
        if not normalized:
            return []
        rows = self._connection.execute(
            """
            SELECT e.*, s.attribution
            FROM lexical_entries AS e
            LEFT JOIN lexical_sources AS s ON s.source = e.source
            WHERE e.language = ? AND e.normalized_lemma_exact = ?
            ORDER BY e.source, e.id
            """,
            (language, normalized),
        ).fetchall()
        return [_entry_from_row(row) for row in rows]

    def lookup_by_transliteration(self, language: str, transliteration: str) -> list[LexicalEntry]:
        normalized = _normalize_transliteration(transliteration)
        if not normalized:
            return []
        aliases = transliteration_aliases(transliteration, language=language)
        placeholders = ",".join("?" for _ in aliases)
        rows = self._connection.execute(
            f"""
            SELECT e.*, s.attribution
            FROM lexical_entries AS e
            LEFT JOIN lexical_sources AS s ON s.source = e.source
            WHERE e.language = ? AND e.normalized_transliteration IN ({placeholders})
            ORDER BY CASE WHEN e.normalized_transliteration = ? THEN 0 ELSE 1 END,
                     e.source, e.id
            """,
            (language.strip().lower(), *aliases, normalized),
        ).fetchall()
        return [_entry_from_row(row) for row in rows]

    def lookup_word_form(self, language: str, form: str) -> list[WordOccurrence]:
        if not self._has_table("word_forms"):
            return []
        language = str(language or "").strip().lower()
        normalized_form = _normalize_form(form, language=language)
        aliases = transliteration_aliases(form, language=language)
        if not normalized_form and not aliases:
            return []
        order = "surface_form, normalized_lemma, strongs_number, source_word_id"
        if aliases:
            transliteration_placeholders = ",".join("?" for _ in aliases)
            rows = self._connection.execute(
                f"""
                SELECT * FROM word_forms
                WHERE language = ? AND normalized_form = ?
                UNION
                SELECT * FROM word_forms
                WHERE language = ?
                  AND normalized_transliteration IN ({transliteration_placeholders})
                ORDER BY {order}
                LIMIT 100
                """,
                (language, normalized_form, language, *aliases),
            ).fetchall()
        else:
            rows = self._connection.execute(
                f"""
                SELECT * FROM word_forms
                WHERE language = ? AND normalized_form = ?
                ORDER BY {order}
                LIMIT 100
                """,
                (language, normalized_form),
            ).fetchall()
        return [_occurrence_from_word_form_row(row) for row in rows]

    # Alias that matches the older architecture note name.
    lookup_word_forms = lookup_word_form

    def count(self) -> int:
        return int(self._connection.execute("SELECT COUNT(*) FROM lexical_entries").fetchone()[0])

    def count_table(self, table: str) -> int:
        """Return a row count for a known lexical table, or 0 when absent."""

        if table not in {
            "lexical_entries",
            "lexical_sources",
            "word_forms",
            "verse_words",
            "verse_map",
            "lexical_metadata",
            "lexical_mapping_classifications",
            "lexical_coverage_gaps",
        }:
            raise ValueError(f"unsupported lexical table for diagnostics: {table}")
        if not self._has_table(table):
            return 0
        return int(self._connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])

    def counts_by_language(self) -> dict[str, int]:
        rows = self._connection.execute(
            """
            SELECT language, COUNT(*) AS entry_count
            FROM lexical_entries
            GROUP BY language
            ORDER BY language
            """
        ).fetchall()
        return {str(row["language"]): int(row["entry_count"]) for row in rows}

    def sources(self) -> list[dict[str, str]]:
        rows = self._connection.execute(
            """
            SELECT source, license, attribution, source_url, revision,
                   imported_at, source_file, license_url, redistribution_status,
                   content_hash, retrieved_at
            FROM lexical_sources
            ORDER BY source, revision
            """
        ).fetchall()
        return [dict(row) for row in rows]

    def lookup_verse_words(self, book: str, chapter: int, verse: int) -> list[WordOccurrence]:
        if not self._has_table("verse_words"):
            return []
        rows = self._connection.execute(
            """
            SELECT *
            FROM verse_words
            WHERE book = ? AND chapter = ? AND verse = ?
            ORDER BY word_position, language, source_word_id
            """,
            (str(book).strip(), int(chapter), int(verse)),
        ).fetchall()
        return [_occurrence_from_row(row) for row in rows]

    def count_verse_words(self, book: str, chapter: int, verse: int) -> int:
        if not self._has_table("verse_words"):
            return 0
        return int(
            self._connection.execute(
                """
                SELECT COUNT(*)
                FROM verse_words
                WHERE book = ? AND chapter = ? AND verse = ?
                """,
                (str(book).strip(), int(chapter), int(verse)),
            ).fetchone()[0]
        )

    def count_passage_words(
        self,
        book: str,
        chapter: int,
        verse_start: int | None = None,
        verse_end: int | None = None,
    ) -> int:
        """Count indexed verse tokens for a chapter or passage range."""

        if not self._has_table("verse_words"):
            return 0
        parameters: list[Any] = [str(book).strip(), int(chapter)]
        predicate = "book = ? AND chapter = ?"
        if verse_start is not None:
            predicate += " AND verse >= ? AND verse <= ?"
            parameters.extend([int(verse_start), int(verse_end or verse_start)])
        return int(
            self._connection.execute(
                f"SELECT COUNT(*) FROM verse_words WHERE {predicate}",
                tuple(parameters),
            ).fetchone()[0]
        )

    def lookup_word_at_position(
        self,
        book: str,
        chapter: int,
        verse: int,
        position: int,
    ) -> WordOccurrence | None:
        if not self._has_table("verse_words"):
            return None
        row = self._connection.execute(
            """
            SELECT *
            FROM verse_words
            WHERE book = ? AND chapter = ? AND verse = ? AND word_position = ?
            ORDER BY language, source_word_id
            LIMIT 1
            """,
            (str(book).strip(), int(chapter), int(verse), int(position)),
        ).fetchone()
        return _occurrence_from_row(row) if row else None

    def find_occurrences(
        self,
        language: str,
        lemma: str,
        limit: int = 5,
    ) -> list[WordOccurrence]:
        if limit <= 0 or not self._has_table("verse_words"):
            return []
        rows = self._connection.execute(
            """
            SELECT *
            FROM verse_words
            WHERE language = ? AND normalized_lemma = ?
            ORDER BY book, chapter, verse, word_position
            LIMIT ?
            """,
            (
                str(language).strip().lower(),
                _normalize_form(lemma, language=str(language).strip().lower()),
                int(limit),
            ),
        ).fetchall()
        return [_occurrence_from_row(row) for row in rows]

    def find_occurrences_by_strongs(
        self,
        language: str,
        strongs_number: str,
        limit: int = 5,
    ) -> list[WordOccurrence]:
        if limit <= 0 or not self._has_table("verse_words"):
            return []
        normalized = _normalize_strongs_unfiltered(strongs_number)
        if not normalized:
            return []
        rows = self._connection.execute(
            """
            SELECT *
            FROM verse_words
            WHERE language = ? AND strongs_number = ?
            ORDER BY book, chapter, verse, word_position
            LIMIT ?
            """,
            (str(language).strip().lower(), normalized, int(limit)),
        ).fetchall()
        return [_occurrence_from_row(row) for row in rows]

    def resolve_english_verse(
        self,
        book: str,
        chapter: int,
        verse: int,
    ) -> list[dict[str, Any]]:
        """Resolve an English (KJV-style) reference to token verse rows.

        Verified edition mappings always sort before derived identity rows and
        explicit no-equivalent rows.  Partial segment columns are returned so
        callers can represent split/merged relationships explicitly.
        """

        if not self._has_table("verse_map"):
            return []
        rows = self._connection.execute(
            """
            SELECT book, token_chapter, token_verse, token_part,
                   english_chapter, english_verse, english_part,
                   mapping_type, relationship, mapping_origin, source,
                   source_word_id, reason
            FROM verse_map
            WHERE book = ? AND english_chapter = ? AND english_verse = ?
            ORDER BY CASE mapping_origin
                         WHEN 'verified_map' THEN 0
                         WHEN 'edition_versification' THEN 1
                         WHEN 'derived_identity' THEN 2
                         WHEN 'explicit_no_equivalent' THEN 3
                         WHEN 'token_only' THEN 4
                         ELSE 5
                     END,
                     CASE relationship
                         WHEN 'full' THEN 0
                         WHEN 'identity' THEN 0
                         WHEN 'split' THEN 1
                         WHEN 'merged' THEN 2
                         WHEN 'partial' THEN 3
                         WHEN 'ambiguous' THEN 4
                         WHEN 'no_equivalent' THEN 5
                         ELSE 6
                     END,
                     token_chapter, token_verse, token_part, english_part, source
            """,
            (str(book).strip(), int(chapter), int(verse)),
        ).fetchall()
        return [dict(row) for row in rows]

    def has_verse_map_rows(self) -> bool:
        if not self._has_table("verse_map"):
            return False
        return (
            self._connection.execute("SELECT 1 FROM verse_map LIMIT 1").fetchone()
            is not None
        )

    def resolve_token_verse(
        self,
        book: str,
        token_chapter: int,
        token_verse: int,
    ) -> list[dict[str, Any]]:
        """Return English mapping rows that point at a token verse."""

        if not self._has_table("verse_map"):
            return []
        rows = self._connection.execute(
            """
            SELECT book, token_chapter, token_verse, token_part,
                   english_chapter, english_verse, english_part,
                   mapping_type, relationship, mapping_origin, source,
                   source_word_id, reason
            FROM verse_map
            WHERE book = ? AND token_chapter = ? AND token_verse = ?
            ORDER BY english_chapter, english_verse, english_part, source
            """,
            (str(book).strip(), int(token_chapter), int(token_verse)),
        ).fetchall()
        return [dict(row) for row in rows]

    def lookup_coverage_gaps(
        self,
        book: str | None = None,
        chapter: int | None = None,
        verse: int | None = None,
        language: str | None = None,
    ) -> list[dict[str, Any]]:
        if not self._has_table("lexical_coverage_gaps"):
            return []
        clauses: list[str] = []
        parameters: list[Any] = []
        if book is not None:
            clauses.append("book = ?")
            parameters.append(str(book).strip())
        if chapter is not None:
            clauses.append("chapter = ?")
            parameters.append(int(chapter))
        if verse is not None:
            clauses.append("verse = ?")
            parameters.append(int(verse))
        if language is not None:
            clauses.append("language = ?")
            parameters.append(str(language).strip().lower())
        predicate = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._connection.execute(
            f"""
            SELECT book, chapter, verse, language, source, present_in,
                   absent_from, token_count, reason
            FROM lexical_coverage_gaps
            {predicate}
            ORDER BY book, chapter, verse, language, source
            """,
            tuple(parameters),
        ).fetchall()
        return [dict(row) for row in rows]

    def lookup_mapping_classifications(
        self,
        language: str | None = None,
    ) -> list[dict[str, Any]]:
        if not self._has_table("lexical_mapping_classifications"):
            return []
        if language is None:
            rows = self._connection.execute(
                """
                SELECT language, source_lemma, strongs_number, entry_lemma,
                       macula_lemma, classification, compatibility,
                       token_count, evidence
                FROM lexical_mapping_classifications
                ORDER BY language, source_lemma, strongs_number, entry_lemma, macula_lemma
                """
            ).fetchall()
        else:
            rows = self._connection.execute(
                """
                SELECT language, source_lemma, strongs_number, entry_lemma,
                       macula_lemma, classification, compatibility,
                       token_count, evidence
                FROM lexical_mapping_classifications
                WHERE language = ?
                ORDER BY source_lemma, strongs_number, entry_lemma, macula_lemma
                """,
                (str(language).strip().lower(),),
            ).fetchall()
        return [dict(row) for row in rows]

    def lookup_mapping_classification_summary(
        self,
        language: str = "greek",
    ) -> dict[str, int]:
        if not self._has_table("lexical_mapping_classifications"):
            return {}
        rows = self._connection.execute(
            """
            SELECT classification, compatibility, COUNT(*) AS count,
                   COALESCE(SUM(token_count), 0) AS tokens
            FROM lexical_mapping_classifications
            WHERE language = ?
            GROUP BY classification, compatibility
            ORDER BY classification, compatibility
            """,
            (str(language).strip().lower(),),
        ).fetchall()
        return {
            f"{row['classification']}:{row['compatibility']}": int(row["count"])
            for row in rows
        }

    def lookup_lexical_metadata(self) -> dict[str, str]:
        if not self._has_table("lexical_metadata"):
            return {}
        rows = self._connection.execute(
            "SELECT key, value FROM lexical_metadata ORDER BY key"
        ).fetchall()
        return {str(row["key"]): str(row["value"]) for row in rows}

    @property
    def connection(self) -> sqlite3.Connection:
        """Expose the read-only thread-local connection for bounded queries."""

        return self._connection

    @property
    def _connection(self) -> sqlite3.Connection:
        holder = getattr(self._local, "connection_holder", None)
        if holder is None:
            if self.read_only:
                connection = sqlite3.connect(
                    f"file:{self.path}?mode=ro",
                    uri=True,
                    check_same_thread=False,
                )
                connection.execute("PRAGMA query_only = ON")
            else:
                connection = sqlite3.connect(self.path, check_same_thread=False)
            connection.row_factory = sqlite3.Row
            holder = _ThreadConnection(connection)
            self._local.connection_holder = holder
            with self._lock:
                self._connections.append(connection)
        return holder.connection

    def _has_table(self, name: str) -> bool:
        if name not in self._table_cache:
            row = self._connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                (name,),
            ).fetchone()
            self._table_cache[name] = row is not None
        return self._table_cache[name]


def _entry_from_row(row: sqlite3.Row) -> LexicalEntry:
    return LexicalEntry(
        id=int(row["id"]),
        language=str(row["language"]),
        strongs_number=_optional(row["strongs_number"]),
        lemma=str(row["lemma"]),
        transliteration=_optional(row["transliteration"]),
        pronunciation=_optional(row["pronunciation"]),
        definition=str(row["definition"]),
        short_definition=_optional(row["short_definition"]),
        root=_optional(row["root"]),
        part_of_speech=_optional(row["part_of_speech"]),
        morphology=_optional(row["morphology"]),
        semantic_domain=_optional(row["semantic_domain"]),
        usage_notes=_optional(row["usage_notes"]),
        source=str(row["source"]),
        license=str(row["license"]),
        created_at=str(row["created_at"]),
        attribution=_optional(row["attribution"]),
    )


def _occurrence_from_row(row: sqlite3.Row) -> WordOccurrence:
    keys = set(row.keys())
    return WordOccurrence(
        book=str(row["book"]),
        chapter=int(row["chapter"]),
        verse=int(row["verse"]),
        position=int(row["word_position"]),
        language=str(row["language"]),
        surface_form=str(row["surface_form"]),
        lemma=str(row["lemma"]),
        strongs_number=_optional(row["strongs_number"]),
        morphology=_json_object(row["morphology_json"]),
        transliteration=_optional(row["transliteration"]),
        morphology_code=_optional(row["morphology_code"]),
        source=_optional(row["source"]),
        source_word_id=_optional(row["source_word_id"]),
        strongs_source=_optional(row["strongs_source"]) if "strongs_source" in keys else None,
        resolution_status=(
            _optional(row["resolution_status"]) if "resolution_status" in keys else None
        ),
        resolution_reason=(
            _optional(row["resolution_reason"]) if "resolution_reason" in keys else None
        ),
        source_lemma=_optional(row["source_lemma"]) if "source_lemma" in keys else None,
        dictionary_lemma=(
            _optional(row["dictionary_lemma"]) if "dictionary_lemma" in keys else None
        ),
        lemma_compatibility=(
            _optional(row["lemma_compatibility"])
            if "lemma_compatibility" in keys
            else None
        ),
    )


def _occurrence_from_word_form_row(row: sqlite3.Row) -> WordOccurrence:
    keys = set(row.keys())
    return WordOccurrence(
        book="",
        chapter=0,
        verse=0,
        position=0,
        language=str(row["language"]),
        surface_form=str(row["surface_form"]),
        lemma=str(row["lemma"]),
        strongs_number=_optional(row["strongs_number"]),
        morphology=_json_object(row["morphology_json"]),
        transliteration=_optional(row["transliteration"]),
        morphology_code=_optional(row["morphology_code"]),
        source=_optional(row["source"]),
        source_word_id=_optional(row["source_word_id"]),
        strongs_source=_optional(row["strongs_source"]) if "strongs_source" in keys else None,
        resolution_status=(
            _optional(row["resolution_status"]) if "resolution_status" in keys else None
        ),
        resolution_reason=(
            _optional(row["resolution_reason"]) if "resolution_reason" in keys else None
        ),
        source_lemma=_optional(row["source_lemma"]) if "source_lemma" in keys else None,
        dictionary_lemma=(
            _optional(row["dictionary_lemma"]) if "dictionary_lemma" in keys else None
        ),
        lemma_compatibility=(
            _optional(row["lemma_compatibility"])
            if "lemma_compatibility" in keys
            else None
        ),
    )


def _close_connection(connection: sqlite3.Connection) -> None:
    try:
        connection.close()
    except sqlite3.ProgrammingError:
        pass


class _ThreadConnection:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def __del__(self) -> None:
        _close_connection(self.connection)


def _optional(value: object) -> str | None:
    text = str(value or "").strip()
    return text or None


def _json_object(value: object) -> dict[str, object]:
    if not value:
        return {}
    try:
        parsed = json.loads(str(value))
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _normalize_form(value: str, *, language: str) -> str:
    return normalize_script_form(value, language=language)


def _normalize_transliteration(value: str) -> str:
    return normalize_lexical_transliteration(value)


def _normalize_strongs(value: str, language: str) -> str | None:
    raw = str(value or "").strip().upper()
    match = re.fullmatch(r"([HG])?\s*0*([0-9]+)[A-Z]?", raw)
    if not match:
        return None
    prefix, digits = match.groups()
    expected = "H" if language.strip().lower() in {"hebrew", "aramaic"} else "G"
    if prefix and prefix != expected:
        return None
    return f"{expected}{int(digits)}"


def _normalize_strongs_unfiltered(value: str) -> str | None:
    raw = str(value or "").strip().upper()
    match = re.fullmatch(r"([HG])?\s*0*([0-9]+)[A-Z]?", raw)
    if not match:
        return None
    prefix, digits = match.groups()
    if not prefix:
        return None
    return f"{prefix}{int(digits)}"
