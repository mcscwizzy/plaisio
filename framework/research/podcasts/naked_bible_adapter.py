"""Read-only Naked Bible Podcast compatibility adapter.

The adapter maps the existing ``framework/research/naked_bible/archive.json``
records into universal podcast objects and maps them back losslessly. It never
writes the archive or any public artifact. Legacy-only fields are retained
verbatim in ``legacy_fields`` so round-trip reconstruction preserves every
existing value.

The adapter intentionally does not upgrade or re-review legacy records:
review status, publication status, dispositions, grounding history, and
source identifiers keep their existing values. Structural validation of a
mapped observation does not imply source grounding.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
import re
from typing import Any, Mapping

from bhf_web.services.naked_bible import DEFAULT_BETA_DISCLOSURE
from bhf_web.services.research_subjects import naked_bible_subjects

from .fingerprints import episode_catalogue_fingerprint, podcast_metadata_fingerprint
from .identifiers import derive_episode_id

NAKED_BIBLE_SOURCE_ID = "naked-bible-podcast"
NAKED_BIBLE_COLLECTION_ID = "naked-bible-podcast"
NAKED_BIBLE_SERIES_ID = "naked-bible-podcast:main-series"
NAKED_BIBLE_SERIES_TITLE = "Naked Bible Podcast"
NAKED_BIBLE_HOST_PERSON_ID = "naked-bible-podcast:person:michael-s-heiser"
NAKED_BIBLE_HOST_NAME = "Dr. Michael S. Heiser"
NAKED_BIBLE_OFFICIAL_HOSTS = ["nakedbiblepodcast.com", "www.nakedbiblepodcast.com", "dts.podtrac.com"]
ARCHIVE_PATH = Path(__file__).resolve().parents[1] / "naked_bible" / "archive.json"

LEGACY_EPISODE_MAPPED_FIELDS = frozenset({
    "id", "episode_url", "audio_url", "transcript_url", "title", "episode_number",
    "duration", "publication_date", "contributors", "source_record_sha256",
    "source_accessibility", "metadata_verification_status", "transcript_availability",
    "verified_at", "verification_sources",
})
LEGACY_OBSERVATION_MAPPED_FIELDS = frozenset({
    "id", "episode_id", "speaker", "official_source_url", "source_locator",
    "review_status", "evidence_classification", "research_domain",
    "interpretive_qualifications", "original_explanation", "scripture_relationships",
    "scripture_relationship_count", "competing_interpretations", "comparative_literature",
    "anchor_status", "publication_status",
})

EXPLICIT_TYPES = {"primary_passage", "explicit_cross_reference", "supporting_scripture"}
INFERRED_TYPES = {"literary_theological_connection", "comparative_context", "interpretive_association"}
CONFIRMED_GROUNDING = "Source support confirmed by automated inspection"
CONFIRMED_SPEAKER = "consistent_with_transcript"
PAGE_RANGE_RE = re.compile(r"(\d+)\s*(?:[-\u2013\u2014]\s*(\d+))?")
DURATION_RE = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$")


def _deep_copy(value: Any) -> Any:
    return copy.deepcopy(value)


def legacy_duration_to_seconds(value: Any) -> int | None:
    """Parse an existing MM:SS or HH:MM:SS duration without guessing."""

    if not isinstance(value, str):
        return None
    match = DURATION_RE.fullmatch(value.strip())
    if not match:
        return None
    first, second, third = match.groups()
    if third is None:
        minutes, seconds = int(first), int(second)
        if seconds >= 60:
            return None
        total = minutes * 60 + seconds
    else:
        hours, minutes, seconds = int(first), int(second), int(third)
        if minutes >= 60 or seconds >= 60:
            return None
        total = hours * 3600 + minutes * 60 + seconds
    return total if total > 0 else None


def parse_legacy_page_ranges(source_locator: Any) -> list[tuple[int, int | None]]:
    """Parse the machine-readable page forms already used by the archive.

    Only explicit page text is parsed. Parenthetical editorial notes are
    ignored. Missing pages are never invented.
    """

    if not isinstance(source_locator, str) or not source_locator.strip():
        return []
    text = source_locator.replace("\xa0", " ").strip()
    text = re.sub(r"\s*\([^)]*\)", " ", text)
    marker = re.search(r"\bpp?\.\s*", text, re.IGNORECASE)
    if not marker:
        return []
    remainder = text[marker.end():]
    remainder = re.sub(r"\band\b", ",", remainder, flags=re.IGNORECASE)
    ranges: list[tuple[int, int | None]] = []
    for raw_part in remainder.split(","):
        part = re.sub(r"^(?:pp?\.\s*)+", "", raw_part.strip(), flags=re.IGNORECASE).strip()
        if not part:
            continue
        match = PAGE_RANGE_RE.fullmatch(part)
        if not match:
            continue
        start = int(match.group(1))
        end = int(match.group(2)) if match.group(2) else None
        if start < 1:
            continue
        if end is not None and end < start:
            continue
        ranges.append((start, end))
    return ranges


def _default_source(archive: Mapping[str, Any]) -> dict[str, Any]:
    episodes = archive.get("episodes") if isinstance(archive.get("episodes"), list) else []
    podcast = {
        "name": "The Naked Bible Podcast",
        "publisher": None,
        "hosts": [
            {
                "person_id": NAKED_BIBLE_HOST_PERSON_ID,
                "name": NAKED_BIBLE_HOST_NAME,
                "role": "host",
            }
        ],
        "guests": [],
        "official_website": "https://nakedbiblepodcast.com/",
        "rss_feed_url": None,
        "language": "en",
        "series": [
            {
                "series_id": NAKED_BIBLE_SERIES_ID,
                "title": NAKED_BIBLE_SERIES_TITLE,
                "hosts": [NAKED_BIBLE_HOST_PERSON_ID],
            }
        ],
    }
    return {
        "schema_version": "1.0",
        "source_id": NAKED_BIBLE_SOURCE_ID,
        "collection_id": NAKED_BIBLE_COLLECTION_ID,
        "podcast": podcast,
        "episode_id_policy": {
            "scheme": "legacy-prefix-hash",
            "prefix": "nbp-",
            "pattern": r"^nbp-[0-9a-f]{12}$",
            "identity_primary": "legacy_episode_id",
            "identity_fallbacks": ["canonical_episode_url", "title_legacy"],
        },
        "official_hosts": list(NAKED_BIBLE_OFFICIAL_HOSTS),
        "episode_catalogue_path": "framework/research/naked_bible/archive.json",
        "seasons": [],
        "transcript": {
            "availability_policy": "official_link_only_until_rights_decided",
            "locator_types": ["page", "timestamp"],
            "acquisition_method": "official_public_url",
            "max_quotation_words": 0,
            "quotation_requires_permission": True,
        },
        "attribution": {
            "display_name": "The Naked Bible Podcast",
            "required_text": (
                "Cite The Naked Bible Podcast, the episode title, the speaker, and the "
                "official episode link."
            ),
            "source_link_required": True,
        },
        "rights": {
            dimension: {
                "status": "unknown",
                "scope": scope,
                "evidence_ref": None,
                "decided_at": None,
                "decided_by": None,
                "notes": "Legacy Naked Bible rights status is transcript_reuse_not_verified. No permission is claimed.",
            }
            for dimension, scope in (
                ("acquisition", "Obtain the official transcript for local research processing."),
                ("processing", "Process the transcript for research extraction, including AI-assisted processing."),
                ("quotation", "Publish any verbatim excerpt. Default limit is zero words."),
                ("publication", "Publish derived research observations, including offline/PWA availability."),
            )
        },
        "provenance": {
            "origin": "official_archive",
            "discovered_via": "legacy Naked Bible archive compatibility adapter",
            "discovered_at": "2026-12-29",
            "notes": "Read-only compatibility mapping. The legacy archive remains the master record.",
        },
        "fingerprints": {
            "podcast_metadata_sha256": podcast_metadata_fingerprint(podcast),
            "episode_catalogue_sha256": episode_catalogue_fingerprint(episodes),
            "last_reviewed_at": "2026-12-29",
        },
        "adapter": {"id": "naked-bible-compatibility", "version": "1.0"},
        "publication": {
            "allowed_channels": ["draft_only", "public_beta", "community_beta"],
            "disclosure": DEFAULT_BETA_DISCLOSURE,
            "public_artifact_path": "bhf_web/data/naked_bible_public.json",
        },
        "revision": 1,
    }


def map_episode_to_universal(
    legacy: Mapping[str, Any],
    *,
    source: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Map one legacy Naked Bible episode into the universal episode model."""

    universal_source = source or _default_source({"episodes": [dict(legacy)]})
    series = ((universal_source.get("podcast") or {}).get("series") or [{}])[0]
    series_id = series.get("series_id") or NAKED_BIBLE_SERIES_ID
    extensions = {
        key: _deep_copy(value)
        for key, value in legacy.items()
        if key not in LEGACY_EPISODE_MAPPED_FIELDS
    }
    duration_text = legacy.get("duration") if isinstance(legacy.get("duration"), str) else None
    universal = {
        "schema_version": "1.0",
        "episode_id": legacy.get("id"),
        "series_id": series_id,
        "season_number": None,
        "episode_number": legacy.get("episode_number"),
        "title": legacy.get("title"),
        "publication_date": legacy.get("publication_date"),
        "episode_url": legacy.get("episode_url"),
        "media_url": legacy.get("audio_url"),
        "duration_seconds": legacy_duration_to_seconds(legacy.get("duration")),
        "duration_text": duration_text,
        "speakers": [],
        "contributors": _deep_copy(legacy.get("contributors") or []),
        "source_accessibility": legacy.get("source_accessibility"),
        "metadata_verification_status": legacy.get("metadata_verification_status"),
        "verification_sources": _deep_copy(legacy.get("verification_sources") or []),
        "verified_at": legacy.get("verified_at"),
        "transcript": {
            "availability": legacy.get("transcript_availability"),
            "official_url": legacy.get("transcript_url"),
            "locator_types": ["page"],
            "authorized_source_reference": (
                "Legacy Naked Bible archive transcript reference"
                if legacy.get("transcript_url")
                else None
            ),
        },
        "source_record_sha256": legacy.get("source_record_sha256"),
        "revision": 1,
        "legacy_fields": extensions,
    }
    return universal


def map_archive_episodes_to_universal(
    episodes: list[Mapping[str, Any]],
    *,
    source: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    universal_source = source or _default_source({"episodes": list(episodes)})
    return [map_episode_to_universal(episode, source=universal_source) for episode in episodes]


def map_legacy_episode_to_legacy(universal: Mapping[str, Any]) -> dict[str, Any]:
    """Map a universal episode back to the legacy Naked Bible episode form."""

    extensions = _deep_copy(universal.get("legacy_fields") or {})
    transcript = universal.get("transcript") if isinstance(universal.get("transcript"), Mapping) else {}
    duration = universal.get("duration_text")
    if duration is None and isinstance(universal.get("duration_seconds"), int):
        seconds = universal["duration_seconds"]
        hours, remainder = divmod(seconds, 3600)
        minutes, secs = divmod(remainder, 60)
        duration = f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"
    mapped = {
        "episode_url": universal.get("episode_url"),
        "audio_url": universal.get("media_url"),
        "transcript_url": transcript.get("official_url"),
        "title": universal.get("title"),
        "episode_number": universal.get("episode_number"),
        "duration": duration,
        "id": universal.get("episode_id"),
        "publication_date": universal.get("publication_date"),
        "contributors": _deep_copy(universal.get("contributors") or []),
        "source_record_sha256": universal.get("source_record_sha256"),
        "source_accessibility": universal.get("source_accessibility"),
        "metadata_verification_status": universal.get("metadata_verification_status"),
        "transcript_availability": transcript.get("availability"),
        "verified_at": universal.get("verified_at"),
        "verification_sources": _deep_copy(universal.get("verification_sources") or []),
    }
    legacy = dict(extensions)
    for key, value in mapped.items():
        if key not in legacy:
            legacy[key] = value
    return legacy


def _speaker_for_observation(
    legacy: Mapping[str, Any],
    episode: Mapping[str, Any] | None,
) -> dict[str, Any]:
    display_name = legacy.get("speaker") if isinstance(legacy.get("speaker"), str) else ""
    grounding = legacy.get("automated_grounding") if isinstance(legacy.get("automated_grounding"), Mapping) else {}
    speaker_check = grounding.get("speaker_check") if isinstance(grounding.get("speaker_check"), Mapping) else {}
    if display_name == NAKED_BIBLE_HOST_NAME:
        return {
            "person_id": NAKED_BIBLE_HOST_PERSON_ID,
            "display_name": display_name,
            "role": "host",
            "attribution_status": "registry_match",
        }
    confirmed = speaker_check.get("status") == CONFIRMED_SPEAKER
    return {
        "person_id": None,
        "display_name": display_name,
        "role": "unknown",
        "attribution_status": "transcript_confirmed" if confirmed else "unconfirmed",
    }


def _relationship_grounding_status(
    legacy: Mapping[str, Any],
    reference: Any,
    relationship_type: Any,
) -> str | None:
    grounding = legacy.get("automated_grounding") if isinstance(legacy.get("automated_grounding"), Mapping) else {}
    checks = grounding.get("relationship_checks") if isinstance(grounding.get("relationship_checks"), list) else []
    fallback = None
    for check in checks:
        if not isinstance(check, Mapping):
            continue
        status = check.get("status")
        if check.get("reference") == reference and check.get("relationship_type") == relationship_type:
            return status if isinstance(status, str) else None
        if check.get("reference") == reference and fallback is None and isinstance(status, str):
            fallback = status
    return fallback


def map_observation_to_universal(
    legacy: Mapping[str, Any],
    *,
    episodes_by_id: Mapping[str, Mapping[str, Any]],
    source: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Map one legacy Naked Bible observation into the universal model."""

    episode_id = legacy.get("episode_id")
    episode = episodes_by_id.get(str(episode_id)) if isinstance(episode_id, str) else None
    episode_source_hash = episode.get("source_record_sha256") if isinstance(episode, Mapping) else None
    official_source_url = legacy.get("official_source_url")

    locators: list[dict[str, Any]] = []
    for index, (start_page, end_page) in enumerate(parse_legacy_page_ranges(legacy.get("source_locator"))):
        locator: dict[str, Any] = {
            "locator_id": f"{episode_id}:loc:{index}",
            "type": "page",
            "start_page": start_page,
            "official_source_url": official_source_url,
            "transcript_sha256": None,
            "basis_note": "Mapped from the legacy Naked Bible source_locator text.",
        }
        if end_page is not None and end_page != start_page:
            locator["end_page"] = end_page
        locators.append(locator)
    locator_ids = [locator["locator_id"] for locator in locators]

    relationships: list[dict[str, Any]] = []
    primary_references: list[str] = []
    related_references: list[str] = []
    for legacy_relationship in legacy.get("scripture_relationships") or []:
        if not isinstance(legacy_relationship, Mapping):
            continue
        reference = legacy_relationship.get("reference")
        relationship_type = legacy_relationship.get("relationship_type")
        role = "primary" if relationship_type == "primary_passage" else "related"
        basis = "explicit" if relationship_type in EXPLICIT_TYPES else "inferred"
        if role == "primary" and reference not in primary_references:
            primary_references.append(reference)
        elif role == "related" and reference not in related_references:
            related_references.append(reference)
        relationship = {
            "reference": reference,
            "role": role,
            "relationship_type": relationship_type,
            "relationship_basis": basis,
            "basis_note": f"Legacy Naked Bible relationship_type: {relationship_type}.",
        }
        if role == "primary" and locator_ids:
            relationship["source_locator_id"] = locator_ids[0]
        grounding_status = _relationship_grounding_status(legacy, reference, relationship_type)
        if grounding_status is not None:
            relationship["grounding_status"] = grounding_status
            if grounding_status == "not_found_in_transcript":
                relationship["association_status"] = "disputed"
            elif relationship_type in INFERRED_TYPES:
                relationship["association_status"] = "proposed"
            elif grounding_status in {
                "explicit_verse_in_transcript", "chapter_mentioned_in_transcript", "explicit_in_transcript",
            }:
                relationship["association_status"] = "confirmed"
            else:
                relationship["association_status"] = "proposed"
        relationships.append(relationship)

    competing: list[dict[str, Any]] = []
    for entry in legacy.get("competing_interpretations") or []:
        if isinstance(entry, str):
            competing.append({"position": entry, "advocate_or_tradition": None, "speaker_assessment": None})
        elif isinstance(entry, Mapping):
            competing.append({
                "position": entry.get("position"),
                "advocate_or_tradition": entry.get("advocate_or_tradition"),
                "speaker_assessment": entry.get("speaker_assessment"),
            })

    grounding = legacy.get("automated_grounding") if isinstance(legacy.get("automated_grounding"), Mapping) else {}
    grounding_status_raw = grounding.get("status")
    if grounding_status_raw == CONFIRMED_GROUNDING:
        source_grounding_status = "confirmed"
    elif grounding_status_raw == "Requires editorial clarification":
        source_grounding_status = "clarification_required"
    else:
        source_grounding_status = "unverified"

    legacy_disposition = legacy.get("editorial_disposition")
    if isinstance(legacy_disposition, str) and legacy_disposition in {
        "pending", "clarification_requested", "approved", "changes_requested", "rejected",
    }:
        editorial_disposition = legacy_disposition
    elif isinstance(legacy_disposition, Mapping) and legacy_disposition.get("status") in {
        "pending", "clarification_requested", "approved", "changes_requested", "rejected",
    }:
        editorial_disposition = legacy_disposition["status"]
    else:
        editorial_disposition = "pending"

    extensions = {}
    for key, value in legacy.items():
        if key not in LEGACY_OBSERVATION_MAPPED_FIELDS:
            extensions[key] = _deep_copy(value)
    # The legacy editorial_disposition is a review record object, not the
    # universal enum. Preserve it verbatim while deriving the universal enum.
    if "editorial_disposition" in legacy:
        extensions["editorial_disposition"] = _deep_copy(legacy.get("editorial_disposition"))

    evidence_classification = legacy.get("evidence_classification")
    publication_status = legacy.get("publication_status")
    if publication_status not in {
        "draft", "withheld", "eligible", "public_beta", "community_beta", "community_review",
    }:
        publication_status = "draft"
    universal = {
        "schema_version": "1.0",
        "observation_id": legacy.get("id"),
        "source_id": NAKED_BIBLE_SOURCE_ID,
        "episode_id": episode_id,
        "speaker": _speaker_for_observation(legacy, episode),
        "observation": legacy.get("original_explanation"),
        "speaker_argument": {
            "summary": legacy.get("original_explanation"),
            "source_locators": locators,
        },
        "primary_scripture_references": primary_references,
        "related_scripture_references": related_references,
        "scripture_relationships": relationships,
        "research_subjects": naked_bible_subjects(legacy, evidence_classification),
        "evidence_classifications": [evidence_classification] if evidence_classification else [],
        "research_domain": legacy.get("research_domain"),
        "historical_cultural_context": (
            "No independent historical-cultural context claim is recorded in the legacy Naked Bible archive."
        ),
        "original_language_observations": [],
        "interpretive_qualifications": _deep_copy(legacy.get("interpretive_qualifications") or []),
        "competing_interpretations": competing,
        "verified_evidence": [],
        "evidence_boundary_note": (
            "Legacy Naked Bible observation. This record reports the speaker's argument; "
            "independent verification is not implied."
        ),
        "ai_assisted": True,
        "ai_disclosure": legacy.get("beta_disclosure") or DEFAULT_BETA_DISCLOSURE,
        "source_grounding_status": source_grounding_status,
        "duplicate_status": "unique",
        "review_status": legacy.get("review_status") if legacy.get("review_status") in {
            "draft", "in_review", "reviewed", "rejected",
        } else "draft",
        "editorial_disposition": editorial_disposition,
        "publication_eligibility": "ineligible",
        "publication_status": publication_status,
        "rights": {
            "acquisition": "unknown",
            "processing": "unknown",
            "quotation": "unknown",
            "publication": "unknown",
        },
        "provenance": {
            "source_registry_revision": 1,
            "source_record_sha256": episode_source_hash,
            "transcript_sha256": None,
            "normalization_engine_version": "legacy-unmapped",
            "proposal_sha256": None,
        },
        "revision": 1,
        "official_source_url": official_source_url,
        "source_locator_text": legacy.get("source_locator"),
        "legacy_fields": extensions,
    }
    if legacy.get("anchor_status") is not None:
        universal["anchor_status"] = legacy.get("anchor_status")
    if legacy.get("comparative_literature"):
        universal["comparative_literature"] = _deep_copy(legacy.get("comparative_literature"))
    elif "comparative_literature" in legacy:
        universal["comparative_literature"] = []
    return universal


def map_observation_to_legacy(universal: Mapping[str, Any]) -> dict[str, Any]:
    """Map a universal observation back to the legacy Naked Bible form."""

    extensions = _deep_copy(universal.get("legacy_fields") or {})
    legacy = dict(extensions)
    speaker = universal.get("speaker") if isinstance(universal.get("speaker"), Mapping) else {}
    relationships = []
    for relationship in universal.get("scripture_relationships") or []:
        if isinstance(relationship, Mapping):
            relationships.append({
                "relationship_type": relationship.get("relationship_type"),
                "reference": relationship.get("reference"),
            })
    competing: list[Any] = []
    for entry in universal.get("competing_interpretations") or []:
        if isinstance(entry, Mapping):
            if (
                entry.get("advocate_or_tradition") is None
                and entry.get("speaker_assessment") is None
                and set(entry) <= {"position", "advocate_or_tradition", "speaker_assessment"}
            ):
                competing.append(entry.get("position"))
            else:
                competing.append(dict(entry))
        else:
            competing.append(entry)
    classifications = universal.get("evidence_classifications")
    evidence_classification = (
        classifications[0] if isinstance(classifications, list) and classifications else None
    )
    mapped = {
        "id": universal.get("observation_id"),
        "episode_id": universal.get("episode_id"),
        "speaker": speaker.get("display_name"),
        "official_source_url": universal.get("official_source_url"),
        "source_locator": universal.get("source_locator_text"),
        "review_status": universal.get("review_status"),
        "evidence_classification": evidence_classification,
        "research_domain": universal.get("research_domain"),
        "interpretive_qualifications": _deep_copy(universal.get("interpretive_qualifications") or []),
        "original_explanation": universal.get("observation"),
        "scripture_relationship_count": len(relationships),
        "scripture_relationships": relationships,
    }
    for key, value in mapped.items():
        if key not in legacy:
            legacy[key] = value
    if universal.get("publication_status") not in {None, "draft"}:
        legacy.setdefault("publication_status", universal.get("publication_status"))
    if universal.get("anchor_status") is not None:
        legacy.setdefault("anchor_status", universal.get("anchor_status"))
    if competing:
        legacy["competing_interpretations"] = competing
    comparative = universal.get("comparative_literature")
    if isinstance(comparative, list) and comparative:
        legacy["comparative_literature"] = _deep_copy(comparative)
    return legacy


def map_archive_to_universal(
    archive: Mapping[str, Any],
    *,
    source: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Map a Naked Bible archive into a universal source, episodes, and observations."""

    universal_source = _deep_copy(source) if source is not None else _default_source(archive)
    episodes = archive.get("episodes") if isinstance(archive.get("episodes"), list) else []
    observations = archive.get("observations") if isinstance(archive.get("observations"), list) else []
    episodes_by_id = {
        str(episode.get("id")): episode
        for episode in episodes
        if isinstance(episode, Mapping) and episode.get("id")
    }
    legacy_archive_metadata = {
        key: _deep_copy(value)
        for key, value in archive.items()
        if key not in {"episodes", "observations"}
    }
    return {
        "schema_version": "1.0",
        "source": universal_source,
        "episodes": [
            map_episode_to_universal(episode, source=universal_source)
            for episode in episodes
            if isinstance(episode, Mapping)
        ],
        "observations": [
            map_observation_to_universal(observation, episodes_by_id=episodes_by_id, source=universal_source)
            for observation in observations
            if isinstance(observation, Mapping)
        ],
        "legacy_archive_metadata": legacy_archive_metadata,
    }


def map_universal_to_archive(universal: Mapping[str, Any]) -> dict[str, Any]:
    """Map universal archive objects back to the legacy Naked Bible archive form."""

    archive = _deep_copy(universal.get("legacy_archive_metadata") or {})
    archive["episodes"] = [
        map_legacy_episode_to_legacy(episode)
        for episode in universal.get("episodes") or []
        if isinstance(episode, Mapping)
    ]
    archive["observations"] = [
        map_observation_to_legacy(observation)
        for observation in universal.get("observations") or []
        if isinstance(observation, Mapping)
    ]
    return archive


def read_archive(path: Path | str = ARCHIVE_PATH) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def round_trip_archive(path: Path | str = ARCHIVE_PATH) -> dict[str, Any]:
    archive = read_archive(path)
    return map_universal_to_archive(map_archive_to_universal(archive))


__all__ = [
    "ARCHIVE_PATH",
    "NAKED_BIBLE_COLLECTION_ID",
    "NAKED_BIBLE_HOST_NAME",
    "NAKED_BIBLE_HOST_PERSON_ID",
    "NAKED_BIBLE_OFFICIAL_HOSTS",
    "NAKED_BIBLE_SERIES_ID",
    "NAKED_BIBLE_SOURCE_ID",
    "legacy_duration_to_seconds",
    "map_archive_episodes_to_universal",
    "map_archive_to_universal",
    "map_episode_to_universal",
    "map_legacy_episode_to_legacy",
    "map_observation_to_legacy",
    "map_observation_to_universal",
    "map_universal_to_archive",
    "parse_legacy_page_ranges",
    "read_archive",
    "round_trip_archive",
]
