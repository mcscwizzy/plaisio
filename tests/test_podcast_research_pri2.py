from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from framework.research.podcasts import fingerprints as fp
from framework.research.podcasts import identifiers
from framework.research.podcasts import naked_bible_adapter as adapter
from framework.research.podcasts import validators as validators
from framework.research.podcasts.errors import (
    DATE_INVALID,
    DURATION_NOT_POSITIVE,
    FINGERPRINT_INVALID,
    FINGERPRINT_STALE,
    LOCATOR_CHUNK_INVALID,
    LOCATOR_END_BEFORE_START,
    LOCATOR_EXCERPT_NOT_ALLOWED,
    LOCATOR_MISSING,
    LOCATOR_PAGE_INVALID,
    LOCATOR_PAGE_OUT_OF_RANGE,
    LOCATOR_PARAGRAPH_INVALID,
    LOCATOR_QUOTATION_LIMIT_EXCEEDED,
    LOCATOR_TIME_OUT_OF_RANGE,
    LOCATOR_TIMESTAMP_INVALID,
    LOCATOR_TYPE_INVALID,
    OBSERVATION_AI_DISCLOSURE_REQUIRED,
    OBSERVATION_ELIGIBILITY_REQUIRES_REVIEW,
    OBSERVATION_EPISODE_UNKNOWN,
    OBSERVATION_PUBLICATION_RIGHTS_REQUIRED,
    OBSERVATION_REVIEWER_REQUIRED,
    OBSERVATION_SOURCE_UNKNOWN,
    OBSERVATION_SPEAKER_NOT_TRANSCRIPT_CHECKED,
    OBSERVATION_SPEAKER_UNKNOWN,
    OBSERVATION_VERIFIED_EVIDENCE_SOURCES_REQUIRED,
    PROPOSAL_ASSIGNMENT_MISMATCH,
    PROPOSAL_DUPLICATE_OBSERVATION_ID,
    PROPOSAL_EMPTY_REQUIRES_REASON,
    PROPOSAL_EPISODE_OUT_OF_SCOPE,
    PROPOSAL_FILE_INVALID,
    PROPOSAL_HASH_MISMATCH,
    PROPOSAL_PROMPT_HASH_MISMATCH,
    PUBLIC_CHANNEL_NOT_ALLOWED,
    PUBLIC_FORBIDDEN_FIELD,
    PUBLIC_RIGHTS_REQUIRED,
    REGISTRY_COLLECTION_DUPLICATE,
    REGISTRY_EPISODE_ID_PREFIX_INVALID,
    REGISTRY_SERIES_UNKNOWN,
    REGISTRY_SOURCE_DUPLICATE,
    RELATIONSHIP_BASIS_MISMATCH,
    RIGHTS_DATE_REQUIRED,
    RIGHTS_EVIDENCE_REQUIRED,
    RIGHTS_STATUS_INVALID,
    SCRIPTURE_ARRAY_MISMATCH,
    SCRIPTURE_REFERENCE_UNNORMALIZED,
    SCRIPTURE_ROLE_CONFLICT,
    URL_HOST_NOT_ALLOWED,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/podcast_research"
SCHEMA_DIR = ROOT / "framework/research/podcasts/schema"
TRACKED_REGISTRY = ROOT / "framework/research/podcasts/sources.json"


def _load_fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def registry():
    return _load_fixture("sources.json")


@pytest.fixture(scope="module")
def proposal():
    return _load_fixture("proposal.json")


@pytest.fixture(scope="module")
def public_artifact():
    return _load_fixture("public_artifact.json")


@pytest.fixture(scope="module")
def source_example(registry):
    return copy.deepcopy(registry["sources"][0])


@pytest.fixture(scope="module")
def episode_example(registry):
    return copy.deepcopy(registry["sources"][0]["episodes"][0])


@pytest.fixture(scope="module")
def observation(proposal):
    return copy.deepcopy(proposal["observations"][0])


def _codes(errors):
    return {error["code"] for error in errors}


def _validate_observation(observation, source, episode, **kwargs):
    return validators.validate_observation(
        observation,
        source=source,
        episode=episode,
        **kwargs,
    )


def _source(registry, source_id):
    return next(source for source in registry["sources"] if source["source_id"] == source_id)


# ---------------------------------------------------------------------------
# Schemas, registry, fixtures


def test_versioned_schemas_exist_and_are_valid_json():
    expected = {
        "source-registry.schema.json",
        "source.schema.json",
        "episode.schema.json",
        "proposal.schema.json",
        "observation.schema.json",
        "locator.schema.json",
        "rights-decision.schema.json",
        "public-artifact.schema.json",
    }
    files = {path.name for path in SCHEMA_DIR.glob("*.schema.json")}
    assert expected <= files
    for path in sorted(SCHEMA_DIR.glob("*.schema.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert payload.get("title")
    from framework.research.podcasts.schema_versions import SCHEMA_VERSIONS

    assert set(SCHEMA_VERSIONS) == expected
    assert set(SCHEMA_VERSIONS.values()) == {"1.0"}


def test_tracked_registry_validates_naked_bible_compatibility_source():
    tracked = json.loads(TRACKED_REGISTRY.read_text(encoding="utf-8"))
    assert tracked["schema_version"] == "1.0"
    assert [source["source_id"] for source in tracked["sources"]] == ["naked-bible-podcast"]
    assert validators.validate_registry(tracked, base_dir=ROOT) == []
    source = tracked["sources"][0]
    assert source["collection_id"] == "naked-bible-podcast"
    assert source["adapter"]["id"] == "naked-bible-compatibility"
    assert source["episode_catalogue_path"] == "framework/research/naked_bible/archive.json"


def test_registry_accepts_three_synthetic_sources(registry):
    assert len(registry["sources"]) == 3
    assert validators.validate_registry(registry, base_dir=ROOT) == []
    assert _source(registry, "example-interviews")["episode_catalogue_path"]


def test_registry_rejects_duplicate_source_and_collection_ids(registry):
    duplicate_source = copy.deepcopy(registry)
    duplicate_source["sources"].append(copy.deepcopy(registry["sources"][0]))
    assert REGISTRY_SOURCE_DUPLICATE in _codes(validators.validate_registry(duplicate_source, base_dir=ROOT))

    duplicate_collection = copy.deepcopy(registry)
    duplicate_collection["sources"][1]["collection_id"] = duplicate_collection["sources"][0]["collection_id"]
    assert REGISTRY_COLLECTION_DUPLICATE in _codes(validators.validate_registry(duplicate_collection, base_dir=ROOT))


def test_registry_rejects_non_official_host_url(registry):
    mutated = copy.deepcopy(registry)
    mutated["sources"][0]["episodes"][0]["episode_url"] = "https://not-official.example.invalid/episode"
    errors = validators.validate_registry(mutated, base_dir=ROOT)
    assert URL_HOST_NOT_ALLOWED in _codes(errors)


def test_registry_rejects_invalid_date_non_positive_duration_and_missing_series(registry):
    mutated = copy.deepcopy(registry)
    mutated["sources"][0]["episodes"][0]["publication_date"] = "2026-02-30"
    assert DATE_INVALID in _codes(validators.validate_registry(mutated, base_dir=ROOT))

    mutated = copy.deepcopy(registry)
    mutated["sources"][0]["episodes"][0]["duration_seconds"] = 0
    assert DURATION_NOT_POSITIVE in _codes(validators.validate_registry(mutated, base_dir=ROOT))

    mutated = copy.deepcopy(registry)
    mutated["sources"][0]["episodes"][0]["series_id"] = "example-podcast:missing-series"
    assert REGISTRY_SERIES_UNKNOWN in _codes(validators.validate_registry(mutated, base_dir=ROOT))


def test_registry_rejects_episode_id_prefix_violation(registry):
    mutated = copy.deepcopy(registry)
    mutated["sources"][0]["episodes"][0]["episode_id"] = "wrong-prefix-ep-0001"
    assert REGISTRY_EPISODE_ID_PREFIX_INVALID in _codes(validators.validate_registry(mutated, base_dir=ROOT))


def test_registry_rejects_invalid_rights_enum_and_granted_without_evidence_or_date(registry):
    mutated = copy.deepcopy(registry)
    mutated["sources"][0]["rights"]["acquisition"]["status"] = "maybe"
    assert RIGHTS_STATUS_INVALID in _codes(validators.validate_registry(mutated, base_dir=ROOT))

    mutated = copy.deepcopy(registry)
    decision = mutated["sources"][0]["rights"]["acquisition"]
    decision["status"] = "granted"
    decision["evidence_ref"] = None
    decision["decided_at"] = None
    codes = _codes(validators.validate_registry(mutated, base_dir=ROOT))
    assert RIGHTS_EVIDENCE_REQUIRED in codes
    assert RIGHTS_DATE_REQUIRED in codes


def test_registry_rejects_stale_podcast_and_catalogue_fingerprints(registry):
    mutated = copy.deepcopy(registry)
    mutated["sources"][0]["podcast"]["name"] = "Changed Synthetic Name"
    errors = validators.validate_registry(mutated, base_dir=ROOT)
    assert any(
        error["code"] == FINGERPRINT_STALE and error["path"].endswith("podcast_metadata_sha256")
        for error in errors
    )

    mutated = copy.deepcopy(registry)
    mutated["sources"][0]["episodes"][0]["title"] = "Changed Synthetic Episode"
    errors = validators.validate_registry(mutated, base_dir=ROOT)
    assert any(
        error["code"] == FINGERPRINT_STALE and error["path"].endswith("episode_catalogue_sha256")
        for error in errors
    )


# ---------------------------------------------------------------------------
# Locators


def test_validator_accepts_each_allowed_locator_type(source_example, episode_example):
    locators = _load_fixture("locators.json")["locators"]
    assert [locator["type"] for locator in locators] == ["page", "timestamp", "chunk", "paragraph"]
    for locator in locators:
        assert validators.validate_locator(locator, source=source_example, episode=episode_example) == []


def test_locator_rejects_malformed_forms(source_example, episode_example):
    locators = {locator["type"]: locator for locator in _load_fixture("locators.json")["locators"]}

    bad = copy.deepcopy(locators["page"])
    bad["type"] = "speaker-note"
    assert LOCATOR_TYPE_INVALID in _codes(validators.validate_locator(bad, source=source_example, episode=episode_example))

    bad = copy.deepcopy(locators["timestamp"])
    bad["start"] = "12:99"
    assert LOCATOR_TIMESTAMP_INVALID in _codes(validators.validate_locator(bad, source=source_example, episode=episode_example))

    bad = copy.deepcopy(locators["timestamp"])
    bad["start"] = "00:12:30"
    bad["end"] = "00:12:10"
    assert LOCATOR_END_BEFORE_START in _codes(validators.validate_locator(bad, source=source_example, episode=episode_example))

    bad = copy.deepcopy(locators["timestamp"])
    bad["start"] = "01:00:00"
    assert LOCATOR_TIME_OUT_OF_RANGE in _codes(validators.validate_locator(bad, source=source_example, episode=episode_example))

    bad = copy.deepcopy(locators["page"])
    bad["start_page"] = 0
    assert LOCATOR_PAGE_INVALID in _codes(validators.validate_locator(bad, source=source_example, episode=episode_example))

    bad = copy.deepcopy(locators["page"])
    bad["start_page"] = 21
    bad["end_page"] = 22
    assert LOCATOR_PAGE_OUT_OF_RANGE in _codes(validators.validate_locator(bad, source=source_example, episode=episode_example))

    bad = copy.deepcopy(locators["chunk"])
    bad["char_start"] = 300
    bad["char_end"] = 100
    assert LOCATOR_END_BEFORE_START in _codes(validators.validate_locator(bad, source=source_example, episode=episode_example))

    bad = copy.deepcopy(locators["chunk"])
    bad.pop("chunk_index")
    assert LOCATOR_CHUNK_INVALID in _codes(validators.validate_locator(bad, source=source_example, episode=episode_example))

    bad = copy.deepcopy(locators["paragraph"])
    bad["paragraph_start"] = 0
    assert LOCATOR_PARAGRAPH_INVALID in _codes(validators.validate_locator(bad, source=source_example, episode=episode_example))

    bad = copy.deepcopy(locators["page"])
    bad["transcript_sha256"] = "not-a-sha"
    assert FINGERPRINT_INVALID in _codes(validators.validate_locator(bad, source=source_example, episode=episode_example))


def test_locator_excerpt_requires_quotation_grant_and_word_limit(source_example, episode_example):
    locator = copy.deepcopy(_load_fixture("locators.json")["locators"][0])
    locator["excerpt"] = "one two three"
    assert LOCATOR_EXCERPT_NOT_ALLOWED in _codes(
        validators.validate_locator(locator, source=source_example, episode=episode_example, quotation_granted=False)
    )
    assert LOCATOR_QUOTATION_LIMIT_EXCEEDED in _codes(
        validators.validate_locator(
            locator,
            source=source_example,
            episode=episode_example,
            quotation_granted=True,
            max_quotation_words=2,
        )
    )
    assert validators.validate_locator(
        locator,
        source=source_example,
        episode=episode_example,
        quotation_granted=True,
        max_quotation_words=3,
    ) == []


# ---------------------------------------------------------------------------
# Observations


def test_observation_validator_accepts_synthetic_fixture(observation, source_example, episode_example):
    assert _validate_observation(observation, source_example, episode_example) == []


def test_observation_rejects_unknown_source_and_unknown_episode(observation, source_example, episode_example):
    assert OBSERVATION_SOURCE_UNKNOWN in _codes(
        _validate_observation(observation, None, episode_example)
    )
    mutated = copy.deepcopy(observation)
    mutated["episode_id"] = "example-podcast:ep-9999"
    assert OBSERVATION_EPISODE_UNKNOWN in _codes(
        _validate_observation(mutated, source_example, None)
    )


def test_observation_rejects_unnormalized_scripture_reference(observation, source_example, episode_example):
    mutated = copy.deepcopy(observation)
    mutated["primary_scripture_references"] = ["Exo 3"]
    mutated["scripture_relationships"][0]["reference"] = "Exo 3"
    assert SCRIPTURE_REFERENCE_UNNORMALIZED in _codes(
        _validate_observation(mutated, source_example, episode_example)
    )


def test_observation_rejects_reference_in_both_primary_and_related_arrays(observation, source_example, episode_example):
    mutated = copy.deepcopy(observation)
    mutated["related_scripture_references"] = ["Exodus 3", "Acts 7:30-36", "Isaiah 6"]
    codes = _codes(_validate_observation(mutated, source_example, episode_example))
    assert SCRIPTURE_ROLE_CONFLICT in codes
    assert SCRIPTURE_ARRAY_MISMATCH in codes


def test_observation_requires_consistency_between_relationships_and_related_array(observation, source_example, episode_example):
    mutated = copy.deepcopy(observation)
    mutated["related_scripture_references"] = ["Acts 7:30-36"]
    codes = _codes(_validate_observation(mutated, source_example, episode_example))
    assert SCRIPTURE_ARRAY_MISMATCH in codes


def test_observation_rejects_explicit_relationship_with_inferred_type(observation, source_example, episode_example):
    mutated = copy.deepcopy(observation)
    mutated["scripture_relationships"][2]["relationship_basis"] = "explicit"
    assert RELATIONSHIP_BASIS_MISMATCH in _codes(
        _validate_observation(mutated, source_example, episode_example)
    )


def test_observation_rejects_inferred_relationship_labeled_explicit(observation, source_example, episode_example):
    mutated = copy.deepcopy(observation)
    mutated["scripture_relationships"][1]["relationship_type"] = "primary_passage"
    mutated["scripture_relationships"][1]["relationship_basis"] = "inferred"
    codes = _codes(_validate_observation(mutated, source_example, episode_example))
    assert RELATIONSHIP_BASIS_MISMATCH in codes


def test_observation_rejects_missing_locator(observation, source_example, episode_example):
    mutated = copy.deepcopy(observation)
    mutated["speaker_argument"]["source_locators"] = []
    assert LOCATOR_MISSING in _codes(_validate_observation(mutated, source_example, episode_example))


def test_observation_rejects_timestamp_beyond_episode_duration(observation, source_example, episode_example):
    mutated = copy.deepcopy(observation)
    mutated["speaker_argument"]["source_locators"][0]["start"] = "01:00:00"
    mutated["speaker_argument"]["source_locators"][0]["end"] = "01:00:10"
    assert LOCATOR_TIME_OUT_OF_RANGE in _codes(
        _validate_observation(mutated, source_example, episode_example)
    )


def test_observation_rejects_invalid_page_number(observation, source_example, episode_example):
    mutated = copy.deepcopy(observation)
    locator = mutated["speaker_argument"]["source_locators"][0]
    locator["type"] = "page"
    locator.pop("start")
    locator.pop("end")
    locator["start_page"] = 0
    assert LOCATOR_PAGE_INVALID in _codes(_validate_observation(mutated, source_example, episode_example))


def test_observation_rejects_fabricated_speaker(observation, source_example, episode_example):
    mutated = copy.deepcopy(observation)
    mutated["speaker"]["person_id"] = "example-podcast:person:fabricated"
    mutated["speaker"]["display_name"] = "Fabricated Speaker"
    mutated["speaker"]["attribution_status"] = "registry_match"
    assert OBSERVATION_SPEAKER_UNKNOWN in _codes(
        _validate_observation(mutated, source_example, episode_example)
    )


def test_observation_rejects_unverified_evidence_presented_as_verified(observation, source_example, episode_example):
    mutated = copy.deepcopy(observation)
    mutated["verified_evidence"] = [{
        "statement": "Synthetic unverified claim presented as verified.",
        "verification_status": "verified",
        "verification_sources": [],
    }]
    assert OBSERVATION_VERIFIED_EVIDENCE_SOURCES_REQUIRED in _codes(
        _validate_observation(mutated, source_example, episode_example)
    )


def test_observation_rejects_ai_assisted_without_disclosure(observation, source_example, episode_example):
    mutated = copy.deepcopy(observation)
    mutated["ai_disclosure"] = ""
    assert OBSERVATION_AI_DISCLOSURE_REQUIRED in _codes(
        _validate_observation(mutated, source_example, episode_example)
    )


def test_observation_rejects_reviewed_without_reviewer_and_eligible_without_review(observation, source_example, episode_example):
    mutated = copy.deepcopy(observation)
    mutated["review_status"] = "reviewed"
    codes = _codes(_validate_observation(mutated, source_example, episode_example))
    assert OBSERVATION_REVIEWER_REQUIRED in codes

    mutated = copy.deepcopy(observation)
    mutated["publication_eligibility"] = "eligible"
    assert OBSERVATION_ELIGIBILITY_REQUIRES_REVIEW in _codes(
        _validate_observation(mutated, source_example, episode_example)
    )


def test_observation_rejects_public_record_with_unknown_publication_rights(observation, source_example, episode_example):
    mutated = copy.deepcopy(observation)
    mutated["publication_status"] = "public_beta"
    assert OBSERVATION_PUBLICATION_RIGHTS_REQUIRED in _codes(
        _validate_observation(mutated, source_example, episode_example)
    )


def test_structural_validation_does_not_prove_or_confirm_grounding(observation, source_example, episode_example):
    # Valid structure and a matching registry speaker do not independently
    # confirm a transcript-confirmed speaker identity.
    mutated = copy.deepcopy(observation)
    mutated["speaker"]["attribution_status"] = "transcript_confirmed"
    assert OBSERVATION_SPEAKER_NOT_TRANSCRIPT_CHECKED in _codes(
        _validate_observation(mutated, source_example, episode_example)
    )
    assert _validate_observation(
        mutated,
        source_example,
        episode_example,
        transcript_confirmed_speaker_ids=["example-podcast:person:host-one"],
    ) == []

    # A structurally valid record keeps its declared automated grounding status
    # without the validator upgrading it or setting human review.
    confirmed_claim = copy.deepcopy(observation)
    confirmed_claim["source_grounding_status"] = "confirmed"
    assert _validate_observation(confirmed_claim, source_example, episode_example) == []
    assert confirmed_claim["review_status"] == "draft"
    assert confirmed_claim["publication_eligibility"] == "ineligible"


def test_observation_rejects_verbatim_transcript_overlap(observation, source_example, episode_example):
    words = ["synthetic"] * 1 + [f"w{index}" for index in range(20)]
    mutated = copy.deepcopy(observation)
    mutated["observation"] = " ".join(words[:14])
    assert validators.find_verbatim_overlap_hits(mutated["observation"], words, window_words=12) > 0
    codes = _codes(_validate_observation(
        mutated, source_example, episode_example, transcript_words=words,
    ))
    assert "OBSERVATION_VERBATIM_OVERLAP" in codes


# ---------------------------------------------------------------------------
# Proposals and fingerprints


def test_proposal_fixture_validates_with_prompt_assignment_and_files(proposal, registry):
    assignment = {
        "job_id": "job-0007",
        "source_id": "example-podcast",
        "episode_id": "example-podcast:ep-0001",
        "episode_ids": ["example-podcast:ep-0001"],
        "input_fingerprint": proposal["input_fingerprint"],
        "prompt_sha256": proposal["prompt_sha256"],
    }
    assert validators.validate_proposal(
        proposal,
        registry=registry,
        assignment=assignment,
        prompt_bytes=(FIXTURES / "prompt.txt").read_bytes(),
        proposal_bytes=(FIXTURES / "proposal.json").read_bytes(),
        base_dir=ROOT,
    ) == []


def test_canonical_proposal_hash_excludes_self_referencing_hash_fields(proposal):
    base_hash = fp.proposal_fingerprint(proposal)
    assert proposal["observations"][0]["provenance"]["proposal_sha256"] == base_hash
    with_top_hash = copy.deepcopy(proposal)
    with_top_hash["proposal_sha256"] = "a" * 64
    assert fp.proposal_fingerprint(with_top_hash) == base_hash
    with_changed_provenance_hash = copy.deepcopy(proposal)
    with_changed_provenance_hash["observations"][0]["provenance"]["proposal_sha256"] = "b" * 64
    assert fp.proposal_fingerprint(with_changed_provenance_hash) == base_hash
    with_changed_content = copy.deepcopy(proposal)
    with_changed_content["observations"][0]["observation"] += " Changed."
    assert fp.proposal_fingerprint(with_changed_content) != base_hash


def test_proposal_rejects_assignment_scope_and_hash_mismatches(proposal, registry):
    assignment = {
        "job_id": "job-9999",
        "source_id": "example-podcast",
        "episode_id": "example-podcast:ep-0001",
        "episode_ids": ["example-podcast:ep-0001"],
        "input_fingerprint": "f" * 64,
    }
    codes = _codes(validators.validate_proposal(proposal, registry=registry, assignment=assignment, base_dir=ROOT))
    assert PROPOSAL_ASSIGNMENT_MISMATCH in codes

    scoped = {
        "job_id": "job-0007",
        "source_id": "example-podcast",
        "episode_id": "example-podcast:ep-0001",
        "episode_ids": ["example-podcast:ep-9999"],
        "input_fingerprint": proposal["input_fingerprint"],
    }
    assert PROPOSAL_EPISODE_OUT_OF_SCOPE in _codes(
        validators.validate_proposal(proposal, registry=registry, assignment=scoped, base_dir=ROOT)
    )

    assert PROPOSAL_PROMPT_HASH_MISMATCH in _codes(
        validators.validate_proposal(proposal, registry=registry, prompt_bytes=b"different prompt", base_dir=ROOT)
    )

    mutated = copy.deepcopy(proposal)
    mutated["observations"][0]["observation"] += " Changed without updating provenance."
    assert PROPOSAL_HASH_MISMATCH in _codes(
        validators.validate_proposal(mutated, registry=registry, base_dir=ROOT)
    )


def test_proposal_rejects_empty_duplicate_and_invalid_file(proposal, registry):
    mutated = copy.deepcopy(proposal)
    mutated["observations"] = []
    mutated["non_research_reason"] = None
    assert PROPOSAL_EMPTY_REQUIRES_REASON in _codes(
        validators.validate_proposal(mutated, registry=registry, base_dir=ROOT)
    )

    mutated = copy.deepcopy(proposal)
    mutated["observations"].append(copy.deepcopy(mutated["observations"][0]))
    assert PROPOSAL_DUPLICATE_OBSERVATION_ID in _codes(
        validators.validate_proposal(mutated, registry=registry, base_dir=ROOT)
    )

    assert PROPOSAL_FILE_INVALID in _codes(
        validators.validate_proposal(proposal, registry=registry, proposal_bytes=b"{", base_dir=ROOT)
    )


# ---------------------------------------------------------------------------
# Public artifacts


def test_public_artifact_fixture_validates(public_artifact, registry):
    assert validators.validate_public_artifact(public_artifact, registry=registry) == []


def test_public_artifact_rejects_forbidden_fields_and_unknown_rights(public_artifact, registry):
    mutated = copy.deepcopy(public_artifact)
    mutated["observations"][0]["transcript_text"] = "forbidden synthetic field"
    assert PUBLIC_FORBIDDEN_FIELD in _codes(validators.validate_public_artifact(mutated, registry=registry))

    unknown_rights_source = _source(registry, "example-podcast")
    mutated = copy.deepcopy(public_artifact)
    mutated["source"]["source_id"] = "example-podcast"
    codes = _codes(validators.validate_public_artifact(mutated, source=unknown_rights_source))
    assert PUBLIC_RIGHTS_REQUIRED in codes

    restricted_source = copy.deepcopy(_source(registry, "example-teaching"))
    restricted_source["publication"]["allowed_channels"] = ["draft_only"]
    assert PUBLIC_CHANNEL_NOT_ALLOWED in _codes(
        validators.validate_public_artifact(public_artifact, source=restricted_source)
    )


def test_public_artifact_requires_scripture_array_consistency(public_artifact, registry):
    mutated = copy.deepcopy(public_artifact)
    mutated["observations"][0]["related_scripture_references"] = []
    assert SCRIPTURE_ARRAY_MISMATCH in _codes(validators.validate_public_artifact(mutated, registry=registry))


# ---------------------------------------------------------------------------
# Stable episode identity and controlled reconciliation


def test_episode_identity_is_preserved_when_url_and_metadata_change(registry):
    source = _source(registry, "example-interviews")
    existing = [{
        "episode_id": "example-interviews:ep-stable",
        "source_guid": "synthetic-guid-stable",
        "episode_url": "https://interviews.example.invalid/episodes/old-url",
        "title": "Old Synthetic Title",
    }]
    observed = {
        "source_guid": "synthetic-guid-stable",
        "episode_url": "https://interviews.example.invalid/episodes/new-url",
        "title": "New Synthetic Title",
    }
    result = identifiers.reconcile_episode_identity(existing, observed, source=source)
    assert result["matched_by"] == "source_guid"
    assert result["episode_id"] == "example-interviews:ep-stable"
    assert result["record"]["episode_id"] == "example-interviews:ep-stable"
    assert "https://interviews.example.invalid/episodes/old-url" in result["record"]["identity_aliases"]
    assert result["record"]["episode_url"] == "https://interviews.example.invalid/episodes/new-url"


def test_episode_identity_reconciliation_uses_alias_and_manual_map(registry):
    source = _source(registry, "example-interviews")
    existing = [{
        "episode_id": "example-interviews:ep-stable",
        "episode_url": "https://interviews.example.invalid/episodes/old-url",
        "identity_aliases": ["https://interviews.example.invalid/episodes/older-url"],
    }]
    observed = {"episode_url": "https://interviews.example.invalid/episodes/older-url/"}
    result = identifiers.reconcile_episode_identity(existing, observed, source=source)
    assert result["matched_by"] == "identity_alias"
    assert result["episode_id"] == "example-interviews:ep-stable"

    manual = {"new-guid": "example-interviews:ep-stable"}
    observed = {
        "source_guid": "new-guid",
        "episode_url": "https://interviews.example.invalid/episodes/brand-new",
    }
    result = identifiers.reconcile_episode_identity(existing, observed, source=source, manual_identity_map=manual)
    assert result["matched_by"] == "manual"
    assert result["episode_id"] == "example-interviews:ep-stable"


def test_new_episode_id_is_deterministic_and_uses_source_guid(registry):
    source = _source(registry, "example-interviews")
    first = identifiers.derive_episode_id(
        source_id="example-interviews",
        source_guid="synthetic-guid-new",
        episode_url="https://interviews.example.invalid/episodes/0002",
        title="Synthetic Episode",
        source=source,
    )
    second = identifiers.derive_episode_id(
        source_id="example-interviews",
        source_guid="synthetic-guid-new",
        episode_url="https://interviews.example.invalid/episodes/0002",
        title="Synthetic Episode",
        source=source,
    )
    url_only = identifiers.derive_episode_id(
        source_id="example-interviews",
        source_guid=None,
        episode_url="https://interviews.example.invalid/episodes/0002",
        title="Synthetic Episode",
        source=source,
    )
    assert first == second
    assert first.startswith("example-interviews:ep-")
    assert first != url_only


# ---------------------------------------------------------------------------
# Naked Bible compatibility adapter and byte-identical public artifacts


@pytest.fixture(scope="module")
def naked_bible_round_trip():
    archive = adapter.read_archive()
    original_copy = copy.deepcopy(archive)
    universal = adapter.map_archive_to_universal(archive)
    restored = adapter.map_universal_to_archive(universal)
    return archive, original_copy, universal, restored


def test_naked_bible_adapter_round_trip_preserves_every_existing_value(naked_bible_round_trip):
    archive, original_copy, universal, restored = naked_bible_round_trip
    assert archive == original_copy
    assert restored == archive
    assert len(universal["episodes"]) == 479
    assert len(universal["observations"]) == 610
    assert [episode["episode_id"] for episode in universal["episodes"]] == [item["id"] for item in archive["episodes"]]
    assert [obs["observation_id"] for obs in universal["observations"]] == [item["id"] for item in archive["observations"]]


def test_naked_bible_adapter_preserves_displays_locators_and_scripture_consistency(naked_bible_round_trip):
    archive, _original, universal, _restored = naked_bible_round_trip
    legacy_by_id = {item["id"]: item for item in archive["observations"]}
    for mapped in universal["observations"]:
        legacy = legacy_by_id[mapped["observation_id"]]
        assert mapped["speaker"]["display_name"] == legacy["speaker"]
        assert mapped["observation"] == legacy["original_explanation"]
        assert mapped["source_locator_text"] == legacy["source_locator"]
        assert mapped["speaker_argument"]["source_locators"], mapped["observation_id"]
        primary = {rel["reference"] for rel in mapped["scripture_relationships"] if rel["role"] == "primary"}
        related = {rel["reference"] for rel in mapped["scripture_relationships"] if rel["role"] == "related"}
        assert set(mapped["primary_scripture_references"]) == primary
        assert set(mapped["related_scripture_references"]) == related
        assert set(mapped["research_subjects"]) <= set(validators.SUBJECT_LABELS)
        for relationship in mapped["scripture_relationships"]:
            assert validators._is_normalized_reference(relationship["reference"])


def test_naked_bible_public_artifacts_remain_byte_identical_and_valid(naked_bible_round_trip):
    archive, _original, _universal, restored = naked_bible_round_trip
    expected_hashes = _load_fixture("naked_bible_artifact_hashes.json")["artifacts"]
    for relative, expected in expected_hashes.items():
        actual = hashlib.sha256((ROOT / relative).read_bytes()).hexdigest()
        assert actual == expected, relative

    spec = importlib.util.spec_from_file_location("naked_bible_research", ROOT / "tools/naked_bible_research.py")
    nb = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(nb)
    projection = nb.public_projection(restored)
    expected_bytes = (json.dumps(projection, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    assert expected_bytes == (ROOT / "bhf_web/data/naked_bible_public.json").read_bytes()

    from tools import naked_bible_public_beta

    public_beta = json.loads((ROOT / "bhf_web/data/naked_bible_public_beta.json").read_text(encoding="utf-8"))
    audit = json.loads((
        ROOT
        / "docs/narrative-explorer/naked-bible-transcript-audit/public-beta/public-beta-audit.json"
    ).read_text(encoding="utf-8"))
    assert naked_bible_public_beta.validate_public_beta(public_beta, audit) == []
    assert (ROOT / "bhf_web/data/naked_bible_public_beta.json").read_bytes() == (
        ROOT / "bhf_web/data/naked_bible_community_beta.json"
    ).read_bytes()
    assert archive["schema_version"] == "2.0"


def test_adapter_does_not_review_promote_or_claim_grounding(naked_bible_round_trip):
    _archive, _original, universal, _restored = naked_bible_round_trip
    assert all(obs["review_status"] == "draft" for obs in universal["observations"])
    assert all(obs["publication_eligibility"] == "ineligible" for obs in universal["observations"])
    assert all(obs["rights"]["publication"] == "unknown" for obs in universal["observations"])


# ---------------------------------------------------------------------------
# Packaging, runtime boundary, and CLI


def test_no_production_runtime_imports_or_deployment_input_changes():
    for root_name in ("bhf_web", "bhf_agent"):
        for path in sorted((ROOT / root_name).rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            assert "research.podcasts" not in text, path
            assert "podcast_research" not in text, path

    vercel = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    include_files = vercel["functions"]["bhf_web/app.py"]["includeFiles"]
    assert "framework/research/podcasts" not in include_files
    assert "tools/podcast_research" not in include_files
    assert "bhf_web/data/**" not in include_files
    assert "bhf_web/data/naked_bible_*.json" in include_files
    assert "bhf_web/data/podcast_public_sources.json" in include_files
    assert "bhf_web/data/podcast-publication/*/*.{public,manifest}.json" in include_files
    for required in (
        "naked_bible_public.json",
        "naked_bible_public_beta.json",
        "naked_bible_community_beta.json",
    ):
        assert (ROOT / "bhf_web/data" / required).is_file()

    manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
    assert "research/podcasts" not in manifest
    assert "podcast_research" not in manifest
    assert "include bhf_web/data/naked_bible_public.json" in manifest
    assert "include bhf_web/data/naked_bible_public_beta.json" in manifest
    assert "include bhf_web/data/naked_bible_community_beta.json" in manifest


def _load_cli():
    spec = importlib.util.spec_from_file_location("podcast_research_cli", ROOT / "tools/podcast_research.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_cli_validation_commands_return_expected_exit_codes(capsys, tmp_path):
    cli = _load_cli()
    assert cli.main(["source", "validate", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["valid"] is True
    assert cli.main(["fixtures", "validate"]) == 0
    assert json.loads(capsys.readouterr().out)["valid"] is True
    assert cli.main(["naked-bible", "round-trip"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["round_trip_equal"] is True

    bad_registry = tmp_path / "bad-sources.json"
    bad_registry.write_text(json.dumps({"schema_version": "1.0", "sources": [{"schema_version": "1.0"}]}), encoding="utf-8")
    assert cli.main(["source", "validate", "--registry", str(bad_registry)]) == 1
    assert json.loads(capsys.readouterr().out)["valid"] is False

    proposal_result = cli.main([
        "validate-proposal",
        "--proposal", str(FIXTURES / "proposal.json"),
        "--prompt", str(FIXTURES / "prompt.txt"),
        "--registry", str(FIXTURES / "sources.json"),
        "--base-dir", str(ROOT),
    ])
    assert proposal_result == 0
    assert json.loads(capsys.readouterr().out)["valid"] is True
