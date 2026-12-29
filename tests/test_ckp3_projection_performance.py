"""CKP3 regression, privacy, and bounded-cache coverage for projections."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import fields
import json

from bhf_agent.presentation import narrative_explorer as projection_module
from bhf_agent.presentation.narrative_explorer import (
    DomainLookup,
    NavigationDestination,
    ProjectedItem,
    ProjectedSource,
    ProjectionConnection,
    project_narrative_explorer,
)
from bhf_agent.presentation.references import (
    _anchor_specificity_normalized,
    _normalized_standard_anchors,
    _references_overlap_normalized,
    anchor_specificity,
    normalized_scripture_anchors,
    references_overlap,
)
from bhf_agent.presentation.relevance import (
    GENERIC_BACKGROUND,
    DIRECT_CONTEXT,
    classify_semantic_relationship,
)


def _minimal_ckl_record(**overrides):
    record = {
        "id": "john",
        "type": "book",
        "title": "John",
        "summary": "Gospel",
        "scripture_references": [
            {"reference": "John 1:1", "relationship": "primary"}
        ],
        "claims": [
            {
                "id": "claim-one",
                "claim": "The Word was with God",
                "claim_type": "historical",
                "scripture_references": [
                    {"reference": "John 1:1", "relationship": "primary"}
                ],
                "private_notes": ["forbidden claim note"],
            }
        ],
        "sources": [{"id": "src-1", "title": "Source", "author": "Author"}],
        "private_notes": ["forbidden root note"],
        "user_study_history": ["forbidden history"],
        "content_status": "complete",
        "review_status": "reviewed",
        "human_review_required": False,
    }
    record.update(overrides)
    return record


def test_projection_serialization_key_order_depth_and_input_isolation() -> None:
    anchors = {"reference": "John 1:1", "notes": "authored"}
    rationale = {
        "note": "display",
        "private_notes": "hidden",
        "nested": {"personal_study_notes": "hidden", "ok": ["a", ("b",)]},
    }
    item = ProjectedItem(
        id="ckl:john",
        domain="ckl",
        record_kind="object",
        object_id="john",
        parent_object_id=None,
        local_id=None,
        claim_id=None,
        evidence_id=None,
        object_type="book",
        title="John",
        claim_text=None,
        description="Gospel",
        evidence_category=None,
        claim_type=None,
        assertion_type=None,
        source_ids=("src-1",),
        sources=(
            ProjectedSource(
                id="src-1",
                details_available=True,
                bibliographic_details={
                    "title": "Source",
                    "private_highlights": "hidden",
                },
            ),
        ),
        passage_anchors=(anchors,),
        applicable_passage_anchors=(anchors,),
        related_passages=("John 1",),
        original_relationship_types=("primary",),
        rationale=rationale,
        source_metadata={"private_notes": "hidden", "source": "authored"},
        section_ids=("biblical_narrative",),
        navigation=NavigationDestination(
            id="navigation:ckl:john",
            kind="ckl_object",
            target_id="john",
            href="/api/research/library?subject=john",
        ),
    )
    serialized = item.to_dict()
    assert list(serialized) == [entry.name for entry in fields(ProjectedItem)]
    assert "private_notes" not in json.dumps(serialized)
    assert serialized["rationale"]["nested"]["ok"] == ["a", ["b"]]
    assert serialized["navigation"]["id"] == "navigation:ckl:john"
    assert "selection_required" not in serialized["navigation"]

    # Output and source records must not alias mutable metadata.
    expected = deepcopy(serialized)
    serialized["rationale"]["nested"]["ok"].append("output mutation")
    assert item.to_dict() == expected
    assert rationale["nested"]["ok"] == ["a", ("b",)]
    assert anchors["notes"] == "authored"
    rationale["nested"]["ok"].append("source mutation")
    anchors["notes"] = "mutated"
    assert serialized["rationale"]["nested"]["ok"] == [
        "a",
        ["b"],
        "output mutation",
    ]
    assert serialized["passage_anchors"][0]["notes"] == "authored"

    connection = ProjectionConnection(
        id="edge-1",
        source_id="ckl:john",
        target_id="passage:John 1:1",
        connection_type="scripture_anchor",
        original_relationship_type="primary",
        relationship_mode="direct",
        direction="one_way",
        reverse_edge_id=None,
        temporal_layer="unknown",
        basis={"reference": "John 1:1", "private_notes": "hidden"},
        _authored_notes={"private_notes": "hidden", "authored": "kept"},
    )
    serialized_connection = connection.to_dict()
    assert "_authored_notes" not in serialized_connection
    assert "private_notes" not in json.dumps(serialized_connection)
    assert serialized_connection["basis"]["reference"] == "John 1:1"


def test_personal_key_detection_and_reference_caches_are_bounded() -> None:
    for index in range(projection_module._is_personal_data_key.cache_parameters()["maxsize"] + 64):
        assert projection_module._is_personal_data_key(f"public_field_{index}") is False
    info = projection_module._is_personal_data_key.cache_info()
    assert info.currsize <= info.maxsize
    assert projection_module._is_personal_data_key("Private Notes") is True
    assert projection_module._is_personal_data_key("user_study_history") is True
    assert projection_module._is_personal_data_key("public_notes") is False

    assert references_overlap("John 1:1", "John 1:1-3") is True
    assert references_overlap("John 1:1", "Genesis 1:1") is False
    assert normalized_scripture_anchors("John 1:1-2") == ("John 1:1-2",)
    assert anchor_specificity("John 1") == "chapter"
    for cache in (
        _normalized_standard_anchors,
        _references_overlap_normalized,
        _anchor_specificity_normalized,
    ):
        parameters = cache.cache_parameters()
        assert parameters["maxsize"] is not None and parameters["maxsize"] > 0
        assert cache.cache_info().currsize <= cache.cache_info().maxsize


def test_repeated_projection_is_deterministic_private_safe_and_does_not_mutate_input() -> None:
    record = _minimal_ckl_record()
    original = deepcopy(record)
    lookup = DomainLookup("ckl", records=(record,))
    first = project_narrative_explorer("John 1", canonical_lookup=lookup).to_dict()
    second = project_narrative_explorer("John 1", canonical_lookup=lookup).to_dict()
    assert first == second
    assert record == original
    rendered = json.dumps(first)
    assert "forbidden" not in rendered
    assert "private_notes" not in rendered
    assert "user_study_history" not in rendered
    assert [item["id"] for item in first["items"]] == [
        "ckl:john",
        "ckl:john#claim:claim-one",
    ]

    # Changing authored metadata must change classification and projected anchors.
    changed = _minimal_ckl_record(
        scripture_references=[{"reference": "Genesis 6:1", "relationship": "primary"}]
    )
    changed_lookup = DomainLookup("ckl", records=(changed,))
    changed_result = project_narrative_explorer(
        "Genesis 6", canonical_lookup=changed_lookup
    ).to_dict()
    assert changed_result["items"][0]["passage_anchors"] == [
        {"reference": "Genesis 6:1", "relationship": "primary"}
    ]
    first["items"][0]["title"] = "Mutated output"
    third = project_narrative_explorer("John 1", canonical_lookup=lookup).to_dict()
    assert third["items"][0]["title"] == "John"


def test_semantic_relationship_cache_keys_on_authored_metadata() -> None:
    base = {
        "parent_object_id": "john",
        "parent_type": "theme",
        "parent_title": "John",
        "source_kind": "ckl_evidence_item",
        "passage_relationship": "primary",
    }
    assert (
        classify_semantic_relationship("John 1", anchors=["John 1:1"], metadata=base)
        == DIRECT_CONTEXT
    )
    background = {**base, "passage_relationship": "background"}
    assert (
        classify_semantic_relationship(
            "John 1", anchors=["John 1:1"], metadata=background
        )
        == GENERIC_BACKGROUND
    )
