"""Model-independent worker adapters for PRI4 orchestration.

Freebuff is an operator-attended interactive workflow. This module never
invents undocumented Freebuff CLI flags, never simulates keyboard input, and
never chains sessions automatically. It writes self-contained prompt files and
reads atomic JSON proposal files from a local inbox. A deterministic fake
adapter and a generic file-inbox adapter share the same contract.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from typing import Any, Mapping

from .fingerprints import episode_fingerprint, proposal_fingerprint, proposal_id_hash8, sha256_bytes
from .security import SecurityError, safe_join
from .storage import atomic_write_bytes, atomic_write_json
from .queue import QueueError, TEMPLATE_ID_RE
from .prompts import PRI5_TEMPLATE_ID
from .synthetic_extraction import build_pri5_synthetic_proposal

from .errors import (
    ID_FORMAT_INVALID,
    WORKER_ADAPTER_MISMATCH,
    WORKER_UNKNOWN_ADAPTER,
)

MAX_PROPOSAL_BYTES = 5_000_000

AUTH_OR_USAGE_CODES = frozenset({
    "FETCH_AUTH_ERROR",
    "FETCH_USAGE_LIMIT",
    "SESSION_AUTH_LIMIT",
    "SESSION_USAGE_LIMIT",
    "USAGE_LIMIT",
    "AUTH_REQUIRED",
    "PROVIDER_USAGE_LIMIT",
    "PROVIDER_AUTH_LIMIT",
})


@dataclass(frozen=True)
class ProposalFile:
    name: str
    path: Path
    raw_bytes: bytes
    content_sha256: str

    @property
    def byte_size(self) -> int:
        return len(self.raw_bytes)


@dataclass
class SessionHandle:
    adapter_id: str
    job_id: str
    session_id: str
    state_root: Path
    workspace: Path
    prompt_path: Path
    assignment_path: Path
    inbox_dir: Path
    prompt_sha256: str
    capabilities: dict[str, Any] = field(default_factory=dict)
    workspace_snapshot: dict[str, Any] | None = None


class WorkerAdapter:
    adapter_id = "base"

    def capabilities(self) -> dict[str, Any]:  # pragma: no cover - interface
        raise NotImplementedError

    def health(self, *, workspace: Path | str | None = None) -> dict[str, Any]:
        return {
            "adapter_id": self.adapter_id,
            "available": True,
            "credentials_inspected": False,
            "capabilities": self.capabilities(),
        }

    def prepare_session(self, context: Mapping[str, Any]) -> SessionHandle:
        raise NotImplementedError

    def collect_proposals(self, job: Mapping[str, Any], inbox_dir: Path) -> list[ProposalFile]:
        if not inbox_dir.is_dir():
            return []
        proposals: list[ProposalFile] = []
        for path in sorted(inbox_dir.glob("*.json")):
            if not path.is_file() or path.is_symlink():
                continue
            if path.name.startswith("."):
                continue
            try:
                raw = path.read_bytes()
            except OSError:
                continue
            proposals.append(ProposalFile(
                name=path.name,
                path=path,
                raw_bytes=raw,
                content_sha256=sha256_bytes(raw),
            ))
        return proposals

    def stop_session(self, handle: SessionHandle, reason: str) -> dict[str, Any]:
        return {
            "adapter_id": self.adapter_id,
            "stopped": False,
            "manual": True,
            "reason": reason,
            "instruction": "Stop the operator-attended session manually.",
        }

    def verify_workspace_snapshot(self, snapshot: Mapping[str, Any] | None, workspace: Path | str) -> tuple[bool, dict[str, Any]]:
        return True, {"checked": False}


class FileInboxWorkerAdapter(WorkerAdapter):
    """Shared prompt-file and file-inbox mechanics for attended workers."""

    supports_manifest_workspace_snapshot = False

    def prepare_session(self, context: Mapping[str, Any]) -> SessionHandle:
        state_root = Path(context["state_root"]).resolve()
        workspace = Path(context.get("workspace") or state_root).resolve()
        job_id = str(context["job_id"])
        session_id = str(context["session_id"])
        prompt_relpath = str(context["prompt_relpath"])
        assignment_relpath = str(context["assignment_relpath"])
        inbox_relpath = str(context["inbox_relpath"])
        prompt_path = safe_join(state_root, *prompt_relpath.split("/"))
        assignment_path = safe_join(state_root, *assignment_relpath.split("/"))
        inbox_dir = safe_join(state_root, *inbox_relpath.split("/"))
        prompt_bytes = str(context["prompt_text"]).encode("utf-8")
        assignment_bytes = str(context["assignment_text"]).encode("utf-8")
        atomic_write_bytes(prompt_path, prompt_bytes)
        atomic_write_bytes(assignment_path, assignment_bytes)
        inbox_dir.mkdir(parents=True, exist_ok=True)
        prompt_sha256 = sha256_bytes(prompt_bytes)
        if prompt_sha256 != str(context.get("prompt_sha256") or prompt_sha256):
            raise QueueError(
                ID_FORMAT_INVALID,
                "Prepared prompt bytes do not match the planned prompt hash.",
                expected=context.get("prompt_sha256"),
                actual=prompt_sha256,
            )
        snapshot = None
        if self.supports_manifest_workspace_snapshot:
            snapshot = self._workspace_snapshot(workspace)
        return SessionHandle(
            adapter_id=self.adapter_id,
            job_id=job_id,
            session_id=session_id,
            state_root=state_root,
            workspace=workspace,
            prompt_path=prompt_path,
            assignment_path=assignment_path,
            inbox_dir=inbox_dir,
            prompt_sha256=prompt_sha256,
            capabilities=self.capabilities(),
            workspace_snapshot=snapshot,
        )

    @staticmethod
    def _workspace_snapshot(workspace: Path) -> dict[str, Any]:
        try:
            result = subprocess.run(
                ["git", "status", "--porcelain", "--untracked-files=no"],
                cwd=str(workspace),
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            return {"available": False, "entries": [], "dirty_tracked_sha256": {}}
        if result.returncode != 0:
            return {"available": False, "entries": [], "dirty_tracked_sha256": {}}
        entries = sorted(line for line in result.stdout.splitlines() if line.strip())
        dirty_tracked_sha256: dict[str, str] = {}
        for entry in entries:
            if len(entry) < 4:
                continue
            path_text = entry[3:].strip()
            if " -> " in path_text:
                path_text = path_text.split(" -> ", 1)[1].strip()
            if path_text.startswith('"') and path_text.endswith('"') and len(path_text) >= 2:
                path_text = path_text[1:-1]
            file_path = workspace / path_text
            try:
                digest = sha256_bytes(file_path.read_bytes()) if file_path.is_file() else "<missing>"
            except OSError:
                digest = "<unreadable>"
            dirty_tracked_sha256[path_text] = digest
        return {
            "available": True,
            "entries": entries,
            "dirty_tracked_sha256": dirty_tracked_sha256,
        }


class FreebuffInteractiveAdapter(FileInboxWorkerAdapter):
    """Operator-attended Freebuff prompt-and-inbox adapter.

    The documented Freebuff CLI exposes interactive sessions, ``--continue``,
    ``--cwd``, ``--trust-agents``, and ``doctor``. It does not document a
    headless prompt/exec flag, structured output flag, timeout flag, automatic
    session chaining, or a supported automated stop command. The capability
    report below records those absences honestly.
    """

    adapter_id = "freebuff-interactive"
    supports_manifest_workspace_snapshot = True

    def capabilities(self) -> dict[str, Any]:
        return {
            "adapter_id": self.adapter_id,
            "execution_mode": "operator_attended",
            "structured_output": False,
            "headless": False,
            "session_continue": True,
            "session_continue_flag": "--continue",
            "timeout_control": False,
            "auto_chain": False,
            "requires_operator": True,
            "default_session_minutes": 45,
            "max_session_minutes": 50,
            "reported_external_limit_minutes": 60,
            "workspace_change_guard": True,
            "manual_stop_supported": False,
            "documented_cli_flags": [
                "--continue",
                "--cwd",
                "--trust-agents",
                "--version",
                "--help",
            ],
            "unsupported_assumptions": [
                "no documented headless prompt/exec flag",
                "no documented structured-output flag",
                "no documented session timeout or budget flag",
                "no documented automatic session chaining",
                "no automated stop or keyboard-control command",
            ],
        }

    def health(self, *, workspace: Path | str | None = None) -> dict[str, Any]:
        return {
            "adapter_id": self.adapter_id,
            "available": bool(shutil.which("freebuff")),
            "credentials_inspected": False,
            "uses_authenticated_services": False,
            "capabilities": self.capabilities(),
        }

    def stop_session(self, handle: SessionHandle, reason: str) -> dict[str, Any]:
        return {
            "adapter_id": self.adapter_id,
            "stopped": False,
            "manual": True,
            "automated": False,
            "reason": reason,
            "instruction": (
                "Stop the interactive Freebuff session by operator action. "
                "No supported headless stop command exists. Preserve completed "
                "proposal files in the inbox and report usage or authentication "
                "limits to the controller."
            ),
        }

    def verify_workspace_snapshot(self, snapshot: Mapping[str, Any] | None, workspace: Path | str) -> tuple[bool, dict[str, Any]]:
        if not isinstance(snapshot, Mapping) or not snapshot.get("available"):
            return True, {"checked": False}
        current = self._workspace_snapshot(Path(workspace))
        if not current.get("available"):
            return False, {
                "checked": True,
                "reason": "workspace_snapshot_unavailable",
                "before": snapshot.get("entries") or [],
                "after": [],
            }
        before = list(snapshot.get("entries") or [])
        after = list(current.get("entries") or [])
        before_dirty = snapshot.get("dirty_tracked_sha256")
        after_dirty = current.get("dirty_tracked_sha256") or {}
        if not isinstance(before_dirty, Mapping):
            before_dirty = {}
        changed_paths = sorted(
            path
            for path in set(before_dirty) | set(after_dirty)
            if before_dirty.get(path) != after_dirty.get(path)
        )
        if before == after and not changed_paths:
            return True, {"checked": True, "changed": False}
        added = [entry for entry in after if entry not in before]
        removed = [entry for entry in before if entry not in after]
        return False, {
            "checked": True,
            "changed": True,
            "added": added,
            "removed": removed,
            "changed_paths": changed_paths,
            "dirty_tracked_content_changed": bool(changed_paths),
        }


class InboxAdapter(FileInboxWorkerAdapter):
    """Generic file inbox adapter for future external AI providers."""

    adapter_id = "inbox"

    def capabilities(self) -> dict[str, Any]:
        return {
            "adapter_id": self.adapter_id,
            "execution_mode": "operator_attended_or_external",
            "structured_output": True,
            "structured_output_mode": "atomic_json_file_inbox",
            "headless": False,
            "session_continue": False,
            "timeout_control": False,
            "auto_chain": False,
            "requires_operator": True,
            "default_session_minutes": 45,
            "max_session_minutes": 50,
            "workspace_change_guard": False,
            "manual_stop_supported": True,
        }

    def stop_session(self, handle: SessionHandle, reason: str) -> dict[str, Any]:
        return {
            "adapter_id": self.adapter_id,
            "stopped": True,
            "manual": True,
            "reason": reason,
            "instruction": "Stop the external worker and leave completed proposal files in the inbox.",
        }


class FakeWorkerAdapter(FileInboxWorkerAdapter):
    """Deterministic synthetic worker for orchestration tests.

    The fake adapter writes only synthetic proposals derived from the prompt
    assignment and normalized synthetic fixtures. It is test-only and never
    performs real research extraction, network requests, or AI calls.
    """

    adapter_id = "fake"
    supports_manifest_workspace_snapshot = False

    def __init__(self, behavior: Mapping[str, Any] | None = None) -> None:
        self.behavior = dict(behavior or {})

    def capabilities(self) -> dict[str, Any]:
        return {
            "adapter_id": self.adapter_id,
            "execution_mode": "deterministic_test",
            "test_only": True,
            "structured_output": True,
            "structured_output_mode": "atomic_json_file_inbox",
            "headless": True,
            "session_continue": False,
            "timeout_control": True,
            "auto_chain": False,
            "requires_operator": False,
            "default_session_minutes": 45,
            "max_session_minutes": 50,
            "workspace_change_guard": False,
        }

    def prepare_session(self, context: Mapping[str, Any]) -> SessionHandle:
        return super().prepare_session(context)

    def run_session(
        self,
        assignment: Mapping[str, Any],
        *,
        state_root: Path | str,
        behavior: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        merged = dict(self.behavior)
        if behavior:
            merged.update(behavior)
        root = Path(state_root).resolve()
        inbox_relpath = str(assignment.get("inbox_relpath") or "")
        if not inbox_relpath:
            raise QueueError(ID_FORMAT_INVALID, "Assignment has no inbox path.")
        inbox_dir = safe_join(root, *inbox_relpath.split("/"))
        inbox_dir.mkdir(parents=True, exist_ok=True)
        source = assignment.get("source") or {}
        prompt_sha = str(assignment.get("prompt_sha256") or "")
        session_id = str(assignment.get("session_id") or "")
        job_id = str(assignment.get("job_id") or "")
        budget_minutes = int(assignment.get("budget_minutes") or 45)
        started_at = str(assignment.get("started_at") or "")
        entries = [entry for entry in (assignment.get("assigned_episodes") or []) if isinstance(entry, Mapping)]
        interrupt_after = merged.get("interrupt_after")
        usage_limit_after = merged.get("usage_limit_after")
        leave_partial = bool(merged.get("leave_partial", True))
        emit_only = merged.get("emit_episode_ids")
        emit_only_set = {str(item) for item in emit_only} if isinstance(emit_only, (list, tuple, set)) else None
        emitted: list[dict[str, Any]] = []
        partial_path: str | None = None
        stop_reason = "completed_all_assigned"
        interrupted = False
        limit_reported = False
        for entry in entries:
            episode_id = str(entry.get("episode_id") or "")
            if emit_only_set is not None and episode_id not in emit_only_set:
                continue
            if interrupt_after is not None and len(emitted) >= int(interrupt_after):
                interrupted = True
                stop_reason = "interrupted"
                if leave_partial:
                    relpath = f"{inbox_relpath}/.{hashlib.sha256((session_id + episode_id).encode()).hexdigest()[:12]}.json.tmp"
                    target = safe_join(root, *relpath.split("/"))
                    target.parent.mkdir(parents=True, exist_ok=True)
                    atomic_write_bytes(target, b'{"partial": true, "episode_id": "' + episode_id.encode("utf-8") + b'"')
                    partial_path = relpath
                break
            if usage_limit_after is not None and len(emitted) >= int(usage_limit_after):
                stop_reason = "FETCH_USAGE_LIMIT"
                limit_reported = True
                break
            episode = entry.get("episode") or {}
            doc_relpath = str(entry.get("normalized_document_relpath") or "")
            if not doc_relpath:
                continue
            doc_path = safe_join(root, *doc_relpath.split("/"))
            if not doc_path.is_file():
                continue
            normalized_doc = json.loads(doc_path.read_text(encoding="utf-8"))
            is_pri5 = bool(
                merged.get("pri5")
                or merged.get("pri5_profile")
                or merged.get("profile") in {"pri5", PRI5_TEMPLATE_ID, "research-extraction-pri5"}
                or entry.get("template_id") == PRI5_TEMPLATE_ID
                or assignment.get("template_id") == PRI5_TEMPLATE_ID
            )
            if is_pri5:
                proposal = build_pri5_synthetic_proposal(
                    source=source,
                    episode=episode,
                    normalized_doc=normalized_doc,
                    job_id=job_id,
                    session_id=session_id,
                    prompt_sha256=prompt_sha,
                    input_fingerprint=str(entry.get("input_fingerprint") or ""),
                    assigned_chunk_indices=entry.get("assigned_chunk_indices") if isinstance(entry.get("assigned_chunk_indices"), list) else None,
                    chunk_plan=entry.get("extraction_chunk_plan") if isinstance(entry.get("extraction_chunk_plan"), Mapping) else None,
                    adapter_id=self.adapter_id,
                    budget_minutes=budget_minutes,
                    started_at=started_at,
                    source_registry_revision=int(entry.get("registry_revision") or assignment.get("registry_revision") or 1),
                    behavior=merged,
                )
            else:
                proposal = build_synthetic_proposal(
                    source=source,
                    episode=episode,
                    normalized_doc=normalized_doc,
                    job_id=job_id,
                    session_id=session_id,
                    prompt_sha256=prompt_sha,
                    input_fingerprint=str(entry.get("input_fingerprint") or ""),
                    adapter_id=self.adapter_id,
                    budget_minutes=budget_minutes,
                    started_at=started_at,
                    source_registry_revision=int(entry.get("registry_revision") or assignment.get("registry_revision") or 1),
                )
            filename = f"{_safe_slug(episode_id)}-{prompt_sha[:8]}.json"
            target = safe_join(inbox_dir, filename)
            atomic_write_json(target, proposal)
            raw = target.read_bytes()
            emitted.append({
                "episode_id": episode_id,
                "file_name": filename,
                "file_relpath": f"{inbox_relpath}/{filename}",
                "proposal_id": proposal["proposal_id"],
                "proposal_sha256": proposal_fingerprint(proposal),
                "content_sha256": sha256_bytes(raw),
            })
        if limit_reported:
            interrupted = True
        elif interrupted:
            stop_reason = "interrupted"
        elif len(emitted) == 0:
            stop_reason = "no_episodes_emitted"
        return {
            "adapter_id": self.adapter_id,
            "job_id": job_id,
            "session_id": session_id,
            "emitted": emitted,
            "emitted_count": len(emitted),
            "stop_reason": stop_reason,
            "interrupted": interrupted,
            "limit_reported": limit_reported,
            "partial_file_relpath": partial_path,
        }


def _safe_slug(value: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in value.lower())
    cleaned = cleaned.strip("-")
    return cleaned[:80] or "episode"


def _valid_role(role: Any) -> str:
    allowed = {"host", "guest", "teacher", "narrator", "unknown"}
    return str(role) if role in allowed else "unknown"


def build_synthetic_proposal(
    *,
    source: Mapping[str, Any],
    episode: Mapping[str, Any],
    normalized_doc: Mapping[str, Any],
    job_id: str,
    session_id: str,
    prompt_sha256: str,
    input_fingerprint: str,
    adapter_id: str = "fake",
    budget_minutes: int = 45,
    started_at: str = "2026-02-01T12:30:00Z",
    source_registry_revision: int = 1,
) -> dict[str, Any]:
    """Build a structurally valid synthetic draft proposal for tests."""

    source_id = str(source.get("source_id") or normalized_doc.get("source_id") or "")
    episode_id = str(episode.get("episode_id") or normalized_doc.get("episode_id") or "")
    podcast = source.get("podcast") if isinstance(source.get("podcast"), Mapping) else {}
    hosts = podcast.get("hosts") if isinstance(podcast.get("hosts"), list) else []
    speaker_person: Mapping[str, Any] | None = None
    for host in hosts:
        if isinstance(host, Mapping) and isinstance(host.get("person_id"), str) and isinstance(host.get("name"), str):
            speaker_person = host
            break
    if speaker_person is not None:
        speaker = {
            "person_id": speaker_person.get("person_id"),
            "display_name": speaker_person.get("name"),
            "role": _valid_role(speaker_person.get("role") or "host"),
            "attribution_status": "registry_match",
        }
    else:
        speaker = {
            "person_id": None,
            "display_name": "Unknown speaker (synthetic)",
            "role": "unknown",
            "attribution_status": "unconfirmed",
        }
    locators = normalized_doc.get("locators") if isinstance(normalized_doc.get("locators"), list) else []
    locator = dict(locators[0]) if locators and isinstance(locators[0], Mapping) else None
    locator_id: str | None = None
    if locator is not None:
        locator_id = locator.get("locator_id") if isinstance(locator.get("locator_id"), str) else None
        locator.setdefault("official_source_url", episode.get("episode_url"))
        locator.setdefault("transcript_sha256", normalized_doc.get("transcript_sha256"))
    locators_list = [locator] if locator is not None else []
    if locator is None:
        locator_id = None
    source_hash = episode.get("source_record_sha256")
    if not isinstance(source_hash, str) or len(source_hash) != 64:
        source_hash = episode_fingerprint(episode)
    transcript_sha = normalized_doc.get("transcript_sha256")
    if not isinstance(transcript_sha, str) or len(transcript_sha) != 64:
        transcript_sha = hashlib.sha256(b"synthetic").hexdigest()
    normalization_version = str(normalized_doc.get("normalization_version") or "1.0")
    rights = source.get("rights") if isinstance(source.get("rights"), Mapping) else {}
    rights_snapshot = {}
    for dimension in ("acquisition", "processing", "quotation", "publication"):
        decision = rights.get(dimension) if isinstance(rights.get(dimension), Mapping) else {}
        rights_snapshot[dimension] = str(decision.get("status") or "unknown")
    obs_id = f"{source_id}:obs:fake-{hashlib.sha256(episode_id.encode('utf-8')).hexdigest()[:8]}"
    scriptural_ref = "Exodus 3"
    relationship = {
        "reference": scriptural_ref,
        "role": "primary",
        "relationship_type": "primary_passage",
        "relationship_basis": "explicit",
        "basis_note": "Synthetic placeholder generated by the deterministic test worker.",
    }
    if locator_id:
        relationship["source_locator_id"] = locator_id
    observation: dict[str, Any] = {
        "schema_version": "1.0",
        "observation_id": obs_id,
        "source_id": source_id,
        "episode_id": episode_id,
        "speaker": speaker,
        "observation": "Synthetic placeholder observation generated by the deterministic fake worker.",
        "speaker_argument": {
            "summary": "Synthetic placeholder summary generated by the deterministic test worker.",
            "source_locators": locators_list,
        },
        "primary_scripture_references": [scriptural_ref],
        "related_scripture_references": [],
        "scripture_relationships": [relationship],
        "research_subjects": ["biblical_narrative"],
        "evidence_classifications": ["secondary_source_interpretation"],
        "research_domain": "Synthetic fake-worker placeholder domain",
        "historical_cultural_context": "Synthetic placeholder: no historical claim is made.",
        "original_language_observations": [],
        "interpretive_qualifications": ["Synthetic placeholder qualification."],
        "competing_interpretations": [],
        "verified_evidence": [],
        "evidence_boundary_note": "Synthetic placeholder: speaker argument only; no independent verification is claimed.",
        "ai_assisted": True,
        "ai_disclosure": "AI-assisted draft research derived from synthetic material. Not formally reviewed scholarship.",
        "source_grounding_status": "unverified",
        "duplicate_status": "unique",
        "review_status": "draft",
        "editorial_disposition": "pending",
        "publication_eligibility": "ineligible",
        "publication_status": "draft",
        "rights": rights_snapshot,
        "provenance": {
            "source_registry_revision": int(source_registry_revision),
            "source_record_sha256": source_hash,
            "transcript_sha256": transcript_sha,
            "normalization_engine_version": normalization_version,
        },
        "revision": 1,
    }
    hash8 = proposal_id_hash8(
        source_id=source_id,
        job_id=job_id,
        episode_id=episode_id,
        input_fingerprint_value=input_fingerprint,
    )
    envelope: dict[str, Any] = {
        "schema_version": "1.0",
        "proposal_id": f"{source_id}:prop:{job_id}:{episode_id}:{hash8}",
        "job_id": job_id,
        "source_id": source_id,
        "episode_id": episode_id,
        "prompt_sha256": prompt_sha256,
        "input_fingerprint": input_fingerprint,
        "session": {
            "worker_adapter": adapter_id,
            "session_id": session_id,
            "model_label": "unspecified",
            "budget_minutes": int(budget_minutes),
            "started_at": started_at,
            "ended_at": started_at,
        },
        "proposed_at": started_at,
        "episode_coverage_notes": "Synthetic fake-worker placeholder. No real research extraction was performed.",
        "observations": [observation],
        "non_research_reason": None,
    }
    computed = proposal_fingerprint(envelope)
    observation["provenance"]["proposal_sha256"] = computed
    envelope["proposal_sha256"] = computed
    return envelope


ADAPTERS: dict[str, type[WorkerAdapter]] = {
    FreebuffInteractiveAdapter.adapter_id: FreebuffInteractiveAdapter,
    InboxAdapter.adapter_id: InboxAdapter,
    FakeWorkerAdapter.adapter_id: FakeWorkerAdapter,
}


def get_worker_adapter(adapter_id: str, *, behavior: Mapping[str, Any] | None = None) -> WorkerAdapter:
    if adapter_id == FakeWorkerAdapter.adapter_id:
        return FakeWorkerAdapter(behavior=behavior)
    cls = ADAPTERS.get(adapter_id)
    if cls is None:
        raise QueueError(WORKER_UNKNOWN_ADAPTER, "Unknown worker adapter.", adapter_id=adapter_id)
    return cls()


def validate_adapter_id(adapter_id: str) -> str:
    if adapter_id not in ADAPTERS:
        raise QueueError(WORKER_UNKNOWN_ADAPTER, "Unknown worker adapter.", adapter_id=adapter_id)
    return adapter_id


def assert_job_adapter(adapter_id: str, job: Mapping[str, Any]) -> None:
    if adapter_id != job.get("worker_adapter"):
        raise QueueError(
            WORKER_ADAPTER_MISMATCH,
            "Worker adapter does not match the job worker adapter.",
            expected=job.get("worker_adapter"),
            actual=adapter_id,
        )


def adapter_for_job(job: Mapping[str, Any]) -> WorkerAdapter:
    return get_worker_adapter(str(job.get("worker_adapter") or ""))


__all__ = [
    "ADAPTERS",
    "AUTH_OR_USAGE_CODES",
    "FakeWorkerAdapter",
    "FileInboxWorkerAdapter",
    "FreebuffInteractiveAdapter",
    "InboxAdapter",
    "MAX_PROPOSAL_BYTES",
    "ProposalFile",
    "SessionHandle",
    "WorkerAdapter",
    "adapter_for_job",
    "assert_job_adapter",
    "build_synthetic_proposal",
    "build_pri5_synthetic_proposal",
    "get_worker_adapter",
    "validate_adapter_id",
]
