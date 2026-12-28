"""Bounded lexical depth queries for expanded entries, senses, and context.

All content here is read directly from the generated lexical database.  The
module never infers a contextual sense from an English translation or from
LX4 alignment candidates: contextual senses require an explicit citation in
an accepted scholarly source.
"""

from __future__ import annotations

import sqlite3
from typing import Any, Mapping

from framework.canonical_library.lexicon_morphology import explain_morphology

MAX_SENSES_PER_SOURCE = 80
MAX_RELATIONS = 60
MAX_CONTEXTUAL_SENSES = 20
MAX_DEFINITION_CHARS = 4000
MAX_SAMPLE_CITATIONS = 3

_DEPTH_SOURCE_LABELS = {
    "Open Scriptures BDB/LexicalIndex": "BDB (Brown-Driver-Briggs)",
    "STEPBible TBESG": "TBESG (STEPBible Brief Greek lexicon)",
    "STEPBible TEHMC/TEGMC": "STEPBible morphology expansions",
}

_ROOT_GUARDRAIL = (
    "Root and related-word links come from source word-group indexing. "
    "A historical root or related word does not determine a word's meaning "
    "in context; lexical meaning is established from attested usage and context."
)
_CONTEXTUAL_NOTE = (
    "Contextual senses are shown only when an accepted scholarly source "
    "explicitly cites this verse for a numbered sense. No citation does not "
    "mean the word has no meaning here."
)
_CONTEXTUAL_UNCERTAINTY_NOTE = (
    "More than one source sense cites this reference. The sources do not "
    "settle a single contextual sense here; compare the attested options "
    "rather than treating one as certain."
)
_SEMANTIC_DOMAIN_NOTE = (
    "No license-cleared semantic-domain dataset is imported in LX5. "
    "Semantic domains are not inferred from Strong's glosses or from English "
    "translations; entries show source definitions and numbered senses only."
)
_STRONGS_ONLY_NOTE = (
    "Only a Strong's gloss is available for this entry in the imported "
    "dataset. The gloss gives a general lexical range, not the meaning of "
    "every occurrence; no expanded source senses, root links, or contextual "
    "citations are available."
)


def _table_exists(connection: sqlite3.Connection, table: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone()
    return row is not None


def _clip(value: object, limit: int = MAX_DEFINITION_CHARS) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def _source_metadata(connection: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    if not _table_exists(connection, "lexical_sources"):
        return {}
    rows = connection.execute(
        """
        SELECT source, license, license_url, attribution, source_url,
               revision, redistribution_status
        FROM lexical_sources
        """
    ).fetchall()
    return {str(row["source"]): dict(row) for row in rows}


def _canonical_book(value: str | None) -> str | None:
    raw = " ".join(str(value or "").strip().casefold().split())
    if not raw:
        return None
    # Local import avoids a module cycle while reusing the API's canonical map.
    from .search import _BOOK_LOOKUP

    return _BOOK_LOOKUP.get(raw)


def _reference_payload(
    book: str | None, chapter: int | None, verse: int | None
) -> dict[str, Any] | None:
    if book is None or chapter is None or verse is None:
        return None
    try:
        chapter_int = int(chapter)
        verse_int = int(verse)
    except (TypeError, ValueError):
        return None
    canonical = _canonical_book(str(book))
    if not canonical or chapter_int < 1 or verse_int < 1:
        return None
    return {
        "book": canonical,
        "chapter": chapter_int,
        "verse": verse_int,
        "reference": f"{canonical} {chapter_int}:{verse_int}",
    }


def has_expanded_depth(
    connection: sqlite3.Connection, language: str, strongs_number: str | None
) -> bool:
    """Return True when expanded source data exists for this lexical identity."""

    strongs = str(strongs_number or "").strip().upper()
    if not strongs:
        return False
    if not _table_exists(connection, "lexical_expanded_entries"):
        return False
    try:
        row = connection.execute(
            """
            SELECT 1 FROM lexical_expanded_entries
            WHERE language = ? AND strongs_number = ?
            LIMIT 1
            """,
            (str(language or "").strip().lower(), strongs),
        ).fetchone()
    except sqlite3.Error:
        return False
    return row is not None


def contextual_sense_payload(
    connection: sqlite3.Connection,
    language: str,
    strongs_number: str | None,
    book: str | None,
    chapter: int | None,
    verse: int | None,
    *,
    limit: int = MAX_CONTEXTUAL_SENSES,
    definition_limit: int = MAX_DEFINITION_CHARS,
) -> dict[str, Any]:
    """Return source-cited contextual senses for one token reference."""

    reference = _reference_payload(book, chapter, verse)
    normalized_language = str(language or "").strip().lower()
    normalized_strongs = str(strongs_number or "").strip().upper()
    base: dict[str, Any] = {
        "status": "no_reference",
        "reference": reference,
        "language": normalized_language or None,
        "strongs_number": normalized_strongs or None,
        "items": [],
        "total": 0,
        "truncated": False,
        "limit": limit,
        "uncertain": False,
        "uncertainty_note": None,
        "note": _CONTEXTUAL_NOTE,
    }
    if reference is None:
        return base
    if not normalized_language or not normalized_strongs:
        base["status"] = "no_lexical_identity"
        base["note"] = (
            "This token has no resolved lexical identity, so no source-cited "
            "contextual sense can be looked up."
        )
        return base
    if not _table_exists(connection, "lexical_sense_citations"):
        base["status"] = "not_attested"
        return base

    rows = connection.execute(
        """
        SELECT c.id AS citation_id,
               c.book, c.chapter, c.verse, c.source_reference,
               c.source, c.license, c.attribution,
               e.id AS expanded_entry_id, e.source_label,
               e.source_entry_id, e.lemma, e.short_gloss,
               e.source_revision, e.license AS entry_license,
               e.attribution AS entry_attribution,
               s.id AS sense_id, s.sense_number, s.label,
               s.definition, s.source_locator, s.sort_order
        FROM lexical_sense_citations AS c
        JOIN lexical_senses AS s ON s.id = c.sense_id
        JOIN lexical_expanded_entries AS e ON e.id = c.expanded_entry_id
        WHERE c.language = ? AND c.strongs_number = ?
          AND c.book = ? AND c.chapter = ? AND c.verse = ?
        ORDER BY CASE e.source
                   WHEN 'Open Scriptures BDB/LexicalIndex' THEN 0
                   WHEN 'STEPBible TBESG' THEN 1
                   ELSE 2
                 END,
                 e.id, s.sort_order, s.id, c.id
        LIMIT ?
        """,
        (
            normalized_language,
            normalized_strongs,
            reference["book"],
            reference["chapter"],
            reference["verse"],
            int(limit) + 1,
        ),
    ).fetchall()
    total = len(rows)
    truncated = total > limit
    items: list[dict[str, Any]] = []
    sources = _source_metadata(connection)
    for row in rows[:limit]:
        source = str(row["source"])
        metadata = sources.get(source, {})
        items.append(
            {
                "citation_id": row["citation_id"],
                "sense_id": row["sense_id"],
                "expanded_entry_id": row["expanded_entry_id"],
                "source": source,
                "source_label": str(row["source_label"] or _DEPTH_SOURCE_LABELS.get(source, source)),
                "source_entry_id": row["source_entry_id"],
                "lemma": row["lemma"],
                "short_gloss": row["short_gloss"],
                "sense_number": row["sense_number"],
                "label": row["label"],
                "definition": _clip(row["definition"], definition_limit),
                "source_locator": row["source_locator"],
                "source_reference": row["source_reference"],
                "license": row["entry_license"] or row["license"],
                "license_url": metadata.get("license_url"),
                "attribution": row["entry_attribution"] or row["attribution"],
                "source_url": metadata.get("source_url"),
                "source_revision": row["source_revision"] or metadata.get("revision"),
            }
        )
    base["items"] = items
    base["total"] = total
    base["truncated"] = truncated
    if not items:
        base["status"] = "not_attested"
        return base
    base["status"] = "multiple_attested" if total > 1 else "attested"
    base["uncertain"] = total > 1
    if total > 1:
        base["uncertainty_note"] = _CONTEXTUAL_UNCERTAINTY_NOTE
    return base


def morphology_payload(
    connection: sqlite3.Connection,
    language: str | None,
    code: str | None,
) -> dict[str, Any]:
    """Decode a morphology code and append a pinned source expansion if any."""

    normalized_language = str(language or "").strip().lower()
    raw_code = str(code or "").strip()
    explained = explain_morphology(normalized_language, raw_code)
    explained["source_explanation"] = None
    explained["source"] = None
    explained["license"] = None
    explained["license_url"] = None
    explained["attribution"] = None
    explained["source_revision"] = None
    explained["source_url"] = None
    if not raw_code or not _table_exists(connection, "lexical_morphology_explanations"):
        return explained
    try:
        row = connection.execute(
            """
            SELECT m.id, m.source_explanation, m.example, m.source,
                   m.license, m.attribution,
                   s.license_url, s.revision, s.source_url
            FROM lexical_morphology_explanations AS m
            LEFT JOIN lexical_sources AS s ON s.source = m.source
            WHERE m.language = ? AND m.code = ?
            ORDER BY m.source, m.id
            LIMIT 1
            """,
            (normalized_language, raw_code),
        ).fetchone()
    except sqlite3.Error:
        return explained
    if row is None:
        return explained
    explained["source_explanation"] = _clip(row["source_explanation"], 1200)
    explained["example"] = _clip(row["example"], 400) or None
    explained["source"] = row["source"]
    explained["license"] = row["license"]
    explained["license_url"] = row["license_url"]
    explained["attribution"] = row["attribution"]
    explained["source_revision"] = row["revision"]
    explained["source_url"] = row["source_url"]
    return explained


def _expanded_sources(
    connection: sqlite3.Connection, language: str, strongs_number: str
) -> list[dict[str, Any]]:
    if not _table_exists(connection, "lexical_expanded_entries"):
        return []
    sources = _source_metadata(connection)
    rows = connection.execute(
        """
        SELECT id, language, strongs_number, source, source_entry_id,
               source_label, lemma, transliteration, part_of_speech,
               definition, short_gloss, license, attribution, source_revision
        FROM lexical_expanded_entries
        WHERE language = ? AND strongs_number = ?
        ORDER BY CASE source
                   WHEN 'Open Scriptures BDB/LexicalIndex' THEN 0
                   WHEN 'STEPBible TBESG' THEN 1
                   ELSE 2
                 END,
                 id
        """,
        (language, strongs_number),
    ).fetchall()
    if not rows:
        return []
    expanded_ids = [row["id"] for row in rows]
    placeholders = ",".join("?" for _ in expanded_ids)
    all_sense_rows = connection.execute(
        f"""
        SELECT id, expanded_entry_id, sense_number, label, definition,
               source_locator, sort_order, license, attribution
        FROM lexical_senses
        WHERE expanded_entry_id IN ({placeholders})
        ORDER BY expanded_entry_id, sort_order, id
        """,
        tuple(expanded_ids),
    ).fetchall()
    senses_by_entry: dict[str, list[Any]] = {str(item): [] for item in expanded_ids}
    for sense_row in all_sense_rows:
        senses_by_entry.setdefault(str(sense_row["expanded_entry_id"]), []).append(sense_row)
    sampled_sense_ids = [
        str(sense["id"])
        for sense_list in senses_by_entry.values()
        for sense in sense_list[:MAX_SENSES_PER_SOURCE]
    ]
    citations_by_sense: dict[str, list[dict[str, Any]]] = {}
    if sampled_sense_ids and _table_exists(connection, "lexical_sense_citations"):
        placeholders = ",".join("?" for _ in sampled_sense_ids)
        citation_rows = connection.execute(
            f"""
            SELECT sense_id, book, chapter, verse, source_reference
            FROM (
                SELECT sense_id, book, chapter, verse, source_reference,
                       ROW_NUMBER() OVER (
                           PARTITION BY sense_id
                           ORDER BY book, chapter, verse
                       ) AS sample_rank
                FROM lexical_sense_citations
                WHERE sense_id IN ({placeholders})
            )
            WHERE sample_rank <= ?
            ORDER BY sense_id, book, chapter, verse
            """,
            (*sampled_sense_ids, MAX_SAMPLE_CITATIONS),
        ).fetchall()
        for item in citation_rows:
            citations_by_sense.setdefault(str(item["sense_id"]), []).append(
                {
                    "reference": f"{item['book']} {item['chapter']}:{item['verse']}",
                    "book": item["book"],
                    "chapter": int(item["chapter"]),
                    "verse": int(item["verse"]),
                    "source_reference": item["source_reference"],
                }
            )
    result: list[dict[str, Any]] = []
    for row in rows:
        source = str(row["source"])
        metadata = sources.get(source, {})
        all_senses = senses_by_entry.get(str(row["id"]), [])
        senses_truncated = len(all_senses) > MAX_SENSES_PER_SOURCE
        senses: list[dict[str, Any]] = []
        for sense in all_senses[:MAX_SENSES_PER_SOURCE]:
            citations = list(citations_by_sense.get(str(sense["id"]), []))
            senses.append(
                {
                    "id": sense["id"],
                    "sense_number": sense["sense_number"],
                    "label": sense["label"],
                    "definition": _clip(sense["definition"]),
                    "source_locator": sense["source_locator"],
                    "sample_citations": citations,
                    "license": sense["license"] or row["license"],
                    "attribution": sense["attribution"] or row["attribution"],
                }
            )
        result.append(
            {
                "id": row["id"],
                "source": source,
                "source_label": str(
                    row["source_label"] or _DEPTH_SOURCE_LABELS.get(source, source)
                ),
                "source_entry_id": row["source_entry_id"],
                "lemma": row["lemma"],
                "transliteration": row["transliteration"],
                "part_of_speech": row["part_of_speech"],
                "definition": _clip(row["definition"]),
                "short_gloss": row["short_gloss"],
                "senses": senses,
                "senses_total": len(all_senses),
                "senses_truncated": senses_truncated,
                "senses_limit": MAX_SENSES_PER_SOURCE,
                "provenance": {
                    "source": source,
                    "license": row["license"],
                    "license_url": metadata.get("license_url"),
                    "attribution": row["attribution"],
                    "revision": row["source_revision"] or metadata.get("revision"),
                    "source_url": metadata.get("source_url"),
                    "redistribution_status": metadata.get("redistribution_status"),
                    "source_entry_id": row["source_entry_id"],
                },
            }
        )
    return result


def _semantic_domains(
    connection: sqlite3.Connection, language: str, strongs_number: str
) -> list[dict[str, Any]]:
    if not _table_exists(connection, "lexical_semantic_domains"):
        return []
    sources = _source_metadata(connection)
    rows = connection.execute(
        """
        SELECT id, expanded_entry_id, domain_code, domain_label, source,
               license, attribution, source_revision
        FROM lexical_semantic_domains
        WHERE language = ? AND strongs_number = ?
        ORDER BY domain_code, source, id
        LIMIT 40
        """,
        (language, strongs_number),
    ).fetchall()
    result = []
    for row in rows:
        metadata = sources.get(str(row["source"]), {})
        result.append(
            {
                "id": row["id"],
                "expanded_entry_id": row["expanded_entry_id"],
                "domain_code": row["domain_code"],
                "domain_label": row["domain_label"],
                "source": row["source"],
                "license": row["license"],
                "license_url": metadata.get("license_url"),
                "attribution": row["attribution"],
                "source_revision": row["source_revision"],
                "source_url": metadata.get("source_url"),
            }
        )
    return result


def _relations(
    connection: sqlite3.Connection, language: str, strongs_number: str
) -> dict[str, Any]:
    if not _table_exists(connection, "lexical_relations"):
        return {"items": [], "total": 0, "truncated": False, "limit": MAX_RELATIONS}
    sources = _source_metadata(connection)
    rows = connection.execute(
        """
        SELECT id, related_language, related_strongs_number, related_lemma,
               related_source_entry_id, relation_type, source_entry_id,
               source, license, attribution, note
        FROM lexical_relations
        WHERE language = ? AND strongs_number = ?
        ORDER BY CASE relation_type WHEN 'root' THEN 0 ELSE 1 END,
                 related_source_entry_id, related_lemma, id
        LIMIT ?
        """,
        (language, strongs_number, MAX_RELATIONS + 1),
    ).fetchall()
    truncated = len(rows) > MAX_RELATIONS
    result: list[dict[str, Any]] = []
    for row in rows[:MAX_RELATIONS]:
        metadata = sources.get(str(row["source"]), {})
        result.append(
            {
                "id": row["id"],
                "relation_type": row["relation_type"],
                "related_language": row["related_language"] or None,
                "related_strongs_number": row["related_strongs_number"] or None,
                "related_lemma": row["related_lemma"] or None,
                "related_source_entry_id": row["related_source_entry_id"] or None,
                "source_entry_id": row["source_entry_id"] or None,
                "source": row["source"],
                "license": row["license"],
                "license_url": metadata.get("license_url"),
                "attribution": row["attribution"],
                "revision": metadata.get("revision"),
                "source_url": metadata.get("source_url"),
                "note": row["note"],
            }
        )
    return {
        "items": result,
        "total": len(rows),
        "truncated": truncated,
        "limit": MAX_RELATIONS,
    }


def entry_depth_payload(
    connection: sqlite3.Connection,
    language: str,
    strongs_number: str | None,
    *,
    book: str | None = None,
    chapter: int | None = None,
    verse: int | None = None,
) -> dict[str, Any]:
    """Build the bounded expanded lexical-depth payload for one entry."""

    normalized_language = str(language or "").strip().lower()
    normalized_strongs = str(strongs_number or "").strip().upper()
    expanded_sources = (
        _expanded_sources(connection, normalized_language, normalized_strongs)
        if normalized_strongs
        else []
    )
    semantic_domains = (
        _semantic_domains(connection, normalized_language, normalized_strongs)
        if normalized_strongs
        else []
    )
    relations_payload = (
        _relations(connection, normalized_language, normalized_strongs)
        if normalized_strongs
        else {"items": [], "total": 0, "truncated": False, "limit": MAX_RELATIONS}
    )
    contextual = contextual_sense_payload(
        connection,
        normalized_language,
        normalized_strongs or None,
        book,
        chapter,
        verse,
    )
    has_expanded = bool(expanded_sources)
    relation_groups = {"root": [], "related_lemma": [], "other": []}
    for item in relations_payload["items"]:
        relation_type = str(item.get("relation_type") or "")
        if relation_type == "root":
            relation_groups["root"].append(item)
        elif relation_type == "related_lemma":
            relation_groups["related_lemma"].append(item)
        else:
            relation_groups["other"].append(item)
    sense_source_summary = [
        {
            "source": item["source"],
            "source_label": item["source_label"],
            "sense_count": item["senses_total"],
        }
        for item in expanded_sources
    ]
    return {
        "status": "expanded" if has_expanded else "strongs_gloss_only",
        "display_status": (
            "Expanded scholarly lexical data"
            if has_expanded
            else "Strong's gloss only"
        ),
        "notice": (
            "Definitions and numbered senses come from the cited scholarly "
            "sources. They show the source's lexical range, not automatically "
            "the meaning of every occurrence."
            if has_expanded
            else _STRONGS_ONLY_NOTE
        ),
        "expanded_entries": expanded_sources,
        "sources": [
            {
                "source": item["source"],
                "source_label": item["source_label"],
                "provenance": item["provenance"],
            }
            for item in expanded_sources
        ],
        "semantic_ranges": {
            "status": "source_senses" if has_expanded else "not_available",
            "by_source": sense_source_summary,
            "note": (
                "Source-numbered senses and definitions are the semantic ranges "
                "supplied by the accepted sources. No unified semantic-range "
                "taxonomy is imported or inferred."
                if has_expanded
                else "No source-supplied semantic ranges are available; only a Strong's gloss is shown."
            ),
        },
        "semantic_domains": {
            "status": "available" if semantic_domains else "not_available",
            "items": semantic_domains,
            "total": len(semantic_domains),
            "note": _SEMANTIC_DOMAIN_NOTE,
        },
        "relations": {
            **relations_payload,
            "groups": relation_groups,
            "note": _ROOT_GUARDRAIL,
        },
        "contextual_sense": contextual,
        "guardrails": [
            "A dictionary definition or semantic range is not the automatically determined meaning of every occurrence.",
            "Contextual senses require a verse citation attached to a specific source sense; no contextual meaning is inferred from English translations or alignment candidates.",
            _ROOT_GUARDRAIL,
            "Interpretive observations belong to reviewed CKL research, not to lexical data.",
        ],
    }
