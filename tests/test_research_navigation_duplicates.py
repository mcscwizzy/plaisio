from __future__ import annotations

import re
from pathlib import Path

from bhf_web.services.research_subjects import SUBJECTS
from bhf_web.services.unified_research import (
    UnifiedResearchService,
    _deduplicate,
    _from_naked_bible,
)


class FakeNarrativeService:
    def __init__(self):
        self.canonical_library_provider = lambda: None

    def build(self, *_args, **_kwargs):
        return {
            "coverage": [
                {"domain": "ckl", "query_status": "complete", "query_returned_count": 0},
                {"domain": "maps", "query_status": "complete", "query_returned_count": 0},
                {"domain": "archaeology", "query_status": "complete", "query_returned_count": 0},
            ],
            "items": [],
        }


def _service() -> UnifiedResearchService:
    return UnifiedResearchService(
        narrative_service=FakeNarrativeService(),
        study_db_path="/nonexistent/bhf/unused.sqlite",
    )


def _podcast_item(identifier: str, *, domain: str, evidence: str, title: str) -> dict:
    return {
        "id": identifier,
        "research_domain": domain,
        "evidence_classification": evidence,
        "episode": {"title": title, "episode_number": 109},
        "original_explanation": "Synthetic overlapping fixture used to verify duplicate prevention.",
        "publication_status": "public_beta",
        "review_status": "draft",
        "applicable_passage_anchors": [
            {"reference": "Psalm 82:1", "relationship": "direct", "relationship_scope": "verse_specific"}
        ],
    }


def test_frontend_research_navigation_subjects_match_backend_canonical_order():
    source = Path("bhf_web/static/research-navigation.js").read_text(encoding="utf-8")
    block = re.search(r"const SUBJECTS = Object\.freeze\(\[(.*?)\]\);", source, re.S)
    assert block, "expected the frontend canonical SUBJECTS block"
    pairs = re.findall(
        r'\[\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,\s*"([^"]+)"\s*\]',
        block.group(1),
    )
    assert [(identifier, label) for identifier, label, _description in pairs] == list(SUBJECTS)
    assert len({identifier for identifier, _label, _description in pairs}) == len(SUBJECTS)
    assert len({label for _identifier, label, _description in pairs}) == len(SUBJECTS)
    backend_source = Path("bhf_web/services/research_subjects.py").read_text(encoding="utf-8")
    assert backend_source.count('("biblical_narrative", "Biblical Narrative")') == 1


def test_overlapping_synthetic_sources_and_categories_keep_unique_facets_and_distinct_records(monkeypatch):
    first = _podcast_item(
        "synthetic-overlap-1",
        domain="divine council biblical geography",
        evidence="historical_observation",
        title="Psalm 82 and the divine council",
    )
    duplicate_variant = {
        **first,
        "research_domain": "themes and divine council",
        "evidence_classification": "thematic_observation",
    }
    distinct_same_title = _podcast_item(
        "synthetic-overlap-2",
        domain="themes biblical connections",
        evidence="thematic_observation",
        title="Psalm 82 and the divine council",
    )

    monkeypatch.setattr(
        "bhf_web.services.unified_research.public_observations",
        lambda *args, **kwargs: [first, duplicate_variant, distinct_same_title],
    )
    monkeypatch.setattr(
        "bhf_web.services.unified_research.public_passage_observations",
        lambda *args, **kwargs: [first, duplicate_variant, distinct_same_title],
    )

    result = _service().search(scope="all", limit=50)
    identities = [record["record_identity"] for record in result["results"]]
    assert identities == list(dict.fromkeys(identities))
    assert len(identities) == len(set(identities))
    podcast = [record for record in result["results"] if record["source_id"] == "naked_bible_podcast"]
    assert len(podcast) == 2
    assert {record["id"] for record in podcast} == {"synthetic-overlap-1", "synthetic-overlap-2"}
    assert all(record["title"] == "Psalm 82 and the divine council" for record in podcast)
    merged = next(record for record in podcast if record["id"] == "synthetic-overlap-1")
    assert len(merged["references"]) == 1
    assert "divine_council_cosmic_geography" in merged["subject_ids"]
    assert "biblical_geography" in merged["subject_ids"]
    assert "archaeology_ancient_history" in merged["subject_ids"]
    assert "themes_biblical_connections" in merged["subject_ids"]
    assert merged["subject_ids"] == list(dict.fromkeys(merged["subject_ids"]))

    facets = result["facets"]["subjects"]
    facet_ids = [facet["id"] for facet in facets]
    assert facet_ids == [subject_id for subject_id, _label in SUBJECTS if subject_id in facet_ids]
    assert len(facet_ids) == len(set(facet_ids))
    expected_counts = {}
    for record in result["results"]:
        for subject_id in record["subject_ids"]:
            expected_counts[subject_id] = expected_counts.get(subject_id, 0) + 1
    assert {facet["id"]: facet["count"] for facet in facets} == expected_counts

    for facet in facets:
        filtered = _service().search(scope="all", subject=facet["id"], limit=50)
        assert filtered["known_matching_records"] == facet["count"]
        assert len(filtered["results"]) == facet["count"]
        filtered_ids = [record["record_identity"] for record in filtered["results"]]
        assert len(filtered_ids) == len(set(filtered_ids))
        assert all(facet["id"] in record["subject_ids"] for record in filtered["results"])

    source_facets = result["facets"]["sources"]
    source_ids = [facet["id"] for facet in source_facets]
    assert len(source_ids) == len(set(source_ids))
    naked_facet = next(facet for facet in source_facets if facet["id"] == "naked_bible_podcast")
    assert naked_facet["count"] == 2


def test_cross_source_raw_id_reuse_and_duplicate_identity_merges_subjects_once():
    first = _from_naked_bible(
        _podcast_item(
            "shared-id",
            domain="divine council",
            evidence="historical_observation",
            title="Shared identity",
        ),
        editorial=False,
    )
    duplicate = _from_naked_bible(
        _podcast_item(
            "shared-id",
            domain="biblical geography",
            evidence="geographical_observation",
            title="Shared identity",
        ),
        editorial=False,
    )
    distinct_source = {
        **first,
        "record_identity": "archaeology|shared-id",
        "source_id": "archaeology",
        "source_label": "Archaeology",
    }
    records = _deduplicate([first, duplicate, distinct_source])
    assert len(records) == 2
    merged = next(record for record in records if record["source_id"] == "naked_bible_podcast")
    assert merged["record_identity"] == "naked_bible_podcast|shared-id"
    assert merged["subject_ids"] == list(dict.fromkeys(merged["subject_ids"]))
    assert "divine_council_cosmic_geography" in merged["subject_ids"]
    assert "biblical_geography" in merged["subject_ids"]
    assert any(record["record_identity"] == "archaeology|shared-id" for record in records)
