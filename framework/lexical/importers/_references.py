"""Map source citation abbreviations to canonical PLAISIO book references."""

from __future__ import annotations

import re
from typing import Any

# Only unambiguous abbreviations are mapped. Unmapped or deuterocanonical
# references are skipped and reported by the importer instead of being guessed.
_BOOK_ALIASES: dict[str, str] = {
    "gen": "Genesis",
    "exod": "Exodus",
    "exo": "Exodus",
    "lev": "Leviticus",
    "num": "Numbers",
    "deut": "Deuteronomy",
    "deu": "Deuteronomy",
    "josh": "Joshua",
    "jos": "Joshua",
    "judg": "Judges",
    "jugd": "Judges",
    "jdg": "Judges",
    "ju": "Judges",
    "ruth": "Ruth",
    "rut": "Ruth",
    "1sam": "1 Samuel",
    "1sa": "1 Samuel",
    "1s": "1 Samuel",
    "2sam": "2 Samuel",
    "2sa": "2 Samuel",
    "2s": "2 Samuel",
    "1kgs": "1 Kings",
    "1ki": "1 Kings",
    "1k": "1 Kings",
    "ikgs": "1 Kings",
    "2kgs": "2 Kings",
    "2ki": "2 Kings",
    "2k": "2 Kings",
    "1chr": "1 Chronicles",
    "1ch": "1 Chronicles",
    "2chr": "2 Chronicles",
    "2ch": "2 Chronicles",
    "ezra": "Ezra",
    "ezr": "Ezra",
    "erz": "Ezra",
    "neh": "Nehemiah",
    "esth": "Esther",
    "est": "Esther",
    "job": "Job",
    "jb": "Job",
    "ps": "Psalms",
    "psa": "Psalms",
    "pss": "Psalms",
    "psm": "Psalms",
    "ψ": "Psalms",
    "prov": "Proverbs",
    "pro": "Proverbs",
    "eccl": "Ecclesiastes",
    "ecc": "Ecclesiastes",
    "ec": "Ecclesiastes",
    "song": "Song of Songs",
    "sng": "Song of Songs",
    "ct": "Song of Songs",
    "isa": "Isaiah",
    "is": "Isaiah",
    "jer": "Jeremiah",
    "je": "Jeremiah",
    "lam": "Lamentations",
    "la": "Lamentations",
    "ezek": "Ezekiel",
    "eze": "Ezekiel",
    "ezk": "Ezekiel",
    "dan": "Daniel",
    "da": "Daniel",
    "hos": "Hosea",
    "ho": "Hosea",
    "hosea": "Hosea",
    "joel": "Joel",
    "jol": "Joel",
    "amos": "Amos",
    "amo": "Amos",
    "obad": "Obadiah",
    "oba": "Obadiah",
    "jonah": "Jonah",
    "jon": "Jonah",
    "mic": "Micah",
    "nah": "Nahum",
    "nam": "Nahum",
    "hab": "Habakkuk",
    "zeph": "Zephaniah",
    "zep": "Zephaniah",
    "zp": "Zephaniah",
    "hag": "Haggai",
    "zech": "Zechariah",
    "zec": "Zechariah",
    "mal": "Malachi",
    "matt": "Matthew",
    "mat": "Matthew",
    "mrk": "Mark",
    "mark": "Mark",
    "luk": "Luke",
    "luke": "Luke",
    "jhn": "John",
    "john": "John",
    "act": "Acts",
    "acts": "Acts",
    "rom": "Romans",
    "1co": "1 Corinthians",
    "1cor": "1 Corinthians",
    "2co": "2 Corinthians",
    "2cor": "2 Corinthians",
    "gal": "Galatians",
    "eph": "Ephesians",
    "php": "Philippians",
    "phil": "Philippians",
    "col": "Colossians",
    "1th": "1 Thessalonians",
    "2th": "2 Thessalonians",
    "1ti": "1 Timothy",
    "1tim": "1 Timothy",
    "2ti": "2 Timothy",
    "2tim": "2 Timothy",
    "tit": "Titus",
    "phm": "Philemon",
    "heb": "Hebrews",
    "jas": "James",
    "1pe": "1 Peter",
    "1pet": "1 Peter",
    "2pe": "2 Peter",
    "2pet": "2 Peter",
    "1jn": "1 John",
    "1jo": "1 John",
    "2jn": "2 John",
    "2jo": "2 John",
    "3jn": "3 John",
    "3jo": "3 John",
    "jud": "Jude",
    "jude": "Jude",
    "rev": "Revelation",
}

_SINGLE_CHAPTER_BOOKS = {"Obadiah", "Philemon", "2 John", "3 John", "Jude"}
_REF_TOKEN_RE = re.compile(
    r"^\s*(?P<book>[1-4]?[A-Za-zψ]+)\.(?P<rest>.+?)\s*$"
)
_NUM_RE = re.compile(r"^\[?(\d+)(?:\s*[-–]\s*(\d+))?[a-z]?\]?$")


def canonical_book(abbreviation: str) -> str | None:
    raw = str(abbreviation or "").strip().strip(",.;:")
    if not raw:
        return None
    return _BOOK_ALIASES.get(raw.casefold())


def _expand_range(parts: list[tuple[int, int]], start: int, end: int) -> None:
    if end < start:
        start, end = end, start
    if end - start > 60:
        return
    for value in range(start, end + 1):
        parts.append((value, value))


def parse_citation_text(value: str, *, default_book: str | None = None) -> list[dict[str, Any]]:
    """Parse a source citation string into canonical verse rows.

    Supports forms such as ``Ps.23.6``, ``Jude.12``, ``Jhn.21.22, 23``,
    ``1Co.14.10; 15.37``, and ranges such as ``Rom.12.6-8``. Unmapped book
    abbreviations and malformed fragments are ignored.
    """

    raw_value = str(value or "").strip()
    if not raw_value:
        return []
    results: list[dict[str, Any]] = []
    current_book = default_book
    current_chapter: int | None = None

    for segment in raw_value.replace("–", "-").split(";"):
        segment = segment.strip().strip(",.")
        if not segment:
            continue
        match = _REF_TOKEN_RE.match(segment)
        book: str | None = current_book
        rest = segment
        if match:
            normalized = canonical_book(match.group("book"))
            if normalized is None:
                continue
            book = normalized
            current_book = normalized
            rest = match.group("rest").strip()
        if not book:
            continue
        # Drop trailing punctuation and any trailing textual qualifiers.
        rest = rest.strip().strip(".,")
        if not rest:
            continue
        pieces = [piece.strip() for piece in rest.split(",") if piece.strip()]
        for piece in pieces:
            token = piece.strip().strip(".")
            if not token:
                continue
            if "." in token:
                chapter_text, _, verse_text = token.partition(".")
                if not chapter_text.isdigit():
                    continue
                chapter = int(chapter_text)
                num_match = _NUM_RE.match(verse_text.strip())
                if not num_match:
                    continue
                start = int(num_match.group(1))
                end = int(num_match.group(2) or start)
                current_chapter = chapter
            else:
                num_match = _NUM_RE.match(token)
                if not num_match:
                    continue
                start = int(num_match.group(1))
                end = int(num_match.group(2) or start)
                if book in _SINGLE_CHAPTER_BOOKS:
                    chapter = 1
                elif current_chapter is not None:
                    chapter = current_chapter
                else:
                    continue
                current_chapter = chapter
            if start < 1 or end < 1 or chapter < 1:
                continue
            verses: list[tuple[int, int]] = []
            _expand_range(verses, start, end)
            for verse, _ in verses:
                results.append(
                    {
                        "book": book,
                        "chapter": chapter,
                        "verse": verse,
                        "source_reference": raw_value,
                    }
                )
    return results


def parse_bdb_reference(value: str, *, default_book: str | None = None) -> list[dict[str, Any]]:
    """Parse one BDB ``<ref r="...">`` attribute."""

    raw = str(value or "").strip()
    if not raw:
        return []
    cleaned = raw.replace("!", "").replace(":", ".")
    cleaned = re.sub(r"([0-9]+)[a-z]?\b", r"\1", cleaned)
    # Trailing notes after dashes or alternate forms are not exact citations.
    if "!" in raw and raw.endswith(("!a", "!b")):
        cleaned = raw[:-2].replace(":", ".")
    return parse_citation_text(cleaned, default_book=default_book)
