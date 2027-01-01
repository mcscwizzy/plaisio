"""Application service layer for the private, local-only Research Console.

Every console view and action composes existing PRI2-PRI6 services directly:
ResearchBackend for review, rights, eligibility, and publication; and
PodcastQueueService for queue, worker, proposal, template, and recovery flows.
This module adds only local presentation data shaping, private registry draft
management, console audit logging, and baseline guards.
"""

from __future__ import annotations

from datetime import datetime, timezone
import difflib
import json
from pathlib import Path
from typing import Any, Iterable, Mapping
from urllib.parse import quote as quote_escape

from framework.research.podcasts import (
    PRI5_TEMPLATE_ID,
    PodcastQueueService,
    ResearchBackend,
    StateStore,
    canonical_sha256,
    episode_catalogue_fingerprint,
    episode_fingerprint,
    podcast_metadata_fingerprint,
)
from framework.research.podcasts.workers import AUTH_OR_USAGE_CODES
from framework.research.podcasts.queue import QueueError, QueueStore
from framework.research.podcasts.review import (
    ALLOWED_CONFLICT_FOR_APPROVAL,
    ALLOWED_DUPLICATE_FOR_APPROVAL,
    ALLOWED_GROUNDING_FOR_APPROVAL,
    CONFLICT_DISPOSITIONS,
    DUPLICATE_DISPOSITIONS,
    GROUNDING_DISPOSITIONS,
    PENDING_REVIEW_STATES,
    REVIEW_DECISIONS,
)
from framework.research.podcasts.review_store import ReviewStore
from framework.research.podcasts.security import SecurityError, safe_join
from framework.research.podcasts.storage import atomic_write_json
from framework.research.podcasts.validators import (
    ALLOWED_CHANNELS,
    RIGHTS_DIMENSIONS,
    RIGHTS_STATUSES,
    SUBJECT_LABELS,
    load_source_episodes,
    validate_observation,
    validate_registry,
    validate_source,
)
from framework.research.podcasts.workspace import ResearchWorkspace

from .adapters import (
    AdapterConfigError,
    adapter_capabilities,
    adapter_registry,
    validate_configured_adapter,
)
from .backups import BackupError, BackupService
from .config import (
    ConsoleConfig,
    ConsoleConfigError,
    validate_bind_host,
    validate_port,
)
from .git_workflow import GitWorkflowError, GitWorkflowService
from .security import (
    ConsoleSecurityError,
    redact_text,
    reject_credential_fields,
)
from .store import ConsoleStore

EDITOR_ADVANCED_JSON_FIELDS = {
    "speaker_json": "speaker",
    "speaker_argument_json": "speaker_argument",
    "verified_evidence_json": "verified_evidence",
    "competing_interpretations_json": "competing_interpretations",
    "research_trail_relationships_json": "research_trail_relationships",
    "original_language_observations_json": "original_language_observations",
}
EDITOR_LIST_FIELDS = (
    "primary_scripture_references",
    "related_scripture_references",
    "research_subjects",
    "evidence_classifications",
)
EDITOR_TEXT_FIELDS = ("observation", "evidence_boundary_note", "ai_disclosure")
SOURCE_PROTECTED_OUTPUT_NAMES = {"bhf_web", "framework", "canonical_library", "docs", "tests", "tools", "scripts", "state"}
SMOKE_STATUS_FILENAME = "synthetic-smoke-test.json"
WORKER_SESSION_LOG_RELPATH = ("logs", "worker-sessions.jsonl")


class ConsoleActionError(Exception):
    """Structured error for a private console action or validation failure."""

    def __init__(self, code: str, message: str, status_code: int = 400, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            payload["details"] = self.details
        return payload


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_json_list(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        items = text.replace("\n", ",").split(",")
    else:
        items = [raw]
    result: list[str] = []
    for item in items:
        value = str(item).strip()
        if value and value not in result:
            result.append(value)
    return result


def _parse_optional_int(value: Any, *, name: str, minimum: int = 0, maximum: int | None = None) -> int | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        parsed = int(str(value).strip())
    except ValueError as exc:
        raise ConsoleActionError("FORM_VALUE_INVALID", f"{name} must be an integer.") from exc
    if parsed < minimum or (maximum is not None and parsed > maximum):
        limit = f"between {minimum} and {maximum}" if maximum is not None else f"at least {minimum}"
        raise ConsoleActionError("FORM_VALUE_INVALID", f"{name} must be {limit}.")
    return parsed


def _json_pretty(value: Any, limit: int = 22000) -> str:
    text = json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True)
    if len(text) > limit:
        return text[:limit] + "\n… truncated for display …"
    return text


def _parse_frontmatter(text: str) -> list[dict[str, str]]:
    lines = text.splitlines()
    entries: list[dict[str, str]] = []
    for line in lines:
        if line.startswith("---") or not line.strip():
            continue
        if ":" in line:
            key, value = line.split(":", 1)
            entries.append({"name": key.strip(), "value": value.strip()})
    return entries


class ConsoleService:
    """Compose PRI2-PRI6 services for private Research Console views/actions."""

    def __init__(self, config: ConsoleConfig) -> None:
        self.config = config

    # ------------------------------------------------------------------
    # Service composition and shared helpers

    def backend(self) -> ResearchBackend:
        return ResearchBackend(
            root=self.config.root,
            state_dir=self.config.state_dir,
            registry_path=self.config.registry_path,
            clock=self.config.clock,
        )

    def queue_service(self) -> PodcastQueueService:
        return PodcastQueueService(
            root=self.config.root,
            state_dir=self.config.state_dir,
            registry_path=self.config.registry_path,
            clock=self.config.clock,
            dry_run=False,
        )

    def console_store(self) -> ConsoleStore:
        return ConsoleStore(self.config.state_dir, clock=self.config.clock)

    def backup_service(self) -> BackupService:
        return BackupService(self.config)

    def git_service(self) -> GitWorkflowService:
        return GitWorkflowService(self.config, console_store=self.console_store())

    def workspace(self) -> ResearchWorkspace:
        return ResearchWorkspace(
            root=self.config.root,
            state_dir=self.config.state_dir,
            registry_path=self.config.registry_path,
            clock=self.config.clock,
        )

    @property
    def settings(self) -> dict[str, Any]:
        return self.config.load_settings()

    def _log(
        self,
        *,
        actor: str,
        role: str,
        action: str,
        target_type: str | None = None,
        target_id: str | None = None,
        outcome: str = "ok",
        details: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self.console_store().record_action(
            actor=actor,
            role=role,
            action=action,
            target_type=target_type,
            target_id=target_id,
            outcome=outcome,
            details=details,
        )

    def record_rejected_action(
        self,
        *,
        actor: str,
        role: str,
        action: str,
        target_type: str | None,
        target_id: str | None,
        error_code: str,
        message: str,
    ) -> None:
        try:
            self._log(
                actor=actor,
                role=role,
                action=action,
                target_type=target_type,
                target_id=target_id,
                outcome="rejected",
                details={"error_code": error_code, "message": message[:300]},
            )
        except Exception:
            pass

    def load_registry(self) -> dict[str, Any]:
        try:
            payload = json.loads(Path(self.config.registry_path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ConsoleActionError(
                "REGISTRY_READ_FAILED",
                "The private draft source registry could not be read.",
                status_code=500,
                error=type(exc).__name__,
            ) from exc
        if not isinstance(payload, dict):
            raise ConsoleActionError("REGISTRY_INVALID", "The private draft source registry must be a JSON object.", status_code=500)
        return payload

    def _write_registry(self, registry: Mapping[str, Any]) -> None:
        path = Path(self.config.registry_path)
        if path.is_symlink():
            raise ConsoleActionError("REGISTRY_PATH_UNSAFE", "Private registry path must not be a symlink.")
        if path.resolve() == Path(self.config.tracked_registry_path).resolve():
            raise ConsoleActionError("REGISTRY_PATH_UNSAFE", "The console never writes the tracked source registry.")
        atomic_write_json(path, dict(registry))

    def _source_catalog(self, registry: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        active_registry = registry if registry is not None else self.load_registry()
        sources: list[dict[str, Any]] = []
        for source in active_registry.get("sources") or []:
            if not isinstance(source, Mapping):
                continue
            source_id = str(source.get("source_id") or "")
            episodes = load_source_episodes(source, base_dir=self.config.root)
            podcast = source.get("podcast") if isinstance(source.get("podcast"), Mapping) else {}
            sources.append(
                {
                    "source": dict(source),
                    "source_id": source_id,
                    "name": podcast.get("name") or source_id,
                    "episodes": episodes,
                    "episode_count": len(episodes),
                }
            )
        return sources

    @staticmethod
    def _review_state_brief(decision: Mapping[str, Any] | None, revision_row: Mapping[str, Any]) -> str:
        if decision is None:
            return "pending"
        if decision.get("decision") == "approved":
            valid = (
                int(decision.get("revision") or 0) == int(revision_row.get("revision") or 0)
                and decision.get("content_sha256") == revision_row.get("content_sha256")
                and decision.get("provenance_sha256") == revision_row.get("provenance_sha256")
                and decision.get("actor_kind") == "human"
            )
            return "approved" if valid else "stale_approval"
        return str(decision.get("decision") or "pending")

    @staticmethod
    def _review_counts_from_store(store: ReviewStore) -> dict[str, Any]:
        revisions = store.latest_revisions()
        decisions = store.latest_decisions()
        counts: dict[str, int] = {}
        for row in revisions:
            state = ConsoleService._review_state_brief(decisions.get(str(row["observation_id"])), row)
            counts[state] = counts.get(state, 0) + 1
        pending_backlog = sum(counts.get(key, 0) for key in PENDING_REVIEW_STATES)
        return {
            "observation_count": len(revisions),
            "review_state_counts": dict(sorted(counts.items())),
            "pending_backlog": pending_backlog,
            "latest_revisions": revisions,
            "latest_decisions": decisions,
        }

    def read_prompt_text(self, prompt_relpath: str | None) -> str | None:
        if not prompt_relpath:
            return None
        try:
            path = safe_join(self.config.state_dir, *str(prompt_relpath).split("/"))
        except Exception:
            return None
        if not path.is_file():
            return None
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return None

    def _inbox_files(self, job_id: str) -> list[dict[str, Any]]:
        inbox_dir = safe_join(self.config.state_dir, "inbox", str(job_id))
        if not inbox_dir.is_dir():
            return []
        rows: list[dict[str, Any]] = []
        for entry in sorted(inbox_dir.iterdir(), key=lambda path: path.name):
            if entry.is_symlink() or not entry.is_file():
                continue
            stat = entry.stat()
            rows.append(
                {
                    "name": entry.name,
                    "bytes": stat.st_size,
                    "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
                    .replace(microsecond=0)
                    .isoformat()
                    .replace("+00:00", "Z"),
                    "is_json": entry.name.endswith(".json"),
                    "is_partial": entry.name.endswith(".tmp"),
                }
            )
        return rows[:100]

    # ------------------------------------------------------------------
    # PRI10B guided operator workflow views

    @staticmethod
    def _documented_commands(is_demo: bool) -> dict[str, Any]:
        return {
            "launch_command": "freebuff --cwd .",
            "console_command": (
                ".venv/bin/python -m tools.research_console.server --demo"
                if is_demo
                else ".venv/bin/python -m tools.research_console.server --state-dir .bhf-data/podcast-research"
            ),
            "documented_flags": ["--continue", "--cwd", "--trust-agents", "--version", "--help"],
            "note": (
                "Freebuff is interactive and operator-attended. These are the documented CLI flags only; "
                "there is no documented headless prompt/exec flag, timeout flag, or automatic session chaining."
            ),
        }

    def _rights_latest_map(self, review_store: ReviewStore) -> dict[tuple[str, str, str], dict[str, Any]]:
        rights_latest: dict[tuple[str, str, str], dict[str, Any]] = {}
        for row in review_store.rights_decisions():
            rights_latest[
                (str(row.get("target_type")), str(row.get("target_id")), str(row.get("dimension")))
            ] = row
        return rights_latest

    def podcasts_view(self, *, query: str = "", source_id: str = "") -> dict[str, Any]:
        """Searchable podcast source cards with season-grouped episodes and progress."""

        config = self.config
        registry = self.load_registry()
        catalog = self._source_catalog(registry)
        episodes = self.episodes_view()
        queue_store = QueueStore(config.state_dir, root=config.root, clock=config.clock, dry_run=False)
        review_store = ReviewStore(config.state_dir, clock=config.clock)
        rights_latest = self._rights_latest_map(review_store)
        jobs = queue_store.list_jobs()
        progress_by_source: dict[str, dict[str, Any]] = {}
        for job in jobs:
            job_id = str(job.get("job_id"))
            src_id = str(job.get("source_id") or "")
            bucket = progress_by_source.setdefault(
                src_id,
                {"job_count": 0, "episode_rows": 0, "completed_rows": 0, "active_jobs": 0},
            )
            rows = queue_store.job_episodes(job_id)
            bucket["job_count"] += 1
            bucket["episode_rows"] += len(rows)
            bucket["completed_rows"] += sum(1 for row in rows if row.get("status") == "completed")
            if queue_store.active_session(job_id) is not None:
                bucket["active_jobs"] += 1

        search = query.strip().lower()
        selected_source = source_id.strip()
        episodes_by_source: dict[str, list[dict[str, Any]]] = {}
        for record in episodes.get("episodes") or []:
            episodes_by_source.setdefault(str(record["source_id"]), []).append(record)

        source_cards: list[dict[str, Any]] = []
        for src in catalog:
            src_id = str(src["source_id"])
            if selected_source and src_id != selected_source:
                continue
            source = src["source"]
            podcast = source.get("podcast") if isinstance(source.get("podcast"), Mapping) else {}
            source_name = str(podcast.get("name") or src_id)
            source_matches = bool(
                search and (search in source_name.lower() or search in src_id.lower())
            )
            source_episodes = episodes_by_source.get(src_id, [])
            matched_episodes: list[dict[str, Any]] = []
            for record in source_episodes:
                if selected_source and src_id != selected_source:
                    continue
                if not search or source_matches:
                    matched_episodes.append(record)
                    continue
                if search in str(record.get("title") or "").lower() or search in str(record.get("episode_id") or "").lower():
                    matched_episodes.append(record)
            if search and not source_matches and not matched_episodes:
                continue
            stored_rights = source.get("rights") if isinstance(source.get("rights"), Mapping) else {}
            rights_statuses: dict[str, str] = {}
            for dimension in RIGHTS_DIMENSIONS:
                recorded = rights_latest.get(("source", src_id, dimension))
                if recorded is not None:
                    rights_statuses[dimension] = str(recorded.get("status") or "unknown")
                else:
                    entry = stored_rights.get(dimension)
                    rights_statuses[dimension] = (
                        str(entry.get("status") or "unknown") if isinstance(entry, Mapping) else "unknown"
                    )
            seasons: dict[str, dict[str, Any]] = {}
            for record in matched_episodes:
                season_value = record.get("season_number")
                if season_value is None or str(season_value).strip() == "":
                    key = "unseasoned"
                    label = "Other episodes"
                    sort_key = 999999
                else:
                    key = str(season_value)
                    label = f"Season {season_value}"
                    sort_key = int(season_value) if str(season_value).isdigit() else 999998
                bucket = seasons.setdefault(
                    key, {"key": key, "label": label, "sort_key": sort_key, "episodes": []}
                )
                bucket["episodes"].append(record)
            season_groups = sorted(seasons.values(), key=lambda item: (item["sort_key"], item["label"]))
            for group in season_groups:
                group["episodes"].sort(
                    key=lambda record: (
                        int(record.get("episode_number") or 0),
                        str(record.get("title") or ""),
                    )
                )
            transcript_accessible = sum(
                1
                for record in (episodes_by_source.get(src_id, []))
                if record.get("transcript_availability") == "accessible"
            )
            progress = progress_by_source.get(
                src_id,
                {"job_count": 0, "episode_rows": 0, "completed_rows": 0, "active_jobs": 0},
            )
            observation_count = sum(
                int(record.get("review_observation_count") or 0)
                for record in (episodes_by_source.get(src_id, []))
            )
            pending_observation_count = sum(
                int(record.get("review_state_counts", {}).get(state, 0))
                for record in (episodes_by_source.get(src_id, []))
                for state in PENDING_REVIEW_STATES
            )
            source_cards.append(
                {
                    "source_id": src_id,
                    "name": source_name,
                    "publisher": podcast.get("publisher"),
                    "language": podcast.get("language"),
                    "official_website": podcast.get("official_website"),
                    "episode_count": len(episodes_by_source.get(src_id, [])),
                    "matched_episode_count": len(matched_episodes),
                    "transcript_accessible_count": transcript_accessible,
                    "rights_statuses": rights_statuses,
                    "rights_ready_for_publication": rights_statuses.get("publication") == "granted",
                    "progress": {
                        **progress,
                        "remaining_rows": max(0, int(progress["episode_rows"]) - int(progress["completed_rows"])),
                        "observation_count": observation_count,
                        "pending_observation_count": pending_observation_count,
                    },
                    "seasons": season_groups,
                }
            )

        read_only_sources: list[dict[str, Any]] = []
        tracked_path = Path(config.tracked_registry_path)
        if tracked_path.is_file() and not selected_source:
            try:
                tracked = json.loads(tracked_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                tracked = {}
            private_ids = {str(src["source_id"]) for src in catalog}
            for source in tracked.get("sources") or []:
                if not isinstance(source, Mapping):
                    continue
                tracked_id = str(source.get("source_id") or "")
                adapter = source.get("adapter") if isinstance(source.get("adapter"), Mapping) else {}
                if "naked-bible" not in tracked_id.lower() and "naked_bible" not in str(adapter.get("id") or ""):
                    continue
                if search and search not in str((source.get("podcast") or {}).get("name") or tracked_id).lower() and search not in tracked_id.lower():
                    continue
                if tracked_id in private_ids:
                    continue
                podcast = source.get("podcast") if isinstance(source.get("podcast"), Mapping) else {}
                stored_rights = source.get("rights") if isinstance(source.get("rights"), Mapping) else {}
                read_only_sources.append(
                    {
                        "source_id": tracked_id,
                        "name": podcast.get("name") or tracked_id,
                        "publisher": podcast.get("publisher"),
                        "adapter_id": str(adapter.get("id") or "naked-bible-compatibility"),
                        "rights_statuses": {
                            dimension: (
                                str((stored_rights.get(dimension) or {}).get("status") or "unknown")
                                if isinstance(stored_rights.get(dimension), Mapping)
                                else "unknown"
                            )
                            for dimension in RIGHTS_DIMENSIONS
                        },
                        "note": (
                            "Read-only Naked Bible compatibility mapping. The legacy archive remains the master record. "
                            "This console does not enable acquisition, queue, review, or publication controls for it."
                        ),
                    }
                )
        return {
            "query": query,
            "source_filter": selected_source,
            "sources": source_cards,
            "read_only_sources": read_only_sources,
            "source_count": len(source_cards),
            "total_episode_count": sum(int(card["episode_count"]) for card in source_cards),
            "matched_episode_count": sum(int(card["matched_episode_count"]) for card in source_cards),
            "selectable_count": sum(
                1
                for card in source_cards
                for group in card["seasons"]
                for record in group["episodes"]
                if record.get("selectable")
            ),
            "registry_revision": episodes.get("registry_revision"),
            "settings": episodes.get("settings"),
            "supported_adapters": episodes.get("supported_adapters") or [],
            "templates": episodes.get("templates") or [],
            "is_demo": config.is_demo_workspace,
        }

    @staticmethod
    def _job_status_label(status: str) -> str:
        """Human job status label. External execution is never verified."""

        if status == "running":
            return "Awaiting Freebuff results"
        return status.replace("_", " ")

    def _research_proposal_status(self, job_id: str, inbox_files: list[dict[str, Any]], proposal_counts: Mapping[str, int]) -> dict[str, Any]:
        json_files = [item for item in inbox_files if item.get("is_json")]
        ingested_total = sum(int(count or 0) for count in proposal_counts.values())
        pending_files = max(0, len(json_files) - ingested_total)
        return {
            "json_file_count": len(json_files),
            "partial_file_count": sum(1 for item in inbox_files if item.get("is_partial")),
            "ingested_total": ingested_total,
            "pending_file_count": pending_files,
            "has_unimported_proposals": pending_files > 0,
        }

    def poll_proposals(self, job_id: str) -> dict[str, Any]:
        """Bounded read-only inspection of completed proposal files for the guided flow."""

        queue_store = self.queue_service().queue
        job = queue_store.get_job(job_id)
        if job is None:
            raise ConsoleActionError("QUEUE_JOB_UNKNOWN", "Job does not exist in the local queue.", status_code=404, job_id=job_id)
        inbox_files = self._inbox_files(job_id)
        proposal_counts = queue_store.proposal_count(job_id)
        status = self._research_proposal_status(job_id, inbox_files, proposal_counts)
        return {
            "job_id": job_id,
            "read_only": True,
            "writes": 0,
            "checked_at": _utc_now(),
            "inbox_relpath": f"inbox/{job_id}/",
            "files": inbox_files,
            "proposal_counts": dict(proposal_counts),
            "waiting_for_proposals": not status["has_unimported_proposals"],
            **status,
        }

    def research_workflow_view(
        self,
        *,
        job_id: str = "",
        notice: str = "",
        ingest_summary: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Guided Select Episodes -> Prepare -> Run Freebuff -> Import -> Review view."""

        worker_data = self.worker_view(job_id=job_id)
        jobs = worker_data["jobs"]
        selected = worker_data["selected"]
        selected_job_id = worker_data["selected_job_id"]
        job_options = []
        for job in jobs:
            status_value = str(job.get("status") or "")
            job_options.append(
                {
                    "job_id": job.get("job_id"),
                    "source_id": job.get("source_id"),
                    "status": job.get("status"),
                    "status_label": self._job_status_label(status_value),
                    "worker_adapter": job.get("worker_adapter"),
                }
            )
        steps_spec = [
            ("select_episodes", "Select Episodes"),
            ("prepare_research", "Prepare Research"),
            ("run_freebuff", "Run Freebuff"),
            ("import_results", "Import Results"),
            ("review_observations", "Review Observations"),
        ]
        commands = self._documented_commands(self.config.is_demo_workspace)
        if selected is None:
            state = "select_episodes"
            current_key = "select_episodes"
            steps = []
            for index, (key, label) in enumerate(steps_spec):
                steps.append(
                    {
                        "key": key,
                        "label": label,
                        "number": index + 1,
                        "status": "current" if key == current_key else "pending",
                    }
                )
            return {
                "state": state,
                "state_label": "Select episodes",
                "state_description": "Choose normalized episodes from a podcast to start a guided research job.",
                "current_step_number": 1,
                "current_step_label": "Select Episodes",
                "step_count": len(steps_spec),
                "job_status_label": "",
                "selected_job_id": selected_job_id,
                "selected": None,
                "jobs": job_options,
                "steps": steps,
                "next_action": {
                    "kind": "link",
                    "label": "Select episodes",
                    "href": "/podcasts",
                },
                "prompt_text": None,
                "inbox_files": [],
                "proposal_counts": {},
                "proposal_status": {
                    "json_file_count": 0,
                    "partial_file_count": 0,
                    "ingested_total": 0,
                    "pending_file_count": 0,
                    "has_unimported_proposals": False,
                },
                "pending_observation_count": 0,
                "observation_total": 0,
                "review_href": "/review",
                "messages": [],
                "commands": commands,
                "notice": notice,
                "ingest_summary": dict(ingest_summary) if ingest_summary else None,
                "is_demo": self.config.is_demo_workspace,
                "empty_state": not jobs,
            }

        job = selected["job"]
        job_id_value = str(job.get("job_id"))
        job_status = str(job.get("status") or "unknown")
        inbox_files = selected["inbox_files"]
        proposal_counts = selected.get("proposal_counts") or {}
        proposal_status = self._research_proposal_status(job_id_value, inbox_files, proposal_counts)
        remaining_count = int(selected.get("remaining_count") or 0)
        completed_count = int(selected.get("completed_count") or 0)
        sessions = selected.get("sessions") or []
        active_session = selected.get("active_session")
        worker_state = selected.get("worker_state") or {}
        worker_state_value = str(worker_state.get("state") or "unknown")
        interrupted_sessions = selected.get("interrupted_sessions") or []
        requires_recover = bool(selected.get("requires_recover"))
        prompt_text = selected.get("prompt_text")
        has_proposal_ingested = int(proposal_status["ingested_total"]) > 0
        review_store = ReviewStore(self.config.state_dir, clock=self.config.clock)
        source_id = str(job.get("source_id") or "")
        latest_revisions = [row for row in review_store.latest_revisions() if str(row.get("source_id")) == source_id]
        latest_decisions = review_store.latest_decisions()
        review_state_counts: dict[str, int] = {}
        for row in latest_revisions:
            state_name = self._review_state_brief(
                latest_decisions.get(str(row.get("observation_id"))), row
            )
            review_state_counts[state_name] = review_state_counts.get(state_name, 0) + 1
        pending_observation_count = sum(
            review_state_counts.get(key, 0) for key in PENDING_REVIEW_STATES
        )
        observation_total = len(latest_revisions)

        all_completed = remaining_count == 0 and len(selected.get("episodes") or []) > 0
        if job_status == "cancelled":
            state = "complete"
        elif job_status == "completed" or all_completed:
            state = "review_observations" if pending_observation_count > 0 else "complete"
        elif proposal_status["has_unimported_proposals"]:
            state = "import_results"
        elif requires_recover or interrupted_sessions or worker_state_value in {"expired", "interrupted", "paused_limit"}:
            state = "continue_research"
        elif not sessions:
            state = "prepare_research"
        elif job_status in {"failed", "retry_wait", "review_required", "paused"}:
            state = "continue_research"
        elif active_session is None and remaining_count > 0:
            state = "continue_research"
        elif prompt_text is None and active_session is None:
            state = "prepare_research"
        else:
            state = "run_freebuff"

        state_labels = {
            "select_episodes": "Select episodes",
            "prepare_research": "Prepare research",
            "run_freebuff": "Awaiting Freebuff results",
            "import_results": "Import results",
            "review_observations": "Review observations",
            "continue_research": "Continue research",
            "complete": "Research complete for this job",
        }
        state_descriptions = {
            "prepare_research": "Create the research prompt for the unfinished episodes in this job. Only unfinished episodes are assigned.",
            "run_freebuff": "Awaiting Freebuff results. Copy the prompt, open Freebuff manually in your terminal or browser, and let it write one complete JSON proposal file to the job inbox. No worker process is assumed to be running.",
            "import_results": "Proposal files are waiting in the job inbox. Import them to validate and accept completed results. This is an explicit operator action.",
            "review_observations": "Accepted proposals create draft observations that need human editorial review. Automated checks never approve observations.",
            "continue_research": "Unfinished episodes remain. Import completed results first, recover an expired lease when needed, then generate a continuation prompt for unfinished episodes only.",
            "complete": (
                "This job was cancelled. Completed work is preserved and finished episodes are never reassigned."
                if job_status == "cancelled"
                else "All assigned episodes are completed and no pending observations remain for this source."
            ),
        }
        current_key = {
            "select_episodes": "select_episodes",
            "prepare_research": "prepare_research",
            "continue_research": "prepare_research",
            "run_freebuff": "run_freebuff",
            "import_results": "import_results",
            "review_observations": "review_observations",
            "complete": "review_observations",
        }[state]
        step_done = {
            "select_episodes": True,
            "prepare_research": bool(sessions) or state in {"run_freebuff", "import_results", "review_observations", "complete"},
            "run_freebuff": bool(has_proposal_ingested or completed_count > 0 or state in {"import_results", "review_observations", "complete"}),
            "import_results": bool(has_proposal_ingested) and not proposal_status["has_unimported_proposals"],
            "review_observations": state == "complete" or (observation_total > 0 and pending_observation_count == 0),
        }
        current_index = [key for key, _label in steps_spec].index(current_key)
        steps = []
        for index, (key, label) in enumerate(steps_spec):
            if state == "complete":
                status_value = "done"
            elif key == current_key:
                status_value = "current"
            elif step_done.get(key) or index < current_index:
                status_value = "done"
            else:
                status_value = "pending"
            steps.append({"key": key, "label": label, "number": index + 1, "status": status_value})
        current_step = steps[current_index] if steps else {"number": 1, "label": steps_spec[0][1]}

        messages: list[dict[str, str]] = []
        if requires_recover:
            messages.append(
                {
                    "kind": "warning",
                    "text": (
                        "The session lease expired. A lease record does not prove an external Freebuff process is running. "
                        "Import any completed proposal files, then recover the expired lease before continuing."
                    ),
                }
            )
        if any(item.get("operational_state") == "paused_limit" for item in interrupted_sessions):
            messages.append(
                {
                    "kind": "warning",
                    "text": (
                        "A session stopped because of a provider authentication or usage limit. The limit is never bypassed; "
                        "resumable state is kept for a later operator-attended session."
                    ),
                }
            )
        if interrupted_sessions and not requires_recover:
            messages.append(
                {
                    "kind": "warning",
                    "text": (
                        "A session ended before completing all assigned episodes. Completed work is preserved and "
                        "finished episodes are never reassigned."
                    ),
                }
            )
        if job_status in {"failed", "retry_wait", "review_required", "paused"}:
            messages.append(
                {
                    "kind": "warning",
                    "text": f"This job is {job_status.replace('_', ' ')}. Use recovery or queue controls before a new prompt.",
                }
            )
        if job_status == "cancelled":
            messages.append(
                {"kind": "warning", "text": "This job was cancelled. Completed episodes stay completed."}
            )
        if prompt_text is None and selected.get("selected_session") is not None:
            messages.append(
                {
                    "kind": "error",
                    "text": "The generated prompt file for this session could not be read from private state.",
                }
            )

        review_base = f"/review?source_id={quote_escape(source_id)}"
        review_href = review_base + ("&pending_only=yes" if pending_observation_count else "")
        next_action: dict[str, Any]
        if state == "prepare_research":
            next_action = {
                "kind": "prepare",
                "label": "Prepare research prompt",
                "form_action": f"/research/{quote_escape(job_id_value)}/prepare",
            }
        elif state == "run_freebuff":
            next_action = {
                "kind": "instruction",
                "label": "Copy the prompt and run Freebuff manually",
                "poll_url": f"/research/poll?job_id={quote_escape(job_id_value)}",
            }
        elif state == "import_results":
            next_action = {
                "kind": "ingest",
                "label": "Import completed results",
                "form_action": f"/research/{quote_escape(job_id_value)}/ingest",
            }
        elif state == "continue_research":
            next_action = {
                "kind": "continue",
                "label": "Generate continuation prompt for unfinished episodes",
                "form_action": f"/research/{quote_escape(job_id_value)}/continue",
            }
        elif state == "review_observations":
            next_action = {"kind": "link", "label": "Review observations", "href": review_href}
        else:
            next_action = {"kind": "link", "label": "Back to Dashboard", "href": "/"}

        return {
            "state": state,
            "state_label": state_labels.get(state, state),
            "state_description": state_descriptions.get(state, ""),
            "current_step_number": current_step["number"],
            "current_step_label": current_step["label"],
            "step_count": len(steps_spec),
            "job_status_label": self._job_status_label(job_status),
            "selected_job_id": selected_job_id,
            "selected": selected,
            "jobs": job_options,
            "steps": steps,
            "next_action": next_action,
            "prompt_text": prompt_text,
            "inbox_files": inbox_files,
            "inbox_relpath": f"inbox/{job_id_value}/",
            "proposal_counts": proposal_counts,
            "proposal_status": proposal_status,
            "pending_observation_count": pending_observation_count,
            "observation_total": observation_total,
            "review_href": review_href,
            "messages": messages,
            "commands": commands,
            "notice": notice,
            "ingest_summary": dict(ingest_summary) if ingest_summary else None,
            "is_demo": self.config.is_demo_workspace,
            "empty_state": False,
            "expired_lease": requires_recover,
            "continuation_available": bool(selected.get("can_generate_prompt")) and remaining_count > 0,
            "recover_action": f"/research/recover?job_id={quote_escape(job_id_value)}",
        }

    # ------------------------------------------------------------------
    # Overview

    def overview(self) -> dict[str, Any]:
        config = self.config
        queue_store = QueueStore(config.state_dir, root=config.root, clock=config.clock, dry_run=False)
        review_store = ReviewStore(config.state_dir, clock=config.clock)
        console_store = self.console_store()
        registry = self.load_registry()
        catalog = self._source_catalog(registry)
        registry_episode_ids = {str(ep.get("episode_id")) for src in catalog for ep in src["episodes"]}
        tracked_registry_episode_count = sum(src["episode_count"] for src in catalog)

        jobs = queue_store.list_jobs()
        status_order = ("pending", "running", "paused", "retry_wait", "completed", "failed", "cancelled", "review_required")
        job_status_counts: dict[str, int] = {name: 0 for name in status_order}
        episode_status_counts: dict[str, int] = {}
        active_sessions: list[dict[str, Any]] = []
        total_job_episodes = 0
        completed_job_episodes = 0
        job_summaries: list[dict[str, Any]] = []
        for job in jobs:
            job_id = str(job.get("job_id"))
            status = str(job.get("status") or "unknown")
            job_status_counts[status] = job_status_counts.get(status, 0) + 1
            rows = queue_store.job_episodes(job_id)
            total_job_episodes += len(rows)
            completed = sum(1 for row in rows if row.get("status") == "completed")
            completed_job_episodes += completed
            for row in rows:
                row_status = str(row.get("status") or "unknown")
                episode_status_counts[row_status] = episode_status_counts.get(row_status, 0) + 1
            session = queue_store.active_session(job_id)
            if session is not None:
                active_sessions.append(
                    {
                        "job_id": job_id,
                        "source_id": job.get("source_id"),
                        "worker_adapter": job.get("worker_adapter"),
                        "session_id": session.get("session_id"),
                        "started_at": session.get("started_at"),
                        "deadline_at": session.get("deadline_at"),
                        "lease_expires_at": session.get("lease_expires_at"),
                        "assigned_episode_count": len(
                            [item for item in self._json_list(session.get("assigned_episode_ids_json"))]
                        ),
                        "prompt_relpath": session.get("prompt_relpath"),
                    }
                )
            job_summaries.append(
                {
                    "job_id": job_id,
                    "source_id": job.get("source_id"),
                    "status": status,
                    "worker_adapter": job.get("worker_adapter"),
                    "episode_count": len(rows),
                    "completed_count": completed,
                    "active_session": bool(session),
                    "lease_expires_at": job.get("lease_expires_at"),
                    "updated_at": job.get("updated_at"),
                    "created_at": job.get("created_at"),
                }
            )

        errors = queue_store.errors()
        proposals = queue_store.proposal_count()
        review_counts = self._review_counts_from_store(review_store)
        rights_history = review_store.rights_decisions()
        rights_latest: dict[tuple[str, str], dict[str, Any]] = {}
        for row in rights_history:
            target_type = str(row.get("target_type"))
            target_id = str(row.get("target_id"))
            dim = str(row.get("dimension"))
            rights_latest[(target_type, target_id, dim)] = row

        # Recent activity combines local console actions, queue events, and review audit entries.
        activities: list[dict[str, Any]] = []
        for action in console_store.list_actions(limit=15):
            activities.append(
                {
                    "timestamp": action.get("timestamp"),
                    "log": "console",
                    "action": action.get("action"),
                    "actor": action.get("actor"),
                    "target": action.get("target_id") or action.get("target_type") or "—",
                    "outcome": action.get("outcome"),
                    "summary": self._action_summary(action),
                }
            )
        for event in queue_store.events()[-15:]:
            activities.append(
                {
                    "timestamp": event.get("timestamp"),
                    "log": "queue",
                    "action": event.get("event_type"),
                    "actor": event.get("actor"),
                    "target": event.get("job_id") or event.get("episode_id") or "—",
                    "outcome": event.get("to_state") or "ok",
                    "summary": f"{event.get('event_type')} · {event.get('job_id')}",
                }
            )
        for audit in review_store.audit_events()[-15:]:
            activities.append(
                {
                    "timestamp": audit.get("timestamp"),
                    "log": "review",
                    "action": audit.get("action"),
                    "actor": audit.get("actor"),
                    "target": audit.get("observation_id") or audit.get("source_id") or "—",
                    "outcome": audit.get("actor_kind") or "human",
                    "summary": f"{audit.get('action')} · {audit.get('observation_id') or audit.get('source_id') or ''}".strip(" ·"),
                }
            )
        activities.sort(key=lambda item: str(item.get("timestamp") or ""), reverse=True)

        adapters = adapter_registry(workspace=config.root)
        active_adapter_info = {item["adapter_id"]: item for item in adapters}
        for session in active_sessions:
            adapter_info = active_adapter_info.get(str(session.get("worker_adapter")), {})
            session["adapter_label"] = adapter_info.get("label", session.get("worker_adapter"))
            session["health"] = adapter_info.get("health")

        source_rights = []
        for src in catalog:
            source = src["source"]
            stored_rights = source.get("rights") if isinstance(source.get("rights"), Mapping) else {}
            publication = stored_rights.get("publication") if isinstance(stored_rights.get("publication"), Mapping) else {}
            recorded = rights_latest.get(("source", src["source_id"], "publication"))
            status_value = recorded.get("status") if recorded else publication.get("status", "unknown")
            source_rights.append(
                {
                    "source_id": src["source_id"],
                    "name": src["name"],
                    "publication_status": status_value,
                    "acquisition_status": (
                        rights_latest.get(("source", src["source_id"], "acquisition"), {}).get("status")
                        if rights_latest.get(("source", src["source_id"], "acquisition"))
                        else (stored_rights.get("acquisition") or {}).get("status", "unknown")
                    ),
                }
            )

        return {
            "generated_at": _utc_now(),
            "state_root": str(config.state_dir),
            "registry_path": str(config.registry_path),
            "demo_marker": config.demo_marker(),
            "is_demo": config.is_demo_workspace,
            "sources": [
                {
                    "source_id": src["source_id"],
                    "name": src["name"],
                    "episode_count": src["episode_count"],
                }
                for src in catalog
            ],
            "source_count": len(catalog),
            "registry_episode_count": tracked_registry_episode_count,
            "queued_episode_count": total_job_episodes,
            "registry_episode_ids_queued": len(
                {
                    str(row.get("episode_id"))
                    for job in jobs
                    for row in queue_store.job_episodes(str(job.get("job_id")))
                    if str(row.get("episode_id")) in registry_episode_ids
                }
            ),
            "completed_job_episode_count": completed_job_episodes,
            "job_count": len(jobs),
            "job_status_counts": job_status_counts,
            "episode_status_counts": dict(sorted(episode_status_counts.items())),
            "jobs": job_summaries,
            "active_sessions": active_sessions,
            "active_session_count": len(active_sessions),
            "proposal_counts": proposals,
            "error_count": len(errors),
            "recent_errors": errors[-8:],
            "review": {
                "observation_count": review_counts["observation_count"],
                "review_state_counts": review_counts["review_state_counts"],
                "pending_backlog": review_counts["pending_backlog"],
                "stale_approval_count": review_counts["review_state_counts"].get("stale_approval", 0),
            },
            "rights_sources": source_rights,
            "recent_activity": activities[:20],
            "adapters": [
                {
                    "adapter_id": item["adapter_id"],
                    "label": item.get("label"),
                    "supported": item.get("supported"),
                    "primary": item.get("primary"),
                    "status": item.get("status"),
                    "health": item.get("health"),
                }
                for item in adapters
            ],
            "console_action_count": console_store.count_actions(),
            "storage": {
                "state_dir": str(config.state_dir),
                "backup_dir": str(config.backup_dir),
                "publication_dir": str(config.publication_dir),
                "console_dir": str(config.console_dir),
            },
        }

    @staticmethod
    def _json_list(value: Any) -> list[Any]:
        if isinstance(value, list):
            return value
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
            except ValueError:
                return []
            return parsed if isinstance(parsed, list) else []
        return []

    @staticmethod
    def _action_summary(action: Mapping[str, Any]) -> str:
        details = action.get("details") if isinstance(action.get("details"), Mapping) else {}
        target = action.get("target_id") or action.get("target_type") or ""
        name = action.get("action") or "action"
        extra = details.get("job_id") or details.get("backup_id") or details.get("source_id") or ""
        return " · ".join(str(item) for item in (name, target, extra) if item)

    # ------------------------------------------------------------------
    # Podcast Registry (private draft configuration)

    def registry_overview(self) -> dict[str, Any]:
        registry = self.load_registry()
        registry_errors = validate_registry(registry, base_dir=self.config.root)
        sources: list[dict[str, Any]] = []
        for src in self._source_catalog(registry):
            source = src["source"]
            source_errors = validate_source(source, base_dir=self.config.root)
            podcast = source.get("podcast") if isinstance(source.get("podcast"), Mapping) else {}
            attribution = source.get("attribution") if isinstance(source.get("attribution"), Mapping) else {}
            transcript_policy = source.get("transcript") if isinstance(source.get("transcript"), Mapping) else {}
            rights = source.get("rights") if isinstance(source.get("rights"), Mapping) else {}
            metadata_verified = sum(
                1
                for ep in src["episodes"]
                if isinstance(ep, Mapping) and ep.get("metadata_verification_status") == "verified"
            )
            accessible_transcripts = sum(
                1
                for ep in src["episodes"]
                if isinstance(ep, Mapping)
                and isinstance(ep.get("transcript"), Mapping)
                and ep["transcript"].get("availability") == "accessible"
            )
            sources.append(
                {
                    "source_id": src["source_id"],
                    "name": podcast.get("name") or src["source_id"],
                    "publisher": podcast.get("publisher"),
                    "official_website": podcast.get("official_website"),
                    "rss_feed_url": podcast.get("rss_feed_url"),
                    "language": podcast.get("language"),
                    "official_hosts": list(source.get("official_hosts") or []),
                    "episode_count": src["episode_count"],
                    "metadata_verified_count": metadata_verified,
                    "transcript_accessible_count": accessible_transcripts,
                    "attribution_display_name": attribution.get("display_name"),
                    "attribution_required_text": attribution.get("required_text"),
                    "source_link_required": attribution.get("source_link_required"),
                    "max_quotation_words": transcript_policy.get("max_quotation_words"),
                    "quotation_requires_permission": transcript_policy.get("quotation_requires_permission"),
                    "availability_policy": transcript_policy.get("availability_policy"),
                    "revision": source.get("revision"),
                    "fingerprints": dict(source.get("fingerprints") or {}),
                    "rights_statuses": {
                        dim: (rights.get(dim) or {}).get("status", "unknown")
                        if isinstance(rights.get(dim), Mapping)
                        else "unknown"
                        for dim in RIGHTS_DIMENSIONS
                    },
                    "validation_errors": source_errors,
                    "valid": not source_errors,
                    "episodes": src["episodes"],
                }
            )
        return {
            "registry": registry,
            "registry_revision": registry.get("registry_revision"),
            "registry_path": str(self.config.registry_path),
            "tracked_registry_path": str(self.config.tracked_registry_path),
            "is_private_draft": Path(self.config.registry_path).resolve() != Path(self.config.tracked_registry_path).resolve(),
            "registry_valid": not registry_errors,
            "registry_errors": registry_errors,
            "sources": sources,
        }

    def local_discovery(self, source_id: str) -> dict[str, Any]:
        overview = self.registry_overview()
        source = next((item for item in overview["sources"] if item["source_id"] == source_id), None)
        if source is None:
            raise ConsoleActionError("REGISTRY_SOURCE_UNKNOWN", "Source is not present in the private draft registry.", status_code=404)
        return {
            "source_id": source_id,
            "mode": "local_private_draft_check",
            "network_requests": 0,
            "network_discovery": "disabled_in_pri7_no_real_podcast_ingestion",
            "rss_feed_configured": bool(source.get("rss_feed_url")),
            "rss_feed_url": source.get("rss_feed_url"),
            "official_website": source.get("official_website"),
            "official_hosts": source.get("official_hosts"),
            "episode_count": source.get("episode_count"),
            "metadata_verified_count": source.get("metadata_verified_count"),
            "transcript_accessible_count": source.get("transcript_accessible_count"),
            "validation_errors": source.get("validation_errors", []),
            "episode_summary": [
                {
                    "episode_id": ep.get("episode_id"),
                    "title": ep.get("title"),
                    "metadata_verification_status": ep.get("metadata_verification_status"),
                    "transcript_availability": (ep.get("transcript") or {}).get("availability")
                    if isinstance(ep.get("transcript"), Mapping)
                    else None,
                    "episode_url": ep.get("episode_url"),
                }
                for ep in source.get("episodes", [])
            ],
            "note": (
                "PRI7 does not perform live network discovery or real podcast ingestion. This check validates the "
                "private draft source configuration and reports configured local metadata, hosts, feeds, and episodes."
            ),
        }

    def update_source_from_form(self, source_id: str, form: Mapping[str, Any], *, actor: str, role: str) -> dict[str, Any]:
        registry = self.load_registry()
        sources = registry.get("sources") if isinstance(registry.get("sources"), list) else []
        target = next((item for item in sources if isinstance(item, dict) and item.get("source_id") == source_id), None)
        if target is None:
            raise ConsoleActionError("REGISTRY_SOURCE_UNKNOWN", "Source is not present in the private draft registry.", status_code=404)
        before_podcast = json.dumps(target.get("podcast"), sort_keys=True)
        before_attr = json.dumps(target.get("attribution"), sort_keys=True)
        before_policy = json.dumps(target.get("transcript"), sort_keys=True)
        changed: list[str] = []

        podcast = dict(target.get("podcast") or {})
        for form_key, field, required in (
            ("podcast_name", "name", True),
            ("publisher", "publisher", False),
            ("official_website", "official_website", True),
            ("rss_feed_url", "rss_feed_url", False),
            ("language", "language", False),
        ):
            if form_key not in form:
                continue
            raw = str(form.get(form_key) or "").strip()
            if required and not raw:
                raise ConsoleActionError("REGISTRY_FIELD_REQUIRED", f"{form_key.replace('_', ' ').title()} is required.")
            value: Any = raw or None
            if podcast.get(field) != value:
                podcast[field] = value
                changed.append(f"podcast.{field}")
        hosts_raw = form.get("official_hosts")
        if hosts_raw is not None:
            hosts = [host.strip().lower() for host in str(hosts_raw).split(",") if host.strip()]
            deduped: list[str] = []
            for host in hosts:
                if host not in deduped:
                    deduped.append(host)
            if not deduped:
                raise ConsoleActionError("REGISTRY_FIELD_REQUIRED", "At least one official host is required.")
            if list(target.get("official_hosts") or []) != deduped:
                target["official_hosts"] = deduped
                changed.append("official_hosts")

        attribution = dict(target.get("attribution") or {})
        if "attribution_display_name" in form:
            value = str(form.get("attribution_display_name") or "").strip()
            if not value:
                raise ConsoleActionError("REGISTRY_FIELD_REQUIRED", "Attribution display name is required.")
            if attribution.get("display_name") != value:
                attribution["display_name"] = value
                changed.append("attribution.display_name")
        if "attribution_required_text" in form:
            value = str(form.get("attribution_required_text") or "").strip()
            if not value:
                raise ConsoleActionError("REGISTRY_FIELD_REQUIRED", "Attribution required text is required.")
            if attribution.get("required_text") != value:
                attribution["required_text"] = value
                changed.append("attribution.required_text")
        # Hidden input plus checkbox or explicit true/false value is parsed server-side.
        if "source_link_required" in form:
            raw = str(form.get("source_link_required") or "").strip().lower()
            value_bool = raw in {"1", "true", "yes", "on"}
            if bool(attribution.get("source_link_required")) != value_bool:
                attribution["source_link_required"] = value_bool
                changed.append("attribution.source_link_required")
        target["attribution"] = attribution

        transcript_policy = dict(target.get("transcript") or {})
        if "max_quotation_words" in form:
            raw = str(form.get("max_quotation_words") or "").strip()
            try:
                value_int = int(raw)
            except ValueError as exc:
                raise ConsoleActionError("REGISTRY_FIELD_INVALID", "Max quotation words must be an integer.") from exc
            if value_int < 0 or value_int > 500:
                raise ConsoleActionError("REGISTRY_FIELD_INVALID", "Max quotation words must be between 0 and 500.")
            if transcript_policy.get("max_quotation_words") != value_int:
                transcript_policy["max_quotation_words"] = value_int
                changed.append("transcript.max_quotation_words")
        target["transcript"] = transcript_policy
        target["podcast"] = podcast

        if not changed:
            raise ConsoleActionError("REGISTRY_NO_CHANGES", "No source configuration fields changed.")

        target["revision"] = int(target.get("revision") or 1) + 1
        fingerprints = dict(target.get("fingerprints") or {})
        fingerprints["podcast_metadata_sha256"] = podcast_metadata_fingerprint(podcast)
        raw_episodes = target.get("episodes")
        if isinstance(raw_episodes, list):
            fingerprints["episode_catalogue_sha256"] = episode_catalogue_fingerprint(raw_episodes)
        fingerprints["last_reviewed_at"] = _utc_now()[:10]
        target["fingerprints"] = fingerprints
        registry["registry_revision"] = int(registry.get("registry_revision") or 1) + 1

        errors = validate_registry(registry, base_dir=self.config.root)
        if errors:
            raise ConsoleActionError(
                "REGISTRY_VALIDATION_FAILED",
                "Source configuration did not pass registry validation; the private draft was not changed.",
                errors=errors,
            )
        self._write_registry(registry)
        self._log(
            actor=actor,
            role=role,
            action="registry_source_updated",
            target_type="source",
            target_id=source_id,
            details={
                "changed_fields": changed,
                "registry_revision": registry["registry_revision"],
                "source_revision": target["revision"],
                "validation": "passed",
            },
        )
        return {
            "source_id": source_id,
            "changed_fields": changed,
            "registry_revision": registry["registry_revision"],
            "source_revision": target["revision"],
        }

    # ------------------------------------------------------------------
    # Episodes

    def episodes_view(
        self,
        *,
        query: str = "",
        source_id: str = "",
        normalization_status: str = "",
        job_status: str = "",
        review_filter: str = "",
        inspect_episode_id: str = "",
    ) -> dict[str, Any]:
        config = self.config
        registry = self.load_registry()
        catalog = self._source_catalog(registry)
        queue_store = QueueStore(config.state_dir, root=config.root, clock=config.clock, dry_run=False)
        state = StateStore(config.state_dir)
        review_store = ReviewStore(config.state_dir, clock=config.clock)
        review_revisions = review_store.latest_revisions()
        review_decisions = review_store.latest_decisions()

        jobs = queue_store.list_jobs()
        job_rows_by_episode: dict[tuple[str, str], list[dict[str, Any]]] = {}
        job_meta = {str(job.get("job_id")): job for job in jobs}
        coverage_by_job: dict[str, dict[str, Any]] = {}
        pipeline = self.workspace().pipeline
        for job in jobs:
            job_id = str(job.get("job_id"))
            rows = queue_store.job_episodes(job_id)
            for row in rows:
                key = (str(row.get("source_id")), str(row.get("episode_id")))
                job_rows_by_episode.setdefault(key, []).append(
                    {
                        "job_id": job_id,
                        "episode_id": row.get("episode_id"),
                        "status": row.get("status"),
                        "job_status": job.get("status"),
                        "attempt_count": row.get("attempt_count"),
                        "max_attempts": row.get("max_attempts"),
                        "last_error_code": row.get("last_error_code"),
                        "last_error_message": row.get("last_error_message"),
                        "updated_at": job.get("updated_at"),
                        "created_at": job.get("created_at"),
                        "assigned_session_id": row.get("assigned_session_id"),
                    }
                )
            if rows:
                try:
                    coverage_by_job[job_id] = pipeline.coverage_for_job(job_id)
                except Exception as exc:
                    coverage_by_job[job_id] = {
                        "error": f"{type(exc).__name__}",
                        "episodes": [],
                    }

        episode_observations: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for row in review_revisions:
            observation = row.get("observation") or {}
            key = (str(row.get("source_id")), str(observation.get("episode_id")))
            state_name = self._review_state_brief(review_decisions.get(str(row.get("observation_id"))), row)
            episode_observations.setdefault(key, []).append(
                {
                    "observation_id": row.get("observation_id"),
                    "revision": row.get("revision"),
                    "review_state": state_name,
                    "observation_preview": observation.get("observation"),
                    "grounding_status": observation.get("source_grounding_status"),
                }
            )

        records: list[dict[str, Any]] = []
        for src in catalog:
            source = src["source"]
            source_id_value = src["source_id"]
            for episode in src["episodes"]:
                if not isinstance(episode, Mapping):
                    continue
                ep_id = str(episode.get("episode_id") or "")
                key = (source_id_value, ep_id)
                acquisition_cp = state.latest_checkpoint(source_id_value, "acquisition", ep_id)
                normalization_cp = state.latest_checkpoint(source_id_value, "normalization", ep_id, status="complete")
                any_normalization = normalization_cp or state.latest_checkpoint(source_id_value, "normalization", ep_id)
                job_rows = sorted(
                    job_rows_by_episode.get(key, []),
                    key=lambda item: (str(item.get("updated_at") or ""), str(item.get("job_id") or "")),
                    reverse=True,
                )
                latest_job = job_rows[0] if job_rows else None
                coverage_entries: list[dict[str, Any]] = []
                for job_row in job_rows:
                    job_coverage = coverage_by_job.get(str(job_row["job_id"])) or {}
                    matching = [
                        item
                        for item in job_coverage.get("episodes", [])
                        if str(item.get("episode_id")) == ep_id
                    ]
                    for item in matching:
                        report = item.get("coverage_report") or {}
                        coverage_entries.append(
                            {
                                "job_id": job_row["job_id"],
                                "episode_status": item.get("episode_status"),
                                "status": report.get("status"),
                                "complete": report.get("complete"),
                                "total_chunks": report.get("total_chunks"),
                                "covered_chunk_indices": report.get("covered_chunk_indices") or [],
                                "missing_chunk_indices": report.get("missing_chunk_indices") or [],
                                "accepted_checkpoint_count": item.get("accepted_checkpoint_count"),
                            }
                        )
                observations = episode_observations.get(key, [])
                obs_state_counts: dict[str, int] = {}
                for obs in observations:
                    obs_state_counts[obs["review_state"]] = obs_state_counts.get(obs["review_state"], 0) + 1
                normalization_status_value = (
                    "complete"
                    if normalization_cp is not None
                    else (str(any_normalization.get("status")) if any_normalization else "not_recorded")
                )
                acquisition_status_value = (
                    str(acquisition_cp.get("status")) if acquisition_cp else "not_recorded"
                )
                transcript = episode.get("transcript") if isinstance(episode.get("transcript"), Mapping) else {}
                speakers = episode.get("speakers") if isinstance(episode.get("speakers"), list) else []
                records.append(
                    {
                        "source_id": source_id_value,
                        "source_name": src["name"],
                        "episode_id": ep_id,
                        "title": episode.get("title"),
                        "episode_number": episode.get("episode_number"),
                        "season_number": episode.get("season_number"),
                        "publication_date": episode.get("publication_date"),
                        "episode_url": episode.get("episode_url"),
                        "media_url": episode.get("media_url"),
                        "duration_text": episode.get("duration_text"),
                        "description": episode.get("description"),
                        "metadata_verification_status": episode.get("metadata_verification_status"),
                        "source_accessibility": episode.get("source_accessibility"),
                        "transcript_availability": transcript.get("availability"),
                        "transcript_official_url": transcript.get("official_url"),
                        "transcript_locator_types": transcript.get("locator_types") or [],
                        "transcript_authorized_reference": transcript.get("authorized_source_reference"),
                        "speakers": speakers,
                        "discovery_status": "in_private_registry",
                        "acquisition_status": acquisition_status_value,
                        "acquisition_checkpoint_at": acquisition_cp.get("updated_at") if acquisition_cp else None,
                        "normalization_status": normalization_status_value,
                        "normalization_checkpoint_at": any_normalization.get("updated_at") if any_normalization else None,
                        "coverage": coverage_entries,
                        "job_rows": job_rows,
                        "latest_job_status": latest_job.get("status") if latest_job else "not_queued",
                        "latest_job_id": latest_job.get("job_id") if latest_job else None,
                        "latest_job_status_value": latest_job.get("job_status") if latest_job else None,
                        "review_state_counts": dict(sorted(obs_state_counts.items())),
                        "review_observation_count": len(observations),
                        "review_observations": observations,
                        "selectable": normalization_cp is not None
                        and not any(item.get("status") in {"pending", "running"} for item in job_rows),
                    }
                )

        search = query.strip().lower()
        filtered: list[dict[str, Any]] = []
        for record in records:
            if search and search not in str(record.get("episode_id") or "").lower() and search not in str(record.get("title") or "").lower():
                continue
            if source_id and record["source_id"] != source_id:
                continue
            if normalization_status == "complete" and record["normalization_status"] != "complete":
                continue
            if normalization_status == "incomplete" and record["normalization_status"] == "complete":
                continue
            if job_status:
                if job_status == "not_queued" and record["latest_job_status"] != "not_queued":
                    continue
                if job_status != "not_queued" and record["latest_job_status"] != job_status:
                    continue
            if review_filter:
                if review_filter == "unreviewed":
                    if record["review_observation_count"] != 0:
                        continue
                elif review_filter == "pending":
                    if not any(key in record["review_state_counts"] for key in PENDING_REVIEW_STATES):
                        continue
                elif review_filter == "approved":
                    if record["review_state_counts"].get("approved", 0) == 0:
                        continue
                elif review_filter == "none_pending":
                    if any(key in record["review_state_counts"] for key in PENDING_REVIEW_STATES):
                        continue
            filtered.append(record)

        selected = None
        inspect_key = inspect_episode_id.strip()
        if inspect_key:
            selected = next((item for item in records if item["episode_id"] == inspect_key), None)
        return {
            "registry_revision": registry.get("registry_revision"),
            "sources": [{"source_id": src["source_id"], "name": src["name"]} for src in catalog],
            "episodes": filtered,
            "all_episode_count": len(records),
            "episode_count": len(filtered),
            "filters": {
                "query": query,
                "source_id": source_id,
                "normalization_status": normalization_status,
                "job_status": job_status,
                "review_filter": review_filter,
                "inspect_episode_id": inspect_episode_id,
            },
            "inspect": selected,
            "selectable_count": sum(1 for item in filtered if item["selectable"]),
            "settings": self.settings["worker"],
            "supported_adapters": [item for item in adapter_registry(workspace=self.config.root) if item.get("supported")],
            "templates": self._template_options(),
        }

    def _template_options(self) -> list[dict[str, Any]]:
        queue = self.queue_service()
        listing = queue.list_templates()["templates"]
        grouped: dict[str, dict[str, Any]] = {}
        for row in listing:
            template_id = str(row["template_id"])
            bucket = grouped.setdefault(template_id, {"template_id": template_id, "active_version": None, "versions": []})
            bucket["versions"].append(int(row["version"]))
            if row.get("active"):
                bucket["active_version"] = int(row["version"])
        return list(grouped.values())

    def enqueue_from_form(
        self,
        *,
        source_id: str = "",
        episode_ids: Iterable[str],
        adapter: str = "",
        template_id: str = "",
        batch_size: Any = None,
        budget_minutes: Any = None,
        max_attempts: Any = None,
        priority: Any = None,
        actor: str = "operator",
        role: str = "operator",
    ) -> dict[str, Any]:
        selected = [str(item).strip() for item in episode_ids if str(item).strip()]
        if not selected:
            raise ConsoleActionError("QUEUE_EPISODE_EMPTY", "Select at least one episode to start a research batch.")
        if not source_id:
            raise ConsoleActionError("QUEUE_EPISODE_UNKNOWN", "Select episodes from one source at a time.")
        settings = self.settings["worker"]
        effective_adapter = adapter or settings["default_adapter"]
        validate_configured_adapter(effective_adapter)
        effective_template = template_id or settings["default_template_id"]
        template_options = {item["template_id"]: item for item in self._template_options()}
        if effective_template not in template_options:
            raise ConsoleActionError(
                "PROMPT_TEMPLATE_UNKNOWN",
                "Selected prompt template does not exist.",
                template_id=effective_template,
            )
        parsed_batch = _parse_optional_int(batch_size, name="Batch size", minimum=1, maximum=50) or settings["batch_size"]
        parsed_budget = _parse_optional_int(budget_minutes, name="Session budget", minimum=45, maximum=50) or settings["session_budget_minutes"]
        parsed_attempts = _parse_optional_int(max_attempts, name="Max attempts", minimum=1, maximum=10) or settings["max_attempts"]
        parsed_priority = _parse_optional_int(priority, name="Priority", minimum=-1000, maximum=1000) or 0
        queue = self.queue_service()
        result = queue.enqueue_job(
            source_id=source_id,
            episode_ids=selected,
            registry_path=self.config.registry_path,
            adapter=effective_adapter,
            template_id=effective_template,
            batch_size=parsed_batch,
            session_budget_minutes=parsed_budget,
            max_attempts=parsed_attempts,
            priority=parsed_priority,
        )
        job_id = str(result.get("job_id"))
        self._log(
            actor=actor,
            role=role,
            action="job_enqueued",
            target_type="job",
            target_id=job_id,
            details={
                "source_id": source_id,
                "episode_ids": selected,
                "adapter": effective_adapter,
                "template_id": effective_template,
                "batch_size": parsed_batch,
                "session_budget_minutes": parsed_budget,
                "max_attempts": parsed_attempts,
                "priority": parsed_priority,
            },
        )
        return result

    # ------------------------------------------------------------------
    # Job Queue

    def queue_view(self, *, job_id: str = "", status: str = "") -> dict[str, Any]:
        queue_store = self.queue_service().queue
        jobs = queue_store.list_jobs(status=status or None)
        summaries: list[dict[str, Any]] = []
        for job in jobs:
            rows = queue_store.job_episodes(str(job["job_id"]))
            counts: dict[str, int] = {}
            for row in rows:
                row_status = str(row.get("status") or "unknown")
                counts[row_status] = counts.get(row_status, 0) + 1
            session = queue_store.active_session(str(job["job_id"]))
            summaries.append(
                {
                    **job,
                    "episode_count": len(rows),
                    "episode_status_counts": dict(sorted(counts.items())),
                    "completed_count": counts.get("completed", 0),
                    "sessions_count": len(queue_store.sessions_for_job(str(job["job_id"]))),
                    "active_session_id": session.get("session_id") if session else None,
                    "error_count": len(queue_store.errors(job_id=str(job["job_id"]))),
                }
            )
        selected_job = None
        selected_id = job_id.strip()
        if selected_id:
            job = queue_store.get_job(selected_id)
            if job is None:
                raise ConsoleActionError("QUEUE_JOB_UNKNOWN", "Job does not exist in the local queue.", status_code=404, job_id=selected_id)
            rows = queue_store.job_episodes(selected_id)
            sessions = queue_store.sessions_for_job(selected_id)
            parsed_sessions = [
                {
                    **session,
                    "assigned_episode_ids": self._json_list(session.get("assigned_episode_ids_json")),
                }
                for session in sessions
            ]
            events = queue_store.events(job_id=selected_id)[-80:]
            errors = queue_store.errors(job_id=selected_id)[-40:]
            active = next((item for item in parsed_sessions if item.get("status") == "active"), None)
            retriable = [row for row in rows if row.get("status") in {"failed", "retry_wait", "review_required"}]
            selected_job = {
                "job": job,
                "episodes": rows,
                "sessions": parsed_sessions,
                "events": events,
                "errors": errors,
                "active_session": active,
                "proposal_counts": queue_store.proposal_count(selected_id),
                "allowed_actions": {
                    "pause": job.get("status") not in {"completed", "cancelled", "paused"},
                    "resume": job.get("status") == "paused",
                    "retry": job.get("status") not in {"completed", "cancelled", "paused"} and bool(retriable),
                    "cancel": job.get("status") not in {"completed", "cancelled"},
                },
            }
        expired_ids = queue_store.expired_job_ids(queue_store.now())
        return {
            "jobs": summaries,
            "job_count": len(summaries),
            "status_filter": status,
            "selected": selected_job,
            "expired_job_ids": expired_ids,
            "expired_job_count": len(expired_ids),
            "statuses": ["pending", "running", "paused", "retry_wait", "completed", "failed", "cancelled", "review_required"],
            "settings": self.settings["worker"],
            "supported_adapters": [item for item in adapter_registry(workspace=self.config.root) if item.get("supported")],
            "templates": self._template_options(),
            "sources": [
                {"source_id": src["source_id"], "name": src["name"], "episodes": src["episodes"]}
                for src in self._source_catalog()
            ],
        }

    def queue_action(
        self,
        job_id: str,
        action: str,
        *,
        actor: str,
        role: str,
        confirm: bool = False,
        reason: str = "",
        reason_code: str = "",
        message: str = "",
    ) -> dict[str, Any]:
        queue = self.queue_service()
        job = queue.queue.get_job(job_id)
        if job is None:
            raise ConsoleActionError("QUEUE_JOB_UNKNOWN", "Job does not exist in the local queue.", status_code=404, job_id=job_id)
        if action == "pause":
            result = queue.pause_job(job_id, actor=actor, reason_code=reason_code or "MANUAL_PAUSE", message=message or None)
        elif action == "resume":
            result = queue.resume_job(job_id, actor=actor)
        elif action == "retry":
            result = queue.retry_job(job_id, actor=actor)
        elif action == "cancel":
            if not confirm:
                raise ConsoleActionError(
                    "CONFIRMATION_REQUIRED",
                    "Cancelling a job requires explicit confirmation.",
                )
            result = queue.cancel_job(job_id, actor=actor, reason=reason or "Cancelled from local Research Console.")
        else:
            raise ConsoleActionError("QUEUE_ACTION_UNKNOWN", "Unknown queue action.", status_code=400, action=action)
        self._log(
            actor=actor,
            role=role,
            action=f"job_{action}",
            target_type="job",
            target_id=job_id,
            details={
                "result_status": result.get("status"),
                "job_status": (queue.queue.get_job(job_id) or {}).get("status"),
                "reason": reason or None,
                "reason_code": (result.get("pause_reason_code") or reason_code or None),
            },
        )
        updated_job = queue.queue.get_job(job_id) or {}
        self._append_worker_log(
            f"queue_{action}",
            job_id=job_id,
            adapter=str(updated_job.get("worker_adapter") or "") or None,
            actor=actor,
            role=role,
            details={"job_status": updated_job.get("status"), "reason_code": reason_code or None},
        )
        return result

    def recover_expired(self, *, actor: str, role: str) -> dict[str, Any]:
        result = self.queue_service().recover()
        self._log(
            actor=actor,
            role=role,
            action="queue_recovered",
            target_type="queue",
            target_id="expired_leases",
            details={
                "expired_job_count": result.get("expired_job_count"),
                "recovered_job_count": result.get("recovered_job_count"),
                "job_ids": [item.get("job_id") for item in result.get("jobs") or []],
                "temp_file_count": result.get("temp_file_count"),
            },
        )
        for entry in result.get("jobs") or []:
            if isinstance(entry, Mapping):
                self._append_worker_log(
                    "lease_recovered",
                    job_id=str(entry.get("job_id") or ""),
                    actor=actor,
                    role=role,
                    details={"recovered_job_count": result.get("recovered_job_count")},
                )
        return result

    # ------------------------------------------------------------------
    # Worker Manager

    def _worker_log_path(self) -> Path:
        path = safe_join(self.config.state_dir, *WORKER_SESSION_LOG_RELPATH)
        logs_dir = path.parent
        if logs_dir.is_symlink() or path.is_symlink():
            raise ConsoleActionError("WORKER_LOG_PATH_UNSAFE", "Worker session log path must not be a symlink.")
        return path

    def _append_worker_log(
        self,
        event: str,
        *,
        job_id: str,
        session_id: str | None = None,
        adapter: str | None = None,
        actor: str = "local-console",
        role: str = "system",
        details: Mapping[str, Any] | None = None,
    ) -> None:
        """Append a metadata-only worker session log line (no transcripts or secrets)."""

        try:
            path = self._worker_log_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "timestamp": _utc_now(),
                "event": redact_text(event, limit=80),
                "job_id": redact_text(job_id, limit=120),
                "session_id": redact_text(session_id, limit=120) if session_id else None,
                "adapter": redact_text(adapter, limit=80) if adapter else None,
                "actor": redact_text(actor, limit=120),
                "role": redact_text(role, limit=40),
                "details": {
                    str(key): redact_text(value, limit=200) if isinstance(value, (str, int, float, bool)) else None
                    for key, value in (details or {}).items()
                    if str(key).lower() not in {"prompt", "prompt_text", "transcript", "transcript_text", "observation"}
                },
            }
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")
        except Exception:
            # Operational logging must never block queue/worker actions.
            pass

    def _read_worker_log(self, *, limit: int = 20) -> list[dict[str, Any]]:
        try:
            path = self._worker_log_path()
        except Exception:
            return []
        if not path.is_file():
            return []
        try:
            lines = path.read_text(encoding="utf-8").splitlines()[-limit:]
        except OSError:
            return []
        rows: list[dict[str, Any]] = []
        for line in reversed(lines):
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                rows.append(item)
        return rows

    def _smoke_status_path(self) -> Path:
        path = Path(self.config.console_dir) / SMOKE_STATUS_FILENAME
        if path.is_symlink():
            raise ConsoleActionError("SMOKE_STATUS_PATH_UNSAFE", "Synthetic smoke status path must not be a symlink.")
        return path

    def synthetic_smoke_status(self) -> dict[str, Any]:
        path = self._smoke_status_path()
        stored: dict[str, Any] | None = None
        if path.is_file():
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(payload, dict):
                    stored = payload
            except (OSError, ValueError):
                stored = None
        if stored is None:
            return {
                "status": "outstanding",
                "label": "Outstanding — operator-attended Freebuff execution has not been recorded",
                "recorded_by": None,
                "recorded_at": None,
                "note": (
                    "The console does not execute or simulate a real Freebuff session. An operator must run the "
                    "documented synthetic smoke procedure manually and record the outcome here."
                ),
                "attended_execution_outstanding": True,
            }
        status = str(stored.get("status") or "outstanding")
        return {
            "status": status,
            "label": {
                "outstanding": "Outstanding — operator-attended Freebuff execution has not been recorded",
                "in_progress": "In progress — operator-attended execution started but not recorded complete",
                "completed": "Operator-attested synthetic smoke test recorded complete",
            }.get(status, status),
            "recorded_by": stored.get("recorded_by"),
            "recorded_at": stored.get("recorded_at"),
            "note": stored.get("note") or "",
            "attended_execution_outstanding": status != "completed",
        }

    def unfinished_synthetic_smoke_job_ids(self) -> list[str]:
        """Return unfinished synthetic smoke jobs recorded by the console.

        A smoke job is identified by its explicit `synthetic_smoke_prepared`
        console audit action. Completed or cancelled jobs do not block a new
        explicit smoke job.
        """

        try:
            actions = self.console_store().list_actions(limit=None, action="synthetic_smoke_prepared")
        except Exception:
            return []
        job_ids: list[str] = []
        seen: set[str] = set()
        queue = self.queue_service()
        for action in actions:
            details = action.get("details") if isinstance(action.get("details"), Mapping) else {}
            job_id = str(action.get("target_id") or details.get("job_id") or "")
            if not job_id or job_id in seen:
                continue
            seen.add(job_id)
            job = queue.queue.get_job(job_id)
            if job is None:
                continue
            if str(job.get("status") or "") not in {"completed", "cancelled"}:
                job_ids.append(job_id)
        return job_ids

    def prepare_synthetic_smoke_from_form(
        self,
        form: Mapping[str, Any],
        *,
        actor: str,
        role: str,
    ) -> dict[str, Any]:
        reject_credential_fields(form)
        if not self.config.is_demo_workspace:
            raise ConsoleActionError(
                "SMOKE_SYNTHETIC_WORKSPACE_REQUIRED",
                "Console smoke preparation is limited to the marked isolated synthetic demo workspace. Use the documented synthetic CLI procedure for other isolated state roots.",
            )
        operator_id = str(form.get("operator_id") or "").strip()
        if not operator_id:
            raise ConsoleActionError("OPERATOR_ID_REQUIRED", "Enter your operator identity before preparing the synthetic smoke workflow.")
        if str(form.get("confirm") or "").lower() not in {"yes", "on", "true", "1"}:
            raise ConsoleActionError("CONFIRMATION_REQUIRED", "Preparing a synthetic Freebuff smoke job requires explicit confirmation.")
        allow_duplicate = str(form.get("allow_unfinished_duplicate") or "").lower() in {"yes", "on", "true", "1"}
        if not allow_duplicate:
            unfinished_smoke_jobs = self.unfinished_synthetic_smoke_job_ids()
            if unfinished_smoke_jobs:
                raise ConsoleActionError(
                    "SMOKE_JOB_UNFINISHED",
                    "An unfinished synthetic smoke job already exists. Continue that job, or confirm explicitly before preparing another one.",
                    existing_job_id=unfinished_smoke_jobs[0],
                    existing_job_ids=unfinished_smoke_jobs,
                )
        source_id = "pri5-workshop"
        episode_id = "pri5-workshop:ep-inferred"
        budget = _parse_optional_int(form.get("budget_minutes"), name="Session budget", minimum=45, maximum=50) or 45
        queue = self.queue_service()
        result = queue.enqueue_job(
            source_id=source_id,
            episode_ids=[episode_id],
            registry_path=queue.registry_path,
            adapter="freebuff-interactive",
            template_id=PRI5_TEMPLATE_ID,
            batch_size=1,
            session_budget_minutes=budget,
            max_attempts=1,
        )
        job_id = str(result["job_id"])
        prompt = queue.next_prompt(job_id, budget_minutes=budget)
        self._log(
            actor=operator_id,
            role=role,
            action="synthetic_smoke_prepared",
            target_type="job",
            target_id=job_id,
            details={
                "job_id": job_id,
                "source_id": source_id,
                "episode_id": episode_id,
                "adapter": "freebuff-interactive",
                "prompt_sha256": prompt.get("prompt_sha256"),
                "session_id": prompt.get("session_id"),
            },
        )
        self._append_worker_log(
            "synthetic_smoke_prepared",
            job_id=job_id,
            session_id=str(prompt.get("session_id") or "") or None,
            adapter="freebuff-interactive",
            actor=operator_id,
            role=role,
            details={"episode_id": episode_id, "budget_minutes": budget},
        )
        return {"job_id": job_id, "session_id": prompt.get("session_id")}

    def record_smoke_outcome_from_form(
        self,
        form: Mapping[str, Any],
        *,
        actor: str,
        role: str,
    ) -> dict[str, Any]:
        reject_credential_fields(form)
        operator_id = str(form.get("operator_id") or "").strip()
        if not operator_id:
            raise ConsoleActionError("OPERATOR_ID_REQUIRED", "Enter your operator identity before recording the synthetic smoke outcome.")
        if str(form.get("confirm") or "").lower() not in {"yes", "on", "true", "1"}:
            raise ConsoleActionError("CONFIRMATION_REQUIRED", "Recording a synthetic smoke-test outcome requires explicit confirmation.")
        status = str(form.get("status") or "").strip()
        if status not in {"outstanding", "in_progress", "completed"}:
            raise ConsoleActionError("SMOKE_STATUS_INVALID", "Choose outstanding, in_progress, or completed.")
        note = str(form.get("note") or "").strip()
        if len(note) > 600:
            raise ConsoleActionError("SMOKE_NOTE_TOO_LONG", "Smoke-test note must be at most 600 characters.")
        if status == "completed" and not note:
            raise ConsoleActionError(
                "SMOKE_NOTE_REQUIRED",
                "Describe the operator-attended synthetic run before recording completion.",
            )
        payload = {
            "schema_version": "1.0",
            "status": status,
            "recorded_by": operator_id,
            "recorded_at": _utc_now(),
            "note": note,
            "synthetic_only": True,
            "console_executed_attended_session": False,
        }
        path = self._smoke_status_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(path, payload)
        self._log(
            actor=operator_id,
            role=role,
            action="synthetic_smoke_outcome_recorded",
            target_type="synthetic_smoke",
            target_id="freebuff",
            details={"status": status, "note": note[:200]},
        )
        return self.synthetic_smoke_status()

    @staticmethod
    def _classify_session(session: Mapping[str, Any], *, now: str) -> dict[str, Any]:
        status = str(session.get("status") or "unknown")
        lease = str(session.get("lease_expires_at") or "")
        stop_reason = str(session.get("stop_reason") or "")
        expired = status == "active" and bool(lease) and lease <= now
        if status == "active":
            operational_state = "expired" if expired else "active_unverified"
            label = "Expired lease — session record needs recovery" if expired else "Awaiting Freebuff results (active session record, execution unverified)"
            note = (
                "The lease expired. Treat the worker as stopped/interrupted; recover the lease before continuing."
                if expired
                else "A session record exists, but the console cannot see or confirm an external Freebuff process. Do not assume a worker is running."
            )
        elif status == "stopped":
            if stop_reason == "completed":
                operational_state = "completed"
                label = "Completed session"
                note = "The session stopped after completing assigned work or a checkpoint batch."
            elif stop_reason in AUTH_OR_USAGE_CODES or "USAGE_LIMIT" in stop_reason or "AUTH" in stop_reason:
                operational_state = "paused_limit"
                label = "Stopped by provider authentication or usage limit"
                note = "Provider limits are preserved and never bypassed. Resumable state remains in the queue for a later attended session."
            elif stop_reason in {"replaced_by_next_prompt", "interrupted", "WORKER_TRANSIENT_ERROR"} or "WORKER_" in stop_reason:
                operational_state = "interrupted"
                label = "Interrupted or replaced session"
                note = "The session ended before finishing all assigned episodes. Ingest completed proposals and resume remaining work."
            else:
                operational_state = "stopped"
                label = f"Stopped session ({stop_reason or 'reason not recorded'})"
                note = "The session is no longer active."
        else:
            operational_state = status
            label = status.replace("_", " ")
            note = ""
        return {
            "operational_state": operational_state,
            "operational_label": label,
            "operational_note": note,
            "lease_expired": expired,
            "execution_verified": False,
        }

    @staticmethod
    def _classify_job_worker_state(job: Mapping[str, Any], active_session: Mapping[str, Any] | None, *, now: str) -> dict[str, Any]:
        job_status = str(job.get("status") or "unknown")
        if active_session is not None:
            classification = ConsoleService._classify_session(active_session, now=now)
            state = classification["operational_state"]
            return {
                "state": state,
                "label": classification["operational_label"],
                "note": classification["operational_note"],
                "execution_verified": False,
            }
        mapping = {
            "completed": ("completed", "Completed", "All assigned work completed. Review determines editorial outcomes."),
            "paused": ("paused", "Paused", "The job is paused; no new prompt is generated until resumed."),
            "failed": ("failed", "Failed", "A worker failure reached a terminal state."),
            "cancelled": ("cancelled", "Cancelled", "The job was cancelled by an operator."),
            "review_required": ("review_required", "Review required", "Recovery or retry requires operator review."),
            "pending": ("pending", "Pending", "Ready for a prompt or continuation session; no worker is running."),
            "retry_wait": ("retry_wait", "Retry waiting", "Waiting for an operator retry after a worker failure; no worker is running."),
            "running": (
                "unverified",
                "Awaiting Freebuff results (no active session record, execution unverified)",
                "No active session record exists. Do not assume a worker is running; recover or start a prompt.",
            ),
        }
        state, label, note = mapping.get(job_status, (job_status, job_status.replace("_", " "), ""))
        return {"state": state, "label": label, "note": note, "execution_verified": False}

    def worker_view(
        self,
        *,
        job_id: str = "",
        session_id: str = "",
        notice: str = "",
        ingest_summary: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        queue = self.queue_service()
        queue_store = queue.queue
        jobs = queue_store.list_jobs()
        selected_id = job_id.strip()
        if not selected_id and jobs:
            preferred = next(
                (job for job in jobs if job.get("status") == "running" and queue_store.active_session(str(job["job_id"]))),
                None,
            ) or next((job for job in jobs if job.get("status") == "pending"), None) or jobs[0]
            selected_id = str(preferred.get("job_id"))
        selected_job = None
        if selected_id:
            job = queue_store.get_job(selected_id)
            if job is None:
                raise ConsoleActionError("QUEUE_JOB_UNKNOWN", "Job does not exist in the local queue.", status_code=404, job_id=selected_id)
            rows = queue_store.job_episodes(selected_id)
            sessions = queue_store.sessions_for_job(selected_id)
            now = queue_store.now()
            rows_by_id = {str(row.get("episode_id")): row for row in rows}
            parsed_sessions = []
            for session in sessions:
                assigned_ids = self._json_list(session.get("assigned_episode_ids_json"))
                classification = self._classify_session(session, now=now)
                assigned_detail = []
                for episode_id in assigned_ids:
                    row = rows_by_id.get(episode_id) or {}
                    assigned_detail.append(
                        {
                            "episode_id": episode_id,
                            "status": row.get("status") or "unknown",
                            "attempt_count": row.get("attempt_count"),
                            "max_attempts": row.get("max_attempts"),
                            "last_error_code": row.get("last_error_code"),
                        }
                    )
                parsed_sessions.append(
                    {
                        **session,
                        "assigned_episode_ids": assigned_ids,
                        "assigned_episode_detail": assigned_detail,
                        "assigned_count": len(assigned_ids),
                        "assigned_completed_count": sum(1 for item in assigned_detail if item["status"] == "completed"),
                        "assigned_remaining_count": sum(1 for item in assigned_detail if item["status"] not in {"completed", "cancelled"}),
                        "prompt_available": bool(self.read_prompt_text(session.get("prompt_relpath")) is not None),
                        **classification,
                    }
                )
            active_session = next((item for item in reversed(parsed_sessions) if item.get("status") == "active"), None)
            chosen_session = active_session
            if session_id.strip():
                chosen_session = next(
                    (item for item in reversed(parsed_sessions) if item.get("session_id") == session_id.strip()),
                    None,
                )
            prompt_text = self.read_prompt_text(chosen_session.get("prompt_relpath")) if chosen_session else None
            remaining = [
                row
                for row in rows
                if row.get("status") not in {"completed", "cancelled"}
            ]
            worker_state = self._classify_job_worker_state(job, active_session, now=now)
            expired = bool(
                active_session and str(active_session.get("lease_expires_at") or "") <= now
            )
            interrupted_sessions = [
                item
                for item in parsed_sessions
                if item.get("operational_state") in {"interrupted", "paused_limit", "expired"}
            ]
            selected_job = {
                "job": job,
                "episodes": rows,
                "remaining_episodes": remaining,
                "remaining_count": len(remaining),
                "completed_count": sum(1 for row in rows if row.get("status") == "completed"),
                "sessions": parsed_sessions[-8:],
                "session_count": len(parsed_sessions),
                "active_session": active_session,
                "selected_session": chosen_session,
                "assigned_episode_detail": (chosen_session or {}).get("assigned_episode_detail") or [],
                "prompt_text": prompt_text,
                "prompt_missing": bool(chosen_session) and prompt_text is None,
                "inbox_files": self._inbox_files(selected_id),
                "inbox_pending_json_count": sum(
                    1 for item in self._inbox_files(selected_id) if item.get("is_json")
                ),
                "proposal_counts": queue_store.proposal_count(selected_id),
                "job_events": queue_store.events(job_id=selected_id)[-20:],
                "adapter_info": adapter_capabilities(str(job.get("worker_adapter") or ""), workspace=self.config.root),
                "can_generate_prompt": job.get("status") in {"pending", "running"},
                "requires_recover": expired,
                "ingest_allowed": bool(self._inbox_files(selected_id)),
                "budget_options": list(range(45, 51)),
                "worker_state": worker_state,
                "worker_state_label": worker_state["label"],
                "worker_state_note": worker_state["note"],
                "execution_verified": False,
                "interrupted_sessions": interrupted_sessions,
                "recovery": {
                    "expired_lease": expired,
                    "interrupted_session_count": len(interrupted_sessions),
                    "remaining_count": len(remaining),
                    "completed_count": sum(1 for row in rows if row.get("status") == "completed"),
                    "can_recover": expired,
                    "continuation_available": job.get("status") in {"pending", "running"} and not expired,
                    "steps": [
                        "Ingest any completed proposal files from the inbox first.",
                        "Recover expired leases so interrupted episodes return to pending with attempt accounting.",
                        "Generate a continuation prompt for unfinished episodes only; completed episodes are never reassigned.",
                        "Start a fresh operator-attended session manually; the console never chains sessions or bypasses provider limits.",
                    ],
                },
            }
        return {
            "jobs": jobs,
            "selected_job_id": selected_id,
            "selected": selected_job,
            "notice": notice,
            "ingest_summary": dict(ingest_summary) if ingest_summary else None,
            "adapters": adapter_registry(workspace=self.config.root),
            "settings": self.settings["worker"],
            "state_root": str(self.config.state_dir),
            "session_log": self._read_worker_log(limit=20),
            "smoke": self.synthetic_smoke_status(),
            "synthetic_workspace": self.config.is_demo_workspace,
            "smoke_episode_id": "pri5-workshop:ep-inferred",
        }

    def generate_prompt(
        self,
        job_id: str,
        *,
        budget_minutes: Any = None,
        new_session: bool = False,
        confirm: bool = False,
        actor: str,
        role: str,
    ) -> dict[str, Any]:
        queue = self.queue_service()
        job = queue.queue.get_job(job_id)
        if job is None:
            raise ConsoleActionError("QUEUE_JOB_UNKNOWN", "Job does not exist in the local queue.", status_code=404, job_id=job_id)
        parsed_budget = _parse_optional_int(
            budget_minutes,
            name="Session budget",
            minimum=45,
            maximum=50,
        ) or int(job.get("session_budget_minutes") or self.settings["worker"]["session_budget_minutes"])
        active = queue.queue.active_session(job_id)
        if new_session and active is not None and not confirm:
            raise ConsoleActionError(
                "CONFIRMATION_REQUIRED",
                "Starting another session while a session is active requires explicit confirmation.",
            )
        result = queue.next_prompt(
            job_id,
            budget_minutes=parsed_budget,
            new_session=bool(new_session),
        )
        self._log(
            actor=actor,
            role=role,
            action="worker_prompt_generated",
            target_type="job",
            target_id=job_id,
            details={
                "session_id": result.get("session_id"),
                "adapter": result.get("adapter"),
                "assigned_episode_ids": result.get("assigned_episode_ids"),
                "remaining_episode_ids": result.get("remaining_episode_ids"),
                "prompt_sha256": result.get("prompt_sha256"),
                "budget_minutes": result.get("budget_minutes"),
                "new_session": bool(new_session),
                "template": result.get("template"),
            },
        )
        self._append_worker_log(
            "prompt_generated",
            job_id=job_id,
            session_id=str(result.get("session_id") or "") or None,
            adapter=str(result.get("adapter") or "") or None,
            actor=actor,
            role=role,
            details={
                "assigned_count": len(result.get("assigned_episode_ids") or []),
                "remaining_count": len(result.get("remaining_episode_ids") or []),
                "budget_minutes": result.get("budget_minutes"),
                "new_session": bool(new_session),
            },
        )
        return result

    def ingest_job(self, job_id: str, *, actor: str, role: str) -> dict[str, Any]:
        queue = self.queue_service()
        job = queue.queue.get_job(job_id)
        if job is None:
            raise ConsoleActionError("QUEUE_JOB_UNKNOWN", "Job does not exist in the local queue.", status_code=404, job_id=job_id)
        result = queue.ingest_proposals(job_id, actor=actor)
        self._log(
            actor=actor,
            role=role,
            action="worker_proposals_ingested",
            target_type="job",
            target_id=job_id,
            details={
                "files_seen": result.get("files_seen"),
                "accepted_count": result.get("accepted_count"),
                "duplicate_count": result.get("duplicate_count"),
                "quarantined_count": result.get("quarantined_count"),
                "rejected_count": result.get("rejected_count"),
                "job_status": result.get("job_status"),
                "error_codes": [
                    item.get("code")
                    for item in (result.get("errors") or [])
                    if isinstance(item, Mapping)
                ][:20],
            },
        )
        self._append_worker_log(
            "proposals_ingested",
            job_id=job_id,
            adapter=str(job.get("worker_adapter") or "") or None,
            actor=actor,
            role=role,
            details={
                "accepted_count": result.get("accepted_count"),
                "duplicate_count": result.get("duplicate_count"),
                "quarantined_count": result.get("quarantined_count"),
                "rejected_count": result.get("rejected_count"),
                "job_status": result.get("job_status"),
            },
        )
        return result

    # ------------------------------------------------------------------
    # Editorial Review

    def review_view(
        self,
        *,
        source_id: str = "",
        episode_id: str = "",
        review_state: str = "",
        pending_only: bool = False,
        observation_id: str = "",
        compare_from: int | None = None,
        compare_to: int | None = None,
        decision: str = "",
        notice: str = "",
        error_detail: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        backend = self.backend()
        sync_result = backend.sync_observations()
        filters: dict[str, Any] = {"sync": False}
        if source_id:
            filters["source_id"] = source_id
        if episode_id:
            filters["episode_id"] = episode_id
        if review_state:
            filters["review_state"] = review_state
        if pending_only:
            filters["pending_only"] = True
        listing = backend.review_queue(**filters)
        inspection = None
        compare = None
        selected_id = observation_id.strip()
        if selected_id:
            inspection = backend.inspect_observation(selected_id)
            revisions = inspection.get("revisions") or []
            if len(revisions) >= 2:
                from_rev = compare_from if compare_from is not None else int(revisions[-2]["revision"])
                to_rev = compare_to if compare_to is not None else int(revisions[-1]["revision"])
                try:
                    compare = backend.compare_revisions(selected_id, from_rev, to_rev)
                except Exception:
                    compare = None
            observation = inspection.get("observation") or {}
            source = backend.workspace.source_record(str(observation.get("source_id"))) if observation else None
            episode = backend.workspace.episode_record(str(observation.get("source_id")), str(observation.get("episode_id"))) if observation else None
            validation_errors = validate_observation(
                observation,
                source=source or {},
                episode=episode or {},
                path="observation",
                base_dir=self.config.root,
            ) if observation and source and episode else []
            inspection = {
                **inspection,
                "validation_errors": validation_errors,
                "provenance": {
                    "source_id": observation.get("source_id"),
                    "episode_id": observation.get("episode_id"),
                    "official_source_url": observation.get("official_source_url"),
                    "source_registry_revision": (observation.get("provenance") or {}).get("source_registry_revision")
                    if isinstance(observation.get("provenance"), Mapping)
                    else None,
                    "proposal_sha256": (observation.get("provenance") or {}).get("proposal_sha256")
                    if isinstance(observation.get("provenance"), Mapping)
                    else None,
                    "transcript_sha256": (observation.get("provenance") or {}).get("transcript_sha256")
                    if isinstance(observation.get("provenance"), Mapping)
                    else None,
                    "checkpoint_revision": (observation.get("provenance") or {}).get("checkpoint_revision")
                    if isinstance(observation.get("provenance"), Mapping)
                    else None,
                },
                "locators": (
                    ((observation.get("speaker_argument") or {}).get("source_locators") or [])
                    if isinstance(observation.get("speaker_argument"), Mapping)
                    else []
                ),
                "advanced_json": {
                    field_name: _json_pretty(observation.get(field)) if observation.get(field) is not None else ""
                    for field_name, field in EDITOR_ADVANCED_JSON_FIELDS.items()
                },
                "json_snapshot": _json_pretty(observation),
            }
        source_catalog = self._source_catalog()
        sources = [
            {"source_id": src["source_id"], "name": src["name"]}
            for src in source_catalog
        ]
        source_names = {item["source_id"]: item["name"] for item in sources}
        for item in listing.get("items", []) or []:
            observation = item.get("observation") if isinstance(item.get("observation"), Mapping) else {}
            speaker_argument = observation.get("speaker_argument") if isinstance(observation.get("speaker_argument"), Mapping) else {}
            item["source_name"] = source_names.get(str(item.get("source_id") or ""), item.get("source_id"))
            item["locators"] = list(speaker_argument.get("source_locators") or [])
            item["locator_count"] = len(item["locators"])
            item["competing_interpretations"] = list(observation.get("competing_interpretations") or [])
            item["interpretive_qualifications"] = list(observation.get("interpretive_qualifications") or [])
        return {
            "listing": listing,
            "episode_title": next(
                (item.get("episode_title") for item in listing.get("items", []) if item.get("observation_id") == selected_id),
                None,
            ),
            "filters": {
                "source_id": source_id,
                "episode_id": episode_id,
                "review_state": review_state,
                "pending_only": pending_only,
            },
            "sources": sources,
            "inspection": inspection,
            "compare": compare,
            "decision_options": list(REVIEW_DECISIONS),
            "grounding_options": list(GROUNDING_DISPOSITIONS),
            "duplicate_options": list(DUPLICATE_DISPOSITIONS),
            "conflict_options": list(CONFLICT_DISPOSITIONS),
            "preselected_decision": decision if decision in REVIEW_DECISIONS else "",
            "review_states": ["pending", "changes_requested", "stale_approval", "approved", "rejected", "withheld"],
            "notice": notice,
            "error_detail": dict(error_detail) if error_detail else None,
            "sync_result": sync_result,
        }

    def edit_observation_from_form(
        self,
        observation_id: str,
        form: Mapping[str, Any],
        *,
        actor: str,
        role: str,
    ) -> dict[str, Any]:
        reviewer_id = str(form.get("reviewer_id") or "").strip()
        reason = str(form.get("reason") or "").strip()
        if not reviewer_id:
            raise ConsoleActionError("REVIEWER_ID_REQUIRED", "Enter your human reviewer identity before editing.")
        if not reason:
            raise ConsoleActionError("EDIT_REASON_REQUIRED", "An edit reason is required for every observation edit.")
        backend = self.backend()
        inspection = backend.inspect_observation(observation_id)
        current = inspection.get("observation") or {}
        changes: dict[str, Any] = {}
        submitted_fields: list[str] = []
        for field in EDITOR_TEXT_FIELDS:
            form_key = field
            if form_key not in form:
                continue
            submitted_fields.append(field)
            raw = str(form.get(form_key) or "")
            if field == "observation":
                value: Any = raw.strip()
            elif field == "evidence_boundary_note":
                value = raw.strip() or None
            else:
                value = raw.strip()
            if value != current.get(field):
                changes[field] = value
        for field in EDITOR_LIST_FIELDS:
            if field not in form:
                continue
            submitted_fields.append(field)
            value = _parse_json_list(form.get(field))
            if value != list(current.get(field) or []):
                changes[field] = value
        for form_key, field in EDITOR_ADVANCED_JSON_FIELDS.items():
            if form_key not in form:
                continue
            submitted_fields.append(form_key)
            raw = str(form.get(form_key) or "").strip()
            current_text = _json_pretty(current.get(field)) if current.get(field) is not None else ""
            if not raw:
                if current.get(field) is not None:
                    changes[field] = None
                continue
            if raw == current_text.strip():
                continue
            try:
                parsed = json.loads(raw)
            except ValueError as exc:
                raise ConsoleActionError(
                    "EDIT_JSON_INVALID",
                    f"{field} must be valid JSON before the observation can be saved.",
                    field=field,
                ) from exc
            if parsed != current.get(field):
                changes[field] = parsed
        if not changes:
            raise ConsoleActionError("EDIT_NO_CHANGES", "No observation fields changed.")
        result = backend.edit_observation(
            observation_id,
            changes,
            reviewer_id=reviewer_id,
            reason=reason,
        )
        self._log(
            actor=reviewer_id,
            role=role,
            action="observation_edited",
            target_type="observation",
            target_id=observation_id,
            details={
                "changed_fields": result.get("changed_fields"),
                "revision": result.get("revision"),
                "approval_invalidated": result.get("approval_invalidated"),
                "reason": reason,
            },
        )
        return result

    def review_decision_from_form(
        self,
        observation_id: str,
        form: Mapping[str, Any],
        *,
        actor: str,
        role: str,
    ) -> dict[str, Any]:
        reviewer_id = str(form.get("reviewer_id") or "").strip()
        if not reviewer_id:
            raise ConsoleActionError("REVIEWER_ID_REQUIRED", "Enter your human reviewer identity before recording an editorial decision.")
        if str(form.get("confirm") or "").lower() not in {"yes", "on", "true", "1"}:
            raise ConsoleActionError("CONFIRMATION_REQUIRED", "Editorial decisions require explicit confirmation.")
        decision = str(form.get("decision") or "").strip()
        if not decision:
            raise ConsoleActionError("REVIEW_DECISION_INVALID", "Select an editorial decision.")
        grounding = str(form.get("grounding_disposition") or "").strip() or None
        duplicate = str(form.get("duplicate_disposition") or "").strip() or None
        conflict = str(form.get("conflict_disposition") or "").strip() or None
        notes = str(form.get("notes") or "").strip()
        review_label = str(form.get("review_label") or "").strip() or None
        backend = self.backend()
        if decision == "approved":
            inspection = backend.inspect_observation(observation_id)
            grounding_status = str(
                (inspection.get("grounding") or {}).get("automated_grounding_status")
                or "unverified"
            )
            if grounding_status not in {"confirmed", "not_applicable"}:
                if grounding is None:
                    raise ConsoleActionError(
                        "REVIEW_GROUNDING_DISPOSITION_REQUIRED",
                        "Record an explicit grounding disposition before approving an observation whose automated grounding is not confirmed.",
                    )
                if grounding not in ALLOWED_GROUNDING_FOR_APPROVAL:
                    raise ConsoleActionError(
                        "REVIEW_GROUNDING_DISPOSITION_BLOCKING",
                        "The selected grounding disposition does not permit approval.",
                    )
            signals = inspection.get("duplicate_signals") or {}
            if signals.get("duplicate_signal"):
                if duplicate is None:
                    raise ConsoleActionError(
                        "REVIEW_DUPLICATE_DISPOSITION_REQUIRED",
                        "Record an explicit duplicate disposition before approving a duplicate candidate.",
                    )
                if duplicate not in ALLOWED_DUPLICATE_FOR_APPROVAL:
                    raise ConsoleActionError(
                        "REVIEW_DUPLICATE_UNRESOLVED",
                        "The selected duplicate disposition does not permit approval.",
                    )
            if signals.get("conflict_signal"):
                if conflict is None:
                    raise ConsoleActionError(
                        "REVIEW_CONFLICT_DISPOSITION_REQUIRED",
                        "Record an explicit conflict disposition before approving a conflicting interpretation.",
                    )
                if conflict not in ALLOWED_CONFLICT_FOR_APPROVAL:
                    raise ConsoleActionError(
                        "REVIEW_CONFLICT_UNRESOLVED",
                        "The selected conflict disposition does not permit approval.",
                    )
        result = backend.record_decision(
            observation_id,
            decision,
            reviewer_id=reviewer_id,
            notes=notes,
            grounding_disposition=grounding,
            duplicate_disposition=duplicate,
            conflict_disposition=conflict,
            review_label=review_label,
        )
        self._log(
            actor=reviewer_id,
            role=role,
            action="review_decision_recorded",
            target_type="observation",
            target_id=observation_id,
            details={
                "decision": decision,
                "decision_id": result.get("decision_id"),
                "review_state": result.get("review_state"),
                "grounding_disposition": grounding,
                "duplicate_disposition": duplicate,
                "conflict_disposition": conflict,
                "notes_present": bool(notes),
            },
        )
        return result

    def batch_review_from_form(self, form: Mapping[str, Any], *, actor: str, role: str) -> dict[str, Any]:
        reviewer_id = str(form.get("reviewer_id") or "").strip()
        if not reviewer_id:
            raise ConsoleActionError("REVIEWER_ID_REQUIRED", "Enter your human reviewer identity before batch review.")
        if str(form.get("confirm") or "").lower() not in {"yes", "on", "true", "1"}:
            raise ConsoleActionError("CONFIRMATION_REQUIRED", "Batch approval requires explicit confirmation.")
        raw_ids = form.get("observation_ids")
        if isinstance(raw_ids, (list, tuple)):
            observation_ids = [str(item).strip() for item in raw_ids if str(item).strip()]
        else:
            observation_ids = [str(raw_ids).strip()] if raw_ids else []
        if not observation_ids:
            raise ConsoleActionError("REVIEW_BATCH_EMPTY", "Select at least one observation for batch approval.")
        grounding = str(form.get("grounding_disposition") or "").strip() or None
        notes = str(form.get("notes") or "").strip()
        backend = self.backend()
        result = backend.batch_approve(
            observation_ids,
            reviewer_id=reviewer_id,
            notes=notes,
            grounding_disposition=grounding,
        )
        self._log(
            actor=reviewer_id,
            role=role,
            action="review_batch_approved",
            target_type="observation_batch",
            target_id=",".join(observation_ids)[:250],
            details={
                "selected_count": result.get("selected_count"),
                "approved_count": result.get("approved_count"),
                "blocked_count": result.get("blocked_count"),
                "grounding_disposition": grounding,
                "blocked_ids": result.get("blocked_observation_ids"),
            },
        )
        return result

    # ------------------------------------------------------------------
    # Research Quality

    def quality_view(self, *, source_id: str = "") -> dict[str, Any]:
        backend = self.backend()
        report = backend.quality_report(source_id=source_id or None)
        duplicates = backend.review.duplicates_report()
        listing = backend.review.review_queue(source_id=source_id or None, sync=False)
        workspace = backend.workspace
        invalid_references: list[dict[str, Any]] = []
        grounding_issues: list[dict[str, Any]] = []
        missing_provenance: list[dict[str, Any]] = []
        for item in listing.get("items", []):
            observation = item.get("observation") or {}
            observation_id = str(item.get("observation_id"))
            grounding_status = str(item.get("automated_grounding_status") or "unverified")
            flags = list(item.get("grounding_flags") or [])
            if grounding_status not in {"confirmed", "not_applicable"} or flags:
                grounding_issues.append(
                    {
                        "observation_id": observation_id,
                        "source_id": item.get("source_id"),
                        "episode_id": item.get("episode_id"),
                        "automated_grounding_status": grounding_status,
                        "flags": flags,
                        "review_state": item.get("review_state"),
                    }
                )
            source = workspace.source_record(str(item.get("source_id")))
            episode = workspace.episode_record(str(item.get("source_id")), str(item.get("episode_id")))
            if source and episode:
                errors = validate_observation(
                    observation,
                    source=source,
                    episode=episode,
                    path="observation",
                    base_dir=self.config.root,
                )
                if errors:
                    invalid_references.append(
                        {
                            "observation_id": observation_id,
                            "source_id": item.get("source_id"),
                            "episode_id": item.get("episode_id"),
                            "errors": errors,
                        }
                    )
            locators = (
                (observation.get("speaker_argument") or {}).get("source_locators")
                if isinstance(observation.get("speaker_argument"), Mapping)
                else []
            ) or []
            provenance = observation.get("provenance") if isinstance(observation.get("provenance"), Mapping) else {}
            reasons: list[str] = []
            if not locators and observation.get("anchor_status") not in {"general_research", "withheld_no_supported_passage"}:
                reasons.append("missing_source_locator")
            if not observation.get("official_source_url"):
                reasons.append("missing_official_source_url")
            if not provenance.get("proposal_sha256"):
                reasons.append("missing_proposal_fingerprint")
            if not provenance.get("transcript_sha256"):
                reasons.append("missing_transcript_fingerprint")
            if observation_id in set(report.get("unconfirmed_speaker_observation_ids") or []):
                reasons.append("unconfirmed_speaker")
            if observation_id in set(report.get("missing_ai_disclosure_observation_ids") or []):
                reasons.append("missing_ai_disclosure")
            if observation_id in set(report.get("unanchored_observation_ids") or []):
                reasons.append("unanchored_or_general_research")
            if reasons:
                missing_provenance.append(
                    {
                        "observation_id": observation_id,
                        "source_id": item.get("source_id"),
                        "episode_id": item.get("episode_id"),
                        "reasons": sorted(set(reasons)),
                        "locator_count": len(locators),
                        "review_state": item.get("review_state"),
                    }
                )

        coverage_rows: list[dict[str, Any]] = []
        coverage_error = None
        queue_store = self.queue_service().queue
        try:
            pipeline = self.workspace().pipeline
            for job in queue_store.list_jobs():
                job_id = str(job.get("job_id"))
                if not queue_store.job_episodes(job_id):
                    continue
                coverage = pipeline.coverage_for_job(job_id)
                for entry in coverage.get("episodes") or []:
                    report_inner = entry.get("coverage_report") or {}
                    coverage_rows.append(
                        {
                            "job_id": job_id,
                            "job_status": job.get("status"),
                            "episode_id": entry.get("episode_id"),
                            "episode_status": entry.get("episode_status"),
                            "coverage_status": report_inner.get("status"),
                            "complete": bool(report_inner.get("complete")),
                            "total_chunks": report_inner.get("total_chunks"),
                            "covered_chunk_indices": report_inner.get("covered_chunk_indices") or [],
                            "missing_chunk_indices": report_inner.get("missing_chunk_indices") or [],
                            "completion_claim_conflict": bool(entry.get("completion_claim_conflict")),
                            "accepted_checkpoint_count": entry.get("accepted_checkpoint_count"),
                        }
                    )
        except Exception as exc:
            coverage_error = f"{type(exc).__name__}: {str(exc)[:160]}"

        threshold = float(duplicates.get("near_duplicate_threshold") or 0.72)
        duplicate_candidates = []
        for group in duplicates.get("groups") or []:
            pairs = group.get("pair_relationships") or []
            has_duplicate_pair = any(
                bool(pair.get("exact"))
                or bool(pair.get("same_observation_id"))
                or float(pair.get("similarity") or 0) >= threshold
                for pair in pairs
            )
            if has_duplicate_pair:
                duplicate_candidates.append(group)
        conflict_candidates = list(duplicates.get("conflicting_interpretation_overlaps") or [])
        return {
            "report": report,
            "duplicates": duplicates,
            "duplicate_candidates": duplicate_candidates,
            "duplicate_candidate_group_count": len(duplicate_candidates),
            "conflict_candidates": conflict_candidates,
            "conflict_group_count": len(conflict_candidates),
            "grounding_issues": grounding_issues,
            "invalid_references": invalid_references,
            "missing_provenance": missing_provenance,
            "coverage": coverage_rows,
            "coverage_error": coverage_error,
            "incomplete_coverage": [
                row for row in coverage_rows if not row["complete"] and row["episode_status"] not in {"cancelled"}
            ],
            "sources": [
                {"source_id": src["source_id"], "name": src["name"]}
                for src in self._source_catalog()
            ],
            "source_filter": source_id,
            "observation_count": listing.get("count"),
            "disclaimer": "Automated quality signals are review aids only. They do not establish truth, scholarly accuracy, or publication eligibility.",
        }

    # ------------------------------------------------------------------
    # Rights Management

    def rights_view(
        self,
        *,
        source_id: str = "",
        episode_id: str = "",
        notice: str = "",
        error_detail: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        registry = self.load_registry()
        catalog = self._source_catalog(registry)
        sources = [{"source_id": src["source_id"], "name": src["name"], "episode_count": src["episode_count"]} for src in catalog]
        selected_source_id = source_id.strip() or (sources[0]["source_id"] if sources else "")
        if selected_source_id and not any(item["source_id"] == selected_source_id for item in sources):
            raise ConsoleActionError("RIGHTS_SCOPE_TARGET_UNKNOWN", "Unknown source for rights management.", status_code=404)
        backend = self.backend()
        summary = backend.rights_summary(selected_source_id, episode_id=episode_id or None) if selected_source_id else None
        episodes = []
        if selected_source_id:
            episodes = [
                {"episode_id": ep.get("episode_id"), "title": ep.get("title")}
                for ep in self.workspace().episodes_for_source(selected_source_id)
            ]
        history = []
        if selected_source_id:
            store = ReviewStore(self.config.state_dir, clock=self.config.clock)
            history = store.rights_decisions(source_id=selected_source_id)
            if episode_id:
                history = [
                    item
                    for item in history
                    if item.get("target_type") == "source"
                    or item.get("episode_id") == episode_id
                    or item.get("target_id") == episode_id
                ]
            history = list(reversed(history))
        return {
            "sources": sources,
            "episodes": episodes,
            "selected_source_id": selected_source_id,
            "selected_episode_id": episode_id,
            "summary": summary,
            "history": history,
            "dimensions": list(RIGHTS_DIMENSIONS),
            "statuses": sorted(RIGHTS_STATUSES),
            "notice": notice,
            "error_detail": dict(error_detail) if error_detail else None,
        }

    def record_rights_from_form(
        self,
        source_id: str,
        *,
        episode_id: str = "",
        form: Mapping[str, Any],
        actor: str,
        role: str,
    ) -> dict[str, Any]:
        reject_credential_fields(form)
        reviewer_id = str(form.get("reviewer_id") or "").strip()
        if not reviewer_id:
            raise ConsoleActionError("REVIEWER_ID_REQUIRED", "Enter your human reviewer identity before recording a rights decision.")
        if str(form.get("confirm") or "").lower() not in {"yes", "on", "true", "1"}:
            raise ConsoleActionError("CONFIRMATION_REQUIRED", "Rights decisions require explicit confirmation.")
        dimension = str(form.get("dimension") or "").strip()
        status = str(form.get("status") or "").strip()
        scope = str(form.get("scope") or "").strip()
        if not dimension or not status:
            raise ConsoleActionError("RIGHTS_DECISION_INVALID", "Rights dimension and status are required.")
        if not scope:
            raise ConsoleActionError("RIGHTS_SCOPE_REQUIRED", "Rights scope text is required.")
        evidence_ref = str(form.get("evidence_ref") or "").strip() or None
        decided_at = str(form.get("decided_at") or "").strip() or None
        notes = str(form.get("notes") or "").strip()
        attribution_requirements = str(form.get("attribution_requirements") or "").strip() or None
        target_episode = episode_id.strip() or None
        kwargs: dict[str, Any] = {}
        if target_episode:
            kwargs = {"target_type": "episode", "target_id": target_episode, "episode_id": target_episode}
        backend = self.backend()
        result = backend.record_rights_decision(
            dimension=dimension,
            status=status,
            scope=scope,
            reviewer_id=reviewer_id,
            source_id=source_id,
            evidence_ref=evidence_ref,
            decided_at=decided_at,
            notes=notes,
            attribution_requirements=attribution_requirements,
            **kwargs,
        )
        self._log(
            actor=reviewer_id,
            role=role,
            action="rights_decision_recorded",
            target_type="episode" if target_episode else "source",
            target_id=target_episode or source_id,
            details={
                "source_id": source_id,
                "episode_id": target_episode,
                "dimension": dimension,
                "status": status,
                "scope": scope,
                "evidence_ref": evidence_ref,
                "decided_at": decided_at,
            },
        )
        return result

    def revoke_rights_from_form(
        self,
        source_id: str,
        *,
        episode_id: str = "",
        form: Mapping[str, Any],
        actor: str,
        role: str,
    ) -> dict[str, Any]:
        reviewer_id = str(form.get("reviewer_id") or "").strip()
        if not reviewer_id:
            raise ConsoleActionError("REVIEWER_ID_REQUIRED", "Enter your human reviewer identity before revoking a rights decision.")
        if str(form.get("confirm") or "").lower() not in {"yes", "on", "true", "1"}:
            raise ConsoleActionError("CONFIRMATION_REQUIRED", "Rights revocation requires explicit confirmation.")
        dimension = str(form.get("dimension") or "").strip()
        reason = str(form.get("revocation_reason") or "").strip()
        evidence_ref = str(form.get("revocation_evidence_ref") or "").strip()
        decided_at = str(form.get("revocation_decided_at") or "").strip() or None
        if not dimension:
            raise ConsoleActionError("RIGHTS_DIMENSION_INVALID", "Select the rights dimension to revoke.")
        if not reason:
            raise ConsoleActionError("RIGHTS_REVOCATION_REASON_REQUIRED", "A revocation reason is required.")
        if not evidence_ref:
            raise ConsoleActionError("RIGHTS_REVOCATION_EVIDENCE_REQUIRED", "A revocation requires an evidence reference.")
        target_episode = episode_id.strip() or None
        kwargs: dict[str, Any] = {}
        if target_episode:
            kwargs = {"target_type": "episode", "target_id": target_episode, "episode_id": target_episode}
        backend = self.backend()
        result = backend.revoke_rights_decision(
            dimension=dimension,
            reviewer_id=reviewer_id,
            reason=reason,
            source_id=source_id,
            evidence_ref=evidence_ref,
            decided_at=decided_at,
            **kwargs,
        )
        self._log(
            actor=reviewer_id,
            role=role,
            action="rights_decision_revoked",
            target_type="episode" if target_episode else "source",
            target_id=target_episode or source_id,
            details={
                "source_id": source_id,
                "episode_id": target_episode,
                "dimension": dimension,
                "reason": reason,
                "evidence_ref": evidence_ref,
                "new_status": result.get("status"),
            },
        )
        return result

    # ------------------------------------------------------------------
    # Publication

    def _default_output_dir(self, source_id: str) -> str:
        return str((Path(self.config.publication_dir) / source_id).resolve())

    def _safe_output_dir(self, raw_output_dir: str, source_id: str) -> Path:
        text = str(raw_output_dir or "").strip()
        if not text:
            raise ConsoleActionError("PUBLICATION_OUTPUT_REQUIRED", "Publication output directory is required.")
        import os as _os

        state_root = self.config.state_dir.resolve()
        raw_path = Path(text).expanduser()
        if not raw_path.is_absolute():
            raw_path = state_root / raw_path
        candidate = Path(_os.path.abspath(raw_path))
        if not candidate.is_relative_to(state_root):
            raise ConsoleActionError(
                "PUBLICATION_OUTPUT_UNSAFE",
                "Publication output must stay under the isolated private console state directory.",
            )
        current = state_root
        for part in candidate.relative_to(state_root).parts:
            current = current / part
            if current.is_symlink():
                raise ConsoleActionError("PUBLICATION_OUTPUT_UNSAFE", "Publication output must not traverse symlinks.")
        if candidate == self.config.root.resolve():
            raise ConsoleActionError("PUBLICATION_OUTPUT_UNSAFE", "Publication output cannot be the repository root.")
        if any(part in SOURCE_PROTECTED_OUTPUT_NAMES for part in candidate.relative_to(state_root).parts):
            raise ConsoleActionError("PUBLICATION_OUTPUT_UNSAFE", "Publication output cannot target protected runtime, CKL, docs, tests, or tool directories.")
        return candidate

    def publication_view(
        self,
        *,
        source_id: str = "",
        channel: str = "",
        output_dir: str = "",
        notice: str = "",
        verify: bool = False,
    ) -> dict[str, Any]:
        registry = self.load_registry()
        catalog = self._source_catalog(registry)
        sources = [
            {
                "source_id": src["source_id"],
                "name": src["name"],
                "allowed_channels": list((src["source"].get("publication") or {}).get("allowed_channels") or []),
            }
            for src in catalog
        ]
        selected_source_id = source_id.strip() or (sources[0]["source_id"] if sources else "")
        if selected_source_id and not any(item["source_id"] == selected_source_id for item in sources):
            raise ConsoleActionError("OBSERVATION_SOURCE_UNKNOWN", "Unknown source for publication.", status_code=404)
        source_info = next((item for item in sources if item["source_id"] == selected_source_id), None)
        allowed_channels = list(source_info["allowed_channels"]) if source_info else []
        chosen_channel = channel.strip() or (
            next((item for item in allowed_channels if item != "draft_only"), allowed_channels[0] if allowed_channels else "community_beta")
        )
        backend = self.backend()
        preview = backend.preview_publication(selected_source_id, channel=chosen_channel) if selected_source_id else None
        observations: list[dict[str, Any]] = []
        if selected_source_id:
            listing = backend.review_queue(source_id=selected_source_id, sync=True)
            for item in listing.get("items") or []:
                obs_id = str(item.get("observation_id"))
                try:
                    eligibility = backend.check_eligibility(obs_id, channel=chosen_channel)
                except Exception as exc:
                    eligibility = {"eligible": False, "reason_codes": [type(exc).__name__], "checks": []}
                observations.append(
                    {
                        "observation_id": obs_id,
                        "episode_id": item.get("episode_id"),
                        "revision": item.get("revision"),
                        "review_state": item.get("review_state"),
                        "automated_grounding_status": item.get("automated_grounding_status"),
                        "observation_preview": item.get("observation_preview"),
                        "eligible": bool(eligibility.get("eligible")),
                        "reason_codes": list(eligibility.get("reason_codes") or []),
                        "checks": eligibility.get("checks") or [],
                    }
                )
        effective_output_dir = output_dir.strip() or self._default_output_dir(selected_source_id) if selected_source_id else ""
        resolved_output = None
        output_files: dict[str, Any] = {}
        verification = None
        artifact_preview = None
        if selected_source_id and effective_output_dir:
            try:
                resolved_output = self._safe_output_dir(effective_output_dir, selected_source_id)
            except ConsoleActionError:
                resolved_output = None
            if resolved_output is not None:
                artifact_path = resolved_output / f"{selected_source_id}.public.json"
                manifest_path = resolved_output / f"{selected_source_id}.manifest.json"
                output_files = {
                    "directory": str(resolved_output),
                    "exists": resolved_output.is_dir(),
                    "artifact_exists": artifact_path.is_file(),
                    "manifest_exists": manifest_path.is_file(),
                    "artifact_bytes": artifact_path.stat().st_size if artifact_path.is_file() else None,
                    "manifest_bytes": manifest_path.stat().st_size if manifest_path.is_file() else None,
                    "artifact_preview": None,
                    "manifest_preview": None,
                }
                if artifact_path.is_file():
                    try:
                        artifact_preview = json.loads(artifact_path.read_text(encoding="utf-8"))
                        output_files["artifact_preview"] = _json_pretty(artifact_preview)
                    except (OSError, ValueError):
                        output_files["artifact_preview"] = "Artifact file is not valid JSON."
                if manifest_path.is_file():
                    try:
                        output_files["manifest_preview"] = _json_pretty(json.loads(manifest_path.read_text(encoding="utf-8")))
                    except (OSError, ValueError):
                        output_files["manifest_preview"] = "Manifest file is not valid JSON."
                if verify or output_dir.strip():
                    try:
                        verification = backend.verify_publication(
                            selected_source_id,
                            output_dir=str(resolved_output),
                            channel=chosen_channel,
                        )
                    except Exception as exc:
                        verification = {
                            "verified": False,
                            "errors": [{"code": "PUBLICATION_VERIFY_ERROR", "message": str(exc)[:300]}],
                            "reason_codes": ["PUBLICATION_VERIFY_ERROR"],
                        }
        store = ReviewStore(self.config.state_dir, clock=self.config.clock)
        events = list(reversed(store.publication_events(source_id=selected_source_id))) if selected_source_id else []
        return {
            "sources": sources,
            "selected_source_id": selected_source_id,
            "selected_channel": chosen_channel,
            "channels": allowed_channels,
            "preview": preview,
            "preview_json": _json_pretty(preview) if preview else "",
            "observations": observations,
            "eligible_count": sum(1 for item in observations if item["eligible"]),
            "blocked_count": sum(1 for item in observations if not item["eligible"]),
            "default_output_dir": self._default_output_dir(selected_source_id) if selected_source_id else "",
            "output_dir": effective_output_dir,
            "resolved_output_dir": str(resolved_output) if resolved_output else None,
            "output_files": output_files,
            "verification": verification,
            "publication_events": events,
            "notice": notice,
            "demo_marker": self.config.demo_marker(),
        }

    def generate_publication_from_form(
        self,
        source_id: str,
        form: Mapping[str, Any],
        *,
        actor: str,
        role: str,
    ) -> dict[str, Any]:
        reject_credential_fields(form)
        reviewer_id = str(form.get("reviewer_id") or "").strip()
        if not reviewer_id:
            raise ConsoleActionError("REVIEWER_ID_REQUIRED", "Enter your human reviewer identity before generating publication output.")
        if str(form.get("confirm") or "").lower() not in {"yes", "on", "true", "1"}:
            raise ConsoleActionError("CONFIRMATION_REQUIRED", "Publication generation requires explicit confirmation.")
        channel = str(form.get("channel") or "").strip() or None
        output_text = str(form.get("output_dir") or "").strip()
        output_path = self._safe_output_dir(output_text, source_id)
        backend = self.backend()
        preview = backend.preview_publication(source_id, channel=channel)
        if not preview.get("eligible_observation_ids"):
            raise ConsoleActionError(
                "PUBLICATION_NOT_ELIGIBLE",
                "Publication generation is blocked because no observations are eligible. Resolve the blocking reasons before generating output.",
            )
        result = backend.generate_publication(source_id, output_dir=str(output_path), channel=channel)
        self._log(
            actor=reviewer_id,
            role=role,
            action="publication_generated",
            target_type="source",
            target_id=source_id,
            details={
                "channel": result.get("channel"),
                "output_dir": str(output_path),
                "written": result.get("written"),
                "identical_rebuild": result.get("identical_rebuild"),
                "included_count": result.get("included_count"),
                "blocked_count": result.get("blocked_count"),
                "artifact_sha256": result.get("artifact_sha256"),
                "manifest_sha256": result.get("manifest_sha256"),
                "publication_event_id": result.get("publication_event_id"),
                "reviewer_id": reviewer_id,
            },
        )
        return result

    def verify_publication_from_form(
        self,
        source_id: str,
        form: Mapping[str, Any],
        *,
        actor: str,
        role: str,
    ) -> dict[str, Any]:
        reviewer_id = str(form.get("reviewer_id") or "").strip()
        if not reviewer_id:
            raise ConsoleActionError("REVIEWER_ID_REQUIRED", "Enter your human reviewer identity before verifying publication output.")
        output_path = self._safe_output_dir(str(form.get("output_dir") or ""), source_id)
        channel = str(form.get("channel") or "").strip() or None
        result = self.backend().verify_publication(source_id, output_dir=str(output_path), channel=channel)
        self._log(
            actor=reviewer_id,
            role=role,
            action="publication_verified",
            target_type="source",
            target_id=source_id,
            details={
                "channel": channel,
                "output_dir": str(output_path),
                "verified": result.get("verified"),
                "reason_codes": result.get("reason_codes"),
                "artifact_sha256": result.get("artifact_sha256"),
                "manifest_sha256": result.get("manifest_sha256"),
            },
        )
        return result

    def rollback_publication_from_form(
        self,
        source_id: str,
        form: Mapping[str, Any],
        *,
        actor: str,
        role: str,
    ) -> dict[str, Any]:
        reviewer_id = str(form.get("reviewer_id") or "").strip()
        if not reviewer_id:
            raise ConsoleActionError("REVIEWER_ID_REQUIRED", "Enter your human reviewer identity before rolling back publication output.")
        if str(form.get("confirm") or "").lower() not in {"yes", "on", "true", "1"}:
            raise ConsoleActionError("CONFIRMATION_REQUIRED", "Publication rollback requires explicit confirmation.")
        output_path = self._safe_output_dir(str(form.get("output_dir") or ""), source_id)
        result = self.backend().rollback_publication(source_id, output_dir=str(output_path))
        self._log(
            actor=reviewer_id,
            role=role,
            action="publication_rolled_back",
            target_type="source",
            target_id=source_id,
            details={
                "output_dir": str(output_path),
                "artifact_sha256": result.get("artifact_sha256"),
                "manifest_sha256": result.get("manifest_sha256"),
                "publication_event_id": result.get("publication_event_id"),
                "reviewer_id": reviewer_id,
            },
        )
        return result

    # ------------------------------------------------------------------
    # Prompt Manager

    def prompts_view(
        self,
        *,
        template_id: str = "",
        version: int | None = None,
        from_version: int | None = None,
        to_version: int | None = None,
        notice: str = "",
        error_detail: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        queue = self.queue_service()
        listing = queue.list_templates()["templates"]
        grouped: dict[str, dict[str, Any]] = {}
        for row in listing:
            tid = str(row["template_id"])
            bucket = grouped.setdefault(
                tid,
                {"template_id": tid, "active_version": None, "versions": [], "active_sha256": None},
            )
            bucket["versions"].append(row)
            if row.get("active"):
                bucket["active_version"] = int(row["version"])
                bucket["active_sha256"] = row.get("sha256")
        templates = []
        for tid in sorted(grouped):
            bucket = grouped[tid]
            versions = sorted(bucket["versions"], key=lambda row: int(row["version"]))
            templates.append({
                "template_id": tid,
                "active_version": bucket["active_version"],
                "latest_version": int(versions[-1]["version"]) if versions else None,
                "version_count": len(versions),
            })
        selected_template = template_id.strip() or (
            PRI5_TEMPLATE_ID if PRI5_TEMPLATE_ID in grouped else (templates[0]["template_id"] if templates else "")
        )
        if selected_template and selected_template not in grouped:
            raise ConsoleActionError("PROMPT_TEMPLATE_UNKNOWN", "Unknown prompt template.", status_code=404)
        selected_bucket = grouped.get(selected_template)
        selected_version = int(version) if version is not None else (selected_bucket["active_version"] if selected_bucket else None)
        selected = None
        compare = None
        history = {"versions": [], "events": []}
        if selected_bucket and selected_version is not None:
            selected_row = next(
                (row for row in selected_bucket["versions"] if int(row["version"]) == selected_version),
                None,
            )
            if selected_row is None:
                raise ConsoleActionError("PROMPT_TEMPLATE_VERSION_UNKNOWN", "Prompt template version does not exist.", status_code=404)
            try:
                shown = queue.show_template(selected_template, selected_version)
                selected = {
                    "template_id": selected_template,
                    "version": int(selected_version),
                    "sha256": shown.get("sha256"),
                    "content": str(shown.get("content") or ""),
                    "status": shown.get("status"),
                    "active": bool(selected_row.get("active")),
                    "created_at": shown.get("created_at"),
                    "created_by": shown.get("created_by"),
                    "notes": shown.get("notes"),
                    "parent_version": shown.get("parent_version"),
                }
            except Exception as exc:
                error_detail = {"code": getattr(exc, "code", "PROMPT_TEMPLATE_ERROR"), "message": str(exc)}
            left_v = from_version if from_version is not None else (selected_version - 1 if selected_version > 1 else None)
            right_v = to_version if to_version is not None else selected_version
            if left_v is not None and right_v is not None and int(left_v) != int(right_v):
                try:
                    shown_diff = queue.diff_template_versions(selected_template, int(left_v), int(right_v))
                    compare = {
                        "from_version": int(left_v),
                        "to_version": int(right_v),
                        "left_sha256": (shown_diff.get("from") or {}).get("sha256"),
                        "right_sha256": (shown_diff.get("to") or {}).get("sha256"),
                        "changed": bool(shown_diff.get("changed")),
                        "diff": str(shown_diff.get("diff") or ""),
                    }
                except Exception as exc:
                    compare = {"error": str(exc)[:300], "from_version": int(left_v), "to_version": int(right_v)}
            try:
                raw_history = queue.template_history(selected_template)
                versions = []
                for row in raw_history.get("versions") or []:
                    versions.append({
                        "template_id": row.get("template_id"),
                        "version": int(row.get("version") or 0),
                        "sha256": row.get("sha256"),
                        "status": row.get("status"),
                        "active": int(row.get("version") or 0) == int(selected_bucket.get("active_version") or 0),
                        "created_at": row.get("created_at"),
                        "created_by": row.get("created_by"),
                        "notes": row.get("notes"),
                    })
                history = {"versions": versions, "events": raw_history.get("events") or []}
            except Exception:
                history = {"versions": [], "events": []}
        next_version = (max(int(row["version"]) for row in selected_bucket["versions"]) + 1) if selected_bucket else 1
        jobs = []
        try:
            jobs = [job for job in self.queue_service().queue.list_jobs() if job.get("template_id") == selected_template]
        except Exception:
            jobs = []
        return {
            "templates": templates,
            "selected_template_id": selected_template,
            "selected_version": selected_version,
            "selected": selected,
            "selected_row": selected_row if selected_bucket and selected_version is not None else None,
            "content": selected.get("content") if selected else "",
            "compare": compare,
            "history": history,
            "jobs": jobs,
            "next_version": next_version,
            "notice": notice,
            "error_detail": dict(error_detail) if error_detail else None,
            "default_template_id": self.settings["worker"]["default_template_id"],
        }

    def create_template_version_from_form(
        self,
        template_id: str,
        form: Mapping[str, Any],
        *,
        actor: str,
        role: str,
    ) -> dict[str, Any]:
        content = str(form.get("content") or "")
        notes = str(form.get("notes") or form.get("change_reason") or "").strip() or None
        identity = str(form.get("reviewer_id") or "").strip() or actor
        result = self.queue_service().create_template_version(
            template_id,
            content,
            created_by=identity,
            notes=notes,
        )
        self._log(
            actor=identity,
            role=role,
            action="prompt_template_version_created",
            target_type="prompt_template",
            target_id=template_id,
            details={
                "version": result.get("version"),
                "sha256": result.get("sha256"),
                "notes_present": bool(notes),
                "status": result.get("status"),
            },
        )
        return result

    def activate_template_from_form(
        self,
        template_id: str,
        form: Mapping[str, Any],
        *,
        actor: str,
        role: str,
    ) -> dict[str, Any]:
        if str(form.get("confirm") or "").lower() not in {"yes", "on", "true", "1"}:
            raise ConsoleActionError("PROMPT_TEMPLATE_CONFIRMATION_REQUIRED", "Template activation requires explicit confirmation.")
        version = _parse_optional_int(form.get("version"), name="Template version", minimum=1)
        if version is None:
            raise ConsoleActionError("FORM_VALUE_INVALID", "Template version is required.")
        note = str(form.get("note") or form.get("reason") or "").strip() or None
        identity = str(form.get("reviewer_id") or "").strip() or actor
        result = self.queue_service().activate_template(template_id, version, actor=identity, note=note, confirm=True)
        self._log(
            actor=identity,
            role=role,
            action="prompt_template_activated",
            target_type="prompt_template",
            target_id=template_id,
            details={
                "version": version,
                "previous_version": result.get("previous_version"),
                "sha256": result.get("sha256"),
                "note_present": bool(note),
            },
        )
        return result

    def rollback_template_from_form(
        self,
        template_id: str,
        form: Mapping[str, Any],
        *,
        actor: str,
        role: str,
    ) -> dict[str, Any]:
        if str(form.get("confirm") or "").lower() not in {"yes", "on", "true", "1"}:
            raise ConsoleActionError("PROMPT_TEMPLATE_CONFIRMATION_REQUIRED", "Template rollback requires explicit confirmation.")
        raw_target = form.get("to_version") if form.get("to_version") not in (None, "") else form.get("version")
        to_version = _parse_optional_int(raw_target, name="Target version", minimum=1)
        if to_version is None:
            raise ConsoleActionError("FORM_VALUE_INVALID", "Target version is required.")
        note = str(form.get("note") or form.get("reason") or "").strip() or None
        identity = str(form.get("reviewer_id") or "").strip() or actor
        result = self.queue_service().rollback_template(template_id, to_version=to_version, actor=identity, note=note, confirm=True)
        self._log(
            actor=identity,
            role=role,
            action="prompt_template_rolled_back",
            target_type="prompt_template",
            target_id=template_id,
            details={
                "to_version": to_version,
                "active_version": result.get("version") or result.get("active_version"),
                "sha256": result.get("sha256"),
                "note_present": bool(note),
            },
        )
        return result

    # ------------------------------------------------------------------
    # Plain-language publication readiness and smoke-test views

    def publish_view(self, *, source_id: str = "", channel: str = "") -> dict[str, Any]:
        publication = self.publication_view(source_id=source_id, channel=channel, verify=False)
        selected_source_id = str(publication.get("selected_source_id") or "")
        rights = self.rights_view(source_id=selected_source_id) if selected_source_id else None
        rights_dimensions: dict[str, dict[str, Any]] = {}
        for dimension in RIGHTS_DIMENSIONS:
            decision = ((rights or {}).get("summary") or {}).get("current", {}).get(dimension) or {}
            rights_dimensions[dimension] = {
                "status": str(decision.get("status") or "unknown"),
                "scope": decision.get("scope"),
                "evidence_ref": decision.get("evidence_ref"),
                "decided_at": decision.get("decided_at"),
            }
        observations = publication.get("observations") or []
        pending_review_count = sum(
            1 for item in observations if str(item.get("review_state")) in PENDING_REVIEW_STATES
        )
        output_files = publication.get("output_files") or {}
        verification = publication.get("verification") or {}
        checklist = [
            {
                "key": "acquisition_rights",
                "label": "Acquisition rights are granted",
                "ok": rights_dimensions["acquisition"]["status"] == "granted",
                "detail": f"Current status: {rights_dimensions['acquisition']['status'].replace('_', ' ')}",
            },
            {
                "key": "processing_rights",
                "label": "Processing rights are granted",
                "ok": rights_dimensions["processing"]["status"] == "granted",
                "detail": f"Current status: {rights_dimensions['processing']['status'].replace('_', ' ')}",
            },
            {
                "key": "quotation_rights",
                "label": "Quotation rights are decided",
                "ok": rights_dimensions["quotation"]["status"] in {"granted", "denied", "not_applicable"},
                "detail": f"Current status: {rights_dimensions['quotation']['status'].replace('_', ' ')}",
            },
            {
                "key": "publication_rights",
                "label": "Publication rights are granted",
                "ok": rights_dimensions["publication"]["status"] == "granted",
                "detail": f"Current status: {rights_dimensions['publication']['status'].replace('_', ' ')}",
            },
            {
                "key": "review_decisions",
                "label": "Every observation has a completed human review decision",
                "ok": bool(observations) and pending_review_count == 0 and int(publication.get("blocked_count") or 0) == 0,
                "detail": (
                    f"{pending_review_count} pending review(s), "
                    f"{int(publication.get('blocked_count') or 0)} blocked observation(s)"
                ),
            },
            {
                "key": "artifact_generated",
                "label": "Publication artifact exists in the private output directory",
                "ok": bool(output_files.get("artifact_exists")) and bool(output_files.get("manifest_exists")),
                "detail": (
                    "Artifact and manifest present"
                    if output_files.get("artifact_exists") and output_files.get("manifest_exists")
                    else "Generate deterministic output on the detailed Publication page first"
                ),
            },
            {
                "key": "verified",
                "label": "Output is verified against a fresh deterministic rebuild",
                "ok": bool(verification.get("verified")),
                "detail": "Verified" if verification.get("verified") else "Verification has not passed yet",
            },
        ]
        return {
            **publication,
            "rights_dimensions": rights_dimensions,
            "pending_review_count": pending_review_count,
            "checklist": checklist,
            "missing_items": [item for item in checklist if not item["ok"]],
            "rights_href": f"/rights?source_id={quote_escape(selected_source_id)}" if selected_source_id else "/rights",
            "publication_href": (
                f"/publication?source_id={quote_escape(selected_source_id)}&channel={quote_escape(str(publication.get('selected_channel') or ''))}"
                if selected_source_id
                else "/publication"
            ),
            "git_href": (
                f"/git?source_id={quote_escape(selected_source_id)}&channel={quote_escape(str(publication.get('selected_channel') or ''))}"
                if selected_source_id
                else "/git"
            ),
        }

    def smoke_view(self, *, job_id: str = "", ingest_summary: Mapping[str, Any] | None = None) -> dict[str, Any]:
        settings = self.settings_view()
        unfinished = self.unfinished_synthetic_smoke_job_ids()
        chosen_id = job_id.strip() or (unfinished[0] if unfinished else "")
        if not chosen_id:
            actions = self.console_store().list_actions(limit=1, action="synthetic_smoke_prepared")
            if actions:
                details = actions[0].get("details") if isinstance(actions[0].get("details"), Mapping) else {}
                candidate = str(actions[0].get("target_id") or details.get("job_id") or "")
                if candidate:
                    chosen_id = candidate
        worker = self.worker_view(job_id=chosen_id) if chosen_id else {"selected_job_id": "", "selected": None}
        selected = worker.get("selected")
        smoke_job_status_label = ""
        smoke_proposal_status = {
            "json_file_count": 0,
            "partial_file_count": 0,
            "ingested_total": 0,
            "pending_file_count": 0,
            "has_unimported_proposals": False,
        }
        if selected is not None:
            smoke_job = selected.get("job") or {}
            smoke_job_status_label = self._job_status_label(str(smoke_job.get("status") or ""))
            smoke_proposal_status = self._research_proposal_status(
                str(worker.get("selected_job_id") or ""),
                selected.get("inbox_files") or [],
                selected.get("proposal_counts") or {},
            )
        smoke_selected_job_id = str(worker.get("selected_job_id") or "")
        review_store = ReviewStore(self.config.state_dir, clock=self.config.clock)
        latest_decisions = review_store.latest_decisions()
        smoke_observations: list[dict[str, Any]] = []
        for row in review_store.latest_revisions():
            observation = row.get("observation") or {}
            if str(observation.get("episode_id")) != "pri5-workshop:ep-inferred":
                continue
            state_name = self._review_state_brief(latest_decisions.get(str(row.get("observation_id"))), row)
            smoke_observations.append(
                {
                    "observation_id": row.get("observation_id"),
                    "revision": row.get("revision"),
                    "review_state": state_name,
                    "publication_eligible": False,
                    "preview": str(observation.get("observation") or "")[:180],
                }
            )
        return {
            "smoke": self.synthetic_smoke_status(),
            "synthetic_workspace": self.config.is_demo_workspace,
            "is_demo": self.config.is_demo_workspace,
            "smoke_episode_id": "pri5-workshop:ep-inferred",
            "unfinished_job_ids": unfinished,
            "selected_job_id": smoke_selected_job_id,
            "selected": selected,
            "job_status_label": smoke_job_status_label,
            "proposal_status": smoke_proposal_status,
            "poll_url": (
                f"/settings/smoke/poll?job_id={quote_escape(smoke_selected_job_id)}"
                if smoke_selected_job_id
                else ""
            ),
            "commands": self._documented_commands(self.config.is_demo_workspace),
            "settings": settings.get("settings"),
            "budget_options": list(range(45, 51)),
            "review_check": {
                "observation_count": len(smoke_observations),
                "pending_count": sum(
                    1 for item in smoke_observations if item["review_state"] in PENDING_REVIEW_STATES
                ),
                "observations": smoke_observations,
            },
            "ingest_summary": dict(ingest_summary) if ingest_summary else None,
        }

    # ------------------------------------------------------------------
    # Authorized Git publication workflow

    def git_view(
        self,
        *,
        source_id: str = "",
        channel: str = "",
        output_dir: str = "",
        verify_requested: bool = False,
    ) -> dict[str, Any]:
        return self.git_service().view(
            source_id=source_id,
            channel=channel,
            output_dir=output_dir,
            verify_requested=verify_requested,
        )

    def git_create_branch(self, form: Mapping[str, Any], *, actor: str, role: str) -> dict[str, Any]:
        reject_credential_fields(form)
        return self.git_service().create_branch(form, actor=actor, role=role)

    def git_commit(self, form: Mapping[str, Any], *, actor: str, role: str) -> dict[str, Any]:
        reject_credential_fields(form)
        return self.git_service().commit(form, actor=actor, role=role)

    def git_push(self, form: Mapping[str, Any], *, actor: str, role: str) -> dict[str, Any]:
        reject_credential_fields(form)
        return self.git_service().push(form, actor=actor, role=role)

    def git_open_pr(self, form: Mapping[str, Any], *, actor: str, role: str) -> dict[str, Any]:
        reject_credential_fields(form)
        return self.git_service().open_draft_pr(form, actor=actor, role=role)

    # ------------------------------------------------------------------
    # Settings, storage, backup, and recovery

    def settings_view(self, *, verify_backup_id: str = "", notice: str = "") -> dict[str, Any]:
        backup_service = self.backup_service()
        backups = backup_service.list_backups()
        verification = None
        if verify_backup_id.strip():
            try:
                verification = backup_service.verify_backup(verify_backup_id.strip())
            except Exception as exc:
                verification = {
                    "valid": False,
                    "checksum_verified": False,
                    "backup_id": verify_backup_id.strip(),
                    "issues": [{"path": "manifest.json", "issue": getattr(exc, "code", type(exc).__name__)}],
                }
        queue_store = self.queue_service().queue
        active_sessions = []
        for job in queue_store.list_jobs():
            session = queue_store.active_session(str(job["job_id"]))
            if session:
                active_sessions.append({"job_id": job["job_id"], **session})
        storage = self._storage_info()
        settings = self.settings["worker"]
        templates = [item["template_id"] for item in self._template_options()]
        adapters = adapter_registry(workspace=self.config.root)
        supported_ids = [item["adapter_id"] for item in adapters if item.get("supported")]
        adapter_labels = {item["adapter_id"]: item.get("label") or item["adapter_id"] for item in adapters}
        actions = []
        try:
            raw_actions = self.console_store().list_actions(limit=40)
            for item in raw_actions:
                details = item.get("details") or {}
                actions.append({
                    "timestamp": item.get("timestamp"),
                    "actor": item.get("actor"),
                    "role": item.get("role"),
                    "action": item.get("action"),
                    "target": " / ".join(str(part) for part in (item.get("target_type"), item.get("target_id")) if part) or None,
                    "result": item.get("outcome"),
                    "detail_preview": json.dumps(details, ensure_ascii=False, sort_keys=True)[:300] if details else "",
                })
        except Exception:
            actions = []
        display_host = "127.0.0.1" if self.config.host in {"localhost", "::1"} else self.config.host
        return {
            "settings": settings,
            "adapters": adapters,
            "supported_adapters": supported_ids,
            "adapter_labels": adapter_labels,
            "templates": templates,
            "backups": backups,
            "verification": verification,
            "storage": storage,
            "active_sessions": active_sessions,
            "bind": {"host": self.config.host, "port": self.config.port},
            "bind_url": f"http://{display_host}:{self.config.port}/",
            "state_root": str(self.config.state_dir),
            "registry_path": str(self.config.registry_path),
            "draft_registry_path": str(self.config.registry_path),
            "demo_marker_path": str(self.config.demo_marker_path),
            "demo_marker_exists": self.config.demo_marker_path.is_file(),
            "is_demo": self.config.is_demo_workspace,
            "limits": {
                "batch_size_max": 50,
                "session_budget_minutes_max": 50,
                "max_attempts_max": 10,
            },
            "credentials_stored": False,
            "actions": actions,
            "notice": notice,
            "budget_min": 45,
            "budget_max": 50,
        }

    def _storage_info(self) -> dict[str, Any]:
        state_root = Path(self.config.state_dir)
        files: list[dict[str, Any]] = []
        total_bytes = 0
        if state_root.is_dir():
            for path in sorted(state_root.rglob("*")):
                if not path.is_file() or path.is_symlink():
                    continue
                if path.name.endswith(("-wal", "-shm")):
                    continue
                try:
                    size = path.stat().st_size
                except OSError:
                    continue
                relative = path.relative_to(state_root).as_posix()
                files.append({"path": relative, "bytes": size})
                total_bytes += size
        db_info = []
        for name in ("queue.sqlite", "review.sqlite", "console.sqlite"):
            path = state_root / name
            db_info.append(
                {
                    "name": name,
                    "path": str(path),
                    "exists": path.is_file(),
                    "bytes": path.stat().st_size if path.is_file() else None,
                }
            )
        return {
            "state_root": str(state_root),
            "private_registry_path": str(self.config.registry_path),
            "publication_dir": str(self.config.publication_dir),
            "backup_dir": str(self.config.backup_dir),
            "console_dir": str(self.config.console_dir),
            "databases": db_info,
            "file_count": len(files),
            "total_bytes": total_bytes,
            "largest_files": sorted(files, key=lambda item: item["bytes"], reverse=True)[:10],
            "excluded_from_backup_by_default": ["normalized transcripts cache"],
            "never_backed_up": ["session_tokens.json", "session_secret.txt"],
        }

    def save_settings_from_form(self, form: Mapping[str, Any], *, actor: str, role: str) -> dict[str, Any]:
        reject_credential_fields(form)
        adapter = validate_configured_adapter(str(form.get("default_adapter") or "").strip())
        template = str(form.get("default_template_id") or "").strip()
        if template not in {item["template_id"] for item in self._template_options()}:
            raise ConsoleActionError("PROMPT_TEMPLATE_UNKNOWN", "Default prompt template does not exist.")
        batch = _parse_optional_int(form.get("batch_size"), name="Batch size", minimum=1, maximum=50)
        budget = _parse_optional_int(form.get("session_budget_minutes"), name="Session budget", minimum=45, maximum=50)
        attempts = _parse_optional_int(form.get("max_attempts"), name="Max attempts", minimum=1, maximum=10)
        if batch is None or budget is None or attempts is None:
            raise ConsoleActionError("CONSOLE_SETTING_INVALID", "Batch size, session budget, and max attempts are required.")
        saved = self.config.save_settings(
            {
                "worker": {
                    "batch_size": batch,
                    "session_budget_minutes": budget,
                    "max_attempts": attempts,
                    "default_adapter": adapter,
                    "default_template_id": template,
                }
            }
        )
        self._log(
            actor=actor,
            role=role,
            action="console_settings_updated",
            target_type="console_settings",
            target_id="worker",
            details={
                "batch_size": batch,
                "session_budget_minutes": budget,
                "max_attempts": attempts,
                "default_adapter": adapter,
                "default_template_id": template,
            },
        )
        return saved

    def create_backup_from_form(self, form: Mapping[str, Any], *, actor: str, role: str) -> dict[str, Any]:
        include_cache = str(form.get("include_transcript_cache") or "").lower() in {"yes", "on", "true", "1"}
        result = self.backup_service().create_backup(include_transcript_cache=include_cache, created_by=actor)
        self._log(
            actor=actor,
            role=role,
            action="backup_created",
            target_type="backup",
            target_id=result.get("backup_id"),
            details={
                "include_transcript_cache": include_cache,
                "file_count": result.get("file_count"),
                "total_bytes": result.get("total_bytes"),
                "manifest_sha256": result.get("manifest_sha256"),
            },
        )
        return result

    def verify_backup_from_form(self, backup_id: str, *, actor: str, role: str) -> dict[str, Any]:
        result = self.backup_service().verify_backup(backup_id)
        self._log(
            actor=actor,
            role=role,
            action="backup_verified",
            target_type="backup",
            target_id=backup_id,
            details={
                "valid": result.get("valid"),
                "checksum_verified": result.get("checksum_verified"),
                "file_count": result.get("file_count"),
                "issue_count": len(result.get("issues") or []),
            },
        )
        return result

    def restore_backup_from_form(self, backup_id: str, form: Mapping[str, Any], *, actor: str, role: str) -> dict[str, Any]:
        dry_run = str(form.get("dry_run") or "").lower() in {"yes", "on", "true", "1"}
        confirmed = str(form.get("confirm") or "").lower() in {"yes", "on", "true", "1"}
        if not dry_run and not confirmed:
            raise ConsoleActionError("BACKUP_CONFIRMATION_REQUIRED", "Restoring a backup requires explicit confirmation and replaces current private state.")
        result = self.backup_service().restore_backup(
            backup_id,
            confirm=confirmed,
            dry_run=dry_run,
            restored_by=actor,
        )
        self._log(
            actor=actor,
            role=role,
            action="backup_restore_dry_run" if dry_run else "backup_restored",
            target_type="backup",
            target_id=backup_id,
            details={
                "dry_run": dry_run,
                "restored_databases": result.get("restored_databases"),
                "restored_directories": result.get("restored_directories"),
                "restored_console_files": result.get("restored_console_files"),
                "pre_restore_backup_id": result.get("pre_restore_backup_id"),
                "include_transcript_cache": result.get("include_transcript_cache"),
                "file_count": result.get("file_count"),
            },
        )
        return result


__all__ = ["ConsoleActionError", "ConsoleService", "EDITOR_ADVANCED_JSON_FIELDS"]
