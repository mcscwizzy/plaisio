"""PRI5 exact and near-duplicate detection without automatic deletion/merging.

Duplicate reports keep every member record, source, speaker, and provenance
intact. Different speakers discussing similar ideas keep independent source
attribution. Conflicting interpretations are flagged for manual review and are
never combined automatically.
"""

from __future__ import annotations

from difflib import SequenceMatcher
from typing import Any, Iterable, Mapping

from . import errors as E
from .fingerprints import canonical_json, sha256_text

DUPLICATE_ENGINE_VERSION = "pri5-duplicates/1.0"
DEFAULT_NEAR_DUPLICATE_THRESHOLD = 0.72


def normalize_observation_text(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    cleaned = []
    current: list[str] = []
    for char in text.casefold():
        if char.isalnum() or char == "'":
            current.append(char)
        elif current:
            cleaned.append("".join(current))
            current = []
    if current:
        cleaned.append("".join(current))
    return " ".join(cleaned)


def observation_text_key(observation: Mapping[str, Any]) -> str:
    parts = [
        observation.get("observation") or "",
        observation.get("historical_cultural_context") or "",
    ]
    argument = observation.get("speaker_argument")
    if isinstance(argument, Mapping):
        parts.append(argument.get("summary") or "")
    return normalize_observation_text(" ".join(str(part) for part in parts if part))


def _speaker_key(observation: Mapping[str, Any]) -> tuple[str | None, str | None, str | None]:
    speaker = observation.get("speaker") if isinstance(observation.get("speaker"), Mapping) else {}
    return (
        speaker.get("person_id") if isinstance(speaker.get("person_id"), str) else None,
        speaker.get("display_name") if isinstance(speaker.get("display_name"), str) else None,
        speaker.get("attribution_status") if isinstance(speaker.get("attribution_status"), str) else None,
    )


def _interpretations_signature(observation: Mapping[str, Any]) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    for item in observation.get("competing_interpretations") or []:
        if not isinstance(item, Mapping):
            continue
        position = normalize_observation_text(item.get("position"))
        qualification = normalize_observation_text(item.get("qualification"))
        if position or qualification:
            result.append((position, qualification))
    return sorted(result)


def _reference_signature(observation: Mapping[str, Any]) -> tuple[str, ...]:
    refs: list[str] = []
    for field in ("primary_scripture_references", "related_scripture_references"):
        values = observation.get(field)
        if isinstance(values, list):
            refs.extend(str(value) for value in values)
    return tuple(sorted(set(refs)))


def _token_jaccard(left: str, right: str) -> float:
    left_tokens = set(left.split())
    right_tokens = set(right.split())
    if not left_tokens or not right_tokens:
        return 0.0
    return len(left_tokens & right_tokens) / len(left_tokens | right_tokens)


def _sequence_similarity(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    return SequenceMatcher(None, left, right).ratio()


def _member(observation: Mapping[str, Any], index: int) -> dict[str, Any]:
    speaker = observation.get("speaker") if isinstance(observation.get("speaker"), Mapping) else {}
    provenance = observation.get("provenance") if isinstance(observation.get("provenance"), Mapping) else {}
    return {
        "observation_index": index,
        "observation_id": observation.get("observation_id"),
        "source_id": observation.get("source_id"),
        "episode_id": observation.get("episode_id"),
        "speaker": {
            "person_id": speaker.get("person_id"),
            "display_name": speaker.get("display_name"),
            "role": speaker.get("role"),
            "attribution_status": speaker.get("attribution_status"),
        },
        "observation_sha256": sha256_text(normalize_observation_text(observation.get("observation"))),
        "text_key_sha256": sha256_text(observation_text_key(observation)),
        "primary_scripture_references": list(observation.get("primary_scripture_references") or []),
        "related_scripture_references": list(observation.get("related_scripture_references") or []),
        "interpretations_signature_sha256": sha256_text(canonical_json(_interpretations_signature(observation))),
        "review_status": observation.get("review_status"),
        "source_grounding_status": observation.get("source_grounding_status"),
        "transcript_sha256": provenance.get("transcript_sha256"),
        "checkpoint_revision": provenance.get("checkpoint_revision"),
    }


def _pair_relationship(left: Mapping[str, Any], right: Mapping[str, Any]) -> dict[str, Any]:
    left_text = observation_text_key(left)
    right_text = observation_text_key(right)
    exact = bool(left_text) and left_text == right_text
    jaccard = _token_jaccard(left_text, right_text)
    sequence = _sequence_similarity(left_text, right_text)
    left_speaker = _speaker_key(left)
    right_speaker = _speaker_key(right)
    same_speaker = (
        bool(left_speaker[0] and right_speaker[0] and left_speaker[0] == right_speaker[0])
        or bool(left_speaker[1] and right_speaker[1] and left_speaker[1] == right_speaker[1])
    )
    left_interpretations = _interpretations_signature(left)
    right_interpretations = _interpretations_signature(right)
    interpretations_conflict = bool(left_interpretations or right_interpretations) and left_interpretations != right_interpretations
    references_conflict = bool(_reference_signature(left) and _reference_signature(right) and set(_reference_signature(left)) != set(_reference_signature(right)))
    left_id = left.get("observation_id")
    right_id = right.get("observation_id")
    same_observation_id = isinstance(left_id, str) and bool(left_id) and left_id == right_id
    return {
        "exact": exact,
        "same_observation_id": same_observation_id,
        "jaccard": round(jaccard, 4),
        "sequence_similarity": round(sequence, 4),
        "similarity": round(max(jaccard, sequence), 4),
        "same_speaker": bool(same_speaker),
        "same_source": left.get("source_id") == right.get("source_id"),
        "same_episode": left.get("source_id") == right.get("source_id") and left.get("episode_id") == right.get("episode_id"),
        "different_speakers": not bool(same_speaker),
        "interpretations_conflict": interpretations_conflict,
        "references_conflict": references_conflict,
        "conflicting_interpretation": interpretations_conflict or (
            references_conflict and bool(left_interpretations or right_interpretations)
        ),
    }


def _scope_for_members(members: list[Mapping[str, Any]]) -> tuple[str, list[str]]:
    source_ids = {member.get("source_id") for member in members}
    episode_keys = {(member.get("source_id"), member.get("episode_id")) for member in members}
    scopes: list[str] = []
    if len(episode_keys) == 1:
        scopes.append("within_episode")
    elif len(source_ids) == 1:
        scopes.append("across_episode")
    else:
        scopes.append("across_source")
    if len(source_ids) > 1:
        scopes.append("across_source")
    elif len(episode_keys) > 1:
        scopes.append("across_episode")
    # Preserve deterministic unique scope list, primary scope first.
    unique_scopes: list[str] = []
    for scope in scopes:
        if scope and scope not in unique_scopes:
            unique_scopes.append(scope)
    return unique_scopes[0], unique_scopes


def detect_duplicates(
    observations: Iterable[Mapping[str, Any]],
    *,
    near_threshold: float = DEFAULT_NEAR_DUPLICATE_THRESHOLD,
    previous_history: Iterable[Mapping[str, Any]] = (),
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Detect exact and near duplicates across all supplied observations.

    Returns flags and history events only. Accepted observations are never
    mutated, deleted, or combined.
    """

    items = [item for item in observations if isinstance(item, Mapping)]
    pairs: list[tuple[int, int, dict[str, Any]]] = []
    for left_index in range(len(items)):
        for right_index in range(left_index + 1, len(items)):
            relationship = _pair_relationship(items[left_index], items[right_index])
            if (
                relationship["exact"]
                or relationship["same_observation_id"]
                or relationship["similarity"] >= near_threshold
            ):
                pairs.append((left_index, right_index, relationship))
    parent = list(range(len(items)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    for left_index, right_index, _ in pairs:
        union(left_index, right_index)
    pair_by_edge = {(left, right): relationship for left, right, relationship in pairs}
    components: dict[int, list[int]] = {}
    for index in range(len(items)):
        components.setdefault(find(index), []).append(index)
    groups: list[dict[str, Any]] = []
    suggested_updates: list[dict[str, Any]] = []
    histories: list[dict[str, Any]] = []
    seen_history_ids = {
        str(event.get("event_id"))
        for event in previous_history
        if isinstance(event, Mapping) and event.get("event_id")
    }
    event_counter = 0
    for indices in sorted(components.values(), key=lambda value: min(value)):
        if len(indices) < 2:
            continue
        member_observations = [items[index] for index in indices]
        members = [_member(items[index], index) for index in indices]
        pair_relationships = []
        for left_position in range(len(indices)):
            for right_position in range(left_position + 1, len(indices)):
                relationship = pair_by_edge.get((indices[left_position], indices[right_position]))
                if relationship is not None:
                    pair_relationships.append({
                        "left_observation_id": items[indices[left_position]].get("observation_id"),
                        "right_observation_id": items[indices[right_position]].get("observation_id"),
                        **relationship,
                    })
        exact = all(
            pair_by_edge.get((indices[left], indices[right]), {}).get("exact")
            for left in range(len(indices))
            for right in range(left + 1, len(indices))
        )
        same_observation_id = any(
            relationship.get("same_observation_id")
            for relationship in pair_relationships
        )
        if same_observation_id:
            kind = "exact_id"
        elif exact:
            kind = "exact"
        else:
            kind = "near"
        conflicting = any(
            relationship.get("conflicting_interpretation")
            for relationship in pair_relationships
        )
        if conflicting:
            kind = "conflicting_interpretation_overlap"
        different_speakers = len({
            member.get("speaker", {}).get("person_id") or member.get("speaker", {}).get("display_name")
            for member in members
        }) > 1
        scope, scopes = _scope_for_members(members)
        group_id = f"duplicate-group-{sha256_text(canonical_json([member['observation_id'] for member in members]))[:12]}"
        duplicate_reason = (
            E.DUPLICATE_OBSERVATION_ID
            if same_observation_id
            else E.DUPLICATE_CONTENT
            if exact
            else E.NEAR_DUPLICATE_CONTENT
        )
        if conflicting:
            action = "retain_conflicting_interpretations_and_require_manual_review"
            reason_codes = [duplicate_reason, "conflicting_interpretations_not_auto_combined"]
        elif same_observation_id:
            action = "flag_duplicate_identifier_for_manual_review_no_auto_delete_or_merge"
            reason_codes = [duplicate_reason, "exact_observation_id_duplicate"]
        elif different_speakers:
            action = "retain_independent_source_attribution_and_require_manual_review"
            reason_codes = [duplicate_reason, "independent_speaker_attribution_preserved"]
        else:
            action = "flag_duplicate_for_manual_review_no_auto_delete_or_merge"
            reason_codes = [duplicate_reason]
        group = {
            "group_id": group_id,
            "kind": kind,
            "scope": scope,
            "scopes": scopes,
            "member_count": len(members),
            "members": members,
            "pair_relationships": pair_relationships,
            "different_speakers": different_speakers,
            "conflicting_interpretations": conflicting,
            "independent_attribution_preserved": True,
            "action": action,
            "reason_codes": reason_codes,
            "auto_deleted": False,
            "auto_combined": False,
            "auto_merged": False,
            "manual_review_required": True,
        }
        groups.append(group)
        suggested_status = "overlap_review"
        for member in members:
            suggested_updates.append({
                "observation_id": member["observation_id"],
                "source_id": member["source_id"],
                "episode_id": member["episode_id"],
                "suggested_duplicate_status": suggested_status,
                "group_id": group_id,
                "note": "Suggestion only; accepted checkpoint observations remain immutable and are not edited or deleted.",
            })
        event_counter += 1
        event_payload = {
            "group_id": group_id,
            "kind": kind,
            "scope": scope,
            "scopes": scopes,
            "member_observation_ids": [member["observation_id"] for member in members],
            "reason_codes": reason_codes,
            "reason": action,
            "auto_deleted": False,
            "auto_combined": False,
            "independent_attribution_preserved": True,
            "conflicting_interpretations_preserved": conflicting,
        }
        event_id = f"duplicate-history-{sha256_text(canonical_json(event_payload))[:16]}"
        if event_id not in seen_history_ids:
            seen_history_ids.add(event_id)
            event = {
                "event_id": event_id,
                "sequence": len(histories) + event_counter,
                **({ "timestamp": timestamp } if timestamp else {}),
                **event_payload,
                "event_type": "duplicate_candidate_flagged",
                "auto_deletion_performed": False,
                "auto_merge_performed": False,
            }
            histories.append(event)
    exact_groups = [group for group in groups if group["kind"] in {"exact", "exact_id"}]
    exact_id_groups = [group for group in groups if group["kind"] == "exact_id"]
    near_groups = [group for group in groups if group["kind"] == "near"]
    conflicting_groups = [group for group in groups if group["kind"] == "conflicting_interpretation_overlap"]
    within_episode = [group for group in groups if "within_episode" in group["scopes"]]
    across_episode = [group for group in groups if "across_episode" in group["scopes"]]
    across_source = [group for group in groups if "across_source" in group["scopes"]]
    return {
        "schema_version": "1.0",
        "engine_version": DUPLICATE_ENGINE_VERSION,
        "near_duplicate_threshold": near_threshold,
        "observation_count": len(items),
        "groups": groups,
        "exact_duplicates": exact_groups,
        "exact_id_duplicates": exact_id_groups,
        "near_duplicates": near_groups,
        "conflicting_interpretation_overlaps": conflicting_groups,
        "scopes": {
            "within_episode": within_episode,
            "across_episode": across_episode,
            "across_source": across_source,
        },
        "suggested_observation_updates": suggested_updates,
        "history": list(previous_history) + histories,
        "new_history_events": histories,
        "auto_deleted": False,
        "auto_combined": False,
        "accepted_observations_modified": False,
        "automated_only": True,
        "human_scholarly_verification": "not_performed",
        "reviewed": False,
    }


__all__ = [
    "DEFAULT_NEAR_DUPLICATE_THRESHOLD",
    "DUPLICATE_ENGINE_VERSION",
    "detect_duplicates",
    "normalize_observation_text",
    "observation_text_key",
]
