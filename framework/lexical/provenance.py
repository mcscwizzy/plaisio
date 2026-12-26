"""Provenance helpers shared by lexical import tools."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Iterable


def hash_source_paths(paths: Iterable[str | Path]) -> str:
    """Return a deterministic SHA-256 over source files or directories.

    Directories are walked in sorted order. Only file paths and contents are
    hashed, not timestamps, so rebuilding from the same pinned checkout gives
    the same content hash.
    """

    digest = hashlib.sha256()
    files: list[Path] = []
    for raw in paths:
        if not raw:
            continue
        path = Path(str(raw))
        if path.is_dir():
            files.extend(
                candidate
                for candidate in sorted(path.rglob("*"))
                if candidate.is_file()
            )
        elif path.is_file():
            files.append(path)
    seen: set[str] = set()
    for path in files:
        normalized = str(path)
        if normalized in seen:
            continue
        seen.add(normalized)
        digest.update(path.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest() if files else ""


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
