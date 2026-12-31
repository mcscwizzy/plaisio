"""Offline pack manifest helpers for the BHF web PWA."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from bhf_agent.bible import DATA_PATH as ASV_DATA_PATH
from bhf_agent.bible import KJV_DATA_PATH
from bhf_agent.archaeology import media_can_bundle
from bhf_agent.ckl import load_canonical_library
from framework.canonical_library import load_framework_version_fingerprint
from bhf_agent.study_db import list_archaeology_items, list_archaeology_media, list_archaeology_sites

from .map_service import (
    get_archaeology_markers,
    get_biblical_place_markers,
    get_historical_layers,
    get_map_catalog,
    get_map_routes,
    get_manuscript_markers,
    get_political_context_layers,
)
from .routes.canonical import _serialize_object_detail
from .services import podcast_public
from .services.naked_bible import public_observations as naked_bible_public_observations
from bhf_agent.study_db import get_source, list_sources


PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parent


def build_offline_manifest() -> dict[str, Any]:
    """Describe cacheable app data and offline boundaries for the browser."""

    static_root = PACKAGE_DIR / "static"
    ckl_root = REPO_ROOT / "framework" / "canonical_library"
    sources_root = REPO_ROOT / "sources"
    lexicon_pack = _lexicon_pack_metadata(static_root)
    podcast_public_pack = _podcast_public_pack_metadata(static_root)
    core_static_size = max(
        0,
        _safe_size(static_root) - _safe_size(static_root / "data" / "lexicon"),
    )

    return {
        "schema_version": 1,
        "app": "bhf-bible-reader",
        "version_fingerprint": load_framework_version_fingerprint(),
        "offline_boundary": {
                "available": [
                "app_shell",
                "installed_translations",
                "local_bible_search",
                "canonical_library",
                "maps",
                "archaeology",
                "lexicon",
                "podcast_public",
                "notes",
                "highlights",
                "saved_studies",
                "commentary",
            ],
            "device_only": [
                "notes",
                "highlights",
                "saved_studies",
                "imported_translations",
            ],
            "requires_online_or_local_runtime": [
                "translation_downloads",
                "licensed_provider_content",
            ],
        },
        "packs": [
            {
                "id": "core",
                "label": "Reader core",
                "required": True,
                "strategy": "precache",
                "size_bytes": core_static_size + _safe_file_size(ASV_DATA_PATH) + _safe_file_size(KJV_DATA_PATH),
                "routes": [
                    "/",
                    "/offline",
                    "/manifest.webmanifest",
                    "/api/offline/manifest",
                    "/api/offline/packs/{pack_id}",
                    "/api/translations",
                    "/api/translations/installed",
                    "/api/translations/{translation_id}/offline-data",
                    "/api/bible/books",
                    "/api/commentary/",
                ],
                "assets": [
                    "/static/style.css",
                    "/static/theme-init.js",
                    "/static/runtime-config.js",
                    "/static/styles/theme.css",
                    "/static/styles/companion.css",
                    "/static/styles/discoveries.css",
                    "/static/api/http.js",
                    "/static/offline/db.js",
                    "/static/reader-selection.js",
                    "/static/reader-navigation.js",
                    "/static/htmx-lite.js",
                    "/static/htmx-study-panels.js",
                    "/static/htmx-search.js",
                    "/static/study-recommendations.js",
                    "/static/companion-context.js",
                    "/static/companion-context-controller.js",
                    "/static/saved-passage-state.js",
                    "/static/companion-history.js",
                    "/static/companion-viewport.js",
                    "/static/companion-sheet.js",
                    "/static/resource-router.js",
                    "/static/companion-discoveries.js",
                    "/static/study-companion.js",
                    "/static/pwa.js",
                    "/static/icons/icon.svg",
                    "/static/icons/icon-192.png",
                    "/static/icons/icon-512.png",
                    "/static/icons/maskable.png",
                    "/static/icons/apple-touch-icon.png",
                    "/static/styles/fonts.css",
                    "/static/fonts/literata-regular.woff2",
                    "/static/fonts/literata-italic.woff2",
                    "/static/fonts/source-serif-4-regular.woff2",
                    "/static/fonts/source-serif-4-italic.woff2",
                    "/static/fonts/lexend-regular.woff2",
                    "/static/fonts/atkinson-hyperlegible-regular.woff2",
                    "/static/fonts/atkinson-hyperlegible-italic.woff2",
                    "/static/fonts/opendyslexic-regular.woff2",
                    "/static/fonts/opendyslexic-italic.woff2",
                    "/static/vendor/leaflet/leaflet.css",
                    "/static/vendor/leaflet/leaflet.js",
                    "/static/vendor/leaflet/leaflet.js.map",
                    "/static/vendor/leaflet/images/layers-2x.png",
                    "/static/vendor/leaflet/images/layers.png",
                    "/static/vendor/leaflet/images/marker-icon-2x.png",
                    "/static/vendor/leaflet/images/marker-icon.png",
                    "/static/vendor/leaflet/images/marker-shadow.png",
                ],
            },
            {
                "id": "study",
                "label": "Canonical study library",
                "required": False,
                "strategy": "on_demand",
                "size_bytes": _safe_size(ckl_root / "objects"),
                "routes": [
                    "/api/canonical/search",
                    "/api/canonical/objects/",
                    "/api/study/actions",
                    "/api/study/companion-context",
                ],
            },
            {
                "id": "maps",
                "label": "Maps and journeys",
                "required": False,
                "strategy": "on_demand",
                "size_bytes": _safe_size(static_root / "data") + _safe_size(static_root / "maps"),
                "routes": [
                    "/api/maps/catalog",
                    "/api/maps/biblical-places",
                    "/api/maps/archaeology",
                    "/api/maps/manuscripts",
                    "/api/maps/routes",
                    "/api/maps/historical-layers",
                    "/api/maps/political-context",
                    "/api/maps/search",
                    "/api/maps/places-for-passage",
                    "/api/maps/routes-for-passage",
                    "/api/maps/related-passages-for-place",
                    "/api/maps/archaeology-for-passage",
                    "/api/archaeology/for-passage",
                    "/api/archaeology",
                    "/api/archaeology/search",
                    "/api/archaeology/items/{id}",
                    "/api/archaeology/sites/{id}",
                    "/api/maps/manuscripts-for-passage",
                    "/api/maps/political-context-for-passage",
                ],
            },
            {
                "id": "sources",
                "label": "Source library",
                "required": False,
                "strategy": "installable_pack",
                "size_bytes": _safe_size(sources_root),
                "routes": [
                    "/sources",
                    "/sources/",
                    "/api/sources",
                    "/api/sources/",
                ],
            },
            {
                "id": "archaeology",
                "label": "Archaeology evidence",
                "required": False,
                "strategy": "installable_pack",
                "size_bytes": _safe_size(static_root / "data" / "archaeology"),
                "routes": [
                    "/archaeology",
                    "/api/archaeology",
                    "/api/archaeology/search",
                    "/api/archaeology/for-passage",
                    "/api/archaeology/items/{id}",
                    "/api/archaeology/sites/{id}",
                    "/api/maps/archaeology",
                ],
            },
            lexicon_pack,
            podcast_public_pack,
        ],
        "client_stores": [
            "apiResponses",
            "translations",
            "chapters",
            "searches",
            "notes",
            "highlights",
            "savedStudies",
            "mutationQueue",
            "metadata",
            "mapStudies",
            "tombstones",
            "commentary",
            "lexiconPack",
        ],
        "offline_mutations": [
            "POST /api/map-notes",
            "PUT /api/settings/reader",
        ],
    }


def build_offline_pack(
    pack_id: str,
    *,
    study_db_path: str | Path,
    canonical_library_provider: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    """Return installable offline pack data for a known pack id."""

    normalized = str(pack_id or "").strip().lower()
    manifest = build_offline_manifest()
    pack_entry = next((pack for pack in manifest["packs"] if pack["id"] == normalized), None)
    if pack_entry is None:
        raise ValueError(f"unknown offline pack: {pack_id}")

    if normalized == "study":
        library = canonical_library_provider() if canonical_library_provider is not None else load_canonical_library()
        return _build_study_pack(pack_entry, library=library)
    if normalized == "maps":
        return _build_maps_pack(pack_entry, study_db_path=study_db_path)
    if normalized == "core":
        return {
            "schema_version": 1,
            "pack_id": "core",
            "label": pack_entry["label"],
            "strategy": pack_entry["strategy"],
            "routes": [],
            "assets": pack_entry.get("assets", []),
            "responses": [],
        }
    if normalized == "sources":
        return _build_sources_pack(pack_entry, study_db_path=study_db_path)
    if normalized == "archaeology":
        return _build_archaeology_pack(pack_entry, study_db_path=study_db_path)
    if normalized == "lexicon":
        return {
            "schema_version": 1,
            "pack_id": "lexicon",
            "label": pack_entry["label"],
            "strategy": pack_entry["strategy"],
            "pack_version": pack_entry.get("pack_version"),
            "dataset_logical_sha256": pack_entry.get("dataset_logical_sha256"),
            "size_bytes": pack_entry.get("size_bytes", 0),
            "url": pack_entry.get("url"),
            "sha256": pack_entry.get("sha256"),
            "auto_download": False,
            "requires_explicit_install": True,
            "routes": pack_entry.get("routes", []),
            "limitations": pack_entry.get("limitations", {}),
        }
    if normalized == "podcast_public":
        return _build_podcast_public_pack(pack_entry)
    raise ValueError(f"unknown offline pack: {pack_id}")


def _build_study_pack(pack_entry: dict[str, Any], *, library: Any) -> dict[str, Any]:
    objects = [
        _serialize_object_detail(obj, library, browse=True)
        for obj in sorted(
            (obj for obj in library.objects_by_id.values() if obj.type != "archaeology"),
            key=lambda item: (-int(item.importance), item.type, item.title, item.id),
        )
    ]
    browse_results = objects[:25]
    return {
        "schema_version": 1,
        "pack_id": "study",
        "label": pack_entry["label"],
        "strategy": pack_entry["strategy"],
        "version_fingerprint": load_framework_version_fingerprint(),
        "objects": objects,
        "responses": [
            {
                "url": "/api/canonical/search?",
                "payload": {
                    "query": "",
                    "limit": 12,
                    "filters": {
                        "type": "all",
                        "review_status": "all",
                        "content_status": "all",
                        "include_placeholders": True,
                    },
                    "metadata": {
                        "retrieval_method": "offline_pack",
                        "topic_count": len(browse_results),
                        "query": "",
                        "max_results": 12,
                    },
                    "results": browse_results[:12],
                },
            }
        ],
    }


def _build_maps_pack(pack_entry: dict[str, Any], *, study_db_path: str | Path) -> dict[str, Any]:
    path = str(study_db_path)
    responses = [
        {"url": "/api/maps/catalog", "payload": get_map_catalog(path=path)},
        {"url": "/api/maps/biblical-places", "payload": {"markers": get_biblical_place_markers(path=path)}},
        {"url": "/api/maps/archaeology", "payload": {"markers": get_archaeology_markers(path=path)}},
        {"url": "/api/maps/manuscripts", "payload": {"markers": get_manuscript_markers(path=path)}},
        {"url": "/api/maps/routes", "payload": {"routes": get_map_routes(path=path)}},
        {"url": "/api/maps/historical-layers", "payload": {"layers": get_historical_layers(path=path)}},
        {"url": "/api/maps/political-context", "payload": {"layers": get_political_context_layers(path=path)}},
    ]
    return {
        "schema_version": 1,
        "pack_id": "maps",
        "label": pack_entry["label"],
        "strategy": pack_entry["strategy"],
        "version_fingerprint": load_framework_version_fingerprint(),
        "responses": responses,
    }


def _build_sources_pack(pack_entry: dict[str, Any], *, study_db_path: str | Path) -> dict[str, Any]:
    path = str(study_db_path)
    sources = list_sources(path=path)
    details = []
    responses = [{"url": "/api/sources", "payload": {"sources": sources}}]
    for source in sources:
        source_id = str(source.get("id") or "").strip()
        if not source_id:
            continue
        detail = get_source(source_id, path=path)
        details.append(detail)
        responses.append({"url": f"/api/sources/{source_id}", "payload": detail})
    return {
        "schema_version": 1,
        "pack_id": "sources",
        "label": pack_entry["label"],
        "strategy": pack_entry["strategy"],
        "version_fingerprint": load_framework_version_fingerprint(),
        "sources": sources,
        "details": details,
        "responses": responses,
        "deferred": True,
    }


def _build_archaeology_pack(pack_entry: dict[str, Any], *, study_db_path: str | Path) -> dict[str, Any]:
    path = str(study_db_path)
    sites = list_archaeology_sites(path=path)
    items = list_archaeology_items(path=path)
    media = [
        candidate
        for item in items
        for candidate in item.get("media", [])
        if media_can_bundle(candidate)
    ]
    site_details = [
        {
            key: site.get(key)
            for key in (
                "id", "name", "site_type", "period", "periods", "latitude", "longitude",
                "modern_location", "ancient_region", "description", "confidence", "source_id",
                "source", "source_name", "source_url", "source_type", "license", "notes", "scripture_links",
                "media",
            )
        }
        for site in sites
    ]
    item_details = [
        {
            key: item.get(key)
            for key in (
                "id", "site_id", "name", "item_type", "period", "periods", "relationship",
                "why_it_matters", "bhf_caution", "evidence_details", "confidence", "source_id", "source", "source_name",
                "source_url", "source_type", "license", "notes", "scripture_links", "media",
            )
        }
        for item in items
    ]
    responses = [
        {"url": "/api/maps/archaeology", "payload": {"markers": get_archaeology_markers(path=path)}},
    ]
    for item in item_details:
        responses.append({"url": f"/api/archaeology/items/{item['id']}", "payload": item})
    for site in site_details:
        responses.append({"url": f"/api/archaeology/sites/{site['id']}", "payload": site})
    return {
        "schema_version": 1,
        "pack_id": "archaeology",
        "label": pack_entry["label"],
        "strategy": pack_entry["strategy"],
        "version_fingerprint": load_framework_version_fingerprint(),
        "rights_policy": "Only explicitly redistributable and cacheable media are included.",
        "sites": site_details,
        "items": item_details,
        "media": media,
        "responses": responses,
    }


def build_public_podcast_projection() -> dict[str, Any]:
    """Build the deterministic offline/read-only public podcast projection.

    Only verified public artifacts and public Naked Bible observations enter this
    projection. No transcripts, drafts, private editor files, or ingestion state
    are read.
    """

    snapshot = podcast_public.snapshot()
    sources: list[dict[str, Any]] = []
    observations: list[dict[str, Any]] = []
    trails: list[dict[str, Any]] = []
    enabled_metadata = {
        entry["source_id"]: entry for entry in podcast_public.enabled_public_sources()
        if entry.get("status") == "available"
    }
    for entry in enabled_metadata.values():
        if entry.get("adapter") == podcast_public.NAKED_BIBLE_ADAPTER:
            continue
        sources.append(entry)
    naked_descriptor = snapshot.descriptor(podcast_public.NAKED_BIBLE_SOURCE_ID)
    if naked_descriptor is not None and naked_descriptor.enabled:
        sources.insert(0, {
            "source_id": naked_descriptor.source_id,
            "label": naked_descriptor.label,
            "disclosure": naked_descriptor.disclosure,
            "adapter": naked_descriptor.adapter,
            "source_domain": naked_descriptor.source_domain or naked_descriptor.source_id,
            "status": "available",
            "observation_count": None,
            "artifact_version": "naked-bible-compatibility",
        })
        for observation in naked_bible_public_observations():
            if observation.get("publication_status") not in podcast_public.PUBLICATION_STATUSES:
                continue
            observations.append({
                "source_id": naked_descriptor.source_id,
                "source_label": naked_descriptor.label,
                "disclosure": naked_descriptor.disclosure,
                "observation": observation,
            })
        for trail in _naked_bible_public_trails():
            trails.append({
                "source_id": naked_descriptor.source_id,
                "source_label": naked_descriptor.label,
                "disclosure": naked_descriptor.disclosure,
                "trail": trail,
            })
    for source in snapshot.generic_sources:
        metadata = enabled_metadata.get(source.source_id)
        if metadata is not None:
            sources.append(metadata)
        else:
            sources.append({
                "source_id": source.source_id,
                "label": source.label,
                "disclosure": source.disclosure,
                "adapter": source.adapter,
                "source_domain": source.source_id,
                "status": "available",
                "observation_count": len(source.observations),
                "artifact_version": source.dataset.get("source_artifact_version", ""),
            })
        for observation in source.observations:
            observations.append({
                "source_id": source.source_id,
                "source_label": source.label,
                "disclosure": source.disclosure,
                "observation": observation,
            })
        for trail in source.trails:
            trails.append({
                "source_id": source.source_id,
                "source_label": source.label,
                "disclosure": source.disclosure,
                "trail": trail,
            })
    return {
        "schema_version": "1.0",
        "offline_pack": "podcast_public",
        "live_ingestion_required": False,
        "sources": sorted(sources, key=lambda entry: entry["source_id"]),
        "observations": observations,
        "trails": trails,
        "observation_count": len(observations),
        "trail_count": len(trails),
        "disclosure": (
            "Published podcast research is AI-assisted unless a review label says otherwise; "
            "it is not formally reviewed scholarship. Recorded qualifications, competing "
            "interpretations, and official episode links remain part of each observation."
        ),
    }


def _naked_bible_public_trails() -> list[dict[str, Any]]:
    try:
        from .services.naked_bible import public_trails

        return list(public_trails())
    except Exception:  # noqa: BLE001 - offline projection keeps Naked Bible source-local
        return []


def _podcast_public_pack_metadata(static_root: Path) -> dict[str, Any]:
    try:
        snapshot = podcast_public.snapshot()
        generic_bytes = sum(
            _safe_file_size(source.artifact_path) + _safe_file_size(source.manifest_path)
            for source in snapshot.generic_sources
        )
        has_enabled = bool(snapshot.generic_sources) or any(
            descriptor.source_id == podcast_public.NAKED_BIBLE_SOURCE_ID and descriptor.enabled
            for descriptor in snapshot.descriptors
        )
    except Exception:  # noqa: BLE001 - manifest remains valid if a public source is broken
        generic_bytes = 0
        has_enabled = True
    naked_bytes = sum(
        _safe_file_size(PACKAGE_DIR / "data" / filename)
        for filename in (
            "naked_bible_public.json",
            "naked_bible_public_beta.json",
            "naked_bible_community_beta.json",
        )
    )
    return {
        "id": "podcast_public",
        "label": "Podcast research",
        "required": False,
        "strategy": "installable_pack",
        "description": (
            "Optional public podcast research projection for offline reading. "
            "Does not download transcripts, drafts, or private ingestion state."
        ),
        "size_bytes": int(naked_bytes + generic_bytes),
        "auto_download": False,
        "requires_explicit_install": True,
        "availability": "available" if has_enabled else "unavailable",
        "routes": [
            "/api/research/podcast-sources",
            "/api/research/podcast-sources/offline",
            "/api/research/podcast-sources/{source_id}/observations/{observation_id}",
        ],
    }


def _build_podcast_public_pack(pack_entry: dict[str, Any]) -> dict[str, Any]:
    projection = build_public_podcast_projection()
    metadata = {
        "schema_version": "1.0",
        "sources": projection["sources"],
        "observation_count": projection["observation_count"],
        "trail_count": projection["trail_count"],
    }
    return {
        "schema_version": 1,
        "pack_id": "podcast_public",
        "label": pack_entry["label"],
        "strategy": pack_entry["strategy"],
        "version_fingerprint": load_framework_version_fingerprint(),
        "source_ids": [entry["source_id"] for entry in projection["sources"]],
        "observation_count": projection["observation_count"],
        "trail_count": projection["trail_count"],
        "routes": pack_entry.get("routes", []),
        "responses": [
            {"url": "/api/research/podcast-sources/offline", "payload": projection},
            {"url": "/api/research/podcast-sources", "payload": metadata},
        ],
        "deferred": True,
    }


def _lexicon_pack_metadata(static_root: Path) -> dict[str, Any]:
    manifest_path = static_root / "data" / "lexicon" / "lexicon-pack.manifest.json"
    base: dict[str, Any] = {
        "id": "lexicon",
        "label": "Offline Lexicon",
        "required": False,
        "strategy": "installable_pack",
        "description": (
            "Optional compressed lexical dataset for offline Strong's, lemma, "
            "transliteration, concordance, verse-token, Word Study, and alignment use."
        ),
        "size_bytes": 0,
        "pack_version": None,
        "dataset_logical_sha256": None,
        "url": "/static/data/lexicon/lexicon-pack.json.gz",
        "sha256": None,
        "format_version": 1,
        "auto_download": False,
        "requires_explicit_install": True,
        "budget_bytes": 10_000_000,
        "availability": "unavailable",
        "routes": [
            "/api/lexicon/search",
            "/api/lexicon/entry",
            "/api/lexicon/entries/{entry_id}",
            "/api/lexicon/concordance",
            "/api/lexicon/verse-tokens",
            "/api/lexicon/options",
        ],
        "limitations": {
            "semantic_domains": (
                "No license-cleared semantic-domain dataset is included."
            ),
            "ckl_word_studies": "Curated CKL research links are online-only.",
        },
    }
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return base
    if not isinstance(manifest, dict):
        return base
    base.update(
        {
            "size_bytes": int(manifest.get("bytes") or 0),
            "pack_version": manifest.get("pack_version"),
            "dataset_logical_sha256": manifest.get("dataset_logical_sha256"),
            "url": manifest.get("url") or base["url"],
            "sha256": manifest.get("sha256"),
            "format_version": int(manifest.get("format_version") or 1),
            "counts": manifest.get("counts") or {},
            "books": manifest.get("books") or [],
            "languages": manifest.get("languages") or [],
            "limitations": manifest.get("limitations") or base["limitations"],
            "availability": "available",
        }
    )
    return base


def _safe_size(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        return _safe_file_size(path)
    total = 0
    for item in path.rglob("*"):
        if item.is_file():
            total += _safe_file_size(item)
    return total


def _safe_file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0
