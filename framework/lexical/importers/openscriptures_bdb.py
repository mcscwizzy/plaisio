"""Parse Open Scriptures HebrewLexicon BDB and LexicalIndex sources."""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Iterable

from ._references import parse_bdb_reference

_SOURCE_ATTRIBUTION = "Open Scriptures Hebrew Bible Project"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _normalize_space(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _element_text(element: ET.Element, *, skip: set[str] | None = None) -> str:
    skip = skip or set()
    pieces: list[str] = [element.text or ""]
    for child in element:
        tag = _local(child.tag)
        if tag not in skip:
            pieces.append(_element_text(child, skip=skip))
        pieces.append(child.tail or "")
    return _normalize_space("".join(pieces))


def _first_tag(element: ET.Element, tag_name: str) -> ET.Element | None:
    for child in element:
        if _local(child.tag) == tag_name:
            return child
    return None


def _direct_children(element: ET.Element, tag_name: str) -> list[ET.Element]:
    return [child for child in element if _local(child.tag) == tag_name]


def _normalize_strongs_hebrew(value: str) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    match = re.fullmatch(r"[Hh]?0*(\d+)", raw)
    if not match:
        return None
    return f"H{int(match.group(1))}"


def _sense_paths(entry: ET.Element) -> list[dict[str, Any]]:
    """Return BDB senses with deterministic source sense numbers and citations."""

    senses: list[dict[str, Any]] = []
    sort_counter = 0

    def walk(element: ET.Element, ancestors: list[str], default_book: str | None) -> str | None:
        nonlocal sort_counter
        last_book = default_book
        sense_children = [child for child in element if _local(child.tag) == "sense"]
        for child_index, child in enumerate(sense_children, start=1):
            number = str(child.attrib.get("n") or "").strip()
            # Direct text of this sense excludes nested <sense> blocks and
            # citation tags (citations are stored separately).
            direct_text = _element_text(child, skip={"sense", "status", "ref"})
            label_parts = [
                _element_text(sub, skip={"sense", "status", "ref"})
                for sub in child
                if _local(sub.tag) in {"stem", "asp", "em"}
            ]
            label = _normalize_space(" ".join(part for part in label_parts if part))
            nested = any(_local(grand.tag) == "sense" for grand in child)
            if number:
                segment = number
            elif label:
                segment = label
            elif nested:
                segment = f"section{child_index}"
            else:
                segment = ""
            path_parts = [part for part in ancestors if part]
            if segment:
                path_parts.append(segment)
            path = ".".join(path_parts)
            citations: list[dict[str, Any]] = []
            if direct_text:
                sort_counter += 1
                # Collect refs that belong to this sense, stopping at nested senses.
                for ref in _iter_refs(child):
                    for parsed in parse_bdb_reference(ref, default_book=last_book):
                        last_book = parsed["book"]
                        citations.append(parsed)
                senses.append(
                    {
                        "sense_number": path,
                        "label": label,
                        "definition": direct_text,
                        "source_locator": f"senses/{path}" if path else "entry",
                        "sort_order": sort_counter,
                        "citations": _dedupe_citations(citations),
                    }
                )
            last_book = walk(child, path_parts, last_book)
        return last_book

    walk(entry, [], None)
    return senses


def _iter_all_refs(element: ET.Element) -> Iterable[str]:
    for child in element:
        tag = _local(child.tag)
        if tag == "status":
            continue
        if tag == "ref":
            reference = str(child.attrib.get("r") or "").strip()
            if reference:
                yield reference
        else:
            yield from _iter_all_refs(child)


def _iter_refs(element: ET.Element) -> Iterable[str]:
    for child in element:
        tag = _local(child.tag)
        if tag == "sense":
            continue
        if tag == "ref":
            reference = str(child.attrib.get("r") or "").strip()
            if reference:
                yield reference
        else:
            yield from _iter_refs(child)


def _dedupe_citations(citations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, int, int]] = set()
    output: list[dict[str, Any]] = []
    for citation in citations:
        key = (citation["book"], int(citation["chapter"]), int(citation["verse"]))
        if key in seen:
            continue
        seen.add(key)
        output.append(citation)
    return output


def parse_bdb_xml(path: str | Path) -> dict[str, dict[str, Any]]:
    """Parse ``BrownDriverBriggs.xml`` into entries keyed by BDB id."""

    root = ET.parse(Path(path)).getroot()
    entries: dict[str, dict[str, Any]] = {}
    for element in root.iter():
        if _local(element.tag) != "entry":
            continue
        entry_id = str(element.attrib.get("id") or "").strip()
        if not entry_id:
            continue
        w_elements = _direct_children(element, "w")
        lemma = _normalize_space("".join(w_elements[0].itertext())) if w_elements else ""
        pos_elements = _direct_children(element, "pos")
        pos = _normalize_space("".join(pos_elements[0].itertext())) if pos_elements else ""
        definition = _element_text(element, skip={"status", "sense", "ref"})
        has_direct_def = any(_local(child.tag) == "def" for child in element)
        senses = _sense_paths(element)
        if not senses:
            # A simple BDB entry with no <sense> blocks has a single
            # definition; its inline references belong to that definition.
            fallback = _element_text(element, skip={"status", "ref"})
            if fallback:
                fallback_citations: list[dict[str, Any]] = []
                last_book: str | None = None
                for ref in _iter_all_refs(element):
                    for parsed in parse_bdb_reference(ref, default_book=last_book):
                        last_book = parsed["book"]
                        fallback_citations.append(parsed)
                senses = [
                    {
                        "sense_number": "",
                        "label": "Definition",
                        "definition": fallback,
                        "source_locator": "entry",
                        "sort_order": 1,
                        "citations": _dedupe_citations(fallback_citations),
                    }
                ]
        if (not definition or not has_direct_def) and senses:
            # Some BDB entries only carry headword and part of speech at the
            # entry level, with the actual definitions in numbered senses.
            definition = _normalize_space(
                " ".join(sense["definition"] for sense in senses[:8])
            )
        entries[entry_id] = {
            "bdb_id": entry_id,
            "lemma": lemma,
            "part_of_speech": pos,
            "definition": definition,
            "senses": senses,
            "mod": str(element.attrib.get("mod") or "").strip(),
            "type": str(element.attrib.get("type") or "").strip(),
        }
    return entries


def parse_lexical_index(path: str | Path) -> list[dict[str, Any]]:
    """Parse ``LexicalIndex.xml`` into Strong's/BDB mapping and word-group rows."""

    root = ET.parse(Path(path)).getroot()
    entries: list[dict[str, Any]] = []
    for part in root.iter():
        if _local(part.tag) != "part":
            continue
        part_lang = next(
            (value for key, value in part.attrib.items() if _local(key) == "lang"),
            "",
        )
        language = "aramaic" if str(part_lang or "").lower() == "arc" else "hebrew"
        for entry in part:
            if _local(entry.tag) != "entry":
                continue
            entry_id = str(entry.attrib.get("id") or "").strip()
            if not entry_id:
                continue
            w_element = _first_tag(entry, "w")
            lemma = _normalize_space("".join(w_element.itertext())) if w_element is not None else ""
            transliteration = str(w_element.attrib.get("xlit") or "").strip() if w_element is not None else ""
            pos_element = _first_tag(entry, "pos")
            pos = _normalize_space("".join(pos_element.itertext())) if pos_element is not None else ""
            def_element = _first_tag(entry, "def")
            concise = _normalize_space("".join(def_element.itertext())) if def_element is not None else ""
            xref = _first_tag(entry, "xref")
            bdb_id = str(xref.attrib.get("bdb") or "").strip() if xref is not None else ""
            strongs = (
                _normalize_strongs_hebrew(str(xref.attrib.get("strong") or ""))
                if xref is not None
                else None
            )
            aug = str(xref.attrib.get("aug") or "").strip() if xref is not None else ""
            etym = _first_tag(entry, "etym")
            etym_type = str(etym.attrib.get("type") or "").strip() if etym is not None else ""
            etym_root = str(etym.attrib.get("root") or "").strip() if etym is not None else ""
            parent_ids: list[str] = []
            if etym is not None and etym_type == "sub":
                parent_ids = [
                    part_id.strip()
                    for part_id in re.split(r"[,\s]+", _normalize_space("".join(etym.itertext())))
                    if part_id.strip()
                ]
            entries.append(
                {
                    "index_id": entry_id,
                    "language": language,
                    "lemma": lemma,
                    "transliteration": transliteration,
                    "part_of_speech": pos,
                    "gloss": concise,
                    "bdb_id": bdb_id,
                    "strongs_number": strongs,
                    "aug": aug,
                    "etym_type": etym_type,
                    "etym_root": etym_root,
                    "parent_ids": parent_ids,
                }
            )
    return entries


def _entry_source_label(bdb_entry: dict[str, Any], aug: str) -> str:
    label = "BDB"
    mod = str(bdb_entry.get("mod") or "").strip()
    if mod:
        label = f"BDB {mod}"
    if aug:
        label = f"{label} (Strong's aug {aug})"
    return label


def build_bdb_depth_records(
    *,
    bdb_entries: dict[str, dict[str, Any]],
    index_entries: list[dict[str, Any]],
    source: str,
    revision: str,
    valid_entries: set[tuple[str, str]],
) -> dict[str, Any]:
    """Build normalized expanded entries, senses, citations, and relations."""

    expanded_entries: list[dict[str, Any]] = []
    senses: list[dict[str, Any]] = []
    citations: list[dict[str, Any]] = []
    relations: list[dict[str, Any]] = []
    stats = {
        "bdb_entries_parsed": len(bdb_entries),
        "index_entries_parsed": len(index_entries),
        "expanded_entries": 0,
        "senses": 0,
        "citations": 0,
        "relations": 0,
        "skipped_unmapped_strongs": 0,
        "skipped_missing_bdb_entry": 0,
        "entries_with_expanded_data": 0,
    }

    # Group LexicalIndex entries by BDB id. Multiple index rows for the same
    # BDB id are consolidated but keep their Strong's augmented labels.
    index_by_id = {entry["index_id"]: entry for entry in index_entries}
    by_bdb_and_strongs: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for entry in index_entries:
        bdb_id = str(entry.get("bdb_id") or "").strip()
        strongs = str(entry.get("strongs_number") or "").strip()
        language = str(entry.get("language") or "").strip()
        if not bdb_id or not strongs:
            continue
        if (language, strongs) not in valid_entries:
            stats["skipped_unmapped_strongs"] += 1
            continue
        by_bdb_and_strongs.setdefault((bdb_id, language, strongs), []).append(entry)

    created_keys: set[tuple[str, str, str]] = set()
    for (bdb_id, language, strongs), rows in sorted(by_bdb_and_strongs.items()):
        bdb_entry = bdb_entries.get(bdb_id)
        if not bdb_entry:
            stats["skipped_missing_bdb_entry"] += 1
            continue
        key = (bdb_id, language, strongs)
        if key in created_keys:
            continue
        created_keys.add(key)
        aug_values = sorted({row["aug"] for row in rows if row.get("aug")})
        aug = ",".join(aug_values)
        primary_index = rows[0]
        entry_id = f"bdb:{bdb_id}:{language}:{strongs}"
        lemma = str(bdb_entry.get("lemma") or primary_index.get("lemma") or "").strip()
        transliteration = str(primary_index.get("transliteration") or "").strip()
        part_of_speech = str(
            bdb_entry.get("part_of_speech") or primary_index.get("part_of_speech") or ""
        ).strip()
        definition = str(bdb_entry.get("definition") or "").strip()
        short_gloss = str(primary_index.get("gloss") or "").strip()
        if not definition and not short_gloss:
            continue
        expanded_entries.append(
            {
                "id": entry_id,
                "language": language,
                "strongs_number": strongs,
                "source": source,
                "source_entry_id": bdb_id,
                "source_label": _entry_source_label(bdb_entry, aug),
                "lemma": lemma,
                "transliteration": transliteration,
                "part_of_speech": part_of_speech,
                "definition": definition,
                "short_gloss": short_gloss,
                "license": "CC BY 4.0",
                "attribution": _SOURCE_ATTRIBUTION,
                "source_revision": revision,
            }
        )
        stats["expanded_entries"] += 1
        entry_senses = list(bdb_entry.get("senses") or [])
        if not entry_senses:
            fallback_definition = definition or short_gloss
            if fallback_definition:
                entry_senses = [
                    {
                        "sense_number": "",
                        "label": "Definition",
                        "definition": fallback_definition,
                        "source_locator": "entry",
                        "sort_order": 1,
                        "citations": [],
                    }
                ]
        if not entry_senses:
            continue
        for sense in entry_senses:
            text = str(sense.get("definition") or "").strip()
            if not text:
                continue
            sense_number = str(sense.get("sense_number") or "").strip()
            sense_id = (
                f"bdb-sense:{bdb_id}:{language}:{strongs}:{sense_number}:{sense['sort_order']}"
            )
            senses.append(
                {
                    "id": sense_id,
                    "expanded_entry_id": entry_id,
                    "language": language,
                    "strongs_number": strongs,
                    "source": source,
                    "sense_number": sense_number,
                    "label": str(sense.get("label") or "").strip(),
                    "definition": text,
                    "source_locator": str(sense.get("source_locator") or ""),
                    "sort_order": int(sense.get("sort_order") or 0),
                    "license": "CC BY 4.0",
                    "attribution": _SOURCE_ATTRIBUTION,
                }
            )
            stats["senses"] += 1
            for citation in sense.get("citations") or []:
                book = str(citation.get("book") or "")
                chapter = int(citation.get("chapter") or 0)
                verse = int(citation.get("verse") or 0)
                if not book or chapter < 1 or verse < 1:
                    continue
                citation_key = f"{sense_id}|{book}|{chapter}|{verse}"
                citation_id = "citation:" + hashlib.sha1(
                    citation_key.encode("utf-8")
                ).hexdigest()[:20]
                citations.append(
                    {
                        "id": citation_id,
                        "sense_id": sense_id,
                        "expanded_entry_id": entry_id,
                        "language": language,
                        "strongs_number": strongs,
                        "book": book,
                        "chapter": chapter,
                        "verse": verse,
                        "source_reference": str(citation.get("source_reference") or ""),
                        "source": source,
                        "license": "CC BY 4.0",
                        "attribution": _SOURCE_ATTRIBUTION,
                    }
                )
                stats["citations"] += 1

    # Build source-recorded root and related-lemma relations from the word
    # groups in LexicalIndex. Each relation is a source classification, not a
    # claim that a historical root determines a word's meaning.
    parent_map: dict[str, str] = {}
    for entry in index_entries:
        for parent_id in entry.get("parent_ids") or []:
            if parent_id and parent_id in index_by_id:
                parent_map[entry["index_id"]] = parent_id

    def group_root(entry_id: str) -> dict[str, Any] | None:
        seen: set[str] = set()
        current = index_by_id.get(entry_id)
        while current is not None:
            if current["index_id"] in seen:
                break
            seen.add(current["index_id"])
            parent_id = parent_map.get(current["index_id"])
            if not parent_id:
                return current
            current = index_by_id.get(parent_id)
        return current

    groups: dict[str, list[dict[str, Any]]] = {}
    roots: dict[str, dict[str, Any]] = {}
    for entry in index_entries:
        if not entry.get("strongs_number"):
            continue
        root_entry = group_root(entry["index_id"])
        if root_entry is None:
            continue
        root_id = root_entry["index_id"]
        roots[root_id] = root_entry
        groups.setdefault(root_id, []).append(entry)

    relation_keys: set[str] = set()

    def add_relation(
        *,
        language: str,
        strongs: str,
        related_language: str,
        related_strongs: str,
        related_lemma: str,
        related_source_entry_id: str,
        relation_type: str,
        source_entry_id: str,
        note: str,
    ) -> None:
        if not strongs or (language, strongs) not in valid_entries:
            return
        key = "|".join(
            (
                language,
                strongs,
                relation_type,
                related_language,
                related_strongs,
                related_lemma,
                related_source_entry_id,
            )
        )
        if key in relation_keys:
            return
        relation_keys.add(key)
        relation_id = "rel:" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:20]
        relations.append(
            {
                "id": relation_id,
                "language": language,
                "strongs_number": strongs,
                "related_language": related_language,
                "related_strongs_number": related_strongs,
                "related_lemma": related_lemma,
                "related_source_entry_id": related_source_entry_id,
                "relation_type": relation_type,
                "source_entry_id": source_entry_id,
                "source": source,
                "license": "CC BY 4.0",
                "attribution": _SOURCE_ATTRIBUTION,
                "note": note,
            }
        )
        stats["relations"] += 1

    for entry in index_entries:
        strongs = str(entry.get("strongs_number") or "").strip()
        language = str(entry.get("language") or "").strip()
        if not strongs or (language, strongs) not in valid_entries:
            continue
        root_entry = group_root(entry["index_id"])
        if root_entry is None:
            continue
        root_strongs = str(root_entry.get("strongs_number") or "").strip()
        root_language = str(root_entry.get("language") or "").strip()
        root_text = str(root_entry.get("etym_root") or "").strip() or str(
            root_entry.get("lemma") or ""
        ).strip()
        if root_entry["index_id"] == entry["index_id"]:
            if root_text:
                add_relation(
                    language=language,
                    strongs=strongs,
                    related_language=language,
                    related_strongs="",
                    related_lemma=root_text,
                    related_source_entry_id=root_entry["index_id"],
                    relation_type="root",
                    source_entry_id=entry["index_id"],
                    note=(
                        "Root/word group recorded in Open Scriptures LexicalIndex. "
                        "A root relationship does not determine a word's meaning."
                    ),
                )
        elif root_strongs and (root_language, root_strongs) in valid_entries:
            add_relation(
                language=language,
                strongs=strongs,
                related_language=root_language,
                related_strongs=root_strongs,
                related_lemma=root_text,
                related_source_entry_id=root_entry["index_id"],
                relation_type="root",
                source_entry_id=entry["index_id"],
                note=(
                    "Root/word group recorded in Open Scriptures LexicalIndex. "
                    "A root relationship does not determine a word's meaning."
                ),
            )
        siblings = []
        for sibling in groups.get(root_entry["index_id"], []):
            sibling_strongs = str(sibling.get("strongs_number") or "").strip()
            sibling_language = str(sibling.get("language") or "").strip()
            if not sibling_strongs or (sibling_language, sibling_strongs) not in valid_entries:
                continue
            if sibling["index_id"] == entry["index_id"] or (
                sibling_language == language and sibling_strongs == strongs
            ):
                continue
            siblings.append(sibling)
        siblings.sort(key=lambda row: (row["language"], row["strongs_number"], row["index_id"]))
        for sibling in siblings[:20]:
            add_relation(
                language=language,
                strongs=strongs,
                related_language=sibling["language"],
                related_strongs=sibling["strongs_number"],
                related_lemma=str(sibling.get("lemma") or "").strip(),
                related_source_entry_id=sibling["index_id"],
                relation_type="related_lemma",
                source_entry_id=entry["index_id"],
                note=(
                    "Related lemma in the same Open Scriptures LexicalIndex word group. "
                    "The relationship does not determine meaning."
                ),
            )

    return {
        "expanded_entries": expanded_entries,
        "senses": senses,
        "citations": citations,
        "relations": relations,
        "stats": stats,
    }
''