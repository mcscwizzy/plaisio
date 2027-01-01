"""Canonical fingerprint helpers for podcast research contracts.

Canonical JSON uses sorted keys, compact separators, UTF-8, and no ASCII
escaping. A self-referencing hash field is excluded from its own hash input;
derived hash fields that cannot be reproduced from the record are also
excluded where documented. New sources and fixtures compute these hashes with
the helpers below.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable, Mapping

HASH_FIELDS = frozenset({
    "source_record_sha256",
    "podcast_metadata_sha256",
    "episode_catalogue_sha256",
    "proposal_sha256",
    "prompt_sha256",
    "transcript_sha256",
    "input_fingerprint",
})


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def canonical_bytes(value: Any) -> bytes:
    return canonical_json(value).encode("utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def canonical_sha256(value: Any) -> str:
    return sha256_bytes(canonical_bytes(value))


def without_top_level_fields(record: Mapping[str, Any], fields: Iterable[str]) -> dict[str, Any]:
    excluded = set(fields)
    return {key: value for key, value in record.items() if key not in excluded}


def episode_fingerprint(episode: Mapping[str, Any]) -> str:
    """Hash an episode record excluding its own ``source_record_sha256``."""

    return canonical_sha256(without_top_level_fields(episode, ("source_record_sha256",)))


def podcast_metadata_fingerprint(podcast: Mapping[str, Any]) -> str:
    """Hash the source's ``podcast`` metadata object."""

    return canonical_sha256(podcast)


def episode_catalogue_fingerprint(episodes: Iterable[Mapping[str, Any]]) -> str:
    """Hash stored catalogue records deterministically.

    Each record is copied without ``source_record_sha256`` (a derived hash
    field), then records are sorted by stable ID. The list hash does not
    include the registry's ``fingerprints`` object, so it cannot reference
    itself.
    """

    normalized = [
        without_top_level_fields(episode, ("source_record_sha256",))
        for episode in episodes
    ]
    normalized.sort(key=lambda item: str(item.get("episode_id") or item.get("id") or ""))
    return canonical_sha256(normalized)


def proposal_fingerprint(proposal: Mapping[str, Any]) -> str:
    """Hash a proposal envelope excluding self-referencing proposal hash fields.

    The top-level ``proposal_sha256`` is excluded. Each observation's
    ``provenance.proposal_sha256`` is also excluded because it records the hash
    of this same envelope; including it would make the hash circular. All other
    proposal and observation fields are included.
    """

    normalized = without_top_level_fields(proposal, ("proposal_sha256",))
    observations = normalized.get("observations")
    if isinstance(observations, list):
        cleaned_observations = []
        for observation in observations:
            if not isinstance(observation, Mapping):
                cleaned_observations.append(observation)
                continue
            cleaned = dict(observation)
            provenance = cleaned.get("provenance")
            if isinstance(provenance, Mapping):
                cleaned["provenance"] = without_top_level_fields(provenance, ("proposal_sha256",))
            cleaned_observations.append(cleaned)
        normalized["observations"] = cleaned_observations
    return canonical_sha256(normalized)


def prompt_fingerprint(prompt_bytes: bytes) -> str:
    """Hash prompt file bytes. Prompts are inputs, not self-hashing objects."""

    return sha256_bytes(prompt_bytes)


def transcript_fingerprint(transcript_bytes: bytes) -> str:
    """Hash authorized transcript file bytes. Transcripts are never committed."""

    return sha256_bytes(transcript_bytes)


def input_fingerprint(
    *,
    registry_revision: int,
    episode_id: str,
    episode_source_record_sha256: str | None,
    transcript_sha256: str | None,
    prompt_sha256: str,
    schema_version: str = "1.0",
) -> str:
    """Build the deterministic input fingerprint for a proposal or job."""

    return canonical_sha256({
        "registry_revision": registry_revision,
        "episode_id": episode_id,
        "episode_source_record_sha256": episode_source_record_sha256,
        "transcript_sha256": transcript_sha256,
        "prompt_sha256": prompt_sha256,
        "schema_version": schema_version,
    })


def proposal_id_hash8(
    *,
    source_id: str,
    job_id: str,
    episode_id: str,
    input_fingerprint_value: str,
) -> str:
    """Short deterministic proposal suffix derived from job identity and inputs."""

    return canonical_sha256({
        "source_id": source_id,
        "job_id": job_id,
        "episode_id": episode_id,
        "input_fingerprint": input_fingerprint_value,
    })[:8]


__all__ = [
    "HASH_FIELDS",
    "canonical_bytes",
    "canonical_json",
    "canonical_sha256",
    "episode_catalogue_fingerprint",
    "episode_fingerprint",
    "input_fingerprint",
    "podcast_metadata_fingerprint",
    "prompt_fingerprint",
    "proposal_fingerprint",
    "proposal_id_hash8",
    "sha256_bytes",
    "sha256_text",
    "transcript_fingerprint",
    "without_top_level_fields",
]
