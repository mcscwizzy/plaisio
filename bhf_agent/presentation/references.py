"""Small Scripture-reference helpers shared by evidence and ranking."""

from __future__ import annotations

from functools import lru_cache

from framework.canonical_library.scripture import (
    build_book_alias_lookup,
    format_scripture_reference,
    parse_scripture_references,
    scripture_reference_overlaps,
)


_BOOK_ALIASES = build_book_alias_lookup(())


@lru_cache(maxsize=32768)
def _parse_standard_references(value: str) -> tuple:
    return tuple(parse_scripture_references(value, book_alias_lookup=_BOOK_ALIASES))


def standard_reference_spans(reference: str) -> tuple:
    """Return cached parsed spans for a reference using the standard aliases."""

    return _parse_standard_references(str(reference or ""))


@lru_cache(maxsize=32768)
def _normalized_standard_anchors(value: str) -> tuple[str, ...]:
    """Return cached canonical anchor labels for one reference string."""

    return tuple(
        dict.fromkeys(
            format_scripture_reference(span)
            for span in _parse_standard_references(str(value or ""))
        )
    )


def normalized_scripture_anchors(value: str) -> tuple[str, ...]:
    return _normalized_standard_anchors(str(value or ""))


@lru_cache(maxsize=32768)
def _references_overlap_normalized(left: str, right: str) -> bool:
    left_spans = _parse_standard_references(left)
    right_spans = _parse_standard_references(right)
    return any(
        scripture_reference_overlaps(left_span, right_span)
        for left_span in left_spans
        for right_span in right_spans
    )


def references_overlap(left: str, right: str) -> bool:
    return _references_overlap_normalized(str(left or ""), str(right or ""))


def reference_distance(target: str, anchor: str) -> int | None:
    """Return a coarse verse distance; different books are not comparable."""

    target_spans = _parse_standard_references(str(target or ""))
    anchor_spans = _parse_standard_references(str(anchor or ""))
    distances: list[int] = []
    for target_span in target_spans:
        for anchor_span in anchor_spans:
            if target_span.book.casefold() != anchor_span.book.casefold():
                continue
            if target_span.start_chapter is None or anchor_span.start_chapter is None:
                distances.append(10_000)
            elif target_span.start_chapter != anchor_span.start_chapter:
                distances.append(abs(target_span.start_chapter - anchor_span.start_chapter) * 100)
            else:
                target_verse = target_span.start_verse or 1
                anchor_verse = anchor_span.start_verse or 1
                distances.append(abs(target_verse - anchor_verse))
    return min(distances) if distances else None


@lru_cache(maxsize=32768)
def _anchor_specificity_normalized(reference: str) -> str:
    spans = _parse_standard_references(reference)
    if not spans:
        return "unknown"
    if any(span.start_verse is not None for span in spans):
        return "verse"
    if any(span.start_chapter is not None for span in spans):
        return "chapter"
    return "book"


def anchor_specificity(reference: str) -> str:
    return _anchor_specificity_normalized(str(reference or ""))
