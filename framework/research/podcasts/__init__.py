"""Universal podcast research source registry, schemas, validators, and adapter."""

from .fingerprints import (
    canonical_json,
    canonical_sha256,
    episode_catalogue_fingerprint,
    episode_fingerprint,
    input_fingerprint,
    podcast_metadata_fingerprint,
    proposal_fingerprint,
    proposal_id_hash8,
    prompt_fingerprint,
    transcript_fingerprint,
)
from .identifiers import (
    derive_episode_id,
    is_valid_episode_id,
    is_valid_source_id,
    reconcile_episode_identity,
)
from .naked_bible_adapter import (
    map_archive_to_universal,
    map_universal_to_archive,
    round_trip_archive,
)
from .validators import (
    validate_episode,
    validate_locator,
    validate_observation,
    validate_proposal,
    validate_public_artifact,
    validate_registry,
    validate_rights_decision,
    validate_source,
)

__all__ = [
    "canonical_json",
    "canonical_sha256",
    "derive_episode_id",
    "episode_catalogue_fingerprint",
    "episode_fingerprint",
    "input_fingerprint",
    "is_valid_episode_id",
    "is_valid_source_id",
    "map_archive_to_universal",
    "map_universal_to_archive",
    "podcast_metadata_fingerprint",
    "proposal_fingerprint",
    "proposal_id_hash8",
    "prompt_fingerprint",
    "reconcile_episode_identity",
    "round_trip_archive",
    "transcript_fingerprint",
    "validate_episode",
    "validate_locator",
    "validate_observation",
    "validate_proposal",
    "validate_public_artifact",
    "validate_registry",
    "validate_rights_decision",
    "validate_source",
]
