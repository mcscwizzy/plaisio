"""PRI5 bounded extraction chunk plans and coverage accounting.

The normalized transcript already has stable, character-bounded chunks and
locators. PRI5 assigns those chunks to bounded worker sessions, records the
chunks each accepted proposal actually inspected, and computes cumulative
coverage without ever inferring unprocessed coverage.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from . import errors as E
from .fingerprints import canonical_sha256

EXTRACTION_PLAN_SCHEMA_VERSION = "1.0"
DEFAULT_MAX_CHUNKS_PER_SESSION = 2


def build_extraction_chunk_plan(
    document: Mapping[str, Any],
    *,
    max_chunks_per_session: int = DEFAULT_MAX_CHUNKS_PER_SESSION,
) -> dict[str, Any]:
    """Build a deterministic plan from the normalized transcript chunks."""

    if not isinstance(max_chunks_per_session, int) or max_chunks_per_session < 1:
        raise ValueError("max_chunks_per_session must be a positive integer.")
    raw_chunks = document.get("chunks")
    if not isinstance(raw_chunks, list) or not raw_chunks:
        raise ValueError("Normalized transcript document has no bounded chunks.")
    locator_by_chunk_index: dict[int, Mapping[str, Any]] = {}
    for locator in document.get("locators") or []:
        if isinstance(locator, Mapping) and locator.get("type") == "chunk":
            index = locator.get("chunk_index")
            if isinstance(index, int):
                locator_by_chunk_index.setdefault(index, locator)
    chunks: list[dict[str, Any]] = []
    for position, raw in enumerate(raw_chunks):
        if not isinstance(raw, Mapping):
            raise ValueError("Normalized chunk record must be an object.")
        chunk_index = raw.get("chunk_index")
        if not isinstance(chunk_index, int) or chunk_index != position:
            raise ValueError("Normalized chunk indices must be contiguous from zero.")
        char_start = raw.get("char_start")
        char_end = raw.get("char_end")
        if not isinstance(char_start, int) or not isinstance(char_end, int) or char_end <= char_start:
            raise ValueError("Normalized chunk has invalid character bounds.")
        paragraph_start = raw.get("paragraph_start")
        paragraph_end = raw.get("paragraph_end")
        if not isinstance(paragraph_start, int) or not isinstance(paragraph_end, int):
            raise ValueError("Normalized chunk has invalid paragraph bounds.")
        locator = locator_by_chunk_index.get(chunk_index)
        if locator is None:
            raise ValueError("Normalized chunk has no stable chunk locator.")
        chunk_record: dict[str, Any] = {
            "chunk_index": chunk_index,
            "char_start": char_start,
            "char_end": char_end,
            "paragraph_start": paragraph_start,
            "paragraph_end": paragraph_end,
            "word_count": int(raw.get("word_count") or 0),
            "source_locator_id": str(locator["locator_id"]),
            "source_locator": dict(locator),
        }
        if raw.get("page_number") is not None:
            chunk_record["page_number"] = raw.get("page_number")
        chunks.append(chunk_record)
    plan_payload: dict[str, Any] = {
        "schema_version": EXTRACTION_PLAN_SCHEMA_VERSION,
        "episode_id": document.get("episode_id"),
        "source_id": document.get("source_id"),
        "transcript_sha256": document.get("transcript_sha256"),
        "normalized_document_sha256": document.get("normalized_document_sha256"),
        "max_chunks_per_session": max_chunks_per_session,
        "total_chunks": len(chunks),
        "chunks": chunks,
    }
    plan_payload["plan_sha256"] = canonical_sha256(plan_payload)
    return plan_payload


def validate_extraction_chunk_plan(plan: Mapping[str, Any]) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    if not isinstance(plan, Mapping):
        return [{"code": E.EXTRACTION_CHUNK_PLAN_INVALID, "message": "Chunk plan must be an object."}]
    chunks = plan.get("chunks")
    if not isinstance(chunks, list) or not chunks:
        return [{"code": E.EXTRACTION_CHUNK_PLAN_INVALID, "message": "Chunk plan has no chunks."}]
    expected_plan_hash = plan.get("plan_sha256")
    payload = {key: value for key, value in dict(plan).items() if key != "plan_sha256"}
    if expected_plan_hash != canonical_sha256(payload):
        errors.append({"code": E.EXTRACTION_CHUNK_PLAN_INVALID, "message": "Chunk plan hash mismatch."})
    if plan.get("total_chunks") != len(chunks):
        errors.append({"code": E.EXTRACTION_CHUNK_PLAN_INVALID, "message": "Chunk plan total_chunks mismatch."})
    for index, chunk in enumerate(chunks):
        if not isinstance(chunk, Mapping) or chunk.get("chunk_index") != index:
            errors.append({"code": E.EXTRACTION_CHUNK_PLAN_INVALID, "message": "Chunk indices must be contiguous."})
            continue
        if not isinstance(chunk.get("char_start"), int) or not isinstance(chunk.get("char_end"), int):
            errors.append({"code": E.EXTRACTION_CHUNK_PLAN_INVALID, "message": "Chunk plan has invalid character bounds."})
        elif chunk["char_end"] <= chunk["char_start"]:
            errors.append({"code": E.EXTRACTION_CHUNK_PLAN_INVALID, "message": "Chunk plan chunk has empty character bounds."})
    return errors


def plan_chunk_map(plan: Mapping[str, Any]) -> dict[int, Mapping[str, Any]]:
    result: dict[int, Mapping[str, Any]] = {}
    for chunk in plan.get("chunks") or []:
        if isinstance(chunk, Mapping) and isinstance(chunk.get("chunk_index"), int):
            result[int(chunk["chunk_index"])] = chunk
    return result


def _entry_bounds_match(entry: Mapping[str, Any], chunk: Mapping[str, Any]) -> bool:
    checks = (
        ("char_start", "char_start"),
        ("char_end", "char_end"),
        ("paragraph_start", "paragraph_start"),
        ("paragraph_end", "paragraph_end"),
    )
    for entry_field, plan_field in checks:
        value = entry.get(entry_field)
        if value is not None and value != chunk.get(plan_field):
            return False
    return True


def _prior_complete_indices(prior_coverage_groups: Iterable[Mapping[str, Any]]) -> set[int]:
    indices: set[int] = set()
    for group in prior_coverage_groups:
        for entry in group.get("chunk_coverage") or []:
            if not isinstance(entry, Mapping):
                continue
            if entry.get("complete") is True and isinstance(entry.get("chunk_index"), int):
                indices.add(int(entry["chunk_index"]))
    return indices


def _prior_all_entry_indices(prior_coverage_groups: Iterable[Mapping[str, Any]]) -> set[int]:
    indices: set[int] = set()
    for group in prior_coverage_groups:
        for entry in group.get("chunk_coverage") or []:
            if isinstance(entry, Mapping) and isinstance(entry.get("chunk_index"), int):
                indices.add(int(entry["chunk_index"]))
    return indices


def validate_proposal_chunk_coverage(
    *,
    chunk_coverage: Any,
    plan: Mapping[str, Any],
    assigned_chunk_indices: Iterable[int],
    prior_coverage_groups: Iterable[Mapping[str, Any]] = (),
) -> list[dict[str, Any]]:
    """Validate proposal coverage against its assigned chunks and prior history."""

    errors: list[dict[str, Any]] = []
    plan_errors = validate_extraction_chunk_plan(plan)
    if plan_errors:
        return plan_errors
    assigned = {int(index) for index in assigned_chunk_indices}
    plan_map = plan_chunk_map(plan)
    prior_groups = list(prior_coverage_groups)
    prior_all = _prior_all_entry_indices(prior_groups)
    if chunk_coverage is None:
        return errors
    if not isinstance(chunk_coverage, list):
        return [{"code": E.PROPOSAL_CHUNK_COVERAGE_INVALID, "path": "chunk_coverage", "message": "chunk_coverage must be an array."}]
    seen_in_proposal: set[int] = set()
    for position, entry in enumerate(chunk_coverage):
        path = f"chunk_coverage[{position}]"
        if not isinstance(entry, Mapping):
            errors.append({"code": E.PROPOSAL_CHUNK_COVERAGE_INVALID, "path": path, "message": "Chunk coverage entry must be an object."})
            continue
        index = entry.get("chunk_index")
        if not isinstance(index, int) or isinstance(index, bool) or index not in plan_map:
            errors.append({
                "code": E.PROPOSAL_CHUNK_COVERAGE_INVALID,
                "path": f"{path}.chunk_index",
                "message": "Chunk index is not present in the extraction chunk plan.",
                "chunk_index": index,
            })
            continue
        if index in seen_in_proposal:
            errors.append({
                "code": E.PROPOSAL_CHUNK_OVERLAP,
                "path": f"{path}.chunk_index",
                "message": "Proposal contains overlapping coverage entries for the same chunk.",
                "chunk_index": index,
                "overlap_kind": "within_proposal",
            })
            continue
        seen_in_proposal.add(index)
        if index not in assigned:
            errors.append({
                "code": E.PROPOSAL_CHUNK_OUT_OF_SCOPE,
                "path": f"{path}.chunk_index",
                "message": "Chunk index is outside this session assignment.",
                "chunk_index": index,
                "assigned_chunk_indices": sorted(assigned),
            })
        if index in prior_all:
            errors.append({
                "code": E.PROPOSAL_CHUNK_OVERLAP,
                "path": f"{path}.chunk_index",
                "message": "Chunk coverage overlaps a previously accepted checkpoint.",
                "chunk_index": index,
                "overlap_kind": "across_checkpoints",
            })
        if not _entry_bounds_match(entry, plan_map[index]):
            errors.append({
                "code": E.PROPOSAL_CHUNK_COVERAGE_INVALID,
                "path": path,
                "message": "Chunk coverage bounds do not match the stable extraction plan.",
                "chunk_index": index,
            })
        if not isinstance(entry.get("complete"), bool):
            errors.append({
                "code": E.PROPOSAL_CHUNK_COVERAGE_INVALID,
                "path": f"{path}.complete",
                "message": "complete must be a boolean.",
                "chunk_index": index,
            })
    return errors


def evaluate_chunk_coverage(
    plan: Mapping[str, Any],
    coverage_groups: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    """Compute cumulative coverage and detect overlaps/unprocessed sections.

    Each coverage group is a mapping with optional ``checkpoint_revision``,
    ``proposal_sha256``, and ``chunk_coverage``. Entries with complete=False or
    malformed entries never count as covered.
    """

    plan_errors = validate_extraction_chunk_plan(plan)
    plan_map = plan_chunk_map(plan)
    groups = [group for group in coverage_groups if isinstance(group, Mapping)]
    covered_by: dict[int, list[dict[str, Any]]] = {}
    invalid_entries: list[dict[str, Any]] = []
    incomplete_entries: list[dict[str, Any]] = []
    overlaps: list[dict[str, Any]] = []
    seen_by_chunk: dict[int, list[dict[str, Any]]] = {}
    for group_index, group in enumerate(groups):
        revision = group.get("checkpoint_revision")
        proposal_sha = group.get("proposal_sha256")
        entries = group.get("chunk_coverage") or []
        if not isinstance(entries, list):
            invalid_entries.append({
                "group_index": group_index,
                "reason": "chunk_coverage_not_array",
            })
            continue
        for entry_index, entry in enumerate(entries):
            if not isinstance(entry, Mapping):
                invalid_entries.append({
                    "group_index": group_index,
                    "entry_index": entry_index,
                    "reason": "entry_not_object",
                })
                continue
            index = entry.get("chunk_index")
            source = {
                "group_index": group_index,
                "entry_index": entry_index,
                "checkpoint_revision": revision,
                "proposal_sha256": proposal_sha,
            }
            if not isinstance(index, int) or isinstance(index, bool) or index not in plan_map:
                invalid_entries.append({**source, "reason": "chunk_index_not_in_plan", "chunk_index": index})
                continue
            if not _entry_bounds_match(entry, plan_map[index]):
                invalid_entries.append({**source, "reason": "chunk_bounds_mismatch", "chunk_index": index})
                continue
            seen_by_chunk.setdefault(index, []).append(source)
            if entry.get("complete") is not True:
                incomplete_entries.append({**source, "chunk_index": index})
                continue
            covered_by.setdefault(index, []).append(source)
    for index, occurrences in sorted(seen_by_chunk.items()):
        if len(occurrences) > 1:
            # Duplicate complete or incomplete entries for the same chunk are
            # overlapping results. Keep the overlap visible even when one entry
            # is incomplete.
            if len(covered_by.get(index, [])) > 1 or len({occ["group_index"] for occ in occurrences}) > 1:
                overlaps.append({
                    "chunk_index": index,
                    "overlap_kind": "across_checkpoints" if len({occ["group_index"] for occ in occurrences}) > 1 else "within_proposal",
                    "occurrences": occurrences,
                })
    covered = sorted(index for index, entries in covered_by.items() if len(entries) == 1 and index not in {item["chunk_index"] for item in overlaps})
    missing = sorted(index for index in plan_map if index not in covered)
    total = len(plan_map)
    invalid_indices = {item.get("chunk_index") for item in invalid_entries}
    complete = not missing and not overlaps and not invalid_entries and not plan_errors
    if plan_errors:
        status = "invalid_plan"
    elif overlaps:
        status = "overlap_detected"
    elif invalid_entries:
        status = "invalid_coverage"
    elif complete:
        status = "complete"
    else:
        status = "partial"
    return {
        "schema_version": "1.0",
        "status": status,
        "complete": complete,
        "total_chunks": total,
        "covered_chunk_indices": covered,
        "missing_chunk_indices": missing,
        "overlapping_chunks": overlaps,
        "invalid_entries": invalid_entries,
        "incomplete_entries": incomplete_entries,
        "coverage_percent": round((100.0 * len(covered) / total), 2) if total else 0.0,
        "plan_sha256": plan.get("plan_sha256"),
        "plan_errors": plan_errors,
        "unprocessed_sections": [
            {
                "chunk_index": index,
                "char_start": plan_map[index].get("char_start"),
                "char_end": plan_map[index].get("char_end"),
                "paragraph_start": plan_map[index].get("paragraph_start"),
                "paragraph_end": plan_map[index].get("paragraph_end"),
            }
            for index in missing
            if index in plan_map
        ],
        "covered_entries": [
            {
                "chunk_index": index,
                "checkpoint_revision": covered_by[index][0].get("checkpoint_revision"),
                "proposal_sha256": covered_by[index][0].get("proposal_sha256"),
            }
            for index in covered
        ],
        "human_verification": "not_performed",
        "reviewed": False,
    }


def select_assigned_chunks(
    plan: Mapping[str, Any],
    prior_coverage_groups: Iterable[Mapping[str, Any]] = (),
    *,
    max_chunks: int | None = None,
) -> list[int]:
    """Select the next deterministic batch of unfinished chunks."""

    limit = plan.get("max_chunks_per_session") if max_chunks is None else max_chunks
    if not isinstance(limit, int) or limit < 1:
        limit = DEFAULT_MAX_CHUNKS_PER_SESSION
    prior_complete = _prior_complete_indices(prior_coverage_groups)
    prior_all = _prior_all_entry_indices(prior_coverage_groups)
    # A chunk with any recorded prior entry is not reassigned, even if the
    # prior entry was incomplete or overlapping; the operator must resolve it.
    prior_indices = prior_complete | prior_all
    pending: list[int] = []
    for chunk in plan.get("chunks") or []:
        if not isinstance(chunk, Mapping):
            continue
        index = chunk.get("chunk_index")
        if isinstance(index, int) and index not in prior_indices:
            pending.append(index)
    return pending[:limit]


__all__ = [
    "DEFAULT_MAX_CHUNKS_PER_SESSION",
    "EXTRACTION_PLAN_SCHEMA_VERSION",
    "build_extraction_chunk_plan",
    "evaluate_chunk_coverage",
    "plan_chunk_map",
    "select_assigned_chunks",
    "validate_extraction_chunk_plan",
    "validate_proposal_chunk_coverage",
]
