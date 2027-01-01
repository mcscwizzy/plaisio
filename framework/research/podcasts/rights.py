"""PRI6 independent rights management backend.

Acquisition, processing, quotation, and publication decisions are recorded as
separate append-only decisions with evidence reference, scope, reviewer,
decision date, notes, and optional attribution requirements. Current decisions
are checked again before publication; revoked or changed authorization
invalidates publication eligibility without deleting historical research or
rights history.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Mapping

from . import errors as E
from .review import RESERVED_AI_REVIEWER_PREFIXES, ReviewError
from .review_store import ReviewStore
from .validators import RIGHTS_DIMENSIONS, RIGHTS_STATUSES, validate_rights_decision
from .workspace import ROOT, ResearchWorkspace

RIGHTS_ENGINE_VERSION = "pri6-rights/1.0"
DECISION_FIELDS = ("status", "scope", "evidence_ref", "decided_at", "decided_by", "notes")


class RightsError(Exception):
    """Structured PRI6 rights error."""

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


def _require_human_reviewer(reviewer_id: Any, actor_kind: Any, action: str) -> str:
    if actor_kind != "human":
        raise ReviewError(
            E.REVIEW_HUMAN_REVIEWER_REQUIRED,
            "Only a human reviewer can record or revoke rights decisions.",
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
            "AI, worker, and automated identities cannot record rights decisions.",
            action=action,
            reviewer_id=cleaned,
        )
    return cleaned


class RightsService:
    """Independent rights decisions with append-only history."""

    def __init__(
        self,
        *,
        root: Path | str = ROOT,
        state_dir: Path | str | None = None,
        registry_path: Path | str | None = None,
        clock: Any = None,
        workspace: ResearchWorkspace | None = None,
        store: ReviewStore | None = None,
    ) -> None:
        self.workspace = workspace or ResearchWorkspace(
            root=root,
            state_dir=state_dir,
            registry_path=registry_path,
            clock=clock,
        )
        self.root = self.workspace.root
        self.state_root = self.workspace.state_root
        self.clock = clock
        self.store = store or ReviewStore(self.state_root, clock=clock)

    def _resolve_target(
        self,
        *,
        source_id: str | None,
        episode_id: str | None,
        target_type: str | None,
        target_id: str | None,
    ) -> tuple[str, str, str, str | None]:
        resolved_type = target_type
        if resolved_type is None:
            resolved_type = "episode" if episode_id else "source"
        if resolved_type not in {"source", "episode"}:
            raise RightsError(
                E.RIGHTS_SCOPE_TYPE_INVALID,
                "Rights scope target_type must be 'source' or 'episode'.",
                target_type=resolved_type,
            )
        resolved_source_id = source_id
        resolved_episode_id = episode_id
        if resolved_type == "episode":
            if resolved_episode_id is None:
                resolved_episode_id = target_id
            if resolved_source_id is None:
                raise RightsError(
                    E.RIGHTS_SCOPE_TARGET_UNKNOWN,
                    "Episode-scoped rights decisions require source_id.",
                )
            if not resolved_episode_id:
                raise RightsError(
                    E.RIGHTS_SCOPE_TARGET_UNKNOWN,
                    "Episode-scoped rights decisions require episode_id or target_id.",
                )
            if target_id is not None and target_id != resolved_episode_id:
                raise RightsError(
                    E.RIGHTS_SCOPE_TARGET_UNKNOWN,
                    "target_id and episode_id must match.",
                )
            resolved_target_id = resolved_episode_id
        else:
            if target_id is not None and resolved_source_id is not None and target_id != resolved_source_id:
                raise RightsError(
                    E.RIGHTS_SCOPE_TARGET_UNKNOWN,
                    "target_id and source_id must match.",
                )
            resolved_source_id = resolved_source_id or target_id
            if not resolved_source_id:
                raise RightsError(
                    E.RIGHTS_SCOPE_TARGET_UNKNOWN,
                    "Source-scoped rights decisions require source_id.",
                )
            resolved_episode_id = None
            resolved_target_id = resolved_source_id
        source = self.workspace.source_record(str(resolved_source_id))
        if source is None:
            raise RightsError(
                E.RIGHTS_SCOPE_TARGET_UNKNOWN,
                "Unknown source_id for rights decision.",
                source_id=resolved_source_id,
            )
        if resolved_type == "episode":
            episode = self.workspace.episode_record(str(resolved_source_id), str(resolved_episode_id))
            if episode is None:
                raise RightsError(
                    E.RIGHTS_SCOPE_TARGET_UNKNOWN,
                    "Unknown episode_id for episode-scoped rights decision.",
                    source_id=resolved_source_id,
                    episode_id=resolved_episode_id,
                )
        return resolved_type, str(resolved_target_id), str(resolved_source_id), resolved_episode_id

    def record_decision(
        self,
        *,
        dimension: str,
        status: str,
        scope: str,
        reviewer_id: str,
        source_id: str | None = None,
        episode_id: str | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        evidence_ref: str | None = None,
        decided_at: str | None = None,
        notes: str = "",
        attribution_requirements: str | None = None,
        actor_kind: str = "human",
        change_kind: str = "decision",
        action: str = "record_rights_decision",
    ) -> dict[str, Any]:
        reviewer = _require_human_reviewer(reviewer_id, actor_kind, action)
        if dimension not in RIGHTS_DIMENSIONS:
            raise RightsError(
                E.RIGHTS_DIMENSION_INVALID,
                "Unknown rights dimension.",
                dimension=dimension,
                allowed=list(RIGHTS_DIMENSIONS),
            )
        if status not in RIGHTS_STATUSES:
            raise RightsError(
                E.RIGHTS_STATUS_INVALID,
                "Unknown rights status.",
                status=status,
                allowed=sorted(RIGHTS_STATUSES),
            )
        resolved_type, resolved_target_id, resolved_source_id, resolved_episode_id = self._resolve_target(
            source_id=source_id,
            episode_id=episode_id,
            target_type=target_type,
            target_id=target_id,
        )
        if notes is not None and not isinstance(notes, str):
            raise RightsError(E.RIGHTS_DECISION_INVALID, "Rights notes must be a string.")
        notes_text = (notes or "").strip()
        if status == "not_applicable" and not notes_text:
            raise RightsError(
                E.RIGHTS_REASON_REQUIRED,
                "Rights status 'not_applicable' requires a recorded reason in notes.",
                dimension=dimension,
            )
        if attribution_requirements is not None and not isinstance(attribution_requirements, str):
            raise RightsError(
                E.RIGHTS_DECISION_INVALID,
                "attribution_requirements must be a string or null.",
            )
        decided_by = reviewer
        decision_payload = {
            "status": status,
            "scope": scope,
            "evidence_ref": evidence_ref,
            "decided_at": decided_at,
            "decided_by": decided_by,
            "notes": notes_text,
        }
        errors = validate_rights_decision(decision_payload)
        if errors:
            raise RightsError(
                E.RIGHTS_DECISION_INVALID,
                "Rights decision failed validation.",
                errors=errors,
                dimension=dimension,
            )
        timestamp = self.store.now()
        record = self.store.insert_rights_decision(
            target_type=resolved_type,
            target_id=resolved_target_id,
            source_id=resolved_source_id,
            episode_id=resolved_episode_id,
            dimension=dimension,
            status=status,
            scope=str(scope).strip(),
            evidence_ref=str(evidence_ref).strip() if isinstance(evidence_ref, str) and evidence_ref.strip() else None,
            decided_at=decided_at,
            decided_by=decided_by,
            notes=notes_text,
            attribution_requirements=(
                attribution_requirements.strip()
                if isinstance(attribution_requirements, str) and attribution_requirements.strip()
                else None
            ),
            change_kind=change_kind,
            recorded_at=timestamp,
            recorded_by=reviewer,
        )
        audit = self.store.insert_audit(
            actor=reviewer,
            actor_kind="human",
            action="rights_decision_recorded",
            source_id=resolved_source_id,
            episode_id=resolved_episode_id,
            details={
                "decision_id": record.get("decision_id"),
                "target_type": resolved_type,
                "target_id": resolved_target_id,
                "dimension": dimension,
                "status": status,
                "change_kind": change_kind,
                "evidence_ref": record.get("evidence_ref"),
                "decided_at": decided_at,
                "scope": record.get("scope"),
                "attribution_requirements": record.get("attribution_requirements"),
            },
            timestamp=timestamp,
        )
        return {
            **record,
            "schema_version": "1.0",
            "engine_version": RIGHTS_ENGINE_VERSION,
            "audit_event_id": audit.get("event_id"),
        }

    def revoke_decision(
        self,
        *,
        dimension: str,
        reviewer_id: str,
        reason: str,
        source_id: str | None = None,
        episode_id: str | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        evidence_ref: str | None = None,
        decided_at: str | None = None,
        actor_kind: str = "human",
    ) -> dict[str, Any]:
        reviewer = _require_human_reviewer(reviewer_id, actor_kind, "revoke_rights_decision")
        if not _is_nonempty_str(reason):
            raise RightsError(E.RIGHTS_REVOCATION_REASON_REQUIRED, "A revocation reason is required.")
        if not _is_nonempty_str(evidence_ref):
            raise RightsError(
                E.RIGHTS_REVOCATION_EVIDENCE_REQUIRED,
                "A revocation requires an evidence reference.",
            )
        resolved_type, resolved_target_id, resolved_source_id, resolved_episode_id = self._resolve_target(
            source_id=source_id,
            episode_id=episode_id,
            target_type=target_type,
            target_id=target_id,
        )
        previous = self.current_decision(
            resolved_source_id,
            dimension,
            episode_id=resolved_episode_id,
        )
        date_value = decided_at or self.store.now()[:10]
        scope = str(previous.get("scope") or f"Authorization for {dimension}.")
        notes = f"Revoked: {reason.strip()}"
        record = self.record_decision(
            dimension=dimension,
            status="denied",
            scope=scope,
            reviewer_id=reviewer,
            source_id=resolved_source_id,
            episode_id=resolved_episode_id,
            target_type=resolved_type,
            target_id=resolved_target_id,
            evidence_ref=str(evidence_ref).strip(),
            decided_at=date_value,
            notes=notes,
            attribution_requirements=None,
            actor_kind="human",
            change_kind="revocation",
            action="revoke_rights_decision",
        )
        audit = self.store.insert_audit(
            actor=reviewer,
            actor_kind="human",
            action="rights_revoked",
            source_id=resolved_source_id,
            episode_id=resolved_episode_id,
            details={
                "decision_id": record.get("decision_id"),
                "target_type": resolved_type,
                "target_id": resolved_target_id,
                "dimension": dimension,
                "reason": reason.strip(),
                "evidence_ref": str(evidence_ref).strip(),
                "previous_status": previous.get("status"),
                "previous_decision_id": previous.get("decision_id"),
            },
        )
        return {
            **record,
            "revocation_audit_event_id": audit.get("event_id"),
            "previous_decision": previous,
        }

    def current_decision(self, source_id: str, dimension: str, *, episode_id: str | None = None) -> dict[str, Any]:
        if dimension not in RIGHTS_DIMENSIONS:
            raise RightsError(
                E.RIGHTS_DIMENSION_INVALID,
                "Unknown rights dimension.",
                dimension=dimension,
                allowed=list(RIGHTS_DIMENSIONS),
            )
        if episode_id:
            override = self.store.latest_rights_decision("episode", str(episode_id), dimension)
            if override is not None and override.get("source_id") == source_id:
                return {
                    **override,
                    "source_of_decision": "recorded_episode_override",
                }
        recorded = self.store.latest_rights_decision("source", str(source_id), dimension)
        if recorded is not None:
            return {
                **recorded,
                "source_of_decision": "recorded_source",
            }
        source = self.workspace.source_record(str(source_id)) or {}
        rights = source.get("rights") if isinstance(source.get("rights"), Mapping) else {}
        registry_decision = rights.get(dimension) if isinstance(rights.get(dimension), Mapping) else {}
        if registry_decision:
            return {
                "decision_id": None,
                "target_type": "source",
                "target_id": str(source_id),
                "source_id": str(source_id),
                "episode_id": None,
                "dimension": dimension,
                "status": registry_decision.get("status", "unknown"),
                "scope": registry_decision.get("scope", ""),
                "evidence_ref": registry_decision.get("evidence_ref"),
                "decided_at": registry_decision.get("decided_at"),
                "decided_by": registry_decision.get("decided_by"),
                "notes": registry_decision.get("notes", "") or "",
                "attribution_requirements": None,
                "change_kind": "registry",
                "recorded_at": None,
                "recorded_by": None,
                "source_of_decision": "source_registry",
            }
        return {
            "decision_id": None,
            "target_type": "source",
            "target_id": str(source_id),
            "source_id": str(source_id),
            "episode_id": None,
            "dimension": dimension,
            "status": "unknown",
            "scope": "",
            "evidence_ref": None,
            "decided_at": None,
            "decided_by": None,
            "notes": "",
            "attribution_requirements": None,
            "change_kind": "registry",
            "recorded_at": None,
            "recorded_by": None,
            "source_of_decision": "missing",
        }

    def effective_rights(self, source_id: str, *, episode_id: str | None = None) -> dict[str, dict[str, Any]]:
        return {
            dimension: self.current_decision(source_id, dimension, episode_id=episode_id)
            for dimension in RIGHTS_DIMENSIONS
        }

    def rights_summary(self, source_id: str, *, episode_id: str | None = None) -> dict[str, Any]:
        source = self.workspace.source_record(str(source_id))
        if source is None:
            raise RightsError(E.RIGHTS_SCOPE_TARGET_UNKNOWN, "Unknown source_id.", source_id=source_id)
        recorded = self.store.rights_decisions(source_id=str(source_id))
        if episode_id:
            recorded = [
                item
                for item in recorded
                if (item.get("target_type") == "source" and item.get("target_id") == source_id)
                or (item.get("target_type") == "episode" and item.get("target_id") == episode_id)
                or (item.get("target_type") == "episode" and item.get("episode_id") == episode_id)
            ]
        return {
            "schema_version": "1.0",
            "engine_version": RIGHTS_ENGINE_VERSION,
            "source_id": source_id,
            "episode_id": episode_id,
            "current": self.effective_rights(source_id, episode_id=episode_id),
            "recorded_decision_count": len(recorded),
            "history": recorded,
            "independent_dimensions": list(RIGHTS_DIMENSIONS),
            "only_granted_permits_action": True,
            "notes": "Acquisition, processing, quotation, and publication decisions are independent.",
        }

    def source_with_effective_rights(
        self,
        source_id: str,
        *,
        episode_id: str | None = None,
        rights_override: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Return a source copy with current effective rights for validation."""

        source = self.workspace.source_record(str(source_id))
        if source is None:
            raise RightsError(E.RIGHTS_SCOPE_TARGET_UNKNOWN, "Unknown source_id.", source_id=source_id)
        copied = copy.deepcopy(source)
        effective = rights_override or self.effective_rights(source_id, episode_id=episode_id)
        rights_block: dict[str, Any] = {}
        for dimension in RIGHTS_DIMENSIONS:
            decision = dict(effective.get(dimension) or {})
            rights_block[dimension] = {field: decision.get(field) for field in DECISION_FIELDS}
            if rights_block[dimension]["notes"] is None:
                rights_block[dimension]["notes"] = ""
            if rights_block[dimension]["scope"] is None or not str(rights_block[dimension]["scope"]).strip():
                rights_block[dimension]["scope"] = f"{dimension} decision"
        copied["rights"] = rights_block
        return copied


__all__ = ["DECISION_FIELDS", "RIGHTS_ENGINE_VERSION", "RightsError", "RightsService"]
