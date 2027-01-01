"""Isolated local state, atomic checkpoints, cache manifest, and recovery.

All PRI3 state lives under one ignored operator-configured state root. Writes
use a temporary file in the same directory followed by ``os.replace`` so a
completed checkpoint or cache manifest is never a half-written file. Dry-run
mode is enforced here: write helpers raise if a caller attempts a write.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Iterable, Mapping

from .fingerprints import canonical_sha256, canonical_json, sha256_text
from .identifiers import is_valid_source_id
from .security import SecurityError, safe_join

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_STATE_SUBDIR = Path(".bhf-data") / "podcast-research"
ALLOWED_REPO_STATE_ROOTS = (
    Path(".bhf-data"),
    Path(".bhf-benchmark-evidence"),
)
CHECKPOINT_SCHEMA_VERSION = "1.0"
STATE_SCHEMA_VERSION = "1.0"
STAGES = ("discovery", "verification", "acquisition", "normalization")


def _now_iso(clock: Any = None) -> str:
    value = clock() if callable(clock) else datetime.now(timezone.utc)
    if isinstance(value, str):
        return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def resolve_state_root(
    state_dir: Path | str | None = None,
    *,
    root: Path | str = ROOT,
    env_var: str = "BHF_PODCAST_STATE_DIR",
) -> Path:
    """Resolve and validate the isolated local state root.

    The state root must be outside tracked repository paths. Inside a worktree,
    only the ignored ``.bhf-data`` and ``.bhf-benchmark-evidence`` roots are
    allowed. Operator-chosen private paths outside the repository are allowed.
    """

    repo_root = Path(root).resolve()
    if state_dir is None:
        env_value = os.environ.get(env_var)
        if env_value:
            raw = Path(env_value).expanduser()
        else:
            raw = repo_root / DEFAULT_STATE_SUBDIR
    else:
        raw = Path(state_dir).expanduser()
    if raw.is_symlink():
        raise SecurityError("STATE_PATH_UNSAFE", "State root must not be a symlink.")
    if not raw.is_absolute():
        raw = repo_root / raw
    candidate = raw.resolve()
    if candidate.is_symlink():
        raise SecurityError("STATE_PATH_UNSAFE", "State root must not be a symlink.")
    try:
        relative = candidate.relative_to(repo_root)
    except ValueError:
        return candidate
    if relative == Path("."):
        raise SecurityError("STATE_PATH_UNSAFE", "State root must not be the repository root.")
    allowed = False
    for allowed_root in ALLOWED_REPO_STATE_ROOTS:
        allowed_path = (repo_root / allowed_root).resolve()
        if candidate == allowed_path or candidate.is_relative_to(allowed_path):
            allowed = True
            break
    if not allowed:
        raise SecurityError(
            "STATE_PATH_UNSAFE",
            "State root inside the repository must be under .bhf-data or .bhf-benchmark-evidence.",
        )
    return candidate


def _dump_json_bytes(payload: Any) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Atomically replace a file using a same-directory temporary file."""

    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
    )
    temp_path = Path(temp_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except BaseException:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def atomic_write_json(path: Path, payload: Any) -> None:
    atomic_write_bytes(path, _dump_json_bytes(payload))


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def episode_key(episode_id: str) -> str:
    return sha256_text(str(episode_id))


class StateStore:
    def __init__(self, state_root: Path | str, *, dry_run: bool = False) -> None:
        self.root = Path(state_root).resolve()
        self.dry_run = bool(dry_run)
        self._checked_root = False

    def _ensure_writable(self) -> None:
        if self.dry_run:
            raise RuntimeError("Dry-run state store must not perform writes.")
        self.root.mkdir(parents=True, exist_ok=True)
        if self.root.is_symlink():
            raise SecurityError("STATE_PATH_UNSAFE", "State root must not be a symlink.")

    def _path(self, *parts: str) -> Path:
        return safe_join(self.root, *parts)

    def _source_id(self, source_id: str) -> str:
        if not is_valid_source_id(source_id):
            raise SecurityError("ID_FORMAT_INVALID", "Invalid source_id for state path.")
        return source_id

    # ------------------------------------------------------------------
    # Checkpoints

    def checkpoint_dir(self, source_id: str, stage: str, episode_id: str) -> Path:
        if stage not in STAGES:
            raise ValueError(f"Unknown stage: {stage}")
        return self._path(
            "checkpoints",
            self._source_id(source_id),
            stage,
            episode_key(episode_id),
        )

    def checkpoint_path(self, source_id: str, stage: str, episode_id: str, revision: int) -> Path:
        return self.checkpoint_dir(source_id, stage, episode_id) / f"r{int(revision):04d}.json"

    def list_checkpoint_records(
        self,
        source_id: str,
        stage: str | None = None,
        episode_id: str | None = None,
    ) -> list[dict[str, Any]]:
        stages = (stage,) if stage else STAGES
        records: list[dict[str, Any]] = []
        for current_stage in stages:
            if episode_id is not None:
                directory = self.checkpoint_dir(source_id, current_stage, episode_id)
                directories = [directory] if directory.is_dir() else []
            else:
                stage_root = self._path("checkpoints", self._source_id(source_id), current_stage)
                directories = [path for path in stage_root.rglob("*") if path.is_dir()] if stage_root.is_dir() else []
                directories = [path for path in directories if any(child.is_file() for child in path.glob("r*.json"))]
            for directory in directories:
                for path in sorted(directory.glob("r*.json")):
                    try:
                        payload = _read_json(path)
                    except (OSError, ValueError, UnicodeDecodeError):
                        continue
                    if isinstance(payload, Mapping) and payload.get("source_id") == source_id:
                        records.append(dict(payload))
        records.sort(key=lambda item: (str(item.get("stage")), str(item.get("episode_id")), int(item.get("revision") or 0)))
        return records

    def latest_checkpoint(
        self,
        source_id: str,
        stage: str,
        episode_id: str,
        *,
        status: str | None = None,
    ) -> dict[str, Any] | None:
        records = [
            record
            for record in self.list_checkpoint_records(source_id, stage, episode_id)
            if status is None or record.get("status") == status
        ]
        if not records:
            return None
        return max(records, key=lambda item: int(item.get("revision") or 0))

    def all_latest_checkpoints(
        self,
        source_id: str,
        stage: str,
        *,
        status: str | None = "complete",
    ) -> dict[str, dict[str, Any]]:
        latest: dict[str, dict[str, Any]] = {}
        for record in self.list_checkpoint_records(source_id, stage):
            if status is not None and record.get("status") != status:
                continue
            episode_id = str(record.get("episode_id"))
            current = latest.get(episode_id)
            if current is None or int(record.get("revision") or 0) > int(current.get("revision") or 0):
                latest[episode_id] = record
        return latest

    def write_checkpoint(self, checkpoint: Mapping[str, Any]) -> Path:
        self._ensure_writable()
        source_id = str(checkpoint["source_id"])
        stage = str(checkpoint["stage"])
        episode_id = str(checkpoint["episode_id"])
        revision = int(checkpoint["revision"])
        path = self.checkpoint_path(source_id, stage, episode_id, revision)
        atomic_write_json(path, dict(checkpoint))
        return path

    def checkpoint_plan(
        self,
        source_id: str,
        stage: str,
        episode_id: str,
        input_fingerprint: str,
    ) -> dict[str, Any]:
        """Return revision/retry/skip decisions for an input fingerprint."""

        latest = self.latest_checkpoint(source_id, stage, episode_id)
        if latest is None:
            return {
                "skip": False,
                "revision": 1,
                "attempts": [],
                "existing": None,
                "same_fingerprint": False,
            }
        same = latest.get("input_fingerprint") == input_fingerprint
        if same:
            return {
                "skip": latest.get("status") == "complete",
                "revision": int(latest.get("revision") or 1),
                "attempts": list(latest.get("attempts") or []),
                "existing": latest,
                "same_fingerprint": True,
            }
        return {
            "skip": False,
            "revision": int(latest.get("revision") or 0) + 1,
            "attempts": [],
            "existing": latest,
            "same_fingerprint": False,
        }

    # ------------------------------------------------------------------
    # Cache manifest and blobs

    def cache_manifest_path(self, source_id: str) -> Path:
        return self._path("cache", self._source_id(source_id), "manifest.json")

    def cache_blob_path(self, source_id: str, checksum: str) -> Path:
        if not isinstance(checksum, str) or len(checksum) != 64 or any(ch not in "0123456789abcdef" for ch in checksum):
            raise SecurityError("ID_FORMAT_INVALID", "Cache checksum must be lowercase SHA-256 hex.")
        return self._path("cache", self._source_id(source_id), "blobs", f"{checksum}.bin")

    def load_cache_manifest(self, source_id: str) -> dict[str, Any]:
        path = self.cache_manifest_path(source_id)
        if not path.is_file():
            return {
                "schema_version": STATE_SCHEMA_VERSION,
                "source_id": source_id,
                "entries": [],
            }
        payload = _read_json(path)
        if not isinstance(payload, dict) or not isinstance(payload.get("entries"), list):
            raise ValueError("Cache manifest is malformed.")
        return payload

    def save_cache_manifest(self, source_id: str, manifest: Mapping[str, Any]) -> Path:
        self._ensure_writable()
        path = self.cache_manifest_path(source_id)
        payload = dict(manifest)
        entries = payload.get("entries")
        if isinstance(entries, list):
            payload["entries"] = sorted(
                (dict(entry) for entry in entries),
                key=lambda item: (str(item.get("episode_id") or ""), str(item.get("entry_id") or "")),
            )
        atomic_write_json(path, payload)
        return path

    def write_cache_blob(self, source_id: str, checksum: str, data: bytes) -> Path:
        self._ensure_writable()
        path = self.cache_blob_path(source_id, checksum)
        if path.is_file() and path.read_bytes() == data:
            return path
        atomic_write_bytes(path, data)
        return path

    # ------------------------------------------------------------------
    # Normalized transcript documents

    def normalized_path(self, source_id: str, episode_id: str, document_sha256: str) -> Path:
        if len(document_sha256) != 64 or any(ch not in "0123456789abcdef" for ch in document_sha256):
            raise SecurityError("ID_FORMAT_INVALID", "Normalized document hash must be SHA-256 hex.")
        return self._path(
            "normalized",
            self._source_id(source_id),
            episode_key(episode_id),
            f"{document_sha256}.json",
        )

    def write_normalized(self, source_id: str, episode_id: str, document_sha256: str, document: Mapping[str, Any]) -> Path:
        self._ensure_writable()
        path = self.normalized_path(source_id, episode_id, document_sha256)
        if path.is_file():
            existing = _read_json(path)
            if existing == document:
                return path
        atomic_write_json(path, dict(document))
        return path

    def read_normalized(self, source_id: str, episode_id: str, document_sha256: str) -> dict[str, Any]:
        return _read_json(self.normalized_path(source_id, episode_id, document_sha256))

    def list_normalized_documents(self, source_id: str) -> list[Path]:
        root = self._path("normalized", self._source_id(source_id))
        if not root.is_dir():
            return []
        return sorted(path for path in root.rglob("*.json") if path.is_file())

    # ------------------------------------------------------------------
    # Run state (paused/error)

    def run_state_path(self, source_id: str) -> Path:
        return self._path("run-state", f"{self._source_id(source_id)}.json")

    def load_run_state(self, source_id: str) -> dict[str, Any] | None:
        path = self.run_state_path(source_id)
        if not path.is_file():
            return None
        try:
            payload = _read_json(path)
        except (OSError, ValueError, UnicodeDecodeError):
            return None
        return dict(payload) if isinstance(payload, Mapping) else None

    def save_run_state(self, source_id: str, state: Mapping[str, Any]) -> Path:
        self._ensure_writable()
        path = self.run_state_path(source_id)
        atomic_write_json(path, dict(state))
        return path

    def clear_run_state(self, source_id: str) -> None:
        self._ensure_writable()
        path = self.run_state_path(source_id)
        path.unlink(missing_ok=True)

    # ------------------------------------------------------------------
    # Temp-file recovery and status

    def temp_files(self) -> list[Path]:
        if not self.root.is_dir():
            return []
        return sorted(path for path in self.root.rglob("*.tmp") if path.is_file())

    def temp_file_relative_names(self) -> list[str]:
        names = []
        for path in self.temp_files():
            try:
                names.append(path.relative_to(self.root).as_posix())
            except ValueError:
                names.append(path.name)
        return names

    def recover_temp_files(self) -> list[str]:
        """Move leftover temporary files to quarantine; never accept them."""

        if self.dry_run:
            return self.temp_file_relative_names()
        self._ensure_writable()
        moved: list[str] = []
        for path in self.temp_files():
            try:
                relative = path.relative_to(self.root)
            except ValueError:
                continue
            target_parts = ["quarantine", "temps"] + list(relative.parts[:-1]) + [relative.name + ".partial"]
            target = safe_join(self.root, *target_parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(path, target)
            moved.append(relative.as_posix())
        return moved

    def list_sources(self) -> list[str]:
        candidates: set[str] = set()
        if not self.root.is_dir():
            return []
        for relative in (("run-state",), ("cache",), ("checkpoints",), ("normalized",)):
            directory = self.root / relative[0]
            if not directory.is_dir():
                continue
            if relative[0] == "run-state":
                for path in directory.glob("*.json"):
                    candidate = path.stem
                    if is_valid_source_id(candidate):
                        candidates.add(candidate)
            else:
                for path in directory.iterdir():
                    if path.is_dir() and is_valid_source_id(path.name):
                        candidates.add(path.name)
        return sorted(candidates)

    def status_summary(self, source_id: str) -> dict[str, Any]:
        records = self.list_checkpoint_records(source_id)
        stage_summary: dict[str, Any] = {}
        for stage in STAGES:
            stage_records = [record for record in records if record.get("stage") == stage]
            statuses: dict[str, int] = {}
            episodes: dict[str, int] = {}
            for record in stage_records:
                status = str(record.get("status") or "unknown")
                statuses[status] = statuses.get(status, 0) + 1
                episode_id = str(record.get("episode_id"))
                episodes[episode_id] = max(episodes.get(episode_id, 0), int(record.get("revision") or 0))
            stage_summary[stage] = {
                "checkpoint_count": len(stage_records),
                "episode_count": len(episodes),
                "latest_revision_by_episode": episodes,
                "statuses": statuses,
            }
        manifest = self.load_cache_manifest(source_id)
        run_state = self.load_run_state(source_id)
        return {
            "schema_version": STATE_SCHEMA_VERSION,
            "source_id": source_id,
            "state_root": str(self.root),
            "run_state": run_state,
            "paused": bool(run_state and run_state.get("status") == "paused"),
            "stages": stage_summary,
            "cache": {
                "entry_count": len(manifest.get("entries") or []),
                "entries": [
                    {
                        "entry_id": entry.get("entry_id"),
                        "episode_id": entry.get("episode_id"),
                        "checksum_sha256": entry.get("checksum_sha256"),
                        "origin_url": entry.get("origin_url"),
                        "byte_size": entry.get("byte_size"),
                    }
                    for entry in manifest.get("entries") or []
                    if isinstance(entry, Mapping)
                ],
            },
            "normalized_document_count": len(self.list_normalized_documents(source_id)),
            "temp_files": self.temp_file_relative_names(),
        }

    def cache_manifest_entry(self, manifest: Mapping[str, Any], episode_id: str, checksum: str | None = None) -> dict[str, Any] | None:
        matches = []
        for entry in manifest.get("entries") or []:
            if not isinstance(entry, Mapping):
                continue
            if entry.get("episode_id") != episode_id:
                continue
            if checksum is not None and entry.get("checksum_sha256") != checksum:
                continue
            matches.append(dict(entry))
        if not matches:
            return None
        return matches[-1]


def checkpoint_result_hash(payload: Any) -> str:
    return canonical_sha256(payload)


def checkpoint_canonical_payload(checkpoint: Mapping[str, Any]) -> str:
    return canonical_json(checkpoint)


__all__ = [
    "ALLOWED_REPO_STATE_ROOTS",
    "CHECKPOINT_SCHEMA_VERSION",
    "DEFAULT_STATE_SUBDIR",
    "ROOT",
    "STAGES",
    "STATE_SCHEMA_VERSION",
    "StateStore",
    "atomic_write_bytes",
    "atomic_write_json",
    "checkpoint_canonical_payload",
    "checkpoint_result_hash",
    "episode_key",
    "resolve_state_root",
]
