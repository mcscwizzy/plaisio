"""Deterministic word-study orchestration over standalone lexical data."""

from __future__ import annotations

import os
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from framework.lexical.depth import (
    contextual_sense_payload,
    entry_depth_payload,
    morphology_payload,
)
from framework.lexical.service import bundled_lexical_database_path

from bhf_agent.bible import BibleError, normalize_book_name
from bhf_agent.runtime_paths import RUNTIME_DATA_PATHS

from .models import WORD_STUDY_GUARDRAILS, LexicalEntry, WordOccurrence, WordStudyResult
from .normalization import (
    normalize_script_form,
    normalize_strongs_number,
    normalize_transliteration,
)
from .repository import LexiconRepository

STRONGS_RE = re.compile(r"\b[HG]\s*0*\d{1,5}[A-Za-z]?\b", re.IGNORECASE)


@dataclass(frozen=True)
class _UnavailableResolution:
    message: str


@dataclass(frozen=True)
class _SingleResolution:
    token_book: str
    token_chapter: int
    token_verse: int


@dataclass(frozen=True)
class _AmbiguousMappingResolution:
    candidates: tuple[tuple[str, int, int], ...]
    message: str


@dataclass(frozen=True)
class _AmbiguousOccurrenceResolution:
    occurrences: tuple[WordOccurrence, ...]
    message: str


class WordStudyService:
    """Build deterministic word-study results from the generated lexical database."""

    def __init__(
        self,
        repository: LexiconRepository | None = None,
        *,
        database_path: str | Path | None = None,
    ) -> None:
        self._repository = repository
        repository_path = getattr(repository, "path", None)
        configured_path = (
            database_path
            or repository_path
            or os.environ.get("BHF_LEXICAL_DATABASE_PATH")
        )
        packaged_path = bundled_lexical_database_path()
        self.database_path = Path(configured_path) if configured_path else (
            packaged_path
            if packaged_path.exists()
            else RUNTIME_DATA_PATHS.data_dir / "lexicon.sqlite"
        )

    @property
    def repository(self) -> LexiconRepository:
        if self._repository is None:
            self._repository = LexiconRepository(self.database_path)
        return self._repository

    def build_word_study(
        self,
        passage: Mapping[str, Any],
        *,
        query: str | None = None,
    ) -> WordStudyResult:
        reference = str(passage.get("reference") or "").strip() or _reference_from_passage(
            passage
        )
        raw_book = str(passage.get("book") or "").strip()
        book = _canonical_book(raw_book)
        chapter = _int_or_none(passage.get("chapter"))
        verse = _int_or_none(passage.get("start_verse") or passage.get("verse"))
        if not book or chapter is None or verse is None:
            return _unavailable(reference, "A book, chapter, and verse are required for word study.")

        try:
            translation_id, translation_text = _translation_context(passage)
            if str(passage.get("original_language") or "").strip().lower() in {
                "1",
                "true",
                "yes",
                "on",
            }:
                translation_text = None
            occurrence = self._resolve_occurrence(book, chapter, verse, passage, query=query)
            if isinstance(occurrence, _UnavailableResolution):
                return _unavailable(
                    reference,
                    occurrence.message,
                    translation_id=translation_id,
                    translation_text=translation_text,
                )
            if isinstance(occurrence, _AmbiguousOccurrenceResolution):
                return self._ambiguous_result(
                    reference,
                    list(occurrence.occurrences),
                    translation_id=translation_id,
                    translation_text=translation_text,
                    message=occurrence.message,
                )
            if isinstance(occurrence, list):
                return self._ambiguous_result(
                    reference,
                    occurrence,
                    translation_id=translation_id,
                    translation_text=translation_text,
                )
            if occurrence is None:
                return _unavailable(
                    reference,
                    "No deterministic original-language token was found for this selection.",
                    translation_id=translation_id,
                    translation_text=translation_text,
                )
            return self._result_for_occurrence(
                reference,
                occurrence,
                translation_id=translation_id,
                translation_text=translation_text,
            )
        except (FileNotFoundError, sqlite3.Error, ValueError) as exc:
            return _unavailable(
                reference,
                f"Lexical SQLite data is unavailable: {exc}",
            )

    def diagnostics(self) -> dict[str, Any]:
        """Return non-fatal runtime diagnostics for Scripture word-study coverage."""

        diagnostics: dict[str, Any] = {
            "path": str(self.database_path),
            "lexical_database_found": self.database_path.is_file(),
            "lexical_entry_count": 0,
            "hebrew_entry_count": 0,
            "aramaic_entry_count": 0,
            "greek_entry_count": 0,
            "verse_word_count": 0,
            "word_form_count": 0,
            "sample_checks": [],
            "warnings": [],
        }
        if not diagnostics["lexical_database_found"]:
            diagnostics["warnings"].append(
                "Lexical SQLite database was not found at the configured path."
            )
            return diagnostics

        try:
            diagnostics["lexical_entry_count"] = self.repository.count_entries()
            counts_method = getattr(self.repository, "counts_by_language", None)
            entry_counts = counts_method() if counts_method is not None else {}
            diagnostics["hebrew_entry_count"] = int(entry_counts.get("hebrew", 0))
            diagnostics["aramaic_entry_count"] = int(entry_counts.get("aramaic", 0))
            diagnostics["greek_entry_count"] = int(entry_counts.get("greek", 0))
            diagnostics["verse_word_count"] = self.repository.count_table("verse_words")
            diagnostics["word_form_count"] = self.repository.count_table("word_forms")
            diagnostics["sample_checks"] = [
                self._diagnostic_check("John", 1, 1, "G3056"),
                self._diagnostic_check("Psalms", 23, 6, "H2617"),
            ]
        except (FileNotFoundError, sqlite3.Error, ValueError) as exc:
            diagnostics["warnings"].append(f"Lexical SQLite diagnostics failed: {exc}")
            return diagnostics

        if diagnostics["lexical_entry_count"] and not diagnostics["verse_word_count"]:
            diagnostics["warnings"].append(
                "Lexical database has entries but no verse-token rows; rebuild it with verse-token imports."
            )
        failed_samples = [
            check for check in diagnostics["sample_checks"] if check.get("status") != "pass"
        ]
        if failed_samples:
            diagnostics["warnings"].append(
                "Lexical database did not pass built-in John 1:1 and Psalm 23:6 token checks."
            )
        return diagnostics

    def _diagnostic_check(
        self,
        book: str,
        chapter: int,
        verse: int,
        expected_strongs: str,
    ) -> dict[str, Any]:
        reference = f"{book} {chapter}:{verse}"
        token_count = self.repository.count_verse_words(book, chapter, verse)
        result = self.build_word_study(
            {
                "book": book,
                "chapter": chapter,
                "start_verse": verse,
                "reference": reference,
                "strongs_number": expected_strongs,
            }
        )
        matched = [result.surface_form, result.lemma, result.strongs_number]
        return {
            "reference": reference,
            "expected_strongs": expected_strongs,
            "token_count": token_count,
            "status": (
                "pass"
                if result.status == "complete" and result.strongs_number == expected_strongs
                else "fail"
            ),
            "matched": [value for value in matched if value],
            "message": result.message,
        }

    def _resolve_occurrence(
        self,
        book: str,
        chapter: int,
        verse: int,
        passage: Mapping[str, Any],
        *,
        query: str | None,
    ) -> (
        WordOccurrence
        | list[WordOccurrence]
        | _UnavailableResolution
        | _AmbiguousOccurrenceResolution
        | None
    ):
        original_language = str(passage.get("original_language") or "").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        resolution = (
            _SingleResolution(book, chapter, verse)
            if original_language
            else self._resolve_reference_mapping(book, chapter, verse)
        )
        if isinstance(resolution, _UnavailableResolution):
            return resolution
        if isinstance(resolution, _AmbiguousMappingResolution):
            return self._resolve_ambiguous_mapping(resolution, passage, query=query)
        token_book = resolution.token_book
        token_chapter = resolution.token_chapter
        token_verse = resolution.token_verse
        position = _int_or_none(
            _first(
                passage,
                "word_position",
                "position",
                "token_position",
                "selected_word_position",
            )
        )
        if position is not None:
            occurrence = self.repository.lookup_word_at_position(
                token_book, token_chapter, token_verse, position
            )
            if occurrence is not None:
                return occurrence
            if self.repository.count_verse_words(token_book, token_chapter, token_verse):
                return _UnavailableResolution(
                    f"No deterministic original-language token exists at position {position} "
                    f"for {token_book} {token_chapter}:{token_verse}."
                )
            return _UnavailableResolution(
                _no_verse_tokens_message(token_book, token_chapter, token_verse)
            )

        strongs_number = _strongs_from_context(passage, query)
        if strongs_number:
            entries = self.repository.lookup_by_strongs(strongs_number)
            occurrence = self._occurrence_for_entries(
                token_book, token_chapter, token_verse, entries
            )
            if occurrence is not None:
                return occurrence

        language = str(_first(passage, "language", "source_language") or "").strip().lower()
        lemma = str(_first(passage, "lemma", "selected_lemma") or "").strip()
        if language and lemma:
            entries = self.repository.lookup_by_lemma(language, lemma)
            occurrence = self._occurrence_for_entries(
                token_book, token_chapter, token_verse, entries
            )
            if occurrence is not None:
                return occurrence

        verse_words = self.repository.lookup_verse_words(
            token_book, token_chapter, token_verse
        )
        if not verse_words:
            return _UnavailableResolution(
                _no_verse_tokens_message(token_book, token_chapter, token_verse)
            )

        selected = str(
            _first(passage, "surface_form", "selected_surface_form", "selected_text")
            or query
            or ""
        ).strip()
        if selected and not original_language:
            exact = self._exact_token_matches(verse_words, selected)
            if len(exact) == 1:
                return exact[0]
            if len(exact) > 1:
                return exact

        if len(verse_words) == 1:
            return verse_words[0]
        # Return every token in the source's reading order.  Truncating this
        # list made longer verses appear to have missing original-language
        # words and prevented readers from selecting later tokens.
        return verse_words

    def _resolve_ambiguous_mapping(
        self,
        resolution: _AmbiguousMappingResolution,
        passage: Mapping[str, Any],
        *,
        query: str | None,
    ) -> _AmbiguousOccurrenceResolution | WordOccurrence | list[WordOccurrence] | _UnavailableResolution:
        verse_words: list[WordOccurrence] = []
        seen: set[tuple[str, int, int, int, str]] = set()
        for token_book, token_chapter, token_verse in resolution.candidates:
            for word in self.repository.lookup_verse_words(
                token_book, token_chapter, token_verse
            ):
                key = (
                    word.book,
                    word.chapter,
                    word.verse,
                    word.position,
                    word.language,
                )
                if key in seen:
                    continue
                seen.add(key)
                verse_words.append(word)
        if not verse_words:
            return _UnavailableResolution(
                resolution.message
                + " No original-language token rows exist for the mapped token verse(s)."
            )
        strongs_number = _strongs_from_context(passage, query)
        if strongs_number:
            entries = self.repository.lookup_by_strongs(strongs_number)
            strongs = {entry.strongs_number for entry in entries if entry.strongs_number}
            lemmas = {
                (entry.language, _normalize_lemma(entry.language, entry.lemma))
                for entry in entries
            }
            matched = [
                word
                for word in verse_words
                if (word.strongs_number and word.strongs_number in strongs)
                or (word.language, _normalize_lemma(word.language, word.lemma)) in lemmas
            ]
            if len(matched) == 1:
                return matched[0]
            if matched:
                return matched
        language = str(_first(passage, "language", "source_language") or "").strip().lower()
        lemma = str(_first(passage, "lemma", "selected_lemma") or "").strip()
        if language and lemma:
            entries = self.repository.lookup_by_lemma(language, lemma)
            strongs = {entry.strongs_number for entry in entries if entry.strongs_number}
            lemmas = {
                (entry.language, _normalize_lemma(entry.language, entry.lemma))
                for entry in entries
            }
            matched = [
                word
                for word in verse_words
                if (word.strongs_number and word.strongs_number in strongs)
                or (word.language, _normalize_lemma(word.language, word.lemma)) in lemmas
            ]
            if len(matched) == 1:
                return matched[0]
            if matched:
                return matched
        selected = str(
            _first(passage, "surface_form", "selected_surface_form", "selected_text")
            or query
            or ""
        ).strip()
        if selected:
            exact = self._exact_token_matches(verse_words, selected)
            if len(exact) == 1:
                return exact[0]
            if len(exact) > 1:
                return exact
        return _AmbiguousOccurrenceResolution(
            occurrences=tuple(verse_words),
            message=resolution.message,
        )

    def _resolve_reference_mapping(
        self,
        book: str,
        chapter: int,
        verse: int,
    ) -> _SingleResolution | _UnavailableResolution | _AmbiguousMappingResolution:
        """Resolve an English reference using explicit versification mappings.

        Verified edition mappings take precedence over direct reference matching.
        Derived identity rows are used only when no verified/edition mapping
        exists, and never when a chapter has an explicit edition relationship.
        Partial, split, merged, no-equivalent, and missing mappings return an
        explicit ambiguous or unavailable result rather than a false equivalence.
        """

        resolve_method = getattr(self.repository, "resolve_english_verse", None)
        count_method = getattr(self.repository, "count_verse_words", None)
        if resolve_method is None or count_method is None:
            return _SingleResolution(book, chapter, verse)
        try:
            rows = resolve_method(book, chapter, verse) or []
        except (sqlite3.Error, ValueError, TypeError):
            return _SingleResolution(book, chapter, verse)
        if not rows:
            has_map_method = getattr(self.repository, "has_verse_map_rows", None)
            populated = bool(has_map_method()) if has_map_method is not None else False
            if populated:
                gaps = self._coverage_gaps(book, chapter, verse)
                if gaps:
                    return _UnavailableResolution(
                        _no_equivalent_message(book, chapter, verse, gaps)
                    )
                direct_count = int(count_method(book, chapter, verse) or 0)
                if direct_count > 0:
                    return _UnavailableResolution(
                        f"No verified English-to-token versification mapping exists for "
                        f"{book} {chapter}:{verse}. Token rows are present for this "
                        "reference number, but direct reference matching is not used "
                        "when versification mappings are populated."
                    )
                return _UnavailableResolution(
                    _no_verse_tokens_message(book, chapter, verse)
                    + " No verified versification mapping exists for this English reference."
                )
            # Legacy fixture or pre-verse-map database: fall back to direct
            # reference matching only when the verse_map table is empty.
            gaps = self._coverage_gaps(book, chapter, verse)
            if gaps:
                return _UnavailableResolution(
                    _no_equivalent_message(book, chapter, verse, gaps)
                )
            # Let the legacy path attempt selected Strong's/lemma resolution or
            # return its normal no-verse-token unavailable message when no
            # token exists.
            return _SingleResolution(book, chapter, verse)

        def _origin_rank(row: Mapping[str, Any]) -> int:
            origin = str(row.get("mapping_origin") or "").strip()
            return {
                "verified_map": 0,
                "edition_versification": 1,
                "derived_identity": 2,
                "explicit_no_equivalent": 3,
                "token_only": 4,
            }.get(origin, 5)

        best_rank = min(_origin_rank(row) for row in rows)
        active = [row for row in rows if _origin_rank(row) == best_rank]
        relations = {
            str(row.get("relationship") or "").strip() for row in active
        }
        mapping_types = {
            str(row.get("mapping_type") or "").strip() for row in active
        }
        if "token_only" in relations:
            reasons = sorted(
                {
                    str(row.get("reason") or "").strip()
                    for row in active
                    if str(row.get("reason") or "").strip()
                }
            )
            detail = "; ".join(reasons) or "Token verse is absent from the English reference inventory."
            return _UnavailableResolution(
                f"Token-only versification record for {book} {chapter}:{verse}: {detail}."
            )
        if not any(
            str(row.get("token_chapter") or "").strip()
            and str(row.get("token_verse") or "").strip()
            for row in active
        ) and (
            "no_equivalent" in relations
            or "none" in mapping_types
            or best_rank in {3, 4}
        ):
            reasons = sorted(
                {
                    str(row.get("reason") or "").strip()
                    for row in active
                    if str(row.get("reason") or "").strip()
                }
            )
            detail = "; ".join(reasons) or "No equivalent source token exists."
            gaps = self._coverage_gaps(book, chapter, verse)
            suffix = _coverage_gap_suffix(gaps)
            return _UnavailableResolution(
                f"No verified equivalent original-language token mapping exists for "
                f"{book} {chapter}:{verse}: {detail}.{suffix}"
            )
        if "no_equivalent" in relations or "none" in mapping_types or best_rank in {3, 4}:
            reasons = sorted(
                {
                    str(row.get("reason") or "").strip()
                    for row in active
                    if str(row.get("reason") or "").strip()
                }
            )
            detail = "; ".join(reasons) or "Explicit no-equivalent mapping."
            gaps = self._coverage_gaps(book, chapter, verse)
            return _UnavailableResolution(
                f"Explicit no-equivalent versification mapping for {book} {chapter}:{verse}: "
                f"{detail}.{_coverage_gap_suffix(gaps)}"
            )
        if relations & {"ambiguous", "unverified"}:
            reasons = sorted(
                {
                    str(row.get("reason") or "").strip()
                    for row in active
                    if str(row.get("reason") or "").strip()
                }
            )
            detail = "; ".join(reasons) or "Explicit ambiguous mapping."
            return _UnavailableResolution(
                f"Explicit ambiguous/unverified versification mapping for "
                f"{book} {chapter}:{verse}: {detail}."
            )
        targets: list[tuple[str, int, int]] = []
        for row in active:
            token_chapter = _int_or_none(row.get("token_chapter"))
            token_verse = _int_or_none(row.get("token_verse"))
            token_book = str(row.get("book") or book).strip() or book
            if token_chapter is None or token_verse is None:
                continue
            target = (token_book, token_chapter, token_verse)
            if target not in targets:
                targets.append(target)
        available_targets: list[tuple[str, int, int]] = []
        for target in targets:
            try:
                if int(count_method(*target) or 0) > 0:
                    available_targets.append(target)
            except (sqlite3.Error, ValueError, TypeError):
                continue
        if not available_targets:
            return _UnavailableResolution(
                f"Versification mapping for {book} {chapter}:{verse} points to "
                f"{_format_targets(targets)}, but no original-language token rows exist "
                "for the mapped token verse(s)."
            )
        has_partial_parts = any(
            str(row.get("token_part") or "").strip()
            or str(row.get("english_part") or "").strip()
            for row in active
        )
        relationship_values = {
            value for value in relations if value
        }
        single_full = (
            len(active) == 1
            and len(available_targets) == 1
            and not has_partial_parts
            and relationship_values <= {"full", "identity"}
            and mapping_types <= {"full", "identity"}
        )
        if single_full:
            token_book, token_chapter, token_verse = available_targets[0]
            return _SingleResolution(token_book, token_chapter, token_verse)
        origin = str(active[0].get("mapping_origin") or "versification").strip()
        source = str(active[0].get("source") or "").strip()
        reasons = sorted(
            {
                str(row.get("reason") or "").strip()
                for row in active
                if str(row.get("reason") or "").strip()
            }
        )
        labels = ", ".join(sorted(relationship_values)) or "partial"
        detail = f" ({'; '.join(reasons)})" if reasons else ""
        return _AmbiguousMappingResolution(
            candidates=tuple(available_targets),
            message=(
                f"English reference {book} {chapter}:{verse} has an explicit {labels} "
                f"versification mapping ({origin}; {source}) to token verse(s) "
                f"{_format_targets(available_targets)}{detail}. Select a specific "
                "original-language token or token reference; this English reference "
                "cannot be treated as a one-to-one word match."
            ),
        )

    def _token_reference(self, book: str, chapter: int, verse: int) -> tuple[str, int, int]:
        resolution = self._resolve_reference_mapping(book, chapter, verse)
        if isinstance(resolution, _SingleResolution):
            return (
                resolution.token_book,
                resolution.token_chapter,
                resolution.token_verse,
            )
        if isinstance(resolution, _AmbiguousMappingResolution) and resolution.candidates:
            return resolution.candidates[0]
        return book, chapter, verse

    def _coverage_gaps(
        self,
        book: str,
        chapter: int,
        verse: int,
    ) -> list[dict[str, Any]]:
        lookup = getattr(self.repository, "lookup_coverage_gaps", None)
        if lookup is None:
            return []
        try:
            return list(lookup(book=book, chapter=chapter, verse=verse) or [])
        except (sqlite3.Error, ValueError, TypeError):
            return []

    def _occurrence_for_entries(
        self,
        book: str,
        chapter: int,
        verse: int,
        entries: list[LexicalEntry],
    ) -> WordOccurrence | None:
        if not entries:
            return None
        verse_words = self.repository.lookup_verse_words(book, chapter, verse)
        strongs = {entry.strongs_number for entry in entries if entry.strongs_number}
        lemmas = {(entry.language, _normalize_lemma(entry.language, entry.lemma)) for entry in entries}
        for word in verse_words:
            if word.strongs_number and word.strongs_number in strongs:
                return word
            if (word.language, _normalize_lemma(word.language, word.lemma)) in lemmas:
                return word
        entry = entries[0]
        return WordOccurrence(
            book=book,
            chapter=chapter,
            verse=verse,
            position=0,
            language=entry.language,
            surface_form=entry.lemma,
            lemma=entry.lemma,
            strongs_number=entry.strongs_number,
            morphology={},
            transliteration=entry.transliteration,
            source=entry.source,
        )

    def _exact_token_matches(self, verse_words: list[WordOccurrence], selected: str) -> list[WordOccurrence]:
        selected_transliteration = normalize_transliteration(selected)
        matches: list[WordOccurrence] = []
        for word in verse_words:
            normalized_selected = _normalize_lemma(word.language, selected)
            candidates = {
                _normalize_lemma(word.language, word.surface_form),
                _normalize_lemma(word.language, word.lemma),
            }
            if word.dictionary_lemma:
                candidates.add(_normalize_lemma(word.language, word.dictionary_lemma))
            if word.source_lemma:
                candidates.add(_normalize_lemma(word.language, word.source_lemma))
            if word.transliteration:
                candidates.add(normalize_transliteration(word.transliteration))
            if selected_transliteration and selected_transliteration in candidates:
                matches.append(word)
                continue
            if normalized_selected and normalized_selected in candidates:
                matches.append(word)
        return matches

    def _result_for_occurrence(
        self,
        reference: str,
        occurrence: WordOccurrence,
        *,
        translation_id: str | None,
        translation_text: str | None,
    ) -> WordStudyResult:
        entries = self._entries_for_occurrence(occurrence)
        if occurrence.resolution_status == "source_gap":
            reason = occurrence.resolution_reason or "source_gap"
            identifier = occurrence.strongs_number or occurrence.lemma or occurrence.surface_form
            return _unavailable(
                reference,
                "Original-language token was found, but no lexicon entry resolved for "
                f"{identifier} at {occurrence.reference}: explicit source_gap ({reason}); "
                "no verified lexical mapping is asserted for "
                f"{occurrence.surface_form}.",
                translation_id=translation_id,
                translation_text=translation_text,
            )
        if not entries:
            identifier = occurrence.strongs_number or occurrence.lemma or occurrence.surface_form
            status_detail = ""
            if occurrence.resolution_status:
                reason = f" ({occurrence.resolution_reason})" if occurrence.resolution_reason else ""
                status_detail = f" Token status: {occurrence.resolution_status}{reason}."
            return _unavailable(
                reference,
                "Original-language token was found, but no lexicon entry resolved for "
                f"{identifier} at {occurrence.reference}.{status_detail}",
                translation_id=translation_id,
                translation_text=translation_text,
            )
        lexical_range = _unique(
            gloss
            for entry in entries
            for gloss in entry.glosses
        )
        representative = self._representative_occurrences(occurrence)
        homographs = self._homograph_entries(occurrence, entries)
        repository_sources = self.repository.sources()
        sources = _sources_for_entries(entries, repository_sources)
        sources = _with_occurrence_source(sources, occurrence, repository_sources)
        strongs_target = occurrence.strongs_number or _first_entry_attr(
            entries, "strongs_number"
        )
        depth_language = occurrence.language
        if entries and not any(entry.language == occurrence.language for entry in entries):
            if entries[0].language:
                depth_language = entries[0].language
        connection = self.repository.connection
        morphology_explanation = morphology_payload(
            connection, occurrence.language, occurrence.morphology_code
        )
        expanded_depth = entry_depth_payload(
            connection,
            depth_language,
            strongs_target,
            book=occurrence.book,
            chapter=occurrence.chapter,
            verse=occurrence.verse,
        )
        contextual_sense = expanded_depth.get("contextual_sense") or {}
        sources = _merge_depth_sources(
            sources,
            expanded_depth,
            morphology_explanation,
            repository_sources,
        )
        prompt_context = _prompt_context(
            reference=reference,
            occurrence=occurrence,
            lexical_range=lexical_range,
            sources=sources,
        )
        contextual_information = [
            f"Resolved by deterministic lexical token at {occurrence.reference}"
            + (f", position {occurrence.position}." if occurrence.position else "."),
            "Meaning in this passage should be explained from the retrieved lexical and morphological data plus the immediate context.",
        ]
        contextual_status = str(contextual_sense.get("status") or "")
        if contextual_status in {"attested", "multiple_attested"}:
            contextual_information.append(
                f"Accepted source citations attach {len(contextual_sense.get('items') or [])} "
                f"sense option(s) to {occurrence.reference}; see contextual_sense."
            )
        elif contextual_status == "not_attested":
            contextual_information.append(
                "No imported scholarly source cites this reference for a specific sense; "
                "no contextual sense is asserted."
            )
        return WordStudyResult(
            reference=reference,
            status="complete",
            translation_id=translation_id,
            translation_text=translation_text,
            language=occurrence.language,
            surface_form=occurrence.surface_form,
            lemma=occurrence.lemma,
            strongs_number=strongs_target,
            transliteration=occurrence.transliteration or _first_entry_attr(entries, "transliteration"),
            morphology=occurrence.morphology,
            morphology_code=occurrence.morphology_code,
            morphology_explanation=morphology_explanation,
            expanded_depth=expanded_depth,
            contextual_sense=contextual_sense,
            source_lemma=occurrence.source_lemma or occurrence.lemma,
            dictionary_lemma=occurrence.dictionary_lemma,
            lemma_compatibility=occurrence.lemma_compatibility,
            lexical_range=lexical_range,
            lexical_entries=entries,
            homograph_entries=homographs,
            representative_occurrences=representative,
            sources=sources,
            contextual_information=contextual_information,
            prompt_context=prompt_context,
            confidence=0.94,
        )

    def _entries_for_occurrence(self, occurrence: WordOccurrence) -> list[LexicalEntry]:
        """Resolve the primary entry by exact Strong's identity first.

        Homograph entries that share a normalized lemma are never mixed into
        the primary entry list; they are exposed separately as alternatives.
        """

        if occurrence.strongs_number:
            lookup_any = getattr(self.repository, "lookup_by_strongs_any_language", None)
            entries = (
                lookup_any(occurrence.strongs_number)
                if lookup_any is not None
                else self.repository.lookup_by_strongs(occurrence.strongs_number)
            )
            if entries:
                return _dedupe_entries(entries)
        entries = self.repository.lookup_by_lemma(occurrence.language, occurrence.lemma)
        if entries:
            return _dedupe_entries(entries)
        exact_lookup = getattr(self.repository, "lookup_by_lemma_exact", None)
        if exact_lookup is not None:
            return _dedupe_entries(exact_lookup(occurrence.language, occurrence.lemma))
        return []

    def _homograph_entries(
        self,
        occurrence: WordOccurrence,
        primary: list[LexicalEntry],
    ) -> list[LexicalEntry]:
        if not occurrence.lemma:
            return []
        candidates = self.repository.lookup_by_lemma(occurrence.language, occurrence.lemma)
        primary_keys = {
            (entry.source, entry.lemma, entry.strongs_number)
            for entry in primary
        }
        return [
            entry
            for entry in _dedupe_entries(candidates)
            if (entry.source, entry.lemma, entry.strongs_number) not in primary_keys
        ]

    def _representative_occurrences(
        self,
        occurrence: WordOccurrence,
        *,
        limit: int = 5,
    ) -> list[WordOccurrence]:
        by_strongs = getattr(self.repository, "find_occurrences_by_strongs", None)
        if occurrence.strongs_number and by_strongs is not None:
            rows = by_strongs(
                occurrence.language,
                occurrence.strongs_number,
                limit=limit,
            )
            if rows:
                return rows
        find = getattr(self.repository, "find_occurrences", None)
        if find is None:
            return []
        return find(occurrence.language, occurrence.lemma, limit=limit)

    def _ambiguous_result(
        self,
        reference: str,
        occurrences: list[WordOccurrence],
        *,
        translation_id: str | None,
        translation_text: str | None,
        message: str | None = None,
    ) -> WordStudyResult:
        enriched = [self._with_gloss(occurrence) for occurrence in occurrences]
        return WordStudyResult(
            reference=reference,
            status="ambiguous",
            translation_id=translation_id,
            translation_text=translation_text,
            ambiguities=enriched,
            message=message
            or "Multiple possible original-language words found. Please select a specific original-language token.",
            confidence=0.35,
        )

    def _with_gloss(self, occurrence: WordOccurrence) -> WordOccurrence:
        # Explicit source-gap tokens (including rejected Greek mapping pairs)
        # must never acquire a Strong's number, gloss, or transliteration via
        # a lemma fallback in ambiguity lists.
        if occurrence.resolution_status == "source_gap":
            return occurrence
        entries = self._entries_for_occurrence(occurrence)
        gloss = _first_gloss(entries)
        strongs = occurrence.strongs_number or _first_entry_attr(entries, "strongs_number")
        transliteration = occurrence.transliteration or _first_entry_attr(entries, "transliteration")
        if not gloss and not strongs and not transliteration:
            return occurrence
        data = occurrence.to_dict()
        data["gloss"] = gloss
        data["short_definition"] = _first_entry_attr(entries, "definition")
        data["strongs_number"] = strongs
        data["transliteration"] = transliteration
        connection = self.repository.connection
        data["morphology_explanation"] = morphology_payload(
            connection, occurrence.language, occurrence.morphology_code
        )
        data["contextual_sense"] = contextual_sense_payload(
            connection,
            occurrence.language,
            strongs,
            occurrence.book,
            occurrence.chapter,
            occurrence.verse,
            limit=4,
            definition_limit=1200,
        )
        return WordOccurrence(**{key: value for key, value in data.items() if key != "reference"})


def _unavailable(
    reference: str,
    message: str,
    *,
    translation_id: str | None = None,
    translation_text: str | None = None,
) -> WordStudyResult:
    return WordStudyResult(
        reference=reference,
        status="unavailable",
        translation_id=translation_id,
        translation_text=translation_text,
        message=message,
        confidence=0.0,
    )


def _translation_context(passage: Mapping[str, Any]) -> tuple[str | None, str | None]:
    translation_id = str(
        _first(passage, "translation_id", "translation", "source_translation", "reader_translation")
        or ""
    ).strip()
    translation_text = str(
        _first(passage, "selected_text", "reader_selected_text", "text") or ""
    ).strip()
    return translation_id or None, translation_text or None


def _canonical_book(book: str) -> str:
    if not book:
        return ""
    try:
        return normalize_book_name(book)
    except BibleError:
        return book.strip()


def _no_verse_tokens_message(book: str, chapter: int, verse: int) -> str:
    return (
        f"No deterministic original-language verse-token rows were found for {book} {chapter}:{verse}. "
        "Check BHF_LEXICAL_DATABASE_PATH and rebuild or refresh the lexical SQLite database with verse-token imports."
    )


def _format_targets(targets: list[tuple[str, int, int]]) -> str:
    if not targets:
        return "none"
    return ", ".join(f"{book} {chapter}:{verse}" for book, chapter, verse in targets)


def _coverage_gap_suffix(gaps: list[dict[str, Any]]) -> str:
    if not gaps:
        return ""
    parts: list[str] = []
    for gap in gaps[:4]:
        source = str(gap.get("source") or "source")
        absent = str(gap.get("absent_from") or "pinned source")
        present = str(gap.get("present_in") or "other witness")
        count = int(gap.get("token_count") or 0)
        reason = str(gap.get("reason") or "").strip()
        detail = f"{source} absent from {absent}, present in {present} ({count} tokens)"
        if reason:
            detail += f": {reason}"
        parts.append(detail)
    return " Coverage difference: " + "; ".join(parts) + "."


def _no_equivalent_message(
    book: str,
    chapter: int,
    verse: int,
    gaps: list[dict[str, Any]],
) -> str:
    return (
        f"No verified equivalent original-language token mapping exists for "
        f"{book} {chapter}:{verse}." + _coverage_gap_suffix(gaps)
    )


def _reference_from_passage(passage: Mapping[str, Any]) -> str:
    book = str(passage.get("book") or "").strip()
    chapter = passage.get("chapter")
    verse = passage.get("start_verse") or passage.get("verse")
    if book and chapter and verse:
        return f"{book} {chapter}:{verse}"
    if book and chapter:
        return f"{book} {chapter}"
    return "selected passage"


def _strongs_from_context(passage: Mapping[str, Any], query: str | None) -> str | None:
    explicit = _first(passage, "strongs_number", "strongs", "selected_strongs")
    if explicit:
        return normalize_strongs_number(str(explicit))
    haystack = " ".join(str(value or "") for value in (query, passage.get("selected_text")))
    match = STRONGS_RE.search(haystack)
    return normalize_strongs_number(match.group(0)) if match else None


def _prompt_context(
    *,
    reference: str,
    occurrence: WordOccurrence,
    lexical_range: list[str],
    sources: list[dict[str, Any]],
    max_words: int = 350,
) -> str:
    lines = [
        "LEXICAL CONTEXT",
        f"Reference: {reference}",
        f"Word: {occurrence.surface_form}",
        f"Lemma: {occurrence.lemma}",
    ]
    if occurrence.transliteration:
        lines.append(f"Transliteration: {occurrence.transliteration}")
    if occurrence.strongs_number:
        lines.append(f"Strong's: {occurrence.strongs_number}")
    morphology = _plain_morphology(occurrence.morphology)
    if morphology:
        lines.append(f"Morphology: {morphology}")
    if lexical_range:
        lines.append("Lexical Range:")
        lines.extend(lexical_range[:6])
    lines.append("Guardrails:")
    lines.extend(WORD_STUDY_GUARDRAILS[:5])
    if sources:
        lines.append("Sources:")
        lines.extend(str(source.get("name") or source.get("source") or "") for source in sources[:5])
    words = "\n".join(line for line in lines if line).split()
    if len(words) <= max_words:
        return "\n".join(line for line in lines if line)
    return " ".join(words[:max_words]).rstrip() + " ..."


def _plain_morphology(morphology: Mapping[str, Any]) -> str:
    ordered = (
        "part_of_speech",
        "stem",
        "conjugation",
        "tense",
        "voice",
        "mood",
        "person",
        "gender",
        "number",
        "case",
        "state",
    )
    return ", ".join(str(morphology[key]) for key in ordered if morphology.get(key))


def _source_name(source: Mapping[str, Any]) -> str:
    return str(source.get("name") or source.get("source") or "").strip()


def _sources_for_entries(
    entries: list[LexicalEntry],
    repository_sources: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    source_by_name = {
        _source_name(source): source
        for source in repository_sources
        if _source_name(source)
    }
    output: list[dict[str, Any]] = []
    for entry in entries:
        source = dict(source_by_name.get(entry.source, {}))
        source["name"] = entry.source
        if entry.license:
            source.setdefault("license", entry.license)
        if entry.attribution:
            source.setdefault("attribution", entry.attribution)
        output.append(source)
    return _dedupe_source_dicts(output)


def _with_occurrence_source(
    sources: list[dict[str, Any]],
    occurrence: WordOccurrence,
    repository_sources: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not occurrence.source:
        return sources
    source_by_name = {
        _source_name(source): source
        for source in repository_sources
        if _source_name(source)
    }
    source = dict(source_by_name.get(occurrence.source, {}))
    source["name"] = occurrence.source
    return _dedupe_source_dicts([*sources, source])


def _merge_depth_sources(
    sources: list[dict[str, Any]],
    expanded_depth: Mapping[str, Any],
    morphology_explanation: Mapping[str, Any],
    repository_sources: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    source_by_name = {
        _source_name(source): source
        for source in repository_sources
        if _source_name(source)
    }
    extras: list[dict[str, Any]] = []
    morphology_source = str(morphology_explanation.get("source") or "").strip()
    if morphology_source:
        entry = dict(source_by_name.get(morphology_source, {}))
        entry["name"] = morphology_source
        for key in ("license", "license_url", "attribution", "revision", "source_url"):
            if morphology_explanation.get(key):
                entry.setdefault(key, morphology_explanation.get(key))
        if morphology_explanation.get("source_revision"):
            entry.setdefault("revision", morphology_explanation.get("source_revision"))
        extras.append(entry)
    for item in expanded_depth.get("sources") or []:
        if not isinstance(item, Mapping):
            continue
        name = str(item.get("source") or "").strip()
        if not name:
            continue
        provenance = item.get("provenance") or {}
        entry = dict(source_by_name.get(name, {}))
        entry["name"] = name
        for key in ("license", "license_url", "attribution", "revision", "source_url"):
            if provenance.get(key):
                entry.setdefault(key, provenance.get(key))
        extras.append(entry)
    for item in (expanded_depth.get("contextual_sense") or {}).get("items") or []:
        if not isinstance(item, Mapping):
            continue
        name = str(item.get("source") or "").strip()
        if not name:
            continue
        entry = dict(source_by_name.get(name, {}))
        entry["name"] = name
        for key in ("license", "license_url", "attribution", "source_url"):
            if item.get(key):
                entry.setdefault(key, item.get(key))
        extras.append(entry)
    return _dedupe_source_dicts([*sources, *extras])


def _dedupe_entries(entries: list[LexicalEntry]) -> list[LexicalEntry]:
    output: list[LexicalEntry] = []
    seen: set[tuple[str, str, str | None]] = set()
    for entry in entries:
        key = (entry.source, entry.lemma, entry.strongs_number)
        if key in seen:
            continue
        seen.add(key)
        output.append(entry)
    return output


def _dedupe_source_dicts(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    seen: set[str] = set()
    for source in sources:
        name = str(source.get("name") or source.get("source") or "")
        if not name or name in seen:
            continue
        seen.add(name)
        output.append(source)
    return output


def _normalize_lemma(language: str, value: str) -> str:
    return normalize_script_form(value, language=language)


def _first(mapping: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        value = mapping.get(key)
        if value not in (None, ""):
            return value
    return None


def _first_entry_attr(entries: list[LexicalEntry], attr: str) -> str | None:
    for entry in entries:
        value = getattr(entry, attr, None)
        if value:
            return str(value)
    return None


def _first_gloss(entries: list[LexicalEntry]) -> str | None:
    for entry in entries:
        for gloss in entry.glosses:
            text = str(gloss or "").strip()
            if text:
                return text
        text = str(entry.definition or "").strip()
        if text:
            return text
    return None


def _int_or_none(value: Any) -> int | None:
    try:
        if value in (None, ""):
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


def _unique(values: Any) -> list[str]:
    output: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip()
        key = text.casefold()
        if not text or key in seen:
            continue
        seen.add(key)
        output.append(text)
    return output
