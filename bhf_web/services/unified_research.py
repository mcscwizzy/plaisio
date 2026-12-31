"""Read-only aggregation over the existing PLAISIO research adapters."""

from __future__ import annotations

import base64
import gc
import hashlib
import json
import re
import threading
from bisect import bisect_right
from copy import deepcopy
from collections import Counter
from collections.abc import Mapping
from functools import wraps
from pathlib import Path
from typing import Any

from bhf_agent.archaeology_service import ArchaeologyService
from bhf_agent.db.connection import study_connection_scope
from bhf_agent.presentation.references import standard_reference_spans
from bhf_agent.study_db import study_database_signature
from framework.canonical_library.normalization import normalize_alias
from framework.canonical_library.scripture import scripture_reference_overlaps

from ..map_service import get_biblical_place_markers, get_map_routes
from .naked_bible import passage_observations as public_passage_observations
from .naked_bible import public_beta_signature, public_observations
from . import podcast_public
from .naked_bible_editorial_preview import (
    COLLECTIONS,
    collection_observations,
    passage_observations as preview_passage_observations,
    preview_observations,
)
from .narrative_explorer import NarrativeExplorerService
from .research_subjects import (
    LANGUAGE_TYPES,
    SUBJECTS,
    SUBJECT_LABELS,
    canonical_subject_context,
    canonical_subjects,
    naked_bible_subjects,
)


PUBLIC_COLLECTIONS = {"community_review": "Community Review"}
ALL_COLLECTION_SCOPES = set(COLLECTIONS) | set(PUBLIC_COLLECTIONS)

SOURCE_LABELS = {
    "canonical_knowledge_library": "Canonical Knowledge Library",
    "archaeology": "Archaeology collection",
    "biblical_geography": "Biblical Geography",
    "naked_bible_podcast": "Naked Bible Podcast",
}


def _source_label_map() -> dict[str, str]:
    labels = dict(SOURCE_LABELS)
    try:
        for descriptor in podcast_public.snapshot().descriptors:
            labels[descriptor.source_id] = descriptor.label
    except Exception:  # noqa: BLE001 - keep static labels if public source metadata is unavailable
        pass
    return labels


def _source_label(source_id: str) -> str:
    return _source_label_map().get(source_id, source_id)
_SECTION_TO_SUBJECT = {subject_id: subject_id for subject_id, _label in SUBJECTS}
_LANGUAGE_TYPES = LANGUAGE_TYPES
_canonical_subjects = canonical_subjects
_naked_bible_subjects = naked_bible_subjects
_PASSAGE_SOURCES = {
    "ckl": "canonical_knowledge_library",
    "archaeology": "archaeology",
    "maps": "biblical_geography",
}


class UnifiedResearchError(ValueError):
    """A malformed or incompatible library query."""


def _request_scope(method):
    @wraps(method)
    def wrapper(*args, **kwargs):
        with study_connection_scope():
            return method(*args, **kwargs)

    return wrapper


_MISSING = object()


class _CompactCatalogueRecord:
    """Compact index row that hydrates the canonical record on demand."""

    __slots__ = (
        "record_identity", "id", "source_id", "source_label",
        "evidence_classification", "references", "subject_ids", "collection",
        "review_status", "content_status", "publication_status",
        "community_review", "community_review_collection",
        "_kind", "_observation", "_source",
    )

    def __init__(
        self,
        *,
        record_identity: str,
        record_id: str,
        source_id: str,
        source_label: str,
        evidence_classification: str,
        references: tuple[str, ...],
        subject_ids: tuple[str, ...],
        collection: str,
        review_status: Any,
        content_status: Any,
        publication_status: Any,
        community_review: bool,
        community_review_collection: Any,
        kind: str,
        observation: Mapping[str, Any],
        source: Any = None,
    ) -> None:
        self.record_identity = record_identity
        self.id = record_id
        self.source_id = source_id
        self.source_label = source_label
        self.evidence_classification = evidence_classification
        self.references = references
        self.subject_ids = subject_ids
        self.collection = collection
        self.review_status = review_status
        self.content_status = content_status
        self.publication_status = publication_status
        self.community_review = community_review
        self.community_review_collection = community_review_collection
        self._kind = kind
        self._observation = observation
        self._source = source

    def materialize(self) -> dict[str, Any]:
        if self._kind == "podcast_public":
            return _from_podcast_public(self._observation, source=self._source)
        return _from_naked_bible(self._observation, editorial=False)

    def get(self, key: str, default: Any = None) -> Any:
        value = getattr(self, key, _MISSING)
        return default if value is _MISSING else value

    def __getitem__(self, key: str) -> Any:
        value = getattr(self, key, _MISSING)
        if value is _MISSING:
            raise KeyError(key)
        return value

    def __contains__(self, key: str) -> bool:
        return hasattr(self, key)


def _materialize_catalogue_row(row: Any) -> dict[str, Any]:
    if isinstance(row, _CompactCatalogueRecord):
        return row.materialize()
    return row


class _MaterializedRecordView:
    """Read-only list-like view that hydrates compact rows on access."""

    __slots__ = ("_rows",)

    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def __len__(self) -> int:
        return len(self._rows)

    def __getitem__(self, index: Any) -> Any:
        if isinstance(index, slice):
            return [_materialize_catalogue_row(row) for row in self._rows[index]]
        return _materialize_catalogue_row(self._rows[index])

    def __iter__(self):
        for row in self._rows:
            yield _materialize_catalogue_row(row)


class _CompactFieldPool:
    """Share repeated immutable index fields across compact rows."""

    __slots__ = ("tuples", "strings")

    def __init__(self) -> None:
        self.tuples: dict[tuple[Any, ...], tuple[Any, ...]] = {}
        self.strings: dict[str, str] = {}

    def intern_tuple(self, values: Any) -> tuple[Any, ...]:
        key = tuple(values)
        existing = self.tuples.get(key)
        if existing is None:
            self.tuples[key] = key
            return key
        return existing

    def intern_string(self, value: Any) -> Any:
        if not isinstance(value, str) or not value:
            return value
        existing = self.strings.get(value)
        if existing is None:
            self.strings[value] = value
            return value
        return existing


def _compact_catalogue_row(
    record: Mapping[str, Any],
    *,
    kind: str,
    observation: Mapping[str, Any],
    source: Any,
    pool: _CompactFieldPool,
) -> _CompactCatalogueRecord:
    references: list[str] = []
    for anchor in record.get("references", []):
        reference = anchor.get("reference") if isinstance(anchor, Mapping) else anchor
        references.append(str(reference or ""))
    return _CompactCatalogueRecord(
        record_identity=str(record.get("record_identity") or ""),
        record_id=str(record.get("id") or ""),
        source_id=str(record.get("source_id") or ""),
        source_label=str(record.get("source_label") or ""),
        evidence_classification=pool.intern_string(record.get("evidence_classification") or ""),
        references=pool.intern_tuple(references),
        subject_ids=pool.intern_tuple(record.get("subject_ids", ())),
        collection=pool.intern_string(record.get("collection") or ""),
        review_status=pool.intern_string(record.get("review_status")),
        content_status=pool.intern_string(record.get("content_status")),
        publication_status=pool.intern_string(record.get("publication_status")),
        community_review=record.get("community_review") is True,
        community_review_collection=record.get("community_review_collection"),
        kind=kind,
        observation=observation,
        source=source,
    )


def _compact_podcast_row(observation: Mapping[str, Any], source: Any, pool: _CompactFieldPool) -> _CompactCatalogueRecord:
    record = _from_podcast_public(observation, source=source)
    return _compact_catalogue_row(record, kind="podcast_public", observation=observation, source=source, pool=pool)


def _compact_naked_row(observation: Mapping[str, Any], pool: _CompactFieldPool) -> _CompactCatalogueRecord:
    record = _from_naked_bible(observation, editorial=False)
    return _compact_catalogue_row(record, kind="naked_bible", observation=observation, source=None, pool=pool)


def _collect_searchable_parts(record: Mapping[str, Any]) -> set[str]:
    """Collect unique searchable token parts without recursive helper overhead."""
    parts: set[str] = set()
    add = parts.add
    stack: list[Any] = [
        value for key, value in record.items()
        if key not in {"navigation", "draft_only"}
    ]
    while stack:
        value = stack.pop()
        value_type = type(value)
        if value_type is str:
            add(value)
        elif value_type is dict:
            stack.extend(value.values())
        elif value_type is list or value_type is tuple:
            stack.extend(value)
        elif value_type is set:
            stack.extend(value)
        elif isinstance(value, Mapping):
            stack.extend(value.values())
        elif isinstance(value, (list, tuple, set)):
            stack.extend(value)
        elif value is None:
            add("")
        else:
            add(str(value))
    return parts


def _add_searchable_values(parts: set[str], value: Any) -> None:
    if type(value) is str:
        parts.add(value)
        return
    value_type = type(value)
    if value is None:
        parts.add("")
        return
    if value_type is dict:
        stack: list[Any] = list(value.values())
    elif value_type is list or value_type is tuple or value_type is set:
        stack = list(value)
    elif isinstance(value, Mapping):
        stack = list(value.values())
    elif isinstance(value, (list, tuple, set)):
        stack = list(value)
    else:
        parts.add(str(value))
        return
    while stack:
        current = stack.pop()
        current_type = type(current)
        if current_type is str:
            parts.add(current)
        elif current_type is dict:
            stack.extend(current.values())
        elif current_type is list or current_type is tuple or current_type is set:
            stack.extend(current)
        elif isinstance(current, Mapping):
            stack.extend(current.values())
        elif isinstance(current, (list, tuple, set)):
            stack.extend(current)
        elif current is None:
            parts.add("")
        else:
            parts.add(str(current))


def _add_normalized_reference_parts(parts: set[str], values: Any) -> int:
    """Mirror ``_normalize_references`` values without allocating entries."""
    if not isinstance(values, (list, tuple)):
        return 0
    seen: set[tuple[str, str, str]] = set()
    count = 0
    for value in values:
        data = value if type(value) is dict else value if isinstance(value, Mapping) else _as_mapping(value)
        reference = (
            str(data.get("reference") or data.get("scripture_reference") or "").strip()
            if data else str(value or "").strip()
        )
        relationship = (
            str(data.get("relationship") or data.get("relationship_type") or "").strip()
            if data else ""
        )
        if not reference:
            continue
        signature = (reference, relationship, str(data.get("scope") or "") if data else "")
        if signature in seen:
            continue
        seen.add(signature)
        count += 1
        parts.add(reference)
        if relationship:
            parts.add(relationship)
        if data:
            scope_value = data.get("relationship_scope") or data.get("scope")
            if scope_value:
                _add_searchable_values(parts, scope_value)
            for key in (
                "notes",
                "association_status",
                "review_label",
                "grounding_status",
                "relationship_basis",
                "reference_role",
            ):
                entry = data.get(key)
                if entry:
                    _add_searchable_values(parts, entry)
    return count


def _podcast_public_searchable_parts(item: Mapping[str, Any], source: Any) -> set[str]:
    parts: set[str] = set()
    add = parts.add
    speaker = item.get("speaker") if isinstance(item.get("speaker"), Mapping) else {}
    locators = item.get("source_locators") if isinstance(item.get("source_locators"), list) else []
    relationships = (
        item.get("scripture_relationships")
        if isinstance(item.get("scripture_relationships"), list) else []
    )
    seen_references: set[tuple[str, str]] = set()
    built_reference_entry = False
    for relationship in relationships:
        if not isinstance(relationship, Mapping):
            continue
        built_reference_entry = True
        reference = str(relationship.get("reference") or "").strip()
        relation = str(relationship.get("relationship_type") or "").strip()
        if not reference:
            continue
        signature = (reference, relation)
        if signature in seen_references:
            continue
        seen_references.add(signature)
        add(reference)
        if relation:
            add(relation)
        basis = str(relationship.get("relationship_basis") or "")
        if basis:
            add(basis)
        role = str(relationship.get("role") or "")
        if role:
            add(role)
    if not built_reference_entry:
        for role_key, relationship_type in (
            ("primary_scripture_references", "primary_passage"),
            ("related_scripture_references", "supporting_scripture"),
        ):
            for raw_reference in item.get(role_key) or []:
                if not isinstance(raw_reference, str) or not raw_reference.strip():
                    continue
                reference = raw_reference.strip()
                signature = (reference, relationship_type)
                if signature in seen_references:
                    continue
                seen_references.add(signature)
                add(reference)
                add(relationship_type)
    locator_text = podcast_public.locator_text(locators)
    observation_id = str(item.get("observation_id") or "")
    episode_id = str(item.get("episode_id") or "")
    episode_title = str(item.get("episode_title") or "Podcast observation")
    publication_status = str(item.get("publication_status") or "eligible").strip().casefold()
    community_review = publication_status == "community_review"
    public_beta = publication_status in {"public_beta", "community_beta", "community_review"}
    source_id = str(source.source_id)
    source_label = str(source.label or source.source.get("name") or source_id)
    disclosure = str(source.disclosure or item.get("ai_disclosure") or "")
    add(f"{source_id}|{observation_id}")
    add(observation_id)
    add(source_id)
    add(source_label)
    add(str(episode_title or "Research observation"))
    add(str(item.get("observation") or ""))
    add("research_observation")
    evidence = (item.get("evidence_classifications") or [""])[0]
    add(str(evidence or ""))
    add("recorded Scripture relationship" if seen_references else "no supported passage anchor recorded")
    subjects: list[str] = []
    for raw_subject in item.get("research_subjects") or []:
        subject = str(raw_subject)
        if subject in SUBJECT_LABELS and subject not in subjects:
            subjects.append(subject)
    for subject in subjects:
        add(subject)
        add(SUBJECT_LABELS[subject])
    episode_source_id = f"{source_id}:episode:{episode_id}"
    add(episode_source_id)
    for value in (
        episode_title,
        speaker.get("display_name"),
        source.source.get("name"),
        locator_text,
        item.get("official_source_url"),
        "podcast_episode",
    ):
        if value not in (None, "", []):
            _add_searchable_values(parts, value)
    add("draft" if public_beta else "reviewed")
    add(publication_status if public_beta else "publication_eligible")
    qualifications = item.get("interpretive_qualifications") or []
    if qualifications not in (None, "", [], {}):
        _add_searchable_values(parts, qualifications)
    source_metadata_values = (
        source_id,
        source_label,
        source.source.get("name"),
        source.source.get("attribution"),
        source.source.get("rights_statement"),
        disclosure,
        speaker,
        episode_id,
        episode_title,
        item.get("official_source_url"),
        locators,
        relationships,
        item.get("speaker_argument_summary"),
        item.get("evidence_boundary_note"),
        item.get("competing_interpretations") or [],
        item.get("interpretive_qualifications") or [],
        item.get("original_language_observations") or [],
        bool(item.get("ai_assisted")),
        item.get("ai_disclosure"),
        item.get("provenance") or {},
        publication_status,
        item.get("review_label"),
        disclosure,
        item.get("rights_statement"),
        source.dataset.get("source_artifact_version"),
        source.artifact_sha256,
    )
    for value in source_metadata_values:
        _add_searchable_values(parts, value)
    add(source_label)
    add(publication_status)
    _add_searchable_values(parts, item.get("review_label") or "")
    add(disclosure)
    if public_beta:
        add("True")
        add(str(bool(community_review)))
        if community_review:
            add("community_review")
    return parts


def _naked_bible_searchable_parts(item: Mapping[str, Any]) -> set[str]:
    parts: set[str] = set()
    add = parts.add
    relationships = list(item.get("scripture_relationships") or [])
    anchors = item.get("applicable_passage_anchors")
    references = list(anchors if isinstance(anchors, list) else relationships)
    episode = item.get("episode") or {}
    evidence = item.get("evidence_classification") or item.get("evidence_category")
    subjects = _naked_bible_subjects(item, evidence)
    scope = item.get("preview_collection") or item.get("research_collection") or ""
    publication_status = str(item.get("publication_status") or "").strip().casefold()
    community_review = bool(item.get("community_review")) or publication_status == "community_review"
    public_beta = publication_status in {"public_beta", "community_beta", "community_review"}
    raw_id = str(item.get("id") or "")
    add(f"naked_bible_podcast|{raw_id}")
    add(raw_id)
    add("naked_bible_podcast")
    add(SOURCE_LABELS.get("naked_bible_podcast", "naked_bible_podcast"))
    title = item.get("preview_title") or episode.get("title") or item.get("research_domain") or "Naked Bible Podcast observation"
    add(str(title or "Research observation"))
    summary = (
        item.get("original_explanation")
        or item.get("preview_summary")
        or item.get("short_reader_summary")
        or item.get("summary")
        or ""
    )
    add(str(summary or ""))
    add("research_observation")
    add(str(evidence or ""))
    reference_count = _add_normalized_reference_parts(parts, references)
    add("recorded Scripture relationship" if reference_count else "no supported passage anchor recorded")
    subject_ids: list[str] = []
    for raw_subject in subjects:
        subject = str(raw_subject)
        if subject in SUBJECT_LABELS and subject not in subject_ids:
            subject_ids.append(subject)
    for subject in subject_ids:
        add(subject)
        add(SUBJECT_LABELS[subject])
    source_values = (
        episode.get("title") or "Naked Bible Podcast",
        item.get("speaker"),
        item.get("source_locator"),
        item.get("official_source_url") or episode.get("episode_url"),
        "podcast_episode",
    )
    for value in source_values:
        if value not in (None, "", []):
            _add_searchable_values(parts, value)
    review_status = item.get("review_status")
    if review_status is not None:
        _add_searchable_values(parts, review_status)
    content_status = (
        "community_review" if community_review and public_beta else (
            "community_beta" if public_beta and publication_status == "community_beta" else (
                "public_beta" if public_beta else item.get("content_status") or item.get("publication_status") or "publication_eligible"
            )
        )
    )
    _add_searchable_values(parts, content_status)
    qualifications = item.get("interpretive_qualifications", [])
    if qualifications not in (None, "", [], {}):
        _add_searchable_values(parts, qualifications)
    for value in (
        item.get("speaker"),
        episode.get("episode_number"),
        episode.get("title"),
        item.get("official_source_url") or episode.get("episode_url"),
        episode.get("transcript_url"),
        item.get("source_locator"),
        item.get("comparative_literature", []),
        item.get("competing_interpretations", []),
        item.get("verification_status"),
        item.get("community_review_reasons", []),
    ):
        _add_searchable_values(parts, value)
    if scope:
        _add_searchable_values(parts, scope)
    raw_domain = item.get("research_domain")
    if raw_domain:
        add(str(raw_domain))
    if public_beta:
        add("True")
        _add_searchable_values(parts, publication_status or "public_beta")
        add(str(bool(community_review)))
        _add_searchable_values(parts, item.get("review_label") or (
            "Community review · AI-assisted · not formally reviewed scholarship"
            if community_review
            else "Public beta · AI-assisted · not formally reviewed scholarship"
        ))
        _add_searchable_values(parts, bool(item.get("placeholder")))
        _add_searchable_values(parts, item.get("beta_disclosure") or "")
        if community_review:
            add("community_review")
        if item.get("transcript_overlap_corrected"):
            add("True")
    return parts


class _SearchableTextIndex:
    """Compact inverted token index with exact substring matching semantics."""

    __slots__ = ("rows", "postings", "token_count", "record_count")

    def __init__(self, rows: list[Any]) -> None:
        self.rows = rows
        self.record_count = len(rows)
        postings: dict[str, list[int]] = {}
        part_lists: dict[str, list[int]] = {}
        token_count = 0
        for record_index, row in enumerate(rows):
            if isinstance(row, _CompactCatalogueRecord):
                if row._kind == "podcast_public":
                    parts = _podcast_public_searchable_parts(row._observation, row._source)
                else:
                    parts = _naked_bible_searchable_parts(row._observation)
            else:
                parts = _collect_searchable_parts(row)
            token_count += len(parts)
            for part in parts:
                values = part_lists.get(part)
                if values is None:
                    token = part.casefold()
                    values = postings.get(token)
                    if values is None:
                        values = []
                        postings[token] = values
                    part_lists[part] = values
                values.append(record_index)
        converted: dict[str, int | tuple[int, ...]] = {}
        for token, values in postings.items():
            converted[token] = values[0] if len(values) == 1 else tuple(values)
        self.postings = converted
        self.token_count = token_count

    def matches(self, query: str) -> set[int]:
        needle = query.casefold()
        if any(character.isspace() for character in needle):
            # Phrase or whitespace queries may cross token boundaries; use the
            # exact joined searchable text for those rare queries.
            return {
                record_index
                for record_index, row in enumerate(self.rows)
                if needle in _searchable_text(_materialize_catalogue_row(row))
            }
        result: set[int] = set()
        for token, value in self.postings.items():
            if needle in token:
                if type(value) is int:
                    result.add(value)
                else:
                    result.update(value)
        return result

    def estimated_bytes(self) -> int:
        token_bytes = sum(len(token.encode("utf-8")) + 49 for token in self.postings)
        posting_bytes = 0
        for value in self.postings.values():
            if type(value) is int:
                posting_bytes += 8
            else:
                posting_bytes += 40 + 8 * len(value)
        return token_bytes + posting_bytes

    def __len__(self) -> int:
        return self.record_count

    def __iter__(self):
        for row in self.rows:
            yield _searchable_text(_materialize_catalogue_row(row))


class _CatalogueFilterIndex:
    __slots__ = (
        "subjects", "sources", "evidence", "collection", "community_review",
        "review_status", "content_status", "publication_status",
    )

    def __init__(self, records: list[dict[str, Any]]) -> None:
        subjects: dict[str, list[int]] = {}
        sources: dict[str, list[int]] = {}
        evidence: dict[str, list[int]] = {}
        collection: dict[str, list[int]] = {}
        community_review: list[int] = []
        review_status: dict[str, list[int]] = {}
        content_status: dict[str, list[int]] = {}
        publication_status: dict[str, list[int]] = {}
        for record_index, record in enumerate(records):
            for subject_id in record.get("subject_ids", ()):
                subjects.setdefault(str(subject_id), []).append(record_index)
            sources.setdefault(str(record.get("source_id") or ""), []).append(record_index)
            evidence_value = record.get("evidence_classification")
            if evidence_value:
                evidence.setdefault(_normalize_filter(evidence_value), []).append(record_index)
            if record.get("community_review") is True:
                community_review.append(record_index)
            collection_value = record.get("collection")
            if collection_value:
                collection.setdefault(str(collection_value), []).append(record_index)
            for field, target in (
                ("review_status", review_status),
                ("content_status", content_status),
                ("publication_status", publication_status),
            ):
                status_value = record.get(field)
                if status_value:
                    target.setdefault(_normalize_filter(status_value), []).append(record_index)
        self.subjects = {key: tuple(value) for key, value in subjects.items()}
        self.sources = {key: tuple(value) for key, value in sources.items()}
        self.evidence = {key: tuple(value) for key, value in evidence.items()}
        self.collection = {key: tuple(value) for key, value in collection.items()}
        self.community_review = tuple(community_review)
        self.review_status = {key: tuple(value) for key, value in review_status.items()}
        self.content_status = {key: tuple(value) for key, value in content_status.items()}
        self.publication_status = {key: tuple(value) for key, value in publication_status.items()}


class _ReferenceSpanIndex:
    __slots__ = ("all_records", "any_record", "intervals", "starts")

    def __init__(self, records: list[dict[str, Any]], canonical_record_ids: set[int], canonical_reference_cache: dict[int, tuple[Any, ...]]) -> None:
        all_records: dict[str, set[int]] = {}
        any_record: dict[str, set[int]] = {}
        intervals: dict[str, list[tuple[tuple[int, int], tuple[int, int], int]]] = {}
        parsed_cache: dict[str, tuple[Any, ...]] = {}
        for record_index, record in enumerate(records):
            record_spans: list[Any] = []
            for anchor in record.get("references", []):
                reference = anchor.get("reference") if isinstance(anchor, Mapping) else anchor
                reference_text = str(reference or "")
                parsed = parsed_cache.get(reference_text)
                if parsed is None:
                    parsed = _filter_reference_spans(reference_text)
                    parsed_cache[reference_text] = parsed
                if parsed:
                    record_spans.extend(parsed)
            if id(record) in canonical_record_ids:
                canonical_reference_cache[id(record)] = tuple(record_spans)
            for span in record_spans:
                book = normalize_alias(span.book)
                all_records.setdefault(book, set()).add(record_index)
                if span.start_chapter is None:
                    any_record.setdefault(book, set()).add(record_index)
                else:
                    start, end = _reference_span_bounds(span)
                    intervals.setdefault(book, []).append((start, end, record_index))
        self.all_records = {key: frozenset(value) for key, value in all_records.items()}
        self.any_record = {key: frozenset(value) for key, value in any_record.items()}
        normalized_intervals: dict[str, tuple[tuple[tuple[int, int], tuple[int, int], int], ...]] = {}
        normalized_starts: dict[str, tuple[tuple[int, int], ...]] = {}
        for key, values in intervals.items():
            values.sort(key=lambda item: item[0])
            normalized_intervals[key] = tuple(values)
            normalized_starts[key] = tuple(item[0] for item in values)
        self.intervals = normalized_intervals
        self.starts = normalized_starts

    def overlap_indices(self, spans: tuple[Any, ...]) -> set[int]:
        result: set[int] = set()
        for span in spans:
            book = normalize_alias(span.book)
            all_indices = self.all_records.get(book)
            if not all_indices:
                continue
            if span.start_chapter is None:
                result.update(all_indices)
                continue
            any_indices = self.any_record.get(book)
            if any_indices:
                result.update(any_indices)
            intervals = self.intervals.get(book)
            if not intervals:
                continue
            query_start, query_end = _reference_span_bounds(span)
            starts = self.starts[book]
            limit = bisect_right(starts, query_end)
            for position in range(limit):
                start, end, record_index = intervals[position]
                if end >= query_start:
                    result.add(record_index)
        return result


class _ResearchCatalogueIndex:
    __slots__ = (
        "rows", "records", "record_count", "source_ids", "source_templates",
        "all_source_counts", "all_facets", "canonical_record_ids",
        "canonical_search_cache", "canonical_reference_cache", "lock",
        "filter_index", "searchable_texts_cache", "reference_index",
        "scope_facets_cache", "materialized_cache",
    )

    def __init__(
        self,
        *,
        records: list[Any],
        source_templates: dict[str, dict[str, Any]],
        canonical_record_ids: set[int],
        canonical_search_cache: dict[int, str],
        canonical_reference_cache: dict[int, tuple[Any, ...]],
    ) -> None:
        self.rows = records
        self.records = _MaterializedRecordView(records)
        self.record_count = len(records)
        self.source_ids = tuple(str(record.get("source_id") or "") for record in records)
        self.source_templates = source_templates
        self.all_source_counts = Counter(self.source_ids)
        self.all_facets = _facets(records)
        self.canonical_record_ids = canonical_record_ids
        self.canonical_search_cache = canonical_search_cache
        self.canonical_reference_cache = canonical_reference_cache
        self.lock = threading.Lock()
        self.filter_index: _CatalogueFilterIndex | None = None
        self.searchable_texts_cache: _SearchableTextIndex | None = None
        self.reference_index: _ReferenceSpanIndex | None = None
        self.scope_facets_cache: dict[tuple[str, ...], dict[str, list[dict[str, Any]]]] = {}
        self.materialized_cache: dict[int, dict[str, Any]] = {}

    def materialize(self, record_index: int) -> dict[str, Any]:
        row = self.rows[record_index]
        if not isinstance(row, _CompactCatalogueRecord):
            return row
        with self.lock:
            cached = self.materialized_cache.get(record_index)
            if cached is not None:
                return cached
            record = row.materialize()
            if len(self.materialized_cache) >= 256:
                self.materialized_cache.pop(next(iter(self.materialized_cache)))
            self.materialized_cache[record_index] = record
            return record

    def ensure_filter_index(self) -> _CatalogueFilterIndex:
        if self.filter_index is None:
            with self.lock:
                if self.filter_index is None:
                    self.filter_index = _CatalogueFilterIndex(self.rows)
        return self.filter_index

    def ensure_searchable_texts(self) -> _SearchableTextIndex:
        if self.searchable_texts_cache is None:
            with self.lock:
                if self.searchable_texts_cache is None:
                    self.searchable_texts_cache = _SearchableTextIndex(self.rows)
        return self.searchable_texts_cache

    def prime_canonical_search_cache(self, indices: Any) -> None:
        if not self.canonical_record_ids:
            return
        with self.lock:
            for record_index in indices:
                row = self.rows[record_index]
                if isinstance(row, _CompactCatalogueRecord):
                    continue
                record_key = id(row)
                if (
                    record_key in self.canonical_record_ids
                    and record_key not in self.canonical_search_cache
                ):
                    self.canonical_search_cache[record_key] = _searchable_text(row)

    def ensure_reference_index(self) -> _ReferenceSpanIndex:
        if self.reference_index is None:
            with self.lock:
                if self.reference_index is None:
                    self.reference_index = _ReferenceSpanIndex(
                        self.rows,
                        self.canonical_record_ids,
                        self.canonical_reference_cache,
                    )
        return self.reference_index

    def reference_overlap_indices(self, spans: tuple[Any, ...]) -> set[int]:
        if not spans:
            return set()
        return self.ensure_reference_index().overlap_indices(spans)

    def scope_base_indices(self, scope: str, collection: Any) -> tuple[int, ...] | None:
        if scope == "community_review" or collection == "community_review":
            return self.ensure_filter_index().community_review
        if collection in COLLECTIONS:
            return self.ensure_filter_index().collection.get(collection, ())
        return None

    def scope_facets(self, scope_key: tuple[str, ...], base_indices: tuple[int, ...] | None) -> dict[str, list[dict[str, Any]]]:
        if scope_key == ("all",):
            return self.all_facets
        cached = self.scope_facets_cache.get(scope_key)
        if cached is None:
            with self.lock:
                cached = self.scope_facets_cache.get(scope_key)
                if cached is None:
                    cached = _facets_for_indices(
                        self.rows,
                        base_indices if base_indices is not None else range(self.record_count),
                    )
                    self.scope_facets_cache[scope_key] = cached
        return cached


def _file_stamp(path_value: Any) -> tuple[int, int, int, int, int] | None:
    try:
        stat = Path(str(path_value)).stat()
    except (OSError, TypeError, ValueError):
        return None
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def _sqlite_path_signature(path_value: Any) -> tuple[Any, ...] | None:
    if not path_value:
        return None
    return tuple(_file_stamp(f"{path_value}{suffix}") for suffix in ("", "-wal", "-shm"))


def _reference_span_bounds(span: Any) -> tuple[tuple[int, int], tuple[int, int]]:
    if span.start_chapter is None:
        return (1, 1), (999, 999)
    start = (span.start_chapter, span.start_verse if span.start_verse is not None else 1)
    end_chapter = span.end_chapter if span.end_chapter is not None else span.start_chapter
    if span.end_verse is not None:
        end = (end_chapter, span.end_verse)
    elif span.start_verse is not None:
        end = (end_chapter, span.start_verse)
    else:
        end = (end_chapter, 999)
    return start, end


def _clone_facets(facets: dict[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    return {key: [dict(entry) for entry in value] for key, value in facets.items()}


def _facets_for_indices(records: list[dict[str, Any]], indices: Any) -> dict[str, list[dict[str, Any]]]:
    labels = _source_label_map()
    subjects: Counter[str] = Counter()
    sources: Counter[str] = Counter()
    evidence: Counter[str] = Counter()
    for record_index in indices:
        record = records[record_index]
        for subject_id in record.get("subject_ids", ()):
            subjects[subject_id] += 1
        sources[record.get("source_id")] += 1
        evidence_value = record.get("evidence_classification")
        if evidence_value:
            evidence[evidence_value] += 1
    return {
        "subjects": [
            {"id": key, "label": SUBJECT_LABELS[key], "count": subjects[key]}
            for key, _ in SUBJECTS if subjects[key]
        ],
        "sources": [
            {"id": key, "label": labels.get(key, key), "count": sources[key]}
            for key in sorted(sources)
        ],
        "evidence_classifications": [
            {"id": key, "label": key.replace("_", " "), "count": evidence[key]}
            for key in sorted(evidence)
        ],
    }


class UnifiedResearchService:
    """Compose source-owned records without copying them into a new store."""

    def __init__(
        self,
        *,
        narrative_service: NarrativeExplorerService,
        study_db_path: str,
        editorial_preview_enabled: bool = False,
    ) -> None:
        self.narrative_service = narrative_service
        self.study_db_path = study_db_path
        self.editorial_preview_enabled = editorial_preview_enabled
        self._catalogue_lock = threading.RLock()
        self._canonical_catalogue_cache: tuple[Any, list[dict[str, Any]]] | None = None
        self._canonical_record_ids: set[int] = set()
        self._canonical_search_cache: dict[int, str] = {}
        self._canonical_reference_cache: dict[int, tuple[Any, ...]] = {}
        self._catalogue_index: _ResearchCatalogueIndex | None = None
        self._catalogue_index_signature: tuple[Any, ...] | None = None

    @_request_scope
    def search(
        self,
        *,
        scope: str = "all",
        book: str = "",
        chapter: int | None = None,
        verse_start: int | None = None,
        verse_end: int | None = None,
        selected_verses: str | tuple[int, ...] | list[int] = (),
        reference: str = "",
        query: str = "",
        subject: str = "",
        source: str = "",
        evidence_classification: str = "",
        collection: str = "",
        preview: bool = False,
        cursor: str = "",
        limit: int = 20,
    ) -> dict[str, Any]:
        scope = str(scope or "all").strip().casefold()
        if scope not in {"all", "passage", "general_research", "hermeneutical_principles", "community_review"}:
            raise UnifiedResearchError("unsupported research scope")
        if preview and not self.editorial_preview_enabled:
            raise UnifiedResearchError("local editorial preview is unavailable")
        if scope == "passage" and (not book or not chapter):
            raise UnifiedResearchError("passage scope requires a book and chapter")
        try:
            bounded_limit = max(1, min(int(limit), 50))
        except (TypeError, ValueError) as exc:
            raise UnifiedResearchError("limit must be a positive integer") from exc

        selected = _parse_selected_verses(selected_verses)
        if selected and verse_start and any(verse < int(verse_start) for verse in selected):
            raise UnifiedResearchError("selected verses must fall inside the selected range")
        if selected and verse_end and any(verse > int(verse_end) for verse in selected):
            raise UnifiedResearchError("selected verses must fall inside the selected range")
        search_text = str(query or "").strip()
        reference_text = str(reference or "").strip()
        normalized = {
            "scope": scope,
            "book": _canonical_book(book),
            "chapter": int(chapter) if chapter else None,
            "verse_start": int(verse_start) if verse_start else None,
            "verse_end": int(verse_end) if verse_end else None,
            "selected_verses": selected,
            "reference": reference_text,
            "query": search_text,
            "subject": str(subject or "").strip(),
            "source": str(source or "").strip(),
            "evidence_classification": str(evidence_classification or "").strip(),
            "collection": str(collection or "").strip(),
            "preview": bool(preview),
        }
        offset = _decode_cursor(cursor, normalized)
        if (
            not preview
            and scope != "passage"
            and not (scope in COLLECTIONS and scope not in PUBLIC_COLLECTIONS)
        ):
            library = None
            try:
                library = self.narrative_service.canonical_library_provider()
            except Exception:  # noqa: BLE001 - legacy source handling reports the failure
                library = None
            if library is not None:
                return self._search_indexed(
                    library=library,
                    normalized=normalized,
                    scope=scope,
                    reference_text=reference_text,
                    search_text=search_text,
                    subject=subject,
                    source=source,
                    evidence_classification=evidence_classification,
                    collection=collection,
                    selected=selected,
                    offset=offset,
                    bounded_limit=bounded_limit,
                )
        source_results: dict[str, dict[str, Any]] = {}
        records: list[dict[str, Any]] = []
        selected_spans = _selected_verse_spans(normalized) if selected else ()

        if scope in COLLECTIONS and scope not in PUBLIC_COLLECTIONS and not preview:
            source_results["naked_bible_podcast"] = _source_result(
                "naked_bible_podcast", [], complete=False, unavailable=True,
                reason="local_editorial_preview_required",
            )
        elif scope == "passage":
            try:
                projection = self.narrative_service.build(
                    normalized["book"],
                    normalized["chapter"],
                    verse_start=normalized["verse_start"],
                    verse_end=normalized["verse_end"],
                )
            except Exception as exc:  # noqa: BLE001 - Naked Bible remains queryable if NE is unavailable
                projection = {}
                for source_id in ("canonical_knowledge_library", "archaeology", "biblical_geography"):
                    source_results[source_id] = _source_result(
                        source_id, [], complete=False, failed=True, reason=type(exc).__name__
                    )
            archaeology_needs_continuation = True
            for coverage in projection.get("coverage", []):
                source_id = _PASSAGE_SOURCES.get(str(coverage.get("domain") or ""))
                if not source_id:
                    continue
                if source_id == "archaeology":
                    coverage_status = coverage.get("query_status")
                    domain_records = [
                        _from_narrative_item(item, source_id)
                        for item in projection.get("items", [])
                        if str(item.get("domain") or "") == coverage.get("domain")
                    ]
                    domain_records = [
                        item for item in domain_records
                        if _matches_selected_verses(item, normalized, selected_spans=selected_spans)
                    ]
                    if coverage_status == "complete":
                        archaeology_needs_continuation = False
                        source_results[source_id] = _source_result(
                            source_id,
                            domain_records,
                            complete=True,
                            reported_total=coverage.get("query_returned_count"),
                        )
                        records.extend(domain_records)
                    else:
                        archaeology_needs_continuation = True
                    continue
                domain_records = [
                    _from_narrative_item(item, source_id)
                    for item in projection.get("items", [])
                    if str(item.get("domain") or "") == coverage.get("domain")
                ]
                domain_records = [
                    item for item in domain_records
                    if _matches_selected_verses(item, normalized, selected_spans=selected_spans)
                ]
                source_results[source_id] = _source_result(
                    source_id,
                    domain_records,
                    complete=coverage.get("query_status") == "complete",
                    unavailable=coverage.get("query_status") == "not_run",
                    failed=coverage.get("query_status") == "failed",
                    reason=coverage.get("reason_code"),
                    reported_total=coverage.get("query_returned_count"),
                )
                records.extend(domain_records)
            if archaeology_needs_continuation:
                archaeology_rows: list[dict[str, Any]] = []
                try:
                    archaeology_service = ArchaeologyService(self.study_db_path)
                    source_offset = 0
                    total_match_count = 0
                    source_has_more = False
                    while True:
                        passage_page = archaeology_service.for_passage(
                            book=normalized["book"],
                            chapter=normalized["chapter"],
                            verse_start=normalized["verse_start"],
                            verse_end=normalized["verse_end"],
                            limit=100,
                            offset=source_offset,
                        )
                        raw_page = list(passage_page.get("archaeological_items") or [])
                        archaeology_rows.extend(_from_archaeology(item) for item in raw_page)
                        total_match_count = int(passage_page.get("total_match_count") or 0)
                        source_has_more = bool(passage_page.get("has_more"))
                        if not source_has_more or not raw_page:
                            break
                        source_offset += len(raw_page)
                    archaeology_rows = [
                        item for item in archaeology_rows
                        if _matches_selected_verses(item, normalized, selected_spans=selected_spans)
                    ]
                    source_results["archaeology"] = _source_result(
                        "archaeology", archaeology_rows, complete=not source_has_more,
                        reported_total=total_match_count,
                    )
                    records.extend(archaeology_rows)
                except Exception as exc:  # noqa: BLE001 - retain other passage adapters when archaeology fails
                    source_results["archaeology"] = _source_result(
                        "archaeology", archaeology_rows, complete=False, failed=True, reason=type(exc).__name__
                    )
                    records.extend(archaeology_rows)
            try:
                bible_records = public_passage_observations(
                    _passage_reference(normalized),
                    tuple(selected),
                )
                bible_rows = [_from_naked_bible(item, editorial=False) for item in bible_records]
                source_results["naked_bible_podcast"] = _source_result("naked_bible_podcast", bible_rows, complete=True)
                records.extend(bible_rows)
            except Exception as exc:  # noqa: BLE001 - preserve other passage sources
                source_results["naked_bible_podcast"] = _source_result(
                    "naked_bible_podcast", [], complete=False, failed=True, reason=type(exc).__name__
                )
            passage_reference = _passage_reference(normalized)
            try:
                generic_snapshot = podcast_public.snapshot()
            except Exception:  # noqa: BLE001 - public podcast config must not hide Naked Bible
                generic_snapshot = None
            if generic_snapshot is not None:
                for descriptor in generic_snapshot.descriptors:
                    if descriptor.adapter != podcast_public.GENERIC_ADAPTER:
                        continue
                    loaded = generic_snapshot.source(descriptor.source_id)
                    if loaded is None:
                        status = next(
                            (entry for entry in generic_snapshot.statuses if entry.source_id == descriptor.source_id),
                            None,
                        )
                        source_results[descriptor.source_id] = _source_result(
                            descriptor.source_id, [], complete=False, failed=True,
                            reason=status.reason if status else "PUBLICATION_SOURCE_UNAVAILABLE",
                            label=descriptor.label,
                        )
                        continue
                    try:
                        generic_rows = []
                        for item in loaded.observations:
                            row = _from_podcast_public(item, source=loaded)
                            if not _matches_reference_filter(row, passage_reference):
                                continue
                            if not _matches_selected_verses(row, normalized, selected_spans=selected_spans):
                                continue
                            generic_rows.append(row)
                        source_results[descriptor.source_id] = _source_result(
                            descriptor.source_id, generic_rows, complete=True,
                            label=descriptor.label,
                        )
                        records.extend(generic_rows)
                    except Exception as exc:  # noqa: BLE001 - one public podcast source stays isolated
                        source_results[descriptor.source_id] = _source_result(
                            descriptor.source_id, [], complete=False, failed=True,
                            reason=type(exc).__name__, label=descriptor.label,
                        )
        else:
            records, source_results = self._load_catalogue_sources()
        if scope in COLLECTIONS and scope not in PUBLIC_COLLECTIONS and not preview:
            records = []
            source_results = {
                "naked_bible_podcast": _source_result(
                    "naked_bible_podcast", [], complete=False, unavailable=True,
                    reason="local_editorial_preview_required",
                )
            }

        if preview:
            try:
                if scope == "passage":
                    drafts = preview_passage_observations(
                        normalized["book"], normalized["chapter"],
                        normalized["verse_start"], normalized["verse_end"], tuple(selected),
                    )
                elif scope in COLLECTIONS:
                    drafts = collection_observations(scope)
                elif collection in COLLECTIONS:
                    drafts = collection_observations(collection)
                else:
                    drafts = preview_observations()
                draft_rows = [_from_naked_bible(item, editorial=True) for item in drafts]
                existing_bible_rows = [record for record in records if record.get("source_id") == "naked_bible_podcast"]
                combined_bible_rows = [*existing_bible_rows, *draft_rows]
                source_results["naked_bible_podcast"] = _source_result(
                    "naked_bible_podcast", combined_bible_rows, complete=True, draft_only=True
                )
                records.extend(draft_rows)
            except Exception as exc:  # noqa: BLE001 - draft errors never make public records
                source_results["naked_bible_podcast"] = _source_result(
                    "naked_bible_podcast", [], complete=False, failed=True, reason=type(exc).__name__, draft_only=True
                )

        records = _deduplicate(records)
        if scope == "community_review" or collection == "community_review":
            records = [record for record in records if record.get("community_review") is True]
        elif scope in COLLECTIONS:
            records = [
                record for record in records
                if record.get("collection") == scope
                or (scope == "general_research" and record.get("collection") == "general_research")
            ]
        elif collection in COLLECTIONS:
            records = [record for record in records if record.get("collection") == collection]

        query_spans = _filter_reference_spans(search_text) if search_text else ()
        reference_spans = _filter_reference_spans(reference_text) if reference_text else ()
        base_matches = []
        for record in records:
            record_spans = (
                self._record_reference_spans(record)
                if (reference_spans or query_spans)
                else ()
            )
            if not _matches_reference_filter(
                record, reference_text, reference_spans=reference_spans, record_spans=record_spans,
            ):
                continue
            if not _matches_text(
                record, search_text, query_spans=query_spans,
                record_spans=record_spans, searchable_lookup=self._searchable_text,
            ):
                continue
            base_matches.append(record)
        facets = _facets(base_matches)
        matches = [
            record for record in base_matches
            if (not subject or subject in record["subject_ids"])
            and (not source or source == record["source_id"])
            and (not evidence_classification
                 or _normalize_filter(record.get("evidence_classification")) == _normalize_filter(evidence_classification))
        ]
        matches.sort(key=lambda item: item["record_identity"])
        matched_by_source = Counter(record["source_id"] for record in matches)
        for source_id, source_record in source_results.items():
            source_record["known_matching_records"] = matched_by_source[source_id]
            if source_record["completeness"] == "complete":
                source_record["total_matching_records"] = matched_by_source[source_id]
            else:
                source_record["total_matching_records"] = None
        fingerprint = _query_fingerprint(normalized)
        page = matches[offset:offset + bounded_limit]
        known_more = offset + len(page) < len(matches)
        complete = all(value["completeness"] == "complete" for value in source_results.values())
        unavailable = any(value["status"] in {"unavailable", "failed"} for value in source_results.values())
        completeness = "complete" if complete else "unknown" if unavailable and not any(
            value["status"] in {"success", "empty", "partial"} for value in source_results.values()
        ) else "partial"
        total_known = len(matches) if completeness == "complete" else None
        return {
            "schema_version": "1.0",
            "query": {
                "scope": scope,
                "reference": reference_text,
                "book": normalized["book"],
                "chapter": normalized["chapter"],
                "verse_start": normalized["verse_start"],
                "verse_end": normalized["verse_end"],
                "selected_verses": list(selected),
                "text": search_text,
                "subject": subject or "",
                "source": source or "",
                "evidence_classification": evidence_classification or "",
                "collection": collection or "",
                "draft_only": bool(preview),
            },
            "completeness": completeness,
            "total_matching_records": total_known,
            "known_matching_records": len(matches),
            "returned_records": len(page),
            "additional_records_available": True if known_more else False if complete else None,
            "sources": list(source_results.values()),
            "facets": facets,
            "pagination": {
                "limit": bounded_limit,
                "returned_count": len(page),
                "known_matching_records": len(matches),
                "offset": offset,
                "has_more": known_more,
                "next_cursor": _encode_cursor(offset + bounded_limit, fingerprint) if known_more else None,
            },
            "results": page,
        }

    def _load_catalogue_sources(
        self,
        library: Any = None,
        *,
        compact: bool = False,
    ) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
        source_results: dict[str, dict[str, Any]] = {}
        records: list[Any] = []
        field_pool = _CompactFieldPool() if compact else None
        try:
            active_library = library if library is not None else self.narrative_service.canonical_library_provider()
            ckl_records = self._canonical_records(active_library)
            source_results["canonical_knowledge_library"] = _source_result(
                "canonical_knowledge_library", ckl_records, complete=True
            )
            records.extend(ckl_records)
        except Exception as exc:  # noqa: BLE001 - retain results from the other adapters
            source_results["canonical_knowledge_library"] = _source_result(
                "canonical_knowledge_library", [], complete=False, failed=True, reason=type(exc).__name__
            )

        try:
            archaeology_rows: list[dict[str, Any]] = []
            archaeology_service = ArchaeologyService(self.study_db_path)
            archaeology_total = archaeology_service.catalog_count()
            for source_offset in range(0, archaeology_total, 100):
                archaeology_rows.extend(
                    _from_archaeology(item)
                    for item in archaeology_service.search(limit=100, offset=source_offset, include_media=False)
                )
            source_results["archaeology"] = _source_result(
                "archaeology", archaeology_rows, complete=len(archaeology_rows) == archaeology_total,
                reported_total=archaeology_total,
            )
            records.extend(archaeology_rows)
        except Exception as exc:  # noqa: BLE001 - source availability is reported below
            source_results["archaeology"] = _source_result(
                "archaeology", archaeology_rows, complete=False, failed=True, reason=type(exc).__name__
            )
            records.extend(archaeology_rows)

        try:
            map_rows = [
                *[
                    _from_map(item, "place")
                    for item in get_biblical_place_markers(
                        path=self.study_db_path,
                        include_references=False,
                    )
                ],
                *[_from_map(item, "route") for item in get_map_routes(path=self.study_db_path)],
            ]
            source_results["biblical_geography"] = _source_result(
                "biblical_geography", map_rows, complete=True
            )
            records.extend(map_rows)
        except Exception as exc:  # noqa: BLE001 - one database adapter must not hide other sources
            source_results["biblical_geography"] = _source_result(
                "biblical_geography", [], complete=False, failed=True, reason=type(exc).__name__
            )

        try:
            bible_rows = (
                [_compact_naked_row(item, field_pool) for item in public_observations()]
                if compact and field_pool is not None
                else [_from_naked_bible(item, editorial=False) for item in public_observations()]
            )
            source_results["naked_bible_podcast"] = _source_result(
                "naked_bible_podcast", bible_rows, complete=True
            )
            records.extend(bible_rows)
        except Exception as exc:  # noqa: BLE001 - catalogue errors remain source-local
            source_results["naked_bible_podcast"] = _source_result(
                "naked_bible_podcast", [], complete=False, failed=True, reason=type(exc).__name__
            )

        try:
            generic_snapshot = podcast_public.snapshot()
        except Exception as exc:  # noqa: BLE001 - keep other library adapters available
            generic_snapshot = None
        if generic_snapshot is not None:
            for descriptor in generic_snapshot.descriptors:
                if descriptor.adapter != podcast_public.GENERIC_ADAPTER:
                    continue
                loaded = generic_snapshot.source(descriptor.source_id)
                if loaded is None:
                    status = next(
                        (entry for entry in generic_snapshot.statuses if entry.source_id == descriptor.source_id),
                        None,
                    )
                    source_results[descriptor.source_id] = _source_result(
                        descriptor.source_id, [], complete=False, failed=True,
                        reason=status.reason if status else "PUBLICATION_SOURCE_UNAVAILABLE",
                        label=descriptor.label,
                    )
                    continue
                try:
                    generic_rows = (
                        [_compact_podcast_row(item, loaded, field_pool) for item in loaded.observations]
                        if compact and field_pool is not None
                        else [
                            _from_podcast_public(item, source=loaded)
                            for item in loaded.observations
                        ]
                    )
                    source_results[descriptor.source_id] = _source_result(
                        descriptor.source_id, generic_rows, complete=True,
                        label=descriptor.label,
                    )
                    records.extend(generic_rows)
                except Exception as exc:  # noqa: BLE001 - one public podcast source stays isolated
                    source_results[descriptor.source_id] = _source_result(
                        descriptor.source_id, [], complete=False, failed=True,
                        reason=type(exc).__name__, label=descriptor.label,
                    )
        return records, source_results

    def _catalogue_dataset_signature(self, library: Any) -> tuple[Any, ...]:
        study_path, _ = study_database_signature(self.study_db_path)
        repository = getattr(library, "repository", None)
        ckl_path = getattr(repository, "path", None)
        inventory = ""
        inventory_fingerprint = getattr(library, "inventory_fingerprint", None)
        if callable(inventory_fingerprint):
            try:
                inventory = str(inventory_fingerprint() or "")
            except Exception:  # noqa: BLE001 - dataset identity remains conservative
                inventory = ""
        return (
            id(library),
            inventory,
            str(study_path),
            _sqlite_path_signature(study_path),
            _sqlite_path_signature(ckl_path),
            public_beta_signature(),
            podcast_public.public_source_signature(),
            id(public_observations),
            id(get_biblical_place_markers),
            id(get_map_routes),
            id(ArchaeologyService),
        )

    def _get_catalogue_index(self, library: Any) -> _ResearchCatalogueIndex:
        signature = self._catalogue_dataset_signature(library)
        with self._catalogue_lock:
            index = self._catalogue_index
            if index is not None and self._catalogue_index_signature == signature:
                return index
            self._canonical_search_cache = {}
            self._canonical_reference_cache = {}
            gc_was_enabled = gc.isenabled()
            if gc_was_enabled:
                gc.disable()
            try:
                records, source_results = self._load_catalogue_sources(library, compact=True)
                templates = {source_id: dict(record) for source_id, record in source_results.items()}
                deduped = _deduplicate_rows(records)
                deduped.sort(key=lambda item: item["record_identity"])
                new_index = _ResearchCatalogueIndex(
                    records=deduped,
                    source_templates=templates,
                    canonical_record_ids=self._canonical_record_ids,
                    canonical_search_cache=self._canonical_search_cache,
                    canonical_reference_cache=self._canonical_reference_cache,
                )
            finally:
                if gc_was_enabled:
                    gc.enable()
            generic_ids = {source.source_id for source in podcast_public.snapshot().generic_sources}
            if not any(
                template.get("status") == "failed" and source_id not in generic_ids
                for source_id, template in templates.items()
            ):
                self._catalogue_index = new_index
                self._catalogue_index_signature = signature
            return new_index

    def _search_indexed(
        self,
        *,
        library: Any,
        normalized: dict[str, Any],
        scope: str,
        reference_text: str,
        search_text: str,
        subject: Any,
        source: Any,
        evidence_classification: Any,
        collection: Any,
        selected: tuple[int, ...],
        offset: int,
        bounded_limit: int,
    ) -> dict[str, Any]:
        index = self._get_catalogue_index(library)
        if scope == "community_review" or collection == "community_review":
            scope_key: tuple[str, ...] = ("community",)
            base_indices = index.scope_base_indices(scope, collection)
        elif collection in COLLECTIONS:
            scope_key = ("collection", str(collection))
            base_indices = index.scope_base_indices(scope, collection)
        else:
            scope_key = ("all",)
            base_indices = None

        base_matches_all = not (reference_text or search_text)
        if not base_matches_all:
            base_matches: list[int]
            if reference_text:
                reference_spans = _filter_reference_spans(reference_text)
                if not reference_spans:
                    base_matches = []
                else:
                    reference_matches = index.reference_overlap_indices(reference_spans)
                    if base_indices is None:
                        candidates = sorted(reference_matches)
                    else:
                        base_set = set(base_indices)
                        candidates = sorted(record_index for record_index in reference_matches if record_index in base_set)
                    if search_text:
                        query_spans = _filter_reference_spans(search_text)
                        overlap_matches = index.reference_overlap_indices(query_spans) if query_spans else set()
                        text_matches = index.ensure_searchable_texts().matches(search_text)
                        base_matches = [
                            record_index for record_index in candidates
                            if record_index in overlap_matches or record_index in text_matches
                        ]
                    else:
                        base_matches = candidates
            else:
                candidates = list(base_indices) if base_indices is not None else range(index.record_count)
                query_spans = _filter_reference_spans(search_text)
                overlap_matches = index.reference_overlap_indices(query_spans) if query_spans else set()
                text_matches = index.ensure_searchable_texts().matches(search_text)
                base_matches = [
                    record_index for record_index in candidates
                    if record_index in overlap_matches or record_index in text_matches
                ]
            facets = _facets_for_indices(index.rows, base_matches)
        else:
            base_matches = list(base_indices) if base_indices is not None else []
            facets = _clone_facets(index.scope_facets(scope_key, base_indices))

        has_filters = bool(subject or source or evidence_classification)
        if base_matches_all and base_indices is None and not has_filters:
            known = index.record_count
            matched_by_source = index.all_source_counts
            page_indices: Any = range(offset, min(offset + bounded_limit, known))
        else:
            if base_matches_all:
                filtered_source: Any = base_indices
            else:
                filtered_source = base_matches
            if has_filters:
                filter_index = index.ensure_filter_index()
                filter_sets: list[tuple[int, ...]] = []
                if subject:
                    filter_sets.append(filter_index.subjects.get(subject, ()))
                if source:
                    filter_sets.append(filter_index.sources.get(source, ()))
                if evidence_classification:
                    filter_sets.append(filter_index.evidence.get(_normalize_filter(evidence_classification), ()))
                if any(not values for values in filter_sets):
                    matched: Any = ()
                elif filtered_source is None:
                    if len(filter_sets) == 1:
                        matched = filter_sets[0]
                    else:
                        smallest_position = min(range(len(filter_sets)), key=lambda position: len(filter_sets[position]))
                        candidate_values = filter_sets[smallest_position]
                        other_sets = [
                            set(filter_sets[position])
                            for position in range(len(filter_sets))
                            if position != smallest_position
                        ]
                        matched = [
                            record_index for record_index in candidate_values
                            if all(record_index in values for values in other_sets)
                        ]
                else:
                    membership_sets = [set(values) for values in filter_sets]
                    matched = [
                        record_index for record_index in filtered_source
                        if all(record_index in values for values in membership_sets)
                    ]
            else:
                matched = filtered_source if filtered_source is not None else range(index.record_count)
            known = len(matched)
            page_indices = matched[offset:offset + bounded_limit]
            matched_by_source = Counter(index.source_ids[record_index] for record_index in matched)

        page = [index.materialize(record_index) for record_index in page_indices]
        if search_text:
            index.prime_canonical_search_cache(page_indices)
        known_more = offset + len(page) < known
        result_sources: list[dict[str, Any]] = []
        for source_id, template in index.source_templates.items():
            source_entry = dict(template)
            source_count = matched_by_source.get(source_id, 0)
            source_entry["known_matching_records"] = source_count
            if source_entry.get("completeness") == "complete":
                source_entry["total_matching_records"] = source_count
            else:
                source_entry["total_matching_records"] = None
            result_sources.append(source_entry)
        complete = all(entry["completeness"] == "complete" for entry in result_sources)
        unavailable = any(entry["status"] in {"unavailable", "failed"} for entry in result_sources)
        completeness = "complete" if complete else "unknown" if unavailable and not any(
            entry["status"] in {"success", "empty", "partial"} for entry in result_sources
        ) else "partial"
        total_known = known if completeness == "complete" else None
        fingerprint = _query_fingerprint(normalized)
        return {
            "schema_version": "1.0",
            "query": {
                "scope": scope,
                "reference": reference_text,
                "book": normalized["book"],
                "chapter": normalized["chapter"],
                "verse_start": normalized["verse_start"],
                "verse_end": normalized["verse_end"],
                "selected_verses": list(selected),
                "text": search_text,
                "subject": subject or "",
                "source": source or "",
                "evidence_classification": evidence_classification or "",
                "collection": collection or "",
                "draft_only": False,
            },
            "completeness": completeness,
            "total_matching_records": total_known,
            "known_matching_records": known,
            "returned_records": len(page),
            "additional_records_available": True if known_more else False if complete else None,
            "sources": result_sources,
            "facets": facets,
            "pagination": {
                "limit": bounded_limit,
                "returned_count": len(page),
                "known_matching_records": known,
                "offset": offset,
                "has_more": known_more,
                "next_cursor": _encode_cursor(offset + bounded_limit, fingerprint) if known_more else None,
            },
            "results": page,
        }

    def _canonical_records(self, library: Any) -> list[dict[str, Any]]:
        with self._catalogue_lock:
            if self._canonical_catalogue_cache and self._canonical_catalogue_cache[0] is library:
                return list(self._canonical_catalogue_cache[1])
            records = _canonical_catalogue(library)
            self._canonical_catalogue_cache = (library, records)
            self._canonical_record_ids = {id(record) for record in records}
            self._canonical_search_cache = {}
            self._canonical_reference_cache = {}
            self._catalogue_index = None
            self._catalogue_index_signature = None
            return list(records)

    def _record_reference_spans(self, record: Mapping[str, Any]) -> tuple[Any, ...]:
        key = id(record)
        with self._catalogue_lock:
            if key in self._canonical_record_ids:
                cached = self._canonical_reference_cache.get(key)
                if cached is not None:
                    return cached
                spans = _record_reference_spans(record)
                self._canonical_reference_cache[key] = spans
                return spans
        return _record_reference_spans(record)

    def _searchable_text(self, record: Mapping[str, Any]) -> str:
        key = id(record)
        with self._catalogue_lock:
            if key in self._canonical_record_ids:
                cached = self._canonical_search_cache.get(key)
                if cached is not None:
                    return cached
                text = _searchable_text(record)
                self._canonical_search_cache[key] = text
                return text
        return _searchable_text(record)


def _source_result(
    source_id: str,
    records: list[dict[str, Any]],
    *,
    complete: bool,
    unavailable: bool = False,
    failed: bool = False,
    reason: Any = None,
    reported_total: Any = None,
    draft_only: bool = False,
    label: str | None = None,
) -> dict[str, Any]:
    status = "failed" if failed else "unavailable" if unavailable else "empty" if not records else "success"
    if not complete and not unavailable and not failed:
        status = "partial"
    return {
        "id": source_id,
        "label": label or SOURCE_LABELS.get(source_id, source_id),
        "status": status,
        "completeness": "complete" if complete else "unknown" if unavailable or failed else "partial",
        "total_matching_records": int(reported_total) if reported_total is not None and complete else len(records) if complete else None,
        "returned_records": len(records),
        "additional_records_available": False if complete else None,
        **({"reason": str(reason)} if reason else {}),
        **({"draft_only": True} if draft_only else {}),
    }


def _canonical_catalogue(library: Any) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    gc_was_enabled = gc.isenabled()
    if gc_was_enabled:
        gc.disable()
    try:
        stream_loader = getattr(library, "iter_canonical_payload_stream", None)
        if callable(stream_loader):
            for data in stream_loader():
                if not isinstance(data, Mapping):
                    continue
                _append_canonical_payload(output, library, data)
            return output
        payload_loader = getattr(library, "iter_canonical_payloads", None)
        if callable(payload_loader):
            for data in payload_loader():
                if not isinstance(data, Mapping):
                    continue
                _append_canonical_payload(output, library, data)
            return output
        inventory = getattr(library, "objects_by_id", {})
        for object_id in sorted(inventory):
            obj = inventory[object_id]
            try:
                if not library._is_retrievable(obj, include_placeholders=False):
                    continue
            except (AttributeError, TypeError):
                if getattr(obj, "content_status", "") == "placeholder":
                    continue
            data = _as_mapping(obj)
            if not data:
                continue
            _append_canonical_payload(output, library, data, fallback_id=str(object_id), checked=True)
        return output
    finally:
        if gc_was_enabled:
            gc.enable()


def _append_canonical_payload(
    output: list[dict[str, Any]],
    library: Any,
    data: Mapping[str, Any],
    *,
    fallback_id: str = "",
    checked: bool = False,
) -> None:
    if not data:
        return
    if not checked:
        if data.get("content_status") in {"placeholder", "deprecated"}:
            return
        if data.get("review_status") == "rejected":
            return
    parent_id = str(data.get("id") or fallback_id)
    parent_type = data.get("type")
    parent_normalized_refs = _normalize_references(data.get("scripture_references"))
    source_values = _mapping_list(data.get("sources"))
    normalized_all_sources = _normalize_sources(source_values)
    subject_context = canonical_subject_context(data)
    subject_cache: dict[str, list[str]] = {}

    def subjects_for(evidence: Any) -> list[str]:
        key = str(evidence or "")
        cached = subject_cache.get(key)
        if cached is None:
            cached = list(dict.fromkeys(
                str(value) for value in subject_context(evidence) if str(value) in SUBJECT_LABELS
            ))
            subject_cache[key] = cached
        return cached

    source_cache: dict[Any, list[dict[str, Any]]] = {None: normalized_all_sources}

    def sources_for(source_ids: Any) -> list[dict[str, Any]]:
        if not isinstance(source_ids, (list, tuple)) or not source_ids:
            return normalized_all_sources
        wanted = {str(value) for value in source_ids}
        key = frozenset(wanted)
        cached = source_cache.get(key)
        if cached is None:
            cached = _normalize_sources([
                source for source in source_values if str(source.get("id") or "") in wanted
            ])
            source_cache[key] = cached
        return cached

    output.append(_record(
        "canonical_knowledge_library", f"ckl:{parent_id}",
        title=data.get("title") or parent_id,
        summary=data.get("summary") or data.get("historical_context") or data.get("description") or "",
        evidence=parent_type, references=parent_normalized_refs, sources=normalized_all_sources,
        subjects=subjects_for(parent_type),
        record_kind="object", navigation={"kind": "canonical_object", "target_id": parent_id},
        review_status=data.get("review_status"), content_status=data.get("content_status"),
        search_extra=_canonical_search_extra(data),
        _normalized_references=parent_normalized_refs,
        _normalized_sources=normalized_all_sources,
        _subject_ids=subjects_for(parent_type),
    ))
    parent_navigation = {"kind": "canonical_object", "target_id": parent_id}
    for record_kind, entries in (("evidence", data.get("evidence_items", [])), ("claim", data.get("claims", []))):
        for entry in _mapping_list(entries):
            local_id = str(entry.get("id") or "").strip()
            if not local_id:
                continue
            own_reference_values = entry.get("scripture_references")
            if isinstance(own_reference_values, (list, tuple)) and own_reference_values:
                normalized_refs = _normalize_references(own_reference_values)
            else:
                normalized_refs = parent_normalized_refs
            evidence_value = entry.get("evidence_type") or entry.get("claim_type")
            subjects = subjects_for(evidence_value)
            normalized_sources = sources_for(entry.get("source_ids"))
            output.append(_record(
                "canonical_knowledge_library", f"ckl:{parent_id}#{record_kind}:{local_id}",
                title=entry.get("title") or data.get("title") or parent_id,
                summary=entry.get("claim") or entry.get("description") or entry.get("note") or entry.get("text") or "",
                evidence=evidence_value,
                references=normalized_refs,
                sources=normalized_sources,
                subjects=subjects,
                record_kind=record_kind,
                navigation=parent_navigation,
                parent_id=parent_id,
                relationship_basis="recorded child or parent Scripture relationship",
                review_status=entry.get("review_status", data.get("review_status")),
                content_status=entry.get("content_status", data.get("content_status")),
                _normalized_references=normalized_refs,
                _normalized_sources=normalized_sources,
                _subject_ids=subjects,
            ))


def _from_narrative_item(item: Mapping[str, Any], source_id: str) -> dict[str, Any]:
    raw_id = str(item.get("id") or "")
    refs = list(item.get("applicable_passage_anchors") or item.get("passage_anchors") or [])
    subjects = [sid for sid in item.get("section_ids", []) if sid in SUBJECT_LABELS]
    evidence = str(item.get("evidence_category") or item.get("claim_type") or "")
    if evidence.casefold().replace("-", "_") in _LANGUAGE_TYPES:
        subjects.append("language_text")
    navigation = item.get("navigation") or {}
    target_id = str(navigation.get("target_id") or "") if isinstance(navigation, Mapping) else ""
    if source_id == "archaeology":
        identity_id = target_id or raw_id.removeprefix("archaeology:")
    elif source_id == "biblical_geography":
        record_kind = str(item.get("record_kind") or "").casefold()
        map_kind = "route" if "route" in record_kind else "place"
        identity_id = f"{map_kind}:{target_id or raw_id.removeprefix('maps:')}"
    else:
        identity_id = raw_id
    result = _record(
        source_id, identity_id,
        title=item.get("title") or item.get("object_type") or "Research observation",
        summary=item.get("claim_text") or item.get("description") or "",
        evidence=evidence,
        references=refs,
        sources=list(item.get("sources") or []),
        subjects=subjects,
        record_kind=item.get("record_kind") or "research_observation",
        navigation=dict(navigation) if isinstance(navigation, Mapping) else {},
        parent_id=item.get("parent_object_id") or item.get("object_id"),
        relationship_basis="explicit Scripture relationship",
        review_status=item.get("review_status"),
        content_status=item.get("content_status"),
        confidence=item.get("confidence"),
        certainty=item.get("certainty"),
        qualifications=item.get("rationale"),
        source_metadata=item.get("source_metadata"),
        raw_domain=item.get("domain"),
    )
    result["original_relationship_types"] = list(item.get("original_relationship_types") or [])
    return result


def _from_archaeology(item: Mapping[str, Any], *, context: bool = False) -> dict[str, Any]:
    links = item.get("matched_scripture_links") or item.get("scripture_links") or item.get("applicable_passage_anchors") or []
    refs = []
    for link in links if isinstance(links, (list, tuple)) else []:
        if not isinstance(link, Mapping):
            refs.append(link)
            continue
        reference = str(link.get("reference") or "").strip()
        if not reference and link.get("book") and link.get("chapter"):
            reference = _archaeology_reference(link)
        if reference:
            refs.append({
                "reference": reference,
                **({"relationship_type": link.get("relationship_type")} if link.get("relationship_type") else {}),
                **({"notes": link.get("notes")} if link.get("notes") else {}),
            })
    return _record(
        "archaeology", str(item.get("id") or ""),
        title=item.get("title") or item.get("name") or item.get("id"),
        summary=item.get("summary") or item.get("description") or item.get("biblical_relevance") or item.get("why_it_matters") or "",
        evidence=item.get("item_type") or item.get("evidence_category"),
        references=refs,
        subjects=["archaeology_ancient_history"],
        record_kind="archaeology_item",
        navigation={"kind": "archaeology_item", "target_id": str(item.get("id") or "")},
        relationship_basis="related historical context" if context else "recorded Scripture relationship",
        confidence=item.get("confidence"),
        qualifications=item.get("caution") or item.get("cautions") or item.get("interpretive_caution") or item.get("context_basis"),
        source_metadata=item.get("source") or {
            "id": item.get("source_id"), "title": item.get("source_name"),
            "url": item.get("source_url"), "source_type": item.get("source_type"),
        },
    )


def _archaeology_reference(link: Mapping[str, Any]) -> str:
    base = f"{link.get('book')} {link.get('chapter')}"
    start = link.get("verse_start")
    end = link.get("verse_end")
    if not start:
        return base
    return f"{base}:{start}" if not end or end == start else f"{base}:{start}-{end}"


def _from_map(item: Mapping[str, Any], kind: str) -> dict[str, Any]:
    refs = list(item.get("scripture_links") or item.get("related_references") or item.get("scripture_references") or [])
    record_id = str(item.get("id") or item.get("target_id") or "")
    return _record(
        "biblical_geography", f"{kind}:{record_id}",
        title=item.get("name") or item.get("title") or record_id,
        summary=item.get("description") or item.get("summary") or item.get("biblical_relevance") or "",
        evidence=item.get("place_type") or item.get("route_type") or item.get("confidence"),
        references=refs,
        sources=_as_dict_list(item.get("sources")) or ([item["source"]] if isinstance(item.get("source"), Mapping) else []),
        subjects=["biblical_geography"],
        record_kind=f"map_{kind}",
        navigation={"kind": "map_route" if kind == "route" else "map_place", "target_id": record_id},
        confidence=item.get("confidence"),
        qualifications=item.get("identification_notes") or item.get("notes"),
    )


def _from_naked_bible(item: Mapping[str, Any], *, editorial: bool) -> dict[str, Any]:
    relationships = list(item.get("scripture_relationships") or [])
    anchors = item.get("applicable_passage_anchors")
    references = list(anchors if isinstance(anchors, list) else relationships)
    episode = item.get("episode") or {}
    evidence = item.get("evidence_classification") or item.get("evidence_category")
    subjects = _naked_bible_subjects(item, evidence)
    scope = item.get("preview_collection") or item.get("research_collection") or ""
    publication_status = str(item.get("publication_status") or "").strip().casefold()
    community_review = bool(item.get("community_review")) or publication_status == "community_review"
    public_beta = publication_status in {"public_beta", "community_beta", "community_review"} and not editorial
    record = _record(
        "naked_bible_podcast", str(item.get("id") or ""),
        title=item.get("preview_title") or episode.get("title") or item.get("research_domain") or "Naked Bible Podcast observation",
        summary=item.get("original_explanation") or item.get("preview_summary") or item.get("short_reader_summary") or item.get("summary") or "",
        evidence=evidence,
        references=references,
        sources=[{
            "title": episode.get("title") or "Naked Bible Podcast",
            "author": item.get("speaker"),
            "locator": item.get("source_locator"),
            "url": item.get("official_source_url") or episode.get("episode_url"),
            "source_type": "podcast_episode",
        }],
        subjects=subjects,
        record_kind="research_observation",
        navigation={"kind": "naked_bible_observation", "target_id": str(item.get("id") or "")},
        relationship_basis="recorded Scripture relationship" if references else "general research without a supported passage anchor",
        review_status=item.get("review_status"),
        content_status="draft" if editorial else (
            "community_review" if community_review and public_beta else (
                "community_beta" if public_beta and publication_status == "community_beta" else (
                    "public_beta" if public_beta else item.get("content_status") or item.get("publication_status") or "publication_eligible"
                )
            )
        ),
        qualifications=item.get("interpretive_qualifications", []),
        source_metadata={
            "speaker": item.get("speaker"),
            "episode_number": episode.get("episode_number"),
            "episode_title": episode.get("title"),
            "official_source_url": item.get("official_source_url") or episode.get("episode_url"),
            "transcript_url": episode.get("transcript_url"),
            "source_locator": item.get("source_locator"),
            "comparative_literature": item.get("comparative_literature", []),
            "competing_interpretations": item.get("competing_interpretations", []),
            "verification_status": item.get("verification_status"),
            "community_review_reasons": item.get("community_review_reasons", []),
        },
        collection=scope,
        draft_only=editorial,
        raw_domain=item.get("research_domain"),
    )
    if public_beta:
        record["public_beta"] = True
        record["community_beta"] = True
        record["publication_status"] = publication_status or "public_beta"
        record["community_review"] = community_review
        record["review_label"] = item.get("review_label") or (
            "Community review · AI-assisted · not formally reviewed scholarship"
            if community_review
            else "Public beta · AI-assisted · not formally reviewed scholarship"
        )
        record["placeholder"] = bool(item.get("placeholder"))
        record["beta_disclosure"] = item.get("beta_disclosure") or ""
        if community_review:
            record["community_review_collection"] = "community_review"
        if item.get("transcript_overlap_corrected"):
            record["transcript_overlap_corrected"] = True
    return record


def _from_podcast_public(item: Mapping[str, Any], *, source: Any) -> dict[str, Any]:
    speaker = item.get("speaker") if isinstance(item.get("speaker"), Mapping) else {}
    locators = item.get("source_locators") if isinstance(item.get("source_locators"), list) else []
    relationships = item.get("scripture_relationships") if isinstance(item.get("scripture_relationships"), list) else []
    references: list[dict[str, Any]] = []
    for relationship in relationships:
        if not isinstance(relationship, Mapping):
            continue
        references.append({
            "reference": str(relationship.get("reference") or ""),
            "relationship": str(relationship.get("relationship_type") or ""),
            "relationship_basis": str(relationship.get("relationship_basis") or ""),
            "reference_role": str(relationship.get("role") or ""),
        })
    if not references:
        for role_key, relationship_type in (
            ("primary_scripture_references", "primary_passage"),
            ("related_scripture_references", "supporting_scripture"),
        ):
            for reference in item.get(role_key) or []:
                if isinstance(reference, str) and reference.strip():
                    references.append({
                        "reference": reference.strip(),
                        "relationship": relationship_type,
                    })
    locator_text = podcast_public.locator_text(locators)
    observation_id = str(item.get("observation_id") or "")
    episode_id = str(item.get("episode_id") or "")
    episode_title = str(item.get("episode_title") or "Podcast observation")
    publication_status = str(item.get("publication_status") or "eligible").strip().casefold()
    community_review = publication_status == "community_review"
    public_beta = publication_status in {"public_beta", "community_beta", "community_review"}
    source_id = str(source.source_id)
    source_label = str(source.label or source.source.get("name") or source_id)
    disclosure = str(source.disclosure or item.get("ai_disclosure") or "")
    record = _record(
        source_id,
        observation_id,
        title=episode_title,
        summary=item.get("observation") or "",
        evidence=(item.get("evidence_classifications") or [""])[0],
        references=references,
        sources=[{
            "id": f"{source_id}:episode:{episode_id}",
            "title": episode_title,
            "author": speaker.get("display_name"),
            "publisher": source.source.get("name"),
            "locator": locator_text,
            "url": item.get("official_source_url"),
            "source_type": "podcast_episode",
        }],
        subjects=item.get("research_subjects") or [],
        record_kind="research_observation",
        navigation={
            "kind": "podcast_public_observation",
            "target_id": observation_id,
            "source_id": source_id,
        },
        relationship_basis=(
            "recorded Scripture relationship" if references
            else "general research without a supported passage anchor"
        ),
        review_status="draft" if public_beta else "reviewed",
        content_status=(
            publication_status if public_beta else "publication_eligible"
        ),
        qualifications=item.get("interpretive_qualifications") or [],
        source_metadata={
            "source_id": source_id,
            "source_label": source_label,
            "source_name": source.source.get("name"),
            "source_attribution": source.source.get("attribution"),
            "source_rights_statement": source.source.get("rights_statement"),
            "source_disclosure": disclosure,
            "speaker": speaker,
            "episode_id": episode_id,
            "episode_title": episode_title,
            "official_source_url": item.get("official_source_url"),
            "source_locators": locators,
            "scripture_relationships": relationships,
            "speaker_argument_summary": item.get("speaker_argument_summary"),
            "evidence_boundary_note": item.get("evidence_boundary_note"),
            "competing_interpretations": item.get("competing_interpretations") or [],
            "interpretive_qualifications": item.get("interpretive_qualifications") or [],
            "original_language_observations": item.get("original_language_observations") or [],
            "ai_assisted": bool(item.get("ai_assisted")),
            "ai_disclosure": item.get("ai_disclosure"),
            "provenance": item.get("provenance") or {},
            "publication_status": publication_status,
            "review_label": item.get("review_label"),
            "beta_disclosure": disclosure,
            "rights_statement": item.get("rights_statement"),
            "source_artifact_version": source.dataset.get("source_artifact_version"),
            "source_artifact_sha256": source.artifact_sha256,
        },
        collection="",
        draft_only=False,
        raw_domain=source_label,
        source_label=source_label,
    )
    record["publication_status"] = publication_status
    record["review_label"] = item.get("review_label") or ""
    record["beta_disclosure"] = disclosure
    if public_beta:
        record["public_beta"] = True
        record["community_beta"] = True
        record["community_review"] = community_review
    if community_review:
        record["community_review_collection"] = "community_review"
    return record


def _record(
    source_id: str,
    raw_id: str,
    *,
    title: Any,
    summary: Any,
    evidence: Any = "",
    references: Any = (),
    sources: Any = (),
    subjects: Any = (),
    record_kind: Any = "research_observation",
    navigation: Any = None,
    parent_id: Any = None,
    relationship_basis: str = "recorded source relationship",
    review_status: Any = None,
    content_status: Any = None,
    confidence: Any = None,
    certainty: Any = None,
    qualifications: Any = None,
    source_metadata: Any = None,
    collection: Any = "",
    draft_only: bool = False,
    search_extra: Any = "",
    raw_domain: Any = "",
    source_label: str | None = None,
    _normalized_references: list[dict[str, Any]] | None = None,
    _normalized_sources: list[dict[str, Any]] | None = None,
    _subject_ids: list[str] | None = None,
) -> dict[str, Any]:
    refs = list(_normalized_references) if _normalized_references is not None else _normalize_references(references)
    subject_ids = list(_subject_ids) if _subject_ids is not None else list(dict.fromkeys(
        str(value) for value in subjects if str(value) in SUBJECT_LABELS
    ))
    subject_labels = [SUBJECT_LABELS[value] for value in subject_ids]
    normalized_sources = (
        list(_normalized_sources) if _normalized_sources is not None else _normalize_sources(sources)
    )
    record = {
        "record_identity": f"{source_id}|{raw_id}",
        "id": raw_id,
        "source_id": source_id,
        "source_label": source_label or SOURCE_LABELS.get(source_id, source_id),
        "title": str(title or "Research observation"),
        "summary": str(summary or ""),
        "record_kind": str(record_kind or "research_observation"),
        "evidence_classification": str(evidence or ""),
        "references": refs,
        "relationship_basis": relationship_basis if refs else "no supported passage anchor recorded",
        "subject_ids": subject_ids,
        "subject_labels": subject_labels,
        "sources": normalized_sources,
        "navigation": dict(navigation) if type(navigation) is dict else dict(navigation) if isinstance(navigation, Mapping) else {},
    }
    if parent_id:
        record["parent_id"] = str(parent_id)
    if review_status is not None:
        record["review_status"] = review_status
    if content_status is not None:
        record["content_status"] = content_status
    if confidence is not None:
        record["confidence"] = confidence
    if certainty is not None:
        record["certainty"] = certainty
    if qualifications not in (None, "", [], {}):
        record["qualifications"] = qualifications
    if source_metadata not in (None, "", [], {}):
        record["source_metadata"] = source_metadata
    if collection:
        record["collection"] = collection
    if draft_only:
        record["draft_only"] = True
    if raw_domain:
        record["original_domain"] = str(raw_domain)
    if search_extra:
        record["search_extra"] = _text_value(search_extra)
    return record


def _normalize_references(values: Any) -> list[dict[str, Any]]:
    if not isinstance(values, (list, tuple)):
        return []
    result: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for value in values:
        data = value if type(value) is dict else value if isinstance(value, Mapping) else _as_mapping(value)
        reference = str(data.get("reference") or data.get("scripture_reference") or "").strip() if data else str(value or "").strip()
        relationship = str(data.get("relationship") or data.get("relationship_type") or "").strip() if data else ""
        if not reference:
            continue
        signature = (reference, relationship, str(data.get("scope") or "") if data else "")
        if signature in seen:
            continue
        seen.add(signature)
        entry: dict[str, Any] = {"reference": reference}
        if relationship:
            entry["relationship"] = relationship
        if data:
            scope_value = data.get("relationship_scope") or data.get("scope")
            if scope_value:
                entry["scope"] = scope_value
            notes = data.get("notes")
            if notes:
                entry["notes"] = notes
            association_status = data.get("association_status")
            if association_status:
                entry["association_status"] = association_status
            review_label = data.get("review_label")
            if review_label:
                entry["review_label"] = review_label
            grounding_status = data.get("grounding_status")
            if grounding_status:
                entry["grounding_status"] = grounding_status
            relationship_basis = data.get("relationship_basis")
            if relationship_basis:
                entry["relationship_basis"] = relationship_basis
            reference_role = data.get("reference_role")
            if reference_role:
                entry["reference_role"] = reference_role
        result.append(entry)
    return result


def _normalize_sources(values: Any) -> list[dict[str, Any]]:
    if not isinstance(values, (list, tuple)):
        return []
    result = []
    seen = set()
    source_keys = (
        "id", "title", "author", "publisher", "year", "locator", "url", "source_type", "details_available"
    )
    for value in values:
        data = value if type(value) is dict else value if isinstance(value, Mapping) else _as_mapping(value)
        if not data:
            continue
        identity = str(data.get("id") or data.get("url") or data.get("title") or "")
        if not identity or identity in seen:
            continue
        seen.add(identity)
        entry = {}
        for key in source_keys:
            field_value = data.get(key)
            if field_value not in (None, "", []):
                entry[key] = field_value
        result.append(entry)
    return result


def _filter_reference_spans(reference: str) -> tuple[Any, ...]:
    """Parse a reference filter, including comma-separated verse selections."""
    text = str(reference or "").strip()
    if not text:
        return ()
    spans = standard_reference_spans(text)
    if spans:
        return spans
    match = re.match(r"^(.+?)\s+(\d+)\s*:\s*(.+)$", text)
    if not match:
        return ()
    book_chapter = f"{match.group(1)} {match.group(2)}"
    combined: list[Any] = []
    for part in re.split(r"[,;]", match.group(3)):
        candidate = part.strip()
        if candidate:
            combined.extend(standard_reference_spans(f"{book_chapter}:{candidate}"))
    return tuple(combined)


def _record_reference_spans(record: Mapping[str, Any]) -> tuple[Any, ...]:
    spans: list[Any] = []
    for anchor in record.get("references", []):
        ref = anchor.get("reference") if isinstance(anchor, Mapping) else anchor
        spans.extend(_filter_reference_spans(str(ref or "")))
    return tuple(spans)


def _selected_verse_spans(query: Mapping[str, Any]) -> tuple[Any, ...]:
    selected = query.get("selected_verses") or ()
    if not selected:
        return ()
    book_chapter = f"{query['book']} {query['chapter']}"
    spans: list[Any] = []
    for verse in selected:
        spans.extend(standard_reference_spans(f"{book_chapter}:{verse}"))
    return tuple(spans)


def _matches_selected_verses(
    record: Mapping[str, Any],
    query: Mapping[str, Any],
    *,
    selected_spans: tuple[Any, ...] | None = None,
) -> bool:
    selected = query.get("selected_verses") or ()
    if not selected:
        return True
    spans = selected_spans if selected_spans is not None else _selected_verse_spans(query)
    if not spans:
        return False
    record_spans = _record_reference_spans(record)
    return any(
        scripture_reference_overlaps(selected_span, record_span)
        for selected_span in spans
        for record_span in record_spans
    )


def _matches_reference_filter(
    record: Mapping[str, Any],
    reference: str,
    *,
    reference_spans: tuple[Any, ...] | None = None,
    record_spans: tuple[Any, ...] | None = None,
) -> bool:
    if not reference:
        return True
    if reference_spans is None:
        try:
            reference_spans = _filter_reference_spans(reference)
        except (TypeError, ValueError):
            return False
    if not reference_spans:
        return False
    spans = record_spans if record_spans is not None else _record_reference_spans(record)
    return any(
        scripture_reference_overlaps(reference_span, record_span)
        for reference_span in reference_spans
        for record_span in spans
    )


def _append_searchable_parts(parts: list[str], value: Any) -> None:
    if type(value) is str:
        parts.append(value)
    elif type(value) is dict:
        for entry in value.values():
            _append_searchable_parts(parts, entry)
    elif isinstance(value, Mapping):
        for entry in value.values():
            _append_searchable_parts(parts, entry)
    elif type(value) in (list, tuple, set) or isinstance(value, (list, tuple, set)):
        for entry in value:
            _append_searchable_parts(parts, entry)
    elif value is None:
        parts.append("")
    else:
        parts.append(str(value))


def _searchable_text(record: Mapping[str, Any]) -> str:
    parts: list[str] = []
    for key, value in record.items():
        if key not in {"navigation", "draft_only"}:
            _append_searchable_parts(parts, value)
    return " ".join(parts).casefold()


def _matches_text(
    record: Mapping[str, Any],
    query: str,
    *,
    query_spans: tuple[Any, ...] | None = None,
    record_spans: tuple[Any, ...] | None = None,
    searchable_lookup: Any = None,
) -> bool:
    if not query:
        return True
    if query_spans is None:
        try:
            query_spans = standard_reference_spans(query)
        except (TypeError, ValueError):
            query_spans = ()
    if query_spans:
        spans = record_spans if record_spans is not None else _record_reference_spans(record)
        if any(
            scripture_reference_overlaps(query_span, record_span)
            for query_span in query_spans
            for record_span in spans
        ):
            return True
    text = searchable_lookup(record) if callable(searchable_lookup) else _searchable_text(record)
    return query.casefold() in text


def _facets(records: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    labels = _source_label_map()
    subjects = Counter(subject for record in records for subject in record["subject_ids"])
    sources = Counter(record["source_id"] for record in records)
    evidence = Counter(record["evidence_classification"] for record in records if record.get("evidence_classification"))
    return {
        "subjects": [{"id": key, "label": SUBJECT_LABELS[key], "count": subjects[key]} for key, _ in SUBJECTS if subjects[key]],
        "sources": [
            {"id": key, "label": labels.get(key, key), "count": sources[key]}
            for key in sorted(sources)
        ],
        "evidence_classifications": [{"id": key, "label": key.replace("_", " "), "count": evidence[key]} for key in sorted(evidence)],
    }


def _deduplicate(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for record in records:
        identity = str(record.get("record_identity") or "")
        if not identity:
            continue
        prior = result.get(identity)
        if prior is None:
            result[identity] = record
            continue
        prior = deepcopy(prior)
        result[identity] = prior
        refs = _normalize_references([*prior.get("references", []), *record.get("references", [])])
        prior["references"] = refs
        if refs and prior.get("relationship_basis") == "no supported passage anchor recorded":
            prior["relationship_basis"] = record.get("relationship_basis") or "recorded source relationship"
        prior["subject_ids"] = list(dict.fromkeys([*prior.get("subject_ids", []), *record.get("subject_ids", [])]))
        prior["subject_labels"] = [SUBJECT_LABELS[value] for value in prior["subject_ids"]]
        prior["sources"] = _normalize_sources([*prior.get("sources", []), *record.get("sources", [])])
        if record.get("original_relationship_types"):
            prior["original_relationship_types"] = list(dict.fromkeys([
                *prior.get("original_relationship_types", []), *record["original_relationship_types"],
            ]))
    return list(result.values())


def _deduplicate_rows(records: list[Any]) -> list[Any]:
    result: dict[str, Any] = {}
    for record in records:
        identity = str(record.get("record_identity") or "")
        if not identity:
            continue
        prior = result.get(identity)
        if prior is None:
            result[identity] = record
            continue
        prior_full = deepcopy(_materialize_catalogue_row(prior))
        incoming = _materialize_catalogue_row(record)
        refs = _normalize_references([*prior_full.get("references", []), *incoming.get("references", [])])
        prior_full["references"] = refs
        if refs and prior_full.get("relationship_basis") == "no supported passage anchor recorded":
            prior_full["relationship_basis"] = incoming.get("relationship_basis") or "recorded source relationship"
        prior_full["subject_ids"] = list(dict.fromkeys([*prior_full.get("subject_ids", []), *incoming.get("subject_ids", [])]))
        prior_full["subject_labels"] = [SUBJECT_LABELS[value] for value in prior_full["subject_ids"]]
        prior_full["sources"] = _normalize_sources([*prior_full.get("sources", []), *incoming.get("sources", [])])
        if incoming.get("original_relationship_types"):
            prior_full["original_relationship_types"] = list(dict.fromkeys([
                *prior_full.get("original_relationship_types", []),
                *incoming["original_relationship_types"],
            ]))
        result[identity] = prior_full
    return list(result.values())


def _parse_selected_verses(value: Any) -> tuple[int, ...]:
    if isinstance(value, str):
        values = value.split(",") if value.strip() else []
    elif isinstance(value, (list, tuple)):
        values = value
    else:
        values = []
    try:
        result = tuple(sorted({int(item) for item in values if str(item).strip()}))
    except (TypeError, ValueError) as exc:
        raise UnifiedResearchError("selected verses must be positive integers") from exc
    if any(value < 1 for value in result) or len(result) > 200:
        raise UnifiedResearchError("selected verses must be positive integers")
    return result


def _canonical_book(book: Any) -> str:
    value = str(book or "").strip()
    return value


def _passage_reference(query: Mapping[str, Any]) -> str:
    base = f"{query['book']} {query['chapter']}"
    start, end = query.get("verse_start"), query.get("verse_end")
    if not start:
        return base
    return f"{base}:{start}" if not end or end == start else f"{base}:{start}-{end}"


def _query_fingerprint(query: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(query, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:18]


def _encode_cursor(offset: int, fingerprint: str) -> str:
    raw = json.dumps({"offset": offset, "query": fingerprint}, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_cursor(value: str, query: Mapping[str, Any]) -> int:
    if not value:
        return 0
    try:
        raw = base64.urlsafe_b64decode(str(value) + "=" * (-len(str(value)) % 4))
        data = json.loads(raw)
        offset = int(data["offset"])
    except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise UnifiedResearchError("invalid continuation cursor") from exc
    if offset < 0 or data.get("query") != _query_fingerprint(query):
        raise UnifiedResearchError("continuation cursor does not match this query")
    return offset


def _references_from(value: Any) -> list[Any]:
    if not isinstance(value, (list, tuple)):
        return []
    output = []
    for entry in value:
        data = entry if isinstance(entry, Mapping) else _as_mapping(entry)
        output.append(data if data else entry)
    return output


def _source_values(source_ids: Any, all_sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(source_ids, (list, tuple)) or not source_ids:
        return all_sources
    wanted = {str(value) for value in source_ids}
    return [source for source in all_sources if str(source.get("id") or "") in wanted]


def _canonical_search_extra(data: Mapping[str, Any]) -> str:
    fields = (
        "historical_context", "ancient_near_east_context", "hebraic_worldview", "second_temple_context",
        "canonical_context", "later_christian_reception", "literary_context", "covenantal_significance",
        "major_themes", "interpretive_disputes", "keywords", "intertextuality", "hebrew_words", "greek_words",
    )
    return " ".join(str(data.get(key) or "") for key in fields)


def _as_mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        try:
            data = to_dict()
            return dict(data) if isinstance(data, Mapping) else {}
        except Exception:  # noqa: BLE001 - one source record must not break the library
            return {}
    try:
        return dict(vars(value))
    except (TypeError, AttributeError):
        return {}


def _as_dict_list(values: Any) -> list[dict[str, Any]]:
    if not isinstance(values, (list, tuple)):
        return []
    return [data for value in values if (data := _as_mapping(value))]


def _mapping_list(values: Any) -> list[Mapping[str, Any]]:
    if not isinstance(values, (list, tuple)):
        return []
    result: list[Mapping[str, Any]] = []
    for value in values:
        data = value if type(value) is dict else value if isinstance(value, Mapping) else _as_mapping(value)
        if data:
            result.append(data)
    return result


def _normalize_filter(value: Any) -> str:
    return re.sub(r"[\s-]+", "_", str(value or "").strip().casefold())


def _text_value(value: Any) -> str:
    parts: list[str] = []
    stack: list[Any] = [value]
    while stack:
        entry = stack.pop()
        if isinstance(entry, Mapping):
            stack.extend(reversed(list(entry.values())))
        elif isinstance(entry, (list, tuple, set)):
            stack.extend(reversed(list(entry)))
        elif entry is None:
            parts.append("")
        else:
            parts.append(str(entry))
    return " ".join(parts)


__all__ = [
    "SUBJECTS", "SUBJECT_LABELS", "SOURCE_LABELS", "UnifiedResearchError", "UnifiedResearchService",
]
