"""Registry-driven, read-only public podcast research runtime adapter.

This module is part of the public README/PLAISIO runtime. It reads only
explicitly enabled, verified public publication artifacts. It never imports the
Research Console, ingestion queue, worker code, transcript processing, or private
databases, and it never writes production data.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping


PACKAGE_DIR = Path(__file__).resolve().parent
WEB_DATA_ROOT = PACKAGE_DIR.parent / "data"
DEFAULT_REGISTRY_PATH = WEB_DATA_ROOT / "podcast_public_sources.json"
DEFAULT_ARTIFACT_ROOT = WEB_DATA_ROOT / "podcast-publication"
REGISTRY_ENV = "BHF_PODCAST_PUBLIC_SOURCES_PATH"
ARTIFACT_ROOT_ENV = "BHF_PODCAST_PUBLICATION_ROOT"
SCHEMA_VERSION = "1.0"
NAKED_BIBLE_SOURCE_ID = "naked_bible_podcast"
NAKED_BIBLE_ADAPTER = "naked_bible_compatibility"
GENERIC_ADAPTER = "podcast_public_v1"
SUPPORTED_ADAPTERS = frozenset({NAKED_BIBLE_ADAPTER, GENERIC_ADAPTER})
PUBLICATION_STATUSES = frozenset({"eligible", "public_beta", "community_beta", "community_review"})
def locator_text(locators: Any) -> str:
    """Render public source locators without exposing private or raw media fields."""

    if not isinstance(locators, (list, tuple)):
        return ""
    parts: list[str] = []
    for locator in locators:
        if not isinstance(locator, Mapping):
            continue
        value = next(
            (
                locator.get(key)
                for key in ("label", "value", "page", "timestamp", "paragraph", "quote")
                if locator.get(key) not in (None, "")
            ),
            "",
        )
        if value in (None, ""):
            start = str(locator.get("start") or "").strip()
            end = str(locator.get("end") or "").strip()
            if start and end and start != end:
                value = f"{start}–{end}"
            elif start or end:
                value = start or end
        if value in (None, ""):
            value = locator.get("type") or ""
        text = str(value).strip()
        if text:
            parts.append(text)
    return "; ".join(parts)


RESEARCH_SUBJECTS = frozenset({
    "biblical_narrative",
    "archaeology_ancient_history",
    "biblical_geography",
    "divine_council_cosmic_geography",
    "themes_biblical_connections",
    "people_events_relationships",
    "language_text",
})
EVIDENCE_CLASSIFICATIONS = frozenset({
    "secondary_source_interpretation",
    "secondary_source_report_of_evidence",
    "textual_observation",
    "historical_context",
    "literary_observation",
    "language_observation",
    "theological_interpretation",
    "other",
})
SPEAKER_ROLES = frozenset({"host", "guest", "teacher", "narrator", "unknown"})
RELATIONSHIP_TYPES = frozenset({
    "primary_passage",
    "supporting_scripture",
    "explicit_cross_reference",
    "literary_theological_connection",
    "comparative_context",
    "interpretive_association",
})
RELATIONSHIP_ROLES = frozenset({"primary", "related"})
RELATIONSHIP_BASES = frozenset({"explicit", "inferred"})
FORBIDDEN_KEYS = frozenset({
    "transcript_text",
    "transcript_body",
    "raw_transcript",
    "normalized_transcript",
    "audio",
    "audio_path",
    "media_path",
    "local_path",
    "proposal_file",
    "queue",
    "queue_state",
    "rights_evidence_body",
    "private_notes",
    "reviewer_notes",
    "transcript_sha256",
    "transcript_words",
    "api_key",
    "password",
    "secret",
    "session_token",
})
LOCAL_PATH_RE = re.compile(r"(?:^|[\s\"'])(?:/Users/|/home/|[A-Za-z]:\\)")
SOURCE_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
NAKED_BIBLE_DISCLOSURE = (
    "Public beta research: AI-assisted observation drafted from the episode and not "
    "formally reviewed scholarship. Transcript reuse permission is not verified. "
    "Interpretive qualifications, competing interpretations, and official source links "
    "are retained."
)
DEFAULT_GENERIC_DISCLOSURE = (
    "Published podcast research: AI-assisted observation drafted from the episode and "
    "not formally reviewed scholarship unless its review label says otherwise. "
    "Attribution, qualifications, competing interpretations, and official source links "
    "are retained."
)
MAX_ARTIFACT_BYTES = 64 * 1024 * 1024
MAX_REGISTRY_BYTES = 2 * 1024 * 1024


class PublicSourceError(ValueError):
    """A source-local public artifact validation error."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class PublicSourceDescriptor:
    source_id: str
    label: str
    disclosure: str
    adapter: str
    enabled: bool
    source_domain: str = ""


@dataclass(frozen=True)
class LoadedPublicSource:
    source_id: str
    label: str
    disclosure: str
    adapter: str
    source: Mapping[str, Any]
    dataset: Mapping[str, Any]
    observations: tuple[dict[str, Any], ...]
    trails: tuple[dict[str, Any], ...]
    artifact_sha256: str
    manifest_sha256: str
    channel: str
    artifact_path: Path
    manifest_path: Path


@dataclass(frozen=True)
class PublicSourceStatus:
    source_id: str
    label: str
    status: str
    reason: str = ""
    artifact_sha256: str = ""


@dataclass(frozen=True)
class PublicSourceSnapshot:
    signature: tuple[Any, ...]
    registry_error: str
    descriptors: tuple[PublicSourceDescriptor, ...]
    generic_sources: tuple[LoadedPublicSource, ...]
    statuses: tuple[PublicSourceStatus, ...]

    def descriptor(self, source_id: str) -> PublicSourceDescriptor | None:
        for descriptor in self.descriptors:
            if descriptor.source_id == source_id:
                return descriptor
        return None

    def source(self, source_id: str) -> LoadedPublicSource | None:
        for source in self.generic_sources:
            if source.source_id == source_id:
                return source
        return None


_LOCK = threading.RLock()
_SNAPSHOT: PublicSourceSnapshot | None = None
# Bounded registry-entry cache keyed by registry path, artifact root, and file
# stamp. Warm searches only stat the registry and artifact files; they do not
# parse the registry JSON or hash artifact bytes on every request.
_REGISTRY_CACHE: tuple[tuple[Any, ...], tuple[tuple[str, str, bool, Path, Path], ...]] | None = None
_LOAD_COUNTERS: dict[str, int] = {"builds": 0}


def registry_path() -> Path:
    override = os.environ.get(REGISTRY_ENV, "").strip()
    return Path(override).expanduser() if override else DEFAULT_REGISTRY_PATH


def artifact_root() -> Path:
    override = os.environ.get(ARTIFACT_ROOT_ENV, "").strip()
    return Path(override).expanduser() if override else DEFAULT_ARTIFACT_ROOT


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_stamp(path: Path) -> tuple[str, Any, ...]:
    try:
        stat = path.stat()
    except OSError:
        return (str(path), None, None, None, None)
    return (str(path), stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)


def _read_json_file(path: Path, *, maximum: int, missing_code: str, invalid_code: str) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise PublicSourceError(missing_code, f"Required public file is missing: {path.name}.")
    try:
        if path.stat().st_size > maximum:
            raise PublicSourceError(invalid_code, f"Public file exceeds size limit: {path.name}.")
        payload = json.loads(path.read_text(encoding="utf-8"))
    except PublicSourceError:
        raise
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PublicSourceError(invalid_code, f"Public file could not be read: {path.name}.") from exc
    if not isinstance(payload, dict):
        raise PublicSourceError(invalid_code, f"Public file must contain a JSON object: {path.name}.")
    return payload


def _scan_forbidden(value: Any, *, path: str = "artifact") -> list[str]:
    errors: list[str] = []
    if isinstance(value, Mapping):
        for key, item in value.items():
            if str(key) in FORBIDDEN_KEYS:
                errors.append(f"{path}.{key}: forbidden private or credential field")
            errors.extend(_scan_forbidden(item, path=f"{path}.{key}"))
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            errors.extend(_scan_forbidden(item, path=f"{path}[{index}]"))
    elif isinstance(value, str):
        if LOCAL_PATH_RE.search(value):
            errors.append(f"{path}: local machine path is not allowed")
    return errors


def _nonempty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _validate_source_block(value: Any, *, expected_source_id: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise PublicSourceError("PUBLICATION_SOURCE_INVALID", "Artifact source block must be an object.")
    for field in ("source_id", "name", "attribution", "rights_statement"):
        if not _nonempty(value.get(field)):
            raise PublicSourceError("PUBLICATION_SOURCE_INVALID", f"Artifact source.{field} is required.")
    if value.get("source_id") != expected_source_id:
        raise PublicSourceError("PUBLICATION_SOURCE_MISMATCH", "Artifact source_id does not match the enabled source.")
    if set(value) - {"source_id", "name", "attribution", "rights_statement"}:
        raise PublicSourceError("PUBLICATION_SOURCE_INVALID", "Artifact source block has unexpected fields.")
    return {
        "source_id": str(value["source_id"]),
        "name": str(value["name"]).strip(),
        "attribution": str(value["attribution"]).strip(),
        "rights_statement": str(value["rights_statement"]).strip(),
    }


def _validate_dataset(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise PublicSourceError("PUBLICATION_DATASET_INVALID", "Artifact dataset must be an object.")
    revision = value.get("registry_revision")
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        raise PublicSourceError("PUBLICATION_DATASET_INVALID", "dataset.registry_revision must be a positive integer.")
    for field in ("source_artifact_version", "builder_version"):
        if not _nonempty(value.get(field)):
            raise PublicSourceError("PUBLICATION_DATASET_INVALID", f"dataset.{field} is required.")
    if set(value) != {"registry_revision", "source_artifact_version", "builder_version"}:
        raise PublicSourceError("PUBLICATION_DATASET_INVALID", "Artifact dataset has unexpected fields.")
    return {
        "registry_revision": revision,
        "source_artifact_version": str(value["source_artifact_version"]).strip(),
        "builder_version": str(value["builder_version"]).strip(),
    }


def _validate_observation(observation: Any, *, source_id: str) -> dict[str, Any]:
    if not isinstance(observation, Mapping):
        raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "Observation must be an object.")
    required = (
        "observation_id", "episode_id", "episode_title", "speaker", "observation",
        "speaker_argument_summary", "evidence_boundary_note",
        "primary_scripture_references", "related_scripture_references",
        "scripture_relationships", "research_subjects", "evidence_classifications",
        "interpretive_qualifications", "competing_interpretations",
        "original_language_observations", "official_source_url", "source_locators",
        "ai_assisted", "publication_status", "review_label", "rights_statement",
        "provenance",
    )
    allowed = set(required) | {"ai_disclosure"}
    missing = [field for field in required if field not in observation]
    if missing:
        raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", f"Observation is missing required fields: {', '.join(missing)}.")
    if set(observation) - allowed:
        raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "Observation has unexpected fields.")
    observation_id = observation.get("observation_id")
    if not _nonempty(observation_id):
        raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "observation_id is required.")
    for field in (
        "episode_id", "episode_title", "observation", "speaker_argument_summary",
        "evidence_boundary_note", "review_label", "rights_statement",
    ):
        if not _nonempty(observation.get(field)):
            raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", f"Observation {field} is required.")
    speaker = observation.get("speaker")
    if not isinstance(speaker, Mapping) or not _nonempty(speaker.get("display_name")) or speaker.get("role") not in SPEAKER_ROLES:
        raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "Observation speaker is invalid.")
    if set(speaker) != {"display_name", "role"}:
        raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "Observation speaker has unexpected fields.")
    url = observation.get("official_source_url")
    if not isinstance(url, str) or not url.startswith("https://") or len(url) > 2048:
        raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "Official source URL must be an HTTPS URL.")
    locators = observation.get("source_locators")
    if not isinstance(locators, list) or not locators or any(not isinstance(item, Mapping) for item in locators):
        raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "Observation requires at least one source locator.")
    if any(not _nonempty(item.get("type")) for item in locators):
        raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "Source locators require a type.")
    subjects = observation.get("research_subjects")
    if not isinstance(subjects, list) or not subjects or any(item not in RESEARCH_SUBJECTS for item in subjects):
        raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "research_subjects must use shared subject IDs.")
    classifications = observation.get("evidence_classifications")
    if not isinstance(classifications, list) or not classifications or any(item not in EVIDENCE_CLASSIFICATIONS for item in classifications):
        raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "evidence_classifications must use shared classification IDs.")
    if observation.get("publication_status") not in PUBLICATION_STATUSES:
        raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "Observation has an invalid publication_status.")
    relationships = observation.get("scripture_relationships")
    if not isinstance(relationships, list):
        raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "scripture_relationships must be an array.")
    for relationship in relationships:
        if not isinstance(relationship, Mapping):
            raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "Scripture relationship must be an object.")
        if not _nonempty(relationship.get("reference")):
            raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "Scripture relationship requires a reference.")
        if relationship.get("role") not in RELATIONSHIP_ROLES:
            raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "Scripture relationship role is invalid.")
        if relationship.get("relationship_type") not in RELATIONSHIP_TYPES:
            raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "Scripture relationship type is invalid.")
        if relationship.get("relationship_basis") not in RELATIONSHIP_BASES:
            raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "Scripture relationship basis is invalid.")
        if set(relationship) != {"reference", "role", "relationship_type", "relationship_basis"}:
            raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "Scripture relationship has unexpected fields.")
    for field in ("primary_scripture_references", "related_scripture_references"):
        if not isinstance(observation.get(field), list) or any(not isinstance(item, str) for item in observation.get(field)):
            raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", f"{field} must be an array of strings.")
    for field in ("interpretive_qualifications", "competing_interpretations"):
        if not isinstance(observation.get(field), list) or any(not isinstance(item, str) for item in observation.get(field)):
            raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", f"{field} must be an array of strings.")
    if not isinstance(observation.get("original_language_observations"), list):
        raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "original_language_observations must be an array.")
    if not isinstance(observation.get("ai_assisted"), bool):
        raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "ai_assisted must be a boolean.")
    if observation.get("ai_assisted") and not _nonempty(observation.get("ai_disclosure")):
        raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "AI-assisted observations require ai_disclosure.")
    provenance = observation.get("provenance")
    if not isinstance(provenance, Mapping):
        raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "Observation provenance must be an object.")
    revision = provenance.get("source_registry_revision")
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "Provenance source_registry_revision is invalid.")
    proposal = provenance.get("proposal_sha256")
    if not isinstance(proposal, str) or not re.fullmatch(r"[0-9a-f]{64}", proposal):
        raise PublicSourceError("PUBLICATION_OBSERVATION_INVALID", "Provenance proposal_sha256 is invalid.")
    return observation if type(observation) is dict else dict(observation)


def _validate_trails(value: Any, *, observation_ids: set[str]) -> tuple[dict[str, Any], ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise PublicSourceError("PUBLICATION_TRAIL_INVALID", "Optional trails must be an array.")
    trails: list[dict[str, Any]] = []
    seen: set[str] = set()
    for trail in value:
        if not isinstance(trail, Mapping):
            raise PublicSourceError("PUBLICATION_TRAIL_INVALID", "Trail must be an object.")
        trail_id = trail.get("trail_id")
        if not _nonempty(trail_id):
            raise PublicSourceError("PUBLICATION_TRAIL_INVALID", "Trail requires trail_id.")
        if trail_id in seen:
            raise PublicSourceError("PUBLICATION_DUPLICATE_ID", f"Duplicate trail identifier: {trail_id}.")
        seen.add(str(trail_id))
        if not _nonempty(trail.get("title")):
            raise PublicSourceError("PUBLICATION_TRAIL_INVALID", "Trail requires a title.")
        steps = trail.get("steps")
        if not isinstance(steps, list) or not steps:
            raise PublicSourceError("PUBLICATION_TRAIL_INVALID", "Trail requires ordered steps.")
        checked_steps: list[dict[str, Any]] = []
        for index, step in enumerate(steps):
            if not isinstance(step, Mapping):
                raise PublicSourceError("PUBLICATION_TRAIL_INVALID", "Trail step must be an object.")
            observation_id = step.get("observation_id")
            if not _nonempty(observation_id) or observation_id not in observation_ids:
                raise PublicSourceError("PUBLICATION_TRAIL_INVALID", "Trail step references an unavailable observation.")
            order = step.get("order", index + 1)
            if not isinstance(order, int) or isinstance(order, bool) or order < 1:
                raise PublicSourceError("PUBLICATION_TRAIL_INVALID", "Trail step order must be a positive integer.")
            checked_steps.append({
                "order": order,
                "observation_id": str(observation_id),
                "linking_rationale": str(step.get("linking_rationale") or ""),
                "relationship_type": str(step.get("relationship_type") or ""),
                "source": str(step.get("source") or ""),
            })
        status = str(trail.get("status") or trail.get("publication_status") or "public_beta")
        publication_status = str(trail.get("publication_status") or status)
        if publication_status not in PUBLICATION_STATUSES | {"published"}:
            raise PublicSourceError("PUBLICATION_TRAIL_INVALID", "Trail publication_status is not public.")
        anchors = trail.get("anchors") if isinstance(trail.get("anchors"), Mapping) else {}
        trails.append({
            "trail_id": str(trail_id),
            "title": str(trail["title"]),
            "description": str(trail.get("description") or ""),
            "connection_type": str(trail.get("connection_type") or ""),
            "facets": [str(item) for item in trail.get("facets") or []],
            "status": status,
            "publication_status": publication_status,
            "review_status": str(trail.get("review_status") or "draft"),
            "review_label": str(trail.get("review_label") or ""),
            "beta_disclosure": str(trail.get("beta_disclosure") or ""),
            "caveats": [str(item) for item in trail.get("caveats") or []],
            "anchors": {str(key): [str(value) for value in values] for key, values in anchors.items() if isinstance(values, list)},
            "recorded_step_count": trail.get("recorded_step_count", len(checked_steps)),
            "steps": checked_steps,
        })
    return tuple(trails)


def _validate_generic_source(
    source_id: str,
    *,
    root: Path,
) -> tuple[LoadedPublicSource, PublicSourceStatus]:
    if not SOURCE_ID_RE.fullmatch(source_id):
        raise PublicSourceError("PUBLICATION_SOURCE_ID_INVALID", "Source identifier is invalid.")
    resolution_root = root.resolve()
    directory = (root / source_id).resolve()
    if not directory.is_relative_to(resolution_root):
        raise PublicSourceError("PUBLICATION_PATH_UNSAFE", "Source directory escapes the publication root.")
    artifact_path = directory / f"{source_id}.public.json"
    manifest_path = directory / f"{source_id}.manifest.json"
    for path in (artifact_path, manifest_path):
        if path.is_symlink():
            raise PublicSourceError("PUBLICATION_PATH_UNSAFE", "Publication file must not be a symlink.")
        if not path.resolve().is_relative_to(resolution_root):
            raise PublicSourceError("PUBLICATION_PATH_UNSAFE", "Publication file escapes the publication root.")
    if not manifest_path.is_file():
        raise PublicSourceError("PUBLICATION_MANIFEST_MISSING", "Publication manifest is missing.")
    if not artifact_path.is_file():
        raise PublicSourceError("PUBLICATION_ARTIFACT_MISSING", "Publication artifact is missing.")
    manifest = _read_json_file(
        manifest_path,
        maximum=MAX_REGISTRY_BYTES,
        missing_code="PUBLICATION_MANIFEST_MISSING",
        invalid_code="PUBLICATION_MANIFEST_INVALID",
    )
    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise PublicSourceError("PUBLICATION_SCHEMA_UNSUPPORTED", "Manifest schema_version is unsupported.")
    if manifest.get("source_id") != source_id:
        raise PublicSourceError("PUBLICATION_SOURCE_MISMATCH", "Manifest source_id does not match the enabled source.")
    if manifest.get("artifact_filename") != f"{source_id}.public.json":
        raise PublicSourceError("PUBLICATION_MANIFEST_INVALID", "Manifest artifact_filename does not match.")
    if manifest.get("manifest_filename") != f"{source_id}.manifest.json":
        raise PublicSourceError("PUBLICATION_MANIFEST_INVALID", "Manifest manifest_filename does not match.")
    channel = manifest.get("channel")
    if channel not in PUBLICATION_STATUSES:
        raise PublicSourceError("PUBLICATION_CHANNEL_INVALID", "Manifest publication channel is not public.")
    checksums = manifest.get("checksums")
    if not isinstance(checksums, Mapping) or checksums.get("algorithm") != "sha256":
        raise PublicSourceError("PUBLICATION_INTEGRITY_INVALID", "Manifest checksum metadata is missing.")
    expected_sha = checksums.get("artifact_sha256")
    if not isinstance(expected_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha):
        raise PublicSourceError("PUBLICATION_INTEGRITY_INVALID", "Manifest artifact checksum is invalid.")
    manifest_bytes = manifest_path.read_bytes()
    if len(manifest_bytes) > MAX_REGISTRY_BYTES:
        raise PublicSourceError("PUBLICATION_MANIFEST_INVALID", "Manifest exceeds size limit.")
    artifact_bytes = artifact_path.read_bytes()
    if len(artifact_bytes) > MAX_ARTIFACT_BYTES:
        raise PublicSourceError("PUBLICATION_ARTIFACT_INVALID", "Artifact exceeds size limit.")
    actual_sha = _sha256_bytes(artifact_bytes)
    if actual_sha != expected_sha:
        del artifact_bytes
        raise PublicSourceError("PUBLICATION_INTEGRITY_INVALID", "Artifact checksum does not match its manifest.")
    try:
        artifact = json.loads(artifact_bytes)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        del artifact_bytes
        raise PublicSourceError("PUBLICATION_ARTIFACT_INVALID", "Artifact JSON is invalid.") from exc
    del artifact_bytes
    if not isinstance(artifact, dict):
        raise PublicSourceError("PUBLICATION_ARTIFACT_INVALID", "Artifact must be a JSON object.")
    if artifact.get("schema_version") != SCHEMA_VERSION:
        raise PublicSourceError("PUBLICATION_SCHEMA_UNSUPPORTED", "Artifact schema_version is unsupported.")
    if set(artifact) - {"schema_version", "source", "dataset", "observations", "trails"}:
        raise PublicSourceError("PUBLICATION_ARTIFACT_INVALID", "Artifact has unexpected top-level fields.")
    source_block = _validate_source_block(artifact.get("source"), expected_source_id=source_id)
    dataset = _validate_dataset(artifact.get("dataset"))
    manifest_dataset = manifest.get("dataset")
    if not isinstance(manifest_dataset, Mapping) or dict(manifest_dataset) != dataset:
        raise PublicSourceError("PUBLICATION_STALE_VERSION", "Artifact dataset version is stale or does not match its manifest.")
    if manifest.get("dataset") != dataset or manifest.get("manifest_version") is None:
        raise PublicSourceError("PUBLICATION_STALE_VERSION", "Manifest dataset metadata is incomplete or stale.")
    observations_raw = artifact.get("observations")
    if not isinstance(observations_raw, list):
        raise PublicSourceError("PUBLICATION_ARTIFACT_INVALID", "Artifact observations must be an array.")
    observations: list[dict[str, Any]] = []
    seen_observations: set[str] = set()
    for observation_raw in observations_raw:
        observation = _validate_observation(observation_raw, source_id=source_id)
        observation_id = str(observation["observation_id"])
        if observation_id in seen_observations:
            raise PublicSourceError("PUBLICATION_DUPLICATE_ID", f"Duplicate observation identifier: {observation_id}.")
        seen_observations.add(observation_id)
        observations.append(observation)
    if manifest.get("observation_count") != len(observations):
        raise PublicSourceError("PUBLICATION_STALE_VERSION", "Manifest observation_count does not match the artifact.")
    trails = _validate_trails(artifact.get("trails"), observation_ids=seen_observations)
    for scope, payload in (("artifact", artifact), ("manifest", manifest)):
        forbidden = _scan_forbidden(payload, path=scope)
        if forbidden:
            raise PublicSourceError("PUBLICATION_FORBIDDEN_CONTENT", forbidden[0])
    loaded = LoadedPublicSource(
        source_id=source_id,
        label="",
        disclosure="",
        adapter=GENERIC_ADAPTER,
        source=source_block,
        dataset=dataset,
        observations=tuple(observations),
        trails=trails,
        artifact_sha256=actual_sha,
        manifest_sha256=_sha256_bytes(manifest_bytes),
        channel=str(channel),
        artifact_path=artifact_path,
        manifest_path=manifest_path,
    )
    status = PublicSourceStatus(
        source_id=source_id,
        label="",
        status="available",
        artifact_sha256=actual_sha,
    )
    return loaded, status


def _default_naked_bible_descriptor() -> PublicSourceDescriptor:
    return PublicSourceDescriptor(
        source_id=NAKED_BIBLE_SOURCE_ID,
        label="Naked Bible Podcast",
        disclosure=NAKED_BIBLE_DISCLOSURE,
        adapter=NAKED_BIBLE_ADAPTER,
        enabled=True,
        source_domain=NAKED_BIBLE_SOURCE_ID,
    )


def _source_entry_paths(source_id: str, *, root: Path | None = None) -> tuple[Path, Path]:
    base = (root or artifact_root()) / source_id
    return base / f"{source_id}.public.json", base / f"{source_id}.manifest.json"


def _compute_signature(path: Path, entries: list[tuple[str, str, bool, Path, Path]]) -> tuple[Any, ...]:
    parts: list[Any] = [_file_stamp(path)]
    for source_id, _adapter, enabled, artifact_path, manifest_path in sorted(entries):
        parts.append((source_id, enabled, _file_stamp(artifact_path), _file_stamp(manifest_path)))
    return tuple(parts)


def _signature_entries(registry: Mapping[str, Any], root: Path) -> tuple[tuple[str, str, bool, Path, Path], ...]:
    entries: list[tuple[str, str, bool, Path, Path]] = []
    raw_sources = registry.get("sources")
    if isinstance(raw_sources, list):
        for entry in raw_sources:
            if not isinstance(entry, Mapping):
                continue
            source_id = str(entry.get("source_id") or "")
            adapter = str(entry.get("adapter") or "")
            if adapter != GENERIC_ADAPTER or not source_id:
                continue
            artifact_path, manifest_path = _source_entry_paths(source_id, root=root)
            entries.append((source_id, adapter, entry.get("enabled") is True, artifact_path, manifest_path))
    return tuple(entries)


def runtime_signature() -> tuple[Any, ...]:
    global _REGISTRY_CACHE
    path = registry_path()
    root = artifact_root()
    registry_stamp = _file_stamp(path)
    cache_key = (str(path), str(root), registry_stamp)
    with _LOCK:
        cached = _REGISTRY_CACHE
        if cached is not None and cached[0] == cache_key:
            entries = cached[1]
        else:
            try:
                registry = (
                    json.loads(path.read_text(encoding="utf-8"))
                    if registry_stamp[1] is not None
                    else {}
                )
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                registry = {}
            entries = _signature_entries(registry, root)
            _REGISTRY_CACHE = (cache_key, entries)
    parts: list[Any] = [registry_stamp]
    for source_id, _adapter, enabled, artifact_path, manifest_path in sorted(entries):
        parts.append((source_id, enabled, _file_stamp(artifact_path), _file_stamp(manifest_path)))
    return tuple(parts)


def _load_snapshot() -> PublicSourceSnapshot:
    path = registry_path()
    root = artifact_root()
    try:
        registry = _read_json_file(
            path,
            maximum=MAX_REGISTRY_BYTES,
            missing_code="REGISTRY_MISSING",
            invalid_code="REGISTRY_INVALID",
        )
    except PublicSourceError as exc:
        descriptor = _default_naked_bible_descriptor()
        signature = _compute_signature(path, [])
        return PublicSourceSnapshot(
            signature=signature,
            registry_error=exc.code,
            descriptors=(descriptor,),
            generic_sources=(),
            statuses=(PublicSourceStatus(descriptor.source_id, descriptor.label, "available"),),
        )
    if registry.get("schema_version") != SCHEMA_VERSION or not isinstance(registry.get("sources"), list):
        descriptor = _default_naked_bible_descriptor()
        return PublicSourceSnapshot(
            signature=_compute_signature(path, []),
            registry_error="REGISTRY_INVALID",
            descriptors=(descriptor,),
            generic_sources=(),
            statuses=(PublicSourceStatus(descriptor.source_id, descriptor.label, "available"),),
        )
    descriptors: list[PublicSourceDescriptor] = []
    loaded_sources: list[LoadedPublicSource] = []
    statuses: list[PublicSourceStatus] = []
    seen_ids: set[str] = set()
    naked_entry_seen = False
    entries_for_signature: list[tuple[str, str, bool, Path, Path]] = []
    registry_error = ""
    for entry in registry["sources"]:
        if not isinstance(entry, Mapping):
            registry_error = "REGISTRY_ENTRY_INVALID"
            continue
        source_id = str(entry.get("source_id") or "").strip()
        adapter = str(entry.get("adapter") or "").strip()
        enabled = entry.get("enabled") is True
        if not source_id or source_id in seen_ids:
            registry_error = "REGISTRY_DUPLICATE_SOURCE"
            continue
        seen_ids.add(source_id)
        if source_id == NAKED_BIBLE_SOURCE_ID:
            naked_entry_seen = True
        if adapter == GENERIC_ADAPTER:
            artifact_path, manifest_path = _source_entry_paths(source_id, root=root)
            entries_for_signature.append((source_id, adapter, enabled, artifact_path, manifest_path))
        if not enabled:
            continue
        if adapter not in SUPPORTED_ADAPTERS:
            statuses.append(PublicSourceStatus(source_id, source_id, "failed", "PUBLICATION_ADAPTER_UNSUPPORTED"))
            continue
        label = str(entry.get("label") or "").strip()
        disclosure = str(entry.get("disclosure") or "").strip()
        if not label:
            statuses.append(PublicSourceStatus(source_id, source_id, "failed", "PUBLICATION_SOURCE_LABEL_MISSING"))
            continue
        if adapter == NAKED_BIBLE_ADAPTER:
            descriptor = PublicSourceDescriptor(
                source_id=source_id,
                label=label,
                disclosure=disclosure or NAKED_BIBLE_DISCLOSURE,
                adapter=adapter,
                enabled=True,
                source_domain=str(entry.get("source_domain") or source_id),
            )
            descriptors.append(descriptor)
            statuses.append(PublicSourceStatus(source_id, label, "available"))
            continue
        if not disclosure:
            disclosure = DEFAULT_GENERIC_DISCLOSURE
        descriptor = PublicSourceDescriptor(
            source_id=source_id,
            label=label,
            disclosure=disclosure,
            adapter=adapter,
            enabled=True,
        )
        try:
            loaded, status = _validate_generic_source(source_id, root=root)
        except PublicSourceError as exc:
            statuses.append(PublicSourceStatus(source_id, label, "failed", exc.code))
            descriptors.append(descriptor)
            continue
        loaded = LoadedPublicSource(
            source_id=loaded.source_id,
            label=label,
            disclosure=disclosure,
            adapter=loaded.adapter,
            source=loaded.source,
            dataset=loaded.dataset,
            observations=loaded.observations,
            trails=loaded.trails,
            artifact_sha256=loaded.artifact_sha256,
            manifest_sha256=loaded.manifest_sha256,
            channel=loaded.channel,
            artifact_path=loaded.artifact_path,
            manifest_path=loaded.manifest_path,
        )
        loaded_sources.append(loaded)
        descriptors.append(descriptor)
        statuses.append(PublicSourceStatus(source_id, label, "available", artifact_sha256=loaded.artifact_sha256))
    if not naked_entry_seen:
        descriptors.insert(0, _default_naked_bible_descriptor())
        statuses.insert(0, PublicSourceStatus(NAKED_BIBLE_SOURCE_ID, "Naked Bible Podcast", "available"))
    return PublicSourceSnapshot(
        signature=_compute_signature(path, entries_for_signature),
        registry_error=registry_error,
        descriptors=tuple(descriptors),
        generic_sources=tuple(loaded_sources),
        statuses=tuple(statuses),
    )


def snapshot() -> PublicSourceSnapshot:
    """Return the current validated public source snapshot with bounded caching."""

    global _SNAPSHOT
    signature = runtime_signature()
    with _LOCK:
        cached = _SNAPSHOT
        if cached is not None and cached.signature == signature:
            return cached
        loaded = _load_snapshot()
        _LOAD_COUNTERS["builds"] = _LOAD_COUNTERS.get("builds", 0) + 1
        _SNAPSHOT = loaded
        return loaded


def clear_cache() -> None:
    global _REGISTRY_CACHE, _SNAPSHOT
    with _LOCK:
        _SNAPSHOT = None
        _REGISTRY_CACHE = None


def cache_build_count() -> int:
    with _LOCK:
        return int(_LOAD_COUNTERS.get("builds", 0))


def reset_diagnostics() -> None:
    with _LOCK:
        _LOAD_COUNTERS["builds"] = 0


def source_descriptor(source_id: str) -> PublicSourceDescriptor | None:
    return snapshot().descriptor(str(source_id or ""))


def enabled_generic_sources() -> tuple[LoadedPublicSource, ...]:
    return snapshot().generic_sources


def enabled_public_sources() -> list[dict[str, Any]]:
    """Return metadata for explicitly enabled sources, including the compatibility source."""

    result: list[dict[str, Any]] = []
    current = snapshot()
    for descriptor in current.descriptors:
        if not descriptor.enabled:
            continue
        if descriptor.adapter == NAKED_BIBLE_ADAPTER:
            result.append({
                "source_id": descriptor.source_id,
                "label": descriptor.label,
                "disclosure": descriptor.disclosure,
                "adapter": descriptor.adapter,
                "source_domain": descriptor.source_domain or descriptor.source_id,
                "status": "available",
                "observation_count": None,
                "artifact_version": "",
            })
            continue
        loaded = current.source(descriptor.source_id)
        if loaded is None:
            status = next((item for item in current.statuses if item.source_id == descriptor.source_id), None)
            result.append({
                "source_id": descriptor.source_id,
                "label": descriptor.label,
                "disclosure": descriptor.disclosure,
                "adapter": descriptor.adapter,
                "source_domain": descriptor.source_id,
                "status": "failed",
                "reason": status.reason if status else "PUBLICATION_SOURCE_UNAVAILABLE",
                "observation_count": 0,
                "artifact_version": "",
            })
            continue
        result.append({
            "source_id": descriptor.source_id,
            "label": descriptor.label,
            "disclosure": descriptor.disclosure,
            "adapter": descriptor.adapter,
            "source_domain": descriptor.source_id,
            "status": "available",
            "observation_count": len(loaded.observations),
            "artifact_version": loaded.dataset.get("source_artifact_version", ""),
            "source_name": loaded.source.get("name", ""),
            "attribution": loaded.source.get("attribution", ""),
            "rights_statement": loaded.source.get("rights_statement", ""),
            "channel": loaded.channel,
            "artifact_sha256": loaded.artifact_sha256,
        })
    return result


def generic_source_status_results() -> list[PublicSourceStatus]:
    return [
        status
        for status in snapshot().statuses
        if status.source_id != NAKED_BIBLE_SOURCE_ID
    ]


def public_source_signature() -> tuple[Any, ...]:
    """Stable dataset-version signature for public research cache invalidation."""

    return snapshot().signature


__all__ = [
    "DEFAULT_ARTIFACT_ROOT",
    "DEFAULT_REGISTRY_PATH",
    "DEFAULT_GENERIC_DISCLOSURE",
    "NAKED_BIBLE_ADAPTER",
    "NAKED_BIBLE_DISCLOSURE",
    "NAKED_BIBLE_SOURCE_ID",
    "PUBLICATION_STATUSES",
    "PublicSourceDescriptor",
    "PublicSourceError",
    "PublicSourceSnapshot",
    "PublicSourceStatus",
    "LoadedPublicSource",
    "artifact_root",
    "cache_build_count",
    "clear_cache",
    "enabled_generic_sources",
    "enabled_public_sources",
    "generic_source_status_results",
    "public_source_signature",
    "registry_path",
    "reset_diagnostics",
    "runtime_signature",
    "snapshot",
    "source_descriptor",
]
