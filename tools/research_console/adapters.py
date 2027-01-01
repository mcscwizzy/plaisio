"""Declared model/worker adapter registry for the local Research Console.

Freebuff is the primary operator-attended adapter. The inbox and deterministic
fake adapters reuse the PRI4 worker contract for local workflows and synthetic
tests. Codex, Claude, and local-model adapters are declared as future,
unsupported entries with honest capability flags. The console never accepts or
stores provider credentials and never simulates unsupported CLI behavior.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from framework.research.podcasts.workers import (
    FakeWorkerAdapter,
    FreebuffInteractiveAdapter,
    InboxAdapter,
)


class AdapterConfigError(Exception):
    """Structured adapter configuration error."""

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


_FUTURE_CAPABILITIES = {
    "execution_mode": "not_implemented",
    "structured_output": False,
    "headless": False,
    "session_continue": False,
    "timeout_control": False,
    "auto_chain": False,
    "requires_operator": True,
    "workspace_change_guard": False,
    "implemented": False,
    "credentials_supported": False,
    "notes": "Declared for future work only. No adapter implementation, credentials, or automatic chaining exist in PRI7.",
}

ADAPTER_DEFINITIONS: dict[str, dict[str, Any]] = {
    FreebuffInteractiveAdapter.adapter_id: {
        "adapter_id": FreebuffInteractiveAdapter.adapter_id,
        "label": "Freebuff (operator-attended)",
        "primary": True,
        "supported": True,
        "status": "supported_operator_attended",
        "description": "Copies a self-contained prompt to the operator, waits for manual Freebuff execution, and ingests atomic JSON proposals from the local inbox.",
        "instance": FreebuffInteractiveAdapter(),
    },
    InboxAdapter.adapter_id: {
        "adapter_id": InboxAdapter.adapter_id,
        "label": "Generic file inbox",
        "primary": False,
        "supported": True,
        "status": "supported_file_inbox",
        "description": "Reads atomic JSON proposal files from a local inbox for an operator-run external worker.",
        "instance": InboxAdapter(),
    },
    FakeWorkerAdapter.adapter_id: {
        "adapter_id": FakeWorkerAdapter.adapter_id,
        "label": "Synthetic fake worker (demo/tests)",
        "primary": False,
        "supported": True,
        "status": "supported_synthetic_only",
        "description": "Deterministic synthetic worker used only for isolated demonstration and test workspaces. It is not a research model.",
        "instance": FakeWorkerAdapter(),
    },
    "codex": {
        "adapter_id": "codex",
        "label": "Codex (planned adapter)",
        "primary": False,
        "supported": False,
        "status": "unsupported",
        "description": "Declared capability entry only. No Codex adapter is implemented in PRI7.",
        "instance": None,
    },
    "claude": {
        "adapter_id": "claude",
        "label": "Claude (planned adapter)",
        "primary": False,
        "supported": False,
        "status": "unsupported",
        "description": "Declared capability entry only. No Claude adapter is implemented in PRI7.",
        "instance": None,
    },
    "local": {
        "adapter_id": "local",
        "label": "Local model (planned adapter)",
        "primary": False,
        "supported": False,
        "status": "unsupported",
        "description": "Declared capability entry only. No local-model adapter is implemented in PRI7.",
        "instance": None,
    },
}

SUPPORTED_ADAPTER_IDS = tuple(
    adapter_id for adapter_id, definition in ADAPTER_DEFINITIONS.items() if definition["supported"]
)


def validate_configured_adapter(adapter_id: Any) -> str:
    if not isinstance(adapter_id, str) or not adapter_id.strip():
        raise AdapterConfigError("ADAPTER_INVALID", "A worker adapter must be selected.")
    value = adapter_id.strip()
    definition = ADAPTER_DEFINITIONS.get(value)
    if definition is None:
        raise AdapterConfigError("ADAPTER_UNKNOWN", "Unknown worker adapter.", adapter_id=value)
    if not definition.get("supported"):
        raise AdapterConfigError(
            "ADAPTER_UNSUPPORTED",
            "This adapter is declared for future work only and cannot start jobs.",
            adapter_id=value,
            status=definition.get("status"),
        )
    return value


def adapter_capabilities(adapter_id: str, *, workspace: Path | str | None = None) -> dict[str, Any]:
    definition = ADAPTER_DEFINITIONS.get(adapter_id)
    if definition is None:
        return {"adapter_id": adapter_id, "supported": False, "unknown": True}
    instance = definition.get("instance")
    if instance is None:
        return {
            "adapter_id": adapter_id,
            "label": definition["label"],
            "primary": definition["primary"],
            "supported": False,
            "status": definition["status"],
            "capabilities": dict(_FUTURE_CAPABILITIES),
            "health": {
                "adapter_id": adapter_id,
                "available": False,
                "credentials_inspected": False,
                "reason": "not_implemented",
            },
        }
    health = instance.health(workspace=workspace)
    return {
        "adapter_id": adapter_id,
        "label": definition["label"],
        "primary": definition["primary"],
        "supported": True,
        "status": definition["status"],
        "description": definition["description"],
        "capabilities": instance.capabilities(),
        "health": health,
    }


def adapter_registry(*, workspace: Path | str | None = None) -> list[dict[str, Any]]:
    rows = [
        adapter_capabilities(adapter_id, workspace=workspace)
        for adapter_id in ADAPTER_DEFINITIONS
    ]
    rows.sort(key=lambda item: (not bool(item.get("primary")), not bool(item.get("supported")), str(item.get("adapter_id"))))
    return rows


__all__ = [
    "ADAPTER_DEFINITIONS",
    "SUPPORTED_ADAPTER_IDS",
    "AdapterConfigError",
    "adapter_capabilities",
    "adapter_registry",
    "validate_configured_adapter",
]
