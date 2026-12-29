"""Build the standalone SQLite lexical database from local XML sources."""

from __future__ import annotations

import argparse
import os
import sqlite3
import tempfile
import textwrap
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from framework.canonical_library.lexicon_normalization import (
    normalize_lemma_identity,
    normalize_script_form,
    normalize_transliteration as normalize_lexical_transliteration,
)

from ..importers.openscriptures_greek import import_greek
from ..importers.openscriptures_hebrew import import_hebrew
from ..models import ImportStats
from ..provenance import build_digest
from ..schema import SCHEMA_SQL, SCHEMA_VERSION


DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / "database" / "lexicon.sqlite"


def build_lexicon_database(
    *,
    hebrew: str | Path | None = None,
    greek: str | Path | None = None,
    output: str | Path = DEFAULT_OUTPUT,
    hebrew_revision: str | None = None,
    greek_revision: str | None = None,
    hebrew_license: str | None = None,
    greek_license: str | None = None,
    hebrew_license_url: str | None = None,
    greek_license_url: str | None = None,
    hebrew_attribution: str | None = None,
    greek_attribution: str | None = None,
    hebrew_redistribution_status: str | None = None,
    greek_redistribution_status: str | None = None,
) -> dict[str, Any]:
    """Create a fresh database atomically from one or both source files."""

    if hebrew is None and greek is None:
        raise ValueError("at least one of --hebrew or --greek is required")
    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    stats: list[ImportStats] = []

    hebrew_options = _options(
        revision=hebrew_revision,
        license_name=hebrew_license,
        license_url=hebrew_license_url,
        attribution=hebrew_attribution,
        redistribution_status=hebrew_redistribution_status,
    )
    greek_options = _options(
        revision=greek_revision,
        license_name=greek_license,
        license_url=greek_license_url,
        attribution=greek_attribution,
        redistribution_status=greek_redistribution_status,
    )
    if hebrew is not None:
        imported, import_stats = import_hebrew(hebrew, **hebrew_options)
        records.extend(imported)
        stats.append(import_stats)
    if greek is not None:
        imported, import_stats = import_greek(greek, **greek_options)
        records.extend(imported)
        stats.append(import_stats)
    _validate_records(records)

    fd, temporary_name = tempfile.mkstemp(
        prefix=f"{output_path.name}.", suffix=".tmp", dir=str(output_path.parent)
    )
    os.close(fd)
    temporary_path = Path(temporary_name)
    try:
        _write_database(temporary_path, records)
        from .validate_lexicon import validate_database

        validate_database(temporary_path)
        os.replace(temporary_path, output_path)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise
    counts: dict[str, int] = {"hebrew": 0, "aramaic": 0, "greek": 0}
    for record in records:
        language = str(record.get("language") or "")
        if language in counts:
            counts[language] += 1
    return {
        "path": output_path,
        "hebrew": counts["hebrew"],
        "aramaic": counts["aramaic"],
        "greek": counts["greek"],
        "total": len(records),
        "sources": sorted({str(record["source"]) for record in records}),
    }


# Stable descriptive alias for callers that use the shorter tool name.
build_database = build_lexicon_database


def _options(**values: Any) -> dict[str, Any]:
    if "license_name" in values and values["license_name"] is None:
        values.pop("license_name")
    return {key: value for key, value in values.items() if value is not None}


def _write_database(path: Path, records: list[dict[str, Any]]) -> None:
    imported_at = datetime.now(timezone.utc).isoformat()
    connection = sqlite3.connect(path)
    try:
        connection.executescript(SCHEMA_SQL)
        sources: dict[str, dict[str, Any]] = {}
        for record in records:
            source = str(record["source"])
            if source not in sources:
                sources[source] = record
        for source, record in sources.items():
            connection.execute(
                """
                INSERT INTO lexical_sources
                    (source, license, attribution, source_url, revision,
                     imported_at, source_file, license_url,
                     redistribution_status, content_hash, retrieved_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    source,
                    record["license"],
                    record["attribution"],
                    record.get("source_url") or "",
                    record.get("revision") or "unspecified",
                    imported_at,
                    record.get("source_file") or "",
                    record.get("license_url") or "",
                    record.get("redistribution_status") or "",
                    record.get("content_hash") or "",
                    record.get("retrieved_at") or imported_at,
                ),
            )
        for record in records:
            connection.execute(
                """
                INSERT INTO lexical_entries
                    (language, strongs_number, lemma, transliteration, pronunciation,
                     definition, short_definition, root, part_of_speech, morphology,
                     semantic_domain, usage_notes, source, license, created_at,
                     normalized_lemma, normalized_transliteration,
                     normalized_lemma_exact)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["language"], record.get("strongs_number"), record["lemma"],
                    record.get("transliteration"), record.get("pronunciation"),
                    record["definition"], record.get("short_definition"), record.get("root"),
                    record.get("part_of_speech"), record.get("morphology"),
                    record.get("semantic_domain"), record.get("usage_notes"), record["source"],
                    record["license"], record["created_at"],
                    _normalize_form(str(record["lemma"]), language=str(record["language"])),
                    _normalize_transliteration(record.get("transliteration")),
                    _normalize_identity(str(record["lemma"]), language=str(record["language"])),
                ),
            )
        digest = build_digest(
            {
                source: {
                    "content_hash": record.get("content_hash"),
                    "revision": record.get("revision"),
                }
                for source, record in sources.items()
            }
        )
        connection.execute(
            """
            INSERT INTO lexical_builds
                (schema_version, built_at, build_digest, source_digests)
            VALUES (?, ?, ?, ?)
            """,
            (
                SCHEMA_VERSION,
                imported_at,
                digest,
                ";".join(
                    f"{source}:{record.get('content_hash') or ''}"
                    for source, record in sorted(sources.items())
                ),
            ),
        )
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        connection.commit()
    finally:
        connection.close()


def _validate_records(records: Iterable[Mapping[str, Any]]) -> None:
    valid_languages = {"hebrew", "greek", "aramaic"}
    for index, record in enumerate(records, start=1):
        for field in ("language", "lemma", "definition", "source", "license", "created_at"):
            if not str(record.get(field) or "").strip():
                raise ValueError(f"lexical entry {index} is missing required field: {field}")
        if str(record["language"]).lower() not in valid_languages:
            raise ValueError(f"lexical entry {index} has unsupported language: {record['language']}")


def _normalize_form(value: str, *, language: str) -> str:
    return normalize_script_form(value, language=language)


def _normalize_identity(value: str, *, language: str) -> str:
    return normalize_lemma_identity(value, language=language)


def _normalize_transliteration(value: object) -> str | None:
    if not value:
        return None
    return normalize_lexical_transliteration(value) or None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent(
            f"""
            Developer onboarding:
              1. Download or clone inspected Open Scriptures source repositories outside git-tracked paths:
                   mkdir -p sources/openscriptures
                   git clone https://github.com/openscriptures/HebrewLexicon sources/openscriptures/HebrewLexicon
                   git clone https://github.com/openscriptures/strongs sources/openscriptures/strongs
              2. Locate the XML dictionary exports:
                   find sources/openscriptures -name '*.xml'
              3. Import into the runtime location with pinned revisions:
                   python -m framework.lexical.tools.build_lexicon_database \\
                     --hebrew <path-to-open-scriptures-hebrew-xml> \\
                     --greek <path-to-open-scriptures-greek-xml> \\
                     --hebrew-revision <pinned-sha> \\
                     --greek-revision <pinned-sha> \\
                     --output {DEFAULT_OUTPUT}
              4. Verify:
                   python -m framework.lexical.tools.smoke_lexicon --database {DEFAULT_OUTPUT}
            """
        ).strip(),
    )
    parser.add_argument("--hebrew", type=Path, help="local Open Scriptures Hebrew XML")
    parser.add_argument("--greek", type=Path, help="local Open Scriptures Greek XML")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--hebrew-revision", help="pinned commit SHA for the Hebrew source")
    parser.add_argument("--greek-revision", help="pinned commit SHA for the Greek source")
    parser.add_argument("--hebrew-license", help="override Hebrew source license label")
    parser.add_argument("--greek-license", help="override Greek source license label")
    parser.add_argument("--hebrew-license-url", help="override Hebrew license URL")
    parser.add_argument("--greek-license-url", help="override Greek license URL")
    parser.add_argument("--hebrew-attribution", help="override Hebrew attribution")
    parser.add_argument("--greek-attribution", help="override Greek attribution")
    parser.add_argument(
        "--hebrew-redistribution-status",
        help="override Hebrew redistribution status note",
    )
    parser.add_argument(
        "--greek-redistribution-status",
        help="override Greek redistribution status note",
    )
    args = parser.parse_args(argv)
    result = build_lexicon_database(
        hebrew=args.hebrew,
        greek=args.greek,
        output=args.output,
        hebrew_revision=args.hebrew_revision,
        greek_revision=args.greek_revision,
        hebrew_license=args.hebrew_license,
        greek_license=args.greek_license,
        hebrew_license_url=args.hebrew_license_url,
        greek_license_url=args.greek_license_url,
        hebrew_attribution=args.hebrew_attribution,
        greek_attribution=args.greek_attribution,
        hebrew_redistribution_status=args.hebrew_redistribution_status,
        greek_redistribution_status=args.greek_redistribution_status,
    )
    print("Lexical import complete.")
    print(f"Hebrew: {result['hebrew']} entries imported")
    print(f"Aramaic: {result['aramaic']} entries imported")
    print(f"Greek: {result['greek']} entries imported")
    print(f"Database: {result['path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
