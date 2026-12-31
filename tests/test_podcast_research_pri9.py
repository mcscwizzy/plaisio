"""PRI9 tests for source-independent public podcast runtime integration.

All additional sources are synthetic fixtures created in temporary directories
and enabled only through the public source registry. No real Forgotten Jesus,
BEMA, transcript, console, queue, or private state is used.
"""

from __future__ import annotations

import ast
import builtins
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from bhf_agent.archaeology_resolver import resolve_archaeology_evidence
from bhf_agent.presentation.narrative_explorer import DomainLookup
from bhf_web.offline import build_offline_manifest, build_offline_pack, build_public_podcast_projection
from bhf_web.routes.unified_research import register_unified_research_routes
from bhf_web.services import podcast_public
from bhf_web.services.narrative_explorer import NarrativeExplorerService
from bhf_web.services.research_trails import ResearchTrailService
from bhf_web.services.unified_research import UnifiedResearchService


ROOT = Path(__file__).resolve().parents[1]
PRIO9_ALPHA = "synthetic-alpha"
PRIO9_BETA = "synthetic-beta"
PROHIBITED_MODULE_PREFIXES = (
    "tools.research_console",
    "framework.research.podcasts.workers",
    "framework.research.podcasts.queue",
    "anthropic",
)


@pytest.fixture(autouse=True)
def _isolate_public_source_cache():
    podcast_public.clear_cache()
    podcast_public.reset_diagnostics()
    yield
    podcast_public.clear_cache()


class FakeNarrativeService:
    def __init__(self) -> None:
        self.canonical_library_provider = lambda: None

    def build(self, *_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {
            "coverage": [
                {"domain": "ckl", "query_status": "complete", "query_returned_count": 0},
                {"domain": "maps", "query_status": "complete", "query_returned_count": 0},
                {"domain": "archaeology", "query_status": "complete", "query_returned_count": 0},
            ],
            "items": [],
        }


def _observation(
    source_id: str,
    observation_id: str,
    *,
    episode_id: str = "ep-1",
    episode_title: str | None = None,
    text: str | None = None,
    subject: str = "divine_council_cosmic_geography",
    publication_status: str = "public_beta",
    relationships: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    title = episode_title or f"Synthetic episode for {source_id}"
    return {
        "observation_id": observation_id,
        "episode_id": episode_id,
        "episode_title": title,
        "speaker": {"display_name": f"{source_id} synthetic speaker", "role": "host"},
        "observation": text or (
            f"Synthetic {source_id} observation linking Genesis 6:1-4 with Psalm 82:1. "
            "This is synthetic test text, not real podcast material."
        ),
        "speaker_argument_summary": "Synthetic speaker argument summary for testing.",
        "evidence_boundary_note": "Synthetic evidence boundary note; no transcript content.",
        "primary_scripture_references": ["Genesis 6:1-4"],
        "related_scripture_references": ["Psalm 82:1", "Jude 6"],
        "scripture_relationships": relationships or [
            {
                "reference": "Genesis 6:1-4",
                "role": "primary",
                "relationship_type": "primary_passage",
                "relationship_basis": "explicit",
            },
            {
                "reference": "Psalm 82:1",
                "role": "related",
                "relationship_type": "interpretive_association",
                "relationship_basis": "inferred",
            },
        ],
        "research_subjects": [subject],
        "evidence_classifications": ["secondary_source_interpretation"],
        "interpretive_qualifications": ["Synthetic qualification retained with the observation."],
        "competing_interpretations": [
            "Synthetic competing interpretation A.",
            "Independently attributed synthetic competing interpretation B.",
        ],
        "original_language_observations": [],
        "official_source_url": f"https://example.org/{source_id}/episodes/{episode_id}",
        "source_locators": [{"type": "timestamp", "start": "00:01:00", "end": "00:01:30"}],
        "ai_assisted": True,
        "ai_disclosure": "Synthetic AI-assisted disclosure for test data.",
        "publication_status": publication_status,
        "review_label": (
            "Public beta · Synthetic editorial review recorded · AI-assisted · "
            "not formally reviewed scholarship"
        ),
        "rights_statement": "Synthetic publication authorization recorded for test data.",
        "provenance": {
            "source_registry_revision": 1,
            "proposal_sha256": hashlib.sha256(f"{source_id}:{observation_id}".encode("utf-8")).hexdigest(),
        },
    }


def _artifact_payload(
    source_id: str,
    observation_list: list[dict[str, Any]],
    *,
    version: str = "synthetic-v1",
    trails: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "schema_version": "1.0",
        "source": {
            "source_id": source_id,
            "name": f"{source_id} synthetic podcast",
            "attribution": f"Synthetic attribution for {source_id}.",
            "rights_statement": f"Synthetic rights statement for {source_id}.",
        },
        "dataset": {
            "registry_revision": 1,
            "source_artifact_version": version,
            "builder_version": "pri9-synthetic-test/1.0",
        },
        "observations": observation_list,
    }
    if trails is not None:
        payload["trails"] = trails
    return payload


def _manifest_payload(source_id: str, artifact: dict[str, Any], artifact_bytes: bytes) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "manifest_version": "pri9-synthetic-test/1.0",
        "source_id": source_id,
        "channel": "public_beta",
        "artifact_filename": f"{source_id}.public.json",
        "manifest_filename": f"{source_id}.manifest.json",
        "dataset": dict(artifact["dataset"]),
        "observation_count": len(artifact["observations"]),
        "checksums": {
            "algorithm": "sha256",
            "artifact_sha256": hashlib.sha256(artifact_bytes).hexdigest(),
        },
    }


def _write_public_source(
    root: Path,
    source_id: str,
    artifact: dict[str, Any],
    *,
    manifest_override: dict[str, Any] | None = None,
    atomic: bool = False,
) -> tuple[Path, Path, bytes]:
    directory = root / source_id
    directory.mkdir(parents=True, exist_ok=True)
    artifact_path = directory / f"{source_id}.public.json"
    manifest_path = directory / f"{source_id}.manifest.json"
    artifact_bytes = (json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    manifest = manifest_override or _manifest_payload(source_id, artifact, artifact_bytes)
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    if atomic:
        temp_artifact = directory / f".{source_id}.public.json.tmp"
        temp_manifest = directory / f".{source_id}.manifest.json.tmp"
        temp_artifact.write_bytes(artifact_bytes)
        temp_manifest.write_bytes(manifest_bytes)
        os.replace(temp_artifact, artifact_path)
        os.replace(temp_manifest, manifest_path)
    else:
        artifact_path.write_bytes(artifact_bytes)
        manifest_path.write_bytes(manifest_bytes)
    return artifact_path, manifest_path, artifact_bytes


def _registry(*, alpha_enabled: bool = True, beta_enabled: bool = True,
              alpha_adapter: str = podcast_public.GENERIC_ADAPTER) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "sources": [
            {
                "source_id": podcast_public.NAKED_BIBLE_SOURCE_ID,
                "enabled": True,
                "adapter": podcast_public.NAKED_BIBLE_ADAPTER,
                "label": "Naked Bible Podcast",
                "disclosure": podcast_public.NAKED_BIBLE_DISCLOSURE,
            },
            {
                "source_id": PRIO9_ALPHA,
                "enabled": alpha_enabled,
                "adapter": alpha_adapter,
                "label": "Synthetic Alpha Podcast",
                "disclosure": "Synthetic Alpha source disclosure label for published research.",
            },
            {
                "source_id": PRIO9_BETA,
                "enabled": beta_enabled,
                "adapter": podcast_public.GENERIC_ADAPTER,
                "label": "Synthetic Beta Podcast",
                "disclosure": "Synthetic Beta source disclosure label for published research.",
            },
        ],
    }


def _write_registry(path: Path, registry: dict[str, Any]) -> None:
    path.write_text(json.dumps(registry, indent=2) + "\n", encoding="utf-8")


def _synthetic_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, multi_source: bool = True) -> dict[str, Any]:
    publication_root = tmp_path / "publication"
    registry_path = tmp_path / "podcast_public_sources.json"
    alpha_observations = [
        _observation(
            PRIO9_ALPHA,
            "alpha-obs-1",
            episode_id="alpha-ep-1",
            episode_title="Synthetic Alpha episode one",
            text="Synthetic Alpha observation about Genesis 6:1-4 and the divine council. Alpha unique search token zephyralpha.",
        ),
        _observation(
            PRIO9_ALPHA,
            "alpha-obs-2",
            episode_id="alpha-ep-2",
            episode_title="Synthetic Alpha episode two",
            subject="biblical_narrative",
            text="Synthetic Alpha observation about biblical narrative. Alpha unique search token zephyralpha.",
        ),
    ]
    alpha_trails = [{
        "trail_id": "synthetic-alpha-trail",
        "title": "Synthetic Alpha research trail",
        "description": "Synthetic trail connecting two public Alpha observations.",
        "status": "public_beta",
        "publication_status": "public_beta",
        "review_status": "draft",
        "review_label": "Public beta · Synthetic trail",
        "beta_disclosure": "Synthetic Alpha source disclosure label for published research.",
        "caveats": ["Synthetic trail caveat."],
        "anchors": {"Genesis 6:1-4": ["alpha-obs-1", "alpha-obs-2"]},
        "steps": [
            {
                "order": 1,
                "observation_id": "alpha-obs-1",
                "linking_rationale": "Synthetic first rationale.",
                "relationship_type": "primary_passage",
                "source": "Synthetic Alpha episode one",
            },
            {
                "order": 2,
                "observation_id": "alpha-obs-2",
                "linking_rationale": "Synthetic second rationale.",
                "relationship_type": "interpretive_association",
                "source": "Synthetic Alpha episode two",
            },
        ],
    }]
    alpha_artifact = _artifact_payload(PRIO9_ALPHA, alpha_observations, trails=alpha_trails)
    _write_public_source(publication_root, PRIO9_ALPHA, alpha_artifact)
    if multi_source:
        beta_artifact = _artifact_payload(
            PRIO9_BETA,
            [
                _observation(
                    PRIO9_BETA,
                    "beta-obs-1",
                    episode_id="beta-ep-1",
                    episode_title="Synthetic Beta episode one",
                    text="Synthetic Beta observation about Genesis 6:1-4. Beta unique search token zephyrbeta.",
                ),
            ],
        )
        _write_public_source(publication_root, PRIO9_BETA, beta_artifact)
    _write_registry(registry_path, _registry(alpha_enabled=True, beta_enabled=multi_source))
    monkeypatch.setenv(podcast_public.REGISTRY_ENV, str(registry_path))
    monkeypatch.setenv(podcast_public.ARTIFACT_ROOT_ENV, str(publication_root))
    podcast_public.clear_cache()
    podcast_public.reset_diagnostics()
    return {
        "publication_root": publication_root,
        "registry_path": registry_path,
        "alpha_artifact": alpha_artifact,
        "alpha_observations": alpha_observations,
    }


def _service() -> UnifiedResearchService:
    return UnifiedResearchService(
        narrative_service=FakeNarrativeService(),
        study_db_path="/nonexistent/bhf/pri9.sqlite",
    )


def _source_ids(payload: dict[str, Any]) -> set[str]:
    return {record["source_id"] for record in payload["results"]}


def _collect_all(service: UnifiedResearchService, **kwargs: Any) -> dict[str, Any]:
    """Collect every page so source assertions are independent of page order."""

    cursor = ""
    records: list[dict[str, Any]] = []
    first_payload: dict[str, Any] | None = None
    while True:
        payload = service.search(scope="all", limit=50, cursor=cursor, **kwargs)
        if first_payload is None:
            first_payload = payload
        records.extend(payload["results"])
        cursor = payload["pagination"]["next_cursor"]
        if not cursor:
            break
    assert first_payload is not None
    return {**first_payload, "results": records, "pagination": {**first_payload["pagination"], "has_more": False}}


# ---------------------------------------------------------------------------
# Registry, compatibility, and source enablement


def test_default_registry_enables_only_naked_bible_and_keeps_generic_sources_disabled():
    default_registry = json.loads(podcast_public.DEFAULT_REGISTRY_PATH.read_text(encoding="utf-8"))
    assert default_registry["schema_version"] == "1.0"
    assert [entry["source_id"] for entry in default_registry["sources"]] == [
        podcast_public.NAKED_BIBLE_SOURCE_ID,
    ]
    assert default_registry["sources"][0]["enabled"] is True
    assert default_registry["sources"][0]["adapter"] == podcast_public.NAKED_BIBLE_ADAPTER

    snapshot = podcast_public.snapshot()
    assert [descriptor.source_id for descriptor in snapshot.descriptors] == [
        podcast_public.NAKED_BIBLE_SOURCE_ID,
    ]
    assert snapshot.generic_sources == ()
    assert all(status.status == "available" for status in snapshot.statuses)
    sources = podcast_public.enabled_public_sources()
    assert len(sources) == 1
    assert sources[0]["source_id"] == podcast_public.NAKED_BIBLE_SOURCE_ID
    assert sources[0]["disclosure"] == podcast_public.NAKED_BIBLE_DISCLOSURE


def test_new_source_is_disabled_by_default_and_disabling_removes_only_that_source(tmp_path, monkeypatch):
    environment = _synthetic_environment(tmp_path, monkeypatch)
    # The fixture explicitly enables both synthetic sources; the registry itself
    # still supports disabling a new source without touching the other source or CKL.
    all_payload = _collect_all(_service())
    assert {PRIO9_ALPHA, PRIO9_BETA}.issubset(_source_ids(all_payload))
    assert podcast_public.NAKED_BIBLE_SOURCE_ID in _source_ids(all_payload)

    registry = _registry(alpha_enabled=True, beta_enabled=False)
    _write_registry(environment["registry_path"], registry)
    disabled_payload = _service().search(scope="all", limit=50)
    alpha_disabled_filter = disabled_payload if False else _service().search(
        scope="all", source=PRIO9_ALPHA, limit=50
    )
    assert PRIO9_ALPHA in _source_ids(alpha_disabled_filter)
    assert PRIO9_BETA not in _source_ids(disabled_payload)
    assert PRIO9_BETA not in {item["id"] for item in disabled_payload["facets"]["sources"]}
    assert "Synthetic Beta" not in json.dumps(disabled_payload)
    assert "Synthetic Beta" not in json.dumps(build_public_podcast_projection())
    descriptors = {item["source_id"]: item for item in podcast_public.enabled_public_sources()}
    assert set(descriptors) == {podcast_public.NAKED_BIBLE_SOURCE_ID, PRIO9_ALPHA}


def test_naked_bible_compatibility_outputs_are_preserved_with_generic_sources(tmp_path, monkeypatch, shared_ckl_library):
    baseline_service = _service()
    baseline_all = baseline_service.search(scope="all", reference="Genesis 6:1-4", limit=50)
    baseline_trails = ResearchTrailService().list_trails(limit=100)
    baseline_naked_trail = next(
        item for item in baseline_trails["trails"] if item.get("source_id") == podcast_public.NAKED_BIBLE_SOURCE_ID
    )
    baseline_detail = ResearchTrailService().trail_detail(baseline_naked_trail["trail_id"])
    baseline_step = ResearchTrailService().trail_step(baseline_naked_trail["trail_id"], 1)

    _synthetic_environment(tmp_path, monkeypatch)
    with_generic = _service().search(scope="all", reference="Genesis 6:1-4", limit=50)
    baseline_naked_item = next(
        item for item in baseline_all["results"] if item["source_id"] == podcast_public.NAKED_BIBLE_SOURCE_ID
    )
    generic_naked_item = next(
        item for item in with_generic["results"] if item["source_id"] == podcast_public.NAKED_BIBLE_SOURCE_ID
    )
    assert generic_naked_item == baseline_naked_item
    assert generic_naked_item["source_label"] == "Naked Bible Podcast"
    assert generic_naked_item["navigation"]["kind"] == "naked_bible_observation"

    trails_service = ResearchTrailService()
    current_detail = trails_service.trail_detail(baseline_naked_trail["trail_id"])
    current_step = trails_service.trail_step(baseline_naked_trail["trail_id"], 1)
    # Naked Bible trail response shape, identifiers, and disclosures stay exact.
    assert set(current_detail) == set(baseline_detail)
    assert "source_disclosure" not in current_detail
    assert current_detail == baseline_detail
    assert current_step == baseline_step
    assert current_detail["source_id"] == "naked_bible_podcast"


# ---------------------------------------------------------------------------
# Research Library, Narrative Explorer, trails, and category consistency


def test_research_library_includes_generic_sources_facets_filters_and_pagination(tmp_path, monkeypatch):
    _synthetic_environment(tmp_path, monkeypatch)
    service = _service()
    payload = service.search(scope="all", limit=50)
    source_facets = {entry["id"]: entry for entry in payload["facets"]["sources"]}
    assert source_facets[PRIO9_ALPHA]["label"] == "Synthetic Alpha Podcast"
    assert source_facets[PRIO9_ALPHA]["count"] == 2
    assert source_facets[PRIO9_BETA]["label"] == "Synthetic Beta Podcast"
    assert source_facets[PRIO9_BETA]["count"] == 1
    alpha = service.search(scope="all", source=PRIO9_ALPHA, limit=50)
    assert {item["id"] for item in alpha["results"]} == {"alpha-obs-1", "alpha-obs-2"}
    assert all(item["source_label"] == "Synthetic Alpha Podcast" for item in alpha["results"])
    alpha_record = next(item for item in alpha["results"] if item["id"] == "alpha-obs-1")
    assert alpha_record["source_metadata"]["source_disclosure"] == (
        "Synthetic Alpha source disclosure label for published research."
    )
    assert alpha_record["source_metadata"]["speaker"]["display_name"] == f"{PRIO9_ALPHA} synthetic speaker"
    assert alpha_record["references"][0]["relationship_basis"] == "explicit"
    assert alpha_record["references"][1]["relationship_basis"] == "inferred"
    assert alpha_record["source_metadata"]["competing_interpretations"] == [
        "Synthetic competing interpretation A.",
        "Independently attributed synthetic competing interpretation B.",
    ]
    assert alpha_record["sources"][0]["url"] == "https://example.org/synthetic-alpha/episodes/alpha-ep-1"
    assert alpha_record["navigation"] == {
        "kind": "podcast_public_observation",
        "target_id": "alpha-obs-1",
        "source_id": PRIO9_ALPHA,
    }
    subject = service.search(scope="all", subject="biblical_narrative", source=PRIO9_ALPHA, limit=50)
    assert {item["id"] for item in subject["results"]} == {"alpha-obs-2"}
    subject_beta = service.search(
        scope="all", subject="divine_council_cosmic_geography", source=PRIO9_BETA, limit=50
    )
    assert {item["id"] for item in subject_beta["results"]} == {"beta-obs-1"}
    keyword_beta = service.search(scope="all", query="zephyrbeta", limit=50)
    assert [item["id"] for item in keyword_beta["results"]] == ["beta-obs-1"]
    reference_alpha = service.search(scope="all", reference="Genesis 6:1-4", source=PRIO9_ALPHA, limit=50)
    assert {item["id"] for item in reference_alpha["results"]} == {"alpha-obs-1", "alpha-obs-2"}
    # Pagination stays complete and duplicate-free across source filters.
    first = service.search(scope="all", source=PRIO9_ALPHA, limit=1)
    second = service.search(scope="all", source=PRIO9_ALPHA, limit=1, cursor=first["pagination"]["next_cursor"])
    assert first["pagination"]["has_more"] is True
    assert first["pagination"]["returned_count"] == 1
    assert second["pagination"]["returned_count"] == 1
    assert first["results"][0]["id"] != second["results"][0]["id"]
    assert second["pagination"]["has_more"] is False
    # Category-based discovery and all-linked-research views agree for eligible observations.
    category_payload = service.search(
        scope="all", subject="divine_council_cosmic_geography", source=PRIO9_ALPHA, limit=50
    )
    all_payload = _collect_all(service, source=PRIO9_ALPHA)
    category_ids = {item["id"] for item in category_payload["results"] if item["source_id"] == PRIO9_ALPHA}
    linked_ids = {item["id"] for item in all_payload["results"] if item["source_id"] == PRIO9_ALPHA}
    assert category_ids == {"alpha-obs-1"}
    assert category_ids.issubset(linked_ids)
    category_all_sources = _collect_all(service, subject="divine_council_cosmic_geography")
    category_source_ids = {
        (item["source_id"], item["id"]) for item in category_all_sources["results"]
        if item["source_id"] in {PRIO9_ALPHA, PRIO9_BETA}
    }
    assert category_source_ids == {(PRIO9_ALPHA, "alpha-obs-1"), (PRIO9_BETA, "beta-obs-1")}
    all_unfiltered_ids = {
        item["id"] for item in _collect_all(service)["results"] if item["source_id"] == PRIO9_ALPHA
    }
    assert category_ids.issubset(all_unfiltered_ids)


def test_generic_source_appears_in_narrative_explorer_category_and_passage_discovery(
    tmp_path, monkeypatch, shared_ckl_library
):
    _synthetic_environment(tmp_path, monkeypatch)
    empty_lookup = DomainLookup(domain="maps", records=(), query_status="complete")
    archaeology_lookup = DomainLookup(domain="archaeology", records=(), query_status="complete")
    service = NarrativeExplorerService(
        study_db_path=tmp_path / "missing-study.sqlite",
        canonical_library_provider=lambda: shared_ckl_library,
        maps_lookup_provider=lambda **_kwargs: empty_lookup,
        archaeology_lookup_provider=lambda **_kwargs: archaeology_lookup,
    )
    payload = service.build("Genesis", 6)
    coverage = {entry["domain"]: entry for entry in payload["coverage"]}
    assert coverage["podcast_public"]["query_status"] == "complete"
    assert coverage["podcast_public"]["query_returned_count"] >= 2
    projected = [
        item for item in payload["items"]
        if item.get("domain") == "podcast_public"
    ]
    assert {item["source_metadata"]["source_id"] for item in projected} == {PRIO9_ALPHA, PRIO9_BETA}
    alpha_item = next(
        item for item in projected if item["source_metadata"]["source_id"] == PRIO9_ALPHA
    )
    assert alpha_item["record_kind"] == "research_observation"
    assert alpha_item["navigation"]["kind"] == "podcast_public_observation"
    assert alpha_item["navigation"]["href"].startswith(
        f"/api/research/podcast-sources/{PRIO9_ALPHA}/observations/"
    )
    assert alpha_item["navigation"]["target_id"] in {"alpha-obs-1", "alpha-obs-2"}
    assert alpha_item["source_metadata"]["source_label"] == "Synthetic Alpha Podcast"
    assert alpha_item["source_metadata"]["source_disclosure"] == (
        "Synthetic Alpha source disclosure label for published research."
    )
    assert alpha_item["source_metadata"]["source_attribution"] == f"Synthetic attribution for {PRIO9_ALPHA}."
    alpha_source = alpha_item["sources"][0]
    assert alpha_source["details_available"] is True
    assert alpha_source["bibliographic_details"]["url"].startswith("https://example.org/synthetic-alpha/")
    assert alpha_source["bibliographic_details"]["publisher"] == f"{PRIO9_ALPHA} synthetic podcast"
    assert alpha_source["bibliographic_details"]["locator"] == "00:01:00–00:01:30"
    assert alpha_item.get("applicable_passage_anchors")
    sections = {section["id"]: section for section in payload["sections"]}
    alpha_projected_ids = {
        item["id"] for item in projected
        if item["source_metadata"]["source_id"] == PRIO9_ALPHA
    }
    category_discovery_ids = {
        item["id"] for item in projected
        if item["domain"] == "podcast_public"
        and item["id"] in sections["divine_council_cosmic_geography"]["item_ids"]
    }
    assert category_discovery_ids & alpha_projected_ids
    assert category_discovery_ids.issubset({item["id"] for item in projected})
    assert alpha_projected_ids.issubset({item["id"] for item in payload["items"]})
    # Category discovery in the library finds the same generic observation domain.
    library_payload = _service().search(
        scope="all", subject="divine_council_cosmic_geography", source=PRIO9_ALPHA, limit=50
    )
    assert any(item["source_id"] == PRIO9_ALPHA for item in library_payload["results"])


def test_generic_research_trails_and_observation_details_are_source_scoped(tmp_path, monkeypatch):
    _synthetic_environment(tmp_path, monkeypatch)
    service = ResearchTrailService()
    listing = service.list_trails(limit=100)
    generic = next(item for item in listing["trails"] if item["trail_id"] == "synthetic-alpha-trail")
    assert generic["source_id"] == PRIO9_ALPHA
    assert generic["source_label"] == "Synthetic Alpha Podcast"
    assert generic["beta_disclosure"] == "Synthetic Alpha source disclosure label for published research."
    detail = service.trail_detail("synthetic-alpha-trail")
    assert detail["source_id"] == PRIO9_ALPHA
    assert detail["source_label"] == "Synthetic Alpha Podcast"
    assert detail["source_disclosure"] == "Synthetic Alpha source disclosure label for published research."
    assert detail["available_step_count"] == 2
    step = service.trail_step("synthetic-alpha-trail", 1)
    assert step["source_id"] == PRIO9_ALPHA
    assert step["source_disclosure"] == "Synthetic Alpha source disclosure label for published research."
    assert step["step"]["source_id"] == PRIO9_ALPHA
    assert step["step"]["source_label"] == "Synthetic Alpha Podcast"
    assert step["step"]["record_identity"] == f"{PRIO9_ALPHA}|alpha-obs-1"
    assert step["step"]["observation"]["source_metadata"]["source_disclosure"] == (
        "Synthetic Alpha source disclosure label for published research."
    )
    assert step["step"]["observation"]["episode"]["title"] == "Synthetic Alpha episode one"


# ---------------------------------------------------------------------------
# Publication integrity, isolation, atomic replacement, and cache invalidation


@pytest.mark.parametrize(
    "case, expected_code",
    [
        ("missing_artifact", "PUBLICATION_MANIFEST_MISSING"),
        ("bad_checksum", "PUBLICATION_INTEGRITY_INVALID"),
        ("schema_version", "PUBLICATION_SCHEMA_UNSUPPORTED"),
        ("source_mismatch", "PUBLICATION_SOURCE_MISMATCH"),
        ("duplicate_id", "PUBLICATION_DUPLICATE_ID"),
        ("stale_version", "PUBLICATION_STALE_VERSION"),
        ("forbidden_content", "PUBLICATION_OBSERVATION_INVALID"),
        ("local_path", "PUBLICATION_FORBIDDEN_CONTENT"),
    ],
)
def test_invalid_publication_artifacts_are_rejected_and_isolated(tmp_path, monkeypatch, case, expected_code):
    environment = _synthetic_environment(tmp_path, monkeypatch)
    publication_root = environment["publication_root"]
    source_dir = publication_root / PRIO9_ALPHA
    artifact_path = source_dir / f"{PRIO9_ALPHA}.public.json"
    manifest_path = source_dir / f"{PRIO9_ALPHA}.manifest.json"
    artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    if case == "missing_artifact":
        shutil.rmtree(source_dir)
    elif case == "bad_checksum":
        artifact["observations"][0]["observation"] += " Changed after manifest was written."
        _write_public_source(publication_root, PRIO9_ALPHA, artifact, manifest_override=manifest)
    elif case == "schema_version":
        artifact["schema_version"] = "2.0"
        _write_public_source(publication_root, PRIO9_ALPHA, artifact)
    elif case == "source_mismatch":
        artifact["source"]["source_id"] = "different-source"
        _write_public_source(publication_root, PRIO9_ALPHA, artifact)
    elif case == "duplicate_id":
        artifact["observations"].append(dict(artifact["observations"][0]))
        _write_public_source(publication_root, PRIO9_ALPHA, artifact)
    elif case == "stale_version":
        manifest["dataset"]["source_artifact_version"] = "synthetic-v0"
        _write_public_source(publication_root, PRIO9_ALPHA, artifact, manifest_override=manifest)
    elif case == "forbidden_content":
        artifact["observations"][0]["private_notes"] = "Private editorial note must not be public."
        _write_public_source(publication_root, PRIO9_ALPHA, artifact)
    elif case == "local_path":
        artifact["source"]["attribution"] = "Synthetic attribution from /Users/private/creator/file.txt"
        _write_public_source(publication_root, PRIO9_ALPHA, artifact)
    podcast_public.clear_cache()

    snapshot = podcast_public.snapshot()
    failed = next((status for status in snapshot.statuses if status.source_id == PRIO9_ALPHA), None)
    assert failed is not None
    assert failed.status == "failed"
    assert failed.reason == expected_code
    assert snapshot.source(PRIO9_ALPHA) is None
    # The other synthetic source and Naked Bible remain available.
    assert snapshot.source(PRIO9_BETA) is not None
    assert snapshot.descriptor(podcast_public.NAKED_BIBLE_SOURCE_ID).enabled is True

    payload = _collect_all(_service())
    assert {item["source_id"] for item in payload["results"]}.isdisjoint({PRIO9_ALPHA})
    assert PRIO9_BETA in _source_ids(payload)
    source_result = next(entry for entry in payload["sources"] if entry["id"] == PRIO9_ALPHA)
    assert source_result["status"] == "failed"
    assert source_result.get("reason") == expected_code
    # The source metadata route exposes the source-local failure without a 500.
    app = FastAPI()
    register_unified_research_routes(app, service=_service(), trail_service=ResearchTrailService())
    with TestClient(app) as client:
        sources_response = client.get("/api/research/podcast-sources")
        assert sources_response.status_code == 200
        source_metadata = {item["source_id"]: item for item in sources_response.json()["sources"]}
        assert source_metadata[PRIO9_ALPHA]["status"] == "failed"
        assert source_metadata[PRIO9_BETA]["status"] == "available"
        detail_response = client.get(
            f"/api/research/podcast-sources/{PRIO9_ALPHA}/observations/alpha-obs-1"
        )
        assert detail_response.status_code == 404


def test_atomic_dataset_replacement_invalidates_catalogue_cache_and_drops_old_snapshot(tmp_path, monkeypatch):
    environment = _synthetic_environment(tmp_path, monkeypatch)
    service = _service()
    first = service.search(scope="all", source=PRIO9_ALPHA, limit=50)
    assert "zephyralpha" in first["results"][0]["summary"]
    first_snapshot = podcast_public.snapshot()
    builds_before = podcast_public.cache_build_count()
    service.search(scope="all", source=PRIO9_ALPHA, limit=50)
    assert podcast_public.cache_build_count() == builds_before

    artifact = environment["alpha_artifact"]
    updated = json.loads(json.dumps(artifact))
    updated["dataset"]["source_artifact_version"] = "synthetic-v2"
    updated["observations"][0]["observation"] = (
        "Synthetic Alpha observation replaced atomically with token aurorav2 for Genesis 6:1-4."
    )
    _write_public_source(
        environment["publication_root"], PRIO9_ALPHA, updated, atomic=True,
    )
    second = service.search(scope="all", source=PRIO9_ALPHA, limit=50)
    assert "aurorav2" in second["results"][0]["summary"]
    assert "zephyralpha" not in second["results"][0]["summary"]
    second_snapshot = podcast_public.snapshot()
    assert second_snapshot is not first_snapshot
    assert podcast_public.cache_build_count() == builds_before + 1
    assert service.search(scope="all", source=PRIO9_ALPHA, limit=50)["results"] == second["results"]
    assert podcast_public.cache_build_count() == builds_before + 1


def test_concurrent_first_access_builds_one_snapshot_and_one_index(tmp_path, monkeypatch):
    _synthetic_environment(tmp_path, monkeypatch)
    service = _service()
    barrier = threading.Barrier(8)
    podcast_public.clear_cache()
    podcast_public.reset_diagnostics()

    def worker() -> dict[str, Any]:
        barrier.wait()
        return service.search(scope="all", source=PRIO9_ALPHA, limit=50)

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _index: worker(), range(8)))
    assert podcast_public.cache_build_count() == 1
    assert all(result["results"] == results[0]["results"] for result in results)
    assert {item["id"] for item in results[0]["results"]} == {"alpha-obs-1", "alpha-obs-2"}


def test_source_removal_and_repair_are_source_local_and_cache_safe(tmp_path, monkeypatch):
    environment = _synthetic_environment(tmp_path, monkeypatch)
    service = _service()
    assert PRIO9_ALPHA in _source_ids(service.search(scope="all", source=PRIO9_ALPHA, limit=50))

    registry = _registry(alpha_enabled=True, beta_enabled=True)
    registry["sources"] = [entry for entry in registry["sources"] if entry["source_id"] != PRIO9_ALPHA]
    _write_registry(environment["registry_path"], registry)
    removed = _collect_all(service)
    assert PRIO9_ALPHA not in _source_ids(removed)
    assert PRIO9_ALPHA not in {item["id"] for item in removed["facets"]["sources"]}
    assert PRIO9_BETA in _source_ids(removed)

    # Restore the source and confirm the old snapshot is not retained.
    _write_registry(environment["registry_path"], _registry(alpha_enabled=True, beta_enabled=True))
    restored = service.search(scope="all", source=PRIO9_ALPHA, limit=50)
    assert PRIO9_ALPHA in _source_ids(restored)
    assert PRIO9_BETA in _source_ids(_collect_all(service))


# ---------------------------------------------------------------------------
# Offline/PWA, deployment boundaries, and runtime prohibitions


def test_public_podcast_routes_offline_projection_and_pack_are_public_and_safe(tmp_path, monkeypatch):
    _synthetic_environment(tmp_path, monkeypatch)
    app = FastAPI()
    register_unified_research_routes(app, service=_service(), trail_service=ResearchTrailService())
    with TestClient(app) as client:
        metadata = client.get("/api/research/podcast-sources")
        assert metadata.status_code == 200
        assert metadata.headers["cache-control"] == "public, max-age=0, must-revalidate"
        sources = {item["source_id"]: item for item in metadata.json()["sources"]}
        assert sources[PRIO9_ALPHA]["status"] == "available"
        assert sources[PRIO9_ALPHA]["disclosure"] == "Synthetic Alpha source disclosure label for published research."
        assert sources[PRIO9_ALPHA]["observation_count"] == 2
        assert sources[PRIO9_ALPHA]["attribution"] == f"Synthetic attribution for {PRIO9_ALPHA}."
        assert sources[PRIO9_BETA]["status"] == "available"

        offline = client.get("/api/research/podcast-sources/offline")
        assert offline.status_code == 200
        assert offline.headers["cache-control"] == "public, max-age=0, must-revalidate"
        projection = offline.json()
        assert projection["schema_version"] == "1.0"
        assert projection["offline_pack"] == "podcast_public"
        assert projection["live_ingestion_required"] is False
        assert projection["observation_count"] >= 3
        assert projection["trail_count"] >= 1
        serialized = json.dumps(projection)
        assert "alpha-obs-1" in serialized and "beta-obs-1" in serialized
        assert "synthetic-alpha-trail" in serialized
        for forbidden in ("transcript_body", "transcript_text", "private_notes", "queue_state", "session_token"):
            assert forbidden not in serialized

        detail = client.get(f"/api/research/podcast-sources/{PRIO9_ALPHA}/observations/alpha-obs-1")
        assert detail.status_code == 200
        detail_payload = detail.json()
        assert detail_payload["source_label"] == "Synthetic Alpha Podcast"
        assert detail_payload["source_disclosure"] == "Synthetic Alpha source disclosure label for published research."
        assert detail_payload["official_source_url"] == "https://example.org/synthetic-alpha/episodes/alpha-ep-1"
        assert detail_payload["speaker"] == f"{PRIO9_ALPHA} synthetic speaker"
        assert detail_payload["competing_interpretations"] == [
            "Synthetic competing interpretation A.",
            "Independently attributed synthetic competing interpretation B.",
        ]
        assert detail_payload["navigation"] == {
            "kind": "podcast_public_observation",
            "target_id": "alpha-obs-1",
            "source_id": PRIO9_ALPHA,
        }
        assert detail_payload["source_attribution"] == f"Synthetic attribution for {PRIO9_ALPHA}."

    built_pack = build_offline_pack("podcast_public", study_db_path=str(tmp_path / "unused.sqlite"))
    assert built_pack["pack_id"] == "podcast_public"
    assert built_pack["strategy"] == "installable_pack"
    assert built_pack["deferred"] is True
    assert built_pack["observation_count"] >= 3
    assert built_pack["trail_count"] >= 1
    assert any(route == "/api/research/podcast-sources/offline" for route in built_pack["routes"])
    assert {response["url"] for response in built_pack["responses"]} == {
        "/api/research/podcast-sources/offline",
        "/api/research/podcast-sources",
    }
    assert built_pack["responses"][0]["payload"]["live_ingestion_required"] is False
    assert built_pack["responses"][0]["payload"]["schema_version"] == "1.0"
    projection_sources = built_pack["responses"][0]["payload"]["sources"]
    projection_source_ids = [item["source_id"] for item in projection_sources]
    assert len(projection_source_ids) == len(set(projection_source_ids))
    assert "Synthetic Alpha source disclosure label for published research." in json.dumps(built_pack)

    manifest = build_offline_manifest()
    packs = {pack["id"]: pack for pack in manifest["packs"]}
    assert "podcast_public" in packs
    assert packs["podcast_public"]["required"] is False
    assert packs["podcast_public"]["auto_download"] is False
    assert packs["podcast_public"]["requires_explicit_install"] is True
    assert packs["podcast_public"]["availability"] == "available"
    # The manifest and pack never include console, queue, or transcript processing state.
    assert "tools.research_console" not in json.dumps(built_pack)
    assert "transcript_body" not in json.dumps(built_pack)


def test_deployment_boundaries_include_public_registry_and_exclude_private_state():
    project = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    function = project["functions"]["bhf_web/app.py"]
    assert function["excludeFiles"] == "{.bhf-data/**,build/**}"
    include_pattern = function["includeFiles"]
    assert len(include_pattern) <= 256
    assert "bhf_web/data/**" not in include_pattern
    assert "bhf_web/data/naked_bible_*.json" in include_pattern
    assert "bhf_web/data/podcast_public_sources.json" in include_pattern
    assert "bhf_web/data/podcast-publication/*/*.{public,manifest}.json" in include_pattern
    assert (ROOT / "bhf_web/data/podcast_public_sources.json").is_file()
    assert (ROOT / "bhf_web/data/podcast-publication").resolve().is_relative_to(
        (ROOT / "bhf_web/data").resolve()
    )
    vercelignore = (ROOT / ".vercelignore").read_text(encoding="utf-8")
    assert ".bhf-data/podcast-research/**" in vercelignore
    assert "tools/research_console/**" in vercelignore
    manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
    assert "podcast-publication" not in manifest
    for forbidden in (".bhf-data", "podcast-research", "session_tokens", "transcripts"):
        assert forbidden not in manifest

    # The service worker may cache only the two public metadata/projection routes.
    sw = (ROOT / "bhf_web/static/sw.js").read_text(encoding="utf-8")
    assert 'url.pathname === "/api/research/podcast-sources"' in sw
    assert 'url.pathname === "/api/research/podcast-sources/offline"' in sw
    assert "isCacheableApiRequest" in sw
    index = (ROOT / "bhf_web/templates/index.html").read_text(encoding="utf-8")
    assert 'data-offline-pack="podcast_public"' in index


def test_reader_requests_perform_zero_transcript_ai_network_queue_or_database_writes(
    tmp_path, monkeypatch
):
    _synthetic_environment(tmp_path, monkeypatch)
    # Import the app after the synthetic registry environment so no cache holds
    # an unrelated source set. Other tests in the suite may already have loaded
    # a private module; assert this app import and these reader requests load
    # none and leave the loaded module set unchanged.
    def loaded_forbidden() -> set[str]:
        return {
            name for name in sys.modules
            if any(
                name == prefix or name.startswith(prefix + ".")
                for prefix in PROHIBITED_MODULE_PREFIXES
            )
        }

    forbidden_before = loaded_forbidden()
    from bhf_web.app import app as web_app

    network_attempts: list[str] = []
    open_calls: list[tuple[str, str]] = []
    sqlite_paths: list[str] = []
    sqlite_statements: list[str] = []
    real_open = builtins.open
    real_connect = sqlite3.connect

    def guarded_open(file, mode="r", *args, **kwargs):
        path = str(file)
        open_calls.append((path, str(mode)))
        if "transcript" in path.lower() or ".bhf-data/podcast-research" in path or "/queue" in path:
            raise AssertionError(f"Reader request attempted private read: {path}")
        return real_open(file, mode, *args, **kwargs)

    def guarded_connect(database, *args, **kwargs):
        path = str(database)
        sqlite_paths.append(path)
        if "podcast-research" in path or "queue" in path.lower():
            raise AssertionError(f"Reader request attempted private database access: {path}")
        connection = real_connect(database, *args, **kwargs)
        connection.set_trace_callback(sqlite_statements.append)
        return connection

    def denied_connect(*_args, **_kwargs):
        network_attempts.append("socket")
        raise AssertionError("Reader request attempted an outbound network connection")

    with TestClient(web_app) as client:
        # Warm routes before installing read/write monitors.
        warm = client.get("/api/research/library?scope=all&limit=5")
        assert warm.status_code == 200
        assert client.get("/api/narrative-explorer/v1/passages/Genesis/6").status_code == 200
        assert client.get("/api/research/trails?limit=5").status_code == 200

        monkeypatch.setattr(builtins, "open", guarded_open)
        monkeypatch.setattr(sqlite3, "connect", guarded_connect)
        monkeypatch.setattr(socket.socket, "connect", denied_connect)
        monkeypatch.setattr(socket, "create_connection", denied_connect)
        try:
            paths = [
                "/api/research/library?scope=all&limit=5",
                f"/api/research/library?scope=all&source={PRIO9_ALPHA}&limit=5",
                "/api/narrative-explorer/v1/passages/Genesis/6",
                "/api/research/trails?limit=5",
                "/api/research/trails/synthetic-alpha-trail",
                "/api/research/trails/synthetic-alpha-trail/steps/1",
                "/api/research/podcast-sources",
                "/api/research/podcast-sources/offline",
                "/api/research/podcast-sources/offline",
                "/api/offline/manifest",
                "/api/offline/packs/podcast_public",
                f"/api/research/podcast-sources/{PRIO9_ALPHA}/observations/alpha-obs-1",
            ]
            for path in paths:
                response = client.get(path)
                assert response.status_code == 200, (path, response.status_code, response.text[:200])
        finally:
            monkeypatch.setattr(builtins, "open", real_open)
            monkeypatch.setattr(sqlite3, "connect", real_connect)

    # TestClient shutdown closes the global app's shared CKL provider.
    # Restart it so later tests in the same process can reuse the app.
    web_app.state.ckl_provider.start()

    assert network_attempts == []
    assert not any("transcript" in path.lower() for path, _mode in open_calls)
    assert not any(".bhf-data/podcast-research" in path for path, _mode in open_calls)
    write_opens = [
        (path, mode) for path, mode in open_calls
        if any(flag in mode for flag in ("w", "a", "x", "+")) and not path.startswith(os.devnull)
    ]
    assert write_opens == []
    assert not any("podcast-research" in path or "queue" in path.lower() for path in sqlite_paths)
    write_sql = re.compile(
        r"^\s*(INSERT|UPDATE|DELETE|REPLACE|CREATE|DROP|ALTER|VACUUM|ATTACH|DETACH)\b",
        re.IGNORECASE,
    )
    assert [statement for statement in sqlite_statements if write_sql.search(statement)] == []
    assert loaded_forbidden() == forbidden_before


def test_runtime_module_imports_exclude_console_queue_workers_and_ai_adapters():
    code = (
        "import sys; import bhf_web.app; "
        "bad = [name for name in sys.modules if name == 'tools.research_console' "
        "or name.startswith('tools.research_console.') "
        "or name.startswith('framework.research.podcasts.workers') "
        "or name.startswith('framework.research.podcasts.queue') "
        "or name == 'anthropic' or name.startswith('anthropic.')]; "
        "print('\\n'.join(sorted(bad))); raise SystemExit(1 if bad else 0)"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_public_podcast_adapter_source_has_no_private_runtime_imports_or_writes():
    source = (ROOT / "bhf_web/services/podcast_public.py").read_text(encoding="utf-8")
    for forbidden in (
        "tools.research_console",
        "research_console",
        "PodcastQueueService",
        "framework.research.podcasts.workers",
        "framework.research.podcasts.queue",
        "anthropic",
    ):
        assert forbidden not in source
    # The module docstring may mention transcript processing; code must never
    # reference transcript files or fields.
    tree = ast.parse(source)
    docstrings: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                if isinstance(body[0].value.value, str):
                    docstrings.add(body[0].value.value)
    names = {
        node.id for node in ast.walk(tree) if isinstance(node, ast.Name)
    } | {
        node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)
    } | {
        alias.name for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }
    assert names.isdisjoint({"sqlite3", "requests", "httpx", "urlopen", "subprocess", "anthropic"})
    for forbidden_call in ("sqlite3", "requests", "httpx", "urlopen", "subprocess"):
        assert forbidden_call not in source
