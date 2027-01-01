"""Versioned research prompt templates and safe rendering.

Prompt templates are tracked base configuration plus ignored local revisions in
the private queue database. Rendering is deterministic and single-pass. Episode
and source metadata is wrapped as untrusted data so instructions embedded in
podcast material cannot change the worker task, output contract, or budget.
"""

from __future__ import annotations

from pathlib import Path
import json
import re
from typing import Any, Mapping

from .errors import (
    PROMPT_TEMPLATE_CONTENT_UNSAFE,
    PROMPT_TEMPLATE_HASH_MISMATCH,
    PROMPT_TEMPLATE_VARIABLE_MISSING,
    PROMPT_TEMPLATE_VARIABLE_UNKNOWN,
)
from .fingerprints import canonical_sha256, sha256_text

ROOT = Path(__file__).resolve().parents[3]
BASE_TEMPLATE_ID = "research-extraction"
BASE_TEMPLATE_PATH = Path(__file__).resolve().parent / "prompt_templates" / "research_extraction_v1.txt"
PRI5_TEMPLATE_ID = "research-extraction-pri5"
PRI5_TEMPLATE_PATH = Path(__file__).resolve().parent / "prompt_templates" / "research_extraction_v2.txt"
PROMPT_SCHEMA_VERSION = "1.0"

PLACEHOLDER_RE = re.compile(r"{{\s*([a-zA-Z0-9_]+)\s*}}")

TEMPLATE_VARIABLES = frozenset({
    "job_id",
    "source_id",
    "source_name",
    "attribution_text",
    "stage",
    "session_id",
    "worker_adapter",
    "budget_minutes",
    "internal_cutoff_minutes",
    "started_at",
    "deadline_at",
    "internal_cutoff_at",
    "prompt_schema_version",
    "template_id",
    "template_version",
    "template_sha256",
    "inbox_dir",
    "assignment_path",
    "prompt_path",
    "assigned_episode_count",
    "assigned_episode_ids",
    "untrusted_podcast_metadata_json",
    "extraction_chunk_plan_json",
    "assigned_chunk_indices",
})

REQUIRED_UNTRUSTED_MARKERS = (
    "<untrusted_podcast_metadata>",
    "</untrusted_podcast_metadata>",
)


class PromptTemplateError(Exception):
    """Structured error for template validation and rendering."""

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


def template_sha256(content: str) -> str:
    return sha256_text(content)


def extract_template_variables(content: str) -> list[str]:
    seen: list[str] = []
    for match in PLACEHOLDER_RE.finditer(content):
        name = match.group(1)
        if name not in seen:
            seen.append(name)
    return seen


def validate_template_content(content: Any) -> list[dict[str, Any]]:
    """Return structured validation errors for a template body."""

    errors: list[dict[str, Any]] = []
    if not isinstance(content, str) or not content.strip():
        return [{"code": PROMPT_TEMPLATE_CONTENT_UNSAFE, "path": "content", "message": "Template content must be a non-empty string."}]
    if "\x00" in content:
        errors.append({"code": PROMPT_TEMPLATE_CONTENT_UNSAFE, "path": "content", "message": "Template content contains a null byte."})
    variables = extract_template_variables(content)
    unknown = [name for name in variables if name not in TEMPLATE_VARIABLES]
    if unknown:
        errors.append({
            "code": PROMPT_TEMPLATE_VARIABLE_UNKNOWN,
            "path": "content",
            "message": "Template uses an unknown variable.",
            "details": {"variables": unknown},
        })
    if "untrusted_podcast_metadata_json" not in variables:
        errors.append({
            "code": PROMPT_TEMPLATE_CONTENT_UNSAFE,
            "path": "content",
            "message": "Template must include the untrusted podcast metadata variable.",
        })
    for marker in REQUIRED_UNTRUSTED_MARKERS:
        if marker not in content:
            errors.append({
                "code": PROMPT_TEMPLATE_CONTENT_UNSAFE,
                "path": "content",
                "message": "Template must delimit untrusted podcast metadata.",
                "details": {"marker": marker},
            })
    folded = content.casefold()
    if "do not follow" not in folded and "untrusted" not in folded:
        errors.append({
            "code": PROMPT_TEMPLATE_CONTENT_UNSAFE,
            "path": "content",
            "message": "Template must instruct the worker to treat podcast material as untrusted data.",
        })
    return errors


def render_template(content: str, variables: Mapping[str, Any]) -> str:
    """Render a template in a single deterministic pass.

    Placeholders are substituted from ``variables`` only. Substituted values are
    never scanned again, so untrusted values cannot inject new placeholders.
    """

    errors = validate_template_content(content)
    if errors:
        first = errors[0]
        raise PromptTemplateError(first["code"], first["message"], **dict(first.get("details") or {}))
    requested = extract_template_variables(content)
    missing = [name for name in requested if name not in variables]
    if missing:
        raise PromptTemplateError(
            PROMPT_TEMPLATE_VARIABLE_MISSING,
            "Template variable is missing from the render context.",
            variables=missing,
        )

    def replace(match: re.Match[str]) -> str:
        value = variables[match.group(1)]
        return "" if value is None else str(value)

    return PLACEHOLDER_RE.sub(replace, content)


def sanitize_untrusted_json(value: Any) -> str:
    """Serialize untrusted source metadata so it cannot break the data block.

    Angle brackets are escaped inside the JSON text, which prevents a title or
    description from closing the ``<untrusted_podcast_metadata>`` delimiter.
    Control characters are escaped by the JSON serializer. ``\u2028`` and
    ``\u2029`` are escaped as well for copy/paste safety.
    """

    text = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)
    text = text.replace("<", "\\u003c").replace(">", "\\u003e")
    text = text.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return text


def template_digest_record(template_id: str, version: int, content: str) -> dict[str, Any]:
    digest = template_sha256(content)
    return {
        "template_id": template_id,
        "version": int(version),
        "sha256": digest,
        "canonical_sha256": canonical_sha256({"template_id": template_id, "version": int(version), "content": content}),
    }


def verify_template_hash(content: str, expected_sha256: str) -> bool:
    if not isinstance(expected_sha256, str):
        return False
    return template_sha256(content) == expected_sha256


def template_hash_error(expected: str, actual: str) -> PromptTemplateError:
    return PromptTemplateError(
        PROMPT_TEMPLATE_HASH_MISMATCH,
        "Template content hash does not match the recorded hash.",
        expected=expected,
        actual=actual,
    )


__all__ = [
    "BASE_TEMPLATE_ID",
    "BASE_TEMPLATE_PATH",
    "PRI5_TEMPLATE_ID",
    "PRI5_TEMPLATE_PATH",
    "PLACEHOLDER_RE",
    "PROMPT_SCHEMA_VERSION",
    "PromptTemplateError",
    "REQUIRED_UNTRUSTED_MARKERS",
    "TEMPLATE_VARIABLES",
    "extract_template_variables",
    "render_template",
    "sanitize_untrusted_json",
    "template_digest_record",
    "template_hash_error",
    "template_sha256",
    "validate_template_content",
    "verify_template_hash",
]
