"""Import license-verified lexical depth sources into the lexical database.

Accepted LX5 sources (pinned revisions):

* Open Scriptures HebrewLexicon ``BrownDriverBriggs.xml`` and
  ``LexicalIndex.xml`` (CC BY 4.0; underlying BDB/Strong's public domain).
* STEPBible ``TBESG`` (CC BY 4.0; Abbott-Smith-based brief lexicon).
* STEPBible ``TEHMC`` and ``TEGMC`` morphology code expansions (CC BY 4.0).

Excluded sources and reasons are recorded in ``lexical_source_decisions``
and in ``docs/lexicon-v1-lx5-report.md``. This tool never imports permission-
restricted STEPBible TBESH definitions, MACULA MARBLE/SDBH semantic domains
or senses, SBLGNT text, or proprietary dictionaries.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..importers.openscriptures_bdb import (
    build_bdb_depth_records,
    parse_bdb_xml,
    parse_lexical_index,
)
from ..importers.stepbible import (
    build_tbesg_depth_records,
    parse_morphology_codes,
)
from ..provenance import hash_source_paths
from ..schema import SCHEMA_VERSION, ensure_lexical_schema
from ..service import DEFAULT_LEXICAL_DATABASE_PATH

DEFAULT_BDB_REVISION = "21c9add13bc727d3a951361778e97e3ff7afd1ce"
DEFAULT_STEPBIBLE_REVISION = "5de0a47f35f0fc13dfe1430d104e5db8a4285f9c"

BDB_SOURCE_NAME = "Open Scriptures BDB/LexicalIndex"
TBESG_SOURCE_NAME = "STEPBible TBESG"
MORPH_SOURCE_NAME = "STEPBible TEHMC/TEGMC"

BDB_SOURCE_METADATA = {
    "source": BDB_SOURCE_NAME,
    "license": "CC BY 4.0",
    "attribution": "Open Scriptures Hebrew Bible Project (BDB and LexicalIndex)",
    "source_url": "https://github.com/openscriptures/HebrewLexicon",
    "license_url": "https://creativecommons.org/licenses/by/4.0/",
    "redistribution_status": (
        "CC BY 4.0 attribution required; underlying BDB (1906) and Strong's "
        "Hebrew dictionary text public domain; combined dataset distributed "
        "under CC BY-SA 4.0 with composite attribution and changes notice"
    ),
}

TBESG_SOURCE_METADATA = {
    "source": TBESG_SOURCE_NAME,
    "license": "CC BY 4.0",
    "attribution": "Tyndale House Cambridge and STEPBible.org (TBESG, based on Abbott-Smith)",
    "source_url": "https://github.com/STEPBible/STEPBible-Data",
    "license_url": "https://creativecommons.org/licenses/by/4.0/",
    "redistribution_status": (
        "CC BY 4.0 attribution required to Tyndale House and STEPBible.org; "
        "file header permits inclusion and reformatting with changes noted"
    ),
}

MORPH_SOURCE_METADATA = {
    "source": MORPH_SOURCE_NAME,
    "license": "CC BY 4.0",
    "attribution": "Tyndale House Cambridge and STEPBible.org (TEHMC/TEGMC morphology code expansions)",
    "source_url": "https://github.com/STEPBible/STEPBible-Data",
    "license_url": "https://creativecommons.org/licenses/by/4.0/",
    "redistribution_status": (
        "CC BY 4.0 attribution required to Tyndale House and STEPBible.org; "
        "file header permits inclusion and reformatting with changes noted"
    ),
}

SOURCE_DECISIONS: tuple[dict[str, Any], ...] = (
    {
        "source": "Open Scriptures HebrewLexicon (HebrewStrong.xml)",
        "upstream_url": "https://github.com/openscriptures/HebrewLexicon",
        "revision": DEFAULT_BDB_REVISION,
        "decision": "accepted",
        "license": "CC BY 4.0; underlying Strong's Hebrew dictionary public domain",
        "fields_imported": "Strong's Hebrew dictionary entries, transliteration, definitions, renderings (LX2/LX4)",
        "fields_excluded": "LexicalIndex TWOT reference numbers are used for grouping only; no TWOT definition text is imported",
        "reason": "License verified at pinned revision in readme.md; attribution Open Scriptures Hebrew Bible Project",
    },
    {
        "source": "Open Scriptures BrownDriverBriggs.xml + LexicalIndex.xml",
        "upstream_url": "https://github.com/openscriptures/HebrewLexicon",
        "revision": DEFAULT_BDB_REVISION,
        "decision": "accepted",
        "license": "CC BY 4.0; underlying BDB (1906) public domain",
        "fields_imported": "BDB definitions, source-numbered senses, sense citations, LexicalIndex word-group root and related-lemma relationships",
        "fields_excluded": "TWOT numbers are not imported as definitions",
        "reason": "License verified at pinned revision in readme.md; attribution Open Scriptures Hebrew Bible Project",
    },
    {
        "source": "STEPBible TBESG",
        "upstream_url": "https://github.com/STEPBible/STEPBible-Data",
        "revision": DEFAULT_STEPBIBLE_REVISION,
        "decision": "accepted",
        "license": "CC BY 4.0",
        "fields_imported": "Abbott-Smith-based Greek definitions, source-numbered senses, sense citations, transliteration, gloss",
        "fields_excluded": "No non-Greek rows; no extended numbers outside the pinned Strong's Greek range",
        "reason": "File header and repository README grant CC BY 4.0 inclusion and reformatting with attribution to Tyndale House and STEPBible.org",
    },
    {
        "source": "STEPBible TEHMC/TEGMC",
        "upstream_url": "https://github.com/STEPBible/STEPBible-Data",
        "revision": DEFAULT_STEPBIBLE_REVISION,
        "decision": "accepted",
        "license": "CC BY 4.0",
        "fields_imported": "Hebrew, Aramaic, and Greek morphology code expansions and examples",
        "fields_excluded": "Brief lexical morphology codes (with namespace prefixes) are not imported",
        "reason": "File headers grant CC BY 4.0 inclusion with attribution to Tyndale House and STEPBible.org",
    },
    {
        "source": "STEPBible TBESH",
        "upstream_url": "https://github.com/STEPBible/STEPBible-Data",
        "revision": DEFAULT_STEPBIBLE_REVISION,
        "decision": "excluded",
        "license": "File header states permission should be gained from Online Bible before definitions are applied",
        "fields_imported": "",
        "fields_excluded": "All TBESH definitions",
        "reason": "Permission-restricted component field per upstream file header; excluded without explicit clearance",
    },
    {
        "source": "STEPBible TAHOT/TAGNT/TVTMS/TFLSJ",
        "upstream_url": "https://github.com/STEPBible/STEPBible-Data",
        "revision": DEFAULT_STEPBIBLE_REVISION,
        "decision": "excluded",
        "license": "CC BY 4.0 (repository-level and file headers)",
        "fields_imported": "",
        "fields_excluded": "All fields",
        "reason": "Not required for LX5: Hebrew tokens come from OSHB, Greek tokens from MorphGNT, versification from OSHB VerseMap; TFLSJ is large and would duplicate Greek data already supplied by TBESG. Kept out to avoid unnecessary dataset size.",
    },
    {
        "source": "MACULA Greek component fields",
        "upstream_url": "https://github.com/Clear-Bible/macula-greek",
        "revision": "8423afe47b9e8f24b7772e808af45c7159a6fe7e",
        "decision": "accepted",
        "license": "CC BY 4.0 (Biblica, Inc. / Clear Bible) for Clear mapping fields",
        "fields_imported": "Strong's/lemma token mapping and surface-form compatibility evidence only (LX2)",
        "fields_excluded": "@gloss (Berean public domain; not imported), @ln/@domain (MARBLE used with permission; not cleared), SBLGNT text (not imported from MACULA), Clear wordsense numbers (no definitions; not imported)",
        "reason": "Repository LICENSE permits CC BY 4.0 Clear fields; component fields with separate terms or permission status are excluded",
    },
    {
        "source": "MACULA Greek MARBLE @ln/@domain and semantic-domain fields",
        "upstream_url": "https://github.com/Clear-Bible/macula-greek",
        "revision": "8423afe47b9e8f24b7772e808af45c7159a6fe7e",
        "decision": "excluded",
        "license": "MARBLE word sense data used with permission; not CC BY 4.0",
        "fields_imported": "",
        "fields_excluded": "@ln, @domain, semantic-domain and word-sense fields",
        "reason": "Permission-based component fields are not cleared for redistribution; excluded",
    },
    {
        "source": "MACULA Hebrew",
        "upstream_url": "https://github.com/Clear-Bible/macula-hebrew",
        "revision": "47db250bd55d0d8577f2a94fba114ef16c35b23c",
        "decision": "excluded",
        "license": "CC BY 4.0 repository license; SDBH semantic domains/senses used with permission",
        "fields_imported": "",
        "fields_excluded": "All fields; @sdbh/@lexdomain/@coredomain/@contextualdomain/@SenseNumber permission-based semantic fields",
        "reason": "No additional cleared field is needed by LX5; semantic domains/senses are derived from SDBH (permission-based) and are excluded",
    },
    {
        "source": "Abbott-Smith Greek lexicon (standalone digital editions)",
        "upstream_url": "https://github.com/STEPBible/STEPBible-Data",
        "revision": DEFAULT_STEPBIBLE_REVISION,
        "decision": "excluded",
        "license": "Original Abbott-Smith (1922) public domain; digital edition terms vary",
        "fields_imported": "",
        "fields_excluded": "No separate digital edition is imported",
        "reason": "Evaluated and reached through STEPBible TBESG (CC BY 4.0, Abbott-Smith-based) at a pinned revision; direct third-party digital editions have varying terms and are not needed",
    },
    {
        "source": "Perseus LSJ / Middle Liddell",
        "upstream_url": "https://www.perseus.tufts.edu/hopper/",
        "revision": "not imported",
        "decision": "excluded",
        "license": "Perseus-derived texts CC BY-SA (verify current terms)",
        "fields_imported": "",
        "fields_excluded": "All fields",
        "reason": "Share-alike terms and size not needed for LX5; STEPBible TBESG provides the accepted Greek lexical depth",
    },
    {
        "source": "Proprietary dictionaries (BDAG, HALOT, TWOT, NIDNTT)",
        "upstream_url": "proprietary",
        "revision": "not applicable",
        "decision": "excluded",
        "license": "Proprietary / permission required",
        "fields_imported": "",
        "fields_excluded": "All fields",
        "reason": "Prohibited proprietary sources; no text, senses, or definitions imported",
    },
)


def import_lexical_depth(
    database_path: str | Path = DEFAULT_LEXICAL_DATABASE_PATH,
    *,
    bdb_path: str | Path,
    lexical_index_path: str | Path,
    tbesg_path: str | Path,
    tehmc_path: str | Path,
    tegmc_path: str | Path,
    bdb_revision: str = DEFAULT_BDB_REVISION,
    stepbible_revision: str = DEFAULT_STEPBIBLE_REVISION,
    source_decisions: tuple[dict[str, Any], ...] = SOURCE_DECISIONS,
) -> dict[str, Any]:
    """Import verified BDB/LexicalIndex and STEPBible depth records."""

    database = Path(database_path)
    if not database.is_file():
        raise FileNotFoundError(f"lexical SQLite database not found: {database}")
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    now = datetime.now(timezone.utc).isoformat()
    try:
        ensure_lexical_schema(connection)
        valid_entries = {
            (str(row["language"]), str(row["strongs_number"]))
            for row in connection.execute(
                """
                SELECT language, strongs_number FROM lexical_entries
                WHERE TRIM(COALESCE(strongs_number, '')) <> ''
                """
            )
        }
        bdb_entries = parse_bdb_xml(bdb_path)
        index_entries = parse_lexical_index(lexical_index_path)
        bdb_records = build_bdb_depth_records(
            bdb_entries=bdb_entries,
            index_entries=index_entries,
            source=BDB_SOURCE_NAME,
            revision=bdb_revision,
            valid_entries=valid_entries,
        )
        tbesg_records = build_tbesg_depth_records(
            tbesg_path=tbesg_path,
            source=TBESG_SOURCE_NAME,
            revision=stepbible_revision,
            valid_entries=valid_entries,
        )
        morphology_records = parse_morphology_codes(
            tehmc_path=tehmc_path,
            tegmc_path=tegmc_path,
            source=MORPH_SOURCE_NAME,
        )

        bdb_hash = hash_source_paths([bdb_path, lexical_index_path])
        tbesg_hash = hash_source_paths([tbesg_path])
        morph_hash = hash_source_paths([tehmc_path, tegmc_path])
        bdb_source = {
            **BDB_SOURCE_METADATA,
            "source_file": f"{Path(bdb_path).name};{Path(lexical_index_path).name}",
            "revision": bdb_revision,
            "content_hash": bdb_hash,
        }
        tbesg_source = {
            **TBESG_SOURCE_METADATA,
            "source_file": Path(tbesg_path).name,
            "revision": stepbible_revision,
            "content_hash": tbesg_hash,
        }
        morph_source = {
            **MORPH_SOURCE_METADATA,
            "source_file": f"{Path(tehmc_path).name};{Path(tegmc_path).name}",
            "revision": stepbible_revision,
            "content_hash": morph_hash,
        }

        with connection:
            for source in (bdb_source, tbesg_source, morph_source):
                connection.execute(
                    """
                    INSERT INTO lexical_sources
                        (source, license, attribution, source_url, revision,
                         imported_at, source_file, license_url,
                         redistribution_status, content_hash, retrieved_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(source) DO UPDATE SET
                        license = excluded.license,
                        attribution = excluded.attribution,
                        source_url = excluded.source_url,
                        revision = excluded.revision,
                        imported_at = excluded.imported_at,
                        source_file = excluded.source_file,
                        license_url = excluded.license_url,
                        redistribution_status = excluded.redistribution_status,
                        content_hash = excluded.content_hash,
                        retrieved_at = excluded.retrieved_at
                    """,
                    (
                        source["source"],
                        source["license"],
                        source["attribution"],
                        source["source_url"],
                        source["revision"],
                        now,
                        source["source_file"],
                        source["license_url"],
                        source["redistribution_status"],
                        source["content_hash"],
                        now,
                    ),
                )

            # Rebuild depth tables deterministically.
            for table in (
                "lexical_sense_citations",
                "lexical_senses",
                "lexical_semantic_domains",
                "lexical_relations",
                "lexical_expanded_entries",
                "lexical_morphology_explanations",
                "lexical_source_decisions",
            ):
                connection.execute(f"DELETE FROM {table}")

            connection.executemany(
                """
                INSERT INTO lexical_expanded_entries
                    (id, language, strongs_number, source, source_entry_id,
                     source_label, lemma, transliteration, part_of_speech,
                     definition, short_gloss, license, attribution, source_revision)
                VALUES
                    (:id, :language, :strongs_number, :source, :source_entry_id,
                     :source_label, :lemma, :transliteration, :part_of_speech,
                     :definition, :short_gloss, :license, :attribution, :source_revision)
                """,
                bdb_records["expanded_entries"] + tbesg_records["expanded_entries"],
            )
            connection.executemany(
                """
                INSERT INTO lexical_senses
                    (id, expanded_entry_id, language, strongs_number, source,
                     sense_number, label, definition, source_locator, sort_order,
                     license, attribution)
                VALUES
                    (:id, :expanded_entry_id, :language, :strongs_number, :source,
                     :sense_number, :label, :definition, :source_locator, :sort_order,
                     :license, :attribution)
                """,
                bdb_records["senses"] + tbesg_records["senses"],
            )
            connection.executemany(
                """
                INSERT INTO lexical_sense_citations
                    (id, sense_id, expanded_entry_id, language, strongs_number,
                     book, chapter, verse, source_reference, source, license, attribution)
                VALUES
                    (:id, :sense_id, :expanded_entry_id, :language, :strongs_number,
                     :book, :chapter, :verse, :source_reference, :source, :license, :attribution)
                """,
                bdb_records["citations"] + tbesg_records["citations"],
            )
            connection.executemany(
                """
                INSERT INTO lexical_relations
                    (id, language, strongs_number, related_language,
                     related_strongs_number, related_lemma, related_source_entry_id,
                     relation_type, source_entry_id, source, license, attribution, note)
                VALUES
                    (:id, :language, :strongs_number, :related_language,
                     :related_strongs_number, :related_lemma, :related_source_entry_id,
                     :relation_type, :source_entry_id, :source, :license, :attribution, :note)
                """,
                bdb_records["relations"],
            )
            connection.executemany(
                """
                INSERT INTO lexical_morphology_explanations
                    (id, language, code, code_system, source_explanation,
                     example, source, license, attribution)
                VALUES
                    (:id, :language, :code, :code_system, :source_explanation,
                     :example, :source, :license, :attribution)
                """,
                morphology_records,
            )
            connection.executemany(
                """
                INSERT INTO lexical_source_decisions
                    (source, upstream_url, revision, decision, license,
                     fields_imported, fields_excluded, reason)
                VALUES
                    (:source, :upstream_url, :revision, :decision, :license,
                     :fields_imported, :fields_excluded, :reason)
                """,
                source_decisions,
            )
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        return {
            "database": str(database),
            "bdb": bdb_records["stats"],
            "tbesg": tbesg_records["stats"],
            "morphology_explanations": len(morphology_records),
            "relations": len(bdb_records["relations"]),
            "source_decisions": len(source_decisions),
            "sources": [
                {
                    "source": source["source"],
                    "revision": source["revision"],
                    "content_hash": source["content_hash"],
                }
                for source in (bdb_source, tbesg_source, morph_source)
            ],
        }
    finally:
        connection.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=Path(DEFAULT_LEXICAL_DATABASE_PATH))
    parser.add_argument("--bdb", type=Path, required=True)
    parser.add_argument("--lexical-index", type=Path, required=True)
    parser.add_argument("--tbesg", type=Path, required=True)
    parser.add_argument("--tehmc", type=Path, required=True)
    parser.add_argument("--tegmc", type=Path, required=True)
    parser.add_argument("--bdb-revision", default=DEFAULT_BDB_REVISION)
    parser.add_argument("--stepbible-revision", default=DEFAULT_STEPBIBLE_REVISION)
    args = parser.parse_args(argv)
    result = import_lexical_depth(
        args.database,
        bdb_path=args.bdb,
        lexical_index_path=args.lexical_index,
        tbesg_path=args.tbesg,
        tehmc_path=args.tehmc,
        tegmc_path=args.tegmc,
        bdb_revision=args.bdb_revision,
        stepbible_revision=args.stepbible_revision,
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
