"""Small lookup and prompt-formatting API for the lexical engine."""

from __future__ import annotations

import os
import re
import logging
import gzip
import json
import shutil
import sqlite3
import tempfile
import threading
from pathlib import Path
from typing import Any, Iterable

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None  # type: ignore[assignment]

from .models import LexicalEntry
from .provenance import DATASET_LOGICAL_SHA256_KEY
from .repository import LexicalRepository
from .schema import SCHEMA_VERSION


DEFAULT_LEXICAL_DATABASE_PATH = str(Path(__file__).resolve().parent / "database" / "lexicon.sqlite")
PACKAGED_LEXICAL_DATABASE_ARCHIVE_PATH = Path(f"{DEFAULT_LEXICAL_DATABASE_PATH}.gz")
_STRONGS_RE = re.compile(r"\b(?P<value>[HG]\s*0*\d{1,5}[A-Za-z]?)\b", re.IGNORECASE)
LOGGER = logging.getLogger(__name__)
_REQUIRED_RUNTIME_TABLES = frozenset(
    {
        "lexical_entries",
        "lexical_sources",
        "word_forms",
        "verse_words",
        "verse_map",
        "lexical_metadata",
        "lexical_mapping_classifications",
        "lexical_coverage_gaps",
    }
)
_EXTRACTION_LOCK = threading.Lock()
_VERIFIED_RUNTIME_DATABASES: set[tuple[str, int, int]] = set()
_VERIFIED_RUNTIME_LOCK = threading.Lock()


def _expected_dataset_logical_sha256(archive_path: Path) -> str | None:
    """Read the packaged dataset identity from the manifest next to an archive."""

    manifest_path = archive_path.with_name("lexicon.manifest.json")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(manifest, dict):
        return None
    expected = str(manifest.get("logical_sha256") or "").strip()
    return expected or None


def _runtime_database_is_usable(
    path: Path,
    *,
    expected_dataset_sha256: str | None = None,
) -> bool:
    """Verify an existing runtime database without trusting only its header."""

    try:
        stat = path.stat()
        verification_key = (
            str(path),
            int(stat.st_mtime_ns),
            int(stat.st_size),
            expected_dataset_sha256 or "",
        )
        with _VERIFIED_RUNTIME_LOCK:
            if verification_key in _VERIFIED_RUNTIME_DATABASES:
                return True
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version < SCHEMA_VERSION:
                return False
            tables = {
                str(row[0])
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
            }
            if not _REQUIRED_RUNTIME_TABLES.issubset(tables):
                return False
            if expected_dataset_sha256:
                row = connection.execute(
                    "SELECT value FROM lexical_metadata WHERE key = ?",
                    (DATASET_LOGICAL_SHA256_KEY,),
                ).fetchone()
                if (
                    row is None
                    or str(row[0] or "").strip() != expected_dataset_sha256
                ):
                    return False
            integrity = str(
                connection.execute("PRAGMA integrity_check").fetchone()[0]
            )
            if integrity != "ok":
                return False
        finally:
            connection.close()
        with _VERIFIED_RUNTIME_LOCK:
            _VERIFIED_RUNTIME_DATABASES.add(verification_key)
        return True
    except (sqlite3.Error, OSError, TypeError, ValueError):
        return False


def _remove_stale_extraction_temps(runtime_dir: Path) -> None:
    """Remove orphan temp files left by an interrupted earlier extraction."""

    for candidate in runtime_dir.glob(".lexicon.*.sqlite"):
        if not candidate.is_file():
            continue
        try:
            candidate.unlink()
        except FileNotFoundError:
            continue
        except OSError:
            LOGGER.warning("Could not remove stale lexical extraction file %s", candidate)


def _materialize_lexical_database(
    archive_path: Path,
    runtime_dir: Path,
    runtime_path: Path,
    *,
    expected_dataset_sha256: str | None = None,
) -> Path:
    """Extract, verify, and atomically replace the runtime database."""

    runtime_dir.mkdir(parents=True, exist_ok=True)
    lock_path = runtime_dir / f".{runtime_path.name}.lock"
    lock_handle = None
    temporary_path: str | None = None
    try:
        if fcntl is not None:
            lock_handle = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
            fcntl.flock(lock_handle, fcntl.LOCK_EX)
        if _runtime_database_is_usable(
            runtime_path,
            expected_dataset_sha256=expected_dataset_sha256,
        ):
            return runtime_path
        # Remove the stale/corrupt file first so the temporary extraction
        # never overlaps the old and new databases in a 500 MB /tmp budget.
        try:
            runtime_path.unlink()
        except FileNotFoundError:
            pass
        _remove_stale_extraction_temps(runtime_dir)
        with tempfile.NamedTemporaryFile(
            mode="wb", prefix=".lexicon.", suffix=".sqlite", dir=runtime_dir, delete=False
        ) as temporary:
            temporary_path = temporary.name
            with gzip.open(archive_path, "rb") as source:
                shutil.copyfileobj(source, temporary)
            temporary.flush()
            os.fsync(temporary.fileno())
        extracted_path = Path(temporary_path)
        if not _runtime_database_is_usable(
            extracted_path,
            expected_dataset_sha256=expected_dataset_sha256,
        ):
            raise ValueError(
                f"Extracted lexical database failed integrity verification: {archive_path}"
            )
        os.replace(temporary_path, runtime_path)
        temporary_path = None
        return runtime_path
    except Exception:
        if temporary_path:
            try:
                Path(temporary_path).unlink()
            except FileNotFoundError:
                pass
        raise
    finally:
        if lock_handle is not None:
            try:
                fcntl.flock(lock_handle, fcntl.LOCK_UN)
            finally:
                os.close(lock_handle)


def bundled_lexical_database_path() -> Path:
    """Return the packaged database, materializing its compressed copy if needed.

    Vercel functions can read packaged source files but may only write to ``/tmp``.
    The generated database is therefore shipped compressed and expanded atomically
    into the deployment's writable runtime directory on first use.
    """

    packaged_path = Path(DEFAULT_LEXICAL_DATABASE_PATH)
    if packaged_path.is_file():
        return packaged_path

    archive_path = PACKAGED_LEXICAL_DATABASE_ARCHIVE_PATH
    if not archive_path.is_file():
        return packaged_path

    runtime_dir = Path(
        os.environ.get("BHF_DATA_DIR")
        or ("/tmp/bhf-data" if os.environ.get("VERCEL") else ".bhf-data")
    )
    runtime_path = runtime_dir / packaged_path.name
    expected_dataset_sha256 = _expected_dataset_logical_sha256(archive_path)
    if _runtime_database_is_usable(
        runtime_path,
        expected_dataset_sha256=expected_dataset_sha256,
    ):
        return runtime_path
    with _EXTRACTION_LOCK:
        if _runtime_database_is_usable(
            runtime_path,
            expected_dataset_sha256=expected_dataset_sha256,
        ):
            return runtime_path
        return _materialize_lexical_database(
            archive_path,
            runtime_dir,
            runtime_path,
            expected_dataset_sha256=expected_dataset_sha256,
        )


def lexical_database_build_command(database_path: str | Path = DEFAULT_LEXICAL_DATABASE_PATH) -> str:
    """Return the canonical local build command for the runtime database."""

    return (
        "python -m framework.lexical.tools.build_lexicon_database "
        "--hebrew <path-to-open-scriptures-hebrew-xml> "
        "--greek <path-to-open-scriptures-greek-xml> "
        f"--output {Path(database_path)}"
    )


def lexical_database_missing_message(database_path: str | Path = DEFAULT_LEXICAL_DATABASE_PATH) -> str:
    """Return a clear remediation message for a missing runtime database."""

    path = Path(database_path)
    return (
        f"Lexical SQLite database not found at {path}. "
        "Word Study lexical definitions are unavailable until Open Scriptures "
        "sources are imported. Build it with: "
        f"{lexical_database_build_command(path)}"
    )


def format_lexical_unavailable_context(database_path: str | Path) -> str:
    """Prompt guardrail used when a word-study request has no runtime database."""

    return "\n".join(
        [
            "# LEXICAL DATA UNAVAILABLE",
            lexical_database_missing_message(database_path),
            "Do not provide Hebrew/Greek definitions, Strong's numbers, or lexical range from model memory.",
            "Tell the user the deterministic lexical database must be built before Word Study can answer from source data.",
        ]
    )


class LexicalLookupService:
    """Application-facing lexical retrieval with bounded prompt output."""

    def __init__(
        self,
        database_path: str | Path | None = None,
        *,
        repository: LexicalRepository | None = None,
    ) -> None:
        self.database_path = Path(
            database_path
            or os.environ.get("BHF_LEXICAL_DATABASE_PATH")
            or bundled_lexical_database_path()
        )
        self._repository = repository
        self.startup_diagnostics = self._log_startup_diagnostics()

    @property
    def repository(self) -> LexicalRepository:
        if self._repository is None:
            self._repository = LexicalRepository(self.database_path)
        return self._repository

    def close(self) -> None:
        if self._repository is not None:
            self._repository.close()

    def diagnostics(self) -> dict[str, Any]:
        """Return non-fatal startup diagnostics for the configured database."""

        diagnostics: dict[str, Any] = {
            "path": str(self.database_path),
            "lexical_database_found": self.database_path.is_file(),
            "lexical_entry_count": 0,
            "hebrew_entries": 0,
            "aramaic_entries": 0,
            "greek_entries": 0,
            "word_form_count": 0,
            "build_command": lexical_database_build_command(self.database_path),
        }
        if not diagnostics["lexical_database_found"]:
            diagnostics["message"] = lexical_database_missing_message(self.database_path)
            return diagnostics
        try:
            counts = self.repository.counts_by_language()
            diagnostics["lexical_entry_count"] = self.repository.count()
            diagnostics["hebrew_entries"] = counts.get("hebrew", 0)
            diagnostics["aramaic_entries"] = counts.get("aramaic", 0)
            diagnostics["greek_entries"] = counts.get("greek", 0)
            diagnostics["word_form_count"] = self.repository.count_table("word_forms")
        except (OSError, sqlite3.Error, ValueError) as exc:
            diagnostics["error"] = str(exc)
        return diagnostics

    def _log_startup_diagnostics(self) -> dict[str, Any]:
        diagnostics = self.diagnostics()
        LOGGER.info(
            "lexical database found=%s path=%s lexical entry count=%d Hebrew entries=%d Aramaic entries=%d Greek entries=%d",
            diagnostics["lexical_database_found"],
            diagnostics["path"],
            diagnostics["lexical_entry_count"],
            diagnostics["hebrew_entries"],
            diagnostics["aramaic_entries"],
            diagnostics["greek_entries"],
        )
        if not diagnostics["lexical_database_found"]:
            LOGGER.warning("%s", diagnostics["message"])
        if diagnostics.get("error"):
            LOGGER.warning("lexical database diagnostics unavailable: %s", diagnostics["error"])
        return diagnostics

    def lookup(
        self,
        *,
        language: str,
        strongs: str | None = None,
        lemma: str | None = None,
        transliteration: str | None = None,
    ) -> list[LexicalEntry]:
        language = str(language or "").strip().lower()
        if language not in {"hebrew", "greek", "aramaic"}:
            return []
        if strongs:
            results = self.repository.lookup_by_strongs(language, strongs)
            if results:
                return results
        if lemma:
            results = self.repository.lookup_by_lemma(language, lemma)
            if results:
                return results
        if transliteration:
            return self.repository.lookup_by_transliteration(language, transliteration)
        return []

    def lookup_question(
        self,
        *,
        language: str | None,
        terms: Iterable[str] = (),
        question: str = "",
        max_results: int = 3,
        max_prompt_tokens: int = 350,
    ) -> tuple[list[LexicalEntry], str]:
        """Resolve only explicit original-language targets in a question."""

        normalized_language = str(language or "").strip().lower()
        if normalized_language not in {"hebrew", "greek", "aramaic"}:
            normalized_language = ""
        candidates: list[LexicalEntry] = []
        seen: set[tuple[str, str, str]] = set()
        strongs_numbers = [match.group("value") for match in _STRONGS_RE.finditer(question or "")]
        for strongs_number in strongs_numbers:
            if normalized_language:
                languages: tuple[str, ...] = (normalized_language,)
            elif strongs_number.upper().startswith("H"):
                languages = ("hebrew", "aramaic")
            else:
                languages = ("greek",)
            for current_language in languages:
                for entry in self.lookup(language=current_language, strongs=strongs_number):
                    _append_unique(candidates, seen, entry)
        if normalized_language:
            for term in terms:
                for entry in self.lookup(
                    language=normalized_language,
                    lemma=term,
                    transliteration=term,
                ):
                    _append_unique(candidates, seen, entry)
        candidates = candidates[: max(0, int(max_results))]
        return candidates, format_lexical_context(candidates, max_prompt_tokens=max_prompt_tokens)


def lookup_word(
    *,
    language: str,
    strongs: str | None = None,
    lemma: str | None = None,
    transliteration: str | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any] | None:
    """Return one compact lexical record for an exact lookup."""

    service = LexicalLookupService(database_path)
    try:
        entries = service.lookup(
            language=language,
            strongs=strongs,
            lemma=lemma,
            transliteration=transliteration,
        )
        if not entries:
            return None
        return entries[0].to_dict()
    finally:
        service.close()


def format_lexical_context(entries: Iterable[LexicalEntry], *, max_prompt_tokens: int = 350) -> str:
    selected = list(entries)
    if not selected:
        return ""
    lines = [
        "# VERIFIED LEXICAL CONTEXT",
        "Use the supplied lexical records as source data. Explain contextually; do not invent or expand lexical definitions from memory.",
    ]
    for entry in selected:
        lines.extend(["", f"Word: {entry.lemma}", f"Language: {entry.language}"])
        if entry.transliteration:
            lines.append(f"Transliteration: {entry.transliteration}")
        if entry.strongs_number:
            lines.append(f"Strong's: {entry.strongs_number}")
        lines.append(f"Source: {entry.source}; License: {entry.license}")
        lines.append(f"Definition: {entry.short_definition or entry.definition}")
        if entry.morphology:
            lines.append(f"Morphology: {entry.morphology}")
        if entry.usage_notes:
            lines.append(f"Usage notes: {entry.usage_notes}")
    words = "\n".join(lines).split()
    if len(words) > max(1, int(max_prompt_tokens)):
        return " ".join(words[: int(max_prompt_tokens)]).rstrip() + " ..."
    return "\n".join(lines)


def _append_unique(
    entries: list[LexicalEntry],
    seen: set[tuple[str, str, str]],
    entry: LexicalEntry,
) -> None:
    key = (entry.language, entry.strongs_number or "", entry.lemma)
    if key not in seen:
        seen.add(key)
        entries.append(entry)
