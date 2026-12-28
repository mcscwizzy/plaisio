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


_POS_PLAIN = {
    "verb": "verb", "noun": "noun", "adjective": "adjective", "adverb": "adverb",
    "pronoun": "pronoun", "preposition": "preposition", "conjunction": "conjunction",
    "particle": "particle", "article": "article", "interjection": "interjection",
    "suffix": "suffix",
}
_HEBREW_STEM_PLAIN = {
    "qal": "simple stem", "niphal": "passive or reflexive stem",
    "piel": "intensive stem", "pual": "passive intensive stem",
    "hiphil": "causative active stem", "hophal": "causative passive stem",
    "hithpael": "reflexive or reciprocal stem",
    "qal passive": "passive form of the simple stem",
    "peal": "simple stem", "peil": "passive stem", "pael": "intensive stem",
    "ithpaal": "reflexive intensive stem", "aphel": "causative stem",
    "haphel": "causative stem", "saphel": "causative stem",
    "shaphel": "causative stem", "hophal": "causative passive stem",
}
_TENSE_PLAIN = {
    "present": "present (ongoing or current action)",
    "imperfect": "imperfect (not completed or ongoing action)",
    "future": "future",
    "aorist": "aorist (simple or undefined action)",
    "perfect": "perfect (completed action or resulting state)",
    "pluperfect": "pluperfect (completed action before another past action)",
    "sequential perfect": "sequential perfect (connected narrative action)",
    "sequential imperfect": "sequential imperfect (connected narrative action)",
}
_MOOD_PLAIN = {
    "indicative": "indicative (statement of fact)",
    "imperative": "imperative (command)",
    "subjunctive": "subjunctive (possibility or purpose)",
    "optative": "optative (wish or potential)",
    "infinitive": "infinitive (verbal noun)",
    "participle": "participle (verbal adjective)",
}
_VOICE_PLAIN = {
    "active": "active (subject performs the action)",
    "middle": "middle (subject relates to or receives the action)",
    "passive": "passive (subject receives the action)",
    "middle/passive": "middle or passive (form does not distinguish both)",
}
_STATE_PLAIN = {
    "absolute": "absolute state (standalone form)",
    "construct": "construct state (linked to a following word)",
    "determined": "determined state (definite form)",
}
_SUFFIX_PLAIN = {
    "pronominal": "pronominal suffix (attached pronoun)",
    "directional he": "directional ending",
    "paragogic he": "paragogic ending",
    "paragogic nun": "paragogic ending",
    "definite article": "attached definite article",
}


def _article(word: str) -> str:
    return "an" if word[:1].lower() in "aeiou" else "a"


def _describe_segment(segment: dict[str, Any], *, language: str, role: str) -> str:
    if not isinstance(segment, dict) or not segment:
        return ""
    pos = str(segment.get("part_of_speech") or "").strip()
    bits: list[str] = []
    if pos:
        if pos == "particle" and segment.get("suffix_type") == "definite article":
            bits.append("attached definite article")
        elif pos == "suffix":
            suffix_type = str(segment.get("suffix_type") or "").replace("_", " ")
            bits.append(_SUFFIX_PLAIN.get(suffix_type, "pronominal suffix (attached pronoun)"))
        else:
            bits.append(f"{_article(pos)} {_POS_PLAIN.get(pos, pos)}")
    if segment.get("particle_type"):
        particle_type = str(segment["particle_type"]).replace("_", " ")
        if not (pos == "particle" and particle_type == "definite article" and bits):
            bits.append(particle_type)
    if segment.get("suffix_type") and pos != "suffix":
        suffix_type = str(segment["suffix_type"])
        if not (pos == "particle" and suffix_type == "definite article"):
            plain = _SUFFIX_PLAIN.get(suffix_type, suffix_type)
            if plain not in " ".join(bits):
                bits.append(plain)
    if segment.get("person"):
        bits.append(f"{segment['person']} person")
    if segment.get("gender"):
        bits.append(str(segment["gender"]))
    if segment.get("number"):
        bits.append(str(segment["number"]))
    for key in ("conjugation", "stem"):
        if segment.get(key):
            bits.append(str(segment[key]).replace("_", " "))
    return " ".join(bits)


def explain_morphology(language: str, code: str | None) -> dict[str, Any]:
    """Return a plain-language explanation and scholarly terms for a code.

    Explanations are derived only from the deterministic decoded morphology.
    They describe grammar, not the meaning of a token in a context.
    """

    normalized_language = str(language or "").strip().lower()
    raw_code = str(code or "").strip()
    decoded = decode_morphology(normalized_language, raw_code)
    result: dict[str, Any] = {
        "language": normalized_language,
        "code": raw_code,
        "plain_language": "",
        "summary": "",
        "scholarly_terms": {},
        "details": [],
    }
    if not raw_code:
        return result
    if decoded.get("unknown_code"):
        result["plain_language"] = (
            f"Morphology code {raw_code} is not decoded by the deterministic decoder."
        )
        result["summary"] = raw_code
        result["scholarly_terms"] = {"code": raw_code, "decoded": False}
        return result

    terms = {
        key: str(value).replace("_", " ")
        for key, value in decoded.items()
        if key not in {"code", "prefixes", "suffixes"} and value not in (None, "")
    }
    result["scholarly_terms"] = terms

    pos = str(decoded.get("part_of_speech") or "").strip()
    details: list[tuple[str, str]] = []
    sentences: list[str] = []
    summary_bits: list[str] = []

    if pos:
        label = _POS_PLAIN.get(pos, pos)
        details.append(("Part of speech", label))
    if decoded.get("noun_type"):
        details.append(("Noun type", str(decoded["noun_type"]).replace("_", " ")))
    if decoded.get("pronoun_type"):
        details.append(("Pronoun type", str(decoded["pronoun_type"]).replace("_", " ")))
    if decoded.get("stem") or decoded.get("conjugation"):
        stem = str(decoded.get("stem") or "").strip()
        conjugation = str(decoded.get("conjugation") or "").strip()
        if stem:
            plain_stem = _HEBREW_STEM_PLAIN.get(stem.lower(), "")
            details.append(("Stem", f"{stem}{f' — {plain_stem}' if plain_stem else ''}"))
            summary_bits.append(stem.capitalize())
        if conjugation:
            tense_plain = _TENSE_PLAIN.get(conjugation.lower(), "")
            details.append(("Verb form", f"{conjugation}{f' — {tense_plain}' if tense_plain else ''}"))
            summary_bits.append(conjugation)
            if tense_plain and conjugation.lower() not in {"participle active", "participle passive"}:
                explanation = tense_plain.split(" (", 1)[-1]
                sentences.append(f"Verb form: {conjugation} ({explanation}")
    if decoded.get("tense"):
        tense = str(decoded["tense"])
        plain = _TENSE_PLAIN.get(tense.lower(), "")
        details.append(("Tense", f"{tense}{f' — {plain}' if plain else ''}"))
        summary_bits.append(tense)
        if plain:
            sentences.append(f"Tense: {tense} — {plain}.")
    if decoded.get("voice"):
        voice = str(decoded["voice"])
        plain = _VOICE_PLAIN.get(voice.lower(), "")
        details.append(("Voice", f"{voice}{f' — {plain}' if plain else ''}"))
        summary_bits.append(voice)
        if plain:
            sentences.append(f"Voice: {voice} — {plain}.")
    if decoded.get("mood"):
        mood = str(decoded["mood"])
        plain = _MOOD_PLAIN.get(mood.lower(), "")
        details.append(("Mood", f"{mood}{f' — {plain}' if plain else ''}"))
        summary_bits.append(mood)
        if plain:
            sentences.append(f"Mood: {mood} — {plain}.")
    person = str(decoded.get("person") or "").strip()
    gender = str(decoded.get("gender") or "").strip()
    number = str(decoded.get("number") or "").strip()
    if person:
        details.append(("Person", f"{person} person"))
        summary_bits.append(f"{person} person")
    if gender:
        details.append(("Gender", gender))
        summary_bits.append(gender)
    if number:
        details.append(("Number", number))
        summary_bits.append(number)
    if decoded.get("case"):
        case = str(decoded["case"])
        details.append(("Case", case))
        summary_bits.append(case)
    if decoded.get("degree"):
        details.append(("Degree", str(decoded["degree"]).replace("_", " ")))
    if decoded.get("state"):
        state = str(decoded["state"])
        plain = _STATE_PLAIN.get(state.lower(), "")
        details.append(("State", f"{state}{f' — {plain}' if plain else ''}"))
        summary_bits.append(state)
        if plain:
            sentences.append(f"State: {state} — {plain}.")
    if decoded.get("suffix_type"):
        suffix_type = str(decoded["suffix_type"])
        details.append(("Suffix type", suffix_type.replace("_", " ")))
    if decoded.get("particle_type"):
        details.append(("Particle type", str(decoded["particle_type"]).replace("_", " ")))

    for prefix in decoded.get("prefixes") or []:
        if not isinstance(prefix, dict):
            continue
        description = _describe_segment(prefix, language=normalized_language, role="prefix")
        if description:
            details.append(("Prefix", description))
            sentences.append(f"Prefix: {description}.")
    for suffix in decoded.get("suffixes") or []:
        if not isinstance(suffix, dict):
            continue
        description = _describe_segment(suffix, language=normalized_language, role="suffix")
        if description:
            details.append(("Suffix", description))
            sentences.append(f"Suffix: {description}.")

    # A compact human summary such as
    # "verb, Qal, perfect, third person masculine singular".
    if pos:
        summary_bits.insert(0, _POS_PLAIN.get(pos, pos))
    # Keep natural word order: part of speech, stem/tense/voice/mood,
    # case, person, gender, number, state.
    ordered: list[str] = []
    for token in summary_bits:
        if token and token not in ordered:
            ordered.append(token)
    summary = ", ".join(ordered)
    if summary:
        result["summary"] = summary
        sentences.insert(0, f"{summary[0].upper() + summary[1:]}.")

    # Prefix/suffix detail already carries its own sentence; keep a readable
    # paragraph of short sentences for users without formal training.
    result["plain_language"] = " ".join(dict.fromkeys(sentences)) or summary or raw_code
    result["details"] = [{"label": label, "value": value} for label, value in details]
    return result
