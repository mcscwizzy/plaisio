"""Stable identifier rules and controlled episode identity reconciliation."""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping
from urllib.parse import urlparse

from .fingerprints import canonical_json, sha256_text

SOURCE_ID_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
HEX8_RE = re.compile(r"^[0-9a-f]{8}$")
DEFAULT_EPISODE_PREFIX = "{source_id}:ep-"

KNOWN_EPISODE_ID_PATTERNS = {
    "naked-bible-podcast": re.compile(r"^nbp-[0-9a-f]{12}$"),
}


def is_hex64(value: Any) -> bool:
    return isinstance(value, str) and bool(HEX64_RE.fullmatch(value))


def is_valid_source_id(value: Any) -> bool:
    return isinstance(value, str) and bool(SOURCE_ID_RE.fullmatch(value))


def is_valid_series_id(value: Any, source_id: str) -> bool:
    return (
        isinstance(value, str)
        and value.startswith(f"{source_id}:")
        and bool(SLUG_RE.fullmatch(value[len(source_id) + 1:]))
    )


def is_valid_person_id(value: Any, source_id: str) -> bool:
    return (
        isinstance(value, str)
        and value.startswith(f"{source_id}:person:")
        and bool(SLUG_RE.fullmatch(value[len(source_id) + 1 + len("person:"):]))
    )


def is_valid_new_observation_id(value: Any, source_id: str) -> bool:
    prefix = f"{source_id}:obs:"
    return (
        isinstance(value, str)
        and value.startswith(prefix)
        and bool(SLUG_RE.fullmatch(value[len(prefix):]))
    )


def is_valid_legacy_observation_id(value: Any) -> bool:
    return isinstance(value, str) and bool(SLUG_RE.fullmatch(value))


def is_valid_locator_id(value: Any, episode_id: str) -> bool:
    if not isinstance(value, str):
        return False
    prefix = f"{episode_id}:loc:"
    return value.startswith(prefix) and value[len(prefix):].isdigit()


def is_valid_proposal_id(value: Any, source_id: str, job_id: str) -> bool:
    if not isinstance(value, str):
        return False
    prefix = f"{source_id}:prop:{job_id}:"
    if not value.startswith(prefix):
        return False
    rest = value[len(prefix):]
    return bool(re.search(r"^.+:[0-9a-f]{8}$", rest))


def episode_id_policy(source: Mapping[str, Any]) -> dict[str, Any]:
    policy = source.get("episode_id_policy")
    return dict(policy) if isinstance(policy, Mapping) else {}


def episode_id_prefix(source: Mapping[str, Any]) -> str:
    policy = episode_id_policy(source)
    prefix = policy.get("prefix")
    if isinstance(prefix, str) and prefix:
        return prefix
    source_id = str(source.get("source_id") or "")
    return DEFAULT_EPISODE_PREFIX.format(source_id=source_id)


def episode_id_pattern(source: Mapping[str, Any]) -> re.Pattern[str]:
    policy = episode_id_policy(source)
    pattern = policy.get("pattern")
    if isinstance(pattern, str) and pattern:
        try:
            return re.compile(pattern)
        except re.error:
            pass
    prefix = episode_id_prefix(source)
    return re.compile(rf"^{re.escape(prefix)}[a-z0-9][a-z0-9-]*$")


def is_valid_episode_id(value: Any, source: Mapping[str, Any]) -> bool:
    if not isinstance(value, str) or not value:
        return False
    return bool(episode_id_pattern(source).fullmatch(value))


def canonical_episode_url(url: Any) -> str | None:
    if not isinstance(url, str) or not url.strip():
        return None
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return url.strip().rstrip("/").lower()


def derive_episode_id(
    *,
    source_id: str,
    source_guid: str | None,
    episode_url: str | None,
    title: str | None,
    source: Mapping[str, Any] | None = None,
) -> str:
    """Derive a stable episode ID for a new episode.

    The source-provided GUID is the primary identity input. The canonical URL
    is the fallback. A title is used only for a URL-less and GUID-less legacy
    record. Existing IDs are never re-derived.
    """

    prefix = episode_id_prefix(source) if source is not None else f"{source_id}:ep-"
    guid = source_guid.strip() if isinstance(source_guid, str) and source_guid.strip() else None
    canonical_url = canonical_episode_url(episode_url)
    if guid:
        identity = {"identity": "source_guid", "source_id": source_id, "value": guid}
    elif canonical_url:
        identity = {"identity": "canonical_episode_url", "source_id": source_id, "value": canonical_url}
    else:
        identity = {
            "identity": "title_fallback",
            "source_id": source_id,
            "value": str(title or "").strip().lower(),
        }
    digest = sha256_text(canonical_json(identity))[:12]
    return f"{prefix}{digest}"


def _url_variants(episode: Mapping[str, Any]) -> list[str]:
    values: list[str] = []
    for key in ("episode_url",):
        canonical = canonical_episode_url(episode.get(key))
        if canonical:
            values.append(canonical)
    for alias in episode.get("identity_aliases") or []:
        if isinstance(alias, str):
            canonical_alias = canonical_episode_url(alias)
            if canonical_alias:
                values.append(canonical_alias)
    return values


def _observed_aliases(observed: Mapping[str, Any]) -> list[str]:
    aliases: list[str] = []
    for value in observed.get("identity_aliases") or []:
        if isinstance(value, str) and value.strip() and value not in aliases:
            aliases.append(value)
    return aliases


def reconcile_episode_identity(
    existing_episodes: Iterable[Mapping[str, Any]],
    observed: Mapping[str, Any],
    *,
    source: Mapping[str, Any],
    manual_identity_map: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Reconcile observed episode metadata with existing stable IDs.

    Resolution order:

    1. explicit ``episode_id`` match;
    2. manual identity map (observed episode URL or GUID -> existing ID);
    3. source-provided GUID match;
    4. current URL or stored identity-alias URL match.

    A URL or metadata change never renumbers a matched episode. The previous
    URL and GUID are retained in ``identity_aliases``. Without a GUID, URL, or
    manual mapping, a new ID is issued and the record is reported as new.
    """

    source_id = str(source.get("source_id") or "")
    existing_list = [dict(item) for item in existing_episodes if isinstance(item, Mapping)]
    by_id = {str(item.get("episode_id") or item.get("id") or ""): item for item in existing_list}
    observed_id = str(observed.get("episode_id") or "")
    observed_guid = observed.get("source_guid") if isinstance(observed.get("source_guid"), str) else None
    observed_guid = observed_guid.strip() if observed_guid and observed_guid.strip() else None
    observed_url = canonical_episode_url(observed.get("episode_url"))
    manual = manual_identity_map or {}

    matched: Mapping[str, Any] | None = None
    matched_by: str | None = None
    if observed_id and observed_id in by_id:
        matched = by_id[observed_id]
        matched_by = "episode_id"
    if matched is None:
        for key in (observed_guid, observed.get("episode_url"), observed_url):
            if isinstance(key, str) and key in manual and manual[key] in by_id:
                matched = by_id[manual[key]]
                matched_by = "manual"
                break
    if matched is None and observed_guid:
        for item in existing_list:
            existing_guid = item.get("source_guid")
            aliases = {str(alias) for alias in item.get("identity_aliases") or []}
            if (isinstance(existing_guid, str) and existing_guid.strip() == observed_guid) or observed_guid in aliases:
                matched = item
                matched_by = "source_guid"
                break
    if matched is None and observed_url:
        for item in existing_list:
            if observed_url in _url_variants(item):
                matched = item
                matched_by = "episode_url" if observed_url == canonical_episode_url(item.get("episode_url")) else "identity_alias"
                break

    if matched is not None:
        episode_id = str(matched.get("episode_id") or matched.get("id"))
        record = dict(matched)
        aliases = _observed_aliases(matched)
        previous_url = matched.get("episode_url")
        previous_guid = matched.get("source_guid")
        if isinstance(previous_url, str) and observed_url and canonical_episode_url(previous_url) != observed_url:
            if previous_url not in aliases:
                aliases.append(previous_url)
        if isinstance(previous_guid, str) and observed_guid and previous_guid != observed_guid:
            if previous_guid not in aliases:
                aliases.append(previous_guid)
        for alias in _observed_aliases(observed):
            if alias not in aliases:
                aliases.append(alias)
        for key, value in observed.items():
            if key in {"episode_id", "identity_aliases"}:
                continue
            record[key] = value
        if aliases:
            record["identity_aliases"] = aliases
        record["episode_id"] = episode_id
        record["identity_basis"] = matched_by
        return {
            "episode_id": episode_id,
            "matched_by": matched_by,
            "identity_changed": bool(aliases),
            "record": record,
        }

    episode_id = derive_episode_id(
        source_id=source_id,
        source_guid=observed_guid,
        episode_url=observed.get("episode_url"),
        title=observed.get("title"),
        source=source,
    )
    record = dict(observed)
    record["episode_id"] = episode_id
    record["identity_basis"] = (
        "source_guid" if observed_guid else "canonical_episode_url" if observed_url else "title_fallback"
    )
    return {
        "episode_id": episode_id,
        "matched_by": "new",
        "identity_changed": True,
        "record": record,
    }


__all__ = [
    "DEFAULT_EPISODE_PREFIX",
    "HEX64_RE",
    "KNOWN_EPISODE_ID_PATTERNS",
    "SLUG_RE",
    "SOURCE_ID_RE",
    "canonical_episode_url",
    "derive_episode_id",
    "episode_id_pattern",
    "episode_id_policy",
    "episode_id_prefix",
    "is_hex64",
    "is_valid_episode_id",
    "is_valid_legacy_observation_id",
    "is_valid_locator_id",
    "is_valid_new_observation_id",
    "is_valid_person_id",
    "is_valid_proposal_id",
    "is_valid_series_id",
    "is_valid_source_id",
    "reconcile_episode_identity",
]
