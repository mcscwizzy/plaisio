"""Provenance helpers shared by lexical import tools."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Iterable

DATASET_LOGICAL_SHA256_KEY = "dataset_logical_sha256"


def _is_git_metadata(path: Path) -> bool:
    return any(part == ".git" for part in path.parts)


def _relative_source_path(path: Path, base: Path) -> str:
    try:
        return path.relative_to(base).as_posix()
    except ValueError:
        return path.name


def hash_source_paths(paths: Iterable[str | Path]) -> str:
    """Return a deterministic SHA-256 over source files or directories.

    Directories are walked in sorted order. Git metadata (``.git``) and
    non-imported files are excluded by callers passing only imported files.
    Relative POSIX paths and file contents are hashed, not timestamps or
    checkout locations, so rebuilding from the same pinned content gives the
    same hash in different worktrees or containers.
    """

    resolved_inputs: list[Path] = []
    for raw in paths:
        if not raw:
            continue
        path = Path(str(raw))
        if _is_git_metadata(path):
            continue
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        if resolved.exists():
            resolved_inputs.append(resolved)
    if not resolved_inputs:
        return ""

    anchors = [path if path.is_dir() else path.parent for path in resolved_inputs]
    try:
        base = Path(os.path.commonpath([str(anchor) for anchor in anchors]))
    except ValueError:
        base = anchors[0]

    files: dict[Path, str] = {}
    for path in resolved_inputs:
        if path.is_dir():
            for candidate in sorted(path.rglob("*")):
                if not candidate.is_file():
                    continue
                relative = candidate.relative_to(path)
                if ".git" in relative.parts:
                    continue
                files[candidate.resolve()] = _relative_source_path(candidate, base)
        elif path.is_file():
            if path.is_relative_to(base) and ".git" in path.relative_to(base).parts:
                continue
            files[path] = _relative_source_path(path, base)
    if not files:
        return ""

    digest = hashlib.sha256()
    for path, relative in sorted(files.items(), key=lambda item: (item[1], str(item[0]))):
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def split_source_files(value: object) -> list[str]:
    raw = str(value or "").strip()
    if not raw:
        return []
    return [part.strip() for part in raw.split(";") if part.strip()]


def build_digest(source_row: dict[str, object]) -> str:
    digest = hashlib.sha256()
    for source in sorted(
        source_row.keys(),
        key=lambda item: str(item),
    ):
        row = source_row[source]
        if not isinstance(row, dict):
            continue
        digest.update(str(source).encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(row.get("content_hash") or "").encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(row.get("revision") or "").encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()
