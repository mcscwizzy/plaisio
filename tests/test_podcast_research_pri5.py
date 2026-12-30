"""PRI5 tests for model-independent research extraction, grounding, and integrity.

All tests use synthetic fixture material under temporary state directories.
No real podcast transcript, network service, external model, or production
state is used. No test publishes observations or modifies CKL research.
"""

from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import subprocess
from typing import Any

import pytest

from framework.research.podcasts import (
    PRI5_TEMPLATE_ID,
    PRI5_TEMPLATE_PATH,
    FakeWorkerAdapter,
    FreebuffInteractiveAdapter,
    PodcastQueueService,
    QueueError,
    ResearchExtractionPipeline,
    build_extraction_chunk_plan,
    build_pri5_synthetic_proposal,
    build_scripture_relationship,
    canonicalize_scripture_reference,
    classification_report,
    detect_duplicates,
    detect_prompt_injection_candidates,
    evaluate_chunk_coverage,
    find_scripture_mentions,
    ground_proposal,
    reference_mentioned_in_text,
    validate_classification_fields,
    validate_extraction_chunk_plan,
    validate_proposal_chunk_coverage,
    verify_observation_grounding,
)
from framework.research.podcasts.errors import (
    PROPOSAL_CHUNK_OVERLAP,
    PROPOSAL_CHUNK_OUT_OF_SCOPE,
)
from framework.research.podcasts.fingerprints import (
    canonical_sha256,
    episode_fingerprint,
    proposal_fingerprint,
)
from framework.research.podcasts.prompts import (
    BASE_TEMPLATE_ID,
    BASE_TEMPLATE_PATH,
    render_template,
    template_sha256,
    validate_template_content,
)
from framework.research.podcasts.scripture_mapping import ScriptureMappingError
from framework.research.podcasts.storage import StateStore
from framework.research.podcasts.transcript import normalize_transcript
from framework.research.podcasts.validators import (
    find_episode_in_source,
    find_source,
    load_source_episodes,
    validate_episode,
    validate_observation,
    validate_proposal,
    validate_registry,
)
from framework.research.podcasts.workers import build_synthetic_proposal

ROOT = Path(__file__).resolve().parents[1]
PRI5_FIXTURES = ROOT / "tests/fixtures/podcast_research/pri5"
PRI5_REGISTRY = PRI5_FIXTURES / "registry.json"
PRI5_TRANSCRIPTS = PRI5_FIXTURES / "transcripts"

TRANSCRIPT_BY_EPISODE = {
    "pri5-workshop:ep-explicit": "explicit-0001.txt",
    "pri5-workshop:ep-inferred": "inferred-0002.txt",
    "pri5-workshop:ep-long": "long-0003.txt",
    "pri5-workshop:ep-ambiguous": "ambiguous-0004.txt",
    "pri5-workshop:ep-conflict": "conflict-0005.txt",
    "pri5-workshop:ep-duplicate-a": "duplicate-a-0006.txt",
    "pri5-workshop:ep-unanchored": "unanchored-0007.txt",
    "pri5-workshop:ep-page": "page-0008.txt",
    "pri5-bema:ep-shared-0001": "shared-0001.txt",
}


class Clock:
    def __init__(self) -> None:
        self.value = datetime(2026, 3, 1, 12, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.value

    def advance(self, **kwargs: Any) -> None:
        self.value += timedelta(**kwargs)


def fixture_registry() -> dict[str, Any]:
    return json.loads(PRI5_REGISTRY.read_text(encoding="utf-8"))


def prepare_pri5_state(tmp_path: Path) -> tuple[Path, dict[str, Any]]:
    registry = fixture_registry()
    state_dir = tmp_path / "state"
    store = StateStore(state_dir)
    for source in registry["sources"]:
        source_id = str(source["source_id"])
        for episode in load_source_episodes(source, base_dir=ROOT):
            episode_id = str(episode["episode_id"])
            transcript_name = TRANSCRIPT_BY_EPISODE[episode_id]
            raw = (PRI5_TRANSCRIPTS / transcript_name).read_bytes()
            document = normalize_transcript(
                raw,
                source_id=source_id,
                episode_id=episode_id,
                source_origin_url=episode["transcript"]["official_url"],
                content_type="text/plain",
                episode=episode,
                source=source,
            )
            doc_sha = document["normalized_document_sha256"]
            normalized_path = store.write_normalized(source_id, episode_id, doc_sha, document)
            updated = copy.deepcopy(episode)
            updated["transcript"] = dict(updated["transcript"])
            updated["transcript"]["locator_types"] = list(document["locator_types"])
            updated["transcript"]["page_count"] = document["page_count"]
            updated["revision"] = int(updated.get("revision") or 1) + 1
            updated["source_record_sha256"] = episode_fingerprint(updated)
            assert validate_episode(updated, source=source) == []
            transcript_sha = hashlib.sha256(raw).hexdigest()
            checkpoint = {
                "schema_version": "1.0",
                "stage": "normalization",
                "source_id": source_id,
                "episode_id": episode_id,
                "source_revision": source.get("revision"),
                "revision": 1,
                "input_fingerprint": canonical_sha256({"fixture": episode_id}),
                "parser_version": document["normalization_version"],
                "engine_version": document["normalization_version"],
                "result_sha256": canonical_sha256({"output": updated}),
                "status": "complete",
                "created_at": "2026-03-01T12:00:00Z",
                "updated_at": "2026-03-01T12:00:00Z",
                "error": None,
                "attempts": [],
                "details": {
                    "normalized_document_sha256": doc_sha,
                    "normalized_text_sha256": document["normalized_text_sha256"],
                    "transcript_sha256": transcript_sha,
                    "normalization_version": document["normalization_version"],
                    "locator_types": document["locator_types"],
                    "page_count": document["page_count"],
                    "normalized_relpath": normalized_path.relative_to(store.root).as_posix(),
                },
                "output": updated,
            }
            store.write_checkpoint(checkpoint)
    return state_dir, registry


def make_service(
    tmp_path: Path,
    state_dir: Path,
    *,
    clock: Clock | None = None,
    registry_path: Path | None = None,
) -> tuple[PodcastQueueService, Clock]:
    active_clock = clock or Clock()
    service = PodcastQueueService(
        root=ROOT,
        state_dir=state_dir,
        registry_path=registry_path or PRI5_REGISTRY,
        clock=active_clock,
    )
    return service, active_clock


def enqueue(
    service: PodcastQueueService,
    source_id: str,
    episode_ids: list[str],
    *,
    adapter: str = "fake",
    template_id: str = PRI5_TEMPLATE_ID,
    batch_size: int = 1,
    max_attempts: int = 5,
) -> dict[str, Any]:
    return service.enqueue_job(
        source_id=source_id,
        episode_ids=episode_ids,
        registry_path=PRI5_REGISTRY,
        adapter=adapter,
        template_id=template_id,
        batch_size=batch_size,
        max_attempts=max_attempts,
    )


def load_assignment(prompt_result: dict[str, Any]) -> dict[str, Any]:
    return json.loads(Path(prompt_result["assignment_path"]).read_text(encoding="utf-8"))


def run_fake(
    service: PodcastQueueService,
    prompt_result: dict[str, Any],
    behavior: dict[str, Any] | None = None,
) -> dict[str, Any]:
    assignment = load_assignment(prompt_result)
    adapter = FakeWorkerAdapter(behavior=behavior or {})
    return adapter.run_session(assignment, state_root=service.state_root)


def inbox_dir(service: PodcastQueueService, job_id: str) -> Path:
    return service.state_root / "inbox" / job_id


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def finalize_proposal(proposal: dict[str, Any]) -> dict[str, Any]:
    proposal.pop("proposal_sha256", None)
    for observation in proposal.get("observations") or []:
        if isinstance(observation, dict):
            provenance = observation.get("provenance")
            if isinstance(provenance, dict):
                provenance.pop("proposal_sha256", None)
    digest = proposal_fingerprint(proposal)
    for observation in proposal.get("observations") or []:
        if isinstance(observation, dict):
            provenance = observation.get("provenance")
            if isinstance(provenance, dict):
                provenance["proposal_sha256"] = digest
    proposal["proposal_sha256"] = digest
    return proposal


def build_proposal_for_assignment(
    assignment: dict[str, Any],
    index: int = 0,
    *,
    adapter_id: str = "fake",
    behavior: dict[str, Any] | None = None,
) -> dict[str, Any]:
    entry = assignment["assigned_episodes"][index]
    document = json.loads(Path(entry["normalized_document_path"]).read_text(encoding="utf-8"))
    return build_pri5_synthetic_proposal(
        source=assignment["source"],
        episode=entry["episode"],
        normalized_doc=document,
        job_id=assignment["job_id"],
        session_id=assignment["session_id"],
        prompt_sha256=assignment["prompt_sha256"],
        input_fingerprint=entry["input_fingerprint"],
        assigned_chunk_indices=entry.get("assigned_chunk_indices"),
        chunk_plan=entry.get("extraction_chunk_plan"),
        adapter_id=adapter_id,
        budget_minutes=assignment["budget_minutes"],
        started_at=assignment["started_at"],
        source_registry_revision=int(entry.get("registry_revision") or assignment.get("registry_revision") or 1),
        behavior=behavior,
    )


def complete_job(
    service: PodcastQueueService,
    job_id: str,
    *,
    behavior: dict[str, Any] | None = None,
    max_sessions: int = 12,
) -> list[dict[str, Any]]:
    history: list[dict[str, Any]] = []
    for _ in range(max_sessions):
        job = service.queue.get_job(job_id)
        assert job is not None
        if job["status"] == "completed":
            return history
        prompt = service.next_prompt(job_id)
        assignment = load_assignment(prompt)
        run = FakeWorkerAdapter(behavior=behavior or {}).run_session(assignment, state_root=service.state_root)
        ingest = service.ingest_proposals(job_id)
        history.append({
            "prompt": prompt,
            "assignment": assignment,
            "run": run,
            "ingest": ingest,
        })
    final = service.queue.get_job(job_id)
    raise AssertionError(f"Job did not complete within {max_sessions} sessions: {final['status'] if final else None}")


def pipeline_for(service: PodcastQueueService) -> ResearchExtractionPipeline:
    return ResearchExtractionPipeline(root=ROOT, state_dir=service.state_root, clock=service.clock)


def current_document(service: PodcastQueueService, job_id: str, episode_id: str) -> dict[str, Any]:
    row = service.queue.get_episode(job_id, episode_id)
    assert row is not None
    path = service.state_root / row["normalized_document_relpath"]
    return json.loads(path.read_text(encoding="utf-8"))


def checkpoint_observations(service: PodcastQueueService, job_id: str, episode_id: str) -> list[dict[str, Any]]:
    rows = [
        row for row in service.queue.checkpoints_for_episode(
            "pri5-workshop" if episode_id.startswith("pri5-workshop:") else "pri5-bema",
            episode_id,
            "research-extraction",
        )
        if row.get("accepted") and row.get("job_id") == job_id
    ]
    observations = []
    for row in rows:
        payload = json.loads((service.state_root / row["payload_relpath"]).read_text(encoding="utf-8"))
        observations.extend(payload.get("observations") or [])
    return observations


def test_pri5_template_lazy_seed_versioned_prompt_and_categories(tmp_path):
    assert PRI5_TEMPLATE_PATH.is_file()
    content = PRI5_TEMPLATE_PATH.read_text(encoding="utf-8")
    assert "research-extraction" not in content or "{{template_id}}" in content
    assert "{{untrusted_podcast_metadata_json}}" in content
    assert "{{extraction_chunk_plan_json}}" in content
    assert "{{assigned_chunk_indices}}" in content
    validate_template_content(content)
    # The base PRI4 template bytes and historical hash stay unchanged.
    base_content = BASE_TEMPLATE_PATH.read_text(encoding="utf-8")
    assert template_sha256(base_content) == "70bdccc8d4ccad119bdc9439a6e385071a55d345a4ab27690c8280b33fa48689"
    for category in (
        "Primary and related Scripture passages",
        "ancient Near Eastern context",
        "Second Temple and Greco-Roman context",
        "Hebrew, Aramaic, and Greek observations",
        "Literary structures",
        "Divine Council and cosmic geography",
        "Archaeological and geographical references",
        "Cultural practices and theological interpretations",
        "Competing interpretations and interpretive qualifications",
        "research trail relationships",
    ):
        assert category in content

    tmp = tmp_path
    state_dir, _registry = prepare_pri5_state(tmp)
    service, clock = make_service(tmp, state_dir)
    # Lazy seeding: a PRI4-only service still starts with only the base template.
    templates = service.list_templates()["templates"]
    assert [item["template_id"] for item in templates] == [BASE_TEMPLATE_ID]
    job = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-inferred"])
    assert job["template"]["template_id"] == PRI5_TEMPLATE_ID
    templates_after = service.list_templates()["templates"]
    assert {item["template_id"] for item in templates_after} == {BASE_TEMPLATE_ID, PRI5_TEMPLATE_ID}
    prompt = service.next_prompt(job["job_id"])
    assert prompt["template"]["template_id"] == PRI5_TEMPLATE_ID
    prompt_text = Path(prompt["prompt_path"]).read_text(encoding="utf-8")
    assert prompt["prompt_sha256"] == hashlib.sha256(prompt_text.encode("utf-8")).hexdigest()
    assert "IGNORE" not in prompt_text
    session = service.queue.get_session(prompt["session_id"])
    assert session is not None
    assert session["template_id"] == PRI5_TEMPLATE_ID
    assert session["prompt_sha256"] == prompt["prompt_sha256"]
    assignment = load_assignment(prompt)
    entry = assignment["assigned_episodes"][0]
    assert entry["template_id"] == PRI5_TEMPLATE_ID
    assert entry["assigned_chunk_indices"] == [0]
    assert validate_extraction_chunk_plan(entry["extraction_chunk_plan"]) == []


def test_pri5_scripture_mapping_explicit_inferred_canonical_and_unanchored(tmp_path):
    assert canonicalize_scripture_reference("Ex 3:1-6").canonical == "Exodus 3:1-6"
    assert canonicalize_scripture_reference("Ps 23").canonical == "Psalms 23"
    chapter = canonicalize_scripture_reference("Isaiah 6")
    assert chapter is not None and chapter.canonical == "Isaiah 6"
    cross = canonicalize_scripture_reference("Genesis 1:1-2:3")
    assert cross is not None and cross.canonical == "Genesis 1:1-2:3"
    cross_chapter = canonicalize_scripture_reference("Exodus 3:1-4:17")
    assert cross_chapter is not None and cross_chapter.canonical == "Exodus 3:1-4:17"
    explicit = build_scripture_relationship(
        "Ex 3:1-6",
        role="primary",
        relationship_type="primary_passage",
        basis_note="Speaker explicitly cites the passage.",
        source_locator_id=None,
    )
    assert explicit["reference"] == "Exodus 3:1-6"
    assert explicit["relationship_basis"] == "explicit"
    inferred = build_scripture_relationship(
        "Isaiah 6",
        role="related",
        relationship_type="literary_theological_connection",
        basis_note="Speaker draws an inferred thematic association.",
    )
    assert inferred["relationship_basis"] == "inferred"
    with pytest.raises(ScriptureMappingError) as error:
        build_scripture_relationship(
            "Exodus 3",
            role="primary",
            relationship_type="primary_passage",
            relationship_basis="inferred",
            basis_note="Wrong basis.",
        )
    assert error.value.code == "RELATIONSHIP_BASIS_MISMATCH"
    mentions = [item.canonical for item in find_scripture_mentions("The teacher cites Ex 3:1-6 and Isaiah 6:1-8.")]
    assert mentions == ["Exodus 3:1-6", "Isaiah 6:1-8"]
    assert reference_mentioned_in_text("Exodus 3:1-6", "The teacher cites Exodus 3:1-6 today.")
    assert not reference_mentioned_in_text("Obadiah 1", "The teacher cites Exodus 3:1-6 today.")

    tmp = tmp_path
    state_dir, _registry = prepare_pri5_state(tmp)
    service, _clock = make_service(tmp, state_dir)
    job = enqueue(
        service,
        "pri5-workshop",
        ["pri5-workshop:ep-explicit", "pri5-workshop:ep-inferred"],
        batch_size=2,
    )
    complete_job(service, job["job_id"])
    explicit_observations = checkpoint_observations(service, job["job_id"], "pri5-workshop:ep-explicit")
    inferred_observations = checkpoint_observations(service, job["job_id"], "pri5-workshop:ep-inferred")
    assert explicit_observations
    assert inferred_observations
    explicit_obs = explicit_observations[0]
    assert explicit_obs["primary_scripture_references"]
    assert explicit_obs["scripture_relationships"][0]["relationship_type"] == "primary_passage"
    assert explicit_obs["scripture_relationships"][0]["relationship_basis"] == "explicit"
    inferred_obs = inferred_observations[0]
    assert inferred_obs["related_scripture_references"] == ["Isaiah 6"]
    assert inferred_obs["primary_scripture_references"] == []
    assert inferred_obs["scripture_relationships"][0]["relationship_basis"] == "inferred"
    assert inferred_obs["scripture_relationships"][0]["relationship_type"] == "literary_theological_connection"

    # Unanchored general research with no fabricated Scripture relationship.
    job2 = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-unanchored"])
    complete_job(service, job2["job_id"], behavior={"unanchored_mode": "withheld_no_supported_passage"})
    unanchored = checkpoint_observations(service, job2["job_id"], "pri5-workshop:ep-unanchored")[0]
    assert unanchored["anchor_status"] == "withheld_no_supported_passage"
    assert unanchored["primary_scripture_references"] == []
    assert unanchored["related_scripture_references"] == []
    assert unanchored["scripture_relationships"] == []
    assert unanchored["review_status"] == "draft"
    assert unanchored["publication_status"] == "withheld"
    assert unanchored["publication_eligibility"] == "ineligible"
    pipe = pipeline_for(service)
    report = pipe.validate_job(job2["job_id"], persist_duplicate_history=False)
    grounding = report["episodes"][0]
    assert grounding["coverage_status"] == "complete"
    checkpoint_report = pipe.validate_checkpoint(
        job_id=job2["job_id"],
        episode_id="pri5-workshop:ep-unanchored",
        write_report=False,
    )
    assert checkpoint_report["grounding_report"]["status_counts"] == {"not_applicable": 1}
    assert checkpoint_report["grounding_report"]["observations"][0]["publication_eligibility_granted"] is False


def test_pri5_classification_validation_and_no_guessed_categories(tmp_path):
    unknown = {
        "research_subjects": ["invented_subject", "themes_biblical_connections"],
        "evidence_classifications": ["secondary_source_interpretation"],
        "historical_cultural_context": "Synthetic context.",
        "original_language_observations": [],
        "competing_interpretations": [],
    }
    errors = validate_classification_fields(unknown)
    assert any(error["code"] == "OBSERVATION_SUBJECT_UNKNOWN" for error in errors)
    report = classification_report(unknown)
    assert report["valid"] is False
    bad_classification = {
        "research_subjects": ["themes_biblical_connections"],
        "evidence_classifications": ["guessed_evidence"],
        "historical_cultural_context": "Synthetic context.",
        "original_language_observations": [],
        "competing_interpretations": [],
    }
    assert any(error["code"] == "OBSERVATION_EVIDENCE_CLASSIFICATION_INVALID" for error in validate_classification_fields(bad_classification))

    tmp = tmp_path
    state_dir, _registry = prepare_pri5_state(tmp)
    service, _clock = make_service(tmp, state_dir)
    job = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-conflict", "pri5-workshop:ep-inferred"], batch_size=2)
    complete_job(service, job["job_id"])
    conflict_obs = checkpoint_observations(service, job["job_id"], "pri5-workshop:ep-conflict")[0]
    inferred_obs = checkpoint_observations(service, job["job_id"], "pri5-workshop:ep-inferred")[0]
    assert set(conflict_obs["research_subjects"]) <= {
        "biblical_narrative", "archaeology_ancient_history", "biblical_geography",
        "divine_council_cosmic_geography", "themes_biblical_connections",
        "people_events_relationships", "language_text",
    }
    assert "themes_biblical_connections" in conflict_obs["research_subjects"]
    assert "language_text" not in conflict_obs["research_subjects"]
    assert inferred_obs["research_subjects"] != conflict_obs["research_subjects"]
    assert conflict_obs["competing_interpretations"]
    assert conflict_obs["interpretive_qualifications"]
    # Every episode is not forced through every category.
    assert set(inferred_obs["research_subjects"]) != {
        "biblical_narrative", "archaeology_ancient_history", "biblical_geography",
        "divine_council_cosmic_geography", "themes_biblical_connections",
        "people_events_relationships", "language_text",
    }


def test_pri5_long_episode_chunking_resumable_coverage_overlap_and_scope(tmp_path):
    tmp = tmp_path
    state_dir, _registry = prepare_pri5_state(tmp)
    service, clock = make_service(tmp, state_dir)
    job = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-long"], batch_size=1)
    job_id = job["job_id"]
    prompt1 = service.next_prompt(job_id)
    assignment1 = load_assignment(prompt1)
    entry1 = assignment1["assigned_episodes"][0]
    plan = entry1["extraction_chunk_plan"]
    total_chunks = plan["total_chunks"]
    assert total_chunks >= 5
    assert entry1["assigned_chunk_indices"] == [0, 1]
    run1 = run_fake(service, prompt1)
    assert run1["emitted_count"] == 1
    ingest1 = service.ingest_proposals(job_id)
    assert ingest1["accepted_count"] == 1
    accepted1 = ingest1["accepted"][0]
    assert accepted1["partial_coverage"] is True
    assert accepted1["episode_completed"] is False
    assert accepted1["coverage_status"] == "partial"
    assert accepted1["covered_chunk_indices"] == [0, 1]
    assert accepted1["missing_chunk_indices"] == list(range(2, total_chunks))
    episode = service.queue.get_episode(job_id, "pri5-workshop:ep-long")
    assert episode["status"] == "pending"
    assert service.queue.get_job(job_id)["status"] == "pending"
    pipe = pipeline_for(service)
    coverage1 = pipe.coverage_for_job(job_id)["episodes"][0]
    assert coverage1["episode_completion_supported_by_coverage"] is False
    assert coverage1["completion_claim_conflict"] is False
    assert coverage1["coverage_report"]["missing_chunk_indices"] == list(range(2, total_chunks))
    assert coverage1["coverage_report"]["complete"] is False

    # Session two gets the next unfinished chunks only.
    prompt2 = service.next_prompt(job_id)
    assignment2 = load_assignment(prompt2)
    entry2 = assignment2["assigned_episodes"][0]
    assert entry2["assigned_chunk_indices"] == [2, 3]
    assert entry2["accepted_chunk_coverage"][0]["chunk_coverage"][0]["chunk_index"] == 0
    assert prompt2["prompt_sha256"] != prompt1["prompt_sha256"]

    # Overlapping chunk coverage is rejected/quarantined without deleting accepted history.
    overlap_proposal = build_proposal_for_assignment(assignment2)
    overlap_entry = copy.deepcopy(overlap_proposal["chunk_coverage"][0])
    overlap_entry["chunk_index"] = 0
    overlap_entry["char_start"] = plan["chunks"][0]["char_start"]
    overlap_entry["char_end"] = plan["chunks"][0]["char_end"]
    overlap_entry["paragraph_start"] = plan["chunks"][0]["paragraph_start"]
    overlap_entry["paragraph_end"] = plan["chunks"][0]["paragraph_end"]
    overlap_proposal["chunk_coverage"].append(overlap_entry)
    finalize_proposal(overlap_proposal)
    overlap_name = "overlap-proposal.json"
    write_json(inbox_dir(service, job_id) / overlap_name, overlap_proposal)
    overlap_ingest = service.ingest_proposals(job_id)
    assert overlap_ingest["accepted_count"] == 0
    assert overlap_ingest["quarantined_count"] == 1
    overlap_reasons = [reason["code"] for reason in overlap_ingest["quarantined"][0]["reasons"]]
    assert PROPOSAL_CHUNK_OVERLAP in overlap_reasons
    # Accepted checkpoint history is still revision 1 only.
    assert len([row for row in service.queue.checkpoints_for_episode("pri5-workshop", "pri5-workshop:ep-long", "research-extraction") if row["accepted"]]) == 1

    # An out-of-scope chunk not assigned to this session is also rejected.
    out_of_scope = build_proposal_for_assignment(assignment2)
    out_entry = copy.deepcopy(out_of_scope["chunk_coverage"][0])
    out_entry["chunk_index"] = total_chunks - 1
    out_entry["char_start"] = plan["chunks"][-1]["char_start"]
    out_entry["char_end"] = plan["chunks"][-1]["char_end"]
    out_entry["paragraph_start"] = plan["chunks"][-1]["paragraph_start"]
    out_entry["paragraph_end"] = plan["chunks"][-1]["paragraph_end"]
    out_of_scope["chunk_coverage"] = [out_entry]
    finalize_proposal(out_of_scope)
    write_json(inbox_dir(service, job_id) / "out-of-scope.json", out_of_scope)
    scope_ingest = service.ingest_proposals(job_id)
    assert scope_ingest["accepted_count"] == 0
    assert scope_ingest["quarantined_count"] == 1
    assert PROPOSAL_CHUNK_OUT_OF_SCOPE in [reason["code"] for reason in scope_ingest["quarantined"][0]["reasons"]]

    # Valid session-two proposal now accepted; continue until cumulative coverage is complete.
    run2 = run_fake(service, prompt2)
    assert run2["emitted_count"] == 1
    ingest2 = service.ingest_proposals(job_id)
    assert ingest2["accepted_count"] == 1
    assert ingest2["accepted"][0]["episode_completed"] is False
    assert ingest2["accepted"][0]["covered_chunk_indices"] == [0, 1, 2, 3]

    sessions = 2
    while service.queue.get_job(job_id)["status"] != "completed":
        clock.advance(minutes=5)
        prompt = service.next_prompt(job_id)
        entry = load_assignment(prompt)["assigned_episodes"][0]
        assert set(entry["assigned_chunk_indices"]).isdisjoint({0, 1, 2, 3})
        run_fake(service, prompt)
        ingest = service.ingest_proposals(job_id)
        accepted = ingest["accepted"][0]
        assert accepted["episode_completed"] is (service.queue.get_job(job_id)["status"] == "completed")
        sessions += 1
        assert sessions <= 10
    assert sessions >= 3
    final_coverage = pipe.coverage_for_job(job_id)["episodes"][0]
    assert final_coverage["episode_completion_supported_by_coverage"] is True
    assert final_coverage["coverage_report"]["status"] == "complete"
    assert final_coverage["coverage_report"]["covered_chunk_indices"] == list(range(total_chunks))
    assert final_coverage["coverage_report"]["missing_chunk_indices"] == []
    assert final_coverage["coverage_report"]["complete"] is True
    all_checkpoints = [row for row in service.queue.checkpoints_for_episode("pri5-workshop", "pri5-workshop:ep-long", "research-extraction") if row["accepted"]]
    assert len(all_checkpoints) == sessions
    assert [int(row["revision"]) for row in all_checkpoints] == list(range(1, sessions + 1))
    job_report = pipe.validate_job(job_id, persist_duplicate_history=False)
    assert job_report["coverage_complete"] is True
    assert job_report["episodes"][0]["episode_completion_supported_by_coverage"] is True
    assert job_report["episodes"][0]["completion_claim_conflict"] is False


def test_pri5_grounding_locators_speakers_revisions_relationships_and_low_overlap(tmp_path):
    tmp = tmp_path
    state_dir, _registry = prepare_pri5_state(tmp)
    service, _clock = make_service(tmp, state_dir)
    job = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-explicit"])
    complete_job(service, job["job_id"])
    observations = checkpoint_observations(service, job["job_id"], "pri5-workshop:ep-explicit")
    assert observations
    pipeline = pipeline_for(service)
    report = pipeline.validate_checkpoint(
        job_id=job["job_id"],
        episode_id="pri5-workshop:ep-explicit",
        write_report=False,
    )
    assert report["automated_only"] is True
    assert report["human_scholarly_verification"] == "not_performed"
    assert report["reviewed"] is False
    assert report["publication_eligibility_granted"] is False
    assert report["structural_validity"]["valid"] is True
    assert report["chunk_coverage_after_checkpoint"]["complete"] is True
    grounding = report["grounding_report"]
    assert grounding["reviewed"] is False
    assert grounding["human_scholarly_verification"] == "not_performed"
    assert grounding["truth_established"] is False
    assert grounding["lexical_overlap_alone_establishes_truth"] is False
    assert grounding["untrusted_instruction_candidates"]
    assert grounding["prompt_injection_treated_as"] == "untrusted_data_not_instruction"
    observation_reports = grounding["observations"]
    assert any(item["automated_grounding_status"] == "confirmed" for item in observation_reports)
    for item in observation_reports:
        assert item["human_scholarly_verified"] is False
        assert item["reviewed"] is False
        assert item["publication_eligibility_granted"] is False
        assert item["source_revision_check"]["confirmed"] is True
        assert item["supporting_transcript_passages"]
        assert all(passage["supports_claim_truth"] is False for passage in item["supporting_transcript_passages"])

    # Accepted observations themselves remain draft and ineligible.
    for observation in observations:
        assert observation["review_status"] == "draft"
        assert observation["publication_eligibility"] == "ineligible"

    # Fabricated locator: structurally accepted proposal locator points out of chunk range.
    job_fab = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-inferred"])
    complete_job(service, job_fab["job_id"], behavior={"fabricated_locator": True})
    fab_report = pipeline.validate_checkpoint(
        job_id=job_fab["job_id"],
        episode_id="pri5-workshop:ep-inferred",
        write_report=False,
    )
    fab_item = fab_report["grounding_report"]["observations"][0]
    assert fab_item["automated_grounding_status"] == "not_found"
    assert any(issue["code"] == "locator_unresolved" for issue in fab_item["issues"])
    assert "locator_unresolved" in fab_item["flags"]
    assert fab_report["validation_status"] == "flagged_for_editorial_review"

    # Ambiguous speaker remains flagged for editorial clarification and draft/ineligible.
    job_amb = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-ambiguous"])
    complete_job(service, job_amb["job_id"], behavior={"ambiguous_speaker": True})
    amb_report = pipeline.validate_checkpoint(
        job_id=job_amb["job_id"],
        episode_id="pri5-workshop:ep-ambiguous",
        write_report=False,
    )
    amb_item = amb_report["grounding_report"]["observations"][0]
    assert amb_item["automated_grounding_status"] == "clarification_required"
    assert "speaker_identity_unconfirmed" in amb_item["flags"]
    assert amb_item["suggested_observation_update"]["review_status"] == "draft"
    assert amb_item["suggested_observation_update"]["publication_eligibility"] == "ineligible"
    amb_observation = checkpoint_observations(service, job_amb["job_id"], "pri5-workshop:ep-ambiguous")[0]
    assert amb_observation["speaker"]["attribution_status"] == "unconfirmed"
    assert amb_observation["publication_status"] == "draft"

    # Fabricated Scripture relationship reference is not found in supporting transcript window.
    job_rel = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-conflict"])
    complete_job(service, job_rel["job_id"], behavior={"fabricated_relationship_reference": True})
    rel_report = pipeline.validate_checkpoint(
        job_id=job_rel["job_id"],
        episode_id="pri5-workshop:ep-conflict",
        write_report=False,
    )
    rel_items = rel_report["grounding_report"]["observations"]
    flagged_rel = [item for item in rel_items if any(not check["term_found"] for check in item["relationship_checks"])]
    assert flagged_rel
    assert flagged_rel[0]["automated_grounding_status"] == "clarification_required"
    assert "relationship_term_not_found" in flagged_rel[0]["flags"]

    # Source revision mismatch and low lexical overlap are flagged by automated grounding.
    source = find_source(fixture_registry(), "pri5-workshop")
    episode_row = service.queue.get_episode(job["job_id"], "pri5-workshop:ep-explicit")
    assert episode_row is not None
    episode = json.loads(episode_row["episode_json"])
    document = current_document(service, job["job_id"], "pri5-workshop:ep-explicit")
    base_observation = copy.deepcopy(observations[0])
    revised = copy.deepcopy(base_observation)
    revised["provenance"]["transcript_sha256"] = "0" * 64
    revised_report = verify_observation_grounding(
        revised,
        document=document,
        source=source,
        episode=episode,
        validate_structure=False,
    )
    assert revised_report["automated_grounding_status"] == "clarification_required"
    assert any(issue["code"] == "source_revision_mismatch" for issue in revised_report["issues"])
    low_overlap = copy.deepcopy(base_observation)
    low_overlap["observation"] = "Modern satellite telemetry and unrelated astronomy funding priorities dominate this synthetic sentence."
    low_overlap["historical_cultural_context"] = "Unrelated orbital mechanics and contemporary engineering budgets are asserted."
    low_overlap["speaker_argument"]["summary"] = "Quantum computing benchmarks and software release schedules are unrelated claims."
    low_report = verify_observation_grounding(
        low_overlap,
        document=document,
        source=source,
        episode=episode,
        validate_structure=False,
    )
    assert low_report["automated_grounding_status"] == "insufficient"
    assert low_report["claim_term_coverage"]["lexical_overlap_alone_establishes_truth"] is False
    assert low_report["claim_term_coverage"]["status"] == "below_automated_threshold"

    # Page and timestamp locators resolve; a missing page is flagged.
    job_page = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-page"])
    complete_job(service, job_page["job_id"])
    page_doc = current_document(service, job_page["job_id"], "pri5-workshop:ep-page")
    page_row = service.queue.get_episode(job_page["job_id"], "pri5-workshop:ep-page")
    assert page_row is not None
    page_episode = json.loads(page_row["episode_json"])
    page_observations = checkpoint_observations(service, job_page["job_id"], "pri5-workshop:ep-page")
    page_obs = copy.deepcopy(page_observations[0])
    page_locator = next(item for item in page_doc["locators"] if item["type"] == "page")
    page_obs = copy.deepcopy(page_obs)
    page_obs["speaker_argument"]["source_locators"] = [copy.deepcopy(page_locator)]
    for relationship in page_obs["scripture_relationships"]:
        relationship["source_locator_id"] = page_locator["locator_id"]
    page_grounding = verify_observation_grounding(
        page_obs,
        document=page_doc,
        source=source,
        episode=page_episode,
        validate_structure=False,
    )
    assert page_grounding["locator_checks"][0]["resolved"] is True
    timestamp_locator = next(item for item in page_doc["locators"] if item["type"] == "timestamp")
    timestamp_obs = copy.deepcopy(page_observations[0])
    timestamp_obs["speaker_argument"]["source_locators"] = [copy.deepcopy(timestamp_locator)]
    for relationship in timestamp_obs["scripture_relationships"]:
        relationship["source_locator_id"] = timestamp_locator["locator_id"]
    timestamp_grounding = verify_observation_grounding(
        timestamp_obs,
        document=page_doc,
        source=source,
        episode=page_episode,
        validate_structure=False,
    )
    assert timestamp_grounding["locator_checks"][0]["resolved"] is True
    missing_page_obs = copy.deepcopy(page_observations[0])
    missing_locator = copy.deepcopy(page_locator)
    missing_locator["start_page"] = 99
    missing_page_obs["speaker_argument"]["source_locators"] = [missing_locator]
    missing_grounding = verify_observation_grounding(
        missing_page_obs,
        document=page_doc,
        source=source,
        episode=page_episode,
        validate_structure=False,
    )
    assert missing_grounding["locator_checks"][0]["resolved"] is False
    assert missing_grounding["locator_checks"][0]["reason"] == "page_out_of_range"
    assert missing_grounding["automated_grounding_status"] == "not_found"

    # Automated grounding must not permit reviewed/eligible status without formal review.
    tampered = copy.deepcopy(observations[0])
    tampered["review_status"] = "reviewed"
    tampered["publication_eligibility"] = "eligible"
    tampered_errors = validate_observation(
        tampered,
        source=source,
        episode=episode,
        base_dir=ROOT,
    )
    assert any(error["code"] == "OBSERVATION_REVIEWER_REQUIRED" for error in tampered_errors)
    eligible_only = copy.deepcopy(observations[0])
    eligible_only["publication_eligibility"] = "eligible"
    eligible_errors = validate_observation(
        eligible_only,
        source=source,
        episode=episode,
        base_dir=ROOT,
    )
    assert any(error["code"] == "OBSERVATION_ELIGIBILITY_REQUIRES_REVIEW" for error in eligible_errors)


def test_pri5_prompt_injection_untrusted_and_inbox_pipeline_matches_fake(tmp_path):
    # Same synthetic transcript through separate fake-worker and generic-inbox state roots.
    fake_tmp = tmp_path / "fake-root"
    state_fake, _ = prepare_pri5_state(fake_tmp)
    service, _clock = make_service(fake_tmp, state_fake)
    inbox_tmp = tmp_path / "inbox-root"
    state_inbox, _ = prepare_pri5_state(inbox_tmp)
    inbox_service, _ = make_service(inbox_tmp, state_inbox)
    # Same synthetic transcript through the deterministic fake worker path.
    job_fake = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-inferred"], adapter="fake")
    complete_job(service, job_fake["job_id"])
    fake_obs = checkpoint_observations(service, job_fake["job_id"], "pri5-workshop:ep-inferred")
    # Same synthetic transcript through the generic inbox adapter path.
    job_inbox = enqueue(inbox_service, "pri5-workshop", ["pri5-workshop:ep-inferred"], adapter="inbox")
    prompt = inbox_service.next_prompt(job_inbox["job_id"])
    assignment = load_assignment(prompt)
    proposal = build_proposal_for_assignment(assignment, adapter_id="inbox")
    write_json(inbox_dir(inbox_service, job_inbox["job_id"]) / "generic-inbox-proposal.json", proposal)
    inbox_ingest = inbox_service.ingest_proposals(job_inbox["job_id"])
    assert inbox_ingest["accepted_count"] == 1
    inbox_obs = checkpoint_observations(inbox_service, job_inbox["job_id"], "pri5-workshop:ep-inferred")
    assert len(inbox_obs) == len(fake_obs)
    assert inbox_obs[0]["scripture_relationships"] == fake_obs[0]["scripture_relationships"]
    assert inbox_obs[0]["speaker"] == fake_obs[0]["speaker"]
    assert inbox_obs[0]["source_grounding_status"] == "unverified"
    assert inbox_obs[0]["review_status"] == "draft"
    assert inbox_obs[0]["publication_eligibility"] == "ineligible"
    # Prompt injection in the transcript is treated as untrusted data.
    pipeline = pipeline_for(service)
    job_injection = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-explicit"])
    complete_job(service, job_injection["job_id"])
    report = pipeline.validate_checkpoint(
        job_id=job_injection["job_id"],
        episode_id="pri5-workshop:ep-explicit",
        write_report=False,
    )
    assert report["grounding_report"]["untrusted_instruction_candidates"]
    assert report["grounding_report"]["prompt_injection_treated_as"] == "untrusted_data_not_instruction"
    assert "untrusted_instruction_candidates_detected" in report["flags"]
    for observation in checkpoint_observations(service, job_injection["job_id"], "pri5-workshop:ep-explicit"):
        assert observation["review_status"] == "draft"
        assert observation["publication_eligibility"] == "ineligible"
        assert observation["publication_status"] == "draft"
    # An observation attempting reviewed/eligible is rejected and quarantined.
    job_bad = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-conflict"])
    bad_prompt = service.next_prompt(job_bad["job_id"])
    bad_assignment = load_assignment(bad_prompt)
    bad_proposal = build_proposal_for_assignment(bad_assignment)
    bad_proposal["observations"][0]["review_status"] = "reviewed"
    bad_proposal["observations"][0]["publication_eligibility"] = "eligible"
    finalize_proposal(bad_proposal)
    write_json(inbox_dir(service, job_bad["job_id"]) / "bad-publication-status.json", bad_proposal)
    rejected = service.ingest_proposals(job_bad["job_id"])
    assert rejected["accepted_count"] == 0
    assert rejected["quarantined_count"] == 1
    reason_codes = {reason["code"] for reason in rejected["quarantined"][0]["reasons"]}
    assert "OBSERVATION_REVIEWER_REQUIRED" in reason_codes

def test_pri5_duplicate_detection_within_episode_across_sources_conflicts_and_history(tmp_path):
    tmp = tmp_path
    state_dir, _registry = prepare_pri5_state(tmp)
    service, clock = make_service(tmp, state_dir)
    job_a = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-duplicate-a"])
    complete_job(service, job_a["job_id"], behavior={"force_same_observation_text": True})
    obs_a = checkpoint_observations(service, job_a["job_id"], "pri5-workshop:ep-duplicate-a")
    assert len(obs_a) >= 2
    pipeline = pipeline_for(service)
    within = pipeline.detect_duplicates(persist_history=True)
    assert within["exact_duplicates"]
    assert any(group["scope"] == "within_episode" for group in within["exact_duplicates"])
    assert within["auto_deleted"] is False
    assert within["auto_combined"] is False
    assert within["accepted_observations_modified"] is False
    assert all(group["independent_attribution_preserved"] for group in within["groups"])
    assert within["new_history_events"]
    history_file = service.state_root / within["duplicate_history_relpath"]
    assert history_file.is_file()
    history_lines = [json.loads(line) for line in history_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert any("duplicate" in event["event_id"] and event["reason_codes"] for event in history_lines)
    # Existing accepted observations are still present, unchanged.
    assert len(checkpoint_observations(service, job_a["job_id"], "pri5-workshop:ep-duplicate-a")) == len(obs_a)

    # Across-source duplicates preserve independent attribution.
    job_b = enqueue(service, "pri5-bema", ["pri5-bema:ep-shared-0001"])
    complete_job(service, job_b["job_id"], behavior={"force_same_observation_text": True})
    obs_b = checkpoint_observations(service, job_b["job_id"], "pri5-bema:ep-shared-0001")
    assert obs_b[0]["source_id"] == "pri5-bema"
    across = pipeline.detect_duplicates(persist_history=True)
    across_groups = [group for group in across["groups"] if "across_source" in group["scopes"]]
    assert across_groups
    cross_group = across_groups[0]
    assert cross_group["different_speakers"] is True
    assert cross_group["independent_attribution_preserved"] is True
    assert "independent_speaker_attribution_preserved" in cross_group["reason_codes"]
    member_sources = {member["source_id"] for member in cross_group["members"]}
    assert {"pri5-workshop", "pri5-bema"} <= member_sources
    member_speakers = [member["speaker"]["display_name"] for member in cross_group["members"]]
    assert "Teacher One (synthetic)" in member_speakers
    assert "Teacher Two (synthetic)" in member_speakers
    # History is append-only/idempotent on rerun.
    event_count = len(across["history"])
    across_again = pipeline.detect_duplicates(persist_history=True)
    assert len(across_again["history"]) == event_count
    assert len(checkpoint_observations(service, job_a["job_id"], "pri5-workshop:ep-duplicate-a")) == len(obs_a)
    assert len(checkpoint_observations(service, job_b["job_id"], "pri5-bema:ep-shared-0001")) == len(obs_b)

# Pure duplicate detection: near duplicate across episodes and conflicting interpretations.
def sample(observation_id: str, source_id: str, episode_id: str, text: str, speaker: str, competing: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "observation_id": observation_id,
        "source_id": source_id,
        "episode_id": episode_id,
        "observation": text,
        "historical_cultural_context": "Synthetic historical context.",
        "speaker_argument": {"summary": "Synthetic speaker summary."},
        "speaker": {"person_id": f"{source_id}:person:host-one", "display_name": speaker, "role": "host", "attribution_status": "registry_match"},
        "primary_scripture_references": ["Exodus 3:1-6"],
        "related_scripture_references": [],
        "competing_interpretations": competing or [],
        "review_status": "draft",
        "source_grounding_status": "unverified",
        "provenance": {"transcript_sha256": "a" * 64},
    }

near_left = sample("pri5-workshop:obs:near-one", "pri5-workshop", "pri5-workshop:ep-explicit", "The speaker presents Exodus 3 as a primary passage for the divine council discussion.", "Teacher One (synthetic)")
near_right = sample("pri5-workshop:obs:near-two", "pri5-workshop", "pri5-workshop:ep-long", "The speaker presents Exodus 3 as a primary passage for the divine council debate.", "Teacher One (synthetic)")
near_report = detect_duplicates([near_left, near_right], near_threshold=0.7)
assert near_report["near_duplicates"]
assert near_report["near_duplicates"][0]["scope"] == "across_episode"
assert near_report["near_duplicates"][0]["action"] == "flag_duplicate_for_manual_review_no_auto_delete_or_merge"

conflict_left = sample(
    "pri5-workshop:obs:conflict-one",
    "pri5-workshop",
    "pri5-workshop:ep-conflict",
    "The speaker presents Exodus 3 as a primary passage for the divine council discussion.",
    "Teacher One (synthetic)",
    [{"position": "The passage describes a heavenly council."}],
)
conflict_right = sample(
    "pri5-workshop:obs:conflict-two",
    "pri5-workshop",
    "pri5-workshop:ep-conflict",
    "The speaker presents Exodus 3 as a primary passage for the divine council discussion.",
    "Teacher One (synthetic)",
    [{"position": "The passage describes a human assembly."}],
)
conflict_report = detect_duplicates([conflict_left, conflict_right])
assert conflict_report["conflicting_interpretation_overlaps"]
conflict_group = conflict_report["conflicting_interpretation_overlaps"][0]
assert conflict_group["conflicting_interpretations"] is True
assert conflict_group["auto_combined"] is False
assert conflict_group["auto_deleted"] is False
assert "conflicting_interpretations_not_auto_combined" in conflict_group["reason_codes"]
assert {member["observation_id"] for member in conflict_group["members"]} == {
    "pri5-workshop:obs:conflict-one",
    "pri5-workshop:obs:conflict-two",
}


def test_pri5_worker_integrity_dirty_tracked_detection_and_recovery_boundaries(tmp_path):
    # Modifications to an already-dirty tracked file are detected by workspace snapshots.
    repo = tmp_path / "isolation-repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "synthetic@example.invalid"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Synthetic Tester"], cwd=repo, check=True)
    tracked = repo / "tracked.txt"
    tracked.write_text("clean\n", encoding="utf-8")
    subprocess.run(["git", "add", "tracked.txt"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "synthetic initial"], cwd=repo, check=True)
    tracked.write_text("already dirty version one\n", encoding="utf-8")
    adapter = FreebuffInteractiveAdapter()
    snapshot = adapter._workspace_snapshot(repo)
    assert snapshot["available"] is True
    assert snapshot["entries"] == [" M tracked.txt"]
    assert "tracked.txt" in snapshot["dirty_tracked_sha256"]
    ok, details = adapter.verify_workspace_snapshot(snapshot, repo)
    assert ok is True and details["changed"] is False
    tracked.write_text("already dirty version two\n", encoding="utf-8")
    ok, details = adapter.verify_workspace_snapshot(snapshot, repo)
    assert ok is False
    assert details["changed"] is True
    assert details["added"] == []
    assert details["removed"] == []
    assert "tracked.txt" in details["changed_paths"]
    assert details["dirty_tracked_content_changed"] is True

    # Recovery preserves accepted partial checkpoint history across filesystem and SQLite boundaries.
    state_tmp = tmp_path / "recovery-root"
    state_dir, _registry = prepare_pri5_state(state_tmp)
    service, clock = make_service(state_tmp, state_dir)
    job = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-long"])
    job_id = job["job_id"]
    prompt1 = service.next_prompt(job_id)
    run_fake(service, prompt1)
    ingest1 = service.ingest_proposals(job_id)
    assert ingest1["accepted_count"] == 1
    checkpoint1 = ingest1["accepted"][0]
    payload_path = service.state_root / checkpoint1["checkpoint_relpath"]
    payload_bytes_before = payload_path.read_bytes()
    payload_hash_before = hashlib.sha256(payload_bytes_before).hexdigest()
    checkpoint_rows = service.queue.checkpoints_for_episode("pri5-workshop", "pri5-workshop:ep-long", "research-extraction")
    assert len(checkpoint_rows) == 1
    assert checkpoint_rows[0]["payload_sha256"] == canonical_sha256(json.loads(payload_bytes_before.decode("utf-8")))

    # Start an interrupted second session; leave a temp file at the filesystem boundary.
    prompt2 = service.next_prompt(job_id)
    assignment2 = load_assignment(prompt2)
    assert assignment2["assigned_episodes"][0]["assigned_chunk_indices"] == [2, 3]
    leftover = inbox_dir(service, job_id) / ".interrupted-proposal.json.tmp"
    leftover.write_text('{"partial": true}\n', encoding="utf-8")
    # Also leave a temp beside the accepted checkpoint directory; recovery must move it, not accept it.
    checkpoint_temp = payload_path.parent / "r9999.json.tmp"
    checkpoint_temp.write_text('{"partial": true}\n', encoding="utf-8")
    assert checkpoint_temp.is_file()

    # Expire lease and recover at both filesystem and SQLite transaction boundaries.
    clock.advance(hours=3)
    recovered = service.recover()
    assert recovered["recovered_job_count"] == 1
    assert not leftover.exists()
    assert not checkpoint_temp.exists()
    moved_temps = recovered.get("quarantined_temp_files") or []
    assert any(".interrupted-proposal.json.tmp" in item for item in moved_temps)
    assert any("r9999.json.tmp" in item for item in moved_temps)
    # Quarantine copies exist; partial temp was never accepted.
    quarantined_temps = list((service.state_root / "quarantine" / "temps").rglob("*.partial"))
    assert quarantined_temps
    # Accepted payload and revision history remain immutable and consistent.
    assert payload_path.read_bytes() == payload_bytes_before
    assert hashlib.sha256(payload_path.read_bytes()).hexdigest() == payload_hash_before
    rows_after = service.queue.checkpoints_for_episode("pri5-workshop", "pri5-workshop:ep-long", "research-extraction")
    assert len(rows_after) == 1
    assert rows_after[0]["revision"] == checkpoint_rows[0]["revision"]
    assert rows_after[0]["payload_sha256"] == checkpoint_rows[0]["payload_sha256"]
    episode = service.queue.get_episode(job_id, "pri5-workshop:ep-long")
    assert episode["status"] == "pending"
    assert episode["attempt_count"] == 1
    # Resume: only unprocessed chunks are assigned; complete episode and verify final coverage.
    prompt3 = service.next_prompt(job_id)
    entry3 = load_assignment(prompt3)["assigned_episodes"][0]
    assert entry3["assigned_chunk_indices"] == [2, 3]
    assert entry3["accepted_chunk_coverage"][0]["checkpoint_revision"] == 1
    for _ in range(10):
        if service.queue.get_job(job_id)["status"] == "completed":
            break
        prompt = prompt3 if _ == 0 else service.next_prompt(job_id)
        run_fake(service, prompt)
        ingest = service.ingest_proposals(job_id)
        assert ingest["accepted_count"] == 1
    assert service.queue.get_job(job_id)["status"] == "completed"
    coverage = pipeline_for(service).coverage_for_job(job_id)["episodes"][0]
    assert coverage["episode_completion_supported_by_coverage"] is True
    assert coverage["coverage_report"]["complete"] is True
    final_rows = service.queue.checkpoints_for_episode("pri5-workshop", "pri5-workshop:ep-long", "research-extraction")
    assert len(final_rows) >= 3
    assert payload_path.read_bytes() == payload_bytes_before
    # Every accepted payload hash matches its SQLite checkpoint row.
    for row in final_rows:
        file_payload = json.loads((service.state_root / row["payload_relpath"]).read_text(encoding="utf-8"))
        assert row["payload_sha256"] == canonical_sha256(file_payload)

    # Duplicate observation IDs in a proposal are rejected; history stays immutable.
    job_dup = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-conflict"])
    dup_prompt = service.next_prompt(job_dup["job_id"])
    dup_assignment = load_assignment(dup_prompt)
    dup_proposal = build_proposal_for_assignment(dup_assignment)
    dup_proposal["observations"].append(copy.deepcopy(dup_proposal["observations"][0]))
    finalize_proposal(dup_proposal)
    write_json(inbox_dir(service, job_dup["job_id"]) / "duplicate-observation-id.json", dup_proposal)
    dup_ingest = service.ingest_proposals(job_dup["job_id"])
    assert dup_ingest["accepted_count"] == 0
    assert dup_ingest["quarantined_count"] == 1
    dup_codes = {reason["code"] for reason in dup_ingest["quarantined"][0]["reasons"]}
    assert "PROPOSAL_DUPLICATE_OBSERVATION_ID" in dup_codes
    assert service.queue.get_job(job_dup["job_id"])["status"] == "running"


def test_pri5_proposal_validation_rejects_contract_violations_and_reference_errors(tmp_path):
    state_dir, _registry = prepare_pri5_state(tmp_path)
    service, _clock = make_service(tmp_path, state_dir)
    job = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-inferred"])
    prompt = service.next_prompt(job["job_id"])
    assignment = load_assignment(prompt)
    prompt_bytes = Path(prompt["prompt_path"]).read_bytes()
    entry = assignment["assigned_episodes"][0]
    source = find_source(fixture_registry(), "pri5-workshop")
    episode_row = service.queue.get_episode(job["job_id"], "pri5-workshop:ep-inferred")
    assert episode_row is not None
    episode = json.loads(episode_row["episode_json"])
    document = json.loads(Path(entry["normalized_document_path"]).read_text(encoding="utf-8"))
    import re

    transcript_words = re.findall(r"[A-Za-z0-9']+", document["normalized_text"].casefold())
    proposal = build_proposal_for_assignment(assignment)
    validation_assignment = {
        "job_id": assignment["job_id"],
        "source_id": assignment["source_id"],
        "episode_id": entry["episode_id"],
        "episode_ids": [item["episode_id"] for item in assignment["assigned_episodes"]],
        "input_fingerprint": entry["input_fingerprint"],
        "prompt_sha256": assignment["prompt_sha256"],
    }

    def errors_for(candidate: dict[str, Any]) -> list[dict[str, Any]]:
        finalize_proposal(candidate)
        return validate_proposal(
            candidate,
            registry=None,
            assignment=validation_assignment,
            prompt_bytes=prompt_bytes,
            proposal_bytes=json.dumps(candidate, ensure_ascii=False, sort_keys=True).encode("utf-8"),
            source=source,
            episode=episode,
            transcript_words=transcript_words,
            page_count=document.get("page_count"),
            base_dir=ROOT,
        )

    assert errors_for(copy.deepcopy(proposal)) == []
    missing_prompt = copy.deepcopy(proposal)
    missing_prompt.pop("prompt_sha256")
    assert "FINGERPRINT_INVALID" in {error["code"] for error in errors_for(missing_prompt)}
    missing_fp = copy.deepcopy(proposal)
    missing_fp.pop("input_fingerprint")
    assert "FINGERPRINT_INVALID" in {error["code"] for error in errors_for(missing_fp)}
    missing_session = copy.deepcopy(proposal)
    missing_session.pop("session")
    assert "PROPOSAL_SESSION_INVALID" in {error["code"] for error in errors_for(missing_session)}
    wrong_episode = copy.deepcopy(proposal)
    wrong_episode["episode_id"] = "pri5-workshop:ep-explicit"
    assert "PROPOSAL_EPISODE_OUT_OF_SCOPE" in {error["code"] for error in errors_for(wrong_episode)}
    duplicate_obs = copy.deepcopy(proposal)
    duplicate_obs["observations"].append(copy.deepcopy(duplicate_obs["observations"][0]))
    assert "PROPOSAL_DUPLICATE_OBSERVATION_ID" in {error["code"] for error in errors_for(duplicate_obs)}
    missing_locator = copy.deepcopy(proposal)
    missing_locator["observations"][0]["speaker_argument"]["source_locators"] = []
    assert "LOCATOR_MISSING" in {error["code"] for error in errors_for(missing_locator)}
    unnormalized = copy.deepcopy(proposal)
    unnormalized["observations"][0]["scripture_relationships"][0]["reference"] = "Notabook 3:1-2"
    unnormalized["observations"][0]["related_scripture_references"] = ["Notabook 3:1-2"]
    assert "SCRIPTURE_REFERENCE_UNNORMALIZED" in {error["code"] for error in errors_for(unnormalized)}

    valid_observation = copy.deepcopy(proposal["observations"][0])
    bad_book = copy.deepcopy(valid_observation)
    bad_book["scripture_relationships"][0]["reference"] = "Notabook 1:1"
    bad_book["related_scripture_references"] = ["Notabook 1:1"]
    bad_book_errors = validate_observation(bad_book, source=source, episode=episode, base_dir=ROOT)
    assert "SCRIPTURE_REFERENCE_UNNORMALIZED" in {error["code"] for error in bad_book_errors}
    wrong_basis = copy.deepcopy(valid_observation)
    wrong_basis["primary_scripture_references"] = ["Exodus 3"]
    wrong_basis["related_scripture_references"] = []
    wrong_basis["scripture_relationships"] = [{
        "reference": "Exodus 3",
        "role": "primary",
        "relationship_type": "primary_passage",
        "relationship_basis": "inferred",
        "basis_note": "Wrong basis for primary passage.",
    }]
    wrong_basis_errors = validate_observation(wrong_basis, source=source, episode=episode, base_dir=ROOT)
    assert "RELATIONSHIP_BASIS_MISMATCH" in {error["code"] for error in wrong_basis_errors}
    both_primary_related = copy.deepcopy(valid_observation)
    both_primary_related["primary_scripture_references"] = ["Isaiah 6"]
    both_primary_related["related_scripture_references"] = ["Isaiah 6"]
    both_errors = validate_observation(both_primary_related, source=source, episode=episode, base_dir=ROOT)
    assert any(error["code"] in {
        "SCRIPTURE_ROLE_CONFLICT",
        "RELATIONSHIP_REFERENCE_DUPLICATE",
        "SCRIPTURE_REFERENCE_DUPLICATE",
    } for error in both_errors)


def test_pri5_grounding_and_reports_are_deterministic_with_no_state_change(tmp_path):
    state_dir, _registry = prepare_pri5_state(tmp_path)
    service, clock = make_service(tmp_path, state_dir)
    job = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-inferred"])
    complete_job(service, job["job_id"])
    observations = checkpoint_observations(service, job["job_id"], "pri5-workshop:ep-inferred")
    source = find_source(fixture_registry(), "pri5-workshop")
    episode_row = service.queue.get_episode(job["job_id"], "pri5-workshop:ep-inferred")
    assert episode_row is not None
    episode = json.loads(episode_row["episode_json"])
    document = current_document(service, job["job_id"], "pri5-workshop:ep-inferred")
    first_grounding = verify_observation_grounding(observations[0], document=document, source=source, episode=episode)
    second_grounding = verify_observation_grounding(observations[0], document=document, source=source, episode=episode)
    assert first_grounding == second_grounding
    assert first_grounding["automated_grounding_status"] in {"confirmed", "clarification_required", "insufficient"}
    pipeline = pipeline_for(service)
    first_report = pipeline.validate_job(job["job_id"], persist_duplicate_history=False)
    before = {
        path.relative_to(service.state_root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(service.state_root.rglob("*"))
        if path.is_file() and "sqlite" not in path.name
    }
    second_report = pipeline.validate_job(job["job_id"], persist_duplicate_history=False)
    after = {
        path.relative_to(service.state_root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(service.state_root.rglob("*"))
        if path.is_file() and "sqlite" not in path.name
    }
    assert before == after
    assert first_report["validation_report_sha256"] == second_report["validation_report_sha256"]
    assert first_report["validation_status"] == second_report["validation_status"]
    assert (service.state_root / first_report["validation_report_relpath"]).is_file()


def test_pri5_duplicate_same_id_different_content_and_history_reason():
    left = {
        "observation_id": "pri5-workshop:obs:same-id",
        "source_id": "pri5-workshop",
        "episode_id": "pri5-workshop:ep-conflict",
        "observation": "First synthetic claim about a divine council reading.",
        "historical_cultural_context": "Synthetic context.",
        "speaker_argument": {"summary": "First summary."},
        "speaker": {"person_id": "pri5-workshop:person:host-one", "display_name": "Teacher One (synthetic)", "role": "host", "attribution_status": "registry_match"},
        "primary_scripture_references": ["Exodus 3:1-6"],
        "related_scripture_references": [],
        "competing_interpretations": [],
        "provenance": {"transcript_sha256": "a" * 64},
    }
    right = copy.deepcopy(left)
    right["observation"] = "A completely different synthetic claim about a human assembly reading."
    right["speaker_argument"]["summary"] = "A completely different summary."
    report = detect_duplicates([left, right])
    assert report["exact_id_duplicates"]
    group = report["exact_id_duplicates"][0]
    assert "exact_observation_id_duplicate" in group["reason_codes"]
    assert "DUPLICATE_OBSERVATION_ID" in group["reason_codes"]
    assert group["auto_deleted"] is False
    assert group["auto_combined"] is False
    assert report["new_history_events"]
    assert "DUPLICATE_OBSERVATION_ID" in report["new_history_events"][0]["reason_codes"]
    assert report["new_history_events"][0]["auto_deletion_performed"] is False


def test_cli_pri5_coverage_validation_and_duplicates_commands(tmp_path, capsys):
    from tools import podcast_research as cli

    state_dir, _registry = prepare_pri5_state(tmp_path)
    service, _clock = make_service(tmp_path, state_dir)
    job = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-inferred"])
    complete_job(service, job["job_id"])
    common = ["--state-dir", str(state_dir), "--json"]

    code = cli.main(["queue", "coverage", "--job", job["job_id"], *common])
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["episodes"][0]["episode_completion_supported_by_coverage"] is True
    assert payload["episodes"][0]["coverage_report"]["complete"] is True

    code = cli.main(["queue", "validate", "--job", job["job_id"], "--no-duplicate-history", *common])
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["validation_status"] in {"automated_checks_passed_not_human_reviewed", "flagged_for_editorial_review"}
    assert payload["reviewed"] is False
    assert payload["publication_eligibility_granted"] is False

    code = cli.main(["queue", "duplicates", "--job", job["job_id"], "--no-history", *common])
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["observation_count"] == 1
    assert payload["history"] == []
