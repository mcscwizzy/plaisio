"""High-level PRI4 job queue service shared by CLI and Research Console.

This module owns orchestration business logic: enqueueing per-episode jobs,
starting worker sessions, generating self-contained continuation prompts,
ingesting proposals from the atomic inbox, lease recovery, pause/resume/retry/
cancel, history, status, and prompt template management. It writes only under
the isolated ignored state root and never writes tracked files.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from typing import Any, Iterator, Mapping

from .errors import (
    FIELD_VALUE_INVALID,
    ID_FORMAT_INVALID,
    MAX_ATTEMPTS_EXCEEDED,
    NORMALIZED_TRANSCRIPT_REQUIRED,
    OBSERVATION_SOURCE_UNKNOWN,
    PROCESSING_NOT_AUTHORIZED,
    PROMPT_TEMPLATE_ACTIVE_MISSING,
    PROMPT_TEMPLATE_CONFIRMATION_REQUIRED,
    PROMPT_TEMPLATE_HASH_MISMATCH,
    PROMPT_TEMPLATE_ROLLBACK_UNAVAILABLE,
    PROMPT_TEMPLATE_VERSION_UNKNOWN,
    PROPOSAL_ASSIGNMENT_MISMATCH,
    PROPOSAL_ASSIGNMENT_SUPERSEDED,
    PROPOSAL_CHUNK_COVERAGE_INVALID,
    PROPOSAL_CONFLICT,
    PROPOSAL_DUPLICATE,
    PROPOSAL_JOB_NOT_ACTIVE,
    PROPOSAL_MALFORMED,
    PROPOSAL_SESSION_UNKNOWN,
    PROPOSAL_TOO_LARGE,
    PROPOSAL_WORKER_ADAPTER_MISMATCH,
    QUEUE_BATCH_INVALID,
    QUEUE_DRY_RUN_WRITE,
    QUEUE_EPISODE_DUPLICATE,
    QUEUE_EPISODE_EMPTY,
    QUEUE_EPISODE_UNKNOWN,
    QUEUE_INVALID_STATE_TRANSITION,
    QUEUE_JOB_NOT_ACTIVE,
    QUEUE_JOB_PAUSED,
    QUEUE_JOB_TERMINAL,
    QUEUE_JOB_UNKNOWN,
    QUEUE_LEASE_ACTIVE,
    QUEUE_LEASE_EXPIRED,
    QUEUE_LEASE_RECOVERED,
    QUEUE_SCHEMA_UNSUPPORTED,
    SESSION_AUTH_LIMIT,
    SESSION_USAGE_LIMIT,
    WORKER_ADAPTER_MISMATCH,
    WORKER_INTERNAL_CUTOFF_INVALID,
    WORKER_SESSION_BUDGET_INVALID,
    WORKER_WORKSPACE_TRACKED_CHANGES,
)
from .fingerprints import (
    canonical_json,
    canonical_sha256,
    episode_fingerprint,
    input_fingerprint,
    proposal_fingerprint,
    sha256_bytes,
    sha256_text,
)
from .prompts import (
    BASE_TEMPLATE_ID,
    BASE_TEMPLATE_PATH,
    PRI5_TEMPLATE_ID,
    PRI5_TEMPLATE_PATH,
    PROMPT_SCHEMA_VERSION,
    PromptTemplateError,
    render_template,
    sanitize_untrusted_json,
    template_sha256,
    validate_template_content,
)
from .chunking import (
    build_extraction_chunk_plan,
    evaluate_chunk_coverage,
    select_assigned_chunks,
    validate_proposal_chunk_coverage,
)
from .queue import (
    DEFAULT_BATCH_SIZE,
    DEFAULT_INTERNAL_CUTOFF_MINUTES,
    DEFAULT_LEASE_SECONDS,
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_SESSION_BUDGET_MINUTES,
    JOB_ID_RE,
    MAX_SESSION_BUDGET_MINUTES,
    MIN_SESSION_BUDGET_MINUTES,
    QueueError,
    QueueStore,
    SESSION_ID_RE,
    append_error,
    append_event,
    get_episode_tx,
    get_job_tx,
    get_session_tx,
    now_iso,
    plus_minutes,
    plus_seconds,
    transition_episode_tx,
    transition_job_tx,
)
from .security import SecurityError, safe_join
from .storage import (
    StateStore,
    atomic_write_json,
    episode_key,
    resolve_state_root,
)
from .validators import (
    find_episode_in_source,
    find_source,
    load_source_episodes,
    validate_proposal,
)
from .workers import (
    AUTH_OR_USAGE_CODES,
    MAX_PROPOSAL_BYTES,
    ProposalFile,
    WorkerAdapter,
    adapter_for_job,
    get_worker_adapter,
    validate_adapter_id,
)

ROOT = Path(__file__).resolve().parents[3]
WORD_RE = re.compile(r"[a-z0-9']+")
SENSITIVE_KEY_MARKERS = ("token", "secret", "password", "passwd", "api_key", "apikey", "credential", "cookie", "authorization")


def _as_mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _json_loads_or(value: Any, fallback: Any = None) -> Any:
    if not isinstance(value, str):
        return fallback
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return fallback


def _redact_value(value: Any, *, depth: int = 0) -> Any:
    if depth > 6:
        return "[truncated]"
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            lowered = key_text.casefold()
            if any(marker in lowered for marker in SENSITIVE_KEY_MARKERS):
                result[key_text] = "[redacted]"
            else:
                result[key_text] = _redact_value(item, depth=depth + 1)
        return result
    if isinstance(value, list):
        return [_redact_value(item, depth=depth + 1) for item in value[:100]]
    if isinstance(value, str):
        return value[:500]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:500]


def sanitize_errors(errors: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for error in errors:
        if not isinstance(error, Mapping):
            continue
        item: dict[str, Any] = {
            "code": str(error.get("code") or "PROPOSAL_MALFORMED"),
            "path": str(error.get("path") or "proposal")[:200],
            "message": str(error.get("message") or "Proposal validation failed.")[:400],
        }
        if isinstance(error.get("details"), Mapping):
            item["details"] = _redact_value(dict(error["details"]))
        cleaned.append(item)
    return cleaned


def _first_error_code(errors: list[Mapping[str, Any]], fallback: str = PROPOSAL_MALFORMED) -> str:
    for error in errors:
        if isinstance(error, Mapping) and error.get("code"):
            return str(error["code"])
    return fallback


def _relative_to_root(root: Path, path: Path) -> str | None:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError):
        return None


def _registry_revision(registry: Mapping[str, Any], source: Mapping[str, Any]) -> int:
    value = registry.get("registry_revision")
    if value is None:
        value = source.get("revision")
    try:
        revision = int(value)
    except (TypeError, ValueError):
        revision = 1
    return max(1, revision)


def _processing_authorized(source: Mapping[str, Any]) -> bool:
    rights = source.get("rights") if isinstance(source.get("rights"), Mapping) else {}
    decision = rights.get("processing") if isinstance(rights.get("processing"), Mapping) else {}
    return (
        decision.get("status") == "granted"
        and isinstance(decision.get("evidence_ref"), str)
        and bool(str(decision.get("evidence_ref")).strip())
        and isinstance(decision.get("decided_at"), str)
        and bool(str(decision.get("decided_at")).strip())
    )


def _source_people(source: Mapping[str, Any]) -> list[dict[str, Any]]:
    people: list[dict[str, Any]] = []
    podcast = source.get("podcast") if isinstance(source.get("podcast"), Mapping) else {}
    for key in ("hosts", "guests"):
        values = podcast.get(key) if isinstance(podcast.get(key), list) else []
        for person in values:
            if isinstance(person, Mapping):
                people.append(dict(person))
    return people


def _episode_speaker_names(episode: Mapping[str, Any], source: Mapping[str, Any]) -> list[str]:
    people = {str(person.get("person_id")): str(person.get("name") or "") for person in _source_people(source)}
    names: list[str] = []
    for speaker in episode.get("speakers") or []:
        if isinstance(speaker, Mapping):
            person_id = speaker.get("person_id")
            if isinstance(person_id, str) and person_id in people:
                names.append(people[person_id])
    return names


class PodcastQueueService:
    """Reusable queue/worker orchestration service (CLI and console reuse)."""

    def __init__(
        self,
        state_dir: Path | str | None = None,
        *,
        root: Path | str = ROOT,
        clock: Any = None,
        registry_path: Path | str | None = None,
        dry_run: bool = False,
    ) -> None:
        self.root = Path(root).resolve()
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.registry_path = Path(registry_path) if registry_path is not None else self.root / "framework/research/podcasts/sources.json"
        self.state_root = resolve_state_root(state_dir, root=self.root)
        self.dry_run = bool(dry_run)
        self.state = StateStore(self.state_root, dry_run=self.dry_run)
        self.queue = QueueStore(self.state_root, root=self.root, clock=self.clock, dry_run=self.dry_run)
        if not self.dry_run:
            self._ensure_base_template()

    # ------------------------------------------------------------------
    # Templates

    def _ensure_base_template(self) -> None:
        active = self.queue.get_active_template(BASE_TEMPLATE_ID)
        if active is not None:
            return
        tracked_content = BASE_TEMPLATE_PATH.read_text(encoding="utf-8")
        template = self.queue.get_template(BASE_TEMPLATE_ID, 1)
        if template is None:
            template = self.queue.create_template_version(
                BASE_TEMPLATE_ID,
                tracked_content,
                created_by="system:seed",
                notes="Tracked base prompt template v1",
            )
        self.queue.activate_template(
            BASE_TEMPLATE_ID,
            int(template["version"]),
            actor="system:seed",
            note="Initial base template activation",
            confirm=True,
        )
        if template_sha256(str(template.get("content") or "")) != template.get("sha256"):
            raise QueueError(PROMPT_TEMPLATE_HASH_MISMATCH, "Seeded template hash does not match stored content.")

    def _ensure_pri5_template(self) -> None:
        active = self.queue.get_active_template(PRI5_TEMPLATE_ID)
        if active is not None:
            return
        tracked_content = PRI5_TEMPLATE_PATH.read_text(encoding="utf-8")
        template = self.queue.get_template(PRI5_TEMPLATE_ID, 1)
        if template is None:
            template = self.queue.create_template_version(
                PRI5_TEMPLATE_ID,
                tracked_content,
                created_by="system:seed",
                notes="Tracked PRI5 structured research extraction prompt template v1",
            )
        self.queue.activate_template(
            PRI5_TEMPLATE_ID,
            int(template["version"]),
            actor="system:seed",
            note="Initial PRI5 template activation",
            confirm=True,
        )
        if template_sha256(str(template.get("content") or "")) != template.get("sha256"):
            raise QueueError(PROMPT_TEMPLATE_HASH_MISMATCH, "Seeded PRI5 template hash does not match stored content.")

    def _active_template_or_error(self, template_id: str = BASE_TEMPLATE_ID) -> dict[str, Any]:
        template = self.queue.get_active_template(template_id)
        if template is None:
            tracked_path = BASE_TEMPLATE_PATH if template_id == BASE_TEMPLATE_ID else (
                PRI5_TEMPLATE_PATH if template_id == PRI5_TEMPLATE_ID else None
            )
            if tracked_path is not None:
                content = tracked_path.read_text(encoding="utf-8")
                return {
                    "template_id": template_id,
                    "version": 1,
                    "sha256": template_sha256(content),
                    "content": content,
                    "status": "active",
                    "variables_json": "[]",
                }
            raise QueueError(PROMPT_TEMPLATE_ACTIVE_MISSING, "Template has no active version.", template_id=template_id)
        return template

    def _wrap_prompt_error(self, exc: PromptTemplateError) -> QueueError:
        return QueueError(exc.code, exc.message, **exc.details)

    def list_templates(self, template_id: str | None = None) -> dict[str, Any]:
        rows = self.queue.list_templates(template_id)
        active = {
            row["template_id"]: int(row["version"])
            for row in rows
            if row.get("status") == "active"
        }
        versions = []
        for row in rows:
            versions.append({
                "template_id": row.get("template_id"),
                "version": int(row.get("version") or 0),
                "sha256": row.get("sha256"),
                "status": row.get("status"),
                "active": int(active.get(row.get("template_id"), 0)) == int(row.get("version") or 0),
                "created_at": row.get("created_at"),
                "created_by": row.get("created_by"),
                "notes": row.get("notes"),
                "parent_version": row.get("parent_version"),
            })
        return {"schema_version": "1.0", "templates": versions}

    def show_template(self, template_id: str, version: int | None = None) -> dict[str, Any]:
        if version is None:
            row = self._active_template_or_error(template_id)
        else:
            row = self.queue.get_template(template_id, int(version))
            if row is None:
                raise QueueError(
                    PROMPT_TEMPLATE_VERSION_UNKNOWN,
                    "Prompt template version does not exist.",
                    template_id=template_id,
                    version=int(version),
                )
        return {
            "schema_version": "1.0",
            "template_id": row.get("template_id"),
            "version": int(row.get("version") or 0),
            "sha256": row.get("sha256"),
            "content": row.get("content"),
            "status": row.get("status"),
            "created_at": row.get("created_at"),
            "created_by": row.get("created_by"),
            "notes": row.get("notes"),
            "parent_version": row.get("parent_version"),
        }

    def diff_template_versions(
        self,
        template_id: str,
        from_version: int,
        to_version: int,
    ) -> dict[str, Any]:
        old = self.queue.get_template(template_id, int(from_version))
        if old is None:
            raise QueueError(
                PROMPT_TEMPLATE_VERSION_UNKNOWN,
                "Prompt template version does not exist.",
                template_id=template_id,
                version=int(from_version),
            )
        new = self.queue.get_template(template_id, int(to_version))
        if new is None:
            raise QueueError(
                PROMPT_TEMPLATE_VERSION_UNKNOWN,
                "Prompt template version does not exist.",
                template_id=template_id,
                version=int(to_version),
            )
        diff_lines = list(difflib.unified_diff(
            str(old.get("content") or "").splitlines(),
            str(new.get("content") or "").splitlines(),
            fromfile=f"{template_id}-v{from_version}",
            tofile=f"{template_id}-v{to_version}",
            lineterm="",
        ))
        return {
            "schema_version": "1.0",
            "template_id": template_id,
            "from": {"version": int(old.get("version") or 0), "sha256": old.get("sha256")},
            "to": {"version": int(new.get("version") or 0), "sha256": new.get("sha256")},
            "changed": old.get("sha256") != new.get("sha256"),
            "diff": "\n".join(diff_lines),
        }

    def create_template_version(
        self,
        template_id: str,
        content: str,
        *,
        created_by: str = "operator",
        notes: str | None = None,
        dry_run: bool | None = None,
    ) -> dict[str, Any]:
        if self.dry_run or dry_run:
            errors = validate_template_content(content)
            if errors:
                first = errors[0]
                raise QueueError(first["code"], first["message"], **dict(first.get("details") or {}))
            return {
                "dry_run": True,
                "status": "planned",
                "template_id": template_id,
                "sha256": template_sha256(content),
                "writes": 0,
            }
        try:
            row = self.queue.create_template_version(template_id, content, created_by=created_by, notes=notes)
        except PromptTemplateError as exc:
            raise self._wrap_prompt_error(exc) from exc
        return {
            "schema_version": "1.0",
            "created": True,
            "template_id": row["template_id"],
            "version": int(row["version"]),
            "sha256": row["sha256"],
            "status": row["status"],
            "created_at": row["created_at"],
        }

    def activate_template(
        self,
        template_id: str,
        version: int,
        *,
        actor: str = "operator",
        note: str | None = None,
        confirm: bool = True,
        dry_run: bool | None = None,
    ) -> dict[str, Any]:
        if not confirm:
            raise QueueError(PROMPT_TEMPLATE_CONFIRMATION_REQUIRED, "Template activation requires explicit confirmation.")
        if self.dry_run or dry_run:
            return {"dry_run": True, "status": "planned", "template_id": template_id, "version": int(version), "writes": 0}
        return self.queue.activate_template(template_id, int(version), actor=actor, note=note, confirm=confirm)

    def rollback_template(
        self,
        template_id: str,
        *,
        to_version: int | None = None,
        actor: str = "operator",
        note: str | None = None,
        confirm: bool = True,
        dry_run: bool | None = None,
    ) -> dict[str, Any]:
        if not confirm:
            raise QueueError(PROMPT_TEMPLATE_CONFIRMATION_REQUIRED, "Template rollback requires explicit confirmation.")
        if self.dry_run or dry_run:
            return {"dry_run": True, "status": "planned", "template_id": template_id, "to_version": to_version, "writes": 0}
        return self.queue.rollback_template(template_id, to_version=to_version, actor=actor, note=note, confirm=confirm)

    def template_history(self, template_id: str | None = None) -> dict[str, Any]:
        return {
            "schema_version": "1.0",
            "template_id": template_id,
            "versions": [
                {
                    "template_id": row.get("template_id"),
                    "version": int(row.get("version") or 0),
                    "sha256": row.get("sha256"),
                    "status": row.get("status"),
                    "created_at": row.get("created_at"),
                    "created_by": row.get("created_by"),
                    "notes": row.get("notes"),
                }
                for row in self.queue.list_templates(template_id)
            ],
            "events": self.queue.template_events(template_id),
        }

    # ------------------------------------------------------------------
    # Registry and episode material

    def _load_registry(self, registry_path: Path | str | None = None) -> tuple[dict[str, Any], Path]:
        path = Path(registry_path) if registry_path is not None else self.registry_path
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise QueueError(
                FIELD_VALUE_INVALID,
                "Could not load source registry.",
                error=type(exc).__name__,
            ) from exc
        if not isinstance(payload, dict):
            raise QueueError(FIELD_VALUE_INVALID, "Source registry must be a JSON object.")
        return payload, path

    def _resolve_episode_material(
        self,
        source: Mapping[str, Any],
        episode_id: str,
        *,
        registry_revision: int,
        base_dir: Path,
    ) -> dict[str, Any]:
        source_id = str(source.get("source_id") or "")
        registry_episode = find_episode_in_source(source, episode_id, base_dir=base_dir)
        checkpoint = self.state.latest_checkpoint(source_id, "normalization", episode_id, status="complete")
        if checkpoint is None:
            if registry_episode is None:
                raise QueueError(
                    QUEUE_EPISODE_UNKNOWN,
                    "Episode is not known from the source registry or normalization checkpoints.",
                    source_id=source_id,
                    episode_id=episode_id,
                )
            raise QueueError(
                NORMALIZED_TRANSCRIPT_REQUIRED,
                "A complete normalization checkpoint is required before a research job can be queued.",
                source_id=source_id,
                episode_id=episode_id,
            )
        output = checkpoint.get("output")
        episode = dict(output) if isinstance(output, Mapping) else (dict(registry_episode) if registry_episode else None)
        if episode is None:
            raise QueueError(
                QUEUE_EPISODE_UNKNOWN,
                "Normalization checkpoint has no episode metadata.",
                source_id=source_id,
                episode_id=episode_id,
            )
        details = checkpoint.get("details") if isinstance(checkpoint.get("details"), Mapping) else {}
        doc_sha = details.get("normalized_document_sha256")
        if not isinstance(doc_sha, str) or len(doc_sha) != 64:
            raise QueueError(
                NORMALIZED_TRANSCRIPT_REQUIRED,
                "Normalization checkpoint has no normalized document hash.",
                source_id=source_id,
                episode_id=episode_id,
            )
        doc_path = self.state.normalized_path(source_id, episode_id, doc_sha)
        if not doc_path.is_file():
            raise QueueError(
                NORMALIZED_TRANSCRIPT_REQUIRED,
                "Normalized transcript document is missing from local state.",
                source_id=source_id,
                episode_id=episode_id,
            )
        try:
            document = json.loads(doc_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise QueueError(
                NORMALIZED_TRANSCRIPT_REQUIRED,
                "Normalized transcript document is unreadable.",
                source_id=source_id,
                episode_id=episode_id,
            ) from exc
        if not isinstance(document, Mapping) or document.get("source_id") != source_id or document.get("episode_id") != episode_id:
            raise QueueError(
                NORMALIZED_TRANSCRIPT_REQUIRED,
                "Normalized transcript document does not match the episode.",
                source_id=source_id,
                episode_id=episode_id,
            )
        if document.get("normalized_document_sha256") != doc_sha:
            raise QueueError(
                NORMALIZED_TRANSCRIPT_REQUIRED,
                "Normalized transcript document hash does not match its checkpoint.",
                source_id=source_id,
                episode_id=episode_id,
            )
        transcript_sha = details.get("transcript_sha256") or document.get("transcript_sha256")
        if not isinstance(transcript_sha, str) or len(transcript_sha) != 64:
            raise QueueError(
                NORMALIZED_TRANSCRIPT_REQUIRED,
                "Normalized transcript document has no source transcript hash.",
                source_id=source_id,
                episode_id=episode_id,
            )
        source_record_sha = episode.get("source_record_sha256")
        if not isinstance(source_record_sha, str) or len(source_record_sha) != 64:
            source_record_sha = episode_fingerprint(episode)
            episode["source_record_sha256"] = source_record_sha
        relpath = _relative_to_root(self.state_root, doc_path)
        if relpath is None:
            raise SecurityError("STATE_PATH_UNSAFE", "Normalized document must live under the state root.")
        base_fp = canonical_sha256({
            "registry_revision": int(registry_revision),
            "episode_id": episode_id,
            "episode_source_record_sha256": source_record_sha,
            "transcript_sha256": transcript_sha,
            "normalized_document_sha256": doc_sha,
            "schema_version": "1.0",
        })
        return {
            "episode_id": episode_id,
            "episode": episode,
            "normalized_document": document,
            "normalized_document_sha256": doc_sha,
            "normalized_document_relpath": relpath,
            "normalized_document_path": str(doc_path),
            "transcript_sha256": transcript_sha,
            "episode_source_record_sha256": source_record_sha,
            "base_input_fingerprint": base_fp,
            "registry_revision": int(registry_revision),
            "normalization_version": str(
                details.get("normalization_version")
                or document.get("normalization_version")
                or "1.0"
            ),
            "locator_types": list(document.get("locator_types") or episode.get("transcript", {}).get("locator_types") or []),
            "page_count": document.get("page_count") if document.get("page_count") is not None else episode.get("transcript", {}).get("page_count"),
        }

    # ------------------------------------------------------------------
    # Enqueue

    def enqueue_job(
        self,
        *,
        source_id: str,
        episode_ids: list[str] | tuple[str, ...],
        registry_path: Path | str | None = None,
        stage: str = "research-extraction",
        adapter: str = "freebuff-interactive",
        template_id: str = BASE_TEMPLATE_ID,
        batch_size: int = DEFAULT_BATCH_SIZE,
        session_budget_minutes: int = DEFAULT_SESSION_BUDGET_MINUTES,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        priority: int = 0,
        dry_run: bool | None = None,
    ) -> dict[str, Any]:
        effective_dry = self.dry_run or bool(dry_run)
        if not isinstance(episode_ids, (list, tuple)) or not episode_ids:
            raise QueueError(QUEUE_EPISODE_EMPTY, "At least one episode_id is required.")
        if any(not isinstance(item, str) or not item.strip() for item in episode_ids):
            raise QueueError(QUEUE_EPISODE_UNKNOWN, "Every episode_id must be a non-empty string.")
        if len(set(episode_ids)) != len(episode_ids):
            duplicates = sorted({item for item in episode_ids if list(episode_ids).count(item) > 1})
            raise QueueError(QUEUE_EPISODE_DUPLICATE, "Duplicate episode_id in job assignment.", episode_ids=duplicates)
        if not isinstance(batch_size, int) or isinstance(batch_size, bool) or batch_size < 1:
            raise QueueError(QUEUE_BATCH_INVALID, "batch_size must be a positive integer.")
        if not isinstance(max_attempts, int) or isinstance(max_attempts, bool) or max_attempts < 1:
            raise QueueError(FIELD_VALUE_INVALID, "max_attempts must be a positive integer.")
        if not isinstance(session_budget_minutes, int) or isinstance(session_budget_minutes, bool) or not (
            MIN_SESSION_BUDGET_MINUTES <= session_budget_minutes <= MAX_SESSION_BUDGET_MINUTES
        ):
            raise QueueError(
                WORKER_SESSION_BUDGET_INVALID,
                "Session budget must be an integer between 45 and 50 minutes.",
                budget_minutes=session_budget_minutes,
            )
        validate_adapter_id(adapter)
        registry, _ = self._load_registry(registry_path)
        source = find_source(registry, source_id)
        if source is None:
            raise QueueError(OBSERVATION_SOURCE_UNKNOWN, "Unknown source_id in registry.", source_id=source_id)
        registry_revision = _registry_revision(registry, source)
        if template_id == PRI5_TEMPLATE_ID and not effective_dry:
            self._ensure_pri5_template()
        template = self._active_template_or_error(template_id)
        if template_sha256(str(template.get("content") or "")) != template.get("sha256"):
            raise QueueError(PROMPT_TEMPLATE_HASH_MISMATCH, "Active template content does not match its recorded hash.", template_id=template_id)
        materials: list[dict[str, Any]] = []
        for episode_id in episode_ids:
            materials.append(
                self._resolve_episode_material(
                    source,
                    episode_id,
                    registry_revision=registry_revision,
                    base_dir=self.root,
                )
            )
        job_input_fingerprint = canonical_sha256({
            "source_id": source_id,
            "stage": stage,
            "registry_revision": registry_revision,
            "template_id": template_id,
            "template_version": int(template["version"]),
            "template_sha256": template["sha256"],
            "episodes": [
                {
                    "episode_id": item["episode_id"],
                    "base_input_fingerprint": item["base_input_fingerprint"],
                }
                for item in materials
            ],
            "schema_version": "1.0",
        })
        source_json = json.dumps(source, ensure_ascii=False, sort_keys=True)
        source_fingerprint = canonical_sha256(source)
        now = self.queue.now()
        if effective_dry:
            return {
                "dry_run": True,
                "status": "planned",
                "writes": 0,
                "source_id": source_id,
                "stage": stage,
                "episode_ids": list(episode_ids),
                "adapter": adapter,
                "batch_size": batch_size,
                "session_budget_minutes": session_budget_minutes,
                "max_attempts": max_attempts,
                "priority": priority,
                "template": {
                    "template_id": template_id,
                    "version": int(template["version"]),
                    "sha256": template["sha256"],
                },
                "input_fingerprint": job_input_fingerprint,
            }
        with self.queue.transaction() as conn:
            conn.execute(
                """
                INSERT INTO sources(source_id, registry_revision, source_fingerprint, source_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    registry_revision = excluded.registry_revision,
                    source_fingerprint = excluded.source_fingerprint,
                    source_json = excluded.source_json,
                    updated_at = excluded.updated_at
                """,
                (source_id, registry_revision, source_fingerprint, source_json, now, now),
            )
            next_id_row = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS next_id FROM jobs").fetchone()
            next_id = int(next_id_row["next_id"]) if next_id_row is not None else 1
            job_id = f"job-{next_id:06d}"
            conn.execute(
                """
                INSERT INTO jobs(
                    id, job_id, source_id, stage, status, priority, worker_adapter,
                    batch_size, session_budget_minutes, max_attempts,
                    template_id, template_version, template_sha256,
                    input_fingerprint, registry_revision, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    next_id,
                    job_id,
                    source_id,
                    stage,
                    priority,
                    adapter,
                    batch_size,
                    session_budget_minutes,
                    max_attempts,
                    template_id,
                    int(template["version"]),
                    template["sha256"],
                    job_input_fingerprint,
                    registry_revision,
                    now,
                    now,
                ),
            )
            for ordinal, item in enumerate(materials, start=1):
                episode_id = item["episode_id"]
                conn.execute(
                    """
                    INSERT INTO job_episodes(
                        job_id, source_id, episode_id, stage, ordinal, status,
                        base_input_fingerprint, registry_revision,
                        episode_source_record_sha256, transcript_sha256,
                        normalized_document_sha256, normalized_document_relpath,
                        template_version, template_sha256, attempt_count,
                        max_attempts, revision, episode_json
                    ) VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 0, ?)
                    """,
                    (
                        job_id,
                        source_id,
                        episode_id,
                        stage,
                        ordinal,
                        item["base_input_fingerprint"],
                        registry_revision,
                        item["episode_source_record_sha256"],
                        item["transcript_sha256"],
                        item["normalized_document_sha256"],
                        item["normalized_document_relpath"],
                        int(template["version"]),
                        template["sha256"],
                        max_attempts,
                        json.dumps(item["episode"], ensure_ascii=False, sort_keys=True),
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO artifacts(source_id, episode_id, artifact_type, sha256, relpath, provenance_json, created_at)
                    VALUES (?, ?, 'normalized_transcript', ?, ?, ?, ?)
                    ON CONFLICT(source_id, episode_id, artifact_type, sha256) DO NOTHING
                    """,
                    (
                        source_id,
                        episode_id,
                        item["normalized_document_sha256"],
                        item["normalized_document_relpath"],
                        json.dumps({
                            "transcript_sha256": item["transcript_sha256"],
                            "normalization_version": item["normalization_version"],
                        }, ensure_ascii=False, sort_keys=True),
                        now,
                    ),
                )
            append_event(
                conn,
                job_id=job_id,
                source_id=source_id,
                stage=stage,
                event_type="job_enqueued",
                to_state="pending",
                actor="operator",
                details={
                    "episode_ids": list(episode_ids),
                    "worker_adapter": adapter,
                    "template_id": template_id,
                    "template_version": int(template["version"]),
                    "template_sha256": template["sha256"],
                    "session_budget_minutes": session_budget_minutes,
                    "batch_size": batch_size,
                    "max_attempts": max_attempts,
                    "input_fingerprint": job_input_fingerprint,
                },
                timestamp=now,
            )
            for item in materials:
                append_event(
                    conn,
                    job_id=job_id,
                    source_id=source_id,
                    episode_id=item["episode_id"],
                    stage=stage,
                    event_type="episode_enqueued",
                    to_state="pending",
                    actor="operator",
                    details={
                        "base_input_fingerprint": item["base_input_fingerprint"],
                        "template_version": int(template["version"]),
                        "template_sha256": template["sha256"],
                    },
                    timestamp=now,
                )
        return {
            "schema_version": "1.0",
            "created": True,
            "job_id": job_id,
            "source_id": source_id,
            "stage": stage,
            "status": "pending",
            "episode_ids": list(episode_ids),
            "adapter": adapter,
            "batch_size": batch_size,
            "session_budget_minutes": session_budget_minutes,
            "max_attempts": max_attempts,
            "priority": priority,
            "template": {
                "template_id": template_id,
                "version": int(template["version"]),
                "sha256": template["sha256"],
            },
            "input_fingerprint": job_input_fingerprint,
        }

    # ------------------------------------------------------------------
    # Next prompt / session start

    def _job_rows_for_prompt(
        self,
        conn: Any,
        job: Mapping[str, Any],
        *,
        new_session: bool,
        now: str,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any] | None]:
        job_id = str(job["job_id"])
        status = str(job.get("status"))
        if status in ("completed", "cancelled"):
            raise QueueError(QUEUE_JOB_TERMINAL, "Job is terminal and cannot start a new worker session.", job_id=job_id, status=status)
        if status == "paused":
            raise QueueError(QUEUE_JOB_PAUSED, "Job is paused; resume it before starting a new session.", job_id=job_id)
        if status in ("failed", "review_required", "retry_wait"):
            raise QueueError(
                QUEUE_JOB_NOT_ACTIVE,
                "Job requires retry before starting a new worker session.",
                job_id=job_id,
                status=status,
            )
        active = conn.execute(
            "SELECT * FROM sessions WHERE job_id = ? AND status = 'active' ORDER BY started_at DESC, session_id DESC LIMIT 1",
            (job_id,),
        ).fetchone()
        active_session = dict(active) if active is not None else None
        if active_session is not None:
            expired = str(active_session.get("lease_expires_at") or "") <= now
            if not new_session:
                if expired:
                    raise QueueError(
                        QUEUE_LEASE_EXPIRED,
                        "Active session lease expired; run queue recover or request a new session explicitly.",
                        job_id=job_id,
                        session_id=active_session.get("session_id"),
                    )
                raise QueueError(
                    QUEUE_LEASE_ACTIVE,
                    "An active session holds the lease; use recover or request a new session explicitly.",
                    job_id=job_id,
                    session_id=active_session.get("session_id"),
                    lease_expires_at=active_session.get("lease_expires_at"),
                )
        episodes = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM job_episodes WHERE job_id = ? ORDER BY ordinal ASC",
                (job_id,),
            ).fetchall()
        ]
        completed = [row for row in episodes if row.get("status") == "completed"]
        assignable = [
            row for row in episodes
            if row.get("status") in ("pending", "running")
        ]
        batch_size = max(1, int(job.get("batch_size") or DEFAULT_BATCH_SIZE))
        selected = assignable[:batch_size]
        if not selected:
            remaining_blocked = [row for row in episodes if row.get("status") in ("retry_wait", "failed", "review_required")]
            if remaining_blocked:
                raise QueueError(
                    QUEUE_JOB_NOT_ACTIVE,
                    "No pending episodes; retry failed or review-required episodes first.",
                    job_id=job_id,
                    episode_ids=[row["episode_id"] for row in remaining_blocked],
                )
            raise QueueError(QUEUE_EPISODE_EMPTY, "Job has no unfinished episodes.", job_id=job_id)
        return selected, completed, active_session

    def _coverage_groups_from_rows(self, rows: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
        groups: list[dict[str, Any]] = []
        for row in rows:
            if not row.get("accepted"):
                continue
            payload_relpath = str(row.get("payload_relpath") or "")
            if not payload_relpath:
                continue
            try:
                payload_path = safe_join(self.state_root, *payload_relpath.split("/"))
                payload = json.loads(payload_path.read_text(encoding="utf-8")) if payload_path.is_file() else None
            except (OSError, ValueError, Exception):
                payload = None
            if not isinstance(payload, Mapping):
                continue
            entries = payload.get("chunk_coverage")
            if not isinstance(entries, list):
                continue
            groups.append({
                "checkpoint_id": row.get("checkpoint_id"),
                "checkpoint_revision": row.get("revision"),
                "proposal_sha256": row.get("proposal_sha256"),
                "input_fingerprint": row.get("input_fingerprint"),
                "chunk_coverage": entries,
            })
        return groups

    def _checkpoint_coverage_groups_tx(
        self,
        conn: Any,
        *,
        job_id: str,
        source_id: str,
        episode_id: str,
        stage: str,
    ) -> list[dict[str, Any]]:
        rows = [
            dict(row)
            for row in conn.execute(
                """
                SELECT * FROM checkpoints
                WHERE source_id = ? AND episode_id = ? AND stage = ? AND job_id = ? AND accepted = 1
                ORDER BY revision ASC
                """,
                (source_id, episode_id, stage, job_id),
            ).fetchall()
        ]
        return self._coverage_groups_from_rows(rows)

    def _prior_coverage_read(
        self,
        *,
        job_id: str,
        source_id: str,
        stage: str,
        episode_ids: list[str],
    ) -> dict[str, list[dict[str, Any]]]:
        result: dict[str, list[dict[str, Any]]] = {}
        for episode_id in episode_ids:
            rows = [
                row for row in self.queue.checkpoints_for_episode(source_id, episode_id, stage)
                if str(row.get("job_id") or "") == job_id and row.get("accepted")
            ]
            result[episode_id] = self._coverage_groups_from_rows(rows)
        return result

    def _render_prompt_context(
        self,
        *,
        job: Mapping[str, Any],
        source: Mapping[str, Any],
        selected: list[dict[str, Any]],
        completed_count: int,
        template: Mapping[str, Any],
        session_id: str,
        budget_minutes: int,
        internal_cutoff_minutes: int,
        started_at: str,
        deadline_at: str,
        cutoff_at: str,
        prior_coverage_by_episode: Mapping[str, list[dict[str, Any]]] | None = None,
    ) -> dict[str, Any]:
        job_id = str(job["job_id"])
        if not JOB_ID_RE.fullmatch(job_id):
            raise QueueError(ID_FORMAT_INVALID, "Invalid job_id format for prompt paths.", job_id=job_id)
        source_id = str(job["source_id"])
        prompt_relpath = f"prompts/{job_id}/{session_id}.txt"
        assignment_relpath = f"prompts/{job_id}/{session_id}.assignment.json"
        inbox_relpath = f"inbox/{job_id}"
        prompt_path = safe_join(self.state_root, *prompt_relpath.split("/"))
        assignment_path = safe_join(self.state_root, *assignment_relpath.split("/"))
        inbox_dir = safe_join(self.state_root, *inbox_relpath.split("/"))
        source_podcast = source.get("podcast") if isinstance(source.get("podcast"), Mapping) else {}
        attribution = source.get("attribution") if isinstance(source.get("attribution"), Mapping) else {}
        untrusted_episodes: list[dict[str, Any]] = []
        assignment_episodes_base: list[dict[str, Any]] = []
        chunk_plan_summaries: list[dict[str, Any]] = []
        assigned_chunk_summary: list[str] = []
        is_chunked_template = str(template.get("template_id") or job.get("template_id") or "") == PRI5_TEMPLATE_ID
        for row in selected:
            episode_id = str(row["episode_id"])
            episode = _json_loads_or(row.get("episode_json"), {}) or {}
            doc_relpath = str(row.get("normalized_document_relpath") or "")
            doc_path = safe_join(self.state_root, *doc_relpath.split("/")) if doc_relpath else None
            if doc_path is None or not doc_path.is_file():
                raise QueueError(
                    NORMALIZED_TRANSCRIPT_REQUIRED,
                    "Normalized transcript document is missing from local state.",
                    job_id=job_id,
                    episode_id=episode_id,
                )
            try:
                document = json.loads(doc_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise QueueError(
                    NORMALIZED_TRANSCRIPT_REQUIRED,
                    "Normalized transcript document is unreadable.",
                    job_id=job_id,
                    episode_id=episode_id,
                ) from exc
            if not isinstance(document, Mapping):
                raise QueueError(NORMALIZED_TRANSCRIPT_REQUIRED, "Normalized transcript document is malformed.", episode_id=episode_id)
            if document.get("normalized_document_sha256") != row.get("normalized_document_sha256"):
                raise QueueError(NORMALIZED_TRANSCRIPT_REQUIRED, "Normalized transcript hash changed after enqueue.", episode_id=episode_id)
            locators = document.get("locators") if isinstance(document.get("locators"), list) else []
            chunk_plan: dict[str, Any] | None = None
            assigned_chunk_indices: list[int] | None = None
            prior_groups: list[dict[str, Any]] = []
            if is_chunked_template:
                try:
                    chunk_plan = build_extraction_chunk_plan(document)
                except ValueError as exc:
                    raise QueueError(
                        "EXTRACTION_CHUNK_PLAN_INVALID",
                        "Unable to build a bounded extraction chunk plan.",
                        episode_id=episode_id,
                    ) from exc
                prior_groups = list((prior_coverage_by_episode or {}).get(episode_id, []))
                assigned_chunk_indices = select_assigned_chunks(chunk_plan, prior_groups)
                chunk_plan_summaries.append({
                    "episode_id": episode_id,
                    "plan_sha256": chunk_plan.get("plan_sha256"),
                    "total_chunks": chunk_plan.get("total_chunks"),
                    "assigned_chunk_indices": assigned_chunk_indices,
                    "chunks": [
                        {
                            "chunk_index": chunk.get("chunk_index"),
                            "char_start": chunk.get("char_start"),
                            "char_end": chunk.get("char_end"),
                            "paragraph_start": chunk.get("paragraph_start"),
                            "paragraph_end": chunk.get("paragraph_end"),
                            "source_locator_id": chunk.get("source_locator_id"),
                        }
                        for chunk in chunk_plan.get("chunks") or []
                        if isinstance(chunk, Mapping)
                    ],
                })
                assigned_chunk_summary.append(f"{episode_id}: {assigned_chunk_indices}")
            untrusted_episodes.append({
                "episode_id": episode_id,
                "title": episode.get("title"),
                "publication_date": episode.get("publication_date"),
                "episode_url": episode.get("episode_url"),
                "duration_seconds": episode.get("duration_seconds"),
                "locator_types": document.get("locator_types") or row.get("locator_types") or [],
                "transcript_sha256": row.get("transcript_sha256"),
                "normalized_document_sha256": row.get("normalized_document_sha256"),
                "normalized_document_relpath": doc_relpath,
                "speakers": _episode_speaker_names(episode, source),
                "locators": locators,
            })
            assignment_episode: dict[str, Any] = {
                "episode_id": episode_id,
                "registry_revision": int(row.get("registry_revision") or job.get("registry_revision") or 1),
                "episode_source_record_sha256": row.get("episode_source_record_sha256"),
                "transcript_sha256": row.get("transcript_sha256"),
                "normalized_document_sha256": row.get("normalized_document_sha256"),
                "normalized_document_relpath": doc_relpath,
                "normalized_document_path": str(doc_path),
                "episode": episode,
                "locator_types": document.get("locator_types") or [],
                "page_count": document.get("page_count"),
            }
            if is_chunked_template and chunk_plan is not None and assigned_chunk_indices is not None:
                assignment_episode.update({
                    "template_id": PRI5_TEMPLATE_ID,
                    "extraction_chunk_plan": chunk_plan,
                    "assigned_chunk_indices": assigned_chunk_indices,
                    "accepted_chunk_coverage": prior_groups,
                })
            assignment_episodes_base.append(assignment_episode)
        untrusted_metadata = {
            "source": {
                "source_id": source_id,
                "name": source_podcast.get("name"),
                "official_website": source_podcast.get("official_website"),
                "language": source_podcast.get("language"),
                "attribution": attribution,
            },
            "episodes": untrusted_episodes,
        }
        variables: dict[str, Any] = {
            "job_id": job_id,
            "source_id": source_id,
            "source_name": str(source_podcast.get("name") or source_id),
            "attribution_text": str(attribution.get("required_text") or ""),
            "stage": str(job.get("stage") or ""),
            "session_id": session_id,
            "worker_adapter": str(job.get("worker_adapter") or ""),
            "budget_minutes": str(budget_minutes),
            "internal_cutoff_minutes": str(internal_cutoff_minutes),
            "started_at": started_at,
            "deadline_at": deadline_at,
            "internal_cutoff_at": cutoff_at,
            "prompt_schema_version": PROMPT_SCHEMA_VERSION,
            "template_id": str(template.get("template_id") or job.get("template_id") or ""),
            "template_version": str(int(template.get("version") or job.get("template_version") or 0)),
            "template_sha256": str(template.get("sha256") or ""),
            "inbox_dir": str(inbox_dir),
            "assignment_path": str(assignment_path),
            "prompt_path": str(prompt_path),
            "assigned_episode_count": str(len(selected)),
            "assigned_episode_ids": ", ".join(str(row["episode_id"]) for row in selected),
            "untrusted_podcast_metadata_json": sanitize_untrusted_json(untrusted_metadata),
            "extraction_chunk_plan_json": sanitize_untrusted_json({"episodes": chunk_plan_summaries}) if is_chunked_template else "[]",
            "assigned_chunk_indices": "; ".join(assigned_chunk_summary) if is_chunked_template else "",
        }
        try:
            prompt_text = render_template(str(template.get("content") or ""), variables)
        except PromptTemplateError as exc:
            raise self._wrap_prompt_error(exc) from exc
        prompt_bytes = prompt_text.encode("utf-8")
        prompt_sha = sha256_bytes(prompt_bytes)
        assigned_episodes: list[dict[str, Any]] = []
        for base in assignment_episodes_base:
            fingerprint = input_fingerprint(
                registry_revision=int(base["registry_revision"]),
                episode_id=str(base["episode_id"]),
                episode_source_record_sha256=base.get("episode_source_record_sha256"),
                transcript_sha256=base.get("transcript_sha256"),
                prompt_sha256=prompt_sha,
                schema_version="1.0",
            )
            entry = dict(base)
            entry["input_fingerprint"] = fingerprint
            assigned_episodes.append(entry)
        assignment = {
            "schema_version": "1.0",
            "job_id": job_id,
            "session_id": session_id,
            "source_id": source_id,
            "stage": str(job.get("stage") or ""),
            "worker_adapter": str(job.get("worker_adapter") or ""),
            "prompt_sha256": prompt_sha,
            "prompt_relpath": prompt_relpath,
            "prompt_path": str(prompt_path),
            "template": {
                "template_id": str(template.get("template_id") or ""),
                "version": int(template.get("version") or 0),
                "sha256": str(template.get("sha256") or ""),
            },
            "budget_minutes": int(budget_minutes),
            "internal_cutoff_minutes": int(internal_cutoff_minutes),
            "started_at": started_at,
            "deadline_at": deadline_at,
            "internal_cutoff_at": cutoff_at,
            "inbox_relpath": inbox_relpath,
            "inbox_path": str(inbox_dir),
            "registry_revision": int(job.get("registry_revision") or 1),
            "source": dict(source),
            "completed_episode_count": int(completed_count),
            "unfinished_episode_count": len(selected),
            "assigned_episodes": assigned_episodes,
        }
        if is_chunked_template:
            assignment["template_id"] = PRI5_TEMPLATE_ID
            assignment["extraction_chunk_plans"] = chunk_plan_summaries
        assignment_text = json.dumps(assignment, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        return {
            "prompt_text": prompt_text,
            "prompt_bytes": prompt_bytes,
            "prompt_sha256": prompt_sha,
            "prompt_relpath": prompt_relpath,
            "prompt_path": prompt_path,
            "assignment": assignment,
            "assignment_text": assignment_text,
            "assignment_relpath": assignment_relpath,
            "assignment_path": assignment_path,
            "inbox_relpath": inbox_relpath,
            "inbox_dir": inbox_dir,
            "assigned_episodes": assigned_episodes,
            "selected_episode_ids": [str(row["episode_id"]) for row in selected],
            "completed_episode_count": int(completed_count),
            "unfinished_episode_count": len(selected),
            "chunk_plan_summaries": chunk_plan_summaries,
        }

    def next_prompt(
        self,
        job_id: str,
        *,
        budget_minutes: int | None = None,
        internal_cutoff_minutes: int | None = None,
        adapter: str | None = None,
        new_session: bool = False,
        lease_seconds: int | None = None,
        dry_run: bool | None = None,
    ) -> dict[str, Any]:
        effective_dry = self.dry_run or bool(dry_run)
        now = self.queue.now()
        if effective_dry:
            job = self.queue.get_job(job_id)
            if job is None:
                raise QueueError(QUEUE_JOB_UNKNOWN, "Job does not exist in the local queue.", job_id=job_id)
            if adapter is not None and adapter != job.get("worker_adapter"):
                raise QueueError(
                    WORKER_ADAPTER_MISMATCH,
                    "Worker adapter does not match the job worker adapter.",
                    expected=job.get("worker_adapter"),
                    actual=adapter,
                )
            source_row = self.queue.get_source_row(str(job["source_id"]))
            source = _json_loads_or(source_row.get("source_json"), {}) if source_row else {}
            if not _processing_authorized(source):
                raise QueueError(PROCESSING_NOT_AUTHORIZED, "Processing rights are not granted for this source.")
            template = self.queue.get_template(str(job["template_id"]), int(job["template_version"]))
            if template is None:
                template = self._active_template_or_error(str(job["template_id"]))
            budget = int(budget_minutes if budget_minutes is not None else job.get("session_budget_minutes") or DEFAULT_SESSION_BUDGET_MINUTES)
            self._validate_budget(budget, internal_cutoff_minutes)
            cutoff = int(internal_cutoff_minutes if internal_cutoff_minutes is not None else max(1, budget - 5))
            episodes = self.queue.job_episodes(job_id)
            selected = [row for row in episodes if row.get("status") in ("pending", "running")][: max(1, int(job.get("batch_size") or DEFAULT_BATCH_SIZE))]
            if not selected:
                raise QueueError(QUEUE_EPISODE_EMPTY, "Job has no unfinished episodes.", job_id=job_id)
            completed_count = len([row for row in episodes if row.get("status") == "completed"])
            session_count = len(self.queue.sessions_for_job(job_id))
            session_id = f"sess-{int(job['id']):06d}-{session_count + 1:02d}"
            deadline = plus_minutes(now, budget)
            cutoff_at = plus_minutes(now, cutoff)
            prior_coverage = {}
            if str(job.get("template_id") or "") == PRI5_TEMPLATE_ID:
                prior_coverage = self._prior_coverage_read(
                    job_id=job_id,
                    source_id=str(job["source_id"]),
                    stage=str(job.get("stage") or "research-extraction"),
                    episode_ids=[str(row["episode_id"]) for row in selected],
                )
            rendered = self._render_prompt_context(
                job=job,
                source=source,
                selected=selected,
                completed_count=completed_count,
                template=template,
                session_id=session_id,
                budget_minutes=budget,
                internal_cutoff_minutes=cutoff,
                started_at=now,
                deadline_at=deadline,
                cutoff_at=cutoff_at,
                prior_coverage_by_episode=prior_coverage,
            )
            return {
                "dry_run": True,
                "status": "planned",
                "writes": 0,
                "job_id": job_id,
                "session_id": session_id,
                "adapter": job.get("worker_adapter"),
                "assigned_episode_ids": rendered["selected_episode_ids"],
                "prompt_relpath": rendered["prompt_relpath"],
                "prompt_sha256": rendered["prompt_sha256"],
                "template": {
                    "template_id": template.get("template_id"),
                    "version": int(template.get("version") or 0),
                    "sha256": template.get("sha256"),
                },
                "budget_minutes": budget,
                "internal_cutoff_minutes": cutoff,
                "started_at": now,
                "deadline_at": deadline,
                "internal_cutoff_at": cutoff_at,
            }
        with self.queue.transaction() as conn:
            job = get_job_tx(conn, job_id)
            if adapter is not None:
                if adapter != job.get("worker_adapter"):
                    raise QueueError(
                        WORKER_ADAPTER_MISMATCH,
                        "Worker adapter does not match the job worker adapter.",
                        expected=job.get("worker_adapter"),
                        actual=adapter,
                    )
            worker_adapter_id = str(job.get("worker_adapter") or "")
            adapter_instance = get_worker_adapter(worker_adapter_id)
            budget = int(budget_minutes if budget_minutes is not None else job.get("session_budget_minutes") or DEFAULT_SESSION_BUDGET_MINUTES)
            self._validate_budget(budget, internal_cutoff_minutes)
            cutoff = int(internal_cutoff_minutes if internal_cutoff_minutes is not None else max(1, budget - 5))
            if cutoff <= 0 or cutoff >= budget:
                raise QueueError(
                    WORKER_INTERNAL_CUTOFF_INVALID,
                    "Internal cutoff must be greater than 0 and less than the session budget.",
                    internal_cutoff_minutes=cutoff,
                    budget_minutes=budget,
                )
            source_row = conn.execute("SELECT * FROM sources WHERE source_id = ?", (job["source_id"],)).fetchone()
            if source_row is None:
                raise QueueError(OBSERVATION_SOURCE_UNKNOWN, "Source snapshot is missing from the queue.", source_id=job["source_id"])
            source = _json_loads_or(source_row["source_json"], {}) or {}
            if not _processing_authorized(source):
                rights = source.get("rights") if isinstance(source.get("rights"), Mapping) else {}
                processing = rights.get("processing") if isinstance(rights.get("processing"), Mapping) else {}
                raise QueueError(
                    PROCESSING_NOT_AUTHORIZED,
                    "Processing rights must be granted before source material is exposed to a worker.",
                    source_id=job["source_id"],
                    processing_status=processing.get("status", "unknown"),
                )
            selected, completed, active_session = self._job_rows_for_prompt(conn, job, new_session=new_session, now=now)
            template = conn.execute(
                "SELECT * FROM prompt_templates WHERE template_id = ? AND version = ?",
                (job["template_id"], int(job["template_version"])),
            ).fetchone()
            if template is None:
                raise QueueError(
                    PROMPT_TEMPLATE_VERSION_UNKNOWN,
                    "Job prompt template version is missing; historical version retention is broken.",
                    template_id=job["template_id"],
                    version=int(job["template_version"]),
                )
            template = dict(template)
            if template_sha256(str(template.get("content") or "")) != job.get("template_sha256"):
                raise QueueError(
                    PROMPT_TEMPLATE_HASH_MISMATCH,
                    "Job template content hash does not match the recorded job template hash.",
                    expected=job.get("template_sha256"),
                )
            session_count_row = conn.execute("SELECT COUNT(*) AS count FROM sessions WHERE job_id = ?", (job_id,)).fetchone()
            session_count = int(session_count_row["count"]) if session_count_row is not None else 0
            session_id = f"sess-{int(job['id']):06d}-{session_count + 1:02d}"
            if not SESSION_ID_RE.fullmatch(session_id):
                raise QueueError(ID_FORMAT_INVALID, "Invalid generated session_id.", session_id=session_id)
            started_at = now
            deadline_at = plus_minutes(started_at, budget)
            cutoff_at = plus_minutes(started_at, cutoff)
            prior_coverage = {}
            if str(job.get("template_id") or "") == PRI5_TEMPLATE_ID:
                prior_coverage = {
                    str(row["episode_id"]): self._checkpoint_coverage_groups_tx(
                        conn,
                        job_id=job_id,
                        source_id=str(job["source_id"]),
                        episode_id=str(row["episode_id"]),
                        stage=str(job.get("stage") or "research-extraction"),
                    )
                    for row in selected
                }
            rendered = self._render_prompt_context(
                job=job,
                source=source,
                selected=selected,
                completed_count=len(completed),
                template=template,
                session_id=session_id,
                budget_minutes=budget,
                internal_cutoff_minutes=cutoff,
                started_at=started_at,
                deadline_at=deadline_at,
                cutoff_at=cutoff_at,
                prior_coverage_by_episode=prior_coverage,
            )
            lease_ttl = int(lease_seconds) if lease_seconds is not None else int(budget * 60)
            if lease_ttl < 1:
                raise QueueError(FIELD_VALUE_INVALID, "lease_seconds must be a positive integer.")
            lease_owner = f"worker:{worker_adapter_id}:{session_id}"
            lease_expires_at = plus_seconds(now, lease_ttl)
            if active_session is not None:
                conn.execute(
                    "UPDATE sessions SET status = 'stopped', ended_at = ?, stop_reason = 'replaced_by_next_prompt' WHERE job_id = ? AND status = 'active'",
                    (now, job_id),
                )
                append_event(
                    conn,
                    job_id=job_id,
                    source_id=job["source_id"],
                    stage=job["stage"],
                    event_type="session_closed",
                    actor="system",
                    details={
                        "session_id": active_session.get("session_id"),
                        "stop_reason": "replaced_by_next_prompt",
                    },
                    timestamp=now,
                )
                running_rows = conn.execute(
                    "SELECT * FROM job_episodes WHERE job_id = ? AND status = 'running' ORDER BY ordinal",
                    (job_id,),
                ).fetchall()
                for running in running_rows:
                    transition_episode_tx(
                        conn,
                        job_id,
                        str(running["episode_id"]),
                        str(running["stage"]),
                        "pending",
                        actor="system",
                        now=now,
                        event_type="episode_reassigned",
                        details={"reason": "new_session_requested"},
                    )
                selected, completed, active_session = self._job_rows_for_prompt(conn, job, new_session=new_session, now=now)
            context = {
                "state_root": self.state_root,
                "workspace": self.root,
                "job_id": job_id,
                "session_id": session_id,
                "job": dict(job),
                "prompt_relpath": rendered["prompt_relpath"],
                "assignment_relpath": rendered["assignment_relpath"],
                "inbox_relpath": rendered["inbox_relpath"],
                "prompt_text": rendered["prompt_text"],
                "assignment_text": rendered["assignment_text"],
                "prompt_sha256": rendered["prompt_sha256"],
                "deadline_at": deadline_at,
                "internal_cutoff_at": cutoff_at,
                "budget_minutes": budget,
            }
            handle = adapter_instance.prepare_session(context)
            prompt_sha = handle.prompt_sha256
            if prompt_sha != rendered["prompt_sha256"]:
                raise QueueError(PROMPT_TEMPLATE_HASH_MISMATCH, "Prompt file hash changed during session preparation.")
            job_status_before = str(job["status"])
            if job_status_before == "pending":
                transition_job_tx(
                    conn,
                    job_id,
                    "running",
                    actor=lease_owner,
                    now=now,
                    event_type="job_claimed",
                    details={
                        "worker_adapter": worker_adapter_id,
                        "session_id": session_id,
                        "lease_owner": lease_owner,
                        "lease_expires_at": lease_expires_at,
                    },
                )
            conn.execute(
                """
                UPDATE jobs
                SET status = 'running', lease_owner = ?, lease_expires_at = ?,
                    started_at = COALESCE(started_at, ?), updated_at = ?,
                    pause_reason_code = NULL, pause_message = NULL
                WHERE job_id = ?
                """,
                (lease_owner, lease_expires_at, now, now, job_id),
            )
            conn.execute(
                """
                INSERT INTO sessions(
                    session_id, job_id, adapter, external_session_id,
                    prompt_sha256, prompt_relpath, assignment_relpath, inbox_relpath,
                    template_id, template_version, template_sha256,
                    budget_minutes, internal_cutoff_minutes,
                    started_at, deadline_at, internal_cutoff_at,
                    heartbeat_at, lease_owner, lease_expires_at,
                    status, workspace_snapshot_json, assigned_episode_ids_json
                ) VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
                """,
                (
                    session_id,
                    job_id,
                    worker_adapter_id,
                    prompt_sha,
                    rendered["prompt_relpath"],
                    rendered["assignment_relpath"],
                    rendered["inbox_relpath"],
                    str(template["template_id"]),
                    int(template["version"]),
                    str(template["sha256"]),
                    budget,
                    cutoff,
                    started_at,
                    deadline_at,
                    cutoff_at,
                    now,
                    lease_owner,
                    lease_expires_at,
                    json.dumps(handle.workspace_snapshot, ensure_ascii=False, sort_keys=True) if handle.workspace_snapshot is not None else None,
                    json.dumps(rendered["selected_episode_ids"], ensure_ascii=False),
                ),
            )
            for entry in rendered["assigned_episodes"]:
                episode_id = str(entry["episode_id"])
                episode_row = get_episode_tx(conn, job_id, episode_id)
                if episode_row is None:
                    raise QueueError(QUEUE_EPISODE_UNKNOWN, "Assigned episode is missing from the job.", episode_id=episode_id)
                if episode_row["status"] != "running":
                    transition_episode_tx(
                        conn,
                        job_id,
                        episode_id,
                        str(episode_row["stage"]),
                        "running",
                        actor=lease_owner,
                        now=now,
                        event_type="episode_assigned",
                        details={
                            "session_id": session_id,
                            "input_fingerprint": entry["input_fingerprint"],
                            "prompt_sha256": prompt_sha,
                        },
                    )
                else:
                    append_event(
                        conn,
                        job_id=job_id,
                        source_id=job["source_id"],
                        episode_id=episode_id,
                        stage=job["stage"],
                        event_type="episode_assigned",
                        from_state="running",
                        to_state="running",
                        actor=lease_owner,
                        details={
                            "session_id": session_id,
                            "input_fingerprint": entry["input_fingerprint"],
                            "prompt_sha256": prompt_sha,
                        },
                        timestamp=now,
                    )
                conn.execute(
                    """
                    UPDATE job_episodes
                    SET status = 'running', input_fingerprint = ?,
                        assignment_generation = assignment_generation + 1,
                        assigned_prompt_sha256 = ?, assigned_session_id = ?,
                        started_at = COALESCE(started_at, ?),
                        last_error_code = NULL, last_error_message = NULL,
                        template_version = ?, template_sha256 = ?
                    WHERE job_id = ? AND episode_id = ? AND stage = ?
                    """,
                    (
                        entry["input_fingerprint"],
                        prompt_sha,
                        session_id,
                        now,
                        int(template["version"]),
                        str(template["sha256"]),
                        job_id,
                        episode_id,
                        job["stage"],
                    ),
                )
            append_event(
                conn,
                job_id=job_id,
                source_id=job["source_id"],
                stage=job["stage"],
                event_type="session_started",
                actor=lease_owner,
                details={
                    "session_id": session_id,
                    "adapter": worker_adapter_id,
                    "prompt_sha256": prompt_sha,
                    "template_id": template["template_id"],
                    "template_version": int(template["version"]),
                    "template_sha256": template["sha256"],
                    "assigned_episode_ids": rendered["selected_episode_ids"],
                    "budget_minutes": budget,
                    "internal_cutoff_minutes": cutoff,
                    "started_at": started_at,
                    "deadline_at": deadline_at,
                    "internal_cutoff_at": cutoff_at,
                    "lease_owner": lease_owner,
                    "lease_expires_at": lease_expires_at,
                },
                timestamp=now,
            )
            updated_job = get_job_tx(conn, job_id)
            remaining = [str(entry["episode_id"]) for entry in rendered["assigned_episodes"]]
            all_remaining = [
                str(row["episode_id"])
                for row in conn.execute(
                    "SELECT episode_id FROM job_episodes WHERE job_id = ? AND status NOT IN ('completed', 'cancelled', 'failed') ORDER BY ordinal",
                    (job_id,),
                ).fetchall()
            ]
            capabilities = adapter_instance.capabilities()
            return {
                "schema_version": "1.0",
                "status": "session_ready",
                "job_id": job_id,
                "job_status": updated_job.get("status"),
                "session_id": session_id,
                "adapter": worker_adapter_id,
                "capabilities": capabilities,
                "assigned_episode_ids": remaining,
                "remaining_episode_ids": all_remaining,
                "completed_episode_count": len(completed),
                "only_unfinished_assigned": True,
                "prompt_relpath": rendered["prompt_relpath"],
                "prompt_path": str(rendered["prompt_path"]),
                "prompt_sha256": prompt_sha,
                "assignment_relpath": rendered["assignment_relpath"],
                "assignment_path": str(rendered["assignment_path"]),
                "inbox_relpath": rendered["inbox_relpath"],
                "inbox_path": str(rendered["inbox_dir"]),
                "template": {
                    "template_id": template["template_id"],
                    "version": int(template["version"]),
                    "sha256": template["sha256"],
                },
                "episode_fingerprints": {
                    entry["episode_id"]: entry["input_fingerprint"]
                    for entry in rendered["assigned_episodes"]
                },
                "budget_minutes": budget,
                "internal_cutoff_minutes": cutoff,
                "started_at": started_at,
                "deadline_at": deadline_at,
                "internal_cutoff_at": cutoff_at,
                "lease_owner": lease_owner,
                "lease_expires_at": lease_expires_at,
                "operator_instructions": (
                    "Open the operator-attended session manually, give it the prompt file, and let it write atomic JSON proposals to the inbox. Ingest proposals after each episode. This adapter does not claim a headless flag, a CLI timeout flag, or automatic session chaining."
                    if worker_adapter_id == "freebuff-interactive"
                    else "Run the configured worker with the generated prompt and ingest atomic JSON proposals from the inbox."
                ),
            }

    @staticmethod
    def _validate_budget(budget_minutes: int, internal_cutoff_minutes: int | None) -> None:
        if not isinstance(budget_minutes, int) or isinstance(budget_minutes, bool) or not (
            MIN_SESSION_BUDGET_MINUTES <= budget_minutes <= MAX_SESSION_BUDGET_MINUTES
        ):
            raise QueueError(
                WORKER_SESSION_BUDGET_INVALID,
                "Session budget must be an integer between 45 and 50 minutes.",
                budget_minutes=budget_minutes,
            )
        if internal_cutoff_minutes is not None:
            if not isinstance(internal_cutoff_minutes, int) or isinstance(internal_cutoff_minutes, bool):
                raise QueueError(WORKER_INTERNAL_CUTOFF_INVALID, "Internal cutoff must be an integer minute value.")
            if internal_cutoff_minutes <= 0 or internal_cutoff_minutes >= budget_minutes:
                raise QueueError(
                    WORKER_INTERNAL_CUTOFF_INVALID,
                    "Internal cutoff must be greater than 0 and less than the session budget.",
                    internal_cutoff_minutes=internal_cutoff_minutes,
                    budget_minutes=budget_minutes,
                )

    # ------------------------------------------------------------------
    # Proposal inbox ingest

    def _resolve_inbox_dir(self, job_id: str, inbox_dir: Path | str | None) -> Path:
        if inbox_dir is None:
            return safe_join(self.state_root, "inbox", job_id)
        path = Path(inbox_dir).expanduser()
        if not path.is_absolute():
            path = self.state_root / path
        if path.is_symlink():
            raise SecurityError("STATE_PATH_UNSAFE", "Inbox path must not be a symlink.")
        resolved = path.resolve()
        try:
            resolved.relative_to(self.root)
        except ValueError:
            return resolved
        # Inside the repository only ignored state roots are allowed.
        resolve_state_root(resolved, root=self.root)
        return resolved

    def _quarantine_file(self, job_id: str, file: ProposalFile, now: str) -> str:
        stamp = re.sub(r"[^0-9A-Za-z]", "", now)[:15]
        safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", file.name)[:120] or "proposal.json"
        relpath = f"quarantine/proposals/{job_id}/{stamp}-{file.content_sha256[:8]}-{safe_name}"
        target = safe_join(self.state_root, *relpath.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.replace(file.path, target)
        except OSError:
            shutil.copy2(file.path, target)
            try:
                file.path.unlink()
            except OSError:
                pass
        return relpath

    def _refresh_job_after_proposals_tx(
        self,
        conn: Any,
        job: Mapping[str, Any],
        *,
        actor: str,
        now: str,
    ) -> dict[str, Any]:
        job_id = str(job["job_id"])
        rows = [dict(row) for row in conn.execute("SELECT * FROM job_episodes WHERE job_id = ? ORDER BY ordinal", (job_id,)).fetchall()]
        statuses = [str(row["status"]) for row in rows]
        job_row = get_job_tx(conn, job_id)
        current_status = str(job_row["status"])
        if rows and all(status == "completed" for status in statuses):
            if current_status != "completed":
                conn.execute(
                    "UPDATE sessions SET status = 'stopped', ended_at = ?, stop_reason = 'completed' WHERE job_id = ? AND status = 'active'",
                    (now, job_id),
                )
                job_row = transition_job_tx(
                    conn,
                    job_id,
                    "completed",
                    actor=actor,
                    now=now,
                    event_type="job_completed",
                    details={"completed_episode_ids": [str(row["episode_id"]) for row in rows]},
                )
            return job_row
        if rows and all(status in {"completed", "failed", "cancelled", "review_required"} for status in statuses):
            if any(status == "review_required" for status in statuses):
                if current_status != "review_required" and "review_required" in {"running", "pending", "retry_wait", "failed"}:
                    job_row = transition_job_tx(conn, job_id, "review_required", actor=actor, now=now, event_type="job_review_required")
                return job_row
            if any(status == "failed" for status in statuses):
                if current_status in {"running", "pending", "retry_wait"}:
                    job_row = transition_job_tx(conn, job_id, "failed", actor=actor, now=now, event_type="job_failed")
                return job_row
        return job_row

    def ingest_proposals(
        self,
        job_id: str,
        *,
        inbox_dir: Path | str | None = None,
        actor: str = "operator",
        dry_run: bool | None = None,
    ) -> dict[str, Any]:
        effective_dry = self.dry_run or bool(dry_run)
        job = self.queue.get_job(job_id)
        if job is None:
            raise QueueError(QUEUE_JOB_UNKNOWN, "Job does not exist in the local queue.", job_id=job_id)
        resolved_inbox = self._resolve_inbox_dir(job_id, inbox_dir)
        adapter = adapter_for_job(job)
        files = adapter.collect_proposals(job, resolved_inbox)
        if effective_dry:
            return {
                "dry_run": True,
                "status": "planned",
                "writes": 0,
                "job_id": job_id,
                "inbox_dir": str(resolved_inbox),
                "files_seen": len(files),
                "files": [file.name for file in files],
            }
        now = self.queue.now()
        results: list[dict[str, Any]] = []
        summary = {
            "schema_version": "1.0",
            "job_id": job_id,
            "inbox_dir": str(resolved_inbox),
            "files_seen": len(files),
            "accepted_count": 0,
            "duplicate_count": 0,
            "quarantined_count": 0,
            "rejected_count": 0,
            "accepted": [],
            "duplicates": [],
            "quarantined": [],
            "errors": [],
            "job_status": job.get("status"),
        }
        # Workspace tracked-change guard for operator-attended adapters.
        workspace_violation: dict[str, Any] | None = None
        sessions = self.queue.sessions_for_job(job_id)
        if sessions:
            latest_with_snapshot = None
            for session in reversed(sessions):
                snapshot = _json_loads_or(session.get("workspace_snapshot_json"), None)
                if snapshot is not None:
                    latest_with_snapshot = snapshot
                    break
            if latest_with_snapshot is not None:
                ok, details = adapter.verify_workspace_snapshot(latest_with_snapshot, self.root)
                if not ok:
                    workspace_violation = {
                        "code": WORKER_WORKSPACE_TRACKED_CHANGES,
                        "message": "Unexpected tracked workspace changes were detected during the worker session.",
                        "details": details,
                    }
        for file in files:
            content_sha = file.content_sha256
            idempotency_key = sha256_text(canonical_json({"job_id": job_id, "content_sha256": content_sha}))
            if file.byte_size > MAX_PROPOSAL_BYTES:
                outcome = self._quarantine_proposal_file(
                    job_id,
                    file,
                    inbox_dir=resolved_inbox,
                    idempotency_key=idempotency_key,
                    reasons=[{
                        "code": PROPOSAL_TOO_LARGE,
                        "path": "proposal_file",
                        "message": "Proposal file exceeds the configured size limit.",
                        "details": {"byte_size": file.byte_size, "max_bytes": MAX_PROPOSAL_BYTES},
                    }],
                    actor=actor,
                    now=now,
                    workspace_violation=workspace_violation,
                )
                self._collect_ingest_outcome(summary, outcome)
                continue
            try:
                parsed = json.loads(file.raw_bytes.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                outcome = self._quarantine_proposal_file(
                    job_id,
                    file,
                    inbox_dir=resolved_inbox,
                    idempotency_key=idempotency_key,
                    reasons=[{
                        "code": PROPOSAL_MALFORMED,
                        "path": "proposal_file",
                        "message": "Proposal file is not complete valid JSON.",
                        "details": {"error": type(exc).__name__},
                    }],
                    actor=actor,
                    now=now,
                    workspace_violation=workspace_violation,
                )
                self._collect_ingest_outcome(summary, outcome)
                continue
            if not isinstance(parsed, Mapping):
                outcome = self._quarantine_proposal_file(
                    job_id,
                    file,
                    inbox_dir=resolved_inbox,
                    idempotency_key=idempotency_key,
                    reasons=[{
                        "code": PROPOSAL_MALFORMED,
                        "path": "proposal_file",
                        "message": "Proposal file must contain a JSON object.",
                    }],
                    actor=actor,
                    now=now,
                    workspace_violation=workspace_violation,
                )
                self._collect_ingest_outcome(summary, outcome)
                continue
            outcome = self._ingest_single_proposal(
                job_id=job_id,
                file=file,
                proposal=dict(parsed),
                idempotency_key=idempotency_key,
                inbox_dir=resolved_inbox,
                actor=actor,
                now=now,
                workspace_violation=workspace_violation,
            )
            self._collect_ingest_outcome(summary, outcome)
        final_job = self.queue.get_job(job_id)
        summary["job_status"] = final_job.get("status") if final_job else None
        summary["accepted_count"] = len(summary["accepted"])
        summary["duplicate_count"] = len(summary["duplicates"])
        summary["quarantined_count"] = len(summary["quarantined"])
        summary["rejected_count"] = summary["quarantined_count"]
        summary["status"] = "ok" if not summary["errors"] else "error"
        return summary

    def _collect_ingest_outcome(self, summary: dict[str, Any], outcome: dict[str, Any]) -> None:
        classification = outcome.get("classification")
        if classification == "accepted":
            summary["accepted"].append(outcome)
        elif classification == "duplicate":
            summary["duplicates"].append(outcome)
        else:
            summary["quarantined"].append(outcome)
            if outcome.get("reasons"):
                summary["errors"].append({
                    "file_name": outcome.get("file_name"),
                    "reasons": outcome.get("reasons"),
                })

    def _duplicate_outcome(
        self,
        *,
        conn: Any,
        file: ProposalFile,
        existing: Mapping[str, Any] | None = None,
        checkpoint: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = self.queue.now()
        if existing is None:
            proposal_id = None
            proposal_sha = None
        else:
            proposal_id = existing.get("proposal_id")
            proposal_sha = existing.get("proposal_sha256")
        return {
            "classification": "duplicate",
            "file_name": file.name,
            "content_sha256": file.content_sha256,
            "proposal_id": proposal_id,
            "proposal_sha256": proposal_sha,
            "duplicate_of_checkpoint_id": existing.get("accepted_checkpoint_id") if existing else (checkpoint.get("checkpoint_id") if checkpoint else None),
            "message": "Proposal was already ingested; no new checkpoint or event was created.",
        }

    def _quarantine_proposal_file(
        self,
        job_id: str,
        file: ProposalFile,
        *,
        inbox_dir: Path,
        idempotency_key: str,
        reasons: list[dict[str, Any]],
        actor: str,
        now: str,
        workspace_violation: dict[str, Any] | None = None,
        proposal: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        reasons = sanitize_errors(reasons)
        if workspace_violation is not None:
            reasons = [sanitize_errors([workspace_violation])[0]] + [
                reason for reason in reasons if reason.get("code") != WORKER_WORKSPACE_TRACKED_CHANGES
            ]
        first_code = _first_error_code(reasons, PROPOSAL_MALFORMED)
        first_message = reasons[0]["message"] if reasons else "Proposal was quarantined."
        proposal_id = proposal.get("proposal_id") if isinstance(proposal, Mapping) else None
        episode_id = proposal.get("episode_id") if isinstance(proposal, Mapping) else None
        proposal_sha = proposal_fingerprint(proposal) if isinstance(proposal, Mapping) else None
        prompt_sha = proposal.get("prompt_sha256") if isinstance(proposal, Mapping) else None
        input_fp = proposal.get("input_fingerprint") if isinstance(proposal, Mapping) else None
        with self.queue.transaction() as conn:
            existing = conn.execute(
                "SELECT * FROM proposals WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if existing is not None:
                return self._duplicate_outcome(conn=conn, file=file, existing=dict(existing))
            job = get_job_tx(conn, job_id)
            job_stage = str(job.get("stage") or "research-extraction")
            episode_row = None
            if isinstance(episode_id, str):
                episode_row = get_episode_tx(conn, job_id, episode_id, job_stage)
            quarantine_rel = self._quarantine_file(job_id, file, now)
            conn.execute(
                """
                INSERT INTO proposals(
                    idempotency_key, job_id, session_id, episode_id, source_id,
                    file_name, file_relpath, content_sha256, proposal_id,
                    proposal_sha256, prompt_sha256, input_fingerprint,
                    validation_status, reasons_json, received_at
                ) VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'quarantined', ?, ?)
                """,
                (
                    idempotency_key,
                    job_id,
                    episode_id if isinstance(episode_id, str) else None,
                    proposal.get("source_id") if isinstance(proposal, Mapping) else None,
                    file.name,
                    quarantine_rel,
                    file.content_sha256,
                    proposal_id if isinstance(proposal_id, str) else None,
                    proposal_sha,
                    prompt_sha if isinstance(prompt_sha, str) else None,
                    input_fp if isinstance(input_fp, str) else None,
                    json.dumps(reasons, ensure_ascii=False, sort_keys=True),
                    now,
                ),
            )
            attempt_number = None
            if episode_row is not None and str(episode_row.get("status")) not in {"completed", "cancelled"}:
                attempt_number = int(episode_row.get("attempt_count") or 0) + 1
                max_attempts = int(episode_row.get("max_attempts") or DEFAULT_MAX_ATTEMPTS)
                conn.execute(
                    """
                    UPDATE job_episodes
                    SET attempt_count = ?, last_error_code = ?, last_error_message = ?
                    WHERE job_id = ? AND episode_id = ? AND stage = ?
                    """,
                    (
                        attempt_number,
                        first_code,
                        first_message[:300],
                        job_id,
                        episode_id,
                        job_stage,
                    ),
                )
                if attempt_number >= max_attempts and str(episode_row.get("status")) in {"pending", "running", "retry_wait"}:
                    transition_episode_tx(
                        conn,
                        job_id,
                        str(episode_id),
                        job_stage,
                        "failed",
                        actor=actor,
                        now=now,
                        event_type="episode_failed",
                        failure_code=MAX_ATTEMPTS_EXCEEDED,
                        failure_message="Episode exceeded the configured maximum proposal attempts.",
                        details={"attempt_count": attempt_number, "max_attempts": max_attempts},
                    )
                    append_error(
                        conn,
                        job_id=job_id,
                        episode_id=str(episode_id),
                        stage=job_stage,
                        attempt=attempt_number,
                        error_code=MAX_ATTEMPTS_EXCEEDED,
                        error_class="bounded_retry",
                        message="Episode exceeded the configured maximum proposal attempts.",
                        retryable=False,
                        details={"last_error_code": first_code},
                        timestamp=now,
                    )
                    self._refresh_job_after_proposals_tx(conn, job, actor=actor, now=now)
                elif attempt_number >= max_attempts and str(episode_row.get("status")) in {"failed", "cancelled"}:
                    pass
            append_error(
                conn,
                job_id=job_id,
                episode_id=episode_id if isinstance(episode_id, str) else None,
                stage=job_stage,
                attempt=attempt_number,
                error_code=first_code,
                error_class="quarantine",
                message=first_message[:300],
                retryable=first_code not in {"PROPOSAL_CONFLICT", PROPOSAL_MALFORMED},
                details={
                    "file_name": file.name,
                    "content_sha256": file.content_sha256,
                    "quarantine_relpath": quarantine_rel,
                    "reason_codes": [reason.get("code") for reason in reasons],
                },
                timestamp=now,
            )
            append_event(
                conn,
                job_id=job_id,
                source_id=job.get("source_id"),
                episode_id=episode_id if isinstance(episode_id, str) else None,
                stage=job_stage,
                event_type="proposal_quarantined",
                actor=actor,
                details={
                    "file_name": file.name,
                    "content_sha256": file.content_sha256,
                    "quarantine_relpath": quarantine_rel,
                    "reason_codes": [reason.get("code") for reason in reasons],
                },
                timestamp=now,
            )
        return {
            "classification": "quarantined",
            "file_name": file.name,
            "content_sha256": file.content_sha256,
            "episode_id": episode_id if isinstance(episode_id, str) else None,
            "proposal_id": proposal_id if isinstance(proposal_id, str) else None,
            "reasons": reasons,
            "quarantine_relpath": quarantine_rel,
        }

    def _ingest_single_proposal(
        self,
        *,
        job_id: str,
        file: ProposalFile,
        proposal: dict[str, Any],
        idempotency_key: str,
        inbox_dir: Path,
        actor: str,
        now: str,
        workspace_violation: dict[str, Any] | None,
    ) -> dict[str, Any]:
        is_chunked_template = False
        ingest_chunk_plan: dict[str, Any] | None = None
        ingest_assigned_chunk_indices: list[int] = []
        ingest_prior_coverage_groups: list[dict[str, Any]] = []
        if workspace_violation is not None:
            return self._quarantine_proposal_file(
                job_id,
                file,
                inbox_dir=inbox_dir,
                idempotency_key=idempotency_key,
                reasons=[workspace_violation],
                actor=actor,
                now=now,
                proposal=proposal,
            )
        # Validate inside one write transaction so only one worker can accept a revision.
        with self.queue.transaction() as conn:
            existing = conn.execute(
                "SELECT * FROM proposals WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if existing is not None:
                return self._duplicate_outcome(conn=conn, file=file, existing=dict(existing))
            job = get_job_tx(conn, job_id)
            job_stage = str(job.get("stage") or "research-extraction")
            source_id = str(job["source_id"])
            proposal_job_id = proposal.get("job_id")
            proposal_source_id = proposal.get("source_id")
            proposal_episode_id = proposal.get("episode_id")
            reasons: list[dict[str, Any]] = []
            if proposal_job_id != job_id:
                reasons.append({
                    "code": PROPOSAL_ASSIGNMENT_MISMATCH,
                    "path": "job_id",
                    "message": "Proposal job_id does not match this job.",
                })
            if proposal_source_id != source_id:
                reasons.append({
                    "code": PROPOSAL_ASSIGNMENT_MISMATCH,
                    "path": "source_id",
                    "message": "Proposal source_id does not match this job source.",
                })
            if not isinstance(proposal_episode_id, str) or get_episode_tx(conn, job_id, proposal_episode_id, job_stage) is None:
                reasons.append({
                    "code": "PROPOSAL_EPISODE_OUT_OF_SCOPE",
                    "path": "episode_id",
                    "message": "Proposal episode_id is outside the assigned job scope.",
                })
            if reasons:
                # Quarantine inside a separate transaction after releasing this one.
                pass
            else:
                assert isinstance(proposal_episode_id, str)
                episode_row = get_episode_tx(conn, job_id, proposal_episode_id, job_stage)
                assert episode_row is not None
                proposal_sha = proposal_fingerprint(proposal)
                # Duplicate/resolved revision and conflict checks.
                accepted_fp_row = conn.execute(
                    """
                    SELECT * FROM checkpoints
                    WHERE source_id = ? AND episode_id = ? AND stage = ? AND input_fingerprint = ? AND accepted = 1
                    """,
                    (source_id, proposal_episode_id, job_stage, str(proposal.get("input_fingerprint") or "")),
                ).fetchone()
                latest_accepted = conn.execute(
                    """
                    SELECT * FROM checkpoints
                    WHERE source_id = ? AND episode_id = ? AND stage = ? AND accepted = 1
                    ORDER BY revision DESC LIMIT 1
                    """,
                    (source_id, proposal_episode_id, job_stage),
                ).fetchone()
                if accepted_fp_row is not None:
                    accepted_dict = dict(accepted_fp_row)
                    if accepted_dict.get("proposal_sha256") == proposal_sha or accepted_dict.get("proposal_sha256") == proposal.get("proposal_sha256"):
                        self._record_duplicate_proposal_row_tx(
                            conn,
                            file=file,
                            proposal=proposal,
                            idempotency_key=idempotency_key,
                            job_id=job_id,
                            session_id=episode_row.get("assigned_session_id"),
                            accepted_checkpoint_id=int(accepted_dict["checkpoint_id"]),
                            duplicate_of=int(accepted_dict["checkpoint_id"]),
                            now=now,
                        )
                        return {
                            "classification": "duplicate",
                            "file_name": file.name,
                            "content_sha256": file.content_sha256,
                            "proposal_id": proposal.get("proposal_id"),
                            "proposal_sha256": proposal_sha,
                            "duplicate_of_checkpoint_id": int(accepted_dict["checkpoint_id"]),
                            "message": "Proposal resolves to the existing accepted revision; no new checkpoint or event was created.",
                        }
                    reasons.append({
                        "code": PROPOSAL_CONFLICT,
                        "path": "proposal",
                        "message": "Another proposal for this episode and input fingerprint already has a different accepted revision.",
                    })
                elif latest_accepted is not None and str(episode_row.get("status")) == "completed":
                    latest_dict = dict(latest_accepted)
                    if latest_dict.get("proposal_sha256") == proposal_sha:
                        self._record_duplicate_proposal_row_tx(
                            conn,
                            file=file,
                            proposal=proposal,
                            idempotency_key=idempotency_key,
                            job_id=job_id,
                            session_id=episode_row.get("assigned_session_id"),
                            accepted_checkpoint_id=int(latest_dict["checkpoint_id"]),
                            duplicate_of=int(latest_dict["checkpoint_id"]),
                            now=now,
                        )
                        return {
                            "classification": "duplicate",
                            "file_name": file.name,
                            "content_sha256": file.content_sha256,
                            "proposal_id": proposal.get("proposal_id"),
                            "proposal_sha256": proposal_sha,
                            "duplicate_of_checkpoint_id": int(latest_dict["checkpoint_id"]),
                            "message": "Episode already has this accepted proposal.",
                        }
                    reasons.append({
                        "code": PROPOSAL_CONFLICT,
                        "path": "episode_id",
                        "message": "Episode already has an accepted checkpoint and cannot be overwritten.",
                    })
                if not reasons:
                    job_status = str(job.get("status"))
                    if job_status in {"completed", "cancelled", "paused", "failed", "review_required"}:
                        reasons.append({
                            "code": PROPOSAL_JOB_NOT_ACTIVE,
                            "path": "job_id",
                            "message": "Job is not active for new proposal acceptance.",
                            "details": {"job_status": job_status},
                        })
                if not reasons:
                    assigned_prompt = episode_row.get("assigned_prompt_sha256")
                    assigned_session_id = episode_row.get("assigned_session_id")
                    proposal_prompt = proposal.get("prompt_sha256")
                    session_row = conn.execute(
                        "SELECT * FROM sessions WHERE job_id = ? AND session_id = ?",
                        (job_id, assigned_session_id),
                    ).fetchone()
                    if assigned_prompt is None or assigned_session_id is None or session_row is None:
                        reasons.append({
                            "code": PROPOSAL_ASSIGNMENT_SUPERSEDED,
                            "path": "prompt_sha256",
                            "message": "Proposal has no current session assignment.",
                        })
                    elif proposal_prompt != assigned_prompt:
                        reasons.append({
                            "code": PROPOSAL_ASSIGNMENT_SUPERSEDED,
                            "path": "prompt_sha256",
                            "message": "Proposal prompt_sha256 belongs to a superseded or expired assignment.",
                        })
                    else:
                        session_dict = dict(session_row)
                        proposal_session = proposal.get("session") if isinstance(proposal.get("session"), Mapping) else {}
                        proposal_adapter = proposal_session.get("worker_adapter")
                        if proposal_adapter != session_dict.get("adapter") or proposal_adapter != job.get("worker_adapter"):
                            reasons.append({
                                "code": PROPOSAL_WORKER_ADAPTER_MISMATCH,
                                "path": "session.worker_adapter",
                                "message": "Proposal worker_adapter does not match the assigned worker session.",
                            })
                if not reasons:
                    source_row = conn.execute("SELECT * FROM sources WHERE source_id = ?", (source_id,)).fetchone()
                    source = _json_loads_or(source_row["source_json"], {}) if source_row is not None else None
                    episode = _json_loads_or(episode_row.get("episode_json"), None)
                    session_dict = dict(conn.execute("SELECT * FROM sessions WHERE job_id = ? AND session_id = ?", (job_id, episode_row.get("assigned_session_id"))).fetchone())
                    prompt_path = safe_join(self.state_root, *str(session_dict.get("prompt_relpath") or "").split("/"))
                    if not prompt_path.is_file():
                        reasons.append({
                            "code": PROPOSAL_SESSION_UNKNOWN,
                            "path": "prompt_sha256",
                            "message": "Assigned session prompt file is missing or unreadable.",
                        })
                        prompt_bytes = None
                    else:
                        prompt_bytes = prompt_path.read_bytes()
                        if sha256_bytes(prompt_bytes) != session_dict.get("prompt_sha256"):
                            reasons.append({
                                "code": PROMPT_TEMPLATE_HASH_MISMATCH,
                                "path": "prompt_sha256",
                                "message": "Assigned session prompt file hash does not match the recorded hash.",
                            })
                    if source is None or not isinstance(episode, Mapping):
                        reasons.append({
                            "code": "PROPOSAL_ASSIGNMENT_MISMATCH",
                            "path": "episode_id",
                            "message": "Job source or episode snapshot is missing.",
                        })
                    if not reasons:
                        all_episode_ids = [
                            str(row["episode_id"])
                            for row in conn.execute("SELECT episode_id FROM job_episodes WHERE job_id = ? ORDER BY ordinal", (job_id,)).fetchall()
                        ]
                        assignment = {
                            "job_id": job_id,
                            "source_id": source_id,
                            "episode_id": proposal_episode_id,
                            "episode_ids": all_episode_ids,
                            "input_fingerprint": episode_row.get("input_fingerprint"),
                            "prompt_sha256": episode_row.get("assigned_prompt_sha256"),
                        }
                        transcript_words: list[str] | None = None
                        doc: Mapping[str, Any] = {}
                        doc_relpath = str(episode_row.get("normalized_document_relpath") or "")
                        if doc_relpath:
                            doc_path = safe_join(self.state_root, *doc_relpath.split("/"))
                            if doc_path.is_file():
                                doc = _json_loads_or(doc_path.read_text(encoding="utf-8"), {}) or {}
                                normalized_text = doc.get("normalized_text") if isinstance(doc, Mapping) else None
                                if isinstance(normalized_text, str):
                                    transcript_words = WORD_RE.findall(normalized_text.casefold())
                        episode_page_count = (
                            episode.get("transcript", {}).get("page_count")
                            if isinstance(episode, Mapping) and isinstance(episode.get("transcript"), Mapping)
                            else None
                        )
                        page_count_value = doc.get("page_count") if isinstance(doc, Mapping) and isinstance(doc.get("page_count"), int) else episode_page_count
                        validation_errors = validate_proposal(
                            proposal,
                            registry=None,
                            assignment=assignment,
                            prompt_bytes=prompt_bytes,
                            proposal_bytes=file.raw_bytes,
                            source=source,
                            episode=dict(episode),
                            transcript_words=transcript_words,
                            page_count=page_count_value,
                            base_dir=self.root,
                        )
                        reasons.extend(validation_errors)
                        is_chunked_template = str(job.get("template_id") or "") == PRI5_TEMPLATE_ID
                        if is_chunked_template:
                            if not isinstance(doc, Mapping) or not doc:
                                reasons.append({
                                    "code": PROPOSAL_CHUNK_COVERAGE_INVALID,
                                    "path": "chunk_coverage",
                                    "message": "Normalized transcript is required to validate PRI5 chunk coverage.",
                                })
                            else:
                                try:
                                    ingest_chunk_plan = build_extraction_chunk_plan(doc)
                                except ValueError as exc:
                                    reasons.append({
                                        "code": "EXTRACTION_CHUNK_PLAN_INVALID",
                                        "path": "chunk_coverage",
                                        "message": "Unable to rebuild the deterministic PRI5 extraction chunk plan.",
                                    })
                                else:
                                    assignment_relpath = str(session_dict.get("assignment_relpath") or "")
                                    assignment_path = safe_join(self.state_root, *assignment_relpath.split("/")) if assignment_relpath else None
                                    assignment_document = None
                                    try:
                                        if assignment_path is not None and assignment_path.is_file():
                                            assignment_document = json.loads(assignment_path.read_text(encoding="utf-8"))
                                    except (OSError, ValueError):
                                        assignment_document = None
                                    assignment_entry = None
                                    if isinstance(assignment_document, Mapping):
                                        for candidate in assignment_document.get("assigned_episodes") or []:
                                            if isinstance(candidate, Mapping) and candidate.get("episode_id") == proposal_episode_id:
                                                assignment_entry = candidate
                                                break
                                    assigned_indices_value = assignment_entry.get("assigned_chunk_indices") if isinstance(assignment_entry, Mapping) else None
                                    if assignment_document is None or assignment_entry is None or not isinstance(assigned_indices_value, list):
                                        reasons.append({
                                            "code": PROPOSAL_ASSIGNMENT_MISMATCH,
                                            "path": "chunk_coverage",
                                            "message": "Session assignment has no PRI5 chunk assignment for this episode.",
                                        })
                                    else:
                                        ingest_assigned_chunk_indices = [int(index) for index in assigned_indices_value if isinstance(index, int)]
                                        ingest_prior_coverage_groups = self._checkpoint_coverage_groups_tx(
                                            conn,
                                            job_id=job_id,
                                            source_id=source_id,
                                            episode_id=proposal_episode_id,
                                            stage=job_stage,
                                        )
                                        coverage_errors = validate_proposal_chunk_coverage(
                                            chunk_coverage=proposal.get("chunk_coverage"),
                                            plan=ingest_chunk_plan,
                                            assigned_chunk_indices=ingest_assigned_chunk_indices,
                                            prior_coverage_groups=ingest_prior_coverage_groups,
                                        )
                                        reasons.extend(coverage_errors)
                if reasons:
                    # Release this transaction before the quarantine transaction.
                    pass
                else:
                    # Accept proposal atomically inside this transaction.
                    session_dict = dict(conn.execute(
                        "SELECT * FROM sessions WHERE job_id = ? AND session_id = ?",
                        (job_id, episode_row.get("assigned_session_id")),
                    ).fetchone())
                    proposal_sha = proposal_fingerprint(proposal)
                    max_rev_row = conn.execute(
                        "SELECT COALESCE(MAX(revision), 0) + 1 AS next_revision FROM checkpoints WHERE source_id = ? AND episode_id = ? AND stage = ?",
                        (source_id, proposal_episode_id, job_stage),
                    ).fetchone()
                    next_revision = int(max_rev_row["next_revision"]) if max_rev_row is not None else 1
                    coverage_report: dict[str, Any] | None = None
                    episode_coverage_complete = True
                    if is_chunked_template and ingest_chunk_plan is not None:
                        coverage_report = evaluate_chunk_coverage(
                            ingest_chunk_plan,
                            list(ingest_prior_coverage_groups) + [{
                                "checkpoint_revision": next_revision,
                                "proposal_sha256": proposal_sha,
                                "chunk_coverage": proposal.get("chunk_coverage") or [],
                            }],
                        )
                        episode_coverage_complete = bool(coverage_report.get("complete"))
                    session_payload = proposal.get("session") if isinstance(proposal.get("session"), Mapping) else {}
                    checkpoint_payload: dict[str, Any] = {
                        "schema_version": "1.0",
                        "checkpoint_type": "research_extraction_proposal",
                        "accepted_at": now,
                        "job_id": job_id,
                        "session_id": episode_row.get("assigned_session_id"),
                        "source_id": source_id,
                        "episode_id": proposal_episode_id,
                        "stage": job_stage,
                        "input_fingerprint": episode_row.get("input_fingerprint"),
                        "revision": next_revision,
                        "proposal_id": proposal.get("proposal_id"),
                        "proposal_sha256": proposal_sha,
                        "proposal_file_content_sha256": file.content_sha256,
                        "prompt_sha256": proposal.get("prompt_sha256"),
                        "template": {
                            "template_id": job.get("template_id"),
                            "version": int(job.get("template_version") or 0),
                            "sha256": job.get("template_sha256"),
                        },
                        "registry_revision": int(job.get("registry_revision") or 1),
                        "episode": {
                            "episode_id": proposal_episode_id,
                            "source_record_sha256": episode_row.get("episode_source_record_sha256"),
                            "transcript_sha256": episode_row.get("transcript_sha256"),
                            "normalized_document_sha256": episode_row.get("normalized_document_sha256"),
                        },
                        "session": {
                            "worker_adapter": session_payload.get("worker_adapter"),
                            "session_id": session_payload.get("session_id"),
                            "model_label": session_payload.get("model_label"),
                            "budget_minutes": session_payload.get("budget_minutes"),
                            "started_at": session_payload.get("started_at"),
                            "ended_at": session_payload.get("ended_at"),
                        },
                        "episode_coverage_notes": proposal.get("episode_coverage_notes"),
                        "non_research_reason": proposal.get("non_research_reason"),
                        "observations": proposal.get("observations") or [],
                        "accepted_observation_ids": [
                            observation.get("observation_id")
                            for observation in (proposal.get("observations") or [])
                            if isinstance(observation, Mapping)
                        ],
                        "human_review_status": "draft",
                    }
                    if is_chunked_template:
                        checkpoint_payload["chunk_coverage"] = proposal.get("chunk_coverage") or []
                        checkpoint_payload["extraction_chunk_plan_sha256"] = ingest_chunk_plan.get("plan_sha256") if ingest_chunk_plan is not None else None
                        checkpoint_payload["episode_coverage_complete"] = episode_coverage_complete
                        checkpoint_payload["chunk_coverage_report"] = coverage_report
                    checkpoint_relpath = (
                        f"checkpoints/queue/{job_id}/{episode_key(proposal_episode_id)}/r{next_revision:04d}.json"
                    )
                    checkpoint_path = safe_join(self.state_root, *checkpoint_relpath.split("/"))
                    atomic_write_json(checkpoint_path, checkpoint_payload)
                    payload_sha = canonical_sha256(checkpoint_payload)
                    file_relpath = _relative_to_root(self.state_root, file.path) or file.name
                    proposal_cursor = conn.execute(
                        """
                        INSERT INTO proposals(
                            idempotency_key, job_id, session_id, episode_id, source_id,
                            file_name, file_relpath, content_sha256, proposal_id,
                            proposal_sha256, prompt_sha256, input_fingerprint,
                            validation_status, reasons_json, received_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'accepted', '[]', ?)
                        """,
                        (
                            idempotency_key,
                            job_id,
                            episode_row.get("assigned_session_id"),
                            proposal_episode_id,
                            source_id,
                            file.name,
                            file_relpath,
                            file.content_sha256,
                            proposal.get("proposal_id"),
                            proposal_sha,
                            proposal.get("prompt_sha256"),
                            proposal.get("input_fingerprint"),
                            now,
                        ),
                    )
                    proposal_row_id = int(proposal_cursor.lastrowid)
                    checkpoint_cursor = conn.execute(
                        """
                        INSERT INTO checkpoints(
                            source_id, episode_id, stage, job_id, proposal_row_id,
                            proposal_sha256, input_fingerprint, revision,
                            payload_relpath, payload_sha256,
                            template_id, template_version, template_sha256,
                            accepted, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                        """,
                        (
                            source_id,
                            proposal_episode_id,
                            job_stage,
                            job_id,
                            proposal_row_id,
                            proposal_sha,
                            str(episode_row.get("input_fingerprint") or ""),
                            next_revision,
                            checkpoint_relpath,
                            payload_sha,
                            str(job.get("template_id") or ""),
                            int(job.get("template_version") or 0),
                            str(job.get("template_sha256") or ""),
                            now,
                        ),
                    )
                    checkpoint_id = int(checkpoint_cursor.lastrowid)
                    conn.execute(
                        "UPDATE proposals SET accepted_checkpoint_id = ? WHERE proposal_row_id = ?",
                        (checkpoint_id, proposal_row_id),
                    )
                    old_episode_status = str(episode_row.get("status"))
                    accepted_details: dict[str, Any] = {
                        "proposal_id": proposal.get("proposal_id"),
                        "proposal_sha256": proposal_sha,
                        "checkpoint_id": checkpoint_id,
                        "checkpoint_relpath": checkpoint_relpath,
                        "revision": next_revision,
                        "input_fingerprint": episode_row.get("input_fingerprint"),
                        "observation_count": len(proposal.get("observations") or []),
                        "template_version": int(job.get("template_version") or 0),
                        "template_sha256": job.get("template_sha256"),
                    }
                    if coverage_report is not None:
                        accepted_details["chunk_coverage_status"] = coverage_report.get("status")
                        accepted_details["covered_chunk_indices"] = coverage_report.get("covered_chunk_indices") or []
                        accepted_details["missing_chunk_indices"] = coverage_report.get("missing_chunk_indices") or []
                        accepted_details["episode_coverage_complete"] = episode_coverage_complete
                    if not is_chunked_template or episode_coverage_complete:
                        conn.execute(
                            """
                            UPDATE job_episodes
                            SET status = 'completed', completed_at = ?, accepted_checkpoint_id = ?,
                                revision = ?, last_error_code = NULL, last_error_message = NULL
                            WHERE job_id = ? AND episode_id = ? AND stage = ?
                            """,
                            (now, checkpoint_id, next_revision, job_id, proposal_episode_id, job_stage),
                        )
                        append_event(
                            conn,
                            job_id=job_id,
                            source_id=source_id,
                            episode_id=proposal_episode_id,
                            stage=job_stage,
                            event_type="proposal_accepted",
                            from_state=old_episode_status,
                            to_state="completed",
                            actor=actor,
                            details=accepted_details,
                            timestamp=now,
                        )
                        updated_job = self._refresh_job_after_proposals_tx(conn, job, actor=actor, now=now)
                        return {
                            "classification": "accepted",
                            "file_name": file.name,
                            "content_sha256": file.content_sha256,
                            "proposal_id": proposal.get("proposal_id"),
                            "proposal_sha256": proposal_sha,
                            "checkpoint_id": checkpoint_id,
                            "checkpoint_relpath": checkpoint_relpath,
                            "revision": next_revision,
                            "observation_count": len(proposal.get("observations") or []),
                            "job_status": updated_job.get("status"),
                            "partial_coverage": bool(coverage_report is not None),
                            "episode_completed": True,
                            "coverage_status": coverage_report.get("status") if coverage_report is not None else None,
                        }
                    transition_episode_tx(
                        conn,
                        job_id,
                        proposal_episode_id,
                        job_stage,
                        "pending",
                        actor=actor,
                        now=now,
                        event_type="episode_chunk_checkpoint",
                        details={
                            "reason": "chunk_coverage_incomplete",
                            "coverage_status": coverage_report.get("status") if coverage_report is not None else None,
                            "covered_chunk_indices": coverage_report.get("covered_chunk_indices") if coverage_report is not None else [],
                            "missing_chunk_indices": coverage_report.get("missing_chunk_indices") if coverage_report is not None else [],
                        },
                    )
                    conn.execute(
                        """
                        UPDATE job_episodes
                        SET assigned_prompt_sha256 = NULL, assigned_session_id = NULL,
                            started_at = NULL, accepted_checkpoint_id = ?, revision = ?,
                            last_error_code = NULL, last_error_message = NULL
                        WHERE job_id = ? AND episode_id = ? AND stage = ?
                        """,
                        (checkpoint_id, next_revision, job_id, proposal_episode_id, job_stage),
                    )
                    conn.execute(
                        "UPDATE sessions SET status = 'stopped', ended_at = ?, stop_reason = 'chunk_batch_checkpoint' WHERE job_id = ? AND status = 'active'",
                        (now, job_id),
                    )
                    append_event(
                        conn,
                        job_id=job_id,
                        source_id=source_id,
                        stage=job_stage,
                        event_type="session_closed",
                        actor=actor,
                        details={
                            "session_id": episode_row.get("assigned_session_id"),
                            "stop_reason": "chunk_batch_checkpoint",
                            "episode_id": proposal_episode_id,
                            "coverage_status": coverage_report.get("status") if coverage_report is not None else None,
                        },
                        timestamp=now,
                    )
                    append_event(
                        conn,
                        job_id=job_id,
                        source_id=source_id,
                        episode_id=proposal_episode_id,
                        stage=job_stage,
                        event_type="proposal_accepted",
                        from_state=old_episode_status,
                        to_state="pending",
                        actor=actor,
                        details=accepted_details,
                        timestamp=now,
                    )
                    if str(job.get("status")) == "running":
                        transition_job_tx(
                            conn,
                            job_id,
                            "pending",
                            actor=actor,
                            now=now,
                            event_type="job_chunk_batch_pending",
                            details={
                                "episode_id": proposal_episode_id,
                                "coverage_status": coverage_report.get("status") if coverage_report is not None else None,
                                "missing_chunk_indices": coverage_report.get("missing_chunk_indices") if coverage_report is not None else [],
                            },
                        )
                    updated_job = get_job_tx(conn, job_id)
                    return {
                        "classification": "accepted",
                        "file_name": file.name,
                        "content_sha256": file.content_sha256,
                        "proposal_id": proposal.get("proposal_id"),
                        "proposal_sha256": proposal_sha,
                        "checkpoint_id": checkpoint_id,
                        "checkpoint_relpath": checkpoint_relpath,
                        "revision": next_revision,
                        "observation_count": len(proposal.get("observations") or []),
                        "job_status": updated_job.get("status"),
                        "partial_coverage": True,
                        "episode_completed": False,
                        "coverage_status": coverage_report.get("status") if coverage_report is not None else None,
                        "covered_chunk_indices": coverage_report.get("covered_chunk_indices") if coverage_report is not None else [],
                        "missing_chunk_indices": coverage_report.get("missing_chunk_indices") if coverage_report is not None else [],
                    }
        # Invalid proposal path: quarantine in its own transaction.
        nested = dict(proposal)
        return self._quarantine_parsed_proposal(
            job_id,
            file,
            nested,
            inbox_dir=inbox_dir,
            idempotency_key=idempotency_key,
            reasons=reasons,
            actor=actor,
            now=now,
            episode_id=proposal_episode_id if isinstance(proposal_episode_id, str) else None,
        )

    def _record_duplicate_proposal_row_tx(
        self,
        conn: Any,
        *,
        file: ProposalFile,
        proposal: Mapping[str, Any],
        idempotency_key: str,
        job_id: str,
        session_id: Any,
        accepted_checkpoint_id: int,
        duplicate_of: int,
        now: str,
    ) -> None:
        file_relpath = _relative_to_root(self.state_root, file.path) or file.name
        conn.execute(
            """
            INSERT INTO proposals(
                idempotency_key, job_id, session_id, episode_id, source_id,
                file_name, file_relpath, content_sha256, proposal_id,
                proposal_sha256, prompt_sha256, input_fingerprint,
                validation_status, reasons_json, accepted_checkpoint_id,
                duplicate_of, received_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'duplicate', ?, ?, ?, ?)
            """,
            (
                idempotency_key,
                job_id,
                session_id,
                proposal.get("episode_id"),
                proposal.get("source_id"),
                file.name,
                file_relpath,
                file.content_sha256,
                proposal.get("proposal_id"),
                proposal_fingerprint(proposal),
                proposal.get("prompt_sha256"),
                proposal.get("input_fingerprint"),
                json.dumps([{
                    "code": PROPOSAL_DUPLICATE,
                    "path": "proposal",
                    "message": "Duplicate proposal resolved to an existing accepted revision.",
                }], ensure_ascii=False, sort_keys=True),
                accepted_checkpoint_id,
                duplicate_of,
                now,
            ),
        )

    def _quarantine_parsed_proposal(
        self,
        job_id: str,
        file: ProposalFile,
        proposal: Mapping[str, Any],
        *,
        inbox_dir: Path,
        idempotency_key: str,
        reasons: list[dict[str, Any]],
        actor: str,
        now: str,
        episode_id: str | None,
    ) -> dict[str, Any]:
        reasons = sanitize_errors(reasons)
        first_code = _first_error_code(reasons, PROPOSAL_MALFORMED)
        first_message = reasons[0]["message"] if reasons else "Proposal was quarantined."
        proposal_sha = proposal_fingerprint(proposal)
        with self.queue.transaction() as conn:
            existing = conn.execute(
                "SELECT * FROM proposals WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if existing is not None:
                return self._duplicate_outcome(conn=conn, file=file, existing=dict(existing))
            job = get_job_tx(conn, job_id)
            job_stage = str(job.get("stage") or "research-extraction")
            episode_row = get_episode_tx(conn, job_id, episode_id, job_stage) if episode_id else None
            quarantine_rel = self._quarantine_file(job_id, file, now)
            conn.execute(
                """
                INSERT INTO proposals(
                    idempotency_key, job_id, session_id, episode_id, source_id,
                    file_name, file_relpath, content_sha256, proposal_id,
                    proposal_sha256, prompt_sha256, input_fingerprint,
                    validation_status, reasons_json, received_at
                ) VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'quarantined', ?, ?)
                """,
                (
                    idempotency_key,
                    job_id,
                    episode_id,
                    proposal.get("source_id"),
                    file.name,
                    quarantine_rel,
                    file.content_sha256,
                    proposal.get("proposal_id"),
                    proposal_sha,
                    proposal.get("prompt_sha256"),
                    proposal.get("input_fingerprint"),
                    json.dumps(reasons, ensure_ascii=False, sort_keys=True),
                    now,
                ),
            )
            attempt_number = None
            if episode_row is not None and str(episode_row.get("status")) not in {"completed", "cancelled"}:
                attempt_number = int(episode_row.get("attempt_count") or 0) + 1
                max_attempts = int(episode_row.get("max_attempts") or DEFAULT_MAX_ATTEMPTS)
                conn.execute(
                    """
                    UPDATE job_episodes
                    SET attempt_count = ?, last_error_code = ?, last_error_message = ?
                    WHERE job_id = ? AND episode_id = ? AND stage = ?
                    """,
                    (attempt_number, first_code, first_message[:300], job_id, episode_id, job_stage),
                )
                if attempt_number >= max_attempts and str(episode_row.get("status")) in {"pending", "running", "retry_wait"}:
                    transition_episode_tx(
                        conn,
                        job_id,
                        str(episode_id),
                        job_stage,
                        "failed",
                        actor=actor,
                        now=now,
                        event_type="episode_failed",
                        failure_code=MAX_ATTEMPTS_EXCEEDED,
                        failure_message="Episode exceeded the configured maximum proposal attempts.",
                        details={"attempt_count": attempt_number, "max_attempts": max_attempts},
                    )
                    append_error(
                        conn,
                        job_id=job_id,
                        episode_id=str(episode_id),
                        stage=job_stage,
                        attempt=attempt_number,
                        error_code=MAX_ATTEMPTS_EXCEEDED,
                        error_class="bounded_retry",
                        message="Episode exceeded the configured maximum proposal attempts.",
                        retryable=False,
                        details={"last_error_code": first_code},
                        timestamp=now,
                    )
                    self._refresh_job_after_proposals_tx(conn, job, actor=actor, now=now)
            append_error(
                conn,
                job_id=job_id,
                episode_id=episode_id,
                stage=job_stage,
                attempt=attempt_number,
                error_code=first_code,
                error_class="quarantine",
                message=first_message[:300],
                retryable=first_code not in {"PROPOSAL_CONFLICT", PROPOSAL_MALFORMED},
                details={
                    "file_name": file.name,
                    "content_sha256": file.content_sha256,
                    "quarantine_relpath": quarantine_rel,
                    "reason_codes": [reason.get("code") for reason in reasons],
                },
                timestamp=now,
            )
            append_event(
                conn,
                job_id=job_id,
                source_id=job.get("source_id"),
                episode_id=episode_id,
                stage=job_stage,
                event_type="proposal_quarantined",
                actor=actor,
                details={
                    "file_name": file.name,
                    "content_sha256": file.content_sha256,
                    "quarantine_relpath": quarantine_rel,
                    "reason_codes": [reason.get("code") for reason in reasons],
                },
                timestamp=now,
            )
        return {
            "classification": "quarantined",
            "file_name": file.name,
            "content_sha256": file.content_sha256,
            "episode_id": episode_id,
            "proposal_id": proposal.get("proposal_id"),
            "reasons": reasons,
            "quarantine_relpath": quarantine_rel,
        }

    # ------------------------------------------------------------------
    # Pause, report limit, resume, retry, cancel, recover, status, history

    def record_worker_failure(
        self,
        job_id: str,
        *,
        error_code: str = "FETCH_TRANSIENT_ERROR",
        message: str = "Worker transport or execution failure.",
        retryable: bool = True,
        episode_ids: list[str] | None = None,
        actor: str = "operator",
        dry_run: bool | None = None,
    ) -> dict[str, Any]:
        """Record a structured worker/transport failure with bounded retries."""

        effective_dry = self.dry_run or bool(dry_run)
        job = self.queue.get_job(job_id)
        if job is None:
            raise QueueError(QUEUE_JOB_UNKNOWN, "Job does not exist in the local queue.", job_id=job_id)
        if job.get("status") in ("completed", "cancelled", "paused"):
            raise QueueError(QUEUE_JOB_NOT_ACTIVE, "Job is not active for failure recording.", job_id=job_id, status=job.get("status"))
        if effective_dry:
            return {"dry_run": True, "status": "planned", "job_id": job_id, "error_code": error_code, "writes": 0}
        now = self.queue.now()
        safe_message = str(message)[:300]
        with self.queue.transaction() as conn:
            current = get_job_tx(conn, job_id)
            closed = self._close_active_sessions_tx(conn, current, reason=error_code, now=now, actor=actor)
            rows = [dict(row) for row in conn.execute(
                "SELECT * FROM job_episodes WHERE job_id = ? ORDER BY ordinal",
                (job_id,),
            ).fetchall()]
            if episode_ids is not None:
                target_set = {str(item) for item in episode_ids}
                rows = [row for row in rows if str(row["episode_id"]) in target_set]
            acted: list[dict[str, Any]] = []
            for row in rows:
                if row["status"] in {"completed", "cancelled"}:
                    continue
                if episode_ids is None and row["status"] not in {"running", "pending", "retry_wait"}:
                    continue
                attempt = int(row.get("attempt_count") or 0) + 1
                max_attempts = int(row.get("max_attempts") or DEFAULT_MAX_ATTEMPTS)
                if retryable and attempt < max_attempts:
                    new_status = "retry_wait"
                    failure_code = error_code
                    failure_message = safe_message
                    event_type = "episode_retry_wait"
                elif retryable:
                    new_status = "failed"
                    failure_code = MAX_ATTEMPTS_EXCEEDED
                    failure_message = "Worker failure exceeded the configured maximum attempts."
                    event_type = "episode_failed"
                else:
                    new_status = "failed"
                    failure_code = error_code
                    failure_message = safe_message
                    event_type = "episode_failed"
                if row["status"] in {"failed", "review_required"}:
                    continue
                transition_episode_tx(
                    conn,
                    job_id,
                    str(row["episode_id"]),
                    str(row["stage"]),
                    new_status,
                    actor=actor,
                    now=now,
                    event_type=event_type,
                    failure_code=failure_code,
                    failure_message=failure_message,
                    details={"error_code": error_code, "attempt_count": attempt, "max_attempts": max_attempts, "closed_session_ids": closed},
                )
                conn.execute(
                    """
                    UPDATE job_episodes
                    SET attempt_count = ?, assigned_prompt_sha256 = NULL,
                        assigned_session_id = NULL, started_at = NULL
                    WHERE job_id = ? AND episode_id = ? AND stage = ?
                    """,
                    (attempt, job_id, str(row["episode_id"]), str(row["stage"])),
                )
                append_error(
                    conn,
                    job_id=job_id,
                    episode_id=str(row["episode_id"]),
                    stage=str(row["stage"]),
                    attempt=attempt,
                    error_code=error_code,
                    error_class="worker_failure",
                    message=safe_message,
                    retryable=bool(retryable),
                    details={"attempt_count": attempt, "max_attempts": max_attempts, "closed_session_ids": closed},
                    timestamp=now,
                )
                acted.append({
                    "episode_id": str(row["episode_id"]),
                    "status": new_status,
                    "failure_code": failure_code,
                    "attempt_count": attempt,
                })
            all_rows = [dict(row) for row in conn.execute(
                "SELECT * FROM job_episodes WHERE job_id = ? ORDER BY ordinal",
                (job_id,),
            ).fetchall()]
            if all_rows and all(row["status"] == "completed" for row in all_rows):
                transition_job_tx(conn, job_id, "completed", actor=actor, now=now, event_type="job_completed")
                job_status = "completed"
            elif any(row["status"] == "retry_wait" for row in all_rows):
                transition_job_tx(
                    conn,
                    job_id,
                    "retry_wait",
                    actor=actor,
                    now=now,
                    event_type="job_retry_wait",
                    details={"error_code": error_code, "retryable": bool(retryable), "closed_session_ids": closed},
                    failure_code=error_code,
                    failure_message=safe_message,
                )
                job_status = "retry_wait"
            elif all_rows and all(row["status"] in {"completed", "failed", "cancelled", "review_required"} for row in all_rows):
                transition_job_tx(
                    conn,
                    job_id,
                    "failed",
                    actor=actor,
                    now=now,
                    event_type="job_failed",
                    details={"error_code": error_code, "retryable": bool(retryable), "closed_session_ids": closed},
                    failure_code=error_code,
                    failure_message=safe_message,
                )
                job_status = "failed"
            else:
                job_status = get_job_tx(conn, job_id).get("status")
            return {
                "schema_version": "1.0",
                "job_id": job_id,
                "job_status": job_status,
                "error_code": error_code,
                "retryable": bool(retryable),
                "closed_session_ids": closed,
                "episodes": acted,
                "retry_attempted": False,
            }

    def _close_active_sessions_tx(
        self,
        conn: Any,
        job: Mapping[str, Any],
        *,
        reason: str,
        now: str,
        actor: str = "operator",
    ) -> list[str]:
        rows = conn.execute(
            "SELECT session_id FROM sessions WHERE job_id = ? AND status = 'active' ORDER BY session_id",
            (job["job_id"],),
        ).fetchall()
        closed: list[str] = []
        for row in rows:
            session_id = str(row["session_id"])
            conn.execute(
                "UPDATE sessions SET status = 'stopped', ended_at = ?, stop_reason = ? WHERE session_id = ?",
                (now, reason, session_id),
            )
            closed.append(session_id)
            append_event(
                conn,
                job_id=str(job["job_id"]),
                source_id=job.get("source_id"),
                stage=job.get("stage"),
                event_type="session_closed",
                actor=actor,
                details={"session_id": session_id, "stop_reason": reason},
                timestamp=now,
            )
        return closed

    def pause_job(
        self,
        job_id: str,
        *,
        reason_code: str | None = None,
        message: str | None = None,
        actor: str = "operator",
        dry_run: bool | None = None,
    ) -> dict[str, Any]:
        effective_dry = self.dry_run or bool(dry_run)
        job = self.queue.get_job(job_id)
        if job is None:
            raise QueueError(QUEUE_JOB_UNKNOWN, "Job does not exist in the local queue.", job_id=job_id)
        if job.get("status") in ("completed", "cancelled"):
            raise QueueError(QUEUE_JOB_TERMINAL, "Terminal job cannot be paused.", job_id=job_id, status=job.get("status"))
        if job.get("status") == "paused":
            return {"schema_version": "1.0", "job_id": job_id, "status": "paused", "already_paused": True, "writes": 0}
        code = str(reason_code or "MANUAL_PAUSE")
        if code in AUTH_OR_USAGE_CODES:
            return self.report_session_limit(job_id, code, message=message, actor=actor, dry_run=dry_run)
        if effective_dry:
            return {"dry_run": True, "status": "planned", "job_id": job_id, "pause_reason_code": code, "writes": 0}
        now = self.queue.now()
        with self.queue.transaction() as conn:
            current = get_job_tx(conn, job_id)
            closed = self._close_active_sessions_tx(conn, current, reason="paused", now=now, actor=actor)
            for row in conn.execute(
                "SELECT episode_id, stage FROM job_episodes WHERE job_id = ? AND status = 'running' ORDER BY ordinal",
                (job_id,),
            ).fetchall():
                transition_episode_tx(
                    conn,
                    job_id,
                    str(row["episode_id"]),
                    str(row["stage"]),
                    "pending",
                    actor=actor,
                    now=now,
                    event_type="episode_paused",
                )
            updated = transition_job_tx(
                conn,
                job_id,
                "paused",
                actor=actor,
                now=now,
                event_type="job_paused",
                details={"reason_code": code, "closed_session_ids": closed},
            )
            conn.execute(
                "UPDATE jobs SET pause_reason_code = ?, pause_message = ? WHERE job_id = ?",
                (code, (message or "Job paused by operator.")[:300], job_id),
            )
            return {
                "schema_version": "1.0",
                "job_id": job_id,
                "status": updated.get("status"),
                "pause_reason_code": code,
                "closed_session_ids": closed,
                "preserved_completed_episode_ids": [
                    str(row["episode_id"])
                    for row in conn.execute(
                        "SELECT episode_id FROM job_episodes WHERE job_id = ? AND status = 'completed' ORDER BY ordinal",
                        (job_id,),
                    ).fetchall()
                ],
            }

    def report_session_limit(
        self,
        job_id: str,
        reason_code: str,
        *,
        message: str | None = None,
        actor: str = "operator",
        session_id: str | None = None,
        dry_run: bool | None = None,
    ) -> dict[str, Any]:
        effective_dry = self.dry_run or bool(dry_run)
        job = self.queue.get_job(job_id)
        if job is None:
            raise QueueError(QUEUE_JOB_UNKNOWN, "Job does not exist in the local queue.", job_id=job_id)
        if job.get("status") in ("completed", "cancelled"):
            raise QueueError(QUEUE_JOB_TERMINAL, "Terminal job cannot report a session limit.", job_id=job_id, status=job.get("status"))
        code = str(reason_code or SESSION_USAGE_LIMIT)
        if code not in AUTH_OR_USAGE_CODES:
            code = SESSION_AUTH_LIMIT if "AUTH" in code.upper() else SESSION_USAGE_LIMIT
        if effective_dry:
            return {
                "dry_run": True,
                "status": "planned",
                "job_id": job_id,
                "reason_code": code,
                "will_pause": True,
                "retry_attempted": False,
                "writes": 0,
            }
        now = self.queue.now()
        with self.queue.transaction() as conn:
            current = get_job_tx(conn, job_id)
            if current.get("status") == "paused":
                return {
                    "schema_version": "1.0",
                    "job_id": job_id,
                    "status": "paused",
                    "reason_code": current.get("pause_reason_code") or code,
                    "already_paused": True,
                    "retry_attempted": False,
                }
            active_rows = conn.execute(
                "SELECT session_id FROM sessions WHERE job_id = ? AND status = 'active'",
                (job_id,),
            ).fetchall()
            closed: list[str] = []
            for row in active_rows:
                sid = str(row["session_id"])
                conn.execute(
                    "UPDATE sessions SET status = 'stopped', ended_at = ?, stop_reason = ? WHERE session_id = ?",
                    (now, code, sid),
                )
                closed.append(sid)
                append_event(
                    conn,
                    job_id=job_id,
                    source_id=current.get("source_id"),
                    stage=current.get("stage"),
                    event_type="session_limit_reported",
                    actor=actor,
                    details={"session_id": sid, "reason_code": code, "retry_attempted": False},
                    timestamp=now,
                )
            for row in conn.execute(
                "SELECT episode_id, stage FROM job_episodes WHERE job_id = ? AND status = 'running' ORDER BY ordinal",
                (job_id,),
            ).fetchall():
                transition_episode_tx(
                    conn,
                    job_id,
                    str(row["episode_id"]),
                    str(row["stage"]),
                    "pending",
                    actor=actor,
                    now=now,
                    event_type="episode_paused",
                    details={"reason_code": code},
                )
            transition_job_tx(
                conn,
                job_id,
                "paused",
                actor=actor,
                now=now,
                event_type="job_paused",
                details={
                    "reason_code": code,
                    "closed_session_ids": closed,
                    "retry_attempted": False,
                    "resumable": True,
                },
            )
            conn.execute(
                "UPDATE jobs SET pause_reason_code = ?, pause_message = ? WHERE job_id = ?",
                (code, (message or "Provider authentication or usage limit reported. Stop and preserve progress.")[:300], job_id),
            )
            append_error(
                conn,
                job_id=job_id,
                episode_id=None,
                stage=current.get("stage"),
                attempt=None,
                error_code=code,
                error_class="provider_limit",
                message=(message or "Provider authentication or usage limit reported.")[:300],
                retryable=False,
                details={"retry_attempted": False, "closed_session_ids": closed},
                timestamp=now,
            )
            completed_ids = [
                str(row["episode_id"])
                for row in conn.execute(
                    "SELECT episode_id FROM job_episodes WHERE job_id = ? AND status = 'completed' ORDER BY ordinal",
                    (job_id,),
                ).fetchall()
            ]
            return {
                "schema_version": "1.0",
                "job_id": job_id,
                "status": "paused",
                "reason_code": code,
                "closed_session_ids": closed,
                "preserved_completed_episode_ids": completed_ids,
                "retry_attempted": False,
                "resumable": True,
            }

    def resume_job(
        self,
        job_id: str,
        *,
        actor: str = "operator",
        dry_run: bool | None = None,
    ) -> dict[str, Any]:
        effective_dry = self.dry_run or bool(dry_run)
        job = self.queue.get_job(job_id)
        if job is None:
            raise QueueError(QUEUE_JOB_UNKNOWN, "Job does not exist in the local queue.", job_id=job_id)
        if job.get("status") == "paused":
            if effective_dry:
                return {"dry_run": True, "status": "planned", "job_id": job_id, "will_resume": True, "writes": 0}
            now = self.queue.now()
            with self.queue.transaction() as conn:
                updated = transition_job_tx(
                    conn,
                    job_id,
                    "pending",
                    actor=actor,
                    now=now,
                    event_type="job_resumed",
                    details={"previous_reason_code": job.get("pause_reason_code")},
                    clear_pause=True,
                )
                return {
                    "schema_version": "1.0",
                    "job_id": job_id,
                    "status": updated.get("status"),
                    "resumed": True,
                }
        if job.get("status") in ("completed", "cancelled"):
            raise QueueError(QUEUE_JOB_TERMINAL, "Terminal job cannot be resumed.", job_id=job_id, status=job.get("status"))
        if effective_dry:
            return {
                "dry_run": True,
                "status": "planned",
                "job_id": job_id,
                "will_resume": False,
                "writes": 0,
                "message": "Job is not paused; no resume action would be applied.",
            }
        return {
            "schema_version": "1.0",
            "job_id": job_id,
            "status": job.get("status"),
            "resumed": False,
            "message": "Job is not paused; no resume action was applied.",
        }

    def retry_job(
        self,
        job_id: str,
        *,
        episode_id: str | None = None,
        actor: str = "operator",
        dry_run: bool | None = None,
    ) -> dict[str, Any]:
        effective_dry = self.dry_run or bool(dry_run)
        job = self.queue.get_job(job_id)
        if job is None:
            raise QueueError(QUEUE_JOB_UNKNOWN, "Job does not exist in the local queue.", job_id=job_id)
        if job.get("status") in ("completed", "cancelled"):
            raise QueueError(QUEUE_JOB_TERMINAL, "Terminal job cannot be retried.", job_id=job_id, status=job.get("status"))
        if job.get("status") == "paused":
            raise QueueError(QUEUE_JOB_PAUSED, "Paused job must be resumed before retrying episodes.", job_id=job_id)
        episodes = self.queue.job_episodes(job_id)
        if episode_id is not None:
            episodes = [row for row in episodes if row.get("episode_id") == episode_id]
            if not episodes:
                raise QueueError("QUEUE_EPISODE_UNKNOWN", "Episode is not part of this job.", job_id=job_id, episode_id=episode_id)
        retriable = [row for row in episodes if row.get("status") in {"failed", "retry_wait", "review_required"}]
        if not retriable:
            raise QueueError(
                QUEUE_INVALID_STATE_TRANSITION,
                "Job has no failed, retry-wait, or review-required episodes to retry.",
                job_id=job_id,
            )
        target_ids = [str(row["episode_id"]) for row in retriable]
        if effective_dry:
            return {
                "dry_run": True,
                "status": "planned",
                "job_id": job_id,
                "episode_ids": target_ids,
                "will_retry": True,
                "writes": 0,
            }
        now = self.queue.now()
        with self.queue.transaction() as conn:
            current = get_job_tx(conn, job_id)
            closed = self._close_active_sessions_tx(conn, current, reason="retry", now=now, actor=actor)
            for ep_id in target_ids:
                row = get_episode_tx(conn, job_id, ep_id)
                if row is None:
                    continue
                transition_episode_tx(
                    conn,
                    job_id,
                    ep_id,
                    str(row["stage"]),
                    "pending",
                    actor=actor,
                    now=now,
                    event_type="episode_retried",
                    details={"previous_status": row.get("status")},
                    failure_code=None,
                    failure_message=None,
                )
                conn.execute(
                    """
                    UPDATE job_episodes
                    SET attempt_count = 0, started_at = NULL, completed_at = NULL,
                        assigned_prompt_sha256 = NULL, assigned_session_id = NULL,
                        last_error_code = NULL, last_error_message = NULL
                    WHERE job_id = ? AND episode_id = ? AND stage = ?
                    """,
                    (job_id, ep_id, str(row["stage"])),
                )
            updated = transition_job_tx(
                conn,
                job_id,
                "pending",
                actor=actor,
                now=now,
                event_type="job_retried",
                details={"retried_episode_ids": target_ids, "closed_session_ids": closed},
                clear_pause=True,
            )
            return {
                "schema_version": "1.0",
                "job_id": job_id,
                "status": updated.get("status"),
                "retried_episode_ids": target_ids,
                "job_rows_created": 0,
                "duplicate_rows": 0,
            }

    def cancel_job(
        self,
        job_id: str,
        *,
        reason: str | None = None,
        actor: str = "operator",
        dry_run: bool | None = None,
    ) -> dict[str, Any]:
        effective_dry = self.dry_run or bool(dry_run)
        job = self.queue.get_job(job_id)
        if job is None:
            raise QueueError(QUEUE_JOB_UNKNOWN, "Job does not exist in the local queue.", job_id=job_id)
        if job.get("status") == "cancelled":
            return {"schema_version": "1.0", "job_id": job_id, "status": "cancelled", "already_cancelled": True}
        if job.get("status") == "completed":
            raise QueueError(QUEUE_JOB_TERMINAL, "Completed job cannot be cancelled.", job_id=job_id, status=job.get("status"))
        if effective_dry:
            return {"dry_run": True, "status": "planned", "job_id": job_id, "will_cancel": True, "writes": 0}
        now = self.queue.now()
        with self.queue.transaction() as conn:
            current = get_job_tx(conn, job_id)
            closed = self._close_active_sessions_tx(conn, current, reason="cancelled", now=now, actor=actor)
            for row in conn.execute(
                "SELECT episode_id, stage, status FROM job_episodes WHERE job_id = ? ORDER BY ordinal",
                (job_id,),
            ).fetchall():
                if row["status"] in {"completed", "cancelled"}:
                    continue
                transition_episode_tx(
                    conn,
                    job_id,
                    str(row["episode_id"]),
                    str(row["stage"]),
                    "cancelled",
                    actor=actor,
                    now=now,
                    event_type="episode_cancelled",
                    details={"reason": reason or "cancelled_by_operator"},
                )
            updated = transition_job_tx(
                conn,
                job_id,
                "cancelled",
                actor=actor,
                now=now,
                event_type="job_cancelled",
                details={"reason": reason or "cancelled_by_operator", "closed_session_ids": closed},
            )
            return {
                "schema_version": "1.0",
                "job_id": job_id,
                "status": updated.get("status"),
                "cancelled": True,
                "closed_session_ids": closed,
            }

    def recover(self, *, dry_run: bool | None = None) -> dict[str, Any]:
        effective_dry = self.dry_run or bool(dry_run)
        now = self.queue.now()
        expired_ids = self.queue.expired_job_ids(now)
        temp_files = self.state.temp_file_relative_names() if effective_dry else []
        if effective_dry:
            return {
                "dry_run": True,
                "status": "planned",
                "writes": 0,
                "expired_job_ids": expired_ids,
                "expired_job_count": len(expired_ids),
                "incomplete_episode_count": sum(
                    1
                    for job_id in expired_ids
                    for row in self.queue.job_episodes(job_id)
                    if row.get("status") not in {"completed", "cancelled"}
                ),
                "temp_files": temp_files,
            }
        moved_temps = self.state.recover_temp_files()
        recovered_jobs: list[dict[str, Any]] = []
        for job_id in expired_ids:
            job = self.queue.get_job(job_id)
            if job is None:
                continue
            inbox_dir = self._resolve_inbox_dir(job_id, None)
            ingest_result: dict[str, Any] | None = None
            if inbox_dir.is_dir():
                ingest_result = self.ingest_proposals(job_id, inbox_dir=inbox_dir, actor="recover")
            current = self.queue.get_job(job_id)
            if current is None:
                continue
            if current.get("status") != "running":
                recovered_jobs.append({
                    "job_id": job_id,
                    "recovered": False,
                    "reason": "job_finished_during_proposal_recovery",
                    "job_status": current.get("status"),
                    "ingest": ingest_result,
                    "recovered_episode_ids": [],
                })
                continue
            with self.queue.transaction() as conn:
                # Re-check lease expiry inside the transaction.
                current_tx = get_job_tx(conn, job_id)
                if current_tx.get("status") != "running" or str(current_tx.get("lease_expires_at") or "") > now:
                    continue
                expired_at = current_tx.get("lease_expires_at")
                closed = self._close_active_sessions_tx(conn, current_tx, reason="lease_expired", now=now, actor="recover")
                recovered_episode_ids: list[str] = []
                review_required_ids: list[str] = []
                for row in conn.execute(
                    "SELECT * FROM job_episodes WHERE job_id = ? ORDER BY ordinal",
                    (job_id,),
                ).fetchall():
                    episode = dict(row)
                    if episode["status"] in {"completed", "cancelled", "failed"}:
                        continue
                    ep_id = str(episode["episode_id"])
                    ep_stage = str(episode["stage"])
                    attempt = int(episode.get("attempt_count") or 0) + 1
                    max_attempts = int(episode.get("max_attempts") or DEFAULT_MAX_ATTEMPTS)
                    from_status = str(episode["status"])
                    if attempt >= max_attempts:
                        new_status = "review_required"
                        failure_code = MAX_ATTEMPTS_EXCEEDED
                        failure_message = "Interrupted worker exceeded the configured maximum attempts."
                        review_required_ids.append(ep_id)
                    else:
                        new_status = "pending"
                        failure_code = QUEUE_LEASE_RECOVERED
                        failure_message = "Worker lease expired; incomplete episode returned to pending."
                    transition_episode_tx(
                        conn,
                        job_id,
                        ep_id,
                        ep_stage,
                        new_status,
                        actor="recover",
                        now=now,
                        event_type="lease_recovered",
                        failure_code=failure_code,
                        failure_message=failure_message,
                        details={
                            "attempt_count": attempt,
                            "max_attempts": max_attempts,
                            "expired_at": expired_at,
                            "recovered_at": now,
                            "closed_session_ids": closed,
                        },
                    )
                    conn.execute(
                        """
                        UPDATE job_episodes
                        SET attempt_count = ?, assigned_prompt_sha256 = NULL,
                            assigned_session_id = NULL, started_at = NULL
                        WHERE job_id = ? AND episode_id = ? AND stage = ?
                        """,
                        (attempt, job_id, ep_id, ep_stage),
                    )
                    append_error(
                        conn,
                        job_id=job_id,
                        episode_id=ep_id,
                        stage=ep_stage,
                        attempt=attempt,
                        error_code=failure_code,
                        error_class="lease",
                        message=failure_message,
                        retryable=new_status != "review_required",
                        details={"expired_at": expired_at, "closed_session_ids": closed},
                        timestamp=now,
                    )
                    recovered_episode_ids.append(ep_id)
                remaining_rows = [dict(row) for row in conn.execute(
                    "SELECT * FROM job_episodes WHERE job_id = ? ORDER BY ordinal",
                    (job_id,),
                ).fetchall()]
                if remaining_rows and all(row["status"] == "completed" for row in remaining_rows):
                    transition_job_tx(
                        conn,
                        job_id,
                        "completed",
                        actor="recover",
                        now=now,
                        event_type="job_completed",
                        details={"recovered_episode_ids": recovered_episode_ids},
                    )
                    new_job_status = "completed"
                elif review_required_ids and all(row["status"] in {"completed", "review_required", "failed", "cancelled"} for row in remaining_rows):
                    transition_job_tx(
                        conn,
                        job_id,
                        "review_required",
                        actor="recover",
                        now=now,
                        event_type="job_review_required",
                        details={"review_required_episode_ids": review_required_ids},
                    )
                    new_job_status = "review_required"
                else:
                    transition_job_tx(
                        conn,
                        job_id,
                        "pending",
                        actor="recover",
                        now=now,
                        event_type="job_lease_recovered",
                        details={
                            "recovered_episode_ids": recovered_episode_ids,
                            "closed_session_ids": closed,
                            "expired_at": expired_at,
                        },
                    )
                    new_job_status = "pending"
            recovered_jobs.append({
                "job_id": job_id,
                "recovered": True,
                "job_status": new_job_status,
                "expired_at": current.get("lease_expires_at"),
                "closed_session_ids": closed,
                "recovered_episode_ids": recovered_episode_ids,
                "review_required_episode_ids": review_required_ids,
                "ingest": ingest_result,
            })
        return {
            "schema_version": "1.0",
            "recovered_at": now,
            "quarantined_temp_files": moved_temps,
            "temp_file_count": len(moved_temps),
            "expired_job_count": len(expired_ids),
            "recovered_job_count": len([item for item in recovered_jobs if item.get("recovered")]),
            "jobs": recovered_jobs,
        }

    def status(self, *, job_id: str | None = None, source_id: str | None = None) -> dict[str, Any]:
        jobs = self.queue.list_jobs(source_id=source_id)
        status_counts: dict[str, int] = {status: 0 for status in ("pending", "running", "paused", "retry_wait", "completed", "failed", "cancelled", "review_required")}
        for job in jobs:
            status = str(job.get("status") or "")
            if status in status_counts:
                status_counts[status] += 1
        if job_id is not None:
            job = self.queue.get_job(job_id)
            if job is None:
                raise QueueError(QUEUE_JOB_UNKNOWN, "Job does not exist in the local queue.", job_id=job_id)
            episodes = self.queue.job_episodes(job_id)
            sessions = self.queue.sessions_for_job(job_id)
            active = self.queue.active_session(job_id)
            errors = self.queue.errors(job_id=job_id)
            proposals = self.queue.proposal_count(job_id)
            return {
                "schema_version": "1.0",
                "state_root": str(self.state_root),
                "job": {
                    "job_id": job.get("job_id"),
                    "source_id": job.get("source_id"),
                    "stage": job.get("stage"),
                    "status": job.get("status"),
                    "worker_adapter": job.get("worker_adapter"),
                    "batch_size": int(job.get("batch_size") or 0),
                    "session_budget_minutes": int(job.get("session_budget_minutes") or 0),
                    "max_attempts": int(job.get("max_attempts") or 0),
                    "input_fingerprint": job.get("input_fingerprint"),
                    "template": {
                        "template_id": job.get("template_id"),
                        "version": int(job.get("template_version") or 0),
                        "sha256": job.get("template_sha256"),
                    },
                    "lease_owner": job.get("lease_owner"),
                    "lease_expires_at": job.get("lease_expires_at"),
                    "pause_reason_code": job.get("pause_reason_code"),
                    "pause_message": job.get("pause_message"),
                    "failure_code": job.get("failure_code"),
                    "failure_message": job.get("failure_message"),
                    "created_at": job.get("created_at"),
                    "updated_at": job.get("updated_at"),
                },
                "episodes": [
                    {
                        "episode_id": row.get("episode_id"),
                        "status": row.get("status"),
                        "input_fingerprint": row.get("input_fingerprint"),
                        "attempt_count": int(row.get("attempt_count") or 0),
                        "max_attempts": int(row.get("max_attempts") or 0),
                        "revision": int(row.get("revision") or 0),
                        "assigned_prompt_sha256": row.get("assigned_prompt_sha256"),
                        "assigned_session_id": row.get("assigned_session_id"),
                        "last_error_code": row.get("last_error_code"),
                        "last_error_message": row.get("last_error_message"),
                        "completed_at": row.get("completed_at"),
                    }
                    for row in episodes
                ],
                "completed_episode_ids": [str(row["episode_id"]) for row in episodes if row.get("status") == "completed"],
                "unfinished_episode_ids": [
                    str(row["episode_id"])
                    for row in episodes
                    if row.get("status") not in {"completed", "cancelled"}
                ],
                "active_session": {
                    "session_id": active.get("session_id"),
                    "adapter": active.get("adapter"),
                    "started_at": active.get("started_at"),
                    "deadline_at": active.get("deadline_at"),
                    "internal_cutoff_at": active.get("internal_cutoff_at"),
                    "lease_expires_at": active.get("lease_expires_at"),
                    "prompt_relpath": active.get("prompt_relpath"),
                    "inbox_relpath": active.get("inbox_relpath"),
                } if active else None,
                "session_count": len(sessions),
                "proposal_counts": proposals,
                "error_count": len(errors),
                "next_command": f"podcast-research queue next-prompt --job {job_id}",
            }
        return {
            "schema_version": "1.0",
            "state_root": str(self.state_root),
            "schema": self.queue.schema_status(),
            "job_count": len(jobs),
            "status_counts": status_counts,
            "proposal_counts": self.queue.proposal_count(),
            "jobs": [
                {
                    "job_id": job.get("job_id"),
                    "source_id": job.get("source_id"),
                    "stage": job.get("stage"),
                    "status": job.get("status"),
                    "worker_adapter": job.get("worker_adapter"),
                    "episode_count": len(self.queue.job_episodes(str(job["job_id"]))),
                    "completed_count": len([
                        row for row in self.queue.job_episodes(str(job["job_id"]))
                        if row.get("status") == "completed"
                    ]),
                    "lease_expires_at": job.get("lease_expires_at"),
                    "created_at": job.get("created_at"),
                    "updated_at": job.get("updated_at"),
                }
                for job in jobs
            ],
            "active_leases": [
                {
                    "job_id": job.get("job_id"),
                    "lease_owner": job.get("lease_owner"),
                    "lease_expires_at": job.get("lease_expires_at"),
                }
                for job in jobs
                if job.get("status") == "running" and job.get("lease_owner")
            ],
            "active_template": {
                "template_id": (self.queue.get_active_template(BASE_TEMPLATE_ID) or {}).get("template_id"),
                "version": (self.queue.get_active_template(BASE_TEMPLATE_ID) or {}).get("version"),
                "sha256": (self.queue.get_active_template(BASE_TEMPLATE_ID) or {}).get("sha256"),
            },
        }

    def history(
        self,
        *,
        job_id: str | None = None,
        episode_id: str | None = None,
        source_id: str | None = None,
    ) -> dict[str, Any]:
        events = self.queue.events(job_id=job_id, episode_id=episode_id, source_id=source_id)
        errors = self.queue.errors(job_id=job_id, episode_id=episode_id)
        return {
            "schema_version": "1.0",
            "job_id": job_id,
            "episode_id": episode_id,
            "source_id": source_id,
            "events": events,
            "errors": errors,
        }

    def claim_job(
        self,
        *,
        worker_adapter: str | None = None,
        job_id: str | None = None,
        lease_owner: str,
        lease_seconds: int = DEFAULT_LEASE_SECONDS,
        dry_run: bool | None = None,
    ) -> dict[str, Any] | None:
        if self.dry_run or dry_run:
            return None
        return self.queue.claim_job(
            worker_adapter=worker_adapter,
            job_id=job_id,
            lease_owner=lease_owner,
            lease_seconds=lease_seconds,
        )

    def heartbeat(
        self,
        job_id: str,
        *,
        lease_owner: str,
        lease_seconds: int = DEFAULT_LEASE_SECONDS,
    ) -> dict[str, Any]:
        return self.queue.heartbeat(job_id, lease_owner=lease_owner, lease_seconds=lease_seconds)


# Fix accidental placeholder import guard (kept simple for static analysis).
__all__ = [
    "PodcastQueueService",
    "QueueError",
    "sanitize_errors",
]
