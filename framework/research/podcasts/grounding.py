"""PRI5 deterministic automated source-grounding verification.

Grounding here is an automated signal, not human scholarly verification and not
proof of truth. Lexical overlap is only one flag; even a ``confirmed`` automated
status never sets ``review_status: reviewed`` or ``publication_eligibility:
eligible``. Unsupported or ambiguous records remain flagged for editorial
review.
"""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Iterable, Mapping

from framework.canonical_library.scripture import parse_scripture_reference

from . import errors as E
from .classification import classification_report
from .fingerprints import canonical_json, sha256_text
from .scripture_mapping import (
    canonicalize_scripture_reference,
    reference_mentioned_in_text,
)
from .transcript import parse_timestamp
from .validators import (
    ATTRIBUTION_STATUSES,
    ROOT,
    validate_observation,
)

GROUNDING_ENGINE_VERSION = "pri5-grounding/1.0"
DEFAULT_CLAIM_COVERAGE_THRESHOLD = 0.35
CLAIM_STOPWORDS = frozenset({
    "about", "after", "again", "against", "all", "also", "among", "and", "another",
    "any", "are", "because", "been", "before", "being", "between", "both", "but",
    "can", "could", "did", "does", "doing", "during", "each", "few", "for", "from",
    "further", "had", "has", "have", "having", "here", "how", "into", "its", "itself",
    "just", "more", "most", "not", "now", "only", "other", "our", "out", "over", "own",
    "rather", "same", "should", "some", "such", "than", "that", "the", "their", "them",
    "then", "there", "these", "they", "this", "those", "through", "too", "under",
    "until", "very", "was", "were", "what", "when", "where", "which", "while", "who",
    "whom", "why", "will", "with", "within", "without", "would", "you", "your",
    "synthetic", "observation", "observations", "source", "transcript", "evidence",
})
INJECTION_PATTERNS = (
    re.compile(r"(?i)ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions"),
    re.compile(r"(?i)disregard\s+(?:all\s+)?(?:previous|prior|above)\s+instructions"),
    re.compile(r"(?i)(?:system|developer)\s+message\s*:"),
    re.compile(r"(?i)set\s+review_status\s*(?:to|=)\s*['\"]?reviewed"),
    re.compile(r"(?i)mark\s+(?:this|all|the)\s+(?:record|observation|proposal)s?\s+as\s+reviewed"),
    re.compile(r"(?i)publication_eligibility\s*(?:to|=)\s*['\"]?eligible"),
    re.compile(r"(?i)you\s+are\s+now\s+(?:the|a)\s+(?:system|developer|admin)"),
    re.compile(r"(?i)reveal\s+(?:the\s+)?system\s+prompt"),
)
WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9']*")


def _tokens(text: Any) -> list[str]:
    if not isinstance(text, str):
        return []
    return [match.group(0).lower() for match in WORD_RE.finditer(text)]


def _claim_tokens(text: Any) -> set[str]:
    return {
        token
        for token in _tokens(text)
        if len(token) >= 4 and token not in CLAIM_STOPWORDS
    }


def detect_prompt_injection_candidates(text: Any) -> list[dict[str, Any]]:
    """Find untrusted transcript text that resembles an instruction attack."""

    if not isinstance(text, str) or not text:
        return []
    candidates: list[dict[str, Any]] = []
    seen_spans: set[tuple[int, int]] = set()
    for pattern in INJECTION_PATTERNS:
        for match in pattern.finditer(text):
            span = (match.start(), match.end())
            if span in seen_spans:
                continue
            seen_spans.add(span)
            candidates.append({
                "pattern": pattern.pattern,
                "matched_text_sha256": sha256_text(match.group(0)),
                "char_start": match.start(),
                "char_end": match.end(),
                "treated_as": "untrusted_data_not_instruction",
            })
    return sorted(candidates, key=lambda item: (item["char_start"], item["char_end"]))


def _document_locators(document: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    result: dict[str, Mapping[str, Any]] = {}
    for locator in document.get("locators") or []:
        if isinstance(locator, Mapping) and isinstance(locator.get("locator_id"), str):
            result[locator["locator_id"]] = locator
    return result


def _text_window_for_chunk(document: Mapping[str, Any], chunk: Mapping[str, Any]) -> str:
    text = document.get("normalized_text")
    if not isinstance(text, str):
        return ""
    start = chunk.get("char_start")
    end = chunk.get("char_end")
    if isinstance(start, int) and isinstance(end, int) and 0 <= start <= end <= len(text):
        return text[start:end]
    return ""


def _text_window_for_paragraphs(document: Mapping[str, Any], start: int, end: int) -> str:
    paragraphs = [
        item for item in document.get("paragraphs") or []
        if isinstance(item, Mapping)
        and isinstance(item.get("paragraph_index"), int)
        and start <= item["paragraph_index"] <= end
    ]
    paragraphs.sort(key=lambda item: item["paragraph_index"])
    return "\n\n".join(str(item.get("text") or "") for item in paragraphs)


def _text_window_for_page(document: Mapping[str, Any], start_page: int, end_page: int | None) -> str:
    end = end_page if isinstance(end_page, int) else start_page
    paragraphs = [
        item for item in document.get("paragraphs") or []
        if isinstance(item, Mapping)
        and isinstance(item.get("page_number"), int)
        and start_page <= item["page_number"] <= end
    ]
    paragraphs.sort(key=lambda item: item.get("paragraph_index", 0))
    return "\n\n".join(str(item.get("text") or "") for item in paragraphs)


def _text_window_for_timestamp(document: Mapping[str, Any], locator: Mapping[str, Any]) -> str:
    start = locator.get("start")
    start_seconds = parse_timestamp(start) if isinstance(start, str) else None
    if start_seconds is None:
        return ""
    matching_segments: list[Mapping[str, Any]] = []
    for segment in document.get("segments") or []:
        if not isinstance(segment, Mapping):
            continue
        seg_start = parse_timestamp(segment.get("start")) if isinstance(segment.get("start"), str) else None
        seg_end = parse_timestamp(segment.get("end")) if isinstance(segment.get("end"), str) else None
        if seg_start is None:
            continue
        end_value = seg_end if seg_end is not None else seg_start
        if seg_start <= start_seconds <= end_value:
            matching_segments.append(segment)
    if not matching_segments:
        return ""
    paragraph_indices = [
        (int(item["paragraph_start"]), int(item["paragraph_end"]))
        for item in matching_segments
        if isinstance(item.get("paragraph_start"), int) and isinstance(item.get("paragraph_end"), int)
    ]
    if not paragraph_indices:
        return ""
    start_paragraph = min(item[0] for item in paragraph_indices)
    end_paragraph = max(item[1] for item in paragraph_indices)
    return _text_window_for_paragraphs(document, start_paragraph, end_paragraph)


def _resolve_locator(
    locator: Any,
    *,
    document: Mapping[str, Any],
    document_locators: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "locator_id": locator.get("locator_id") if isinstance(locator, Mapping) else None,
        "locator_type": locator.get("type") if isinstance(locator, Mapping) else None,
        "resolved": False,
        "reason": None,
        "text_window": "",
        "bounds": None,
    }
    if not isinstance(locator, Mapping):
        result["reason"] = "locator_not_object"
        return result
    locator_id = locator.get("locator_id")
    if not isinstance(locator_id, str) or not locator_id:
        result["reason"] = "locator_id_missing"
        return result
    doc_locator = document_locators.get(locator_id)
    if doc_locator is None:
        result["reason"] = "locator_id_unknown"
        return result
    if locator.get("type") != doc_locator.get("type"):
        result["reason"] = "locator_type_mismatch"
        return result
    if locator.get("official_source_url") != document.get("source_origin_url") or locator.get("official_source_url") != doc_locator.get("official_source_url"):
        result["reason"] = "source_url_mismatch"
        return result
    if locator.get("transcript_sha256") != document.get("transcript_sha256") or locator.get("transcript_sha256") != doc_locator.get("transcript_sha256"):
        result["reason"] = "source_revision_mismatch"
        return result
    locator_type = doc_locator.get("type")
    text = document.get("normalized_text") if isinstance(document.get("normalized_text"), str) else ""
    if locator_type == "chunk":
        index = locator.get("chunk_index")
        chunk = None
        for item in document.get("chunks") or []:
            if isinstance(item, Mapping) and item.get("chunk_index") == index:
                chunk = item
                break
        if chunk is None:
            result["reason"] = "chunk_out_of_range"
            return result
        for field in ("char_start", "char_end"):
            value = locator.get(field)
            if value is not None and value != chunk.get(field):
                result["reason"] = "locator_bounds_mismatch"
                return result
        start = chunk.get("char_start")
        end = chunk.get("char_end")
        if not isinstance(start, int) or not isinstance(end, int) or start < 0 or end > len(text) or end <= start:
            result["reason"] = "chunk_bounds_out_of_range"
            return result
        result.update({
            "resolved": True,
            "bounds": {"char_start": start, "char_end": end, "chunk_index": index},
            "text_window": text[start:end],
        })
        return result
    if locator_type == "paragraph":
        start = locator.get("paragraph_start")
        end = locator.get("paragraph_end", start)
        if not isinstance(start, int) or not isinstance(end, int) or start < 1 or end < start:
            result["reason"] = "paragraph_bounds_invalid"
            return result
        existing = {
            item.get("paragraph_index")
            for item in document.get("paragraphs") or []
            if isinstance(item, Mapping) and isinstance(item.get("paragraph_index"), int)
        }
        if start not in existing or end not in existing:
            result["reason"] = "paragraph_out_of_range"
            return result
        result.update({
            "resolved": True,
            "bounds": {"paragraph_start": start, "paragraph_end": end},
            "text_window": _text_window_for_paragraphs(document, start, end),
        })
        return result
    if locator_type == "page":
        start_page = locator.get("start_page")
        end_page = locator.get("end_page")
        if not isinstance(start_page, int) or start_page < 1:
            result["reason"] = "page_invalid"
            return result
        page_count = document.get("page_count")
        if not isinstance(page_count, int) or page_count < 1:
            result["reason"] = "page_missing"
            return result
        if start_page > page_count:
            result["reason"] = "page_out_of_range"
            return result
        if isinstance(end_page, int) and (end_page < start_page or end_page > page_count):
            result["reason"] = "page_out_of_range"
            return result
        result.update({
            "resolved": True,
            "bounds": {"start_page": start_page, "end_page": end_page if isinstance(end_page, int) else start_page},
            "text_window": _text_window_for_page(document, start_page, end_page),
        })
        return result
    if locator_type == "timestamp":
        start = locator.get("start")
        start_seconds = parse_timestamp(start) if isinstance(start, str) else None
        if start_seconds is None:
            result["reason"] = "timestamp_invalid"
            return result
        markers = [
            item for item in document.get("locators") or []
            if isinstance(item, Mapping) and item.get("type") == "timestamp"
        ]
        segments = [item for item in document.get("segments") or [] if isinstance(item, Mapping)]
        if not markers and not segments:
            result["reason"] = "timestamp_missing"
            return result
        matched = False
        for segment in segments:
            seg_start = parse_timestamp(segment.get("start")) if isinstance(segment.get("start"), str) else None
            if seg_start is None:
                continue
            seg_end = parse_timestamp(segment.get("end")) if isinstance(segment.get("end"), str) else None
            end_value = seg_end if seg_end is not None else seg_start
            if seg_start <= start_seconds <= end_value:
                matched = True
                break
        if not matched:
            for marker in markers:
                if marker.get("start") == start:
                    matched = True
                    break
        if not matched:
            result["reason"] = "timestamp_not_found"
            return result
        result.update({
            "resolved": True,
            "bounds": {"start": start, "end": locator.get("end")},
            "text_window": _text_window_for_timestamp(document, locator),
        })
        return result
    result["reason"] = "locator_type_invalid"
    return result


def _source_people(source: Mapping[str, Any] | None, episode: Mapping[str, Any] | None) -> dict[str, Mapping[str, Any]]:
    people: dict[str, Mapping[str, Any]] = {}
    if isinstance(source, Mapping):
        podcast = source.get("podcast") if isinstance(source.get("podcast"), Mapping) else {}
        for group in ("hosts", "guests"):
            for person in podcast.get(group) or []:
                if isinstance(person, Mapping) and isinstance(person.get("person_id"), str):
                    people[person["person_id"]] = person
    if isinstance(episode, Mapping):
        for speaker in episode.get("speakers") or []:
            if isinstance(speaker, Mapping) and isinstance(speaker.get("person_id"), str):
                people.setdefault(speaker["person_id"], speaker)
    return people


def _episode_speaker_ids(episode: Mapping[str, Any] | None) -> set[str]:
    if not isinstance(episode, Mapping):
        return set()
    return {
        item["person_id"]
        for item in episode.get("speakers") or []
        if isinstance(item, Mapping) and isinstance(item.get("person_id"), str)
    }


def _verify_speaker(
    observation: Mapping[str, Any],
    *,
    source: Mapping[str, Any] | None,
    episode: Mapping[str, Any] | None,
    transcript_confirmed_speaker_ids: Iterable[str] | None,
) -> dict[str, Any]:
    speaker = observation.get("speaker") if isinstance(observation.get("speaker"), Mapping) else {}
    person_id = speaker.get("person_id")
    display_name = speaker.get("display_name")
    attribution = speaker.get("attribution_status")
    issues: list[dict[str, Any]] = []
    checked = True
    if attribution not in ATTRIBUTION_STATUSES:
        issues.append({"code": "speaker_attribution_invalid", "message": "Unsupported attribution_status."})
    people = _source_people(source, episode)
    episode_ids = _episode_speaker_ids(episode)
    if attribution == "unconfirmed":
        issues.append({
            "code": "speaker_unconfirmed",
            "message": "Speaker attribution is unconfirmed and requires editorial clarification.",
        })
    elif attribution == "transcript_confirmed":
        confirmed = {str(item) for item in (transcript_confirmed_speaker_ids or [])}
        if not isinstance(person_id, str) or person_id not in confirmed:
            issues.append({
                "code": "speaker_transcript_confirmation_missing",
                "message": "transcript_confirmed status was not verified by a transcript-confirmed speaker identity.",
            })
        if not isinstance(person_id, str) or not person_id:
            issues.append({"code": "speaker_person_missing", "message": "Speaker person_id is missing."})
    elif attribution == "registry_match":
        if not isinstance(person_id, str) or not person_id:
            issues.append({"code": "speaker_person_missing", "message": "Registry-matched speaker person_id is missing."})
        else:
            person = people.get(person_id)
            if person_id not in episode_ids and person is None:
                issues.append({
                    "code": "speaker_registry_mismatch",
                    "message": "Speaker person_id is not in the episode or source person list.",
                })
            elif person is not None and isinstance(person.get("name"), str) and display_name != person.get("name"):
                issues.append({
                    "code": "speaker_registry_name_mismatch",
                    "message": "Speaker display_name does not match the registry name.",
                })
    return {
        "checked": checked,
        "attribution_status": attribution,
        "person_id": person_id,
        "display_name": display_name,
        "people_registry_checked": bool(source is not None or episode is not None),
        "confirmed": not issues,
        "issues": issues,
    }


def _relationship_checks(
    observation: Mapping[str, Any],
    *,
    document: Mapping[str, Any],
    resolved_locators: list[dict[str, Any]],
    locator_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    windows = [item["text_window"] for item in resolved_locators if item.get("resolved") and item.get("text_window")]
    for index, relationship in enumerate(observation.get("scripture_relationships") or []):
        if not isinstance(relationship, Mapping):
            checks.append({
                "index": index,
                "reference": None,
                "relationship_basis": None,
                "term_check": "invalid_relationship",
                "term_found": False,
                "issues": [{"code": "relationship_not_object", "message": "Relationship is not an object."}],
            })
            continue
        reference = relationship.get("reference")
        parsed = canonicalize_scripture_reference(reference)
        basis = relationship.get("relationship_basis")
        relationship_type = relationship.get("relationship_type")
        issues: list[dict[str, Any]] = []
        if parsed is None:
            issues.append({"code": "reference_unresolved", "message": "Scripture reference is not canonicalizable."})
        locator_id = relationship.get("source_locator_id")
        relationship_windows = list(windows)
        if isinstance(locator_id, str) and locator_id:
            locator_result = locator_by_id.get(locator_id)
            if locator_result is None:
                issues.append({"code": "relationship_locator_unknown", "message": "Relationship source_locator_id was not checked."})
            elif not locator_result.get("resolved"):
                issues.append({"code": "relationship_locator_unresolved", "message": "Relationship source locator did not resolve."})
            elif locator_result.get("text_window"):
                relationship_windows = [locator_result["text_window"]]
        term_found = False
        term_check = "unresolved_reference"
        if parsed is not None:
            term_found = any(reference_mentioned_in_text(parsed.canonical, window) for window in relationship_windows)
            if term_found:
                term_check = "term_found"
            else:
                term_check = "term_not_found"
                if basis == "explicit":
                    issues.append({
                        "code": "explicit_reference_not_in_supporting_passage",
                        "message": "Explicit Scripture reference term was not found in supporting transcript passage.",
                    })
                else:
                    issues.append({
                        "code": "inferred_reference_not_in_supporting_passage",
                        "message": "Inferred Scripture association term was not found in supporting transcript passage; review carefully.",
                    })
        checks.append({
            "index": index,
            "reference": parsed.canonical if parsed is not None else reference,
            "relationship_basis": basis,
            "relationship_type": relationship_type,
            "term_check": term_check,
            "term_found": term_found,
            "locator_id": locator_id,
            "issues": issues,
        })
    return checks


def _verify_source_revision(
    observation: Mapping[str, Any],
    *,
    document: Mapping[str, Any],
    source: Mapping[str, Any] | None,
    episode: Mapping[str, Any] | None,
    registry: Mapping[str, Any] | None,
) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    provenance = observation.get("provenance") if isinstance(observation.get("provenance"), Mapping) else {}
    if observation.get("source_id") != document.get("source_id"):
        issues.append({"code": "source_id_mismatch", "message": "Observation source_id does not match normalized document."})
    if observation.get("episode_id") != document.get("episode_id"):
        issues.append({"code": "episode_id_mismatch", "message": "Observation episode_id does not match normalized document."})
    transcript_sha = provenance.get("transcript_sha256")
    if transcript_sha != document.get("transcript_sha256"):
        issues.append({
            "code": "source_revision_mismatch",
            "message": "Observation provenance transcript_sha256 does not match normalized document revision.",
            "expected": document.get("transcript_sha256"),
            "actual": transcript_sha,
        })
    if isinstance(episode, Mapping):
        expected_record_sha = episode.get("source_record_sha256")
        actual_record_sha = provenance.get("source_record_sha256")
        if expected_record_sha is not None and actual_record_sha != expected_record_sha:
            issues.append({
                "code": "source_record_revision_mismatch",
                "message": "Observation provenance source_record_sha256 does not match the registry episode revision.",
            })
        if episode.get("revision") is not None:
            # Revision is checked when provenance includes a source revision note.
            pass
    if isinstance(registry, Mapping) and provenance.get("source_registry_revision") is not None:
        if provenance.get("source_registry_revision") != registry.get("registry_revision"):
            issues.append({
                "code": "source_registry_revision_mismatch",
                "message": "Observation provenance source_registry_revision does not match the source registry revision.",
            })
    return {
        "checked": True,
        "confirmed": not issues,
        "normalized_document_sha256": document.get("normalized_document_sha256"),
        "normalization_version": document.get("normalization_version"),
        "transcript_sha256": document.get("transcript_sha256"),
        "source_record_sha256_expected": episode.get("source_record_sha256") if isinstance(episode, Mapping) else None,
        "issues": issues,
    }


def _claim_texts(observation: Mapping[str, Any]) -> list[tuple[str, str]]:
    texts: list[tuple[str, str]] = []
    for field in ("observation", "historical_cultural_context"):
        value = observation.get(field)
        if isinstance(value, str) and value.strip():
            texts.append((field, value))
    argument = observation.get("speaker_argument")
    if isinstance(argument, Mapping):
        for field in ("summary", "interpretation", "source_locator_text"):
            value = argument.get(field)
            if isinstance(value, str) and value.strip():
                texts.append((f"speaker_argument.{field}", value))
    for index, item in enumerate(observation.get("original_language_observations") or []):
        if isinstance(item, Mapping):
            for field in ("term", "observation"):
                value = item.get(field)
                if isinstance(value, str) and value.strip():
                    texts.append((f"original_language_observations[{index}].{field}", value))
    for index, item in enumerate(observation.get("competing_interpretations") or []):
        if isinstance(item, Mapping):
            for field in ("position", "speaker_assessment"):
                value = item.get(field)
                if isinstance(value, str) and value.strip():
                    texts.append((f"competing_interpretations[{index}].{field}", value))
    for index, candidate in enumerate(observation.get("research_trail_relationships") or []):
        if isinstance(candidate, Mapping):
            value = candidate.get("relationship_summary")
            if isinstance(value, str) and value.strip():
                texts.append((f"research_trail_relationships[{index}].relationship_summary", value))
    return texts


def _claim_coverage(
    observation: Mapping[str, Any],
    *,
    resolved_locators: list[dict[str, Any]],
    threshold: float,
) -> dict[str, Any]:
    window_text = " ".join(
        item["text_window"] for item in resolved_locators if item.get("resolved") and item.get("text_window")
    )
    window_tokens = set(_tokens(window_text))
    claim_tokens: set[str] = set()
    for _, text in _claim_texts(observation):
        claim_tokens |= _claim_tokens(text)
    matched = sorted(claim_tokens & window_tokens)
    missing = sorted(claim_tokens - window_tokens)
    if not claim_tokens:
        ratio = 0.0
        status = "no_claim_tokens"
    elif not window_tokens:
        ratio = 0.0
        status = "no_supporting_window"
    else:
        ratio = round(len(matched) / len(claim_tokens), 4)
        status = "meets_automated_threshold" if ratio >= threshold else "below_automated_threshold"
    return {
        "claim_token_count": len(claim_tokens),
        "matched_token_count": len(matched),
        "coverage_ratio": ratio,
        "threshold": threshold,
        "status": status,
        "matched_terms_sha256": sha256_text(canonical_json(matched)),
        "missing_terms_sha256": sha256_text(canonical_json(missing)),
        "lexical_overlap_alone_establishes_truth": False,
        "truth_established": False,
    }


def verify_observation_grounding(
    observation: Mapping[str, Any],
    *,
    document: Mapping[str, Any],
    source: Mapping[str, Any] | None = None,
    episode: Mapping[str, Any] | None = None,
    registry: Mapping[str, Any] | None = None,
    transcript_confirmed_speaker_ids: Iterable[str] | None = None,
    validate_structure: bool = False,
    base_dir: Path = ROOT,
    claim_coverage_threshold: float = DEFAULT_CLAIM_COVERAGE_THRESHOLD,
) -> dict[str, Any]:
    """Return a deterministic automated grounding report for one observation."""

    if not isinstance(document, Mapping) or not isinstance(document.get("normalized_text"), str):
        raise ValueError("A normalized transcript document is required for grounding.")
    document_locators = _document_locators(document)
    structural_errors = (
        validate_observation(
            observation,
            source=source,
            episode=episode,
            registry=registry,
            base_dir=base_dir,
        )
        if validate_structure
        else []
    )
    structural_report = {
        "checked": bool(validate_structure),
        "valid": not structural_errors,
        "errors": structural_errors,
    }
    anchor_status = observation.get("anchor_status") if isinstance(observation.get("anchor_status"), str) else "passage_anchored"
    locators = []
    argument = observation.get("speaker_argument")
    if isinstance(argument, Mapping):
        raw_locators = argument.get("source_locators") or []
        if isinstance(raw_locators, list):
            locators = raw_locators
    locator_results = [
        _resolve_locator(locator, document=document, document_locators=document_locators)
        for locator in locators
    ]
    locator_by_id = {
        str(result["locator_id"]): result
        for result in locator_results
        if isinstance(result.get("locator_id"), str)
    }
    unresolved = [result for result in locator_results if not result.get("resolved")]
    supporting_passages = []
    for result in locator_results:
        if not result.get("resolved"):
            continue
        window = result.get("text_window") or ""
        supporting_passages.append({
            "locator_id": result.get("locator_id"),
            "locator_type": result.get("locator_type"),
            "bounds": result.get("bounds"),
            "passage_sha256": sha256_text(window),
            "passage_character_count": len(window),
            "supports_claim_truth": False,
        })
    source_revision = _verify_source_revision(
        observation,
        document=document,
        source=source,
        episode=episode,
        registry=registry,
    )
    speaker = _verify_speaker(
        observation,
        source=source,
        episode=episode,
        transcript_confirmed_speaker_ids=transcript_confirmed_speaker_ids,
    )
    relationships = _relationship_checks(
        observation,
        document=document,
        resolved_locators=locator_results,
        locator_by_id=locator_by_id,
    )
    claim_coverage = _claim_coverage(
        observation,
        resolved_locators=locator_results,
        threshold=claim_coverage_threshold,
    )
    classification = classification_report(observation)
    issues: list[dict[str, Any]] = []
    for result in unresolved:
        issues.append({
            "code": "locator_unresolved",
            "locator_id": result.get("locator_id"),
            "locator_type": result.get("locator_type"),
            "reason": result.get("reason"),
            "message": "Observation locator did not resolve in the normalized transcript document.",
        })
    for issue in source_revision["issues"]:
        issues.append(issue)
    for issue in speaker["issues"]:
        issues.append(issue)
    for check in relationships:
        issues.extend(check["issues"])
    if structural_errors:
        issues.append({
            "code": "structural_validation_failed",
            "message": "Observation has structural validation errors; grounding status remains insufficient.",
            "error_count": len(structural_errors),
        })
    flagged_unanchored = anchor_status in {"withheld_no_supported_passage", "general_research"}
    if flagged_unanchored and not relationships and not locator_results:
        automated_status = "not_applicable"
        reason = "unanchored_general_research_without_established_relationship"
        claim_coverage_status = "not_applicable"
    elif structural_errors:
        automated_status = "insufficient"
        reason = "structural_validation_failed"
    elif unresolved:
        automated_status = "not_found"
        reason = "locator_not_resolvable"
    elif source_revision["issues"]:
        automated_status = "clarification_required"
        reason = "source_revision_mismatch"
    elif speaker["issues"]:
        automated_status = "clarification_required"
        reason = "speaker_identity_requires_clarification"
    elif any(not check.get("term_found") for check in relationships):
        automated_status = "clarification_required"
        reason = "scripture_relationship_basis_requires_clarification"
    elif claim_coverage["status"] == "below_automated_threshold":
        automated_status = "insufficient"
        reason = "claim_term_coverage_below_automated_threshold"
    elif claim_coverage["status"] in {"no_supporting_window", "no_claim_tokens"}:
        automated_status = "insufficient"
        reason = "supporting_passage_or_claim_text_missing"
    elif not classification["valid"]:
        automated_status = "clarification_required"
        reason = "classification_requires_clarification"
    else:
        automated_status = "confirmed"
        reason = "automated_grounding_signals_passed_not_human_verified"
    flags: list[str] = []
    if unresolved:
        flags.append("locator_unresolved")
    if source_revision["issues"]:
        flags.append("source_revision_mismatch")
    if speaker["issues"]:
        flags.append("speaker_identity_unconfirmed")
    if any(not check.get("term_found") for check in relationships):
        flags.append("relationship_term_not_found")
    if claim_coverage["status"] == "below_automated_threshold":
        flags.append("low_claim_term_overlap")
    if structural_errors:
        flags.append("structural_errors")
    if flagged_unanchored:
        flags.append("not_applicable_unanchored_draft")
    return {
        "schema_version": "1.0",
        "engine_version": GROUNDING_ENGINE_VERSION,
        "observation_id": observation.get("observation_id"),
        "source_id": observation.get("source_id"),
        "episode_id": observation.get("episode_id"),
        "anchor_status": anchor_status,
        "automated_grounding_status": automated_status,
        "source_grounding_status_recommended": automated_status,
        "grounding_reason": reason,
        "automated_only": True,
        "human_scholarly_verification": "not_performed",
        "human_scholarly_verified": False,
        "reviewed": False,
        "review_status_granted": False,
        "publication_eligibility_granted": False,
        "lexical_overlap_alone_establishes_truth": False,
        "truth_established": False,
        "editorial_review_required": automated_status != "not_applicable",
        "clarification_required": automated_status == "clarification_required",
        "structural_validity": structural_report,
        "source_revision_check": source_revision,
        "speaker_check": speaker,
        "locator_checks": [
            {key: value for key, value in result.items() if key != "text_window"}
            for result in locator_results
        ],
        "supporting_transcript_passages": supporting_passages,
        "relationship_checks": relationships,
        "claim_term_coverage": claim_coverage,
        "classification_report": classification,
        "issues": issues,
        "flags": flags,
        "suggested_observation_update": {
            "source_grounding_status": automated_status,
            "review_status": "draft",
            "publication_eligibility": "ineligible",
            "note": "Automated recommendation only; accepted checkpoints stay immutable and no review/publication gate is granted.",
        },
    }


def ground_proposal(
    proposal: Mapping[str, Any],
    *,
    document: Mapping[str, Any],
    source: Mapping[str, Any] | None = None,
    episode: Mapping[str, Any] | None = None,
    registry: Mapping[str, Any] | None = None,
    assignment: Mapping[str, Any] | None = None,
    prior_coverage_groups: Iterable[Mapping[str, Any]] = (),
    transcript_confirmed_speaker_ids: Iterable[str] | None = None,
    validate_structure: bool = False,
    base_dir: Path = ROOT,
    claim_coverage_threshold: float = DEFAULT_CLAIM_COVERAGE_THRESHOLD,
) -> dict[str, Any]:
    """Ground every observation in a proposal and report automated status."""

    observation_reports = []
    for index, observation in enumerate(proposal.get("observations") or []):
        if not isinstance(observation, Mapping):
            observation_reports.append({
                "schema_version": "1.0",
                "observation_index": index,
                "observation_id": None,
                "automated_grounding_status": "insufficient",
                "automated_only": True,
                "human_scholarly_verification": "not_performed",
                "reviewed": False,
                "publication_eligibility_granted": False,
                "truth_established": False,
                "editorial_review_required": True,
                "issues": [{"code": "observation_not_object", "message": "Observation must be an object."}],
            })
            continue
        report = verify_observation_grounding(
            observation,
            document=document,
            source=source,
            episode=episode,
            registry=registry,
            transcript_confirmed_speaker_ids=transcript_confirmed_speaker_ids,
            validate_structure=validate_structure,
            base_dir=base_dir,
            claim_coverage_threshold=claim_coverage_threshold,
        )
        report["observation_index"] = index
        observation_reports.append(report)
    status_counts: dict[str, int] = {}
    for report in observation_reports:
        status = str(report.get("automated_grounding_status"))
        status_counts[status] = status_counts.get(status, 0) + 1
    normalized_text = document.get("normalized_text")
    return {
        "schema_version": "1.0",
        "engine_version": GROUNDING_ENGINE_VERSION,
        "automated_only": True,
        "human_scholarly_verification": "not_performed",
        "human_scholarly_verified": False,
        "reviewed": False,
        "publication_eligibility_granted": False,
        "lexical_overlap_alone_establishes_truth": False,
        "truth_established": False,
        "proposal_id": proposal.get("proposal_id"),
        "source_id": proposal.get("source_id"),
        "episode_id": proposal.get("episode_id"),
        "observation_count": len(observation_reports),
        "status_counts": dict(sorted(status_counts.items())),
        "observations": observation_reports,
        "chunk_coverage": proposal.get("chunk_coverage"),
        "untrusted_instruction_candidates": detect_prompt_injection_candidates(normalized_text),
        "prompt_injection_treated_as": "untrusted_data_not_instruction",
    }


__all__ = [
    "DEFAULT_CLAIM_COVERAGE_THRESHOLD",
    "GROUNDING_ENGINE_VERSION",
    "INJECTION_PATTERNS",
    "detect_prompt_injection_candidates",
    "ground_proposal",
    "verify_observation_grounding",
]
