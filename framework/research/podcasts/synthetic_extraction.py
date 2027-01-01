"""PRI5 deterministic synthetic research extraction for tests and smoke runs.

This module never calls a network service or model. It derives concise draft
observations from synthetic fixture cues so the complete extraction-to-
validation pipeline can be exercised with the fake worker and inbox adapter.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Mapping

from .chunking import build_extraction_chunk_plan, select_assigned_chunks
from .fingerprints import (
    episode_fingerprint,
    proposal_fingerprint,
    proposal_id_hash8,
    sha256_bytes,
)
from .grounding import detect_prompt_injection_candidates
from .scripture_mapping import (
    build_scripture_relationship,
    canonicalize_scripture_reference,
    find_scripture_mentions,
    scripture_arrays_from_relationships,
)

PRI5_SYNTHETIC_ENGINE_VERSION = "pri5-synthetic-extraction/1.0"
INFERRED_CONTEXT_RE = re.compile(r"(?i)(inferred thematic association|echoes|not\s+explicitly|thematic association|draws a connection)")
RESEARCH_TRAIL_RE = re.compile(r"(?i)research trail")
COMPETING_RE = re.compile(r"(?i)(competing interpretation|some interpreters|others argue)")
LANGUAGE_RE = re.compile(r"(?i)\b(hebrew|aramaic|greek)\s+term\s+([a-z0-9'-]+)")
KEYWORD_SUBJECTS = (
    ("divine_council_cosmic_geography", ("divine council", "cosmic geography", "heavenly assembly", "sons of god")),
    ("archaeology_ancient_history", ("ancient near east", "second temple", "greco-roman", "archaeology", "archaeological", "historical context")),
    ("biblical_geography", ("geography", "geographical", "jordan", "hazor", "jerusalem", "wilderness")),
    ("language_text", ("hebrew", "aramaic", "greek", "lingual", "term")),
    ("biblical_narrative", ("literary", "chiasm", "narrative", "structure", "narrative connection")),
    ("people_events_relationships", ("passover", "moses", "abraham", "david", "paul", "people")),
    ("themes_biblical_connections", ("theological", "theology", "covenant", "theme", "interpretation", "qualification")),
)
KEYWORD_CLASSIFICATIONS = (
    ("language_observation", ("hebrew", "aramaic", "greek")),
    ("literary_observation", ("literary", "chiasm", "narrative structure")),
    ("historical_context", ("ancient near east", "second temple", "greco-roman", "archaeology", "archaeological", "historical context")),
    ("theological_interpretation", ("theological", "theology", "covenant", "divine council", "cosmic geography")),
)


def _slug(value: Any) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")
    return cleaned[-60:] or "episode"


def _valid_role(role: Any) -> str:
    allowed = {"host", "guest", "teacher", "narrator", "unknown"}
    return str(role) if role in allowed else "unknown"


def _subjects_for_text(text: str) -> list[str]:
    lowered = text.casefold()
    subjects = [
        subject
        for subject, phrases in KEYWORD_SUBJECTS
        if any(phrase in lowered for phrase in phrases)
    ]
    if not subjects:
        subjects = ["themes_biblical_connections"]
    return list(dict.fromkeys(subjects))


def _classifications_for_text(text: str) -> list[str]:
    lowered = text.casefold()
    classifications = [
        classification
        for classification, phrases in KEYWORD_CLASSIFICATIONS
        if any(phrase in lowered for phrase in phrases)
    ]
    if "secondary_source" not in " ".join(classifications):
        classifications.insert(0, "secondary_source_interpretation")
    return list(dict.fromkeys(classifications))


def _synthetic_speaker(
    source: Mapping[str, Any],
    *,
    ambiguous_speaker: bool,
) -> dict[str, Any]:
    if ambiguous_speaker:
        return {
            "person_id": None,
            "display_name": "Unidentified speaker (synthetic)",
            "role": "unknown",
            "attribution_status": "unconfirmed",
        }
    podcast = source.get("podcast") if isinstance(source.get("podcast"), Mapping) else {}
    for group in ("hosts", "guests"):
        for person in podcast.get(group) or []:
            if (
                isinstance(person, Mapping)
                and isinstance(person.get("person_id"), str)
                and isinstance(person.get("name"), str)
            ):
                return {
                    "person_id": person.get("person_id"),
                    "display_name": person.get("name"),
                    "role": _valid_role(person.get("role") or ("host" if group == "hosts" else "guest")),
                    "attribution_status": "registry_match",
                }
    return {
        "person_id": None,
        "display_name": "Unknown speaker (synthetic)",
        "role": "unknown",
        "attribution_status": "unconfirmed",
    }


def _rights_snapshot(source: Mapping[str, Any]) -> dict[str, str]:
    rights = source.get("rights") if isinstance(source.get("rights"), Mapping) else {}
    snapshot: dict[str, str] = {}
    for dimension in ("acquisition", "processing", "quotation", "publication"):
        decision = rights.get(dimension) if isinstance(rights.get(dimension), Mapping) else {}
        snapshot[dimension] = str(decision.get("status") or "unknown")
    return snapshot


def _chunk_locator(
    chunk: Mapping[str, Any],
    *,
    fabricated: bool,
) -> dict[str, Any]:
    locator = dict(chunk.get("source_locator") or {})
    if fabricated:
        original_index = locator.get("chunk_index")
        locator["chunk_index"] = (int(original_index) if isinstance(original_index, int) else 0) + 1000
    return locator


def _sentence_with_cue(text: str, cue: str) -> str:
    lowered = text.casefold()
    position = lowered.find(cue)
    if position < 0:
        return ""
    start = max(0, lowered.rfind(". ", 0, position))
    end_candidates = [idx for idx in (lowered.find(". ", position), lowered.find("\n", position)) if idx >= 0]
    end = min(end_candidates) if end_candidates else len(text)
    return text[start:end + 1].strip() if end < len(text) else text[start:].strip()


def _explicit_and_inferred_refs(text: str) -> tuple[list[str], list[str]]:
    explicit: list[str] = []
    inferred: list[str] = []
    sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
    for sentence in sentences:
        mentions = find_scripture_mentions(sentence)
        if not mentions:
            continue
        if INFERRED_CONTEXT_RE.search(sentence):
            for mention in mentions:
                if mention.canonical not in inferred:
                    inferred.append(mention.canonical)
        else:
            for mention in mentions:
                if mention.canonical not in explicit:
                    explicit.append(mention.canonical)
    if not inferred and INFERRED_CONTEXT_RE.search(text):
        # A research trail cue without an explicit reference still maybe
        # mentions a book in another sentence; only infer a reference already
        # mentioned in this chunk so the synthetic worker never invents one.
        for mention in find_scripture_mentions(text):
            if mention.canonical not in inferred and mention.canonical not in explicit:
                inferred.append(mention.canonical)
    return explicit, inferred


def _base_observation(
    *,
    observation_id: str,
    source_id: str,
    episode_id: str,
    source: Mapping[str, Any],
    episode: Mapping[str, Any],
    document: Mapping[str, Any],
    speaker: Mapping[str, Any],
    locators: list[dict[str, Any]],
    text: str,
    observation_text: str,
    speaker_summary: str,
    relationships: list[dict[str, Any]],
    anchor_status: str,
    publication_status: str,
    source_registry_revision: int,
) -> dict[str, Any]:
    primary_refs, related_refs = scripture_arrays_from_relationships(relationships)
    subjects = _subjects_for_text(text)
    classifications = _classifications_for_text(text)
    locator_id = locators[0].get("locator_id") if locators and isinstance(locators[0].get("locator_id"), str) else None
    source_hash = episode.get("source_record_sha256")
    if not isinstance(source_hash, str) or len(source_hash) != 64:
        source_hash = episode_fingerprint(episode)
    transcript_sha = document.get("transcript_sha256")
    if not isinstance(transcript_sha, str) or len(transcript_sha) != 64:
        transcript_sha = hashlib.sha256(b"synthetic-pri5").hexdigest()
    normalization_version = str(document.get("normalization_version") or "1.0")
    lowered = text.casefold()
    language_items: list[dict[str, Any]] = []
    for match in LANGUAGE_RE.finditer(text):
        language = match.group(1).lower()
        term = match.group(2).lower()
        item: dict[str, Any] = {
            "language": language,
            "term": term,
            "observation": f"The speaker treats {language} term {term} as relevant to this passage discussion.",
            "qualification": "Speaker language claim only; no independent lexical verification is claimed.",
        }
        if locator_id:
            item["source_locator_id"] = locator_id
        language_items.append(item)
    competing: list[dict[str, Any]] = []
    if COMPETING_RE.search(text):
        position = "The speaker reports a competing interpretation about this passage."
        candidate: dict[str, Any] = {
            "position": position,
            "advocate_or_tradition": "Unspecified synthetic tradition",
            "speaker_assessment": "Reported as a competing interpretation, not automatically combined.",
        }
        if locator_id:
            candidate["basis_locator_id"] = locator_id
        competing.append(candidate)
    qualifications = [
        "Draft speaker interpretation; no independent scholarly verification has been performed."
    ]
    if not primary_refs and not related_refs:
        qualifications.append("No Scripture passage relationship is established for this record.")
    if "divine council" in lowered or "cosmic geography" in lowered:
        qualifications.append("Divine Council and cosmic geography language remains a speaker claim requiring review.")
    historical = (
        "The speaker reports historical context from the ancient world; this draft treats it as a speaker claim, not independently verified history."
        if any(cue in lowered for cue in ("historical context", "ancient near east", "second temple", "greco-roman", "archaeology", "archaeological"))
        else "No independent historical context verification is claimed in this draft observation."
    )
    trail_relationships: list[dict[str, Any]] = []
    if RESEARCH_TRAIL_RE.search(text) and (primary_refs or related_refs):
        trail_relationships.append({
            "candidate_id": f"{_slug(episode_id)}-trail-{hashlib.sha256(observation_id.encode()).hexdigest()[:8]}",
            "title": "Synthetic candidate research trail relationship",
            "relationship_summary": "Candidate relationship proposed by the synthetic worker for editorial review.",
            "relationship_basis": "inferred" if related_refs and not primary_refs else "explicit",
            "related_observation_id": None,
            "basis_locator_id": locator_id,
            "status": "candidate",
        })
    observation: dict[str, Any] = {
        "schema_version": "1.0",
        "observation_id": observation_id,
        "source_id": source_id,
        "episode_id": episode_id,
        "official_source_url": episode.get("episode_url"),
        "speaker": dict(speaker),
        "anchor_status": anchor_status,
        "observation": observation_text,
        "speaker_argument": {
            "summary": speaker_summary,
            "source_locators": [dict(locator) for locator in locators],
        },
        "primary_scripture_references": primary_refs,
        "related_scripture_references": related_refs,
        "scripture_relationships": relationships,
        "research_subjects": subjects,
        "evidence_classifications": classifications,
        "research_domain": ", ".join(subjects),
        "historical_cultural_context": historical,
        "original_language_observations": language_items,
        "interpretive_qualifications": qualifications,
        "competing_interpretations": competing,
        "verified_evidence": [],
        "evidence_boundary_note": "Synthetic draft derived from transcript speaker claims; automated signals do not establish truth or formal review.",
        "ai_assisted": True,
        "ai_disclosure": "AI-assisted draft research derived from synthetic material. Not formally reviewed scholarship.",
        "source_grounding_status": "unverified",
        "duplicate_status": "unique",
        "review_status": "draft",
        "editorial_disposition": "pending",
        "publication_eligibility": "ineligible",
        "publication_status": publication_status,
        "rights": _rights_snapshot(source),
        "provenance": {
            "source_registry_revision": int(source_registry_revision),
            "source_record_sha256": source_hash,
            "transcript_sha256": transcript_sha,
            "normalization_engine_version": normalization_version,
        },
        "revision": 1,
    }
    if trail_relationships:
        observation["research_trail_relationships"] = trail_relationships
    return observation


def build_pri5_synthetic_proposal(
    *,
    source: Mapping[str, Any],
    episode: Mapping[str, Any],
    normalized_doc: Mapping[str, Any],
    job_id: str,
    session_id: str,
    prompt_sha256: str,
    input_fingerprint: str,
    assigned_chunk_indices: list[int] | None = None,
    chunk_plan: Mapping[str, Any] | None = None,
    adapter_id: str = "fake",
    budget_minutes: int = 45,
    started_at: str = "2026-02-01T12:30:00Z",
    source_registry_revision: int = 1,
    behavior: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a PRI5 structured proposal with chunk coverage for synthetic cues."""

    merged = dict(behavior or {})
    source_id = str(source.get("source_id") or normalized_doc.get("source_id") or "")
    episode_id = str(episode.get("episode_id") or normalized_doc.get("episode_id") or "")
    transcript_sha = normalized_doc.get("transcript_sha256")
    if not isinstance(transcript_sha, str) or len(transcript_sha) != 64:
        transcript_sha = hashlib.sha256(b"synthetic-pri5").hexdigest()
    plan = dict(chunk_plan) if isinstance(chunk_plan, Mapping) else build_extraction_chunk_plan(normalized_doc)
    if assigned_chunk_indices is None:
        assigned_chunk_indices = select_assigned_chunks(plan)
    assigned = [int(index) for index in assigned_chunk_indices]
    plan_by_index = {int(chunk["chunk_index"]): chunk for chunk in plan["chunks"]}
    normalized_text = normalized_doc.get("normalized_text") if isinstance(normalized_doc.get("normalized_text"), str) else ""
    ambiguous_speaker = bool(merged.get("ambiguous_speaker"))
    fabricated_locator = bool(merged.get("fabricated_locator"))
    unanchored_mode = merged.get("unanchored_mode")
    forced_text = merged.get("force_observation_text")
    force_same_text = bool(merged.get("force_same_observation_text"))
    fabricated_relationship = bool(merged.get("fabricated_relationship_reference"))
    speaker = _synthetic_speaker(source, ambiguous_speaker=ambiguous_speaker)
    publication_status = "draft"
    observations: list[dict[str, Any]] = []
    chunk_coverage: list[dict[str, Any]] = []
    observation_counter = 0
    episode_slug = _slug(episode_id)
    for chunk_index in assigned:
        chunk = plan_by_index.get(chunk_index)
        if chunk is None:
            continue
        chunk_coverage.append({
            "chunk_index": chunk_index,
            "char_start": chunk["char_start"],
            "char_end": chunk["char_end"],
            "paragraph_start": chunk["paragraph_start"],
            "paragraph_end": chunk["paragraph_end"],
            "complete": True,
            "notes": "Synthetic deterministic fake worker inspected this assigned chunk.",
        })
        start = chunk["char_start"]
        end = chunk["char_end"]
        chunk_text = normalized_text[start:end] if 0 <= start < end <= len(normalized_text) else ""
        locator = _chunk_locator(chunk, fabricated=fabricated_locator)
        locators = [locator]
        if unanchored_mode:
            if observation_counter == 0:
                mode = str(unanchored_mode) if unanchored_mode in {"general_research", "withheld_no_supported_passage"} else "general_research"
                publication_status = "withheld" if mode == "withheld_no_supported_passage" else "draft"
                observation_counter += 1
                obs_id = f"{source_id}:obs:pri5-{episode_slug}-unanchored"
                observations.append(_base_observation(
                    observation_id=obs_id,
                    source_id=source_id,
                    episode_id=episode_id,
                    source=source,
                    episode=episode,
                    document=normalized_doc,
                    speaker=speaker,
                    locators=[],
                    text=chunk_text,
                    observation_text="General synthetic research note without a claimed Scripture passage.",
                    speaker_summary="General synthetic research summary without a fabricated passage relationship.",
                    relationships=[],
                    anchor_status=mode,
                    publication_status=publication_status,
                    source_registry_revision=source_registry_revision,
                ))
            continue
        explicit_refs, inferred_refs = _explicit_and_inferred_refs(chunk_text)
        if explicit_refs:
            relationships = []
            for position, reference in enumerate(explicit_refs):
                relationship_type = "primary_passage" if position == 0 else "explicit_cross_reference"
                role = "primary" if position == 0 else "related"
                relationship = build_scripture_relationship(
                    reference,
                    role=role,
                    relationship_type=relationship_type,
                    basis_note="Synthetic worker found the reference in an explicit speaker statement in the assigned chunk.",
                    source_locator_id=locator.get("locator_id"),
                )
                relationships.append(relationship)
            observation_counter += 1
            obs_id = f"{source_id}:obs:pri5-{episode_slug}-c{chunk_index}-explicit-{observation_counter}"
            if force_same_text:
                text_value = str(forced_text or f"A concise synthetic observation links {explicit_refs[0]} with divine council themes for duplicate review.")
            else:
                text_value = f"The speaker presents {explicit_refs[0]} as a primary passage in the episode discussion."
            observations.append(_base_observation(
                observation_id=obs_id,
                source_id=source_id,
                episode_id=episode_id,
                source=source,
                episode=episode,
                document=normalized_doc,
                speaker=speaker,
                locators=locators,
                text=chunk_text,
                observation_text=text_value,
                speaker_summary=f"The speaker explicitly references {', '.join(explicit_refs)} in the assigned chunk.",
                relationships=relationships,
                anchor_status="passage_anchored",
                publication_status=publication_status,
                source_registry_revision=source_registry_revision,
            ))
        if inferred_refs:
            inferred_relationships = [
                build_scripture_relationship(
                    reference,
                    role="related",
                    relationship_type="literary_theological_connection",
                    basis_note="Synthetic worker marked an inferred thematic association, not an explicit speaker citation.",
                    relationship_basis="inferred",
                    source_locator_id=locator.get("locator_id"),
                    association_status="inferred",
                )
                for reference in inferred_refs
            ]
            observation_counter += 1
            obs_id = f"{source_id}:obs:pri5-{episode_slug}-c{chunk_index}-inferred-{observation_counter}"
            text_value = (
                str(forced_text)
                if forced_text
                else f"The speaker draws an inferred thematic association with {inferred_refs[0]} without an explicit citation."
            )
            observations.append(_base_observation(
                observation_id=obs_id,
                source_id=source_id,
                episode_id=episode_id,
                source=source,
                episode=episode,
                document=normalized_doc,
                speaker=speaker,
                locators=locators,
                text=chunk_text,
                observation_text=text_value,
                speaker_summary=f"The speaker draws an inferred thematic association with {inferred_refs[0]}.",
                relationships=inferred_relationships,
                anchor_status="passage_anchored",
                publication_status=publication_status,
                source_registry_revision=source_registry_revision,
            ))
        if not explicit_refs and not inferred_refs:
            # A chunk with no Scripture cue does not force a research category
            # or invent a passage relationship. It is still recorded as covered.
            continue
        if fabricated_relationship and explicit_refs:
            # Add a structurally valid but unsupported Scripture relationship
            # to exercise relationship-term grounding flags.
            fake_ref = "Obadiah 1"
            parsed = canonicalize_scripture_reference(fake_ref)
            if parsed is not None and parsed.canonical not in explicit_refs:
                observation_counter += 1
                obs_id = f"{source_id}:obs:pri5-{episode_slug}-c{chunk_index}-fabricated-rel-{observation_counter}"
                relationship = build_scripture_relationship(
                    parsed.canonical,
                    role="primary",
                    relationship_type="primary_passage",
                    basis_note="Synthetic worker claims an unsupported explicit reference.",
                    source_locator_id=locator.get("locator_id"),
                )
                observations.append(_base_observation(
                    observation_id=obs_id,
                    source_id=source_id,
                    episode_id=episode_id,
                    source=source,
                    episode=episode,
                    document=normalized_doc,
                    speaker=speaker,
                    locators=locators,
                    text=chunk_text,
                    observation_text="The speaker is said to cite Obadiah 1 in the synthetic chunk.",
                    speaker_summary="Fabricated synthetic relationship for grounding tests.",
                    relationships=[relationship],
                    anchor_status="passage_anchored",
                    publication_status=publication_status,
                    source_registry_revision=source_registry_revision,
                ))
    if not observations and not chunk_coverage:
        chunk_coverage = []
    non_research_reason = None
    if not observations:
        non_research_reason = "Synthetic assigned chunks contained no supported research cue."
    coverage_text = (
        "Synthetic fake worker recorded coverage only for its assigned chunks; "
        "unassigned chunks remain unprocessed until a later session."
    )
    hash8 = proposal_id_hash8(
        source_id=source_id,
        job_id=job_id,
        episode_id=episode_id,
        input_fingerprint_value=input_fingerprint,
    )
    envelope: dict[str, Any] = {
        "schema_version": "1.0",
        "proposal_id": f"{source_id}:prop:{job_id}:{episode_id}:{hash8}",
        "job_id": job_id,
        "source_id": source_id,
        "episode_id": episode_id,
        "prompt_sha256": prompt_sha256,
        "input_fingerprint": input_fingerprint,
        "session": {
            "worker_adapter": adapter_id,
            "session_id": session_id,
            "model_label": "deterministic-synthetic-fake-pri5" if adapter_id == "fake" else "generic-inbox-pri5",
            "budget_minutes": int(budget_minutes),
            "started_at": started_at,
            "ended_at": started_at,
        },
        "proposed_at": started_at,
        "episode_coverage_notes": coverage_text,
        "chunk_coverage": chunk_coverage,
        "observations": observations,
        "non_research_reason": non_research_reason,
    }
    computed = proposal_fingerprint(envelope)
    for observation in observations:
        observation["provenance"]["proposal_sha256"] = computed
    envelope["proposal_sha256"] = computed
    return envelope


__all__ = [
    "PRI5_SYNTHETIC_ENGINE_VERSION",
    "build_pri5_synthetic_proposal",
]
