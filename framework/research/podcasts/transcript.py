"""Deterministic transcript normalization and locator generation (PRI3).

The normalizer accepts authorized local bytes only. It produces a deterministic
normalized document with paragraph and chunk anchors always, page anchors only
when form-feed page breaks are present in the source material, and timestamp
anchors only when timestamps are actually present. It never invents page
references or timestamps.
"""

from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
import re
from typing import Any, Mapping

from .fingerprints import canonical_json, canonical_sha256, sha256_bytes
from .pdf_transcript import PDF_EXTRACTOR_VERSION, PDFExtractionError, extract_pdf_pages
from .security import validate_url
from .validators import parse_timestamp, validate_locator

NORMALIZATION_VERSION = "transcript-normalizer/1.1"
PDF_CONTENT_TYPES = {"application/pdf", "application/x-pdf"}
DEFAULT_MAX_TRANSCRIPT_BYTES = 5_000_000
CHUNK_MAX_WORDS = 120
CHUNK_MAX_CHARS = 800

BRACKET_TIMESTAMP_RE = re.compile(r"^\[(\d{1,2}:\d{2}(?::\d{2})?)\]\s*(.*)$")
CUE_TIMESTAMP_RE = re.compile(
    r"^(\d{1,2}:\d{2}(?::\d{2})?)(?:[.,]\d+)?\s*-->\s*(\d{1,2}:\d{2}(?::\d{2})?)(?:[.,]\d+)?(?:\s+.*)?$"
)
WORD_SPAN_RE = re.compile(r"\S+")


class TranscriptError(Exception):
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


@dataclass(frozen=True)
class _Paragraph:
    text: str
    page_number: int | None
    start: str | None = None
    end: str | None = None


class _HTMLTextParser(HTMLParser):
    BLOCK_TAGS = {
        "p", "div", "br", "li", "tr", "section", "article", "header", "footer",
        "blockquote", "h1", "h2", "h3", "h4", "h5", "h6", "pre",
    }
    SKIP_TAGS = {"script", "style", "noscript", "template"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        if lower in self.SKIP_TAGS:
            self._skip_depth += 1
            return
        if lower in self.BLOCK_TAGS:
            self.parts.append("\n\n")

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower in self.SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if lower in self.BLOCK_TAGS:
            self.parts.append("\n\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self.parts.append(data)

    def text(self) -> str:
        return "".join(self.parts)


def _normalize_paragraph(text: str) -> str:
    return " ".join(text.split())


def _strip_html(data: bytes) -> str:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TranscriptError("TRANSCRIPT_MALFORMED", "HTML transcript is not valid UTF-8.", error=type(exc).__name__) from exc
    parser = _HTMLTextParser()
    parser.feed(text)
    parser.close()
    return parser.text()


def _validate_source_bytes(data: bytes) -> str:
    if not isinstance(data, (bytes, bytearray)):
        raise TranscriptError("TRANSCRIPT_MALFORMED", "Transcript input must be bytes.")
    if len(data) > DEFAULT_MAX_TRANSCRIPT_BYTES:
        raise TranscriptError(
            "FETCH_RESPONSE_TOO_LARGE",
            "Transcript exceeds the normalization byte limit.",
            byte_size=len(data),
            max_bytes=DEFAULT_MAX_TRANSCRIPT_BYTES,
        )
    if not data.strip():
        raise TranscriptError("TRANSCRIPT_EMPTY", "Transcript source is empty.")
    try:
        text = bytes(data).decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise TranscriptError("TRANSCRIPT_MALFORMED", "Transcript is not valid UTF-8.", error=type(exc).__name__) from exc
    if "\x00" in text:
        raise TranscriptError("TRANSCRIPT_MALFORMED", "Transcript contains a NUL byte.")
    for char in text:
        if ord(char) < 0x20 and char not in {"\n", "\r", "\t", "\f"}:
            raise TranscriptError("TRANSCRIPT_MALFORMED", "Transcript contains unsupported control characters.")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _normalize_source_text(data: bytes) -> str:
    return _validate_source_bytes(data)


def _parse_timed_lines(text: str, page_number: int | None) -> tuple[list[_Paragraph], list[dict[str, Any]]] | None:
    """Parse timed transcript lines if timestamp markers are present.

    Supported forms are ``[HH:MM:SS] text`` lines, WebVTT cue blocks, and SRT
    cue blocks with ``HH:MM:SS,mmm --> HH:MM:SS,mmm`` or
    ``HH:MM:SS.mmm --> HH:MM:SS.mmm`` cue lines. WebVTT headers, cue
    identifiers, numbered cue indexes, NOTE/STYLE/REGION blocks, and blank
    separators are not transcript text. Returns ``None`` when no timestamp
    markers exist so callers can use plain/paragraph mode.
    """

    lines = text.split("\n")
    stripped_lines = [line.strip() for line in lines]
    marker_kinds: list[str | None] = []
    for line in stripped_lines:
        if BRACKET_TIMESTAMP_RE.match(line):
            marker_kinds.append("bracket")
        elif CUE_TIMESTAMP_RE.match(line):
            marker_kinds.append("cue")
        else:
            marker_kinds.append(None)
    if not any(marker_kinds):
        return None
    cue_blocks = "cue" in marker_kinds
    cue_identifier_indexes: set[int] = set()
    if cue_blocks:
        for index, stripped in enumerate(stripped_lines):
            if marker_kinds[index] or not stripped:
                continue
            next_index = index + 1
            if next_index < len(stripped_lines) and marker_kinds[next_index] == "cue":
                previous_blank = index == 0 or not stripped_lines[index - 1]
                if previous_blank:
                    cue_identifier_indexes.add(index)
    paragraphs: list[_Paragraph] = []
    segments: list[dict[str, Any]] = []
    current_start: str | None = None
    current_end: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer
        joined = _normalize_paragraph(" ".join(buffer))
        buffer = []
        if not joined:
            return
        paragraph_index = len(paragraphs) + 1
        paragraphs.append(_Paragraph(text=joined, page_number=page_number, start=current_start, end=current_end))
        segments.append({
            "segment_index": len(segments),
            "paragraph_start": paragraph_index,
            "paragraph_end": paragraph_index,
            "start": current_start,
            "end": current_end,
        })

    seen_marker = False
    skipping_block = False
    for index, stripped in enumerate(stripped_lines):
        kind = marker_kinds[index]
        if skipping_block:
            if not stripped:
                skipping_block = False
            continue
        if kind == "bracket":
            flush()
            seen_marker = True
            bracket = BRACKET_TIMESTAMP_RE.match(stripped)
            assert bracket is not None
            current_start = bracket.group(1)
            current_end = None
            remainder = bracket.group(2).strip()
            if remainder:
                buffer.append(remainder)
        elif kind == "cue":
            flush()
            seen_marker = True
            cue = CUE_TIMESTAMP_RE.match(stripped)
            assert cue is not None
            current_start = cue.group(1)
            current_end = cue.group(2)
        elif not seen_marker and cue_blocks:
            # Everything before the first cue marker is a header, note block,
            # or cue identifier, never transcript text.
            if stripped.upper().startswith(("NOTE", "STYLE", "REGION")):
                skipping_block = True
            continue
        elif not seen_marker:
            if not stripped or stripped.upper().startswith("WEBVTT") or stripped.isdigit():
                continue
            buffer.append(stripped)
        elif index in cue_identifier_indexes:
            continue
        elif stripped == "" and not buffer:
            continue
        elif stripped == "":
            flush()
            current_start = None
            current_end = None
        elif cue_blocks and not buffer and current_start is None and stripped.upper().startswith(("NOTE", "STYLE", "REGION")):
            skipping_block = True
        else:
            buffer.append(stripped)
    flush()
    if not segments:
        return None
    # Fill a missing end with the next segment's start only when it is ordered.
    for index in range(len(segments) - 1):
        if segments[index].get("end") is None and segments[index + 1].get("start"):
            segments[index]["end"] = segments[index + 1]["start"]
    for segment in segments:
        start_seconds = parse_timestamp(segment["start"])
        end_seconds = parse_timestamp(segment["end"]) if segment.get("end") else None
        if start_seconds is None:
            raise TranscriptError("TRANSCRIPT_MALFORMED", "Transcript contains an invalid timestamp.", value=segment.get("start"))
        if end_seconds is not None and end_seconds < start_seconds:
            raise TranscriptError("TRANSCRIPT_MALFORMED", "Transcript timestamp end precedes start.", segment=segment)
    return paragraphs, segments


def _split_plain_paragraphs(text: str) -> list[str]:
    blocks = re.split(r"\n\s*\n", text.strip())
    result: list[str] = []
    for block in blocks:
        normalized = _normalize_paragraph(block)
        if normalized:
            result.append(normalized)
    if not result:
        single = _normalize_paragraph(text)
        if single:
            result.append(single)
    return result


def _build_document(
    *,
    source_id: str,
    episode_id: str,
    source_origin_url: str,
    transcript_sha256: str,
    content_type: str,
    parser_version: str,
    paragraphs_by_page: list[tuple[int | None, list[_Paragraph]]],
    segments: list[dict[str, Any]],
    has_pages: bool,
    extra_quality_flags: tuple[str, ...] = (),
) -> dict[str, Any]:
    normalized_parts: list[str] = []
    paragraph_records: list[dict[str, Any]] = []
    page_count = len(paragraphs_by_page) if has_pages else None
    cursor = 0
    global_paragraph_index = 0
    for page_offset, (page_number, page_paragraphs) in enumerate(paragraphs_by_page):
        if has_pages and page_offset > 0:
            separator = "\n\f\n"
            normalized_parts.append(separator)
            cursor += len(separator)
        for paragraph_offset, paragraph in enumerate(page_paragraphs):
            if paragraph_offset > 0:
                separator = "\n\n"
                normalized_parts.append(separator)
                cursor += len(separator)
            global_paragraph_index += 1
            start = cursor
            normalized_parts.append(paragraph.text)
            cursor += len(paragraph.text)
            record: dict[str, Any] = {
                "paragraph_index": global_paragraph_index,
                "text": paragraph.text,
                "char_start": start,
                "char_end": cursor,
            }
            if page_number is not None:
                record["page_number"] = page_number
            if paragraph.start is not None:
                record["start"] = paragraph.start
            if paragraph.end is not None:
                record["end"] = paragraph.end
            paragraph_records.append(record)
    normalized_text = "".join(normalized_parts)
    if not normalized_text.strip():
        raise TranscriptError("TRANSCRIPT_EMPTY", "Transcript has no readable text after normalization.")
    tokens = [(match.group(0), match.start(), match.end()) for match in WORD_SPAN_RE.finditer(normalized_text)]
    if not tokens:
        raise TranscriptError("TRANSCRIPT_EMPTY", "Transcript has no readable tokens after normalization.")
    chunks: list[dict[str, Any]] = []
    current: list[tuple[str, int, int]] = []

    def flush_chunk() -> None:
        nonlocal current
        if not current:
            return
        char_start = current[0][1]
        char_end = current[-1][2]
        overlapping = [
            paragraph
            for paragraph in paragraph_records
            if int(paragraph["char_end"]) >= char_start and int(paragraph["char_start"]) <= char_end
        ]
        paragraph_start = int(overlapping[0]["paragraph_index"]) if overlapping else 1
        paragraph_end = int(overlapping[-1]["paragraph_index"]) if overlapping else paragraph_start
        page_numbers = {
            paragraph.get("page_number")
            for paragraph in overlapping
            if paragraph.get("page_number") is not None
        }
        chunk_record: dict[str, Any] = {
            "chunk_index": len(chunks),
            "char_start": char_start,
            "char_end": char_end,
            "paragraph_start": paragraph_start,
            "paragraph_end": paragraph_end,
            "word_count": len(current),
        }
        if len(page_numbers) == 1:
            chunk_record["page_number"] = next(iter(page_numbers))
        chunks.append(chunk_record)
        current = []

    for token, start, end in tokens:
        prospective_start = current[0][1] if current else start
        if current and (
            len(current) >= CHUNK_MAX_WORDS
            or (end - prospective_start) > CHUNK_MAX_CHARS
        ):
            flush_chunk()
        current.append((token, start, end))
    flush_chunk()

    locator_types = ["chunk", "paragraph"]
    if has_pages and page_count:
        locator_types.insert(0, "page")
    if segments:
        locator_types.insert(1 if has_pages else 0, "timestamp")

    locators: list[dict[str, Any]] = []
    locator_counter = 0

    def add_locator(payload: dict[str, Any]) -> None:
        nonlocal locator_counter
        locator = {
            "locator_id": f"{episode_id}:loc:{locator_counter}",
            "official_source_url": source_origin_url,
            "transcript_sha256": transcript_sha256,
            **payload,
        }
        locator_counter += 1
        locators.append(locator)

    if has_pages and page_count:
        for page_number in range(1, page_count + 1):
            add_locator({
                "type": "page",
                "start_page": page_number,
                "basis_note": "Page index from source page boundaries in the authorized source.",
            })
    for segment in segments:
        payload: dict[str, Any] = {"type": "timestamp", "start": segment["start"]}
        if segment.get("end") and segment["end"] != segment["start"]:
            payload["end"] = segment["end"]
        payload["basis_note"] = "Timestamp marker observed in the authorized source material."
        add_locator(payload)
    for paragraph in paragraph_records:
        add_locator({
            "type": "paragraph",
            "paragraph_start": paragraph["paragraph_index"],
            "basis_note": "Stable normalized paragraph index.",
        })
    for chunk in chunks:
        add_locator({
            "type": "chunk",
            "chunk_index": chunk["chunk_index"],
            "char_start": chunk["char_start"],
            "char_end": chunk["char_end"],
            "basis_note": "Stable character-bounded normalized chunk.",
        })

    normalized_text_sha256 = sha256_bytes(normalized_text.encode("utf-8"))
    normalized_segments = []
    for index, segment in enumerate(segments):
        updated_segment = dict(segment)
        updated_segment["segment_index"] = index
        normalized_segments.append(updated_segment)
    quality_flags: list[str] = []
    if has_pages:
        quality_flags.append("page_breaks_present")
    if segments:
        quality_flags.append("timestamps_present")
    for extra_flag in extra_quality_flags:
        if extra_flag not in quality_flags:
            quality_flags.append(extra_flag)
    document: dict[str, Any] = {
        "schema_version": "1.0",
        "normalization_version": parser_version,
        "source_id": source_id,
        "episode_id": episode_id,
        "source_origin_url": source_origin_url,
        "content_type": content_type,
        "transcript_sha256": transcript_sha256,
        "normalized_text": normalized_text,
        "normalized_text_sha256": normalized_text_sha256,
        "normalized_character_count": len(normalized_text),
        "page_count": page_count,
        "locator_types": locator_types,
        "paragraphs": paragraph_records,
        "chunks": chunks,
        "segments": normalized_segments,
        "locators": locators,
        "quality_flags": quality_flags,
    }
    document["normalized_document_sha256"] = canonical_sha256(document)
    return document


def normalize_transcript(
    data: bytes,
    *,
    source_id: str,
    episode_id: str,
    source_origin_url: str,
    content_type: str = "text/plain",
    parser_version: str = NORMALIZATION_VERSION,
    episode: Mapping[str, Any] | None = None,
    source: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Normalize authorized transcript bytes deterministically.

    Returns a normalized document. When ``source`` and ``episode`` are given,
    every generated locator is validated against the PRI2 locator rules and
    the episode duration/page facts. Invalid timestamps or page references are
    rejected rather than adjusted.
    """

    if not isinstance(source_origin_url, str) or not source_origin_url:
        raise TranscriptError("TRANSCRIPT_MALFORMED", "A source origin URL is required.")
    if source is not None:
        validate_url(source_origin_url, list(source.get("official_hosts") or []))
    normalized_content_type = str(content_type or "text/plain").split(";", 1)[0].strip().lower()
    pdf_pages: list[str] | None = None
    if normalized_content_type in PDF_CONTENT_TYPES:
        if not isinstance(data, (bytes, bytearray)):
            raise TranscriptError("TRANSCRIPT_MALFORMED", "Transcript input must be bytes.")
        if len(data) > DEFAULT_MAX_TRANSCRIPT_BYTES:
            raise TranscriptError(
                "FETCH_RESPONSE_TOO_LARGE",
                "Transcript exceeds the normalization byte limit.",
                byte_size=len(data),
                max_bytes=DEFAULT_MAX_TRANSCRIPT_BYTES,
            )
        try:
            pdf_pages = extract_pdf_pages(bytes(data))
        except PDFExtractionError as exc:
            error_code = {
                "PDF_MALFORMED": "TRANSCRIPT_MALFORMED",
                "PDF_UNSUPPORTED": "TRANSCRIPT_UNSUPPORTED",
                "PDF_EMPTY": "TRANSCRIPT_EMPTY",
            }.get(exc.code, "TRANSCRIPT_MALFORMED")
            raise TranscriptError(
                error_code,
                exc.message,
                pdf_code=exc.code,
                extractor_version=PDF_EXTRACTOR_VERSION,
                **exc.details,
            ) from exc
        if normalized_content_type == "application/x-pdf":
            normalized_content_type = "application/pdf"
        text = ""
    elif normalized_content_type in {"text/html", "application/xhtml+xml"}:
        text = _strip_html(data)
    elif normalized_content_type in {"text/plain", "text/vtt", "application/x-subrip"}:
        text = _normalize_source_text(data)
    else:
        raise TranscriptError(
            "TRANSCRIPT_UNSUPPORTED",
            "Transcript content type is not supported by the normalizer.",
            content_type=normalized_content_type,
        )
    if pdf_pages is None and normalized_content_type in {"text/html", "application/xhtml+xml"}:
        # Validate byte-level size/UTF-8/control rules before using stripped HTML text.
        _validate_source_bytes(bytes(data))
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if not text.strip():
            raise TranscriptError("TRANSCRIPT_EMPTY", "HTML transcript has no readable text.")
    elif pdf_pages is None:
        text = _normalize_source_text(text.encode("utf-8"))
    if pdf_pages is None:
        text = text.strip("\n")
    raw_transcript_sha256 = sha256_bytes(bytes(data))

    has_pages = pdf_pages is not None
    if pdf_pages is not None:
        page_texts = [(index + 1, page) for index, page in enumerate(pdf_pages)]
    else:
        has_form_feed = "\f" in text
        has_pages = has_form_feed
        if has_form_feed:
            raw_pages = text.split("\f")
            if raw_pages and raw_pages[-1].strip() == "":
                raw_pages = raw_pages[:-1]
            if not raw_pages:
                raise TranscriptError("TRANSCRIPT_MALFORMED", "Transcript has no pages after page splitting.")
            page_texts = [(index + 1, page) for index, page in enumerate(raw_pages)]
        else:
            page_texts = [(None, text)]

    paragraphs_by_page: list[tuple[int | None, list[_Paragraph]]] = []
    all_segments: list[dict[str, Any]] = []
    for page_number, page_text in page_texts:
        if not page_text.strip():
            # Preserve real blank pages when the source has page boundaries.
            if has_pages:
                paragraphs_by_page.append((page_number, []))
            continue
        timed = _parse_timed_lines(page_text, page_number)
        if timed is not None:
            page_paragraphs, page_segments = timed
            paragraphs_by_page.append((page_number, page_paragraphs))
            all_segments.extend(page_segments)
        else:
            plain = _split_plain_paragraphs(page_text)
            page_paragraphs = [_Paragraph(text=item, page_number=page_number) for item in plain]
            paragraphs_by_page.append((page_number, page_paragraphs))

    if not any(paragraphs for _page, paragraphs in paragraphs_by_page):
        raise TranscriptError("TRANSCRIPT_EMPTY", "Transcript has no readable paragraphs.")

    document = _build_document(
        source_id=source_id,
        episode_id=episode_id,
        source_origin_url=source_origin_url,
        transcript_sha256=raw_transcript_sha256,
        content_type=normalized_content_type,
        parser_version=parser_version,
        paragraphs_by_page=paragraphs_by_page,
        segments=all_segments,
        has_pages=has_pages,
        extra_quality_flags=("pdf_text_extracted",) if pdf_pages is not None else (),
    )

    if source is not None and episode is not None:
        locator_errors: list[dict[str, Any]] = []
        for locator in document["locators"]:
            locator_errors.extend(
                validate_locator(
                    locator,
                    source=source,
                    episode=episode,
                    quotation_granted=False,
                    max_quotation_words=0,
                    page_count=document["page_count"],
                )
            )
        if locator_errors:
            raise TranscriptError(
                "TRANSCRIPT_MALFORMED",
                "Normalized transcript produced invalid locators.",
                errors=locator_errors,
            )
    return document


def normalized_document_bytes(document: Mapping[str, Any]) -> bytes:
    return (canonical_json(document) + "\n").encode("utf-8")


__all__ = [
    "CHUNK_MAX_CHARS",
    "CHUNK_MAX_WORDS",
    "DEFAULT_MAX_TRANSCRIPT_BYTES",
    "NORMALIZATION_VERSION",
    "PDF_CONTENT_TYPES",
    "PDF_EXTRACTOR_VERSION",
    "TranscriptError",
    "normalize_transcript",
    "normalized_document_bytes",
]
