"""PRI5 Scripture mapping helpers.

These helpers reuse the repository Scripture parser and formatter. They keep
explicit speaker references separate from inferred thematic associations and
support canonical chapter, verse-range, cross-chapter, and cross-reference
forms without inventing relationships for unanchored general research.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Iterable, Mapping

from framework.canonical_library.scripture import (
    LEGACY_REFERENCE_BOOKS,
    build_book_alias_lookup,
    format_scripture_reference,
    parse_scripture_reference,
)
from framework.canonical_library.normalization import normalize_alias

from . import errors as E

BOOK_ALIAS_LOOKUP = build_book_alias_lookup([])
EXPLICIT_RELATIONSHIP_TYPES = frozenset({
    "primary_passage",
    "explicit_cross_reference",
    "supporting_scripture",
})
INFERRED_RELATIONSHIP_TYPES = frozenset({
    "literary_theological_connection",
    "comparative_context",
    "interpretive_association",
})
RELATIONSHIP_BASES = frozenset({"explicit", "inferred"})
RELATIONSHIP_ROLES = frozenset({"primary", "related"})


class ScriptureMappingError(ValueError):
    """Structured error for invalid PRI5 Scripture mapping."""

    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            payload["details"] = self.details
        return payload


@dataclass(frozen=True)
class CanonicalReference:
    raw: str
    canonical: str
    book: str
    start_chapter: int | None
    start_verse: int | None
    end_chapter: int | None
    end_verse: int | None


def canonicalize_scripture_reference(value: Any) -> CanonicalReference | None:
    """Parse one Scripture reference and return the canonical repository form."""

    if not isinstance(value, str) or not value.strip():
        return None
    span = parse_scripture_reference(value, book_alias_lookup=BOOK_ALIAS_LOOKUP)
    if span is None:
        return None
    canonical = format_scripture_reference(span)
    return CanonicalReference(
        raw=value,
        canonical=canonical,
        book=span.book,
        start_chapter=span.start_chapter,
        start_verse=span.start_verse,
        end_chapter=span.end_chapter,
        end_verse=span.end_verse,
    )


def _book_aliases(book: str) -> list[str]:
    aliases: list[str] = [book]
    metadata = LEGACY_REFERENCE_BOOKS.get(book)
    if metadata is not None:
        aliases.extend(metadata[2])
    # Keep the longest aliases first so multi-word books win over short forms.
    unique = sorted({alias.strip() for alias in aliases if isinstance(alias, str) and alias.strip()}, key=len, reverse=True)
    return unique


def _alias_pattern(book: str) -> str:
    return "|".join(re.escape(alias) for alias in _book_aliases(book))


def reference_mentioned_in_text(reference: Any, text: Any) -> bool:
    """Return True when a canonical reference appears in text.

    A bare book mention does not satisfy a chapter or verse reference. A partial
    mention with the same book and overlapping chapter satisfies the reference
    term check; it never upgrades an inferred association to explicit.
    """

    parsed = canonicalize_scripture_reference(reference)
    if parsed is None or not isinstance(text, str) or not text.strip():
        return False
    aliases = _alias_pattern(parsed.book)
    if parsed.start_chapter is None:
        return bool(re.search(rf"(?i)(?<![A-Za-z0-9])(?:{aliases})(?![A-Za-z0-9])", text))
    # Match the book alias followed by a chapter number near the alias.
    pattern = rf"(?i)(?<![A-Za-z0-9])(?:{aliases})\s*\.?\s*(?:chapter\s+)?{parsed.start_chapter}\b"
    if re.search(pattern, text):
        return True
    # Also accept a canonical mention list when the writer included a range with
    # punctuation that the direct chapter pattern does not catch.
    for mention in find_scripture_mentions(text):
        if mention.book != parsed.book:
            continue
        target_chapters = _chapters(parsed)
        mention_chapters = _chapters(mention)
        if target_chapters and mention_chapters and set(target_chapters) & set(mention_chapters):
            return True
    return False


def _chapters(reference: CanonicalReference) -> list[int]:
    if reference.start_chapter is None:
        return []
    end = reference.end_chapter if reference.end_chapter is not None else reference.start_chapter
    return list(range(reference.start_chapter, end + 1))


def find_scripture_mentions(text: Any) -> list[CanonicalReference]:
    """Find canonical Scripture references mentioned in free text.

    The parser is reused for every candidate. Duplicate candidates resolve to
    the first canonical spelling. This is a deterministic helper for synthetic
    extraction and grounding checks, not an inspired-reference detector.
    """

    if not isinstance(text, str) or not text.strip():
        return []
    aliases: list[str] = []
    for book in LEGACY_REFERENCE_BOOKS:
        aliases.extend(_book_aliases(book))
    aliases = sorted(set(aliases), key=lambda item: (-len(item), item.casefold()))
    if not aliases:
        return []
    alias_pattern = "|".join(re.escape(alias) for alias in aliases)
    number_pattern = (
        r"\s*\.?\s*"
        r"(?:chapter\s+)?"
        r"(?:\d+"
        r"(?::\d+(?:\s*[-–]\s*\d+(?::\d+)?)?"
        r"|\s*[-–]\s*\d+:?\d*"
        r"|\s*\(\d+\)"
        r")?)"
        r"(?::\d+(?:\s*[-–]\s*\d+)?)?"
    )
    pattern = re.compile(
        rf"(?i)(?<![A-Za-z0-9])(?P<book>{alias_pattern})(?![A-Za-z0-9])(?P<rest>{number_pattern})?",
    )
    results: list[CanonicalReference] = []
    seen: set[str] = set()
    for match in pattern.finditer(text):
        rest = match.group("rest") or ""
        # Free-text extraction requires an actual chapter/verse number so common
        # words that overlap short book aliases (for example "mark") do not
        # become false Scripture mentions. Book-only references remain valid
        # through explicit relationship validation and reference_mentioned_in_text.
        if not re.search(r"\d", rest):
            continue
        candidate = f"{match.group('book')}{rest}".strip()
        # Trim trailing parentheticals or punctuation that the parser will reject.
        candidate = re.sub(r"[\s.,;:()]+$", "", candidate)
        parsed = canonicalize_scripture_reference(candidate)
        if parsed is None:
            continue
        if parsed.canonical in seen:
            continue
        seen.add(parsed.canonical)
        results.append(parsed)
    return results


def relationship_basis_for_type(relationship_type: Any) -> str | None:
    if relationship_type in EXPLICIT_RELATIONSHIP_TYPES:
        return "explicit"
    if relationship_type in INFERRED_RELATIONSHIP_TYPES:
        return "inferred"
    return None


def build_scripture_relationship(
    reference: Any,
    *,
    role: Any,
    relationship_type: Any,
    basis_note: Any,
    relationship_basis: Any | None = None,
    source_locator_id: Any | None = None,
    grounding_status: Any | None = None,
    association_status: Any | None = None,
) -> dict[str, Any]:
    """Build one validated relationship object with explicit/inferred mapping."""

    canonical = canonicalize_scripture_reference(reference)
    if canonical is None:
        raise ScriptureMappingError(
            E.SCRIPTURE_REFERENCE_UNNORMALIZED,
            "Scripture reference is not canonicalizable.",
            reference=reference,
        )
    if role not in RELATIONSHIP_ROLES:
        raise ScriptureMappingError(E.FIELD_VALUE_INVALID, "Invalid relationship role.", role=role)
    expected_basis = relationship_basis_for_type(relationship_type)
    if expected_basis is None:
        raise ScriptureMappingError(
            E.RELATIONSHIP_TYPE_INVALID,
            "Unknown relationship_type.",
            relationship_type=relationship_type,
        )
    basis = relationship_basis if relationship_basis is not None else expected_basis
    if basis not in RELATIONSHIP_BASES:
        raise ScriptureMappingError(E.FIELD_VALUE_INVALID, "Invalid relationship_basis.", relationship_basis=basis)
    if basis != expected_basis:
        raise ScriptureMappingError(
            E.RELATIONSHIP_BASIS_MISMATCH,
            "Explicit and inferred relationship types cannot be swapped.",
            relationship_type=relationship_type,
            relationship_basis=basis,
        )
    if relationship_type == "primary_passage" and role != "primary":
        raise ScriptureMappingError(
            E.RELATIONSHIP_ROLE_MISMATCH,
            "primary_passage requires role 'primary'.",
            role=role,
        )
    if relationship_type != "primary_passage" and role != "related":
        raise ScriptureMappingError(
            E.RELATIONSHIP_ROLE_MISMATCH,
            "Non-primary relationship types require role 'related'.",
            role=role,
        )
    if not isinstance(basis_note, str) or not basis_note.strip():
        raise ScriptureMappingError(
            E.RELATIONSHIP_BASIS_NOTE_REQUIRED,
            "Scripture relationship requires a basis_note.",
        )
    relationship: dict[str, Any] = {
        "reference": canonical.canonical,
        "role": role,
        "relationship_type": relationship_type,
        "relationship_basis": basis,
        "basis_note": basis_note,
    }
    if source_locator_id is not None:
        relationship["source_locator_id"] = source_locator_id
    if grounding_status is not None:
        relationship["grounding_status"] = grounding_status
    if association_status is not None:
        relationship["association_status"] = association_status
    return relationship


def scripture_arrays_from_relationships(relationships: Iterable[Mapping[str, Any]]) -> tuple[list[str], list[str]]:
    primary: list[str] = []
    related: list[str] = []
    for relationship in relationships:
        if not isinstance(relationship, Mapping):
            continue
        reference = relationship.get("reference")
        if not isinstance(reference, str):
            continue
        if relationship.get("role") == "primary" and reference not in primary:
            primary.append(reference)
        elif relationship.get("role") == "related" and reference not in related:
            related.append(reference)
    return primary, related


def mapping_report(observation: Mapping[str, Any]) -> dict[str, Any]:
    """Return a deterministic summary of explicit and inferred mappings."""

    relationships = observation.get("scripture_relationships")
    errors: list[dict[str, Any]] = []
    explicit: list[str] = []
    inferred: list[str] = []
    if not isinstance(relationships, list):
        errors.append({"code": E.FIELD_TYPE_INVALID, "path": "scripture_relationships", "message": "relationships must be an array"})
        relationships = []
    for index, relationship in enumerate(relationships):
        if not isinstance(relationship, Mapping):
            errors.append({"code": E.FIELD_TYPE_INVALID, "path": f"scripture_relationships[{index}]", "message": "relationship must be an object"})
            continue
        reference = relationship.get("reference")
        parsed = canonicalize_scripture_reference(reference)
        if parsed is None:
            errors.append({
                "code": E.SCRIPTURE_REFERENCE_UNNORMALIZED,
                "path": f"scripture_relationships[{index}].reference",
                "message": "relationship reference is not canonicalizable",
            })
            continue
        relationship_type = relationship.get("relationship_type")
        expected_basis = relationship_basis_for_type(relationship_type)
        actual_basis = relationship.get("relationship_basis")
        if expected_basis is None:
            errors.append({"code": E.RELATIONSHIP_TYPE_INVALID, "path": f"scripture_relationships[{index}].relationship_type", "message": "unknown relationship type"})
        elif actual_basis != expected_basis:
            errors.append({"code": E.RELATIONSHIP_BASIS_MISMATCH, "path": f"scripture_relationships[{index}].relationship_basis", "message": "relationship basis does not match type"})
        if actual_basis == "inferred":
            inferred.append(parsed.canonical)
        elif actual_basis == "explicit":
            explicit.append(parsed.canonical)
    return {
        "schema_version": "1.0",
        "valid": not errors,
        "errors": errors,
        "explicit_references": explicit,
        "inferred_references": inferred,
        "relationship_count": len(relationships),
    }


__all__ = [
    "BOOK_ALIAS_LOOKUP",
    "CanonicalReference",
    "EXPLICIT_RELATIONSHIP_TYPES",
    "INFERRED_RELATIONSHIP_TYPES",
    "RELATIONSHIP_BASES",
    "RELATIONSHIP_ROLES",
    "ScriptureMappingError",
    "build_scripture_relationship",
    "canonicalize_scripture_reference",
    "find_scripture_mentions",
    "mapping_report",
    "reference_mentioned_in_text",
    "relationship_basis_for_type",
    "scripture_arrays_from_relationships",
]
