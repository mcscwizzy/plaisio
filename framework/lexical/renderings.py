"""Load the verified source-rendering index used for lexical alignment candidates.

The index is generated from the same pinned source revisions already approved
for the LX2 lexical dataset (Open Scriptures Hebrew Lexicon ``HebrewStrong.xml``
and Open Scriptures ``strongsgreek.xml``).  It contains only the source-provided
KJV usage/renderings lists that the LX2 entry table did not store.  It is not a
translation alignment and it never stores translation text.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

RENDERINGS_FILENAME = "renderings.json.gz"
RENDERINGS_MANIFEST_FILENAME = "renderings.manifest.json"


def default_renderings_path() -> Path:
    return Path(__file__).resolve().parent / "database" / RENDERINGS_FILENAME


def default_manifest_path() -> Path:
    return Path(__file__).resolve().parent / "database" / RENDERINGS_MANIFEST_FILENAME


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_renderings_manifest(path: str | Path | None = None) -> dict[str, Any]:
    manifest_path = Path(path) if path else default_manifest_path()
    if not manifest_path.is_file():
        return {}
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def verify_renderings_archive(
    archive_path: str | Path | None = None,
    manifest_path: str | Path | None = None,
) -> bool:
    """Return True when the archive matches the recorded manifest digest."""

    archive = Path(archive_path) if archive_path else default_renderings_path()
    manifest = load_renderings_manifest(manifest_path)
    expected = str(manifest.get("archive", {}).get("sha256") or "")
    if not archive.is_file() or not expected:
        return False
    return _sha256_file(archive) == expected


@lru_cache(maxsize=1)
def _load_cached(path_text: str, mtime_ns: int, size: int) -> dict[str, Any]:
    del mtime_ns, size
    path = Path(path_text)
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        payload = json.load(handle)
    entries = payload.get("entries") if isinstance(payload, dict) else None
    return entries if isinstance(entries, dict) else {}


def load_rendering_index(path: str | Path | None = None) -> dict[str, dict[str, Any]]:
    """Return ``{strongs_number: {renderings, unrepresented_in_english, source}}``.

    Missing or corrupt sidecar data returns an empty index so lexical token
    endpoints still work with definition glosses only.
    """

    archive = Path(path) if path else default_renderings_path()
    if not archive.is_file():
        return {}
    try:
        stat = archive.stat()
        return _load_cached(str(archive), stat.st_mtime_ns, stat.st_size)
    except (OSError, ValueError, json.JSONDecodeError):
        return {}


def renderings_for_token(
    strongs_number: str | None,
    *,
    index: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    key = str(strongs_number or "").strip().upper()
    if not key:
        return {"renderings": [], "unrepresented_in_english": False, "source": None}
    source_index = index if index is not None else load_rendering_index()
    entry = source_index.get(key)
    if not isinstance(entry, dict):
        return {"renderings": [], "unrepresented_in_english": False, "source": None}
    renderings = entry.get("renderings")
    return {
        "renderings": list(renderings) if isinstance(renderings, list) else [],
        "unrepresented_in_english": bool(entry.get("unrepresented_in_english")),
        "source": entry.get("source"),
    }
