"""Authorized local Git publication workflow for the private Research Console.

The workflow only publishes verified, currently eligible publication artifacts
to explicitly allowlisted public artifact paths. Every action group (branch
creation, commit, push, draft pull request) requires an operator session, a
same-origin CSRF-protected form, a named operator identity, and explicit
confirmation. Git and GitHub CLI tools run with argument lists (never a shell),
use the operator's existing local authentication, and are never given or asked
to store credentials. Protected branches (`preview`, `master`, `main`) are never
pushed to, pull requests always target `preview` as drafts, and merge or
production deployment actions do not exist.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from typing import Any, Mapping

from framework.research.podcasts import ResearchBackend
from framework.research.podcasts.identifiers import is_valid_source_id
from framework.research.podcasts.storage import atomic_write_bytes

from .security import (
    CREDENTIAL_VALUE_PATTERNS,
    redact_text,
    resolve_within_root,
    safe_filename,
    safe_relative_path,
)

PUBLIC_ARTIFACT_ROOT = "bhf_web/data/podcast-publication"
PROTECTED_BRANCHES = frozenset({"master", "preview", "main"})
PR_BASE_BRANCH = "preview"
DEFAULT_BRANCH_PREFIX = "research-console/publication-"
BRANCH_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._/-]{0,119}$")
ALLOWED_PUBLIC_SUFFIXES = (".public.json", ".manifest.json")
FORBIDDEN_PATH_FRAGMENTS = (
    ".bhf-data",
    ".bhf-benchmark-evidence",
    "tools/research_console",
    "transcripts",
    "transcript-cache",
    "normalized",
    "checkpoints",
    "backups",
    "quarantine",
    "prompts",
    "inbox",
    "console/",
    "state/",
    "session_tokens",
    "session_secret",
    "demo-workspace",
    "private",
    "secret",
    "credential",
)
FORBIDDEN_EXTENSIONS = (
    ".sqlite",
    ".sqlite-wal",
    ".sqlite-shm",
    ".sqlite-journal",
    ".db",
    ".bak",
    ".backup",
    ".log",
    ".tmp",
    ".env",
    ".pem",
    ".key",
    ".p12",
    ".pyc",
)
MAX_ARTIFACT_BYTES = 8_000_000
MAX_DIFF_CHARS = 24_000
MAX_GIT_OUTPUT_CHARS = 4_000
DEFAULT_GIT_TIMEOUT_SECONDS = 60


class GitWorkflowError(Exception):
    """Structured error for the authorized Git publication workflow."""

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


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _confirmed(form: Mapping[str, Any]) -> bool:
    return str(form.get("confirm") or "").strip().lower() in {"yes", "on", "true", "1"}


def _operator_identity(form: Mapping[str, Any]) -> str:
    value = str(form.get("operator_id") or "").strip()
    if not value:
        raise GitWorkflowError("OPERATOR_ID_REQUIRED", "Enter your operator identity before running a Git action.")
    if len(value) > 120 or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value):
        raise GitWorkflowError("OPERATOR_ID_INVALID", "Operator identity is invalid.")
    return value


def _require_confirmation(form: Mapping[str, Any], action_label: str) -> None:
    if not _confirmed(form):
        raise GitWorkflowError(
            "CONFIRMATION_REQUIRED",
            f"{action_label} requires explicit confirmation.",
        )


def validate_branch_name(value: Any, *, require_publication_prefix: bool = True) -> str:
    """Validate an allowed feature branch name; reject protected branches."""

    if not isinstance(value, str) or not value.strip():
        raise GitWorkflowError("GIT_BRANCH_REQUIRED", "A branch name is required.")
    branch = value.strip()
    if branch in PROTECTED_BRANCHES:
        raise GitWorkflowError(
            "GIT_PROTECTED_BRANCH",
            "The console never pushes to or commits on protected branches.",
            branch=branch,
            protected_branches=sorted(PROTECTED_BRANCHES),
        )
    if (
        len(branch) > 120
        or not BRANCH_PATTERN.fullmatch(branch)
        or ".." in branch
        or "//" in branch
        or branch.startswith(("-", "/", "."))
        or branch.endswith(("/", ".", ".lock"))
        or "@{" in branch
        or any(part in {"master", "preview", "main"} for part in branch.split("/"))
    ):
        raise GitWorkflowError("GIT_BRANCH_INVALID", "Branch name is not a safe feature branch name.", branch=branch)
    if require_publication_prefix and not branch.startswith(DEFAULT_BRANCH_PREFIX):
        raise GitWorkflowError(
            "GIT_BRANCH_PREFIX_REQUIRED",
            f"Publication branches must start with '{DEFAULT_BRANCH_PREFIX}'.",
            branch=branch,
        )
    return branch


def validate_public_artifact_path(value: Any) -> str:
    """Validate an allowlisted public artifact path inside the repository."""

    path = safe_relative_path(value, field="public_artifact_path")
    lowered = path.lower()
    if not path.startswith(PUBLIC_ARTIFACT_ROOT + "/"):
        raise GitWorkflowError(
            "GIT_PATH_NOT_ALLOWED",
            f"Only artifacts under '{PUBLIC_ARTIFACT_ROOT}/' may be published by the console.",
            path=path,
        )
    if any(fragment in lowered for fragment in FORBIDDEN_PATH_FRAGMENTS):
        raise GitWorkflowError("GIT_PATH_DISALLOWED", "Private or sensitive paths are never published.", path=path)
    if lowered.endswith(FORBIDDEN_EXTENSIONS) or not lowered.endswith(ALLOWED_PUBLIC_SUFFIXES):
        raise GitWorkflowError(
            "GIT_PATH_DISALLOWED",
            "Only verified .public.json and .manifest.json publication artifacts may be published.",
            path=path,
        )
    return path


def validate_message(value: Any, *, field: str, required: bool = True, limit: int = 500) -> str:
    if value is None or str(value).strip() == "":
        if required:
            raise GitWorkflowError("GIT_MESSAGE_REQUIRED", f"{field} is required.")
        return ""
    text = str(value).replace("\r\n", "\n").strip()
    if len(text) > limit:
        raise GitWorkflowError("GIT_MESSAGE_TOO_LONG", f"{field} must be at most {limit} characters.")
    if "\x00" in text or any(ord(ch) < 0x20 and ch not in {"\n", "\t"} for ch in text):
        raise GitWorkflowError("GIT_MESSAGE_INVALID", f"{field} contains control characters.")
    if field in {"Commit message", "Pull request title"} and "\n" in text:
        raise GitWorkflowError("GIT_MESSAGE_INVALID", f"{field} must be a single line.")
    return text


def sanitize_tool_output(value: Any) -> str:
    text = redact_text(value, limit=MAX_GIT_OUTPUT_CHARS)
    for secret_fragment in ("Authorization:", "token=", "password=", "x-access-token"):
        if secret_fragment.lower() in text.lower():
            text = re.sub(
                rf"{re.escape(secret_fragment)}[^\s]*",
                "[redacted]",
                text,
                flags=re.IGNORECASE,
            )
    return text


def parse_porcelain_status(output: str) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    for raw_line in str(output or "").splitlines():
        if not raw_line.strip():
            continue
        if len(raw_line) < 4:
            raise GitWorkflowError("GIT_STATUS_UNPARSEABLE", "Git status output could not be parsed safely.")
        code = raw_line[:2]
        path_text = raw_line[3:].strip()
        if " -> " in path_text:
            path_text = path_text.split(" -> ", 1)[1].strip()
        if path_text.startswith('"') and path_text.endswith('"') and len(path_text) >= 2:
            path_text = path_text[1:-1]
        entries.append({"code": code, "path": path_text})
    return entries


class GitWorkflowService:
    """Compose verified publication artifacts with explicit local Git actions."""

    def __init__(self, config: Any, *, console_store: Any = None) -> None:
        self.config = config
        self.root = Path(config.root).resolve()
        self.state_root = Path(config.state_dir).resolve()
        self.repo_root = Path(config.git_repo_root).resolve()
        self.worktree_root = self.state_root / "git-worktrees"
        self.console_store = console_store

    # ------------------------------------------------------------------
    # Store, logging, and tool execution

    def _store(self) -> Any:
        if self.console_store is not None:
            return self.console_store
        from .store import ConsoleStore

        return ConsoleStore(self.state_root, clock=self.config.clock)

    def _record(
        self,
        *,
        actor: str,
        role: str,
        action: str,
        source_id: str,
        outcome: str = "ok",
        details: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self._store().record_action(
            actor=actor,
            role=role,
            action=action,
            target_type="source",
            target_id=source_id,
            outcome=outcome,
            details=dict(details or {}),
        )

    def _record_failure(
        self,
        *,
        actor: str,
        role: str,
        action: str,
        source_id: str,
        exc: BaseException,
    ) -> None:
        try:
            self._record(
                actor=actor,
                role=role,
                action=action,
                source_id=source_id,
                outcome="rejected",
                details={
                    "error_code": getattr(exc, "code", type(exc).__name__),
                    "message": str(getattr(exc, "message", str(exc)))[:300],
                },
            )
        except Exception:
            pass

    def _run_tool(
        self,
        argv: list[str],
        *,
        cwd: Path,
        failure_code: str,
        timeout: int = DEFAULT_GIT_TIMEOUT_SECONDS,
    ) -> subprocess.CompletedProcess[str]:
        if not cwd.is_dir():
            raise GitWorkflowError("GIT_CWD_MISSING", "The local repository or worktree directory is missing.")
        try:
            return subprocess.run(
                argv,
                cwd=str(cwd),
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                shell=False,
            )
        except FileNotFoundError as exc:
            raise GitWorkflowError(
                failure_code,
                "The configured local executable is not available.",
                executable=argv[0],
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise GitWorkflowError(
                failure_code,
                "The local Git or GitHub command timed out.",
                executable=argv[0],
                timeout_seconds=timeout,
            ) from exc
        except OSError as exc:
            raise GitWorkflowError(
                failure_code,
                "The local Git or GitHub command could not start.",
                executable=argv[0],
                error=type(exc).__name__,
            ) from exc

    def _git(self, args: list[str], *, cwd: Path | None = None, failure_code: str = "GIT_COMMAND_FAILED") -> subprocess.CompletedProcess[str]:
        argv = [str(self.config.git_binary), "-C", str(cwd or self.repo_root), *args]
        return self._run_tool(argv, cwd=cwd or self.repo_root, failure_code=failure_code)

    def _gh(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        return self._run_tool(
            [str(self.config.gh_binary), *args],
            cwd=self.repo_root,
            failure_code="GIT_GH_COMMAND_FAILED",
        )

    # ------------------------------------------------------------------
    # Source, output, and artifact resolution

    def _load_registry(self) -> dict[str, Any]:
        try:
            payload = json.loads(Path(self.config.registry_path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise GitWorkflowError(
                "GIT_REGISTRY_UNAVAILABLE",
                "The private draft registry could not be read.",
                error=type(exc).__name__,
            ) from exc
        if not isinstance(payload, dict):
            raise GitWorkflowError("GIT_REGISTRY_INVALID", "The private draft registry must be a JSON object.")
        return payload

    def _registry_sources(self) -> list[dict[str, Any]]:
        registry = self._load_registry()
        sources: list[dict[str, Any]] = []
        for source in registry.get("sources") or []:
            if not isinstance(source, Mapping):
                continue
            source_id = str(source.get("source_id") or "")
            if not is_valid_source_id(source_id):
                continue
            podcast = source.get("podcast") if isinstance(source.get("podcast"), Mapping) else {}
            publication = source.get("publication") if isinstance(source.get("publication"), Mapping) else {}
            sources.append(
                {
                    "source_id": source_id,
                    "name": str(podcast.get("name") or source_id),
                    "allowed_channels": [
                        str(channel)
                        for channel in (publication.get("allowed_channels") or [])
                        if isinstance(channel, str)
                    ],
                }
            )
        return sources

    def _source_channels(self, source_id: str) -> list[str]:
        for item in self._registry_sources():
            if item["source_id"] == source_id:
                return list(item["allowed_channels"])
        raise GitWorkflowError("GIT_SOURCE_UNKNOWN", "Unknown publication source.", source_id=source_id, status_code=404)

    def _resolve_output_dir(self, source_id: str, raw_output_dir: str = "") -> Path:
        if not is_valid_source_id(source_id):
            raise GitWorkflowError("GIT_SOURCE_UNKNOWN", "Unknown publication source.", source_id=source_id, status_code=404)
        text = str(raw_output_dir or "").strip()
        if not text:
            candidate = self.state_root / "publication" / source_id
        else:
            raw_path = Path(text).expanduser()
            if not raw_path.is_absolute():
                raw_path = self.state_root / raw_path
            candidate = Path(os.path.abspath(raw_path))
        if not candidate.is_relative_to(self.state_root):
            raise GitWorkflowError(
                "GIT_OUTPUT_DIR_UNSAFE",
                "Publication output must stay under the isolated private console state root.",
                output_dir=text,
            )
        current = self.state_root
        for part in candidate.relative_to(self.state_root).parts:
            current = current / part
            if current.is_symlink():
                raise GitWorkflowError(
                    "GIT_OUTPUT_DIR_UNSAFE",
                    "Publication output must not traverse symlinks.",
                    output_dir=text,
                )
        return candidate

    def _resolve_repo_path(self, relative: str) -> Path:
        validated = validate_public_artifact_path(relative)
        try:
            return resolve_within_root(
                self.repo_root,
                *validated.split("/"),
                reject_symlink=True,
                error_code="GIT_SYMLINK_UNSAFE",
            )
        except Exception as exc:
            raise GitWorkflowError(
                "GIT_SYMLINK_UNSAFE",
                "The target public artifact path escapes the repository or traverses a symlink.",
                path=validated,
            ) from exc

    @staticmethod
    def _read_artifact_file(path: Path, label: str) -> bytes:
        if path.is_symlink():
            raise GitWorkflowError("GIT_ARTIFACT_SYMLINK", "Publication artifacts must not be symlinks.", artifact=label)
        if not path.is_file():
            raise GitWorkflowError(
                "GIT_ARTIFACT_MISSING",
                "A verified publication artifact is required before Git publication.",
                artifact=label,
            )
        size = path.stat().st_size
        if size > MAX_ARTIFACT_BYTES:
            raise GitWorkflowError(
                "GIT_ARTIFACT_TOO_LARGE",
                "Publication artifact exceeds the console Git workflow size limit.",
                artifact=label,
                bytes=size,
            )
        try:
            return path.read_bytes()
        except OSError as exc:
            raise GitWorkflowError(
                "GIT_ARTIFACT_UNREADABLE",
                "Publication artifact could not be read.",
                artifact=label,
                error=type(exc).__name__,
            ) from exc

    def _scan_private_content(self, data: bytes, *, label: str) -> None:
        text = data.decode("utf-8", errors="replace")
        secrets = [
            str(value)
            for value in (
                getattr(self.config, "operator_token", ""),
                getattr(self.config, "reviewer_token", ""),
                getattr(self.config, "session_secret", ""),
            )
            if isinstance(value, str) and len(value) >= 8
        ]
        for secret in secrets:
            if secret in text:
                raise GitWorkflowError(
                    "GIT_ARTIFACT_PRIVATE_CONTENT",
                    "A publication artifact contains a local session credential or secret; publication is refused.",
                    artifact=label,
                )
        for private_path in (str(self.state_root), str(self.root), str(self.repo_root)):
            if private_path and private_path in text:
                raise GitWorkflowError(
                    "GIT_ARTIFACT_PRIVATE_CONTENT",
                    "A publication artifact contains a local filesystem path; publication is refused.",
                    artifact=label,
                )
        for pattern in CREDENTIAL_VALUE_PATTERNS:
            if pattern.search(text):
                raise GitWorkflowError(
                    "GIT_ARTIFACT_PRIVATE_CONTENT",
                    "A publication artifact contains credential-like content; publication is refused.",
                    artifact=label,
                )

    def _target_paths(self, source_id: str, artifact_name: str, manifest_name: str) -> tuple[str, str]:
        safe_filename(artifact_name, field="artifact filename")
        safe_filename(manifest_name, field="manifest filename")
        artifact_rel = validate_public_artifact_path(f"{PUBLIC_ARTIFACT_ROOT}/{source_id}/{artifact_name}")
        manifest_rel = validate_public_artifact_path(f"{PUBLIC_ARTIFACT_ROOT}/{source_id}/{manifest_name}")
        return artifact_rel, manifest_rel

    def resolve_verified_artifacts(
        self,
        source_id: str,
        *,
        channel: str = "",
        output_dir: str = "",
    ) -> dict[str, Any]:
        """Verify artifact hashes and current publication eligibility."""

        source_id = str(source_id or "").strip()
        if not is_valid_source_id(source_id):
            raise GitWorkflowError("GIT_SOURCE_UNKNOWN", "Unknown publication source.", source_id=source_id, status_code=404)
        channels = self._source_channels(source_id)
        chosen_channel = str(channel or "").strip()
        if not chosen_channel:
            chosen_channel = next((item for item in channels if item != "draft_only"), channels[0] if channels else "")
        if channels and chosen_channel not in channels:
            raise GitWorkflowError(
                "GIT_CHANNEL_NOT_ALLOWED",
                "Requested publication channel is not allowed by the source policy.",
                channel=chosen_channel,
                allowed_channels=channels,
            )
        directory = self._resolve_output_dir(source_id, output_dir)
        artifact_name = f"{source_id}.public.json"
        manifest_name = f"{source_id}.manifest.json"
        artifact_path = directory / artifact_name
        manifest_path = directory / manifest_name
        artifact_bytes = self._read_artifact_file(artifact_path, artifact_name)
        manifest_bytes = self._read_artifact_file(manifest_path, manifest_name)
        self._scan_private_content(artifact_bytes, label=artifact_name)
        self._scan_private_content(manifest_bytes, label=manifest_name)
        backend = ResearchBackend(
            root=self.root,
            state_dir=self.state_root,
            registry_path=self.config.registry_path,
            clock=self.config.clock,
        )
        actual_artifact_sha = _sha256(artifact_bytes)
        actual_manifest_sha = _sha256(manifest_bytes)
        # Check current publication eligibility before verifying the saved bytes
        # so revoked rights or stale review decisions report a clear eligibility
        # block instead of only a hash mismatch.
        preview = backend.preview_publication(source_id, channel=chosen_channel)
        if preview.get("blocked") or not preview.get("eligible_observation_ids"):
            raise GitWorkflowError(
                "GIT_ARTIFACT_NOT_ELIGIBLE",
                "Current publication eligibility is blocked; resolve review or rights blockers before Git publication.",
                source_id=source_id,
                channel=chosen_channel,
                reason_codes=list(preview.get("reason_codes") or []),
            )
        verification = backend.verify_publication(
            source_id,
            output_dir=str(directory),
            channel=chosen_channel,
        )
        if not verification.get("verified"):
            raise GitWorkflowError(
                "GIT_ARTIFACT_UNVERIFIED",
                "Publication artifact verification failed; regenerate and verify the artifact before Git publication.",
                source_id=source_id,
                channel=chosen_channel,
                reason_codes=list(verification.get("reason_codes") or []),
                errors=list(verification.get("errors") or [])[:10],
            )
        if (
            verification.get("artifact_sha256") != actual_artifact_sha
            or verification.get("manifest_sha256") != actual_manifest_sha
        ):
            raise GitWorkflowError(
                "GIT_ARTIFACT_STALE",
                "Publication artifact hashes do not match the verification result.",
                source_id=source_id,
                channel=chosen_channel,
            )
        if (
            preview.get("artifact_sha256") != actual_artifact_sha
            or preview.get("manifest_sha256") != actual_manifest_sha
        ):
            raise GitWorkflowError(
                "GIT_ARTIFACT_STALE",
                "The local publication artifact is stale compared with current review, rights, and publication inputs. Regenerate and verify it.",
                source_id=source_id,
                channel=chosen_channel,
                expected_artifact_sha256=preview.get("artifact_sha256"),
                expected_manifest_sha256=preview.get("manifest_sha256"),
            )
        artifact_rel, manifest_rel = self._target_paths(source_id, artifact_name, manifest_name)
        return {
            "source_id": source_id,
            "channel": chosen_channel,
            "channels": channels,
            "output_dir": str(directory),
            "artifact": {
                "name": artifact_name,
                "relpath": artifact_rel,
                "sha256": actual_artifact_sha,
                "bytes": len(artifact_bytes),
                "data": artifact_bytes,
            },
            "manifest": {
                "name": manifest_name,
                "relpath": manifest_rel,
                "sha256": actual_manifest_sha,
                "bytes": len(manifest_bytes),
                "data": manifest_bytes,
            },
            "verification": {
                "verified": True,
                "artifact_sha256": actual_artifact_sha,
                "manifest_sha256": actual_manifest_sha,
                "artifact_version": verification.get("artifact_version"),
            },
            "eligibility": {
                "included_count": len(preview.get("eligible_observation_ids") or []),
                "blocked_count": preview.get("blocked_count", 0),
                "artifact_version": preview.get("artifact_version"),
            },
        }

    # ------------------------------------------------------------------
    # Preview

    def _diff_for_file(self, relative: str, old_bytes: bytes | None, new_bytes: bytes) -> str:
        old_text = "" if old_bytes is None else old_bytes.decode("utf-8", errors="replace")
        new_text = new_bytes.decode("utf-8", errors="replace")
        old_lines = old_text.splitlines(keepends=True)
        new_lines = new_text.splitlines(keepends=True)
        fromfile = "/dev/null" if old_bytes is None else f"a/{relative}"
        diff = "".join(
            difflib.unified_diff(
                old_lines,
                new_lines,
                fromfile=fromfile,
                tofile=f"b/{relative}",
                n=3,
            )
        )
        if len(diff) > MAX_DIFF_CHARS:
            return diff[:MAX_DIFF_CHARS] + "\n… diff truncated for display …\n"
        return diff

    def preview(
        self,
        source_id: str,
        *,
        channel: str = "",
        output_dir: str = "",
    ) -> dict[str, Any]:
        resolved = self.resolve_verified_artifacts(source_id, channel=channel, output_dir=output_dir)
        files: list[dict[str, Any]] = []
        combined_diffs: list[str] = []
        changed = False
        for kind in ("artifact", "manifest"):
            item = resolved[kind]
            relative = item["relpath"]
            target = self._resolve_repo_path(relative)
            old_bytes: bytes | None = None
            if target.is_symlink():
                raise GitWorkflowError("GIT_SYMLINK_UNSAFE", "Target public artifact must not be a symlink.", path=relative)
            if target.exists():
                if not target.is_file():
                    raise GitWorkflowError("GIT_TARGET_NOT_FILE", "Target public artifact path is not a regular file.", path=relative)
                if target.stat().st_size > MAX_ARTIFACT_BYTES:
                    raise GitWorkflowError("GIT_TARGET_TOO_LARGE", "Existing target artifact exceeds the size limit.", path=relative)
                old_bytes = target.read_bytes()
            new_bytes: bytes = item["data"]
            old_sha = _sha256(old_bytes) if old_bytes is not None else None
            new_sha = item["sha256"]
            if old_sha == new_sha:
                status = "unchanged"
            elif old_bytes is None:
                status = "added"
                changed = True
            else:
                status = "modified"
                changed = True
            diff_text = "" if status == "unchanged" else self._diff_for_file(relative, old_bytes, new_bytes)
            files.append(
                {
                    "kind": kind,
                    "path": relative,
                    "status": status,
                    "old_sha256": old_sha,
                    "new_sha256": new_sha,
                    "bytes": len(new_bytes),
                    "diff": diff_text,
                }
            )
            if diff_text:
                combined_diffs.append(diff_text)
        artifact_sha = resolved["artifact"]["sha256"]
        branch_name = f"{DEFAULT_BRANCH_PREFIX}{resolved['source_id']}-{artifact_sha[:12]}"
        worktree_name = branch_name.replace("/", "-")
        worktree_path = self.worktree_root / worktree_name
        commit_message = f"Add verified publication artifact for {resolved['source_id']}"
        pr_title = f"Add verified publication artifact for {resolved['source_id']}"
        pr_body = "\n".join(
            [
                f"Source: {resolved['source_id']}",
                f"Channel: {resolved['channel']}",
                f"Artifact SHA-256: {resolved['artifact']['sha256']}",
                f"Manifest SHA-256: {resolved['manifest']['sha256']}",
                "",
                "Generated by the private local PLAISIO Research Console from verified, human-reviewed, eligible observations.",
                "This pull request targets preview as a draft. It does not merge, promote, or deploy.",
            ]
        )
        return {
            **resolved,
            "files": files,
            "diff": "\n".join(combined_diffs)[:MAX_DIFF_CHARS],
            "changed": changed,
            "branch_name": branch_name,
            "worktree_name": worktree_name,
            "worktree_path": str(worktree_path),
            "worktree_relpath": f"git-worktrees/{worktree_name}",
            "commit_message_default": commit_message,
            "pr": {
                "base": PR_BASE_BRANCH,
                "draft": True,
                "head": branch_name,
                "title_default": pr_title,
                "body_default": pr_body,
                "merge_allowed": False,
            },
            "protected_branches": sorted(PROTECTED_BRANCHES),
            "allowlist_root": PUBLIC_ARTIFACT_ROOT,
            "tooling": {
                "git_binary": str(self.config.git_binary),
                "gh_binary": str(self.config.gh_binary),
                "shell": False,
                "credentials_stored": False,
                "auth_source": "existing local Git and GitHub authentication only",
            },
        }

    # ------------------------------------------------------------------
    # Candidate artifacts and operation history

    def candidate_artifacts(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for source in self._registry_sources():
            source_id = source["source_id"]
            directory = self.state_root / "publication" / source_id
            artifact_path = directory / f"{source_id}.public.json"
            manifest_path = directory / f"{source_id}.manifest.json"
            row: dict[str, Any] = {
                "source_id": source_id,
                "name": source["name"],
                "allowed_channels": source["allowed_channels"],
                "output_dir": str(directory),
                "artifact_present": artifact_path.is_file() and not artifact_path.is_symlink(),
                "manifest_present": manifest_path.is_file() and not manifest_path.is_symlink(),
                "verified": False,
                "verification_error": None,
                "channel": "",
                "artifact_sha256": None,
                "manifest_sha256": None,
            }
            if not (row["artifact_present"] and row["manifest_present"]):
                rows.append(row)
                continue
            channels = source["allowed_channels"] or [""]
            preferred = next((item for item in channels if item and item != "draft_only"), channels[0])
            row["channel"] = preferred
            try:
                resolved = self.resolve_verified_artifacts(source_id, channel=preferred, output_dir=str(directory))
                row["verified"] = True
                row["artifact_sha256"] = resolved["artifact"]["sha256"]
                row["manifest_sha256"] = resolved["manifest"]["sha256"]
            except GitWorkflowError as exc:
                row["verification_error"] = exc.code
            rows.append(row)
        return rows

    def operations(self, *, limit: int = 100) -> list[dict[str, Any]]:
        actions = self._store().list_actions(limit=500)
        rows: list[dict[str, Any]] = []
        for action in actions:
            name = str(action.get("action") or "")
            if not name.startswith("git_"):
                continue
            details = action.get("details") or {}
            rows.append(
                {
                    "event_id": action.get("event_id"),
                    "timestamp": action.get("timestamp"),
                    "actor": action.get("actor"),
                    "role": action.get("role"),
                    "action": name,
                    "outcome": action.get("outcome"),
                    "source_id": action.get("target_id"),
                    "branch": details.get("branch"),
                    "commit_sha": details.get("commit_sha"),
                    "pr_url": details.get("pr_url"),
                    "error_code": details.get("error_code"),
                    "summary": self._operation_summary(name, details, action.get("outcome")),
                }
            )
            if len(rows) >= limit:
                break
        return rows

    @staticmethod
    def _operation_summary(action: str, details: Mapping[str, Any], outcome: Any) -> str:
        if outcome != "ok":
            return f"rejected: {details.get('error_code') or 'error'}"
        if action == "git_branch_created":
            return f"branch {details.get('branch')}"
        if action == "git_commit_created":
            return f"commit {str(details.get('commit_sha') or '')[:12]} on {details.get('branch')}"
        if action == "git_branch_pushed":
            return f"pushed {details.get('branch')} to origin"
        if action == "git_pr_opened":
            return f"draft PR {details.get('pr_url')}"
        return str(details.get("message") or "")

    def _committed_branch(self, branch: str) -> bool:
        for operation in self.operations(limit=500):
            if operation["action"] == "git_commit_created" and operation["outcome"] == "ok" and operation["branch"] == branch:
                return True
        return False

    def _pushed_branch(self, branch: str) -> bool:
        for operation in self.operations(limit=500):
            if operation["action"] == "git_branch_pushed" and operation["outcome"] == "ok" and operation["branch"] == branch:
                return True
        return False

    def _worktree_path_for_branch(self, branch: str) -> Path:
        validated = validate_branch_name(branch)
        worktree = self.worktree_root / validated.replace("/", "-")
        if not worktree.is_relative_to(self.worktree_root):
            raise GitWorkflowError("GIT_WORKTREE_UNSAFE", "Worktree path is outside the private console state root.")
        for candidate in (self.worktree_root, worktree):
            if candidate.is_symlink():
                raise GitWorkflowError("GIT_WORKTREE_UNSAFE", "Git worktree paths must not be symlinks.")
        if not worktree.is_dir():
            raise GitWorkflowError(
                "GIT_WORKTREE_MISSING",
                "Create the dedicated publication branch/worktree first.",
                branch=validated,
            )
        return worktree

    # ------------------------------------------------------------------
    # Authorized actions

    def create_branch(self, form: Mapping[str, Any], *, actor: str, role: str) -> dict[str, Any]:
        source_id = str(form.get("source_id") or "").strip()
        try:
            operator_id = _operator_identity(form)
            _require_confirmation(form, "Creating a dedicated publication branch")
            preview = self.preview(
                source_id,
                channel=str(form.get("channel") or "").strip(),
                output_dir=str(form.get("output_dir") or "").strip(),
            )
            requested_branch = str(form.get("branch_name") or "").strip() or preview["branch_name"]
            branch = validate_branch_name(requested_branch)
            if not preview.get("changed"):
                raise GitWorkflowError(
                    "GIT_NO_CHANGES",
                    "The verified artifact already matches the target public artifact path; there are no file changes to publish.",
                )
            if self.repo_root.is_symlink():
                raise GitWorkflowError("GIT_REPO_UNSAFE", "Git repository root must not be a symlink.")
            self.worktree_root.mkdir(parents=True, exist_ok=True)
            if self.worktree_root.is_symlink():
                raise GitWorkflowError("GIT_WORKTREE_UNSAFE", "Worktree root must not be a symlink.")
            worktree = self.worktree_root / branch.replace("/", "-")
            if worktree.exists() or worktree.is_symlink():
                raise GitWorkflowError(
                    "GIT_WORKTREE_EXISTS",
                    "A worktree for this publication branch already exists.",
                    branch=branch,
                )
            existing = self._git(["rev-parse", "--verify", f"refs/heads/{branch}"], failure_code="GIT_BRANCH_CHECK_FAILED")
            if existing.returncode == 0:
                raise GitWorkflowError("GIT_BRANCH_EXISTS", "The publication branch already exists.", branch=branch)
            completed = self._git(
                ["worktree", "add", "-b", branch, str(worktree), "HEAD"],
                failure_code="GIT_BRANCH_CREATE_FAILED",
            )
            if completed.returncode != 0:
                raise GitWorkflowError(
                    "GIT_BRANCH_CREATE_FAILED",
                    "Could not create the dedicated publication branch/worktree.",
                    branch=branch,
                    output=sanitize_tool_output((completed.stderr or completed.stdout or "").strip()),
                )
            if not worktree.is_dir() or worktree.is_symlink():
                raise GitWorkflowError(
                    "GIT_WORKTREE_MISSING",
                    "Git reported branch creation but the worktree directory is missing.",
                    branch=branch,
                )
            result = {
                "source_id": source_id,
                "channel": preview["channel"],
                "branch": branch,
                "worktree_name": branch.replace("/", "-"),
                "worktree_relpath": f"git-worktrees/{branch.replace('/', '-')}",
                "artifact_sha256": preview["artifact"]["sha256"],
                "manifest_sha256": preview["manifest"]["sha256"],
                "operator_id": operator_id,
            }
            self._record(
                actor=operator_id,
                role=role,
                action="git_branch_created",
                source_id=source_id,
                details=result,
            )
            return result
        except GitWorkflowError as exc:
            self._record_failure(
                actor=str(form.get("operator_id") or actor or "local-operator"),
                role=role,
                action="git_branch_created",
                source_id=source_id,
                exc=exc,
            )
            raise

    def stage_public_artifacts(
        self,
        *,
        preview: Mapping[str, Any],
        worktree: Path,
        approved_paths: list[str],
    ) -> list[dict[str, Any]]:
        allowlist = set(approved_paths)
        for entry in preview["files"]:
            relative = validate_public_artifact_path(entry["path"])
            if relative not in allowlist:
                raise GitWorkflowError("GIT_PATH_DISALLOWED", "Staged path is outside the approved artifact set.", path=relative)
            target = resolve_within_root(
                worktree,
                *relative.split("/"),
                reject_symlink=True,
                error_code="GIT_STAGE_PATH_UNSAFE",
            )
            if entry["status"] == "unchanged":
                continue
            data = preview["artifact"]["data"] if entry["kind"] == "artifact" else preview["manifest"]["data"]
            if _sha256(data) != entry["new_sha256"]:
                raise GitWorkflowError("GIT_ARTIFACT_STALE", "Artifact bytes changed before staging.", path=relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_symlink():
                raise GitWorkflowError("GIT_SYMLINK_UNSAFE", "Target path must not be a symlink.", path=relative)
            atomic_write_bytes(target, data)
        changed_paths = [entry["path"] for entry in preview["files"] if entry["status"] != "unchanged"]
        if not changed_paths:
            raise GitWorkflowError("GIT_NO_CHANGES", "No verified artifact file changes are available to stage.")
        completed = self._git(
            ["add", "--", *changed_paths],
            cwd=worktree,
            failure_code="GIT_STAGE_FAILED",
        )
        if completed.returncode != 0:
            raise GitWorkflowError(
                "GIT_STAGE_FAILED",
                "Could not stage the approved public artifacts.",
                output=sanitize_tool_output((completed.stderr or completed.stdout or "").strip()),
            )
        return preview["files"]

    def _check_status(self, worktree: Path, *, allowed_paths: set[str], require_staged: bool) -> list[dict[str, str]]:
        completed = self._git(["status", "--porcelain"], cwd=worktree, failure_code="GIT_STATUS_FAILED")
        if completed.returncode != 0:
            raise GitWorkflowError(
                "GIT_STATUS_FAILED",
                "Could not inspect the publication worktree status.",
                output=sanitize_tool_output((completed.stderr or completed.stdout or "").strip()),
            )
        entries = parse_porcelain_status(completed.stdout)
        disallowed: list[str] = []
        staged: list[str] = []
        for entry in entries:
            path = entry["path"]
            if path not in allowed_paths:
                disallowed.append(path)
                continue
            code = entry["code"]
            if len(code) == 2 and code[0] not in {" ", "?"}:
                staged.append(path)
        if disallowed:
            raise GitWorkflowError(
                "GIT_DISALLOWED_FILES",
                "The publication worktree contains files outside the explicitly approved public artifact allowlist.",
                files=disallowed[:20],
            )
        if require_staged and not staged:
            raise GitWorkflowError(
                "GIT_NO_STAGED_CHANGES",
                "No approved public artifact changes are staged in the publication worktree.",
            )
        if require_staged and any(entry["code"] == "??" for entry in entries):
            raise GitWorkflowError(
                "GIT_DISALLOWED_FILES",
                "Untracked files are not allowed in the publication worktree.",
            )
        return entries

    def commit(self, form: Mapping[str, Any], *, actor: str, role: str) -> dict[str, Any]:
        source_id = str(form.get("source_id") or "").strip()
        try:
            operator_id = _operator_identity(form)
            _require_confirmation(form, "Creating a publication commit")
            message = validate_message(form.get("commit_message"), field="Commit message", required=True, limit=240)
            branch = validate_branch_name(str(form.get("branch_name") or "").strip())
            preview = self.preview(
                source_id,
                channel=str(form.get("channel") or "").strip(),
                output_dir=str(form.get("output_dir") or "").strip(),
            )
            if not preview.get("changed"):
                raise GitWorkflowError("GIT_NO_CHANGES", "No verified artifact file changes are available to commit.")
            worktree = self._worktree_path_for_branch(branch)
            for entry in preview["files"]:
                if not entry["path"].startswith(PUBLIC_ARTIFACT_ROOT + "/"):
                    raise GitWorkflowError("GIT_PATH_DISALLOWED", "Staged path is outside the public artifact allowlist.", path=entry["path"])
            approved_paths = [entry["path"] for entry in preview["files"] if entry["status"] != "unchanged"]
            self.stage_public_artifacts(preview=preview, worktree=worktree, approved_paths=[entry["path"] for entry in preview["files"]])
            self._check_status(worktree, allowed_paths=set(entry["path"] for entry in preview["files"]), require_staged=True)
            diff_check = self._git(
                ["diff", "--cached", "--check"],
                cwd=worktree,
                failure_code="GIT_DIFF_CHECK_FAILED",
            )
            if diff_check.returncode != 0:
                raise GitWorkflowError(
                    "GIT_DIFF_CHECK_FAILED",
                    "git diff --check reported whitespace or conflict errors; commit refused.",
                    output=sanitize_tool_output((diff_check.stdout or diff_check.stderr or "").strip()),
                )
            committed = self._git(["commit", "-m", message], cwd=worktree, failure_code="GIT_COMMIT_FAILED")
            if committed.returncode != 0:
                raise GitWorkflowError(
                    "GIT_COMMIT_FAILED",
                    "Could not create the publication commit.",
                    output=sanitize_tool_output((committed.stderr or committed.stdout or "").strip()),
                )
            head = self._git(["rev-parse", "HEAD"], cwd=worktree, failure_code="GIT_COMMIT_FAILED")
            commit_sha = head.stdout.strip().splitlines()[0].strip() if head.returncode == 0 and head.stdout.strip() else None
            result = {
                "source_id": source_id,
                "channel": preview["channel"],
                "branch": branch,
                "commit_sha": commit_sha,
                "message": message,
                "files": approved_paths,
                "file_count": len(approved_paths),
                "artifact_sha256": preview["artifact"]["sha256"],
                "manifest_sha256": preview["manifest"]["sha256"],
                "operator_id": operator_id,
            }
            self._record(
                actor=operator_id,
                role=role,
                action="git_commit_created",
                source_id=source_id,
                details=result,
            )
            return result
        except GitWorkflowError as exc:
            self._record_failure(
                actor=str(form.get("operator_id") or actor or "local-operator"),
                role=role,
                action="git_commit_created",
                source_id=source_id,
                exc=exc,
            )
            raise

    def push(self, form: Mapping[str, Any], *, actor: str, role: str) -> dict[str, Any]:
        source_id = str(form.get("source_id") or "").strip() or "publication"
        try:
            operator_id = _operator_identity(form)
            _require_confirmation(form, "Pushing the publication feature branch")
            branch = validate_branch_name(str(form.get("branch_name") or "").strip())
            if not self._committed_branch(branch):
                raise GitWorkflowError(
                    "GIT_COMMIT_REQUIRED",
                    "Create the confirmed publication commit before pushing the feature branch.",
                    branch=branch,
                )
            worktree = self._worktree_path_for_branch(branch)
            status = self._git(["status", "--porcelain"], cwd=worktree, failure_code="GIT_STATUS_FAILED")
            if status.returncode != 0:
                raise GitWorkflowError(
                    "GIT_STATUS_FAILED",
                    "Could not inspect the publication worktree status before push.",
                    output=sanitize_tool_output((status.stderr or status.stdout or "").strip()),
                )
            entries = parse_porcelain_status(status.stdout)
            if entries:
                raise GitWorkflowError(
                    "GIT_UNCOMMITTED_CHANGES",
                    "Commit approved public artifacts before pushing the publication branch.",
                    files=[entry["path"] for entry in entries][:20],
                )
            pushed = self._git(
                ["push", "-u", "origin", branch],
                cwd=worktree,
                failure_code="GIT_PUSH_FAILED",
            )
            if pushed.returncode != 0:
                raise GitWorkflowError(
                    "GIT_PUSH_FAILED",
                    "Could not push the publication feature branch. Use existing local Git authentication.",
                    branch=branch,
                    output=sanitize_tool_output((pushed.stderr or pushed.stdout or "").strip()),
                )
            result = {
                "source_id": source_id,
                "branch": branch,
                "remote": "origin",
                "operator_id": operator_id,
                "protected_branch_blocked": False,
            }
            self._record(
                actor=operator_id,
                role=role,
                action="git_branch_pushed",
                source_id=source_id,
                details=result,
            )
            return result
        except GitWorkflowError as exc:
            self._record_failure(
                actor=str(form.get("operator_id") or actor or "local-operator"),
                role=role,
                action="git_branch_pushed",
                source_id=source_id,
                exc=exc,
            )
            raise

    def open_draft_pr(self, form: Mapping[str, Any], *, actor: str, role: str) -> dict[str, Any]:
        source_id = str(form.get("source_id") or "").strip() or "publication"
        try:
            operator_id = _operator_identity(form)
            _require_confirmation(form, "Opening a draft pull request")
            branch = validate_branch_name(str(form.get("branch_name") or "").strip())
            title = validate_message(form.get("pr_title"), field="Pull request title", required=True, limit=200)
            body = validate_message(form.get("pr_body"), field="Pull request body", required=False, limit=4000)
            if not self._pushed_branch(branch):
                raise GitWorkflowError(
                    "GIT_PUSH_REQUIRED",
                    "Push the publication feature branch before opening a draft pull request.",
                    branch=branch,
                )
            base = str(form.get("base") or PR_BASE_BRANCH).strip() or PR_BASE_BRANCH
            if base != PR_BASE_BRANCH:
                raise GitWorkflowError(
                    "GIT_PR_BASE_NOT_ALLOWED",
                    "Draft publication pull requests must target the 'preview' branch.",
                    base=base,
                )
            completed = self._gh(
                [
                    "pr",
                    "create",
                    "--base",
                    PR_BASE_BRANCH,
                    "--head",
                    branch,
                    "--draft",
                    "--title",
                    title,
                    "--body",
                    body,
                ]
            )
            if completed.returncode != 0:
                raise GitWorkflowError(
                    "GIT_PR_CREATE_FAILED",
                    "Could not open the draft pull request. Use existing local GitHub authentication.",
                    branch=branch,
                    output=sanitize_tool_output((completed.stderr or completed.stdout or "").strip()),
                )
            url = ""
            for line in (completed.stdout or "").splitlines():
                candidate = line.strip()
                if re.match(r"^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/pull/\d+$", candidate):
                    url = candidate
                    break
            if not url:
                raise GitWorkflowError(
                    "GIT_PR_URL_MISSING",
                    "The GitHub CLI did not return a draft pull request URL.",
                    output=sanitize_tool_output((completed.stdout or completed.stderr or "").strip()),
                )
            result = {
                "source_id": source_id,
                "branch": branch,
                "base": PR_BASE_BRANCH,
                "draft": True,
                "pr_url": url,
                "title": title,
                "operator_id": operator_id,
                "merge_allowed": False,
            }
            self._record(
                actor=operator_id,
                role=role,
                action="git_pr_opened",
                source_id=source_id,
                details=result,
            )
            return result
        except GitWorkflowError as exc:
            self._record_failure(
                actor=str(form.get("operator_id") or actor or "local-operator"),
                role=role,
                action="git_pr_opened",
                source_id=source_id,
                exc=exc,
            )
            raise

    def view(
        self,
        *,
        source_id: str = "",
        channel: str = "",
        output_dir: str = "",
        verify_requested: bool = False,
    ) -> dict[str, Any]:
        sources = self._registry_sources()
        candidates = self.candidate_artifacts()
        selected_source = source_id.strip() or next(
            (item["source_id"] for item in candidates if item.get("verified")),
            sources[0]["source_id"] if sources else "",
        )
        selected_candidate = next((item for item in candidates if item["source_id"] == selected_source), None)
        chosen_channel = channel.strip() or (selected_candidate or {}).get("channel") or ""
        preview: dict[str, Any] | None = None
        preview_error: dict[str, Any] | None = None
        if selected_source:
            try:
                preview = self.preview(selected_source, channel=chosen_channel, output_dir=output_dir)
            except GitWorkflowError as exc:
                preview_error = exc.as_dict()
        operations = self.operations(limit=100)
        worktrees: list[dict[str, Any]] = []
        if self.worktree_root.is_dir() and not self.worktree_root.is_symlink():
            for entry in sorted(self.worktree_root.iterdir(), key=lambda item: item.name):
                if entry.is_symlink() or not entry.is_dir():
                    continue
                worktrees.append(
                    {
                        "name": entry.name,
                        "exists": True,
                        "branch_guess": entry.name.replace("-", "/", 1) if entry.name.startswith("research-console-") else entry.name,
                    }
                )
        return {
            "sources": sources,
            "candidates": candidates,
            "selected_source_id": selected_source,
            "selected_channel": chosen_channel,
            "output_dir": output_dir,
            "preview": preview,
            "preview_error": preview_error,
            "operations": operations,
            "pr_url": next((item["pr_url"] for item in operations if item.get("pr_url")), None),
            "worktrees": worktrees,
            "public_artifact_root": PUBLIC_ARTIFACT_ROOT,
            "protected_branches": sorted(PROTECTED_BRANCHES),
            "pr_base": PR_BASE_BRANCH,
            "git_repo_display": str(self.repo_root.name),
            "git_binary": str(self.config.git_binary),
            "gh_binary": str(self.config.gh_binary),
            "allowlisted_prefixes": [PUBLIC_ARTIFACT_ROOT + "/"],
            "verify_requested": bool(verify_requested),
        }


__all__ = [
    "DEFAULT_BRANCH_PREFIX",
    "GitWorkflowError",
    "GitWorkflowService",
    "PR_BASE_BRANCH",
    "PROTECTED_BRANCHES",
    "PUBLIC_ARTIFACT_ROOT",
    "parse_porcelain_status",
    "sanitize_tool_output",
    "validate_branch_name",
    "validate_message",
    "validate_public_artifact_path",
]
