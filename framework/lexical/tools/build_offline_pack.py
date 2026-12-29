"""Build the optional offline lexical data pack for the PLAISIO PWA.

The pack is a deterministic, compact JSON document compressed with gzip
(mtime 0).  It is generated from the canonical lexical SQLite database and
contains only license-cleared lexical data already present in that database:
concise dictionary entries, expanded source depth, verse tokens, morphology
decoding, renderings, versification mappings, coverage gaps, and source
attribution.

It is not a copy of the SQLite database, never includes translation text, and
is never downloaded automatically by the browser.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable, Sequence

from framework.canonical_library.lexicon_morphology import explain_morphology
from framework.lexical.provenance import DATASET_LOGICAL_SHA256_KEY

DEFAULT_DATABASE = Path(__file__).resolve().parents[1] / "database" / "lexicon.sqlite"
DEFAULT_DATABASE_MANIFEST = DEFAULT_DATABASE.with_name("lexicon.manifest.json")
DEFAULT_RENDERINGS = Path(__file__).resolve().parents[1] / "database" / "renderings.json.gz"
DEFAULT_OUTPUT = (
    Path(__file__).resolve().parents[3]
    / "bhf_web"
    / "static"
    / "data"
    / "lexicon"
    / "lexicon-pack.json.gz"
)
DEFAULT_MANIFEST = DEFAULT_OUTPUT.with_name("lexicon-pack.manifest.json")

PACK_FORMAT_VERSION = 1
PACK_ID = "lexicon"
MAX_PACK_GZIP_BYTES = 10_000_000

BOOKS = (
    "Genesis", "Exodus", "Leviticus", "Numbers", "Deuteronomy", "Joshua",
    "Judges", "Ruth", "1 Samuel", "2 Samuel", "1 Kings", "2 Kings",
    "1 Chronicles", "2 Chronicles", "Ezra", "Nehemiah", "Esther", "Job",
    "Psalms", "Proverbs", "Ecclesiastes", "Song of Songs", "Isaiah",
    "Jeremiah", "Lamentations", "Ezekiel", "Daniel", "Hosea", "Joel",
    "Amos", "Obadiah", "Jonah", "Micah", "Nahum", "Habakkuk", "Zephaniah",
    "Haggai", "Zechariah", "Malachi", "Matthew", "Mark", "Luke", "John",
    "Acts", "Romans", "1 Corinthians", "2 Corinthians", "Galatians",
    "Ephesians", "Philippians", "Colossians", "1 Thessalonians",
    "2 Thessalonians", "1 Timothy", "2 Timothy", "Titus", "Philemon",
    "Hebrews", "James", "1 Peter", "2 Peter", "1 John", "2 John", "3 John",
    "Jude", "Revelation",
)
LANGUAGES = ("hebrew", "aramaic", "greek")


class _StringTable:
    """Deterministic string interning table sorted by first insertion order."""

    def __init__(self) -> None:
        self._values: list[str] = []
        self._index: dict[str, int] = {}

    def intern(self, value: object) -> int:
        text = "" if value is None else str(value)
        existing = self._index.get(text)
        if existing is not None:
            return existing
        index = len(self._values)
        self._values.append(text)
        self._index[text] = index
        return index

    def values(self) -> list[str]:
        return list(self._values)


def _rows(connection: sqlite3.Connection, query: str, parameters: Sequence[Any] = ()) -> list[dict[str, Any]]:
    return [dict(row) for row in connection.execute(query, tuple(parameters)).fetchall()]


def _renderings(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        payload = json.load(handle)
    entries = payload.get("entries") if isinstance(payload, dict) else None
    return entries if isinstance(entries, dict) else {}


def _load_database_manifest(
    database: Path, connection: sqlite3.Connection
) -> dict[str, Any]:
    """Load the manifest next to the database or the packaged lexical archive.

    When the packaged SQLite file is absent, ``bundled_lexical_database_path``
    materializes it in the runtime directory without a sibling manifest. The
    packaged manifest is accepted only when the database carries the same
    stamped dataset logical hash, so other databases still fail closed.
    """

    siblings = (database.with_name("lexicon.manifest.json"), DEFAULT_DATABASE_MANIFEST)
    for index, manifest_path in enumerate(siblings):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(manifest, dict):
            continue
        if index == 0:
            return manifest
        expected = str(manifest.get("logical_sha256") or "").strip()
        if not expected:
            continue
        try:
            row = connection.execute(
                "SELECT value FROM lexical_metadata WHERE key = ?",
                (DATASET_LOGICAL_SHA256_KEY,),
            ).fetchone()
        except sqlite3.Error:
            continue
        if row is not None and str(row[0] or "").strip() == expected:
            return manifest
    return {}


def build_pack_payload(
    database_path: str | Path,
    *,
    renderings_path: str | Path | None = None,
) -> dict[str, Any]:
    """Return the complete deterministic offline pack payload."""

    database = Path(database_path)
    if not database.is_file():
        raise FileNotFoundError(f"Lexical database is not available: {database}")

    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    database_manifest: dict[str, Any] = {}
    try:
        database_manifest = _load_database_manifest(database, connection)
        books = list(BOOKS)
        book_index = {book: index for index, book in enumerate(books)}
        for row in connection.execute(
            "SELECT DISTINCT book FROM verse_words ORDER BY book"
        ).fetchall():
            name = str(row[0])
            if name not in book_index:
                books.append(name)
                book_index[name] = len(books) - 1
        languages = list(LANGUAGES)
        language_index = {name: index for index, name in enumerate(languages)}

        sources = _rows(
            connection,
            """
            SELECT source, license, license_url, attribution, source_url,
                   revision, redistribution_status
            FROM lexical_sources ORDER BY source
            """,
        )
        source_index = {
            str(item["source"]): index for index, item in enumerate(sources)
        }

        entries = _rows(
            connection,
            """
            SELECT id, language, strongs_number, lemma, transliteration,
                   pronunciation, definition, short_definition, root,
                   part_of_speech, morphology, semantic_domain, usage_notes,
                   source, license, normalized_lemma, normalized_transliteration,
                   normalized_lemma_exact
            FROM lexical_entries ORDER BY id
            """,
        )
        entry_transliteration = {
            int(entry["id"]): str(entry["transliteration"] or "")
            for entry in entries
        }
        tokens = _rows(
            connection,
            """
            SELECT book, chapter, verse, word_position, source_word_id,
                   language, surface_form, normalized_form, lemma,
                   normalized_lemma, transliteration, normalized_transliteration,
                   strongs_number, morphology_code, morphology_json,
                   lexicon_entry_id, source, normalized_lemma_exact,
                   strongs_source, resolution_status, resolution_reason,
                   source_lemma, dictionary_lemma, lemma_compatibility
            FROM verse_words
            ORDER BY book, chapter, verse, word_position, language, source_word_id
            """,
        )
        verse_map = _rows(
            connection,
            """
            SELECT book, token_chapter, token_verse, token_part,
                   english_chapter, english_verse, english_part,
                   mapping_type, relationship, mapping_origin, source,
                   source_word_id, reason
            FROM verse_map
            ORDER BY book, english_chapter, english_verse, token_chapter,
                     token_verse, source
            """,
        )
        coverage_gaps = _rows(
            connection,
            """
            SELECT book, chapter, verse, language, source, present_in,
                   absent_from, token_count, reason
            FROM lexical_coverage_gaps
            ORDER BY book, chapter, verse, language, source
            """,
        )
        source_decisions = [
            {
                "source": str(row["source"]),
                "decision": str(row["decision"]),
                "revision": str(row["revision"] or ""),
                "license": str(row["license"] or ""),
                "reason": str(row["reason"] or ""),
            }
            for row in connection.execute(
                "SELECT * FROM lexical_source_decisions ORDER BY source"
            ).fetchall()
        ]
        expanded_entries = _rows(
            connection,
            """
            SELECT id, language, strongs_number, source, source_entry_id,
                   source_label, lemma, transliteration, part_of_speech,
                   definition, short_gloss, license, attribution,
                   source_revision
            FROM lexical_expanded_entries ORDER BY id
            """,
        )
        senses = _rows(
            connection,
            """
            SELECT id, expanded_entry_id, language, strongs_number,
                   sense_number, label, definition, source_locator, sort_order,
                   license, attribution, source
            FROM lexical_senses ORDER BY expanded_entry_id, sort_order, id
            """,
        )
        citations = _rows(
            connection,
            """
            SELECT sense_id, expanded_entry_id, language, strongs_number,
                   book, chapter, verse, source_reference, source, license,
                   attribution
            FROM lexical_sense_citations
            ORDER BY language, strongs_number, book, chapter, verse,
                     sense_id, source_reference
            """,
        )
        relations = _rows(
            connection,
            """
            SELECT id, language, strongs_number, related_language,
                   related_strongs_number, related_lemma,
                   related_source_entry_id, relation_type, source_entry_id,
                   source, license, attribution, note
            FROM lexical_relations
            ORDER BY language, strongs_number, relation_type,
                     related_source_entry_id, related_lemma, id
            """,
        )
        classifications = _rows(
            connection,
            """
            SELECT language, source_lemma, strongs_number, entry_lemma,
                   macula_lemma, classification, compatibility, token_count,
                   evidence
            FROM lexical_mapping_classifications
            ORDER BY language, compatibility, source_lemma, strongs_number,
                     entry_lemma, macula_lemma
            """,
        )
        morphology_rows = {
            (str(row["language"]), str(row["code"])): row
            for row in connection.execute(
                "SELECT * FROM lexical_morphology_explanations ORDER BY language, code"
            ).fetchall()
        }
        token_morphology_json: dict[str, dict[str, Any]] = {}
        for row in connection.execute(
            "SELECT DISTINCT language, morphology_code, morphology_json FROM verse_words "
            "ORDER BY language, morphology_code"
        ).fetchall():
            code = str(row["morphology_code"] or "")
            key = f"{row['language']}:{code}"
            if key in token_morphology_json:
                continue
            try:
                parsed = json.loads(str(row["morphology_json"] or "{}"))
            except ValueError:
                parsed = {}
            token_morphology_json[key] = parsed if isinstance(parsed, dict) else {}

        strings = _StringTable()
        # Column arrays for entries.
        entry_columns: dict[str, list[Any]] = {
            "id": [], "lang": [], "strongs": [], "lemma": [],
            "translit": [], "pronunciation": [], "definition": [],
            "short_definition": [], "root": [], "pos": [], "morphology": [],
            "semantic_domain": [], "usage_notes": [], "source": [],
            "license": [], "normalized_lemma": [],
            "normalized_transliteration": [], "normalized_lemma_exact": [],
        }
        for entry in entries:
            entry_columns["id"].append(int(entry["id"]))
            entry_columns["lang"].append(
                language_index.get(str(entry["language"] or ""), -1)
            )
            for key, source_key in (
                ("strongs", "strongs_number"),
                ("lemma", "lemma"),
                ("translit", "transliteration"),
                ("pronunciation", "pronunciation"),
                ("definition", "definition"),
                ("short_definition", "short_definition"),
                ("root", "root"),
                ("pos", "part_of_speech"),
                ("morphology", "morphology"),
                ("semantic_domain", "semantic_domain"),
                ("usage_notes", "usage_notes"),
                ("source", "source"),
                ("license", "license"),
                ("normalized_lemma", "normalized_lemma"),
                ("normalized_transliteration", "normalized_transliteration"),
                ("normalized_lemma_exact", "normalized_lemma_exact"),
            ):
                entry_columns[key].append(strings.intern(entry.get(source_key)))

        token_columns: dict[str, list[Any]] = {
            "book": [], "chapter": [], "verse": [], "position": [],
            "lang": [], "surface": [], "lemma": [], "strongs": [],
            "morph": [], "entry": [], "source": [],
            "resolution_status": [], "resolution_reason": [],
        }
        token_transliteration_overrides: dict[str, str] = {}
        for token_index, token in enumerate(tokens):
            token_columns["book"].append(book_index.get(str(token["book"]), -1))
            token_columns["chapter"].append(int(token["chapter"]))
            token_columns["verse"].append(int(token["verse"]))
            token_columns["position"].append(int(token["word_position"]))
            token_columns["lang"].append(
                language_index.get(str(token["language"] or ""), -1)
            )
            entry_id = (
                int(token["lexicon_entry_id"])
                if token["lexicon_entry_id"] is not None
                else 0
            )
            token_columns["entry"].append(entry_id)
            token_transliteration = str(token.get("transliteration") or "")
            base_transliteration = entry_transliteration.get(entry_id, "")
            if token_transliteration != base_transliteration:
                token_transliteration_overrides[str(token_index)] = token_transliteration
            for key, source_key in (
                ("surface", "surface_form"),
                ("lemma", "lemma"),
                ("strongs", "strongs_number"),
                ("morph", "morphology_code"),
                ("source", "source"),
                ("resolution_status", "resolution_status"),
                ("resolution_reason", "resolution_reason"),
            ):
                token_columns[key].append(strings.intern(token.get(source_key)))

        verse_map_columns: dict[str, list[Any]] = {
            "book": [], "token_chapter": [], "token_verse": [],
            "token_part": [], "english_chapter": [], "english_verse": [],
            "english_part": [], "mapping_type": [], "relationship": [],
            "mapping_origin": [], "source": [], "reason": [],
        }
        for row in verse_map:
            verse_map_columns["book"].append(book_index.get(str(row["book"]), -1))
            verse_map_columns["token_chapter"].append(int(row["token_chapter"]))
            verse_map_columns["token_verse"].append(int(row["token_verse"]))
            verse_map_columns["english_chapter"].append(int(row["english_chapter"]))
            verse_map_columns["english_verse"].append(int(row["english_verse"]))
            for key in (
                "token_part", "english_part", "mapping_type", "relationship",
                "mapping_origin", "source", "reason",
            ):
                verse_map_columns[key].append(strings.intern(row.get(key)))

        expanded_columns: dict[str, list[Any]] = {
            "id": [], "lang": [], "strongs": [], "source": [],
            "source_entry_id": [], "source_label": [], "lemma": [],
            "translit": [], "pos": [], "definition": [], "short_gloss": [],
            "license": [], "attribution": [], "source_revision": [],
        }
        expanded_lookup: dict[str, int] = {}
        for index, row in enumerate(expanded_entries):
            expanded_lookup[str(row["id"])] = index
            expanded_columns["id"].append(strings.intern(row["id"]))
            expanded_columns["lang"].append(
                language_index.get(str(row["language"] or ""), -1)
            )
            expanded_columns["strongs"].append(strings.intern(row["strongs_number"]))
            expanded_columns["source"].append(strings.intern(row["source"]))
            expanded_columns["source_entry_id"].append(strings.intern(row["source_entry_id"]))
            expanded_columns["source_label"].append(strings.intern(row["source_label"]))
            expanded_columns["lemma"].append(strings.intern(row["lemma"]))
            expanded_columns["translit"].append(strings.intern(row["transliteration"]))
            expanded_columns["pos"].append(strings.intern(row["part_of_speech"]))
            expanded_columns["definition"].append(strings.intern(row["definition"]))
            expanded_columns["short_gloss"].append(strings.intern(row["short_gloss"]))
            expanded_columns["license"].append(strings.intern(row["license"]))
            expanded_columns["attribution"].append(strings.intern(row["attribution"]))
            expanded_columns["source_revision"].append(strings.intern(row["source_revision"]))

        sense_columns: dict[str, list[Any]] = {
            "id": [], "expanded": [], "sense_number": [], "label": [],
            "definition": [], "source_locator": [], "sort_order": [],
            "license": [], "attribution": [], "source": [],
        }
        sense_index: dict[str, int] = {}
        for index, row in enumerate(senses):
            sense_index[str(row["id"])] = index
            sense_columns["id"].append(strings.intern(row["id"]))
            sense_columns["expanded"].append(
                expanded_lookup.get(str(row["expanded_entry_id"]), -1)
            )
            sense_columns["sense_number"].append(strings.intern(row["sense_number"]))
            sense_columns["label"].append(strings.intern(row["label"]))
            sense_columns["definition"].append(strings.intern(row["definition"]))
            sense_columns["source_locator"].append(strings.intern(row["source_locator"]))
            sense_columns["sort_order"].append(int(row["sort_order"] or 0))
            sense_columns["license"].append(strings.intern(row["license"]))
            sense_columns["attribution"].append(strings.intern(row["attribution"]))
            sense_columns["source"].append(strings.intern(row["source"]))

        citation_columns: dict[str, list[Any]] = {
            "sense": [], "language": [], "strongs": [], "book": [],
            "chapter": [], "verse": [], "source_reference": [], "source": [],
        }
        for row in citations:
            citation_columns["sense"].append(sense_index.get(str(row["sense_id"]), -1))
            citation_columns["language"].append(
                language_index.get(str(row["language"] or ""), -1)
            )
            citation_columns["strongs"].append(strings.intern(row["strongs_number"]))
            citation_columns["book"].append(book_index.get(str(row["book"]), -1))
            citation_columns["chapter"].append(int(row["chapter"]))
            citation_columns["verse"].append(int(row["verse"]))
            citation_columns["source_reference"].append(
                strings.intern(row["source_reference"])
            )
            citation_columns["source"].append(strings.intern(row["source"]))

        relation_columns: dict[str, list[Any]] = {
            "id": [], "lang": [], "strongs": [], "related_lang": [],
            "related_strongs": [], "related_lemma": [],
            "related_source_entry_id": [], "relation_type": [],
            "source_entry_id": [], "source": [], "license": [],
            "attribution": [], "note": [],
        }
        for row in relations:
            relation_columns["id"].append(strings.intern(row["id"]))
            relation_columns["lang"].append(
                language_index.get(str(row["language"] or ""), -1)
            )
            relation_columns["strongs"].append(strings.intern(row["strongs_number"]))
            relation_columns["related_lang"].append(
                language_index.get(str(row["related_language"] or ""), -1)
            )
            relation_columns["related_strongs"].append(
                strings.intern(row["related_strongs_number"])
            )
            relation_columns["related_lemma"].append(
                strings.intern(row["related_lemma"])
            )
            relation_columns["related_source_entry_id"].append(
                strings.intern(row["related_source_entry_id"])
            )
            relation_columns["relation_type"].append(
                strings.intern(row["relation_type"])
            )
            relation_columns["source_entry_id"].append(
                strings.intern(row["source_entry_id"])
            )
            relation_columns["source"].append(strings.intern(row["source"]))
            relation_columns["license"].append(strings.intern(row["license"]))
            relation_columns["attribution"].append(strings.intern(row["attribution"]))
            relation_columns["note"].append(strings.intern(row["note"]))

        classification_columns: dict[str, list[Any]] = {
            "language": [], "source_lemma": [], "strongs": [],
            "entry_lemma": [], "macula_lemma": [], "classification": [],
            "compatibility": [], "token_count": [], "evidence": [],
        }
        for row in classifications:
            classification_columns["language"].append(
                language_index.get(str(row["language"] or ""), -1)
            )
            classification_columns["source_lemma"].append(
                strings.intern(row["source_lemma"])
            )
            classification_columns["strongs"].append(
                strings.intern(row["strongs_number"])
            )
            classification_columns["entry_lemma"].append(
                strings.intern(row["entry_lemma"])
            )
            classification_columns["macula_lemma"].append(
                strings.intern(row["macula_lemma"])
            )
            classification_columns["classification"].append(
                strings.intern(row["classification"])
            )
            classification_columns["compatibility"].append(
                strings.intern(row["compatibility"])
            )
            classification_columns["token_count"].append(int(row["token_count"] or 0))
            classification_columns["evidence"].append(strings.intern(row["evidence"]))

        # Morphology explanations keyed by "<language>:<code>".
        morphology_payloads: dict[str, dict[str, Any]] = {}
        for language in languages:
            codes = set(
                str(row["morphology_code"])
                for row in connection.execute(
                    "SELECT DISTINCT morphology_code FROM verse_words "
                    "WHERE language = ? AND TRIM(COALESCE(morphology_code, '')) != ''",
                    (language,),
                ).fetchall()
            )
            codes.update(
                str(row["morphology"])
                for row in connection.execute(
                    "SELECT DISTINCT morphology FROM lexical_entries "
                    "WHERE language = ? AND TRIM(COALESCE(morphology, '')) != ''",
                    (language,),
                ).fetchall()
            )
            for code in sorted(codes):
                explained = explain_morphology(language, code)
                explained["source_explanation"] = None
                explained["example"] = None
                explained["source"] = None
                explained["license"] = None
                explained["license_url"] = None
                explained["attribution"] = None
                explained["source_revision"] = None
                explained["source_url"] = None
                source_row = morphology_rows.get((language, code))
                if source_row is not None:
                    explained["source_explanation"] = str(
                        source_row["source_explanation"] or ""
                    )[:1200] or None
                    explained["example"] = str(source_row["example"] or "")[:400] or None
                    explained["source"] = source_row["source"]
                    explained["license"] = source_row["license"]
                    explained["attribution"] = source_row["attribution"]
                    source_name = str(source_row["source"] or "")
                    metadata = next(
                        (
                            item
                            for item in sources
                            if str(item["source"]) == source_name
                        ),
                        {},
                    )
                    explained["license_url"] = metadata.get("license_url")
                    explained["source_revision"] = metadata.get("revision")
                    explained["source_url"] = metadata.get("source_url")
                morphology_payloads[f"{language}:{code}"] = explained
    finally:
        connection.close()

    logical_sha = str(database_manifest.get("logical_sha256") or "")
    if not logical_sha:
        raise ValueError(
            "The lexical database manifest must record logical_sha256 before building the offline pack."
        )
    pack_version = f"lx6-{logical_sha[:16]}"
    payload = {
        "format_version": PACK_FORMAT_VERSION,
        "pack_id": PACK_ID,
        "pack_version": pack_version,
        "dataset_logical_sha256": logical_sha,
        "dataset_schema_version": int(database_manifest.get("schema_version") or 5),
        "books": books,
        "languages": languages,
        "sources": sources,
        "source_decisions": source_decisions,
        "coverage_gaps": coverage_gaps,
        "counts": {
            "entries": len(entries),
            "tokens": len(tokens),
            "verse_map": len(verse_map),
            "expanded_entries": len(expanded_entries),
            "senses": len(senses),
            "citations": len(citations),
            "relations": len(relations),
            "books": len(books),
            "sources": len(sources),
        },
        "limitations": {
            "semantic_domains": (
                "No license-cleared semantic-domain dataset is included. The online "
                "and offline responses show semantic domains as not available."
            ),
            "ckl_word_studies": (
                "Curated CKL research links are online-only and are not included in "
                "the offline lexical pack."
            ),
            "offline_scope": (
                "The offline pack contains the committed lexical dataset, including "
                "expanded source senses, but it is not a complete scholarly library. "
                "Source definitions give lexical range, not the meaning of every occurrence."
            ),
            "privacy": (
                "The offline pack contains only public lexical data. Imported Bible "
                "translations, notes, highlights, saved studies, and lexical selections "
                "remain device-local and are never uploaded or synchronized."
            ),
        },
        "strings": strings.values(),
        "tables": {
            "entries": entry_columns,
            "tokens": token_columns,
            "token_transliteration_overrides": token_transliteration_overrides,
            "verse_map": verse_map_columns,
            "expanded_entries": expanded_columns,
            "senses": sense_columns,
            "citations": citation_columns,
            "relations": relation_columns,
            "classifications": classification_columns,
            "morphology": morphology_payloads,
            "morphology_decoded": token_morphology_json,
            "renderings": _renderings(
                Path(renderings_path) if renderings_path else DEFAULT_RENDERINGS
            ),
        },
    }
    return payload


def compress_offline_pack(raw: bytes) -> bytes:
    """Compress pack JSON with a fixed, platform-independent gzip header.

    ``gzip.compress`` writes a platform-specific OS identifier byte on older
    Python versions, so a pack built on Linux differs from the committed
    artifact built on macOS. ``GzipFile`` always writes OS ``0xFF`` (unknown),
    and explicit ``filename``/``mtime``/``compresslevel`` values keep output
    byte-for-byte deterministic.
    """

    buffer = io.BytesIO()
    with gzip.GzipFile(
        filename="",
        mode="wb",
        compresslevel=9,
        fileobj=buffer,
        mtime=0,
    ) as handle:
        handle.write(raw)
    return buffer.getvalue()


def write_offline_pack(
    database_path: str | Path,
    output_path: str | Path = DEFAULT_OUTPUT,
    manifest_path: str | Path = DEFAULT_MANIFEST,
    *,
    renderings_path: str | Path | None = None,
) -> dict[str, Any]:
    """Write the deterministic gzip pack and its integrity manifest."""

    payload = build_pack_payload(database_path, renderings_path=renderings_path)
    raw = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    compressed = compress_offline_pack(raw)
    if len(compressed) > MAX_PACK_GZIP_BYTES:
        raise ValueError(
            f"Offline lexical pack is {len(compressed)} bytes gzip; "
            f"budget is {MAX_PACK_GZIP_BYTES} bytes."
        )
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(compressed)
    manifest = {
        "format_version": PACK_FORMAT_VERSION,
        "pack_id": PACK_ID,
        "pack_version": payload["pack_version"],
        "dataset_logical_sha256": payload["dataset_logical_sha256"],
        "dataset_schema_version": payload["dataset_schema_version"],
        "artifact": str(Path(output).relative_to(Path.cwd()))
        if Path(output).is_absolute() and Path(output).is_relative_to(Path.cwd())
        else str(output),
        "url": "/static/data/lexicon/lexicon-pack.json.gz",
        "bytes": len(compressed),
        "uncompressed_bytes": len(raw),
        "sha256": hashlib.sha256(compressed).hexdigest(),
        "compression": "gzip",
        "gzip_mtime": 0,
        "budget_bytes": MAX_PACK_GZIP_BYTES,
        "counts": payload["counts"],
        "books": payload["books"],
        "languages": payload["languages"],
        "requires_explicit_install": True,
        "auto_download": False,
        "contains_private_text": False,
        "routes": [
            "/api/lexicon/search",
            "/api/lexicon/entry",
            "/api/lexicon/entries/{entry_id}",
            "/api/lexicon/concordance",
            "/api/lexicon/verse-tokens",
            "/api/lexicon/options",
        ],
        "limitations": payload["limitations"],
    }
    manifest_output = Path(manifest_path)
    manifest_output.parent.mkdir(parents=True, exist_ok=True)
    manifest_output.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    parser.add_argument("--renderings", type=Path, default=DEFAULT_RENDERINGS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    args = parser.parse_args(list(argv) if argv is not None else None)
    manifest = write_offline_pack(
        args.database,
        args.output,
        args.manifest,
        renderings_path=args.renderings,
    )
    print("Offline lexical pack complete.")
    print(f"Artifact: {args.output} ({manifest['bytes']} bytes gzip)")
    print(f"Uncompressed: {manifest['uncompressed_bytes']} bytes")
    print(f"SHA-256: {manifest['sha256']}")
    print(f"Pack version: {manifest['pack_version']}")
    print(f"Books: {manifest['counts']['books']}; tokens: {manifest['counts']['tokens']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
