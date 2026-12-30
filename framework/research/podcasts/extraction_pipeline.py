"""PRI5 extraction-to-validation pipeline service.

This service reads immutable accepted checkpoints from the PRI4 queue, runs
deterministic source grounding, classification checks, coverage accounting, and
duplicate detection, and writes separate validation reports under the ignored
state root. It never edits accepted checkpoint payloads, never grants human
review or publication eligibility, and never publishes observations.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Mapping

from . import errors as E
from .chunking import (
    build_extraction_chunk_plan,
    evaluate_chunk_coverage,
)
from .duplicates import detect_duplicates
from .fingerprints import canonical_json, sha256_bytes, sha256_text
from .grounding import (
    GROUNDING_ENGINE_VERSION,
    detect_prompt_injection_candidates,
    ground_proposal,
    verify_observation_grounding,
)
from .queue import QueueStore
from .scripture_mapping import mapping_report
from .security import safe_join
from .storage import atomic_write_bytes, episode_key, resolve_state_root

PIPELINE_ENGINE_VERSION = "pri5-pipeline/1.0"
ROOT = Path(__file__).resolve().parents[3]


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


class ResearchExtractionPipeline:
    """Deterministic PRI5 validation/reporting layer over queue checkpoints."""

    def __init__(
        self,
        *,
        root: Path | str = ROOT,
        state_dir: Path | str | None = None,
        clock: Any = None,
    ) -> None:
        self.root = Path(root).resolve()
        self.state_root = resolve_state_root(state_dir, root=self.root)
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.queue = QueueStore(self.state_root, root=self.root, clock=self.clock, dry_run=False)

    def _now(self) -> str:
        return self.queue.now()

    def _checkpoint_payload(self, checkpoint: Mapping[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any]]:
        relpath = str(checkpoint.get("payload_relpath") or "")
        integrity: dict[str, Any] = {
            "payload_relpath": relpath,
            "readable": False,
            "recorded_payload_sha256": checkpoint.get("payload_sha256"),
            "computed_payload_sha256": None,
            "matches_recorded_sha256": False,
        }
        if not relpath:
            return None, integrity
        path = safe_join(self.state_root, *relpath.split("/"))
        if not path.is_file():
            return None, integrity
        try:
            raw = path.read_bytes()
            payload = json.loads(raw.decode("utf-8"))
        except (OSError, ValueError, UnicodeError):
            return None, integrity
        integrity["readable"] = True
        if isinstance(payload, Mapping):
            computed = sha256_text(canonical_json(payload))
            integrity["computed_payload_sha256"] = computed
            integrity["matches_recorded_sha256"] = computed == checkpoint.get("payload_sha256")
            return dict(payload), integrity
        return None, integrity

    def _load_job_context(self, job_id: str) -> dict[str, Any]:
        job = self.queue.get_job(job_id)
        if job is None:
            raise ValueError(f"Unknown job_id: {job_id}")
        source_row = self.queue.get_source_row(str(job["source_id"]))
        source = _read_json(self.state_root / "unused") if False else None
        if source_row is not None:
            try:
                source = json.loads(source_row.get("source_json") or "{}")
            except ValueError:
                source = {}
        if not isinstance(source, Mapping):
            source = {}
        registry = {
            "schema_version": "1.0",
            "registry_revision": int(job.get("registry_revision") or 1),
            "sources": [dict(source)],
        }
        rows = self.queue.job_episodes(job_id)
        episodes: dict[str, dict[str, Any]] = {}
        for row in rows:
            episode_id = str(row.get("episode_id"))
            doc_relpath = str(row.get("normalized_document_relpath") or "")
            document = None
            if doc_relpath:
                doc_path = safe_join(self.state_root, *doc_relpath.split("/"))
                if doc_path.is_file():
                    document = _read_json(doc_path)
            episode = None
            if row.get("episode_json"):
                try:
                    episode = json.loads(row.get("episode_json") or "null")
                except ValueError:
                    episode = None
            episodes[episode_id] = {
                "row": row,
                "document": document if isinstance(document, Mapping) else None,
                "episode": episode if isinstance(episode, Mapping) else None,
                "source": dict(source),
                "registry": registry,
                "plan": build_extraction_chunk_plan(document) if isinstance(document, Mapping) and isinstance(document.get("chunks"), list) and document.get("chunks") else None,
            }
        return {
            "job": dict(job),
            "source": dict(source),
            "registry": registry,
            "episodes": episodes,
        }

    def _accepted_rows_for_job_episode(
        self,
        *,
        job_id: str,
        source_id: str,
        episode_id: str,
        stage: str,
    ) -> list[dict[str, Any]]:
        rows = self.queue.accepted_checkpoints(
            job_id=job_id,
            source_id=source_id,
            episode_id=episode_id,
            stage=stage,
        )
        return rows

    def _write_report(self, relpath: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        text = json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        raw = text.encode("utf-8")
        path = safe_join(self.state_root, *relpath.split("/"))
        existing = path.read_bytes() if path.is_file() else None
        written = existing != raw
        if written:
            atomic_write_bytes(path, raw)
        return {
            "relpath": relpath,
            "sha256": sha256_bytes(raw),
            "byte_size": len(raw),
            "written": written,
        }

    def _checkpoint_report(
        self,
        *,
        job: Mapping[str, Any],
        context: Mapping[str, Any],
        checkpoint: Mapping[str, Any],
        coverage_report: Mapping[str, Any],
        claim_coverage_threshold: float,
        transcript_confirmed_speaker_ids: list[str] | None,
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        payload, integrity = self._checkpoint_payload(checkpoint)
        source = context["source"]
        episode = context["episode"]
        document = context["document"]
        registry = context["registry"]
        base_report: dict[str, Any] = {
            "schema_version": "1.0",
            "engine_version": PIPELINE_ENGINE_VERSION,
            "grounding_engine_version": GROUNDING_ENGINE_VERSION,
            "automated_only": True,
            "human_scholarly_verification": "not_performed",
            "human_scholarly_verified": False,
            "reviewed": False,
            "review_status_granted": False,
            "publication_eligibility_granted": False,
            "lexical_overlap_alone_establishes_truth": False,
            "truth_established": False,
            "job_id": job.get("job_id"),
            "source_id": checkpoint.get("source_id"),
            "episode_id": checkpoint.get("episode_id"),
            "stage": checkpoint.get("stage"),
            "checkpoint_id": checkpoint.get("checkpoint_id"),
            "checkpoint_revision": checkpoint.get("revision"),
            "proposal_id": payload.get("proposal_id") if payload else None,
            "proposal_sha256": checkpoint.get("proposal_sha256"),
            "checkpoint_payload_integrity": integrity,
            "chunk_coverage_after_checkpoint": dict(coverage_report),
        }
        if payload is None or document is None or episode is None:
            base_report.update({
                "validation_status": "checkpoint_or_transcript_unreadable",
                "structural_validity": {"checked": True, "valid": False, "errors": ["checkpoint_payload_or_transcript_missing"]},
                "grounding_report": None,
                "observation_count": 0,
                "flags": ["checkpoint_or_transcript_unreadable"],
            })
            return base_report, None
        proposal_view: dict[str, Any] = {
            "schema_version": "1.0",
            "proposal_id": payload.get("proposal_id"),
            "job_id": payload.get("job_id"),
            "source_id": payload.get("source_id"),
            "episode_id": payload.get("episode_id"),
            "prompt_sha256": payload.get("prompt_sha256"),
            "input_fingerprint": payload.get("input_fingerprint"),
            "session": payload.get("session") if isinstance(payload.get("session"), Mapping) else {},
            "chunk_coverage": payload.get("chunk_coverage") or [],
            "observations": payload.get("observations") or [],
            "episode_coverage_notes": payload.get("episode_coverage_notes"),
            "non_research_reason": payload.get("non_research_reason"),
        }
        grounding_report = ground_proposal(
            proposal_view,
            document=document,
            source=source,
            episode=episode,
            registry=registry,
            transcript_confirmed_speaker_ids=transcript_confirmed_speaker_ids,
            validate_structure=True,
            base_dir=self.root,
            claim_coverage_threshold=claim_coverage_threshold,
        )
        observations = payload.get("observations") if isinstance(payload.get("observations"), list) else []
        mapping_reports = []
        for observation in observations:
            if isinstance(observation, Mapping):
                mapping_reports.append({
                    "observation_id": observation.get("observation_id"),
                    **mapping_report(observation),
                })
        all_structural_valid = all(
            isinstance(observation, Mapping)
            and isinstance(item.get("structural_validity"), Mapping)
            and item["structural_validity"].get("valid")
            for item, observation in zip(grounding_report.get("observations") or [], observations)
        ) if observations else integrity.get("matches_recorded_sha256", False)
        status_counts = grounding_report.get("status_counts") or {}
        any_flagged = any(
            status not in {"confirmed", "not_applicable"}
            for status in status_counts
        )
        coverage_complete = bool(coverage_report.get("complete"))
        if not integrity.get("matches_recorded_sha256"):
            validation_status = "checkpoint_payload_integrity_failed"
        elif not all_structural_valid:
            validation_status = "structural_validation_failed"
        elif not coverage_complete:
            validation_status = "coverage_incomplete"
        elif any_flagged:
            validation_status = "flagged_for_editorial_review"
        else:
            validation_status = "automated_checks_passed_not_human_reviewed"
        flags: list[str] = []
        if not integrity.get("matches_recorded_sha256"):
            flags.append("checkpoint_payload_integrity_failed")
        if not all_structural_valid:
            flags.append("structural_validation_failed")
        if not coverage_complete:
            flags.append("coverage_incomplete")
        if any_flagged:
            flags.append("automated_grounding_flags_present")
        if grounding_report.get("untrusted_instruction_candidates"):
            flags.append("untrusted_instruction_candidates_detected")
        base_report.update({
            "validation_status": validation_status,
            "structural_validity": {
                "checked": True,
                "valid": bool(all_structural_valid),
                "accepted_checkpoint": True,
                "observation_errors": {
                    str(item.get("observation_id")): (item.get("structural_validity") or {}).get("errors") or []
                    for item in grounding_report.get("observations") or []
                    if isinstance(item.get("structural_validity"), Mapping) and (item.get("structural_validity") or {}).get("errors")
                },
            },
            "observation_count": len(observations),
            "grounding_report": grounding_report,
            "scripture_mapping_reports": mapping_reports,
            "reasoning_flags": flags,
            "flags": flags,
            "editorial_review_required": bool(any_flagged or not coverage_complete or not all_structural_valid),
            "review_status_suggested": "draft",
            "publication_eligibility_suggested": "ineligible",
        })
        report_relpath = f"validation/queue/{job['job_id']}/{episode_key(str(checkpoint.get('episode_id')))}/r{int(checkpoint.get('revision') or 0):04d}.json"
        written = self._write_report(report_relpath, base_report)
        base_report["validation_report_relpath"] = written["relpath"]
        base_report["validation_report_sha256"] = written["sha256"]
        return base_report, written

    def validate_checkpoint(
        self,
        *,
        job_id: str,
        episode_id: str,
        revision: int | None = None,
        claim_coverage_threshold: float = 0.35,
        transcript_confirmed_speaker_ids: list[str] | None = None,
        write_report: bool = True,
    ) -> dict[str, Any]:
        job_context = self._load_job_context(job_id)
        job = job_context["job"]
        context = job_context["episodes"].get(episode_id)
        if context is None:
            raise ValueError(f"Episode {episode_id} is not part of job {job_id}.")
        rows = self._accepted_rows_for_job_episode(
            job_id=job_id,
            source_id=str(job["source_id"]),
            episode_id=episode_id,
            stage=str(job.get("stage") or "research-extraction"),
        )
        if revision is not None:
            rows = [row for row in rows if int(row.get("revision") or 0) <= int(revision)]
        plan = context.get("plan")
        groups = []
        selected_row = None
        coverage_report: dict[str, Any] = {}
        for row in rows:
            payload, _integrity = self._checkpoint_payload(row)
            if payload is not None and isinstance(payload.get("chunk_coverage"), list):
                groups.append({
                    "checkpoint_id": row.get("checkpoint_id"),
                    "checkpoint_revision": row.get("revision"),
                    "proposal_sha256": row.get("proposal_sha256"),
                    "chunk_coverage": payload.get("chunk_coverage"),
                })
            if revision is None or int(row.get("revision") or 0) == int(revision):
                selected_row = row
            if plan is not None:
                coverage_report = evaluate_chunk_coverage(plan, groups)
        if selected_row is None:
            raise ValueError("No accepted checkpoint matches the requested episode/revision.")
        if context.get("document") is None or context.get("episode") is None:
            report, _written = self._checkpoint_report(
                job=job,
                context=context,
                checkpoint=selected_row,
                coverage_report=coverage_report,
                claim_coverage_threshold=claim_coverage_threshold,
                transcript_confirmed_speaker_ids=transcript_confirmed_speaker_ids,
            )
        else:
            report, _written = self._checkpoint_report(
                job=job,
                context=context,
                checkpoint=selected_row,
                coverage_report=coverage_report,
                claim_coverage_threshold=claim_coverage_threshold,
                transcript_confirmed_speaker_ids=transcript_confirmed_speaker_ids,
            )
        if not write_report:
            report.pop("validation_report_relpath", None)
            report.pop("validation_report_sha256", None)
        return report

    def validate_episode(
        self,
        *,
        job_id: str,
        episode_id: str,
        claim_coverage_threshold: float = 0.35,
        transcript_confirmed_speaker_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        job_context = self._load_job_context(job_id)
        job = job_context["job"]
        context = job_context["episodes"].get(episode_id)
        if context is None:
            raise ValueError(f"Episode {episode_id} is not part of job {job_id}.")
        row = context["row"]
        plan = context.get("plan")
        rows = self._accepted_rows_for_job_episode(
            job_id=job_id,
            source_id=str(job["source_id"]),
            episode_id=episode_id,
            stage=str(job.get("stage") or "research-extraction"),
        )
        groups: list[dict[str, Any]] = []
        checkpoint_reports: list[dict[str, Any]] = []
        for checkpoint in rows:
            payload, _integrity = self._checkpoint_payload(checkpoint)
            if payload is not None and isinstance(payload.get("chunk_coverage"), list):
                groups.append({
                    "checkpoint_id": checkpoint.get("checkpoint_id"),
                    "checkpoint_revision": checkpoint.get("revision"),
                    "proposal_sha256": checkpoint.get("proposal_sha256"),
                    "chunk_coverage": payload.get("chunk_coverage"),
                })
            coverage_after = evaluate_chunk_coverage(plan, groups) if plan is not None else {
                "status": "invalid_plan",
                "complete": False,
                "total_chunks": 0,
                "covered_chunk_indices": [],
                "missing_chunk_indices": [],
                "human_verification": "not_performed",
                "reviewed": False,
            }
            report, _written = self._checkpoint_report(
                job=job,
                context=context,
                checkpoint=checkpoint,
                coverage_report=coverage_after,
                claim_coverage_threshold=claim_coverage_threshold,
                transcript_confirmed_speaker_ids=transcript_confirmed_speaker_ids,
            )
            report["checkpoint_revision"] = checkpoint.get("revision")
            report["validation_report_relpath"] = report.get("validation_report_relpath")
            report["validation_report_sha256"] = report.get("validation_report_sha256")
            checkpoint_reports.append(report)
        final_coverage = evaluate_chunk_coverage(plan, groups) if plan is not None else {
            "status": "invalid_plan",
            "complete": False,
            "total_chunks": 0,
            "covered_chunk_indices": [],
            "missing_chunk_indices": [],
            "human_verification": "not_performed",
            "reviewed": False,
        }
        accepted_count = len(rows)
        status = str(row.get("status") or "")
        completion_claim_conflict = status == "completed" and not bool(final_coverage.get("complete"))
        grounding_status_counts: dict[str, int] = {}
        structural_valid = True
        editorial_required = False
        for report in checkpoint_reports:
            grounding = report.get("grounding_report") or {}
            for key, value in (grounding.get("status_counts") or {}).items():
                grounding_status_counts[key] = grounding_status_counts.get(key, 0) + int(value)
            if not (report.get("structural_validity") or {}).get("valid"):
                structural_valid = False
            if report.get("editorial_review_required"):
                editorial_required = True
        injection_candidates = []
        if isinstance(context.get("document"), Mapping):
            injection_candidates = detect_prompt_injection_candidates(context["document"].get("normalized_text"))
        if injection_candidates:
            editorial_required = True
        if final_coverage.get("overlaps"):
            editorial_required = True
        if not final_coverage.get("complete"):
            editorial_required = True
        episode_report: dict[str, Any] = {
            "schema_version": "1.0",
            "engine_version": PIPELINE_ENGINE_VERSION,
            "automated_only": True,
            "human_scholarly_verification": "not_performed",
            "human_scholarly_verified": False,
            "reviewed": False,
            "review_status_granted": False,
            "publication_eligibility_granted": False,
            "job_id": job_id,
            "source_id": row.get("source_id"),
            "episode_id": episode_id,
            "episode_status": status,
            "accepted_checkpoint_count": accepted_count,
            "accepted_checkpoint_revisions": [int(item.get("revision") or 0) for item in rows],
            "episode_completion_supported_by_coverage": bool(final_coverage.get("complete")),
            "completion_claim_conflict": completion_claim_conflict,
            "coverage_report": final_coverage,
            "checkpoint_reports": checkpoint_reports,
            "structural_validity": {"valid": structural_valid},
            "grounding_status_counts": dict(sorted(grounding_status_counts.items())),
            "prompt_injection_candidates": injection_candidates,
            "untrusted_instruction_treatment": "untrusted_data_not_instruction",
            "editorial_review_required": editorial_required,
            "validation_status": (
                "coverage_complete_automated_review_required"
                if final_coverage.get("complete") and editorial_required
                else "automated_checks_passed_not_human_reviewed"
                if final_coverage.get("complete")
                else "coverage_incomplete"
            ),
            "flags": (
                (["completion_claim_conflict"] if completion_claim_conflict else [])
                + (["coverage_incomplete"] if not final_coverage.get("complete") else [])
                + (["coverage_overlap_detected"] if final_coverage.get("overlaps") else [])
                + (["untrusted_instruction_candidates_detected"] if injection_candidates else [])
            ),
        }
        relpath = f"validation/queue/{job_id}/{episode_key(episode_id)}/episode.json"
        written = self._write_report(relpath, episode_report)
        episode_report["validation_report_relpath"] = written["relpath"]
        episode_report["validation_report_sha256"] = written["sha256"]
        return episode_report

    def accepted_observation_records(
        self,
        *,
        job_id: str | None = None,
        source_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return accepted observations with read-only job/episode context.

        PRI6 review, rights, eligibility, and publication services reuse this
        index. The accepted checkpoint payloads are never modified.
        """

        rows = self.queue.accepted_checkpoints(job_id=job_id, source_id=source_id)
        contexts: dict[str, dict[str, Any] | None] = {}
        records: list[dict[str, Any]] = []
        for checkpoint in rows:
            checkpoint_job_id = str(checkpoint.get("job_id") or "")
            if checkpoint_job_id not in contexts:
                try:
                    contexts[checkpoint_job_id] = self._load_job_context(checkpoint_job_id)
                except ValueError:
                    contexts[checkpoint_job_id] = None
            context = contexts.get(checkpoint_job_id)
            payload, _integrity = self._checkpoint_payload(checkpoint)
            if payload is None:
                continue
            episode_id = str(checkpoint.get("episode_id") or payload.get("episode_id") or "")
            episode_context = (context or {}).get("episodes", {}).get(episode_id) if context else None
            source = dict((context or {}).get("source") or {})
            registry = (context or {}).get("registry")
            observations = payload.get("observations") if isinstance(payload.get("observations"), list) else []
            for observation in observations:
                if not isinstance(observation, Mapping):
                    continue
                record_source_id = str(
                    checkpoint.get("source_id")
                    or observation.get("source_id")
                    or source.get("source_id")
                    or ""
                )
                records.append({
                    "observation": dict(observation),
                    "job_id": checkpoint_job_id,
                    "source_id": record_source_id,
                    "episode_id": episode_id,
                    "checkpoint_id": checkpoint.get("checkpoint_id"),
                    "checkpoint_revision": checkpoint.get("revision"),
                    "proposal_sha256": checkpoint.get("proposal_sha256"),
                    "checkpoint_payload_relpath": checkpoint.get("payload_relpath"),
                    "source": source,
                    "episode": episode_context.get("episode") if episode_context else None,
                    "document": episode_context.get("document") if episode_context else None,
                    "registry": registry,
                    "job": (context or {}).get("job"),
                })
        records.sort(
            key=lambda item: (
                str(item.get("source_id")),
                str(item.get("episode_id")),
                str(item["observation"].get("observation_id")),
                int(item.get("checkpoint_revision") or 0),
                str(item.get("job_id")),
            )
        )
        return records

    def accepted_observations(self, *, job_id: str | None = None) -> list[dict[str, Any]]:
        rows = self.queue.accepted_checkpoints(job_id=job_id)
        observations: list[dict[str, Any]] = []
        for checkpoint in rows:
            payload, _integrity = self._checkpoint_payload(checkpoint)
            if payload is None:
                continue
            for observation in payload.get("observations") or []:
                if not isinstance(observation, Mapping):
                    continue
                copied = dict(observation)
                provenance = dict(observation.get("provenance") or {}) if isinstance(observation.get("provenance"), Mapping) else {}
                provenance["checkpoint_revision"] = checkpoint.get("revision")
                provenance["checkpoint_id"] = checkpoint.get("checkpoint_id")
                provenance["checkpoint_job_id"] = checkpoint.get("job_id")
                copied["provenance"] = provenance
                observations.append(copied)
        return observations

    def detect_duplicates(
        self,
        *,
        job_id: str | None = None,
        persist_history: bool = True,
        near_threshold: float = 0.72,
    ) -> dict[str, Any]:
        observations = self.accepted_observations(job_id=job_id)
        history_relpath = "duplicates/history.jsonl"
        history_path = safe_join(self.state_root, *history_relpath.split("/"))
        previous_history: list[dict[str, Any]] = []
        if history_path.is_file():
            for line in history_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, Mapping):
                    previous_history.append(dict(event))
        report = detect_duplicates(
            observations,
            near_threshold=near_threshold,
            previous_history=previous_history,
            timestamp=self._now() if persist_history else None,
        )
        report["duplicate_history_persisted"] = False
        report["duplicate_history_relpath"] = history_relpath
        if persist_history:
            new_events = report.get("new_history_events") or []
            if new_events:
                lines = [json.dumps(event, ensure_ascii=False, sort_keys=True) for event in report.get("history") or []]
                atomic_write_bytes(history_path, ("\n".join(lines) + "\n").encode("utf-8"))
            report["duplicate_history_persisted"] = True
            report["duplicate_history_event_count"] = len(report.get("history") or [])
        return report

    def coverage_for_job(self, job_id: str) -> dict[str, Any]:
        job_context = self._load_job_context(job_id)
        job = job_context["job"]
        episodes = []
        for episode_id, context in sorted(job_context["episodes"].items()):
            row = context["row"]
            plan = context.get("plan")
            rows = self._accepted_rows_for_job_episode(
                job_id=job_id,
                source_id=str(job["source_id"]),
                episode_id=episode_id,
                stage=str(job.get("stage") or "research-extraction"),
            )
            groups = []
            for checkpoint in rows:
                payload, _integrity = self._checkpoint_payload(checkpoint)
                if payload is not None and isinstance(payload.get("chunk_coverage"), list):
                    groups.append({
                        "checkpoint_revision": checkpoint.get("revision"),
                        "proposal_sha256": checkpoint.get("proposal_sha256"),
                        "chunk_coverage": payload.get("chunk_coverage"),
                    })
            report = evaluate_chunk_coverage(plan, groups) if plan is not None else {
                "status": "invalid_plan",
                "complete": False,
                "total_chunks": 0,
                "covered_chunk_indices": [],
                "missing_chunk_indices": [],
                "human_verification": "not_performed",
                "reviewed": False,
            }
            episodes.append({
                "episode_id": episode_id,
                "episode_status": row.get("status"),
                "accepted_checkpoint_count": len(rows),
                "episode_completion_supported_by_coverage": bool(report.get("complete")),
                "completion_claim_conflict": row.get("status") == "completed" and not bool(report.get("complete")),
                "coverage_report": report,
            })
        return {
            "schema_version": "1.0",
            "engine_version": PIPELINE_ENGINE_VERSION,
            "job_id": job_id,
            "automated_only": True,
            "human_scholarly_verification": "not_performed",
            "reviewed": False,
            "episodes": episodes,
        }

    def validate_job(
        self,
        job_id: str,
        *,
        claim_coverage_threshold: float = 0.35,
        transcript_confirmed_speaker_ids: list[str] | None = None,
        persist_duplicate_history: bool = True,
    ) -> dict[str, Any]:
        job_context = self._load_job_context(job_id)
        job = job_context["job"]
        episode_reports = []
        for episode_id in sorted(job_context["episodes"]):
            episode_reports.append(self.validate_episode(
                job_id=job_id,
                episode_id=episode_id,
                claim_coverage_threshold=claim_coverage_threshold,
                transcript_confirmed_speaker_ids=transcript_confirmed_speaker_ids,
            ))
        job_duplicates = self.detect_duplicates(job_id=job_id, persist_history=False)
        all_duplicates = self.detect_duplicates(job_id=None, persist_history=persist_duplicate_history)
        all_structural_valid = all(report.get("structural_validity", {}).get("valid", False) for report in episode_reports)
        coverage_complete = all(report.get("coverage_report", {}).get("complete", False) for report in episode_reports)
        any_editorial = any(report.get("editorial_review_required", False) for report in episode_reports)
        report = {
            "schema_version": "1.0",
            "engine_version": PIPELINE_ENGINE_VERSION,
            "automated_only": True,
            "human_scholarly_verification": "not_performed",
            "human_scholarly_verified": False,
            "reviewed": False,
            "review_status_granted": False,
            "publication_eligibility_granted": False,
            "lexical_overlap_alone_establishes_truth": False,
            "truth_established": False,
            "job_id": job_id,
            "job_status": job.get("status"),
            "source_id": job.get("source_id"),
            "template_id": job.get("template_id"),
            "episode_count": len(episode_reports),
            "accepted_observation_count": len(self.accepted_observations(job_id=job_id)),
            "structural_validity": {"valid": bool(all_structural_valid)},
            "coverage_complete": bool(coverage_complete),
            "episodes": [
                {
                    "episode_id": report_item.get("episode_id"),
                    "episode_status": report_item.get("episode_status"),
                    "episode_completion_supported_by_coverage": report_item.get("episode_completion_supported_by_coverage"),
                    "completion_claim_conflict": report_item.get("completion_claim_conflict"),
                    "coverage_status": (report_item.get("coverage_report") or {}).get("status"),
                    "covered_chunk_indices": (report_item.get("coverage_report") or {}).get("covered_chunk_indices"),
                    "missing_chunk_indices": (report_item.get("coverage_report") or {}).get("missing_chunk_indices"),
                    "grounding_status_counts": report_item.get("grounding_status_counts"),
                    "editorial_review_required": report_item.get("editorial_review_required"),
                    "validation_report_relpath": report_item.get("validation_report_relpath"),
                    "validation_report_sha256": report_item.get("validation_report_sha256"),
                }
                for report_item in episode_reports
            ],
            "duplicate_report": job_duplicates,
            "all_source_duplicates_summary": {
                "observation_count": all_duplicates.get("observation_count"),
                "exact_duplicate_group_count": len(all_duplicates.get("exact_duplicates") or []),
                "near_duplicate_group_count": len(all_duplicates.get("near_duplicates") or []),
                "conflicting_interpretation_overlap_count": len(all_duplicates.get("conflicting_interpretation_overlaps") or []),
                "within_episode_group_count": len((all_duplicates.get("scopes") or {}).get("within_episode") or []),
                "across_episode_group_count": len((all_duplicates.get("scopes") or {}).get("across_episode") or []),
                "across_source_group_count": len((all_duplicates.get("scopes") or {}).get("across_source") or []),
                "same_speaker_group_count": len([
                    group for group in all_duplicates.get("groups") or [] if not group.get("different_speakers")
                ]),
                "different_speaker_similarity_group_count": len([
                    group for group in all_duplicates.get("groups") or [] if group.get("different_speakers")
                ]),
                "independent_attribution_preserved": True,
                "conflicting_interpretations_preserved": True,
                "auto_deleted": False,
                "auto_combined": False,
                "duplicate_history_relpath": all_duplicates.get("duplicate_history_relpath"),
            },
            "editorial_review_required": bool(any_editorial or not coverage_complete or not all_structural_valid),
            "validation_status": (
                "automated_checks_passed_not_human_reviewed"
                if coverage_complete and all_structural_valid and not any_editorial
                else "flagged_for_editorial_review"
            ),
            "flags": (
                (["coverage_incomplete"] if not coverage_complete else [])
                + (["automated_grounding_or_injection_flags_present"] if any_editorial else [])
            ),
        }
        relpath = f"validation/queue/{job_id}/job.json"
        written = self._write_report(relpath, report)
        report["validation_report_relpath"] = written["relpath"]
        report["validation_report_sha256"] = written["sha256"]
        return report


__all__ = [
    "PIPELINE_ENGINE_VERSION",
    "ResearchExtractionPipeline",
]
