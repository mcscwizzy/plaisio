"""Parse verified STEPBible TBESG, TEHMC, and TEGMC source files."""

from __future__ import annotations

import hashlib
import html
import re
from pathlib import Path
from typing import Any

from ._references import parse_citation_text

_ATTRIBUTION = (
    "Tyndale House Cambridge and STEPBible.org (TBESG, based on Abbott-Smith; "
    "TEHMC/TEGMC morphology expansions)"
)


def _normalize_greek_strongs(value: str) -> str | None:
    raw = str(value or "").strip()
    match = re.fullmatch(r"[Gg]0*(\d{1,4})", raw)
    if not match:
        return None
    number = int(match.group(1))
    if number < 1 or number > 5624:
        return None
    return f"G{number}"


def _clean_markup(value: str) -> str:
    """Convert TBESG inline HTML markup into readable plain text."""

    text = str(value or "")
    text = re.sub(r"<\s*br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<ref=['\"][^'\"]*['\"]>.*?</ref>", " ", text, flags=re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{2,}", "\n", text)
    # Remove spacing left where inline citation tags were stripped.
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    # Collapse punctuation clusters left where inline citation tags were removed.
    text = re.sub(r"([:;,])(?:\s*[:;,])+", r"\1", text)
    text = re.sub(r"(?m)^\s*[,.;:]\s*", "", text)
    return text.strip()


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _tbesg_rows(path: str | Path) -> list[dict[str, Any]]:
    lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    start = None
    for index, line in enumerate(lines):
        if line.startswith("eStrong\tdStrong\tuStrong"):
            start = index + 2
            break
    if start is None:
        raise ValueError(f"TBESG header not found in {path}")
    rows: list[dict[str, Any]] = []
    for line in lines[start:]:
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) != 8:
            continue
        e_strong = parts[0].strip()
        strongs = _normalize_greek_strongs(e_strong)
        if not strongs:
            continue
        d_strong_key = parts[1].strip().split()[0] if parts[1].strip() else e_strong
        rows.append(
            {
                "e_strong": e_strong,
                "strongs_number": strongs,
                "d_strong_key": d_strong_key,
                "u_strong": parts[2].strip(),
                "greek": parts[3].strip(),
                "transliteration": parts[4].strip(),
                "morphology": parts[5].strip(),
                "gloss": parts[6].strip(),
                "definition_markup": parts[7].strip(),
            }
        )
    return rows


def _extract_refs(text: str) -> list[dict[str, Any]]:
    citations: list[dict[str, Any]] = []
    seen: set[tuple[str, int, int]] = set()
    for attr in re.findall(r"<ref=['\"]([^'\"]*)['\"]", str(text or "")):
        for parsed in parse_citation_text(attr):
            key = (parsed["book"], int(parsed["chapter"]), int(parsed["verse"]))
            if key in seen:
                continue
            seen.add(key)
            citations.append(parsed)
    return citations


def _split_tbesg_senses(definition_markup: str, gloss: str) -> tuple[str, list[dict[str, Any]]]:
    """Return the entry-level definition and numbered source senses."""

    raw = str(definition_markup or "")
    marker_re = re.compile(r"__(?:\((?P<paren>[^)]+)\)|(?P<label>[IVXLC]+|\d+)[.\s])")
    matches = list(marker_re.finditer(raw))
    if not matches:
        cleaned = _clean_markup(raw)
        return cleaned or gloss, [
            {
                "sense_number": "",
                "label": "Definition",
                "definition": cleaned or gloss,
                "source_locator": "entry",
                "sort_order": 1,
                "citations": _extract_refs(raw),
            }
        ]

    prefix_markup = raw[: matches[0].start()]
    entry_definition = _clean_markup(prefix_markup) or gloss
    senses: list[dict[str, Any]] = []
    roman: str | None = None
    numbered: str | None = None
    sublevel: str | None = None
    sort_counter = 0
    for index, match in enumerate(matches):
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(raw)
        block_markup = raw[start:end]
        paren = match.group("paren")
        label = match.group("label")
        if paren is not None:
            token = paren.strip()
            if token.lower() == "with":
                token = "with"
            parent = ".".join(part for part in (roman, numbered) if part)
            path = f"{parent}.{token}" if parent else token
            sublevel = token
            sense_label = token
        elif label and re.fullmatch(r"[IVXLC]+", label):
            roman = label
            numbered = None
            sublevel = None
            path = roman
            sense_label = ""
        else:
            numbered = label or str(index + 1)
            sublevel = None
            path = f"{roman}.{numbered}" if roman else numbered
            sense_label = ""
        block_text = _clean_markup(block_markup)
        citations = _extract_refs(block_markup)
        if not block_text and not citations:
            continue
        sort_counter += 1
        senses.append(
            {
                "sense_number": path,
                "label": sense_label,
                "definition": block_text or sense_label,
                "source_locator": f"senses/{path}",
                "sort_order": sort_counter,
                "citations": citations,
            }
        )
    if not senses:
        cleaned = _clean_markup(raw)
        senses = [
            {
                "sense_number": "",
                "label": "Definition",
                "definition": cleaned or gloss,
                "source_locator": "entry",
                "sort_order": 1,
                "citations": _extract_refs(raw),
            }
        ]
    return entry_definition, senses


def build_tbesg_depth_records(
    *,
    tbesg_path: str | Path,
    source: str,
    revision: str,
    valid_entries: set[tuple[str, str]],
) -> dict[str, Any]:
    rows = _tbesg_rows(tbesg_path)
    rows_by_strongs: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        rows_by_strongs.setdefault(row["strongs_number"], []).append(row)

    expanded_entries: list[dict[str, Any]] = []
    senses: list[dict[str, Any]] = []
    citations: list[dict[str, Any]] = []
    stats = {
        "tbesg_rows_parsed": len(rows),
        "expanded_entries": 0,
        "senses": 0,
        "citations": 0,
        "skipped_unmapped_strongs": 0,
        "rows_skipped_duplicate_id": 0,
    }
    seen_entry_ids: set[str] = set()
    for strongs in sorted(rows_by_strongs):
        group = rows_by_strongs[strongs]
        if ("greek", strongs) not in valid_entries:
            stats["skipped_unmapped_strongs"] += len(group)
            continue
        multiple = len(group) > 1
        for row in group:
            d_key = row["d_strong_key"] or row["e_strong"]
            entry_id = f"tbesg:{d_key}:{strongs}"
            if entry_id in seen_entry_ids:
                stats["rows_skipped_duplicate_id"] += 1
                continue
            seen_entry_ids.add(entry_id)
            entry_definition, entry_senses = _split_tbesg_senses(
                row["definition_markup"], row["gloss"]
            )
            label = f"TBESG {d_key}" if multiple else "TBESG"
            expanded_entries.append(
                {
                    "id": entry_id,
                    "language": "greek",
                    "strongs_number": strongs,
                    "source": source,
                    "source_entry_id": d_key,
                    "source_label": label,
                    "lemma": row["greek"],
                    "transliteration": row["transliteration"],
                    "part_of_speech": row["morphology"],
                    "definition": entry_definition,
                    "short_gloss": row["gloss"],
                    "license": "CC BY 4.0",
                    "attribution": _ATTRIBUTION,
                    "source_revision": revision,
                }
            )
            stats["expanded_entries"] += 1
            for sense in entry_senses:
                definition = _normalize_text(sense["definition"])
                if not definition:
                    continue
                sense_number = str(sense.get("sense_number") or "")
                sense_id = (
                    f"tbesg-sense:{d_key}:{strongs}:{sense_number}:{sense['sort_order']}"
                )
                senses.append(
                    {
                        "id": sense_id,
                        "expanded_entry_id": entry_id,
                        "language": "greek",
                        "strongs_number": strongs,
                        "source": source,
                        "sense_number": sense_number,
                        "label": str(sense.get("label") or ""),
                        "definition": definition,
                        "source_locator": str(sense.get("source_locator") or ""),
                        "sort_order": int(sense.get("sort_order") or 0),
                        "license": "CC BY 4.0",
                        "attribution": _ATTRIBUTION,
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
                            "language": "greek",
                            "strongs_number": strongs,
                            "book": book,
                            "chapter": chapter,
                            "verse": verse,
                            "source_reference": str(citation.get("source_reference") or ""),
                            "source": source,
                            "license": "CC BY 4.0",
                            "attribution": _ATTRIBUTION,
                        }
                    )
                    stats["citations"] += 1
    return {
        "expanded_entries": expanded_entries,
        "senses": senses,
        "citations": citations,
        "stats": stats,
    }


def parse_morphology_codes(
    *,
    tehmc_path: str | Path,
    tegmc_path: str | Path,
    source: str,
) -> list[dict[str, Any]]:
    """Parse TEHMC and TEGMC code expansion tables."""

    records: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for path, code_system in ((tehmc_path, "TEHMC"), (tegmc_path, "TEGMC")):
        lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
        start = None
        for index, line in enumerate(lines):
            if line.startswith("Code\tExample"):
                start = index + 2
                break
        if start is None:
            raise ValueError(f"Morphology code header not found in {path}")
        for line in lines[start:]:
            if "\t" not in line:
                continue
            parts = line.split("\t", 2)
            code = parts[0].strip()
            if not code or code.startswith("="):
                continue
            if ":" in code:
                # Brief lexical morphology codes such as G:N-M are not the
                # token morphology codes used by our decoders.
                continue
            if code_system == "TEHMC":
                if code.startswith("H") and len(code) > 1:
                    language = "hebrew"
                elif code.startswith("A") and len(code) > 1:
                    language = "aramaic"
                else:
                    continue
            else:
                if code[0] in {"A", "C", "D", "I", "N", "P", "R", "T", "V", "X"} and "-" in code:
                    language = "greek"
                else:
                    continue
            key = (language, code)
            if key in seen:
                continue
            seen.add(key)
            if len(parts) >= 3:
                example = parts[1].strip()
                explanation = parts[2].strip()
            else:
                example = ""
                explanation = parts[1].strip() if len(parts) > 1 else ""
            if not explanation:
                continue
            record_id = "morph:" + hashlib.sha1(
                f"{language}|{code}|{source}".encode("utf-8")
            ).hexdigest()[:20]
            records.append(
                {
                    "id": record_id,
                    "language": language,
                    "code": code,
                    "code_system": code_system,
                    "source_explanation": explanation,
                    "example": example,
                    "source": source,
                    "license": "CC BY 4.0",
                    "attribution": _ATTRIBUTION,
                }
            )
    return records
