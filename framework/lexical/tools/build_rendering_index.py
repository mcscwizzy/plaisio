"""Build the verified source-rendering index from pinned LX2 source files.

Sources (already pinned and licensed in the LX2 lexical dataset):
- Open Scriptures Hebrew Lexicon ``HebrewStrong.xml``
  revision ``21c9add13bc727d3a951361778e97e3ff7afd1ce``
  (CC BY 4.0; underlying BDB/Strong's text public domain).
- Open Scriptures ``strongsgreek.xml``
  revision ``0acd2f251c2d35ff8db2dece4e0593979d3ac223``
  (XML prologue states ``Public Domain -- Copy Freely``).

Only source-provided usage/renderings text is parsed.  No definitions,
mappings, or English text are generated.  The output is a compact sidecar
archive with a provenance manifest; the LX2 lexical SQLite archive is not
modified.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

HEBREW_SOURCE = {
    "name": "Open Scriptures Hebrew Lexicon",
    "repository_url": "https://github.com/openscriptures/HebrewLexicon",
    "revision": "21c9add13bc727d3a951361778e97e3ff7afd1ce",
    "source_file": "HebrewStrong.xml",
    "license": "CC BY 4.0",
    "license_url": "https://creativecommons.org/licenses/by/4.0/",
    "attribution": "Open Scriptures Hebrew Bible Project (HebrewStrong.xml); underlying Strong's Hebrew dictionary public domain",
    "redistribution_status": "CC BY 4.0 attribution required",
}
GREEK_SOURCE = {
    "name": "Open Scriptures Greek Lexicon",
    "repository_url": "https://github.com/openscriptures/strongs",
    "revision": "0acd2f251c2d35ff8db2dece4e0593979d3ac223",
    "source_file": "greek/StrongsGreekDictionaryXML_1.4/strongsgreek.xml",
    "license": "Public Domain -- Copy Freely (strongsgreek.xml XML prologue)",
    "license_url": "https://github.com/openscriptures/strongs/blob/0acd2f251c2d35ff8db2dece4e0593979d3ac223/greek/StrongsGreekDictionaryXML_1.4/strongsgreek.xml",
    "attribution": "Strong's Exhaustive Concordance (1890) by James Strong; XML e-text prepared by Ulrik Petersen (Open Scriptures strongs)",
    "redistribution_status": "Public domain; XML prologue states Public Domain -- Copy Freely",
}

MAX_RENDERINGS_PER_ENTRY = 60
_NOISE = {"etc", "ie", "eg", "viz", "namely"}
_ATTACH_BASES = {
    "a", "all", "an", "any", "anything", "as", "at", "by", "every", "for",
    "from", "how", "in", "no", "nothing", "of", "on", "one", "only", "some",
    "something", "so", "such", "the", "to", "upon", "what", "when", "where",
    "who", "with",
}
_MARKER_PREFIX = re.compile(r"^(?:[×xX]|\+)\s+")


def _clean_phrase(value: str) -> str:
    words = re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?", value.lower())
    if not words:
        return ""
    phrase = " ".join(words).strip()
    if not phrase or len(phrase) > 60 or len(words) > 4:
        return ""
    if phrase in _NOISE or all(word in _NOISE for word in words):
        return ""
    if any(word in {"etc", "viz"} for word in words):
        return ""
    return phrase


def _expand_item(item: str) -> list[str]:
    raw = item.strip().strip('"“”')
    if not raw:
        return []
    if raw.startswith("[") or raw.endswith("]"):
        # Bracket notes such as "[as such unrepresented in English]." are not
        # renderings.
        return []
    if _MARKER_PREFIX.match(raw):
        return []
    raw = _MARKER_PREFIX.sub("", raw).strip()
    raw = raw.replace("—", "-").replace("–", "-")

    groups = re.findall(r"\(([^()]*)\)", raw)
    base = re.sub(r"\([^()]*\)", " ", raw)
    base = re.sub(r"\s+", " ", base).strip(" ,.;:-")
    candidates: list[str] = []

    # A leading prefix group such as "(loving-) kindness" attaches to the base.
    leading_prefixes: list[str] = []
    for match in re.finditer(r"\(([^()]*)\)", raw):
        inner = match.group(1).strip()
        if inner.endswith("-") and match.start() <= len(raw) - len(raw.lstrip()):
            leading_prefixes.append(inner.rstrip("-").strip())
    for prefix in leading_prefixes:
        if base:
            candidates.append(f"{prefix} {base}")
            candidates.append(f"{prefix}{base}")

    if base:
        candidates.append(base)

    for group in groups:
        alternatives = [part.strip() for part in re.split(r",", group) if part.strip()]
        if not alternatives:
            continue
        # Compact Strong's notation such as "first(-fruits, part, time)" attaches
        # each alternative to the base.  A parenthetical synonym such as
        # "create (creator)" stands alone.
        suffix_mode = alternatives[0].startswith("-") or (base.lower() in _ATTACH_BASES)
        for alt in alternatives:
            if alt.endswith("-"):
                # Prefix group handled above.
                continue
            suffix = alt.lstrip("-").strip()
            if not suffix:
                continue
            if alt.startswith("-"):
                if base:
                    candidates.append(f"{base}{suffix}")
                continue
            if suffix_mode:
                if base:
                    candidates.append(f"{base} {suffix}")
                    if " " not in base:
                        candidates.append(f"{base}{suffix}")
                continue
            candidates.append(alt)

    cleaned: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        phrase = _clean_phrase(candidate)
        if phrase and phrase not in seen:
            seen.add(phrase)
            cleaned.append(phrase)
    return cleaned


def parse_renderings(raw_text: str | None) -> tuple[list[str], bool]:
    """Parse a Strong's usage/KJV-definition string into candidate renderings."""

    if not raw_text:
        return [], False
    text = str(raw_text).replace("\r", " ").replace("\n", " ").strip()
    text = re.sub(r"\s+", " ", text)
    unrepresented = "unrepresented in English" in text.lower()
    if text.startswith(":--"):
        text = text[3:]
    text = text.strip().rstrip(".").strip()
    if not text or text.startswith("--"):
        return [], unrepresented

    # Split on commas outside parentheses so compact Strong's notation stays
    # together for expansion.
    items: list[str] = []
    depth = 0
    current: list[str] = []
    for character in text:
        if character == "(":
            depth += 1
        elif character == ")" and depth > 0:
            depth -= 1
        if character == "," and depth == 0:
            items.append("".join(current))
            current = []
        else:
            current.append(character)
    if current:
        items.append("".join(current))

    # A leading "X " marker can apply to an item such as "X have to do".
    renderings: list[str] = []
    seen: set[str] = set()
    for item in items:
        for rendering in _expand_item(item):
            if rendering in seen:
                continue
            seen.add(rendering)
            renderings.append(rendering)
            if len(renderings) >= MAX_RENDERINGS_PER_ENTRY:
                return renderings, unrepresented
    return renderings, unrepresented


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _normalize_strongs_hebrew(value: str) -> str | None:
    match = re.fullmatch(r"\s*[Hh]?\s*0*([0-9]{1,5})\s*", value or "")
    return f"H{int(match.group(1))}" if match else None


def _normalize_strongs_greek(value: str) -> str | None:
    match = re.fullmatch(r"\s*[Gg]?\s*0*([0-9]{1,5})\s*", value or "")
    return f"G{int(match.group(1))}" if match else None


def parse_hebrew_strong_xml(path: str | Path) -> dict[str, dict[str, Any]]:
    entries: dict[str, dict[str, Any]] = {}
    root = ET.parse(Path(path)).getroot()
    for element in root.iter():
        if _local_name(element.tag) != "entry":
            continue
        raw_id = element.attrib.get("id") or ""
        strongs = _normalize_strongs_hebrew(raw_id)
        if not strongs:
            continue
        usage_text = ""
        language = ""
        for child in element:
            name = _local_name(child.tag)
            if name == "usage":
                usage_text = "".join(child.itertext())
            elif name == "w":
                language = (child.attrib.get("xml:lang") or child.attrib.get("{http://www.w3.org/XML/1998/namespace}lang") or "").strip().lower()
        renderings, unrepresented = parse_renderings(usage_text)
        entries[strongs] = {
            "renderings": renderings,
            "unrepresented_in_english": unrepresented,
            "source": HEBREW_SOURCE["name"],
            "source_language": {"heb": "hebrew", "arc": "aramaic"}.get(language, language or None),
        }
    return entries


def parse_greek_strong_xml(path: str | Path) -> dict[str, dict[str, Any]]:
    entries: dict[str, dict[str, Any]] = {}
    root = ET.parse(Path(path)).getroot()
    for element in root.iter():
        if _local_name(element.tag) != "entry":
            continue
        strongs = _normalize_strongs_greek(element.attrib.get("strongs") or "")
        if not strongs:
            continue
        kjv_text = ""
        for child in element:
            if _local_name(child.tag) == "kjv_def":
                kjv_text = "".join(child.itertext())
                break
        renderings, unrepresented = parse_renderings(kjv_text)
        entries[strongs] = {
            "renderings": renderings,
            "unrepresented_in_english": unrepresented,
            "source": GREEK_SOURCE["name"],
            "source_language": "greek",
        }
    return entries


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_rendering_index(
    *,
    hebrew_xml: str | Path,
    greek_xml: str | Path,
    output: str | Path,
    manifest_path: str | Path | None = None,
) -> dict[str, Any]:
    hebrew_entries = parse_hebrew_strong_xml(hebrew_xml)
    greek_entries = parse_greek_strong_xml(greek_xml)
    entries: dict[str, dict[str, Any]] = {}
    entries.update(hebrew_entries)
    entries.update(greek_entries)
    ordered = {key: entries[key] for key in sorted(entries)}

    canonical = json.dumps(
        {"schema_version": 1, "entries": ordered},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("wb") as raw_handle:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw_handle, mtime=0) as gzip_handle:
            gzip_handle.write(canonical)

    manifest = {
        "schema_version": 1,
        "purpose": "Source-provided Strong's usage/KJV renderings for lexical alignment candidates. This is lexical evidence, not a per-translation token alignment.",
        "archive": {
            "filename": output_path.name,
            "bytes": output_path.stat().st_size,
            "sha256": _sha256_file(output_path),
            "expanded_bytes": len(canonical),
            "expanded_sha256": hashlib.sha256(canonical).hexdigest(),
        },
        "counts": {
            "entries": len(ordered),
            "with_renderings": sum(1 for entry in ordered.values() if entry["renderings"]),
            "without_renderings": sum(1 for entry in ordered.values() if not entry["renderings"]),
        },
        "sources": [
            {
                **HEBREW_SOURCE,
                "entries": len(hebrew_entries),
                "file_sha256": _sha256_file(Path(hebrew_xml)),
            },
            {
                **GREEK_SOURCE,
                "entries": len(greek_entries),
                "file_sha256": _sha256_file(Path(greek_xml)),
            },
        ],
        "license": "Combined sidecar under CC BY-SA 4.0 with composite attribution (see framework/lexical/database/DATA-LICENSE.md); HebrewLexicon CC BY 4.0; Greek Strong's public domain per XML prologue.",
        "attribution": "Open Scriptures Hebrew Bible Project; Strong's Exhaustive Concordance (1890); Ulrik Petersen (strongsgreek.xml e-text)",
    }
    manifest_output = Path(manifest_path) if manifest_path else output_path.with_name("renderings.manifest.json")
    manifest_output.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hebrew-xml", required=True)
    parser.add_argument("--greek-xml", required=True)
    parser.add_argument(
        "--output",
        default="framework/lexical/database/renderings.json.gz",
    )
    parser.add_argument("--manifest", default=None)
    args = parser.parse_args()
    manifest = build_rendering_index(
        hebrew_xml=args.hebrew_xml,
        greek_xml=args.greek_xml,
        output=args.output,
        manifest_path=args.manifest,
    )
    print(json.dumps(manifest["counts"], indent=2))


if __name__ == "__main__":
    main()
