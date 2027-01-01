"""Isolated synthetic demonstration workspace for the Research Console.

The demo workspace is clearly marked as synthetic in console/state metadata and
in the UI banner. It uses only synthetic fixture registry/transcript material
bundled with the private console tool, never real podcast transcripts, real
research, network services, or production state.
"""

from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
from typing import Any, Mapping

from framework.research.podcasts import (
    PRI5_TEMPLATE_ID,
    FakeWorkerAdapter,
    PodcastQueueService,
    ResearchBackend,
    StateStore,
    canonical_sha256,
    episode_catalogue_fingerprint,
    episode_fingerprint,
    podcast_metadata_fingerprint,
)
from framework.research.podcasts.queue import QueueStore
from framework.research.podcasts.review_store import ReviewStore
from framework.research.podcasts.storage import atomic_write_json
from framework.research.podcasts.transcript import normalize_transcript
from framework.research.podcasts.validators import load_source_episodes, validate_episode, validate_registry

from .config import ConsoleConfig, ConsoleConfigError, DEMO_MARKER_FILENAME, REGISTRY_FILENAME, SETTINGS_FILENAME

DEMO_DATA_DIR = Path(__file__).resolve().parent / "demo_data"
DEMO_REGISTRY_PATH = DEMO_DATA_DIR / "registry.json"
DEMO_TRANSCRIPTS_DIR = DEMO_DATA_DIR / "transcripts"
DEMO_CLOCK_START = datetime(2026, 3, 1, 12, 0, 0, tzinfo=timezone.utc)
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
    "pri5-archive:ep-archive-0001": "shared-0001.txt",
}
DEMO_STATE_ITEMS = (
    "queue.sqlite",
    "queue.sqlite-wal",
    "queue.sqlite-shm",
    "review.sqlite",
    "review.sqlite-wal",
    "review.sqlite-shm",
    "console.sqlite",
    "console.sqlite-wal",
    "console.sqlite-shm",
    "checkpoints",
    "prompts",
    "inbox",
    "queue",
    "quarantine",
    "normalized",
    "publication",
    "backups",
    "temporary",
    "logs",
    "git-worktrees",
)
DEMO_CONSOLE_FILES = (REGISTRY_FILENAME, SETTINGS_FILENAME, DEMO_MARKER_FILENAME)


class _DemoClock:
    def __init__(self, base: Any = None) -> None:
        self.base = base
        self.offset = timedelta(0)

    def __call__(self) -> datetime:
        if callable(self.base):
            value = self.base()
            if isinstance(value, datetime):
                return value + self.offset
            return datetime.now(timezone.utc) + self.offset
        return datetime.now(timezone.utc) + self.offset

    def advance(self, **kwargs: Any) -> None:
        self.offset += timedelta(**kwargs)


def _clone_archive_source(source: Mapping[str, Any]) -> dict[str, Any]:
    archive = copy.deepcopy(dict(source))
    source_id = "pri5-archive"
    archive["source_id"] = source_id
    archive["collection_id"] = source_id
    podcast = copy.deepcopy(archive.get("podcast") or {})
    podcast["name"] = "PRI5 Synthetic Archive Podcast"
    podcast["publisher"] = "Example Archive (synthetic)"
    podcast["official_website"] = "https://archive.example.invalid/"
    podcast["rss_feed_url"] = "https://archive.example.invalid/feed.xml"
    podcast["language"] = "en"
    old_host_person = (podcast.get("hosts") or [{}])[0].get("person_id")
    new_person_id = "pri5-archive:person:host-one"
    podcast["hosts"] = [
        {
            "person_id": new_person_id,
            "name": "Teacher Three (synthetic)",
            "role": "host",
        }
    ]
    podcast["guests"] = []
    podcast["series"] = [
        {
            "series_id": "pri5-archive:main-series",
            "title": "Main Series (synthetic)",
            "hosts": [new_person_id],
        }
    ]
    archive["podcast"] = podcast
    archive["official_hosts"] = ["archive.example.invalid"]
    archive["episode_id_policy"] = {
        "scheme": "source-prefixed-hash",
        "prefix": "pri5-archive:ep-",
        "identity_primary": "source_guid",
        "identity_fallbacks": ["canonical_episode_url", "title_legacy"],
    }
    archive["seasons"] = [{"season_number": 1, "title": "Synthetic Archive Season One"}]
    archive["episodes"] = [
        {
            "schema_version": "1.0",
            "episode_id": "pri5-archive:ep-archive-0001",
            "series_id": "pri5-archive:main-series",
            "season_number": 1,
            "episode_number": 1,
            "title": "Synthetic Archive Episode for Review Queue Coverage",
            "publication_date": "2026-03-01",
            "episode_url": "https://archive.example.invalid/episodes/archive-0001",
            "media_url": "https://archive.example.invalid/media/archive-0001.mp3",
            "duration_seconds": 3600,
            "duration_text": "60:00",
            "speakers": [{"person_id": new_person_id, "role": "host"}],
            "contributors": [],
            "source_guid": "pri5-synthetic-guid-pri5-archive-0001",
            "source_accessibility": "accessible",
            "metadata_verification_status": "verified",
            "verification_sources": ["https://archive.example.invalid/episodes/archive-0001"],
            "verified_at": "2026-02-01",
            "transcript": {
                "availability": "accessible",
                "official_url": "https://archive.example.invalid/transcripts/archive-0001.txt",
                "locator_types": ["page", "timestamp", "chunk", "paragraph"],
                "authorized_source_reference": "Synthetic official fixture transcript for PRI7 isolated demo only.",
            },
            "revision": 1,
        }
    ]
    for episode in archive["episodes"]:
        episode["source_record_sha256"] = episode_fingerprint(episode)
    archive["attribution"] = {
        "display_name": "PRI5 Synthetic Archive Podcast Archive",
        "required_text": (
            "Synthetic demo attribution: cite the podcast, episode title, speaker, and official episode link."
        ),
        "source_link_required": True,
    }
    rights = copy.deepcopy(archive.get("rights") or {})
    for dimension, decision in rights.items():
        if isinstance(decision, dict):
            decision["evidence_ref"] = f"synthetic-pri5-archive-{dimension}-001"
            decision["notes"] = "Synthetic demo fixture permission; not a real rights decision."
    archive["rights"] = rights
    archive["provenance"] = {
        "origin": "synthetic_demo",
        "discovered_via": "PRI7 isolated synthetic demonstration workspace",
        "discovered_at": "2026-12-30",
        "notes": "Synthetic demo source only. Not a real podcast, transcript, or research source.",
    }
    archive["publication"] = {
        "allowed_channels": ["draft_only", "community_beta"],
        "disclosure": (
            "Synthetic PRI7 demo disclosure: isolated synthetic workspace. AI-assisted draft research is not "
            "formally reviewed scholarship."
        ),
        "public_artifact_path": None,
    }
    archive["transcript"] = copy.deepcopy(archive.get("transcript") or {})
    archive["fingerprints"] = {
        "podcast_metadata_sha256": podcast_metadata_fingerprint(podcast),
        "episode_catalogue_sha256": episode_catalogue_fingerprint(archive["episodes"]),
        "last_reviewed_at": "2026-12-30",
    }
    archive["revision"] = int(archive.get("revision") or 1)
    # Keep explicit note of the demo clone relationship without touching tracked files.
    if old_host_person:
        archive["provenance"]["notes"] = (
            "Synthetic demo source cloned from the synthetic PRI5 BEMA fixture for isolated PRI7 UI demonstration."
        )
    return archive


def build_demo_registry() -> dict[str, Any]:
    base = json.loads(DEMO_REGISTRY_PATH.read_text(encoding="utf-8"))
    sources = [copy.deepcopy(item) for item in base.get("sources") or []]
    if len(sources) < 2:
        raise ConsoleConfigError("DEMO_FIXTURE_INVALID", "Synthetic demo registry fixture is missing required sources.")
    if not any(item.get("source_id") == "pri5-archive" for item in sources):
        sources.append(_clone_archive_source(sources[1]))
    for source in sources:
        if source.get("source_id") == "pri5-archive":
            source["provenance"]["origin"] = "synthetic_demo"
    registry = {
        "schema_version": "1.0",
        "registry_revision": 1,
        "sources": sources,
    }
    errors = validate_registry(registry, base_dir=DEMO_DATA_DIR.parents[2])
    if errors:
        raise ConsoleConfigError(
            "DEMO_FIXTURE_INVALID",
            "Synthetic demo registry failed validation.",
            errors=errors[:10],
        )
    return registry


def _cleanup_demo_state(config: ConsoleConfig) -> None:
    state_root = Path(config.state_dir)
    state_root.mkdir(parents=True, exist_ok=True)
    for name in DEMO_STATE_ITEMS:
        target = state_root / name
        if target.is_symlink():
            target.unlink(missing_ok=True)
        elif target.is_dir():
            shutil.rmtree(target)
        elif target.exists():
            target.unlink(missing_ok=True)
    for filename in DEMO_CONSOLE_FILES:
        target = Path(config.console_dir) / filename
        if target.is_symlink() or target.is_file():
            target.unlink(missing_ok=True)


def _normalize_demo_episodes(config: ConsoleConfig, registry: Mapping[str, Any], now: str) -> None:
    store = StateStore(config.state_dir)
    for source in registry.get("sources") or []:
        source_id = str(source["source_id"])
        for episode in load_source_episodes(source, base_dir=config.root):
            episode_id = str(episode["episode_id"])
            transcript_name = TRANSCRIPT_BY_EPISODE.get(episode_id)
            if transcript_name is None:
                raise ConsoleConfigError("DEMO_FIXTURE_INVALID", "No synthetic transcript fixture mapping exists.", episode_id=episode_id)
            raw = (DEMO_TRANSCRIPTS_DIR / transcript_name).read_bytes()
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
            updated = copy.deepcopy(dict(episode))
            updated["transcript"] = dict(updated["transcript"])
            updated["transcript"]["locator_types"] = list(document["locator_types"])
            updated["transcript"]["page_count"] = document["page_count"]
            updated["revision"] = int(updated.get("revision") or 1) + 1
            updated["source_record_sha256"] = episode_fingerprint(updated)
            errors = validate_episode(updated, source=source)
            if errors:
                raise ConsoleConfigError(
                    "DEMO_FIXTURE_INVALID",
                    "Synthetic normalized episode failed validation.",
                    episode_id=episode_id,
                    errors=errors[:10],
                )
            transcript_sha = hashlib.sha256(raw).hexdigest()
            checkpoint = {
                "schema_version": "1.0",
                "stage": "normalization",
                "source_id": source_id,
                "episode_id": episode_id,
                "source_revision": source.get("revision"),
                "revision": 1,
                "input_fingerprint": canonical_sha256({"fixture": episode_id, "synthetic_demo": True}),
                "parser_version": document["normalization_version"],
                "engine_version": document["normalization_version"],
                "result_sha256": canonical_sha256({"output": updated}),
                "status": "complete",
                "created_at": now,
                "updated_at": now,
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


def _enqueue_demo_job(
    service: PodcastQueueService,
    *,
    source_id: str,
    episode_id: str,
    adapter: str,
    max_attempts: int = 3,
) -> dict[str, Any]:
    return service.enqueue_job(
        source_id=source_id,
        episode_ids=[episode_id],
        registry_path=service.registry_path,
        adapter=adapter,
        template_id=PRI5_TEMPLATE_ID,
        batch_size=1,
        max_attempts=max_attempts,
    )


def _load_assignment(prompt_result: Mapping[str, Any]) -> dict[str, Any]:
    return json.loads(Path(str(prompt_result["assignment_path"])).read_text(encoding="utf-8"))


def _complete_demo_job(
    service: PodcastQueueService,
    job_id: str,
    *,
    behavior: Mapping[str, Any] | None = None,
) -> None:
    for _ in range(24):
        job = service.queue.get_job(job_id)
        if job is None or job.get("status") == "completed":
            return
        prompt = service.next_prompt(job_id)
        assignment = _load_assignment(prompt)
        FakeWorkerAdapter(behavior=dict(behavior or {})).run_session(
            assignment,
            state_root=service.state_root,
        )
        service.ingest_proposals(job_id, actor="synthetic-demo")
    final = service.queue.get_job(job_id)
    raise ConsoleConfigError(
        "DEMO_JOB_INCOMPLETE",
        "Synthetic demo job did not reach completed state.",
        job_id=job_id,
        status=final.get("status") if final else None,
    )


def _state_has_jobs(state_dir: Path) -> bool:
    queue_db = state_dir / "queue.sqlite"
    if not queue_db.is_file():
        return False
    try:
        connection = sqlite3.connect(str(queue_db))
        try:
            row = connection.execute("SELECT COUNT(*) FROM jobs").fetchone()
            return bool(row and int(row[0]) > 0)
        finally:
            connection.close()
    except sqlite3.Error:
        return False


def _state_has_any_content(config: ConsoleConfig) -> bool:
    """Return True when the state root or console dir holds private state."""

    state_root = Path(config.state_dir)
    for name in DEMO_STATE_ITEMS:
        target = state_root / name
        if target.is_symlink():
            return True
        if target.is_file():
            return True
        if target.is_dir() and any(target.iterdir()):
            return True
    console_dir = Path(config.console_dir)
    for name in (DEMO_MARKER_FILENAME, SETTINGS_FILENAME, "smoke-test.json", "synthetic-smoke-test.json"):
        target = console_dir / name
        if target.exists() or target.is_symlink():
            return True
    # config.build initializes the private registry from the tracked registry for
    # a fresh workspace. Treat that baseline copy as empty, but any customized
    # private registry is real non-demo research state.
    registry_path = Path(config.registry_path)
    if registry_path.is_symlink():
        return True
    if registry_path.is_file():
        baseline_path = Path(config.tracked_registry_path)
        try:
            same_as_baseline = (
                baseline_path.is_file()
                and json.loads(registry_path.read_text(encoding="utf-8"))
                == json.loads(baseline_path.read_text(encoding="utf-8"))
            )
        except (OSError, ValueError):
            same_as_baseline = False
        if not same_as_baseline:
            return True
    return False


def _state_has_non_demo_sources(config: ConsoleConfig) -> bool:
    """Refuse demo reset when existing queue/registry tracks non-demo sources."""

    demo_ids = {str(item["source_id"]) for item in build_demo_registry().get("sources") or []}
    queue_db = Path(config.state_dir) / "queue.sqlite"
    if queue_db.is_file():
        if queue_db.is_symlink():
            return True
        try:
            connection = sqlite3.connect(str(queue_db))
            try:
                rows = connection.execute("SELECT DISTINCT source_id FROM sources").fetchall()
            finally:
                connection.close()
        except sqlite3.Error:
            return True
        if any(str(row[0]) not in demo_ids for row in rows if row and row[0]):
            return True
    registry_path = Path(config.registry_path)
    if registry_path.is_file() and not registry_path.is_symlink():
        try:
            registry = json.loads(registry_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return True
        source_ids = {
            str(item.get("source_id"))
            for item in (registry.get("sources") or [])
            if isinstance(item, Mapping) and item.get("source_id")
        }
        if source_ids and not source_ids.issubset(demo_ids):
            return True
    return False


def demo_summary(config: ConsoleConfig) -> dict[str, Any]:
    from .service import ConsoleService

    overview = ConsoleService(config).overview()
    review_store = ReviewStore(config.state_dir, clock=config.clock)
    duplicates = None
    try:
        backend = ResearchBackend(
            root=config.root,
            state_dir=config.state_dir,
            registry_path=config.registry_path,
            clock=config.clock,
        )
        duplicates = {
            "duplicate_group_count": len(
                (backend.review.duplicates_report().get("exact_duplicates") or [])
                + (backend.review.duplicates_report().get("near_duplicates") or [])
            ),
            "conflict_group_count": len(backend.review.duplicates_report().get("conflicting_interpretation_overlaps") or []),
        }
    except Exception:
        duplicates = None
    return {
        "demo": True,
        "synthetic_demo": True,
        "state_dir": str(config.state_dir),
        "registry_path": str(config.registry_path),
        "source_count": overview["source_count"],
        "episode_count": overview["registry_episode_count"],
        "job_count": overview["job_count"],
        "job_status_counts": overview["job_status_counts"],
        "active_session_count": overview["active_session_count"],
        "observation_count": overview["review"]["observation_count"],
        "review_state_counts": overview["review"]["review_state_counts"],
        "pending_review_backlog": overview["review"]["pending_backlog"],
        "error_count": overview["error_count"],
        "duplicate_summary": duplicates,
        "console_action_count": overview["console_action_count"],
        "marker": config.demo_marker(),
        "review_store_initialized": review_store.db_path.is_file(),
    }


def build_demo_workspace(config: ConsoleConfig, *, rebuild: bool = False) -> dict[str, Any]:
    """Create or reuse the isolated synthetic demo workspace."""
    config.registry_path = Path(config.registry_path)
    tracked = Path(config.tracked_registry_path).resolve()
    if config.registry_path.resolve() == tracked:
        raise ConsoleConfigError(
            "DEMO_REGISTRY_PATH_UNSAFE",
            "The demo workspace requires a private draft registry path, not the tracked source registry.",
        )
    marker_is_demo = config.is_demo_workspace
    has_content = _state_has_any_content(config)
    if rebuild:
        if has_content and not marker_is_demo:
            raise ConsoleConfigError(
                "DEMO_STATE_NOT_EMPTY",
                "Refusing to rebuild the synthetic demo workspace: the state directory contains private non-demo state. Use a separate state directory; demo reset never overwrites non-demo research state.",
            )
        if has_content and _state_has_non_demo_sources(config):
            raise ConsoleConfigError(
                "DEMO_STATE_NOT_EMPTY",
                "Refusing to rebuild the synthetic demo workspace: the state directory contains non-demo sources even though a demo marker exists.",
            )
    elif marker_is_demo:
        if _state_has_jobs(config.state_dir):
            return demo_summary(config)
    elif has_content:
        raise ConsoleConfigError(
            "DEMO_STATE_NOT_EMPTY",
            "The selected console state directory already contains private non-demo state. Choose a separate state directory or pass --rebuild-demo explicitly for a demo-marked workspace.",
        )
    if rebuild:
        if has_content:
            _cleanup_demo_state(config)
    else:
        for name in DEMO_STATE_ITEMS:
            target = Path(config.state_dir) / name
            if target.is_symlink():
                target.unlink(missing_ok=True)
            elif target.is_dir():
                shutil.rmtree(target)
            elif target.exists():
                target.unlink(missing_ok=True)
        for filename in DEMO_CONSOLE_FILES:
            target = Path(config.console_dir) / filename
            if target.exists():
                target.unlink(missing_ok=True)

    registry = build_demo_registry()
    config.registry_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(config.registry_path, registry)
    config.save_settings(
        {
            "worker": {
                "batch_size": 1,
                "session_budget_minutes": 45,
                "max_attempts": 3,
                "default_adapter": "freebuff-interactive",
                "default_template_id": PRI5_TEMPLATE_ID,
            }
        }
    )
    build_clock = _DemoClock(config.clock)
    now = build_clock().replace(microsecond=0).isoformat().replace("+00:00", "Z")
    _normalize_demo_episodes(config, registry, now)

    source_ids = [str(item["source_id"]) for item in registry.get("sources") or []]
    config.mark_demo(
        description=(
            "Isolated synthetic demonstration workspace for PRI7 UI testing. All podcast sources, transcripts, "
            "observations, and decisions are synthetic fixtures; no real podcast transcript or research is ingested or published."
        ),
        sources=source_ids,
    )

    service = PodcastQueueService(
        root=config.root,
        state_dir=config.state_dir,
        registry_path=config.registry_path,
        clock=build_clock,
        dry_run=False,
    )

    job_ids: dict[str, str] = {}

    # 1-2: two completed synthetic jobs (unanchored + duplicate candidates).
    unanchored = _enqueue_demo_job(
        service,
        source_id="pri5-workshop",
        episode_id="pri5-workshop:ep-unanchored",
        adapter="fake",
    )
    job_ids["completed_unanchored"] = str(unanchored["job_id"])
    _complete_demo_job(
        service,
        job_ids["completed_unanchored"],
        behavior={"unanchored_mode": "general_research"},
    )

    duplicate = _enqueue_demo_job(
        service,
        source_id="pri5-workshop",
        episode_id="pri5-workshop:ep-duplicate-a",
        adapter="fake",
    )
    job_ids["completed_duplicate"] = str(duplicate["job_id"])
    _complete_demo_job(
        service,
        job_ids["completed_duplicate"],
        behavior={"force_same_observation_text": True},
    )

    # 3-4: two active worker sessions on running jobs with generated prompts.
    explicit = _enqueue_demo_job(
        service,
        source_id="pri5-workshop",
        episode_id="pri5-workshop:ep-explicit",
        adapter="freebuff-interactive",
    )
    job_ids["running_freebuff"] = str(explicit["job_id"])
    service.next_prompt(job_ids["running_freebuff"])

    page = _enqueue_demo_job(
        service,
        source_id="pri5-workshop",
        episode_id="pri5-workshop:ep-page",
        adapter="inbox",
    )
    job_ids["running_inbox"] = str(page["job_id"])
    service.next_prompt(job_ids["running_inbox"])

    # 5: paused job (prompt/session started, then paused by operator).
    inferred = _enqueue_demo_job(
        service,
        source_id="pri5-workshop",
        episode_id="pri5-workshop:ep-inferred",
        adapter="freebuff-interactive",
    )
    job_ids["paused"] = str(inferred["job_id"])
    service.next_prompt(job_ids["paused"])
    service.pause_job(
        job_ids["paused"],
        actor="synthetic-demo",
        reason_code="MANUAL_PAUSE",
        message="Synthetic demo pause after a short worker session.",
    )

    # 6: retry_wait job from a transient worker failure.
    long_job = _enqueue_demo_job(
        service,
        source_id="pri5-workshop",
        episode_id="pri5-workshop:ep-long",
        adapter="fake",
    )
    job_ids["retry_wait"] = str(long_job["job_id"])
    service.next_prompt(job_ids["retry_wait"])
    service.record_worker_failure(
        job_ids["retry_wait"],
        error_code="WORKER_TRANSIENT_ERROR",
        message="Synthetic transient worker interruption for retry demonstration.",
        retryable=True,
        actor="synthetic-demo",
    )

    # 7: failed job from a non-retryable synthetic worker failure.
    conflict = _enqueue_demo_job(
        service,
        source_id="pri5-workshop",
        episode_id="pri5-workshop:ep-conflict",
        adapter="fake",
    )
    job_ids["failed"] = str(conflict["job_id"])
    service.next_prompt(job_ids["failed"])
    service.record_worker_failure(
        job_ids["failed"],
        error_code="WORKER_SYNTHETIC_PERMANENT_FAILURE",
        message="Synthetic permanent worker failure for failed-state demonstration.",
        retryable=False,
        actor="synthetic-demo",
    )

    # 8: cancelled job.
    cancelled = _enqueue_demo_job(
        service,
        source_id="pri5-bema",
        episode_id="pri5-bema:ep-shared-0001",
        adapter="inbox",
    )
    job_ids["cancelled"] = str(cancelled["job_id"])
    service.cancel_job(
        job_ids["cancelled"],
        actor="synthetic-demo",
        reason="Synthetic demo cancellation before worker session.",
    )

    # 9: review_required job from an expired lease at max_attempts=1.
    archive = _enqueue_demo_job(
        service,
        source_id="pri5-archive",
        episode_id="pri5-archive:ep-archive-0001",
        adapter="fake",
        max_attempts=1,
    )
    job_ids["review_required"] = str(archive["job_id"])
    service.next_prompt(job_ids["review_required"], lease_seconds=1)
    build_clock.advance(seconds=10)
    service.recover()

    # 10: pending job ready for a new prompt.
    ambiguous = _enqueue_demo_job(
        service,
        source_id="pri5-workshop",
        episode_id="pri5-workshop:ep-ambiguous",
        adapter="freebuff-interactive",
    )
    job_ids["pending"] = str(ambiguous["job_id"])

    # Seed review observations and one synthetic conflicting interpretation candidate.
    backend = ResearchBackend(
        root=config.root,
        state_dir=config.state_dir,
        registry_path=config.registry_path,
        clock=build_clock,
    )
    backend.sync_observations()
    queue_store = QueueStore(config.state_dir, root=config.root, clock=build_clock, dry_run=False)
    duplicate_rows = queue_store.job_episodes(job_ids["completed_duplicate"])
    duplicate_episode_id = str(duplicate_rows[0]["episode_id"]) if duplicate_rows else "pri5-workshop:ep-duplicate-a"
    duplicate_observations = [
        item
        for item in backend.review_queue(episode_id=duplicate_episode_id, sync=False).get("items", [])
        if item.get("source_id") == "pri5-workshop"
    ]
    if duplicate_observations:
        target = duplicate_observations[0]
        backend.edit_observation(
            str(target["observation_id"]),
            {
                "competing_interpretations": [
                    {
                        "position": "Synthetic demo seed interpretation: the passage describes a heavenly council.",
                        "advocate_or_tradition": "Synthetic demo tradition (not a real source).",
                    }
                ]
            },
            reviewer_id="Synthetic Demo Steward",
            reason="Seed an isolated synthetic conflicting-interpretation candidate for quality review demonstration.",
        )

    # Refresh demo marker timestamp/description after state exists.
    refreshed = demo_summary(config)
    refreshed["job_ids"] = job_ids
    refreshed["clock"] = build_clock().replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return refreshed


__all__ = ["build_demo_registry", "build_demo_workspace", "demo_summary"]
