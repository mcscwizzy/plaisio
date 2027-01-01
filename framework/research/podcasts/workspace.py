"""Read-only local workspace index shared by PRI6 backend services.

This module reads the existing PRI4 queue and PRI5 accepted checkpoints. It
never edits accepted checkpoints, queue history, CKL data, or public artifacts.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from .extraction_pipeline import ResearchExtractionPipeline
from .queue import QueueStore
from .security import safe_join
from .storage import resolve_state_root
from .validators import find_source, load_source_episodes

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_REGISTRY = ROOT / "framework" / "research" / "podcasts" / "sources.json"


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


class ResearchWorkspace:
    """Deterministic read access to private queue state and source metadata."""

    def __init__(
        self,
        *,
        root: Path | str = ROOT,
        state_dir: Path | str | None = None,
        registry_path: Path | str | None = None,
        clock: Any = None,
    ) -> None:
        self.root = Path(root).resolve()
        self.state_root = resolve_state_root(state_dir, root=self.root)
        self.registry_path = Path(registry_path).resolve() if registry_path else DEFAULT_REGISTRY
        self.clock = clock
        self.queue = QueueStore(self.state_root, root=self.root, clock=self.clock, dry_run=False)
        self.pipeline = ResearchExtractionPipeline(
            root=self.root,
            state_dir=self.state_root,
            clock=self.clock,
        )

    def load_registry(self) -> dict[str, Any]:
        payload = _read_json(self.registry_path)
        if isinstance(payload, Mapping):
            return dict(payload)
        return {"schema_version": "1.0", "registry_revision": 1, "sources": []}

    def source_record(self, source_id: str) -> dict[str, Any] | None:
        row = self.queue.get_source_row(str(source_id))
        if row is not None:
            try:
                stored = json.loads(row.get("source_json") or "{}")
            except ValueError:
                stored = None
            if isinstance(stored, Mapping) and stored.get("source_id") == source_id:
                return dict(stored)
        registry = self.load_registry()
        source = find_source(registry, source_id)
        if source is not None:
            return dict(source)
        return None

    def episodes_for_source(self, source_id: str) -> list[dict[str, Any]]:
        source = self.source_record(source_id)
        if source is None:
            return []
        episodes: dict[str, dict[str, Any]] = {}
        try:
            for episode in load_source_episodes(source, base_dir=self.root):
                if isinstance(episode, Mapping) and isinstance(episode.get("episode_id"), str):
                    episodes[str(episode["episode_id"])] = dict(episode)
        except Exception:
            pass
        # Queue job episodes carry the enriched normalized state used by PRI5.
        for job in self.queue.list_jobs(source_id=source_id):
            for row in self.queue.job_episodes(str(job.get("job_id"))):
                if row.get("episode_json"):
                    try:
                        episode = json.loads(row.get("episode_json") or "null")
                    except ValueError:
                        episode = None
                    if isinstance(episode, Mapping) and isinstance(episode.get("episode_id"), str):
                        episodes[str(episode["episode_id"])] = dict(episode)
        return [episodes[key] for key in sorted(episodes)]

    def episode_record(self, source_id: str, episode_id: str) -> dict[str, Any] | None:
        for episode in self.episodes_for_source(source_id):
            if episode.get("episode_id") == episode_id:
                return episode
        return None

    def source_registry(self, source_id: str) -> dict[str, Any]:
        source = self.source_record(source_id)
        if source is None:
            return {"schema_version": "1.0", "registry_revision": 1, "sources": []}
        return {
            "schema_version": "1.0",
            "registry_revision": int(source.get("revision") or 1),
            "sources": [source],
        }

    def accepted_observation_records(
        self,
        *,
        source_id: str | None = None,
        job_id: str | None = None,
    ) -> list[dict[str, Any]]:
        return self.pipeline.accepted_observation_records(job_id=job_id, source_id=source_id)

    def observation_context(self, source_id: str, episode_id: str, job_id: str | None = None) -> dict[str, Any]:
        source = self.source_record(source_id) or {}
        episode = self.episode_record(source_id, episode_id)
        document = None
        if episode is not None and job_id:
            row = self.queue.get_episode(job_id, episode_id)
            if row is not None:
                doc_relpath = str(row.get("normalized_document_relpath") or "")
                if doc_relpath:
                    doc_path = safe_join(self.state_root, *doc_relpath.split("/"))
                    if doc_path.is_file():
                        document = _read_json(doc_path)
        return {
            "source": source,
            "episode": episode,
            "document": document if isinstance(document, Mapping) else None,
            "registry": {
                "schema_version": "1.0",
                "registry_revision": int(source.get("revision") or 1),
                "sources": [source] if source else [],
            },
        }


__all__ = ["DEFAULT_REGISTRY", "ROOT", "ResearchWorkspace"]
