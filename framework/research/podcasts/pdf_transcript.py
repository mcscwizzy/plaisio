"""Deterministic, bounded raw PDF text extraction for transcript normalization.

This module extracts text from authorized local PDF bytes without external
dependencies. It supports classic PDF objects, object streams, page trees,
FlateDecode/ASCIIHexDecode/ASCII85Decode streams, simple and composite fonts
with ToUnicode CMaps, and page-preserving extraction. The output is a list of
page text strings in PDF page-tree order so the normalizer can create stable
page locators. The parser is deterministic for the same input bytes and
parser version and fails closed on malformed, truncated, encrypted, or
unsupported input.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any, Mapping

PDF_EXTRACTOR_VERSION = "pdf-transcript/1.0"
MAX_PDF_OBJECTS = 50_000
MAX_PDF_PAGES = 5_000
MAX_DECODED_STREAM_BYTES = 20_000_000
MAX_TEXT_CHARS = 10_000_000
MAX_XOBJECT_DEPTH = 4
MAX_CONTENT_TOKENS = 2_000_000

_OBJ_HEADER_RE = re.compile(rb"(?<![0-9])(\d+)\s+(\d+)\s+obj\b")
_WHITESPACE = b"\x00\t\n\x0c\r "
_DELIMITERS = b"()<>[]{}/%"
_NUMBER_RE = re.compile(rb"^[+-]?(?:\d+\.?\d*|\.\d+)$")
_ESCAPES = {
    ord("n"): b"\n",
    ord("r"): b"\r",
    ord("t"): b"\t",
    ord("b"): b"\b",
    ord("f"): b"\f",
    ord("("): b"(",
    ord(")"): b")",
    ord("\\"): b"\\",
}
_ASCII_WHITESPACE = set(b" \t\r\n\f\x00")
_GLYPH_NAMES = {
    "space": " ",
    "exclam": "!",
    "quotedbl": '"',
    "numbersign": "#",
    "dollar": "$",
    "percent": "%",
    "ampersand": "&",
    "quotesingle": "'",
    "parenleft": "(",
    "parenright": ")",
    "asterisk": "*",
    "plus": "+",
    "comma": ",",
    "hyphen": "-",
    "period": ".",
    "slash": "/",
    "zero": "0",
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
    "colon": ":",
    "semicolon": ";",
    "less": "<",
    "equal": "=",
    "greater": ">",
    "question": "?",
    "at": "@",
    "bracketleft": "[",
    "backslash": "\\",
    "bracketright": "]",
    "asciicircum": "^",
    "underscore": "_",
    "grave": "`",
    "braceleft": "{",
    "bar": "|",
    "braceright": "}",
    "asciitilde": "~",
    "quoteright": "\u2019",
    "quoteleft": "\u2018",
    "quotedblleft": "\u201c",
    "quotedblright": "\u201d",
    "endash": "\u2013",
    "emdash": "\u2014",
    "bullet": "\u2022",
    "ellipsis": "\u2026",
    "fi": "fi",
    "fl": "fl",
    "ff": "ff",
    "ffi": "ffi",
    "ffl": "ffl",
}


class PDFExtractionError(Exception):
    """Deterministic PDF extraction failure with a stable code."""

    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            payload["details"] = self.details
        return payload


class _Name(str):
    """PDF name object (without the leading slash)."""


class _Keyword(str):
    """Unquoted PDF keyword token."""


@dataclass(frozen=True)
class _Ref:
    num: int
    gen: int = 0


@dataclass
class _Stream:
    obj_num: int
    dictionary: dict[str, Any]
    raw: bytes
    start: int
    direct_length: int | None = None
    length_ref: _Ref | None = None


@dataclass
class _PageRecord:
    obj_num: int
    dictionary: dict[str, Any]
    resources: dict[str, Any]


class _ObjectParser:
    def __init__(self, data: bytes, pos: int = 0) -> None:
        self.data = data
        self.pos = pos
        self.length = len(data)

    def _skip_ws(self) -> None:
        data = self.data
        length = self.length
        while self.pos < length:
            value = data[self.pos]
            if value in _WHITESPACE:
                self.pos += 1
                continue
            if value == ord("%"):
                end = data.find(b"\n", self.pos)
                self.pos = length if end < 0 else end + 1
                continue
            break

    def _peek_keyword(self, word: bytes) -> bool:
        start = self.pos
        end = start + len(word)
        if self.data[start:end] != word:
            return False
        if end < self.length and self.data[end] not in _WHITESPACE + _DELIMITERS:
            return False
        return True

    def _consume_keyword(self, word: bytes) -> bool:
        if not self._peek_keyword(word):
            return False
        self.pos += len(word)
        return True

    def _parse_name(self) -> _Name:
        if self.pos >= self.length or self.data[self.pos] != ord("/"):
            raise PDFExtractionError("PDF_MALFORMED", "Expected a PDF name object.")
        self.pos += 1
        start = self.pos
        while self.pos < self.length and self.data[self.pos] not in _WHITESPACE + _DELIMITERS:
            self.pos += 1
        raw = self.data[start:self.pos]
        pieces = bytearray()
        index = 0
        while index < len(raw):
            if raw[index] == ord("#") and index + 2 < len(raw):
                try:
                    pieces.append(int(raw[index + 1:index + 3].decode("ascii"), 16))
                    index += 3
                    continue
                except (ValueError, UnicodeDecodeError):
                    pass
            pieces.append(raw[index])
            index += 1
        return _Name(pieces.decode("latin-1"))

    def _parse_literal_string(self) -> bytes:
        self.pos += 1  # opening parenthesis
        output = bytearray()
        depth = 1
        while self.pos < self.length:
            value = self.data[self.pos]
            self.pos += 1
            if value == ord("\\"):
                if self.pos >= self.length:
                    raise PDFExtractionError("PDF_MALFORMED", "Unterminated PDF string escape.")
                escaped = self.data[self.pos]
                self.pos += 1
                if escaped in _ESCAPES:
                    output.extend(_ESCAPES[escaped])
                elif ord("0") <= escaped <= ord("7"):
                    octal = bytes([escaped])
                    for _ in range(2):
                        if self.pos < self.length and ord("0") <= self.data[self.pos] <= ord("7"):
                            octal += bytes([self.data[self.pos]])
                            self.pos += 1
                        else:
                            break
                    output.append(int(octal, 8) & 0xFF)
                elif escaped == ord("\r"):
                    if self.pos < self.length and self.data[self.pos] == ord("\n"):
                        self.pos += 1
                elif escaped == ord("\n"):
                    continue
                else:
                    output.append(escaped)
                continue
            if value == ord("("):
                depth += 1
                output.append(value)
                continue
            if value == ord(")"):
                depth -= 1
                if depth == 0:
                    return bytes(output)
                output.append(value)
                continue
            output.append(value)
        raise PDFExtractionError("PDF_MALFORMED", "Unterminated PDF literal string.")

    def _parse_hex_string(self) -> bytes:
        self.pos += 1  # opening angle
        start = self.pos
        end = self.data.find(b">", start)
        if end < 0:
            raise PDFExtractionError("PDF_MALFORMED", "Unterminated PDF hex string.")
        raw = bytes(ch for ch in self.data[start:end] if ch not in _WHITESPACE)
        self.pos = end + 1
        if len(raw) % 2:
            raw += b"0"
        try:
            return bytes.fromhex(raw.decode("ascii"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise PDFExtractionError("PDF_MALFORMED", "Malformed PDF hex string.") from exc

    def _parse_array(self) -> list[Any]:
        self.pos += 1
        items: list[Any] = []
        while True:
            self._skip_ws()
            if self.pos >= self.length:
                raise PDFExtractionError("PDF_MALFORMED", "Unterminated PDF array.")
            if self.data[self.pos] == ord("]"):
                self.pos += 1
                return items
            if len(items) > MAX_PDF_OBJECTS:
                raise PDFExtractionError("PDF_MALFORMED", "PDF array exceeds the object bound.")
            items.append(self.parse_value())

    def _parse_dict(self) -> dict[str, Any]:
        self.pos += 2  # <<
        result: dict[str, Any] = {}
        while True:
            self._skip_ws()
            if self.pos >= self.length:
                raise PDFExtractionError("PDF_MALFORMED", "Unterminated PDF dictionary.")
            if self.data[self.pos:self.pos + 2] == b">>":
                self.pos += 2
                return result
            key = self._parse_name()
            self._skip_ws()
            result[str(key)] = self.parse_value()
            if len(result) > MAX_PDF_OBJECTS:
                raise PDFExtractionError("PDF_MALFORMED", "PDF dictionary exceeds the object bound.")

    def _parse_token(self) -> bytes:
        start = self.pos
        while self.pos < self.length and self.data[self.pos] not in _WHITESPACE + _DELIMITERS:
            self.pos += 1
        return self.data[start:self.pos]

    def parse_value(self) -> Any:
        self._skip_ws()
        if self.pos >= self.length:
            raise PDFExtractionError("PDF_MALFORMED", "Unexpected end of PDF object.")
        value = self.data[self.pos]
        if value == ord("/"):
            return self._parse_name()
        if value == ord("("):
            return self._parse_literal_string()
        if value == ord("<"):
            if self.data[self.pos:self.pos + 2] == b"<<":
                return self._parse_dict()
            return self._parse_hex_string()
        if value == ord("["):
            return self._parse_array()
        if value == ord("]"):
            raise PDFExtractionError("PDF_MALFORMED", "Unexpected closing array bracket.")
        if value == ord(">") and self.data[self.pos:self.pos + 2] == b">>":
            raise PDFExtractionError("PDF_MALFORMED", "Unexpected closing dictionary marker.")
        if value in b"+-.0123456789":
            token = self._parse_token()
            if not token:
                raise PDFExtractionError("PDF_MALFORMED", "Malformed PDF number.")
            if b"." in token:
                try:
                    return float(token.decode("ascii"))
                except (ValueError, UnicodeDecodeError) as exc:
                    raise PDFExtractionError("PDF_MALFORMED", "Malformed PDF number.") from exc
            try:
                number = int(token.decode("ascii"))
            except (ValueError, UnicodeDecodeError) as exc:
                raise PDFExtractionError("PDF_MALFORMED", "Malformed PDF number.") from exc
            saved = self.pos
            self._skip_ws()
            if self.data[self.pos:self.pos + 1] in b"+-0123456789":
                gen_token = self._parse_token()
                self._skip_ws()
                if self._consume_keyword(b"R"):
                    try:
                        return _Ref(number, int(gen_token.decode("ascii")))
                    except (ValueError, UnicodeDecodeError) as exc:
                        raise PDFExtractionError("PDF_MALFORMED", "Malformed indirect reference.") from exc
            self.pos = saved
            return number
        token = self._parse_token()
        if not token:
            raise PDFExtractionError("PDF_MALFORMED", "Malformed PDF token.")
        if token == b"true":
            return True
        if token == b"false":
            return False
        if token == b"null":
            return None
        return _Keyword(token.decode("latin-1"))


def _resolve(value: Any, objects: Mapping[int, Any], *, depth: int = 0) -> Any:
    if depth > 64:
        raise PDFExtractionError("PDF_MALFORMED", "PDF reference chain is too deep.")
    if isinstance(value, _Ref):
        if value.num not in objects:
            raise PDFExtractionError(
                "PDF_MALFORMED",
                "PDF object reference points to a missing object.",
                object_number=value.num,
            )
        return _resolve(objects[value.num], objects, depth=depth + 1)
    return value


def _dict_value(value: Any) -> dict[str, Any] | None:
    if isinstance(value, _Stream):
        return value.dictionary
    if isinstance(value, dict):
        return value
    return None


def _name_value(value: Any) -> str | None:
    if isinstance(value, _Name):
        return str(value)
    return None


def _stream_filters(dictionary: Mapping[str, Any], objects: Mapping[int, Any]) -> list[str]:
    raw_filter = _resolve(dictionary.get("Filter"), objects)
    if raw_filter is None:
        return []
    if isinstance(raw_filter, _Name):
        return [str(raw_filter)]
    if isinstance(raw_filter, list):
        names: list[str] = []
        for item in raw_filter:
            resolved = _resolve(item, objects)
            if isinstance(resolved, _Name):
                names.append(str(resolved))
            else:
                raise PDFExtractionError("PDF_UNSUPPORTED", "Unsupported PDF stream filter declaration.")
        return names
    raise PDFExtractionError("PDF_UNSUPPORTED", "Unsupported PDF stream filter declaration.")


def _decode_ascii_hex(data: bytes) -> bytes:
    cleaned = bytes(ch for ch in data if ch not in _ASCII_WHITESPACE)
    terminator = cleaned.find(b">")
    if terminator >= 0:
        cleaned = cleaned[:terminator]
    if len(cleaned) % 2:
        cleaned += b"0"
    try:
        return bytes.fromhex(cleaned.decode("ascii"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise PDFExtractionError("PDF_MALFORMED", "Malformed ASCIIHex PDF stream.") from exc


def _decode_ascii85(data: bytes) -> bytes:
    import base64

    cleaned = bytes(ch for ch in data if ch not in _ASCII_WHITESPACE)
    if not cleaned.startswith(b"<~"):
        cleaned = b"<~" + cleaned
    if not cleaned.endswith(b"~>"):
        if cleaned.endswith(b"~"):
            cleaned += b">"
        else:
            cleaned += b"~>"
    try:
        return base64.a85decode(cleaned, adobe=True)
    except ValueError as exc:
        raise PDFExtractionError("PDF_MALFORMED", "Malformed ASCII85 PDF stream.") from exc


def _decode_stream(stream: _Stream, objects: Mapping[int, Any], *, max_bytes: int = MAX_DECODED_STREAM_BYTES) -> bytes:
    import zlib

    data = stream.raw
    for name in _stream_filters(stream.dictionary, objects):
        if name in {"FlateDecode", "Fl"}:
            try:
                decompressor = zlib.decompressobj()
                output = decompressor.decompress(data, max_bytes + 1)
                if len(output) > max_bytes or decompressor.unconsumed_tail:
                    raise PDFExtractionError(
                        "PDF_UNSUPPORTED",
                        "PDF stream exceeds the decoded size limit.",
                        max_bytes=max_bytes,
                    )
                output += decompressor.flush()
                if not decompressor.eof:
                    raise PDFExtractionError("PDF_MALFORMED", "Flate PDF stream is truncated or incomplete.")
            except zlib.error as exc:
                raise PDFExtractionError("PDF_MALFORMED", "Malformed Flate PDF stream.") from exc
            data = output
        elif name in {"ASCIIHexDecode", "AHx"}:
            data = _decode_ascii_hex(data)
        elif name in {"ASCII85Decode", "A85"}:
            data = _decode_ascii85(data)
        else:
            raise PDFExtractionError(
                "PDF_UNSUPPORTED",
                "Unsupported PDF stream filter.",
                filter=name,
            )
        if len(data) > max_bytes:
            raise PDFExtractionError(
                "PDF_UNSUPPORTED",
                "PDF stream exceeds the decoded size limit.",
                max_bytes=max_bytes,
            )
    return data


def _parse_all_objects(data: bytes) -> dict[int, Any]:
    objects: dict[int, Any] = {}
    position = 0
    length = len(data)
    object_count = 0
    while True:
        match = _OBJ_HEADER_RE.search(data, position)
        if match is None:
            break
        object_count += 1
        if object_count > MAX_PDF_OBJECTS:
            raise PDFExtractionError("PDF_MALFORMED", "PDF object count exceeds the configured bound.")
        obj_num = int(match.group(1))
        start = match.end()
        parser = _ObjectParser(data, start)
        try:
            value = parser.parse_value()
        except PDFExtractionError:
            raise
        parser._skip_ws()
        if parser._consume_keyword(b"stream"):
            value_dict = _dict_value(value)
            if value_dict is None:
                raise PDFExtractionError("PDF_MALFORMED", "PDF stream has no dictionary.")
            if data[parser.pos:parser.pos + 2] == b"\r\n":
                parser.pos += 2
            elif parser.pos < length and data[parser.pos:parser.pos + 1] in {b"\n", b"\r"}:
                parser.pos += 1
            stream_start = parser.pos
            length_value = value_dict.get("Length")
            direct_length: int | None = None
            length_ref: _Ref | None = None
            if isinstance(length_value, int):
                direct_length = length_value
            elif isinstance(length_value, _Ref):
                length_ref = length_value
            if direct_length is not None:
                if direct_length < 0 or stream_start + direct_length > length:
                    raise PDFExtractionError("PDF_MALFORMED", "PDF stream length exceeds available bytes.")
                stream_end = stream_start + direct_length
                check = stream_end
                while check < length and data[check] in _WHITESPACE:
                    check += 1
                if data[check:check + 9] != b"endstream":
                    raise PDFExtractionError(
                        "PDF_MALFORMED",
                        "PDF stream length does not match endstream marker (truncated or malformed stream).",
                    )
                raw = data[stream_start:stream_end]
                stream_end = check + 9
            else:
                endstream = data.find(b"endstream", stream_start)
                if endstream < 0:
                    raise PDFExtractionError("PDF_MALFORMED", "PDF stream has no endstream marker (truncated stream).")
                raw_end = endstream
                if raw_end >= 2 and data[raw_end - 2:raw_end] == b"\r\n":
                    raw_end -= 2
                elif raw_end >= 1 and data[raw_end - 1] in {10, 13}:
                    raw_end -= 1
                raw = data[stream_start:raw_end]
                stream_end = endstream + len(b"endstream")
            parser.pos = stream_end
            parser._skip_ws()
            if not parser._consume_keyword(b"endobj"):
                raise PDFExtractionError("PDF_MALFORMED", "PDF stream object has no endobj marker.")
            objects[obj_num] = _Stream(
                obj_num=obj_num,
                dictionary=value_dict,
                raw=raw,
                start=stream_start,
                direct_length=direct_length,
                length_ref=length_ref,
            )
            position = parser.pos
        else:
            if not parser._consume_keyword(b"endobj"):
                raise PDFExtractionError("PDF_MALFORMED", "PDF object has no endobj marker.")
            objects[obj_num] = value
            position = parser.pos
        if position >= length:
            break
    if not objects:
        raise PDFExtractionError("PDF_MALFORMED", "PDF contains no parsable objects.")
    return objects


def _resolve_stream_lengths(data: bytes, objects: dict[int, Any]) -> None:
    for obj in objects.values():
        if not isinstance(obj, _Stream) or obj.length_ref is None or obj.direct_length is not None:
            continue
        try:
            resolved = _resolve(obj.length_ref, objects)
        except PDFExtractionError:
            resolved = None
        if isinstance(resolved, int):
            if resolved < 0 or obj.start + resolved > len(data):
                raise PDFExtractionError("PDF_MALFORMED", "PDF stream length exceeds available bytes.")
            exact = data[obj.start:obj.start + resolved]
            check = obj.start + resolved
            while check < len(data) and data[check] in _WHITESPACE:
                check += 1
            if data[check:check + 9] != b"endstream":
                raise PDFExtractionError(
                    "PDF_MALFORMED",
                    "PDF stream length does not match endstream marker (truncated or malformed stream).",
                )
            obj.raw = exact
        elif resolved is not None:
            raise PDFExtractionError("PDF_MALFORMED", "PDF stream length is not an integer.")
        # If the length reference is missing, keep the bounded endstream slice
        # already validated during object scanning.


def _parse_object_stream(data: bytes, objects: dict[int, Any]) -> None:
    for obj in list(objects.values()):
        if not isinstance(obj, _Stream):
            continue
        obj_type = _resolve(obj.dictionary.get("Type"), objects)
        if _name_value(obj_type) != "ObjStm":
            continue
        decoded = _decode_stream(obj, objects)
        count_raw = _resolve(obj.dictionary.get("N"), objects)
        first_raw = _resolve(obj.dictionary.get("First"), objects)
        if not isinstance(count_raw, int) or not isinstance(first_raw, int):
            raise PDFExtractionError("PDF_MALFORMED", "Object stream is missing N or First.")
        if count_raw < 0 or count_raw > MAX_PDF_OBJECTS or first_raw < 0 or first_raw > len(decoded):
            raise PDFExtractionError("PDF_MALFORMED", "Object stream header is invalid.")
        header = decoded[:first_raw].split()
        if len(header) < count_raw * 2:
            raise PDFExtractionError("PDF_MALFORMED", "Object stream header is truncated.")
        entries: list[tuple[int, int]] = []
        for index in range(count_raw):
            try:
                inner_num = int(header[index * 2])
                offset = int(header[index * 2 + 1])
            except (ValueError, IndexError) as exc:
                raise PDFExtractionError("PDF_MALFORMED", "Object stream header entry is invalid.") from exc
            if offset < 0 or first_raw + offset > len(decoded):
                raise PDFExtractionError("PDF_MALFORMED", "Object stream entry offset is invalid.")
            entries.append((inner_num, offset))
        entries.sort(key=lambda item: item[1])
        for index, (inner_num, offset) in enumerate(entries):
            start = first_raw + offset
            end = first_raw + entries[index + 1][1] if index + 1 < len(entries) else len(decoded)
            parser = _ObjectParser(decoded[:end], start)
            parsed = parser.parse_value()
            objects.setdefault(inner_num, parsed)


def _has_encryption(data: bytes, objects: Mapping[int, Any]) -> bool:
    for obj in objects.values():
        dictionary = _dict_value(obj)
        if dictionary is not None:
            if "Encrypt" in dictionary:
                return True
            obj_type = dictionary.get("Type")
            if isinstance(obj_type, _Name) and str(obj_type) == "XRef" and "Encrypt" in dictionary:
                return True
    for match in re.finditer(rb"trailer\s*(?=<<)", data):
        parser = _ObjectParser(data, match.end())
        try:
            trailer = parser.parse_value()
        except PDFExtractionError:
            continue
        if isinstance(trailer, dict) and "Encrypt" in trailer:
            return True
    return False


def _parse_pages(objects: Mapping[int, Any]) -> list[_PageRecord]:
    def collect(node: Any, inherited_resources: dict[str, Any], visited: set[int], pages: list[_PageRecord], depth: int) -> None:
        if depth > 128:
            raise PDFExtractionError("PDF_MALFORMED", "PDF page tree is too deep.")
        ref_num = node.num if isinstance(node, _Ref) else None
        if ref_num is not None:
            if ref_num in visited:
                raise PDFExtractionError("PDF_MALFORMED", "PDF page tree contains a cycle.")
            visited.add(ref_num)
        resolved = _resolve(node, objects)
        dictionary = _dict_value(resolved)
        if dictionary is None:
            raise PDFExtractionError("PDF_MALFORMED", "PDF page tree node is not a dictionary.")
        own_resources = _dict_value(_resolve(dictionary.get("Resources"), objects))
        resources = own_resources if own_resources is not None else inherited_resources
        node_type = _name_value(_resolve(dictionary.get("Type"), objects))
        if node_type == "Pages":
            kids = _resolve(dictionary.get("Kids"), objects)
            if not isinstance(kids, list):
                raise PDFExtractionError("PDF_MALFORMED", "PDF pages node has no Kids array.")
            for kid in kids:
                collect(kid, resources, visited, pages, depth + 1)
        elif node_type == "Page":
            pages.append(_PageRecord(
                obj_num=int(ref_num or 0),
                dictionary=dictionary,
                resources=resources,
            ))
            if len(pages) > MAX_PDF_PAGES:
                raise PDFExtractionError("PDF_MALFORMED", "PDF page count exceeds the configured bound.")
        else:
            # Traverse unknown wrapper nodes only when they have Kids.
            kids = _resolve(dictionary.get("Kids"), objects)
            if isinstance(kids, list):
                for kid in kids:
                    collect(kid, resources, visited, pages, depth + 1)
            else:
                raise PDFExtractionError("PDF_MALFORMED", "PDF page tree contains an unknown node type.")

    categories: dict[int, Any] = {}
    for obj_num in sorted(objects):
        dictionary = _dict_value(objects[obj_num])
        if dictionary is not None and _name_value(_resolve(dictionary.get("Type"), objects)) == "Catalog":
            categories[obj_num] = dictionary
    if categories:
        catalog = categories[min(categories)]
        root_ref = catalog.get("Pages")
        if root_ref is not None:
            pages: list[_PageRecord] = []
            collect(root_ref, {}, set(), pages, 0)
            if pages:
                return pages
    fallback: list[_PageRecord] = []
    for obj_num in sorted(objects):
        dictionary = _dict_value(objects[obj_num])
        if dictionary is None:
            continue
        if _name_value(_resolve(dictionary.get("Type"), objects)) == "Page":
            resources = _dict_value(_resolve(dictionary.get("Resources"), objects)) or {}
            fallback.append(_PageRecord(obj_num=obj_num, dictionary=dictionary, resources=resources))
    if fallback:
        if len(fallback) > MAX_PDF_PAGES:
            raise PDFExtractionError("PDF_MALFORMED", "PDF page count exceeds the configured bound.")
        return fallback
    raise PDFExtractionError("PDF_MALFORMED", "PDF contains no pages.")


def _hex_to_bytes(value: str) -> bytes:
    cleaned = re.sub(r"\s+", "", value)
    if len(cleaned) % 2:
        cleaned += "0"
    try:
        return bytes.fromhex(cleaned)
    except ValueError as exc:
        raise PDFExtractionError("PDF_MALFORMED", "Malformed ToUnicode CMap hex value.") from exc


def _unicode_from_bytes(raw: bytes) -> str:
    if not raw:
        return ""
    try:
        return raw.decode("utf-16-be")
    except UnicodeDecodeError:
        try:
            return raw.decode("latin-1")
        except UnicodeDecodeError:
            return ""


def _increment_unicode(text: str, offset: int) -> str:
    if not text:
        return text
    if offset == 0:
        return text
    last = ord(text[-1]) + offset
    if 0 <= last <= 0x10FFFF:
        return text[:-1] + chr(last)
    return text


def _parse_tounicode(data: bytes) -> dict[bytes, str]:
    try:
        text = data.decode("latin-1")
    except UnicodeDecodeError as exc:
        raise PDFExtractionError("PDF_MALFORMED", "ToUnicode CMap is not decodable.") from exc
    mapping: dict[bytes, str] = {}
    for block in re.findall(r"beginbfchar(.*?)endbfchar", text, flags=re.DOTALL):
        for source_hex, target_hex in re.findall(r"<([0-9A-Fa-f\s]+)>\s*<([0-9A-Fa-f\s]+)>", block):
            mapping[_hex_to_bytes(source_hex)] = _unicode_from_bytes(_hex_to_bytes(target_hex))
    for block in re.findall(r"beginbfrange(.*?)endbfrange", text, flags=re.DOTALL):
        pattern = re.compile(
            r"<([0-9A-Fa-f\s]+)>\s*<([0-9A-Fa-f\s]+)>\s*(?:<([0-9A-Fa-f\s]+)>|\[([^\]]*)\])",
            flags=re.DOTALL,
        )
        for match in pattern.finditer(block):
            low = _hex_to_bytes(match.group(1))
            high = _hex_to_bytes(match.group(2))
            if not low or len(low) != len(high):
                raise PDFExtractionError("PDF_MALFORMED", "Malformed ToUnicode range.")
            if match.group(3) is not None:
                destination = _unicode_from_bytes(_hex_to_bytes(match.group(3)))
                low_value = int.from_bytes(low, "big")
                high_value = int.from_bytes(high, "big")
                if high_value < low_value or high_value - low_value > 65535:
                    raise PDFExtractionError("PDF_MALFORMED", "Malformed ToUnicode range.")
                width = len(low)
                for delta in range(high_value - low_value + 1):
                    source = (low_value + delta).to_bytes(width, "big")
                    mapping[source] = _increment_unicode(destination, delta)
            else:
                targets = re.findall(r"<([0-9A-Fa-f\s]+)>", match.group(4) or "")
                low_value = int.from_bytes(low, "big")
                width = len(low)
                for delta, target_hex in enumerate(targets):
                    mapping[(low_value + delta).to_bytes(width, "big")] = _unicode_from_bytes(
                        _hex_to_bytes(target_hex)
                    )
    return mapping


class _FontDecoder:
    def __init__(
        self,
        *,
        cmap: dict[bytes, str] | None = None,
        encoding: str = "cp1252",
        differences: dict[int, str] | None = None,
        two_byte_default: bool = False,
    ) -> None:
        self.cmap = cmap or {}
        self.encoding = encoding
        self.differences = differences or {}
        self.two_byte_default = two_byte_default
        self.widths = sorted({len(key) for key in self.cmap}, reverse=True)

    def _fallback_byte(self, value: int) -> str:
        if value in self.differences:
            return self.differences[value]
        try:
            return bytes([value]).decode(self.encoding, errors="replace")
        except LookupError:
            return bytes([value]).decode("cp1252", errors="replace")

    def decode(self, raw: bytes) -> str:
        if not raw:
            return ""
        if self.cmap:
            output: list[str] = []
            position = 0
            while position < len(raw):
                matched = False
                for width in self.widths:
                    if position + width <= len(raw):
                        key = raw[position:position + width]
                        if key in self.cmap:
                            output.append(self.cmap[key])
                            position += width
                            matched = True
                            break
                if matched:
                    continue
                if self.two_byte_default and position + 2 <= len(raw):
                    output.append(_unicode_from_bytes(raw[position:position + 2]))
                    position += 2
                else:
                    output.append(self._fallback_byte(raw[position]))
                    position += 1
            return "".join(output)
        if self.two_byte_default:
            return _unicode_from_bytes(raw)
        return "".join(self._fallback_byte(value) for value in raw)


def _encoding_name(value: Any) -> str:
    name = _name_value(value)
    return {
        "WinAnsiEncoding": "cp1252",
        "MacRomanEncoding": "mac_roman",
        "StandardEncoding": "latin-1",
        "PDFDocEncoding": "latin-1",
    }.get(str(name or ""), "cp1252")


def _build_font_decoder(font_value: Any, objects: Mapping[int, Any]) -> _FontDecoder:
    font = _dict_value(_resolve(font_value, objects))
    if font is None:
        return _FontDecoder()
    subtype = _name_value(_resolve(font.get("Subtype"), objects)) or ""
    two_byte = subtype == "Type0"
    cmap: dict[bytes, str] | None = None
    to_unicode = _resolve(font.get("ToUnicode"), objects)
    if isinstance(to_unicode, _Stream):
        cmap = _parse_tounicode(_decode_stream(to_unicode, objects))
    encoding_raw = _resolve(font.get("Encoding"), objects)
    encoding = "cp1252"
    differences: dict[int, str] = {}
    if isinstance(encoding_raw, _Name):
        encoding = _encoding_name(encoding_raw)
    elif isinstance(encoding_raw, dict):
        encoding = _encoding_name(encoding_raw.get("BaseEncoding"))
        diff_raw = _resolve(encoding_raw.get("Differences"), objects)
        if isinstance(diff_raw, list):
            code = 0
            for item in diff_raw:
                resolved = _resolve(item, objects)
                if isinstance(resolved, int):
                    code = resolved
                    continue
                if isinstance(resolved, _Name):
                    differences[code] = _GLYPH_NAMES.get(str(resolved), chr(code) if 0 <= code < 256 else "")
                    code += 1
    return _FontDecoder(
        cmap=cmap,
        encoding=encoding,
        differences=differences,
        two_byte_default=two_byte,
    )


class _ContentLexer:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0
        self.length = len(data)

    def _skip_ws(self) -> None:
        while self.pos < self.length:
            value = self.data[self.pos]
            if value in _WHITESPACE:
                self.pos += 1
                continue
            if value == ord("%"):
                end = self.data.find(b"\n", self.pos)
                self.pos = self.length if end < 0 else end + 1
                continue
            break

    def _read_literal(self) -> bytes:
        parser = _ObjectParser(self.data, self.pos)
        result = parser._parse_literal_string()
        self.pos = parser.pos
        return result

    def _read_hex(self) -> bytes:
        parser = _ObjectParser(self.data, self.pos)
        result = parser._parse_hex_string()
        self.pos = parser.pos
        return result

    def _read_name(self) -> str:
        parser = _ObjectParser(self.data, self.pos)
        result = parser._parse_name()
        self.pos = parser.pos
        return str(result)

    def _read_number(self) -> int | float:
        start = self.pos
        while self.pos < self.length and self.data[self.pos] not in _WHITESPACE + _DELIMITERS:
            self.pos += 1
        token = self.data[start:self.pos]
        text = token.decode("ascii", errors="replace")
        try:
            return float(text) if "." in text else int(text)
        except ValueError as exc:
            raise PDFExtractionError("PDF_MALFORMED", "Malformed PDF content number.") from exc

    def _read_token(self) -> tuple[str, Any]:
        self._skip_ws()
        if self.pos >= self.length:
            return "eof", None
        value = self.data[self.pos]
        if value == ord("("):
            return "string", self._read_literal()
        if value == ord("<"):
            if self.data[self.pos:self.pos + 2] == b"<<":
                self.pos += 2
                # Content dictionaries are rare operands; parse minimally.
                parser = _ObjectParser(self.data, self.pos - 2)
                dict_value = parser.parse_value()
                self.pos = parser.pos
                return "dict", dict_value
            return "string", self._read_hex()
        if value == ord("["):
            self.pos += 1
            items: list[Any] = []
            while True:
                kind, item = self._read_token()
                if kind == "eof":
                    raise PDFExtractionError("PDF_MALFORMED", "Unterminated PDF content array.")
                if kind == "end_array":
                    return "array", items
                items.append(item)
                if len(items) > MAX_PDF_OBJECTS:
                    raise PDFExtractionError("PDF_MALFORMED", "PDF content array exceeds bound.")
        if value == ord("]"):
            self.pos += 1
            return "end_array", None
        if value == ord("/"):
            return "name", self._read_name()
        if value in b"+-.0123456789":
            return "number", self._read_number()
        start = self.pos
        while self.pos < self.length and self.data[self.pos] not in _WHITESPACE + _DELIMITERS:
            self.pos += 1
        token = self.data[start:self.pos].decode("latin-1")
        if token in {"true", "false", "null"}:
            return "keyword", token
        return "operator", token


@dataclass
class _TextState:
    blocks: list[str] = field(default_factory=list)
    block_lines: list[str] = field(default_factory=list)
    line: list[str] = field(default_factory=list)
    in_text: bool = False
    last_x: float | None = None
    last_y: float | None = None
    last_dy: float = 0.0

    def append(self, text: str) -> None:
        if text:
            self.line.append(text)

    def line_has_text(self) -> bool:
        return bool("".join(self.line).strip())

    def flush_line(self) -> None:
        joined = "".join(self.line).strip()
        self.line = []
        if joined:
            self.block_lines.append(joined)

    def flush_block(self) -> None:
        self.flush_line()
        if self.block_lines:
            self.blocks.append("\n".join(self.block_lines))
            self.block_lines = []
        self.in_text = False

    def result(self) -> str:
        self.flush_block()
        return "\n\n".join(block for block in self.blocks if block.strip()).strip()


class _ContentExtractor:
    def __init__(self, objects: Mapping[int, Any]) -> None:
        self.objects = objects
        self.font_cache: dict[int, _FontDecoder] = {}

    def _font_for(self, resources: Mapping[str, Any], name: str) -> _FontDecoder:
        fonts_raw = _resolve(resources.get("Font"), self.objects)
        fonts = _dict_value(fonts_raw)
        if fonts is None:
            return _FontDecoder()
        font_value = fonts.get(name)
        if isinstance(font_value, _Ref):
            key = font_value.num
            if key in self.font_cache:
                return self.font_cache[key]
            decoder = _build_font_decoder(font_value, self.objects)
            self.font_cache[key] = decoder
            return decoder
        return _build_font_decoder(font_value, self.objects)

    def _extract_content(
        self,
        content: bytes,
        resources: Mapping[str, Any],
        state: _TextState,
        *,
        depth: int = 0,
        token_budget: list[int] | None = None,
    ) -> None:
        if depth > MAX_XOBJECT_DEPTH:
            raise PDFExtractionError("PDF_MALFORMED", "PDF form XObject nesting is too deep.")
        if token_budget is None:
            token_budget = [MAX_CONTENT_TOKENS]
        lexer = _ContentLexer(content)
        operands: list[Any] = []
        current_font = _FontDecoder()
        font_size = 12.0
        while True:
            kind, value = lexer._read_token()
            if kind == "eof":
                break
            token_budget[0] -= 1
            if token_budget[0] < 0:
                raise PDFExtractionError("PDF_MALFORMED", "PDF content stream exceeds the token bound.")
            if kind != "operator":
                operands.append(value)
                continue
            op = str(value)
            if op == "BI":
                # Skip inline images safely by locating the EI operator.
                id_match = re.search(rb"(?<!\S)ID[\s]", content[lexer.pos:])
                if id_match is None:
                    raise PDFExtractionError("PDF_MALFORMED", "Malformed inline image operator.")
                search_from = lexer.pos + id_match.end()
                ei_match = re.search(rb"[\s]EI(?=[\s]|$)", content[search_from:])
                if ei_match is None:
                    raise PDFExtractionError("PDF_MALFORMED", "Unterminated inline image.")
                lexer.pos = search_from + ei_match.end()
                operands = []
                continue
            if op == "BT":
                state.flush_block()
                state.in_text = True
                state.last_x = None
                state.last_y = None
            elif op == "ET":
                state.flush_block()
            elif op == "Tf":
                if len(operands) >= 2 and isinstance(operands[-2], str):
                    font_name = str(operands[-2])
                    current_font = self._font_for(resources, font_name)
                    if isinstance(operands[-1], (int, float)):
                        font_size = abs(float(operands[-1])) or 12.0
            elif op == "Tj":
                if operands and isinstance(operands[-1], bytes):
                    state.append(current_font.decode(operands[-1]))
            elif op == "TJ":
                if operands and isinstance(operands[-1], list):
                    for item in operands[-1]:
                        if isinstance(item, bytes):
                            state.append(current_font.decode(item))
                        elif isinstance(item, (int, float)) and item <= -150:
                            line_text = "".join(state.line)
                            if line_text and not line_text[-1].isspace():
                                state.append(" ")
            elif op in {"'", '"'}:
                state.flush_line()
                if operands and isinstance(operands[-1], bytes):
                    state.append(current_font.decode(operands[-1]))
            elif op in {"Td", "TD"}:
                if len(operands) >= 2 and all(isinstance(item, (int, float)) for item in operands[-2:]):
                    tx = float(operands[-2])
                    ty = float(operands[-1])
                    if ty != 0:
                        state.flush_line()
                    elif tx != 0 and state.line_has_text():
                        line_text = "".join(state.line)
                        if not line_text[-1].isspace():
                            state.append(" ")
            elif op == "Tm":
                if len(operands) >= 6 and all(isinstance(item, (int, float)) for item in operands[-6:]):
                    x = float(operands[-2])
                    y = float(operands[-1])
                    if state.in_text and state.last_y is not None:
                        if abs(y - state.last_y) > max(0.5, font_size * 0.05):
                            state.flush_line()
                    state.last_x = x
                    state.last_y = y
            elif op == "T*":
                state.flush_line()
            elif op == "Do":
                if operands and isinstance(operands[-1], str):
                    xobjects_raw = _resolve(resources.get("XObject"), self.objects)
                    xobjects = _dict_value(xobjects_raw)
                    if xobjects is not None:
                        candidate = _resolve(xobjects.get(str(operands[-1])), self.objects)
                        if isinstance(candidate, _Stream):
                            subtype = _name_value(_resolve(candidate.dictionary.get("Subtype"), self.objects))
                            if subtype == "Form":
                                form_resources = _dict_value(
                                    _resolve(candidate.dictionary.get("Resources"), self.objects)
                                )
                                form_content = _decode_stream(candidate, self.objects)
                                self._extract_content(
                                    form_content,
                                    form_resources if form_resources is not None else resources,
                                    state,
                                    depth=depth + 1,
                                    token_budget=token_budget,
                                )
            operands = []
        state.flush_block()

    def extract_page(self, page: _PageRecord) -> str:
        contents_raw = _resolve(page.dictionary.get("Contents"), self.objects)
        chunks: list[bytes] = []
        if isinstance(contents_raw, _Stream):
            chunks.append(_decode_stream(contents_raw, self.objects))
        elif isinstance(contents_raw, list):
            for item in contents_raw:
                resolved = _resolve(item, self.objects)
                if isinstance(resolved, _Stream):
                    chunks.append(_decode_stream(resolved, self.objects))
                elif resolved is not None:
                    raise PDFExtractionError("PDF_MALFORMED", "PDF page content reference is invalid.")
        elif contents_raw is not None:
            raise PDFExtractionError("PDF_MALFORMED", "PDF page content reference is invalid.")
        if not chunks:
            return ""
        content = b"\n".join(chunks)
        state = _TextState()
        self._extract_content(content, page.resources, state)
        return _clean_extracted_text(state.result())


def _clean_extracted_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    output: list[str] = []
    for char in text:
        code = ord(char)
        if char in {"\n", "\t"}:
            output.append(char)
        elif code < 0x20 or code == 0x7F:
            output.append(" ")
        else:
            output.append(char)
    return "".join(output)


def extract_pdf_pages(data: bytes) -> list[str]:
    """Extract deterministic page text strings from raw PDF bytes.

    Returns one string per PDF page in page-tree order (empty pages preserved).
    Raises ``PDFExtractionError`` with stable codes for malformed, truncated,
    encrypted, or unsupported PDFs.
    """

    if not isinstance(data, (bytes, bytearray)):
        raise PDFExtractionError("PDF_MALFORMED", "PDF input must be bytes.")
    raw = bytes(data)
    if not raw.strip():
        raise PDFExtractionError("PDF_MALFORMED", "PDF input is empty.")
    if len(raw) > MAX_DECODED_STREAM_BYTES:
        raise PDFExtractionError("PDF_UNSUPPORTED", "PDF input exceeds the configured byte limit.")
    header_region = raw[:1024]
    if b"%PDF-" not in header_region:
        raise PDFExtractionError("PDF_MALFORMED", "Missing PDF header.")
    if not raw.rstrip().endswith(b"%%EOF"):
        raise PDFExtractionError("PDF_MALFORMED", "PDF is truncated or has no %%EOF trailer.")
    objects = _parse_all_objects(raw)
    _resolve_stream_lengths(raw, objects)
    _parse_object_stream(raw, objects)
    if _has_encryption(raw, objects):
        raise PDFExtractionError("PDF_UNSUPPORTED", "Encrypted PDFs are not supported.")
    pages = _parse_pages(objects)
    extractor = _ContentExtractor(objects)
    page_texts: list[str] = []
    total_chars = 0
    for page in pages:
        text = extractor.extract_page(page)
        total_chars += len(text)
        if total_chars > MAX_TEXT_CHARS:
            raise PDFExtractionError("PDF_UNSUPPORTED", "Extracted PDF text exceeds the configured bound.")
        page_texts.append(text)
    if not any(page.strip() for page in page_texts):
        raise PDFExtractionError("PDF_EMPTY", "PDF contains no extractable text.")
    return page_texts


__all__ = [
    "MAX_DECODED_STREAM_BYTES",
    "PDF_EXTRACTOR_VERSION",
    "PDFExtractionError",
    "extract_pdf_pages",
]
