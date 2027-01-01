"""Deterministic structural validators for podcast research contracts.

These validators check structure, identifiers, enums, cross-field consistency,
locators, rights decisions, review/publication gates, and proposal scope.
They do not prove that an observation is accurate or grounded in a transcript.
Source grounding is a later stage and is reported separately by the
``source_grounding_status`` field. Filling all fields with valid JSON never
sets ``review_status: reviewed`` or ``source_grounding_status: confirmed``.
"""

from __future__ import annotations

from datetime import date, datetime
import json
from pathlib import Path
import re
from typing import Any, Iterable, Mapping
from urllib.parse import urlparse

from framework.canonical_library.scripture import (
    build_book_alias_lookup,
    format_scripture_reference,
    parse_scripture_reference,
)
from bhf_web.services.research_subjects import SUBJECT_LABELS

from . import errors as E
from .errors import make_error
from .fingerprints import (
    episode_catalogue_fingerprint,
    episode_fingerprint,
    podcast_metadata_fingerprint,
    proposal_fingerprint,
    prompt_fingerprint,
)
from .identifiers import (
    HEX8_RE,
    is_hex64,
    is_valid_episode_id,
    is_valid_legacy_observation_id,
    is_valid_locator_id,
    is_valid_new_observation_id,
    is_valid_person_id,
    is_valid_proposal_id,
    is_valid_series_id,
    is_valid_source_id,
)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = "1.0"

SOURCE_ACCESSIBILITY_STATES = {"unchecked", "accessible", "failed", "restricted"}
METADATA_VERIFICATION_STATES = {"unverified", "partially_verified", "verified"}
TRANSCRIPT_AVAILABILITY_STATES = {"not_linked", "linked_unchecked", "accessible", "failed", "restricted"}
RIGHTS_STATUSES = {"unknown", "not_requested", "requested", "granted", "denied", "not_applicable"}
RIGHTS_DIMENSIONS = ("acquisition", "processing", "quotation", "publication")
LOCATOR_TYPES = {"page", "timestamp", "chunk", "paragraph"}
SPEAKER_ROLES = {"host", "guest", "teacher", "narrator", "unknown"}
ATTRIBUTION_STATUSES = {"registry_match", "transcript_confirmed", "unconfirmed"}
GROUNDING_STATUSES = {
    "unverified", "confirmed", "clarification_required", "insufficient", "not_found", "not_applicable",
}
DUPLICATE_STATUSES = {"unique", "duplicate", "overlap_review", "withheld"}
OBSERVATION_REVIEW_STATUSES = {"draft", "in_review", "reviewed", "rejected"}
EDITORIAL_DISPOSITIONS = {"pending", "clarification_requested", "approved", "changes_requested", "rejected"}
PUBLICATION_ELIGIBILITIES = {"ineligible", "pending_review", "eligible", "withheld"}
OBSERVATION_PUBLICATION_STATUSES = {
    "draft", "withheld", "eligible", "public_beta", "community_beta", "community_review",
}
PUBLIC_PUBLICATION_STATUSES = {"eligible", "public_beta", "community_beta", "community_review"}
EVIDENCE_CLASSIFICATIONS = {
    "secondary_source_interpretation", "secondary_source_report_of_evidence",
    "textual_observation", "historical_context", "literary_observation",
    "language_observation", "theological_interpretation", "other",
}
ORIGINAL_LANGUAGES = {"hebrew", "aramaic", "greek", "other"}
VERIFICATION_STATUSES = {"verified", "partially_verified", "unverified", "not_checked"}
ALLOWED_CHANNELS = {"draft_only", "eligible", "public_beta", "community_beta", "community_review"}
RELATIONSHIP_TYPES_EXPLICIT = {"primary_passage", "explicit_cross_reference", "supporting_scripture"}
RELATIONSHIP_TYPES_INFERRED = {
    "literary_theological_connection", "comparative_context", "interpretive_association",
}
RELATIONSHIP_TYPES = RELATIONSHIP_TYPES_EXPLICIT | RELATIONSHIP_TYPES_INFERRED
RELATIONSHIP_BASES = {"explicit", "inferred"}
RELATIONSHIP_ROLES = {"primary", "related"}

PUBLIC_FORBIDDEN_KEYS = {
    "transcript_text", "transcript_body", "raw_transcript", "normalized_transcript",
    "audio", "audio_path", "media_path", "local_path", "proposal_file", "queue",
    "queue_state", "rights_evidence_body", "private_notes", "reviewer_notes",
    "transcript_sha256", "transcript_words",
}

BOOK_ALIAS_LOOKUP = build_book_alias_lookup([])


# ---------------------------------------------------------------------------
# Small deterministic helpers


def _err(errors: list[dict[str, Any]], code: str, path: str, message: str, **details: Any) -> None:
    errors.append(make_error(code, path, message, **details))


def _join(path: str, suffix: str) -> str:
    return f"{path}.{suffix}" if path else suffix


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _valid_iso_date(value: Any) -> bool:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _valid_iso_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    candidate = value.strip()
    try:
        parsed = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def _is_https_url(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    parsed = urlparse(value.strip())
    return parsed.scheme == "https" and bool(parsed.hostname)


def _url_host(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return urlparse(value.strip()).hostname


def _check_url(
    errors: list[dict[str, Any]],
    value: Any,
    *,
    path: str,
    allowed_hosts: Iterable[str] | None = None,
    allow_null: bool = False,
    require_https: bool = True,
) -> None:
    if value is None and allow_null:
        return
    if not isinstance(value, str) or not value.strip():
        _err(errors, E.FIELD_TYPE_INVALID, path, "Expected a URL string.")
        return
    parsed = urlparse(value.strip())
    if require_https and parsed.scheme != "https":
        _err(errors, E.URL_NOT_HTTPS, path, "URL must use https.")
    if not parsed.hostname:
        _err(errors, E.FIELD_TYPE_INVALID, path, "URL must have a hostname.")
        return
    if allowed_hosts is not None:
        hosts = {str(host).lower() for host in allowed_hosts if isinstance(host, str)}
        if parsed.hostname.lower() not in hosts:
            _err(
                errors,
                E.URL_HOST_NOT_ALLOWED,
                path,
                "URL host is not in the source official_hosts allowlist.",
                host=parsed.hostname.lower(),
            )


def _source_people(source: Mapping[str, Any] | None) -> dict[str, dict[str, Any]]:
    people: dict[str, dict[str, Any]] = {}
    if not isinstance(source, Mapping):
        return people
    podcast = source.get("podcast") if isinstance(source.get("podcast"), Mapping) else {}
    for key in ("hosts", "guests"):
        for person in podcast.get(key) or []:
            if isinstance(person, Mapping) and isinstance(person.get("person_id"), str):
                people[person["person_id"]] = dict(person)
    return people


def _episode_person_ids(episode: Mapping[str, Any] | None) -> set[str]:
    person_ids: set[str] = set()
    if not isinstance(episode, Mapping):
        return person_ids
    for speaker in episode.get("speakers") or []:
        if isinstance(speaker, Mapping) and isinstance(speaker.get("person_id"), str):
            person_ids.add(speaker["person_id"])
    return person_ids


def _series_ids(source: Mapping[str, Any] | None) -> set[str]:
    if not isinstance(source, Mapping):
        return set()
    podcast = source.get("podcast") if isinstance(source.get("podcast"), Mapping) else {}
    return {
        str(series.get("series_id"))
        for series in podcast.get("series") or []
        if isinstance(series, Mapping) and series.get("series_id")
    }


def _official_hosts(source: Mapping[str, Any] | None) -> set[str]:
    if not isinstance(source, Mapping):
        return set()
    return {
        str(host).lower()
        for host in source.get("official_hosts") or []
        if isinstance(host, str)
    }


def _source_allowed_channels(source: Mapping[str, Any] | None) -> set[str]:
    if not isinstance(source, Mapping):
        return set()
    publication = source.get("publication") if isinstance(source.get("publication"), Mapping) else {}
    return {
        str(channel)
        for channel in publication.get("allowed_channels") or []
        if isinstance(channel, str)
    }


def _source_quotation_decision(source: Mapping[str, Any] | None) -> str | None:
    if not isinstance(source, Mapping):
        return None
    rights = source.get("rights") if isinstance(source.get("rights"), Mapping) else {}
    quotation = rights.get("quotation") if isinstance(rights.get("quotation"), Mapping) else {}
    return quotation.get("status") if isinstance(quotation.get("status"), str) else None


def _source_publication_decision(source: Mapping[str, Any] | None) -> str | None:
    if not isinstance(source, Mapping):
        return None
    rights = source.get("rights") if isinstance(source.get("rights"), Mapping) else {}
    publication = rights.get("publication") if isinstance(rights.get("publication"), Mapping) else {}
    return publication.get("status") if isinstance(publication.get("status"), str) else None


def _safely_resolve_catalogue_path(base_dir: Path | str, relative: Any) -> Path | None:
    if not isinstance(relative, str) or not relative.strip():
        return None
    candidate = Path(relative)
    if candidate.is_absolute():
        return None
    root = Path(base_dir).resolve()
    resolved = (root / candidate).resolve()
    if resolved != root and root not in resolved.parents:
        return None
    return resolved


def _is_legacy_archive_source(source: Mapping[str, Any]) -> bool:
    adapter = source.get("adapter") if isinstance(source.get("adapter"), Mapping) else {}
    return adapter.get("id") == "naked-bible-compatibility"


# ---------------------------------------------------------------------------
# Dates, rights, locators, episodes, sources, registry


def _validate_rights_decision(
    decision: Any,
    *,
    path: str,
    errors: list[dict[str, Any]],
) -> None:
    if not isinstance(decision, Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, path, "Rights decision must be an object.")
        return
    status = decision.get("status")
    if status not in RIGHTS_STATUSES:
        _err(
            errors,
            E.RIGHTS_STATUS_INVALID,
            _join(path, "status"),
            "Rights status is not an allowed enum value.",
            value=status,
        )
    if not _nonempty_str(decision.get("scope")):
        _err(errors, E.RIGHTS_SCOPE_REQUIRED, _join(path, "scope"), "Rights scope text is required.")
    notes = decision.get("notes")
    if notes is not None and not isinstance(notes, str):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "notes"), "Rights notes must be a string.")
    evidence_ref = decision.get("evidence_ref")
    decided_at = decision.get("decided_at")
    if evidence_ref is not None and not isinstance(evidence_ref, str):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "evidence_ref"), "evidence_ref must be a string or null.")
    if decided_at is not None and not _valid_iso_date(decided_at):
        _err(errors, E.DATE_INVALID, _join(path, "decided_at"), "decided_at must be a real ISO date or null.")
    if decision.get("decided_by") is not None and not isinstance(decision.get("decided_by"), str):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "decided_by"), "decided_by must be a string or null.")
    if status in {"granted", "denied", "not_applicable"}:
        if not _nonempty_str(evidence_ref):
            _err(
                errors,
                E.RIGHTS_EVIDENCE_REQUIRED,
                _join(path, "evidence_ref"),
                f"Rights status '{status}' requires an evidence reference.",
            )
        if not _valid_iso_date(decided_at):
            _err(
                errors,
                E.RIGHTS_DATE_REQUIRED,
                _join(path, "decided_at"),
                f"Rights status '{status}' requires a decision date.",
            )
    if status == "not_applicable" and not _nonempty_str(notes) and not _nonempty_str(evidence_ref):
        _err(
            errors,
            E.RIGHTS_REASON_REQUIRED,
            _join(path, "notes"),
            "Rights status 'not_applicable' requires a recorded reason.",
        )


def _validate_rights_snapshot(
    rights: Any,
    *,
    path: str,
    errors: list[dict[str, Any]],
) -> None:
    if not isinstance(rights, Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, path, "Rights snapshot must be an object.")
        return
    for dimension in RIGHTS_DIMENSIONS:
        value = rights.get(dimension)
        if not isinstance(value, str):
            _err(
                errors,
                E.FIELD_MISSING if value is None else E.RIGHTS_STATUS_INVALID,
                _join(path, dimension),
                f"Rights snapshot requires '{dimension}' status.",
            )
        elif value not in RIGHTS_STATUSES:
            _err(
                errors,
                E.RIGHTS_STATUS_INVALID,
                _join(path, dimension),
                "Rights snapshot status is not an allowed enum value.",
                value=value,
            )


def parse_timestamp(value: Any) -> int | None:
    """Parse HH:MM:SS or MM:SS into non-negative seconds."""

    if not isinstance(value, str) or not value or value != value.strip():
        return None
    parts = value.split(":")
    if len(parts) not in {2, 3}:
        return None
    if any(not part.isdigit() for part in parts):
        return None
    numbers = [int(part) for part in parts]
    if len(numbers) == 2:
        minutes, seconds = numbers
        if seconds >= 60:
            return None
        return minutes * 60 + seconds
    hours, minutes, seconds = numbers
    if minutes >= 60 or seconds >= 60:
        return None
    return hours * 3600 + minutes * 60 + seconds


def _validate_locator(
    locator: Any,
    *,
    path: str,
    errors: list[dict[str, Any]],
    source: Mapping[str, Any] | None = None,
    episode: Mapping[str, Any] | None = None,
    public: bool = False,
    quotation_granted: bool = False,
    max_quotation_words: int = 0,
    page_count: int | None = None,
    compatibility: bool = False,
) -> None:
    if not isinstance(locator, Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, path, "Locator must be an object.")
        return
    locator_type = locator.get("type")
    if locator_type not in LOCATOR_TYPES:
        _err(errors, E.LOCATOR_TYPE_INVALID, _join(path, "type"), "Unknown locator type.", value=locator_type)
        return
    if not public and episode is not None:
        transcript = episode.get("transcript") if isinstance(episode.get("transcript"), Mapping) else {}
        episode_types = transcript.get("locator_types")
        if isinstance(episode_types, list) and locator_type not in episode_types:
            _err(
                errors,
                E.LOCATOR_TYPE_INVALID,
                _join(path, "type"),
                "Locator type is not allowed by the episode transcript record.",
                value=locator_type,
            )
    if source is not None and not public:
        transcript_policy = source.get("transcript") if isinstance(source.get("transcript"), Mapping) else {}
        source_types = transcript_policy.get("locator_types")
        if isinstance(source_types, list) and locator_type not in source_types:
            _err(
                errors,
                E.LOCATOR_TYPE_INVALID,
                _join(path, "type"),
                "Locator type is not allowed by the source transcript policy.",
                value=locator_type,
            )

    locator_id = locator.get("locator_id")
    episode_id = episode.get("episode_id") if isinstance(episode, Mapping) else None
    if locator_id is not None:
        if not isinstance(locator_id, str) or (episode_id and not is_valid_locator_id(locator_id, str(episode_id))):
            _err(errors, E.ID_FORMAT_INVALID, _join(path, "locator_id"), "Invalid locator_id.")

    if not public:
        official_url = locator.get("official_source_url")
        if official_url is None and compatibility:
            pass
        else:
            _check_url(
                errors,
                official_url,
                path=_join(path, "official_source_url"),
                allowed_hosts=_official_hosts(source) or None,
            )
        transcript_hash = locator.get("transcript_sha256")
        if transcript_hash is None and compatibility:
            pass
        elif not is_hex64(transcript_hash):
            _err(
                errors,
                E.FINGERPRINT_INVALID,
                _join(path, "transcript_sha256"),
                "Locator requires a 64-character lowercase hex transcript_sha256.",
            )
    elif locator.get("official_source_url") is not None:
        _check_url(
            errors,
            locator.get("official_source_url"),
            path=_join(path, "official_source_url"),
            allowed_hosts=_official_hosts(source) or None,
        )

    excerpt = locator.get("excerpt")
    if excerpt is not None:
        if not isinstance(excerpt, str):
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "excerpt"), "excerpt must be a string.")
        else:
            if not quotation_granted:
                _err(
                    errors,
                    E.LOCATOR_EXCERPT_NOT_ALLOWED,
                    _join(path, "excerpt"),
                    "A locator excerpt requires a granted quotation rights decision.",
                )
            word_count = len(re.findall(r"[A-Za-z0-9']+", excerpt))
            if max_quotation_words is not None and word_count > max_quotation_words:
                _err(
                    errors,
                    E.LOCATOR_QUOTATION_LIMIT_EXCEEDED,
                    _join(path, "excerpt"),
                    "Locator excerpt exceeds the recorded quotation word limit.",
                    word_count=word_count,
                    max_quotation_words=max_quotation_words,
                )

    duration = episode.get("duration_seconds") if isinstance(episode, Mapping) else None
    if locator_type == "page":
        start_page = locator.get("start_page")
        end_page = locator.get("end_page")
        if not _is_int(start_page) or start_page < 1:
            _err(errors, E.LOCATOR_PAGE_INVALID, _join(path, "start_page"), "start_page must be a positive integer.")
            return
        if end_page is not None:
            if not _is_int(end_page) or end_page < 1:
                _err(errors, E.LOCATOR_PAGE_INVALID, _join(path, "end_page"), "end_page must be a positive integer.")
            elif end_page < start_page:
                _err(errors, E.LOCATOR_END_BEFORE_START, _join(path, "end_page"), "end_page must be >= start_page.")
        if isinstance(page_count, int) and page_count > 0:
            effective_end = end_page if _is_int(end_page) else start_page
            if start_page > page_count or effective_end > page_count:
                _err(
                    errors,
                    E.LOCATOR_PAGE_OUT_OF_RANGE,
                    path,
                    "Page locator exceeds the known normalized page count.",
                    page_count=page_count,
                )
    elif locator_type == "timestamp":
        start = locator.get("start")
        start_seconds = parse_timestamp(start)
        if start_seconds is None:
            _err(
                errors,
                E.LOCATOR_TIMESTAMP_INVALID,
                _join(path, "start"),
                "Timestamp start must use HH:MM:SS or MM:SS.",
            )
            return
        if _is_int(duration) and start_seconds > duration:
            _err(
                errors,
                E.LOCATOR_TIME_OUT_OF_RANGE,
                _join(path, "start"),
                "Timestamp start is beyond the known episode duration.",
                start_seconds=start_seconds,
                duration_seconds=duration,
            )
        end = locator.get("end")
        if end is not None:
            end_seconds = parse_timestamp(end)
            if end_seconds is None:
                _err(
                    errors,
                    E.LOCATOR_TIMESTAMP_INVALID,
                    _join(path, "end"),
                    "Timestamp end must use HH:MM:SS or MM:SS.",
                )
            elif end_seconds < start_seconds:
                _err(errors, E.LOCATOR_END_BEFORE_START, _join(path, "end"), "Timestamp end must be >= start.")
            elif _is_int(duration) and end_seconds > duration:
                _err(
                    errors,
                    E.LOCATOR_TIME_OUT_OF_RANGE,
                    _join(path, "end"),
                    "Timestamp end is beyond the known episode duration.",
                    end_seconds=end_seconds,
                    duration_seconds=duration,
                )
    elif locator_type == "chunk":
        chunk_index = locator.get("chunk_index")
        if not _is_int(chunk_index) or chunk_index < 0:
            _err(errors, E.LOCATOR_CHUNK_INVALID, _join(path, "chunk_index"), "chunk_index must be a non-negative integer.")
        char_start = locator.get("char_start")
        char_end = locator.get("char_end")
        if char_start is not None and (not _is_int(char_start) or char_start < 0):
            _err(errors, E.LOCATOR_CHUNK_INVALID, _join(path, "char_start"), "char_start must be a non-negative integer.")
        if char_end is not None and (not _is_int(char_end) or char_end < 0):
            _err(errors, E.LOCATOR_CHUNK_INVALID, _join(path, "char_end"), "char_end must be a non-negative integer.")
        if char_end is not None and char_start is None:
            _err(errors, E.LOCATOR_CHUNK_INVALID, _join(path, "char_start"), "char_start is required when char_end is present.")
        if _is_int(char_start) and _is_int(char_end) and char_end < char_start:
            _err(errors, E.LOCATOR_END_BEFORE_START, _join(path, "char_end"), "char_end must be >= char_start.")
    elif locator_type == "paragraph":
        paragraph_start = locator.get("paragraph_start")
        paragraph_end = locator.get("paragraph_end")
        if not _is_int(paragraph_start) or paragraph_start < 1:
            _err(
                errors,
                E.LOCATOR_PARAGRAPH_INVALID,
                _join(path, "paragraph_start"),
                "paragraph_start must be a positive integer.",
            )
        if paragraph_end is not None:
            if not _is_int(paragraph_end) or paragraph_end < 1:
                _err(
                    errors,
                    E.LOCATOR_PARAGRAPH_INVALID,
                    _join(path, "paragraph_end"),
                    "paragraph_end must be a positive integer.",
                )
            elif _is_int(paragraph_start) and paragraph_end < paragraph_start:
                _err(errors, E.LOCATOR_END_BEFORE_START, _join(path, "paragraph_end"), "paragraph_end must be >= paragraph_start.")


def validate_locator(
    locator: Mapping[str, Any],
    *,
    source: Mapping[str, Any] | None = None,
    episode: Mapping[str, Any] | None = None,
    public: bool = False,
    quotation_granted: bool = False,
    max_quotation_words: int = 0,
    page_count: int | None = None,
    compatibility: bool = False,
) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    if page_count is None and isinstance(episode, Mapping):
        transcript = episode.get("transcript") if isinstance(episode.get("transcript"), Mapping) else {}
        configured_pages = transcript.get("page_count")
        page_count = configured_pages if isinstance(configured_pages, int) else None
    _validate_locator(
        locator,
        path="locator",
        errors=errors,
        source=source,
        episode=episode,
        public=public,
        quotation_granted=quotation_granted,
        max_quotation_words=max_quotation_words,
        page_count=page_count,
        compatibility=compatibility,
    )
    return errors


def validate_rights_decision(decision: Mapping[str, Any]) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    _validate_rights_decision(decision, path="rights_decision", errors=errors)
    return errors


def validate_episode(
    episode: Mapping[str, Any],
    *,
    source: Mapping[str, Any] | None = None,
    path: str = "episode",
    compatibility: bool = False,
) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    if not isinstance(episode, Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, path, "Episode must be an object.")
        return errors
    if episode.get("schema_version") != SCHEMA_VERSION:
        _err(
            errors,
            E.SCHEMA_VERSION_UNSUPPORTED,
            _join(path, "schema_version"),
            f"Episode schema_version must be '{SCHEMA_VERSION}'.",
        )
    required = (
        "episode_id", "series_id", "title", "publication_date", "episode_url", "media_url",
        "transcript", "source_accessibility", "metadata_verification_status",
        "verification_sources", "verified_at", "revision",
    )
    for field in required:
        if field not in episode:
            _err(errors, E.FIELD_MISSING, _join(path, field), f"Required episode field '{field}' is missing.")

    episode_id = episode.get("episode_id")
    if not isinstance(episode_id, str) or not episode_id:
        _err(errors, E.ID_FORMAT_INVALID, _join(path, "episode_id"), "episode_id is required.")
    elif source is not None and not is_valid_episode_id(episode_id, source):
        _err(
            errors,
            E.REGISTRY_EPISODE_ID_PREFIX_INVALID,
            _join(path, "episode_id"),
            "episode_id does not match the source declared episode ID policy.",
            value=episode_id,
        )
    series_id = episode.get("series_id")
    if source is not None and series_id not in _series_ids(source):
        _err(
            errors,
            E.REGISTRY_SERIES_UNKNOWN,
            _join(path, "series_id"),
            "Episode series_id does not exist in the source podcast.series list.",
            value=series_id,
        )
    elif not isinstance(series_id, str) or not series_id:
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "series_id"), "series_id must be a non-empty string.")

    if not _nonempty_str(episode.get("title")):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "title"), "Episode title must be a non-empty string.")
    publication_date = episode.get("publication_date")
    if publication_date is not None and not _valid_iso_date(publication_date):
        _err(errors, E.DATE_INVALID, _join(path, "publication_date"), "publication_date must be a real ISO date or null.")
    hosts = _official_hosts(source) or None
    _check_url(errors, episode.get("episode_url"), path=_join(path, "episode_url"), allowed_hosts=hosts)
    _check_url(
        errors,
        episode.get("media_url"),
        path=_join(path, "media_url"),
        allowed_hosts=hosts,
        allow_null=True,
    )
    for field in ("season_number", "episode_number"):
        value = episode.get(field)
        if value is not None and (not _is_int(value) or value < 0):
            _err(errors, E.FIELD_VALUE_INVALID, _join(path, field), f"{field} must be a non-negative integer or null.")
    duration = episode.get("duration_seconds")
    if duration is not None and (not _is_int(duration) or duration <= 0):
        _err(errors, E.DURATION_NOT_POSITIVE, _join(path, "duration_seconds"), "duration_seconds must be a positive integer or null.")
    if episode.get("duration_text") is not None and not isinstance(episode.get("duration_text"), str):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "duration_text"), "duration_text must be a string.")
    if episode.get("source_guid") is not None and not _nonempty_str(episode.get("source_guid")):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "source_guid"), "source_guid must be a non-empty string or null.")
    aliases = episode.get("identity_aliases")
    if aliases is not None and (not isinstance(aliases, list) or any(not isinstance(item, str) for item in aliases)):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "identity_aliases"), "identity_aliases must be an array of strings.")
    if episode.get("legacy_fields") is not None and not isinstance(episode.get("legacy_fields"), Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "legacy_fields"), "legacy_fields must be an object.")

    transcript = episode.get("transcript")
    if not isinstance(transcript, Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "transcript"), "transcript must be an object.")
    else:
        availability = transcript.get("availability")
        if availability not in TRANSCRIPT_AVAILABILITY_STATES:
            _err(
                errors,
                E.FIELD_VALUE_INVALID,
                _join(path, "transcript.availability"),
                "Invalid transcript availability enum.",
                value=availability,
            )
        _check_url(
            errors,
            transcript.get("official_url"),
            path=_join(path, "transcript.official_url"),
            allowed_hosts=hosts,
            allow_null=True,
        )
        locator_types = transcript.get("locator_types")
        if not isinstance(locator_types, list) or any(item not in LOCATOR_TYPES for item in locator_types):
            _err(
                errors,
                E.LOCATOR_TYPE_INVALID,
                _join(path, "transcript.locator_types"),
                "transcript.locator_types must contain allowed locator types.",
            )
        reference = transcript.get("authorized_source_reference")
        if reference is not None and not isinstance(reference, str):
            _err(
                errors,
                E.FIELD_TYPE_INVALID,
                _join(path, "transcript.authorized_source_reference"),
                "authorized_source_reference must be a string or null.",
            )
        if availability == "accessible" and not transcript.get("official_url"):
            _err(
                errors,
                E.FIELD_VALUE_INVALID,
                _join(path, "transcript.official_url"),
                "An accessible transcript requires an official_url.",
            )
        page_count = transcript.get("page_count")
        if page_count is not None and (not _is_int(page_count) or page_count <= 0):
            _err(errors, E.LOCATOR_PAGE_INVALID, _join(path, "transcript.page_count"), "page_count must be a positive integer.")

    if episode.get("source_accessibility") not in SOURCE_ACCESSIBILITY_STATES:
        _err(errors, E.FIELD_VALUE_INVALID, _join(path, "source_accessibility"), "Invalid source_accessibility enum.")
    if episode.get("metadata_verification_status") not in METADATA_VERIFICATION_STATES:
        _err(errors, E.FIELD_VALUE_INVALID, _join(path, "metadata_verification_status"), "Invalid metadata_verification_status enum.")
    verification_sources = episode.get("verification_sources")
    if not isinstance(verification_sources, list):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "verification_sources"), "verification_sources must be an array.")
    else:
        for index, url in enumerate(verification_sources):
            _check_url(
                errors,
                url,
                path=_join(path, f"verification_sources[{index}]"),
                allowed_hosts=hosts,
            )
    verified_at = episode.get("verified_at")
    if verified_at is not None and not _valid_iso_date(verified_at):
        _err(errors, E.DATE_INVALID, _join(path, "verified_at"), "verified_at must be a real ISO date or null.")
    revision = episode.get("revision")
    if not _is_int(revision) or revision < 1:
        _err(errors, E.FIELD_VALUE_INVALID, _join(path, "revision"), "revision must be a positive integer.")
    source_hash = episode.get("source_record_sha256")
    if source_hash is not None and not is_hex64(source_hash):
        _err(errors, E.FINGERPRINT_INVALID, _join(path, "source_record_sha256"), "source_record_sha256 must be 64 lowercase hex characters.")
    elif (
        source_hash is not None
        and not compatibility
        and not _is_legacy_archive_source(source or {})
        and episode_fingerprint(episode) != source_hash
    ):
        _err(
            errors,
            E.FINGERPRINT_STALE,
            _join(path, "source_record_sha256"),
            "source_record_sha256 does not match the canonical episode content hash.",
            expected=episode_fingerprint(episode),
        )
    speakers = episode.get("speakers")
    people = _source_people(source)
    if speakers is not None:
        if not isinstance(speakers, list):
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "speakers"), "speakers must be an array.")
        else:
            for index, speaker in enumerate(speakers):
                speaker_path = _join(path, f"speakers[{index}]")
                if not isinstance(speaker, Mapping):
                    _err(errors, E.FIELD_TYPE_INVALID, speaker_path, "Speaker must be an object.")
                    continue
                person_id = speaker.get("person_id")
                if source is not None and not is_valid_person_id(person_id, str(source.get("source_id"))):
                    _err(errors, E.ID_FORMAT_INVALID, _join(speaker_path, "person_id"), "Invalid person_id.")
                if people and person_id not in people:
                    _err(errors, E.REGISTRY_PERSON_UNKNOWN, _join(speaker_path, "person_id"), "Speaker person_id is not in the source podcast people list.")
                if speaker.get("role") not in SPEAKER_ROLES:
                    _err(errors, E.FIELD_VALUE_INVALID, _join(speaker_path, "role"), "Invalid episode speaker role.", value=speaker.get("role"))
                if speaker.get("name") is not None and not _nonempty_str(speaker.get("name")):
                    _err(errors, E.FIELD_TYPE_INVALID, _join(speaker_path, "name"), "Speaker name must be a non-empty string when present.")
    contributors = episode.get("contributors")
    if contributors is not None and (not isinstance(contributors, list) or any(not isinstance(item, str) for item in contributors)):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "contributors"), "contributors must be an array of strings.")
    return errors


def _load_raw_episodes(
    source: Mapping[str, Any],
    *,
    base_dir: Path | str,
) -> tuple[list[Any] | None, str | None]:
    """Return stored episode records and an error code when unavailable."""

    inline = source.get("episodes")
    if inline is not None:
        if not isinstance(inline, list):
            return None, E.FIELD_TYPE_INVALID
        return list(inline), None
    relative = source.get("episode_catalogue_path")
    if not isinstance(relative, str) or not relative.strip():
        return None, E.REGISTRY_EPISODE_CATALOGUE_MISSING
    resolved = _safely_resolve_catalogue_path(base_dir, relative)
    if resolved is None or not resolved.is_file():
        return None, E.REGISTRY_EPISODE_CATALOGUE_MISSING
    try:
        payload = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, E.REGISTRY_EPISODE_CATALOGUE_MISSING
    if isinstance(payload, list):
        return payload, None
    if isinstance(payload, Mapping) and isinstance(payload.get("episodes"), list):
        return list(payload["episodes"]), None
    return None, E.REGISTRY_EPISODE_CATALOGUE_MISSING


def load_source_episodes(
    source: Mapping[str, Any],
    *,
    base_dir: Path = ROOT,
) -> list[dict[str, Any]]:
    """Load source episodes mapped into the universal episode model."""

    raw, error = _load_raw_episodes(source, base_dir=base_dir)
    if error or raw is None:
        return []
    if _is_legacy_archive_source(source) and raw and "episode_id" not in raw[0] and "id" in raw[0]:
        from .naked_bible_adapter import map_archive_episodes_to_universal

        return map_archive_episodes_to_universal(raw, source=source)
    return [dict(item) for item in raw if isinstance(item, Mapping)]


def find_source(registry: Mapping[str, Any] | Iterable[Mapping[str, Any]] | None, source_id: Any) -> dict[str, Any] | None:
    if not isinstance(source_id, str):
        return None
    sources = _registry_source_list(registry)
    for source in sources:
        if isinstance(source, Mapping) and source.get("source_id") == source_id:
            return dict(source)
    return None


def find_episode_in_source(
    source: Mapping[str, Any],
    episode_id: Any,
    *,
    base_dir: Path = ROOT,
) -> dict[str, Any] | None:
    if not isinstance(episode_id, str):
        return None
    for episode in load_source_episodes(source, base_dir=base_dir):
        if episode.get("episode_id") == episode_id:
            return episode
    return None


def _registry_source_list(registry: Any) -> list[Mapping[str, Any]]:
    if isinstance(registry, Mapping):
        sources = registry.get("sources")
        if isinstance(sources, list):
            return [item for item in sources if isinstance(item, Mapping)]
        if "source_id" in registry:
            return [registry]
    if isinstance(registry, list):
        return [item for item in registry if isinstance(item, Mapping)]
    return []


def _validate_source(
    source: Any,
    *,
    path: str,
    base_dir: Path,
    errors: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[Mapping[str, Any]] | None]:
    if not isinstance(source, Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, path, "Source record must be an object.")
        return [], None
    if source.get("schema_version") != SCHEMA_VERSION:
        _err(
            errors,
            E.SCHEMA_VERSION_UNSUPPORTED,
            _join(path, "schema_version"),
            f"Source schema_version must be '{SCHEMA_VERSION}'.",
        )
    required = (
        "source_id", "collection_id", "podcast", "official_hosts", "transcript",
        "attribution", "rights", "provenance", "fingerprints", "adapter",
        "publication", "revision",
    )
    for field in required:
        if field not in source:
            _err(errors, E.FIELD_MISSING, _join(path, field), f"Required source field '{field}' is missing.")
    source_id = source.get("source_id")
    if not is_valid_source_id(source_id):
        _err(errors, E.ID_FORMAT_INVALID, _join(path, "source_id"), "source_id must be a lowercase slug.")
    collection_id = source.get("collection_id")
    if not _nonempty_str(collection_id):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "collection_id"), "collection_id must be a non-empty string.")
    revision = source.get("revision")
    if not _is_int(revision) or revision < 1:
        _err(errors, E.FIELD_VALUE_INVALID, _join(path, "revision"), "revision must be a positive integer.")

    podcast = source.get("podcast")
    if not isinstance(podcast, Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "podcast"), "podcast must be an object.")
    else:
        if not _nonempty_str(podcast.get("name")):
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "podcast.name"), "podcast.name is required.")
        publisher = podcast.get("publisher")
        if publisher is not None and not isinstance(publisher, str):
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "podcast.publisher"), "podcast.publisher must be a string or null.")
        hosts = podcast.get("hosts")
        people_ids: set[str] = set()
        if not isinstance(hosts, list):
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "podcast.hosts"), "podcast.hosts must be an array.")
        else:
            for index, person in enumerate(hosts):
                person_path = _join(path, f"podcast.hosts[{index}]")
                if not isinstance(person, Mapping):
                    _err(errors, E.FIELD_TYPE_INVALID, person_path, "Host must be an object.")
                    continue
                person_id = person.get("person_id")
                if is_valid_source_id(source_id) and not is_valid_person_id(person_id, str(source_id)):
                    _err(errors, E.ID_FORMAT_INVALID, _join(person_path, "person_id"), "Host person_id must use <source_id>:person:<slug>.")
                if not _nonempty_str(person.get("name")):
                    _err(errors, E.FIELD_TYPE_INVALID, _join(person_path, "name"), "Host name is required.")
                if isinstance(person_id, str):
                    people_ids.add(person_id)
        guests = podcast.get("guests")
        if guests is not None:
            if not isinstance(guests, list):
                _err(errors, E.FIELD_TYPE_INVALID, _join(path, "podcast.guests"), "podcast.guests must be an array.")
            else:
                for index, person in enumerate(guests):
                    person_path = _join(path, f"podcast.guests[{index}]")
                    if not isinstance(person, Mapping):
                        _err(errors, E.FIELD_TYPE_INVALID, person_path, "Guest must be an object.")
                        continue
                    person_id = person.get("person_id")
                    if is_valid_source_id(source_id) and not is_valid_person_id(person_id, str(source_id)):
                        _err(errors, E.ID_FORMAT_INVALID, _join(person_path, "person_id"), "Guest person_id must use <source_id>:person:<slug>.")
                    if not _nonempty_str(person.get("name")):
                        _err(errors, E.FIELD_TYPE_INVALID, _join(person_path, "name"), "Guest name is required.")
                    if isinstance(person_id, str):
                        people_ids.add(person_id)
        hosts_allowlist = source.get("official_hosts")
        if not isinstance(hosts_allowlist, list) or not hosts_allowlist or any(not _nonempty_str(host) for host in hosts_allowlist):
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "official_hosts"), "official_hosts must be a non-empty array of hostnames.")
            hosts_allowlist = None
        _check_url(
            errors,
            podcast.get("official_website"),
            path=_join(path, "podcast.official_website"),
            allowed_hosts=hosts_allowlist,
        )
        _check_url(
            errors,
            podcast.get("rss_feed_url"),
            path=_join(path, "podcast.rss_feed_url"),
            allowed_hosts=hosts_allowlist,
            allow_null=True,
        )
        language = podcast.get("language")
        if language is not None and not isinstance(language, str):
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "podcast.language"), "podcast.language must be a string or null.")
        series = podcast.get("series")
        series_ids: set[str] = set()
        if not isinstance(series, list) or not series:
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "podcast.series"), "podcast.series must be a non-empty array.")
        else:
            for index, entry in enumerate(series):
                series_path = _join(path, f"podcast.series[{index}]")
                if not isinstance(entry, Mapping):
                    _err(errors, E.FIELD_TYPE_INVALID, series_path, "Series must be an object.")
                    continue
                series_id = entry.get("series_id")
                if not isinstance(series_id, str) or not is_valid_series_id(series_id, str(source_id or "")):
                    _err(errors, E.REGISTRY_SERIES_ID_INVALID, _join(series_path, "series_id"), "series_id must use <source_id>:<slug>.")
                elif series_id in series_ids:
                    _err(errors, E.REGISTRY_SERIES_DUPLICATE, _join(series_path, "series_id"), "Duplicate series_id.", value=series_id)
                else:
                    series_ids.add(series_id)
                if not _nonempty_str(entry.get("title")):
                    _err(errors, E.FIELD_TYPE_INVALID, _join(series_path, "title"), "Series title is required.")
                for host_index, host_id in enumerate(entry.get("hosts") or []):
                    if people_ids and host_id not in people_ids:
                        _err(
                            errors,
                            E.REGISTRY_PERSON_UNKNOWN,
                            _join(series_path, f"hosts[{host_index}]"),
                            "Series host person_id is not declared in podcast.hosts or podcast.guests.",
                        )
        seasons = source.get("seasons")
        if seasons is not None:
            if not isinstance(seasons, list):
                _err(errors, E.FIELD_TYPE_INVALID, _join(path, "seasons"), "seasons must be an array.")
            else:
                for index, season in enumerate(seasons):
                    season_path = _join(path, f"seasons[{index}]")
                    if not isinstance(season, Mapping):
                        _err(errors, E.FIELD_TYPE_INVALID, season_path, "Season must be an object.")
                        continue
                    number = season.get("season_number")
                    if not _is_int(number) or number < 1:
                        _err(errors, E.FIELD_VALUE_INVALID, _join(season_path, "season_number"), "season_number must be a positive integer.")

    official_hosts = source.get("official_hosts")
    if isinstance(official_hosts, list):
        for index, host in enumerate(official_hosts):
            if not _nonempty_str(host) or "/" in host or ":" in host:
                _err(errors, E.FIELD_TYPE_INVALID, _join(path, f"official_hosts[{index}]"), "official_hosts entries must be plain hostnames.")
    else:
        official_hosts = None

    transcript_policy = source.get("transcript")
    if not isinstance(transcript_policy, Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "transcript"), "transcript policy must be an object.")
    else:
        if not isinstance(transcript_policy.get("availability_policy"), str) or not transcript_policy.get("availability_policy"):
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "transcript.availability_policy"), "availability_policy is required.")
        locator_types = transcript_policy.get("locator_types")
        if not isinstance(locator_types, list) or not locator_types or any(item not in LOCATOR_TYPES for item in locator_types):
            _err(errors, E.LOCATOR_TYPE_INVALID, _join(path, "transcript.locator_types"), "transcript.locator_types must contain allowed locator types.")
        if not isinstance(transcript_policy.get("acquisition_method"), str) or not transcript_policy.get("acquisition_method"):
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "transcript.acquisition_method"), "acquisition_method is required.")
        max_words = transcript_policy.get("max_quotation_words")
        if not _is_int(max_words) or max_words < 0:
            _err(errors, E.FIELD_VALUE_INVALID, _join(path, "transcript.max_quotation_words"), "max_quotation_words must be a non-negative integer.")
        if not isinstance(transcript_policy.get("quotation_requires_permission"), bool):
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "transcript.quotation_requires_permission"), "quotation_requires_permission must be a boolean.")

    attribution = source.get("attribution")
    if not isinstance(attribution, Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "attribution"), "attribution must be an object.")
    else:
        for field in ("display_name", "required_text"):
            if not _nonempty_str(attribution.get(field)):
                _err(errors, E.FIELD_TYPE_INVALID, _join(path, f"attribution.{field}"), f"attribution.{field} is required.")
        if not isinstance(attribution.get("source_link_required"), bool):
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "attribution.source_link_required"), "source_link_required must be a boolean.")

    rights = source.get("rights")
    if not isinstance(rights, Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "rights"), "rights must be an object.")
    else:
        for dimension in RIGHTS_DIMENSIONS:
            if dimension not in rights:
                _err(errors, E.FIELD_MISSING, _join(path, f"rights.{dimension}"), f"Rights decision '{dimension}' is required.")
            else:
                _validate_rights_decision(rights.get(dimension), path=_join(path, f"rights.{dimension}"), errors=errors)

    provenance = source.get("provenance")
    if not isinstance(provenance, Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "provenance"), "provenance must be an object.")
    else:
        for field in ("origin", "discovered_via"):
            if not _nonempty_str(provenance.get(field)):
                _err(errors, E.FIELD_TYPE_INVALID, _join(path, f"provenance.{field}"), f"provenance.{field} is required.")
        if provenance.get("discovered_at") is not None and not _valid_iso_date(provenance.get("discovered_at")):
            _err(errors, E.DATE_INVALID, _join(path, "provenance.discovered_at"), "discovered_at must be a real ISO date.")
        if provenance.get("notes") is not None and not isinstance(provenance.get("notes"), str):
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "provenance.notes"), "provenance.notes must be a string.")

    adapter = source.get("adapter")
    if not isinstance(adapter, Mapping) or not _nonempty_str(adapter.get("id")) or not _nonempty_str(adapter.get("version")):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "adapter"), "adapter requires non-empty id and version strings.")

    publication = source.get("publication")
    if not isinstance(publication, Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "publication"), "publication must be an object.")
    else:
        allowed = publication.get("allowed_channels")
        if not isinstance(allowed, list) or not allowed or any(item not in ALLOWED_CHANNELS for item in allowed):
            _err(errors, E.FIELD_VALUE_INVALID, _join(path, "publication.allowed_channels"), "allowed_channels must contain allowed channel enums.")
        if not _nonempty_str(publication.get("disclosure")):
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "publication.disclosure"), "publication.disclosure is required.")
        artifact_path = publication.get("public_artifact_path")
        if artifact_path is not None and not isinstance(artifact_path, str):
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "publication.public_artifact_path"), "public_artifact_path must be a string or null.")

    policy = source.get("episode_id_policy")
    if policy is not None:
        if not isinstance(policy, Mapping):
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "episode_id_policy"), "episode_id_policy must be an object.")
        else:
            prefix = policy.get("prefix")
            if prefix is not None and (not isinstance(prefix, str) or not prefix):
                _err(errors, E.FIELD_TYPE_INVALID, _join(path, "episode_id_policy.prefix"), "episode_id_policy.prefix must be a non-empty string.")
            pattern = policy.get("pattern")
            if pattern is not None:
                if not isinstance(pattern, str):
                    _err(errors, E.FIELD_TYPE_INVALID, _join(path, "episode_id_policy.pattern"), "episode_id_policy.pattern must be a string.")
                else:
                    try:
                        re.compile(pattern)
                    except re.error:
                        _err(errors, E.FIELD_VALUE_INVALID, _join(path, "episode_id_policy.pattern"), "episode_id_policy.pattern is not a valid regex.")

    raw_episodes, catalogue_error = _load_raw_episodes(source, base_dir=base_dir)
    if catalogue_error == E.REGISTRY_EPISODE_CATALOGUE_MISSING:
        _err(
            errors,
            E.REGISTRY_EPISODE_CATALOGUE_MISSING,
            _join(path, "episode_catalogue_path"),
            "Source requires inline episodes or an existing episode_catalogue_path.",
        )
    elif catalogue_error == E.FIELD_TYPE_INVALID:
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "episodes"), "episodes must be an array.")

    fingerprints = source.get("fingerprints")
    if not isinstance(fingerprints, Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "fingerprints"), "fingerprints must be an object.")
    else:
        podcast_value = podcast if isinstance(podcast, Mapping) else {}
        expected_podcast = podcast_metadata_fingerprint(podcast_value)
        if fingerprints.get("podcast_metadata_sha256") != expected_podcast:
            _err(
                errors,
                E.FINGERPRINT_STALE,
                _join(path, "fingerprints.podcast_metadata_sha256"),
                "podcast_metadata_sha256 does not match the current podcast metadata.",
                expected=expected_podcast,
                actual=fingerprints.get("podcast_metadata_sha256"),
            )
        if raw_episodes is not None:
            expected_catalogue = episode_catalogue_fingerprint(raw_episodes)
            if fingerprints.get("episode_catalogue_sha256") != expected_catalogue:
                _err(
                    errors,
                    E.FINGERPRINT_STALE,
                    _join(path, "fingerprints.episode_catalogue_sha256"),
                    "episode_catalogue_sha256 does not match the current episode catalogue.",
                    expected=expected_catalogue,
                    actual=fingerprints.get("episode_catalogue_sha256"),
                )
        elif not _nonempty_str(fingerprints.get("episode_catalogue_sha256")):
            _err(
                errors,
                E.FINGERPRINT_INVALID,
                _join(path, "fingerprints.episode_catalogue_sha256"),
                "episode_catalogue_sha256 is required.",
            )
        last_reviewed = fingerprints.get("last_reviewed_at")
        if last_reviewed is not None and not _valid_iso_date(last_reviewed):
            _err(errors, E.DATE_INVALID, _join(path, "fingerprints.last_reviewed_at"), "last_reviewed_at must be a real ISO date or null.")

    universal_episodes = load_source_episodes(source, base_dir=base_dir) if raw_episodes is not None else []
    seen_episode_ids: set[str] = set()
    seen_urls: set[str] = set()
    compatibility = _is_legacy_archive_source(source) or bool(
        isinstance(adapter, Mapping) and adapter.get("id") == "naked-bible-compatibility"
    )
    for index, episode in enumerate(universal_episodes):
        episode_path = _join(path, f"episodes[{index}]")
        errors.extend(validate_episode(episode, source=source, path=episode_path, compatibility=compatibility))
        episode_id = episode.get("episode_id")
        if isinstance(episode_id, str):
            if episode_id in seen_episode_ids:
                _err(errors, E.ID_DUPLICATE, _join(episode_path, "episode_id"), "Duplicate episode_id in source.", value=episode_id)
            seen_episode_ids.add(episode_id)
        episode_url = episode.get("episode_url")
        if isinstance(episode_url, str) and episode_url:
            canonical_url = episode_url.strip().rstrip("/").lower()
            if canonical_url in seen_urls:
                _err(errors, E.REGISTRY_EPISODE_URL_DUPLICATE, _join(episode_path, "episode_url"), "Duplicate episode URL in source.", value=episode_url)
            seen_urls.add(canonical_url)
    return universal_episodes, raw_episodes


def validate_source(
    source: Mapping[str, Any],
    *,
    base_dir: Path = ROOT,
) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    _validate_source(source, path="source", base_dir=base_dir, errors=errors)
    return errors


def validate_registry(
    registry: Mapping[str, Any] | list[Any],
    *,
    base_dir: Path = ROOT,
) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    if isinstance(registry, Mapping):
        if registry.get("schema_version") != SCHEMA_VERSION:
            _err(
                errors,
                E.SCHEMA_VERSION_UNSUPPORTED,
                "schema_version",
                f"Registry schema_version must be '{SCHEMA_VERSION}'.",
            )
        if registry.get("registry_revision") is not None and (
            not _is_int(registry.get("registry_revision")) or registry.get("registry_revision") < 1
        ):
            _err(errors, E.FIELD_VALUE_INVALID, "registry_revision", "registry_revision must be a positive integer.")
        sources = registry.get("sources")
        if not isinstance(sources, list):
            _err(errors, E.FIELD_TYPE_INVALID, "sources", "Registry sources must be an array.")
            return errors
        source_entries = sources
    elif isinstance(registry, list):
        source_entries = registry
    else:
        _err(errors, E.FIELD_TYPE_INVALID, "registry", "Registry must be an object or array.")
        return errors

    seen_source_ids: set[str] = set()
    seen_collection_ids: set[str] = set()
    seen_episode_ids: dict[str, str] = {}
    for index, source in enumerate(source_entries):
        source_path = f"sources[{index}]"
        if not isinstance(source, Mapping):
            _err(errors, E.FIELD_TYPE_INVALID, source_path, "Source record must be an object.")
            continue
        source_id = source.get("source_id")
        if isinstance(source_id, str):
            if source_id in seen_source_ids:
                _err(errors, E.REGISTRY_SOURCE_DUPLICATE, _join(source_path, "source_id"), "Duplicate source_id.", value=source_id)
            seen_source_ids.add(source_id)
        collection_id = source.get("collection_id")
        if isinstance(collection_id, str):
            if collection_id in seen_collection_ids:
                _err(
                    errors,
                    E.REGISTRY_COLLECTION_DUPLICATE,
                    _join(source_path, "collection_id"),
                    "Duplicate collection_id.",
                    value=collection_id,
                )
            seen_collection_ids.add(collection_id)
        episodes, _raw_episodes = _validate_source(
            source,
            path=source_path,
            base_dir=base_dir,
            errors=errors,
        )
        for episode in episodes:
            episode_id = episode.get("episode_id")
            if not isinstance(episode_id, str):
                continue
            if episode_id in seen_episode_ids:
                _err(
                    errors,
                    E.ID_DUPLICATE,
                    _join(source_path, "episodes"),
                    "episode_id is not unique across the registry.",
                    value=episode_id,
                    first_source=seen_episode_ids[episode_id],
                )
            else:
                seen_episode_ids[episode_id] = str(source_id)
    return errors


# ---------------------------------------------------------------------------
# Scripture references, locators, observations


def _is_normalized_reference(value: Any) -> bool:
    if not isinstance(value, str) or not value or value != value.strip() or "  " in value:
        return False
    parsed = parse_scripture_reference(value, book_alias_lookup=BOOK_ALIAS_LOOKUP)
    return parsed is not None and format_scripture_reference(parsed) == value


def _validate_reference_list(
    values: Any,
    *,
    path: str,
    errors: list[dict[str, Any]],
) -> list[str]:
    if not isinstance(values, list):
        _err(errors, E.FIELD_TYPE_INVALID, path, "Expected an array of Scripture references.")
        return []
    result: list[str] = []
    seen: set[str] = set()
    for index, value in enumerate(values):
        item_path = _join(path, f"[{index}]")
        if not isinstance(value, str):
            _err(errors, E.FIELD_TYPE_INVALID, item_path, "Scripture reference must be a string.")
            continue
        if not _is_normalized_reference(value):
            _err(
                errors,
                E.SCRIPTURE_REFERENCE_UNNORMALIZED,
                item_path,
                "Scripture reference must equal format_scripture_reference(parse_scripture_reference(...)).",
                value=value,
            )
        if value in seen:
            _err(errors, E.SCRIPTURE_REFERENCE_DUPLICATE, item_path, "Duplicate Scripture reference.", value=value)
        else:
            seen.add(value)
            result.append(value)
    return result


def _validate_scripture_structure(
    record: Mapping[str, Any],
    *,
    path: str,
    errors: list[dict[str, Any]],
    public: bool = False,
    locator_ids: set[str] | None = None,
) -> None:
    primary = _validate_reference_list(
        record.get("primary_scripture_references"),
        path=_join(path, "primary_scripture_references"),
        errors=errors,
    )
    related = _validate_reference_list(
        record.get("related_scripture_references"),
        path=_join(path, "related_scripture_references"),
        errors=errors,
    )
    overlap = set(primary) & set(related)
    if overlap:
        _err(
            errors,
            E.SCRIPTURE_ROLE_CONFLICT,
            path,
            "A Scripture reference may not appear in both primary and related arrays.",
            reference=sorted(overlap)[0],
        )

    relationships = record.get("scripture_relationships")
    if not isinstance(relationships, list):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "scripture_relationships"), "scripture_relationships must be an array.")
        return
    seen_references: set[str] = set()
    primary_set: set[str] = set()
    related_set: set[str] = set()
    for index, relationship in enumerate(relationships):
        rel_path = _join(path, f"scripture_relationships[{index}]")
        if not isinstance(relationship, Mapping):
            _err(errors, E.FIELD_TYPE_INVALID, rel_path, "Scripture relationship must be an object.")
            continue
        reference = relationship.get("reference")
        if not isinstance(reference, str) or not _is_normalized_reference(reference):
            _err(
                errors,
                E.SCRIPTURE_REFERENCE_UNNORMALIZED,
                _join(rel_path, "reference"),
                "Relationship reference must be normalized.",
                value=reference,
            )
        else:
            if reference in seen_references:
                _err(
                    errors,
                    E.RELATIONSHIP_REFERENCE_DUPLICATE,
                    _join(rel_path, "reference"),
                    "Duplicate reference in scripture_relationships.",
                    value=reference,
                )
            seen_references.add(reference)
        role = relationship.get("role")
        if role not in RELATIONSHIP_ROLES:
            _err(errors, E.FIELD_VALUE_INVALID, _join(rel_path, "role"), "Relationship role must be 'primary' or 'related'.", value=role)
        relationship_type = relationship.get("relationship_type")
        if relationship_type not in RELATIONSHIP_TYPES:
            _err(
                errors,
                E.RELATIONSHIP_TYPE_INVALID,
                _join(rel_path, "relationship_type"),
                "Unknown Scripture relationship_type.",
                value=relationship_type,
            )
        basis = relationship.get("relationship_basis")
        if basis not in RELATIONSHIP_BASES:
            _err(
                errors,
                E.FIELD_VALUE_INVALID,
                _join(rel_path, "relationship_basis"),
                "relationship_basis must be 'explicit' or 'inferred'.",
                value=basis,
            )
        elif relationship_type in RELATIONSHIP_TYPES:
            if basis == "explicit" and relationship_type not in RELATIONSHIP_TYPES_EXPLICIT:
                _err(
                    errors,
                    E.RELATIONSHIP_BASIS_MISMATCH,
                    _join(rel_path, "relationship_basis"),
                    "An explicit relationship requires an explicit relationship_type.",
                    relationship_type=relationship_type,
                )
            if basis == "inferred" and relationship_type not in RELATIONSHIP_TYPES_INFERRED:
                _err(
                    errors,
                    E.RELATIONSHIP_BASIS_MISMATCH,
                    _join(rel_path, "relationship_basis"),
                    "An inferred relationship requires an inferred-only relationship_type.",
                    relationship_type=relationship_type,
                )
        if relationship_type == "primary_passage" and role != "primary":
            _err(errors, E.RELATIONSHIP_ROLE_MISMATCH, _join(rel_path, "role"), "primary_passage requires role 'primary'.")
        if relationship_type in RELATIONSHIP_TYPES and relationship_type != "primary_passage" and role != "related":
            _err(errors, E.RELATIONSHIP_ROLE_MISMATCH, _join(rel_path, "role"), "Non-primary relationship types require role 'related'.")
        if isinstance(reference, str):
            if role == "primary":
                primary_set.add(reference)
            elif role == "related":
                related_set.add(reference)
        if not public and not _nonempty_str(relationship.get("basis_note")):
            _err(
                errors,
                E.RELATIONSHIP_BASIS_NOTE_REQUIRED,
                _join(rel_path, "basis_note"),
                "Scripture relationship requires a basis_note.",
            )
        source_locator_id = relationship.get("source_locator_id")
        if source_locator_id is not None:
            if not isinstance(source_locator_id, str):
                _err(errors, E.FIELD_TYPE_INVALID, _join(rel_path, "source_locator_id"), "source_locator_id must be a string.")
            elif locator_ids is not None and source_locator_id not in locator_ids:
                _err(
                    errors,
                    E.LOCATOR_ID_UNKNOWN,
                    _join(rel_path, "source_locator_id"),
                    "source_locator_id does not match an observation locator.",
                    value=source_locator_id,
                )
        if not public and relationship.get("association_status") is not None and not isinstance(relationship.get("association_status"), str):
            _err(errors, E.FIELD_TYPE_INVALID, _join(rel_path, "association_status"), "association_status must be a string.")
        if not public and relationship.get("grounding_status") is not None and not isinstance(relationship.get("grounding_status"), str):
            _err(errors, E.FIELD_TYPE_INVALID, _join(rel_path, "grounding_status"), "grounding_status must be a string.")

    if set(primary) != primary_set or set(related) != related_set:
        _err(
            errors,
            E.SCRIPTURE_ARRAY_MISMATCH,
            path,
            "primary_scripture_references and related_scripture_references must equal the relationship role sets.",
            primary_expected=sorted(primary_set),
            primary_actual=sorted(primary),
            related_expected=sorted(related_set),
            related_actual=sorted(related),
        )


def _word_tokens(text: Any) -> list[str]:
    return re.findall(r"[a-z0-9']+", str(text or "").lower())


def find_verbatim_overlap_hits(text: Any, transcript_words: list[str], *, window_words: int = 12) -> int:
    if not text or len(transcript_words) < window_words:
        return 0
    transcript_windows = {
        tuple(transcript_words[index:index + window_words])
        for index in range(len(transcript_words) - window_words + 1)
    }
    words = _word_tokens(text)
    hits = 0
    for index in range(max(0, len(words) - window_words + 1)):
        if tuple(words[index:index + window_words]) in transcript_windows:
            hits += 1
    return hits


def _observation_texts_for_overlap(observation: Mapping[str, Any]) -> list[tuple[str, str]]:
    texts: list[tuple[str, str]] = [
        ("observation", observation.get("observation") or ""),
        ("evidence_boundary_note", observation.get("evidence_boundary_note") or ""),
    ]
    argument = observation.get("speaker_argument")
    if isinstance(argument, Mapping):
        texts.append(("speaker_argument.summary", argument.get("summary") or ""))
        for index, locator in enumerate(argument.get("source_locators") or []):
            if isinstance(locator, Mapping) and locator.get("excerpt"):
                texts.append((f"speaker_argument.source_locators[{index}].excerpt", locator.get("excerpt")))
    for field in ("interpretive_qualifications",):
        for index, value in enumerate(observation.get(field) or []):
            if isinstance(value, str):
                texts.append((f"{field}[{index}]", value))
    for index, competing in enumerate(observation.get("competing_interpretations") or []):
        if isinstance(competing, Mapping):
            for key in ("position", "speaker_assessment"):
                if isinstance(competing.get(key), str):
                    texts.append((f"competing_interpretations[{index}].{key}", competing.get(key)))
    return [(path, text) for path, text in texts if text]


def validate_observation(
    observation: Mapping[str, Any],
    *,
    source: Mapping[str, Any] | None = None,
    episode: Mapping[str, Any] | None = None,
    registry: Any = None,
    path: str = "observation",
    transcript_words: list[str] | None = None,
    transcript_confirmed_speaker_ids: Iterable[str] | None = None,
    quotation_granted: bool | None = None,
    max_quotation_words: int | None = None,
    page_count: int | None = None,
    expected_proposal_sha256: str | None = None,
    compatibility: bool = False,
    verbatim_window_words: int = 12,
    base_dir: Path = ROOT,
) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    if not isinstance(observation, Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, path, "Observation must be an object.")
        return errors
    if observation.get("schema_version") != SCHEMA_VERSION:
        _err(
            errors,
            E.SCHEMA_VERSION_UNSUPPORTED,
            _join(path, "schema_version"),
            f"Observation schema_version must be '{SCHEMA_VERSION}'.",
        )
    required = (
        "observation_id", "source_id", "episode_id", "speaker", "observation",
        "speaker_argument", "primary_scripture_references", "related_scripture_references",
        "scripture_relationships", "research_subjects", "evidence_classifications",
        "research_domain", "historical_cultural_context", "original_language_observations",
        "interpretive_qualifications", "competing_interpretations", "verified_evidence",
        "evidence_boundary_note", "ai_assisted", "source_grounding_status",
        "duplicate_status", "review_status", "editorial_disposition",
        "publication_eligibility", "publication_status", "rights", "provenance", "revision",
    )
    for field in required:
        if field not in observation:
            _err(errors, E.FIELD_MISSING, _join(path, field), f"Required observation field '{field}' is missing.")

    observation_source_id = observation.get("source_id")
    if source is None and registry is not None:
        source = find_source(registry, observation_source_id)
    resolved_source = source if isinstance(source, Mapping) else None
    if resolved_source is None:
        _err(
            errors,
            E.OBSERVATION_SOURCE_UNKNOWN,
            _join(path, "source_id"),
            "Observation source_id does not exist in the source registry.",
            value=observation_source_id,
        )
    elif observation_source_id != resolved_source.get("source_id"):
        _err(
            errors,
            E.OBSERVATION_SOURCE_UNKNOWN,
            _join(path, "source_id"),
            "Observation source_id does not match the supplied source context.",
            value=observation_source_id,
        )
    episode_id = observation.get("episode_id")
    if episode is None and resolved_source is not None:
        episode = find_episode_in_source(resolved_source, episode_id, base_dir=base_dir)
    resolved_episode = episode if isinstance(episode, Mapping) else None
    if resolved_episode is None:
        _err(
            errors,
            E.OBSERVATION_EPISODE_UNKNOWN,
            _join(path, "episode_id"),
            "Observation episode_id does not exist for this source.",
            value=episode_id,
        )
    elif episode_id != resolved_episode.get("episode_id"):
        _err(
            errors,
            E.OBSERVATION_EPISODE_SOURCE_MISMATCH,
            _join(path, "episode_id"),
            "Observation episode_id does not match the supplied episode context.",
            value=episode_id,
        )

    compatibility_source = compatibility or (
        resolved_source is not None and _is_legacy_archive_source(resolved_source)
    )
    observation_id = observation.get("observation_id")
    if not isinstance(observation_id, str) or not observation_id:
        _err(errors, E.ID_FORMAT_INVALID, _join(path, "observation_id"), "observation_id is required.")
    elif compatibility_source:
        if not is_valid_legacy_observation_id(observation_id):
            _err(errors, E.ID_FORMAT_INVALID, _join(path, "observation_id"), "Invalid legacy observation_id.")
    elif isinstance(observation_source_id, str) and not is_valid_new_observation_id(observation_id, observation_source_id):
        _err(
            errors,
            E.ID_FORMAT_INVALID,
            _join(path, "observation_id"),
            "observation_id must use <source_id>:obs:<slug>.",
            value=observation_id,
        )

    for field in ("observation", "research_domain", "historical_cultural_context", "evidence_boundary_note"):
        if not _nonempty_str(observation.get(field)):
            code = E.OBSERVATION_EVIDENCE_BOUNDARY_REQUIRED if field == "evidence_boundary_note" else E.FIELD_TYPE_INVALID
            _err(errors, code, _join(path, field), f"{field} must be a non-empty string.")

    review_status = observation.get("review_status")
    if review_status not in OBSERVATION_REVIEW_STATUSES:
        _err(errors, E.FIELD_VALUE_INVALID, _join(path, "review_status"), "Invalid review_status enum.", value=review_status)
    if observation.get("source_grounding_status") not in GROUNDING_STATUSES:
        _err(
            errors,
            E.FIELD_VALUE_INVALID,
            _join(path, "source_grounding_status"),
            "Invalid source_grounding_status enum.",
            value=observation.get("source_grounding_status"),
        )
    if observation.get("duplicate_status") not in DUPLICATE_STATUSES:
        _err(errors, E.FIELD_VALUE_INVALID, _join(path, "duplicate_status"), "Invalid duplicate_status enum.")
    if observation.get("editorial_disposition") not in EDITORIAL_DISPOSITIONS:
        _err(errors, E.FIELD_VALUE_INVALID, _join(path, "editorial_disposition"), "Invalid editorial_disposition enum.")
    publication_eligibility = observation.get("publication_eligibility")
    if publication_eligibility not in PUBLICATION_ELIGIBILITIES:
        _err(errors, E.FIELD_VALUE_INVALID, _join(path, "publication_eligibility"), "Invalid publication_eligibility enum.")
    publication_status = observation.get("publication_status")
    if publication_status not in OBSERVATION_PUBLICATION_STATUSES:
        _err(errors, E.FIELD_VALUE_INVALID, _join(path, "publication_status"), "Invalid publication_status enum.")

    rights = observation.get("rights")
    _validate_rights_snapshot(rights, path=_join(path, "rights"), errors=errors)
    rights_map = rights if isinstance(rights, Mapping) else {}

    # Speaker attribution rules.
    speaker = observation.get("speaker")
    known_people = _source_people(resolved_source)
    episode_people = _episode_person_ids(resolved_episode)
    if not isinstance(speaker, Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "speaker"), "speaker must be an object.")
    else:
        for field in ("person_id", "display_name", "role", "attribution_status"):
            if field not in speaker:
                _err(errors, E.FIELD_MISSING, _join(path, f"speaker.{field}"), f"speaker.{field} is required.")
        display_name = speaker.get("display_name")
        if not _nonempty_str(display_name):
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "speaker.display_name"), "speaker.display_name is required.")
        role = speaker.get("role")
        if role not in SPEAKER_ROLES:
            _err(errors, E.FIELD_VALUE_INVALID, _join(path, "speaker.role"), "Invalid speaker role.", value=role)
        attribution = speaker.get("attribution_status")
        if attribution not in ATTRIBUTION_STATUSES:
            _err(errors, E.FIELD_VALUE_INVALID, _join(path, "speaker.attribution_status"), "Invalid attribution_status.", value=attribution)
        person_id = speaker.get("person_id")
        if person_id is not None and not isinstance(person_id, str):
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "speaker.person_id"), "speaker.person_id must be a string or null.")
        if attribution == "registry_match":
            person = known_people.get(person_id) if isinstance(person_id, str) else None
            if person_id not in episode_people and person is None:
                _err(
                    errors,
                    E.OBSERVATION_SPEAKER_UNKNOWN,
                    _join(path, "speaker.person_id"),
                    "Registry-matched speaker person_id is not in the episode or source person list.",
                    value=person_id,
                )
            elif person is not None and isinstance(display_name, str) and display_name != person.get("name"):
                _err(
                    errors,
                    E.OBSERVATION_SPEAKER_UNKNOWN,
                    _join(path, "speaker.display_name"),
                    "Speaker display_name does not match the registry person name.",
                    expected=person.get("name"),
                    actual=display_name,
                )
        elif attribution == "transcript_confirmed":
            confirmed = {str(item) for item in (transcript_confirmed_speaker_ids or [])}
            if not isinstance(person_id, str) or not person_id or person_id not in confirmed:
                _err(
                    errors,
                    E.OBSERVATION_SPEAKER_NOT_TRANSCRIPT_CHECKED,
                    _join(path, "speaker"),
                    "transcript_confirmed speaker requires a passed transcript-confirmed speaker identity; valid JSON alone does not confirm a speaker.",
                )
        elif attribution == "unconfirmed":
            if not (
                review_status == "draft"
                and publication_status in {"draft", "withheld"}
                and publication_eligibility == "ineligible"
            ):
                _err(
                    errors,
                    E.OBSERVATION_SPEAKER_UNCONFIRMED_NOT_ALLOWED,
                    _join(path, "speaker.attribution_status"),
                    "An unconfirmed speaker is allowed only in a draft, ineligible, non-public record.",
                )

    # Speaker argument and locators.
    argument = observation.get("speaker_argument")
    locator_ids: set[str] = set()
    anchor_status = observation.get("anchor_status")
    unanchored = anchor_status == "withheld_no_supported_passage"
    general_research = anchor_status == "general_research"
    if not isinstance(argument, Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "speaker_argument"), "speaker_argument must be an object.")
        locators: list[Any] = []
    else:
        if not _nonempty_str(argument.get("summary")):
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "speaker_argument.summary"), "speaker_argument.summary is required.")
        locators = argument.get("source_locators")
        if not isinstance(locators, list):
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "speaker_argument.source_locators"), "source_locators must be an array.")
            locators = []
    if not locators and not unanchored and not general_research:
        _err(
            errors,
            E.LOCATOR_MISSING,
            _join(path, "speaker_argument.source_locators"),
            "At least one source locator is required for an observation.",
        )
    if quotation_granted is None:
        quotation_granted = (
            rights_map.get("quotation") == "granted" or _source_quotation_decision(resolved_source) == "granted"
        )
    if max_quotation_words is None:
        transcript_policy = (
            resolved_source.get("transcript")
            if isinstance(resolved_source, Mapping) and isinstance(resolved_source.get("transcript"), Mapping)
            else {}
        )
        configured = transcript_policy.get("max_quotation_words")
        max_quotation_words = configured if isinstance(configured, int) else 0
    if page_count is None and isinstance(resolved_episode, Mapping):
        transcript = resolved_episode.get("transcript") if isinstance(resolved_episode.get("transcript"), Mapping) else {}
        configured_pages = transcript.get("page_count")
        page_count = configured_pages if isinstance(configured_pages, int) else None

    for index, locator in enumerate(locators):
        _validate_locator(
            locator,
            path=_join(path, f"speaker_argument.source_locators[{index}]"),
            errors=errors,
            source=resolved_source,
            episode=resolved_episode,
            public=False,
            quotation_granted=quotation_granted,
            max_quotation_words=max_quotation_words,
            page_count=page_count,
            compatibility=compatibility_source,
        )
        if isinstance(locator, Mapping) and isinstance(locator.get("locator_id"), str):
            locator_id = locator["locator_id"]
            if locator_id in locator_ids:
                _err(errors, E.ID_DUPLICATE, _join(path, f"speaker_argument.source_locators[{index}].locator_id"), "Duplicate locator_id.", value=locator_id)
            locator_ids.add(locator_id)

    # Scripture relationships and arrays.
    _validate_scripture_structure(
        observation,
        path=path,
        errors=errors,
        public=False,
        locator_ids=locator_ids,
    )
    relationships = observation.get("scripture_relationships")
    primary_refs = observation.get("primary_scripture_references")
    related_refs = observation.get("related_scripture_references")
    if isinstance(relationships, list) and not relationships:
        if unanchored:
            if not (
                review_status == "draft"
                and publication_status == "withheld"
                and publication_eligibility == "ineligible"
                and not primary_refs
                and not related_refs
            ):
                _err(
                    errors,
                    E.OBSERVATION_UNANCHORED_DRAFT_INVALID,
                    path,
                    "withheld_no_supported_passage must remain a draft, withheld, ineligible record without Scripture relationships.",
                )
        elif general_research:
            if not (
                review_status == "draft"
                and publication_status in {"draft", "withheld"}
                and publication_eligibility == "ineligible"
            ):
                _err(
                    errors,
                    E.OBSERVATION_UNANCHORED_DRAFT_INVALID,
                    path,
                    "general_research records must remain draft, non-public records.",
                )
        else:
            _err(
                errors,
                E.SCRIPTURE_ANCHOR_REQUIRED,
                _join(path, "scripture_relationships"),
                "An anchored observation requires at least one Scripture relationship.",
            )
    if unanchored and (
        primary_refs or related_refs or (isinstance(relationships, list) and bool(relationships))
        or review_status != "draft" or publication_status != "withheld" or publication_eligibility != "ineligible"
    ):
        if not any(error.get("code") == E.OBSERVATION_UNANCHORED_DRAFT_INVALID for error in errors):
            _err(
                errors,
                E.OBSERVATION_UNANCHORED_DRAFT_INVALID,
                path,
                "withheld_no_supported_passage must remain a draft, withheld, ineligible record without Scripture relationships.",
            )

    # Optional potential research trail relationships. These are draft
    # candidates only and never create or publish trail records.
    trail_relationships = observation.get("research_trail_relationships")
    if trail_relationships is not None:
        if not isinstance(trail_relationships, list):
            _err(errors, E.TRAIL_RELATIONSHIP_INVALID, _join(path, "research_trail_relationships"), "research_trail_relationships must be an array.")
        else:
            seen_candidates: set[str] = set()
            for index, candidate in enumerate(trail_relationships):
                candidate_path = _join(path, f"research_trail_relationships[{index}]")
                if not isinstance(candidate, Mapping):
                    _err(errors, E.TRAIL_RELATIONSHIP_INVALID, candidate_path, "Trail relationship candidate must be an object.")
                    continue
                candidate_id = candidate.get("candidate_id")
                if not _nonempty_str(candidate_id):
                    _err(errors, E.TRAIL_RELATIONSHIP_INVALID, _join(candidate_path, "candidate_id"), "candidate_id is required.")
                elif candidate_id in seen_candidates:
                    _err(errors, E.TRAIL_RELATIONSHIP_INVALID, _join(candidate_path, "candidate_id"), "Duplicate candidate_id.", value=candidate_id)
                else:
                    seen_candidates.add(str(candidate_id))
                for required_field in ("title", "relationship_summary"):
                    if not _nonempty_str(candidate.get(required_field)):
                        _err(errors, E.TRAIL_RELATIONSHIP_INVALID, _join(candidate_path, required_field), f"{required_field} is required.")
                basis = candidate.get("relationship_basis")
                if basis not in RELATIONSHIP_BASES:
                    _err(errors, E.TRAIL_RELATIONSHIP_INVALID, _join(candidate_path, "relationship_basis"), "relationship_basis must be explicit or inferred.")
                status = candidate.get("status", "candidate")
                if status != "candidate":
                    _err(errors, E.TRAIL_RELATIONSHIP_INVALID, _join(candidate_path, "status"), "Trail relationship status must remain candidate.")
                related_id = candidate.get("related_observation_id")
                if related_id is not None and not isinstance(related_id, str):
                    _err(errors, E.TRAIL_RELATIONSHIP_INVALID, _join(candidate_path, "related_observation_id"), "related_observation_id must be a string or null.")
                locator_id = candidate.get("basis_locator_id")
                if locator_id is not None:
                    if not isinstance(locator_id, str):
                        _err(errors, E.FIELD_TYPE_INVALID, _join(candidate_path, "basis_locator_id"), "basis_locator_id must be a string or null.")
                    elif locator_ids and locator_id not in locator_ids:
                        _err(errors, E.LOCATOR_ID_UNKNOWN, _join(candidate_path, "basis_locator_id"), "Unknown source_locator_id.", value=locator_id)

    # Subjects and classifications.
    subjects = observation.get("research_subjects")
    if not isinstance(subjects, list) or not subjects:
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "research_subjects"), "research_subjects must be a non-empty array.")
    else:
        seen_subjects: set[str] = set()
        for index, subject in enumerate(subjects):
            if subject not in SUBJECT_LABELS:
                _err(
                    errors,
                    E.OBSERVATION_SUBJECT_UNKNOWN,
                    _join(path, f"research_subjects[{index}]"),
                    "research_subjects must use shared research_subjects.py subject IDs.",
                    value=subject,
                )
            elif subject in seen_subjects:
                _err(errors, E.FIELD_VALUE_INVALID, _join(path, f"research_subjects[{index}]"), "Duplicate research subject.", value=subject)
            seen_subjects.add(subject)
    classifications = observation.get("evidence_classifications")
    if not isinstance(classifications, list) or not classifications:
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "evidence_classifications"), "evidence_classifications must be a non-empty array.")
    else:
        seen_classes: set[str] = set()
        for index, classification in enumerate(classifications):
            if classification not in EVIDENCE_CLASSIFICATIONS:
                _err(
                    errors,
                    E.OBSERVATION_EVIDENCE_CLASSIFICATION_INVALID,
                    _join(path, f"evidence_classifications[{index}]"),
                    "Invalid evidence_classification enum.",
                    value=classification,
                )
            elif classification in seen_classes:
                _err(errors, E.FIELD_VALUE_INVALID, _join(path, f"evidence_classifications[{index}]"), "Duplicate evidence classification.")
            seen_classes.add(classification)

    # Original-language observations.
    original_language = observation.get("original_language_observations")
    if not isinstance(original_language, list):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "original_language_observations"), "original_language_observations must be an array.")
    else:
        for index, entry in enumerate(original_language):
            entry_path = _join(path, f"original_language_observations[{index}]")
            if not isinstance(entry, Mapping):
                _err(errors, E.OBSERVATION_ORIGINAL_LANGUAGE_INVALID, entry_path, "Entry must be an object.")
                continue
            if entry.get("language") not in ORIGINAL_LANGUAGES:
                _err(errors, E.OBSERVATION_ORIGINAL_LANGUAGE_INVALID, _join(entry_path, "language"), "Invalid original language.", value=entry.get("language"))
            if not _nonempty_str(entry.get("observation")):
                _err(errors, E.OBSERVATION_ORIGINAL_LANGUAGE_INVALID, _join(entry_path, "observation"), "observation text is required.")
            for optional in ("term", "qualification"):
                if entry.get(optional) is not None and not isinstance(entry.get(optional), str):
                    _err(errors, E.OBSERVATION_ORIGINAL_LANGUAGE_INVALID, _join(entry_path, optional), f"{optional} must be a string.")
            locator_id = entry.get("source_locator_id")
            if locator_id is not None and (not isinstance(locator_id, str) or (locator_ids and locator_id not in locator_ids)):
                _err(errors, E.LOCATOR_ID_UNKNOWN, _join(entry_path, "source_locator_id"), "Unknown source_locator_id.", value=locator_id)

    qualifications = observation.get("interpretive_qualifications")
    if not isinstance(qualifications, list) or any(not isinstance(item, str) for item in qualifications):
        _err(errors, E.OBSERVATION_QUALIFICATION_INVALID, _join(path, "interpretive_qualifications"), "interpretive_qualifications must be an array of strings.")

    competing = observation.get("competing_interpretations")
    if not isinstance(competing, list):
        _err(errors, E.OBSERVATION_COMPETING_INTERPRETATION_INVALID, _join(path, "competing_interpretations"), "competing_interpretations must be an array.")
    else:
        for index, entry in enumerate(competing):
            entry_path = _join(path, f"competing_interpretations[{index}]")
            if not isinstance(entry, Mapping):
                _err(errors, E.OBSERVATION_COMPETING_INTERPRETATION_INVALID, entry_path, "Entry must be an object.")
                continue
            if not _nonempty_str(entry.get("position")):
                _err(errors, E.OBSERVATION_COMPETING_INTERPRETATION_INVALID, _join(entry_path, "position"), "position is required.")
            for optional in ("advocate_or_tradition", "speaker_assessment"):
                if entry.get(optional) is not None and not isinstance(entry.get(optional), str):
                    _err(errors, E.OBSERVATION_COMPETING_INTERPRETATION_INVALID, _join(entry_path, optional), f"{optional} must be a string or null.")
            locator_id = entry.get("basis_locator_id")
            if locator_id is not None and (not isinstance(locator_id, str) or (locator_ids and locator_id not in locator_ids)):
                _err(errors, E.LOCATOR_ID_UNKNOWN, _join(entry_path, "basis_locator_id"), "Unknown basis_locator_id.", value=locator_id)

    verified_evidence = observation.get("verified_evidence")
    if not isinstance(verified_evidence, list):
        _err(errors, E.OBSERVATION_VERIFIED_EVIDENCE_INVALID, _join(path, "verified_evidence"), "verified_evidence must be an array.")
    else:
        for index, entry in enumerate(verified_evidence):
            entry_path = _join(path, f"verified_evidence[{index}]")
            if not isinstance(entry, Mapping):
                _err(errors, E.OBSERVATION_VERIFIED_EVIDENCE_INVALID, entry_path, "Entry must be an object.")
                continue
            if not _nonempty_str(entry.get("statement")):
                _err(errors, E.OBSERVATION_VERIFIED_EVIDENCE_INVALID, _join(entry_path, "statement"), "statement is required.")
            status = entry.get("verification_status")
            if status not in VERIFICATION_STATUSES:
                _err(errors, E.OBSERVATION_VERIFIED_EVIDENCE_INVALID, _join(entry_path, "verification_status"), "Invalid verification_status.", value=status)
            sources = entry.get("verification_sources")
            if not isinstance(sources, list) or any(not isinstance(item, str) for item in sources):
                _err(errors, E.OBSERVATION_VERIFIED_EVIDENCE_INVALID, _join(entry_path, "verification_sources"), "verification_sources must be an array of strings.")
                sources = []
            if status in {"verified", "partially_verified"} and not [item for item in sources if item.strip()]:
                _err(
                    errors,
                    E.OBSERVATION_VERIFIED_EVIDENCE_SOURCES_REQUIRED,
                    _join(entry_path, "verification_sources"),
                    "Verified evidence must cite the verification sources actually inspected.",
                )
            for optional in ("basis_locator_id",):
                locator_id = entry.get(optional)
                if locator_id is not None and (not isinstance(locator_id, str) or (locator_ids and locator_id not in locator_ids)):
                    _err(errors, E.LOCATOR_ID_UNKNOWN, _join(entry_path, optional), "Unknown locator id.", value=locator_id)

    ai_assisted = observation.get("ai_assisted")
    if not isinstance(ai_assisted, bool):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "ai_assisted"), "ai_assisted must be a boolean.")
    elif ai_assisted:
        disclosure = observation.get("ai_disclosure")
        if not _nonempty_str(disclosure):
            _err(errors, E.OBSERVATION_AI_DISCLOSURE_REQUIRED, _join(path, "ai_disclosure"), "ai_assisted true requires a non-empty ai_disclosure.")
        else:
            folded = disclosure.casefold()
            if "ai-assisted" not in folded and "ai assisted" not in folded:
                _err(
                    errors,
                    E.OBSERVATION_AI_DISCLOSURE_INVALID,
                    _join(path, "ai_disclosure"),
                    "AI-assisted disclosure must state that the record is AI-assisted.",
                )
            if review_status != "reviewed" and "not formally reviewed" not in folded:
                _err(
                    errors,
                    E.OBSERVATION_AI_DISCLOSURE_INVALID,
                    _join(path, "ai_disclosure"),
                    "Unreviewed AI-assisted disclosure must state that the record is not formally reviewed scholarship.",
                )
    elif observation.get("ai_disclosure") is not None and not isinstance(observation.get("ai_disclosure"), str):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "ai_disclosure"), "ai_disclosure must be a string.")

    # Review, eligibility, publication, and rights gates.
    reviewed_by = observation.get("reviewed_by")
    reviewed_at = observation.get("reviewed_at")
    if review_status == "reviewed":
        if not _nonempty_str(reviewed_by):
            _err(errors, E.OBSERVATION_REVIEWER_REQUIRED, _join(path, "reviewed_by"), "Reviewed records require reviewer identity.")
        if not _valid_iso_date(reviewed_at):
            _err(errors, E.OBSERVATION_REVIEWER_REQUIRED, _join(path, "reviewed_at"), "Reviewed records require reviewed_at date.")
    elif reviewed_at is not None and not _valid_iso_date(reviewed_at):
        _err(errors, E.DATE_INVALID, _join(path, "reviewed_at"), "reviewed_at must be a real ISO date.")
    if publication_eligibility == "eligible" and review_status != "reviewed":
        _err(
            errors,
            E.OBSERVATION_ELIGIBILITY_REQUIRES_REVIEW,
            _join(path, "publication_eligibility"),
            "publication_eligibility eligible requires review_status reviewed.",
        )
    if publication_status == "eligible":
        if review_status != "reviewed" or publication_eligibility != "eligible":
            _err(
                errors,
                E.OBSERVATION_ELIGIBILITY_REQUIRES_REVIEW,
                _join(path, "publication_status"),
                "publication_status eligible requires reviewed status and eligible publication_eligibility.",
            )
    if publication_status in PUBLIC_PUBLICATION_STATUSES:
        if rights_map.get("publication") != "granted":
            _err(
                errors,
                E.OBSERVATION_PUBLICATION_RIGHTS_REQUIRED,
                _join(path, "rights.publication"),
                "A public record requires a granted publication rights decision.",
                publication_status=publication_status,
            )
        if resolved_source is not None:
            allowed = _source_allowed_channels(resolved_source)
            if allowed and publication_status not in allowed:
                _err(
                    errors,
                    E.OBSERVATION_PUBLICATION_POLICY_BLOCKED,
                    _join(path, "publication_status"),
                    "Publication channel is not allowed by the source publication policy.",
                    channel=publication_status,
                    allowed_channels=sorted(allowed),
                )

    provenance = observation.get("provenance")
    if not isinstance(provenance, Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, _join(path, "provenance"), "provenance must be an object.")
    else:
        registry_revision = provenance.get("source_registry_revision")
        if not _is_int(registry_revision) or registry_revision < 1:
            _err(errors, E.FIELD_VALUE_INVALID, _join(path, "provenance.source_registry_revision"), "source_registry_revision must be a positive integer.")
        for field in ("source_record_sha256", "transcript_sha256", "proposal_sha256"):
            value = provenance.get(field)
            if value is None and compatibility_source and field in {"transcript_sha256", "proposal_sha256"}:
                continue
            if not is_hex64(value):
                _err(
                    errors,
                    E.FINGERPRINT_INVALID,
                    _join(path, f"provenance.{field}"),
                    f"provenance.{field} must be 64 lowercase hex characters.",
                )
        if not _nonempty_str(provenance.get("normalization_engine_version")):
            _err(errors, E.FIELD_TYPE_INVALID, _join(path, "provenance.normalization_engine_version"), "normalization_engine_version is required.")
        if expected_proposal_sha256 is not None and provenance.get("proposal_sha256") != expected_proposal_sha256:
            _err(
                errors,
                E.PROPOSAL_HASH_MISMATCH,
                _join(path, "provenance.proposal_sha256"),
                "Observation provenance proposal_sha256 does not match the canonical proposal hash.",
                expected=expected_proposal_sha256,
                actual=provenance.get("proposal_sha256"),
            )

    revision = observation.get("revision")
    if not _is_int(revision) or revision < 1:
        _err(errors, E.FIELD_VALUE_INVALID, _join(path, "revision"), "revision must be a positive integer.")

    if transcript_words is not None:
        for text_path, text in _observation_texts_for_overlap(observation):
            if find_verbatim_overlap_hits(text, transcript_words, window_words=verbatim_window_words):
                _err(
                    errors,
                    E.OBSERVATION_VERBATIM_OVERLAP,
                    _join(path, text_path),
                    "Text matches a verbatim transcript window beyond the configured threshold.",
                    window_words=verbatim_window_words,
                )
    return errors


# ---------------------------------------------------------------------------
# Proposal envelope and public artifacts


def validate_proposal(
    proposal: Mapping[str, Any],
    *,
    registry: Any = None,
    assignment: Mapping[str, Any] | None = None,
    prompt_bytes: bytes | None = None,
    proposal_bytes: bytes | None = None,
    source: Mapping[str, Any] | None = None,
    episode: Mapping[str, Any] | None = None,
    transcript_words: list[str] | None = None,
    transcript_confirmed_speaker_ids: Iterable[str] | None = None,
    page_count: int | None = None,
    base_dir: Path = ROOT,
) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    if not isinstance(proposal, Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, "proposal", "Proposal envelope must be an object.")
        return errors
    if proposal.get("schema_version") != SCHEMA_VERSION:
        _err(errors, E.SCHEMA_VERSION_UNSUPPORTED, "schema_version", f"Proposal schema_version must be '{SCHEMA_VERSION}'.")
    required = (
        "proposal_id", "job_id", "source_id", "episode_id", "prompt_sha256",
        "input_fingerprint", "session", "proposed_at", "observations",
    )
    for field in required:
        if field not in proposal:
            _err(errors, E.FIELD_MISSING, field, f"Required proposal field '{field}' is missing.")
    proposal_id = proposal.get("proposal_id")
    job_id = proposal.get("job_id")
    source_id = proposal.get("source_id")
    episode_id = proposal.get("episode_id")
    if not _nonempty_str(job_id):
        _err(errors, E.FIELD_TYPE_INVALID, "job_id", "job_id must be a non-empty string.")
    if not isinstance(proposal_id, str) or not is_valid_proposal_id(proposal_id, str(source_id or ""), str(job_id or "")):
        _err(errors, E.ID_FORMAT_INVALID, "proposal_id", "proposal_id must use <source_id>:prop:<job_id>:<episode_id>:<hash8>.")
    if not is_hex64(proposal.get("prompt_sha256")):
        _err(errors, E.FINGERPRINT_INVALID, "prompt_sha256", "prompt_sha256 must be 64 lowercase hex characters.")
    if not is_hex64(proposal.get("input_fingerprint")):
        _err(errors, E.FINGERPRINT_INVALID, "input_fingerprint", "input_fingerprint must be 64 lowercase hex characters.")
    if not _valid_iso_timestamp(proposal.get("proposed_at")):
        _err(errors, E.DATE_INVALID, "proposed_at", "proposed_at must be an ISO timestamp with timezone.")

    session = proposal.get("session")
    if not isinstance(session, Mapping):
        _err(errors, E.PROPOSAL_SESSION_INVALID, "session", "session must be an object.")
    else:
        if not _nonempty_str(session.get("worker_adapter")):
            _err(errors, E.PROPOSAL_SESSION_INVALID, "session.worker_adapter", "worker_adapter is required.")
        if session.get("session_id") is not None and not _nonempty_str(session.get("session_id")):
            _err(errors, E.PROPOSAL_SESSION_INVALID, "session.session_id", "session_id must be a non-empty string when present.")
        if session.get("model_label") is not None and not isinstance(session.get("model_label"), str):
            _err(errors, E.PROPOSAL_SESSION_INVALID, "session.model_label", "model_label must be a string.")
        if session.get("budget_minutes") is not None and (not _is_int(session.get("budget_minutes")) or session.get("budget_minutes") <= 0):
            _err(errors, E.PROPOSAL_SESSION_INVALID, "session.budget_minutes", "budget_minutes must be a positive integer.")
        for field in ("started_at", "ended_at"):
            if session.get(field) is not None and not _valid_iso_timestamp(session.get(field)):
                _err(errors, E.DATE_INVALID, f"session.{field}", f"session.{field} must be an ISO timestamp with timezone.")

    # Assignment checks (queue scope).
    if assignment is not None:
        for field in ("job_id", "source_id", "episode_id", "input_fingerprint"):
            if field in assignment and proposal.get(field) != assignment.get(field):
                _err(
                    errors,
                    E.PROPOSAL_ASSIGNMENT_MISMATCH,
                    field,
                    f"Proposal {field} does not match the queue assignment.",
                    expected=assignment.get(field),
                    actual=proposal.get(field),
                )
        assigned_episodes = assignment.get("episode_ids")
        if isinstance(assigned_episodes, list) and proposal.get("episode_id") not in assigned_episodes:
            _err(
                errors,
                E.PROPOSAL_EPISODE_OUT_OF_SCOPE,
                "episode_id",
                "Proposal episode_id is outside the assigned job scope.",
                value=proposal.get("episode_id"),
            )
        if "prompt_sha256" in assignment and proposal.get("prompt_sha256") != assignment.get("prompt_sha256"):
            _err(
                errors,
                E.PROPOSAL_PROMPT_HASH_MISMATCH,
                "prompt_sha256",
                "Proposal prompt_sha256 does not match the assigned prompt hash.",
            )
    if prompt_bytes is not None and proposal.get("prompt_sha256") != prompt_fingerprint(prompt_bytes):
        _err(
            errors,
            E.PROPOSAL_PROMPT_HASH_MISMATCH,
            "prompt_sha256",
            "Proposal prompt_sha256 does not match the prompt file bytes.",
        )
    computed_proposal_hash = proposal_fingerprint(proposal)
    if proposal.get("proposal_sha256") is not None and proposal.get("proposal_sha256") != computed_proposal_hash:
        _err(
            errors,
            E.PROPOSAL_HASH_MISMATCH,
            "proposal_sha256",
            "Proposal proposal_sha256 does not match the canonical proposal hash.",
            expected=computed_proposal_hash,
        )
    if proposal_bytes is not None:
        try:
            parsed_bytes = json.loads(proposal_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            _err(errors, E.PROPOSAL_FILE_INVALID, "proposal_file", "Proposal file is not complete valid JSON.")
        else:
            if not isinstance(parsed_bytes, Mapping):
                _err(errors, E.PROPOSAL_FILE_INVALID, "proposal_file", "Proposal file must contain a JSON object.")
            elif proposal_fingerprint(parsed_bytes) != computed_proposal_hash:
                _err(
                    errors,
                    E.PROPOSAL_HASH_MISMATCH,
                    "proposal_file",
                    "Proposal file content does not match the validated envelope hash.",
                )

    # Worker proposals are draft research only. They cannot grant editorial
    # review, rights, or publication authorization; only human review actions can.
    proposal_forbidden = sorted(
        key
        for key in proposal
        if str(key).lower() in {
            "review_decision", "reviewed_by", "reviewed_at", "editorial_decision",
            "rights_decision", "rights_decisions", "publication_decision", "approved_by",
        }
    )
    if proposal_forbidden:
        _err(
            errors,
            E.PROPOSAL_AUTHORIZATION_FORBIDDEN,
            "proposal",
            "Worker proposals cannot include review, rights, or publication authorization fields.",
            fields=proposal_forbidden,
        )
    observations = proposal.get("observations")
    if not isinstance(observations, list):
        _err(errors, E.FIELD_TYPE_INVALID, "observations", "observations must be an array.")
        observations = []
    non_research_reason = proposal.get("non_research_reason")
    if not observations and not _nonempty_str(non_research_reason):
        _err(
            errors,
            E.PROPOSAL_EMPTY_REQUIRES_REASON,
            "non_research_reason",
            "An empty observations array requires non_research_reason.",
        )
    if non_research_reason is not None and not isinstance(non_research_reason, str):
        _err(errors, E.FIELD_TYPE_INVALID, "non_research_reason", "non_research_reason must be a string or null.")
    if proposal.get("episode_coverage_notes") is not None and not isinstance(proposal.get("episode_coverage_notes"), str):
        _err(errors, E.FIELD_TYPE_INVALID, "episode_coverage_notes", "episode_coverage_notes must be a string.")
    chunk_coverage = proposal.get("chunk_coverage")
    if chunk_coverage is not None:
        if not isinstance(chunk_coverage, list):
            _err(errors, E.PROPOSAL_CHUNK_COVERAGE_INVALID, "chunk_coverage", "chunk_coverage must be an array.")
        else:
            seen_coverage_indices: set[int] = set()
            for index, entry in enumerate(chunk_coverage):
                entry_path = f"chunk_coverage[{index}]"
                if not isinstance(entry, Mapping):
                    _err(errors, E.PROPOSAL_CHUNK_COVERAGE_INVALID, entry_path, "Chunk coverage entry must be an object.")
                    continue
                chunk_index = entry.get("chunk_index")
                if not _is_int(chunk_index) or chunk_index < 0:
                    _err(errors, E.PROPOSAL_CHUNK_COVERAGE_INVALID, _join(entry_path, "chunk_index"), "chunk_index must be a non-negative integer.")
                elif chunk_index in seen_coverage_indices:
                    _err(errors, E.PROPOSAL_CHUNK_COVERAGE_DUPLICATE, _join(entry_path, "chunk_index"), "Duplicate chunk coverage entry.", chunk_index=chunk_index)
                else:
                    seen_coverage_indices.add(int(chunk_index))
                if not isinstance(entry.get("complete"), bool):
                    _err(errors, E.PROPOSAL_CHUNK_COVERAGE_INVALID, _join(entry_path, "complete"), "complete must be a boolean.")
                for field_name in ("char_start", "char_end"):
                    value = entry.get(field_name)
                    if value is not None and (not _is_int(value) or value < 0):
                        _err(errors, E.PROPOSAL_CHUNK_COVERAGE_INVALID, _join(entry_path, field_name), f"{field_name} must be a non-negative integer or null.")
                if _is_int(entry.get("char_start")) and _is_int(entry.get("char_end")) and entry["char_end"] < entry["char_start"]:
                    _err(errors, E.LOCATOR_END_BEFORE_START, _join(entry_path, "char_end"), "char_end must be >= char_start.")
                for field_name in ("paragraph_start", "paragraph_end"):
                    value = entry.get(field_name)
                    if value is not None and (not _is_int(value) or value < 1):
                        _err(errors, E.PROPOSAL_CHUNK_COVERAGE_INVALID, _join(entry_path, field_name), f"{field_name} must be a positive integer or null.")
                if _is_int(entry.get("paragraph_start")) and _is_int(entry.get("paragraph_end")) and entry["paragraph_end"] < entry["paragraph_start"]:
                    _err(errors, E.LOCATOR_END_BEFORE_START, _join(entry_path, "paragraph_end"), "paragraph_end must be >= paragraph_start.")

    if source is None and registry is not None and isinstance(source_id, str):
        source = find_source(registry, source_id)
    resolved_source = source
    if resolved_source is None:
        _err(errors, E.OBSERVATION_SOURCE_UNKNOWN, "source_id", "Proposal source_id does not exist in the source registry.", value=source_id)
    if episode is None and resolved_source is not None and isinstance(episode_id, str):
        episode = find_episode_in_source(resolved_source, episode_id, base_dir=base_dir)
    if episode is None:
        _err(errors, E.OBSERVATION_EPISODE_UNKNOWN, "episode_id", "Proposal episode_id does not exist for this source.", value=episode_id)

    seen_observation_ids: set[str] = set()
    for index, observation in enumerate(observations):
        obs_path = f"observations[{index}]"
        if not isinstance(observation, Mapping):
            _err(errors, E.FIELD_TYPE_INVALID, obs_path, "Observation must be an object.")
            continue
        observation_id = observation.get("observation_id")
        if isinstance(observation_id, str):
            if observation_id in seen_observation_ids:
                _err(errors, E.PROPOSAL_DUPLICATE_OBSERVATION_ID, _join(obs_path, "observation_id"), "Duplicate observation_id in proposal.", value=observation_id)
            seen_observation_ids.add(observation_id)
        if observation.get("source_id") != source_id or observation.get("episode_id") != episode_id:
            _err(
                errors,
                E.PROPOSAL_OBSERVATION_SCOPE_MISMATCH,
                obs_path,
                "Observation source_id and episode_id must match the proposal scope.",
            )
        if assignment is not None and isinstance(assignment.get("episode_ids"), list) and observation.get("episode_id") not in assignment["episode_ids"]:
            _err(
                errors,
                E.PROPOSAL_EPISODE_OUT_OF_SCOPE,
                _join(obs_path, "episode_id"),
                "Observation episode_id is outside the assigned job scope.",
                value=observation.get("episode_id"),
            )
        forbidden_fields = sorted(
            key
            for key in observation
            if str(key).lower() in {
                "decision", "decision_id", "review_decision", "reviewed_by", "reviewed_at",
                "reviewer_id", "approved_by", "approval", "rights_decision", "publication_decision",
            }
            or "decision" in str(key).lower()
        )
        if forbidden_fields:
            _err(
                errors,
                E.PROPOSAL_AUTHORIZATION_FORBIDDEN,
                _join(obs_path, "authorization"),
                "Worker proposals cannot include review, rights, or publication authorization fields.",
                fields=forbidden_fields,
            )
        if (
            observation.get("review_status") not in {None, "draft"}
            or observation.get("editorial_disposition") not in {None, "pending"}
            or observation.get("publication_status") not in {None, "draft", "withheld"}
            or observation.get("publication_eligibility") not in {None, "ineligible"}
        ):
            _err(
                errors,
                E.PROPOSAL_AUTHORIZATION_FORBIDDEN,
                _join(obs_path, "authorization"),
                "Worker proposals must remain draft, pending, and ineligible for publication.",
            )
        errors.extend(validate_observation(
            observation,
            source=resolved_source,
            episode=episode,
            path=obs_path,
            transcript_words=transcript_words,
            transcript_confirmed_speaker_ids=transcript_confirmed_speaker_ids,
            page_count=page_count,
            expected_proposal_sha256=computed_proposal_hash,
            compatibility=bool(resolved_source and _is_legacy_archive_source(resolved_source)),
            base_dir=base_dir,
        ))
    return errors


def _scan_forbidden_public_fields(value: Any, *, path: str, errors: list[dict[str, Any]]) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            item_path = _join(path, str(key))
            if key in PUBLIC_FORBIDDEN_KEYS:
                _err(errors, E.PUBLIC_FORBIDDEN_FIELD, item_path, "Forbidden private or transcript field in a public artifact.", field=key)
            _scan_forbidden_public_fields(item, path=item_path, errors=errors)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _scan_forbidden_public_fields(item, path=_join(path, f"[{index}]"), errors=errors)


def validate_public_artifact(
    artifact: Mapping[str, Any],
    *,
    source: Mapping[str, Any] | None = None,
    registry: Any = None,
) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    if not isinstance(artifact, Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, "public_artifact", "Public artifact must be an object.")
        return errors
    if artifact.get("schema_version") != SCHEMA_VERSION:
        _err(errors, E.SCHEMA_VERSION_UNSUPPORTED, "schema_version", f"Public artifact schema_version must be '{SCHEMA_VERSION}'.")
    source_block = artifact.get("source")
    if not isinstance(source_block, Mapping):
        _err(errors, E.FIELD_TYPE_INVALID, "source", "source must be an object.")
        source_block = {}
    for field in ("source_id", "name", "attribution", "rights_statement"):
        if not _nonempty_str(source_block.get(field)):
            _err(errors, E.FIELD_MISSING, f"source.{field}", f"source.{field} is required.")
    if source is None and registry is not None and isinstance(source_block.get("source_id"), str):
        source = find_source(registry, source_block["source_id"])
    if source is not None and source_block.get("source_id") != source.get("source_id"):
        _err(errors, E.OBSERVATION_SOURCE_UNKNOWN, "source.source_id", "Public artifact source_id does not match source context.")
    dataset = artifact.get("dataset")
    if not isinstance(dataset, Mapping):
        _err(errors, E.PUBLIC_DATASET_INVALID, "dataset", "dataset must be an object.")
    else:
        if not _is_int(dataset.get("registry_revision")) or dataset.get("registry_revision") < 1:
            _err(errors, E.PUBLIC_DATASET_INVALID, "dataset.registry_revision", "registry_revision must be a positive integer.")
        for field in ("source_artifact_version", "builder_version"):
            if not _nonempty_str(dataset.get(field)):
                _err(errors, E.PUBLIC_DATASET_INVALID, f"dataset.{field}", f"dataset.{field} is required.")

    observations = artifact.get("observations")
    if not isinstance(observations, list):
        _err(errors, E.FIELD_TYPE_INVALID, "observations", "observations must be an array.")
        observations = []
    for index, observation in enumerate(observations):
        obs_path = f"observations[{index}]"
        if not isinstance(observation, Mapping):
            _err(errors, E.FIELD_TYPE_INVALID, obs_path, "Observation must be an object.")
            continue
        required = (
            "observation_id", "episode_id", "episode_title", "speaker", "observation",
            "speaker_argument_summary", "evidence_boundary_note", "primary_scripture_references",
            "related_scripture_references", "scripture_relationships", "research_subjects",
            "evidence_classifications", "interpretive_qualifications",
            "competing_interpretations", "original_language_observations",
            "official_source_url", "source_locators", "ai_assisted", "publication_status",
            "review_label", "rights_statement", "provenance",
        )
        for field in required:
            if field not in observation:
                _err(errors, E.FIELD_MISSING, _join(obs_path, field), f"Required public observation field '{field}' is missing.")
        for field in ("observation", "speaker_argument_summary", "evidence_boundary_note", "episode_title", "review_label", "rights_statement"):
            if not _nonempty_str(observation.get(field)):
                _err(errors, E.FIELD_TYPE_INVALID, _join(obs_path, field), f"{field} must be a non-empty string.")
        speaker = observation.get("speaker")
        if not isinstance(speaker, Mapping):
            _err(errors, E.FIELD_TYPE_INVALID, _join(obs_path, "speaker"), "speaker must be an object.")
        else:
            if not _nonempty_str(speaker.get("display_name")):
                _err(errors, E.FIELD_TYPE_INVALID, _join(obs_path, "speaker.display_name"), "speaker.display_name is required.")
            if speaker.get("role") not in SPEAKER_ROLES:
                _err(errors, E.FIELD_VALUE_INVALID, _join(obs_path, "speaker.role"), "Invalid speaker role.")
        _check_url(
            errors,
            observation.get("official_source_url"),
            path=_join(obs_path, "official_source_url"),
            allowed_hosts=_official_hosts(source) or None,
        )
        locators = observation.get("source_locators")
        if not isinstance(locators, list) or not locators:
            _err(errors, E.LOCATOR_MISSING, _join(obs_path, "source_locators"), "Public observation requires at least one source locator.")
        else:
            for locator_index, locator in enumerate(locators):
                _validate_locator(
                    locator,
                    path=_join(obs_path, f"source_locators[{locator_index}]"),
                    errors=errors,
                    source=source,
                    public=True,
                )
        _validate_scripture_structure(observation, path=obs_path, errors=errors, public=True)
        subjects = observation.get("research_subjects")
        if not isinstance(subjects, list) or any(subject not in SUBJECT_LABELS for subject in subjects):
            _err(errors, E.OBSERVATION_SUBJECT_UNKNOWN, _join(obs_path, "research_subjects"), "Public research_subjects must use shared subject IDs.")
        classifications = observation.get("evidence_classifications")
        if not isinstance(classifications, list) or not classifications or any(item not in EVIDENCE_CLASSIFICATIONS for item in classifications):
            _err(
                errors,
                E.OBSERVATION_EVIDENCE_CLASSIFICATION_INVALID,
                _join(obs_path, "evidence_classifications"),
                "Public evidence_classifications must use allowed values.",
            )
        if not isinstance(observation.get("interpretive_qualifications"), list):
            _err(errors, E.OBSERVATION_QUALIFICATION_INVALID, _join(obs_path, "interpretive_qualifications"), "interpretive_qualifications must be an array.")
        if not isinstance(observation.get("competing_interpretations"), list):
            _err(errors, E.OBSERVATION_COMPETING_INTERPRETATION_INVALID, _join(obs_path, "competing_interpretations"), "competing_interpretations must be an array.")
        if not isinstance(observation.get("original_language_observations"), list):
            _err(errors, E.OBSERVATION_ORIGINAL_LANGUAGE_INVALID, _join(obs_path, "original_language_observations"), "original_language_observations must be an array.")
        ai_assisted = observation.get("ai_assisted")
        if not isinstance(ai_assisted, bool):
            _err(errors, E.FIELD_TYPE_INVALID, _join(obs_path, "ai_assisted"), "ai_assisted must be a boolean.")
        elif ai_assisted and not _nonempty_str(observation.get("ai_disclosure")):
            _err(errors, E.OBSERVATION_AI_DISCLOSURE_REQUIRED, _join(obs_path, "ai_disclosure"), "ai_assisted true requires ai_disclosure.")
        publication_status = observation.get("publication_status")
        if publication_status not in PUBLIC_PUBLICATION_STATUSES:
            _err(errors, E.PUBLIC_CHANNEL_NOT_ALLOWED, _join(obs_path, "publication_status"), "Public artifact observations require a public channel status.", value=publication_status)
        if source is not None:
            allowed = _source_allowed_channels(source)
            if allowed and publication_status not in allowed:
                _err(
                    errors,
                    E.PUBLIC_CHANNEL_NOT_ALLOWED,
                    _join(obs_path, "publication_status"),
                    "Publication channel is not allowed by the source publication policy.",
                    channel=publication_status,
                    allowed_channels=sorted(allowed),
                )
            if _source_publication_decision(source) != "granted":
                _err(
                    errors,
                    E.PUBLIC_RIGHTS_REQUIRED,
                    _join(obs_path, "rights_statement"),
                    "Public artifact requires a granted source publication rights decision.",
                )
        provenance = observation.get("provenance")
        if not isinstance(provenance, Mapping):
            _err(errors, E.FIELD_TYPE_INVALID, _join(obs_path, "provenance"), "provenance must be an object.")
        else:
            if not _is_int(provenance.get("source_registry_revision")) or provenance.get("source_registry_revision") < 1:
                _err(errors, E.PUBLIC_DATASET_INVALID, _join(obs_path, "provenance.source_registry_revision"), "source_registry_revision must be a positive integer.")
            if not is_hex64(provenance.get("proposal_sha256")):
                _err(errors, E.FINGERPRINT_INVALID, _join(obs_path, "provenance.proposal_sha256"), "proposal_sha256 must be 64 lowercase hex characters.")
    _scan_forbidden_public_fields(artifact, path="public_artifact", errors=errors)
    return errors


__all__ = [
    "ALLOWED_CHANNELS",
    "ATTRIBUTION_STATUSES",
    "BOOK_ALIAS_LOOKUP",
    "EDITORIAL_DISPOSITIONS",
    "EVIDENCE_CLASSIFICATIONS",
    "GROUNDING_STATUSES",
    "LOCATOR_TYPES",
    "OBSERVATION_PUBLICATION_STATUSES",
    "OBSERVATION_REVIEW_STATUSES",
    "ORIGINAL_LANGUAGES",
    "PUBLICATION_ELIGIBILITIES",
    "PUBLIC_PUBLICATION_STATUSES",
    "RELATIONSHIP_TYPES",
    "RELATIONSHIP_TYPES_EXPLICIT",
    "RELATIONSHIP_TYPES_INFERRED",
    "RIGHTS_DIMENSIONS",
    "RIGHTS_STATUSES",
    "ROOT",
    "SCHEMA_VERSION",
    "VERIFICATION_STATUSES",
    "find_episode_in_source",
    "find_source",
    "find_verbatim_overlap_hits",
    "load_source_episodes",
    "parse_timestamp",
    "validate_episode",
    "validate_locator",
    "validate_observation",
    "validate_proposal",
    "validate_public_artifact",
    "validate_registry",
    "validate_rights_decision",
    "validate_source",
]
