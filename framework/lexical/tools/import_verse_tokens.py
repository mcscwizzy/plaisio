"""Import original-language verse tokens into the standalone lexical database."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sqlite3
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from framework.canonical_library.lexicon_normalization import (
    normalize_lemma_identity,
    normalize_script_form,
    normalize_transliteration as normalize_lexical_transliteration,
)
from framework.canonical_library.lexicon_morphology import decode_morphology

from ..provenance import hash_source_paths
from ..schema import SCHEMA_VERSION, ensure_lexical_schema
from ..service import DEFAULT_LEXICAL_DATABASE_PATH
from .greek_lemma_compat import GreekLemmaClassifier

OSIS_BOOKS = {
    "Gen": "Genesis",
    "Exod": "Exodus",
    "Lev": "Leviticus",
    "Num": "Numbers",
    "Deut": "Deuteronomy",
    "Josh": "Joshua",
    "Judg": "Judges",
    "Ruth": "Ruth",
    "1Sam": "1 Samuel",
    "2Sam": "2 Samuel",
    "1Kgs": "1 Kings",
    "2Kgs": "2 Kings",
    "1Chr": "1 Chronicles",
    "2Chr": "2 Chronicles",
    "Ezra": "Ezra",
    "Neh": "Nehemiah",
    "Esth": "Esther",
    "Job": "Job",
    "Ps": "Psalms",
    "Prov": "Proverbs",
    "Eccl": "Ecclesiastes",
    "Song": "Song of Songs",
    "Isa": "Isaiah",
    "Jer": "Jeremiah",
    "Lam": "Lamentations",
    "Ezek": "Ezekiel",
    "Dan": "Daniel",
    "Hos": "Hosea",
    "Joel": "Joel",
    "Amos": "Amos",
    "Obad": "Obadiah",
    "Jonah": "Jonah",
    "Mic": "Micah",
    "Nah": "Nahum",
    "Hab": "Habakkuk",
    "Zeph": "Zephaniah",
    "Hag": "Haggai",
    "Zech": "Zechariah",
    "Mal": "Malachi",
}

MORPHGNT_BOOKS = {
    "01": "Matthew",
    "02": "Mark",
    "03": "Luke",
    "04": "John",
    "05": "Acts",
    "06": "Romans",
    "07": "1 Corinthians",
    "08": "2 Corinthians",
    "09": "Galatians",
    "10": "Ephesians",
    "11": "Philippians",
    "12": "Colossians",
    "13": "1 Thessalonians",
    "14": "2 Thessalonians",
    "15": "1 Timothy",
    "16": "2 Timothy",
    "17": "Titus",
    "18": "Philemon",
    "19": "Hebrews",
    "20": "James",
    "21": "1 Peter",
    "22": "2 Peter",
    "23": "1 John",
    "24": "2 John",
    "25": "3 John",
    "26": "Jude",
    "27": "Revelation",
}


def import_verse_tokens(
    database_path: str | Path,
    *,
    source: Mapping[str, str],
    verse_words: Iterable[Mapping[str, Any]] = (),
    word_forms: Iterable[Mapping[str, Any]] = (),
    rebuild_tokens: bool = False,
    strict: bool = False,
) -> dict[str, int]:
    database = Path(database_path)
    if not database.is_file():
        raise FileNotFoundError(f"lexical SQLite database not found: {database}")
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    counts = {"verse_words": 0, "word_forms": 0}
    try:
        with connection:
            ensure_token_schema(connection)
            _upsert_source(connection, source)
            if rebuild_tokens:
                connection.execute("DELETE FROM verse_words")
                connection.execute("DELETE FROM word_forms")
            for form in word_forms:
                _insert_word_form(connection, form, source_name=source["name"])
                counts["word_forms"] += 1
            for word in verse_words:
                _insert_verse_word(connection, word, source_name=source["name"])
                counts["verse_words"] += 1
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        if strict:
            from .validate_lexicon import validate_database

            validate_database(database, strict=True)
    finally:
        connection.close()
    return counts


def ensure_token_schema(connection: sqlite3.Connection) -> None:
    ensure_lexical_schema(connection)


def read_tsv(path: str | Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with Path(path).open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, dialect=csv.excel_tab)
        if reader.fieldnames is None:
            raise ValueError(f"TSV token source must include a header row: {path}")
        for index, row in enumerate(reader, start=2):
            clean = {str(key or "").strip(): str(value or "").strip() for key, value in row.items()}
            try:
                rows.append(_record_from_row(clean))
            except ValueError as exc:
                raise ValueError(f"{path}:{index}: {exc}") from exc
    return rows


def read_oshb_osis(path: str | Path) -> list[dict[str, Any]]:
    file_path = Path(path)
    root = ET.parse(file_path).getroot()
    rows: list[dict[str, Any]] = []
    position_by_reference: dict[tuple[str, int, int], int] = {}
    for verse in root.iter(_osis_tag("verse")):
        osis_id = str(verse.attrib.get("osisID") or "")
        match = re.fullmatch(r"([1-3]?[A-Za-z]+)\.(\d+)\.(\d+)", osis_id)
        if not match:
            continue
        osis_book, chapter_text, verse_text = match.groups()
        book = OSIS_BOOKS.get(osis_book, osis_book)
        chapter = int(chapter_text)
        verse_number = int(verse_text)
        key = (book, chapter, verse_number)
        for word in verse.iter(_osis_tag("w")):
            surface = "".join(word.itertext()).strip()
            if not surface:
                continue
            position_by_reference[key] = position_by_reference.get(key, 0) + 1
            strongs = _strongs_from_oshb_lemma(word.attrib.get("lemma"))
            morph = _optional_text(word.attrib.get("morph"))
            rows.append(
                {
                    "book": book,
                    "chapter": chapter,
                    "verse": verse_number,
                    "word_position": position_by_reference[key],
                    "language": _oshb_token_language(morph),
                    "surface_form": surface,
                    "lemma": _optional_text(word.attrib.get("lemma")),
                    "strongs_number": strongs,
                    "morphology_code": _optional_text(word.attrib.get("morph")),
                    "source_word_id": _optional_text(word.attrib.get("id")),
                }
            )
    return rows


def oshb_osis_source_files(path: str | Path) -> list[Path]:
    directory = Path(path)
    if not directory.is_dir():
        raise NotADirectoryError(f"OSHB OSIS directory not found: {directory}")
    return [
        file_path
        for file_path in sorted(directory.glob("*.xml"))
        if file_path.name != "VerseMap.xml"
    ]


def read_oshb_osis_dir(path: str | Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for file_path in oshb_osis_source_files(path):
        rows.extend(read_oshb_osis(file_path))
    return rows


def read_morphgnt(path: str | Path) -> list[dict[str, Any]]:
    file_path = Path(path)
    rows: list[dict[str, Any]] = []
    position_by_reference: dict[tuple[str, int, int], int] = {}
    for line_number, raw_line in enumerate(file_path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) != 7:
            raise ValueError(f"{file_path}:{line_number}: expected 7 MorphGNT columns")
        bcv, part_of_speech, parsing_code, text, word, _normalized, lemma = parts
        match = re.fullmatch(r"(\d{2})(\d{2})(\d{2})", bcv)
        if not match:
            raise ValueError(f"{file_path}:{line_number}: invalid book/chapter/verse code: {bcv}")
        book_code, chapter_text, verse_text = match.groups()
        book = MORPHGNT_BOOKS.get(book_code)
        if not book:
            raise ValueError(f"{file_path}:{line_number}: unsupported MorphGNT book code: {book_code}")
        chapter = int(chapter_text)
        verse = int(verse_text)
        key = (book, chapter, verse)
        position_by_reference[key] = position_by_reference.get(key, 0) + 1
        rows.append(
            {
                "book": book,
                "chapter": chapter,
                "verse": verse,
                "word_position": position_by_reference[key],
                "language": "greek",
                "surface_form": word,
                "lemma": lemma,
                "morphology_code": _morphgnt_morphology_code(part_of_speech, parsing_code),
                "source_word_id": f"{bcv}-{position_by_reference[key]}",
            }
        )
    return rows


def morphgnt_source_files(path: str | Path) -> list[Path]:
    directory = Path(path)
    if not directory.is_dir():
        raise NotADirectoryError(f"MorphGNT directory not found: {directory}")
    return sorted(directory.glob("*-morphgnt.txt"))


def read_morphgnt_dir(path: str | Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for file_path in morphgnt_source_files(path):
        rows.extend(read_morphgnt(file_path))
    return rows


def _insert_word_form(
    connection: sqlite3.Connection,
    row: Mapping[str, Any],
    *,
    source_name: str,
) -> None:
    language = _language(row)
    strongs = _normalize_strongs(row.get("strongs_number"), language)
    source_lemma = _optional_text(row.get("lemma")) or ""
    (
        lemma,
        effective_source_lemma,
        dictionary_lemma,
        transliteration,
        entry_id,
        entry_language,
        compatibility,
        rejected_reason,
    ) = _identity_metadata(connection, language, strongs, source_lemma)
    if rejected_reason:
        strongs = None
    surface = _required_text(row, "surface_form")
    morphology_code = _optional_text(row.get("morphology_code"))
    morphology = _morphology(row, language, morphology_code)
    status, reason = _resolution_fields(
        language,
        strongs,
        entry_id,
        entry_language,
        source_lemma,
        morphology_code,
    )
    if rejected_reason:
        status, reason = "source_gap", rejected_reason
    connection.execute(
        """
        INSERT INTO word_forms (
            language, surface_form, normalized_form, lemma, normalized_lemma,
            normalized_lemma_exact, transliteration, normalized_transliteration,
            strongs_number, morphology_code, morphology_json, lexicon_entry_id,
            source, source_word_id, strongs_source, resolution_status,
            resolution_reason, source_lemma, dictionary_lemma, lemma_compatibility
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(source, source_word_id) DO UPDATE SET
            language = excluded.language,
            surface_form = excluded.surface_form,
            normalized_form = excluded.normalized_form,
            lemma = excluded.lemma,
            normalized_lemma = excluded.normalized_lemma,
            normalized_lemma_exact = excluded.normalized_lemma_exact,
            transliteration = excluded.transliteration,
            normalized_transliteration = excluded.normalized_transliteration,
            strongs_number = excluded.strongs_number,
            morphology_code = excluded.morphology_code,
            morphology_json = excluded.morphology_json,
            lexicon_entry_id = excluded.lexicon_entry_id,
            strongs_source = excluded.strongs_source,
            resolution_status = excluded.resolution_status,
            resolution_reason = excluded.resolution_reason,
            source_lemma = excluded.source_lemma,
            dictionary_lemma = excluded.dictionary_lemma,
            lemma_compatibility = excluded.lemma_compatibility
        """,
        (
            language,
            surface,
            _normalize_form(surface, language=language),
            lemma,
            _normalize_form(lemma, language=language),
            _normalize_identity(lemma, language=language),
            _optional_text(row.get("transliteration")) or transliteration,
            _normalize_transliteration(row.get("transliteration") or transliteration),
            strongs,
            morphology_code,
            json.dumps(morphology, sort_keys=True, ensure_ascii=False, separators=(",", ":")),
            entry_id,
            source_name,
            _optional_text(row.get("source_word_id")),
            source_name if strongs else None,
            status,
            reason,
            effective_source_lemma,
            dictionary_lemma,
            compatibility,
        ),
    )


def _insert_verse_word(
    connection: sqlite3.Connection,
    row: Mapping[str, Any],
    *,
    source_name: str,
) -> None:
    language = _language(row)
    strongs = _normalize_strongs(row.get("strongs_number"), language)
    source_lemma = _optional_text(row.get("lemma")) or ""
    (
        lemma,
        effective_source_lemma,
        dictionary_lemma,
        transliteration,
        entry_id,
        entry_language,
        compatibility,
        rejected_reason,
    ) = _identity_metadata(connection, language, strongs, source_lemma)
    if rejected_reason:
        strongs = None
    surface = _required_text(row, "surface_form")
    morphology_code = _optional_text(row.get("morphology_code"))
    morphology = _morphology(row, language, morphology_code)
    status, reason = _resolution_fields(
        language,
        strongs,
        entry_id,
        entry_language,
        source_lemma,
        morphology_code,
    )
    if rejected_reason:
        status, reason = "source_gap", rejected_reason
    connection.execute(
        """
        INSERT INTO verse_words (
            book, chapter, verse, word_position, source_word_id, language,
            surface_form, normalized_form, lemma, normalized_lemma,
            normalized_lemma_exact, transliteration, normalized_transliteration,
            strongs_number, morphology_code, morphology_json, lexicon_entry_id,
            source, strongs_source, resolution_status, resolution_reason,
            source_lemma, dictionary_lemma, lemma_compatibility
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(book, chapter, verse, word_position, language) DO UPDATE SET
            source_word_id = excluded.source_word_id,
            surface_form = excluded.surface_form,
            normalized_form = excluded.normalized_form,
            lemma = excluded.lemma,
            normalized_lemma = excluded.normalized_lemma,
            normalized_lemma_exact = excluded.normalized_lemma_exact,
            transliteration = excluded.transliteration,
            normalized_transliteration = excluded.normalized_transliteration,
            strongs_number = excluded.strongs_number,
            morphology_code = excluded.morphology_code,
            morphology_json = excluded.morphology_json,
            lexicon_entry_id = excluded.lexicon_entry_id,
            source = excluded.source,
            strongs_source = excluded.strongs_source,
            resolution_status = excluded.resolution_status,
            resolution_reason = excluded.resolution_reason,
            source_lemma = excluded.source_lemma,
            dictionary_lemma = excluded.dictionary_lemma,
            lemma_compatibility = excluded.lemma_compatibility
        """,
        (
            _required_text(row, "book"),
            int(row.get("chapter") or 0),
            int(row.get("verse") or 0),
            int(row.get("word_position") or 0),
            _optional_text(row.get("source_word_id")),
            language,
            surface,
            _normalize_form(surface, language=language),
            lemma,
            _normalize_form(lemma, language=language),
            _normalize_identity(lemma, language=language),
            _optional_text(row.get("transliteration")) or transliteration,
            _normalize_transliteration(row.get("transliteration") or transliteration),
            strongs,
            morphology_code,
            json.dumps(morphology, sort_keys=True, ensure_ascii=False, separators=(",", ":")),
            entry_id,
            source_name,
            source_name if strongs else None,
            status,
            reason,
            effective_source_lemma,
            dictionary_lemma,
            compatibility,
        ),
    )


def _upsert_source(connection: sqlite3.Connection, source: Mapping[str, str]) -> None:
    now = datetime.now(timezone.utc).isoformat()
    name = _required_text(source, "name")
    license_name = _required_text(source, "license")
    attribution = _required_text(source, "attribution")
    source_url = str(source.get("source_url") or source.get("repository_url") or "")
    revision = _required_text(source, "revision")
    source_file = str(source.get("source_file") or "")
    content_hash = str(source.get("content_hash") or "").strip()
    if not content_hash:
        content_hash = hashlib.sha256(
            "\0".join((name, revision, license_name, attribution)).encode("utf-8")
        ).hexdigest()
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
            name,
            license_name,
            attribution,
            source_url,
            revision,
            now,
            source_file,
            str(
                source.get("license_url")
                or source_url
                or "not_recorded_local_or_fixture_source"
            ),
            str(source.get("redistribution_status") or "local_or_fixture_source"),
            content_hash,
            str(source.get("retrieved_at") or now),
        ),
    )


def _lookup_entry(
    connection: sqlite3.Connection,
    language: str,
    strongs: str | None,
    source_lemma: str,
) -> sqlite3.Row | None:
    row = None
    if strongs:
        row = connection.execute(
            """
            SELECT id, lemma, transliteration, language
            FROM lexical_entries
            WHERE language = ? AND strongs_number = ?
            ORDER BY source, id
            LIMIT 1
            """,
            (language, strongs),
        ).fetchone()
        if row is None:
            # Strong's identifiers are unique across the Hebrew/Aramaic H range,
            # so a shared proper-name entry can still resolve by its identifier.
            row = connection.execute(
                """
                SELECT id, lemma, transliteration, language
                FROM lexical_entries
                WHERE strongs_number = ?
                ORDER BY source, id
                LIMIT 1
                """,
                (strongs,),
            ).fetchone()
    if row is None and source_lemma:
        identity = _normalize_identity(source_lemma, language=language)
        if identity:
            matches = connection.execute(
                """
                SELECT id, lemma, transliteration, language
                FROM lexical_entries
                WHERE language = ? AND normalized_lemma_exact = ?
                ORDER BY source, id
                LIMIT 2
                """,
                (language, identity),
            ).fetchall()
            if len(matches) == 1:
                row = matches[0]
    return row


def _identity_metadata(
    connection: sqlite3.Connection,
    language: str,
    strongs: str | None,
    source_lemma: str,
) -> tuple[str, str, str | None, str | None, int | None, str | None, str, str | None]:
    """Return display/search identity, source lemma, and dictionary entry identity."""

    row = _lookup_entry(connection, language, strongs, source_lemma)
    entry_id = int(row["id"]) if row else None
    entry_lemma = str(row["lemma"]) if row else None
    transliteration = _optional_text(row["transliteration"]) if row else None
    entry_language = str(row["language"]) if row else None
    compatibility = ""
    rejected_reason: str | None = None
    if row and language == "greek":
        classifier = GreekLemmaClassifier()
        result = classifier.classify_mapping(source_lemma, strongs or "", entry_lemma or "")
        compatibility = result.classification
        if not result.accepted:
            rejected_reason = (
                f"incompatible_strongs_mapping:{strongs}:{source_lemma}->{entry_lemma}:"
                f"{result.classification}"
            )
            entry_id = None
            entry_lemma = None
            transliteration = None
            entry_language = None
    elif row:
        if _normalize_identity(source_lemma, language=language) == _normalize_identity(
            entry_lemma or "", language=language
        ):
            compatibility = "exact"
        elif _normalize_form(source_lemma, language=language) == _normalize_form(
            entry_lemma or "", language=language
        ):
            compatibility = "normalized_script"
        elif strongs and any(character.isdigit() for character in source_lemma):
            compatibility = "strongs_coded_source_lemma"
        else:
            compatibility = "source_strongs_entry"

    if language == "greek":
        display_lemma = source_lemma or entry_lemma or strongs or ""
    else:
        display_lemma = entry_lemma or source_lemma or strongs or ""
    if not display_lemma:
        raise ValueError("token row must include lemma or Strong's number")
    # Keep the raw source lemma even when it is a Strong's-coded OSHB value or
    # an inflection. It is never replaced by the dictionary headword.
    effective_source_lemma = source_lemma or display_lemma
    dictionary_lemma = entry_lemma if entry_id is not None else None
    return (
        display_lemma,
        effective_source_lemma,
        dictionary_lemma,
        transliteration,
        entry_id,
        entry_language,
        compatibility,
        rejected_reason,
    )


_PREFIX_LEMMA_TOKENS = {
    "l", "b", "m", "k", "c", "d", "s", "i", "w", "h", "a",
}


def _resolution_fields(
    language: str,
    strongs: str | None,
    entry_id: int | None,
    entry_language: str | None,
    lemma: object,
    morphology_code: str | None,
) -> tuple[str, str | None]:
    if entry_id is not None:
        if entry_language and entry_language != language:
            return "resolved", f"shared_strongs_entry_language:{entry_language}"
        return "resolved", None
    if strongs:
        return "source_gap", f"strongs_not_in_dictionary:{strongs}"
    lemma_text = str(lemma or "").strip()
    parts = [part.strip().lower() for part in lemma_text.split("/") if part.strip()]
    is_prefix_lemma = bool(parts) and all(part in _PREFIX_LEMMA_TOKENS for part in parts)
    if is_prefix_lemma:
        return "prefix_or_particle", f"prefix_token_without_strongs:{lemma_text}"
    morph = str(morphology_code or "").strip()
    if morph and "/" in morph:
        return "prefix_or_particle", f"segmented_token_without_strongs:{lemma_text}"
    return "source_gap", f"no_matching_entry:{lemma_text or 'unknown'}"


def _record_from_row(row: Mapping[str, str]) -> dict[str, Any]:
    language = _optional_text(row.get("language")) or _language_from_strongs(row.get("strongs_number") or row.get("strongs"))
    if not language:
        raise ValueError("row missing language or prefixed Strong's number")
    record = {
        "language": language,
        "surface_form": _required_any(row, "surface_form", "form", "word"),
        "lemma": _optional_first(row, "lemma", "normalized_lemma"),
        "transliteration": _optional_first(row, "transliteration", "xlit"),
        "strongs_number": _optional_first(row, "strongs_number", "strongs"),
        "morphology_code": _optional_first(row, "morphology_code", "morph", "parse"),
        "source_word_id": _optional_first(row, "source_word_id", "word_id", "id"),
    }
    if _optional_text(row.get("book")):
        record.update(
            {
                "book": _required_any(row, "book"),
                "chapter": int(_required_any(row, "chapter")),
                "verse": int(_required_any(row, "verse")),
                "word_position": int(_required_any(row, "word_position", "position")),
            }
        )
    if _optional_text(row.get("morphology_json")):
        parsed = json.loads(str(row["morphology_json"]))
        if not isinstance(parsed, Mapping):
            raise ValueError("morphology_json must be a JSON object")
        record["morphology"] = dict(parsed)
    return record


def _morphology(row: Mapping[str, Any], language: str, morphology_code: str | None) -> dict[str, Any]:
    raw = row.get("morphology")
    if isinstance(raw, Mapping):
        return dict(raw)
    return decode_morphology(language, morphology_code)


def _morphgnt_morphology_code(part_of_speech: str, parsing_code: str) -> str:
    pos = str(part_of_speech or "").strip()
    parsing = str(parsing_code or "").strip()
    if not pos:
        return parsing
    if not parsing or set(parsing) == {"-"}:
        return pos
    if pos.startswith("V"):
        return f"{pos}{parsing}"
    nominal = parsing.strip("-")
    return f"{pos}{nominal}" if nominal else pos


def _strongs_from_oshb_lemma(value: object) -> str | None:
    parts = [part.strip() for part in str(value or "").split("/") if part.strip()]
    for part in reversed(parts):
        match = re.search(r"(\d+)", part)
        if match:
            return f"H{int(match.group(1))}"
    return None


def _language(row: Mapping[str, Any]) -> str:
    language = _optional_text(row.get("language")) or _language_from_strongs(row.get("strongs_number"))
    if language not in {"hebrew", "greek", "aramaic"}:
        raise ValueError("language must be hebrew, greek, or aramaic")
    return language


def _language_from_strongs(value: object) -> str | None:
    raw = str(value or "").strip().upper()
    if raw.startswith("H"):
        return "hebrew"
    if raw.startswith("G"):
        return "greek"
    return None


def _oshb_token_language(morphology_code: str | None) -> str:
    """OSHB prefixes each morphology code with H (Hebrew) or A (Aramaic)."""

    return "aramaic" if str(morphology_code or "").strip().startswith("A") else "hebrew"


def _normalize_strongs(value: object, language: str) -> str | None:
    raw = str(value or "").strip().upper()
    if not raw:
        return None
    match = re.fullmatch(r"([HG])?\s*0*([0-9]+)[A-Z]?", raw)
    if not match:
        return raw
    prefix, digits = match.groups()
    expected = "H" if language in {"hebrew", "aramaic"} else "G"
    if prefix and prefix != expected:
        raise ValueError(f"Strong's prefix {prefix} does not match language {language}")
    return f"{expected}{int(digits)}"


def _normalize_form(value: object, *, language: str) -> str:
    return normalize_script_form(str(value or ""), language=language)


def _normalize_identity(value: object, *, language: str) -> str:
    return normalize_lemma_identity(str(value or ""), language=language)


def _normalize_transliteration(value: object) -> str | None:
    if not value:
        return None
    return normalize_lexical_transliteration(value) or None


def _osis_tag(name: str) -> str:
    return f"{{http://www.bibletechnologies.net/2003/OSIS/namespace}}{name}"


def _required_any(row: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        value = _optional_text(row.get(key))
        if value:
            return value
    raise ValueError("required token field missing: " + " or ".join(keys))


def _optional_first(row: Mapping[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = _optional_text(row.get(key))
        if value:
            return value
    return None


def _required_text(row: Mapping[str, Any], key: str) -> str:
    value = _optional_text(row.get(key))
    if not value:
        raise ValueError(f"required token field missing: {key}")
    return value


def _optional_text(value: object) -> str | None:
    text = str(value or "").strip()
    return text or None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=Path(DEFAULT_LEXICAL_DATABASE_PATH))
    parser.add_argument("--verse-words-tsv", action="append", default=[], type=Path)
    parser.add_argument("--word-forms-tsv", action="append", default=[], type=Path)
    parser.add_argument("--oshb-osis", action="append", default=[], type=Path)
    parser.add_argument("--oshb-osis-dir", action="append", default=[], type=Path)
    parser.add_argument("--morphgnt", action="append", default=[], type=Path)
    parser.add_argument("--morphgnt-dir", action="append", default=[], type=Path)
    parser.add_argument("--source-name", required=True)
    parser.add_argument("--source-url", default="")
    parser.add_argument("--revision", required=True)
    parser.add_argument("--license", required=True)
    parser.add_argument("--license-url", default="")
    parser.add_argument("--redistribution-status", default="")
    parser.add_argument("--attribution", required=True)
    parser.add_argument("--rebuild-tokens", action="store_true")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail after import if tokens do not resolve to lexical entries or have malformed morphology data.",
    )
    args = parser.parse_args(argv)

    verse_words: list[dict[str, Any]] = []
    word_forms: list[dict[str, Any]] = []
    source_files: list[str] = []
    for path in args.verse_words_tsv:
        verse_words.extend(read_tsv(path))
        source_files.append(str(path))
    for path in args.word_forms_tsv:
        word_forms.extend(read_tsv(path))
        source_files.append(str(path))
    for path in args.oshb_osis:
        verse_words.extend(read_oshb_osis(path))
        source_files.append(str(path))
    for path in args.oshb_osis_dir:
        verse_words.extend(read_oshb_osis_dir(path))
        source_files.extend(str(file_path) for file_path in oshb_osis_source_files(path))
    for path in args.morphgnt:
        verse_words.extend(read_morphgnt(path))
        source_files.append(str(path))
    for path in args.morphgnt_dir:
        verse_words.extend(read_morphgnt_dir(path))
        source_files.extend(str(file_path) for file_path in morphgnt_source_files(path))

    counts = import_verse_tokens(
        args.database,
        source={
            "name": args.source_name,
            "source_url": args.source_url,
            "revision": args.revision,
            "license": args.license,
            "license_url": args.license_url,
            "redistribution_status": args.redistribution_status,
            "attribution": args.attribution,
            "source_file": ";".join(source_files),
            "content_hash": hash_source_paths(source_files),
        },
        verse_words=verse_words,
        word_forms=word_forms,
        rebuild_tokens=args.rebuild_tokens,
        strict=args.strict,
    )
    print("Imported verse token data.")
    print(f"Verse words: {counts['verse_words']}")
    print(f"Word forms: {counts['word_forms']}")
    print(f"Database: {args.database}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
