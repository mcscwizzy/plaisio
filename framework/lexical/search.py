"""Deterministic lexical search, entry detail, and concordance queries.

The lexical database is the only source for search results and concordance
rows.  This module never asks a model for definitions and never infers an
original-language identity from an English word or from position alone.
"""

from __future__ import annotations

import json
import re
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Mapping

from framework.canonical_library.lexicon_normalization import (
    normalize_lemma_identity,
    normalize_script_form,
    normalize_transliteration as normalize_lexical_transliteration,
    transliteration_aliases,
)

from .depth import (
    contextual_sense_payload,
    entry_depth_payload,
    has_expanded_depth,
    morphology_payload,
)
from .renderings import load_rendering_index, renderings_for_token
from .repository import LexicalRepository

SUPPORTED_LANGUAGES = ("hebrew", "aramaic", "greek")
LANGUAGE_FILTERS = ("all",) + SUPPORTED_LANGUAGES
LANGUAGE_LABELS = {"hebrew": "Hebrew", "aramaic": "Aramaic", "greek": "Greek"}
_TESTAMENT_BOOKS = {
    "old": (
        "Genesis",
        "Exodus",
        "Leviticus",
        "Numbers",
        "Deuteronomy",
        "Joshua",
        "Judges",
        "Ruth",
        "1 Samuel",
        "2 Samuel",
        "1 Kings",
        "2 Kings",
        "1 Chronicles",
        "2 Chronicles",
        "Ezra",
        "Nehemiah",
        "Esther",
        "Job",
        "Psalms",
        "Proverbs",
        "Ecclesiastes",
        "Song of Songs",
        "Isaiah",
        "Jeremiah",
        "Lamentations",
        "Ezekiel",
        "Daniel",
        "Hosea",
        "Joel",
        "Amos",
        "Obadiah",
        "Jonah",
        "Micah",
        "Nahum",
        "Habakkuk",
        "Zephaniah",
        "Haggai",
        "Zechariah",
        "Malachi",
    ),
    "new": (
        "Matthew",
        "Mark",
        "Luke",
        "John",
        "Acts",
        "Romans",
        "1 Corinthians",
        "2 Corinthians",
        "Galatians",
        "Ephesians",
        "Philippians",
        "Colossians",
        "1 Thessalonians",
        "2 Thessalonians",
        "1 Timothy",
        "2 Timothy",
        "Titus",
        "Philemon",
        "Hebrews",
        "James",
        "1 Peter",
        "2 Peter",
        "1 John",
        "2 John",
        "3 John",
        "Jude",
        "Revelation",
    ),
}
CANONICAL_BOOKS = _TESTAMENT_BOOKS["old"] + _TESTAMENT_BOOKS["new"]
_BOOK_RANK = {book: index for index, book in enumerate(CANONICAL_BOOKS)}
_BOOK_LOOKUP = {book.casefold(): book for book in CANONICAL_BOOKS}
_BOOK_LOOKUP.update(
    {
        "psalm": "Psalms",
        "song of solomon": "Song of Songs",
        "canticles": "Song of Songs",
        "revelation of john": "Revelation",
    }
)
_STRONGS_INPUT = re.compile(r"^\s*([HG])?\s*0*([0-9]{1,5})[A-Za-z]?\s*$", re.IGNORECASE)
_MAX_QUERY_LENGTH = 120
_MAX_PAGE_SIZE = 50
_MAX_PAGE = 10000
_MAX_WORD_FORMS = 50
_MAX_VERSE_TOKENS = 200
_MAX_CHAPTER = 200
_MAX_VERSE = 200
_MAX_DEFINITION_CHARS = 1200
_MAX_SHORT_DEFINITION_CHARS = 400


class LexicalSearchError(ValueError):
    """Raised for an invalid lexical search request."""

    def __init__(self, message: str, *, code: str = "invalid_search", status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


class LexicalUnavailableError(RuntimeError):
    """Raised when the lexical SQLite database is not available."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.code = "lexical_unavailable"
        self.status_code = 503


class LexicalSearchService:
    """Query the canonical lexical database with bounded, indexed lookups."""

    def __init__(
        self,
        repository: LexicalRepository,
        *,
        ckl_word_study_provider: Any = None,
    ) -> None:
        self.repository = repository
        self._ckl_word_study_provider = ckl_word_study_provider
        self._sources_by_name: dict[str, dict[str, Any]] | None = None

    def close(self) -> None:
        self.repository.close()

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------
    def search(
        self,
        query: str,
        *,
        language: str = "all",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        normalized_language = _validate_language_filter(language)
        current_page, current_page_size = _validate_pagination(page, page_size)
        text = str(query or "").strip()
        if not text:
            raise LexicalSearchError(
                "Enter a Strong's number, lemma, transliteration, or attested word form.",
                code="empty_query",
            )
        if len(text) > _MAX_QUERY_LENGTH:
            raise LexicalSearchError(
                f"Search text must be {_MAX_QUERY_LENGTH} characters or fewer.",
                code="query_too_long",
            )
        self._ensure_available()

        strongs_match = _STRONGS_INPUT.fullmatch(text)
        if strongs_match:
            return self._search_strongs(
                text,
                strongs_match,
                normalized_language,
                page=current_page,
                page_size=current_page_size,
            )

        rows, matched_on, matched_forms = self._search_by_text(
            text,
            normalized_language,
        )
        return self._paged_result(
            rows,
            matched_on=matched_on,
            matched_forms=matched_forms,
            query=text,
            language=normalized_language,
            page=current_page,
            page_size=current_page_size,
        )

    def _search_strongs(
        self,
        text: str,
        match: re.Match[str],
        language: str,
        *,
        page: int,
        page_size: int,
    ) -> dict[str, Any]:
        prefix, digits = match.groups()
        prefix = prefix.upper() if prefix else ""
        if not prefix:
            if language == "all":
                raise LexicalSearchError(
                    "A numeric-only Strong's query is ambiguous without a language filter. "
                    "Add H or G, or choose Hebrew, Aramaic, or Greek.",
                    code="ambiguous_strongs_prefix",
                )
            prefix = "G" if language == "greek" else "H"
        expected_prefix = "G" if language == "greek" else "H"
        if language != "all" and prefix != expected_prefix:
            raise LexicalSearchError(
                f"Strong's identifier {prefix}{int(digits)} does not match the {language} language filter.",
                code="language_mismatch",
            )
        strongs_number = f"{prefix}{int(digits)}"
        if language == "all":
            languages: tuple[str, ...] = (
                ("greek",) if prefix == "G" else ("hebrew", "aramaic")
            )
        else:
            languages = (language,)
        rows: list[dict[str, Any]] = []
        for current_language in languages:
            for entry in self._fetch_entry_rows(
                "WHERE e.language = ? AND e.strongs_number = ?",
                (current_language, strongs_number),
            ):
                rows.append(entry)
        rows = _dedupe_and_sort_entries(rows)
        return self._paged_result(
            rows,
            matched_on="strongs",
            matched_forms={},
            query=text,
            language=language,
            page=page,
            page_size=page_size,
            normalized_strongs=strongs_number,
        )

    def _search_by_text(
        self,
        text: str,
        language: str,
    ) -> tuple[list[dict[str, Any]], str, dict[int, list[str]]]:
        languages = SUPPORTED_LANGUAGES if language == "all" else (language,)
        matches: dict[int, tuple[dict[str, Any], str]] = {}
        for current_language in languages:
            search_lemma = _safe_normalize_script_form(text, current_language)
            exact_identity = _safe_normalize_lemma_identity(text, current_language)
            aliases = tuple(
                alias
                for alias in transliteration_aliases(text, language=current_language)
                if alias
            )
            clauses: list[str] = []
            parameters: list[Any] = [current_language]
            if search_lemma:
                clauses.append("(e.normalized_lemma = ? OR e.normalized_lemma_exact = ?)")
                parameters.extend([search_lemma, search_lemma])
            if exact_identity and exact_identity != search_lemma:
                clauses.append("e.normalized_lemma_exact = ?")
                parameters.append(exact_identity)
            if aliases:
                placeholders = ",".join("?" for _ in aliases)
                clauses.append(f"e.normalized_transliteration IN ({placeholders})")
                parameters.extend(aliases)
            if not clauses:
                continue
            rows = self._fetch_entry_rows(
                f"WHERE e.language = ? AND ({' OR '.join(clauses)})",
                tuple(parameters),
            )
            for entry in rows:
                matched_on = (
                    "lemma"
                    if search_lemma and entry["normalized_lemma"] == search_lemma
                    else "lemma_exact"
                    if exact_identity and entry["normalized_lemma_exact"] == exact_identity
                    else "transliteration"
                )
                previous = matches.get(entry["id"])
                if previous is None or _match_rank(matched_on) < _match_rank(previous[1]):
                    matches[entry["id"]] = (entry, matched_on)
        if matches:
            rows = _dedupe_and_sort_entries([entry for entry, _ in matches.values()])
            primary_matches = {matched_on for _, matched_on in matches.values()}
            matched_on = (
                "lemma"
                if primary_matches & {"lemma", "lemma_exact"}
                else "transliteration"
            )
            return rows, matched_on, {}

        rows, matched_forms = self._search_word_forms(text, languages)
        return rows, ("word_form" if rows else "none"), matched_forms

    def _search_word_forms(
        self,
        text: str,
        languages: Iterable[str],
    ) -> tuple[list[dict[str, Any]], dict[int, list[str]]]:
        entry_ids: list[int] = []
        matched_forms: dict[int, list[str]] = {}
        for current_language in languages:
            normalized_form = _safe_normalize_script_form(text, current_language)
            aliases = tuple(
                alias
                for alias in transliteration_aliases(text, language=current_language)
                if alias
            )
            clauses: list[str] = []
            parameters: list[Any] = [current_language]
            if normalized_form:
                clauses.append("normalized_form = ?")
                parameters.append(normalized_form)
            if aliases:
                placeholders = ",".join("?" for _ in aliases)
                clauses.append(f"normalized_transliteration IN ({placeholders})")
                parameters.extend(aliases)
            if not clauses:
                continue
            rows = self.repository.connection.execute(
                f"""
                SELECT lexicon_entry_id, surface_form
                FROM word_forms
                WHERE language = ?
                  AND lexicon_entry_id IS NOT NULL
                  AND resolution_status = 'resolved'
                  AND ({' OR '.join(clauses)})
                ORDER BY lexicon_entry_id, surface_form
                LIMIT 1000
                """,
                tuple(parameters),
            ).fetchall()
            for row in rows:
                entry_id = int(row["lexicon_entry_id"])
                if entry_id not in matched_forms:
                    matched_forms[entry_id] = []
                    entry_ids.append(entry_id)
                surface = str(row["surface_form"])
                if len(matched_forms[entry_id]) < 5 and surface not in matched_forms[entry_id]:
                    matched_forms[entry_id].append(surface)
        if not entry_ids:
            return [], {}
        placeholders = ",".join("?" for _ in entry_ids[:200])
        rows = self._fetch_entry_rows(
            f"WHERE e.id IN ({placeholders})",
            tuple(entry_ids[:200]),
        )
        return _dedupe_and_sort_entries(rows), matched_forms

    def _paged_result(
        self,
        rows: list[dict[str, Any]],
        *,
        matched_on: str,
        matched_forms: Mapping[int, list[str]],
        query: str,
        language: str,
        page: int,
        page_size: int,
        normalized_strongs: str | None = None,
    ) -> dict[str, Any]:
        total = len(rows)
        total_pages = max(1, (total + page_size - 1) // page_size) if total else 0
        start = (page - 1) * page_size
        selected = rows[start : start + page_size]
        results: list[dict[str, Any]] = []
        for entry in selected:
            result = self._public_entry(
                entry,
                matched_on=matched_on,
                matched_forms=matched_forms.get(entry["id"], []),
                include_definition=True,
            )
            result["expanded_depth_available"] = has_expanded_depth(
                self.repository.connection,
                str(entry.get("language") or ""),
                entry.get("strongs_number"),
            )
            results.append(result)
        return {
            "query": query,
            "language": language,
            "matched_on": matched_on,
            "normalized_strongs": normalized_strongs,
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": total_pages,
            "has_previous": page > 1 and total > 0,
            "has_next": page < total_pages,
            "results": results,
        }

    # ------------------------------------------------------------------
    # Entry detail
    # ------------------------------------------------------------------
    def entry_detail(
        self,
        *,
        entry_id: int | None = None,
        language: str | None = None,
        strongs: str | None = None,
        book: str | None = None,
        chapter: int | None = None,
        verse: int | None = None,
    ) -> dict[str, Any]:
        self._ensure_available()
        reference_book: str | None = None
        reference_chapter: int | None = None
        reference_verse: int | None = None
        if any(value is not None for value in (book, chapter, verse)):
            if not str(book or "").strip() or chapter is None or verse is None:
                raise LexicalSearchError(
                    "Book, chapter, and verse are required together for a contextual sense lookup.",
                    code="invalid_reference",
                )
            reference_book = _normalize_book(str(book))
            try:
                reference_chapter = int(chapter)
                reference_verse = int(verse)
            except (TypeError, ValueError) as exc:
                raise LexicalSearchError(
                    "Chapter and verse must be integers.", code="invalid_reference"
                ) from exc
            if (
                reference_chapter < 1
                or reference_chapter > _MAX_CHAPTER
                or reference_verse < 1
                or reference_verse > _MAX_VERSE
            ):
                raise LexicalSearchError(
                    "Chapter and verse are outside the supported reference range.",
                    code="invalid_reference",
                )
        if entry_id is not None:
            try:
                parsed_entry_id = int(entry_id)
            except (TypeError, ValueError) as exc:
                raise LexicalSearchError("Entry ID must be an integer.", code="invalid_entry_id") from exc
            rows = self._fetch_entry_rows("WHERE e.id = ?", (parsed_entry_id,))
            if not rows:
                raise LexicalSearchError("Lexical entry was not found.", code="entry_not_found", status_code=404)
            entry = rows[0]
        else:
            normalized_language = _validate_language(language)
            if not strongs or not str(strongs).strip():
                raise LexicalSearchError("A Strong's number is required.", code="missing_strongs")
            strongs_number = _normalize_entry_strongs(strongs, normalized_language)
            rows = self._fetch_entry_rows(
                "WHERE e.language = ? AND e.strongs_number = ?",
                (normalized_language, strongs_number),
            )
            if not rows:
                raise LexicalSearchError(
                    f"No lexical entry was found for {normalized_language} {strongs_number}.",
                    code="entry_not_found",
                    status_code=404,
                )
            entry = _dedupe_and_sort_entries(rows)[0]

        entry_language = str(entry["language"])
        occurrence_total = self._count_entry_occurrences(entry)
        forms, forms_total = self._attested_forms(entry)
        homographs = self._alternative_entries(
            entry,
            column="normalized_lemma",
            exclude="normalized_lemma",
        )
        exact_alternatives = self._alternative_entries(
            entry,
            column="normalized_lemma_exact",
            exclude="normalized_lemma",
        )
        classifications = self._mapping_classifications(entry)
        source = self._source_for_name(str(entry["source"]))
        missing_fields = [
            field
            for field in ("part_of_speech", "root", "morphology", "semantic_domain", "pronunciation", "usage_notes")
            if not str(entry.get(field) or "").strip()
        ]
        if not str(entry.get("definition") or "").strip() and not str(entry.get("short_definition") or "").strip():
            missing_fields.append("definition")
        ckl_links = self._ckl_links(entry)
        depth_payload = entry_depth_payload(
            self.repository.connection,
            entry_language,
            entry.get("strongs_number"),
            book=reference_book,
            chapter=reference_chapter,
            verse=reference_verse,
        )
        entry_morphology_explanation = (
            morphology_payload(
                self.repository.connection,
                entry_language,
                entry.get("morphology"),
            )
            if str(entry.get("morphology") or "").strip()
            else None
        )
        return {
            "entry": self._public_entry(
                entry,
                matched_on="entry",
                include_definition=True,
                occurrence_count=occurrence_total,
            ),
            "primary_identity": {
                "entry_id": entry["id"],
                "language": entry_language,
                "language_label": LANGUAGE_LABELS.get(entry_language, entry_language.title()),
                "strongs_number": entry["strongs_number"],
                "lemma": entry["lemma"],
                "transliteration": entry["transliteration"] or None,
                "dictionary_lemma": entry["lemma"],
            },
            "definitions": {
                "short_definition": entry.get("short_definition") or None,
                "definition": entry.get("definition") or None,
                "usage_notes": entry.get("usage_notes") or None,
                "source_provided": bool(
                    str(entry.get("short_definition") or "").strip()
                    or str(entry.get("definition") or "").strip()
                ),
            },
            "grammatical_information": {
                "part_of_speech": entry.get("part_of_speech") or None,
                "entry_morphology": entry.get("morphology") or None,
                "entry_morphology_explanation": entry_morphology_explanation,
                "note": (
                    "Grammar shown here is the source entry-level data. "
                    "Token-specific morphology is shown with each occurrence and word form."
                ),
            },
            "expanded_depth": depth_payload,
            "attested_word_forms": {
                "items": forms,
                "total": forms_total,
                "truncated": forms_total > len(forms),
                "limit": _MAX_WORD_FORMS,
            },
            "concordance": {
                "total": occurrence_total,
                "language": entry_language,
                "strongs_number": entry["strongs_number"],
                "endpoint": (
                    f"/api/lexicon/concordance?language={entry_language}"
                    f"&strongs={entry['strongs_number']}"
                ),
            },
            "alternative_entries": {
                "homographs": homographs,
                "same_lemma_different_pointing": exact_alternatives,
                "note": (
                    "Alternative entries share a normalized or exact lemma but keep a "
                    "different lexical identity. They are never shown as the primary entry."
                ),
            },
            "source_gaps": {
                "missing_entry_fields": missing_fields,
                "note": (
                    "Fields listed here are not provided by the source data for this entry."
                    if missing_fields
                    else "All core source fields available for this entry are present."
                ),
            },
            "source_dictionary_lemma": {
                "dictionary_lemma": entry["lemma"],
                "source_lemmas": sorted(
                    {
                        str(row["source_lemma"])
                        for row in classifications
                        if str(row.get("source_lemma") or "").strip()
                    }
                ),
                "note": (
                    "The dictionary lemma is the lexicon headword. Token source lemmas "
                    "come from the original-language text source and can differ."
                ),
            },
            "mapping_classifications": classifications,
            "provenance": {
                "source": entry["source"],
                "license": entry["license"],
                "license_url": source.get("license_url"),
                "attribution": source.get("attribution") or entry.get("attribution"),
                "revision": source.get("revision"),
                "source_url": source.get("source_url"),
                "redistribution_status": source.get("redistribution_status"),
            },
            "ckl_word_studies": ckl_links,
            "cautions": [
                "Source definitions give a lexical range, not the meaning of every occurrence.",
                "Curated CKL research is separate from dictionary data and is linked only when an explicit reviewed relationship exists.",
            ],
        }

    # ------------------------------------------------------------------
    # Concordance
    # ------------------------------------------------------------------
    def concordance(
        self,
        *,
        language: str,
        strongs: str,
        page: int = 1,
        page_size: int = 25,
        testament: str = "all",
        book: str | None = None,
    ) -> dict[str, Any]:
        self._ensure_available()
        normalized_language = _validate_language(language)
        current_page, current_page_size = _validate_pagination(page, page_size)
        normalized_testament = str(testament or "all").strip().lower()
        if normalized_testament not in {"all", "old", "new"}:
            raise LexicalSearchError(
                "Testament filter must be all, old, or new.", code="invalid_testament"
            )
        strongs_number = _normalize_entry_strongs(strongs, normalized_language)
        entries = self._fetch_entry_rows(
            "WHERE e.language = ? AND e.strongs_number = ?",
            (normalized_language, strongs_number),
        )
        if not entries:
            raise LexicalSearchError(
                f"No lexical entry was found for {normalized_language} {strongs_number}.",
                code="entry_not_found",
                status_code=404,
            )
        entry = _dedupe_and_sort_entries(entries)[0]
        normalized_book: str | None = None
        if book is not None and str(book).strip():
            normalized_book = _normalize_book(str(book))
            if normalized_testament != "all":
                allowed = set(_TESTAMENT_BOOKS[normalized_testament])
                if normalized_book not in allowed:
                    raise LexicalSearchError(
                        f"{normalized_book} is not in the selected testament.",
                        code="book_testament_mismatch",
                    )

        clauses = ["(vw.lexicon_entry_id = ? OR (vw.strongs_number = ? AND vw.language = ?))"]
        parameters: list[Any] = [entry["id"], strongs_number, normalized_language]
        book_filter: tuple[str, ...] | None = None
        if normalized_book:
            clauses.append("vw.book = ?")
            parameters.append(normalized_book)
        elif normalized_testament != "all":
            book_filter = _TESTAMENT_BOOKS[normalized_testament]
            placeholders = ",".join("?" for _ in book_filter)
            clauses.append(f"vw.book IN ({placeholders})")
            parameters.extend(book_filter)
        predicate = " AND ".join(clauses)
        total = int(
            self.repository.connection.execute(
                f"SELECT COUNT(*) FROM verse_words AS vw WHERE {predicate}",
                tuple(parameters),
            ).fetchone()[0]
        )
        order_case = " ".join(
            f"WHEN '{book_name.replace(chr(39), chr(39) * 2)}' THEN {index}"
            for index, book_name in enumerate(CANONICAL_BOOKS)
        )
        offset = (current_page - 1) * current_page_size
        rows = self.repository.connection.execute(
            f"""
            SELECT vw.*
            FROM verse_words AS vw
            WHERE {predicate}
            ORDER BY CASE vw.book {order_case} ELSE 999 END,
                     vw.chapter, vw.verse, vw.word_position, vw.language, vw.source_word_id
            LIMIT ? OFFSET ?
            """,
            (*parameters, current_page_size, offset),
        ).fetchall()
        mapping_cache: dict[tuple[str, int, int], dict[str, Any]] = {}
        morphology_cache: dict[tuple[str, str], dict[str, Any]] = {}
        occurrences: list[dict[str, Any]] = []
        for row in rows:
            token_key = (str(row["book"]), int(row["chapter"]), int(row["verse"]))
            navigation = mapping_cache.get(token_key)
            if navigation is None:
                navigation = self._token_navigation(*token_key)
                mapping_cache[token_key] = navigation
            occurrence = _occurrence_payload(row)
            occurrence["navigation"] = navigation
            morphology_key = (
                str(occurrence.get("language") or ""),
                str(occurrence.get("morphology_code") or ""),
            )
            explanation = morphology_cache.get(morphology_key)
            if explanation is None:
                explanation = morphology_payload(
                    self.repository.connection,
                    occurrence.get("language"),
                    occurrence.get("morphology_code"),
                )
                morphology_cache[morphology_key] = explanation
            occurrence["morphology_explanation"] = explanation
            occurrences.append(occurrence)
        total_pages = max(1, (total + current_page_size - 1) // current_page_size) if total else 0
        return {
            "language": normalized_language,
            "language_label": LANGUAGE_LABELS.get(normalized_language, normalized_language.title()),
            "strongs_number": strongs_number,
            "entry_id": entry["id"],
            "lemma": entry["lemma"],
            "transliteration": entry.get("transliteration") or None,
            "testament": normalized_testament,
            "book": normalized_book,
            "page": current_page,
            "page_size": current_page_size,
            "total": total,
            "total_pages": total_pages,
            "has_previous": current_page > 1 and total > 0,
            "has_next": current_page < total_pages,
            "occurrences": occurrences,
        }

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # Verse token payload for translation-independent alignment (LX4)
    # ------------------------------------------------------------------
    def verse_tokens(
        self,
        book: str,
        chapter: object,
        verse: object,
        *,
        token_limit: int = _MAX_VERSE_TOKENS,
    ) -> dict[str, Any]:
        """Return bounded original-language token metadata for one verse.

        The endpoint accepts only a Scripture reference.  It never accepts or
        returns translation text, selected English words, or private imported
        translation content.  English references are resolved through the
        verified LX2 ``verse_map``; merged or split mappings are reported
        explicitly instead of being forced into one verse.
        """

        self._ensure_available()
        canonical_book = _normalize_book(book)
        try:
            chapter_number = int(chapter)
            verse_number = int(verse)
        except (TypeError, ValueError) as exc:
            raise LexicalSearchError(
                "Chapter and verse must be integers.", code="invalid_reference"
            ) from exc
        if (
            chapter_number < 1
            or chapter_number > _MAX_CHAPTER
            or verse_number < 1
            or verse_number > _MAX_VERSE
        ):
            raise LexicalSearchError(
                "Chapter and verse are outside the supported reference range.",
                code="invalid_reference",
            )
        limit = max(1, min(int(token_limit or _MAX_VERSE_TOKENS), _MAX_VERSE_TOKENS))
        requested_reference = f"{canonical_book} {chapter_number}:{verse_number}"
        rows = self.repository.resolve_english_verse(canonical_book, chapter_number, verse_number)

        mappings: list[dict[str, Any]] = []
        token_references: list[tuple[int, int]] = []
        seen_token_refs: set[tuple[int, int]] = set()
        relationships: set[str] = set()
        mapping_types: set[str] = set()
        reasons: list[str] = []
        for row in rows:
            relationship = str(row.get("relationship") or "").strip()
            mapping_type = str(row.get("mapping_type") or "").strip()
            reason = str(row.get("reason") or "").strip()
            if relationship:
                relationships.add(relationship)
            if mapping_type:
                mapping_types.add(mapping_type)
            token_chapter = row.get("token_chapter")
            token_verse = row.get("token_verse")
            if token_chapter in (None, "") or token_verse in (None, ""):
                continue
            token_chapter_int = int(token_chapter)
            token_verse_int = int(token_verse)
            token_reference = f"{canonical_book} {token_chapter_int}:{token_verse_int}"
            mappings.append(
                {
                    "token_reference": token_reference,
                    "token_book": canonical_book,
                    "token_chapter": token_chapter_int,
                    "token_verse": token_verse_int,
                    "token_part": row.get("token_part") or None,
                    "english_reference": requested_reference,
                    "english_part": row.get("english_part") or None,
                    "relationship": relationship or None,
                    "mapping_type": mapping_type or None,
                    "mapping_origin": row.get("mapping_origin") or None,
                    "source": row.get("source") or None,
                    "reason": reason or None,
                }
            )
            if relationship not in {"no_equivalent", "token_only", "ambiguous", "unverified"} and (
                token_chapter_int,
                token_verse_int,
            ) not in seen_token_refs:
                seen_token_refs.add((token_chapter_int, token_verse_int))
                token_references.append((token_chapter_int, token_verse_int))
            if reason:
                reasons.append(reason)

        status = "mapped"
        notices: list[str] = []
        if not rows:
            status = "unmapped"
            notices.append(
                f"No verified original-language versification mapping exists for {requested_reference}."
            )
        elif "no_equivalent" in relationships or "none" in mapping_types:
            edition_gap = any(reason.startswith("edition_gap") for reason in reasons)
            status = "edition_gap" if edition_gap else "no_equivalent"
            token_references = []
            reason_text = f": {'; '.join(sorted(set(reasons)))}." if reasons else "."
            notices.append(
                f"{requested_reference} has no equivalent original-language verse"
                + reason_text
                + " No tokens were supplied; alignment is unavailable for this reference."
            )
        elif relationships & {"ambiguous", "unverified"}:
            status = "ambiguous"
            token_references = []
            notices.append(
                f"{requested_reference} has an explicit ambiguous versification mapping. "
                "Choose an original-language reference manually; tokens are not guessed."
            )
        elif not token_references:
            status = "unmapped"
            notices.append(
                f"No original-language token verse is available for {requested_reference}."
            )
        else:
            references_text = ", ".join(
                f"{canonical_book} {token_chapter}:{token_verse}"
                for token_chapter, token_verse in token_references
            )
            has_partial = any(
                str(row.get("token_part") or "").strip()
                or str(row.get("english_part") or "").strip()
                or str(row.get("relationship") or "") == "partial"
                for row in rows
            )
            if len(token_references) > 1:
                status = "merged" if "merged" in relationships else "split"
                notices.append(
                    f"{requested_reference} maps to more than one original-language verse "
                    f"({references_text}). Tokens from each mapped verse are listed with their "
                    "own reference; this is an edition versification difference."
                )
            elif "merged" in relationships:
                status = "merged"
                notices.append(
                    f"{requested_reference} is merged into {references_text} in the "
                    "original-language versification."
                )
            elif has_partial:
                status = "partial"
                notices.append(
                    f"{requested_reference} has a partial versification mapping to "
                    f"{references_text}."
                )

        can_align = status in {"mapped", "merged", "split", "partial"} and bool(token_references)
        coverage_gaps: list[dict[str, Any]] = []
        if token_references:
            for token_chapter, token_verse in token_references:
                coverage_gaps.extend(
                    self.repository.lookup_coverage_gaps(
                        book=canonical_book,
                        chapter=token_chapter,
                        verse=token_verse,
                    )
                )
            if coverage_gaps and status not in {"no_equivalent", "edition_gap"}:
                status = "edition_gap"
                can_align = bool(
                    self.repository.count_passage_words(
                        canonical_book,
                        token_references[0][0],
                        token_references[0][1],
                        token_references[0][1],
                    )
                )
                notices.append(
                    f"{requested_reference} has a source edition coverage gap: "
                    + "; ".join(sorted({str(gap.get("reason") or "edition gap") for gap in coverage_gaps}))
                    + ". Any returned tokens are not a complete verse."
                )

        token_payloads: list[dict[str, Any]] = []
        truncated = False
        renderings_index: dict[str, dict[str, Any]] | None = None
        if token_references and (
            status != "edition_gap" or (status == "edition_gap" and can_align)
        ):
            renderings_index = load_rendering_index()
            source_rows: list[dict[str, Any]] = []
            entry_cache: dict[int, dict[str, Any] | None] = {}
            morphology_cache: dict[tuple[str, str], dict[str, Any]] = {}
            contextual_cache: dict[tuple[str, str, int, int], dict[str, Any]] = {}
            depth_available_cache: dict[tuple[str, str], bool] = {}
            for token_chapter, token_verse in token_references:
                source_rows.extend(
                    self.repository.connection.execute(
                        """
                        SELECT *
                        FROM verse_words
                        WHERE book = ? AND chapter = ? AND verse = ?
                        ORDER BY word_position, language, source_word_id
                        """,
                        (canonical_book, token_chapter, token_verse),
                    ).fetchall()
                )
            for base_row in source_rows:
                if len(token_payloads) >= limit:
                    truncated = True
                    break
                row = dict(base_row)
                entry_id = row.get("lexicon_entry_id")
                entry: dict[str, Any] | None = None
                if entry_id is not None:
                    entry_key = int(entry_id)
                    if entry_key not in entry_cache:
                        entry_cache[entry_key] = self._verse_entry(
                            "WHERE e.id = ?", (entry_key,)
                        )
                    entry = entry_cache[entry_key]
                if entry is None and row.get("strongs_number"):
                    entry = self._verse_entry(
                        "WHERE e.strongs_number = ? AND e.language = ? ORDER BY e.id LIMIT 1",
                        (row.get("strongs_number"), row.get("language")),
                    )
                    if entry is None:
                        entry = self._verse_entry(
                            "WHERE e.strongs_number = ? ORDER BY e.id LIMIT 1",
                            (row.get("strongs_number"),),
                        )
                strongs = str(row.get("strongs_number") or "")
                rendering_record = renderings_for_token(strongs, index=renderings_index)
                token_chapter_int = int(row["chapter"])
                token_verse_int = int(row["verse"])
                token_reference = f"{canonical_book} {token_chapter_int}:{token_verse_int}"
                language = str(row.get("language") or "")
                morphology_code = str(row.get("morphology_code") or "").strip()
                morphology_key = (language, morphology_code)
                morphology_explanation = morphology_cache.get(morphology_key)
                if morphology_explanation is None:
                    morphology_explanation = morphology_payload(
                        self.repository.connection, language, morphology_code
                    )
                    morphology_cache[morphology_key] = morphology_explanation
                context_key = (language, strongs, token_chapter_int, token_verse_int)
                contextual_sense = contextual_cache.get(context_key)
                if contextual_sense is None:
                    contextual_sense = contextual_sense_payload(
                        self.repository.connection,
                        language,
                        strongs or None,
                        canonical_book,
                        token_chapter_int,
                        token_verse_int,
                        limit=4,
                        definition_limit=1200,
                    )
                    contextual_cache[context_key] = contextual_sense
                depth_key = (language, strongs)
                expanded_depth_available = depth_available_cache.get(depth_key)
                if expanded_depth_available is None:
                    expanded_depth_available = has_expanded_depth(
                        self.repository.connection, language, strongs or None
                    )
                    depth_available_cache[depth_key] = expanded_depth_available
                source_name = str(row.get("source") or (entry or {}).get("source") or "")
                source_meta = self._source_for_name(source_name)
                entry_payload = None
                if entry:
                    entry_source = self._source_for_name(str(entry.get("source") or ""))
                    entry_payload = {
                        "id": entry.get("id"),
                        "language": entry.get("language"),
                        "strongs_number": entry.get("strongs_number") or None,
                        "lemma": entry.get("lemma"),
                        "transliteration": entry.get("transliteration") or None,
                        "part_of_speech": entry.get("part_of_speech") or None,
                        "short_definition": entry.get("short_definition") or None,
                        "source": entry.get("source"),
                        "license": entry.get("license"),
                        "attribution": entry_source.get("attribution") or entry.get("attribution"),
                        "entry_endpoint": f"/api/lexicon/entries/{entry.get('id')}",
                    }
                token_payloads.append(
                    {
                        "position": int(row.get("word_position") or 0),
                        "token_reference": token_reference,
                        "token_book": canonical_book,
                        "token_chapter": token_chapter_int,
                        "token_verse": token_verse_int,
                        "language": language,
                        "language_label": LANGUAGE_LABELS.get(language, language.title()),
                        "orientation": "rtl" if language in {"hebrew", "aramaic"} else "ltr",
                        "surface_form": row.get("surface_form") or "",
                        "lemma": row.get("lemma") or "",
                        "transliteration": row.get("transliteration") or None,
                        "strongs_number": strongs or None,
                        "morphology_code": row.get("morphology_code") or None,
                        "morphology": _json_object(row.get("morphology_json")),
                        "morphology_explanation": morphology_explanation,
                        "contextual_sense": contextual_sense,
                        "expanded_depth_available": expanded_depth_available,
                        "resolution_status": row.get("resolution_status") or None,
                        "resolution_reason": row.get("resolution_reason") or None,
                        "source": source_name or None,
                        "strongs_source": row.get("strongs_source") or None,
                        "lemma_compatibility": row.get("lemma_compatibility") or None,
                        "part_of_speech": (entry or {}).get("part_of_speech") or None,
                        "short_definition": _clip(
                            (entry or {}).get("short_definition")
                            or (entry or {}).get("definition")
                            or "",
                            _MAX_SHORT_DEFINITION_CHARS,
                        )
                        or None,
                        "definition": _clip(
                            (entry or {}).get("definition") or "",
                            _MAX_DEFINITION_CHARS,
                        )
                        or None,
                        "renderings": rendering_record["renderings"],
                        "renderings_source": rendering_record["source"],
                        "unrepresented_in_english": rendering_record["unrepresented_in_english"],
                        "lexical_entry": entry_payload,
                        "source_license": source_meta.get("license") or (entry or {}).get("license"),
                        "source_attribution": source_meta.get("attribution")
                        or (entry or {}).get("attribution"),
                    }
                )

        token_reference_labels = [
            {
                "reference": f"{canonical_book} {token_chapter}:{token_verse}",
                "book": canonical_book,
                "chapter": token_chapter,
                "verse": token_verse,
            }
            for token_chapter, token_verse in token_references
        ]
        sources: list[dict[str, Any]] = []
        seen_sources: set[str] = set()
        for token in token_payloads:
            contextual_items = (token.get("contextual_sense") or {}).get("items") or []
            morphology_source = (token.get("morphology_explanation") or {}).get("source")
            source_names: list[Any] = [
                token.get("source"),
                (token.get("lexical_entry") or {}).get("source"),
                token.get("renderings_source"),
                morphology_source,
            ]
            source_names.extend(
                item.get("source")
                for item in contextual_items
                if isinstance(item, Mapping)
            )
            for source_name in source_names:
                key = str(source_name or "").strip()
                if not key or key in seen_sources:
                    continue
                seen_sources.add(key)
                if key == "Open Scriptures Hebrew Lexicon" or key == "Open Scriptures Greek Lexicon":
                    source_meta = self._source_for_name(key)
                else:
                    source_meta = self._source_for_name(key)
                sources.append(
                    {
                        "source": key,
                        "license": source_meta.get("license") or None,
                        "license_url": source_meta.get("license_url") or None,
                        "revision": source_meta.get("revision") or None,
                        "attribution": source_meta.get("attribution") or None,
                    }
                )

        return {
            "reference": requested_reference,
            "requested_reference": requested_reference,
            "book": canonical_book,
            "chapter": chapter_number,
            "verse": verse_number,
            "token_reference": (
                token_reference_labels[0]["reference"] if len(token_reference_labels) == 1 else None
            ),
            "token_references": token_reference_labels,
            "versification": {
                "status": status,
                "can_align": can_align,
                "notice": " ".join(notices) if notices else None,
                "mappings": mappings,
                "coverage_gaps": coverage_gaps,
            },
            "tokens": token_payloads,
            "token_count": len(token_payloads),
            "bounded": {
                "max_tokens": limit,
                "truncated": truncated,
            },
            "alignment": {
                "mode": "translation_independent_client_side",
                "verified_edition_mappings": [],
                "imported_translation_versification_assumption": (
                    "Imported translations (manual XML or GitHub XML) have no verified "
                    "versification mapping. The client assumes their book order and verse "
                    "numbers map directly to the source token references and shows this "
                    "assumption explicitly. It is not a verified edition mapping."
                ),
                "note": (
                    "Original-language token metadata only. English matching runs in the "
                    "browser against the selected translation text. Candidate suggestions "
                    "come from verified source renderings, glosses, and morphology; they are "
                    "not verified per-translation token mappings."
                ),
                "contextual_sense_note": (
                    "Contextual senses are included only when an accepted scholarly source "
                    "cites the token reference for a numbered sense. They are never inferred "
                    "from English wording or alignment candidates."
                ),
                "morphology_note": (
                    "Plain-language morphology is derived from the deterministic morphology "
                    "decoder; source code expansions are shown when available."
                ),
            },
            "sources": sources,
        }

    def _verse_entry(
        self,
        where_clause: str,
        parameters: tuple[Any, ...],
    ) -> dict[str, Any] | None:
        rows = self.repository.connection.execute(
            f"""
            SELECT e.*, s.attribution AS source_attribution
            FROM lexical_entries AS e
            LEFT JOIN lexical_sources AS s ON s.source = e.source
            {where_clause}
            """,
            parameters,
        ).fetchall()
        if not rows:
            return None
        row = rows[0]
        payload = dict(row)
        if not payload.get("attribution"):
            payload["attribution"] = payload.get("source_attribution")
        return payload

    def _ensure_available(self) -> None:
        path = Path(getattr(self.repository, "path", ""))
        if not path.is_file():
            raise LexicalUnavailableError(
                "Lexical SQLite data is unavailable. The lexical database has not been built or packaged."
            )
        try:
            self.repository.connection.execute("SELECT 1 FROM lexical_entries LIMIT 1")
        except sqlite3.Error as exc:
            raise LexicalUnavailableError(f"Lexical SQLite data is unavailable: {exc}") from exc

    def _fetch_entry_rows(
        self,
        where_clause: str,
        parameters: tuple[Any, ...],
    ) -> list[dict[str, Any]]:
        rows = self.repository.connection.execute(
            f"SELECT e.* FROM lexical_entries AS e {where_clause}",
            parameters,
        ).fetchall()
        return [_entry_row_payload(row) for row in rows]

    def _source_for_name(self, name: str) -> dict[str, Any]:
        if self._sources_by_name is None:
            try:
                sources = self.repository.sources()
            except (sqlite3.Error, AttributeError):
                sources = []
            self._sources_by_name = {
                str(source.get("source") or ""): dict(source) for source in sources
            }
        return dict(self._sources_by_name.get(name, {}))

    def _public_entry(
        self,
        entry: Mapping[str, Any],
        *,
        matched_on: str,
        include_definition: bool = False,
        matched_forms: Iterable[str] = (),
        occurrence_count: int | None = None,
    ) -> dict[str, Any]:
        language = str(entry["language"])
        source = self._source_for_name(str(entry["source"]))
        payload: dict[str, Any] = {
            "id": entry["id"],
            "language": language,
            "language_label": LANGUAGE_LABELS.get(language, language.title()),
            "strongs_number": entry.get("strongs_number"),
            "lemma": entry["lemma"],
            "transliteration": entry.get("transliteration") or None,
            "part_of_speech": entry.get("part_of_speech") or None,
            "short_definition": entry.get("short_definition") or None,
            "occurrence_count": (
                self._count_entry_occurrences(entry)
                if occurrence_count is None
                else int(occurrence_count)
            ),
            "matched_on": matched_on,
            "source": entry["source"],
            "license": entry["license"],
            "attribution": source.get("attribution") or entry.get("attribution"),
            "license_url": source.get("license_url"),
            "revision": source.get("revision"),
            "entry_endpoint": f"/api/lexicon/entries/{entry['id']}",
        }
        if include_definition:
            payload["definition"] = entry.get("definition") or None
            payload["usage_notes"] = entry.get("usage_notes") or None
            payload["root"] = entry.get("root") or None
            payload["semantic_domain"] = entry.get("semantic_domain") or None
            payload["pronunciation"] = entry.get("pronunciation") or None
            payload["morphology"] = entry.get("morphology") or None
        forms = list(matched_forms)
        if forms:
            payload["matched_forms"] = forms
        return payload

    def _count_entry_occurrences(self, entry: Mapping[str, Any]) -> int:
        return int(
            self.repository.connection.execute(
                """
                SELECT COUNT(*) FROM verse_words
                WHERE lexicon_entry_id = ?
                   OR (strongs_number = ? AND language = ?)
                """,
                (entry["id"], entry.get("strongs_number"), entry["language"]),
            ).fetchone()[0]
        )

    def _attested_forms(
        self,
        entry: Mapping[str, Any],
    ) -> tuple[list[dict[str, Any]], int]:
        total = int(
            self.repository.connection.execute(
                """
                SELECT COUNT(DISTINCT surface_form)
                FROM word_forms
                WHERE (lexicon_entry_id = ? OR (strongs_number = ? AND language = ?))
                  AND resolution_status != 'source_gap'
                """,
                (entry["id"], entry.get("strongs_number"), entry["language"]),
            ).fetchone()[0]
        )
        rows = self.repository.connection.execute(
            """
            SELECT surface_form, MIN(transliteration) AS transliteration,
                   COUNT(*) AS form_rows,
                   MIN(morphology_code) AS morphology_code
            FROM word_forms
            WHERE (lexicon_entry_id = ? OR (strongs_number = ? AND language = ?))
              AND resolution_status != 'source_gap'
            GROUP BY surface_form
            ORDER BY surface_form
            LIMIT ?
            """,
            (entry["id"], entry.get("strongs_number"), entry["language"], _MAX_WORD_FORMS),
        ).fetchall()
        items = [
            {
                "surface_form": str(row["surface_form"]),
                "transliteration": row["transliteration"] or None,
                "morphology_code": row["morphology_code"] or None,
            }
            for row in rows
        ]
        return items, total

    def _alternative_entries(
        self,
        entry: Mapping[str, Any],
        *,
        column: str,
        exclude: str,
    ) -> list[dict[str, Any]]:
        value = str(entry.get(column) or "").strip()
        if not value:
            return []
        rows = self._fetch_entry_rows(
            f"WHERE e.language = ? AND e.{column} = ? AND e.id != ?",
            (entry["language"], value, entry["id"]),
        )
        output: list[dict[str, Any]] = []
        for row in _dedupe_and_sort_entries(rows):
            if exclude == "normalized_lemma" and row.get("normalized_lemma") == entry.get(
                "normalized_lemma"
            ):
                relationship = "homograph"
            else:
                relationship = "same_lemma_different_pointing"
            output.append(
                {
                    "id": row["id"],
                    "language": row["language"],
                    "language_label": LANGUAGE_LABELS.get(str(row["language"]), str(row["language"])),
                    "strongs_number": row.get("strongs_number"),
                    "lemma": row["lemma"],
                    "transliteration": row.get("transliteration") or None,
                    "part_of_speech": row.get("part_of_speech") or None,
                    "short_definition": row.get("short_definition") or None,
                    "relationship": relationship,
                    "entry_endpoint": f"/api/lexicon/entries/{row['id']}",
                }
            )
        return output

    def _mapping_classifications(self, entry: Mapping[str, Any]) -> list[dict[str, Any]]:
        try:
            rows = self.repository.connection.execute(
                """
                SELECT source_lemma, strongs_number, entry_lemma, macula_lemma,
                       classification, compatibility, token_count, evidence
                FROM lexical_mapping_classifications
                WHERE language = ? AND strongs_number = ?
                ORDER BY compatibility, source_lemma, entry_lemma
                LIMIT 50
                """,
                (entry["language"], entry.get("strongs_number")),
            ).fetchall()
        except sqlite3.Error:
            return []
        return [
            {
                "source_lemma": row["source_lemma"],
                "strongs_number": row["strongs_number"],
                "dictionary_lemma": row["entry_lemma"],
                "source_witness_lemma": row["macula_lemma"],
                "classification": row["classification"],
                "compatibility": row["compatibility"],
                "token_count": int(row["token_count"] or 0),
            }
            for row in rows
        ]

    def _ckl_links(self, entry: Mapping[str, Any]) -> list[dict[str, Any]]:
        if not entry.get("strongs_number"):
            return []
        provider = self._ckl_word_study_provider or _default_ckl_word_studies
        try:
            records = provider()
        except (OSError, ValueError):
            return []
        links: list[dict[str, Any]] = []
        target_language = str(entry["language"])
        target_strongs = str(entry["strongs_number"])
        entry_lemma = str(entry.get("lemma") or "")
        entry_norm_lemma = str(entry.get("normalized_lemma") or "")
        entry_norm_exact = str(entry.get("normalized_lemma_exact") or "")
        entry_translit = str(entry.get("transliteration") or "")
        entry_norm_translit = str(entry.get("normalized_transliteration") or "")
        if not entry_norm_translit and entry_translit:
            entry_norm_translit = normalize_lexical_transliteration(entry_translit)
        if not entry_norm_exact and entry_lemma:
            entry_norm_exact = _safe_normalize_lemma_identity(entry_lemma, target_language)
        field = "greek_words" if target_language == "greek" else "hebrew_words"
        for record in records:
            if not isinstance(record, Mapping):
                continue
            words = record.get(field)
            if not isinstance(words, list):
                continue
            match = _match_explicit_ckl_word(
                words,
                target_language=target_language,
                target_strongs=target_strongs,
                entry_lemma=entry_lemma,
                entry_norm_lemma=entry_norm_lemma,
                entry_norm_exact=entry_norm_exact,
                entry_translit=entry_translit,
                entry_norm_translit=entry_norm_translit,
            )
            if match is None:
                continue
            identifier_type, matched_value = match
            links.append(
                {
                    "object_id": record.get("id"),
                    "title": record.get("title"),
                    "review_status": record.get("review_status"),
                    "content_status": record.get("content_status"),
                    "matched_field": field,
                    "matched_identifier_type": identifier_type,
                    "matched_value": matched_value,
                    "matched_strongs_number": target_strongs,
                    "explicit_reference_only": True,
                }
            )
        return links

    def _token_navigation(self, book: str, chapter: int, verse: int) -> dict[str, Any]:
        rows = self.repository.resolve_token_verse(book, chapter, verse)
        gaps = self.repository.lookup_coverage_gaps(book=book, chapter=chapter, verse=verse)
        token_reference = f"{book} {chapter}:{verse}"
        base: dict[str, Any] = {
            "token_reference": token_reference,
            "token_book": book,
            "token_chapter": chapter,
            "token_verse": verse,
        }
        if gaps:
            return {
                **base,
                "status": "edition_gap",
                "can_navigate": False,
                "english_references": [],
                "primary_english_reference": None,
                "notice": (
                    f"{token_reference} has a source edition coverage gap: "
                    + "; ".join(
                        str(gap.get("reason") or "edition gap") for gap in gaps[:3]
                    )
                    + ". Open the original-language token manually; no English verse is equivalent."
                ),
            }
        if not rows:
            return {
                **base,
                "status": "unmapped",
                "can_navigate": False,
                "english_references": [],
                "primary_english_reference": None,
                "notice": (
                    f"No verified English versification mapping exists for {token_reference}. "
                    "Open the original-language token manually."
                ),
            }
        relationships = {str(row.get("relationship") or "").strip() for row in rows}
        mapping_types = {str(row.get("mapping_type") or "").strip() for row in rows}
        english_refs: list[dict[str, Any]] = []
        seen_english: set[tuple[int, int, str]] = set()
        for row in rows:
            english_chapter = row.get("english_chapter")
            english_verse = row.get("english_verse")
            if english_chapter in (None, "") or english_verse in (None, ""):
                continue
            e_chapter = int(english_chapter)
            e_verse = int(english_verse)
            e_part = str(row.get("english_part") or "")
            key = (e_chapter, e_verse, e_part)
            if key in seen_english:
                continue
            seen_english.add(key)
            english_refs.append(
                {
                    "reference": f"{book} {e_chapter}:{e_verse}",
                    "book": book,
                    "chapter": e_chapter,
                    "verse": e_verse,
                    "part": e_part or None,
                    "relationship": row.get("relationship"),
                    "mapping_origin": row.get("mapping_origin"),
                    "reason": row.get("reason") or None,
                }
            )
        if "token_only" in relationships:
            return {
                **base,
                "status": "token_only",
                "can_navigate": False,
                "english_references": english_refs,
                "primary_english_reference": None,
                "notice": (
                    f"{token_reference} is a token-only reference with no matching English verse. "
                    "Use the original-language reference."
                ),
            }
        if (
            "no_equivalent" in relationships
            or "none" in mapping_types
            or not english_refs
        ):
            reasons = sorted(
                {str(row.get("reason") or "").strip() for row in rows if str(row.get("reason") or "").strip()}
            )
            return {
                **base,
                "status": "no_equivalent",
                "can_navigate": False,
                "english_references": english_refs,
                "primary_english_reference": None,
                "notice": (
                    f"{token_reference} has no equivalent English verse"
                    + (f": {'; '.join(reasons)}." if reasons else ".")
                    + " Open the original-language token manually."
                ),
            }
        if relationships & {"ambiguous", "unverified"}:
            reasons = sorted(
                {str(row.get("reason") or "").strip() for row in rows if str(row.get("reason") or "").strip()}
            )
            return {
                **base,
                "status": "ambiguous",
                "can_navigate": False,
                "english_references": english_refs,
                "primary_english_reference": None,
                "notice": (
                    f"{token_reference} has an explicit ambiguous versification mapping"
                    + (f": {'; '.join(reasons)}." if reasons else ".")
                    + " Choose an English reference or the original-language token manually."
                ),
            }
        has_partial_parts = any(
            str(row.get("token_part") or "").strip()
            or str(row.get("english_part") or "").strip()
            for row in rows
        )
        if len(english_refs) > 1 or (has_partial_parts and len(english_refs) > 1):
            return {
                **base,
                "status": "split",
                "can_navigate": False,
                "english_references": english_refs,
                "primary_english_reference": None,
                "notice": (
                    f"{token_reference} maps to more than one English verse (split or partial mapping). "
                    "Choose a specific English reference or the original-language token manually."
                ),
            }
        if has_partial_parts or "partial" in relationships:
            return {
                **base,
                "status": "partial",
                "can_navigate": False,
                "english_references": english_refs,
                "primary_english_reference": None,
                "notice": (
                    f"{token_reference} has a partial English versification mapping "
                    f"to {english_refs[0]['reference']}. Open the original-language token manually."
                ),
            }
        primary = english_refs[0]
        if "merged" in relationships:
            return {
                **base,
                "status": "merged",
                "can_navigate": True,
                "english_references": english_refs,
                "primary_english_reference": primary,
                "notice": (
                    f"{token_reference} is merged into {primary['reference']} in English versification."
                ),
            }
        return {
            **base,
            "status": "mapped",
            "can_navigate": True,
            "english_references": english_refs,
            "primary_english_reference": primary,
            "notice": None,
        }


def _entry_row_payload(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "language": str(row["language"]),
        "strongs_number": row["strongs_number"],
        "lemma": str(row["lemma"]),
        "transliteration": row["transliteration"],
        "pronunciation": row["pronunciation"],
        "definition": row["definition"],
        "short_definition": row["short_definition"],
        "root": row["root"],
        "part_of_speech": row["part_of_speech"],
        "morphology": row["morphology"],
        "semantic_domain": row["semantic_domain"],
        "usage_notes": row["usage_notes"],
        "source": str(row["source"]),
        "license": str(row["license"]),
        "normalized_lemma": str(row["normalized_lemma"] or ""),
        "normalized_transliteration": str(row["normalized_transliteration"] or ""),
        "normalized_lemma_exact": str(row["normalized_lemma_exact"] or ""),
    }


def _occurrence_payload(row: sqlite3.Row) -> dict[str, Any]:
    morphology = _json_object(row["morphology_json"])
    return {
        "book": str(row["book"]),
        "chapter": int(row["chapter"]),
        "verse": int(row["verse"]),
        "reference": f"{row['book']} {row['chapter']}:{row['verse']}",
        "word_position": int(row["word_position"]),
        "language": str(row["language"]),
        "surface_form": str(row["surface_form"]),
        "lemma": str(row["lemma"]),
        "source_lemma": row["source_lemma"],
        "dictionary_lemma": row["dictionary_lemma"],
        "strongs_number": row["strongs_number"],
        "transliteration": row["transliteration"],
        "morphology_code": row["morphology_code"],
        "morphology": morphology,
        "resolution_status": row["resolution_status"],
        "resolution_reason": row["resolution_reason"],
        "lemma_compatibility": row["lemma_compatibility"],
        "source": row["source"],
        "source_word_id": row["source_word_id"],
    }


def _json_object(value: object) -> dict[str, Any]:
    if not value:
        return {}
    try:
        parsed = json.loads(str(value))
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _dedupe_and_sort_entries(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    unique: dict[int, dict[str, Any]] = {}
    for row in rows:
        unique.setdefault(int(row["id"]), row)
    language_rank = {"hebrew": 0, "aramaic": 1, "greek": 2}
    return sorted(
        unique.values(),
        key=lambda row: (
            language_rank.get(str(row["language"]), 9),
            _strongs_sort_number(row.get("strongs_number")),
            str(row.get("strongs_number") or ""),
            str(row.get("source") or ""),
            int(row["id"]),
        ),
    )


def _strongs_sort_number(value: object) -> int:
    raw = str(value or "").strip()
    match = re.fullmatch(r"[HG]([0-9]+)", raw.upper())
    return int(match.group(1)) if match else 999999


def _match_rank(matched_on: str) -> int:
    return {"lemma": 0, "lemma_exact": 0, "transliteration": 1, "word_form": 2}.get(
        matched_on, 3
    )


def _validate_language_filter(language: str) -> str:
    normalized = str(language or "all").strip().lower() or "all"
    if normalized not in LANGUAGE_FILTERS:
        raise LexicalSearchError(
            "Language filter must be one of: all, hebrew, aramaic, greek.",
            code="invalid_language",
        )
    return normalized


def _validate_language(language: str | None) -> str:
    normalized = str(language or "").strip().lower()
    if normalized not in SUPPORTED_LANGUAGES:
        raise LexicalSearchError(
            "Language must be one of: hebrew, aramaic, greek.",
            code="invalid_language",
        )
    return normalized


def _validate_pagination(page: object, page_size: object) -> tuple[int, int]:
    try:
        current_page = int(page)
        current_page_size = int(page_size)
    except (TypeError, ValueError) as exc:
        raise LexicalSearchError(
            "Page and page_size must be integers.", code="invalid_pagination"
        ) from exc
    if current_page < 1 or current_page > _MAX_PAGE:
        raise LexicalSearchError(
            f"Page must be between 1 and {_MAX_PAGE}.", code="invalid_pagination"
        )
    if current_page_size < 1 or current_page_size > _MAX_PAGE_SIZE:
        raise LexicalSearchError(
            f"page_size must be between 1 and {_MAX_PAGE_SIZE}.",
            code="invalid_pagination",
        )
    return current_page, current_page_size


def _normalize_entry_strongs(value: object, language: str) -> str:
    raw = str(value or "").strip().upper()
    match = _STRONGS_INPUT.fullmatch(raw)
    if not match:
        raise LexicalSearchError(
            "Strong's identifier must look like H2617 or G3056.", code="invalid_strongs"
        )
    prefix, digits = match.groups()
    expected = "G" if language == "greek" else "H"
    if prefix and prefix != expected:
        raise LexicalSearchError(
            f"Strong's identifier {prefix}{int(digits)} does not match the {language} identity.",
            code="language_mismatch",
        )
    return f"{expected}{int(digits)}"


def _normalize_book(value: str) -> str:
    key = " ".join(str(value or "").replace("\u2013", " ").strip().casefold().split())
    canonical = _BOOK_LOOKUP.get(key)
    if not canonical:
        raise LexicalSearchError(
            f"Unknown Bible book: {value}.", code="invalid_book"
        )
    return canonical


def _clip(value: object, limit: int) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def _safe_normalize_script_form(value: str, language: str) -> str:
    try:
        return normalize_script_form(value, language=language)
    except ValueError:
        return ""


def _safe_normalize_lemma_identity(value: str, language: str) -> str:
    try:
        return normalize_lemma_identity(value, language=language)
    except ValueError:
        return ""


def _normalize_ckl_strongs(value: object) -> str:
    match = _STRONGS_INPUT.fullmatch(str(value or ""))
    if not match:
        return ""
    prefix, digits = match.groups()
    if not prefix:
        return ""
    return f"{prefix.upper()}{int(digits)}"


def _match_explicit_ckl_word(
    words: list[Any],
    *,
    target_language: str,
    target_strongs: str,
    entry_lemma: str,
    entry_norm_lemma: str,
    entry_norm_exact: str,
    entry_translit: str,
    entry_norm_translit: str,
) -> tuple[str, str] | None:
    """Match an explicit lemma or Strong's reference in a CKL word list.

    Only the reviewed ``hebrew_words``/``greek_words`` fields are inspected.
    Titles, keywords, and generated summaries are never used to infer a link.
    """

    language = str(target_language or "").strip().lower()
    for word in words:
        if isinstance(word, Mapping):
            candidate_strongs = _normalize_ckl_strongs(word.get("strongs_number"))
            if candidate_strongs and candidate_strongs == target_strongs:
                return "strongs_number", candidate_strongs
            candidates: list[tuple[str, str]] = []
            for key in ("lemma", "transliteration"):
                value = str(word.get(key) or "").strip()
                if value:
                    candidates.append((key if key == "lemma" else "transliteration", value))
            raw_lemma = str(word.get("lemma") or "").strip()
            if raw_lemma and raw_lemma == entry_lemma:
                return "lemma", raw_lemma
        else:
            value = str(word or "").strip()
            if not value:
                continue
            candidates = [
                ("strongs_number", value),
                ("lemma", value),
                ("transliteration", value),
            ]
        for kind, value in candidates:
            if kind == "strongs_number":
                normalized = _normalize_ckl_strongs(value)
                if normalized and normalized == target_strongs:
                    return "strongs_number", normalized
                continue
            if kind == "lemma":
                normalized_script = _safe_normalize_script_form(value, language)
                normalized_exact = _safe_normalize_lemma_identity(value, language)
                if value == entry_lemma or (
                    normalized_script
                    and normalized_script in {entry_norm_lemma, entry_norm_exact}
                ) or (
                    normalized_exact
                    and normalized_exact in {entry_norm_lemma, entry_norm_exact}
                ):
                    return "lemma", value
                continue
            # Transliteration matching uses the canonical normalized forms and
            # known aliases; English translation wording is never considered.
            if not entry_norm_translit:
                continue
            normalized = normalize_lexical_transliteration(value)
            aliases = {
                normalize_lexical_transliteration(alias)
                for alias in transliteration_aliases(value, language=language)
            }
            aliases.add(normalized)
            if entry_norm_translit in aliases or normalized == entry_norm_translit:
                return "transliteration", value
    return None


@lru_cache(maxsize=1)
def _default_ckl_word_studies() -> tuple[dict[str, Any], ...]:
    root = Path(__file__).resolve().parents[1] / "canonical_library" / "objects" / "word_studies"
    if not root.is_dir():
        return ()
    records: list[dict[str, Any]] = []
    for path in sorted(root.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(payload, dict):
            records.append(payload)
    return tuple(records)


__all__ = [
    "CANONICAL_BOOKS",
    "LANGUAGE_FILTERS",
    "LANGUAGE_LABELS",
    "LexicalSearchError",
    "LexicalSearchService",
    "LexicalUnavailableError",
    "SUPPORTED_LANGUAGES",
]
