"""PRI6 tests for editorial review, rights, eligibility, and publication artifacts.

All tests use synthetic fixture material under temporary state directories. No
real podcast transcript, network service, external model, CKL research, or
production state is used. Publication output is written only to temporary
directories or isolated local state.
"""

from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from typing import Any

import pytest

from framework.research.podcasts import (
    BACKEND_VERSION,
    PRI5_TEMPLATE_ID,
    FakeWorkerAdapter,
    PodcastQueueService,
    ResearchBackend,
    ReviewError,
    RightsError,
    canonical_sha256,
    episode_fingerprint,
    evaluate_observation_eligibility,
    observation_content_sha256,
    observation_provenance_sha256,
)
from framework.research.podcasts import errors as E
from framework.research.podcasts import publication as publication_module
from framework.research.podcasts.fetching import FixtureTransport, SafeFetcher
from framework.research.podcasts.pipeline import (
    run_acquisition,
    run_discovery,
    run_normalization,
    run_verification,
)
from framework.research.podcasts.publication import PublicationError
from framework.research.podcasts.storage import StateStore
from framework.research.podcasts.transcript import normalize_transcript
from framework.research.podcasts.validators import (
    find_episode_in_source,
    find_source,
    load_source_episodes,
    validate_episode,
    validate_public_artifact,
)

ROOT = Path(__file__).resolve().parents[1]
PRI3_FIXTURES = ROOT / "tests/fixtures/podcast_research/pri3"
PRI5_FIXTURES = ROOT / "tests/fixtures/podcast_research/pri5"
PRI6_FIXTURES = ROOT / "tests/fixtures/podcast_research/pri6"
PRI6_REGISTRY = PRI6_FIXTURES / "registry.json"
PRI5_TRANSCRIPTS = PRI5_FIXTURES / "transcripts"
CLI = ROOT / "tools/podcast_research.py"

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
    return json.loads(PRI6_REGISTRY.read_text(encoding="utf-8"))


def prepare_pri6_state(tmp_path: Path) -> tuple[Path, dict[str, Any]]:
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


def make_queue_service(
    state_dir: Path,
    *,
    clock: Clock | None = None,
) -> tuple[PodcastQueueService, Clock]:
    active_clock = clock or Clock()
    service = PodcastQueueService(
        root=ROOT,
        state_dir=state_dir,
        registry_path=PRI6_REGISTRY,
        clock=active_clock,
    )
    return service, active_clock


def enqueue(
    service: PodcastQueueService,
    source_id: str,
    episode_ids: list[str],
    *,
    batch_size: int = 1,
) -> dict[str, Any]:
    return service.enqueue_job(
        source_id=source_id,
        episode_ids=episode_ids,
        registry_path=PRI6_REGISTRY,
        adapter="fake",
        template_id=PRI5_TEMPLATE_ID,
        batch_size=batch_size,
        max_attempts=5,
    )


def load_assignment(prompt_result: dict[str, Any]) -> dict[str, Any]:
    return json.loads(Path(prompt_result["assignment_path"]).read_text(encoding="utf-8"))


def complete_job(
    service: PodcastQueueService,
    job_id: str,
    *,
    behavior: dict[str, Any] | None = None,
    max_sessions: int = 16,
) -> None:
    for _ in range(max_sessions):
        job = service.queue.get_job(job_id)
        assert job is not None
        if job["status"] == "completed":
            return
        prompt = service.next_prompt(job_id)
        assignment = load_assignment(prompt)
        FakeWorkerAdapter(behavior=behavior or {}).run_session(
            assignment,
            state_root=service.state_root,
        )
        service.ingest_proposals(job_id)
    final = service.queue.get_job(job_id)
    raise AssertionError(f"Job did not complete: {final['status'] if final else None}")


def backend_for(tmp_path: Path, state_dir: Path, clock: Clock | None = None) -> ResearchBackend:
    return ResearchBackend(
        root=ROOT,
        state_dir=state_dir,
        registry_path=PRI6_REGISTRY,
        clock=clock or Clock(),
    )


def run_job(
    tmp_path: Path,
    *,
    source_id: str = "pri5-workshop",
    episode_id: str = "pri5-workshop:ep-explicit",
    behavior: dict[str, Any] | None = None,
    clock: Clock | None = None,
) -> tuple[Path, ResearchBackend, PodcastQueueService]:
    state_dir, _ = prepare_pri6_state(tmp_path)
    service, active_clock = make_queue_service(state_dir, clock=clock)
    queued = enqueue(service, source_id, [episode_id])
    complete_job(service, queued["job_id"], behavior=behavior)
    backend = backend_for(tmp_path, state_dir, active_clock)
    return state_dir, backend, service


def record_granted_rights(
    backend: ResearchBackend,
    source_id: str = "pri5-workshop",
    *,
    episode_id: str | None = None,
    with_publication: bool = True,
) -> dict[str, Any]:
    decisions: dict[str, Any] = {}
    kwargs: dict[str, Any] = {}
    if episode_id:
        kwargs = {"target_type": "episode", "target_id": episode_id, "episode_id": episode_id}
    decisions["acquisition"] = backend.record_rights_decision(
        source_id=source_id,
        dimension="acquisition",
        status="granted",
        scope="Acquire the synthetic fixture transcript for local research.",
        reviewer_id="rights-editor",
        evidence_ref="evidence-acq-001",
        decided_at="2026-03-01",
        notes="Synthetic fixture authorization for PRI6 tests.",
        **kwargs,
    )
    decisions["processing"] = backend.record_rights_decision(
        source_id=source_id,
        dimension="processing",
        status="granted",
        scope="Process, analyze, and quote short excerpts for research.",
        reviewer_id="rights-editor",
        evidence_ref="evidence-proc-001",
        decided_at="2026-03-01",
        notes="Synthetic fixture authorization for PRI6 tests.",
        **kwargs,
    )
    decisions["quotation"] = backend.record_rights_decision(
        source_id=source_id,
        dimension="quotation",
        status="not_applicable",
        scope="Publication observations contain no verbatim transcript excerpts.",
        reviewer_id="rights-editor",
        evidence_ref="evidence-quote-001",
        decided_at="2026-03-01",
        notes="No quotation is requested; research observations are paraphrases.",
        **kwargs,
    )
    if with_publication:
        decisions["publication"] = backend.record_rights_decision(
            source_id=source_id,
            dimension="publication",
            status="granted",
            scope="Publish approved research observations in the community_beta channel.",
            reviewer_id="rights-editor",
            evidence_ref="evidence-pub-001",
            decided_at="2026-03-01",
            notes="Synthetic fixture publication authorization for PRI6 tests.",
            attribution_requirements="Include the official episode link and source attribution.",
            **kwargs,
        )
    return decisions


def approve(
    backend: ResearchBackend,
    observation_id: str,
    *,
    reviewer: str = "editor-alice",
    notes: str = "Approved after checking the synthetic fixture evidence.",
    grounding_disposition: str | None = "confirmed",
    duplicate_disposition: str | None = None,
    conflict_disposition: str | None = None,
) -> dict[str, Any]:
    return backend.record_decision(
        observation_id,
        decision="approved",
        reviewer_id=reviewer,
        notes=notes,
        grounding_disposition=grounding_disposition,
        duplicate_disposition=duplicate_disposition,
        conflict_disposition=conflict_disposition,
    )


def first_observation_id(backend: ResearchBackend, source_id: str = "pri5-workshop") -> str:
    queue = backend.review_queue(source_id=source_id)
    assert queue["items"], "expected at least one synchronized observation"
    return queue["items"][0]["observation_id"]


def cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )


def test_pri6_full_workflow_review_rights_eligibility_and_deterministic_publication(tmp_path):
    state_dir, backend, _service = run_job(tmp_path)
    assert BACKEND_VERSION == "pri6-backend/1.0"
    synced = backend.sync_observations()
    assert synced["revisions_created"] >= 1
    observation_id = first_observation_id(backend)

    inspection = backend.inspect_observation(observation_id)
    assert inspection["review_state"] == "pending"
    assert inspection["current_decision"] is None
    assert len(inspection["revisions"]) == 1
    assert inspection["reviewer_identity_present"] is False

    # Approval alone is not enough: rights are unknown before explicit decisions.
    approve(backend, observation_id)
    pre_rights = backend.check_eligibility(observation_id, channel="community_beta")
    assert pre_rights["eligible"] is False
    assert E.ELIGIBILITY_RIGHTS_PUBLICATION_UNKNOWN in pre_rights["reason_codes"]

    rights = record_granted_rights(backend)
    assert set(rights) == {"acquisition", "processing", "quotation", "publication"}
    summary = backend.rights_summary("pri5-workshop")
    assert summary["recorded_decision_count"] >= 4
    assert summary["only_granted_permits_action"] is True
    assert summary["current"]["publication"]["status"] == "granted"
    assert summary["current"]["quotation"]["status"] == "not_applicable"

    eligibility = backend.check_eligibility(observation_id, channel="community_beta")
    assert eligibility["eligible"] is True
    assert eligibility["reason_codes"] == []
    assert eligibility["human_editorial_approval_required"] is True
    assert eligibility["automated_signals_only_establish_truth"] is False
    approval_check = next(check for check in eligibility["checks"] if check["name"] == "editorial_approval")
    assert approval_check["passed"] is True

    preview = backend.preview_publication("pri5-workshop", channel="community_beta")
    assert preview["dry_run"] is True
    assert preview["written"] is False
    assert preview["blocked"] is False
    assert preview["included_count"] == 1
    assert preview["eligible_observation_ids"] == [observation_id]
    assert preview["artifact"]["observations"][0]["observation_id"] == observation_id
    assert preview["artifact"]["observations"][0]["ai_assisted"] is True
    assert "AI-assisted" in preview["artifact"]["observations"][0]["review_label"]
    assert "Include the official episode link" in preview["artifact"]["observations"][0]["rights_statement"]
    default_output = state_dir / "publication" / "pri5-workshop"
    assert not default_output.exists(), "preview must not write publication files"

    output_dir = tmp_path / "published" / "pri5-workshop"
    generated = backend.generate_publication(
        "pri5-workshop",
        output_dir=output_dir,
        channel="community_beta",
    )
    assert generated["written"] is True
    assert generated["identical_rebuild"] is False
    artifact_path = output_dir / "pri5-workshop.public.json"
    manifest_path = output_dir / "pri5-workshop.manifest.json"
    artifact_bytes = artifact_path.read_bytes()
    manifest_bytes = manifest_path.read_bytes()
    assert hashlib.sha256(artifact_bytes).hexdigest() == generated["artifact_sha256"]
    assert hashlib.sha256(manifest_bytes).hexdigest() == generated["manifest_sha256"]

    artifact = json.loads(artifact_bytes.decode("utf-8"))
    manifest = json.loads(manifest_bytes.decode("utf-8"))
    assert artifact["source"]["source_id"] == "pri5-workshop"
    assert artifact["source"]["attribution"]
    assert artifact["source"]["rights_statement"]
    assert manifest["included_observations"][0]["observation_id"] == observation_id
    assert manifest["checksums"]["artifact_sha256"] == generated["artifact_sha256"]
    assert manifest["observation_count"] == 1
    assert manifest["blocked_observation_count"] == 0
    assert artifact["observations"][0]["publication_status"] == "community_beta"
    assert artifact["observations"][0]["provenance"]["publication_builder_version"]
    assert artifact["observations"][0]["provenance"]["observation_content_sha256"]
    assert artifact["observations"][0]["research_subjects"]
    assert artifact["observations"][0]["scripture_relationships"]

    effective_source = backend.rights.source_with_effective_rights("pri5-workshop")
    assert validate_public_artifact(artifact, source=effective_source) == []
    text = artifact_bytes.decode("utf-8")
    assert "normalized_text" not in text
    assert "\"notes\"" not in text
    assert "private_notes" not in text
    assert "transcript_body" not in text
    assert str(tmp_path) not in text
    assert str(ROOT) not in text
    assert "review_notes" not in text
    assert "Approved after checking the synthetic fixture evidence" not in text
    assert "credentials" not in text.lower()

    # Repeated generation is byte-identical and does not rewrite files.
    artifact_mtime = artifact_path.stat().st_mtime_ns
    manifest_mtime = manifest_path.stat().st_mtime_ns
    regenerated = backend.generate_publication(
        "pri5-workshop",
        output_dir=output_dir,
        channel="community_beta",
    )
    assert regenerated["identical_rebuild"] is True
    assert regenerated["written"] is False
    assert artifact_path.read_bytes() == artifact_bytes
    assert manifest_path.read_bytes() == manifest_bytes
    assert artifact_path.stat().st_mtime_ns == artifact_mtime
    assert manifest_path.stat().st_mtime_ns == manifest_mtime

    verified = backend.verify_publication(
        "pri5-workshop",
        output_dir=output_dir,
        channel="community_beta",
    )
    assert verified["verified"] is True
    assert verified["errors"] == []
    assert verified["reason_codes"] == []
    assert verified["artifact_sha256"] == generated["artifact_sha256"]


def test_pri6_revisions_edits_stale_approval_human_only_and_batch_checks(tmp_path):
    state_dir, _ = prepare_pri6_state(tmp_path)
    service, clock = make_queue_service(state_dir)
    explicit_job = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-explicit"])
    complete_job(service, explicit_job["job_id"])
    page_job = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-page"])
    complete_job(service, page_job["job_id"])
    unanchored_job = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-unanchored"])
    complete_job(
        service,
        unanchored_job["job_id"],
        behavior={"unanchored_mode": "general_research"},
    )
    ambiguous_job = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-ambiguous"])
    complete_job(
        service,
        ambiguous_job["job_id"],
        behavior={"ambiguous_speaker": True},
    )
    backend = backend_for(tmp_path, state_dir, clock)
    backend.sync_observations()

    queue = backend.review_queue(source_id="pri5-workshop")
    by_episode: dict[str, list[str]] = {}
    for entry in queue["items"]:
        by_episode.setdefault(entry["episode_id"], []).append(entry["observation_id"])
    explicit_id = by_episode["pri5-workshop:ep-explicit"][0]
    page_id = by_episode["pri5-workshop:ep-page"][0]
    unanchored_id = by_episode["pri5-workshop:ep-unanchored"][0]
    ambiguous_id = by_episode["pri5-workshop:ep-ambiguous"][0]

    # AI workers can never grant editorial approval or edit/approve as AI.
    for bad_reviewer, bad_kind in (("ai-worker", "human"), ("editor-bot", "ai")):
        with pytest.raises(ReviewError) as exc:
            backend.record_decision(
                explicit_id,
                decision="approved",
                reviewer_id=bad_reviewer,
                actor_kind=bad_kind,
                grounding_disposition="confirmed",
            )
        assert exc.value.code == E.REVIEW_HUMAN_REVIEWER_REQUIRED
    with pytest.raises(ReviewError) as exc:
        backend.edit_observation(
            explicit_id,
            {"observation": "Unauthorized automated edit."},
            reviewer_id="editor-alice",
            reason="automated",
            actor_kind="ai",
        )
    assert exc.value.code == E.REVIEW_HUMAN_REVIEWER_REQUIRED
    with pytest.raises(ReviewError) as exc:
        backend.batch_approve([explicit_id], reviewer_id="ai-worker", grounding_disposition="confirmed")
    assert exc.value.code == E.REVIEW_HUMAN_REVIEWER_REQUIRED

    # Approval binds revision, provenance, and content hash.
    approved = approve(backend, explicit_id)
    assert approved["review_state"] == "approved"
    assert approved["approval_binding_valid"] is True
    original_revision = approved["revision"]
    original_content = approved["content_sha256"]
    original_provenance = approved["provenance_sha256"]

    clock.advance(minutes=10)
    edited = backend.edit_observation(
        explicit_id,
        {"observation": "Synthetic fixture reviewed paraphrase: the speaker cites Exodus 20:13 in context."},
        reviewer_id="editor-alice",
        reason="Clarify observation wording during editorial review.",
        notes="No change to provenance or source grounding.",
    )
    assert edited["changed"] is True
    assert edited["revision"] == original_revision + 1
    assert edited["approval_invalidated"] is True
    assert "observation" in edited["changed_fields"]

    stale = backend.inspect_observation(explicit_id)
    assert stale["approval_binding_valid"] is False
    assert stale["review_state"] == "stale_approval"
    assert len(stale["revisions"]) == 2
    # Revision 1 remains immutable.
    first_revision = backend.inspect_observation(explicit_id, revision=original_revision)
    assert stale["revisions"][0]["revision"] == original_revision
    assert stale["revisions"][0]["content_sha256"] == original_content
    assert first_revision["observation"]["observation"] != stale["observation"]["observation"]
    assert stale["revisions"][0]["provenance_sha256"] == original_provenance
    assert stale["current_decision"]["revision"] == original_revision

    comparison = backend.compare_revisions(explicit_id, original_revision, original_revision + 1)
    assert comparison["material_changed"] is True
    assert comparison["from_provenance_sha256"] == comparison["to_provenance_sha256"]
    assert comparison["approval_invalidated"] is True
    assert "observation" in comparison["changed_fields"]
    assert comparison["from_content_sha256"] == original_content
    assert comparison["to_content_sha256"] == stale["content_sha256"]

    stale_eligibility = backend.check_eligibility(explicit_id, channel="community_beta")
    assert stale_eligibility["eligible"] is False
    assert E.ELIGIBILITY_APPROVAL_STALE_REVISION in stale_eligibility["reason_codes"]
    assert E.ELIGIBILITY_APPROVAL_STALE_CONTENT in stale_eligibility["reason_codes"]

    # Protected fields cannot be edited.
    with pytest.raises(ReviewError) as exc:
        backend.edit_observation(
            explicit_id,
            {"review_status": "reviewed"},
            reviewer_id="editor-alice",
            reason="attempt protected edit",
        )
    assert exc.value.code == E.REVIEW_EDIT_PROTECTED_FIELD

    # Explicit batch approval checks each selected observation individually.
    record_granted_rights(backend)
    batch = backend.batch_approve(
        [page_id, unanchored_id, ambiguous_id],
        reviewer_id="editor-alice",
        notes="Explicit batch approval with individual eligibility checks.",
        grounding_disposition="confirmed",
        duplicate_disposition="retained_distinct",
        conflict_disposition="retained_separate",
    )
    assert batch["selected_count"] == 3
    assert batch["approved_count"] == 1
    assert batch["blocked_count"] == 2
    assert batch["approved_observation_ids"] == [page_id]
    assert set(batch["blocked_observation_ids"]) == {unanchored_id, ambiguous_id}
    results = {item["observation_id"]: item for item in batch["results"]}
    assert results[page_id]["status"] == "approved"
    assert results[unanchored_id]["status"] == "blocked"
    assert E.ELIGIBILITY_UNANCHORED_RECORD_WITHHELD in results[unanchored_id]["reason_codes"]
    assert results[ambiguous_id]["status"] == "blocked"
    assert E.ELIGIBILITY_SPEAKER_UNCONFIRMED in results[ambiguous_id]["reason_codes"]
    assert backend.inspect_observation(page_id)["review_state"] == "approved"
    assert backend.inspect_observation(unanchored_id)["review_state"] == "pending"
    assert backend.inspect_observation(ambiguous_id)["review_state"] == "pending"
    unpublished_preview = backend.preview_publication("pri5-workshop", channel="community_beta")
    assert unpublished_preview["included_count"] == 1
    assert unpublished_preview["eligible_observation_ids"] == [page_id]
    assert unpublished_preview["blocked_count"] >= 3
    assert explicit_id in {item["observation_id"] for item in unpublished_preview["blocked_observations"]}
    assert unanchored_id in {item["observation_id"] for item in unpublished_preview["blocked_observations"]}
    assert ambiguous_id in {item["observation_id"] for item in unpublished_preview["blocked_observations"]}

    # Reapproval is required after the content edit.
    renewed = approve(
        backend,
        explicit_id,
        duplicate_disposition="retained_distinct",
        conflict_disposition="retained_separate",
    )
    assert renewed["revision"] == original_revision + 1
    fresh = backend.inspect_observation(explicit_id)
    assert fresh["approval_binding_valid"] is True
    assert fresh["review_state"] == "approved"
    fresh_eligibility = backend.check_eligibility(explicit_id, channel="community_beta")
    assert fresh_eligibility["eligible"] is True

    # Append-only store rejects SQL update/delete attempts.
    connection = sqlite3.connect(backend.store.db_path)
    try:
        for table, column in (
            ("observation_revisions", "revision"),
            ("review_decisions", "decision"),
            ("review_audit", "action"),
        ):
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(f"UPDATE {table} SET {column} = {column}")
            connection.rollback()
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(f"DELETE FROM {table}")
            connection.rollback()
    finally:
        connection.close()

    # Pending queue excludes approved observations and filtering works.
    pending = backend.pending_review_queue(source_id="pri5-workshop")
    pending_ids = {entry["observation_id"] for entry in pending["items"]}
    assert explicit_id not in pending_ids
    assert page_id not in pending_ids
    assert unanchored_id in pending_ids
    assert ambiguous_id in pending_ids
    explicit_entry = next(item for item in queue["items"] if item["observation_id"] == explicit_id)
    reference = (explicit_entry["primary_scripture_references"] or explicit_entry["related_scripture_references"])[0]
    scripture_filtered = backend.review_queue(
        source_id="pri5-workshop",
        scripture_reference=reference,
    )
    assert any(entry["observation_id"] == explicit_id for entry in scripture_filtered["items"])
    subject = explicit_entry["research_subjects"][0]
    subject_filtered = backend.review_queue(source_id="pri5-workshop", research_subject=subject)
    assert any(entry["observation_id"] == explicit_id for entry in subject_filtered["items"])
    episode_filtered = backend.review_queue(
        source_id="pri5-workshop",
        episode_id="pri5-workshop:ep-explicit",
    )
    assert [entry["observation_id"] for entry in episode_filtered["items"]] == [explicit_id]
    verification_filtered = backend.review_queue(
        source_id="pri5-workshop",
        verification_status="confirmed",
    )
    assert verification_filtered["count"] >= 1
    assert all(entry["automated_grounding_status"] == "confirmed" for entry in verification_filtered["items"])

    quality = backend.quality_report(source_id="pri5-workshop")
    assert quality["observation_count"] >= 4
    assert quality["review_state_counts"].get("approved", 0) >= 2
    assert quality["review_state_counts"].get("pending", 0) >= 2
    audit = backend.audit_export(observation_id=explicit_id)
    actions = [event["action"] for event in audit["audit_events"]]
    assert "observation_revision_recorded" in actions
    assert "review_decision_recorded" in actions
    assert "observation_edited" in actions
    assert all(event["timestamp"] for event in audit["audit_events"])


def test_pri6_rights_independence_revocation_and_history_preservation(tmp_path):
    _state_dir, backend, service = run_job(tmp_path)
    backend.sync_observations()
    observation_id = first_observation_id(backend)
    approve(backend, observation_id)

    # Initial fixture rights: acquisition/processing granted, quotation denied,
    # publication unknown. Approval alone must remain blocked.
    blocked = backend.check_eligibility(observation_id, channel="community_beta")
    assert blocked["eligible"] is False
    assert E.ELIGIBILITY_RIGHTS_PUBLICATION_UNKNOWN in blocked["reason_codes"]

    # Rights validation errors.
    with pytest.raises(RightsError) as exc:
        backend.record_rights_decision(
            source_id="pri5-workshop",
            dimension="publication",
            status="granted",
            scope="Publish source observations.",
            reviewer_id="rights-editor",
            decided_at="2026-03-01",
        )
    assert exc.value.code == E.RIGHTS_DECISION_INVALID
    assert any(error.get("code") == E.RIGHTS_EVIDENCE_REQUIRED for error in exc.value.details.get("errors", []))
    with pytest.raises(RightsError) as exc:
        backend.record_rights_decision(
            source_id="pri5-workshop",
            dimension="unknown_dimension",
            status="granted",
            scope="Publish source observations.",
            reviewer_id="rights-editor",
            evidence_ref="evidence-001",
            decided_at="2026-03-01",
        )
    assert exc.value.code == E.RIGHTS_DIMENSION_INVALID
    with pytest.raises(RightsError) as exc:
        backend.record_rights_decision(
            source_id="pri5-workshop",
            dimension="publication",
            status="maybe",
            scope="Publish source observations.",
            reviewer_id="rights-editor",
            evidence_ref="evidence-001",
            decided_at="2026-03-01",
        )
    assert exc.value.code == E.RIGHTS_STATUS_INVALID
    with pytest.raises(RightsError) as exc:
        backend.record_rights_decision(
            source_id="pri5-workshop",
            dimension="quotation",
            status="not_applicable",
            scope="No quotation requested.",
            reviewer_id="rights-editor",
            evidence_ref="evidence-002",
            decided_at="2026-03-01",
        )
    assert exc.value.code == E.RIGHTS_REASON_REQUIRED
    with pytest.raises(ReviewError) as exc:
        backend.record_rights_decision(
            source_id="pri5-workshop",
            dimension="publication",
            status="granted",
            scope="Publish source observations.",
            reviewer_id="ai-worker",
            evidence_ref="evidence-001",
            decided_at="2026-03-01",
        )
    assert exc.value.code == E.REVIEW_HUMAN_REVIEWER_REQUIRED
    with pytest.raises(RightsError) as exc:
        backend.record_rights_decision(
            source_id="pri5-workshop",
            episode_id="pri5-workshop:ep-missing",
            dimension="publication",
            status="granted",
            scope="Publish episode observations.",
            reviewer_id="rights-editor",
            evidence_ref="evidence-001",
            decided_at="2026-03-01",
        )
    assert exc.value.code == E.RIGHTS_SCOPE_TARGET_UNKNOWN

    # Grant processing/quotation independently; publication stays unknown and
    # quotation not_applicable does not block a paraphrase-only observation.
    record_granted_rights(backend, with_publication=False)
    eligibility = backend.check_eligibility(observation_id, channel="community_beta")
    assert eligibility["eligible"] is False
    assert E.ELIGIBILITY_RIGHTS_PUBLICATION_UNKNOWN in eligibility["reason_codes"]
    assert eligibility["rights_status"]["processing"] == "granted"
    assert eligibility["rights_status"]["quotation"] == "not_applicable"
    assert eligibility["rights_status"]["publication"] == "unknown"
    current = backend.rights_summary("pri5-workshop")["current"]
    assert current["quotation"]["status"] == "not_applicable"
    assert current["publication"]["status"] == "unknown"

    # Episode-scoped override takes precedence only for that episode.
    episode_override = backend.record_rights_decision(
        source_id="pri5-workshop",
        episode_id="pri5-workshop:ep-explicit",
        dimension="publication",
        status="denied",
        scope="Do not publish this episode outside draft review.",
        reviewer_id="rights-editor",
        evidence_ref="evidence-episode-denied",
        decided_at="2026-03-02",
        notes="Synthetic episode pause for test.",
    )
    assert episode_override["target_type"] == "episode"
    episode_rights = backend.rights_summary(
        "pri5-workshop",
        episode_id="pri5-workshop:ep-explicit",
    )
    assert episode_rights["current"]["publication"]["status"] == "denied"
    assert episode_rights["current"]["acquisition"]["status"] == "granted"
    blocked = backend.check_eligibility(observation_id, channel="community_beta")
    assert blocked["eligible"] is False
    assert E.ELIGIBILITY_RIGHTS_PUBLICATION_DENIED in blocked["reason_codes"]

    # A source-level grant does not override an episode-level denial: record one
    # then verify episode still denied.
    source_grant = backend.record_rights_decision(
        source_id="pri5-workshop",
        dimension="publication",
        status="granted",
        scope="Publish approved source research observations in community_beta.",
        reviewer_id="rights-editor",
        evidence_ref="evidence-source-grant",
        decided_at="2026-03-03",
        notes="Source-level publication authorization.",
        attribution_requirements="Attribute source and episode link.",
    )
    assert source_grant["target_type"] == "source"
    assert backend.rights_summary("pri5-workshop")["current"]["publication"]["status"] == "granted"
    assert backend.rights_summary(
        "pri5-workshop",
        episode_id="pri5-workshop:ep-explicit",
    )["current"]["publication"]["status"] == "denied"
    # Separate episode rights decision lifts the episode override.
    backend.record_rights_decision(
        source_id="pri5-workshop",
        episode_id="pri5-workshop:ep-explicit",
        dimension="publication",
        status="granted",
        scope="Publish this episode's approved research observations.",
        reviewer_id="rights-editor",
        evidence_ref="evidence-episode-grant",
        decided_at="2026-03-04",
        notes="Episode-specific authorization restored after review.",
    )
    assert backend.check_eligibility(observation_id, channel="community_beta")["eligible"] is True

    # Revocation of the effective episode authorization invalidates eligibility
    # without deleting review or rights history.
    before_revoke_review = backend.inspect_observation(observation_id)
    before_history = backend.rights_summary("pri5-workshop")["history"]
    with pytest.raises(RightsError) as exc:
        backend.revoke_rights_decision(
            source_id="pri5-workshop",
            episode_id="pri5-workshop:ep-explicit",
            dimension="publication",
            reviewer_id="rights-editor",
            reason="Synthetic revocation missing evidence.",
            decided_at="2026-03-05",
        )
    assert exc.value.code == E.RIGHTS_REVOCATION_EVIDENCE_REQUIRED
    with pytest.raises(RightsError) as exc:
        backend.revoke_rights_decision(
            source_id="pri5-workshop",
            episode_id="pri5-workshop:ep-explicit",
            dimension="publication",
            reviewer_id="rights-editor",
            reason="",
            evidence_ref="evidence-revoke-001",
            decided_at="2026-03-05",
        )
    assert exc.value.code == E.RIGHTS_REVOCATION_REASON_REQUIRED
    revoked = backend.revoke_rights_decision(
        source_id="pri5-workshop",
        episode_id="pri5-workshop:ep-explicit",
        dimension="publication",
        reviewer_id="rights-editor",
        reason="Synthetic authorization withdrawn before publication.",
        evidence_ref="evidence-revoke-001",
        decided_at="2026-03-05",
    )
    assert revoked["status"] == "denied"
    assert revoked["change_kind"] == "revocation"
    assert revoked["previous_decision"]["status"] == "granted"
    after_history = backend.rights_summary("pri5-workshop")["history"]
    assert len(after_history) >= len(before_history) + 1
    assert any(item.get("decision_id") == revoked["decision_id"] for item in after_history)
    assert any(item.get("status") == "granted" for item in after_history)
    blocked = backend.check_eligibility(observation_id, channel="community_beta")
    assert blocked["eligible"] is False
    assert E.ELIGIBILITY_RIGHTS_PUBLICATION_DENIED in blocked["reason_codes"]
    # Historical research and editorial decision are preserved.
    after_review = backend.inspect_observation(observation_id)
    assert after_review["revision"] == before_revoke_review["revision"]
    assert after_review["content_sha256"] == before_revoke_review["content_sha256"]
    assert after_review["current_decision"]["decision"] == "approved"
    assert len(after_review["revisions"]) == len(before_revoke_review["revisions"])
    assert service.queue.get_job(
        service.queue.list_jobs(source_id="pri5-workshop")[0]["job_id"]
    )["status"] == "completed"

    # Publication after revocation excludes the observation rather than deleting it.
    preview = backend.preview_publication("pri5-workshop", channel="community_beta")
    assert preview["included_count"] == 0
    assert preview["blocked_count"] == 1
    assert E.ELIGIBILITY_RIGHTS_PUBLICATION_DENIED in preview["blocked_observations"][0]["reason_codes"]
    generated = backend.generate_publication(
        "pri5-workshop",
        output_dir=tmp_path / "revoked-output",
        channel="community_beta",
    )
    assert generated["included_count"] == 0
    artifact = json.loads((tmp_path / "revoked-output" / "pri5-workshop.public.json").read_text(encoding="utf-8"))
    assert artifact["observations"] == []
    assert backend.inspect_observation(observation_id)["current_decision"]["decision"] == "approved"

    # Regranting episode authorization restores eligibility and publication.
    record_granted_rights(backend, episode_id="pri5-workshop:ep-explicit")
    assert backend.check_eligibility(observation_id, channel="community_beta")["eligible"] is True
    assert backend.preview_publication("pri5-workshop", channel="community_beta")["included_count"] == 1


def test_pri6_duplicate_and_conflict_dispositions_in_workflow(tmp_path):
    state_dir, _ = prepare_pri6_state(tmp_path)
    service, clock = make_queue_service(state_dir)
    job = enqueue(service, "pri5-workshop", ["pri5-workshop:ep-duplicate-a"], batch_size=1)
    complete_job(
        service,
        job["job_id"],
        behavior={"force_same_observation_text": True},
        max_sessions=20,
    )
    backend = backend_for(tmp_path, state_dir, clock)
    backend.sync_observations()
    record_granted_rights(backend)
    entries = [
        entry
        for entry in backend.review_queue(source_id="pri5-workshop")["items"]
        if entry["episode_id"] == "pri5-workshop:ep-duplicate-a"
    ]
    assert len(entries) >= 2, "expected duplicate candidate observations"
    first_id, second_id = entries[0]["observation_id"], entries[1]["observation_id"]
    first = backend.inspect_observation(first_id)
    assert first["duplicate_signals"]["duplicate_signal"] is True

    # Missing duplicate disposition blocks batch approval.
    batch = backend.batch_approve(
        [first_id],
        reviewer_id="editor-alice",
        notes="Duplicate candidate requires explicit disposition.",
        grounding_disposition="confirmed",
    )
    assert batch["approved_count"] == 0
    assert batch["blocked_count"] == 1
    result = batch["results"][0]
    assert result["status"] == "blocked"
    assert E.ELIGIBILITY_DUPLICATE_DISPOSITION_MISSING in result["reason_codes"]
    assert backend.check_eligibility(first_id, channel="community_beta")["eligible"] is False

    # Explicitly retaining both as distinct resolves the duplicate gate.
    approved_first = approve(
        backend,
        first_id,
        notes="Retained as distinct observation after review.",
        grounding_disposition="confirmed",
        duplicate_disposition="retained_distinct",
    )
    assert approved_first["review_state"] == "approved"
    assert backend.check_eligibility(first_id, channel="community_beta")["eligible"] is True

    # Editing two duplicate observations into conflicting interpretations makes
    # the conflict disposition explicit and required.
    edited_first = backend.edit_observation(
        first_id,
        {"competing_interpretations": [{"position": "Interpretation A: the command is absolute."}]},
        reviewer_id="editor-alice",
        reason="Record interpretation A for conflict review.",
    )
    edited_second = backend.edit_observation(
        second_id,
        {"competing_interpretations": [{"position": "Interpretation B: the command is contextual."}]},
        reviewer_id="editor-alice",
        reason="Record interpretation B for conflict review.",
    )
    assert edited_first["approval_invalidated"] is True
    signals_first = backend.inspect_observation(first_id)["duplicate_signals"]
    signals_second = backend.inspect_observation(second_id)["duplicate_signals"]
    assert signals_first["conflict_signal"] is True
    assert signals_second["conflict_signal"] is True
    assert signals_first["conflict_group_ids"]

    missing_conflict = backend.batch_approve(
        [first_id, second_id],
        reviewer_id="editor-alice",
        notes="Conflicting interpretations require explicit disposition.",
        grounding_disposition="confirmed",
        duplicate_disposition="retained_distinct",
    )
    assert missing_conflict["approved_count"] == 0
    assert missing_conflict["blocked_count"] == 2
    for result in missing_conflict["results"]:
        assert E.ELIGIBILITY_CONFLICT_DISPOSITION_MISSING in result["reason_codes"]
    assert backend.inspect_observation(second_id)["review_state"] == "pending"

    # Unresolved conflict disposition remains blocking.
    unresolved = approve(
        backend,
        second_id,
        notes="Conflict noted; cannot publish unresolved.",
        grounding_disposition="confirmed",
        conflict_disposition="withheld",
    )
    assert unresolved["review_state"] == "approved"
    unresolved_eligibility = backend.check_eligibility(second_id, channel="community_beta")
    assert unresolved_eligibility["eligible"] is False
    assert E.ELIGIBILITY_CONFLICT_UNRESOLVED in unresolved_eligibility["reason_codes"]

    # Retained separate dispositions for both make each eligible while preserving
    # both observations (no deletion).
    approve(
        backend,
        first_id,
        notes="Interpretation A retained as separate observation.",
        grounding_disposition="confirmed",
        duplicate_disposition="retained_distinct",
        conflict_disposition="retained_separate",
    )
    approve(
        backend,
        second_id,
        notes="Interpretation B retained as separate observation.",
        grounding_disposition="confirmed",
        duplicate_disposition="retained_distinct",
        conflict_disposition="retained_separate",
    )
    assert backend.check_eligibility(first_id, channel="community_beta")["eligible"] is True
    assert backend.check_eligibility(second_id, channel="community_beta")["eligible"] is True
    preview = backend.preview_publication("pri5-workshop", channel="community_beta")
    assert preview["included_count"] == 2
    assert set(preview["eligible_observation_ids"]) == {first_id, second_id}
    # Both approved revisions remain in review history.
    ids_in_queue = {entry["observation_id"] for entry in backend.review_queue(source_id="pri5-workshop")["items"]}
    assert {first_id, second_id} <= ids_in_queue


def test_pri6_eligibility_gate_pure_reason_code_matrix(tmp_path):
    _state_dir, backend, _service = run_job(tmp_path)
    backend.sync_observations()
    observation_id = first_observation_id(backend)
    approve(backend, observation_id)
    record_granted_rights(backend)
    base_result = backend.check_eligibility(observation_id, channel="community_beta")
    assert base_result["eligible"] is True

    inspection = backend.inspect_observation(observation_id)
    base_observation = copy.deepcopy(inspection["observation"])
    base_decision = copy.deepcopy(inspection["current_decision"])
    record = backend.review._record_for(observation_id)
    assert record is not None
    base_source = copy.deepcopy(record["source"])
    base_episode = copy.deepcopy(record["episode"])
    base_grounding = copy.deepcopy(inspection["grounding"])
    base_rights = backend.rights.effective_rights("pri5-workshop", episode_id="pri5-workshop:ep-explicit")
    base_signals = {"duplicate_signal": False, "conflict_signal": False}

    def evaluate(
        *,
        observation: dict[str, Any] | None = None,
        source: dict[str, Any] | None = None,
        episode: dict[str, Any] | None = None,
        decision: dict[str, Any] | None = None,
        use_decision: bool = True,
        grounding: dict[str, Any] | None = None,
        rights: dict[str, Any] | None = None,
        signals: dict[str, Any] | None = None,
        channel: str | None = "community_beta",
        transcript_words: list[str] | None = None,
        transcript_available: bool = True,
        structural_errors: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        return evaluate_observation_eligibility(
            observation if observation is not None else base_observation,
            source=source if source is not None else base_source,
            episode=episode if episode is not None else base_episode,
            decision=(base_decision if use_decision else None) if decision is None else decision,
            grounding=grounding if grounding is not None else base_grounding,
            rights=rights if rights is not None else base_rights,
            duplicate_signals=signals if signals is not None else base_signals,
            channel=channel,
            transcript_words=transcript_words,
            transcript_available=transcript_available,
            structural_errors=structural_errors or [],
        )

    baseline = evaluate()
    assert baseline["eligible"] is True, baseline["blocking_reasons"]

    assert E.ELIGIBILITY_APPROVAL_MISSING in evaluate(use_decision=False)["reason_codes"]
    assert E.ELIGIBILITY_APPROVAL_STATE_NOT_APPROVED in evaluate(
        decision={**base_decision, "decision": "rejected"},
    )["reason_codes"]
    assert E.ELIGIBILITY_APPROVAL_STATE_NOT_APPROVED in evaluate(
        decision={**base_decision, "decision": "withheld"},
    )["reason_codes"]

    grounding_unconfirmed = {**base_grounding, "automated_grounding_status": "clarification_required"}
    grounding_without = evaluate(
        grounding=grounding_unconfirmed,
        decision={**base_decision, "grounding_disposition": None},
    )
    assert E.ELIGIBILITY_GROUNDING_NOT_CONFIRMED in grounding_without["reason_codes"]
    assert E.ELIGIBILITY_GROUNDING_DISPOSITION_MISSING in grounding_without["reason_codes"]
    grounding_confirmed = evaluate(
        grounding=grounding_unconfirmed,
        decision={**base_decision, "grounding_disposition": "confirmed"},
    )
    assert grounding_confirmed["eligible"] is True
    grounding_blocked = evaluate(
        grounding=grounding_unconfirmed,
        decision={**base_decision, "grounding_disposition": "insufficient"},
    )
    assert E.ELIGIBILITY_GROUNDING_DISPOSITION_BLOCKING in grounding_blocked["reason_codes"]

    rights_publication_unknown = copy.deepcopy(base_rights)
    rights_publication_unknown["publication"]["status"] = "unknown"
    assert E.ELIGIBILITY_RIGHTS_PUBLICATION_UNKNOWN in evaluate(
        rights=rights_publication_unknown,
    )["reason_codes"]
    rights_publication_denied = copy.deepcopy(base_rights)
    rights_publication_denied["publication"]["status"] = "denied"
    assert E.ELIGIBILITY_RIGHTS_PUBLICATION_DENIED in evaluate(
        rights=rights_publication_denied,
    )["reason_codes"]
    rights_processing_denied = copy.deepcopy(base_rights)
    rights_processing_denied["processing"]["status"] = "denied"
    assert E.ELIGIBILITY_RIGHTS_PROCESSING_DENIED in evaluate(
        rights=rights_processing_denied,
    )["reason_codes"]
    rights_processing_unknown = copy.deepcopy(base_rights)
    rights_processing_unknown["processing"]["status"] = "unknown"
    assert E.ELIGIBILITY_RIGHTS_PROCESSING_UNKNOWN in evaluate(
        rights=rights_processing_unknown,
    )["reason_codes"]

    excerpt_observation = copy.deepcopy(base_observation)
    excerpt_observation["speaker_argument"] = copy.deepcopy(excerpt_observation["speaker_argument"])
    excerpt_observation["speaker_argument"]["source_locators"] = [
        {
            **copy.deepcopy(excerpt_observation["speaker_argument"]["source_locators"][0]),
            "excerpt": "one two three four five six seven eight nine ten eleven twelve thirteen",
        }
    ]
    rights_quotation_denied = copy.deepcopy(base_rights)
    rights_quotation_denied["quotation"]["status"] = "denied"
    assert E.ELIGIBILITY_QUOTATION_EXCERPT_WITHOUT_PERMISSION in evaluate(
        observation=excerpt_observation,
        rights=rights_quotation_denied,
    )["reason_codes"]
    rights_quotation_granted = copy.deepcopy(base_rights)
    rights_quotation_granted["quotation"]["status"] = "granted"
    assert E.ELIGIBILITY_QUOTATION_LIMIT_EXCEEDED in evaluate(
        observation=excerpt_observation,
        rights=rights_quotation_granted,
    )["reason_codes"]
    short_excerpt = copy.deepcopy(excerpt_observation)
    short_excerpt["speaker_argument"]["source_locators"][0]["excerpt"] = "one two three"
    assert E.ELIGIBILITY_QUOTATION_LIMIT_EXCEEDED not in evaluate(
        observation=short_excerpt,
        rights=rights_quotation_granted,
    )["reason_codes"]

    overlap_observation = copy.deepcopy(base_observation)
    transcript_words = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu".split()
    overlap_observation["observation"] = " ".join(transcript_words + ["nu", "xi"])
    assert E.ELIGIBILITY_VERBATIM_OVERLAP_OVER_THRESHOLD in evaluate(
        observation=overlap_observation,
        transcript_words=transcript_words,
        transcript_available=True,
    )["reason_codes"]
    assert E.ELIGIBILITY_TRANSCRIPT_UNAVAILABLE in evaluate(
        observation=base_observation,
        transcript_available=False,
    )["reason_codes"]

    no_attribution = copy.deepcopy(base_source)
    no_attribution["attribution"]["required_text"] = ""
    assert E.ELIGIBILITY_ATTRIBUTION_MISSING in evaluate(source=no_attribution)["reason_codes"]
    no_disclosure = copy.deepcopy(base_source)
    no_disclosure["publication"]["disclosure"] = ""
    assert E.ELIGIBILITY_PUBLICATION_DISCLOSURE_MISSING in evaluate(source=no_disclosure)["reason_codes"]
    draft_only = copy.deepcopy(base_source)
    draft_only["publication"]["allowed_channels"] = ["draft_only"]
    assert E.ELIGIBILITY_SOURCE_POLICY_DRAFT_ONLY in evaluate(source=draft_only)["reason_codes"]
    channel_rejected = evaluate(channel="eligible")
    assert E.ELIGIBILITY_PUBLICATION_CHANNEL_NOT_ALLOWED in channel_rejected["reason_codes"]

    no_url = copy.deepcopy(base_observation)
    no_url["official_source_url"] = None
    assert E.ELIGIBILITY_OFFICIAL_SOURCE_URL_MISSING in evaluate(observation=no_url)["reason_codes"]
    bad_url = copy.deepcopy(base_observation)
    bad_url["official_source_url"] = "https://evil.example.invalid/episode"
    assert E.ELIGIBILITY_OFFICIAL_SOURCE_URL_INVALID in evaluate(observation=bad_url)["reason_codes"]
    mismatch_url = copy.deepcopy(base_observation)
    mismatch_url["official_source_url"] = "https://workshop.example.invalid/other-episode"
    assert E.ELIGIBILITY_OFFICIAL_SOURCE_URL_MISMATCH in evaluate(observation=mismatch_url)["reason_codes"]

    no_ai_disclosure = copy.deepcopy(base_observation)
    no_ai_disclosure["ai_assisted"] = True
    no_ai_disclosure["ai_disclosure"] = ""
    assert E.ELIGIBILITY_AI_DISCLOSURE_MISSING in evaluate(observation=no_ai_disclosure)["reason_codes"]
    bad_ai_disclosure = copy.deepcopy(base_observation)
    bad_ai_disclosure["ai_assisted"] = True
    bad_ai_disclosure["ai_disclosure"] = "disclosure"
    assert E.ELIGIBILITY_AI_DISCLOSURE_INVALID in evaluate(observation=bad_ai_disclosure)["reason_codes"]

    unanchored = copy.deepcopy(base_observation)
    unanchored["anchor_status"] = "general_research"
    assert E.ELIGIBILITY_UNANCHORED_RECORD_WITHHELD in evaluate(observation=unanchored)["reason_codes"]
    bad_provenance = copy.deepcopy(base_observation)
    bad_provenance["provenance"]["transcript_sha256"] = "not-a-sha256"
    assert E.ELIGIBILITY_PROVENANCE_INVALID in evaluate(observation=bad_provenance)["reason_codes"]
    bad_scripture = copy.deepcopy(base_observation)
    bad_scripture["scripture_relationships"] = []
    assert E.ELIGIBILITY_SCRIPTURE_RELATIONSHIPS_INVALID in evaluate(observation=bad_scripture)["reason_codes"]
    unconfirmed_speaker = copy.deepcopy(base_observation)
    unconfirmed_speaker["speaker"]["attribution_status"] = "unconfirmed"
    assert E.ELIGIBILITY_SPEAKER_UNCONFIRMED in evaluate(observation=unconfirmed_speaker)["reason_codes"]

    duplicate_signals = {"duplicate_signal": True, "conflict_signal": False}
    duplicate_missing = evaluate(signals=duplicate_signals)
    assert E.ELIGIBILITY_DUPLICATE_DISPOSITION_MISSING in duplicate_missing["reason_codes"]
    duplicate_resolved = evaluate(
        signals=duplicate_signals,
        decision={**base_decision, "duplicate_disposition": "retained_distinct"},
    )
    assert duplicate_resolved["eligible"] is True
    duplicate_unresolved = evaluate(
        signals=duplicate_signals,
        decision={**base_decision, "duplicate_disposition": "withheld"},
    )
    assert E.ELIGIBILITY_DUPLICATE_UNRESOLVED in duplicate_unresolved["reason_codes"]
    conflict_signals = {"duplicate_signal": False, "conflict_signal": True}
    conflict_missing = evaluate(signals=conflict_signals)
    assert E.ELIGIBILITY_CONFLICT_DISPOSITION_MISSING in conflict_missing["reason_codes"]
    conflict_resolved = evaluate(
        signals=conflict_signals,
        decision={**base_decision, "conflict_disposition": "retained_separate"},
    )
    assert conflict_resolved["eligible"] is True
    conflict_unresolved = evaluate(
        signals=conflict_signals,
        decision={**base_decision, "conflict_disposition": "withheld"},
    )
    assert E.ELIGIBILITY_CONFLICT_UNRESOLVED in conflict_unresolved["reason_codes"]

    assert E.ELIGIBILITY_APPROVAL_STALE_REVISION in evaluate(
        decision={**base_decision, "revision": int(base_decision["revision"]) + 1},
    )["reason_codes"]
    assert E.ELIGIBILITY_APPROVAL_STALE_PROVENANCE in evaluate(
        decision={**base_decision, "provenance_sha256": "0" * 64},
    )["reason_codes"]
    assert E.ELIGIBILITY_APPROVAL_STALE_CONTENT in evaluate(
        decision={**base_decision, "content_sha256": "0" * 64},
    )["reason_codes"]
    assert E.ELIGIBILITY_REVIEWER_NOT_HUMAN in evaluate(
        decision={**base_decision, "actor_kind": "ai"},
    )["reason_codes"]
    assert E.ELIGIBILITY_OBSERVATION_INVALID in evaluate(
        structural_errors=[{"code": "FIELD_INVALID", "path": "observation.observation", "message": "bad"}],
    )["reason_codes"]


def test_pri6_interrupted_publication_rollback_and_verify_fail_closed(tmp_path, monkeypatch):
    _state_dir, backend, _service = run_job(tmp_path)
    backend.sync_observations()
    observation_id = first_observation_id(backend)
    approve(backend, observation_id)
    record_granted_rights(backend)
    output_dir = tmp_path / "atomic-output"
    generation = backend.generate_publication(
        "pri5-workshop",
        output_dir=output_dir,
        channel="community_beta",
    )
    assert generation["written"] is True
    artifact_path = output_dir / "pri5-workshop.public.json"
    manifest_path = output_dir / "pri5-workshop.manifest.json"
    v1_artifact = artifact_path.read_bytes()
    v1_manifest = manifest_path.read_bytes()

    # Change an approved label/note to create a new deterministic artifact.
    backend.record_decision(
        observation_id,
        decision="approved",
        reviewer_id="editor-bob",
        notes="Second review pass with a new label.",
        grounding_disposition="confirmed",
        review_label="Community beta reviewed observation · second pass",
    )
    preview_v2 = backend.preview_publication("pri5-workshop", channel="community_beta")
    assert preview_v2["artifact_sha256"] != generation["artifact_sha256"]

    calls = {"count": 0}
    real_replace = publication_module._replace_file

    def interrupted_replace(source: Path, target: Path) -> None:
        calls["count"] += 1
        if calls["count"] == 2:
            raise OSError("simulated interrupted publication")
        real_replace(source, target)

    monkeypatch.setattr(publication_module, "_replace_file", interrupted_replace)
    with pytest.raises(PublicationError) as exc:
        backend.generate_publication(
            "pri5-workshop",
            output_dir=output_dir,
            channel="community_beta",
        )
    assert exc.value.code == E.PUBLICATION_WRITE_FAILED
    # Previous output is fully preserved after the interrupted paired write.
    assert artifact_path.read_bytes() == v1_artifact
    assert manifest_path.read_bytes() == v1_manifest
    events = backend.store.publication_events(source_id="pri5-workshop")
    actions = [event["action"] for event in events]
    assert "publication_failed" in actions
    monkeypatch.setattr(publication_module, "_replace_file", real_replace)

    # Retry generates the new version; verify passes.
    v2 = backend.generate_publication(
        "pri5-workshop",
        output_dir=output_dir,
        channel="community_beta",
    )
    assert v2["written"] is True
    assert v2["artifact_sha256"] == preview_v2["artifact_sha256"]
    assert artifact_path.read_bytes() != v1_artifact
    assert backend.verify_publication(
        "pri5-workshop",
        output_dir=output_dir,
        channel="community_beta",
    )["verified"] is True

    # Verify fails closed if bytes are tampered with.
    artifact_path.write_bytes(v1_artifact)
    tampered = backend.verify_publication(
        "pri5-workshop",
        output_dir=output_dir,
        channel="community_beta",
    )
    assert tampered["verified"] is False
    assert E.PUBLICATION_ARTIFACT_HASH_MISMATCH in tampered["reason_codes"]

    # Rollback restores the previous v1 artifact and manifest atomically.
    rolled = backend.rollback_publication("pri5-workshop", output_dir=output_dir)
    assert rolled["rolled_back"] is True
    assert artifact_path.read_bytes() == v1_artifact
    assert manifest_path.read_bytes() == v1_manifest

    # Rebuild v2 then change review/rights authorization: old output becomes
    # stale and verify must fail closed until regenerated.
    backend.generate_publication("pri5-workshop", output_dir=output_dir, channel="community_beta")
    backend.revoke_rights_decision(
        source_id="pri5-workshop",
        dimension="publication",
        reviewer_id="rights-editor",
        reason="Synthetic rights revocation makes current output ineligible.",
        evidence_ref="evidence-revoke-stale-output",
        decided_at="2026-03-06",
    )
    stale = backend.verify_publication(
        "pri5-workshop",
        output_dir=output_dir,
        channel="community_beta",
    )
    assert stale["verified"] is False
    assert (
        E.PUBLICATION_ARTIFACT_HASH_MISMATCH in stale["reason_codes"]
        or E.PUBLICATION_MANIFEST_HASH_MISMATCH in stale["reason_codes"]
    )
    regenerated_empty = backend.generate_publication(
        "pri5-workshop",
        output_dir=output_dir,
        channel="community_beta",
    )
    assert regenerated_empty["included_count"] == 0
    assert json.loads(artifact_path.read_text(encoding="utf-8"))["observations"] == []
    assert backend.verify_publication(
        "pri5-workshop",
        output_dir=output_dir,
        channel="community_beta",
    )["verified"] is True

    # Verify detects missing files.
    manifest_path.unlink()
    missing = backend.verify_publication(
        "pri5-workshop",
        output_dir=output_dir,
        channel="community_beta",
    )
    assert missing["verified"] is False
    assert E.PUBLICATION_MANIFEST_MISSING in missing["reason_codes"]

    # Unsafe repository output path is rejected.
    with pytest.raises(PublicationError) as exc:
        backend.generate_publication(
            "pri5-workshop",
            output_dir=ROOT / "framework" / "research" / "podcasts" / "unsafe-output",
            channel="community_beta",
        )
    assert exc.value.code == E.PUBLICATION_OUTPUT_UNSAFE

    # Rollback with no backup fails closed.
    backup_artifact, backup_manifest = backend.publication._backup_paths("pri5-workshop")
    backup_artifact.unlink()
    backup_manifest.unlink()
    with pytest.raises(PublicationError) as exc:
        backend.rollback_publication("pri5-workshop", output_dir=output_dir)
    assert exc.value.code == E.PUBLICATION_ROLLBACK_UNAVAILABLE


def test_pri6_rebuild_verification_and_determinism_across_services(tmp_path):
    state_dir, backend_a, _service = run_job(tmp_path)
    backend_a.sync_observations()
    observation_id = first_observation_id(backend_a)
    approve(backend_a, observation_id)
    record_granted_rights(backend_a)
    out_a = tmp_path / "out-a"
    gen_a = backend_a.generate_publication("pri5-workshop", output_dir=out_a, channel="community_beta")

    # A second independent backend/service composition over the same approved
    # inputs must produce byte-identical artifact and manifest bytes.
    backend_b = backend_for(tmp_path, state_dir)
    out_b = tmp_path / "out-b"
    gen_b = backend_b.generate_publication("pri5-workshop", output_dir=out_b, channel="community_beta")

    # Output directories differ, yet bytes and hashes are equal and contain no
    # local filesystem paths.
    assert gen_a["artifact_sha256"] == gen_b["artifact_sha256"]
    assert gen_a["manifest_sha256"] == gen_b["manifest_sha256"]
    artifact_a = (out_a / "pri5-workshop.public.json").read_bytes()
    artifact_b = (out_b / "pri5-workshop.public.json").read_bytes()
    manifest_a = (out_a / "pri5-workshop.manifest.json").read_bytes()
    manifest_b = (out_b / "pri5-workshop.manifest.json").read_bytes()
    assert artifact_a == artifact_b
    assert manifest_a == manifest_b
    assert str(tmp_path).encode("utf-8") not in artifact_a
    assert str(tmp_path).encode("utf-8") not in manifest_a
    assert backend_a.verify_publication("pri5-workshop", output_dir=out_a, channel="community_beta")["verified"] is True
    assert backend_b.verify_publication("pri5-workshop", output_dir=out_b, channel="community_beta")["verified"] is True


def test_pri6_cli_review_rights_eligibility_and_publish_commands(tmp_path):
    state_dir, backend, _service = run_job(tmp_path)
    backend.sync_observations()
    observation_id = first_observation_id(backend)
    common = ["--state-dir", str(state_dir), "--registry", str(PRI6_REGISTRY), "--json"]

    pending = cli("review", "queue", *common, "--pending-only", "--source", "pri5-workshop")
    assert pending.returncode == 0, pending.stderr
    pending_payload = json.loads(pending.stdout)
    assert pending_payload["items"]
    assert pending_payload["items"][0]["observation_id"] == observation_id

    inspected = cli("review", "inspect", observation_id, *common)
    assert inspected.returncode == 0, inspected.stderr
    assert json.loads(inspected.stdout)["review_state"] == "pending"

    patch_path = tmp_path / "patch.json"
    patch_path.write_text(json.dumps({"observation": "CLI-edited synthetic observation about Exodus 20:13."}), encoding="utf-8")
    edited = cli(
        "review", "edit", observation_id,
        "--reviewer", "editor-alice",
        "--reason", "CLI editorial clarification.",
        "--patch-file", str(patch_path),
        *common,
    )
    assert edited.returncode == 0, edited.stderr
    edited_payload = json.loads(edited.stdout)
    assert edited_payload["revision"] == 2

    compared = cli("review", "compare", observation_id, "1", "2", *common)
    assert compared.returncode == 0, compared.stderr
    assert json.loads(compared.stdout)["material_changed"] is True

    drafted = cli(
        "review", "decide", observation_id,
        "--decision", "approved",
        "--reviewer", "editor-alice",
        "--notes", "Approved via CLI.",
        "--grounding-disposition", "confirmed",
        *common,
    )
    assert drafted.returncode == 0, drafted.stderr
    assert json.loads(drafted.stdout)["review_state"] == "approved"

    for dimension, status, extra in (
        ("acquisition", "granted", []),
        ("processing", "granted", []),
        ("quotation", "not_applicable", ["--notes", "No verbatim quotation in observations."]),
        ("publication", "granted", ["--attribution-requirements", "Cite the episode link."]),
    ):
        recorded = cli(
            "rights", "record",
            "--source", "pri5-workshop",
            "--dimension", dimension,
            "--status", status,
            "--scope", f"CLI synthetic {dimension} scope.",
            "--reviewer", "rights-editor",
            "--evidence-ref", f"cli-evidence-{dimension}",
            "--decided-at", "2026-03-01",
            *extra,
            *common,
        )
        assert recorded.returncode == 0, recorded.stderr

    shown = cli("rights", "show", "--source", "pri5-workshop", *common)
    assert shown.returncode == 0, shown.stderr
    shown_payload = json.loads(shown.stdout)
    assert shown_payload["current"]["publication"]["status"] == "granted"
    assert shown_payload["recorded_decision_count"] >= 4

    eligibility = cli("eligibility", "check", observation_id, "--channel", "community_beta", *common)
    assert eligibility.returncode == 0, eligibility.stderr
    assert json.loads(eligibility.stdout)["eligible"] is True

    output_dir = tmp_path / "cli-output"
    preview = cli("publish", "preview", "--source", "pri5-workshop", "--channel", "community_beta", *common)
    assert preview.returncode == 0, preview.stderr
    assert json.loads(preview.stdout)["included_count"] == 1
    assert not output_dir.exists()

    generated = cli(
        "publish", "generate",
        "--source", "pri5-workshop",
        "--channel", "community_beta",
        "--output-dir", str(output_dir),
        *common,
    )
    assert generated.returncode == 0, generated.stderr
    assert json.loads(generated.stdout)["written"] is True

    verified = cli(
        "publish", "verify",
        "--source", "pri5-workshop",
        "--channel", "community_beta",
        "--output-dir", str(output_dir),
        *common,
    )
    assert verified.returncode == 0, verified.stderr
    assert json.loads(verified.stdout)["verified"] is True

    # AI reviewer is rejected on CLI with explicit machine-readable code.
    rejected_ai = cli(
        "review", "decide", observation_id,
        "--decision", "approved",
        "--reviewer", "ai-worker",
        *common,
    )
    assert rejected_ai.returncode == 1
    assert json.loads(rejected_ai.stdout)["error"]["code"] == E.REVIEW_HUMAN_REVIEWER_REQUIRED
    # Unauthorized draft-only channel is rejected by source policy.
    bad_channel = cli(
        "publish", "generate",
        "--source", "pri5-workshop",
        "--channel", "eligible",
        "--output-dir", str(output_dir),
        *common,
    )
    assert bad_channel.returncode == 1
    assert json.loads(bad_channel.stdout)["error"]["code"] == E.ELIGIBILITY_PUBLICATION_CHANNEL_NOT_ALLOWED

    # Create a second version so the previous output is backed up for rollback.
    label_change = cli(
        "review", "decide", observation_id,
        "--decision", "approved",
        "--reviewer", "editor-bob",
        "--notes", "Second CLI review pass for rollback test.",
        "--grounding-disposition", "confirmed",
        "--review-label", "Community beta reviewed observation · CLI second pass",
        *common,
    )
    assert label_change.returncode == 0, label_change.stderr
    generated_second = cli(
        "publish", "generate",
        "--source", "pri5-workshop",
        "--channel", "community_beta",
        "--output-dir", str(output_dir),
        *common,
    )
    assert generated_second.returncode == 0, generated_second.stderr
    assert json.loads(generated_second.stdout)["written"] is True

    rollback = cli("publish", "rollback", "--source", "pri5-workshop", "--output-dir", str(output_dir), *common)
    assert rollback.returncode == 0, rollback.stderr
    assert json.loads(rollback.stdout)["rolled_back"] is True

    batch = cli(
        "review", "batch-approve", observation_id,
        "--reviewer", "editor-carol",
        "--notes", "CLI explicit batch approval.",
        "--grounding-disposition", "confirmed",
        *common,
    )
    assert batch.returncode == 0, batch.stderr
    assert json.loads(batch.stdout)["approved_count"] == 1

    dry_run_dir = tmp_path / "cli-dry-run"
    dry_run = cli(
        "publish", "generate",
        "--source", "pri5-workshop",
        "--channel", "community_beta",
        "--output-dir", str(dry_run_dir),
        "--dry-run",
        *common,
    )
    assert dry_run.returncode == 0, dry_run.stderr
    assert json.loads(dry_run.stdout)["dry_run"] is True
    assert not dry_run_dir.exists()

    batch_eligibility = cli(
        "eligibility", "batch", observation_id,
        "--channel", "community_beta",
        *common,
    )
    assert batch_eligibility.returncode == 0, batch_eligibility.stderr
    assert json.loads(batch_eligibility.stdout)["eligible_count"] == 1

    revoked = cli(
        "rights", "revoke",
        "--source", "pri5-workshop",
        "--dimension", "publication",
        "--reviewer", "rights-editor",
        "--reason", "CLI synthetic revocation test.",
        "--evidence-ref", "cli-evidence-revoke",
        "--decided-at", "2026-03-06",
        *common,
    )
    assert revoked.returncode == 0, revoked.stderr
    assert json.loads(revoked.stdout)["change_kind"] == "revocation"
    post_revoke = cli("eligibility", "check", observation_id, "--channel", "community_beta", *common)
    assert post_revoke.returncode == 0, post_revoke.stderr
    post_revoke_payload = json.loads(post_revoke.stdout)
    assert post_revoke_payload["eligible"] is False
    assert E.ELIGIBILITY_RIGHTS_PUBLICATION_DENIED in post_revoke_payload["reason_codes"]

    history = cli("review", "history", "--source", "pri5-workshop", *common)
    assert history.returncode == 0, history.stderr
    assert json.loads(history.stdout)["audit_events"]

    quality = cli("review", "quality", "--source", "pri5-workshop", *common)
    assert quality.returncode == 0, quality.stderr
    assert "observation_count" in json.loads(quality.stdout)


def test_pri6_reject_request_revision_and_withhold_decisions(tmp_path):
    state_dir, _ = prepare_pri6_state(tmp_path)
    service, clock = make_queue_service(state_dir)
    for episode_id in ("pri5-workshop:ep-explicit", "pri5-workshop:ep-page"):
        job = enqueue(service, "pri5-workshop", [episode_id])
        complete_job(service, job["job_id"])
    backend = backend_for(tmp_path, state_dir, clock)
    backend.sync_observations()
    entries = backend.review_queue(source_id="pri5-workshop")["items"]
    by_episode = {entry["episode_id"]: entry["observation_id"] for entry in entries}
    explicit_id = by_episode["pri5-workshop:ep-explicit"]
    page_id = by_episode["pri5-workshop:ep-page"]

    with pytest.raises(ReviewError) as exc:
        backend.record_decision(
            explicit_id,
            decision="rejected",
            reviewer_id="editor-alice",
            notes="",
        )
    assert exc.value.code == E.REVIEW_DECISION_NOTES_REQUIRED
    with pytest.raises(ReviewError) as exc:
        backend.record_decision(
            explicit_id,
            decision="maybe",
            reviewer_id="editor-alice",
            notes="Invalid decision value.",
        )
    assert exc.value.code == E.REVIEW_DECISION_INVALID

    rejected = backend.record_decision(
        explicit_id,
        decision="rejected",
        reviewer_id="editor-alice",
        notes="Rejected: synthetic fixture grounding is insufficient.",
        grounding_disposition="insufficient",
    )
    assert rejected["decision"] == "rejected"
    rejected_inspection = backend.inspect_observation(explicit_id)
    assert rejected_inspection["review_state"] == "rejected"
    assert rejected_inspection["current_decision"]["reviewer_id"] == "editor-alice"
    assert rejected_inspection["current_decision"]["decided_at"]
    assert rejected_inspection["current_decision"]["notes"].startswith("Rejected:")
    assert rejected_inspection["reviewer_identity_present"] is True
    rejected_eligibility = backend.check_eligibility(explicit_id, channel="community_beta")
    assert rejected_eligibility["eligible"] is False
    assert E.ELIGIBILITY_APPROVAL_STATE_NOT_APPROVED in rejected_eligibility["reason_codes"]
    pending_ids = {entry["observation_id"] for entry in backend.pending_review_queue(source_id="pri5-workshop")["items"]}
    assert explicit_id not in pending_ids
    assert page_id in pending_ids

    changes_requested = backend.record_decision(
        page_id,
        decision="changes_requested",
        reviewer_id="editor-alice",
        notes="Please clarify the synthetic observation wording before approval.",
        grounding_disposition="clarification_required",
    )
    assert changes_requested["decision"] == "changes_requested"
    changes_inspection = backend.inspect_observation(page_id)
    assert changes_inspection["review_state"] == "changes_requested"
    pending_ids = {entry["observation_id"] for entry in backend.pending_review_queue(source_id="pri5-workshop")["items"]}
    assert page_id in pending_ids
    changes_eligibility = backend.check_eligibility(page_id, channel="community_beta")
    assert changes_eligibility["eligible"] is False
    assert E.ELIGIBILITY_APPROVAL_STATE_NOT_APPROVED in changes_eligibility["reason_codes"]

    withheld = backend.record_decision(
        page_id,
        decision="withheld",
        reviewer_id="editor-alice",
        notes="Withheld from publication pending additional evidence.",
        grounding_disposition="insufficient",
    )
    assert withheld["decision"] == "withheld"
    withheld_inspection = backend.inspect_observation(page_id)
    assert withheld_inspection["review_state"] == "withheld"
    assert len(withheld_inspection["decisions"]) == 2
    pending_ids = {entry["observation_id"] for entry in backend.pending_review_queue(source_id="pri5-workshop")["items"]}
    assert page_id not in pending_ids
    withheld_eligibility = backend.check_eligibility(page_id, channel="community_beta")
    assert withheld_eligibility["eligible"] is False
    assert E.ELIGIBILITY_APPROVAL_STATE_NOT_APPROVED in withheld_eligibility["reason_codes"]
    audit = backend.audit_export(observation_id=page_id)
    assert len([event for event in audit["audit_events"] if event["action"] == "review_decision_recorded"]) == 2


def test_pri6_full_discovery_to_publication_synthetic_workflow(tmp_path):
    """Run discovery, verification, acquisition, normalization, extraction,
    grounding, human review, rights authorization, and publication generation."""

    pri3_registry = json.loads((PRI3_FIXTURES / "registry.json").read_text(encoding="utf-8"))
    source = copy.deepcopy(find_source(pri3_registry, "pri3-teaching"))
    assert source is not None
    source["publication"]["allowed_channels"] = ["draft_only", "community_beta"]
    source["publication"]["disclosure"] = (
        "Synthetic PRI3 to PRI6 full workflow disclosure. Draft research only. "
        "Transcript reuse permission is synthetic and not real."
    )
    source["transcript"]["max_quotation_words"] = 12
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(
        json.dumps({"schema_version": "1.0", "registry_revision": 1, "sources": [source]}),
        encoding="utf-8",
    )
    state_dir = tmp_path / "state"
    state_store = StateStore(state_dir)
    transport_specs = json.loads((PRI3_FIXTURES / "transport.json").read_text(encoding="utf-8"))["responses"]
    transport_specs["https://teaching.example.invalid/transcripts/0002.txt"] = {
        "status": 200,
        "headers": {"Content-Type": "text/plain; charset=utf-8"},
        "body": (
            "Synthetic teaching transcript. The speaker explicitly cites Exodus 20:13 "
            "in the main discussion. The speaker also mentions Genesis 1:1 as related "
            "context. Some interpreters argue a competing interpretation about the passage.\n"
        ),
    }
    fixed = lambda: datetime(2026, 2, 1, 12, 30, 0, tzinfo=timezone.utc)
    fetcher = SafeFetcher(
        transport=FixtureTransport(transport_specs, base_dir=PRI3_FIXTURES),
        resolver=lambda host: ["93.184.216.34"],
        clock=fixed,
        sleep=lambda seconds: None,
    )
    for stage_runner in (run_discovery, run_verification, run_acquisition, run_normalization):
        stage_result = stage_runner(
            source,
            store=state_store,
            fetcher=fetcher,
            clock=fixed,
            limit=20,
        )
        assert stage_result["status"] == "ok"
    normalized = state_store.all_latest_checkpoints("pri3-teaching", "normalization")
    episode_id = "pri3-teaching:ep-47822ea84d1d"
    assert episode_id in normalized
    assert normalized[episode_id]["output"]["metadata_verification_status"] in {"verified", "partially_verified"}

    queue_service = PodcastQueueService(
        root=ROOT,
        state_dir=state_dir,
        registry_path=registry_path,
        clock=Clock(),
    )
    queued = queue_service.enqueue_job(
        source_id="pri3-teaching",
        episode_ids=[episode_id],
        registry_path=registry_path,
        adapter="fake",
        template_id=PRI5_TEMPLATE_ID,
        batch_size=1,
        max_attempts=5,
    )
    complete_job(queue_service, queued["job_id"])
    assert queue_service.queue.get_job(queued["job_id"])["status"] == "completed"

    backend = ResearchBackend(
        root=ROOT,
        state_dir=state_dir,
        registry_path=registry_path,
        clock=Clock(),
    )
    synced = backend.sync_observations()
    assert synced["revisions_created"] == 1
    observation_id = first_observation_id(backend, source_id="pri3-teaching")
    inspection = backend.inspect_observation(observation_id)
    assert inspection["review_state"] == "pending"
    assert inspection["grounding"]["automated_grounding_status"] == "confirmed"
    assert inspection["reviewer_identity_present"] is False
    assert inspection["grounding"]["reviewed"] is False
    assert inspection["grounding"]["publication_eligibility_granted"] is False

    approved = approve(backend, observation_id)
    assert approved["review_state"] == "approved"
    for dimension, status, notes in (
        ("acquisition", "granted", ""),
        ("processing", "granted", ""),
        ("quotation", "not_applicable", "No verbatim excerpts in publication observations."),
        ("publication", "granted", ""),
    ):
        backend.record_rights_decision(
            source_id="pri3-teaching",
            dimension=dimension,
            status=status,
            scope=f"Synthetic full workflow {dimension} scope.",
            reviewer_id="rights-editor",
            evidence_ref=f"workflow-evidence-{dimension}",
            decided_at="2026-03-01",
            notes=notes,
        )
    eligibility = backend.check_eligibility(observation_id, channel="community_beta")
    assert eligibility["eligible"] is True
    assert eligibility["reason_codes"] == []
    output_dir = tmp_path / "workflow-output"
    preview = backend.preview_publication("pri3-teaching", channel="community_beta")
    assert preview["included_count"] == 1
    assert preview["dry_run"] is True
    generated = backend.generate_publication(
        "pri3-teaching",
        output_dir=output_dir,
        channel="community_beta",
    )
    assert generated["included_count"] == 1
    artifact = json.loads((output_dir / "pri3-teaching.public.json").read_text(encoding="utf-8"))
    assert artifact["observations"][0]["observation_id"] == observation_id
    assert artifact["source"]["source_id"] == "pri3-teaching"
    assert backend.verify_publication(
        "pri3-teaching",
        output_dir=output_dir,
        channel="community_beta",
    )["verified"] is True
