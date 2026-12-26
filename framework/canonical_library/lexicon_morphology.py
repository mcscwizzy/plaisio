"""Deterministic morphology decoders for Hebrew, Aramaic, and Greek tokens.

The Open Scriptures Hebrew Bible encodes one language marker (``H`` Hebrew or
``A`` Aramaic) at the start of the code and separates word parts (prefixes,
main word, and suffixes) with ``/``. Each segment starts with its own
part-of-speech letter. The decoders preserve unknown codes instead of guessing.
"""

from __future__ import annotations

from typing import Any

_HEBREW_POS = {
    "A": "adjective",
    "C": "conjunction",
    "D": "adverb",
    "N": "noun",
    "P": "pronoun",
    "R": "preposition",
    "S": "suffix",
    "T": "particle",
    "V": "verb",
}
_HEBREW_PARTICLE_TYPE = {
    "a": "affirmation",
    "d": "definite article",
    "e": "exhortation",
    "i": "interrogative",
    "j": "interjection",
    "m": "demonstrative",
    "n": "negative",
    "o": "direct object marker",
    "r": "relative",
}
_HEBREW_GENDER = {"m": "masculine", "f": "feminine", "c": "common", "b": "both"}
_HEBREW_NUMBER = {"s": "singular", "p": "plural", "d": "dual", "c": "common"}
_HEBREW_STATE = {"a": "absolute", "c": "construct", "d": "determined"}
_HEBREW_NOUN_TYPE = {"c": "common", "p": "proper", "g": "gentilic"}
_HEBREW_ADJECTIVE_TYPE = {
    "a": "adjective",
    "c": "cardinal number",
    "g": "gentilic",
    "o": "ordinal number",
}
_HEBREW_PRONOUN_TYPE = {
    "d": "demonstrative",
    "f": "indefinite",
    "i": "interrogative",
    "p": "personal",
    "r": "relative",
}
_HEBREW_STEM = {
    "q": "qal",
    "N": "niphal",
    "p": "piel",
    "P": "pual",
    "h": "hiphil",
    "H": "hophal",
    "t": "hithpael",
    "o": "polel",
    "O": "polal",
    "r": "hithpolel",
    "m": "poel",
    "M": "poal",
    "k": "palel",
    "K": "pulal",
    "Q": "qal passive",
    "l": "pilpel",
    "L": "polpal",
    "f": "hithpalpel",
    "D": "nithpael",
    "j": "pealal",
    "i": "pilel",
    "u": "hothpaal",
    "c": "tiphil",
    "v": "hishtaphel",
    "w": "nithpalel",
    "y": "nithpoel",
    "z": "hithpoel",
}
_ARAMAIC_STEM = {
    "q": "peal",
    "Q": "peil",
    "u": "hithpeel",
    "p": "pael",
    "P": "ithpaal",
    "M": "hithpaal",
    "a": "aphel",
    "h": "haphel",
    "s": "saphel",
    "e": "shaphel",
    "H": "hophal",
    "i": "ithpeel",
    "t": "hishtaphel",
    "v": "ishtaphel",
    "w": "hithaphel",
    "o": "polel",
    "z": "ithpoel",
    "r": "hithpolel",
    "f": "hithpalpel",
    "b": "hephal",
    "c": "tiphel",
    "m": "poel",
    "l": "palpel",
    "L": "ithpalpel",
    "O": "ithpolel",
    "G": "ittaphal",
}
_HEBREW_CONJUGATION = {
    "p": "perfect",
    "q": "sequential perfect",
    "i": "imperfect",
    "w": "sequential imperfect",
    "h": "cohortative",
    "j": "jussive",
    "v": "imperative",
    "r": "participle active",
    "s": "participle passive",
    "a": "infinitive absolute",
    "c": "infinitive construct",
}
_SUFFIX_TYPE = {
    "d": "directional he",
    "h": "paragogic he",
    "n": "paragogic nun",
    "p": "pronominal",
}
_PERSON = {"1": "first", "2": "second", "3": "third"}

_GREEK_POS = {
    "A": "adjective",
    "C": "conjunction",
    "D": "adverb",
    "I": "interjection",
    "N": "noun",
    "P": "preposition",
    "R": "pronoun",
    "T": "article",
    "V": "verb",
    "X": "particle",
}
_GREEK_PRONOUN_PREFIXES = {
    "RA": "article",
    "RD": "pronoun",
    "RI": "pronoun",
    "RP": "pronoun",
    "RR": "pronoun",
}
_GREEK_PRONOUN_TYPES = {
    "RD": "demonstrative",
    "RI": "interrogative/indefinite",
    "RP": "personal",
    "RR": "relative",
}
_GREEK_TENSE = {
    "P": "present",
    "I": "imperfect",
    "F": "future",
    "A": "aorist",
    "R": "perfect",
    "X": "perfect",
    "Y": "pluperfect",
    "L": "pluperfect",
}
_GREEK_VOICE = {"A": "active", "M": "middle", "P": "passive", "E": "middle/passive"}
_GREEK_MOOD = {
    "I": "indicative",
    "D": "imperative",
    "S": "subjunctive",
    "O": "optative",
    "N": "infinitive",
    "P": "participle",
}
_CASE = {"N": "nominative", "G": "genitive", "D": "dative", "A": "accusative", "V": "vocative"}
_GENDER = {"M": "masculine", "F": "feminine", "N": "neuter"}
_NUMBER = {"S": "singular", "P": "plural"}
_DEGREE = {"C": "comparative", "S": "superlative"}


def _strip_language_marker(raw: str) -> tuple[str, str | None]:
    """Return the code without its OSHB language marker and the language."""

    if len(raw) > 1 and raw[0] in {"H", "A"} and raw[1] in "ACDNP RSTV".replace(" ", ""):
        language = "aramaic" if raw[0] == "A" else "hebrew"
        return raw[1:], language
    return raw, None


def _falseish(segment: str) -> bool:
    return not segment or segment in {"-", "x"}


def decode_hebrew_morphology(code: str | None) -> dict[str, Any]:
    return _decode_semitic_morphology(code, language="hebrew")


def decode_aramaic_morphology(code: str | None) -> dict[str, Any]:
    return _decode_semitic_morphology(code, language="aramaic")


def _decode_semitic_morphology(code: str | None, *, language: str) -> dict[str, Any]:
    raw = str(code or "").strip()
    if not raw:
        return {}
    stripped, marker = _strip_language_marker(raw)
    segments = [segment for segment in stripped.split("/") if segment]
    result: dict[str, Any] = {"code": raw}
    if marker:
        result["language_marker"] = marker
    if not segments:
        result["unknown_code"] = raw
        return result

    main_index = _main_segment_index(segments)
    main = segments[main_index]
    main_decoded = _decode_segment(main, language=language)
    if "part_of_speech" not in main_decoded:
        result["unknown_code"] = raw
        return result
    result.update(main_decoded)

    prefixes = [
        _decode_segment(segment, language=language)
        for segment in segments[:main_index]
    ]
    suffixes = [
        _decode_segment(segment, language=language, suffix=True)
        for segment in segments[main_index + 1 :]
    ]
    prefixes = [item for item in prefixes if item]
    suffixes = [item for item in suffixes if item]
    if prefixes:
        result["prefixes"] = prefixes
    if suffixes:
        result["suffixes"] = suffixes
    return result


def _main_segment_index(segments: list[str]) -> int:
    core = {"V", "N", "A", "P", "D"}
    for index in range(len(segments) - 1, -1, -1):
        if segments[index][:1] in core:
            return index
    for index in range(len(segments) - 1, -1, -1):
        if segments[index][:1] in {"C", "R", "T"}:
            return index
    return len(segments) - 1


def _decode_segment(
    segment: str,
    *,
    language: str,
    suffix: bool = False,
) -> dict[str, Any]:
    pos = segment[:1]
    body = segment[1:]
    if pos not in _HEBREW_POS:
        return {}
    result: dict[str, Any] = {"part_of_speech": _HEBREW_POS[pos]}

    if pos == "V":
        stem_map = _ARAMAIC_STEM if language == "aramaic" else _HEBREW_STEM
        _set(result, "stem", stem_map.get(_char(body, 0)))
        conjugation = _HEBREW_CONJUGATION.get(_char(body, 1))
        _set(result, "conjugation", conjugation)
        if conjugation in {"participle active", "participle passive"}:
            _set(result, "gender", _HEBREW_GENDER.get(_char(body, 2)))
            _set(result, "number", _HEBREW_NUMBER.get(_char(body, 3)))
            _set(result, "state", _HEBREW_STATE.get(_char(body, 4)))
        elif conjugation not in {"infinitive absolute", "infinitive construct"}:
            _set(result, "person", _PERSON.get(_char(body, 2)))
            _set(result, "gender", _HEBREW_GENDER.get(_char(body, 3)))
            _set(result, "number", _HEBREW_NUMBER.get(_char(body, 4)))
    elif pos == "N":
        _set(result, "noun_type", _HEBREW_NOUN_TYPE.get(_char(body, 0)))
        if len(body) >= 2:
            _set(result, "gender", _HEBREW_GENDER.get(_char(body, 1)))
            _set(result, "number", _HEBREW_NUMBER.get(_char(body, 2)))
            _set(result, "state", _HEBREW_STATE.get(_char(body, 3)))
    elif pos == "A":
        if len(body) >= 4 and body[0] in _HEBREW_ADJECTIVE_TYPE:
            _set(result, "adjective_type", _HEBREW_ADJECTIVE_TYPE.get(body[0]))
            _set(result, "gender", _HEBREW_GENDER.get(_char(body, 1)))
            _set(result, "number", _HEBREW_NUMBER.get(_char(body, 2)))
            _set(result, "state", _HEBREW_STATE.get(_char(body, 3)))
        else:
            _set(result, "gender", _HEBREW_GENDER.get(_char(body, 0)))
            _set(result, "number", _HEBREW_NUMBER.get(_char(body, 1)))
            _set(result, "state", _HEBREW_STATE.get(_char(body, 2)))
    elif pos == "P":
        if len(body) >= 4 and body[0] in _HEBREW_PRONOUN_TYPE:
            _set(result, "pronoun_type", _HEBREW_PRONOUN_TYPE.get(body[0]))
            _set(result, "person", _PERSON.get(_char(body, 1)))
            _set(result, "gender", _HEBREW_GENDER.get(_char(body, 2)))
            _set(result, "number", _HEBREW_NUMBER.get(_char(body, 3)))
        else:
            _set(result, "person", _PERSON.get(_char(body, 0)))
            _set(result, "gender", _HEBREW_GENDER.get(_char(body, 1)))
            _set(result, "number", _HEBREW_NUMBER.get(_char(body, 2)))
    elif pos == "T":
        _set(result, "particle_type", _HEBREW_PARTICLE_TYPE.get(_char(body, 0)))
    elif pos == "S":
        _set(result, "suffix_type", _SUFFIX_TYPE.get(_char(body, 0)))
        _set(result, "person", _PERSON.get(_char(body, 1)))
        _set(result, "gender", _HEBREW_GENDER.get(_char(body, 2)))
        _set(result, "number", _HEBREW_NUMBER.get(_char(body, 3)))
    if suffix and pos == "T":
        result["suffix_type"] = "definite article"
    return result


def decode_greek_morphology(code: str | None) -> dict[str, Any]:
    raw = str(code or "").strip()
    if not raw:
        return {}
    result: dict[str, Any] = {"code": raw}
    prefix = raw[:2]
    if prefix in _GREEK_PRONOUN_PREFIXES:
        result["part_of_speech"] = _GREEK_PRONOUN_PREFIXES[prefix]
        pronoun_type = _GREEK_PRONOUN_TYPES.get(prefix)
        if pronoun_type:
            result["pronoun_type"] = pronoun_type
    elif raw[:1] in _GREEK_POS:
        result["part_of_speech"] = _GREEK_POS[raw[:1]]
    else:
        result["unknown_code"] = raw
        return result

    if raw[:1] == "V":
        _decode_greek_verb(raw, result)
    else:
        tail = raw[-3:]
        _set(result, "case", _CASE.get(_char(tail, 0)))
        _set(result, "number", _NUMBER.get(_char(tail, 1)))
        _set(result, "gender", _GENDER.get(_char(tail, 2)))
    return result


def _decode_greek_verb(raw: str, result: dict[str, Any]) -> None:
    if not raw.startswith("V"):
        return
    body = raw[1:]
    if body.startswith("-"):
        body = body[1:]
    if len(body) == 8 and body[4] in {"-", "N", "G", "D", "A", "V"}:
        # MorphGNT / CCAT fixed-width parsing code:
        # person tense voice mood case number gender degree
        _set(result, "person", _PERSON.get(body[0]))
        _set(result, "tense", _GREEK_TENSE.get(body[1]))
        _set(result, "voice", _GREEK_VOICE.get(body[2]))
        _set(result, "mood", _GREEK_MOOD.get(body[3]))
        _set(result, "case", _CASE.get(body[4]))
        _set(result, "number", _NUMBER.get(body[5]))
        _set(result, "gender", _GENDER.get(body[6]))
        _set(result, "degree", _DEGREE.get(body[7]))
        return
    # Legacy compact form such as V-2AAI-3S.
    chars = raw.replace("-", "")
    offset = 2 if len(chars) > 1 and chars[1].isdigit() else 1
    if len(chars) > offset + 2:
        _set(result, "tense", _GREEK_TENSE.get(chars[offset]))
        _set(result, "voice", _GREEK_VOICE.get(chars[offset + 1]))
        _set(result, "mood", _GREEK_MOOD.get(chars[offset + 2]))
    if "-" in raw:
        tail = raw.rsplit("-", 1)[-1]
        _set(result, "person", _PERSON.get(_char(tail, 0)))
        _set(result, "number", _NUMBER.get(_char(tail, 1)))


def decode_morphology(language: str, code: str | None) -> dict[str, Any]:
    normalized = str(language or "").strip().lower()
    if normalized == "greek":
        return decode_greek_morphology(code)
    if normalized == "aramaic":
        return decode_aramaic_morphology(code)
    if normalized == "hebrew":
        return decode_hebrew_morphology(code)
    return {"code": str(code or ""), "unknown_language": language}


def _char(value: str, index: int) -> str:
    return value[index] if len(value) > index else ""


def _set(target: dict[str, Any], key: str, value: str | None) -> None:
    if value:
        target[key] = value
