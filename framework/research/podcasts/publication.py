"""Deterministic PRI6 per-source publication artifact backend.

The builder includes approved, publication-eligible observations only. It
produces a public artifact that validates against the universal public-artifact
contract and a separate deterministic audit manifest. Output bytes are
deterministic for identical approved inputs. Writes use staged atomic
replacement with rollback, and verification recomputes the expected artifact and
manifest from current inputs to fail closed on stale output.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from typing import Any, Mapping

from . import errors as E
from .eligibility import EligibilityService
from .fingerprints import canonical_json, sha256_bytes, sha256_text
from .review import EditorialReviewService
from .review_store import ReviewStore
from .rights import RightsService
from .security import safe_join
from .storage import ALLOWED_REPO_STATE_ROOTS, atomic_write_bytes
from .validators import (
    PUBLIC_FORBIDDEN_KEYS,
    validate_public_artifact,
)
from .workspace import ROOT, ResearchWorkspace

PUBLICATION_BUILDER_VERSION = "pri6-publication/1.0"
LOCAL_PATH_RE = re.compile(r"(?:^|[\s\"'])(?:/Users/|/home/|[A-Za-z]:\\)")


class PublicationError(Exception):
    """Structured PRI6 publication error."""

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


def _dump_json_bytes(payload: Mapping[str, Any]) -> bytes:
    return (
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")


def _is_nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _public_locator(locator: Mapping[str, Any]) -> dict[str, Any]:
    fields = (
        "type",
        "locator_id",
        "official_source_url",
        "start_page",
        "end_page",
        "start",
        "end",
        "chunk_index",
        "char_start",
        "char_end",
        "paragraph_start",
        "paragraph_end",
    )
    result: dict[str, Any] = {}
    for field in fields:
        value = locator.get(field)
        if value is not None:
            result[field] = value
    return result


def _public_scripture_relationships(observation: Mapping[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for relationship in observation.get("scripture_relationships") or []:
        if not isinstance(relationship, Mapping):
            continue
        result.append({
            "reference": relationship.get("reference"),
            "role": relationship.get("role"),
            "relationship_type": relationship.get("relationship_type"),
            "relationship_basis": relationship.get("relationship_basis"),
        })
    return result


def _public_competing_interpretations(observation: Mapping[str, Any]) -> list[str]:
    result: list[str] = []
    for item in observation.get("competing_interpretations") or []:
        if isinstance(item, Mapping):
            position = item.get("position")
            qualification = item.get("qualification")
            speaker_assessment = item.get("speaker_assessment")
            text = str(position or "").strip()
            if qualification and isinstance(qualification, str):
                text = f"{text} Qualification: {qualification.strip()}" if text else qualification.strip()
            if not text and speaker_assessment:
                text = str(speaker_assessment)
            if text:
                result.append(text)
        elif isinstance(item, str) and item.strip():
            result.append(item.strip())
    return result


def _public_original_language(observation: Mapping[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for item in observation.get("original_language_observations") or []:
        if not isinstance(item, Mapping):
            continue
        entry: dict[str, Any] = {
            "language": item.get("language"),
            "observation": item.get("observation"),
        }
        if item.get("term") is not None:
            entry["term"] = item.get("term")
        if item.get("qualification") is not None:
            entry["qualification"] = item.get("qualification")
        result.append(entry)
    return result


def _review_label(channel: str, ai_assisted: bool) -> str:
    if channel == "eligible":
        if ai_assisted:
            return "Editorial review recorded · AI-assisted research observation · not formal CKL scholarship"
        return "Editorial review recorded · research observation"
    labels = {
        "public_beta": "Public beta",
        "community_beta": "Community beta",
        "community_review": "Community review",
    }
    prefix = labels.get(channel, channel)
    if ai_assisted:
        return f"{prefix} · Human editorial review recorded · AI-assisted · not formally reviewed scholarship"
    return f"{prefix} · Human editorial review recorded · not formally reviewed scholarship"


def _rights_statement(source: Mapping[str, Any], publication_decision: Mapping[str, Any]) -> str:
    parts = ["Publication authorization recorded for this source."]
    attribution = source.get("attribution") if isinstance(source.get("attribution"), Mapping) else {}
    required_text = attribution.get("required_text")
    if _is_nonempty_str(required_text):
        parts.append(f"Attribution: {str(required_text).strip()}")
    requirements = publication_decision.get("attribution_requirements")
    if _is_nonempty_str(requirements):
        parts.append(f"Additional requirements: {str(requirements).strip()}")
    return " ".join(parts)


def _source_block(source: Mapping[str, Any], *, fallback_attribution: str = "") -> dict[str, Any]:
    podcast = source.get("podcast") if isinstance(source.get("podcast"), Mapping) else {}
    attribution = source.get("attribution") if isinstance(source.get("attribution"), Mapping) else {}
    publication = source.get("publication") if isinstance(source.get("publication"), Mapping) else {}
    required_text = attribution.get("required_text")
    attribution_text = str(required_text).strip() if _is_nonempty_str(required_text) else fallback_attribution
    name = str(podcast.get("name") or source.get("source_id") or "").strip()
    return {
        "source_id": str(source.get("source_id") or ""),
        "name": name,
        "attribution": attribution_text,
        "rights_statement": str(publication.get("disclosure") or "").strip(),
    }


def _scan_forbidden_content(
    value: Any,
    *,
    path: str = "artifact",
    forbidden_paths: list[str] | None = None,
) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    if isinstance(value, Mapping):
        for key, item in value.items():
            item_path = f"{path}.{key}"
            if key in PUBLIC_FORBIDDEN_KEYS:
                errors.append({
                    "code": E.PUBLICATION_FORBIDDEN_CONTENT,
                    "path": item_path,
                    "message": "Forbidden private or transcript field in publication output.",
                    "field": key,
                })
            errors.extend(_scan_forbidden_content(item, path=item_path, forbidden_paths=forbidden_paths))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            errors.extend(_scan_forbidden_content(item, path=f"{path}[{index}]", forbidden_paths=forbidden_paths))
    elif isinstance(value, str):
        for forbidden in forbidden_paths or []:
            if forbidden and forbidden in value:
                errors.append({
                    "code": E.PUBLICATION_LOCAL_PATH_FOUND,
                    "path": path,
                    "message": "Local filesystem path appears in publication output.",
                })
                break
        else:
            if LOCAL_PATH_RE.search(value):
                errors.append({
                    "code": E.PUBLICATION_LOCAL_PATH_FOUND,
                    "path": path,
                    "message": "Local filesystem path appears in publication output.",
                })
    return errors


def _replace_file(source: Path, target: Path) -> None:
    os.replace(source, target)


def _atomic_write_pair(targets: list[tuple[Path, bytes]]) -> None:
    """Stage and atomically replace a pair of files with rollback on failure."""

    if not targets:
        return
    parent = targets[0][0].parent
    parent.mkdir(parents=True, exist_ok=True)
    stage_dir = Path(tempfile.mkdtemp(prefix=".publication-stage-", dir=str(parent)))
    staged: list[tuple[Path, Path]] = []
    backups: dict[Path, bytes | None] = {}
    replaced: list[Path] = []
    try:
        for target, data in targets:
            temp = stage_dir / target.name
            with open(temp, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            staged.append((temp, target))
        for _temp, target in staged:
            backups[target] = target.read_bytes() if target.is_file() else None
        try:
            for temp, target in staged:
                _replace_file(temp, target)
                replaced.append(target)
        except BaseException:
            for target in reversed(replaced):
                previous = backups.get(target)
                try:
                    if previous is None:
                        target.unlink(missing_ok=True)
                    else:
                        atomic_write_bytes(target, previous)
                except OSError:
                    pass
            raise
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


class PublicationService:
    """Deterministic per-source publication artifact builder and verifier."""

    def __init__(
        self,
        *,
        root: Path | str = ROOT,
        state_dir: Path | str | None = None,
        registry_path: Path | str | None = None,
        clock: Any = None,
        workspace: ResearchWorkspace | None = None,
        store: ReviewStore | None = None,
        review: EditorialReviewService | None = None,
        rights: RightsService | None = None,
        eligibility: EligibilityService | None = None,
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
        self.review = review or EditorialReviewService(
            root=self.root,
            state_dir=self.state_root,
            registry_path=registry_path,
            clock=clock,
        )
        self.rights = rights or RightsService(
            root=self.root,
            state_dir=self.state_root,
            registry_path=registry_path,
            clock=clock,
            workspace=self.workspace,
            store=self.store,
        )
        self.eligibility = eligibility or EligibilityService(
            root=self.root,
            state_dir=self.state_root,
            registry_path=registry_path,
            clock=clock,
            workspace=self.workspace,
            store=self.store,
            review=self.review,
            rights=self.rights,
        )

    def _resolve_output_dir(self, output_dir: Path | str | None, source_id: str) -> Path:
        if output_dir is None:
            candidate = self.state_root / "publication" / source_id
        else:
            raw = Path(output_dir).expanduser()
            if not raw.is_absolute():
                raw = Path.cwd() / raw
            candidate = raw.resolve()
        if candidate.is_symlink():
            raise PublicationError(E.PUBLICATION_OUTPUT_UNSAFE, "Publication output directory must not be a symlink.")
        try:
            relative = candidate.relative_to(self.root)
        except ValueError:
            return candidate
        if relative == Path("."):
            raise PublicationError(E.PUBLICATION_OUTPUT_UNSAFE, "Publication output cannot be the repository root.")
        allowed = any(
            candidate == (self.root / allowed_root).resolve()
            or candidate.is_relative_to((self.root / allowed_root).resolve())
            for allowed_root in ALLOWED_REPO_STATE_ROOTS
        )
        if not allowed:
            raise PublicationError(
                E.PUBLICATION_OUTPUT_UNSAFE,
                "Publication output inside the repository must be under .bhf-data or .bhf-benchmark-evidence.",
            )
        return candidate

    def _output_paths(self, source_id: str, output_dir: Path | str | None) -> tuple[Path, Path, Path]:
        directory = self._resolve_output_dir(output_dir, source_id)
        return directory, directory / f"{source_id}.public.json", directory / f"{source_id}.manifest.json"

    def _backup_paths(self, source_id: str) -> tuple[Path, Path]:
        directory = self.state_root / "publication" / "backups" / source_id
        return directory / f"{source_id}.public.json", directory / f"{source_id}.manifest.json"

    def _choose_channel(self, source: Mapping[str, Any], requested: str | None) -> str:
        publication = source.get("publication") if isinstance(source.get("publication"), Mapping) else {}
        allowed = [
            str(channel)
            for channel in (publication.get("allowed_channels") or [])
            if isinstance(channel, str)
        ]
        public_allowed = [
            channel
            for channel in ("eligible", "public_beta", "community_beta", "community_review")
            if channel in allowed
        ]
        if not public_allowed:
            raise PublicationError(
                E.ELIGIBILITY_SOURCE_POLICY_DRAFT_ONLY,
                "Source publication policy allows only draft output.",
                allowed_channels=sorted(allowed),
            )
        if requested is not None:
            if requested not in public_allowed:
                raise PublicationError(
                    E.ELIGIBILITY_PUBLICATION_CHANNEL_NOT_ALLOWED,
                    "Requested publication channel is not allowed by source policy.",
                    channel=requested,
                    allowed_channels=sorted(allowed),
                )
            return requested
        return public_allowed[0]

    def _build_public_observation(
        self,
        *,
        observation: Mapping[str, Any],
        episode: Mapping[str, Any] | None,
        decision: Mapping[str, Any],
        rights: Mapping[str, Mapping[str, Any]],
        source: Mapping[str, Any],
        channel: str,
        content_sha256: str,
    ) -> dict[str, Any]:
        speaker = observation.get("speaker") if isinstance(observation.get("speaker"), Mapping) else {}
        argument = observation.get("speaker_argument") if isinstance(observation.get("speaker_argument"), Mapping) else {}
        provenance = observation.get("provenance") if isinstance(observation.get("provenance"), Mapping) else {}
        ai_assisted = bool(observation.get("ai_assisted"))
        review_label = decision.get("review_label")
        if not _is_nonempty_str(review_label):
            review_label = _review_label(channel, ai_assisted)
        public_observation: dict[str, Any] = {
            "observation_id": observation.get("observation_id"),
            "episode_id": observation.get("episode_id"),
            "episode_title": (
                str(episode.get("title"))
                if isinstance(episode, Mapping) and _is_nonempty_str(episode.get("title"))
                else "Untitled episode"
            ),
            "speaker": {
                "display_name": speaker.get("display_name"),
                "role": speaker.get("role"),
            },
            "observation": observation.get("observation"),
            "speaker_argument_summary": argument.get("summary"),
            "evidence_boundary_note": observation.get("evidence_boundary_note"),
            "primary_scripture_references": list(observation.get("primary_scripture_references") or []),
            "related_scripture_references": list(observation.get("related_scripture_references") or []),
            "scripture_relationships": _public_scripture_relationships(observation),
            "research_subjects": list(observation.get("research_subjects") or []),
            "evidence_classifications": list(observation.get("evidence_classifications") or []),
            "interpretive_qualifications": list(observation.get("interpretive_qualifications") or []),
            "competing_interpretations": _public_competing_interpretations(observation),
            "original_language_observations": _public_original_language(observation),
            "official_source_url": observation.get("official_source_url"),
            "source_locators": [
                _public_locator(locator)
                for locator in (argument.get("source_locators") or [])
                if isinstance(locator, Mapping)
            ],
            "ai_assisted": ai_assisted,
            "publication_status": channel,
            "review_label": str(review_label).strip(),
            "rights_statement": _rights_statement(source, rights.get("publication") or {}),
            "provenance": {
                "source_registry_revision": provenance.get("source_registry_revision"),
                "proposal_sha256": provenance.get("proposal_sha256"),
                "observation_revision": observation.get("revision"),
                "observation_content_sha256": content_sha256,
                "publication_builder_version": PUBLICATION_BUILDER_VERSION,
            },
        }
        disclosure = observation.get("ai_disclosure")
        if _is_nonempty_str(disclosure):
            public_observation["ai_disclosure"] = str(disclosure).strip()
        return public_observation

    def _effective_source_for_validation(
        self,
        source_id: str,
        source: Mapping[str, Any],
        included_rights: list[Mapping[str, Mapping[str, Any]]],
    ) -> dict[str, Any]:
        effective_source = self.rights.source_with_effective_rights(source_id)
        if included_rights:
            for dimension in ("acquisition", "processing", "quotation", "publication"):
                statuses = [
                    str((rights.get(dimension) or {}).get("status") or "unknown")
                    for rights in included_rights
                ]
                if statuses and all(status == "granted" for status in statuses):
                    effective_source.setdefault("rights", {}).setdefault(dimension, {})["status"] = "granted"
                elif dimension == "publication" and all(status != "granted" for status in statuses):
                    # Will fail validation in generate for non-empty included list;
                    # callers already gate observations.
                    pass
        # Preserve source metadata even if the stored source row is stale.
        effective_source["source_id"] = source.get("source_id")
        return effective_source

    def _publication_plan(self, source_id: str, channel: str | None = None) -> dict[str, Any]:
        source = self.workspace.source_record(source_id)
        if source is None:
            raise PublicationError(E.OBSERVATION_SOURCE_UNKNOWN, "Unknown source_id.", source_id=source_id)
        chosen_channel = self._choose_channel(source, channel)
        self.review.sync_observations(source_id=source_id)
        latest_revisions = [
            row for row in self.store.latest_revisions()
            if row.get("source_id") == source_id
        ]
        included: list[dict[str, Any]] = []
        included_rights: list[Mapping[str, Mapping[str, Any]]] = []
        included_public: list[dict[str, Any]] = []
        included_entries: list[dict[str, Any]] = []
        excluded_entries: list[dict[str, Any]] = []
        decisions_by_id = self.store.latest_decisions()
        for revision_row in latest_revisions:
            observation = revision_row["observation"]
            observation_id = str(revision_row["observation_id"])
            episode_id = str(observation.get("episode_id"))
            result = self.eligibility.check_observation(observation_id, channel=chosen_channel)
            if not result.get("eligible"):
                excluded_entries.append({
                    "observation_id": observation_id,
                    "episode_id": episode_id,
                    "revision": revision_row["revision"],
                    "content_sha256": revision_row["content_sha256"],
                    "reason_codes": list(result.get("reason_codes") or []),
                    "blocking_reasons": list(result.get("blocking_reasons") or []),
                })
                continue
            record = self.review._record_for(observation_id)
            episode = (record or {}).get("episode") or self.workspace.episode_record(source_id, episode_id)
            decision = decisions_by_id.get(observation_id)
            if decision is None:
                excluded_entries.append({
                    "observation_id": observation_id,
                    "episode_id": episode_id,
                    "revision": revision_row["revision"],
                    "content_sha256": revision_row["content_sha256"],
                    "reason_codes": [E.ELIGIBILITY_APPROVAL_MISSING],
                    "blocking_reasons": [{
                        "code": E.ELIGIBILITY_APPROVAL_MISSING,
                        "message": "No editorial decision is recorded.",
                    }],
                })
                continue
            rights = self.rights.effective_rights(source_id, episode_id=episode_id)
            public_observation = self._build_public_observation(
                observation=observation,
                episode=episode,
                decision=decision,
                rights=rights,
                source=source,
                channel=chosen_channel,
                content_sha256=str(revision_row["content_sha256"]),
            )
            included_rights.append(rights)
            included_public.append(public_observation)
            included_entries.append({
                "observation_id": observation_id,
                "episode_id": episode_id,
                "revision": revision_row["revision"],
                "content_sha256": revision_row["content_sha256"],
                "provenance_sha256": revision_row["provenance_sha256"],
                "review_decision_id": decision.get("decision_id"),
                "reviewer_present": bool(decision.get("reviewer_id")),
                "decided_at": decision.get("decided_at"),
                "review_label": public_observation.get("review_label"),
                "rights_decision_ids": {
                    dimension: (rights.get(dimension) or {}).get("decision_id")
                    for dimension in ("acquisition", "processing", "quotation", "publication")
                },
                "scripture_references": {
                    "primary": public_observation["primary_scripture_references"],
                    "related": public_observation["related_scripture_references"],
                },
                "research_subjects": public_observation["research_subjects"],
            })
        included_public.sort(key=lambda item: str(item.get("observation_id") or ""))
        included_entries.sort(key=lambda item: str(item.get("observation_id") or ""))
        excluded_entries.sort(key=lambda item: str(item.get("observation_id") or ""))
        source_effective_rights = self.rights.effective_rights(source_id)
        version_payload = {
            "source_id": source_id,
            "channel": chosen_channel,
            "registry_revision": int(source.get("revision") or 1),
            "source_metadata_sha256": sha256_text(canonical_json({
                "source_id": source.get("source_id"),
                "podcast": source.get("podcast"),
                "attribution": source.get("attribution"),
                "publication": source.get("publication"),
                "transcript": source.get("transcript"),
                "official_hosts": source.get("official_hosts"),
            })),
            "builder_version": PUBLICATION_BUILDER_VERSION,
            "included": [
                {
                    "observation_id": entry["observation_id"],
                    "revision": entry["revision"],
                    "content_sha256": entry["content_sha256"],
                    "provenance_sha256": entry["provenance_sha256"],
                    "review_decision_id": entry["review_decision_id"],
                    "review_label": entry["review_label"],
                    "rights_decision_ids": entry["rights_decision_ids"],
                }
                for entry in included_entries
            ],
            "excluded": [
                {
                    "observation_id": entry["observation_id"],
                    "revision": entry["revision"],
                    "reason_codes": entry["reason_codes"],
                }
                for entry in excluded_entries
            ],
            "source_rights_decision_ids": {
                dimension: (source_effective_rights.get(dimension) or {}).get("decision_id")
                for dimension in ("acquisition", "processing", "quotation", "publication")
            },
        }
        dataset_digest = sha256_text(canonical_json(version_payload))
        artifact_version = f"{source_id}-{dataset_digest[:12]}"
        artifact_payload = {
            "schema_version": "1.0",
            "source": _source_block(source),
            "dataset": {
                "registry_revision": int(source.get("revision") or 1),
                "source_artifact_version": artifact_version,
                "builder_version": PUBLICATION_BUILDER_VERSION,
            },
            "observations": included_public,
        }
        artifact_bytes = _dump_json_bytes(artifact_payload)
        artifact_sha256 = sha256_bytes(artifact_bytes)
        manifest_payload = {
            "schema_version": "1.0",
            "manifest_version": PUBLICATION_BUILDER_VERSION,
            "source_id": source_id,
            "channel": chosen_channel,
            "artifact_filename": f"{source_id}.public.json",
            "manifest_filename": f"{source_id}.manifest.json",
            "dataset": dict(artifact_payload["dataset"]),
            "source_metadata_sha256": version_payload["source_metadata_sha256"],
            "source_rights_decisions": {
                dimension: {
                    key: (source_effective_rights.get(dimension) or {}).get(key)
                    for key in ("status", "decision_id", "decided_at", "target_type", "target_id", "source_of_decision")
                }
                for dimension in ("acquisition", "processing", "quotation", "publication")
            },
            "observation_count": len(included_entries),
            "blocked_observation_count": len(excluded_entries),
            "included_observations": included_entries,
            "excluded_observations": excluded_entries,
            "disclosures": {
                "publication_disclosure": (
                    (source.get("publication") or {}).get("disclosure")
                    if isinstance(source.get("publication"), Mapping)
                    else None
                ),
                "source_attribution": (
                    (source.get("attribution") or {}).get("required_text")
                    if isinstance(source.get("attribution"), Mapping)
                    else None
                ),
                "ai_disclosure_required_when_ai_assisted": True,
            },
            "checksums": {
                "algorithm": "sha256",
                "artifact_sha256": artifact_sha256,
            },
            "constraints": {
                "approved_observations_only": True,
                "no_transcript_bodies": True,
                "no_private_notes": True,
                "no_credentials": True,
                "no_local_paths": True,
            },
        }
        manifest_bytes = _dump_json_bytes(manifest_payload)
        manifest_sha256 = sha256_bytes(manifest_bytes)
        effective_source = self._effective_source_for_validation(source_id, source, included_rights)
        artifact_errors = validate_public_artifact(artifact_payload, source=effective_source)
        if artifact_errors:
            raise PublicationError(
                E.PUBLICATION_ARTIFACT_INVALID,
                "Generated public artifact failed contract validation.",
                errors=artifact_errors,
            )
        forbidden_errors = _scan_forbidden_content(
            artifact_payload,
            path="artifact",
            forbidden_paths=[str(self.root), str(self.state_root)],
        )
        forbidden_errors.extend(_scan_forbidden_content(
            manifest_payload,
            path="manifest",
            forbidden_paths=[str(self.root), str(self.state_root)],
        ))
        if forbidden_errors:
            raise PublicationError(
                E.PUBLICATION_FORBIDDEN_CONTENT,
                "Generated publication output contains forbidden content.",
                errors=forbidden_errors,
            )
        return {
            "source_id": source_id,
            "channel": chosen_channel,
            "source": source,
            "artifact": artifact_payload,
            "artifact_bytes": artifact_bytes,
            "artifact_sha256": artifact_sha256,
            "manifest": manifest_payload,
            "manifest_bytes": manifest_bytes,
            "manifest_sha256": manifest_sha256,
            "artifact_version": artifact_version,
            "eligible_observation_ids": [entry["observation_id"] for entry in included_entries],
            "blocked_observations": excluded_entries,
            "included_entries": included_entries,
            "artifact_validation_errors": [],
        }

    def preview_publication(
        self,
        source_id: str,
        *,
        channel: str | None = None,
    ) -> dict[str, Any]:
        try:
            plan = self._publication_plan(source_id, channel)
        except PublicationError as exc:
            return {
                "schema_version": "1.0",
                "builder_version": PUBLICATION_BUILDER_VERSION,
                "dry_run": True,
                "written": False,
                "blocked": True,
                "source_id": source_id,
                "channel": channel,
                "reason_codes": [exc.code],
                "errors": [exc.as_dict()],
                "artifact": None,
                "manifest": None,
                "artifact_sha256": None,
                "manifest_sha256": None,
            }
        return {
            "schema_version": "1.0",
            "builder_version": PUBLICATION_BUILDER_VERSION,
            "dry_run": True,
            "written": False,
            "blocked": False,
            "source_id": source_id,
            "channel": plan["channel"],
            "observation_count": len(plan["eligible_observation_ids"]) + len(plan["blocked_observations"]),
            "included_count": len(plan["eligible_observation_ids"]),
            "blocked_count": len(plan["blocked_observations"]),
            "eligible_observation_ids": plan["eligible_observation_ids"],
            "blocked_observations": plan["blocked_observations"],
            "artifact_version": plan["artifact_version"],
            "artifact": plan["artifact"],
            "manifest": plan["manifest"],
            "artifact_sha256": plan["artifact_sha256"],
            "manifest_sha256": plan["manifest_sha256"],
            "reason_codes": [],
        }

    def generate_publication(
        self,
        source_id: str,
        *,
        output_dir: Path | str | None = None,
        channel: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        plan = self._publication_plan(source_id, channel)
        if dry_run:
            return {
                "schema_version": "1.0",
                "builder_version": PUBLICATION_BUILDER_VERSION,
                "dry_run": True,
                "written": False,
                "blocked": False,
                "source_id": source_id,
                "channel": plan["channel"],
                "included_count": len(plan["eligible_observation_ids"]),
                "blocked_count": len(plan["blocked_observations"]),
                "eligible_observation_ids": plan["eligible_observation_ids"],
                "blocked_observations": plan["blocked_observations"],
                "artifact_version": plan["artifact_version"],
                "artifact": plan["artifact"],
                "manifest": plan["manifest"],
                "artifact_sha256": plan["artifact_sha256"],
                "manifest_sha256": plan["manifest_sha256"],
                "reason_codes": [],
            }
        directory, artifact_path, manifest_path = self._output_paths(source_id, output_dir)
        directory.mkdir(parents=True, exist_ok=True)
        existed_artifact = artifact_path.read_bytes() if artifact_path.is_file() else None
        existed_manifest = manifest_path.read_bytes() if manifest_path.is_file() else None
        identical = (
            existed_artifact == plan["artifact_bytes"]
            and existed_manifest == plan["manifest_bytes"]
        )
        try:
            if not identical:
                _atomic_write_pair([
                    (artifact_path, plan["artifact_bytes"]),
                    (manifest_path, plan["manifest_bytes"]),
                ])
        except BaseException as exc:
            try:
                self.store.insert_publication_event(
                    action="publication_failed",
                    source_id=source_id,
                    channel=plan["channel"],
                    artifact_version=plan["artifact_version"],
                    artifact_sha256=plan["artifact_sha256"],
                    manifest_sha256=plan["manifest_sha256"],
                    details={"error": type(exc).__name__, "rollback_attempted": True},
                )
            except Exception:
                pass
            raise PublicationError(
                E.PUBLICATION_WRITE_FAILED,
                "Publication output write failed; previous output was preserved.",
                error=type(exc).__name__,
            ) from exc
        backup_artifact, backup_manifest = self._backup_paths(source_id)
        if existed_artifact is not None and existed_manifest is not None:
            atomic_write_bytes(backup_artifact, existed_artifact)
            atomic_write_bytes(backup_manifest, existed_manifest)
        else:
            try:
                backup_artifact.unlink(missing_ok=True)
                backup_manifest.unlink(missing_ok=True)
            except OSError:
                pass
        event = self.store.insert_publication_event(
            action="publication_regenerated_identical" if identical else "publication_generated",
            source_id=source_id,
            channel=plan["channel"],
            artifact_version=plan["artifact_version"],
            artifact_sha256=plan["artifact_sha256"],
            manifest_sha256=plan["manifest_sha256"],
            details={
                "included_count": len(plan["eligible_observation_ids"]),
                "blocked_count": len(plan["blocked_observations"]),
                "artifact_filename": artifact_path.name,
                "manifest_filename": manifest_path.name,
                "previous_artifact_sha256": (
                    sha256_bytes(existed_artifact) if existed_artifact is not None else None
                ),
                "identical": identical,
            },
        )
        return {
            "schema_version": "1.0",
            "builder_version": PUBLICATION_BUILDER_VERSION,
            "dry_run": False,
            "written": not identical,
            "identical_rebuild": identical,
            "blocked": False,
            "source_id": source_id,
            "channel": plan["channel"],
            "output_dir": str(directory),
            "artifact_filename": artifact_path.name,
            "manifest_filename": manifest_path.name,
            "included_count": len(plan["eligible_observation_ids"]),
            "blocked_count": len(plan["blocked_observations"]),
            "eligible_observation_ids": plan["eligible_observation_ids"],
            "blocked_observations": plan["blocked_observations"],
            "artifact_version": plan["artifact_version"],
            "artifact_sha256": plan["artifact_sha256"],
            "manifest_sha256": plan["manifest_sha256"],
            "publication_event_id": event.get("event_id"),
            "reason_codes": [],
        }

    def verify_publication(
        self,
        source_id: str,
        *,
        output_dir: Path | str | None = None,
        channel: str | None = None,
    ) -> dict[str, Any]:
        errors: list[dict[str, Any]] = []
        try:
            directory, artifact_path, manifest_path = self._output_paths(source_id, output_dir)
        except PublicationError as exc:
            return {
                "schema_version": "1.0",
                "builder_version": PUBLICATION_BUILDER_VERSION,
                "verified": False,
                "source_id": source_id,
                "errors": [exc.as_dict()],
                "reason_codes": [exc.code],
            }
        plan: dict[str, Any] | None = None
        try:
            plan = self._publication_plan(source_id, channel)
        except PublicationError as exc:
            errors.append(exc.as_dict())
        actual_artifact_bytes = artifact_path.read_bytes() if artifact_path.is_file() else None
        actual_manifest_bytes = manifest_path.read_bytes() if manifest_path.is_file() else None
        if actual_artifact_bytes is None:
            errors.append({
                "code": E.PUBLICATION_ARTIFACT_MISSING,
                "path": artifact_path.name,
                "message": "Publication artifact does not exist.",
            })
        if actual_manifest_bytes is None:
            errors.append({
                "code": E.PUBLICATION_MANIFEST_MISSING,
                "path": manifest_path.name,
                "message": "Publication manifest does not exist.",
            })
        actual_artifact_sha = sha256_bytes(actual_artifact_bytes) if actual_artifact_bytes is not None else None
        actual_manifest_sha = sha256_bytes(actual_manifest_bytes) if actual_manifest_bytes is not None else None
        expected_artifact_sha = plan["artifact_sha256"] if plan else None
        expected_manifest_sha = plan["manifest_sha256"] if plan else None
        if plan is not None:
            if actual_artifact_bytes is not None and actual_artifact_bytes != plan["artifact_bytes"]:
                errors.append({
                    "code": E.PUBLICATION_ARTIFACT_HASH_MISMATCH,
                    "message": "Artifact differs from deterministic rebuild of current approved inputs.",
                    "expected_sha256": expected_artifact_sha,
                    "actual_sha256": actual_artifact_sha,
                })
            if actual_manifest_bytes is not None and actual_manifest_bytes != plan["manifest_bytes"]:
                errors.append({
                    "code": E.PUBLICATION_MANIFEST_HASH_MISMATCH,
                    "message": "Manifest differs from deterministic rebuild of current approved inputs.",
                    "expected_sha256": expected_manifest_sha,
                    "actual_sha256": actual_manifest_sha,
                })
            forbidden = _scan_forbidden_content(
                plan["artifact"],
                path="artifact",
                forbidden_paths=[str(self.root), str(self.state_root), str(directory)],
            )
            forbidden.extend(_scan_forbidden_content(
                plan["manifest"],
                path="manifest",
                forbidden_paths=[str(self.root), str(self.state_root), str(directory)],
            ))
            errors.extend(forbidden)
            source_for_validation = self.rights.source_with_effective_rights(source_id)
            artifact_errors = validate_public_artifact(plan["artifact"], source=source_for_validation)
            for error in artifact_errors:
                errors.append({
                    "code": E.PUBLICATION_ARTIFACT_INVALID,
                    "path": error.get("path"),
                    "message": error.get("message"),
                    "validator_code": error.get("code"),
                })
        if actual_artifact_bytes is not None:
            try:
                actual_artifact = json.loads(actual_artifact_bytes.decode("utf-8"))
            except (UnicodeError, ValueError):
                actual_artifact = None
            if isinstance(actual_artifact, Mapping):
                errors.extend(_scan_forbidden_content(
                    actual_artifact,
                    path="artifact",
                    forbidden_paths=[str(self.root), str(self.state_root), str(directory)],
                ))
        if actual_manifest_bytes is not None:
            try:
                actual_manifest = json.loads(actual_manifest_bytes.decode("utf-8"))
            except (UnicodeError, ValueError):
                actual_manifest = None
            if isinstance(actual_manifest, Mapping):
                errors.extend(_scan_forbidden_content(
                    actual_manifest,
                    path="manifest",
                    forbidden_paths=[str(self.root), str(self.state_root), str(directory)],
                ))
                checksums = actual_manifest.get("checksums")
                if isinstance(checksums, Mapping) and actual_artifact_bytes is not None:
                    if checksums.get("artifact_sha256") != actual_artifact_sha:
                        errors.append({
                            "code": E.PUBLICATION_MANIFEST_HASH_MISMATCH,
                            "message": "Manifest artifact checksum does not match the artifact bytes.",
                        })
        reason_codes = sorted({
            str(error.get("code"))
            for error in errors
            if isinstance(error, Mapping) and error.get("code")
        })
        verified = not errors
        return {
            "schema_version": "1.0",
            "builder_version": PUBLICATION_BUILDER_VERSION,
            "verified": verified,
            "source_id": source_id,
            "channel": plan["channel"] if plan else channel,
            "output_dir": str(directory),
            "artifact_filename": artifact_path.name,
            "manifest_filename": manifest_path.name,
            "artifact_version": plan["artifact_version"] if plan else None,
            "artifact_sha256": actual_artifact_sha,
            "expected_artifact_sha256": expected_artifact_sha,
            "manifest_sha256": actual_manifest_sha,
            "expected_manifest_sha256": expected_manifest_sha,
            "errors": errors,
            "reason_codes": reason_codes,
        }

    def rollback_publication(
        self,
        source_id: str,
        *,
        output_dir: Path | str | None = None,
    ) -> dict[str, Any]:
        directory, artifact_path, manifest_path = self._output_paths(source_id, output_dir)
        backup_artifact, backup_manifest = self._backup_paths(source_id)
        if not backup_artifact.is_file() or not backup_manifest.is_file():
            raise PublicationError(
                E.PUBLICATION_ROLLBACK_UNAVAILABLE,
                "No previous publication backup is available for rollback.",
                source_id=source_id,
            )
        artifact_bytes = backup_artifact.read_bytes()
        manifest_bytes = backup_manifest.read_bytes()
        directory.mkdir(parents=True, exist_ok=True)
        try:
            _atomic_write_pair([
                (artifact_path, artifact_bytes),
                (manifest_path, manifest_bytes),
            ])
        except BaseException as exc:
            raise PublicationError(
                E.PUBLICATION_ROLLBACK_FAILED,
                "Publication rollback failed; output may be unchanged.",
                error=type(exc).__name__,
            ) from exc
        artifact_sha = sha256_bytes(artifact_bytes)
        manifest_sha = sha256_bytes(manifest_bytes)
        event = self.store.insert_publication_event(
            action="publication_rolled_back",
            source_id=source_id,
            artifact_sha256=artifact_sha,
            manifest_sha256=manifest_sha,
            details={
                "artifact_filename": artifact_path.name,
                "manifest_filename": manifest_path.name,
                "restored_artifact_sha256": artifact_sha,
                "restored_manifest_sha256": manifest_sha,
            },
        )
        return {
            "schema_version": "1.0",
            "builder_version": PUBLICATION_BUILDER_VERSION,
            "rolled_back": True,
            "source_id": source_id,
            "output_dir": str(directory),
            "artifact_filename": artifact_path.name,
            "manifest_filename": manifest_path.name,
            "artifact_sha256": artifact_sha,
            "manifest_sha256": manifest_sha,
            "publication_event_id": event.get("event_id"),
        }


__all__ = [
    "PUBLICATION_BUILDER_VERSION",
    "PublicationError",
    "PublicationService",
]
