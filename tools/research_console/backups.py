"""Consistent local backup, verify, and restore for Research Console state.

SQLite databases are captured with the SQLite online backup API. File-based
checkpoints, prompts, inbox, queue artifacts, and console configuration/registry
JSON are copied with SHA-256 checksums in a manifest. The normalized transcript
cache is excluded by default and restored only when the backup includes it.
Session tokens and the signing secret are never copied into backups.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
from typing import Any, Mapping

from framework.research.podcasts.storage import atomic_write_json

BACKUP_SCHEMA_VERSION = 1
SQLITE_DB_FILENAMES = ("queue.sqlite", "review.sqlite", "console.sqlite")
INCLUDED_STATE_DIRS = ("checkpoints", "prompts", "inbox", "queue")
CONSOLE_CONFIG_FILENAMES = ("registry.json", "settings.json", "demo-workspace.json")
EXCLUDED_CONSOLE_FILES = {"session_tokens.json", "session_secret.txt"}
BACKUP_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")


class BackupError(Exception):
    """Structured backup/restore error."""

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


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_relpath(relative: str) -> Path:
    if not isinstance(relative, str) or not relative.strip():
        raise BackupError("BACKUP_MANIFEST_INVALID", "Backup manifest contains an empty file path.")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in relative) or "\\" in relative or relative.startswith("/"):
        raise BackupError("BACKUP_MANIFEST_INVALID", "Backup manifest contains an unsafe file path.", path=relative[:120])
    parts = relative.split("/")
    if any(part in {"", ".", ".."} or len(part) > 200 for part in parts):
        raise BackupError("BACKUP_MANIFEST_INVALID", "Backup manifest contains an unsafe file path.", path=relative[:120])
    candidate = Path(relative)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise BackupError("BACKUP_MANIFEST_INVALID", "Backup manifest contains an unsafe file path.", path=relative[:120])
    return candidate


def _replace_path(source: Path | str, target: Path | str) -> None:
    """Single replace hook used by restore so tests can simulate interruption."""

    os.replace(source, target)


def _validate_backup_id(backup_id: str) -> str:
    if not isinstance(backup_id, str) or not BACKUP_ID_PATTERN.match(backup_id):
        raise BackupError("BACKUP_ID_INVALID", "Backup identifier is not valid.", backup_id=backup_id)
    return backup_id


class BackupService:
    """Create, verify, list, and restore isolated private console state backups."""

    def __init__(self, config: Any) -> None:
        self.config = config
        self.state_root = Path(config.state_dir).resolve()
        self.backup_dir = Path(config.backup_dir).resolve()
        if self.backup_dir != self.state_root / "backups" and self.state_root not in self.backup_dir.parents:
            raise BackupError("BACKUP_PATH_UNSAFE", "Backup directory must stay inside the isolated console state root.")
        self.backup_dir.mkdir(parents=True, exist_ok=True)

    @property
    def manifest_name(self) -> str:
        return "manifest.json"

    def _backup_path(self, backup_id: str) -> Path:
        validated = _validate_backup_id(backup_id)
        path = (self.backup_dir / validated).resolve()
        if path.parent != self.backup_dir:
            raise BackupError("BACKUP_ID_INVALID", "Backup identifier escapes the backup directory.")
        return path

    @staticmethod
    def _copy_sqlite_snapshot(source: Path, destination: Path) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        source_connection = sqlite3.connect(str(source), timeout=30, isolation_level=None)
        try:
            source_connection.execute("PRAGMA busy_timeout=30000")
            destination_connection = sqlite3.connect(str(destination), timeout=30, isolation_level=None)
            try:
                source_connection.backup(destination_connection)
                destination_connection.execute("PRAGMA journal_mode=DELETE")
                integrity = destination_connection.execute("PRAGMA integrity_check").fetchone()
                if not integrity or str(integrity[0]).lower() != "ok":
                    raise BackupError(
                        "BACKUP_SQLITE_INTEGRITY_FAILED",
                        "SQLite snapshot failed integrity validation.",
                        database=source.name,
                        result=str(integrity[0]) if integrity else "unknown",
                    )
            finally:
                destination_connection.close()
        finally:
            source_connection.close()

    def _collect_files(self, staging_files: Path, *, include_transcript_cache: bool) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        state_files_dir = Path("state")

        def add_file(source: Path, relative: Path, category: str) -> None:
            if source.is_symlink():
                raise BackupError("BACKUP_SYMLINK_NOT_ALLOWED", "Backups do not follow symlinks.", path=str(relative))
            if not source.is_file():
                return
            destination = staging_files / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            entries.append(
                {
                    "path": relative.as_posix(),
                    "sha256": _sha256_file(destination),
                    "bytes": destination.stat().st_size,
                    "category": category,
                }
            )

        for filename in SQLITE_DB_FILENAMES:
            source = self.state_root / filename
            if source.exists():
                relative = Path("state") / filename
                destination = staging_files / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                self._copy_sqlite_snapshot(source, destination)
                entries.append(
                    {
                        "path": relative.as_posix(),
                        "sha256": _sha256_file(destination),
                        "bytes": destination.stat().st_size,
                        "category": "database",
                    }
                )

        for dirname in INCLUDED_STATE_DIRS:
            source_dir = self.state_root / dirname
            if source_dir.is_symlink():
                raise BackupError("BACKUP_SYMLINK_NOT_ALLOWED", "Backups do not follow symlinks.", path=dirname)
            if not source_dir.exists() or not source_dir.is_dir():
                continue
            for source in sorted(source_dir.rglob("*")):
                if source.is_dir():
                    continue
                if source.name.endswith(("-wal", "-shm", ".tmp")):
                    continue
                add_file(source, state_files_dir / dirname / source.relative_to(source_dir), dirname)

        if include_transcript_cache:
            source_dir = self.state_root / "normalized"
            if source_dir.is_symlink():
                raise BackupError("BACKUP_SYMLINK_NOT_ALLOWED", "Backups do not follow symlinks.", path="normalized")
            if source_dir.exists() and source_dir.is_dir():
                for source in sorted(source_dir.rglob("*")):
                    if source.is_dir():
                        continue
                    add_file(source, state_files_dir / "normalized" / source.relative_to(source_dir), "normalized")

        console_dir = Path(self.config.console_dir)
        for filename in CONSOLE_CONFIG_FILENAMES:
            source = console_dir / filename
            if source.is_symlink():
                raise BackupError("BACKUP_SYMLINK_NOT_ALLOWED", "Backups do not follow symlinks.", path=f"state/console/{filename}")
            if source.exists() and source.is_file():
                add_file(source, state_files_dir / "console" / filename, "console_config")

        return sorted(entries, key=lambda item: item["path"])

    def create_backup(
        self,
        *,
        include_transcript_cache: bool = False,
        created_by: str = "operator",
    ) -> dict[str, Any]:
        timestamp = datetime.now(timezone.utc)
        backup_id = f"backup-{timestamp.strftime('%Y%m%dT%H%M%SZ')}-{secrets.token_hex(3)}"
        final_dir = self._backup_path(backup_id)
        if final_dir.exists():
            raise BackupError("BACKUP_ALREADY_EXISTS", "A backup with this identifier already exists.", backup_id=backup_id)
        staging_dir = self.backup_dir / f".{backup_id}.tmp"
        if staging_dir.exists():
            shutil.rmtree(staging_dir)
        staging_dir.mkdir(parents=True)
        files_dir = staging_dir / "files"
        files_dir.mkdir()
        try:
            entries = self._collect_files(files_dir, include_transcript_cache=include_transcript_cache)
            total_bytes = sum(int(item["bytes"]) for item in entries)
            manifest = {
                "schema_version": BACKUP_SCHEMA_VERSION,
                "backup_id": backup_id,
                "created_at": timestamp.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                "created_by": created_by,
                "include_transcript_cache": bool(include_transcript_cache),
                "included_state_dirs": list(INCLUDED_STATE_DIRS)
                + (["normalized"] if include_transcript_cache else []),
                "files": entries,
                "file_count": len(entries),
                "total_bytes": total_bytes,
            }
            manifest_path = staging_dir / "manifest.json"
            atomic_write_json(manifest_path, manifest)
            os.replace(staging_dir, final_dir)
        except BackupError:
            shutil.rmtree(staging_dir, ignore_errors=True)
            raise
        except Exception as exc:
            shutil.rmtree(staging_dir, ignore_errors=True)
            raise BackupError(
                "BACKUP_CREATE_FAILED",
                "Could not create a consistent backup.",
                error=type(exc).__name__,
                detail=str(exc)[:300],
            ) from exc
        manifest_sha256 = _sha256_file(final_dir / "manifest.json")
        return {
            "schema_version": BACKUP_SCHEMA_VERSION,
            "backup_id": backup_id,
            "created_at": manifest["created_at"],
            "created_by": created_by,
            "include_transcript_cache": bool(include_transcript_cache),
            "file_count": manifest["file_count"],
            "total_bytes": total_bytes,
            "manifest_sha256": manifest_sha256,
        }

    def read_manifest(self, backup_id: str) -> dict[str, Any]:
        directory = self._backup_path(backup_id)
        manifest_path = directory / self.manifest_name
        if not manifest_path.is_file():
            raise BackupError("BACKUP_NOT_FOUND", "Backup manifest was not found.", backup_id=backup_id)
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise BackupError("BACKUP_MANIFEST_INVALID", "Backup manifest is unreadable.", backup_id=backup_id) from exc
        if not isinstance(manifest, dict):
            raise BackupError("BACKUP_MANIFEST_INVALID", "Backup manifest must be an object.", backup_id=backup_id)
        return manifest

    def verify_backup(self, backup_id: str) -> dict[str, Any]:
        validated = _validate_backup_id(backup_id)
        directory = self._backup_path(validated)
        issues: list[dict[str, Any]] = []
        manifest_path = directory / self.manifest_name
        if not manifest_path.is_file():
            return {
                "valid": False,
                "backup_id": validated,
                "checksum_verified": False,
                "file_count": 0,
                "issues": [{"path": "manifest.json", "issue": "missing_manifest"}],
                "manifest_sha256": None,
            }
        manifest_sha256 = _sha256_file(manifest_path)
        try:
            manifest = self.read_manifest(validated)
        except BackupError as exc:
            return {
                "valid": False,
                "backup_id": validated,
                "checksum_verified": False,
                "file_count": 0,
                "issues": [{"path": "manifest.json", "issue": exc.code}],
                "manifest_sha256": manifest_sha256,
            }
        if manifest.get("schema_version") != BACKUP_SCHEMA_VERSION:
            issues.append({"path": "manifest.json", "issue": "unsupported_schema_version"})
        if manifest.get("backup_id") != validated:
            issues.append({"path": "manifest.json", "issue": "backup_id_mismatch"})
        files = manifest.get("files")
        if not isinstance(files, list):
            files = []
            issues.append({"path": "manifest.json", "issue": "files_not_array"})
        files_dir = directory / "files"
        if files_dir.is_symlink():
            return {
                "valid": False,
                "backup_id": validated,
                "checksum_verified": False,
                "file_count": len(files),
                "issues": [{"path": "files", "issue": "unsafe_symlink"}],
                "manifest_sha256": manifest_sha256,
            }
        verified_count = 0
        covered_paths: set[str] = set()
        for entry in files:
            if not isinstance(entry, Mapping):
                issues.append({"path": "manifest.json", "issue": "file_entry_invalid"})
                continue
            relative = str(entry.get("path") or "")
            expected_hash = entry.get("sha256")
            try:
                safe_relative = _safe_relpath(relative)
            except BackupError:
                issues.append({"path": relative, "issue": "unsafe_path"})
                continue
            covered_paths.add(safe_relative.as_posix())
            target = files_dir / safe_relative
            if target.is_symlink():
                issues.append({"path": relative, "issue": "unsafe_symlink"})
                continue
            if not target.is_file():
                issues.append({"path": relative, "issue": "missing_file"})
                continue
            actual_hash = _sha256_file(target)
            if not isinstance(expected_hash, str) or not hmac_compare(actual_hash, expected_hash):
                issues.append({"path": relative, "issue": "sha256_mismatch"})
                continue
            verified_count += 1
        if files_dir.is_dir():
            for item in sorted(files_dir.rglob("*")):
                if item.is_symlink():
                    relative = item.relative_to(files_dir).as_posix() if item.is_relative_to(files_dir) else str(item)
                    issues.append({"path": relative, "issue": "unsafe_symlink"})
                    continue
                if item.is_file():
                    relative = item.relative_to(files_dir).as_posix()
                    if relative not in covered_paths:
                        issues.append({"path": relative, "issue": "unexpected_file"})
        if manifest.get("file_count") != len(files):
            issues.append({"path": "manifest.json", "issue": "file_count_mismatch"})
        return {
            "valid": not issues,
            "backup_id": validated,
            "checksum_verified": not any(issue.get("issue") == "sha256_mismatch" for issue in issues),
            "file_count": len(files),
            "verified_file_count": verified_count,
            "total_bytes": manifest.get("total_bytes"),
            "created_at": manifest.get("created_at"),
            "created_by": manifest.get("created_by"),
            "include_transcript_cache": bool(manifest.get("include_transcript_cache")),
            "manifest_sha256": manifest_sha256,
            "issues": issues,
        }

    def list_backups(self) -> list[dict[str, Any]]:
        if not self.backup_dir.is_dir():
            return []
        rows: list[dict[str, Any]] = []
        for entry in sorted(self.backup_dir.iterdir(), key=lambda path: path.name, reverse=True):
            if entry.is_symlink() or not entry.is_dir() or entry.name.startswith("."):
                continue
            manifest_path = entry / self.manifest_name
            if not manifest_path.is_file():
                continue
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                rows.append(
                    {
                        "backup_id": entry.name,
                        "created_at": None,
                        "created_by": None,
                        "file_count": 0,
                        "total_bytes": 0,
                        "include_transcript_cache": False,
                        "manifest_sha256": _sha256_file(manifest_path),
                        "manifest_valid": False,
                    }
                )
                continue
            rows.append(
                {
                    "backup_id": str(manifest.get("backup_id") or entry.name),
                    "created_at": manifest.get("created_at"),
                    "created_by": manifest.get("created_by"),
                    "file_count": int(manifest.get("file_count") or 0),
                    "total_bytes": int(manifest.get("total_bytes") or 0),
                    "include_transcript_cache": bool(manifest.get("include_transcript_cache")),
                    "manifest_sha256": _sha256_file(manifest_path),
                    "manifest_valid": manifest.get("schema_version") == BACKUP_SCHEMA_VERSION,
                }
            )
        rows.sort(key=lambda item: (str(item.get("created_at") or ""), str(item.get("backup_id") or "")), reverse=True)
        return rows

    def restore_backup(
        self,
        backup_id: str,
        *,
        confirm: bool = False,
        dry_run: bool = False,
        restored_by: str = "operator",
    ) -> dict[str, Any]:
        validated = _validate_backup_id(backup_id)
        verification = self.verify_backup(validated)
        if not verification["valid"]:
            raise BackupError(
                "BACKUP_CHECKSUM_INVALID",
                "Backup verification failed; restore was refused.",
                backup_id=validated,
                issues=verification.get("issues", []),
            )
        manifest = self.read_manifest(validated)
        files = [entry for entry in manifest.get("files", []) if isinstance(entry, Mapping)]
        included_dirs = [str(item) for item in manifest.get("included_state_dirs", []) if isinstance(item, str)]
        include_transcript_cache = bool(manifest.get("include_transcript_cache"))
        plan = {
            "backup_id": validated,
            "checksum_verified": True,
            "file_count": len(files),
            "included_state_dirs": included_dirs,
            "include_transcript_cache": include_transcript_cache,
            "database_files": [str(entry["path"]) for entry in files if entry.get("category") == "database"],
            "console_files": [str(entry["path"]) for entry in files if entry.get("category") == "console_config"],
        }
        if dry_run:
            # Dry-run validates checksums and returns the plan without any writes.
            return {"restored": False, "dry_run": True, **plan}
        if not confirm:
            raise BackupError(
                "BACKUP_CONFIRMATION_REQUIRED",
                "Restoring a backup requires explicit confirmation and replaces current private console state.",
                backup_id=validated,
            )
        pre_restore = self.create_backup(include_transcript_cache=include_transcript_cache, created_by=f"{restored_by}:pre-restore")
        try:
            applied = self._apply_backup(validated)
        except BaseException as exc:
            rollback_ok = False
            rollback_error = None
            try:
                self._apply_backup(str(pre_restore["backup_id"]))
                rollback_ok = True
            except BaseException as rollback_exc:  # pragma: no cover - double fault path
                rollback_error = type(rollback_exc).__name__
            raise BackupError(
                "BACKUP_RESTORE_INTERRUPTED",
                "Restore did not complete; the console attempted automatic rollback from the pre-restore backup.",
                backup_id=validated,
                pre_restore_backup_id=pre_restore.get("backup_id"),
                rolled_back=rollback_ok,
                rollback_error=rollback_error,
                error=type(exc).__name__,
                detail=str(exc)[:300],
            ) from exc
        return {
            "restored": True,
            "dry_run": False,
            **plan,
            **applied,
            "pre_restore_backup_id": pre_restore["backup_id"],
            "restored_by": restored_by,
            "restored_at": _utc_now(),
        }

    def _apply_backup(self, backup_id: str) -> dict[str, Any]:
        """Apply a verified backup snapshot to private live state."""

        validated = _validate_backup_id(backup_id)
        manifest = self.read_manifest(validated)
        files = [entry for entry in manifest.get("files", []) if isinstance(entry, Mapping)]
        included_dirs = [str(item) for item in manifest.get("included_state_dirs", []) if isinstance(item, str)]
        include_transcript_cache = bool(manifest.get("include_transcript_cache"))
        backup_directory = self._backup_path(validated)
        files_dir = backup_directory / "files"
        if files_dir.is_symlink():
            raise BackupError("RESTORE_PATH_UNSAFE", "Backup files directory must not be a symlink.")
        staging_root = self.state_root / f".restore-{validated}-{secrets.token_hex(4)}"
        staging_root.mkdir(parents=True, exist_ok=False)
        try:
            for entry in files:
                relative = _safe_relpath(str(entry["path"]))
                source = files_dir / relative
                if source.is_symlink():
                    raise BackupError("RESTORE_PATH_UNSAFE", "Backup files must not be symlinks.", path=relative.as_posix())
                destination = staging_root / "files" / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)

            restored_databases: list[str] = []
            for filename in SQLITE_DB_FILENAMES:
                staged_db = staging_root / "files" / "state" / filename
                live_db = self.state_root / filename
                if not staged_db.is_file():
                    continue
                if live_db.is_symlink():
                    raise BackupError("RESTORE_PATH_UNSAFE", "Live database must not be a symlink.", path=filename)
                temporary = self.state_root / f".{filename}.restore-{secrets.token_hex(4)}.tmp"
                shutil.copy2(staged_db, temporary)
                try:
                    _replace_path(temporary, live_db)
                finally:
                    if temporary.exists():
                        temporary.unlink(missing_ok=True)
                for suffix in ("-wal", "-shm"):
                    sidecar = self.state_root / f"{filename}{suffix}"
                    if sidecar.exists():
                        sidecar.unlink()
                restored_databases.append(filename)

            restored_directories: list[str] = []
            for dirname in INCLUDED_STATE_DIRS + (("normalized",) if include_transcript_cache else ()):
                if dirname not in included_dirs and dirname != "normalized":
                    continue
                if dirname == "normalized" and not include_transcript_cache:
                    continue
                staged_dir = staging_root / "files" / "state" / dirname
                live_dir = self.state_root / dirname
                old_dir = self.state_root / f".{dirname}.restore-old-{secrets.token_hex(4)}"
                if live_dir.is_symlink():
                    raise BackupError("RESTORE_PATH_UNSAFE", "State directory must not be a symlink.", path=dirname)
                if live_dir.exists():
                    _replace_path(live_dir, old_dir)
                if staged_dir.is_dir():
                    _replace_path(staged_dir, live_dir)
                else:
                    live_dir.mkdir(parents=True, exist_ok=True)
                shutil.rmtree(old_dir, ignore_errors=True)
                restored_directories.append(dirname)

            restored_console_files: list[str] = []
            console_dir = Path(self.config.console_dir)
            if console_dir.is_symlink():
                raise BackupError("RESTORE_PATH_UNSAFE", "Console configuration directory must not be a symlink.")
            console_dir.mkdir(parents=True, exist_ok=True)
            for entry in files:
                if entry.get("category") != "console_config":
                    continue
                relative = _safe_relpath(str(entry["path"]))
                if relative.parts[:2] != ("state", "console") or len(relative.parts) != 3:
                    continue
                filename = relative.parts[2]
                if filename in EXCLUDED_CONSOLE_FILES or filename not in CONSOLE_CONFIG_FILENAMES:
                    continue
                staged_file = staging_root / "files" / relative
                live_file = console_dir / filename
                if live_file.is_symlink():
                    raise BackupError("RESTORE_PATH_UNSAFE", "Console config file must not be a symlink.", path=filename)
                temporary = console_dir / f".{filename}.restore-{secrets.token_hex(4)}.tmp"
                shutil.copy2(staged_file, temporary)
                try:
                    _replace_path(temporary, live_file)
                finally:
                    if temporary.exists():
                        temporary.unlink(missing_ok=True)
                restored_console_files.append(filename)
            return {
                "restored_databases": restored_databases,
                "restored_directories": restored_directories,
                "restored_console_files": restored_console_files,
            }
        finally:
            shutil.rmtree(staging_root, ignore_errors=True)


def hmac_compare(left: str, right: str) -> bool:
    import hmac

    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


__all__ = [
    "BACKUP_SCHEMA_VERSION",
    "BackupError",
    "BackupService",
    "CONSOLE_CONFIG_FILENAMES",
    "EXCLUDED_CONSOLE_FILES",
    "INCLUDED_STATE_DIRS",
    "SQLITE_DB_FILENAMES",
]
