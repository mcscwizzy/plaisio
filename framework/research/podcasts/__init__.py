"""Universal podcast research registry, validators, adapters, and ingestion stages."""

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
from .adapters import GenericRssHtmlAdapter, NakedBibleReadOnlyAdapter, get_adapter
from .fetching import FixtureTransport, SafeFetcher
from .pipeline import (
    recover_state,
    run_acquisition,
    run_discovery,
    run_normalization,
    run_verification,
)
from .security import FetchError, SecurityError, parse_xml_safely, validate_url
from .storage import StateStore, resolve_state_root
from .transcript import normalize_transcript
from .prompts import BASE_TEMPLATE_ID, BASE_TEMPLATE_PATH, render_template, validate_template_content
from .queue import QueueError, QueueStore
from .workers import FakeWorkerAdapter, FreebuffInteractiveAdapter, InboxAdapter, get_worker_adapter
from .orchestration import PodcastQueueService

__all__ = [
    "BASE_TEMPLATE_ID",
    "BASE_TEMPLATE_PATH",
    "FakeWorkerAdapter",
    "FreebuffInteractiveAdapter",
    "InboxAdapter",
    "PodcastQueueService",
    "QueueError",
    "QueueStore",
    "get_worker_adapter",
    "render_template",
    "validate_template_content",
    "FetchError",
    "FixtureTransport",
    "GenericRssHtmlAdapter",
    "NakedBibleReadOnlyAdapter",
    "SafeFetcher",
    "SecurityError",
    "StateStore",
    "canonical_json",
    "canonical_sha256",
    "derive_episode_id",
    "episode_catalogue_fingerprint",
    "episode_fingerprint",
    "input_fingerprint",
    "is_valid_episode_id",
    "is_valid_source_id",
    "get_adapter",
    "map_archive_to_universal",
    "map_universal_to_archive",
    "normalize_transcript",
    "parse_xml_safely",
    "podcast_metadata_fingerprint",
    "proposal_fingerprint",
    "proposal_id_hash8",
    "prompt_fingerprint",
    "reconcile_episode_identity",
    "recover_state",
    "resolve_state_root",
    "round_trip_archive",
    "run_acquisition",
    "run_discovery",
    "run_normalization",
    "run_verification",
    "transcript_fingerprint",
    "validate_episode",
    "validate_locator",
    "validate_observation",
    "validate_proposal",
    "validate_public_artifact",
    "validate_registry",
    "validate_rights_decision",
    "validate_source",
    "validate_url",
]
