"""Read-only lexical coverage report by language, status, and morphology."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .validate_lexicon import validate_database


def coverage_report(database_path: str | Path) -> dict[str, Any]:
    report = validate_database(database_path)
    return {
        "path": report["path"],
        "schema_version": report["schema_version"],
        "integrity": report["integrity"],
        "entries": report["entries"],
        "entries_by_language": report["entries_by_language"],
        "sources": report["sources"],
        "source_provenance_complete": report["source_provenance_complete"],
        "source_provenance": report["source_provenance"],
        "tokens": {
            "total": report["verse_words"],
            "by_language": report["token_coverage_by_language"],
            "resolution_status_counts": report["resolution_status_counts"],
            "resolution_reason_counts": report["resolution_reason_counts"],
            "unresolved_token_strongs": report["unresolved_token_strongs"],
            "unresolved_token_lemmas": report["unresolved_token_lemmas"],
            "unresolved_lemma_only_tokens": report["unresolved_lemma_only_tokens"],
            "missing_resolution_status": report["tokens_missing_resolution_status"],
            "invalid_resolution_status": report["tokens_invalid_resolution_status"],
        },
        "morphology": {
            "parsed_codes": report["parsed_morphology_codes"],
            "unknown_codes": report["unknown_morphology_codes"],
            "by_language": report["morphology_by_language"],
        },
        "word_forms": {
            "total": report["word_forms"],
            "by_language": _word_form_counts(database_path),
        },
    }


def _word_form_counts(database_path: str | Path) -> dict[str, int]:
    import sqlite3

    counts = {"hebrew": 0, "aramaic": 0, "greek": 0}
    connection = sqlite3.connect(f"file:{Path(database_path)}?mode=ro", uri=True)
    try:
        for row in connection.execute(
            "SELECT language, COUNT(*) FROM word_forms GROUP BY language"
        ):
            counts[str(row[0])] = int(row[1])
    finally:
        connection.close()
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    report = coverage_report(args.database)
    text = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    if args.json or not args.output:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
