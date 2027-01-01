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
    run_local_import,
    run_normalization,
    run_verification,
)
from .security import FetchError, SecurityError, parse_xml_safely, validate_url
from .storage import StateStore, resolve_state_root
from .transcript import normalize_transcript
from .prompts import (
    BASE_TEMPLATE_ID,
    BASE_TEMPLATE_PATH,
    PRI5_TEMPLATE_ID,
    PRI5_TEMPLATE_PATH,
    render_template,
    validate_template_content,
)
from .queue import QueueError, QueueStore
from .workers import FakeWorkerAdapter, FreebuffInteractiveAdapter, InboxAdapter, get_worker_adapter
from .orchestration import PodcastQueueService
from .chunking import (
    build_extraction_chunk_plan,
    evaluate_chunk_coverage,
    select_assigned_chunks,
    validate_extraction_chunk_plan,
    validate_proposal_chunk_coverage,
)
from .scripture_mapping import (
    build_scripture_relationship,
    canonicalize_scripture_reference,
    find_scripture_mentions,
    reference_mentioned_in_text,
)
from .classification import classification_report, validate_classification_fields
from .grounding import (
    detect_prompt_injection_candidates,
    ground_proposal,
    verify_observation_grounding,
)
from .duplicates import detect_duplicates
from .extraction_pipeline import ResearchExtractionPipeline
from .synthetic_extraction import build_pri5_synthetic_proposal
from .review_store import REVIEW_STORE_SCHEMA_VERSION, ReviewStore
from .review import (
    REVIEW_ENGINE_VERSION,
    EditorialReviewService,
    ReviewError,
    diff_observation_content,
    observation_content_sha256,
    observation_provenance_sha256,
)
from .rights import RIGHTS_ENGINE_VERSION, RightsError, RightsService
from .eligibility import (
    ELIGIBILITY_ENGINE_VERSION,
    EligibilityError,
    EligibilityService,
    evaluate_observation_eligibility,
)
from .publication import (
    PUBLICATION_BUILDER_VERSION,
    PublicationError,
    PublicationService,
)
from .backend import BACKEND_VERSION, ResearchBackend

__all__ = [
    "BASE_TEMPLATE_ID",
    "BASE_TEMPLATE_PATH",
    "PRI5_TEMPLATE_ID",
    "PRI5_TEMPLATE_PATH",
    "FakeWorkerAdapter",
    "FreebuffInteractiveAdapter",
    "InboxAdapter",
    "PodcastQueueService",
    "ResearchExtractionPipeline",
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
    "run_local_import",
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
    "build_extraction_chunk_plan",
    "build_pri5_synthetic_proposal",
    "build_scripture_relationship",
    "canonicalize_scripture_reference",
    "classification_report",
    "detect_duplicates",
    "detect_prompt_injection_candidates",
    "evaluate_chunk_coverage",
    "find_scripture_mentions",
    "ground_proposal",
    "reference_mentioned_in_text",
    "select_assigned_chunks",
    "validate_classification_fields",
    "validate_extraction_chunk_plan",
    "validate_proposal_chunk_coverage",
    "verify_observation_grounding",
    "BACKEND_VERSION",
    "ELIGIBILITY_ENGINE_VERSION",
    "EditorialReviewService",
    "EligibilityError",
    "EligibilityService",
    "PUBLICATION_BUILDER_VERSION",
    "PublicationError",
    "PublicationService",
    "REVIEW_ENGINE_VERSION",
    "REVIEW_STORE_SCHEMA_VERSION",
    "RIGHTS_ENGINE_VERSION",
    "ResearchBackend",
    "ReviewError",
    "ReviewStore",
    "RightsError",
    "RightsService",
    "diff_observation_content",
    "evaluate_observation_eligibility",
    "observation_content_sha256",
    "observation_provenance_sha256",
]
