"""PRI6 editorial review backend.

The review service owns pending review queues, observation inspection and
editing, immutable observation revisions, human-only decisions, source-grounding
and duplicate/conflict dispositions, filtering, revision comparison, explicit
batch approval, and append-only audit export. AI workers cannot record review
decisions or approvals.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Mapping

from . import errors as E
from .fingerprints import canonical_json, sha256_text
from .grounding import verify_observation_grounding
from .review_store import ReviewStore
from .scripture_mapping import canonicalize_scripture_reference
from .validators import validate_observation
from .workspace import ROOT, ResearchWorkspace

REVIEW_ENGINE_VERSION = "pri6-review/1.0"

REVIEW_DECISIONS = ("approved", "rejected", "changes_requested", "withheld")
GROUNDING_DISPOSITIONS = (
    "confirmed",
    "accepted_with_limitations",
    "clarification_required",
    "insufficient",
    "not_found",
    "not_applicable",
)
DUPLICATE_DISPOSITIONS = (
    "none",
    "unique",
    "retained_distinct",
    "rejected_duplicate",
    "conflict_reviewed",
    "withheld",
)
CONFLICT_DISPOSITIONS = (
    "none",
    "retained_separate",
    "qualified",
    "withheld",
)
ALLOWED_GROUNDING_FOR_APPROVAL = frozenset({"confirmed", "accepted_with_limitations", "not_applicable"})
ALLOWED_DUPLICATE_FOR_APPROVAL = frozenset({"retained_distinct", "conflict_reviewed"})
ALLOWED_CONFLICT_FOR_APPROVAL = frozenset({"retained_separate", "qualified"})
ALLOWED_GROUNDING_FOR_ELIGIBILITY = frozenset({"confirmed", "accepted_with_limitations", "not_applicable"})
ALLOWED_DUPLICATE_FOR_ELIGIBILITY = frozenset({"retained_distinct", "conflict_reviewed"})
ALLOWED_CONFLICT_FOR_ELIGIBILITY = frozenset({"retained_separate", "qualified"})
PENDING_REVIEW_STATES = frozenset({"pending", "changes_requested", "stale_approval"})
RESERVED_AI_REVIEWER_PREFIXES = (
    "ai",
    "bot",
    "worker",
    "automated",
    "system",
    "model",
    "freebuff",
)

MATERIAL_FIELDS = (
    "schema_version",
    "observation_id",
    "source_id",
    "episode_id",
    "official_source_url",
    "speaker",
    "anchor_status",
    "observation",
    "speaker_argument",
    "primary_scripture_references",
    "related_scripture_references",
    "scripture_relationships",
    "research_subjects",
    "evidence_classifications",
    "research_domain",
    "historical_cultural_context",
    "original_language_observations",
    "interpretive_qualifications",
    "competing_interpretations",
    "verified_evidence",
    "evidence_boundary_note",
    "ai_assisted",
    "ai_disclosure",
    "source_locator_text",
    "comparative_literature",
    "research_trail_relationships",
    "legacy_fields",
)
PROTECTED_FIELDS = frozenset({
    "observation_id",
    "source_id",
    "episode_id",
    "review_status",
    "reviewed_by",
    "reviewed_at",
    "editorial_disposition",
    "publication_eligibility",
    "publication_status",
    "rights",
    "provenance",
    "revision",
    "source_grounding_status",
    "duplicate_status",
    "schema_version",
})
EDITABLE_FIELDS = frozenset(MATERIAL_FIELDS) - PROTECTED_FIELDS


class ReviewError(Exception):
    """Structured PRI6 review error."""

    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            payload["details"] = self.details
        return payload


def _is_nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def observation_material_projection(observation: Mapping[str, Any]) -> dict[str, Any]:
    """Return only content fields bound to editorial approval and publication."""

    return {field: observation.get(field) for field in MATERIAL_FIELDS}


def observation_content_sha256(observation: Mapping[str, Any]) -> str:
    return sha256_text(canonical_json(observation_material_projection(observation)))


def observation_provenance_sha256(observation: Mapping[str, Any]) -> str:
    provenance = observation.get("provenance")
    return sha256_text(canonical_json(dict(provenance) if isinstance(provenance, Mapping) else {}))


def diff_observation_content(left: Mapping[str, Any], right: Mapping[str, Any]) -> dict[str, Any]:
    left_projection = observation_material_projection(left)
    right_projection = observation_material_projection(right)
    changed = [
        field
        for field in MATERIAL_FIELDS
        if left_projection.get(field) != right_projection.get(field)
    ]
    return {
        "changed_fields": changed,
        "material_changed": bool(changed),
        "from_content_sha256": observation_content_sha256(left),
        "to_content_sha256": observation_content_sha256(right),
        "from_provenance_sha256": observation_provenance_sha256(left),
        "to_provenance_sha256": observation_provenance_sha256(right),
    }


class EditorialReviewService:
    """Reusable editorial review backend over accepted PRI5 observations."""

    def __init__(
        self,
        *,
        root: Path | str = ROOT,
        state_dir: Path | str | None = None,
        registry_path: Path | str | None = None,
        clock: Any = None,
    ) -> None:
        self.workspace = ResearchWorkspace(
            root=root,
            state_dir=state_dir,
            registry_path=registry_path,
            clock=clock,
        )
        self.root = self.workspace.root
        self.state_root = self.workspace.state_root
        self.clock = clock
        self.store = ReviewStore(self.state_root, clock=clock)
        self._records_cache: list[dict[str, Any]] | None = None
        self._record_map_cache: dict[str, dict[str, Any]] | None = None
        self._duplicates_cache: tuple[dict[str, Any], dict[tuple[str, str, str], dict[str, Any]]] | None = None

    # ------------------------------------------------------------------
    # Human reviewer guard and helpers

    def _require_human(self, reviewer_id: Any, actor_kind: Any, action: str) -> str:
        if actor_kind != "human":
            raise ReviewError(
                E.REVIEW_HUMAN_REVIEWER_REQUIRED,
                "Only a human reviewer can perform editorial review actions.",
                action=action,
                actor_kind=actor_kind,
            )
        if not _is_nonempty_str(reviewer_id):
            raise ReviewError(
                E.REVIEW_REVIEWER_REQUIRED,
                "A non-empty human reviewer identity is required.",
                action=action,
            )
        cleaned = str(reviewer_id).strip()
        lowered = cleaned.casefold()
        if lowered in {"ai", "bot", "worker", "system", "automated", "model", "freebuff"} or any(
            lowered.startswith(f"{prefix}-") or lowered.startswith(f"{prefix}_") or lowered.startswith(f"{prefix} ")
            for prefix in RESERVED_AI_REVIEWER_PREFIXES
        ):
            raise ReviewError(
                E.REVIEW_HUMAN_REVIEWER_REQUIRED,
                "AI, worker, and automated identities cannot perform editorial review actions.",
                action=action,
                reviewer_id=cleaned,
            )
        return cleaned

    def _sync_records(self, *, job_id: str | None = None, source_id: str | None = None) -> list[dict[str, Any]]:
        return self.workspace.accepted_observation_records(job_id=job_id, source_id=source_id)

    def _records(self) -> list[dict[str, Any]]:
        if self._records_cache is None:
            self._records_cache = self._sync_records()
        return self._records_cache

    def _record_for(self, observation_id: str) -> dict[str, Any] | None:
        if self._record_map_cache is None:
            mapping: dict[str, dict[str, Any]] = {}
            for record in self._records():
                observation = record.get("observation") or {}
                observation_id_value = observation.get("observation_id")
                if isinstance(observation_id_value, str):
                    mapping[observation_id_value] = record
            self._record_map_cache = mapping
        return self._record_map_cache.get(str(observation_id))

    def _grounding_for(self, record: Mapping[str, Any] | None, observation: Mapping[str, Any]) -> dict[str, Any]:
        if not record or not record.get("document") or not record.get("source") or not record.get("episode"):
            return {
                "automated_grounding_status": "unverified",
                "flags": ["missing_grounding_context"],
                "issues": [],
                "relationship_checks": [],
                "untrusted_instruction_candidates": [],
                "lexical_overlap_alone_establishes_truth": False,
                "truth_established": False,
                "reviewed": False,
                "publication_eligibility_granted": False,
            }
        try:
            return verify_observation_grounding(
                observation,
                document=record["document"],
                source=record["source"],
                episode=record["episode"],
                validate_structure=False,
            )
        except Exception as exc:  # pragma: no cover - defensive boundary
            return {
                "automated_grounding_status": "insufficient",
                "flags": [f"grounding_error:{type(exc).__name__}"],
                "issues": [],
                "relationship_checks": [],
                "untrusted_instruction_candidates": [],
                "lexical_overlap_alone_establishes_truth": False,
                "truth_established": False,
                "reviewed": False,
                "publication_eligibility_granted": False,
            }

    def duplicates_report(self) -> dict[str, Any]:
        report, _index = self._duplicates_index()
        return report

    def _duplicates_index(self) -> tuple[dict[str, Any], dict[tuple[str, str, str], dict[str, Any]]]:
        if self._duplicates_cache is None:
            from .duplicates import detect_duplicates

            observations = [
                dict(row["observation"])
                for row in self.store.latest_revisions()
            ]
            report = detect_duplicates(observations)
            index: dict[tuple[str, str, str], dict[str, Any]] = {}
            for group in report.get("groups") or []:
                if not isinstance(group, Mapping):
                    continue
                group_id = str(group.get("group_id") or "")
                conflicting = bool(group.get("conflicting_interpretations"))
                for member in group.get("members") or []:
                    if not isinstance(member, Mapping):
                        continue
                    key = (
                        str(member.get("source_id") or ""),
                        str(member.get("episode_id") or ""),
                        str(member.get("observation_id") or ""),
                    )
                    entry = index.setdefault(key, {
                        "duplicate_group_ids": [],
                        "conflict_group_ids": [],
                        "groups": [],
                    })
                    entry["groups"].append({
                        "group_id": group_id,
                        "kind": group.get("kind"),
                        "scope": group.get("scope"),
                        "conflicting_interpretations": conflicting,
                        "different_speakers": bool(group.get("different_speakers")),
                        "action": group.get("action"),
                    })
                    if conflicting:
                        entry["conflict_group_ids"].append(group_id)
                    else:
                        entry["duplicate_group_ids"].append(group_id)
            self._duplicates_cache = (report, index)
        return self._duplicates_cache

    def _duplicate_signals(self, source_id: str, episode_id: str, observation_id: str) -> dict[str, Any]:
        _report, index = self._duplicates_index()
        entry = index.get((source_id, episode_id, observation_id))
        if entry is None:
            return {
                "duplicate_signal": False,
                "conflict_signal": False,
                "duplicate_group_ids": [],
                "conflict_group_ids": [],
                "groups": [],
            }
        return {
            "duplicate_signal": bool(entry["duplicate_group_ids"]),
            "conflict_signal": bool(entry["conflict_group_ids"]),
            "duplicate_group_ids": list(dict.fromkeys(entry["duplicate_group_ids"])),
            "conflict_group_ids": list(dict.fromkeys(entry["conflict_group_ids"])),
            "groups": list(entry["groups"]),
        }

    @staticmethod
    def _binding_for(decision: Mapping[str, Any] | None, revision_row: Mapping[str, Any]) -> dict[str, Any]:
        if decision is None:
            return {
                "binding_valid": False,
                "reviewer_is_human": False,
                "stale_revision": False,
                "stale_content": False,
                "stale_provenance": False,
                "staleness_reasons": [],
            }
        stale_revision = int(decision.get("revision") or 0) != int(revision_row.get("revision") or 0)
        stale_content = str(decision.get("content_sha256") or "") != str(revision_row.get("content_sha256") or "")
        stale_provenance = str(decision.get("provenance_sha256") or "") != str(revision_row.get("provenance_sha256") or "")
        reasons: list[str] = []
        if stale_revision:
            reasons.append("revision_changed")
        if stale_content:
            reasons.append("content_changed")
        if stale_provenance:
            reasons.append("provenance_changed")
        return {
            "binding_valid": not reasons,
            "reviewer_is_human": decision.get("actor_kind") == "human",
            "stale_revision": stale_revision,
            "stale_content": stale_content,
            "stale_provenance": stale_provenance,
            "staleness_reasons": reasons,
        }

    def _review_state(self, decision: Mapping[str, Any] | None, revision_row: Mapping[str, Any]) -> dict[str, Any]:
        binding = self._binding_for(decision, revision_row)
        if decision is None:
            state = "pending"
        elif decision.get("decision") == "approved":
            state = "approved" if binding["binding_valid"] and binding["reviewer_is_human"] else "stale_approval"
        else:
            state = str(decision.get("decision") or "pending")
        return {
            "review_state": state,
            "approval_binding_valid": bool(
                decision is not None
                and decision.get("decision") == "approved"
                and binding["binding_valid"]
                and binding["reviewer_is_human"]
            ),
            "binding": binding,
        }

    @staticmethod
    def _decision_public(decision: Mapping[str, Any] | None) -> dict[str, Any] | None:
        if decision is None:
            return None
        return dict(decision)

    # ------------------------------------------------------------------
    # Revision synchronization and inspection

    def sync_observations(
        self,
        *,
        job_id: str | None = None,
        source_id: str | None = None,
    ) -> dict[str, Any]:
        records = self._sync_records(job_id=job_id, source_id=source_id)
        created: list[dict[str, Any]] = []
        existing = 0
        observations_seen: set[str] = set()
        for record in records:
            observation = dict(record.get("observation") or {})
            observation_id = str(observation.get("observation_id") or "")
            if not observation_id:
                continue
            observations_seen.add(observation_id)
            content_sha = observation_content_sha256(observation)
            provenance_sha = observation_provenance_sha256(observation)
            latest = self.store.latest_revision(observation_id)
            if (
                latest is not None
                and latest.get("content_sha256") == content_sha
                and latest.get("provenance_sha256") == provenance_sha
            ):
                existing += 1
                continue
            # An editorial revision may supersede the latest extraction revision.
            # Re-syncing the same accepted checkpoint must not clobber that edit;
            # only a genuinely new accepted observation content creates a revision.
            if latest is not None and any(
                row.get("content_sha256") == content_sha
                and row.get("provenance_sha256") == provenance_sha
                for row in self.store.revisions_for(observation_id)
            ):
                existing += 1
                continue
            new_revision = int(latest.get("revision") or 0) + 1 if latest is not None else 1
            stored_observation = copy.deepcopy(observation)
            stored_observation["revision"] = new_revision
            timestamp = self.store.now()
            parent_revision = int(latest.get("revision")) if latest is not None else None
            change_reason = (
                "accepted checkpoint observation"
                if latest is None
                else "changed accepted observation revision"
            )
            self.store.insert_revision(
                observation=stored_observation,
                revision=new_revision,
                parent_revision=parent_revision,
                content_sha256=content_sha,
                provenance_sha256=provenance_sha,
                created_by="extraction-worker",
                actor_kind="automated",
                change_reason=change_reason,
                timestamp=timestamp,
            )
            audit = self.store.insert_audit(
                actor="extraction-worker",
                actor_kind="automated",
                action="observation_revision_recorded",
                observation_id=observation_id,
                source_id=str(stored_observation.get("source_id")),
                episode_id=str(stored_observation.get("episode_id")),
                revision=new_revision,
                details={
                    "content_sha256": content_sha,
                    "provenance_sha256": provenance_sha,
                    "parent_revision": parent_revision,
                    "job_id": record.get("job_id"),
                    "checkpoint_id": record.get("checkpoint_id"),
                },
                timestamp=timestamp,
            )
            if latest is not None:
                latest_decision = self.store.latest_decision(observation_id)
                if latest_decision is not None and latest_decision.get("decision") == "approved":
                    self.store.insert_audit(
                        actor="system-revision-check",
                        actor_kind="automated",
                        action="approval_invalidated_by_revision",
                        observation_id=observation_id,
                        source_id=str(stored_observation.get("source_id")),
                        episode_id=str(stored_observation.get("episode_id")),
                        revision=new_revision,
                        details={
                            "previous_decision_id": latest_decision.get("decision_id"),
                            "previous_revision": latest_decision.get("revision"),
                            "new_revision": new_revision,
                            "reason": "material_revision_changed",
                        },
                        timestamp=timestamp,
                    )
            created.append({
                "observation_id": observation_id,
                "revision": new_revision,
                "content_sha256": content_sha,
                "provenance_sha256": provenance_sha,
                "audit_event_id": audit.get("event_id"),
            })
        self._records_cache = None
        self._record_map_cache = None
        self._duplicates_cache = None
        return {
            "schema_version": "1.0",
            "engine_version": REVIEW_ENGINE_VERSION,
            "observations_seen": len(observations_seen),
            "revisions_created": len(created),
            "observations_already_current": existing,
            "created_revisions": created,
        }

    def inspect_observation(self, observation_id: str, *, revision: int | None = None) -> dict[str, Any]:
        latest = self.store.latest_revision(observation_id)
        if latest is None:
            raise ReviewError(E.REVIEW_OBSERVATION_UNKNOWN, "Unknown observation_id.", observation_id=observation_id)
        selected = latest if revision is None else self.store.get_revision(observation_id, revision)
        if selected is None:
            raise ReviewError(
                E.REVIEW_REVISION_UNKNOWN,
                "Requested observation revision does not exist.",
                observation_id=observation_id,
                revision=revision,
            )
        observation = selected["observation"]
        record = self._record_for(observation_id)
        grounding = self._grounding_for(record, observation)
        signals = self._duplicate_signals(
            str(observation.get("source_id")),
            str(observation.get("episode_id")),
            observation_id,
        )
        decisions = self.store.decisions_for(observation_id)
        latest_decision = decisions[-1] if decisions else None
        state = self._review_state(latest_decision, latest)
        source = record.get("source") if record else None
        episode = record.get("episode") if record else None
        revisions = [
            {
                "revision": row["revision"],
                "parent_revision": row["parent_revision"],
                "content_sha256": row["content_sha256"],
                "provenance_sha256": row["provenance_sha256"],
                "created_at": row["created_at"],
                "created_by": row["created_by"],
                "actor_kind": row["actor_kind"],
                "change_reason": row["change_reason"],
            }
            for row in self.store.revisions_for(observation_id)
        ]
        return {
            "schema_version": "1.0",
            "engine_version": REVIEW_ENGINE_VERSION,
            "observation_id": observation_id,
            "source_id": observation.get("source_id"),
            "episode_id": observation.get("episode_id"),
            "episode_title": episode.get("title") if isinstance(episode, Mapping) else None,
            "source_name": (
                (source.get("podcast") or {}).get("name")
                if isinstance(source, Mapping) and isinstance(source.get("podcast"), Mapping)
                else None
            ),
            "revision": selected["revision"],
            "parent_revision": selected["parent_revision"],
            "content_sha256": selected["content_sha256"],
            "provenance_sha256": selected["provenance_sha256"],
            "observation": observation,
            "revisions": revisions,
            "decisions": decisions,
            "current_decision": self._decision_public(latest_decision),
            "selected_revision_decision": self._decision_public(
                next((item for item in reversed(decisions) if item.get("revision") == selected["revision"]), None)
            ),
            "review_state": state["review_state"],
            "approval_binding_valid": state["approval_binding_valid"],
            "binding": state["binding"],
            "reviewer_identity_present": bool(latest_decision and _is_nonempty_str(latest_decision.get("reviewer_id"))),
            "reviewed_at": latest_decision.get("decided_at") if latest_decision else None,
            "review_notes": latest_decision.get("notes") if latest_decision else None,
            "grounding": {
                "automated_grounding_status": grounding.get("automated_grounding_status"),
                "flags": list(grounding.get("flags") or []),
                "issues": list(grounding.get("issues") or []),
                "relationship_checks": list(grounding.get("relationship_checks") or []),
                "untrusted_instruction_candidates": list(grounding.get("untrusted_instruction_candidates") or []),
                "reviewed": False,
                "publication_eligibility_granted": False,
                "lexical_overlap_alone_establishes_truth": False,
                "truth_established": False,
            },
            "duplicate_signals": signals,
            "audit_history": self.store.audit_events(observation_id=observation_id),
        }

    # ------------------------------------------------------------------
    # Filtering and pending review queue

    def list_observations(
        self,
        *,
        source_id: str | None = None,
        episode_id: str | None = None,
        scripture_reference: str | None = None,
        research_subject: str | None = None,
        verification_status: str | None = None,
        review_state: str | None = None,
        pending_only: bool = False,
        sync: bool = True,
    ) -> dict[str, Any]:
        if sync:
            self.sync_observations()
        canonical_reference = None
        if scripture_reference:
            parsed = canonicalize_scripture_reference(scripture_reference)
            canonical_reference = parsed.canonical if parsed is not None else scripture_reference
        items: list[dict[str, Any]] = []
        latest_revisions = self.store.latest_revisions()
        latest_decisions = self.store.latest_decisions()
        for revision_row in latest_revisions:
            observation = revision_row["observation"]
            observation_id = str(revision_row["observation_id"])
            if source_id and observation.get("source_id") != source_id:
                continue
            if episode_id and observation.get("episode_id") != episode_id:
                continue
            if canonical_reference:
                references: set[str] = set()
                for field in ("primary_scripture_references", "related_scripture_references"):
                    references.update(str(item) for item in (observation.get(field) or []))
                for relationship in observation.get("scripture_relationships") or []:
                    if isinstance(relationship, Mapping) and relationship.get("reference"):
                        references.add(str(relationship["reference"]))
                if canonical_reference not in references:
                    continue
            if research_subject and research_subject not in (observation.get("research_subjects") or []):
                continue
            record = self._record_for(observation_id)
            grounding = self._grounding_for(record, observation)
            automated_status = str(grounding.get("automated_grounding_status") or "unverified")
            decision = latest_decisions.get(observation_id)
            state = self._review_state(decision, revision_row)
            effective_review_state = state["review_state"]
            if verification_status:
                if (
                    automated_status != verification_status
                    and observation.get("source_grounding_status") != verification_status
                ):
                    continue
            if review_state and effective_review_state != review_state:
                continue
            if pending_only and effective_review_state not in PENDING_REVIEW_STATES:
                continue
            signals = self._duplicate_signals(
                str(observation.get("source_id")),
                str(observation.get("episode_id")),
                observation_id,
            )
            episode = record.get("episode") if record else None
            items.append({
                "observation_id": observation_id,
                "source_id": observation.get("source_id"),
                "episode_id": observation.get("episode_id"),
                "episode_title": episode.get("title") if isinstance(episode, Mapping) else None,
                "revision": revision_row["revision"],
                "content_sha256": revision_row["content_sha256"],
                "provenance_sha256": revision_row["provenance_sha256"],
                "observation": observation,
                "observation_preview": observation.get("observation"),
                "speaker": observation.get("speaker"),
                "primary_scripture_references": list(observation.get("primary_scripture_references") or []),
                "related_scripture_references": list(observation.get("related_scripture_references") or []),
                "research_subjects": list(observation.get("research_subjects") or []),
                "evidence_classifications": list(observation.get("evidence_classifications") or []),
                "automated_grounding_status": automated_status,
                "grounding_flags": list(grounding.get("flags") or []),
                "stored_source_grounding_status": observation.get("source_grounding_status"),
                "review_state": effective_review_state,
                "approval_binding_valid": state["approval_binding_valid"],
                "binding": state["binding"],
                "current_decision": self._decision_public(decision),
                "dispositions": {
                    "grounding": decision.get("grounding_disposition") if decision else None,
                    "duplicate": decision.get("duplicate_disposition") if decision else None,
                    "conflict": decision.get("conflict_disposition") if decision else None,
                },
                "duplicate_signals": signals,
                "requires_editorial_review": effective_review_state in PENDING_REVIEW_STATES,
            })
        items.sort(key=lambda item: (
            str(item.get("source_id") or ""),
            str(item.get("episode_id") or ""),
            str(item.get("observation_id") or ""),
        ))
        counts: dict[str, int] = {}
        for item in items:
            state_name = str(item["review_state"])
            counts[state_name] = counts.get(state_name, 0) + 1
        return {
            "schema_version": "1.0",
            "engine_version": REVIEW_ENGINE_VERSION,
            "filters": {
                "source_id": source_id,
                "episode_id": episode_id,
                "scripture_reference": scripture_reference,
                "canonical_scripture_reference": canonical_reference,
                "research_subject": research_subject,
                "verification_status": verification_status,
                "review_state": review_state,
                "pending_only": bool(pending_only),
            },
            "count": len(items),
            "counts_by_review_state": dict(sorted(counts.items())),
            "pending_count": sum(1 for item in items if item["review_state"] in PENDING_REVIEW_STATES),
            "items": items,
            "reviewed": False,
            "publication_eligibility_granted": False,
        }

    def pending_review_queue(self, **filters: Any) -> dict[str, Any]:
        filters["pending_only"] = True
        return self.list_observations(**filters)

    def review_queue(self, **filters: Any) -> dict[str, Any]:
        return self.list_observations(**filters)

    # ------------------------------------------------------------------
    # Editing and revision comparison

    def edit_observation(
        self,
        observation_id: str,
        changes: Mapping[str, Any],
        *,
        reviewer_id: str,
        reason: str,
        actor_kind: str = "human",
        notes: str = "",
    ) -> dict[str, Any]:
        reviewer = self._require_human(reviewer_id, actor_kind, "edit_observation")
        if not isinstance(changes, Mapping) or not changes:
            raise ReviewError(E.REVIEW_EDIT_INVALID, "Edit changes must be a non-empty object.")
        if not _is_nonempty_str(reason):
            raise ReviewError(E.REVIEW_EDIT_INVALID, "An edit reason is required.")
        for field in changes:
            if field in PROTECTED_FIELDS:
                raise ReviewError(
                    E.REVIEW_EDIT_PROTECTED_FIELD,
                    "Protected review, rights, provenance, or identity fields cannot be edited directly.",
                    field=field,
                )
            if field not in EDITABLE_FIELDS:
                raise ReviewError(
                    E.REVIEW_EDIT_UNKNOWN_FIELD,
                    "Field is not an editable observation content field.",
                    field=field,
                )
        latest = self.store.latest_revision(observation_id)
        if latest is None:
            raise ReviewError(E.REVIEW_OBSERVATION_UNKNOWN, "Unknown observation_id.", observation_id=observation_id)
        current = latest["observation"]
        updated = copy.deepcopy(current)
        for field, value in changes.items():
            updated[field] = copy.deepcopy(value)
        new_revision = int(latest["revision"]) + 1
        updated["revision"] = new_revision
        updated["review_status"] = "draft"
        updated["editorial_disposition"] = "pending"
        updated["publication_eligibility"] = "ineligible"
        updated["publication_status"] = "draft"
        updated.pop("reviewed_by", None)
        updated.pop("reviewed_at", None)
        record = self._record_for(observation_id)
        source = record.get("source") if record else None
        episode = record.get("episode") if record else None
        if source is None or episode is None:
            raise ReviewError(
                E.REVIEW_EDIT_INVALID,
                "Observation source or episode context is unavailable for validation.",
                observation_id=observation_id,
            )
        errors = validate_observation(
            updated,
            source=source,
            episode=episode,
            path="observation",
            base_dir=self.root,
        )
        if errors:
            raise ReviewError(
                E.REVIEW_EDIT_INVALID,
                "Edited observation failed structural validation.",
                observation_id=observation_id,
                errors=errors,
            )
        content_sha = observation_content_sha256(updated)
        provenance_sha = observation_provenance_sha256(updated)
        if content_sha == latest["content_sha256"] and provenance_sha == latest["provenance_sha256"]:
            return {
                "schema_version": "1.0",
                "engine_version": REVIEW_ENGINE_VERSION,
                "observation_id": observation_id,
                "changed": False,
                "revision": latest["revision"],
                "content_sha256": content_sha,
                "provenance_sha256": provenance_sha,
                "changed_fields": [],
                "approval_invalidated": False,
            }
        diff = diff_observation_content(current, updated)
        timestamp = self.store.now()
        self.store.insert_revision(
            observation=updated,
            revision=new_revision,
            parent_revision=int(latest["revision"]),
            content_sha256=content_sha,
            provenance_sha256=provenance_sha,
            created_by=reviewer,
            actor_kind="human",
            change_reason=str(reason).strip(),
            timestamp=timestamp,
        )
        self.store.insert_audit(
            actor=reviewer,
            actor_kind="human",
            action="observation_edited",
            observation_id=observation_id,
            source_id=str(updated.get("source_id")),
            episode_id=str(updated.get("episode_id")),
            revision=new_revision,
            details={
                "previous_revision": int(latest["revision"]),
                "previous_content_sha256": latest["content_sha256"],
                "content_sha256": content_sha,
                "changed_fields": diff["changed_fields"],
                "reason": str(reason).strip(),
                "notes": notes or "",
            },
            timestamp=timestamp,
        )
        previous_decision = self.store.latest_decision(observation_id)
        approval_invalidated = bool(
            previous_decision is not None and previous_decision.get("decision") == "approved"
        )
        if approval_invalidated:
            self.store.insert_audit(
                actor=reviewer,
                actor_kind="human",
                action="approval_invalidated_by_revision",
                observation_id=observation_id,
                source_id=str(updated.get("source_id")),
                episode_id=str(updated.get("episode_id")),
                revision=new_revision,
                details={
                    "previous_decision_id": previous_decision.get("decision_id") if previous_decision else None,
                    "previous_revision": int(latest["revision"]),
                    "new_revision": new_revision,
                    "reason": "material_observation_edit",
                    "changed_fields": diff["changed_fields"],
                },
                timestamp=timestamp,
            )
        self._records_cache = None
        self._record_map_cache = None
        self._duplicates_cache = None
        return {
            "schema_version": "1.0",
            "engine_version": REVIEW_ENGINE_VERSION,
            "observation_id": observation_id,
            "changed": True,
            "previous_revision": int(latest["revision"]),
            "revision": new_revision,
            "content_sha256": content_sha,
            "provenance_sha256": provenance_sha,
            "changed_fields": diff["changed_fields"],
            "approval_invalidated": approval_invalidated,
            "review_state": "stale_approval" if approval_invalidated else "pending",
            "notes": notes or "",
        }

    def compare_revisions(
        self,
        observation_id: str,
        from_revision: int,
        to_revision: int,
    ) -> dict[str, Any]:
        left = self.store.get_revision(observation_id, from_revision)
        right = self.store.get_revision(observation_id, to_revision)
        if left is None or right is None:
            raise ReviewError(
                E.REVIEW_REVISION_UNKNOWN,
                "Requested revision does not exist.",
                observation_id=observation_id,
                from_revision=from_revision,
                to_revision=to_revision,
            )
        diff = diff_observation_content(left["observation"], right["observation"])
        return {
            "schema_version": "1.0",
            "engine_version": REVIEW_ENGINE_VERSION,
            "observation_id": observation_id,
            "from_revision": int(from_revision),
            "to_revision": int(to_revision),
            "from_created_at": left["created_at"],
            "to_created_at": right["created_at"],
            "from_created_by": left["created_by"],
            "to_created_by": right["created_by"],
            "from_change_reason": left["change_reason"],
            "to_change_reason": right["change_reason"],
            **diff,
            "approval_invalidated": bool(
                diff["material_changed"]
                or diff["from_provenance_sha256"] != diff["to_provenance_sha256"]
            ),
        }

    # ------------------------------------------------------------------
    # Decisions and batch approval

    def record_decision(
        self,
        observation_id: str,
        decision: str,
        *,
        reviewer_id: str,
        notes: str = "",
        actor_kind: str = "human",
        grounding_disposition: str | None = None,
        duplicate_disposition: str | None = None,
        conflict_disposition: str | None = None,
        review_label: str | None = None,
    ) -> dict[str, Any]:
        reviewer = self._require_human(reviewer_id, actor_kind, "record_decision")
        if decision not in REVIEW_DECISIONS:
            raise ReviewError(
                E.REVIEW_DECISION_INVALID,
                "Unknown editorial decision.",
                decision=decision,
                allowed=list(REVIEW_DECISIONS),
            )
        if decision in {"rejected", "changes_requested", "withheld"} and not _is_nonempty_str(notes):
            raise ReviewError(
                E.REVIEW_DECISION_NOTES_REQUIRED,
                "Rejected, changes-requested, and withheld decisions require review notes.",
                decision=decision,
            )
        if notes is not None and not isinstance(notes, str):
            raise ReviewError(E.REVIEW_DECISION_INVALID, "Review notes must be a string.")
        if grounding_disposition is not None and grounding_disposition not in GROUNDING_DISPOSITIONS:
            raise ReviewError(E.REVIEW_DISPOSITION_INVALID, "Unknown grounding disposition.", value=grounding_disposition)
        if duplicate_disposition is not None and duplicate_disposition not in DUPLICATE_DISPOSITIONS:
            raise ReviewError(E.REVIEW_DISPOSITION_INVALID, "Unknown duplicate disposition.", value=duplicate_disposition)
        if conflict_disposition is not None and conflict_disposition not in CONFLICT_DISPOSITIONS:
            raise ReviewError(E.REVIEW_DISPOSITION_INVALID, "Unknown conflict disposition.", value=conflict_disposition)
        latest = self.store.latest_revision(observation_id)
        if latest is None:
            raise ReviewError(E.REVIEW_OBSERVATION_UNKNOWN, "Unknown observation_id.", observation_id=observation_id)
        latest_decision = self.store.latest_decision(observation_id)
        timestamp = self.store.now()
        record = self.store.insert_decision(
            observation_id=observation_id,
            source_id=str(latest["source_id"]),
            episode_id=str(latest["observation"].get("episode_id")),
            revision=int(latest["revision"]),
            content_sha256=str(latest["content_sha256"]),
            provenance_sha256=str(latest["provenance_sha256"]),
            decision=decision,
            reviewer_id=reviewer,
            actor_kind="human",
            decided_at=timestamp,
            notes=(notes or "").strip(),
            grounding_disposition=grounding_disposition,
            duplicate_disposition=duplicate_disposition,
            conflict_disposition=conflict_disposition,
            review_label=review_label,
            previous_decision_id=latest_decision.get("decision_id") if latest_decision else None,
        )
        audit = self.store.insert_audit(
            actor=reviewer,
            actor_kind="human",
            action="review_decision_recorded",
            observation_id=observation_id,
            source_id=str(latest["source_id"]),
            episode_id=str(latest["observation"].get("episode_id")),
            revision=int(latest["revision"]),
            details={
                "decision_id": record.get("decision_id"),
                "decision": decision,
                "notes": (notes or "").strip(),
                "grounding_disposition": grounding_disposition,
                "duplicate_disposition": duplicate_disposition,
                "conflict_disposition": conflict_disposition,
                "review_label": review_label,
                "revision": int(latest["revision"]),
                "content_sha256": latest["content_sha256"],
                "provenance_sha256": latest["provenance_sha256"],
                "previous_decision_id": latest_decision.get("decision_id") if latest_decision else None,
            },
            timestamp=timestamp,
        )
        state = self._review_state(record, latest)
        return {
            **record,
            "schema_version": "1.0",
            "engine_version": REVIEW_ENGINE_VERSION,
            "review_state": state["review_state"],
            "approval_binding_valid": state["approval_binding_valid"],
            "binding": state["binding"],
            "audit_event_id": audit.get("event_id"),
        }

    def _approval_preconditions(
        self,
        observation_id: str,
        *,
        grounding_disposition: str | None,
        duplicate_disposition: str | None,
        conflict_disposition: str | None,
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        latest = self.store.latest_revision(observation_id)
        if latest is None:
            return None, [{"code": E.REVIEW_OBSERVATION_UNKNOWN, "message": "Unknown observation_id."}]
        reasons: list[dict[str, Any]] = []
        observation = latest["observation"]
        latest_decision = self.store.latest_decision(observation_id)
        if latest_decision is not None and latest_decision.get("decision") in {"rejected", "withheld"}:
            if (
                int(latest_decision.get("revision") or 0) == int(latest["revision"])
                and latest_decision.get("content_sha256") == latest["content_sha256"]
            ):
                reasons.append({
                    "code": E.ELIGIBILITY_APPROVAL_STATE_NOT_APPROVED,
                    "message": "Observation was rejected or withheld at this revision.",
                    "decision": latest_decision.get("decision"),
                })
        record = self._record_for(observation_id)
        source = record.get("source") if record else None
        episode = record.get("episode") if record else None
        if source is None or episode is None:
            reasons.append({
                "code": E.ELIGIBILITY_OBSERVATION_INVALID,
                "message": "Observation source or episode context is missing.",
            })
        else:
            errors = validate_observation(
                observation,
                source=source,
                episode=episode,
                path="observation",
                base_dir=self.root,
            )
            if errors:
                reasons.append({
                    "code": E.ELIGIBILITY_OBSERVATION_INVALID,
                    "message": "Observation failed structural validation.",
                    "errors": errors,
                })
        anchor_status = observation.get("anchor_status")
        if anchor_status in {"general_research", "withheld_no_supported_passage"}:
            reasons.append({
                "code": E.ELIGIBILITY_UNANCHORED_RECORD_WITHHELD,
                "message": "General-research or unanchored drafts stay withheld from publication.",
                "anchor_status": anchor_status,
            })
        speaker = observation.get("speaker") if isinstance(observation.get("speaker"), Mapping) else {}
        if speaker.get("attribution_status") == "unconfirmed":
            reasons.append({
                "code": E.ELIGIBILITY_SPEAKER_UNCONFIRMED,
                "message": "Speaker attribution is unconfirmed.",
            })
        grounding = self._grounding_for(record, observation)
        automated_status = str(grounding.get("automated_grounding_status") or "unverified")
        if automated_status not in {"confirmed", "not_applicable"}:
            if grounding_disposition is None:
                reasons.append({
                    "code": E.ELIGIBILITY_GROUNDING_DISPOSITION_MISSING,
                    "message": "Automated grounding is not confirmed and no reviewer grounding disposition was recorded.",
                    "automated_grounding_status": automated_status,
                })
            elif grounding_disposition not in ALLOWED_GROUNDING_FOR_APPROVAL:
                reasons.append({
                    "code": E.ELIGIBILITY_GROUNDING_DISPOSITION_BLOCKING,
                    "message": "Recorded grounding disposition does not permit approval.",
                    "automated_grounding_status": automated_status,
                    "grounding_disposition": grounding_disposition,
                })
        signals = self._duplicate_signals(
            str(observation.get("source_id")),
            str(observation.get("episode_id")),
            observation_id,
        )
        if signals["duplicate_signal"]:
            if duplicate_disposition is None:
                reasons.append({
                    "code": E.ELIGIBILITY_DUPLICATE_DISPOSITION_MISSING,
                    "message": "Duplicate candidate requires an explicit duplicate disposition.",
                })
            elif duplicate_disposition not in ALLOWED_DUPLICATE_FOR_APPROVAL:
                reasons.append({
                    "code": E.ELIGIBILITY_DUPLICATE_UNRESOLVED,
                    "message": "Duplicate disposition does not permit approval.",
                    "duplicate_disposition": duplicate_disposition,
                })
        if signals["conflict_signal"]:
            if conflict_disposition is None:
                reasons.append({
                    "code": E.ELIGIBILITY_CONFLICT_DISPOSITION_MISSING,
                    "message": "Conflicting interpretation overlap requires an explicit conflict disposition.",
                })
            elif conflict_disposition not in ALLOWED_CONFLICT_FOR_APPROVAL:
                reasons.append({
                    "code": E.ELIGIBILITY_CONFLICT_UNRESOLVED,
                    "message": "Conflict disposition does not permit approval.",
                    "conflict_disposition": conflict_disposition,
                })
        return latest, reasons

    def batch_approve(
        self,
        observation_ids: list[str],
        *,
        reviewer_id: str,
        notes: str = "",
        actor_kind: str = "human",
        grounding_disposition: str | None = None,
        duplicate_disposition: str | None = None,
        conflict_disposition: str | None = None,
        dispositions_by_id: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        reviewer = self._require_human(reviewer_id, actor_kind, "batch_approve")
        if not isinstance(observation_ids, list) or not observation_ids:
            raise ReviewError(E.REVIEW_BATCH_EMPTY, "Batch approval requires at least one selected observation_id.")
        selected: list[str] = []
        for item in observation_ids:
            if not isinstance(item, str) or not item.strip():
                raise ReviewError(E.REVIEW_OBSERVATION_UNKNOWN, "Selected observation_id must be a non-empty string.")
            if item not in selected:
                selected.append(item)
        per_id = dict(dispositions_by_id or {})
        results: list[dict[str, Any]] = []
        approved_ids: list[str] = []
        blocked_ids: list[str] = []
        for observation_id in selected:
            overrides = per_id.get(observation_id) if isinstance(per_id.get(observation_id), Mapping) else {}
            item_grounding = overrides.get("grounding_disposition", grounding_disposition)
            item_duplicate = overrides.get("duplicate_disposition", duplicate_disposition)
            item_conflict = overrides.get("conflict_disposition", conflict_disposition)
            item_notes = str(overrides.get("notes", notes) or "")
            latest, reasons = self._approval_preconditions(
                observation_id,
                grounding_disposition=item_grounding,
                duplicate_disposition=item_duplicate,
                conflict_disposition=item_conflict,
            )
            if reasons:
                blocked_ids.append(observation_id)
                results.append({
                    "observation_id": observation_id,
                    "status": "blocked",
                    "revision": latest.get("revision") if latest else None,
                    "content_sha256": latest.get("content_sha256") if latest else None,
                    "reason_codes": sorted({str(reason["code"]) for reason in reasons}),
                    "reasons": reasons,
                })
                continue
            decision = self.record_decision(
                observation_id,
                "approved",
                reviewer_id=reviewer,
                notes=item_notes,
                actor_kind="human",
                grounding_disposition=item_grounding,
                duplicate_disposition=item_duplicate,
                conflict_disposition=item_conflict,
            )
            approved_ids.append(observation_id)
            results.append({
                "observation_id": observation_id,
                "status": "approved",
                "revision": decision.get("revision"),
                "content_sha256": decision.get("content_sha256"),
                "review_state": decision.get("review_state"),
                "decision_id": decision.get("decision_id"),
                "reason_codes": [],
                "reasons": [],
            })
        return {
            "schema_version": "1.0",
            "engine_version": REVIEW_ENGINE_VERSION,
            "reviewer_id": reviewer,
            "selected_count": len(selected),
            "approved_count": len(approved_ids),
            "blocked_count": len(blocked_ids),
            "approved_observation_ids": approved_ids,
            "blocked_observation_ids": blocked_ids,
            "results": results,
            "reviewed": False,
        }

    # ------------------------------------------------------------------
    # Audit export and quality report

    def audit_export(
        self,
        *,
        observation_id: str | None = None,
        source_id: str | None = None,
    ) -> dict[str, Any]:
        audit_events = self.store.audit_events(observation_id=observation_id, source_id=source_id)
        if observation_id is not None:
            decisions = self.store.decisions_for(observation_id)
        else:
            decisions = [
                item for item in self.store.all_decisions()
                if source_id is None or item.get("source_id") == source_id
            ]
        rights = self.store.rights_decisions(source_id=source_id)
        publications = self.store.publication_events(source_id=source_id)
        return {
            "schema_version": "1.0",
            "engine_version": REVIEW_ENGINE_VERSION,
            "filters": {"observation_id": observation_id, "source_id": source_id},
            "append_only": True,
            "audit_events": audit_events,
            "review_decisions": decisions,
            "rights_decisions": rights,
            "publication_events": publications,
        }

    def quality_report(
        self,
        *,
        source_id: str | None = None,
        job_id: str | None = None,
    ) -> dict[str, Any]:
        self.sync_observations()
        listing = self.list_observations(source_id=source_id, sync=False)
        duplicates = self.duplicates_report()
        review_state_counts: dict[str, int] = {}
        grounding_counts: dict[str, int] = {}
        sources_summary: dict[str, dict[str, Any]] = {}
        episodes_summary: dict[str, dict[str, Any]] = {}
        missing_speaker: list[str] = []
        missing_disclosure: list[str] = []
        unanchored: list[str] = []
        for item in listing["items"]:
            source_key = str(item.get("source_id"))
            episode_key = f"{source_key}:{item.get('episode_id')}"
            state = str(item.get("review_state"))
            grounding = str(item.get("automated_grounding_status"))
            review_state_counts[state] = review_state_counts.get(state, 0) + 1
            grounding_counts[grounding] = grounding_counts.get(grounding, 0) + 1
            source_bucket = sources_summary.setdefault(source_key, {"observation_count": 0, "review_states": {}, "grounding_statuses": {}})
            episode_bucket = episodes_summary.setdefault(episode_key, {
                "source_id": source_key,
                "episode_id": item.get("episode_id"),
                "observation_count": 0,
                "review_states": {},
                "grounding_statuses": {},
            })
            for bucket in (source_bucket, episode_bucket):
                bucket["observation_count"] += 1
                bucket["review_states"][state] = bucket["review_states"].get(state, 0) + 1
                bucket["grounding_statuses"][grounding] = bucket["grounding_statuses"].get(grounding, 0) + 1
            observation = item.get("observation") or {}
            speaker = observation.get("speaker") if isinstance(observation.get("speaker"), Mapping) else {}
            if speaker.get("attribution_status") == "unconfirmed":
                missing_speaker.append(str(item.get("observation_id")))
            if observation.get("ai_assisted") is True and not _is_nonempty_str(observation.get("ai_disclosure")):
                missing_disclosure.append(str(item.get("observation_id")))
            if observation.get("anchor_status") in {"general_research", "withheld_no_supported_passage"}:
                unanchored.append(str(item.get("observation_id")))
        return {
            "schema_version": "1.0",
            "engine_version": REVIEW_ENGINE_VERSION,
            "source_id": source_id,
            "job_id": job_id,
            "observation_count": listing["count"],
            "review_state_counts": dict(sorted(review_state_counts.items())),
            "grounding_status_counts": dict(sorted(grounding_counts.items())),
            "duplicate_group_count": len(duplicates.get("exact_duplicates") or []) + len(duplicates.get("near_duplicates") or []) + len(duplicates.get("exact_id_duplicates") or []),
            "conflict_overlap_group_count": len(duplicates.get("conflicting_interpretation_overlaps") or []),
            "conflict_observation_ids": sorted({
                str(member.get("observation_id"))
                for group in duplicates.get("conflicting_interpretation_overlaps") or []
                for member in group.get("members") or []
                if isinstance(member, Mapping)
            }),
            "unconfirmed_speaker_observation_ids": sorted(missing_speaker),
            "missing_ai_disclosure_observation_ids": sorted(missing_disclosure),
            "unanchored_observation_ids": sorted(unanchored),
            "sources": dict(sorted(sources_summary.items())),
            "episodes": dict(sorted(episodes_summary.items())),
            "reviewed": False,
            "publication_eligibility_granted": False,
        }


__all__ = [
    "ALLOWED_CONFLICT_FOR_APPROVAL",
    "ALLOWED_DUPLICATE_FOR_APPROVAL",
    "ALLOWED_GROUNDING_FOR_APPROVAL",
    "CONFLICT_DISPOSITIONS",
    "DUPLICATE_DISPOSITIONS",
    "EDITABLE_FIELDS",
    "GROUNDING_DISPOSITIONS",
    "MATERIAL_FIELDS",
    "PENDING_REVIEW_STATES",
    "PROTECTED_FIELDS",
    "REVIEW_DECISIONS",
    "REVIEW_ENGINE_VERSION",
    "EditorialReviewService",
    "ReviewError",
    "diff_observation_content",
    "observation_content_sha256",
    "observation_material_projection",
    "observation_provenance_sha256",
]
