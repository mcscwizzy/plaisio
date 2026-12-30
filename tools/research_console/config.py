"""Isolated local configuration for the private PLAISIO Research Console.

The console binds to loopback by default, keeps all private state under the
isolated ignored state root, and uses a private draft registry copied from the
tracked source registry. It never reads or writes public runtime data,
production databases, CKL data, or tracked source registry files.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import secrets
from typing import Any

from framework.research.podcasts.queue import (
    DEFAULT_BATCH_SIZE,
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_SESSION_BUDGET_MINUTES,
    MAX_SESSION_BUDGET_MINUTES,
    MIN_SESSION_BUDGET_MINUTES,
)
from framework.research.podcasts.prompts import PRI5_TEMPLATE_ID
from framework.research.podcasts.storage import atomic_write_json, resolve_state_root

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8790
DEFAULT_STATE_ENV = "BHF_RESEARCH_CONSOLE_STATE_DIR"
DEFAULT_OPERATOR_TOKEN_ENV = "BHF_RESEARCH_CONSOLE_OPERATOR_TOKEN"
DEFAULT_REVIEWER_TOKEN_ENV = "BHF_RESEARCH_CONSOLE_REVIEWER_TOKEN"
DEFAULT_SESSION_SECRET_ENV = "BHF_RESEARCH_CONSOLE_SESSION_SECRET"
DEFAULT_GIT_BINARY_ENV = "BHF_RESEARCH_CONSOLE_GIT_BINARY"
DEFAULT_GH_BINARY_ENV = "BHF_RESEARCH_CONSOLE_GH_BINARY"
DEFAULT_GIT_REPO_ENV = "BHF_RESEARCH_CONSOLE_GIT_REPO_ROOT"
DEFAULT_SETTINGS = {
    "worker": {
        "batch_size": DEFAULT_BATCH_SIZE,
        "session_budget_minutes": DEFAULT_SESSION_BUDGET_MINUTES,
        "max_attempts": DEFAULT_MAX_ATTEMPTS,
        "default_adapter": "freebuff-interactive",
        "default_template_id": PRI5_TEMPLATE_ID,
    }
}
TOKEN_FILENAME = "session_tokens.json"
SECRET_FILENAME = "session_secret.txt"
SETTINGS_FILENAME = "settings.json"
REGISTRY_FILENAME = "registry.json"
DEMO_MARKER_FILENAME = "demo-workspace.json"


class ConsoleConfigError(Exception):
    """Structured local console configuration error."""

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


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def is_loopback_host(host: str) -> bool:
    normalized = str(host or "").strip().strip("[]").lower()
    return normalized in {"127.0.0.1", "localhost", "::1"}


def validate_bind_host(host: str, *, allow_non_loopback: bool = False) -> str:
    if not isinstance(host, str) or not host.strip():
        raise ConsoleConfigError("CONSOLE_HOST_INVALID", "Bind host must be a non-empty string.")
    if not is_loopback_host(host) and not allow_non_loopback:
        raise ConsoleConfigError(
            "CONSOLE_NON_LOOPBACK_BIND_FORBIDDEN",
            "The Research Console binds to loopback by default. Pass --allow-non-loopback to bind another address explicitly.",
            host=host,
        )
    return host.strip()


def validate_port(port: int) -> int:
    if not isinstance(port, int) or isinstance(port, bool) or not (1 <= port <= 65535):
        raise ConsoleConfigError("CONSOLE_PORT_INVALID", "Port must be an integer between 1 and 65535.", port=port)
    return port


def _write_private_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, payload)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _write_private_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _resolve_tokens(
    console_dir: Path,
    operator_token: str | None,
    reviewer_token: str | None,
) -> tuple[str, str]:
    file_path = console_dir / TOKEN_FILENAME
    stored = _read_json(file_path) if file_path.is_file() else None
    stored_operator = stored.get("operator_token") if isinstance(stored, dict) else None
    stored_reviewer = stored.get("reviewer_token") if isinstance(stored, dict) else None
    operator_value = (
        operator_token
        or os.environ.get(DEFAULT_OPERATOR_TOKEN_ENV)
        or (stored_operator if isinstance(stored_operator, str) and stored_operator.strip() else None)
    )
    reviewer_value = (
        reviewer_token
        or os.environ.get(DEFAULT_REVIEWER_TOKEN_ENV)
        or (stored_reviewer if isinstance(stored_reviewer, str) and stored_reviewer.strip() else None)
    )
    created = False
    if not operator_value:
        operator_value = secrets.token_urlsafe(24)
        created = True
    if not reviewer_value:
        reviewer_value = secrets.token_urlsafe(24)
        created = True
    if created or not file_path.is_file():
        _write_private_json(
            file_path,
            {
                "schema_version": "1.0",
                "notes": "Local Research Console session tokens. Keep private; never commit or expose.",
                "operator_token": operator_value,
                "reviewer_token": reviewer_value,
            },
        )
    return operator_value, reviewer_value


def _resolve_session_secret(console_dir: Path, explicit: str | None = None) -> str:
    env_value = os.environ.get(DEFAULT_SESSION_SECRET_ENV)
    if explicit or env_value:
        return str(explicit or env_value)
    path = console_dir / SECRET_FILENAME
    if path.is_file():
        value = path.read_text(encoding="utf-8").strip()
        if value:
            return value
    value = secrets.token_urlsafe(32)
    _write_private_text(path, value)
    return value


@dataclass
class ConsoleConfig:
    root: Path
    state_dir: Path
    registry_path: Path
    publication_dir: Path
    backup_dir: Path
    console_dir: Path
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    operator_token: str = ""
    reviewer_token: str = ""
    session_secret: str = ""
    demo: bool = False
    clock: Any = None
    git_repo_root: Path = field(default_factory=lambda: ROOT)
    git_binary: str = "git"
    gh_binary: str = "gh"
    tracked_registry_path: Path = field(default_factory=lambda: ROOT / "framework/research/podcasts/sources.json")

    @property
    def settings_path(self) -> Path:
        return self.console_dir / SETTINGS_FILENAME

    @property
    def demo_marker_path(self) -> Path:
        return self.console_dir / DEMO_MARKER_FILENAME

    @classmethod
    def build(
        cls,
        *,
        root: Path | str = ROOT,
        state_dir: Path | str | None = None,
        registry_path: Path | str | None = None,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        operator_token: str | None = None,
        reviewer_token: str | None = None,
        session_secret: str | None = None,
        demo: bool = False,
        clock: Any = None,
        allow_non_loopback: bool = False,
        git_repo_root: Path | str | None = None,
        git_binary: str | None = None,
        gh_binary: str | None = None,
    ) -> "ConsoleConfig":
        resolved_host = validate_bind_host(host, allow_non_loopback=allow_non_loopback)
        resolved_port = validate_port(port)
        repo_root = Path(root).resolve()
        state_root = resolve_state_root(state_dir, root=repo_root, env_var=DEFAULT_STATE_ENV)
        console_dir = state_root / "console"
        console_dir.mkdir(parents=True, exist_ok=True)
        if console_dir.is_symlink():
            raise ConsoleConfigError("CONSOLE_PATH_UNSAFE", "Console configuration directory must not be a symlink.")
        if registry_path is not None:
            private_registry = Path(registry_path).expanduser()
            if not private_registry.is_absolute():
                private_registry = repo_root / private_registry
        else:
            private_registry = console_dir / REGISTRY_FILENAME
        tracked_registry = repo_root / "framework/research/podcasts/sources.json"
        if registry_path is None and not private_registry.is_file():
            if tracked_registry.is_file():
                try:
                    atomic_write_json(private_registry, json.loads(tracked_registry.read_text(encoding="utf-8")))
                except (OSError, ValueError) as exc:
                    raise ConsoleConfigError(
                        "CONSOLE_REGISTRY_INIT_FAILED",
                        "Could not initialize the private draft registry from the tracked source registry.",
                        error=type(exc).__name__,
                    ) from exc
        effective_operator, effective_reviewer = _resolve_tokens(
            console_dir,
            operator_token,
            reviewer_token,
        )
        effective_secret = _resolve_session_secret(console_dir, session_secret)
        raw_git_repo = git_repo_root or os.environ.get(DEFAULT_GIT_REPO_ENV) or repo_root
        git_repo = Path(raw_git_repo).expanduser()
        if not git_repo.is_absolute():
            git_repo = repo_root / git_repo
        if git_repo.is_symlink():
            raise ConsoleConfigError("CONSOLE_GIT_REPO_UNSAFE", "Git repository root must not be a symlink.")
        resolved_git_repo = git_repo.resolve()
        if not resolved_git_repo.is_dir():
            raise ConsoleConfigError("CONSOLE_GIT_REPO_INVALID", "Git repository root must be an existing directory.")
        resolved_git_binary = str(git_binary or os.environ.get(DEFAULT_GIT_BINARY_ENV) or "git").strip()
        resolved_gh_binary = str(gh_binary or os.environ.get(DEFAULT_GH_BINARY_ENV) or "gh").strip()
        for label, value in (("git", resolved_git_binary), ("gh", resolved_gh_binary)):
            if not value or any(ord(ch) < 0x20 for ch in value) or "\x00" in value:
                raise ConsoleConfigError("CONSOLE_GIT_BINARY_INVALID", f"The {label} executable path is invalid.")
        return cls(
            root=repo_root,
            state_dir=state_root,
            registry_path=private_registry.resolve() if private_registry.exists() else private_registry,
            publication_dir=state_root / "publication",
            backup_dir=state_root / "backups",
            console_dir=console_dir,
            host=resolved_host,
            port=resolved_port,
            operator_token=effective_operator,
            reviewer_token=effective_reviewer,
            session_secret=effective_secret,
            demo=bool(demo),
            clock=clock,
            git_repo_root=resolved_git_repo,
            git_binary=resolved_git_binary,
            gh_binary=resolved_gh_binary,
            tracked_registry_path=tracked_registry,
        )

    @property
    def is_demo_workspace(self) -> bool:
        marker = _read_json(self.demo_marker_path)
        return isinstance(marker, dict) and marker.get("synthetic_demo") is True

    def demo_marker(self) -> dict[str, Any] | None:
        marker = _read_json(self.demo_marker_path)
        return dict(marker) if isinstance(marker, dict) else None

    def mark_demo(self, *, description: str, sources: list[str]) -> None:
        from datetime import datetime, timezone

        _write_private_json(
            self.demo_marker_path,
            {
                "schema_version": "1.0",
                "synthetic_demo": True,
                "description": description,
                "sources": sources,
                "created_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            },
        )
        self.demo = True

    def load_settings(self) -> dict[str, Any]:
        stored = _read_json(self.settings_path)
        settings = json.loads(json.dumps(DEFAULT_SETTINGS))
        if isinstance(stored, dict) and isinstance(stored.get("worker"), dict):
            worker = stored["worker"]
            for key in settings["worker"]:
                if key in worker:
                    settings["worker"][key] = worker[key]
        return settings

    def save_settings(self, settings: dict[str, Any]) -> dict[str, Any]:
        worker = settings.get("worker") if isinstance(settings.get("worker"), dict) else {}
        batch_size = worker.get("batch_size")
        budget = worker.get("session_budget_minutes")
        max_attempts = worker.get("max_attempts")
        default_adapter = worker.get("default_adapter")
        default_template = worker.get("default_template_id")
        if not isinstance(batch_size, int) or isinstance(batch_size, bool) or not (1 <= batch_size <= 50):
            raise ConsoleConfigError("CONSOLE_SETTING_INVALID", "Batch size must be an integer between 1 and 50.")
        if (
            not isinstance(budget, int)
            or isinstance(budget, bool)
            or not (MIN_SESSION_BUDGET_MINUTES <= budget <= MAX_SESSION_BUDGET_MINUTES)
        ):
            raise ConsoleConfigError(
                "CONSOLE_SETTING_INVALID",
                f"Session budget must be an integer between {MIN_SESSION_BUDGET_MINUTES} and {MAX_SESSION_BUDGET_MINUTES} minutes.",
            )
        if not isinstance(max_attempts, int) or isinstance(max_attempts, bool) or not (1 <= max_attempts <= 10):
            raise ConsoleConfigError("CONSOLE_SETTING_INVALID", "Max attempts must be an integer between 1 and 10.")
        if not isinstance(default_adapter, str) or not default_adapter.strip():
            raise ConsoleConfigError("CONSOLE_SETTING_INVALID", "Default worker adapter is required.")
        if not isinstance(default_template, str) or not default_template.strip():
            raise ConsoleConfigError("CONSOLE_SETTING_INVALID", "Default prompt template is required.")
        normalized = {
            "worker": {
                "batch_size": int(batch_size),
                "session_budget_minutes": int(budget),
                "max_attempts": int(max_attempts),
                "default_adapter": default_adapter.strip(),
                "default_template_id": default_template.strip(),
            }
        }
        _write_private_json(self.settings_path, {"schema_version": "1.0", **normalized})
        return normalized


__all__ = [
    "ConsoleConfig",
    "ConsoleConfigError",
    "DEFAULT_HOST",
    "DEFAULT_PORT",
    "DEFAULT_SETTINGS",
    "is_loopback_host",
    "validate_bind_host",
    "validate_port",
]
